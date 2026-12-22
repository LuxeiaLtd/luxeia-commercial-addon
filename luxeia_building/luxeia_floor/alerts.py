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
    "leak_guard": ("red", "The flat's leak guard isn't running", "The floor's computer still shuts the water off on a leak. Ask Luxeia to restart the leak guard on the flat's water relay.", ""),
    "too_cold": ("amber", "The flat is too cold", "Check the radiator.", ""),
    "too_hot": ("amber", "The flat is too hot", "Check the radiator and ventilation.", ""),
    "damp": ("amber", "The flat has been damp for hours", "Check the ventilation and boost it.",
             "Your flat is damp. Open a window or boost the ventilation."),
    "ventilation_offline": ("red", "The ventilation isn't responding", "Check the MVHR's power and its controller.", ""),
    "heating_offline": ("amber", "The radiator isn't responding", "Check its power and Wi-Fi.",
                        "Your radiator isn't responding. Building management have been told."),
    "heater_fault": ("amber", "A heater reports a fault", "Switch it off at the wall for a minute and back on. If the fault comes back, it needs repairing or replacing.", ""),
    "presence_void": ("amber", "Someone is in an empty flat", "Check who's there.", ""),
    "water_running": ("red", "Water has been running with nobody home", "Check for a tap left on or a leak. It can turn the water off by itself if nobody responds.",
                      "Water has been running for a while with nobody detected at home. Building management have been told."),
    "frost": ("red", "An empty flat is cold enough for pipes to freeze", "Check the radiator and that the window is shut.", ""),
    "lights_void": ("amber", "Lights left on in an empty flat", "Switch them off from the flat's page.", ""),
    "welfare": ("amber", "No sign of anyone in an occupied flat for days", "Check the tenant is all right, or that they're away.", ""),
    "devices_offline": ("amber", "Devices aren't responding", "Check their power.", ""),
    "maintenance_overdue": ("amber", "Still in maintenance mode, past its planned end",
                            "If the work is done, end maintenance mode on the flat's page so the building takes over again. If not, extend it.", ""),
    # The flat's screen (signin.py, gateway.py): someone typing Home Assistant passwords on it,
    # Home Assistant blocking it for that, or it not connected at all
    "screen_sign_in": ("amber", "Someone tried to sign in to Home Assistant on the flat's screen",
                       "The screen still works. Someone opened its settings and typed a Home Assistant address and a password. "
                       "Check it shows the flat's page and speak to the tenant: after a few more wrong tries Home Assistant blocks it.", ""),
    "screen_blocked": ("red", "The flat's screen was blocked after too many wrong sign-ins on it",
                       "Someone typed wrong Home Assistant passwords on the screen, so Home Assistant blocked it. It carries on until it "
                       "restarts, then can't open. Speak to the tenant, then press Let the screen back in: the floor's Home Assistant "
                       "restarts (about a minute; the flats keep their leak protection).", ""),
    "screen_away": ("amber", "The flat's screen isn't connected",
                    "Check it has power and shows the flat's page. If its settings were changed, set its Home Assistant address back "
                    "to the floor's screen page (the installer handbook says how), or set it up again from this page.", ""),
    "loud_night": ("amber", "Loud during quiet hours",
                   "Levels only: nothing is recorded. Speak to the tenant if it carries on, or raise a job.", ""),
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


