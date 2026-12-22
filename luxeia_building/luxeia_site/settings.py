"""The building settings people can change (in the facilities app), each with
a sensible default from the site files, the range it may take, and plain
words for the screen. Nothing here is a question that has to be answered
before the building runs: every value has a default and can be changed.

Floor controllers get the changes over the site bus and keep the last ones
they were sent, so a floor runs to them without the site NUC.
"""

from __future__ import annotations

import copy

# (path, group, label, kind, min, max, step, unit, help)
SCHEMA: list[dict] = [
    {"path": "heating.min", "group": "Heating", "label": "Lowest a tenant can choose", "kind": "number", "min": 5, "max": 30, "step": 0.5, "unit": "°"},
    {"path": "heating.max", "group": "Heating", "label": "Highest a tenant can choose", "kind": "number", "min": 5, "max": 30, "step": 0.5, "unit": "°"},
    {"path": "heating.start", "group": "Heating", "label": "Set for a new tenancy", "kind": "number", "min": 5, "max": 30, "step": 0.5, "unit": "°"},
    {"path": "heating.room_reading", "group": "Heating", "label": "A flat's temperature is read from", "kind": "choice", "choices": [["heater", "Its panel heater"], ["sensor", "Its room sensor, else the screen"]]},
    {"path": "heating.thermostat", "group": "Heating", "label": "Heaters follow the reading of", "kind": "choice", "choices": [["auto", "Room, if a heater reads out"], ["room", "Always the room"], ["heater", "Each heater"]]},
    {"path": "heating.heater_error", "group": "Heating", "label": "A heater reads out by more than", "kind": "number", "min": 0.5, "max": 10, "step": 0.5, "unit": "°"},
    {"path": "heating.standby", "group": "Heating", "label": "A heater worked from the room's reading waits at (while the room is warm enough)", "kind": "number", "min": 5, "max": 16, "step": 0.5, "unit": "°"},
    {"path": "heating.reassert_minutes", "group": "Heating", "label": "Every heater is set again, even if it seems right, every", "kind": "number", "min": 5, "max": 240, "step": 5, "unit": "min"},
    {"path": "heating.void", "group": "Empty flats", "label": "Heating in an empty flat (frost and damp protection)", "kind": "number", "min": 5, "max": 20, "step": 0.5, "unit": "°"},
    {"path": "void_water", "group": "Empty flats", "label": "Water in an empty flat", "kind": "choice", "choices": [["open", "Left on"], ["closed", "Turned off"]]},
    {"path": "policies.void_heating", "group": "Policies", "label": "Set back the heating in an empty flat", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "policies.void_ventilation", "group": "Policies", "label": "Run the ventilation low in an empty flat", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "policies.void_towel_rails_off", "group": "Policies", "label": "Keep towel rails off in an empty flat", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "policies.void_lights_off", "group": "Policies", "label": "Switch the lights off when a flat goes empty", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "policies.heater_child_lock", "group": "Policies", "label": "Lock heaters' own buttons (child lock), where they have one", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "policies.towel_rail_timer", "group": "Policies", "label": "Towel rails run on a timer from the flat's screen (off when it ends)", "kind": "choice", "choices": [["on", "On"], ["off", "Off: left as the tenant sets them"]]},
    {"path": "policies.put_back", "group": "Policies", "label": "Put back changes made by hand to heaters and ventilation", "kind": "choice", "choices": [["on", "At once"], ["off", "Off: leave them until the building's own setting changes"]]},
    {"path": "policies.custom", "group": "Policies", "label": "The building's own policies", "kind": "policies"},
    {"path": "screens.match_display", "group": "Screens", "label": "A screen's set-up code must come from that flat's own Wall Display (as Home Assistant has it)", "kind": "choice",
     "choices": [["on", "On"], ["off", "Off: the network hides each screen's own address"]]},
    {"path": "towel_rails.minutes", "group": "Towel rails", "label": "A tap on the screen runs a towel rail for", "kind": "number", "min": 10, "max": 240, "step": 5, "unit": "min"},
    {"path": "towel_rails.extend_minutes", "group": "Towel rails", "label": "Each “more time” adds", "kind": "number", "min": 5, "max": 120, "step": 5, "unit": "min"},
    {"path": "towel_rails.max_minutes", "group": "Towel rails", "label": "A towel rail's timer runs at most", "kind": "number", "min": 30, "max": 720, "step": 15, "unit": "min"},
    {"path": "towel_rails.temperature", "group": "Towel rails", "label": "Switched on, a towel rail is set to", "kind": "number", "min": 30, "max": 70, "step": 1, "unit": "°"},
    {"path": "towel_rails.max_temperature", "group": "Towel rails", "label": "A towel rail is never above (brought down at once)", "kind": "number", "min": 30, "max": 75, "step": 1, "unit": "°"},
    {"path": "away.heating", "group": "Going away", "label": "Heating while a tenant is away", "kind": "number", "min": 5, "max": 20, "step": 0.5, "unit": "°"},
    {"path": "away.warm_hours", "group": "Going away", "label": "The heating comes back this long before they're back", "kind": "number", "min": 0, "max": 72, "step": 1, "unit": "hours"},
    {"path": "away.controls_minutes", "group": "Going away", "label": "“Use the controls” while away lasts", "kind": "number", "min": 10, "max": 480, "step": 5, "unit": "min"},
    {"path": "away.max_days", "group": "Going away", "label": "The furthest ahead a return date can be", "kind": "number", "min": 7, "max": 365, "step": 1, "unit": "days"},
    {"path": "maintenance_mode.hours", "group": "Maintenance mode", "label": "Maintenance mode is planned to last, unless people say", "kind": "number", "min": 0.25, "max": 72, "step": 0.25, "unit": "hours"},
    {"path": "maintenance_mode.max_hours", "group": "Maintenance mode", "label": "The longest maintenance mode can be planned for", "kind": "number", "min": 1, "max": 336, "step": 1, "unit": "hours"},
    {"path": "ventilation.boost_minutes", "group": "Ventilation", "label": "A tenant's boost lasts", "kind": "number", "min": 5, "max": 120, "step": 5, "unit": "min"},
    {"path": "ventilation.boost_max_minutes", "group": "Ventilation", "label": "Longest boost allowed", "kind": "number", "min": 5, "max": 240, "step": 5, "unit": "min"},
    {"path": "ventilation.purge_minutes", "group": "Ventilation", "label": "The MVHR runs a purge for (its own setting, for showing how long it runs)", "kind": "number", "min": 1, "max": 120, "step": 1, "unit": "min"},
    {"path": "ventilation.purge_pulse_seconds", "group": "Ventilation", "label": "A purge pulses its relay on for", "kind": "number", "min": 1, "max": 30, "step": 1, "unit": "s"},
    {"path": "ventilation.bypass_above", "group": "Ventilation", "label": "Open the summer bypass when a room is at or above (0: leave it to the unit)", "kind": "number", "min": 0, "max": 35, "step": 0.5, "unit": "°"},
    {"path": "alerts.too_cold", "group": "Alerts", "label": "Too cold, in an occupied flat, below", "kind": "number", "min": 5, "max": 20, "step": 0.5, "unit": "°"},
    {"path": "alerts.too_hot", "group": "Alerts", "label": "Too hot, above", "kind": "number", "min": 20, "max": 40, "step": 0.5, "unit": "°"},
    {"path": "alerts.temperature_hours", "group": "Alerts", "label": "Too cold or hot for at least", "kind": "number", "min": 0.25, "max": 24, "step": 0.25, "unit": "hours"},
    {"path": "alerts.damp_humidity", "group": "Alerts", "label": "Damp, humidity above", "kind": "number", "min": 50, "max": 95, "step": 1, "unit": "%"},
    {"path": "alerts.damp_hours", "group": "Alerts", "label": "Damp for at least", "kind": "number", "min": 0.5, "max": 48, "step": 0.5, "unit": "hours"},
    {"path": "alerts.flood_quiet_hours", "group": "Alerts", "label": "A leak sensor is silent after", "kind": "number", "min": 2, "max": 72, "step": 1, "unit": "hours"},
    {"path": "alerts.battery_low", "group": "Alerts", "label": "A leak sensor's battery is low below", "kind": "number", "min": 5, "max": 50, "step": 1, "unit": "%"},
    {"path": "alerts.critical_offline_minutes", "group": "Alerts", "label": "Water valve or ventilation not responding for", "kind": "number", "min": 1, "max": 120, "step": 1, "unit": "min"},
    {"path": "alerts.offline_minutes", "group": "Alerts", "label": "Other devices not responding for", "kind": "number", "min": 1, "max": 240, "step": 1, "unit": "min"},
    {"path": "alerts.heater_fault_minutes", "group": "Alerts", "label": "A heater reports a fault for", "kind": "number", "min": 1, "max": 240, "step": 1, "unit": "min"},
    {"path": "alerts.presence_void_minutes", "group": "Alerts", "label": "Someone in an empty flat for", "kind": "number", "min": 1, "max": 120, "step": 1, "unit": "min"},
    {"path": "alerts.running_minutes", "group": "Alerts", "label": "Water running with nobody home for", "kind": "number", "min": 1, "max": 240, "step": 1, "unit": "min"},
    {"path": "alerts.frost", "group": "Alerts", "label": "Frost risk, in an empty flat, below", "kind": "number", "min": 2, "max": 15, "step": 0.5, "unit": "°"},
    {"path": "alerts.void_lights_minutes", "group": "Alerts", "label": "Lights on in an empty flat for", "kind": "number", "min": 1, "max": 720, "step": 1, "unit": "min"},
    {"path": "alerts.maintenance_overdue_hours", "group": "Alerts", "label": "Maintenance mode left on past its planned end by", "kind": "number", "min": 0, "max": 48, "step": 0.25, "unit": "hours"},
    {"path": "alerts.screen_away_minutes", "group": "Alerts", "label": "A flat's screen not connected for (0: never say)", "kind": "number", "min": 0, "max": 1440, "step": 1, "unit": "min"},
    {"path": "alerts.welfare_days", "group": "Alerts", "label": "Welfare check: no movement or water in an occupied flat for (0: off)", "kind": "number", "min": 0, "max": 14, "step": 0.5, "unit": "days"},
    {"path": "flats.floor_in_number", "group": "Flats", "label": "Warn when a flat's number doesn't say its floor (like 'Room 1' instead of 'Flat 1.01')", "kind": "choice",
     "choices": [["on", "Warn"], ["off", "Don't warn"]]},
    {"path": "access.plain", "group": "Access", "label": "The facilities app's plain address (not encrypted; a fallback for when the internet is down)", "kind": "choice",
     "choices": [["on", "Allowed"], ["off", "Off: encrypted only"]]},
    {"path": "access.remote", "group": "Access", "label": "Opening the facilities app from outside the building (through Cloudflare's sign-in, once Luxeia has set it up)", "kind": "choice",
     "choices": [["on", "Allowed"], ["off", "Off: inside the building only"]]},
    {"path": "security.auto_watch", "group": "Security", "label": "When a tripwire is touched", "kind": "choice",
     "choices": [["on", "Go into Watch by itself"], ["off", "Only say so"]]},
    {"path": "security.sign_in_attempts", "group": "Security", "label": "Block an address from a floor's Home Assistant after this many wrong sign-ins (0: never)", "kind": "number", "min": 0, "max": 100, "step": 1, "unit": "tries"},
    {"path": "reports.electricity_price", "group": "Reports", "label": "Electricity price", "kind": "number", "min": 0, "max": 200, "step": 0.01, "unit": "p per kWh"},
    {"path": "reports.electricity_carbon", "group": "Reports", "label": "Electricity's carbon", "kind": "number", "min": 0, "max": 2, "step": 0.001, "unit": "kg CO₂e per kWh"},
    {"path": "reports.water_price", "group": "Reports", "label": "Water price, with sewerage", "kind": "number", "min": 0, "max": 50, "step": 0.01, "unit": "£ per m³"},
    {"path": "reports.water_carbon", "group": "Reports", "label": "Water's carbon", "kind": "number", "min": 0, "max": 5, "step": 0.001, "unit": "kg CO₂e per m³"},
    {"path": "reports.overheat", "group": "Reports", "label": "Overheating, in an occupied flat, above", "kind": "number", "min": 20, "max": 40, "step": 0.5, "unit": "°"},
    {"path": "air.co2_fresh", "group": "Air and sound", "label": "Fresh air, carbon dioxide below", "kind": "number", "min": 400, "max": 2000, "step": 50, "unit": "ppm"},
    {"path": "air.co2_stale", "group": "Air and sound", "label": "Stale air, carbon dioxide above", "kind": "number", "min": 600, "max": 5000, "step": 50, "unit": "ppm"},
    {"path": "air.pm25_good", "group": "Air and sound", "label": "Clean, fine dust (PM2.5) below", "kind": "number", "min": 1, "max": 100, "step": 1, "unit": "µg/m³"},
    {"path": "air.pm25_poor", "group": "Air and sound", "label": "Poor, fine dust (PM2.5) above", "kind": "number", "min": 5, "max": 500, "step": 1, "unit": "µg/m³"},
    {"path": "air.pm10_good", "group": "Air and sound", "label": "Clean, larger dust (PM10) below", "kind": "number", "min": 1, "max": 200, "step": 1, "unit": "µg/m³"},
    {"path": "air.pm10_poor", "group": "Air and sound", "label": "Poor, larger dust (PM10) above", "kind": "number", "min": 5, "max": 1000, "step": 1, "unit": "µg/m³"},
    {"path": "air.voc_look", "group": "Air and sound", "label": "Something new in the air, chemicals (VOC index) above", "kind": "number", "min": 100, "max": 500, "step": 10, "unit": ""},
    {"path": "air.nox_look", "group": "Air and sound", "label": "Worth a look, fumes (NOx index) above", "kind": "number", "min": 1, "max": 500, "step": 1, "unit": ""},
    {"path": "air.humidity_low", "group": "Air and sound", "label": "Dry, humidity below", "kind": "number", "min": 10, "max": 60, "step": 1, "unit": "%"},
    {"path": "air.humidity_high", "group": "Air and sound", "label": "Damp, humidity above", "kind": "number", "min": 50, "max": 95, "step": 1, "unit": "%"},
    {"path": "air.sound_quiet", "group": "Air and sound", "label": "Quiet, sound below", "kind": "number", "min": 20, "max": 80, "step": 1, "unit": "dB"},
    {"path": "air.sound_loud", "group": "Air and sound", "label": "Loud, sound above", "kind": "number", "min": 40, "max": 120, "step": 1, "unit": "dB"},
    {"path": "air.shower_rise", "group": "Air and sound", "label": "A shower: humidity up by this much within 10 minutes boosts the fresh air", "kind": "number", "min": 3, "max": 30, "step": 1, "unit": "%"},
    {"path": "air.shower_minutes", "group": "Air and sound", "label": "A shower's boost lasts at most", "kind": "number", "min": 10, "max": 180, "step": 5, "unit": "min"},
    {"path": "air.nudge_minutes", "group": "Air and sound", "label": "The screen suggests fresh air once the air's been stale or damp for", "kind": "number", "min": 2, "max": 120, "step": 1, "unit": "min"},
    {"path": "policies.shower_boost", "group": "Policies", "label": "Boost the fresh air by itself after a shower", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "policies.air_nudge", "group": "Policies", "label": "The flat's screen suggests fresh air when the air's stale", "kind": "choice", "choices": [["on", "On"], ["off", "Off"]]},
    {"path": "sound.quiet_from", "group": "Air and sound", "label": "Quiet hours start at", "kind": "number", "min": 0, "max": 23, "step": 1, "unit": ":00"},
    {"path": "sound.quiet_to", "group": "Air and sound", "label": "Quiet hours end at", "kind": "number", "min": 0, "max": 23, "step": 1, "unit": ":00"},
    {"path": "sound.loud_db", "group": "Air and sound", "label": "Loud during quiet hours, above", "kind": "number", "min": 40, "max": 100, "step": 1, "unit": "dB"},
    {"path": "sound.loud_minutes", "group": "Air and sound", "label": "for at least", "kind": "number", "min": 1, "max": 120, "step": 1, "unit": "min"},
    {"path": "screens.red_again_minutes", "group": "Screens", "label": "An urgent pop-up dismissed comes back every", "kind": "number", "min": 2, "max": 240, "step": 1, "unit": "min"},
    {"path": "screens.welcome_days", "group": "Screens", "label": "Welcome a new tenant on their screen for a tenancy begun in the last", "kind": "number", "min": 0, "max": 60, "step": 1, "unit": "days"},
    {"path": "screens.amber_again_minutes", "group": "Screens", "label": "Any other pop-up comes back at most every", "kind": "number", "min": 10, "max": 1440, "step": 5, "unit": "min"},
    {"path": "reports.co2_high", "group": "Reports", "label": "Stuffy, CO₂ above", "kind": "number", "min": 600, "max": 5000, "step": 50, "unit": "ppm"},
    {"path": "reports.high_use_percent", "group": "Reports", "label": "Flag a flat using more than the average by", "kind": "number", "min": 10, "max": 500, "step": 5, "unit": "%"},
    {"path": "reports.flow_hours", "group": "Reports", "label": "Possible leak: water running without a break for", "kind": "number", "min": 1, "max": 24, "step": 1, "unit": "hours"},
    {"path": "reports.void_energy_kwh_day", "group": "Reports", "label": "Flag an empty flat using more electricity than", "kind": "number", "min": 0, "max": 50, "step": 0.1, "unit": "kWh a day"},
    {"path": "reports.void_water_litres_day", "group": "Reports", "label": "Flag an empty flat using more water than", "kind": "number", "min": 0, "max": 500, "step": 1, "unit": "litres a day"},
]
BY_PATH = {s["path"]: s for s in SCHEMA}
# Settings no longer used: a building that saved one keeps its other settings (a purge is now a pulse,
# the MVHR running it for its own time, so there's no longest purge to allow)
RETIRED = {"ventilation.purge_max_minutes"}


