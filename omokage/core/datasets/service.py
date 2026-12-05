"""Persistent image collections and reviewed annotations used by training and export."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event
from typing import BinaryIO
from uuid import uuid4
from zipfile import ZipFile

from PIL import Image

from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService, candidate_signature
from omokage.core.models.library import digest


class Datasets:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.images = path.parent / "dataset-images"
        self.images.mkdir(exist_ok=True)

    @contextmanager
    def db(self) -> Generator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def add_image(self, dataset: str, name: str, source: BinaryIO, caption: str = "", *, origin: str = "", licence: str = "", training_excludes: list[str] | None = None) -> dict:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM datasets WHERE id=?", (dataset,)).fetchone():
                raise KeyError(dataset)
            try:
                with Image.open(source) as image:
                    extension = (image.format or "png").lower()
                    image.verify()
            except (OSError, Image.DecompressionBombError) as exc:
                raise ValueError(tr("Invalid image")) from exc
            source.seek(0)
            sample = uuid4().hex
            dest = self.images / sample
            try:
                with dest.open("xb") as out:
                    fingerprint = hashlib.sha256()
                    while chunk := source.read(1024 * 1024):
                        out.write(chunk)
                        fingerprint.update(chunk)
                    size = out.tell()
                name = Path(name.replace("\\", "/")).name or "image"
                if Path(name).suffix.lower() in ("", ".txt"):
                    name += "." + extension
                db.execute(
                    "INSERT INTO samples(id,dataset,name,caption,reviewed,source,licence,training_excludes,size,sha256) VALUES(?,?,?,?,0,?,?,?,?,?)",
                    (sample, dataset, name, caption, origin or name, licence, json.dumps(training_excludes or []), size, fingerprint.hexdigest()),
                )
            except BaseException:
                dest.unlink(missing_ok=True)
                raise
        return {"id": sample, "name": name, "caption": caption, "reviewed": False}

    def sample_digest(self, db: sqlite3.Connection, sample: str, sha: str | None) -> str:
        if sha:
            return sha
        value = digest(self.images / sample)
        db.execute("UPDATE samples SET sha256=? WHERE id=?", (value, sample))
        return value

    def source(self, sample: str) -> Input:
        with self.db() as db:
            row = db.execute("SELECT name,sha256 FROM samples WHERE id=?", (sample,)).fetchone()
            path = self.images / sample
            if not row or not path.is_file():
                raise KeyError(sample)
            return Input(row["name"], path, sample_id=sample, sha256=self.sample_digest(db, sample, row["sha256"]))

    def samples(self, dataset: str, reviewed: bool = False) -> list[dict]:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM datasets WHERE id=?", (dataset,)).fetchone():
                raise KeyError(dataset)
            return [
                dict(r)
                | {
                    "annotation": json.loads(r["annotation"]) if r["annotation"] else None,
                    "reviewed": bool(r["reviewed"]),
                    "excluded": bool(r["excluded"]),
                    "training_excludes": json.loads(r["training_excludes"]),
                }
                for r in db.execute("SELECT * FROM samples WHERE dataset=? AND (NOT ? OR reviewed) ORDER BY rowid", (dataset, reviewed))
            ]

    def training_samples(self, dataset: str) -> tuple[list[dict], int]:
        reviewed = self.samples(dataset, reviewed=True)
        return [s for s in reviewed if not s["excluded"]], len(reviewed)

    def prepare(self, key: str, options: Options, service: InspectService, stop: Event, device: str) -> dict:
        pending = [s for s in self.samples(key) if not s["caption"].strip() and not s["reviewed"]]
        outcome = {"updated": 0, "errors": []}
        if not pending:
            return outcome
        run = service.create(options, [Input(s["name"], self.images / s["id"], sample_id=s["id"], sha256=s["sha256"]) for s in pending])
        run.device = run.device or device
        run.stop = stop
        outcome["run_id"] = run.id
        with self.db() as db:
            for event in service.events(run):
                if event["type"] == "item.result":
                    sample = pending[event["item_id"]]
                    annotation = {k: event[k] for k in ("run_id", "item_id", "model", "revision", "licence")}
                    restrictions = list(dict.fromkeys(sample["training_excludes"] + event["training_excludes"]))
                    with db:
                        outcome["updated"] += db.execute(
                            "UPDATE samples SET caption=?,annotation=?,training_excludes=? WHERE id=? AND reviewed=0 AND trim(caption)=''",
                            (event["text"], json.dumps(annotation), json.dumps(restrictions), sample["id"]),
                        ).rowcount
                elif event["type"] == "item.error":
                    outcome["errors"].append({"id": pending[event["item_id"]]["id"], "message": event["message"]})
                elif event["type"] == "run.error":
                    raise RuntimeError(event["message"])
        return outcome

    def export(self, dataset: str, reviewed: bool) -> Path:
        samples = self.samples(dataset, reviewed)
        with NamedTemporaryFile(suffix=".zip", delete=False, dir=self.path.parent) as out:
            path = Path(out.name)
        try:
            with ZipFile(path, "w") as archive:
                for row in samples:
                    name = row["id"] + "/" + row["name"]
                    archive.write(self.images / row["id"], name)
                    archive.writestr(os.path.splitext(name)[0] + ".txt", row["caption"])
            return path
        except BaseException:
            path.unlink()
            raise

    def import_folder(self, key: str, folder: Path) -> dict:
        if not folder.is_dir():
            raise ValueError(tr("Dataset folder does not exist"))
        self.samples(key)
        added, warnings = [], []
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tiff"} or not path.is_file():
                continue
            sidecar = next((f for ext in (".txt", ".caption") if (f := path.with_suffix(ext)).is_file()), None)
            try:
                caption = sidecar.read_text(encoding="utf-8-sig").strip() if sidecar else ""
                with path.open("rb") as stream:
                    added.append(self.add_image(key, path.name, stream, caption)["id"])
            except (ValueError, OSError) as exc:
                warnings.append({"name": path.name, "message": str(exc)})
        return {"added": added, "warnings": warnings}

    def check_images(self, key: str) -> dict:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM datasets WHERE id=?", (key,)).fetchone():
                raise KeyError(key)
            rows = db.execute("SELECT id,image_missing FROM samples WHERE dataset=?", (key,)).fetchall()
            changes = []
            missing = 0
            for sample, previous in rows:
                absent = not (self.images / sample).is_file()
                missing += absent
                if absent != previous:
                    changes.append((absent, sample))
            db.executemany("UPDATE samples SET image_missing=? WHERE id=?", changes)
            return {"checked": len(rows), "missing": missing}

    def rows(self, key: str, query: str, issue: str, offset: int, limit: int) -> dict:
        where = "dataset=?"
        args = [key]
        if query:
            where += " AND instr(casefold(name || ' ' || caption), ?) > 0"
            args.append(query.casefold())
        if issue == "unreviewed":
            where += " AND reviewed=0"
        elif issue == "missing_image":
            where += " AND image_missing=1"
        elif issue == "excluded":
            where += " AND excluded=1"
        elif issue == "empty_caption":
            where += " AND trim(caption)=''"
        with self.db() as db:
            if not db.execute("SELECT 1 FROM datasets WHERE id=?", (key,)).fetchone():
                raise KeyError(key)
            if query:
                db.create_function("casefold", 1, str.casefold)
            total = db.execute(f"SELECT count(*) FROM samples WHERE {where}", args).fetchone()[0]
            rows = db.execute(f"SELECT id,name,caption,reviewed,excluded,image_missing FROM samples WHERE {where} ORDER BY rowid LIMIT ? OFFSET ?", [*args, limit, offset])
            return {
                "total": total,
                "rows": [
                    dict(row) | {"reviewed": bool(row["reviewed"]), "excluded": bool(row["excluded"]), "issues": ["missing_image"] if row["image_missing"] else []} for row in rows
                ],
            }

    def page(self, key: str, query: str, issue: str, offset: int, limit: int) -> dict:
        rows = self.samples(key)
        found = []
        counts = {"missing_image": 0, "empty_caption": 0, "unreviewed": 0}
        for row in rows:
            issues = []
            if not (self.images / row["id"]).is_file():
                issues.append("missing_image")
            if not row["caption"].strip():
                issues.append("empty_caption")
            if not row["reviewed"]:
                issues.append("unreviewed")
            for flag in issues:
                counts[flag] += 1
            if (not issue or issue in issues) and query.casefold() in (row["name"] + " " + row["caption"]).casefold():
                found.append(row | {"issues": issues})
        return {"total": len(found), "issues": counts, "rows": found[offset : offset + limit]}

    def selected_inputs(self, dataset: str, selected: list[str]) -> list[Input]:
        ids = list(dict.fromkeys(selected))
        with self.db() as db:
            rows = db.execute(
                "SELECT samples.id,name,sha256 FROM json_each(?) j JOIN samples ON samples.id=j.value WHERE dataset=? ORDER BY j.key",
                (json.dumps(ids), dataset),
            ).fetchall()
            if len(rows) != len(ids):
                raise KeyError(dataset)
            return [Input(row["name"], self.images / row["id"], sample_id=row["id"], sha256=self.sample_digest(db, row["id"], row["sha256"])) for row in rows]

    def candidate_plan(self, dataset: str, selected: list[str], options: Options, service: InspectService) -> tuple[list[Input], dict]:
        inputs = self.selected_inputs(dataset, selected)
        with self.db() as db:
            run = service.prepare(options, [], db)
            signature = candidate_signature(run.model.revision, run.resolved_options(), run.options._remote[0] if run.options._remote else None)
            previous = db.execute(
                """SELECT s.sample,s.signature FROM run_samples s JOIN items i USING(run_id,item_id)
                WHERE s.sample IN (SELECT value FROM json_each(?)) AND i.hidden=0 AND json_extract(i.result,'$.type')='item.result'""",
                (json.dumps(selected),),
            )
            known: dict[str, set] = {}
            for sample, fingerprint in previous:
                known.setdefault(sample, set()).add(fingerprint)
        counts = {"missing": 0, "stale": 0, "current": 0}
        todo = []
        for image in inputs:
            history = known.get(image.sample_id or "", set())
            state = "current" if signature + ":" + (image.sha256 or "") in history else "stale" if history else "missing"
            counts[state] += 1
            if state != "current":
                todo.append(image)
        return todo, counts

    def candidates(self, sample: str) -> list[dict]:
        with self.db() as db:
            rows = db.execute(
                """SELECT run_id,item_id,json_extract(i.result,'$.model') AS model,json_extract(i.result,'$.revision') AS revision,
                json_extract(i.result,'$.text') AS text,json_extract(i.result,'$.tags') AS tags FROM run_samples s JOIN items i USING(run_id,item_id)
                WHERE s.sample=? AND NOT i.hidden AND json_extract(i.result,'$.type')='item.result' ORDER BY i.rowid DESC""",
                (sample,),
            )
            return [dict(row) | {"tags": json.loads(row["tags"]) if row["tags"] else []} for row in rows]

    def adopt(self, sample: str, run: str, item: int) -> dict:
        with self.db() as db:
            row = db.execute(
                """SELECT i.result,p.training_excludes FROM run_samples s JOIN items i USING(run_id,item_id) JOIN samples p ON p.id=s.sample
                WHERE s.sample=? AND s.run_id=? AND s.item_id=? AND NOT i.hidden AND json_extract(i.result,'$.type')='item.result'""",
                (sample, run, item),
            ).fetchone()
            if not row:
                raise KeyError(sample)
            result = json.loads(row["result"])
            annotation = {k: result[k] for k in ("run_id", "item_id", "model", "revision", "licence")}
            restrictions = list(dict.fromkeys(json.loads(row["training_excludes"]) + result.get("training_excludes", [])))
            db.execute(
                "UPDATE samples SET caption=?, reviewed=1, annotation=?, training_excludes=? WHERE id=?", (result["text"], json.dumps(annotation), json.dumps(restrictions), sample)
            )
            return {"caption": result["text"], "annotation": annotation, "reviewed": True}
