"""The building's own policies, made by Luxeia (docs/policies.md › The building's own policies).

Each is a rule the floors follow by themselves, kept in the building setting `policies.custom` (a
list, sent to every floor like any setting). Luxeia creates, changes and deletes them; facilities
switch each on or off. Pure: checking and deciding only.

A policy:
  {"id": "night-setback", "name": "Night set-back", "on": True, "about": "…",
   "floors": [] (every floor) or ["1", "2"],
   "when": {"occupancy": "any" | "empty" | "occupied",
            "days": [] (every day) or [0..6] (Monday is 0),
            "from": "HH:MM" or "", "to": "HH:MM" or "" (both or neither; over midnight is fine),
            "reading": "" | "humidity_above" | "temperature_above" | "temperature_below" | "co2_above",
            "value": number},
   "do": {"heating": "" | "set" | "max", "heating_value": number,
          "ventilation": "" | a ventilation mode ("normal", "boost", "purge"; "background" where an MVHR has a low setting),
          "towel_rails": "" | "off"}}

Which wins, for a flat: building management's own setting, then the first policy in the list that
applies, then the empty-flat policies, then the tenant's choice; "at most" limits whatever results
(not building management's own setting). A tenant's boost still runs for its length.
"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

MAX_POLICIES = 30
OCCUPANCY = {"any": "any flat", "empty": "empty flats", "occupied": "occupied flats"}
READINGS = {"humidity_above": ("humidity", ">", "%", 30, 100, 5),
            "temperature_above": ("temperature", ">", "°", 5, 40, 0.5),
            "temperature_below": ("temperature", "<", "°", 0, 30, 0.5),
            "co2_above": ("co2", ">", " ppm", 400, 5000, 100)}
READING_WORDS = {"humidity_above": "humidity above", "temperature_above": "temperature above",
                 "temperature_below": "temperature below", "co2_above": "CO₂ above"}
MODE_WORDS = {"background": "Low", "normal": "Normal", "boost": "Boost", "purge": "Purge"}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "policy"


def check_one(p, taken: set[str]) -> tuple[dict | None, str]:
    """A policy made safe and complete, or why not (plain words)."""
    if not isinstance(p, dict):
        return None, "A policy must be filled in."
    name = " ".join(str(p.get("name") or "").split())[:60]
    if not name:
        return None, "Give the policy a name."
    pid = str(p.get("id") or "") or _slug(name)
    if not re.fullmatch(r"[a-z0-9-]{1,40}", pid):
        pid = _slug(name)
    base, n = pid, 2
    while pid in taken:
        pid, n = f"{base}-{n}", n + 1
    w = p.get("when") if isinstance(p.get("when"), dict) else {}
    d = p.get("do") if isinstance(p.get("do"), dict) else {}
    occ = w.get("occupancy") or "any"
    if occ not in OCCUPANCY:
        return None, f"{name}: choose which flats it's for."
    days = w.get("days") or []
    if not isinstance(days, list) or any(not isinstance(x, int) or isinstance(x, bool) or not 0 <= x <= 6 for x in days):
        return None, f"{name}: choose days from Monday to Sunday."
    start, end = str(w.get("from") or ""), str(w.get("to") or "")
    if bool(start) != bool(end) or (start and not (_TIME.match(start) and _TIME.match(end))):
        return None, f"{name}: give both times, like 23:00 to 06:00, or neither."
    if start and start == end:
        return None, f"{name}: the times can't be the same."
    reading = w.get("reading") or ""
    value = None
    if reading:
        if reading not in READINGS:
            return None, f"{name}: choose a reading."
        _, _, unit, lo, hi, _ = READINGS[reading]
        try:
            value = float(w.get("value"))
        except (TypeError, ValueError):
            return None, f"{name}: give the reading's level."
        if not lo <= value <= hi:
            return None, f"{name}: the level must be between {lo:g} and {hi:g}{unit}."
    heating = d.get("heating") or ""
    hval = None
    if heating:
        if heating not in ("set", "max"):
            return None, f"{name}: choose what it does to the heating."
        try:
            hval = round(float(d.get("heating_value")) * 2) / 2
        except (TypeError, ValueError):
            return None, f"{name}: give the heating's temperature."
        if not 5 <= hval <= 30:
            return None, f"{name}: the heating's temperature must be between 5° and 30°."
    vent = d.get("ventilation") or ""
    if vent and vent not in MODE_WORDS:
        return None, f"{name}: choose a ventilation setting."
    rails = d.get("towel_rails") or ""
    if rails not in ("", "off"):
        return None, f"{name}: towel rails can only be kept off."
    if not (heating or vent or rails):
        return None, f"{name}: choose at least one thing it does."
    floors = p.get("floors") or []
    if not isinstance(floors, list) or any(not isinstance(f, str) or not f or len(f) > 10 for f in floors):
        return None, f"{name}: choose its floors, or every floor."
    return {"id": pid, "name": name, "on": p.get("on", True) is not False, "about": str(p.get("about") or "")[:300],
            "floors": sorted(set(floors)),
            "when": {"occupancy": occ, "days": sorted(set(days)), "from": start, "to": end, "reading": reading, "value": value},
            "do": {"heating": heating, "heating_value": hval, "ventilation": vent, "towel_rails": rails}}, ""


def check(items) -> tuple[list[dict], list[str]]:
    if not isinstance(items, list):
        return [], ["The building's own policies must be a list."]
    if len(items) > MAX_POLICIES:
        return [], [f"At most {MAX_POLICIES} of the building's own policies."]
    out, problems, taken = [], [], set()
    for p in items:
        clean, why = check_one(p, taken)
        if why:
            problems.append(why)
        else:
            taken.add(clean["id"])
            out.append(clean)
    return out, problems


def summary(p: dict) -> str:
    """What a policy does, in plain words."""
    w, d = p["when"], p["do"]
    does = []
    if d["heating"] == "set":
        does.append(f"heating set to {d['heating_value']:g}°")
    elif d["heating"] == "max":
        does.append(f"heating at most {d['heating_value']:g}°")
    if d["ventilation"]:
        does.append(f"ventilation on {MODE_WORDS.get(d['ventilation'], d['ventilation'])}")
    if d["towel_rails"] == "off":
        does.append("towel rails kept off")
    when = [OCCUPANCY[w["occupancy"]] if w["occupancy"] != "any" else "every flat"]
    if p.get("floors"):
        when.append(("on floor " if len(p["floors"]) == 1 else "on floors ") + ", ".join(p["floors"]))
    if w["days"] and len(w["days"]) < 7:
        when.append(", ".join(DAYS[x] for x in w["days"]))
    if w["from"]:
        when.append(f"from {w['from']} to {w['to']}")
    if w["reading"]:
        _, _, unit, *_ = READINGS[w["reading"]]
        when.append(f"while {READING_WORDS[w['reading']]} {w['value']:g}{unit}")
    return f"{', '.join(does).capitalize()}: {', '.join(when)}."


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def local_time(now: float, tz: str) -> tuple[int, int]:
    """(weekday, minutes since midnight) in the building's own time."""
    try:
        t = datetime.fromtimestamp(now, ZoneInfo(tz or "Europe/London"))
    except Exception:
        t = datetime.fromtimestamp(now, ZoneInfo("UTC"))
    return t.weekday(), t.hour * 60 + t.minute


