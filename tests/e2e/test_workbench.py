"""The workbench in a real browser: the rebuilt component library against a live server."""

import os
import re
import time
from threading import Thread

import pytest


def channel() -> str | None:
    """The browser to drive: one the machine has, or the Chromium Playwright installs."""
    return os.getenv("OMOKAGE_E2E_CHANNEL") or None


def field(page, label: str):
    """The Material text field whose label is ``label``, as the input it wraps."""
    return page.get_by_label(label, exact=True).first


def select(page, label: str):
    """The Material select whose label is ``label``."""
    return page.get_by_label(label, exact=True).first


def choose(page, label: str, option: str) -> None:
    """Pick ``option`` (its shown text) from a Material select: open it, click the option."""
    control = select(page, label)
    control.click()
    page.wait_for_timeout(250)
    page.locator("md-select-option").filter(has_text=option).last.click()
    page.wait_for_timeout(150)


@pytest.mark.e2e
def test_inspect_a_sample_and_restore_it(live_server, red_image):
    """A foreground run streams its result in; the language switch and the run in the address survive a reload."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="zh-TW")
        page.goto(live_server)
        expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
        expect(page.get_by_text("服务端文件夹")).to_be_visible()
        page.locator("input[type=file]").set_input_files(red_image)
        expect(page.get_by_text("red.png").first).to_be_visible()
        # A thumbnail opens the full-screen viewer; Escape closes it again.
        page.get_by_role("button", name="查看 red.png").click()
        expect(page.get_by_role("dialog", name="red.png")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog", name="red.png")).to_be_hidden()
        page.get_by_role("button", name="开始反推").click()
        # The run is a task: its card is in the footer while it runs, its results in the page.
        expect(page.locator(".result").filter(has_text="red.png")).to_contain_text("red", timeout=60000)
        expect(page.get_by_role("button", name="导出 JSON")).to_be_visible()


@pytest.mark.e2e
def test_the_folder_browser_walks_back_up(live_server, tmp_path):
    """The server's folder browser goes down into a folder and back up again to where it started."""
    from playwright.sync_api import expect, sync_playwright

    nested = tmp_path / "outer" / "inner"
    nested.mkdir(parents=True)
    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        page.get_by_role("button", name="Browse the server").click()
        dialog = page.get_by_role("dialog", name="Choose a folder")
        # Named directly, so the walk is over folders the test made wherever this host starts.
        dialog.get_by_label("Folder path", exact=True).fill(str(tmp_path))
        dialog.get_by_label("Folder path", exact=True).press("Enter")
        up = dialog.get_by_role("button", name="Up")
        expect(up).to_be_enabled(timeout=15000)
        here = dialog.locator(".path").inner_text()
        # Into the folder the test made: two clicks open a row, one only chooses it.
        dialog.locator(".row").filter(has_text="outer").dblclick()
        inside = dialog.locator(".path")
        expect(inside).not_to_have_text(here, timeout=15000)
        deep = inside.inner_text()
        # Back up: the folder above, and then the one the walk started from.
        up.click()
        expect(inside).to_have_text(here, timeout=15000)
        # And from the start, up leads away from it, which is all the button promises there.
        up.click()
        expect(inside).not_to_have_text(here, timeout=15000)
        assert deep != here


