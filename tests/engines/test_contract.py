import os
from pathlib import Path

import pytest

from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService
from omokage.core.models.catalog import describe, manifest
from scripts.benchmark import generation_params


def pytest_generate_tests(metafunc):
    selection = os.getenv("OMOKAGE_TEST_MODELS", "").split()
    catalog = manifest()[0]
    rows = describe()
    installed = {row["id"] for row in rows if row["installed"]}
    ids = []
    for key in selection:
        matches = [m.id for m in catalog.values() if key in (m.id, m.family, m.parameters)]
        if not matches:
            raise pytest.UsageError(f"Unknown model or engine: {key}")
        unavailable = set(matches) - installed
        if unavailable:
            raise pytest.UsageError(f"Missing model weights for: {', '.join(sorted(unavailable))}")
        ids.extend(matches)
    if not selection:
        ids = [row["id"] for row in rows if row["status"] == "ready"]
    if not ids:
        raise pytest.UsageError("No ready models. Install a model or set OMOKAGE_MODEL_DIR to an existing library.")
    metafunc.parametrize("model_id", dict.fromkeys(ids))


@pytest.mark.engine
def test_stream_and_saved_result(model_id, tmp_path, red_image):
    model = manifest()[0][model_id]
    image = Path(os.environ.get("OMOKAGE_TEST_IMAGE", red_image))
    device = os.getenv("OMOKAGE_TEST_DEVICE", "auto")
    options = Options.model_validate(
        dict(
            model=model.id,
            params=generation_params(model, 8),
            device=device,
            backend=os.getenv("OMOKAGE_TEST_BACKEND", "auto"),
            weight_budget_mb=os.getenv("OMOKAGE_TEST_WEIGHT_BUDGET_MB"),
            oom_fallback=False,
            seed=42,
        )
    )
    if model.family.startswith("blip"):
        options.prompt = ""
    service = InspectService(tmp_path)
    run = service.create(options, [Input(image.name, image)])
    try:
        events = list(service.events(run))
        assert events[-1]["status"] == "completed", [e for e in events if "message" in e]
        (result,) = [e for e in events if e["type"] == "item.result"]
        assert result["model"] == model_id and result["revision"] == model.revision
        if device != "auto":
            assert result["compute_device"] == ("cuda:0" if device == "cuda" else device)
        assert result["text"] == service.get(run.id)["items"][0]["text"]
        if model.mode == "tags":
            assert result["tags"]
        else:
            assert "".join(e["delta"] for e in events if e["type"] == "text.delta") == result["model_text"]
    finally:
        service.manager.unload()
