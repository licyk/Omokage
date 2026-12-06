"""The socket under whatever path the deployment put it at.

python-socketio takes a page's realm from the address it connected to: ``PATH_INFO``, which an ASGI
``Mount`` has already stripped of the mount. A host that mounts Omokage at its own root — a WebUI
plugin, say — therefore asks for a realm Omokage never serves at the server's root, and only one at a
time is served. This router matches the socket's own address wherever it sat, and hands
python-socketio what a standalone server does: that address, and so that realm.
"""

from starlette.routing import BaseRoute, Match, Router
from starlette.types import ASGIApp, Receive, Scope, Send


class SocketRouter(Router, BaseRoute):
    """``path`` is what the socket's address ends with; the address itself is its realm."""

    def __init__(self, app: ASGIApp, path: str) -> None:
        super().__init__([])
        self.socket = app
        self.socket_path = path.rstrip("/")

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # ``path`` keeps the whole address even below a host's mount; only the routes below are relative.
        if scope["type"] not in ("http", "websocket"):
            return Match.NONE, {}
        address = scope.get("path", "").rstrip("/")
        if address == self.socket_path or address.endswith(self.socket_path):
            return Match.FULL, {}
        return Match.NONE, {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            # The socket has none of its own; it starts and stops with the application's.
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        await self.handle(scope, receive, send)

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.socket({**scope, "root_path": ""}, receive, send)
