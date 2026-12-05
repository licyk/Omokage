"""Background BLIP caption fine-tuning using reviewed samples and the device scheduler."""

import json
import shutil
import sqlite3
from functools import cache, partial
from pathlib import Path
from threading import Event
from uuid import uuid4

from pydantic import Field

from omokage.core.datasets.service import Datasets
from omokage.core.errors import DomainError
from omokage.core.events import ModelRegistered, TrainingFinished, TrainingQueued, TrainingRunning, TrainingStep
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, load_image
from omokage.core.models.catalog import Model, manifest
from omokage.core.models.plugins import descriptor, enabled
from omokage.core.models.user_models import register
from omokage.core.notifications import Events
from omokage.core.settings.models import TrainingDefaults
from omokage.core.settings.service import Configuration
from omokage.core.training.process import run_worker
from omokage.runtime.compute import release_cache
from omokage.runtime.manager import ModelManager


def methods(model_id: str) -> dict:
    model = manifest()[0].get(model_id)
    if not model:
        return {}
    builtins = (
        {
            "decoder-last-layer": {
                "attention_modes": ["auto", "eager"],
                "training_memory_ratio": 1.6,
                "hyperparams": {"weight_decay": {"type": "number", "default": 0.01, "min": 0, "step": 0.001}},
            }
        }
        if model.family == "blip"
        else {}
    )
    return builtins | descriptor(model.parameters).get("training_methods", {})


class TrainOptions(TrainingDefaults):
    validation_samples: list[str] = Field(default_factory=list)
    validation_stages: list[str] = Field(default_factory=lambda: ["fit"])
    hyperparams: dict = Field(default_factory=dict)
    dataset: str
    model: str = "blip-large"
    method: str = "decoder-last-layer"
    priority: int = 0
    steps: int = Field(default=10, gt=0)
    learning_rate: float = Field(default=1e-5, gt=0)


