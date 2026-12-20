"""A flat's electricity and water for its screen's Energy page: today, and each day of this week
and last, against the average occupied flat on the same floor today. From Home Assistant's own
statistics (report.build), worked out for the whole floor at once and kept for a few minutes, so
screens opening the page don't each ask Home Assistant."""

from __future__ import annotations

import time
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from . import report

KEEP_SECONDS = 300
DAYS = 14


def _day_totals(f: dict, n: int) -> tuple[list, list]:
    """Each day's kWh (the whole-flat meter, else lighting and sockets added up) and litres."""
    e = f.get("energy") or {}
    whole = e.get("whole_flat")
    parts = [k for k in e if k.startswith("light:") or k == "sockets"]
    kwh = []
    for i in range(n):
        if whole and whole[i] is not None:
            kwh.append(round(whole[i], 2))
        else:
            vals = [e[k][i] for k in parts if e[k][i] is not None]
            kwh.append(round(sum(vals), 2) if vals else None)
    water = [None if v is None else round(v, 1) for v in (f.get("water") or [None] * n)]
    return kwh, water


async def floor_figures(ctl) -> dict:
    """{flat: {"kwh": [...], "litres": [...]}, "_dates": [...]} for the last 14 days, cached."""
    cache = getattr(ctl, "_energy_cache", None)
    if cache and time.monotonic() - cache[0] < KEEP_SECONDS:
        return cache[1]
    zone = ZoneInfo(ctl.building.timezone)
    now = ctl.clock()
    today = datetime.fromtimestamp(now, zone).date()
    first = today - timedelta(days=DAYS - 1)
    start = datetime.combine(first, dtime(0, 0), zone).timestamp()
    rep = await report.build(ctl, start, now, "day")
    n = len(rep.get("buckets") or [])
    out = {"_dates": [(first + timedelta(days=i)).isoformat() for i in range(n)]}
    for fid, f in (rep.get("flats") or {}).items():
        kwh, litres = _day_totals(f, n)
        out[fid] = {"kwh": kwh, "litres": litres}
    ctl._energy_cache = (time.monotonic(), out)
    return out


async def for_flat(ctl, fid: str) -> dict:
    if not getattr(ctl, "looked_again", True):
        return {"ok": False, "error": "Your figures aren't ready yet. Try again in a minute."}
    try:
        figs = await floor_figures(ctl)
    except Exception:  # noqa: BLE001  (Home Assistant restarting, or slow: said, not guessed)
        return {"ok": False, "error": "Your figures can't be worked out just now. Try again in a minute."}
    mine = figs.get(fid)
    if not mine:
        return {"ok": False, "error": "There are no figures for this flat yet."}
    dates = figs["_dates"]
    others = [f for k, f in figs.items() if k not in ("_dates", fid)
              and (ctl.store.flats.get(k) or {}).get("occupied")]

    def avg(key: str):
        vals = [f[key][-1] for f in others if f[key] and f[key][-1] is not None]
        return round(sum(vals) / len(vals), 2 if key == "kwh" else 1) if vals else None

    return {"ok": True, "days": [{"date": d, "kwh": mine["kwh"][i], "litres": mine["litres"][i]} for i, d in enumerate(dates)],
            "average": {"kwh": avg("kwh"), "litres": avg("litres")}, "compared": len(others)}
