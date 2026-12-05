"""Tagging semantics of the sd-scripts WD14 and optimized CL commands."""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Any

import numpy as np
from PIL import Image

from omokage.core.i18n import tr
from omokage.core.inference.request import Options, Postprocess
from omokage.core.models.catalog import Model
from omokage.core.models.library import digest
from omokage.engines.taggers.engine import Tagger, load_labels
from omokage.runtime.compute import device_index

if TYPE_CHECKING:
    from omokage.api.schema import Tag


@cache
def configure_tensorflow() -> None:
    import tensorflow as tf

    if "TF_FORCE_GPU_ALLOW_GROWTH" in os.environ:
        return
    for gpu in tf.config.list_physical_devices("GPU"):
        try:
            if tf.config.experimental.get_memory_growth(gpu) is None:
                tf.config.experimental.set_memory_growth(gpu, True)
        except (ValueError, RuntimeError):
            # An embedding application can have already initialized or partitioned this GPU.
            continue


class ScriptTagger(Tagger):
    def __init__(self, model: Model, path: Path, options: Options) -> None:
        self.label_path = path / model.files[1]
        self.label_digest = ""
        self.saved = model.family.endswith("savedmodel")
        if not self.saved:
            super().__init__(model, path, options)
            return
        import tensorflow as tf

        if options.backend != "auto" or options.weight_budget_mb is not None:
            raise ValueError(tr("SavedModel uses TensorFlow with resident weights"))
        configure_tensorflow()
        gpu = tf.config.list_logical_devices("GPU") if options.device != "cpu" else []
        index = device_index(options.device)
        if options.device.startswith("cuda") and index >= len(gpu):
            raise ValueError(tr("TensorFlow GPU unavailable"))
        self.device = f"/GPU:{index}" if gpu else "/CPU:0"
        self.tf = tf
        with tf.device(self.device):
            self.module = tf.saved_model.load(str(path))
            self.forward = self.module.signatures["serving_default"]
        spec = next(iter(self.forward.structured_input_signature[1].values()))
        self.fixed_batch = spec.shape[0]
        self.native = None
        self.cl = False
        self.groups = load_labels(path / model.files[1])
        self.metadata = {
            "backend": "tensorflow",
            "device": self.device,
            "dtype": "float32",
        }

    def predict(self, inputs: np.ndarray, stop: Event) -> np.ndarray | None:
        if self.saved:
            with self.tf.device(self.device):
                return next(iter(self.forward(self.tf.convert_to_tensor(inputs)).values())).numpy()
        return super().predict(inputs, stop)

    def preprocess(self, image: Image.Image) -> np.ndarray:
        import cv2

        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            image = image.convert("RGBA")
            rgb = Image.new("RGB", image.size, "white")
            rgb.paste(image, mask=image.getchannel("A"))
        else:
            rgb = image if image.mode == "RGB" else image.convert("RGB")
        side = max(rgb.size)
        left, top = (side - rgb.width) // 2, (side - rgb.height) // 2
        if side >= 448:
            square = np.asarray(rgb)
            if rgb.width != rgb.height:
                square = cv2.copyMakeBorder(square, top, side - rgb.height - top, left, side - rgb.width - left, cv2.BORDER_CONSTANT, value=(255, 255, 255))
            pixels = cv2.resize(square, (448, 448), interpolation=cv2.INTER_AREA)
        else:
            canvas = Image.new("RGB", (side, side), "white")
            canvas.paste(rgb, (left, top))
            pixels = np.asarray(canvas.resize((448, 448), Image.Resampling.LANCZOS))
        bgr = pixels[:, :, ::-1].astype(np.float32)
        return (bgr.transpose(2, 0, 1) / 127.5 - 1) if self.cl else bgr

    def result(self, row: np.ndarray, post: Postprocess, params: dict[str, Any], raw: bool) -> dict[str, Any]:
        result = format_script_tags(self.groups, self.cl, row, post, params, raw)
        if raw:
            if not self.label_digest:
                self.label_digest = digest(self.label_path)
            result["raw"]["labels_sha256"] = self.label_digest
        return result


def format_script_tags(groups: dict[str, tuple[np.ndarray, list[str]]], cl: bool, row: np.ndarray, post: Postprocess, params: dict[str, Any], raw: bool) -> dict[str, Any]:
    regular, character, specials = [], [], {}
    thresholds = {c: (v if (v := params.get(c + "Threshold", -1)) >= 0 else params["threshold"]) for c in groups}
    floor = min(params["threshold"], *thresholds.values())
    excluded = set(post.excludeTags)
    for category, (indices, titles) in groups.items():
        scores = row[indices]
        if category in ("rating", "quality"):
            if params[category + "Position"] == "omit":
                continue
            selected = np.flatnonzero(scores >= floor) if cl else [int(scores.argmax())]
        else:
            selected = np.flatnonzero(scores >= thresholds[category])
        for i in selected:
            title = titles[i]
            if params["expandCharacter"] and category == "character" and title.endswith(")"):
                name, series = title[:-1].rsplit("(", 1)
                title = name.rstrip("_") + post.separator + series
            if params["removeUnderscore"] and len(title) > 3:
                title = title.replace("_", " ")
            if title in excluded:
                continue
            tag: Tag = {"text": title, "score": float(scores[i]), "category": category}
            if category in ("rating", "quality"):
                if category not in specials or tag["score"] > specials[category]["score"]:
                    specials[category] = tag
            elif category == "character" and params["characterFirst"]:
                character.append(tag)
            else:
                regular.append((int(indices[i]), tag))
    if cl:
        regular.sort(key=lambda pair: (-pair[1]["score"], pair[0]))
        character.sort(key=lambda t: -t["score"])
    else:
        regular.sort(key=lambda pair: pair[0])
        character.reverse()
    tags = character + [tag for _, tag in regular]
    for c in ("quality", "rating"):
        if c in specials:
            if params[c + "Position"] == "first":
                tags.insert(0, specials[c])
            else:
                tags.append(specials[c])
    text = post.separator.join(t["text"] for t in tags)
    result = {
        "text": post.prefix + text + post.suffix,
        "model_text": text,
        "tags": tags,
    }
    if raw:
        result["raw"] = {"scores": row.tolist()}
    return result
