"""The gateway: the only way screens, the site controller and (through it)
phones reach a flat (docs/floor-controller.md › The gateway).

A flat key sees and controls only its own flat; asking for another gets
404, so it can't even find out which flats exist.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path

from aiohttp import WSMsgType, web

from luxeia_site.tripwire import decoy_path

from .controller import Controller

log = logging.getLogger(__name__)

CONTROLLER = web.AppKey("controller", Controller)
NOT_FOUND = {"ok": False, "error": "Not found."}


def _caller(request: web.Request) -> dict | None:
    auth = request.headers.get("Authorization", "")
    key = auth[7:].strip() if auth.startswith("Bearer ") else ""
    who = request.app[CONTROLLER].store.who(key)
    if not who:
        return None
    return {"role": "facilities" if who["kind"] == "site" else "tenant", "flat": who.get("flat", ""), "kind": who["kind"]}


def _acts_as(caller: dict) -> str:
    """Who a command is judged as: a flat's screen works whether or not anyone lives there (staff
    use it in an empty flat too); a tenant's own key only while they do."""
    return "screen" if caller.get("kind") == "screen" else caller["role"]


def _may_see(caller: dict, fid: str) -> bool:
    return caller["role"] == "facilities" or caller["flat"] == fid


def _unauthorised() -> web.Response:
    return web.json_response({"ok": False, "error": "This needs a key."}, status=401)


async def health(request: web.Request) -> web.Response:
    """Anyone on the network hears only whether it's running and ready (for the watchdog and
    the commissioning check); what's wrong and its set-up need this floor's key."""
    ctl = request.app[CONTROLLER]
    out = {"ok": True, "ready": ctl.ready and ctl.ha_ok}
    c = _caller(request)
    if c and c["role"] == "facilities":
        watched = getattr(ctl, "watched", None)
        out["watched"] = watched.status() if watched else {"set_up": False, "problem": "no set-up code"}
    return web.json_response(out)


async def my_flat(request: web.Request) -> web.Response:
    c = _caller(request)
    if not c:
        return _unauthorised()
    if c["kind"] not in ("flat", "screen"):
        return web.json_response(NOT_FOUND, status=404)
    v = request.app[CONTROLLER].view(c["flat"], c["role"])
    return web.json_response(v) if v else web.json_response(NOT_FOUND, status=404)


async def all_flats(request: web.Request) -> web.Response:
    c = _caller(request)
    if not c:
        return _unauthorised()
    if c["role"] != "facilities":
        return web.json_response(NOT_FOUND, status=404)
    ctl = request.app[CONTROLLER]
    return web.json_response({"flats": [ctl.view(f, "facilities") for f in sorted(ctl.views)]})


async def one_flat(request: web.Request) -> web.Response:
    c = _caller(request)
    if not c:
        return _unauthorised()
    fid = request.match_info["flat"]
    v = request.app[CONTROLLER].view(fid, c["role"]) if _may_see(c, fid) else None
    return web.json_response(v) if v else web.json_response(NOT_FOUND, status=404)


async def command(request: web.Request) -> web.Response:
    c = _caller(request)
    if not c:
        return _unauthorised()
    fid = request.match_info["flat"]
    ctl = request.app[CONTROLLER]
    if not _may_see(c, fid) or fid not in ctl.flats:
        return web.json_response(NOT_FOUND, status=404)
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return web.json_response({"ok": False, "error": "That request couldn't be read."}, status=400)
    if not isinstance(body, dict) or not isinstance(body.get("command"), str):
        return web.json_response({"ok": False, "error": "That request couldn't be read."}, status=400)
    # The site controller sends nothing here (everything goes over the site bus), so a command
    # with this floor's facilities key is an engineer's tool: the name it gives is noted as
    # its say-so, never as a person's own entry (the pen test, 2 December 2026)
    given = re.sub(r"\s+", " ", str(body.get("by") or "")).strip()[:60]
    by = (f"{given} (with this floor's key)" if given else "this floor's facilities key") if c["role"] == "facilities" else f"flat {fid}"
    result = await ctl.command(fid, body["command"], body, _acts_as(c), by or "building management")
    return web.json_response(result, status=200 if result["ok"] else 422)


async def pair_start(request: web.Request) -> web.Response:
    """A screen with no key asks for a set-up code to show (no key needed:
    the code does nothing until facilities type it in for a flat)."""
    p = request.app[CONTROLLER].new_pairing(request.remote or "")
    if not p:
        return web.json_response({"ok": False, "error": "Too many screens are waiting to be set up. Try again in a few minutes."}, status=429)
    return web.json_response({"ok": True, **p})


async def pair_wait(request: web.Request) -> web.Response:
    """The waiting screen asks every few seconds: still waiting, or its key."""
    p = request.app[CONTROLLER].pairing(request.match_info["token"])
    if p is None:
        return web.json_response({"ok": False, "status": "expired"}, status=404)
    return web.json_response({"ok": True, **p})


