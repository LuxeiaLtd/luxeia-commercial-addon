"""Phone alerts through Home Assistant's phone app, on the facilities NUC.

Facilities staff install the Home Assistant app and sign in to the
facilities NUC's Home Assistant (never a floor's); each phone then has its
own notify service (notify.mobile_app_<phone>), which this sends through.
Tapping "I'm on it" in a notification comes back as Home Assistant's
mobile_app_notification_action event.
"""

from __future__ import annotations

import asyncio
import logging
import re

from luxeia_floor.ha import HA, HAError

log = logging.getLogger(__name__)
REFRESH_SECONDS = 60


def slug(name: str) -> str:
    """As Home Assistant names a phone's notify service from its name."""
    # Home Assistant's own rule: anything not a letter or number becomes _ ("Sam's phone" → sam_s_phone)
    import unicodedata

    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")


class Phones:
    def __init__(self, url: str, token: str, on_it):
        self.ha = HA(url, token, events=("mobile_app_notification_action",))
        self.ha.on_event = self._event
        self.on_it = on_it  # async (key, who) -> None
        self.phones: dict[str, str] = {}  # notify service → the phone's name
        self.connected = False
        self.error = ""

    async def run(self) -> None:
        wait = 5
        while True:
            try:
                await self.ha.connect()
                self.connected, self.error, wait = True, "", 5
                while self.ha.connected.is_set():
                    await self.refresh()
                    await asyncio.sleep(REFRESH_SECONDS)
            except (HAError, OSError, asyncio.TimeoutError) as e:
                self.error = str(e) or type(e).__name__
                log.warning("phone alerts: the facilities NUC's Home Assistant isn't answering (%s)", self.error)
            except Exception as e:  # noqa: BLE001  (phone alerts must never stop over a surprise)
                self.error = type(e).__name__
                log.exception("phone alerts: something unexpected went wrong; trying again")
            self.connected = False
            await self.ha.close()
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    async def refresh(self) -> None:
        services = (await self.ha.services()).get("notify", {})
        devices = await self.ha.devices()
        names = {slug(d.get("name_by_user") or d.get("name") or ""): d.get("name_by_user") or d.get("name")
                 for d in devices if any(i[0] == "mobile_app" for i in d.get("identifiers", []))}
        self.phones = {svc: names.get(svc[len("mobile_app_"):], svc[len("mobile_app_"):].replace("_", " ").capitalize())
                       for svc in services if svc.startswith("mobile_app_")}

    async def send(self, service: str, data: dict) -> str:
        """'' when sent, or why not."""
        try:
            await self.ha.notify(service, data)
            return ""
        except HAError as e:
            log.warning("phone alert to %s failed: %s", service, e)
            return str(e)

    async def _event(self, event_type: str, data: dict) -> None:
        action = str(data.get("action") or "")
        if event_type == "mobile_app_notification_action" and action.startswith("LUXEIA_ON_IT|"):
            parts = action.split("|")
            if len(parts) == 3:
                await self.on_it(parts[1], self.phones.get(parts[2], parts[2]))
