"""Tripwires: things nobody honest ever touches, so a touch means someone is looking
for a way in (docs/security.md › Tripwires; the owner, 2 December 2026).

Not a honeypot (a fake system that keeps an attacker talking, which needs looking
after and can itself become a way in): each tripwire just notices, and says so.

  Decoy ports    every controller listens on ports nobody uses on a Luxeia NUC (telnet,
                 remote desktop): a connection from anywhere means someone is scanning
                 the building network, or the students' Wi-Fi can reach the NUCs.
  Decoy pages    the facilities app answers the addresses attackers' tools try first
                 (/.env, /wp-login.php, /.git/config, …) with "not found", and notes it.
  Decoy names    signing in to the facilities app as admin, root and the like.
  A decoy key    a key in the add-on's config folder, written to look like a spare
                 facilities key: nothing ever uses it, so anyone presenting it read a
                 file they shouldn't have.

A touch is a red alert in the facilities app, an email to Luxeia (through the
update server), and, unless facilities have switched it off (security.auto_watch),
the building goes into Watch by itself (lockdown.py). The students' app, which is
on the internet, sees scanners all day: its decoy pages are only counted.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("luxeia_site.tripwire")

# Inside the container; the add-on maps them to the NUC's 23 and 3389 (config.yaml)
PORTS = {2323: "telnet", 3389: "remote desktop"}
PORT_NAMES = {2323: 23, 3389: 3389}
DECOY_PATHS = ("/.env", "/wp-login.php", "/wp-admin", "/xmlrpc.php", "/.git", "/phpmyadmin", "/pma", "/admin.php",
               "/server-status", "/actuator", "/cgi-bin", "/boaform", "/hnap1", "/.aws", "/config.php", "/vendor/phpunit",
               "/shell", "/manager/html", "/solr", "/owa", "/autodiscover")
DECOY_NAMES = {"admin", "root", "administrator", "test", "guest", "user", "support", "sysadmin", "pi", "ubnt", "operator"}
GAP = float(os.environ.get("LUXEIA_TRIP_GAP", "600"))   # the same thing from the same place: once per 10 minutes


def ports_from_env() -> dict[int, str]:
    """LUXEIA_TRIP_PORTS: "2323,3389" (the default), or "" for none (the replica, whose
    controllers share one computer, gives each its own)."""
    raw = os.environ.get("LUXEIA_TRIP_PORTS")
    if raw is None:
        return dict(PORTS)
    out = {}
    for x in raw.split(","):
        if x.strip().isdigit():
            p = int(x.strip())
            out[p] = PORTS.get(p, "decoy")
    return out   # the same thing from the same place: once per 10 minutes


def decoy_path(path: str) -> bool:
    p = (path or "").lower()
    return any(p == d or p.startswith(d + "/") or p.startswith(d + "?") or (d.endswith(".php") and p.startswith(d)) for d in DECOY_PATHS)


def decoy_name(email: str) -> bool:
    e = str(email or "").strip().lower()
    local = e.split("@", 1)[0]
    return e in DECOY_NAMES or ("@" not in e and local in DECOY_NAMES) or local in {"admin", "root", "administrator"}


class Tripwires:
    """on_trip(event) is called (at most once per GAP for the same thing from the same place)
    with {"what": "port"|"page"|"name"|"key", "detail": plain words, "from": address, "at": time}."""

    def __init__(self, folder: Path, on_trip: Callable[[dict], object], config_dir: Path | None = None,
                 ports: dict[int, str] | None = None, clock=time.time):
        self.folder = Path(folder)
        self.on_trip = on_trip
        self.config_dir = Path(config_dir) if config_dir else None
        self.ports = PORTS if ports is None else ports
        self.clock = clock
        self.recent: dict[tuple, float] = {}
        self.trips: list[dict] = []
        self.counted = 0          # decoy pages on the public students' app (scanners): counted only
        self.listening: list[int] = []
        self.key = self._decoy_key()

    # --- the decoy key ----------------------------------------------------------------
    def _decoy_key(self) -> str:
        path = self.folder / "decoy.json"
        try:
            key = json.loads(path.read_text())["key"]
        except (OSError, ValueError, KeyError):
            key = "lxs_" + secrets.token_urlsafe(32)
            self.folder.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"key": key}, f)
        if self.config_dir and self.config_dir.is_dir():
            bait = self.config_dir / "facilities-key-spare.txt"
            if not bait.exists():
                try:
                    bait.write_text("# Spare facilities key (keep safe)\n" + key + "\n")
                except OSError:
                    pass
        return key

    def renew_key(self) -> None:
        """Renew every key: a new decoy (the old one stays a tripwire until the restart)."""
        (self.folder / "decoy.json").unlink(missing_ok=True)
        if self.config_dir:
            (self.config_dir / "facilities-key-spare.txt").unlink(missing_ok=True)
        self.key = self._decoy_key()

    def is_decoy_key(self, key: str) -> bool:
        return bool(key) and secrets.compare_digest(str(key), self.key)

    # --- noting ---------------------------------------------------------------------------
    def trip(self, what: str, detail: str, source: str = "") -> bool:
        now = self.clock()
        k = (what, detail, source)
        if now - self.recent.get(k, 0) < GAP:
            return False
        self.recent = {x: t for x, t in self.recent.items() if now - t < GAP}
        self.recent[k] = now
        event = {"what": what, "detail": detail[:200], "from": str(source or "")[:64], "at": now}
        self.trips = ([event] + self.trips)[:50]
        log.warning("Tripwire: %s%s", detail, f" (from {source})" if source else "")
        try:
            r = self.on_trip(event)
            if asyncio.iscoroutine(r):
                asyncio.ensure_future(r)
        except Exception:  # noqa: BLE001
            log.exception("a tripwire's alarm failed")
        return True

    def status(self) -> dict:
        return {"ports": [PORT_NAMES.get(p, p) for p in self.listening], "trips": len(self.trips),
                "last": self.trips[0] if self.trips else None, "scans": self.counted}

    # --- decoy ports -------------------------------------------------------------------------
    async def listen(self) -> None:
        for port, name in self.ports.items():
            async def handle(reader, writer, port=port, name=name):
                peer = writer.get_extra_info("peername") or ("", 0)
                try:
                    if name == "telnet":
                        writer.write(b"\r\nlogin: ")
                        await writer.drain()
                        await asyncio.wait_for(reader.read(256), 5)
                except (asyncio.TimeoutError, OSError):
                    pass
                finally:
                    writer.close()
                self.trip("port", f"Someone tried the {name} port ({PORT_NAMES.get(port, port)}) on this NUC", peer[0])
            try:
                await asyncio.start_server(handle, "0.0.0.0", port)
                self.listening.append(port)
            except OSError as e:
                log.warning("The %s tripwire couldn't listen on %d: %s", name, port, e)
