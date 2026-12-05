"""Supervise a single trainer, keeping only progress and heartbeats on its pipe."""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic

from omokage.core.i18n import tr


def run_worker(spec: dict, log: Path, stop: Event, progress: Callable) -> dict:
    env = os.environ | {"PYTHONPATH": os.pathsep.join(str(Path(p).resolve()) for p in sys.path)}
    with (
        log.open("ab") as output,
        subprocess.Popen(
            [sys.executable, "-m", "omokage.core.training.worker"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=output,
        ) as child,
    ):
        assert child.stdin and child.stdout
        pipe, stream = child.stdin, child.stdout
        messages: Queue[bytes] = Queue()

        def read() -> None:
            for line in stream:
                messages.put(line)
            messages.put(b"")

        reader = Thread(target=read, daemon=True)
        reader.start()
        try:
            pipe.write(json.dumps(spec).encode() + b"\n")
            pipe.flush()
            deadline = monotonic() + 120
            cancelling = False
            while monotonic() < deadline:
                if stop.is_set() and not cancelling:
                    cancelling = True
                    deadline = monotonic() + 2
                    if child.poll() is None:
                        try:
                            pipe.write(b"cancel\n")
                            pipe.flush()
                        except BrokenPipeError:
                            pass
                try:
                    line = messages.get(timeout=0.2)
                except Empty:
                    continue
                if not line:
                    if cancelling:
                        return {}
                    raise RuntimeError(tr("Training worker exited unexpectedly"))
                message = json.loads(line)
                kind = message.pop("type")
                if kind == "error":
                    raise RuntimeError(message["message"])
                if kind == "done":
                    return message
                if kind == "metric":
                    progress(**message)
                if not cancelling:
                    deadline = monotonic() + 60
            if cancelling:
                return {}
            raise RuntimeError(tr("Training worker heartbeat timed out"))
        finally:
            pipe.close()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.terminate()
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            reader.join()
