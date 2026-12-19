"""The building's lockdown and tripwires, on the facilities NUC (luxeia_site/lockdown.py,
tripwire.py; docs/security.md › Lockdown).

Asks Luxeia's update server every minute for the building's signed lockdown, keeps
it (it holds without the internet), passes it to the floors over the site bus,
and does what each level means here: the students' app paused and every phone
signed out (Lockdown), the site bus closed (Isolate). Facilities starting Watch or
Lockdown themselves is told to Luxeia at once. Tripwires touched on this NUC or a
floor's are a red alert, an email to Luxeia and, unless facilities switched it off,
Watch by itself.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time

import aiohttp

from luxeia_site import approval, lockdown, settings as st
from luxeia_site.tripwire import Tripwires

log = logging.getLogger(__name__)

EVERY = float(os.environ.get("LUXEIA_LOCKDOWN_EVERY", "60"))
TRIP_SHOWS = 24 * 3600   # a tripwire's alert shows for a day after the last touch


class Guard:
    def __init__(self, site, watched, config_dir=None, ports=None, clock=time.time):
        self.site = site
        self.watched = watched
        self.clock = clock
        self.state = lockdown.State(site.folder, watched.building_id if watched else "", clock=clock)
        self.counts = {"sign_ins": 0, "refused": 0}
        self.told_local: dict | None = site._read("lockdown-told.json", None)
        self.problem = ""
        self.applied = 0
        # The newest trip seen from each floor, and when Luxeia last cleared them: kept, so a
        # restart doesn't raise a floor's old touch again
        seen = site._read("tripwires-seen.json", {})
        self.floor_trips: dict[str, float] = seen.get("floors") or {}
        self.cleared = float(seen.get("cleared") or 0)
        self.tripwires = Tripwires(site.folder, self.on_trip, config_dir, ports, clock)
        self.renewal: dict | None = site._read("renewal.json", None)   # screens' keys renewed: passed on to floors

    @property
    def level(self) -> int:
        return self.state.level

    def view(self) -> dict:
        v = self.state.view()
        if v["level"]:
            v["counts"] = dict(self.counts)
        return v

    # --- tripwires --------------------------------------------------------------------
    def trips(self) -> list[dict]:
        now = self.clock()
        return [t for t in self.tripwires.trips if now - t["at"] < TRIP_SHOWS]

    def alerts(self) -> list[dict]:
        """For the building's alerts (site.snapshot): the newest tripwire, red."""
        t = self.trips()
        if not t:
            return []
        last = t[0]
        return [{"id": "tripwire", "level": "red", "flat": "", "floor": last.get("floor", ""), "since": last["at"],
                 "text": "A tripwire was touched: someone may be looking for a way in",
                 "do": f"{last['detail']}{' from ' + last['from'] if last.get('from') else ''}. "
                       f"{'The building went into Watch by itself. ' if last.get('watch') else ''}"
                       "Luxeia has been told. Check nobody on site is testing the network; if not, keep the building in Watch or Lockdown "
                       "until Luxeia has looked (Settings › Security)."}]

    async def on_trip(self, event: dict) -> None:
        self.site.note(f"Tripwire: {event['detail']}{' from ' + event['from'] if event.get('from') else ''}", "system")
        if st.get(self.site.building.settings, "security.auto_watch") != "off" and self.level < lockdown.WATCH:
            if not self.state.start_local(lockdown.WATCH, f"A tripwire was touched: {event['detail']}", "The building, by itself"):
                event["watch"] = True
                await self.apply()
        self.site._tell("alerts", self.site.notifier.view())
        if not event.get("floor"):
            await self.report_trip(event)

    def floor_status(self, floor: str, security: dict | None) -> None:
        """A floor's status carries its newest tripwire (it tells Luxeia itself)."""
        last = (security or {}).get("last")
        if not last or float(last.get("at") or 0) <= max(self.floor_trips.get(floor, 0), self.cleared):
            return
        self.floor_trips[floor] = float(last["at"])
        self._save_seen()
        if self.clock() - float(last["at"]) > TRIP_SHOWS:
            return
        event = {**last, "floor": floor, "detail": f"Floor {floor}: {last.get('detail', '')}"}
        self.tripwires.trips = ([event] + self.tripwires.trips)[:50]
        asyncio.ensure_future(self.on_trip(event))

    def _save_seen(self) -> None:
        self.site._write("tripwires-seen.json", {"floors": self.floor_trips, "cleared": self.cleared})

    async def report_trip(self, event: dict) -> None:
        await self._post("/v1/building-tripwire", {k: event[k] for k in ("what", "detail", "from") if k in event})

    # --- talking to Luxeia ----------------------------------------------------------------
    async def _post(self, path: str, body: dict) -> bool:
        w = self.watched
        if not w:
            return False
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                key = await w.key(http)
                if not key:
                    return False
                async with http.post(f"{w.server}{path}", json=body, headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
                    return r.status == 200
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            return False

    async def check(self, http: aiohttp.ClientSession) -> None:
        w = self.watched
        key = await w.key(http)
        if not key:
            return
        async with http.get(f"{w.server}/v1/building-lockdown", headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
            if r.status != 200:
                return
            ans = await r.json(content_type=None)
        signed = (ans or {}).get("lockdown")
        if signed:
            try:
                if self.state.accept(signed):
                    m = self.state.luxeia
                    if not self.state.level:
                        # Luxeia ending it means it has looked: the tripwires' alert clears (the log keeps them)
                        self.tripwires.trips = []
                        self.cleared = self.clock()
                        self._save_seen()
                    said = f"Luxeia started {lockdown.NAMES[m['level']]}" if m["level"] else "Luxeia ended the lockdown"
                    self.site.note(said + (f" · “{m['reason']}”" if m.get("reason") else ""), "Luxeia")
                    await self.apply()
                self.problem = ""
            except approval.ApprovalError as e:
                self.problem = f"Luxeia's lockdown was refused: {e}"
                log.warning(self.problem)
        await self.tell_local()

    async def tell_local(self) -> None:
        """Facilities' own lockdown, told to Luxeia (until the server has it)."""
        local = self.state.local if self.state._local_counts() else None
        if local == self.told_local:
            return
        if await self._post("/v1/building-lockdown", {"local": local}):
            self.told_local = local
            self.site._write("lockdown-told.json", local)

    # --- facilities ---------------------------------------------------------------------------
    async def start(self, level: int, reason: str, by: str) -> str:
        why = self.state.start_local(level, reason, by)
        if why:
            return why
        self.site.note(f"Started {lockdown.NAMES[level]} · “{reason.strip()}”", by)
        await self.apply()
        asyncio.ensure_future(self.tell_local())
        return ""

    # --- renewing every key (docs/security.md › Renewing every key) -----------------------------
    async def renew(self, by: str, screens: bool) -> str:
        """'' or why not. Floors join again through Luxeia's update server, so it needs the internet."""
        w = self.watched
        broker = getattr(self.site, "broker", None)
        if not w or not broker:
            return "This building isn't set up with Luxeia's update server, so its floors couldn't join again."
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
                key = await w.key(http)
                async with http.get(f"{w.server}/v1/building-lockdown", headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
                    if r.status != 200:
                        raise aiohttp.ClientError()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            return "Luxeia's update server can't be reached: the floors need it to join again. Try again once the building's internet is back."
        site = self.site
        n = site.tenants.sign_out_everyone()
        self.tripwires.renew_key()
        if screens:
            self.renewal = {"screens": True, "at": self.clock()}
            site._write("renewal.json", self.renewal)
        broker.renew()
        site.note(f"Renewed every key{' (and every screen key: each screen shows a new set-up code)' if screens else ''}: "
                  f"{n} student phone{'s' if n != 1 else ''} signed out; everyone signs in again; the floors join again by themselves", by)
        # Starts again with the new keys (the site bus too): everyone's sign-in ends with it
        from luxeia_site.layout import restart

        async def later():
            await asyncio.sleep(1.5)
            await broker.stop()
            restart("luxeia_sitectl")
        asyncio.ensure_future(later())
        return ""

    # --- doing what the level means ---------------------------------------------------------
    async def apply(self) -> None:
        lvl = self.level
        site = self.site
        if lvl and not self.applied:
            self.counts = {"sign_ins": 0, "refused": 0}
        if lvl >= lockdown.LOCKDOWN and self.applied < lockdown.LOCKDOWN:
            n = site.tenants.sign_out_everyone()
            site.note(f"Lockdown: the students' app is paused{f' and {n} phone' + ('s' if n != 1 else '') + ' signed out' if n else ''}", "system")
        site.publish_lockdown(self.state.signed, self.state.local if self.state._local_counts() else None, self.renewal)
        broker = getattr(site, "broker", None)
        if broker:
            if lvl >= lockdown.ISOLATE and self.applied < lockdown.ISOLATE:
                # The floors have the word (retained on the bus, and in their heartbeat's answer);
                # a moment for it to reach them, then the bus closes
                await asyncio.sleep(float(os.environ.get("LUXEIA_ISOLATE_WAIT", "5")))
                await broker.pause()
                # With the bus closed nothing more is heard from the floors: they're shown as isolated
                for fid in list(site.floors):
                    site.floors[fid] = {**site.floors[fid], "online": False, "at": self.clock()}
                    site._tell("floor", {"floor": fid, **site.floors[fid]})
                site.note("Isolate: the site bus is closed; each floor runs its flats on its own", "system")
            elif lvl < lockdown.ISOLATE and self.applied >= lockdown.ISOLATE:
                broker.resume()
                site.note("The site bus is open again; the floors join it by themselves", "system")
        if not lvl and self.applied:
            site.note("Lockdown ended: everything as normal", "system")
        self.applied = lvl
        site._tell("lockdown", self.view())

    async def run(self) -> None:
        await self.tripwires.listen()
        await self.apply()   # as it was kept, at start-up
        if not self.watched:
            return
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            while True:
                try:
                    await self.check(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
                    pass   # it holds what it has; tried again in a minute
                except Exception:  # noqa: BLE001
                    log.exception("checking the lockdown failed")
                await asyncio.sleep(EVERY)

    def status(self) -> dict:
        """For the health report."""
        return {"level": self.level, **({"problem": self.problem} if self.problem else {}),
                **({"counts": dict(self.counts)} if self.level else {}), "tripwires": self.tripwires.status()}
