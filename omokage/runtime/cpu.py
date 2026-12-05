"""Configure CPU allocator and physical core placement before importing Torch. Adapted from Mizuoto."""

from __future__ import annotations

import ctypes
import logging
import os
import platform
import sys
import threading

logger = logging.getLogger(__name__)

MMAP_THRESHOLD = 32 * 2**20
TRIM_THRESHOLD = 512 * 2**20
_M_TRIM_THRESHOLD = -1  # mallopt's parameter numbers (malloc.h)
_M_MMAP_THRESHOLD = -3
BINDING = {"OMP_PLACES": "cores", "OMP_PROC_BIND": "close"}
_BINDING_VARIABLES = ("OMP_PLACES", "OMP_PROC_BIND", "GOMP_CPU_AFFINITY", "KMP_AFFINITY")

_lock = threading.Lock()
_mallopt_done = False
_applied: set[str] = set()
"""The variables ``apply`` put in this process's environment (a child may be given others for them)."""


def is_glibc() -> bool:
    return sys.platform.startswith("linux") and platform.libc_ver()[0] == "glibc"


def tunables(existing: str | None) -> str | None:
    """``GLIBC_TUNABLES`` with the tuned malloc settings added to ``existing``; None when ``existing`` sets malloc's own."""
    if existing and "glibc.malloc." in existing:
        return None
    ours = f"glibc.malloc.mmap_threshold={MMAP_THRESHOLD}:glibc.malloc.trim_threshold={TRIM_THRESHOLD}"
    return f"{existing}:{ours}" if existing else ours


def child_env(allocator: str, threads: str, environ: dict[str, str] | None = None, huge_pages: bool = True) -> dict[str, str]:
    """The variables a new process needs for these settings (what ``environ``, default this process's, lacks).
    ``huge_pages=False`` (a ``lowest`` training stage) turns torch's huge pages off unless the environment's own setting
    asks for them."""
    env = os.environ if environ is None else environ
    out: dict[str, str] = {}
    if allocator != "system" and is_glibc():
        value = tunables(env.get("GLIBC_TUNABLES"))
        if value is not None:
            out["GLIBC_TUNABLES"] = value
        ours = "THP_MEM_ALLOC_ENABLE" not in env or (environ is None and "THP_MEM_ALLOC_ENABLE" in _applied)
        want = "1" if huge_pages else "0"
        if ours and env.get("THP_MEM_ALLOC_ENABLE") != want:
            out["THP_MEM_ALLOC_ENABLE"] = want
    if threads != "off" and sys.platform.startswith("linux") and not any(v in env for v in _BINDING_VARIABLES):
        out.update(BINDING)
    return out


def apply(allocator: str, threads: str) -> dict[str, str]:
    """Apply the settings to this process and the processes it starts from now on: ``mallopt`` now, the variables
    torch and OpenMP read when torch is imported (so call this first), and the same in the environment children
    inherit (once torch is imported, only the children). Returns the variables it set."""
    global _mallopt_done
    with _lock:
        if allocator != "system" and is_glibc() and not _mallopt_done and tunables(os.environ.get("GLIBC_TUNABLES")) is not None:
            try:
                libc = ctypes.CDLL("libc.so.6")
                _mallopt_done = libc.mallopt(_M_MMAP_THRESHOLD, MMAP_THRESHOLD) == 1 and libc.mallopt(_M_TRIM_THRESHOLD, TRIM_THRESHOLD) == 1
            except (OSError, AttributeError) as e:
                logger.debug("mallopt unavailable: %s", e)
        env = child_env(allocator, threads)
        if env and "torch" in sys.modules:
            logger.info("compute.cpu_allocator and compute.cpu_threads reach this process at its next start: torch is already loaded")
        os.environ.update(env)
        _applied.update(env)
        return env
