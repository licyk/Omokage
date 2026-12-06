"""typer's parameter coercion on either Pydantic version."""

import subprocess
import sys

import pytest

from omokage.cli import compat
from omokage.core.record import PYDANTIC_V2


def test_the_stand_ins_are_only_installed_where_they_are_needed():
    """On v2 nothing is replaced; on v1 they appear only if typer is new enough to import them."""
    import pydantic

    compat.install()
    if PYDANTIC_V2:
        assert pydantic.TypeAdapter is not compat.TypeAdapter
    else:
        assert pydantic.AfterValidator is compat.AfterValidator


def test_a_value_goes_through_the_validators_and_the_type():
    adapter = compat.TypeAdapter(_annotated(compat.BeforeValidator(str.strip)))
    assert adapter.validate_python("7") == 7
    assert adapter.validate_python(" 3 ") == 3


def test_a_validator_sees_the_context_the_caller_passes():
    seen = {}

    def record(value, info):
        seen["context"] = info.context
        return value

    adapter = compat.TypeAdapter(_annotated(before(record)))
    adapter.validate_python("1", context={"ctx": "here"})
    assert seen["context"] == {"ctx": "here"}


def test_a_rejected_value_is_a_validation_error():
    import pydantic

    adapter = compat.TypeAdapter(_annotated(before(str.strip)))
    with pytest.raises(pydantic.ValidationError):
        adapter.validate_python("not a number")


@pytest.mark.parametrize("arguments", [["--help"], ["inspect", "--help"], ["manage", "jobs", "--help"]])
def test_the_command_line_answers_whoever_installs_it(arguments):
    """The entry point is what typer meets first: it must build on v1 and v2 alike."""
    # The console script writes UTF-8 whatever the platform's default encoding is, as WebUI's console is.
    finished = subprocess.run(
        [sys.executable, "-m", "omokage", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert finished.returncode == 0, finished.stderr
    assert "omokage" in finished.stdout.lower()


def _annotated(*metadata):
    from typing import Annotated

    return Annotated[int, *metadata]


def before(func):
    """A before-validator of whichever version is installed: the stand-in only exists on v1."""
    if PYDANTIC_V2:
        from pydantic import BeforeValidator

        return BeforeValidator(func)
    return compat.BeforeValidator(func)
