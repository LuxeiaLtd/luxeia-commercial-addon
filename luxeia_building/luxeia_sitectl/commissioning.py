"""Commissioning (docs/commissioning.md › In the facilities app): each flat,
floor and the building checked off as it's set up, so everyone can see what's
complete. Each has automatic checks, read live from what the floors report,
and hand tests ticked on site (who and when), then a sign-off. A signed-off
flat that later fails an automatic check is flagged, not quietly kept "done".

Kept by the site controller in commissioning.json. The hand tests are a
setting with sensible defaults (the flat sheet in docs/commissioning.md).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

DEFAULT_TESTS = {
    "flat": [
        ("tool", "The commissioning tool's check passed for the flat (apply, then check)"),
        ("switches", "Each wall switch works its light"),
        ("screen", "The screen shows the flat, and each light, heating − and +, and Boost work from it"),
        ("radiator", "The radiator heats when the target is raised"),
        ("ventilation", "Each ventilation mode runs (listen, or check the unit's display)"),
        ("leak", "The leak test: wetting the sensor turns the water off within 30 seconds, with the floor's NUC unplugged and with it running"),
        ("leak_alert", "The leak test: wetting the sensor raises the red leak alert (this flat has no water valve, so the water stays on)"),
        ("updates", "Each device's own automatic firmware updates are switched off (in its own settings page or app): Luxeia installs firmware deliberately"),
        ("tidy", "Devices labelled, covers on, and the flat left tidy"),
    ],
    "floor": [
        ("ups", "The floor's NUC and network switch are on the UPS"),
        ("code", "The floor's controller has its Luxeia set-up code (it shows on the update server's Buildings page)"),
        ("backups", "Home Assistant backs up daily to Home Assistant Cloud, 7 kept on the NUC (runbook step 3)"),
        ("labels", "The NUC is labelled with its floor"),
    ],
    "building": [
        ("network", "The network company has confirmed the building's network (network requirements)"),
        ("site_ups", "The facilities NUC and the core switch are on the UPS"),
        ("site_backups", "The facilities NUC backs up daily to Home Assistant Cloud"),
        ("phones", "Facilities' phones get alerts: a test alert reached each one"),
        ("trained", "The facilities team have been shown the facilities app"),
    ],
}
# A flat's test that's only for a flat with a certain device: a flat is asked only about what
# Home Assistant found in its area (nothing is assumed: a room without a valve has no valve test)
NEEDS = {"switches": "lights", "screen": "screen", "radiator": "heating", "ventilation": "ventilation",
         "leak": "valve", "leak_alert": "sensor_only", "updates": "devices"}
# Tests added to the defaults after a building may have saved its list: added to it once
LATER_DEFAULTS = {"flat": ["leak_alert", "updates"]}
PROOF_DAYS = 365


def device_set(devices: list[dict]) -> list[str]:
    """A flat's devices as "id|name", to see later whether they've changed."""
    return sorted({f"{d.get('mac') or ''}|{d.get('name') or d.get('type') or ''}" for d in devices or []})  # a leak shut-off seen within this long counts as proved


def _tid(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:24] or "test"


class Commissioning:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / "commissioning.json"
        self.clock = clock
        saved = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.tests: dict[str, list[dict]] = saved.get("tests") or {k: [{"id": i, "text": t} for i, t in v] for k, v in DEFAULT_TESTS.items()}
        self.added: list[str] = saved.get("added") if "tests" in saved else [f"{k}:{i}" for k, ids in LATER_DEFAULTS.items() for i in ids]
        self._add_later_defaults()
        self.ticks: dict[str, dict[str, dict]] = saved.get("ticks", {})     # "flat:3.04" → {test id: {by, at, note}}
        self.signed: dict[str, dict] = saved.get("signed", {})              # "flat:3.04" → {by, at, note}
        self.proofs: dict[str, dict] = saved.get("proofs", {})              # "flat:3.04" → {"leak": at}

    def _add_later_defaults(self) -> None:
        """A test added to the defaults since this building saved its list joins it, once (in its
        default place); one taken out of the list afterwards stays out."""
        added = set(self.added or [])
        for kind, ids in LATER_DEFAULTS.items():
            order = [i for i, _ in DEFAULT_TESTS[kind]]
            for tid in ids:
                if f"{kind}:{tid}" in added:
                    continue
                added.add(f"{kind}:{tid}")
                have = self.tests.setdefault(kind, [])
                if any(t["id"] == tid for t in have):
                    continue
                text = dict(DEFAULT_TESTS[kind])[tid]
                after = order[:order.index(tid)]
                at = max((n + 1 for n, t in enumerate(have) if t["id"] in after), default=len(have))
                have.insert(at, {"id": tid, "text": text})
        self.added = sorted(added)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"tests": self.tests, "added": self.added, "ticks": self.ticks, "signed": self.signed, "proofs": self.proofs}, indent=1))
        os.replace(tmp, self.path)

    @staticmethod
    def flat_has(st: dict | None) -> set[str] | None:
        """What a flat has, from what its floor found in its area (None: not heard from yet)."""
        if not st:
            return None
        w = st.get("water") or {}
        devices = st.get("devices") or []
        has = {"lights"} if st.get("lights") else set()
        if st.get("heating"):
            has.add("heating")
        if st.get("ventilation"):
            has.add("ventilation")
        if w.get("valve") is not None:
            has.add("valve")
        elif w.get("sensor"):
            has.add("sensor_only")
        if st.get("screen") or any(d.get("type") == "shelly_wall_display" for d in devices):
            has.add("screen")
        if devices:
            has.add("devices")
        return has

    # --- what the floors show ----------------------------------------------------------
    def see_flat(self, fid: str, st: dict) -> bool:
        """A flat's state from its floor: a leak with the water off proves the shut-off. True if newly proved."""
        w = st.get("water") or {}
        if (w.get("leak") or w.get("latched")) and w.get("valve") == "closed":
            p = self.proofs.setdefault(f"flat:{fid}", {})
            first = "leak" not in p
            p["leak"] = self.clock()
            self.save()
            return first
        return False

    @staticmethod
    def flat_auto(fid: str, st: dict | None, floor: dict) -> list[dict]:
        """The flat's automatic checks: (id, what, ok, why when not)."""
        def c(cid, text, ok, why=""):
            return {"id": cid, "text": text, "ok": bool(ok), "why": "" if ok else why}
        floor_ok = bool(floor.get("online")) and bool(floor.get("ready"))
        if not st:
            return [c("floor", "Its floor's controller is answering and ready", floor_ok,
                      "Its floor's controller isn't answering, or isn't ready yet" if not floor_ok else ""),
                    c("seen", "The building has heard from the flat", False, "Nothing heard from this flat yet: check its floor's controller has it in its site file")]
        devices = st.get("devices") or []
        down = [d["name"] for d in devices if not d.get("online") and not d.get("sleeps")]
        w = st.get("water") or {}
        alerts = st.get("alerts") or []
        red = [a.get("text") or a.get("id") for a in alerts if a.get("level") == "red"]
        guard = next((a for a in alerts if a.get("id") in ("leak_guard", "flood_unplugged")), None)
        # Only checks for the devices this flat has: no building is assumed to have any of them
        types = {d.get("type") for d in devices}
        checks = [
            c("floor", "Its floor's controller is answering and ready", floor_ok, "Its floor's controller isn't answering, or isn't ready yet"),
            c("devices", "It has devices in its area in Home Assistant", bool(devices),
              "No devices yet: put the flat's devices in its area in its floor's Home Assistant"),
            c("found", "It has everything the building's standard flat has", not st.get("missing"), "Missing: " + ", ".join(st.get("missing") or [])),
            c("answering", "Every device is answering", not down, "Not answering: " + ", ".join(down)),
        ]
        if w.get("sensor"):
            checks.append(c("sensor", "The leak sensor is reporting", bool(w.get("sensor_seen")) and not w.get("sensor_unplugged"),
                            "The leak sensor hasn't reported yet (press its button to wake it)" if not w.get("sensor_unplugged") else "The leak sensor's probe is unplugged"))
        if w.get("valve") is not None:
            checks.append(c("valve", "The water valve is answering", w.get("online"), "The water valve isn't answering"))
        if w.get("sensor") and w.get("valve") is not None:
            checks.append(c("guard", "The leak guard on the flat's own relay is running", guard is None, (guard or {}).get("text", "")))
        if "shelly_wall_display" in types or st.get("screen"):
            checks.append(c("screen", "The flat's screen is set up", st.get("screen"), "No screen set up for this flat yet (set it up from its code)"))
        checks.append(c("alerts", "No urgent alerts", not red, "Urgent: " + "; ".join(red)))
        return checks

    def leak_proved(self, fid: str) -> float:
        at = (self.proofs.get(f"flat:{fid}") or {}).get("leak", 0)
        return at if at and self.clock() - at < PROOF_DAYS * 86400 else 0

    # --- where each stands --------------------------------------------------------------
    def sheet(self, scope: str, auto: list[dict], has: set[str] | None = None) -> dict:
        """has: what a flat has (flat_has); its tests for devices it hasn't are left out."""
        kind = scope.split(":")[0]
        ticks = self.ticks.get(scope, {})
        tests = [t for t in self.tests.get(kind, []) if kind != "flat" or has is None or NEEDS.get(t["id"]) in (None, *has)]
        hand = [{**t, "done": t["id"] in ticks, **({"by": ticks[t["id"]]["by"], "at": ticks[t["id"]]["at"], "note": ticks[t["id"]].get("note", "")} if t["id"] in ticks else {})}
                for t in tests]
        auto_ok = all(a["ok"] for a in auto)
        hand_ok = all(h["done"] for h in hand)
        signed = self.signed.get(scope)
        if signed:
            status = "signed" if auto_ok else "attention"
        elif auto_ok and hand_ok:
            status = "ready"
        elif any(h["done"] for h in hand) or any(a["ok"] for a in auto if a["id"] not in ("floor",)):
            status = "progress"
        else:
            status = "todo"
        done = sum(a["ok"] for a in auto) + sum(h["done"] for h in hand)
        return {"scope": scope, "status": status, "auto": auto, "hand": hand, "signed": signed, "done": done, "total": len(auto) + len(hand)}

    # --- changes ------------------------------------------------------------------------
    def tick(self, scope: str, test: str, done: bool, by: str, note: str = "") -> str:
        kind = scope.split(":")[0]
        if test not in {t["id"] for t in self.tests.get(kind, [])}:
            return "That test isn't on the list any more."
        ticks = self.ticks.setdefault(scope, {})
        if done:
            ticks[test] = {"by": by, "at": self.clock(), "note": " ".join(str(note or "").split())[:300]}
        else:
            ticks.pop(test, None)
            self.signed.pop(scope, None)  # untick something signed off: it isn't signed off any more
        self.save()
        return ""

    def sign(self, scope: str, by: str, note: str = "", devices: list[dict] | None = None) -> None:
        self.signed[scope] = {"by": by, "at": self.clock(), "note": " ".join(str(note or "").split())[:300],
                              **({"devices": device_set(devices)} if devices is not None else {})}
        self.save()

    def devices_check(self, scope: str, st: dict | None) -> dict | None:
        """A signed-off flat whose devices have changed in Home Assistant since (one moved into or
        out of its area): it needs a look, as a device in the wrong area works the wrong flat."""
        was = (self.signed.get(scope) or {}).get("devices")
        if was is None or not st:
            return None
        now = device_set(st.get("devices") or [])
        added = [d for d in now if d not in was]
        gone = [d for d in was if d not in now]
        why = "; ".join(x for x in (("Added: " + ", ".join(d.split("|")[1] for d in added)) if added else "",
                                    ("Gone: " + ", ".join(d.split("|")[1] for d in gone)) if gone else "") if x)
        return {"id": "devices", "text": "Its devices are the ones it was signed off with", "ok": not (added or gone),
                "why": (why + ". Check the flat's area in Home Assistant, then sign it off again") if why else ""}

    def unsign(self, scope: str) -> bool:
        if self.signed.pop(scope, None):
            self.save()
            return True
        return False

    def save_tests(self, data: dict) -> str:
        """{"flat": [text or {id, text}…], "floor": […], "building": […]}: ticks of tests kept keep their ticks."""
        new = {}
        for kind in ("flat", "floor", "building"):
            items = data.get(kind, [x["text"] for x in self.tests.get(kind, [])])
            if not isinstance(items, list) or len(items) > 40:
                return "Give each list as up to 40 tests."
            out, seen = [], set()
            old = {t["text"]: t["id"] for t in self.tests.get(kind, [])}
            for it in items:
                text = " ".join(str(it.get("text") if isinstance(it, dict) else it or "").split())[:200]
                if not text:
                    continue
                tid = (it.get("id") if isinstance(it, dict) else None) or old.get(text) or _tid(text)
                while tid in seen:
                    tid += "_2"
                seen.add(tid)
                out.append({"id": tid, "text": text})
            new[kind] = out
        self.tests = new
        self.save()
        return ""
