"""Reports for facilities and the operator (docs/reports.md). Pure: the site
controller asks every floor for its figures (luxeia_floor/report.py) and
hands them here with the tenancies, the alerts' history and the log.

Everything a building might want differently is a setting (reports.* in
luxeia_site/settings.py): prices, carbon factors and what counts as a
problem. Nothing is guessed: a floor that didn't answer, or a meter with
gaps, is said, and its figures are left out rather than made up.

Electricity is split as the meters allow: lighting (the Pro 4PM's four
circuits), sockets (the EM-50's first clamp; the fridge, washer-dryer and
microwave are plugged into them, so they're shown as part of sockets), and
the rest of the flat (whole flat minus lighting and sockets: the radiator,
hob, hot water). Where a flat has no whole-flat meter, its total is
lighting plus sockets.
"""

from __future__ import annotations

from . import safecsv
import io
import statistics
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

APPLIANCE_NAMES = {"fridge": "Fridge", "washer_dryer": "Washer-dryer", "microwave": "Microwave", "dishwasher": "Dishwasher", "oven": "Oven"}


def _sum(values) -> float | None:
    vals = [v for v in values if v is not None]
    return round(sum(vals), 3) if vals else None


def _mean(values) -> float | None:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return a + b


def _pct(now, before) -> float | None:
    if now is None or not before:
        return None
    return round((now - before) / before * 100, 1)


def _median(values) -> float | None:
    vals = sorted(v for v in values if v is not None)
    return round(statistics.median(vals), 1) if vals else None


def _p90(values) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return round(vals[min(len(vals) - 1, int(round(0.9 * (len(vals) - 1))))], 1)


def choose_period(start: float, end: float) -> str:
    span = end - start
    if span <= 2 * 86400 + 3600:
        return "hour"
    if span <= 400 * 86400:
        return "day"
    return "month"


def local_range(first: date, last: date, tz: str) -> tuple[float, float]:
    """From the start of `first` to the end of `last`, in the building's time zone."""
    zone = ZoneInfo(tz)
    start = datetime(first.year, first.month, first.day, tzinfo=zone).timestamp()
    nxt = last + timedelta(days=1)
    return start, datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone).timestamp()


def occupied_days(tenancies: list[dict], flat: str, first: date, last: date) -> int:
    days = set()
    for t in tenancies:
        if t["flat"] != flat:
            continue
        a, b = max(first, date.fromisoformat(t["start"])), min(last, date.fromisoformat(t["end"]))
        d = a
        while d <= b:
            days.add(d)
            d += timedelta(days=1)
    return len(days)


def _flat_energy(f: dict) -> dict:
    """Per period: total, lighting, sockets, appliances {name: [...]}, rest."""
    e = f.get("energy") or {}
    n = len(f.get("minutes") or [])
    lights = [k for k in e if k.startswith("light:")]
    apps = {k.split(":", 1)[1]: e[k] for k in e if k.startswith("appliance:")}
    lighting = [_sum(e[k][i] for k in lights) if lights else None for i in range(n)]
    sockets = list(e.get("sockets") or [None] * n)
    whole = list(e.get("whole_flat") or [None] * n)
    total, rest = [], []
    for i in range(n):
        if whole[i] is not None:
            total.append(whole[i])
            known = _add(lighting[i], sockets[i])
            rest.append(max(0.0, round(whole[i] - (known or 0), 3)))
        else:
            total.append(_add(lighting[i], sockets[i]))
            rest.append(None)
    return {"total": total, "lighting": lighting, "sockets": sockets, "rest": rest, "appliances": apps,
            "has_whole": "whole_flat" in e}


