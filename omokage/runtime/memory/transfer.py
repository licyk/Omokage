"""Shared budgets for host storage and device transfer streams."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import torch


class PinBudget:
    """Page-locked bytes, shared by every streamer of the process."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0
        self._lock = threading.Lock()

    def take(self, nbytes: int) -> bool:
        with self._lock:
            if self.used + nbytes > self.limit:
                return False
            self.used += nbytes
            return True

    def give(self, nbytes: int) -> None:
        with self._lock:
            self.used = max(0, self.used - nbytes)


class Transfers:
    def __init__(self, pinned_mib: int, streams: int, folder: Path, storage: str = "ram", reserve_mib: int = 0, keep_host: bool = False) -> None:
        self.pin = PinBudget(pinned_mib << 20)
        self.count = streams
        self.folder = folder
        self.storage = storage
        self.reserve = reserve_mib << 20
        self.keep_host = keep_host
        self.streams: dict[str, list[torch.cuda.Stream]] = {}
        self.turn = 0
        self.lock = threading.Lock()

    def stream(self, device: str) -> torch.cuda.Stream:
        import torch

        with self.lock:
            pool = self.streams.setdefault(device, [])
            if len(pool) < self.count:
                pool.append(torch.cuda.Stream(device=device))
            stream = pool[self.turn % len(pool)]
            self.turn += 1
            return stream


def available_ram() -> int | None:
    """Bytes of physical memory a new allocation may take, or ``None`` where the platform cannot say."""
    try:
        with Path("/proc/meminfo").open() as file:
            for line in file:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) << 10
    except OSError:
        pass
    return _windows_available_ram() or _sysconf_available_ram()


def _windows_available_ram() -> int | None:
    """``GlobalMemoryStatusEx``'s available physical memory; the POSIX calls below do not exist here."""
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("load", wintypes.DWORD),
            ("total", ctypes.c_ulonglong),
            ("available", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]

    if not hasattr(ctypes, "windll"):
        return None
    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.available)


def _sysconf_available_ram() -> int | None:
    import os

    sysconf = getattr(os, "sysconf", None)
    if sysconf is None:
        return None
    try:
        return sysconf("SC_AVPHYS_PAGES") * sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        return None
