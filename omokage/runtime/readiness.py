"""Probe runtime imports at discovery time, independently of weight installation."""

from functools import cache
from importlib import import_module

from omokage.core.inference.request import Backend
from omokage.core.models.catalog import Model
from omokage.core.models.library import checksums
from omokage.core.models.plugins import descriptor, plugins
from omokage.core.settings.models import Settings
from omokage.runtime.engine import ENGINES


@cache
def dependency_error(module: str) -> str | None:
    try:
        import_module(module)
    except Exception as exc:
        return str(exc)
    return None


@cache
def engine_requirements(engine: str, family: str, backend: Backend) -> dict:
    if engine not in ENGINES:
        try:
            plugins()[engine].load()
        except Exception as exc:
            return {"ready": False, "missing": [engine], "errors": {engine: str(exc)}}
        modules = descriptor(engine).get("requires_modules", [])
    elif backend == "torch" and engine in ("wd-tagger", "cl-tagger", "sd-tags"):
        modules = ["torch", "onnx", "omokage.engines.taggers.wd_vit"]
    elif family.endswith("savedmodel"):
        modules = ["tensorflow", "cv2"]
    elif engine in ("wd-tagger", "cl-tagger", "sd-tags"):
        modules = ["onnxruntime"] + (["cv2"] if engine == "sd-tags" else [])
    else:
        modules = ["torch", "torchvision", "tokenizers", "safetensors", "jinja2", ENGINES[engine][0]]
    errors = {m: err for m in modules if (err := dependency_error(m))}
    return {"ready": not errors, "missing": list(errors), "errors": errors}


def model_readiness(model: Model, backend: Backend = "auto") -> dict:
    unsupported = (backend == "torch" and model.mode == "tags" and not model.native_vit) or (backend == "onnx" and (model.mode != "tags" or model.family.endswith("savedmodel")))
    if unsupported and model.parameters in ENGINES:
        from omokage.core.i18n import tr

        return {"ready": False, "missing": [], "errors": {"backend": tr("Unsupported backend: {backend}", backend=backend)}}
    return engine_requirements(model.parameters, model.family, backend)


def readiness_report(model: Model, settings: Settings, backend: Backend) -> dict:
    policy = settings.engines.get(model.parameters, {})
    meta = descriptor(model.parameters)
    variant_id = model.template or model.id
    variant = meta.get("variant_licences", {}).get(variant_id, {})
    licence = None
    if meta.get("licence_key") and policy.get("accepted_licence") != meta["licence_key"]:
        licence = {"key": meta["licence_key"], "text": meta.get("licence_text"), "patch": {"accepted_licence": meta["licence_key"]}}
    elif variant.get("key") and policy.get("accepted_variants", {}).get(variant_id) != variant["key"]:
        licence = {**variant, "patch": {"accepted_variants": policy.get("accepted_variants", {}) | {variant_id: variant["key"]}}}

    if target := settings.destination(model.parameters):
        import httpx

        from omokage.runtime.remote import host_error, remote_call

        try:
            runtime = remote_call(target, "GET", f"agent/readiness/{model.id}?backend={backend}")
        except (OSError, httpx.HTTPError, KeyError, ValueError) as exc:
            runtime = {"ready": False, "state": host_error(exc)["state"], "missing": [], "errors": {"host": str(exc)}}
    else:
        runtime = model_readiness(model, backend) | {"installed": all((model.directory() / name).is_file() for name in model.files)}
    return {
        **runtime,
        "enabled": policy.get("enabled", True),
        "compatible": meta.get("compatible", True),
        "licence": licence,
        "remote": bool(settings.destination(model.parameters)),
        "weight_bytes": sum(f["size"] for f in checksums(model.id).values()),
    }
