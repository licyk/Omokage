import re

import numpy as np
import pytest

from omokage.core.inference.request import Options


def export_wd_vit(directory, torch, onnx):
    from omokage.engines.taggers.wd_vit import Network

    shapes = {
        "patch.weight": torch.empty(64, 3, 16, 16),
        "position": torch.empty(1, 28 * 28, 64),
        "blocks.0.fc1.bias": torch.empty(768),
        "blocks.1.fc1.bias": torch.empty(768),
        "head.bias": torch.empty(3),
    }
    with torch.device("meta"):
        net = Network(shapes, 2, "eager")
    net.to_empty(device="cpu")
    generator = torch.Generator().manual_seed(17)
    with torch.no_grad():
        for weight in net.parameters():
            weight.normal_(0, 0.1, generator=generator)
    path = directory / "model.onnx"
    torch.onnx.export(net.eval(), (torch.zeros(1, 448, 448, 3),), path, opset_version=17, dynamo=False)
    graph = onnx.load(path)
    # WD stores named initializers under core_model, and transposed linear weights on MatMul nodes.
    names = {}
    for tensor in graph.graph.initializer:
        if tensor.name.startswith("onnx::"):
            continue
        name = tensor.name.replace("patch.", "patch_embed.proj.").replace("position", "pos_embed")
        names[tensor.name] = "core_model." + name
        tensor.name = names[tensor.name]
    for node in graph.graph.node:
        for i, name in enumerate(node.input):
            node.input[i] = names.get(name, name)
        match = re.fullmatch(r"/(blocks\.\d+)/(qkv|proj|fc1|fc2)/MatMul", node.name)
        if match:
            block, layer = match.groups()
            group = "attn" if layer in ("qkv", "proj") else "mlp"
            node.name = f"/{block}/{group}/{layer}/MatMul"
    onnx.checker.check_model(graph)
    onnx.save(graph, path)
    (directory / "selected_tags.csv").write_text("name,category\nblue,0\ngreen,0\nred,0\n")


def test_native_attention_matches_onnx_scores(tmp_path, infer, small_torch_pool):
    torch = pytest.importorskip("torch")
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    export_wd_vit(tmp_path, torch, onnx)
    options = Options(model="wd-vit-v3", device="cpu", backend="onnx", batch_size=2, params={"threshold": 0.0}, raw=True)
    _, expected = infer(tmp_path, options)
    for attention, budget in (("eager", None), ("sdpa", None), ("sdpa", 1)):
        _, actual = infer(tmp_path, options.model_copy(update={"backend": "torch", "attention": attention, "weight_budget_mb": budget}))
        for native, ort in zip(actual, expected, strict=True):
            if budget:
                assert native["resident_weight_bytes"] < native["total_weight_bytes"]
                assert native["transferred_weight_bytes"] > 0
            assert native["text"] == ort["text"]
            scores = [r["score"] for r in native["raw"]["categories"]["general"]]
            reference = [r["score"] for r in ort["raw"]["categories"]["general"]]
            np.testing.assert_allclose(scores, reference, rtol=1e-5, atol=1e-6)
