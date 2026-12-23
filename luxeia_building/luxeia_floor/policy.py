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

TENANT = {"lights.set", "lights.all", "heating.set", "ventilation.boost", "ventilation.cancel_boost",
          "towel_rail.on", "towel_rail.more", "towel_rail.off", "towel_rail.temperature", "schedule.set", "tour.done",
          "away.start", "away.end", "away.controls", "away.resume", "report", "language.set", "welcome.done"}
# The languages the flat's screen and the tenants' phone app speak (screen-app/i18n.js)
LANGUAGES = {"en", "zh-Hans", "zh-Hant", "hi", "ur", "ar", "es", "fr", "de", "it", "pt"}
# What a problem reported from the flat's screen can be about (the job's title says it)
REPORTS = {"heating": "Heating", "water": "Water or a leak", "lights": "Lights", "air": "Fresh air",
           "towel_rail": "Towel rail", "other": "Something else"}
FACILITIES = TENANT | {"heating.override", "ventilation.override", "occupancy.set", "water.close", "water.reopen",
                       "screen.pair", "screen.stop", "maintenance.start", "maintenance.end",
                       "ventilation.purge", "ventilation.cancel_purge", "ventilation.bypass",
                       "heater.set", "towel_rail.set", "heater.power"}
ROLES = {"tenant": TENANT, "screen": TENANT, "facilities": FACILITIES}

