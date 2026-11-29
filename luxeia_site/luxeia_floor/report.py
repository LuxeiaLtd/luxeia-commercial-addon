"""A floor's figures for a report (docs/reports.md), asked for by the site
controller over the site bus.

Meters and measurements come from Home Assistant's own statistics, which it
keeps for every sensor with a state class, hourly and for ever
(recorder/statistics_during_period): energy (kWh) and water (litres) as how
much was used in each period ("change": a meter that resets doesn't spoil
it), temperature, humidity, CO2 and the flat's power as each period's mean,
lowest and highest. On and off things come from this floor's own minutes
(usage.py). Continuous water flow (a dripping tap, a running toilet) is
counted from the flow sensor's hourly lowest: water ran all that hour.

Periods are counted in the building's time zone, as Home Assistant does
(its days and months are local). Counts only, no names.
"""

from __future__ import annotations

import bisect
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .usage import FIELDS

PERIODS = ("hour", "day", "month")
MAX_SPAN = {"hour": 8 * 86400 + 3600, "day": 400 * 86400, "month": 3 * 366 * 86400}
FLOWING = 0.05  # L/min: below this, a flow sensor's reading is noise


def buckets(start: float, end: float, period: str, tz: str) -> list[float]:
    """Each period's start between start and end, in the building's time zone."""
    zone = ZoneInfo(tz)
    out: list[float] = []
    if period == "hour":
        t = start // 3600 * 3600
        while t < end:
            out.append(t)
            t += 3600
        return out
    d = datetime.fromtimestamp(start, zone)
    d = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "month":
        d = d.replace(day=1)
    while d.timestamp() < end:
        out.append(d.timestamp())
        if period == "day":
            d = (d + timedelta(days=1, hours=2)).replace(hour=0)  # safe across the clocks changing
        else:
            d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _secs(t) -> float:
    if isinstance(t, (int, float)):
        return t / 1000 if t > 1e11 else float(t)
    return datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp()


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, ZoneInfo("UTC")).isoformat()


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def check(start, end, period) -> str:
    if period not in PERIODS:
        return "period must be hour, day or month"
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        return "start and end must be times"
    if end <= start:
        return "the end must be after the start"
    if end - start > MAX_SPAN[period]:
        return f"too long a time for one {period} at a time"
    return ""


DEFAULT_LIMITS = {"cold": 12.0, "hot": 26.0, "damp": 70.0, "co2": 1500.0}
NIGHT = (1, 5)  # baseload: the flat's average power from 1am to 5am, when little should be on


