import json
import sqlite3
from contextlib import closing
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field

from omokage.api.parameters import PageSize
from omokage.core.events import OutputsChanged
from omokage.core.i18n import tr
from omokage.core.record import Record

router = APIRouter(prefix="/api/v1")


@router.get("/outputs")
def outputs(request: Request, query: str = "", model: str = "", favourite: bool = False, limit: PageSize = 50, offset: int = 0, before: int | None = None) -> list[dict]:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            """
            SELECT i.rowid AS cursor,i.run_id,i.item_id,r.model,coalesce(i.title,json_extract(result,'$.name')) AS name,
              json_extract(result,'$.text') AS text,json_extract(result,'$.backend') AS backend,
              json_extract(result,'$.compute_device') AS compute_device,json_extract(result,'$.timings') AS timings,
              f.id IS NOT NULL AS favourite, EXISTS(SELECT 1 FROM jobs WHERE id=i.run_id) AS has_input
            FROM items i JOIN runs r ON r.id=i.run_id LEFT JOIN favourites f ON f.id=i.run_id AND f.item=i.item_id
            WHERE i.rowid < coalesce(?,9223372036854775807) AND NOT hidden AND json_extract(result,'$.type')='item.result' AND (?='' OR r.model=?)
              AND (NOT ? OR f.id IS NOT NULL) AND (?='' OR instr(lower(json_extract(result,'$.text')),lower(?))>0)
            ORDER BY i.rowid DESC LIMIT ? OFFSET ?""",
            (before, model, model, favourite, query, query, limit, offset),
        )
        return [
            dict(row) | {"timings": json.loads(row["timings"]) if row["timings"] else None, "favourite": bool(row["favourite"]), "has_input": bool(row["has_input"])}
            for row in rows
        ]


