"""Jobs (docs/staff-and-jobs.md): work for facilities, raised from an alert,
a flat, a report or by a rule, given to someone, worked and closed, every
step logged. Kept by the site controller in jobs.json.

A rule raises a job by itself when an alert has lasted long enough (each
alert's wait and priority is a setting), once per time the alert happens;
when the alert clears, the job says so, and a person closes it.
"""

from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .notify import ALERT_NAMES

PRIORITIES = {"P1": "Urgent", "P2": "High", "P3": "Normal", "P4": "Low"}
STATUSES = {"open": "Not given out", "assigned": "Given out", "in_progress": "Being worked on",
            "waiting": "Waiting (parts or access)", "done": "Done", "cancelled": "Cancelled"}
CLOSED = {"done", "cancelled"}
SOURCES = {"alert": "An alert", "rule": "Raised by itself", "resident": "A tenant", "report": "A report",
           "inspection": "An inspection", "planned": "Planned work", "turnover": "A move-out", "other": "Other"}
WORKER_STATUSES = {"in_progress", "waiting", "done"}  # what the person doing it can set
KEEP_CLOSED = 5000

DEFAULT_SETTINGS = {
    # how long each priority has, in hours, when no date is given
    "due_hours": {"P1": 4, "P2": 24, "P3": 168, "P4": 672},
    # alert → raise a job after it has lasted this many hours (on), at this priority
    "auto": {
        "flood_unplugged": {"on": True, "after": 0, "priority": "P1"},
        "valve_offline": {"on": True, "after": 1, "priority": "P1"},
        "flood_quiet": {"on": True, "after": 2, "priority": "P2"},
        "flood_battery": {"on": True, "after": 0, "priority": "P3"},
        "heating_offline": {"on": True, "after": 2, "priority": "P2"},
        "heater_fault": {"on": True, "after": 1, "priority": "P2"},
        "ventilation_offline": {"on": True, "after": 2, "priority": "P2"},
        "too_cold": {"on": True, "after": 6, "priority": "P2"},
        "damp": {"on": True, "after": 24, "priority": "P2"},
        "devices_offline": {"on": True, "after": 4, "priority": "P3"},
        "too_hot": {"on": False, "after": 12, "priority": "P3"},
        "presence_void": {"on": False, "after": 1, "priority": "P2"},
        "not_found": {"on": False, "after": 24, "priority": "P3"},
    },
}
AUTO_KINDS = list(DEFAULT_SETTINGS["auto"])


def _merge(saved: dict) -> dict:
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["due_hours"].update({k: v for k, v in (saved.get("due_hours") or {}).items() if k in PRIORITIES})
    for k, v in (saved.get("auto") or {}).items():
        if k in s["auto"]:
            s["auto"][k].update(v)
    return s


