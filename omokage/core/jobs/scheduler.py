"""Resource admission for detached work. The engine manager owns the actual model instances."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, deque
from collections.abc import Callable
from concurrent.futures import Future, wait
from contextlib import closing
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from threading import Event, RLock, Thread
from time import monotonic
from typing import Any

from omokage.core.events import JobLog, JobUpdated
from omokage.core.i18n import tr
from omokage.core.settings.service import Configuration

overcommit = ContextVar("gpu_overcommit", default=False)

PROGRESS_INTERVAL = 0.25
"""How often a running task's progress is published: often enough to look live, rarely enough that
a burst of channel writes cannot crowd out the work."""
TRANSFER_WINDOW = 5.0
"""A transfer's speed is measured over this many seconds, so it does not jump with every chunk."""


@dataclass
class Task:
    key: str
    kind: str
    model: str
    work: Callable[[], Any]
    resources: dict[str, float]
    priority: int
    stop: Event
    future: Future = field(default_factory=Future)
    state: str = "queued"
    waiting: str = ""
    force: bool = False


task_stop: ContextVar[Event | None] = ContextVar("task_stop", default=None)
task_origin: ContextVar[str] = ContextVar("task_origin", default="local")
task_id: ContextVar[str] = ContextVar("task_id", default="")
task_reporter: ContextVar[Reporter | None] = ContextVar("task_reporter", default=None)


class Reporter:
    """What the work running under a task reports: how far it is, and what it is transferring.

    Writes are throttled to ``PROGRESS_INTERVAL``; the last value of a burst is always sent, so a
    task that ends between two ticks still shows its final fraction.
    """

    def __init__(self, scheduler: Scheduler, key: str, kind: str, model: str) -> None:
        self.scheduler = scheduler
        self.key, self.kind, self.model = key, kind, model
        self.progress: float | None = None
        self.label: str | None = None
        self.transfer: dict | None = None
        self._samples: deque[tuple[float, int]] = deque()
        self._published = 0.0

    def report(self, value: float | None = None, label: str | None = None, *, force: bool = False) -> None:
        """Set how far the work is (0..1) and one line naming what it is doing."""
        if value is not None:
            self.progress = max(0.0, min(1.0, float(value)))
        if label is not None:
            self.label = label
        self._publish(force)

    def transferred(self, done: int, total: int | None, *, force: bool = False) -> None:
        """Bytes moved so far of ``total``, with the speed over the last few seconds."""
        now = monotonic()
        if self._samples and done < self._samples[-1][1]:
            self._samples.clear()
        self._samples.append((now, done))
        while len(self._samples) > 2 and now - self._samples[0][0] > TRANSFER_WINDOW:
            self._samples.popleft()
        speed = eta = None
        (t0, d0), (t1, d1) = self._samples[0], self._samples[-1]
        if t1 - t0 >= 0.5:
            speed = max(0.0, (d1 - d0) / (t1 - t0))
            eta = (total - done) / speed if speed and total else None
        self.transfer = {"done_bytes": done, "total_bytes": total, "bytes_per_second": speed, "eta_seconds": eta}
        if total:
            self.progress = max(0.0, min(1.0, done / total))
        self._publish(force)

    def _publish(self, force: bool = False) -> None:
        now = monotonic()
        if not force and now - self._published < PROGRESS_INTERVAL:
            return
        self._published = now
        self.scheduler.report(self.key, self.kind, self.model, self.progress, self.label, self.transfer)


def current_reporter() -> Reporter | None:
    """The reporter of the task the calling code runs under, when it runs under one.

    Work that is not a scheduled task (a foreground run, a direct call) has none, and reports
    nothing: there is no task card to keep up to date.
    """
    return task_reporter.get()


