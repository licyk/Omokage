"""Capture original lora-scripts predictions in a permanent, versioned experiment workspace."""

import argparse
import hashlib
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr

REFERENCE = "b3a66c640533702bcd5bc5cc592fc03101fa42e0"
DEFAULT_ROOT = Path.home() / "code_workspace/experiment/omokage-parity"
SAMPLES = ["hana.png", "banner.jpg", "hana-welcome-v1/base.png"]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def assets(model, root):
    import requests
    from filelock import FileLock

    dest = root / "models" / model.id
    dest.mkdir(parents=True, exist_ok=True)
    with FileLock(str(dest / ".fetch.lock")):
        return download(model, dest, requests)


def download(model, dest, requests):
    repo = model.repo_id
    manifest = dest / "omokage-lock.json"
    if manifest.exists():
        return json.loads(manifest.read_text())
    response = requests.get(
        f"https://huggingface.co/api/models/{repo}/revision/{model.revision or 'main'}",
        timeout=45,
    )
    response.raise_for_status()
    metadata = response.json()
    revision = metadata["sha"]
    names = [item["rfilename"] for item in metadata["siblings"]]
    if model.cache_files:
        files = model.cache_files
    else:
        files = [f for f in names if "/" not in f and f.endswith((".json", ".txt", ".model", ".tiktoken", ".jinja", ".safetensors"))]
        if not any(f.endswith(".safetensors") for f in files):
            files.extend(f for f in names if "/" not in f and f.startswith("pytorch_model") and f.endswith(".bin"))
        files.extend(f for f in names if f.startswith("chat_templates/") and f.endswith(".jinja"))
    hashes = {}
    for name in files:
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            partial = target.with_suffix(target.suffix + ".partial")
            subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--retry",
                    "3",
                    f"https://huggingface.co/{repo}/resolve/{revision}/{name}",
                    "-o",
                    str(partial),
                ],
                check=True,
            )
            partial.replace(target)
        hashes[name] = digest(target)
    lock = {"repo": repo, "revision": revision, "files": hashes}
    write(manifest, lock)
    return lock


def capture(args, catalog, model, lock):
    import torch
    from mikazuki.captioning import adapters
    from mikazuki.captioning.models import (
        CaptionPostprocessOptions,
        CaptionPromptOptions,
    )

    local = args.root / "models" / model.id
    out = args.root / "runs" / args.run / model.id
    out.mkdir(parents=True, exist_ok=True)
    traces = {}
    if model.cache_files:
        import onnxruntime as ort

        def session_factory(path, providers):
            options = ort.SessionOptions()
            options.intra_op_num_threads = args.threads
            session = ort.InferenceSession(path, options, providers=providers)
            run = session.run

            def record(output_names, input_feed, run_options=None):
                outputs = run(output_names, input_feed, run_options)
                traces["input"] = next(iter(input_feed.values()))
                traces["scores"] = outputs[0]
                return outputs

            session.run = record
            return session

        provider = model.factory(
            download_fn=lambda **kw: local / kw["filename"],
            session_factory=session_factory,
            available_providers_fn=ort.get_available_providers,
        )
    else:
        load = adapters._load_chat_vlm if model.engine == "chat_vlm" else adapters._load_transformers_model

        def loader(arch, repo, **kwargs):
            processor, network = load(arch, str(local), **kwargs)
            generate = network.generate

            def record(**inputs):
                for key, value in inputs.items():
                    if torch.is_tensor(value):
                        traces[key] = value.detach().cpu().float().numpy() if value.is_floating_point() else value.detach().cpu().numpy()
                result = generate(**inputs)
                traces["tokens"] = result.cpu().numpy()
                return result

            network.generate = record
            return processor, network

        provider = model.factory(loader=loader)
    torch.set_num_threads(args.threads)
    params = catalog.validate_params(model.id, json.loads(args.params))
    if args.seed is not None:
        torch.manual_seed(args.seed)
    samples = []
    try:
        names = args.images or SAMPLES
        for start in range(0, len(names), args.batch_size):
            batch = names[start : start + args.batch_size]
            images = []
            for name in batch:
                with Image.open(args.image_dir / name) as original:
                    images.append(ImageOps.exif_transpose(original).convert("RGB"))
            predictions = provider.infer(
                images,
                batch_size=args.batch_size,
                params=params,
                prompt=CaptionPromptOptions(instruction=args.prompt, language=args.language),
                postprocess=CaptionPostprocessOptions(),
                device=args.device,
                dtype=args.dtype,
            )
            if len(batch) > 1:
                np.savez(out / f"batch-{start}.npz", **traces)
            for offset, (name, prediction) in enumerate(zip(batch, predictions, strict=True)):
                if len(batch) == 1:
                    np.savez(out / f"{start}.npz", **traces)
                elif "tokens" in traces:
                    np.savez(
                        out / f"{start + offset}.npz",
                        tokens=traces["tokens"][offset : offset + 1],
                    )
                samples.append(
                    {
                        "image": name,
                        "sha256": digest(args.image_dir / name),
                        "prediction": prediction.model_dump(),
                    }
                )
        write(
            out / "result.json",
            {
                "source": REFERENCE,
                "assets": lock,
                "model": model.id,
                "params": params,
                "batch_size": args.batch_size,
                "prompt": args.prompt,
                "language": args.language,
                "seed": args.seed,
                "device": args.device,
                "dtype": args.dtype,
                "threads": args.threads,
                "packages": {n: version(n) for n in ["torch", "transformers", "Pillow", "numpy", "onnxruntime"]},
                "command": [sys.executable, *sys.argv],
                "samples": samples,
            },
        )
    finally:
        provider.unload()


def main():
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("action", choices=["inventory", "fetch", "reference"])
    parser.add_argument("models", nargs="*")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--image-dir", type=Path, default=Path.home() / "code_workspace/images")
    parser.add_argument("--images", nargs="+")
    parser.add_argument("--run", default="reference")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--dtype", default="float32")
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument(
        "--prompt",
        default="Describe this image accurately for image-generation training.",
    )
    parser.add_argument("--language", default="en")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--params", default="{}")
    args = parser.parse_args()
    source = args.root / "refs/lora-scripts"
    sha = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    if sha != REFERENCE:
        parser.error(tr("expected lora-scripts at {expected}, found {actual}", expected=REFERENCE, actual=sha))
    sys.path.insert(0, str(source))
    from mikazuki.captioning.catalog import (
        CaptionModelCatalog,
        builtin_model_descriptors,
    )

    catalog = CaptionModelCatalog()
    models = {d.id: d for d in builtin_model_descriptors()}
    if args.action == "inventory":
        rows = [{"model": d.id, "repo": d.repo_id, "engine": d.engine, "status": "pending"} for d in models.values()]
        rows.extend(
            {"profile": p, "status": "pending"}
            for p in [
                "sd-wd-onnx",
                "sd-wd-savedmodel",
                "sd-wd-subdir",
                "sd-wd-vit-v1",
                "sd-wd-convnext-v1",
                "sd-blip-pth",
                "sd-git-textcaps",
            ]
        )
        (args.root / "cases.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        return
    for model_id in args.models or models:
        model = models[model_id]
        lock = assets(model, args.root)
        if args.action == "reference":
            capture(args, catalog, model, lock)


if __name__ == "__main__":
    main()
