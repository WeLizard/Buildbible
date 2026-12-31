"""Pass the actual PNG height back and forth through Studio's texture modes."""
from base64 import b64decode
from io import BytesIO
import os
from pathlib import Path
import re

from PIL import Image
from playwright.sync_api import expect

from studio_stand import owner_page, running
from textures_check import browser


def _pixels(data):
    assert data[24] == 16
    with Image.open(BytesIO(data)) as image:
        assert image.size == (256, 256)
        return image.tobytes()


def _preview_height(frame):
    height = frame.locator('[data-map="HEIGHT"]')
    height.click()
    preview = frame.locator("#preview")
    expect(preview).to_have_css("background-image", re.compile(r'^url\("blob:'))
    png = preview.evaluate("""async el => {
        const url = getComputedStyle(el).backgroundImage.slice(5, -2);
        const blob = await (await fetch(url)).blob();
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result.split(',')[1]);
            reader.onerror = reject;
            reader.readAsDataURL(blob);
        });
    }""")
    return _pixels(b64decode(png))


def test_height_between_texture_modes(browser, tmp_path):
    companion = tmp_path / "companion"
    evidence = Path(os.environ.get("BB_MODE_EVIDENCE", tmp_path))
    evidence.mkdir(parents=True, exist_ok=True)
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", companion,
                                                {"materials/readme.txt": b"Texture transfer"}) as (page, project):
        page.set_default_timeout(25000)
        outside = []
        dialogs = []

        def intercept(route):
            if route.request.url.startswith((studio[1] + "/", "blob:" + studio[1] + "/")):
                route.continue_()
            else:
                outside.append(route.request.url)
                route.abort()

        def record_dialog(dialog):
            dialogs.append(dialog.message)
            dialog.dismiss()

        page.route("**/*", intercept)
        page.on("dialog", record_dialog)
        nav = page.locator('#nav-daily [data-workbench="textures"]')
        expect(nav).to_have_count(1)
        if not nav.is_visible():
            nav.evaluate("el => { const group = el.closest('details'); if (group) group.open = true; }")
        nav.click()
        frame = page.frame_locator(".tv-shop-frame:visible")

        def mode(editor, ready):
            button = page.locator(f'.tv-mode[data-mode="shop:{editor}"]')
            button.click()
            expect(button).to_have_attribute("aria-pressed", "true", timeout=25000)
            expect(page.locator(".tv-shop-frame:visible")).to_have_attribute("data-project", project)
            expect(frame.locator(ready)).to_be_visible(timeout=25000)

        mode("tileforge", "#preview")
        expect(frame.locator("#status")).to_have_text("Готово", timeout=25000)
        frame.locator("#v3auto").uncheck()
        frame.locator("#psize").select_option("256")
        name = frame.locator("#name")
        with page.expect_response(
            lambda response: "/api/editor/tileforge/render" in response.url
            and response.request.post_data_json.get("recipe", {}).get("name") == "height_roundtrip"
            and response.request.post_data_json.get("height_bits") == 16,
            timeout=25000,
        ) as rendered:
            name.fill("height_roundtrip")
            name.blur()
            mode("tilelab", "#tileCanvas")
        assert rendered.value.ok, rendered.value.text()
        initial = _pixels(b64decode(rendered.value.json()["maps"]["HEIGHT"].split(",", 1)[1]))
        expect(frame.locator("#fileName")).to_have_text("height.png")
        expect(frame.locator("#fileInfo")).to_contain_text("256 × 256 · 16-bit")

        canvas = frame.locator("#tileCanvas")
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        assert box
        x, y = box["x"] + box["width"] / 3, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 35, y + 22, steps=6)
        page.mouse.up()
        mode("tileforge", "#preview")
        expect(name).to_have_value("height_roundtrip")
        assert _preview_height(frame) != initial
        page.screenshot(path=evidence / "height-returned-to-layout.png")

        mode("tilelab", "#tileCanvas")
        expect(frame.locator("#undo")).to_be_enabled()
        page.screenshot(path=evidence / "height-brush-with-undo.png")
        frame.locator("#undo").click()
        mode("tileforge", "#preview")
        assert _preview_height(frame) == initial
        assert not dialogs, dialogs
        assert not outside, outside
        assert not (companion / "tileforge").exists()


