import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

import pytest

import omokage


@pytest.mark.wheel
def test_installed_cli_api_and_assets(live_server, red_image):
    assert Path(omokage.__file__).resolve().is_relative_to(Path(sys.prefix))
    cli = Path(sys.executable).with_name("omokage.exe" if sys.platform == "win32" else "omokage")
    models = json.loads(subprocess.check_output([cli, "models", "--json"]))
    with urlopen(live_server + "/api/v1/models") as response:
        assert json.load(response) == models
    with urlopen(live_server) as response:
        html = response.read().decode()
    assets = re.findall(r'(?:src|href)="([^"]+\.(?:js|css))"', html)
    assert {Path(asset).suffix for asset in assets} == {".css", ".js"}
    for asset in assets:
        with urlopen(live_server + "/" + asset.lstrip("./")) as response:
            assert response.read(1)
    output = subprocess.check_output([cli, "inspect", red_image, "--model", "wd-vit-v3", "--device", "cpu", "--jsonl"])
    events = [json.loads(line) for line in output.splitlines()]
    assert [e["text"] for e in events if e["type"] == "item.result"] == ["red"]
    assert events[-1]["status"] == "completed"

    with urlopen(live_server + "/api/v1/models/wd-vit-v3/readiness") as response:
        assert json.load(response)["ready"]
    with urlopen(live_server + "/api/v1/models/blip-large/readiness") as response:
        caption = json.load(response)
        assert not caption["ready"] and "torch" in caption["missing"]
    local_projects = subprocess.check_output([cli, "manage", "--local", "--data-dir", str(red_image.parent / "cli-state"), "datasets", "list"])
    assert json.loads(local_projects) == []