def compile_report(building, start: float, end: float, period: str, answers: dict, errors: dict, tenancies: list[dict],
                   alerts: list[dict], log: list[dict], settings: dict, previous: dict | None = None) -> dict:
    """The whole report. answers: {floor: floor report}; errors: {floor: why it's missing};
    previous: {energy_kwh, water_l} for the same length of time before, to compare."""
    rs = settings["reports"]
    al = settings["alerts"]
    tz = building.timezone
    zone = ZoneInfo(tz)
    first = datetime.fromtimestamp(start, zone).date()
    last = datetime.fromtimestamp(end - 1, zone).date()
    days = max((end - start) / 86400, 1 / 24)
    bks = next((a["buckets"] for a in answers.values() if a and a.get("buckets")), None) or []
    n = len(bks)
    e_price, e_carbon = rs["electricity_price"] / 100, rs["electricity_carbon"]
    w_price, w_carbon = rs["water_price"] / 1000, rs["water_carbon"] / 1000  # per litre

    flats_out, missing = [], []
    series = {k: [None] * n for k in ("energy", "lighting", "sockets", "rest", "water", "temperature", "occupancy")}
    temp_sum, temp_count = [0.0] * n, [0] * n
    occ_min, all_min = [0] * n, [0] * n
    appliance_totals: dict[str, float] = {}
    for fl in building.floors:
        ans = answers.get(fl.id)
        if not ans:
            missing.append(f"Floor {fl.id} didn't answer ({errors.get(fl.id, 'no answer')}): its {len(building.flats_on(fl.id))} flats' figures are missing.")
            continue
        for flat in building.flats_on(fl.id):
            f = ans["flats"].get(flat.id)
            if not f:
                missing.append(f"Flat {flat.id}: nothing from its floor controller.")
                continue
            en = _flat_energy(f)
            occ_days = occupied_days(tenancies, flat.id, first, last)
            mins = f.get("minutes") or [0] * n
            occ = (f.get("usage") or {}).get("occupied") or [0] * n
            for i in range(n):
                occ_min[i] += occ[i]
                all_min[i] += mins[i]
                for key, src in (("energy", en["total"]), ("lighting", en["lighting"]), ("sockets", en["sockets"]),
                                 ("rest", en["rest"]), ("water", f.get("water") or [None] * n)):
                    series[key][i] = _add(series[key][i], src[i])
                t = (f.get("temperature") or {}).get("mean") or [None] * n
                if t[i] is not None:
                    temp_sum[i] += t[i]
                    temp_count[i] += 1
            kwh = _sum(en["total"])
            water = _sum(f.get("water") or [])
            # Empty periods: no occupied minutes in a period the floor was recording
            void_kwh = _sum(en["total"][i] for i in range(n) if mins[i] and not occ[i])
            void_l = _sum((f.get("water") or [None] * n)[i] for i in range(n) if mins[i] and not occ[i])
            void_days = sum(mins[i] for i in range(n) if mins[i] and not occ[i]) / 1440
            usage = f.get("usage") or {}
            hours = f.get("hours") or {}
            measured = sum(hours.get("measured") or [])
            occupied_hours = sum(occ) / 60 if any(mins) else occ_days * 24
            apps = {k: _sum(v) for k, v in en["appliances"].items()}
            for k, v in apps.items():
                if v is not None:
                    appliance_totals[k] = round(appliance_totals.get(k, 0) + v, 3)
            coverage = round(sum(1 for v in en["total"] if v is not None) / n * 100) if n else 0
            row = {
                "flat": flat.id, "floor": fl.id, "occupied_days": occ_days, "occupied_now": None,
                "kwh": kwh, "cost": None if kwh is None else round(kwh * e_price, 2), "carbon_kg": None if kwh is None else round(kwh * e_carbon, 1),
                "kwh_per_day": None if kwh is None else round(kwh / days, 2),
                "kwh_per_occupied_day": round(kwh / occ_days, 2) if kwh is not None and occ_days else None,
                "lighting": _sum(en["lighting"]), "sockets": _sum(en["sockets"]), "rest": _sum(en["rest"]), "appliances": apps,
                "baseload_w": _mean(f.get("baseload") or []), "peak_w": max([v for v in (f.get("power") or {}).get("max", []) if v is not None], default=None),
                "void_kwh": void_kwh, "void_days": round(void_days, 1),
                "litres": water, "water_cost": None if water is None else round(water * w_price, 2),
                "water_carbon_kg": None if water is None else round(water * w_carbon, 1),
                "litres_per_day": None if water is None else round(water / days, 1),
                "litres_per_occupied_day": round(water / occ_days, 1) if water is not None and occ_days else None,
                "void_litres": void_l, "flow_hours": sum(f.get("flow_hours") or []), "flow_longest": f.get("flow_longest") or 0,
                "temp_mean": _mean((f.get("temperature") or {}).get("mean") or []),
                "temp_min": min([v for v in (f.get("temperature") or {}).get("min", []) if v is not None], default=None),
                "temp_max": max([v for v in (f.get("temperature") or {}).get("max", []) if v is not None], default=None),
                "humidity_mean": _mean((f.get("humidity") or {}).get("mean") or []),
                "humidity_max": max([v for v in (f.get("humidity") or {}).get("max", []) if v is not None], default=None),
                "co2_mean": _mean((f.get("co2") or {}).get("mean") or []),
                "co2_max": max([v for v in (f.get("co2") or {}).get("max", []) if v is not None], default=None),
                "measured_hours": measured, "occupied_hours": round(occupied_hours, 1),
                "cold_hours": sum(hours.get("cold") or []), "hot_hours": sum(hours.get("hot") or []),
                "damp_hours": sum(hours.get("damp") or []), "co2_hours": sum(hours.get("co2") or []),
                "heating_hours": round(sum(usage.get("heating") or []) / 60, 1),
                "presence_hours": round(sum(usage.get("presence") or []) / 60, 1),
                "boost_hours": round(sum(usage.get("boost") or []) / 60, 1),
                "water_off_hours": round(sum(usage.get("water_off") or []) / 60, 1),
                "leak_hours": round(sum(usage.get("leak") or []) / 60, 1),
                "offline_hours": round(sum(usage.get("offline") or []) / 60, 1),
                "recorded_hours": round(sum(mins) / 60, 1), "coverage": coverage,
                "has": f.get("meters") or {}, "flags": [],
                "series": {"kwh": en["total"], "litres": f.get("water") or [None] * n,
                           "temp": (f.get("temperature") or {}).get("mean") or [None] * n},
            }
            row["overheat_pct"] = round(row["hot_hours"] / row["occupied_hours"] * 100, 1) if row["occupied_hours"] else None
            flats_out.append(row)

    for i in range(n):
        series["temperature"][i] = round(temp_sum[i] / temp_count[i], 2) if temp_count[i] else None
        series["occupancy"][i] = round(occ_min[i] / all_min[i] * 100, 1) if all_min[i] else None

    # Averages over occupied flats, for comparing each flat
    occupied_rows = [r for r in flats_out if r["occupied_days"]]
    avg_kwh = _mean(r["kwh_per_occupied_day"] for r in occupied_rows)
    avg_l = _mean(r["litres_per_occupied_day"] for r in occupied_rows)
    base_med = _median(r["baseload_w"] for r in flats_out)
    high = 1 + rs["high_use_percent"] / 100
    for r in flats_out:
        r["kwh_vs_avg"] = _pct(r["kwh_per_occupied_day"], avg_kwh)
        r["litres_vs_avg"] = _pct(r["litres_per_occupied_day"], avg_l)
        fl = r["flags"]
        if r["kwh_per_occupied_day"] is not None and avg_kwh and r["kwh_per_occupied_day"] > avg_kwh * high:
            fl.append({"kind": "energy_high", "level": "warn", "text": f"Uses {r['kwh_vs_avg']:g}% more electricity than the average occupied flat"})
        if r["void_kwh"] and r["void_days"] and r["void_kwh"] / r["void_days"] > rs["void_energy_kwh_day"]:
            fl.append({"kind": "energy_void", "level": "warn", "text": f"Used {r['void_kwh']:g} kWh while empty"})
        if r["baseload_w"] and base_med and r["baseload_w"] > base_med * 2 and r["baseload_w"] > 30:
            fl.append({"kind": "baseload", "level": "info", "text": f"Overnight baseload {r['baseload_w']:g} W, over twice the building's typical {base_med:g} W"})
        if r["flow_longest"] >= rs["flow_hours"]:
            fl.append({"kind": "water_leak", "level": "bad", "text": f"Possible leak: water ran for {r['flow_longest']} hours without a break"})
        if r["litres_per_occupied_day"] is not None and avg_l and r["litres_per_occupied_day"] > avg_l * high:
            fl.append({"kind": "water_high", "level": "warn", "text": f"Uses {r['litres_vs_avg']:g}% more water than the average occupied flat"})
        if r["void_litres"] and r["void_days"] and r["void_litres"] / r["void_days"] > rs["void_water_litres_day"]:
            fl.append({"kind": "water_void", "level": "warn", "text": f"Used {r['void_litres']:g} litres while empty"})
        if r["damp_hours"] >= al["damp_hours"]:
            fl.append({"kind": "damp", "level": "bad", "text": f"Damp for {r['damp_hours']} hours (humidity above {al['damp_humidity']:g}%)"})
        if r["cold_hours"] >= max(al["temperature_hours"], 1):
            fl.append({"kind": "cold", "level": "bad", "text": f"Below {al['too_cold']:g}° for {r['cold_hours']} occupied hours"})
        if r["overheat_pct"] is not None and r["overheat_pct"] > 3:
            fl.append({"kind": "overheat", "level": "warn", "text": f"Above {rs['overheat']:g}° for {r['overheat_pct']:g}% of occupied hours (more than 3%)"})
        if r["co2_hours"]:
            fl.append({"kind": "co2", "level": "warn", "text": f"Stuffy (CO₂ above {rs['co2_high']:g} ppm) for {r['co2_hours']} occupied hours"})
        if r["offline_hours"] >= 1:
            fl.append({"kind": "offline", "level": "info", "text": f"A device wasn't responding for {r['offline_hours']:g} hours"})
        if n and r["coverage"] < 90 and r["has"].get("energy"):
            fl.append({"kind": "gaps", "level": "info", "text": f"Electricity figures for {r['coverage']}% of the time only"})

    totals = _totals(flats_out, series, days, e_price, e_carbon, w_price, w_carbon, appliance_totals)
    totals["energy_change"] = _pct(totals["kwh"], (previous or {}).get("kwh"))
    totals["water_change"] = _pct(totals["litres"], (previous or {}).get("litres"))
    totals["previous"] = previous
    totals["avg_kwh_per_occupied_day"], totals["avg_litres_per_occupied_day"] = avg_kwh, avg_l
    totals["baseload_median_w"] = base_med
    floors = []
    for fl in building.floors:
        rows = [r for r in flats_out if r["floor"] == fl.id]
        floors.append({"floor": fl.id, "flats": len(building.flats_on(fl.id)), "answered": fl.id in answers and bool(answers[fl.id]),
                       "kwh": _sum(r["kwh"] for r in rows), "cost": _sum(r["cost"] for r in rows), "litres": _sum(r["litres"] for r in rows),
                       "water_cost": _sum(r["water_cost"] for r in rows), "temp_mean": _mean(r["temp_mean"] for r in rows),
                       "damp_hours": sum(r["damp_hours"] for r in rows), "flags": sum(len([x for x in r["flags"] if x["level"] != "info"]) for r in rows)})

    occ = _occupancy(building, tenancies, first, last, flats_out)
    ops = _operations(alerts, log, start, end)
    report = {
        "range": {"start": start, "end": end, "first": first.isoformat(), "last": last.isoformat(), "days": round(days, 2),
                  "period": period, "buckets": bks},
        "settings": rs, "limits": {"too_cold": al["too_cold"], "damp_humidity": al["damp_humidity"], "damp_hours": al["damp_hours"]},
        "missing": missing, "totals": totals, "series": series, "floors": floors, "flats": flats_out,
        "occupancy": occ, "operations": ops,
    }
    report["findings"] = _findings(report)
    return report


