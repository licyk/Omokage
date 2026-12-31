"""Run Omokage in an existing Python process with an OS-assigned port."""

import time
from collections.abc import Iterable
from pathlib import Path
from threading import Thread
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
        self.thread: Thread | None = None
        self.url = ""
        self.tracked_folders = TrackedFolders()
        self.collections = Collections() if collection_views else None

    def start(self, timeout: float = 15) -> Self:
        if self.thread and self.thread.is_alive():
            return self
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
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning", ssl_certfile=settings.ssl_certfile, ssl_keyfile=settings.ssl_keyfile))
        scheme = "https" if settings.ssl_certfile else "http"
        self.socket = bind_first_free_port(self.host, self.port, strict=self.strict_port)
        address = f"[{self.host}]" if ":" in self.host else self.host
        self.url = f"{scheme}://{address}:{self.socket.getsockname()[1]}{self.prefix}"
        self.thread = Thread(target=self._serve, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + timeout
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() >= deadline:
                self.stop()
                raise RuntimeError(tr("Omokage server did not start"))
            time.sleep(0.01)
        return self

    def _serve(self) -> None:
        with advertise(self.data_dir, self.url):
            self.server.run(sockets=[self.socket])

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

    def stop(self) -> None:
        if self.collections is not None:
            self.collections.replace(())
        if self.thread:
            self.server.should_exit = True
            self.thread.join()
            self.socket.close()
            self.thread = None

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *_: object) -> None:
        self.stop()
