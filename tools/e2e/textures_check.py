"""«Текстуры» (V-170) in real Chromium over a real Studio with a throwaway project: a texture is found, signed, cut into a tile,
turned into a material and saved again as the next version, and the project's own files stay as they were.

    python -m pytest tools/e2e/textures_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from buildbible.onboarding.route import set_route
from studio_nav import open_project
from studio_stand import SIZES, edge_flaws, owner_page, running

ROOTS = "art/textures"


def _png(array, mode=None):
    out = io.BytesIO()
    Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), mode).save(out, format="PNG")
    return out.getvalue()


def _bricks(bw=48, bh=32, across=8, down=8, more=0):
    """Dark bricks in light mortar; ``more`` — that many pixels past the last whole repeat, so the picture does not repeat by itself."""
    h, w = bh * down + more, bw * across + more
    y, x = np.mgrid[0:h, 0:w]
    light = np.where((y % bh < 3) | ((x + bw // 2 * (y // bh % 2)) % bw < 3), 205.0, 95.0) + np.random.default_rng(5).normal(0, 6, (h, w))
    return np.stack([light, light * .6, light * .5], -1)


def _grey(value, size=(64, 64)):
    return np.full((*size, 3), value, np.uint8)


def _files():
    sticker = np.zeros((120, 160, 4))
    sticker[20:100, 30:130] = [240, 120, 160, 255]
    slope = np.tile(np.linspace(60, 200, 400), (300, 1))
    return {
        "AGENTS.md": b"Rules.\n",
        f"{ROOTS}/brick_wall.png": _png(_bricks(more=21)),
        f"{ROOTS}/oak_floor.png": _png(np.stack([slope, slope * .7, slope * .5], -1)),
        f"{ROOTS}/IMG_0001.png": _png(_grey(140)), f"{ROOTS}/IMG_0002.png": _png(_grey(90)),
        f"{ROOTS}/stone/stone_slab_basecolor.png": _png(_grey(120)), f"{ROOTS}/stone/stone_slab_normal.png": _png(_grey(128) * [1, 1, 2] - [0, 0, 1]),
        f"{ROOTS}/stone/stone_slab_roughness.png": _png(_grey(77)), f"{ROOTS}/decals/sticker_star.png": _png(sticker, "RGBA"),
    }


class Stand:
    """The tool in the owner's Studio, the project behind it and what was written for it."""

    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.cards, self.side = self.frame.locator(".tx-card"), self.frame.locator(".tx-side")

    def open(self, mode="library"):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'textures')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'textures'), { project: p })", self.project)
        expect(self.page.locator(".tv-modes")).to_be_visible()
        if mode:
            self.mode(mode)

    def reload(self):
        self.page.reload()
        self.open(None)

    def refresh(self, by_itself=False):
        """The button «Обновить» over the tool, or the same reading while his hands stay in the tool (``by_itself``); the page has
        asked for its data again when this returns."""
        with self.page.expect_response(lambda r: "/jobs?limit" in r.url):
            if by_itself:
                self.page.evaluate("() => document.querySelector('.tv-shop-frame').contentWindow.postMessage({ type: 'bb-tool-refresh' }, location.origin)")
            else:
                self.page.locator('[data-act="refresh"]').first.click()
        self.page.wait_for_timeout(700)

    def mode(self, name):
        self.page.locator(f'.tv-mode[data-mode="{name}"]').click()
        expect(self.page.locator(f'.tv-mode[data-mode="{name}"]')).to_have_attribute("aria-pressed", "true")

    def card(self, name):
        return self.cards.filter(has=self.frame.get_by_text(name, exact=True))

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def kept(self):
        """What the tool has written down."""
        file = self.companion / "textures/library.json"
        return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}

    def api(self, path, **more):
        return self.page.context.request.get(f"{self.base}/api/connected/{self.project}{path}", **more).json()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        yield opened
        opened.close()


@pytest.fixture
def stand(browser, tmp_path):
    product, files = tmp_path / "product", _files()
    with running(tmp_path) as studio, owner_page(browser, studio, product, tmp_path / "companion", files) as (page, project):
        open_project(page, project)
        made = Stand(studio[1], page, product, tmp_path / "companion", project)
        made.open()
        expect(made.cards).to_have_count(6)
        yield made
    assert {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()} == files, "the project was written into"


