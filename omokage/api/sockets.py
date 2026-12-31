"""Bridge the notification ring to socket.io: one channel per event name, server to client only."""

import asyncio
from typing import Any

import socketio
from starlette.datastructures import Headers

from omokage.api.access import authorized
from omokage.core.events import Event
from omokage.core.notifications import Events


class Notifications:
    def __init__(self, events: Events, secret: bytes, prefix: str = "", *, header_only: bool = False) -> None:
        self.events = events
        self.server = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins=[])
        self.app = socketio.ASGIApp(self.server, socketio_path=None)

        @self.server.event
        async def connect(sid: str, environ: dict, auth: Any = None) -> bool:
            supplied = auth.get("token", "") if isinstance(auth, dict) else ""
            headers = Headers(scope=environ["asgi.scope"])
            # The socket handshake carries the token in the auth payload (the client) or the cookie (the page's).
            if not supplied and not header_only:
                supplied = headers.get("cookie", "").partition("omokage_token=")[2].partition(";")[0].strip()
            if not isinstance(supplied, str) or not authorized(headers, secret, supplied):
                return False
            await self.server.enter_room(sid, "notifications")
            return True

    async def stream(self) -> None:
        """Forward each ring entry on its own channel, named after the event."""
        events = self.events
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()
        with events.changed:
            cursor = events.sequence

            def notify() -> None:
                nonlocal cursor
                if self.server.manager.rooms.get("/", {}).get("notifications"):
                    loop.call_soon_threadsafe(wake.set)
                else:
                    cursor = events.sequence

            events.notify = notify
        try:
            while True:
                await wake.wait()
                wake.clear()
                with events.changed:
                    rows = [row for row in events.recent if row["id"] > cursor]
                    cursor = events.sequence
                for row in rows:
                    # A run's own event is wrapped (channel ``run_event``, the run's ``type`` inside).
                    channel = "run_event" if "event" in row else str(row["type"])
                    # The legacy ``event`` channel carries the whole row (with its id), as the SSE stream does.
                    await self.server.emit("event", row, room="notifications")
                    if channel in Event.event_types():
                        await self.server.emit(channel, row, room="notifications")
        finally:
            with events.changed:
                events.notify = None
