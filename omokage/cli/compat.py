"""Let any typer run the command line on either Pydantic version.

typer 0.29 moved its parameter coercion onto Pydantic v2's ``TypeAdapter`` and validators, and imports
those names outright. Omokage runs inside hosts that keep Pydantic v1 — Stable Diffusion WebUI still
installs ``pydantic==1.10`` — so with a v1 environment those names are supplied here instead, built
from what v1 does have: a value is passed through the before-validators, coerced by a one-field model,
then passed through the after-validators.

The names are only installed when typer is new enough to look for them, and only on v1: a library that
detects a version by ``hasattr(pydantic, "TypeAdapter")`` must not be told v2 is there.
"""

from __future__ import annotations

import inspect
from typing import Annotated, Any, get_args, get_origin

import pydantic

from omokage.core.record import PYDANTIC_V2, parse_value, schema_of


class ValidationInfo:
    """What v2 hands a validator: the context the caller passed, which typer fills with its CLI state."""

    def __init__(self, context: Any = None) -> None:
        self.context = context


class BeforeValidator:
    def __init__(self, func: Any) -> None:
        self.func = func


class AfterValidator:
    def __init__(self, func: Any) -> None:
        self.func = func


class PydanticSchemaGenerationError(Exception):
    """Raised for an annotation this stand-in cannot describe, so typer falls back to passing it through."""


def _split(annotation: Any) -> tuple[Any, list[Any], list[Any]]:
    """The base type and its before and after validators, from ``Annotated[base, ...]``."""
    if get_origin(annotation) is Annotated:
        base, *metadata = get_args(annotation)
    else:
        base, metadata = annotation, []
    before = [m for m in metadata if isinstance(m, BeforeValidator)]
    after = [m for m in metadata if isinstance(m, AfterValidator)]
    return base, before, after


def _call(validator: Any, value: Any, info: ValidationInfo) -> Any:
    """Run one validator: ``(value, info)`` where it asks for the info, ``(value)`` otherwise."""
    parameters = [p for p in inspect.signature(validator.func).parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    if not parameters and inspect.ismethod(validator.func):
        parameters = [p for p in inspect.signature(validator.func.__func__).parameters.values() if p.kind is p.POSITIONAL_OR_KEYWORD][:1]
    # typer names it ``info``; a plain function (``str.strip``) has an argument of its own there.
    takes_info = len(parameters) > 1 and (parameters[1].name == "info" or parameters[1].annotation is ValidationInfo)
    return validator.func(value, info) if takes_info else validator.func(value)


class TypeAdapter:
    """``validate_python`` over an annotation, as typer calls it.

    On v2 the real adapter answers, validators and all; the stand-in only exists for the v1 case, where
    the validators are run here and the value is coerced by a one-field model.
    """

    # typer writes ``TypeAdapter[Any]`` in annotations it evaluates at import time.
    __class_getitem__ = classmethod(lambda cls, _item: cls)

    def __init__(self, annotation: Any, config: Any = None) -> None:
        self.annotation = annotation
        if PYDANTIC_V2:
            self.delegate = pydantic.TypeAdapter(annotation, config=config)
            return
        self.base, self.before, self.after = _split(annotation)
        try:
            # ``None`` is never a valid value here: this only asks whether v1 can describe the type.
            pydantic.create_model("_Coerced", value=(self.base, ...))
        except Exception as exc:  # an annotation v1 cannot describe: let typer pass it through
            raise PydanticSchemaGenerationError(str(exc)) from exc

    def validate_python(self, value: Any, context: Any = None, **_: Any) -> Any:
        if PYDANTIC_V2:
            return self.delegate.validate_python(value, context=context)
        info = ValidationInfo(context)
        try:
            for validator in self.before:
                value = _call(validator, value, info)
            value = parse_value(self.base, value)
            for validator in self.after:
                value = _call(validator, value, info)
        except pydantic.ValidationError:
            raise
        except ValueError as exc:
            raise _invalid(str(exc)) from exc
        return value

    def validate_json(self, text: str, **_: Any) -> Any:
        import json

        return self.validate_python(json.loads(text))

    def json_schema(self, *, ref_template: str = "#/components/schemas/{model}", **_: Any) -> dict[str, Any]:
        if PYDANTIC_V2:
            return self.delegate.json_schema(ref_template=ref_template)
        return schema_of(self.base, ref_template=ref_template)


_Blank = pydantic.create_model("_Blank")
"""The model a stand-in validation error is reported against; typer only reads its message."""


def _invalid(message: str) -> pydantic.ValidationError:
    """A v1 validation error, which is what typer catches."""
    from pydantic.error_wrappers import ErrorWrapper

    return pydantic.ValidationError([ErrorWrapper(ValueError(message), loc="value")], _Blank)


def needs_stand_ins() -> bool:
    """Whether typer is new enough to import the v2 names, and Pydantic is old enough to lack them."""
    if PYDANTIC_V2:
        return False
    try:
        from importlib.metadata import version

        parts = version("typer").split(".")
        return (int(parts[0]), int(parts[1])) >= (0, 29)
    except Exception:  # not installed, or an unparsable version: nothing to stand in for
        return False


def install() -> None:
    """Put the names typer imports where it looks for them. Idempotent, and a no-op on v2."""
    if not needs_stand_ins() or hasattr(pydantic, "AfterValidator"):
        return
    pydantic.AfterValidator = AfterValidator  # type: ignore[attr-defined]
    pydantic.BeforeValidator = BeforeValidator  # type: ignore[attr-defined]
    pydantic.TypeAdapter = TypeAdapter  # type: ignore[attr-defined]
    pydantic.ValidationInfo = ValidationInfo  # type: ignore[attr-defined]
    from pydantic import errors

    # typer imports it from ``pydantic.errors``, where v1 has no such name.
    _registered: Any = errors
    _registered.PydanticSchemaGenerationError = PydanticSchemaGenerationError
