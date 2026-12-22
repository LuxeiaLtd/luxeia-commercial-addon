"""A building as described by its site files (docs/data-model.md).

The floor controller gets the same data as JSON (`building_from_dict`), so
only `load_folder` needs YAML.
"""

from __future__ import annotations

import copy
import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path

# What each kind of device is and how it's connected. `shelly` devices are
# set up by the commissioning tool over Shelly's RPC.
DEVICE_TYPES: dict[str, dict] = {
    "shelly_pro_4pm": {"role": "lights", "shelly": True, "link": "ethernet"},
    "shelly_pro_3": {"role": "ventilation", "shelly": True, "link": "ethernet"},
    "shelly_pro_em_50": {"role": "power", "shelly": True, "link": "ethernet"},
    "shelly_pm_mini_gen3": {"role": "appliance", "shelly": True, "link": "wifi", "many": True},
    # A Shelly 1PM on an appliance (a water cylinder): metered only, never switched
    "shelly_1pm": {"role": "appliance", "shelly": True, "link": "wifi", "many": True},
    "shelly_flood_gen4": {"role": "leak", "shelly": True, "link": "wifi", "sleeps": True},
    "shelly_wall_display": {"role": "screen", "shelly": True, "link": "wifi"},
    "watergate": {"role": "water", "shelly": False, "link": "wifi"},
    # Any heater Home Assistant controls (a climate entity): a flat may have several (a wall heater
    # and a towel radiator), all set to the flat's one temperature
    "tuya_radiator": {"role": "heating", "shelly": False, "link": "wifi", "many": True},
    "ultimate_sensor": {"role": "environment", "shelly": False, "link": "poe"},
    # Only with `heating: relay`: switches the radiator's supply
    "shelly_heating_relay": {"role": "heating_relay", "shelly": True, "link": "wifi"},
    # Any make, recognised by what it does (luxeia_site/areas.py): every building has its own devices
    "light": {"role": "lights", "shelly": False, "link": "any", "many": True},             # anything with light entities
    "room_sensor": {"role": "environment", "shelly": False, "link": "any", "many": True},  # temperature, humidity, CO2, light or presence
}

