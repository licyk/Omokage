import json
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field
from starlette.background import BackgroundTask

from omokage.api.access import local
from omokage.api.routers.queue import ManagementTask, manage
from omokage.core.datasets.service import Datasets
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.record import Record

router = APIRouter(prefix="/api/v1")


class Named(Record):
    name: str = Field(min_length=1)


class Annotation(Record):
    caption: str
    reviewed: bool = True


@router.post("/projects", status_code=201)
def project(body: Named, request: Request) -> dict:
    key = uuid4().hex
    with request.app.state.datasets.db() as db:
        db.execute("INSERT INTO projects VALUES(?,?)", (key, body.name))
    return {"id": key, "name": body.name}


@router.get("/projects")
def projects(request: Request) -> list[dict]:
    with request.app.state.datasets.db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM projects ORDER BY name")]


@router.post("/projects/{project_id}/datasets", status_code=201)
def dataset(project_id: str, body: Named, request: Request) -> dict:
    key = uuid4().hex
    with request.app.state.datasets.db() as db:
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, tr("Unknown project"))
        db.execute("INSERT INTO datasets VALUES(?,?,?)", (key, project_id, body.name))
    return {"id": key, "project": project_id, "name": body.name}


@router.get("/projects/{project_id}/datasets")
def datasets(project_id: str, request: Request) -> list[dict]:
    with request.app.state.datasets.db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM datasets WHERE project=? ORDER BY name", (project_id,))]


@router.get("/datasets")
def all_datasets(request: Request) -> list[dict]:
    with request.app.state.datasets.db() as db:
        rows = db.execute(
            """SELECT d.id,d.name,d.project,p.name AS project_name,count(s.id) AS samples,
            coalesce(sum(s.reviewed),0) AS reviewed,coalesce(sum(s.excluded),0) AS excluded
            FROM datasets d LEFT JOIN projects p ON p.id=d.project LEFT JOIN samples s ON s.dataset=d.id
            GROUP BY d.id ORDER BY d.name"""
        )
        return [dict(r) for r in rows]


@router.post("/datasets/{dataset_id}/samples", status_code=201)
def upload(dataset_id: str, image: UploadFile, request: Request) -> dict:
    try:
        return request.app.state.datasets.add_image(dataset_id, image.filename or "image", image.file)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/datasets/{dataset_id}/samples")
def samples(dataset_id: str, request: Request, reviewed: bool = False) -> list[dict]:
    try:
        return request.app.state.datasets.samples(dataset_id, reviewed)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc


@router.put("/samples/{sample_id}")
def review(sample_id: str, body: Annotation, request: Request) -> dict:
    if body.reviewed and not body.caption.strip():
        raise HTTPException(422, tr("A reviewed caption must contain text"))
    with request.app.state.datasets.db() as db:
        if not db.execute("UPDATE samples SET caption=?,reviewed=? WHERE id=?", (body.caption, body.reviewed, sample_id)).rowcount:
            raise HTTPException(404, tr("Unknown sample"))
    return body.model_dump()


@router.get("/samples/{sample_id}/image")
def sample_image(sample_id: str, request: Request) -> FileResponse:
    data: Datasets = request.app.state.datasets
    with data.db() as db:
        row = db.execute("SELECT name FROM samples WHERE id=?", (sample_id,)).fetchone()
    if not row:
        raise HTTPException(404, tr("Unknown sample"))
    return FileResponse(data.images / sample_id, filename=row["name"])


@router.get("/datasets/{dataset_id}/export")
def export(dataset_id: str, request: Request, reviewed: bool = True) -> FileResponse:
    try:
        path: Path = request.app.state.datasets.export(dataset_id, reviewed)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc
    return FileResponse(path, filename=f"{dataset_id}.zip", background=BackgroundTask(path.unlink))