def test_model_and_material_round_trip(browser, tmp_path):
    """Use a skinned model with three animations and a real editor canvas. No export or second upload."""
    from textures_check import _files
    model = Path(__file__).resolve().parents[2] / "src/buildbible/extensions/motion_studio/ui/figures/fox.glb"
    evidence = Path(os.environ.get("BB_PBR_EVIDENCE", tmp_path))
    evidence.mkdir(parents=True, exist_ok=True)
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", tmp_path / "companion",
                                                {**_files(), "art/fox.glb": model.read_bytes()}) as (page, project):
        page.set_default_timeout(22000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def reject(dialog):
            errors.append(dialog.message)
            print(dialog.message)
            dialog.dismiss()

        page.on("dialog", reject)
        frame = page.frame_locator(".tv-shop-frame:visible")
        page.set_viewport_size({"width": 1600, "height": 950})

        def nav(tool):
            page.locator(f'#nav-daily [data-workbench="{tool}"]').evaluate("el => el.click()")

        def mode(name):
            button = page.locator(f'.tv-mode[data-mode="{name}"]')
            button.click()
            expect(button).to_have_attribute("aria-pressed", "true", timeout=25000)
            expect(page.locator(".tv-shop-frame:visible")).to_have_count(1)
            assert not errors

        def picture(name):
            page.wait_for_timeout(650)
            page.screenshot(path=evidence / (name + ".jpg"), quality=88)
            if name in {"fox-uv", "fox-material", "fox-tile", "texture-library", "brick-height"}:
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(350)
                page.screenshot(path=evidence / (name + "-390.jpg"), quality=88)
                page.set_viewport_size({"width": 1600, "height": 950})

        def packet():
            return page.locator(".tv-shop-frame:visible").evaluate("""async el => {
              const data = await el.contentWindow.BBModeExchange.capture('', '', window.__received);
              window.__received = data;
              const bytes = await data.model.arrayBuffer();
              const model = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 20, new DataView(bytes).getUint32(12,true))));
              return [data.model.name, bytes.byteLength, model.skins.length, model.animations.length, Object.keys(data.maps || {})];
            }""")

        nav("projection")
        mode("shop:texturelab")
        frame.locator("#modelFile").set_input_files(model)
        expect(frame.locator("#modelName")).to_contain_text("fox")
        page.evaluate("() => BBTools.refresh()")
        mode("shop:projection")
        expect(frame.locator("#subjInfo")).to_contain_text("fox.glb")
        picture("fox-projection")
        info = packet()
        assert info[:4] == ["fox.glb", model.stat().st_size, 1, 3], info
        assert "basecolor" in info[4]
        # Unsupported geometry must not remove the recipient's current surface.
        assert page.locator(".tv-shop-frame:visible").evaluate("""async el => {
            const api = el.contentWindow.BBModeExchange;
            try {
                await api.receive({model: new File(['v 1 1 1'], 'unsupported.obj')});
                return false;
            } catch {
                return (await api.capture()).model === window.__received.model;
            }
        }""")
        mode("shop:texturelab")
        expect(frame.locator("#modelName")).to_contain_text("fox")
        picture("fox-brush")
        # A failed receiver cannot erase the selected model, even after a catalogue refresh.
        page.locator('.tv-shop-frame[data-parked="1"]').evaluate("""el => {
            const api = el.contentWindow.BBModeExchange;
            const receive = api.receive;
            api.receive = () => { api.receive = receive; throw Error('test refusal'); };
        }""")
        with page.expect_event("dialog"):
            page.locator('.tv-mode[data-mode="shop:projection"]').click()
        assert "test refusal" in errors.pop()
        expect(frame.locator("#modelName")).to_contain_text("fox")
        mode("shop:projection")
        mode("shop:texturelab")
        nav("textures")
        try:
            expect(page.locator('.tv-mode[data-mode="forge"]')).to_have_attribute("aria-pressed", "true", timeout=60000)
        except AssertionError:
            print("Transfer", page.locator(".tv-mode").all_text_contents(), errors,
                  page.locator(".tv-shop-frame").evaluate_all('''frames => frames.map(f => [f.title, f.hidden, f.inert,
                    f.contentDocument.readyState, Boolean(f.contentWindow.BBModeExchange)])'''))
            picture("transfer-failed")
            raise
        expect(frame.frame_locator('iframe').locator('canvas').first).to_be_attached()
        picture("fox-uv")
        assert packet()[:4] == info[:4]
        mode("material")
        expect(frame.locator('.tx-slot[data-role="basecolor"]')).to_contain_text("Своя")
        picture("fox-material")
        mode("editor")
        expect(frame.locator(".tx-tile canvas")).to_be_visible()
        picture("fox-tile")
        mode("library")
        frame.locator(".tx-card").filter(has_text="brick_wall").first.click()
        picture("texture-library")
        mode("material")
        expect(frame.locator(".tx-slot")).to_have_count(7)
        slider = frame.get_by_role("slider", name="Шероховатость", exact=True)
        slider.press("ArrowRight")
        amount = slider.input_value()
        mode("library")
        mode("material")
        expect(slider).to_have_value(amount)
        picture("brick-material")
        mode("shop:tilelab")
        expect(frame.locator("#fileName")).to_contain_text("height.png")
        picture("brick-height")
        mode("material")
        nav("projection")
        expect(frame.locator("#subjInfo")).to_contain_text("fox.glb", timeout=25000)
        picture("fox-returned")
        assert not errors
