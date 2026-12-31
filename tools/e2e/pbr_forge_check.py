"""Exercise the actual Studio page, a local GLB, UV inspection and a round trip through export."""
import io
import re
import os
from pathlib import Path
import zipfile

from playwright.sync_api import expect
from textures_check import browser, Stand
from studio_nav import open_project
from studio_stand import owner_page, running


def test_paint_model(browser, tmp_path):
    source = os.environ.get("BB_PBR_MODEL")
    if source and source.endswith(".zip"):
        with zipfile.ZipFile(source) as archive:
            model = archive.read(next(n for n in archive.namelist() if n.startswith("test/") and n.endswith(".glb")))
    else:
        model = (Path(source) if source else Path(__file__).resolve().parents[2] /
                 "src/buildbible/extensions/motion_studio/ui/figures/fox.glb").read_bytes()
    product, companion = tmp_path / "product", tmp_path / "companion"
    evidence = Path(os.environ.get("BB_PBR_EVIDENCE", tmp_path))
    evidence.mkdir(exist_ok=True, parents=True)
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion, {"art/test.glb": model}) as (page, project):
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: print(m.text[:400]) if m.type == "error" else None)
        page.on("response", lambda r: print(r.status, r.url) if r.status >= 400 else None)
        page.set_default_timeout(30000)
        open_project(page, project)
        stand = Stand(studio[1], page, product, companion, project)
        page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'textures')")
        page.evaluate("""p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'textures'),
                       {project: p, open: 'product:art/test.glb'})""", project)
        expect(page.locator('.tv-mode[data-mode="forge"]')).to_have_attribute("aria-pressed", "true", timeout=15000)
        ui = stand.frame.frame_locator('iframe[title="UV и PBR"]')
        item = ui.get_by_test_id
        try:

            expect(item("loaded-model-summary")).to_be_visible(timeout=45000)
            page.wait_for_timeout(1200)
            page.screenshot(path=evidence / "model.png")
            item("btn-run-anomaly-scan").click()
            expect(item("surface-anomaly-report")).to_be_visible(timeout=45000)
            page.screenshot(path=evidence / "scan.png")
            stand.mode("library")
            stand.mode("forge")
            expect(item("loaded-model-summary")).to_be_visible()
            item("stage-tab-propbr").click()
            item("btn-mode-generate").click()
            item("btn-run-propbr-bake").click()
            item("cancel-bake").click()
            expect(item("cancel-bake")).to_have_count(0)
            item("btn-run-propbr-bake").click()
            expect(item("propbr-bake-report")).to_be_visible(timeout=90000)
            page.wait_for_timeout(800)
            page.screenshot(path=evidence / "bake.png")
            item("stage-tab-layers").click()
            item("btn-add-paint-layer").click()
            item("tool-brush").click()
            item("btn-toggle-uv2d").click()
            canvas = item("uv-inspector-2d").locator("canvas")
            canvas.click(position={"x": 152, "y": 152})
            expect(item("btn-undo")).to_have_attribute("title", re.compile("Brush Stroke"))
            item("btn-undo").click()
            expect(item("btn-redo")).to_be_enabled()
            item("btn-redo").click()
            page.screenshot(path=evidence / "paint.png")
            item("btn-toggle-uv2d").click()
            item("stage-tab-export").click()
            with page.expect_download(timeout=60000) as archive:
                item("btn-export-zip").click()
            with zipfile.ZipFile(io.BytesIO(archive.value.path().read_bytes())) as maps:
                print("maps", maps.namelist())
                assert maps.testzip() is None and len(maps.namelist()) >= 2
            with page.expect_download(timeout=60000) as saved:
                item("btn-export-glb").click()
            result = tmp_path / "result.glb"
            saved.value.save_as(result)
            assert result.read_bytes()[:4] == b"glTF"
            item("stage-tab-uv").click()
            ui.locator('input[type=file][accept*=".glb"]').first.set_input_files(result)
            expect(item("loaded-model-summary")).to_contain_text("result", timeout=45000)
            page.wait_for_timeout(1000)
            page.screenshot(path=evidence / "roundtrip.png")
            assert (product / "art/test.glb").read_bytes() == model
            assert not errors, errors
        finally:
            print(errors)
            page.screenshot(path=evidence / "last.png")