@router.patch("/projects/{project_id}")
def rename_project(project_id: str, body: Named, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        if not db.execute("UPDATE projects SET name=? WHERE id=?", (body.name, project_id)).rowcount:
            raise HTTPException(404, tr("Unknown project"))
    return {"id": project_id, "name": body.name}


@router.patch("/datasets/{dataset_id}")
def rename_dataset(dataset_id: str, body: Named, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        if not db.execute("UPDATE datasets SET name=? WHERE id=?", (body.name, dataset_id)).rowcount:
            raise HTTPException(404, tr("Unknown dataset"))
    return {"id": dataset_id, "name": body.name}


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        if db.execute("SELECT 1 FROM datasets WHERE project=?", (project_id,)).fetchone():
            raise HTTPException(409, tr("Remove the project's datasets first"))
        if not db.execute("DELETE FROM projects WHERE id=?", (project_id,)).rowcount:
            raise HTTPException(404, tr("Unknown project"))
    return {"removed": project_id}


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, request: Request) -> dict:
    data: Datasets = request.app.state.datasets
    with data.db() as db:
        if db.execute("SELECT 1 FROM training WHERE dataset=?", (dataset_id,)).fetchone():
            raise HTTPException(409, tr("Remove the dataset's training jobs first"))
        files = [data.images / r[0] for r in db.execute("SELECT id FROM samples WHERE dataset=?", (dataset_id,))]
        db.execute("DELETE FROM samples WHERE dataset=?", (dataset_id,))
        if not db.execute("DELETE FROM datasets WHERE id=?", (dataset_id,)).rowcount:
            raise HTTPException(404, tr("Unknown dataset"))
    for file in files:
        file.unlink(missing_ok=True)
    return {"removed": dataset_id}


@router.delete("/samples/{sample_id}")
def delete_sample(sample_id: str, request: Request) -> dict:
    data: Datasets = request.app.state.datasets
    with data.db() as db:
        if db.execute("SELECT 1 FROM training JOIN samples USING(dataset) WHERE samples.id=? AND status IN ('queued','running')", (sample_id,)).fetchone():
            raise HTTPException(409, tr("Job is active"))
        if not db.execute("DELETE FROM samples WHERE id=?", (sample_id,)).rowcount:
            raise HTTPException(404, tr("Unknown sample"))
    (data.images / sample_id).unlink(missing_ok=True)
    return {"removed": sample_id}


@router.post("/datasets/{dataset_id}/outputs", status_code=201)
def add_output(dataset_id: str, run_id: str, item: int, request: Request) -> dict:
    data: Datasets = request.app.state.datasets
    with data.db() as db:
        row = db.execute("SELECT folder,result FROM jobs JOIN items ON jobs.id=items.run_id WHERE NOT hidden AND jobs.id=? AND item_id=?", (run_id, item)).fetchone()
    if not row or (result := json.loads(row["result"]))["type"] != "item.result":
        raise HTTPException(404, tr("No saved job output for this image"))
    try:
        with (request.app.state.jobs.root / row["folder"] / str(item)).open("rb") as source:
            if "licence" not in result:
                from omokage.core.models.catalog import manifest
                from omokage.core.models.plugins import descriptor

                model = manifest()[0].get(result["model"])
                if model:
                    result.update(licence=model.license or "", training_excludes=descriptor(model.parameters).get("training_excludes", []))
            return data.add_image(
                dataset_id,
                result["name"],
                source,
                result["text"],
                origin=f"output:{run_id}/{item}",
                licence=result.get("licence", ""),
                training_excludes=result.get("training_excludes", []),
            )
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc


@router.post("/datasets/{dataset_id}/import", dependencies=[Depends(local)])
def import_folder(dataset_id: str, path: str, request: Request) -> dict:
    try:
        return request.app.state.datasets.import_folder(dataset_id, Path(path))
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/datasets/{dataset_id}/check")
def check_images(dataset_id: str, request: Request) -> dict:
    try:
        return request.app.state.datasets.check_images(dataset_id)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc


@router.get("/datasets/{dataset_id}/rows")
def rows(dataset_id: str, request: Request, query: str = "", issue: str = "", offset: int = Query(0, ge=0), limit: int = Query(50, ge=0, le=500)) -> dict:
    try:
        return request.app.state.datasets.rows(dataset_id, query, issue, offset, limit)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc


@router.put("/datasets/{dataset_id}/exclusion")
def exclude(dataset_id: str, ids: list[str], request: Request, excluded: bool) -> dict:
    with request.app.state.datasets.db() as db:
        changed = db.execute("UPDATE samples SET excluded=? WHERE dataset=? AND id IN (SELECT value FROM json_each(?))", (excluded, dataset_id, json.dumps(ids))).rowcount
    return {"updated": changed}


@router.get("/datasets/{dataset_id}/duplicates")
def duplicates(dataset_id: str, request: Request) -> list[dict]:
    data = request.app.state.datasets
    with data.db() as db:
        for (sample,) in db.execute("SELECT id FROM samples WHERE dataset=? AND sha256 IS NULL", (dataset_id,)).fetchall():
            if (data.images / sample).is_file():
                data.sample_digest(db, sample, None)
        rows = db.execute(
            """SELECT sha256,json_group_array(json_object('id',id,'name',name)) AS members FROM samples
            WHERE dataset=? AND sha256 IS NOT NULL GROUP BY sha256 HAVING count(*)>1""",
            (dataset_id,),
        )
        return [{"sha256": sha, "samples": json.loads(members)} for sha, members in rows]


@router.get("/datasets/{dataset_id}/report")
def report(dataset_id: str, request: Request, query: str = "", issue: str = "", offset: int = Query(0, ge=0), limit: int = Query(50, ge=0, le=500)) -> dict:
    try:
        return request.app.state.datasets.page(dataset_id, query, issue, offset, limit)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc


@router.post("/datasets/{dataset_id}/outputs/batch")
def batch_outputs(dataset_id: str, ids: list[tuple[str, int]], request: Request) -> dict:
    added, errors = [], []
    for run, item in dict.fromkeys(ids):
        try:
            add_output(dataset_id, run, item, request)
            added.append((run, item))
        except HTTPException as exc:
            errors.append(str(exc.detail))
    return {"added": added, "errors": errors}


@router.post("/datasets/{dataset_id}/samples/delete")
def delete_samples(dataset_id: str, ids: list[str], request: Request) -> dict:
    data = request.app.state.datasets
    with data.db() as db:
        if db.execute("SELECT 1 FROM training WHERE dataset=? AND status IN ('queued','running')", (dataset_id,)).fetchone():
            raise HTTPException(409, tr("Job is active"))
        removed = [key for key in dict.fromkeys(ids) if db.execute("DELETE FROM samples WHERE dataset=? AND id=?", (dataset_id, key)).rowcount]
    for key in removed:
        (data.images / key).unlink(missing_ok=True)
    return {"removed": removed}


@router.post("/datasets/{dataset_id}/prepare", status_code=202)
def prepare_dataset(dataset_id: str, body: Options, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        if not db.execute("SELECT 1 FROM datasets WHERE id=?", (dataset_id,)).fetchone():
            raise HTTPException(404, tr("Unknown dataset"))
    return manage(ManagementTask(kind="dataset_prepare", dataset=dataset_id, options=body), request)


class CandidateRequest(Record):
    samples: list[str] = Field(min_length=1)
    options: Options
    incremental: bool = False


@router.post("/datasets/{dataset_id}/candidates/plan")
def candidate_plan(dataset_id: str, body: CandidateRequest, request: Request) -> dict:
    try:
        return request.app.state.datasets.candidate_plan(dataset_id, body.samples, body.options, request.app.state.service)[1]
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(404, tr("Unknown sample")) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/datasets/{dataset_id}/candidates", status_code=202)
def generate_candidates(dataset_id: str, body: CandidateRequest, request: Request) -> dict:
    try:
        data = request.app.state.datasets
        if body.incremental:
            inputs, counts = data.candidate_plan(dataset_id, body.samples, body.options, request.app.state.service)
            if not inputs:
                return {"run_id": None, **counts}
        else:
            inputs = data.selected_inputs(dataset_id, body.samples)
        run = request.app.state.jobs.submit(body.options, inputs)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(404, tr("Unknown sample")) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"run_id": run.id}


@router.get("/samples/{sample_id}/candidates")
def candidates(sample_id: str, request: Request) -> list[dict]:
    return request.app.state.datasets.candidates(sample_id)


@router.post("/samples/{sample_id}/candidates/{run_id}/{item}/adopt")
def adopt_candidate(sample_id: str, run_id: str, item: int, request: Request) -> dict:
    try:
        return request.app.state.datasets.adopt(sample_id, run_id, item)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown output")) from exc
