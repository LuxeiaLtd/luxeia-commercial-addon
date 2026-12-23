"""A floor's flats from its Home Assistant's areas (docs/data-model.md › Flats from Home Assistant).

The installer sets each flat up once, in Home Assistant: an area per flat, named
with its number ("Flat 3.04", "3.04", "Apartment 304"), holding that flat's
devices. Each floor controller reads its own Home Assistant's areas and
devices and works out its flats from them, so nothing about a flat is typed
anywhere else, and a device added, removed or moved between areas is picked up
by itself.

- An area is a flat when its name has a number in it. Home Assistant labels
  decide otherwise: "Not a flat" leaves an area out ("Plant room 2"), "Flat"
  makes one a flat even without a number (its name is then its flat number).
- A device is recognised by its make and model (a Shelly Pro 4PM is the flat's
  lights), else by what it does (a climate entity is the radiator, a valve the
  Watergate). Anything else in a flat's area is listed as not used.
- A power monitor's appliance is its name in Home Assistant ("Fridge"), and the
  lights' names are the Pro 4PM's channel names, when they've been named.
- What a standard flat should have (the building's template) and hasn't got is
  listed as missing, in plain words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import DEVICE_TYPES, Device, Flat, normalise_mac

# Make and model → device type: matched against "manufacturer model model_id" in lower case.
# Shelly's own model codes as well as names, as Home Assistant has shown either.
MODELS: list[tuple[str, str]] = [
    ("shelly_pro_4pm", r"pro\s*4\s*pm|spsw-\w*04p"),
    ("shelly_pro_em_50", r"pro\s*em\b|pro\s*em[\s-]*50|spem-"),
    ("shelly_pro_3", r"pro\s*3(?!\s*em)\b|spsw-\w*03"),
    ("shelly_pm_mini_gen3", r"pm\s*mini|s3pm-|snpm-"),
    ("shelly_1pm", r"(?<![\w-])1\s*pm\b|s3sw-001p|snsw-001p|s4sw-001p"),
    ("shelly_flood_gen4", r"\bflood\b|s4sn-|snsn-0013"),
    ("shelly_wall_display", r"wall\s*display|saww-|sawd-"),
    ("watergate", r"watergate|sonic"),
    ("ultimate_sensor", r"ultimate\s*sensor"),
]

# What each type is called where people read it, for "missing" and "not used"
LABELS = {
    "shelly_pro_4pm": "Lights (Shelly Pro 4PM)",
    "shelly_pro_3": "Ventilation (Shelly Pro 3)",
    "shelly_pro_em_50": "Power meter (Shelly Pro EM-50)",
    "shelly_pm_mini_gen3": "Appliance monitor (Shelly PM Mini)",
    "shelly_1pm": "Appliance monitor (Shelly 1PM)",
    "shelly_flood_gen4": "Leak sensor (Shelly Flood)",
    "shelly_wall_display": "Screen (Shelly Wall Display)",
    "watergate": "Water valve (Watergate)",
    "tuya_radiator": "Heater",
    "ultimate_sensor": "Room sensor (Ultimate Sensor)",
    "shelly_heating_relay": "Radiator switch (Shelly relay)",
    "light": "Light",
    "room_sensor": "Room sensor",
}
ENV_CLASSES = {("sensor", "temperature"), ("sensor", "humidity"), ("sensor", "carbon_dioxide"), ("sensor", "illuminance"),
               ("binary_sensor", "occupancy"), ("binary_sensor", "presence"), ("binary_sensor", "motion")}

NOT_A_FLAT = ("not_a_flat", "not a flat")
A_FLAT = ("flat",)
FLAT_NUMBER = re.compile(r"(\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?)?)")
# A device or circuit named "Spare", "Unused" or "Not used" (after its unit's or flat's name) is left out
FLAT_WORDS = re.compile(r"^\s*(flat|studio|room|apartment|apt)\.?\s*[\w.\-]*\d[\w.\-]*\s*", re.I)
SPARE = re.compile(r"^(spare|unused|not\s+used)(\s*\d+)?$", re.I)
GENERIC_CHANNEL = re.compile(r"^(switch|output|channel|relay|light|circuit)\s*\d+$", re.I)


@dataclass
class Found:
    """What a floor's Home Assistant says its flats are."""
    flats: list[Flat] = field(default_factory=list)
    areas: dict[str, str] = field(default_factory=dict)         # flat id → its area's name
    ignored: list[str] = field(default_factory=list)            # areas that aren't flats
    unused: dict[str, list[str]] = field(default_factory=dict)  # flat id → devices not recognised
    problems: list[str] = field(default_factory=list)           # in plain words

    def summary(self) -> dict:
        """What the floor tells the site controller (and the facilities app shows)."""
        return {"flats": [{"id": f.id, "area": self.areas.get(f.id, ""), "missing": f.missing,
                           "devices": [{"type": d.type, "name": d.name, "model": d.extra.get("model", "")} for d in f.devices],
                           **({"unused": self.unused[f.id]} if self.unused.get(f.id) else {})} for f in self.flats],
                "ignored": self.ignored, "problems": self.problems}


