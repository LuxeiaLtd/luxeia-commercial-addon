"""The building as the site controller sees it: every flat's state and
alerts from the site bus, each floor's status, the combined log, and the
tenancies, which decide each flat's occupancy."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import os
import re
import secrets
import shutil
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import copy

from luxeia_floor.bus import make_client, prefix
from luxeia_site import Building
from luxeia_site import settings as site_settings

from . import tenancies as tn
from .jobs import Jobs
from .maintenance import Maintenance
from .messages import Messages
from .power import PowerToday
from .tenants import Tenants
from .commissioning import Commissioning
from .notify import ALERT_NAMES, AUTO_ACTIONS, Notifier, check_rules, key_of, payload, title_of

log = logging.getLogger(__name__)
COMMAND_SECONDS = 12
REPORT_SECONDS = 150  # a floor's figures for a year can take a while
ALERT_HISTORY_KEEP = 20000
ALERT_SECONDS = 5  # how often phone alerts are checked
LOG_KEEP = 5000
# The tenants' app's address as Luxeia's update server takes it for invites: a luxeia.co.uk name
# one level down (Cloudflare's free certificate covers only that), like https://incresco1-app.luxeia.co.uk
TENANT_APP_ADDRESS = re.compile(r"^https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.luxeia\.co\.uk/?$")


# What a move-out does besides ending the tenancy (docs/tenancies.md › Moving out)
TURNOVER_DEFAULTS = {
    "clean_job": True,                   # raise a job for each flat
    "clean_title": "Deep clean and check the flat",
    "clean_detail": "Clean throughout, check for damage and anything left behind, test the lights, heating and water, and note the meter readings.",
    "clean_priority": "P2",
    "clean_days": 3,                     # due this many days after the move-out
}


TENANT_CHECK_WORDS = {
    "ok": "it opens from the internet",
    "unset": "no address yet: set up the building's Cloudflare Tunnel, then put its address in the add-on's Tenants' app address",
    "checking": "not checked yet",
    "unreachable": "nothing answers there: check the Cloudflared add-on on this NUC is running and its tunnel is healthy",
    "elsewhere": "something answers there, but not this building's app: check the tunnel's public hostname points at this NUC, port 8701",
}



def names_floor(flat: str, floor: str) -> bool:
    """Whether a flat's number says which floor it's on: '1.01', '1-01' or '101' on floor 1.
    'Room 1' (flat '1') doesn't, so another floor's 'Room 1' would clash with it."""
    flat, floor = flat.lower(), str(floor).lower()
    parts = re.split(r"[.\-]", flat, maxsplit=1)
    if len(parts) > 1:
        return parts[0] == floor or (parts[0].isdigit() and floor.isdigit() and int(parts[0]) == int(floor))
    return flat.startswith(floor) and len(flat) - len(floor) >= 2


def tenant_email_refused(status: int, kind: str, url: str, error: str = "") -> str:
    """Why Luxeia's update server didn't send a tenant's email, in plain words for facilities. It
    sends a day's share for each building (the rest of its daily allowance is for alerts), and
    an invite only to the tenants' app at a luxeia.co.uk name (docs/tenant-app.md)."""
    if status == 429:
        return "today's share of emails from Luxeia's update server has been used, so it will go tomorrow"
    if status == 400 and kind == "invite" and not TENANT_APP_ADDRESS.match(url.lower()):
        return (f"the tenants' app's address ({url or 'none'}) isn't one Luxeia's update server will put in an email: "
                "it needs to be like https://building-app.luxeia.co.uk (the controller add-on's Tenants' app address option)")
    return f"the update server answered {status}" + (f" ({error})" if error else "")

