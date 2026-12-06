"""One record base for both Pydantic versions.

Omokage is imported into hosts that pin their own Pydantic — Stable Diffusion WebUI still installs
``pydantic==1.10`` alongside ``fastapi==0.94`` — so its models are written in the v2 terms once and
this module supplies them on v1: ``model_validate``, ``model_validate_json``, ``model_dump``,
``model_dump_json``, ``model_copy`` and ``model_json_schema``.

Three helpers cover what a base class cannot: ``limited`` builds a field that is more than its
annotation (a bound, a pattern, a set of choices), ``parse`` validates a plain value against an
annotation that is not one model (a union of records, a list of them), and ``schema_of`` describes
such an annotation. All of them hide which version answered.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from types import UnionType
from typing import TYPE_CHECKING, Any, Union, get_args, get_origin

import pydantic
from pydantic import BaseModel, Field, conint
from typing_extensions import TypeAliasType

if TYPE_CHECKING:
    from typing import Annotated, Self

PYDANTIC_V2 = hasattr(BaseModel, "model_validate")

if TYPE_CHECKING:
    PositiveInt = Annotated[int, Field(ge=1)]
else:
    # v1 reads no bound from an ``Annotated`` inside a mapping's values; ``conint`` is one on both.
    PositiveInt = conint(ge=1)


def _v1(obj: Any, name: str, *args: Any, **kwargs: Any) -> Any:
    """Call a v1-only method through ``Any``, so only the branch that runs on v1 touches it.

    v2's stubs mark these methods deprecated, and the checks run against v2.
    """
    return getattr(obj, name)(*args, **kwargs)


def _v1_attr(obj: Any, name: str) -> Any:
    """Read a v1-only attribute, for the same reason."""
    return getattr(obj, name)


class Record(BaseModel):
    """A record whose API reads the same, and whose output names every field, on both versions.

    A defaulted field is part of the answer, so the generated TypeScript describes what the server
    sends rather than what a caller happened to pass. v2 does that with a model config; on v1 it is
    done where v1 collects the values to dump, which is also the only place the ``exclude_unset``
    callers keep their meaning.
    """

    if PYDANTIC_V2:
        model_config = {"json_schema_serialization_defaults_required": True}
    else:

        @classmethod
        def model_validate(cls, obj: Any, **kwargs: Any) -> Self:
            return _v1(cls, "parse_obj", obj, **kwargs)

        @classmethod
        def model_validate_json(cls, json_data: str | bytes | bytearray, **kwargs: Any) -> Self:
            return _v1(cls, "parse_raw", json_data, **kwargs)

        def model_dump(self, *, mode: str = "python", **kwargs: Any) -> dict[str, Any]:
            return json.loads(_v1(self, "json", **kwargs)) if mode == "json" else _v1(self, "dict", **kwargs)

        def model_dump_json(self, **kwargs: Any) -> str:
            return _v1(self, "json", **kwargs)

        def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
            return _v1(self, "copy", update=dict(update) if update else None, deep=deep)

        @classmethod
        def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
            # v2 files them under ``$defs``; the OpenAPI document is assembled from either.
            schema = dict(_v1(cls, "schema", *args, **kwargs))
            if "definitions" in schema:
                schema["$defs"] = schema.pop("definitions")
            return schema

        def _iter(self, *args: Any, **kwargs: Any) -> Iterator[tuple[str, Any]]:
            seen = set()
            for name, value in _v1(super(), "_iter", *args, **kwargs):
                seen.add(name)
                yield name, value
            # ``copy()`` walks the fields too: a default it filled in there would come back on the next
            # dump, and ``exclude_unset`` means what it says.
            if not kwargs.get("to_dict") or kwargs.get("exclude_unset"):
                return
            include, exclude = kwargs.get("include"), kwargs.get("exclude")
            for name in _v1_attr(type(self), "__fields__"):
                if name in seen:
                    continue
                if include is not None and name not in include:
                    continue
                if isinstance(exclude, Mapping) and name in exclude:
                    continue
                yield name, getattr(self, name)


def field_names(model: type[BaseModel]) -> set[str]:
    """The fields this model declares, whichever version is installed."""
    return set(model.model_fields if PYDANTIC_V2 else _v1_attr(model, "__fields__"))


def limited(
    *,
    pattern: str | None = None,
    ge: float | None = None,
    le: float | None = None,
) -> Any:
    """A field constraint, for the places ``Field(...)`` cannot carry it: an alias, or a mapping's value.

    A set of choices is written as a ``Literal`` instead: both versions know that one on its own.
    """
    if PYDANTIC_V2:
        return Field(pattern=pattern, ge=ge, le=le)
    return Field(regex=pattern or None, ge=ge, le=le)


def parse_json(annotation: Any, text: str | bytes) -> Any:
    """Validate a JSON document against an annotation that is not one model, on either version.

    v2 answers with ``TypeAdapter``, which v1 has no counterpart for; v1 answers through a throwaway
    record holding the annotation in one required field.
    """
    if PYDANTIC_V2:
        from pydantic import TypeAdapter

        return TypeAdapter(annotation).validate_json(text)
    holder = pydantic.create_model("_Parse", value=(_for_v1(annotation), ...))
    return _v1(holder, "parse_obj", {"value": json.loads(text)}).value


def parse_value(annotation: Any, value: Any) -> Any:
    """Validate a value that is already decoded, against an annotation that is not one model."""
    if PYDANTIC_V2:
        from pydantic import TypeAdapter

        return TypeAdapter(annotation).validate_python(value)
    holder = pydantic.create_model("_Parse", value=(_for_v1(annotation), ...))
    return _v1(holder, "parse_obj", {"value": value}).value


def schema_of(annotation: Any, *, ref_template: str = "#/components/schemas/{model}") -> dict[str, Any]:
    """The JSON schema of an annotation that is not one model: a union, a list, a tuple."""
    if PYDANTIC_V2:
        from pydantic import TypeAdapter

        return TypeAdapter(annotation).json_schema(ref_template=ref_template)
    holder = pydantic.create_model("_Schema", value=(_for_v1(annotation), ...))
    described = dict(_v1(holder, "schema", ref_template=ref_template))
    schema = dict(described.get("properties", {}).get("value", {}))
    if "definitions" in described:
        schema["$defs"] = described["definitions"]
    # A fixed-length tuple is ``prefixItems`` in JSON Schema 2020-12, which is what v2 emits; v1 still
    # writes the older ``items`` array.
    if isinstance(schema.get("items"), list):
        schema["prefixItems"] = schema.pop("items")
    return schema


def _for_v1(annotation: Any) -> Any:
    """The same annotation in the forms v1 understands.

    ``A | B`` is ``types.UnionType`` on 3.10+, which v1 does not read; a ``TypeAliasType`` is opaque to
    it as well. Both are taken apart, and a generic argument with either inside is rebuilt.
    """
    if isinstance(annotation, UnionType):
        # ``Union[...]`` on purpose: v1 does not read the 3.10 spelling this is replacing.
        return Union[tuple(_for_v1(arg) for arg in get_args(annotation))]  # noqa: UP007
    if isinstance(annotation, TypeAliasType):
        return _for_v1(annotation.__value__)
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is not None and args and any(isinstance(arg, UnionType | TypeAliasType) for arg in args):
        return origin[tuple(_for_v1(arg) for arg in args)]
    return annotation
