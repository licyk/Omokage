"""Scheduled tasks in one shape for the workbench: image jobs, training, downloads, imports and engine operations."""

import json
import sqlite3
from time import monotonic
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from omokage.api.parameters import PageSize
from omokage.core.i18n import tr
from omokage.core.jobs.models import ACTIVE_STATES, Job, JobLog, JobPage, Transfer

router = APIRouter(prefix="/api/v1")

KINDS = ("inspect", "train", "download", "asset_download", "model_import", "engine_op", "download_batch", "dataset_prepare")
# The rate of a download's bytes, from one listing to the next: job id -> (when, bytes).
_samples: dict[str, tuple[float, int]] = {}


def _model_title(model_id: str) -> str:
    from omokage.core.models.catalog import manifest

    profile = manifest()[0].get(model_id)
    return profile.title if profile else model_id


def _progress(row: sqlite3.Row, db: sqlite3.Connection, downloads: dict[str, dict[str, Any]]) -> tuple[float | None, str | None, Transfer | None]:
    """How far an active task is, and a download's transfer."""
    kind, status, key = row["kind"], row["status"], row["id"]
    if status not in ACTIVE_STATES:
        return None, None, None
    if kind == "inspect":
        total = db.execute("SELECT count(*) FROM items WHERE run_id=?", (key,)).fetchone()[0]
        done = db.execute("SELECT count(*) FROM items WHERE run_id=? AND json_extract(result,'$.type') IN ('item.result','item.error')", (key,)).fetchone()[0]
        # The run's own total is known only while the run row exists; the listing's ``total`` is the run's.
        return ((done / total) if total else None), (f"{done}/{total}" if total else None), None
    if kind == "train":
        step = db.execute("SELECT coalesce(max(step),0) FROM training_steps WHERE job=?", (key,)).fetchone()[0]
        steps = db.execute("SELECT json_extract(options,'$.steps') FROM training WHERE id=?", (key,)).fetchone()
        limit = int(steps[0]) if steps and steps[0] else None
        return ((step / limit) if limit else None), (f"{step}/{limit}" if limit else str(step)), None
    progress = downloads.get(key)
    if progress and progress["status"] == "downloading":
        done_bytes, total_bytes = progress["file_bytes"], progress["file_total"]
        now = monotonic()
        previous = _samples.get(key)
        _samples[key] = (now, done_bytes)
        rate = None
        if previous and now > previous[0] and done_bytes >= previous[1]:
            rate = (done_bytes - previous[1]) / (now - previous[0])
        eta = (total_bytes - done_bytes) / rate if rate and total_bytes else None
        return (
            ((done_bytes / total_bytes) if total_bytes else None),
            progress["file"],
            Transfer(done_bytes=done_bytes, total_bytes=total_bytes, bytes_per_second=rate, eta_seconds=eta),
        )
    return None, (row["step"] if kind != "download" else None), None


