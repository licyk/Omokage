"""Service events. Each has a name and is published on the notification ring.

Every event carries a snapshot, never a live object: the socket bridge serialises it later, on
the event loop, while services keep writing. The names are what the workbench subscribes to.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict


class Event(BaseModel):
    """A record with the server's wire shape: defaulted fields are always present in output."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    __event_name__: ClassVar[str] = ""

    def wire(self) -> dict[str, Any]:
        """The ring entry: the event's fields under its channel name."""
        return {"type": self.__event_name__, **self.model_dump(mode="json")}

    @classmethod
    def event_types(cls) -> dict[str, type[Event]]:
        """Every concrete event class by name, for the OpenAPI schema and the socket."""
        out: dict[str, type[Event]] = {}
        stack = list(cls.__subclasses__())
        while stack:
            sub = stack.pop()
            stack.extend(sub.__subclasses__())
            if sub.__event_name__:
                out[sub.__event_name__] = sub
        return dict(sorted(out.items()))


class ModelLoaded(Event):
    __event_name__ = "model_loaded"
    model: str
    device: str


class ModelUnloaded(Event):
    __event_name__ = "model_unloaded"
    model: str
    device: str


class ModelRegistered(Event):
    __event_name__ = "model_registered"
    model: str
    job: str | None = None


class ModelRemoved(Event):
    __event_name__ = "model_removed"
    model: str


class DownloadQueued(Event):
    __event_name__ = "download_queued"
    model: str
    job_id: str | None = None


class DownloadFinished(Event):
    __event_name__ = "download_finished"
    model: str
    job_id: str
    status: str
    completed: int
    total: int
    file: str
    file_bytes: int
    file_total: int | None
    error: str


class AssetReady(Event):
    __event_name__ = "asset_ready"
    sha256: str


class JobUpdated(Event):
    """A scheduled task changed state, or progressed."""

    __event_name__ = "job_updated"
    job: str
    kind: str
    model: str
    status: str
    waiting_for: str | None = None
    error: str | None = None
    step: int | None = None
    total: int | None = None
    progress: float | None = None
    """How far the task is, 0..1, when the kind has a fraction to report."""
    label: str | None = None
    """What the work is on now: the file a download is fetching, the batch a run is doing."""
    transfer: dict | None = None
    """A download's bytes, its speed and its time left, while it runs."""


class JobLog(Event):
    """Lines of a task's log, as they are written."""

    __event_name__ = "job_log"
    job: str
    lines: list[str]


class JobsChanged(Event):
    """Jobs were removed from the history."""

    __event_name__ = "jobs_changed"
    ids: list[str]


class RunEventForwarded(Event):
    """A run's own event (``run.started`` … ``run.finished``, ``item.result``), forwarded as it is."""

    __event_name__ = "run_event"
    event: dict[str, Any]

    def wire(self) -> dict[str, Any]:
        """The run's event itself, as the ring always carried it (``type: run.finished``), under the channel name."""
        return {"type": "run_event", **self.event, "event": self.event}


class ComputeChanged(Event):
    __event_name__ = "compute_changed"
    usage: dict[str, Any]


class SettingsChanged(Event):
    __event_name__ = "settings_changed"
    keys: list[str]


class SettingsError(Event):
    __event_name__ = "settings_error"
    message: str


class RemoteChanged(Event):
    __event_name__ = "remote_changed"
    host: str
    online: bool


class TrainingQueued(Event):
    __event_name__ = "training_queued"
    job: str


class TrainingRunning(Event):
    __event_name__ = "training_running"
    job: str
    device: str


class TrainingStep(Event):
    __event_name__ = "training_step"
    job: str
    step: int
    loss: float
    stage: str
    metrics: dict[str, float]


class TrainingFinished(Event):
    __event_name__ = "training_finished"
    job: str
    status: str


class PresetsChanged(Event):
    __event_name__ = "presets_changed"
    path: str = ""


class DatasetsChanged(Event):
    __event_name__ = "datasets_changed"
    path: str = ""


class OutputsChanged(Event):
    __event_name__ = "outputs_changed"
    path: str = ""


class ExperimentsChanged(Event):
    __event_name__ = "experiments_changed"
    path: str = ""


class ClientStateChanged(Event):
    __event_name__ = "client_state_changed"
    path: str = ""


class OperationProgress(Event):
    __event_name__ = "operation_progress"
    model: str
    operation: str
    step: str
    value: float
