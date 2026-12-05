"""The workbench's view of a scheduled task, whatever its kind."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JobKind = Literal["inspect", "train", "download", "asset_download", "model_import", "engine_op", "download_batch", "dataset_prepare"]
JobState = Literal["queued", "waiting", "running", "completed", "failed", "cancelled", "partial", "interrupted"]

ACTIVE_STATES: frozenset[str] = frozenset({"queued", "waiting", "running"})
FINISHED_STATES: frozenset[str] = frozenset({"completed", "failed", "cancelled", "partial", "interrupted"})


class Record(BaseModel):
    """Defaulted fields are always present in output, so the generated TypeScript types match what the server sends."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class ErrorInfo(Record):
    code: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)


class Transfer(Record):
    """Bytes moved by a download, with the rate over the last few seconds."""

    done_bytes: int
    total_bytes: int | None = None
    bytes_per_second: float | None = None
    eta_seconds: float | None = None


class Job(Record):
    id: str
    kind: JobKind
    title: str
    state: JobState
    waiting_for: str | None = None
    """The resource it waits for: ``cuda:0``, ``engine:wd-tagger``, ``io``."""
    progress: float | None = None
    """0..1 while it runs, from its items or steps; ``None`` while indeterminate."""
    step: str | None = None
    """How far it is, in words: ``3/12`` items, step ``40`` of a training job, the file being downloaded."""
    message: str | None = None
    error: ErrorInfo | None = None
    request: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    origin: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    can_retry: bool = False
    can_run_anyway: bool = False
    transfer: Transfer | None = None


class JobPage(Record):
    items: list[Job]
    total: int


class JobLog(Record):
    job_id: str
    offset: int
    next_offset: int
    lines: list[str]
