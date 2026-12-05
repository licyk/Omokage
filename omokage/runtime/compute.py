"""Device selection at load time and recovery policies at the point of failure."""

from __future__ import annotations

import ctypes
import gc
import os
import sys
from collections.abc import Sequence
from functools import cache
from importlib.util import find_spec
from typing import Any

from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.models.catalog import Model


def device_index(device: str) -> int:
    return int(device.partition(":")[2] or 0)


def execution_device(model: Model, options: Options, devices: tuple[str, ...] | list[str] = ()) -> str:
    requested = options.device
    if requested != "auto":
        choice = requested + ":0" if requested in ("cuda", "xpu") else requested
        if devices and choice != "cpu" and choice not in devices:
            raise ValueError(tr("Device disabled: {device}", device=choice))
        if choice.startswith(("mps", "xpu")) and model.mode == "tags" and not options.native_tagger(model):
            raise ValueError(tr("This device requires a Torch engine"))
        return choice
    if devices and set(devices) == {"cpu"}:
        return "cpu"
    kind = "cuda"
    if model.family.endswith("savedmodel"):
        import tensorflow as tf

        count = len(tf.config.list_physical_devices("GPU"))
    elif model.mode == "tags" and not options.native_tagger(model):
        from omokage.engines.taggers.engine import available_ep

        provider = available_ep("auto")[0]
        if provider not in ("CUDAExecutionProvider", "ROCMExecutionProvider", "CPUExecutionProvider"):
            return "accelerator" if not devices or "accelerator" in devices else "cpu"
        count = ort_gpu_count() if provider != "CPUExecutionProvider" else 0
    else:
        import torch

        count = torch.cuda.device_count()
        if not count and hasattr(torch, "xpu"):
            kind, count = "xpu", torch.xpu.device_count()
        if not count and torch.backends.mps.is_available() and (not devices or "mps" in devices):
            return "mps"
    candidates = [f"{kind}:{i}" for i in range(count) if not devices or f"{kind}:{i}" in devices]
    if len(candidates) < 2:
        return next(iter(candidates), "cpu")
    return max(candidates, key=free_device_bytes)


def free_device_bytes(device: str) -> int:
    if find_spec("torch"):
        import torch

        accelerator = torch.cuda if device.startswith("cuda") else torch.xpu
        if accelerator.is_available():
            return accelerator.mem_get_info(device)[0]
    if device.startswith("cuda"):
        # ORT exposes no VRAM query. Use the driver's logical ordinal (including CUDA_VISIBLE_DEVICES).
        try:
            driver = ctypes.CDLL("nvcuda.dll" if os.name == "nt" else "libcuda.so.1")
            ordinal = device_index(device)
            context = ctypes.c_void_p()
            if driver.cuInit(0) == 0 and driver.cuDevicePrimaryCtxRetain(ctypes.byref(context), ordinal) == 0:
                try:
                    if driver.cuCtxPushCurrent_v2(context) == 0:
                        try:
                            free, total = ctypes.c_size_t(), ctypes.c_size_t()
                            if driver.cuMemGetInfo_v2(ctypes.byref(free), ctypes.byref(total)) == 0:
                                return free.value
                        finally:
                            driver.cuCtxPopCurrent_v2(ctypes.byref(context))
                finally:
                    driver.cuDevicePrimaryCtxRelease_v2(ordinal)
        except (OSError, AttributeError):
            pass
    return 0


def apply_fast(features: Sequence[str]) -> None:
    if not features:
        return
    import torch

    if "tf32" in features:
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    if "cudnn_benchmark" in features:
        torch.backends.cudnn.benchmark = True
    if "fp16_accumulation" in features and hasattr(torch.backends.cuda.matmul, "allow_fp16_accumulation"):
        torch.backends.cuda.matmul.allow_fp16_accumulation = True
    if "sdpa_reduced_precision" in features and hasattr(torch.backends.cuda, "allow_fp16_bf16_reduction_math_sdp"):
        torch.backends.cuda.allow_fp16_bf16_reduction_math_sdp(True)


@cache
def probe_attention(device: str) -> list[str]:
    if not find_spec("torch"):
        return ["auto"]
    import torch

    methods = ["auto", "eager"]
    try:
        q = torch.zeros((1, 2, 4, 64), device=device, dtype=torch.float16 if device.startswith("cuda") else torch.float32)
        torch.nn.functional.scaled_dot_product_attention(q, q, q)
        if device.startswith("cuda"):
            torch.cuda.synchronize(device)
        methods.append("sdpa")
        if device.startswith("cuda") and find_spec("flash_attn"):
            from flash_attn import flash_attn_func

            flash_attn_func(q, q, q)
            torch.cuda.synchronize(device)
            methods.append("flash_attention_2")
    except (ImportError, OSError, RuntimeError):
        pass
    if "sdpa" in methods:
        methods.append("fast")
        methods.extend(name for name in ("xformers", "sageattention") if find_spec(name) and device.startswith("cuda"))
    return methods


def ort_gpu_count() -> int:
    # ONNX Runtime lists providers, but does not expose the number of visible CUDA devices.
    try:
        driver = ctypes.CDLL("nvcuda.dll" if os.name == "nt" else "libcuda.so.1")
        count = ctypes.c_int()
        if driver.cuInit(0) == 0 and driver.cuDeviceGetCount(ctypes.byref(count)) == 0:
            return count.value
    except (OSError, AttributeError):
        pass
    return 1


