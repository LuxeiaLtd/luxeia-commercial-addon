"""Ties the floor controller together: keeps each flat's state from Home
Assistant, applies the rules and leak protection, and runs commands
(docs/floor-controller.md)."""

from __future__ import annotations

import asyncio
import dataclasses
import copy
import json
import logging
import time
from typing import Callable

import aiohttp

from luxeia_site import Building
from luxeia_site import custom_policies
from luxeia_site import settings as site_settings

from . import alerts, leak, logbook, policy, rules, schedules
from .ha import HA, HAError
from .mapping import FlatEntities, map_floor
from .state import GONE, available, dims, flat_state, heating_kind, parse_time, room_heaters, room_reading, tenant_view, towel_rails
from .store import Store

log = logging.getLogger(__name__)

TICK_SECONDS = 5
GUARD_CHECK_SECONDS = 60
PAIR_SECONDS = 15 * 60          # a screen's set-up code lasts this long, then it shows a new one
PAIR_MAX_WAITING = 40           # set-up codes waiting at once, per floor
PAIR_PER_SOURCE = 4             # of those, from one address: a new one replaces its oldest
PAIR_LETTERS = "ACDEFGHJKMNPQRTUVWXY34679"  # nothing mistakable (no 0/O, 1/I/L, 2/Z, 5/S, 8/B)
REGISTRY_EVENTS = ("area_registry_updated", "device_registry_updated", "entity_registry_updated")
REGISTRY_WAIT = 10   # registry changes come in bursts (an installer moving devices): wait for them to stop
AUTOMATION_SETTLE_SECONDS = 12  # Home Assistant acts on a saved automation within ~7s (measured in the replica)
RESEND_SECONDS = 60  # the same setting isn't sent to a device more often than this


def leak_automation(flat: str, moisture: str, valve: str) -> dict:
    """Layer 4: a plain Home Assistant automation that closes the flat's valve
    on its Flood sensor, so leak protection doesn't depend on this add-on."""
    return {
        "id": f"luxeia_leak_{flat.replace('.', '_')}",
        "alias": f"Luxeia: flat {flat} leak shut-off",
        "description": "Made by the Luxeia floor controller. Don't edit: it's put back as it was.",
        "mode": "single",
        "triggers": [{"trigger": "state", "entity_id": moisture, "to": "on"}],
        "conditions": [],
        "actions": [{"action": "valve.close_valve", "target": {"entity_id": valve}}],
    }


MODE_NAMES = {"background": "Low", "normal": "Normal", "boost": "Boost", "purge": "Purge"}


def _deg(v) -> str:
    return f"{float(v):g}°"


ACTIONS = {
    "lights.set": "switch the light", "lights.all": "switch the lights", "heating.set": "set the heating",
    "ventilation.boost": "boost the ventilation", "ventilation.cancel_boost": "stop the boost",
    "language.set": "set the flat's language", "welcome.done": "finish the screen's welcome",
    "schedule.set": "change the flat's schedule", "towel_rail.temperature": "set the towel rail's temperature",
    "tour.done": "finish the phone app's tour", "heater.power": "switch the heater on or off",
    "heating.override": "set the heating", "ventilation.override": "set the ventilation",
    "occupancy.set": "change whether the flat is let", "water.close": "turn the water off",
    "water.reopen": "turn the water back on",
    "screen.pair": "set up the screen", "screen.stop": "stop the screen",
    "maintenance.start": "put the flat in maintenance mode", "maintenance.end": "end maintenance mode",
    "heater.set": "set the heater", "towel_rail.set": "set the towel rail",
}


def refused(command: str, error: str) -> str:
    return f"Couldn't {ACTIONS.get(command, 'do that')}: {error[:1].lower()}{error[1:]}"


