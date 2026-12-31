import time

from omokage.api.app import create_app
from omokage.core.datasets.collections import CollectionGroup, Collections


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_collection_scope_and_batch(tmp_path, browsers, red_image, install_tagger):
    install_tagger("wd-vit-v3")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "sub").mkdir()
    for path in (a / "first.png", a / "sub" / "second.png", b / "secret.png"):
        path.write_bytes(red_image.read_bytes())
    store = Collections()
    group_a = CollectionGroup("id/a", "generation-a", "A", (a, a / "sub"))
    group_b = CollectionGroup("id/b", "generation-b", "B", (b,))
    store.replace((group_a, group_b))
    app = create_app(tmp_path / "state", token="global", collections=store)
    with browsers(app) as client:
        collection = "/api/v1/collection/"
        ticket = store.issue("id/a", "generation-a")
        assert client.get(collection + "images", headers=auth(ticket)).status_code == 401
        result = client.post(collection + "session", headers=auth(ticket))
        assert result.status_code == 200, result.text
        headers = auth(result.json()["token"])
        assert client.post(collection + "session", headers=auth(ticket)).status_code == 401
        token_b = client.post(collection + "session", headers=auth(store.issue("id/b", "generation-b"))).json()["token"]
        assert client.get("/api/v1/storage/tracked", headers=headers).status_code == 401
        assert client.get("/api/v1/storage/tracked", cookies={"omokage_token": "global"}).status_code == 401
        assert client.get("/api/v1/storage/tracked", headers=auth("global")).status_code == 200
        assert client.get(collection + "images", headers=auth("global")).status_code == 401
        result = client.get(collection + "images", params={"limit": 1}, headers=headers)
        assert result.status_code == 200, result.text
        first = result.json()
        assert first["collectionTotal"] == 2 and len(first["items"]) == 1
        snapshot = first["snapshotId"]
        second = client.get(collection + "images", params={"snapshotId": snapshot, "cursor": first["nextCursor"], "limit": 1}, headers=headers).json()
        assert second["items"][0]["imageId"] != first["items"][0]["imageId"]
        image_id = first["items"][0]["imageId"]
        assert client.get(collection + f"images/{image_id}/preview", params={"snapshotId": snapshot}, headers=headers).status_code == 200
        assert client.get(collection + f"images/{image_id}/preview", params={"snapshotId": snapshot}, headers=auth(token_b)).status_code != 200
        assert client.get(collection + "images", params={"snapshotId": snapshot, "q": "first"}, headers=headers).json()["total"] == 1
        options = client.get(collection + "options", headers=headers)
        assert options.status_code == 200, options.text
        result = client.post(
            collection + "runs",
            headers=headers,
            json={"snapshotId": snapshot, "requestId": "one", "selection": {"kind": "all", "except": []}, "options": {"model": "wd-vit-v3", "device": "cpu"}},
        )
        assert result.status_code == 202, result.text
        run = result.json()
        assert run["plannedCount"] == 2
        assert client.get(collection + "runs/" + run["runId"], headers=auth(token_b)).status_code == 404
        for _ in range(250):
            status = client.get(collection + "runs/" + run["runId"], headers=headers)
            assert status.status_code == 200, status.text
            if status.json()["succeeded"] == 2:
                break
            time.sleep(0.04)
        assert status.json()["succeeded"] == 2, status.json()
        assert not list(a.rglob("*.txt"))
        store.pause()
        assert client.get(collection + "images", headers=headers).status_code == 503
        store.replace((group_b,))
        assert client.get(collection + "images", headers=headers).status_code == 401
        assert client.get(collection + "images", headers=auth(token_b)).status_code == 200


def test_collection_ticket_expiry(tmp_path):
    import pytest

    clock = [0.0]
    store = Collections(lambda: clock[0])
    store.replace([CollectionGroup("a", "identity", "A", (tmp_path,))])
    first = store.issue("a", "identity")
    clock[0] = 61.0
    with pytest.raises(ValueError):
        store.exchange(first)
    token = store.exchange(store.issue("a", "identity"))
    clock[0] += 601.0
    with pytest.raises(ValueError):
        store.authorize(token)
