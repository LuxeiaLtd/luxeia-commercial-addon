"""The facilities app from outside the building (docs/remote-access.md).

Facilities staff aren't always in the building, so the facilities app also opens through the
building's Cloudflare Tunnel, at its own address (like guildhall-facilities.luxeia.co.uk), with
Cloudflare Access in front: Cloudflare asks for the person's email and a code it sends them,
and only the emails its policy lists get through. Then the app's own sign-in, as inside.

The tunnel reaches the app on its own port (REMOTE_PORT, 8704), never the inside ones, and that
port trusts nothing but Cloudflare Access's signed word on each request (the
Cf-Access-Jwt-Assertion header, checked here against the team's public certificates and this
building's audience tag). So a tunnel set up without Access, or someone on the BMS network
asking the port directly, gets nothing. It's off while the building is in Isolate, and
facilities can switch it off (Settings › Access).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import subprocess
import tempfile
import time
from pathlib import Path

import aiohttp

log = logging.getLogger(__name__)

REMOTE_PORT = 8704
CERTS_SECONDS = 3600        # Cloudflare's certificates are read again after an hour
CERTS_RETRY_SECONDS = 60    # …or when a token names one we haven't got, at most once a minute
SKEW_SECONDS = 60           # clocks a little apart
TEAM = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _b64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def team_name(value: str) -> str:
    """'luxeia', 'luxeia.cloudflareaccess.com' or 'https://luxeia.cloudflareaccess.com/' → 'luxeia'."""
    v = (value or "").strip().lower()
    v = re.sub(r"^https?://", "", v).split("/")[0]
    v = v.removesuffix(".cloudflareaccess.com")
    return v if TEAM.match(v) else ""


def _verify_rs256(cert_pem: str, message: bytes, sig: bytes) -> bool:
    """openssl, as the add-on image has it (luxeia_site/approval.py does the same)."""
    with tempfile.TemporaryDirectory() as d:
        cert, pub, m, s = (Path(d) / n for n in ("cert.pem", "pub.pem", "m", "s"))
        cert.write_text(cert_pem)
        m.write_bytes(message)
        s.write_bytes(sig)
        r = subprocess.run(["openssl", "x509", "-noout", "-pubkey", "-in", str(cert), "-out", str(pub)], capture_output=True, timeout=20)
        if r.returncode:
            return False
        r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature", str(s), str(m)], capture_output=True, timeout=20)
        return r.returncode == 0


class RemoteAccess:
    def __init__(self, team: str, aud: str, certs_url: str = "", clock=time.time):
        self.team = team_name(team)
        self.aud = (aud or "").strip()
        self.issuer = f"https://{self.team}.cloudflareaccess.com" if self.team else ""
        # Tests and the replica give a pretend Cloudflare's address
        self.certs_url = certs_url or (f"{self.issuer}/cdn-cgi/access/certs" if self.team else "")
        self.clock = clock
        self.certs: dict[str, str] = {}   # kid → PEM certificate
        self.read_at = 0.0
        self.tried_at = 0.0
        self.problem = ""
        self.ok: dict[str, tuple[float, str]] = {}  # a checked token's hash → (expires, email)
        self.last_used = 0.0
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.team and self.aud)

    def status(self) -> dict:
        """For the health report and Settings › Access: unset, ok or a problem."""
        if not self.configured:
            return {"state": "unset"}
        out = {"state": "problem" if self.problem else "ok", "team": self.team}
        if self.problem:
            out["problem"] = self.problem
        if self.last_used:
            out["used"] = int(self.last_used)
        return out

    async def _read_certs(self, force: bool = False) -> None:
        now = self.clock()
        if self.certs and not force and now - self.read_at < CERTS_SECONDS:
            return
        if now - self.tried_at < CERTS_RETRY_SECONDS and (self.certs or self.problem):
            return
        self.tried_at = now
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
                async with s.get(self.certs_url, headers={"User-Agent": "Luxeia-building"}) as r:
                    body = await r.json(content_type=None)
            certs = {c["kid"]: c["cert"] for c in body.get("public_certs") or [] if c.get("kid") and c.get("cert")}
            if not certs:
                raise ValueError("no certificates in Cloudflare's answer")
            self.certs, self.read_at, self.problem = certs, now, ""
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError, KeyError) as e:
            self.problem = "Cloudflare Access's certificates can't be read (is the internet down, or the team name wrong?)"
            log.warning("Remote access: Cloudflare Access's certificates from %s can't be read: %s", self.certs_url, e)

    async def check(self, token: str) -> tuple[str, str]:
        """(the person's email, '') if Cloudflare Access let this request through, else ('', why)."""
        if not self.configured:
            return "", "not set up"
        token = (token or "").strip()
        if not token:
            return "", "no Cloudflare Access sign-in on the request"
        now = self.clock()
        key = hashlib.sha256(token.encode()).hexdigest()
        seen = self.ok.get(key)
        if seen and seen[0] > now:
            self.last_used = now
            return seen[1], ""
        try:
            head_b64, body_b64, sig_b64 = token.split(".")
            head, body = json.loads(_b64(head_b64)), json.loads(_b64(body_b64))
            sig = _b64(sig_b64)
        except (ValueError, TypeError):
            return "", "a sign-in that can't be read"
        if head.get("alg") != "RS256":
            return "", "a sign-in not signed the way Cloudflare signs"
        aud = body.get("aud")
        if self.aud not in (aud if isinstance(aud, list) else [aud]):
            return "", "a sign-in for another application"
        if body.get("iss") != self.issuer:
            return "", "a sign-in from another Cloudflare team"
        try:
            exp, nbf = float(body.get("exp")), float(body.get("nbf", body.get("iat", 0)) or 0)
        except (TypeError, ValueError):
            return "", "a sign-in with no end"
        if exp + SKEW_SECONDS < now or nbf - SKEW_SECONDS > now:
            return "", "a sign-in that has run out"
        async with self._lock:
            await self._read_certs()
            if head.get("kid") not in self.certs:
                await self._read_certs(force=True)
            cert = self.certs.get(head.get("kid"))
        if not cert:
            return "", self.problem or "a sign-in signed with a certificate Cloudflare doesn't list"
        good = await asyncio.to_thread(_verify_rs256, cert, f"{head_b64}.{body_b64}".encode(), sig)
        if not good:
            return "", "a sign-in whose signature doesn't match"
        email = str(body.get("email") or body.get("sub") or "")[:200]
        self.ok = {k: v for k, v in self.ok.items() if v[0] > now}
        if len(self.ok) < 1000:
            self.ok[key] = (exp, email)
        self.last_used = now
        return email, ""


def from_env(env) -> RemoteAccess:
    return RemoteAccess(env.get("LUXEIA_ACCESS_TEAM", ""), env.get("LUXEIA_ACCESS_AUD", ""), env.get("LUXEIA_ACCESS_CERTS", ""))
