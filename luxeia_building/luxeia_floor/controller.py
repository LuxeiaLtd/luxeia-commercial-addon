"""Ties the floor controller together: keeps each flat's state from Home
Assistant, applies the rules and leak protection, and runs commands
(docs/floor-controller.md)."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
from typing import Callable

import aiohttp

from luxeia_site import Building
from luxeia_site import settings as site_settings

from . import alerts, leak, policy, rules
from .ha import HA, HAError
from .mapping import FlatEntities, map_floor
from .state import available, flat_state, heating_kind, parse_time, room_heaters, room_reading, tenant_view, towel_rails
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


MODE_NAMES = {"background": "Low", "normal": "Normal", "boost": "Boost"}


def _deg(v) -> str:
    return f"{float(v):g}°"


ACTIONS = {
    "lights.set": "switch the light", "lights.all": "switch the lights", "heating.set": "set the heating",
    "ventilation.boost": "boost the ventilation", "ventilation.cancel_boost": "stop the boost",
    "heating.override": "set the heating", "ventilation.override": "set the ventilation",
    "occupancy.set": "change whether the flat is occupied", "water.close": "turn the water off",
    "water.reopen": "turn the water back on",
    "screen.pair": "set up the screen", "screen.stop": "stop the screen",
}


def refused(command: str, error: str) -> str:
    return f"Couldn't {ACTIONS.get(command, 'do that')}: {error[:1].lower()}{error[1:]}"


def describe(command: str, changes: dict, body: dict, flat) -> str:
    """A facilities action in plain words for the log ('' for those not logged
    here: lights, and the water, which leak.py describes itself)."""
    if command == "heating.override":
        ov = changes.get("heating_override")
        if not ov:
            return "Heating handed back to the tenant"
        return f"Heating set to {_deg(ov['target'])} by building management" if "target" in ov else f"Heating limited to {_deg(ov['max'])}"
    if command == "ventilation.override":
        mode = changes.get("ventilation_override")
        return f"Ventilation set to {MODE_NAMES.get(mode, mode)} by building management" if mode else "Ventilation handed back to the tenant"
    if command == "occupancy.set" and "occupied" in changes:
        return "Flat marked occupied" if changes["occupied"] else "Flat marked empty"
    if command == "heating.set" and "target" in changes:
        return f"Heating set to {_deg(changes['target'])}"
    if command == "ventilation.boost":
        return "Ventilation boosted"
    if command == "ventilation.cancel_boost":
        return "Ventilation boost stopped"
    if command == "screen.pair":
        return "Screen set up"
    if command == "screen.stop":
        return "Screen stopped: it shows a set-up code until it's set up again"
    return ""


def _controlled(fe) -> set[str]:
    """The devices the floor keeps at the building's setting: heaters, towel rails, a heating relay
    and the ventilation relays."""
    return {e for e in [*fe.climates, fe.climate, fe.heating_switch, *fe.ventilation] if e}


def _setting(st: dict | None) -> tuple:
    """What a device is set to (not what it reads): on/off or its mode, and a heater's temperature."""
    if not st:
        return (None, None)
    return (st.get("state"), (st.get("attributes") or {}).get("temperature"))


