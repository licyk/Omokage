from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Generator, Iterator
from contextlib import closing
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from time import monotonic
from typing import Any, BinaryIO
from uuid import uuid4

from PIL import Image, ImageOps

from omokage.core.events import RunEventForwarded
from omokage.core.i18n import tr
from omokage.core.inference.batching import Batcher, GroupStop
from omokage.core.inference.request import Options
from omokage.core.inference.sidecar import Sidecar
from omokage.core.jobs.scheduler import current_reporter
from omokage.core.models.catalog import Model, manifest
from omokage.core.settings.service import Configuration, data_root
from omokage.runtime.compute import WeightBudgetError, fallback_options, is_oom, release_cache
from omokage.runtime.engine import Engine
from omokage.runtime.manager import ModelManager


@dataclass
class Input:
    name: str
    source: Path | BinaryIO
    sidecar: Sidecar | None = None
    sample_id: str | None = None
    sha256: str | None = None
    scoped_read: Callable[[], bytes] | None = None
    scoped_sidecar: Callable[[], Sidecar] | None = None


def load_image(source: Path | BinaryIO, model: Model) -> Image.Image:
    with Image.open(source) as original:
        if model.parameters == "sd-tags":
            return original.copy()
        if model.family in ("sd-blip", "sd-git"):
            return original.convert("RGB")
        oriented = ImageOps.exif_transpose(original)
        return oriented if oriented.mode == "RGB" else oriented.convert("RGB")


class Run:
    def __init__(self, options: Options, inputs: list[Input], model_attention: str | None = None) -> None:
        self.model, self.params = options.resolve(model_attention)
        if options._local_path:
            local_files = [Path(f).name for f in self.model.files] if self.model.family == "sd-cl-onnx" else self.model.files
            self.model = replace(self.model, revision="local", files=local_files)
        self.id = uuid4().hex
        self.options = options
        self.training_excludes: list[str] = []
        self.effective = options
        self.reduced = False
        self.recovery: list[str] = []
        self.device = ""
        self.inputs = inputs
        self.stop = threading.Event()
        self.seq = 0

    def resolved_options(self) -> dict:
        effective = self.options.model_dump()
        effective.update(params=self.params, preset=None)
        if self.options._local_path:
            effective["model_path"] = str(self.options._local_path)
        return effective

    def event(self, kind: str, **data: Any) -> dict[str, Any]:
        self.seq += 1
        return {"type": kind, "seq": self.seq, "run_id": self.id, **data}


def candidate_signature(revision: str, options: dict, target: str | None) -> str:
    effective = {k: v for k, v in options.items() if k not in ("timeout", "priority")}
    return hashlib.sha256(json.dumps([revision, effective, target], sort_keys=True).encode()).hexdigest()


class BatchMemoryError(Exception):
    def __init__(self, message: str, remaining: set[int]) -> None:
        super().__init__(message)
        self.remaining = remaining


