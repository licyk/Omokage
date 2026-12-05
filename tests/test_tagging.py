from dataclasses import replace
from threading import Event

import numpy as np
import pytest
from PIL import Image

from omokage.core.inference.request import Options
from omokage.engines.taggers.engine import Tagger

onnx = pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")


def test_fixed_batch_padding_and_threshold_rendering(tmp_path):
    from onnx import TensorProto, helper
    from onnx.numpy_helper import from_array

    inputs = helper.make_tensor_value_info("pixels", TensorProto.FLOAT, [2, 3, 1, 1])
    outputs = helper.make_tensor_value_info("scores", TensorProto.FLOAT, [2, 3])
    node = helper.make_node("Reshape", ["pixels", "shape"], ["scores"])
    graph = helper.make_graph(
        [node],
        "fixture",
        [inputs],
        [outputs],
        [from_array(np.array([2, 3], dtype=np.int64), "shape")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=8)
    onnx.save(model, tmp_path / "model.onnx")
    (tmp_path / "tags.csv").write_text("name,category\nblue_channel,0\ngreen_channel,0\nred_channel,4\n")
    opts = Options(device="cpu")
    tagger = Tagger(
        replace(opts.resolve()[0], files=["model.onnx", "tags.csv"]),
        tmp_path,
        opts,
    )
    image = Image.new("RGB", (1, 1), (1, 0, 0))
    [(index, kind, result)] = tagger.infer([image], opts, {"threshold": 0.5, "characterThreshold": 1.0}, Event())
    assert (index, kind, result["text"]) == (0, "item.result", "red channel")
    assert result["tags"] == [{"text": "red channel", "category": "character", "score": 1.0}]


def test_partition_preserves_live_residual_across_multiple_forwards(tmp_path, monkeypatch):
    import onnxruntime as ort
    from onnx import TensorProto, helper, numpy_helper

    from omokage.engines.taggers.onnx_blocks import PartitionedGraph

    width = 384
    inputs = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, width])
    output = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, width])
    nodes = [
        helper.make_node("MatMul", ["x", "a"], ["first"]),
        helper.make_node("MatMul", ["first", "b"], ["second"]),
        helper.make_node("Add", ["second", "x"], ["y"]),
    ]
    identity = np.eye(width, dtype=np.float32)
    graph = helper.make_graph(
        nodes,
        "residual",
        [inputs],
        [output],
        initializer=[
            numpy_helper.from_array(identity, "a"),
            numpy_helper.from_array(identity * 2, "b"),
        ],
    )
    path = tmp_path / "residual.onnx"
    onnx.save(
        helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=8),
        path,
    )
    monkeypatch.setenv("OMOKAGE_DATA_DIR", str(tmp_path))
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 1
    providers = ["CPUExecutionProvider"]
    whole = ort.InferenceSession(str(path), settings, providers=providers)
    blocks = PartitionedGraph(path, 1, settings, providers)
    assert len(blocks.info["parts"]) == 2
    for offset in (0, 1):
        x = np.arange(width, dtype=np.float32)[None] + offset
        expected = whole.run(None, {"x": x})[0]
        actual = blocks(x, Event())
        assert isinstance(expected, np.ndarray) and actual is not None
        np.testing.assert_array_equal(actual, expected)
