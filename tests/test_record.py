"""One record base for both Pydantic versions: the same API, the same output shape."""

from typing import Annotated, Literal

import pytest
from pydantic import Field, ValidationError

from omokage.core.record import PYDANTIC_V2, PositiveInt, Record, field_names, limited, parse_json, parse_value, schema_of


class Inner(Record):
    name: str = ""
    count: int = 0


class Outer(Record):
    text: str = "x"
    optional: int | None = None
    inner: Inner = Field(default_factory=Inner)
    kind: Literal["one", "two"] = "one"
    bounded: Annotated[int, limited(ge=1, le=5)] = 3
    # A mapping's values cannot carry a bound through ``Annotated`` on v1; ``PositiveInt`` is how the
    # settings model does it, and it is enforced on both.
    per_key: dict[str, PositiveInt] = Field(default_factory=dict)


class Strict(Record):
    need: str


def test_a_defaulted_field_is_in_the_answer_on_both_versions():
    """The workbench's types are generated from this: a field the server always sends must be required."""
    assert sorted(Outer().model_dump()) == ["bounded", "inner", "kind", "optional", "per_key", "text"]
    assert sorted(Outer().model_dump(mode="json")) == ["bounded", "inner", "kind", "optional", "per_key", "text"]


def test_exclude_unset_still_names_only_what_was_set():
    assert sorted(Outer(text="y").model_dump(exclude_unset=True)) == ["text"]


def test_a_record_survives_a_round_trip_and_a_copy():
    original = Outer(text="a", inner=Inner(name="n", count=2))
    assert Outer.model_validate_json(original.model_dump_json()) == original
    updated = original.model_copy(update={"text": "b"})
    assert updated.text == "b" and "inner" in updated.model_dump()
    assert original.model_copy(deep=True) == original


def test_the_schema_carries_defaults_and_nested_definitions():
    schema = Outer.model_json_schema()
    assert "default" in str(schema["properties"]["text"])
    assert "Inner" in schema["$defs"]


@pytest.mark.parametrize("value", [0, 6])
def test_a_bound_is_enforced_where_the_field_is_declared(value):
    with pytest.raises(ValidationError):
        Outer(bounded=value)


def test_a_bound_inside_a_mapping_is_enforced():
    with pytest.raises(ValidationError):
        Outer(per_key={"k": 0})


def test_a_choice_is_enforced():
    # The value a caller can send is unconstrained at the type level: it arrives as data.
    with pytest.raises(ValidationError):
        Outer.model_validate({"kind": "three"})


def test_a_union_and_a_list_of_records_are_parsed_where_no_model_is():
    reference = parse_json(Inner | dict, '{"name": "n"}')
    assert reference.name == "n"
    # A payload the record cannot take falls through to the other member of the union.
    assert parse_json(Strict | dict, '{"other": 1}') == {"other": 1}
    assert [row.count for row in parse_json(list[Inner], '[{"name": "a"}, {"name": "b", "count": 2}]')] == [0, 2]
    assert parse_value(str, "sdpa") == "sdpa"


def test_the_schema_of_a_union_names_its_parts():
    described = schema_of(Inner | dict)
    assert "anyOf" in described and "Inner" in described["$defs"]


def test_field_names_reads_the_declared_fields():
    assert field_names(Inner) == {"name", "count"}
    assert PYDANTIC_V2 in (True, False)
