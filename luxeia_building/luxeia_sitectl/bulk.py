"""Control many flats (the owner, 21 December 2026; docs/control-many.md): one change sent to the
whole building, a block (from the building's 3D model), chosen floors or chosen flats, narrowed to
occupied, empty or in-maintenance flats. It goes floor by floor, each flat ticked off as its floor
confirms it, and every flat's change is logged by its floor as a facilities command is. A floor that
doesn't answer is listed with its flats, to send again: nothing is guessed."""

from __future__ import annotations

import asyncio
import uuid

KEEP = 50

# What can be changed, each as the facilities command it sends (web.FACILITIES has its right)
ACTIONS = {
    "maintenance_start": ("Maintenance mode started", "maintenance.start"),
    "maintenance_end": ("Maintenance mode ended", "maintenance.end"),
    "lights_off": ("Lights all off", "lights.all"),
    "lights_on": ("Lights all on", "lights.all"),
    "heating_set": ("Heating set", "heating.override"),
    "heating_max": ("Heating at most", "heating.override"),
    "heating_back": ("Heating given back to tenants", "heating.override"),
    "boost": ("Fresh air boosted", "ventilation.boost"),
    "purge": ("Fresh air purged", "ventilation.purge"),
    "bypass_open": ("Summer bypass opened", "ventilation.bypass"),
    "bypass_closed": ("Summer bypass closed", "ventilation.bypass"),
    "bypass_building": ("Summer bypass given back to the building", "ventilation.bypass"),
    "towel_off": ("Towel rails off", "towel_rail.off"),
    "towel_on": ("Towel rails on", "towel_rail.on"),
    "water_off": ("Water turned off", "water.close"),
    "water_on": ("Water turned back on", "water.reopen"),
}
ONLY = {"all", "occupied", "empty", "maintenance"}


def blocks(model: dict | None) -> list[dict]:
    """Each block of the building's 3D model with its flats, in the model's order."""
    if not model:
        return []
    out = []
    for b in model.get("blocks") or []:
        flats = sorted({str(r["flat"]) for lv in model.get("levels") or [] if lv.get("block") == b.get("id") and lv.get("plan") is not False
                        for r in lv.get("rooms") or [] if r.get("flat") is not None})
        if flats:
            out.append({"id": str(b.get("id")), "name": str(b.get("name") or f"Block {b.get('id')}"), "flats": flats})
    return out


def what(action: dict) -> str:
    """The change in plain words, for the log and the history."""
    key = action.get("do")
    words = ACTIONS[key][0]
    if key == "maintenance_start":
        return "Permanent maintenance mode started" if action.get("permanent") else f"Maintenance mode started for {action.get('hours', 4):g} hours"
    if key in ("heating_set", "heating_max"):
        return f"{words} {'to ' if key == 'heating_set' else ''}{float(action.get('target') or 0):g}°"
    return words


def body_for(action: dict, reason: str, role: str) -> tuple[str, dict]:
    key = action["do"]
    cmd = ACTIONS[key][1]
    b: dict = {"reason": reason}
    if key == "maintenance_start":
        b.update({"permanent": True} if action.get("permanent") else {"hours": float(action.get("hours") or 4)})
    elif key == "maintenance_end":
        if role == "owner":
            b["permanent"] = True     # Luxeia ending it ends a permanent one too
    elif key in ("lights_off", "lights_on"):
        b["on"] = key == "lights_on"
    elif key == "heating_set":
        b["target"] = float(action["target"])
    elif key == "heating_max":
        b["max"] = float(action["target"])
    elif key == "heating_back":
        b["target"] = None
    elif key.startswith("bypass_"):
        b["open"] = {"bypass_open": True, "bypass_closed": False}.get(key)
    return cmd, b