def applies(p: dict, occupied: bool, floor: str, readings: dict, weekday: int, minute: int, was_active: bool) -> bool:
    """Whether a policy applies to a flat now. A reading's condition holds until it's a band back
    (5% humidity, half a degree, 100 ppm), so a reading hovering at the level doesn't flap."""
    if not p.get("on", True):
        return False
    if p.get("floors") and floor not in p["floors"]:
        return False
    w = p["when"]
    if w["occupancy"] == "empty" and occupied or w["occupancy"] == "occupied" and not occupied:
        return False
    if w["from"]:
        a, b = _minutes(w["from"]), _minutes(w["to"])
        inside = a <= minute < b if a < b else (minute >= a or minute < b)
        # Over midnight, the morning belongs to the day it started
        day = weekday if (a < b or minute >= a) else (weekday - 1) % 7
        if not inside:
            return False
    else:
        day = weekday
    if w["days"] and day not in w["days"]:
        return False
    if w["reading"]:
        key, sign, _, _, _, band = READINGS[w["reading"]]
        v = readings.get(key)
        if v is None:
            return False
        level = float(w["value"])
        if was_active:
            level = level - band if sign == ">" else level + band
        return v > level if sign == ">" else v < level
    return True


def effects(policies: list[dict], occupied: bool, floor: str, readings: dict, weekday: int, minute: int,
            active_before: set[str]) -> dict:
    """What the policies that apply to a flat do: {"active": [ids], "heating": (kind, value, name),
    "max": (value, name), "ventilation": (mode, name), "towel_rails": name}. The first in the list
    wins each part."""
    out: dict = {"active": []}
    for p in policies or []:
        if not applies(p, occupied, floor, readings, weekday, minute, p["id"] in active_before):
            continue
        out["active"].append(p["id"])
        d = p["do"]
        if d["heating"] == "set" and "heating" not in out:
            out["heating"] = (d["heating_value"], p["name"])
        if d["heating"] == "max" and "max" not in out:
            out["max"] = (d["heating_value"], p["name"])
        if d["ventilation"] and "ventilation" not in out:
            out["ventilation"] = (d["ventilation"], p["name"])
        if d["towel_rails"] == "off" and "towel_rails" not in out:
            out["towel_rails"] = p["name"]
    return out
