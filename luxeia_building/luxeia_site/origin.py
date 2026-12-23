"""Requests that change something come only from the app's own pages (the security review, 22 December
2026). The session cookies are SameSite=Strict, which stops other websites, but every *.luxeia.co.uk
address counts as the same site: a page on any of them could have sent a form to the facilities app or the
students' app with the person's cookie. A browser always says where a request comes from (Origin) on a
change and on a live connection, so anything from another address is refused. A request with no Origin
isn't from a page (a tool, a test, a floor), and the cookie still decides."""

from __future__ import annotations

from urllib.parse import urlsplit

from aiohttp import web

CHANGES = {"POST", "PUT", "PATCH", "DELETE"}


def same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    if origin is None:
        return True
    if origin == "null":
        return False
    o = urlsplit(origin)
    host = (request.headers.get("Host") or request.host or "").lower()
    if not o.hostname or not host:
        return False
    port = o.port or (443 if o.scheme == "https" else 80)
    h_name, _, h_port = host.rpartition(":") if host.rsplit(":", 1)[-1].isdigit() and not host.endswith("]") else (host, "", "")
    want_port = int(h_port) if h_port else (443 if o.scheme == "https" else 80)
    return o.hostname.lower() == h_name.strip("[]") and port == want_port


def guarded(request: web.Request) -> bool:
    """Whether this request must come from the app's own pages."""
    return request.method in CHANGES or request.headers.get("Upgrade", "").lower() == "websocket"


def refused() -> web.Response:
    return web.json_response({"ok": False, "error": "That request didn't come from this app. Open the app at its own address and try again."},
                             status=403)
