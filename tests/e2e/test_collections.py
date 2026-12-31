import re

import pytest

from omokage.embed import CollectionGroup, OmokageServer, TrackedFolderGroup


@pytest.mark.e2e
def test_scoped_collection_browser(tmp_path, red_image, install_tagger, launch, browser_channel):
    from playwright.sync_api import expect, sync_playwright

    install_tagger("wd-vit-v3")
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    for i in range(32):
        (first / f"a{i:02}.png").write_bytes(red_image.read_bytes())
    (second / "b.png").write_bytes(red_image.read_bytes())
    server = OmokageServer(tmp_path / "state", token="global-token", collection_views=True)
    a = CollectionGroup("id/a", "identity-a", "A", (first,))
    b = CollectionGroup("id/b", "identity-b", "B", (second,))
    server.replace_collections([a, b])
    server.replace_tracked_folders([TrackedFolderGroup("id/a", "A", (first,)), TrackedFolderGroup("id/b", "B", (second,))])
    with server, sync_playwright() as playwright, launch(playwright, browser_channel) as browser:
        context = browser.new_context(locale="en")
        global_page = context.new_page()
        global_page.goto(server.url + "/#/inspect?tracked=1&access_token=global-token")
        expect(global_page.get_by_text("a00.png", exact=True)).to_be_visible(timeout=15000)
        assert not any(c["name"] == "omokage_token" for c in context.cookies())
        expect(global_page.locator("img").first).to_have_attribute("src", re.compile("^blob:"), timeout=15000)

        page = context.new_page()
        requests = []
        page.on("request", lambda r: requests.append(r.url))
        ticket = server.issue_collection_view("id/a", "identity-a")
        page.goto(server.url + "/#/inspect?collection=1&collection_ticket=" + ticket)
        expect(page).not_to_have_url(re.compile("collection_ticket"))
        expect(page.get_by_text("a00.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("b.png", exact=True)).to_have_count(0)
        expect(page.locator("img").first).to_have_attribute("src", re.compile("^blob:"), timeout=15000)
        page.locator(".grid article").filter(has_text="a00.png").locator("md-checkbox").click()
        page.get_by_role("button", name="Next page").click()
        expect(page.get_by_text("a31.png", exact=True)).to_be_visible(timeout=15000)
        page.locator(".grid article").filter(has_text="a31.png").locator("md-checkbox").click()
        expect(page.get_by_text("2 selected · 1 hidden")).to_be_visible()
        page.get_by_role("button", name="Run interrogation (2)").click()
        expect(page.get_by_text(re.compile("2 succeeded"))).to_be_visible(timeout=20000)
        assert all("/api/v1/collection/" in r for r in requests if "/api/" in r)
        assert not any("socket.io" in r for r in requests)
        page.reload()
        expect(page.get_by_text("a00.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text(re.compile("2 succeeded"))).to_be_visible(timeout=15000)
        other = context.new_page()
        other.goto(server.url + "/#/inspect?collection=1&collection_ticket=" + server.issue_collection_view("id/b", "identity-b"))
        expect(other.get_by_text("b.png", exact=True)).to_be_visible(timeout=15000)
        expect(other.get_by_text("a00.png", exact=True)).to_have_count(0)
        server.replace_collections([b])
        page.bring_to_front()
        page.get_by_role("button", name="Refresh images").click()
        expect(page.get_by_text(re.compile("Reopen from instance management"))).to_be_visible(timeout=10000)
        expect(page.get_by_text("a00.png", exact=True)).to_have_count(0)
        expect(other.get_by_text("b.png", exact=True)).to_be_visible()
        assert len(list(first.glob("*.png"))) == 32