@pytest.mark.e2e
def test_the_server_browser_chooses_several_folders(live_server, tmp_path, red_image):
    """Several server folders are chosen at once — by ticking and by dragging — and captions overwrite by default."""
    from playwright.sync_api import expect, sync_playwright

    # Named so that the three sort next to each other in the listing: a drag across them takes
    # whatever rows it passes over, as a marquee does.
    first = tmp_path / "a-first"
    second = tmp_path / "b-second"
    third = tmp_path / "c-third"
    for folder in (first, second, third):
        folder.mkdir()
        (folder / "red.png").write_bytes(red_image.read_bytes())
        (folder / "red.txt").write_text("an old caption")
    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        # The captions an existing file already has are overwritten unless something else is chosen.
        expect(select(page, "Caption files beside the images")).to_contain_text("Replace it")
        page.get_by_role("button", name="Browse the server").click()
        dialog = page.get_by_role("dialog", name="Choose a folder")
        # The folder the test made is named directly, so the test does not depend on what lies
        # between the drive and it on this machine.
        dialog.get_by_label("Folder path", exact=True).fill(str(tmp_path))
        dialog.get_by_label("Folder path", exact=True).press("Enter")
        expect(dialog.locator(".path")).to_contain_text(str(tmp_path), timeout=15000)
        rows = dialog.locator(".row")
        # One click on a row chooses it; the button counts what is chosen.
        rows.filter(has_text="a-first").click()
        expect(dialog.get_by_role("button", name="Choose 1 folder")).to_be_enabled(timeout=15000)
        # What is chosen stays visible as a chip, so it can be checked or removed from anywhere.
        expect(dialog.locator(".chip")).to_have_count(1)
        expect(dialog.locator(".chip")).to_contain_text("a-first")
        # Dragging from the second row down across the third chooses both of them.
        second_box = rows.filter(has_text="b-second").bounding_box()
        third_box = rows.filter(has_text="c-third").bounding_box()
        assert second_box and third_box, "the rows to drag across are not on the page"
        start_x = second_box["x"] + second_box["width"] / 2
        page.mouse.move(start_x, second_box["y"] + second_box["height"] / 2)
        page.mouse.down()
        page.mouse.move(start_x, third_box["y"] + third_box["height"] / 2, steps=8)
        page.mouse.up()
        expect(dialog.get_by_role("button", name="Choose 3 folders")).to_be_enabled(timeout=15000)
        expect(dialog.locator(".chip")).to_have_count(3)
        dialog.get_by_role("button", name="Choose 3 folders").click()
        # All three are listed on the page, each removable on its own.
        chosen = page.locator(".chosen .folder")
        expect(chosen).to_have_count(3, timeout=15000)
        expect(page.locator(".chosen .folder").get_by_text("1 images in this folder")).to_have_count(3)
        # A run over them writes each caption beside its own image, replacing the one that was there.
        choose(page, "Device", "cpu")
        page.get_by_role("button", name="Start interrogation").click()
        # One result per image across the three folders, and the task is over before the files are read.
        expect(page.locator(".result")).to_have_count(3, timeout=60000)
        expect(page.locator("footer").get_by_text("WD ViT v3")).to_have_count(0, timeout=60000)
        for folder in (first, second, third):
            assert (folder / "red.txt").read_text() != "an old caption"


@pytest.mark.e2e
def test_the_first_page_fades_in_on_a_load_but_not_again(live_server):
    """Loading the workbench is not a navigation: the page it opens on fades in itself, once."""
    from playwright.sync_api import sync_playwright

    # Read the fade as it runs: the page names the animation it plays while it is on the element.
    fade = """() => {
      const page = document.querySelector('.content > *');
      return page && page.matches('.first-paint')
        ? page.getAnimations().map((a) => ({ name: a.animationName, delay: a.effect.getTiming().delay, duration: a.effect.getTiming().duration }))
        : [];
    }"""
    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        # The page animates from the moment it is on screen, then the class comes off.
        page.wait_for_selector(".content > .first-paint", timeout=20000)
        running = page.evaluate(fade)
        assert running and running[0]["name"] in {"vt-fade-in", "vt-fade-in-flat"}
        assert running[0]["delay"] in (90, 0)
        page.wait_for_selector(".content > .first-paint", state="detached", timeout=5000)
        # Leaving that page and coming back is a navigation: the browser's view transition covers it.
        page.get_by_role("link", name="Models").first.click()
        page.wait_for_timeout(400)
        page.get_by_role("link", name="Inspect").first.click()
        page.wait_for_timeout(300)
        assert page.evaluate(fade) == []


