import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from omokage.api.access import AccessToken
from omokage.api.hosting import BrowserAccess, install_errors
from omokage.api.language import ApiLanguage
from omokage.api.routers.agent import hosts_router, monitor
from omokage.api.routers.agent import router as agent_router
from omokage.api.routers.datasets import router as datasets_router
from omokage.api.routers.experiments import router as experiments_router
from omokage.api.routers.jobs import router as jobs_router
from omokage.api.routers.library import router as library_router
from omokage.api.routers.operations import router as ops_router
from omokage.api.routers.outputs import router as outputs_router
from omokage.api.routers.presets import router as presets_router
from omokage.api.routers.queue import router as queue_router
from omokage.api.routers.storage import router as storage_router
from omokage.api.routers.system import router as system_router
from omokage.api.routers.tasks import router as tasks_router
from omokage.api.routers.training import router as training_router
from omokage.api.sockets import Notifications
from omokage.api.sockets_mount import SocketRouter
from omokage.core.datasets.collections import Collections
from omokage.core.datasets.service import Datasets
from omokage.core.datasets.tracked import TrackedFolders
from omokage.core.jobs.service import Jobs
from omokage.core.models.catalog import refresh_catalog
from omokage.core.training.experiments import Experiments
from omokage.core.training.service import Training


def normalize_prefix(prefix: str | None) -> str:
    """``/hub/`` and ``hub`` both become ``/hub``; nothing becomes ``""``."""
    cleaned = (prefix or "").strip().strip("/")
    return f"/{cleaned}" if cleaned else ""


def create_app(
    data_dir: Path | None = None,
    *,
    token: str | None = None,
    prefix: str = "",
    hosts: set[str] | None = None,
    agent_only: bool = False,
    settings_path: Path | None = None,
    overrides: dict | None = None,
    tracked_folders: TrackedFolders | None = None,
    collections: Collections | None = None,
) -> FastAPI:
    """Build the application.

    ``prefix`` moves everything this package serves — the API, the socket and the workbench — under one
    path, and every route, mount and middleware is built with it. A host that mounts the application
    leaves it at its own root instead: the mount supplies the path, and the workbench derives its base
    URL from the address its own script was loaded from.
    """
    prefix = normalize_prefix(prefix)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        manager = app.state.service.manager

        async def reap() -> None:
            while True:
                await asyncio.sleep(min(60, manager.idle_seconds) if manager.idle_seconds > 0 else 60)
                await asyncio.to_thread(manager.unload, expired=True, default_idle=manager.idle_seconds if manager.idle_seconds > 0 else float("inf"))

        from omokage.api.routers.agent import prune_blobs

        await asyncio.to_thread(prune_blobs, app.state.service.path.parent / "agent-images")

        async def reload_settings() -> None:
            while True:
                await asyncio.sleep(1)
                if await asyncio.to_thread(app.state.service.config.reload):
                    scheduler = app.state.jobs.scheduler
                    with scheduler.lock:
                        scheduler.dispatch()

        watcher = asyncio.create_task(reload_settings())
        polling = asyncio.create_task(monitor(app))
        task = asyncio.create_task(reap())
        bridge = asyncio.create_task(notifications.stream())
        try:
            yield
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            bridge.cancel()
            with suppress(asyncio.CancelledError):
                await bridge
            await notifications.server.shutdown()
            polling.cancel()
            with suppress(asyncio.CancelledError):
                await polling
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await asyncio.to_thread(app.state.training.close)
            await asyncio.to_thread(app.state.jobs.close)
            manager.unload()
            manager.downloads.pool.shutdown(wait=True)

    app = FastAPI(
        title="Omokage",
        lifespan=lifespan,
        docs_url=f"{prefix}/docs" if prefix else "/docs",
        redoc_url=f"{prefix}/redoc" if prefix else "/redoc",
        openapi_url=f"{prefix}/openapi.json" if prefix else "/openapi.json",
    )
    from omokage.api.routers.models import router as models_router
    from omokage.api.routers.runs import router
    from omokage.api.schema import document
    from omokage.core.inference.service import InspectService

    app.state.service = InspectService(data_dir, settings_path=settings_path, overrides=overrides)
    token = token or os.getenv("OMOKAGE_ACCESS_TOKEN")
    app.state.secret = (token or "").encode()
    if collections is not None and not token:
        raise ValueError("An embedded collection service requires a global access token")
    notifications = Notifications(app.state.service.config.events, app.state.secret, header_only=collections is not None)
    if token:
        app.add_middleware(AccessToken, token=token, prefix=prefix, collections=collections is not None)
    hosts = hosts if hosts is not None else set()
    hosts.update(h.strip() for h in os.getenv("OMOKAGE_ALLOWED_HOSTS", "").split(",") if h.strip())
    app.add_middleware(BrowserAccess, config=app.state.service.config, hosts=hosts)
    install_errors(app)
    app.add_middleware(ApiLanguage)
    app.state.jobs = Jobs(app.state.service)
    app.state.datasets = Datasets(app.state.service.path)
    app.state.tracked_folders = tracked_folders if tracked_folders is not None else TrackedFolders()
    app.state.collections = collections
    app.state.training = Training(app.state.datasets, app.state.service.manager, app.state.jobs.events)
    app.state.experiments = Experiments(app.state.training)
    app.state.host_status = {}
    app.include_router(agent_router, prefix=prefix)
    app.include_router(ops_router, prefix=prefix)
    if not agent_only:
        app.include_router(tasks_router, prefix=prefix)
        app.include_router(experiments_router, prefix=prefix)
        app.include_router(hosts_router, prefix=prefix)
        app.include_router(datasets_router, prefix=prefix)
        app.include_router(library_router, prefix=prefix)
        app.include_router(jobs_router, prefix=prefix)
        app.include_router(outputs_router, prefix=prefix)
        app.include_router(presets_router, prefix=prefix)
        app.include_router(queue_router, prefix=prefix)
        app.include_router(training_router, prefix=prefix)
        app.include_router(storage_router, prefix=prefix)
    if not agent_only:
        from omokage.api.routers.collections import router as collections_router

        app.include_router(collections_router, prefix=prefix)
    app.include_router(system_router, prefix=prefix)
    app.include_router(router, prefix=prefix)
    app.include_router(models_router, prefix=prefix)
    app.add_api_route(f"{prefix}/api/v1/models", refresh_catalog)
    dist = Path(__file__).resolve().parents[1] / "webui" / "dist"
    # FastAPI reads its routes back through its included routers, so the socket route joins them there,
    # ahead of the workbench's catch-all mount below: the same realm a standalone server answers.
    app.router.routes = [*app.router.routes, SocketRouter(notifications.app, f"{prefix}/socket.io")]
    if dist.is_dir() and not agent_only:
        app.mount(f"{prefix}/" if prefix else "/", SPAStaticFiles(directory=dist, html=True), name="workbench")
    document(app, prefix)
    return app


class SPAStaticFiles(StaticFiles):
    """Hashed files under ``assets/`` are cached for a year; ``index.html`` is never cached, and a page
    address that accepts HTML falls back to it (the workbench routes by hash)."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code != 404 or not self._accepts_html(scope):
                raise
            response = await super().get_response("index.html", scope)
        if path.startswith("assets/") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response

    @staticmethod
    def _accepts_html(scope: Scope) -> bool:
        return any(key == b"accept" and b"text/html" in value for key, value in scope.get("headers", []))
