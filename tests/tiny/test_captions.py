import json
from pathlib import Path

import pytest

from omokage.core.inference.request import Options
from omokage.core.inference.service import Input
from scripts.benchmark import generation_params

torch = pytest.importorskip("torch")
pytest.importorskip("torchvision")
pytest.importorskip("tokenizers")
save_file = pytest.importorskip("safetensors.torch").save_file


def build_checkpoint(path: Path, model_id: str) -> list[dict]:
    fixture = Path(__file__).with_name("caption_fixtures") / f"{model_id}.json"
    spec = json.loads(fixture.read_text())
    for filename, data in spec["files"].items():
        (path / filename).write_text(data if isinstance(data, str) else json.dumps(data))
    generator = torch.Generator().manual_seed(42)
    weights = {}
    for name, shape in spec["weights"].items():
        if name.endswith(".bias"):
            tensor = torch.zeros(shape)
        elif len(shape) == 1:
            tensor = torch.ones(shape)
        else:
            tensor = torch.randn(shape, generator=generator) * 0.05
        if name.endswith(("predictions.bias", "predictions.decoder.bias")):
            tensor[:5] = -100
        if name in ("language_model.shared.weight", "language_model.model.decoder.embed_tokens.weight"):
            tensor[:5] = 0
        weights[name] = tensor
    if model_id == "sd-blip-large":
        torch.save({"model": weights}, path / "model_large_caption.pth")
    else:
        save_file(weights, path / "model.safetensors", metadata={"format": "pt"})
    return spec["expected"]


@pytest.mark.parametrize("model_id", sorted(file.stem for file in Path(__file__).with_name("caption_fixtures").glob("*.json")))
@pytest.mark.parametrize("static_cache", [False, True])
def test_stream_matches_reference_tokens(model_id, static_cache, tmp_path, infer, small_torch_pool):
    expected = build_checkpoint(tmp_path, model_id)
    model = Options(model=model_id).resolve()[0]
    options = Options(model=model_id, device="cpu", batch_size=2, prompt="", raw=True, static_cache=static_cache, params=generation_params(model, 8))
    if model.parameters == "chat-pixels":
        options.params.update(minPixels=50176, maxPixels=50176)
    events, results = infer(tmp_path, options)
    for i, (result, reference) in enumerate(zip(results, expected, strict=True)):
        deltas = [e["delta"] for e in events[: events.index(result)] if e["type"] == "text.delta" and e["item_id"] == i]
        assert len(deltas) > 1
        assert result["token_ids"] == reference["token_ids"]
        assert "".join(deltas) == result["model_text"] == reference["text"]


def test_cancel_caption_then_reuse_loaded_model(tmp_path, service, infer, images, small_torch_pool):
    build_checkpoint(tmp_path, "blip-large")
    options = Options(model="blip-large", device="cpu", prompt="", params={"numBeams": 1, "maxNewTokens": 8, "doSample": False})
    options._local_path = tmp_path
    run = service.create(options, [Input(images[0].name, images[0])])
    stream = service.events(run)
    for event in stream:
        if event["type"] == "text.delta":
            service.cancel(run.id)
            break
    else:
        pytest.fail("The decoder ended before producing a text delta")
    remaining = list(stream)
    assert remaining[-1]["status"] == "cancelled" and not service.get(run.id)["items"]
    assert not any(e["type"] in ("text.delta", "item.result") for e in remaining)
    _, results = infer(tmp_path, options)
    assert all(r["text"] for r in results)


@pytest.mark.parametrize(
    ("beams", "sample", "expected"),
    [
        (3, False, [[2, 9, 6, 8, 6, 9, 6, 12, 5], [2, 9, 6, 8, 6, 9, 6, 12, 5]]),
        (1, True, [[2, 8, 10, 5, 12, 7, 7, 9, 6], [2, 11, 5, 12, 11, 9, 8, 9, 9]]),
        (3, True, [[2, 9, 6, 8, 6, 9, 5, 8, 7], [2, 9, 9, 7, 10, 8, 10, 7, 10]]),
    ],
)
def test_beams_and_seeded_sampling(beams, sample, expected, tmp_path, infer, small_torch_pool):
    model = "git-large-coco"
    build_checkpoint(tmp_path, model)
    options = Options(model=model, device="cpu", batch_size=2, prompt="", raw=True, seed=17, params={"maxNewTokens": 8, "numBeams": beams, "doSample": sample})
    _, results = infer(tmp_path, options)
    assert [r["token_ids"] for r in results] == expected
