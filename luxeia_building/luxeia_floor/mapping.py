"""Home Assistant's registries → which entities belong to which flat, and what
each does (docs/data-model.md › Mapping onto Home Assistant).

Devices are matched by MAC address (the device registry's connections),
never by name: names are for people, the MAC is what's trusted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from luxeia_site import Building, Flat, normalise_mac
from luxeia_site.areas import fold_parts, is_spare


@dataclass
class FlatEntities:
    flat: str
    lights: list[str] = field(default_factory=list)
    light_power: list[str] = field(default_factory=list)
    ventilation: list[str] = field(default_factory=list)  # relay 0, 1, 2
    # The MVHR's relays recognised by their names in Home Assistant ("Boost", "Purge", "Bypass"):
    # what each does, in place of the template's (rules.relays_for), or {} to use the template's
    vent: dict = field(default_factory=dict)
    flood_moisture: str = ""
    flood_battery: str = ""
    flood_unplugged: str = ""
    valve: str = ""
    water_flow: str = ""
    climate: str = ""        # the first heater; every one is in climates
    climates: list[str] = field(default_factory=list)
    heater_faults: dict[str, str] = field(default_factory=dict)  # a heater's "problem" sensor → the heater's name
    # A heater's own buttons' lock (Tuya Local's "Child lock", a lock or a switch) → the heater's name
    child_locks: dict[str, str] = field(default_factory=dict)
    screen_address: str = ""  # the flat's Wall Display's own address, from Home Assistant (its configuration URL)
    heating_switch: str = ""
    temperature: str = ""
    humidity: str = ""
    light_level: str = ""
    presence: str = ""
    power: dict[str, str] = field(default_factory=dict)  # sockets, whole_flat → sensor
    appliances: dict[str, str] = field(default_factory=dict)  # fridge → sensor
    # Meters for reports (reports.md): kWh that only ever rise, and the water meter
    energy: dict[str, str] = field(default_factory=dict)  # whole_flat, sockets, light:0…, appliance:fridge → sensor
    water_total: str = ""
    co2: str = ""
    devices: dict[str, dict] = field(default_factory=dict)  # MAC → {type, device_id, entities}
    missing: list[str] = field(default_factory=list)  # "3.04 Water valve (A8:…)"

    def all_entities(self) -> set[str]:
        out: set[str] = set()
        for d in self.devices.values():
            out.update(d["entities"])
        return out


def _order(entity: dict) -> tuple:
    """Output number from a unique id like 'a8032a000001-switch:2' or '…-em1:1-power'."""
    m = re.search(r":(\d+)", entity.get("unique_id") or "")
    return (int(m.group(1)) if m else 0, entity.get("unique_id") or entity["entity_id"])


def _dc(entity: dict, states: dict) -> str:
    st = states.get(entity["entity_id"]) or {}
    return (
        (st.get("attributes") or {}).get("device_class")
        or entity.get("device_class")
        or entity.get("original_device_class")
        or ""
    )


def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def _pick(ents: list[dict], states: dict, domain: str, device_class: str | None = None) -> list[str]:
    out = [e for e in ents if _domain(e["entity_id"]) == domain and (device_class is None or _dc(e, states) == device_class)]
    return [e["entity_id"] for e in sorted(out, key=_order)]


def _first(ents, states, domain, *classes) -> str:
    for c in classes:
        found = _pick(ents, states, domain, c)
        if found:
            return found[0]
    return ""


def device_macs(device: dict) -> set[str]:
    out = set()
    for conn in device.get("connections") or []:
        if len(conn) == 2 and conn[0] in ("mac", "network_mac", "bluetooth"):
            m = normalise_mac(conn[1])
            if m:
                out.add(m)
    # Some integrations only put the MAC in an identifier
    for ident in device.get("identifiers") or []:
        m = normalise_mac(ident[-1] if ident else "")
        if m:
            out.add(m)
    return out


def _words(entity: dict, states: dict) -> str:
    """Everything an entity is called, in lower case: its name, the part it belongs to, its id."""
    st = (states.get(entity["entity_id"]) or {}).get("attributes") or {}
    return " ".join(str(x or "") for x in (entity.get("name"), entity.get("original_name"), st.get("friendly_name"),
                                          entity["entity_id"])).lower().replace("_", " ")


VENT_FUNCTIONS = ("boost", "purge", "bypass")


def _vent_function(entity: dict, states: dict) -> str:
    """Which of boost, purge or bypass a relay is, from the most particular thing it's called: its own
    name, its channel's name, its friendly name, then its id. A name that mentions more than one
    (a controller called "MVHR (bypass, boost, purge)") says nothing about which relay is which."""
    st = (states.get(entity["entity_id"]) or {}).get("attributes") or {}
    for text in (entity.get("name"), entity.get("original_name"), st.get("friendly_name"), entity["entity_id"]):
        words = str(text or "").lower().replace("_", " ")
        hits = [fn for fn in VENT_FUNCTIONS if re.search(rf"\b{fn}", words)]
        if len(hits) == 1:
            return hits[0]
    return ""


def vent_by_name(relays: list[str], ents: list[dict], states: dict) -> dict:
    """The MVHR's relays by what they're called in Home Assistant (the owner's pilot, 20 December
    2026: one relay is Boost, one Purge, one the summer Bypass; all off is normal running). Only
    names decide once any relay is named: Studio 05's Boost once switched its Bypass on (21 December
    2026), as the layout's guessed order (boost, purge, bypass) isn't its Shelly's (bypass, boost,
    purge). Two relays claiming the same name is a mistake, said and not guessed. With no names at
    all, {}: the building's template says which relay does what."""
    by_id = {e["entity_id"]: e for e in ents}
    found: dict[str, int] = {}
    clash = []
    for i, eid in enumerate(relays):
        fn = _vent_function(by_id.get(eid) or {"entity_id": eid}, states)
        if not fn:
            continue
        if fn in found:
            clash.append(fn)
        found[fn] = i
    if not found:
        return {}
    if clash:
        return {"modes": {"normal": None}, "default": "normal", "named": True,
                "problem": f"two of its ventilation relays are called {clash[0]} in Home Assistant"}
    modes: dict = {"normal": None}
    for fn in ("boost", "purge"):
        if fn in found:
            modes[fn] = found[fn]
    return {"modes": modes, "default": "normal", **({"bypass": found["bypass"]} if "bypass" in found else {}), "named": True}


