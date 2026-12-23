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


# In maintenance mode the building's limits don't apply (docs/maintenance-mode.md): any sensible setting
MANUAL_RANGE = (5.0, 35.0)


def heating_limits(rec: dict, settings: dict) -> tuple[float, float]:
    """The range the tenant may choose in (in maintenance mode, anything sensible)."""
    if in_maintenance(rec):
        return MANUAL_RANGE
    h = settings["heating"]
    hi = h["max"]
    ov = rec.get("heating_override") or {}
    if ov.get("max") is not None:
        hi = min(hi, float(ov["max"]))
    return float(h["min"]), float(hi)


def policy_on(settings: dict, name: str) -> bool:
    """The building's policies for empty flats (docs/policies.md); on unless switched off."""
    return (settings.get("policies") or {}).get(name, "on") != "off"


def heating_why(rec: dict, settings: dict, fx: dict | None = None, now: float = 0.0) -> tuple[float, str]:
    """What the radiator should be set to now, and why in plain words (for the log). `fx` is what
    the building's own policies do to this flat (custom_policies.effects)."""
    h = settings["heating"]
    fx = fx or {}
    ov = rec.get("heating_override") or {}
    if ov.get("target") is not None:
        return float(ov["target"]), f"building management set it to {float(ov['target']):g}°"
    if rec.get("occupied") and away_holding(rec, now):
        a = rec["away"]
        return float((settings.get("away") or {}).get("heating", 14)), f"the tenant is away until {a.get('back')} (Going away on the flat's screen)"
    if fx.get("heating"):
        value, why = float(fx["heating"][0]), f"the building's policy “{fx['heating'][1]}” sets it"
    elif not rec.get("occupied"):
        if policy_on(settings, "void_heating"):
            value, why = float(h["void"]), "the flat is empty and the policy “Set back the heating in an empty flat” is on"
        else:
            value, why = float(h["start"]), "the flat is empty, so it's kept at the temperature for a new tenancy"
    elif fx.get("schedule_heating"):
        # The tenant's own schedule (schedules.heating_now), within the building's limits
        lo, hi = heating_limits(rec, settings)
        value = min(max(float(fx["schedule_heating"][0]), lo), hi)
        why = fx["schedule_heating"][1]
    else:
        lo, hi = heating_limits(rec, settings)
        value = min(max(float(rec.get("target", h["start"])), lo), hi)
        why = "it's the tenant's choice" + (f", limited by building management to {hi:g}°" if ov.get("max") is not None and float(rec.get("target", 0)) > hi else "")
    if fx.get("max") and value > float(fx["max"][0]):
        value, why = float(fx["max"][0]), f"the building's policy “{fx['max'][1]}” allows at most {float(fx['max'][0]):g}°"
    return value, why


def heating_target(rec: dict, settings: dict, fx: dict | None = None, now: float = 0.0) -> float:
    """What the radiator should be set to now."""
    return heating_why(rec, settings, fx, now)[0]


# --- going away (docs/flat-rules.md › Going away) ---------------------------------------
# rec["away"] = {"back": "YYYY-MM-DD", "since": t, "warm_from": t, "controls_until": t, "by": "…"}

def away_on(rec: dict, now: float) -> bool:
    """The tenant has said they're away, and the heating isn't back for their return yet."""
    a = rec.get("away") or {}
    return bool(a) and now < float(a.get("warm_from") or 0)


def away_holding(rec: dict, now: float) -> bool:
    """Away, and nobody is using the controls just now ("Use the controls" on the away screen)."""
    return away_on(rec, now) and float((rec.get("away") or {}).get("controls_until") or 0) <= now


def towel_why(rec: dict, settings: dict, now: float, fx: dict | None = None) -> tuple[str | None, str]:
    """Whether the flat's towel rails should be on ("on"), off ("off") or left as they are (None),
    and why in plain words."""
    fx = fx or {}
    if fx.get("towel_rails"):
        return "off", f"the building's policy “{fx['towel_rails']}”"
    if not rec.get("occupied"):
        if policy_on(settings, "void_towel_rails_off"):
            return "off", "the flat is empty (the policy “Keep towel rails off in an empty flat”)"
        return None, ""
    if away_holding(rec, now):
        return "off", f"the tenant is away until {(rec.get('away') or {}).get('back')}"
    if float(rec.get("towel_until") or 0) > now:
        return "on", "a timer from the flat's screen is running"
    if fx.get("schedule_towel"):
        return "on", f"the tenant's towel rail schedule ({fx['schedule_towel']['at']})"
    if policy_on(settings, "towel_rail_timer"):
        return "off", "its timer has ended (the policy “Towel rails run on a timer from the flat's screen”)"
    return None, ""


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


