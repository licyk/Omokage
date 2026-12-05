"""Durable image jobs and a bounded stream of service notifications."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from collections.abc import Callable
from contextlib import closing
from functools import partial
from pathlib import Path
from uuid import uuid4

from omokage.core.events import JobsChanged, JobUpdated, RunEventForwarded
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService, Run
from omokage.core.jobs.scheduler import Scheduler


class Jobs:
    def __init__(self, service: InspectService) -> None:
        self.service = service
        self.path = service.path
        self.root = self.path.parent / "job-inputs"
        self.events = service.config.events
        self.scheduler = Scheduler(service.config)
        service.manager.downloads.scheduler = self.scheduler
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                UPDATE runs SET status='interrupted' WHERE status IN ('queued','running') AND id IN (SELECT id FROM jobs);
            """)

    def retain(self, options: Options, inputs: list[Input]) -> Run:
        folder = self.root / uuid4().hex
        folder.mkdir(parents=True)
        try:
            for index, image in enumerate(inputs):
                dest = folder / str(index)
                if isinstance(image.source, Path):
                    if image.source.is_relative_to(self.root) or image.sample_id:
                        try:
                            os.link(image.source, dest)
                            continue
                        except OSError:
                            pass
                    shutil.copyfile(image.source, dest)
                else:
                    with dest.open("wb") as stream:
                        digest = hashlib.sha256()
                        while chunk := image.source.read(1 << 20):
                            stream.write(chunk)
                            digest.update(chunk)
                        image.sha256 = digest.hexdigest()
            # The caption beside the original still belongs to this image: the copy is only what is read.
            stored = [Input(image.name, folder / str(i), image.sidecar, sample_id=image.sample_id, sha256=image.sha256) for i, image in enumerate(inputs)]
            return self.service.create(options, stored, retained_folder=folder.name)
        except BaseException:
            shutil.rmtree(folder)
            raise

    def submit(self, options: Options, inputs: list[Input]) -> Run:
        return self.enqueue(self.retain(options, inputs))

    def enqueue(self, run: Run) -> Run:
        options = run.options
        self.events.publish(JobUpdated(job=run.id, kind="inspect", model=run.model.id, status="queued"))
        device = run.device or self.service.manager.device(run.model, run.options)
        run.device = device
        weight = 1 / self.service.manager.batch_limit(run.model, options, self.service.config.value.micro_batch) if len(run.inputs) == 1 and not run.params.get("doSample") else 1
        self.scheduler.submit(
            run.id, "inspect", run.model.id, {device: weight, "inference": weight, "engine:" + run.model.parameters: weight}, options.priority, run.stop, partial(self.execute, run)
        )
        return run

    def execute(self, run: Run, notify: Callable[[dict], None] | None = None) -> None:
        with closing(sqlite3.connect(self.path)) as db:
            for event in self.service.events(run):
                if notify:
                    notify(event)
                if event["type"] == "text.delta":
                    continue
                # The event as it is: an ``item.result`` carries its text, tags and timings, and a
                # client that only ever hears this stream has nowhere else to read them from.
                record = event
                with db:
                    db.execute("INSERT INTO job_log VALUES(?,?,?)", (run.id, event["seq"], json.dumps(record)))
                self.events.publish(RunEventForwarded(event=record))

    def source(self, run_id: str, item: int) -> Input:
        if item < 0:
            raise KeyError(run_id)
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                """SELECT folder,files,s.sample,coalesce(json_extract(jobs.digests,'$[' || :item || ']'),p.sha256) FROM jobs LEFT JOIN items i ON i.run_id=jobs.id AND i.item_id=:item
                LEFT JOIN run_samples s ON s.run_id=jobs.id AND s.item_id=:item LEFT JOIN samples p ON p.id=s.sample WHERE jobs.id=:run AND coalesce(i.hidden,0)=0""",
                {"run": run_id, "item": item},
            ).fetchone()
        if not row:
            raise KeyError(run_id)
        path = self.root / row[0] / str(item)
        names = json.loads(row[1])
        if not 0 <= item < len(names) or not path.is_file():
            raise KeyError(run_id)
        return Input(names[item], path, sample_id=row[2], sha256=row[3])

    def retry(self, run_id: str, failed_only: bool = False) -> Run:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT folder,files,options,status,digests FROM jobs JOIN runs USING(id) WHERE id=?", (run_id,)).fetchone()
            completed = {i for (i,) in db.execute("SELECT item_id FROM items WHERE run_id=? AND json_extract(result,'$.type')='item.result'", (run_id,))} if failed_only else set()
            samples = {
                i: (sample, sha) for i, sample, sha in db.execute("SELECT item_id,sample,sha256 FROM run_samples LEFT JOIN samples ON samples.id=sample WHERE run_id=?", (run_id,))
            }
        if not row:
            raise KeyError(run_id)
        if row[3] in ("running", "queued"):
            raise ValueError(tr("Job is active"))
        names = json.loads(row[1])
        hashes = json.loads(row[4]) if row[4] else [None] * len(names)
        inputs = []
        for i, name in enumerate(names):
            if i not in completed:
                sample, sha = samples.get(i, (None, None))
                inputs.append(Input(name, self.root / row[0] / str(i), sample_id=sample, sha256=hashes[i] or sha))
        if not inputs:
            raise ValueError(tr("All inputs completed successfully"))
        options = Options.model_validate_json(row[2])
        if failed_only:
            return self.submit(options, inputs)
        return self.enqueue(self.service.create(options, inputs, retained_folder=row[0]))

    def remove(self, run_id: str) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute("SELECT status,folder FROM runs LEFT JOIN jobs USING(id) WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise KeyError(run_id)
            if row[0] in ("running", "queued"):
                raise ValueError(tr("Job is active"))
            for table, key in (("scheduled", "id"), ("job_log", "id"), ("task_log", "job"), ("jobs", "id")):
                db.execute(f"DELETE FROM {table} WHERE {key}=?", (run_id,))
            db.execute("UPDATE runs SET archived=1 WHERE id=?", (run_id,))
            last = row[1] and not db.execute("SELECT 1 FROM jobs WHERE folder=?", (row[1],)).fetchone()
        if last:
            shutil.rmtree(self.root / row[1], ignore_errors=True)
        self.events.publish(JobsChanged(ids=[run_id]))

    def close(self) -> None:
        for run in list(self.service.active.values()):
            run.stop.set()
        self.scheduler.close()