def test_the_library_sorts_itself_and_finds_by_every_filter(stand):
    frame, side = stand.frame, stand.side
    names = stand.cards.locator("b").all_inner_texts()
    assert names[-1] == "sticker_star" and set(names[3:5]) == {"IMG_0001", "IMG_0002"}, names  # what covers a surface, then the unsorted, then stickers
    expect(side.locator("h2")).to_contain_text(names[0])
    expect(side.locator("canvas")).to_be_visible()
    frame.get_by_role("checkbox", name="Пол").check()
    expect(stand.cards).to_have_count(1)
    frame.get_by_role("button", name="Сбросить").click()
    frame.get_by_role("checkbox", name="Есть карта рельефа").check()
    expect(stand.card("stone_slab_basecolor")).to_be_visible()
    expect(stand.cards).to_have_count(1)
    frame.get_by_role("button", name="Сбросить").click()
    frame.get_by_role("combobox", name="Папка").select_option(label=f"{ROOTS}/decals")
    expect(stand.cards).to_have_count(1)
    frame.get_by_role("button", name="Сбросить").click()
    frame.get_by_role("searchbox", name="Найти текстуру").fill("нет такой")
    expect(frame.get_by_text("Под эти фильтры ничего не подходит.")).to_be_visible()
    frame.get_by_role("searchbox", name="Найти текстуру").fill("")
    expect(stand.cards).to_have_count(6)


def test_a_signature_is_kept_and_leads_to_the_next_unsorted_one(stand):
    frame, side = stand.frame, stand.side
    stand.card("IMG_0001").click()
    side.get_by_role("group", name="Куда кладут").get_by_role("button", name="Стены").click()
    side.get_by_role("combobox", name="Материал").select_option(label="Штукатурка")
    width = side.get_by_label("Ширина одного повтора в метрах")
    width.fill("200")
    side.get_by_role("button", name="Сохранить и к следующей").click()
    expect(side.get_by_role("alert")).to_contain_text("от 0,01 до 100")
    assert not stand.kept().get("entries")
    width.fill("1,25")
    side.get_by_role("group", name="Кладётся без шва").get_by_role("button", name="Да").click()
    side.get_by_role("button", name="Сохранить и к следующей").click()
    expect(side.locator("h2")).to_contain_text("IMG_0002")
    signed = stand.kept()["entries"][f"{ROOTS}/IMG_0001.png"]
    assert signed["surfaces"] == ["wall"] and signed["material"] == "plaster" and signed["tile_size_m"] == 1.25 and signed["seamless"] is True
    expect(stand.card("IMG_0001")).to_contain_text("бесшовная")
    expect(stand.card("IMG_0001")).to_contain_text("повтор 1,25 × 1,25 м")
    frame.get_by_role("checkbox", name="Не разобраны").check()
    expect(stand.cards).to_have_count(1)


def _drag(page, spot, start, *way):
    box = spot.bounding_box()
    at = lambda x, y: (box["x"] + box["width"] * x, box["y"] + box["height"] * y)  # noqa: E731
    page.mouse.move(*at(*start))
    page.mouse.down()
    for point in way:
        page.mouse.move(*at(*point), steps=5)
    page.mouse.up()


