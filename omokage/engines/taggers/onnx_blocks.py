"""Execute bounded ONNX subgraphs, retaining only live boundary tensors between sessions."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import TYPE_CHECKING, cast

import numpy as np

from omokage.core.i18n import tr
from omokage.runtime.compute import WeightBudgetError

if TYPE_CHECKING:
    import onnxruntime as ort


class PartitionedGraph:
    def __init__(self, path: Path, budget_mb: int, settings: ort.SessionOptions, providers: list[str], gpu_index: int = 0) -> None:
        import onnxruntime as ort
        from filelock import FileLock

        self.ort = ort
        self.settings = settings
        self.providers: list[str | tuple[str, dict]] = [*providers]
        if providers[0] == "CUDAExecutionProvider":
            self.providers = [
                (providers[0], {"arena_extend_strategy": "kSameAsRequested", "device_id": str(gpu_index)}),
                *providers[1:],
            ]
        self.device = "cuda" if providers[0] == "CUDAExecutionProvider" else "cpu"
        if self.device == "cpu" and providers[0] != "CPUExecutionProvider":
            raise ValueError(tr("Partitioned graphs support CPU and CUDA execution providers"))
        stat = path.stat()
        key = hashlib.sha256(f"2:{path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:{budget_mb}".encode()).hexdigest()
        root = Path(os.getenv("OMOKAGE_DATA_DIR", Path.home() / ".local/share/omokage")) / "graphs"
        root.mkdir(parents=True, exist_ok=True)
        self.directory = root / key
        index = self.directory / "index.json"
        if not index.exists():
            with FileLock(str(self.directory) + ".lock"):
                if not index.exists():
                    with TemporaryDirectory(dir=root) as workspace:
                        output = Path(workspace) / "graph"
                        output.mkdir()
                        partition(path, output, budget_mb * 2**20)
                        output.rename(self.directory)
        self.info = json.loads(index.read_text())

    def __call__(self, inputs: np.ndarray, stop: Event) -> np.ndarray | None:
        live = {self.info["input"]: inputs}
        for i, part in enumerate(self.info["parts"]):
            if stop.is_set():
                return None
            session = self.ort.InferenceSession(
                str(self.directory / f"{i}.onnx"),
                self.settings,
                providers=self.providers,
            )
            if self.device == "cuda" and session.get_providers()[0] != "CUDAExecutionProvider":
                raise RuntimeError(tr("Could not initialize CUDAExecutionProvider"))
            feed = {name: live[name] for name in part["inputs"]}
            # Materialize boundaries before releasing the session and its provider-owned arena.
            outputs = cast(list[np.ndarray], session.run(part["outputs"], feed))
            live.update((name, value.copy()) for name, value in zip(part["outputs"], outputs))
            for name in part["drop"]:
                del live[name]
            del outputs, feed, session
        return live[self.info["output"]]


def partition(path: Path, directory: Path, budget: int) -> None:
    import onnx
    from onnx import helper, shape_inference

    typed = directory / "typed.onnx"
    shape_inference.infer_shapes_path(str(path), str(typed))
    model = onnx.load(typed)
    typed.unlink()
    g = model.graph
    weights = {t.name: t for t in g.initializer}
    types = {v.name: v for v in (*g.value_info, *g.input, *g.output)}
    first = next(v for v in g.input if v.name not in weights)
    last = g.output[0].name
    parts, pending, size, names = [], [], 0, set()
    for node in g.node:
        own = {n for n in node.input if n in weights}
        constant = sum(a.t.ByteSize() for a in node.attribute if a.HasField("t"))
        added = constant + sum(weights[n].ByteSize() for n in own - names)
        if pending and size + added > budget:
            parts.append(pending)
            pending, size, names = [], 0, set()
            added = constant + sum(weights[n].ByteSize() for n in own)
        if added > budget:
            raise WeightBudgetError(tr("Operator {operator} needs {size} MiB of weights", operator=node.name or node.op_type, size=(added + 2**20 - 1) // 2**20))
        pending.append(node)
        names.update(own)
        size += added
    parts.append(pending)
    last_use = {name: i for i, part in enumerate(parts) for node in part for name in node.input if name}
    last_use[last] = len(parts)
    table = []
    for i, nodes in enumerate(parts):
        produced = dict.fromkeys(name for node in nodes for name in node.output if name)
        used = dict.fromkeys(name for node in nodes for name in node.input if name)
        inputs = [n for n in used if n not in produced and n not in weights]
        outputs = [n for n in produced if last_use.get(n, -1) > i]
        local = [weights[n] for n in used if n in weights]
        sub = helper.make_graph(
            nodes,
            f"block_{i}",
            [types[n] for n in inputs],
            [types[n] for n in outputs],
            initializer=local,
        )
        block = helper.make_model(
            sub,
            opset_imports=model.opset_import,
            ir_version=model.ir_version,
            functions=model.functions,
        )
        # ORT can map external weights instead of parsing their protobuf payload on every forward.
        onnx.save_model(block, directory / f"{i}.onnx", save_as_external_data=True, location=f"{i}.weights", size_threshold=1024)
        table.append(
            dict(
                inputs=inputs,
                outputs=outputs,
                drop=[n for n in inputs if last_use[n] == i],
                initializer_bytes=sum(t.ByteSize() for t in local),
            )
        )
    shape = [d.dim_value or None for d in first.type.tensor_type.shape.dim]
    (directory / "index.json").write_text(json.dumps(dict(shape=shape, input=first.name, output=last, parts=table)))
