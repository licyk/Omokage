import typer

from omokage.cli.client import call, fields
from omokage.core.i18n import tr


def download_batch(ctx: typer.Context, model: list[str] = typer.Option([]), asset: list[str] = typer.Option([])) -> None:
    if not model and not asset:
        raise typer.BadParameter(tr("Select at least one model or asset"))
    call(ctx, "POST", "queue/manage", json={"kind": "download_batch", "models": model, "assets": asset}, queued=True)


def storage(ctx: typer.Context, old: str = "", new: str = "", fix: bool = False, prune: bool = False) -> None:
    call(ctx, "POST", "storage/check", params=dict(old=old, new=new, fix=fix, prune=prune))


def settings(ctx: typer.Context, patch: str = "") -> None:
    if patch:
        call(ctx, "PATCH", "settings", json=fields(patch))
    else:
        call(ctx, "GET", "settings")
