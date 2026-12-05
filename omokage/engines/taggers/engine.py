"""WD and CL taggers. Image transforms and label semantics follow Mikazuki."""

from __future__ import annotations

import csv
import json
import math
import os
import re
from collections.abc import Iterator
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Any, cast

import numpy as np
from PIL import Image

from omokage.core.i18n import tr
from omokage.core.inference.request import Options, Postprocess
from omokage.core.models.catalog import Model
from omokage.runtime.compute import device_index
from omokage.runtime.engine import Engine

if TYPE_CHECKING:
    from omokage.api.schema import Tag


def load_labels(path: Path) -> dict[str, tuple[np.ndarray, list[str]]]:
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as src:
            labels = [
                (
                    i,
                    row["name"].strip(),
                    {"0": "general", "4": "character", "9": "rating"}.get(row["category"], "category-" + (row["category"] or "unknown")),
                )
                for i, row in enumerate(csv.DictReader(src))
            ]
    else:
        mapping = json.loads(path.read_text(encoding="utf-8"))
        if "idx_to_tag" in mapping:
            categories = mapping.get("tag_to_category", {})
            labels = [(int(i), tag, categories.get(tag, "general")) for i, tag in mapping["idx_to_tag"].items()]
        else:
            labels = [(int(i), row["tag"], row.get("category", "general")) for i, row in mapping.items()]
        labels.sort()
    groups: dict[str, list] = {}
    for index, tag, category in labels:
        if tag:
            groups.setdefault(category.lower().strip(), []).append((index, tag))
    return {category: (np.array([i for i, _ in rows]), [s for _, s in rows]) for category, rows in groups.items()}


def available_ep(device: str) -> list[str]:
    import onnxruntime as ort

    available = ort.get_available_providers()
    gpu = ["CUDAExecutionProvider", "ROCMExecutionProvider", "DmlExecutionProvider"]
    if device == "auto":
        gpu += ["CoreMLExecutionProvider", "OpenVINOExecutionProvider"]
    choices = [p for p in gpu if p in available] if device != "cpu" else []
    if device.startswith("cuda:"):
        choices = [p for p in choices if p in ("CUDAExecutionProvider", "ROCMExecutionProvider")]
    if device.startswith("cuda") and not choices:
        raise ValueError(tr("GPU ONNX Runtime execution provider unavailable"))
    return choices[:1] + (["CPUExecutionProvider"] if "CPUExecutionProvider" in available else [])


