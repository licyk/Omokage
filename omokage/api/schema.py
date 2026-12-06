"""Public wire types used for OpenAPI generation, outside the inference path."""

from typing import Any, Literal, NotRequired, Required

from fastapi import FastAPI
from pydantic import TypeAdapter
from typing_extensions import TypeAliasType, TypedDict

from omokage.api.routers.runs import BlobRef
from omokage.core.events import Event as ServiceEventBase
from omokage.core.inference.request import Options


class Parameter(TypedDict):
    name: str
    label: str
    type: str
    default: str | bool | float
    min: NotRequired[float]
    max: NotRequired[float]
    step: NotRequired[float]
    choices: NotRequired[list[str]]


class ModelInfo(TypedDict):
    engine: str
    id: str
    title: str
    family: str
    revision: str
    repo: str
    mode: str
    languages: list[str]
    prompt: bool
    params: list[Parameter]
    status: str
    installed: bool
    partial: bool
    size_bytes: int
    files_present: int
    file_count: int
    missing: list[str]
    weight_modes: list[str]
    attention_modes: list[str]
    output: str
    license: str | None


class Event(TypedDict):
    seq: int
    run_id: str


class Started(Event):
    type: Literal["run.started"]
    model: str
    total: int


class RunNotice(Event):
    type: Literal["run.progress", "run.warning"]
    message: NotRequired[str]
    value: NotRequired[float]


class Fallback(Event):
    type: Literal["run.fallback"]
    device: str
    weight_budget_mb: int | None
    batch_size: int
    message: str


class Item(Event):
    item_id: int
    name: str


class ItemStarted(Item):
    type: Literal["item.started"]


class Reset(Item):
    type: Literal["item.reset"]
    message: str


class Delta(Item):
    type: Literal["text.delta"]
    delta: str


class Tag(TypedDict):
    text: str
    score: float
    category: str


class Timings(TypedDict):
    load: float
    first_output: float
    total: float


class Result(Item):
    timings: NotRequired[Timings]
    licence: NotRequired[str]
    training_excludes: NotRequired[list[str]]
    type: Literal["item.result"]
    model: str
    revision: str
    text: str
    tags: list[Tag]
    model_text: NotRequired[str]
    backend: NotRequired[str]
    device: NotRequired[str]
    dtype: NotRequired[str]
    compute_device: NotRequired[str]
    attention: NotRequired[str]
    streamed_layer_replays: NotRequired[int]
    layer_graph_entries: NotRequired[int]
    layer_graph_replays: NotRequired[int]
    compiled: NotRequired[bool]
    cuda_graphs_requested: NotRequired[bool]
    cache_implementation: NotRequired[str]
    attention_fallbacks: NotRequired[list[str]]
    micro_batch_size: NotRequired[int]
    remote: NotRequired[str]
    resident_weight_bytes: NotRequired[int]
    transferred_weight_bytes: NotRequired[int]
    mapped_weight_bytes: NotRequired[int]
    pinned_weight_bytes: NotRequired[int]
    prefetch_enabled: NotRequired[bool]
    recovery: NotRequired[list[str]]
    token_ids: NotRequired[list[int]]
    raw: NotRequired[dict]
    merged_text: NotRequired[str]
    write_status: NotRequired[str]


class Failure(Item):
    type: Literal["item.error"]
    message: str


class Counts(TypedDict):
    completed: int
    failed: int
    skipped: int
    remaining: int


class Finished(Event):
    seconds: NotRequired[float]
    counts: Counts
    type: Literal["run.finished"]
    status: str


class RunError(Event):
    code: NotRequired[str]
    seconds: NotRequired[float]
    counts: Counts
    type: Literal["run.error"]
    status: str
    message: str


RunEvent = TypeAliasType("RunEvent", Started | Fallback | RunNotice | ItemStarted | Reset | Delta | Result | Failure | Finished | RunError)


