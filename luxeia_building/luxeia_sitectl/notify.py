"""Phone alerts: which alerts go to whose phones, when, how loudly, and how
often until someone says they're dealing with it. Pure: `step()` returns
what to send; the site controller sends it through Home Assistant's phone
app (phones.py).

Every rule is a setting, changed in the facilities app; DEFAULT_RULES are
only where a new building starts.

A rule: {"send": bool, "phones": ["all"] or [phone ids], "critical": bool
(breaks through silent mode), "delay": minutes it must last first,
"repeat": minutes between reminders until someone's on it (0: once)}
"""

from __future__ import annotations

import copy

ALERT_NAMES = {
    "leak": "Leak (the water's turned off)",
    "water_off": "Water turned off",
    "flood_quiet": "Leak sensor silent",
    "flood_battery": "Leak sensor battery low",
    "flood_unplugged": "Leak sensor probe unplugged",
    "valve_offline": "Water valve not responding",
    "leak_guard": "Leak guard not running",
    "floor_offline": "A floor's controller not answering",
    "tripwire": "A tripwire touched (someone may be looking for a way in)",
    "too_cold": "Flat too cold",
    "too_hot": "Flat too hot",
    "damp": "Flat damp",
    "ventilation_offline": "Ventilation not responding",
    "heating_offline": "Radiator not responding",
    "heater_fault": "A heater reports a fault",
    "presence_void": "Someone in an empty flat",
    "water_running": "Water running with nobody home",
    "frost": "Frost risk in an empty flat",
    "lights_void": "Lights left on in an empty flat",
    "welfare": "Welfare check (no sign of anyone for days)",
    "devices_offline": "Other devices not responding",
    "not_found": "Devices not set up",
    "maintenance_overdue": "Maintenance mode left on past its planned end",
    "screen_sign_in": "Someone trying to sign in to Home Assistant on a flat's screen",
    "screen_blocked": "A flat's screen blocked after wrong sign-ins on it",
    "screen_away": "A flat's screen not connected",
    "loud_night": "Loud during quiet hours (levels only)",
}

DEFAULT_RULES: dict[str, dict] = {
    "leak": {"send": True, "phones": ["all"], "critical": True, "delay": 0, "repeat": 10},
    "floor_offline": {"send": True, "phones": ["all"], "critical": True, "delay": 5, "repeat": 30},
    "tripwire": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "valve_offline": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "flood_quiet": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "flood_unplugged": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "leak_guard": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "presence_void": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "water_running": {"send": True, "phones": ["all"], "critical": True, "delay": 0, "repeat": 15},
    "frost": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "welfare": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    # Someone may have forgotten it: a reminder every two hours until it's ended or extended
    "maintenance_overdue": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 120},
    # Someone at a flat's screen trying Home Assistant passwords: worth a look before it's blocked
    "screen_sign_in": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
    "screen_blocked": {"send": True, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0},
}
OFF = {"send": False, "phones": ["all"], "critical": False, "delay": 0, "repeat": 0}

# If nobody says "I'm on it" (docs/alarms.md): tell more phones after `escalate`
# minutes, tell Luxeia after `luxeia`, and for some alerts act by itself after
# `auto` (0: never). Counted from when the alert was raised.
ESCALATION = ("escalate", "escalate_to", "luxeia", "auto")
NO_ESCALATION = {"escalate": 0, "escalate_to": ["all"], "luxeia": 0, "auto": 0}
DEFAULT_ESCALATION: dict[str, dict] = {
    "leak": {"escalate": 15, "luxeia": 60},
    "floor_offline": {"escalate": 30, "luxeia": 30},
    "water_running": {"escalate": 15, "luxeia": 60, "auto": 30},
    "valve_offline": {"escalate": 30, "luxeia": 120},
    "flood_quiet": {"escalate": 60},
    "flood_unplugged": {"escalate": 30},
    "leak_guard": {"escalate": 30, "luxeia": 120},
    "frost": {"escalate": 60, "luxeia": 240},
    "welfare": {"escalate": 120},
    "lights_void": {"auto": 60},
}
# What an alert can do by itself: the command for its flat, and what it says
AUTO_ACTIONS = {
    "water_running": ({"command": "water.close", "reason": "Water ran with nobody home and nobody responded"}, "turned the water off"),
    "lights_void": ({"command": "lights.all", "on": False}, "switched the lights off"),
}