def _labels(area: dict) -> set[str]:
    return {str(x).lower().replace("-", "_") for x in (area.get("labels") or [])}


def flat_id(area: dict) -> str:
    """The flat number an area stands for, or '' if it isn't a flat."""
    labels = _labels(area)
    name = str(area.get("name") or "").strip()
    if labels & {x.replace(" ", "_") for x in NOT_A_FLAT}:
        return ""
    numbers = FLAT_NUMBER.findall(name)
    if numbers:
        return numbers[-1]
    if labels & set(A_FLAT) and name:
        return re.sub(r"[^A-Za-z0-9.\-]+", "-", name).strip("-")[:24]
    return ""


def _plain_mac(value: str) -> str:
    return re.sub(r"[^0-9a-f]", "", str(value).lower())


def fold_parts(devices: list[dict], entities: list[dict]) -> tuple[list[dict], list[dict]]:
    """Home Assistant shows each channel of a Shelly with several (a Pro 4PM's four circuits, a
    Pro EM's two meters) as a device of its own: a child device (parent_device_id, with no make,
    model or MAC) on recent versions, a device linked by via_device_id whose identifier is the
    unit's MAC and the channel on older ones. A flat counts the unit, so each part's entities go
    to its unit, named after the part where the entity has no name of its own ("Bathroom Light")."""
    by_id = {d.get("id"): d for d in devices}
    parent_of: dict[str, str] = {}
    for d in devices:
        pid = d.get("parent_device_id")
        if pid and pid in by_id:
            parent_of[d["id"]] = pid
            continue
        via = by_id.get(d.get("via_device_id"))
        if not via:
            continue
        macs = {_plain_mac(c[1]) for c in via.get("connections") or [] if len(c) == 2 and c[0] in ("mac", "network_mac")}
        macs.discard("")
        for ident in d.get("identifiers") or []:
            if len(ident) == 2 and "-" in str(ident[1]) and _plain_mac(str(ident[1]).split("-", 1)[0]) in macs:
                parent_of[d["id"]] = via["id"]
                break
    if not parent_of:
        return devices, entities

    def top(did: str) -> str:
        seen = set()
        while did in parent_of and did not in seen:
            seen.add(did)
            did = parent_of[did]
        return did

    ents = []
    for e in entities:
        did = e.get("device_id")
        if did in parent_of:
            part = by_id[did]
            e = {**e, "device_id": top(did), "part_device_id": did,
                 "part_name": str(part.get("name_by_user") or ""), "part_default": str(part.get("name") or ""),
                 "part_key": next((str(i[1]).split("-", 1)[1] for i in part.get("identifiers") or []
                                   if len(i) == 2 and "-" in str(i[1])), "")}
            if not (e.get("name") or e.get("original_name")):
                e["original_name"] = str(part.get("name_by_user") or part.get("name") or "")
        ents.append(e)
    # A unit left out of every area, its channels put in a flat's area instead (the owner's floor 4,
    # 22 December 2026: the lighting relay, MVHR controller and energy monitor), belongs where its
    # channels are: the area most of them are in
    tops = []
    for d in devices:
        if d.get("id") in parent_of:
            continue
        if not d.get("area_id"):
            parts = [by_id[c].get("area_id") for c, p in parent_of.items() if top(c) == d.get("id") and by_id[c].get("area_id")]
            if parts:
                d = {**d, "area_id": max(set(parts), key=parts.count)}
        tops.append(d)
    return tops, ents


def _text(device: dict) -> str:
    return " ".join(str(device.get(k) or "") for k in ("manufacturer", "model", "model_id")).lower()


def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def _classes(ents: list[dict], states: dict) -> set[tuple[str, str]]:
    out = set()
    for e in ents:
        st = states.get(e["entity_id"]) or {}
        dc = (st.get("attributes") or {}).get("device_class") or e.get("device_class") or e.get("original_device_class") or ""
        out.add((_domain(e["entity_id"]), dc))
    return out