class Training:
    def __init__(self, data: Datasets, manager: ModelManager, events: Events) -> None:
        self.data = data
        self.manager = manager
        self.events = events
        scheduler = manager.downloads.scheduler
        assert scheduler is not None
        self.scheduler = scheduler
        self.active: dict[str, Event] = {}
        with data.db() as db:
            db.executescript("""
                UPDATE training_stages SET status='interrupted' WHERE status IN ('running','queued');
                UPDATE training SET status='interrupted' WHERE status IN ('queued','running');
            """)

    def resolve(self, options: TrainOptions) -> TrainOptions:
        config = self.manager.config
        defaults = config.value.training.model_dump() if config else {}
        return TrainOptions.model_validate(defaults | options.model_dump(exclude_unset=True))

    def submit(self, options: TrainOptions, *, register_output: bool = True, experiment: str = "", stages: list[dict] | None = None, artifacts: dict | None = None) -> str:
        options = self.resolve(options)
        model = manifest()[0].get(options.model)
        method = methods(options.model).get(options.method)
        if not model or method is None:
            raise ValueError(tr("Unsupported training method"))
        if reason := method_refusal(model, options.method, method, self.manager.config):
            raise ValueError(reason)
        if (modes := method.get("attention_modes")) and options.attention not in modes:
            raise ValueError(tr("Training method supports attention modes: {modes}", modes=", ".join(modes)))
        samples, _ = self.data.training_samples(options.dataset)
        if any(set(sample["training_excludes"]).intersection(("*", model.parameters, model.id, model.template)) for sample in samples):
            raise DomainError("training_excluded", 422, tr("Sample licence excludes this training target"))
        if not samples:
            raise ValueError(tr("Review at least one caption before training"))
        if self.manager.config:
            enabled(model.parameters, self.manager.config.value.engines.get(model.parameters, {}), model.template or model.id)
        device = self.manager.device(model, Options(model=model.id, device=options.device))
        validation = self.data.selected_inputs(options.dataset, options.validation_samples) if options.validation_samples else []
        if validation:
            valid_stages = {s["id"] for s in method.get("stages", [])} or {"fit"}
            if not options.validation_stages or set(options.validation_stages) - valid_stages:
                raise ValueError(tr("Select valid validation stages"))
        if stages is None:
            stages = method.get("stages") or [{"id": "fit", "entry": method.get("entry")}]
        job = uuid4().hex
        with self.data.db() as db:
            db.execute("INSERT INTO training VALUES(?,?,?,'queued',NULL,NULL)", (job, options.dataset, options.model_dump_json()))
            db.executemany(
                "INSERT INTO training_stages(job,experiment,stage,signature,status) VALUES(?,?,?,?,'queued')", [(job, experiment, s["id"], s.get("signature", "")) for s in stages]
            )
        stop = self.active[job] = Event()
        self.events.publish(TrainingQueued(job=job))
        self.scheduler.submit(
            job,
            "train",
            model.id,
            {device: 1, "engine:" + model.parameters: 1},
            options.priority,
            stop,
            partial(self.execute, job, model, device, options, samples, stop, register_output, stages, artifacts or {}, bool(method.get("stages")), validation),
            request={"experiment": experiment, "register": register_output, "stages": [s["id"] for s in stages] if method.get("stages") else []},
        )
        return job

    def execute(
        self,
        job: str,
        model: Model,
        device: str,
        options: TrainOptions,
        samples: list[dict],
        stop: Event,
        register_output: bool,
        stages: list[dict],
        artifacts: dict,
        pipeline: bool,
        validation: list[Input],
    ) -> None:
        folder = self.data.path.parent / "training" / job
        folder.mkdir(parents=True)
        pending = folder / "pending"
        current = ""
        status, artifact, error = "cancelled", None, None
        try:
            with self.manager.lease(device, model.id, stop) as slot:
                if slot and not stop.is_set():
                    path = self.manager.downloads.acquire(model)
                    for key in list(slot.entries):
                        slot.discard(key)
                    release_cache(device)
                    with self.data.db() as db:
                        db.execute("UPDATE training SET status='running' WHERE id=?", (job,))
                    self.events.publish(TrainingRunning(job=job, device=device))
                    rows = [row | {"path": str(self.data.images / row["id"])} for row in samples]
                    if validation and any(s["id"] in options.validation_stages for s in stages):
                        self.preview(job, "base", path, model, device, validation, stop)
                    for index, stage in enumerate(stages):
                        if stop.is_set():
                            break
                        current = stage["id"]
                        with self.data.db() as db:
                            db.execute("UPDATE training_stages SET status='running' WHERE job=? AND stage=?", (job, current))
                        pending.mkdir()
                        spec = {
                            "path": str(path),
                            "device": device,
                            "options": options.model_dump(),
                            "fast": self.manager.config.value.fast if self.manager.config else [],
                            "samples": rows,
                            "output": str(pending),
                            "stage": current,
                            "entry": stage.get("entry"),
                            "pipeline": pipeline,
                            "artifacts": artifacts,
                        }
                        with self.data.db() as metrics_db:
                            result = run_worker(spec, folder / "worker.log", stop, partial(self.step, metrics_db, job))
                        if stop.is_set():
                            break
                        target = folder / str(index)
                        pending.rename(target)
                        artifacts[current] = str(target)
                        if validation and current in options.validation_stages:
                            self.preview(job, current, target, model, device, validation, stop)
                        with self.data.db() as db:
                            db.execute("UPDATE training_stages SET status='completed',artifact=? WHERE job=? AND stage=?", (str(target), job, current))
                            if result.get("peak_bytes"):
                                profile = memory_profile(model, options, result["hardware"], options.memory, current)
                                db.execute(
                                    "INSERT INTO training_peaks VALUES(?,?) ON CONFLICT(profile) DO UPDATE SET bytes=max(bytes,excluded.bytes)", (profile, result["peak_bytes"])
                                )
                    if not stop.is_set():
                        status, artifact = "completed", artifacts[current]
            if artifact and register_output:
                registered = register(Path(artifact), job, model.id)
                with self.data.db() as db:
                    db.execute("INSERT INTO trained_models VALUES(?,?)", (job, registered.id))
                self.events.publish(ModelRegistered(model=registered.id, job=job))
        except Exception as exc:
            status, error = ("cancelled", None) if stop.is_set() else ("failed", str(exc))
        finally:
            shutil.rmtree(pending, ignore_errors=True)
            with self.data.db() as db:
                db.execute("UPDATE training_stages SET status=?,error=? WHERE job=? AND status='running'", (status, error, job))
                db.execute("UPDATE training_stages SET status='cancelled' WHERE job=? AND status='queued'", (job,))
                db.execute("UPDATE training SET status=?,artifact=?,error=? WHERE id=?", (status, artifact, error, job))
            self.active.pop(job, None)
            self.events.publish(TrainingFinished(job=job, status=status))

    def preview(self, job: str, stage: str, path: Path, model: Model, device: str, inputs: list[Input], stop: Event) -> None:
        from omokage.runtime.engine import engine_type

        options = Options(model=model.id, device=device, prompt="", seed=42)
        rows = []
        engine = None
        try:
            _, params = options.resolve()
            engine = engine_type(model)(model, path, options)
            for image in inputs:
                if stop.is_set():
                    break
                try:
                    with load_image(image.source, model) as pixels:
                        text = next(data["text"] for _, kind, data in engine.infer([pixels], options, params, stop) if kind == "item.result")
                    rows.append((job, stage, image.sample_id, image.name, text, None))
                except Exception as exc:
                    if not stop.is_set():
                        rows.append((job, stage, image.sample_id, image.name, None, str(exc) or tr("Model returned an empty result")))
        except Exception as exc:
            rows.extend((job, stage, image.sample_id, image.name, None, str(exc)) for image in inputs)
        finally:
            if engine:
                engine.close()
            release_cache(device)
        with self.data.db() as db:
            db.executemany("INSERT OR REPLACE INTO validation_outputs VALUES(?,?,?,?,?,?)", rows)

    def step(self, db: sqlite3.Connection, job: str, step: int, loss: float, metrics: dict[str, float] | None = None, stage: str = "fit") -> None:
        values = {"loss": loss} | (metrics or {})
        with db:
            db.execute("INSERT OR REPLACE INTO training_steps VALUES(?,?,?)", (job, step, loss))
            db.execute("INSERT OR REPLACE INTO training_metrics VALUES(?,?,?,?)", (job, stage, step, json.dumps(values)))
        self.events.publish(TrainingStep(job=job, step=step, loss=loss, stage=stage, metrics=values))

    def close(self) -> None:
        for stop in list(self.active.values()):
            stop.set()


def memory_profile(model: Model, options: TrainOptions, hardware: str, mode: str, stage: str) -> str:
    return json.dumps([model.id, model.revision, options.method, hardware, options.precision, mode, options.batch_size, options.attention, stage])


@cache
def measured_profiles() -> dict[str, int]:
    return json.loads(Path(__file__).with_name("training_profiles.json").read_text(encoding="utf-8"))


def method_refusal(model: Model, name: str, method: dict, config: Configuration | None) -> str | None:
    from importlib import import_module

    if not method.get("enabled", True):
        return method.get("note") or tr("Unsupported training method")
    if (variants := method.get("variants")) is not None and (model.template or model.id) not in variants:
        return tr("Unsupported base model: {model}", model=model.id)
    if config and config.value.destination(model.parameters):
        return tr("Training requires a locally configured engine")
    try:
        for module in method.get("requires_modules", []):
            import_module(module)
        if check := method.get("preflight"):
            if not model.directory().is_dir():
                return tr("Install the base model to check this training method")
            module, fn = check.split(":")
            return getattr(import_module(module), fn)(name, model.directory())
    except (ImportError, OSError, ValueError) as exc:
        return str(exc)
    return None
