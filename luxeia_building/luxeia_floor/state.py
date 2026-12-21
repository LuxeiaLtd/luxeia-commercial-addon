"""Home Assistant states → a flat's state as every app sees it
(docs/data-model.md › The flat's state). Pure."""

from __future__ import annotations

from datetime import datetime

from luxeia_site import Flat

from . import leak, rules
from .mapping import FlatEntities

GONE = ("unavailable", "unknown", "", None)


def _st(states: dict, eid: str) -> dict:
    return states.get(eid) or {} if eid else {}


def _num(states: dict, eid: str) -> float | None:
    v = _st(states, eid).get("state")
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def _on(states: dict, eid: str) -> bool | None:
    v = _st(states, eid).get("state")
    return None if v in GONE else v == "on"


def available(states: dict, eid: str) -> bool:
    return bool(eid) and _st(states, eid).get("state") not in GONE


def seen(states: dict, *eids: str) -> str:
    """The latest time any of these entities reported (HA's last_reported, else last_updated)."""
    times = []
    for e in eids:
        s = _st(states, e)
        t = s.get("last_reported") or s.get("last_updated") or s.get("last_changed")
        if t:
            times.append(t)
    return max(times) if times else ""


def parse_time(value: str) -> float:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return 0.0


def offline_devices(fe: FlatEntities, states: dict) -> list[str]:
    """Devices (not their parts) with nothing available. The Flood sleeps, so
    it's watched by how long since it reported instead (alerts.py)."""
    out = []
    for mac, d in fe.devices.items():
        if d["type"] in ("shelly_flood_gen4", "shelly_wall_display"):
            continue
        if d["entities"] and not any(available(states, e) for e in d["entities"]):
            out.append(d["name"])
    return out


def device_list(fe: FlatEntities, states: dict) -> list[dict]:
    """Each of the flat's devices for facilities (docs/devices.md): online, battery, firmware, and
    whether its maker has newer firmware (Home Assistant's update entity, where it has one)."""
    out = []
    for mac, d in fe.devices.items():
        ents = d["entities"]
        battery = next((_num(states, e) for e in ents if e.startswith("sensor.") and "battery" in e and _num(states, e) is not None), None)
        upd = _st(states, d.get("update", ""))
        uattr = upd.get("attributes") or {}
        sleepy = d["type"] in ("shelly_flood_gen4", "shelly_wall_display")
        online = any(available(states, e) for e in ents if not e.startswith("update.")) if ents else False
        out.append({"mac": mac, "name": d["name"], "type": d["type"], "model": d.get("model", ""),
                    "firmware": uattr.get("installed_version") or d.get("firmware", ""),
                    "latest": uattr.get("latest_version") or "", "update": upd.get("state") == "on",
                    "battery": battery, "online": online, "sleeps": sleepy})
    return sorted(out, key=lambda x: x["name"])


def is_towel_rail(eid: str, states: dict | None = None, settings: dict | None = None) -> bool:
    """A towel rail heats its rail, not the room: its range starts above anything a tenant can
    choose for the room (Studio 07's: 30 to 70°), or it's called a towel rail or heater."""
    if "towel" in eid.lower():
        return True
    attrs = (_st(states or {}, eid).get("attributes") or {})
    try:
        return float(attrs.get("min_temp")) > float(((settings or {}).get("heating") or {}).get("max", 30))
    except (TypeError, ValueError):
        return False


def room_heaters(fe: FlatEntities, states: dict | None = None, settings: dict | None = None) -> list[str]:
    return [c for c in (fe.climates or ([fe.climate] if fe.climate else [])) if not is_towel_rail(c, states, settings)]


def towel_rails(fe: FlatEntities, states: dict | None = None, settings: dict | None = None) -> list[str]:
    return [c for c in (fe.climates or ([fe.climate] if fe.climate else [])) if is_towel_rail(c, states, settings)]


def room_reading(fe: FlatEntities, states: dict) -> tuple[float | None, str]:
    """The room's own temperature (a room sensor, else the screen) and when it was read."""
    t = _st(states, fe.temperature)
    return _num(states, fe.temperature), (t.get("last_reported") or t.get("last_updated") or "")


def heating_kind(flat: Flat, fe: FlatEntities, states: dict | None = None, settings: dict | None = None) -> str:
    """How this flat is heated, from the devices it really has: "climate" (a heater Home
    Assistant controls), "relay" (its supply switched) or "" (nothing to heat with). Towel rails
    don't heat the room, so a flat with only a towel rail has no heating control."""
    if room_heaters(fe, states, settings) and (flat.heating == "climate" or not fe.heating_switch):
        return "climate"
    return "relay" if fe.heating_switch else ""


