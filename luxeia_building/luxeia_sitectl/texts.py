"""Text alerts for facilities (the owner, 22 December 2026, mock-up approved: docs/ui-kit/text-alerts-*.html;
docs/alarms.md › Text alerts).

Managers choose who gets a text for what (urgent water, other urgent, needs a look) and the order urgent
alerts go round: the 1st at once, the next after `step` minutes with no reply, and so on; the escalation
rules (Luxeia emailed, acting by itself) carry on as before. Each person's mobile is on their Staff page.
Texts go through Luxeia's update server (Twilio's keys are only there), each once; a reply of ON IT comes
back through it and tells everyone, as "I'm on it" does in the app.

While texts are on and going, they take the place of the Home Assistant app's notifications; when one
can't be sent, the app's notifications go again, and Luxeia is emailed once that texts aren't going.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("luxeia.texts")

KINDS = ("water", "urgent", "look")
WATER = {"leak", "leak_no_valve", "water_running", "flood_quiet", "flood_unplugged", "valve_offline", "leak_guard", "frost"}
DEFAULTS = {"on": False, "people": {}, "step": 10, "look_from": 8, "look_to": 20}
PENCE = 4  # about what a UK text costs through Twilio, for the month's figure


def mobile(raw) -> str:
    """A mobile as typed, in the form Twilio takes ('' if it isn't one); the update server checks again."""
    n = re.sub(r"[\s()-]", "", str(raw or ""))
    if re.fullmatch(r"07\d{9}", n):
        n = "+44" + n[1:]
    elif re.fullmatch(r"447\d{9}", n):
        n = "+" + n
    elif n.startswith("00"):
        n = "+" + n[2:]
    return n if re.fullmatch(r"\+[1-9]\d{7,14}", n) else ""


def kind_of(alert: dict) -> str:
    if alert.get("level") == "red":
        return "water" if alert.get("id") in WATER else "urgent"
    return "look"


class Texts:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / "texts.json"
        self.clock = clock
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.config = {**DEFAULTS, **(data.get("config") or {})}
        self.sent: dict[str, float] = data.get("sent", {})      # text key -> when
        self.texted: dict[str, list] = data.get("texted", {})   # mobile -> [[alert key, when], …] (for ON IT)
        self.month: dict[str, int] = data.get("month", {})      # "2026-12" -> texts sent
        self.failing = ""     # why the last text couldn't go ('' when they're going)
        self.told_luxeia: set[str] = set()
        self.available = True  # the update server can send texts

    def save(self) -> None:
        cut = self.clock() - 3 * 86400
        self.sent = {k: v for k, v in self.sent.items() if v >= cut}
        self.texted = {m: [x for x in v if x[1] >= cut][-20:] for m, v in self.texted.items() if any(x[1] >= cut for x in v)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"config": self.config, "sent": self.sent, "texted": self.texted, "month": self.month}))
        tmp.replace(self.path)

    @property
    def active(self) -> bool:
        """Texts take the place of the app's notifications: on, and going."""
        return bool(self.config["on"]) and not self.failing and self.available

    def set_config(self, data: dict, staff_emails: set[str]) -> str:
        c = dict(self.config)
        if "on" in data:
            c["on"] = bool(data["on"])
        for k, lo, hi in (("step", 1, 120), ("look_from", 0, 23), ("look_to", 1, 24)):
            if k in data:
                try:
                    v = int(data[k])
                except (TypeError, ValueError):
                    return "Use whole numbers for the times."
                if not lo <= v <= hi:
                    return "Use a time between the limits."
                c[k] = v
        if "people" in data:
            people = {}
            orders = []
            for email, p in (data.get("people") or {}).items():
                if email not in staff_emails or not isinstance(p, dict):
                    continue
                order = int(p.get("order") or 0)
                if order:
                    orders.append(order)
                people[email] = {k: bool(p.get(k)) for k in KINDS} | {"order": max(0, min(order, 20))}
            if len(orders) != len(set(orders)):
                return "Give each person in the escalation a different place (1st, 2nd, …)."
            c["people"] = people
        self.config = c
        self.save()
        return ""

    def view(self, staff: list[dict]) -> dict:
        month = datetime.fromtimestamp(self.clock()).strftime("%Y-%m")
        n = self.month.get(month, 0)
        return {**self.config, "failing": self.failing, "available": self.available, "month": n, "pence": n * PENCE,
                "staff": [{"email": p["email"], "name": p["name"], "role_label": p["role_label"], "mobile": p.get("mobile", "")}
                          for p in staff if p.get("status", "active") == "active"]}

    def _in_hours(self, tz: str) -> bool:
        h = datetime.fromtimestamp(self.clock(), ZoneInfo(tz)).hour
        a, b = self.config["look_from"], self.config["look_to"]
        return a <= h < b if a < b else h >= a or h < b

    def due(self, notifier, mobiles: dict[str, str], tz: str) -> list[dict]:
        """The texts to send now: {"key", "to", "email", "alert_key", "alert"}. `mobiles`: email -> mobile."""
        if not self.config["on"]:
            return []
        now = self.clock()
        out = []
        people = {e: p for e, p in self.config["people"].items() if mobiles.get(e)}
        for key, st in notifier.active.items():
            a = st["alert"]
            if st.get("on_it") or a.get("quiet"):
                continue
            kind = kind_of(a)
            if kind == "look" and not self._in_hours(tz):
                continue
            wants = {e: p for e, p in people.items() if p.get(kind)}
            if not wants:
                continue
            age = now - st.get("raised", st["since"])
            chain = sorted((p["order"], e) for e, p in wants.items() if p["order"])
            for e, p in wants.items():
                if kind == "look" or not p["order"]:
                    due = True  # at once
                else:
                    place = [x[1] for x in chain].index(e)
                    due = age >= place * self.config["step"] * 60
                tkey = f"{key}:{int(st['since'])}:{e}"
                if due and tkey not in self.sent:
                    out.append({"key": tkey, "to": mobiles[e], "email": e, "alert_key": key, "alert": a})
        return out

    def mark_sent(self, text: dict) -> None:
        now = self.clock()
        self.sent[text["key"]] = now
        self.texted.setdefault(text["to"], []).append([text["alert_key"], now])
        month = datetime.fromtimestamp(now).strftime("%Y-%m")
        self.month[month] = self.month.get(month, 0) + 1
        self.month = dict(sorted(self.month.items())[-13:])
        self.save()

    def latest_for(self, number: str, open_keys: set[str]) -> str:
        """The alert an ON IT from this number is about: the latest texted to it that's still open."""
        for key, _ in reversed(self.texted.get(mobile(number), [])):
            if key in open_keys:
                return key
        return ""


def words(alert: dict, building: str, app_url: str) -> str:
    """The text: what and where, plain, with how to say you're on it."""
    from .notify import title_of

    title = title_of(alert)
    if not alert.get("flat") and alert.get("floor") and "floor" not in title.lower():
        title = f"Floor {alert['floor']}: {title}"
    link = f" Open: {app_url.rstrip('/')}/#/flat/{alert['flat']}" if app_url and alert.get("flat") else ""
    do = f" {alert['do']}" if alert.get("do") else ""
    return f"Luxeia · {building}: {title}.{do} Reply ON IT if you're dealing with it.{link}"[:320]
