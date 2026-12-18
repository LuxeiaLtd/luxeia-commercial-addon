"""A floor joins its building's site bus by itself (docs/site-bus.md › Joining).

Nothing is typed but the floor's own set-up code (which already gives it its
key with Luxeia's update server, luxeia_site/watched.py):

1. The floor makes a one-off secret and tells the update server only its
   fingerprint (sha256), with its key: the server knows which building and
   floor that key is, so nobody else can register for this floor.
2. The server answers with where the facilities NUC is on the building
   network and the site bus's certificate (which the site controller told
   it the same way).
3. The floor gives the secret itself to the site controller there, over an
   encrypted connection that trusts that certificate and nothing else
   (luxeia_site/tlsbus.py), so nobody on the building network can read it
   or pretend to be the facilities NUC. The site controller asks the server
   for this floor's fingerprint, and if it matches, gives the floor its own
   password for the (encrypted) site bus and its own facilities key. The
   server never sees either.

What it's given is kept in the add-on's folder (joined.json), so the floor
keeps working without the internet afterwards. If the site bus ever refuses
it, or can't be reached for a while (a rebuilt facilities NUC, with a new
certificate), it joins again by itself, keeping what it has until it can.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
from pathlib import Path

import aiohttp

from luxeia_site import tlsbus
from luxeia_site.model import BUS_PORT

log = logging.getLogger("luxeia_floor.join")

FIRST_WAIT, MAX_WAIT = 15, 300


class Joiner:
    def __init__(self, data: Path, floor: str, watched):
        self.path = Path(data) / "joined.json"
        self.floor = floor
        self.watched = watched
        self.problem = ""   # plain words, for the floor's status and the log
        self._said = ""

    def stored(self) -> dict:
        try:
            j = json.loads(self.path.read_text())
            return j if j.get("bus") and j.get("site_key") else {}
        except (OSError, ValueError):
            return {}

    def forget(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def _keep(self, j: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(j, f)
        tmp.replace(self.path)

    def _say(self, text: str) -> None:
        self.problem = text
        if text and text != self._said:
            log.warning("%s", text)
        self._said = text

    async def join(self) -> dict:
        """What's stored, or joins (trying again, longer each time, until it can)."""
        have = self.stored()
        if have:
            return have
        return await self.join_again()

    async def try_once(self) -> dict | None:
        """One try at joining afresh (what's stored is kept until it works): what it's given, or None."""
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            try:
                got = await self._try(http)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                self._say(f"Can't join the building again yet: Luxeia's update server couldn't be reached ({type(e).__name__})")
                return None
        if got:
            self._keep(got)
            self._say("")
            log.info("Joined the building's site bus again at %s", got["bus"].split("@")[-1])
        return got

    async def join_again(self) -> dict:
        """Joins, trying again (longer each time) until it can."""
        wait = FIRST_WAIT
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            while True:
                try:
                    got = await self._try(http)
                    if got:
                        self._keep(got)
                        self._say("")
                        log.info("Joined the building's site bus at %s", got["bus"].split("@")[-1])
                        return got
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    self._say(f"Can't join the building yet: Luxeia's update server couldn't be reached ({type(e).__name__}). Trying again")
                await asyncio.sleep(wait)
                wait = min(wait * 2, MAX_WAIT)

    async def _try(self, http: aiohttp.ClientSession) -> dict | None:
        w = self.watched
        key = await w.key(http)
        if not key:
            self._say("Waiting to join the building: put this floor's Luxeia set-up code in the add-on's configuration")
            return None
        secret = "lxj_" + secrets.token_urlsafe(32)
        proof = hashlib.sha256(secret.encode()).hexdigest()
        async with http.post(f"{w.server}/v1/building-join", json={"proof": proof},
                             headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
            body = await r.json(content_type=None) if r.content_type == "application/json" else {}
            if r.status != 200:
                self._say(f"Can't join the building yet: {body.get('error') or f'the update server answered {r.status}'}")
                return None
        site = body.get("site") or {}
        addresses = [str(a) for a in site.get("addresses") or []]
        if not addresses:
            self._say("Waiting to join the building: set up the facilities NUC first (its Luxeia add-on, with its set-up code)")
            return None
        cert = str(site.get("cert") or "")
        if not tlsbus.valid_pem(cert) or not site.get("join_port"):
            # Never in plain text: a facilities controller from before encryption is updated first
            self._say("Waiting to join the building: the facilities NUC's Luxeia add-on needs updating "
                      "(to 0.24 or newer) before floors can join it")
            return None
        ctx = tlsbus.client_context(cert)
        why = ""
        for addr in addresses:
            try:
                async with http.post(f"https://{addr}:{int(site['join_port'])}/api/join", ssl=ctx,
                                     json={"floor": self.floor, "secret": secret}) as r:
                    got = await r.json(content_type=None)
                    if r.status == 200 and got.get("ok"):
                        return {"bus": f"mqtts://{got['user']}:{got['password']}@{addr}:{int(got.get('bus_port') or BUS_PORT)}",
                                "site_key": got["site_key"], "address": addr, "cert": cert}
                    why = got.get("error") or f"it answered {r.status}"
            except aiohttp.ClientConnectorCertificateError:
                why = (f"at {addr} isn't the facilities NUC Luxeia's update server knows (its certificate doesn't match). "
                       "Something on the building network may be pretending to be it")
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
                why = f"it couldn't be reached at {addr} ({type(e).__name__})"
        self._say(f"Can't join the building yet: the facilities NUC {why}. Trying again")
        return None