def capabilities(*, attention: bool = True) -> dict[str, Any]:
    """The devices this machine offers, and (unless ``attention=False``) the attention each one runs.

    Probing attention allocates a tensor and runs one SDPA per device, which a host asking only for
    the device names (the agent's ``/info``, polled every few seconds) does not need.
    """
    devices = [{"id": "cpu", "name": "CPU"}]
    device_attention = {"cpu": probe_attention("cpu")} if attention else {}
    if find_spec("torch"):
        import torch

        devices += [{"id": f"cuda:{i}", "name": torch.cuda.get_device_name(i)} for i in range(torch.cuda.device_count())]
        if torch.backends.mps.is_available():
            devices.append({"id": "mps", "name": "Apple Metal"})
        devices.extend({"id": f"xpu:{i}", "name": torch.xpu.get_device_name(i)} for i in range(torch.xpu.device_count() if hasattr(torch, "xpu") else 0))
        if attention:
            device_attention.update({d["id"]: probe_attention(d["id"]) for d in devices[1:]})
    if len(devices) == 1 and find_spec("tensorflow"):
        import tensorflow as tf

        devices += [{"id": f"cuda:{i}", "name": d.name} for i, d in enumerate(tf.config.list_physical_devices("GPU"))]
    if len(devices) == 1 and find_spec("onnxruntime"):
        from omokage.engines.taggers.engine import available_ep

        if available_ep("auto")[0] in ("CUDAExecutionProvider", "ROCMExecutionProvider"):
            devices.extend({"id": f"cuda:{i}", "name": "ONNX Runtime GPU"} for i in range(ort_gpu_count()))
    modes = list(dict.fromkeys(mode for values in device_attention.values() for mode in values))
    return {"devices": devices, "device_attention": device_attention, "attention": modes, "default_attention": os.getenv("OMOKAGE_ATTENTION", "auto")}


def device_names() -> list[dict[str, str]]:
    """The devices, named, without importing torch or probing attention: what a host needs to route to this agent.

    ``capabilities()`` imports torch (seconds) and runs one SDPA per device; an agent's ``/info`` is
    polled every few seconds, so it answers from a cheap check instead and a host that needs the
    attention modes asks ``/readiness/{model}`` once.
    """
    devices = [{"id": "cpu", "name": "CPU"}]
    if os.environ.get("CUDA_VISIBLE_DEVICES", "") == "":
        return devices
    try:
        import torch
    except (ImportError, OSError):
        return devices
    try:
        devices += [{"id": f"cuda:{i}", "name": torch.cuda.get_device_name(i)} for i in range(torch.cuda.device_count())]
        if torch.backends.mps.is_available():
            devices.append({"id": "mps", "name": "Apple Metal"})
    except (RuntimeError, OSError):
        pass
    return devices


class WeightBudgetError(ValueError):
    pass


def is_oom(exc: Exception) -> bool:
    message = str(exc).lower()
    return type(exc).__name__ in {"OutOfMemoryError", "ResourceExhaustedError"} or any(
        marker in message for marker in ("out of memory", "cuda_error_out_of_memory", "failed to allocate memory", "cudnn_status_alloc_failed", "cublas_status_alloc_failed")
    )


def release_cache(device: str) -> None:
    gc.collect()
    torch = sys.modules.get("torch")
    if device.startswith("cuda") and torch and torch.cuda.is_initialized():
        with torch.cuda.device(device):
            torch.cuda.empty_cache()
    elif torch and device == "mps":
        torch.mps.empty_cache()
    elif torch and device.startswith("xpu"):
        torch.xpu.empty_cache()


def fallback_options(model: Model, options: Options, device: str, reduced: bool) -> Options:
    update: dict[str, Any]
    onnx = model.mode == "tags" and not model.family.endswith("savedmodel") and not options.native_tagger(model)
    if reduced or model.family.endswith("savedmodel") or not device.startswith("cuda") or (onnx and not (find_spec("onnx") and find_spec("filelock"))):
        update = {"device": "cpu", "dtype": "float32", "attention": "auto", "attention_sites": {}, "attention_strict": False, "weight_budget_mb": None}
    else:
        budget = options.weight_budget_mb
        if onnx:
            budget = max(1, budget // 2) if budget else 256
            backend = "onnx"
        else:
            import torch

            free, total = torch.cuda.mem_get_info(device)
            limit = getattr(torch.cuda, "get_per_process_memory_fraction", None)
            if limit is not None:
                free = min(free, int(total * limit(device)) - torch.cuda.memory_allocated(device))
            budget = max(1, min(budget // 2 if budget else free >> 20, int(free * 0.65) >> 20))
            backend = "torch"
        update = {"weight_budget_mb": budget, "backend": backend}
    if options.cuda_graphs or options.compile or options.static_cache:
        update.update(cuda_graphs=False, compile=False, static_cache=False)
    result = options.model_copy(update=update)
    if update.get("device") == "cpu":
        if options._rng is not None:
            result.seed = options._rng.initial_seed()
        result._rng = None
    return result
