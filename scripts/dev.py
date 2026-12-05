"""Omokage developer tasks. Run ``python scripts/dev.py`` to list them."""

import argparse
import inspect
import os
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from types import FrameType
from typing import Any

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "omokage" / "webui"
SITE = ROOT / "site"
DEFAULT_API_PORT = 7870
DEFAULT_WEB_PORT = 5173

# A task takes the options left on the command line, which most ignore.
TASKS: dict[str, Callable[[list[str]], int]] = {}
HELP: dict[str, str] = {}


def task(name: str, help_text: str) -> Callable[[Callable[..., int]], Callable[..., int]]:
    def register(fn: Callable[..., int]) -> Callable[..., int]:
        takes_options = bool(inspect.signature(fn).parameters)

        def call(options: list[str]) -> int:
            if takes_options:
                return fn(options)
            if options:
                print(tr("{name} takes no options, but got: {options}", name=name, options=" ".join(options)), file=sys.stderr)
                return 2
            return fn()

        TASKS[name] = call
        HELP[name] = help_text
        return fn

    return register


def run(command: Sequence[str], cwd: Path = ROOT, env: dict[str, str] | None = None) -> int:
    """Run one command, echoing it first. Returns its exit status."""
    print(f"\033[36m$ {' '.join(str(c) for c in command)}\033[0m", file=sys.stderr, flush=True)
    return subprocess.call(command, cwd=cwd, env={**os.environ, **(env or {})})


def python(*args: str, env: dict[str, str] | None = None) -> int:
    """Run a module with the interpreter running this script, not whatever is on PATH."""
    return run([sys.executable, *args], env=env)


def first_failure(*results: int) -> int:
    return next((r for r in results if r != 0), 0)


def bun_executable() -> str | None:
    """bun on PATH, or where its installer puts it (~/.bun/bin), which a fresh shell may not have on PATH."""
    found = shutil.which("bun")
    if found:
        return found
    home = Path.home() / ".bun" / "bin" / ("bun.exe" if os.name == "nt" else "bun")
    return str(home) if home.is_file() else None


def bun(*args: str, cwd: Path = WEB) -> int:
    """Run bun in the web UI folder (or ``cwd``). Missing bun is a clear error, not a traceback."""
    exe = bun_executable()
    if exe is None:
        print(tr("bun is needed for the web UI and site tasks. Install it from https://bun.sh, or skip them."), file=sys.stderr)
        return 127
    return run([exe, *args], cwd=cwd)


COLOURS = ["\033[35m", "\033[36m"]


def run_parallel(processes: list[tuple[str, Sequence[str], Path, dict[str, str]]]) -> int:
    """Run several long-lived commands together, tagging each line with the name of its process.

    They stop together: when one exits, the others are stopped too, and Ctrl+C stops all of them.
    Returns the exit status of the first one that failed.
    """
    started: list[tuple[str, subprocess.Popen[bytes]]] = []
    readers: list[threading.Thread] = []
    lock = threading.Lock()
    stop = threading.Event()
    # Handle the signals here rather than relying on KeyboardInterrupt: a process started in the
    # background inherits SIGINT ignored, and a plain SIGTERM would otherwise orphan the children.
    previous: dict[int, Callable[[int, FrameType | None], Any] | int | None] = {}

    def on_signal(signum: int, _frame: object) -> None:
        print(f"\n\033[33m{tr('Stopping ({signal}).', signal=signal.Signals(signum).name)}\033[0m", file=sys.stderr)
        stop.set()

    def pump(name: str, colour: str, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            with lock:
                print(f"{colour}{name:>3}\033[0m │ {line}", flush=True)

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, on_signal)
        for i, (name, command, cwd, env) in enumerate(processes):
            print(f"\033[36m$ {' '.join(str(c) for c in command)}\033[0m", file=sys.stderr, flush=True)
            proc = subprocess.Popen(
                [str(c) for c in command],
                cwd=cwd,
                env={**os.environ, **env},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                # Its own process group, so Ctrl+C in this terminal is delivered by us, once.
                start_new_session=os.name != "nt",
            )
            started.append((name, proc))
            reader = threading.Thread(target=pump, args=(name, COLOURS[i % len(COLOURS)], proc), daemon=True)
            reader.start()
            readers.append(reader)

        while not stop.is_set():
            for name, proc in started:
                status = proc.poll()
                if status is not None:
                    print(f"\n\033[33m{tr('{name} exited with status {status}; stopping the rest.', name=name, status=status)}\033[0m", file=sys.stderr)
                    return status if status >= 0 else 128 - status
            stop.wait(0.2)
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        _stop_all(started)
        for reader in readers:
            reader.join(timeout=2)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _stop_all(started: list[tuple[str, subprocess.Popen[bytes]]]) -> None:
    for _, proc in started:
        if os.name == "nt":
            if proc.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
    for _, proc in started:
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                proc.kill()
            else:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


