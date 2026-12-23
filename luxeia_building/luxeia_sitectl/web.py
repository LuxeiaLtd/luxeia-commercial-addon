"""The site controller's web side: staff sign-in, the facilities app's API
and live updates, and the facilities app itself (facilities-app/).

Every request is checked against the signed-in person's rights and floors
(staff.py, docs/staff-and-jobs.md): what someone can't see is left out here,
before it reaches their browser, and what they can't do is refused here."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from luxeia_site import settings as site_settings
from luxeia_site.tripwire import decoy_name, decoy_path

from . import jobs as jb
from .notify import ALERT_NAMES, payload
from . import tenancies as tn
from .messages import LEVELS

from .site import TENANT_CHECK_WORDS, Site
from .staff import RIGHTS, Staff

log = logging.getLogger(__name__)

SITE = web.AppKey("site", Site)
STAFF = web.AppKey("staff", Staff)
APP_DIR = web.AppKey("app_dir", Path)
APP_BUILD = web.AppKey("app_build", str)
FIRST_CODE = web.AppKey("first_code", str)
COOKIE = "luxeia_session"
# The facilities app from outside the building (remote.py): the port only the tunnel uses
REMOTE = web.AppKey("remote", object)
REMOTE_PORTS = web.AppKey("remote_ports", set)
# On a request through the tunnel: the email Cloudflare Access checked
REMOTE_EMAIL = web.RequestKey("luxeia_remote", str) if hasattr(web, "RequestKey") else "luxeia_remote"
# Each command facilities can send, and the right it needs (staff.py)
FACILITIES = {"lights.set": "control", "lights.all": "control", "heating.set": "control", "ventilation.boost": "control",
              "ventilation.cancel_boost": "control", "heating.override": "control", "ventilation.override": "control",
              "water.close": "water", "water.reopen": "water", "screen.pair": "screens", "screen.stop": "screens",
              "maintenance.start": "control", "maintenance.end": "control",
              "ventilation.purge": "control", "ventilation.cancel_purge": "control", "ventilation.bypass": "control",
              "towel_rail.on": "control", "towel_rail.more": "control", "towel_rail.off": "control", "away.start": "control", "away.end": "control",
              "heater.set": "control", "towel_rail.set": "control", "heater.power": "control"}
NEEDS_REASON = {"heating.override", "ventilation.override", "water.close", "water.reopen", "maintenance.start", "ventilation.bypass"}
CANT = "Your account can't do that. Whoever looks after staff accounts can change what you can do."

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _who(request: web.Request) -> dict | None:
    who = request.app[STAFF].who(request.cookies.get(COOKIE, ""))
    guard = request.app[SITE].guard
    if who and guard and not _allowed_in(who, guard.level):
        return None
    return who


# Lockdown (luxeia_site/lockdown.py): who can still sign in, and what's frozen
LOCKDOWN_ROLES = {"owner", "manager"}
FROZEN = {"settings", "staff", "updates"}


def _allowed_in(who: dict, level: int) -> bool:
    if level >= 2:
        return who["role"] in LOCKDOWN_ROLES
    return not (level >= 1 and who["role"] == "contractor")


def _lockdown_name(request: web.Request) -> str:
    guard = request.app[SITE].guard
    from luxeia_site.lockdown import NAMES
    return NAMES[guard.level] if guard else ""


def _refuse(status: int, error: str):
    if status == 413:
        raise web.HTTPRequestEntityTooLarge(max_size=PHOTOS_BODY, actual_size=0, text=json.dumps({"ok": False, "error": error}),
                                            content_type="application/json")
    cls = {401: web.HTTPUnauthorized, 403: web.HTTPForbidden, 404: web.HTTPNotFound}[status]
    raise cls(text=json.dumps({"ok": False, "error": error}), content_type="application/json")


MAY_BEFORE_NEW_PASSWORD = {"/api/me", "/api/me/password", "/api/sign-out"}


def _need(request: web.Request, *rights: str) -> dict:
    """The signed-in person, who must have every right given."""
    who = _who(request)
    if not who:
        _refuse(401, "Sign in first.")
    # A temporary password works only to choose your own (the security review, 22 December 2026:
    # the page asked, the API didn't)
    if who.get("must_change") and request.path not in MAY_BEFORE_NEW_PASSWORD:
        _refuse(403, "Choose your own password first.")
    if any(r not in who["rights"] for r in rights):
        _counted(request)
        _refuse(403, CANT)
    guard = request.app[SITE].guard
    if guard and guard.level and FROZEN & set(rights) and request.method not in ("GET", "HEAD"):
        _counted(request)
        _refuse(403, f"That's frozen while the building is in {_lockdown_name(request)}. Luxeia ends it.")
    return who


def _counted(request: web.Request) -> None:
    guard = request.app[SITE].guard
    if guard and guard.level:
        guard.counts["refused"] += 1


SMALL_BODY = 64 * 1024
PHOTOS_BODY = 4_200_000  # up to five photos, made small in the browser first


async def _body(request: web.Request, limit: int = SMALL_BODY) -> dict:
    if request.content_length is not None and request.content_length > limit:
        _refuse(413, "That's too big to send. Try fewer photos.")
    try:
        b = await request.json()
    except ValueError:
        return {}
    return b if isinstance(b, dict) else {}


# --- what each person can see: their floors, or a contractor's job flats -----------
def visible_flats(site: Site, who: dict) -> set[str]:
    scope = set(who.get("scope") or [])
    in_scope = {f.id for f in site.building.flats if not scope or f.floor in scope}
    if "view" in who["rights"]:
        return in_scope
    return site.jobs.flats_for(who["email"]) & in_scope


def visible_floors(site: Site, who: dict) -> set[str]:
    if "view" in who["rights"]:
        scope = set(who.get("scope") or [])
        return {f.id for f in site.building.floors if not scope or f.id in scope}
    return {site.building.flat(fid).floor for fid in visible_flats(site, who)}


def job_visible(site: Site, job: dict, who: dict) -> bool:
    if job.get("assignee") == who["email"]:
        return True
    if "view" not in who["rights"]:
        return False
    scope = set(who.get("scope") or [])
    if not scope:
        return True
    if job.get("flat"):
        return site.building.flat(job["flat"]).floor in scope
    return not job.get("floor") or job["floor"] in scope


def log_visible(site: Site, who: dict, entry: dict, flats: set[str] | None = None) -> bool:
    flats = visible_flats(site, who) if flats is None else flats
    if entry.get("flat"):
        return entry["flat"] in flats
    if entry.get("job"):
        job = site.jobs.get(entry["job"])
        return bool(job) and job_visible(site, job, who)
    return "view" in who["rights"] and not who.get("scope")


def alert_visible(site: Site, who: dict, alert: dict, flats: set[str], floors: set[str]) -> bool:
    if alert.get("flat"):
        return alert["flat"] in flats
    # The whole building's (a tripwire on the facilities NUC): everyone who sees the building
    return "view" in who["rights"] and (alert.get("floor") in floors or not alert.get("floor"))


def _flat_ok(request: web.Request, who: dict, fid: str) -> None:
    if fid not in visible_flats(request.app[SITE], who):
        _refuse(404, "That flat isn't one of yours.")


def _secure_url(site) -> str:
    """The facilities app's encrypted address (localcert.py), once it has its certificate."""
    lc = getattr(site, "local_cert", None)
    return lc.url() if lc else ""


def _plain_allowed(site) -> bool:
    return str(((site.settings().get("access") or {}).get("plain")) or "on") != "off"


