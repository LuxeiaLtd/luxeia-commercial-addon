"""Alerts on students' phones, even with the app closed (the owner, 22 December 2026): standard web
push (RFC 8030), each message encrypted to the phone's own key (RFC 8291, aes128gcm) and signed with
this building's own key (VAPID, RFC 8292), so no outside service holds anything of ours.

A phone's subscription belongs to its signed-in session (kept here by the session's hash): it's sent
alerts only while that session is still signed in on a current tenancy, so signing out, facilities
signing every phone out, or the tenancy ending all stop them with nothing else to tidy. What a tenant
chose (messages, news on their reports; a leak or the water off always) is kept with it. Nothing
identifying the phone is kept beyond the push service's own address for it.

Only the big push services are ever sent to (PUSH_HOSTS): the address comes from the phone, so it must
never send the building's controller anywhere else.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("luxeia.push")

# The push services phones use: Google's (Android, Chrome, Edge), Apple's (iPhone, Safari), Mozilla's
PUSH_HOSTS = ("fcm.googleapis.com", ".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
PHONES_PER_TENANCY = 5
CONTACT = "https://luxeia.co.uk"


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    s = str(s or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    import hashlib
    import hmac

    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(plaintext: bytes, ua_public: bytes, auth: bytes, as_private=None, salt: bytes | None = None) -> bytes:
    """RFC 8291: the message for one phone, readable only with its private key. One record."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    as_private = as_private or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_public = as_private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = as_private.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_public)]) + as_public + body


