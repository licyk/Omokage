from threading import Event, Timer
from time import monotonic

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from omokage.api.routers.models import profile
from omokage.core.events import OperationProgress
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.jobs.scheduler import task_id, task_stop
from omokage.core.models.plugins import descriptor, enabled
from omokage.core.record import Record
from omokage.runtime.engine import OperationContext
from omokage.runtime.remote import remote_headers, remote_verify

router = APIRouter(prefix="/api/v1")


class Operation(Record):
    payload: dict = Field(default_factory=dict)
    options: Options = Field(default_factory=Options)


@router.post("/models/{model_id}/ops/{name}")
def operate(model_id: str, name: str, body: Operation, request: Request) -> dict:
    model = profile(model_id)
    service = request.app.state.service
    settings = service.config.value
    if name not in descriptor(model.parameters).get("operations", {}):
        raise HTTPException(404, tr("Unknown engine operation"))
    try:
        enabled(model.parameters, settings.engines.get(model.parameters, {}), model.template or model.id)
        if target := settings.destination(model.parameters):
            if request.headers.get("x-omokage-forwarded"):
                raise ValueError(tr("Remote engine routing loop"))
            url, env, ca = target
            with httpx.Client(verify=remote_verify(ca)) as client:
                response = client.post(f"{url}/api/v1/models/{model_id}/ops/{name}", json=body.model_dump(), headers=remote_headers(env), timeout=body.options.timeout or 300)
            if not response.is_success:
                raise HTTPException(response.status_code, response.text)
            return response.json()
        options = body.options.model_copy(update={"model": model.id})
        options.resolve()
        device = service.manager.device(model, options)

        def progress(step: str, value: float) -> None:
            service.config.events.publish(OperationProgress(model=model.id, operation=name, step=step, value=value))
            if key := task_id.get():
                request.app.state.jobs.scheduler.log(key, step, step=True)

        context = OperationContext(task_stop.get() or Event(), progress)
        timer = Timer(options.timeout, context.stop.set) if options.timeout else None
        start = monotonic()
        if timer:
            timer.start()
        try:
            with service.manager.lease(device, model.id, context.stop) as slot:
                if slot is None:
                    raise HTTPException(408, tr("Operation timed out"))
                engine = service.manager.load(slot, model, options, device)
                value = engine.operation(name, body.payload, context)
                if context.stop.is_set():
                    raise HTTPException(408, tr("Operation timed out"))
                return {"result": value, "warnings": context.warnings, "seconds": monotonic() - start}
        finally:
            if timer:
                timer.cancel()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