@router.get("/outputs/{run_id}/{item}")
def detail(run_id: str, item: int, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        row = db.execute("SELECT result,title FROM items WHERE run_id=? AND item_id=? AND NOT hidden", (run_id, item)).fetchone()
    if not row:
        raise HTTPException(404, tr("Unknown output"))
    result = json.loads(row["result"])
    if row["title"]:
        result["name"] = row["title"]
    return result


@router.put("/outputs/{run_id}/{item}/favourite")
def mark(run_id: str, item: int, value: bool, request: Request) -> dict:
    with closing(sqlite3.connect(request.app.state.service.path)) as db, db:
        if not db.execute("SELECT 1 FROM items WHERE NOT hidden AND run_id=? AND item_id=?", (run_id, item)).fetchone():
            raise HTTPException(404, tr("Unknown output"))
        db.execute("INSERT OR IGNORE INTO favourites VALUES(?,?)" if value else "DELETE FROM favourites WHERE id=? AND item=?", (run_id, item))
    return {"favourite": value}


@router.post("/outputs/export")
def export(ids: list[tuple[str, int]], request: Request) -> JSONResponse:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        rows = [
            json.loads(row[0])
            for key in ids
            for row in db.execute("SELECT CASE WHEN title IS NULL THEN result ELSE json_set(result,'$.name',title) END FROM items WHERE NOT hidden AND run_id=? AND item_id=?", key)
        ]
    return JSONResponse(rows, headers={"Content-Disposition": 'attachment; filename="omokage-results.json"'})


@router.get("/outputs/{run_id}/{item}/request")
def output_request(run_id: str, item: int, request: Request) -> dict:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        row = db.execute(
            "SELECT options,json_extract(result,'$.name'),EXISTS(SELECT 1 FROM jobs WHERE id=r.id),json_type(result,'$.raw') IS NOT NULL FROM items i JOIN runs r ON r.id=i.run_id WHERE NOT i.hidden AND i.run_id=? AND i.item_id=?",
            (run_id, item),
        ).fetchone()
    if not row:
        raise HTTPException(404, tr("Unknown output"))
    return {"options": json.loads(row[0]), "name": row[1], "has_input": bool(row[2]), "has_scores": bool(row[3])}


@router.get("/outputs/{run_id}/{item}/input")
def retained_input(run_id: str, item: int, request: Request) -> FileResponse:
    try:
        image = request.app.state.jobs.source(run_id, item)
    except KeyError as exc:
        raise HTTPException(404, tr("No saved job inputs")) from exc
    return FileResponse(image.source, filename=image.name)


@router.patch("/outputs/{run_id}/{item}")
def rename_output(run_id: str, item: int, name: str, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        if not db.execute("UPDATE items SET title=? WHERE run_id=? AND item_id=? AND NOT hidden", (name, run_id, item)).rowcount:
            raise HTTPException(404, tr("Unknown output"))
    return {"name": name}


@router.post("/outputs/delete")
def delete_outputs(ids: list[tuple[str, int]], request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        updated = db.executemany("UPDATE items SET hidden=1 WHERE run_id=? AND item_id=? AND NOT hidden", ids).rowcount
        db.executemany("DELETE FROM favourites WHERE id=? AND item=?", ids)
    return {"removed": updated}


@router.post("/outputs/zip")
def zip_outputs(ids: list[tuple[str, int]], request: Request) -> FileResponse:
    from pathlib import Path
    from tempfile import NamedTemporaryFile
    from zipfile import ZipFile

    from starlette.background import BackgroundTask

    with NamedTemporaryFile(suffix=".zip", delete=False) as stream:
        path = Path(stream.name)
    try:
        with ZipFile(path, "w") as archive, request.app.state.datasets.db() as db:
            for index, key in enumerate(dict.fromkeys(ids)):
                row = db.execute("SELECT result,title FROM items WHERE run_id=? AND item_id=? AND NOT hidden", key).fetchone()
                if row:
                    result = json.loads(row[0])
                    result["name"] = row[1] or result["name"]
                    stem = Path((result["name"]).replace("\\", "/")).stem or "image"
                    archive.writestr(f"{index}/{stem}.txt", result.get("text", ""))
                    archive.writestr(f"{index}/result.json", json.dumps(result, ensure_ascii=False))
        return FileResponse(path, filename="outputs.zip", background=BackgroundTask(path.unlink))
    except BaseException:
        path.unlink(missing_ok=True)
        raise


class Refilter(Record):
    params: dict = Field(default_factory=dict)
    postprocess: dict = Field(default_factory=dict)
    save: bool = False


@router.post("/outputs/{run_id}/{item}/refilter")
def refilter_output(run_id: str, item: int, body: Refilter, request: Request) -> dict:
    from omokage.core.inference.refilter import refilter
    from omokage.core.inference.service import candidate_signature

    with request.app.state.datasets.db() as db:
        row = db.execute(
            """SELECT result,title,options FROM items i JOIN runs r ON r.id=i.run_id
            WHERE i.run_id=? AND item_id=? AND NOT hidden AND json_extract(result,'$.type')='item.result'""",
            (run_id, item),
        ).fetchone()
        if not row:
            raise HTTPException(404, tr("Unknown output"))
        result = json.loads(row["result"])
        try:
            changed, options = refilter(result, json.loads(row["options"]), body.params, body.postprocess)
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if not body.save:
            return changed
        if not changed["text"].strip():
            raise HTTPException(422, tr("A reviewed caption must contain text"))
        key = uuid4().hex
        derived = result | changed | {"run_id": key, "item_id": 0, "seq": 1, "name": row["title"] or result["name"], "derived_from": {"run": run_id, "item": item}}
        for field in ("timings", "sidecar", "write_status", "sidecar_sha256", "sidecar_size"):
            derived.pop(field, None)
        db.execute("INSERT INTO runs(id,status,model,total,options) VALUES(?,'completed',?,1,?)", (key, result["model"], json.dumps(options)))
        db.execute("INSERT INTO items(run_id,item_id,result) VALUES(?,0,?)", (key, json.dumps(derived)))
        signature = candidate_signature(result["revision"], options, result.get("remote"))
        db.execute(
            """INSERT INTO run_samples(run_id,item_id,sample,signature)
            SELECT ?,0,s.sample,? || substr(s.signature,instr(s.signature,':')) FROM run_samples s
            WHERE s.run_id=? AND s.item_id=?""",
            (key, signature, run_id, item),
        )
    request.app.state.service.config.events.publish(OutputsChanged(path=f"outputs/{key}"))
    return changed | {"run_id": key, "item_id": 0}