DEFAULT_SETTINGS: dict = {
    # thermostat "auto": a heater whose own reading is more than heater_error out from the room's
    # (room sensor, else the screen) is worked from the room's; "room": always; "heater": never
    "heating": {"min": 16, "max": 23, "void": 12, "step": 0.5, "start": 20, "room_reading": "heater", "thermostat": "auto", "heater_error": 2,
                # standby: what a heater worked from the room's reading waits at while the room is warm
                # enough (never its lowest, 1° on the pilot's panel heaters, so it still guards against
                # frost if the floor stops); reassert_minutes: every heater set again even if it seems right
                "standby": 7, "reassert_minutes": 15},
    # purge: a rapid air change started by building management; bypass_above: the summer bypass opens
    # at or above this room temperature (0: the building leaves the bypass to the unit and to people)
    "ventilation": {"boost_minutes": 30, "boost_max_minutes": 60, "purge_minutes": 20, "purge_pulse_seconds": 3, "bypass_above": 0},
    # Towel rails (docs/flat-rules.md › Towel rails): a tap on the flat's screen runs one for a while
    # A towel rail's temperature when switched on, and the highest it may ever be (no child lock on them)
    "towel_rails": {"minutes": 60, "extend_minutes": 30, "max_minutes": 180, "temperature": 55, "max_temperature": 60},
    # Going away (docs/flat-rules.md › Going away): a tenant tells the screen when they're back; the
    # heating is kept low, the towel rails and lights off, until warm_hours before they're back.
    # controls_minutes: how long "Use the controls" (facilities, maintenance) holds off the away settings
    "away": {"heating": 14, "controls_minutes": 60, "warm_hours": 24, "max_days": 120},
    "alerts": {
        "too_cold": 12,
        "too_hot": 28,
        "temperature_hours": 1,
        "damp_humidity": 70,
        "damp_hours": 6,
        "flood_quiet_hours": 26,
        "battery_low": 20,
        "offline_minutes": 30,
        "critical_offline_minutes": 10,
        "heater_fault_minutes": 5,  # a heater reporting its own fault for this long
        "presence_void_minutes": 5,
        "running_minutes": 30,     # water running with nobody home
        "frost": 8,                # an empty flat below this is a frost risk
        "void_lights_minutes": 60,  # lights on in an empty flat
        "welfare_days": 3,         # no movement or water in an occupied flat (0: off)
        "maintenance_overdue_hours": 0,  # maintenance mode this long past its planned end (0: at once)
        "screen_away_minutes": 15,  # a flat's screen not connected for this long (0: never said)
    },
    "void_water": "open",
    # What the floors do by themselves to an empty flat (docs/policies.md): each can be switched off
    "policies": {
        "void_heating": "on",      # heating set back to heating.void (off: kept at heating.start)
        "void_ventilation": "on",  # ventilation runs low (off: its usual mode)
        "void_lights_off": "on",   # lights switched off when the flat goes empty
        "void_towel_rails_off": "on",  # towel rails kept off in an empty flat
        "heater_child_lock": "on",  # heaters' own buttons locked, where they have a child lock
        "towel_rail_timer": "on",  # an occupied flat's towel rails run only while their timer does
        "put_back": "on",          # a heater or the ventilation changed by hand is put back at once
        "shower_boost": "on",      # the ventilation boosts by itself when a shower raises the humidity
        "air_nudge": "on",         # the flat's screen suggests fresh air when the air's stale
        "custom": [],              # the building's own policies, made by Luxeia (custom_policies.py)
    },
    # A screen's set-up code must come from that flat's own Wall Display (its address in Home Assistant)
    "screens": {"match_display": "on",
                # A screen's pop-ups (docs/apps.md › Pop-ups): a red one dismissed comes back this often until
                # it's sorted (its edge glows meanwhile), an amber one at most this often
                "red_again_minutes": 20, "amber_again_minutes": 60,
                # The move-in welcome greets a tenancy that began this recently (one already running doesn't)
                "welcome_days": 14},
    # Air and sound (the Ultimate Sensor), as the facilities app words each reading: below the first
    # level it's good, above the second it needs a look (World Health Organization guides for dust)
    "air": {"co2_fresh": 800, "co2_stale": 1000, "pm25_good": 10, "pm25_poor": 25, "pm10_good": 20, "pm10_poor": 50,
            "voc_look": 250, "nox_look": 20, "humidity_low": 40, "humidity_high": 70, "sound_quiet": 45, "sound_loud": 70,
            # A shower: the humidity up this much within 10 minutes (or above humidity_high) boosts the fresh air
            # until it's back within a few points of where it was, at most shower_minutes
            "shower_rise": 8, "shower_minutes": 60,
            # The screen's fresh-air nudge: stale (co2_stale) or damp (humidity_high) for this long
            "nudge_minutes": 10},
    # The move-out inspection's checklist (luxeia_sitectl/inspections.py), room by room
    "inspections": {"items": ["Kitchen: worktop, hob, sink, cupboards", "Fridge, freezer and microwave",
                              "Bathroom: shower tray, seals, extractor", "Toilet and basin", "Walls and doors",
                              "Flooring", "Window and blind", "Bed, mattress and furniture", "Heaters and towel rail",
                              "Smoke detector and door closer (looked at, not tested)", "Keys and fob returned"]},
    # Sound (luxeia_floor/logbook.py): levels only, never a recording. Above loud_db during the quiet
    # hours (from quiet_from to quiet_to, hours of the day) for loud_minutes is a loud spell: logged, and
    # the amber "Loud during quiet hours" alert (no phone alert unless the building chooses one)
    "sound": {"quiet_from": 23, "quiet_to": 7, "loud_db": 70, "loud_minutes": 15},
    # Maintenance mode (docs/maintenance-mode.md): the floor leaves a flat's devices alone
    "maintenance_mode": {
        "hours": 4,                # how long the work is planned to take, unless people say
        "max_hours": 72,           # the most they can choose
    },
    # Reports (docs/reports.md): prices and carbon to turn kWh and litres into
    # pounds and kilograms, and what counts as a problem. Defaults to change to
    # the building's own contract.
    "reports": {
        "electricity_price": 25.0,    # pence per kWh
        "electricity_carbon": 0.177,  # kg CO2e per kWh (UK grid electricity, government factor)
        "water_price": 3.5,           # pounds per m³, water and sewerage
        "water_carbon": 0.34,         # kg CO2e per m³ (supply and treatment, government factors)
        "overheat": 26,               # °C: hours above it in an occupied flat count as overheating
        "co2_high": 1500,             # ppm: hours above it in an occupied flat count as stuffy
        "high_use_percent": 50,       # a flat this much above the building's average is flagged
        "flow_hours": 3,              # water running this many hours in a row: a possible leak
        "void_energy_kwh_day": 1.0,   # an empty flat using more than this a day is flagged
        "void_water_litres_day": 10,  # and water
    },
    # The Watergate's local commands, used by the Pro 3's leak guard. {ip} is
    # the flat's valve. Empty until the bench rig finds them (docs/commissioning.md).
    "watergate": {
        "close": {"method": "PUT", "path": "", "body": "", "headers": {}},
        "status": {"method": "GET", "path": ""},
        "closed_when": "",
    },
    # The facilities app at its plain address on the building network (port 8700), beside the
    # encrypted one (https://facilities-<id>.luxeia.co.uk:8443): on, as a fallback for when the
    # internet's down; off, encrypted only (docs/security.md › The facilities app)
    "access": {"plain": "on", "remote": "on"},
    # A flat's number should say its floor ("Flat 1.01", "101"), or two floors' "Room 1" clash: the
    # facilities app warns (on) or doesn't (off) (luxeia_sitectl/site.py, names_floor)
    "flats": {"floor_in_number": "on"},
    # A tripwire touched (luxeia_site/tripwire.py): the building goes into Watch by itself (on),
    # or only says so (off) (docs/security.md › Tripwires)
    "security": {"auto_watch": "on", "sign_in_attempts": 10},  # sign_in_attempts: luxeia_floor/signin.py (0: never block)
    # The Pro 4PM's wall switch inputs: follow (latching switches) or flip
    # (push buttons). To confirm with the switches fitted.
    "light_switches": "follow",
}

