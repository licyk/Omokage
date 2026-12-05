import json
import os
import subprocess
import sys

import pytest
from typer.core import TyperGroup
from typer.main import get_command

from omokage.cli.app import get_app


def test_registered_commands():
    def tree(group):
        return {name: tree(command) if isinstance(command, TyperGroup) else None for name, command in group.commands.items()}

    root = dict.fromkeys(["agent", "api", "attention", "devices", "doctor", "readiness", "verify", "download", "inspect", "models", "remove", "runtime", "unload", "webui"])
    root["manage"] = {
        **dict.fromkeys(["download", "settings", "storage"]),
        "datasets": dict.fromkeys(["create", "import", "list", "prepare", "project", "report", "review", "upload"]),
        "experiments": dict.fromkeys(["create", "list", "methods", "metrics", "plan", "run"]),
        "jobs": dict.fromkeys(["cancel", "clear", "clear-log", "list", "log", "retry", "status"]),
    }
    assert tree(get_command(get_app())) == root


@pytest.mark.parametrize("level", range(4), ids=["root", "manage", "jobs", "list"])
def test_debug_and_data_dir_at_every_level(tmp_path, level):
    directory = tmp_path / "selected"
    args = ["manage", "jobs", "list"]
    args[level:level] = ["--debug", "--data-dir", str(directory)]
    args.insert(args.index("manage") + 1, "--local")
    result = subprocess.run(
        [sys.executable, "-m", "omokage", *args],
        env={**os.environ, "OMOKAGE_LOCALE": "en", "OMOKAGE_DATA_DIR": str(tmp_path / "default")},
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Running command:" in result.stderr and "manage jobs list" in result.stderr
    assert json.loads(result.stdout) == []
    assert (directory / "runs.sqlite3").is_file()
    assert not (tmp_path / "default").exists()
