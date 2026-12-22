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
    # The Ultimate Sensor's other readings (the owner, 21 December 2026): pm1, pm25, pm4, pm10, voc, nox, sound
    air: dict[str, str] = field(default_factory=dict)
    # The water cylinder: its supply switch (shown, never switched) and its add-on's temperature probe
    cylinder: dict[str, str] = field(default_factory=dict)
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


def _meter_for(switch: str, ents: list[dict], states: dict, dc: str) -> str | None:
    """A circuit's own meter: on the same channel device, else the same channel number."""
    from luxeia_site.areas import _channel
    me = next((e for e in ents if e["entity_id"] == switch), None)
    if not me:
        return None
    for e in sorted(ents, key=lambda e: e["entity_id"]):
        if _domain(e["entity_id"]) != "sensor" or _dc(e, states) != dc:
            continue
        if me.get("part_device_id") and e.get("part_device_id") == me.get("part_device_id"):
            return e["entity_id"]
    for e in sorted(ents, key=_order):
        if _domain(e["entity_id"]) == "sensor" and _dc(e, states) == dc and not me.get("part_device_id") \
                and _channel(e) == _channel(me):
            return e["entity_id"]
    return None


# A device's own electronics (an Ultimate Sensor's "ESP temperature", a Shelly's "Device temperature"):
# never the room's, they run far warmer (Studio 36 read 65°, 21 December 2026)
INTERNAL_TEMP = re.compile(r"\b(esp|chip|cpu|soc|device|internal|board|processor|system|sys|mcu|wifi|module)\b", re.I)


def room_temperature(ents: list[dict], states: dict) -> str:
    """A device's reading of the room's temperature, leaving out its electronics' own."""
    for eid in _pick(ents, states, "sensor", "temperature"):
        e = next(x for x in ents if x["entity_id"] == eid)
        if e.get("entity_category") in ("diagnostic", "config"):
            continue
        st = states.get(eid) or {}
        words = " ".join(str(x or "") for x in (e.get("name"), e.get("original_name"), (st.get("attributes") or {}).get("friendly_name"),
                                                 eid.split(".", 1)[1].replace("_", " "), e.get("unique_id", "").replace("_", " ")))
        if INTERNAL_TEMP.search(words):
            continue
        return eid
    return ""


# The Ultimate Sensor's readings beyond temperature, humidity and CO2: (key, device classes, name pattern).
# PM4, VOC and NOx indexes and the microphone have no device class of their own, so their names decide.
AIR = (
    ("pm1", ("pm1",), r"pm\s*<?\s*1(?![\d.,])"),
    ("pm25", ("pm25",), r"pm\s*<?\s*2[.,_ ]?5"),
    ("pm4", (), r"pm\s*<?\s*4(?![\d.,])"),
    ("pm10", ("pm10",), r"pm\s*<?\s*10(?![\d.,])"),
    ("voc", (), r"\bvoc\b"),
    ("nox", (), r"\bnox\b"),
    ("sound", ("sound_pressure",), r"microphone|\brms\b|\bsound\b|\bnoise\b"),
)


def _names(e: dict, states: dict) -> str:
    st = states.get(e["entity_id"]) or {}
    return " ".join(str(x or "") for x in (e.get("name"), e.get("original_name"), (st.get("attributes") or {}).get("friendly_name"),
                                           e["entity_id"].split(".", 1)[1].replace("_", " "))).lower()


def _named(ents: list[dict], states: dict, domain: str, pattern: str) -> str:
    """The first entity of a domain whose name matches, leaving out diagnostic ones."""
    for e in sorted(ents, key=_order):
        if _domain(e["entity_id"]) == domain and e.get("entity_category") not in ("diagnostic", "config") \
                and re.search(pattern, _names(e, states)):
            return e["entity_id"]
    return ""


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
    for text in (entity.get("name"), entity.get("part_name"), entity.get("original_name"), entity.get("part_default"),
                 st.get("friendly_name"), entity["entity_id"]):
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
            base = len(fe.lights)
            known = [e for e in dev.extra.get("circuits") or [] if any(x["entity_id"] == e for x in ents)]
            if known:
                # The very switch each name came from (areas.py), with its own meters: never by position
                chans = known[:n]
                fe.light_power += [None] * (len(fe.lights) - len(fe.light_power))
                for e in chans:
                    fe.light_power.append(_meter_for(e, ents, states, "power"))
                    m = _meter_for(e, ents, states, "energy")
                    if m:
                        fe.energy[f"light:{len(fe.light_power) - 1}"] = m
                fe.lights += chans
                continue
            chans = keep(_pick(ents, states, "light") or _pick(ents, states, "switch"))[:n]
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
            fe.temperature = fe.temperature or room_temperature(ents, states)
            fe.humidity = fe.humidity or _first(ents, states, "sensor", "humidity")
            fe.light_level = fe.light_level or _first(ents, states, "sensor", "illuminance")
            # Someone in the room: the sensor's own "Occupancy" (not its radar's moving or still targets)
            fe.presence = fe.presence or _named(ents, states, "binary_sensor", r"\boccupancy\b") \
                or _first(ents, states, "binary_sensor", "occupancy", "presence", "motion")
            fe.co2 = fe.co2 or _first(ents, states, "sensor", "carbon_dioxide")
            for key, classes, words in AIR:
                if key not in fe.air:
                    eid = (_named(ents, states, "sensor", words) if words else "") or _first(ents, states, "sensor", *classes)
                    if eid:
                        fe.air[key] = eid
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
            if str(dev.extra.get("appliance")) == "water_cylinder":
                # Its supply switch, shown but never switched (appliances are monitored only), and the
                # temperature probe on its Shelly add-on, never the Shelly's own electronics
                fe.cylinder = {k: v for k, v in {"switch": _first(ents, states, "switch", None), "power": sensors[0] if sensors else "",
                                                 "temperature": room_temperature(ents, states)}.items() if v}
    # The Wall Display has its own temperature, humidity and light sensors: used where the flat
    # has no room sensor for that reading (a flat whose screen is its only thermometer)
    if screen_ents:
        fe.temperature = fe.temperature or room_temperature(screen_ents, states)
        fe.humidity = fe.humidity or _first(screen_ents, states, "sensor", "humidity")
        fe.light_level = fe.light_level or _first(screen_ents, states, "sensor", "illuminance")
    return fe


def map_floor(building: Building, floor: str, devices: list[dict], entities: list[dict], states: dict) -> dict[str, FlatEntities]:
    return {f.id: map_flat(f, devices, entities, states) for f in building.flats_on(floor)}
