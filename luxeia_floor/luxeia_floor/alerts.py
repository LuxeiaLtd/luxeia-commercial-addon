"""Each flat's alerts (docs/flat-rules.md › Alerts). Pure.

Conditions that must last a while before they count (too cold for an hour,
damp for six) are tracked in `conditions`: {key: when it began}, kept by the
controller between evaluations.
"""

from __future__ import annotations

from . import leak
from .state import parse_time

# id → (level, what's wrong for facilities, what to do, what the tenant sees or "")
TEXT = {
    "leak": ("red", "Leak detected under the shower; the water is off",
             "Check the flat. Turn the water back on once it's dry.",
             "Water was detected under your shower. The water to your flat has been turned off and building management have been told."),
    "water_off": ("amber", "The water is turned off", "Turn it back on if it shouldn't be off.",
                  "The water to your flat is turned off. Building management know."),
    "flood_quiet": ("red", "The leak sensor hasn't reported", "Check the sensor under the shower and replace its batteries.", ""),
    "flood_battery": ("amber", "The leak sensor's battery is low", "Replace its batteries.", ""),
    "flood_unplugged": ("red", "The leak sensor's probe is unplugged", "Plug the probe back in.", ""),
    "valve_offline": ("red", "The water valve isn't responding", "Check its power and Wi-Fi.", ""),
    "leak_guard": ("red", "The flat's leak guard isn't running", "Restart it from the flat's page.", ""),
    "too_cold": ("amber", "The flat is too cold", "Check the radiator.", ""),
    "too_hot": ("amber", "The flat is too hot", "Check the radiator and ventilation.", ""),
    "damp": ("amber", "The flat has been damp for hours", "Check the ventilation and boost it.",
             "Your flat is damp. Open a window or boost the ventilation."),
    "ventilation_offline": ("red", "The ventilation isn't responding", "Check the MVHR's power and its controller.", ""),
    "heating_offline": ("amber", "The radiator isn't responding", "Check its power and Wi-Fi.",
                        "Your radiator isn't responding. Building management have been told."),
    "presence_void": ("amber", "Someone is in an empty flat", "Check who's there.", ""),
    "devices_offline": ("amber", "Devices aren't responding", "Check their power.", ""),
    "not_found": ("amber", "Devices aren't set up in Home Assistant", "Run the commissioning tool for this flat.", ""),
}

ORDER = {"red": 0, "amber": 1}


def lasting(conditions: dict, key: str, active: bool, now: float, seconds: float) -> float | None:
    """When a condition began, if it has lasted `seconds`; updates `conditions`."""
    if not active:
        conditions.pop(key, None)
        return None
    began = conditions.setdefault(key, now)
    return began if now - began >= seconds else None


def evaluate(state: dict, rec: dict, settings: dict, conditions: dict, now: float, guard_running: bool | None = None) -> list[dict]:
    a = settings["alerts"]
    found: dict[str, float] = {}

    def add(key: str, since: float | None):
        if since is not None:
            found[key] = since

    lk = {**leak.new_state(), **(rec.get("leak") or {})}
    kind = leak.alert(lk)
    if kind:
        add(kind, lk["since"] or now)

    w = state["water"]
    seen = parse_time(w["sensor_seen"]) if w["sensor_seen"] else 0
    if seen:
        add("flood_quiet", lasting(conditions, "flood_quiet", now - seen >= a["flood_quiet_hours"] * 3600, now, 0))
    add("flood_battery", lasting(conditions, "flood_battery", w["sensor_battery"] is not None and w["sensor_battery"] < a["battery_low"], now, 0))
    add("valve_offline", lasting(conditions, "valve_offline", not w["online"], now, a["critical_offline_minutes"] * 60))
    if guard_running is False:
        add("leak_guard", lasting(conditions, "leak_guard", True, now, 120))
    else:
        conditions.pop("leak_guard", None)
    add("flood_unplugged", lasting(conditions, "flood_unplugged", bool(w.get("sensor_unplugged")), now, 0))

    t = state["environment"]["temperature"]
    hours = a["temperature_hours"] * 3600
    add("too_cold", lasting(conditions, "too_cold", bool(rec.get("occupied")) and t is not None and t < a["too_cold"], now, hours))
    add("too_hot", lasting(conditions, "too_hot", t is not None and t > a["too_hot"], now, hours))
    hum = state["environment"]["humidity"]
    add("damp", lasting(conditions, "damp", hum is not None and hum > a["damp_humidity"], now, a["damp_hours"] * 3600))
    add("ventilation_offline", lasting(conditions, "ventilation_offline", not state["ventilation"]["online"], now, a["critical_offline_minutes"] * 60))
    add("heating_offline", lasting(conditions, "heating_offline", not state["heating"]["online"], now, a["offline_minutes"] * 60))
    add("presence_void", lasting(conditions, "presence_void", not rec.get("occupied") and state["environment"]["presence"] is True, now, a["presence_void_minutes"] * 60))
    # Valve, ventilation and heating have their own alerts; other devices are counted
    add("devices_offline", lasting(conditions, "devices_offline", state["offline"] > 0, now, a["offline_minutes"] * 60))
    if state.get("missing"):
        add("not_found", now)

    out = []
    for key, since in found.items():
        level, text, do, tenant = TEXT[key]
        if key == "devices_offline":
            text = f"{state['offline']} device{'s' if state['offline'] != 1 else ''} not responding"
        if key == "not_found":
            text = f"{len(state['missing'])} device(s) not found in Home Assistant: {', '.join(state['missing'])}"
        out.append({"id": key, "level": level, "since": since, "text": text, "do": do, "tenant": tenant})
    return sorted(out, key=lambda x: (ORDER[x["level"]], x["since"]))