def device_type(device: dict, ents: list[dict], states: dict, heating: str = "climate", extra_models: dict | None = None) -> str:
    """Which kind of device this is, or '' if it isn't one a flat uses."""
    text = _text(device)
    name = str(device.get("name_by_user") or device.get("name") or "").lower()
    for t, pattern in list((extra_models or {}).items()) + MODELS:
        try:
            if t in DEVICE_TYPES and re.search(pattern, text):
                break
        except re.error:
            continue
    else:
        t = ""
    domains = {d for d, _ in _classes(ents, states)}
    classes = _classes(ents, states)
    shelly = "shelly" in text or any(i and i[0] == "shelly" for i in device.get("identifiers") or [])
    if not t:
        if "climate" in domains:
            t = "tuya_radiator"
        elif "valve" in domains:
            t = "watergate"
        elif ("binary_sensor", "moisture") in classes:
            t = "shelly_flood_gen4"
        elif ("sensor", "temperature") in classes and ("sensor", "humidity") in classes and \
                any(c in classes for c in (("binary_sensor", "occupancy"), ("binary_sensor", "presence"))):
            t = "ultimate_sensor"
        elif "light" in domains:
            t = "light"           # any make of light (a bulb, a dimmer, a Zigbee or Matter fitting)
        elif classes & ENV_CLASSES:
            t = "room_sensor"     # any make of sensor: its readings are used, whatever it has
    if heating == "relay" and t in ("", "shelly_1pm") and shelly and re.search(r"radiator|heating|heater", name) \
            and "switch" in domains:
        t = "shelly_heating_relay"
    elif t == "shelly_1pm" and re.search(r"radiator|heating|heater", name):
        t = ""                # a heater's relay: only used with `heating: relay`, never as a meter
    return t


def _towel_rail(name: str, ents: list[dict], states: dict) -> bool:
    """A heater that warms a towel rail: called one in Home Assistant, or its range starts above
    anything a room is kept at (Studio 07's: 30 to 70°; no room heater's range starts above 25°)."""
    if re.search(r"towel", name, re.I):
        return True
    for e in ents:
        eid = str(e.get("entity_id") or "")
        if eid.startswith("climate."):
            try:
                if float(((states.get(eid) or {}).get("attributes") or {}).get("min_temp")) > 25:
                    return True
            except (TypeError, ValueError):
                pass
    return False


def url_host(url) -> str:
    """The address in a device's configuration URL, without its port: a Shelly Wall Display gives
    http://10.184.37.69:80 (the owner's flat 27, 21 December 2026: the port was kept, so its own
    screen's code was refused as another's). IPv6 in brackets too."""
    from urllib.parse import urlsplit

    try:
        u = urlsplit(str(url or "").strip())
        return (u.hostname or "") if u.scheme in ("http", "https") else ""
    except ValueError:
        return ""


def _ip(device: dict) -> str:
    return url_host(device.get("configuration_url"))


def _appliance(device: dict, fid: str, area_name: str, known: list[str]) -> str:
    """'3.04 Fridge' in area 'Flat 3.04' → 'fridge'; matched to the template's appliances where it can be."""
    name = str(device.get("name_by_user") or device.get("name") or "")
    # "Studio 07 Water Cylinder" in area "Studio 1.07": its flat's own words go too
    name = FLAT_WORDS.sub(" ", name)
    for cut in (area_name, fid, "flat", "power", "monitor", "meter", "pm mini", "shelly"):
        if cut:
            name = re.sub(re.escape(cut), " ", name, flags=re.I)
    words = re.findall(r"[a-z0-9]+", name.lower())
    for a in known:
        parts = [p for p in re.split(r"[_\s]+", a.lower()) if p]
        if parts and all(p in words for p in parts):
            return a
    return "_".join(words) or "appliance"


def is_spare(name: str, *prefixes: str) -> bool:
    """A device or circuit named "Spare", "Unused" or "Not used", after any of the prefixes."""
    n = str(name or "").strip()
    for p in prefixes:
        if p and n.lower().startswith(str(p).lower()):
            n = n[len(p):].strip(" -:")
    return bool(SPARE.match(FLAT_WORDS.sub("", n).strip(" -:")))


