"""Runs the floor controller: python -m luxeia_floor

Settings come from the environment (the add-on's run.sh sets them):
  LUXEIA_DATA      folder for state, keys and the audit log (/data)
  LUXEIA_SITE      a site file given by hand (/config/site.json): normally there's none, and the
                   building's layout comes from Luxeia's admin page (luxeia_site/layout.py)
  LUXEIA_FLOOR     this controller's floor id
  LUXEIA_HA_URL    ws://supervisor/core/websocket
  SUPERVISOR_TOKEN the add-on's token
  LUXEIA_PORT      the gateway's port (8765)
  LUXEIA_SITE_KEY  the site controller's key (lxs_…), from the add-on's options
  LUXEIA_BUS       the site bus, mqtt://user:password@host:8702 (optional: a
                   floor runs without it)
  LUXEIA_VERSION   this add-on's version, for the floor's status
  LUXEIA_CODE      the "Luxeia set-up code" option: watched by Luxeia's update
                   server (luxeia_site/watched.py); optional
  LUXEIA_SERVER    the update server (https://updates.luxeia.co.uk)
  LUXEIA_SUPERVISOR, LUXEIA_CORE_API  for the health report (luxeia_site/health.py):
                   http://supervisor and http://supervisor/core/api on a NUC
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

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
    floor = os.environ.get("LUXEIA_FLOOR", "")
    # The building's layout, from Luxeia's admin page with this floor's own key (luxeia_site/layout.py);
    # a site file given by hand (/config/site.json) wins
    from luxeia_site.layout import Layout, restart
    from luxeia_site.watched import from_env as watched_from_env

    layout = Layout(Path(data), watched_from_env("floor", floor, lambda: ""), Path(os.environ.get("LUXEIA_SITE", "/config/site.json")))
    try:
        building, _ = await layout.first()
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
    from .controller import REGISTRY_EVENTS

    ha = HA(os.environ.get("LUXEIA_HA_URL", "ws://supervisor/core/websocket"), os.environ.get("SUPERVISOR_TOKEN", ""),
            events=("state_changed", "luxeia_leak") + REGISTRY_EVENTS)
    ctl = Controller(building, floor, store, ha)
    ha.on_state = ctl.on_state
    # An area, device or entity changed in Home Assistant: the flats are looked at again
    ha.on_event = ctl.on_event
    ctl.layout = layout
    # A changed layout (a flat added on the admin page): this controller starts again with it
    asyncio.create_task(layout.watch(lambda: restart("luxeia_floor")))

    # No access log: a key in a mistyped address must never end up in one
    runner = web.AppRunner(make_app(ctl), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("LUXEIA_PORT", "8765"))).start()
    if building.from_ha:
        log.info("Floor %s of %s: its flats are its Home Assistant's areas; gateway on port %s", floor, building.key, os.environ.get("LUXEIA_PORT", "8765"))
    else:
        log.info("Floor %s of %s: %d flats; gateway on port %s", floor, building.key, len(ctl.flats), os.environ.get("LUXEIA_PORT", "8765"))

    asyncio.create_task(ctl.run())
    # The page a Wall Display opens, in this floor's Home Assistant (screen_page.py)
    from .screen_page import from_env as screen_page_from_env

    ctl.screen_page = screen_page_from_env(int(os.environ.get("LUXEIA_PORT", "8765")))
    if ctl.screen_page:
        asyncio.create_task(ctl.screen_page.run())
    # Minutes of what each flat was doing, for reports (usage.py)
    from .usage import Usage

    ctl.usage = Usage(os.path.join(data, "usage.db"))

    async def record_usage():
        while True:
            await asyncio.sleep(60)
            if ctl.ready:
                try:
                    ctl.usage.sample(ctl.views)
                except Exception:
                    log.exception("couldn't note this minute for reports")

    asyncio.create_task(record_usage())
    from luxeia_site.watched import from_env

    ctl.watched = from_env("floor", floor, lambda: "up" if ctl.ha_ok else "down")
    # Lockdown (luxeia_site/lockdown.py): kept here, so a floor isolated from the site bus holds it,
    # and hears it end through its heartbeat's answer
    from luxeia_site import approval, lockdown
    from luxeia_site.tripwire import Tripwires, ports_from_env

    ctl.lockdown = lockdown.State(Path(data), ctl.watched.building_id if ctl.watched else "")

    def heard(answer: dict) -> None:
        try:
            if ctl.lockdown.accept(answer.get("lockdown")):
                log.warning("The building's lockdown: %s", ctl.lockdown.view()["name"])
        except approval.ApprovalError as e:
            log.warning("The lockdown from Luxeia's update server was refused: %s", e)

    async def tell_luxeia(event: dict) -> None:
        import aiohttp

        w = ctl.watched
        if not w:
            return
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
                key = await w.key(http)
                if key:
                    await http.post(f"{w.server}/v1/building-tripwire", json={k: event[k] for k in ("what", "detail", "from")},
                                    headers={**w._ua(), "Authorization": f"Bearer {key}"})
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            pass

    ctl.tripwires = Tripwires(Path(data), tell_luxeia, Path(os.environ.get("LUXEIA_CONFIG_DIR", "/config")), ports_from_env())
    asyncio.create_task(ctl.tripwires.listen())
    if ctl.watched:
        ctl.watched.on_answer = heard
        asyncio.create_task(ctl.watched.run())
        from luxeia_site.health import from_env as health_from_env

        def own_state() -> dict:
            return {"role": "floor", "ready": bool(ctl.ready and ctl.ha_ok), "flats": len(ctl.flats),
                    "notFound": sum(1 for fe in ctl.entities.values() if fe.missing),
                    **({"areaProblems": len(ctl.found.problems)} if ctl.found and ctl.found.problems else {}),
                    **({"layout": layout.problem} if layout.problem else {}),
                    **({"screenPage": ctl.screen_page.state} if getattr(ctl, "screen_page", None) else {}),
                    **({"signIn": _sign_in_counts(ctl)} if ctl.signin else {}),
                    "security": {"level": ctl.lockdown.level, "tripwires": ctl.tripwires.status()}}

        ctl.health = health_from_env(ctl.watched, own_state, ha.send)
        asyncio.create_task(ctl.health.run(float(os.environ.get("LUXEIA_HEALTH_FIRST", "300"))))
    if os.environ.get("LUXEIA_BUS"):
        # Given by hand (an engineer's override): used as it is
        from .bus import FloorBus

        bus = FloorBus(ctl, os.environ["LUXEIA_BUS"], os.environ.get("LUXEIA_VERSION", ""))
        asyncio.create_task(bus.run())
        log.info("On the site bus at %s", os.environ["LUXEIA_BUS"].split("@")[-1])
    elif ctl.watched:
        # Joins the building's site bus by itself, with its set-up code (join.py)
        asyncio.create_task(join_and_run(ctl, Path(data)))
    else:
        log.warning("Not on the site bus: put this floor's Luxeia set-up code in the add-on's configuration. Its flats keep running on their own")
    # Home Assistant's own sign-in blocking, kept safe for the flats' screens (signin.py)
    from .signin import SignIn

    async def blocked(ip: str, count: int) -> None:
        fid = ctl.screen_flat(ip)
        where = f"flat {fid}'s screen" if fid else f"{ip}, an address on the building network"
        if fid:
            ctl.store.audit(fid, f"Home Assistant blocked this flat's screen after {count} wrong sign-ins typed on it", by="system")
        ctl.tripwires.trip("sign_in", f"Floor {floor}'s Home Assistant blocked {where} after {count} wrong sign-ins", ip)
        for f in list(ctl.flats):
            ctl._refresh(f, ctl.clock())

    # Its blocked addresses are in Home Assistant's folder (ip_bans.yaml), mapped into the add-on
    ha_config = Path(os.environ.get("LUXEIA_HA_CONFIG", "/homeassistant"))
    if ha_config.is_dir():
        ctl.signin = SignIn(ha_config, Path(data), ha, ctl.clock, blocked, ctl.building.timezone)

        def refresh_screens() -> None:
            for f in list(ctl.flats):
                if ctl.store.has_key(f, "screen"):
                    ctl._refresh(f, ctl.clock())

        asyncio.create_task(ctl.signin.run(refresh_screens))
        asyncio.create_task(ctl.signin.keep_applying(ctl.sign_in_attempts))
    else:
        log.warning("Home Assistant's folder isn't in the add-on's view (%s), so its sign-in blocking can't be watched", ha_config)
    wait = 5
    while True:
        try:
            await ha.connect()
            ctl.looked_again = False  # no report figures until the flats have been looked at again
            await ctl.load()
            asyncio.create_task(ctl.look_again())
            if ctl.signin:
                # Each time Home Assistant is back: a change it's trying is confirmed, or one is due
                asyncio.create_task(ctl.signin.apply(ctl.sign_in_attempts()))
            wait = 5
            while ha.connected.is_set():
                await asyncio.sleep(1)
            log.warning("Lost the connection to Home Assistant; reconnecting")
        except HAError as e:
            log.warning("%s; trying again in %ss", e, wait)
        except (OSError, asyncio.TimeoutError) as e:
            log.warning("Home Assistant isn't answering (%s); trying again in %ss", type(e).__name__, wait)
        except Exception:  # noqa: BLE001  (never stop over a surprise: the flats' leak protection depends on this)
            log.exception("Something unexpected went wrong with Home Assistant's connection; trying again in %ss", wait)
        ctl.ha_ok = False
        ctl.ready = False
        await ha.close()
        await asyncio.sleep(wait)
        wait = min(wait * 2, 60)


def _sign_in_counts(ctl) -> dict:
    """For Luxeia's health report: counts only, never an address."""
    st = ctl.signin.status(ctl.screen_flat)
    return {"state": st["state"], "attempts": st["attempts"], "blocked": len(st["blocked"]),
            "screensBlocked": sum(1 for b in st["blocked"] if b["flat"]), "tried": len(st["tried"]),
            # Why it couldn't be set by itself (plain words, never an address), for the admin page's card
            **({"why": st["why"][:300]} if st["state"] in ("hand", "failing") and st["why"] else {})}