def _totals(rows, series, days, e_price, e_carbon, w_price, w_carbon, appliances) -> dict:
    kwh = _sum(r["kwh"] for r in rows)
    litres = _sum(r["litres"] for r in rows)
    return {
        "kwh": kwh, "cost": None if kwh is None else round(kwh * e_price, 2), "carbon_kg": None if kwh is None else round(kwh * e_carbon, 1),
        "kwh_per_day": None if kwh is None else round(kwh / days, 1),
        "lighting": _sum(r["lighting"] for r in rows), "sockets": _sum(r["sockets"] for r in rows), "rest": _sum(r["rest"] for r in rows),
        "appliances": {k: round(v, 2) for k, v in sorted(appliances.items(), key=lambda x: -x[1])},
        "void_kwh": _sum(r["void_kwh"] for r in rows), "void_cost": None if not _sum(r["void_kwh"] for r in rows) else round(_sum(r["void_kwh"] for r in rows) * e_price, 2),
        "peak_flat_w": max([r["peak_w"] for r in rows if r["peak_w"] is not None], default=None),
        "litres": litres, "water_cost": None if litres is None else round(litres * w_price, 2),
        "water_carbon_kg": None if litres is None else round(litres * w_carbon, 1),
        "litres_per_day": None if litres is None else round(litres / days, 1),
        "void_litres": _sum(r["void_litres"] for r in rows),
        "flow_hours": sum(r["flow_hours"] for r in rows),
        "carbon_total_kg": None if kwh is None and litres is None else round((kwh or 0) * e_carbon + (litres or 0) * w_carbon, 1),
        "cost_total": None if kwh is None and litres is None else round((kwh or 0) * e_price + (litres or 0) * w_price, 2),
        "temp_mean": _mean(series["temperature"]),
        "cold_hours": sum(r["cold_hours"] for r in rows), "hot_hours": sum(r["hot_hours"] for r in rows),
        "damp_hours": sum(r["damp_hours"] for r in rows), "co2_hours": sum(r["co2_hours"] for r in rows),
        "heating_hours": round(sum(r["heating_hours"] for r in rows), 1), "boost_hours": round(sum(r["boost_hours"] for r in rows), 1),
        "water_off_hours": round(sum(r["water_off_hours"] for r in rows), 1), "offline_hours": round(sum(r["offline_hours"] for r in rows), 1),
        "flats_reporting": len(rows),
    }


