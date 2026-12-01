"""Floors joining the site bus (docs/site-bus.md › Joining; the floor's side is
luxeia_floor/join.py).

The site controller tells Luxeia's update server where it is on the building
network (its address there, the facilities app's port), with its own key, so a
floor of the same building can find it. A floor then hands it a one-off
secret; the site controller asks the server for that floor's fingerprint of
it, and if they match, the floor gets a new password for the site bus and the
site key (broker.py). The server never sees a password or the secret itself.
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

log = logging.getLogger("luxeia_sitectl.join")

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
    def __init__(self, site, broker, watched, app_port: int):
        self.site = site
        self.broker = broker
        self.watched = watched
        self.app_port = app_port
        self.addresses: list[str] = []
        self.bus_port: int | None = broker.port   # on the NUC (the add-on's Network settings)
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

    async def find_bus_port(self) -> int | None:
        """The site bus's port on the NUC: what the add-on's Network settings say, else its own."""
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        if not token or os.environ.get("LUXEIA_BUS_PORT"):
            return self.broker.port
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
                async with http.get(f"{os.environ.get('LUXEIA_SUPERVISOR', 'http://supervisor')}/addons/self/info",
                                    headers={"Authorization": f"Bearer {token}"}) as r:
                    if r.status == 200:
                        return host_port_from_info((await r.json()).get("data") or {}, self.broker.port)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            log.warning("Couldn't ask the Supervisor for the site bus's port (%s)", type(e).__name__)
        return self.broker.port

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
        if not self.bus_port:
            self.problem = (f"Floors can't join: the site bus's port ({self.broker.port}/tcp) is switched off in this "
                            "add-on's Network settings. Give it a port (8702 unless that's taken) and restart the add-on")
            return {}
        async with http.post(f"{w.server}/v1/building-join",
                             json={"addresses": self.addresses, "port": self.app_port, "bus_port": self.bus_port},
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
                    self.bus_port = await self.find_bus_port()
                    await self.tell_server(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    self.problem = f"Floors can't join yet: Luxeia's update server couldn't be reached ({type(e).__name__})"
                if self.problem:
                    log.warning("%s", self.problem)
                await asyncio.sleep(60 if not self.told else 3600)

    def _limited(self, who: str) -> bool:
        now = time.time()
        recent = [t for t in self.tries.get(who, []) if now - t < 600]
        self.tries[who] = recent + [now]
        return len(recent) >= TRIES

    async def join(self, floor: str, secret: str, who: str) -> tuple[dict | None, str]:
        """A floor asking to join, from address `who`: (what it's given, '') or (None, why)."""
        floor, secret = str(floor or ""), str(secret or "")
        if self._limited(who):
            return None, "Too many tries. Wait 10 minutes."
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
        return {"user": f"floor-{floor}", "password": password, "bus_port": self.bus_port or self.broker.port, "site_key": self.broker.site_key}, ""
