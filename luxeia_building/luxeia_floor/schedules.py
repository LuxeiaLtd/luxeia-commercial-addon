"""A flat's own schedules for its heating and towel rail, set from the students' phone app (the owner,
23 December 2026, docs/ui-kit/student-app.html).

rec["schedule"] = {
  "heating": {"on": True, "rest": 18.0,
              "periods": [{"days": [0, 1, 2, 3, 4], "from": "07:00", "to": "09:00", "target": 21.0}, ...]},
  "towel":   {"on": True,
              "slots": [{"days": [0, ..., 6], "at": "07:00", "minutes": 45, "temperature": 55.0, "on": True}, ...]},
}

Days are Monday 0 to Sunday 6, times the building's own. A schedule is the tenant's: it never goes past
the building's limits, and facilities' own setting, maintenance mode, the building's policies, going away
and an empty flat all come first (rules.heating_why, rules.towel_why). A tap on the screen or the phone
lasts until the schedule's next change (rec["target_at"], rec["towel_off_at"]).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

MOST_PERIODS = 6
MOST_SLOTS = 6


def _minutes(hhmm) -> int | None:
    try:
        h, m = str(hhmm).split(":")
        h, m = int(h), int(m)
    except (TypeError, ValueError):
        return None
    if not (0 <= h <= 24 and 0 <= m < 60) or h * 60 + m > 1440:
        return None
    return h * 60 + m


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _days(v) -> list[int] | None:
    if not isinstance(v, list) or not v:
        return None
    out = sorted({d for d in v if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6})
    return out if len(out) == len(set(v)) else None


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def clean_heating(data: dict, lo: float, hi: float, step: float) -> tuple[dict | None, str]:
    """A heating schedule checked: (the schedule, '') or (None, why not, in plain words)."""
    if not isinstance(data, dict):
        return None, "That schedule can't be read."
    periods = data.get("periods") or []
    if not isinstance(periods, list) or len(periods) > MOST_PERIODS:
        return None, f"A heating schedule has at most {MOST_PERIODS} warm times."

    def temp(v):
        t = _num(v)
        if t is None:
            return None
        t = round(round(t / step) * step, 2)
        return t if lo <= t <= hi else None

    rest = temp(data.get("rest"))
    if rest is None:
        return None, f"The rest of the day's temperature must be between {lo:g}° and {hi:g}°."
    out = []
    for p in periods:
        if not isinstance(p, dict):
            return None, "That schedule can't be read."
        days, a, b, t = _days(p.get("days")), _minutes(p.get("from")), _minutes(p.get("to")), temp(p.get("target"))
        if days is None:
            return None, "Choose at least one day for each warm time."
        if a is None or b is None or a >= b:
            return None, "Each warm time must end after it starts, on the same day."
        if t is None:
            return None, f"Each warm time's temperature must be between {lo:g}° and {hi:g}°."
        out.append({"days": days, "from": _hhmm(a), "to": _hhmm(b), "target": t})
    for d in range(7):
        spans = sorted((_minutes(p["from"]), _minutes(p["to"])) for p in out if d in p["days"])
        if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
            return None, "Two warm times overlap on the same day."
    return {"on": bool(data.get("on", True)), "rest": rest, "periods": out}, ""


def clean_towel(data: dict, most_minutes: int, most_temp: float) -> tuple[dict | None, str]:
    """A towel rail schedule checked: (the schedule, '') or (None, why not)."""
    if not isinstance(data, dict):
        return None, "That schedule can't be read."
    slots = data.get("slots") or []
    if not isinstance(slots, list) or len(slots) > MOST_SLOTS:
        return None, f"A towel rail schedule has at most {MOST_SLOTS} times."
    out = []
    for s in slots:
        if not isinstance(s, dict):
            return None, "That schedule can't be read."
        days, at, mins, t = _days(s.get("days")), _minutes(s.get("at")), _num(s.get("minutes")), _num(s.get("temperature"))
        if days is None:
            return None, "Choose at least one day for each time."
        if at is None or at >= 1440:
            return None, "Choose when each time starts."
        if mins is None or not 5 <= mins <= most_minutes:
            return None, f"A towel rail runs for 5 minutes to {most_minutes // 60:g} hours at a time." if most_minutes >= 60 \
                else f"A towel rail runs for at most {most_minutes} minutes at a time."
        if t is None or not 30 <= t <= most_temp:
            return None, f"A towel rail's temperature must be between 30° and {most_temp:g}°."
        out.append({"days": days, "at": _hhmm(at), "minutes": int(mins), "temperature": round(t), "on": bool(s.get("on", True)),
                    **({"name": str(s["name"])[:40]} if s.get("name") else {})})
    return {"on": bool(data.get("on", True)), "slots": out}, ""


def _local(now: float, tz: str) -> datetime:
    try:
        return datetime.fromtimestamp(now, ZoneInfo(tz or "Europe/London"))
    except Exception:
        return datetime.fromtimestamp(now, ZoneInfo("UTC"))


def _at(day: datetime, minutes: int) -> datetime:
    """The day's midnight plus so many minutes, as a real moment (across a clock change too)."""
    base = day.replace(hour=0, minute=0, second=0, microsecond=0)
    return (base + timedelta(minutes=minutes)).astimezone(day.tzinfo)