@task("lint", "ruff check and ruff format --check")
def lint() -> int:
    return first_failure(python("-m", "ruff", "check", "."), python("-m", "ruff", "format", "--check", "."))


@task("format", "ruff format and the safe ruff fixes")
def format_code() -> int:
    return first_failure(python("-m", "ruff", "check", "--fix", "."), python("-m", "ruff", "format", "."))


@task("typecheck-py", "ty over Omokage, tests and scripts (extra options are passed on)")
def typecheck_py(options: list[str]) -> int:
    return python("-m", "ty", "check", "--python", sys.executable, *options)


@task("test-py", "pytest (extra options are passed on)")
def test_py(options: list[str]) -> int:
    return python("-m", "pytest", *options)


@task("test-e2e", "Exercise the built workbench in headless Chromium")
def test_e2e(options: list[str]) -> int:
    return python("-m", "pytest", "tests/e2e", "-m", "e2e", *options, env={"CUDA_VISIBLE_DEVICES": ""})


@task("test-engines", "Exercise installed models: test-engines [model or family ...] [-- pytest options]")
def test_engines(options: list[str]) -> int:
    split = options.index("--") if "--" in options else len(options)
    return python("-m", "pytest", "tests/engines", "-m", "engine", "-v", *options[split + 1 :], env={"OMOKAGE_TEST_MODELS": " ".join(options[:split])})


@task("wheels", "Build the source distribution and wheel with the workbench (accepts --skip-web and --out DIR)")
def wheels(options: list[str]) -> int:
    return python("scripts/build_wheels.py", *options)


@task("smoke", "Exercise an installed wheel in a clean environment (accepts --dist DIR or --wheel FILE)")
def smoke(options: list[str]) -> int:
    return python("scripts/smoke_wheels.py", *options)


@task("model-manifests", "Export model file sizes and SHA-256 (accepts model IDs, --local and --out DIR)")
def model_manifests(options: list[str]) -> int:
    return python("scripts/model_manifests.py", *options)


@task("debug", "Run the CLI under pdb, e.g. debug inspect image.png --device cpu")
def debug(options: list[str]) -> int:
    return python("-m", "pdb", "-m", "omokage", *options)


# -- Web UI ------------------------------------------------------------------


@task("web-install", "Install the web UI dependencies")
def web_install() -> int:
    return bun("install", "--frozen-lockfile")


@task("web", "Build the web UI into omokage/webui/dist")
def web_build() -> int:
    return bun("run", "build")


@task("web-dev", "Serve only the web UI (expects an API server already running)")
def web_dev() -> int:
    return serve_frontend("web", WEB, "--host", "127.0.0.1", "--port", str(DEFAULT_WEB_PORT), "--strictPort")


def serve_frontend(name: str, cwd: Path, *options: str) -> int:
    return run_parallel([(name, [bun_executable() or "bun", "run", "dev", *options], cwd, {})])


