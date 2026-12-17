"""A controller updating its own add-on through Home Assistant's Supervisor
(docs/releases.md › Updating a whole building), as pressing Update does.

  GET  /addons/self/info                   its version, and the store's newest
  POST /store/addons/<slug>/update          {"backup": true}: a backup of the
                                            add-on first, then the update

The Supervisor stops this add-on to update it and starts the new version,
so the call may not answer. Needs the add-on's hassio_role to be "manager"
(config.yaml). The store only offers its newest version, so an update goes
ahead only when that is exactly the version the owner approved.

LUXEIA_SUPERVISOR replaces http://supervisor (the replica's pretend one).
"""

from __future__ import annotations

import asyncio
import os

import aiohttp

SUPERVISOR = os.environ.get("LUXEIA_SUPERVISOR", "http://supervisor")


class UpdateError(Exception):
    pass


def _url(path: str) -> str:
    return os.environ.get("LUXEIA_SUPERVISOR", SUPERVISOR).rstrip("/") + path


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.environ.get('SUPERVISOR_TOKEN', '')}"}


async def info(http: aiohttp.ClientSession) -> dict:
    """{slug, version, version_latest, update_available}"""
    try:
        async with http.get(_url("/addons/self/info"), headers=_headers()) as r:
            body = await r.json(content_type=None)
            if r.status != 200 or (body or {}).get("result") != "ok":
                raise UpdateError(f"the Supervisor answered {r.status}: {(body or {}).get('message', '')}".rstrip(": "))
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        raise UpdateError(f"couldn't ask the Supervisor ({type(e).__name__})") from e
    d = body.get("data") or {}
    return {k: d.get(k) for k in ("slug", "version", "version_latest", "update_available")}


async def ready_for(http: aiohttp.ClientSession, version: str) -> dict | None:
    """This add-on's info if it can update to `version` now; None if it's already on it. Raises UpdateError."""
    me = await info(http)
    if me["version"] == version:
        return None
    if me["version_latest"] != version:
        raise UpdateError(f"the add-on store has {me['version_latest'] or 'nothing newer'}, not {version}: it hasn't been published yet")
    return me


async def start(http: aiohttp.ClientSession, me: dict) -> None:
    """Asks the Supervisor to update this add-on (a backup of it first). It stops us to do it."""
    try:
        async with http.post(_url(f"/store/addons/{me['slug']}/update"), json={"backup": True}, headers=_headers(),
                             timeout=aiohttp.ClientTimeout(total=20)) as r:
            if r.status not in (200, 202):
                body = await r.json(content_type=None)
                raise UpdateError(f"the Supervisor refused the update ({r.status}: {(body or {}).get('message', '')})")
    except asyncio.TimeoutError:
        pass  # the Supervisor is stopping us to update: expected
    except aiohttp.ClientError:
        pass  # likewise


async def update_to(http: aiohttp.ClientSession, version: str) -> str:
    """Updates this add-on to `version`; "" if it's already on it. Raises UpdateError."""
    me = await ready_for(http, version)
    if not me:
        return ""
    await start(http, me)
    return version
