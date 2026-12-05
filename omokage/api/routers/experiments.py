import json

from fastapi import APIRouter, HTTPException, Query, Request

from omokage.core.i18n import tr
from omokage.core.models.catalog import manifest
from omokage.core.training.experiments import Experiment
from omokage.core.training.service import method_refusal, methods

router = APIRouter(prefix="/api/v1")


@router.get("/training-methods/{model}")
def available(model: str, request: Request) -> dict:
    specs = methods(model)
    result = {}
    for name, spec in specs.items():
        reason = method_refusal(manifest()[0][model], name, spec, request.app.state.service.config)
        result[name] = spec | {"available": reason is None, "reason": reason}
    return result


@router.post("/experiments", status_code=201)
def create(body: Experiment, request: Request) -> dict:
    return {"id": request.app.state.experiments.save(body)}


@router.put("/experiments/{key}")
def edit(key: str, body: Experiment, request: Request) -> dict:
    try:
        return {"id": request.app.state.experiments.save(body, key)}
    except KeyError as exc:
        raise HTTPException(404, tr("Unknown experiment")) from exc


@router.get("/experiments")
def experiments(request: Request) -> list[dict]:
    with request.app.state.datasets.db() as db:
        return [
            Experiment.model_validate_json(raw).model_dump() | {"id": key, "project": project, "status": status or "pending"}
            for key, raw, project, status in db.execute(
                "SELECT e.id,definition,d.project,(SELECT t.status FROM experiment_runs er JOIN training t ON t.id=er.job WHERE er.experiment=e.id ORDER BY er.rowid DESC LIMIT 1) FROM experiments e LEFT JOIN datasets d ON d.id=json_extract(definition,'$.options.dataset') ORDER BY e.rowid DESC"
            )
        ]


@router.delete("/experiments/{key}")
def delete_definition(key: str, request: Request) -> dict:
    experiments = request.app.state.experiments
    with experiments.lock, experiments.training.data.db() as db:
        if db.execute("SELECT 1 FROM experiment_runs e JOIN training t ON e.job=t.id WHERE e.experiment=? AND t.status IN ('queued','running')", (key,)).fetchone():
            raise HTTPException(409, tr("Job is active"))
        if not db.execute("DELETE FROM experiments WHERE id=?", (key,)).rowcount:
            raise HTTPException(404, tr("Unknown experiment"))
        db.execute("DELETE FROM training_stages WHERE experiment=?", (key,))
        db.execute("DELETE FROM experiment_runs WHERE experiment=?", (key,))
    return {"removed": key}


@router.get("/experiments/{key}/plan")
def plan(key: str, request: Request) -> dict:
    try:
        return request.app.state.experiments.plan(key)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/experiments/{key}/run")
def run(key: str, request: Request, through: str = "register", force: bool = False, stages: list[str] | None = Query(None)) -> dict:
    try:
        return request.app.state.experiments.run(key, through, force, stages)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/experiments/{key}/metrics")
def metrics(key: str, request: Request, stage: str | None = None) -> list[dict]:
    with request.app.state.datasets.db() as db:
        if not db.execute("SELECT 1 FROM experiments WHERE id=?", (key,)).fetchone():
            raise HTTPException(404, tr("Unknown experiment"))
        rows = db.execute(
            "SELECT m.job,m.stage,m.step,m.metrics FROM experiment_runs e JOIN training_metrics m ON m.job=e.job WHERE e.experiment=? AND (? IS NULL OR m.stage=?) ORDER BY e.rowid,m.stage,m.step",
            (key, stage, stage),
        )
        return [dict(row) | {"metrics": json.loads(row["metrics"])} for row in rows]


@router.get("/experiments/{key}/validation")
def validation(key: str, signature: str, request: Request) -> list[dict]:
    with request.app.state.datasets.db() as db:
        rows = db.execute(
            """
            WITH latest AS (
                SELECT v.*,row_number() OVER (PARTITION BY sample,stage ORDER BY e.rowid DESC) AS n
                FROM experiment_runs e JOIN validation_outputs v ON v.job=e.job
                WHERE e.experiment=? AND e.signature=?
            )
            SELECT job,stage,sample,name,text,error FROM latest WHERE n=1
            ORDER BY sample,stage!='base',stage
        """,
            (key, signature),
        )
        return [dict(row) for row in rows]
