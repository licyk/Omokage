"""Shared Typer options for the root, command groups and leaf commands."""

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer
from typer.core import TyperCommand, TyperGroup

from omokage.core.errors import DomainError, exit_status
from omokage.core.i18n import tr


def enable_debug(ctx: typer.Context, value: bool) -> None:
    if value and not ctx.resilient_parsing:
        logger = logging.getLogger("omokage")
        previous = logger.level
        ctx.call_on_close(lambda: logger.setLevel(previous))
        if not logger.hasHandlers():
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
            logger.addHandler(handler)
            ctx.call_on_close(lambda: logger.removeHandler(handler))
        logger.setLevel(logging.DEBUG)


def set_data_dir(ctx: typer.Context, value: Path | None) -> None:
    if value is not None and not ctx.resilient_parsing:
        key = "OMOKAGE_DATA_DIR"
        previous = os.environ.get(key)
        if previous is None:
            ctx.call_on_close(lambda: os.environ.pop(key, None))
        else:
            ctx.call_on_close(lambda: os.environ.__setitem__(key, previous))
        os.environ[key] = str(value.expanduser().resolve())


def shared_options(
    debug: Annotated[bool, typer.Option("--debug", callback=enable_debug, is_eager=True, expose_value=False, help=tr("Print debug logs."))] = False,
    data_dir: Annotated[Path | None, typer.Option(callback=set_data_dir, is_eager=True, expose_value=False, help=tr("Use this Omokage data directory."))] = None,
) -> None:
    """Declare the options inherited by every command."""


def inherited_options(ctx: typer.Context) -> list[Any]:
    # Reuse the root's parsed option definitions, including their types, help and callbacks.
    if ctx.parent is None:
        return []
    return [p for p in ctx.find_root().command.params if p.name in ("debug", "data_dir")]


class Command(TyperCommand):
    def get_params(self, ctx: Any) -> list[Any]:
        return [*super().get_params(ctx), *inherited_options(ctx)]

    def invoke(self, ctx: Any) -> Any:
        logger = logging.getLogger(__name__)
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(tr("Running command: {command}", command=ctx.command_path))
        try:
            return super().invoke(ctx)
        except DomainError as exc:
            typer.echo(f"{exc.code}: {exc}", err=True)
            raise typer.Exit(exit_status(exc.status)) from exc


class Group(TyperGroup):
    def get_params(self, ctx: Any) -> list[Any]:
        return [*super().get_params(ctx), *inherited_options(ctx)]

    def list_commands(self, ctx: Any) -> list[str]:
        return sorted(self.commands)


def typer_factory(help: str) -> typer.Typer:
    return typer.Typer(help=tr(help), cls=Group, no_args_is_help=True, pretty_exceptions_enable=False)


def register(app: typer.Typer, name: str, handler: Callable[..., Any], help: str = "") -> None:
    app.command(name=name, cls=Command, help=tr(help or handler.__doc__ or ""))(handler)