def test_a_tile_is_cut_saved_and_made_again(stand):
    page, frame = stand.page, stand.frame
    stand.card("brick_wall").click()
    stand.side.get_by_role("button", name="Открыть в редакторе").click()
    expect(page.locator('.tv-mode[data-mode="editor"]')).to_have_attribute("aria-pressed", "true")
    expect(frame.locator(".tx-caption").first).to_contain_text("405 × 277")
    # A frame of the whole picture is drawn anew inside it; one step back brings the whole of it again.
    frame.get_by_text("Рамка и поворот").click()
    left, wide = frame.get_by_label("Слева", exact=True), frame.get_by_label("Ширина рамки", exact=True)
    expect(wide).to_have_value("405")
    _drag(page, frame.locator(".tx-crop-page"), (.25, .25), (.5, .5), (.75, .75))
    expect(wide).not_to_have_value("405")
    assert 90 <= int(left.input_value()) <= 112 and 190 <= int(wide.input_value()) <= 215, (left.input_value(), wide.input_value())
    stand.button("Отменить").click()
    expect(wide).to_have_value("405")
    # The repeat of the bricks is found: whole bricks are in the frame.
    stand.button("Подобрать повтор").click()
    expect(wide).not_to_have_value("405")
    assert int(wide.input_value()) % 48 == 0 and int(frame.get_by_label("Высота рамки", exact=True).input_value()) % 64 == 0
    expect(frame.locator(".tx-verdict")).to_contain_text("Шов не виден")
    frame.get_by_label("Ширина, точек").fill("384")
    frame.get_by_label("Ширина, точек").press("Enter")
    size = (384, int(frame.get_by_label("Высота, точек").input_value()))
    # His settings are remembered under a name and put on another picture.
    stand.button("Запомнить нынешние").click()
    frame.get_by_label("Название набора").fill("кирпич 384")
    stand.button("Запомнить").click()
    expect(frame.get_by_role("combobox", name="Набор настроек")).to_have_value("own:кирпич 384")
    name = frame.get_by_label("Название плитки")
    expect(name).to_have_value("brick_wall")
    name.fill("Кирпич ровный")
    stand.button("Сохранить в библиотеку").click()
    expect(frame.locator(".k-held")).to_contain_text("В библиотеке: Кирпич ровный, версия 1", timeout=30000)
    assert len(stand.kept()["own"]) == 1
    # A filter that hides the new tile does not hide what he asks to see.
    stand.mode("library")
    frame.get_by_role("checkbox", name="Пол").check()
    expect(stand.cards).to_have_count(1)
    stand.mode("editor")
    frame.get_by_role("button", name="Показать", exact=True).click()
    expect(stand.card("Кирпич ровный")).to_be_visible()
    expect(stand.card("Кирпич ровный")).to_have_attribute("aria-pressed", "true")
    stand.mode("editor")
    # He signs the tile; the next version leaves his words alone. One step back after a save still belongs to the saved tile.
    stand.mode("library")
    stand.side.get_by_text("Изменить подпись").click()
    stand.side.get_by_label("Поверхность словами").fill("крыльцо")
    stand.side.get_by_label("Ширина одного повтора в метрах").fill("2")
    stand.side.get_by_role("button", name="Сохранить подпись").click()
    expect(stand.card("Кирпич ровный")).to_contain_text("повтор 2 ×")
    stand.mode("editor")
    frame.get_by_role("checkbox", name="Левый с правым").check()
    stand.button("Отменить").click()
    expect(stand.button("Сохранить новую версию")).to_be_enabled()
    # The next version of the same tile, a little darker.
    frame.get_by_text("Цвет", exact=True).click()
    dark = frame.get_by_label("Яркость")
    dark.focus()
    for _ in range(3):
        dark.press("ArrowLeft")
    stand.button("Сохранить новую версию").click()
    expect(frame.locator(".k-held")).to_contain_text("версия 2", timeout=30000)
    assert len(stand.kept()["own"]) == 1, "a version is not another tile"
    signed = next(iter(stand.kept()["entries"].values()))
    assert signed["applies_to"] == "крыльцо" and signed["tile_size_m"] == 2, signed
    stand.button("Отменить").click()
    stand.button("Сохранить новую версию").click()
    expect(frame.locator(".k-held")).to_contain_text("версия 3", timeout=30000)
    # The page is opened anew: the same picture, frame and settings stand on the table.
    stand.reload()
    expect(frame.get_by_label("Ширина, точек")).to_have_value("384")
    expect(frame.get_by_label("Название плитки")).to_have_value("Кирпич ровный")
    expect(frame.get_by_label("Название плитки")).to_be_disabled()
    # The first version opens with what it was made of.
    stand.mode("library")
    stand.card("Кирпич ровный").click()
    expect(stand.side.locator(".tx-versions .k-row")).to_have_count(3)
    expect(stand.card("Кирпич ровный")).to_contain_text("бесшовная")
    stand.side.get_by_role("button", name="Версия 1").click()
    expect(frame.locator(".tx-caption").first).to_contain_text("brick_wall")
    expect(frame.locator(".tx-caption").first).to_contain_text("405 × 277")
    expect(frame.get_by_label("Высота, точек")).to_have_value(str(size[1]))
    bright = frame.locator("details", has_text="Цвет").get_by_label("Яркость")
    if not bright.is_visible():
        frame.get_by_text("Цвет", exact=True).click()
    expect(bright).to_have_value("100")