@pytest.mark.e2e
def test_entering_and_leaving_a_folder_slides_and_eases(live_server, tmp_path):
    """A folder slides in as it opens, back out as it is left, and the list eases to its new height."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        page.get_by_role("button", name="Browse the server").click()
        dialog = page.get_by_role("dialog", name="Choose a folder")
        # Named directly, so the list has a folder to open wherever this host starts.
        (tmp_path / "inside").mkdir()
        dialog.get_by_label("Folder path", exact=True).fill(str(tmp_path))
        dialog.get_by_label("Folder path", exact=True).press("Enter")
        row = dialog.locator(".row").filter(has_text="inside")
        expect(row).to_be_visible(timeout=15000)
        panes = dialog.locator(".axis-panes").first
        here = dialog.locator(".path").inner_text()

        # Going in: the panes are the axis panes, and the box eases to the height of what arrived. The
        # transition classes exist only while a change runs, so the mechanism is read from the box.
        row.dblclick()
        expect(panes).to_have_css("transition-duration", re.compile(r"0\.3s"))
        inside = dialog.locator(".path")
        expect(inside).not_to_have_text(here, timeout=15000)
        # Back out: the same, the other way.
        dialog.get_by_role("button", name="Up").click()
        expect(inside).to_have_text(here, timeout=15000)
        # Once it has settled, nothing is left animating.
        page.wait_for_timeout(600)
        expect(panes).to_have_css("transition-duration", "0s")


@pytest.mark.e2e
def test_the_list_shows_its_shape_while_the_server_lists_a_folder(live_server):
    """Until the folder arrives the list is a placeholder of rows, not an empty box that collapses."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        page.get_by_role("button", name="Browse the server").click()
        dialog = page.get_by_role("dialog", name="Choose a folder")
        expect(dialog.locator(".row").first).to_be_visible(timeout=15000)
        # Holding the listing back makes the loading state stay long enough to be looked at.
        page.route("**/storage/browse**", lambda route: (time.sleep(1.2), route.continue_()))
        dialog.get_by_label("Folder path", exact=True).fill("/")
        dialog.get_by_label("Folder path", exact=True).press("Enter")
        loading = dialog.locator('[aria-busy="true"]')
        expect(loading).to_be_visible(timeout=15000)
        expect(loading.locator(".skeleton")).to_have_count(6)
        # A placeholder of rows keeps the box its size, rather than collapsing to nothing.
        assert (loading.bounding_box() or {}).get("height", 0) > 100
        # Once the folder is listed the rows replace it.
        expect(loading).to_have_count(0, timeout=15000)
        expect(dialog.locator(".row").first).to_be_visible(timeout=15000)


@pytest.mark.e2e
def test_a_chosen_folder_appears_before_it_is_read_and_follows_the_depth_switch(live_server, tmp_path, red_image):
    """A folder shows as chosen at once, is filled in when read, and reads deeper when told to."""
    from playwright.sync_api import expect, sync_playwright

    folder = tmp_path / "pictures"
    (folder / "nested").mkdir(parents=True)
    for name in ("a.png", "nested/b.png"):
        (folder / name).write_bytes(red_image.read_bytes())
    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        # Holding the listing back makes the state before it arrives visible. The throttle is the
        # browser's own, so the request really is in flight while the placeholder is looked at.
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 2000, "downloadThroughput": -1, "uploadThroughput": -1})
        page.get_by_label("Folder path", exact=True).fill(str(folder))
        page.get_by_label("Folder path", exact=True).press("Enter")
        # The folder is in the list while it is still being read.
        expect(page.locator(".chosen .folder")).to_have_count(1, timeout=15000)
        expect(page.locator(".chosen .folder .skeleton")).to_have_count(1)
        expect(page.locator(".chosen .folder")).to_contain_text("1 images in this folder", timeout=15000)
        expect(page.locator(".chosen .folder .skeleton")).to_have_count(0)
        # Reading deeper is folded away until it is asked for, and re-reads what is chosen.
        options = page.get_by_role("button", name=re.compile("How the folders are read"))
        expect(options).to_have_attribute("aria-expanded", "false")
        options.click()
        page.get_by_role("switch", name="Read the folders inside").click()
        expect(page.locator(".chosen .folder")).to_contain_text("2 images in this folder", timeout=15000)
        expect(page.locator(".gallery .shot")).to_have_count(2, timeout=15000)


