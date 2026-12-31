import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from omokage.core.i18n import tr
from omokage.core.record import Record

router = APIRouter(prefix="/api/v1")


def _available_folder(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        # A registered network drive or tracked directory may no longer be reachable.
        return False


def _starts() -> list[Path]:
    """Where a listing opens when it is given no path: the drives of this machine, or its home.

    A caller that names a folder gets that folder, so these are a convenience, not a boundary. On a
    Windows host every drive is offered, because that is what an operator sees in the file manager;
    elsewhere the home folder is, since ``/`` alone is rarely what one wants.
    """
    home = Path.home()
    if os.name == "nt":
        # The drive mask is immediate. Probing a disconnected mapped drive can block
        # the root listing for many seconds; check an individual drive only when opened.
        return [Path(mount) for mount in _windows_drives()] or [home]
    return [home]


def _windows_drives() -> list[str]:
    """The drive roots the system reports, asked of Windows rather than probed one letter at a time.

    ``Path("A:\\\\").exists()`` waits on a drive that is not there; the bitmask comes back at once.
    """
    import ctypes
    import sys

    # `windll` exists on Windows only, so the platform check narrows it for the type checker as well.
    if sys.platform != "win32":
        return []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [f"{letter}:\\" for index, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ") if mask & (1 << index)]


def _parent_of(directory: Path) -> str:
    """The folder above this one, or nothing at the top of what the host shows (a drive's root)."""
    parent = directory.parent
    return "" if parent == directory else str(parent)


def _folder(path: str) -> Path:
    """A folder named by the caller, as it is: no root it has to sit under."""
    try:
        folder = Path(path).expanduser().resolve()
        if folder.is_dir():
            return folder
    except OSError as exc:
        raise HTTPException(400, str(exc)) from exc
    raise HTTPException(404, tr("No such folder: {path}", path=path))


@router.post("/storage/check")
def check_storage(request: Request, old: str = "", new: str = "", fix: bool = False, prune: bool = False) -> dict:
    from omokage.core.datasets.storage import reconcile

    roots = [Path(p) for p in request.app.state.service.config.value.storage_roots]
    if new:
        roots.append(Path(new))
    return reconcile(request.app.state.datasets, roots, Path(old) if old else None, Path(new) if new else None, fix=fix, prune=prune)


class TrackedFolderGroupView(Record):
    id: str
    label: str
    paths: list[str]


@router.get("/storage/tracked")
def tracked(request: Request, group: str | None = None) -> list[TrackedFolderGroupView]:
    """The current tracked folders, optionally for exactly one opaque group ID.

    A directory that has not been made yet is omitted until it exists; an
    unknown group returns no groups, not the global list.
    """
    return [
        TrackedFolderGroupView(id=item.id, label=item.label, paths=[str(path) for path in item.paths if _available_folder(path)])
        for item in request.app.state.tracked_folders.snapshot(group)
    ]


@router.get("/storage/browse")
def browse(path: str = "", files: bool = False) -> dict:
    if not path:
        starts = _starts()
        return {"path": "", "parent": "", "entries": [{"path": str(start), "name": str(start), "directory": True} for start in starts]}
    directory = _folder(path)
    try:
        entries = []
        for entry in directory.iterdir():
            if entry.name.startswith("."):
                continue
            folder = entry.is_dir()
            if folder or files and entry.is_file():
                entries.append({"name": entry.name, "path": str(entry), "directory": folder})
        entries.sort(key=lambda e: (not e["directory"], str(e["name"]).casefold()))
    except OSError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"path": str(directory), "parent": _parent_of(directory), "entries": entries}


@router.get("/storage/folder")
def folder(path: str, request: Request, deep: bool = False) -> dict:
    """The images of a folder on the server.

    ``deep`` walks the folders under it as well; without it only the folder's own images are
    listed, which is what an operator expects of a folder they picked by name.

    Each row keeps the path the run is given, so what is previewed, what is interrogated and the
    caption written beside it all name the same file.
    """
    directory = _folder(path)
    from omokage.api.routers.runs import IMAGE_SUFFIXES

    found = directory.rglob("*") if deep else directory.iterdir()
    images = [
        {"name": str(p.relative_to(directory)), "path": str(p), "size": p.stat().st_size, "caption": p.with_suffix(".txt").is_file()}
        for p in sorted(found)
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES and not any(part.startswith(".") for part in p.relative_to(directory).parts)
    ]
    return {"path": str(directory), "images": images}


@router.get("/storage/image")
def image(path: str) -> FileResponse:
    """One image of a browsable folder, as its preview shows it."""
    file = Path(path).expanduser().resolve()
    if not file.is_file():
        raise HTTPException(404, tr("No such file: {path}", path=path))
    return FileResponse(file)
