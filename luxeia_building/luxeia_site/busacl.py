"""The site bus's sign-ins and access rules (docs/site-bus.md › Who may do what).

Every controller signs in to Mosquitto with its own user: `site` for the site
controller, `floor-<id>` for each floor. The access rules (Mosquitto's ACL)
are made by the site controller (broker.py) from the flats each floor has
found in its Home Assistant's areas (or a site file's), made again as they change, so each floor can only publish its own flats'
state and only hear commands for its own flats, and only the site
controller can send commands, tenancies and settings. Nothing else gets in:
there's no anonymous access.
"""

from __future__ import annotations

import secrets

from . import Building

SITE_USER = "site"


def floor_user(floor: str) -> str:
    return f"floor-{floor}"


def users(building: Building) -> list[str]:
    return [SITE_USER] + [floor_user(f.id) for f in building.floors]


# Home Assistant's Mosquitto add-on signs its own Home Assistant and other
# add-ons in with these; with an access list, they need a line too (the
# add-on's documentation; to confirm on the facilities NUC)
ADDON_USERS = ("homeassistant", "addons")


def acl(building: Building, extra_readers: list[str] = (), addon_users: bool = True) -> str:
    """Mosquitto's access list for the building. Anything not listed is refused."""
    base = f"luxeia/{building.key}"
    lines = [
        f"# The site bus of {building.name} ({building.key}): made by the commissioning tool",
        "# from the site files (python -m luxeia_commission setup). Don't edit: make it again.",
        "",
        f"user {SITE_USER}",
        f"topic read {base}/#",
        f"topic write {base}/flat/+/command",
        f"topic write {base}/flat/+/tenant",
        f"topic write {base}/site/occupancy",
        f"topic write {base}/site/welcome/+",
        f"topic write {base}/site/settings",
        f"topic write {base}/site/messages",
        # Which floor speaks for which flats, once this list lets it (flats found in Home Assistant)
        f"topic write {base}/site/flats",
        # The building's lockdown, passed on to the floors (luxeia_site/lockdown.py)
        f"topic write {base}/site/lockdown",
        # Asking a floor for its figures for a report (luxeia_floor/report.py)
        f"topic write {base}/floor/+/ask",
        "",
    ]
    for f in building.floors:
        lines += [f"user {floor_user(f.id)}",
                  f"topic write {base}/floor/{f.id}/#",
                  f"topic read {base}/site/occupancy",
                  f"topic read {base}/site/welcome/{f.id}",
                  f"topic read {base}/site/settings",
                  f"topic read {base}/site/messages",
                  f"topic read {base}/site/flats",
                  f"topic read {base}/site/lockdown",
                  f"topic read {base}/floor/{f.id}/ask"]
        for flat in building.flats_on(f.id):
            lines += [f"topic write {base}/flat/{flat.id}/state",
                      f"topic write {base}/flat/{flat.id}/alerts",
                      f"topic write {base}/flat/{flat.id}/result",
                      f"topic read {base}/flat/{flat.id}/command",
                      f"topic read {base}/flat/{flat.id}/tenant"]
        lines.append("")
    for r in extra_readers:
        lines += [f"user {r}", f"topic read {base}/flat/+/state", f"topic read {base}/flat/+/alerts", ""]
    if addon_users:
        lines.append("# The facilities NUC's own Home Assistant and add-ons, through the Mosquitto add-on")
        for u in ADDON_USERS:
            lines += [f"user {u}", "topic readwrite #", ""]
    return "\n".join(lines)


def new_passwords(building: Building, have: dict | None = None) -> dict:
    """A password for every bus user, keeping any already in the secrets."""
    have = dict(have or {})
    for u in users(building):
        have.setdefault(u, secrets.token_urlsafe(24))
    return have


def bus_url(user: str, password: str, host: str, port: int = 1883) -> str:
    return f"mqtt://{user}:{password}@{host}:{port}"
