"""The tenants' phone app (docs/tenant-app.md): its own little web server on
its own port (LUXEIA_TENANT_PORT, 8701), so the building's Cloudflare Tunnel
can carry it to the internet without the facilities app. A tenant signs in
with the email on their tenancy and a code, and sees and controls only their
own flat: their floor judges every command exactly as from the flat's screen.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path

from aiohttp import WSMsgType, web

from luxeia_floor.policy import TENANT
from luxeia_floor.state import tenant_view
from luxeia_site.tripwire import decoy_path

from .site import Site

SITE = web.AppKey("site", Site)
APP_DIR = web.AppKey("tenant_app_dir", Path)
APP_BUILD = web.AppKey("tenant_app_build", str)
COOKIE = "luxeia_tenant"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; manifest-src 'self'")
# From one address, per 15 minutes (a phone, or a household behind one router)
PER_ADDRESS = {"code": 20, "sign-in": 40}
ADDRESS_WINDOW = 15 * 60
TRIES = web.AppKey("tenant_tries", dict)
SENDING = web.AppKey("tenant_sending", set)
SENT = "If that email is on a tenancy here, a 6-digit code is on its way to it. It works for 15 minutes."


@web.middleware
async def headers(request: web.Request, handler):
    guard = request.app[SITE].guard
    from luxeia_site.origin import guarded, refused, same_origin
    if guarded(request) and not same_origin(request):
        return refused()
    try:
        if guard and decoy_path(request.path):
            # On the internet, scanners try these all day: counted, never an alarm
            guard.tripwires.counted += 1
            raise web.HTTPNotFound(text="Not found")
        if guard and guard.level >= 2 and request.path.startswith("/api/") and request.path != "/api/here":
            # Lockdown (luxeia_site/lockdown.py): the app is paused; the flat's screen still works
            raise web.HTTPServiceUnavailable(text=json.dumps({"ok": False, "paused": True,
                "error": "The app is paused for now. Your flat's screen still works, and its heating, lights and water carry on as normal."}),
                content_type="application/json")
        response = await handler(request)
    except web.HTTPException as e:
        response = e
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif "Cache-Control" not in response.headers:
        # The app's own files too, or a phone runs an old script after an update (as web.py)
        response.headers["Cache-Control"] = "no-cache"
    if isinstance(response, web.HTTPException) and not isinstance(response, web.HTTPSuccessful):
        raise response
    return response


def _secure(request: web.Request) -> bool:
    return request.secure or request.headers.get("X-Forwarded-Proto", "") == "https"


def _tenant(request: web.Request) -> dict | None:
    site = request.app[SITE]
    return site.tenants.who(request.cookies.get(COOKIE, ""), site.tenancies, site.today())


def _need(request: web.Request) -> dict:
    t = _tenant(request)
    if not t:
        raise web.HTTPUnauthorized(text=json.dumps({"ok": False, "error": "Sign in again."}), content_type="application/json")
    return t


# Each tenancy's share (the security review, 22 December 2026): one student's script could otherwise keep
# their floor, the site controller and the log busy. Far above what a person tapping ever does
LIMITS = {"command": (30, 60), "usage": (12, 60), "push": (10, 3600)}
LIVE_PER_TENANCY = 5
USED = web.AppKey("tenant_used", dict)
LIVE_OPEN = web.AppKey("tenant_live", dict)


def _limit(request: web.Request, t: dict, kind: str) -> None:
    n, seconds = LIMITS[kind]
    used = request.app[USED]
    now = time.monotonic()
    key = (t["tenancy"], kind)
    recent = [s for s in used.get(key, []) if now - s < seconds]
    if len(recent) >= n:
        used[key] = recent
        raise web.HTTPTooManyRequests(text=json.dumps({"ok": False, "error": "That's a lot at once. Wait a moment and try again."}),
                                      content_type="application/json")
    used[key] = recent + [now]
    if len(used) > 5000:
        for k in [k for k, v in used.items() if not v or now - v[-1] > 3600]:
            del used[k]


SMALL = 16 * 1024
REPORT_BYTES = 2_600_000  # a report with three photos, made small on the phone first


async def _body(request: web.Request, limit: int = SMALL) -> dict:
    if request.content_length is None or request.content_length > limit:
        return {}
    try:
        b = await request.json()
    except (ValueError, UnicodeDecodeError):
        b = {}
    return b if isinstance(b, dict) else {}


# --- signing in ---------------------------------------------------------------------
def _address(request: web.Request) -> str:
    """Who's asking: through the building's Cloudflare Tunnel, the phone's own
    address (Cloudflare's header); otherwise the connection's."""
    return request.headers.get("CF-Connecting-IP", "").strip()[:64] or (request.remote or "")


def _too_many(request: web.Request, kind: str) -> bool:
    """True once one address has asked too often lately (the email's own
    limits are in tenants.py; this stops one phone trying many emails)."""
    tries = request.app[TRIES]
    now = time.monotonic()
    for k in [k for k, v in tries.items() if not v or now - v[-1] > ADDRESS_WINDOW]:
        del tries[k]
    key = (kind, _address(request))
    recent = [t for t in tries.get(key, []) if now - t < ADDRESS_WINDOW]
    recent.append(now)
    tries[key] = recent
    return len(recent) > PER_ADDRESS[kind]


async def _send_code(site: Site, email: str, t: dict, code: str) -> None:
    why = await site.tenant_email("code", email, t["flat"], code)
    if why:
        # Not said to the person (it would say whose email is here); it's in the log for facilities
        site.note(f"A sign-in code for the phone app couldn't be sent: {why}", "system", t["flat"])


async def ask_code(request: web.Request) -> web.Response:
    """Always the same answer, as quickly for any email, so nobody can find out
    whose email is on a tenancy: the code is sent after answering."""
    site = request.app[SITE]
    email = str((await _body(request)).get("email") or "").strip()[:120]
    if not EMAIL.match(email):
        return web.json_response({"ok": False, "error": "Give the email address on your tenancy."}, status=422)
    if _too_many(request, "code"):
        return web.json_response({"ok": True, "said": SENT})
    t, code = site.tenants.start(email, site.tenancies, site.today())
    if t and code:
        task = asyncio.get_running_loop().create_task(_send_code(site, email, t, code))
        request.app[SENDING].add(task)
        task.add_done_callback(request.app[SENDING].discard)
    return web.json_response({"ok": True, "said": SENT})


async def give_code(request: web.Request) -> web.Response:
    site = request.app[SITE]
    if _too_many(request, "sign-in"):
        return web.json_response({"ok": False, "error": "Too many tries from here. Wait a few minutes and try again."}, status=429)
    body = await _body(request)
    email = str(body.get("email") or "").strip()[:120]
    token, why = site.tenants.finish(email, str(body.get("code") or "")[:12], site.tenancies, site.today())
    if not token:
        return web.json_response({"ok": False, "error": why}, status=422)
    t = site.tenants.who(token, site.tenancies, site.today())
    site.note("The tenant signed in to the phone app", f"flat {t['flat']}", t["flat"])
    site.tenant_app_changed(t["tenancy"])
    r = web.json_response({"ok": True, "flat": t["flat"]})
    r.set_cookie(COOKIE, token, httponly=True, samesite="Strict", secure=_secure(request), max_age=120 * 86400, path="/")
    return r


async def sign_out(request: web.Request) -> web.Response:
    site = request.app[SITE]
    token = request.cookies.get(COOKIE, "")
    t = site.tenants.who(token, site.tenancies, site.today())
    site.tenants.sign_out(token)
    site.push.forget(site.tenants.hash(token))
    if t:
        site.tenant_app_changed(t["tenancy"])
    r = web.json_response({"ok": True})
    r.del_cookie(COOKIE, path="/")
    return r


async def me(request: web.Request) -> web.Response:
    t = _tenant(request)
    site = request.app[SITE]
    if not t:
        return web.json_response({"ok": False, "building": site.building.name})
    return web.json_response({"ok": True, "flat": t["flat"], "ends": t["ends"], "building": site.building.name,
                              "tz": site.building.timezone, "now": site.clock(), "app": _app(request)})


def _app(request: web.Request) -> dict:
    """The version and the build this controller serves now: a phone on another reloads (app.js)."""
    from luxeia_site.buildstamp import version

    return {"version": version(), "build": request.app.get(APP_BUILD, "")}


# --- their flat ------------------------------------------------------------------------
def _view(site: Site, flat: str) -> dict | None:
    st = site.flats.get(flat)
    if not st:
        return None
    v = tenant_view(st)
    floor = site.building.flat(flat).floor
    v["reachable"] = bool(site.floors.get(floor, {}).get("online")) and not st.get("stale")
    return v


async def flat(request: web.Request) -> web.Response:
    t = _need(request)
    site = request.app[SITE]
    v = _view(site, t["flat"])
    return web.json_response({"ok": True, "flat": v, "now": site.clock(), "tz": site.building.timezone, "app": _app(request)})


async def command(request: web.Request) -> web.Response:
    t = _need(request)
    _limit(request, t, "command")
    site = request.app[SITE]
    body = await _body(request)
    cmd = str(body.get("command") or "")
    if cmd not in TENANT:
        return web.json_response({"ok": False, "error": "That isn't something the app can do."}, status=400)
    result = await site.tenant_command(t["flat"], cmd, body)
    return web.json_response(result, status=200 if result.get("ok") else 422)


# --- alerts on this phone (push.py) ---------------------------------------------------------
async def push_state(request: web.Request) -> web.Response:
    _need(request)
    site = request.app[SITE]
    sub = site.push.mine(site.tenants.hash(request.cookies.get(COOKIE, "")))
    return web.json_response({"ok": True, "key": site.push.public_key(), "on": bool(sub),
                              "prefs": sub["prefs"] if sub else site.push.clean_prefs(None)})


async def push_on(request: web.Request) -> web.Response:
    t = _need(request)
    _limit(request, t, "push")
    site = request.app[SITE]
    body = await _body(request)
    session = site.tenants.hash(request.cookies.get(COOKIE, ""))
    why = site.push.subscribe(session, t["tenancy"], t["flat"], body.get("subscription") or {}, body.get("prefs") or {})
    if why:
        return web.json_response({"ok": False, "error": why}, status=422)
    site.note("The tenant turned on alerts on a phone", f"flat {t['flat']}", t["flat"])
    return web.json_response({"ok": True, "on": True, "prefs": site.push.mine(session)["prefs"]})


async def push_prefs(request: web.Request) -> web.Response:
    _need(request)
    site = request.app[SITE]
    session = site.tenants.hash(request.cookies.get(COOKIE, ""))
    if not site.push.set_prefs(session, (await _body(request)).get("prefs") or {}):
        return web.json_response({"ok": False, "error": "Alerts aren't on for this phone."}, status=409)
    return web.json_response({"ok": True, "prefs": site.push.mine(session)["prefs"]})


async def push_off(request: web.Request) -> web.Response:
    t = _need(request)
    _limit(request, t, "push")
    site = request.app[SITE]
    site.push.forget(site.tenants.hash(request.cookies.get(COOKIE, "")))
    site.note("The tenant turned off alerts on a phone", f"flat {t['flat']}", t["flat"])
    return web.json_response({"ok": True, "on": False})


# --- reporting a problem, and how it's going ---------------------------------------------------
async def report(request: web.Request) -> web.Response:
    t = _need(request)
    site = request.app[SITE]
    if request.content_length is None or request.content_length > REPORT_BYTES:
        return web.json_response({"ok": False, "error": "The photos are too big to send. Try fewer."}, status=413)
    body = await _body(request, REPORT_BYTES)
    job, why = site.tenant_report(t, body)
    if not job:
        return web.json_response({"ok": False, "error": why}, status=422)
    return web.json_response({"ok": True, "reports": site.tenant_reports(t)})


async def reports(request: web.Request) -> web.Response:
    t = _need(request)
    return web.json_response({"ok": True, "reports": request.app[SITE].tenant_reports(t)})


async def usage(request: web.Request) -> web.Response:
    """Their own electricity and water, from the day their tenancy began (never the last tenant's),
    against the building's average occupied flat over the same days."""
    t = _need(request)
    _limit(request, t, "usage")
    site = request.app[SITE]
    days = 30 if request.query.get("days") == "30" else 7
    today = site.today()
    tenancy = next(x for x in site.tenancies if x["id"] == t["tenancy"])
    first = max(today - timedelta(days=days - 1), date.fromisoformat(tenancy["start"]))
    try:
        rep = await site.report(first, today)
    except Exception:  # noqa: BLE001
        return web.json_response({"ok": False, "error": "Your figures can't be worked out right now. Try again later."}, status=503)
    row = next((r for r in rep.get("flats", []) if r["flat"] == t["flat"]), None)
    occ = [r for r in rep.get("flats", []) if r.get("occupied_hours") and r["flat"] != t["flat"] and r.get("kwh") is not None]
    avg = lambda key: round(sum(r[key] or 0 for r in occ) / len(occ), 2) if occ else None  # noqa: E731
    if not row:
        return web.json_response({"ok": True, "first": first.isoformat(), "last": today.isoformat(), "missing": True})
    keep = ("kwh", "cost", "carbon_kg", "litres", "water_cost", "damp_hours", "boost_hours", "heating_hours", "temp_mean")
    # Where their electricity went, from the flat's own meters (only the parts it has)
    went = [["Lights", row.get("lighting")], ["Sockets", row.get("sockets")]]
    went += [[k.replace("_", " ").capitalize(), v] for k, v in (row.get("appliances") or {}).items()]
    went += [["Everything else", row.get("rest")]]
    went = [[k, round(v, 2)] for k, v in went if v]
    return web.json_response({"ok": True, "first": first.isoformat(), "last": today.isoformat(), "days": (today - first).days + 1,
                              **{k: row.get(k) for k in keep},
                              "series": {"kwh": row["series"]["kwh"], "litres": row["series"]["litres"]},
                              "buckets": rep["range"].get("buckets") or [], "period": rep["range"].get("period", "day"),
                              "average": {"kwh": avg("kwh"), "litres": avg("litres")}, "went": went,
                              "missing": bool(rep.get("missing"))})


async def live(request: web.Request) -> web.StreamResponse:
    """Their flat's changes as they happen; closes when their tenancy (or session) ends."""
    t = _need(request)
    site = request.app[SITE]
    open_now = request.app[LIVE_OPEN]
    if open_now.get(t["tenancy"], 0) >= LIVE_PER_TENANCY:
        raise web.HTTPTooManyRequests(text=json.dumps({"ok": False, "error": "This flat has the app open on too many phones at once."}),
                                      content_type="application/json")
    open_now[t["tenancy"]] = open_now.get(t["tenancy"], 0) + 1
    try:
        return await _live(request, t, site)
    finally:
        open_now[t["tenancy"]] -= 1
        if open_now[t["tenancy"]] <= 0:
            open_now.pop(t["tenancy"], None)


async def _live(request: web.Request, t: dict, site) -> web.StreamResponse:
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)

    def listener(kind, data):
        if kind in ("flat", "floor") and (kind == "floor" or data.get("flat") == t["flat"]):
            try:
                queue.put_nowait(kind)
            except asyncio.QueueFull:
                pass

    site.listeners.add(listener)

    async def pump():
        await ws.send_str(json.dumps({"type": "flat", "flat": _view(site, t["flat"]), "now": site.clock()}))
        while True:
            await queue.get()
            if not _tenant(request):
                await ws.close(code=4001, message=b"signed out")
                return
            await ws.send_str(json.dumps({"type": "flat", "flat": _view(site, t["flat"]), "now": site.clock()}))

    task = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.ERROR:
                break
    finally:
        site.listeners.discard(listener)
        task.cancel()
    return ws


# --- the app itself --------------------------------------------------------------------
async def service_worker(request: web.Request) -> web.StreamResponse:
    """The app's service worker (sw.js): it shows alerts sent to the phone while the app is closed.
    Served from the top, so it covers the whole app."""
    return web.FileResponse(request.app[APP_DIR] / "sw.js", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/",
                                                                     "Content-Type": "text/javascript"})


