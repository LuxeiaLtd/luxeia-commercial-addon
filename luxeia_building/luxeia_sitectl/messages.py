"""Messages to tenants on their flats' screens (docs/messages.md): to a flat,
a floor or the whole building, from a time until a time. Kept by the site
controller in messages.json and sent to every floor over the site bus
(retained), which shows them on each flat's screen and keeps them, so a floor
without the site NUC still shows what was sent."""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

MAX_TEXT = 400
KEEP_ENDED = 200
LEVELS = {"info": "Information", "important": "Important"}


class Messages:
    def __init__(self, folder: Path, timezone: str = "Europe/London", clock=time.time):
        self.path = Path(folder) / "messages.json"
        self.tz = ZoneInfo(timezone)
        self.clock = clock
        self.items: list[dict] = json.loads(self.path.read_text()) if self.path.exists() else []

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, indent=1))
        os.replace(tmp, self.path)

    def get(self, mid: str) -> dict | None:
        return next((m for m in self.items if m["id"] == mid), None)

    def status(self, m: dict, now: float | None = None) -> str:
        now = self.clock() if now is None else now
        if m.get("ended") or m["until"] <= now:
            return "ended"
        return "showing" if m["from"] <= now else "scheduled"

    def live(self) -> list[dict]:
        """What the floors are sent: everything not yet over (they check the times themselves)."""
        now = self.clock()
        return [{k: m[k] for k in ("id", "to", "text", "level", "from", "until")} for m in self.items if self.status(m, now) != "ended"]

    def _when(self, value, default: float) -> float:
        if value in (None, ""):
            return default
        if isinstance(value, (int, float)):
            return float(value)
        try:
            d = datetime.fromisoformat(str(value))
        except ValueError:
            raise ValueError("Give the times as a date and time.")
        if d.tzinfo is None:
            d = d.replace(tzinfo=self.tz)
        return d.timestamp()

    def add(self, data: dict, by: str, flats: set[str], floors: set[str]) -> tuple[dict | None, str]:
        now = self.clock()
        text = " ".join(str(data.get("text") or "").split())
        if not text:
            return None, "Write the message."
        if len(text) > MAX_TEXT:
            return None, f"Keep it to {MAX_TEXT} characters, so it fits on the screen."
        to = str(data.get("to") or "")
        if not (to == "building" or (to.startswith("floor:") and to[6:] in floors) or (to.startswith("flat:") and to[5:] in flats)):
            return None, "Choose who it's for: a flat, a floor or the whole building."
        level = str(data.get("level") or "info")
        if level not in LEVELS:
            return None, "Choose information or important."
        try:
            start = self._when(data.get("from"), now)
            until = self._when(data.get("until"), max(start, now) + 86400)
        except ValueError as e:
            return None, str(e)
        start = max(start, now) if start < now else start
        if until <= start:
            return None, "It has to end after it starts."
        if until - start > 92 * 86400:
            return None, "Show a message for three months at most."
        if start - now > 366 * 86400:
            return None, "Start it within a year."
        m = {"id": uuid.uuid4().hex[:10], "to": to, "text": text, "level": level, "from": start, "until": until,
             "by": by, "at": now, "ended": 0, "ended_by": ""}
        self.items.append(m)
        self._trim()
        self.save()
        return m, ""

    def end(self, mid: str, by: str) -> dict | None:
        m = self.get(mid)
        if not m or self.status(m) == "ended":
            return None
        m.update({"ended": self.clock(), "ended_by": by})
        self.save()
        return m

    def _trim(self) -> None:
        now = self.clock()
        ended = [m for m in self.items if self.status(m, now) == "ended"]
        for m in sorted(ended, key=lambda x: x.get("ended") or x["until"])[:-KEEP_ENDED] if len(ended) > KEEP_ENDED else []:
            self.items.remove(m)

    def view(self, m: dict) -> dict:
        return {**m, "status": self.status(m)}
