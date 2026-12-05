"""A remote Omokage server implementing the same image-engine protocol."""

import hashlib
import json
import os
import ssl
from collections.abc import Iterator
from contextlib import ExitStack
from functools import lru_cache, partial
from pathlib import Path
from threading import Event, Thread
from typing import Any

import httpx
from PIL import Image

from omokage.core.errors import DomainError
from omokage.core.i18n import current_locale, tr
from omokage.core.inference.request import Options
from omokage.runtime.engine import Engine

AGENT_PROTOCOL = 2


def check_protocol(reply: dict) -> None:
    if reply.get("protocol") != AGENT_PROTOCOL:
        raise DomainError("incompatible_agent", 502, tr("Incompatible remote agent protocol"))


def host_error(exc: Exception) -> dict:
    refused = isinstance(exc, DomainError) or (isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403))
    return {"online": False, "state": "refused" if refused else "offline", "error": str(exc)}


def remote_call(target: tuple[str, str | None, str | None], method: str, path: str, data: dict | None = None) -> dict:
    url, env, ca = target
    with httpx.Client(base_url=url + "/api/v1/", verify=remote_verify(ca), headers=remote_headers(env), timeout=300) as client:
        hello = client.get("agent/heartbeat")
        hello.raise_for_status()
        check_protocol(hello.json())
        response = client.request(method, path, json=data)
        response.raise_for_status()
        return response.json()


def remote_verify(ca_file: str | None) -> ssl.SSLContext | bool:
    return ssl.create_default_context(cafile=ca_file) if ca_file else True


def remote_headers(token_env: str | None) -> dict[str, str]:
    headers = {"X-Omokage-Forwarded": "1"}
    if token_env:
        headers["Authorization"] = "Bearer " + os.environ[token_env]
    return headers


@lru_cache(maxsize=512)
def file_sha256(path: Path, size: int, modified: int) -> str:
    from omokage.core.models.library import digest

    return digest(path)


class RemoteEngine(Engine):
    def __init__(self, url: str, token_env: str | None = None, ca_file: str | None = None) -> None:
        headers = remote_headers(token_env)
        self.url = url
        self.client = httpx.Client(verify=remote_verify(ca_file), base_url=url.rstrip("/") + "/api/v1/", headers=headers, timeout=httpx.Timeout(300, connect=10))
        self.negotiated = False
        self.metadata: dict[str, Any] = {"backend": "remote", "device": "remote", "dtype": "auto", "remote": url}

    def close(self) -> None:
        self.client.close()

    def infer(self, images: list[Image.Image], options: Options, params: dict, stop: Event) -> Iterator[tuple[int, str, dict]]:
        if not self.negotiated:
            hello = self.client.get("agent/heartbeat")
            hello.raise_for_status()
            check_protocol(hello.json())
            self.negotiated = True
        with ExitStack() as stack:
            files = {}
            references = []
            for name, source, sha in options._sources:
                if not sha:
                    if isinstance(source, Path):
                        stat = source.stat()
                        sha = file_sha256(source, stat.st_size, stat.st_mtime_ns)
                    else:
                        source.seek(0)
                        digest = hashlib.sha256()
                        while chunk := source.read(1 << 20):
                            digest.update(chunk)
                        sha = digest.hexdigest()
                files[sha] = source
                references.append({"name": name, "sha256": sha})
            response = self.client.post("agent/blobs/missing", json=list(files))
            if not response.is_success:
                raise ValueError(tr("Remote HTTP {code}: {detail}", code=response.status_code, detail=response.text))
            for sha in response.json():
                source = files[sha]
                stream = stack.enter_context(source.open("rb")) if isinstance(source, Path) else source
                stream.seek(0)
                self.client.put("agent/blobs/" + sha, content=iter(partial(stream.read, 1 << 20), b"")).raise_for_status()
        body = options.model_dump() | {"params": params, "preset": None}
        headers = {"Accept": "application/x-ndjson", "Accept-Language": current_locale.get()}
        with self.client.stream("POST", "runs", data={"options": json.dumps(body), "blobs": json.dumps(references)}, headers=headers) as response:
            if not response.is_success:
                raise ValueError(tr("Remote HTTP {code}: {detail}", code=response.status_code, detail=response.read().decode()))
            run_id = response.headers["x-run-id"]
            done = Event()

            def cancel() -> None:
                while not done.wait(0.1):
                    if stop.is_set():
                        try:
                            self.client.post(f"runs/{run_id}/cancel", timeout=5)
                        except httpx.HTTPError:
                            pass
                        return

            watcher = Thread(target=cancel, daemon=True)
            watcher.start()
            try:
                for line in response.iter_lines():
                    event = json.loads(line)
                    kind = event.pop("type")
                    if kind == "run.error":
                        raise RuntimeError(event["message"])
                    if kind == "run.finished":
                        if event["status"] == "cancelled" and not stop.is_set():
                            raise RuntimeError(tr("Remote run cancelled"))
                        return
                    if kind in ("run.progress", "run.warning"):
                        yield -1, kind, {k: v for k, v in event.items() if k not in ("seq", "run_id")}
                    if kind == "run.fallback":
                        yield -1, kind, {key: event[key] for key in ("device", "weight_budget_mb", "batch_size", "message")}
                    if kind in ("item.result", "item.reset", "item.error", "text.delta"):
                        index = event.pop("item_id")
                        for key in ("seq", "run_id", "name"):
                            event.pop(key, None)
                        if kind == "item.result":
                            self.metadata.update({key: event[key] for key in ("backend", "device", "dtype")})
                        yield index, kind, event
                raise RuntimeError(tr("Remote response ended before completion"))
            finally:
                done.set()
                watcher.join()
