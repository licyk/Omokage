import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from omokage.api.parameters import PageSize
from omokage.api.routers.runs import parse_form
from omokage.core.i18n import tr
from omokage.core.jobs.service import Jobs

router = APIRouter(prefix="/api/v1")


@router.post("/jobs", status_code=202)
async def submit(request: Request) -> dict:
    jobs: Jobs = request.app.state.jobs
    async with request.form() as form:
        try:
            options, inputs = parse_form(request, form)
            run = await anyio.to_thread.run_sync(jobs.submit, options, inputs)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return {"run_id": run.id}


@router.get("/jobs")
def history(request: Request, status: str = "", limit: PageSize = 50, offset: int = 0) -> list[dict]:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row) | {"has_input": bool(row["has_input"])}
            for row in db.execute(
                """SELECT id AS run_id,status,model,total,EXISTS(SELECT 1 FROM jobs WHERE jobs.id=runs.id) AS has_input
                FROM runs WHERE archived=0 AND (?='' OR status=?) ORDER BY rowid DESC LIMIT ? OFFSET ?""",
                (status, status, limit, offset),
            )
        ]


@router.get("/jobs/{run_id}/log")
def log(run_id: str, request: Request, after: int = 0, limit: PageSize = 100, tail: bool = False) -> list[dict]:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        if tail:
            return [json.loads(row[0]) for row in reversed(db.execute("SELECT event FROM job_log WHERE id=? ORDER BY seq DESC LIMIT ?", (run_id, limit)).fetchall())]
        return [json.loads(row[0]) for row in db.execute("SELECT event FROM job_log WHERE id=? AND seq>? ORDER BY seq LIMIT ?", (run_id, after, limit))]


@router.post("/jobs/{run_id}/retry", status_code=202)
def retry(run_id: str, request: Request, failed_only: bool = False) -> dict:
    try:
        return {"run_id": request.app.state.jobs.retry(run_id, failed_only).id}
    except KeyError as exc:
        raise HTTPException(404, tr("No saved job inputs")) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/jobs/{run_id}")
def remove(run_id: str, request: Request) -> dict:
    try:
        request.app.state.jobs.remove(run_id)
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown job")) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"removed": run_id}


@router.get("/events")
async def events(request: Request, after: int = 0) -> StreamingResponse:
    bus = request.app.state.jobs.events
    try:
        cursor = int(request.headers.get("last-event-id", after))
    except ValueError as exc:
        raise HTTPException(422, tr("Invalid event cursor")) from exc
    if cursor < 0:
        cursor = bus.sequence
    elif cursor > bus.sequence:
        cursor = 0

    async def stream() -> AsyncIterator[str]:
        nonlocal cursor
        while True:
            rows = await anyio.to_thread.run_sync(bus.after, cursor, abandon_on_cancel=True)
            if not rows:
                yield ": keepalive\n\n"
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\ndata: {json.dumps(row)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.delete("/jobs")
def clear_completed(request: Request, status: str = "completed") -> dict:
    if status in ("queued", "running"):
        raise HTTPException(409, tr("Job is active"))
    jobs: Jobs = request.app.state.jobs
    with closing(sqlite3.connect(jobs.path)) as db:
        ids = [row[0] for row in db.execute("SELECT id FROM runs WHERE archived=0 AND status=?", (status,))]
    for job in ids:
        jobs.remove(job)
    return {"removed": len(ids)}