def _occupancy(building, tenancies, first: date, last: date, rows) -> dict:
    total_days = (last - first).days + 1
    flat_days = len(building.flats) * total_days
    occupied = sum(occupied_days(tenancies, f.id, first, last) for f in building.flats)
    starts = [t for t in tenancies if first <= date.fromisoformat(t["start"]) <= last]
    ends = [t for t in tenancies if first <= date.fromisoformat(t["end"]) <= last]
    # In flat order, not the order the floors happened to report their flats in
    never = sorted((f.id for f in building.flats if not occupied_days(tenancies, f.id, first, last)),
                   key=lambda fid: [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in fid.split(".")])
    return {
        "rate": round(occupied / flat_days * 100, 1) if flat_days else None, "flat_days": flat_days, "occupied_days": occupied,
        "starts": len(starts), "ends": len(ends), "empty_all_period": never,
        "presence_hours": round(sum(r["presence_hours"] for r in rows), 1),
    }


def _operations(alerts: list[dict], log: list[dict], start: float, end: float) -> dict:
    from .notify import ALERT_NAMES

    inside = [a for a in alerts if start <= a.get("raised", 0) < end]
    by_kind: dict[str, dict] = {}
    for a in inside:
        k = by_kind.setdefault(a["id"], {"id": a["id"], "name": ALERT_NAMES.get(a["id"], a["id"]), "count": 0, "red": 0, "ack": [], "resolve": []})
        k["count"] += 1
        k["red"] += a.get("level") == "red"
        if a.get("acked"):
            k["ack"].append((a["acked"] - a["raised"]) / 60)
        if a.get("resolved"):
            k["resolve"].append((a["resolved"] - a["raised"]) / 60)
    kinds = []
    for k in sorted(by_kind.values(), key=lambda x: (-x["red"], -x["count"])):
        kinds.append({"id": k["id"], "name": k["name"], "count": k["count"], "red": k["red"],
                      "ack_median_min": _median(k["ack"]), "ack_p90_min": _p90(k["ack"]), "acked": len(k["ack"]),
                      "resolve_median_min": _median(k["resolve"])})
    acks = [(a["acked"] - a["raised"]) / 60 for a in inside if a.get("acked")]
    flats: dict[str, int] = {}
    for a in inside:
        if a.get("flat"):
            flats[a["flat"]] = flats.get(a["flat"], 0) + 1
    people: dict[str, int] = {}
    for e in log:
        if start <= e.get("at", 0) < end and e.get("by") not in ("system", "tenancy", "", None, "the site controller", "building management"):
            people[e["by"]] = people.get(e["by"], 0) + 1
    entries = [e for e in log if start <= e.get("at", 0) < end]
    return {
        "alerts": len(inside), "red": sum(1 for a in inside if a.get("level") == "red"), "open": sum(1 for a in inside if not a.get("resolved")),
        "ack_median_min": _median(acks), "ack_p90_min": _p90(acks), "acked": len(acks),
        "kinds": kinds, "top_flats": sorted(({"flat": k, "count": v} for k, v in flats.items()), key=lambda x: -x["count"])[:10],
        "leaks": sum(1 for a in inside if a["id"] == "leak"),
        "actions": sum(people.values()), "people": sorted(({"name": k, "actions": v} for k, v in people.items()), key=lambda x: -x["actions"]),
        "log_entries": len(entries),
    }


