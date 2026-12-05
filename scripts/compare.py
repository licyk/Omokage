"""Run the public CLI against an existing scripts/parity.py reference run."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr
from scripts.parity import DEFAULT_ROOT


def compare(model, args):
    source = args.root / "runs" / args.reference / model / "result.json"
    ref = json.loads(source.read_text())
    out = args.root / "runs" / args.run / model
    out.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "omokage",
        "inspect",
        "--jsonl",
        "--raw",
        "--model",
        model,
        "--device",
        ref["device"],
        "--dtype",
        ref["dtype"],
        "--batch-size",
        str(ref.get("batch_size", 1)),
        "--params",
        json.dumps(ref["params"]),
        *args.extra,
    ]
    if ref.get("seed") is not None:
        command.extend(["--seed", str(ref["seed"])])
    if "language" in ref:
        command.extend(["--language", ref["language"]])
    if "prompt" in ref:
        command.extend(["--prompt", ref["prompt"]])
    command.extend(str(args.image_dir / s["image"]) for s in ref["samples"])
    env = {
        **os.environ,
        "OMOKAGE_MODEL_DIR": str(args.root / "models"),
        "OMOKAGE_DATA_DIR": str(args.root / "runtime"),
        "OMOKAGE_THREADS": str(ref["threads"]),
        "OMP_NUM_THREADS": str(ref["threads"]),
        "MKL_NUM_THREADS": str(ref["threads"]),
    }
    with (
        (out / "events.jsonl").open("w") as stdout,
        (out / "stderr.log").open("w") as stderr,
    ):
        result = subprocess.run(command, stdout=stdout, stderr=stderr, env=env)
    events = [json.loads(line) for line in (out / "events.jsonl").read_text().splitlines()]
    outputs = [e for e in events if e["type"] == "item.result"]
    checks = []
    for index, (old, new) in enumerate(zip(ref["samples"], outputs)):
        old = old["prediction"]
        deltas = "".join(e["delta"] for e in events if e["type"] == "text.delta" and e["item_id"] == index)
        check = {
            "item_id": new["item_id"],
            "text": old["text"] == new["text"],
            "tags": old["tags"] == new.get("tags", []),
            "delta_matches": not deltas or deltas == new["model_text"],
        }
        if "categories" in (old.get("raw") or {}):
            check["probabilities"] = new.get("raw") == old["raw"]
        if "token_ids" in new:
            tokens = np.load(source.parent / f"{index}.npz")["tokens"][0].tolist()
            check["tokens"] = new["token_ids"] == tokens
        checks.append(check)
    passed = (
        result.returncode == 0 and len(checks) == len(ref["samples"]) and all(r["item_id"] == i and all(v for k, v in r.items() if k != "item_id") for i, r in enumerate(checks))
    )
    report = {
        "model": model,
        "passed": passed,
        "checks": checks,
        "command": command,
        "exit": result.returncode,
        "reference": str(source),
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    }
    (out / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    print(model, passed, flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("models", nargs="+")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--image-dir", type=Path, default=Path.home() / "code_workspace/images")
    parser.add_argument("--reference", default="reference")
    parser.add_argument("--run", default="candidate")
    parser.add_argument("--extra", nargs=argparse.REMAINDER, default=[])
    args = parser.parse_args()
    sys.exit(not all([compare(model, args) for model in args.models]))
