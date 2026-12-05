"""Page-lock whole host storages in place and release them with the storage lifetime. Adapted from Mizuoto."""

from __future__ import annotations

import logging
import threading
import weakref
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from omokage.runtime.memory.transfer import PinBudget

from omokage.runtime.memory import filemap

logger = logging.getLogger(__name__)

MIN_BYTES = 1 << 20

_lock = threading.Lock()
_registered: dict[int, int] = {}
"""data pointer → bytes of each storage registered here"""


def usable(device: str) -> bool:
    """Whether host memory may be registered for copies to ``device`` (an NVIDIA GPU)."""
    if not device.startswith("cuda"):
        return False
    import torch
    import torch.version

    return getattr(torch.version, "hip", None) is None and torch.cuda.is_available()


def pin(t: Any, budget: PinBudget, device: str) -> bool:
    """Page-lock the storage of the host tensor ``t`` in place, within ``budget``, for copies to ``device``. True when
    its pages are page-locked now (by this call or before)."""
    import torch

    if t.device.type != "cpu" or not usable(device) or filemap.is_file_backed(t):
        return False  # a file-backed weight stays pageable: locking it would read the whole file into RAM and keep it
    storage = t.untyped_storage()
    ptr, size = storage.data_ptr(), storage.nbytes()
    with _lock:
        if ptr in _registered:
            return True
        if size < MIN_BYTES or t.is_pinned():
            return t.is_pinned()
        if not budget.take(size):
            return False
        cudart = torch.cuda.cudart()
        err = int(cudart.cudaHostRegister(ptr, size, 0))
        if err != 0:
            torch.cuda.cudart().cudaGetLastError()  # clear it, or the next CUDA call reports it
            budget.give(size)
            logger.debug("Could not page-lock %d bytes of host memory (CUDA error %d); they stay pageable", size, err)
            return False
        _registered[ptr] = size
    weakref.finalize(storage, _unpin, ptr, size, budget, device).atexit = False  # the process's exit frees them all
    return True


def pinned_bytes() -> int:
    """Bytes registered here and not yet released."""
    with _lock:
        return sum(_registered.values())


def _unpin(ptr: int, size: int, budget: PinBudget, device: str) -> None:
    import torch

    try:
        if not torch.cuda.is_current_stream_capturing():
            torch.cuda.synchronize(torch.device(device))  # no copy from these pages may still be running
        torch.cuda.cudart().cudaHostUnregister(ptr)
    except Exception as e:  # interpreter shutdown, a device gone: nothing more to do
        logger.debug("Unregistering host memory failed: %s", e)
    finally:
        with _lock:
            _registered.pop(ptr, None)
        budget.give(size)
