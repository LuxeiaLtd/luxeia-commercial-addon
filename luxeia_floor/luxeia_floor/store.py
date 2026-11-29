"""The floor controller's own records: each flat's record (`state.json`), the
gateway's key hashes (`keys.json`) and the audit log (`audit.jsonl`)."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from pathlib import Path

AUDIT_MAX_BYTES = 10 * 1024 * 1024
AUDIT_KEEP = 5


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        # A broken file is kept for a person to look at, never silently lost
        path.rename(path.with_name(f"{path.name}.broken-{int(time.time())}"))
        return default


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key(kind: str) -> str:
    """'flat' → lxf_…, 'site' → lxs_…"""
    return {"flat": "lxf_", "site": "lxs_"}[kind] + secrets.token_urlsafe(32)


class Store:
    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.flats: dict[str, dict] = _read(self.folder / "state.json", {}).get("flats", {})
        self.keys: dict[str, dict] = _read(self.folder / "keys.json", {})

    # --- flats ---
    def save(self) -> None:
        _atomic_write(self.folder / "state.json", {"flats": self.flats})

    # --- keys: hash → {"kind": "flat"|"site", "flat": "3.04"} ---
    def add_key(self, kind: str, flat: str = "") -> str:
        key = new_key(kind)
        if kind == "flat":
            # One key per flat: a new one stops the last at once
            self.keys = {h: k for h, k in self.keys.items() if not (k["kind"] == "flat" and k.get("flat") == flat)}
        self.keys[hash_key(key)] = {"kind": kind, "flat": flat, "made": time.time()}
        _atomic_write(self.folder / "keys.json", self.keys)
        return key

    def set_site_key(self, key: str) -> None:
        """The site controller's key, from the add-on's options: replaces any other."""
        if not key.startswith("lxs_") or len(key) < 30:
            raise ValueError("a site key starts lxs_ and is at least 30 characters")
        keys = {h: k for h, k in self.keys.items() if k["kind"] != "site"}
        keys[hash_key(key)] = {"kind": "site", "flat": "", "made": time.time()}
        if keys != self.keys:
            self.keys = keys
            _atomic_write(self.folder / "keys.json", self.keys)

    def remove_flat_key(self, flat: str) -> None:
        self.keys = {h: k for h, k in self.keys.items() if not (k["kind"] == "flat" and k.get("flat") == flat)}
        _atomic_write(self.folder / "keys.json", self.keys)

    def who(self, key: str) -> dict | None:
        if not key or not key.startswith(("lxf_", "lxs_")):
            return None
        return self.keys.get(hash_key(key))

    # --- audit log ---
    def audit(self, flat: str, what: str, by: str = "system", **extra) -> dict:
        entry = {"at": time.time(), "flat": flat, "by": by, "what": what, **extra}
        path = self.folder / "audit.jsonl"
        if path.exists() and path.stat().st_size > AUDIT_MAX_BYTES:
            for i in range(AUDIT_KEEP - 1, 0, -1):
                older = path.with_name(f"audit.{i}.jsonl")
                if older.exists():
                    older.replace(path.with_name(f"audit.{i + 1}.jsonl"))
            path.replace(path.with_name("audit.1.jsonl"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return entry

    def read_audit(self, since: float = 0, flat: str | None = None, limit: int = 500) -> list[dict]:
        path = self.folder / "audit.jsonl"
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("at", 0) > since and (flat is None or e.get("flat") == flat):
                out.append(e)
        return out[-limit:]
