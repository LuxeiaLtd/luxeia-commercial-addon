"""Who may send which command, and what it changes
(docs/floor-controller.md › Commands). Pure.

`check(command, body, role, rec, flat, settings, now)` → (changes, actions, error)
  changes: fields to update on the flat's record
  actions: ("light", circuit, on) | ("lights_all", on) | ("leak", event)
  error:   plain words for the person, or "" when allowed
"""

from __future__ import annotations

from luxeia_site import Flat

from . import rules

TENANT = {"lights.set", "lights.all", "heating.set", "ventilation.boost", "ventilation.cancel_boost"}
FACILITIES = TENANT | {"heating.override", "ventilation.override", "occupancy.set", "water.close", "water.reopen",
                       "screen.pair", "screen.stop"}
ROLES = {"tenant": TENANT, "screen": TENANT, "facilities": FACILITIES}

EMPTY = "This flat is empty."
EMPTY_HEATING = "While the flat is empty, the building sets the heating."
MANAGED = "Set by building management."


def _fmt(v: float) -> str:
    return f"{v:g}°"


def check(command: str, body: dict, role: str, rec: dict, flat: Flat, settings: dict, now: float):
    body = body or {}
    if command not in FACILITIES:
        return {}, [], "That isn't something this can do."
    if command not in ROLES.get(role, set()):
        return {}, [], "Only building management can do that."
    # A flat's screen and its tenant are judged alike, but the screen still works in an empty flat
    # (staff use it there); a tenant's own key or phone only while they live there
    tenant = role in ("tenant", "screen")
    if role == "tenant" and not rec.get("occupied"):
        return {}, [], EMPTY

    if command == "lights.set":
        c = body.get("circuit")
        if not isinstance(c, int) or isinstance(c, bool) or not 0 <= c < len(flat.lights):
            return {}, [], "That light isn't in this flat."
        return {}, [("light", c, bool(body.get("on")))], ""

    if command == "lights.all":
        return {}, [("lights_all", bool(body.get("on")))], ""

    if command == "heating.set":
        if tenant and not rec.get("occupied"):
            return {}, [], EMPTY_HEATING
        if tenant and not rules.tenant_may_set_heating(rec):
            return {}, [], MANAGED
        try:
            target = float(body.get("target"))
        except (TypeError, ValueError):
            return {}, [], "Choose a temperature."
        lo, hi = rules.heating_limits(rec, settings)
        target = rules.round_step(target, settings["heating"]["step"])
        if not lo <= target <= hi:
            return {}, [], f"The heating can be set between {_fmt(lo)} and {_fmt(hi)}."
        return {"target": target}, [], ""

    if command == "ventilation.boost":
        if tenant and rec.get("ventilation_override"):
            return {}, [], MANAGED
        v = settings["ventilation"]
        try:
            minutes = int(body.get("minutes", v["boost_minutes"]))
        except (TypeError, ValueError):
            return {}, [], "Choose how long to boost for."
        if not 1 <= minutes <= v["boost_max_minutes"]:
            return {}, [], f"Boost can last up to {v['boost_max_minutes']} minutes."
        return {"boost_until": now + minutes * 60}, [], ""

    if command == "ventilation.cancel_boost":
        return {"boost_until": 0}, [], ""

    # Facilities only from here
    if command == "heating.override":
        if body.get("target") is None and body.get("max") is None:
            return {"heating_override": None}, [], ""
        h = settings["heating"]
        key = "target" if body.get("target") is not None else "max"
        try:
            value = rules.round_step(float(body[key]), h["step"])
        except (TypeError, ValueError):
            return {}, [], "Choose a temperature."
        if not h["void"] <= value <= h["max"]:
            return {}, [], f"Choose between {_fmt(h['void'])} and {_fmt(h['max'])}."
        return {"heating_override": {key: value}}, [], ""

    if command == "ventilation.override":
        mode = body.get("mode")
        if mode is None:
            return {"ventilation_override": None}, [], ""
        if mode not in (flat.ventilation.get("modes") or {}):
            return {}, [], "That isn't one of this flat's ventilation modes."
        return {"ventilation_override": mode}, [], ""

    if command == "occupancy.set":
        if not isinstance(body.get("occupied"), bool):
            return {}, [], "Say whether the flat is occupied."
        if body["occupied"] == bool(rec.get("occupied")):
            return {}, [], ""
        changes = rules.going_occupied_changes(settings) if body["occupied"] else rules.going_void_changes(settings)
        actions = [] if body["occupied"] or not rules.policy_on(settings, "void_lights_off") else [("lights_all", False)]
        if not body["occupied"] and settings["void_water"] == "closed":
            actions.append(("leak", {"type": "close"}))
        return changes, actions, ""

    if command == "water.close":
        return {}, [("leak", {"type": "close"})], ""

    if command == "water.reopen":
        return {}, [("leak", {"type": "reopen"})], ""

    if command == "screen.pair":
        code = "".join(ch for ch in str(body.get("code") or "").upper() if ch.isalnum())
        if len(code) != 6:
            return {}, [], "Type the six letters and numbers the screen shows."
        return {}, [("screen_pair", code)], ""

    if command == "screen.stop":
        return {}, [("screen_stop",)], ""

    return {}, [], "That isn't something this can do."
