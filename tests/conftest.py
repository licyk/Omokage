import time
from threading import Thread

import pytest
import uvicorn
from PIL import Image

from omokage.api.app import create_app
from omokage.api.hosting import CallerAddress
from omokage.core.models.catalog import manifest
from omokage.core.net.ports import bind_first_free_port


@pytest.fixture
def browsers():
    """Build a test client that reports ``client`` as the caller, on every Starlette version.

    ``local()`` reads the peer address, and only newer Starlette versions accept one of their own.
    """
    from fastapi.testclient import TestClient

    def make(app, *, base_url: str = "http://testserver", client: tuple[str, int] = ("127.0.0.1", 0), **kwargs):
        return TestClient(CallerAddress(app, client), base_url=base_url, **kwargs)

    return make


@pytest.fixture
def install_tagger(tmp_path, monkeypatch):
    monkeypatch.setenv("OMOKAGE_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("OMOKAGE_DATA_DIR", str(tmp_path / "state"))

    def install(model_id, batch=1):
        import onnx
        from onnx import TensorProto, helper

        model = manifest()[0][model_id]
        root = model.directory()
        root.mkdir(parents=True)
        pixels = helper.make_tensor_value_info("pixels", TensorProto.FLOAT, [batch, 3, 1, 1])
        scores = helper.make_tensor_value_info("scores", TensorProto.FLOAT, [batch, 3])
        graph = helper.make_graph([helper.make_node("Flatten", ["pixels"], ["scores"])], "tagger", [pixels], [scores])
        onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=8), root / model.files[0])
        (root / model.files[1]).write_text("name,category\nblue,0\ngreen,0\nred,4\n", encoding="utf-8")

    return install


@pytest.fixture
def red_image(tmp_path):
    path = tmp_path / "red.png"
    Image.new("RGB", (224, 224), (255, 0, 0)).save(path)
    return path


@pytest.fixture
def live_server(tmp_path, install_tagger):
    install_tagger("wd-vit-v3")
    server = uvicorn.Server(uvicorn.Config(create_app(tmp_path / "state"), log_level="warning"))
    with bind_first_free_port("127.0.0.1", 0) as sock:
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    pytest.fail("Omokage server did not start")
                time.sleep(0.05)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
