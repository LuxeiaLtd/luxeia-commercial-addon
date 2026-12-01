"""The site controller: python -m luxeia_sitectl [add-staff <email> <name> [--role owner|manager|technician|contractor] | remove-staff <email>]

Settings from the environment (the add-on's run.sh sets them):
  LUXEIA_DATA   its folder: tenancies, staff, the combined log (/data)
  LUXEIA_SITE   the building's site file as JSON (/config/site.json)
  LUXEIA_BUS    someone else's site bus, mqtt://user:password@host:1883: an engineer's
                override; normally the site controller runs the site bus itself
                (broker.py; LUXEIA_BUS_PORT, and LUXEIA_MOSQUITTO for how Mosquitto
                is started) and floors join it (join.py)
  LUXEIA_PORT   the facilities app's port (8700)
  LUXEIA_TENANT_PORT  the tenants' phone app's own port (8701): only this one goes
                through the building's Cloudflare Tunnel (docs/tenant-app.md)
  LUXEIA_TENANT_URL   the phone app's address on the internet, for invites
                ("https://…"); no invites until it's set
  LUXEIA_HA_URL     this NUC's Home Assistant (ws://supervisor/core/websocket),
  SUPERVISOR_TOKEN  and its token: for phone alerts through the Home Assistant app
  LUXEIA_FIRST_CODE  the "First account code" option: while there are no accounts,
                the facilities app opens on "Set up the first account", which needs it
  LUXEIA_CODE   the "Luxeia set-up code" option: watched by Luxeia's update
                server (luxeia_site/watched.py); optional
  LUXEIA_SERVER the update server (https://updates.luxeia.co.uk)
  LUXEIA_VERSION this add-on's version

add-staff asks for the password (it's never on the command line). Its role is
manager unless given; Luxeia's own account is --role owner.
"""

from __future__ import annotations

import asyncio
import getpass
import json
import logging
import os
import sys
from pathlib import Path

from aiohttp import web

from luxeia_site import SiteError, building_from_dict

from .site import Site
from .staff import Staff
from .web import make_app

log = logging.getLogger("luxeia_sitectl")


def load_building():
    with open(os.environ.get("LUXEIA_SITE", "/config/site.json"), encoding="utf-8") as f:
        s = json.load(f)
    return building_from_dict(s["building"], s.get("template"), s.get("flats"))


async def serve() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        building = load_building()
    except (OSError, ValueError, KeyError, SiteError) as e:
        log.error("The site file can't be used: %s", e)
        return 1
    data = Path(os.environ.get("LUXEIA_DATA", "/data"))
    broker = None
    if os.environ.get("LUXEIA_BUS"):
        bus_url = os.environ["LUXEIA_BUS"]  # an engineer's override: someone else's broker
    else:
        # The site bus, run by this controller itself (broker.py)
        from .broker import Broker

        broker = Broker(building, data, int(os.environ.get("LUXEIA_BUS_PORT", building.bus_port or 1883)),
                        os.environ.get("LUXEIA_MOSQUITTO", ""))
        asyncio.create_task(broker.run())
        bus_url = broker.url()
    site = Site(building, data, bus_url)
    site.broker = broker
    if os.environ.get("SUPERVISOR_TOKEN"):
        from .phones import Phones

        site.phones = Phones(os.environ.get("LUXEIA_HA_URL", "ws://supervisor/core/websocket"), os.environ["SUPERVISOR_TOKEN"], site.on_it)
        asyncio.create_task(site.phones.run())
    else:
        log.warning("No access to this NUC's Home Assistant: phone alerts can't be sent")
    from luxeia_site.watched import from_env

    phones = site.phones if os.environ.get("SUPERVISOR_TOKEN") else None
    site.watched = from_env("site", "", lambda: ("up" if phones.connected else "down") if phones else "")
    if site.watched:
        asyncio.create_task(site.watched.run())
        from luxeia_site.health import from_env as health_from_env

        from .updates import BuildingUpdates

        site.updates = BuildingUpdates(site, site.watched, os.environ.get("LUXEIA_VERSION", ""))
        asyncio.create_task(site.updates.run())

        from .summaries import Summaries

        site.summaries = Summaries(site, site.watched)
        asyncio.create_task(site.summaries.run())

        def own_state() -> dict:
            from .web import _commissioning_view

            u = site.updates.state
            try:
                c = _commissioning_view(site, {"rights": ["view"], "scope": [], "email": ""})
                cm = {**c["counts"], "building": c["building"]["status"]}
            except Exception:  # noqa: BLE001  (the health report goes either way)
                cm = None
            return {"role": "site", **({"phones": len(phones.phones)} if phones else {}),
                    "update": {"state": u.get("state"), "text": u.get("text", "")}, "now": site.now_status(),
                    **({"commissioning": cm} if cm else {})}

        site.health = health_from_env(site.watched, own_state, phones.ha.send if phones else None)
        asyncio.create_task(site.health.run(float(os.environ.get("LUXEIA_HEALTH_FIRST", "300"))))
    if broker:
        from .join import JoinDesk

        site.join_desk = JoinDesk(site, broker, site.watched, int(os.environ.get("LUXEIA_PORT", "8700")))
        asyncio.create_task(site.join_desk.run())
    staff = Staff(data, today=site.today, floors=[f.id for f in building.floors])
    if not staff.people:
        if os.environ.get("LUXEIA_FIRST_CODE"):
            log.warning("No accounts yet: open the facilities app (port 8700) and set up the first account with this add-on's first account code")
        else:
            log.warning("No accounts yet: put a first account code in this add-on's configuration, restart it, then open the facilities app (port 8700)")
    runner = web.AppRunner(make_app(site, staff), access_log=None)
    await runner.setup()
    port = int(os.environ.get("LUXEIA_PORT", "8700"))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("%s: %d floors, %d flats; facilities app on port %d", building.key, len(building.floors), len(building.flats), port)
    from .tenant_web import make_tenant_app

    trunner = web.AppRunner(make_tenant_app(site), access_log=None)
    await trunner.setup()
    tport = int(os.environ.get("LUXEIA_TENANT_PORT", "8701"))
    await web.TCPSite(trunner, "0.0.0.0", tport).start()
    log.info("Tenants' phone app on port %d%s", tport, f" ({site.tenant_url})" if site.tenant_url else ": no address yet, so no invites")
    await site.run()
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["add-staff"] and len(argv) in (3, 5) and (len(argv) == 3 or argv[3] == "--role"):
        role = argv[4] if len(argv) == 5 else "manager"
        password = os.environ.get("LUXEIA_STAFF_PASSWORD") or getpass.getpass(f"Password for {argv[1]}: ")
        try:
            Staff(Path(os.environ.get("LUXEIA_DATA", "/data"))).add(argv[1], argv[2], password, role)
        except ValueError as e:
            print(f"Not added: {e}")
            return 1
        print(f"Added {argv[2]} <{argv[1]}> as {role}")
        return 0
    if argv[:1] == ["remove-staff"] and len(argv) == 2:
        Staff(Path(os.environ.get("LUXEIA_DATA", "/data"))).remove(argv[1])
        print(f"Removed {argv[1]}")
        return 0
    if argv:
        print(__doc__)
        return 2
    return asyncio.run(serve())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
