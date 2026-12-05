"""Build the workbench, then build the wheel from a clean source distribution."""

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
WEB = ROOT / "omokage" / "webui"


def bun_executable() -> str:
    """bun on PATH, or where its installer puts it, which a fresh shell may not have on PATH."""
    found = shutil.which("bun")
    if found:
        return found
    home = Path.home() / ".bun" / "bin" / ("bun.exe" if os.name == "nt" else "bun")
    if home.is_file():
        return str(home)
    raise SystemExit(tr("Install Bun (https://bun.sh) to build the workbench."))


def main():
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--skip-web", action="store_true", help=tr("Use the existing workbench build."))
    args = parser.parse_args()
    if not args.skip_web:
        exe = bun_executable()
        subprocess.run([exe, "install", "--frozen-lockfile"], cwd=WEB, check=True)
        subprocess.run([exe, "run", "build"], cwd=WEB, check=True)
    if not (WEB / "dist" / "index.html").is_file():
        parser.error(tr("Missing workbench build. Run the wheels task without --skip-web."))
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for name in ("pyproject.toml", "README.md", "LICENSE"):
            shutil.copy2(ROOT / name, tree / name)
        for name in ("omokage", "licenses"):
            shutil.copytree(
                ROOT / name,
                tree / name,
                ignore=shutil.ignore_patterns("node_modules", "__pycache__", "*.pyc", "*.egg-info"),
            )
        subprocess.run(["uv", "build", "--python", sys.executable, "--out-dir", str(args.out.resolve())], cwd=tree, check=True)


if __name__ == "__main__":
    main()
