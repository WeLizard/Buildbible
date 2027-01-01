"""«Модели» (V-170) in real Chromium over a real Studio with a throwaway project: every model is one card with its picture, versions and the copy in
the engine; the chosen one stands in the window, plays its movements and goes on to another tool, a card of a thing or a program.

    python -m pytest tools/e2e/models_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from buildbible.extensions.model_library import shelf  # noqa: E402
from buildbible.onboarding import opening, services, wizard  # noqa: E402
from dossier_project import bare_model, describe, project_files  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402
from synthetic_media import build_glb  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
MANY = 70   # more than the page draws at first
DAY = 86400


def _files():
    cat, cat_old = build_glb()[0], build_glb(height=1.6)[0]
    files = project_files()
    del files["art/cat/models/cat.glb"]     # its versions are below
    return {**files, "Game/ProjectSettings/ProjectVersion.txt": b"m_EditorVersion: 6000.3",
            "art/cat/models/cat_v2.glb": cat, "art/cat/models/cat_v1.glb": cat_old, "art/cat/cat_v2.blend": b"blend", "archive/art/cat/models/cat.glb": cat_old,
            "Game/Assets/_Game/Characters/cat.glb": cat_old, "Game/Assets/_Game/Props/lonely.glb": bare_model(), "Game/Assets/Pack/tree.glb": bare_model(height=3),
            "art/loose/scene.blend": b"blend", "art/loose/broken.glb": b"not a model",
            **{f"art/many/m{i:02}/m{i:02}.glb": bare_model(height=.3 + i / 100) for i in range(MANY)}}


AGES = {"art/cat/models/cat_v2.glb": 1, "art/cat/cat_v2.blend": 1, "art/cat/models/cat_v1.glb": 40, "archive/art/cat/models/cat.glb": 60, "Game/Assets/_Game/Characters/cat.glb": 39}


class Stand:
    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.cards, self.look, self.tiles = self.frame.locator(".ml-card"), self.frame.locator(".ml-look"), self.frame.locator(".ml-tile")

    def open(self, **options):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'models')")
        self.page.evaluate("([p, o]) => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'models'), { project: p, ...o })", [self.project, options])
        expect(self.cards.first).to_be_visible()
        expect(self.frame.locator(".ml-said")).to_be_hidden(timeout=30000)   # whose each file is has been read

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def card(self, name):
        return self.cards.filter(has=self.frame.locator("b", has_text=re.compile(f"^{re.escape(name)}$")))

    def names(self):
        return self.cards.locator("b").all_inner_texts()

    def shown(self):
        """The model has come into the window."""
        expect(self.look.locator(".k-model-said")).to_be_hidden(timeout=20000)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        yield chromium
        chromium.close()


@pytest.fixture
def stand(browser, tmp_path, monkeypatch):
    product, companion = tmp_path / "game", tmp_path / "bb"
    # no program is started here: what would have been opened is written down
    opened = []
    monkeypatch.setattr(opening, "openers", lambda state: [{"id": "editor", "title": "Редактор", "opens": [".blend", ".glb"]}])
    monkeypatch.setattr(opening, "show_in_folder", lambda file: opened.append(("folder", file.name)) or {"opened": "folder"})

    def open_in(state, program, file, anyway=False, keeper=None):
        opened.append((program, file.name, anyway))
        if not anyway and len([o for o in opened if o[0] == program]) == 1:
            raise services.ComputerBusy("Память занята на 95 %")
        return {"opened": "Редактор"}
    monkeypatch.setattr(opening, "open_in", open_in)
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion, _files()) as (page, project):
        now = time.time()
        for path in product.rglob("*.*"):
            age = AGES.get(path.relative_to(product).as_posix(), 30)
            os.utime(path, (now - age * DAY,) * 2)
        describe(companion)
        open_project(page, project)
        made = Stand(studio[1], page, product, companion, project)
        made.opened = opened
        yield made


def test_every_model_is_one_card_and_says_what_is_in_the_game(stand):
    stand.open()
    expect(stand.frame.locator(".ml-count")).to_have_text(re.compile(r"^Моделей: \d+$"))
    cat = stand.card("cat_v2.glb")
    expect(cat).to_have_count(1)
    for words in ("v2", "в игре старее", "в игре", "Кот, Персонаж", "Версий: 4"):
        expect(cat).to_contain_text(words)
    # the states and the groups
    stand.frame.locator('.ml-state[data-id="behind"]').click()
    expect(stand.cards).to_have_count(1)
    expect(stand.frame.locator(".ml-count")).to_have_text(re.compile(r"^1 из \d+$"))
    stand.frame.locator('.ml-state[data-id="behind"]').click()
    stand.tiles.filter(has_text="Только в движке").click()
    expect(stand.cards).to_have_count(1)
    expect(stand.cards).to_contain_text("lonely.glb")
    stand.tiles.filter(has_text="Готовые наборы").click()
    expect(stand.cards.first).to_contain_text("tree.glb")
    expect(stand.cards.first).to_contain_text("из набора")
    stand.tiles.filter(has_text="Все").click()
    # a word finds by the thing, by the folder, by an old file; what is not there is said and undone at once
    search = stand.frame.get_by_label("Найти модель")
    for words, name in (("кот cat_v1", "cat_v2.glb"), ("Аня", "girl.glb"), ("loose broken", "broken.glb")):
        search.fill(words)
        expect(stand.cards).to_have_count(1)
        expect(stand.cards).to_contain_text(name)
    search.fill("такого нет")
    stand.button("Показать все модели").click()
    expect(search).to_have_value("")
    expect(search).to_be_focused()


def test_the_shelf_grows_as_it_is_scrolled_and_the_arrows_lead_over_it(stand):
    stand.open()
    first = stand.cards.count()
    assert first == 60, "a large project is not drawn at once"
    box = stand.frame.locator(".ml-grid").bounding_box()
    stand.page.mouse.move(box["x"] + 100, box["y"] + 200)
    stand.page.mouse.wheel(0, 20000)
    expect(stand.card("m00.glb").or_(stand.card("m69.glb")).first).to_be_attached()
    stand.page.wait_for_function("() => document.querySelector('.tv-shop-frame').contentDocument.querySelectorAll('.ml-card').length > 70")
    stand.page.mouse.wheel(0, -40000)
    stand.cards.first.click()
    names = stand.names()
    stand.page.keyboard.press("ArrowRight")
    expect(stand.card(names[1])).to_be_focused()
    expect(stand.look.locator("h2")).to_have_text(names[1])
    columns = stand.frame.locator(".ml-grid").evaluate("g => getComputedStyle(g).gridTemplateColumns.split(' ').length")
    assert columns == 3, "three cards in a row, as in the picture"
    stand.page.keyboard.press("ArrowDown")
    expect(stand.card(names[1 + columns])).to_be_focused()


def test_the_window_plays_the_movements_and_shows_versions_side_by_side(stand):
    stand.open()
    stand.card("cat_v2.glb").click()
    stand.shown()
    look = stand.look
    expect(look.locator(".ml-where")).to_contain_text("Кот, Персонаж")
    # the movements of the file
    line, clip, said = look.locator(".k-model-clips"), look.get_by_label("Движение", exact=True), look.locator(".k-model-time")
    expect(line).to_be_visible()
    assert clip.locator("option").all_inner_texts() == ["Без движения", "Наклон", "Вдох"]
    expect(clip).to_have_value("Наклон")
    before = said.inner_text()
    expect(said).not_to_have_text(before)
    line.get_by_role("button", name="Пауза").click()
    stood = said.inner_text()
    stand.page.wait_for_timeout(300)
    assert said.inner_text() == stood and re.fullmatch(r"\d,\d из 1,5 с", stood), stood
    clip.select_option("Без движения")
    expect(said).to_have_text("стоит")
    expect(line.get_by_role("button", name="Играть")).to_be_disabled()
    # the versions: what is fresh, what the engine holds, what is old
    versions = look.locator(".ml-version")
    assert [re.sub(r"\s+", " ", t) for t in versions.locator(".ml-version-name").all_inner_texts()] == ["v2 свежая", "v1", "В движке старее исходника", "Старая копия"]
    expect(versions.nth(0)).to_contain_text("GLB BLEND")
    versions.nth(2).click()
    expect(look.locator("h2")).to_have_text("cat.glb")
    expect(look.locator(".ml-where")).to_contain_text("Game/Assets/_Game/Characters")
    stand.shown()
    expect(clip).to_have_value("")      # «без движения» goes on in the next one
    stand.button("Сравнить со свежей").click()
    expect(look.locator(".k-model-facts")).to_contain_text("Слева")
    expect(look.locator(".k-model-facts")).to_contain_text("Справа")
    versions.nth(0).click()
    expect(look.locator(".k-model-facts")).not_to_contain_text("Справа")
    expect(stand.button("Сравнить со свежей")).to_have_count(0)
    # a scene of the editor is not opened here: its neighbour stands in the window
    look.get_by_role("button", name="BLEND", exact=True).click()
    expect(look.locator("h2")).to_have_text("cat_v2.blend")
    expect(look.locator(".k-note").first).to_have_text("В окне cat_v2.glb: .blend окно не открывает.")
    # nothing to stand in for it, and what does not open is said
    stand.frame.get_by_label("Найти модель").fill("loose")
    stand.card("scene.blend").click()
    expect(look.locator(".k-model-said")).to_contain_text("Окно не открывает .blend")
    expect(line).to_be_hidden()
    stand.card("broken.glb").click()
    expect(look.locator(".k-model-said")).to_contain_text("Модель не открылась")


def test_a_list_read_anew_changes_nothing_under_his_hand(stand, monkeypatch):
    asked = []
    stand.page.on("request", lambda r: asked.append(r.url) if "/file?" in r.url and ".glb" in r.url else None)
    stand.open(open="art/cat/models/cat_v1.glb")
    stand.shown()
    look, versions = stand.look, stand.look.locator(".ml-version")
    stand.button("Сравнить со свежей").click()
    expect(look.locator(".k-model-facts")).to_contain_text("Справа")
    stand.frame.get_by_label("Найти модель").fill("cat_v")      # the pictures of the other cards are not asked for
    stand.page.wait_for_timeout(1500)
    # a new export appears: the file he looks at stays in the window and under the buttons, and the new one is told of
    asked.clear()
    (stand.product / "art/cat/models/cat_v3.glb").write_bytes(build_glb(height=1.2)[0])
    stand.page.locator('[data-act="refresh"]').first.click()
    expect(versions.first).to_contain_text("v3")
    expect(look.locator("h2")).to_have_text("cat_v1.glb")
    expect(look.locator('.ml-version[aria-pressed="true"]')).to_contain_text("v1")
    expect(look.locator(".k-model-facts")).to_contain_text("Справа")
    stand.page.wait_for_timeout(1500)
    assert not [u for u in asked if "cat_v1.glb" in u], "the model in the window is not loaded again"
    # nothing has changed: neither of the two is loaded again
    asked.clear()
    stand.page.locator('[data-act="refresh"]').first.click()
    stand.page.wait_for_timeout(2500)
    assert not asked, asked
    versions.first.click()
    expect(look.locator("h2")).to_have_text("cat_v3.glb")
    # a group and a card chosen earlier stay where they were while the Studio, which has forgotten everything, reads the cards again
    stand.frame.get_by_label("Найти модель").fill("")
    stand.tiles.filter(has_text="Персонаж").click()
    stand.card("girl.glb").click()
    chosen, said, goes_on, owners = stand.frame.locator('.ml-tile[aria-pressed="true"]'), stand.frame.locator(".ml-said"), threading.Event(), shelf._owners
    monkeypatch.setattr(shelf, "_owners", lambda companion: goes_on.wait(60) and owners(companion))
    for again in (stand.open, lambda: stand.page.locator('[data-act="refresh"]').first.click()):     # opened anew; asked anew on the open page
        goes_on.clear()
        shelf._KNOWN.clear()
        again()
        expect(said).to_contain_text("Читаю файлы", timeout=30000)
        stand.page.wait_for_timeout(2000)       # it has asked once more meanwhile
        expect(chosen).to_contain_text("Персонаж")
        expect(look.locator("h2")).to_have_text("girl.glb")
        goes_on.set()
        expect(said).to_be_hidden(timeout=30000)
        expect(chosen).to_contain_text("Персонаж")
        expect(look.locator("h2")).to_have_text("girl.glb")


def pictures_made(stand):
    """The page draws the pictures of the models one by one, and each of them is in the next answer of the shelf."""
    made, since, end = None, time.monotonic(), time.monotonic() + 60
    while time.monotonic() - since < 3:
        assert time.monotonic() < end, "the pictures are drawn without an end"
        now = sorted(p.name for p in (stand.companion / "models/pictures").glob("*.webp"))
        if now != made:
            made, since = now, time.monotonic()
        stand.page.wait_for_timeout(100)


def test_the_shelf_of_the_last_time_stands_while_the_files_are_read(stand):
    stand.open()
    stand.frame.get_by_label("Найти модель").fill("girl")
    stand.card("girl.glb").click()
    stand.frame.get_by_label("Найти модель").fill("")
    count = stand.frame.locator(".ml-count")
    before = count.inner_text()
    (stand.product / "art/loose/fresh.glb").write_bytes(bare_model(height=2))
    held = []
    stand.page.route("**/api/workbench/tools/models/action", lambda r: held.append(r) if (r.request.post_data_json or {}).get("have") else r.continue_())
    stand.page.reload()
    stand.open()
    stand.page.wait_for_timeout(300)
    assert held, "the shelf is being read"
    expect(count).to_have_text(before)
    expect(stand.look.locator("h2")).to_have_text("girl.glb")
    expect(stand.card("fresh.glb")).to_have_count(0)
    stand.cards.first.evaluate("c => { c.dataset.stood = 1; }")
    for route in held:
        route.continue_()
    stand.page.unroute("**/api/workbench/tools/models/action")
    expect(stand.card("fresh.glb")).to_be_attached(timeout=20000)
    expect(stand.look.locator("h2")).to_have_text("girl.glb")
    # nothing has changed since: the cards that stand are the right ones, and they are not drawn again
    pictures_made(stand)
    checked = lambda r: r.url.endswith("/tools/models/action") and (r.request.post_data_json or {}).get("have")  # noqa: E731
    with stand.page.expect_response(checked, timeout=30000):
        stand.page.reload()   # this answer already has the pictures
        stand.open()
    stand.page.wait_for_timeout(1800)
    with stand.page.expect_response(checked, timeout=30000) as answer:
        stand.page.reload()
        stand.open()
        stand.cards.first.evaluate("c => { c.dataset.stood = 1; }")
    assert answer.value.json().get("same") is True
    stand.page.wait_for_timeout(300)
    assert stand.frame.locator('.ml-card[data-stood="1"]').count() == 1


def test_the_cards_get_pictures_of_their_models(stand):
    stand.open()
    stand.frame.get_by_label("Найти модель").fill("cat")
    img = stand.card("cat_v2.glb").locator("img")
    expect(img).to_have_attribute("src", re.compile("models%2Fpictures%2F"), timeout=40000)
    stand.page.wait_for_function("() => { const i = document.querySelector('.tv-shop-frame').contentDocument.querySelector('.ml-card img'); return i.complete && i.naturalWidth === 480; }")
    kept = list((stand.companion / "models/pictures").glob("*.webp"))
    assert kept and all(500 < p.stat().st_size < 200 * 1024 for p in kept)
    # the picture is of this file: another file, another picture
    old = stand.card("cat_v2.glb").locator("img").get_attribute("src")
    (stand.product / "art/cat/models/cat_v2.glb").write_bytes(bare_model(height=.5))
    stand.page.locator('[data-act="refresh"]').first.click()
    expect(stand.card("cat_v2.glb").locator("img")).not_to_have_attribute("src", old)
    expect(stand.card("cat_v2.glb").locator("img")).to_have_attribute("src", re.compile("models%2Fpictures%2F"), timeout=40000)
    assert not [p for p in stand.product.rglob("*.webp")], "the project is only read"


def test_the_file_goes_on_to_a_program_a_folder_and_another_tool(stand):
    stand.open()
    stand.card("cat_v2.glb").click()
    stand.shown()
    stand.button("Открыть в Редактор").click()
    ask = stand.frame.locator("dialog[open]")
    expect(ask).to_contain_text("Память занята на 95 %")
    ask.get_by_role("button", name="Всё равно открыть").click()
    expect(stand.frame.locator(".cx-toast")).to_contain_text("Редактор запускается")
    stand.button("Показать в папке").click()
    stand.page.wait_for_timeout(300)
    assert stand.opened == [("editor", "cat_v2.blend", False), ("editor", "cat_v2.blend", True), ("folder", "cat_v2.glb")], "the scene is opened, not what was exported from it"
    stand.look.get_by_role("link", name="Скачать").evaluate("a => { if (a.download !== 'cat_v2.glb') throw new Error(a.download); }")
    # into the card of a thing: the window of the Studio asks which one
    stand.button("В карточку вещи").click()
    dialog = stand.page.locator("dialog[open]")
    expect(dialog).to_contain_text("cat_v2.glb")
    stand.page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    stand.button("Большое окно").click()
    expect(stand.page.locator("#vw-title")).to_contain_text("cat_v2.glb")
    stand.page.keyboard.press("Escape")
    # the neighbour opens this very model
    stand.button("Проверка модели").click()
    expect(stand.page.locator('.tv-shop-frame[title="Проверка модели"]')).to_be_visible()
    expect(stand.frame.locator(".mc-look h2")).to_have_text("cat_v2.glb")
    # back on the shelf everything stands as it was left, and the thing leads to its page
    stand.open()
    expect(stand.look.locator("h2")).to_have_text("cat_v2.glb")
    stand.button("Досье").click()
    expect(stand.page.locator('.tv-shop-frame[title="Досье"]')).to_be_visible()
    expect(stand.frame.locator("body")).to_contain_text("Кот")


def test_the_page_opens_on_a_file_and_shows_what_buildbible_keeps(stand):
    stand.open(open="art/cat/models/cat_v1.glb")
    expect(stand.look.locator("h2")).to_have_text("cat_v1.glb")
    expect(stand.look.locator('.ml-version[aria-pressed="true"]')).to_contain_text("v1")
    stand.button("Хранит BuildBible").click()
    expect(stand.frame.locator(".ml-grid")).to_contain_text("BuildBible пока не хранит моделей")
    made = stand.page.context.request.post(f"{stand.base}/api/connected/{stand.project}/assets", data={"asset": "cat", "source": "product", "path": "art/cat/models/cat_v2.glb"}, headers={"Origin": stand.base})
    assert made.ok, made.text()
    stand.page.locator('[data-act="refresh"]').first.click()
    expect(stand.cards).to_have_count(1)
    stand.cards.first.click()
    stand.shown()
    expect(stand.look.locator(".ml-where")).to_contain_text("assets/cat/revs")
    expect(stand.button("Проверка модели")).to_have_count(1)      # it opens what BuildBible keeps as well (V-141)
    expect(stand.button("Анимация персонажа")).to_have_count(1)
    expect(stand.cards.locator("img")).to_have_count(1, timeout=40000)
    stand.button("Проверка модели").click()
    expect(stand.page.locator('.tv-shop-frame[title="Проверка модели"]')).to_be_visible()
    expect(stand.frame.locator(".mc-look h2")).to_contain_text(".glb")


def test_the_old_ways_to_the_list_of_models_lead_to_the_shelf(stand, monkeypatch):
    page = stand.page
    # the button stands on the page of a project that works in 3D: the wizard's answers say so
    monkeypatch.setattr(wizard, "project_kit", lambda companion: {"inspector3d": True})
    open_project(page, stand.project)
    page.wait_for_function("() => window.BBTools?.shops?.().length")
    page.get_by_role("button", name="Модели проекта", exact=True).click()
    expect(stand.cards.first).to_be_visible()
    page.evaluate("p => window.BBTools.openById('models', p)", stand.project)   # a place saved before the shelf
    expect(stand.cards.first).to_be_visible()
    assert page.locator('#nav-daily [data-builtin="models"], #nav-tools [data-builtin="models"]').count() == 0, "one tool stands in the menu once"


def test_no_width_of_the_window_breaks_the_page(stand):
    stand.open()
    stand.card("cat_v2.glb").click()
    stand.shown()
    page = stand.page
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(350)
        doc = stand.frame.locator("html")
        assert doc.evaluate("d => d.scrollWidth <= d.clientWidth"), f"{width}: the page goes sideways"
        inside = page.locator(".tv-shop-frame").bounding_box()["width"]
        if inside > 860:
            expect(stand.look).to_be_visible()
            expect(stand.cards.first).to_be_visible()
        else:
            expect(stand.look).to_be_visible()
            expect(stand.cards.first).to_be_hidden()
        out = stand.look.evaluate("""n => [...n.querySelectorAll('button, a, select, h2, p')].filter(x => x.offsetParent && x.getBoundingClientRect().right > n.getBoundingClientRect().right + 1).map(x => x.textContent)""")
        assert not out, f"{width}: {out}"
        assert not edge_flaws(page), width
        cut = stand.look.evaluate("""n => { const row = n.querySelector('.k-model-clips'), said = n.querySelector('.k-model-time'), r = document.createRange(); r.selectNodeContents(said);
            return [r.getBoundingClientRect().right, said.getBoundingClientRect().right, row.getBoundingClientRect().right, row.scrollWidth - row.clientWidth]; }""")
        assert cut[0] <= cut[2] + .5 and cut[3] <= 0, f"{width}: the time of the movement is cut: {cut}"
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(SHOTS) / f"look_{width}.png"))
    stand.button("К моделям").click()
    expect(stand.look).to_be_hidden()
    expect(stand.card("cat_v2.glb")).to_be_focused()
    for width, height in SIZES[2:]:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(300)
        assert stand.frame.locator("html").evaluate("d => d.scrollWidth <= d.clientWidth"), f"{width}: the shelf goes sideways"
        assert stand.card("cat_v2.glb").locator(".ml-versions").evaluate("v => { const a = v.getBoundingClientRect(), c = v.closest('.ml-card').getBoundingClientRect(); return v.scrollWidth <= v.clientWidth && a.right <= c.right; }"), f"{width}: the number of versions is cut"
        if SHOTS:
            page.screenshot(path=str(Path(SHOTS) / f"shelf_{width}.png"))