async def flat_key(request: web.Request) -> web.Response:
    """A new flat key (lxf_), for an engineer's tool, with this floor's facilities key; the last
    one stops at once. Screens get their own key (lxd_) by their set-up code instead, and the
    students' app goes through the site controller over the bus, with no key here."""
    c = _caller(request)
    if not c:
        return _unauthorised()
    ctl = request.app[CONTROLLER]
    fid = request.match_info["flat"]
    if c["role"] != "facilities" or fid not in ctl.flats:
        return web.json_response(NOT_FOUND, status=404)
    key = ctl.store.add_key("flat", fid)
    ctl.store.audit(fid, "New flat key made for an engineer's tool; the old one no longer works", by="this floor's facilities key")
    ctl.poke(fid)  # live connections check their key now, so the old screen stops at once
    return web.json_response({"ok": True, "key": key})


async def audit(request: web.Request) -> web.Response:
    c = _caller(request)
    if not c:
        return _unauthorised()
    if c["role"] != "facilities":
        return web.json_response(NOT_FOUND, status=404)
    try:
        since = float(request.query.get("since", 0))
    except ValueError:
        since = 0
    return web.json_response({"entries": request.app[CONTROLLER].store.read_audit(since, request.query.get("flat"))})


def _who(store, key: str) -> dict | None:
    who = store.who(key)
    if not who:
        return None
    return {"role": "facilities" if who["kind"] == "site" else "tenant", "flat": who.get("flat", ""), "kind": who["kind"]}


AUTH_SECONDS = 10


async def live(request: web.Request) -> web.StreamResponse:
    """Every change to the flat(s) the key may see, and commands back.

    A browser can't send a header on a WebSocket, so the key comes as the
    first message ({"type": "auth", "key": "…"}); never in the address, where
    it could end up in a log. Close codes: 4003 no or wrong key, 4001
    the key was replaced (the flat changed hands) while connected.
    """
    ctl = request.app[CONTROLLER]
    auth = request.headers.get("Authorization", "")
    key = auth[7:].strip() if auth.startswith("Bearer ") else ""
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    if not key:
        try:
            first = await ws.receive(timeout=AUTH_SECONDS)
            data = json.loads(first.data) if first.type == WSMsgType.TEXT else {}
            key = str(data.get("key") or "") if data.get("type") == "auth" else ""
        except (asyncio.TimeoutError, ValueError, TypeError, AttributeError):
            key = ""
    c = _who(ctl.store, key)
    if not c:
        await ws.close(code=4003, message=b"no key")
        return ws
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)
    request.app[SOCKETS].add(ws)
    # A flat's screen: noted as connected, and from where (its alerts: not connected, or wrong
    # Home Assistant sign-ins typed on it: controller.screen_facts)
    screen = c["flat"] if c.get("kind") == "screen" else ""
    if screen:
        ctl.screen_open(screen, request.remote or "")

    def message(fid: str) -> str | None:
        v = ctl.view(fid, c["role"])
        return json.dumps({"type": "flat", "flat": v, "now": ctl.clock(), "tz": ctl.building.timezone}) if v else None

    def listener(fid: str, _state: dict) -> None:
        if _may_see(c, fid):
            try:
                queue.put_nowait(fid)
            except asyncio.QueueFull:
                pass

    async def pump():
        await ws.send_str(json.dumps({"type": "hello", "role": c["role"], "flat": c["flat"], "now": ctl.clock(), "tz": ctl.building.timezone,
                                      "build": request.app.get(BUILD, "")}))
        for fid in sorted(ctl.views):
            if _may_see(c, fid) and (m := message(fid)):
                await ws.send_str(m)
        while True:
            fid = await queue.get()
            # The key may have been replaced (the flat went void): stop at once
            if not ctl.store.who(key):
                await ws.close(code=4001, message=b"key replaced")
                return
            if m := message(fid):
                await ws.send_str(m)

    ctl.listeners.add(listener)
    task = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("type") == "energy":
                # The screen's Energy page: this flat's figures, against the floor's average flat
                from . import energy

                figs = await energy.for_flat(ctl, c["flat"]) if c.get("flat") else {"ok": False, "error": "Only a flat's screen has figures."}
                await ws.send_str(json.dumps({"type": "energy", "id": data.get("id"), **figs}))
                continue
            if not isinstance(data, dict) or data.get("type") != "command":
                continue
            if not ctl.store.who(key):
                await ws.close(code=4001, message=b"key replaced")
                break
            fid = data.get("flat") or c["flat"]
            if _may_see(c, fid) and fid in ctl.flats:
                by = str(data.get("by") or "building management") if c["role"] == "facilities" else f"flat {fid}"
                result = await ctl.command(fid, str(data.get("command")), data, _acts_as(c), by)
            else:
                result = NOT_FOUND
            await ws.send_str(json.dumps({"type": "result", "id": data.get("id"), **result}))
    finally:
        if screen:
            ctl.screen_closed(screen)
        request.app[SOCKETS].discard(ws)
        ctl.listeners.discard(listener)
        task.cancel()
    return ws


