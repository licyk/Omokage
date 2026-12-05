"""Measure real CUDA peak device memory and compare whole versus partitioned ONNX output."""

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr
from scripts.parity import DEFAULT_ROOT


def measure(args):
    import pynvml
    import torch  # noqa: F401 -- preload the CUDA libraries for ONNX Runtime
    from PIL import Image, ImageOps

    from omokage.core.inference.request import Options
    from omokage.engines.taggers.engine import Tagger

    pynvml.nvmlInit()
    gpu = pynvml.nvmlDeviceGetHandleByIndex(args.gpu)
    peak = 0
    stop = threading.Event()

    def sample():
        nonlocal peak
        while not stop.is_set():
            for proc in pynvml.nvmlDeviceGetComputeRunningProcesses(gpu):
                if proc.pid == os.getpid():
                    peak = max(peak, proc.usedGpuMemory)
            stop.wait(0.015)

    monitor = threading.Thread(target=sample, daemon=True)
    monitor.start()
    begin = time.perf_counter()
    options = Options(
        model=args.model,
        backend="onnx",
        device="cuda",
        weight_budget_mb=args.budget or None,
    )
    m, params = options.resolve()
    net = Tagger(m, m.acquire(), options)
    with Image.open(args.image) as image:
        inputs = net.preprocess(ImageOps.exif_transpose(image).convert("RGB"))[None]
    if net.fixed_batch and net.fixed_batch > 1:
        inputs = np.repeat(inputs, net.fixed_batch, axis=0)
    prediction = net.predict(inputs, stop)
    assert prediction is not None
    scores = prediction[0]
    warm_begin = time.perf_counter()
    prediction = net.predict(inputs, stop)
    assert prediction is not None
    repeated = prediction[0]
    warm_seconds = time.perf_counter() - warm_begin
    tags = net.result(scores, options.postprocess, params, False)
    elapsed = warm_begin - begin
    stop.set()
    monitor.join()
    np.save(args.output.with_suffix(".npy"), scores)
    args.output.write_text(
        json.dumps(
            dict(
                peak_device_bytes=peak,
                seconds=elapsed,
                warm_seconds=warm_seconds,
                warm_max_abs=float(abs(scores - repeated).max()),
                warm_matches=bool(np.allclose(scores, repeated, atol=1e-5, rtol=1e-4))
                and [t["text"] for t in tags["tags"]] == [t["text"] for t in net.result(repeated, options.postprocess, params, False)["tags"]],
                metadata=net.metadata,
                tags=[(t["text"], t["category"]) for t in tags["tags"]],
            )
        )
    )
    net.close()


def compare(args):
    out = args.root / "reports" / "onnx-placement" / args.model
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for budget in (0, *args.budgets):
        path = out / f"{budget}.json"
        cmd = [
            sys.executable,
            __file__,
            args.model,
            "--budget",
            str(budget),
            "--image",
            str(args.image),
            "--gpu",
            str(args.gpu),
            "--output",
            str(path),
        ]
        result = subprocess.run(
            cmd,
            env={
                **os.environ,
                "CUDA_VISIBLE_DEVICES": str(args.gpu),
                "OMOKAGE_MODEL_DIR": str(args.root / "models"),
                "OMOKAGE_DATA_DIR": str(args.root / "runtime"),
            },
        )
        if result.returncode:
            rows.append({"budget_mib": budget, "failed": result.returncode})
            continue
        row = json.loads(path.read_text())
        scores = np.load(path.with_suffix(".npy"))
        if budget == 0:
            baseline, labels = scores, row["tags"]
        if rows and "failed" in rows[0]:
            continue
        rows.append(
            {
                "budget_mib": budget,
                "peak_device_bytes": row["peak_device_bytes"],
                "seconds": row["seconds"],
                "warm_seconds": row["warm_seconds"],
                "warm_max_abs": row["warm_max_abs"],
                "max_abs": float(abs(scores - baseline).max()),
                "tags_match": labels == row["tags"],
                "probabilities_match": bool(np.allclose(scores, baseline, atol=1e-5, rtol=1e-4)),
                "warm_matches": row["warm_matches"],
                **row["metadata"],
            }
        )
        (out / "comparison.json").write_text(json.dumps(rows, indent=2))
    (out / "comparison.json").write_text(json.dumps(rows, indent=2))
    return all(row.get("tags_match") and row["probabilities_match"] and row["warm_matches"] for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("model")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--image", type=Path, default=Path.home() / "code_workspace/images/banner.jpg")
    parser.add_argument("--gpu", type=int, default=0)
    parser.add_argument("--budgets", type=int, nargs="+", default=[256, 100])
    parser.add_argument("--budget", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        measure(args)
    else:
        sys.exit(not compare(args))