# What a building's flats have in common, if anything: nothing is assumed (every building has its
# own devices). `devices` lists what a standard flat should have, so one without it says so.
DEFAULT_TEMPLATE: dict = {
    "id": "default",
    "lights": [],
    # The pilot's MVHR (the owner, 20 December 2026): the Pro 3's relays are Boost, Purge and the summer
    # Bypass, and with none on it runs normally. Relays named so in Home Assistant are found by name
    "ventilation": {"modes": {"normal": None, "boost": 0, "purge": 1}, "default": "normal", "bypass": 2},
    "appliances": [],
    "power": ["sockets", "whole_flat"],
    "heating": "climate",
    "devices": [],
}

FLAT_OVERRIDABLE = ("lights", "ventilation", "appliances", "power", "heating")


class SiteError(Exception):
    """The site files have problems; `problems` lists each in plain words."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Device:
    type: str
    mac: str
    ip: str
    flat: str
    extra: dict = field(default_factory=dict)

    @property
    def role(self) -> str:
        return DEVICE_TYPES[self.type]["role"]

    @property
    def name(self) -> str:
        """The name the device is given everywhere ("3.04 Lights")."""
        label = {
            "lights": "Lights",
            "ventilation": "Ventilation",
            "power": "Power",
            "leak": "Leak sensor",
            "screen": "Screen",
            "water": "Water valve",
            "heating": "Radiator",
            "heating_relay": "Radiator switch",
            "environment": "Sensor",
        }.get(self.role)
        if self.role == "appliance":
            label = str(self.extra.get("appliance", "Appliance")).replace("_", " ").capitalize()
        if self.extra.get("label"):  # a second device of a kind, named for what it is ("Towel rail")
            label = str(self.extra["label"])
        return f"{self.flat} {label}"


@dataclass
class Flat:
    id: str
    floor: str
    devices: list[Device]
    lights: list[str]
    ventilation: dict
    appliances: list[str]
    power: list[str]
    heating: str
    # Only in a floor controller's own copy (never in git): how to reach the
    # leak guard script on the flat's Pro 3 {"script_id": 1, "token": "…"}
    guard: dict = field(default_factory=dict)
    # Found from Home Assistant's areas (areas.py): what a standard flat has and this one hasn't
    missing: list[str] = field(default_factory=list)

    def device(self, role: str) -> Device | None:
        return next((d for d in self.devices if d.role == role), None)

    def all(self, role: str) -> list[Device]:
        return [d for d in self.devices if d.role == role]


GATEWAY_PORT = 8765   # the floor controller add-on's gateway
SITE_PORT = 8700      # the site controller add-on's facilities app
# The site bus, run by the facilities NUC's controller. Not MQTT's usual 1883, which a
# NUC's own Mosquitto add-on (for Zigbee2MQTT and the like) often has already, and
# Home Assistant won't start an add-on whose port is taken
BUS_PORT = 8702


@dataclass
class Floor:
    id: str
    controller_host: str
    controller_port: int = GATEWAY_PORT

    @property
    def gateway_url(self) -> str:
        return f"http://{self.controller_host}:{self.controller_port}" if self.controller_host else ""


@dataclass
class Building:
    operator: str
    id: str
    name: str
    timezone: str
    floors: list[Floor]
    site_controller_host: str
    settings: dict
    template: dict
    flats: list[Flat]

    site_controller_address: str = ""
    site_controller_port: int = SITE_PORT
    bus_port: int = BUS_PORT
    # No flats in the layout: each floor finds its flats in its Home Assistant's areas
    # (areas.py), and the site controller learns them from the floors
    from_ha: bool = False

    @property
    def key(self) -> str:
        return f"{self.operator}/{self.id}"

    @property
    def site_controller_url(self) -> str:
        """The facilities app's address (site_controller.url, else its host on port 8700)."""
        if self.site_controller_address:
            return self.site_controller_address.rstrip("/") + "/"
        return f"http://{self.site_controller_host}:{self.site_controller_port}/" if self.site_controller_host else ""

    def flats_on(self, floor: str) -> list[Flat]:
        return [f for f in self.flats if f.floor == floor]

    def flat(self, flat_id: str) -> Flat | None:
        return next((f for f in self.flats if f.id == flat_id), None)