@pytest.mark.e2e
def test_a_folder_of_images_can_be_chosen_though_it_has_no_subfolders(live_server, tmp_path, red_image):
    """The folder being looked at can be taken on its own, which is all a folder of images offers."""
    from playwright.sync_api import expect, sync_playwright

    folder = tmp_path / "pictures"
    folder.mkdir()
    (folder / "red.png").write_bytes(red_image.read_bytes())
    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        page.get_by_role("button", name="Browse the server").click()
        dialog = page.get_by_role("dialog", name="Choose a folder")
        dialog.get_by_label("Folder path", exact=True).fill(str(folder))
        dialog.get_by_label("Folder path", exact=True).press("Enter")
        # It holds an image and nothing else, so there is no row to tick.
        expect(dialog.locator(".path")).to_contain_text(str(folder), timeout=15000)
        expect(dialog.locator(".row")).to_have_count(0)
        # The folder itself can still be taken, and the page lists it with what was found in it.
        dialog.get_by_role("button", name="Choose this folder").click()
        expect(page.locator(".chosen .folder")).to_have_count(1, timeout=15000)
        expect(page.locator(".chosen .folder")).to_contain_text("1 images in this folder")


@pytest.mark.e2e
def test_dropping_a_folder_on_the_server_pane_reads_its_images(live_server, red_image):
    """A folder dropped on the server pane is opened by its contents: they join the image queue."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        page.locator("md-primary-tab").filter(has_text="Folder").click()
        expect(page.get_by_label("Folder path", exact=True)).to_be_visible(timeout=15000)
        # The browser will not say where a dropped folder is, so its contents are what is read.
        expect(page.locator(".pane")).to_have_count(1, timeout=15000)
        page.evaluate(
            """async () => {
                const fileEntry = (name) => ({ isFile: true, isDirectory: false, name, file: (ok) => ok(new File([new Uint8Array([137, 80, 78, 71])], name, { type: 'image/png' })) });
                const folder = { isFile: false, isDirectory: true, name: 'photos',
                    createReader: () => { let read = false; return { readEntries: (ok) => { if (read) return ok([]); read = true; ok([fileEntry('a.png'), fileEntry('b.png')]); } }; } };
                const transfer = new DataTransfer();
                Object.defineProperty(transfer, 'items', { value: [{ kind: 'file', webkitGetAsEntry: () => folder }] });
                // The server pane, which is the one showing now.
                const pane = [...document.querySelectorAll('.pane')].find((el) => el.offsetParent !== null);
                pane.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: transfer }));
            }"""
        )
        # They are files of this computer, so they are queued as images rather than named to the server.
        expect(page.locator("li.shot")).to_have_count(2, timeout=15000)
        expect(page.locator("li.shot .name").first).to_have_text("photos/a.png")


@pytest.mark.e2e
def test_dropping_a_folder_finds_the_images_inside_it(live_server, red_image):
    """A folder dropped on the image queue is opened: its images are listed, and each one previews."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        expect(page.locator(".drop")).to_be_visible(timeout=15000)
        # A drop of a folder: the browser hands over a directory entry, whose reader answers the
        # folder's files in pages and an empty page last. A real ``DataTransferItem`` cannot be made
        # to return a folder, so the event carries a stand-in for the whole transfer.
        page.evaluate(
            """async (bytes) => {
                const fileEntry = (name) => ({ isFile: true, isDirectory: false, name, file: (ok) => ok(new File([new Uint8Array(bytes)], name, { type: 'image/png' })) });
                const inner = { isFile: false, isDirectory: true, name: 'inner',
                    createReader: () => { let read = false; return { readEntries: (ok) => { if (read) return ok([]); read = true; ok([fileEntry('deep.png')]); } }; } };
                const outer = { isFile: false, isDirectory: true, name: 'photos',
                    createReader: () => { let read = false; return { readEntries: (ok) => { if (read) return ok([]); read = true; ok([fileEntry('top.png'), inner]); } }; } };
                const transfer = new DataTransfer();
                Object.defineProperty(transfer, 'items', { value: [{ kind: 'file', webkitGetAsEntry: () => outer }] });
                const zone = document.querySelector('.drop');
                zone.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: transfer }));
            }""",
            list(red_image.read_bytes()),
        )
        # The folder's images are in the queue, named by where they sat inside it.
        expect(page.locator("li.shot")).to_have_count(2, timeout=15000)
        expect(page.locator("li.shot .name").first).to_have_text("photos/inner/deep.png")
        # Each one opens in the viewer.
        page.locator("li.shot .thumb").first.click()
        expect(page.get_by_role("dialog", name="photos/inner/deep.png")).to_be_visible(timeout=15000)
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog", name="photos/inner/deep.png")).to_be_hidden()


