"""How this NUC is, for Luxeia's update server: the health report.

Every 30 minutes (the server says how often) each controller add-on sends
what the residential add-on's health report sends (luxeia-ha-mobile-dash ›
addon/health.py), read and only read:
  - the Supervisor's own info: versions and updates, disk, backups,
    add-ons, and what it calls unhealthy (hassio_api with the default role,
    which can only read info);
  - Home Assistant: integrations that have stopped or need signing in, and
    one template that counts offline devices by integration;
  - Home Assistant's backup settings (backup/config/info): whether
    automatic backups are on, and whether any go off site (Home Assistant
    Cloud, or another location), and when the last one worked;
  - this controller's own view (building()): for a floor, whether it's
    ready and how many flats have devices Home Assistant hasn't found; for
    facilities, how many phones get alerts.
The server decides what's a problem (server/src/health.js), so the rules
change with a server deploy, not an add-on update. No names of devices,
flats or people are sent, only counts. Nothing here changes anything.

Sent with this controller's key (watched.py), once it has one.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Awaitable, Callable

import aiohttp

from .watched import Watched

log = logging.getLogger("luxeia_site.health")

EVERY = 1800
FIRST_AFTER = 300  # the first report waits for the controller to settle after starting
PROBLEM_STATES = {"setup_error", "setup_retry", "migration_error", "failed_unload"}

# As the residential add-on's: a device is offline only when none of its
# entities has a value; its integration is the first of its identifiers
TEMPLATE = r"""
{%- set ns = namespace(off=[], seen=[]) -%}
{%- for s in states if s.state == 'unavailable' -%}
  {%- set d = device_id(s.entity_id) -%}
  {%- if d and d not in ns.seen -%}
    {%- set ns.seen = ns.seen + [d] -%}
    {%- set alive = device_entities(d) | map('states') | reject('in', ['unavailable', 'unknown']) | list -%}
    {%- if alive | count == 0 -%}
      {%- set ids = device_attr(d, 'identifiers') | list -%}
      {%- set ns.off = ns.off + [(ids | first)[0] if ids else 'other'] -%}
    {%- endif -%}
  {%- endif -%}
{%- endfor -%}
{%- set batteries = states.sensor | selectattr('attributes.device_class', 'defined') | selectattr('attributes.device_class', 'eq', 'battery')
    | map(attribute='state') | select('is_number') | map('float') | select('lt', 15) | list -%}
{{ {'offline': ns.off, 'batteriesLow': batteries | count} | tojson }}
"""

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T")


def _version(info) -> dict | None:
    if not isinstance(info, dict):
        return None
    out = {"version": str(info.get("version") or "")[:40]}
    if info.get("update_available") and info.get("version_latest"):
        out["latest"] = str(info["version_latest"])[:40]
    return out


def backup_config(answer) -> dict | None:
    """Home Assistant's automatic backup settings, as the server reads them (no password, no names)."""
    cfg = (answer or {}).get("config") if isinstance(answer, dict) else None
    if not isinstance(cfg, dict):
        return None
    agents = [str(a)[:60] for a in ((cfg.get("create_backup") or {}).get("agent_ids") or [])][:10]
    recurrence = str(((cfg.get("schedule") or {}).get("recurrence")) or "")[:20]
    out = {
        "schedule": recurrence,
        "agents": agents,
        # anything but this NUC's own disk (hassio.local on Home Assistant OS, backup.local otherwise)
        "offsite": any(not a.endswith(".local") for a in agents),
        # How many places off this NUC (docs/security.md › Backups): Home Assistant Cloud keeps only
        # the latest, so a second one that keeps 30 days and can't be deleted (Backblaze B2 or
        # Cloudflare R2 with a bucket lock) is the copy to go back to after an attack
        "offsite_count": sum(1 for a in agents if not a.endswith(".local")),
        "cloud": "cloud.cloud" in agents,
    }
    for key, name in (("last_completed_automatic_backup", "ok"), ("last_attempted_automatic_backup", "tried")):
        v = cfg.get(key)
        if isinstance(v, str) and ISO.match(v):
            out[name] = v
    return out