def _job(row: sqlite3.Row, db: sqlite3.Connection, downloads: dict[str, dict[str, Any]]) -> Job:
    kind, key = row["kind"], row["id"]
    progress, step, transfer = _progress(row, db, downloads)
    title = row["model"] or key
    if kind == "train":
        method = db.execute("SELECT json_extract(options,'$.method') FROM training WHERE id=?", (key,)).fetchone()
        title = f"{_model_title(row['model'])} · {method[0]}" if method and method[0] else _model_title(row["model"])
    elif kind in ("inspect", "download", "model_import"):
        title = _model_title(row["model"])
    elif kind == "dataset_prepare":
        title = tr("Prepare dataset")
    error = None
    if row["error"]:
        error = {"code": "failed", "message": row["error"], "detail": {}}
    can_retry = False
    if row["status"] not in ACTIVE_STATES:
        if kind == "inspect":
            can_retry = db.execute("SELECT 1 FROM jobs WHERE id=?", (key,)).fetchone() is not None
        elif kind == "train":
            can_retry = db.execute("SELECT 1 FROM training WHERE id=?", (key,)).fetchone() is not None
        else:
            can_retry = row["request"] is not None
    waiting = row["waiting_for"] or None
    return Job(
        id=key,
        kind=kind,
        title=title,
        state=row["status"],
        waiting_for=waiting,
        progress=progress,
        step=step,
        message=downloads[key]["file"] if kind == "download" and key in downloads and downloads[key]["status"] == "downloading" else None,
        error=error,
        request=json.loads(row["request"]) if row["request"] else {},
        result=json.loads(row["result"]) if row["result"] else None,
        origin=row["origin"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        can_retry=can_retry,
        can_run_anyway=row["status"] == "waiting" and bool(waiting) and waiting.split(":")[0] in ("cuda", "mps", "xpu"),
        transfer=transfer,
    )


def _downloads(request: Request) -> dict[str, dict[str, Any]]:
    return {d["job_id"]: d for d in request.app.state.service.manager.downloads.status() if d.get("job_id")}


def _connect(request: Request) -> tuple[sqlite3.Connection, dict[str, dict[str, Any]]]:
    db = sqlite3.connect(request.app.state.service.path)
    db.row_factory = sqlite3.Row
    return db, _downloads(request)


@router.get("/tasks")
def list_tasks(request: Request, state: str = "", kind: str = "", limit: PageSize = 50, offset: int = 0) -> JobPage:
    """``state`` is a job state, ``active`` or ``finished``; ``kind`` one task kind."""
    db, downloads = _connect(request)
    with db:
        where, params = [], []
        if state == "active":
            where.append("status IN ('queued','waiting','running')")
        elif state == "finished":
            where.append("status NOT IN ('queued','waiting','running')")
        elif state:
            where.append("status=?")
            params.append(state)
        if kind:
            where.append("kind=?")
            params.append(kind)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        total = db.execute("SELECT count(*) FROM scheduled" + clause, params).fetchone()[0]
        rows = db.execute("SELECT * FROM scheduled" + clause + " ORDER BY rowid DESC LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
        return JobPage(items=[_job(r, db, downloads) for r in rows], total=total)


@router.get("/tasks/{key}")
def get_task(key: str, request: Request) -> Job:
    db, downloads = _connect(request)
    with db:
        row = db.execute("SELECT * FROM scheduled WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, tr("Unknown job"))
        return _job(row, db, downloads)


@router.get("/tasks/{key}/log")
def task_log(key: str, request: Request, offset: int = 0, limit: int = 100) -> JobLog:
    """The task's own log lines, after ``offset``; an image job's run events are in its run log."""
    db, _ = _connect(request)
    with db:
        if not db.execute("SELECT 1 FROM scheduled WHERE id=?", (key,)).fetchone():
            raise HTTPException(404, tr("Unknown job"))
        rows = db.execute("SELECT seq,line FROM task_log WHERE job=? AND seq>? ORDER BY seq LIMIT ?", (key, offset, limit)).fetchall()
    return JobLog(job_id=key, offset=offset, next_offset=rows[-1]["seq"] if rows else offset, lines=[r["line"] for r in rows])


@router.post("/tasks/{key}/cancel")
def cancel(key: str, request: Request) -> Job:
    try:
        request.app.state.jobs.scheduler.control(key, cancel=True)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown job")) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return get_task(key, request)


@router.post("/tasks/{key}/run-anyway")
def run_anyway(key: str, request: Request) -> Job:
    """Start a task that waits for a GPU slot now (you know the memory suffices)."""
    try:
        request.app.state.jobs.scheduler.control(key, force=True)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown job")) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return get_task(key, request)


@router.post("/tasks/{key}/priority")
def set_priority(key: str, request: Request, body: dict) -> Job:
    try:
        request.app.state.jobs.scheduler.control(key, priority=int(body.get("priority", 0)))
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown job")) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return get_task(key, request)


@router.post("/tasks/{key}/retry", status_code=202)
def retry(key: str, request: Request, failed_only: bool = False) -> dict:
    """Retry a finished task with its saved request; ``failed_only`` redoes only the inputs that did not succeed."""
    from omokage.api.routers.queue import retry_scheduled

    return retry_scheduled(key, request, failed_only)


@router.delete("/tasks/{key}")
def delete(key: str, request: Request) -> dict:
    from omokage.api.routers.queue import clear_queue

    return clear_queue(request, key)


@router.delete("/tasks")
def clear(request: Request, state: str = "") -> dict:
    from omokage.api.routers.queue import clear_queue

    return clear_queue(request, "", state)
