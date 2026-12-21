"""The site bus, run by the site controller itself (docs/site-bus.md).

Nothing is set up by hand: on its first start the site controller makes a
password for itself and each floor, and the building's site key, and keeps
them in its own folder (bus.json, read only by this add-on, saved by Home
Assistant's backups). It writes Mosquitto's configuration, password file and
access list (made from the site files, luxeia_site.busacl) and runs
Mosquitto inside its own add-on, restarting it if it stops.

It's encrypted (luxeia_site.tlsbus): the site controller makes its own
certificate, and the bus listens for encrypted connections only.

Floors get their password by joining (join.py): each join makes that floor a
new password and a new facilities key of its own, so a replaced NUC locks the
old one out, and a key seen on one floor works on no other. Mosquitto reads the new
password file when told to (SIGHUP), without dropping anyone else.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shlex
import signal
from pathlib import Path

from luxeia_site import Building, tlsbus
from luxeia_site.model import BUS_PORT
from luxeia_site.busacl import SITE_USER, acl, floor_user, users

log = logging.getLogger("luxeia_sitectl.broker")

RELOAD_AGAIN = 1.5  # seconds after the last change, Mosquitto is told to reload once more
ITERATIONS = 20000  # as mosquitto_passwd makes them (PBKDF2-SHA512, "$7$"), checked against the real one in the tests


def password_line(user: str, password: str, salt: bytes | None = None) -> str:
    """A line of Mosquitto's password file, as mosquitto_passwd makes it."""
    salt = salt or secrets.token_bytes(64)
    digest = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, ITERATIONS, 64)
    return f"{user}:$7${ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def new_secret(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(24)


