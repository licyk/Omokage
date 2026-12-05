import typer

from omokage.cli.client import call


def list_jobs(ctx: typer.Context, active: bool = False, kind: str = "", limit: int = 100, offset: int = 0) -> None:
    call(ctx, "GET", "queue", params=dict(active=active, kind=kind, limit=limit, offset=offset))


def status(ctx: typer.Context, job: str) -> None:
    call(ctx, "GET", "queue/" + job)


def log(ctx: typer.Context, job: str, after: int = 0) -> None:
    call(ctx, "GET", f"queue/{job}/log", params={"after": after})


def clear_log(ctx: typer.Context, job: str) -> None:
    call(ctx, "DELETE", f"queue/{job}/log")


def retry(ctx: typer.Context, job: str, failed_only: bool = False) -> None:
    call(ctx, "POST", f"queue/{job}/retry", params={"failed_only": failed_only}, queued=True)


def cancel(ctx: typer.Context, job: str) -> None:
    call(ctx, "POST", f"queue/{job}/control", params={"cancel": True})


def clear(ctx: typer.Context, job: str | None = None, status: str = "") -> None:
    call(ctx, "DELETE", "queue/" + job if job else "queue", params={"status": status})
