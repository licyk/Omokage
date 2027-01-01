"""Run Omokage in an existing Python process with an OS-assigned port."""

import time
from collections.abc import Iterable
from pathlib import Path
from threading import Lock, Thread, current_thread
from typing import Self

import uvicorn

from omokage.api.app import create_app
from omokage.core.datasets.collections import CollectionGroup, Collections
from omokage.core.datasets.tracked import TrackedFolderGroup, TrackedFolders
from omokage.core.i18n import tr
from omokage.core.net.discovery import advertise
from omokage.core.net.ports import bind_first_free_port, is_loopback

__all__ = ["CollectionGroup", "OmokageServer", "TrackedFolderGroup"]


class OmokageServer:
    def __init__(
        self,
        data_dir: Path | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str | None = None,
        prefix: str = "",
        strict_port: bool = True,
        *,
        settings_path: Path | None = None,
        collection_views: bool = False,
        overrides: dict | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.data_dir = data_dir
        self.settings_path, self.overrides = settings_path, overrides
        self.token = token
        self.prefix = "/" + prefix.strip("/") if prefix.strip("/") else ""
        self.strict_port = strict_port
        self.hosts = {host, "127.0.0.1", "localhost", "::1"} if is_loopback(host) else set()
        self._lifecycle = Lock()
        self.thread: Thread | None = None
        self._failure: BaseException | None = None
        self.url = ""
        self.tracked_folders = TrackedFolders()
        self.collections = Collections() if collection_views else None

    def start(self, timeout: float = 15) -> Self:
        with self._lifecycle:
            if self.thread is None or not self.thread.is_alive():
                self._launch()
            elif self.server.should_exit:
                raise RuntimeError("Omokage server is stopping")
            thread, server = self.thread, self.server
            assert thread is not None

        deadline = time.monotonic() + timeout
        while thread.is_alive() and not server.should_exit:
            if server.started:
                return self
            if time.monotonic() >= deadline:
                server.should_exit = True
                self._join_worker(thread, time.monotonic() + 10)
                break
            time.sleep(0.01)
        with self._lifecycle:
            failure = self._failure if self.thread is thread else None
        raise RuntimeError(tr("Omokage server did not start")) from failure

    def _launch(self) -> None:
        self.app = create_app(
            self.data_dir,
            token=self.token,
            prefix=self.prefix,
            hosts=self.hosts,
            settings_path=self.settings_path,
            overrides=self.overrides,
            tracked_folders=self.tracked_folders,
            collections=self.collections,
        )
        settings = self.app.state.service.config.value
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, log_level="warning", timeout_graceful_shutdown=5, ssl_certfile=settings.ssl_certfile, ssl_keyfile=settings.ssl_keyfile)
        )
        scheme = "https" if settings.ssl_certfile else "http"
        self.socket = bind_first_free_port(self.host, self.port, strict=self.strict_port)
        address = f"[{self.host}]" if ":" in self.host else self.host
        self.url = f"{scheme}://{address}:{self.socket.getsockname()[1]}{self.prefix}"
        self._failure = None
        self.thread = Thread(target=self._serve, daemon=True)
        try:
            self.thread.start()
        except BaseException:
            self.socket.close()
            self.thread = None
            raise

    def _serve(self) -> None:
        try:
            with advertise(self.data_dir, self.url):
                self.server.run(sockets=[self.socket])
        except BaseException as error:
            if self.server.started:
                raise
            self._failure = error
        finally:
            self.socket.close()

    def replace_tracked_folders(self, groups: Iterable[TrackedFolderGroup]) -> None:
        """Publish the complete current set, before or during a server's lifetime."""
        self.tracked_folders.replace(groups)

    def replace_collections(self, groups: Iterable[CollectionGroup]) -> None:
        if self.collections is None:
            raise ValueError("Collection views are not enabled")
        self.collections.replace(groups)

    def pause_collections(self) -> None:
        if self.collections is not None:
            self.collections.pause()

    def issue_collection_view(self, key: str, identity: str) -> str:
        if self.collections is None:
            raise ValueError("Collection views are not enabled")
        return self.collections.issue(key, identity)

    def allow_host(self, host: str) -> None:
        self.hosts.add(host)

    def stop(self, timeout: float = 10) -> None:
        """Request shutdown. A timed-out worker stays owned until a later stop can reap it."""
        deadline = time.monotonic() + timeout
        if not self._lifecycle.acquire(timeout=max(0, timeout)):
            raise TimeoutError("Omokage server is still starting")
        try:
            if self.collections is not None:
                self.collections.replace(())
            thread = self.thread
            if thread is None:
                return
            self.server.should_exit = True
        finally:
            self._lifecycle.release()
        self._join_worker(thread, deadline)

    def _join_worker(self, thread: Thread, deadline: float) -> None:
        if thread is current_thread():
            return
        thread.join(max(0, deadline - time.monotonic()))
        if thread.is_alive():
            raise TimeoutError("Omokage server did not stop in time")
        # A concurrent start may already be replacing this dead worker.
        if self._lifecycle.acquire(timeout=max(0, deadline - time.monotonic())):
            try:
                if self.thread is thread:
                    self.thread = None
            finally:
                self._lifecycle.release()

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *_: object) -> None:
        self.stop()