def test_a_material_is_counted_with_maps_of_ones_own_and_kept_by_versions(stand, tmp_path):
    page, frame = stand.page, stand.frame
    stand.card("brick_wall").click()
    stand.side.get_by_role("button", name="Собрать комплект материала").click()
    slot = lambda role: frame.locator(f'.tx-slot[data-role="{role}"]')  # noqa: E731
    expect(frame.locator(".tx-slot")).to_have_count(7)
    for role in ("normal", "roughness", "ao", "metallic", "height"):
        expect(slot(role).locator("canvas")).to_be_visible()
        expect(slot(role)).to_contain_text("Из цвета")
    expect(slot("emissive").locator("canvas")).to_be_hidden()
    expect(frame.get_by_role("checkbox", name="Тёмное выше светлого")).to_be_checked()  # light mortar lies in the joints
    expect(frame.locator(".tx-angle")).to_contain_text("Свет:")
    # A map of his own is put instead of the counted one, and its slider leaves.
    expect(frame.get_by_role("slider", name="Шероховатость", exact=True)).to_be_visible()
    slot("roughness").get_by_role("button", name="Поставить свою", exact=True).click()
    frame.locator("dialog[open] input[type=file]").set_input_files({"name": "my_roughness.png", "mimeType": "image/png", "buffer": _png(_grey(51, (277, 405)))})
    expect(slot("roughness")).to_contain_text("Своя")
    expect(frame.get_by_role("slider", name="Шероховатость", exact=True)).to_have_count(0)
    slot("emissive").get_by_role("button", name="Сделать из цвета").click()
    expect(slot("emissive").locator("canvas")).to_be_visible()
    frame.get_by_label("Ширина одного повтора в метрах").fill("1,5")
    frame.get_by_label("Ширина одного повтора в метрах").press("Enter")
    for shape in ("Шар", "Куб", "Комната"):
        frame.get_by_role("group", name="На чём показать").get_by_role("button", name=shape).click()
    stand.button("Собрать комплект материала").click()
    expect(frame.locator(".tx-told")).to_contain_text("В библиотеке: brick_wall, версия 1", timeout=60000)
    folder = next(p for p in (stand.companion / "textures/materials").iterdir())
    told = json.loads((folder / "v1/material.json").read_text(encoding="utf-8"))
    assert told["size_m"][0] == 1.5 and told["resolution"] == [405, 277] and told["recipe"]["given"] == ["roughness"], told
    assert told["recipe"]["values"]["high"] == "dark" and told["maps"]["emissive"]
    assert (np.asarray(Image.open(folder / "v1/roughness.png").convert("L")) == 51).all(), "a map of his own is not to change"
    # The library is read anew: the window under the lamp stays where he works.
    stand.refresh()
    expect(frame.locator(".tx-view canvas").last).to_be_visible()
    # Another version, then the first one again from the bar below.
    relief = frame.get_by_role("slider", name="Сила рельефа")
    relief.focus()
    for _ in range(4):
        relief.press("ArrowRight")
    stand.button("Собрать новую версию").click()
    expect(frame.locator(".tx-told")).to_contain_text("версия 2", timeout=60000)
    assert json.loads((folder / "v2/material.json").read_text(encoding="utf-8"))["recipe"]["values"]["relief"] == 120
    with page.expect_download() as got:
        frame.get_by_role("button", name="Скачать архивом").click()
    archive = tmp_path / "set.zip"
    got.value.save_as(archive)
    with zipfile.ZipFile(archive) as z:
        roles = ("basecolor", "normal", "roughness", "ao", "metallic", "height", "emissive", "orm")
        assert z.testzip() is None and set(z.namelist()) == {"material.json", *(f"brick_wall_{role}.png" for role in roles)}
        assert set(json.loads(z.read("material.json"))["maps"].values()) == set(z.namelist()) - {"material.json"}, "the description names the files beside it"
    frame.get_by_role("combobox", name="Версия").select_option(label="Версия 1")
    expect(relief).to_have_value("100")
    expect(slot("roughness")).to_contain_text("Своя")
    # In the library it is one entry with all its maps; it can be taken away.
    stand.mode("library")
    frame.get_by_role("checkbox", name="Сделаны здесь").check()
    expect(stand.cards).to_have_count(1)
    stand.cards.first.click()
    expect(stand.side.locator(".tx-maps a")).to_have_count(7)
    expect(stand.side).to_contain_text("Повтор 1,5 × 1,03 м")
    stand.side.get_by_role("button", name="Убрать из библиотеки").click()
    stand.button("Убрать").click()
    expect(stand.cards).to_have_count(0)
    assert (folder / "v2/normal.png").is_file(), "files are not deleted"


