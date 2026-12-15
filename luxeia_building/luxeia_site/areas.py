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
    ("shelly_flood_gen4", r"\bflood\b|s4sn-|snsn-0013"),
    ("shelly_wall_display", r"wall\s*display|saww-"),
    ("watergate", r"watergate|sonic"),
    ("ultimate_sensor", r"ultimate\s*sensor"),
]

# What each type is called where people read it, for "missing" and "not used"
LABELS = {
    "shelly_pro_4pm": "Lights (Shelly Pro 4PM)",
    "shelly_pro_3": "Ventilation (Shelly Pro 3)",
    "shelly_pro_em_50": "Power meter (Shelly Pro EM-50)",
    "shelly_pm_mini_gen3": "Appliance monitor (Shelly PM Mini)",
    "shelly_flood_gen4": "Leak sensor (Shelly Flood)",
    "shelly_wall_display": "Screen (Shelly Wall Display)",
    "watergate": "Water valve (Watergate)",
    "tuya_radiator": "Radiator",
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
    if heating == "relay" and not t and shelly and re.search(r"radiator|heating|heater", name) \
            and "switch" in domains:
        t = "shelly_heating_relay"
    return t


def _ip(device: dict) -> str:
    m = re.match(r"https?://\[?([0-9A-Fa-f:.]+)\]?", str(device.get("configuration_url") or ""))
    return m.group(1) if m else ""


def _appliance(device: dict, fid: str, area_name: str, known: list[str]) -> str:
    """'3.04 Fridge' in area 'Flat 3.04' → 'fridge'; matched to the template's appliances where it can be."""
    name = str(device.get("name_by_user") or device.get("name") or "")
    for cut in (area_name, fid, "flat", "power", "monitor", "pm mini", "shelly"):
        if cut:
            name = re.sub(re.escape(cut), " ", name, flags=re.I)
    words = re.findall(r"[a-z0-9]+", name.lower())
    for a in known:
        parts = [p for p in re.split(r"[_\s]+", a.lower()) if p]
        if parts and all(p in words for p in parts):
            return a
    return "_".join(words) or "appliance"


def _light_names(ents: list[dict], device: dict, template: list[str]) -> list[str]:
    """The Pro 4PM's channel names in Home Assistant, where someone has named them."""
    chans = sorted([e for e in ents if _domain(e["entity_id"]) in ("switch", "light")],
                   key=lambda e: (int(m.group(1)) if (m := re.search(r":(\d+)", e.get("unique_id") or "")) else 0, e["entity_id"]))
    out = []
    dev_name = str(device.get("name_by_user") or device.get("name") or "")
    for i in range(max(len(template), len(chans[:4]))):
        name = ""
        if i < len(chans):
            name = str(chans[i].get("name") or chans[i].get("original_name") or "").strip()
            if dev_name and name.lower().startswith(dev_name.lower()):
                name = name[len(dev_name):].strip(" -:")
        if not name or GENERIC_CHANNEL.match(name):
            name = template[i] if i < len(template) else f"Light {i + 1}"
        out.append(name)
    return out[:4]


def _generic_light_names(ents: list[dict], device_name: str) -> list[str]:
    """Each light entity's name in Home Assistant (the device's own name when it has just one)."""
    lights = sorted([e for e in ents if _domain(e["entity_id"]) == "light"], key=lambda e: e["entity_id"])
    out = []
    for e in lights:
        n = str(e.get("name") or e.get("original_name") or "").strip()
        out.append(n if n and len(lights) > 1 else device_name if len(lights) == 1 else n or e["entity_id"])
    return out


def find(floor: str, areas: list[dict], devices: list[dict], entities: list[dict], states: dict,
         template: dict, extra_models: dict | None = None) -> Found:
    """This floor's flats, from its Home Assistant's area, device and entity registries."""
    found = Found()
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
        by_area.setdefault(d.get("area_id") or "", []).append(d)

    heating = template.get("heating", "climate")
    for fid, area in sorted(flat_areas.items()):
        found.areas[fid] = str(area.get("name") or fid)
        got: list[Device] = []
        unused: list[str] = []
        lights = list(template.get("lights") or [])
        generic_lights: list[str] = []
        for d in sorted(by_area.get(area.get("area_id"), []), key=lambda d: d.get("id") or ""):
            ents = ents_by_device.get(d["id"], [])
            t = device_type(d, ents, states, heating, extra_models)
            name = str(d.get("name_by_user") or d.get("name") or d["id"])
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
            if t == "shelly_pro_4pm":
                lights = _light_names(ents, d, lights)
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
