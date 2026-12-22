"""Move-out inspections (the owner, 22 December 2026, mock-up approved: docs/ui-kit/move-out-inspection-*.html).

When a tenancy ends, its move-out job is where the flat is inspected: room by room (the building's
checklist, `inspections.items`), each Good or Needs work with a note and photos; beside it what the
building reads by itself from the flat's devices (the tenancy's electricity and water, leaks, damp
days, devices answering); jobs raised for whatever needs work (with its photos); a sign-off; and a
report as a PDF for the deposit. Kept two years after it's signed off, its photos with it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

STATUSES = ("todo", "good", "work")
KEEP_SIGNED_DAYS = 2 * 365


class Inspections:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / "inspections.json"
        self.clock = clock
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.items: list[dict] = data.get("items", [])
        self.seq = int(data.get("seq", 0))

    def save(self) -> None:
        cut = self.clock() - KEEP_SIGNED_DAYS * 86400
        self.items = [i for i in self.items if not (i.get("signed") and i["signed"]["at"] < cut)]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self.items, "seq": self.seq}))
        tmp.replace(self.path)

    def get(self, iid: str) -> dict | None:
        return next((i for i in self.items if i["id"] == iid), None)

    def for_job(self, jid: str) -> dict | None:
        return next((i for i in self.items if i.get("job") == jid), None)

    def start(self, job: dict, tenancy: dict | None, checklist: list[str], by: str) -> dict:
        """The inspection of a move-out job's flat (one per job: opening it again finds the same one)."""
        found = self.for_job(job["id"])
        if found:
            return found
        self.seq += 1
        ins = {"id": f"INS-{self.seq:04d}", "job": job["id"], "flat": job["flat"],
               "tenancy": {k: tenancy[k] for k in ("id", "ref", "start", "end")} if tenancy else None,
               "started_by": by, "started_at": self.clock(),
               "items": [{"id": n + 1, "name": name, "status": "todo", "note": "", "photos": 0} for n, name in enumerate(checklist)],
               "readings": None, "raised": [], "signed": None}
        self.items.append(ins)
        self.save()
        return ins

    def item(self, ins: dict, item_id) -> dict | None:
        return next((x for x in ins["items"] if str(x["id"]) == str(item_id)), None)

    def set_item(self, ins: dict, item_id, status: str | None, note: str | None) -> str:
        """'' or why not."""
        if ins.get("signed"):
            return "It's signed off. Undo the sign-off to change it."
        it = self.item(ins, item_id)
        if not it:
            return "That isn't on the checklist."
        if status is not None:
            if status not in STATUSES:
                return "Choose Good or Needs work."
            it["status"] = status
        if note is not None:
            it["note"] = " ".join(str(note).split())[:300]
        self.save()
        return ""

    def counts(self, ins: dict) -> dict:
        st = [x["status"] for x in ins["items"]]
        return {"checked": sum(1 for s in st if s != "todo"), "total": len(st), "work": st.count("work"),
                "unraised": sum(1 for x in ins["items"] if x["status"] == "work" and not x.get("job"))}

    def sign(self, ins: dict, by: str) -> str:
        c = self.counts(ins)
        if c["checked"] < c["total"]:
            return f"Check every item first ({c['total'] - c['checked']} still to do)."
        ins["signed"] = {"by": by, "at": self.clock()}
        self.save()
        return ""

    def unsign(self, ins: dict) -> None:
        ins["signed"] = None
        self.save()


def report_pdf(ins: dict, building: str, tz: str, photos) -> bytes:
    """The inspection as a PDF: `photos(key, n)` gives each photo's JPEG bytes (or None)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from .pdf import Doc

    when = lambda t: datetime.fromtimestamp(t, ZoneInfo(tz)).strftime("%-d %B %Y, %H:%M")  # noqa: E731
    d = Doc()
    d.text("Luxeia · Move-out inspection", 9, grey=True)
    d.text(f"Flat {ins['flat']}", 22, True, 2)
    t = ins.get("tenancy") or {}
    d.text(f"{building}" + (f" · tenancy {t.get('ref')}, {t.get('start')} to {t.get('end')}" if t else ""), 10.5, grey=True)
    d.text(f"Started by {ins['started_by']}, {when(ins['started_at'])}." +
           (f" Signed off by {ins['signed']['by']}, {when(ins['signed']['at'])}." if ins.get("signed") else " Not signed off yet."), 10.5, grey=True, gap=10)
    r = ins.get("readings") or {}
    if r:
        d.text("Read by the building itself, from the flat's devices", 13, True)
        for label, key in (("Electricity, the tenancy", "electricity"), ("Water, the tenancy", "water"), ("Leaks", "leaks"),
                           ("Damp days", "damp_days"), ("Devices", "devices")):
            if r.get(key) not in (None, ""):
                d.row(label, str(r[key]))
        d.rule()
    d.text("Room by room", 13, True)
    words = {"good": "Good", "work": "Needs work", "todo": "Not checked"}
    for it in ins["items"]:
        d.text(f"{it['name']}: {words[it['status']]}" + (f" (job {it['job']})" if it.get("job") else ""), 11, True, 1)
        if it.get("note"):
            d.text(it["note"], 10.5, gap=2)
        pics = [p for p in (photos(f"{ins['id']}-{it['id']}", n) for n in range(1, it.get("photos", 0) + 1)) if p]
        if pics:
            d.photos(pics)
        d.rule()
    d.text("Ticked items and photos make this report. It's kept with the tenancy for two years after it's signed off.", 9, grey=True)
    return d.bytes()
