"""Measure repeated requests to one model through the shared inference service."""

import argparse
import gzip
import hashlib
import json
import os
import platform
import statistics
import sys
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

if not __package__:
    sys.path.append(str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService
from omokage.core.models.catalog import manifest


def generation_params(model, steps):
    params = {}
    if model.family == "sd-blip":
        params = {"maxLength": steps, "minLength": 1, "doSample": False, "numBeams": 1}
    elif model.family == "sd-git":
        params = {"maxLength": steps}
    elif model.mode != "tags":
        params = {"maxNewTokens": steps, "numBeams": 1, "doSample": False}
    return params


def main():
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("model")
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--device", choices=["cpu", "cuda"], required=True)
    parser.add_argument("--backend", choices=["auto", "torch", "onnx"], default="auto")
    parser.add_argument("--budget", type=int)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--warm", type=int, default=3)
    args = parser.parse_args()
    if args.warm < 1:
        parser.error(tr("--warm must be at least 1"))
    model = manifest()[0][args.model]
    params = generation_params(model, args.steps)
    if args.device == "cuda" and model.mode == "tags" and not model.family.endswith("savedmodel") and args.backend != "torch" and find_spec("torch"):
        import torch  # noqa: F401 -- preload the matching CUDA libraries before starting ORT

    options = Options.model_validate(
        dict(
            model=model.id,
            device=args.device,
            backend=args.backend,
            weight_budget_mb=args.budget,
            dtype="float16" if args.device == "cuda" and model.mode != "tags" else "float32",
            params=params,
            seed=42,
            prompt="" if model.family.startswith("blip") else "Describe this image accurately for image-generation training.",
        )
    )
    inputs = [Input(args.image.name, args.image)]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as state:
        service = InspectService(Path(state))
        samples: list[dict[str, Any]] = []
        for index in range(args.warm + 2):
            options.raw = index == args.warm + 1
            start = perf_counter()
            run = service.create(options, inputs)
            first = None
            deltas = []
            result = None
            for event in service.events(run):
                if event["type"] == "text.delta":
                    if first is None:
                        first = perf_counter() - start
                    deltas.append(event["delta"])
                elif event["type"] == "item.result":
                    elapsed = perf_counter() - start
                    result = event
                elif event["type"] in {"item.error", "run.error"}:
                    raise RuntimeError(event["message"])
            if result is None or event["status"] != "completed":
                raise RuntimeError(event)
            samples.append({"seconds": elapsed, "first_text": first, "deltas": deltas, "text": result["text"], "tags": result["tags"]})
        payload = {key: result[key] for key in ("text", "model_text", "tags", "token_ids", "raw") if key in result}
        with gzip.open(args.output.with_suffix(".json.gz"), "wt", encoding="utf-8") as stream:
            json.dump({"samples": samples, "output": payload}, stream, ensure_ascii=False)
    packages = {}
    for name in ("numpy", "Pillow", "onnxruntime-gpu", "onnxruntime", "torch", "tokenizers", "tensorflow", "tensorflow-cpu"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            pass
    warm = samples[1:-1]
    report = {
        "model": model.id,
        "revision": model.revision,
        "backend": result["backend"],
        "actual_device": result["device"],
        "dtype": result["dtype"],
        "options": options.model_dump(),
        "image_sha256": hashlib.sha256(args.image.read_bytes()).hexdigest(),
        "cold": samples[0]["seconds"],
        "warm": [r["seconds"] for r in warm],
        "median": statistics.median(r["seconds"] for r in warm),
        "first_text": [r["first_text"] for r in warm],
        "packages": packages,
        "python": platform.python_version(),
        "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "gpu": os.getenv("CUDA_VISIBLE_DEVICES"),
        "partitions": result.get("partitions"),
        "transferred": result.get("transferred_weight_bytes"),
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