def get(settings: dict, path: str):
    v = settings
    for part in path.split("."):
        v = v[part]
    return v


def put(settings: dict, path: str, value) -> None:
    parts = path.split(".")
    d = settings
    for part in parts[:-1]:
        d = d.setdefault(part, {})
    d[parts[-1]] = value


def check(settings: dict) -> list[str]:
    """Rules across settings, in plain words."""
    problems = []
    h = settings["heating"]
    if not h["min"] <= h["start"] <= h["max"]:
        problems.append("The heating for a new tenancy must be within the range a tenant can choose.")
    if h["void"] > h["min"] and (settings.get("policies") or {}).get("void_heating", "on") == "on":
        problems.append("An empty flat's heating can't be above the lowest a tenant can choose.")
    v = settings["ventilation"]
    if v["boost_minutes"] > v["boost_max_minutes"]:
        problems.append("A tenant's boost can't be longer than the longest boost allowed.")
    if settings["alerts"]["too_cold"] >= settings["alerts"]["too_hot"]:
        problems.append("Too cold must be below too hot.")
    mm = settings.get("maintenance_mode") or {}
    if mm and mm.get("hours", 0) > mm.get("max_hours", 72):
        problems.append("Maintenance mode's usual length can't be longer than the longest it can be planned for.")
    a = settings.get("air") or {}
    for low, high, words in (("co2_fresh", "co2_stale", "Fresh air"), ("pm25_good", "pm25_poor", "Clean fine dust"), ("pm10_good", "pm10_poor", "Clean larger dust"),
                             ("humidity_low", "humidity_high", "Dry"), ("sound_quiet", "sound_loud", "Quiet")):
        if low in a and high in a and a[low] >= a[high]:
            problems.append(f"{words} must be below the level above it.")
    if settings.get("void_water") not in ("open", "closed"):
        problems.append("An empty flat's water must be left on or turned off.")
    return problems


