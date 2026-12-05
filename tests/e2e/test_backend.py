import time

import httpx
import pytest


@pytest.mark.e2e
def test_background_image_job(live_server, red_image):
    with httpx.Client(base_url=live_server + "/api/v1/") as client:
        created = client.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'})
        created.raise_for_status()
        rid = created.json()["run_id"]
        for _ in range(200):
            run = client.get("runs/" + rid).json()
            if run["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        assert run["status"] == "completed" and run["items"][0]["text"] == "red"
        assert client.put(f"outputs/{rid}/0/favourite", params={"value": "true"}).is_success
        assert client.get("outputs", params={"favourite": "true"}).json()[0]["text"] == "red"
        assert client.post("outputs/export", json=[[rid, 0]]).json()[0]["text"] == "red"
        project = client.post("projects", json={"name": "Reviewed output"}).json()["id"]
        dataset = client.post(f"projects/{project}/datasets", json={"name": "Tags"}).json()["id"]
        sample = client.post(f"datasets/{dataset}/outputs", params={"run_id": rid, "item": 0}).json()
        assert sample["caption"] == "red" and not sample["reviewed"]
        child = client.post(f"jobs/{rid}/retry").json()["run_id"]
        assert child != rid
        assert client.get(f"jobs/{rid}/log").json()[0]["type"] == "run.started"
        assert client.delete(f"jobs/{rid}").is_success


@pytest.mark.e2e
def test_remote_engine(tmp_path, install_tagger, red_image, monkeypatch):
    from threading import Event

    from omokage.embed import OmokageServer

    install_tagger("wd-vit-v3")
    monkeypatch.setenv("OMOKAGE_AGENT_TEST", "agent-secret")
    with OmokageServer(tmp_path / "agent", token="agent-secret") as agent, OmokageServer(tmp_path / "host") as host, httpx.Client(base_url=host.url + "/api/v1/") as client:
        client.patch("settings", json={"hosts": {"test": {"url": agent.url, "token_env": "OMOKAGE_AGENT_TEST"}}}).raise_for_status()
        assert "wd-vit-v3" in client.get("remote/hosts?refresh=true").json()["test"]["models"]
        options = {"host": "test"}
        client.patch("engines/wd-tagger", json=options).raise_for_status()

        def submit():
            result = client.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'})
            result.raise_for_status()
            return result.json()["run_id"]

        def finished(rid):
            for _ in range(200):
                run = client.get("runs/" + rid).json()
                if run["status"] not in ("queued", "running"):
                    return run
                time.sleep(0.05)
            pytest.fail("Run did not finish")

        run = finished(submit())
        assert run["items"][0]["text"] == "red" and run["items"][0]["remote"] == agent.url
        assert run["items"][0]["compute_device"] == "cpu"
        (cached,) = (tmp_path / "agent/agent-images").iterdir()
        modified = cached.stat().st_mtime_ns
        assert finished(submit())["status"] == "completed"
        assert cached.stat().st_mtime_ns == modified and cached.read_bytes() == red_image.read_bytes()
        service = agent.app.state.service
        with service.manager.lease("cpu", "held", Event()):
            rid = submit()
            for _ in range(200):
                if service.active:
                    break
                time.sleep(0.02)
            forwarded = next(iter(service.active))
            client.post(f"runs/{rid}/cancel").raise_for_status()
            assert finished(rid)["status"] == "cancelled"
            assert service.get(forwarded)["status"] == "cancelled"
        monkeypatch.setenv("OMOKAGE_AGENT_BAD", "bad-token")
        client.patch("engines/wd-tagger", json={"host": None, "remote": agent.url, "token_env": "OMOKAGE_AGENT_BAD"}).raise_for_status()
        failed = finished(submit())
        assert failed["status"] == "failed" and "401" in failed["items"][0]["message"]


@pytest.mark.e2e
def test_review_and_export(live_server, red_image):
    from io import BytesIO
    from zipfile import ZipFile

    with httpx.Client(base_url=live_server + "/api/v1/") as client:
        project = client.post("projects", json={"name": "Test"}).json()["id"]
        dataset = client.post(f"projects/{project}/datasets", json={"name": "Red"}).json()["id"]
        sample = client.post(f"datasets/{dataset}/samples", files={"image": ("red.png", red_image.read_bytes())}).json()["id"]
        assert client.post("training", json={"dataset": dataset}).status_code == 422
        assert client.put("samples/" + sample, json={"caption": "red"}).is_success
        assert client.post("training", json={"dataset": dataset, "model": "wd-vit-v3"}).status_code == 422
        archive = ZipFile(BytesIO(client.get(f"datasets/{dataset}/export").content))
        assert archive.read(sample + "/red.txt") == b"red"
        assert archive.read(sample + "/red.png") == red_image.read_bytes()
        assert client.delete("projects/" + project).status_code == 409
        assert client.delete("datasets/" + dataset).is_success
        assert client.delete("projects/" + project).is_success


@pytest.mark.e2e
def test_prefixed_host_access_and_discovery(tmp_path, monkeypatch):
    from omokage.core.net.discovery import server_url
    from omokage.embed import OmokageServer

    monkeypatch.setenv("OMOKAGE_DATA_DIR", str(tmp_path))
    with OmokageServer(tmp_path, prefix="/tools/images", token="secret") as server, httpx.Client(base_url=server.url + "/api/v1/") as client:
        assert server_url() == server.url
        assert client.get("health").status_code == 401
        client.headers["authorization"] = "Bearer secret"
        assert client.get("health", headers={"host": "proxy.test"}).status_code == 400
        server.allow_host("proxy.test")
        assert client.get("health", headers={"host": "proxy.test"}).is_success
        origin = {"origin": "https://workbench.test"}
        assert client.put("client-state/layout", headers=origin, json=[1]).json()["code"] == "bad_origin"
        client.patch("settings", json={"allowed_origins": [origin["origin"]]}).raise_for_status()
        assert client.options("client-state/layout", headers=origin | {"access-control-request-method": "PUT"}).is_success
        reply = client.put("client-state/layout", headers=origin, json=[1])
        assert reply.headers["access-control-allow-origin"] == origin["origin"]
        assert httpx.get(server.url + "/", headers=client.headers).is_success
    with OmokageServer(tmp_path) as server:
        assert httpx.get(server.url + "/api/v1/client-state/layout").json() == [1]


@pytest.mark.e2e
def test_archive_registration_dataset_and_execution_timeout(tmp_path, install_tagger, red_image):
    import json
    from threading import Event
    from zipfile import ZipFile

    from omokage.core.models.catalog import manifest
    from omokage.embed import OmokageServer

    install_tagger("wd-vit-v3")
    template = manifest()[0]["wd-vit-v3"]
    archive = tmp_path / "tagger.zip"
    with ZipFile(archive, "w") as bundle:
        for file in template.files:
            bundle.write(template.directory() / file, "weights/" + file)
    red_image.with_suffix(".txt").write_text("red sample")
    with OmokageServer(tmp_path / "state") as server, httpx.Client(base_url=server.url + "/api/v1/") as client:
        model = client.post("models/register", params={"path": str(archive), "name": "test-red", "template": template.id}).json()["id"]
        assert client.post(f"models/{model}/verify").json()["ok"]
        opts = {"model": model, "device": "cpu"}
        client.headers["Accept"] = "application/x-ndjson"
        image = {"images": ("red.png", red_image.read_bytes())}
        result = client.post("runs", data={"options": json.dumps(opts)}, files=image)
        assert next(e["text"] for line in result.iter_lines() if (e := json.loads(line))["type"] == "item.result") == "red"
        with server.app.state.service.manager.lease("cpu", model, Event()):
            result = client.post("runs", data={"options": json.dumps(opts | {"timeout": 0.01})}, files=image)
            assert json.loads(result.text.splitlines()[-1])["code"] == "timeout"
        project = client.post("projects", json={"name": "import"}).json()["id"]
        dataset = client.post(f"projects/{project}/datasets", json={"name": "samples"}).json()["id"]
        path = f"datasets/{dataset}"
        assert len(client.post(path + "/import", params={"path": str(red_image.parent)}).json()["added"]) == 1
        rows = client.get(path + "/report", params={"issue": "unreviewed", "query": "sample", "limit": 1}).json()
        assert rows["total"] == 1 and rows["rows"][0]["caption"] == "red sample"
        sample = rows["rows"][0]["id"]
        client.put("samples/" + sample, json={"caption": "reviewed caption"}).raise_for_status()
        # A training plan reads the device its model runs on, which needs the extra that provides torch.
        pytest.importorskip("torch", reason="training needs the captions extra")
        experiment = client.post("experiments", json={"name": "prepare", "options": {"dataset": dataset}}).json()["id"]
        api = "experiments/" + experiment
        client.post(api + "/run?through=prepare").raise_for_status()
        assert client.get(api + "/plan").json()["stages"]["prepare"]
        client.put("samples/" + sample, json={"caption": "updated caption"}).raise_for_status()
        assert not client.get(api + "/plan").json()["stages"]["prepare"]


@pytest.mark.e2e
def test_private_ca_remote_inspection(live_server, tmp_path, red_image):
    import shutil
    import subprocess
    from threading import Thread

    import uvicorn

    from omokage.api.app import create_app
    from omokage.core.net.ports import bind_first_free_port

    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("openssl required to issue the local test certificate")
    cert, key = tmp_path / "ca.pem", tmp_path / "server.key"
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        capture_output=True,
        check=True,
    )
    server = uvicorn.Server(uvicorn.Config(create_app(tmp_path / "agent", agent_only=True), ssl_keyfile=str(key), ssl_certfile=str(cert), log_level="warning"))
    with bind_first_free_port("127.0.0.1", 0) as sock, httpx.Client(base_url=live_server + "/api/v1/") as client:
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            url = f"https://127.0.0.1:{sock.getsockname()[1]}"
            client.patch("settings", json={"hosts": {"tls": {"url": url}}}).raise_for_status()
            assert not client.get("remote/hosts?refresh=true").json()["tls"]["online"]
            client.patch("settings", json={"hosts": {"tls": {"url": url, "ca_file": str(cert)}}}).raise_for_status()
            assert client.get("remote/hosts?refresh=true").json()["tls"]["online"]
            client.patch("engines/wd-tagger", json={"host": "tls"}).raise_for_status()
            result = client.post("runs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'})
            result.raise_for_status()
            items = result.json()["items"]
            assert items[0]["text"] == "red" and items[0]["remote"] == url
        finally:
            server.should_exit = True
            thread.join(timeout=10)


@pytest.mark.e2e
def test_output_outlives_job(live_server, red_image):
    from io import BytesIO
    from zipfile import ZipFile

    with httpx.Client(base_url=live_server + "/api/v1/") as client:
        run = client.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'}).json()["run_id"]
        for _ in range(200):
            if client.get("runs/" + run).json()["status"] == "completed":
                break
            time.sleep(0.05)
        selected = [[run, 0]]
        client.patch(f"outputs/{run}/0", params={"name": "reviewed.png"}).raise_for_status()
        client.put(f"outputs/{run}/0/favourite", params={"value": "true"}).raise_for_status()
        client.delete("jobs/" + run).raise_for_status()
        assert client.get("jobs").json() == []
        assert client.get("outputs?favourite=true").json()[0]["name"] == "reviewed.png"
        assert client.get(f"outputs/{run}/0/request").json()["options"]["device"] == "cpu"
        with ZipFile(BytesIO(client.post("outputs/zip", json=selected).content)) as archive:
            assert archive.read("0/reviewed.txt") == b"red"
        assert client.post("outputs/delete", json=selected).json()["removed"] == 1
        assert client.get("outputs").json() == []


@pytest.mark.e2e
def test_remote_residency(tmp_path, install_tagger):
    import os
    from time import time as now

    from omokage.embed import OmokageServer
    from omokage.runtime.remote import check_protocol

    install_tagger("wd-vit-v3")
    cache = tmp_path / "agent/agent-images"
    cache.mkdir(parents=True)
    old = cache / ("1" * 64)
    old.write_bytes(b"old")
    os.utime(old, (now() - 31 * 86400, now()))
    with OmokageServer(tmp_path / "agent") as agent, OmokageServer(tmp_path / "host") as host, httpx.Client(base_url=host.url + "/api/v1/") as client:
        assert not old.exists()
        client.patch("settings", json={"hosts": {"node": {"url": agent.url}}}).raise_for_status()
        data = {"model": "wd-vit-v3", "device": "cpu"}

        def control(action):
            res = client.post("remote/hosts/node/" + action, json=data)
            res.raise_for_status()
            return res.json()

        assert control("load")["device"] == "cpu"
        assert control("status")["resident"][0]["model"] == "wd-vit-v3"
        agent.app.state.service.config.update({"engines": {"wd-tagger": {"idle_minutes": 0.00001, "pinned_models": ["wd-vit-v3"]}}})
        assert agent.app.state.service.manager.unload(expired=True) == 0
        assert control("release")["unloaded"] == 1
        control("load")
        assert control("unload")["unloaded"] == 1
        assert not control("status")["resident"]
        with pytest.raises(ValueError):
            check_protocol({"protocol": -1})
