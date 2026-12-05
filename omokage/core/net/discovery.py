from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from omokage.core.settings.service import data_root


@contextmanager
def advertise(directory: Path | None, url: str) -> Generator[None]:
    path = data_root(directory) / "server.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"url": url, "pid": os.getpid()}
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as file:
        json.dump(record, file)
    Path(file.name).replace(path)
    try:
        yield
    finally:
        if path.exists() and json.loads(path.read_text()) == record:
            path.unlink()


def discover(directory: Path | None = None) -> str | None:
    try:
        record = json.loads((data_root(directory) / "server.json").read_text())
        if alive(record["pid"]):
            return record["url"]
    except (OSError, ValueError, KeyError):
        pass
    return None


def server_url() -> str:
    return discover() or "http://127.0.0.1:7870"


def _windows_pid_alive(pid: int) -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    process_query_limited_information = 0x1000
    error_access_denied = 5
    still_active = 259
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        # ERROR_INVALID_PARAMETER (87): no such process; access denied: it exists.
        return ctypes.get_last_error() == error_access_denied
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # os.kill(pid, 0) on Windows is TerminateProcess(pid, 0), not a probe.
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True
