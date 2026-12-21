"""The site controller: python -m luxeia_sitectl [add-staff <email> <name> [--role owner|manager|technician|contractor] | remove-staff <email>]

Settings from the environment (the add-on's run.sh sets them):
  LUXEIA_DATA   its folder: tenancies, staff, the combined log (/data)
  LUXEIA_SITE   a site file given by hand (/config/site.json): normally there's none, and the
                building's layout comes from Luxeia's admin page (luxeia_site/layout.py)
  LUXEIA_BUS    someone else's site bus, mqtt://user:password@host:8702: an engineer's
                override; normally the site controller runs the site bus itself
                (broker.py; LUXEIA_BUS_PORT, and LUXEIA_MOSQUITTO for how Mosquitto
                is started) and floors join it (join.py)
  LUXEIA_PORT   the facilities app's port (8700)
  LUXEIA_TENANT_PORT  the tenants' phone app's own port (8701): only this one goes
                through the building's Cloudflare Tunnel (docs/tenant-app.md)
  LUXEIA_ACCESS_TEAM, LUXEIA_ACCESS_AUD  Cloudflare Access's team and this building's
                application audience tag: the facilities app from outside the building,
                through the tunnel to LUXEIA_REMOTE_PORT (8704) only (remote.py)
  LUXEIA_TENANT_URL   the phone app's address on the internet, for invites
                ("https://…"); no invites until it's set
  LUXEIA_HA_URL     this NUC's Home Assistant (ws://supervisor/core/websocket),
  SUPERVISOR_TOKEN  and its token: for phone alerts through the Home Assistant app
  LUXEIA_FIRST_CODE  the "First account code" option (normally empty: the code is on
                Luxeia's admin page and comes with the layout): while there are no accounts,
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
from urllib.parse import urlparse

from aiohttp import web

from luxeia_site import SiteError, building_from_dict

from .site import Site
from .staff import Staff
from .web import make_app

log = logging.getLogger("luxeia_sitectl")


async def serve() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    data = Path(os.environ.get("LUXEIA_DATA", "/data"))
    # The building's layout, from Luxeia's admin page with this NUC's own key (luxeia_site/layout.py);
    # a site file given by hand (/config/site.json) wins
    from luxeia_site.layout import Layout, restart
    from luxeia_site.watched import from_env as watched_from_env

    layout = Layout(data, watched_from_env("site", "", lambda: ""), Path(os.environ.get("LUXEIA_SITE", "/config/site.json")))
    try:
        building, _ = await layout.first()
    except (OSError, ValueError, KeyError, SiteError) as e:
        log.error("The site file can't be used: %s", e)
        return 1
    broker = None
    if os.environ.get("LUXEIA_BUS"):
        bus_url = os.environ["LUXEIA_BUS"]  # an engineer's override: someone else's broker
    else:
        # The site bus, run by this controller itself (broker.py)
        from luxeia_site.model import BUS_PORT

        from .broker import Broker

        broker = Broker(building, data, int(os.environ.get("LUXEIA_BUS_PORT", building.bus_port or BUS_PORT)),
                        os.environ.get("LUXEIA_MOSQUITTO", ""))
        asyncio.create_task(broker.run())
        bus_url = broker.url()
    site = Site(building, data, bus_url, bus_cert=broker.cert if broker else "")
    site.broker = broker
    from luxeia_site.tripwire import ports_from_env

    from .guard import Guard
    if os.environ.get("SUPERVISOR_TOKEN"):
        from .phones import Phones

        site.phones = Phones(os.environ.get("LUXEIA_HA_URL", "ws://supervisor/core/websocket"), os.environ["SUPERVISOR_TOKEN"], site.on_it)
        asyncio.create_task(site.phones.run())
    else:
        log.warning("No access to this NUC's Home Assistant: phone alerts can't be sent")
    from luxeia_site.watched import from_env

    phones = site.phones if os.environ.get("SUPERVISOR_TOKEN") else None
    site.watched = from_env("site", "", lambda: ("up" if phones.connected else "down") if phones else "")
    # Lockdown and tripwires (guard.py): before anything answers, so a kept lockdown holds from the start
    site.guard = Guard(site, site.watched, Path(os.environ.get("LUXEIA_CONFIG_DIR", "/config")), ports_from_env())
    from .remote import REMOTE_PORT, from_env as remote_from_env

    site.remote = remote_from_env(os.environ)
    asyncio.create_task(site.guard.run())
    # The building's 3D model for the facilities app's Building page (building_model.py)
    from .building_model import BuildingModel

    site.model3d = BuildingModel(data, site.watched, Path(os.environ.get("LUXEIA_CONFIG_DIR", "/config")) / "building-model.json")
    asyncio.create_task(site.model3d.run(lambda: site._tell("model", {"version": site.model3d.version})))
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
            try:
                accounts = len(staff.people)  # 0 until the first account is set up (the admin page's Setting up)
            except NameError:
                accounts = None
            return {"role": "site", **({"phones": len(phones.phones)} if phones else {}),
                    **({"layout": layout.problem} if layout.problem else {}),
                    **({"accounts": accounts} if accounts is not None else {}),
                    "joined": sorted(f.id for f in site.building.floors if site.floor_joined(f.id)),
                    "update": {"state": u.get("state"), "text": u.get("text", "")}, "now": site.now_status(),
                    # The tenants' app through the building's tunnel (the admin page's Setting up)
                    "tenantApp": {"state": site.tenant_check, **({"host": urlparse(site.tenant_url).hostname} if site.tenant_url else {})},
                    # The facilities app from outside the building (remote.py)
                    "remoteAccess": {**site.remote.status(),
                                     **({"off": True} if str((site.settings().get("access") or {}).get("remote") or "on") == "off" else {})},
                    # The facilities app's certificate (Luxeia's admin page, Setting up)
                    "localCert": site.local_cert.status() if getattr(site, "local_cert", None) else {"state": "waiting"},
                    # Lockdown and tripwires (Luxeia's admin page)
                    "security": site.guard.status(),
                    **({"commissioning": cm} if cm else {})}

        site.health = health_from_env(site.watched, own_state, phones.ha.send if phones else None)
        asyncio.create_task(site.health.run(float(os.environ.get("LUXEIA_HEALTH_FIRST", "300"))))
    if broker:
        from .join import JoinDesk

        from .join import JOIN_PORT

        site.join_desk = JoinDesk(site, broker, site.watched, int(os.environ.get("LUXEIA_JOIN_PORT", JOIN_PORT)))
        await site.join_desk.serve()
        asyncio.create_task(site.join_desk.run())
    # The facilities app, encrypted on the building's own network (localcert.py)
    from .localcert import PORT as SECURE_PORT, LocalCert

    site.local_cert = LocalCert(site, site.watched, data, int(os.environ.get("LUXEIA_SECURE_PORT", SECURE_PORT)))
    if site.watched:
        asyncio.create_task(site.local_cert.run(float(os.environ.get("LUXEIA_CERT_FIRST", "30"))))
    staff = Staff(data, today=site.today, floors=[f.id for f in building.floors])
    if not staff.people:
        if os.environ.get("LUXEIA_FIRST_CODE") or layout.extra.get("first_account_code"):
            log.warning("No accounts yet: open the facilities app (port 8700) and set up the first account with the first account code on Luxeia's admin page (Buildings › the building)")
        else:
            log.warning("No accounts yet: open the facilities app (port 8700) and set up the first account with the code on Luxeia's admin page (Buildings › the building)")
    # The first account code: this add-on's option if given, else the one on Luxeia's admin page
    first_code = os.environ.get("LUXEIA_FIRST_CODE", "") or str(layout.extra.get("first_account_code") or "")
    site.layout = layout

    async def layout_changed():
        # A changed layout (a flat added on the admin page): start again with it, the site bus too
        if broker:
            await broker.stop()
        restart("luxeia_sitectl")
    asyncio.create_task(layout.watch(lambda: asyncio.ensure_future(layout_changed())))
    if os.environ.get("LUXEIA_ALIVE_PORT"):
        # The single building add-on's watchdog port (luxeia_building): answers that it's running
        alive = web.Application()
        alive.router.add_get("/{tail:.*}", lambda r: web.json_response({"ok": True, "role": "site"}))
        arunner = web.AppRunner(alive, access_log=None)
        await arunner.setup()
        await web.TCPSite(arunner, "0.0.0.0", int(os.environ["LUXEIA_ALIVE_PORT"])).start()
    rport = int(os.environ.get("LUXEIA_REMOTE_PORT", REMOTE_PORT))
    runner = web.AppRunner(make_app(site, staff, first_code=first_code, remote=site.remote, remote_ports={rport}), access_log=None)
    await runner.setup()
    port = int(os.environ.get("LUXEIA_PORT", "8700"))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("%s: %d floors, %d flats; facilities app on port %d", building.key, len(building.floors), len(building.flats), port)
    # The same app for staff outside the building: only the building's tunnel points here, and
    # nothing is served without Cloudflare Access's signed word (remote.py)
    await web.TCPSite(runner, "0.0.0.0", rport).start()
    log.info("Facilities app from outside the building on port %d: %s", rport,
             "through Cloudflare Access" if site.remote.configured else "not set up (no Cloudflare Access team and audience)")
    # The same app, encrypted, once it has its certificate (now if it has one already)
    await site.local_cert.serve(runner)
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
