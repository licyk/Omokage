"""Run the vendored sd-scripts CLI and compare to Omokage on real, isolated files."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr
from scripts.parity import DEFAULT_ROOT


def compare(args, model):
    root = args.root.resolve()
    run = root / "runs" / args.run / model.id
    data = run / "images"
    data.mkdir(exist_ok=True, parents=True)
    samples = []
    for i, image in enumerate(args.images):
        source = image.resolve()
        target = data / f"{i}{source.suffix}"
        if not target.exists():
            target.symlink_to(source)
        samples.append(target)
    dev = root / "refs/lora-scripts/scripts/dev"
    local = model.directory().resolve()
    repo = model.repo
    if model.parameters == "sd-tags":
        subdir = Path(model.files[0]).parent
        cache = run / "assets" / repo.replace("/", "_")
        if subdir.parts:
            cache /= subdir
            repo += "/" + subdir.as_posix()
        cache.parent.mkdir(parents=True, exist_ok=True)
        if not cache.exists():
            cache.symlink_to(local / subdir, target_is_directory=True)
        cmd = [
            dev / "finetune/tag_images_by_wd14_tagger.py",
            data,
            "--repo_id",
            repo,
            "--model_dir",
            run / "assets",
        ]
        if not model.family.endswith("savedmodel"):
            cmd.append("--onnx")
    elif model.family == "sd-git":
        cmd = [dev / "finetune/make_captions_by_git.py", data, "--model_id", local]
    else:
        cmd = [
            dev / "finetune/make_captions.py",
            data,
            "--caption_weights",
            local / "model_large_caption.pth",
        ]
    reference = [
        args.reference_python,
        *cmd,
        "--caption_extension",
        ".reference.txt",
        *args.reference_option,
    ]
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join([str(dev), os.getenv("PYTHONPATH", "")]),
        CUDA_VISIBLE_DEVICES=os.getenv("CUDA_VISIBLE_DEVICES", "0") if args.device == "cuda" else "",
        OMP_NUM_THREADS="4",
        MKL_NUM_THREADS="4",
        TF_NUM_INTRAOP_THREADS="4",
        TF_NUM_INTEROP_THREADS="1",
    )
    with (run / "reference.log").open("w") as f:
        proc = subprocess.run(reference, env=env, cwd=dev / "finetune", stdout=f, stderr=subprocess.STDOUT)
    command = [
        sys.executable,
        "-m",
        "omokage",
        "inspect",
        "--jsonl",
        "--device",
        args.device,
        "--model",
        model.id,
        *args.option,
        *samples,
    ]
    with (
        (run / "candidate.log").open("w") as log,
        (run / "events.jsonl").open("w") as out,
    ):
        candidate = subprocess.run(
            command,
            env={**env, "OMOKAGE_DATA_DIR": str(root / "runtime")},
            stdout=out,
            stderr=log,
        )
    results = {e["item_id"]: e for line in (run / "events.jsonl").read_text().splitlines() if (e := json.loads(line))["type"] == "item.result"}
    rows = []
    for i, path in enumerate(samples):
        sidecar = path.with_suffix(".reference.txt")
        actual = results.get(i, {}).get("text")
        rows.append(
            {
                "image": str(path.resolve()),
                "matches": proc.returncode == 0 and actual is not None and sidecar.exists() and sidecar.read_bytes() == (actual + "\n").encode(),
            }
        )
    passed = candidate.returncode == proc.returncode == 0 and all(r["matches"] for r in rows)
    report = dict(
        model=model.id,
        revision=model.revision,
        passed=passed,
        rows=rows,
        candidate=list(map(str, command)),
        reference=list(map(str, reference)),
        reference_exit=proc.returncode,
        candidate_exit=candidate.returncode,
    )
    (run / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    print(model.id, passed, flush=True)
    return passed


if __name__ == "__main__":
    from omokage.core.models.catalog import manifest

    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("models", nargs="+")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--run", default="sd-parity")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--reference-python", default=sys.executable)
    parser.add_argument("--reference-option", action="append", default=[])
    parser.add_argument("--option", action="append", default=[])
    parser.add_argument(
        "--images",
        type=Path,
        nargs="+",
        default=[Path.home() / "code_workspace/images" / n for n in ("banner.jpg", "hana-welcome-v1/base.png")],
    )
    args = parser.parse_args()
    os.environ.setdefault("OMOKAGE_MODEL_DIR", str(args.root.resolve() / "models"))
    models, _ = manifest()
    sys.exit(not all([compare(args, models[i]) for i in args.models]))
