"""Tenancies: the single source of truth for who may use a flat and whether
it's occupied (docs/site-bus.md › Tenancies). Pure."""

from __future__ import annotations

import re
import secrets
from datetime import date

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
KEEP_EMAIL_DAYS = 30  # a tenant's email is deleted this long after their tenancy ends


def check(t: dict, flats: set[str], others: list[dict]) -> tuple[dict | None, str]:
    """A tenancy as entered, cleaned, or why it can't be saved (plain words)."""
    flat = str(t.get("flat") or "").strip()
    if flat not in flats:
        return None, "Choose a flat in this building."
    ref = str(t.get("ref") or "").strip()[:60]
    if not ref:
        return None, "Give the tenancy's reference (Incresco's, not the tenant's name)."
    try:
        start = date.fromisoformat(str(t.get("start")))
        end = date.fromisoformat(str(t.get("end")))
    except ValueError:
        return None, "Give the start and end dates."
    if end < start:
        return None, "The tenancy ends before it starts."
    email = str(t.get("email") or "").strip()[:120]
    if email and not EMAIL.match(email):
        return None, "That email address doesn't look right."
    for o in others:
        if o.get("id") == t.get("id") or o["flat"] != flat:
            continue
        if date.fromisoformat(o["start"]) <= end and start <= date.fromisoformat(o["end"]):
            return None, f"Flat {flat} already has a tenancy then ({o['ref']}, {o['start']} to {o['end']})."
    return {"id": t.get("id") or secrets.token_hex(6), "flat": flat, "ref": ref,
            "start": start.isoformat(), "end": end.isoformat(), "email": email}, ""


def occupancy(tenancies: list[dict], flats: set[str], today: date) -> dict[str, bool]:
    """Each flat: occupied if a tenancy covers today."""
    occ = {f: False for f in flats}
    for t in tenancies:
        if t["flat"] in occ and date.fromisoformat(t["start"]) <= today <= date.fromisoformat(t["end"]):
            occ[t["flat"]] = True
    return occ


def forget_old_emails(tenancies: list[dict], today: date) -> bool:
    """Deletes tenants' emails 30 days after their tenancy ends. True if any went."""
    changed = False
    for t in tenancies:
        if t.get("email") and (today - date.fromisoformat(t["end"])).days > KEEP_EMAIL_DAYS:
            t["email"] = ""
            changed = True
    return changed
