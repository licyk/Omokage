import json
from pathlib import Path

import pytest

from omokage.core.inference.request import Options


@pytest.mark.parametrize("model_id", ["wd-vit-v3", "cl_tagger_1_01", "sd-wd14-swinv2-v2", "sd-cl-optimized", "wd14-vit-v1-savedmodel"])
def test_channel_scores_survive_preprocessing_and_fixed_batch_padding(model_id, tmp_path, infer):
    options = Options(model=model_id, device="cpu", batch_size=2, params={"threshold": 0.6})
    model, _ = options.resolve()
    graph, table = (Path(name) for name in model.files[:2])
    if model.family == "sd-cl-onnx":
        graph, table = Path(graph.name), Path(table.name)
    (tmp_path / table).parent.mkdir(exist_ok=True, parents=True)
    names = ["blue", "green", "red"]
    if table.suffix == ".json":
        (tmp_path / table).write_text(json.dumps({"idx_to_tag": dict(enumerate(names))}))
    else:
        (tmp_path / table).write_text("name,category\nblue,0\ngreen,0\nred,0\n")

    if model.parameters == "sd-tags":
        pytest.importorskip("cv2")
    channels_first = model.family in ("cl-tagger", "sd-cl-onnx")
    if model.family.endswith("savedmodel"):
        tf = pytest.importorskip("tensorflow")

        class ChannelMean(tf.Module):
            @tf.function(input_signature=[tf.TensorSpec([3, 448, 448, 3], tf.float32)])
            def predict(self, pixels):
                return {"scores": tf.reduce_mean(pixels / 255.0, axis=[1, 2])}

        network = ChannelMean()
        tf.saved_model.save(network, str(tmp_path), signatures={"serving_default": network.predict})
    else:
        pytest.importorskip("onnxruntime")
        onnx = pytest.importorskip("onnx")
        from onnx import TensorProto, helper

        shape = [3, 3, 448, 448] if channels_first else [3, 448, 448, 3]
        nodes = []
        initializers = []
        if not channels_first:
            initializers.append(helper.make_tensor("scale", TensorProto.FLOAT, [], [255.0]))
            nodes.append(helper.make_node("Div", ["pixels", "scale"], ["normalized"]))
        mean = helper.make_node("ReduceMean", ["pixels" if channels_first else "normalized"], ["scores"], axes=[2, 3] if channels_first else [1, 2], keepdims=0)
        graph_def = helper.make_graph(
            [*nodes, mean],
            "color",
            [helper.make_tensor_value_info("pixels", TensorProto.FLOAT, shape)],
            [helper.make_tensor_value_info("scores", TensorProto.FLOAT, [3, 3])],
            initializers,
        )
        onnx.save(helper.make_model(graph_def, opset_imports=[helper.make_opsetid("", 17)], ir_version=8), tmp_path / graph)
    _, results = infer(tmp_path, options)
    assert [r["text"] for r in results] == ["red", "blue"]
    assert [r["tags"][0]["score"] for r in results] == pytest.approx([0.7310586 if channels_first else 1.0] * 2)
