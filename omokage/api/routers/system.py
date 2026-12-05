import json
import sqlite3
from contextlib import closing
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from omokage.api.access import local
from omokage.core.models.catalog import manifest
from omokage.core.settings.models import Settings
from omokage.core.version import current_version

router = APIRouter(prefix="/api/v1")


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/version")
def app_version() -> dict[str, str]:
    return {"version": current_version()}


@router.get("/meta")
def metadata() -> dict:
    return {"name": "Omokage", **app_version(), "models": len(manifest()[0]), "stream": "application/x-ndjson"}


@router.get("/settings")
def settings(request: Request) -> Settings:
    return request.app.state.service.config.value


@router.patch("/settings")
def update_settings(patch: dict, request: Request) -> Settings:
    local(request)
    try:
        value = request.app.state.service.config.update(patch)
        if {"resource_limits", "device_jobs", "inference_jobs"} & patch.keys():
            scheduler = request.app.state.jobs.scheduler
            with scheduler.lock:
                scheduler.dispatch()
        return value
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/client-state/{key}")
def client_state(key: str, request: Request) -> Any:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        row = db.execute("SELECT value FROM client_state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


@router.put("/client-state/{key}")
def set_client_state(key: str, request: Request, value: Any = Body(...)) -> Any:
    with closing(sqlite3.connect(request.app.state.service.path)) as db, db:
        db.execute("INSERT OR REPLACE INTO client_state VALUES(?,?)", (key, json.dumps(value)))
    return value
