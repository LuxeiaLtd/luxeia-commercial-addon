"""Home Assistant's own sign-in blocking on a floor, kept safe for the flats' screens
(docs/sign-in-bans.md; the owner, 19 December 2026).

A flat's Wall Display can be pointed at the floor's Home Assistant from its own settings, so
a student could sit and guess passwords there. Home Assistant blocks an address after too many
wrong sign-ins once its web server's `login_attempts_threshold` is set (it counts them always,
and blocks nobody until then). Since 2026 Home Assistant keeps its web server's settings itself
(`http/config`), not in configuration.yaml, and changes them safely: a change is tried after a
restart, and put back by itself 5 minutes later unless it's confirmed. This module:

- sets `login_attempts_threshold` (the building setting `security.sign_in_attempts`) and nothing
  else, through Home Assistant's own commands, at a quiet time (02:00 to 05:00 in the building's
  time zone, as it restarts Home Assistant: about a minute, and the flats keep their own leak
  protection), and confirms it once Home Assistant is back and answering. A change someone else
  made and hasn't confirmed, a threshold set by hand, or blocking switched off by hand are left
  alone and said.
- notices every wrong sign-in (Home Assistant's "Login attempt failed" notification names the
  address) and every block (its `ip_bans.yaml`), so a flat's screen is flagged the first time
  someone tries, long before it's blocked.
- lets someone back in: Home Assistant only reads its blocks when it starts, so the address is
  taken out of `ip_bans.yaml` and Home Assistant restarted. Never more often than every few
  minutes, so nobody can use it to keep a floor's Home Assistant restarting.

A screen never signs in to Home Assistant: it opens a page that needs no sign-in
(screen_page.py), and its key is the gateway's. So normal use never counts against it; only
wrong passwords typed on it do. The controller's own requests come through the Supervisor,
which Home Assistant never blocks.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

import yaml

log = logging.getLogger(__name__)

WATCH_EVERY = 15          # seconds between looks at Home Assistant's notifications and blocks
APPLY_EVERY = 600         # seconds between looks at whether the setting is as it should be
UNBLOCK_GAP = float(os.environ.get("LUXEIA_UNBLOCK_GAP", 300))  # seconds between restarts to let someone back in
TRIED_FOR = 24 * 3600     # wrong sign-ins are remembered this long
QUIET_HOURS = (2, 5)      # when it may restart Home Assistant to change the setting (building time)
NO_THRESHOLD = -1         # Home Assistant's "never block"
META = ("created_at", "error", "error_message")
_ADDRESS = re.compile(r"\(([0-9A-Fa-f:.]+)\)")


def _bare(config: dict | None) -> dict:
    """A web server config without Home Assistant's own notes (when made, its trial's error)."""
    return {k: v for k, v in (config or {}).items() if k not in META}


def _only_threshold_differs(a: dict | None, b: dict | None) -> bool:
    x, y = _bare(a), _bare(b)
    x.pop("login_attempts_threshold", None)
    y.pop("login_attempts_threshold", None)
    return x == y

def _ip(s: str) -> str:
    try:
        return str(ipaddress.ip_address(s.strip()))
    except ValueError:
        return ""


def read_bans(path: Path) -> dict[str, str]:
    """Home Assistant's blocked addresses: {address: when ("" if not said)}."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}
    except (OSError, yaml.YAMLError) as e:
        log.warning("couldn't read Home Assistant's blocked addresses (%s)", e)
        return {}
    out = {}
    for k, v in (data.items() if isinstance(data, dict) else []):
        ip = _ip(str(k))
        if ip:
            at = (v or {}).get("banned_at") if isinstance(v, dict) else None
            out[ip] = str(at or "")
    return out