def _heating_at(h: dict, weekday: int, minute: int) -> float:
    for p in h.get("periods") or []:
        if weekday in p["days"] and _minutes(p["from"]) <= minute < _minutes(p["to"]):
            return float(p["target"])
    return float(h["rest"])


def _boundaries(h: dict, local: datetime, back: bool):
    """Every change of the heating schedule, newest first going back (or soonest first going on), up to a week."""
    found = []
    for k in range(0, 8):
        day = local - timedelta(days=k) if back else local + timedelta(days=k)
        for p in h.get("periods") or []:
            if day.weekday() in p["days"]:
                for m in (_minutes(p["from"]), _minutes(p["to"])):
                    found.append(_at(day, m))
    return found


def heating_now(rec: dict, tz: str, now: float) -> tuple[float, str] | None:
    """(the schedule's temperature now, why) when the flat's heating schedule is on and nothing the
    tenant tapped since its last change holds; else None."""
    h = ((rec.get("schedule") or {}).get("heating")) or {}
    if not h.get("on") or h.get("rest") is None:
        return None
    local = _local(now, tz)
    past = [b for b in _boundaries(h, local, True) if b <= local]
    last = max(past).timestamp() if past else 0.0
    if float(rec.get("target_at") or 0) >= last:
        return None  # the tenant's own choice since the last change, until the next one
    value = _heating_at(h, local.weekday(), local.hour * 60 + local.minute)
    return value, f"the tenant's heating schedule sets {value:g}° now"


def heating_next(rec: dict, tz: str, now: float) -> dict | None:
    """The schedule's next change: {"at": epoch, "target": °}, for the apps' "On your schedule: 18° at 11pm"."""
    h = ((rec.get("schedule") or {}).get("heating")) or {}
    if not h.get("on") or h.get("rest") is None:
        return None
    local = _local(now, tz)
    held = heating_now(rec, tz, now) is None  # the tenant's tap holds until the very next change
    here = _heating_at(h, local.weekday(), local.hour * 60 + local.minute)
    for b in sorted(x for x in _boundaries(h, local, False) if x > local):
        value = _heating_at(h, b.weekday(), b.hour * 60 + b.minute)
        if held or value != here:
            return {"at": b.timestamp(), "target": value}
    return None


def towel_now(rec: dict, tz: str, now: float) -> dict | None:
    """The towel rail schedule's time running now ({"until", "temperature", "at"}), unless the tenant
    turned the rail off since it started; else None."""
    tw = ((rec.get("schedule") or {}).get("towel")) or {}
    if not tw.get("on"):
        return None
    local = _local(now, tz)
    for k in (0, 1):  # one that started yesterday evening may still be running
        day = local - timedelta(days=k)
        for s in tw.get("slots") or []:
            if not s.get("on", True) or day.weekday() not in s["days"]:
                continue
            start = _at(day, _minutes(s["at"]))
            end = start + timedelta(minutes=int(s["minutes"]))
            if start <= local < end and float(rec.get("towel_off_at") or 0) < start.timestamp():
                return {"until": end.timestamp(), "temperature": float(s["temperature"]), "at": s["at"]}
    return None


def towel_next(rec: dict, tz: str, now: float) -> dict | None:
    """The towel rail schedule's next start: {"at": epoch, "minutes", "temperature"}."""
    tw = ((rec.get("schedule") or {}).get("towel")) or {}
    if not tw.get("on"):
        return None
    local = _local(now, tz)
    best = None
    for k in range(0, 8):
        day = local + timedelta(days=k)
        for s in tw.get("slots") or []:
            if s.get("on", True) and day.weekday() in s["days"]:
                start = _at(day, _minutes(s["at"]))
                if start > local and (best is None or start < best[0]):
                    best = (start, s)
    return None if not best else {"at": best[0].timestamp(), "minutes": int(best[1]["minutes"]), "temperature": float(best[1]["temperature"])}
