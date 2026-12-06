from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from omokage.core.errors import DomainError, problem
from omokage.core.events import ClientStateChanged, DatasetsChanged, ExperimentsChanged, OutputsChanged, PresetsChanged, SettingsChanged
from omokage.core.i18n import tr
from omokage.core.jobs.scheduler import task_origin
from omokage.core.settings.service import Configuration

CHANGES = {
    "presets": PresetsChanged,
    "datasets": DatasetsChanged,
    "projects": DatasetsChanged,
    "outputs": OutputsChanged,
    "experiments": ExperimentsChanged,
    "client-state": ClientStateChanged,
    "engines": SettingsChanged,
}


def error(status: int, message: str, detail: object = None, code: str = "") -> JSONResponse:
    return JSONResponse(problem(status, message, detail, code), status_code=status)


class CallerAddress:
    """Report every request as coming from ``address``, whatever the transport says.

    ``local()`` reads the peer address to decide whether a caller may touch this machine's files, and
    a test client reports whatever its transport declares: only newer Starlette versions accept an
    address of their own, so an in-process caller says it here instead.
    """

    def __init__(self, app: ASGIApp, address: tuple[str, int]) -> None:
        self.app = app
        self.address = address

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            scope = {**scope, "client": self.address}
        await self.app(scope, receive, send)


def install_errors(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return error(exc.status, str(exc), code=exc.code)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.__cause__, DomainError):
            return await domain_error(request, exc.__cause__)
        return error(exc.status_code, str(exc.detail), exc.detail)

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error(422, str(exc), jsonable_encoder(exc.errors()), "invalid_request")


class Origins(CORSMiddleware):
    def __init__(self, app: ASGIApp, config: Configuration) -> None:
        super().__init__(app, allow_methods=["*"], allow_headers=["*"], allow_credentials=True)
        self.config = config

    def is_allowed_origin(self, origin: str) -> bool:
        return origin in self.config.value.allowed_origins


class BrowserAccess:
    def __init__(self, app: ASGIApp, config: Configuration, hosts: set[str]) -> None:
        self.app, self.config, self.hosts = Origins(app, config), config, hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        task_origin.set("web" if headers.get("x-requested-with") == "Omokage" else "cli" if headers.get("x-omokage-client") == "cli" else "api")
        host = headers.get("host", "")
        if self.hosts and urlsplit("//" + host).hostname not in self.hosts:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            await error(400, tr("Host not allowed"), code="bad_host")(scope, receive, send)
            return
        if scope.get("method") not in ("GET", "HEAD", "OPTIONS") or scope["path"].rstrip("/").endswith("/socket.io"):
            scheme = {"ws": "http", "wss": "https"}.get(scope["scheme"], scope["scheme"])
            origin = headers.get("origin")
            if (origin and origin != f"{scheme}://{host}" and origin not in self.config.value.allowed_origins) or (not origin and headers.get("sec-fetch-site") == "cross-site"):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await error(403, tr("Origin not allowed"), code="bad_origin")(scope, receive, send)
                return
            parts = scope["path"].partition("/api/v1/")[2].split("/")
            domains = {
                "presets": "presets",
                "samples": "datasets",
                "datasets": "datasets",
                "projects": "projects",
                "outputs": "outputs",
                "engines": "engines",
                "experiments": "experiments",
                "client-state": "client-state",
            }
            if parts[0] in domains:

                async def notify(message: Message) -> None:
                    if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                        change = CHANGES[domains[parts[0]]]
                        self.config.events.publish(change(keys=["engines"]) if change is SettingsChanged else change(path="/".join(parts)))
                    await send(message)

                await self.app(scope, receive, notify)
                return
        await self.app(scope, receive, send)