class Broker:
    """The bus's passwords and the site key (bus.json), Mosquitto's files and the running Mosquitto."""

    def __init__(self, building: Building, data: Path, port: int = BUS_PORT, command: str = ""):
        self.building = building
        self.data = Path(data)
        self.port = int(port)
        # How Mosquitto is started: the add-on's own, or (the replica) a command that runs it
        # elsewhere; {conf} is replaced with the configuration file's path
        self.command = command or "mosquitto -c {conf}"
        self.dir = self.data / "mosquitto"
        self.path = self.data / "bus.json"
        self.proc: asyncio.subprocess.Process | None = None
        self.state = self._load()
        self.cert_path, self.key_path = tlsbus.make_cert(self.dir, f"Luxeia site bus {building.key}")
        self.problem = ""

    # --- the passwords and the site key ------------------------------------------------
    def _load(self) -> dict:
        state = json.loads(self.path.read_text()) if self.path.exists() else {}
        state.setdefault("passwords", {})
        state.setdefault("joined", {})
        changed = not self.path.exists()
        for u in users(self.building):
            if u not in state["passwords"]:
                state["passwords"][u] = new_secret()
                changed = True
        # Each floor's own facilities key (lxs_), given only to that floor when it joins: a key
        # seen on one floor works on no other. (bus.json from before kept one for all: unused now.)
        state.setdefault("floor_keys", {})
        if state.pop("site_key", None):
            changed = True
        for f in self.building.floors:
            if f.id not in state["floor_keys"]:
                state["floor_keys"][f.id] = new_secret("lxs_")
                changed = True
        if changed:
            self._save(state)
        return state

    def _save(self, state: dict | None = None) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(state or self.state, f)
        tmp.replace(self.path)

    @property
    def site_password(self) -> str:
        return self.state["passwords"][SITE_USER]

    def floor_key(self, floor: str) -> str:
        return self.state["floor_keys"][floor]

    @property
    def cert(self) -> str:
        """The bus's certificate (public: floors get it from Luxeia's update server)."""
        return self.cert_path.read_text()

    def url(self, host: str = "127.0.0.1") -> str:
        """The site controller's own sign-in to its bus (encrypted, like everyone's)."""
        return f"mqtts://{SITE_USER}:{self.site_password}@{host}:{self.port}"

    def joined(self, floor: str) -> dict:
        return self.state["joined"].get(floor) or {}

    def give_floor(self, floor: str, proof: str, at: float) -> str:
        """A new password for a floor that has just proved it may join (join.py): its old one
        stops working at once. The proof's fingerprint is kept, so it can't be used twice."""
        user = floor_user(floor)
        pw = new_secret()
        self.state["passwords"][user] = pw
        self.state["floor_keys"][floor] = new_secret("lxs_")
        self.state["joined"][floor] = {"at": at, "proof": proof}
        self._save()
        self.write_files()
        self.reload()
        return pw

    def renew(self) -> None:
        """Renew every key (guard.py): every password, every floor's facilities key and the bus's
        certificate are made again. Floors' old sign-ins stop; each joins again by itself through
        Luxeia's update server (join.py). The proofs already used stay used."""
        self.state["passwords"] = {u: new_secret() for u in users(self.building)}
        self.state["floor_keys"] = {f.id: new_secret("lxs_") for f in self.building.floors}
        self._save()
        for p in (self.cert_path, self.key_path):
            p.unlink(missing_ok=True)
        self.cert_path, self.key_path = tlsbus.make_cert(self.dir, f"Luxeia site bus {self.building.key}")
        self.write_files()

    # --- Mosquitto's files ----------------------------------------------------------------
    def write_files(self) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        conf = self.dir / "mosquitto.conf"
        files = {
            # Every controller signs in with its own user; nobody else gets in
            conf: "\n".join([
                "# The site bus, made by the Luxeia site controller: don't edit, it's made again on each start",
                f"listener {self.port}",
                # Encrypted only: the building network belongs to someone else (tlsbus.py)
                f"certfile {self.cert_path}",
                f"keyfile {self.key_path}",
                "tls_version tlsv1.2",
                "allow_anonymous false",
                f"password_file {self.dir / 'passwd'}",
                f"acl_file {self.dir / 'acl'}",
                "persistence false",
                "log_dest stdout",
                "log_type error",
                "log_type warning",
                "log_type notice",
                "connection_messages false",
                # Started as root inside the add-on: stay root, so it can read its own (0600) files
                "user root",
                "",
            ]),
            self.dir / "passwd": "\n".join(password_line(u, self.state["passwords"][u]) for u in users(self.building)) + "\n",
            self.dir / "acl": acl(self.building, addon_users=False) + "\n",
        }
        for path, text in files.items():
            tmp = path.with_suffix(path.suffix + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(text)
            tmp.replace(path)
        return conf

    # --- its log, in plain words ---------------------------------------------------------------
    _dropped = 0   # connections that closed suddenly and haven't come back yet

    def plain(self, line: str) -> tuple[int, str] | None:
        """(level, words) for one of Mosquitto's log lines, or None for one that needs nothing doing.
        A floor restarting closes its connection without a goodbye (OpenSSL's "unexpected eof"),
        then joins again with a new connection: said as the floor coming back."""
        text = re.sub(r"^\d+:\s*", "", line.strip())
        if re.search(r"running mosquitto as user|should not be run as root|Address family not supported", text, re.I):
            return None   # it runs as root on purpose (its own 0600 files); IPv4 works without IPv6
        if "unexpected eof" in text:
            self._dropped += 1
            return (logging.DEBUG, "site bus: a connection closed without saying goodbye (a controller restarting)")
        m = re.match(r"Client (\S+) negotiated (TLSv[\d.]+)", text)
        if m:
            client = m.group(1)
            back = self._dropped > 0
            self._dropped = max(0, self._dropped - 1)
            f = re.match(r"luxeia-floor-.+-([^-/]+)-[0-9a-f]+$", client)
            who = f"Floor {f.group(1)}" if f else "The facilities controller" if client.startswith("luxeia-site-") else f"A controller ({client})"
            return (logging.INFO, f"{who} {'is back on the site bus (it had restarted)' if back else 'joined the site bus'}, encrypted")
        level = logging.WARNING if re.search(r"\b(error|warning)\b", text, re.I) else logging.INFO
        return (level, f"site bus: {text}")

    # --- running it -------------------------------------------------------------------------
    async def run(self) -> None:
        """Runs Mosquitto, and starts it again if it stops (after a short wait, longer each time)."""
        conf = self.write_files()
        wait = 2.0
        while True:
            if self.paused:   # Isolate (guard.py): closed until the lockdown eases
                await asyncio.sleep(1)
                continue
            args = shlex.split(self.command.format(conf=conf, dir=self.dir, port=self.port))
            try:
                self.proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            except OSError as e:
                self.problem = f"the site bus couldn't start ({e})"
                log.error("The site bus couldn't start: %s", e)
                await asyncio.sleep(30)
                continue
            log.info("The site bus is running on port %d", self.port)
            self.problem = ""
            taken = False
            assert self.proc.stdout
            async for raw in self.proc.stdout:
                line = raw.decode(errors="replace").rstrip()
                if "Address in use" in line or "address already in use" in line.lower():
                    taken = True
                said = self.plain(line)
                if said:
                    log.log(*said)
            code = await self.proc.wait()
            self.proc = None
            if self.paused:
                self.problem = "closed while the building is isolated"
                continue
            if taken:
                self.problem = (f"port {self.port} is taken: if Home Assistant's own Mosquitto add-on is running on this NUC, "
                                "stop it (the site controller runs the site bus itself now)")
            else:
                self.problem = f"the site bus stopped (code {code}); starting it again"
            log.error("The site bus stopped: %s", self.problem)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    def reload(self) -> None:
        """Mosquitto reads its password file and access list again: at once, and once more a
        moment after the last change. Mosquitto drops a reload asked for while it's reloading
        (it clears its flag when done), so when floors join and find their flats at the same
        time, the last change was sometimes never read: a floor's flats then stayed shut out
        (found in the replica, 1 December 2026)."""
        self._hup()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if getattr(self, "_again", None):
            self._again.cancel()
        self._again = loop.call_later(RELOAD_AGAIN, self._hup)

    def _hup(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.send_signal(signal.SIGHUP)
            except ProcessLookupError:
                pass

    paused = False

    async def pause(self) -> None:
        """Isolate: the site bus closes, and stays closed until resume()."""
        self.paused = True
        await self.stop()

    def resume(self) -> None:
        self.paused = False
        self.problem = ""

    async def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 10)
            except asyncio.TimeoutError:
                self.proc.kill()
