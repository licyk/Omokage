"""Export file sizes and SHA-256 for pinned catalogue revisions or installed model files."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

from huggingface_hub import HfApi, hf_hub_download

if not __package__:
    sys.path.append(str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr
from omokage.core.models.catalog import Model, manifest

ROOT = Path(__file__).resolve().parents[1]


def local_file(path: Path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"size": path.stat().st_size, "sha256": digest}


def files(model: Model, local: bool):
    external = model.external or {}
    entries = {}
    if not local and any(name not in external for name in model.files):
        info = HfApi().model_info(model.repo, revision=model.revision, files_metadata=True)
        entries = {entry.rfilename: entry for entry in info.siblings or []}
    for name in model.files:
        if local:
            fields = local_file(model.directory() / name)
        elif name in external:
            url, digest = external[name]
            with urlopen(Request(url, method="HEAD"), timeout=60) as response:
                fields = {"size": int(response.headers["Content-Length"]), "sha256": digest}
        else:
            entry = entries[name]
            if entry.lfs:
                fields = {"size": entry.lfs.size, "sha256": entry.lfs.sha256}
            else:
                fields = local_file(Path(hf_hub_download(model.repo, name, revision=model.revision)))
        yield {"path": name, **fields}


def main():
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("models", nargs="*", help=tr("Model IDs or engine families (default: the full catalogue)"))
    parser.add_argument("--local", action="store_true", help=tr("Hash installed files offline"))
    parser.add_argument("--out", type=Path, default=ROOT / "dist/model-manifests")
    args = parser.parse_args()
    catalog = manifest()[0]
    selected = {}
    for key in args.models:
        matches = {m.id: m for m in catalog.values() if key in (m.id, m.family, m.parameters)}
        if not matches:
            parser.error(tr("Unknown model or engine: {key}", key=key))
        selected.update(matches)
    args.out.mkdir(parents=True, exist_ok=True)
    for model in (selected or catalog).values():
        data = {"model": model.id, "repo": model.repo, "revision": model.revision, "files": list(files(model, args.local))}
        output = args.out / f"{model.id}.json"
        output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(output)


if __name__ == "__main__":
    main()