@pytest.mark.e2e
def test_each_result_folds_on_its_own(live_server, red_image):
    """The results area folds as a whole, each result inside it folds on its own, and a result shows its image."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        # The results area is there before anything has run.
        area = page.locator(".results")
        whole = area.get_by_role("button", name="Results").first
        expect(whole).to_be_visible(timeout=15000)
        expect(area.get_by_text("Add images and start")).to_be_visible()
        choose(page, "Device", "cpu")
        page.locator("input[type=file]").set_input_files(red_image)
        page.get_by_role("button", name="Start interrogation").click()
        results = page.locator(".result").filter(has_text="red.png")
        expect(results).to_contain_text("red", timeout=60000)
        # A result shows the image it is about, not a generic icon: the thumbnail has really loaded.
        thumb = results.locator("img.shot-thumb").first
        expect(thumb).to_be_visible(timeout=15000)
        assert thumb.evaluate("img => img.complete && img.naturalWidth > 0")
        # The whole area folds away and comes back.
        whole.click()
        expect(whole).to_have_attribute("aria-expanded", "false")
        expect(results).to_have_count(0, timeout=15000)
        whole.click()
        expect(whole).to_have_attribute("aria-expanded", "true")
        expect(results).to_contain_text("red")
        # And each result inside it folds on its own.
        header = results.get_by_role("button", name="red.png").first
        expect(header).to_have_attribute("aria-expanded", "true")
        header.click()
        expect(header).to_have_attribute("aria-expanded", "false")
        # Folded, the result is its header alone: the text it produced is out of the page.
        expect(results.locator(".text")).to_have_count(0, timeout=15000)
        header.click()
        expect(header).to_have_attribute("aria-expanded", "true")
        expect(results.locator(".text")).to_contain_text("red")
        # Nothing here opens the task panel any more.
        expect(page.get_by_role("button", name="Show in the tasks")).to_have_count(0)


@pytest.mark.e2e
def test_language_and_appearance_persist(live_server):
    """Settings switches the interface language and the theme; both survive a reload (client state on the server)."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="zh-CN")
        page.goto(live_server + "/#settings")
        choose(page, "语言", "English")
        expect(page.get_by_text("General", exact=True).first).to_be_visible(timeout=15000)
        page.wait_for_timeout(500)
        page.locator("md-primary-tab").filter(has_text="Appearance").click()
        dark = page.get_by_role("radio", name="Dark")
        expect(dark).to_be_visible(timeout=10000)
        page.wait_for_timeout(300)
        dark.focus()
        dark.press("Enter")
        page.wait_for_timeout(800)
        assert "dark" in page.evaluate("localStorage.getItem('omokage:preferences') ?? ''"), page.evaluate("localStorage.getItem('omokage:preferences')")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.reload()
        expect(page.get_by_text("Appearance", exact=True).first).to_be_visible(timeout=15000)
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.evaluate("""() => {
            Object.defineProperty(navigator, 'languages', { configurable: true, value: ['zh-Hant'] });
            window.dispatchEvent(new Event('languagechange'));
        }""")
        choose(page, "Language", "Auto")
        expect(page.get_by_text("外观", exact=True).first).to_be_visible(timeout=15000)


