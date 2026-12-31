"""«Проверка модели» (V-168, V-170) in real Chromium over a real Studio with a throwaway project: models are sorted by their state, the chosen
one stands in the window with its box and its maps, a measurement goes from the button to the list, and the rules are chosen in their window.

    python -m pytest tools/e2e/mesh_check_page.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import unquote

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from buildbible.extensions.mesh_check import measure, models  # noqa: E402
from buildbible.extensions.workbench import mesh_check  # noqa: E402
from dossier_project import bare_model  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402
from synthetic_media import build_glb, png_bytes  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
RULES = {"unit": "квадов", "status": "approved", "note": "Числа проекта.", "tiers": {
    "hero": {"label": "герой", "min": 8000, "max": 35000}, "prop_large": {"label": "крупный предмет", "min": 3000, "max": 15000, "min_size_m": 1.2},
    "prop_small": {"label": "мелкий предмет", "min": 500, "max": 2000, "min_size_m": 0}}}
CLIPS = 12
FOLDED = 2 + 1 + 6 + 1  # the rows at first: of the twelve clips and what lies beside them six are shown


def _files():
    flat = {name: png_bytes(16, 16, lambda x, y, c=colour: c) for name, colour in (("basecolor", (200, 120, 60)), ("orm", (240, 140, 20)), ("normal_dx", (128, 128, 255)))}
    plain = bare_model(height=.8, radius=.25)
    size = int.from_bytes(plain[12:16], "little")
    doc = json.loads(plain[20:20 + size])
    for key in ("materials", "textures", "images", "samplers"):  # the same figure without a material of its own
        doc.pop(key, None)
    for mesh in doc["meshes"]:
        for part in mesh["primitives"]:
            part.pop("material", None)
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    rest = plain[20 + size:]
    naked = plain[:8] + (20 + len(text) + len(rest)).to_bytes(4, "little") + len(text).to_bytes(4, "little") + plain[16:20] + text + rest
    card = lambda **c: json.dumps(c, ensure_ascii=False).encode()  # noqa: E731
    return {
        "config/poly_budget.json": card(**RULES),
        "art/hero/card.json": card(id="hero", name="Герой", kind="hero", size_m=[.4, .4, 2]), "art/hero/models/hero.glb": build_glb()[0], "art/hero/models/hero.blend": b"blend",
        "art/lamp/card.json": card(id="lamp", name="Лампа", kind="prop", size_m=[.5, .5, 1.6]), "art/lamp/models/lamp.glb": naked,
        **{f"art/lamp/models/lamp_{name}.png": data for name, data in flat.items()}, "art/lamp/models/lamp_height.png": flat["orm"],
        "art/moves/card.json": card(id="moves", name="Движения", kind="prop", size_m=[1, 1, 1]), **{f"art/moves/clip_{i:02}.fbx": b"fbx" for i in range(CLIPS)},
        "art/moves/scene.blend": b"blend", "art/moves/broken.glb": b"not a model",
        "art/stone/card.json": card(id="stone", name="Камень", kind="prop", size_m=[1, 1, 1]), "art/stone/gltf/stone.gltf": card(**{**doc, "buffers": [{"uri": "../data/my%20stone.bin", "byteLength": doc["buffers"][0]["byteLength"]}]}),
        "art/stone/data/my stone.bin": rest[8:],
    }


def _measured(faces, size, **more):
    return {"state": "measured", "faces": faces, "triangles": faces * 2, "quads": faces, "ngons": 0, "vertices": faces, "meshes": 1, "dimensions": list(size), "armatures": 0,
            "materials": 1, "images": 1, "images_inside": 0, "unapplied": [], "unapplied_count": 0, **more}


def _keep(product, companion, found):
    """Measurements as Blender would have written them."""
    models.save_measures(companion, {rel: {**one, **models.signature(product / rel), "at": "2026-12-25T00:00:00+00:00"} for rel, one in found.items()})


class Stand:
    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.rows, self.look, self.tiles = self.frame.locator(".mc-model"), self.frame.locator(".mc-look"), self.frame.locator(".mc-filter")
        self.dialog = self.frame.locator("dialog[open]")
        self.asked = []  # the files of the project the browser has asked for
        page.on("request", lambda r: "/file?" in r.url and self.asked.append(unquote(r.url)))

    def open(self):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'mesh-check')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'mesh-check'), { project: p })", self.project)
        expect(self.rows.first).to_be_visible(timeout=20000)   # the first page of a Studio that has only just started

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def tile(self, words):
        return self.tiles.filter(has_text=words)

    def row(self, path):
        return self.frame.locator(f'.mc-model[data-id="{path}"]')

    def names(self):
        return [r.split("/")[-1] for r in self.rows.evaluate_all("rows => rows.map(r => r.dataset.id)")]

    def shown(self):
        """The model has come into the window."""
        expect(self.look.locator(".k-model-said")).to_be_hidden(timeout=20000)

    def refresh(self):
        self.page.locator('[data-act="refresh"]').first.click()

    def loads(self, name):
        return sum(f"/{name}&" in url for url in self.asked)

    def settings(self):
        file = self.companion / "mesh-check/settings.json"
        return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        yield chromium
        chromium.close()


@pytest.fixture
def stand(browser, tmp_path, monkeypatch):
    product, companion = tmp_path / "game", tmp_path / "bb"
    # Blender is not run here: what it would find is written down for the models that are asked for
    monkeypatch.setattr(mesh_check, "_blender", lambda: Path(sys.executable))
    files = _files()
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        open_project(page, project)
        _keep(product, companion, {
            "art/hero/models/hero.glb": _measured(12000, (.4, .4, 2), images_inside=1), "art/stone/gltf/stone.gltf": _measured(800, (.5, .5, .8), images=0), "art/hero/models/hero.blend": _measured(41000, (.4, .4, 2), unapplied=["Куб"], unapplied_count=1),
            "art/lamp/models/lamp.glb": _measured(900, (.5, .5, .8)), "art/moves/scene.blend": _measured(0, (0, 0, 0), meshes=0),
            "art/moves/broken.glb": {"state": "failed", "reason": "файл повреждён"}})
        yield Stand(studio[1], page, product, companion, project)
    assert {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()} == files, "the project was written into"


def test_models_are_sorted_by_their_state(stand):
    stand.open()
    page = stand.page
    expect(page.locator(".tv-bar, .tv-shop").filter(has_text="poly_budget.json • полигоны").first).to_be_visible()
    counts = [tuple(t.replace("\n", " ").rsplit(" ", 1)) for t in stand.tiles.all_inner_texts()]
    assert counts == [("Все", "18"), ("В бюджете", "2"), ("Больше бюджета", "1"), ("Ниже минимума", "1"), ("Габарит не сходится", "1"), ("Не замерено", "12"), ("Не открылись", "1"),
                      ("Без сеток", "1"), ("Без карт", "2")]
    # the page opens with the model that is over the budget; its place in the list is marked
    expect(stand.look.get_by_role("heading", level=2)).to_have_text("hero.blend")
    expect(stand.row("art/hero/models/hero.blend")).to_have_attribute("aria-current", "true")
    # of the twelve clips the first ones are shown
    expect(stand.rows).to_have_count(FOLDED)
    stand.button(f"Показать ещё {CLIPS + 2 - 6}").focus()
    page.keyboard.press("Enter")
    expect(stand.rows).to_have_count(18)
    expect(stand.row("art/moves/clip_05.fbx")).to_be_focused()  # the button is gone: the keyboard goes on with what has appeared
    stand.tile("Больше бюджета").click()
    expect(stand.rows).to_have_count(1)
    expect(stand.tile("Больше бюджета")).to_be_focused()
    stand.tile("Габарит").click()
    assert stand.names() == ["lamp.glb"]
    stand.tile("Габарит").click()  # pressed again it lets go
    expect(stand.rows).to_have_count(18)
    search = stand.frame.get_by_label("Найти модель")
    search.fill("движ broken")
    expect(stand.rows).to_have_count(1)
    search.fill("нет такого")
    stand.button("Показать все модели").click()
    expect(stand.rows).to_have_count(18)
    expect(search).to_be_focused()
    # the arrows go over the list and take the model with them
    stand.row("art/hero/models/hero.blend").focus()
    page.keyboard.press("ArrowDown")
    expect(stand.look.get_by_role("heading", level=2)).to_have_text("hero.glb")
    # the filter, the unfolded object and the model are there when the tool is opened again
    stand.tile("Не открылись").click()
    page.reload()
    stand.open()
    assert stand.names() == ["broken.glb"]
    expect(stand.look.get_by_role("heading", level=2)).to_have_text("hero.glb")
    expect(stand.tile("Не открылись")).to_have_attribute("aria-pressed", "true")


def test_the_model_is_looked_at(stand):
    stand.open()
    look = stand.look
    # a file the window does not open is stood in for by the one of the same name beside it
    stand.shown()
    expect(look.locator(".mc-note")).to_contain_text("В окне hero.glb")
    expect(look.locator(".mc-sum")).to_contain_text("41 000 / 35 000 квадов")
    expect(look.locator(".mc-sum .mc-badge")).to_have_text("больше бюджета")
    expect(look.locator(".mc-gauge")).to_have_attribute("data-state", "over")
    expect(look.locator(".mc-remark")).to_contain_text(["Не применены масштаб или поворот: Куб."])
    expect(look.locator('.mc-map[data-id="basecolor"]')).to_contain_text("в hero.glb")  # the map is not in the .blend itself
    # its own maps are found inside the model, and one of them is shown over the whole of it
    stand.row("art/hero/models/hero.glb").click()
    stand.shown()
    colour = look.locator('.mc-map[data-id="basecolor"]')
    expect(colour).to_contain_text("внутри модели")
    colour.click()
    expect(colour).to_have_attribute("aria-pressed", "true")
    look.get_by_role("group", name="Вид модели").get_by_role("button", name="Материалы").click()
    expect(colour).to_have_attribute("aria-pressed", "false")
    expect(look.locator(".mc-size")).to_have_text("0,4 × 0,4 × 2 м")
    # a model without maps of its own wears the files beside it; its size does not suit the card
    stand.row("art/lamp/models/lamp.glb").click()
    expect(look.locator(".mc-note")).to_have_text("На модели — карты из файлов рядом.", timeout=20000)
    expect(look.locator(".mc-maps h3")).to_contain_text("5 из 6")
    expect(look.locator('.mc-map[data-id="roughness"]')).to_contain_text("канал G, lamp_orm.png")
    expect(look.locator('.mc-map[data-id="emissive"]')).to_contain_text("нет")
    expect(look.locator(".mc-size")).to_contain_text("по карточке 1,6 м")
    expect(look.locator(".mc-tags")).to_contain_text("в 2 раза меньше карточки: 80 см вместо 1,6 м")
    look.locator("summary").filter(has_text="Другие картинки рядом: 2").click()
    expect(look.locator(".mc-more-files li")).to_contain_text(["lamp_height.png", "lamp_normal_dx.png"])
    box = look.get_by_role("button", name="Габарит", exact=True)
    box.click()
    expect(look.locator(".mc-size")).to_be_hidden()
    box.click()
    expect(look.locator(".mc-size")).to_be_visible()
    look.locator("summary").filter(has_text="Все числа замера").click()
    expect(look.locator(".mc-numbers dl")).to_contain_text("900")
    expect(look.locator(".mc-numbers dl")).to_contain_text("50 × 50 × 80 см")
    expect(look.locator(".mc-more-files li").first).to_be_visible()
    # the geometry of this one lies in another folder, and its name has a space in it
    stand.row("art/stone/gltf/stone.gltf").click()
    stand.shown()
    expect(look.locator(".mc-size")).to_contain_text("50 × 50 × 80 см")
    # what does not open says so, and nothing of the former model is left
    stand.tile("Не открылись").click()
    stand.row("art/moves/broken.glb").click()
    expect(look.locator(".k-model-said")).to_contain_text("Модель не открылась", timeout=20000)
    expect(look.locator(".mc-size")).to_be_hidden()
    expect(look.locator(".mc-remark")).to_contain_text(["Замер не открыл файл: файл повреждён"])
    # the file goes to the large window of the Studio
    stand.button("Открыть в просмотре").click()
    expect(stand.page.locator("#vw-title")).to_have_text("broken.glb")


def test_the_window_follows_the_file(stand):
    """A model written anew is opened anew, though it is of the same size; what did not open is tried again."""
    stand.open()
    stand.shown()
    lamp = "art/lamp/models/lamp.glb"
    blocked = re.compile(r"/file\?.*lamp\.glb")
    stand.page.route(blocked, lambda route: route.fulfill(status=404, json={"detail": "Файла нет"}))
    stand.row(lamp).click()
    expect(stand.look.locator(".k-model-said")).to_contain_text("Модель не открылась", timeout=20000)
    stand.page.unroute(blocked)
    stand.row(lamp).click()
    stand.shown()
    expect(stand.look.locator(".mc-note")).to_have_text("На модели — карты из файлов рядом.", timeout=20000)
    before = stand.loads("lamp.glb")
    stand.refresh()
    stand.page.wait_for_timeout(900)
    assert stand.loads("lamp.glb") == before  # nothing has changed: the model stays as it stands
    os.utime(stand.product / lamp, ns=(1, 1))
    stand.refresh()
    expect(stand.row(lamp)).to_contain_text("изменилась")
    stand.page.wait_for_timeout(900)
    stand.shown()
    assert stand.loads("lamp.glb") == before + 1
    expect(stand.look.locator(".mc-note")).to_have_text("На модели — карты из файлов рядом.", timeout=20000)
    os.utime(stand.product / "art/lamp/models/lamp_basecolor.png", ns=(1, 1))
    stand.refresh()
    stand.page.wait_for_timeout(900)
    assert stand.loads("lamp.glb") == before + 2  # a picture it wears counts too


def test_a_model_that_is_gone_is_told_and_no_other_is_opened(stand):
    stand.page.set_viewport_size({"width": 400, "height": 850})
    stand.open()
    lamp = stand.product / "art/lamp/models/lamp.glb"
    stand.row("art/lamp/models/lamp.glb").click()
    stand.shown()
    # the buttons stay in sight while the panel goes by
    assert stand.look.locator(".mc-acts").evaluate("n => { const b = n.getBoundingClientRect(); return b.top >= 0 && b.bottom <= innerHeight + 1; }")
    data = lamp.read_bytes()
    lamp.unlink()
    try:
        stand.refresh()
        said = stand.frame.locator(".mc-said")
        expect(said).to_contain_text("Модели lamp.glb в списке больше нет")
        expect(stand.look).to_be_hidden()
        expect(stand.rows.first).to_be_visible()
        stand.button("Понятно").click()
        expect(said).to_be_hidden()
    finally:
        lamp.write_bytes(data)


def test_a_measurement_goes_from_the_button_to_the_list(stand, monkeypatch):
    asked, gate = [], {"open": False}

    def run(product, companion, files, blender, out, run_program=None):
        asked.append(list(files))
        while not gate["open"]:
            time.sleep(.05)
        _keep(product, companion, {rel: _measured(1200, (1, 1, 1)) for rel in files})
        (out / "measures.json").write_text("{}", encoding="utf-8")
        return {"report": out / "measures.json"}

    monkeypatch.setattr(measure, "run", run)
    stand.open()
    go = stand.frame.locator(".mc-go")
    expect(go).to_have_text(f"Замерить незамеренные: {CLIPS + 1}")
    go.click()
    expect(stand.frame.locator(".mc-work .k-job")).to_be_visible()
    expect(go).to_be_disabled()
    expect(stand.button("Замерить эту модель")).to_be_disabled()
    # the page is opened anew while the work goes on: it is seen again
    stand.page.reload()
    stand.open()
    expect(stand.frame.locator(".mc-work .k-job")).to_be_visible()
    gate["open"] = True
    expect(go).to_have_text("Всё замерено", timeout=20000)
    expect(stand.frame.locator(".mc-work")).to_be_hidden()
    assert len(asked) == 1 and len(asked[0]) == CLIPS + 1
    # one model, and nothing but it
    stand.row("art/lamp/models/lamp.glb").click()
    stand.button("Замерить эту модель").click()
    expect(stand.look.locator(".mc-sum")).to_contain_text("1 200", timeout=20000)
    assert asked[-1] == ["art/lamp/models/lamp.glb"]


def test_a_long_list_is_drawn_as_it_is_scrolled_and_stands_as_it_was_while_it_is_read(stand):
    crowd = [stand.product / f"art/crowd/{n:03}/models/one_{n:03}.glb" for n in range(150)]
    whole = bare_model(height=.5)
    for file in crowd:
        file.parent.mkdir(parents=True)
        file.write_bytes(whole)
    try:
        stand.open()
        total = int(re.sub(r"\D", "", stand.tiles.first.locator("b").inner_text()))
        assert total > 150 and stand.rows.count() < 90, "a screen shows a dozen of them"
        stand.rows.last.scroll_into_view_if_needed()
        stand.page.wait_for_function("() => document.querySelector('.tv-shop-frame').contentDocument.querySelectorAll('.mc-model').length > 100")
        # the arrows lead past the end of what is drawn
        stand.tile("Все").click(); stand.tile("Все").click()
        # the page opens on a file far down the list: it is drawn down to it
        far = "art/crowd/149/models/one_149.glb"
        held = []
        stand.page.route("**/api/workbench/tools/mesh-check/action", lambda r: held.append(r) if (r.request.post_data_json or {}).get("have") else r.continue_())
        stand.page.reload()
        stand.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'mesh-check')")
        stand.page.evaluate("([p, f]) => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'mesh-check'), { project: p, open: f })", [stand.project, far])
        expect(stand.row(far)).to_be_in_viewport()
        expect(stand.row(far)).to_have_attribute("aria-current", "true")
        stand.page.wait_for_timeout(300)
        assert held, "the list is still being read"
        # one of them goes away meanwhile
        crowd[0].unlink()
        stand.row(far).evaluate("r => { r.dataset.stood = 1; }")
        for route in held:
            route.continue_()
        stand.page.unroute("**/api/workbench/tools/mesh-check/action")
        expect(stand.tiles.first.locator("b")).to_have_text(re.compile(str(total - 1)))
        expect(stand.row(far)).to_have_attribute("aria-current", "true")
    finally:
        shutil.rmtree(stand.product / "art/crowd")


def test_a_measurement_that_fails_is_told(stand, monkeypatch):
    def run(*_, **__):
        raise ValueError("Blender закрылся")

    monkeypatch.setattr(measure, "run", run)
    stand.open()
    stand.frame.locator(".mc-go").click()
    expect(stand.frame.locator(".mc-said")).to_contain_text("Blender закрылся", timeout=20000)
    expect(stand.frame.locator(".mc-go")).to_be_enabled()
    stand.button("Понятно").click()
    expect(stand.frame.locator(".mc-said")).to_be_hidden()


def test_the_rules_are_chosen_in_their_window(stand):
    stand.open()
    stand.button("Правила и папки").click()
    rules = stand.dialog.get_by_label("Файл бюджетов")
    expect(rules).to_have_value("")  # found by itself: nothing is chosen
    expect(rules).to_have_attribute("placeholder", re.compile("config/poly_budget.json"))
    rules.fill("config/none.json")
    stand.button("Сохранить").click()
    expect(stand.dialog.get_by_role("alert")).to_contain_text("нет файла config/none.json")
    assert stand.settings() == {}
    rules.fill("")
    stand.dialog.get_by_label("Уровень для вида prop").select_option("hero")
    stand.button("Сохранить").click()
    expect(stand.dialog).to_have_count(0)
    kept = stand.settings()
    assert kept["kinds"] == {"prop": "hero"} and kept["rules"] is None and kept["roots"] is None and kept["card_name"] is None
    expect(stand.frame.locator(".mc-object").filter(has_text="Лампа").locator(".mc-head")).to_contain_text("герой: 8 000–35 000 квадов")
    # a folder of the owner's choice is the only one looked at, and an empty field finds them all again
    stand.button("Правила и папки").click()
    stand.dialog.get_by_label("Папки с моделями").fill("art/lamp")
    stand.button("Сохранить").click()
    expect(stand.rows).to_have_count(1)
    stand.button("Правила и папки").click()
    expect(stand.dialog.get_by_label("Папки с моделями")).to_have_value("art/lamp")
    stand.dialog.get_by_label("Папки с моделями").fill("")
    stand.button("Сохранить").click()
    expect(stand.rows).to_have_count(FOLDED)
    # a chosen folder that is no longer there does not keep the other choices from being saved
    kept = stand.settings()
    (stand.companion / "mesh-check/settings.json").write_text(json.dumps({**kept, "roots": ["art/hero", "art/gone"]}), encoding="utf-8")
    stand.refresh()
    expect(stand.rows).to_have_count(2)
    stand.button("Правила и папки").click()
    stand.dialog.get_by_label("Уровень для вида hero").select_option("size")
    stand.button("Сохранить").click()
    expect(stand.dialog).to_have_count(0)
    assert stand.settings()["kinds"] == {"prop": "hero", "hero": "size"} and stand.settings()["roots"] == ["art/hero", "art/gone"]


def test_a_list_that_was_not_read_again_is_told(stand):
    stand.open()
    address = "**/api/workbench/tools/mesh-check/action*"
    stand.page.route(address, lambda route: route.fulfill(status=500, json={"detail": "диск занят"}))
    stand.refresh()
    said = stand.frame.locator(".mc-said")
    expect(said).to_contain_text("Список не обновился: диск занят")
    expect(stand.rows.first).to_be_visible()
    stand.page.unroute(address)
    stand.button("Прочитать снова").click()
    expect(said).to_be_hidden()


def test_the_page_fits_every_window(stand):
    stand.open()
    page = stand.page
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(250)
        inner = stand.frame.locator("body").evaluate("() => [innerWidth, document.documentElement.scrollWidth]")
        assert inner[1] <= inner[0], (width, inner)
        assert not edge_flaws(page), width
        narrow = inner[0] <= 860
        if narrow:  # the list alone; the model takes its place and gives it back
            if stand.look.is_visible():
                stand.button("К списку").click()
            expect(stand.rows.first).to_be_visible()
            expect(stand.look).to_be_hidden()
            if SHOTS:
                page.screenshot(path=f"{SHOTS}/mesh-{width}-list.png")
            stand.row("art/lamp/models/lamp.glb").click()
            expect(stand.rows.first).to_be_hidden()
            expect(stand.tiles.first).to_be_hidden()
        else:
            stand.row("art/lamp/models/lamp.glb").click()
            expect(stand.rows.first).to_be_visible()
        stand.shown()
        expect(stand.look.locator(".mc-note")).to_contain_text("карты из файлов", timeout=20000)
        spill = stand.look.evaluate("n => [...n.querySelectorAll('*')].filter(x => x.scrollWidth > x.clientWidth + 1 && getComputedStyle(x).overflowX === 'visible' && x.clientWidth && getComputedStyle(x).display !== 'inline').map(x => x.className)")
        assert not spill, (width, spill)
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/mesh-{width}.png")
            stand.look.locator(".mc-numbers summary").scroll_into_view_if_needed()
            page.screenshot(path=f"{SHOTS}/mesh-{width}-maps.png")
        if narrow:
            stand.button("К списку").click()
            expect(stand.row("art/lamp/models/lamp.glb")).to_be_focused()
