"""The building's layout for this controller, from Luxeia's update server (docs/data-model.md).

The building's floors, flats and devices, what a standard flat has and its
starting settings are kept on Luxeia's admin page (Buildings › the building ›
Flats and layout), so nothing is copied to a NUC. Each controller fetches them
with its own key (the one its set-up code gave it, watched.py) from
/v1/building-site, checks them itself (model.building_from_dict) and keeps its
last good copy (layout.json in its folder), so it starts and runs without the
internet. Every 15 minutes it asks again; when the layout has changed and is
good, the controller restarts itself to use it (the Supervisor starts it
again). A layout with a problem is never used: the old one is kept and the
problem said, in its log and its health report.

An engineer can still give a site file by hand (/config/site.json, which wins).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

import aiohttp

from .model import Building, SiteError, building_from_dict

log = logging.getLogger("luxeia_site.layout")

EVERY = 900          # how often it asks for changes
FIRST_WAIT, MAX_WAIT = 10, 300


def building_of(doc: dict) -> Building:
    return building_from_dict(doc.get("building") or {}, doc.get("template"), doc.get("flats") or [])


class Layout:
    def __init__(self, data: Path, watched, override: Path | None = None):
        self.path = Path(data) / "layout.json"
        self.watched = watched
        self.override = Path(override) if override else None
        self.problem = ""   # plain words, for the log and the health report
        self.version = ""
        self.extra: dict = {}   # what else the server said (the facilities controller's first account code)

    # --- kept copy -----------------------------------------------------------------
    def _kept(self) -> dict:
        try:
            k = json.loads(self.path.read_text())
            return k if isinstance(k.get("site"), dict) else {}
        except (OSError, ValueError):
            return {}

    def _keep(self, got: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(got))
        os.replace(tmp, self.path)

    # --- from the server -----------------------------------------------------------
    async def fetch(self, http: aiohttp.ClientSession) -> dict | None:
        """{site, version, …} from the update server, checked; None (and self.problem) if not."""
        w = self.watched
        if not w:
            self.problem = "No building layout yet: put this NUC's Luxeia set-up code in the add-on's configuration"
            return None
        key = await w.key(http)
        if not key:
            self.problem = "No building layout yet: put this NUC's Luxeia set-up code in the add-on's configuration"
            return None
        async with http.get(f"{w.server}/v1/building-site", headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
            body = await r.json(content_type=None) if r.content_type == "application/json" else {}
            if r.status != 200:
                self.problem = f"The building's layout couldn't be fetched: {body.get('error') or f'the update server answered {r.status}'}"
                return None
        try:
            building_of(body.get("site") or {})
        except SiteError as e:
            self.problem = "The building's layout on Luxeia's admin page has problems, so the last good one is kept: " + "; ".join(e.problems)
            return None
        self.problem = ""
        return body

    # --- what the controller starts with --------------------------------------------
    async def first(self) -> tuple[Building, dict]:
        """(the building, its layout) to start with: the engineer's site file, else the
        server's (kept for next time), else the kept copy if the server can't be reached,
        else it waits and asks again until it can."""
        if self.override and self.override.exists():
            s = json.loads(self.override.read_text(encoding="utf-8"))
            log.info("Using the site file given by hand (%s)", self.override)
            return building_of(s), s
        kept = self._kept()
        wait = FIRST_WAIT
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            while True:
                try:
                    got = await self.fetch(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    got, self.problem = None, f"Luxeia's update server couldn't be reached for the building's layout ({type(e).__name__})"
                if got:
                    self._keep(got)
                    kept = got
                if kept:
                    if not got and self.problem:
                        log.warning("%s: starting with the layout kept from before", self.problem)
                    self.version = kept.get("version", "")
                    self.extra = {k: v for k, v in kept.items() if k not in ("site", "version")}
                    return building_of(kept["site"]), kept["site"]
                log.warning("%s. Trying again", self.problem)
                await asyncio.sleep(wait)
                wait = min(wait * 2, MAX_WAIT)

    async def watch(self, changed) -> None:
        """Asks every 15 minutes; when the layout is new and good, calls changed()."""
        if self.override and self.override.exists():
            return
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            while True:
                await asyncio.sleep(float(os.environ.get("LUXEIA_LAYOUT_EVERY", EVERY)))
                try:
                    got = await self.fetch(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                    continue  # it runs on what it has
                if self.problem:
                    log.warning("%s", self.problem)
                if got and got.get("version") != self.version:
                    self._keep(got)
                    log.warning("The building's layout changed on Luxeia's admin page: restarting to use it")
                    changed()
                    return
                if got:
                    self.extra = {k: v for k, v in got.items() if k not in ("site", "version")}


def restart(module: str) -> None:
    """Starts this controller again in place (the same process, so the add-on keeps running)."""
    import sys

    logging.shutdown()
    os.execv(sys.executable, [sys.executable, "-m", module])