def test_pictures_come_from_the_computer_and_folders_are_chosen(stand):
    frame = stand.frame
    frame.get_by_role("checkbox", name="Пол").check()
    frame.get_by_label("Картинки с компьютера").set_input_files([{"name": "мятные обои.png", "mimeType": "image/png", "buffer": _png(_grey(200))}, {"name": "ковёр.png", "mimeType": "image/png", "buffer": _png(_grey(60))}])
    expect(stand.card("мятные обои")).to_have_attribute("aria-pressed", "true")
    expect(stand.cards).to_have_count(8)  # the filter that would hide them is off
    expect(frame.get_by_role("checkbox", name="Пол")).not_to_be_checked()
    expect(stand.card("мятные обои")).to_contain_text("Обои")
    # Two pictures are dropped on the box itself, and a third while they are still on their way.
    page_frame = next(f for f in stand.page.frames if "/textures/" in f.url)
    page_frame.evaluate("""async pictures => {
      const drop = names => { const data = new DataTransfer(); for (const n of names) data.items.add(new File([Uint8Array.from(pictures[n])], n, { type: 'image/png' }));
        document.querySelector('.tx-drop').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: data })); };
      drop(['лён.png', 'войлок.png']); drop(['бархат.png']);
    }""", {"лён.png": list(_png(_grey(90))), "войлок.png": list(_png(_grey(120))), "бархат.png": list(_png(_grey(150)))})
    for name in ("лён", "войлок", "бархат"):
        expect(stand.card(name)).to_be_visible(timeout=20000)
    expect(stand.cards).to_have_count(11)
    frame.get_by_role("button", name="Какие папки читать…").click()
    box = frame.get_by_label("Папки с текстурами, по одной в строке")
    expect(box).to_have_value(ROOTS)
    box.fill("no/such")
    stand.button("Сохранить").click()
    expect(frame.locator("dialog[open]").get_by_role("alert")).not_to_be_empty()
    box.fill(f"{ROOTS}/stone")
    stand.button("Сохранить").click()
    expect(stand.cards).to_have_count(6)


def test_a_half_written_signature_survives_a_new_reading(stand):
    stand.card("IMG_0001").click()
    words = stand.side.get_by_label("Поверхность словами")
    words.fill("стена прих")
    stand.side.get_by_role("group", name="Куда кладут").get_by_role("button", name="Стены").click()
    words.click()
    words.press("End")
    stand.refresh(by_itself=True)
    stand.page.keyboard.type("ожей")  # he goes on where he was
    expect(words).to_have_value("стена прихожей")
    stand.card("IMG_0002").click()
    expect(words).to_have_value("")
    stand.refresh()
    stand.card("IMG_0001").click()
    expect(words).to_have_value("стена прихожей")
    stand.side.get_by_role("button", name="Сохранить подпись").click()
    expect(stand.card("IMG_0001")).to_contain_text("Стены")
    assert stand.kept()["entries"][f"{ROOTS}/IMG_0001.png"]["applies_to"] == "стена прихожей"


def test_the_library_of_the_last_time_stands_while_the_folders_are_read(stand):
    fresh = stand.product / ROOTS / "fresh_stone_wall.png"
    held, asks = [], "**/api/workbench/tools/textures/action"
    asked = lambda r: (r.post_data_json or {}).get("action") == "library" and bool(r.post_data_json.get("have"))
    try:
        fresh.write_bytes(_png(_grey(100)))
        stand.page.route(asks, lambda r: held.append(r) if asked(r.request) else r.continue_())
        stand.reload()
        expect(stand.cards).to_have_count(6)
        stand.card("IMG_0001").click()
        words = stand.side.get_by_label("Поверхность словами")
        words.fill("стена прих")  # he works with what stands
        assert held, "the folders are being read"
        for route in held:
            route.continue_()
        stand.page.unroute(asks)
        expect(stand.cards).to_have_count(7)
        stand.page.keyboard.type("ожей")
        expect(words).to_have_value("стена прихожей")
        # A page opened for a file finds it, though the library of the last time knows nothing of it.
        fresh.rename(fresh.with_name("later_stone_wall.png"))
        stand.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'textures'), { project: p, open: 'product:%s/later_stone_wall.png' })" % ROOTS, stand.project)
        expect(stand.side.locator("h2")).to_contain_text("later_stone_wall")
        expect(stand.cards).to_have_count(7)
    finally:
        for left in (fresh, fresh.with_name("later_stone_wall.png")):
            left.unlink(missing_ok=True)


