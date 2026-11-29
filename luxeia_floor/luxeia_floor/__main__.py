"""Runs the floor controller: python -m luxeia_floor

Settings come from the environment (the add-on's run.sh sets them):
  LUXEIA_DATA      folder for state, keys and the audit log (/data)
  LUXEIA_SITE      the floor's site file as JSON (/config/site.json, the add-on's config folder)
  LUXEIA_FLOOR     this controller's floor id
  LUXEIA_HA_URL    ws://supervisor/core/websocket
  SUPERVISOR_TOKEN the add-on's token
  LUXEIA_PORT      the gateway's port (8765)
  LUXEIA_SITE_KEY  the site controller's key (lxs_…), from the add-on's options
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys

from aiohttp import web

from luxeia_site import SiteError, building_from_dict

from .controller import Controller
from .gateway import make_app
from .ha import HA, HAError
from .store import Store

log = logging.getLogger("luxeia_floor")


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    data = os.environ.get("LUXEIA_DATA", "/data")
    site_path = os.environ.get("LUXEIA_SITE", os.path.join(data, "site.json"))
    floor = os.environ.get("LUXEIA_FLOOR", "")
    try:
        with open(site_path, encoding="utf-8") as f:
            site = json.load(f)
        building = building_from_dict(site["building"], site.get("template"), site.get("flats"))
    except FileNotFoundError:
        log.error("No site file yet (%s): the commissioning tool puts it there", site_path)
        return 1
    except (ValueError, KeyError, SiteError) as e:
        log.error("The site file can't be used: %s", e)
        return 1
    if not any(f.id == floor for f in building.floors):
        log.error("Floor '%s' isn't in %s", floor, building.key)
        return 1

    store = Store(data)
    if os.environ.get("LUXEIA_SITE_KEY"):
        try:
            store.set_site_key(os.environ["LUXEIA_SITE_KEY"])
        except ValueError as e:
            log.error("The site key option can't be used: %s", e)
            return 1
    ha = HA(os.environ.get("LUXEIA_HA_URL", "ws://supervisor/core/websocket"), os.environ.get("SUPERVISOR_TOKEN", ""))
    ctl = Controller(building, floor, store, ha)
    ha.on_state = ctl.on_state

    runner = web.AppRunner(make_app(ctl))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("LUXEIA_PORT", "8765"))).start()
    log.info("Floor %s of %s: %d flats; gateway on port %s", floor, building.key, len(ctl.flats), os.environ.get("LUXEIA_PORT", "8765"))

    asyncio.create_task(ctl.run())
    wait = 5
    while True:
        try:
            await ha.connect()
            await ctl.load()
            wait = 5
            while ha.connected.is_set():
                await asyncio.sleep(1)
            log.warning("Lost the connection to Home Assistant; reconnecting")
        except (HAError, OSError, asyncio.TimeoutError) as e:
            log.warning("Home Assistant isn't answering (%s); trying again in %ss", e, wait)
        ctl.ha_ok = False
        await ha.close()
        await asyncio.sleep(wait)
        wait = min(wait * 2, 60)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