REJOIN_AFTER = float(os.environ.get("LUXEIA_REJOIN_AFTER", 180))  # off the site bus this long (seconds): join again, keeping what it has
REJOIN_EVERY = 300   # and then no more often than this, doubling to an hour (each try is a write on
                     # Luxeia's update server, whose free plan allows 1,000 a day across every building)
REJOIN_MOST = 3600
ISOLATE = 3   # luxeia_site/lockdown.py


async def join_and_run(ctl, data: Path) -> None:
    """Joins (or uses what it was given before) and goes on the site bus. If the site bus keeps
    refusing it, or can't be reached for a few minutes (a rebuilt facilities NUC, with new
    passwords or a new certificate; a facilities controller that has just become encrypted),
    it tries joining again, and keeps using what it has until a new join works, so a floor
    without the internet loses nothing."""
    import time

    from .bus import FloorBus
    from .join import Joiner

    joiner = Joiner(data, ctl.floor, ctl.watched)
    ctl.joiner = joiner
    got = await joiner.join()
    while True:
        ctl.store.set_site_key(got["site_key"])
        refused = asyncio.Event()
        bus = FloorBus(ctl, got["bus"], os.environ.get("LUXEIA_VERSION", ""), got.get("cert", ""))
        bus.on_refused = refused.set
        task = asyncio.create_task(bus.run())
        log.info("On the site bus at %s", got["bus"].split("@")[-1])
        new, tried, gap = None, 0.0, REJOIN_EVERY
        while new is None:
            await asyncio.sleep(5)
            if ctl.lockdown.level >= ISOLATE:
                # Isolate: off the site bus, running its flats on its own, until Luxeia ends it
                log.warning("The building is isolated: leaving the site bus; this floor runs its flats on its own")
                bus.stop()
                task.cancel()
                while ctl.lockdown.level >= ISOLATE:
                    await asyncio.sleep(5)
                log.info("Isolation has ended: back on the site bus")
                bus = None
                new = got
                break
            stuck = refused.is_set() or (bus.down_since is not None and time.monotonic() - bus.down_since > REJOIN_AFTER)
            if not stuck:
                gap = REJOIN_EVERY
            elif time.monotonic() - tried > gap:
                tried, gap = time.monotonic(), min(gap * 2, REJOIN_MOST)
                log.warning("The site bus %s: trying to join the building again",
                            "keeps refusing this floor's sign-in" if refused.is_set() else "can't be reached")
                new = await joiner.try_once()
        if bus:
            bus.stop()
            task.cancel()
        got = new


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
