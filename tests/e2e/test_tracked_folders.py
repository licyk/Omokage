import re

import pytest

from omokage.embed import OmokageServer, TrackedFolderGroup


@pytest.mark.e2e
def test_tracked_scope_updates_and_consumes_token(tmp_path, red_image, launch, browser_channel):
    from playwright.sync_api import expect, sync_playwright

    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    image = first / "first.png"
    image.write_bytes(red_image.read_bytes())
    (second / "second.png").write_bytes(red_image.read_bytes())
    server = OmokageServer(tmp_path / "state", token="temporary-token")
    server.replace_tracked_folders([TrackedFolderGroup("a/b", "First group", (first,)), TrackedFolderGroup("b", "Second group", (second,))])
    with server, sync_playwright() as playwright, launch(playwright, browser_channel) as browser:
        page = browser.new_page(locale="en")
        page.goto(server.url + "/#/inspect?tracked=1&access_token=temporary-token")
        expect(page).not_to_have_url(re.compile("access_token"))
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("second.png", exact=True)).to_be_visible()
        assert page.evaluate("localStorage.getItem('omokage:token')") is None
        page.goto(server.url + "/#/inspect?group=a%2Fb")
        expect(page.get_by_text("First group", exact=True)).to_be_visible()
        expect(page.get_by_text("first.png", exact=True)).to_be_visible()
        expect(page.get_by_text("second.png", exact=True)).to_have_count(0)
        page.get_by_role("button", name="View first.png").click()
        expect(page.get_by_role("dialog", name="first.png")).to_be_visible()
        server.replace_tracked_folders([TrackedFolderGroup("b", "Second group", (second,))])
        expect(page.get_by_text("No tracked folders are currently available.")).to_be_visible(timeout=15000)
        expect(page.get_by_text("first.png", exact=True)).to_have_count(0)
        expect(page.get_by_text("second.png", exact=True)).to_have_count(0)
        expect(page.get_by_role("dialog", name="first.png")).to_be_hidden()
        assert image.is_file()