EMPTY = "This flat is empty."
PAUSED = "Building management are working in your flat, so its controls are paused on your phone until they've finished."
EMPTY_HEATING = "While the flat is empty, the building sets the heating."
MANAGED = "Set by building management."
# Maintenance mode is manual (the owner, 21 December 2026): no building limits, the screen's controls
# work the devices directly, each heater and the towel rail can be set by hand from the facilities app
MANUAL_RANGE = rules.MANUAL_RANGE
NEEDS_MAINTENANCE = "Put the flat in maintenance mode to set its heaters by hand: otherwise the building sets each heater from the flat's temperature."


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
    if role == "tenant" and not rec.get("occupied") and command != "language.set":
        return {}, [], EMPTY
    manual = rules.in_maintenance(rec)
    # Maintenance mode pauses the tenant's phone (the owner, 22 December 2026: so nobody interferes with
    # the work); the flat's own screen still works, for the people doing it. Their language still changes
    if role == "tenant" and manual and command != "language.set":
        return {}, [], PAUSED

    if command == "lights.set":
        c = body.get("circuit")
        if not isinstance(c, int) or isinstance(c, bool) or not 0 <= c < len(flat.lights):
            return {}, [], "That light isn't in this flat."
        # Dimmed from the phone where the light can dim (1 to 100%); otherwise on or off
        b = body.get("brightness")
        if b is not None:
            if not isinstance(b, (int, float)) or isinstance(b, bool) or not 1 <= b <= 100:
                return {}, [], "Choose a brightness from 1 to 100%."
            return {}, [("light", c, True, int(b))], ""
        return {}, [("light", c, bool(body.get("on")))], ""

    if command == "lights.all":
        return {}, [("lights_all", bool(body.get("on")))], ""

    if command == "heating.set":
        if tenant and not manual and not rec.get("occupied"):
            return {}, [], EMPTY_HEATING
        if tenant and not manual and not rules.tenant_may_set_heating(rec):
            return {}, [], MANAGED
        try:
            target = float(body.get("target"))
        except (TypeError, ValueError):
            return {}, [], "Choose a temperature."
        lo, hi = MANUAL_RANGE if manual else rules.heating_limits(rec, settings)
        target = rules.round_step(target, settings["heating"]["step"])
        if not lo <= target <= hi:
            return {}, [], f"The heating can be set between {_fmt(lo)} and {_fmt(hi)}."
        # Kept until the flat's heating schedule next changes (schedules.heating_now)
        return {"target": target, "target_at": now}, [], ""

    if command == "ventilation.boost":
        if tenant and not manual and rec.get("ventilation_override"):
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
        # Stops a shower's boost too, and it isn't started again for half an hour
        return {"boost_until": 0, "shower_until": 0, "shower_stopped": now}, [], ""

    if command == "language.set":
        # The flat's language: its screen and the tenant's phone app both follow it
        lang = str(body.get("language") or "")
        if lang not in LANGUAGES:
            return {}, [], "That language isn't available yet."
        return {"language": lang}, [], ""

    if command == "tour.done":
        # The phone app's tour, done or skipped: not shown again for this tenancy
        return {"toured": rec.get("tenancy") or "-"}, [], ""

    if command == "welcome.done":
        # The move-in welcome on the screen, done or skipped: not shown again for this tenancy,
        # and the first name it greeted with forgotten
        return {"welcomed": rec.get("tenancy"), "welcome_name": None}, [], ""

    if command in ("towel_rail.on", "towel_rail.more"):
        if not manual and not rec.get("occupied"):
            return {}, [], "While the flat is empty, the towel rail is kept off."
        if not manual and rules.away_holding(rec, now):
            return {}, [], "You're away, so the towel rail is kept off. Tap Use the controls first."
        t = settings.get("towel_rails") or {}
        most = now + float(t.get("max_minutes", 180)) * 60
        if command == "towel_rail.on" and body.get("minutes") is not None:
            # How long, from the phone (the building's longest at most)
            try:
                mins = float(body["minutes"])
            except (TypeError, ValueError):
                return {}, [], "Choose how long."
            if not 5 <= mins <= float(t.get("max_minutes", 180)):
                return {}, [], f"A towel rail runs for at most {float(t.get('max_minutes', 180)) / 60:g} hours at a time."
            until = now + mins * 60
        elif command == "towel_rail.on":
            until = now + float(t.get("minutes", 60)) * 60
        else:
            until = max(now, float(rec.get("towel_until") or 0)) + float(t.get("extend_minutes", 30)) * 60
        return {"towel_until": min(until, most)}, [("towel", True)], ""

    if command == "towel_rail.off":
        # Off until the schedule's next time, if it has one
        return {"towel_until": 0, "towel_off_at": now}, [("towel", False)], ""

    if command == "towel_rail.temperature":
        # The tenant's own temperature for the rail, never above the building's highest
        t = settings.get("towel_rails") or {}
        most = float(t.get("max_temperature", 60))
        try:
            v = round(float(body.get("temperature")))
        except (TypeError, ValueError):
            return {}, [], "Choose a temperature."
        if not 30 <= v <= most:
            return {}, [], f"The towel rail can be set between 30° and {most:g}°."
        return {"towel_temp": v}, [], ""

    if command == "schedule.set":
        # The flat's heating or towel rail schedule, from the phone (luxeia_floor/schedules.py)
        from . import schedules

        if not manual and not rec.get("occupied"):
            return {}, [], EMPTY
        sched = dict(rec.get("schedule") or {})
        changes = {}
        if "heating" in body:
            lo, hi = rules.heating_limits(rec, settings)
            h, err = schedules.clean_heating(body.get("heating"), lo, hi, float(settings["heating"]["step"]))
            if err:
                return {}, [], err
            sched["heating"] = h
            changes["target_at"] = 0  # the schedule applies from now, not after the next change
        if "towel" in body:
            t = settings.get("towel_rails") or {}
            tw, err = schedules.clean_towel(body.get("towel"), int(t.get("max_minutes", 180)), float(t.get("max_temperature", 60)))
            if err:
                return {}, [], err
            sched["towel"] = tw
            changes["towel_off_at"] = 0
        if not changes:
            return {}, [], "Choose which schedule."
        return {"schedule": sched, **changes}, [], ""

    if command == "away.start":
        if not rec.get("occupied"):
            return {}, [], EMPTY
        back = str(body.get("back") or "")
        if len(back) != 10:
            return {}, [], "Choose the day you're back."
        return {}, [("away_start", back)], ""

    if command == "away.end":
        if not rec.get("away"):
            return {}, [], ""
        return {"away": None}, [], ""

    if command == "away.controls":
        if not rules.away_on(rec, now):
            return {}, [], ""
        minutes = float((settings.get("away") or {}).get("controls_minutes", 60))
        return {"away": {**rec["away"], "controls_until": now + minutes * 60}}, [], ""

    if command == "away.resume":
        if not rules.away_on(rec, now):
            return {}, [], ""
        return {"away": {**rec["away"], "controls_until": 0}}, [("lights_all", False)], ""

    if command == "report":
        what = str(body.get("what") or "")
        if what not in REPORTS:
            return {}, [], "Choose what the problem is."
        recent = [t for t in (rec.get("reports") or []) if now - t < 3600]
        if len(recent) >= 3:
            return {}, [], "Building management already have this flat's problems from the last hour. They'll be in touch."
        return {}, [("report", what)], ""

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
        changes = {"heating_override": {key: value}}
        if manual:
            # Maintenance mode is manual: the heaters follow the temperature chosen by hand, so
            # facilities' temperature (or limit) is carried out now as one, and kept for when it ends.
            # Before 0.42.2 it was only kept, and Control many flats' "heating set" did nothing (the
            # owner, 22 December 2026)
            current = rec.get("target")
            if key == "target":
                changes["target"] = value
            elif current is not None and float(current) > value:
                changes["target"] = value
        return changes, [], ""

    if command == "ventilation.override":
        mode = body.get("mode")
        if mode is None:
            return {"ventilation_override": None}, [], ""
        if mode not in (flat.ventilation.get("modes") or {}):
            return {}, [], "That isn't one of this flat's ventilation modes."
        return {"ventilation_override": mode}, [], ""

    if command == "ventilation.purge":
        # A rapid air change (heat, odours, fumes), where the MVHR has a purge relay: the relay is
        # pulsed on for a few seconds and the unit runs its purge for its own set time (the owner,
        # 21 December 2026); ventilation.purge_minutes is that time, for showing how long it runs
        if "purge" not in (flat.ventilation.get("modes") or {}):
            return {}, [], "This flat's ventilation has no purge."
        v = settings["ventilation"]
        pulse = max(1.0, min(30.0, float(v.get("purge_pulse_seconds", 3) or 3)))
        minutes = max(1, int(v.get("purge_minutes", 20) or 20))
        return {"purge_until": now + minutes * 60, "purge_pulse_until": now + pulse}, [], ""

    if command == "ventilation.cancel_purge":
        return {"purge_until": 0, "purge_pulse_until": 0}, [], ""

    if command == "ventilation.bypass":
        # The summer bypass: open, closed, or back to the building's setting (null)
        if not isinstance(flat.ventilation.get("bypass"), int):
            return {}, [], "This flat's ventilation has no summer bypass."
        want = body.get("open")
        if want not in (True, False, None):
            return {}, [], "Say whether the bypass is open, closed, or left to the building."
        return {"bypass_override": want}, [], ""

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

    if command == "heater.power":
        # One heater or towel rail on or off, by facilities (the owner, 23 December 2026, mock-up approved:
        # docs/ui-kit/heaters-colour-by.html). Off stays off whatever else would set it, until turned on
        # again; outside maintenance mode it needs a reason, for the log
        heater = str(body.get("heater") or "")
        if not heater:
            return {}, [], "Choose a heater."
        on = bool(body.get("on"))
        reason = str(body.get("reason") or "").strip()
        if not on and not manual and not reason:
            return {}, [], "Say why, for the log."
        held = dict(rec.get("heaters_off") or {})
        if on:
            held.pop(heater, None)
        else:
            held[heater] = {"by": str(body.get("by") or ""), "at": now, "reason": reason[:200]}
        return {"heaters_off": held}, [("heater_power", heater, on)], ""

    if command in ("heater.set", "towel_rail.set"):
        # One heater's (or the towel rail's) own temperature, by hand: in maintenance mode, where the
        # building leaves the flat's devices alone (otherwise the flat's temperature sets every heater)
        if not manual:
            return {}, [], NEEDS_MAINTENANCE.replace("its heaters", "the towel rail") if command == "towel_rail.set" else NEEDS_MAINTENANCE
        try:
            target = float(body.get("target"))
        except (TypeError, ValueError):
            return {}, [], "Choose a temperature."
        lo, hi = (5.0, 80.0) if command == "towel_rail.set" else MANUAL_RANGE
        if not lo <= target <= hi:
            return {}, [], f"Choose between {_fmt(lo)} and {_fmt(hi)}."
        if command == "heater.set":
            ent = str(body.get("heater") or "")
            if not ent.startswith("climate."):
                return {}, [], "Choose which heater."
            return {}, [("heater", ent, target)], ""
        return {}, [("towel_temp", target)], ""

    if command == "maintenance.start":
        # Maintenance mode (docs/maintenance-mode.md): the floor leaves the flat's devices alone
        # until it's ended, and says so once it runs past the hours chosen
        mm = settings.get("maintenance_mode") or {}
        scope = "floor" if body.get("scope") == "floor" else "flat"
        was = rec.get("maintenance") or {}
        if body.get("permanent"):
            # Until it's ended by hand, for commissioning (the owner, 21 December 2026: weeks or months
            # of testing with nothing in the way); only Luxeia starts or ends it (the site checks)
            if was and was.get("scope") == "flat":
                scope = "flat"
            return {"maintenance": {"since": was.get("since") or now, "until": None, "permanent": True, "scope": scope,
                                    "reason": str(body.get("reason") or "")[:200]}}, [], ""
        try:
            hours = float(body.get("hours", mm.get("hours", 4)))
        except (TypeError, ValueError):
            return {}, [], "Choose how many hours the work should take."
        if not 0.25 <= hours <= float(mm.get("max_hours", 72)):
            return {}, [], f"Choose between a quarter of an hour and {float(mm.get('max_hours', 72)):g} hours."
        since = was.get("since") or now
        # Started or extended for the flat itself, it's the flat's own from then: ending the floor's leaves it
        if was and was.get("scope") == "flat":
            scope = "flat"
        return {"maintenance": {"since": since, "until": now + hours * 3600, "scope": scope,
                                "reason": str(body.get("reason") or "")[:200]}}, [], ""

    if command == "maintenance.end":
        if not rec.get("maintenance"):
            return {}, [], ""
        if body.get("scope") == "floor" and (rec["maintenance"].get("scope") != "floor"):
            return {}, [], ""  # a flat put in maintenance on its own stays when its floor's ends
        if rec["maintenance"].get("permanent") and body.get("scope") == "floor" and not body.get("permanent"):
            return {}, [], ""  # ending a floor's planned maintenance leaves a flat's permanent one
        return {"maintenance": None}, [], ""

    return {}, [], "That isn't something this can do."