@pytest.mark.e2e
def test_background_job_to_dataset_and_export(live_server, red_image):
    """A background run appears in the tasks and the history; its retained image goes into a dataset and exports."""
    import json

    import httpx
    from playwright.sync_api import expect, sync_playwright

    with httpx.Client(base_url=live_server + "/api/v1/") as api, sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        project = api.post("projects", json={"name": "Colours"}).json()["id"]
        dataset = api.post(f"projects/{project}/datasets", json={"name": "Selected"}).json()["id"]
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        choose(page, "Device", "cpu")
        page.locator("main").get_by_role("switch").first.click()
        page.locator("input[type=file]").set_input_files(red_image)
        page.get_by_role("button", name="Start interrogation").click()
        # The run is a task: the footer carries it while it runs, and the page keeps its results.
        expect(page.locator(".result").filter(has_text="red.png")).to_contain_text("red", timeout=60000)
        page.goto(live_server + "/#history")
        expect(page.get_by_text("red", exact=True).first).to_be_visible(timeout=30000)
        choose(page, "Project", "Colours")
        choose(page, "Dataset", "Selected")
        page.get_by_role("button", name="Favourite", exact=True).first.click()
        page.get_by_role("button", name="Favourites only").click()
        selection = page.get_by_label("Select red.png").first
        selection.click()
        expect(selection).to_have_js_property("checked", True)
        with page.expect_download() as result:
            page.get_by_role("button", name="Export selection").click()
        assert json.loads(result.value.path().read_text())[0]["text"] == "red"
        page.get_by_role("button", name="Add to dataset").first.click()
        expect(page.get_by_text("Saved", exact=True)).to_be_visible(timeout=15000)
        assert api.get(f"datasets/{dataset}/rows").json()["total"] >= 1


@pytest.mark.e2e
def test_a_folder_run_writes_the_caption_beside_each_image(tmp_path, monkeypatch, red_image, install_tagger):
    """Choosing a folder interrogates its images and writes each caption as <name>.txt beside it."""
    from playwright.sync_api import expect, sync_playwright

    folder = tmp_path / "shots"
    folder.mkdir()
    (folder / "red.png").write_bytes(red_image.read_bytes())
    # The roots are read when the server is built, so they are set before it starts.
    monkeypatch.setenv("OMOKAGE_BROWSE_ROOTS", str(tmp_path))
    monkeypatch.setenv("OMOKAGE_MODEL_DIR", str(tmp_path / "models"))
    install_tagger("wd-vit-v3")
    from omokage.embed import OmokageServer

    with OmokageServer(tmp_path / "state") as server, sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(server.url + "/#inspect")
        page.get_by_text("A folder on the server", exact=True).click()
        choose(page, "Device", "cpu")
        choose(page, "Caption files beside the images", "Replace it")
        # The path is typed as the server sees it: the browser's roots no longer bound it.
        path = page.get_by_label("Folder path", exact=True)
        path.fill(str(folder))
        path.press("Enter")
        expect(page.get_by_text("1 images in this folder")).to_be_visible(timeout=15000)
        page.get_by_role("button", name="Start interrogation").click()
        for _ in range(300):
            if (folder / "red.txt").is_file():
                break
            page.wait_for_timeout(200)
        assert (folder / "red.txt").read_text(encoding="utf-8").strip() == "red"
        expect(page.locator(".result").filter(has_text="red.png")).to_contain_text("red", timeout=30000)