LANGUAGE_NAMES = {"en": "English", "zh-Hans": "Chinese (Simplified)", "zh-Hant": "Chinese (Traditional)", "hi": "Hindi", "ur": "Urdu",
                  "ar": "Arabic", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese"}


def describe(command: str, changes: dict, body: dict, flat) -> str:
    """An action in plain words for the log ('' only for the water, which leak.py describes itself)."""
    if command == "lights.set":
        names = list(getattr(flat, "lights", None) or [])
        c = body.get("circuit")
        name = names[int(c)] if str(c).isdigit() and int(c) < len(names) else "A light"
        if body.get("brightness") is not None:
            return f"{name} dimmed to {int(body['brightness'])}%"
        return f"{name} switched {'on' if body.get('on') else 'off'}"
    if command == "lights.all":
        return f"Every light switched {'on' if body.get('on') else 'off'}"
    if command == "heating.override":
        ov = changes.get("heating_override")
        if not ov:
            return "Heating handed back to the tenant"
        return f"Heating set to {_deg(ov['target'])} by building management" if "target" in ov else f"Heating limited to {_deg(ov['max'])}"
    if command == "ventilation.override":
        mode = changes.get("ventilation_override")
        return f"Ventilation set to {MODE_NAMES.get(mode, mode)} by building management" if mode else "Ventilation handed back to the tenant"
    if command == "occupancy.set" and "occupied" in changes:
        return "Flat marked let" if changes["occupied"] else "Flat marked empty"
    if command == "heating.set" and "target" in changes:
        return f"Heating set to {_deg(changes['target'])}"
    if command == "ventilation.boost":
        return "Ventilation boosted"
    if command == "language.set" and changes.get("language"):
        return f"The flat's language set to {LANGUAGE_NAMES.get(changes['language'], changes['language'])}"
    if command == "welcome.done":
        return "The screen's move-in welcome finished"
    if command == "tour.done":
        return "The phone app's first-time tour finished"
    if command == "heater.power":
        name = (body or {}).get("name") or "A heater"
        return f"{name} turned {'back on' if body.get('on') else 'off'} by building management" + ("" if body.get("on") else ", until turned back on")
    if command == "towel_rail.temperature" and "towel_temp" in changes:
        return f"Towel rail temperature chosen: {_deg(changes['towel_temp'])}"
    if command == "schedule.set" and changes.get("schedule"):
        parts = []
        h = changes["schedule"].get("heating") if "heating" in (body or {}) else None
        tw = changes["schedule"].get("towel") if "towel" in (body or {}) else None
        if h is not None:
            parts.append("heating schedule " + ("on, " + f"{len(h['periods'])} warm time{'s' if len(h['periods']) != 1 else ''}, otherwise {_deg(h['rest'])}"
                                                 if h.get("on") else "off"))
        if tw is not None:
            parts.append("towel rail schedule " + (f"on, {len(tw['slots'])} time{'s' if len(tw['slots']) != 1 else ''}" if tw.get("on") else "off"))
        return "The flat's " + " and ".join(parts) + " set"
    if command == "ventilation.cancel_boost":
        return "Ventilation boost stopped"
    if command == "ventilation.purge" and changes.get("purge_until"):
        return "Ventilation purge started (the MVHR runs it for its own set time)"
    if command == "ventilation.cancel_purge":
        return "Ventilation purge stopped"
    if command == "ventilation.bypass":
        ov = changes.get("bypass_override")
        return ("Summer bypass set to open by building management" if ov is True else "Summer bypass set to closed by building management"
                if ov is False else "Summer bypass handed back to the building's setting")
    if command == "away.end" and "away" in changes:
        return "Going away ended: the flat is back to its usual settings"
    if command == "away.controls" and changes.get("away"):
        return "The controls opened while away: the away settings are held off for a while"
    if command == "away.resume" and changes.get("away"):
        return "Back to the away settings"
    if command == "screen.pair":
        return "Screen set up"
    if command == "screen.stop":
        return "Screen stopped: it shows a set-up code until it's set up again"
    if command == "maintenance.start" and changes.get("maintenance"):
        m = changes["maintenance"]
        if m.get("permanent"):
            whole = " with the rest of the floor" if m.get("scope") == "floor" else ""
            return (f"Permanent maintenance mode started{whole}: everything in the flat is set by hand, from its screen and here, "
                    "with no building settings, until Luxeia ends it. The leak shut-off still works")
        hours = (m["until"] - m["since"]) / 3600
        whole = "with the rest of the floor" if m.get("scope") == "floor" else ""
        return (f"Maintenance mode {('started ' + whole).strip()}: everything in the flat is set by hand, from its screen and here, "
                f"with no building settings, until it's ended (planned to end in {_hours(body, hours)}). The leak shut-off still works")
    if command == "heater.set":
        return f"{body.get('name') or 'A heater'} set to {float(body.get('target')):g}° by hand (maintenance mode)"
    if command == "towel_rail.set":
        return f"Towel rail set to {float(body.get('target')):g}° by hand (maintenance mode)"
    if command == "maintenance.end" and "maintenance" in changes:
        return "Maintenance mode ended: the building puts its own settings back"
    return ""


def _who_word(role: str) -> str:
    return {"screen": "the flat's screen", "tenant": "the tenant's phone"}.get(role, "building management")


def _day_words(iso: str | None) -> str:
    from datetime import date

    try:
        d = date.fromisoformat(str(iso))
    except ValueError:
        return str(iso or "")
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B')}"


def _when(iso: str, default: float) -> float:
    """An ISO time (Home Assistant's) as seconds; `default` if it can't be read."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return default


def _hours(body: dict, total: float) -> str:
    try:
        h = float(body.get("hours"))
    except (TypeError, ValueError):
        h = total
    return f"{h:g} hour{'s' if h != 1 else ''}"


def _controlled(fe) -> set[str]:
    """The devices the floor keeps at the building's setting: heaters, towel rails, a heating relay
    and the ventilation relays."""
    return {e for e in [*fe.climates, fe.climate, fe.heating_switch, *fe.ventilation, *getattr(fe, "child_locks", {})] if e}


def _setting(st: dict | None) -> tuple:
    """What a device is set to (not what it reads): on/off or its mode, and a heater's temperature."""
    if not st:
        return (None, None)
    return (st.get("state"), (st.get("attributes") or {}).get("temperature"))


def _change_words(old: dict, new: dict) -> str:
    """What changed on a device, in plain words: "off to on", "heat to 24°"."""
    def words(st):
        t = (st.get("attributes") or {}).get("temperature")
        return f"{st.get('state')}" + (f" at {t:g}°" if isinstance(t, (int, float)) else "")
    return f"{words(old)} to {words(new)}"


def _num_or(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _who_changed(st: dict | None, own_users: set | frozenset = frozenset()) -> str:
    """Who changed a device, from Home Assistant's context for the change (the floor's own changes
    are told apart before this, by what it sent). Home Assistant stamps a device's next change with
    the context of the last command it was sent for a few seconds, so a change on the device itself
    just after the floor set it carries the floor's own account (`own_users`): that isn't someone in
    Home Assistant (the owner's panel heater, 20 December 2026)."""
    ctx = (st or {}).get("context") or {}
    if ctx.get("user_id") and ctx["user_id"] in own_users:
        return "on the device itself or its own app"
    if ctx.get("parent_id"):
        return "by a Home Assistant automation or script"
    if ctx.get("user_id"):
        return "by someone in Home Assistant"
    return "on the device itself or its own app"


def _name(states: dict, eid: str, fallback: str) -> str:
    return ((states.get(eid) or {}).get("attributes") or {}).get("friendly_name") or fallback


def _clock_words(t: float, tz: str) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        d = datetime.fromtimestamp(t, ZoneInfo(tz or "Europe/London"))
    except Exception:
        d = datetime.fromtimestamp(t)
    h = d.hour % 12 or 12
    return f"{h}:{d.minute:02d}{'am' if d.hour < 12 else 'pm'}"


class Controller:
    def __init__(self, building: Building, floor: str, store: Store, ha: HA, clock: Callable[[], float] = time.time):
        self.building = building
        self.floor = floor
        self.store = store
        self.ha = ha
        self.clock = clock
        # The site file's settings are the defaults; changes made in the
        # facilities app come over the site bus and are kept here, so the
        # floor runs to them even without the site NUC
        self.default_settings = copy.deepcopy(building.settings)
        self.settings = building.settings
        kept = self.store.read_json("settings.json", {})
        if kept:
            merged, problems = site_settings.apply(self.default_settings, kept)
            if problems:
                log.warning("the kept settings can't be used (%s); using the site file's", "; ".join(problems))
            else:
                self.settings.update(merged)
        self.flats = {f.id: f for f in building.flats_on(floor)}
        self.entities: dict[str, FlatEntities] = {}
        self.owner: dict[str, str] = {}  # entity_id → flat
        self.states: dict[str, dict] = {}
        self.conditions: dict[str, dict] = {f: {} for f in self.flats}
        self.views: dict[str, dict] = {}
        self.listeners: set[Callable[[str, dict], None]] = set()
        self._sent: dict[tuple, float] = {}
        # For the log (every change the floor makes by itself says why): the last setting logged
        # for each device, who changed a device by hand (put back, or left while the policy "Put
        # back changes made by hand" is off), and which of the building's own policies apply
        self._said: dict[str, object] = {}
        self._hand: dict[str, str] = {}
        # The accounts the floor's own commands arrive in Home Assistant as (from each command's
        # answer), and devices to set again even if they look right: back after a power cut or
        # dropping off the network ("back"), or the regular check (heating.reassert_minutes)
        self._own_users: set[str] = set()
        self._force: dict[str, str] = {}
        self._reasserted = 0.0
        self._soon_tasks: dict[str, asyncio.Task] = {}
        self.looked_again = True  # False from each connection until the first second look (look_again)
        self._held: dict[str, object] = {}
        self._manual_now: set[str] = set()   # flats in maintenance mode with a press to carry out (_maintenance)
        self._humid: dict[str, list] = {}    # each flat's recent humidity readings, for spotting a shower
        self._pol_active: dict[str, set[str]] = {}
        self.ha_ok = False
        self.ready = False  # connected, every flat mapped and its leak automation saved
        self.guard_running: dict[str, bool | None] = {}
        self._http: aiohttp.ClientSession | None = None
        self.pairings: dict[str, dict] = {}  # screen's token → {"code", "expires", "key", "flat"}
        # Messages to tenants from facilities (docs/messages.md), kept so a restart
        # or the site NUC being away doesn't lose them
        self.messages: list[dict] = self.store.read_json("messages.json", [])
        # Each flat's screen as the gateway sees it: {flat: {"address", "last"}} kept, and how many
        # connections it has open now; with Home Assistant's sign-ins (signin.py, set by __main__)
        self.screens: dict[str, dict] = self.store.read_json("screens.json", {})
        self.screens_open: dict[str, int] = {}
        self.started = self.clock()
        self.signin = None
        for fid in self.flats:
            rec = self.store.flats.setdefault(fid, rules.new_flat_record(self.settings))
            rec.setdefault("leak", leak.new_state())
        # Flats found in this floor's Home Assistant's areas (luxeia_site/areas.py), when the
        # layout lists none: told to the site bus (bus.py) whenever they change
        self.found = None
        self.flats_listeners: set[Callable[[], None]] = set()
        self._registry_task: asyncio.Task | None = None
        self._signature = ""
        self._reload = asyncio.Lock()

    # --- this floor's flats, from Home Assistant's areas ------------------------
    def take_flats(self, found) -> bool:
        """Uses the flats found in Home Assistant's areas; True if they changed."""
        before = json.dumps(self.found.summary(), sort_keys=True) if self.found else ""
        self.found = found
        mine = {f.id: f for f in found.flats}
        self.building.flats = [f for f in self.building.flats if f.floor != self.floor] + found.flats
        for fid in [x for x in self.flats if x not in mine]:
            self.views.pop(fid, None)
            self.conditions.pop(fid, None)
            log.warning("Flat %s is no longer in this floor's Home Assistant", fid)
        for fid in mine:
            if fid not in self.flats:
                log.info("Flat %s found in Home Assistant (area '%s')", fid, found.areas.get(fid, ""))
            self.conditions.setdefault(fid, {})
            rec = self.store.flats.setdefault(fid, rules.new_flat_record(self.settings))
            rec.setdefault("leak", leak.new_state())
        self.flats = mine
        changed = json.dumps(found.summary(), sort_keys=True) != before
        if changed:
            for p in found.problems:
                log.warning("%s", p)
            if found.ignored:
                log.info("Areas that aren't flats: %s", ", ".join(found.ignored))
        return changed

    def take_welcome(self, data: dict) -> None:
        """The site's current tenancies on this floor (site/welcome/<floor>): a new tenancy's screen
        shows the move-in welcome once, greeting the tenant by first name if facilities gave one."""
        now = self.clock()
        changed = False
        for fid, rec in self.store.flats.items():
            cur = data.get(fid) if isinstance(data.get(fid), dict) else None
            tid = str(cur.get("t") or "") if cur else ""
            name = str(cur.get("name") or "")[:30] if cur else ""
            want_name = name if tid and rec.get("welcomed") != tid else None
            if rec.get("tenancy") != (tid or None) or rec.get("welcome_name") != want_name:
                rec["tenancy"] = tid or None
                rec["welcome_name"] = want_name
                changed = True
                if fid in self.entities:
                    self._refresh(fid, now)
        if changed:
            self.store.save()

    def on_event(self, event: str, data: dict) -> None:
        """An area, device or entity changed in Home Assistant: the flats are looked at again
        once the changes stop for a moment."""
        if event not in REGISTRY_EVENTS:
            return
        if self._registry_task and not self._registry_task.done():
            self._registry_task.cancel()
        self._registry_task = asyncio.create_task(self._registry_changed())

    async def _registry_changed(self) -> None:
        await asyncio.sleep(REGISTRY_WAIT)
        try:
            await self.load(only_if_changed=True)
        except (HAError, asyncio.TimeoutError, OSError) as e:
            log.warning("couldn't look at the flats again after a change in Home Assistant: %s", e)

    # --- start-up -------------------------------------------------------------
    async def load(self, only_if_changed: bool = False) -> None:
        async with self._reload:
            await self._load(only_if_changed)

    async def _load(self, only_if_changed: bool) -> None:
        # Changes that arrive while the snapshot is being read are kept and
        # applied after it, if they're newer: overwriting them with the older
        # snapshot once left a dried leak sensor "wet" (found in the replica)
        self._early = []
        self._loading = True
        try:
            devices, ents, snapshot = await asyncio.gather(self.ha.devices(), self.ha.entities(), self.ha.states())
            areas = await self.ha.areas() if self.building.from_ha else []
            for eid, new in self._early:
                old = snapshot.get(eid)
                if new is None:
                    snapshot.pop(eid, None)
                elif not old or (new.get("last_updated") or "") >= (old.get("last_updated") or ""):
                    snapshot[eid] = new
            if self.building.from_ha:
                from luxeia_site import areas as ha_areas

                found = ha_areas.find(self.floor, areas, devices, ents, snapshot, self.building.template,
                                      self.settings.get("device_models") or None)
                flats_changed = self.take_flats(found)
            else:
                flats_changed = False
            entities = map_floor(self.building, self.floor, devices, ents, snapshot)
            signature = json.dumps([self.found.summary() if self.found else None,
                                    # what each entity was taken to be, not only which there are: a second look
                                    # after Home Assistant restarts can find a leak sensor or meter the first missed
                                    {fid: dataclasses.asdict(fe) for fid, fe in entities.items()}], sort_keys=True, default=str)
            # The MVHR's relays as Home Assistant names them (Boost, Purge, Bypass), in place of the template's.
            # Before anything else: take_flats has just put back fresh flats with the layout's order, and a look
            # that finds nothing new stops below (Studio 05, 21 December 2026: from then on its Purge worked
            # the Boost relay and its Bypass the Purge relay)
            for fid, fe in entities.items():
                if fe.vent and fid in self.flats and self.flats[fid].ventilation != fe.vent:
                    self.flats[fid] = dataclasses.replace(self.flats[fid], ventilation=fe.vent)
            if only_if_changed and signature == self._signature:
                return
            self._signature = signature
            self.states = snapshot
            self.entities = entities
            self.owner = {e: fid for fid, fe in self.entities.items() for e in fe.all_entities()}
        finally:
            self._loading = False
            self._early = []
        self.ha_ok = True
        now = self.clock()
        for fid, fe in self.entities.items():
            if fe.missing:
                log.warning("flat %s: not found in Home Assistant: %s", fid, ", ".join(fe.missing))
            if fe.ventilation:
                log.info("flat %s: %s", fid, self.vent_words(fid, fe))
            # Seed leak protection with what the devices say now
            if fe.valve:
                await self._leak(fid, {"type": "valve", "state": (self.states.get(fe.valve) or {}).get("state", "")}, now, quiet=True)
            # Either way: a sensor that dried while this was off must stop counting as wet
            moisture = (self.states.get(fe.flood_moisture) or {}).get("state") if fe.flood_moisture else None
            if moisture in ("on", "off"):
                await self._leak(fid, {"type": "moisture", "wet": moisture == "on"}, now)
        if not self.building.from_ha:
            await self._areas(devices)  # areas made from the layout, for people reading Home Assistant
        await self.install_leak_automations()
        await self.tick()
        self.ready = True
        if flats_changed or not only_if_changed:
            for listener in list(self.flats_listeners):
                try:
                    listener()
                except Exception:
                    log.exception("telling the site bus about the flats failed")
        log.info("Ready: %d flats running, leak automations in Home Assistant", len(self.entities))

    async def _areas(self, devices: list[dict]) -> None:
        """Each flat gets an area named after it, for people reading Home Assistant."""
        try:
            areas = {a["name"]: a["area_id"] for a in await self.ha.areas()}
            current = {d["id"]: d.get("area_id") for d in devices}
            for fid, fe in self.entities.items():
                name = f"Flat {fid}"
                if name not in areas:
                    areas[name] = (await self.ha.create_area(name))["area_id"]
                for d in fe.devices.values():
                    if current.get(d["device_id"]) != areas[name]:
                        await self.ha.set_device_area(d["device_id"], areas[name])
        except HAError as e:
            log.warning("couldn't set the flats' areas: %s", e)

    async def install_leak_automations(self) -> None:
        """Layer 4 in Home Assistant itself, so a flat's water still goes off
        if this add-on stops. Put back as it should be on every start; only
        saved when different, so a restart saves nothing.

        Home Assistant takes a few seconds after a save before it acts on an
        automation (up to about 7 in the replica, which found this): once any
        were saved, this waits before the floor counts as ready."""
        saved = 0
        for config in self.leak_automations():
            try:
                if await self.ha.automation_config(config["id"]) != config:
                    await self.ha.automation(config)
                    saved += 1
            except (HAError, aiohttp.ClientError) as e:
                log.error("couldn't save the leak automation %s: %s", config["id"], e)
        if saved:
            log.info("Saved %d leak automation(s) in Home Assistant; waiting %ss for it to take them in", saved, AUTOMATION_SETTLE_SECONDS)
            await asyncio.sleep(AUTOMATION_SETTLE_SECONDS)

    def leak_automations(self) -> list[dict]:
        return [leak_automation(fid, fe.flood_moisture, fe.valve)
                for fid, fe in self.entities.items() if fe.flood_moisture and fe.valve]

    # --- Home Assistant's events ----------------------------------------------
    async def on_state(self, entity_id: str, new: dict | None) -> None:
        if getattr(self, "_loading", False):
            self._early.append((entity_id, new))
            return
        old = self.states.get(entity_id)
        if new is None:
            self.states.pop(entity_id, None)
        else:
            self.states[entity_id] = new
        fid = self.owner.get(entity_id)
        if not fid:
            return
        fe = self.entities[fid]
        now = self.clock()
        if entity_id == fe.flood_moisture and new and new.get("state") in ("on", "off"):
            await self._leak(fid, {"type": "moisture", "wet": new["state"] == "on"}, now)
        elif entity_id == fe.valve and new:
            await self._leak(fid, {"type": "valve", "state": new.get("state", "")}, now)
        elif (new and entity_id in _controlled(fe) and (old or {}).get("state") in GONE and new.get("state") not in GONE
              and (entity_id in fe.climates or entity_id in fe.child_locks)):
            # A heater (or its buttons' lock) back after a power cut or dropping off the network: what it
            # says it's set to can't be trusted (the owner's panel heater was changed while it started up,
            # and kept it), so the building's setting is sent again whatever it reports
            # Done shortly after, once per flat, outside the event queue: after Home Assistant restarts
            # every heater comes back at once, and a leak sensor's event must never wait behind them
            self._force[entity_id] = "back"
            for k in (entity_id, entity_id + "#mode"):
                self._sent.pop(k, None)
                self._said.pop(k, None)
            self._soon(fid)
        elif new and entity_id in _controlled(fe) and _setting(old) != _setting(new) and not self._ours(entity_id, old, new, now):
            # Someone changed a device the building sets (on the device, its own app, Home
            # Assistant or an automation of its own). With the policy "Put back changes made by
            # hand" on (the default) the building's setting goes back at once, not at the next
            # resend; off, the change is left until the building's own setting next changes. Our
            # own change arriving is told apart by what we sent, so this can't go round in circles
            self._hand[entity_id] = _who_changed(new, self._own_users)
            self._sent.pop(entity_id, None)
            self._sent.pop(entity_id + "#mode", None)
            if not rules.policy_on(self.settings, "put_back"):
                self._held[entity_id] = None
            try:
                await self._reconcile(fid, now)
            except HAError as e:
                log.warning("Flat %s: couldn't put %s back: %s", fid, entity_id, e)
            finally:
                self._hand.pop(entity_id, None)
        # Everything is logged (the owner, 22 December 2026): a light, heater, towel rail, fresh-air relay
        # or the valve changed by anything but this floor (a wall switch, the device's own buttons, Home
        # Assistant), whether or not the building then puts it back
        if (new and old and entity_id in (set(fe.lights) | set(_controlled(fe)) | ({fe.valve} if fe.valve else set()))
                and old.get("state") not in GONE and new.get("state") not in GONE
                and _setting(old) != _setting(new) and not self._ours(entity_id, old, new, now)):
            self.store.audit(fid, f"{_name(self.states, entity_id, entity_id)} changed at the device: {_change_words(old, new)}",
                             by=_who_changed(new, self._own_users))
        self._refresh(fid, now)

    # --- leak protection --------------------------------------------------------
    async def _leak(self, fid: str, event: dict, now: float, by: str = "system", quiet: bool = False) -> str:
        rec = self.store.flats[fid]
        fe = self.entities.get(fid)
        valve = bool(fe and fe.valve)
        if not valve:
            # A flat without a water valve (a leak sensor alone, or nothing): there's nothing to turn
            # off, so no retrying, no "water off" from an empty-flat policy, and an earlier one is let go
            if event["type"] in ("tick", "close"):
                if rec["leak"].get("closed_by_facilities") or rec["leak"].get("expect"):
                    rec["leak"] = {**rec["leak"], "closed_by_facilities": False, "expect": "", "attempts": 0}
                    self.store.save()
                return ""
        new, actions, error = leak.step(rec["leak"], event, now)
        if error:
            return error
        if not valve and new.get("latched") and not rec["leak"].get("latched"):
            log.warning("Flat %s: water detected under the shower, but it has no water valve in Home Assistant to turn off: "
                        "someone needs to turn it off at the stopcock", fid)
        rec["leak"] = new
        self.store.save()
        for a in actions:
            if a[0] in ("close_valve", "open_valve"):
                if valve:
                    await self._call_valve(fid, a[0])
            elif a[0] == "reset_guard":
                await self.reset_guard(fid)
            elif a[0] == "audit" and not quiet:
                person = event["type"] in ("reopen", "close")
                extra = {"reason": event["reason"]} if person and event.get("reason") else {}
                text = a[1]
                if not valve:
                    text = ({"reopen": f"Leak alert cleared by {event.get('by') or 'building management'} (this flat has no water valve)"}.get(event["type"])
                            or text.replace(": turning the water off", ": this flat has no water valve, so turn it off at the stopcock")
                            .replace("the water stays off until building management turn it back on", "clear the alert once the flat has been checked"))
                self.store.audit(fid, text, by=by if person else "system", **extra)
        return ""

    async def _call_valve(self, fid: str, service: str) -> None:
        valve = self.entities.get(fid, FlatEntities(fid)).valve
        if not valve:
            log.error("flat %s: no water valve to %s", fid, service)
            return
        try:
            await self.ha.call("valve", service, valve)
        except HAError as e:
            log.error("flat %s: valve %s failed: %s", fid, service, e)

    # --- the leak guard script on each flat's Pro 3 (layer 2) ---------------------
    def _guard_url(self, fid: str, endpoint: str) -> str:
        flat = self.flats[fid]
        g = flat.guard
        pro3 = flat.device("ventilation")
        if not g.get("token") or g.get("script_id") is None or not (pro3 and pro3.ip or g.get("base")):
            return ""
        base = g.get("base") or f"http://{pro3.ip}"
        return f"{base}/script/{g['script_id']}/{endpoint}?token={g['token']}"

    async def _guard(self, fid: str, endpoint: str) -> dict | None:
        url = self._guard_url(fid, endpoint)
        if not url:
            return None
        if self._http is None:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8))
        try:
            async with self._http.get(url) as r:
                return await r.json(content_type=None) if r.status == 200 else {"_status": r.status}
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            return {"_error": str(e) or type(e).__name__}

    async def reset_guard(self, fid: str) -> None:
        """Tells the flat's leak guard the water was turned back on, so it
        doesn't close it again after a restart. Retried at the next check if
        the Pro 3 doesn't answer."""
        answer = await self._guard(fid, "reset")
        if answer is None:
            return
        if answer.get("ok"):
            self.store.flats[fid].pop("guard_reset_due", None)
        else:
            self.store.flats[fid]["guard_reset_due"] = True
            log.warning("flat %s: the leak guard didn't take the reset (%s); trying again", fid, answer)
        self.store.save()

    async def check_guards(self) -> None:
        for fid in self.flats:
            if self.store.flats[fid].get("guard_reset_due"):
                await self.reset_guard(fid)
            fe = self.entities.get(fid)
            # No valve found in the flat's area: there's nothing for a leak guard to close
            answer = await self._guard(fid, "status") if fe and fe.valve else None
            if answer is None:
                self.guard_running[fid] = None  # not set up for this flat (yet)
            else:
                self.guard_running[fid] = bool(answer.get("configured"))
            self._refresh(fid, self.clock())

    # --- the regular check ------------------------------------------------------
    async def tick(self) -> None:
        now = self.clock()
        every = float((self.settings.get("heating") or {}).get("reassert_minutes") or 15) * 60
        if now - self._reasserted >= every:
            # Every heater set again even if it looks right: a heater can hold something its state in
            # Home Assistant doesn't show (changed while it started up, or a report that got lost)
            self._reasserted = now
            for fe in self.entities.values():
                for c in fe.climates:
                    self._force.setdefault(c, "again")
                for c in fe.child_locks:
                    self._force.setdefault(c, "again")
        for fid in self.flats:
            if fid not in self.entities:
                continue
            await self._timers(fid, now)
            await self._leak(fid, {"type": "tick"}, now)
            await self._reconcile(fid, now)
            self._refresh(fid, now)

    async def _timers(self, fid: str, now: float) -> None:
        """Ends what was set to end: a towel rail's timer, "Use the controls" while away (the away
        settings come back, lights off again), and going away itself once the heating is to come back
        for the tenant's return."""
        rec = self.store.flats[fid]
        changed = False
        if rec.get("towel_until") and float(rec["towel_until"]) <= now:
            rec["towel_until"] = 0
            changed = True
        a = rec.get("away")
        if a and now >= float(a.get("warm_from") or 0):
            rec["away"] = None
            changed = True
            self.store.audit(fid, f"Going away ended: the heating comes back now, ready for the tenant's return on {_day_words(a.get('back'))}", by="system")
        elif a and a.get("controls_until") and float(a["controls_until"]) <= now:
            rec["away"] = {**a, "controls_until": 0}
            changed = True
            self.store.audit(fid, "Back to the away settings: the controls were opened from the away screen, and their time is up", by="system")
            await self._lights_off(fid, "the tenant is away and the controls' time is up")
        if changed:
            self.store.save()

    async def _lights_off(self, fid: str, why: str) -> None:
        fe = self.entities.get(fid)
        if not fe:
            return
        any_on = False
        for c, eid in enumerate(fe.lights):
            if (self.states.get(eid) or {}).get("state") == "on":
                any_on = True
                await self._light(fid, c, False)
        if any_on:
            self.store.audit(fid, f"Lights switched off: {why}", by="system")

    async def look_again(self, delays: tuple = (20, 60, 120, 240)) -> None:
        """After Home Assistant (re)connects, maps the flats again a little later. What a sensor is (a
        leak sensor, an energy meter) is only in its live state, not the registry list, and just after
        Home Assistant starts some states aren't back yet: mapped then, a flat could miss its leak
        sensor or meters until the registry next changed (found on the replica, 20 December 2026).
        Applied only if what's found changed."""
        self.looked_again = False
        missing_before = None
        for i, d in enumerate(delays):
            await asyncio.sleep(d)
            if not self.ha.connected.is_set():
                return
            before = self._signature
            try:
                await self.load(only_if_changed=True)
            except Exception:  # noqa: BLE001  (tried again at the next look, or the next connection)
                log.exception("looking at the flats again after connecting went wrong")
                continue
            # Every part of every device back, not just one: a meter whose power reading is back
            # before its energy one gave a day's figures a third short (the replica, 20 December 2026).
            # But a building always has a device or two offline: the same parts missing at two looks
            # in a row are really offline, so it's settled then rather than only at the last look
            missing = {e for fe in self.entities.values() for dv in fe.devices.values() for e in dv["entities"]
                       if not available(self.states, e)}
            settled = self._signature == before and (not missing or missing == missing_before)
            missing_before = missing
            if settled or i == len(delays) - 1:
                # Nothing new found, and every device has reported back or is really offline (or the
                # last look): reports can be given (bus._history_not_ready)
                self.looked_again = True
                return

    def _soon(self, fid: str, delay: float = 2.0) -> None:
        """Reconciles a flat a moment from now, once however often it's asked meanwhile, in its own
        task (never inside Home Assistant's event handling, where a leak sensor's event would wait)."""
        if fid in self._soon_tasks and not self._soon_tasks[fid].done():
            return

        async def later():
            await asyncio.sleep(delay)
            try:
                if self.ha.connected.is_set():
                    await self._reconcile(fid, self.clock())
                    self._refresh(fid, self.clock())
            except Exception:  # noqa: BLE001  (the next tick tries again)
                log.exception("flat %s: setting its devices again went wrong", fid)

        self._soon_tasks[fid] = asyncio.create_task(later())

    def _ours(self, entity_id: str, old: dict | None, new: dict, now: float) -> bool:
        """Whether a device's change is the floor's own, arriving: each part that changed (on/off
        or mode, a heater's temperature) shows what the floor sent it within the last minute."""
        (s0, t0), (s1, t1) = _setting(old), _setting(new)

        def sent(key: str, value) -> bool:
            last = self._sent.get(key)
            if not last or now - last[1] >= RESEND_SECONDS:
                return False
            v = last[0]
            if v in ("turn_on", "turn_off"):
                v = "on" if v == "turn_on" else "off"
            if isinstance(value, str) or value is None:
                return v == value
            return _num_or(v, None) == _num_or(value, None)

        if s0 != s1 and not (sent(entity_id, s1) or sent(entity_id + "#mode", s1)):
            return False
        if t0 != t1 and not sent(entity_id, t1):
            return False
        return True

    async def _send(self, key: tuple, coro_factory, fid: str = "", said: str = "", why: str = "") -> None:
        """Sends a setting to a device, but doesn't repeat the very same
        setting to the same device within RESEND_SECONDS (a device that's slow
        to report back isn't flooded). A different setting always goes.

        Every setting the floor sends by itself is logged with why (`said`, `why`), once per
        change: a resend of the same setting isn't logged again. One put back after a change by
        hand says who changed it."""
        entity, value = key
        now = self.clock()
        last = self._sent.get(entity)
        if last and last[0] == value and now - last[1] < RESEND_SECONDS:
            return
        self._sent[entity] = (value, now)
        if fid and said:
            self._say(fid, entity, value, said, why, self._hand.get(entity.split("#")[0], ""))
        try:
            answer = await coro_factory()
        except HAError as e:
            log.warning("%s %s failed: %s", entity, value, e)
            return
        user = ((answer or {}).get("context") or {}).get("user_id") if isinstance(answer, dict) else None
        if user:
            self._own_users.add(user)

    def _say(self, fid: str, key: str, value: object, said: str, why: str, hand: str = "") -> None:
        """Logs a setting the floor sends by itself, with why: once per change (a resend of the same
        setting isn't logged again), and always when it puts back a change by hand, saying who."""
        if not hand and self._said.get(key) == value:
            return
        self._said[key] = value
        if hand:
            text = f"{said}: put back after a change {hand}. The building keeps it there because {why}"
        else:
            text = f"{said}, because {why}"
        self.store.audit(fid, text, by="system")

    def _hold(self, entity: str, want: object, fid: str, said: str) -> bool:
        """With "Put back changes made by hand" off: whether to leave a device as someone set it.
        It's left while the building's own setting stays what it was when they changed it."""
        if entity not in self._held:
            return False
        was = self._held[entity]
        if was is None:
            self._held[entity] = want
            self.store.audit(fid, f"{said}: left as it was changed {self._hand.get(entity, 'by hand')}, as the policy “Put back changes made by hand” is off. "
                                  "The building sets it again when its own setting next changes", by="system")
            return True
        if was == want:
            return True
        del self._held[entity]
        return False

    def effects(self, fid: str, now: float) -> dict:
        """What the building's own policies do to a flat now (luxeia_site/custom_policies.py), and the
        flat's own schedules (luxeia_floor/schedules.py)."""
        fx = self._policy_effects(fid, now)
        rec, tz = self.store.flats[fid], self.building.timezone
        sh, st = schedules.heating_now(rec, tz, now), schedules.towel_now(rec, tz, now)
        if sh:
            fx["schedule_heating"] = sh
        if st:
            fx["schedule_towel"] = st
        fx["schedule_next"] = {"heating": schedules.heating_next(rec, tz, now), "towel": schedules.towel_next(rec, tz, now)}
        return fx

    def _policy_effects(self, fid: str, now: float) -> dict:
        pols = (self.settings.get("policies") or {}).get("custom") or []
        if not pols:
            self._pol_active.pop(fid, None)
            return {"active": []}
        env = (self.views.get(fid) or {}).get("environment") or {}
        readings = {k: env.get(k) for k in ("temperature", "humidity", "co2")}
        wd, minute = custom_policies.local_time(now, self.building.timezone)
        fx = custom_policies.effects(pols, bool(self.store.flats[fid].get("occupied")), self.floor, readings, wd, minute,
                                     self._pol_active.get(fid, set()))
        before = self._pol_active.get(fid, set())
        after = set(fx["active"])
        if after != before:
            names = {p["id"]: p["name"] for p in pols}
            for pid in after - before:
                self.store.audit(fid, f"The building's policy “{names.get(pid, pid)}” now applies to this flat", by="system")
            for pid in before - after:
                if pid in names:
                    self.store.audit(fid, f"The building's policy “{names[pid]}” no longer applies to this flat", by="system")
            self._pol_active[fid] = after
        return fx

    async def _reconcile(self, fid: str, now: float) -> None:
        if fid not in self.entities:
            return  # not connected to Home Assistant yet: applied once it is (load → tick)
        flat, fe, rec = self.flats[fid], self.entities[fid], self.store.flats[fid]
        if rec.get("boost_until") and rec["boost_until"] <= now:
            rec["boost_until"] = 0
            rec.pop("boost_from", None)
            self.store.save()
        if rules.in_maintenance(rec):
            # Maintenance mode is manual (the owner, 21 December 2026): no building settings, nothing put
            # back; the heaters' own buttons unlocked; a press on the screen or here carried out as it is
            # (the leak shut-off apart, which doesn't come through here)
            await self._maintenance(fid, rec, now)
            return
        # A shower: the humidity jumping boosts the fresh air by itself until it's dry (policies.shower_boost)
        hum = _num_or((self.states.get(fe.humidity) or {}).get("state"), None) if fe.humidity else None
        if hum is not None and fe.ventilation:
            samples = self._humid.setdefault(fid, [])
            happened = rules.shower(rec, samples, hum, now, self.settings)
            if not samples or now - samples[-1][0] >= 30:
                samples.append((now, hum))
                del samples[:-60]
            if happened:
                if happened == "start":
                    rec["shower_started"] = True
                self.store.save()
                self.store.audit(fid, "Fresh air boosted by itself after a shower" if happened == "start" else "The shower's boost ended: the air is dry again",
                                 by="the building", reason=f"humidity {hum:g}%")
        fx = self.effects(fid, now)
        # Heating
        target, why = rules.heating_why(rec, self.settings, fx, now)
        kind = heating_kind(flat, fe, self.states, self.settings)
        if kind == "climate":
            # Every room heater to the flat's temperature: from the room's own reading (the room
            # sensor, else the screen) by default, else each heater's own thermostat
            room, read_at = room_reading(fe, self.states, self.settings)
            age = now - parse_time(read_at) if read_at else float("inf")
            for c in room_heaters(fe, self.states, self.settings):
                if not available(self.states, c):
                    continue
                st = self.states[c]
                a = st.get("attributes") or {}
                name = _name(self.states, c, "The heater")
                if await self._kept_off(fid, rec, c, name, room):
                    continue
                if self._hold(c, ("heat", target), fid, name):
                    continue
                forced = self._force.pop(c, None)
                back = "it came back after a power cut or dropping off the network, and what it's set to can't be trusted, so it's set again. " if forced == "back" else ""
                modes = a.get("hvac_modes") or ["heat"]
                if (st.get("state") != "heat" or forced) and "heat" in modes:
                    # Off, or on its own programme ("auto"): the building sets it
                    await self._send((c + "#mode", "heat"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="heat"),
                                     fid, f"{name} switched to heating",
                                     back + (f"it was {'off' if st.get('state') == 'off' else 'on its own programme'}, and " if st.get("state") != "heat" else "")
                                     + f"the flat is to be {target:g}°: {why}")
                want, how = target, f"the flat is to be {target:g}°: {why}"
                if rules.heater_by_room(_num_or(a.get("current_temperature"), None), room, self.settings):
                    lo, hi = _num_or(a.get("min_temp"), 5.0), _num_or(a.get("max_temp"), 35.0)
                    calling = _num_or(a.get("temperature"), lo) > lo
                    standby = _num_or((self.settings.get("heating") or {}).get("standby"), 7.0)
                    calling = _num_or(a.get("temperature"), lo) > max(lo, standby)
                    want = rules.room_heater_setpoint(room, target, calling, age, _num_or(a.get("current_temperature"), None),
                                                      lo, hi, _num_or(a.get("target_temp_step"), 1.0) or 1.0, standby=standby)
                    own = _num_or(a.get("current_temperature"), None)
                    if room is None or age > rules.RELAY_MAX_BLIND_SECONDS:
                        how = f"the flat is to be {target:g}° ({why}), and with no fresh room reading the heater's own thermostat keeps it"
                    elif want <= max(lo, standby):
                        how = (f"the room is {room:g}°, warm enough for the flat's {target:g}°, so it waits at {want:g}° until the room needs heat ({why}). It's worked from the room's reading"
                               + (f" as its own thermometer reads {own:g}°" if own is not None else ""))
                    else:
                        how = (f"the room is {room:g}°, below the flat's {target:g}°, so it's asked for a few degrees more than it reads to make it heat ({why}). It's worked from the room's reading"
                               + (f" as its own thermometer reads {own:g}°" if own is not None else ""))
                if a.get("temperature") != want or forced:
                    await self._send((c, want), lambda c=c, w=want: self.ha.call("climate", "set_temperature", c, temperature=w),
                                     fid, f"{name} set to {want:g}°", back + how)
        # Heaters' own buttons locked (their child lock), so nobody changes them at the heater: a
        # policy, on unless switched off
        if rules.policy_on(self.settings, "heater_child_lock"):
            for lk_e, hname in fe.child_locks.items():
                if not available(self.states, lk_e):
                    continue
                forced = self._force.pop(lk_e, None)
                dom = lk_e.split(".")[0]
                locked = self.states[lk_e].get("state") in ("locked", "on")
                if (not locked or forced) and not self._hold(lk_e, "locked", fid, f"{hname}'s child lock"):
                    value = "locked" if dom == "lock" else "on"
                    await self._send((lk_e, value), lambda e=lk_e, d=dom: self.ha.call(d, "lock" if d == "lock" else "turn_on", e),
                                     fid, f"{hname}'s own buttons locked (its child lock)",
                                     ("it came back after a power cut or dropping off the network, so it's locked again. " if forced == "back" else "")
                                     + "the policy “Lock heaters' own buttons” is on, so nobody changes the heater at the heater")
        # Towel rails: on while their timer from the flat's screen runs, else off (the policy "Towel
        # rails run on a timer"), always off in an empty flat or while the tenant is away
        rail, rail_why = rules.towel_why(rec, self.settings, now, fx)
        if rail == "on" and rec.get("towel_until"):
            rail_why += f" until {_clock_words(rec['towel_until'], self.building.timezone)}"
        for c in towel_rails(fe, self.states, self.settings):
            if available(self.states, c) and c in (rec.get("heaters_off") or {}):
                await self._kept_off(fid, rec, c, _name(self.states, c, "The towel rail"), None)
        if rail:
            for c in towel_rails(fe, self.states, self.settings):
                if not available(self.states, c) or c in (rec.get("heaters_off") or {}):
                    continue
                st = self.states[c]
                name = _name(self.states, c, "The towel rail")
                forced = self._force.pop(c, None) is not None
                if rail == "off" and (st.get("state") != "off" or forced) and not self._hold(c, ("off", rail_why), fid, name):
                    await self._send((c + "#mode", "off"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="off"),
                                     fid, f"{name} switched off", rail_why)
                elif rail == "on" and (st.get("state") == "off" or forced) and not self._hold(c, ("on", rail_why), fid, name):
                    mode = "heat" if "heat" in ((st.get("attributes") or {}).get("hvac_modes") or ["heat"]) else ((st.get("attributes") or {}).get("hvac_modes") or ["heat"])[0]
                    await self._send((c + "#mode", mode), lambda c=c, m=mode: self.ha.call("climate", "set_hvac_mode", c, hvac_mode=m),
                                     fid, f"{name} switched on", rail_why)
                # Towel rails have no child lock (the owner, 22 December 2026), so the building sets their
                # temperature: on, the building's own (never whatever it was last set to)
                if rail == "on":
                    want = self._rail_temperature(c, "temperature", self._towel_choice(rec, fx))
                    if want is not None and _num_or((st.get("attributes") or {}).get("temperature"), None) != want \
                            and not self._hold(c + "#t", ("temperature", want), fid, name):
                        await self._send((c, want), lambda c=c, w=want: self.ha.call("climate", "set_temperature", c, temperature=w),
                                         fid, f"{name} set to {want:g}°", "the building's towel rail temperature (Settings › Towel rails)")
        # …and never above the building's highest, whoever set it and wherever: no policy holds this back
        if not rules.in_maintenance(rec):
            for c in towel_rails(fe, self.states, self.settings):
                if not available(self.states, c):
                    continue
                top = self._rail_temperature(c, "max_temperature")
                now_t = _num_or((self.states[c].get("attributes") or {}).get("temperature"), None)
                if top is not None and now_t is not None and now_t > top:
                    await self._send((c, top), lambda c=c, w=top: self.ha.call("climate", "set_temperature", c, temperature=w),
                                     fid, f"{_name(self.states, c, 'The towel rail')} brought down to {top:g}° from {now_t:g}°",
                                     f"it was set above the building's highest for a towel rail ({top:g}°, Settings › Towel rails)")
        if kind == "relay" and available(self.states, fe.heating_switch):
            t = self.states.get(fe.temperature) or {}
            try:
                current = float(t.get("state"))
            except (TypeError, ValueError):
                current = None
            age = now - parse_time(t.get("last_reported") or t.get("last_updated") or "")
            on = self.states[fe.heating_switch].get("state") == "on"
            want = rules.relay_should_heat(current, target, on, age)
            if want != on and not self._hold(fe.heating_switch, (want, target), fid, "The heating"):
                svc = "turn_on" if want else "turn_off"
                if current is None or age > rules.RELAY_MAX_BLIND_SECONDS:
                    how = "there's been no fresh room reading for 3 hours, so it's kept off to be safe"
                elif want:
                    how = f"the room is {current:g}°, below the flat's {target:g}° ({why})"
                else:
                    how = f"the room is {current:g}°, warm enough for the flat's {target:g}° ({why})"
                await self._send((fe.heating_switch, svc), lambda: self.ha.call("switch", svc, fe.heating_switch),
                                 fid, "Heating switched on" if want else "Heating switched off", how)
        # Ventilation: off before on, so two of its mode relays are never on together. The summer
        # bypass relay, where it has one, is its own setting beside the mode (rules.bypass_why)
        if len(fe.ventilation) == 3 and all(available(self.states, e) for e in fe.ventilation):
            vent = flat.ventilation
            mode, vwhy = rules.ventilation_why(rec, vent, now, self.settings, fx)
            for key in ("boost",):
                if rec.get(f"{key}_until", 0) > now and mode == key and vwhy.endswith("is running"):
                    vwhy += f" until {_clock_words(rec[f'{key}_until'], self.building.timezone)}"
            have = [self.states[e].get("state") == "on" for e in fe.ventilation]
            bidx = vent.get("bypass") if isinstance(vent.get("bypass"), int) and 0 <= vent["bypass"] < 3 else None
            room, _ = room_reading(fe, self.states, self.settings)
            bypass, bwhy = rules.bypass_why(rec, vent, room, bool(have[bidx]) if bidx is not None else False, self.settings, fx)
            want = rules.relays_for(mode, vent, bypass=bypass, have=have)
            held = next((e for e in fe.ventilation if e in self._held), None)
            if held:
                # One change by hand holds the whole ventilation (its three relays are one setting)
                for e in fe.ventilation:
                    if e != held:
                        self._held.pop(e, None)
            if want != have and not (held and self._hold(held, mode, fid, "The ventilation")):
                hand = next((self._hand[e] for e in fe.ventilation if e in self._hand), "")
                if [w for i, w in enumerate(want) if i != bidx] != [h for i, h in enumerate(have) if i != bidx]:
                    idx = (vent.get("modes") or {}).get(mode)
                    said = f"Ventilation set to {MODE_NAMES.get(mode, mode)}" + (f" (relay {idx + 1} on)" if idx is not None else " (boost and purge relays off)" if vent.get("named") else " (no relay on)")
                    self._say(fid, fid + "#ventilation", mode, said, vwhy, hand)
                if bidx is not None and want[bidx] != have[bidx]:
                    self._say(fid, fid + "#bypass", want[bidx], f"Summer bypass {'opened' if want[bidx] else 'closed'} (relay {bidx + 1} {'on' if want[bidx] else 'off'})",
                              bwhy or "it's the building's setting", hand)
                for e, w, h in zip(fe.ventilation, want, have):
                    if h and not w:
                        await self._send((e, "off"), lambda e=e: self.ha.call("switch", "turn_off", e))
                for e, w, h in zip(fe.ventilation, want, have):
                    if w and not h:
                        await self._send((e, "on"), lambda e=e: self.ha.call("switch", "turn_on", e))

    async def _maintenance(self, fid: str, rec: dict, now: float) -> None:
        fe, flat = self.entities[fid], self.flats[fid]
        mm = rec.get("maintenance") or {}
        if not mm.get("unlocked"):
            for lk_e, hname in fe.child_locks.items():
                if available(self.states, lk_e) and self.states[lk_e].get("state") in ("locked", "on"):
                    dom = lk_e.split(".")[0]
                    await self._send((lk_e, "unlocked"), lambda e=lk_e, d=dom: self.ha.call(d, "unlock" if d == "lock" else "turn_off", e),
                                     fid, f"{hname}'s own buttons unlocked (its child lock)",
                                     "the flat is in maintenance mode, so everything can be set by hand; locked again when it ends")
            mm["unlocked"] = True
            self.store.save()
        pidx = (flat.ventilation.get("modes") or {}).get("purge")
        pulse_over = isinstance(pidx, int) and pidx < len(fe.ventilation) and rec.get("purge_pulse_until", 0) <= now \
            and (self.states.get(fe.ventilation[pidx]) or {}).get("state") == "on"
        if fid not in self._manual_now and not pulse_over:
            return
        self._manual_now.discard(fid)
        # Heating: every room heater to the flat's temperature as chosen, its own thermostat doing the rest
        if rec.get("target") is not None:
            for c in room_heaters(fe, self.states, self.settings):
                await self._manual_heater(fid, c, float(rec["target"]), "")
        # Towel rail: on or off as asked
        on = bool(rec.get("towel_until") and rec["towel_until"] > now)
        for c in towel_rails(fe, self.states, self.settings):
            if available(self.states, c) and (self.states[c].get("state") != "off") != on:
                modes = (self.states[c].get("attributes") or {}).get("hvac_modes") or ["heat"]
                mode = ("heat" if "heat" in modes else modes[0]) if on else "off"
                await self._send((c + "#mode", mode), lambda c=c, m=mode: self.ha.call("climate", "set_hvac_mode", c, hvac_mode=m),
                                 fid, f"{_name(self.states, c, 'The towel rail')} switched {'on' if on else 'off'}", "set by hand (maintenance mode)")
                want = self._rail_temperature(c, "temperature") if on else None
                if want is not None and _num_or((self.states[c].get("attributes") or {}).get("temperature"), None) != want:
                    await self._send((c, want), lambda c=c, w=want: self.ha.call("climate", "set_temperature", c, temperature=w),
                                     fid, f"{_name(self.states, c, 'The towel rail')} set to {want:g}°", "the building's towel rail temperature")
        # Ventilation: boost or purge while asked for, else normal running (both off); the bypass as set
        if len(fe.ventilation) == 3 and all(available(self.states, e) for e in fe.ventilation):
            vent = flat.ventilation
            mode = "purge" if rec.get("purge_pulse_until", 0) > now and "purge" in (vent.get("modes") or {}) else \
                "boost" if rec.get("boost_until", 0) > now and "boost" in (vent.get("modes") or {}) else "normal"
            have = [self.states[e].get("state") == "on" for e in fe.ventilation]
            ov = rec.get("bypass_override")
            want = rules.relays_for(mode, vent, bypass=ov if ov in (True, False) else None, have=have)
            if want != have:
                self._say(fid, fid + "#ventilation", mode, f"Ventilation set to {MODE_NAMES.get(mode, mode)}", "set by hand (maintenance mode)", "")
                for e, w, h in zip(fe.ventilation, want, have):
                    if h and not w:
                        await self._send((e, "off"), lambda e=e: self.ha.call("switch", "turn_off", e))
                for e, w, h in zip(fe.ventilation, want, have):
                    if w and not h:
                        await self._send((e, "on"), lambda e=e: self.ha.call("switch", "turn_on", e))

    async def _kept_off(self, fid: str, rec: dict, c: str, name: str, room: float | None) -> bool:
        """A heater or towel rail facilities turned off stays off (True: nothing else sets it), unless the
        room is below the building's frost temperature, when it heats again and says so."""
        held = (rec.get("heaters_off") or {}).get(c)
        if not held:
            return False
        frost = _num_or((self.settings.get("alerts") or {}).get("frost"), 7.0)
        if room is not None and room < frost:
            if not held.get("frost"):
                held["frost"] = True
                self.store.audit(fid, f"{name} heats again, though facilities turned it off: the room is {room:g}°, below the frost temperature of {frost:g}°", by="system")
                self.store.save()
            return False
        if held.pop("frost", None):
            self.store.save()
        if self.states[c].get("state") != "off":
            who = held.get("by") or "facilities"
            await self._send((c + "#mode", "off"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="off"),
                             fid, f"{name} switched off", f"{who} turned it off" + (f": {held['reason']}" if held.get("reason") else "") + "; it stays off until turned back on")
        return True

    @staticmethod
    def _towel_choice(rec: dict, fx: dict) -> float | None:
        """The tenant's own towel rail temperature: their schedule's, while it runs, else the one they chose."""
        st = (fx or {}).get("schedule_towel")
        if st and not float(rec.get("towel_until") or 0):
            return float(st["temperature"])
        return float(rec["towel_temp"]) if rec.get("towel_temp") else None

    def _rail_temperature(self, c: str, key: str, chosen: float | None = None) -> float | None:
        """The building's towel rail temperature ("temperature" or "max_temperature"), or the tenant's own
        choice for "temperature", within the building's highest and what the rail itself takes."""
        tr = self.settings.get("towel_rails") or {}
        try:
            v = float(chosen if chosen is not None and key == "temperature" else tr.get(key))
        except (TypeError, ValueError):
            return None
        if key == "temperature":
            v = min(v, _num_or(tr.get("max_temperature"), v))  # never one the highest would bring down
        a = (self.states.get(c) or {}).get("attributes") or {}
        return min(max(v, _num_or(a.get("min_temp"), 5.0)), _num_or(a.get("max_temp"), 80.0))

    async def _manual_heater(self, fid: str, c: str, target: float, role: str) -> str:
        """One heater (or towel rail) to a temperature, by hand: switched to heating if it's off."""
        if not available(self.states, c):
            return f"{_name(self.states, c, 'The heater')} isn't answering."
        st = self.states[c]
        a = st.get("attributes") or {}
        lo, hi = _num_or(a.get("min_temp"), 5.0), _num_or(a.get("max_temp"), 80.0)
        want = min(max(target, lo), hi)
        name = _name(self.states, c, "The heater")
        if st.get("state") == "off" and "heat" in (a.get("hvac_modes") or ["heat"]):
            await self._send((c + "#mode", "heat"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="heat"),
                             fid, f"{name} switched to heating", "set by hand (maintenance mode)")
        if a.get("temperature") != want:
            await self._send((c, want), lambda c=c, w=want: self.ha.call("climate", "set_temperature", c, temperature=w),
                             fid, f"{name} set to {want:g}°", "set by hand (maintenance mode)")
        return ""

    # --- views ------------------------------------------------------------------
    def _refresh(self, fid: str, now: float) -> None:
        if fid not in self.entities:
            return
        rec = self.store.flats[fid]
        fx = self.effects(fid, now)
        st = flat_state(self.flats[fid], self.entities[fid], self.states, rec, self.settings, now, fx)
        self._note_life(rec, st, now)
        # Sound and damp (logbook.py): for facilities, never the tenant
        env = st.get("environment") or {}
        if logbook.track(rec, env, now, self.building.timezone, self.settings, bool(rec.pop("shower_started", False))):
            self.store.save()
        snd, dmp = logbook.sound_view(rec, env, now, self.settings), logbook.damp_view(rec, env)
        if snd:
            st["sound"] = snd
        if dmp:
            st["damp"] = dmp
        st["messages"] = self.messages_for(fid, now)
        # The students' phone app's address (the site controller's, from its settings), for the screen's QR
        st["app"] = getattr(self, "app_link", "") or ""
        st["alerts"] = alerts.evaluate(st, rec, self.settings, self.conditions[fid], now, self.guard_running.get(fid),
                                       self.screen_facts(fid, now))
        # For the screen: the fresh-air nudge (policies.air_nudge), and how often a dismissed pop-up comes back
        v = st.get("ventilation") or {}
        boosting = bool(v.get("boost_until") or v.get("shower"))
        n = rules.nudge(rec, st.get("environment") or {}, self.conditions[fid], now, self.settings, boosting)
        st["prompts"] = [n] if n else []
        sc = self.settings.get("screens") or {}
        st["again"] = {"red": int(sc.get("red_again_minutes", 20)), "amber": int(sc.get("amber_again_minutes", 60))}
        if not self.ha_ok:
            st["stale"] = True
        if json.dumps(st, sort_keys=True) != json.dumps(self.views.get(fid), sort_keys=True):
            self.views[fid] = st
            for listener in list(self.listeners):
                try:
                    listener(fid, st)
                except Exception:
                    log.exception("a live listener failed")

    def _note_life(self, rec: dict, st: dict, now: float) -> None:
        """When anyone was last seen in a flat: movement or water drawn. For the
        welfare check; it starts afresh with each tenancy, and is kept (saved at
        most every 10 minutes) so a restart doesn't forget it. And when water was
        last drawn at all, for flushing little-used outlets (docs/maintenance.md),
        counted from when the controller first saw the flat."""
        water = st.get("water") or {}
        env = st.get("environment") or {}
        metered = "flow" in water and self.entities.get(st["flat"]) is not None and bool(self.entities[st["flat"]].water_flow)
        if metered:  # only a flat with a water meter can say when water was last drawn
            if (water.get("flow") or 0) > 0 or not rec.get("last_flow"):
                rec["last_flow"] = now
                if now - rec.get("flow_saved", 0) >= 600:
                    rec["flow_saved"] = now
                    self.store.save()
            water["last_flow"] = rec["last_flow"]
        # The welfare check needs something that can see life: a presence sensor or a water meter
        sees_life = "presence" in env or metered
        alive = env.get("presence") is True or (metered and (water.get("flow") or 0) > 0)
        if rec.get("occupied") and sees_life:
            if not rec.get("life_tenancy"):
                rec["life_tenancy"], rec["last_life"] = True, now
                self.store.save()
            elif alive and now - (rec.get("last_life") or 0) >= 600:
                rec["last_life"] = now
                self.store.save()
        elif rec.get("life_tenancy"):
            rec["life_tenancy"] = False
            self.store.save()

    async def apply_settings(self, changes: dict, by: str = "site") -> list[str]:
        """Settings changed in the facilities app ({path: value} from the
        defaults). Applied to every flat at once and kept."""
        merged, problems = site_settings.apply(self.default_settings, changes or {})
        if problems:
            log.warning("settings from %s refused: %s", by, "; ".join(problems))
            return problems
        if merged == self.settings:
            return []
        self.settings.clear()
        self.settings.update(merged)
        if self._held and rules.policy_on(self.settings, "put_back"):
            # "Put back changes made by hand" on again: what was left as changed goes back now
            for e in list(self._held):
                self._sent.pop(e, None)
            self._held.clear()
        self.store.write_json("settings.json", changes or {})
        log.info("settings changed by %s: %s", by, json.dumps(changes, sort_keys=True))
        if self.signin and self.signin.attempts != self.sign_in_attempts():
            asyncio.create_task(self.signin.apply(self.sign_in_attempts()))
        await self.tick()
        return []

    # --- the flats' screens: connected, and Home Assistant's sign-ins from them ---------------
    def screen_open(self, fid: str, address: str) -> None:
        """A flat's screen connected to the gateway, from this address."""
        self.screens_open[fid] = self.screens_open.get(fid, 0) + 1
        was = self.screens.get(fid) or {}
        self.screens[fid] = {"address": address or was.get("address", ""), "last": self.clock()}
        if was.get("address") != self.screens[fid]["address"]:
            self.store.write_json("screens.json", self.screens)
        self._refresh(fid, self.clock())

    def screen_closed(self, fid: str) -> None:
        self.screens_open[fid] = max(0, self.screens_open.get(fid, 0) - 1)
        if fid in self.screens:
            self.screens[fid]["last"] = self.clock()
            self.store.write_json("screens.json", self.screens)
        self._refresh(fid, self.clock())

    def sign_in_attempts(self) -> int:
        try:
            return int((self.settings.get("security") or {}).get("sign_in_attempts", 10) or 0)
        except (TypeError, ValueError):
            return 10

    def screen_flat(self, address: str) -> str:
        """The flat whose screen was last seen at this address ('' if none)."""
        best, at = "", -1.0
        for fid, s in self.screens.items():
            if address and s.get("address") == address and fid in self.flats and s.get("last", 0) > at:
                best, at = fid, s.get("last", 0)
        return best

    def screen_facts(self, fid: str, now: float) -> dict:
        """What the flat's alerts need to know about its screen (alerts.evaluate)."""
        if not self.store.has_key(fid, "screen"):
            return {}
        s = self.screens.get(fid) or {}
        out: dict = {"address": s.get("address", "")}
        if not self.screens_open.get(fid):
            # Not connected: counted from when it was last seen, or this controller started (screens
            # reconnect within seconds of a restart), or the key was made (a screen just set up)
            made = 0.0
            for k in self.store.keys.values():
                if k.get("kind") == "screen" and k.get("flat") == fid:
                    made = float(k.get("made") or 0)
            out["away_since"] = max(float(s.get("last") or 0), self.started, made)
        si = self.signin
        ip = s.get("address", "")
        if si and ip and self.screen_flat(ip) == fid:
            if ip in si.blocked:
                out["blocked"] = _when(si.blocked[ip], self.started)
            t = si.tried.get(ip)
            if t:
                out["tried"], out["count"] = float(t.get("first") or now), int(t.get("count") or 0)
        return out

    # --- messages to tenants (docs/messages.md) ---------------------------------------
    def messages_for(self, fid: str, now: float) -> list[dict]:
        """The messages showing in a flat now: to it, its floor or the whole building."""
        out = []
        for m in self.messages:
            to = m.get("to", "")
            if to in ("building", f"floor:{self.floor}", f"flat:{fid}") and m.get("from", 0) <= now < m.get("until", 0):
                out.append({"id": m["id"], "text": m["text"], "level": m.get("level", "info"), "from": m.get("from", 0)})
        return sorted(out, key=lambda x: (x["level"] != "important", -x["from"]))

    def apply_messages(self, messages: list) -> None:
        """The site controller's messages (retained on the site bus): kept, and every flat refreshed."""
        clean = [m for m in messages if isinstance(m, dict) and isinstance(m.get("id"), str) and isinstance(m.get("text"), str)
                 and isinstance(m.get("until"), (int, float))][:200]
        if clean == self.messages:
            return
        self.messages = clean
        self.store.write_json("messages.json", clean)
        now = self.clock()
        for fid in self.flats:
            self._refresh(fid, now)

    # --- setting up a flat's screen (docs/apps.md › In-flat screen) -------------------
    def new_pairing(self, source: str = "") -> dict | None:
        """A screen with no key asks for a set-up code to show; facilities type
        it in (or scan its QR) for a flat. None if too many are waiting. One
        address keeps only its newest few, so nobody can use up every place
        by asking over and over (a screen asks again only once its code ends)."""
        import secrets as _s

        now = self.clock()
        self.pairings = {t: p for t, p in self.pairings.items() if p["expires"] > now or p.get("key")}
        # Oldest first by the order they were made (several in the same second have the same expiry)
        mine = sorted((p.get("n", 0), t) for t, p in self.pairings.items() if not p.get("key") and p.get("source") == source)
        for _, t in mine[:max(0, len(mine) - PAIR_PER_SOURCE + 1)]:
            self.pairings.pop(t, None)
        if sum(1 for p in self.pairings.values() if not p.get("key")) >= PAIR_MAX_WAITING:
            return None
        codes = {p["code"] for p in self.pairings.values()}
        while True:
            code = "".join(_s.choice(PAIR_LETTERS) for _ in range(6))
            if code not in codes:
                break
        token = _s.token_urlsafe(32)
        self._pair_n = getattr(self, "_pair_n", 0) + 1
        self.pairings[token] = {"code": code, "expires": now + PAIR_SECONDS, "source": source, "n": self._pair_n}
        site = self.building.site_controller_url
        return {"token": token, "code": f"{code[:3]}-{code[3:]}", "expires": now + PAIR_SECONDS,
                "url": f"{site}#/pair/{self.floor}/{code}" if site else ""}

    def pairing(self, token: str) -> dict | None:
        """What a waiting screen hears: still waiting, or its key (given once)."""
        p = self.pairings.get(token)
        if not p or (p["expires"] <= self.clock() and not p.get("key")):
            self.pairings.pop(token, None)
            return None
        if p.get("key"):
            self.pairings.pop(token, None)
            return {"status": "ready", "key": p["key"], "flat": p["flat"]}
        return {"status": "waiting"}

    def claim_pairing(self, fid: str, code: str) -> str:
        """Facilities typed a screen's code for a flat: that screen gets the
        flat's screen key (any old screen key stops). '' or why not."""
        now = self.clock()
        token = next((t for t, p in self.pairings.items() if p["code"] == code and p["expires"] > now and not p.get("key")), None)
        if not token:
            return f"No screen on floor {self.floor} is showing that code. Check the code, and that the screen is on this floor."
        wrong = self.screen_mismatch(fid, self.pairings[token].get("source", ""))
        if wrong:
            return wrong
        key = self.store.add_key("screen", fid)
        self.pairings[token].update(key=key, flat=fid)
        self.poke(fid)  # an old screen for this flat stops at once
        return ""

    def vent_words(self, fid: str, fe) -> str:
        """Which of the flat's MVHR relays does what, as its log says it (Studio 05's Boost once
        switched its Bypass on, 21 December 2026): from their names in Home Assistant, or the layout's order."""
        v = self.flats[fid].ventilation if fid in self.flats else {}
        def name(i):
            eid = fe.ventilation[i] if i is not None and i < len(fe.ventilation) else ""
            friendly = ((self.states.get(eid) or {}).get("attributes") or {}).get("friendly_name") or ""
            return f"{eid} ({friendly})" if friendly else eid or "none"
        if (fe.vent or {}).get("problem"):
            return f"ventilation can't be worked: {fe.vent['problem']}; name them Boost, Purge and Bypass"
        parts = [f"{fn.capitalize()} is {name((v.get('modes') or {}).get(fn))}" for fn in ("boost", "purge") if (v.get("modes") or {}).get(fn) is not None]
        if v.get("bypass") is not None:
            parts.append(f"Bypass is {name(v['bypass'])}")
        how = "from their names in Home Assistant" if (fe.vent or {}).get("named") else \
            "by the building layout's order, as none is called Boost, Purge or Bypass in Home Assistant"
        return f"ventilation {how}: " + ("; ".join(parts) or "no relays to work")

    def screen_mismatch(self, fid: str, source: str) -> str:
        """Whether a code came from another flat's screen (the owner, 20 December 2026: starting set-up
        in flat 7 with flat 8's screen's code must not work). Each flat's Wall Display is a device in
        its area in Home Assistant, with its own address; the code was asked for from an address. ''
        when it's this flat's screen, or nothing says otherwise; else why not, in plain words.
        An address several flats' displays share (address translation) can't say which flat's it is,
        so only this flat's own known address refuses then. Switched off by screens.match_display (a
        network that hides each screen's own address)."""
        if str((self.settings.get("screens") or {}).get("match_display", "on")) == "off":
            return ""
        src = source[7:] if source.startswith("::ffff:") else source
        mine = (self.entities.get(fid) or FlatEntities(fid)).screen_address
        if mine and src == mine:
            return ""
        others = sorted(f for f, fe in self.entities.items() if f != fid and fe.screen_address and fe.screen_address == src)
        if len(others) == 1:
            return (f"That code is from the screen in flat {others[0]}, not flat {fid}. Type the code shown on flat {fid}'s own "
                    f"screen, or set up flat {others[0]}'s screen from its own page.")
        if mine:
            return (f"That code didn't come from flat {fid}'s screen (Home Assistant has flat {fid}'s screen at {mine}). "
                    f"Type the code shown on flat {fid}'s own screen.")
        return ""

    def poke(self, fid: str) -> None:
        """Tells every live connection about a flat now, whether or not it
        changed (they check their key as they do)."""
        if fid in self.views:
            for listener in list(self.listeners):
                try:
                    listener(fid, self.views[fid])
                except Exception:
                    log.exception("a live listener failed")

    def view(self, fid: str, role: str) -> dict | None:
        st = self.views.get(fid)
        if st is None:
            return None
        if role == "tenant":
            return tenant_view(st)
        return {**st, "screen": self.store.has_key(fid, "screen"),
                "record": {k: v for k, v in self.store.flats[fid].items() if k != "leak"}}

    # --- commands ---------------------------------------------------------------
    async def command(self, fid: str, command: str, body: dict, role: str, by: str) -> dict:
        flat = self.flats.get(fid)
        if not flat:
            return {"ok": False, "error": "That flat isn't on this floor."}
        rec = self.store.flats[fid]
        now = self.clock()
        lacking = self._lacking(fid, command)
        if lacking:
            return {"ok": False, "error": lacking}
        changes, actions, error = policy.check(command, body, role, rec, flat, self.settings, now)
        reason = str((body or {}).get("reason") or "")[:200]
        if error:
            if role == "facilities" or error not in (policy.EMPTY, policy.EMPTY_HEATING, policy.MANAGED):
                self.store.audit(fid, refused(command, error), by=by)
            return {"ok": False, "error": error}
        was_occupied = rec.get("occupied")
        extending = command == "maintenance.start" and bool(rec.get("maintenance"))
        if changes.get("maintenance"):
            changes["maintenance"]["by"] = (rec.get("maintenance") or {}).get("by") or by
        if command == "heater.power" and not (body or {}).get("on"):
            for v in (changes.get("heaters_off") or {}).values():
                if not v.get("by"):
                    v["by"] = by
        if changes.get("boost_until"):
            changes["boost_from"] = {"tenant": "the tenant's phone", "screen": "the flat's screen"}.get(role, "building management")
        rec.update(changes)
        if "maintenance" in changes and not changes["maintenance"]:
            # Ended: every setting is sent and logged afresh, nothing held from before
            fe = self.entities.get(fid)
            self._said.pop(fid + "#ventilation", None)
            for e in list(_controlled(fe)) if fe else []:
                for k in (e, e + "#mode"):
                    self._said.pop(k, None)
                    self._sent.pop(k, None)
                self._held.pop(e, None)
        self.store.save()
        if "occupied" in changes and changes["occupied"] != was_occupied:
            # A flat changing hands gets a new screen key; the old one stops at once
            self.store.remove_flat_key(fid)
            self.poke(fid)
        problem = ""
        for a in actions:
            if a[0] == "light":
                problem = await self._light(fid, a[1], a[2], a[3] if len(a) > 3 else None) or problem
            elif a[0] == "lights_all":
                for c in range(len(self.entities[fid].lights) if fid in self.entities else 0):
                    problem = await self._light(fid, c, a[1]) or problem
                if command == "occupancy.set" and not a[1]:
                    self.store.audit(fid, "Lights switched off, because the flat went empty and the policy “Switch the lights off when a flat goes empty” is on", by="system")
            elif a[0] == "screen_pair":
                err = self.claim_pairing(fid, a[1])
                if err:
                    self.store.audit(fid, refused(command, err), by=by)
                    return {"ok": False, "error": err}
            elif a[0] == "towel":
                if not a[1]:
                    # Off at once, whatever the policy (with the timer policy off, nothing else would)
                    for c in towel_rails(self.entities[fid], self.states, self.settings) if fid in self.entities else []:
                        if available(self.states, c) and self.states[c].get("state") != "off":
                            name = _name(self.states, c, "The towel rail")
                            await self._send((c + "#mode", "off"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="off"),
                                             fid, f"{name} switched off", f"{_who_word(role)} turned it off")
            elif a[0] == "heater":
                fe = self.entities.get(fid)
                if not fe or a[1] not in room_heaters(fe, self.states, self.settings):
                    return {"ok": False, "error": "That heater isn't in this flat."}
                body = {**(body or {}), "name": _name(self.states, a[1], "The heater")}
                problem = await self._manual_heater(fid, a[1], a[2], role) or problem
            elif a[0] == "heater_power":
                fe = self.entities.get(fid)
                ents = (room_heaters(fe, self.states, self.settings) + towel_rails(fe, self.states, self.settings)) if fe else []
                if a[1] not in ents:
                    rec.setdefault("heaters_off", {}).pop(a[1], None)
                    self.store.save()
                    return {"ok": False, "error": "That heater isn't in this flat."}
                body = {**(body or {}), "name": _name(self.states, a[1], "The heater")}
                if available(self.states, a[1]):
                    modes = (self.states[a[1]].get("attributes") or {}).get("hvac_modes") or ["heat"]
                    mode = ("heat" if "heat" in modes else modes[0]) if a[2] else "off"
                    if self.states[a[1]].get("state") != mode:
                        await self._send((a[1] + "#mode", mode), lambda c=a[1], m=mode: self.ha.call("climate", "set_hvac_mode", c, hvac_mode=m),
                                         fid, f"{body['name']} switched {'on' if a[2] else 'off'}", f"{_who_word(role)} {'turned it back on' if a[2] else 'turned it off'}")
                self.poke(fid)
            elif a[0] == "towel_temp":
                for c in towel_rails(self.entities[fid], self.states, self.settings) if fid in self.entities else []:
                    problem = await self._manual_heater(fid, c, a[1], role) or problem
            elif a[0] == "away_start":
                err = self._away_start(fid, a[1], role, now)
                if err:
                    return {"ok": False, "error": err}
                await self._lights_off(fid, "the tenant is going away")
            elif a[0] == "report":
                job_err = self.report_problem(fid, a[1], role, now)
                if job_err:
                    return {"ok": False, "error": job_err}
            elif a[0] == "screen_stop":
                self.store.remove_flat_key(fid, "screen")
                self.poke(fid)
            elif a[0] == "leak":
                err = await self._leak(fid, {**a[1], "by": by, "reason": reason}, now, by=by)
                if err:
                    self.store.audit(fid, refused(command, err), by=by, reason=reason)
                    return {"ok": False, "error": err}
        said = describe(command, changes, body or {}, self.flats[fid])
        if said and extending:
            said = f"Maintenance mode extended: now planned to end in {_hours(body or {}, 0)}"
        if said and command == "occupancy.set" and by == "tenancy":
            # From the tenancies (the site bus), not a person
            said = "A tenancy started: flat marked let" if changes.get("occupied") else "The tenancy ended: flat marked empty"
            by, reason = "tenancies", ""
        # Everything is logged, whoever did it: facilities, the flat's screen or the tenant's phone (the
        # owner, 22 December 2026)
        if said:
            self.store.audit(fid, said, by=by if role == "facilities" else _who_word(role), reason=reason)
        if rules.in_maintenance(rec) and command.split(".")[0] in ("heating", "ventilation", "towel_rail"):
            # Maintenance mode is manual: this press is carried out at once, as it is, and nothing after
            self._manual_now.add(fid)
        if command == "ventilation.purge" and not problem and rec.get("purge_pulse_until", 0) > now:
            # The purge relay's pulse ends on time, not at the next tick
            self._soon(fid, rec["purge_pulse_until"] - now + 0.2)
        await self._reconcile(fid, now)
        self._refresh(fid, now)
        # The devices it covers that aren't answering: said, never counted as done (the owner, 22 December
        # 2026: "sent to every heater" while some were switched off at the isolator)
        missed = self._unreached(fid, command, body or {})
        if missed and not problem:
            self.store.audit(fid, f"{said or ACTIONS.get(command, command)}: {', '.join(missed)} didn't get it (not answering)",
                             by=by if role == "facilities" else _who_word(role), reason=reason)
        return {"ok": not problem, **({"error": problem} if problem else {}), **({"unreached": missed} if missed else {})}

    def _unreached(self, fid: str, command: str, body: dict) -> list[str]:
        """The names of the devices a command is for that aren't answering."""
        fe = self.entities.get(fid)
        if not fe:
            return []
        part = command.split(".")[0]
        if command in ("heater.set",):
            ents = [body.get("heater")] if body.get("heater") else []
        elif part == "heating":
            ents = room_heaters(fe, self.states, self.settings) or ([fe.heating_switch] if fe.heating_switch else [])
        elif part == "towel_rail":
            ents = towel_rails(fe, self.states, self.settings)
        elif part == "lights":
            ents = [fe.lights[int(body["circuit"])]] if command == "lights.set" and str(body.get("circuit", "")).isdigit() \
                and int(body["circuit"]) < len(fe.lights) else list(fe.lights)
        elif part == "ventilation":
            ents = list(fe.ventilation)
        elif part == "water":
            ents = [fe.valve] if fe.valve else []
        else:
            ents = []
        return [_name(self.states, e, e) for e in ents if e and not available(self.states, e)]

    def _lacking(self, fid: str, command: str) -> str:
        """A command for a device this flat doesn't have, said plainly ('' if it has it)."""
        fe = self.entities.get(fid)
        part = command.split(".")[0]
        if part == "lights" and not (fe and fe.lights):
            return "This flat has no lights the system can switch."
        if part == "heating" and not (fe and heating_kind(self.flats[fid], fe, self.states, self.settings)):
            return "This flat has no heating the system can set."
        if part == "towel_rail" and not (fe and towel_rails(fe, self.states, self.settings)):
            return "This flat has no towel rail the system can switch."
        if part == "ventilation" and not (fe and fe.ventilation):
            return "This flat has no ventilation the system can run."
        if part == "water" and not (fe and fe.valve):
            # Without a valve, a leak's alert can still be cleared once the sensor is dry
            if not (command == "water.reopen" and fe and fe.flood_moisture):
                return "This flat has no water valve the system can turn."
        return ""

    def _away_start(self, fid: str, back: str, role: str, now: float) -> str:
        """Going away until `back` (YYYY-MM-DD): the heating comes back warm_hours before that day
        starts in the building's time zone."""
        from datetime import date, datetime, time, timedelta
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(self.building.timezone)
        try:
            day = date.fromisoformat(back)
        except ValueError:
            return "Choose the day you're back."
        today = datetime.fromtimestamp(now, zone).date()
        a = self.settings.get("away") or {}
        if day <= today:
            return "Choose a day after today."
        if day > today + timedelta(days=int(a.get("max_days", 120))):
            return f"Choose a day within {int(a.get('max_days', 120))} days."
        warm = datetime.combine(day, time(0, 0), zone).timestamp() - float(a.get("warm_hours", 24)) * 3600
        rec = self.store.flats[fid]
        rec["away"] = {"back": day.isoformat(), "since": now, "warm_from": max(warm, now + 60), "controls_until": 0, "by": _who_word(role)}
        rec["towel_until"] = 0
        self.store.save()
        self.store.audit(fid, f"Going away: back on {_day_words(day.isoformat())}. The heating is kept low and the towel rails and lights off "
                              f"until the heating comes back the day before", by=_who_word(role))
        return ""

    def report_problem(self, fid: str, what: str, role: str, now: float) -> str:
        """A problem reported from the flat's screen: sent to the site controller, which raises a job."""
        send = getattr(self, "on_report", None)
        if not send:
            return "This can't reach building management just now. Try again in a moment."
        if not send({"flat": fid, "what": what, "title": policy.REPORTS[what], "from": _who_word(role), "at": now}):
            return "This can't reach building management just now. Try again in a moment."
        rec = self.store.flats[fid]
        rec["reports"] = [t for t in (rec.get("reports") or []) if now - t < 3600] + [now]  # at most 3 an hour (policy.py)
        self.store.save()
        self.store.audit(fid, f"A problem reported from {_who_word(role)}: {policy.REPORTS[what]}", by=_who_word(role))
        return ""

    async def _light(self, fid: str, circuit: int, on: bool, brightness: int | None = None) -> str:
        fe = self.entities.get(fid)
        if not fe or circuit >= len(fe.lights):
            return "That light isn't set up yet."
        eid = fe.lights[circuit]
        # Known as this floor's own when Home Assistant reports it back (not "changed at the device")
        self._sent[eid] = ("turn_on" if on else "turn_off", self.clock())
        extra = {}
        if brightness is not None:
            # Only a light that dims takes a brightness; a switch is just turned on
            if eid.startswith("light.") and dims(self.states, eid):
                extra = {"brightness_pct": int(brightness)}
        try:
            await self.ha.call(eid.split(".")[0], "turn_on" if on else "turn_off", eid, **extra)
        except HAError:
            return "No response from the light. It may be switched off at the wall or have no power."
        return ""

    async def run(self) -> None:
        last_guard_check = 0.0
        while True:
            await asyncio.sleep(TICK_SECONDS)
            if not self.ha.connected.is_set():
                continue  # Home Assistant away (restarting): nothing can be sent; checked again once it's back (load → tick)
            try:
                await self.tick()
                if self.clock() - last_guard_check >= GUARD_CHECK_SECONDS:
                    last_guard_check = self.clock()
                    await self.check_guards()
            except Exception:
                log.exception("the regular check failed")

    async def close(self) -> None:
        if self._http:
            await self._http.close()
