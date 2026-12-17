"""The facilities app, encrypted on the building's own network
(docs/security.md › The facilities app; the owner chose this, 2 December 2026).

Staff's phones and laptops trust only certificates from a recognised
authority, which won't certify a bare address like 10.20.0.10. So the
building has a Luxeia name (facilities-<id>.luxeia.co.uk) that Luxeia's
update server points at this NUC's address inside the building, and a real
certificate for it from Let's Encrypt, got through the update server
(its certs.js). This NUC makes the private key and keeps it (0600); the
server only ever sees a certificate request. Staff then open
https://<name>:8443 with the normal padlock: nothing to install, no warning,
and the traffic never leaves the building.

The certificate lasts about 90 days; this asks for a new one 30 days before
it runs out, and keeps serving the one it has meanwhile, so it works through
an internet outage of weeks. The plain address (port 8700) stays as a
fallback unless facilities switch it off (Settings › Access).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import re
import ssl
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

log = logging.getLogger("luxeia_sitectl.localcert")

PORT = 8443
CHECK_EVERY = 12 * 3600     # seconds
RETRY_AFTER = 30 * 60
NAME = re.compile(r"^[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63})+$")


def private_address(addresses: list[str]) -> str:
    for a in addresses:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_private and not ip.is_loopback and not str(ip).startswith("172.30.32."):
            return str(ip)  # (172.30.32.x is Home Assistant's own internal network, not the building's)
    return ""


def _openssl(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["openssl", *args], input=data, check=True, capture_output=True, timeout=60).stdout


def not_after(cert_pem: str) -> float:
    """When the (first) certificate runs out, as a timestamp."""
    out = _openssl("x509", "-noout", "-enddate", data=cert_pem.encode()).decode()
    when = out.strip().split("=", 1)[1]
    return datetime.strptime(when, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc).timestamp()


def names_of(cert_pem: str) -> set[str]:
    out = _openssl("x509", "-noout", "-ext", "subjectAltName", data=cert_pem.encode()).decode()
    return set(re.findall(r"DNS:([A-Za-z0-9.-]+)", out))


def same_key(cert_pem: str, key_path: Path) -> bool:
    """The certificate is for this NUC's own key (not someone else's)."""
    a = _openssl("x509", "-noout", "-pubkey", data=cert_pem.encode())
    b = _openssl("pkey", "-in", str(key_path), "-pubout")
    return a.strip() == b.strip()


class LocalCert:
    def __init__(self, site, watched, folder: Path, port: int = PORT, clock=time.time):
        self.site = site
        self.watched = watched
        self.folder = Path(folder)
        self.port = port
        self.clock = clock
        self.key_path = self.folder / "web-key.pem"
        self.cert_path = self.folder / "web-cert.pem"
        self.name = ""
        self.state = "waiting"   # waiting, ok, unset (not set up on the update server), failing
        self.why = ""
        self.expires = 0.0
        self.ctx: ssl.SSLContext | None = None
        self.serving = False
        self._runner = None
        self._read()

    # --- what's kept --------------------------------------------------------------------
    def _read(self) -> None:
        try:
            pem = self.cert_path.read_text()
            self.expires = not_after(pem)
            self.name = sorted(names_of(pem))[0]
            self.state = "ok" if self.expires > self.clock() else "waiting"
        except (OSError, IndexError, ValueError, subprocess.SubprocessError):
            self.expires = 0.0

    def _key(self) -> Path:
        if not self.key_path.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.key_path.with_suffix(".tmp")
            old = os.umask(0o077)
            try:
                _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(tmp))
            finally:
                os.umask(old)
            os.chmod(tmp, 0o600)
            tmp.replace(self.key_path)
        return self.key_path

    def _csr(self, name: str) -> str:
        return _openssl("req", "-new", "-key", str(self._key()), "-subj", f"/CN={name}",
                        "-addext", f"subjectAltName=DNS:{name}").decode()

    def status(self) -> dict:
        """For the health report (Luxeia's admin page, Setting up) and the facilities app."""
        out = {"state": self.state, "port": self.port}
        if self.name:
            out["name"] = self.name
        if self.expires:
            out["days"] = round((self.expires - self.clock()) / 86400, 1)
        if self.why:
            out["why"] = self.why[:300]
        return out

    def url(self) -> str:
        return f"https://{self.name}:{self.port}" if self.state == "ok" and self.name else ""

    # --- asking Luxeia's update server ---------------------------------------------------
    async def check(self, http: aiohttp.ClientSession) -> None:
        """Points the building's name at this NUC, and gets a certificate when it needs one."""
        w = self.watched
        key = await w.key(http) if w else ""
        if not key:
            self.why = "this NUC isn't set up with Luxeia yet (its set-up code)"
            return
        desk = getattr(self.site, "join_desk", None)
        addresses = (desk.addresses if desk and desk.addresses else []) or (await desk.find_addresses() if desk else [])
        # LUXEIA_LAN_ADDRESS: the replica, whose NUCs are all 127.0.0.1
        address = private_address([os.environ["LUXEIA_LAN_ADDRESS"]] if os.environ.get("LUXEIA_LAN_ADDRESS") else addresses)
        if not address:
            self.state, self.why = "failing", "this NUC's address on the building network isn't known"
            return
        url, head = f"{w.server}/v1/building-cert", {**w._ua(), "Authorization": f"Bearer {key}"}
        async with http.post(url, json={"address": address}, headers=head) as r:
            body = await r.json(content_type=None) if r.content_type == "application/json" else {}
            if r.status == 503:
                self.state, self.why = ("unset" if self.state != "ok" else "ok"), body.get("error") or "not set up"
                return
            if r.status != 200 or not NAME.match(str(body.get("name") or "")):
                self.state, self.why = ("failing" if self.state != "ok" else "ok"), body.get("error") or f"the update server answered {r.status}"
                return
        name, renew = body["name"], float(body.get("renew_days") or 30)
        if self.state == "ok" and self.name == name and self.expires - self.clock() > renew * 86400:
            self.why = ""
            return
        async with http.post(url, json={"address": address, "csr": self._csr(name)}, headers=head,
                             timeout=aiohttp.ClientTimeout(total=240)) as r:
            body = await r.json(content_type=None) if r.content_type == "application/json" else {}
            if r.status != 200 or "-----BEGIN CERTIFICATE-----" not in str(body.get("cert") or ""):
                why = body.get("error") or f"the update server answered {r.status}"
                if self.state == "ok":
                    self.why = f"couldn't renew yet: {why}"   # the one it has still works
                else:
                    self.state, self.why = "failing", why
                return
        pem = str(body["cert"])
        if name not in names_of(pem) or not same_key(pem, self.key_path):
            self.state, self.why = "failing", "the certificate that came back isn't for this NUC"
            return
        tmp = self.cert_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(pem)
        tmp.replace(self.cert_path)
        self.name, self.expires, self.state, self.why = name, not_after(pem), "ok", ""
        if self.ctx:
            self.ctx.load_cert_chain(str(self.cert_path), str(self.key_path))  # new connections use the new one
        log.info("The facilities app's certificate for %s is in place (until %s)", name,
                 datetime.fromtimestamp(self.expires, timezone.utc).date().isoformat())
        await self.serve()

    # --- serving ---------------------------------------------------------------------------
    async def serve(self, runner=None) -> None:
        """Serves the facilities app (the same one as port 8700) on the encrypted port, once
        there's a certificate."""
        self._runner = runner or self._runner
        if self.serving or not self._runner or self.state != "ok":
            return
        from aiohttp import web

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(str(self.cert_path), str(self.key_path))
        await web.TCPSite(self._runner, "0.0.0.0", self.port, ssl_context=ctx).start()
        self.ctx, self.serving = ctx, True
        log.info("Facilities app, encrypted: https://%s:%d", self.name, self.port)

    async def run(self, first: float = 30) -> None:
        await asyncio.sleep(first)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
            while True:
                try:
                    await self.check(http)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, subprocess.SubprocessError) as e:
                    if self.state != "ok":
                        self.state = "failing"
                    self.why = f"Luxeia's update server couldn't be reached ({type(e).__name__})"
                if self.why and self.state != "unset":
                    log.warning("The facilities app's certificate: %s", self.why)
                await asyncio.sleep(CHECK_EVERY if self.state == "ok" and not self.why else RETRY_AFTER)
