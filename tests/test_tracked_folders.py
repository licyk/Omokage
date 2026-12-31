from pathlib import Path

import httpx
import pytest

from omokage.api.app import create_app
from omokage.core.datasets.tracked import TrackedFolders
from omokage.embed import OmokageServer, TrackedFolderGroup


def test_replacing_groups_is_a_snapshot(tmp_path, browsers, red_image):
    tracked = TrackedFolders()
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    image = first / "image.png"
    image.write_bytes(red_image.read_bytes())
    caption = image.with_suffix(".txt")
    caption.write_text("tag")
    missing = first / "future"
    tracked.replace([TrackedFolderGroup("id/a", "First", (first, first, missing)), TrackedFolderGroup("id/b", "Second", (second,))])
    with browsers(create_app(tmp_path / "state", tracked_folders=tracked)) as client:
        endpoint = "/api/v1/storage/tracked"
        assert client.get(endpoint).json() == [
            {"id": "id/a", "label": "First", "paths": [str(first)]},
            {"id": "id/b", "label": "Second", "paths": [str(second)]},
        ]
        missing.mkdir()
        assert client.get(endpoint, params={"group": "id/a"}).json() == [{"id": "id/a", "label": "First", "paths": [str(first), str(missing)]}]
        tracked.replace([TrackedFolderGroup("id/b", "Renamed", (second,))])
        assert client.get(endpoint, params={"group": "id/a"}).json() == []
        assert client.get(endpoint).json() == [{"id": "id/b", "label": "Renamed", "paths": [str(second)]}]
        assert image.read_bytes() == red_image.read_bytes()
        assert caption.read_text() == "tag"


def test_invalid_replacement_does_not_change_snapshot(tmp_path):
    tracked = TrackedFolders()
    original = TrackedFolderGroup("a", "A", (tmp_path,))
    tracked.replace([original])
    with pytest.raises(ValueError):
        tracked.replace([TrackedFolderGroup("b", "B", (Path("relative"),))])
    with pytest.raises(ValueError):
        tracked.replace([original, original])
    assert tracked.snapshot() == (original,)


def test_embedded_server_updates_live(tmp_path):
    server = OmokageServer(tmp_path / "state", token="test-token")
    server.replace_tracked_folders([TrackedFolderGroup("first", "First", (tmp_path,))])
    with server:
        endpoint = server.url + "/api/v1/storage/tracked"
        with httpx.Client(trust_env=False) as client:
            assert client.get(endpoint).status_code == 401
            headers = {"Authorization": "Bearer test-token"}
            assert client.get(endpoint, headers=headers).json()[0]["id"] == "first"
            server.replace_tracked_folders([])
            assert client.get(endpoint, headers=headers).json() == []


def test_one_unreachable_tracked_directory_does_not_hide_the_others(tmp_path, monkeypatch, browsers):
    missing = tmp_path / "disconnected"
    tracked = TrackedFolders()
    tracked.replace([TrackedFolderGroup("a", "A", (missing, tmp_path))])
    original = Path.is_dir

    def is_dir(path):
        if path == missing:
            raise OSError("Unreachable network drive")
        return original(path)

    monkeypatch.setattr(Path, "is_dir", is_dir)
    with browsers(create_app(tmp_path / "state", tracked_folders=tracked)) as client:
        assert client.get("/api/v1/storage/tracked").json() == [{"id": "a", "label": "A", "paths": [str(tmp_path)]}]