def heater_by_room(heater_reading: float | None, room: float | None, settings: dict) -> bool:
    """Whether a heater is worked from the room's reading (heating.thermostat): "room" always,
    "heater" never, "auto" (the default) when its own reading is more than heating.heater_error
    out from the room's."""
    h = settings.get("heating") or {}
    mode = h.get("thermostat") or "auto"
    if room is None or mode == "heater":
        return False
    if mode == "room" or heater_reading is None:
        return mode == "room"
    return abs(float(heater_reading) - float(room)) > float(h.get("heater_error", 2))


def room_heater_setpoint(room: float | None, target: float, calling: bool, seconds_since_reading: float,
                         heater_reading: float | None, lo: float, hi: float, step: float = 1.0,
                         margin: float = 3.0, standby: float | None = None) -> float:
    """A heater worked from the room's own reading (heating.thermostat "room"): a heater's own
    thermometer sits low on its body and can read far from the room (Studio 07's panel heater read
    13° in a 22° room). When the room needs heat the heater is asked for a few degrees above what
    it reads, so it heats, and never more than that: if the floor stops, the heater stops by
    itself soon after. When it doesn't, the heater waits at `standby` (heating.standby, 7° unless
    changed), never its lowest (1° on the pilot's panel heaters: it looked broken, and guarded
    against nothing if the floor stopped). With no fresh room reading, the heater's own thermostat
    keeps the flat's temperature."""
    def fit(x: float) -> float:
        s = step if step and step > 0 else 1.0
        return max(lo, min(hi, round(round(x / s) * s, 2)))
    if room is None or seconds_since_reading > RELAY_MAX_BLIND_SECONDS:
        return fit(target)
    if not relay_should_heat(room, target, calling, seconds_since_reading):
        return fit(max(lo, standby if standby is not None else lo))
    base = heater_reading if heater_reading is not None else target
    return fit(max(target, base + margin))


def ventilation_why(rec: dict, ventilation: dict, now: float, settings: dict | None = None, fx: dict | None = None) -> tuple[str, str]:
    """override > boost > the building's own policies > void (background, unless that policy is
    off) > the template's default; and why, in plain words. A boost beats the empty-flat setting:
    staff boost an empty flat from its screen, and it goes back to background when the boost ends."""
    modes = ventilation.get("modes") or {}
    fx = fx or {}
    ov = rec.get("ventilation_override")
    if ov in modes:
        return ov, "building management set it"
    if rec.get("purge_pulse_until", 0) > now and "purge" in modes:
        # A purge (rapid air change: heat, odours, fumes): its relay pulsed for a few seconds, the
        # MVHR running it for its own set time after
        return "purge", "building management started a purge (the relay is pulsed, the MVHR runs it for its own time)"
    if rec.get("boost_until", 0) > now and "boost" in modes:
        src = rec.get("boost_from") or ""
        return "boost", f"a boost{' from ' + src if src else ''} is running"
    if fx.get("ventilation") and fx["ventilation"][0] in modes:
        return fx["ventilation"][0], f"the building's policy “{fx['ventilation'][1]}” sets it"
    if rec.get("shower_until", 0) > now and policy_on(settings or {}, "shower_boost") and "boost" in modes and not rec.get("boost_until", 0) > now:
        # Boosted by itself after a shower (policies.shower_boost), until the air's dry again
        return "boost", "a shower raised the humidity, so it's boosted until the air is dry again"
    if not rec.get("occupied") and policy_on(settings or {}, "void_ventilation") and "background" in modes:
        # Only an MVHR with a low setting has one to run in an empty flat
        return "background", "the flat is empty and the policy “Run the ventilation low in an empty flat” is on"
    return ventilation["default"], "it's the flat's usual setting"


def ventilation_mode(rec: dict, ventilation: dict, now: float, settings: dict | None = None, fx: dict | None = None) -> str:
    return ventilation_why(rec, ventilation, now, settings, fx)[0]


def in_maintenance(rec: dict) -> bool:
    """A flat in maintenance mode: the floor leaves its devices alone (leak shut-off apart)."""
    return bool(rec.get("maintenance"))


def relays_for(mode: str, ventilation: dict, count: int = 3, bypass: bool | None = None, have: list[bool] | None = None) -> list[bool]:
    """Which of the Pro 3's relays are on for a mode: exactly one, or none for a mode the MVHR runs
    with no contact closed (its relay is null). The summer bypass relay (ventilation["bypass"]) is
    its own setting beside the mode: `bypass` True or False, or None to leave it as it is (`have`)."""
    idx = (ventilation.get("modes") or {}).get(mode)
    out = [i == idx for i in range(count)]
    b = ventilation.get("bypass")
    if isinstance(b, int) and 0 <= b < count:
        out[b] = bool(bypass) if bypass is not None else bool((have or [False] * count)[b])
    return out


