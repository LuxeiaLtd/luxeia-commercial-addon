"""A year of each flat's damp days and loud spells, kept by the site controller (the owner, 22 December
2026): the floors keep only 40 days, and this is the evidence if mould is reported or noise complained
of. Taken from each flat's state as the floor sends it (`damp`, `sound`, logbook.py); levels and
counts only, never a recording. Downloads as a spreadsheet from the flat's page."""

from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

KEEP_DAYS = 366
SAVE_EVERY = 600


class FlatLog:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / "flatlog.json"
        self.clock = clock
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.damp: dict[str, dict[str, dict]] = data.get("damp", {})
        self.spells: dict[str, list[dict]] = data.get("spells", {})
        self.dirty = False
        self.saved = 0.0

    def take(self, fid: str, state: dict) -> None:
        for d in ((state.get("damp") or {}).get("days") or []):
            day = str(d.get("date") or "")
            entry = {k: d.get(k) for k in ("hours", "longest", "coldest", "boosts")}
            if len(day) == 10 and self.damp.setdefault(fid, {}).get(day) != entry:
                self.damp[fid][day] = entry
                self.dirty = True
        known = {s["start"] for s in self.spells.get(fid, [])}
        for s in ((state.get("sound") or {}).get("spells") or []):
            if isinstance(s.get("start"), (int, float)) and s["start"] not in known:
                self.spells.setdefault(fid, []).append({k: s.get(k) for k in ("start", "minutes", "peak")})
                self.dirty = True
        if self.dirty and self.clock() - self.saved >= SAVE_EVERY:
            self.save()

    def save(self) -> None:
        if not self.dirty:
            return
        cut_day = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
        cut = self.clock() - KEEP_DAYS * 86400
        self.damp = {f: {d: v for d, v in days.items() if d >= cut_day} for f, days in self.damp.items()}
        self.spells = {f: sorted((s for s in ss if s["start"] >= cut), key=lambda s: s["start"]) for f, ss in self.spells.items()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"damp": self.damp, "spells": self.spells}))
        tmp.replace(self.path)
        self.dirty = False
        self.saved = self.clock()
