"""The owner's approval for a building's add-on update (docs/releases.md ›
Updating a whole building).

The update server signs it with Luxeia's approval key (the same key the
residential homes trust; its private half only in the server's secret), as
{"product": "building", "building": id, "floor": "0.9.0", "site": "0.7.0",
"seq": n, "issued": …}. Every controller checks it itself against the
public keys it was built with (keys/approval/), so neither a tampered
answer from the internet nor the site controller alone can make a floor
update: only the owner's signature can. `seq` only ever rises, so an old
approval played back is refused.

Ed25519 is checked with openssl (the add-on image has it), else Python's
cryptography library if it's there.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path

KEYS = Path(os.environ.get("LUXEIA_APPROVAL_KEYS", "/opt/luxeia/keys/approval"))


class ApprovalError(Exception):
    pass


def _keys(folder: Path) -> list[Path]:
    return sorted(p for p in Path(folder).glob("*.pem") if p.is_file())


def _verify_openssl(key: Path, message: bytes, sig: bytes) -> bool | None:
    try:
        with tempfile.TemporaryDirectory() as d:
            m, s = Path(d) / "m", Path(d) / "s"
            m.write_bytes(message)
            s.write_bytes(sig)
            r = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(key), "-rawin", "-in", str(m), "-sigfile", str(s)],
                               capture_output=True, timeout=20)
            return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None  # no openssl here


def _verify_python(key: Path, message: bytes, sig: bytes) -> bool | None:
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
    except ImportError:
        return None
    try:
        load_pem_public_key(key.read_bytes()).verify(sig, message)
        return True
    except Exception:
        return False


def signed(manifest: str, sig_b64: str, folder: Path = KEYS) -> bool:
    try:
        sig = base64.b64decode(sig_b64, validate=True)
    except (ValueError, TypeError):
        return False
    keys = _keys(folder)
    if not keys:
        raise ApprovalError(f"no approval keys in {folder}")
    message = manifest.encode()
    for key in keys:
        for check in (_verify_openssl, _verify_python):
            ok = check(key, message, sig)
            if ok is None:
                continue
            if ok:
                return True
            break
    return False


def check(approval: dict | None, building: str, folder: Path = KEYS, last_seq: int = 0) -> dict:
    """The approval's contents, checked; raises ApprovalError (plain words) if it can't be trusted."""
    if not approval or not approval.get("manifest") or not approval.get("sig"):
        raise ApprovalError("no approval")
    if not signed(str(approval["manifest"]), str(approval["sig"]), folder):
        raise ApprovalError("the approval isn't signed by Luxeia's approval key")
    try:
        m = json.loads(approval["manifest"])
    except ValueError as e:
        raise ApprovalError("the approval can't be read") from e
    if m.get("product") != "building":
        raise ApprovalError("the approval isn't for a building")
    if m.get("building") != building:
        raise ApprovalError("the approval is for another building")
    if not isinstance(m.get("seq"), int) or m["seq"] < last_seq:
        raise ApprovalError("the approval is older than one already seen")
    for k in ("floor", "site"):
        if not isinstance(m.get(k), str) or not m[k]:
            raise ApprovalError(f"the approval has no {k} version")
    return m


class Seq:
    """The highest approval number seen, kept in the add-on's folder."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def get(self) -> int:
        try:
            return int(self.path.read_text().strip() or 0)
        except (OSError, ValueError):
            return 0

    def saw(self, seq: int) -> None:
        if seq > self.get():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(f"{seq}\n")