def flat_state(flat: Flat, fe: FlatEntities, states: dict, rec: dict, settings: dict, now: float, fx: dict | None = None) -> dict:
    """The flat as every app sees it: only what its own devices can do. A part it has no device
    for is left out (lights it hasn't, environment readings it has no sensor for) or None
    (heating, ventilation, water), so no app shows a control that does nothing."""
    lo, hi = rules.heating_limits(rec, settings)
    temp = _num(states, fe.temperature)
    kind = heating_kind(flat, fe, states, settings)
    if kind == "climate":
        # Several heaters are one heating control: heating if any is, online if any answers. The
        # room's own reading comes first: a heater's thermometer can read far from the room
        heaters = room_heaters(fe, states, settings)
        attrs = [(_st(states, c).get("attributes") or {}) for c in heaters]
        own = attrs[0].get("current_temperature")
        # The heater's reading, unless it's out from the room's (then the room's, as the floor does)
        current = temp if (own is None or rules.heater_by_room(own, temp, settings)) else own
        actions = [a["hvac_action"] for a in attrs if "hvac_action" in a]
        # Each heater as it really is (what it's set to can differ from the flat's temperature: worked
        # from the room's reading, it's held at standby while the room is warm enough), for facilities
        heater_list = [{"entity": c, "name": (a.get("friendly_name") or "Heater"), "set": a.get("temperature"), "reads": a.get("current_temperature"),
                        "mode": _st(states, c).get("state"), "online": available(states, c),
                        "by_room": rules.heater_by_room(a.get("current_temperature"), temp, settings)}
                       for c, a in zip(heaters, attrs)]
        heating_on = ("heating" in actions) if actions else None
        heating_online = any(available(states, c) for c in heaters)
    else:
        current = temp
        heating_on = _on(states, fe.heating_switch)
        heating_online = available(states, fe.heating_switch)
        heater_list = []

    rails = towel_rails(fe, states, settings)
    rail_attrs = [(_st(states, c).get("attributes") or {}) for c in rails]
    tr = settings.get("towel_rails") or {}
    towel = None if not rails else {
        # One control for the flat's towel rails (usually one): on if any is, its own reading
        "on": any(_st(states, c).get("state") not in ("off",) + GONE for c in rails) if any(available(states, c) for c in rails) else None,
        "reads": next((round(float(a["current_temperature"]), 1) for a in rail_attrs if a.get("current_temperature") is not None), None),
        # What it's set to, and the range it takes (facilities set it by hand in maintenance mode)
        "set": next((a["temperature"] for a in rail_attrs if a.get("temperature") is not None), None),
        "range": next(([a.get("min_temp"), a.get("max_temp")] for a in rail_attrs if a.get("max_temp") is not None), None),
        "until": rec.get("towel_until") if float(rec.get("towel_until") or 0) > now else None,
        "minutes": int(tr.get("minutes", 60)), "more": int(tr.get("extend_minutes", 30)),
        "online": any(available(states, c) for c in rails),
    }
    away = rec.get("away") if rules.away_on(rec, now) else None
    relays = [bool(_on(states, e)) for e in fe.ventilation]
    vent_online = bool(fe.ventilation) and all(available(states, e) for e in fe.ventilation)
    lk = {**leak.new_state(), **(rec.get("leak") or {})}
    valve = _st(states, fe.valve).get("state")
    ov_h = rec.get("heating_override")
    ov_v = rec.get("ventilation_override")
    battery = _num(states, fe.flood_battery)
    has_water = bool(fe.valve or fe.flood_moisture or fe.water_flow or fe.water_total)
    env = {"temperature": (fe.temperature, temp), "humidity": (fe.humidity, None), "light": (fe.light_level, None),
           "presence": (fe.presence, None), "co2": (fe.co2, None)}
    return {
        "flat": flat.id,
        "occupied": bool(rec.get("occupied")),
        # Maintenance mode (docs/maintenance-mode.md) and the building's own policies that apply now
        "maintenance": rec.get("maintenance") or None,
        "policies": list((fx or {}).get("active") or []),
        "lights": [
            {"circuit": i, "name": flat.lights[i] if i < len(flat.lights) else f"Light {i + 1}", "on": _on(states, eid),
             "power": _num(states, fe.light_power[i]) if i < len(fe.light_power) else None}
            for i, eid in enumerate(fe.lights)
        ],
        "heating": None if not kind else {
            "current": current,
            "target": rules.heating_target(rec, settings, fx, now),
            "heating": heating_on,
            "min": lo,
            "max": hi,
            "step": settings["heating"]["step"],
            "override": ov_h,
            "online": heating_online,
            **({"heaters": heater_list} if heater_list else {}),
        },
        "towel_rail": towel,
        # Going away (docs/flat-rules.md): until when, and whether the controls are in use just now
        "away": None if not away else {"back": away.get("back"), "warm_from": away.get("warm_from"),
                                       "controls_until": away.get("controls_until") if float(away.get("controls_until") or 0) > now else None,
                                       "since": away.get("since"), "by": away.get("by", "")},
        "ventilation": None if not fe.ventilation else {
            "mode": rules.mode_from_relays(relays, flat.ventilation) if vent_online else None,
            "modes": list((flat.ventilation.get("modes") or {}).keys()),
            "boost_until": rec.get("boost_until") if rec.get("boost_until", 0) > now else None,
            # How long a boost lasts in this building (a setting), so the button says so
            "boost_minutes": int((settings.get("ventilation") or {}).get("boost_minutes") or 30),
            "purge_until": rec.get("purge_until") if rec.get("purge_until", 0) > now else None,
            "purge_minutes": int((settings.get("ventilation") or {}).get("purge_minutes") or 20),
            "override": ov_v,
            "online": vent_online,
            # The summer bypass relay, where the MVHR has one: open or not, and who decides
            # ("open"/"closed" by building management, "auto" by the room's temperature, or "unit")
            **({"bypass": {"open": bool(relays[flat.ventilation["bypass"]]) if vent_online else None,
                           "set": ("open" if rec.get("bypass_override") is True else "closed" if rec.get("bypass_override") is False
                                   else "auto" if float((settings.get("ventilation") or {}).get("bypass_above") or 0) > 0 else "unit")}}
               if isinstance(flat.ventilation.get("bypass"), int) and flat.ventilation["bypass"] < len(relays) else {}),
        },
        "water": None if not has_water else {
            # None: no valve (a flat can have a leak sensor or a meter without one)
            "valve": None if not fe.valve else valve if valve not in GONE else "unknown",
            "leak": bool(lk["wet"]),
            "latched": bool(lk["latched"]),
            "closed_by_facilities": bool(lk["closed_by_facilities"]),
            "flow": _num(states, fe.water_flow),
            "sensor_battery": battery,
            "sensor_unplugged": _on(states, fe.flood_unplugged) is True,
            "sensor_seen": seen(states, fe.flood_moisture, fe.flood_battery),
            "online": available(states, fe.valve) if fe.valve else None,
            "sensor": bool(fe.flood_moisture),
            "meter": bool(fe.water_flow),
        },
        # Only the readings it has a sensor for
        "environment": {k: (v if v is not None else (_on(states, eid) if k == "presence" else _num(states, eid)))
                        for k, (eid, v) in env.items() if eid},
        "power": {
            **{name: _num(states, eid) for name, eid in fe.power.items()},
            "appliances": {name: _num(states, eid) for name, eid in fe.appliances.items()},
        },
        "offline": len(offline_devices(fe, states)),
        # Heaters (towel rails too) whose own fault sensor is on: for facilities, not the tenant
        "heater_faults": sorted({name for eid, name in fe.heater_faults.items() if _on(states, eid) is True}),
        "devices": device_list(fe, states),
        "missing": list(fe.missing),
    }


TENANT_FIELDS = ("flat", "occupied", "lights", "heating", "towel_rail", "away", "ventilation", "water", "environment", "power",
                 "alerts", "messages", "app")


def tenant_view(state: dict) -> dict:
    """What a screen or tenant sees: no facilities-only detail."""
    out = {k: state[k] for k in TENANT_FIELDS if k in state}
    w = state.get("water")
    out["water"] = {k: w[k] for k in ("valve", "leak", "latched")} if w and (w.get("valve") is not None or w.get("sensor")) else None
    out["alerts"] = [{"id": a["id"], "level": a["level"], "text": a["tenant"]} for a in state.get("alerts", []) if a.get("tenant")]
    out["environment"] = {k: v for k, v in (state.get("environment") or {}).items() if k != "presence"}
    if out.get("heating"):
        out["heating"] = {k: v for k, v in out["heating"].items() if k != "heaters"}
    return out
