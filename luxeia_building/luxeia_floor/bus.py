"""The floor controller on the site bus (docs/site-bus.md): publishes each
flat's state and alerts, and the floor's status (with a last will, so the
site knows at once if it drops), takes facilities' commands and the
building's occupancy from the site controller.

The floor runs its flats whatever happens to the bus: if the broker is
away, this keeps trying and nothing else waits on it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from urllib.parse import urlparse

import paho.mqtt.client as mqtt

from .controller import Controller

log = logging.getLogger(__name__)


def make_client(name: str) -> mqtt.Client:
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=name)
    except AttributeError:  # paho-mqtt 1.x (Alpine's)
        return mqtt.Client(client_id=name)


def prefix(building_key: str) -> str:
    return f"luxeia/{building_key}"


class FloorBus:
    def __init__(self, ctl: Controller, url: str, version: str = "", cert: str = ""):
        self.ctl = ctl
        self.loop = asyncio.get_running_loop()
        self.base = prefix(ctl.building.key)
        self.floor = ctl.floor
        self.version = version
        u = urlparse(url)
        self.client = make_client(f"luxeia-floor-{ctl.building.key}-{ctl.floor}-{uuid.uuid4().hex[:6]}")
        if u.username:
            self.client.username_pw_set(u.username, u.password or "")
        if u.scheme == "mqtts":
            # Encrypted, trusting the facilities NUC's own certificate only (luxeia_site/tlsbus.py)
            from luxeia_site import tlsbus

            tlsbus.use_on(self.client, cert)
        self.client.will_set(f"{self.base}/floor/{self.floor}/status", json.dumps({"online": False}), qos=1, retain=True)
        self.client.on_connect = self._connected
        self.client.on_message = self._message
        self.client.on_disconnect = self._disconnected
        self.client.reconnect_delay_set(1, 30)
        self.connected = False
        self.down_since: float | None = time.monotonic()   # off the bus since (None: on it)
        self.refused = 0
        # A problem reported from a flat's screen goes to the site controller, which raises a job
        ctl.on_report = self._report
        self.on_refused = None   # called when the site bus keeps refusing this floor's sign-in
        self.client.connect_async(u.hostname or "localhost", u.port or 1883, keepalive=30)
        self.client.loop_start()
        ctl.listeners.add(self._flat_changed)
        # Flats found (or gone) in Home Assistant's areas: the site controller is told
        ctl.flats_listeners.add(lambda: self.loop.call_soon_threadsafe(self._flats_changed))
        ctl.store.on_audit = self._audit
        self.closed = False
        self._last: dict[str, str] = {}

    # --- out -----------------------------------------------------------------------
    def status(self) -> None:
        self.client.publish(f"{self.base}/floor/{self.floor}/status", json.dumps({
            "online": True, "version": self.version, "ha": "ok" if self.ctl.ha_ok else "not answering", "ready": self.ctl.ready,
            "flats": sorted(self.ctl.flats), "at": time.time(),
            # The page the flats' Wall Displays open (screen_page.py): ok, restart (Home Assistant once), failing
            **({"screen_page": self.ctl.screen_page.state} if getattr(self.ctl, "screen_page", None) else {}),
            # Home Assistant's sign-in blocking (signin.py): whether it's on, and who was blocked
            **({"sign_in": self.ctl.signin.status(self.ctl.screen_flat)} if getattr(self.ctl, "signin", None) else {}),
            # Its tripwires: the newest touch, for the facilities app (it tells Luxeia itself)
            **({"security": self.ctl.tripwires.status()} if getattr(self.ctl, "tripwires", None) else {})}), qos=1, retain=True)

    def flats_found(self) -> None:
        """What this floor's Home Assistant says its flats are (luxeia_site/areas.py), for the
        site controller and the facilities app."""
        found = self.ctl.found
        if found is not None:
            self.client.publish(f"{self.base}/floor/{self.floor}/flats", json.dumps(found.summary()), qos=1, retain=True)

    def _subscribe_flats(self) -> None:
        for fid in self.ctl.flats:
            self.client.subscribe(f"{self.base}/flat/{fid}/command", qos=1)
            self.client.subscribe(f"{self.base}/flat/{fid}/tenant", qos=1)

    def _flats_changed(self) -> None:
        self.flats_found()
        self.status()
        if self.connected:
            self._subscribe_flats()
        self._republish()

    def _flat_changed(self, fid: str, _state: dict) -> None:
        view = self.ctl.view(fid, "facilities")
        if view is None:
            return
        body = json.dumps(view, sort_keys=True)
        if self._last.get(fid) == body:
            return
        self._last[fid] = body
        self.client.publish(f"{self.base}/flat/{fid}/state", body, qos=1, retain=True)
        self.client.publish(f"{self.base}/flat/{fid}/alerts", json.dumps(view.get("alerts", [])), qos=1, retain=True)

    def _report(self, report: dict) -> bool:
        if not self.connected:
            return False
        self.client.publish(f"{self.base}/floor/{self.floor}/report", json.dumps(report), qos=1)
        return True

    def _audit(self, entry: dict) -> None:
        self.client.publish(f"{self.base}/floor/{self.floor}/audit", json.dumps(entry), qos=1)

    def _disconnected(self, *args) -> None:
        if self.connected or self.down_since is None:
            self.down_since = time.monotonic()
        self.connected = False

    # --- in ------------------------------------------------------------------------
    def _connected(self, client, userdata, flags, rc, *props) -> None:
        failed = getattr(rc, "is_failure", None)
        if (failed if failed is not None else rc != 0):
            # Refused (its password changed: a rebuilt facilities NUC): after a few, it joins again
            self.connected = False
            self.refused += 1
            log.warning("The site bus refused this floor's sign-in (%s)", rc)
            if self.refused >= 3 and self.on_refused:
                self.loop.call_soon_threadsafe(self.on_refused)
            return
        self.refused = 0
        self.connected = True
        self.down_since = None
        self._subscribe_flats()
        client.subscribe(f"{self.base}/site/occupancy", qos=1)
        client.subscribe(f"{self.base}/site/welcome/{self.floor}", qos=1)
        # The site controller lets a floor speak for flats found in its Home Assistant once it
        # has heard of them (its access list): then they're subscribed and published again
        client.subscribe(f"{self.base}/site/flats", qos=1)
        client.subscribe(f"{self.base}/site/settings", qos=1)
        client.subscribe(f"{self.base}/site/messages", qos=1)
        client.subscribe(f"{self.base}/site/lockdown", qos=1)
        client.subscribe(f"{self.base}/floor/{self.floor}/ask", qos=1)
        self.loop.call_soon_threadsafe(self._republish)

    def _republish(self) -> None:
        self.flats_found()
        self.status()
        self._last.clear()
        for fid in self.ctl.views:
            self._flat_changed(fid, self.ctl.views[fid])

    def _message(self, client, userdata, msg) -> None:
        try:
            data = json.loads(msg.payload or b"null")
        except ValueError:
            return
        if msg.topic.endswith("/site/occupancy") and isinstance(data, dict):
            self._run(self._occupancy(data))
        elif msg.topic.endswith(f"/site/welcome/{self.floor}") and isinstance(data, dict):
            self.loop.call_soon_threadsafe(self.ctl.take_welcome, data)
        elif msg.topic.endswith("/site/settings") and isinstance(data, dict):
            # The students' phone app's address comes with the settings, for the screens' QR code
            self.ctl.app_link = str(data.get("app") or "")[:200]
            self._run(self.ctl.apply_settings(data.get("changes") or {}, "the site controller"))
        elif msg.topic.endswith("/site/flats") and isinstance(data, dict):
            mine = set((data.get("floors") or {}).get(self.floor) or [])
            if mine & set(self.ctl.flats):
                self.loop.call_soon_threadsafe(self._allowed)
        elif msg.topic.endswith("/site/lockdown") and isinstance(data, dict):
            self.loop.call_soon_threadsafe(self._lockdown, data)
        elif msg.topic.endswith("/site/messages") and isinstance(data, dict):
            self.loop.call_soon_threadsafe(self.ctl.apply_messages, data.get("messages") or [])
        elif msg.topic == f"{self.base}/floor/{self.floor}/ask" and isinstance(data, dict):
            self._run(self._answer(data))
        elif msg.topic.endswith("/tenant") and isinstance(data, dict):
            fid = msg.topic.split("/")[-2]
            self._run(self._tenant(fid, data))
        elif msg.topic.endswith("/command") and isinstance(data, dict):
            fid = msg.topic.split("/")[-2]
            self._run(self._command(fid, data))

    def _lockdown(self, data: dict) -> None:
        """The building's lockdown, passed on by the site controller: Luxeia's part is checked
        against its signature here; facilities' own part is taken from the site bus."""
        st = getattr(self.ctl, "lockdown", None)
        if st is None:
            return
        from luxeia_site import approval

        try:
            st.accept(data.get("signed"))
        except approval.ApprovalError as e:
            log.warning("The lockdown passed on by the site controller was refused: %s", e)
        st.from_site(data.get("local"))
        renewal = data.get("renewal") if isinstance(data.get("renewal"), dict) else None
        if renewal and renewal.get("screens") and float(renewal.get("at") or 0) > float(self.ctl.store.read_json("renewal.json", {}).get("at") or 0):
            # Every screen key renewed: each screen shows a new set-up code
            for fid in list(self.ctl.flats):
                if self.ctl.store.has_key(fid, "screen"):
                    self.ctl.store.remove_flat_key(fid, "screen")
                    self.ctl.store.audit(fid, "The screen's key was renewed with every key: it shows a new set-up code", by="facilities")
                    self.ctl.poke(fid)
            self.ctl.store.write_json("renewal.json", {"at": float(renewal["at"])})

    def _allowed(self) -> None:
        """The site bus now lets this floor speak for its flats: subscribe and publish them again."""
        self._subscribe_flats()
        self._last.clear()
        for fid in self.ctl.views:
            self._flat_changed(fid, self.ctl.views[fid])

    def _run(self, coro) -> None:
        """Runs on the controller's loop, and logs a failure (a background
        task's error is otherwise lost: the replica found one that was)."""
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        fut.add_done_callback(lambda f: f.exception() and log.error("site bus message failed", exc_info=f.exception()))

    async def _command(self, fid: str, data: dict) -> None:
        by = str(data.get("by") or "building management")[:80]
        result = await self.ctl.command(fid, str(data.get("command")), data, "facilities", by)
        self.client.publish(f"{self.base}/flat/{fid}/result", json.dumps({"id": data.get("id"), **result}), qos=1)

    async def _tenant(self, fid: str, data: dict) -> None:
        """A tenant's own command from their phone app (docs/tenant-app.md), relayed by the site
        controller, which has checked their tenancy. Judged here exactly as from the flat's screen."""
        result = await self.ctl.command(fid, str(data.get("command")), data, "tenant", f"flat {fid} (phone)")
        self.client.publish(f"{self.base}/flat/{fid}/result", json.dumps({"id": data.get("id"), **result}), qos=1)

    async def _answer(self, data: dict) -> None:
        """The site controller asks for this floor's figures for a report (report.py)."""
        from . import report

        out = {"id": data.get("id")}
        if data.get("kind") == "republish":
            # The site controller hasn't heard from some of this floor's flats: subscribe and send them again
            self._allowed()
            return
        if data.get("kind") == "update":
            await self._update(data, out)
            return
        if data.get("kind") == "unblock":
            # Let an address back into this floor's Home Assistant (signin.py): it restarts
            si = getattr(self.ctl, "signin", None)
            address = str(data.get("address") or "")
            error = await si.unblock(address) if si else "This floor can't change Home Assistant's blocked addresses."
            if not error:
                fid = self.ctl.screen_flat(address)
                what = "this flat's screen" if fid else address
                self.ctl.store.audit(fid, f"Let {what} back into the floor's Home Assistant: it restarts (about a minute)",
                                     by=str(data.get("by") or "building management")[:80], reason=str(data.get("reason") or "")[:200])
            out.update(ok=not error, **({"error": error} if error else {}))
            self.status()
            self.client.publish(f"{self.base}/floor/{self.floor}/answer", json.dumps(out), qos=1)
            return
        not_ready = ""
        try:
            if data.get("kind") != "report":
                raise ValueError("unknown question")
            not_ready = await self._history_not_ready()
            if not_ready:
                # Home Assistant still starting (a restart, the sign-in setting, an update): figures read
                # now could look complete but be short. Said as not answering, so the day is asked again
                # (summaries.py sends it again)
                raise ValueError(not_ready)
            problem = report.check(data.get("start"), data.get("end"), data.get("period"))
            if problem:
                raise ValueError(problem)
            out.update(ok=True, report=await report.build(self.ctl, float(data["start"]), float(data["end"]), data["period"], data.get("limits")))
        except Exception as e:  # always answer: the site is waiting
            log.warning("couldn't answer a report request: %s", e)
            out.update(ok=False, error=str(e) or type(e).__name__)
            if not_ready:
                out["later"] = True  # up, just starting: a day's summary waits for it (summaries.py)
        self.client.publish(f"{self.base}/floor/{self.floor}/answer", json.dumps(out, separators=(",", ":")), qos=1)

    async def _history_not_ready(self) -> str:
        """Why Home Assistant's history can't be read in full yet ('' when it can): still starting,
        or its recorder not running or moving its database. Asked of Home Assistant itself, never a
        fixed wait (one after every reconnection left reports missing floors for a minute)."""
        if not getattr(self.ctl, "looked_again", True):
            return "it has only just connected to its Home Assistant and is still finding its flats' meters; ask again in a minute"
        try:
            cfg = await self.ctl.ha.send({"type": "get_config"})
            if isinstance(cfg, dict) and cfg.get("state") not in (None, "RUNNING"):
                return "its Home Assistant is still starting; ask again in a minute"
            info = await self.ctl.ha.send({"type": "recorder/info"})
            if isinstance(info, dict) and (info.get("migration_in_progress") or info.get("thread_running") is False):
                return "its Home Assistant's history is still being prepared; ask again in a minute"
        except Exception:  # noqa: BLE001  (an older Home Assistant, or a pretend one: the report says if it can't read)
            return ""
        return ""

    async def _update(self, data: dict, out: dict) -> None:
        """The site controller asks this floor to update its add-on to the version the
        owner approved. The floor checks the owner's signature itself (approval.py):
        the site's word alone never updates it."""
        import aiohttp

        from luxeia_site import approval, selfupdate

        watched = getattr(self.ctl, "watched", None)
        try:
            if not watched or not watched.building_id:
                raise approval.ApprovalError("this floor isn't set up with Luxeia's update server")
            seq = approval.Seq(watched.dir / "luxeia-approval-seq")
            m = approval.check(data.get("approval"), watched.building_id, last_seq=seq.get())
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
                me = await selfupdate.ready_for(http, m["floor"])
                seq.saw(m["seq"])
                if not me:
                    out.update(ok=True, updating="", version=m["floor"])
                    self.client.publish(f"{self.base}/floor/{self.floor}/answer", json.dumps(out), qos=1)
                    return
                out.update(ok=True, updating=m["floor"], was=me["version"])
                self.ctl.store.audit("", f"Updating this floor's controller from {me['version']} to {m['floor']}, as approved by Luxeia")
                info = self.client.publish(f"{self.base}/floor/{self.floor}/answer", json.dumps(out), qos=1)
                await asyncio.get_running_loop().run_in_executor(None, info.wait_for_publish, 5)
                await selfupdate.start(http, me)
        except (approval.ApprovalError, selfupdate.UpdateError) as e:
            log.warning("didn't update: %s", e)
            out.update(ok=False, error=str(e))
            self.client.publish(f"{self.base}/floor/{self.floor}/answer", json.dumps(out), qos=1)

    async def _occupancy(self, occ: dict) -> None:
        """The tenancies say who's in: flats change between void and occupied.
        Each flat on its own, so one failing never leaves the rest unchanged."""
        for fid, occupied in occ.items():
            rec = self.ctl.store.flats.get(fid)
            if rec is None or not isinstance(occupied, bool) or bool(rec.get("occupied")) == occupied:
                continue
            try:
                await self.ctl.command(fid, "occupancy.set", {"occupied": occupied, "reason": "tenancy"}, "facilities", "tenancy")
            except Exception:
                log.exception("flat %s: couldn't apply its tenancy", fid)

    async def run(self) -> None:
        """The floor's status every minute, and at once when it becomes ready or stops
        being (a building update waits for each floor to be ready before the next)."""
        last, said = None, 0.0
        while not self.closed:
            await asyncio.sleep(2)
            si = getattr(self.ctl, "signin", None)
            # Sign-in blocking changing (a block, a wrong try, set on): told at once too
            now = (self.ctl.ready, self.ctl.ha_ok, json.dumps(si.status(self.ctl.screen_flat), sort_keys=True) if si else "")
            if self.connected and (now != last or time.time() - said >= 60):
                self.status()
                last, said = now, time.time()

    def stop(self) -> None:
        self.closed = True
        self.ctl.listeners.discard(self._flat_changed)
        if self.connected:
            self.client.publish(f"{self.base}/floor/{self.floor}/status", json.dumps({"online": False}), qos=1, retain=True)
        self.client.loop_stop()
        self.client.disconnect()
