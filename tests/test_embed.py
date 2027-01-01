import threading
import time

import pytest
import uvicorn

from omokage.core.net.ports import bind_first_free_port
from omokage.embed import OmokageServer


def test_repeated_stop_releases_port(tmp_path):
    host = OmokageServer(tmp_path)
    for _ in range(3):
        assert host.start().start() is host
        host.port = host.socket.getsockname()[1]
        host.stop()
        host.stop()
        assert host.thread is None
        with bind_first_free_port(host.host, host.port, strict=True):
            pass


def test_stalled_shutdown_keeps_worker_until_retry(tmp_path, monkeypatch):
    release = threading.Event()
    entered = threading.Event()
    run = uvicorn.Server.run

    def stall(self, *args, **kwargs):
        run(self, *args, **kwargs)
        entered.set()
        release.wait(5)

    monkeypatch.setattr(uvicorn.Server, "run", stall)
    host = OmokageServer(tmp_path).start()
    port = host.socket.getsockname()[1]
    try:
        host.server.should_exit = True
        assert entered.wait(3)
        before = time.monotonic()
        with pytest.raises(TimeoutError):
            host.stop(timeout=0.05)
        assert time.monotonic() - before < 1
        assert host.thread is not None and host.thread.is_alive()
        with pytest.raises(RuntimeError):
            host.start()
        with bind_first_free_port(host.host, port, strict=True):
            pass
    finally:
        release.set()
        host.stop()
    assert host.thread is None


def test_stop_from_server_thread(tmp_path, monkeypatch):
    host = OmokageServer(tmp_path)
    signal = threading.Event()
    stopped = threading.Event()

    async def loop(self):
        if signal.wait(3):
            host.stop()
            stopped.set()

    monkeypatch.setattr(uvicorn.Server, "main_loop", loop)
    host.start()
    signal.set()
    try:
        assert stopped.wait(2)
    finally:
        host.stop()
    assert host.socket.fileno() == -1


def test_worker_failure_releases_listener(tmp_path, monkeypatch):
    host = OmokageServer(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("startup failed")

    monkeypatch.setattr(uvicorn.Server, "run", fail)
    with pytest.raises(RuntimeError) as error:
        host.start()
    assert isinstance(error.value.__cause__, OSError)
    assert host.socket.fileno() == -1
    host.stop()


def test_stop_during_startup(tmp_path, monkeypatch):
    entered = threading.Event()
    host = OmokageServer(tmp_path)
    errors = []

    def delayed(server, **kwargs):
        entered.set()
        deadline = time.monotonic() + 3
        while not server.should_exit and time.monotonic() < deadline:
            time.sleep(0.01)

    def start():
        try:
            host.start()
        except RuntimeError as error:
            errors.append(error)

    monkeypatch.setattr(uvicorn.Server, "run", delayed)
    starter = threading.Thread(target=start)
    starter.start()
    assert entered.wait(3)
    host.stop()
    starter.join(3)
    assert not starter.is_alive()
    assert len(errors) == 1
    assert host.socket.fileno() == -1


def test_start_timeout_reaps_exact_worker(tmp_path, monkeypatch):
    host = OmokageServer(tmp_path)

    def wait_for_stop(server, **kwargs):
        deadline = time.monotonic() + 2
        while not server.should_exit and time.monotonic() < deadline:
            time.sleep(0.01)

    monkeypatch.setattr(uvicorn.Server, "run", wait_for_stop)
    with pytest.raises(RuntimeError):
        host.start(timeout=0)
    assert host.thread is None
    assert host.socket.fileno() == -1
