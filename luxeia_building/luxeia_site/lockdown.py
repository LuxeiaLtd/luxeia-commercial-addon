"""Lockdown: what a building does when Luxeia or its facilities team think it's
under attack or compromised (docs/security.md › Lockdown; the owner, 2 December 2026).

Three levels, each adding to the one before:

  1 Watch      every sign-in and refused request is noted and counted, contractors
               can't sign in, settings, staff and updates are frozen
  2 Lockdown   the students' app is paused and every phone signed out; only Luxeia
               and facilities managers can sign in to the facilities app
  3 Isolate    each floor leaves the site bus and runs its flats on its own; the
               facilities NUC talks only to Luxeia's update server

Leak shut-off, frost protection, heating and every flat's own rules never stop:
they don't depend on any of this.

Luxeia starts any level, and ends it, on its admin page: the update server signs it
with Luxeia's approval key ({"product": "lockdown", "building": id, "level": n,
"reason": …, "by": …, "seq": n, "issued": …}) and every controller checks the
signature itself (approval.py), so neither the internet nor a stranger on the
building network can end one. Facilities managers can start Watch or Lockdown
from the facilities app (when they can't reach Luxeia, or can't wait); only
Luxeia's signed word, issued after theirs, ends it.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import approval

OFF, WATCH, LOCKDOWN, ISOLATE = 0, 1, 2, 3
NAMES = {OFF: "Normal", WATCH: "Watch", LOCKDOWN: "Lockdown", ISOLATE: "Isolate"}
WHAT = {
    OFF: "Everything as normal.",
    WATCH: "Every sign-in and refused request is noted, contractors can't sign in, and settings, staff and updates are frozen.",
    LOCKDOWN: "Watch, and the students' app is paused with every phone signed out; only Luxeia and facilities managers can sign in.",
    ISOLATE: "Lockdown, and each floor leaves the site bus and runs its flats on its own; the facilities NUC talks only to Luxeia.",
}
LOCAL_MAX = LOCKDOWN   # what facilities may start themselves


def _when(iso: str) -> float:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def check(signed: dict | None, building: str, folder: Path = approval.KEYS, last_seq: int = 0) -> dict:
    """The signed lockdown's contents, checked; raises approval.ApprovalError (plain words) if
    it can't be trusted."""
    if not signed or not signed.get("manifest") or not signed.get("sig"):
        raise approval.ApprovalError("no lockdown")
    if not approval.signed(str(signed["manifest"]), str(signed["sig"]), folder):
        raise approval.ApprovalError("the lockdown isn't signed by Luxeia's approval key")
    try:
        m = json.loads(signed["manifest"])
    except ValueError as e:
        raise approval.ApprovalError("the lockdown can't be read") from e
    if m.get("product") != "lockdown":
        raise approval.ApprovalError("it isn't a lockdown")
    if m.get("building") != building:
        raise approval.ApprovalError("the lockdown is for another building")
    if not isinstance(m.get("seq"), int) or m["seq"] < last_seq:
        raise approval.ApprovalError("the lockdown is older than one already seen")
    if m.get("level") not in NAMES:
        raise approval.ApprovalError("the lockdown has no level")
    return m


class State:
    """The building's lockdown as this controller knows it, kept in its folder (lockdown.json),
    so a restart keeps it and it holds without the internet."""

    def __init__(self, folder: Path, building: str = "", keys: Path = approval.KEYS, clock=time.time):
        self.path = Path(folder) / "lockdown.json"
        self.building = building
        self.keys = keys
        self.clock = clock
        try:
            saved = json.loads(self.path.read_text())
        except (OSError, ValueError):
            saved = {}
        self.signed: dict | None = saved.get("signed")   # the last good {manifest, sig}
        self.luxeia: dict | None = saved.get("luxeia")   # its checked contents
        self.local: dict | None = saved.get("local")     # {level, reason, by, at}: facilities'

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"signed": self.signed, "luxeia": self.luxeia, "local": self.local}))
        tmp.replace(self.path)

    # --- the level in force ---------------------------------------------------------
    def _local_counts(self) -> bool:
        if not self.local:
            return False
        # Luxeia's word issued after facilities started theirs replaces it (that's how one ends)
        return not self.luxeia or float(self.local.get("at") or 0) > _when(self.luxeia.get("issued", ""))

    @property
    def level(self) -> int:
        a = int((self.luxeia or {}).get("level") or 0)
        b = int(self.local.get("level") or 0) if self._local_counts() else 0
        return max(a, b)

    def view(self) -> dict:
        lvl = self.level
        local = self._local_counts() and int(self.local.get("level") or 0) == lvl and lvl > int((self.luxeia or {}).get("level") or 0)
        src = self.local if local else (self.luxeia or {})
        out = {"level": lvl, "name": NAMES[lvl], "what": WHAT[lvl]}
        if lvl:
            # Luxeia's word names Luxeia (its signature carries who on Luxeia's team, for the record)
            out.update({"by": src.get("by", "") if local else "Luxeia", "reason": src.get("reason", ""),
                        "since": float(src.get("at") or 0) if local else _when(src.get("issued", "")),
                        "source": "facilities" if local else "luxeia"})
        return out

    # --- changes ------------------------------------------------------------------------
    def accept(self, signed: dict | None) -> bool:
        """Luxeia's signed lockdown (from the update server, or passed on by the site controller):
        True if it changed anything. Raises approval.ApprovalError if it can't be trusted."""
        if not signed:
            return False
        if self.signed and signed.get("manifest") == self.signed.get("manifest"):
            return False
        m = check(signed, self.building, self.keys, int((self.luxeia or {}).get("seq") or 0))
        self.signed, self.luxeia = {"manifest": signed["manifest"], "sig": signed["sig"]}, m
        if self.local and not self._local_counts():
            self.local = None
        self._save()
        return True

    def start_local(self, level: int, reason: str, by: str) -> str:
        """Facilities starting Watch or Lockdown: '' or why not (plain words)."""
        if level not in (WATCH, LOCKDOWN):
            return "Facilities can start Watch or Lockdown. Isolate, and ending one, is Luxeia's."
        if level <= self.level:
            return f"The building is already in {NAMES[self.level]}."
        if not str(reason or "").strip():
            return "Say why, for the log and for Luxeia."
        self.local = {"level": level, "reason": str(reason).strip()[:300], "by": str(by)[:120], "at": self.clock()}
        self._save()
        return ""

    def from_site(self, local: dict | None) -> bool:
        """A floor: facilities' own lockdown, as the site controller passes it on over the site bus
        (which only the building's controllers can use)."""
        local = local if isinstance(local, dict) and local.get("level") in (WATCH, LOCKDOWN) else None
        if local == self.local:
            return False
        before = self.level
        self.local = {k: local[k] for k in ("level", "reason", "by", "at") if k in local} if local else None
        self._save()
        return self.level != before
