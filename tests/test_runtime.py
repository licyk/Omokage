import hashlib
import re
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest
from PIL import Image

from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.inference.service import Input, InspectService
from omokage.core.models.catalog import manifest
from omokage.core.models.downloads import Downloads
from omokage.runtime.engine import ENGINES
from omokage.runtime.manager import ModelManager


def test_registry_covers_catalog_and_attention_precedence(tmp_path, monkeypatch):
    assert set(ENGINES) == {model.parameters for model in manifest()[0].values()}
    service = InspectService(tmp_path)
    image = [Input("unused", tmp_path / "unused")]
    monkeypatch.setenv("OMOKAGE_ATTENTION", "sdpa")
    assert service.create(Options(model="llava-onevision-0.5b"), image).options.attention == "sdpa"
    service.config.update({"engines": {"chat_vlm": {"attention": "eager"}}})
    reopened = InspectService(tmp_path)
    assert reopened.create(Options(model="llava-onevision-0.5b"), image).options.attention == "eager"
    assert reopened.create(Options(model="llava-onevision-0.5b", attention="auto"), image).options.attention == "auto"
    reopened.config.update({"engines": {"chat_vlm": {"attention": None}}})
    assert reopened.create(Options(model="blip-large"), image).options.attention == "auto"


def test_active_download_is_shared_and_failed_transfer_can_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("OMOKAGE_MODEL_DIR", str(tmp_path))
    received, release = Event(), Event()
    body = b"incorrect"

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            received.set()
            release.wait(timeout=5)
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Source)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = Downloads()
    model = replace(
        manifest()[0]["wd-vit-v3"],
        files=["a.bin"],
        external={"a.bin": [f"http://127.0.0.1:{server.server_port}/a.bin", hashlib.sha256(b"correct").hexdigest()]},
    )
    try:
        progress, first = store.start(model)
        assert received.wait(5)
        assert store.start(model)[1] is first
        with pytest.raises(ValueError, match=tr("Download is in progress")):
            store.remove(model, ModelManager())
        release.set()
        with pytest.raises(ValueError, match=re.escape(tr("Checksum mismatch for {name}", name="a.bin"))):
            first.result(timeout=5)
        assert progress.status == "failed"
        body = b"correct"
        assert (store.acquire(model) / "a.bin").read_bytes() == body
        assert store.status()[0]["completed"] == 1
        other = model.directory() / "notes.txt"
        other.write_text("keep")
        assert store.remove(model, ModelManager()) == 1
        assert other.read_text() == "keep"
    finally:
        release.set()
        store.pool.shutdown()
        server.shutdown()
        server.server_close()
        thread.join()


def test_lru_busy_unload_and_expiry_with_onnx(tmp_path, monkeypatch, install_tagger, red_image):
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    monkeypatch.setenv("OMOKAGE_MAX_RESIDENT", "2")
    ids = ["wd-vit-v3", "wd-convnext-v3", "wd-swinv2-v3"]
    for model_id in ids:
        install_tagger(model_id)
    service = InspectService(tmp_path / "state")

    def events(i):
        return service.events(service.create(Options(model=ids[i], device="cpu"), [Input(red_image.name, red_image)]))

    for i in (0, 1, 0, 2):
        assert list(events(i))[-1]["status"] == "completed"
    assert [r["model"] for r in service.manager.status()] == [ids[0], ids[2]]
    stream = events(0)
    for event in stream:
        if event["type"] == "item.result":
            break
    with pytest.raises(ValueError, match=tr("Device is busy")):
        service.manager.unload(ids[0])
    assert list(stream)[-1]["status"] == "completed"
    assert service.manager.unload(ids[0]) == 1
    service.manager.idle_seconds = 0
    assert service.manager.unload(expired=True) == 1
    assert not service.manager.status()


def test_recovery_only_restarts_unfinished_items(tmp_path, monkeypatch):
    from omokage.runtime import manager

    # Inject a failure after one completed item and one partial stream. Use the real
    # service, device leases, event ordering, recovery policy and SQLite result sink.
    class InterruptibleEngine:
        def __init__(self, model, path, options):
            self.device = options.device
            self.metadata = {"device": self.device, "backend": "test"}

        def infer(self, images, options, params, stop):
            if self.device != "cpu" and len(images) == 1:
                raise RuntimeError("out of memory on a single image")
            if self.device != "cpu":
                yield 0, "item.result", {"text": "first", "tags": []}
                yield 1, "text.delta", {"delta": "unfinished"}
                raise RuntimeError("out of memory")
            assert len(images) == 1
            yield 0, "text.delta", {"delta": "second"}
            yield 0, "item.result", {"text": "second", "tags": []}

        def close(self):
            pass

    monkeypatch.setattr(manager, "engine_type", lambda model: InterruptibleEngine)
    service = InspectService(tmp_path)
    pic = tmp_path / "image.png"
    Image.new("RGB", (1, 1)).save(pic)
    inputs = [Input(pic.name, pic)] * 2
    options = Options(model="wd14-vit-v1-savedmodel", device="cuda:1", batch_size=2)
    options._local_path = tmp_path
    run = service.create(options, inputs)
    events = list(service.events(run))
    assert [(e["item_id"], e["text"]) for e in events if e["type"] == "item.result"] == [(0, "first"), (1, "second")]
    assert [e["item_id"] for e in events if e["type"] == "item.reset"] == [1]
    assert [e["device"] for e in events if e["type"] == "run.fallback"] == ["cuda:1", "cpu"]
    assert service.get(run.id)["counts"]["completed"] == 2
    options.oom_fallback = False
    disabled = list(service.events(service.create(options, inputs)))
    assert disabled[-1]["status"] == "partial"
    assert not any(e["type"] in ("item.reset", "run.fallback") for e in disabled)


def test_compatible_requests_share_a_batch(tmp_path, install_tagger, red_image):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    install_tagger("wd-vit-v3", batch="N")
    service = InspectService(tmp_path)
    service.config.update({"micro_batch": 2, "batch_wait_ms": 1000})
    green = tmp_path / "green.png"
    Image.new("RGB", (1, 1), "green").save(green)
    runs = [service.create(Options(device="cpu"), [Input(str(i), path)]) for i, path in enumerate((red_image, green))]
    barrier = Barrier(2)

    def inspect(run):
        barrier.wait()
        return list(service.events(run))

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(inspect, runs))
    for i, events in enumerate(results):
        result = next(e for e in events if e["type"] == "item.result")
        assert (result["micro_batch_size"], result["text"], result["name"], result["run_id"]) == (2, ("red", "green")[i], str(i), runs[i].id)