class Jobs:
    def __init__(self, folder: Path, timezone: str = "Europe/London", clock=time.time):
        self.path = Path(folder) / "jobs.json"
        saved = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.seq: int = saved.get("seq", 0)
        self.jobs: list[dict] = saved.get("jobs", [])
        self.settings: dict = _merge(saved.get("settings") or {})
        self.tz = ZoneInfo(timezone)
        self.clock = clock

    def save(self) -> None:
        closed = [j for j in self.jobs if j["status"] in CLOSED]
        if len(closed) > KEEP_CLOSED:
            drop = {j["id"] for j in sorted(closed, key=lambda j: j.get("closed") or 0)[:len(closed) - KEEP_CLOSED]}
            self.jobs = [j for j in self.jobs if j["id"] not in drop]
        tmp = self.path.with_suffix(".tmp")
        saved_settings = {"due_hours": self.settings["due_hours"], "auto": self.settings["auto"]}
        tmp.write_text(json.dumps({"seq": self.seq, "jobs": self.jobs, "settings": saved_settings}, indent=1))
        os.replace(tmp, self.path)

    def get(self, jid: str) -> dict | None:
        return next((j for j in self.jobs if j["id"] == jid), None)

    def open_for(self, flat: str) -> list[dict]:
        return [j for j in self.jobs if j.get("flat") == flat and j["status"] not in CLOSED]

    def flats_for(self, email: str) -> set[str]:
        """The flats of someone's unfinished jobs: all a contractor can see."""
        return {j["flat"] for j in self.jobs if j.get("assignee") == email and j.get("flat") and j["status"] not in CLOSED}

    # --- checking what people give ------------------------------------------------
    def _due_from(self, priority: str, start: float) -> float:
        return start + self.settings["due_hours"][priority] * 3600

    def _due_date(self, v) -> float | None:
        """A date from the app means the end of that day, building time."""
        if v in (None, ""):
            return None
        try:
            d = date.fromisoformat(str(v))
        except ValueError:
            raise ValueError("Give the date it's due as day, month and year.")
        return datetime(d.year, d.month, d.day, 23, 59, tzinfo=self.tz).timestamp()

    def _clean(self, data: dict, existing: dict | None, flats: set[str], floors: set[str], staff: dict) -> dict:
        out: dict = {}
        if "title" in data or not existing:
            title = " ".join(str(data.get("title") or "").split())[:120]
            if not title:
                raise ValueError("Say what needs doing.")
            out["title"] = title
        if "detail" in data:
            out["detail"] = str(data.get("detail") or "").strip()[:2000]
        if "where" in data or not existing:
            where = str(data.get("where") or "building")
            if where.startswith("flat:") and where[5:] in flats:
                out["flat"], out["floor"] = where[5:], ""
            elif where.startswith("floor:") and where[6:] in floors:
                out["flat"], out["floor"] = "", where[6:]
            elif where == "building":
                out["flat"], out["floor"] = "", ""
            else:
                raise ValueError("Choose where it is: a flat, a floor or the whole building.")
        if "priority" in data or not existing:
            pr = str(data.get("priority") or "P3")
            if pr not in PRIORITIES:
                raise ValueError("Choose how urgent it is.")
            out["priority"] = pr
        if "due" in data:
            due = self._due_date(data.get("due"))
            if due is not None:
                out["due"] = due
        if "source" in data or not existing:
            src = str(data.get("source") or "other")
            out["source"] = src if src in SOURCES else "other"
        if "assignee" in data:
            who = str(data.get("assignee") or "").strip().lower()
            if who and who not in staff:
                raise ValueError("Choose someone with an account here.")
            out["assignee"] = who
        if "status" in data:
            st = str(data.get("status") or "")
            if st not in STATUSES:
                raise ValueError("Choose where the job has got to.")
            out["status"] = st
        return out

    # --- changes ---------------------------------------------------------------------
    def create(self, data: dict, by: str, flats: set[str], floors: set[str], staff: dict, **extra) -> tuple[dict | None, str]:
        try:
            clean = self._clean(data, None, flats, floors, staff)
        except ValueError as e:
            return None, str(e)
        now = self.clock()
        self.seq += 1
        job = {"id": f"JOB-{self.seq:04d}", "title": clean["title"], "detail": clean.get("detail", ""), "flat": clean["flat"],
               "floor": clean["floor"], "priority": clean["priority"], "source": clean["source"], "created": now, "by": by,
               "due": clean.get("due") or self._due_from(clean["priority"], now), "assignee": clean.get("assignee", ""),
               "status": "assigned" if clean.get("assignee") else "open", "status_at": now, "notes": [], "closed": 0, "closed_by": "", **extra}
        self.jobs.append(job)
        self.save()
        return job, ""

    def update(self, jid: str, data: dict, by: str, flats: set[str], floors: set[str], staff: dict) -> tuple[dict | None, list[str], str]:
        """(job, what changed in plain words, error)"""
        job = self.get(jid)
        if not job:
            return None, [], "That job isn't here any more."
        try:
            clean = self._clean(data, job, flats, floors, staff)
        except ValueError as e:
            return None, [], str(e)
        said = []
        asked_status = "status" in clean
        if "assignee" in clean and clean["assignee"] != job.get("assignee"):
            name = staff.get(clean["assignee"], {}).get("name", "") if clean["assignee"] else ""
            said.append(f"given to {name}" if name else "no longer given to anyone")
            if job["status"] == "open" and clean["assignee"] and "status" not in clean:
                clean["status"] = "assigned"
            if job["status"] == "assigned" and not clean["assignee"] and "status" not in clean:
                clean["status"] = "open"
        if "status" in clean and clean["status"] != job["status"]:
            clean["status_at"] = self.clock()  # "waiting since" on the Jobs page
            if asked_status:
                said.append(STATUSES[clean["status"]].lower())
            if clean["status"] in CLOSED:
                clean["closed"], clean["closed_by"] = self.clock(), by
            elif job["status"] in CLOSED:
                clean["closed"], clean["closed_by"] = 0, ""
                said[-1:] = ["opened again"]
        if "priority" in clean and clean["priority"] != job["priority"]:
            said.append(f"now {PRIORITIES[clean['priority']].lower()}")
        if "due" in clean and clean["due"] != job["due"]:
            d = datetime.fromtimestamp(clean["due"], self.tz)
            said.append(f"due {d.day} {d.strftime('%b')}")
        for k in ("title", "detail", "flat", "floor"):
            if k in clean and clean[k] != job.get(k):
                said.append({"title": "renamed", "detail": "details changed"}.get(k, "moved"))
        job.update(clean)
        self.save()
        return job, list(dict.fromkeys(said)), ""

    def add_note(self, jid: str, text: str, by: str, kind: str = "note") -> tuple[dict | None, str]:
        job = self.get(jid)
        if not job:
            return None, "That job isn't here any more."
        text = str(text or "").strip()[:2000]
        if not text:
            return None, "Write the note first."
        job["notes"].append({"at": self.clock(), "by": by, "text": text, "kind": kind})
        self.save()
        return job, ""

    def save_settings(self, data: dict) -> str:
        due = data.get("due_hours") or {}
        auto = data.get("auto") or {}
        new = _merge(self.settings)
        for k, v in due.items():
            if k not in PRIORITIES:
                continue
            try:
                h = float(v)
            except (TypeError, ValueError):
                return "Give each priority's time in hours."
            if not 0.5 <= h <= 24 * 365:
                return "Each priority's time is between half an hour and a year."
            new["due_hours"][k] = h
        for k, v in auto.items():
            if k not in new["auto"]:
                continue
            try:
                after = float(v.get("after", new["auto"][k]["after"]))
            except (TypeError, ValueError):
                return "Give each wait in hours."
            if not 0 <= after <= 24 * 60:
                return "Each wait is between 0 hours and 60 days."
            pr = v.get("priority", new["auto"][k]["priority"])
            if pr not in PRIORITIES:
                return "Choose how urgent each job is."
            new["auto"][k] = {"on": bool(v.get("on", new["auto"][k]["on"])), "after": after, "priority": pr}
        self.settings = new
        self.save()
        return ""

    # --- jobs raised by rules ------------------------------------------------------
    def auto(self, alerts: list[dict], now: float) -> tuple[list[dict], list[dict]]:
        """(new jobs, jobs whose alert has cleared). Each alert raises at most one job
        each time it happens (its key and when it began)."""
        new, cleared = [], []
        active = {}
        for a in alerts:
            rule = self.settings["auto"].get(a.get("id"))
            active[a["key"]] = a
            if not rule or not rule["on"] or not a.get("flat") or a.get("quiet"):
                continue
            since = a.get("since") or now
            if now - since < rule["after"] * 3600:
                continue
            if any(j.get("alert_key") == a["key"] and (j.get("alert_since") == since or j["status"] not in CLOSED) for j in self.jobs):
                continue
            self.seq += 1
            job = {"id": f"JOB-{self.seq:04d}", "title": f"{ALERT_NAMES.get(a['id'], a.get('text', 'Alert'))}, flat {a['flat']}",
                   "detail": f"{a.get('text', '')}. {a.get('do', '')}".strip(), "flat": a["flat"], "floor": "",
                   "priority": rule["priority"], "source": "rule", "created": now, "by": "the site controller",
                   "due": self._due_from(rule["priority"], now), "assignee": "", "status": "open", "notes": [],
                   "closed": 0, "closed_by": "", "alert_key": a["key"], "alert_since": since}
            self.jobs.append(job)
            new.append(job)
        for j in self.jobs:
            if j.get("alert_key") and j["status"] not in CLOSED and j["alert_key"] not in active and not j.get("alert_cleared"):
                j["alert_cleared"] = now
                j["notes"].append({"at": now, "by": "the site controller", "text": "The alert has cleared by itself. Check and close the job.", "kind": "system"})
                cleared.append(j)
        if new or cleared:
            self.save()
        return new, cleared