def _money(v) -> str:
    return f"£{v:,.2f}"


def _findings(r: dict) -> list[dict]:
    """The report's headlines, worst first, in plain words."""
    out = []
    t = r["totals"]
    for m in r["missing"]:
        out.append({"level": "bad", "text": m})
    flats = r["flats"]

    def named(kind):
        return [x["flat"] for x in flats if any(f["kind"] == kind for f in x["flags"])]

    leaks = named("water_leak")
    if leaks:
        out.append({"level": "bad", "text": f"Possible leak in {_list(leaks)}: water ran for {r['settings']['flow_hours']:g}+ hours without a break. Check taps and toilets.", "flats": leaks})
    damp = named("damp")
    if damp:
        out.append({"level": "bad", "text": f"Damp in {_list(damp)}: humidity stayed above {r['limits']['damp_humidity']:g}%. Check ventilation is running and boost is used after showers.", "flats": damp})
    cold = named("cold")
    if cold:
        out.append({"level": "bad", "text": f"Too cold in {_list(cold)} while occupied. Check the radiators.", "flats": cold})
    if t.get("energy_change") is not None and abs(t["energy_change"]) >= 5:
        up = t["energy_change"] > 0
        out.append({"level": "warn" if up else "good", "text": f"Electricity {'up' if up else 'down'} {abs(t['energy_change']):g}% on the previous {r['range']['days']:g} days ({t['kwh']:,.0f} kWh against {t['previous']['kwh']:,.0f})."})
    if t.get("water_change") is not None and abs(t["water_change"]) >= 5:
        up = t["water_change"] > 0
        out.append({"level": "warn" if up else "good", "text": f"Water {'up' if up else 'down'} {abs(t['water_change']):g}% on the previous {r['range']['days']:g} days."})
    void = named("energy_void")
    if void and t.get("void_cost"):
        out.append({"level": "warn", "text": f"Empty flats used {t['void_kwh']:,.1f} kWh ({_money(t['void_cost'])}): {_list(void)}. Check lights and plugs are off between tenancies.", "flats": void})
    void_w = named("water_void")
    if void_w:
        out.append({"level": "warn", "text": f"Water used in empty flats: {_list(void_w)}.", "flats": void_w})
    hot = named("overheat")
    if hot:
        out.append({"level": "warn", "text": f"Overheating in {_list(hot)}: above {r['settings']['overheat']:g}° for more than 3% of occupied hours.", "flats": hot})
    co2 = named("co2")
    if co2:
        out.append({"level": "warn", "text": f"Stuffy air in {_list(co2)} (CO₂ above {r['settings']['co2_high']:g} ppm).", "flats": co2})
    high = named("energy_high")
    if high:
        out.append({"level": "warn", "text": f"High electricity use in {_list(high)}, against the average occupied flat.", "flats": high})
    ops = r["operations"]
    if ops["acked"]:
        out.append({"level": "info", "text": f"{ops['alerts']} alerts; facilities said “I'm on it” in a median of {_mins(ops['ack_median_min'])}."})
    if not out:
        out.append({"level": "good", "text": "Nothing out of the ordinary."})
    return out