def _channel(e: dict) -> int:
    """A Shelly channel's number: from its unique id ('…-switch:2'), else its part's ('switch:2')."""
    for text in (e.get("unique_id") or "", e.get("part_key") or ""):
        m = re.findall(r"[a-z]:(\d+)", text)
        if m:
            return int(m[-1])
    return 0


def relay_channels(ents: list[dict], states: dict | None = None) -> list[dict]:
    """The Pro 4PM's circuits, one per channel in output order, each with the entity that switches it.
    A circuit shown as a light in Home Assistant (its switch hidden, a light in its place) is that light."""
    by_chan: dict[int, dict] = {}
    for e in sorted(ents, key=lambda e: (_domain(e["entity_id"]) != "switch", e["entity_id"])):
        if _domain(e["entity_id"]) not in ("switch", "light") or e.get("hidden_by"):
            continue
        by_chan.setdefault(_channel(e), e)
    return [by_chan[c] for c in sorted(by_chan)][:4]


def channel_name(e: dict, device_name: str, states: dict | None = None) -> str:
    """What Home Assistant calls a circuit, without the unit's name in front: the entity's own name,
    its channel device's name, or what it shows. '' when it's only called 'Switch 0' or the like."""
    st = (states or {}).get(e["entity_id"]) or {}
    friendly = str((st.get("attributes") or {}).get("friendly_name") or "")
    for raw in (e.get("name"), e.get("part_name"), e.get("original_name"), e.get("part_default"), friendly):
        n = str(raw or "").strip()
        for prefix in (device_name,):
            if prefix and n.lower().startswith(prefix.lower()):
                n = n[len(prefix):].strip(" -:")
        if n and not GENERIC_CHANNEL.match(n):
            return n
    return ""


def spare_channels(ents: list[dict], device: dict, states: dict | None = None) -> list[int]:
    """The Pro 4PM's circuits named Spare or Unused in Home Assistant, by position (0 to 3)."""
    dev_name = str(device.get("name_by_user") or device.get("name") or "")
    return [i for i, e in enumerate(relay_channels(ents, states)) if is_spare(channel_name(e, dev_name, states), dev_name)]


def _light_names(ents: list[dict], device: dict, template: list[str], states: dict | None = None) -> list[str]:
    """The Pro 4PM's channel names in Home Assistant, each from its own circuit (never by position:
    Studio 05's output 0 is its spots, Studio 07's its bathroom light)."""
    chans = relay_channels(ents, states)
    out = []
    dev_name = str(device.get("name_by_user") or device.get("name") or "")
    for i in range(max(len(template), len(chans))):
        name = channel_name(chans[i], dev_name, states) if i < len(chans) else ""
        if not name:
            name = template[i] if i < len(template) else f"Light {i + 1}"
        out.append(name)
    return out[:4]


def _generic_light_names(ents: list[dict], device_name: str) -> list[str]:
    """Each light entity's name in Home Assistant (the device's own name when it has just one)."""
    lights = sorted([e for e in ents if _domain(e["entity_id"]) == "light"], key=lambda e: e["entity_id"])
    out = []
    for e in lights:
        n = str(e.get("name") or e.get("original_name") or "").strip()
        if is_spare(n, device_name) or (len(lights) == 1 and is_spare(device_name)):
            continue
        out.append(n if n and len(lights) > 1 else device_name if len(lights) == 1 else n or e["entity_id"])
    return out