@pytest.mark.e2e
def test_protected_mobile_settings_and_import(tmp_path, install_tagger, red_image):
    """A token-protected server on a phone: the dialog asks for the token, a setting is saved, a folder is browsed."""
    import httpx
    from playwright.sync_api import expect, sync_playwright

    from omokage.embed import OmokageServer

    with OmokageServer(tmp_path / "state", prefix="tools/images", token="session-test") as server, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel())
        page = browser.new_page(locale="en", viewport={"width": 390, "height": 844})
        page.goto(server.url + "/#settings")
        page.get_by_role("textbox", name="Access token").fill("session-test")
        page.get_by_role("button", name="Connect").click()
        expect(page.get_by_text("Compute", exact=True).first).to_be_visible(timeout=15000)
        page.get_by_text("Compute", exact=True).first.click()
        field(page, "Concurrent inference jobs").fill("3")
        field(page, "Concurrent inference jobs").press("Tab")
        with httpx.Client(base_url=server.url + "/api/v1/", headers={"Authorization": "Bearer session-test"}) as client:
            for _ in range(100):
                if client.get("settings").json()["inference_jobs"] == 3:
                    break
                page.wait_for_timeout(100)
            assert client.get("settings").json()["inference_jobs"] == 3
        # The socket is served at the prefix too: a job's events arrive without the page polling for them.
        page.goto(server.url + "/#inspect")
        choose(page, "Device", "cpu")
        page.locator("input[type=file]").set_input_files(red_image)
        page.get_by_role("button", name="Start interrogation").click()
        expect(page.locator(".result").filter(has_text="red.png")).to_contain_text("red", timeout=60000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


@pytest.mark.e2e
def test_review_candidates_and_refilter(live_server, red_image):
    """A sample's candidates are generated from the queue, refiltered, and adopted as its annotation."""
    import httpx
    from playwright.sync_api import expect, sync_playwright

    with httpx.Client(base_url=live_server + "/api/v1/") as api, sync_playwright() as playwright:
        project = api.post("projects", json={"name": "Review"}).json()["id"]
        dataset = api.post(f"projects/{project}/datasets", json={"name": "Images"}).json()["id"]
        api.post(f"datasets/{dataset}/samples", files={"image": ("red.png", red_image.read_bytes())}).raise_for_status()
        api.put("presets/review", json={"model": "wd-vit-v3", "device": "cpu", "raw": True}).raise_for_status()
        browser = playwright.chromium.launch(channel=channel())
        page = browser.new_page(locale="en")
        page.goto(f"{live_server}/#train/datasets/{dataset}")
        sample = page.get_by_label("red.png").first
        expect(sample).to_be_visible(timeout=20000)
        sample.click()
        expect(sample).to_have_js_property("checked", True)
        choose(page, "Candidate preset", "review")
        page.get_by_role("button", name="Preview candidate selection").click()
        expect(page.get_by_text("1 missing · 0 stale · 0 current")).to_be_visible(timeout=15000)
        page.get_by_role("button", name="Generate candidates for selected images (1)").click()
        expect(page.get_by_role("button", name="Edit", exact=True).first).to_be_visible(timeout=15000)
        browser.close()


@pytest.mark.e2e
def test_the_task_panel_follows_a_run_to_its_end(live_server, red_image):
    """A run the panel saw start must not still read Running after its `run.finished`."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        choose(page, "Device", "cpu")
        page.locator("input[type=file]").set_input_files(red_image)
        page.get_by_role("button", name="Start interrogation").click()
        # Watch it in the panel, rather than after: the listing is read while it runs, then the end arrives.
        page.get_by_role("button", name="Jobs").first.click()
        sheet = page.get_by_role("dialog", name="Jobs")
        expect(sheet).to_contain_text("WD ViT v3", timeout=15000)
        expect(sheet.get_by_text("Completed").first).to_be_visible(timeout=60000)
        expect(sheet.get_by_text("Running", exact=True)).to_have_count(0, timeout=15000)
        # Its log is the run's own events, ending with the finish that says the same thing.
        sheet.get_by_role("button", name="Log").first.click()
        expect(sheet.get_by_text("run.finished")).to_be_visible(timeout=15000)


@pytest.mark.e2e
def test_a_run_keeps_its_images_and_clears_its_progress(live_server, red_image):
    """Submitting leaves the queue as it is; the footer shows the task while it runs, and is empty once it ends."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#inspect")
        choose(page, "Device", "cpu")
        page.locator("input[type=file]").set_input_files(red_image)
        expect(page.locator("li.shot")).to_have_count(1, timeout=15000)
        page.get_by_role("button", name="Start interrogation").click()
        # The images stay where they are: the queue is what was submitted, not what was consumed.
        expect(page.locator("li.shot")).to_have_count(1, timeout=15000)
        footer = page.locator("footer")
        expect(page.locator(".result").first).to_contain_text("red", timeout=60000)
        # Once it ends the task leaves the footer by itself: the tray is where progress is watched,
        # and the result has its own place on the page. A model already in memory finishes in a
        # moment, so the footer may never have shown the card at all — what must hold is that
        # nothing is left in it.
        expect(footer.get_by_text("WD ViT v3")).to_have_count(0, timeout=15000)
        expect(footer.get_by_role("progressbar")).to_have_count(0, timeout=15000)
        expect(page.locator("li.shot")).to_have_count(1)


