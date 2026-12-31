"""Interrogating a folder on the server, and writing the caption beside each image."""

import json
from pathlib import Path

import pytest
from PIL import Image


def as_folder(folder) -> str:
    """The form field naming a folder, as the workbench sends it."""
    return json.dumps({"folder": str(folder)})


@pytest.mark.e2e
def test_a_listing_starts_at_this_machine_and_walks_up_from_it(tmp_path, browsers):
    """With no path, the list offers what this machine starts at; a folder's parent leads back up."""

    from omokage.api.app import create_app
    from omokage.api.routers.storage import _starts

    # What the listing offers is where this host starts: its drives, or the home folder off Windows.
    starts = [str(start) for start in _starts()]
    assert starts, "a host with nowhere to start"
    with browsers(create_app(tmp_path / "state")) as client:
        roots = client.get("/api/v1/storage/browse").json()
        assert [entry["path"] for entry in roots["entries"]] == starts
        first = roots["entries"][0]["path"]
        listing = client.get("/api/v1/storage/browse", params={"path": first}).json()
        # The way up stops only at a root, which has nothing above it; any other start has a parent.
        assert (listing["parent"] == "") == (Path(first).parent == Path(first))
        inside = next((entry for entry in listing["entries"] if entry["directory"]), None)
        if inside:
            child = client.get("/api/v1/storage/browse", params={"path": inside["path"]}).json()
            assert Path(child["parent"]).resolve() == Path(first).resolve()


@pytest.mark.e2e
def test_any_folder_is_listed_and_shown(tmp_path, monkeypatch, install_tagger, browsers):
    """A folder is opened wherever it is, from wherever asked: no root confines the path, no host the caller."""
    elsewhere = tmp_path / "elsewhere" / "shots"
    elsewhere.mkdir(parents=True)
    Image.new("RGB", (224, 224), (255, 0, 0)).save(elsewhere / "a.png")
    # One root, and not the folder asked for: it is still read.
    monkeypatch.setenv("OMOKAGE_BROWSE_ROOTS", str(tmp_path / "root"))
    (tmp_path / "root").mkdir()
    install_tagger("wd-vit-v3")
    # A caller on another machine: the host is not the one that holds the files.

    from omokage.api.app import create_app

    with browsers(create_app(tmp_path / "state"), client=("192.0.2.10", 51000)) as client:
        listing = client.get("/api/v1/storage/browse", params={"path": str(elsewhere)})
        assert listing.is_success, listing.text
        assert listing.json()["path"] == str(elsewhere.resolve())
        folder = client.get("/api/v1/storage/folder", params={"path": str(elsewhere)})
        assert [row["name"] for row in folder.json()["images"]] == ["a.png"]
        assert client.get("/api/v1/storage/image", params={"path": str(elsewhere / "a.png")}).is_success
        # The run takes the same folder from that caller, and writes beside its images.
        run = client.post(
            "/api/v1/runs",
            files={"source": (None, as_folder(elsewhere))},
            data={"options": '{"device":"cpu","model":"wd-vit-v3"}', "save": "overwrite"},
        )
        assert run.status_code == 200, run.text
        assert (elsewhere / "a.txt").is_file()


@pytest.mark.e2e
def test_a_folder_is_inspected_and_captioned_beside_its_images(tmp_path, install_tagger):
    install_tagger("wd-vit-v3")
    from omokage.embed import OmokageServer

    folder = tmp_path / "images"
    (folder / "nested").mkdir(parents=True)
    for name in ("a.png", "nested/b.png"):
        Image.new("RGB", (224, 224), (255, 0, 0)).save(folder / name)
    (folder / "notes.txt").write_text("not an image", encoding="utf-8")

    with OmokageServer(tmp_path / "state") as server, pytest.MonkeyPatch.context() as patch:
        import httpx

        patch.setenv("OMOKAGE_BROWSE_ROOTS", str(tmp_path))
        with httpx.Client(base_url=server.url + "/api/v1/", timeout=120) as client:
            # Only the folder's own images, unless it is asked to go deeper.
            shallow = client.get("storage/folder", params={"path": str(folder)}).json()
            assert [row["name"] for row in shallow["images"]] == ["a.png"]
            listing = client.get("storage/folder", params={"path": str(folder), "deep": True}).json()
            assert [row["name"] for row in listing["images"]] == ["a.png", str(Path("nested/b.png"))]
            assert all(not row["caption"] for row in listing["images"])
            image = client.get("storage/image", params={"path": str(folder / "a.png")})
            assert image.is_success and image.headers["content-type"].startswith("image/")

            # The run takes the folder, and writes each caption as <image name>.txt beside it.
            snapshot = client.post(
                "runs",
                files={"source": (None, as_folder(folder))},
                data={"options": '{"device":"cpu","model":"wd-vit-v3"}', "save": "overwrite", "deep": "true"},
            ).json()
            assert snapshot["status"] == "completed", snapshot
            assert {item["name"] for item in snapshot["items"]} == {"a.png", str(Path("nested/b.png"))}
            for name in ("a.txt", "nested/b.txt"):
                caption = folder / name
                assert caption.is_file(), f"{name} was not written"
                assert caption.read_text(encoding="utf-8").strip() == "red"

            # Running again with "skip" keeps what is there.
            (folder / "a.txt").write_text("kept", encoding="utf-8")
            client.post(
                "runs",
                files={"source": (None, as_folder(folder))},
                data={"options": '{"device":"cpu","model":"wd-vit-v3"}', "save": "skip", "deep": "true"},
            ).raise_for_status()
            assert (folder / "a.txt").read_text(encoding="utf-8").strip() == "kept"


def test_root_listing_does_not_probe_reported_drive_locations(tmp_path, monkeypatch, browsers):
    from omokage.api.app import create_app
    from omokage.api.routers import storage

    missing = tmp_path / "disconnected"
    monkeypatch.setattr(storage, "_starts", lambda: [tmp_path, missing])
    original = Path.is_dir

    def is_dir(path):
        if path == missing:
            raise OSError("Unreachable network drive")
        return original(path)

    monkeypatch.setattr(Path, "is_dir", is_dir)
    with browsers(create_app(tmp_path / "state")) as client:
        listing = client.get("/api/v1/storage/browse")
        assert listing.is_success
        assert [row["path"] for row in listing.json()["entries"]] == [str(tmp_path), str(missing)]
        # Opening that specific location returns an error rather than hanging every root listing.
        assert client.get("/api/v1/storage/browse", params={"path": str(missing)}).status_code == 400