class Health:
    def __init__(self, watched: Watched, token: str, building: Callable[[], dict],
                 ws: Callable[[dict], Awaitable] | None = None,
                 supervisor: str = "http://supervisor", core_api: str = "http://supervisor/core/api"):
        self.watched = watched
        self.token = token
        self.building = building
        self.ws = ws
        self.supervisor = supervisor.rstrip("/")
        self.core_api = core_api.rstrip("/")
        self.last: dict = {}
        self.sent_once = False

    async def _get(self, http, url: str, data=None, text=False):
        try:
            kw = {"headers": {"Authorization": f"Bearer {self.token}", **self.watched._ua()}}
            req = http.post(url, json=data, **kw) if data is not None else http.get(url, **kw)
            async with req as r:
                if r.status != 200:
                    return None
                body = await r.text()
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None
        if text:
            return body
        try:
            out = json.loads(body)
        except ValueError:
            return None
        # The Supervisor wraps its answers: {"result": "ok", "data": {...}}
        if isinstance(out, dict) and "result" in out and "data" in out:
            return out["data"] if out["result"] == "ok" else None
        return out

    async def collect(self, http) -> dict:
        missing: list[str] = []
        out: dict = {}

        def need(name, value):
            if value is None:
                missing.append(name)
            return value

        sup = self.supervisor
        for name in ("core", "os", "supervisor"):
            v = _version(await self._get(http, f"{sup}/{name}/info"))
            if v is None and name != "os":
                missing.append(name)
            if v:
                out[name] = v
        host = need("disk", await self._get(http, f"{sup}/host/info"))
        if isinstance(host, dict) and host.get("disk_total"):
            out["disk"] = {"total": round(float(host["disk_total"]), 1), "used": round(float(host.get("disk_used") or 0), 1)}
        backups = need("backups", await self._get(http, f"{sup}/backups/info"))
        if isinstance(backups, dict):
            dates = sorted((str(b.get("date") or "") for b in backups.get("backups") or [] if isinstance(b, dict)), reverse=True)
            out["backups"] = {"count": len(dates), "newest": dates[0] if dates else None, "staleDays": backups.get("days_until_stale")}
        info = await self._get(http, f"{sup}/supervisor/info")
        if isinstance(info, dict):
            out["addons"] = [{"name": str(a.get("name") or "")[:60], "slug": str(a.get("slug") or "")[:60], "state": str(a.get("state") or "")[:20],
                              **({"update": True} if a.get("update_available") else {})}
                             for a in (info.get("addons") or [])[:80] if isinstance(a, dict)]
        res = need("system checks", await self._get(http, f"{sup}/resolution/info"))
        if isinstance(res, dict):
            out["resolution"] = {"unhealthy": [str(x)[:40] for x in res.get("unhealthy") or []][:10],
                                 "unsupported": [str(x)[:40] for x in res.get("unsupported") or []][:10]}

        core = self.core_api
        entries = need("integrations", await self._get(http, f"{core}/config/config_entries/entry"))
        flows = await self._get(http, f"{core}/config/config_entries/flow") or []
        if isinstance(entries, list):
            bad = [{"domain": str(e.get("domain") or "")[:40], "title": str(e.get("title") or "")[:60], "state": e.get("state")}
                   for e in entries if isinstance(e, dict) and e.get("state") in PROBLEM_STATES and not e.get("disabled_by")]
            for f in flows if isinstance(flows, list) else []:
                ctx = (f.get("context") or {}) if isinstance(f, dict) else {}
                if ctx.get("source") == "reauth":
                    name = (ctx.get("title_placeholders") or {}).get("name") or f.get("handler") or ""
                    bad.append({"domain": str(f.get("handler") or "")[:40], "title": str(name)[:60], "state": "reauth"})
            out["integrations"] = bad[:40]
        text = need("devices", await self._get(http, f"{core}/template", {"template": TEMPLATE}, text=True))
        try:
            t = json.loads(text) if text else None
        except ValueError:
            t = None
            missing.append("devices (the template didn't work)")
        if isinstance(t, dict):
            offline: dict[str, int] = {}
            for domain in t.get("offline") or []:
                domain = re.sub(r"[^a-z0-9_]", "", str(domain).lower())[:40] or "other"
                offline[domain] = offline.get(domain, 0) + 1
            out["offline"] = offline
            out["batteriesLow"] = int(t.get("batteriesLow") or 0)

        cfg = None
        if self.ws:
            try:
                cfg = backup_config(await self.ws({"type": "backup/config/info"}))
            except Exception:  # an older Home Assistant, or not connected right now
                cfg = None
        if cfg:
            out["backupConfig"] = cfg
            if cfg.get("ok"):
                out["backupOk"] = cfg["ok"]
            if cfg.get("tried"):
                out["backupTried"] = cfg["tried"]
        else:
            missing.append("backup settings")

        try:
            out["building"] = self.building()
        except Exception as e:
            missing.append(f"this controller ({type(e).__name__})")
        out["addon"] = (self.watched.version or "")[:20]
        if missing:
            out["missing"] = missing[:10]
        return out

    async def send(self, http) -> int:
        """One report. Returns the seconds until the next."""
        key = await self.watched.key(http)
        if not key or not self.watched.set_up:
            return 60  # not watched yet: the heartbeat sets it up
        body = await self.collect(http)
        self.last = body
        try:
            async with http.post(f"{self.watched.server}/v1/health", json=body,
                                 headers={**self.watched._ua(), "Authorization": f"Bearer {key}"}) as r:
                answer = await r.json(content_type=None)
                status = r.status
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            log.warning("Health report not sent: couldn't reach Luxeia's update server (%s); it'll try again", type(e).__name__)
            self.sent_once = False
            return EVERY
        if status != 200:
            log.warning("Health report not sent: the update server answered %s: %s", status, (answer or {}).get("error", ""))
            self.sent_once = False
            return EVERY
        if not self.sent_once:
            log.info("Health report sent%s", f" (it couldn't read: {', '.join(body['missing'])})" if body.get("missing") else "")
            self.sent_once = True
        try:
            every = int((answer or {}).get("every") or EVERY)
        except (TypeError, ValueError):
            every = EVERY
        return every if 600 <= every <= 21600 else EVERY

    async def run(self, first_after: float = FIRST_AFTER) -> None:
        await asyncio.sleep(first_after)
        # A floor that's still starting (mapping flats, saving leak automations)
        # would read as "not ready" until the next report: wait for it, up to 10 minutes
        for _ in range(120):
            try:
                if self.building().get("ready", True):
                    break
            except Exception:
                break
            await asyncio.sleep(5)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90)) as http:
            while True:
                try:
                    wait = await self.send(http)
                except Exception as e:  # never stop over a surprise
                    log.warning("Health report failed: %s", e)
                    wait = EVERY
                await asyncio.sleep(wait)


def from_env(watched: Watched | None, building: Callable[[], dict], ws=None) -> Health | None:
    if not watched:
        return None
    return Health(watched, os.environ.get("SUPERVISOR_TOKEN", ""), building, ws,
                  os.environ.get("LUXEIA_SUPERVISOR", "http://supervisor"),
                  os.environ.get("LUXEIA_CORE_API", "http://supervisor/core/api"))
