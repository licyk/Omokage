"""The model catalogue is available without importing any inference backend."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import cache
from importlib.util import find_spec
from pathlib import Path

from omokage.core.i18n import current_locale, tr


@dataclass(frozen=True)
class Model:
    id: str
    title: str
    repo: str
    revision: str
    family: str
    mode: str
    parameters: str
    files: list[str]
    languages: list[str]
    prompt: bool
    license: str | None
    external: dict[str, list[str]] | None = None

    template: str | None = None

    @property
    def native_vit(self) -> bool:
        return (self.template or self.id) == "wd-vit-v3"

    def attention_modes(self) -> list[str]:
        if self.native_vit:
            return ["auto", "eager", "sdpa", "fast", "sageattention", "xformers"]
        if self.mode != "caption":
            return ["auto"]
        if self.family in ("blip", "git", "sd-blip", "sd-git"):
            return ["auto", "eager"]
        if self.family == "blip2":
            return ["auto", "eager", "sdpa", "fast", "sageattention", "xformers"]
        return ["auto", "eager", "sdpa", "flash_attention_2", "fast", "sageattention", "xformers"]

    def directory(self) -> Path:
        root = os.getenv("OMOKAGE_MODEL_DIR")
        if root:
            return Path(root).expanduser() / self.id
        from huggingface_hub.constants import HF_HUB_CACHE

        return Path(HF_HUB_CACHE).parent / "omokage" / self.id / self.revision

    def acquire(self) -> Path:
        from omokage.core.models.downloads import Progress, install

        return install(self, Progress(self.id, len(self.files)))


def library_root() -> Path:
    root = os.getenv("OMOKAGE_MODEL_DIR")
    if root:
        return Path(root).expanduser()
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE).parent / "omokage"


def manifest() -> tuple[dict[str, Model], dict[str, list[dict]]]:
    return load_catalog(library_root())


@cache
def load_catalog(root: Path) -> tuple[dict[str, Model], dict[str, list[dict]]]:
    models, groups = {}, {}
    for name in ("models.json", "script_models.json"):
        data = json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))
        models.update((m["id"], Model(**m)) for m in data["models"])
        groups.update(data["parameters"])
    from omokage.core.models.plugins import descriptor, plugins

    for engine in plugins():
        data = descriptor(engine)
        models.update((row["id"], Model(**row)) for row in data.get("models", []))
        groups.update(data.get("parameters", {}))
    for file in (root / ".user-models").glob("*.json"):
        profile = Model(**json.loads(file.read_text())["model"])
        models[profile.id] = profile
    return models, groups


def refresh_catalog() -> list[dict]:
    load_catalog.cache_clear()
    from omokage.core.models.library import checksums

    checksums.cache_clear()
    return describe()


def describe() -> list[dict]:
    models, groups = manifest()
    if current_locale.get() == "zh-CN":
        groups = {group: [dict(field, label=tr(field["label"])) for field in fields] for group, fields in groups.items()}
    items = []
    for model in models.values():
        deps = ("onnxruntime",) if model.mode == "tags" else ("torch", "torchvision", "tokenizers", "safetensors", "jinja2")
        if model.parameters == "sd-tags":
            deps = (
                "cv2",
                "tensorflow" if model.family.endswith("savedmodel") else "onnxruntime",
            )
        missing = [d for d in deps if not find_spec(d)]
        path = model.directory()
        sizes = []
        for file in model.files:
            try:
                sizes.append((path / file).stat().st_size)
            except FileNotFoundError:
                pass
        ready = len(sizes) == len(model.files)
        items.append(
            {
                "id": model.id,
                "title": model.title,
                "family": model.family,
                "engine": model.parameters,
                "repo": model.repo,
                "revision": model.revision,
                "mode": model.mode,
                "languages": model.languages,
                "prompt": model.prompt,
                "license": model.license,
                "params": groups[model.parameters],
                "missing": missing,
                "output": "tags_per_image" if model.mode == "tags" else "incremental_single_beam",
                "attention_modes": model.attention_modes(),
                "weight_modes": ["resident"]
                + (
                    []
                    if model.family.endswith("savedmodel")
                    else ["onnx_partitions", "torch_blocks"]
                    if model.native_vit
                    else ["onnx_partitions"]
                    if model.mode == "tags"
                    else ["torch_blocks"]
                ),
                "installed": ready,
                "partial": not ready
                and path.is_dir()
                and (bool(sizes) or (path / ".omokage-download").exists() or any((path / (name + ".partial")).is_file() for name in model.files)),
                "size_bytes": sum(sizes),
                "files_present": len(sizes),
                "file_count": len(model.files),
                "status": "unavailable" if missing else ("ready" if ready else "downloadable"),
            }
        )
    return items
