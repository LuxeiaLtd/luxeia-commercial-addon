"""The connection to Home Assistant's WebSocket API (through the Supervisor's
proxy in the add-on: ws://supervisor/core/websocket with SUPERVISOR_TOKEN)."""

from __future__ import annotations

import asyncio
import itertools
import logging
from typing import Awaitable, Callable

import aiohttp

log = logging.getLogger(__name__)


class HAError(Exception):
    pass


class HA:
    def __init__(self, url: str, token: str, session: aiohttp.ClientSession | None = None):
        self.url = url
        self.token = token
        self._session = session
        self._own_session = session is None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._reader: asyncio.Task | None = None
        # Events are handled by their own task, in order, so a handler can ask
        # Home Assistant for something (close a valve) while the reader keeps
        # reading the answer. Handled inside the reader, it would wait on itself.
        self._events: asyncio.Queue = asyncio.Queue()
        self._handler: asyncio.Task | None = None
        self.on_state: Callable[[str, dict | None], Awaitable[None] | None] | None = None
        self.on_event: Callable[[str, dict], Awaitable[None] | None] | None = None
        self.connected = asyncio.Event()

    async def connect(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        self._ws = await self._session.ws_connect(self.url, heartbeat=30, max_msg_size=64 * 1024 * 1024)
        hello = await self._ws.receive_json()
        if hello.get("type") != "auth_required":
            raise HAError(f"unexpected greeting: {hello.get('type')}")
        await self._ws.send_json({"type": "auth", "access_token": self.token})
        answer = await self._ws.receive_json()
        if answer.get("type") != "auth_ok":
            raise HAError("Home Assistant refused the add-on's token")
        self._reader = asyncio.create_task(self._read())
        self._handler = asyncio.create_task(self._handle_events())
        self.connected.set()
        await self.send({"type": "subscribe_events", "event_type": "state_changed"})
        await self.send({"type": "subscribe_events", "event_type": "luxeia_leak"})

    async def close(self) -> None:
        self.connected.clear()
        for task in (self._reader, self._handler):
            if task:
                task.cancel()
        if self._ws:
            await self._ws.close()
        if self._own_session and self._session:
            await self._session.close()
            self._session = None
        self._ws = None

    async def _read(self) -> None:
        try:
            async for msg in self._ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = msg.json()
                for m in data if isinstance(data, list) else [data]:
                    await self._handle(m)
        finally:
            self.connected.clear()
            for f in self._pending.values():
                if not f.done():
                    f.set_exception(HAError("lost the connection to Home Assistant"))
            self._pending.clear()

    async def _handle(self, m: dict) -> None:
        if m.get("type") == "pong":
            f = self._pending.pop(m.get("id"), None)
            if f and not f.done():
                f.set_result(None)
        elif m.get("type") == "result":
            f = self._pending.pop(m.get("id"), None)
            if f and not f.done():
                if m.get("success"):
                    f.set_result(m.get("result"))
                else:
                    f.set_exception(HAError((m.get("error") or {}).get("message", "Home Assistant refused")))
        elif m.get("type") == "event":
            self._events.put_nowait(m.get("event") or {})

    async def _handle_events(self) -> None:
        while True:
            ev = await self._events.get()
            try:
                if ev.get("event_type") == "state_changed" and self.on_state:
                    d = ev.get("data") or {}
                    r = self.on_state(d.get("entity_id"), d.get("new_state"))
                    if asyncio.iscoroutine(r):
                        await r
                elif self.on_event:
                    r = self.on_event(ev.get("event_type"), ev.get("data") or {})
                    if asyncio.iscoroutine(r):
                        await r
            except Exception:  # one bad event must never stop the others
                log.exception("handling an event from Home Assistant")
            finally:
                self._events.task_done()

    async def caught_up(self) -> None:
        """Waits until everything Home Assistant has sent so far has been
        handled: a ping's answer comes after every earlier message."""
        await self.send({"type": "ping"})
        await self._events.join()

    async def send(self, msg: dict, timeout: float = 15):
        if not self._ws or self._ws.closed:
            raise HAError("not connected to Home Assistant")
        mid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        await self._ws.send_json({**msg, "id": mid})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(mid, None)

    # --- what the controller needs ---
    async def states(self) -> dict[str, dict]:
        return {s["entity_id"]: s for s in await self.send({"type": "get_states"})}

    async def devices(self) -> list[dict]:
        return await self.send({"type": "config/device_registry/list"})

    async def entities(self) -> list[dict]:
        return await self.send({"type": "config/entity_registry/list"})

    async def areas(self) -> list[dict]:
        return await self.send({"type": "config/area_registry/list"})

    async def create_area(self, name: str) -> dict:
        return await self.send({"type": "config/area_registry/create", "name": name})

    async def set_device_area(self, device_id: str, area_id: str) -> None:
        await self.send({"type": "config/device_registry/update", "device_id": device_id, "area_id": area_id})

    async def call(self, domain: str, service: str, entity_id: str, **data) -> None:
        await self.send({"type": "call_service", "domain": domain, "service": service,
                         "target": {"entity_id": entity_id}, "service_data": data})