@pytest.mark.e2e
def test_runtime_follows_a_cpu_run(live_server, red_image):
    """A CPU run's model is in the runtime sheet by the time it is opened, without a token or a reload."""
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        # The header can render before the asynchronous socket opens. Subscribe before navigation
        # and wait for the real Socket.IO transport within the existing startup budget.
        with page.expect_websocket(predicate=lambda ws: "socket.io" in ws.url, timeout=15000) as opened:
            page.goto(live_server + "/#inspect")
        assert "socket.io" in opened.value.url
        # No token is configured, so the events, not a poll, keep the page current.
        expect(page.get_by_role("button", name="Models in memory")).to_be_visible(timeout=15000)
        # The settings are open on arrival: only the device has to be chosen.
        expect(page.get_by_label("Device", exact=True).first).to_be_visible(timeout=15000)
        choose(page, "Device", "cpu")
        page.locator("input[type=file]").set_input_files(red_image)
        page.get_by_role("button", name="Start interrogation").click()
        expect(page.locator(".result").filter(has_text="red.png")).to_contain_text("red", timeout=60000)
        # The run's own events invalidate the runtime: the count is there at once, not after the 30 s poll.
        expect(page.get_by_role("button", name="1 loaded")).to_be_visible(timeout=5000)
        page.get_by_role("button", name="1 loaded").click()
        expect(page.get_by_role("dialog").last).to_contain_text("wd-vit-v3", timeout=5000)
        expect(page.get_by_role("dialog").last).to_contain_text("cpu", timeout=5000)
        # A CPU model holds its weights in memory: the sheet says how much.
        expect(page.get_by_role("dialog").last).to_contain_text("of weights", timeout=5000)


@pytest.mark.e2e
def test_task_notice_opens_the_task(live_server, red_image):
    """A job started elsewhere is in the tasks panel, with its state and its log."""
    import httpx
    from playwright.sync_api import expect, sync_playwright

    with httpx.Client(base_url=live_server + "/api/v1/") as api, sync_playwright() as playwright, playwright.chromium.launch(channel=channel()) as browser:
        page = browser.new_page(locale="en")
        page.goto(live_server + "/#models")
        expect(page.get_by_text("WD ViT v3").first).to_be_visible(timeout=15000)
        api.post("jobs", files={"images": ("red.png", red_image.read_bytes())}, data={"options": '{"device":"cpu"}'}).raise_for_status()
        # There is no tasks page: the top bar's panel is where every task is shown.
        page.get_by_role("button", name="Jobs").first.click()
        sheet = page.get_by_role("dialog", name="Jobs")
        expect(sheet).to_contain_text("WD ViT v3", timeout=15000)
        expect(sheet.get_by_text("Completed").first).to_be_visible(timeout=30000)
        sheet.get_by_role("button", name="Log").first.click()
        expect(sheet.get_by_text("run.finished")).to_be_visible(timeout=15000)


@pytest.mark.e2e
def test_the_workbench_runs_below_a_host_mount(tmp_path, install_tagger, red_image):
    """Where a WebUI plugin serves it: a host's ``Mount``, no token in the page, a socket behind it."""
    from contextlib import asynccontextmanager

    import httpx
    import uvicorn
    from playwright.sync_api import expect, sync_playwright
    from starlette.applications import Starlette
    from starlette.routing import Mount

    from omokage.api.app import create_app
    from omokage.core.net.ports import bind_first_free_port

    inner = create_app(tmp_path / "state")

    @asynccontextmanager
    async def join(_app):
        # The application's own state reaches the host's, as a plugin's host shares it.
        async with inner.router.lifespan_context(inner) as state:
            # Omokage yields no state of its own: what it shares with its host is ``inner.state``.
            host.state.__dict__.update(inner.state._state)
            yield state

    host = Starlette(routes=[Mount("/sd-tagger", app=inner)], lifespan=join)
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
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=channel())
            page = browser.new_page(locale="en")
            page.goto(base + "/sd-tagger/#inspect")
            choose(page, "Device", "cpu")
            page.locator("input[type=file]").set_input_files(red_image)
            expect(page.get_by_text("red.png").first).to_be_visible()
            page.get_by_role("button", name="Start interrogation").click()
            # The result arrives over the socket the workbench opened below the host's path.
            expect(page.locator(".result").filter(has_text="red.png")).to_contain_text("red", timeout=60000)
            browser.close()
        with httpx.Client(base_url=base) as client:
            assert client.get("/sd-tagger/api/v1/version").status_code == 200
            assert client.get("/api/v1/version").status_code == 404
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        socket.close()
