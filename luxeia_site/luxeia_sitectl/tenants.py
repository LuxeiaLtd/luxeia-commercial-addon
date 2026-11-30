"""Tenants' sign-in for their phone app (docs/tenant-app.md). Pure apart from
its file: a tenant gives the email on their tenancy, gets a 6-digit code by
email, and is signed in to their own flat for as long as that tenancy runs.

Nothing here says whether an email has a tenancy: the app always answers the
same way. Codes are kept only in memory (a restart just means asking again),
hashed, for 15 minutes and 5 tries; sessions are kept hashed in
tenant_sessions.json and end the moment their tenancy does.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import date
from pathlib import Path

CODE_SECONDS = 15 * 60
CODE_TRIES = 5
CODE_GAP = 60          # one code per email a minute
CODES_PER_HOUR = 5
SESSION_DAYS = 120     # a phone stays signed in this long, at most (and never past the tenancy)


def _h(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def current(tenancies: list[dict], email: str, today: date) -> dict | None:
    """The tenancy with this email that runs today, if any."""
    email = email.strip().lower()
    for t in tenancies:
        if t.get("email", "").lower() == email and email and date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"]):
            return t
    return None


class Tenants:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / "tenant_sessions.json"
        self.clock = clock
        self.sessions: dict[str, dict] = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.codes: dict[str, dict] = {}       # email → {"hash", "expires", "tries", "tenancy"}
        self.sent: dict[str, list[float]] = {}  # email → when codes were sent (the last hour)
        self.invited_path = Path(folder) / "tenant_invites.json"
        self.invited: list[str] = json.loads(self.invited_path.read_text()) if self.invited_path.exists() else []

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.sessions))
        os.replace(tmp, self.path)

    # --- signing in -------------------------------------------------------------------
    def start(self, email: str, tenancies: list[dict], today: date) -> tuple[dict | None, str]:
        """(the tenancy, a new code to email) if this email has a tenancy today and may have a
        code now; (None, "") otherwise, which the app answers exactly as if it had."""
        email = email.strip().lower()
        t = current(tenancies, email, today)
        if not t:
            return None, ""
        now = self.clock()
        recent = [s for s in self.sent.get(email, []) if now - s < 3600]
        if (recent and now - recent[-1] < CODE_GAP) or len(recent) >= CODES_PER_HOUR:
            self.sent[email] = recent
            return None, ""
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.codes[email] = {"hash": _h(f"{email}:{code}"), "expires": now + CODE_SECONDS, "tries": 0, "tenancy": t["id"]}
        self.sent[email] = recent + [now]
        return t, code

    def finish(self, email: str, code: str, tenancies: list[dict], today: date) -> tuple[str, str]:
        """(a session token, '') or ('', why) in plain words."""
        email = email.strip().lower()
        c = self.codes.get(email)
        wrong = "That code isn't right, or it has run out. Ask for a new one."
        if not c or c["expires"] < self.clock() or c["tries"] >= CODE_TRIES:
            self.codes.pop(email, None)
            return "", wrong
        c["tries"] += 1
        if not hmac.compare_digest(c["hash"], _h(f"{email}:{''.join(ch for ch in str(code) if ch.isdigit())}")):
            return "", wrong
        self.codes.pop(email, None)
        t = current(tenancies, email, today)
        if not t or t["id"] != c["tenancy"]:
            return "", wrong
        token = "lxt_" + secrets.token_urlsafe(32)
        now = self.clock()
        self.sessions[_h(token)] = {"tenancy": t["id"], "flat": t["flat"], "email": email, "made": now, "seen": now}
        self._save()
        return token, ""

    def who(self, token: str, tenancies: list[dict], today: date) -> dict | None:
        """The signed-in tenant, while their tenancy runs and the email on it is theirs."""
        if not token or not token.startswith("lxt_"):
            return None
        key = _h(token)
        s = self.sessions.get(key)
        if not s:
            return None
        t = next((x for x in tenancies if x["id"] == s["tenancy"]), None)
        now = self.clock()
        if (not t or t["flat"] != s["flat"] or t.get("email", "").lower() != s["email"]
                or not date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"]) or now - s["made"] > SESSION_DAYS * 86400):
            self.sessions.pop(key, None)
            self._save()
            return None
        if now - s["seen"] > 3600:
            s["seen"] = now
            self._save()
        return {**s, "ends": t["end"], "ref": t["ref"]}

    def sign_out(self, token: str) -> None:
        if self.sessions.pop(_h(token or ""), None):
            self._save()

    def tidy(self, tenancies: list[dict], today: date) -> int:
        """Sessions whose tenancy has ended or changed hands are dropped. How many went."""
        ok = {t["id"]: t for t in tenancies}
        gone = [k for k, s in self.sessions.items()
                if not (t := ok.get(s["tenancy"])) or t.get("email", "").lower() != s["email"] or date.fromisoformat(t["end"]) < today]
        for k in gone:
            self.sessions.pop(k)
        if gone:
            self._save()
        return len(gone)

    def signed_in(self, flat: str) -> int:
        return sum(1 for s in self.sessions.values() if s["flat"] == flat)

    # --- invites when a tenancy starts ---------------------------------------------
    def to_invite(self, tenancies: list[dict], today: date) -> list[dict]:
        return [t for t in tenancies if t.get("email") and t["id"] not in self.invited
                and date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"])]

    def mark_invited(self, tid: str) -> None:
        self.invited.append(tid)
        del self.invited[:-5000]
        tmp = self.invited_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.invited))
        os.replace(tmp, self.invited_path)
