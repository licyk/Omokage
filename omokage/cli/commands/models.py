import json
from time import sleep
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import typer

from omokage.api.access import client_headers
from omokage.core.errors import exit_status
from omokage.core.i18n import current_locale, tr
from omokage.core.inference.request import Attention, Backend
from omokage.core.models.catalog import Model, describe, manifest
from omokage.core.models.downloads import Downloads
from omokage.core.net.discovery import server_url
from omokage.core.settings.service import Configuration, data_root
from omokage.runtime.compute import capabilities
from omokage.runtime.manager import ModelManager


def local_model(name: str) -> Model:
    if name not in manifest()[0]:
        raise typer.BadParameter(tr("Unknown model: {model}", model=name))
    return manifest()[0][name]


def server_request(server: str, path: str, method: str = "GET", body: dict | None = None) -> Any:
    try:
        with urlopen(
            Request(
                f"{(server or server_url()).rstrip('/')}/api/v1/{path}",
                data=json.dumps(body).encode() if body is not None else None,
                method=method,
                headers={"Accept-Language": current_locale.get(), "Content-Type": "application/json", **client_headers()},
            ),
            timeout=60,
        ) as response:
            return json.load(response)
    except HTTPError as exc:
        text = exc.read().decode()
        try:
            detail = json.loads(text)
            typer.echo(f"{detail['code']}: {detail['message']}", err=True)
        except (ValueError, KeyError, TypeError):
            typer.echo(text, err=True)
        raise typer.Exit(exit_status(exc.code)) from exc
    except URLError as exc:
        raise typer.BadParameter(tr("Cannot reach Omokage at {server}: {reason}", server=server, reason=exc.reason)) from exc


def download(model: str) -> None:
    """Download one pinned model into the local model directory."""
    root = data_root(None)
    root.mkdir(parents=True, exist_ok=True)
    store = Downloads(Configuration(root / "runs.sqlite3"))
    try:
        progress, future = store.start(local_model(model))
        previous = ""
        while not future.done():
            line = f"{progress.completed}/{progress.total} {progress.file} {progress.file_bytes / 2**20:.1f} MiB"
            if line != previous:
                typer.echo(line, err=True)
                previous = line
            sleep(0.5)
        typer.echo(future.result())
    finally:
        store.pool.shutdown()


def remove(model: str, server: str | None = None, yes: bool = False) -> None:
    """Remove installed weights locally or through a running server."""
    if not yes:
        typer.confirm(tr("Remove the installed files for {model}?", model=model), abort=True)
    if server:
        removed = server_request(server, f"models/{quote(model, safe='')}", "DELETE")["removed"]
    else:
        manager = ModelManager()
        removed = manager.downloads.remove(local_model(model), manager)
    typer.echo(tr("Removed {count} files", count=removed))


def runtime(server: str = "") -> None:
    """Show resident models and downloads in a running server."""
    typer.echo(json.dumps(server_request(server, "runtime"), ensure_ascii=False, indent=2))


def unload(model: str, server: str = "") -> None:
    """Release the model from the running server's memory."""
    result = server_request(server, f"models/{quote(model, safe='')}/unload", "POST")
    typer.echo(tr("Unloaded {count} instances", count=result["unloaded"]))


def devices() -> None:
    """List local compute devices and installed attention implementations."""
    typer.echo(json.dumps(capabilities(), ensure_ascii=False, indent=2))


def attention(engine: str, value: Attention | None = None, server: str = "") -> None:
    """Set an engine's default attention. Omit --value to follow the environment's default again."""
    typer.echo(json.dumps(server_request(server, f"engines/{quote(engine, safe='')}", "PATCH", {"attention": value})))


def models(as_json: bool = typer.Option(False, "--json")) -> None:
    rows = describe()
    if as_json:
        typer.echo(json.dumps(rows, ensure_ascii=False))
    else:
        for row in rows:
            typer.echo(f"{row['id']:28} {tr(row['mode']):9} {tr(row['status'])}")


def doctor(engine: str | None = None) -> None:
    """Diagnose the local runtime and installed inference engines."""
    from omokage.runtime.diagnostics import doctor as diagnose

    typer.echo(json.dumps(diagnose(engine), ensure_ascii=False, indent=2))


def readiness(model: str, backend: Backend = "auto") -> None:
    """Check the model files, runtime and engine policy."""
    from omokage.runtime.readiness import readiness_report

    root = data_root()
    root.mkdir(parents=True, exist_ok=True)
    report = readiness_report(local_model(model), Configuration(root / "runs.sqlite3").value, backend)
    typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
    if not (report["ready"] and report.get("installed", True) and report["enabled"] and report["compatible"] and not report["licence"]):
        raise typer.Exit(1)


def verify(model: str) -> None:
    """Verify local model files against their pinned checksums."""
    from omokage.core.models.library import verify as verify_files

    profile = local_model(model)
    result = verify_files(profile, profile.directory())
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["ok"]:
        raise typer.Exit(1)
