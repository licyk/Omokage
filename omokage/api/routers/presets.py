import json
import sqlite3
from contextlib import closing

from fastapi import APIRouter, Request

from omokage.core.inference.request import Options

router = APIRouter(prefix="/api/v1")


@router.get("/presets")
def presets(request: Request) -> dict:
    with closing(sqlite3.connect(request.app.state.service.path)) as db:
        return {name: json.loads(options) for name, options in db.execute("SELECT name,options FROM presets ORDER BY name")}


@router.put("/presets/{name}")
def put_preset(name: str, options: Options, request: Request) -> dict:
    with closing(sqlite3.connect(request.app.state.service.path)) as db, db:
        db.execute("INSERT OR REPLACE INTO presets VALUES(?,?)", (name, options.model_dump_json(exclude_unset=True)))
    return {"name": name}


@router.delete("/presets/{name}")
def delete_preset(name: str, request: Request) -> dict:
    with closing(sqlite3.connect(request.app.state.service.path)) as db, db:
        db.execute("DELETE FROM presets WHERE name=?", (name,))
    return {"name": name}