def find(floor: str, areas: list[dict], devices: list[dict], entities: list[dict], states: dict,
         template: dict, extra_models: dict | None = None) -> Found:
    """This floor's flats, from its Home Assistant's area, device and entity registries."""
    found = Found()
    devices, entities = fold_parts(devices, entities)
    flat_areas: dict[str, dict] = {}
    held = {}
    for d in devices:
        held[d.get("area_id")] = held.get(d.get("area_id"), 0) + 1
    # Two areas for one flat: the one with its devices is used
    for a in sorted(areas, key=lambda a: (-held.get(a.get("area_id"), 0), str(a.get("name") or ""))):
        fid = flat_id(a)
        if not fid:
            found.ignored.append(str(a.get("name") or a.get("area_id")))
            continue
        if fid in flat_areas:
            found.problems.append(f"Two areas are flat {fid} ('{flat_areas[fid].get('name')}' and '{a.get('name')}'): "
                                  f"'{a.get('name')}' isn't used. Rename or remove one in Home Assistant.")
            continue
        flat_areas[fid] = a
    ents_by_device: dict[str, list[dict]] = {}
    for e in entities:
        if e.get("disabled_by") or not e.get("device_id"):
            continue
        ents_by_device.setdefault(e["device_id"], []).append(e)
    by_area: dict[str, list[dict]] = {}
    for d in devices:
        if d.get("disabled_by") or d.get("entry_type") == "service":
            continue
        area_id = d.get("area_id")
        if not area_id:
            # Not in an area itself, but its entities were put in a flat's area: it's there
            put = [e.get("area_id") for e in ents_by_device.get(d.get("id"), []) if e.get("area_id")]
            area_id = max(set(put), key=put.count) if put else ""
        by_area.setdefault(area_id or "", []).append(d)

    heating = template.get("heating", "climate")
    for fid, area in sorted(flat_areas.items()):
        found.areas[fid] = str(area.get("name") or fid)
        got: list[Device] = []
        unused: list[str] = []
        lights = list(template.get("lights") or [])
        generic_lights: list[str] = []
        for d in sorted(by_area.get(area.get("area_id"), []), key=lambda d: d.get("id") or ""):
            ents = ents_by_device.get(d["id"], [])
            name = str(d.get("name_by_user") or d.get("name") or d["id"])
            if is_spare(name, found.areas[fid], fid):
                continue          # named Spare or Unused: left out, not even listed as not used
            t = device_type(d, ents, states, heating, extra_models)
            if not t:
                unused.append(name)
                continue
            role = DEVICE_TYPES[t]["role"]
            if not DEVICE_TYPES[t].get("many") and any(x.type == t for x in got):
                found.problems.append(f"Flat {fid} has two {LABELS[t].split(' (')[0].lower()} devices: '{name}' isn't used. "
                                      "Move it to its own flat's area in Home Assistant.")
                continue
            macs = sorted(_macs(d))
            extra = {"ha_id": d["id"], "model": str(d.get("model") or ""), "ha_name": name}
            if role == "appliance":
                extra["appliance"] = _appliance(d, fid, found.areas[fid], list(template.get("appliances") or []))
            if role == "heating" and _towel_rail(name, ents, states):
                extra["label"] = "Towel rail"   # named for what it is, not "Radiator" (docs/flat-rules.md › Towel rails)
            if t == "shelly_pro_4pm":
                names = _light_names(ents, d, lights, states)
                hidden = spare_channels(ents, d, states)
                if hidden:
                    extra["hidden"] = hidden
                # each circuit's own switch, so a name always works the circuit it names
                extra["circuits"] = [e["entity_id"] for i, e in enumerate(relay_channels(ents, states)) if i not in hidden]
                lights = [n for i, n in enumerate(names) if i not in hidden]
            elif t == "light":
                generic_lights += _generic_light_names(ents, name)
            got.append(Device(t, macs[0] if macs else "", _ip(d), fid, extra))
        appliances = list(template.get("appliances") or [])
        for dev in got:
            a = dev.extra.get("appliance")
            if a and a not in appliances:
                appliances.append(a)
        # The Pro 4PM's channels first, then any other lights, in the order the floor maps them
        if not any(d.type == "shelly_pro_4pm" for d in got):
            lights = []
        got.sort(key=lambda d: 0 if d.type == "shelly_pro_4pm" else 1)
        flat = Flat(fid, floor, got, lights + generic_lights, dict(template.get("ventilation") or {}), appliances,
                    list(template.get("power") or []), heating)
        flat.missing = _missing(flat, template)
        found.flats.append(flat)
        if unused:
            found.unused[fid] = unused
    return found


def _macs(device: dict) -> set[str]:
    out = set()
    for conn in device.get("connections") or []:
        if len(conn) == 2 and conn[0] in ("mac", "network_mac", "bluetooth"):
            m = normalise_mac(conn[1])
            if m:
                out.add(m)
    return out


def _missing(flat: Flat, template: dict) -> list[str]:
    """What a standard flat has that this one hasn't, in plain words."""
    out = []
    have = {d.type for d in flat.devices}
    for t in dict.fromkeys(template.get("devices") or []):
        if t == "shelly_pm_mini_gen3" or t not in DEVICE_TYPES:
            continue
        if t not in have:
            out.append(LABELS.get(t, t))
    if "shelly_pm_mini_gen3" in (template.get("devices") or []):
        monitored = {d.extra.get("appliance") for d in flat.devices if d.type == "shelly_pm_mini_gen3"}
        for a in template.get("appliances") or []:
            if a not in monitored:
                out.append(f"{str(a).replace('_', ' ').capitalize()} monitor (Shelly PM Mini)")
    return out