def bypass_why(rec: dict, ventilation: dict, room: float | None, open_now: bool, settings: dict | None = None,
               fx: dict | None = None) -> tuple[bool | None, str]:
    """The MVHR's summer bypass (incoming air routed around its heat exchanger, so warm indoor air
    doesn't warm cooler outdoor air): open, closed, or None to leave it to the unit and to people.
    Building management's choice for the flat first, then the building's policy, then the setting
    ventilation.bypass_above: open at or above that temperature, closed a degree below. With none set
    (0), the relay is kept off, so the MVHR unit decides by itself."""
    if not isinstance(ventilation.get("bypass"), int):
        return None, ""
    ov = rec.get("bypass_override")
    if ov in (True, False):
        return ov, "building management set it"
    fx = fx or {}
    if fx.get("bypass") and fx["bypass"][0] in (True, False):
        return fx["bypass"][0], f"the building's policy “{fx['bypass'][1]}” sets it"
    above = float(((settings or {}).get("ventilation") or {}).get("bypass_above") or 0)
    if above <= 0:
        # Left to the MVHR itself: Luxeia's relay stays off, so it doesn't hold the bypass open
        return False, "it's left to the MVHR unit itself (no temperature is set for the building to open it)"
    if room is None:
        return None, ""
    if room >= above:
        return True, f"the room is {room:g}°, at or above {above:g}° (the building's setting for the summer bypass)"
    if room <= above - 1:
        return False, f"the room is {room:g}°, below {above:g}° (the building's setting for the summer bypass)"
    return open_now, ""


def mode_from_relays(states: list[bool], ventilation: dict) -> str | None:
    """The mode the relays show, or None if they make no sense (two on). The bypass relay is its own
    setting, so it doesn't count."""
    b = ventilation.get("bypass")
    on = [i for i, s in enumerate(states) if s and i != b]
    modes = ventilation.get("modes") or {}
    if len(on) > 1:
        return None
    want = on[0] if on else None
    return next((m for m, i in modes.items() if i == want), None)


def going_void_changes(settings: dict) -> dict:
    """What a flat's record becomes when it goes void (overrides cleared)."""
    return {"occupied": False, "boost_until": 0, "purge_until": 0, "heating_override": None, "ventilation_override": None,
            "bypass_override": None, "away": None, "towel_until": 0}


def going_occupied_changes(settings: dict) -> dict:
    return {"occupied": True, "target": float(settings["heating"]["start"]), "boost_until": 0, "away": None, "towel_until": 0}


def shower(rec: dict, samples: list[tuple[float, float]], humidity: float | None, now: float, settings: dict) -> str:
    """The ventilation's boost after a shower (policies.shower_boost, the owner, 22 December 2026):
    started when the humidity rises air.shower_rise points within 10 minutes (or passes
    air.humidity_high), ended once it's back within 3 points of where it began, or after
    air.shower_minutes. `samples` are the last readings (time, humidity), oldest first. Changes
    `rec`; returns "start", "end" or ""."""
    a = settings.get("air") or {}
    if humidity is None:
        return ""
    if rec.get("shower_until", 0) > now:
        if not policy_on(settings, "shower_boost"):
            # Switched off by facilities: a boost already running stops too
            rec["shower_until"] = 0
            return "end"
        base = float(rec.get("shower_base") or 0)
        if humidity <= base + 3 and humidity < float(a.get("humidity_high", 70)):
            rec["shower_until"] = 0
            return "end"
        return ""
    if rec.get("shower_until"):
        rec["shower_until"] = 0
        return "end"
    if not policy_on(settings, "shower_boost") or not rec.get("occupied") or in_maintenance(rec) or rec.get("away") \
            or (rec.get("shower_stopped") and now - float(rec["shower_stopped"]) < 1800):
        return ""
    recent = [h for t, h in samples if now - t <= 600]
    if not recent:
        return ""
    low = min(recent)
    if humidity - low >= float(a.get("shower_rise", 8)) or (humidity >= float(a.get("humidity_high", 70)) and low < float(a.get("humidity_high", 70))):
        rec["shower_until"] = now + float(a.get("shower_minutes", 60)) * 60
        rec["shower_base"] = low
        return "start"
    return ""


def nudge(rec: dict, env: dict, conditions: dict, now: float, settings: dict, boosting: bool) -> dict | None:
    """The screen's fresh-air nudge (policies.air_nudge): the air stale (air.co2_stale) or damp
    (air.humidity_high) for air.nudge_minutes in an occupied flat that isn't boosting.
    `conditions` keeps when it began (the controller's, between evaluations)."""
    a = settings.get("air") or {}
    co2, hum = env.get("co2"), env.get("humidity")
    stale = co2 is not None and co2 >= float(a.get("co2_stale", 1000))
    damp = hum is not None and hum >= float(a.get("humidity_high", 70))
    if not policy_on(settings, "air_nudge") or not rec.get("occupied") or rec.get("away") or boosting or not (stale or damp):
        conditions.pop("nudge", None)
        return None
    began = conditions.setdefault("nudge", now)
    if now - began < float(a.get("nudge_minutes", 10)) * 60:
        return None
    return {"id": "air", "since": began, "why": "stale" if stale else "damp"}
