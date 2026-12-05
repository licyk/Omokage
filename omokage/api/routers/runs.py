import json
from collections.abc import AsyncIterator
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import Any, BinaryIO, cast

import anyio
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, TypeAdapter
from starlette.datastructures import FormData, UploadFile
from starlette.websockets import WebSocketState

from omokage.api.access import authorized
from omokage.core.errors import problem
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService, Run
from omokage.core.inference.sidecar import Policy, Sidecar
from omokage.core.jobs.service import Jobs

router = APIRouter(prefix="/api/v1/runs")


class BlobRef(BaseModel):
    name: str
    sha256: str


class SampleRef(BaseModel):
    sample: str


class OutputRef(BaseModel):
    run: str
    item: int


class FolderRef(BaseModel):
    folder: str


source_ref = TypeAdapter(SampleRef | OutputRef | FolderRef)
blob_refs = TypeAdapter(list[BlobRef])


@router.post("/plan")
def preview(options: Options, request: Request) -> dict:
    try:
        return request.app.state.service.preview(options)
    except (ImportError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{run_id}", response_model=None)
def status(run_id: str, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.service.get(run_id)
    except KeyError:
        raise HTTPException(404, tr("Unknown run")) from None


@router.post("/{run_id}/cancel", response_model=None)
def cancel(run_id: str, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.service.cancel(run_id)
    except KeyError:
        raise HTTPException(404, tr("Unknown run")) from None


@router.post("", response_model=None)
async def inspect(request: Request) -> StreamingResponse | dict[str, Any]:
    service: InspectService = request.app.state.service
    form = await request.form()
    try:
        opts, inputs = parse_form(request, form)
        if form.get("retain") == "true":
            jobs: Jobs = request.app.state.jobs
            run = await anyio.to_thread.run_sync(jobs.retain, opts, inputs)
        else:
            run = service.create(opts, inputs)
    except ValueError as exc:
        await form.close()
        raise HTTPException(422, str(exc)) from exc
    except BaseException:
        await form.close()
        raise

    async def stream() -> AsyncIterator[bytes]:
        send, receive = anyio.create_memory_object_stream[dict](4)

        try:
            async with anyio.create_task_group() as group:
                group.start_soon(anyio.to_thread.run_sync, produce, service, run, send)
                try:
                    async with receive:
                        async for event in receive:
                            yield (json.dumps(event, ensure_ascii=False) + "\n").encode()
                finally:
                    run.stop.set()
                    receive.close()
        finally:
            with anyio.CancelScope(shield=True):
                await form.close()

    if "application/x-ndjson" in request.headers.get("accept", ""):
        return StreamingResponse(
            stream(),
            media_type="application/x-ndjson",
            headers={"X-Run-Id": run.id, "X-Accel-Buffering": "no"},
        )

    def collect() -> dict[str, Any]:
        for _ in service.events(run):
            pass
        return service.get(run.id)

    async def stop_on_disconnect() -> None:
        while True:
            if (await request.receive())["type"] == "http.disconnect":
                run.stop.set()
                return

    try:
        async with anyio.create_task_group() as group:
            group.start_soon(stop_on_disconnect)
            try:
                snapshot = await anyio.to_thread.run_sync(collect)
            finally:
                group.cancel_scope.cancel()
        return snapshot
    finally:
        await form.close()


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"}


def folder_inputs(folder: str, save: str, deep: bool = False) -> list[Input]:
    """The images of a folder on the server, in name order, each with its caption beside it.

    ``save`` says what to do with an existing caption: ``skip`` leaves it, ``overwrite`` replaces it,
    ``prepend``/``append`` extend it, ``fill_empty`` writes only where there is none. ``none`` writes
    nothing, which is what a run that is only looked at needs.
    ``deep`` walks the folders under it too, as the listing that offered the folder did.
    """
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise HTTPException(404, tr("No such folder: {path}", path=folder))
    inputs = []
    for path in sorted(root.rglob("*") if deep else root.iterdir()):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES or any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        sidecar = None
        if save != "none":
            sidecar = Sidecar.select(path.with_suffix(".txt"), cast(Policy, save))
        inputs.append(Input(str(path.relative_to(root)), path, sidecar))
    if not inputs:
        raise HTTPException(404, tr("No images in {path}", path=folder))
    return inputs


def parse_form(request: Request, form: FormData) -> tuple[Options, list[Input]]:
    inputs = []
    save = str(form.get("save") or "none")
    deep = form.get("deep") == "true"
    for field, value in form.multi_items():
        if field == "images" and isinstance(value, UploadFile):
            inputs.append(Input(value.filename or "image", value.file))
        elif field == "source":
            ref = source_ref.validate_json(str(value))
            try:
                if isinstance(ref, FolderRef):
                    inputs.extend(folder_inputs(ref.folder, save, deep))
                else:
                    if isinstance(ref, OutputRef):
                        inputs.append(request.app.state.jobs.source(ref.run, ref.item))
                    else:
                        inputs.append(request.app.state.datasets.source(ref.sample))
            except KeyError as exc:
                raise HTTPException(404, tr("No saved job inputs")) from exc
    if refs := form.get("blobs"):
        from omokage.api.routers.agent import blob

        references = blob_refs.validate_json(str(refs))
        for row in references:
            path = blob(request, row.sha256)
            if not path.is_file():
                raise HTTPException(404, tr("Image blob missing"))
            inputs.append(Input(row.name, path))
    raw_options = form.get("options", "{}")
    if not isinstance(raw_options, str):
        raise ValueError(tr("options must be a JSON text field"))
    opts = Options.model_validate_json(raw_options)
    opts._forwarded = request.headers.get("x-omokage-forwarded") == "1"
    return opts, inputs


def produce(service: InspectService, run: Run, send: anyio.abc.ObjectSendStream[dict]) -> None:
    with closing(service.events(run)) as events:
        try:
            for event in events:
                anyio.from_thread.run(send.send, event)
        except (anyio.BrokenResourceError, anyio.ClosedResourceError):
            run.stop.set()
        finally:
            anyio.from_thread.run(send.aclose)


class StreamRequest(BaseModel):
    options: Options = Options()
    files: list[str]
    token: str = ""


@router.websocket("/stream")
async def websocket_run(socket: WebSocket) -> None:
    await socket.accept()
    service = socket.app.state.service
    try:
        spec = StreamRequest.model_validate(await socket.receive_json())
        if not authorized(socket.headers, socket.app.state.secret, spec.token):
            await socket.close(1008)
            return
        with ExitStack() as stack:
            inputs = []
            for name in spec.files:
                image = stack.enter_context(SpooledTemporaryFile(max_size=1 << 20, mode="w+b"))
                while chunk := await socket.receive_bytes():
                    image.write(chunk)
                image.seek(0)
                inputs.append(Input(name, cast(BinaryIO, image)))
            run = await anyio.to_thread.run_sync(service.create, spec.options, inputs)
            await websocket_events(socket, service, run)
    except WebSocketDisconnect:
        return
    except (KeyError, ValueError) as exc:
        await socket.send_json(problem(422, str(exc)))
        await socket.close(1007)
        return
    if socket.client_state == WebSocketState.CONNECTED and socket.application_state == WebSocketState.CONNECTED:
        await socket.close()


async def websocket_events(socket: WebSocket, service: InspectService, run: Run) -> None:
    send, receive = anyio.create_memory_object_stream[dict](4)

    async def watch() -> None:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect" or message.get("text") == "cancel":
                run.stop.set()
                return

    async with anyio.create_task_group() as group:
        group.start_soon(anyio.to_thread.run_sync, produce, service, run, send)
        group.start_soon(watch)
        try:
            async with receive:
                async for event in receive:
                    await socket.send_json(event)
        except WebSocketDisconnect:
            run.stop.set()
        finally:
            run.stop.set()
            receive.close()
            group.cancel_scope.cancel()
