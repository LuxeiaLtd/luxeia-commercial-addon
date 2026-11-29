"""Facilities staff: their own accounts on the site controller, passwords
kept only as salted scrypt hashes, sessions as random cookies."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

SESSION_SECONDS = 12 * 3600
MIN_PASSWORD = 10


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


class Staff:
    def __init__(self, folder: Path):
        self.path = Path(folder) / "staff.json"
        self.people: dict[str, dict] = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.sessions: dict[str, dict] = {}
        self.failures: dict[str, list[float]] = {}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.people, indent=1))
        os.replace(tmp, self.path)

    def add(self, email: str, name: str, password: str, role: str = "facilities") -> None:
        email = email.strip().lower()
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"the password needs at least {MIN_PASSWORD} characters")
        salt = secrets.token_bytes(16)
        self.people[email] = {"name": name.strip() or email, "role": role, "salt": salt.hex(), "hash": _hash(password, salt)}
        self.save()

    def remove(self, email: str) -> None:
        self.people.pop(email.strip().lower(), None)
        self.sessions = {k: v for k, v in self.sessions.items() if v["email"] != email.strip().lower()}
        self.save()

    def sign_in(self, email: str, password: str) -> tuple[str, str]:
        """(session, "") or ("", why). Five wrong passwords in 10 minutes pause that email."""
        email = str(email or "").strip().lower()
        now = time.time()
        recent = [t for t in self.failures.get(email, []) if now - t < 600]
        if len(recent) >= 5:
            return "", "Too many tries. Wait 10 minutes and try again."
        p = self.people.get(email)
        ok = bool(p) and hmac.compare_digest(_hash(str(password or ""), bytes.fromhex(p["salt"])), p["hash"])
        if not ok:
            self.failures[email] = recent + [now]
            return "", "That email and password don't match."
        self.failures.pop(email, None)
        token = secrets.token_urlsafe(32)
        self.sessions[token] = {"email": email, "until": now + SESSION_SECONDS}
        return token, ""

    def who(self, token: str) -> dict | None:
        s = self.sessions.get(token or "")
        if not s or s["until"] < time.time() or s["email"] not in self.people:
            self.sessions.pop(token or "", None)
            return None
        return {"email": s["email"], **{k: v for k, v in self.people[s["email"]].items() if k in ("name", "role")}}

    def sign_out(self, token: str) -> None:
        self.sessions.pop(token or "", None)