def normalise_mac(mac: str) -> str:
    """'a8032a000001', 'A8-03-2A-00-00-01' → 'A8:03:2A:00:00:01' ('' if not a MAC)."""
    hexes = re.sub(r"[^0-9A-Fa-f]", "", str(mac or ""))
    if len(hexes) != 12 or re.search(r"[^0-9A-Fa-f:.\- ]", str(mac)):
        return ""
    return ":".join(hexes[i : i + 2] for i in range(0, 12, 2)).upper()


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _ident(value) -> str:
    return str(value).strip() if value is not None else ""


def building_from_dict(building: dict, template: dict | None, flats: list | None) -> Building:
    """Builds and checks a Building; raises SiteError listing every problem."""
    problems: list[str] = []
    b = building or {}
    for k in ("operator", "id"):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", _ident(b.get(k))):
            problems.append(f"building.yaml: '{k}' must be a short lowercase id (letters, numbers, dashes)")
    tpl = _merge(DEFAULT_TEMPLATE, template or {})
    if isinstance((template or {}).get("ventilation"), dict):
        # A building's own ventilation replaces the default whole: merged, an old three-speed layout
        # and the Boost, Purge and Bypass default made nonsense (two modes on one relay)
        tpl["ventilation"] = copy.deepcopy(template["ventilation"])
    settings = _merge(DEFAULT_SETTINGS, b.get("settings") or {})
    from .settings import check as check_settings

    problems += [f"building.yaml settings: {p}" for p in check_settings(settings)]
    if settings["light_switches"] not in ("follow", "flip", "momentary", "detached"):
        problems.append("building.yaml: light_switches must be follow, flip, momentary or detached")

    floors = []
    for i, f in enumerate(b.get("floors") or []):
        fid = _ident((f or {}).get("id"))
        ctl = (f or {}).get("controller") or {}
        host = _ident(ctl.get("host"))
        try:
            port = int(ctl.get("port") or GATEWAY_PORT)
        except (TypeError, ValueError):
            problems.append(f"building.yaml: floor {fid or i + 1}'s controller port isn't a number")
            port = GATEWAY_PORT
        if not fid:
            problems.append(f"building.yaml: floor {i + 1} has no id")
        floors.append(Floor(fid, host, port))
    if not floors:
        problems.append("building.yaml: no floors")
    if len({f.id for f in floors}) != len(floors):
        problems.append("building.yaml: two floors have the same id")
    floor_ids = {f.id for f in floors}

    modes = tpl["ventilation"].get("modes") or {}
    if tpl["ventilation"].get("default") not in modes:
        problems.append("template.yaml: ventilation default isn't one of its modes")
    bp = tpl["ventilation"].get("bypass")
    if bp is not None and (not isinstance(bp, int) or isinstance(bp, bool) or not 0 <= bp <= 2 or bp in modes.values()):
        problems.append("template.yaml: ventilation bypass must be a relay (0, 1 or 2) that no mode uses")
    if tpl["heating"] not in ("climate", "relay"):
        problems.append("template.yaml: heating must be climate or relay")

    seen_mac: dict[str, str] = {}
    seen_ip: dict[str, str] = {}
    out_flats: list[Flat] = []
    for i, raw in enumerate(flats or []):
        raw = raw or {}
        fid = _ident(raw.get("id"))
        where = f"flat {fid or i + 1}"
        if not fid:
            problems.append(f"flats.yaml: flat {i + 1} has no id")
        if _ident(raw.get("floor")) not in floor_ids:
            problems.append(f"flats.yaml: {where} is on floor '{raw.get('floor')}', which building.yaml doesn't have")
        cfg = {k: copy.deepcopy(raw.get(k, tpl[k])) for k in FLAT_OVERRIDABLE}
        devices = []
        for j, d in enumerate(raw.get("devices") or []):
            d = d or {}
            t = d.get("type")
            if t not in DEVICE_TYPES:
                problems.append(f"flats.yaml: {where} device {j + 1} has an unknown type '{t}'")
                continue
            mac = normalise_mac(d.get("mac"))
            if not mac:
                problems.append(f"flats.yaml: {where} {t} has no valid MAC address")
            elif mac in seen_mac:
                problems.append(f"flats.yaml: MAC {mac} is used by {seen_mac[mac]} and {where}")
            else:
                seen_mac[mac] = where
            ip = _ident(d.get("ip"))
            try:
                ip = str(ipaddress.ip_address(ip)) if ip else ""
            except ValueError:
                problems.append(f"flats.yaml: {where} {t} has an invalid IP address '{ip}'")
                ip = ""
            if ip and ip in seen_ip:
                problems.append(f"flats.yaml: IP address {ip} is used by {seen_ip[ip]} and {where}")
            elif ip:
                seen_ip[ip] = where
            extra = {k: v for k, v in d.items() if k not in ("type", "mac", "ip")}
            devices.append(Device(t, mac, ip, fid, extra))
        for role in ("lights", "ventilation", "leak", "water", "heating", "environment"):
            if cfg["heating"] == "relay" and role == "heating":
                role = "heating_relay"
            # Kinds a flat can have several of (heaters, towel rails, lights) aren't limited, as in areas.py
            n = sum(1 for d in devices if d.role == role and not DEVICE_TYPES[d.type].get("many"))
            if n > 1:
                problems.append(f"flats.yaml: {where} has {n} {role} devices; one is expected")
        appliances = [d.extra.get("appliance") for d in devices if d.role == "appliance"]
        for a in appliances:
            if a not in cfg["appliances"]:
                problems.append(f"flats.yaml: {where} has a power monitor for '{a}', which isn't in its appliances")
        out_flats.append(Flat(fid, _ident(raw.get("floor")), devices, [str(x) for x in cfg["lights"]],
                              cfg["ventilation"], list(cfg["appliances"]), list(cfg["power"]), cfg["heating"],
                              dict(raw.get("guard") or {})))
    if len({f.id for f in out_flats}) != len(out_flats):
        problems.append("flats.yaml: two flats have the same id")

    if problems:
        raise SiteError(problems)
    return Building(
        operator=_ident(b["operator"]),
        id=_ident(b["id"]),
        name=_ident(b.get("name")) or _ident(b["id"]),
        timezone=_ident(b.get("timezone")) or "Europe/London",
        floors=floors,
        site_controller_host=_ident((b.get("site_controller") or {}).get("host")),
        site_controller_address=_ident((b.get("site_controller") or {}).get("url")),
        site_controller_port=int((b.get("site_controller") or {}).get("port") or SITE_PORT),
        bus_port=int((b.get("site_controller") or {}).get("bus_port") or BUS_PORT),
        settings=settings,
        template=tpl,
        flats=out_flats,
        from_ha=not out_flats,
    )


