"""A flat's sound and damp, kept by its floor (the owner, 22 December 2026, mock-ups approved): for
facilities only, never the tenant.

Sound: the room sensor's level (decibels, never a recording). During the building's quiet hours
(`sound.quiet_from` to `quiet_to`), above `sound.loud_db` is a loud spell; one lasting
`sound.loud_minutes` is the amber `loud_night` alert (no phone alert unless the building chooses) and
is logged with when it began, how long and the loudest it got. Tonight's levels are kept every
10 minutes from 6pm, for the Sound card's chart.

Damp: each day's hours above `air.humidity_high`, its longest stretch, the coldest the room got and
the fresh air's boosts after a shower, kept 40 days here; the site controller keeps a year of them
(`damp.py`) as evidence if mould is reported.

Pure apart from the clock and the record it's given.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KEEP_DAYS = 40
TONIGHT_STEP = 600  # the chart's points, every 10 minutes


def _local(now: float, tz: str) -> datetime:
    return datetime.fromtimestamp(now, ZoneInfo(tz or "Europe/London"))


def _minutes(hour, default: int) -> int:
    """An hour of the day (23, or "23:30") as minutes past midnight."""
    try:
        if isinstance(hour, (int, float)):
            return int(float(hour) * 60) % 1440
        h, m = str(hour).split(":")
        return int(h) * 60 + int(m)
    except (ValueError, TypeError):
        return default


def quiet_now(now: float, tz: str, settings: dict) -> bool:
    s = settings.get("sound") or {}
    a, b = _minutes(s.get("quiet_from", 23), 23 * 60), _minutes(s.get("quiet_to", 7), 7 * 60)
    d = _local(now, tz)
    m = d.hour * 60 + d.minute
    return (a <= m or m < b) if a > b else (a <= m < b)


def _evening_start(now: float, tz: str) -> float:
    """6pm: this evening's from 6pm, last night's until noon (facilities look in the morning)."""
    d = _local(now, tz)
    start = d.replace(hour=18, minute=0, second=0, microsecond=0)
    if d.hour < 12:
        start -= timedelta(days=1)
    return start.timestamp()


def track(rec: dict, env: dict, now: float, tz: str, settings: dict, boosted: bool = False) -> bool:
    """Updates the flat's sound and damp records from its readings now. True if something worth
    saving changed (a spell logged, a new day)."""
    changed = False
    last = float(rec.get("log_at") or now)
    dt = max(0.0, min(now - last, 600.0))  # a gap (a restart) counts at most 10 minutes
    rec["log_at"] = now
    day = _local(now, tz).date().isoformat()

    # --- sound ---
    db = env.get("sound")
    s = settings.get("sound") or {}
    if isinstance(db, (int, float)):
        db = float(db)
        start = _evening_start(now, tz)
        tonight = [p for p in rec.get("sound_tonight") or [] if p[0] >= start]
        slot = start + ((now - start) // TONIGHT_STEP) * TONIGHT_STEP
        if now >= start:
            if tonight and tonight[-1][0] == slot:
                tonight[-1][1] = max(tonight[-1][1], round(db, 1))
            else:
                tonight.append([slot, round(db, 1)])
        rec["sound_tonight"] = tonight[-80:]
        loud = quiet_now(now, tz, settings) and db >= float(s.get("loud_db", 70))
        spell = rec.get("sound_spell")
        if loud:
            if not spell:
                spell = rec["sound_spell"] = {"start": now, "peak": db, "quiet_since": None}
            spell["peak"] = max(spell["peak"], db)
            spell["quiet_since"] = None
            spell["last_loud"] = now
        elif spell:
            # A spell ends after 5 quiet minutes (a pause between songs isn't the end of a party)
            spell["quiet_since"] = spell.get("quiet_since") or now
            if now - spell["quiet_since"] >= 300:
                length = float(spell.get("last_loud") or now) - spell["start"]
                if length >= float(s.get("loud_minutes", 15)) * 60:
                    spells = rec.setdefault("sound_spells", [])
                    spells.append({"start": round(spell["start"]), "minutes": round(length / 60), "peak": round(spell["peak"])})
                    cut = now - KEEP_DAYS * 86400
                    rec["sound_spells"] = [x for x in spells if x["start"] >= cut][-60:]
                    changed = True
                rec["sound_spell"] = None

    # --- damp ---
    hum = env.get("humidity")
    temp = env.get("temperature")
    log = rec.setdefault("damp_log", {})
    if day not in log:
        log[day] = {"hours": 0.0, "longest": 0.0, "coldest": None, "boosts": 0}
        for old in sorted(log)[:-KEEP_DAYS]:
            del log[old]
        changed = True
    today = log[day]
    if isinstance(hum, (int, float)):
        high = float((settings.get("air") or {}).get("humidity_high", 70))
        if hum > high:
            today["hours"] = round(today["hours"] + dt / 3600, 3)
            rec["damp_stretch"] = float(rec.get("damp_stretch") or 0) + dt / 3600
            today["longest"] = round(max(today["longest"], rec["damp_stretch"]), 3)
        else:
            rec["damp_stretch"] = 0.0
    if isinstance(temp, (int, float)):
        today["coldest"] = temp if today["coldest"] is None else min(today["coldest"], temp)
    if boosted:
        today["boosts"] += 1
        changed = True
    return changed


def sound_view(rec: dict, env: dict, now: float, settings: dict) -> dict | None:
    """The Sound card's: the level now, tonight's levels, the loud spells (and one going on)."""
    if env.get("sound") is None and not rec.get("sound_spells"):
        return None
    s = settings.get("sound") or {}
    spell = rec.get("sound_spell")
    going = None
    if spell:
        going = {"start": round(spell["start"]), "minutes": round((now - spell["start"]) / 60), "peak": round(spell["peak"]), "now": True}
    return {"now": env.get("sound"), "tonight": rec.get("sound_tonight") or [], "spells": list(reversed(rec.get("sound_spells") or []))[:10],
            "going": going, "loud_db": s.get("loud_db", 70), "loud_minutes": s.get("loud_minutes", 15),
            "quiet_from": s.get("quiet_from", 23), "quiet_to": s.get("quiet_to", 7)}


def damp_view(rec: dict, env: dict) -> dict | None:
    """The Damp and mould card's: the last 30 days, newest last."""
    log = rec.get("damp_log") or {}
    if env.get("humidity") is None and not any(v["hours"] for v in log.values()):
        return None
    days = sorted(log)[-30:]
    return {"days": [{"date": d, **log[d]} for d in days]}
