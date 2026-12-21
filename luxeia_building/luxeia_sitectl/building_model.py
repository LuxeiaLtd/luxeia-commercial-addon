"""The building's 3D model, for the facilities app's Building page (docs/building-3d.md).

Traced from the architect's plans and uploaded on Luxeia's admin page (the building's card), it's
fetched here with this NUC's own key (/v1/building-model), checked, and kept beside the layout
(building-model.json) so the app has it without the internet. It's asked for again every 15 minutes;
a new one is used at once (nothing restarts). An engineer can give one by hand
(/config/building-model.json, which wins). It holds shapes and flat numbers only: no secrets, no names.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
from pathlib import Path

import aiohttp

log = logging.getLogger("luxeia_sitectl.building_model")

EVERY = 900
KINDS = {"studio", "corridor", "core", "plant", "bunk"}
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,23}$")


def _num(v, lo, hi) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi


def _poly(p) -> bool:
    return isinstance(p, list) and 3 <= len(p) <= 200 and all(
        isinstance(pt, list) and len(pt) == 2 and _num(pt[0], -1000, 1000) and _num(pt[1], -1000, 1000) for pt in p)


def problems(m) -> list[str]:
    """What's wrong with a model, in plain words (the update server's own check, building-model.js)."""
    if not isinstance(m, dict):
        return ["the model isn't an object"]
    out = []
    if m.get("format") != 1:
        out.append('"format" is 1')
    blocks = m.get("blocks") if isinstance(m.get("blocks"), list) else []
    ids = {b.get("id") for b in blocks if isinstance(b, dict) and ID.match(str(b.get("id", "")))}
    if not blocks or len(blocks) > 20 or len(ids) != len(blocks):
        out.append("it has 1 to 20 blocks, each with its own id")
    out += [f"block {b.get('id')}'s outline isn't a shape" for b in blocks if isinstance(b, dict) and not _poly(b.get("outline"))]
    levels = m.get("levels") if isinstance(m.get("levels"), list) else []
    if not levels or len(levels) > 200:
        out.append("it has 1 to 200 levels")
    for lv in levels:
        if not isinstance(lv, dict) or not ID.match(str(lv.get("id", ""))) or lv.get("block") not in ids \
                or not _num(lv.get("ffl"), -50, 500) or not isinstance(lv.get("rooms"), list):
            out.append(f"level {lv.get('id') if isinstance(lv, dict) else '?'} isn't complete")
            continue
        for r in lv["rooms"]:
            if not isinstance(r, dict) or r.get("kind") not in KINDS or not _poly(r.get("poly")) \
                    or (r.get("flat") is not None and not ID.match(str(r["flat"]))):
                out.append(f"level {lv['id']} has a room that isn't complete")
                break
    return out[:10]


class BuildingModel:
    def __init__(self, data: Path, watched, override: Path | None = None):
        self.path = Path(data) / "building-model.json"
        self.watched = watched
        self.override = Path(override) if override else None
        self.model: dict | None = None
        self.version = ""
        self.problem = ""
        self._load()

    def _load(self) -> None:
        if self.override and self.override.exists():
            try:
                m = json.loads(self.override.read_text(encoding="utf-8"))
                if not problems(m):
                    self.model, self.version = m, "by-hand"
                    log.info("Using the 3D model given by hand (%s)", self.override)
                    return
                log.warning("The 3D model given by hand (%s) has problems: %s", self.override, "; ".join(problems(m)))
            except (OSError, ValueError) as e:
                log.warning("The 3D model given by hand (%s) can't be read: %s", self.override, e)
        try:
            kept = json.loads(self.path.read_text())
            if isinstance(kept.get("model"), dict) and not problems(kept["model"]):
                self.model, self.version = kept["model"], str(kept.get("version", ""))
        except (OSError, ValueError):
            pass

    def _keep(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"model": self.model, "version": self.version}))
        os.replace(tmp, self.path)

    async def check(self, http: aiohttp.ClientSession) -> bool:
        """Asks the update server; True if the model changed."""
        if self.version == "by-hand" or not self.watched:
            return False
        key = await self.watched.key(http)
        if not key:
            return False
        w = self.watched
        async with http.get(f"{w.server}/v1/building-model", headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
            if r.status == 404 and r.content_type != "application/json":
                return False   # an update server from before 3D models: nothing to show yet
            body = await r.json(content_type=None) if r.content_type == "application/json" else {}
            if r.status != 200:
                self.problem = f"The building's 3D model couldn't be fetched: {body.get('error') or r.status}"
                return False
        m, version = body.get("model"), str(body.get("version") or "")
        if m is None:
            changed = self.model is not None
            self.model, self.version, self.problem = None, "", ""
        else:
            bad = problems(m)
            if bad:
                self.problem = "The building's 3D model has problems, so it isn't shown: " + "; ".join(bad)
                return False
            changed = version != self.version
            self.model, self.version, self.problem = m, version, ""
        if changed:
            self._keep()
            log.info("The building's 3D model %s", "is new" if self.model else "was taken away")
        return changed

    async def run(self, changed=None) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
            while True:
                try:
                    if await self.check(http) and changed:
                        changed()
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    log.debug("3D model not checked: %s", e)
                except Exception:  # never stop over it
                    log.exception("3D model check failed")
                await asyncio.sleep(EVERY)