class SignIn:
    """Keeps Home Assistant's sign-in blocking on, notices who tries, and lets people back in."""

    def __init__(self, config_dir: Path, data_dir: Path, ha, clock: Callable[[], float] = time.time,
                 on_blocked: Callable[[str, int], Awaitable[None] | None] | None = None, timezone: str = "Europe/London"):
        self.config_dir, self.ha, self.clock = Path(config_dir), ha, clock
        self.bans_file = self.config_dir / "ip_bans.yaml"
        self.keep = Path(data_dir) / "sign-in.json"
        self.on_blocked = on_blocked
        self.tz = timezone
        kept = self._read_kept()
        self.ours: int | None = kept.get("ours")                # the threshold it last set, if any
        self.told: set[str] = set(kept.get("told") or [])        # blocks already said
        self.tried: dict[str, dict] = kept.get("tried") or {}    # address → {"count", "first", "last"}
        self.state, self.why = "unset", ""                       # on, off, waiting, restart, own, hand, failing
        self.attempts = 0                                        # what it should be (0: off)
        self.blocked: dict[str, str] = {}
        self._note_at = ""
        self._unblocked = 0.0
        self._lock = asyncio.Lock()
        self.now_ok = os.environ.get("LUXEIA_SIGNIN_NOW") == "1"  # the replica: no waiting for the night

    # --- kept between restarts -----------------------------------------------------------
    def _read_kept(self) -> dict:
        try:
            return json.loads(self.keep.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            tmp = self.keep.with_suffix(".tmp")
            tmp.write_text(json.dumps({"ours": self.ours, "told": sorted(self.told), "tried": self.tried}))
            tmp.replace(self.keep)
        except OSError as e:
            log.warning("couldn't keep what's known about sign-ins (%s)", e)

    # --- Home Assistant's web server settings ----------------------------------------------
    def quiet_now(self) -> bool:
        if self.now_ok:
            return True
        try:
            hour = datetime.fromtimestamp(self.clock(), ZoneInfo(self.tz)).hour
        except (ValueError, KeyError):
            hour = datetime.fromtimestamp(self.clock()).hour
        return QUIET_HOURS[0] <= hour < QUIET_HOURS[1]

    def _set(self, state: str, why: str = "") -> None:
        if (state, why) != (self.state, self.why):
            if state in ("hand", "failing"):
                log.warning("Sign-in blocking: %s", why)
            elif state == "waiting":
                log.info("Sign-in blocking: %s", why)
        self.state, self.why = state, why

    async def apply(self, attempts: int, quiet_ok: bool | None = None) -> None:
        """Makes Home Assistant block an address after `attempts` wrong sign-ins (0: never)."""
        async with self._lock:
            await self._apply(max(0, int(attempts or 0)), self.quiet_now() if quiet_ok is None else quiet_ok)

    async def _apply(self, attempts: int, quiet_ok: bool) -> None:
        self.attempts = attempts
        want = attempts if attempts > 0 else NO_THRESHOLD
        try:
            cfg = await self.ha.send({"type": "http/config"})
        except Exception as e:  # noqa: BLE001
            if "unknown" in str(e).lower():
                self._set("hand", "this Home Assistant is too old to change its web server's settings safely: update it")
            else:
                self._set(self.state if self.state != "unset" else "unset", f"couldn't ask Home Assistant ({e})")
            return
        stable, pending = cfg.get("stable") or {}, cfg.get("pending")
        if pending:
            ours = _only_threshold_differs(pending, stable) and pending.get("login_attempts_threshold") == want
            if ours and not pending.get("error") and cfg.get("active_config_type") == "pending":
                # Home Assistant is back on the new setting and answering us: confirmed
                try:
                    await self.ha.send({"type": "http/config/promote"})
                except Exception as e:  # noqa: BLE001
                    self._set("failing", f"Home Assistant didn't take the confirmation ({e}); it puts its old setting back by itself")
                    return
                self.ours = want
                self._save()
                log.info("Home Assistant restarted: sign-in blocking is %s", f"on (after {attempts} wrong sign-ins)" if attempts else "off")
                self._set("on" if attempts else "off")
                return
            if ours and not pending.get("error"):
                self._set("restart", "Home Assistant is restarting to try it")
                return
            if not (ours and pending.get("error") == "not_promoted"):
                if pending.get("error") and _only_threshold_differs(pending, stable):
                    self._set("failing", f"Home Assistant didn't keep the change ({pending.get('error_message') or pending.get('error')})")
                else:
                    self._set("hand", "Home Assistant has another change to its web server settings waiting to be confirmed "
                                      "(Settings › System › Network): left alone")
                return
            # Ours, put back because it wasn't confirmed in time (this controller away): tried again
        if stable.get("ip_ban_enabled") is False:
            self._set("hand", "blocking is switched off by hand in Home Assistant's web server settings (ip_ban_enabled)")
            return
        now = stable.get("login_attempts_threshold", NO_THRESHOLD)
        if now == want:
            self.ours = want if self.ours is None and want != NO_THRESHOLD else self.ours
            self._set("on" if attempts else "off")
            return
        if now not in (NO_THRESHOLD, self.ours):
            self._set("own", f"set by hand in Home Assistant's settings ({now} wrong sign-ins)")
            return
        if not quiet_ok:
            self._set("waiting", f"it turns {'on' if attempts else 'off'} between 2am and 5am, with a one-minute restart of Home Assistant")
            return
        config = {**_bare(stable), "login_attempts_threshold": want}
        try:
            answer = await self.ha.send({"type": "http/config/configure", "config": config}, timeout=30)
        except Exception as e:  # noqa: BLE001  (the restart can close the connection before the answer)
            if "lost the connection" not in str(e):
                self._set("failing", f"Home Assistant refused the change ({e})")
                return
            answer = {"restart": True}
        self.ours = want
        self._save()
        log.info("Home Assistant set to block an address after %s wrong sign-ins: it restarts to try it, and the floor confirms it",
                 attempts) if attempts else log.info("Sign-in blocking switched off: Home Assistant restarts to try it")
        self._set("restart" if (answer or {}).get("restart") else ("on" if attempts else "off"),
                  "Home Assistant is restarting to try it" if (answer or {}).get("restart") else "")

    async def keep_applying(self, attempts: Callable[[], int]) -> None:
        """Looks again every 10 minutes (the night window, a revert, a change made by hand)."""
        while True:
            await asyncio.sleep(APPLY_EVERY)
            if self.ha.connected.is_set():
                try:
                    await self.apply(attempts())
                except Exception:  # noqa: BLE001  (never stops the floor)
                    log.exception("checking Home Assistant's sign-in blocking went wrong")

    # --- noticing ----------------------------------------------------------------------------
    async def watch_once(self) -> list[str]:
        """Looks at Home Assistant's notifications and blocked addresses. → addresses newly blocked."""
        now = self.clock()
        changed = False
        try:
            notes = await self.ha.send({"type": "persistent_notification/get"})
        except Exception:  # noqa: BLE001  (Home Assistant away: tried again next time)
            notes = None
        for n in notes or []:
            if n.get("notification_id") == "http-login" and n.get("created_at") and n["created_at"] != self._note_at:
                first = not self._note_at
                self._note_at = n["created_at"]
                m = _ADDRESS.search(str(n.get("message") or ""))
                ip = _ip(m.group(1)) if m else ""
                if ip and not (first and self._old_note(n, now)):
                    t = self.tried.setdefault(ip, {"count": 0, "first": now})
                    t["count"] += 1
                    t["last"] = now
                    changed = True
                    log.warning("A wrong sign-in to Home Assistant from %s", ip)
        for ip in [k for k, v in self.tried.items() if now - v.get("last", 0) > TRIED_FOR]:
            del self.tried[ip]
            changed = True
        self.blocked = read_bans(self.bans_file)
        new = [ip for ip in self.blocked if ip not in self.told]
        for ip in new:
            self.told.add(ip)
            changed = True
            log.warning("Home Assistant blocked %s after too many wrong sign-ins", ip)
            if self.on_blocked:
                try:
                    r = self.on_blocked(ip, max(self.attempts, int((self.tried.get(ip) or {}).get("count") or 0)))
                    if asyncio.iscoroutine(r):
                        await r
                except Exception:  # noqa: BLE001
                    log.exception("saying an address was blocked went wrong")
        gone = self.told - set(self.blocked)
        if gone:
            self.told -= gone
            changed = True
        if changed:
            self._save()
        return new

    def _old_note(self, n: dict, now: float) -> bool:
        """A notification from before the controller started (already counted, or long ago)."""
        from datetime import datetime

        try:
            at = datetime.fromisoformat(str(n["created_at"]).replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError):
            return True
        return now - at > 2 * WATCH_EVERY

    # --- letting someone back in -------------------------------------------------------------
    async def unblock(self, address: str) -> str:
        """Takes an address out of Home Assistant's blocks and restarts it. → '' or why not."""
        ip = _ip(address)
        if not ip or ip not in read_bans(self.bans_file):
            return "That address isn't blocked."
        wait = UNBLOCK_GAP - (self.clock() - self._unblocked)
        if wait > 0:
            return f"Home Assistant was restarted for this a moment ago. Try again in {int(wait // 60) + 1} minutes."
        try:
            data = yaml.safe_load(self.bans_file.read_text(encoding="utf-8")) or {}
            data = {k: v for k, v in data.items() if _ip(str(k)) != ip}
            tmp = self.bans_file.with_suffix(".tmp")
            tmp.write_text(yaml.safe_dump(data, default_flow_style=False) if data else "", encoding="utf-8")
            tmp.replace(self.bans_file)
        except (OSError, yaml.YAMLError, AttributeError) as e:
            return f"Couldn't change Home Assistant's blocked addresses ({e})."
        self._unblocked = self.clock()
        self.tried.pop(ip, None)
        self.told.discard(ip)
        self.blocked.pop(ip, None)
        self._save()
        log.warning("Letting %s back in: restarting Home Assistant (its flats keep their leak protection)", ip)
        try:
            await self.ha.send({"type": "call_service", "domain": "homeassistant", "service": "restart"}, timeout=30)
        except Exception as e:  # noqa: BLE001  (the restart closes the connection: that's it working)
            if "lost the connection" not in str(e) and "not connected" not in str(e):
                log.warning("asking Home Assistant to restart: %s", e)
        return ""

    def status(self, names: Callable[[str], str] = lambda _ip: "") -> dict:
        """For the site controller and the health report: counts, the addresses and whose screen."""
        return {"state": self.state, "why": self.why, "attempts": self.attempts,
                "blocked": [{"address": ip, "at": at, "flat": names(ip)} for ip, at in sorted(self.blocked.items())],
                "tried": [{"address": ip, "count": t.get("count", 0), "first": t.get("first", 0), "last": t.get("last", 0), "flat": names(ip)}
                          for ip, t in sorted(self.tried.items())]}

    async def run(self, then: Callable[[], None] | None = None) -> None:
        while True:
            await asyncio.sleep(WATCH_EVERY)
            if not self.ha.connected.is_set():
                continue
            try:
                await self.watch_once()
                if then:
                    then()
            except Exception:  # noqa: BLE001  (never stops the floor)
                log.exception("looking at Home Assistant's sign-ins went wrong")
