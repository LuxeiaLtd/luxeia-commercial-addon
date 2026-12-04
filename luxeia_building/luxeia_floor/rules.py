"""Flat rules: what each flat's heating and ventilation should be
(docs/flat-rules.md). Pure: decisions only, no I/O.

A flat's stored record (store.py) looks like:
  {"occupied": bool, "target": 20.0, "boost_until": 0,
   "heating_override": {"target": 18} | {"max": 21} | None,
   "ventilation_override": "boost" | None,
   "leak": {...leak.py's state...}}
"""

from __future__ import annotations

import math

# Hysteresis for a radiator switched by a relay (heating: relay)
RELAY_BAND = 0.3
# A relay-switched radiator isn't left on longer than this without a reading
RELAY_MAX_BLIND_SECONDS = 3 * 3600


def new_flat_record(settings: dict) -> dict:
    return {
        "occupied": False,
        "target": float(settings["heating"]["start"]),
        "boost_until": 0,
        "heating_override": None,
        "ventilation_override": None,
    }


def round_step(value: float, step: float) -> float:
    return round(math.floor(value / step + 0.5) * step, 2)


def heating_limits(rec: dict, settings: dict) -> tuple[float, float]:
    """The range the tenant may choose in."""
    h = settings["heating"]
    hi = h["max"]
    ov = rec.get("heating_override") or {}
    if ov.get("max") is not None:
        hi = min(hi, float(ov["max"]))
    return float(h["min"]), float(hi)


def policy_on(settings: dict, name: str) -> bool:
    """The building's policies for empty flats (docs/policies.md); on unless switched off."""
    return (settings.get("policies") or {}).get(name, "on") != "off"


def heating_target(rec: dict, settings: dict) -> float:
    """What the radiator should be set to now."""
    h = settings["heating"]
    if not rec.get("occupied"):
        return float(h["void"] if policy_on(settings, "void_heating") else h["start"])
    ov = rec.get("heating_override") or {}
    if ov.get("target") is not None:
        return float(ov["target"])
    lo, hi = heating_limits(rec, settings)
    return min(max(float(rec.get("target", h["start"])), lo), hi)


def tenant_may_set_heating(rec: dict) -> bool:
    return bool(rec.get("occupied")) and (rec.get("heating_override") or {}).get("target") is None


def relay_should_heat(current: float | None, target: float, on: bool, seconds_since_reading: float) -> bool:
    """Thermostat for a radiator switched by a relay, with a safety cut-off."""
    if current is None or seconds_since_reading > RELAY_MAX_BLIND_SECONDS:
        return False
    if current < target - RELAY_BAND:
        return True
    if current > target + RELAY_BAND:
        return False
    return on


def ventilation_mode(rec: dict, ventilation: dict, now: float, settings: dict | None = None) -> str:
    """override > boost > void (background, unless that policy is off) > the template's default.
    A boost beats the empty-flat setting: staff boost an empty flat from its screen, and it goes
    back to background when the boost ends."""
    modes = ventilation.get("modes") or {}
    ov = rec.get("ventilation_override")
    if ov in modes:
        return ov
    if rec.get("boost_until", 0) > now and "boost" in modes:
        return "boost"
    if not rec.get("occupied") and policy_on(settings or {}, "void_ventilation"):
        return "background" if "background" in modes else ventilation["default"]
    return ventilation["default"]


def relays_for(mode: str, ventilation: dict, count: int = 3) -> list[bool]:
    """Which of the Pro 3's relays are on for a mode: exactly one, or none
    for a mode the MVHR runs with no contact closed (its relay is null)."""
    idx = (ventilation.get("modes") or {}).get(mode)
    return [i == idx for i in range(count)]


def mode_from_relays(states: list[bool], ventilation: dict) -> str | None:
    """The mode the relays show, or None if they make no sense (two on)."""
    on = [i for i, s in enumerate(states) if s]
    modes = ventilation.get("modes") or {}
    if len(on) > 1:
        return None
    want = on[0] if on else None
    return next((m for m, i in modes.items() if i == want), None)


def going_void_changes(settings: dict) -> dict:
    """What a flat's record becomes when it goes void (overrides cleared)."""
    return {"occupied": False, "boost_until": 0, "heating_override": None, "ventilation_override": None}


def going_occupied_changes(settings: dict) -> dict:
    return {"occupied": True, "target": float(settings["heating"]["start"]), "boost_until": 0}
