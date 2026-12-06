import json
from threading import Event

import httpx
import pytest
import socketio
from socketio.exceptions import ConnectionError as SocketConnectionError
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from omokage.embed import OmokageServer


@pytest.mark.e2e
def test_prefixed_streams_share_events(tmp_path, install_tagger, red_image):
    install_tagger("wd-vit-v3")
    with OmokageServer(tmp_path / "state", prefix="tools/images", token="secret") as server:
        base = server.url
        url = base.replace("http://", "ws://") + "/api/v1/runs/stream"
        body = {"files": ["red.png"], "options": {"device": "cpu"}}
        with connect(url) as ws:
            ws.send(json.dumps(body))
            with pytest.raises(ConnectionClosed) as rejected:
                ws.recv()
            assert rejected.value.rcvd and rejected.value.rcvd.code == 1008
        client = socketio.Client()
        finished = Event()
        notices = []

        @client.on("event")
        def event(data):
            notices.append(data)
            if data["type"] == "run.finished":
                finished.set()

        # One application at one prefix: the socket is served there too, not at the server's root.
        with pytest.raises(SocketConnectionError):
            client.connect(base, socketio_path="tools/images/socket.io", auth={"token": "bad"}, transports=["websocket"])
        client = socketio.Client()
        client.on("event", event)
        client.connect(base, socketio_path="tools/images/socket.io", auth={"token": "secret"}, transports=["websocket"])
        try:
            with connect(url) as ws:
                ws.send(json.dumps(body | {"token": "secret"}))
                ws.send(red_image.read_bytes())
                ws.send(b"")
                events = [json.loads(line) for line in ws]
            assert events[0]["type"] == "run.started"
            assert next(x for x in events if x["type"] == "item.result")["text"] == "red"
            assert events[-1]["status"] == "completed"
            assert finished.wait(5)
            rid = events[0]["run_id"]
            assert any(n.get("run_id") == rid and n["type"] == "run.finished" for n in notices)
            assert httpx.get(base + "/api/v1/runs/" + rid, headers={"authorization": "Bearer secret"}).json()["status"] == "completed"
        finally:
            client.disconnect()
