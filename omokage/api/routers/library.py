from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, HTTPException, Request

from omokage.api.access import local
from omokage.api.routers.models import profile
from omokage.core.events import AssetReady, ModelRegistered
from omokage.core.i18n import tr
from omokage.core.inference.request import Backend
from omokage.core.models.catalog import Model, manifest
from omokage.core.models.library import asset_root, checksums, identify, import_files, verify
from omokage.core.models.plugins import descriptor, enabled, plugins
from omokage.core.version import current_version
from omokage.runtime.engine import ENGINES

router = APIRouter(prefix="/api/v1")


@router.post("/models/identify", dependencies=[Depends(local)])
def identify_directory(path: str) -> list[str]:
    from omokage.core.models.user_models import templates

    return identify(Path(path)) or templates(Path(path))


@router.post("/models/{model_id}/import", dependencies=[Depends(local)])
def import_model(model_id: str, path: str) -> dict:
    try:
        return import_files(profile(model_id), Path(path))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/models/{model_id}/verify")
def verify_model(model_id: str) -> dict:
    model = profile(model_id)
    return verify(model, model.directory())


@router.get("/assets")
def resources() -> list[dict]:
    assets: dict[str, dict] = {}
    for model in manifest()[0].values():
        for name, row in checksums(model.id).items():
            sha = row["sha256"]
            if sha not in assets:
                assets[sha] = {"sha256": sha, "name": name, "size": row["size"], "cached": (asset_root(model) / sha).is_file(), "models": []}
            assets[sha]["models"].append(model.id)
    return list(assets.values())


def asset_file(sha256: str) -> tuple[Model, str]:
    for model in manifest()[0].values():
        for name, row in checksums(model.id).items():
            if row["sha256"] == sha256:
                return model, name
    raise HTTPException(404, tr("Unknown asset"))


@router.post("/assets/{sha256}/download")
def download_asset(sha256: str, request: Request) -> dict:
    from omokage.core.models.downloads import Progress, download_files, install_lock

    model, name = asset_file(sha256)
    config = request.app.state.service.config
    try:
        enabled(model.parameters, config.value.engines.get(model.parameters, {}), model.template or model.id)
        with install_lock(model), TemporaryDirectory(dir=model.directory().parent) as temp:
            from omokage.core.jobs.scheduler import task_stop

            progress = Progress(model.id, 1)
            progress.stop = task_stop.get()
            download_files(replace(model, files=[name]), Path(temp), progress, tuple(config.value.download_sources))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        raise HTTPException(502, str(exc)) from exc
    config.events.publish(AssetReady(sha256=sha256))
    return {"sha256": sha256, "name": name}


@router.delete("/assets/{sha256}")
def clear_asset(sha256: str) -> dict:
    model, _ = asset_file(sha256)
    (asset_root(model) / sha256).unlink(missing_ok=True)
    return {"removed": sha256}


@router.get("/engines")
def engines(request: Request) -> list[dict]:
    config = request.app.state.service.config.value
    return [
        {
            "id": name,
            "installed": True,
            "version": current_version(),
            "compatible": True,
            "enabled": config.engines.get(name, {}).get("enabled", True),
            **{k: v for k, v in descriptor(name).items() if k in ("version", "compatible", "licence_key", "licence_text", "variant_licences", "operations")},
        }
        for name in (*ENGINES, *plugins())
    ]


@router.patch("/engines/{name}", dependencies=[Depends(local)])
def configure_engine(name: str, patch: dict, request: Request) -> dict:
    if name not in ENGINES and name not in plugins():
        raise HTTPException(404, tr("Unknown engine"))
    config = request.app.state.service.config
    value = config.value.engines.get(name, {}) | patch
    try:
        return config.update({"engines": config.value.engines | {name: value}}).engines[name]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/models/register", dependencies=[Depends(local)])
def register_user_model(name: str, path: str, request: Request, template: str | None = None) -> dict:
    import tarfile
    import zipfile

    from omokage.core.models.downloads import Progress, transfer
    from omokage.core.models.user_models import register, unpack

    try:
        with TemporaryDirectory() as temp:
            source = Path(path).expanduser()
            if path.startswith(("http://", "https://")):
                source = Path(temp) / "archive"
                transfer(path, source, Progress(name, 1))
            if source.is_file():
                dest = Path(temp) / "unpacked"
                dest.mkdir()
                source = unpack(source, dest)
            model = register(source, name, template)
    except (ValueError, OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        raise HTTPException(422, str(exc)) from exc
    request.app.state.service.config.events.publish(ModelRegistered(model=model.id))
    return {"id": model.id, "revision": model.revision}


@router.get("/models/{model_id}/readiness")
def readiness(model_id: str, request: Request, backend: Backend = "auto") -> dict:
    from omokage.runtime.readiness import readiness_report

    return readiness_report(profile(model_id), request.app.state.service.config.value, backend)
