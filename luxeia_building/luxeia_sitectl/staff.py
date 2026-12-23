"""Facilities staff: their own accounts on the site controller, passwords
kept only as salted scrypt hashes, sessions as random cookies.

Who may do what (docs/staff-and-jobs.md): every person has a role, which
gives a set of rights, and a scope, the floors they work on (none listed:
the whole building). The site controller checks both on every request and
every live update, so what someone can't see never reaches their browser.

  owner       Luxeia: everything, and the only one who changes what a role can do
  manager     the facilities manager: everything on site, and adds technicians and contractors
  technician  works on flats and jobs; no tenancies, settings or staff
  contractor  a third party: only the jobs given to them, only between their dates,
              and only those jobs' flats (never tenants' details)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import date
from pathlib import Path

SESSION_SECONDS = 12 * 3600
MIN_PASSWORD = 10
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# (right, group, what it lets someone do)
RIGHTS = [
    ("view", "The building", "See the building: every flat in their floors, alerts and the log"),
    ("alerts", "The building", "Say “I'm on it” to an alert"),
    ("support", "The building", "Ask Luxeia for help from the app"),
    ("commission", "The building", "Tick off commissioning tests and sign off flats, floors and the building"),
    ("control", "Flats", "Switch lights, change heating and ventilation"),
    ("water", "Flats", "Turn a flat's water off and back on"),
    ("screens", "Flats", "Set up and stop flats' screens"),
    ("tenancies", "Tenancies", "See and change tenancies (references and tenants' emails), import them and move flats out"),
    ("messages", "Tenancies", "Send messages to tenants' screens"),
    ("jobs.work", "Jobs", "Work the jobs given to them"),
    ("jobs.manage", "Jobs", "Raise, give out, change and close any job"),
    ("maintenance", "Maintenance", "Record maintenance checks and change the register"),
    ("reports", "Reports", "See reports and download the figures"),
    ("settings", "Settings", "Change the building's settings, phone alerts and job timings"),
    ("updates", "Settings", "Hold Luxeia's updates"),
    ("lockdown", "Settings", "Start Watch or Lockdown when the building may be under attack (only Luxeia ends it)"),
    ("staff", "Staff", "Add staff, and change and switch off their accounts"),
]
RIGHT_KEYS = [r[0] for r in RIGHTS]

ROLES = {
    "owner": {"label": "Luxeia", "rank": 0, "rights": RIGHT_KEYS,
              "about": "Everything, including what each role can do. The account Luxeia holds."},
    "manager": {"label": "Facilities manager", "rank": 1, "rights": RIGHT_KEYS,
                "about": "Runs the building day to day, and adds technicians and contractors."},
    "technician": {"label": "Technician", "rank": 2,
                   "rights": ["view", "alerts", "support", "commission", "control", "water", "screens", "jobs.work", "jobs.manage", "maintenance", "reports"],
                   "about": "Works on flats and jobs. No tenancies, settings or staff."},
    "contractor": {"label": "Contractor", "rank": 3, "rights": ["jobs.work"],
                   "about": "Only the jobs given to them and those jobs' flats, between their dates. Never sees tenants' details."},
}
LEGACY = {"facilities": "manager"}  # accounts from before roles


COST = 2**16       # scrypt's n for new passwords; older accounts (2**14, no "n") move up when they next sign in
_DUMMY_SALT = secrets.token_bytes(16)
_SAVING = threading.Lock()


def _hash(password: str, salt: bytes, n: int = COST) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=8, p=1, dklen=32, maxmem=256 * 1024 * 1024).hex()


def _new_hash(password: str) -> dict:
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "hash": _hash(password, salt), "n": COST}


def _matches(p: dict | None, password: str) -> bool:
    """Whether the password is this account's. With no account, the same work
    is done anyway, so the time taken doesn't say which emails have one."""
    if not p:
        _hash(str(password or ""), _DUMMY_SALT)
        return False
    return hmac.compare_digest(_hash(str(password or ""), bytes.fromhex(p["salt"]), int(p.get("n") or 2**14)), p["hash"])