DEFAULT_OPTIONS = {
    "tell_others_when_on_it": True,  # everyone hears who's dealing with it
    "when_resolved": "tell",         # tell | remove | nothing
    "app_url": "",                   # opening the notification goes here (the facilities app's address)
}


def rules_with_defaults(saved: dict | None) -> dict:
    out = {k: {**copy.deepcopy(DEFAULT_RULES.get(k, OFF)), **copy.deepcopy(NO_ESCALATION), **copy.deepcopy(DEFAULT_ESCALATION.get(k, {}))} for k in ALERT_NAMES}
    for k, v in (saved or {}).items():
        if k in out and isinstance(v, dict):
            out[k].update({f: v[f] for f in ("send", "phones", "critical", "delay", "repeat") + ESCALATION if f in v})
            if k not in AUTO_ACTIONS:
                out[k]["auto"] = 0
    return out


def check_rules(rules: dict) -> tuple[dict, str]:
    clean = {}
    for k, r in rules.items():
        if k not in ALERT_NAMES:
            return {}, f"There's no alert called {k}."
        try:
            delay, repeat = int(r.get("delay", 0)), int(r.get("repeat", 0))
        except (TypeError, ValueError):
            return {}, f"{ALERT_NAMES[k]}: give minutes as a number."
        if not 0 <= delay <= 1440 or not 0 <= repeat <= 1440:
            return {}, f"{ALERT_NAMES[k]}: minutes between 0 and 1440."
        phones = r.get("phones") or ["all"]
        to = r.get("escalate_to") or ["all"]
        if not isinstance(phones, list) or not all(isinstance(p, str) for p in phones) or not isinstance(to, list) or not all(isinstance(p, str) for p in to):
            return {}, f"{ALERT_NAMES[k]}: choose which phones."
        try:
            esc, lux, auto = int(r.get("escalate", 0)), int(r.get("luxeia", 0)), int(r.get("auto", 0))
        except (TypeError, ValueError):
            return {}, f"{ALERT_NAMES[k]}: give minutes as a number."
        if not all(0 <= m <= 10080 for m in (esc, lux, auto)):
            return {}, f"{ALERT_NAMES[k]}: minutes between 0 and a week."
        if auto and k not in AUTO_ACTIONS:
            return {}, f"{ALERT_NAMES[k]} can't act by itself."
        clean[k] = {"send": bool(r.get("send")), "phones": phones, "critical": bool(r.get("critical")), "delay": delay, "repeat": repeat,
                    "escalate": esc, "escalate_to": to, "luxeia": lux, "auto": auto}
    return clean, ""


def key_of(alert: dict) -> str:
    return f"{alert.get('floor', '')}:{alert.get('flat', '')}:{alert['id']}"


def tag_of(alert: dict, since: float) -> str:
    """A tag per alert, per time it happens: the phone replaces its own
    notification rather than piling them up (iPhones doubled up without one)."""
    where = alert.get("flat") or f"floor{alert.get('floor', '')}"
    return f"luxeia-{where}-{alert['id']}-{int(since)}".replace(".", "_")


def title_of(alert: dict) -> str:
    return f"Flat {alert['flat']}: {alert['text']}" if alert.get("flat") else alert["text"]