def load_folder(folder: str | Path) -> Building:
    """Loads a building folder of luxeia-sites (building, template, flats)."""
    import yaml  # only the commissioning tool needs YAML

    folder = Path(folder)

    def read(name: str, required: bool):
        p = folder / name
        if not p.exists():
            if required:
                raise SiteError([f"{name} is missing from {folder}"])
            return None
        try:
            return yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise SiteError([f"{name} can't be read: {e}"]) from e

    building = read("building.yaml", True)
    template = read("template.yaml", False)
    flats = read("flats.yaml", False) or {}
    return building_from_dict(building, template, flats.get("flats") or [])


def building_to_dict(b: Building) -> dict:
    """The JSON a floor controller is given (just its own floor's flats is fine)."""
    return {
        "building": {
            "operator": b.operator,
            "id": b.id,
            "name": b.name,
            "timezone": b.timezone,
            "floors": [{"id": f.id, "controller": {"host": f.controller_host,
                                                   **({"port": f.controller_port} if f.controller_port != GATEWAY_PORT else {})}} for f in b.floors],
            "site_controller": {"host": b.site_controller_host,
                                **({"url": b.site_controller_address} if b.site_controller_address else {}),
                                **({"port": b.site_controller_port} if b.site_controller_port != SITE_PORT else {}),
                                **({"bus_port": b.bus_port} if b.bus_port != BUS_PORT else {})},
            "settings": b.settings,
        },
        "template": b.template,
        "flats": [
            {
                "id": f.id,
                "floor": f.floor,
                "lights": f.lights,
                "ventilation": f.ventilation,
                "appliances": f.appliances,
                "power": f.power,
                "heating": f.heating,
                "devices": [{"type": d.type, "mac": d.mac, "ip": d.ip, **d.extra} for d in f.devices],
                **({"guard": f.guard} if f.guard else {}),
            }
            for f in b.flats
        ],
    }