class Snapshot(TypedDict):
    seconds: NotRequired[float | None]
    counts: Counts
    run_id: str
    status: str
    model: str
    total: int
    options: Options
    items: list[Result | Failure]


class JobLogEvent(TypedDict, total=False):
    seq: Required[int]
    run_id: Required[str]
    type: Required[str]
    message: str
    name: str
    status: str
    item_id: int
    total: int
    value: float
    counts: dict[str, int]


def document(app: FastAPI, prefix: str = "") -> None:
    """Describe the routes that move between builds: the catalog, a run's stream, and their events."""
    original = app.openapi
    api = f"{prefix}/api/v1"

    def generate() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = original()
        generated = TypeAdapter(tuple[list[ModelInfo], RunEvent, Snapshot]).json_schema(ref_template="#/components/schemas/{model}")
        schemas = schema.setdefault("components", {}).setdefault("schemas", {})
        schemas.update(generated["$defs"])
        schemas["BlobRef"] = BlobRef.model_json_schema()
        # The socket channels: one property per event name, typed by its payload.
        types = ServiceEventBase.event_types()
        schemas["ServerEvents"] = {
            "title": "ServerEvents",
            "type": "object",
            "properties": {name: {"$ref": f"#/components/schemas/{cls.__name__}"} for name, cls in types.items()},
            "required": list(types),
            "additionalProperties": False,
        }
        for cls in types.values():
            schemas[cls.__name__] = cls.model_json_schema(ref_template="#/components/schemas/{model}")
        schemas["ServiceEvent"] = {
            "title": "ServiceEvent",
            "type": "object",
            "properties": {"id": {"type": "integer"}, "type": {"type": "string", "enum": list(types)}},
            "required": ["id", "type"],
            "additionalProperties": True,
        }
        catalog, event, snapshot = generated["prefixItems"]
        if f"{api}/events" in schema["paths"]:
            schema["paths"][f"{api}/events"]["get"]["responses"]["200"]["content"] = {
                "text/event-stream": {"schema": {"type": "string", "x-item-schema": {"$ref": "#/components/schemas/ServiceEvent"}}}
            }
        for path, methods in schema["paths"].items():
            if path != f"{api}/models" and not path.startswith(f"{api}/runs"):
                continue
            for operation in methods.values():
                responses = operation["responses"]["200"]["content"]
                responses["application/json"]["schema"] = catalog if path.endswith("/models") else snapshot
                if path == f"{api}/runs":
                    responses["application/x-ndjson"] = {
                        "schema": {
                            "type": "string",
                            "description": "One UTF-8 JSON event per line",
                            "x-item-schema": event,
                        }
                    }
                    operation["requestBody"] = {
                        "required": True,
                        "content": {
                            "multipart/form-data": {
                                "schema": {
                                    "type": "object",
                                    "anyOf": [{"required": ["images"]}, {"required": ["blobs"]}, {"required": ["source"]}],
                                    "properties": {
                                        "images": {
                                            "type": "array",
                                            "items": {
                                                "type": "string",
                                                "format": "binary",
                                            },
                                        },
                                        "source": {
                                            "type": "array",
                                            "items": {"type": "string"},
                                            "description": "Repeated JSON references {sample} or {run,item}, interleaved with images.",
                                        },
                                        "retain": {"type": "boolean", "default": False},
                                        "blobs": {
                                            "type": "string",
                                            "contentMediaType": "application/json",
                                            "contentSchema": {"type": "array", "items": {"$ref": "#/components/schemas/BlobRef"}},
                                        },
                                        "options": {
                                            "type": "string",
                                            "contentMediaType": "application/json",
                                            "contentSchema": {"$ref": "#/components/schemas/Options"},
                                        },
                                    },
                                }
                            }
                        },
                    }
        if f"{api}/jobs" in schema["paths"]:
            schema["paths"][f"{api}/jobs"]["post"]["requestBody"] = schema["paths"][f"{api}/runs"]["post"]["requestBody"]
        return schema

    app.openapi = generate
