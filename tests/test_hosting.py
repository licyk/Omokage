"""Omokage as a host application serves it: one ``prefix``, or a host's own mount."""

import re

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from omokage import host as hosting
from omokage.api.app import create_app, normalize_prefix


@pytest.mark.parametrize("given, expected", [("", ""), ("/hub/", "/hub"), ("hub", "/hub"), ("//a/b//", "/a/b")])
def test_a_prefix_is_one_path(given, expected):
    assert normalize_prefix(given) == expected


@pytest.mark.parametrize("prefix", ["", "/tools/images"])
def test_the_document_its_assets_and_the_api_share_one_prefix(tmp_path, prefix):
    """The workbench is served where it asks for everything, whatever prefix the deployment chose."""
    with TestClient(create_app(tmp_path / "state", prefix=prefix), base_url="http://omokage.test", client=("127.0.0.1", 0)) as client:
        page = client.get(prefix + "/")
        if not page.headers.get("content-type", "").startswith("text/html"):
            pytest.skip("the workbench is built with the wheel, not in a source checkout")
        refs = re.findall(r'(?:src|href)="\./([^"]+)"', page.text)
        assert refs, "the document names its own scripts"
        for ref in refs:
            assert client.get(f"{prefix}/{ref}").status_code == 200, ref
        assert client.get(prefix + "/api/v1/meta").json()["name"] == "Omokage"
        assert f"{prefix}/api/v1/runs" in client.get(prefix + "/openapi.json").json()["paths"]
    if prefix:
        # One application at one prefix: nothing answers at the server's root.
        with TestClient(create_app(tmp_path / "other", prefix=prefix), base_url="http://omokage.test", client=("127.0.0.1", 0)) as client:
            assert client.get("/api/v1/meta").status_code == 404


def test_a_host_mount_supplies_the_prefix_instead(tmp_path, install_tagger, red_image):
    """Mounted at its root, as the WebUI plugins do, Omokage answers below the host's path."""
    inner = create_app(tmp_path / "state")
    host = Starlette()
    hosting.mount(host.router, "/sd-tagger", inner, before=True)
    with TestClient(host, base_url="http://webui.test", client=("127.0.0.1", 0)) as client:
        # A socket.io client opens Engine.IO over polling, then upgrades; the answer names the session.
        handshake = client.get("/sd-tagger/socket.io/", params={"EIO": "4", "transport": "polling"})
        assert handshake.status_code == 200 and handshake.text.startswith('0{"sid":')
        assert client.get("/sd-tagger/api/v1/version").status_code == 200
        run = client.post(
            "/sd-tagger/api/v1/runs",
            files={"images": ("red.png", red_image.read_bytes(), "image/png")},
            data={"options": '{"model":"wd-vit-v3","device":"cpu"}'},
        ).json()
        # What matters here is that the run completed below the host's mount, with its image named.
        assert run["status"] == "completed" and run["items"][0]["type"] == "item.result", run
        assert run["items"][0]["name"] == "red.png", run


def test_the_mount_frames_itself_without_touching_the_host(tmp_path):
    """A host that is already serving has built its middleware; the mount must carry the CSP rule.

    Forge Neo reaches ``on_app_started`` after the first request, and Starlette then refuses
    ``add_middleware`` outright, so the rule that lets a tab embed Omokage travels with the mount.
    """
    inner = create_app(tmp_path / "state")
    host = Starlette(routes=[Route("/", lambda request: PlainTextResponse("host"))])
    with TestClient(host) as client:
        assert client.get("/").text == "host"
        with pytest.raises(RuntimeError):
            host.add_middleware(lambda next_app: next_app)
        hosting.mount(host.router, "/sd-tagger", inner, before=True)
        assert client.get("/sd-tagger/api/v1/version").status_code == 200
        assert client.get("/sd-tagger/api/v1/version").headers["content-security-policy"] == "frame-ancestors 'self'"
        assert client.get("/").text == "host"


def test_the_host_lifespan_is_omokages(tmp_path, install_tagger, red_image):
    """What a plugin writes: ``lifespan=partial(hosting.lifespan, ...)``, and the tab is served."""
    import functools
    import time
    from threading import Thread

    import httpx
    import uvicorn

    from omokage.core.net.ports import bind_first_free_port

    install_tagger("wd-vit-v3")
    inner = create_app(tmp_path / "state")
    host = Starlette(lifespan=functools.partial(hosting.lifespan, app=inner))
    hosting.mount(host.router, "/sd-tagger", inner, before=True)
    socket = bind_first_free_port("127.0.0.1", 0)
    server = uvicorn.Server(uvicorn.Config(host, log_level="warning"))
    thread = Thread(target=server.run, kwargs={"sockets": [socket]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "the host did not start"
            time.sleep(0.05)
        base = f"http://127.0.0.1:{socket.getsockname()[1]}"
        with httpx.Client(base_url=base) as client:
            assert client.get("/sd-tagger/api/v1/version").status_code == 200
            run = client.post(
                "/sd-tagger/api/v1/runs",
                files={"images": ("red.png", red_image.read_bytes(), "image/png")},
                data={"options": '{"model":"wd-vit-v3","device":"cpu"}'},
            ).json()
            assert run["status"] == "completed" and run["items"][0]["type"] == "item.result", run
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        socket.close()