def apply(defaults: dict, changes: dict) -> tuple[dict, list[str]]:
    """The defaults with these changes ({path: value}), checked; or the problems."""
    out = copy.deepcopy(defaults)
    problems = []
    for path, value in (changes or {}).items():
        spec = BY_PATH.get(path)
        if not spec and path in RETIRED:
            continue
        if not spec:
            problems.append(f"There's no setting called {path}.")
            continue
        if spec["kind"] == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                problems.append(f"{spec['label']}: give a number.")
                continue
            if not spec["min"] <= value <= spec["max"]:
                problems.append(f"{spec['label']}: between {spec['min']:g} and {spec['max']:g}{' ' + spec['unit'] if spec['unit'] not in ('°', '%', '') else spec['unit']}.")
                continue
            value = int(value) if float(value).is_integer() and spec["step"] >= 1 else round(value, 2)
        elif spec["kind"] == "choice":
            if value not in [c[0] for c in spec["choices"]]:
                problems.append(f"{spec['label']}: choose one of the options.")
                continue
        elif spec["kind"] == "policies":
            from . import custom_policies
            value, why = custom_policies.check(value)
            if why:
                problems.extend(why)
                continue
        put(out, path, value)
    if not problems:
        problems = check(out)
    return out, problems


def changed(defaults: dict, current: dict) -> dict:
    """Only the settings that differ from the defaults ({path: value})."""
    return {s["path"]: get(current, s["path"]) for s in SCHEMA if get(current, s["path"]) != get(defaults, s["path"])}


