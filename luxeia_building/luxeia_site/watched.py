"""Watched by Luxeia's update server (docs/releases.md › Watching buildings).

Each controller add-on (the floor controllers and the site controller) tells
Luxeia's update server every 5 minutes that it's running, and whether this
NUC's Home Assistant answers: the residential homes' heartbeat, the same
server. Report only: the server never asks anything of a building, and
nothing here can change one. When a building or a floor goes quiet, Luxeia
is emailed (one email for a whole building, not one per NUC).

The controller gets its key from a short set-up code made on the admin page
(Buildings), typed into the add-on's "Luxeia set-up code" option. The code is
swapped for the key once (/v1/enrol, saying which controller this is, so a
code typed into the wrong floor's NUC is refused before it's used up) and
the key is kept in the add-on's own folder. A code already swapped is
remembered (by its hash), so restarting doesn't spend it again; a different
code is swapped anew. The option can also hold the key itself (lxh_…).

The key and the code are never logged, never put in an address, and never
leave this NUC except to the update server.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import aiohttp

log = logging.getLogger("luxeia_site.watched")

SERVER = "https://updates.luxeia.co.uk"
EVERY = 300          # the server says how often (its answer's "every")
RETRY_REFUSED = 3600  # a code or key the server refused: try again hourly, not every beat
KEY = re.compile(r"^lxh_[A-Za-z0-9_-]{20,}$")


def code_shape(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


class Watched:
    """role 'site' or 'floor' (with its floor); core() says 'up', 'down' or '' (can't tell)."""

    def __init__(self, data: Path, role: str, floor: str, version: str, option: str,
                 core: Callable[[], str], server: str = SERVER):
        self.dir = Path(data)
        self.role, self.floor, self.version = role, floor, version
        self.option = (option or "").strip()
        self.core = core
        self.server = (server or SERVER).rstrip("/")
        self.problem = ""   # plain words, for the floor's status and the log
        self.set_up = False
        self.last_beat = ""
        self._said = ""

    # --- the key ---------------------------------------------------------------

    @property
    def _key_file(self) -> Path:
        return self.dir / "luxeia-key"

    @property
    def _code_file(self) -> Path:
        return self.dir / "luxeia-key-code"

    def _save_key(self, key: str, code_hash: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        for path, text in ((self._key_file, key), (self._code_file, code_hash)):
            tmp = path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(text + "\n")
            tmp.replace(path)

    def _stored(self) -> tuple[str, str]:
        try:
            return self._key_file.read_text().strip(), self._code_file.read_text().strip()
        except OSError:
            return "", ""

    def _ua(self) -> dict:
        # Cloudflare turns away Python's own names (the residential add-on, 27 October 2026)
        return {"User-Agent": f"LuxeiaBuilding-{self.role}/{self.version or 'unknown'}"}

    async def key(self, http: aiohttp.ClientSession) -> str:
        """This controller's key: the stored one, or a set-up code swapped for one ('' if none yet)."""
        if KEY.match(self.option):
            return self.option
        stored, stored_hash = self._stored()
        code = code_shape(self.option)
        if not code:
            if not stored:
                self._say("Not watched by Luxeia yet: add this NUC's set-up code (the admin page, Buildings) in the add-on's Configuration, then restart it")
            return stored
        digest = hashlib.sha256(code.encode()).hexdigest()
        if stored and stored_hash == digest:
            return stored
        # "any": the single building add-on, which becomes whichever controller its code is for
        body = {"code": code, "role": self.role, **({"floor": self.floor} if self.role == "floor" else {})}
        try:
            async with http.post(f"{self.server}/v1/enrol", json=body, headers=self._ua()) as r:
                answer = await r.json(content_type=None)
                status = r.status
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            self._say(f"Couldn't reach Luxeia's update server to use the set-up code ({type(e).__name__}); it'll try again")
            return stored
        if status == 200 and KEY.match(str((answer or {}).get("key", ""))):
            self._save_key(answer["key"], digest)
            if answer.get("building"):
                # The update server's id for this building: its approvals name it (approval.py)
                (self.dir / "luxeia-building").write_text(str(answer["building"]) + "\n")
            if answer.get("role"):
                # Which controller this NUC is (the building add-on starts as that one: luxeia_building)
                (self.dir / "luxeia-role").write_text(json.dumps({"role": answer["role"], "floor": str(answer.get("floor") or "")}) + "\n")
            self._say(f"Set up with Luxeia's update server as {answer.get('name', 'this controller')}: the set-up code is used up now", level=logging.INFO)
            return answer["key"]
        self._say(f"The set-up code didn't work: {(answer or {}).get('error') or status}", refused=True)
        return stored

    def role_info(self) -> dict:
        """{role, floor} as the update server said when the code was used ({} before)."""
        try:
            r = json.loads((self.dir / "luxeia-role").read_text())
            return r if r.get("role") in ("site", "floor") else {}
        except (OSError, ValueError):
            return {}

    # --- the heartbeat ---------------------------------------------------------

    async def beat(self, http: aiohttp.ClientSession) -> int:
        """One heartbeat (getting the key first if need be). Returns the seconds until the next."""
        key = await self.key(http)
        if not key:
            return RETRY_REFUSED if self._refused else EVERY
        try:
            core = self.core() or ""
        except Exception:  # whatever the controller's state, the beat still goes
            core = ""
        try:
            async with http.post(f"{self.server}/v1/heartbeat", json={"addon": self.version, "core": core},
                                 headers={**self._ua(), "Authorization": f"Bearer {key}"}) as r:
                answer = await r.json(content_type=None)
                status = r.status
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            self._say(f"Couldn't reach Luxeia's update server ({type(e).__name__}); it'll try again")
            return EVERY
        if status == 401:
            self.set_up = False
            self._say("This controller's key has stopped working (switched off on the admin page, or a new set-up code was made): add a new set-up code in the add-on's Configuration", refused=True)
            return RETRY_REFUSED
        if status != 200:
            self._say(f"Luxeia's update server answered {status}: {(answer or {}).get('error', '')}")
            return EVERY
        self.set_up = True
        self.last_beat = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if self.problem:
            log.info("Watched by Luxeia's update server again")
        self.problem, self._said, self._refused = "", "", False
        if self.on_answer:
            # The building's lockdown comes with each beat (lockdown.py): a floor isolated from the
            # site bus still hears when it ends
            try:
                self.on_answer(answer or {})
            except Exception:  # noqa: BLE001  (the beat stands either way)
                log.exception("handling the update server's answer failed")
        try:
            every = int((answer or {}).get("every", EVERY))
        except (TypeError, ValueError):
            every = EVERY
        return min(max(every, 60), 3600)

    _refused = False
    on_answer = None   # called with the update server's answer to each beat

    def _say(self, what: str, level: int = logging.WARNING, refused: bool = False) -> None:
        self._refused = refused
        if level >= logging.WARNING:
            self.problem = what
        if what != self._said:  # each problem once in the log, not every 5 minutes
            log.log(level, what)
            self._said = what

    async def run(self) -> None:
        timeout = aiohttp.ClientTimeout(total=30)
        # The first beat waits (up to a minute) for Home Assistant to answer,
        # rather than report it down while this controller is starting
        for _ in range(60):
            try:
                if self.core() != "down":
                    break
            except Exception:
                break
            await asyncio.sleep(1)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            while True:
                try:
                    wait = await self.beat(http)
                except Exception as e:  # never stop watching over a surprise
                    log.warning("Heartbeat failed: %s", e)
                    wait = EVERY
                await asyncio.sleep(wait)

    @property
    def building_id(self) -> str:
        try:
            return (self.dir / "luxeia-building").read_text().strip()
        except OSError:
            return ""

    def status(self) -> dict:
        return {"set_up": self.set_up, "problem": self.problem, "last_beat": self.last_beat}


def from_env(role: str, floor: str, core: Callable[[], str]) -> Watched | None:
    """The add-on's watcher from its environment (run.sh), or None when it's not asked for."""
    option = os.environ.get("LUXEIA_CODE", "")
    data = Path(os.environ.get("LUXEIA_DATA", "/data"))
    if not option and not (data / "luxeia-key").exists():
        log.warning("Not watched by Luxeia yet: add this NUC's set-up code (the admin page, Buildings) in the add-on's Configuration, then restart it")
        return None
    return Watched(data, role, floor, os.environ.get("LUXEIA_VERSION", ""), option, core,
                   os.environ.get("LUXEIA_SERVER", SERVER))
