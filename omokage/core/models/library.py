"""Content manifests and operations performed at model installation boundaries."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from functools import cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from omokage.core.i18n import tr
from omokage.core.models.catalog import Model, manifest


@cache
def checksums(model_id: str) -> dict[str, dict]:
    path = Path(__file__).with_name("manifests") / f"{model_id}.json"
    if not path.is_file():
        from omokage.core.models.catalog import library_root

        if model_id.startswith("user-"):
            file = library_root() / ".user-models" / (model_id + ".json")
            return json.loads(file.read_text())["files"] if file.is_file() else {}
        from omokage.core.models.plugins import descriptor

        model = manifest()[0].get(model_id)
        return descriptor(model.parameters).get("manifests", {}).get(model_id, {}) if model else {}
    return {row["path"]: row for row in json.loads(path.read_text("utf-8"))["files"]}


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify(model: Model, folder: Path) -> dict:
    expected = checksums(model.id)
    issues = {}
    for name in model.files:
        path = folder / name
        row = expected.get(name)
        if not path.is_file():
            issues[name] = "missing"
        elif not row:
            issues[name] = "no pinned checksum"
        elif path.stat().st_size != row["size"] or digest(path) != row["sha256"]:
            issues[name] = "checksum mismatch"
    return {"model": model.id, "revision": model.revision, "ok": not issues, "issues": issues}


def identify(folder: Path) -> list[str]:
    matches = []
    for model in manifest()[0].values():
        files = checksums(model.id)
        if files and all((folder / name).is_file() and (folder / name).stat().st_size == row["size"] for name, row in files.items()) and verify(model, folder)["ok"]:
            matches.append(model.id)
    return matches


def asset_root(model: Model) -> Path:
    folder = model.directory()
    return (folder.parent if os.getenv("OMOKAGE_MODEL_DIR") else folder.parent.parent) / ".assets"


def link_file(source: Path, dest: Path) -> None:
    try:
        os.link(source, dest)
    except FileExistsError:
        return
    except OSError:
        copy_file(source, dest)


def copy_file(source: Path, dest: Path) -> None:
    with NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, out)
        except BaseException:
            out.close()
            temp.unlink()
            raise
    temp.replace(dest)


def import_files(model: Model, folder: Path) -> dict:
    from omokage.core.models.downloads import install_lock

    report = verify(model, folder)
    if not report["ok"]:
        raise ValueError(str(report["issues"]))
    with install_lock(model):
        files = checksums(model.id)
        for name, row in files.items():
            dest = model.directory() / name
            if dest.exists() and digest(dest) != row["sha256"]:
                raise ValueError(tr("Conflicting installed file: {name}", name=name))
        from omokage.core.jobs.scheduler import task_stop

        stop = task_stop.get()
        for name, row in files.items():
            if stop and stop.is_set():
                raise InterruptedError(tr("Import cancelled"))
            asset = asset_root(model) / row["sha256"]
            asset.parent.mkdir(parents=True, exist_ok=True)
            if not asset.is_file() or digest(asset) != row["sha256"]:
                # Imported user files may be edited after the import.
                copy_file(folder / name, asset)
            dest = model.directory() / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            link_file(asset, dest)
    return report
