"""Install the files of one pinned model profile, with progress shared by API and inference."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from shutil import rmtree
from threading import Event, Lock
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError as UrlError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4

from filelock import FileLock, Timeout
from httpx import HTTPError
from huggingface_hub import hf_hub_download, try_to_load_from_cache
from huggingface_hub.utils import tqdm

from omokage.core.events import DownloadFinished, DownloadQueued, ModelRemoved
from omokage.core.i18n import tr
from omokage.core.jobs.scheduler import Scheduler, current_reporter
from omokage.core.models.catalog import Model, manifest
from omokage.core.models.library import asset_root, checksums, digest, link_file
from omokage.core.settings.service import Configuration

if TYPE_CHECKING:
    from omokage.runtime.manager import ModelManager


@dataclass
class Progress:
    model: str
    total: int
    status: str = "queued"
    completed: int = 0
    file: str = ""
    file_bytes: int = 0
    file_total: int | None = None
    error: str = ""
    job_id: str = ""

    def __post_init__(self) -> None:
        self.stop: Event | None = None

    def check_cancel(self) -> None:
        if self.stop and self.stop.is_set():
            raise InterruptedError(tr("Download cancelled"))


def install_lock(model: Model) -> FileLock:
    root = model.directory()
    locks = root.parent / ".omokage-locks"
    locks.mkdir(exist_ok=True, parents=True)
    return FileLock(locks / (model.id + ".lock"))


def install(model: Model, progress: Progress, sources: tuple[str, ...] = ("huggingface",)) -> Path:
    root = model.directory()
    try:
        if not all((root / name).is_file() for name in model.files):
            with install_lock(model):
                progress.status = "downloading"
                download_files(model, root, progress, sources)
        progress.completed = progress.total
        progress.status = "ready"
        return root
    except Exception as exc:
        progress.status, progress.error = "failed", str(exc)
        raise


def download_files(model: Model, root: Path, progress: Progress, sources: tuple[str, ...]) -> None:
    class Transfer(tqdm):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **{**kwargs, "disable": False})
            progress.file_total = self.total
            progress.file_bytes = self.n
            if report := current_reporter():
                report.report(label=progress.file or None)

        def display(self, *args: Any, **kwargs: Any) -> None:
            pass

        def update(self, n: int = 1) -> bool | None:
            changed = super().update(n)
            progress.file_bytes = self.n
            progress.check_cancel()
            if report := current_reporter():
                report.transferred(self.n, self.total)
            return changed

    for name in model.files:
        progress.check_cancel()
        dest = root / name
        progress.file, progress.file_bytes, progress.file_total = name, 0, None
        if report := current_reporter():
            report.report(value=progress.completed / progress.total if progress.total else None, label=name)
        if not dest.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            row = checksums(model.id).get(name)
            asset = asset_root(model) / row["sha256"] if row else None
            if asset and asset.is_file() and digest(asset) != asset.name:
                asset.unlink()
            if asset and asset.is_file():
                link_file(asset, dest)
            elif model.external and name in model.external:
                url, expected = model.external[name]
                source = dest.with_suffix(dest.suffix + ".partial")
                transfer(url, source, progress)
                if digest(source) != expected:
                    source.unlink()
                    raise ValueError(tr("Checksum mismatch for {name}", name=name))
                if asset:
                    asset.parent.mkdir(parents=True, exist_ok=True)
                    link_file(source, asset)
                source.replace(dest)
            else:
                cached = try_to_load_from_cache(model.repo, name, revision=model.revision)
                local = Path(cached).resolve() if isinstance(cached, str) else None
                source = local if local and (not row or digest(local) == row["sha256"]) else None
                temp = dest.with_suffix(dest.suffix + ".partial")
                failure = None
                for origin in sources:
                    if source:
                        break
                    try:
                        if origin == "huggingface":
                            candidate = Path(hf_hub_download(model.repo, name, revision=model.revision, tqdm_class=Transfer, force_download=local is not None)).resolve()
                        else:
                            base = {"hf-mirror": "https://hf-mirror.com", "modelscope": "https://modelscope.cn/models"}.get(origin, origin).rstrip("/")
                            transfer(f"{base}/{model.repo}/resolve/{model.revision}/{quote(name)}", temp, progress)
                            candidate = temp
                        if row and digest(candidate) != row["sha256"]:
                            if candidate == temp:
                                temp.unlink()
                            raise ValueError(tr("Checksum mismatch for {name}", name=name))
                        source = candidate
                    except (OSError, ValueError, HTTPError) as exc:
                        failure = exc
                if not source:
                    raise RuntimeError(tr("Download failed for {name}: {failure}", name=name, failure=failure))
                if asset:
                    asset.parent.mkdir(parents=True, exist_ok=True)
                    link_file(source, asset)
                    link_file(asset, dest)
                else:
                    link_file(source, dest)
                if source == temp:
                    temp.unlink()
        progress.completed += 1
        if report := current_reporter():
            report.report(value=progress.completed / progress.total if progress.total else None, label=name)


def transfer(url: str, path: Path, progress: Progress) -> None:
    offset = path.stat().st_size if path.exists() else 0
    try:
        response = urlopen(Request(url, headers={"Range": f"bytes={offset}-"} if offset else {}), timeout=60)
    except UrlError as exc:
        if exc.code != 416 or not offset:
            raise
        response = urlopen(url, timeout=60)
    with response as src:
        resumed = offset if src.status == 206 else 0
        progress.file_bytes = resumed
        size = src.headers.get("Content-Length")
        progress.file_total = resumed + int(size) if size else None
        report = current_reporter()
        if report:
            # Forced: the first bytes of a download are what makes the task card appear at once.
            report.report(label=progress.file or None, force=True)
        with path.open("ab" if resumed else "wb") as out:
            while chunk := src.read(2**20):
                progress.check_cancel()
                out.write(chunk)
                progress.file_bytes += len(chunk)
                if report:
                    report.transferred(progress.file_bytes, progress.file_total)
        if report:
            # Forced: a file that finished inside one tick still reports its final size.
            report.transferred(progress.file_bytes, progress.file_total, force=True)


class Downloads:
    def __init__(self, config: Configuration | None = None) -> None:
        self.config = config
        self.scheduler: Scheduler | None = None
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="model-download")
        self.lock = Lock()
        self.jobs: dict[str, tuple[Progress, Future[Path]]] = {}

    def start(self, model: Model) -> tuple[Progress, Future[Path]]:
        from omokage.core.models.plugins import enabled

        if self.config:
            enabled(model.parameters, self.config.value.engines.get(model.parameters, {}), model.template or model.id)
        with self.lock:
            previous = self.jobs.get(model.id)
            if previous and not previous[1].done():
                return previous
            progress = Progress(model.id, len(model.files))
            config = self.config
            work = partial(install, model, progress, tuple(config.value.download_sources) if config else ("huggingface",))
            if self.scheduler:
                progress.job_id = uuid4().hex
                stop = Event()
                progress.stop = stop
                future = self.scheduler.submit(progress.job_id, "download", model.id, {"io": 1}, 0, stop, work)
            else:
                progress.job_id = uuid4().hex
                future = self.pool.submit(copy_context().run, work)
            # Announced once the id is known, so a client that hears of the download can ask for it.
            if config:
                config.events.publish(DownloadQueued(model=model.id, job_id=progress.job_id))
            job = progress, future
            if config:
                job[1].add_done_callback(lambda _: config.events.publish(DownloadFinished(**asdict(progress))))
            self.jobs[model.id] = job
            return job

    def acquire(self, model: Model) -> Path:
        root = model.directory()
        if all((root / name).is_file() for name in model.files):
            return root
        return self.start(model)[1].result()

    def status(self) -> list[dict[str, Any]]:
        with self.lock:
            return [asdict(p) for p, _ in self.jobs.values()]

    def remove(self, model: Model, manager: ModelManager) -> int:
        with self.lock:
            job = self.jobs.get(model.id)
            if job and not job[1].done():
                raise ValueError(tr("Download is in progress"))
            try:
                with install_lock(model).acquire(timeout=0):
                    manager.unload(model.id)
                    removed = remove_files(model)
                    if model.id.startswith("user-"):
                        from omokage.core.models.catalog import library_root, load_catalog

                        (library_root() / ".user-models" / (model.id + ".json")).unlink(missing_ok=True)
                        load_catalog.cache_clear()
                        checksums.cache_clear()
                        if model.directory().is_dir() and not any(model.directory().iterdir()):
                            model.directory().rmdir()
                    self.jobs.pop(model.id, None)
                    if self.config:
                        self.config.events.publish(ModelRemoved(model=model.id))
                    return removed
            except Timeout as exc:
                raise ValueError(tr("Download is in progress")) from exc


def remove_files(model: Model) -> int:
    root = model.directory()
    if root.is_dir() and not root.is_symlink() and any(m.id != model.id and m.directory().resolve() == root.resolve() for m in manifest()[0].values()):
        raise ValueError(tr("Another model profile shares this directory. Remove its directory alias first."))
    if root.is_symlink():
        root.unlink()
        return 1
    staging = root / ".omokage-download"
    if staging.is_symlink():
        staging.unlink()
    elif staging.is_dir():
        rmtree(staging)
    removed = 0
    for name in model.files:
        path = root / name
        if not path.parent.resolve().is_relative_to(root.resolve()):
            raise ValueError(tr("Shared directory for {name}", name=name))
        for owned in (path, path.with_suffix(path.suffix + ".partial")):
            if owned.exists() or owned.is_symlink():
                owned.unlink()
                removed += 1
    return removed
