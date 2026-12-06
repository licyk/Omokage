"""Connections and requests for local and remote management commands."""

from __future__ import annotations

import json
from time import sleep
from typing import TYPE_CHECKING, Any

import httpx
import typer

from omokage.api.access import client_headers
from omokage.core.errors import exit_status
from omokage.core.i18n import current_locale, tr
from omokage.core.net.discovery import discover, server_url
from omokage.core.settings.service import data_root

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


def connection_options(ctx: typer.Context, server: str = "", local: bool = False, wait: bool = False) -> None:
    if server and local:
        raise typer.BadParameter(tr("Choose one connection mode"))
    ctx.obj = (server, local, wait)


def connect(ctx: typer.Context) -> tuple[httpx.Client | TestClient, bool]:
    server, local, wait = ctx.obj
    root = data_root()
    address = server or discover(root)
    headers = client_headers() | {"Accept-Language": current_locale.get(), "X-Omokage-Client": "cli"}
    embedded = local and not address
    if embedded:
        from fastapi.testclient import TestClient
        from filelock import FileLock

        from omokage.api.app import create_app
        from omokage.api.hosting import CallerAddress

        root.mkdir(parents=True, exist_ok=True)
        ctx.with_resource(FileLock(root / ".manage.lock"))
        client = ctx.with_resource(TestClient(CallerAddress(create_app(root), ("127.0.0.1", 0)), base_url="http://localhost", headers=headers))
    else:
        client = ctx.with_resource(httpx.Client(base_url=(address or server_url()).rstrip("/") + "/", headers=headers, timeout=None))
    return client, wait or embedded


def call(ctx: typer.Context, method: str, path: str, *, queued: bool = False, **kwargs: Any) -> None:
    client, wait = connect(ctx)

    def request(method: str, path: str, **args: Any) -> Any:
        try:
            response = client.request(method, "api/v1/" + path, **args)
        except httpx.RequestError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
        if not response.is_success:
            typer.echo(response.text, err=True)
            raise typer.Exit(exit_status(response.status_code))
        return response.json()

    result = request(method, path, **kwargs)
    if queued and wait and (key := result.get("id") or result.get("job")) and not result.get("reused"):
        while True:
            result = request("GET", "queue/" + key)
            if result["status"] not in ("queued", "running", "waiting"):
                break
            sleep(0.2)
    typer.echo(json.dumps(result, ensure_ascii=False))
    if queued and wait and result.get("status") in ("failed", "partial", "interrupted", "cancelled"):
        raise typer.Exit(1)


def fields(options: str) -> dict:
    try:
        raw = json.loads(options)
        if isinstance(raw, dict):
            return raw
    except ValueError:
        pass
    raise typer.BadParameter(tr("Expected a JSON object"))