# What someone outside the building sees when the app can't open for them (no styles from files:
# nothing is served before the checks)
REMOTE_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Luxeia facilities</title><meta name="color-scheme" content="light dark"><style>
body{margin:0;font:17px/1.55 Montserrat,Roboto,system-ui,sans-serif;background:#f6f3ee;color:#1f1d1a}
main{max-width:32em;margin:12vh auto;padding:2em;background:#fff;border-radius:16px;border:1px solid #e6e0d6}
.mark{width:34px;height:34px;transform:rotate(45deg);background:#BA9947;border-radius:5px;margin:0 0 1.4em 6px;display:grid;place-items:center}
.mark span{transform:rotate(-45deg);color:#fff;font-weight:700;font-size:18px}
h1{font-size:1.35em;margin:0 0 .6em}p{margin:0;color:#4a463f}
@media (prefers-color-scheme:dark){body{background:#151413;color:#f2efe9}main{background:#1f1d1a;border-color:#38342e}p{color:#cfc9bf}}
</style><main><div class="mark" aria-hidden="true"><span>L</span></div><h1>The facilities app can't open here just now</h1><p>{text}</p></main></html>"""


def _remote_allowed(site) -> bool:
    return str(((site.settings().get("access") or {}).get("remote")) or "on") != "off"


def _local_port(request: web.Request) -> int:
    try:
        return int((request.transport.get_extra_info("sockname") or ("", 0))[1])
    except (AttributeError, IndexError, TypeError, ValueError):
        return 0


def _remote_refused(request: web.Request, status: int, text: str) -> web.Response:
    if request.path.startswith("/api/"):
        r = web.json_response({"ok": False, "error": text, "remote": True}, status=status)
    else:
        page = REMOTE_PAGE.replace("{text}", text)
        r = web.Response(status=status, text=page, content_type="text/html")
    r.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Content-Type-Options"] = "nosniff"
    return r


@web.middleware
async def remote_gate(request: web.Request, handler):
    """Requests through the building's tunnel (remote.py): only with Cloudflare Access's signed
    word, never in Isolate or when facilities have switched it off. Inside the building, as before."""
    if _local_port(request) not in request.app[REMOTE_PORTS]:
        return await handler(request)
    site, ra = request.app[SITE], request.app[REMOTE]
    guard = site.guard
    from luxeia_site.lockdown import ISOLATE
    if not ra or not ra.configured:
        return _remote_refused(request, 503, "Opening the facilities app from outside the building isn't set up for this building yet. "
                               "Inside the building, open it on the staff network.")
    if guard and guard.level >= ISOLATE:
        return _remote_refused(request, 403, "The building is in Isolate, so the facilities app opens only inside the building, "
                               "on the staff network, until Luxeia ends it.")
    if not _remote_allowed(site):
        return _remote_refused(request, 403, "Opening the facilities app from outside the building is switched off "
                               "(Settings › Access). Inside the building, open it on the staff network.")
    email, why = await ra.check(request.headers.get("Cf-Access-Jwt-Assertion", "") or request.cookies.get("CF_Authorization", ""))
    if not email:
        if guard and guard.level:
            guard.counts["refused"] += 1
        log.warning("Remote access refused a request for %s: %s", request.path[:60], why)
        return _remote_refused(request, 403, "This address opens only through Cloudflare's sign-in. "
                               "Open it again from its link and sign in with your work email.")
    # Who's really asking (Cloudflare says), and encrypted all the way to them: the sign-in limits,
    # tripwires and cookies treat each person as themselves, not everyone as the tunnel
    real = request.clone(remote=(request.headers.get("Cf-Connecting-IP") or request.remote or "")[:64], scheme="https")
    real[REMOTE_EMAIL] = email
    return await handler(real)


@web.middleware
async def headers(request: web.Request, handler):
    site = request.app[SITE]
    from luxeia_site.origin import guarded, refused, same_origin
    if guarded(request) and not same_origin(request):
        return refused()
    guard = site.guard
    if guard:
        # Tripwires (luxeia_site/tripwire.py): the addresses attackers' tools try, and the decoy key
        auth = request.headers.get("Authorization", "")
        if decoy_path(request.path):
            guard.tripwires.trip("page", f"Someone asked the facilities app for {request.path[:60]}", request.remote or "")
            return web.Response(status=404, text="Not found")
        if auth.startswith("Bearer ") and guard.tripwires.is_decoy_key(auth[7:].strip()):
            guard.tripwires.trip("key", "Someone used the decoy facilities key (it's only in a file on the NUC)", request.remote or "")
            return web.json_response({"ok": False, "error": "Sign in first."}, status=401)
    secure = _secure_url(site) if not request.secure else ""  # through the tunnel: already encrypted
    # Facilities switched the plain address off (Settings › Access): only the encrypted one
    # works. Never before the encrypted address works, so nobody is ever shut out.
    if secure and request.path != "/api/secure" and not _plain_allowed(site):
        if request.path.startswith("/api/"):
            response = web.json_response({"ok": False, "error": f"Open the facilities app at its encrypted address: {secure}", "secure": secure}, status=403)
        else:
            response = web.Response(status=302, headers={"Location": secure + "/"})
    else:
        response = await handler(request)
    csp = CSP
    if secure:
        # The plain page may check the encrypted address answers, then move there (app.js)
        csp = csp.replace("connect-src 'self'", f"connect-src 'self' {secure}")
    response.headers["Content-Security-Policy"] = csp
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif "Cache-Control" not in response.headers:
        # Every file of the app is checked each time (a quick "not changed" when it hasn't): with no
        # word, browsers kept app.js and its styles for hours after an update while the page was new,
        # and the new page ran the old script (the owner's Your account, 23 December 2026)
        response.headers["Cache-Control"] = "no-cache"
    return response


# --- signing in ----------------------------------------------------------------------
FAILS_PER_ADDRESS = 20       # wrong sign-ins from one address, per 10 minutes (each email also pauses after 5)
SIGN_IN_FAILS = web.AppKey("sign_in_fails", dict)
SIGN_IN_LOCK = web.AppKey("sign_in_lock", asyncio.Lock)


async def sign_in(request: web.Request) -> web.Response:
    """Checking a password takes real work (staff.py), done away from everything else, so a
    flood of sign-ins can't hold up alerts or the site bus; one address that keeps getting it
    wrong (trying email after email) is paused."""
    body = await _body(request)
    guard = request.app[SITE].guard
    if guard and decoy_name(body.get("email")):
        guard.tripwires.trip("name", f"Someone tried to sign in to the facilities app as “{str(body.get('email'))[:40]}”", request.remote or "")
    fails = request.app[SIGN_IN_FAILS]
    now, who_from = time.monotonic(), request.remote or ""
    recent = [t for t in fails.get(who_from, []) if now - t < 600]
    if len(recent) >= FAILS_PER_ADDRESS:
        return web.json_response({"ok": False, "error": "Too many tries from here. Wait 10 minutes and try again."}, status=429)
    async with request.app[SIGN_IN_LOCK]:
        token, error = await asyncio.to_thread(request.app[STAFF].sign_in, body.get("email"), body.get("password"))
    if error:
        fails[who_from] = recent + [now]
        for k in [k for k, v in fails.items() if not v or now - v[-1] > 600]:
            del fails[k]
        return web.json_response({"ok": False, "error": error}, status=401)
    who = request.app[STAFF].who(token)
    if guard and not _allowed_in(who, guard.level):
        request.app[STAFF].sign_out(token)
        guard.counts["refused"] += 1
        request.app[SITE].note(f"Refused a sign-in during {_lockdown_name(request)}", who["name"])
        return web.json_response({"ok": False, "error": f"The building is in {_lockdown_name(request)}: only Luxeia and facilities managers can sign in until Luxeia ends it."}, status=403)
    if guard and guard.level:
        guard.counts["sign_ins"] += 1
    request.app[SITE].note("Signed in to the facilities app" + (" from outside the building" if request.get(REMOTE_EMAIL) else ""), who["name"])
    r = web.json_response({"ok": True, "me": who})
    r.set_cookie(COOKIE, token, httponly=True, samesite="Strict", secure=request.secure, max_age=12 * 3600, path="/")
    return r


async def get_security(request: web.Request) -> web.Response:
    """The building's lockdown and tripwires (Settings › Security)."""
    who = _need(request, "view")
    guard = request.app[SITE].guard
    from luxeia_site import lockdown as ld
    if not guard:
        return web.json_response({"ok": False, "error": "Security isn't running on this controller."})
    return web.json_response({"ok": True, "lockdown": guard.view(), "can_start": "lockdown" in who["rights"],
                              "levels": [{"level": k, "name": ld.NAMES[k], "what": ld.WHAT[k], "local": k in (ld.WATCH, ld.LOCKDOWN)} for k in ld.NAMES if k],
                              "trips": guard.trips()[:20], "tripwires": guard.tripwires.status(), "problem": guard.problem,
                              "luxeia_ready": bool(guard.watched)})


async def start_lockdown(request: web.Request) -> web.Response:
    who = _need(request, "lockdown")
    body = await _body(request)
    try:
        level = int(body.get("level"))
    except (TypeError, ValueError):
        level = -1
    why = await request.app[SITE].guard.start(level, str(body.get("reason") or ""), who["name"])
    if why:
        return web.json_response({"ok": False, "error": why}, status=400)
    return await get_security(request)


async def renew_keys(request: web.Request) -> web.Response:
    """Renew every key (docs/security.md): the site bus's passwords, keys and certificate, every
    student's phone, everyone's sign-in, the decoy key, and the screens' keys if chosen."""
    who = _need(request, "lockdown")
    body = await _body(request)
    why = await request.app[SITE].guard.renew(who["name"], bool(body.get("screens")))
    if why:
        return web.json_response({"ok": False, "error": why}, status=400)
    return web.json_response({"ok": True})


async def secure_address(request: web.Request) -> web.Response:
    """Where the facilities app is encrypted (no sign-in: the name is public anyway)."""
    site = request.app[SITE]
    if request.get(REMOTE_EMAIL):
        # From outside: already encrypted, and the inside address isn't reachable from there anyway
        return web.json_response({"ok": True, "url": "", "encrypted": True, "plain_allowed": _plain_allowed(site), "remote": True})
    return web.json_response({"ok": True, "url": _secure_url(site), "encrypted": request.secure, "plain_allowed": _plain_allowed(site)})


def _first_code(request: web.Request) -> str:
    """The first account code: this add-on's option if given, else the one on Luxeia's admin page,
    as the layout last brought it (it checks every 15 minutes, so a code made later arrives by itself)."""
    layout = getattr(request.app[SITE], "layout", None)
    return (os.environ.get("LUXEIA_FIRST_CODE", "") or str(((layout.extra if layout else None) or {}).get("first_account_code") or "")
            or request.app[FIRST_CODE])


async def first_account_state(request: web.Request) -> web.Response:
    """Whether the facilities app should open on "Set up the first account"."""
    staff = request.app[STAFF]
    return web.json_response({"ok": True, "needed": not staff.people, "code_set": bool(_first_code(request)),
                              "building": request.app[SITE].building.name})


async def first_account(request: web.Request) -> web.Response:
    body = await _body(request)
    staff = request.app[STAFF]
    token, error = staff.first_account(_first_code(request), body)
    if error:
        return web.json_response({"ok": False, "error": error}, status=409 if staff.people else 422)
    who = staff.who(token)
    request.app[SITE].note("The building's first account was set up (Luxeia's own)", who["name"])
    r = web.json_response({"ok": True, "me": who})
    r.set_cookie(COOKIE, token, httponly=True, samesite="Strict", secure=request.secure, max_age=12 * 3600, path="/")
    return r


async def sign_out(request: web.Request) -> web.Response:
    request.app[STAFF].sign_out(request.cookies.get(COOKIE, ""))
    r = web.json_response({"ok": True})
    r.del_cookie(COOKIE, path="/")
    return r


async def me(request: web.Request) -> web.Response:
    who = _who(request)
    return web.json_response({"ok": bool(who), "me": who})


# --- Your account: a person's own details and choices (the owner, 22 December 2026) -------------
WORDS_OWN = {"name": "name", "phone": "phone", "mobile": "mobile", "start": "start page", "text_size": "text size",
             "texts": "text alerts", "theme": "light or dark"}


async def put_me(request: web.Request) -> web.Response:
    """The signed-in person's own details and choices."""
    from .staff import OWN
    who = _need(request)
    body = await _body(request)
    staff = request.app[STAFF]
    change = {k: v for k, v in body.items() if k in OWN}
    before = dict(staff.people.get(who["email"], {}))
    _, error = staff.update(who["email"], change, who)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    after = staff.people.get(who["email"], {})
    changed = [WORDS_OWN[k] for k in change if before.get(k) != after.get(k) and k != "theme"]
    if changed:
        request.app[SITE].note(f"Changed their own {', '.join(changed)}", after.get("name", who["name"]))
    return web.json_response({"ok": True, "me": _who(request)})


async def change_email(request: web.Request) -> web.Response:
    who = _need(request)
    body = await _body(request)
    # Checking a password takes real work: away from alerts and the site bus, one at a time
    async with request.app[SIGN_IN_LOCK]:
        new, error = await asyncio.to_thread(request.app[STAFF].change_email, who["email"], body.get("email"), body.get("password"))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site = request.app[SITE]
    old = who["email"]
    people = site.texts.config.get("people", {}) if getattr(site, "texts", None) else {}
    if old in people:
        people[new] = people.pop(old)
        site.texts.save()
    # Their jobs and the checks they look after go with them (never left for a later account with the old email)
    moved = [j for j in site.jobs.jobs if j.get("assignee") == old]
    for j in moved:
        j["assignee"] = new
    if moved:
        site.jobs.save()
    reg = getattr(site, "maintenance", None)
    checks = [c for c in (getattr(reg, "checks", None) or []) if c.get("owner") == old]
    for c in checks:
        c["owner"] = new
    if checks:
        reg.save()
    site.note("Changed their sign-in email", who["name"])
    return web.json_response({"ok": True, "me": _who(request)})


async def sign_out_others(request: web.Request) -> web.Response:
    who = _need(request)
    n = request.app[STAFF].sign_out_others(who["email"], request.cookies.get(COOKIE, ""))
    request.app[SITE].note(f"Signed out of every other device ({n})", who["name"])
    return web.json_response({"ok": True, "signed_out": n})


async def put_picture(request: web.Request) -> web.Response:
    import base64
    who = _need(request)
    body = await _body(request, PHOTOS_BODY)
    raw = str(body.get("data") or "")
    if raw and not raw.startswith("data:image/jpeg;base64,"):
        return web.json_response({"ok": False, "error": "Choose a photo."}, status=422)
    try:
        jpeg = base64.b64decode(raw.split(",", 1)[1], validate=True) if raw else None
    except (ValueError, IndexError):
        return web.json_response({"ok": False, "error": "That photo couldn't be read."}, status=422)
    error = request.app[STAFF].set_picture(who["email"], jpeg)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    request.app[SITE].note("Changed their picture" if jpeg else "Took their picture away", who["name"])
    return web.json_response({"ok": True, "me": _who(request)})


async def get_picture(request: web.Request) -> web.Response:
    """A person's picture, for anyone signed in (shown beside their name and on jobs)."""
    _need(request)
    staff = request.app[STAFF]
    key = request.match_info["key"]
    email = next((e for e in staff.people if staff.picture_path(e).stem == key), None)
    path = staff.picture_path(email) if email else None
    if not path or not path.exists():
        raise web.HTTPNotFound()
    return web.Response(body=path.read_bytes(), content_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


async def change_password(request: web.Request) -> web.Response:
    who = _need(request)
    body = await _body(request)
    staff = request.app[STAFF]
    async with request.app[SIGN_IN_LOCK]:
        error = await asyncio.to_thread(staff.change_password, who["email"], body.get("old"), body.get("new"))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    # A new password signs you out everywhere else (your account page says so)
    staff.sign_out_others(who["email"], request.cookies.get(COOKIE, ""))
    request.app[SITE].note("Changed their password", who["name"])
    return web.json_response({"ok": True, "me": _who(request)})


# --- the building ----------------------------------------------------------------------
def building_for(site: Site, who: dict) -> dict:
    snap = site.snapshot()
    flats, floors = visible_flats(site, who), visible_floors(site, who)
    snap["floors"] = [{**f, "flats": [x for x in f["flats"] if x in flats]} for f in snap["floors"] if f["id"] in floors]
    snap["flats"] = {k: v for k, v in snap["flats"].items() if k in flats}
    snap["alerts"] = [a for a in snap["alerts"] if alert_visible(site, who, a, flats, floors)]
    snap["extra_alerts"] = [a for a in snap["extra_alerts"] if alert_visible(site, who, a, flats, floors)]
    snap["occupancy"] = {k: v for k, v in snap["occupancy"].items() if k in flats}
    snap["tenancies"] = [t for t in site.tenancies if t["flat"] in flats] if "tenancies" in who["rights"] else []
    snap["tenant_app"] = {t["id"]: site.tenant_app_status(t) for t in snap["tenancies"]}
    snap["turnover"] = site.turnover if "tenancies" in who["rights"] else {}
    snap["mutes"] = [m for m in site.quiet["mutes"] if m["flat"] in flats]
    snap["alert_names"] = ALERT_NAMES
    snap["fixed_today"] = site.notifier.fixed_by_itself(site.start_of_today(), set(floors)) if "view" in who["rights"] else None
    st = site.settings()
    snap["policy_names"] = {p["id"]: p["name"] for p in (st.get("policies") or {}).get("custom") or []}
    snap["maintenance_mode"] = st.get("maintenance_mode") or {"hours": 4, "max_hours": 72}
    snap["air"] = st.get("air") or {}
    if "settings" not in who["rights"]:
        snap["phones"] = {"connected": snap["phones"]["connected"], "list": {}}
    return snap


async def building(request: web.Request) -> web.Response:
    from luxeia_site.buildstamp import version

    who = _need(request)
    # The app's version and the build this controller serves now: a page opened before an update
    # sees they differ and offers to reload (the owner, 23 December 2026)
    return web.json_response({**building_for(request.app[SITE], who),
                              "app": {"version": version(), "build": request.app.get(APP_BUILD, "")}})


async def command(request: web.Request) -> web.Response:
    who = _need(request)
    fid = request.match_info["flat"]
    body = await _body(request)
    cmd = str(body.get("command") or "")
    if cmd not in FACILITIES:
        return web.json_response({"ok": False, "error": "That isn't something this can do."}, status=400)
    if FACILITIES[cmd] not in who["rights"]:
        _refuse(403, CANT)
    _flat_ok(request, who, fid)
    # Permanent maintenance mode is Luxeia's alone, to start and to end (the owner, 21 December 2026:
    # for commissioning, with nothing in the way until it's switched off by hand)
    current = ((request.app[SITE].flats.get(fid) or {}).get("maintenance") or {})
    if who["role"] != "owner" and ((cmd == "maintenance.start" and (body.get("permanent") or current.get("permanent")))
                                   or (cmd == "maintenance.end" and current.get("permanent"))):
        _refuse(403, "Only Luxeia starts or ends permanent maintenance mode.")
    if cmd == "maintenance.end" and current.get("permanent"):
        body["permanent"] = True
    if cmd in NEEDS_REASON and not str(body.get("reason") or "").strip() and not (cmd.endswith("override") and body.get("target") is None and body.get("max") is None and body.get("mode") is None):
        return web.json_response({"ok": False, "error": "Say why, for the log."}, status=422)
    result = await request.app[SITE].command(fid, cmd, body, who["name"])
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def save_tenancy(request: web.Request) -> web.Response:
    who = _need(request, "tenancies")
    body = await _body(request)
    site = request.app[SITE]
    if request.match_info.get("id"):
        body["id"] = request.match_info["id"]
        old = next((t for t in site.tenancies if t["id"] == body["id"]), None)
        if not old:
            return web.json_response({"ok": False, "error": "That tenancy isn't here any more."}, status=404)
        _flat_ok(request, who, old["flat"])
    _flat_ok(request, who, str(body.get("flat") or ""))
    t, error = site.save_tenancy(body, who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return web.json_response({"ok": True, "tenancy": t})


async def remove_tenancy(request: web.Request) -> web.Response:
    who = _need(request, "tenancies")
    site = request.app[SITE]
    t = next((x for x in site.tenancies if x["id"] == request.match_info["id"]), None)
    if t:
        _flat_ok(request, who, t["flat"])
    ok = site.remove_tenancy(request.match_info["id"], who["name"])
    return web.json_response({"ok": ok}, status=200 if ok else 404)


# --- the tenants' phone app, per tenancy (docs/tenant-app.md) ---------------------------
def _tenancy(request: web.Request, who: dict) -> dict:
    t = next((x for x in request.app[SITE].tenancies if x["id"] == request.match_info["id"]), None)
    if not t:
        _refuse(404, "That tenancy isn't here any more.")
    _flat_ok(request, who, t["flat"])
    return t


async def resend_invite(request: web.Request) -> web.Response:
    who = _need(request, "tenancies")
    t = _tenancy(request, who)
    ok, why = await request.app[SITE].resend_invite(t["id"], who["name"])
    if not ok:
        return web.json_response({"ok": False, "error": why}, status=422)
    return web.json_response({"ok": True, "status": request.app[SITE].tenant_app_status(t)})


async def sign_out_tenant(request: web.Request) -> web.Response:
    who = _need(request, "tenancies")
    t = _tenancy(request, who)
    reason = str((await _body(request)).get("reason") or "").strip()[:200]
    if not reason:
        return web.json_response({"ok": False, "error": "Say why, for the log."}, status=422)
    n, why = request.app[SITE].sign_out_tenant(t["id"], who["name"], reason)
    if why:
        return web.json_response({"ok": False, "error": why}, status=422)
    return web.json_response({"ok": True, "signed_out": n, "status": request.app[SITE].tenant_app_status(t)})


# --- importing tenancies and moving out (docs/tenancies.md) ----------------------------
# The students' app's invite in words, as the facilities app says it (appShort in app.js)
INVITE_WORDS = {"sent": "Invited, not signed in", "failed": "Invite couldn't send", "waiting": "Inviting",
                "later": "Not started", "no_email": "No email", "no_address": "Not set up"}
TEMPLATE = "Flat,Reference,Start,End,Email,First name\r\n1.01,INC-2027-0001,29/01/2027,30/06/2027,,Aisha\r\n"


async def tenancy_template(request: web.Request) -> web.Response:
    _need(request, "tenancies")
    return web.Response(body=("\ufeff" + TEMPLATE).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": 'attachment; filename="tenancies-template.csv"'})


async def flat_damp_csv(request: web.Request) -> web.Response:
    """A flat's damp days, the last 12 months: evidence if mould is reported (flatlog.py)."""
    from . import safecsv
    import io

    who = _need(request, "view")
    site = request.app[SITE]
    fid = request.match_info["id"]
    _flat_ok(request, who, fid)
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Flat", "Day", "Hours above the damp level", "Longest stretch (hours)", "Coldest (°C)", "Fresh air boosted after a shower"])
    for day, d in sorted((site.flatlog.damp.get(fid) or {}).items()):
        w.writerow([fid, day, round(d.get("hours") or 0, 1), round(d.get("longest") or 0, 1), "" if d.get("coldest") is None else d["coldest"], d.get("boosts") or 0])
    site.note(f"Damp history downloaded for flat {fid}", who["name"], fid)
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="flat-{fid}-damp.csv"'})


async def flat_sound_csv(request: web.Request) -> web.Response:
    """A flat's loud spells during quiet hours, the last 12 months (levels only, never a recording)."""
    from . import safecsv
    import io
    from datetime import datetime
    from zoneinfo import ZoneInfo

    who = _need(request, "view")
    site = request.app[SITE]
    fid = request.match_info["id"]
    _flat_ok(request, who, fid)
    tz = ZoneInfo(site.building.timezone)
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Flat", "Began", "Minutes", "Loudest (dB)"])
    for s in site.flatlog.spells.get(fid) or []:
        w.writerow([fid, datetime.fromtimestamp(s["start"], tz).strftime("%Y-%m-%d %H:%M"), s.get("minutes"), s.get("peak")])
    site.note(f"Sound log downloaded for flat {fid}", who["name"], fid)
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="flat-{fid}-sound.csv"'})


async def tenancies_csv(request: web.Request) -> web.Response:
    """The tenancies of the flats the person looks after, as a spreadsheet in the import's own columns
    (so it can be changed and imported again), with each one's state and the students' app."""
    from . import safecsv
    import io

    who = _need(request, "tenancies")
    site = request.app[SITE]
    flats = visible_flats(site, who)
    today = site.today().isoformat()
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Flat", "Reference", "Start", "End", "Email", "First name", "Status", "Students' app"])
    for t in sorted((t for t in site.tenancies if t["flat"] in flats), key=lambda t: (t["flat"], t["start"])):
        state = "Ended" if t["end"] < today else "Starts soon" if t["start"] > today else "Current"
        app = site.tenant_app_status(t) or {}
        phones = app.get("phones") or 0
        w.writerow([t["flat"], t["ref"], t["start"], t["end"], t.get("email", ""), t.get("first_name", ""), state,
                    f"Signed in ({phones})" if phones else INVITE_WORDS.get(app.get("invite"), "")])
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{site.building.key.replace("/", "-")}-tenancies.csv"'})


async def import_tenancies(request: web.Request) -> web.Response:
    """{csv, go}: without go, what would happen to each row; with it, the rows that can be added are."""
    who = _need(request, "tenancies")
    site = request.app[SITE]
    body = await _body(request)
    text = str(body.get("csv") or "")
    if len(text) > 2_000_000:
        return web.json_response({"ok": False, "error": "That file is too big: split it."}, status=422)
    rows, error = tn.read_sheet(text)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    checked = tn.check_import(rows, visible_flats(site, who), site.tenancies)
    counts = {k: sum(1 for r in checked if r["result"] == k) for k in ("add", "here", "problem")}
    added = 0
    if body.get("go"):
        added = site.import_tenancies([r for r in checked if r["result"] == "add"], who["name"])
    return web.json_response({"ok": True, "rows": checked, "counts": counts, "added": added})


async def move_out(request: web.Request) -> web.Response:
    who = _need(request, "tenancies")
    site = request.app[SITE]
    body = await _body(request)
    from datetime import date as _date, timedelta

    flats = [str(f) for f in body.get("flats") or []]
    if not flats:
        return web.json_response({"ok": False, "error": "Choose the flats moving out."}, status=422)
    for fid in flats:
        _flat_ok(request, who, fid)
    try:
        on = _date.fromisoformat(str(body.get("on") or site.maintenance.today().isoformat()))
    except ValueError:
        return web.json_response({"ok": False, "error": "Give the day they move out."}, status=422)
    today = site.maintenance.today()
    if not today - timedelta(days=31) <= on <= today + timedelta(days=366):
        return web.json_response({"ok": False, "error": "Choose a day from a month ago to a year ahead."}, status=422)
    reason = " ".join(str(body.get("reason") or "").split())[:300]
    done, problems = site.move_out(flats, on, who["name"], reason, _people(request))
    return web.json_response({"ok": bool(done) or not problems, "done": done, "problems": problems,
                              "tenancies": [t for t in site.tenancies if t["flat"] in visible_flats(site, who)]},
                             status=200 if done or not problems else 422)


async def put_turnover(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    error = site.save_turnover(await _body(request), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return web.json_response({"ok": True, "turnover": site.turnover})


# --- messages to tenants' screens (messages.py, docs/messages.md) ------------------------
def _message_visible(site: Site, who: dict, m: dict) -> bool:
    to = m["to"]
    if to.startswith("flat:"):
        return to[5:] in visible_flats(site, who)
    if to.startswith("floor:"):
        return to[6:] in visible_floors(site, who)
    return True


def _messages_view(request: web.Request, who: dict) -> dict:
    site = request.app[SITE]
    items = [site.messages.view(m) for m in reversed(site.messages.items) if _message_visible(site, who, m)]
    return {"ok": True, "messages": items[:100], "levels": LEVELS}


async def get_messages(request: web.Request) -> web.Response:
    who = _need(request, "messages")
    return web.json_response(_messages_view(request, who))


def _to_words(to: str) -> str:
    return "every flat" if to == "building" else f"floor {to[6:]}" if to.startswith("floor:") else f"flat {to[5:]}"


async def send_message(request: web.Request) -> web.Response:
    who = _need(request, "messages")
    site = request.app[SITE]
    body = await _body(request)
    to = str(body.get("to") or "")
    if to.startswith("flat:"):
        _flat_ok(request, who, to[5:])
    elif to.startswith("floor:"):
        if to[6:] not in visible_floors(site, who):
            _refuse(404, "That floor isn't one of yours.")
    elif who.get("scope"):
        _refuse(403, "Only someone who covers the whole building can send a message to every flat.")
    m, error = site.messages.add(body, who["name"], site.flat_ids, set(site.floors))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.publish_messages()
    site.push_messages()
    site.note(f"Message to {_to_words(m['to'])}{' (important)' if m['level'] == 'important' else ''}: “{m['text']}”", who["name"],
              m["to"][5:] if m["to"].startswith("flat:") else "")
    return web.json_response({**_messages_view(request, who), "message": site.messages.view(m)})


async def end_message(request: web.Request) -> web.Response:
    who = _need(request, "messages")
    site = request.app[SITE]
    m = site.messages.get(request.match_info["id"])
    if not m or not _message_visible(site, who, m):
        _refuse(404, "That message isn't here any more.")
    if site.messages.end(m["id"], who["name"]):
        site.publish_messages()
        site.note(f"Message taken off the screens of {_to_words(m['to'])}: “{m['text'][:80]}”", who["name"], m["to"][5:] if m["to"].startswith("flat:") else "")
    return web.json_response(_messages_view(request, who))


async def on_it(request: web.Request) -> web.Response:
    who = _need(request, "alerts")
    body = await _body(request)
    site = request.app[SITE]
    key = str(body.get("key") or "")
    alert = site.alert(key)
    if alert and not alert_visible(site, who, alert, visible_flats(site, who), visible_floors(site, who)):
        _refuse(404, "That alert isn't one of yours.")
    if not await site.on_it(key, who["name"]):
        return web.json_response({"ok": False, "error": "That alert has already cleared."}, status=404)
    return web.json_response({"ok": True})


def _alert_ok(request: web.Request, who: dict, key: str) -> dict:
    site = request.app[SITE]
    alert = site.alert(key)
    if not alert or not alert_visible(site, who, alert, visible_flats(site, who), visible_floors(site, who)):
        _refuse(404, "That alert has already cleared.")
    return alert


async def snooze(request: web.Request) -> web.Response:
    who = _need(request, "alerts")
    body = await _body(request)
    key = str(body.get("key") or "")
    _alert_ok(request, who, key)
    error = request.app[SITE].snooze(key, body.get("hours"), body.get("reason"), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return web.json_response({"ok": True})


async def wake(request: web.Request) -> web.Response:
    who = _need(request, "alerts")
    body = await _body(request)
    key = str(body.get("key") or "")
    _alert_ok(request, who, key)
    return web.json_response({"ok": request.app[SITE].wake(key, who["name"])})


async def mute(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    body = await _body(request)
    flat = str(body.get("flat") or "")
    _flat_ok(request, who, flat)
    error = request.app[SITE].mute(flat, str(body.get("kind") or ""), str(body.get("until") or ""), body.get("reason"), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return web.json_response({"ok": True, "mutes": [m for m in request.app[SITE].quiet["mutes"] if m["flat"] in visible_flats(request.app[SITE], who)]})


async def unmute(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    m = next((x for x in site.quiet["mutes"] if x["id"] == request.match_info["id"]), None)
    if not m:
        _refuse(404, "That's no longer muted.")
    _flat_ok(request, who, m["flat"])
    site.unmute(m["id"], who["name"])
    return web.json_response({"ok": True, "mutes": [x for x in site.quiet["mutes"] if x["flat"] in visible_flats(site, who)]})


SYSTEM_BY = {"system", "tenancies", "tenancy", "the site controller"}


def _log_filtered(request: web.Request, who: dict) -> list[dict]:
    """The log as this person may see it, filtered (docs/live-view.md › The log): a flat, a floor,
    words anywhere, who (people, the system, tenants) and how far back."""
    site = request.app[SITE]
    q = request.query
    flat, floor = q.get("flat", ""), q.get("floor", "")
    words = " ".join(q.get("q", "").lower().split())
    kind = q.get("who", "")
    try:
        days = float(q.get("days", "0") or 0)
    except ValueError:
        days = 0
    since = site.clock() - days * 86400 if days > 0 else 0
    flats = visible_flats(site, who)
    floor_flats = {f.id for f in site.building.flats_on(floor)} if floor else None
    out = []
    for e in site.log:
        if not log_visible(site, who, e, flats) or e.get("at", 0) < since:
            continue
        if flat and e.get("flat") != flat:
            continue
        if floor_flats is not None and e.get("flat") not in floor_flats:
            continue
        by = str(e.get("by", ""))
        if kind == "system" and by not in SYSTEM_BY:
            continue
        if kind == "tenants" and not by.startswith("flat "):
            continue
        if kind == "people" and (by in SYSTEM_BY or by.startswith("flat ")):
            continue
        if words and words not in f"{e.get('what', '')} {by} flat {e.get('flat', '')} {e.get('job', '')}".lower():
            continue
        out.append(e)
    return out


async def audit(request: web.Request) -> web.Response:
    who = _need(request)
    entries = _log_filtered(request, who)
    return web.json_response({"entries": entries[-500:][::-1], "matched": len(entries)})


async def audit_csv(request: web.Request) -> web.Response:
    from . import safecsv
    import io
    from datetime import datetime
    from zoneinfo import ZoneInfo

    who = _need(request)
    site = request.app[SITE]
    tz = ZoneInfo(site.building.timezone)
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["When", "Flat", "What", "Who"])
    for e in reversed(_log_filtered(request, who)):
        w.writerow([datetime.fromtimestamp(e.get("at", 0), tz).strftime("%Y-%m-%d %H:%M:%S"), e.get("flat", ""), e.get("what", ""), e.get("by", "")])
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{site.building.key.replace("/", "-")}-log.csv"'})


# --- policies (docs/policies.md) -----------------------------------------------------
async def get_policies(request: web.Request) -> web.Response:
    """Everything the building does by itself, on or off, what it's doing now and what it did lately."""
    who = _need(request, "view")
    site = request.app[SITE]
    st = site.settings()
    pol = st.get("policies") or {}
    flats = {k: v for k, v in site.flats.items() if k in visible_flats(site, who)}
    empty = [k for k, v in flats.items() if not v.get("occupied")]
    month = site.clock() - 30 * 86400
    seen = [e for e in site.log if e.get("at", 0) >= month and log_visible(site, who, e)]
    count = lambda *bits: sum(1 for e in seen if any(b in e.get("what", "") for b in bits))  # noqa: E731
    rules = site.notifier.rules
    lights_auto = (rules.get("lights_void") or {}).get("auto") or 0
    water_auto = (rules.get("water_running") or {}).get("auto") or 0
    pwr = site.power.view({f.id: [x.id for x in site.building.flats_on(f.id) if x.id in flats] for f in site.building.floors},
                          st["reports"]["electricity_price"], {k: v.get("occupied", False) for k, v in flats.items()})
    h = st["heating"]
    items = [
        {"id": "void_heating", "setting": "policies.void_heating", "on": pol.get("void_heating", "on") == "on", "group": "Empty flats",
         "name": "Set back the heating in an empty flat",
         "what": f"An empty flat's heating is held at {h['void']:g}° (frost and damp protection) instead of {h['start']:g}°.",
         "now": f"{len(empty)} empty flat{'s' if len(empty) != 1 else ''} held at {h['void']:g}°" if pol.get("void_heating", "on") == "on" else "Off: empty flats are kept at the temperature for a new tenancy",
         "saves": f"Each empty flat is {h['start'] - h['void']:g}° cooler than a let one would start."},
        {"id": "void_ventilation", "setting": "policies.void_ventilation", "on": pol.get("void_ventilation", "on") == "on", "group": "Empty flats",
         "name": "Run the ventilation low in an empty flat", "what": "An empty flat's ventilation runs at its lowest setting, enough to keep the air fresh.",
         "now": f"{len(empty)} empty flat{'s' if len(empty) != 1 else ''} on low" if pol.get("void_ventilation", "on") == "on" else "Off: empty flats ventilate as usual",
         "saves": "Less fan power, and less heat carried out of the flat."},
        {"id": "heater_child_lock", "setting": "policies.heater_child_lock", "on": pol.get("heater_child_lock", "on") == "on", "group": "Acting by itself",
         "name": "Lock heaters' own buttons",
         "what": "Each heater's own buttons are locked (its child lock), so nobody changes its temperature at the heater, and it's locked again if anyone unlocks it. "
                 "A heater without a child lock in Home Assistant can't be locked this way. Maintenance mode leaves them alone.",
         "now": "" if pol.get("heater_child_lock", "on") == "on" else "Off: heaters' own buttons work"},
        {"id": "shower_boost", "setting": "policies.shower_boost", "on": pol.get("shower_boost", "on") == "on", "group": "Acting by itself",
         "name": "Boost the fresh air after a shower",
         "what": f"When a flat's humidity jumps {int((st.get('air') or {}).get('shower_rise', 8))} points or more within 10 minutes, its ventilation boosts by "
                 f"itself until the air is dry again (at most {int((st.get('air') or {}).get('shower_minutes', 60))} minutes). The tenant can stop it from the screen.",
         "now": "" if pol.get("shower_boost", "on") == "on" else "Off: the ventilation boosts only when someone asks",
         "saves": "Steam cleared quickly is the simplest guard against damp and mould."},
        {"id": "air_nudge", "setting": "policies.air_nudge", "on": pol.get("air_nudge", "on") == "on", "group": "Acting by itself",
         "name": "Suggest fresh air on the flat's screen",
         "what": "When a flat's air has been stale or damp for a while, its screen suggests a boost or opening a window, at most once an hour.",
         "now": "" if pol.get("air_nudge", "on") == "on" else "Off: the screen doesn't suggest it"},
        {"id": "towel_rail_timer", "setting": "policies.towel_rail_timer", "on": pol.get("towel_rail_timer", "on") == "on", "group": "Acting by itself",
         "name": "Towel rails run on a timer from the flat's screen",
         "what": f"In a let flat, a towel rail is on only while its timer from the flat's screen runs "
                 f"({int((st.get('towel_rails') or {}).get('minutes', 60))} minutes a tap, Settings › Towel rails), so none is left on all day.",
         "now": "" if pol.get("towel_rail_timer", "on") == "on" else "Off: a towel rail stays as the tenant sets it",
         "saves": "Towel rails left on all day are one of a student flat's biggest wastes."},
        {"id": "void_lights_off", "setting": "policies.void_lights_off", "on": pol.get("void_lights_off", "on") == "on", "group": "Empty flats",
         "name": "Switch the lights off when a flat goes empty", "what": "When a tenancy ends, every light in the flat is switched off.",
         "now": "", "acted": count("The tenancy ended: flat marked empty"), "acted_words": "in the last 30 days: flats that went empty"},
        {"id": "void_towel_rails_off", "setting": "policies.void_towel_rails_off", "on": pol.get("void_towel_rails_off", "on") == "on", "group": "Empty flats",
         "name": "Keep towel rails off in an empty flat", "what": "An empty flat's towel rails are kept off, and so are an away tenant's.",
         "now": "" if pol.get("void_towel_rails_off", "on") == "on" else "Off: towel rails are left to their own controls"},
        {"id": "void_water", "setting": "void_water", "on": st.get("void_water") == "closed", "group": "Empty flats", "choice": True,
         "name": "Turn the water off in an empty flat", "what": "When a flat goes empty its water is turned off at the valve, so a leak can't run unseen.",
         "now": "On: empty flats' water is off" if st.get("void_water") == "closed" else "Off: empty flats' water is left on (outlets can still be flushed)"},
        {"id": "lights_void_auto", "group": "Acting by itself", "on": bool(lights_auto), "link": "#/settings", "linkword": "Phone alerts",
         "name": "Switch off lights left on in an empty flat",
         "what": f"If lights are left on in an empty flat and nobody says they're on it, they're switched off {lights_auto:g} minutes after the alert." if lights_auto else "Lights left on in an empty flat raise an alert, but aren't switched off by themselves.",
         "acted": count("so the site controller switched the lights off"), "acted_words": "in the last 30 days"},
        {"id": "water_running_auto", "group": "Acting by itself", "on": bool(water_auto), "link": "#/settings", "linkword": "Phone alerts",
         "name": "Turn off water running with nobody home",
         "what": f"Water running with nobody in the flat is turned off {water_auto:g} minutes after the alert, if nobody says they're on it." if water_auto else "Water running with nobody home raises an alert, but isn't turned off by itself.",
         "acted": count("so the site controller turned the water off"), "acted_words": "in the last 30 days"},
        {"id": "leak_shutoff", "group": "Acting by itself", "on": True, "fixed": True,
         "name": "Turn the water off on a leak", "what": "A leak sensor that gets wet turns the flat's water off at once, three ways over (the valve itself, the flat's own relay, and the floor). This can't be switched off.",
         "acted": count("Leak detected under the shower"), "acted_words": "in the last 30 days: leaks"},
        {"id": "heater_by_room", "group": "Acting by itself", "on": h.get("thermostat", "auto") != "heater", "link": "#/settings", "linkword": "Building settings",
         "name": "Heat from the room's own reading",
         "what": {"room": "Every heater is worked from the room's own reading (its room sensor, else the screen), not the heater's thermometer.",
                  "heater": "Each heater keeps the flat's temperature by its own thermometer."}.get(h.get("thermostat", "auto"),
                 f"A heater whose own thermometer reads more than {h.get('heater_error', 2):g}° out from the room's (its room sensor, else the screen) is worked from the room's reading, so it neither overheats nor leaves the flat cold.")},
        {"id": "heating_range", "group": "Tenants' choices", "on": True, "link": "#/settings", "linkword": "Building settings",
         "name": "Limit the heating tenants can choose", "what": f"Tenants choose between {h['min']:g}° and {h['max']:g}°; a new tenancy starts at {h['start']:g}°."},
        {"id": "boost_limit", "group": "Tenants' choices", "on": True, "link": "#/settings", "linkword": "Building settings",
         "name": "Limit the ventilation boost", "what": f"A tenant's boost lasts {st['ventilation']['boost_minutes']:g} minutes, {st['ventilation']['boost_max_minutes']:g} at most."},
        {"id": "flush_jobs", "group": "Jobs raised by themselves", "on": bool(site.maintenance.settings["flush_jobs"]), "link": "#/maintenance", "linkword": "Maintenance",
         "name": "Flush outlets in flats with no water drawn", "what": f"A flat with no water drawn for {site.maintenance.settings['stagnation_days']:g} days gets a job to flush it, which closes itself once water is drawn."},
        {"id": "check_jobs", "group": "Jobs raised by themselves", "on": bool(site.maintenance.settings["auto_jobs"]), "link": "#/maintenance", "linkword": "Maintenance",
         "name": "Raise jobs for checks coming due", "what": f"A maintenance check's job is raised {site.maintenance.settings['remind_days']:g} days before it's due."},
        {"id": "moveout_jobs", "group": "Jobs raised by themselves", "on": bool(site.turnover["clean_job"]), "link": "#/tenancies", "linkword": "Tenancies",
         "name": "Raise a job when a flat moves out", "what": f"“{site.turnover['clean_title']}”, due {site.turnover['clean_days']} days after."},
    ]
    # "Run the ventilation low" only means something for an MVHR with a low setting (the pilot's
    # relays are Boost, Purge and Bypass: it has none)
    has_low = (any("background" in ((v.get("ventilation") or {}).get("modes") or []) for v in flats.values())
               or any("background" in (f.ventilation.get("modes") or {}) for f in site.building.flats))
    if not has_low:
        items = [x for x in items if x["id"] != "void_ventilation"]
    above = float(st["ventilation"].get("bypass_above") or 0)
    if any((v.get("ventilation") or {}).get("bypass") for v in flats.values()):
        items.append({"id": "bypass_auto", "group": "Acting by itself", "on": above > 0, "link": "#/settings", "linkword": "Building settings",
                      "name": "Open the summer bypass when it's warm",
                      "what": (f"A flat's MVHR summer bypass opens when its room is {above:g}° or warmer, and closes a degree below, unless you've set it for that flat."
                               if above > 0 else "The summer bypass is left to the MVHR unit and to you (each flat's page). Set a temperature in Building settings › Ventilation to have it open by itself.")})
    # Every policy can be switched on or off here (the leak shut-off apart); the tenants' choices
    # are ranges, changed in Building settings
    for x in items:
        x["switch"] = x["id"] in TOGGLES
    pb = pol.get("put_back", "on") == "on"
    items.insert(5, {"id": "put_back", "group": "Acting by itself", "on": pb, "switch": True,
                     "name": "Put back changes made by hand",
                     "what": "A heater, towel rail or the ventilation changed on the device, in its own app or in Home Assistant is put back to the building's setting at once, and the log says who changed it. "
                             "Off, a change by hand is left until the building's own setting next changes (a boost ending, the flat going empty). For work on a flat, use maintenance mode.",
                     "acted": count(": put back after a change"), "acted_words": "in the last 30 days"})
    custom = pol.get("custom") or []
    active = {}
    for fid, v in flats.items():
        for pid in v.get("policies") or []:
            active[pid] = active.get(pid, 0) + 1
    from luxeia_site import custom_policies
    for p in custom:
        n = active.get(p["id"], 0)
        items.append({"id": f"custom:{p['id']}", "group": "The building's own policies", "on": p["on"], "switch": True, "custom": p,
                      "name": p["name"], "what": custom_policies.summary(p) + (f" Why: {p['about'].strip().rstrip('.')}." if p.get("about", "").strip() else ""),
                      "now": (f"Applies to {n} flat{'s' if n != 1 else ''} now" if n else "Applies to no flat right now") if p["on"] else "Off",
                      "acted": count(f"policy “{p['name']}” now applies"), "acted_words": "in the last 30 days: times it started applying to a flat"})
    in_mm = sorted(fid for fid, v in flats.items() if v.get("maintenance"))
    # Each flat's modes as its floor found them (an MVHR's relays named Boost, Purge, Bypass in Home Assistant)
    modes = sorted({m for st in site.flats.values() for m in ((st.get("ventilation") or {}).get("modes") or [])}
                   | {m for f in site.building.flats for m in (f.ventilation.get("modes") or {})}) or ["normal", "boost", "purge"]
    return web.json_response({"ok": True, "policies": items, "empty_flats": len(empty), "maintenance": in_mm,
                              "void_today": {"kwh": pwr["void_kwh"], "pounds": pwr["void_pounds"]}, "can_change": "settings" in who["rights"],
                              "can_make": who["role"] == "owner", "modes": modes, "floors": sorted(visible_floors(site, who), key=_floor_order)})


def _floor_order(f: str):
    return (0, int(f)) if f.isdigit() else (1, f)


# What each switch on the Policies page changes underneath (the same settings as elsewhere, logged)
TOGGLES = {"void_heating", "void_ventilation", "void_lights_off", "void_towel_rails_off", "void_water", "put_back", "heater_child_lock", "towel_rail_timer",
           "shower_boost", "air_nudge",
           "heater_by_room", "lights_void_auto", "water_running_auto", "flush_jobs", "check_jobs", "moveout_jobs"}


async def put_policy(request: web.Request) -> web.Response:
    """Switches one policy on or off (right "settings")."""
    who = _need(request, "settings")
    site = request.app[SITE]
    pid = request.match_info["id"]
    on = bool((await _body(request)).get("on"))
    name = who["name"]
    error = ""
    if pid in ("void_heating", "void_ventilation", "void_lights_off", "void_towel_rails_off", "put_back", "heater_child_lock", "towel_rail_timer",
               "shower_boost", "air_nudge"):
        error = " ".join(site.save_settings({f"policies.{pid}": "on" if on else "off"}, name))
    elif pid == "void_water":
        error = " ".join(site.save_settings({"void_water": "closed" if on else "open"}, name))
    elif pid == "heater_by_room":
        error = " ".join(site.save_settings({"heating.thermostat": "auto" if on else "heater"}, name))
    elif pid in ("lights_void_auto", "water_running_auto"):
        from .notify import DEFAULT_ESCALATION
        key = pid.rsplit("_", 1)[0]
        minutes = (DEFAULT_ESCALATION.get(key) or {}).get("auto") or 30
        error = site.save_notify({key: {"auto": minutes if on else 0}}, None, name)
    elif pid in ("flush_jobs", "check_jobs"):
        error = site.maintenance.save_settings({"flush_jobs" if pid == "flush_jobs" else "auto_jobs": on})
        if not error:
            site.note(f"Policy switched {'on' if on else 'off'}: {'flushing outlets in flats with no water drawn' if pid == 'flush_jobs' else 'raising jobs for checks coming due'}", name)
    elif pid == "moveout_jobs":
        error = site.save_turnover({"clean_job": on}, name)
    elif pid.startswith("custom:"):
        pols = [dict(p) for p in (site.settings().get("policies") or {}).get("custom") or []]
        p = next((p for p in pols if p["id"] == pid[7:]), None)
        if not p:
            return web.json_response({"ok": False, "error": "That policy isn't there any more."}, status=404)
        p["on"] = on
        error = " ".join(site.save_settings({"policies.custom": pols}, name))
    else:
        return web.json_response({"ok": False, "error": "That policy can't be switched off."}, status=422)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return await get_policies(request)


async def save_custom_policy(request: web.Request) -> web.Response:
    """Luxeia makes, changes and deletes the building's own policies (POST new, PUT {id}, DELETE {id});
    PUT /api/custom-policies with {order: [ids]} puts them in order (the first that applies wins)."""
    who = _need(request, "settings")
    if who["role"] != "owner":
        _refuse(403, "Only Luxeia can make or change the building's own policies. Facilities can switch each on or off.")
    site = request.app[SITE]
    pols = [dict(p) for p in (site.settings().get("policies") or {}).get("custom") or []]
    pid = request.match_info.get("id")
    body = await _body(request) if request.method != "DELETE" else {}
    if request.method == "DELETE":
        if not any(p["id"] == pid for p in pols):
            return web.json_response({"ok": False, "error": "That policy isn't there any more."}, status=404)
        pols = [p for p in pols if p["id"] != pid]
    elif request.method == "PUT" and not pid:
        order = [str(x) for x in body.get("order") or []]
        if sorted(order) != sorted(p["id"] for p in pols):
            return web.json_response({"ok": False, "error": "Give every policy, in the order wanted."}, status=422)
        pols.sort(key=lambda p: order.index(p["id"]))
    elif request.method == "PUT":
        i = next((i for i, p in enumerate(pols) if p["id"] == pid), None)
        if i is None:
            return web.json_response({"ok": False, "error": "That policy isn't there any more."}, status=404)
        pols[i] = {**body, "id": pid}
    else:
        body.pop("id", None)
        pols.append(body)
    from luxeia_site import custom_policies
    clean, problems = custom_policies.check(pols)
    if problems:
        return web.json_response({"ok": False, "error": " ".join(problems)}, status=422)
    error = " ".join(site.save_settings({"policies.custom": clean}, who["name"]))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return await get_policies(request)


async def floor_maintenance(request: web.Request) -> web.Response:
    """Maintenance mode for a whole floor: every flat on it that the person can reach
    (docs/maintenance-mode.md). A flat put in maintenance on its own keeps it when the floor's ends."""
    who = _need(request, "control")
    site = request.app[SITE]
    floor = request.match_info["floor"]
    if floor not in visible_floors(site, who) or "view" not in who["rights"]:
        _refuse(404, "That floor isn't one of yours.")
    body = await _body(request)
    start = body.get("action") == "start"
    if start and not str(body.get("reason") or "").strip():
        return web.json_response({"ok": False, "error": "Say why, for the log."}, status=422)
    flats = [f.id for f in site.building.flats_on(floor) if f.id in visible_flats(site, who)]
    if not flats:
        return web.json_response({"ok": False, "error": "That floor has no flats yet."}, status=422)
    cmd = "maintenance.start" if start else "maintenance.end"
    if body.get("permanent") and who["role"] != "owner":
        _refuse(403, "Only Luxeia starts or ends permanent maintenance mode.")
    payload = {"scope": "floor", "reason": body.get("reason") or "", **({"hours": body["hours"]} if "hours" in body else {}),
               # Luxeia ending a floor's maintenance ends a permanent one too; anyone else's leaves it
               **({"permanent": True} if body.get("permanent") or (not start and who["role"] == "owner") else {})}
    results = await asyncio.gather(*(site.command(fid, cmd, payload, who["name"]) for fid in flats))
    failed = [fid for fid, r in zip(flats, results) if not r.get("ok")]
    site.note(f"Floor {floor} {'put in maintenance mode' if start else 'taken out of maintenance mode'}"
              + (f"; not reached: flats {', '.join(failed)}" if failed else ""), who["name"], reason=str(body.get("reason") or "")[:200])
    if failed and len(failed) == len(flats):
        return web.json_response({"ok": False, "error": results[0].get("error") or "The floor didn't answer."}, status=422)
    return web.json_response({"ok": True, "failed": failed})


async def get_bulk(request: web.Request) -> web.Response:
    """Control many flats (docs/control-many.md): the blocks, what was sent before."""
    from . import bulk
    who = _need(request, "control")
    site = request.app[SITE]
    mine = visible_flats(site, who)
    blocks = [{**b, "flats": [f for f in b["flats"] if f in mine]} for b in bulk.blocks(getattr(getattr(site, "model3d", None), "model", None))]
    return web.json_response({"ok": True, "blocks": [b for b in blocks if b["flats"]],
                              "floors": sorted(visible_floors(site, who), key=lambda x: (len(x), x)),
                              "history": [h for h in reversed(site.bulk.history[-20:]) if not who.get("scope") or h.get("by_email", "") == who["email"]]})


async def post_bulk(request: web.Request) -> web.Response:
    """One or more changes sent to many flats, with a reason; each needs its own right."""
    from . import bulk
    who = _need(request, "control")
    if "view" not in who["rights"]:
        _refuse(403, CANT)
    site = request.app[SITE]
    body = await _body(request)
    reason = str(body.get("reason") or "").strip()[:200]
    if not reason:
        return web.json_response({"ok": False, "error": "Say why, for the log."}, status=422)
    actions = [a for a in body.get("actions") or [] if isinstance(a, dict)]
    if not actions or any(a.get("do") not in bulk.ACTIONS for a in actions):
        return web.json_response({"ok": False, "error": "Choose what to change."}, status=422)
    for a in actions:
        if FACILITIES[bulk.ACTIONS[a["do"]][1]] not in who["rights"]:
            _refuse(403, CANT)
        if a["do"] == "maintenance_start" and a.get("permanent") and who["role"] != "owner":
            _refuse(403, "Only Luxeia starts or ends permanent maintenance mode.")
        if a["do"] in ("heating_set", "heating_max"):
            try:
                float(a.get("target"))
            except (TypeError, ValueError):
                return web.json_response({"ok": False, "error": "Choose a temperature."}, status=422)
    if sum(1 for a in actions if a["do"].startswith("maintenance_")) > 1:
        return web.json_response({"ok": False, "error": "Start or end maintenance mode, not both."}, status=422)
    scope = body.get("scope") if isinstance(body.get("scope"), dict) else {}
    flats, why = site.bulk.choose(scope, visible_flats(site, who))
    if why:
        return web.json_response({"ok": False, "error": why}, status=422)
    words = str(body.get("scope_words") or "")[:80] or f"{len(flats)} flats"
    job = site.bulk.start(scope, actions, flats, reason, who, words)
    return web.json_response({"ok": True, "job": job})


async def floor_unblock(request: web.Request) -> web.Response:
    """Let an address back into a floor's Home Assistant after it blocked it for wrong sign-ins
    (luxeia_floor/signin.py, docs/sign-in-bans.md): a flat's screen needs the right to set up
    screens, any other address the building's settings. The floor's Home Assistant restarts."""
    site = request.app[SITE]
    floor = request.match_info["floor"]
    body = await _body(request)
    address = str(body.get("address") or "").strip()
    st = (site.floors.get(floor) or {}).get("sign_in") or {}
    entry = next((b for b in st.get("blocked") or [] if b.get("address") == address), None)
    who = _need(request, "screens" if entry and entry.get("flat") else "settings")
    if floor not in visible_floors(site, who) or "view" not in who["rights"]:
        _refuse(404, "That floor isn't one of yours.")
    if entry and entry.get("flat") and entry["flat"] not in visible_flats(site, who):
        _refuse(404, "That flat isn't one of yours.")
    if site.guard and site.guard.level >= 2 and who["role"] != "owner":
        _refuse(403, f"Not while the building is in {_lockdown_name(request)}: Luxeia can let it back in.")
    if not entry:
        return web.json_response({"ok": False, "error": "That address isn't blocked."}, status=422)
    if not str(body.get("reason") or "").strip():
        return web.json_response({"ok": False, "error": "Say why, for the log."}, status=422)
    answer = await site.ask_floor(floor, {"kind": "unblock", "address": address, "by": who["name"], "reason": body.get("reason") or ""}, timeout=30)
    if not answer.get("ok"):
        return web.json_response({"ok": False, "error": answer.get("error") or "The floor didn't answer."}, status=422)
    what = f"flat {entry['flat']}'s screen" if entry.get("flat") else address
    site.note(f"Let {what} back into floor {floor}'s Home Assistant (it restarts)", who["name"], reason=str(body.get("reason") or "")[:200])
    return web.json_response({"ok": True})


# --- live power and avoidable spend (power.py, docs/live-view.md) ------------------------
async def get_power(request: web.Request) -> web.Response:
    who = _need(request, "view")
    site = request.app[SITE]
    flats = visible_flats(site, who)
    by_floor = {f.id: [x.id for x in site.building.flats_on(f.id) if x.id in flats] for f in site.building.floors}
    by_floor = {k: v for k, v in by_floor.items() if v}
    st = site.settings()
    return web.json_response({"ok": True, **site.power.view(by_floor, st["reports"]["electricity_price"],
                                                          {k: v.get("occupied", False) for k, v in site.flats.items() if k in flats})})


# --- devices (docs/devices.md) ------------------------------------------------------
TYPE_NAMES = {"shelly_pro_4pm": "Lights relay", "shelly_pro_3": "Ventilation relay", "shelly_pro_em_50": "Power meter",
              "shelly_pm_mini_gen3": "Appliance meter", "shelly_1pm": "Appliance meter", "shelly_flood_gen4": "Leak sensor", "watergate": "Water valve",
              "tuya_radiator": "Heater", "shelly_wall_display": "Screen", "shelly_ultimate_sensor": "Room sensor", "ultimate_sensor": "Room sensor"}


async def get_devices(request: web.Request) -> web.Response:
    who = _need(request, "view")
    site = request.app[SITE]
    low = site.settings()["alerts"]["battery_low"]
    out = []
    for fid in sorted(visible_flats(site, who), key=lambda x: [int(p) if p.isdigit() else p for p in x.split(".")]):
        st = site.flats.get(fid) or {}
        for d in st.get("devices") or []:
            out.append({**d, "flat": fid, "kind": TYPE_NAMES.get(d["type"], d["type"].replace("_", " ").capitalize()),
                        "battery_low": d.get("battery") is not None and d["battery"] < low})
        for m in st.get("missing") or []:
            out.append({"flat": fid, "name": m, "kind": "Not found in Home Assistant", "missing": True, "online": False, "type": "", "model": "", "firmware": "", "latest": "", "update": False, "battery": None})
    return web.json_response({"ok": True, "devices": out, "battery_low": low,
                              "counts": {"all": len(out), "offline": sum(1 for d in out if not d["online"] and not d.get("sleeps")),
                                         "battery": sum(1 for d in out if d.get("battery_low")), "update": sum(1 for d in out if d.get("update"))}})


async def get_building_model(request: web.Request) -> web.Response:
    """The building's 3D model for the Building page (building_model.py), or none yet."""
    who = _need(request, "view")
    site = request.app[SITE]
    m = getattr(site, "model3d", None)
    model = m.model if m else None
    if model:
        # Someone limited to some floors sees the shapes, but only their own flats' numbers
        mine = visible_flats(site, who)
        if set(site.flat_ids) - set(mine):
            model = {**model, "levels": [{**lv, "rooms": [r if r.get("flat") is None or str(r["flat"]) in mine
                                                           else {**{k: v for k, v in r.items() if k != "flat"}, "kind": "other"}
                                                           for r in lv.get("rooms", [])]} for lv in model.get("levels", [])]}
    return web.json_response({"model": model, "version": m.version if m else ""})


async def devices_csv(request: web.Request) -> web.Response:
    """The Devices page's list as a spreadsheet: the flats the person looks after, each device's state."""
    from . import safecsv
    import io
    import json as _json

    site = request.app[SITE]
    view = _json.loads((await get_devices(request)).body)
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Flat", "Device", "What it is", "Model", "Firmware", "Newer firmware", "Battery", "Status"])
    for d in view["devices"]:
        status = "Not found" if d.get("missing") else "Answering" if d.get("online") else "Asleep between reports" if d.get("sleeps") else "Not answering"
        w.writerow([d["flat"], d.get("name", ""), d.get("kind", ""), d.get("model", ""), d.get("firmware", ""),
                    d.get("latest", "") if d.get("update") else "", "" if d.get("battery") is None else round(d["battery"]), status])
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{site.building.key.replace("/", "-")}-devices.csv"'})


# --- asking Luxeia for help (docs/support.md) ------------------------------------------
async def get_support(request: web.Request) -> web.Response:
    who = _need(request, "support")
    site = request.app[SITE]
    mine = [r for r in reversed(site.support) if "staff" in who["rights"] or r["email"] == who["email"]]
    return web.json_response({"ok": True, "requests": mine[:50]})


async def send_support(request: web.Request) -> web.Response:
    import secrets as _s

    who = _need(request, "support")
    site = request.app[SITE]
    body = await _body(request)
    retry = str(body.get("retry") or "")
    if retry:
        req = next((r for r in site.support if r["id"] == retry), None)
        if not req or req["status"] == "sent":
            _refuse(404, "That request isn't waiting to go.")
    else:
        subject = " ".join(str(body.get("subject") or "").split())[:120]
        detail = str(body.get("detail") or "").strip()[:4000]
        if not subject or not detail:
            return web.json_response({"ok": False, "error": "Say what the problem is, and what's happening."}, status=422)
        flat = str(body.get("flat") or "")
        if flat:
            _flat_ok(request, who, flat)
        kind = str(body.get("kind") or "problem")
        urgency = str(body.get("urgency") or "normal")
        if kind not in SUPPORT_KINDS or urgency not in SUPPORT_URGENCY:
            return web.json_response({"ok": False, "error": "Choose what it's about and how urgent it is."}, status=422)
        req = {"id": f"SUP-{_s.token_hex(4).upper()}", "subject": subject, "detail": detail, "kind": kind, "urgency": urgency, "flat": flat,
               "name": who["name"], "email": who["email"], "at": site.clock(), "status": "waiting", "why": ""}
        site.support.append(req)
    why = await site.ask_support(req)
    req.update({"status": "sent" if not why else "waiting", "why": why, "sent": site.clock() if not why else 0})
    site.save_support()
    site.note(f"Asked Luxeia for help ({req['id']}): {req['subject']}" + ("" if not why else f". Not sent yet: {why}"), who["name"], req["flat"])
    return web.json_response({"ok": True, "request": req, "sent": not why,
                              "requests": [r for r in reversed(site.support) if "staff" in who["rights"] or r["email"] == who["email"]][:50]})


# --- commissioning (commissioning.py, docs/commissioning.md) -----------------------------
STATUS_WORDS = {"todo": "Not started", "progress": "In progress", "ready": "Ready to sign off", "signed": "Signed off", "attention": "Signed off, needs a look"}


def _flat_sheet(site: Site, fid: str) -> dict:
    c = site.commissioning
    floor = site.building.flat(fid).floor
    auto = c.flat_auto(fid, site.flats.get(fid), site.floors.get(floor, {}))
    proved = c.leak_proved(fid)
    w = (site.flats.get(fid) or {}).get("water") or {}
    if w.get("sensor") and w.get("valve") is not None:  # only a flat with both can shut its own water off
        auto.append({"id": "proved", "text": "The leak shut-off has been seen working (the sensor wetted, the water off)", "ok": bool(proved),
                     "why": "" if proved else "Not seen yet: do the leak test and the system ticks this by itself", "at": proved or None})
    changed = c.devices_check(f"flat:{fid}", site.flats.get(fid))
    if changed:
        auto.append(changed)
    return {**c.sheet(f"flat:{fid}", auto, c.flat_has(site.flats.get(fid))), "flat": fid, "floor": floor}


def _floor_sheet(site: Site, floor: str, flats: list[dict]) -> dict:
    st = site.floors.get(floor, {})
    signed = sum(1 for f in flats if f["status"] == "signed")
    auto = [
        {"id": "online", "text": "Its controller is answering", "ok": bool(st.get("online")), "why": "Its controller isn't answering"},
        {"id": "ha", "text": "Its Home Assistant is answering", "ok": st.get("ha") == "ok", "why": f"Its Home Assistant is {st.get('ha') or 'not heard from'}"},
        {"id": "ready", "text": "Every flat is mapped and its leak protection saved", "ok": bool(st.get("ready")), "why": "Not ready yet (its log says which flat)"},
        {"id": "flats", "text": "Every flat on the floor is signed off", "ok": bool(flats) and signed == len(flats), "why": f"{signed} of {len(flats)} signed off"},
    ]
    return {**site.commissioning.sheet(f"floor:{floor}", auto), "floor": floor, "version": st.get("version", "")}


def _building_sheet(site: Site, floors: list[dict]) -> dict:
    signed = sum(1 for f in floors if f["status"] == "signed")
    phones = len(site.phone_list())
    with_email = sum(1 for t in site.tenancies if t.get("email"))
    w = site.watched
    auto = [
        {"id": "bus", "text": "The site bus is connected", "ok": bool(site.bus_ok), "why": "The site bus isn't connected"},
        {"id": "luxeia", "text": "Luxeia's update server hears from the building", "ok": bool(w and w.last_beat), "why": "Not yet: put the facilities controller's set-up code in its add-on"},
        {"id": "phones", "text": "At least one phone is signed in for alerts", "ok": phones > 0, "why": "No phones yet: sign facilities' phones in to this NUC's Home Assistant app"},
        {"id": "tenancies", "text": "Tenancies are in, with tenants' emails", "ok": with_email > 0, "why": "No tenancies with emails yet (Tenancies › Import from a spreadsheet)"},
        {"id": "tenant_app", "text": "The tenants' app opens from the internet (the building's tunnel)", "ok": site.tenant_check == "ok",
         "why": "Not checked yet: it's checked within a minute of starting" if site.tenant_check == "checking" else
                TENANT_CHECK_WORDS[site.tenant_check].capitalize()},
        {"id": "floors", "text": "Every floor is signed off", "ok": bool(floors) and signed == len(floors), "why": f"{signed} of {len(floors)} floors signed off"},
    ]
    return site.commissioning.sheet("building", auto)


def _commissioning_view(site: Site, who: dict) -> dict:
    flats_ok = visible_flats(site, who)
    floors_ok = visible_floors(site, who)
    floors = []
    every = []
    for fl in site.building.floors:
        if fl.id not in floors_ok:
            continue
        flats = [_flat_sheet(site, f.id) for f in site.building.flats_on(fl.id) if f.id in flats_ok]
        every += flats
        fs = _floor_sheet(site, fl.id, flats)
        fs["flats"] = [{k: f[k] for k in ("flat", "status", "done", "total")} for f in flats]
        floors.append(fs)
    whole = not who.get("scope")
    out = {"ok": True, "floors": floors, "words": STATUS_WORDS, "tests": site.commissioning.tests,
           "counts": {"flats": len(every), "flats_signed": sum(1 for f in every if f["status"] == "signed"),
                      "flats_ready": sum(1 for f in every if f["status"] == "ready"),
                      "flats_attention": sum(1 for f in every if f["status"] == "attention"),
                      "floors": len(floors), "floors_signed": sum(1 for f in floors if f["status"] == "signed")}}
    if whole:
        out["building"] = _building_sheet(site, floors)
    return out


def _scope_ok(request: web.Request, who: dict, scope: str) -> str:
    site = request.app[SITE]
    if scope.startswith("flat:"):
        _flat_ok(request, who, scope[5:])
    elif scope.startswith("floor:"):
        if scope[6:] not in visible_floors(site, who):
            _refuse(404, "That floor isn't one of yours.")
    elif scope == "building":
        if who.get("scope"):
            _refuse(403, "Only someone who covers the whole building can sign off the building's tests.")
    else:
        _refuse(404, "Choose a flat, a floor or the building.")
    return scope


def _scope_words(scope: str) -> str:
    return "the building" if scope == "building" else f"floor {scope[6:]}" if scope.startswith("floor:") else f"flat {scope[5:]}"


async def get_commissioning(request: web.Request) -> web.Response:
    who = _need(request, "view")
    return web.json_response(_commissioning_view(request.app[SITE], who))


async def get_commission_flat(request: web.Request) -> web.Response:
    who = _need(request, "view")
    fid = request.match_info["flat"]
    _flat_ok(request, who, fid)
    return web.json_response({"ok": True, "sheet": _flat_sheet(request.app[SITE], fid), "words": STATUS_WORDS})


async def commission_tick(request: web.Request) -> web.Response:
    who = _need(request, "commission")
    site = request.app[SITE]
    body = await _body(request)
    scope = _scope_ok(request, who, str(body.get("scope") or ""))
    test = str(body.get("test") or "")
    done = bool(body.get("done"))
    was_signed = scope in site.commissioning.signed
    error = site.commissioning.tick(scope, test, done, who["name"], body.get("note", ""))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    kind = scope.split(":")[0]
    text = next(t["text"] for t in site.commissioning.tests[kind] if t["id"] == test)
    site.note(f"Commissioning, {_scope_words(scope)}: {'passed' if done else 'not passed any more'}: {text}"
              + (" (so it isn't signed off now)" if was_signed and not done else ""), who["name"], scope[5:] if scope.startswith("flat:") else "")
    return web.json_response({"ok": True, **({"sheet": _flat_sheet(site, scope[5:])} if scope.startswith("flat:") else {}), **_commissioning_view(site, who)})


async def commission_sign(request: web.Request) -> web.Response:
    who = _need(request, "commission")
    site = request.app[SITE]
    body = await _body(request)
    scope = _scope_ok(request, who, str(body.get("scope") or ""))
    view = _commissioning_view(site, who)
    if body.get("undo"):
        if site.commissioning.unsign(scope):
            site.note(f"Commissioning: {_scope_words(scope)} no longer signed off", who["name"], scope[5:] if scope.startswith("flat:") else "")
    else:
        if scope.startswith("flat:"):
            sheet = _flat_sheet(site, scope[5:])
        elif scope.startswith("floor:"):
            sheet = next(f for f in view["floors"] if f["floor"] == scope[6:])
        else:
            sheet = view["building"]
        if sheet["status"] != "ready":
            left = [a["text"] for a in sheet["auto"] if not a["ok"]] + [h["text"] for h in sheet["hand"] if not h["done"]]
            return web.json_response({"ok": False, "error": "Not everything has passed yet: " + "; ".join(left[:4]) + ("…" if len(left) > 4 else "")}, status=422)
        site.commissioning.sign(scope, who["name"], body.get("note", ""),
                                (site.flats.get(scope[5:]) or {}).get("devices") or [] if scope.startswith("flat:") else None)
        site.note(f"Commissioning: {_scope_words(scope)} signed off", who["name"], scope[5:] if scope.startswith("flat:") else "")
    view = _commissioning_view(site, who)
    return web.json_response({"ok": True, **({"sheet": _flat_sheet(site, scope[5:])} if scope.startswith("flat:") else {}), **view})


async def put_commission_tests(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    error = site.commissioning.save_tests(await _body(request))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.note("Commissioning tests changed", who["name"])
    return web.json_response(_commissioning_view(site, who))


async def commissioning_csv(request: web.Request) -> web.Response:
    """The commissioning record: every flat, floor and the building, each test, who and when."""
    from . import safecsv
    import io
    from datetime import datetime
    from zoneinfo import ZoneInfo

    who = _need(request, "view")
    site = request.app[SITE]
    tz = ZoneInfo(site.building.timezone)
    t = lambda at: datetime.fromtimestamp(at, tz).strftime("%Y-%m-%d %H:%M") if at else ""  # noqa: E731
    view = _commissioning_view(site, who)
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Where", "Status", "Test", "Kind", "Passed", "By", "When", "Note"])
    sheets = [_flat_sheet(site, f["flat"]) for fl in view["floors"] for f in fl["flats"]] + view["floors"] + ([view["building"]] if "building" in view else [])
    for sh in sheets:
        where = _scope_words(sh["scope"]).capitalize()
        status = STATUS_WORDS[sh["status"]]
        for a in sh["auto"]:
            w.writerow([where, status, a["text"], "Automatic", "Yes" if a["ok"] else "No", "", t(a.get("at") or 0), a["why"]])
        for h in sh["hand"]:
            w.writerow([where, status, h["text"], "By hand", "Yes" if h["done"] else "No", h.get("by", ""), t(h.get("at", 0)), h.get("note", "")])
        if sh["signed"]:
            w.writerow([where, status, "Signed off", "", "Yes", sh["signed"]["by"], t(sh["signed"]["at"]), sh["signed"].get("note", "")])
    site.note("Downloaded the commissioning record", who["name"])
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{site.building.key.replace("/", "-")}-commissioning.csv"'})


SUPPORT_KINDS = {"problem": "Something isn't working", "question": "A question", "change": "A change to the system", "device": "A device to replace or add"}
SUPPORT_URGENCY = {"normal": "Normal", "soon": "Soon: it's affecting tenants", "urgent": "Urgent: safety or water"}


# --- reports ---------------------------------------------------------------------------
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


def _report_floors(site: Site, who: dict) -> set[str] | None:
    """Someone limited to some floors gets a report of only those."""
    return visible_floors(site, who) if who.get("scope") else None


async def get_report(request: web.Request) -> web.Response:
    who = _need(request, "view", "reports")
    site = request.app[SITE]
    first, last = _report_dates(request)
    return web.json_response({"ok": True, "report": await site.report(first, last, floors=_report_floors(site, who))})


async def get_report_csv(request: web.Request) -> web.Response:
    from . import reports

    who = _need(request, "view", "reports")
    site = request.app[SITE]
    first, last = _report_dates(request)
    table = request.match_info["table"]
    if table not in ("flats", "periods", "alerts"):
        raise web.HTTPNotFound()
    floors = _report_floors(site, who)
    report = await site.report(first, last, floors=floors)
    if table == "flats":
        text = reports.csv_flats(report)
    elif table == "periods":
        text = reports.csv_periods(report, site.building.timezone)
    else:
        text = reports.csv_alerts(site.scoped(floors)[1], report["range"]["start"], report["range"]["end"], site.building.timezone)
    site.note(f"Downloaded the {table} report for {first.isoformat()} to {last.isoformat()}", who["name"])
    name = f"{site.building.key.replace('/', '-')}-{table}-{first.isoformat()}-to-{last.isoformat()}.csv"
    # A byte-order mark, so Excel reads £ and ° properly
    return web.Response(body=("﻿" + text).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --- Luxeia's updates ------------------------------------------------------------------
def _updates(request: web.Request):
    u = getattr(request.app[SITE], "updates", None)
    if not u:
        raise web.HTTPServiceUnavailable(text=json.dumps({"ok": False, "error": "Luxeia's updates aren't set up on this building yet (its set-up code)."}),
                                         content_type="application/json")
    return u


async def get_updates(request: web.Request) -> web.Response:
    _need(request, "view")
    return web.json_response({"ok": True, **_updates(request).status()})


async def put_updates_hold(request: web.Request) -> web.Response:
    who = _need(request, "updates")
    body = await _body(request)
    error = _updates(request).hold(body.get("until"), str(body.get("reason") or ""), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=400)
    return web.json_response({"ok": True, **_updates(request).status()})


async def post_updates_retry(request: web.Request) -> web.Response:
    who = _need(request, "updates")
    _updates(request).retry(who["name"])
    return web.json_response({"ok": True, **_updates(request).status()})


# --- settings and phone alerts -------------------------------------------------------
async def get_settings(request: web.Request) -> web.Response:
    _need(request, "settings")
    site = request.app[SITE]
    # The building's own policies have their own page (Policies)
    schema = [x for x in site_settings.SCHEMA if x["kind"] != "policies"]
    return web.json_response({"schema": schema, "values": {x["path"]: site_settings.get(site.settings(), x["path"]) for x in schema},
                              "defaults": {x["path"]: site_settings.get(site.default_settings, x["path"]) for x in schema}})


async def put_settings(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    body = await _body(request)
    if "policies.custom" in (body.get("values") or {}):
        # The building's own policies are changed only through their own page (Luxeia makes them)
        return web.json_response({"ok": False, "error": "The building's own policies are changed on the Policies page."}, status=422)
    problems = request.app[SITE].save_settings(body.get("values") or {}, who["name"])
    if problems:
        return web.json_response({"ok": False, "error": " ".join(problems)}, status=422)
    return await get_settings(request)


async def get_notify(request: web.Request) -> web.Response:
    _need(request, "settings")
    site = request.app[SITE]
    from .notify import AUTO_ACTIONS

    return web.json_response({"rules": site.notifier.rules, "options": site.notifier.options, "names": ALERT_NAMES,
                              "can_act": {k: done for k, (_, done) in AUTO_ACTIONS.items()}, "luxeia_ready": bool(site.watched),
                              "phones": site.phone_list(), "connected": bool(site.phones and site.phones.connected),
                              "error": site.phones.error if site.phones else "Phone alerts need the facilities NUC's Home Assistant."})


async def put_notify(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    body = await _body(request)
    error = request.app[SITE].save_notify(body.get("rules"), body.get("options"), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    return await get_notify(request)


# --- text alerts (texts.py) ----------------------------------------------------------
async def get_texts(request: web.Request) -> web.Response:
    _need(request, "settings")
    site = request.app[SITE]
    return web.json_response({"ok": True, **site.texts.view(site.staff.list()), "luxeia_ready": bool(site.watched)})


async def put_texts(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    body = await _body(request)
    was = site.texts.config["on"]
    error = site.texts.set_config(body, set(site.staff.people))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    on = site.texts.config["on"]
    site.note("Text alerts " + ("switched on" if on and not was else "switched off" if was and not on else "changed"), who["name"])
    return await get_texts(request)


async def test_text(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    body = await _body(request)
    p = site.staff.people.get(str(body.get("email") or ""))
    if not p or not p.get("mobile"):
        return web.json_response({"ok": False, "error": "Add their mobile on their Staff page first."}, status=422)
    error = await site.send_text(p["mobile"], f"Luxeia · {site.building.name}: a test text from {who['name']}, to check text alerts reach you. No need to reply.",
                                 f"test:{p['mobile']}:{int(site.clock())}")
    if error:
        return web.json_response({"ok": False, "error": f"The test couldn't be sent: {error}."}, status=422)
    site.note(f"Test text sent to {p.get('name')}", who["name"])
    return web.json_response({"ok": True})


async def test_notify(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    body = await _body(request)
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


# --- staff and roles -------------------------------------------------------------------
def _staff_view(request: web.Request, who: dict) -> dict:
    st = request.app[STAFF]
    site = request.app[SITE]
    return {"ok": True, "people": st.list(), "roles": st.roles(), "rights": [{"key": k, "group": g, "label": l} for k, g, l in RIGHTS],
            "floors": [f.id for f in site.building.floors], "phones": site.phone_list(), "me": who}


async def get_staff(request: web.Request) -> web.Response:
    who = _need(request, "staff")
    return web.json_response(_staff_view(request, who))


async def add_staff(request: web.Request) -> web.Response:
    who = _need(request, "staff")
    person, password, error = request.app[STAFF].create(await _body(request), who)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    request.app[SITE].note(f"Added {person['name']} as {person['role_label'].lower()}", who["name"])
    return web.json_response({**_staff_view(request, who), "person": person, "password": password})


def _describe_change(before: dict, after: dict) -> str:
    said = []
    if before["role"] != after["role"]:
        said.append(f"now {after['role_label'].lower()}")
    if before["scope"] != after["scope"]:
        said.append("floors " + (", ".join(after["scope"]) if after["scope"] else "all"))
    if before["status"] != after["status"]:
        said.append("switched off" if after["status"] == "suspended" else "switched back on")
    if (before["from"], before["until"]) != (after["from"], after["until"]):
        said.append(f"access {after['from'] or 'now'} to {after['until'] or 'no end'}")
    if before["name"] != after["name"]:
        said.append(f"renamed {after['name']}")
    if (before["phone"], before["company"]) != (after["phone"], after["company"]):
        said.append("details changed")
    return ", ".join(said)


async def update_staff(request: web.Request) -> web.Response:
    who = _need(request, "staff")
    st = request.app[STAFF]
    email = request.match_info["email"].lower()
    before = st.public(email) if email in st.people else None
    person, error = st.update(email, await _body(request), who)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    said = _describe_change(before, person)
    if said:
        request.app[SITE].note(f"{person['name']}'s account: {said}", who["name"])
    return web.json_response({**_staff_view(request, who), "person": person})


async def reset_staff_password(request: web.Request) -> web.Response:
    who = _need(request, "staff")
    st = request.app[STAFF]
    email = request.match_info["email"].lower()
    password, error = st.reset_password(email, who)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    request.app[SITE].note(f"Gave {st.people[email]['name']} a new temporary password", who["name"])
    return web.json_response({"ok": True, "password": password})


async def remove_staff(request: web.Request) -> web.Response:
    who = _need(request, "staff")
    st = request.app[STAFF]
    email = request.match_info["email"].lower()
    name = st.people.get(email, {}).get("name", email)
    error = st.delete(email, who)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    request.app[SITE].note(f"Removed {name}'s account", who["name"])
    return web.json_response(_staff_view(request, who))


async def put_role(request: web.Request) -> web.Response:
    who = _need(request, "staff")
    st = request.app[STAFF]
    role = request.match_info["role"]
    body = await _body(request)
    error = st.set_role_rights(role, body.get("rights") or [], who)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    label = next(r["label"] for r in st.roles() if r["key"] == role)
    request.app[SITE].note(f"Changed what a {label.lower()} can do", who["name"])
    return web.json_response(_staff_view(request, who))


# --- jobs ------------------------------------------------------------------------------
def _people(request: web.Request) -> dict:
    return request.app[STAFF].people


def _jobs_view(request: web.Request, who: dict) -> dict:
    site = request.app[SITE]
    st = request.app[STAFF]
    jobs = [j for j in site.jobs.jobs if job_visible(site, j, who)]
    # who a job can be given to: anyone who works jobs, and whose floors include it (the app filters per job)
    workers = [{"email": p["email"], "name": p["name"], "role_label": p["role_label"], "scope": p["scope"],
                "company": p["company"], "active": p["status"] == "active"} for p in st.list()
               if "jobs.work" in st.rights_of(p["role"])] if "jobs.manage" in who["rights"] else []
    names = {e: p["name"] for e, p in st.people.items()}
    return {"ok": True, "jobs": [{**j, "assignee_name": names.get(j.get("assignee"), "")} for j in jobs], "workers": workers,
            "settings": site.jobs.settings, "priorities": jb.PRIORITIES, "statuses": jb.STATUSES, "sources": jb.SOURCES,
            "auto_names": {k: ALERT_NAMES.get(k, k) for k in jb.AUTO_KINDS}}


async def job_photo(request: web.Request) -> web.StreamResponse:
    """A photo on a job (a tenant's report from their phone), for whoever may see the job."""
    who = _need(request)
    site = request.app[SITE]
    job = site.jobs.get(request.match_info["id"])
    if not job or not job_visible(site, job, who):
        _refuse(404, "That job isn't one of yours.")
    try:
        n = int(request.match_info["n"])
    except ValueError:
        n = 0
    path = site.photo(job["id"], n) if 1 <= n <= 10 else None
    if not path:
        _refuse(404, "That photo isn't here.")
    return web.FileResponse(path, headers={"Content-Type": "image/jpeg", "Cache-Control": "private, max-age=3600"})


async def add_job_photos(request: web.Request) -> web.Response:
    """Photos added to a job: by whoever manages jobs, or the person it's given to."""
    who = _need(request)
    site = request.app[SITE]
    job = site.jobs.get(request.match_info["id"])
    if not job or not job_visible(site, job, who):
        _refuse(404, "That job isn't one of yours.")
    if "jobs.manage" not in who["rights"] and not (job.get("assignee") == who["email"] and "jobs.work" in who["rights"]):
        _refuse(403, CANT)
    body = await _body(request, PHOTOS_BODY)
    job, why = site.add_job_photos(job["id"], body.get("photos"), who["name"])
    if not job:
        return web.json_response({"ok": False, "error": why}, status=422)
    site.note(f"Photos added to {job['id']}: {job['title']}", who["name"], job["flat"], job=job["id"])
    return web.json_response({**_jobs_view(request, who), "job": job})


# --- move-out inspections (inspections.py): through their job -----------------------------
def _inspection(request: web.Request, work: bool = False) -> tuple[dict, dict, dict]:
    """(who, the inspection, its job), or refused: seen by whoever sees its job; changed by whoever
    manages jobs or has the job given to them."""
    who = _need(request)
    site = request.app[SITE]
    ins = site.inspections.get(request.match_info["id"])
    job = site.jobs.get(ins["job"]) if ins else None
    if not ins or not job or not job_visible(site, job, who):
        _refuse(404, "That inspection isn't one of yours.")
    if work and "jobs.manage" not in who["rights"] and not (job.get("assignee") == who["email"] and "jobs.work" in who["rights"]):
        _refuse(403, CANT)
    return who, ins, job


def _ins_view(site, ins: dict) -> dict:
    return {"ok": True, "inspection": {**ins, "counts": site.inspections.counts(ins)}}


async def start_inspection(request: web.Request) -> web.Response:
    who = _need(request)
    site = request.app[SITE]
    body = await _body(request)
    job = site.jobs.get(str(body.get("job") or ""))
    if not job or not job_visible(site, job, who):
        _refuse(404, "That job isn't one of yours.")
    if "jobs.manage" not in who["rights"] and not (job.get("assignee") == who["email"] and "jobs.work" in who["rights"]):
        _refuse(403, CANT)
    ins, why = site.start_inspection(job, who["name"])
    if not ins:
        return web.json_response({"ok": False, "error": why}, status=422)
    if not ins.get("readings"):
        await site.inspection_readings(ins)
    return web.json_response(_ins_view(site, ins))


async def get_inspection(request: web.Request) -> web.Response:
    _, ins, _ = _inspection(request)
    return web.json_response(_ins_view(request.app[SITE], ins))


async def set_inspection_item(request: web.Request) -> web.Response:
    who, ins, job = _inspection(request, work=True)
    site = request.app[SITE]
    body = await _body(request)
    why = site.inspections.set_item(ins, request.match_info["n"], body.get("status"), body.get("note"))
    if why:
        return web.json_response({"ok": False, "error": why}, status=422)
    it = site.inspections.item(ins, request.match_info["n"])
    if "status" in body:
        site.note(f"Move-out inspection {ins['id']}: {it['name']}: {({'good': 'good', 'work': 'needs work', 'todo': 'not checked'})[it['status']]}",
                  who["name"], ins["flat"], job=job["id"])
    return web.json_response(_ins_view(site, ins))


async def add_inspection_photos(request: web.Request) -> web.Response:
    who, ins, job = _inspection(request, work=True)
    site = request.app[SITE]
    it = site.inspections.item(ins, request.match_info["n"])
    if not it or ins.get("signed"):
        return web.json_response({"ok": False, "error": "That item can't take photos now."}, status=422)
    body = await _body(request, PHOTOS_BODY)
    have = int(it.get("photos") or 0)
    photos, why = site.read_photos(body.get("photos"), min(5, 8 - have))
    if why or not photos:
        return web.json_response({"ok": False, "error": why or "An item keeps at most 8 photos."}, status=422)
    site.keep_photos(f"{ins['id']}-{it['id']}", photos, have + 1)
    it["photos"] = have + len(photos)
    site.inspections.save()
    return web.json_response(_ins_view(site, ins))


async def inspection_photo(request: web.Request) -> web.StreamResponse:
    _, ins, _ = _inspection(request)
    site = request.app[SITE]
    try:
        k = int(request.match_info["k"])
    except ValueError:
        k = 0
    path = site.photo(f"{ins['id']}-{request.match_info['n']}", k) if 1 <= k <= 20 else None
    if not path:
        _refuse(404, "That photo isn't here.")
    return web.FileResponse(path, headers={"Content-Type": "image/jpeg", "Cache-Control": "private, max-age=3600"})


async def inspection_readings(request: web.Request) -> web.Response:
    _, ins, _ = _inspection(request, work=True)
    site = request.app[SITE]
    await site.inspection_readings(ins)
    return web.json_response(_ins_view(site, ins))


async def raise_inspection_jobs(request: web.Request) -> web.Response:
    who, ins, job = _inspection(request)
    if "jobs.manage" not in who["rights"]:
        _refuse(403, CANT)
    site = request.app[SITE]
    made = site.raise_inspection_jobs(ins, who["name"], _people(request))
    return web.json_response({**_ins_view(site, ins), "raised": [j["id"] for j in made]})


async def sign_inspection(request: web.Request) -> web.Response:
    who, ins, job = _inspection(request, work=True)
    site = request.app[SITE]
    body = await _body(request)
    if body.get("undo"):
        if "jobs.manage" not in who["rights"]:
            _refuse(403, CANT)
        site.inspections.unsign(ins)
        site.note(f"Move-out inspection {ins['id']}: sign-off undone", who["name"], ins["flat"], job=job["id"])
        return web.json_response(_ins_view(site, ins))
    why = site.inspections.sign(ins, who["name"])
    if why:
        return web.json_response({"ok": False, "error": why}, status=422)
    c = site.inspections.counts(ins)
    site.note(f"Move-out inspection {ins['id']} signed off: {c['work']} item{'s' if c['work'] != 1 else ''} needing work", who["name"], ins["flat"], job=job["id"])
    return web.json_response(_ins_view(site, ins))


async def inspection_pdf(request: web.Request) -> web.Response:
    from .inspections import report_pdf

    _, ins, _ = _inspection(request)
    site = request.app[SITE]

    def photo(key, n):
        p = site.photo(key, n)
        return p.read_bytes() if p else None
    data = report_pdf(ins, site.building.name, site.building.timezone, photo)
    return web.Response(body=data, content_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="move-out-inspection-flat-{ins["flat"]}-{ins["id"]}.pdf"'})


async def clear_history(request: web.Request) -> web.Response:
    """Every job and/or the alerts' history: Luxeia only, with the building's name typed to confirm."""
    who = _need(request)
    if who["role"] != "owner":
        _refuse(403, "Only Luxeia can clear the jobs and alerts.")
    site = request.app[SITE]
    body = await _body(request)
    if str(body.get("confirm") or "").strip().lower() != site.building.name.strip().lower():
        return web.json_response({"ok": False, "error": f"Type the building's name, {site.building.name}, to confirm."}, status=422)
    jobs, alerts = bool(body.get("jobs")), bool(body.get("alerts"))
    if not (jobs or alerts):
        return web.json_response({"ok": False, "error": "Choose what to clear."}, status=422)
    out = site.clear_history(jobs, alerts, who["name"])
    return web.json_response({"ok": True, **out})


async def get_jobs(request: web.Request) -> web.Response:
    who = _need(request)
    if not ({"view", "jobs.work", "jobs.manage"} & set(who["rights"])):
        _refuse(403, CANT)
    return web.json_response(_jobs_view(request, who))


async def jobs_csv(request: web.Request) -> web.Response:
    """Every job the person can see, open and done, as a spreadsheet (the Jobs page's Download)."""
    from . import safecsv
    import io
    from datetime import datetime
    from zoneinfo import ZoneInfo

    who = _need(request)
    if not ({"view", "jobs.work", "jobs.manage"} & set(who["rights"])):
        _refuse(403, CANT)
    site = request.app[SITE]
    tz = ZoneInfo(site.building.timezone)
    day = lambda t: datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d %H:%M") if t else ""
    view = _jobs_view(request, who)
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Job", "What", "Where", "Priority", "Status", "Given to", "Raised", "Raised by", "From", "Due", "Closed", "Closed by", "Notes"])
    for j in sorted(view["jobs"], key=lambda x: x["created"]):
        where = f"Flat {j['flat']}" if j.get("flat") else f"Floor {j['floor']}" if j.get("floor") else "The whole building"
        w.writerow([j["id"], j["title"], where, jb.PRIORITIES.get(j["priority"], j["priority"]), jb.STATUSES.get(j["status"], j["status"]),
                    j.get("assignee_name", ""), day(j["created"]), j.get("by", ""), jb.SOURCES.get(j.get("source"), ""), day(j["due"]),
                    day(j.get("closed")), j.get("closed_by", ""), len(j.get("notes") or [])])
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{site.building.key.replace("/", "-")}-jobs.csv"'})


def _where_ok(request: web.Request, who: dict, where: str) -> None:
    site = request.app[SITE]
    if where.startswith("flat:"):
        _flat_ok(request, who, where[5:])
    elif where.startswith("floor:"):
        if where[6:] not in visible_floors(site, who):
            _refuse(404, "That floor isn't one of yours.")
    elif who.get("scope"):
        _refuse(403, "Only someone who covers the whole building can raise a job for the whole building.")


def _assignee_ok(request: web.Request, job_where: str, email: str) -> str:
    """'' or why that person can't be given it."""
    if not email:
        return ""
    st = request.app[STAFF]
    p = st.people.get(email)
    if not p or "jobs.work" not in st.rights_of(p["role"]):
        return "Choose someone who works on jobs."
    scope = p.get("scope") or []
    site = request.app[SITE]
    if scope:
        floor = site.building.flat(job_where[5:]).floor if job_where.startswith("flat:") else job_where[6:] if job_where.startswith("floor:") else ""
        if floor not in scope:
            return f"{p['name']} doesn't cover {'that floor' if floor else 'the whole building'}."
    if job_where == "building" and p["role"] == "contractor":
        return "Give a contractor a job in a flat or on a floor, so they only see where they're working."
    return ""


def _where_of(job: dict) -> str:
    return f"flat:{job['flat']}" if job.get("flat") else f"floor:{job['floor']}" if job.get("floor") else "building"


async def _tell_assignee(request: web.Request, job: dict) -> None:
    site = request.app[SITE]
    p = request.app[STAFF].people.get(job.get("assignee") or "")
    phone = (p or {}).get("phone")
    if not phone or not site.phones or not site.phones.connected or phone not in site.phone_list():
        return
    url = (site.notifier.options.get("app_url") or "").rstrip("/")
    where = f"Flat {job['flat']}" if job.get("flat") else f"Floor {job['floor']}" if job.get("floor") else "The building"
    error = await site.phones.send(phone, payload({"title": f"A job for you: {job['title']}", "message": f"{where} · {jb.PRIORITIES[job['priority']]} · {job['id']}",
                                                    "tag": f"luxeia-job-{job['id']}", "critical": job["priority"] == "P1", "actions": []},
                                                   f"{url}/#/job/{job['id']}" if url else ""))
    if not error:
        site.note(f"Told {p['name']} about {job['id']} on their phone", "system", job.get("flat", ""), job=job["id"])


async def add_job(request: web.Request) -> web.Response:
    who = _need(request, "jobs.manage")
    site = request.app[SITE]
    body = await _body(request)
    where = str(body.get("where") or "building")
    _where_ok(request, who, where)
    error = _assignee_ok(request, where, str(body.get("assignee") or "").lower())
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    extra = {}
    if body.get("alert_key"):
        alert = site.alert(str(body["alert_key"]))
        if alert:
            extra = {"alert_key": alert["key"], "alert_since": alert.get("since") or site.clock()}
    job, error = site.jobs.create(body, who["name"], site.flat_ids, set(site.floors), _people(request), **extra)
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.note(f"Raised {job['id']}: {job['title']}", who["name"], job["flat"], job=job["id"])
    site.tell_job(job)
    await _tell_assignee(request, job)
    return web.json_response({**_jobs_view(request, who), "job": job})


async def update_job(request: web.Request) -> web.Response:
    who = _need(request)
    site = request.app[SITE]
    job = site.jobs.get(request.match_info["id"])
    if not job or not job_visible(site, job, who):
        _refuse(404, "That job isn't one of yours.")
    body = await _body(request)
    manage = "jobs.manage" in who["rights"]
    if not manage:
        # the person doing it can say where it's got to, and nothing else
        if job.get("assignee") != who["email"] or "jobs.work" not in who["rights"]:
            _refuse(403, CANT)
        if set(body) - {"status"} or body.get("status") not in jb.WORKER_STATUSES or job["status"] in jb.CLOSED:
            _refuse(403, "You can start it, say it's waiting, or say it's done.")
    if "where" in body:
        _where_ok(request, who, str(body["where"]))
    if "assignee" in body or "where" in body:
        error = _assignee_ok(request, str(body.get("where") or _where_of(job)), str(body.get("assignee", job.get("assignee")) or "").lower())
        if error:
            return web.json_response({"ok": False, "error": error}, status=422)
    before = job.get("assignee")
    was = job["status"]
    job, said, error = site.jobs.update(job["id"], body, who["name"], site.flat_ids, set(site.floors), _people(request))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    if said:
        site.note(f"{job['id']} {', '.join(said)}: {job['title']}", who["name"], job["flat"], job=job["id"])
    site.tell_job(job)
    if job.get("check_id") and job["status"] == "done" and was != "done":
        # Finishing a planned check's job records it in the register, with the job's last note
        note = next((n["text"] for n in reversed(job["notes"]) if n.get("kind") != "system"), "")
        c, _ = site.maintenance.record(job["check_id"], site.maintenance.today().isoformat(), note or f"Done through {job['id']}", who["name"], job["id"])
        if c:
            site.note(f"Maintenance done ({c['last']}): {c['task']} (through {job['id']})", who["name"], job["flat"], job=job["id"])
    cleared = ""
    if job["status"] == "done" and was != "done" and str(job.get("alert_key") or "").endswith(":leak") and job.get("flat"):
        # A leak's job done is the leak dealt with (the owner, 21 December 2026): its alert is cleared
        # (and the water turned back on, where the flat has a valve), once the sensor is dry
        r = await site.command(job["flat"], "water.reopen", {"reason": f"{job['id']} marked done"}, who["name"])
        if r.get("ok"):
            cleared = f"Flat {job['flat']}'s leak alert is cleared."
            site.jobs.add_note(job["id"], "Marked done, so the leak alert was cleared (the water turned back on, where the flat has a valve).", "the site controller", "system")
        elif "already on" not in str(r.get("error") or ""):
            cleared = f"The leak alert stays: {r.get('error') or 'the floor did not answer'}"
            site.jobs.add_note(job["id"], f"Marked done, but the leak alert stays: {r.get('error') or 'the floor did not answer'}", "the site controller", "system")
    if job.get("assignee") and job["assignee"] != before:
        await _tell_assignee(request, job)
    return web.json_response({**_jobs_view(request, who), "job": site.jobs.get(job["id"]) or job, **({"leak": cleared} if cleared else {})})


async def add_job_note(request: web.Request) -> web.Response:
    who = _need(request)
    site = request.app[SITE]
    job = site.jobs.get(request.match_info["id"])
    if not job or not job_visible(site, job, who):
        _refuse(404, "That job isn't one of yours.")
    if "jobs.manage" not in who["rights"] and not (job.get("assignee") == who["email"] and "jobs.work" in who["rights"]):
        _refuse(403, CANT)
    body = await _body(request)
    job, error = site.jobs.add_note(job["id"], body.get("text"), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.note(f"Note on {job['id']}: {job['notes'][-1]['text'][:120]}", who["name"], job["flat"], job=job["id"])
    site.tell_job(job)
    return web.json_response({**_jobs_view(request, who), "job": job})


async def put_jobs_settings(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    error = site.jobs.save_settings(await _body(request))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.note("Job timings and jobs raised by themselves changed", who["name"])
    return web.json_response(_jobs_view(request, who))


# --- planned maintenance and compliance (maintenance.py, docs/maintenance.md) -------------
def _check_visible(site: Site, who: dict, c: dict) -> bool:
    w = c.get("where") or "building"
    if w.startswith("flat:"):
        return w[5:] in visible_flats(site, who)
    if w.startswith("floor:"):
        return w[6:] in visible_floors(site, who)
    return "view" in who["rights"]


def _maintenance_view(request: web.Request, who: dict) -> dict:
    site = request.app[SITE]
    m = site.maintenance
    flats = {k: v for k, v in site.flats.items() if k in visible_flats(site, who)}
    st = request.app[STAFF]
    names = {e: p["name"] for e, p in st.people.items()}
    checks = [{**m.view(c), "owner_name": names.get(c.get("owner"), "")} for c in m.checks if _check_visible(site, who, c)]
    return {"ok": True, "checks": checks, "settings": m.settings, "today": m.today().isoformat(),
            "flush": m.to_flush(flats, site.clock()), "batteries": m.batteries(flats, site.settings()["alerts"]["battery_low"]),
            "people": [{"email": p["email"], "name": p["name"]} for p in st.list() if p["status"] == "active" and "jobs.work" in st.rights_of(p["role"])]
            if "maintenance" in who["rights"] else []}


async def get_maintenance(request: web.Request) -> web.Response:
    who = _need(request, "view")
    return web.json_response(_maintenance_view(request, who))


def _check_where_ok(request: web.Request, who: dict, where: str) -> None:
    site = request.app[SITE]
    if where.startswith("flat:"):
        _flat_ok(request, who, where[5:])
    elif where.startswith("floor:"):
        if where[6:] not in visible_floors(site, who):
            _refuse(404, "That floor isn't one of yours.")
    elif who.get("scope"):
        _refuse(403, "Only someone who covers the whole building can change the building's checks.")


def _settle_check_job(site: Site, c: dict, status: str, why: str, by: str) -> None:
    """A check recorded straight from the register finishes its open job; one removed cancels it."""
    now = site.clock()
    for j in site.jobs.jobs:
        if j.get("check_id") == c["id"] and j["status"] not in ("done", "cancelled"):
            j["notes"].append({"at": now, "by": by, "text": why, "kind": "system"})
            j.update({"status": status, "closed": now, "closed_by": by})
            site.jobs.save()
            site.note(f"{j['id']} {'done' if status == 'done' else 'cancelled'}: {why}", by, j["flat"], job=j["id"])
            site.tell_job(j)


def _check_ok(request: web.Request, who: dict) -> dict:
    site = request.app[SITE]
    c = site.maintenance.get(request.match_info["id"])
    if not c or not _check_visible(site, who, c):
        _refuse(404, "That check isn't in the register any more.")
    return c


async def add_check(request: web.Request) -> web.Response:
    who = _need(request, "view", "maintenance")
    site = request.app[SITE]
    body = await _body(request)
    _check_where_ok(request, who, str(body.get("where") or "building"))
    c, error = site.maintenance.add(body, site.flat_ids, set(site.floors), _people(request))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.note(f"Added to the maintenance register: {c['task']}, every {c['every']} days", who["name"])
    return web.json_response(_maintenance_view(request, who))


async def update_check(request: web.Request) -> web.Response:
    who = _need(request, "view", "maintenance")
    site = request.app[SITE]
    c = _check_ok(request, who)
    body = await _body(request)
    if "where" in body:
        _check_where_ok(request, who, str(body["where"]))
    before = dict(c)
    c, error = site.maintenance.update(c["id"], body, site.flat_ids, set(site.floors), _people(request))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    said = [w for k, w in (("task", "renamed"), ("every", f"every {c['every']} days"), ("last", f"last done {c['last'] or 'not recorded'}"),
                           ("statutory", "statutory" if c["statutory"] else "not statutory"), ("owner", "owner changed"), ("where", "moved"), ("scope", "scope changed"))
            if before.get(k) != c.get(k)]
    if said:
        site.note(f"Maintenance register, {c['task']}: {', '.join(said)}", who["name"])
    return web.json_response(_maintenance_view(request, who))


async def remove_check(request: web.Request) -> web.Response:
    who = _need(request, "view", "maintenance")
    site = request.app[SITE]
    c = _check_ok(request, who)
    _check_where_ok(request, who, c["where"])
    site.maintenance.remove(c["id"])
    site.note(f"Removed from the maintenance register: {c['task']}", who["name"])
    _settle_check_job(site, c, "cancelled", "Its check was removed from the register.", who["name"])
    return web.json_response(_maintenance_view(request, who))


async def record_check(request: web.Request) -> web.Response:
    who = _need(request, "view", "maintenance")
    site = request.app[SITE]
    c = _check_ok(request, who)
    body = await _body(request)
    c, error = site.maintenance.record(c["id"], body.get("on"), body.get("note"), who["name"])
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    r = c["records"][-1]
    note = f" · “{r['note']}”" if r["note"] else ""
    site.note(f"Maintenance done ({r['on']}): {c['task']}{note}", who["name"])
    if site.maintenance.status(c) == "ok":  # a late entry that leaves it still due keeps its job
        _settle_check_job(site, c, "done", f"Recorded in the register as done on {r['on']}.", who["name"])
    return web.json_response(_maintenance_view(request, who))


async def put_maintenance_settings(request: web.Request) -> web.Response:
    who = _need(request, "settings")
    site = request.app[SITE]
    error = site.maintenance.save_settings(await _body(request))
    if error:
        return web.json_response({"ok": False, "error": error}, status=422)
    site.note("Maintenance settings changed", who["name"])
    return web.json_response(_maintenance_view(request, who))


async def maintenance_csv(request: web.Request) -> web.Response:
    from . import safecsv
    import io

    who = _need(request, "view")
    site = request.app[SITE]
    m = site.maintenance
    buf = io.StringIO()
    w = safecsv.writer(buf)
    w.writerow(["Check", "Where", "Scope", "Every (days)", "Statutory", "Last done", "Next due", "Status", "Done on", "By", "Note"])
    status = {"ok": "Up to date", "soon": "Due soon", "overdue": "Overdue", "never": "Never recorded"}
    for c in m.checks:
        if not _check_visible(site, who, c):
            continue
        where = "Whole building" if c["where"] == "building" else c["where"].replace("flat:", "Flat ").replace("floor:", "Floor ")
        head = [c["task"], where, c["scope"], c["every"], "Yes" if c["statutory"] else "No", c["last"], m.due(c).isoformat() if c["last"] else "", status[m.status(c)]]
        if not c["records"]:
            w.writerow(head + ["", "", ""])
        for r in reversed(c["records"]):
            w.writerow(head + [r["on"], r["by"], r["note"]])
    site.note("Downloaded the maintenance register", who["name"])
    name = f"{site.building.key.replace('/', '-')}-maintenance-{m.today().isoformat()}.csv"
    return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --- live updates ----------------------------------------------------------------------
def _live_message(site: Site, who: dict, kind: str, data) -> dict | None:
    """What this person sees of a change, or None for nothing."""
    if kind == "flat":
        return data if data.get("flat") in visible_flats(site, who) else None
    if kind == "floor":
        return data if data.get("floor") in visible_floors(site, who) else None
    if kind == "flats":
        return {"floor": data.get("floor")} if data.get("floor") in visible_floors(site, who) else None
    if kind == "occupancy":
        flats = visible_flats(site, who)
        return {k: v for k, v in data.items() if k in flats}
    if kind == "alerts":
        flats, floors = visible_flats(site, who), visible_floors(site, who)
        out = []
        for a in data:
            floor, flat = (a["key"].split(":") + ["", ""])[:2]
            if alert_visible(site, who, {"flat": flat, "floor": floor}, flats, floors):
                out.append(a)
        return out
    if kind == "log":
        return data if log_visible(site, who, data) else None
    if kind == "job":
        if not job_visible(site, data, who):
            return {"id": data["id"], "gone": True}
        names = {e: p["name"] for e, p in site.staff.people.items()} if site.staff else {}
        return {**data, "assignee_name": names.get(data.get("assignee"), "")}
    if kind == "bulk":
        # Control many flats: its progress, to those who can send one (a floor-limited person sees their own)
        return data if "control" in who["rights"] and (not who.get("scope") or data.get("by_email", "") == who["email"]) else None
    if kind in ("settings", "updates"):
        return data if "view" in who["rights"] else None
    if kind == "tenant_app":
        return data if "tenancies" in who["rights"] and data["flat"] in visible_flats(site, who) else None
    if kind == "texts":
        # Staff's mobiles and the text chain: only for those who can see Settings › Text alerts
        return data if "settings" in who["rights"] else None
    if kind in ("lockdown", "model", "jobs_cleared"):
        return data   # the building's level (a line on every page), "a new 3D model", "the jobs were cleared"
    # Anything new must say who sees it (the security review, 22 December 2026: staff's mobiles
    # reached contractors through a kind that fell through to everyone)
    return None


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
            who = _who(request)
            if not who:
                await ws.close(code=4001, message=b"signed out")
                return
            shown = _live_message(site, who, kind, data)
            if shown is not None:
                await ws.send_str(json.dumps({"type": kind, "data": shown, "now": site.clock()}))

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
async def index(request: web.Request) -> web.StreamResponse:
    from luxeia_site.buildstamp import stamp

    html = (request.app[APP_DIR] / "index.html").read_text()
    return web.Response(text=stamp(html, request.app[APP_BUILD]), content_type="text/html")


def _app_dir() -> Path | None:
    env = os.environ.get("LUXEIA_FACILITIES_APP")
    here = Path(__file__).resolve().parent
    for p in ([Path(env)] if env else []) + [here.parent / "facilities", here.parent.parent / "facilities-app"]:
        if (p / "index.html").exists():
            return p
    return None


def make_app(site: Site, staff: Staff, app_dir: Path | None = None, first_code: str | None = None,
             remote=None, remote_ports=()) -> web.Application:
    app = web.Application(client_max_size=PHOTOS_BODY, middlewares=[remote_gate, headers])
    app[SITE] = site
    app[STAFF] = staff
    app[SIGN_IN_FAILS] = {}
    app[REMOTE] = remote
    app[REMOTE_PORTS] = set(remote_ports or ())
    app[SIGN_IN_LOCK] = asyncio.Lock()
    # The add-on's "First account code" option (LUXEIA_FIRST_CODE), for the building's first account
    app[FIRST_CODE] = os.environ.get("LUXEIA_FIRST_CODE", "") if first_code is None else first_code
    site.staff = staff
    r = app.router
    r.add_post("/api/sign-in", sign_in)
    r.add_get("/api/security", get_security)
    r.add_post("/api/security/lockdown", start_lockdown)
    r.add_post("/api/security/renew", renew_keys)
    r.add_get("/api/secure", secure_address)
    r.add_get("/api/first-account", first_account_state)
    r.add_post("/api/first-account", first_account)
    r.add_post("/api/sign-out", sign_out)
    r.add_get("/api/me", me)
    r.add_put("/api/me", put_me)
    r.add_put("/api/me/password", change_password)
    r.add_put("/api/me/email", change_email)
    r.add_post("/api/me/sign-out-others", sign_out_others)
    r.add_put("/api/me/picture", put_picture)
    r.add_get("/api/pictures/{key}", get_picture)
    r.add_get("/api/building", building)
    r.add_post("/api/flats/{flat}/command", command)
    r.add_post("/api/tenancies", save_tenancy)
    r.add_put("/api/tenancies/{id}", save_tenancy)
    r.add_delete("/api/tenancies/{id}", remove_tenancy)
    r.add_post("/api/tenancies/{id}/invite", resend_invite)
    r.add_post("/api/tenancies/{id}/sign-out", sign_out_tenant)
    r.add_get("/api/log", audit)
    r.add_get("/api/log.csv", audit_csv)
    r.add_get("/api/jobs.csv", jobs_csv)
    r.add_get("/api/commissioning", get_commissioning)
    r.add_get("/api/commissioning.csv", commissioning_csv)
    r.add_get("/api/commissioning/flat/{flat}", get_commission_flat)
    r.add_post("/api/commissioning/tick", commission_tick)
    r.add_post("/api/commissioning/sign", commission_sign)
    r.add_put("/api/commissioning/tests", put_commission_tests)
    r.add_get("/api/policies", get_policies)
    r.add_put("/api/policies/{id}", put_policy)
    r.add_post("/api/custom-policies", save_custom_policy)
    r.add_put("/api/custom-policies", save_custom_policy)
    r.add_put("/api/custom-policies/{id}", save_custom_policy)
    r.add_delete("/api/custom-policies/{id}", save_custom_policy)
    r.add_post("/api/floors/{floor}/maintenance", floor_maintenance)
    r.add_get("/api/bulk", get_bulk)
    r.add_post("/api/bulk", post_bulk)
    r.add_post("/api/floors/{floor}/unblock", floor_unblock)
    r.add_get("/api/power", get_power)
    r.add_get("/api/devices", get_devices)
    r.add_get("/api/devices.csv", devices_csv)
    r.add_get("/api/building-model", get_building_model)
    r.add_get("/api/support", get_support)
    r.add_post("/api/support", send_support)
    r.add_get("/api/settings", get_settings)
    r.add_put("/api/settings", put_settings)
    r.add_get("/api/notify", get_notify)
    r.add_put("/api/notify", put_notify)
    r.add_post("/api/notify/test", test_notify)
    r.add_get("/api/texts", get_texts)
    r.add_put("/api/texts", put_texts)
    r.add_post("/api/texts/test", test_text)
    r.add_post("/api/alerts/on-it", on_it)
    r.add_post("/api/alerts/snooze", snooze)
    r.add_post("/api/alerts/wake", wake)
    r.add_post("/api/alerts/mute", mute)
    r.add_delete("/api/alerts/mute/{id}", unmute)
    r.add_get("/api/live", live)
    r.add_get("/api/reports", get_report)
    r.add_get("/api/reports/{table}.csv", get_report_csv)
    r.add_get("/api/updates", get_updates)
    r.add_put("/api/updates/hold", put_updates_hold)
    r.add_post("/api/updates/retry", post_updates_retry)
    r.add_get("/api/staff", get_staff)
    r.add_post("/api/staff", add_staff)
    r.add_put("/api/staff/{email}", update_staff)
    r.add_post("/api/staff/{email}/password", reset_staff_password)
    r.add_delete("/api/staff/{email}", remove_staff)
    r.add_put("/api/roles/{role}", put_role)
    r.add_get("/api/tenancies-template.csv", tenancy_template)
    r.add_get("/api/tenancies.csv", tenancies_csv)
    r.add_get("/api/flats/{id}/damp.csv", flat_damp_csv)
    r.add_get("/api/flats/{id}/sound.csv", flat_sound_csv)
    r.add_post("/api/tenancies-import", import_tenancies)
    r.add_post("/api/move-out", move_out)
    r.add_put("/api/turnover", put_turnover)
    r.add_get("/api/messages", get_messages)
    r.add_post("/api/messages", send_message)
    r.add_post("/api/messages/{id}/end", end_message)
    r.add_get("/api/maintenance", get_maintenance)
    r.add_get("/api/maintenance.csv", maintenance_csv)
    r.add_post("/api/maintenance", add_check)
    r.add_put("/api/maintenance-settings", put_maintenance_settings)
    r.add_put("/api/maintenance/{id}", update_check)
    r.add_delete("/api/maintenance/{id}", remove_check)
    r.add_post("/api/maintenance/{id}/done", record_check)
    r.add_get("/api/jobs", get_jobs)
    r.add_get("/api/jobs/{id}/photos/{n}", job_photo)
    r.add_post("/api/jobs/{id}/photos", add_job_photos)
    r.add_post("/api/clear-history", clear_history)
    r.add_post("/api/inspections", start_inspection)
    r.add_get("/api/inspections/{id}", get_inspection)
    r.add_put("/api/inspections/{id}/items/{n}", set_inspection_item)
    r.add_post("/api/inspections/{id}/items/{n}/photos", add_inspection_photos)
    r.add_get("/api/inspections/{id}/items/{n}/photos/{k}", inspection_photo)
    r.add_post("/api/inspections/{id}/readings", inspection_readings)
    r.add_post("/api/inspections/{id}/raise", raise_inspection_jobs)
    r.add_post("/api/inspections/{id}/sign", sign_inspection)
    r.add_get("/api/inspections/{id}/report.pdf", inspection_pdf)
    r.add_post("/api/jobs", add_job)
    r.add_put("/api/jobs-settings", put_jobs_settings)
    r.add_put("/api/jobs/{id}", update_job)
    r.add_post("/api/jobs/{id}/notes", add_job_note)
    folder = app_dir or _app_dir()
    if folder:
        from luxeia_site.buildstamp import fingerprint

        app[APP_DIR] = folder
        app[APP_BUILD] = fingerprint(folder)
        r.add_get("/", index)
        r.add_static("/app/", folder, follow_symlinks=False)
    return app
