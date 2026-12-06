import json
import sqlite3
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, HTTPException, Request

from omokage.api.parameters import PageSize
from omokage.api.routers.jobs import retry
from omokage.api.routers.operations import Operation
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.jobs.service import Jobs
from omokage.core.record import Record

router = APIRouter(prefix="/api/v1")


@router.get("/queue")
def queue(request: Request, kind: str = "", active: bool = False, limit: PageSize = 100, offset: int = 0) -> list[dict]:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row) | {"resources": json.loads(row["resources"])}
            for row in db.execute(
                """SELECT s.id,s.kind,s.model,s.status,s.waiting_for,s.priority,s.error,s.resources,s.created_at,s.started_at,s.finished_at,s.origin,s.step AS current_stage,coalesce(r.total,json_extract(t.options,'$.steps')) AS total,
                       CASE WHEN s.status IN ('waiting','queued','running') AND s.kind='inspect'
                            THEN (SELECT count(*) FROM items WHERE run_id=s.id)
                            WHEN s.status IN ('waiting','queued','running') AND s.kind='train'
                            THEN (SELECT coalesce(max(step),0) FROM training_steps WHERE job=s.id) END AS step
                   FROM scheduled s LEFT JOIN runs r ON r.id=s.id LEFT JOIN training t ON t.id=s.id
                   WHERE (?='' OR s.kind=?) AND (NOT ? OR s.status IN ('waiting','queued','running')) ORDER BY s.rowid DESC LIMIT ? OFFSET ?""",
                (kind, kind, active, limit, offset),
            )
        ]


@router.post("/queue/{key}/control")
def control(key: str, request: Request, priority: int | None = None, cancel: bool = False, run_anyway: bool = False) -> dict:
    try:
        request.app.state.jobs.scheduler.control(key, priority=priority, cancel=cancel, force=run_anyway)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown job")) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"id": key}