SCREEN_WORDS = web.AppKey("screen_words", Path)
LANG = re.compile(r"^[A-Za-z-]{2,8}\.js$")


async def screen_words(request: web.Request) -> web.StreamResponse:
    """The flat's screen's translations, which the app shares (each sentence translated once)."""
    folder = request.app[SCREEN_WORDS]
    name = request.match_info.get("name", "")
    path = folder / "i18n.js" if not name else (folder / "lang" / name if LANG.match(name) else None)
    if not path or not path.is_file():
        raise web.HTTPNotFound(text="Not found")
    return web.FileResponse(path, headers={"Cache-Control": "no-cache", "Content-Type": "text/javascript"})


async def index(request: web.Request) -> web.StreamResponse:
    from luxeia_site.buildstamp import stamp

    html = (request.app[APP_DIR] / "index.html").read_text()
    return web.Response(text=stamp(html, request.app[APP_BUILD]), content_type="text/html", headers={"Cache-Control": "no-cache"})


async def manifest(request: web.Request) -> web.Response:
    site = request.app[SITE]
    return web.json_response({"name": f"{site.building.name}", "short_name": "My flat", "start_url": "/", "display": "standalone",
                              "background_color": "#161616", "theme_color": "#161616",
                              "icons": [{"src": "/app/mark.svg", "sizes": "any", "type": "image/svg+xml"},
                                        {"src": "/app/icon-192.png", "sizes": "192x192", "type": "image/png"},
                                        {"src": "/app/icon-512.png", "sizes": "512x512", "type": "image/png"}]},
                             content_type="application/manifest+json")


