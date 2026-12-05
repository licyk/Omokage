import json

from fastapi import APIRouter, HTTPException, Query, Request

from omokage.core.i18n import tr
from omokage.core.training.service import Training, TrainOptions

router = APIRouter(prefix="/api/v1")


@router.post("/training", status_code=202)
def train(body: TrainOptions, request: Request) -> dict:
    try:
        return {"id": request.app.state.training.submit(body)}
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown dataset")) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/training")
def training(request: Request, dataset: str = "") -> list[dict]:
    with request.app.state.datasets.db() as db:
        return [
            dict(row) | {"options": json.loads(row["options"])} for row in db.execute("SELECT * FROM training WHERE (?='' OR dataset=?) ORDER BY rowid DESC", (dataset, dataset))
        ]


@router.get("/training/{job}")
def details(job: str, request: Request) -> dict:
    with request.app.state.datasets.db() as db:
        row = db.execute("SELECT t.*,r.model AS registered_model FROM training t LEFT JOIN trained_models r ON r.job=t.id WHERE t.id=?", (job,)).fetchone()
        if not row:
            raise HTTPException(404, tr("Unknown training job"))
        recent = db.execute("SELECT step,stage,metrics FROM training_metrics WHERE job=? ORDER BY rowid DESC LIMIT 100", (job,)).fetchall()
        return dict(row) | {
            "metrics": [{"step": step, "stage": stage, "metrics": json.loads(values)} for step, stage, values in reversed(recent)],
            "metric_stages": [s for (s,) in db.execute("SELECT DISTINCT stage FROM training_metrics WHERE job=?", (job,))],
            "stages": [dict(s) for s in db.execute("SELECT stage,signature,status,artifact,error FROM training_stages WHERE job=? ORDER BY rowid", (job,))],
            "validation": [dict(s) for s in db.execute("SELECT stage,sample,name,text,error FROM validation_outputs WHERE job=? ORDER BY rowid", (job,))],
            "options": json.loads(row["options"]),
            "log": [dict(s) for s in reversed(db.execute("SELECT step,loss FROM training_steps WHERE job=? ORDER BY step DESC LIMIT 100", (job,)).fetchall())],
        }


@router.get("/training/{job}/metrics")
def stage_metrics(job: str, stage: str, request: Request, before: int | None = None, limit: int = Query(100, ge=1, le=500)) -> dict:
    with request.app.state.datasets.db() as db:
        where = "job=? AND stage=?"
        args: list = [job, stage]
        if before is not None:
            where += " AND step<?"
            args.append(before)
        rows = db.execute(f"SELECT step,metrics FROM training_metrics WHERE {where} ORDER BY step DESC LIMIT ?", [*args, limit + 1]).fetchall()
        return {
            "rows": [{"stage": stage, "step": step, "metrics": json.loads(values)} for step, values in reversed(rows[:limit])],
            "before": rows[limit - 1][0] if len(rows) > limit else None,
        }


@router.post("/training/{job}/cancel")
def cancel(job: str, request: Request) -> dict:
    training: Training = request.app.state.training
    if stop := training.active.get(job):
        stop.set()
        if scheduler := training.scheduler:
            with scheduler.lock:
                scheduler.dispatch()
    return details(job, request)


@router.delete("/training/{job}")
def delete_training(job: str, request: Request) -> dict:
    import shutil

    with request.app.state.datasets.db() as db:
        row = db.execute("SELECT status,artifact FROM training WHERE id=?", (job,)).fetchone()
        if not row:
            raise HTTPException(404, tr("Unknown training job"))
        if row["status"] in ("queued", "running"):
            raise HTTPException(409, tr("Job is active"))
        db.execute("DELETE FROM task_log WHERE job=?", (job,))
        db.execute("DELETE FROM training_stages WHERE job=?", (job,))
        db.execute("DELETE FROM validation_outputs WHERE job=?", (job,))
        db.execute("DELETE FROM training_metrics WHERE job=?", (job,))
        db.execute("DELETE FROM training_steps WHERE job=?", (job,))
        db.execute("DELETE FROM trained_models WHERE job=?", (job,))
        db.execute("DELETE FROM experiment_runs WHERE job=?", (job,))
        db.execute("DELETE FROM scheduled WHERE id=?", (job,))
        db.execute("DELETE FROM training WHERE id=?", (job,))
    shutil.rmtree(request.app.state.datasets.path.parent / "training" / job, ignore_errors=True)
    return {"removed": job}


@router.get("/training/{job}/log")
def worker_log(job: str, request: Request, offset: int = Query(0, ge=0), limit: int = Query(65536, ge=1, le=1048576)) -> dict:
    data = request.app.state.datasets
    with data.db() as db:
        if not db.execute("SELECT 1 FROM training WHERE id=?", (job,)).fetchone():
            raise HTTPException(404, tr("Unknown training job"))
    path = data.path.parent / "training" / job / "worker.log"
    if not path.exists():
        return {"text": "", "next": offset}
    with path.open("rb") as stream:
        stream.seek(offset)
        return {"text": stream.read(limit).decode("utf-8", "replace"), "next": stream.tell()}
