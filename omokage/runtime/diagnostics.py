import ctypes
import os
import platform
import shlex
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path

from omokage.core.models.catalog import describe
from omokage.runtime.compute import capabilities


def usage() -> dict:
    devices = []
    if find_spec("torch"):
        import torch

        for i in range(torch.cuda.device_count()):
            free, total = torch.cuda.mem_get_info(i)
            devices.append(
                {"id": f"cuda:{i}", "free_bytes": free, "total_bytes": total, "allocated_bytes": torch.cuda.memory_allocated(i), "reserved_bytes": torch.cuda.memory_reserved(i)}
            )
        if torch.backends.mps.is_available():
            devices.append({"id": "mps", "allocated_bytes": torch.mps.current_allocated_memory()})
        for i in range(torch.xpu.device_count() if hasattr(torch, "xpu") else 0):
            devices.append({"id": f"xpu:{i}", "allocated_bytes": torch.xpu.memory_allocated(i)})
    result = {"devices": devices}
    from omokage.runtime.memory.transfer import available_ram

    result["available_ram_bytes"] = available_ram()
    return result


def doctor(engine: str | None = None) -> dict:
    from omokage.core.models.catalog import manifest
    from omokage.core.models.plugins import descriptor

    packages = {}
    for name in ("torch", "onnxruntime", "onnxruntime-gpu", "tokenizers", "tensorflow", "flash-attn", "xformers", "sageattention"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    models = manifest()[0]
    checks = [{k: row[k] for k in ("id", "status", "missing", "installed", "size_bytes")} for row in describe() if not engine or models[row["id"]].parameters == engine]
    compute = capabilities()
    return {
        "torch_install": torch_install(compute),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "process_environment": {k: os.getenv(k) for k in ("PYTORCH_CUDA_ALLOC_CONF", "OMP_PLACES", "OMP_PROC_BIND", "THP_MEM_ALLOC_ENABLE", "GLIBC_TUNABLES")},
        "packages": packages,
        "compute": compute,
        "usage": usage(),
        "models": checks,
        "engine": descriptor(engine) if engine else None,
    }


def torch_install(compute: dict) -> dict:
    ids = {device["id"].split(":")[0] for device in compute["devices"]}
    driver_version = ctypes.c_int()
    try:
        driver = ctypes.CDLL("nvcuda.dll" if os.name == "nt" else "libcuda.so.1")
        if driver.cuInit(0) == 0:
            driver.cuDriverGetVersion(ctypes.byref(driver_version))
    except (OSError, AttributeError):
        pass
    flavour = "cpu"
    if driver_version.value:
        for minimum, candidate in ((12060, "cu126"), (12080, "cu128"), (12090, "cu129"), (13000, "cu130"), (13020, "cu132")):
            if driver_version.value >= minimum:
                flavour = candidate
    elif Path("/dev/kfd").exists() or getattr(getattr(sys.modules.get("torch"), "version", None), "hip", None):
        flavour = "rocm7.2"
    elif "xpu" in ids:
        flavour = "xpu"
    elif sys.platform == "darwin":
        flavour = "mps" if platform.machine() == "arm64" else "cpu"
    argv = [sys.executable, "-m", "pip", "install", "--upgrade", "torch>=2.6", "torchvision"]
    if sys.platform != "darwin":
        argv += ["--index-url", "https://download.pytorch.org/whl/" + flavour]
    return {"flavour": flavour, "cuda_driver_api": driver_version.value or None, "argv": argv, "command": subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)}
