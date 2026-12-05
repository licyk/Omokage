"""Locate moved dataset images, training artifacts and caption exports on demand."""

import json
from collections import defaultdict
from functools import cache
from pathlib import Path

from omokage.core.datasets.service import Datasets
from omokage.core.models.library import copy_file, digest


def reconcile(data: Datasets, roots: list[Path], old: Path | None, new: Path | None, *, fix: bool, prune: bool) -> dict:
    rows = []
    fixed = pruned = 0
    checksum = cache(digest)

    @cache
    def index() -> tuple[dict, dict]:
        names = defaultdict(set)
        sizes = defaultdict(set)
        for root in dict.fromkeys(roots):
            for path in root.rglob("*"):
                names[path.name].add(path)
                if path.is_file():
                    sizes[path.stat().st_size].add(path)
        return names, sizes

    def locate(
        kind: str, key: str, path: Path, *, folder: bool = False, size: int | None = None, sha: str | None = None, expected: Path | None = None, item: int | None = None
    ) -> dict:
        mapped = new / path.relative_to(old) if old and new and path.is_relative_to(old) else None

        def matches(p: Path) -> bool:
            return p.is_dir() if folder else p.is_file() and (size is None or p.stat().st_size == size) and (not sha or checksum(p) == sha)

        candidates = {p for p in (mapped, expected) if p and matches(p)}
        if not candidates:
            names, sizes = index()
            choices = sizes.get(size, ()) if sha and size is not None else names.get(path.name, ())
            candidates = {p for p in choices if matches(p) and (not folder or p.name == key or key in p.parts)}
        row = {"kind": kind, "id": key, "old": str(path), "found": str(next(iter(candidates))) if len(candidates) == 1 else None, "candidates": sorted(map(str, candidates))}
        if item is not None:
            row["item"] = item
        rows.append(row)
        return row

    with data.db() as db:
        for key, dataset, size, sha in db.execute("SELECT id,dataset,size,sha256 FROM samples").fetchall():
            path = data.images / key
            if path.is_file():
                if fix and not sha:
                    db.execute("UPDATE samples SET size=?,sha256=? WHERE id=?", (path.stat().st_size, checksum(path), key))
                continue
            row = locate("sample", key, path, size=size, sha=sha)
            if fix and row["found"]:
                copy_file(Path(row["found"]), path)
                fixed += 1
            elif prune and not row["candidates"]:
                pruned += db.execute(
                    """DELETE FROM samples WHERE id=? AND NOT EXISTS (SELECT 1 FROM training WHERE dataset=? AND status IN ('queued','running'))
                    AND NOT EXISTS (SELECT 1 FROM scheduled WHERE kind='dataset_prepare' AND model=? AND status IN ('queued','running','waiting'))""",
                    (key, dataset, dataset),
                ).rowcount
        for table, field in (("training", "id"), ("training_stages", "job")):
            for key, value in db.execute(f"SELECT {field},artifact FROM {table} WHERE artifact IS NOT NULL AND status NOT IN ('queued','running')").fetchall():
                path = Path(value)
                if path.is_dir():
                    continue
                folder = data.path.parent / "training" / key
                row = locate(table, key, path, folder=True, expected=folder if path.name == key else folder / path.name)
                if fix and row["found"] or prune and not row["candidates"]:
                    db.execute(f"UPDATE {table} SET artifact=? WHERE {field}=? AND artifact=?", (row["found"], key, value))
                    fixed += bool(row["found"])
                    pruned += not row["found"]
        for run, item, raw in db.execute("SELECT run_id,item_id,result FROM items WHERE json_extract(result,'$.sidecar') IS NOT NULL").fetchall():
            result = json.loads(raw)
            path = Path(result["sidecar"])
            if path.is_file():
                continue
            size = result.get("sidecar_size")
            row = locate("sidecar", run, path, size=int(size) if size is not None else None, sha=result.get("sidecar_sha256"), item=item)
            if fix and row["found"]:
                result["sidecar"] = row["found"]
                fixed += 1
            elif prune and not row["candidates"]:
                result.pop("sidecar")
                pruned += 1
            else:
                continue
            db.execute("UPDATE items SET result=? WHERE run_id=? AND item_id=?", (json.dumps(result), run, item))
    return {"files": rows, "fixed": fixed, "pruned": pruned}