class Bulk:
    """The changes sent to many flats: the one sending now, and the last ones sent (bulk.json)."""

    def __init__(self, site):
        self.site = site
        self.history: list[dict] = site._read("bulk.json", [])
        self.tasks: set = set()

    def _save(self) -> None:
        del self.history[:-KEEP]
        self.site._write("bulk.json", self.history)

    def choose(self, scope: dict, mine: set[str]) -> tuple[list[str], str]:
        """The flats a scope means, of those this person may reach; or why not."""
        site = self.site
        kind = scope.get("kind")
        only = scope.get("only") or "all"
        if only not in ONLY:
            return [], "Choose which flats."
        if kind == "building":
            flats = [f.id for f in site.building.flats]
        elif kind == "block":
            b = next((b for b in blocks(getattr(getattr(site, "model3d", None), "model", None)) if b["id"] == str(scope.get("block"))), None)
            if not b:
                return [], "That block isn't in the building's 3D model."
            known = {f.id for f in site.building.flats}
            flats = [f for f in b["flats"] if f in known]
        elif kind == "floors":
            want = {str(x) for x in scope.get("floors") or []}
            if not want:
                return [], "Choose one or more floors."
            flats = [f.id for f in site.building.flats if f.floor in want]
        elif kind == "flats":
            known = {f.id for f in site.building.flats}
            flats = [str(x) for x in scope.get("flats") or [] if str(x) in known]
            if not flats:
                return [], "Choose one or more flats."
        else:
            return [], "Choose which flats."
        flats = [f for f in flats if f in mine]
        st = site.flats
        if only == "occupied":
            flats = [f for f in flats if (st.get(f) or {}).get("occupied")]
        elif only == "empty":
            flats = [f for f in flats if not (st.get(f) or {}).get("occupied")]
        elif only == "maintenance":
            flats = [f for f in flats if (st.get(f) or {}).get("maintenance")]
        return flats, "" if flats else "No flats you look after match that."

    def start(self, scope: dict, actions: list[dict], flats: list[str], reason: str, who: dict, scope_words: str) -> dict:
        site = self.site
        floor_of = {f: site.building.flat(f).floor for f in flats}
        job = {"id": uuid.uuid4().hex[:10], "at": site.clock(), "by": who["name"], "by_email": who.get("email", ""), "reason": reason, "scope": scope_words,
               "what": "; ".join(what(a) for a in actions), "total": len(flats), "done": 0, "failed": [], "skipped": [], "missed": [],
               "floors": {fl: {"total": sum(1 for f in flats if floor_of[f] == fl), "done": 0, "state": "waiting"}
                          for fl in sorted(set(floor_of.values()), key=lambda x: (len(x), x))},
               "running": True}
        self.history.append(job)
        self._save()
        site.note(f"Sent to {len(flats)} flats ({scope_words}): {job['what']}", who["name"], reason=reason[:200])
        t = asyncio.ensure_future(self._run(job, actions, flats, floor_of, reason, who))
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return job

    async def _run(self, job, actions, flats, floor_of, reason, who) -> None:
        site = self.site
        try:
            for fl, info in job["floors"].items():
                info["state"] = "sending"
                site._tell("bulk", job)
                mine = [f for f in flats if floor_of[f] == fl]

                async def one(fid):
                    for a in actions:
                        cur = (site.flats.get(fid) or {}).get("maintenance") or {}
                        # Already in maintenance mode: kept as it is (its own reason and end)
                        if a["do"] == "maintenance_start" and cur:
                            job["skipped"].append(fid)
                            continue
                        if a["do"] == "maintenance_end" and cur.get("permanent") and who["role"] != "owner":
                            job["skipped"].append(fid)
                            continue
                        cmd, body = body_for(a, reason, who["role"])
                        r = await site.command(fid, cmd, body, who["name"])
                        if not r.get("ok"):
                            return f"{fid}: {r.get('error') or 'no answer'}"
                        # The flat took it, but some of its devices aren't answering (switched off at the
                        # isolator, say): said, never counted as reaching them
                        if r.get("unreached"):
                            job["missed"].append(f"{fid}: {', '.join(r['unreached'])}")
                    return ""

                results = await asyncio.gather(*(one(f) for f in mine))
                bad = [r for r in results if r]
                info["done"] = len(mine) - len(bad)
                job["done"] += info["done"]
                job["failed"] += bad
                info["state"] = "done" if not bad else "some" if info["done"] else "failed"
                site._tell("bulk", job)
        finally:
            job["running"] = False
            job["skipped"] = sorted(set(job["skipped"]))
            self._save()
            site._tell("bulk", job)
            if job["failed"]:
                site.note(f"Not reached ({job['what']}): " + "; ".join(job["failed"][:20]), who["name"])
            if job["missed"]:
                site.note(f"Devices not answering, so not changed ({job['what']}): " + "; ".join(job["missed"][:20]), who["name"])
