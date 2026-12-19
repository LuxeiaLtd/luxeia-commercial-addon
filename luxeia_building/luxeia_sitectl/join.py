"""Floors joining the site bus (docs/site-bus.md › Joining; the floor's side is
luxeia_floor/join.py).

The site controller tells Luxeia's update server where it is on the building
network (its address there, the joining port), and the site bus's certificate,
with its own key, so a floor of the same building can find it and know it's
really this NUC. A floor then hands it a one-off secret, over an encrypted
connection to that certificate only (its own port, 8703: luxeia_site/tlsbus.py);
the site controller asks the server for that floor's fingerprint of it, and
if they match, the floor gets a new password for the site bus and its own
facilities key (broker.py). The server never sees a password, a key or the
secret itself, and nothing crosses the building network in plain text.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import os
import time

import aiohttp
from aiohttp import web

log = logging.getLogger("luxeia_sitectl.join")

JOIN_PORT = 8703    # floors join here, encrypted (the facilities app's port is plain, for browsers)
PROOF_DAYS = 1      # a floor's fingerprint older than this is refused: it joins again
TRIES = 20          # per address, every 10 minutes


def addresses_from_network(info: dict) -> list[str]:
    """This NUC's addresses on its networks, from the Supervisor's /network/info: the
    primary interface's first."""
    out: list[str] = []
    for iface in sorted((info or {}).get("interfaces") or [], key=lambda i: not i.get("primary")):
        for a in ((iface.get("ipv4") or {}).get("address") or []):
            ip = str(a).split("/")[0]
            try:
                if not ipaddress.ip_address(ip).is_loopback and ip not in out:
                    out.append(ip)
            except ValueError:
                continue
    return out


def host_port_from_info(info: dict, port: int) -> int | None:
    """The port on the NUC that the add-on's own `port` is reached at, from the Supervisor's
    /addons/self/info: someone may have changed it in the add-on's Network settings (or
    cleared it, None)."""
    net = (info or {}).get("network")
    if not isinstance(net, dict) or f"{port}/tcp" not in net:
        return port
    try:
        return int(net[f"{port}/tcp"]) if net[f"{port}/tcp"] else None
    except (TypeError, ValueError):
        return port


