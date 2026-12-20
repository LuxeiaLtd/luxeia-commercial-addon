"""Each day's figures for the operator's view across their buildings
(docs/operator-portal.md).

Every half hour this works out any whole days not yet sent (the last
BACKFILL_DAYS when it's first set up, then each day after it ends) from the
building's own report (reports.py: every floor's Home Assistant
statistics), and sends a summary of each to Luxeia's update server
(/v1/building-summary), where the operator portal reads it. Counts, totals
and flat numbers only: no tenants, no names. A day with a floor missing is
sent as it is (saying so) and sent again later, until it's complete or a
few days have passed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import date, timedelta

import aiohttp

log = logging.getLogger(__name__)

EVERY = float(os.environ.get("LUXEIA_SUMMARY_EVERY", "1800"))
BACKFILL_DAYS = 35
RESEND_DAYS = 3  # a day with figures missing is tried again for this long
PER_ROUND = 10   # days worked out each round, to go gently on the floors
# Just after the site controller starts, floors may not have joined the site bus yet: a day with a
# floor missing then waits rather than being sent (and kept) without it
STARTING = float(os.environ.get("LUXEIA_SUMMARY_STARTING", "900"))


def summary(r: dict) -> dict:
    """One day's report → what the operator's view keeps."""
    t, o, ops = r["totals"], r["occupancy"], r["operations"]
    flags: dict[str, int] = {}
    flagged = []
    for f in r["flats"]:
        kinds = [x["kind"] for x in f["flags"] if x["level"] != "info"]
        for k in kinds:
            flags[k] = flags.get(k, 0) + 1
        if kinds:
            flagged.append({"flat": f["flat"], "floor": f["floor"], "kinds": kinds})
    keep = ("kwh", "cost", "carbon_kg", "lighting", "sockets", "rest", "void_kwh", "void_cost", "litres", "water_cost",
            "water_carbon_kg", "void_litres", "flow_hours", "temp_mean", "cold_hours", "hot_hours", "damp_hours", "co2_hours",
            "heating_hours", "boost_hours", "offline_hours", "flats_reporting", "baseload_median_w")
    return {
        "day": r["range"]["first"],
        "totals": {k: t.get(k) for k in keep},
        "flats": len(r["flats"]) + sum(1 for m in r["missing"] if m.startswith("Flat ")),
        "occupied_days": o["occupied_days"], "flat_days": o["flat_days"], "occupancy": o["rate"],
        "starts": o["starts"], "ends": o["ends"],
        "alerts": {"count": ops["alerts"], "red": ops["red"], "leaks": ops["leaks"], "open": ops["open"],
                   "ack_median_min": ops["ack_median_min"], "acked": ops["acked"], "actions": ops["actions"],
                   "kinds": {k["id"]: k["count"] for k in ops["kinds"]}},
        "flags": flags, "flagged": flagged[:100],
        "floors": [{"floor": f["floor"], "kwh": f["kwh"], "litres": f["litres"], "answered": f["answered"]} for f in r["floors"]],
        "findings": [{"level": x["level"], "text": x["text"]} for x in r["findings"]][:12],
        "missing": r["missing"],
        "prices": {"electricity_price": r["settings"]["electricity_price"], "water_price": r["settings"]["water_price"]},
    }


class Summaries:
    def __init__(self, site, watched):
        self.site = site
        self.watched = watched
        saved = site._read("summaries.json", {})
        self.sent: dict[str, bool] = saved.get("sent", {})  # day → complete?
        self.started = time.monotonic()

    def _save(self) -> None:
        keep = sorted(self.sent)[-(BACKFILL_DAYS + 30):]
        self.sent = {d: self.sent[d] for d in keep}
        self.site._write("summaries.json", {"sent": self.sent})

    def due(self, today: date) -> list[date]:
        """Whole days not yet sent complete, oldest first."""
        out = []
        for n in range(BACKFILL_DAYS, 0, -1):
            d = today - timedelta(days=n)
            done = self.sent.get(d.isoformat())
            if done is None or (done is False and n <= RESEND_DAYS):
                out.append(d)
        return out

    async def send(self, http, day: date) -> bool:
        r = await self.site.report(day, day, compare=False, cache=False)
        if r.get("later"):
            # A floor is up but just starting (its Home Assistant restarting, or the building just
            # switched on): wait for it rather than send the day without it, so a month's backfill
            # isn't sent with floors missing for good. One that doesn't answer at all is sent as missing
            log.info("The day's summary for %s waits: floor %s is still starting", day, ", ".join(r["later"]))
            return False
        if r["missing"] and time.monotonic() - self.started < STARTING:
            log.info("The day's summary for %s waits: the building's controllers have only just started", day)
            return False
        key = await self.watched.key(http)
        if not key:
            return False
        try:
            async with http.post(f"{self.watched.server}/v1/building-summary", json=summary(r),
                                 headers={**self.watched._ua(), "Authorization": f"Bearer {key}"}) as resp:
                if resp.status != 200:
                    log.warning("The day's summary for %s wasn't taken: the update server answered %s", day, resp.status)
                    return False
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.warning("Couldn't send the day's summary for %s (%s)", day, type(e).__name__)
            return False
        self.sent[day.isoformat()] = not r["missing"]
        self._save()
        log.info("Sent the day's summary for %s: %s kWh, %s litres (%s)", day, r["totals"].get("kwh"), r["totals"].get("litres"),
                 ", ".join(f"floor {f['floor']} {f['kwh']}" for f in r["floors"]))
        return True

    async def step(self, http) -> int:
        if not self.watched or not self.watched.building_id:
            return 0
        n = 0
        for day in self.due(self.site.today())[:PER_ROUND]:
            if not await self.send(http, day):
                break
            n += 1
        return n

    async def run(self) -> None:
        await asyncio.sleep(float(os.environ.get("LUXEIA_SUMMARY_FIRST", "120")))
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            while True:
                try:
                    await self.step(http)
                except Exception:
                    log.exception("the day's summaries failed")
                await asyncio.sleep(EVERY)
