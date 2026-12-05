"""File-backed host tensors with storage lifetime and disk space reservation. Adapted from Mizuoto."""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import threading
import weakref
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_mapped: dict[int, int] = {}
"""storage data pointer → bytes, for every storage ``scratch`` mapped and still alive"""


def available() -> bool:
    """Whether weights may be kept in a file here (not on Windows: a mapped file cannot be deleted there)."""
    return sys.platform != "win32"


def scratch(folder: Path, shape: tuple[int, ...], dtype: Any) -> Any:
    """A new, uninitialised CPU tensor of ``shape`` and ``dtype`` whose memory is a mapping of an unlinked file in
    ``folder`` (created as needed). Raises ``OSError`` when the file cannot be made (no space, a read-only folder)."""
    import torch

    numel = 1
    for n in shape:
        numel *= int(n)
    nbytes = numel * torch.empty((), dtype=dtype).element_size()
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="weights-", suffix=".bin", dir=folder)
    try:
        os.ftruncate(fd, max(nbytes, 1))
        reserve_blocks(fd, folder, max(nbytes, 1))
        os.close(fd)
        fd = -1
        raw = torch.from_file(name, shared=True, size=max(nbytes, 1), dtype=torch.uint8)
    finally:
        if fd >= 0:
            os.close(fd)
        os.unlink(name)  # the mapping keeps the file alive; nothing stays behind once it goes
    storage = raw.untyped_storage()
    ptr = storage.data_ptr()
    with _lock:
        _mapped[ptr] = nbytes
    weakref.finalize(storage, _forget, ptr).atexit = False
    return raw[:nbytes].view(dtype).view(shape)


def reserve_blocks(fd: int, folder: Path, nbytes: int) -> None:
    """Give the file its disk blocks now. ``ftruncate`` alone makes a sparse file: on a disk that cannot hold it, the
    failure would come later, as a write into the mapping, and kill the process (SIGBUS) instead of raising here.
    ``posix_fallocate`` raises ``OSError`` (ENOSPC) at once; where it does not exist (macOS), the free space is checked."""
    import errno
    import shutil

    if hasattr(os, "posix_fallocate"):
        os.posix_fallocate(fd, 0, nbytes)
        return
    if shutil.disk_usage(folder).free < nbytes + (1 << 30):
        raise OSError(errno.ENOSPC, f"{nbytes} bytes do not fit in {folder}")


def _forget(ptr: int) -> None:
    with _lock:
        _mapped.pop(ptr, None)


def is_file_backed(t: Any) -> bool:
    """Whether ``t``'s memory is a ``scratch`` mapping (the tensor or a view of it)."""
    try:
        ptr = t.untyped_storage().data_ptr()
    except (AttributeError, RuntimeError):
        return False
    with _lock:
        return ptr in _mapped


def mapped_bytes() -> int:
    """Bytes of the ``scratch`` mappings alive in this process."""
    with _lock:
        return sum(_mapped.values())
