import pytest
from PIL import Image

from omokage.core.inference.service import Input, InspectService


@pytest.fixture
def images(tmp_path):
    paths = []
    for color in ("red", "blue"):
        path = tmp_path / f"{color}.png"
        Image.new("RGB", (32, 32), color).save(path)
        paths.append(path)
    return paths


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("OMOKAGE_MODEL_DIR", str(tmp_path / "library"))
    monkeypatch.setenv("OMOKAGE_DATA_DIR", str(tmp_path))
    instance = InspectService(tmp_path)
    yield instance
    instance.manager.unload()


@pytest.fixture
def infer(service, images):
    def run(directory, options):
        options._local_path = directory
        request = service.create(options, [Input(path.name, path) for path in images])
        events = list(service.events(request))
        assert events[-1]["status"] == "completed", [e for e in events if "message" in e]
        results = [e for e in events if e["type"] == "item.result"]
        assert [r["name"] for r in results] == [p.name for p in images]
        assert results == service.get(request.id)["items"]
        return events, results

    return run


@pytest.fixture(scope="module")
def small_torch_pool():
    torch = pytest.importorskip("torch")
    previous = torch.get_num_threads()
    torch.set_num_threads(min(previous, 2))
    yield
    torch.set_num_threads(previous)
