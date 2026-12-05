import typer

from omokage.cli.client import call, fields


def list_experiments(ctx: typer.Context) -> None:
    call(ctx, "GET", "experiments")


def create_experiment(ctx: typer.Context, name: str, dataset: str, model: str, options: str = "{}") -> None:
    call(ctx, "POST", "experiments", json={"name": name, "options": fields(options) | {"model": model, "dataset": dataset}})


def methods(ctx: typer.Context, model: str) -> None:
    call(ctx, "GET", "training-methods/" + model)


def plan(ctx: typer.Context, experiment: str) -> None:
    call(ctx, "GET", f"experiments/{experiment}/plan")


def run(ctx: typer.Context, experiment: str, through: str = "register", force: bool = False, stage: list[str] = typer.Option([])) -> None:
    call(ctx, "POST", f"experiments/{experiment}/run", params={"through": through, "force": force, "stages": stage}, queued=True)


def metrics(ctx: typer.Context, experiment: str, stage: str = "") -> None:
    call(ctx, "GET", f"experiments/{experiment}/metrics", params={"stage": stage} if stage else {})
