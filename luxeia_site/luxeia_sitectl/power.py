"""Live power and today's energy (docs/live-view.md): each flat's power
readings, as they arrive on the site bus, added up over the day by floor and
by circuit, and what empty flats used (avoidable spend). Kept by the site
controller in power_today.json and started afresh at midnight.

Each flat's figures: whole_flat (its meter) split into sockets, lights (the
light circuits added up), each appliance, and the rest. A reading holds until
the next one (the floors send a flat's state when it changes, so a steady
reading isn't sent again) while the flat's floor is answering; a floor that
stops answering stops counting, and a gap longer than MAX_GAP (the site
controller itself stopped) counts no more than that.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

MAX_GAP = 900  # seconds a reading is held for, at most
SAVE_EVERY = 300


def circuits(st: dict) -> dict[str, float]:
    """A flat's power now, in watts, by circuit (only what it measures)."""
    p = st.get("power") or {}
    lights = [l.get("power") for l in st.get("lights") or [] if isinstance(l.get("power"), (int, float))]
    out: dict[str, float] = {}
    if isinstance(p.get("sockets"), (int, float)):
        out["sockets"] = float(p["sockets"])
    if lights:
        out["lights"] = float(sum(lights))
    for name, w in (p.get("appliances") or {}).items():
        if isinstance(w, (int, float)):
            out[f"appliance:{name}"] = float(w)
    parts = sum(out.values())
    whole = p.get("whole_flat")
    if isinstance(whole, (int, float)):
        out["other"] = max(0.0, float(whole) - parts)
        out["total"] = float(whole)
    else:
        out["total"] = parts
    return out


class PowerToday:
    def __init__(self, folder: Path, timezone: str = "Europe/London", clock=time.time):
        self.path = Path(folder) / "power_today.json"
        self.tz = ZoneInfo(timezone)
        self.clock = clock
        saved = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.day = saved.get("day", "")
        self.flats: dict[str, dict] = saved.get("flats", {})   # fid → {"kwh": {circuit: kWh}, "void_kwh": kWh}
        self.now: dict[str, dict] = {}                          # fid → {"w": {circuit: W}, "at": t, "occupied": bool}
        self.saved = 0.0
        self._roll()

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), self.tz).date().isoformat()

    def _roll(self) -> None:
        if self.day != self._today():
            self.day, self.flats = self._today(), {}

    def _add(self, fid: str, until: float) -> None:
        last = self.now.get(fid)
        if not last:
            return
        dt = min(max(0.0, until - last["at"]), MAX_GAP)
        if dt:
            f = self.flats.setdefault(fid, {"kwh": {}, "void_kwh": 0.0})
            for c, w in last["w"].items():
                f["kwh"][c] = f["kwh"].get(c, 0.0) + w * dt / 3_600_000
            if not last["occupied"]:
                f["void_kwh"] += last["w"].get("total", 0.0) * dt / 3_600_000
        last["at"] = until

    def reading(self, fid: str, st: dict) -> None:
        """A flat's new state from its floor."""
        now = self.clock()
        self._roll()
        self._add(fid, now)
        if st.get("stale"):
            self.now.pop(fid, None)
            return
        self.now[fid] = {"w": circuits(st), "at": now, "occupied": bool(st.get("occupied"))}

    def tick(self, answering: set[str] | None = None) -> None:
        """Every minute: the readings held so far are counted (only for flats whose floor is
        answering, if given), and kept now and then."""
        now = self.clock()
        before = self.day
        for fid in list(self.now):
            if answering is not None and fid not in answering:
                self.now.pop(fid, None)  # its floor went quiet: nothing counted until it's heard again
                continue
            self._add(fid, now)
        self._roll()
        if before != self.day:
            for v in self.now.values():
                v["at"] = now
        if now - self.saved >= SAVE_EVERY:
            self.save()

    def save(self) -> None:
        self.saved = self.clock()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"day": self.day, "flats": self.flats}))
        os.replace(tmp, self.path)

    def view(self, flats_by_floor: dict[str, list[str]], price_p: float, occupied: dict[str, bool]) -> dict:
        """Now and today for these floors' flats (the ones the person may see)."""
        out = {"day": self.day, "floors": [], "circuits_now": {}, "circuits_today": {}, "now_w": 0.0, "today_kwh": 0.0,
               "void_kwh": 0.0, "price_p": price_p, "void_flats": []}
        for floor, fids in flats_by_floor.items():
            fw = fk = fv = 0.0
            for fid in fids:
                n = self.now.get(fid)
                if n:
                    fw += n["w"].get("total", 0.0)
                    for c, w in n["w"].items():
                        if c != "total":
                            out["circuits_now"][c] = out["circuits_now"].get(c, 0.0) + w
                t = self.flats.get(fid)
                if t:
                    fk += t["kwh"].get("total", 0.0)
                    fv += t["void_kwh"]
                    for c, k in t["kwh"].items():
                        if c != "total":
                            out["circuits_today"][c] = out["circuits_today"].get(c, 0.0) + k
                    if t["void_kwh"] >= 0.005:
                        out["void_flats"].append({"flat": fid, "kwh": round(t["void_kwh"], 3), "empty_now": not occupied.get(fid, False)})
            out["floors"].append({"floor": floor, "now_w": round(fw, 1), "today_kwh": round(fk, 3), "void_kwh": round(fv, 3),
                                  "reporting": sum(1 for f in fids if f in self.now), "flats": len(fids)})
            out["now_w"] += fw
            out["today_kwh"] += fk
            out["void_kwh"] += fv
        out["void_flats"].sort(key=lambda x: -x["kwh"])
        out["void_flats"] = out["void_flats"][:20]
        out["circuits_now"] = {k: round(v, 1) for k, v in out["circuits_now"].items()}
        out["circuits_today"] = {k: round(v, 3) for k, v in out["circuits_today"].items()}
        out["now_w"] = round(out["now_w"], 1)
        out["today_kwh"] = round(out["today_kwh"], 3)
        out["void_kwh"] = round(out["void_kwh"], 3)
        out["today_pounds"] = round(out["today_kwh"] * price_p / 100, 2)
        out["void_pounds"] = round(out["void_kwh"] * price_p / 100, 2)
        return out
