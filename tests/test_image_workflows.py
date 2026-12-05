import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from omokage.api.app import create_app
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService

pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")


def test_retained_sources_candidates_and_preview(tmp_path, install_tagger, red_image):
    install_tagger("wd-vit-v3")
    root = tmp_path / "state"
    api = create_app(root)
    with TestClient(api) as client:
        base = "/api/v1/"
        options = {"model": "wd-vit-v3", "device": "cpu"}
        plan = client.post(base + "runs/plan", json=options).raise_for_status().json()
        assert plan["output"] == "tags_per_image" and plan["device"] == "cpu"
        assert not api.state.service.manager.status()
        with closing(sqlite3.connect(root / "runs.sqlite3")) as db:
            assert db.execute("SELECT count(*) FROM runs").fetchone()[0] == 0

        project = client.post(base + "projects", json={"name": "Test"}).json()["id"]
        dataset = client.post(base + f"projects/{project}/datasets", json={"name": "Batch"}).json()["id"]
        uploads = {"image": ("sample.png", red_image.read_bytes(), "image/png")}
        samples = [client.post(base + f"datasets/{dataset}/samples", files=uploads).json()["id"] for _ in range(2)]
        first, other = samples
        client.put(base + f"samples/{first}", json={"caption": "handwritten", "reviewed": True}).raise_for_status()
        result = (
            client.post(
                base + "runs",
                data={"options": json.dumps(options), "retain": "true"},
                files=[("source", (None, json.dumps({"sample": first}))), ("images", uploads["image"])],
            )
            .raise_for_status()
            .json()
        )
        assert [r["item_id"] for r in result["items"]] == [0, 1]
        row = result["items"][0]
        assert row["timings"]["total"] >= row["timings"]["first_output"] >= row["timings"]["load"] >= 0
        assert result["seconds"] >= row["timings"]["total"]
        rerun = client.post(base + "runs", data={"source": json.dumps({"run": result["run_id"], "item": 1}), "options": json.dumps(options)}).raise_for_status().json()
        assert rerun["items"][0]["tags"] == row["tags"]
        response = client.post(base + f"datasets/{dataset}/candidates", json={"samples": [first], "options": options | {"postprocess": {"prefix": "candidate "}}})
        job = response.raise_for_status().json()["run_id"]
        deadline = monotonic() + 10
        while client.get(base + f"runs/{job}").json()["status"] in ("queued", "running"):
            assert monotonic() < deadline
            sleep(0.01)
        candidates = client.get(base + f"samples/{first}/candidates").json()
        assert {r["run_id"] for r in candidates} == {job, result["run_id"]}
        assert client.get(base + f"samples/{other}/candidates").json() == []
        rows = client.get(base + f"datasets/{dataset}/rows").json()["rows"]
        assert rows[0]["caption"] == "handwritten" and rows[0]["reviewed"]
        assert client.post(base + f"samples/{other}/candidates/{job}/0/adopt").status_code == 404
        adopted = client.post(base + f"samples/{first}/candidates/{job}/0/adopt").raise_for_status().json()
        assert adopted["annotation"]["run_id"] == job and adopted["caption"] == "candidate red"
        assert client.get(base + f"datasets/{dataset}/rows").json()["rows"][1]["caption"] == ""
        (api.state.datasets.images / other).unlink()
        rows_url = base + f"datasets/{dataset}/rows"
        assert client.get(rows_url, params={"issue": "missing_image"}).json()["total"] == 0
        assert client.post(base + f"datasets/{dataset}/check").json() == {"checked": 2, "missing": 1}
        assert client.get(rows_url, params={"issue": "missing_image"}).json()["rows"][0]["id"] == other


@pytest.mark.parametrize("batch", [1, "batch"])
def test_loaded_graph_controls_microbatch(batch, install_tagger, tmp_path, red_image):
    install_tagger("wd-vit-v3", batch=batch)
    service = InspectService(tmp_path)
    service.config.update({"micro_batch": 2, "batch_wait_ms": 150})
    options = Options(device="cpu")

    def infer(barrier=None):
        run = service.create(options, [Input("image", Path(red_image))])
        if barrier:
            barrier.wait(timeout=5)
        return next(e for e in list(service.events(run)) if e["type"] == "item.result")

    first = infer()
    barrier = Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(infer, [barrier, barrier]))
    assert all(row["tags"] == first["tags"] for row in rows)
    assert [row.get("micro_batch_size") for row in rows] == ([None, None] if batch == 1 else [2, 2])
