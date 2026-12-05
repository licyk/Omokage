import asyncio
import hashlib
import os
import re
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event
from time import time
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request

from omokage.api.access import local
from omokage.api.routers.models import profile
from omokage.core.events import RemoteChanged
from omokage.core.i18n import tr
from omokage.core.inference.request import Backend, Options
from omokage.core.models.catalog import describe
from omokage.core.models.plugins import enabled, plugins
from omokage.runtime.compute import device_names
from omokage.runtime.engine import ENGINES
from omokage.runtime.readiness import model_readiness
from omokage.runtime.remote import AGENT_PROTOCOL, check_protocol, host_error, remote_call, remote_headers, remote_verify

router = APIRouter(prefix="/api/v1/agent")
hosts_router = APIRouter(prefix="/api/v1/remote")


def blob(request: Request, sha: str) -> Path:
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise HTTPException(422, tr("Invalid image digest"))
    return request.app.state.service.path.parent / "agent-images" / sha


@router.get("/info")
def info() -> dict:
    """What a host needs to route to this agent; readiness for one model comes from ``/readiness/{id}``.

    Probes everything once (the monitor asks every few seconds), so it stays cheap: the readiness
    check imports each engine's packages and queries the devices, which is why it lives per model.
    """
    return {
        "protocol": AGENT_PROTOCOL,
        "engines": sorted(set(ENGINES) | set(plugins())),
        "devices": device_names(),
        "models": [m["id"] for m in describe() if m["installed"]],
    }


@router.get("/readiness/{model_id}")
def readiness(model_id: str, request: Request, backend: Backend = "auto") -> dict:
    model = profile(model_id)
    try:
        enabled(model.parameters, request.app.state.service.config.value.engines.get(model.parameters, {}), model.template or model.id)
    except ValueError as exc:
        return {"ready": False, "state": "refused", "missing": [], "errors": {"policy": str(exc)}}
    return model_readiness(model, backend) | {"installed": all((model.directory() / name).is_file() for name in model.files)}


@router.get("/heartbeat")
def heartbeat() -> dict:
    return {"time": time(), "protocol": AGENT_PROTOCOL}


@router.post("/blobs/missing")
def missing(digests: list[str], request: Request) -> list[str]:
    missing = []
    now = time()
    for key in dict.fromkeys(digests):
        path = blob(request, key)
        try:
            stat = path.stat()
        except FileNotFoundError:
            missing.append(key)
            continue
        if now - stat.st_atime > 86400:
            os.utime(path, ns=(int(now * 1e9), stat.st_mtime_ns))
    return missing


@router.put("/blobs/{sha}")
async def put_blob(sha: str, request: Request) -> dict:
    path = blob(request, sha)
    path.parent.mkdir(exist_ok=True)
    digest = hashlib.sha256()
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            async for chunk in request.stream():
                stream.write(chunk)
                digest.update(chunk)
            if digest.hexdigest() != sha:
                raise HTTPException(422, tr("Image checksum mismatch"))
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return {"sha256": sha}


@hosts_router.get("/hosts")
def hosts(request: Request, refresh: bool = False) -> dict:
    status = request.app.state.host_status
    for name, host in request.app.state.service.config.value.hosts.items():
        if refresh or name not in status:
            url = str(host.url).rstrip("/") + "/api/v1/agent/"
            try:
                with httpx.Client(verify=remote_verify(host.ca_file), headers=remote_headers(host.token_env), timeout=5) as client:
                    reply = client.get(url + "info", timeout=60)
                    reply.raise_for_status()
                    check_protocol(reply.json())
                    status[name] = {"online": True, "state": "online", **reply.json(), "last_seen": time()}
            except (httpx.HTTPError, KeyError, OSError, ValueError) as exc:
                status[name] = host_error(exc)
    return {k: status[k] for k in request.app.state.service.config.value.hosts if k in status}


async def monitor(app: FastAPI) -> None:
    async with AsyncExitStack() as stack:
        clients: dict[str | None, httpx.AsyncClient] = {}
        while True:
            for name, host in list(app.state.service.config.value.hosts.items()):
                url = str(host.url).rstrip("/") + "/api/v1/agent/"
                last = app.state.host_status.get(name, {})
                try:
                    if host.ca_file not in clients:
                        clients[host.ca_file] = await stack.enter_async_context(httpx.AsyncClient(timeout=4, verify=remote_verify(host.ca_file)))
                    client = clients[host.ca_file]
                    headers = remote_headers(host.token_env)
                    reply = await client.get(url + "heartbeat", headers=headers)
                    reply.raise_for_status()
                    check_protocol(reply.json())
                    if not last.get("online") or last.get("url") != url:
                        reply = await client.get(url + "info", headers=headers, timeout=60)
                        reply.raise_for_status()
                        check_protocol(reply.json())
                        last = {"url": url, **reply.json()}
                    current = last | {"online": True, "state": "online", "last_seen": time()}
                except (httpx.HTTPError, KeyError, OSError, ValueError) as exc:
                    current = host_error(exc) | {"last_seen": last.get("last_seen")}
                app.state.host_status[name] = current
                if current["online"] != last.get("online"):
                    app.state.service.config.events.publish(RemoteChanged(host=name, online=bool(current["online"])))
            await asyncio.sleep(15)


def prune_blobs(directory: Path) -> None:
    cutoff = time() - 30 * 86400
    if directory.is_dir():
        for path in directory.iterdir():
            if path.is_file() and path.stat().st_atime < cutoff:
                path.unlink(missing_ok=True)


@router.post("/load")
def load(body: Options, request: Request) -> dict:
    model = profile(body.model)
    service = request.app.state.service
    enabled(model.parameters, service.config.value.engines.get(model.parameters, {}), model.template or model.id)
    body.resolve()
    device = service.manager.device(model, body)
    with service.manager.lease(device, model.id, Event()) as slot:
        if slot is None:
            raise HTTPException(409, tr("Device is busy"))
        engine = service.manager.load(slot, model, body, device)
        return {"model": model.id, "device": device, "metadata": engine.metadata}


@hosts_router.post("/hosts/{name}/{action}", dependencies=[Depends(local)])
def control_host(name: str, action: Literal["load", "status", "unload", "release"], request: Request, options: Options) -> dict:
    host = request.app.state.service.config.value.hosts.get(name)
    if not host:
        raise HTTPException(404, tr("Unknown remote host: {host}", host=name))
    target = (str(host.url).rstrip("/"), host.token_env, host.ca_file)
    method, path = {
        "load": ("POST", "agent/load"),
        "status": ("GET", "runtime"),
        "unload": ("POST", "models/" + options.model + "/unload"),
        "release": ("POST", "compute/" + options.device + "/release"),
    }[action]
    try:
        return remote_call(target, method, path, options.model_dump() if action == "load" else None)
    except (httpx.HTTPError, KeyError, OSError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc
