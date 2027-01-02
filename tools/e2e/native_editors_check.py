"""Exercise editors from the real Studio menu with every other origin blocked."""
import os
import re
from zipfile import ZipFile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect
import pytest

from studio_stand import owner_page, running
from textures_check import browser


@pytest.mark.parametrize("editor", ["tileforge", "projection", "texturelab", "tilelab", "font-viewer"])
def test_embedded_editor(browser, tmp_path, editor):
    files = Path(__file__).resolve().parents[2] / "src/buildbible/extensions"
    model = files / "motion_studio/ui/figures/fox.glb"
    product, companion = tmp_path / "product", tmp_path / "companion"
    evidence = Path(os.environ.get("BB_PBR_EVIDENCE", tmp_path))
    evidence.mkdir(parents=True, exist_ok=True)
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion,
                                                {"art/fox.glb": model.read_bytes()}) as (page, project):
        outside, failed = [], []

        def intercept(route):
            request = route.request
            path = urlsplit(request.url).path   # «/…/start» launches a program; «/api/start» is the page of the first steps
            if request.url.startswith(studio[1] + "/") and (path == "/api/start" or not path.endswith("/start")):
                route.continue_()
            else:
                outside.append(path)
                route.abort()

        page.route("**/*", intercept)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:180]))
        page.on("response", lambda r: failed.append((r.status, urlsplit(r.url).path)) if r.status >= 400 else None)
        def record_console(message):
            if message.type == "error" and "Failed to load resource" not in message.text:
                errors.append(message.text[:420])
        page.on("console", record_console)
        parent = {"tileforge": "textures", "tilelab": "textures", "texturelab": "projection"}.get(editor, editor)
        nav = page.locator(f'#nav-daily [data-workbench="{parent}"]')
        expect(nav).to_have_count(1, timeout=15000)
        if not nav.is_visible():
            nav.evaluate("el => { const group = el.closest('details'); if (group) group.open = true; }")
        nav.click(timeout=6500)
        if parent != editor:
            expect(page.locator(f'#nav-daily [data-workbench="{editor}"]')).to_have_count(0)
            if editor in ("tileforge", "texturelab"):
                page.set_viewport_size({"width": 390, "height": 844})
            if parent == "textures":
                expect(page.locator('.tv-mode[data-mode="library"]')).to_be_visible(timeout=12000)
            mode = page.locator(f'.tv-mode[data-mode="shop:{editor}"]')
            expect(mode).to_be_visible(timeout=12000)
            mode.click()
            expect(mode).to_have_attribute("aria-pressed", "true", timeout=25000)
            expect(page.locator('#nav-daily .active[data-workbench]')).to_have_attribute("data-workbench", parent)
            expect(page.locator(".tv-shop-frame:visible")).to_have_count(1)
            nav.evaluate("el => el.click()")
            expect(mode).to_have_attribute("aria-pressed", "true", timeout=25000)
        frame = page.frame_locator(".tv-shop-frame:visible")
        page.set_default_timeout(12000)
        expect(frame.locator("body")).to_be_visible()
        expect(page.locator(".tv-shop-frame:visible")).to_have_attribute("data-project", project)
        try:
            if editor == "tileforge":
                expect(frame.locator("#status")).to_contain_text("Готово", timeout=25000)
                expect(frame.locator("#startup")).to_be_hidden()
                expect(frame.locator("#preview")).to_be_visible()
                expect(frame.locator("#preview")).not_to_have_css("background-image", "none")
                page.screenshot(path=evidence / "tileforge-first-390.jpg", quality=90)
            elif editor == "tilelab":
                expect(frame.locator("#save")).to_be_enabled(timeout=20000)
                canvas = frame.locator("#tileCanvas")
                canvas.scroll_into_view_if_needed()
                box = canvas.bounding_box()
                x, y = box["x"] + box["width"] / 3, box["y"] + box["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + 25, y + 20, steps=6)
                page.mouse.up()
                expect(frame.locator("#undo")).to_be_enabled()
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
                frame.locator("#undo").click()
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "false")
                frame.locator("#redo").click()
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
                with page.expect_download(timeout=20000) as downloaded:
                    frame.locator("#save").click()
                assert downloaded.value.path().read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "false")
            elif editor == "font-viewer":
                page.locator('.tv-mode[data-mode="objects"]').click()
                expect(frame.locator("#panelObjects")).to_be_visible()
            else:
                if editor == "texturelab":
                    expect(frame.locator("#viewport canvas")).to_be_attached(timeout=14000)
                else:
                    expect(frame.locator("#view")).to_be_visible()
                page.wait_for_timeout(1400)
                if editor == "texturelab":
                    expect(frame.locator("html")).to_have_attribute("data-unsaved", "false")
                    expect(frame.locator("#dropzone")).to_be_visible()
                    expect(frame.locator(".left-panel .section-head").first).not_to_be_visible()
                    page.screenshot(path=evidence / "texturelab-first-390.jpg", quality=90)
                frame.locator("#modelFile").set_input_files(model)
                if editor == "texturelab":
                    expect(frame.locator("#modelName")).to_contain_text("fox")
                    options = frame.locator(".editor-options > summary")
                    options.click()
                    frame.locator("#allMaskButton").click()
                    options.click()
                    with page.expect_download() as mask:
                        frame.locator("#saveUVMask").click()
                    assert int.from_bytes(mask.value.path().read_bytes()[16:20], "big") == 2048
                    options.click()
                    frame.locator("#captureSize").select_option("512")
                    atlas = frame.locator("#atlasSize")
                    page.once("dialog", lambda dialog: dialog.dismiss())
                    atlas.select_option("1024")
                    expect(atlas).to_have_value("2048")
                    page.once("dialog", lambda dialog: dialog.accept())
                    atlas.select_option("1024")
                    expect(atlas).to_have_value("1024")
                    expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
                    frame.locator("#editSource").select_option("uv")
                    # The mask must survive resizing, even though its history is cleared.
                    expect(frame.locator("#maskHistoryCounter")).to_contain_text("0")
                    page.screenshot(path=evidence / "texturelab-options-390.jpg", quality=90)
                    options.click()
                    frame.locator("#captureButton").click()
                    with page.expect_download() as source:
                        frame.locator("#downloadCapture").click()
                    pixels = source.value.path().read_bytes()
                    assert int.from_bytes(pixels[16:20], "big") == 512
                    frame.locator("#importResult").set_input_files(
                        {"name": "source.png", "mimeType": "image/png", "buffer": pixels})
                    expect(frame.locator("#bakeButton")).to_be_enabled()
                    frame.locator("#bakeButton").click()
                    expect(frame.locator("#bakeCount")).to_contain_text("1")
                    options.click()
                    frame.locator("#undoButton").click()
                    expect(frame.locator("#bakeCount")).to_contain_text("0")
                    options.click()
                    with page.expect_download(timeout=20000) as downloaded:
                        frame.locator("#exportButton").click()
                    assert downloaded.value.path().read_bytes()[:4] == b"glTF"
                    expect(frame.locator("#toasts .toast")).to_have_count(0, timeout=8000)
                    frame.locator("#maskHistoryOpen").click()
                    expect(frame.locator("#maskHistoryPanel")).to_be_visible()
                    help_dialog = frame.locator("#helpDialog")
                    help_dialog.evaluate("el => el.showModal()")
                    page.keyboard.press("Escape")
                    expect(help_dialog).to_be_hidden()
                    expect(frame.locator("#maskHistoryPanel")).to_be_visible()
                    page.keyboard.press("Escape")
                    expect(frame.locator("#maskHistoryPanel")).not_to_be_visible()
                else:
                    expect(frame.locator("#subjInfo")).to_contain_text("fox.glb", timeout=20000)
                    page.wait_for_timeout(900)
            for width in (1600, 1000, 820, 600, 390):
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_timeout(360)
                body = frame.locator("body")
                page.screenshot(path=evidence / f"{editor}-{width}.jpg", quality=88)
                assert body.evaluate("() => document.documentElement.scrollWidth <= innerWidth+1"), width
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), width
                if editor == "texturelab":
                    for element in (options, frame.locator("#dropzone"), frame.locator("#demoModel")):
                        x = element.bounding_box()
                        assert x["x"] >= 0 and x["x"] + x["width"] <= width + 1, (width, x)
                    panel = frame.locator(".editor-options__body")
                    if not panel.is_visible():
                        options.click()
                    assert panel.evaluate("""el => {
                        const rect = el.getBoundingClientRect();
                        return rect.left >= 0 && rect.right <= innerWidth+1 && el.scrollWidth <= el.clientWidth+1;
                    }"""), width
                    if width == 1600:
                        assert panel.bounding_box()["x"] > frame.locator("#viewport").bounding_box()["x"]
                    else:
                        options.click()
                if editor == "tileforge" and width == 1600:
                    preview = frame.locator("#preview").bounding_box()
                    assert preview["width"] > 350
                    assert frame.locator("#name").bounding_box()["x"] > preview["x"] + preview["width"] - 1
                    assert frame.locator("#tabs").bounding_box()["y"] >= preview["y"] + preview["height"] - 1
            if editor == "tileforge":
                frame.get_by_role("button", name="Параметры", exact=True).click()
                expect(frame.locator("#name")).to_be_visible()
                name = frame.locator("#name")
                expect(name).not_to_have_value("")
                page.screenshot(path=evidence / "tileforge-options-390.jpg", quality=90)
                original = name.input_value()
                name.fill("layout_mobile")
                name.blur()
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
                selected = frame.locator("#recipeSel").input_value()
                page.once("dialog", lambda dialog: dialog.dismiss())
                frame.locator("#recipeSel").select_option("new:grid")
                expect(frame.locator("#recipeSel")).to_have_value(selected)
                frame.locator("#undo").click()
                expect(name).to_have_value(original)
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "false")
                frame.locator("#redo").click()
                expect(name).to_have_value("layout_mobile")
                frame.locator("#save").click()
                expect(frame.locator("#recipeStatus")).to_contain_text("Сохранено")
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "false")
                frame.locator("#undo").click()
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
                frame.locator("#redo").click()
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "false")
                frame.get_by_role("button", name="Материал", exact=True).click()
                page.set_viewport_size({"width": 1600, "height": 900})
                page.wait_for_timeout(360)
                # not scroll_into_view_if_needed: it waits for two frames in a row, and without a video card one turn of the plate may take seconds
                frame.locator("#gl").evaluate("el => el.scrollIntoView({ block: 'center' })")
                expect(frame.locator("#gl")).to_be_in_viewport()
                page.wait_for_timeout(500)
                expect(frame.locator("#v3msg")).not_to_contain_text("недоступен")
                page.screenshot(path=evidence / "tileforge-3d.jpg", quality=88)
            assert not errors, errors
            assert not outside, outside
            assert not [item for item in failed if item[1].startswith("/api/editor/") or "/ui/" in item[1]], failed
            frame.locator("html").evaluate("el=>el.dataset.unsaved='true'")
            if parent != editor:
                back = "library" if parent == "textures" else "shop:projection"
                previous = page.locator(f'.tv-mode[data-mode="{back}"]')
                previous.click()
                expect(previous).to_have_attribute("aria-pressed", "true", timeout=25000)
                expect(page.locator('.tv-shop-frame[data-parked="1"]')).not_to_have_count(0)
                mode.click()
                expect(mode).to_have_attribute("aria-pressed", "true", timeout=25000)
                expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator('#nav-daily [data-workbench="review-board"]').evaluate("el=>el.click()")
            expect(frame.locator("html")).to_have_attribute("data-unsaved", "true")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator(".tv-close").click()
            expect(page.locator(".tv-shop-frame")).to_have_count(0)
        except Exception:
            print("errors", errors[:5], "failed routes", failed[:12], "outside", outside[:8])
            page.screenshot(path=evidence / f"{editor}-failure.jpg")
            raise