def _mins(m) -> str:
    if m is None:
        return "—"
    if m < 1:
        return "under a minute"
    if m < 90:
        return f"{m:.0f} minutes"
    return f"{m / 60:.1f} hours"


def _list(flats: list[str]) -> str:
    shown = ", ".join(flats[:6])
    return f"flat {shown}" if len(flats) == 1 else f"flats {shown}" + (f" and {len(flats) - 6} more" if len(flats) > 6 else "")


# --- spreadsheets ------------------------------------------------------------------

FLAT_COLUMNS = [
    ("Flat", "flat"), ("Floor", "floor"), ("Occupied days", "occupied_days"),
    ("Electricity kWh", "kwh"), ("Electricity £", "cost"), ("Electricity kg CO2e", "carbon_kg"), ("kWh per occupied day", "kwh_per_occupied_day"),
    ("vs average %", "kwh_vs_avg"), ("Lighting kWh", "lighting"), ("Sockets kWh", "sockets"), ("Rest of flat kWh", "rest"),
    ("Overnight baseload W", "baseload_w"), ("Peak W", "peak_w"), ("kWh while empty", "void_kwh"),
    ("Water litres", "litres"), ("Water £", "water_cost"), ("Litres per occupied day", "litres_per_occupied_day"),
    ("Water vs average %", "litres_vs_avg"), ("Litres while empty", "void_litres"), ("Continuous flow hours", "flow_hours"),
    ("Longest continuous flow (hours)", "flow_longest"),
    ("Mean temperature °C", "temp_mean"), ("Lowest °C", "temp_min"), ("Highest °C", "temp_max"),
    ("Cold hours (occupied)", "cold_hours"), ("Overheating hours (occupied)", "hot_hours"), ("Overheating % of occupied hours", "overheat_pct"),
    ("Mean humidity %", "humidity_mean"), ("Highest humidity %", "humidity_max"), ("Damp hours", "damp_hours"),
    ("Mean CO2 ppm", "co2_mean"), ("Highest CO2 ppm", "co2_max"), ("Stuffy hours (occupied)", "co2_hours"),
    ("Heating hours", "heating_hours"), ("Someone there (hours)", "presence_hours"), ("Boost hours", "boost_hours"),
    ("Water off hours", "water_off_hours"), ("Leak showing hours", "leak_hours"), ("Device not responding hours", "offline_hours"),
    ("Hours recorded", "recorded_hours"), ("Electricity data %", "coverage"),
]


