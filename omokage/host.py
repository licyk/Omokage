"""Serve Omokage beside a host application's own routes, on the host's event loop.

    from omokage.host import mount

    mount(app.router, "/tagger", omokage_app)   # a Starlette or FastAPI application's router

``omokage_app`` is ``create_app(...)`` with no ``prefix``: the mount supplies it, and everything
Omokage serves — the API, the socket and the workbench — answers below it. The application stays at
its own root, so its own routes, its session and its page are exactly the ones a standalone server
serves, and the workbench derives its base URL from the address its script was loaded from.

The host owns Omokage's lifespan: enter ``omokage_app.router.lifespan_context(omokage_app)`` with the
host's own, or nothing starts (the configuration watcher, the socket bridge, the job scheduler).
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from types import SimpleNamespace

from fastapi import FastAPI
from starlette.applications import Starlette
from starlette.routing import Mount, Router
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class Framed:
    """Let the host's page embed Omokage even when a reverse proxy forbids framing.

    Browsers ignore ``X-Frame-Options`` when a response carries a CSP ``frame-ancestors`` directive,
    and a separate CSP only adds restrictions, so any policy the proxy or Omokage sends still applies.
    It wraps the mount rather than the host: by the time a plugin mounts, the host's own middleware
    stack is built, and adding to it raises "Cannot add middleware after an application has started".
    """

    header = (b"content-security-policy", b"frame-ancestors 'self'")

    def __init__(self, app: ASGIApp, *, embeddable: bool = True) -> None:
        self.app, self.embeddable = app, embeddable

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.embeddable:
            await self.app(scope, receive, send)
            return

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), self.header]}
            await send(message)

        await self.app(scope, receive, send_with_header)


class Hosted:
    """Omokage under the host's mount, addressed at the host's own Host header and scheme."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope.update(app=self.app, router=self.app)
        await self.app(scope, receive, send)


def mount(router: Router, path: str, app: FastAPI, *, before: bool = False, embeddable: bool = True) -> Mount:
    """Mount ``app`` at ``path``; ``before`` puts it ahead of the host's own routes.

    ``embeddable`` adds the CSP rule that lets the host's page frame it, for a host that shows Omokage
    in an iframe; a deployment reached at its own address leaves it off.
    """
    mounted = Mount(path.rstrip("/"), app=Framed(Hosted(app), embeddable=embeddable), name="omokage")
    if before:
        router.routes.insert(0, mounted)
    else:
        router.routes.append(mounted)
    return mounted


@asynccontextmanager
async def lifespan(host: Starlette, app: FastAPI) -> AsyncGenerator[dict]:
    """Join Omokage's lifespan to the host's.

    What the host's ``state`` gains is what Omokage shares with anything else it serves; the resources
    themselves are the application's own, under ``app.state``.
    """
    async with app.router.lifespan_context(app) as state:
        shared = state if isinstance(state, dict) else {}
        if isinstance(getattr(host, "state", None), SimpleNamespace):
            host.state.__dict__.update(shared)
        yield shared
