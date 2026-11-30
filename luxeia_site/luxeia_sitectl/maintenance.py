"""Planned maintenance and compliance (docs/maintenance.md): a register of
recurring checks, each with how often, when it was last done and its record
of every time, a job raised by itself when it comes due; outlets to flush in
flats where no water has been drawn for a while (from the water meters), each
a job that closes itself once water is drawn; and the leak sensors' batteries.
Kept by the site controller in maintenance.json.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

KEEP_RECORDS = 200  # per check

DEFAULT_SETTINGS = {
    "remind_days": 7,         # a check's job is raised this many days before it's due
    "auto_jobs": True,        # raise jobs for checks coming due
    "stagnation_days": 7,     # no water drawn in a flat for this long: flush its outlets
    "flush_jobs": True,       # raise a job for each flat to flush
}

# A starting register for a UK block of flats. Every line can be changed or removed, and
# more added: these are suggestions, not advice (each building follows its own risk assessments).
DEFAULT_CHECKS = [
    ("Legionella: outlet temperatures at the sentinel taps", "Sentinel outlets", 30, True),
    ("Legionella: flush little-used outlets", "Empty flats and little-used outlets", 7, True),
    ("Fire alarm: weekly call point test (recorded here; the fire system is separate)", "Whole building", 7, True),
    ("Emergency lighting: monthly function test", "Whole building", 30, True),
    ("Fire doors: inspection", "Flat entrance and stair doors", 91, True),
    ("Electrical installation condition report (EICR)", "Whole building", 1826, True),
    ("Portable appliance testing", "Landlord's appliances", 365, True),
    ("Ventilation (MVHR): filter change", "Every flat", 182, False),
    ("Gutters and roof drainage: clear", "Whole building", 182, False),
    ("Controllers: update and isolation test", "Every floor's controller and facilities", 91, False),
]


def _id() -> str:
    return uuid.uuid4().hex[:10]


class Maintenance:
    def __init__(self, folder: Path, timezone: str = "Europe/London", clock=time.time):
        self.path = Path(folder) / "maintenance.json"
        self.tz = ZoneInfo(timezone)
        self.clock = clock
        if self.path.exists():
            saved = json.loads(self.path.read_text())
        else:
            saved = {"checks": [{"id": _id(), "task": t, "scope": sc, "where": "building", "every": ev, "statutory": st,
                                 "last": "", "owner": "", "records": []} for t, sc, ev, st in DEFAULT_CHECKS]}
        self.checks: list[dict] = saved["checks"]
        self.settings: dict = {**DEFAULT_SETTINGS, **(saved.get("settings") or {})}
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"checks": self.checks, "settings": self.settings}, indent=1))
        os.replace(tmp, self.path)

    def today(self) -> date:
        return datetime.fromtimestamp(self.clock(), self.tz).date()

    def get(self, cid: str) -> dict | None:
        return next((c for c in self.checks if c["id"] == cid), None)

    # --- where each check stands --------------------------------------------------
    def due(self, c: dict) -> date:
        """Never done: due today."""
        return date.fromisoformat(c["last"]) + timedelta(days=c["every"]) if c["last"] else self.today()

    def status(self, c: dict) -> str:
        """never (not recorded yet: nothing is raised until someone gives the date it was last
        done, so a new building doesn't start with a pile of jobs), overdue, soon or ok"""
        if not c["last"]:
            return "never"
        d = self.due(c)
        today = self.today()
        if d < today:
            return "overdue"
        return "soon" if (d - today).days <= self.settings["remind_days"] else "ok"

    def view(self, c: dict) -> dict:
        return {**c, "due": self.due(c).isoformat(), "status": self.status(c), "records": c["records"][-20:][::-1], "count": len(c["records"])}

    # --- changes ---------------------------------------------------------------------
    def _clean(self, data: dict, existing: dict | None, flats: set[str], floors: set[str], staff: dict) -> dict:
        out = {}
        if "task" in data or not existing:
            task = " ".join(str(data.get("task") or "").split())[:160]
            if not task:
                raise ValueError("Say what the check is.")
            out["task"] = task
        if "scope" in data:
            out["scope"] = " ".join(str(data.get("scope") or "").split())[:120]
        if "where" in data or not existing:
            where = str(data.get("where") or "building")
            if not (where == "building" or (where.startswith("floor:") and where[6:] in floors) or (where.startswith("flat:") and where[5:] in flats)):
                raise ValueError("Choose where it is: a flat, a floor or the whole building.")
            out["where"] = where
        if "every" in data or not existing:
            try:
                every = int(data.get("every"))
            except (TypeError, ValueError):
                raise ValueError("Say how often, in days.")
            if not 1 <= every <= 3653:
                raise ValueError("How often is between a day and ten years.")
            out["every"] = every
        if "statutory" in data:
            out["statutory"] = bool(data.get("statutory"))
        if "owner" in data:
            who = str(data.get("owner") or "").strip().lower()
            if who and who not in staff:
                raise ValueError("Choose someone with an account here.")
            out["owner"] = who
        if "last" in data:
            last = str(data.get("last") or "")
            if last:
                try:
                    d = date.fromisoformat(last)
                except ValueError:
                    raise ValueError("Give the date it was last done.")
                if d > self.today():
                    raise ValueError("It can't have been done in the future.")
            out["last"] = last
        return out

    def add(self, data: dict, flats, floors, staff) -> tuple[dict | None, str]:
        try:
            clean = self._clean(data, None, flats, floors, staff)
        except ValueError as e:
            return None, str(e)
        c = {"id": _id(), "scope": "", "statutory": False, "last": "", "owner": "", "records": [], **clean}
        self.checks.append(c)
        self.save()
        return c, ""

    def update(self, cid: str, data: dict, flats, floors, staff) -> tuple[dict | None, str]:
        c = self.get(cid)
        if not c:
            return None, "That check isn't in the register any more."
        try:
            clean = self._clean({k: v for k, v in data.items() if k != "records"}, c, flats, floors, staff)
        except ValueError as e:
            return None, str(e)
        c.update(clean)
        self.save()
        return c, ""

    def remove(self, cid: str) -> dict | None:
        c = self.get(cid)
        if c:
            self.checks.remove(c)
            self.save()
        return c

    def record(self, cid: str, on: str, note: str, by: str, job: str = "") -> tuple[dict | None, str]:
        """It was done: kept with who and when, and the next due date moves on from it."""
        c = self.get(cid)
        if not c:
            return None, "That check isn't in the register any more."
        try:
            d = date.fromisoformat(str(on or self.today().isoformat()))
        except ValueError:
            return None, "Give the date it was done."
        if d > self.today():
            return None, "It can't have been done in the future."
        if d < self.today() - timedelta(days=366):
            return None, "Record checks within a year of doing them."
        c["records"].append({"on": d.isoformat(), "by": by, "note": " ".join(str(note or "").split())[:500], "at": self.clock(), **({"job": job} if job else {})})
        del c["records"][:-KEEP_RECORDS]
        if not c["last"] or d.isoformat() > c["last"]:
            c["last"] = d.isoformat()
        self.save()
        return c, ""

    def save_settings(self, data: dict) -> str:
        new = dict(self.settings)
        for k in ("remind_days", "stagnation_days"):
            if k in data:
                try:
                    v = float(data[k])
                except (TypeError, ValueError):
                    return "Give the days as a number."
                lo, hi = (0, 90) if k == "remind_days" else (0.001, 60)
                if not lo <= v <= hi:
                    return "Remind between 0 and 90 days before; flush after between a moment and 60 days."
                new[k] = v
        for k in ("auto_jobs", "flush_jobs"):
            if k in data:
                new[k] = bool(data[k])
        self.settings = new
        self.save()
        return ""

    # --- outlets to flush and batteries, from the flats' state ---------------------
    def to_flush(self, flats: dict[str, dict], now: float) -> list[dict]:
        out = []
        limit = self.settings["stagnation_days"] * 86400
        for fid, st in flats.items():
            last = (st.get("water") or {}).get("last_flow")
            if last and now - last >= limit:
                out.append({"flat": fid, "last_flow": last, "days": round((now - last) / 86400, 1), "occupied": bool(st.get("occupied"))})
        return sorted(out, key=lambda x: x["last_flow"])

    @staticmethod
    def batteries(flats: dict[str, dict], low: float) -> list[dict]:
        out = []
        for fid, st in flats.items():
            b = (st.get("water") or {}).get("sensor_battery")
            if b is not None:
                out.append({"flat": fid, "battery": round(b), "low": b < low, "critical": b < low / 2})
        return sorted(out, key=lambda x: (x["battery"], x["flat"]))

    # --- the jobs it raises (with the site controller's jobs, jobs.py) -------------
    def step(self, jobs, flats: dict[str, dict], now: float) -> tuple[list[dict], list[tuple[dict, str]]]:
        """(new jobs, [(job closed by itself, why)])."""
        new, closed = [], []
        if self.settings["auto_jobs"]:
            for c in self.checks:
                if self.status(c) in ("ok", "never"):
                    continue
                if any(j.get("check_id") == c["id"] and j["status"] not in ("done", "cancelled") for j in jobs.jobs):
                    continue
                d = self.due(c)
                where = c["where"]
                jobs.seq += 1
                job = {"id": f"JOB-{jobs.seq:04d}", "title": c["task"], "detail": (f"{c['scope']}. " if c["scope"] else "") + f"Due {d.day} {d.strftime('%B %Y')}. Finishing this job records it in the register.",
                       "flat": where[5:] if where.startswith("flat:") else "", "floor": where[6:] if where.startswith("floor:") else "",
                       "priority": "P2" if c["statutory"] else "P3", "source": "planned", "created": now, "by": "the site controller",
                       "due": datetime(d.year, d.month, d.day, 23, 59, tzinfo=self.tz).timestamp(), "assignee": c["owner"],
                       "status": "assigned" if c["owner"] else "open", "notes": [], "closed": 0, "closed_by": "", "check_id": c["id"]}
                jobs.jobs.append(job)
                new.append(job)
        flush = {x["flat"]: x for x in self.to_flush(flats, now)}
        open_flush = {j["flat"]: j for j in jobs.jobs if j.get("flush") and j["status"] not in ("done", "cancelled")}
        if self.settings["flush_jobs"]:
            for fid, x in flush.items():
                if fid in open_flush:
                    continue
                jobs.seq += 1
                job = {"id": f"JOB-{jobs.seq:04d}", "title": f"Flush the outlets in flat {fid}",
                       "detail": f"No water has been drawn in flat {fid} for {x['days']:g} days. Run every tap and the shower, hot and cold, until the water runs at its usual temperature. The job closes itself once the water meter sees water drawn.",
                       "flat": fid, "floor": "", "priority": "P2", "source": "planned", "created": now, "by": "the site controller",
                       "due": now + 2 * 86400, "assignee": "", "status": "open", "notes": [], "closed": 0, "closed_by": "", "flush": True}
                jobs.jobs.append(job)
                new.append(job)
        for fid, j in open_flush.items():
            if fid not in flush:
                last = (flats.get(fid, {}).get("water") or {}).get("last_flow")
                if last and last > j["created"]:
                    when = datetime.fromtimestamp(last, self.tz)
                    note = f"Water drawn at {when.strftime('%-I:%M%p').lower()} on {when.day} {when.strftime('%b')}: flushed."
                    j["notes"].append({"at": now, "by": "the site controller", "text": note, "kind": "system"})
                    j.update({"status": "done", "closed": now, "closed_by": "the site controller"})
                    closed.append((j, note))
        if new or closed:
            jobs.save()
        return new, closed
