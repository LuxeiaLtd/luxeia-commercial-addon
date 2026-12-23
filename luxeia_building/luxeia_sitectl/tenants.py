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
# A day's caps (the security review, 22 December 2026): one student asking for a code every minute used up
# the building's share of Luxeia's emails (50 a day) and everyone else's sign-ins and invites with it
CODES_PER_DAY = 8          # codes to one email a day
CODES_PER_BUILDING_DAY = 30  # sign-in codes from this building a day, below the server's share, so invites still go
WRONG_PER_DAY = 20         # wrong codes for one email a day, across every code it was sent
RESENDS_PER_DAY = 3     # invites sent by hand to one tenancy, a day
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
        self.sent: dict[str, list[float]] = {}  # email → when codes were sent (the last day)
        self.wrong: dict[str, list[float]] = {}  # email → when a wrong code was tried (the last day)
        self.invited_path = Path(folder) / "tenant_invites.json"
        # tenancy id → {"at", "by", "count", "sent": [times], "failed": {"at", "why"}}; an older file was a list of ids
        raw = json.loads(self.invited_path.read_text()) if self.invited_path.exists() else {}
        # (an id from the older file was sent, when isn't known: "at" 1)
        self.invites: dict[str, dict] = {tid: {"at": 1, "by": "", "count": 1, "sent": []} for tid in raw} if isinstance(raw, list) else raw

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
        day = [s for s in self.sent.get(email, []) if now - s < 86400]
        recent = [s for s in day if now - s < 3600]
        building_day = sum(1 for times in self.sent.values() for s in times if now - s < 86400)
        if ((recent and now - recent[-1] < CODE_GAP) or len(recent) >= CODES_PER_HOUR or len(day) >= CODES_PER_DAY
                or building_day >= CODES_PER_BUILDING_DAY or self._wrong_today(email, now) >= WRONG_PER_DAY):
            self.sent[email] = day
            self._tidy(now)
            return None, ""
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.codes[email] = {"hash": _h(f"{email}:{code}"), "expires": now + CODE_SECONDS, "tries": 0, "tenancy": t["id"]}
        self.sent[email] = day + [now]
        self._tidy(now)
        return t, code

    def _wrong_today(self, email: str, now: float) -> int:
        self.wrong[email] = [s for s in self.wrong.get(email, []) if now - s < 86400]
        return len(self.wrong[email])

    def _tidy(self, now: float) -> None:
        for d in (self.sent, self.wrong):
            for k in [k for k, v in d.items() if not v or now - v[-1] > 86400]:
                del d[k]

    def finish(self, email: str, code: str, tenancies: list[dict], today: date) -> tuple[str, str]:
        """(a session token, '') or ('', why) in plain words."""
        email = email.strip().lower()
        c = self.codes.get(email)
        wrong = "That code isn't right, or it has run out. Ask for a new one."
        if not c or c["expires"] < self.clock() or c["tries"] >= CODE_TRIES:
            self.codes.pop(email, None)
            return "", wrong
        if self._wrong_today(email, self.clock()) >= WRONG_PER_DAY:
            self.codes.pop(email, None)
            return "", wrong
        c["tries"] += 1
        if not hmac.compare_digest(c["hash"], _h(f"{email}:{''.join(ch for ch in str(code) if ch.isdigit())}")):
            self.wrong.setdefault(email, []).append(self.clock())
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

    @staticmethod
    def hash(token: str) -> str:
        """The session's own key here (its token's hash), for what belongs to it (its phone's alerts)."""
        return _h(token or "")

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

    def phones(self, tid: str) -> tuple[int, float]:
        """How many phones are signed in to a tenancy, and when one was last used (to the hour)."""
        mine = [s for s in self.sessions.values() if s["tenancy"] == tid]
        return len(mine), max((s["seen"] for s in mine), default=0)

    def sign_out_tenancy(self, tid: str) -> int:
        """Signs out every phone on a tenancy (a lost phone, or the tenant asks). How many."""
        gone = [k for k, s in self.sessions.items() if s["tenancy"] == tid]
        for k in gone:
            self.sessions.pop(k)
        if gone:
            self._save()
        return len(gone)

    def sign_out_everyone(self) -> int:
        """Lockdown (luxeia_site/lockdown.py): every phone signed out at once. How many."""
        n = len(self.sessions)
        if n:
            self.sessions.clear()
            self._save()
        return n

    # --- invites when a tenancy starts ---------------------------------------------
    def to_invite(self, tenancies: list[dict], today: date) -> list[dict]:
        """Tenancies running today with an email and no invite yet: ones that couldn't be sent are
        tried again, the longest-waiting last, so one bad address doesn't hold up the rest."""
        due = [t for t in tenancies if t.get("email") and not self.invites.get(t["id"], {}).get("at")
               and date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"])]
        return sorted(due, key=lambda t: self.invites.get(t["id"], {}).get("failed", {}).get("at", 0))

    def may_resend(self, tid: str) -> str:
        """'' or why not: a few invites a day, so a mistyped address isn't sent a stream of them."""
        now = self.clock()
        recent = [x for x in self.invites.get(tid, {}).get("sent", []) if now - x < 86400]
        return "" if len(recent) < RESENDS_PER_DAY else f"It has been sent {len(recent)} times today. Try again tomorrow, or check the email on the tenancy."

    def mark_invited(self, tid: str, by: str = "") -> None:
        now = self.clock()
        old = self.invites.get(tid, {})
        self.invites[tid] = {"at": now, "by": by, "count": old.get("count", 0) + 1,
                             "sent": [x for x in old.get("sent", []) if now - x < 86400] + [now]}
        self._save_invites()

    def mark_failed(self, tid: str, why: str) -> None:
        self.invites.setdefault(tid, {"at": 0, "by": "", "count": 0, "sent": []})["failed"] = {"at": self.clock(), "why": why}
        self._save_invites()

    def _save_invites(self) -> None:
        if len(self.invites) > 5000:
            for k in sorted(self.invites, key=lambda k: self.invites[k].get("at", 0))[:len(self.invites) - 5000]:
                self.invites.pop(k)
        tmp = self.invited_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.invites))
        os.replace(tmp, self.invited_path)

    def status(self, t: dict, today: date, has_address: bool) -> dict:
        """What facilities see about a tenancy's phone app: the invite, and phones signed in.
        invite: sent | failed | waiting (will go shortly) | later (the tenancy hasn't started) |
        no_email | no_address (the app has no web address yet)."""
        inv = self.invites.get(t["id"], {})
        phones, seen = self.phones(t["id"])
        if inv.get("at"):
            state = "sent"
        elif not t.get("email"):
            state = "no_email"
        elif not has_address:
            state = "no_address"
        elif date.fromisoformat(t["start"]) > today:
            state = "later"
        elif inv.get("failed"):
            state = "failed"
        else:
            state = "waiting"
        out = {"invite": state, "phones": phones, "last_used": int(seen // 3600 * 3600) if seen else 0}
        if inv.get("at"):
            out.update(sent=inv["at"], by=inv.get("by", ""), count=inv.get("count", 1))
        if inv.get("failed") and state in ("failed", "sent") and inv["failed"]["at"] > inv.get("at", 0):
            out["failed"] = inv["failed"]
        return out
