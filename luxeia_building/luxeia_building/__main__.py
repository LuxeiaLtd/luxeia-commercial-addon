"""The Luxeia building controller: one add-on for every NUC in a building.

Its set-up code says which controller this NUC is: the update server knows
each code is for the facilities NUC or a particular floor (made on the admin
page's Buildings page). So the add-on swaps its code for its key saying it can
be any of them (watched.py, role "any"), keeps the role and floor the server
answers with, and then starts as that controller: the site controller
(luxeia_sitectl) or that floor's controller (luxeia_floor). Nothing else is
typed: no floor number, no choosing which add-on.

Once it knows, it starts straight away every time after, with or without the
internet. LUXEIA_ROLE (and LUXEIA_FLOOR) given by hand still wins, for
engineers and tests.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

import aiohttp

from luxeia_site.watched import SERVER, Watched

log = logging.getLogger("luxeia_building")

FIRST_WAIT, MAX_WAIT = 15, 300


async def find_role() -> dict:
    """{role, floor}: what this NUC's set-up code is for (asking the server once, then kept)."""
    if os.environ.get("LUXEIA_ROLE") in ("site", "floor"):
        return {"role": os.environ["LUXEIA_ROLE"], "floor": os.environ.get("LUXEIA_FLOOR", "")}
    w = Watched(Path(os.environ.get("LUXEIA_DATA", "/data")), "any", "", os.environ.get("LUXEIA_VERSION", ""),
                os.environ.get("LUXEIA_CODE", ""), lambda: "", os.environ.get("LUXEIA_SERVER", SERVER))
    info = w.role_info()
    wait = FIRST_WAIT
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
        while not info:
            await w.key(http)
            info = w.role_info()
            if info:
                break
            log.warning("Waiting to know which of the building's controllers this is: %s",
                        w.problem or "put this NUC's Luxeia set-up code (from the admin page, Buildings) in the add-on's configuration")
            await asyncio.sleep(wait)
            wait = min(wait * 2, MAX_WAIT)
    return info


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    info = asyncio.run(find_role())
    os.environ["LUXEIA_ROLE"] = info["role"]
    if info["role"] == "floor":
        os.environ["LUXEIA_FLOOR"] = info["floor"]
        module = "luxeia_floor"
        log.info("This NUC is Floor %s's controller", info["floor"])
    else:
        module = "luxeia_sitectl"
        # The add-on's watchdog watches one port for both: the facilities controller answers it too
        if os.environ.get("LUXEIA_WATCHDOG_PORT"):
            os.environ.setdefault("LUXEIA_ALIVE_PORT", os.environ["LUXEIA_WATCHDOG_PORT"])
        log.info("This NUC is the building's facilities controller")
    logging.shutdown()
    os.execv(sys.executable, [sys.executable, "-m", module])
    return 0  # not reached


if __name__ == "__main__":
    sys.exit(main())