SOCKETS = web.AppKey("sockets", set)


async def close_sockets(app: web.Application) -> None:
    """On shutdown: tell every screen, so it reconnects rather than waits."""
    for ws in list(app[SOCKETS]):
        await ws.close(code=1001, message=b"going away")


# --- the in-flat screen app (screen-app/), served to the flats' Wall Displays ---

SCREEN_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
              "font-src 'self'; connect-src 'self'; frame-ancestors {ancestors}; base-uri 'none'; form-action 'none'")
HOSTNAME = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")


def screen_csp(request: web.Request) -> str:
    """Only a page on this same NUC may show the screen in a frame: its Home Assistant's
    (screen_page.py, at :80/local/luxeia-screen/), as a Wall Display opens only those."""
    host = (request.host or "").rsplit(":", 1)[0] if not (request.host or "").startswith("[") else ""
    ancestors = f"'self' http://{host}:* https://{host}:*" if HOSTNAME.match(host) else "'self'"
    return SCREEN_CSP.format(ancestors=ancestors)


def _screen_folder() -> Path | None:
    env = os.environ.get("LUXEIA_SCREEN")
    for p in ([Path(env)] if env else []) + [Path(__file__).resolve().parent.parent / "screen",
                                           Path(__file__).resolve().parent.parent.parent / "screen-app"]:
        if (p / "index.html").exists():
            return p
    return None


@web.middleware
async def security_headers(request: web.Request, handler):
    tw = getattr(request.app[CONTROLLER], "tripwires", None)
    if tw:
        # Tripwires (luxeia_site/tripwire.py): the addresses attackers' tools try, and the decoy key
        auth = request.headers.get("Authorization", "")
        if decoy_path(request.path):
            tw.trip("page", f"Someone asked the floor's gateway for {request.path[:60]}", request.remote or "")
            return web.Response(status=404, text="Not found")
        if auth.startswith("Bearer ") and tw.is_decoy_key(auth[7:].strip()):
            tw.trip("key", "Someone used the decoy facilities key (it's only in a file on the NUC)", request.remote or "")
            return web.json_response(NOT_FOUND, status=401)
    response = await handler(request)
    if request.path.startswith("/screen"):
        response.headers["Content-Security-Policy"] = screen_csp(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Every file is checked each time it's loaded (a quick "not changed" over the building network):
        # kept for an hour, a Wall Display ran the new page with the old script after an update and
        # drew only the cards' outlines (the owner's Flat 10, 22 December 2026)
        response.headers["Cache-Control"] = "no-cache"
    return response


def screen_build(folder: Path) -> str:
    """The screen's files' fingerprint: a screen running another build reloads (screen.js)."""
    import hashlib

    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file() and "tests" not in p.relative_to(folder).parts:
            h.update(str(p.relative_to(folder)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


async def screen_index(request: web.Request) -> web.StreamResponse:
    html = (request.app[SCREEN] / "index.html").read_text()
    html = html.replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n  <meta name="luxeia-build" content="{request.app[BUILD]}">', 1)
    return web.Response(text=html, content_type="text/html")


async def to_screen(request: web.Request) -> web.StreamResponse:
    raise web.HTTPFound("/screen/")


SCREEN = web.AppKey("screen", Path)
BUILD = web.AppKey("build", str)


def make_app(controller: Controller, screen: Path | None = None) -> web.Application:
    app = web.Application(client_max_size=64 * 1024, middlewares=[security_headers])
    app[CONTROLLER] = controller
    app[SOCKETS] = set()
    app.on_shutdown.append(close_sockets)
    folder = screen or _screen_folder()
    if folder:
        app[SCREEN] = folder
        app[BUILD] = screen_build(folder)
        app.router.add_get("/", to_screen)
        app.router.add_get("/screen", to_screen)
        app.router.add_get("/screen/", screen_index)
        app.router.add_static("/screen/", folder, follow_symlinks=False)
    app.router.add_get("/api/v1/health", health)
    app.router.add_get("/api/v1/flat", my_flat)
    app.router.add_get("/api/v1/flats", all_flats)
    app.router.add_get("/api/v1/flats/{flat}", one_flat)
    app.router.add_post("/api/v1/flats/{flat}/commands", command)
    app.router.add_post("/api/v1/flats/{flat}/key", flat_key)
    app.router.add_post("/api/v1/pair", pair_start)
    app.router.add_get("/api/v1/pair/{token}", pair_wait)
    app.router.add_get("/api/v1/audit", audit)
    app.router.add_get("/api/v1/live", live)
    return app