def serve(options: list[str], *, with_web: bool) -> int:
    parser = argparse.ArgumentParser(prog=f"python scripts/dev.py {'dev' if with_web else 'api-dev'}")
    parser.add_argument("--api-port", type=int, default=DEFAULT_API_PORT)
    if with_web:
        parser.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT)
    parser.add_argument("--data-dir", type=Path, help=tr("Use a separate directory for runs and model settings."))
    parser.add_argument("--log-level", default="info", choices=["critical", "error", "warning", "info", "debug", "trace"])
    args = parser.parse_args(options)
    api_url = f"http://127.0.0.1:{args.api_port}"
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "omokage.api.app:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(args.api_port),
        "--log-level",
        args.log_level,
        "--reload",
    ]
    # Keep the Python reloader out of the workbench dependency tree. Vite watches it separately.
    for package in ("api", "cli", "core", "engines", "runtime"):
        command.extend(["--reload-dir", str(ROOT / "omokage" / package)])
    env = {"PYTHONUNBUFFERED": "1"}
    if args.data_dir:
        env["OMOKAGE_DATA_DIR"] = str(args.data_dir.resolve())
    processes = [("api", command, ROOT, env)]
    if with_web:
        exe = bun_executable()
        if exe is None or not (WEB / "node_modules").is_dir():
            print(tr("Install Bun and run python scripts/dev.py web-install first."), file=sys.stderr)
            return 1
        processes.append(("web", [exe, "run", "dev", "--host", "127.0.0.1", "--port", str(args.web_port), "--strictPort"], WEB, {"OMOKAGE_BACKEND": api_url}))
        print(f"{tr('Web UI')}  http://127.0.0.1:{args.web_port}", file=sys.stderr)
    print(f"API     {api_url}", file=sys.stderr)
    return run_parallel(processes)


@task("dev", "Run the reloadable API and Vite workbench together (Ctrl+C stops both)")
def dev(options: list[str]) -> int:
    return serve(options, with_web=True)


@task("api-dev", "Run the reloadable API alone (accepts --api-port, --data-dir, --log-level)")
def api_dev(options: list[str]) -> int:
    return serve(options, with_web=False)


@task("test-web", "Run the web UI tests and type-check")
def test_web() -> int:
    return first_failure(bun("run", "test"), bun("run", "typecheck"))


# -- The documentation site --------------------------------------------------


@task("site-install", "Install the documentation site's dependencies")
def site_install() -> int:
    return bun("install", "--frozen-lockfile", cwd=SITE)


@task("site-dev", "Serve the documentation site with hot reload (http://127.0.0.1:3000)")
def site_dev() -> int:
    return serve_frontend("site", SITE)


@task("site", "Build the documentation site into site/.output/public")
def site_build() -> int:
    return bun("run", "build", cwd=SITE)


@task("test-site", "Run the documentation site's tests and type-check")
def test_site() -> int:
    return first_failure(bun("run", "test", cwd=SITE), bun("run", "check", cwd=SITE))


# -- The OpenAPI contract ----------------------------------------------------


@task("openapi", "Print the OpenAPI schema as JSON")
def openapi() -> int:
    return python("scripts/generate_openapi.py", "--print")


@task("typegen", "Regenerate the workbench API types")
def typegen() -> int:
    return python("scripts/generate_openapi.py")


@task("typegen-check", "Check that the workbench types match the current API schema")
def typegen_check() -> int:
    return python("scripts/generate_openapi.py", "--check")


@task("check", "Run lint, Python and TypeScript checks, unit tests, site tests and API type freshness")
def check() -> int:
    return first_failure(lint(), typecheck_py([]), test_py([]), test_web(), test_site(), typegen_check())


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        width = max(len(n) for n in TASKS)
        print(tr(__doc__ or ""))
        for name, text in HELP.items():
            print(f"  {name:<{width}}  {tr(text)}")
        return 0
    name, options = argv[0], argv[1:]
    if name not in TASKS:
        print(tr("Unknown task: {name}. Run without arguments to list the tasks.", name=name), file=sys.stderr)
        return 2
    try:
        return TASKS[name](options)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