class Site:
    def __init__(self, building: Building, folder: Path, bus_url: str, clock=time.time, bus_cert: str = ""):
        self.building = building
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.base = prefix(building.key)
        # Flats found in each floor's Home Assistant (luxeia_site/areas.py), when the layout lists
        # none: what each floor said, kept so the building is known before the floors answer
        self.found: dict[str, dict] = self._read("flats.json", {}) if building.from_ha else {}
        self.flat_clashes: dict[str, list[str]] = {}   # flat → the floors that both say they have it
        if building.from_ha:
            for fl in building.floors:
                self._set_floor_flats(fl.id, self._ids(fl.id, self.found.get(fl.id) or {}))
        self.flat_ids = {f.id for f in building.flats}
        self.flats: dict[str, dict] = {}
        self.floors: dict[str, dict] = {f.id: {"online": False} for f in building.floors}
        self.tenancies: list[dict] = self._read("tenancies.json", [])
        # Settings: the site file's are the defaults; changes from the facilities app are kept here
        self.default_settings = copy.deepcopy(building.settings)
        self.settings_changes: dict = self._read("settings.json", {})
        n = self._read("notify.json", {})
        self.notifier = Notifier(n.get("rules"), n.get("options"))
        self.phones = None  # phones.Phones, when the facilities NUC's Home Assistant is reachable
        self.log: list[dict] = self._read_log()
        # Every alert from raised to resolved, with when someone said "I'm on it", for reports
        self.alert_history: list[dict] = self._read("alert_history.json", [])
        self._open_alerts = {a["key"]: a for a in self.alert_history if not a.get("resolved")}
        self._started = clock()
        self._reports_cache: dict = {}
        self._reports_pending: dict = {}
        self.jobs = Jobs(self.folder, building.timezone, clock)
        self.maintenance = Maintenance(self.folder, building.timezone, clock)
        self.messages = Messages(self.folder, building.timezone, clock)
        from .push import Push
        self.push = Push(self.folder, clock)
        from .flatlog import FlatLog
        self.flatlog = FlatLog(self.folder, clock)
        from .inspections import Inspections
        self.inspections = Inspections(self.folder, clock)
        from .texts import Texts
        self.texts = Texts(self.folder, clock)
        self._texts_retry = 0.0
        self._replies_at = 0.0
        self._pushing: set = set()
        self.power = PowerToday(self.folder, building.timezone, clock)
        self.support: list[dict] = self._read("support.json", [])
        # Tenants' phone app (docs/tenant-app.md): sessions, codes, invites; its address, for the invite
        self.tenants = Tenants(self.folder, clock)
        self.guard = None   # the building's lockdown and tripwires (guard.py), set when it starts
        self.remote = None  # the facilities app from outside the building (remote.py), set when it starts
        self.commissioning = Commissioning(self.folder, clock)
        from .bulk import Bulk
        self.bulk = Bulk(self)  # docs/control-many.md  # docs/commissioning.md › In the facilities app
        self.tenant_url = os.environ.get("LUXEIA_TENANT_URL", "").rstrip("/")
        # Whether the tenants' app opens from the internet through the building's tunnel, checked by
        # asking it, at its own address, for a word only this controller knows (check_tenant_app)
        self.tenant_word = secrets.token_hex(16)
        self.tenant_check = "unset" if not self.tenant_url else "checking"  # requests for Luxeia's help (docs/support.md)
        self.turnover = {**TURNOVER_DEFAULTS, **self._read("turnover.json", {})}
        self.staff = None  # staff.Staff, set by web.make_app
        self.watched = None  # luxeia_site.watched.Watched, when set up with Luxeia's update server
        self.broker = None     # broker.Broker: the site bus, run by this controller (unless LUXEIA_BUS is given)
        self.join_desk = None  # join.JoinDesk: floors joining the site bus
        # Snoozed alerts {key: {until, by, reason}} and muted ones [{id, flat, kind, until (date), by, reason}] (docs/alarms.md)
        self.quiet: dict = {"snoozes": {}, "mutes": [], **self._read("quiet.json", {})}
        self.listeners: set = set()
        self.waiting: dict[str, asyncio.Future] = {}
        self.loop = asyncio.get_running_loop()
        self._occupancy_sent: dict | None = None
        u = urlparse(bus_url)
        self.client = make_client(f"luxeia-site-{building.key}-{uuid.uuid4().hex[:6]}")
        if u.username:
            self.client.username_pw_set(u.username, u.password or "")
        if u.scheme == "mqtts":
            # The site bus is encrypted; trust its own certificate only (luxeia_site/tlsbus.py)
            from luxeia_site import tlsbus

            tlsbus.use_on(self.client, bus_cert)
        self.client.on_connect = self._connected
        self.client.on_message = self._message
        self.client.reconnect_delay_set(1, 30)
        self.bus_ok = False
        self.client.on_disconnect = lambda *a: self._set_bus(False)
        self.client.connect_async(u.hostname or "localhost", u.port or 1883, keepalive=30)
        self.client.loop_start()

    # --- files ---------------------------------------------------------------------
    def _read(self, name: str, default):
        p = self.folder / name
        return json.loads(p.read_text()) if p.exists() else default

    def _write(self, name: str, data) -> None:
        tmp = self.folder / f"{name}.tmp"
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, self.folder / name)

    def _read_log(self) -> list[dict]:
        p = self.folder / "audit.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text().splitlines()[-LOG_KEEP:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def note(self, what: str, by: str, flat: str = "", **extra) -> dict:
        entry = {"at": self.clock(), "flat": flat, "by": by, "what": what, "source": "site", **extra}
        self._keep(entry)
        return entry

    def _keep(self, entry: dict) -> None:
        self.log.append(entry)
        del self.log[:-LOG_KEEP]
        with open(self.folder / "audit.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
        self._tell("log", entry)

    # --- the bus ---------------------------------------------------------------------
    def _set_bus(self, ok: bool) -> None:
        self.bus_ok = ok
        self.loop.call_soon_threadsafe(self._tell, "bus", {"ok": ok})

    def _connected(self, client, *a) -> None:
        client.subscribe(f"{self.base}/#", qos=1)
        self._set_bus(True)
        self.loop.call_soon_threadsafe(self.publish_occupancy, True)
        self.loop.call_soon_threadsafe(self.publish_settings)
        self.loop.call_soon_threadsafe(self.publish_messages)
        self.loop.call_soon_threadsafe(self.publish_flats)

    def _message(self, client, userdata, msg) -> None:
        try:
            data = json.loads(msg.payload or b"null")
        except ValueError:
            return
        self.loop.call_soon_threadsafe(self._handle, msg.topic[len(self.base) + 1:].split("/"), data)

    def _handle(self, parts: list[str], data) -> None:
        if parts[:1] == ["flat"] and len(parts) == 3 and parts[1] in self.flat_ids:
            fid, kind = parts[1], parts[2]
            if kind == "state" and isinstance(data, dict):
                self.flats[fid] = data
                self.power.reading(fid, data)
                self.push_alerts(fid, data)
                self.flatlog.take(fid, data)
                if self.commissioning.see_flat(fid, data):
                    self.note("Commissioning: the leak shut-off was seen working (the sensor wet, the water off)", "system", fid)
                self._tell("flat", data)
            elif kind == "result" and isinstance(data, dict):
                f = self.waiting.pop(str(data.get("id")), None)
                if f and not f.done():
                    f.set_result(data)
        elif parts[:1] == ["floor"] and len(parts) == 3 and parts[1] in self.floors:
            if parts[2] == "status" and isinstance(data, dict):
                was = self.floors[parts[1]].get("online")
                self.floors[parts[1]] = data
                if self.guard:
                    self.guard.floor_status(parts[1], data.get("security"))
                if was and not data.get("online"):
                    self.note(f"Floor {parts[1]}'s controller went offline", "system")
                elif was is False and data.get("online") and self.log:
                    self.note(f"Floor {parts[1]}'s controller is back", "system")
                self._tell("floor", {"floor": parts[1], **data})
            elif parts[2] == "flats" and isinstance(data, dict):
                self.floor_flats(parts[1], data)
            elif parts[2] == "audit" and isinstance(data, dict):
                self._keep({**data, "source": f"floor {parts[1]}"})
            elif parts[2] == "report" and isinstance(data, dict):
                self.screen_report(parts[1], data)
            elif parts[2] == "answer" and isinstance(data, dict):
                f = self.waiting.pop(str(data.get("id")), None)
                if f and not f.done():
                    f.set_result(data)

    def screen_report(self, floor: str, data: dict) -> None:
        """A problem reported from a flat's screen (Report a problem): a job for facilities, logged."""
        fid = str(data.get("flat") or "")
        flat = next((f for f in self.building.flats if f.id == fid), None)
        if not flat or str(flat.floor) != str(floor):
            return  # a floor reports only its own flats
        title = str(data.get("title") or "Something else")[:60]
        job, err = self.jobs.create({"title": f"{title}: reported from flat {fid}'s screen",
                                     "detail": f"The tenant reported a problem with {title.lower()} from the flat's screen.",
                                     "where": f"flat:{fid}", "priority": "P3", "source": "resident"},
                                    "the flat's screen", self.flat_ids, set(self.floors), {})
        if job:
            self.note(f"Raised {job['id']}: {job['title']}", "the flat's screen", fid, job=job["id"])
            self.tell_job(job)
        else:
            log.warning("a problem reported from flat %s's screen couldn't be raised as a job: %s", fid, err)

    # --- the students' phone app: their reports, and alerts on their phones (push.py) ----------
    REPORT_KINDS = {"heating": "Heating", "water": "Water or a leak", "lights": "Lights", "air": "Fresh air",
                    "towel_rail": "Towel rail", "damp": "Damp or mould", "other": "Something else"}
    PHOTOS_MAX = 3
    PHOTO_BYTES = 600_000

    @staticmethod
    def read_photos(items, most: int) -> tuple[list[bytes], str]:
        """JPEG photos sent as base64 (made small in the browser): (photos, '') or ([], why)."""
        import base64
        import binascii

        out = []
        for p in (items or [])[: most + 1]:
            try:
                raw = base64.b64decode(str(p).split(",", 1)[-1], validate=True)
            except (binascii.Error, ValueError):
                return [], "A photo couldn't be read. Try another."
            if not raw.startswith(b"\xff\xd8\xff") or len(raw) > Site.PHOTO_BYTES:
                return [], "A photo couldn't be read. Try another."
            out.append(raw)
        if len(out) > most:
            return [], f"At most {most} photos."
        return out, ""

    def keep_photos(self, key: str, photos: list[bytes], first: int = 1) -> None:
        """Photos beside a job or an inspection's item (photos/<key>/<n>.jpg), numbered on from `first`."""
        folder = self.folder / "photos" / key
        folder.mkdir(parents=True, exist_ok=True)
        for i, raw in enumerate(photos):
            (folder / f"{first + i}.jpg").write_bytes(raw)

    JOB_PHOTOS_MAX = 12

    def add_job_photos(self, jid: str, items, by: str) -> tuple[dict | None, str]:
        """Photos added to a job from the facilities app (before, during, after)."""
        job = self.jobs.get(jid)
        if not job:
            return None, "That job isn't here any more."
        have = int(job.get("photos") or 0)
        room = self.JOB_PHOTOS_MAX - have
        if room <= 0:
            return None, f"A job keeps at most {self.JOB_PHOTOS_MAX} photos."
        photos, why = self.read_photos(items, min(5, room))
        if why or not photos:
            return None, why or "Choose a photo."
        self.keep_photos(job["id"], photos, have + 1)
        job["photos"] = have + len(photos)
        self.jobs.save()
        self.jobs.add_note(job["id"], f"{len(photos)} photo{'s' if len(photos) != 1 else ''} added", by, "system")
        self.tell_job(job)
        return job, ""

    def tenant_report(self, t: dict, data: dict) -> tuple[dict | None, str]:
        """A problem a tenant reports from their phone, with what they wrote and up to three photos: a
        job for facilities, logged (the screen's Report a problem, with more to it)."""
        what = str(data.get("what") or "")
        if what not in self.REPORT_KINDS:
            return None, "Choose what it's about."
        text = " ".join(str(data.get("text") or "").split())[:500]
        photos, why = self.read_photos(data.get("photos"), self.PHOTOS_MAX)
        if why:
            return None, why
        recent = [j for j in self.jobs.jobs if j.get("tenancy") == t["tenancy"] and self.clock() - j["created"] < 3600]
        if len(recent) >= 3:
            return None, "You've reported three problems in the last hour. Facilities have them; for an emergency, call the number by your door."
        title = self.REPORT_KINDS[what]
        job, err = self.jobs.create({"title": f"{title}: reported from flat {t['flat']}'s phone app",
                                     "detail": text or f"The tenant reported a problem with {title.lower()} from their phone.",
                                     "where": f"flat:{t['flat']}", "priority": "P3", "source": "resident"},
                                    "the tenant's phone app", self.flat_ids, set(self.floors), {},
                                    tenancy=t["tenancy"], what=what, photos=len(photos))
        if not job:
            return None, err or "That couldn't be sent. Try again."
        if photos:
            self.keep_photos(job["id"], photos)
        self.note(f"Raised {job['id']}: {job['title']}{f' ({len(photos)} photo' + ('s' if len(photos) != 1 else '') + ')' if photos else ''}",
                  "the tenant's phone app", t["flat"], job=job["id"])
        self.push.stages[job["id"]] = "received"
        self.tell_job(job)
        return job, ""

    PHOTO_KEEP_DAYS = 365

    def tidy_photos(self) -> int:
        """A tenant's photos go a year after their job is closed (or with the job): nothing personal kept longer."""
        import shutil

        folder = self.folder / "photos"
        if not folder.is_dir():
            return 0
        cut = self.clock() - self.PHOTO_KEEP_DAYS * 86400
        gone = 0
        for d in folder.iterdir():
            if d.name.startswith("INS-"):
                ins = self.inspections.get(d.name.rsplit("-", 1)[0]) if hasattr(self, "inspections") else None
                if not ins or (ins.get("signed") and ins["signed"]["at"] < self.clock() - 2 * 365 * 86400):
                    shutil.rmtree(d, ignore_errors=True)
                    gone += 1
                continue
            job = self.jobs.get(d.name)
            if not job or (job.get("closed") and job["closed"] < cut):
                shutil.rmtree(d, ignore_errors=True)
                gone += 1
        return gone

    def photo(self, job_id: str, n: int) -> Path | None:
        p = self.folder / "photos" / job_id / f"{n}.jpg"
        return p if re.fullmatch(r"JOB-\d+|INS-\d+-\d+", job_id) and p.is_file() else None

    # --- move-out inspections (inspections.py) ------------------------------------------
    def start_inspection(self, job: dict, by: str) -> tuple[dict | None, str]:
        if not job.get("flat"):
            return None, "An inspection is of a flat."
        tid = job.get("moved_out")
        tenancy = next((t for t in self.tenancies if t["id"] == tid), None)
        if not tenancy:
            # The flat's tenancy that ended last before the job was raised
            ended = [t for t in self.tenancies if t["flat"] == job["flat"] and self._day_start(t["end"]) < job["created"] + 86400]
            tenancy = max(ended, key=lambda t: t["end"], default=None)
        checklist = [str(x)[:80] for x in ((self.settings().get("inspections") or {}).get("items") or []) if str(x).strip()][:40]
        if not checklist:
            return None, "The building's move-out checklist is empty (Settings)."
        fresh = not self.inspections.for_job(job["id"])
        ins = self.inspections.start(job, tenancy, checklist, by)
        if fresh:
            self.note(f"Move-out inspection {ins['id']} started", by, job["flat"], job=job["id"])
        return ins, ""

    async def inspection_readings(self, ins: dict) -> dict:
        """What the building reads by itself for an inspection: the tenancy's electricity and water,
        leaks, damp days and the flat's devices now."""
        fid = ins["flat"]
        t = ins.get("tenancy") or {}
        out: dict = {}
        if t.get("start") and t.get("end"):
            first, last = date.fromisoformat(t["start"]), min(date.fromisoformat(t["end"]), self.today())
            try:
                rep = await self.report(first, last, compare=False)
                row = next((r for r in rep.get("flats", []) if r["flat"] == fid), None)
            except Exception:  # noqa: BLE001
                row = None
            if row:
                if row.get("kwh") is not None:
                    out["electricity"] = f"{row['kwh']:,.0f} kWh" + (f" · £{row['cost']:,.0f}" if row.get("cost") is not None else "")
                if row.get("litres") is not None:
                    out["water"] = f"{row['litres'] / 1000:,.1f} m³"
                out["leaks"] = "None" if not row.get("leak_hours") else f"{row['leak_hours']:g} hours with a leak"
            days = [d for day, d in (self.flatlog.damp.get(fid) or {}).items() if t["start"] <= day <= t["end"]]
            if days:
                out["damp_days"] = f"{sum(1 for d in days if (d.get('hours') or 0) >= 4)} in the tenancy"
        st = self.flats.get(fid) or {}
        devs = st.get("devices") or []
        if devs:
            off = sum(1 for d in devs if d.get("online") is False)
            out["devices"] = f"All {len(devs)} answering" if not off else f"{off} of {len(devs)} not answering"
        out["at"] = self.clock()
        ins["readings"] = out
        self.inspections.save()
        return out

    def raise_inspection_jobs(self, ins: dict, by: str, people: dict) -> list[dict]:
        """A job for each item that needs work and hasn't one, with its note and photos."""
        made = []
        for it in ins["items"]:
            if it["status"] != "work" or it.get("job"):
                continue
            job, _ = self.jobs.create({"title": f"{it['name']}: found at move-out, flat {ins['flat']}"[:120],
                                       "detail": it.get("note") or "Needs work, found at the move-out inspection.",
                                       "where": f"flat:{ins['flat']}", "priority": "P3", "source": "inspection"},
                                      by, self.flat_ids, set(self.floors), people, inspection=ins["id"], photos=0)
            if not job:
                continue
            n = int(it.get("photos") or 0)
            if n:
                pics = [p.read_bytes() for p in (self.photo(f"{ins['id']}-{it['id']}", k) for k in range(1, n + 1)) if p]
                self.keep_photos(job["id"], pics)
                job["photos"] = len(pics)
                self.jobs.save()
            it["job"] = job["id"]
            self.note(f"Raised {job['id']}: {job['title']}", by, ins["flat"], job=job["id"])
            self.tell_job(job)
            made.append(job)
        ins["raised"] = [*ins.get("raised", []), *[j["id"] for j in made]]
        self.inspections.save()
        return made

    @staticmethod
    def stage(job: dict) -> str:
        """A report's progress, as the tenant sees it: Received, Someone's on it, Done."""
        st = job.get("status")
        return "done" if st in ("done", "cancelled") else "on_it" if st in ("assigned", "in_progress", "waiting") else "received"

    def tenant_reports(self, t: dict) -> list[dict]:
        """The flat's problems reported by its tenant (screen or phone) since their tenancy began."""
        tenancy = next((x for x in self.tenancies if x["id"] == t["tenancy"]), None)
        if not tenancy:
            return []
        start = self._day_start(tenancy["start"])
        out = []
        for j in sorted(self.jobs.jobs, key=lambda j: -j["created"]):
            if j.get("flat") != t["flat"] or j.get("source") != "resident" or j["created"] < start:
                continue
            if j.get("tenancy") not in (None, t["tenancy"]):
                continue
            out.append({"id": j["id"], "what": j.get("what") or "", "title": j["title"].split(":")[0], "text": j.get("detail", "") if j.get("tenancy") else "",
                        "created": j["created"], "stage": self.stage(j), "closed": j.get("closed") or None,
                        "photos": j.get("photos", 0), "from": "phone" if j.get("tenancy") else "screen"})
        return out[:30]

    def _day_start(self, iso: str) -> float:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        return datetime.fromisoformat(iso).replace(tzinfo=ZoneInfo(self.building.timezone)).timestamp()

    def _current(self) -> set[str]:
        today = self.today()
        return {t["id"] for t in self.tenancies if date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"])}

    def _push(self, flat: str, kind: str, payload: dict, urgent: bool = False) -> None:
        subs = self.push.phones(flat, self.tenants.sessions, self._current(), kind)
        if not subs:
            return

        async def go():
            import aiohttp

            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                await self.push.send(http, subs, payload, urgent)
        task = self.loop.create_task(go())
        self._pushing.add(task)
        task.add_done_callback(self._pushing.discard)

    PUSH_TITLES = {"leak": "Water under your shower", "water_off": "Your water is off", "damp": "Your flat is damp",
                   "heating_offline": "Your heating isn't responding", "water_running": "Water has been running for a while"}

    def push_alerts(self, fid: str, data: dict) -> None:
        """A new alert in the flat that its tenant would see: on their phones once (a leak or the water
        off always; never one that began more than half an hour ago, so nothing old arrives at once)."""
        from luxeia_floor.state import tenant_view

        from . import words

        try:
            alerts = tenant_view(data).get("alerts") or []
        except Exception:  # noqa: BLE001
            return
        lang = data.get("language") or "en"
        for a in alerts:
            since = float(a.get("since") or 0)
            if not since or self.clock() - since > 1800 or not self.push.once(f"{fid}:{a.get('id')}:{round(since)}"):
                continue
            title = self.PUSH_TITLES.get(a.get("id"), "")
            self._push(fid, "alerts", {"kind": "alert", "tag": f"alert-{a.get('id')}", "url": "/#/home",
                                       "title": words.t(title, lang) if title else words.t(a.get("text") or "", lang),
                                       "body": words.t(a.get("text") or "", lang) if title else ""}, urgent=a.get("level") == "red")
        # The screen's fresh-air reminder, for phones that asked for it
        for p in data.get("prompts") or []:
            since = float(p.get("since") or 0)
            if since and self.clock() - since < 1800 and self.push.once(f"{fid}:prompt:{p.get('id')}:{round(since)}"):
                title = "The air is damp" if p.get("why") == "damp" else "The air's getting stale"
                self._push(fid, "air", {"kind": "air", "tag": "air", "url": "/#/home", "title": words.t(title, lang),
                                        "body": words.t("Open a window for a few minutes. Fresh air helps you sleep and keeps damp away.", lang)})

    def push_messages(self) -> None:
        """Each message from facilities on its phones once, when it starts (sent now or set for later)."""
        now = self.clock()
        for m in self.messages.live():
            if m["from"] <= now < m["until"] and self.push.once(f"msg:{m['id']}"):
                self.push_message(m)

    def push_message(self, m: dict) -> None:
        """A message from facilities, to the phones of the flats it's for that want messages."""
        from . import words

        to = m.get("to") or ""
        flats = [to[5:]] if to.startswith("flat:") else [f.id for f in self.building.flats if to == "building" or to == f"floor:{f.floor}"]
        for fid in flats:
            lang = (self.flats.get(fid) or {}).get("language") or "en"
            title = words.t("Important", lang) if m.get("level") == "important" else words.t("A message from your building", lang)
            self._push(fid, "messages", {"kind": "message", "tag": f"msg-{m['id']}", "url": "/#/building", "title": title, "body": m["text"][:300]})

    def push_report(self, job: dict) -> None:
        """A tenant's report moving on (someone's on it, done): on their phones, if they want it."""
        from . import words

        if job.get("source") != "resident" or not job.get("flat"):
            return
        stage = self.stage(job)
        if self.push.stages.get(job["id"]) == stage:
            return
        first = job["id"] not in self.push.stages
        self.push.stages[job["id"]] = stage
        self.push._save()
        if first and stage == "received":
            return
        tid = job.get("tenancy")
        current = [t for t in self.tenancies if t["id"] in self._current() and t["flat"] == job["flat"]]
        if not tid:
            # From the screen: whoever lives there now, if their tenancy had begun when it was reported
            tid = next((t["id"] for t in current if self._day_start(t["start"]) <= job["created"]), None)
        if not tid or stage == "received":
            return
        lang = (self.flats.get(job["flat"]) or {}).get("language") or "en"
        what = words.t(self.REPORT_KINDS.get(job.get("what") or "", job["title"].split(":")[0]), lang)
        title = words.t("Done: {what}", lang, what=what) if stage == "done" else words.t("Someone's on it: {what}", lang, what=what)
        subs = [s for s in self.push.phones(job["flat"], self.tenants.sessions, self._current(), "reports") if s["tenancy"] == tid]
        if subs:
            payload = {"kind": "report", "tag": f"report-{job['id']}", "url": "/#/building", "title": title,
                       "body": words.t("Your report, sent {day}", lang, day=self._day_words(job["created"], lang))}

            async def go():
                import aiohttp

                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                    await self.push.send(http, subs, payload)
            task = self.loop.create_task(go())
            self._pushing.add(task)
            task.add_done_callback(self._pushing.discard)

    def _day_words(self, ts: float, lang: str) -> str:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        d = datetime.fromtimestamp(ts, ZoneInfo(self.building.timezone))
        return d.strftime("%d/%m/%Y") if lang != "en" else f"{d.day} {d.strftime('%B')}"

    # --- flats found in the floors' Home Assistant (luxeia_site/areas.py) ----------------
    FLAT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,23}$")

    def _ids(self, floor: str, found: dict) -> list[str]:
        """The flat ids a floor says it has, leaving out any another floor has already."""
        owner = {f.id: f.floor for f in self.building.flats}
        out = []
        for f in found.get("flats") or []:
            fid = str((f or {}).get("id") or "")
            if not self.FLAT_ID.match(fid) or fid in out:
                continue
            if owner.get(fid) not in (None, floor):
                self.flat_clashes[fid] = sorted({owner[fid], floor})
                continue
            self.flat_clashes.pop(fid, None)
            out.append(fid)
        return out

    def _set_floor_flats(self, floor: str, ids: list[str]) -> tuple[set, set]:
        from luxeia_site.model import Flat

        tpl = self.building.template
        old = {f.id for f in self.building.flats_on(floor)}
        keep = [f for f in self.building.flats if f.floor != floor or f.id in ids]
        keep += [Flat(i, floor, [], list(tpl.get("lights") or []), dict(tpl.get("ventilation") or {}), list(tpl.get("appliances") or []),
                      list(tpl.get("power") or []), tpl.get("heating", "climate")) for i in ids if i not in old]
        self.building.flats = keep
        return set(ids) - old, old - set(ids)

    def floor_flats(self, floor: str, found: dict) -> None:
        """A floor says which flats its Home Assistant's areas hold: the building's flats follow,
        the site bus lets that floor speak for them, and the floor is told it may."""
        if not isinstance(found, dict):
            return
        self.found[floor] = found
        if not self.building.from_ha:
            return
        self._write("flats.json", self.found)
        added, gone = self._set_floor_flats(floor, self._ids(floor, found))
        self.flat_ids = {f.id for f in self.building.flats}
        for fid in sorted(gone):
            self.flats.pop(fid, None)
            self.note(f"Flat {fid} is no longer in floor {floor}'s Home Assistant", "system", fid)
        if added:
            self.note(f"Found in floor {floor}'s Home Assistant: flat{'s' if len(added) > 1 else ''} {', '.join(sorted(added))}", "system")
        if (added or gone) and self.broker:
            self.broker.write_files()
            self.broker.reload()
        # Mosquitto reads its new access list in a moment: then the floor may speak for its flats
        self.loop.call_later(1 if (added or gone) else 0, self.publish_flats)
        self._tell("flats", {"floor": floor, "flats": sorted(f.id for f in self.building.flats_on(floor))})

    def publish_flats(self) -> None:
        self.client.publish(f"{self.base}/site/flats", json.dumps({"floors": {
            fl.id: sorted(f.id for f in self.building.flats_on(fl.id)) for fl in self.building.floors}}), qos=1, retain=True)

    def publish_lockdown(self, signed: dict | None, local: dict | None, renewal: dict | None = None) -> None:
        """The building's lockdown, for the floors (retained: one joining later has it too), and
        when every screen key was last renewed."""
        self.client.publish(f"{self.base}/site/lockdown", json.dumps({"signed": signed, "local": local, "renewal": renewal}), qos=1, retain=True)

    def _tell(self, kind: str, data) -> None:
        for listener in list(self.listeners):
            try:
                listener(kind, data)
            except Exception:
                log.exception("a live listener failed")

    async def command(self, flat: str, command: str, body: dict, by: str) -> dict:
        if flat not in self.flat_ids:
            return {"ok": False, "error": "That flat isn't in this building."}
        floor = self.building.flat(flat).floor
        if not self.floors.get(floor, {}).get("online"):
            return {"ok": False, "error": f"Floor {floor}'s controller isn't answering, so this can't be done right now. It keeps the flat running as it was."}
        cid = uuid.uuid4().hex
        fut = self.loop.create_future()
        self.waiting[cid] = fut
        self.client.publish(f"{self.base}/flat/{flat}/command", json.dumps({**body, "command": command, "id": cid, "by": by}), qos=1)
        try:
            return await asyncio.wait_for(fut, COMMAND_SECONDS)
        except asyncio.TimeoutError:
            return {"ok": False, "error": f"Floor {floor}'s controller didn't answer. Try again in a moment."}
        finally:
            self.waiting.pop(cid, None)

    async def tenant_command(self, flat: str, command: str, body: dict) -> dict:
        """A tenant's own command from their phone app, judged by their floor exactly as from the
        flat's screen (role tenant, over flat/<flat>/tenant on the site bus)."""
        floor = self.building.flat(flat).floor
        if not self.floors.get(floor, {}).get("online"):
            return {"ok": False, "error": "The building's system for your floor isn't answering. Your flat keeps running as it was, and the wall switches work."}
        cid = uuid.uuid4().hex
        fut = self.loop.create_future()
        self.waiting[cid] = fut
        allowed = {k: v for k, v in body.items() if k in ("circuit", "on", "target", "language", "minutes", "back", "brightness",
                                                           "temperature", "heating", "towel")}
        self.client.publish(f"{self.base}/flat/{flat}/tenant", json.dumps({**allowed, "command": command, "id": cid}), qos=1)
        try:
            return await asyncio.wait_for(fut, COMMAND_SECONDS)
        except asyncio.TimeoutError:
            return {"ok": False, "error": "The building's system didn't answer. Try again in a moment."}
        finally:
            self.waiting.pop(cid, None)

    async def tenant_email(self, kind: str, to: str, flat: str, code: str = "") -> str:
        """'' or why not. An invite to the phone app, or a sign-in code, emailed to a tenant through
        Luxeia's update server (the building has no email of its own)."""
        import aiohttp

        w = self.watched
        if not w:
            return "this building isn't set up with Luxeia's update server"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                key = await w.key(http)
                if not key:
                    return "this building hasn't finished setting up with Luxeia's update server"
                body = {"kind": kind, "to": to, "flat": flat, "code": code, "link": self.tenant_url, "building_name": self.building.name}
                async with http.post(f"{w.server}/v1/building-tenant-email", json=body, headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
                    if r.status == 200:
                        return ""
                    try:
                        error = str((await r.json(content_type=None)).get("error") or "")[:200]
                    except Exception:  # noqa: BLE001
                        error = ""
                    return tenant_email_refused(r.status, kind, self.tenant_url, error)
        except Exception as e:  # noqa: BLE001
            return f"the update server couldn't be reached ({type(e).__name__})"

    async def invite_tenants(self) -> None:
        """Each tenancy with an email is invited to the phone app once, when it starts (only once
        the app has an address, LUXEIA_TENANT_URL)."""
        self.push.tidy(self.tenants.sessions)
        self.tidy_photos()
        if not self.tenant_url:
            return
        self.tenants.tidy(self.tenancies, self.today())
        for t in self.tenants.to_invite(self.tenancies, self.today())[:20]:
            why = await self.tenant_email("invite", t["email"], t["flat"])
            if why:
                log.warning("couldn't invite flat %s's tenant to the phone app: %s", t["flat"], why)
                first = not self.tenants.invites.get(t["id"], {}).get("failed")
                self.tenants.mark_failed(t["id"], why)
                if first:
                    self.note(f"Couldn't invite the tenant ({t['ref']}) to the phone app: {why}. It will keep trying", "system", t["flat"])
                self.tenant_app_changed(t["id"])
                return
            self.tenants.mark_invited(t["id"])
            self.note(f"The tenant ({t['ref']}) was invited to the phone app", "system", t["flat"])
            self.tenant_app_changed(t["id"])

    def tenant_app_status(self, t: dict) -> dict:
        return self.tenants.status(t, self.today(), bool(self.tenant_url))

    def tenant_app_changed(self, tid: str) -> None:
        """Tells the facilities app a tenancy's phone app status changed (invite sent, phone signed in or out)."""
        t = next((x for x in self.tenancies if x["id"] == tid), None)
        if t:
            self._tell("tenant_app", {"tenancy": tid, "flat": t["flat"], "status": self.tenant_app_status(t)})

    async def resend_invite(self, tid: str, by: str) -> tuple[bool, str]:
        """Facilities send a tenancy's invite again (a new phone, or it went to spam)."""
        t = next((x for x in self.tenancies if x["id"] == tid), None)
        if not t:
            return False, "That tenancy isn't here any more."
        if not t.get("email"):
            return False, "This tenancy has no email. Add one first."
        if not self.tenant_url:
            return False, "The tenants' app hasn't been given its web address yet, so there's nothing to invite them to."
        today = self.today()
        if not date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"]):
            return False, "The tenancy isn't running today. The invite goes when it starts."
        why = self.tenants.may_resend(tid)
        if why:
            return False, why
        why = await self.tenant_email("invite", t["email"], t["flat"])
        if why:
            self.tenants.mark_failed(tid, why)
            self.tenant_app_changed(tid)
            return False, f"It couldn't be sent: {why}. Try again in a few minutes."
        self.tenants.mark_invited(tid, by)
        self.note(f"The tenant ({t['ref']}) was sent the phone app invite again", by, t["flat"])
        self.tenant_app_changed(tid)
        return True, ""

    def sign_out_tenant(self, tid: str, by: str, reason: str) -> tuple[int, str]:
        t = next((x for x in self.tenancies if x["id"] == tid), None)
        if not t:
            return 0, "That tenancy isn't here any more."
        n = self.tenants.sign_out_tenancy(tid)
        self.note(f"{'No phones were' if not n else 'One phone was' if n == 1 else f'{n} phones were'} signed out of the app on the tenancy ({t['ref']}): {reason}", by, t["flat"])
        self.tenant_app_changed(tid)
        return n, ""

    # --- reports (reports.py, docs/reports.md) -------------------------------------------
    async def ask_floor(self, floor: str, question: dict, timeout: float = REPORT_SECONDS) -> dict:
        if not self.floors.get(floor, {}).get("online"):
            return {"ok": False, "error": "its controller isn't answering"}
        qid = uuid.uuid4().hex
        fut = self.loop.create_future()
        self.waiting[qid] = fut
        self.client.publish(f"{self.base}/floor/{floor}/ask", json.dumps({**question, "id": qid}), qos=1)
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            return {"ok": False, "error": "it didn't answer in time"}
        finally:
            self.waiting.pop(qid, None)

    async def floor_figures(self, start: float, end: float, period: str, floors: list[str] | None = None) -> tuple[dict, dict]:
        s = self.settings()
        limits = {"cold": s["alerts"]["too_cold"], "hot": s["reports"]["overheat"], "damp": s["alerts"]["damp_humidity"], "co2": s["reports"]["co2_high"]}
        floors = [f.id for f in self.building.floors] if floors is None else floors
        got = await asyncio.gather(*(self.ask_floor(fl, {"kind": "report", "start": start, "end": end, "period": period, "limits": limits}) for fl in floors))
        answers, errors = {}, {}
        later = set()
        for fl, a in zip(floors, got):
            if a.get("ok"):
                answers[fl] = a["report"]
            else:
                errors[fl] = a.get("error") or "no answer"
                if a.get("later"):
                    later.add(fl)
        self._floors_later = later  # up but just starting, as last asked (summaries.py waits for them)
        return answers, errors

    def scoped(self, floors: set[str] | None):
        """The building, its alert history and log as someone limited to some
        floors may see them (None: everything)."""
        if floors is None:
            return self.building, self.alert_history, self.log
        flats = {f.id for f in self.building.flats if f.floor in floors}
        b = dataclasses.replace(self.building, floors=[f for f in self.building.floors if f.id in floors],
                                flats=[f for f in self.building.flats if f.floor in floors])
        alerts = [a for a in self.alert_history if a.get("flat") in flats or (not a.get("flat") and str(a.get("floor", "")) in floors)]
        log = [e for e in self.log if e.get("flat") in flats]
        return b, alerts, log

    async def report(self, first: date, last: date, compare: bool = True, cache: bool = True,
                     floors: set[str] | None = None) -> dict:
        """The building's report; floors: only those (for someone limited to
        them), so nobody reads figures for floors they can't see."""
        from . import reports

        if floors is not None and floors >= {f.id for f in self.building.floors}:
            floors = None
        building, alerts, log = self.scoped(floors)
        key = (first.isoformat(), last.isoformat(), json.dumps(self.settings_changes, sort_keys=True), tuple(sorted(floors or [])))
        hit = self._reports_cache.get(key)
        if cache and hit and self.clock() - hit[0] < 300:
            return hit[1]
        # The same report asked for again while it's being worked out waits for that one (the security
        # review, 22 December 2026: students' "My use" asked every floor's Home Assistant each time)
        pending = self._reports_pending.get(key) if cache else None
        if pending:
            return await asyncio.shield(pending)
        if cache:
            fut = asyncio.get_running_loop().create_future()
            self._reports_pending[key] = fut
            try:
                out = await self._report(key, building, alerts, log, first, last, compare, cache)
                fut.set_result(out)
                return out
            except BaseException as e:
                fut.set_exception(e)
                fut.exception()  # read, so an unwaited failure isn't reported twice
                raise
            finally:
                self._reports_pending.pop(key, None)
        return await self._report(key, building, alerts, log, first, last, compare, cache)

    async def _report(self, key, building, alerts, log, first, last, compare, cache) -> dict:
        from . import reports

        start, end = reports.local_range(first, last, self.building.timezone)
        end = min(end, self.clock() + 1)
        period = reports.choose_period(start, end)
        async def nothing():
            return {}, {}
        only = [f.id for f in building.floors]
        (answers, errors), (before, _) = await asyncio.gather(
            self.floor_figures(start, end, period, only),
            self.floor_figures(start - (end - start), start, reports.choose_period(start - (end - start), start), only) if compare else nothing())
        previous = None
        if before and len(before) == len(answers):
            prev = reports.compile_report(building, start - (end - start), start, period, before, {}, self.tenancies, [], [], self.settings())
            previous = {"kwh": prev["totals"]["kwh"], "litres": prev["totals"]["litres"], "cost": prev["totals"]["cost_total"]}
        out = reports.compile_report(building, start, end, period, answers, errors, self.tenancies,
                                     alerts, log, self.settings(), previous)
        out["later"] = sorted(set(errors) & getattr(self, "_floors_later", set()))
        if not errors and cache:
            now = self.clock()
            self._reports_cache = {k: v for k, v in self._reports_cache.items() if now - v[0] < 300 and k[2] == key[2]}
            self._reports_cache[key] = (now, out)
            while len(self._reports_cache) > 12:
                self._reports_cache.pop(next(iter(self._reports_cache)))
        return out

    def clear_history(self, jobs: bool, alerts: bool, by: str) -> dict:
        """Luxeia only, for commissioning (the owner, 22 December 2026: false reports fill these up):
        every job (with its photos) and/or the alerts' history, snoozes and mutes. Alerts still true
        now come back from the floors at once; nothing about the flats themselves changes."""
        out = {"jobs": 0, "alerts": 0}
        if jobs:
            out["jobs"] = len(self.jobs.jobs)
            for j in self.jobs.jobs:
                shutil.rmtree(self.folder / "photos" / j["id"], ignore_errors=True)
            self.jobs.jobs = []
            self.jobs.save()
            self._tell("jobs_cleared", {})
        if alerts:
            out["alerts"] = len(self.alert_history)
            self.alert_history = []
            self._open_alerts = {}
            self._write("alert_history.json", self.alert_history)
            self.quiet = {"snoozes": {}, "mutes": []}
            self._write("quiet.json", self.quiet)
        what = " and ".join(x for x, on in (("every job", jobs), ("the alerts' history", alerts)) if on)
        self.note(f"Cleared {what} (commissioning): {out['jobs']} job(s), {out['alerts']} alert record(s)", by)
        return out

    def track_alerts(self, alerts: list[dict]) -> None:
        """Notes each alert's start, "I'm on it" and end, for reports."""
        now = self.clock()
        changed = False
        keys = set()
        for a in alerts:
            k = a["key"]
            keys.add(k)
            rec = self._open_alerts.get(k)
            if not rec:
                rec = {"key": k, "id": a["id"], "level": a.get("level", ""), "flat": a.get("flat", ""), "floor": a.get("floor", ""),
                       "text": a.get("text", ""), "raised": a.get("since") or now}
                self.alert_history.append(rec)
                self._open_alerts[k] = rec
                changed = True
                # Every alert's start and end in the log too (the owner, 22 December 2026: everything
                # logged), once the floors have had a moment to report after the site starts
                if now - self._started > 120:
                    self.note(f"Alert: {a.get('text', '')}", "system", a.get("flat", ""))
            if a.get("on_it") and not rec.get("acked"):
                rec["acked"], rec["acked_by"] = now, a["on_it"]
                changed = True
        for k in list(self._open_alerts):
            if k not in keys:
                gone = self._open_alerts.pop(k)
                gone["resolved"] = now
                changed = True
                if now - self._started > 120:
                    self.note(f"Alert cleared: {gone.get('text', '')}", "system", gone.get("flat", ""))
        if changed:
            del self.alert_history[:-ALERT_HISTORY_KEEP]
            self._write("alert_history.json", self.alert_history)

    # --- tenancies and occupancy ---------------------------------------------------
    def today(self) -> date:
        return datetime.fromtimestamp(self.clock(), ZoneInfo(self.building.timezone)).date()

    def start_of_today(self) -> float:
        d = self.today()
        return datetime(d.year, d.month, d.day, tzinfo=ZoneInfo(self.building.timezone)).timestamp()

    def occupancy(self) -> dict[str, bool]:
        return tn.occupancy(self.tenancies, self.flat_ids, self.today())

    def publish_occupancy(self, force: bool = False) -> None:
        occ = self.occupancy()
        if force or occ != self._occupancy_sent:
            self._occupancy_sent = occ
            self.client.publish(f"{self.base}/site/occupancy", json.dumps(occ, sort_keys=True), qos=1, retain=True)
            self._tell("occupancy", occ)
        self.publish_welcome(force)

    def publish_welcome(self, force: bool = False) -> None:
        """Each floor's flats' tenancies begun lately (screens.welcome_days), for the screen's move-in welcome: the tenancy (so a
        new one is welcomed once) and the tenant's first name where facilities gave one. Each floor
        gets only its own flats' (site/welcome/<floor>), never another floor's names."""
        today = self.today()
        # Only a tenancy just begun is welcomed: one already running when this arrived (or for months) isn't
        days = int((self.settings().get("screens") or {}).get("welcome_days", 14))
        by_floor: dict[str, dict] = {f.id: {} for f in self.building.floors}
        for t in self.tenancies:
            start = date.fromisoformat(t["start"])
            if t["flat"] in self.flat_ids and start <= today <= date.fromisoformat(t["end"]) and (today - start).days <= days:
                fl = self.building.flat(t["flat"]).floor
                by_floor.setdefault(fl, {})[t["flat"]] = {"t": t["id"], "name": t.get("first_name") or ""}
        sent = getattr(self, "_welcome_sent", {})
        for fl, data in by_floor.items():
            if force or sent.get(fl) != data:
                self.client.publish(f"{self.base}/site/welcome/{fl}", json.dumps(data, sort_keys=True), qos=1, retain=True)
                sent[fl] = data
        self._welcome_sent = sent

    def save_tenancy(self, t: dict, by: str) -> tuple[dict | None, str]:
        clean, error = tn.check(t, self.flat_ids, self.tenancies)
        if error:
            return None, error
        existing = next((x for x in self.tenancies if x["id"] == clean["id"]), None)
        if existing:
            existing.update(clean)
            self.note(f"Tenancy {clean['ref']} changed: {clean['start']} to {clean['end']}", by, clean["flat"])
        else:
            self.tenancies.append(clean)
            self.note(f"Tenancy {clean['ref']} added: {clean['start']} to {clean['end']}", by, clean["flat"])
        self._write("tenancies.json", self.tenancies)
        self.publish_occupancy()
        return clean, ""

    def remove_tenancy(self, tid: str, by: str) -> bool:
        t = next((x for x in self.tenancies if x["id"] == tid), None)
        if not t:
            return False
        self.tenancies.remove(t)
        self._write("tenancies.json", self.tenancies)
        self.note(f"Tenancy {t['ref']} removed", by, t["flat"])
        self.publish_occupancy()
        return True

    def import_tenancies(self, rows: list[dict], by: str) -> int:
        """Rows already checked (tn.check_import, result "add"): saved together, one log line each."""
        added = 0
        for r in rows:
            clean, error = tn.check(r, self.flat_ids, self.tenancies)
            if error:
                continue
            self.tenancies.append(clean)
            self.note(f"Tenancy {clean['ref']} added from a spreadsheet: {clean['start']} to {clean['end']}", by, clean["flat"])
            added += 1
        if added:
            self._write("tenancies.json", self.tenancies)
            self.publish_occupancy()
        return added

    def move_out(self, flats: list[str], on: date, by: str, reason: str, people: dict) -> tuple[list[dict], list[str]]:
        """Several flats empty from `on`: tenancies ended, so each flat goes to its empty-flat
        settings and its tenant's key stops (the floors do that when the flat goes empty), and a
        deep-clean job each if the building wants one. (done [{flat, ref, what, job}], problems)."""
        from datetime import timedelta

        done, problems = [], []
        for fid in flats:
            what, t, error = tn.move_out(self.tenancies, fid, on)
            if error:
                problems.append(error)
                continue
            if what == "removed":
                self.tenancies.remove(t)
                self.note(f"Moved out ({on.isoformat()}): tenancy {t['ref']} removed, as it began that day. {reason}", by, fid)
            else:
                t["end"] = (on - timedelta(days=1)).isoformat()
                self.note(f"Moved out ({on.isoformat()}): tenancy {t['ref']} now ends {t['end']}. {reason}", by, fid)
            item = {"flat": fid, "ref": t["ref"], "what": what, "job": ""}
            tv = self.turnover
            if tv["clean_job"]:
                due = on + timedelta(days=int(tv["clean_days"]))
                job, _ = self.jobs.create({"title": f"{tv['clean_title']}: flat {fid}", "detail": f"Moved out on {on.isoformat()}. {tv['clean_detail']}",
                                           "where": f"flat:{fid}", "priority": tv["clean_priority"], "due": due.isoformat(), "source": "turnover"},
                                          by, self.flat_ids, set(self.floors), people, moved_out=t["id"])
                if job:
                    item["job"] = job["id"]
                    self.note(f"Raised {job['id']}: {job['title']}", by, fid, job=job["id"])
                    self.tell_job(job)
            done.append(item)
        if done:
            self._write("tenancies.json", self.tenancies)
            self.publish_occupancy()
        return done, problems

    def save_turnover(self, data: dict, by: str) -> str:
        new = dict(self.turnover)
        if "clean_job" in data:
            new["clean_job"] = bool(data["clean_job"])
        for k, n in (("clean_title", 100), ("clean_detail", 1000)):
            if k in data:
                v = " ".join(str(data[k] or "").split())[:n]
                if k == "clean_title" and not v:
                    return "Say what the move-out job is."
                new[k] = v
        if "clean_priority" in data:
            if data["clean_priority"] not in ("P1", "P2", "P3", "P4"):
                return "Choose how urgent it is."
            new["clean_priority"] = data["clean_priority"]
        if "clean_days" in data:
            try:
                d = int(data["clean_days"])
            except (TypeError, ValueError):
                return "Give the days as a number."
            if not 0 <= d <= 60:
                return "Due between the same day and 60 days after."
            new["clean_days"] = d
        if new != self.turnover:
            self.turnover = new
            self._write("turnover.json", {k: v for k, v in new.items() if TURNOVER_DEFAULTS.get(k) != v})
            self.note("Move-out settings changed", by)
        return ""

    # --- messages to tenants' screens (messages.py, docs/messages.md) -------------------
    def publish_messages(self) -> None:
        self.client.publish(f"{self.base}/site/messages", json.dumps({"messages": self.messages.live()}, sort_keys=True), qos=1, retain=True)

    # --- settings ------------------------------------------------------------------
    def settings(self) -> dict:
        merged, _ = site_settings.apply(self.default_settings, self.settings_changes)
        return merged

    def publish_settings(self) -> None:
        self.client.publish(f"{self.base}/site/settings", json.dumps({"changes": self.settings_changes, "app": self.tenant_url}, sort_keys=True),
                            qos=1, retain=True)

    def save_settings(self, values: dict, by: str) -> list[str]:
        """values: {path: value} for any settings; checked together, then sent to every floor."""
        before = self.settings()
        wanted = {**{s["path"]: site_settings.get(before, s["path"]) for s in site_settings.SCHEMA}, **(values or {})}
        after, problems = site_settings.apply(self.default_settings, wanted)
        if problems:
            return problems
        self.settings_changes = site_settings.changed(self.default_settings, after)
        self._write("settings.json", self.settings_changes)
        for line in site_settings.describe(before, after):
            self.note(f"Setting changed: {line}", by)
        self.publish_settings()
        self._tell("settings", after)
        return []

    # --- phone alerts ----------------------------------------------------------------
    def save_notify(self, rules: dict | None, options: dict | None, by: str) -> str:
        if rules is not None:
            # What isn't sent keeps its value (an older page knows nothing of escalation, and mustn't switch it off)
            rules = {k: {**self.notifier.rules.get(k, {}), **v} if isinstance(v, dict) else v for k, v in rules.items()}
            clean, error = check_rules(rules)
            if error:
                return error
            before = self.notifier.rules
            for k, r in clean.items():
                if before.get(k) != r:
                    said = ["sent" if r["send"] else "not sent"]
                    if r["send"] and r["critical"]:
                        said.append("breaking through silent mode")
                    if r["send"] and r["delay"]:
                        said.append(f"after {r['delay']} min")
                    if r["send"] and r["repeat"]:
                        said.append(f"reminders every {r['repeat']} min")
                    self.note(f"Phone alerts for “{ALERT_NAMES[k]}”: {', '.join(said)}", by)
                    self.notifier.rules[k] = r
        if options is not None:
            if options.get("when_resolved", "tell") not in ("tell", "remove", "nothing"):
                return "Choose what happens when an alert is resolved."
            self.notifier.options.update({k: options[k] for k in ("tell_others_when_on_it", "when_resolved", "app_url") if k in options})
            self.note("Phone alert options changed", by)
        self._write("notify.json", {"rules": self.notifier.rules, "options": self.notifier.options})
        return ""

    def phone_list(self) -> dict:
        return dict(self.phones.phones) if self.phones else {}

    async def send_actions(self, actions: list[dict]) -> None:
        for a in [x for x in actions if x.get("kind")]:
            try:
                await self.escalation_step(a)
            except Exception:
                log.exception("an escalation step failed")
        actions = [x for x in actions if not x.get("kind")]
        if self.texts.active:
            actions = []  # texts take the place of the app's notifications (texts.py)
        if not actions or not self.phones or not self.phones.connected:
            return
        names = self.phone_list()
        firsts: dict[str, list[str]] = {}
        for a in actions:
            error = await self.phones.send(a["phone"], payload(a, self.notifier.options.get("app_url", "")))
            if not error and not a.get("clear") and a.get("actions"):
                firsts.setdefault(a["title"], []).append(names.get(a["phone"], a["phone"]))
        for title, who in firsts.items():
            self.note(f"Phone alert sent to {', '.join(who)}: {title}", "system")
        if firsts:
            self._tell("alerts", self.notifier.view())  # the Alerts page's "Who's been told"

    # --- escalation, snoozing and muting (docs/alarms.md) --------------------------------
    async def escalation_step(self, step: dict) -> None:
        a = step["alert"]
        title = title_of(a)
        if step["kind"] == "escalated":
            self.note(f"Nobody said they were on it after {step['minutes']} min, so more phones were told: {title}", "the site controller", a.get("flat", ""))
        elif step["kind"] == "luxeia":
            error = await self.tell_luxeia(a, step["since"], step["minutes"])
            self.note(f"Nobody said they were on it after {step['minutes']} min, so Luxeia was told: {title}" if not error
                      else f"Luxeia couldn't be told about “{title}”: {error}", "the site controller", a.get("flat", ""))
        elif step["kind"] == "auto" and (self.flats.get(a.get("flat", "")) or {}).get("maintenance"):
            self.note(f"Nobody responded in {step['minutes']} min, but the flat is in maintenance mode, so the site controller left it as it is: {title}",
                      "the site controller", a["flat"])
        elif step["kind"] == "auto":
            body, done = AUTO_ACTIONS[a["id"]]
            body = {k: v for k, v in body.items() if k != "command"}
            result = await self.command(a["flat"], AUTO_ACTIONS[a["id"]][0]["command"], body, "the site controller")
            self.note(f"Nobody responded in {step['minutes']} min, so the site controller {done}: {title}" if result.get("ok")
                      else f"The site controller tried to act on “{title}” but couldn't: {result.get('error', 'no answer')}", "the site controller", a["flat"])
        self._tell("alerts", self.notifier.view())

    # --- text alerts (texts.py), through Luxeia's update server -------------------------------
    async def send_text(self, to: str, text: str, key: str) -> str:
        """'' or why not."""
        import aiohttp

        w = self.watched
        if not w:
            return "this building isn't set up with Luxeia's update server"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                hkey = await w.key(http)
                if not hkey:
                    return "this building hasn't finished setting up with Luxeia's update server"
                async with http.post(f"{w.server}/v1/building-sms", json={"to": to, "text": text, "key": key},
                                     headers={**w._ua(), "Authorization": f"Bearer {hkey}"}) as r:
                    if r.status == 200:
                        self.texts.available = True
                        return ""
                    try:
                        why = (await r.json()).get("error", "")
                    except Exception:  # noqa: BLE001
                        why = ""
                    if r.status == 503:
                        self.texts.available = False
                    return why or f"the update server answered {r.status}"
        except Exception as e:  # noqa: BLE001
            return f"the update server couldn't be reached ({type(e).__name__})"

    def _mobiles(self) -> dict[str, str]:
        if not self.staff:
            return {}
        # Each person may turn their own text alerts off (their account page)
        return {e: p["mobile"] for e, p in self.staff.people.items() if p.get("mobile") and p.get("status", "active") == "active"
                and p.get("texts", True)}

    async def send_texts(self) -> None:
        from .texts import words

        if not self.texts.config["on"] or (self.texts.failing and self.clock() < self._texts_retry):
            return
        names = {e: p.get("name", e) for e, p in (self.staff.people.items() if self.staff else [])}
        for t in self.texts.due(self.notifier, self._mobiles(), self.building.timezone):
            error = await self.send_text(t["to"], words(t["alert"], self.building.name, self.notifier.options.get("app_url", "")), t["key"])
            if error:
                first = not self.texts.failing
                self.texts.failing = error
                self._texts_retry = self.clock() + 120
                if first:
                    self.note(f"Texts couldn't be sent ({error}), so the Home Assistant app's notifications are used until they can", "the site controller")
                # The app's notifications for it go again, and Luxeia is told once
                st = self.notifier.active.get(t["alert_key"])
                if st:
                    st["sent"] = {}
                if t["alert_key"] not in self.texts.told_luxeia:
                    self.texts.told_luxeia.add(t["alert_key"])
                    a = dict(t["alert"])
                    a["text"] = f"{a.get('text', '')} (texts to facilities couldn't be sent: {error})"
                    age = int((self.clock() - (st or {}).get("raised", self.clock())) // 60)
                    await self.tell_luxeia(a, (st or {}).get("since", self.clock()), age)
                self._tell("texts", self.texts.view(self.staff.list() if self.staff else []))
                return
            if self.texts.failing:
                self.texts.failing = ""
                self.note("Texts are going again", "the site controller")
            self.texts.mark_sent(t)
            self.note(f"Text sent to {names.get(t['email'], t['email'])}: {t['alert'].get('text', '')}", "system", t["alert"].get("flat", ""))

    async def text_replies(self) -> None:
        """Replies of ON IT, collected from the update server every 30 seconds while texts are on."""
        import aiohttp

        w = self.watched
        if not self.texts.config["on"] or not w or self.clock() - self._replies_at < 30:
            return
        self._replies_at = self.clock()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                hkey = await w.key(http)
                if not hkey:
                    return
                async with http.get(f"{w.server}/v1/building-sms-replies", headers={**w._ua(), "Authorization": f"Bearer {hkey}"}) as r:
                    if r.status != 200:
                        return
                    data = await r.json()
        except Exception:  # noqa: BLE001
            return
        self.texts.available = bool(data.get("texts", True))
        by_mobile = {m: e for e, m in self._mobiles().items()}
        for reply in data.get("replies") or []:
            open_keys = {k for k, st in self.notifier.active.items() if not st.get("on_it")}
            key = self.texts.latest_for(reply.get("from", ""), open_keys)
            email = by_mobile.get(reply.get("from", ""))
            if key and email:
                await self.on_it(key, self.staff.people[email].get("name", email), by_text=True)

    async def tell_luxeia(self, alert: dict, since: float, minutes: int) -> str:
        """'' or why not. Through Luxeia's update server, which emails Luxeia at once."""
        import aiohttp

        w = self.watched
        if not w:
            return "this building isn't set up with Luxeia's update server"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                key = await w.key(http)
                if not key:
                    return "this building hasn't finished setting up with Luxeia's update server"
                body = {"key": key_of(alert), "since": since, "minutes": minutes, "level": alert.get("level", ""), "flat": alert.get("flat", ""),
                        "floor": alert.get("floor", ""), "text": alert.get("text", ""), "do": alert.get("do", ""), "name": ALERT_NAMES.get(alert["id"], "")}
                async with http.post(f"{w.server}/v1/building-alert", json=body, headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
                    return "" if r.status == 200 else f"the update server answered {r.status}"
        except Exception as e:  # noqa: BLE001
            return f"the update server couldn't be reached ({type(e).__name__})"

    async def ask_support(self, req: dict) -> str:
        """'' or why not. A request for Luxeia's help, through the update server, which emails
        Luxeia's support address (a Zoho Desk ticket), replying to the person who asked."""
        import aiohttp

        w = self.watched
        if not w:
            return "this building isn't set up with Luxeia's update server"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                key = await w.key(http)
                if not key:
                    return "this building hasn't finished setting up with Luxeia's update server"
                body = {k: req.get(k, "") for k in ("id", "subject", "detail", "kind", "urgency", "flat", "name", "email")}
                body["building_name"] = self.building.name
                async with http.post(f"{w.server}/v1/building-support", json=body, headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
                    return "" if r.status == 200 else f"the update server answered {r.status}"
        except Exception as e:  # noqa: BLE001
            return f"the update server couldn't be reached ({type(e).__name__})"

    async def retry_support(self) -> None:
        """Requests that couldn't go (no internet, say) are sent again every 10 minutes, for a day."""
        now = self.clock()
        for r in self.support:
            if r["status"] == "waiting" and now - r["at"] < 86400 and now - r.get("tried", r["at"]) >= 600:
                r["tried"] = now
                why = await self.ask_support(r)
                r.update({"status": "sent" if not why else "waiting", "why": why, "sent": now if not why else 0})
                if not why:
                    self.note(f"Request for Luxeia's help {r['id']} sent: {r['subject']}", "system", r["flat"])
                self.save_support()

    def save_support(self) -> None:
        self._write("support.json", self.support[-500:])

    NO_MUTE = {"leak", "water_off", "floor_offline", "valve_offline", "flood_unplugged", "leak_guard", "water_running"}
    NO_LONG_SNOOZE = 4  # hours, for a red alert

    def _end_of(self, day: str) -> float:
        d = date.fromisoformat(day)
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=ZoneInfo(self.building.timezone)).timestamp()

    def _save_quiet(self) -> None:
        self._write("quiet.json", self.quiet)

    def mark_quiet(self, alerts: list[dict]) -> None:
        """Marks snoozed and muted alerts (they still show, apart), and lets go of ended ones."""
        now = self.clock()
        changed = False
        for k, sn in list(self.quiet["snoozes"].items()):
            if sn["until"] <= now:
                self.quiet["snoozes"].pop(k)
                changed = True
        for m in list(self.quiet["mutes"]):
            if self._end_of(m["until"]) <= now:
                self.quiet["mutes"].remove(m)
                self.note(f"No longer muted: {ALERT_NAMES.get(m['kind'], m['kind'])}", "the site controller", m["flat"])
                changed = True
        if changed:
            self._save_quiet()
        for a in alerts:
            sn = self.quiet["snoozes"].get(a["key"])
            mute = next((m for m in self.quiet["mutes"] if m["flat"] == a.get("flat") and m["kind"] == a["id"]), None)
            if mute:
                a["quiet"], a["muted"] = "muted", mute
            elif sn and sn.get("since") in (None, a.get("since")):
                a["quiet"], a["snoozed"] = "snoozed", sn

    def snooze(self, key: str, hours: float, reason: str, by: str) -> str:
        alert = self.alert(key)
        if not alert:
            return "That alert has already cleared."
        reason = " ".join(str(reason or "").split())[:200]
        if not reason:
            return "Say why, for the log."
        try:
            hours = float(hours)
        except (TypeError, ValueError):
            return "Choose how long."
        most = self.NO_LONG_SNOOZE if alert["level"] == "red" else 24
        if not 0.25 <= hours <= most:
            return f"{'An urgent alert can be snoozed for up to 4 hours' if alert['level'] == 'red' else 'Snooze for between 15 minutes and a day'}."
        self.quiet["snoozes"][key] = {"until": self.clock() + hours * 3600, "by": by, "reason": reason, "since": alert.get("since")}
        self._save_quiet()
        self.note(f"Snoozed for {hours:g} hour{'s' if hours != 1 else ''}: {title_of(alert)} · “{reason}”", by, alert.get("flat", ""))
        self._tell("alerts", self.notifier.view())
        return ""

    def wake(self, key: str, by: str) -> bool:
        sn = self.quiet["snoozes"].pop(key, None)
        if not sn:
            return False
        self._save_quiet()
        alert = self.alert(key)
        self.note(f"No longer snoozed: {title_of(alert) if alert else key}", by, (alert or {}).get("flat", ""))
        self._tell("alerts", self.notifier.view())
        return True

    def mute(self, flat: str, kind: str, until: str, reason: str, by: str) -> str:
        if flat not in self.flat_ids:
            return "Choose a flat in this building."
        if kind not in ALERT_NAMES or kind in self.NO_MUTE:
            return "That alert can't be muted: it always needs someone. Snooze it for a while instead."
        reason = " ".join(str(reason or "").split())[:200]
        if not reason:
            return "Say why, for the log."
        try:
            day = date.fromisoformat(str(until))
        except ValueError:
            return "Choose the date it's muted until."
        if not self.today() <= day <= self.today().fromordinal(self.today().toordinal() + 90):
            return "Mute it for up to 90 days, starting today."
        self.quiet["mutes"] = [m for m in self.quiet["mutes"] if not (m["flat"] == flat and m["kind"] == kind)]
        self.quiet["mutes"].append({"id": uuid.uuid4().hex[:10], "flat": flat, "kind": kind, "until": day.isoformat(), "by": by, "reason": reason})
        self._save_quiet()
        self.note(f"Muted until {day.day} {day.strftime('%b')}: {ALERT_NAMES[kind]} · “{reason}”", by, flat)
        self._tell("alerts", self.notifier.view())
        return ""

    def unmute(self, mid: str, by: str) -> bool:
        m = next((x for x in self.quiet["mutes"] if x["id"] == mid), None)
        if not m:
            return False
        self.quiet["mutes"].remove(m)
        self._save_quiet()
        self.note(f"No longer muted: {ALERT_NAMES.get(m['kind'], m['kind'])}", by, m["flat"])
        self._tell("alerts", self.notifier.view())
        return True

    def alert(self, key: str) -> dict | None:
        return next((a for a in self.snapshot()["alerts"] if a["key"] == key), None)

    async def on_it(self, key: str, who: str, by_text: bool = False) -> bool:
        """False if there's no such alert (it's cleared)."""
        st = self.notifier.active.get(key)
        if st and st["on_it"]:
            return True
        alert = (st or {}).get("alert") or self.alert(key)
        if not alert:
            return False
        actions = self.notifier.on_it(key, who, list(self.phone_list()), alert)
        st = self.notifier.active[key]
        self.note(f"{who} is dealing with it{' (replied ON IT to a text)' if by_text else ''}: {title_of(st['alert'])}", who, st["alert"].get("flat", ""))
        self._tell("alerts", self.notifier.view())
        await self.send_actions(actions)
        # Everyone else who was texted about it hears who has it
        if self.texts.active and self.notifier.options.get("tell_others_when_on_it", True):
            mine = next((m for e, m in self._mobiles().items() if (self.staff.people[e].get("name") == who)), "")
            for number, sent in list(self.texts.texted.items()):
                if number != mine and any(k == key for k, _ in sent):
                    await self.send_text(number, f"Luxeia · {self.building.name}: {who} is dealing with it: {title_of(st['alert'])}."[:320],
                                         f"{key}:{int(st['since'])}:on-it:{number}")
        return True

    # --- jobs (jobs.py) ------------------------------------------------------------------
    def tell_job(self, job: dict) -> None:
        self._tell("job", job)
        self.push_report(job)

    def auto_jobs(self, alerts: list[dict]) -> None:
        new, cleared = self.jobs.auto(alerts, self.clock())
        for job in new:
            self.note(f"Raised {job['id']} by itself: {job['title']}", "system", job["flat"], job=job["id"])
            self.tell_job(job)
        for job in cleared:
            self.tell_job(job)

    async def alert_loop(self) -> None:
        while True:
            try:
                alerts = self.snapshot()["alerts"]
                self.push_messages()
                if self.flatlog.dirty and self.clock() - self.flatlog.saved >= 600:
                    self.flatlog.save()
                self.track_alerts(alerts)
                self.auto_jobs(alerts)
                await self.send_actions(self.notifier.step(alerts, list(self.phone_list()) if self.phones and self.phones.connected else [], self.clock()))
                await self.send_texts()
                await self.text_replies()
            except Exception:
                log.exception("phone alerts failed")
            await asyncio.sleep(ALERT_SECONDS)

    def maintenance_step(self) -> None:
        """Checks coming due raise their jobs; flats to flush raise theirs, which close themselves once water is drawn."""
        new, closed = self.maintenance.step(self.jobs, self.flats, self.clock())
        for job in new:
            self.note(f"Raised {job['id']} by itself: {job['title']}", "system", job["flat"], job=job["id"])
            self.tell_job(job)
        for job, why in closed:
            self.note(f"{job['id']} done by itself: {why}", "system", job["flat"], job=job["id"])
            self.tell_job(job)

    async def check_tenant_app(self) -> str:
        """Opens the tenants' app at its address on the internet, as a tenant's phone would:
        "ok", "unset" (no address yet), "unreachable" (nothing answers there: the tunnel's down or
        missing) or "elsewhere" (something answers, but not this building's app)."""
        import aiohttp

        if not self.tenant_url:
            self.tenant_check = "unset"
            return self.tenant_check
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
                async with http.get(f"{self.tenant_url}/api/here", headers={"User-Agent": "LuxeiaBuilding-check"}) as r:
                    body = await r.json(content_type=None) if r.status == 200 else {}
            self.tenant_check = "ok" if isinstance(body, dict) and body.get("here") == self.tenant_word else "elsewhere"
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            self.tenant_check = "unreachable"
        return self.tenant_check

    async def tenant_app_loop(self) -> None:
        first = True
        while True:
            await asyncio.sleep(float(os.environ.get("LUXEIA_TENANT_CHECK_FIRST", "20")) if first else 600)
            first = False
            was = self.tenant_check
            now = await self.check_tenant_app()
            if now != was:  # said once each time it changes
                (log.info if now == "ok" else log.warning)("The tenants' app at %s: %s", self.tenant_url or "(no address)", TENANT_CHECK_WORDS[now])

    async def unheard_loop(self) -> None:
        """A flat its floor has but this hasn't heard from (its state sent before the site bus let
        it through, when the flat was new): the floor is asked to send its flats again."""
        asked: dict[str, float] = {}
        while True:
            await asyncio.sleep(float(os.environ.get("LUXEIA_UNHEARD_EVERY", "15")))
            now = time.monotonic()
            for fl in self.building.floors:
                if not self.floors.get(fl.id, {}).get("online") or now - asked.get(fl.id, -1e9) < 30:
                    continue
                if any(f.id not in self.flats for f in self.building.flats_on(fl.id)):
                    asked[fl.id] = now
                    if self.broker:  # in case Mosquitto missed the access list that lets them through
                        self.broker.reload()
                        await asyncio.sleep(1)
                    self.client.publish(f"{self.base}/floor/{fl.id}/ask", json.dumps({"kind": "republish"}), qos=1)

    async def run(self) -> None:
        asyncio.create_task(self.alert_loop())
        asyncio.create_task(self.unheard_loop())
        asyncio.create_task(self.tenant_app_loop())
        while True:
            await asyncio.sleep(float(os.environ.get("LUXEIA_MAINTENANCE_EVERY", "60")))
            try:
                self.power.tick({x.id for f in self.building.floors if self.floors.get(f.id, {}).get("online") for x in self.building.flats_on(f.id)})
            except Exception:
                log.exception("live power failed")
            try:
                self.maintenance_step()
            except Exception:
                log.exception("maintenance failed")
            await self.retry_support()
            try:
                await self.invite_tenants()
            except Exception:
                log.exception("inviting tenants failed")
            self.publish_occupancy()  # a tenancy starting or ending today
            if tn.forget_old_emails(self.tenancies, self.today()):
                self._write("tenancies.json", self.tenancies)

    # --- the building, as the facilities app sees it ---------------------------------
    def floor_joined(self, floor: str) -> bool:
        """Whether a floor has ever joined this site bus (always, on a bus someone else runs)."""
        return not self.broker or bool(self.broker.joined(floor))

    def snapshot(self) -> dict:
        alerts = []
        for fid, st in self.flats.items():
            for a in st.get("alerts", []):
                alerts.append({**a, "flat": fid, "floor": self.building.flat(fid).floor})
        for fl, s in self.floors.items():
            if s.get("online") and s.get("screen_page") in ("restart", "failing"):
                # The page the flats' Wall Displays open, in the floor's Home Assistant (luxeia_floor/screen_page.py)
                alerts.append({"id": "screen_page", "level": "amber", "flat": "", "floor": fl, "since": 0,
                               "text": f"Floor {fl}'s screens can't open yet",
                               "do": (f"Restart floor {fl}'s Home Assistant once (on its NUC: Settings › System › Restart). "
                                      "Its flats keep running. Home Assistant then serves the page the screens open."
                                      if s["screen_page"] == "restart" else
                                      f"Floor {fl}'s controller couldn't put the screens' page in its Home Assistant. "
                                      "Check the Luxeia building controller add-on's log on that NUC.")})
            si = s.get("sign_in") or {}
            if s.get("online") and si.get("state") in ("hand", "failing"):
                # Home Assistant's sign-in blocking (luxeia_floor/signin.py) couldn't be set by itself:
                # Luxeia's job, said calmly. Waiting for the night, or restarting to try it, isn't said
                alerts.append({"id": "sign_in_setup", "level": "amber", "flat": "", "floor": fl, "since": 0,
                               "text": f"Floor {fl}'s Home Assistant isn't blocking repeated wrong sign-ins",
                               "do": f"Luxeia: {si.get('why') or 'its web server settings need looking at'}. Nothing else is affected."})
            for b in si.get("blocked") or [] if s.get("online") else []:
                if not b.get("flat"):
                    # A flat's screen is said on the flat; anything else on the floor
                    alerts.append({"id": "sign_in_blocked", "level": "amber", "flat": "", "floor": fl, "since": 0, "address": b.get("address", ""),
                                   "text": f"{b.get('address')} was blocked from floor {fl}'s Home Assistant",
                                   "do": "After too many wrong sign-ins from it. If it's someone's laptop on the building network (an engineer's), "
                                         f"press Let it back in: floor {fl}'s Home Assistant restarts (about a minute; the flats keep running). "
                                         "If nobody knows whose it is, leave it blocked and tell Luxeia."})
            if not s.get("online") and not self.floor_joined(fl):
                # Being set up: never joined this site bus. Said calmly, with what to do, and no phone alert
                alerts.append({"id": "floor_joining", "level": "amber", "flat": "", "floor": fl, "since": 0,
                               "text": f"Floor {fl} hasn't joined the building yet",
                               "do": "On that floor's NUC, install the Luxeia building controller add-on and type its set-up code "
                                     "(on Luxeia's admin page, Buildings). It joins by itself within a few minutes."})
            elif not s.get("online") and self.guard and self.guard.level >= 3:
                # Isolated on purpose (lockdown.py): said calmly, with no phone alert
                alerts.append({"id": "floor_isolated", "level": "amber", "flat": "", "floor": fl, "since": 0,
                               "text": f"Floor {fl} is isolated: it runs its flats on its own",
                               "do": "The building is in Isolate. Its flats keep their heating, lights and leak protection; Luxeia ends it."})
            elif not s.get("online"):
                alerts.append({"id": "floor_offline", "level": "red", "flat": "", "floor": fl, "since": s.get("at") or 0,
                               "text": f"Floor {fl}'s controller isn't answering",
                               "do": "Check the floor's NUC has power and network. Its flats keep running as they were."})
        # The building's own (not from a flat or a floor's status): also sent apart, as the app rebuilds the rest
        extra = []
        for fid, floors in self.flat_clashes.items():
            extra.append({"id": "flat_clash", "level": "amber", "flat": fid, "floor": floors[-1], "since": 0,
                           "text": f"Flat {fid} is an area in floor {floors[0]}'s and floor {floors[1]}'s Home Assistant",
                           "do": f"Remove it from the wrong floor's areas in Home Assistant. Floor {floors[0]} runs it until then."})
        for fl, found in self.found.items():
            problems = (found or {}).get("problems") or []
            if problems and fl in self.floors:
                extra.append({"id": "areas", "level": "amber", "flat": "", "floor": fl, "since": 0,
                               "text": f"Floor {fl}'s Home Assistant areas need a look",
                               "do": " ".join(problems[:3]) + (f" (and {len(problems) - 3} more)" if len(problems) > 3 else "")})
        if site_settings.get(self.building.settings, "flats.floor_in_number") != "off":
            for fl, found in self.found.items():
                if fl not in self.floors:
                    continue
                bad = [f for f in (found or {}).get("flats") or [] if not names_floor(str(f.get("id") or ""), fl)]
                if bad:
                    names = [f"'{f.get('area') or f.get('id')}'" for f in bad]
                    shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
                    extra.append({"id": "flat_numbers", "level": "amber", "flat": "", "floor": fl, "since": 0,
                                  "text": f"Floor {fl}'s flat numbers don't say the floor",
                                  "do": f"Rename {shown} in floor {fl}'s Home Assistant areas with the floor and flat, "
                                        f"like 'Flat {fl}.01', so another floor's can't clash with them. If the building "
                                        "numbers its flats another way, switch this check off in Settings › Flats."})
        if self.guard:
            extra += self.guard.alerts()
        alerts += extra
        alerts.sort(key=lambda a: (a["level"] != "red", a.get("since") or 0))
        on_it = {k: st["on_it"] for k, st in self.notifier.active.items() if st["on_it"]}
        for a in alerts:
            a["key"] = key_of(a)
            if a["key"] in on_it:
                a["on_it"] = on_it[a["key"]]
            st = self.notifier.active.get(a["key"])
            for f in ("escalated", "luxeia", "auto"):
                if st and st.get(f):
                    a[f] = st[f]
            a["plan"] = self.notifier.plan(a["key"], a)
        self.mark_quiet(alerts)
        return {
            "building": {"name": self.building.name, "key": self.building.key, "timezone": self.building.timezone},
            "floors": [{"id": f.id, "flats": [x.id for x in self.building.flats_on(f.id)], **self.floors[f.id], "joined": self.floor_joined(f.id),
                        **({"areas": {k: (self.found[f.id] or {}).get(k) or [] for k in ("ignored", "problems")}} if f.id in self.found else {})}
                       for f in self.building.floors],
            "flats": self.flats,
            "alerts": alerts,
            "extra_alerts": [a for a in alerts if a["id"] in ("flat_clash", "areas", "tripwire")],
            "lockdown": self.guard.view() if self.guard else {"level": 0, "name": "Normal"},
            "occupancy": self.occupancy(),
            "bus": self.bus_ok,
            "phones": {"connected": bool(self.phones and self.phones.connected), "list": self.phone_list()},
            "now": self.clock(),
        }

    def now_status(self) -> dict:
        """How the building is right now, in counts (for the operator's view, through the health report)."""
        snap = self.snapshot()
        alerts = snap["alerts"]
        occ = snap["occupancy"]
        return {
            "red": sum(1 for a in alerts if a.get("level") == "red" and not a.get("quiet")),
            "amber": sum(1 for a in alerts if a.get("level") != "red" and not a.get("quiet")),
            "quiet": sum(1 for a in alerts if a.get("quiet")),
            "unanswered": sum(1 for a in alerts if a.get("luxeia") and not a.get("on_it")),
            "checks_overdue": sum(1 for c in self.maintenance.checks if c["statutory"] and self.maintenance.status(c) == "overdue"),
            "leaks": sum(1 for st in self.flats.values() if (st.get("water") or {}).get("leak") or (st.get("water") or {}).get("latched")),
            "water_off": sum(1 for st in self.flats.values() if (st.get("water") or {}).get("valve") == "closed"),
            "floors": len(self.building.floors), "floors_online": sum(1 for f in self.floors.values() if f.get("online")),
            "flats": len(self.building.flats), "occupied": sum(1 for v in occ.values() if v),
            "on_it": sum(1 for a in alerts if a.get("on_it")),
        }

    def stop(self) -> None:
        self.flatlog.save()
        self.client.loop_stop()
        self.client.disconnect()
