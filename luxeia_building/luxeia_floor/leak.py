"""Leak protection, layer 3 (docs/leak-protection.md). Pure state machine:
`step(state, event, now)` returns the new state, the actions to take and,
for a refused command, why.

State: {"latched": bool, "reason": "sensor"|"valve"|"", "since": float,
        "closed_by_facilities": bool, "expect": "open"|"closed"|"",
        "attempts": int, "last_attempt": float}

Events: {"type": "moisture", "wet": bool}
        {"type": "valve", "state": "open"|"closed"|"opening"|"closing"|"unavailable"}
        {"type": "reopen", "by": "…"}   facilities only (policy.py checks)
        {"type": "close", "by": "…"}    facilities only
        {"type": "tick"}

Actions: ("close_valve",), ("open_valve",), ("reset_guard",),
         ("audit", "text"), ("alert", "leak"|"water_off")
"""

from __future__ import annotations

RETRY_SECONDS = 10
FAST_TRIES = 30
SLOW_RETRY_SECONDS = 300


def new_state() -> dict:
    return {"latched": False, "reason": "", "since": 0.0, "closed_by_facilities": False,
            "expect": "", "attempts": 0, "last_attempt": 0.0, "wet": False, "valve": ""}


def wants_closed(s: dict) -> bool:
    return s["latched"] or s["closed_by_facilities"]


def step(state: dict, event: dict, now: float) -> tuple[dict, list, str]:
    s = {**new_state(), **state}
    actions: list = []
    kind = event["type"]

    def close(why: str | None = None):
        s["expect"] = "closed"
        s["attempts"] += 1
        s["last_attempt"] = now
        actions.append(("close_valve",))
        if why:
            actions.append(("audit", why))

    if kind == "moisture":
        was = s["wet"]
        s["wet"] = bool(event["wet"])
        if s["wet"] and not s["latched"]:
            s.update(latched=True, reason="sensor", since=now, attempts=0)
            close("Leak detected under the shower: turning the water off")
        elif s["wet"] and s["valve"] != "closed":
            close()
        elif not s["wet"] and was:
            actions.append(("audit", "The leak sensor is dry again; the water stays off until building management turn it back on"))

    elif kind == "valve":
        prev = s["valve"]
        s["valve"] = event["state"]
        if event["state"] == "closed" and prev != "closed":
            if not wants_closed(s) and s["expect"] != "closed":
                s.update(latched=True, reason="valve", since=now, attempts=0)
                actions.append(("audit", "The water valve closed without being asked (its own protection, the flat's leak guard, or by hand): treating it as a leak"))
            s["expect"] = "closed"
            s["attempts"] = 0
        elif event["state"] == "open" and prev not in ("open", "") and s["expect"] != "open":
            if s["wet"]:
                close("The water was turned back on at the valve while the sensor still detects water: turning it off again")
            elif wants_closed(s):
                s.update(latched=False, reason="", closed_by_facilities=False, expect="open", attempts=0)
                actions.append(("reset_guard",))
                actions.append(("audit", "The water was turned back on at the valve"))
        elif event["state"] == "open":
            s["expect"] = "open" if not wants_closed(s) else s["expect"]

    elif kind == "reopen":
        if s["wet"]:
            return state, [], "The sensor under the shower still detects water. Dry it first."
        if not wants_closed(s) and s["valve"] == "open":
            return state, [], "The water is already on."
        s.update(latched=False, reason="", closed_by_facilities=False, expect="open", attempts=0)
        actions += [("open_valve",), ("reset_guard",), ("audit", f"Water turned back on by {event.get('by') or 'building management'}")]

    elif kind == "close":
        s["closed_by_facilities"] = True
        s["attempts"] = 0
        close(f"Water turned off by {event.get('by') or 'building management'}")

    elif kind == "tick":
        if wants_closed(s) and s["valve"] != "closed":
            wait = RETRY_SECONDS if s["attempts"] < FAST_TRIES else SLOW_RETRY_SECONDS
            if now - s["last_attempt"] >= wait:
                close()
                if s["attempts"] == FAST_TRIES:
                    actions.append(("audit", "The water valve hasn't confirmed it's closed after 5 minutes; still trying every 5 minutes"))

    return s, actions, ""


def alert(s: dict) -> str:
    """'leak', 'water_off' or ''."""
    s = {**new_state(), **s}
    if s["latched"] or s["wet"]:
        return "leak"
    if s["closed_by_facilities"] or s["valve"] == "closed":
        return "water_off"
    return ""