async def build(ctl, start: float, end: float, period: str, limits: dict | None = None) -> dict:
    """{period, buckets, flats: {flat: {energy, water, power, temperature, humidity, co2, flow_hours,
    flow_longest, usage, minutes, meters, hours: {measured, cold, hot, damp, co2}, baseload}}}

    `hours` counts hours from Home Assistant's hourly means: cold, hot and
    stuffy only while the flat was occupied (by this floor's own minutes),
    damp at any time (it's the building's problem whoever lives there)."""
    lim = {**DEFAULT_LIMITS, **{k: float(v) for k, v in (limits or {}).items() if k in DEFAULT_LIMITS}}
    tz = ctl.building.timezone
    bks = buckets(start, end, period, tz)
    n = len(bks)
    edge = bks + [end]

    def slot(t: float) -> int:
        i = bisect.bisect_right(bks, t + 1) - 1  # +1: a period's own start belongs to it
        return i if 0 <= i < n and t < edge[i + 1] else -1

    series: dict[str, tuple[str, str]] = {}  # statistic id → (flat, what)
    flows: dict[str, str] = {}
    for fid, fe in ctl.entities.items():
        for key, eid in fe.energy.items():
            series[eid] = (fid, f"energy:{key}")
        for what, eid in (("water", fe.water_total), ("power", fe.power.get("whole_flat", "")),
                          ("temperature", fe.temperature), ("humidity", fe.humidity), ("co2", fe.co2)):
            if eid:
                series[eid] = (fid, what)
        if fe.water_flow:
            flows[fe.water_flow] = fid

    stats: dict = {}
    if series:
        stats = await ctl.ha.send({
            "type": "recorder/statistics_during_period", "start_time": _iso(start), "end_time": _iso(end),
            "statistic_ids": sorted(series), "period": period, "types": ["change", "mean", "min", "max"],
            "units": {"energy": "kWh", "volume": "L"},
        }, timeout=90) or {}
    flow_stats: dict = {}
    if flows:
        flow_stats = await ctl.ha.send({
            "type": "recorder/statistics_during_period", "start_time": _iso(start), "end_time": _iso(end),
            "statistic_ids": sorted(flows), "period": "hour", "types": ["min"],
            "units": {"volume_flow_rate": "L/min"},
        }, timeout=90) or {}

    empty = lambda: [None] * n  # noqa: E731
    flats: dict[str, dict] = {}
    for fid, fe in ctl.entities.items():
        flats[fid] = {
            "energy": {}, "water": empty(),
            "power": {"mean": empty(), "min": empty(), "max": empty()},
            "temperature": {"mean": empty(), "min": empty(), "max": empty()},
            "humidity": {"mean": empty(), "min": empty(), "max": empty()},
            "co2": {"mean": empty(), "min": empty(), "max": empty()},
            "flow_hours": [0] * n, "flow_longest": 0,
            "usage": {f: [0] * n for f in FIELDS}, "minutes": [0] * n,
            "hours": {k: [0] * n for k in ("measured", "cold", "hot", "damp", "co2")}, "baseload": empty(),
            "meters": {"energy": sorted(k for k in fe.energy), "water": bool(fe.water_total), "co2": bool(fe.co2),
                       "temperature": bool(fe.temperature), "power": bool(fe.power.get("whole_flat"))},
        }

    for sid, rows in stats.items():
        if sid not in series:
            continue
        fid, what = series[sid]
        f = flats[fid]
        for row in rows or []:
            i = slot(_secs(row.get("start")))
            if i < 0:
                continue
            if what.startswith("energy:"):
                key = what[len("energy:"):]
                f["energy"].setdefault(key, empty())
                if row.get("change") is not None:
                    f["energy"][key][i] = _r((f["energy"][key][i] or 0) + row["change"])
            elif what == "water":
                if row.get("change") is not None:
                    f["water"][i] = _r((f["water"][i] or 0) + row["change"], 1)
            else:
                for t in ("mean", "min", "max"):
                    if row.get(t) is not None:
                        f[what][t][i] = _r(row[t], 2)
    for key in list(flats):
        # A meter Home Assistant knows of but had nothing for yet still shows, as gaps
        for m in flats[key]["meters"]["energy"]:
            flats[key]["energy"].setdefault(m, empty())

    for sid, rows in flow_stats.items():
        fid = flows.get(sid)
        if not fid:
            continue
        f = flats[fid]
        run, prev = 0, None
        for row in sorted(rows or [], key=lambda r: _secs(r.get("start"))):
            t = _secs(row.get("start"))
            flowing = (row.get("min") or 0) > FLOWING
            if flowing:
                run = run + 1 if prev is not None and t - prev <= 3601 else 1  # hours in a row, no gap
                prev = t
            else:
                run, prev = 0, None
            f["flow_longest"] = max(f["flow_longest"], run)
            i = slot(t)
            if flowing and i >= 0:
                f["flow_hours"][i] += 1

    usage = getattr(ctl, "usage", None)
    usage_rows = usage.hours(start, end) if usage else []
    occupied = {(r["flat"], r["hour"]): r["occupied"] * 2 >= max(r["minutes"], 1) for r in usage_rows}

    # Hours in comfort or not, and the overnight baseload, from hourly means
    hourly_ids = {eid: (fid, what) for eid, (fid, what) in series.items() if what in ("temperature", "humidity", "co2", "power")}
    if period == "hour":
        hourly = {sid: rows for sid, rows in stats.items() if sid in hourly_ids}
    elif hourly_ids and end - start <= MAX_SPAN["day"]:
        hourly = await ctl.ha.send({
            "type": "recorder/statistics_during_period", "start_time": _iso(start), "end_time": _iso(end),
            "statistic_ids": sorted(hourly_ids), "period": "hour", "types": ["mean"],
        }, timeout=120) or {}
    else:
        hourly = {}
    zone = ZoneInfo(tz)
    night: dict[tuple, list] = {}
    for sid, rows in hourly.items():
        fid, what = hourly_ids[sid]
        f = flats[fid]
        for row in rows or []:
            v = row.get("mean")
            if v is None:
                continue
            ts = _secs(row.get("start"))
            i = slot(ts)
            if i < 0:
                continue
            occ = occupied.get((fid, int(ts)), True)  # before minutes were kept: counted
            if what == "temperature":
                f["hours"]["measured"][i] += 1
                if occ and v < lim["cold"]:
                    f["hours"]["cold"][i] += 1
                if occ and v > lim["hot"]:
                    f["hours"]["hot"][i] += 1
            elif what == "humidity" and v > lim["damp"]:
                f["hours"]["damp"][i] += 1
            elif what == "co2" and occ and v > lim["co2"]:
                f["hours"]["co2"][i] += 1
            elif what == "power" and NIGHT[0] <= datetime.fromtimestamp(ts, zone).hour < NIGHT[1]:
                night.setdefault((fid, i), []).append(v)
    for (fid, i), vals in night.items():
        flats[fid]["baseload"][i] = _r(sum(vals) / len(vals), 1)

    if usage_rows:
        for row in usage_rows:
            f = flats.get(row["flat"])
            i = slot(row["hour"])
            if not f or i < 0:
                continue
            f["minutes"][i] += row["minutes"]
            for k in FIELDS:
                f["usage"][k][i] += row[k]
    return {"floor": ctl.floor, "period": period, "start": start, "end": end, "buckets": bks, "flats": flats}
