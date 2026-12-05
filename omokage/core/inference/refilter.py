"""Reapply tagger output rules to a saved score vector without loading a model."""

from pathlib import Path

import numpy as np

from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.models.library import checksums, digest
from omokage.engines.taggers.engine import format_tags, load_labels
from omokage.engines.taggers.sd import format_script_tags


def refilter(result: dict, original: dict, thresholds: dict, formatting: dict) -> tuple[dict, dict]:
    options = Options.model_validate(original | {"params": original["params"] | thresholds, "postprocess": original["postprocess"] | formatting})
    model, params = options.resolve()
    post = options.postprocess
    if model.parameters not in ("wd-tagger", "cl-tagger", "sd-tags"):
        raise ValueError(tr("Select a tagger result"))
    raw = result.get("raw", {})
    if "categories" in raw:
        groups = {}
        values = []
        for category, rows in raw["categories"].items():
            start = len(values)
            values.extend(row["score"] for row in rows)
            groups[category] = (np.arange(start, len(values)), [row["text"] for row in rows])
        changes = format_tags(groups, np.asarray(values, dtype=np.float32), post, params, False)
    elif "scores" in raw:
        local = original.get("model_path")
        name = model.files[1]
        table = Path(local) / (Path(name).name if model.family == "sd-cl-onnx" else name) if local else model.directory() / name
        expected = raw.get("labels_sha256")
        if not expected and result["revision"] == model.revision:
            expected = checksums(model.id).get(name, {}).get("sha256")
        if not expected or not table.is_file() or digest(table) != expected:
            raise ValueError(tr("Matching label revision required"))
        groups = load_labels(table)
        changes = format_script_tags(groups, model.family == "sd-cl-onnx", np.asarray(raw["scores"], dtype=np.float32), post, params, False)
    else:
        if any(value != original["params"].get(key) for key, value in thresholds.items()) or formatting.keys() - {"separator", "prefix", "suffix", "includeConfidence"}:
            raise ValueError(tr("Full scores required to change tag selection"))
        tags = result["tags"]
        text = post.separator.join(f"({tag['text']}:{tag['score']:.4f})" if post.includeConfidence and model.parameters != "sd-tags" else tag["text"] for tag in tags)
        changes = {"text": post.prefix + text + post.suffix, "model_text": text, "tags": tags}
    return changes, original | {"params": params, "postprocess": post.model_dump()}