def test_work_that_nobody_kept_waits_in_the_library(stand):
    page, frame = stand.page, stand.frame
    post = lambda path, data: page.context.request.post(f"{stand.base}/api/connected/{stand.project}{path}", data=data, headers={"Origin": stand.base, "X-BuildBible-Request": "1"})  # noqa: E731
    asset = post("/assets", {"asset": "brick", "source": "product", "path": f"{ROOTS}/brick_wall.png", "reuse": True}).json()
    ref = f"{asset['asset']}@{asset['sha']}"
    job = post("/jobs", {"operation": "texture-tile", "inputs": {"image": ref}, "params": {"width": 256, "height": 256}, "key": "unkept-tile-1"}).json()
    for _ in range(100):
        if stand.api(f"/jobs/{job['id']}")["status"] == "preview":
            break
        page.wait_for_timeout(200)
    stand.reload()
    waiting = frame.locator(".tx-unkept .k-mini")
    expect(waiting).to_have_count(1)
    waiting.click()
    window = frame.locator("dialog[open]")
    window.get_by_label("Название").fill("Кирпич от агента")
    window.get_by_role("button", name="Оставить в библиотеке").click()
    expect(stand.card("Кирпич от агента")).to_have_attribute("aria-pressed", "true")
    expect(frame.locator(".tx-unkept")).to_have_count(0)


def test_a_whole_material_goes_into_the_card_of_a_thing(stand):
    page, frame = stand.page, stand.frame
    set_route(stand.companion, "owner", "Игра", ["game"])
    stand.card("stone_slab_basecolor").click()
    stand.side.get_by_role("button", name="В карточку вещи").click()
    window = page.locator("dialog.pk-dialog")
    expect(window.locator(".pk-file:not(.off)")).to_have_count(3)
    window.get_by_role("button", name="+ Новая вещь").click()
    window.get_by_label("Название новой вещи").fill("Плита")
    window.get_by_text("Мой", exact=True).click()  # whose the files are the window asks itself
    window.get_by_role("button", name="Сохранить", exact=True).click()
    expect(stand.side.locator(".tx-acts")).to_contain_text("В карточке: Плита, версия 1")
    kept = stand.api("/conveyor/packages")["files"]
    assert {f["role"] for f in kept} == {"maps.basecolor", "maps.normal", "maps.roughness"}
    # What lies in a card is a texture too: one, with its maps, and a new kit can be made of it.
    stand.reload()
    expect(stand.cards).to_have_count(7)
    stand.card("Плита").click()
    expect(stand.side.locator(".tx-maps a")).to_have_count(2)
    stand.side.get_by_role("button", name="Собрать комплект материала").click()
    expect(frame.locator('.tx-slot[data-role="normal"]')).to_contain_text("Своя")
    stand.button("Собрать комплект материала").click()
    expect(frame.locator(".tx-told")).to_contain_text("В библиотеке: Плита, версия 1", timeout=60000)


def test_every_mode_fits_every_window(stand):
    page, frame = stand.page, stand.frame
    stand.card("brick_wall").click()
    stand.side.get_by_role("button", name="Открыть в редакторе").click()
    expect(frame.locator(".tx-verdict")).not_to_be_empty()
    stand.mode("library")
    stand.side.get_by_role("button", name="Собрать комплект материала").click()
    expect(frame.locator(".tx-slot canvas").nth(1)).to_be_visible()
    page_frame = next(f for f in page.frames if "/textures/" in f.url)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for mode in ("library", "editor", "material"):
            stand.mode(mode)
            page.wait_for_timeout(250)
            over = page_frame.evaluate("""() => { const w = document.documentElement.clientWidth, inside = n => { for (let p = n.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p); if (o.overflowX !== 'visible') return true; } return false; };
              return { page: document.documentElement.scrollWidth - w, out: [...document.querySelectorAll('.k-page main *')].filter(n => n.checkVisibility() && n.getBoundingClientRect().right > w + 1 && !inside(n)).slice(0, 4).map(n => n.className || n.tagName) }; }""")
            assert over["page"] <= 0 and not over["out"], (width, mode, over)
            assert not edge_flaws(page), (width, mode)
    # On the narrowest one the chosen texture stands over the list and gives it back.
    stand.mode("library")
    stand.side.get_by_role("button", name="К списку").click()
    expect(stand.side).to_be_hidden()
    stand.card("oak_floor").click()
    expect(stand.side).to_be_visible()
    stand.side.get_by_role("button", name="К списку").click()
    expect(stand.side).to_be_hidden()
