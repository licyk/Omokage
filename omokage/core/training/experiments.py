"""Stage selection for repeatable image-training experiments."""

import hashlib
import json
import sqlite3
from pathlib import Path
from threading import Lock
from uuid import uuid4

from omokage.core.i18n import tr
from omokage.core.models.catalog import Model, manifest
from omokage.core.models.library import checksums
from omokage.core.models.plugins import descriptor
from omokage.core.models.user_models import register
from omokage.core.record import Record
from omokage.core.training.service import Training, TrainOptions, measured_profiles, memory_profile, method_refusal, methods


class Experiment(Record):
    name: str
    options: TrainOptions


class Experiments:
    def __init__(self, training: Training) -> None:
        self.training = training
        self.lock = Lock()

    def save(self, definition: Experiment, key: str | None = None) -> str:
        definition = definition.model_copy(update={"options": self.training.resolve(definition.options)})
        with self.training.data.db() as db:
            if key:
                if not db.execute("UPDATE experiments SET definition=? WHERE id=?", (definition.model_dump_json(), key)).rowcount:
                    raise KeyError(key)
            else:
                key = uuid4().hex
                db.execute("INSERT INTO experiments VALUES(?,?,'')", (key, definition.model_dump_json()))
        return key

    def plan(self, key: str) -> dict:
        with self.training.data.db() as db:
            row = db.execute("SELECT definition,prepared FROM experiments WHERE id=?", (key,)).fetchone()
            if not row:
                raise KeyError(key)
            definition = Experiment.model_validate_json(row["definition"])
            options = definition.options
            samples, reviewed = self.training.data.training_samples(options.dataset)
            errors = []
            source = hashlib.sha256()
            for sample in samples:
                path = self.training.data.images / sample["id"]
                if not path.is_file():
                    errors.append(tr("Missing image: {name}", name=sample["name"]))
                    continue
                sha = self.training.data.sample_digest(db, sample["id"], sample["sha256"])
                source.update(json.dumps([sample["id"], sha, sample["caption"]]).encode())
            if not samples:
                errors.append(tr("No reviewed samples"))
            data_hash = source.hexdigest()
            model = manifest()[0].get(options.model)
            declared = methods(options.model)
            if model and any(set(row["training_excludes"]).intersection(("*", model.id, model.parameters, model.template)) for row in samples):
                errors.append(tr("Sample licence excludes this training target"))
            method = declared.get(options.method, {})
            if model and (reason := method_refusal(model, options.method, method, self.training.manager.config)):
                errors.append(reason)
            chain = method.get("stages", [])
            if options.validation_samples:
                stage_ids = {s["id"] for s in chain} or {"fit"}
                if not options.validation_stages or set(options.validation_stages) - stage_ids:
                    errors.append(tr("Select valid validation stages"))
                count = db.execute(
                    "SELECT count(*) FROM samples WHERE dataset=? AND id IN (SELECT value FROM json_each(?))", (options.dataset, json.dumps(options.validation_samples))
                ).fetchone()[0]
                if count != len(set(options.validation_samples)):
                    errors.append(tr("Unknown sample"))
            if options.method not in declared:
                errors.append(tr("Unsupported training method"))
            modes = declared.get(options.method, {}).get("attention_modes")
            if modes and options.attention not in modes:
                errors.append(tr("Training method supports attention modes: {modes}", modes=", ".join(modes)))
            total = sum(row["size"] for row in checksums(options.model).values()) if model else 0
            ratio = declared.get(options.method, {}).get("training_memory_ratio", 2.0)

            def estimate_memory(batch: int, memory: str) -> int:
                weights = total if options.precision == "float32" else total // 2
                return int(weights * (0.5 if memory == "lowest" else 1) + weights * max(0, ratio - 1) * batch * {"normal": 1, "low": 0.6, "lowest": 0.4}[memory])

            plans: dict[str, dict] = {mode: {"bytes": estimate_memory(options.batch_size, mode), "source": "estimated"} for mode in ("normal", "low", "lowest")}
            estimate = plans[options.memory]["bytes"]
            free = None
            advice = {}
            device = options.device
            if model:
                from omokage.core.inference.request import Options

                try:
                    device = self.training.manager.device(model, Options(model=model.id, device=options.device))
                except (ImportError, ValueError) as exc:
                    errors.append(str(exc))

            warnings = []
            if device.startswith(("cuda", "xpu", "mps")):
                from omokage.runtime.compute import capabilities

                device = device + ":0" if device in ("cuda", "xpu") else device
                if device not in {d["id"] for d in capabilities()["devices"]}:
                    errors.append(tr("Training device unavailable"))
                elif device.startswith("cuda"):
                    import torch

                    free = torch.cuda.mem_get_info(device)[0]
                    if model:
                        hardware = torch.cuda.get_device_name(device)
                        for mode in plans:
                            peaks = []
                            for stage in chain or [{"id": "fit"}]:
                                profile = memory_profile(model, options, hardware, mode, stage["id"])
                                local = db.execute("SELECT bytes FROM training_peaks WHERE profile=?", (profile,)).fetchone()
                                peaks.append(local[0] if local else measured_profiles().get(profile))
                            if all(peaks):
                                plans[mode] = {"bytes": max(value for value in peaks if value is not None), "source": "measured", "hardware": hardware}
                    estimate = plans[options.memory]["bytes"]
                    if estimate > free:
                        base = estimate_memory(0, "low")
                        per_batch = estimate_memory(1, "low") - base
                        if per_batch > 0 and free >= base + per_batch:
                            advice = {"batch_size": min(options.batch_size, (free - base) // per_batch), "memory": "low"}
                        warnings.append(tr("Estimated training memory exceeds free device memory"))
            signature = hashlib.sha256(
                json.dumps(
                    [
                        data_hash,
                        model.revision if model else None,
                        descriptor(model.parameters).get("version") if model else None,
                        signature_options(options),
                        declared.get(options.method),
                    ],
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            pipeline = stage_plan(db, key, chain, data_hash, model, options)
            previous = db.execute(
                "SELECT t.*,r.model AS registered FROM experiment_runs e JOIN training t ON t.id=e.job LEFT JOIN trained_models r ON r.job=t.id WHERE e.experiment=? AND e.signature=? ORDER BY e.rowid DESC LIMIT 1",
                (key, signature),
            ).fetchone()
        fitted = bool(previous and previous["status"] == "completed" and previous["artifact"] and Path(previous["artifact"]).is_dir())
        if pipeline:
            fitted = all(stage["status"] == "completed" for stage in pipeline)
            if fitted:
                with self.training.data.db() as db:
                    previous = db.execute(
                        "SELECT t.*,r.model AS registered FROM training t LEFT JOIN trained_models r ON r.job=t.id WHERE t.id=?", (pipeline[-1]["job"],)
                    ).fetchone()
        registered = previous["registered"] if fitted and previous and previous["registered"] in manifest()[0] else None
        return {
            "definition": definition.model_dump(),
            "signature": signature,
            "dataset_signature": data_hash,
            "samples": len(samples),
            "reviewed": reviewed,
            "excluded": reviewed - len(samples),
            "estimated_bytes": estimate,
            "memory_plans": {mode: plan | {"fits": plan["bytes"] <= free if free is not None else None} for mode, plan in plans.items()},
            "pipeline": pipeline,
            "free_bytes": free,
            "suggested": advice,
            "errors": errors,
            "warnings": warnings,
            "stages": {"prepare": row["prepared"] == data_hash, "fit": fitted, "register": bool(registered)},
            "job": previous["id"] if previous else None,
            "status": previous["status"] if previous else None,
            "model": registered,
        }

    def run(self, key: str, through: str, force: bool = False, selected: list[str] | None = None) -> dict:
        with self.lock:
            plan = self.plan(key)
            if plan["errors"]:
                raise ValueError(", ".join(plan["errors"]))
            with self.training.data.db() as db:
                db.execute("UPDATE experiments SET prepared=? WHERE id=?", (plan["dataset_signature"], key))
            if through == "prepare":
                return {"stage": "prepare", "signature": plan["dataset_signature"], "samples": plan["samples"]}
            with self.training.data.db() as db:
                active = db.execute(
                    "SELECT t.id,t.status FROM training t JOIN experiment_runs r ON t.id=r.job WHERE r.experiment=? AND t.status IN ('queued','running') LIMIT 1", (key,)
                ).fetchone()
            if active:
                return {"job": active["id"], "status": active["status"]}
            chain = plan["pipeline"]
            keys = [s["id"] for s in chain]
            if through not in ("fit", "register", *keys) or (selected and set(selected).difference(keys)):
                raise ValueError(tr("Unknown training stage"))
            work, artifacts = [], {}
            if chain:
                end = keys.index(through) if through in keys else len(keys) - 1
                if selected:
                    end = max(keys.index(k) for k in selected)
                dirty = False
                for stage in chain[: end + 1]:
                    wanted = not selected or stage["id"] in selected
                    if stage["status"] == "completed" and not dirty and not (wanted and force):
                        artifacts[stage["id"]] = stage["artifact"]
                    elif wanted:
                        work.append(stage)
                        dirty = True
                    else:
                        raise ValueError(tr("Run prerequisite stage: {stage}", stage=stage["id"]))
                if dirty and force:
                    with self.training.data.db() as db:
                        db.executemany(
                            "UPDATE training_stages SET status='stale' WHERE experiment=? AND stage=? AND signature=? AND status='completed'",
                            [(key, s["id"], s["signature"]) for s in chain[keys.index(work[0]["id"]) :]],
                        )
                if not work and (through != "register" or end < len(chain) - 1):
                    return {"job": chain[end]["job"], "reused": True, "stage": keys[end]}
            options = TrainOptions.model_validate(plan["definition"]["options"])
            if plan["stages"]["fit"] and not work and not force:
                if through == "register" and not plan["model"]:
                    with self.training.data.db() as db:
                        path = db.execute("SELECT artifact FROM training WHERE id=?", (plan["job"],)).fetchone()[0]
                        model = register(Path(path), plan["job"], options.model)
                        db.execute("INSERT OR REPLACE INTO trained_models VALUES(?,?)", (plan["job"], model.id))
                        plan["model"] = model.id
                return {"job": plan["job"], "model": plan["model"], "reused": True}
            job = self.training.submit(
                options,
                register_output=through == "register" and (not chain or end == len(chain) - 1),
                experiment=key,
                stages=work if chain else [{"id": "fit", "signature": plan["signature"], "entry": methods(options.model)[options.method].get("entry")}],
                artifacts=artifacts,
            )
            with self.training.data.db() as db:
                db.execute("INSERT INTO experiment_runs VALUES(?,?,?)", (key, plan["signature"], job))
            return {"job": job, "reused": False}


def signature_options(options: TrainOptions) -> dict:
    excluded = {"priority"}
    if not options.validation_samples:
        excluded.update(("validation_samples", "validation_stages"))
    return options.model_dump(exclude=excluded)


def stage_plan(db: sqlite3.Connection, key: str, chain: list[dict], data_hash: str, model: Model | None, options: TrainOptions) -> list[dict]:
    pipeline = []
    parent = [data_hash, options.model, model.revision if model else "", options.method, descriptor(model.parameters).get("version") if model else None]
    values = signature_options(options)
    for stage in chain:
        fields = stage.get("inputs")
        inputs = values if fields is None else {k: (options.hyperparams.get(k.removeprefix("hyperparams.")) if k.startswith("hyperparams.") else values.get(k)) for k in fields}
        if fields is not None and options.validation_samples and stage["id"] in options.validation_stages:
            inputs["validation_samples"] = options.validation_samples
        fingerprint = hashlib.sha256(json.dumps([parent, stage, inputs], sort_keys=True).encode()).hexdigest()
        record = db.execute(
            "SELECT job,status,artifact,error FROM training_stages WHERE experiment=? AND stage=? AND signature=? ORDER BY rowid DESC LIMIT 1",
            (key, stage["id"], fingerprint),
        ).fetchone()
        item = dict(record) if record else {"status": "pending", "artifact": None, "job": None}
        if item["status"] == "completed" and (not item["artifact"] or not Path(item["artifact"]).is_dir()):
            item.update(status="missing", artifact=None)
        pipeline.append(stage | item | {"signature": fingerprint})
        parent = fingerprint
    return pipeline
