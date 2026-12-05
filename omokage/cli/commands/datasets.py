from pathlib import Path

import typer

from omokage.cli.client import call, fields


def project(ctx: typer.Context, name: str) -> None:
    call(ctx, "POST", "projects", json={"name": name})


def list_datasets(ctx: typer.Context, project: str = "") -> None:
    call(ctx, "GET", f"projects/{project}/datasets" if project else "projects")


def create(ctx: typer.Context, project: str, name: str) -> None:
    call(ctx, "POST", f"projects/{project}/datasets", json={"name": name})


def import_folder(ctx: typer.Context, dataset: str, path: str) -> None:
    call(ctx, "POST", f"datasets/{dataset}/import", params={"path": path})


def upload(ctx: typer.Context, dataset: str, image: Path) -> None:
    with image.open("rb") as stream:
        call(ctx, "POST", f"datasets/{dataset}/samples", files={"image": (image.name, stream)})


def prepare(ctx: typer.Context, dataset: str, options: str = "{}") -> None:
    call(ctx, "POST", f"datasets/{dataset}/prepare", json=fields(options), queued=True)


def review(ctx: typer.Context, sample: str, caption: str) -> None:
    call(ctx, "PUT", f"samples/{sample}", json={"caption": caption, "reviewed": True})


def report(ctx: typer.Context, dataset: str, issue: str = "", limit: int = 50, offset: int = 0) -> None:
    call(ctx, "GET", f"datasets/{dataset}/report", params=dict(issue=issue, limit=limit, offset=offset))