def address_of(device: dict) -> str:
    """A device's own address on the network, from its configuration URL in Home Assistant
    (a Shelly's is http://<its address>/)."""
    from luxeia_site.areas import url_host

    return url_host(device.get("configuration_url"))


def map_flat(flat: Flat, devices: list[dict], entities: list[dict], states: dict) -> FlatEntities:
    devices, entities = fold_parts(devices, entities)
    by_mac: dict[str, dict] = {}
    for d in devices:
        for m in device_macs(d):
            by_mac[m] = d
    ents_by_device: dict[str, list[dict]] = {}
    for e in entities:
        if e.get("disabled_by") or not e.get("device_id"):
            continue
        ents_by_device.setdefault(e["device_id"], []).append(e)

    # Integrations that don't give HA the MAC (Tuya Local, for one) are found by
    # the name the commissioning tool gave the device in Home Assistant
    by_id = {d["id"]: d for d in devices}
    by_name = {}
    for d in devices:
        for n in (d.get("name_by_user"), d.get("name")):
            if n:
                by_name.setdefault(n, d)

    fe = FlatEntities(flat.id)
    screen_ents: list[dict] = []
    # Found from the flat's area (luxeia_site/areas.py): what a standard flat has and this one hasn't
    fe.missing += flat.missing
    for dev in flat.devices:
        # A device found in the flat's area is that very device; one from a site file, by its MAC
        ha = by_id.get(dev.extra.get("ha_id")) or (by_mac.get(dev.mac) if dev.mac else None) or by_name.get(dev.name)
        if not ha:
            fe.missing.append(f"{dev.name} ({dev.mac})")
            continue
        ents = ents_by_device.get(ha["id"], [])
        fe.devices[dev.mac or ha["id"]] = {"type": dev.type, "name": dev.name, "device_id": ha["id"], "entities": [e["entity_id"] for e in ents],
                               "model": ha.get("model") or "", "firmware": ha.get("sw_version") or "",
                               "update": next((e["entity_id"] for e in ents if e["entity_id"].startswith("update.")), "")}
        role = dev.role
        if role == "screen":
            screen_ents = ents
            fe.screen_address = address_of(ha)
        if role == "lights" and dev.type == "light":
            # Any make of light: each light entity, after the Pro 4PM's channels (areas.py names them in this order)
            for ent in sorted(e["entity_id"] for e in ents if _domain(e["entity_id"]) == "light"
                              and not is_spare(str(e.get("name") or e.get("original_name") or ""), dev.extra.get("ha_name", ""))):
                fe.light_power += [None] * (len(fe.lights) - len(fe.light_power))
                fe.lights.append(ent)
                fe.light_power.append(None)
        elif role == "lights":
            # Circuits named Spare or Unused (areas.py's `hidden`) are left out, with their meters
            hidden = set(dev.extra.get("hidden") or [])
            keep = lambda xs: [x for i, x in enumerate(xs[:4]) if i not in hidden]
            n = min(4, len(flat.lights)) if flat.lights else 4
            chans = keep(_pick(ents, states, "light") or _pick(ents, states, "switch"))[:n]
            base = len(fe.lights)
            fe.lights += chans
            fe.light_power += keep(_pick(ents, states, "sensor", "power"))[: len(chans)]
            for i, ent in enumerate(keep(_pick(ents, states, "sensor", "energy"))[: len(chans)]):
                fe.energy[f"light:{base + i}"] = ent
        elif role == "ventilation":
            fe.ventilation = _pick(ents, states, "switch")[:3]
            fe.vent = vent_by_name(fe.ventilation, ents, states)
        elif role == "leak":
            fe.flood_moisture = _first(ents, states, "binary_sensor", "moisture")
            fe.flood_battery = _first(ents, states, "sensor", "battery")
            fe.flood_unplugged = _first(ents, states, "binary_sensor", "problem")
        elif role == "water":
            fe.valve = _first(ents, states, "valve", "water", None)
            fe.water_flow = _first(ents, states, "sensor", "volume_flow_rate")
            fe.water_total = _first(ents, states, "sensor", "water")
        elif role == "heating":
            for ent in _pick(ents, states, "climate"):
                if ent not in fe.climates:
                    fe.climates.append(ent)
            fe.climate = fe.climates[0] if fe.climates else ""
            # A heater that reports its own fault (Tuya Local's "problem", Studio 07's panel heater)
            for ent in _pick(ents, states, "binary_sensor", "problem"):
                fe.heater_faults[ent] = ha.get("name_by_user") or ha.get("name") or dev.name
            # Its own buttons' lock: kept locked by the building (controller.py, policies.heater_child_lock)
            for e in ents:
                if _domain(e["entity_id"]) in ("lock", "switch") and "child" in _words(e, states):
                    fe.child_locks[e["entity_id"]] = ha.get("name_by_user") or ha.get("name") or dev.name
        elif role == "heating_relay":
            fe.heating_switch = _first(ents, states, "switch", None)
        elif role == "environment":
            # One sensor or several (any make): each reading from the first that has it
            fe.temperature = fe.temperature or _first(ents, states, "sensor", "temperature")
            fe.humidity = fe.humidity or _first(ents, states, "sensor", "humidity")
            fe.light_level = fe.light_level or _first(ents, states, "sensor", "illuminance")
            fe.presence = fe.presence or _first(ents, states, "binary_sensor", "occupancy", "presence", "motion")
            fe.co2 = fe.co2 or _first(ents, states, "sensor", "carbon_dioxide")
        elif role == "power":
            sensors = _pick(ents, states, "sensor", "power")
            for name, ent in zip(flat.power, sensors):
                fe.power[name] = ent
            for name, ent in zip(flat.power, _pick(ents, states, "sensor", "energy")):
                fe.energy[name] = ent
        elif role == "appliance":
            sensors = _pick(ents, states, "sensor", "power")
            if sensors:
                fe.appliances[str(dev.extra.get("appliance"))] = sensors[0]
            meters = _pick(ents, states, "sensor", "energy")
            if meters:
                fe.energy[f"appliance:{dev.extra.get('appliance')}"] = meters[0]
    # The Wall Display has its own temperature, humidity and light sensors: used where the flat
    # has no room sensor for that reading (a flat whose screen is its only thermometer)
    if screen_ents:
        fe.temperature = fe.temperature or _first(screen_ents, states, "sensor", "temperature")
        fe.humidity = fe.humidity or _first(screen_ents, states, "sensor", "humidity")
        fe.light_level = fe.light_level or _first(screen_ents, states, "sensor", "illuminance")
    return fe


def map_floor(building: Building, floor: str, devices: list[dict], entities: list[dict], states: dict) -> dict[str, FlatEntities]:
    return {f.id: map_flat(f, devices, entities, states) for f in building.flats_on(floor)}
