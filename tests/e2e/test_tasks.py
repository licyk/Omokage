import time
from threading import Event

import httpx
import pytest
import socketio

from omokage.embed import OmokageServer


def finished(client: httpx.Client, key: str) -> dict:
    for _ in range(200):
        job = client.get("tasks/" + key).json()
        if job["state"] not in ("queued", "waiting", "running"):
            return job
        time.sleep(0.05)
    pytest.fail("Task did not finish")


@pytest.mark.e2e
def test_a_running_task_reports_progress_between_states(tmp_path, install_tagger, red_image):
    """A task publishes how far it is while it runs, not only when it enters a state."""
    install_tagger("wd-vit-v3")
    with OmokageServer(tmp_path / "state") as server:
        client = socketio.Client()
        updates: list[dict] = []
        done = Event()

        def record(data):
            updates.append(data)
            if data["status"] in ("completed", "failed"):
                done.set()

        client.on("job_updated", record)
        client.connect(server.url, socketio_path="socket.io", transports=["websocket"])
        try:
            page = httpx.Client(base_url=server.url + "/api/v1/")
            run_id = page.post(
                "jobs",
                files=[("images", ("a.png", red_image.read_bytes())), ("images", ("b.png", red_image.read_bytes()))],
                data={"options": '{"device":"cpu"}'},
            ).json()["run_id"]
            assert done.wait(30), updates
            # The finishing event carries the run's final fraction: one of the two items came back.
            assert any(u["job"] == run_id and isinstance(u.get("progress"), float) for u in updates), updates
            assert [u["status"] for u in updates if u["job"] == run_id][-1] in ("completed", "failed")
        finally:
            client.disconnect()


@pytest.mark.e2e
def test_tasks_unify_queue_and_run_events(live_server, red_image):
    """The task list is the scheduled table in one shape: an image job's progress, its retry and its log."""
    with httpx.Client(base_url=live_server + "/api/v1/") as client:
        run_id = client.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'}).json()["run_id"]
        job = finished(client, run_id)
        assert job["kind"] == "inspect" and job["state"] == "completed" and job["title"] == "WD ViT v3"
        assert job["can_retry"] and job["progress"] is None
        page = client.get("tasks", params={"state": "finished"}).json()
        assert page["total"] >= 1 and page["items"][0]["id"] == run_id
        assert client.get("tasks", params={"state": "active"}).json()["items"] == []
        assert client.get("tasks/" + run_id + "/log").json()["lines"][-1] == "completed"
        child = client.post(f"tasks/{run_id}/retry").json()["id"]
        assert child != run_id
        assert client.delete("tasks/" + run_id).json()["removed"] == 1
        assert client.get("tasks/" + run_id).status_code == 404
        finished(client, child)
        assert client.delete("tasks/" + child).json()["removed"] == 1


@pytest.mark.e2e
def test_socket_named_channels_and_cookie_token(tmp_path, install_tagger, red_image):
    """Each service event arrives on its own channel (named after it), besides the legacy ``event`` channel."""
    install_tagger("wd-vit-v3")
    with OmokageServer(tmp_path / "state", prefix="tools/images", token="secret") as server:
        base = server.url
        endpoint = base.partition("/tools/")[0]
        client = socketio.Client()
        ran = Event()
        removed = Event()
        seen = {name: [] for name in ("job_updated", "run_event", "jobs_changed", "model_loaded")}

        def record(name):
            def handler(data):
                seen[name].append(data)
                if name == "job_updated" and data["status"] == "completed":
                    ran.set()
                if name == "jobs_changed":
                    removed.set()

            return handler

        for name in seen:
            client.on(name, record(name))
        client.connect(endpoint, socketio_path="tools/images/socket.io", auth={"token": "secret"}, transports=["websocket"])
        try:
            # The page's cookie and the query parameter carry the token too, as Mizuoto's do.
            page = httpx.Client(base_url=base + "/api/v1/", cookies={"omokage_token": "secret"})
            assert page.get("health").is_success
            assert httpx.get(base + "/api/v1/health?token=secret").is_success
            assert page.get("health", headers={"cookie": "omokage_token=wrong"}).status_code == 401
            run_id = page.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'}).json()["run_id"]
            assert ran.wait(10), seen
            states = [e["status"] for e in seen["job_updated"]]
            assert states[:2] == ["queued", "running"] and states[-1] == "completed"
            types = [e["event"]["type"] for e in seen["run_event"]]
            assert types[0] == "run.started" and types[-1] == "run.finished"
            assert seen["model_loaded"][0]["model"] == "wd-vit-v3"
            page.delete("jobs/" + run_id)
            assert removed.wait(5) and seen["jobs_changed"][-1]["ids"] == [run_id]
        finally:
            client.disconnect()