def describe(before: dict, after: dict) -> list[str]:
    """Each change in plain words, for the log."""
    out = []
    for s in SCHEMA:
        a, b = get(before, s["path"]), get(after, s["path"])
        if a == b:
            continue
        if s["kind"] == "policies":
            out.extend(_describe_policies(a or [], b or []))
            continue
        if s["kind"] == "choice":
            names = dict(s["choices"])
            a, b = names.get(a, a), names.get(b, b)
            out.append(f"{s['label']}: {a} → {b}")
        else:
            unit = s["unit"] if s["unit"] in ("°", "%") else f" {s['unit']}"
            out.append(f"{s['label']}: {a:g}{unit} → {b:g}{unit}")
    return out


def _describe_policies(before: list, after: list) -> list[str]:
    """The building's own policies' changes, one line each, for the log."""
    from . import custom_policies
    a, b = {p["id"]: p for p in before}, {p["id"]: p for p in after}
    out = []
    for pid, p in b.items():
        if pid not in a:
            out.append(f"New building policy “{p['name']}” ({'on' if p['on'] else 'off'}): {custom_policies.summary(p)}")
        elif a[pid] != p:
            if {**a[pid], "on": p["on"]} == p:
                out.append(f"The building's policy “{p['name']}” switched {'on' if p['on'] else 'off'}")
            else:
                out.append(f"The building's policy “{p['name']}” changed: {custom_policies.summary(p)}")
    for pid, p in a.items():
        if pid not in b:
            out.append(f"The building's policy “{p['name']}” deleted")
    if [p["id"] for p in before if p["id"] in b] != [p["id"] for p in after if p["id"] in a]:
        out.append("The building's own policies put in a new order")
    return out
