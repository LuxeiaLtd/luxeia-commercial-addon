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


def flat_state(flat: Flat, fe: FlatEntities, states: dict, rec: dict, settings: dict, now: float) -> dict:
    lo, hi = rules.heating_limits(rec, settings)
    climate = _st(states, fe.climate)
    cattr = climate.get("attributes") or {}
    temp = _num(states, fe.temperature)
    if flat.heating == "climate":
        current = cattr.get("current_temperature", temp)
        heating_on = cattr.get("hvac_action") == "heating" if "hvac_action" in cattr else None
        heating_online = available(states, fe.climate)
    else:
        current = temp
        heating_on = _on(states, fe.heating_switch)
        heating_online = available(states, fe.heating_switch)

    relays = [bool(_on(states, e)) for e in fe.ventilation]
    vent_online = bool(fe.ventilation) and all(available(states, e) for e in fe.ventilation)
    lk = {**leak.new_state(), **(rec.get("leak") or {})}
    valve = _st(states, fe.valve).get("state")
    ov_h = rec.get("heating_override")
    ov_v = rec.get("ventilation_override")
    battery = _num(states, fe.flood_battery)
    return {
        "flat": flat.id,
        "occupied": bool(rec.get("occupied")),
        "lights": [
            {"circuit": i, "name": name, "on": _on(states, fe.lights[i]) if i < len(fe.lights) else None,
             "power": _num(states, fe.light_power[i]) if i < len(fe.light_power) else None}
            for i, name in enumerate(flat.lights)
        ],
        "heating": {
            "current": current,
            "target": rules.heating_target(rec, settings),
            "heating": heating_on,
            "min": lo,
            "max": hi,
            "step": settings["heating"]["step"],
            "override": ov_h,
            "online": heating_online,
        },
        "ventilation": {
            "mode": rules.mode_from_relays(relays, flat.ventilation) if vent_online else None,
            "modes": list((flat.ventilation.get("modes") or {}).keys()),
            "boost_until": rec.get("boost_until") if rec.get("boost_until", 0) > now else None,
            "override": ov_v,
            "online": vent_online,
        },
        "water": {
            "valve": valve if valve not in GONE else "unknown",
            "leak": bool(lk["wet"]),
            "latched": bool(lk["latched"]),
            "closed_by_facilities": bool(lk["closed_by_facilities"]),
            "flow": _num(states, fe.water_flow),
            "sensor_battery": battery,
            "sensor_unplugged": _on(states, fe.flood_unplugged) is True,
            "sensor_seen": seen(states, fe.flood_moisture, fe.flood_battery),
            "online": available(states, fe.valve),
        },
        "environment": {
            "temperature": temp,
            "humidity": _num(states, fe.humidity),
            "light": _num(states, fe.light_level),
            "presence": _on(states, fe.presence),
            "co2": _num(states, fe.co2),
        },
        "power": {
            **{name: _num(states, eid) for name, eid in fe.power.items()},
            "appliances": {name: _num(states, eid) for name, eid in fe.appliances.items()},
        },
        "offline": len(offline_devices(fe, states)),
        "devices": device_list(fe, states),
        "missing": list(fe.missing),
    }


TENANT_FIELDS = ("flat", "occupied", "lights", "heating", "ventilation", "water", "environment", "power", "alerts", "messages")


def tenant_view(state: dict) -> dict:
    """What a screen or tenant sees: no facilities-only detail."""
    out = {k: state[k] for k in TENANT_FIELDS if k in state}
    out["water"] = {k: state["water"][k] for k in ("valve", "leak", "latched")}
    out["alerts"] = [{"id": a["id"], "level": a["level"], "text": a["tenant"]} for a in state.get("alerts", []) if a.get("tenant")]
    out["environment"] = {k: v for k, v in state["environment"].items() if k != "presence"}
    return out
