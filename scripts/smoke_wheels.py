"""Exercise the installed wheel outside the checkout in a clean environment."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--dist", type=Path, default=ROOT / "dist")
    source.add_argument("--wheel", type=Path)
    parser.add_argument("--python", default="3.11", help=tr("Which Python the new environment runs on"))
    args = parser.parse_args()
    wheels = [args.wheel] if args.wheel else sorted(args.dist.glob("omokage-*.whl"))
    if len(wheels) != 1 or not wheels[0].is_file():
        parser.error(tr("Expected one Omokage wheel. Run the wheels task or select a file with --wheel."))
    wheel = wheels[0].resolve()
    with TemporaryDirectory() as folder:
        root = Path(folder)
        venv = root / "venv"
        interpreter = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run(["uv", "venv", "--python", args.python, venv], cwd=root, check=True)
        subprocess.run(["uv", "pip", "install", "--python", interpreter, f"omokage[onnx-blocks] @ {wheel.as_uri()}", "pytest"], cwd=root, check=True)
        for test in ("conftest.py", "wheel/test_installed.py"):
            shutil.copy2(ROOT / "tests" / test, root)
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        return subprocess.call([interpreter, "-I", "-m", "pytest", "-q", "-o", "markers=wheel: installed wheel", "test_installed.py"], cwd=root, env=env)


if __name__ == "__main__":
    sys.exit(main())