def _app_dir() -> Path | None:
    env = os.environ.get("LUXEIA_TENANT_APP")
    here = Path(__file__).resolve().parent
    for p in ([Path(env)] if env else []) + [here.parent / "tenant", here.parent.parent / "tenant-app"]:
        if (p / "index.html").exists():
            return p
    return None


async def here(request: web.Request) -> web.Response:
    """A word only this controller knows: the site controller asks for it at the app's internet
    address to see that address really reaches this building's app (Site.check_tenant_app)."""
    return web.json_response({"here": request.app[SITE].tenant_word})


def make_tenant_app(site: Site, app_dir: Path | None = None) -> web.Application:
    app = web.Application(client_max_size=REPORT_BYTES, middlewares=[headers])
    app[SITE] = site
    app[TRIES] = {}
    app[SENDING] = set()
    app[USED] = {}
    app[LIVE_OPEN] = {}
    r = app.router
    r.add_post("/api/code", ask_code)
    r.add_post("/api/sign-in", give_code)
    r.add_post("/api/sign-out", sign_out)
    r.add_get("/api/me", me)
    r.add_get("/api/flat", flat)
    r.add_post("/api/command", command)
    r.add_get("/api/usage", usage)
    r.add_get("/api/push", push_state)
    r.add_post("/api/push", push_on)
    r.add_put("/api/push", push_prefs)
    r.add_delete("/api/push", push_off)
    r.add_post("/api/report", report)
    r.add_get("/api/reports", reports)
    r.add_get("/api/live", live)
    r.add_get("/manifest.webmanifest", manifest)
    # The site controller opens this at the app's internet address to see the tunnel works
    r.add_get("/api/here", here)
    folder = app_dir or _app_dir()
    if folder:
        from luxeia_site.buildstamp import fingerprint

        app[APP_DIR] = folder
        app[APP_BUILD] = fingerprint(folder)
        r.add_get("/", index)
        r.add_get("/sw.js", service_worker)
        r.add_static("/app/", folder, follow_symlinks=False)
    words = next((p for p in (folder.parent / "screen", folder.parent / "screen-app") if (p / "i18n.js").exists()), None) if folder else None
    if words:
        app[SCREEN_WORDS] = words
        r.add_get("/screen-words/i18n.js", screen_words)
        r.add_get("/screen-words/lang/{name}", screen_words)
    return app
