"""The application's version, from the installed distribution or, in a checkout, from pyproject.toml."""

import re
from functools import cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version
from pathlib import Path


@cache
def current_version() -> str:
    """``X.Y.Z``: the installed package's, or the source tree's ``pyproject.toml`` when running from a checkout."""
    try:
        return distribution_version("omokage")
    except PackageNotFoundError:
        pass
    manifest = Path(__file__).resolve().parents[2] / "pyproject.toml"
    try:
        found = re.search(r'^version\s*=\s*"([^"]+)"', manifest.read_text(encoding="utf-8"), re.M)
    except OSError:
        found = None
    return found.group(1) if found else "0.0.0"
