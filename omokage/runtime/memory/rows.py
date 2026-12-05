"""Opt-in row streaming contract for stacked expert weights. Adapted from Mizuoto."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    import torch

ATTRIBUTE = "_omokage_rows"
"""Set in a row module's ``__dict__`` by the handle streaming its unit: the ``RowSource``."""


class RowSource(Protocol):
    device: str
    """Where the rows are wanted (the handle's load device)."""

    def take(self, module: Any, name: str, row: int) -> torch.Tensor:
        """Row ``row`` of ``module``'s parameter ``name`` on ``device`` (a new tensor, the parameter's dtype)."""
        ...


def source(module: Any) -> RowSource | None:
    """The source of ``module``'s rows while its unit streams, else None (its parameters are where it computes)."""
    return module.__dict__.get(ATTRIBUTE)


def streams_rows(module: Any) -> bool:
    return bool(getattr(type(module), "STREAM_ROWS", False))


def row_reserve(module: Any) -> int:
    """The device bytes ``module`` holds in rows at once while streamed (its ``row_reserve()``, else none)."""
    reserve = getattr(module, "row_reserve", None)
    return int(reserve()) if callable(reserve) else 0
