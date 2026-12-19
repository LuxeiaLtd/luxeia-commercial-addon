"""Minutes of what each flat was doing, by the hour, for reports (docs/reports.md).

Home Assistant keeps hourly statistics for meters and measurements (energy,
water, temperature: reports.py asks it), but not for things that are on or
off. So once a minute the floor controller notes, for each flat, whether it
was occupied (its tenancy), someone was there (presence), the heating was
running, ventilation was boosted, its water was off, a leak was showing, or
a device wasn't responding, and adds a minute to that hour's count.

Kept in the add-on's own folder (usage.db, SQLite), KEEP_DAYS long: a few
megabytes for a floor. Counts only, no names.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

FIELDS = ("occupied", "presence", "heating", "boost", "water_off", "leak", "offline")
KEEP_DAYS = 800  # two academic years and a bit


def what(view: dict) -> dict[str, bool]:
    """A flat's state (state.flat_state) → what it was doing this minute."""
    h, v, w, e = view.get("heating") or {}, view.get("ventilation") or {}, view.get("water") or {}, view.get("environment") or {}
    return {
        "occupied": bool(view.get("occupied")),
        "presence": e.get("presence") is True,
        "heating": h.get("heating") is True,
        "boost": v.get("mode") == "boost",
        "water_off": w.get("valve") == "closed",
        "leak": bool(w.get("leak")),
        "offline": (view.get("offline") or 0) > 0,
    }


class Usage:
    def __init__(self, path: Path, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        cols = ", ".join(f"{f} INTEGER NOT NULL DEFAULT 0" for f in FIELDS)
        self.db.execute(f"CREATE TABLE IF NOT EXISTS usage (flat TEXT NOT NULL, hour INTEGER NOT NULL, minutes INTEGER NOT NULL DEFAULT 0, {cols}, PRIMARY KEY (flat, hour))")
        self._last_tidy = 0.0

    def sample(self, views: dict[str, dict], minutes: int = 1) -> None:
        """One minute (or `minutes`) of each flat."""
        hour = int(self.clock() // 3600 * 3600)
        rows = []
        for fid, view in views.items():
            w = what(view)
            rows.append((fid, hour, minutes, *(minutes if w[f] else 0 for f in FIELDS)))
        if not rows:
            return
        sets = ", ".join(f"{f} = {f} + excluded.{f}" for f in ("minutes", *FIELDS))
        self.db.executemany(f"INSERT INTO usage (flat, hour, minutes, {', '.join(FIELDS)}) VALUES ({', '.join('?' * (3 + len(FIELDS)))}) "
                            f"ON CONFLICT (flat, hour) DO UPDATE SET {sets}", rows)
        if self.clock() - self._last_tidy > 86400:
            self._last_tidy = self.clock()
            self.db.execute("DELETE FROM usage WHERE hour < ?", (int(self.clock() - KEEP_DAYS * 86400),))

    def hours(self, start: float, end: float) -> list[dict]:
        """Every hour recorded between start and end: {flat, hour, minutes, occupied, …}."""
        cur = self.db.execute(f"SELECT flat, hour, minutes, {', '.join(FIELDS)} FROM usage WHERE hour >= ? AND hour < ? ORDER BY hour",
                              (int(start // 3600 * 3600), int(end)))
        names = ("flat", "hour", "minutes", *FIELDS)
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def close(self) -> None:
        self.db.close()
