"""Tenancies: the single source of truth for who may use a flat and whether
it's occupied (docs/site-bus.md › Tenancies). Pure."""

from __future__ import annotations

import csv
import io
import re
import secrets
from datetime import date, timedelta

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
    # The tenant's first name, for the screen's move-in welcome ("Hello Aisha"): required (the owner,
    # 22 December 2026: the welcome hasn't the same impact without it), except on a tenancy long over,
    # whose name was forgotten with its email
    first = " ".join(str(t.get("first_name") or "").split())
    if not first and (date.today() - end).days <= KEEP_EMAIL_DAYS:
        return None, "Give the tenant's first name: their screen welcomes them by it."
    if len(first) > 30:
        return None, "A first name is at most 30 letters."
    if first and not re.fullmatch(r"[^\W\d_][\w' .-]*", first):
        return None, "A first name has letters only."
    for o in others:
        if o.get("id") == t.get("id") or o["flat"] != flat:
            continue
        if date.fromisoformat(o["start"]) <= end and start <= date.fromisoformat(o["end"]):
            return None, f"Flat {flat} already has a tenancy then ({o['ref']}, {o['start']} to {o['end']})."
    return {"id": t.get("id") or secrets.token_hex(6), "flat": flat, "ref": ref,
            "start": start.isoformat(), "end": end.isoformat(), "email": email, "first_name": first}, ""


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
        if (t.get("email") or t.get("first_name")) and (today - date.fromisoformat(t["end"])).days > KEEP_EMAIL_DAYS:
            t["email"] = ""
            t["first_name"] = ""
            changed = True
    return changed


# --- importing from a spreadsheet (docs/tenancies.md › Importing) -------------------
HEADINGS = {
    "flat": ("flat", "flat number", "unit", "room", "flat no", "flat no."),
    "ref": ("ref", "reference", "tenancy", "tenancy ref", "tenancy reference", "booking", "booking ref", "contract"),
    "start": ("start", "start date", "from", "move in", "move-in", "check in", "check-in"),
    "end": ("end", "end date", "to", "until", "move out", "move-out", "check out", "check-out"),
    "email": ("email", "e-mail", "email address", "tenant email"),
    "first_name": ("first name", "forename", "given name", "first"),
}
MAX_ROWS = 2000


def parse_date(value: str) -> str:
    """2027-01-29, 29/01/2027, 29/1/27 or 29-01-2027 (UK order) → 2027-01-29; '' if it isn't a date."""
    v = str(value or "").strip()
    try:
        return date.fromisoformat(v[:10]).isoformat()
    except ValueError:
        pass
    m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})$", v)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        y += 2000 if y < 100 else 0
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return ""
    return ""


def read_sheet(text: str) -> tuple[list[dict], str]:
    """A spreadsheet saved as CSV → rows {line, flat, ref, start, end, email}, or why it can't be read."""
    text = (text or "").lstrip("\ufeff")
    if not text.strip():
        return [], "The file is empty."
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    head = [" ".join(h.strip().lower().split()) for h in rows[0]] if rows else []
    cols = {}
    for field, names in HEADINGS.items():
        for i, h in enumerate(head):
            if h in names and field not in cols:
                cols[field] = i
    missing = [f for f in ("flat", "ref", "start", "end") if f not in cols]
    if missing:
        return [], ("The first row needs the columns Flat, Reference, Start, End and First name (and Email if you have them). "
                    f"Missing: {', '.join(m.capitalize() if m != 'ref' else 'Reference' for m in missing)}.")
    out = []
    for n, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue
        get = lambda f: r[cols[f]].strip() if f in cols and cols[f] < len(r) else ""
        out.append({"line": n, "flat": get("flat"), "ref": get("ref"), "start_text": get("start"), "end_text": get("end"),
                    "start": parse_date(get("start")), "end": parse_date(get("end")), "email": get("email"),
                    "first_name": get("first_name")})
        if len(out) > MAX_ROWS:
            return [], f"That's more than {MAX_ROWS} tenancies: split the file."
    if not out:
        return [], "There are no tenancies under the first row."
    return out, ""


def check_import(rows: list[dict], flats: set[str], existing: list[dict]) -> list[dict]:
    """Each row: will be added, already here (same reference and flat), or why not. Rows are
    checked against the tenancies already here and against each other."""
    taken = list(existing)
    out = []
    for r in rows:
        flat = r["flat"]
        if flat not in flats and flat.lstrip("0") in flats:
            flat = flat.lstrip("0")
        row = {k: r.get(k, "") for k in ("line", "ref", "start", "end", "email", "first_name")} | {"flat": flat}
        same = next((t for t in existing if t["ref"] == r["ref"] and t["flat"] == flat and t["start"] == r["start"] and t["end"] == r["end"]), None)
        if same:
            out.append({**row, "result": "here", "why": "Already here."})
            continue
        if r["start_text"] and not r["start"] or r["end_text"] and not r["end"]:
            out.append({**row, "result": "problem", "why": "The dates aren't readable: use 29/01/2027 or 2027-01-29."})
            continue
        clean, error = check(row, flats, taken)
        if error:
            out.append({**row, "result": "problem", "why": error})
            continue
        taken.append(clean)
        out.append({**clean, "line": r["line"], "result": "add", "why": ""})
    return out


# --- moving out (docs/tenancies.md › Moving out) ----------------------------------
def move_out(tenancies: list[dict], flat: str, on: date) -> tuple[str, dict | None, str]:
    """The flat is empty from `on`: its tenancy then ends the day before (or goes, if it
    starts that day). (what: "ended"|"removed", the tenancy, why not)."""
    t = next((x for x in tenancies if x["flat"] == flat and date.fromisoformat(x["start"]) <= on <= date.fromisoformat(x["end"])), None)
    if not t:
        return "", None, f"Flat {flat} has no tenancy on that day."
    if date.fromisoformat(t["start"]) >= on:
        return "removed", t, ""
    return "ended", t, ""