class Tagger(Engine):
    def __init__(self, model: Model, path: Path, options: Options) -> None:
        graph, table = model.files[:2]
        self.metadata: dict[str, Any]
        self.native = None
        self.partitioned = None
        self.cl = model.family in ("cl-tagger", "sd-cl-onnx")
        self.groups = load_labels(path / table)
        if options.backend == "torch" or options.native_tagger(model):
            if not model.native_vit:
                raise ValueError(tr("Native ViT is unavailable for {model}", model=model.id))
            import torch

            from omokage.engines.taggers.wd_vit import NativeViT

            device = ("cuda" if torch.cuda.is_available() else "cpu") if options.device == "auto" else options.device
            self.native = NativeViT(path / graph, device, options.weight_budget_mb, options.attention or "auto", options._pinned_mb, options._prefetch, options._transfers)
            notes = []
            if options.attention_sites or options.attention in ("fast", "sageattention", "xformers"):
                from omokage.runtime.accel.attention import site_kernels

                select, notes = site_kernels(options)
                for i, block in enumerate(self.native.net.blocks):
                    cast(Any, block).attention = select(f"blocks.{i}").native
            if options.compile:
                self.native.net.compile()
            self.size, self.nchw, self.fixed_batch = (448, 448), False, None
            self.metadata = {
                "backend": "torch",
                "device": device,
                "attention": options.attention if options.attention not in ("auto", None) else "sdpa",
                "attention_fallbacks": notes,
                "dtype": "float32",
                "total_weight_bytes": self.native.placement.total_bytes,
                "resident_weight_bytes": self.native.placement.resident,
                "pinned_weight_bytes": self.native.placement.pinned,
                "mapped_weight_bytes": self.native.placement.disk_bytes,
                "prefetch_enabled": self.native.placement.stream is not None,
            }
            return
        import onnxruntime as ort

        settings = ort.SessionOptions()
        settings.intra_op_num_threads = int(os.getenv("OMOKAGE_THREADS", "4"))
        providers = available_ep(options.device)
        if options.weight_budget_mb is not None:
            from omokage.engines.taggers.onnx_blocks import PartitionedGraph

            self.partitioned = PartitionedGraph(path / graph, options.weight_budget_mb, settings, providers, device_index(options.device))
            batch, first, middle, last = self.partitioned.info["shape"]
            self.metadata = {
                "backend": "onnx-partitioned",
                "device": providers[0],
                "dtype": "float32",
                "partitions": len(self.partitioned.info["parts"]),
                "largest_initializer_bytes": max(p["initializer_bytes"] for p in self.partitioned.info["parts"]),
            }
        else:
            self.session = ort.InferenceSession(
                str(path / graph),
                settings,
                providers=providers,
                provider_options=[{"device_id": str(device_index(options.device))} if p in ("CUDAExecutionProvider", "ROCMExecutionProvider") else {} for p in providers],
            )
            actual = self.session.get_providers()[0]
            if options.device.startswith("cuda") and actual == "CPUExecutionProvider":
                raise ValueError(tr("Could not initialize the GPU execution provider"))
            meta = self.session.get_inputs()[0]
            self.input_name = meta.name
            batch, first, middle, last = meta.shape
            self.metadata = {
                "backend": "onnxruntime",
                "device": actual,
                "dtype": "float32",
            }
        self.nchw = first in (1, 3) or (first == 4 and last not in (1, 3, 4))
        height, width = (middle, last) if self.nchw else (first, middle)
        self.size = (
            width if isinstance(width, int) and width > 0 else 448,
            height if isinstance(height, int) and height > 0 else 448,
        )
        self.fixed_batch = batch if isinstance(batch, int) and batch > 0 else None

    def close(self) -> None:
        if self.native:
            self.native.placement.close()

    def preprocess(self, image: Image.Image) -> np.ndarray:
        if image.mode != "RGB":
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        if image.width != image.height:
            side = max(image.size)
            square = Image.new("RGB", (side, side), "white")
            square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
            image = square
        pixels = np.asarray(image.resize(self.size, Image.Resampling.BICUBIC))[:, :, ::-1].astype(np.float32)
        if self.cl:
            pixels = (pixels / 255.0 - 0.5) / 0.5
        return pixels.transpose(2, 0, 1) if self.nchw else pixels

    def infer(self, images: list[Image.Image], options: Options, params: dict[str, Any], cancelled: Event) -> Iterator[tuple[int, str, dict[str, Any]]]:
        step = self.fixed_batch or len(images)
        for start in range(0, len(images), step):
            if cancelled.is_set():
                return
            batch = [self.preprocess(image) for image in images[start : start + step]]
            inputs = batch[0][None] if len(batch) == 1 else np.stack(batch)
            if self.fixed_batch and len(batch) < step:
                inputs = np.pad(inputs, ((0, step - len(batch)), (0, 0), (0, 0), (0, 0)))
            scores = self.predict(inputs, cancelled)
            if scores is None:
                return
            scores = scores[: len(batch)]
            for i, row in enumerate(scores, start):
                yield (
                    i,
                    "item.result",
                    self.result(row, options.postprocess, params, options.raw),
                )

    def predict(self, inputs: np.ndarray, stop: Event) -> np.ndarray | None:
        if self.native:
            transferred_before = self.native.placement.transferred
            scores = self.native(inputs)
            self.metadata["transferred_weight_bytes"] = self.native.placement.transferred - transferred_before
        elif self.partitioned:
            scores = self.partitioned(inputs, stop)
            if scores is None:
                return None
        else:
            scores = cast(np.ndarray, self.session.run(None, {self.input_name: inputs})[0])
        if self.cl:
            scores = 1 / (1 + np.exp(-np.clip(scores, -30, 30)))
        return scores

    def result(self, row: np.ndarray, post: Postprocess, params: dict[str, Any], raw: bool) -> dict[str, Any]:
        return format_tags(self.groups, row, post, params, raw)


def format_tags(groups: dict[str, tuple[np.ndarray, list[str]]], row: np.ndarray, post: Postprocess, params: dict[str, Any], raw: bool) -> dict[str, Any]:
    chosen = [(s, 1.0, "additional") for s in post.additionalTags]
    categories = {}
    for category, (indices, titles) in groups.items():
        values = row[indices]
        if raw:
            categories[category] = [{"text": s, "score": v if math.isfinite(v) else None} for s, v in zip(titles, values.tolist())]
        if category == "rating" and not params.get("addRatingTag") or category == "model" and not params.get("addModelTag"):
            continue
        threshold = params["characterThreshold" if category == "character" else "threshold"]
        if category in ("rating", "quality"):
            indices_in_group = [int(np.argmax(values))]
        else:
            indices_in_group = np.flatnonzero(values >= threshold)
        chosen.extend((titles[i], float(values[i]), category) for i in indices_in_group if float(values[i]) >= threshold and np.isfinite(values[i]))
    exclude = {s.strip() for s in post.excludeTags}
    preserve = {s.strip() for s in post.replaceUnderscoreExcludes}
    tags: list[Tag] = []
    positions = {}
    for text, score, category in chosen:
        original = text.strip()
        text = original.replace("_", " ") if post.replaceUnderscore and original not in preserve else original
        if not text or text in exclude or original in exclude:
            continue
        if post.escapeTags:
            text = re.sub(r"([\\()])", r"\\\1", text)
        tag: Tag = {"text": text, "score": score, "category": category}
        if post.deduplicate and text in positions:
            i = positions[text]
            if score > tags[i]["score"]:
                tags[i] = tag
        else:
            positions[text] = len(tags)
            tags.append(tag)
    tags.sort(key=lambda t: (t["category"] != "additional", -t["score"]))
    text = post.separator.join(f"({t['text']}:{t['score']:.4f})" if post.includeConfidence else t["text"] for t in tags)
    result = {
        "text": post.prefix + text + post.suffix,
        "model_text": text,
        "tags": tags,
    }
    if raw:
        result["raw"] = {"categories": categories}
    return result