def decrypt(data: bytes, ua_private, auth: bytes) -> bytes:
    """The phone's side (for the tests and the replica's pretend push service)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, idlen = data[:16], data[20]
    as_public = data[21:21 + idlen]
    ua_public = ua_private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = ua_private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    out = AESGCM(cek).decrypt(nonce, data[21 + idlen:], None)
    return out[:out.rindex(b"\x02")]


def allowed(endpoint: str) -> bool:
    """Only the push services phones really use (and, for the tests, LUXEIA_PUSH_TEST_HOSTS)."""
    try:
        u = urlsplit(endpoint)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    test = {h.strip().lower() for h in os.environ.get("LUXEIA_PUSH_TEST_HOSTS", "").split(",") if h.strip()}
    if test and u.netloc.lower() in test and u.scheme in ("http", "https"):
        return True
    if u.scheme != "https" or u.port not in (None, 443) or u.username or u.password:
        return False
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


class Push:
    def __init__(self, folder: Path, clock=time.time):
        self.folder = Path(folder)
        self.path = self.folder / "push.json"
        self.clock = clock
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.subs: list[dict] = data.get("subs", [])
        self.sent: dict[str, float] = data.get("sent", {})   # what's been pushed (an alert's key), so once only
        self.stages: dict[str, str] = data.get("stages", {})  # each tenant's report's stage, last pushed
        self._key = None
        self.sending = 0  # pushes on their way (the tests wait on it)

    # --- the building's own signing key (VAPID) ---------------------------------------------
    def key(self):
        if self._key is None:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ec

            p = self.folder / "push-key.pem"
            if p.exists():
                self._key = serialization.load_pem_private_key(p.read_bytes(), None)
            else:
                self._key = ec.generate_private_key(ec.SECP256R1())
                self.folder.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".tmp")
                tmp.write_bytes(self._key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
                os.chmod(tmp, 0o600)
                tmp.replace(p)
        return self._key

    def public_key(self) -> str:
        from cryptography.hazmat.primitives import serialization

        return b64u(self.key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def _vapid(self, endpoint: str) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

        u = urlsplit(endpoint)
        head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        claims = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(self.clock()) + 12 * 3600, "sub": CONTACT},
                                 separators=(",", ":")).encode())
        r, s = decode_dss_signature(self.key().sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={head}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.public_key()}"

    # --- phones ------------------------------------------------------------------------------
    def _save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        cut = self.clock() - 90 * 86400
        self.sent = {k: v for k, v in self.sent.items() if v > cut}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"subs": self.subs, "sent": self.sent, "stages": self.stages}))
        tmp.replace(self.path)

    def subscribe(self, session: str, tenancy: str, flat: str, sub: dict, prefs: dict) -> str:
        """'' or why not. A phone's subscription (as the browser's PushManager gives it), for this session."""
        endpoint = str(sub.get("endpoint") or "")[:800]
        keys = sub.get("keys") or {}
        try:
            p256dh, auth = unb64u(keys.get("p256dh")), unb64u(keys.get("auth"))
        except (ValueError, TypeError):
            return "That phone's alert details can't be read."
        if not allowed(endpoint):
            return "That phone's alerts can't be sent from here."
        if len(p256dh) != 65 or p256dh[0] != 4 or len(auth) != 16:
            return "That phone's alert details can't be read."
        self.subs = [s for s in self.subs if s["session"] != session and s["endpoint"] != endpoint]
        mine = [s for s in self.subs if s["tenancy"] == tenancy]
        if len(mine) >= PHONES_PER_TENANCY:
            self.subs.remove(min(mine, key=lambda s: s["made"]))
        self.subs.append({"id": secrets.token_hex(6), "session": session, "tenancy": tenancy, "flat": flat, "endpoint": endpoint,
                          "p256dh": b64u(p256dh), "auth": b64u(auth), "prefs": self.clean_prefs(prefs), "made": self.clock()})
        self._save()
        return ""

    @staticmethod
    def clean_prefs(prefs: dict | None) -> dict:
        p = prefs or {}
        return {"messages": p.get("messages") is not False, "reports": p.get("reports") is not False, "air": p.get("air") is True}

    def mine(self, session: str) -> dict | None:
        return next((s for s in self.subs if s["session"] == session), None)

    def set_prefs(self, session: str, prefs: dict) -> bool:
        s = self.mine(session)
        if not s:
            return False
        s["prefs"] = self.clean_prefs(prefs)
        self._save()
        return True

    def forget(self, session: str) -> None:
        n = len(self.subs)
        self.subs = [s for s in self.subs if s["session"] != session]
        if len(self.subs) != n:
            self._save()

    def phones(self, flat: str, sessions: dict, current: set[str], kind: str) -> list[dict]:
        """The flat's phones to tell: signed in now, on a current tenancy, and wanting this kind."""
        out = []
        for s in self.subs:
            ses = sessions.get(s["session"])
            if s["flat"] != flat or not ses or ses.get("tenancy") != s["tenancy"] or s["tenancy"] not in current:
                continue
            if kind in ("messages", "reports", "air") and not s["prefs"].get(kind, kind != "air"):
                continue
            out.append(s)
        return out

    def tidy(self, sessions: dict) -> None:
        n = len(self.subs)
        self.subs = [s for s in self.subs if s["session"] in sessions]
        if len(self.subs) != n:
            self._save()

    def once(self, key: str) -> bool:
        """True the first time only (an alert pushed once per time it happens, across restarts)."""
        if key in self.sent:
            return False
        self.sent[key] = self.clock()
        self._save()
        return True

    # --- sending ------------------------------------------------------------------------------
    async def send(self, http, subs: list[dict], payload: dict, urgent: bool = False) -> int:
        """Sends to each phone; one the push service says is gone (404, 410) is forgotten. How many went."""
        went, gone = 0, set()
        body = json.dumps(payload, separators=(",", ":")).encode()
        for s in subs:
            if not allowed(s["endpoint"]):
                gone.add(s["id"])
                continue
            self.sending += 1
            try:
                data = encrypt(body, unb64u(s["p256dh"]), unb64u(s["auth"]))
                headers = {"Authorization": self._vapid(s["endpoint"]), "Content-Encoding": "aes128gcm",
                           "Content-Type": "application/octet-stream", "TTL": str(12 * 3600 if urgent else 24 * 3600),
                           "Urgency": "high" if urgent else "normal", "Topic": str(payload.get("tag") or "")[:32].replace(":", "-") or "luxeia"}
                async with http.post(s["endpoint"], data=data, headers=headers, allow_redirects=False) as r:
                    if r.status in (404, 410):
                        gone.add(s["id"])
                    elif r.status < 300:
                        went += 1
                    else:
                        log.warning("a phone's push service answered %s", r.status)
            except Exception as e:  # noqa: BLE001
                log.warning("couldn't reach a phone's push service: %s", type(e).__name__)
            finally:
                self.sending -= 1
        if gone:
            self.subs = [s for s in self.subs if s["id"] not in gone]
            self._save()
        return went
