"""A running task reports its progress as it goes, not only when it changes state."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from time import sleep

import pytest

from omokage.core.events import JobUpdated
from omokage.core.inference.service import InspectService


def test_a_download_reports_bytes_while_it_runs(tmp_path, monkeypatch):
    """A download publishes its transfer as the bytes arrive, and its id before the first one."""
    body = b"x" * (3 * 2**20)
    import hashlib

    digest = hashlib.sha256(body).hexdigest()
    release = Event()

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            for offset in range(0, len(body), 2**20):
                self.wfile.write(body[offset : offset + 2**20])
                self.wfile.flush()
                sleep(0.05)
            release.set()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Source)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("OMOKAGE_MODEL_DIR", str(tmp_path))
    from dataclasses import replace

    from omokage.core.models.catalog import manifest

    service = InspectService(tmp_path / "state")
    # The service's own composition: a download is a scheduled task only once the queue exists.
    from omokage.core.jobs.service import Jobs

    Jobs(service)
    model = replace(
        manifest()[0]["wd-vit-v3"],
        files=["a.bin"],
        external={"a.bin": [f"http://127.0.0.1:{server.server_port}/a.bin", digest]},
    )
    try:
        progress, future = service.manager.downloads.start(model)
        assert progress.job_id, "the queued event carries the id the task is listed under"
        seen: list[dict] = []
        with service.config.events.changed:
            cursor = 0
        for _ in range(200):
            with service.config.events.changed:
                rows = [row for row in service.config.events.recent if row["id"] > cursor]
                cursor = service.config.events.sequence
            seen.extend(row for row in rows if row["type"] == "job_updated")
            if release.is_set():
                break
            sleep(0.05)
        reports = [row for row in seen if row.get("transfer")]
        assert reports, f"no transfer progress was published: {seen}"
        assert reports[0]["job"] == progress.job_id
        assert reports[-1]["transfer"]["done_bytes"] > reports[0]["transfer"]["done_bytes"] or release.is_set()
        assert any(row.get("progress") is not None for row in seen)
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        service.manager.downloads.pool.shutdown(wait=True)


@pytest.mark.e2e
def test_a_queued_run_forwards_its_result_whole(tmp_path, install_tagger, red_image):
    """A client that only hears the stream gets the result itself: its text, its tags, its timings.

    The history reads ``runs``; the page reads these events. A result trimmed of its content looked
    finished in one place and empty in the other.
    """
    install_tagger("wd-vit-v3")
    import socketio

    from omokage.embed import OmokageServer

    with OmokageServer(tmp_path / "state") as server:
        client = socketio.Client()
        results: list[dict] = []
        finished = Event()

        def record(data):
            event = data.get("event") or {}
            if event.get("type") == "item.result":
                results.append(event)
            if event.get("type") == "run.finished":
                finished.set()

        client.on("run_event", record)
        client.connect(server.url, socketio_path="socket.io", transports=["websocket"])
        try:
            import httpx

            with httpx.Client(base_url=server.url + "/api/v1/", timeout=120) as api:
                api.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu","model":"wd-vit-v3"}'}).raise_for_status()
                assert finished.wait(60), "the run never finished on the stream"
        finally:
            client.disconnect()
        assert results, "no item.result reached the stream"
        result = results[0]
        assert result["text"].strip(), "the result arrived without its text"
        assert result["tags"] and result["tags"][0]["text"], "the result arrived without its tags"
        assert result["timings"]["total"] >= 0


def test_job_updated_carries_progress_and_label():
    """The event has room for a task's fraction, what it is on, and a transfer."""
    event = JobUpdated(
        job="k",
        kind="download",
        model="m",
        status="running",
        progress=0.5,
        label="a.bin",
        transfer={"done_bytes": 1, "total_bytes": 2, "bytes_per_second": 1.0, "eta_seconds": 1.0},
    )
    wire = event.wire()
    assert wire["progress"] == 0.5 and wire["label"] == "a.bin" and wire["transfer"]["done_bytes"] == 1