class Notifier:
    def __init__(self, rules: dict | None = None, options: dict | None = None):
        self.rules = rules_with_defaults(rules)
        self.options = {**DEFAULT_OPTIONS, **(options or {})}
        self.active: dict[str, dict] = {}  # alert key → {"alert", "since", "sent": {phone: at}, "on_it": name|None}
        self.cleared: list[dict] = []  # recent alerts that went away: {"at", "told", "on_it"} (the Alerts page's figure)

    def recipients(self, rule: dict, phones: list[str]) -> list[str]:
        return list(phones) if "all" in rule["phones"] else [p for p in rule["phones"] if p in phones]

    def step(self, alerts: list[dict], phones: list[str], now: float) -> list[dict]:
        """What to send now. Each action: {"phone", "title", "message", "tag",
        "critical", "actions": [...]} or {"phone", "tag", "clear": True}."""
        out: list[dict] = []
        current = {key_of(a): a for a in alerts}
        # Gone: resolved
        for key in list(self.active):
            if key not in current:
                st = self.active.pop(key)
                self.cleared = [*self.cleared[-499:], {"at": now, "told": bool(st["sent"]), "on_it": bool(st["on_it"]),
                                                          "floor": str(st["alert"].get("floor") or "")}]
                if st["sent"] and self.options["when_resolved"] != "nothing":
                    for phone in st["sent"]:
                        if self.options["when_resolved"] == "remove":
                            out.append({"phone": phone, "tag": st["tag"], "clear": True})
                        else:
                            out.append(self._message(phone, st, f"Resolved: {title_of(st['alert'])}", "Nothing more to do.", critical=False, ask=False))
        for key, a in current.items():
            rule = self.rules.get(a["id"], OFF)
            st = self.active.get(key)
            since = a.get("since") or now
            if st is None:
                st = self.active[key] = {"alert": a, "since": since, "tag": tag_of(a, since), "sent": {}, "on_it": None, "raised": now}
            st["alert"] = a
            if a.get("quiet"):
                st["esc_from"] = now  # escalation counts again from when it's no longer snoozed or muted
                continue
            if st["on_it"]:
                continue
            out.extend(self._escalate(key, st, rule, phones, now))
            if not rule["send"]:
                continue
            if now - since < rule["delay"] * 60:
                continue
            for phone in self.recipients(rule, phones):
                last = st["sent"].get(phone)
                if last is None or (rule["repeat"] and now - last >= rule["repeat"] * 60):
                    st["sent"][phone] = now
                    st.setdefault("told", now)
                    out.append(self._message(phone, st, title_of(a), a.get("do", ""), critical=rule["critical"], ask=True,
                                             reminder=last is not None))
        return out

    def _escalate(self, key: str, st: dict, rule: dict, phones: list[str], now: float) -> list[dict]:
        """Nobody has said they're on it: more phones, then Luxeia, then (for some
        alerts) acting by itself, each once, as long as it lasts."""
        out = []
        # From when the alert was raised (a condition that must last a while, like a light left on
        # for an hour, began earlier than that), or from when it stopped being snoozed or muted
        age = now - max(st.get("raised", st["since"]), st.get("esc_from", 0))
        a = st["alert"]
        if rule.get("escalate") and age >= rule["escalate"] * 60 and not st.get("escalated"):
            st["escalated"] = now
            for phone in self.recipients({"phones": rule.get("escalate_to") or ["all"]}, phones):
                st["sent"][phone] = now
                out.append({**self._message(phone, st, f"Nobody is dealing with it: {title_of(a)}", a.get("do", ""), critical=True, ask=True), "escalation": True})
            out.append({"kind": "escalated", "key": key, "alert": a, "minutes": rule["escalate"]})
        if rule.get("luxeia") and age >= rule["luxeia"] * 60 and not st.get("luxeia"):
            st["luxeia"] = now
            out.append({"kind": "luxeia", "key": key, "alert": a, "since": st["since"], "minutes": rule["luxeia"]})
        if rule.get("auto") and a["id"] in AUTO_ACTIONS and a.get("flat") and age >= rule["auto"] * 60 and not st.get("auto"):
            st["auto"] = now
            out.append({"kind": "auto", "key": key, "alert": a, "minutes": rule["auto"]})
        return out

    def _message(self, phone: str, st: dict, title: str, message: str, critical: bool, ask: bool, reminder: bool = False) -> dict:
        m = {"phone": phone, "title": (f"Still not dealt with: {title}" if reminder else title), "message": message,
             "tag": st["tag"], "critical": critical, "actions": []}
        if ask:
            m["actions"] = [{"action": f"LUXEIA_ON_IT|{key_of(st['alert'])}|{phone}", "title": "I'm on it"}]
        return m

    def on_it(self, key: str, who: str, phones: list[str], alert: dict | None = None) -> list[dict]:
        """Someone is dealing with it: reminders stop, and (by default) the
        others are told who. Returns what to send. With the alert, it can be
        claimed before any phone has been told (then no phone needs to be)."""
        st = self.active.get(key)
        if st is None and alert is not None:
            since = alert.get("since") or 0
            st = self.active[key] = {"alert": alert, "since": since, "tag": tag_of(alert, since), "sent": {}, "on_it": None}
        if not st or st["on_it"]:
            return []
        st["on_it"] = who
        if not self.options["tell_others_when_on_it"]:
            return []
        return [self._message(p, st, title_of(st["alert"]), f"{who} is dealing with it.", critical=False, ask=False) for p in st["sent"]]

    def fixed_by_itself(self, since: float, floors: set[str] | None = None) -> dict:
        """Alerts that went away with nobody on them, since a time (the start of today), on the floors
        given (all if None): how many, how many before any phone was told, and the last. Kept since
        the controller started."""
        mine = [c for c in self.cleared if c["at"] >= since and not c["on_it"] and (floors is None or c.get("floor") in floors)]
        return {"count": len(mine), "untold": sum(1 for c in mine if not c["told"]), "last": mine[-1]["at"] if mine else None}

    def plan(self, key: str, alert: dict) -> dict:
        """What has happened and what will, for the Alerts page's "Who's been told": when phones were
        first told, how many, and when more phones, Luxeia and acting by itself come if nobody is on
        it (from when it was raised, or stopped being snoozed or muted). Nothing about which phones."""
        rule = self.rules.get(alert.get("id"), OFF)
        st = self.active.get(key) or {}
        start = max(st.get("raised", st.get("since") or alert.get("since") or 0), st.get("esc_from", 0))
        out = {"send": bool(rule.get("send")), "told": st.get("told"), "phones": len(st.get("sent") or {}),
               "delay": rule.get("delay", 0), "repeat": rule.get("repeat", 0)}
        for f in ("escalate", "luxeia", "auto"):
            mins = rule.get(f) or 0
            if f == "auto" and (alert.get("id") not in AUTO_ACTIONS or not alert.get("flat")):
                mins = 0
            out[f] = start + mins * 60 if mins and start else None
        return out

    def view(self) -> list[dict]:
        return [{"key": k, "on_it": st["on_it"], "sent_to": sorted(st["sent"]), **{f: st.get(f) for f in ("escalated", "luxeia", "auto") if st.get(f)}}
                for k, st in self.active.items()]


def payload(action: dict, app_url: str = "") -> dict:
    """An action as the Home Assistant phone app's notify service data."""
    if action.get("clear"):
        return {"message": "clear_notification", "data": {"tag": action["tag"]}}
    data: dict = {"tag": action["tag"], "group": "luxeia", "actions": action["actions"]}
    if app_url:
        data["url"] = app_url          # iPhone: opening it goes to the facilities app
        data["clickAction"] = app_url  # Android
    if action["critical"]:
        # Breaks through silent mode and Do Not Disturb (both phones' own way)
        data["push"] = {"sound": {"name": "default", "critical": 1, "volume": 1.0}, "interruption-level": "critical"}
        data["ttl"] = 0
        data["priority"] = "high"
        data["channel"] = "Luxeia urgent"
        data["importance"] = "high"
    else:
        data["channel"] = "Luxeia"
    return {"title": action["title"], "message": action["message"], "data": data}