class InspectService:
    def __init__(self, data_dir: Path | None = None, *, settings_path: Path | None = None, overrides: dict | None = None) -> None:
        root = data_root(data_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "runs.sqlite3"
        self.config = Configuration(self.path, settings_path, overrides)
        self.active: dict[str, Run] = {}
        self.last_errors: dict[str, str] = {}
        self.manager = ModelManager(self.config)
        self.batcher = Batcher(self)

    def resolve_options(self, options: Options, db: sqlite3.Connection) -> Options:
        defaults = self.config.value.defaults
        preset = options.preset or defaults.get("preset")
        selected = {}
        if preset:
            record = db.execute("SELECT options FROM presets WHERE name=?", (preset,)).fetchone()
            if not record:
                raise ValueError(tr("Unknown preset: {preset}", preset=preset))
            selected = json.loads(record[0])
        explicit = options.model_dump(exclude_unset=True)
        model = manifest()[0].get(explicit.get("model", selected.get("model", defaults.get("model", options.model))))
        policy = self.config.value.engines.get(model.parameters, {}).get("defaults", {}) if model else {}
        defaults = defaults | policy | selected
        if defaults:
            resolved = Options.model_validate(defaults | explicit)
            resolved._local_path = options._local_path
            resolved._forwarded = options._forwarded
            options = resolved
        else:
            options = options.model_copy()
        return options

    def prepare(self, options: Options, inputs: list[Input], db: sqlite3.Connection) -> Run:
        options = self.resolve_options(options, db)
        model = manifest()[0].get(options.model)
        run = Run(options, inputs, self.config.value.engines.get(model.parameters, {}).get("attention") if model else None)
        from omokage.core.models.plugins import enabled

        variant = run.model.template or run.model.id
        meta = enabled(run.model.parameters, self.config.value.engines.get(run.model.parameters, {}), variant)
        run.training_excludes = list(dict.fromkeys([*meta.get("training_excludes", []), *meta.get("variant_licences", {}).get(variant, {}).get("training_excludes", [])]))
        if destination := self.config.value.destination(run.model.parameters):
            options._remote = destination
            if options._forwarded:
                raise ValueError(tr("Remote engine routing loop"))
            run.device = "remote:" + run.model.parameters
        return run

    def preview(self, options: Options) -> dict:
        with closing(sqlite3.connect(self.path)) as db:
            run = self.prepare(options, [], db)
        beams = run.params.get("numBeams", 1)
        if run.model.family == "sd-blip" and run.params.get("doSample"):
            beams = 1
        return {
            "model": run.model.id,
            "revision": run.model.revision,
            "target": run.options._remote[0] if run.options._remote else "local",
            "device": run.options.device if run.options._remote else self.manager.device(run.model, run.options),
            "output": "tags_per_image" if run.model.mode == "tags" else "text_delta" if beams == 1 else "caption_per_image",
            "options": run.resolved_options(),
        }

    def create(self, options: Options, inputs: list[Input], *, retained_folder: str | None = None) -> Run:
        if not inputs:
            raise ValueError(tr("Select at least one image"))
        with closing(sqlite3.connect(self.path)) as db, db:
            run = self.prepare(options, inputs, db)
            db.execute(
                "INSERT INTO runs(id,status,model,total,options) VALUES(?,?,?,?,?)",
                (
                    run.id,
                    "queued",
                    run.model.id,
                    len(inputs),
                    json.dumps(run.resolved_options(), ensure_ascii=False),
                ),
            )
            if retained_folder is not None:
                db.execute(
                    "INSERT INTO jobs(id,folder,files,digests) VALUES(?,?,?,?)",
                    (run.id, retained_folder, json.dumps([image.name for image in inputs]), json.dumps([image.sha256 for image in inputs])),
                )
            samples = [(run.id, i, image.sample_id) for i, image in enumerate(inputs) if image.sample_id]
            if samples:
                signature = candidate_signature(run.model.revision, run.resolved_options(), run.options._remote[0] if run.options._remote else None)
                db.executemany(
                    "INSERT INTO run_samples(run_id,item_id,sample,signature) VALUES(?,?,?,?)", [(*row, signature + ":" + (inputs[row[1]].sha256 or "")) for row in samples]
                )
        self.active[run.id] = run
        return run

    def get(self, run_id: str) -> dict[str, Any]:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT status,model,total,options,seconds FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(run_id)
            items = [
                json.loads(item[0])
                for item in db.execute(
                    "SELECT result FROM items WHERE run_id=? ORDER BY item_id",
                    (run_id,),
                )
            ]
        failed = sum(item["type"] == "item.error" for item in items)
        skipped = sum(item.get("write_status") == "skipped" for item in items)
        return {
            "counts": counts(row[2], len(items), failed, skipped),
            "run_id": run_id,
            "status": row[0],
            "model": row[1],
            "total": row[2],
            "options": json.loads(row[3]),
            "items": items,
            "seconds": row[4],
        }

    def cancel(self, run_id: str) -> dict[str, Any]:
        run = self.active.get(run_id)
        if run:
            run.stop.set()
            if scheduler := self.manager.downloads.scheduler:
                with scheduler.lock:
                    scheduler.dispatch()
        return self.get(run_id)

    def events(self, run: Run) -> Generator[dict, None, None]:
        db = sqlite3.connect(self.path)
        done = skipped = failed = 0
        status = "cancelled"
        started = monotonic()
        first: dict[int, float] = {}
        timer = threading.Timer(run.options.timeout, run.stop.set) if run.options.timeout else None
        if timer:
            timer.start()
        try:
            self.config.events.publish(RunEventForwarded(event=run.event("run.started", model=run.model.id, total=len(run.inputs))))
            yield run.event("run.started", model=run.model.id, total=len(run.inputs))
            if not run.stop.is_set():
                db.execute("UPDATE runs SET status='running' WHERE id=?", (run.id,))
                db.commit()
                for event in self._images(run):
                    if run.stop.is_set():
                        break
                    if event["type"] == "text.delta" and event["item_id"] not in first and event.get("delta"):
                        first[event["item_id"]] = monotonic() - started
                    if event["type"] == "item.reset":
                        first.pop(event["item_id"], None)
                    if event["type"] == "item.result":
                        elapsed = monotonic() - started
                        event["timings"] = {"load": event.pop("load_seconds", 0.0), "first_output": first.pop(event["item_id"], elapsed), "total": elapsed}
                        event.setdefault("licence", run.model.license or "")
                        event["training_excludes"] = list(dict.fromkeys([*event.get("training_excludes", []), *run.training_excludes]))
                    if event["type"] in ("item.error", "item.result"):
                        if event["type"] == "item.error":
                            self.last_errors[run.model.parameters] = event.get("message", "")
                        done += 1
                        failed += event["type"] == "item.error"
                        skipped += event.get("write_status") == "skipped"
                        if report := current_reporter():
                            report.report(value=done / len(run.inputs), label=event.get("name"))
                        db.execute(
                            "INSERT INTO items(run_id,item_id,result) VALUES(?,?,?)",
                            (
                                run.id,
                                event["item_id"],
                                json.dumps(event, ensure_ascii=False),
                            ),
                        )
                        db.commit()
                    yield event
                if not run.stop.is_set():
                    status = "failed" if failed == len(run.inputs) else ("partial" if failed else "completed")
        except Exception as exc:
            status = "failed"
            self.last_errors[run.model.parameters] = str(exc)
            terminal = run.event("run.error", status=status, message=str(exc))
        else:
            if timer and run.options.timeout and status == "cancelled" and monotonic() - started >= run.options.timeout:
                status = "failed"
                terminal = run.event("run.error", status=status, code="timeout", message=tr("Inference timed out"))
            else:
                terminal = run.event("run.finished", status=status)
        finally:
            if timer:
                timer.cancel()
            seconds = monotonic() - started
            db.execute("UPDATE runs SET status=?,seconds=? WHERE id=?", (status, seconds, run.id))
            db.commit()
            db.close()
            self.active.pop(run.id, None)
            self.config.events.publish(RunEventForwarded(event={"type": "run.finished", "run_id": run.id, "status": status}))
        terminal["seconds"] = seconds
        terminal["counts"] = counts(len(run.inputs), done, failed, skipped)
        yield terminal

    def _images(self, run: Run) -> Iterator[dict]:
        offset = 0
        while offset < len(run.inputs):
            start = offset
            offset += run.effective.batch_size
            if run.stop.is_set():
                return
            images, identifiers = [], []
            guarded = []
            try:
                for i, item in enumerate(run.inputs[start:offset], start):
                    if run.stop.is_set():
                        return
                    yield run.event("item.started", item_id=i, name=item.name)
                    try:
                        if item.scoped_read:
                            stream: BinaryIO = BytesIO(item.scoped_read())
                            guarded.append((item, item.source, stream))
                            item.source = stream
                            if item.scoped_sidecar:
                                item.sidecar = item.scoped_sidecar()
                        target = item.sidecar
                        if target and target.skipped:
                            yield run.event(
                                "item.result",
                                item_id=i,
                                name=item.name,
                                model=run.model.id,
                                revision=run.model.revision,
                                text=(target.previous or b"").decode("utf-8"),
                                sidecar=str(target.path),
                                write_status="skipped",
                                tags=[],
                            )
                            continue
                        if run.effective._remote:
                            identifiers.append(i)
                            continue
                        if not isinstance(item.source, Path):
                            item.source.seek(0)
                        images.append(load_image(item.source, run.model))
                        identifiers.append(i)
                    except (OSError, ValueError, Image.DecompressionBombError) as exc:
                        yield run.event("item.error", item_id=i, name=item.name, message=str(exc))
                if not identifiers:
                    continue
                if not run.device:
                    run.device = self.manager.device(run.model, run.options)
                limit = self.config.value.micro_batch
                # Scoped inputs are opened and verified for this batch, not shared between views.
                if not guarded and limit > 1 and len(identifiers) == 1 and not run.params.get("doSample") and not run.reduced:
                    limit = self.manager.batch_limit(run.model, run.effective, limit)
                    if limit > 1:
                        yield from self.batcher.inspect(run, identifiers[0], images[0] if images else None, limit)
                        continue
                yield from self.execute_batch(run, identifiers, images)
            finally:
                for item, original, stream in guarded:
                    item.source = original
                    stream.close()

    def execute_batch(self, run: Run, identifiers: list[int], images: list[Image.Image]) -> Generator[dict, None, None]:
        while not run.stop.is_set():
            device = run.device
            with self.manager.lease(device, run.model.id, run.stop) as slot:
                if slot is None or run.stop.is_set():
                    return
                state = None
                try:
                    loading = monotonic()
                    engine = self.manager.load(slot, run.model, run.effective, device)
                    load_seconds = monotonic() - loading
                    if run.params.get("doSample") and (run.effective.oom_fallback or run.effective.retry_memory) and device.startswith(("cuda", "xpu", "mps")):
                        state = run.effective._generator(device).get_state()
                    yield from self._infer(run, engine, identifiers, images, load_seconds)
                    return
                except Exception as exc:
                    if not (run.effective.oom_fallback or run.effective.retry_memory) or device == "cpu" or device.startswith("remote:"):
                        raise
                    split = run.effective.oom_fallback and isinstance(exc, BatchMemoryError) and len(images) > 1
                    if isinstance(exc, BatchMemoryError):
                        pending = [(item, img) for item, img in zip(identifiers, images, strict=True) if item in exc.remaining]
                        identifiers = [item for item, _ in pending]
                        images = [img for _, img in pending]
                    elif not is_oom(exc) and not (isinstance(exc, WeightBudgetError) and (run.reduced or self.config.value.vram_limit_mb)):
                        raise
                    if not run.effective.oom_fallback and (run.reduced or not device.startswith("cuda") or run.model.family.endswith("savedmodel")):
                        raise
                    message = str(exc)
                if state is not None:
                    run.effective._generator(device).set_state(state)
                for key in list(slot.entries):
                    slot.discard(key)
                release_cache(device)
                if split:
                    run.effective = run.effective.model_copy(update={"batch_size": 1})
                else:
                    recovered = fallback_options(run.model, run.effective, device, run.reduced or not run.effective.retry_memory)
                    if recovered.device == "cpu" and not run.effective.oom_fallback:
                        raise RuntimeError(message)
                    run.effective = recovered
                    run.reduced = True
            run.device = self.manager.device(run.model, run.effective)
            run.recovery.append(message)
            yield run.event("run.fallback", device=run.device, weight_budget_mb=run.effective.weight_budget_mb, batch_size=run.effective.batch_size, message=message)
            if split:
                for item, image in zip(identifiers, images, strict=True):
                    yield from self.execute_batch(run, [item], [image])
                return
            if not images:
                return

    def _infer(self, run: Run, engine: Engine, identifiers: list[int], images: list[Image.Image], load_seconds: float) -> Iterator[dict]:
        touched, finished = set(), set()
        if run.effective._remote:
            run.effective._sources = [(run.inputs[i].name, run.inputs[i].source, run.inputs[i].sha256) for i in identifiers]
        try:
            for index, kind, payload in engine.infer(images, run.effective, run.params, run.stop):
                if run.stop.is_set():
                    return
                if kind in ("run.progress", "run.warning"):
                    self.config.events.publish(RunEventForwarded(event={"type": kind, "run_id": run.id, **payload}))
                    yield run.event(kind, **payload)
                    continue
                if kind == "run.fallback":
                    yield run.event(kind, **payload)
                    continue
                item = identifiers[index]
                touched.add(index)
                if kind == "item.result":
                    if isinstance(run.stop, GroupStop) and run.stop.tickets[item].run.stop.is_set():
                        finished.add(index)
                        continue
                    payload["load_seconds"] = payload.get("timings", {}).get("load", load_seconds)
                    payload.update(
                        model=run.model.id,
                        revision=payload.get("revision", run.model.revision),
                        **engine.metadata,
                        compute_device=payload.get("compute_device") or ("cpu" if engine.metadata["device"] in ("cpu", "CPUExecutionProvider", "/CPU:0") else run.device),
                    )
                    if run.recovery:
                        payload["recovery"] = list(run.recovery)
                    if not payload["text"].strip():
                        kind, payload = (
                            "item.error",
                            {"message": tr("Model returned an empty result")},
                        )
                    elif target := run.inputs[item].sidecar:
                        try:
                            payload.update(
                                target.save(
                                    payload["text"],
                                    run.options.postprocess.separator,
                                    run.model.parameters.startswith("sd-"),
                                )
                            )
                        except (OSError, ValueError) as exc:
                            kind, payload = "item.error", {"message": str(exc)}
                    finished.add(index)
                yield run.event(kind, item_id=item, name=run.inputs[item].name, **payload)
        except Exception as exc:
            if run.device != "cpu" and not run.device.startswith("remote:") and (run.effective.oom_fallback or run.effective.retry_memory) and is_oom(exc):
                for index in touched - finished:
                    yield run.event("item.reset", item_id=identifiers[index], name=run.inputs[identifiers[index]].name, message=str(exc))
                raise BatchMemoryError(str(exc), {item for i, item in enumerate(identifiers) if i not in finished}) from exc
            for index, item in enumerate(identifiers):
                if run.stop.is_set():
                    return
                if index in finished:
                    continue
                if len(identifiers) > 1 and index not in touched and not run.params.get("doSample"):
                    try:
                        yield from self._infer(run, engine, [item], images[index : index + 1], load_seconds)
                    except BatchMemoryError as failure:
                        failure.remaining.update(identifiers[j] for j in range(index + 1, len(images)) if j not in finished)
                        for j in touched - finished:
                            if j > index:
                                yield run.event("item.reset", item_id=identifiers[j], name=run.inputs[identifiers[j]].name, message=str(exc))
                        raise
                else:
                    yield run.event(
                        "item.error",
                        item_id=item,
                        name=run.inputs[item].name,
                        message=str(exc),
                    )


def counts(total: int, done: int, failed: int, skipped: int) -> dict[str, int]:
    return {
        "completed": done - failed - skipped,
        "failed": failed,
        "skipped": skipped,
        "remaining": total - done,
    }