@router.post("/queue/{key}/retry", status_code=202)
def retry_scheduled(key: str, request: Request, failed_only: bool = False) -> dict:
    from omokage.api.routers.models import profile
    from omokage.core.training.service import TrainOptions

    with request.app.state.datasets.db() as db:
        row = db.execute("SELECT kind,model,status,request FROM scheduled WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, tr("Unknown job"))
        if row["status"] in ("queued", "waiting", "running"):
            raise HTTPException(409, tr("Job is active"))
        if row["kind"] == "inspect":
            return {"id": retry(key, request, failed_only)["run_id"]}
        if failed_only:
            raise HTTPException(422, tr("Only image jobs support retrying unsuccessful inputs"))
        try:
            if row["kind"] == "train":
                saved = db.execute("SELECT options FROM training WHERE id=?", (key,)).fetchone()
                if not saved:
                    raise HTTPException(404, tr("Unknown training job"))
                task = json.loads(row["request"] or "{}")
                if experiment := task.get("experiment"):
                    rerun = request.app.state.experiments.run(experiment, "register" if task.get("register") else "fit", True, task.get("stages") or None)
                    job = rerun["job"]
                else:
                    job = request.app.state.training.submit(TrainOptions.model_validate_json(saved[0]), register_output=task.get("register", True))
            elif row["kind"] in ("asset_download", "model_import", "engine_op", "download_batch", "dataset_prepare"):
                saved = db.execute("SELECT request FROM scheduled WHERE id=?", (key,)).fetchone()[0]
                job = manage(ManagementTask.model_validate_json(saved), request)["id"]
            else:
                progress, _ = request.app.state.service.manager.downloads.start(profile(row["model"]))
                job = progress.job_id
        except (KeyError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
    return {"id": job}


@router.get("/workbench/counts")
def workbench_counts(request: Request) -> dict:
    state = request.app.state
    return {"active": len(state.jobs.scheduler.active), "resident": len(state.service.manager.status())}


@router.get("/queue/{key}")
def queued_job(key: str, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        row = db.execute("SELECT * FROM scheduled WHERE id=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, tr("Unknown job"))
    return dict(row) | {k: json.loads(row[k]) if row[k] else None for k in ("request", "result", "resources")}


class ManagementTask(Record):
    kind: Literal["asset_download", "model_import", "engine_op", "download_batch", "dataset_prepare"]
    models: list[str] = []
    assets: list[str] = []
    dataset: str = ""
    options: Options = Options()
    model: str = ""
    path: str = ""
    sha256: str = ""
    name: str = ""
    operation: Operation = Operation()


@router.post("/queue/manage", status_code=202)
def manage(body: ManagementTask, request: Request) -> dict:
    from threading import Event
    from uuid import uuid4

    from omokage.api.access import local
    from omokage.api.routers.library import download_asset, import_model
    from omokage.api.routers.operations import operate

    if body.kind in ("model_import", "engine_op", "asset_download"):
        local(request)
    scheduler = request.app.state.jobs.scheduler
    key = uuid4().hex

    stop = Event()
    service = request.app.state.service
    identity = body.model or body.sha256 or body.dataset
    resources = {"io": 1}
    device = ""
    options = body.options
    if body.kind == "dataset_prepare":
        try:
            with request.app.state.datasets.db() as db:
                options = service.resolve_options(body.options, db)
            model, _ = options.resolve()
            destination = service.config.value.destination(model.parameters)
            device = "remote:" + model.parameters if destination else service.manager.device(model, options)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        resources = {"inference": 1, device: 1, "engine:" + model.parameters: 1}
    elif body.kind == "engine_op":
        resources = {"inference": 1}

    def work() -> dict:
        scheduler.log(key, body.kind, step=True)
        if body.kind == "dataset_prepare":
            return request.app.state.datasets.prepare(body.dataset, options, service, stop, device)
        if body.kind == "download_batch":
            from omokage.api.routers.models import profile
            from omokage.core.models.downloads import Progress, install
            from omokage.core.models.plugins import enabled

            completed = []
            config = service.config.value
            for name in dict.fromkeys(body.models):
                if stop.is_set():
                    break
                model = profile(name)
                enabled(model.parameters, config.engines.get(model.parameters, {}), model.template or model.id)
                scheduler.log(key, name, step=True)
                progress = Progress(name, len(model.files))
                progress.stop = stop
                install(model, progress, tuple(config.download_sources))
                completed.append(name)
            for sha in dict.fromkeys(body.assets):
                if stop.is_set():
                    break
                scheduler.log(key, sha, step=True)
                download_asset(sha, request)
                completed.append(sha)
            return {"completed": completed}
        if body.kind == "asset_download":
            return download_asset(body.sha256, request)
        if body.kind == "model_import":
            return import_model(body.model, body.path)
        return operate(body.model, body.name, body.operation, request)

    scheduler.submit(key, body.kind, identity, resources, options.priority, stop, work, request=body.model_dump(exclude_unset=True))
    return {"id": key}


@router.get("/queue/{key}/log")
def task_log(key: str, request: Request, after: int = 0, limit: PageSize = 100) -> list[dict]:
    with request.app.state.datasets.db() as db:
        return [dict(row) for row in db.execute("SELECT seq,line FROM task_log WHERE job=? AND seq>? ORDER BY seq LIMIT ?", (key, after, limit))]


@router.delete("/queue/{key}/log")
def clear_task_log(key: str, request: Request) -> dict:
    data = request.app.state.datasets
    with data.db() as db:
        row = db.execute("SELECT kind,status FROM scheduled WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, tr("Unknown job"))
        if row["status"] in ("queued", "waiting", "running"):
            raise HTTPException(409, tr("Job is active"))
        removed = db.execute("DELETE FROM task_log WHERE job=?", (key,)).rowcount
        if row["kind"] == "inspect":
            removed += db.execute("DELETE FROM job_log WHERE id=?", (key,)).rowcount
        elif row["kind"] == "train":
            (data.path.parent / "training" / key / "worker.log").unlink(missing_ok=True)
    return {"removed": removed}


@router.delete("/queue")
@router.delete("/queue/{key}")
def clear_queue(request: Request, key: str = "", status: str = "") -> dict:
    jobs: Jobs = request.app.state.jobs
    with jobs.scheduler.lock, request.app.state.datasets.db() as db:
        rows = db.execute("SELECT id,kind,status FROM scheduled WHERE (?='' OR id=?) AND (?='' OR status=?)", (key, key, status, status)).fetchall()
        if key and not rows:
            raise HTTPException(404, tr("Unknown job"))
        removed = 0
        for job, kind, state in rows:
            if state in ("queued", "waiting", "running"):
                if key:
                    raise HTTPException(409, tr("Job is active"))
                continue
            if kind == "inspect":
                jobs.remove(job)
            else:
                with db:
                    db.execute("DELETE FROM task_log WHERE job=?", (job,))
                    db.execute("DELETE FROM scheduled WHERE id=?", (job,))
            removed += 1
    return {"removed": removed}
