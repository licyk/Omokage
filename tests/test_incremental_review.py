import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient

from omokage.api.app import create_app
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input

pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")


def test_incremental_review_and_refilter(tmp_path, install_tagger, red_image):
    install_tagger("wd-vit-v3")
    app = create_app(tmp_path / "state")
    with TestClient(app, base_url="http://testserver/api/v1/") as api:
        project = api.post("projects", json={"name": "test"}).json()["id"]
        dataset = api.post(f"projects/{project}/datasets", json={"name": "review"}).json()["id"]
        root = f"datasets/{dataset}"
        samples = [api.post(root + "/samples", files={"image": (name, red_image.read_bytes())}).json()["id"] for name in ("a.png", "b.png")]
        body = {"samples": samples, "options": {"device": "cpu", "raw": True}}
        assert api.post(root + "/candidates/plan", json=body).json() == {"missing": 2, "stale": 0, "current": 0}
        run = api.post("runs", data={"source": json.dumps({"sample": samples[0]}), "options": json.dumps(body["options"])}).raise_for_status().json()
        rid = run["run_id"]
        summary = api.get("outputs").json()[0]
        assert "raw" not in summary and "tags" not in summary
        assert api.get(f"outputs/{rid}/0").json()["raw"]
        assert api.get("outputs", params={"before": summary["cursor"]}).json() == []
        assert api.post(root + "/candidates/plan", json=body).json() == {"missing": 1, "current": 1, "stale": 0}
        assert api.post(root + "/candidates", json=body | {"samples": samples[:1], "incremental": True}).json()["run_id"] is None
        changed = {"params": {"threshold": 0.9}, "postprocess": {"prefix": "candidate "}}
        updated = body | {"options": body["options"] | changed}
        assert api.post(root + "/candidates/plan", json=updated).json()["stale"] == 1
        app.state.service.manager.unload("wd-vit-v3")
        candidate = api.post(f"outputs/{rid}/0/refilter", json=changed | {"save": True}).raise_for_status().json()
        assert not app.state.service.manager.status()
        assert candidate["text"] == "candidate red"
        assert api.post(root + "/candidates/plan", json=updated).json()["current"] == 1
        assert api.get(root + "/rows").json()["rows"][0]["caption"] == ""
        assert api.get("samples/" + samples[0] + "/candidates").json()[0]["run_id"] == candidate["run_id"]
        assert len(api.get(root + "/duplicates").json()[0]["samples"]) == 2
        for s in samples:
            api.put("samples/" + s, json={"caption": "manual", "reviewed": True}).raise_for_status()
        api.put(root + "/exclusion", params={"excluded": True}, json=samples[:1]).raise_for_status()
        assert api.get(root + "/rows", params={"issue": "excluded"}).json()["rows"][0]["id"] == samples[0]
        assert len(app.state.datasets.training_samples(dataset)[0]) == 1
        assert api.get(root + "/samples", params={"reviewed": True}).json()[0]["caption"] == "manual"


def test_retry_partial_job_and_remote_cache(tmp_path, install_tagger, red_image, browsers):
    from omokage.embed import OmokageServer

    install_tagger("wd-vit-v3")
    app = create_app(tmp_path / "host")
    with browsers(app, base_url="http://testserver/api/v1/", client=("127.0.0.1", 12345)) as api, OmokageServer(tmp_path / "agent") as agent:
        api.patch("engines/wd-tagger", json={"remote": agent.url}).raise_for_status()
        run = api.post(
            "runs", data={"retain": "true", "options": '{"device":"cpu"}'}, files=[("images", ("good.png", red_image.read_bytes())), ("images", ("bad.png", b"invalid"))]
        ).json()
        assert run["status"] == "partial"
        saved = app.state.jobs.source(run["run_id"], 0)
        assert saved.sha256 == hashlib.sha256(red_image.read_bytes()).hexdigest()
        # The agent already has these bytes. A missing local path would fail an open or decode.
        service = app.state.service
        local_missing = Input("cached.png", tmp_path / "absent.png", sha256=saved.sha256)
        cached = service.create(Options(device="cpu"), [local_missing])
        assert list(service.events(cached))[-1]["status"] == "completed"
        retry = api.post(f"jobs/{run['run_id']}/retry", params={"failed_only": True}).raise_for_status().json()["run_id"]
        deadline = time.monotonic() + 10
        while (snapshot := api.get("runs/" + retry).json())["status"] in ("queued", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert snapshot["total"] == 1 and snapshot["items"][0]["name"] == "bad.png"


def test_training_metric_pages(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app, base_url="http://testserver/api/v1/") as api:
        with app.state.datasets.db() as db:
            db.execute("INSERT INTO training VALUES('j',NULL,'{}','completed',NULL,NULL)")
            db.executemany("INSERT INTO training_metrics VALUES('j',?,?,?)", [(stage, n, json.dumps({"loss": n})) for stage in ("fit", "validate") for n in range(151)])
        summary = api.get("training/j").raise_for_status().json()
        assert len(summary["metrics"]) == 100 and set(summary["metric_stages"]) == {"fit", "validate"}
        recent = api.get("training/j/metrics", params={"stage": "fit"}).json()
        older = api.get("training/j/metrics", params={"stage": "fit", "before": recent["before"]}).json()
        assert older["before"] is None and [p["step"] for p in older["rows"] + recent["rows"]] == list(range(151))


def test_retry_unprocessed_inputs_in_order(tmp_path, install_tagger, red_image):
    install_tagger("wd-vit-v3")
    app = create_app(tmp_path / "state")
    with TestClient(app, base_url="http://testserver/api/v1/") as api:
        inputs = [Input(name, red_image) for name in ("1.png", "2.png", "3.png")]
        run = app.state.jobs.retain(Options(device="cpu", batch_size=1), inputs)
        results = []
        for event in app.state.service.events(run):
            if event["type"] == "item.result":
                results.append(event["name"])
                run.stop.set()
        assert results == ["1.png"] and event["status"] == "cancelled"
        retry = api.post(f"jobs/{run.id}/retry", params={"failed_only": True}).raise_for_status().json()["run_id"]
        deadline = time.monotonic() + 10
        while (snapshot := api.get("runs/" + retry).json())["status"] in ("queued", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert [item["name"] for item in snapshot["items"]] == ["2.png", "3.png"]
        assert api.post(f"jobs/{retry}/retry", params={"failed_only": True}).status_code == 409
        old = api.post(f"outputs/{retry}/0/refilter", json={"postprocess": {"prefix": "label "}}).raise_for_status().json()
        assert old["text"] == "label red"
        assert api.post(f"outputs/{retry}/0/refilter", json={"params": {"threshold": 0.8}}).status_code == 422