def test_first_preview_retry_and_missing_parent(browser, tmp_path):
    product, companion = tmp_path / "product", tmp_path / "companion"
    evidence = Path(os.environ.get("BB_PBR_EVIDENCE", tmp_path))
    evidence.mkdir(parents=True, exist_ok=True)
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion,
                                                {"sample.txt": b"test"}) as (page, project):
        page.set_default_timeout(12000)
        page.wait_for_function("() => window.BBTools?.shops().some(w => w.id === 'tileforge')")
        page.route("**/api/editor/tileforge/render**", lambda route: route.fulfill(
            status=503, json={"detail": "Временная ошибка расчёта"}), times=1)
        page.evaluate("project => BBTools.openById('tileforge', project)", project)
        frame = page.frame_locator(".tv-shop-frame:visible")
        expect(frame.locator("#startupStatus")).to_contain_text("Временная ошибка расчёта")
        expect(frame.locator("#workspace")).not_to_be_visible()
        page.screenshot(path=evidence / "tileforge-retry.jpg", quality=88)
        frame.locator("#startupRetry").click()
        expect(frame.locator("#status")).to_contain_text("Готово", timeout=25000)
        expect(frame.locator("#startup")).to_be_hidden()
        frame.locator("#bsize").select_option("512")
        frame.locator("#build").click()
        with page.expect_download(timeout=25000) as archive:
            frame.locator("#buildOut a").click(timeout=25000)
        with ZipFile(archive.value.path()) as files:
            assert len(files.namelist()) == 5
            assert all(name.endswith("_512.png") for name in files.namelist()), files.namelist()
            height = files.read(next(name for name in files.namelist() if "_DISP_" in name))
        page.locator('.tv-mode[data-mode="shop:textures"]').click()
        expect(page.locator('.tv-mode[data-mode="library"]')).to_be_visible()
        # The library announces the available modes before it finishes reading the project.
        expect(page.locator(".tv-bar .tv-state")).to_contain_text("текстур", timeout=25000)
        page.locator('.tv-mode[data-mode="shop:tilelab"]').click(timeout=25000)
        expect(frame.locator("#save")).to_be_enabled(timeout=20000)
        frame.locator("#imageFile").set_input_files(
            {"name": "height.png", "mimeType": "image/png", "buffer": height})
        expect(frame.locator("#fileName")).to_contain_text("height.png")
        expect(frame.locator("#fileInfo")).to_contain_text("512 × 512")
        page.locator('.tv-mode[data-mode="review"]').click()
        expect(page.locator('.tv-mode[data-mode="review"]')).to_have_attribute("aria-pressed", "true")
        expect(page.locator(".tv-shop-frame:visible")).to_have_count(1)
        expect(page.locator(".tv-shop-frame:visible")).to_have_attribute("src", re.compile(r"project=" + re.escape(project)))

        def without_parent(route):
            response = route.fetch()
            payload = response.json()
            payload["tools"] = [t for t in payload["tools"] if t["id"] != "textures"]
            route.fulfill(response=response, json=payload)

        page.route("**/api/workbench/tools", without_parent)
        page.evaluate("() => BBTools.refresh()")
        for child in ("tilelab", "tileforge"):
            expect(page.locator(f'#nav-daily [data-workbench="{child}"]')).to_have_count(1)
