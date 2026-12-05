"""Install a derived checkpoint into the same library as the built-in profiles."""

import hashlib
import json
import re
import shutil
import tarfile
import zipfile
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from filelock import FileLock

from omokage.core.i18n import tr
from omokage.core.models.catalog import Model, library_root, load_catalog, manifest
from omokage.core.models.library import checksums, digest


def templates(folder: Path) -> list[str]:
    config = folder / "config.json"
    kind = json.loads(config.read_text()).get("model_type") if config.exists() else None
    families = {"blip": "blip", "git": "git", "blip-2": "blip2", "llava_onevision": "llava-onevision", "qwen2_5_vl": "qwen2.5-vl", "qwen3_vl": "qwen3-vl", "smolvlm": "smolvlm2"}
    return [
        m.id
        for m in manifest()[0].values()
        if not m.id.startswith("user-") and (m.family == families.get(kind) or (m.mode == "tags" and all((folder / f).is_file() for f in m.files)))
    ]


def register(folder: Path, name: str, template: str | None = None) -> Model:
    if not re.fullmatch(r"[\w.-]+", name.removeprefix("user-")):
        raise ValueError(tr("Invalid model name"))
    candidates = templates(folder)
    if not template:
        if len(candidates) != 1:
            raise ValueError(tr("Select a template from {candidates}", candidates=candidates))
        template = candidates[0]
    model = manifest()[0].get(template)
    if not model:
        raise ValueError(tr("Unknown model template"))
    if model.mode == "caption" and (folder / "config.json").is_file():
        files = sorted(
            f.relative_to(folder).as_posix()
            for f in folder.rglob("*")
            if f.is_file() and f.suffix in {".json", ".safetensors", ".bin", ".model", ".txt", ".pth", ".tiktoken"} and not f.name.startswith("omokage-")
        )
        if not any(f.endswith((".safetensors", ".bin", ".pth")) for f in files):
            raise ValueError(tr("Checkpoint weights missing"))
    else:
        files = model.files
    root = library_root()
    records = root / ".user-models"
    records.mkdir(parents=True, exist_ok=True)
    key = "user-" + name.removeprefix("user-")
    with FileLock(str(records / (key + ".lock"))), TemporaryDirectory(dir=root) as work:
        stage = Path(work) / "weights"
        hashes = {}
        for f in files:
            dest = stage / f
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / f, dest)
            hashes[f] = {"sha256": digest(dest), "size": dest.stat().st_size}
        revision = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        profile = replace(model, template=model.template or model.id, id=key, title=name, repo="local/" + key, files=files, revision=revision, external=None)
        dest = profile.directory()
        record = records / (key + ".json")
        if record.exists() and json.loads(record.read_text())["model"]["revision"] != revision:
            raise ValueError(tr("A different checkpoint already uses this name"))
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            stage.rename(dest)
        elif not record.exists():
            raise ValueError(tr("Model directory already exists"))
        pending = Path(work) / "model.json"
        pending.write_text(json.dumps({"model": asdict(profile), "files": hashes}))
        pending.replace(record)
        load_catalog.cache_clear()
        checksums.cache_clear()
    return profile


def unpack(path: Path, dest: Path) -> Path:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                target = archive_target(dest, entry.filename)
                with archive.open(entry) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
    else:
        with tarfile.open(path) as archive:
            for member in archive:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError(tr("Expected regular archive member"))
                target = archive_target(dest, member.name)
                stream = archive.extractfile(member)
                if stream:
                    with stream, target.open("wb") as out:
                        shutil.copyfileobj(stream, out)
    children = list(dest.iterdir())
    return children[0] if len(children) == 1 and children[0].is_dir() else dest


def archive_target(root: Path, name: str) -> Path:
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError(tr("Invalid archive path"))
    target.parent.mkdir(parents=True, exist_ok=True)
    return target
