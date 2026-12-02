"""Updating a whole building at once (docs/releases.md › Updating a whole
building).

The owner approves add-on versions for a building on Luxeia's admin page
(the update server signs them with the approval key). Every few minutes
this asks the update server for the building's approval, its maintenance
window and any hold, and checks the owner's signature itself. When there's
something to update, the window is open, nobody has held updates (Luxeia on
the admin page, or facilities here), no urgent alert is showing and every
floor is answering and ready, it updates the building one floor at a time:

  1. asks the floor over the site bus to update (the floor checks the
     signature again itself, then asks its own Supervisor: a backup of the
     add-on first, then the new version);
  2. waits for the floor to come back on the new version and ready (every
     flat mapped, its leak automations in Home Assistant) before the next;
  3. stops, and says so, if a floor doesn't come back: the rest of the
     building stays as it was until someone looks (Try again);
  4. last, updates the site controller itself.

Each floor runs its flats by itself throughout, and the leak protection in
each flat (the Pro 3) and in Home Assistant doesn't depend on the floor
controller, so a floor updating is a minute or two without facilities
seeing it, not without protection. Everything is logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

import aiohttp

from luxeia_site import approval, selfupdate

log = logging.getLogger(__name__)

EVERY = float(os.environ.get("LUXEIA_UPDATE_EVERY", "300"))
WAIT = float(os.environ.get("LUXEIA_UPDATE_WAIT", "900"))  # for a floor to come back on its new version


def in_window(window: dict | None, now: datetime) -> bool:
    """window {"start": "02:00", "end": "04:00"}, in the building's time; it may cross midnight.
    The same start and end: any time of day."""
    if not window:
        return False
    try:
        a = [int(x) for x in window["start"].split(":")]
        b = [int(x) for x in window["end"].split(":")]
    except (KeyError, ValueError, AttributeError):
        return False
    t, s, e = now.hour * 60 + now.minute, a[0] * 60 + a[1], b[0] * 60 + b[1]
    if s == e:
        return True
    return s <= t < e if s < e else (t >= s or t < e)


def window_text(window: dict | None) -> str:
    if not window:
        return "no window set"
    if window.get("start") == window.get("end"):
        return "any time"

    def f(hhmm: str) -> str:
        h, m = (int(x) for x in hhmm.split(":"))
        return f"{h % 12 or 12}{'' if not m else f':{m:02d}'}{'am' if h < 12 else 'pm'}"
    return f"{f(window['start'])} to {f(window['end'])}"


def held_until(hold: dict | None, today: date) -> bool:
    if not hold or not hold.get("until"):
        return False
    try:
        return date.fromisoformat(hold["until"]) >= today
    except ValueError:
        return False


class BuildingUpdates:
    def __init__(self, site, watched, version: str, clock=time.time):
        self.site = site
        self.watched = watched
        self.version = version or ""
        self.clock = clock
        self.folder = site.folder
        self.seq = approval.Seq(self.folder / "approval-seq")
        saved = site._read("updates.json", {})
        self.local_hold: dict | None = saved.get("hold")
        self.stopped: dict | None = saved.get("stopped")  # {seq, text, at}
        self.state = {"state": "starting", "text": "Checking for updates…"}
        self.approved: dict | None = None
        self.window: dict | None = None
        self.server_hold: dict | None = None
        self.rolling = ""
        self._wake = asyncio.Event()

    def _save(self) -> None:
        self.site._write("updates.json", {"hold": self.local_hold, "stopped": self.stopped})

    def _set(self, state: str, text: str) -> None:
        if self.state.get("state") != state or self.state.get("text") != text:
            self.state = {"state": state, "text": text, "at": self.clock()}
            self.site._tell("updates", self.status())

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), ZoneInfo(self.site.building.timezone))

    # --- what facilities see ---------------------------------------------------------
    def status(self) -> dict:
        m = self.approved
        nucs = [{"nuc": f"Floor {f.id}", "floor": f.id, "now": (self.site.floors.get(f.id) or {}).get("version") or "",
                 "approved": m["floor"] if m else "", "online": bool((self.site.floors.get(f.id) or {}).get("online"))}
                for f in self.site.building.floors]
        nucs.append({"nuc": "Facilities", "floor": "", "now": self.version, "approved": m["site"] if m else "", "online": True})
        return {**self.state, "approved": m, "window": self.window, "window_text": window_text(self.window),
                "hold": self.server_hold if held_until(self.server_hold, self.now().date()) else None,
                "local_hold": self.local_hold if held_until(self.local_hold, self.now().date()) else None,
                "stopped": self.stopped, "nucs": nucs, "rolling": self.rolling}

    def hold(self, until: str | None, reason: str, by: str) -> str:
        if until:
            try:
                d = date.fromisoformat(until)
            except ValueError:
                return "Give the date to hold updates until."
            if d < self.now().date():
                return "That date has passed."
            self.local_hold = {"until": d.isoformat(), "reason": (reason or "").strip()[:200], "by": by}
            self.site.note(f"Luxeia's updates held until {d.isoformat()}{': ' + self.local_hold['reason'] if self.local_hold['reason'] else ''}", by)
        else:
            self.local_hold = None
            self.site.note("Luxeia's updates no longer held", by)
        self._save()
        self._wake.set()
        return ""

    def retry(self, by: str) -> None:
        if self.stopped:
            self.site.note("Asked for the stopped update to be tried again", by)
        self.stopped = None
        self._save()
        self._wake.set()

    # --- the loop --------------------------------------------------------------------
    async def run(self) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
            while True:
                try:
                    await self.step(http)
                except Exception as e:  # never stop looking after a surprise
                    log.exception("building update check failed")
                    self._set("problem", f"Couldn't check for updates ({type(e).__name__})")
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), EVERY)
                except asyncio.TimeoutError:
                    pass

    async def fetch(self, http) -> dict | None:
        key = await self.watched.key(http)
        if not key:
            return None
        try:
            async with http.get(f"{self.watched.server}/v1/building-update",
                                headers={**self.watched._ua(), "Authorization": f"Bearer {key}"}) as r:
                if r.status != 200:
                    return None
                return await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    def _needs(self, m: dict) -> list[str]:
        """Floors whose controller isn't on the approved version, in order; "site" last."""
        out = [f.id for f in self.site.building.floors if (self.site.floors.get(f.id) or {}).get("version") != m["floor"]]
        if self.version != m["site"]:
            out.append("site")
        return out

    def _unsafe(self) -> str:
        snap = self.site.snapshot()
        reds = [a for a in snap["alerts"] if a.get("level") == "red"]
        if reds:
            a = reds[0]
            return f"waiting while an urgent alert is showing ({a['text']}{', flat ' + a['flat'] if a.get('flat') else ''})"
        for f in self.site.building.floors:
            st = self.site.floors.get(f.id) or {}
            if not st.get("online"):
                return f"waiting for floor {f.id}'s controller to answer"
            if st.get("ready") is False:
                return f"waiting for floor {f.id} to be ready"
        return ""

    async def step(self, http) -> None:
        if not self.watched or not self.watched.building_id:
            self._set("not_set_up", "Not set up with Luxeia's update server yet (its set-up code)")
            return
        ans = await self.fetch(http)
        if ans is None:
            self._set("unreachable", "Can't reach Luxeia's update server: nothing will update until it can")
            return
        self.window, self.server_hold = ans.get("window"), ans.get("hold")
        if not ans.get("approval"):
            self.approved = None
            self._set("none", "Nothing approved for this building yet")
            return
        try:
            m = approval.check(ans["approval"], self.watched.building_id, last_seq=self.seq.get())
        except approval.ApprovalError as e:
            self._set("problem", f"The approval from Luxeia's update server was refused: {e}")
            return
        self.seq.saw(m["seq"])
        self.approved = m
        needs = self._needs(m)
        if not needs:
            if self.stopped:
                self.stopped = None
                self._save()
            self._set("up_to_date", f"Up to date: floors on {m['floor']}, facilities on {m['site']}")
            return
        if self.stopped and self.stopped.get("seq") == m["seq"]:
            self._set("stopped", self.stopped["text"])
            return
        today = self.now().date()
        guard = getattr(self.site, "guard", None)
        if guard and guard.level:
            from luxeia_site.lockdown import NAMES
            self._set("held", f"Held while the building is in {NAMES[guard.level]}")
            return
        if held_until(self.server_hold, today):
            self._set("held", f"Held by Luxeia until {self.server_hold['until']}{': ' + self.server_hold['reason'] if self.server_hold.get('reason') else ''}")
            return
        if held_until(self.local_hold, today):
            self._set("held", f"Held by facilities until {self.local_hold['until']}{': ' + self.local_hold['reason'] if self.local_hold.get('reason') else ''}")
            return
        if not in_window(self.window, self.now()):
            self._set("waiting", f"Approved, waiting for the update window ({window_text(self.window)}): {len(needs)} to update")
            return
        problem = self._unsafe()
        if problem:
            self._set("waiting", f"Approved, {problem}")
            return
        await self.roll(http, m, ans["approval"], needs)

    async def roll(self, http, m: dict, signed: dict, needs: list[str]) -> None:
        self.site.note(f"Updating the building: floors to {m['floor']}, facilities to {m['site']}, as approved by Luxeia", "system")
        for fl in [x for x in needs if x != "site"]:
            problem = self._unsafe()
            if problem:
                self._set("waiting", f"Paused part-way, {problem}")
                self.rolling = ""
                return
            self.rolling = fl
            self._set("updating", f"Updating floor {fl}'s controller to {m['floor']}")
            t0 = self.clock()
            ans = await self.site.ask_floor(fl, {"kind": "update", "approval": signed}, timeout=60)
            if not ans.get("ok"):
                return self._stop(m, f"Floor {fl} didn't update: {ans.get('error') or 'no answer'}. The rest of the building is as it was.")
            if ans.get("updating"):
                ok = await self._back(fl, m["floor"])
                if not ok:
                    return self._stop(m, f"Floor {fl}'s controller didn't come back ready on {m['floor']} within {WAIT / 60:.0f} minutes. "
                                         "Its flats keep running; the rest of the building is as it was. Check it (its add-on's log), then Try again.")
                self.site.note(f"Floor {fl}'s controller updated to {m['floor']} (back in {max(1, round((self.clock() - t0) / 60))} min)", "system")
        self.rolling = ""
        if "site" in needs:
            try:
                me = await selfupdate.ready_for(http, m["site"])
            except selfupdate.UpdateError as e:
                return self._stop(m, f"The facilities controller didn't update: {e}. The floors are up to date.")
            if me:
                self.rolling = "site"
                self._set("updating", f"Updating the facilities controller to {m['site']}: the facilities app is back in a minute")
                self.site.note(f"Updating the facilities controller from {self.version} to {m['site']}, as approved by Luxeia", "system")
                await asyncio.sleep(1)  # the log and the app hear it first
                await selfupdate.start(http, me)
                return
        self._set("up_to_date", f"Up to date: floors on {m['floor']}, facilities on {m['site']}")

    async def _back(self, fl: str, version: str) -> bool:
        end = self.clock() + WAIT
        while self.clock() < end:
            st = self.site.floors.get(fl) or {}
            if st.get("online") and st.get("version") == version and st.get("ready") is True:
                return True
            await asyncio.sleep(2)
        return False

    def _stop(self, m: dict, text: str) -> None:
        self.rolling = ""
        self.stopped = {"seq": m["seq"], "text": text, "at": self.clock()}
        self._save()
        self.site.note(f"Building update stopped: {text}", "system")
        self._set("stopped", text)