class Scheduler:
    def __init__(self, config: Configuration) -> None:
        self.config = config
        self.lock = RLock()
        self.active: dict[str, Task] = {}
        self.busy: Counter = Counter()
        with closing(sqlite3.connect(config.path)) as db, db:
            db.executescript("""
                UPDATE scheduled SET status='interrupted',waiting_for='' WHERE status IN ('queued','waiting','running');
            """)

    def submit(self, key: str, kind: str, model: str, resources: dict[str, float], priority: int, stop: Event, work: Callable[[], Any], *, request: dict | None = None) -> Future:
        context = copy_context()
        task = Task(key, kind, model, lambda: context.run(self._call, work, task), resources, priority, stop)
        with self.lock:
            self.active[key] = task
            with closing(sqlite3.connect(self.config.path)) as db, db:
                db.execute(
                    "INSERT INTO scheduled(id,kind,model,status,waiting_for,priority,error,resources,origin,request,created_at) VALUES(?,?,?,'queued','',?,'',?,?,?,CURRENT_TIMESTAMP)",
                    (key, kind, model, priority, json.dumps(resources), task_origin.get(), json.dumps(request) if request else None),
                )
            self.dispatch()
        return task.future

    def _call(self, work: Callable[[], Any], task: Task) -> Any:
        # The work inherits these for as long as it runs; the tokens put the context back when it ends,
        # so a thread that runs a second task does not report under the first one's key.
        stop = task_stop.set(task.stop)
        key = task_id.set(task.key)
        reporter = task_reporter.set(Reporter(self, task.key, task.kind, task.model))
        force = overcommit.set(task.force)
        try:
            return work()
        finally:
            task_stop.reset(stop)
            task_id.reset(key)
            task_reporter.reset(reporter)
            overcommit.reset(force)

    def report(self, key: str, kind: str, model: str, progress: float | None, label: str | None, transfer: dict | None) -> None:
        """Push what the running work last reported, for the task cards to follow it."""
        self.config.events.publish(JobUpdated(job=key, kind=kind, model=model, status="running", label=label, progress=progress, transfer=transfer))

    def capacity(self, resource: str) -> int:
        settings = self.config.value
        if resource in settings.resource_limits:
            return settings.resource_limits[resource]
        if resource == "io":
            return 2
        if resource in ("inference", "cpu") or resource.startswith("engine:"):
            return settings.inference_jobs
        return settings.device_jobs

    def dispatch(self) -> None:
        for task in sorted(self.active.values(), key=lambda t: -t.priority):
            if task.state == "running":
                continue
            blocked = next((r for r, n in task.resources.items() if self.busy[r] + n > self.capacity(r) and not (task.force and r.startswith(("cuda", "xpu", "mps")))), "")
            if blocked and not task.stop.is_set():
                if blocked != task.waiting:
                    self.update(task, "waiting", blocked)
                continue
            self.busy.update(task.resources)
            self.update(task, "running")
            Thread(target=self.execute, args=(task,), name=task.kind, daemon=True).start()

    def execute(self, task: Task) -> None:
        result, failure = None, None
        try:
            if not task.stop.is_set() or task.kind in ("inspect", "train", "download"):
                result = task.work()
        except BaseException as exc:
            failure = exc
        with self.lock:
            status = "cancelled" if task.stop.is_set() else "failed" if failure else "completed"
            if task.kind in ("inspect", "train"):
                table = "runs" if task.kind == "inspect" else "training"
                with closing(sqlite3.connect(self.config.path)) as db:
                    row = db.execute(f"SELECT status FROM {table} WHERE id=?", (task.key,)).fetchone()
                    if row and row[0] not in ("running", "queued"):
                        status = row[0]
            if isinstance(result, dict):
                if task.kind == "dataset_prepare" and result.get("errors") and not task.stop.is_set():
                    status = "partial" if result["updated"] else "failed"
                with closing(sqlite3.connect(self.config.path)) as db, db:
                    db.execute("UPDATE scheduled SET result=? WHERE id=?", (json.dumps(result), task.key))
            self.update(task, status, error=str(failure or ""))
            self.busy.subtract(task.resources)
            del self.active[task.key]
            self.dispatch()
        if failure:
            task.future.set_exception(failure)
        else:
            task.future.set_result(result)

    def log(self, key: str, line: str, *, step: bool = False) -> None:
        with closing(sqlite3.connect(self.config.path)) as db, db:
            db.execute("INSERT INTO task_log(job,line) VALUES(?,?)", (key, line))
            if step:
                db.execute("UPDATE scheduled SET step=? WHERE id=?", (line, key))
        self.config.events.publish(JobLog(job=key, lines=[line]))

    def update(self, task: Task, status: str, waiting: str = "", error: str = "") -> None:
        task.state, task.waiting = status, waiting
        reporter = task_reporter.get()
        with closing(sqlite3.connect(self.config.path)) as db, db:
            db.execute(
                """UPDATE scheduled SET status=?,waiting_for=?,error=?,started_at=CASE WHEN ?='running' THEN coalesce(started_at,CURRENT_TIMESTAMP) ELSE started_at END,
                finished_at=CASE WHEN ? NOT IN ('queued','waiting','running') THEN CURRENT_TIMESTAMP END WHERE id=?""",
                (status, waiting, error, status, status, task.key),
            )
            db.execute("INSERT INTO task_log(job,line) VALUES(?,?)", (task.key, error or status))
        self.config.events.publish(
            JobUpdated(
                job=task.key,
                kind=task.kind,
                model=task.model,
                status=status,
                waiting_for=waiting or None,
                error=error or None,
                progress=reporter.progress if reporter else None,
                label=reporter.label if reporter else None,
                transfer=reporter.transfer if reporter else None,
            )
        )

    def control(self, key: str, *, force: bool = False, priority: int | None = None, cancel: bool = False) -> None:
        with self.lock:
            task = self.active[key]
            if force:
                if not task.waiting.startswith(("cuda", "mps", "xpu")):
                    raise ValueError(tr("Job is not waiting for a GPU"))
                task.force = True
            if priority is not None:
                task.priority = priority
                with closing(sqlite3.connect(self.config.path)) as db, db:
                    db.execute("UPDATE scheduled SET priority=? WHERE id=?", (priority, key))
            if cancel:
                task.stop.set()
            self.dispatch()

    def close(self) -> None:
        with self.lock:
            futures = [task.future for task in self.active.values()]
            for task in self.active.values():
                task.stop.set()
            self.dispatch()
        wait(futures)