def evaluate(state: dict, rec: dict, settings: dict, conditions: dict, now: float, guard_running: bool | None = None,
             screen: dict | None = None) -> list[dict]:
    """`screen`: the flat's screen as the floor sees it (Controller.screen_facts): its address,
    wrong sign-ins on it, a block, or since when it hasn't been connected."""
    a = settings["alerts"]
    found: dict[str, float] = {}

    def add(key: str, since: float | None):
        if since is not None:
            found[key] = since

    lk = {**leak.new_state(), **(rec.get("leak") or {})}
    kind = leak.alert(lk)
    if kind:
        add(kind, lk["since"] or now)

    # Only the devices the flat has: a part it hasn't is None or left out (state.flat_state)
    w = state.get("water") or {}
    env = state.get("environment") or {}
    seen = parse_time(w["sensor_seen"]) if w.get("sensor_seen") else 0
    if seen:
        add("flood_quiet", lasting(conditions, "flood_quiet", now - seen >= a["flood_quiet_hours"] * 3600, now, 0))
    add("flood_battery", lasting(conditions, "flood_battery", w.get("sensor_battery") is not None and w["sensor_battery"] < a["battery_low"], now, 0))
    add("valve_offline", lasting(conditions, "valve_offline", w.get("valve") is not None and not w.get("online"), now, a["critical_offline_minutes"] * 60))
    if guard_running is False:
        add("leak_guard", lasting(conditions, "leak_guard", True, now, 120))
    else:
        conditions.pop("leak_guard", None)
    add("flood_unplugged", lasting(conditions, "flood_unplugged", bool(w.get("sensor_unplugged")), now, 0))

    t = env.get("temperature")
    hours = a["temperature_hours"] * 3600
    add("too_cold", lasting(conditions, "too_cold", bool(rec.get("occupied")) and t is not None and t < a["too_cold"], now, hours))
    add("too_hot", lasting(conditions, "too_hot", t is not None and t > a["too_hot"], now, hours))
    hum = env.get("humidity")
    add("damp", lasting(conditions, "damp", hum is not None and hum > a["damp_humidity"], now, a["damp_hours"] * 3600))
    add("ventilation_offline", lasting(conditions, "ventilation_offline", bool(state.get("ventilation")) and not state["ventilation"]["online"], now, a["critical_offline_minutes"] * 60))
    add("heating_offline", lasting(conditions, "heating_offline", bool(state.get("heating")) and not state["heating"]["online"], now, a["offline_minutes"] * 60))
    # A heater saying it has a fault (its own sensor), lasting a few minutes so a blip isn't an alert
    add("heater_fault", lasting(conditions, "heater_fault", bool(state.get("heater_faults")), now, a.get("heater_fault_minutes", 5) * 60))
    add("presence_void", lasting(conditions, "presence_void", not rec.get("occupied") and env.get("presence") is True, now, a["presence_void_minutes"] * 60))
    # Water running on and on with nobody detected (a tap left on, or a leak the shower sensor can't see)
    flow = w.get("flow")
    presence = env.get("presence")
    add("water_running", lasting(conditions, "water_running", bool(flow) and flow > 0 and presence is not True, now, a["running_minutes"] * 60))
    # An empty flat cold enough to freeze (an occupied one is "too cold")
    add("frost", lasting(conditions, "frost", not rec.get("occupied") and t is not None and t < a["frost"], now, hours))
    # Lights on in an empty flat with nobody there
    lit = any(l.get("on") for l in state.get("lights", []))
    add("lights_void", lasting(conditions, "lights_void", not rec.get("occupied") and lit and presence is not True, now, a["void_lights_minutes"] * 60))
    # An occupied flat with no movement and no water for days: the tenant may need help
    life = rec.get("last_life")
    if rec.get("occupied") and life and a["welfare_days"] and now - life >= a["welfare_days"] * 86400:
        add("welfare", life + a["welfare_days"] * 86400)
    # Valve, ventilation and heating have their own alerts; other devices are counted
    add("devices_offline", lasting(conditions, "devices_offline", state["offline"] > 0, now, a["offline_minutes"] * 60))
    if state.get("missing"):
        add("not_found", now)
    sc = screen or {}
    if sc.get("blocked"):
        add("screen_blocked", sc["blocked"])
    elif sc.get("tried"):
        add("screen_sign_in", sc["tried"])
    away = float(a.get("screen_away_minutes", 15) or 0) * 60
    if away and sc.get("away_since") and now - sc["away_since"] >= away:
        add("screen_away", sc["away_since"] + away)
    # Loud during the building's quiet hours for a while (logbook.py keeps the spell)
    spell = rec.get("sound_spell")
    so = settings.get("sound") or {}
    if spell and now - spell["start"] >= float(so.get("loud_minutes", 15)) * 60:
        add("loud_night", spell["start"])
    # Maintenance mode left on past its planned end: someone may have forgotten it
    mm = rec.get("maintenance") or {}
    if mm.get("until"):
        late = mm["until"] + float(a.get("maintenance_overdue_hours", 0) or 0) * 3600
        if now >= late:
            add("maintenance_overdue", late)

    out = []
    for key, since in found.items():
        level, text, do, tenant = TEXT[key]
        if key == "devices_offline":
            text = f"{state['offline']} device{'s' if state['offline'] != 1 else ''} not responding"
        if key == "leak" and w.get("valve") is None:
            # No valve to turn off: someone has to (docs/leak-protection.md)
            text = "Leak detected under the shower; this flat has no water valve, so the water is still on"
            do = "Go now and turn the water off at the flat's stopcock. Clear the alert once it's dry."
            tenant = "Water was detected under your shower. Building management have been told."
        if key == "heater_fault":
            names = state["heater_faults"]
            text = f"{names[0]} reports a fault" if len(names) == 1 else f"{len(names)} heaters report a fault: {', '.join(names)}"
        if key == "loud_night":
            text = (f"Loud during quiet hours: above {so.get('loud_db', 70)} dB for {round((now - spell['start']) / 60)} minutes, "
                    f"loudest {round(spell['peak'])} dB. Levels only: nothing is recorded")
        if key == "not_found":
            text = f"{len(state['missing'])} device(s) not found in Home Assistant: {', '.join(state['missing'])}"
        item = {"id": key, "level": level, "since": since, "text": text, "do": do, "tenant": tenant}
        if key in ("screen_blocked", "screen_sign_in") and sc.get("address"):
            item["address"] = sc["address"]  # what Let the screen back in sends
            if key == "screen_sign_in" and sc.get("count"):
                item["text"] = f"Someone tried to sign in to Home Assistant on the flat's screen ({sc['count']} wrong {'try' if sc['count'] == 1 else 'tries'})"
        out.append(item)
    return sorted(out, key=lambda x: (ORDER[x["level"]], x["since"]))
