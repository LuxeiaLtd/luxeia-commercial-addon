"""The flats' Wall Displays open the screen through their floor's Home Assistant.

A Shelly Wall Display only opens a page from a real Home Assistant (anything else is "no
Home Assistant instance at this address": the owner's first floor, 5 December 2026). So
the floor controller puts a small page in its Home Assistant's `www` folder, which Home
Assistant serves at

    http://<floor NUC>:80/local/luxeia-screen/index.html

with the port written out: a Wall Display needs one, and Home Assistant is on 80 on every
NUC; 8123 isn't used (the owner, 5 and 17 December 2026). The controller checks Home
Assistant answers on 80, or on 8123 for an older set-up.

and that page fills the screen with the gateway's own screen app
(http://<floor NUC>:8765/screen/), the only page the gateway lets frame it (gateway.py,
`frame-ancestors`). The screen's key stays the gateway's: the page holds nothing.

Home Assistant serves /local/ only if its `www` folder was there when it started, so the
controller checks the address answers; if it doesn't, the facilities app asks for Home
Assistant to be restarted once (`state` "restart").
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

import aiohttp

log = logging.getLogger(__name__)

FOLDER = "luxeia-screen"
CHECK_EVERY = 3600  # once it works
RETRY_AFTER = 600   # until then

PAGE = """<!DOCTYPE html>
<!-- Made by the Luxeia building controller (luxeia_floor/screen_page.py): changes are
     replaced. Set a flat's Wall Display's Home Assistant address to this page. -->
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Luxeia</title>
<style>
  html, body {{ margin: 0; height: 100%; overflow: hidden; background: #1c1c1e; }}
  p {{ position: fixed; inset: 0; margin: 0; display: grid; place-items: center; padding: 24px;
       color: #f2efe8; font: 500 18px/1.4 Montserrat, Roboto, sans-serif; text-align: center; }}
  iframe {{ position: fixed; inset: 0; width: 100%; height: 100%; border: 0; }}
</style>
</head>
<body>
<p id="note">Opening the flat's screen…</p>
<iframe id="screen" title="The flat's screen" allow="fullscreen"></iframe>
<script>
  // The gateway on this same NUC. Until the screen says it has opened, try again every 20
  // seconds (the floor's controller starting, or the NUC just switched on).
  var frame = document.getElementById('screen');
  var url = 'http://' + location.hostname + ':{port}/screen/';
  var opened = false;
  window.addEventListener('message', function (e) {{
    if (e.source === frame.contentWindow && e.data === 'luxeia-screen') {{ opened = true; }}
  }});
  frame.src = url;
  setInterval(function () {{ if (!opened) {{ frame.src = url + '?t=' + Date.now(); }} }}, 20000);
</script>
</body>
</html>
"""


def page(port: int) -> str:
    return PAGE.format(port=int(port))


def address(port: int = 80) -> str:
    return f"http://<floor NUC>:{port}/local/{FOLDER}/index.html"


class ScreenPage:
    """Keeps the page in Home Assistant's www folder, and says whether Home Assistant serves it."""

    def __init__(self, www: Path, gateway_port: int, ha_web: str | list[str]):
        self.www, self.gateway_port = Path(www), int(gateway_port)
        # Where the controller asks Home Assistant: the first that answers is used
        webs = ha_web.split(",") if isinstance(ha_web, str) else list(ha_web)
        self.ha_webs = [w.strip().rstrip("/") for w in webs if w.strip()]
        self.state = "unset"   # ok | restart (Home Assistant must restart once) | failing | unset
        self.why = ""

    def write(self) -> bool:
        """Puts the page there (only if it differs). True if the www folder was made just now."""
        made = not self.www.exists()
        folder = self.www / FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / "index.html"
        want = page(self.gateway_port)
        if not f.exists() or f.read_text(encoding="utf-8") != want:
            tmp = f.with_suffix(".tmp")
            tmp.write_text(want, encoding="utf-8")
            tmp.replace(f)
        return made

    async def check(self, http: aiohttp.ClientSession) -> None:
        try:
            self.write()
        except OSError as e:
            self.state, self.why = "failing", f"couldn't write the screens' page in Home Assistant's folder ({e.strerror or e})"
            log.warning("The flats' screens: %s", self.why)
            return
        ok, answered, error = False, False, None
        for web_ in self.ha_webs:
            try:
                async with http.get(f"{web_}/local/{FOLDER}/index.html") as r:
                    answered = True
                    ok = r.status == 200 and "luxeia-screen" in await r.text()
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                error = e
                continue
            if ok:
                break
        if not answered:
            # Home Assistant restarting, most likely: what was known stands, and it's asked again
            self.why = f"Home Assistant didn't answer ({type(error).__name__})"
            return
        before = self.state
        if ok:
            self.state, self.why = "ok", ""
            if before != "ok":
                log.info("The flats' screens open at %s (each Wall Display's Home Assistant address)", address())
        else:
            self.state = "restart"
            self.why = "Home Assistant doesn't serve the screens' page yet: restart Home Assistant once"
            if before != "restart":
                log.warning("The flats' screens: %s (it serves its www folder only if it was there when it started)", self.why)

    async def run(self) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            while True:
                try:
                    await self.check(http)
                except Exception:  # noqa: BLE001  (never stops the floor)
                    log.exception("checking the flats' screens' page went wrong")
                await asyncio.sleep(CHECK_EVERY if self.state == "ok" else RETRY_AFTER)


def from_env(gateway_port: int) -> ScreenPage | None:
    www = os.environ.get("LUXEIA_HA_WWW", "/homeassistant/www")
    if not Path(www).parent.exists():
        log.warning("The flats' screens: Home Assistant's folder isn't mapped into the add-on, so their page can't be made")
        return None
    return ScreenPage(Path(www), gateway_port, os.environ.get("LUXEIA_HA_WEB", "http://homeassistant:80,http://homeassistant:8123"))
