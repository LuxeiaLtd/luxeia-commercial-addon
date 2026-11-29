"""The gateway: the only way screens, the site controller and (through it)
phones reach a flat (docs/floor-controller.md › The gateway).

A flat key sees and controls only its own flat; asking for another gets
404, so it can't even find out which flats exist.
"""

from __future__ import annotations

import asyncio
import json
import logging

from aiohttp import WSMsgType, web

from .controller import Controller

log = logging.getLogger(__name__)

CONTROLLER = web.AppKey("controller", Controller)
NOT_FOUND = {"ok": False, "error": "Not found."}


def _caller(request: web.Request) -> dict | None:
    auth = request.headers.get("Authorization", "")
    key = auth[7:].strip() if auth.startswith("Bearer ") else request.query.get("key", "")
    who = request.app[CONTROLLER].store.who(key)
    if not who:
        return None
    return {"role": "facilities" if who["kind"] == "site" else "tenant", "flat": who.get("flat", ""), "kind": who["kind"]}


def _may_see(caller: dict, fid: str) -> bool:
    return caller["role"] == "facilities" or caller["flat"] == fid


def _unauthorised() -> web.Response:
    return web.json_response({"ok": False, "error": "This needs a key."}, status=401)


async def health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


async def my_flat(request: web.Request) -> web.Response:
    c = _caller(request)
    if not c:
        return _unauthorised()
    if c["kind"] != "flat":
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
    by = str(body.get("by") or "") if c["role"] == "facilities" else f"flat {fid}"
    result = await ctl.command(fid, body["command"], body, c["role"], by or "building management")
    return web.json_response(result, status=200 if result["ok"] else 422)


async def flat_key(request: web.Request) -> web.Response:
    """A new key for a flat's screen (site key only); the last one stops at once."""
    c = _caller(request)
    if not c:
        return _unauthorised()
    ctl = request.app[CONTROLLER]
    fid = request.match_info["flat"]
    if c["role"] != "facilities" or fid not in ctl.flats:
        return web.json_response(NOT_FOUND, status=404)
    key = ctl.store.add_key("flat", fid)
    ctl.store.audit(fid, "New screen key made; the old one no longer works", by="site controller")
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


async def live(request: web.Request) -> web.StreamResponse:
    c = _caller(request)
    if not c:
        return _unauthorised()
    ctl = request.app[CONTROLLER]
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)

    def listener(fid: str, _state: dict) -> None:
        if _may_see(c, fid):
            try:
                queue.put_nowait(fid)
            except asyncio.QueueFull:
                pass

    async def pump():
        for fid in sorted(ctl.views):
            if _may_see(c, fid):
                await ws.send_str(json.dumps({"type": "flat", "flat": ctl.view(fid, c["role"])}))
        while True:
            fid = await queue.get()
            # The key may have been replaced (the flat went void): stop at once
            if not _caller(request):
                await ws.close(code=4001, message=b"key replaced")
                return
            v = ctl.view(fid, c["role"])
            if v:
                await ws.send_str(json.dumps({"type": "flat", "flat": v}))

    ctl.listeners.add(listener)
    task = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                fid = data.get("flat") or c["flat"]
                if data.get("type") != "command":
                    continue
                if _may_see(c, fid) and fid in ctl.flats:
                    by = str(data.get("by") or "building management") if c["role"] == "facilities" else f"flat {fid}"
                    result = await ctl.command(fid, str(data.get("command")), data, c["role"], by)
                else:
                    result = NOT_FOUND
                await ws.send_str(json.dumps({"type": "result", "id": data.get("id"), **result}))
    finally:
        ctl.listeners.discard(listener)
        task.cancel()
    return ws


def make_app(controller: Controller) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)
    app[CONTROLLER] = controller
    app.router.add_get("/api/v1/health", health)
    app.router.add_get("/api/v1/flat", my_flat)
    app.router.add_get("/api/v1/flats", all_flats)
    app.router.add_get("/api/v1/flats/{flat}", one_flat)
    app.router.add_post("/api/v1/flats/{flat}/commands", command)
    app.router.add_post("/api/v1/flats/{flat}/key", flat_key)
    app.router.add_get("/api/v1/audit", audit)
    app.router.add_get("/api/v1/live", live)
    return app
