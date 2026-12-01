"""The site bus, run by the site controller itself (docs/site-bus.md).

Nothing is set up by hand: on its first start the site controller makes a
password for itself and each floor, and the building's site key, and keeps
them in its own folder (bus.json, read only by this add-on, saved by Home
Assistant's backups). It writes Mosquitto's configuration, password file and
access list (made from the site files, luxeia_site.busacl) and runs
Mosquitto inside its own add-on, restarting it if it stops.

Floors get their password by joining (join.py): each join makes that floor a
new password, so a replaced NUC locks the old one out. Mosquitto reads the new
password file when told to (SIGHUP), without dropping anyone else.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import shlex
import signal
from pathlib import Path

from luxeia_site import Building
from luxeia_site.model import BUS_PORT
from luxeia_site.busacl import SITE_USER, acl, floor_user, users

log = logging.getLogger("luxeia_sitectl.broker")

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
        if not state.get("site_key"):
            state["site_key"] = new_secret("lxs_")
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

    @property
    def site_key(self) -> str:
        return self.state["site_key"]

    def url(self, host: str = "127.0.0.1") -> str:
        """The site controller's own sign-in to its bus."""
        return f"mqtt://{SITE_USER}:{self.site_password}@{host}:{self.port}"

    def joined(self, floor: str) -> dict:
        return self.state["joined"].get(floor) or {}

    def give_floor(self, floor: str, proof: str, at: float) -> str:
        """A new password for a floor that has just proved it may join (join.py): its old one
        stops working at once. The proof's fingerprint is kept, so it can't be used twice."""
        user = floor_user(floor)
        pw = new_secret()
        self.state["passwords"][user] = pw
        self.state["joined"][floor] = {"at": at, "proof": proof}
        self._save()
        self.write_files()
        self.reload()
        return pw

    # --- Mosquitto's files ----------------------------------------------------------------
    def write_files(self) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        conf = self.dir / "mosquitto.conf"
        files = {
            # Every controller signs in with its own user; nobody else gets in
            conf: "\n".join([
                "# The site bus, made by the Luxeia site controller: don't edit, it's made again on each start",
                f"listener {self.port}",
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

    # --- running it -------------------------------------------------------------------------
    async def run(self) -> None:
        """Runs Mosquitto, and starts it again if it stops (after a short wait, longer each time)."""
        conf = self.write_files()
        wait = 2.0
        while True:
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
                log.info("site bus: %s", line)
            code = await self.proc.wait()
            self.proc = None
            if taken:
                self.problem = (f"port {self.port} is taken: if Home Assistant's own Mosquitto add-on is running on this NUC, "
                                "stop it (the site controller runs the site bus itself now)")
            else:
                self.problem = f"the site bus stopped (code {code}); starting it again"
            log.error("The site bus stopped: %s", self.problem)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    def reload(self) -> None:
        """Mosquitto reads its password file and access list again."""
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.send_signal(signal.SIGHUP)
            except ProcessLookupError:
                pass

    async def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 10)
            except asyncio.TimeoutError:
                self.proc.kill()