def csv_flats(report: dict) -> str:
    out = io.StringIO()
    w = safecsv.writer(out)
    apps = sorted({k for r in report["flats"] for k in r["appliances"]})
    w.writerow([c for c, _ in FLAT_COLUMNS] + [f"{APPLIANCE_NAMES.get(a, a)} kWh" for a in apps] + ["Flags"])
    for r in report["flats"]:
        w.writerow([_cell(r.get(k)) for _, k in FLAT_COLUMNS] + [_cell(r["appliances"].get(a)) for a in apps]
                   + ["; ".join(f["text"] for f in r["flags"])])
    return out.getvalue()


def csv_periods(report: dict, tz: str) -> str:
    """One row per flat per period: for pivot tables."""
    out = io.StringIO()
    w = safecsv.writer(out)
    period = report["range"]["period"]
    fmt = {"hour": "%Y-%m-%d %H:%M", "day": "%Y-%m-%d", "month": "%Y-%m"}[period]
    zone = ZoneInfo(tz)
    w.writerow(["Period start", "Flat", "Floor", "Electricity kWh", "Water litres", "Mean temperature °C"])
    for r in report["flats"]:
        for i, b in enumerate(report["range"]["buckets"]):
            w.writerow([datetime.fromtimestamp(b, zone).strftime(fmt), r["flat"], r["floor"], _cell(r["series"]["kwh"][i]),
                        _cell(r["series"]["litres"][i]), _cell(r["series"]["temp"][i])])
    return out.getvalue()


def csv_alerts(alerts: list[dict], start: float, end: float, tz: str) -> str:
    from .notify import ALERT_NAMES

    out = io.StringIO()
    w = safecsv.writer(out)
    zone = ZoneInfo(tz)
    when = lambda t: datetime.fromtimestamp(t, zone).strftime("%Y-%m-%d %H:%M") if t else ""  # noqa: E731
    w.writerow(["Raised", "Alert", "Level", "Flat", "Floor", "What", "On it", "By", "Minutes to on it", "Resolved", "Minutes to resolve"])
    for a in sorted((a for a in alerts if start <= a.get("raised", 0) < end), key=lambda a: a["raised"]):
        w.writerow([when(a["raised"]), ALERT_NAMES.get(a["id"], a["id"]), a.get("level", ""), a.get("flat", ""), a.get("floor", ""), a.get("text", ""),
                    when(a.get("acked")), a.get("acked_by", ""), _cell(round((a["acked"] - a["raised"]) / 60, 1) if a.get("acked") else None),
                    when(a.get("resolved")), _cell(round((a["resolved"] - a["raised"]) / 60, 1) if a.get("resolved") else None)])
    return out.getvalue()


def _cell(v):
    return "" if v is None else v
