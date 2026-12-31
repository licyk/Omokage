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


@pytest.mark.e2e
def test_tracked_scope_survives_return_after_reloading_another_screen(tmp_path, red_image, launch, browser_channel):
    from playwright.sync_api import expect, sync_playwright

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "first.png").write_bytes(red_image.read_bytes())
    (second / "second.png").write_bytes(red_image.read_bytes())
    server = OmokageServer(tmp_path / "state", token="temporary-token")
    server.replace_tracked_folders([TrackedFolderGroup("a/b", "First group", (first,)), TrackedFolderGroup("b", "Second group", (second,))])
    with server, sync_playwright() as playwright, launch(playwright, browser_channel) as browser:
        context = browser.new_context(locale="en")
        page = context.new_page()
        page.goto(server.url + "/#/inspect?group=a%2Fb&access_token=temporary-token")
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("second.png", exact=True)).to_have_count(0)
        page.get_by_role("link", name="Models", exact=True).click()
        expect(page).to_have_url(re.compile(r"#/models$"))
        page.get_by_role("link", name="Inspect", exact=True).click()
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        page.get_by_role("link", name="Models", exact=True).click()
        expect(page).to_have_url(re.compile(r"#/models$"))
        page.reload()
        page.get_by_role("link", name="Inspect", exact=True).click()
        expect(page).to_have_url(re.compile(r"#/inspect\?group=(?:a%2Fb|a/b)$"))
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("second.png", exact=True)).to_have_count(0)

        # A new explicit group replaces the previous one, including after reloading other navigation destinations.
        page.goto(server.url + "/#/inspect?group=b")
        expect(page.get_by_text("second.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("first.png", exact=True)).to_have_count(0)
        page.get_by_role("link", name="Models", exact=True).click()
        page.reload()
        page.get_by_role("link", name="Inspect", exact=True).click()
        expect(page.get_by_text("second.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("first.png", exact=True)).to_have_count(0)

        page.goto(server.url + "/#/inspect?tracked=1")
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("second.png", exact=True)).to_be_visible()
        page.get_by_role("link", name="Models", exact=True).click()
        page.reload()
        page.get_by_role("link", name="Inspect", exact=True).click()
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("second.png", exact=True)).to_be_visible()
        expect(page).not_to_have_url(re.compile("access_token"))
        assert page.evaluate("localStorage.getItem('omokage:token')") is None

        # Another child shares the origin and cookies, not the tracked scope.
        manual = context.new_page()
        manual.goto(server.url + "/#/inspect?access_token=temporary-token")
        expect(manual.get_by_role("button", name="Drop images here")).to_be_visible(timeout=15000)
        expect(manual.get_by_text("first.png", exact=True)).to_have_count(0)
        expect(manual.get_by_text("second.png", exact=True)).to_have_count(0)
        manual.close()
        expect(page.get_by_text("first.png", exact=True)).to_be_visible(timeout=15000)
        # A new embedding entry in the same child can explicitly choose the manual workbench.
        page.goto(server.url + "/?renew=1#/inspect?access_token=temporary-token")
        expect(page.get_by_role("button", name="Drop images here")).to_be_visible(timeout=15000)
        expect(page.get_by_text("first.png", exact=True)).to_have_count(0)
        expect(page.get_by_text("second.png", exact=True)).to_have_count(0)
        page.close()
        context.close()
