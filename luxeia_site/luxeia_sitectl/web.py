"""The site controller's web side: staff sign-in, the facilities app's API
and live updates, and the facilities app itself (facilities-app/)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from aiohttp import WSMsgType, web

from luxeia_site import settings as site_settings

from .notify import ALERT_NAMES, payload
from .site import Site
from .staff import Staff

SITE = web.AppKey("site", Site)
STAFF = web.AppKey("staff", Staff)
APP_DIR = web.AppKey("app_dir", Path)
COOKIE = "luxeia_session"
FACILITIES = {"lights.set", "lights.all", "heating.set", "ventilation.boost", "ventilation.cancel_boost",
              "heating.override", "ventilation.override", "water.close", "water.reopen", "screen.pair", "screen.stop"}
NEEDS_REASON = {"heating.override", "ventilation.override", "water.close", "water.reopen"}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _who(request: web.Request) -> dict | None:
    return request.app[STAFF].who(request.cookies.get(COOKIE, ""))


def _need(request: web.Request) -> dict:
    who = _who(request)
    if not who:
        raise web.HTTPUnauthorized(text=json.dumps({"ok": False, "error": "Sign in first."}), content_type="application/json")
    return who


@web.middleware
async def headers(request: web.Request, handler):
    response = await handler(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif request.path.endswith(("/", ".html")):
        response.headers["Cache-Control"] = "no-cache"
    return response


async def sign_in(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except ValueError:
        body = {}
    token, error = request.app[STAFF].sign_in(body.get("email"), body.get("password"))
    if error:
        return web.json_response({"ok": False, "error": error}, status=401)
    who = request.app[STAFF].who(token)
    request.app[SITE].note("Signed in to the facilities app", who["name"])
    r = web.json_response({"ok": True, "me": who})
    r.set_cookie(COOKIE, token, httponly=True, samesite="Strict", secure=request.secure, max_age=12 * 3600, path="/")
    return r


def _report_dates(request: web.Request) -> tuple:
    from datetime import date, timedelta

    site = request.app[SITE]
    today = site.today()
    try:
        first = date.fromisoformat(request.query.get("from", ""))
        last = date.fromisoformat(request.query.get("to", ""))
    except ValueError:
        first, last = today - timedelta(days=6), today
    if last < first:
        first, last = last, first
    last = min(last, today)
    first = max(first, last - timedelta(days=3 * 365))
    return first, last


async def get_report(request: web.Request) -> web.Response:
    _need(request)
    first, last = _report_dates(request)
    return web.json_response({"ok": True, "report": await request.app[SITE].report(first, last)})


async def get_report_csv(request: web.Request) -> web.Response:
    from . import reports

    who = _need(request)
    site = request.app[SITE]
    first, last = _report_dates(request)
    table = request.match_info["table"]
    if table not in ("flats", "periods", "alerts"):
        raise web.HTTPNotFound()
    report = await site.report(first, last)
    if table == "flats":
        text = reports.csv_flats(report)
    elif table == "periods":
        text = reports.csv_periods(report, site.building.timezone)
    else:
        text = reports.csv_alerts(site.alert_history, report["range"]["start"], report["range"]["end"], site.building.timezone)
    site.note(f"Downloaded the {table} report for {first.isoformat()} to {last.isoformat()}", who["name"])
    name = f"{site.building.key.replace('/', '-')}-{table}-{first.isoformat()}-to-{last.isoformat()}.csv"
    # A byte-order mark, so Excel reads £ and ° properly
    return web.Response(body=("\ufeff" + text).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _updates(request: web.Request):
    u = getattr(request.app[SITE], "updates", None)
    if not u:
        raise web.HTTPServiceUnavailable(text=json.dumps({"ok": False, "error": "Luxeia's updates aren't set up on this building yet (its set-up code)."}),
                                         content_type="application/json")
    return u


async def get_updates(request: web.Request) -> web.Response:
    _need(request)
    return web.json_response({"ok": True, **_updates(request).status()})


async def put_updates_hold(request: web.Request) -> web.Response:
    who = _need(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    error = _updates(request).hold(body.get("until"), str(body.get("reason") or ""), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=400)
    return web.json_response({"ok": True, **_updates(request).status()})


async def post_updates_retry(request: web.Request) -> web.Response:
    who = _need(request)
    _updates(request).retry(who["name"])
    return web.json_response({"ok": True, **_updates(request).status()})


async def sign_out(request: web.Request) -> web.Response:
    request.app[STAFF].sign_out(request.cookies.get(COOKIE, ""))
    r = web.json_response({"ok": True})
    r.del_cookie(COOKIE, path="/")
    return r


async def me(request: web.Request) -> web.Response:
    who = _who(request)
    return web.json_response({"ok": bool(who), "me": who})


async def building(request: web.Request) -> web.Response:
    _need(request)
    site = request.app[SITE]
    return web.json_response({**site.snapshot(), "tenancies": site.tenancies})


async def command(request: web.Request) -> web.Response:
    who = _need(request)
    fid = request.match_info["flat"]
    try:
        body = await request.json()
    except ValueError:
        return web.json_response({"ok": False, "error": "That request couldn't be read."}, status=400)
    cmd = str(body.get("command") or "")
    if cmd not in FACILITIES:
        return web.json_response({"ok": False, "error": "That isn't something this can do."}, status=400)
    if cmd in NEEDS_REASON and not str(body.get("reason") or "").strip() and not (cmd.endswith("override") and body.get("target") is None and body.get("max") is None and body.get("mode") is None):
        return web.json_response({"ok": False, "error": "Say why, for the log."}, status=422)
    result = await request.app[SITE].command(fid, cmd, body, who["name"])
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def save_tenancy(request: web.Request) -> web.Response:
    who = _need(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if request.match_info.get("id"):
        body["id"] = request.match_info["id"]
        if not any(t["id"] == body["id"] for t in request.app[SITE].tenancies):
            return web.json_response({"ok": False, "error": "That tenancy isn't here any more."}, status=404)
    t, error = request.app[SITE].save_tenancy(body, who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return web.json_response({"ok": True, "tenancy": t})


async def remove_tenancy(request: web.Request) -> web.Response:
    who = _need(request)
    ok = request.app[SITE].remove_tenancy(request.match_info["id"], who["name"])
    return web.json_response({"ok": ok}, status=200 if ok else 404)


async def get_settings(request: web.Request) -> web.Response:
    _need(request)
    site = request.app[SITE]
    return web.json_response({"schema": site_settings.SCHEMA, "values": {x["path"]: site_settings.get(site.settings(), x["path"]) for x in site_settings.SCHEMA},
                              "defaults": {x["path"]: site_settings.get(site.default_settings, x["path"]) for x in site_settings.SCHEMA}})


async def put_settings(request: web.Request) -> web.Response:
    who = _need(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    problems = request.app[SITE].save_settings(body.get("values") or {}, who["name"])
    if problems:
        return web.json_response({"ok": False, "error": " ".join(problems)}, status=422)
    return await get_settings(request)


async def get_notify(request: web.Request) -> web.Response:
    _need(request)
    site = request.app[SITE]
    return web.json_response({"rules": site.notifier.rules, "options": site.notifier.options, "names": ALERT_NAMES,
                              "phones": site.phone_list(), "connected": bool(site.phones and site.phones.connected),
                              "error": site.phones.error if site.phones else "Phone alerts need the facilities NUC's Home Assistant."})


async def put_notify(request: web.Request) -> web.Response:
    who = _need(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    error = request.app[SITE].save_notify(body.get("rules"), body.get("options"), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return await get_notify(request)


async def test_notify(request: web.Request) -> web.Response:
    who = _need(request)
    site = request.app[SITE]
    body = await request.json()
    phone = str(body.get("phone") or "")
    if not site.phones or not site.phones.connected:
        return web.json_response({"ok": False, "error": "The facilities NUC's Home Assistant isn't answering, so nothing can be sent."}, status=422)
    if phone not in site.phone_list():
        return web.json_response({"ok": False, "error": "That phone isn't signed in to the facilities NUC's Home Assistant."}, status=422)
    error = await site.phones.send(phone, payload({"title": "Test from the facilities app", "message": f"{who['name']} sent this to check phone alerts reach this phone.",
                                                    "tag": f"luxeia-test-{int(site.clock())}", "critical": bool(body.get("critical")), "actions": []}))
    if error:
        return web.json_response({"ok": False, "error": f"Home Assistant couldn't send it: {error}"}, status=422)
    site.note(f"Test phone alert sent to {site.phone_list()[phone]}", who["name"])
    return web.json_response({"ok": True})


async def on_it(request: web.Request) -> web.Response:
    who = _need(request)
    body = await request.json()
    site = request.app[SITE]
    if not await site.on_it(str(body.get("key") or ""), who["name"]):
        return web.json_response({"ok": False, "error": "That alert has already cleared."}, status=404)
    return web.json_response({"ok": True})


async def audit(request: web.Request) -> web.Response:
    _need(request)
    flat = request.query.get("flat")
    entries = [e for e in request.app[SITE].log if not flat or e.get("flat") == flat]
    return web.json_response({"entries": entries[-500:][::-1]})


async def live(request: web.Request) -> web.StreamResponse:
    _need(request)
    site = request.app[SITE]
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    queue: asyncio.Queue = asyncio.Queue(maxsize=2000)

    def listener(kind, data):
        try:
            queue.put_nowait((kind, data))
        except asyncio.QueueFull:
            pass

    site.listeners.add(listener)

    async def pump():
        while True:
            kind, data = await queue.get()
            if not _who(request):
                await ws.close(code=4001, message=b"signed out")
                return
            await ws.send_str(json.dumps({"type": kind, "data": data, "now": site.clock()}))

    task = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.ERROR:
                break
    finally:
        site.listeners.discard(listener)
        task.cancel()
    return ws


async def index(request: web.Request) -> web.StreamResponse:
    return web.FileResponse(request.app[APP_DIR] / "index.html")


def _app_dir() -> Path | None:
    env = os.environ.get("LUXEIA_FACILITIES_APP")
    here = Path(__file__).resolve().parent
    for p in ([Path(env)] if env else []) + [here.parent / "facilities", here.parent.parent / "facilities-app"]:
        if (p / "index.html").exists():
            return p
    return None


def make_app(site: Site, staff: Staff, app_dir: Path | None = None) -> web.Application:
    app = web.Application(client_max_size=64 * 1024, middlewares=[headers])
    app[SITE] = site
    app[STAFF] = staff
    app.router.add_post("/api/sign-in", sign_in)
    app.router.add_post("/api/sign-out", sign_out)
    app.router.add_get("/api/me", me)
    app.router.add_get("/api/building", building)
    app.router.add_post("/api/flats/{flat}/command", command)
    app.router.add_post("/api/tenancies", save_tenancy)
    app.router.add_put("/api/tenancies/{id}", save_tenancy)
    app.router.add_delete("/api/tenancies/{id}", remove_tenancy)
    app.router.add_get("/api/log", audit)
    app.router.add_get("/api/settings", get_settings)
    app.router.add_put("/api/settings", put_settings)
    app.router.add_get("/api/notify", get_notify)
    app.router.add_put("/api/notify", put_notify)
    app.router.add_post("/api/notify/test", test_notify)
    app.router.add_post("/api/alerts/on-it", on_it)
    app.router.add_get("/api/live", live)
    app.router.add_get("/api/reports", get_report)
    app.router.add_get("/api/updates", get_updates)
    app.router.add_put("/api/updates/hold", put_updates_hold)
    app.router.add_post("/api/updates/retry", post_updates_retry)
    app.router.add_get("/api/reports/{table}.csv", get_report_csv)
    folder = app_dir or _app_dir()
    if folder:
        app[APP_DIR] = folder
        app.router.add_get("/", index)
        app.router.add_static("/app/", folder, follow_symlinks=False)
    return app
