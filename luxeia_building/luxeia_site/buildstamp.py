"""A short fingerprint of an app's own files, and the add-on's version, stamped into its page.

Every app shows its version and build (the owner, 23 December 2026: "so I can track what is being
loaded"), and a page whose build isn't the one its controller now serves says so or reloads."""

import hashlib
import os
from pathlib import Path


def fingerprint(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(Path(folder).rglob("*")):
        if p.is_file() and "tests" not in p.relative_to(folder).parts:
            h.update(str(p.relative_to(folder)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


def version() -> str:
    return os.environ.get("LUXEIA_VERSION", "") or "development"


def stamp(html: str, build: str) -> str:
    """The page with its build and version in two <meta> lines (read by the app's script)."""
    meta = f'<meta charset="utf-8">\n  <meta name="luxeia-build" content="{build}">\n  <meta name="luxeia-version" content="{version()}">'
    return html.replace('<meta charset="utf-8">', meta, 1)
