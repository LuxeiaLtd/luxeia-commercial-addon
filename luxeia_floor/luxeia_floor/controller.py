"""Ties the floor controller together: keeps each flat's state from Home
Assistant, applies the rules and leak protection, and runs commands
(docs/floor-controller.md)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Callable

import aiohttp

from luxeia_site import Building

from . import alerts, leak, policy, rules
from .ha import HA, HAError
from .mapping import FlatEntities, map_floor
from .state import available, flat_state, parse_time, tenant_view
from .store import Store

log = logging.getLogger(__name__)

TICK_SECONDS = 5
GUARD_CHECK_SECONDS = 60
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


class Controller:
    def __init__(self, building: Building, floor: str, store: Store, ha: HA, clock: Callable[[], float] = time.time):
        self.building = building
        self.floor = floor
        self.store = store
        self.ha = ha
        self.clock = clock
        self.settings = building.settings
        self.flats = {f.id: f for f in building.flats_on(floor)}
        self.entities: dict[str, FlatEntities] = {}
        self.owner: dict[str, str] = {}  # entity_id → flat
        self.states: dict[str, dict] = {}
        self.conditions: dict[str, dict] = {f: {} for f in self.flats}
        self.views: dict[str, dict] = {}
        self.listeners: set[Callable[[str, dict], None]] = set()
        self._sent: dict[tuple, float] = {}
        self.ha_ok = False
        self.guard_running: dict[str, bool | None] = {}
        self._http: aiohttp.ClientSession | None = None
        for fid in self.flats:
            rec = self.store.flats.setdefault(fid, rules.new_flat_record(self.settings))
            rec.setdefault("leak", leak.new_state())

    # --- start-up -------------------------------------------------------------
    async def load(self) -> None:
        devices, ents, self.states = await asyncio.gather(self.ha.devices(), self.ha.entities(), self.ha.states())
        self.entities = map_floor(self.building, self.floor, devices, ents, self.states)
        self.owner = {e: fid for fid, fe in self.entities.items() for e in fe.all_entities()}
        self.ha_ok = True
        now = self.clock()
        for fid, fe in self.entities.items():
            if fe.missing:
                log.warning("flat %s: not found in Home Assistant: %s", fid, ", ".join(fe.missing))
            # Seed leak protection with what the devices say now
            if fe.valve:
                await self._leak(fid, {"type": "valve", "state": (self.states.get(fe.valve) or {}).get("state", "")}, now, quiet=True)
            if fe.flood_moisture and (self.states.get(fe.flood_moisture) or {}).get("state") == "on":
                await self._leak(fid, {"type": "moisture", "wet": True}, now)
        await self._areas(devices)
        await self.tick()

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

    def leak_automations(self) -> list[dict]:
        return [leak_automation(fid, fe.flood_moisture, fe.valve)
                for fid, fe in self.entities.items() if fe.flood_moisture and fe.valve]

    # --- Home Assistant's events ----------------------------------------------
    async def on_state(self, entity_id: str, new: dict | None) -> None:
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
        self._refresh(fid, now)

    # --- leak protection --------------------------------------------------------
    async def _leak(self, fid: str, event: dict, now: float, by: str = "system", quiet: bool = False) -> str:
        rec = self.store.flats[fid]
        new, actions, error = leak.step(rec["leak"], event, now)
        if error:
            return error
        rec["leak"] = new
        self.store.save()
        for a in actions:
            if a[0] == "close_valve":
                await self._call_valve(fid, "close_valve")
            elif a[0] == "open_valve":
                await self._call_valve(fid, "open_valve")
            elif a[0] == "reset_guard":
                await self.reset_guard(fid)
            elif a[0] == "audit" and not quiet:
                self.store.audit(fid, a[1], by=by if event["type"] in ("reopen", "close") else "system")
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
            answer = await self._guard(fid, "status")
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
        flat, fe, rec = self.flats[fid], self.entities[fid], self.store.flats[fid]
        # Heating
        target = rules.heating_target(rec, self.settings)
        if flat.heating == "climate" and available(self.states, fe.climate):
            st = self.states[fe.climate]
            if st.get("state") == "off":
                await self._send((fe.climate + "#mode", "heat"), lambda: self.ha.call("climate", "set_hvac_mode", fe.climate, hvac_mode="heat"))
            if (st.get("attributes") or {}).get("temperature") != target:
                await self._send((fe.climate, target), lambda: self.ha.call("climate", "set_temperature", fe.climate, temperature=target))
        elif flat.heating == "relay" and available(self.states, fe.heating_switch):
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
            want = rules.relays_for(rules.ventilation_mode(rec, flat.ventilation, now), flat.ventilation)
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

    def view(self, fid: str, role: str) -> dict | None:
        st = self.views.get(fid)
        if st is None:
            return None
        if role == "tenant":
            return tenant_view(st)
        return {**st, "record": {k: v for k, v in self.store.flats[fid].items() if k != "leak"}}

    # --- commands ---------------------------------------------------------------
    async def command(self, fid: str, command: str, body: dict, role: str, by: str) -> dict:
        flat = self.flats.get(fid)
        if not flat:
            return {"ok": False, "error": "That flat isn't on this floor."}
        rec = self.store.flats[fid]
        now = self.clock()
        changes, actions, error = policy.check(command, body, role, rec, flat, self.settings, now)
        reason = str((body or {}).get("reason") or "")[:200]
        if error:
            if role == "facilities" or error not in (policy.EMPTY, policy.MANAGED):
                self.store.audit(fid, f"Refused {command}: {error}", by=by)
            return {"ok": False, "error": error}
        was_occupied = rec.get("occupied")
        rec.update(changes)
        self.store.save()
        if "occupied" in changes and changes["occupied"] != was_occupied:
            # A flat changing hands gets a new screen key; the old one stops at once
            self.store.remove_flat_key(fid)
        problem = ""
        for a in actions:
            if a[0] == "light":
                problem = await self._light(fid, a[1], a[2]) or problem
            elif a[0] == "lights_all":
                for c in range(len(flat.lights)):
                    problem = await self._light(fid, c, a[1]) or problem
            elif a[0] == "leak":
                err = await self._leak(fid, {**a[1], "by": by}, now, by=by)
                if err:
                    self.store.audit(fid, f"Refused {command}: {err}", by=by, reason=reason)
                    return {"ok": False, "error": err}
        if role == "facilities" and command not in ("lights.set", "lights.all"):
            self.store.audit(fid, f"{command} {json.dumps(changes) if changes else ''}".strip(), by=by, reason=reason)
        await self._reconcile(fid, now)
        self._refresh(fid, now)
        return {"ok": not problem, **({"error": problem} if problem else {})}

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