def _num_or(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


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
        self.ha_ok = False
        self.ready = False  # connected, every flat mapped and its leak automation saved
        self.guard_running: dict[str, bool | None] = {}
        self._http: aiohttp.ClientSession | None = None
        self.pairings: dict[str, dict] = {}  # screen's token → {"code", "expires", "key", "flat"}
        # Messages to tenants from facilities (docs/messages.md), kept so a restart
        # or the site NUC being away doesn't lose them
        self.messages: list[dict] = self.store.read_json("messages.json", [])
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
                                    {fid: sorted(fe.all_entities()) for fid, fe in entities.items()}], sort_keys=True)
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
        elif new and entity_id in _controlled(fe) and _setting(old) != _setting(new):
            # Someone changed a device the building sets (on the device, its own app or Home
            # Assistant): put the building's setting back at once, not at the next resend. Our own
            # change arriving finds nothing to do, so this can't go round in circles
            self._sent.pop(entity_id, None)
            self._sent.pop(entity_id + "#mode", None)
            try:
                await self._reconcile(fid, now)
            except HAError as e:
                log.warning("Flat %s: couldn't put %s back: %s", fid, entity_id, e)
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
        for fid in self.flats:
            if fid not in self.entities:
                continue
            await self._leak(fid, {"type": "tick"}, now)
            await self._reconcile(fid, now)
            self._refresh(fid, now)

    async def _send(self, key: tuple, coro_factory) -> None:
        """Sends a setting to a device, but doesn't repeat the very same
        setting to the same device within RESEND_SECONDS (a device that's slow
        to report back isn't flooded). A different setting always goes."""
        entity, value = key
        now = self.clock()
        last = self._sent.get(entity)
        if last and last[0] == value and now - last[1] < RESEND_SECONDS:
            return
        self._sent[entity] = (value, now)
        try:
            await coro_factory()
        except HAError as e:
            log.warning("%s %s failed: %s", entity, value, e)

    async def _reconcile(self, fid: str, now: float) -> None:
        if fid not in self.entities:
            return  # not connected to Home Assistant yet: applied once it is (load → tick)
        flat, fe, rec = self.flats[fid], self.entities[fid], self.store.flats[fid]
        # Heating
        target = rules.heating_target(rec, self.settings)
        kind = heating_kind(flat, fe, self.states, self.settings)
        if kind == "climate":
            # Every room heater to the flat's temperature: from the room's own reading (the room
            # sensor, else the screen) by default, else each heater's own thermostat
            room, read_at = room_reading(fe, self.states)
            age = now - parse_time(read_at) if read_at else float("inf")
            for c in room_heaters(fe, self.states, self.settings):
                if not available(self.states, c):
                    continue
                st = self.states[c]
                a = st.get("attributes") or {}
                modes = a.get("hvac_modes") or ["heat"]
                if st.get("state") != "heat" and "heat" in modes:
                    # Off, or on its own programme ("auto"): the building sets it
                    await self._send((c + "#mode", "heat"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="heat"))
                want = target
                if rules.heater_by_room(_num_or(a.get("current_temperature"), None), room, self.settings):
                    lo, hi = _num_or(a.get("min_temp"), 5.0), _num_or(a.get("max_temp"), 35.0)
                    calling = _num_or(a.get("temperature"), lo) > lo
                    want = rules.room_heater_setpoint(room, target, calling, age, _num_or(a.get("current_temperature"), None),
                                                      lo, hi, _num_or(a.get("target_temp_step"), 1.0) or 1.0)
                if a.get("temperature") != want:
                    await self._send((c, want), lambda c=c, w=want: self.ha.call("climate", "set_temperature", c, temperature=w))
        # Towel rails are left to their own controls, and switched off in an empty flat
        if not rec.get("occupied") and rules.policy_on(self.settings, "void_towel_rails_off"):
            for c in towel_rails(fe, self.states, self.settings):
                if available(self.states, c) and self.states[c].get("state") not in ("off",):
                    await self._send((c + "#mode", "off"), lambda c=c: self.ha.call("climate", "set_hvac_mode", c, hvac_mode="off"))
        if kind == "relay" and available(self.states, fe.heating_switch):
            t = self.states.get(fe.temperature) or {}
            try:
                current = float(t.get("state"))
            except (TypeError, ValueError):
                current = None
            age = now - parse_time(t.get("last_reported") or t.get("last_updated") or "")
            on = self.states[fe.heating_switch].get("state") == "on"
            want = rules.relay_should_heat(current, target, on, age)
            if want != on:
                svc = "turn_on" if want else "turn_off"
                await self._send((fe.heating_switch, svc), lambda: self.ha.call("switch", svc, fe.heating_switch))
        # Ventilation: off before on, so two relays are never on together
        if len(fe.ventilation) == 3 and all(available(self.states, e) for e in fe.ventilation):
            want = rules.relays_for(rules.ventilation_mode(rec, flat.ventilation, now, self.settings), flat.ventilation)
            have = [self.states[e].get("state") == "on" for e in fe.ventilation]
            if want != have:
                for e, w, h in zip(fe.ventilation, want, have):
                    if h and not w:
                        await self._send((e, "off"), lambda e=e: self.ha.call("switch", "turn_off", e))
                for e, w, h in zip(fe.ventilation, want, have):
                    if w and not h:
                        await self._send((e, "on"), lambda e=e: self.ha.call("switch", "turn_on", e))
        if rec.get("boost_until") and rec["boost_until"] <= now:
            rec["boost_until"] = 0
            self.store.save()

    # --- views ------------------------------------------------------------------
    def _refresh(self, fid: str, now: float) -> None:
        if fid not in self.entities:
            return
        rec = self.store.flats[fid]
        st = flat_state(self.flats[fid], self.entities[fid], self.states, rec, self.settings, now)
        self._note_life(rec, st, now)
        st["messages"] = self.messages_for(fid, now)
        st["alerts"] = alerts.evaluate(st, rec, self.settings, self.conditions[fid], now, self.guard_running.get(fid))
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
        self.store.write_json("settings.json", changes or {})
        log.info("settings changed by %s: %s", by, json.dumps(changes, sort_keys=True))
        await self.tick()
        return []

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
        key = self.store.add_key("screen", fid)
        self.pairings[token].update(key=key, flat=fid)
        self.poke(fid)  # an old screen for this flat stops at once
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
        rec.update(changes)
        self.store.save()
        if "occupied" in changes and changes["occupied"] != was_occupied:
            # A flat changing hands gets a new screen key; the old one stops at once
            self.store.remove_flat_key(fid)
            self.poke(fid)
        problem = ""
        for a in actions:
            if a[0] == "light":
                problem = await self._light(fid, a[1], a[2]) or problem
            elif a[0] == "lights_all":
                for c in range(len(self.entities[fid].lights) if fid in self.entities else 0):
                    problem = await self._light(fid, c, a[1]) or problem
            elif a[0] == "screen_pair":
                err = self.claim_pairing(fid, a[1])
                if err:
                    self.store.audit(fid, refused(command, err), by=by)
                    return {"ok": False, "error": err}
            elif a[0] == "screen_stop":
                self.store.remove_flat_key(fid, "screen")
                self.poke(fid)
            elif a[0] == "leak":
                err = await self._leak(fid, {**a[1], "by": by, "reason": reason}, now, by=by)
                if err:
                    self.store.audit(fid, refused(command, err), by=by, reason=reason)
                    return {"ok": False, "error": err}
        said = describe(command, changes, body or {}, self.flats[fid])
        if said and command == "occupancy.set" and by == "tenancy":
            # From the tenancies (the site bus), not a person
            said = "A tenancy started: flat marked occupied" if changes.get("occupied") else "The tenancy ended: flat marked empty"
            by, reason = "tenancies", ""
        if role == "facilities" and said:
            self.store.audit(fid, said, by=by, reason=reason)
        await self._reconcile(fid, now)
        self._refresh(fid, now)
        return {"ok": not problem, **({"error": problem} if problem else {})}

    def _lacking(self, fid: str, command: str) -> str:
        """A command for a device this flat doesn't have, said plainly ('' if it has it)."""
        fe = self.entities.get(fid)
        part = command.split(".")[0]
        if part == "lights" and not (fe and fe.lights):
            return "This flat has no lights the system can switch."
        if part == "heating" and not (fe and heating_kind(self.flats[fid], fe, self.states, self.settings)):
            return "This flat has no heating the system can set."
        if part == "ventilation" and not (fe and fe.ventilation):
            return "This flat has no ventilation the system can run."
        if part == "water" and not (fe and fe.valve):
            # Without a valve, a leak's alert can still be cleared once the sensor is dry
            if not (command == "water.reopen" and fe and fe.flood_moisture):
                return "This flat has no water valve the system can turn."
        return ""

    async def _light(self, fid: str, circuit: int, on: bool) -> str:
        fe = self.entities.get(fid)
        if not fe or circuit >= len(fe.lights):
            return "That light isn't set up yet."
        eid = fe.lights[circuit]
        try:
            await self.ha.call(eid.split(".")[0], "turn_on" if on else "turn_off", eid)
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