class JoinDesk:
    def __init__(self, site, broker, watched, join_port: int = JOIN_PORT):
        self.site = site
        self.broker = broker
        self.watched = watched
        self.join_port = join_port
        self.addresses: list[str] = []
        self.bus_port: int | None = broker.port   # on the NUC (the add-on's Network settings)
        self.host_join_port: int | None = join_port
        self.told = False
        self.problem = ""
        self.tries: dict[str, list[float]] = {}

    async def find_addresses(self) -> list[str]:
        """Where floors reach this NUC: LUXEIA_ADDRESSES (the replica), the site file's address
        for it, then what the Supervisor says this NUC's addresses are."""
        given = [a.strip() for a in os.environ.get("LUXEIA_ADDRESSES", "").split(",") if a.strip()]
        if given:
            return given
        out = [self.site.building.site_controller_host] if getattr(self.site.building, "site_controller_host", "") else []
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        if token:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
                    async with http.get(f"{os.environ.get('LUXEIA_SUPERVISOR', 'http://supervisor')}/network/info",
                                        headers={"Authorization": f"Bearer {token}"}) as r:
                        if r.status == 200:
                            out += [a for a in addresses_from_network((await r.json()).get("data") or {}) if a not in out]
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
                log.warning("Couldn't ask the Supervisor for this NUC's address (%s)", type(e).__name__)
        return out

    async def find_ports(self) -> tuple[int | None, int | None]:
        """The site bus's and the joining port on the NUC: what the add-on's Network settings
        say, else its own."""
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        if not token or os.environ.get("LUXEIA_BUS_PORT"):
            return self.broker.port, self.join_port
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
                async with http.get(f"{os.environ.get('LUXEIA_SUPERVISOR', 'http://supervisor')}/addons/self/info",
                                    headers={"Authorization": f"Bearer {token}"}) as r:
                    if r.status == 200:
                        info = (await r.json()).get("data") or {}
                        return host_port_from_info(info, self.broker.port), host_port_from_info(info, self.join_port)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            log.warning("Couldn't ask the Supervisor for the site bus's ports (%s)", type(e).__name__)
        return self.broker.port, self.join_port

    async def tell_server(self, http: aiohttp.ClientSession) -> dict:
        """Tells the update server where floors can reach this NUC; answers each floor's
        fingerprint ({floor: {"proof", "at"}}). {} if it can't."""
        w = self.watched
        if not w:
            self.problem = "Floors can't join yet: this NUC isn't set up with Luxeia (its Luxeia set-up code)"
            return {}
        key = await w.key(http)
        if not key:
            self.problem = "Floors can't join yet: put the facilities code in this add-on's Luxeia set-up code"
            return {}
        if not self.addresses:
            self.addresses = await self.find_addresses()
        for port, have, usual in ((self.broker.port, self.bus_port, 8702), (self.join_port, self.host_join_port, JOIN_PORT)):
            if not have:
                self.problem = (f"Floors can't join: port {port}/tcp is switched off in this add-on's Network settings. "
                                f"Give it a port ({usual} unless that's taken) and restart the add-on")
                return {}
        async with http.post(f"{w.server}/v1/building-join",
                             json={"addresses": self.addresses, "join_port": self.host_join_port, "bus_port": self.bus_port,
                                   "cert": self.broker.cert},
                             headers={**w._ua(), "Authorization": f"Bearer {key}"}) as r:
            body = await r.json(content_type=None) if r.content_type == "application/json" else {}
            if r.status != 200:
                self.problem = f"Floors can't join yet: {body.get('error') or f'the update server answered {r.status}'}"
                return {}
        self.told = True
        self.problem = "" if self.addresses else "Floors can't find this NUC: its address on the building network isn't known"
        return body.get("floors") or {}

    async def run(self) -> None:
        """Tells the server at start, then hourly (an address can change)."""
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            while True:
                try:
                    self.addresses = await self.find_addresses()
                    self.bus_port, self.host_join_port = await self.find_ports()
                    await self.tell_server(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    self.problem = f"Floors can't join yet: Luxeia's update server couldn't be reached ({type(e).__name__})"
                if self.problem:
                    log.warning("%s", self.problem)
                await asyncio.sleep(60 if not self.told else 3600)

    def _limited(self, who: str) -> bool:
        now = time.time()
        # Addresses not heard from in 10 minutes are forgotten, so the list can't grow for ever
        self.tries = {k: v for k, v in self.tries.items() if v and now - v[-1] < 600}
        recent = [t for t in self.tries.get(who, []) if now - t < 600]
        self.tries[who] = recent + [now]
        return len(recent) >= TRIES

    async def join(self, floor: str, secret: str, who: str) -> tuple[dict | None, str]:
        """A floor asking to join, from address `who`: (what it's given, '') or (None, why)."""
        floor, secret = str(floor or ""), str(secret or "")
        if self._limited(who):
            return None, "Too many tries. Wait 10 minutes."
        guard = getattr(self.site, "guard", None)
        if guard and guard.level >= 3:
            return None, "The building is isolated: floors join again once Luxeia ends it."
        if floor not in {f.id for f in self.site.building.floors}:
            return None, f"This building has no floor {floor}."
        if not secret.startswith("lxj_") or len(secret) < 30:
            return None, "That isn't a joining secret."
        proof = hashlib.sha256(secret.encode()).hexdigest()
        if hmac.compare_digest(self.broker.joined(floor).get("proof", ""), proof):
            return None, "That secret has been used. The floor makes a new one by itself."
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                floors = await self.tell_server(http)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            return None, f"Luxeia's update server couldn't be reached to check it ({type(e).__name__}). Try again in a minute."
        want = floors.get(floor) or {}
        if not want.get("proof") or not hmac.compare_digest(str(want["proof"]), proof):
            return None, "Luxeia's update server doesn't know this secret for that floor."
        if time.time() - float(want.get("at") or 0) > PROOF_DAYS * 86400:
            return None, "That secret is too old. The floor makes a new one by itself."
        password = self.broker.give_floor(floor, proof, time.time())
        await asyncio.sleep(0.5)  # Mosquitto reads its new password file before the floor signs in
        self.site.note(f"Floor {floor}'s controller joined the site bus", "system")
        return {"user": f"floor-{floor}", "password": password, "bus_port": self.bus_port or self.broker.port,
                "site_key": self.broker.floor_key(floor)}, ""

    def make_app(self) -> web.Application:
        """The joining port's only page (served encrypted, with the site bus's certificate)."""
        async def join(request: web.Request) -> web.Response:
            try:
                body = await request.json()
            except (ValueError, UnicodeDecodeError):
                body = {}
            body = body if isinstance(body, dict) else {}
            got, why = await self.join(body.get("floor"), body.get("secret"), request.remote or "")
            if not got:
                return web.json_response({"ok": False, "error": why}, status=403)
            return web.json_response({"ok": True, **got})

        app = web.Application(client_max_size=4096)
        app.router.add_post("/api/join", join)
        return app

    async def serve(self) -> None:
        """Encrypted, with the site bus's own certificate, which floors trust and nothing else."""
        from luxeia_site import tlsbus

        runner = web.AppRunner(self.make_app(), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", self.join_port,
                          ssl_context=tlsbus.server_context(self.broker.cert_path, self.broker.key_path)).start()
        log.info("Floors join on port %d (encrypted)", self.join_port)