def temporary_password() -> str:
    """Easy to read out and type: three groups of letters and numbers, no look-alikes."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def _date(v) -> str:
    if not v:
        return ""
    try:
        return date.fromisoformat(str(v)).isoformat()
    except ValueError:
        raise ValueError("Give the dates as day, month and year.")


def _long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


THEMES = ("system", "light", "dark")
RESERVED_NAMES = {"system", "tenancies", "tenancy", "the site controller", "luxeia", "facilities", "building management",
                  "the building", "automatic", "the flat's screen", "the tenant's phone", "on the device itself or its own app"}
STARTS = ("flats", "alerts", "jobs")
TEXT_SIZES = ("normal", "larger", "largest")
OWN = ("name", "phone", "mobile", "theme", "start", "text_size", "texts", "nav", "seen")


def picture_key(email: str) -> str:
    """A person's picture's name: never their email in an address."""
    import hashlib
    return hashlib.sha256(("luxeia-picture:" + email).encode()).hexdigest()[:20]

class Staff:
    def __init__(self, folder: Path, today=date.today, floors: list[str] | None = None):
        self.path = Path(folder) / "staff.json"
        saved = json.loads(self.path.read_text()) if self.path.exists() else {}
        # Before roles, the file was only {email: person}
        if "people" not in saved:
            saved = {"people": saved, "roles": {}}
        self.people: dict[str, dict] = saved["people"]
        for p in self.people.values():
            p["role"] = LEGACY.get(p.get("role", ""), p.get("role", "manager"))
            if p["role"] not in ROLES:
                p["role"] = "technician"
        self.role_rights: dict[str, list[str]] = saved.get("roles", {})
        self.today = today
        self.floors = floors or []
        self.sessions: dict[str, dict] = {}
        self.failures: dict[str, list[float]] = {}

    def save(self) -> None:
        """Read only by this add-on (it holds the password hashes). Sign-ins check passwords on
        another thread (web.py), so writes take turns."""
        with _SAVING:
            text = json.dumps({"people": self.people, "roles": self.role_rights}, indent=1)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(text)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)

    # --- roles ---------------------------------------------------------------------
    def rights_of(self, role: str) -> list[str]:
        if role == "owner":
            return list(RIGHT_KEYS)
        return [r for r in RIGHT_KEYS if r in self.role_rights.get(role, ROLES[role]["rights"])]

    def roles(self) -> list[dict]:
        return [{"key": k, "label": v["label"], "about": v["about"], "rights": self.rights_of(k), "default": ROLES[k]["rights"],
                 "fixed": k == "owner"} for k, v in ROLES.items()]

    def set_role_rights(self, role: str, rights: list[str], actor: dict) -> str:
        if actor.get("role") != "owner":
            return "Only Luxeia can change what a role can do."
        if role not in ROLES or role == "owner":
            return "That role can't be changed."
        clean = [r for r in RIGHT_KEYS if r in (rights or [])]
        if role == "manager" and "staff" not in clean:
            return "The facilities manager keeps “Add staff”, so the building is never left with nobody to add people."
        if clean == ROLES[role]["rights"]:
            self.role_rights.pop(role, None)
        else:
            self.role_rights[role] = clean
        self.save()
        return ""

    # --- accounts --------------------------------------------------------------------
    def add(self, email: str, name: str, password: str, role: str = "manager", **more) -> None:
        """For the command line (python -m luxeia_sitectl add-staff) and set-up."""
        email = email.strip().lower()
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"the password needs at least {MIN_PASSWORD} characters")
        role = LEGACY.get(role, role)
        if role not in ROLES:
            raise ValueError(f"the role is one of {', '.join(ROLES)}")
        self.people[email] = {"name": name.strip() or email, "role": role, **_new_hash(password),
                              "scope": [], "status": "active", "from": "", "until": "", "phone": "", "company": "",
                              "added": time.time(), "by": more.get("by", "set-up"), "must_change": bool(more.get("must_change"))}
        self.save()

    def _check(self, data: dict, existing: dict | None) -> dict:
        out = {}
        if "name" in data or not existing:
            name = str(data.get("name") or "").strip()[:80]
            if not name:
                raise ValueError("Give their name.")
            # The log names who did what: never another person's name, or what the system's own
            # entries say (the security review, 22 December 2026)
            low = " ".join(name.lower().split())
            if low in RESERVED_NAMES or low.startswith(("flat ", "floor ")):
                raise ValueError("Choose a name that's a person's name.")
            if any(" ".join(str(p.get("name", "")).lower().split()) == low for p in self.people.values() if p is not existing):
                raise ValueError("Someone here already has that name. Add a surname or initial.")
            out["name"] = name
        if "role" in data or not existing:
            role = str(data.get("role") or "")
            if role not in ROLES:
                raise ValueError("Choose what they do.")
            out["role"] = role
        if "scope" in data:
            scope = [str(f) for f in (data.get("scope") or [])]
            bad = [f for f in scope if self.floors and f not in self.floors]
            if bad:
                raise ValueError("Choose floors this building has.")
            out["scope"] = sorted(set(scope), key=lambda f: (len(f), f)) if set(scope) != set(self.floors) else []
        for k in ("from", "until"):
            if k in data:
                out[k] = _date(data.get(k))
        if out.get("from") and out.get("until") and out["until"] < out["from"]:
            raise ValueError("Their access ends before it starts.")
        if "status" in data:
            if data["status"] not in ("active", "suspended"):
                raise ValueError("Their account is either on or off.")
            out["status"] = data["status"]
        for k, n in (("phone", 80), ("company", 80)):
            if k in data:
                out[k] = str(data.get(k) or "").strip()[:n]
        # Each person's own choices, on their account page (the owner, 22 December 2026)
        if "start" in data:
            if data["start"] not in STARTS:
                raise ValueError("Choose the page the app opens on.")
            out["start"] = data["start"]
        if "text_size" in data:
            if data["text_size"] not in TEXT_SIZES:
                raise ValueError("Choose a text size.")
            out["text_size"] = data["text_size"]
        if "texts" in data:
            out["texts"] = bool(data["texts"])
        if "theme" in data:
            # Light, dark or as the computer is: kept with the person, not the computer (the owner, 22 December 2026)
            if data["theme"] not in THEMES:
                raise ValueError("Choose light, dark or as this computer is.")
            out["theme"] = data["theme"]
        if "nav" in data:
            # The menu folded to its icons, or open (the owner, 23 December 2026)
            if data["nav"] not in ("open", "folded"):
                raise ValueError("Choose an open or a folded menu.")
            out["nav"] = data["nav"]
        if "seen" in data:
            # The newest What's new this person has seen: shown again only after a newer one
            seen = str(data.get("seen") or "")[:20]
            if seen and not all(c.isdigit() or c == "." for c in seen):
                raise ValueError("That isn't a version.")
            out["seen"] = seen
        if "mobile" in data:
            from .texts import mobile
            raw = str(data.get("mobile") or "").strip()
            if raw and not mobile(raw):
                raise ValueError("That mobile number doesn't look right. Type it as 07700 900123 or +44 7700 900123.")
            out["mobile"] = mobile(raw) if raw else ""
        role = out.get("role") or (existing or {}).get("role")
        until = out.get("until", (existing or {}).get("until"))
        if role == "contractor" and not until:
            raise ValueError("Give the date a contractor's access ends.")
        return out

    def _may_manage(self, actor: dict, role: str) -> str:
        if "staff" not in actor.get("rights", []):
            return "You can't change staff accounts."
        if actor.get("role") != "owner" and ROLES[role]["rank"] <= ROLES[actor["role"]]["rank"]:
            return f"Only Luxeia can add or change a {ROLES[role]['label'].lower()}."
        return ""

    def _keeps_someone(self, email: str, after: dict | None) -> bool:
        """Someone active must always be able to add staff."""
        def can(p):
            return p and p.get("status", "active") == "active" and "staff" in self.rights_of(p["role"])
        return any(can(after if e == email else p) for e, p in self.people.items() if not (e == email and after is None))

    def create(self, data: dict, actor: dict) -> tuple[dict | None, str, str]:
        """(person, temporary password, error)"""
        email = str(data.get("email") or "").strip().lower()
        if not EMAIL.match(email):
            return None, "", "That email address doesn't look right."
        if email in self.people:
            return None, "", "Someone with that email already has an account."
        try:
            clean = self._check(data, None)
        except ValueError as e:
            return None, "", str(e)
        err = self._may_manage(actor, clean["role"])
        if err:
            return None, "", err
        password = temporary_password()
        self.people[email] = {"scope": [], "status": "active", "from": "", "until": "", "phone": "", "company": "", **clean,
                              **_new_hash(password), "added": time.time(), "by": actor["name"], "must_change": True}
        self.save()
        return self.public(email), password, ""

    def update(self, email: str, data: dict, actor: dict) -> tuple[dict | None, str]:
        email = email.strip().lower()
        p = self.people.get(email)
        if not p:
            return None, "That account isn't here any more."
        try:
            clean = self._check({k: v for k, v in data.items() if k in ("name", "role", "scope", "from", "until", "status", "phone", "company") + OWN}, p)
        except ValueError as e:
            return None, str(e)
        if email == actor.get("email") and any(k in clean and clean[k] != p.get(k) for k in ("role", "scope", "status", "from", "until")):
            return None, "You can't change your own role, floors or access. Ask someone else who can add staff."
        # Anyone may keep their own name, phone and mobile up to date
        own = email == actor.get("email") and all(clean[k] == p.get(k) for k in clean if k not in OWN)
        err = "" if own else self._may_manage(actor, p["role"])
        if err:
            return None, err
        if "role" in clean and clean["role"] != p["role"]:
            err = self._may_manage(actor, clean["role"])
            if err:
                return None, err
        after = {**p, **clean}
        if not self._keeps_someone(email, after):
            return None, "Someone active must always be able to add staff, so this can't be changed."
        p.update(clean)
        self.save()
        return self.public(email), ""

    def reset_password(self, email: str, actor: dict) -> tuple[str, str]:
        p = self.people.get(email.strip().lower())
        if not p:
            return "", "That account isn't here any more."
        err = self._may_manage(actor, p["role"])
        if err:
            return "", err
        password = temporary_password()
        p.update({**_new_hash(password), "must_change": True})
        self.sessions = {k: v for k, v in self.sessions.items() if v["email"] != email.strip().lower()}
        self.save()
        return password, ""

    def _password_ok(self, email: str, password) -> str:
        """'' when it's theirs; else why. Wrong ones count with sign-in's (five in 10 minutes pause it)."""
        now = time.time()
        recent = [t for t in self.failures.get(email, []) if now - t < 600]
        if len(recent) >= 5:
            return "Too many tries. Wait 10 minutes and try again."
        if not _matches(self.people.get(email), password):
            self.failures[email] = recent + [now]
            return "Your password isn't right."
        return ""

    def change_password(self, email: str, old: str, new: str) -> str:
        p = self.people.get(email)
        why = self._password_ok(email, old)
        if not p or why:
            return why.replace("Your password", "Your current password") or "Your current password isn't right."
        if len(str(new or "")) < MIN_PASSWORD:
            return f"Choose a password of at least {MIN_PASSWORD} characters."
        if new == old:
            return "Choose a new password, not the same one."
        p.update({**_new_hash(new), "must_change": False, "password_at": time.time()})
        self.save()
        return ""

    # --- a person's own account (the owner, 22 December 2026) --------------------------------
    def change_email(self, email: str, new: str, password: str) -> tuple[str, str]:
        """Their sign-in email, confirmed by their password (the building sends staff no email). (new, error)"""
        p = self.people.get(email)
        new = str(new or "").strip().lower()
        why = self._password_ok(email, password)
        if not p or why:
            return "", why or "Your password isn't right."
        if "@" not in new or "." not in new.split("@")[-1] or len(new) > 120 or any(c.isspace() for c in new):
            return "", "That email address doesn't look right."
        if new == email:
            return "", "That's already your email."
        if new in self.people:
            return "", "Someone here already signs in with that email."
        self.people[new] = self.people.pop(email)
        for v in self.sessions.values():
            if v["email"] == email:
                v["email"] = new
        old_pic, new_pic = self.picture_path(email), self.picture_path(new)
        if old_pic.exists():
            os.replace(old_pic, new_pic)
        self.save()
        return new, ""

    def sign_out_others(self, email: str, keep: str) -> int:
        gone = [k for k, v in self.sessions.items() if v["email"] == email and k != keep]
        for k in gone:
            self.sessions.pop(k, None)
        if gone:
            self.save()
        return len(gone)

    def picture_path(self, email: str) -> Path:
        return self.path.parent / "pictures" / f"{picture_key(email)}.jpg"

    def set_picture(self, email: str, jpeg: bytes | None) -> str:
        """A JPEG made small in the browser, kept beside the staff file; None takes it away."""
        p = self.people.get(email)
        if not p:
            return "That account isn't here any more."
        path = self.picture_path(email)
        if jpeg is None:
            path.unlink(missing_ok=True)
            p["picture"] = 0
        else:
            if not jpeg.startswith(b"\xff\xd8") or len(jpeg) > 400_000:
                return "Choose a photo (a JPEG under 400 kB once made small)."
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(jpeg)
            os.replace(tmp, path)
            p["picture"] = int(time.time())
        self.save()
        return ""

    def delete(self, email: str, actor: dict) -> str:
        email = email.strip().lower()
        p = self.people.get(email)
        if not p:
            return "That account isn't here any more."
        if email == actor.get("email"):
            return "You can't remove your own account."
        err = self._may_manage(actor, p["role"])
        if err:
            return err
        if not self._keeps_someone(email, None):
            return "Someone active must always be able to add staff, so this account can't be removed."
        self.remove(email)
        return ""

    def remove(self, email: str) -> None:
        self.people.pop(email.strip().lower(), None)
        self.sessions = {k: v for k, v in self.sessions.items() if v["email"] != email.strip().lower()}
        self.save()

    def public(self, email: str) -> dict:
        p = self.people[email]
        return {"email": email, **{k: p.get(k, d) for k, d in (("name", email), ("role", "manager"), ("scope", []), ("status", "active"),
                                                                 ("from", ""), ("until", ""), ("phone", ""), ("mobile", ""), ("company", ""), ("added", 0),
                                                                 ("by", ""), ("last", 0), ("must_change", False), ("theme", "system"),
                                                                 ("start", "flats"), ("text_size", "normal"), ("texts", True), ("picture", 0),
                                                                 ("password_at", 0))},
                "picture_key": picture_key(email),
                "role_label": ROLES[p["role"]]["label"], "access": self.access(p)[1]}

    def list(self) -> list[dict]:
        return sorted((self.public(e) for e in self.people), key=lambda p: (ROLES[p["role"]]["rank"], p["name"].lower()))

    # --- signing in ------------------------------------------------------------------
    def access(self, p: dict) -> tuple[bool, str]:
        """(may sign in now, why not)"""
        if p.get("status", "active") != "active":
            return False, "Your account is switched off, so you can't sign in. Whoever looks after staff accounts can switch it back on."
        today = self.today().isoformat()
        if p.get("from") and today < p["from"]:
            return False, f"Your access starts on {_long_date(p['from'])}."
        if p.get("until") and today > p["until"]:
            return False, f"Your access ended on {_long_date(p['until'])}."
        return True, ""

    # --- the first account (docs/runbook.md step 3) ------------------------------------
    def first_account(self, code_wanted: str, data: dict) -> tuple[str, str]:
        """(session, "") or ("", why). While nobody has an account, whoever has the add-on's
        "First account code" (set in Home Assistant, so only its administrator) makes Luxeia's
        own account, choosing its password. Ten wrong codes in 10 minutes pause it."""
        if self.people:
            return "", "This building already has its first account. Sign in instead."
        if not code_wanted:
            return "", ("No first account code has reached this add-on yet. On Luxeia's admin page (Buildings, this building) choose "
                        "Make a first account code: it arrives within 15 minutes, or at once if you restart the add-on.")
        now = time.time()
        recent = [t for t in self.failures.get(":first", []) if now - t < 600]
        if len(recent) >= 10:
            return "", "Too many tries. Wait 10 minutes and try again."
        def plain(v: str) -> bytes:  # spaces, dashes and capitals don't matter
            return "".join(ch for ch in str(v or "").lower() if ch.isalnum()).encode()

        if not hmac.compare_digest(plain(data.get("code")), plain(code_wanted)):
            self.failures[":first"] = recent + [now]
            return "", "That isn't this add-on's first account code. It's in the add-on's configuration in Home Assistant."
        email = str(data.get("email") or "").strip().lower()
        name = str(data.get("name") or "").strip()[:80]
        password = str(data.get("password") or "")
        if "@" not in email or "." not in email.split("@")[-1] or len(email) > 120:
            return "", "Give your email address."
        if not name:
            return "", "Give your name."
        if len(password) < MIN_PASSWORD:
            return "", f"Choose a password of at least {MIN_PASSWORD} characters."
        self.failures.pop(":first", None)
        self.add(email, name, password, role="owner", by="the first account")
        return self.sign_in(email, password)

    def sign_in(self, email: str, password: str) -> tuple[str, str]:
        """(session, "") or ("", why). Five wrong passwords in 10 minutes pause that email."""
        email = str(email or "").strip().lower()
        now = time.time()
        recent = [t for t in self.failures.get(email, []) if now - t < 600]
        if len(recent) >= 5:
            return "", "Too many tries. Wait 10 minutes and try again."
        p = self.people.get(email)
        if not _matches(p, password):
            self.failures[email] = recent + [now]
            return "", "That email and password don't match."
        may, why = self.access(p)
        if not may:
            return "", why
        self.failures.pop(email, None)
        if int(p.get("n") or 2**14) < COST:
            p.update(_new_hash(str(password)))  # an older, cheaper hash: made stronger now the password is known
        token = secrets.token_urlsafe(32)
        self.sessions[token] = {"email": email, "until": now + SESSION_SECONDS, "at": now}
        p["last"] = now
        self.save()
        return token, ""

    def who(self, token: str) -> dict | None:
        """The signed-in person as the site controller checks them, or None. Read
        afresh each time, so a change of role or a switched-off account counts at once."""
        s = self.sessions.get(token or "")
        p = self.people.get(s["email"]) if s else None
        if not s or s["until"] < time.time() or not p or not self.access(p)[0]:
            self.sessions.pop(token or "", None)
            return None
        return {"email": s["email"], "name": p["name"], "role": p["role"], "role_label": ROLES[p["role"]]["label"],
                "rights": self.rights_of(p["role"]), "scope": list(p.get("scope") or []), "phone": p.get("phone", ""),
                "contractor": p["role"] == "contractor", "must_change": bool(p.get("must_change")), "theme": p.get("theme", "system"), "nav": p.get("nav", "open"), "seen": p.get("seen", ""),
                "start": p.get("start", "flats"), "text_size": p.get("text_size", "normal"), "texts": p.get("texts", True),
                "mobile": p.get("mobile", ""), "picture": p.get("picture", 0), "picture_key": picture_key(s["email"]),
                "added": p.get("added", 0), "password_at": p.get("password_at", 0), "since": s.get("at", 0)}

    def sign_out(self, token: str) -> None:
        self.sessions.pop(token or "", None)
