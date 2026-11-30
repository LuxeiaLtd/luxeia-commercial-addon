"""The building as the site controller sees it: every flat's state and
alerts from the site bus, each floor's status, the combined log, and the
tenancies, which decide each flat's occupancy."""

from __future__ import annotations

import asyncio
import json
import logging
import os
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
from .notify import ALERT_NAMES, Notifier, check_rules, key_of, payload, title_of

log = logging.getLogger(__name__)
COMMAND_SECONDS = 12
REPORT_SECONDS = 150  # a floor's figures for a year can take a while
ALERT_HISTORY_KEEP = 20000
ALERT_SECONDS = 5  # how often phone alerts are checked
LOG_KEEP = 5000


class Site:
    def __init__(self, building: Building, folder: Path, bus_url: str, clock=time.time):
        self.building = building
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.base = prefix(building.key)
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
        self._reports_cache: dict = {}
        self.listeners: set = set()
        self.waiting: dict[str, asyncio.Future] = {}
        self.loop = asyncio.get_running_loop()
        self._occupancy_sent: dict | None = None
        u = urlparse(bus_url)
        self.client = make_client(f"luxeia-site-{building.key}-{uuid.uuid4().hex[:6]}")
        if u.username:
            self.client.username_pw_set(u.username, u.password or "")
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
                self._tell("flat", data)
            elif kind == "result" and isinstance(data, dict):
                f = self.waiting.pop(str(data.get("id")), None)
                if f and not f.done():
                    f.set_result(data)
        elif parts[:1] == ["floor"] and len(parts) == 3 and parts[1] in self.floors:
            if parts[2] == "status" and isinstance(data, dict):
                was = self.floors[parts[1]].get("online")
                self.floors[parts[1]] = data
                if was and not data.get("online"):
                    self.note(f"Floor {parts[1]}'s controller went offline", "system")
                elif was is False and data.get("online") and self.log:
                    self.note(f"Floor {parts[1]}'s controller is back", "system")
                self._tell("floor", {"floor": parts[1], **data})
            elif parts[2] == "audit" and isinstance(data, dict):
                self._keep({**data, "source": f"floor {parts[1]}"})
            elif parts[2] == "answer" and isinstance(data, dict):
                f = self.waiting.pop(str(data.get("id")), None)
                if f and not f.done():
                    f.set_result(data)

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

    async def floor_figures(self, start: float, end: float, period: str) -> tuple[dict, dict]:
        s = self.settings()
        limits = {"cold": s["alerts"]["too_cold"], "hot": s["reports"]["overheat"], "damp": s["alerts"]["damp_humidity"], "co2": s["reports"]["co2_high"]}
        floors = [f.id for f in self.building.floors]
        got = await asyncio.gather(*(self.ask_floor(fl, {"kind": "report", "start": start, "end": end, "period": period, "limits": limits}) for fl in floors))
        answers, errors = {}, {}
        for fl, a in zip(floors, got):
            if a.get("ok"):
                answers[fl] = a["report"]
            else:
                errors[fl] = a.get("error") or "no answer"
        return answers, errors

    async def report(self, first: date, last: date, compare: bool = True, cache: bool = True) -> dict:
        from . import reports

        key = (first.isoformat(), last.isoformat(), json.dumps(self.settings_changes, sort_keys=True))
        hit = self._reports_cache.get(key)
        if cache and hit and self.clock() - hit[0] < 300:
            return hit[1]
        start, end = reports.local_range(first, last, self.building.timezone)
        end = min(end, self.clock() + 1)
        period = reports.choose_period(start, end)
        async def nothing():
            return {}, {}
        (answers, errors), (before, _) = await asyncio.gather(
            self.floor_figures(start, end, period),
            self.floor_figures(start - (end - start), start, reports.choose_period(start - (end - start), start)) if compare else nothing())
        previous = None
        if before and len(before) == len(answers):
            prev = reports.compile_report(self.building, start - (end - start), start, period, before, {}, self.tenancies, [], [], self.settings())
            previous = {"kwh": prev["totals"]["kwh"], "litres": prev["totals"]["litres"], "cost": prev["totals"]["cost_total"]}
        out = reports.compile_report(self.building, start, end, period, answers, errors, self.tenancies,
                                     self.alert_history, self.log, self.settings(), previous)
        if not errors and cache:
            self._reports_cache = {key: (self.clock(), out)}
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
            if a.get("on_it") and not rec.get("acked"):
                rec["acked"], rec["acked_by"] = now, a["on_it"]
                changed = True
        for k in list(self._open_alerts):
            if k not in keys:
                self._open_alerts.pop(k)["resolved"] = now
                changed = True
        if changed:
            del self.alert_history[:-ALERT_HISTORY_KEEP]
            self._write("alert_history.json", self.alert_history)

    # --- tenancies and occupancy ---------------------------------------------------
    def today(self) -> date:
        return datetime.fromtimestamp(self.clock(), ZoneInfo(self.building.timezone)).date()

    def occupancy(self) -> dict[str, bool]:
        return tn.occupancy(self.tenancies, self.flat_ids, self.today())

    def publish_occupancy(self, force: bool = False) -> None:
        occ = self.occupancy()
        if force or occ != self._occupancy_sent:
            self._occupancy_sent = occ
            self.client.publish(f"{self.base}/site/occupancy", json.dumps(occ, sort_keys=True), qos=1, retain=True)
            self._tell("occupancy", occ)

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

    # --- settings ------------------------------------------------------------------
    def settings(self) -> dict:
        merged, _ = site_settings.apply(self.default_settings, self.settings_changes)
        return merged

    def publish_settings(self) -> None:
        self.client.publish(f"{self.base}/site/settings", json.dumps({"changes": self.settings_changes}, sort_keys=True), qos=1, retain=True)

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
        if not self.phones or not self.phones.connected:
            return
        names = self.phone_list()
        firsts: dict[str, list[str]] = {}
        for a in actions:
            error = await self.phones.send(a["phone"], payload(a, self.notifier.options.get("app_url", "")))
            if not error and not a.get("clear") and a.get("actions"):
                firsts.setdefault(a["title"], []).append(names.get(a["phone"], a["phone"]))
        for title, who in firsts.items():
            self.note(f"Phone alert sent to {', '.join(who)}: {title}", "system")

    def alert(self, key: str) -> dict | None:
        return next((a for a in self.snapshot()["alerts"] if a["key"] == key), None)

    async def on_it(self, key: str, who: str) -> bool:
        """False if there's no such alert (it's cleared)."""
        st = self.notifier.active.get(key)
        if st and st["on_it"]:
            return True
        alert = (st or {}).get("alert") or self.alert(key)
        if not alert:
            return False
        actions = self.notifier.on_it(key, who, list(self.phone_list()), alert)
        st = self.notifier.active[key]
        self.note(f"{who} is dealing with it: {title_of(st['alert'])}", who, st["alert"].get("flat", ""))
        self._tell("alerts", self.notifier.view())
        await self.send_actions(actions)
        return True

    async def alert_loop(self) -> None:
        while True:
            try:
                alerts = self.snapshot()["alerts"]
                self.track_alerts(alerts)
                await self.send_actions(self.notifier.step(alerts, list(self.phone_list()) if self.phones and self.phones.connected else [], self.clock()))
            except Exception:
                log.exception("phone alerts failed")
            await asyncio.sleep(ALERT_SECONDS)

    async def run(self) -> None:
        asyncio.create_task(self.alert_loop())
        while True:
            await asyncio.sleep(60)
            self.publish_occupancy()  # a tenancy starting or ending today
            if tn.forget_old_emails(self.tenancies, self.today()):
                self._write("tenancies.json", self.tenancies)

    # --- the building, as the facilities app sees it ---------------------------------
    def snapshot(self) -> dict:
        alerts = []
        for fid, st in self.flats.items():
            for a in st.get("alerts", []):
                alerts.append({**a, "flat": fid, "floor": self.building.flat(fid).floor})
        for fl, s in self.floors.items():
            if not s.get("online"):
                alerts.append({"id": "floor_offline", "level": "red", "flat": "", "floor": fl, "since": s.get("at") or 0,
                               "text": f"Floor {fl}'s controller isn't answering",
                               "do": "Check the floor's NUC has power and network. Its flats keep running as they were."})
        alerts.sort(key=lambda a: (a["level"] != "red", a.get("since") or 0))
        on_it = {k: st["on_it"] for k, st in self.notifier.active.items() if st["on_it"]}
        for a in alerts:
            a["key"] = key_of(a)
            if a["key"] in on_it:
                a["on_it"] = on_it[a["key"]]
        return {
            "building": {"name": self.building.name, "key": self.building.key, "timezone": self.building.timezone},
            "floors": [{"id": f.id, "flats": [x.id for x in self.building.flats_on(f.id)], **self.floors[f.id]} for f in self.building.floors],
            "flats": self.flats,
            "alerts": alerts,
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
            "red": sum(1 for a in alerts if a.get("level") == "red"),
            "amber": sum(1 for a in alerts if a.get("level") != "red"),
            "leaks": sum(1 for st in self.flats.values() if (st.get("water") or {}).get("leak") or (st.get("water") or {}).get("latched")),
            "water_off": sum(1 for st in self.flats.values() if (st.get("water") or {}).get("valve") == "closed"),
            "floors": len(self.building.floors), "floors_online": sum(1 for f in self.floors.values() if f.get("online")),
            "flats": len(self.building.flats), "occupied": sum(1 for v in occ.values() if v),
            "on_it": sum(1 for a in alerts if a.get("on_it")),
        }

    def stop(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()
