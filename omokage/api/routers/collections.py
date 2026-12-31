"""The deliberately narrow API for an authorized embedded image collection."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import Field

from omokage.core.datasets.collections import MAX_RUN_IMAGES, Collections, Entry, Scope, fail
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input
from omokage.core.inference.sidecar import Policy, Sidecar
from omokage.core.models.catalog import describe
from omokage.core.record import Record
from omokage.runtime.compute import capabilities

router = APIRouter(prefix="/api/v1/collection")


class SessionView(Record):
    token: str


class RootView(Record):
    rootId: str
    label: str


class IssueView(Record):
    rootId: str
    rootLabel: str
    code: str


class ImageView(Record):
    imageId: str
    name: str
    rootId: str
    rootLabel: str
    relativeDisplayPath: str
    size: int


class CollectionPage(Record):
    snapshotId: str
    items: list[ImageView]
    nextCursor: str | None
    total: int
    collectionTotal: int
    complete: bool
    issues: list[IssueView]
    roots: list[RootView]
    label: str


class IdSelection(Record):
    kind: Literal["ids"]
    ids: list[str]


class AllSelection(Record):
    kind: Literal["all"]
    exceptIds: list[str] = Field(default_factory=list, alias="except")


class CollectionRunRequest(Record):
    snapshotId: str
    selection: IdSelection | AllSelection
    options: Options = Options()
    save: Literal["none", "skip", "fill_empty", "overwrite", "prepend", "append"] = "none"
    requestId: str


class SubmittedRun(Record):
    runId: str
    plannedCount: int


class RunItem(Record):
    imageId: str
    name: str
    state: Literal["pending", "completed", "failed", "skipped", "cancelled"]
    text: str = ""
    message: str = ""
    writeStatus: str = ""


class RunView(Record):
    runId: str
    status: str
    plannedCount: int
    completed: int
    succeeded: int
    failed: int
    skipped: int
    items: list[RunItem]


def registry(request: Request) -> Collections:
    value = request.app.state.collections
    if value is None:
        raise fail("collection_disabled", 404, "Collection views are not enabled.")
    return value


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise fail("collection_credential", 401, "The collection requires explicit authorization.")
    return token


def authority(request: Request) -> tuple[Collections, Scope]:
    store = registry(request)
    return store, store.authorize(bearer(request))


@router.post("/session")
def session(request: Request) -> SessionView:
    return SessionView(token=registry(request).exchange(bearer(request)))


@router.get("/images")
def images(
    request: Request, snapshotId: str | None = None, cursor: str | None = None, limit: int = Query(50, ge=1, le=100), q: str = Query("", max_length=256), root: str = ""
) -> CollectionPage:
    store, scope = authority(request)
    if cursor and not snapshotId:
        raise fail("collection_cursor", 409, "A cursor requires its original snapshot.")
    return CollectionPage.model_validate(store.page(store.snapshot(scope, snapshotId), q, root, cursor, limit))


@router.get("/images/{image_id}/preview")
def preview(request: Request, image_id: str, snapshotId: str) -> Response:
    import io

    from PIL import Image, ImageOps

    store, scope = authority(request)
    entry = store.snapshot(scope, snapshotId).lookup.get(image_id)
    if entry is None:
        raise fail("collection_image", 404, "Unknown image in this collection.")
    try:
        with Image.open(io.BytesIO(entry.read())) as source:
            thumb = ImageOps.exif_transpose(source)
            thumb.thumbnail((1400, 1400))
            output = io.BytesIO()
            thumb.convert("RGB").save(output, "JPEG", quality=88)
    except (OSError, Image.DecompressionBombError) as exc:
        raise fail("collection_image", 422, "The image could not be decoded.") from exc
    store.validate(scope)
    return Response(output.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/options")
def options(request: Request) -> dict:
    authority(request)
    # Model and device choices only; no file paths, presets, or global preferences.
    return {
        "models": [{k: row[k] for k in ("id", "title", "mode", "languages", "prompt", "params", "installed")} for row in describe()],
        "devices": capabilities(attention=False)["devices"],
    }


def checked_sidecar(entry: Entry, store: Collections, scope: Scope, policy: Policy) -> Sidecar:
    def review(path: Path, _text: str) -> bool:
        store.validate(scope)
        source = entry.check()
        if (
            path != source.with_suffix(".txt")
            or path.parent.resolve(strict=True) != source.parent
            or path.is_symlink()
            or (path.exists() and (not path.is_file() or path.resolve(strict=True) != path))
        ):
            raise fail("collection_sidecar", 409, "The caption target is no longer safe.")
        return True

    path = entry.path.with_suffix(".txt")
    review(path, "")
    return Sidecar.select(path, policy, review)


def scoped_input(entry: Entry, store: Collections, scope: Scope, save: str) -> Input:
    def read() -> bytes:
        store.validate(scope)
        data = entry.read()
        store.validate(scope)
        return data

    sidecar: Callable[[], Sidecar] | None = None
    if save != "none":
        from typing import cast

        def sidecar() -> Sidecar:
            return checked_sidecar(entry, store, scope, cast(Policy, save))

    return Input(entry.relative.as_posix(), entry.path, scoped_read=read, scoped_sidecar=sidecar)


@router.post("/runs", status_code=202)
def submit(request: Request, body: CollectionRunRequest) -> SubmittedRun:
    store, scope = authority(request)
    if not body.requestId or len(body.requestId) > 128:
        raise fail("collection_request", 422, "A request ID is required.")
    if not body.snapshotId:
        raise fail("collection_snapshot", 422, "A snapshot is required.")
    if body.options.batch_size > 8:
        raise fail("collection_options", 422, "Collection batches are limited to eight images.")
    snapshot = store.snapshot(scope, body.snapshotId)
    selection = body.selection
    ids = set(selection.ids if isinstance(selection, IdSelection) else selection.exceptIds)
    if not ids.issubset(snapshot.lookup):
        raise fail("collection_image", 404, "The selection contains an unknown image.")
    if isinstance(selection, AllSelection) and not snapshot.complete:
        raise fail("collection_partial", 409, "The collection is partially scanned. Select a smaller visible set.")
    selected = [entry for entry in snapshot.images if (entry.image_id in ids) == isinstance(selection, IdSelection)]
    if not selected or len(selected) > MAX_RUN_IMAGES:
        raise fail("collection_selection", 422, f"Select between 1 and {MAX_RUN_IMAGES} images per run.")

    with store.lock:
        store.validate(scope)
        key = (scope.generation, body.requestId)
        if run_id := store.submissions.get(key):
            _, previous, _ = store.runs[run_id]
            return SubmittedRun(runId=run_id, plannedCount=len(previous))
        if sum(registered == scope for registered, _, _ in store.runs.values()) >= 128:
            raise fail("collection_run_limit", 429, "The collection reached its run history limit.")
        service = request.app.state.service
        jobs = request.app.state.jobs
        inputs = [scoped_input(entry, store, scope, body.save) for entry in selected]
        # Use the same durable run results and scheduler; scoped inputs are opened lazily after validation, not copied into a global staging folder.
        try:
            run = service.create(body.options, inputs)
            store.runs[run.id] = (scope, tuple((entry.image_id, entry.relative.as_posix()) for entry in selected), run.stop.set)
            store.submissions[key] = run.id
            jobs.enqueue(run)
        except ValueError as exc:
            raise fail("collection_options", 422, str(exc)) from exc
    return SubmittedRun(runId=run.id, plannedCount=len(selected))


def result(request: Request, store: Collections, scope: Scope, run_id: str) -> RunView:
    with store.lock:
        store.validate(scope)
        binding = store.runs.get(run_id)
        if binding is None or binding[0] != scope:
            raise fail("collection_run", 404, "Unknown collection run.")
        inputs = binding[1]
        try:
            snapshot = request.app.state.service.get(run_id)
        except KeyError as exc:
            raise fail("collection_run", 404, "Unknown collection run.") from exc
    by_id = {i["item_id"]: i for i in snapshot["items"]}
    items = []
    for index, (image_id, name) in enumerate(inputs):
        item = by_id.get(index)
        if item is None:
            state = "cancelled" if snapshot["status"] == "cancelled" else "failed" if snapshot["status"] in ("failed", "interrupted") else "pending"
        else:
            state = "failed" if item["type"] == "item.error" else "skipped" if item.get("write_status") == "skipped" else "completed"
        items.append(
            RunItem(
                imageId=image_id,
                name=name,
                state=state,
                text=(item or {}).get("text", ""),
                message="This image could not be processed." if state == "failed" else "",
                writeStatus=(item or {}).get("write_status", ""),
            )
        )
    return RunView(
        runId=run_id,
        status=snapshot["status"],
        plannedCount=len(inputs),
        completed=sum(i.state not in ("pending", "cancelled") for i in items),
        succeeded=sum(i.state == "completed" for i in items),
        failed=sum(i.state == "failed" for i in items),
        skipped=sum(i.state == "skipped" for i in items),
        items=items,
    )


@router.get("/runs")
def runs(request: Request) -> list[RunView]:
    store, scope = authority(request)
    with store.lock:
        ids = [run_id for run_id, binding in store.runs.items() if binding[0] == scope]
    return [result(request, store, scope, run_id) for run_id in reversed(ids)]


@router.get("/runs/{run_id}")
def run(request: Request, run_id: str) -> RunView:
    store, scope = authority(request)
    return result(request, store, scope, run_id)


@router.post("/runs/{run_id}/cancel")
def cancel(request: Request, run_id: str) -> RunView:
    store, scope = authority(request)
    with store.lock:
        store.validate(scope)
        binding = store.runs.get(run_id)
        if binding is None or binding[0] != scope:
            raise fail("collection_run", 404, "Unknown collection run.")
        request.app.state.service.cancel(run_id)
    return result(request, store, scope, run_id)
