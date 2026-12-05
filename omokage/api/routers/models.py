from dataclasses import asdict
from typing import Any, NotRequired

import httpx
from fastapi import APIRouter, HTTPException, Request
from typing_extensions import TypedDict

from omokage.core.events import ComputeChanged
from omokage.core.i18n import tr
from omokage.core.models.catalog import Model, manifest
from omokage.core.models.downloads import Progress
from omokage.runtime.compute import capabilities

router = APIRouter(prefix="/api/v1")


class DeviceInfo(TypedDict):
    id: str
    name: str


class ComputeInfo(TypedDict):
    devices: list[DeviceInfo]
    attention: list[str]
    default_attention: str
    device_attention: dict[str, list[str]]


class ResidentInfo(TypedDict):
    model: str
    slot: str
    dtype: str
    weight_budget_mb: int | None
    attention: NotRequired[str]
    total_weight_bytes: NotRequired[int]
    resident_weight_bytes: NotRequired[int]
    transferred_weight_bytes: NotRequired[int]
    pinned_weight_bytes: NotRequired[int]
    mapped_weight_bytes: NotRequired[int]
    layer_graph_entries: NotRequired[int]
    layer_graph_replays: NotRequired[int]
    streamed_layer_replays: NotRequired[int]
    prefetch_enabled: NotRequired[bool]
    remote: NotRequired[str]
    busy: bool
    backend: str
    device: str


class RuntimeInfo(TypedDict):
    last_errors: dict[str, str]
    resident: list[ResidentInfo]
    downloads: list[Progress]
    max_resident: int
    idle_seconds: float


def profile(model_id: str) -> Model:
    try:
        return manifest()[0][model_id]
    except KeyError:
        raise HTTPException(404, tr("Unknown model")) from None


@router.get("/compute", response_model=ComputeInfo)
def compute() -> dict[str, Any]:
    return capabilities()


@router.get("/runtime", response_model=RuntimeInfo)
def runtime(request: Request) -> dict[str, Any]:
    manager = request.app.state.service.manager
    return {
        "resident": manager.status(),
        "last_errors": request.app.state.service.last_errors,
        "downloads": manager.downloads.status(),
        "max_resident": manager.capacity,
        "idle_seconds": manager.idle_seconds,
    }


@router.post("/models/{model_id}/download", response_model=Progress)
def download(model_id: str, request: Request) -> dict[str, Any]:
    try:
        progress, _ = request.app.state.service.manager.downloads.start(profile(model_id))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return asdict(progress)


@router.post("/models/{model_id}/unload")
def unload(model_id: str, request: Request) -> dict[str, int]:
    model = profile(model_id)
    try:
        service = request.app.state.service
        count = service.manager.unload(model.id)
        if not request.headers.get("x-omokage-forwarded") and (target := service.config.value.destination(model.parameters)):
            from omokage.runtime.remote import remote_call

            try:
                count += remote_call(target, "POST", "models/" + model.id + "/unload")["unloaded"]
            except (httpx.HTTPError, KeyError, OSError, ValueError) as exc:
                raise HTTPException(502, str(exc)) from exc
        return {"unloaded": count}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/models/{model_id}")
def remove(model_id: str, request: Request) -> dict[str, int]:
    manager = request.app.state.service.manager
    try:
        return {"removed": manager.downloads.remove(profile(model_id), manager)}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/compute/usage")
def compute_usage(request: Request) -> dict:
    from omokage.runtime.diagnostics import usage

    result = usage()
    request.app.state.service.config.events.publish(ComputeChanged(usage=result))
    return result


@router.get("/doctor")
def diagnose(engine: str | None = None) -> dict:
    from omokage.runtime.diagnostics import doctor

    return doctor(engine)


@router.post("/compute/{device}/release")
def release_device(device: str, request: Request) -> dict:
    try:
        return {"unloaded": request.app.state.service.manager.unload(target_device=device)}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
