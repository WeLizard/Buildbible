"""«Досье» (V-170) in real Chromium over a real Studio with a throwaway project: a person finds a thing on the shelf, sees what it
lacks, turns its model, reads and corrects its card, takes it into work, and the project's own files stay as they were.

    python -m pytest tools/e2e/dossier_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import os
import re
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from buildbible.extensions.dossier import fitting  # noqa: E402
from buildbible.extensions.workbench import review_board  # noqa: E402
from buildbible.onboarding import cards, conveyor, packages  # noqa: E402
from dossier_project import bare_model, describe, project_files  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402
from synthetic_media import png_bytes  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the stamps and the row of headings are also photographed
LEFT = ["Написанное не сохранено. Уйти без него?"]
SIDEWAYS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


class Stand:
    """The tool in the owner's Studio and the project behind it."""

    def __init__(self, page, product, companion, project):
        self.page, self.product, self.companion, self.project = page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.cards, self.title, self.kit = self.frame.locator(".ds-card"), self.frame.locator(".ds-title h1"), self.frame.locator(".ds-kit")

    def open(self):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'dossier')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'dossier'), { project: p })", self.project)
        expect(self.page.locator(".tv-modes")).to_be_visible()

    def shelf(self, words):
        mode = self.page.locator(".tv-mode", has_text=re.compile(f"^{words}( ▾)?$"))
        if not mode.count():
            self.page.locator('.tv-mode[data-mode="more"]').click()
            self.page.get_by_role("menuitem", name=words, exact=True).click()
        elif mode.get_attribute("data-mode") != "more":
            mode.click()
        expect(mode).to_have_attribute("aria-pressed", "true")

    def looks_anew(self):
        """«Обновить» over the wardrobe. The looks read before are forgotten when this ends: until then a press on one of them shows it at once."""
        with self.page.expect_response(lambda r: r.url.endswith("/tools/dossier/action") and '"looks"' in (r.request.post_data or "")):
            self.page.locator('[data-act="refresh"]').click()

    def leaving(self, press, stay):
        """What he is asked when he goes away by ``press``; he stays or goes."""
        asked = []
        answer = lambda d: (asked.append(d.message), d.dismiss() if stay else d.accept())  # noqa: E731
        self.page.on("dialog", answer)
        press()
        self.page.wait_for_timeout(500)
        self.page.remove_listener("dialog", answer)
        return asked

    def card(self, name):
        return self.cards.filter(has=self.frame.get_by_text(name, exact=True))

    def dossier(self, name):
        self.card(name).click()
        expect(self.title).to_have_text(name)
        expect(self.frame.locator(".ds-body")).to_be_visible()

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def part(self, name):
        return self.kit.locator(".ds-part").filter(has=self.frame.locator(".ds-part-name", has_text=re.compile(f"^{name}")))

    def tile(self, name):
        return self.frame.locator(".ds-tile").filter(has=self.frame.locator("b", has_text=re.compile(f"^{name}$")))

    def turn(self, part):
        """The tabs of a dossier: text, mats, kit. «Материалы» is also a way to look at a model, so they are known by their ids."""
        self.frame.locator(f'.ds-turn [data-id="{part}"]').click()

    def materials(self, name):
        self.dossier(name)
        self.turn("mats")
        expect(self.frame.locator(".ds-mats")).to_be_visible()

    def drop(self, place, *files):
        """Files of the computer let go over a place of the page."""
        self.frame.locator(place).first.evaluate("""(node, files) => {
            const data = new DataTransfer();
            for (const [name, bytes] of files) data.items.add(new File([new Uint8Array(bytes)], name, { type: 'image/png' }));
            for (const type of ['dragover', 'drop']) node.dispatchEvent(new DragEvent(type, { dataTransfer: data, bubbles: true, cancelable: true }));
        }""", [[name, list(data)] for name, data in files])

    def looks(self, name):
        self.dossier(name)
        self.turn("looks")
        expect(self.rack.locator(".ds-look-card").first).to_be_visible(timeout=20000)

    @property
    def rack(self):
        return self.frame.get_by_role("region", name="Облики", exact=True)

    @property
    def sheet(self):
        return self.frame.get_by_role("region", name="Лист для художника")

    @property
    def duel(self):
        return self.frame.get_by_role("region", name="Сравнение обликов")

    def new_look(self, name):
        """A look made by him on the page of the thing that is open."""
        self.button("Новый облик").click()
        asked = self.frame.locator("dialog.ds-ask")
        asked.get_by_label("Название облика").fill(name)
        asked.get_by_role("button", name="Создать").click()
        expect(asked).to_have_count(0)
        expect(self.rack.locator('[aria-pressed="true"] b')).to_have_text(name)
        expect(self.sheet.locator(".k-panel-head small")).to_have_text(re.compile("^есть 0 из"))

    def marks(self):
        """What the review board keeps of this project: the file → its mark and the words."""
        said = review_board._load_verdicts(self.companion.parent, self.project)
        return {k: (v["verdict"], v["comment"]) for k, v in said.items() if v["verdict"]}

    def rows(self):
        """The files in the window «В карточку вещи»: what each of them is and what will become of it."""
        return self.window.locator(".pk-file").evaluate_all("""all => all.map(r => [r.querySelector('.pk-file-n').firstChild.textContent, r.querySelector('select').selectedOptions[0].textContent,
            r.querySelector('.pk-fate').textContent, r.querySelector('input').checked])""")

    @property
    def window(self):
        return self.page.locator("dialog.pk-dialog")

    def save(self, press="Сохранить", asks=True):
        if asks:   # whose a file is he is asked once
            self.window.get_by_label("Мой").check()
        self.window.get_by_role("button", name=press, exact=True).click()
        expect(self.window).to_have_count(0, timeout=20000)

    def files(self):
        return {p.relative_to(self.product).as_posix(): p.read_bytes() for p in self.product.rglob("*") if p.is_file()}

    def run(self, script):
        return self.frame.locator("html").evaluate(script)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--autoplay-policy=no-user-gesture-required"])
        yield browser
        browser.close()


@pytest.fixture
def stand(browser, tmp_path):
    files = {"AGENTS.md": b"Rules.\n", **project_files()}
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", tmp_path / "companion", files) as (page, project):
        describe(tmp_path / "companion")
        page.reload()
        open_project(page, project)
        made = Stand(page, tmp_path / "product", tmp_path / "companion", project)
        made.open()
        expect(made.cards).to_have_count(2)
        yield made
        assert made.files() == files, "the project stays as it was"


def test_a_shelf_for_every_kind_with_what_is_missing(stand):
    expect(stand.page.locator(".tv-mode").filter(has_text=re.compile("^(Персонажи|Предметы|Звуки|Уровни)$"))).to_have_count(4)
    expect(stand.card("Кот").locator(".ds-lacks")).to_have_text("Осталось: Собрано в движке")
    expect(stand.card("Аня").locator(".ds-lacks")).to_have_text("Осталось: Скелет, Собрано в движке")
    assert stand.card("Кот").locator("img").evaluate("i => i.decode().then(() => i.naturalWidth)") > 0
    stand.shelf("Предметы")
    expect(stand.cards).to_have_count(2)
    expect(stand.card("Кувшин").locator(".ds-card-said")).to_have_text("Не начат")
    search = stand.frame.get_by_label("Найти по имени")
    search.fill("чаш")
    expect(stand.cards).to_have_count(1)
    expect(stand.card("Чашка")).to_be_visible()
    search.fill("нет такого")
    expect(stand.frame.locator(".ds-none")).to_have_text("Под этот отбор ничего не подходит.")
    search.fill("")
    stand.button("В работе").click()
    expect(stand.cards).to_have_count(0)
    stand.button("Не начаты").click()
    expect(stand.cards).to_have_count(2)
    # The filter stays with him, another kind is searched anew.
    stand.shelf("Персонажи")
    expect(stand.cards).to_have_count(0)
    stand.button("Все").click()
    expect(stand.cards).to_have_count(2)


def test_a_thing_is_seen_whole_and_turned(stand):
    stand.dossier("Кот")
    expect(stand.frame.locator(".ds-under")).to_contain_text("art/cat/card.json")
    expect(stand.frame.locator(".ds-under")).to_contain_text("Осталось: Собрано в движке")
    assert stand.frame.locator(".ds-step").count() >= 5
    expect(stand.frame.locator(".ds-scene canvas")).to_be_visible(timeout=30000)
    sides = stand.frame.locator(".ds-side")
    expect(sides.locator("img")).to_have_count(4, timeout=30000)
    expect(sides).to_have_text(["Фас", "Профиль", "Спина", "Крупный план"])
    seen = sides.locator("img").evaluate_all("all => Promise.all(all.map(i => i.decode().then(() => i.src)))")
    assert len(set(seen)) == 4, "four different pictures of the model itself"
    sides.filter(has_text="Спина").click()
    expect(sides.filter(has_text="Спина")).to_have_attribute("aria-pressed", "true")
    # Once he turns the model himself no side is said to be shown.
    box = stand.frame.locator(".ds-scene canvas").bounding_box()
    stand.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    stand.page.mouse.down()
    stand.page.mouse.move(box["x"] + box["width"] / 2 + 90, box["y"] + box["height"] / 2, steps=5)
    stand.page.mouse.up()
    expect(sides.filter(has_text="Спина")).to_have_attribute("aria-pressed", "false")
    colour = stand.frame.locator(".ds-colour").first
    stand.run("() => { navigator.clipboard.writeText = async t => { window.copied = t; }; }")   # his own clipboard is left alone
    colour.click()
    expect(stand.frame.locator(".cx-toast")).to_contain_text("Скопировано: #")
    copied = stand.run("() => window.copied")
    assert all(abs(int(copied[i:i + 2], 16) - true) < 8 for i, true in ((1, 200), (3, 120), (5, 60))), f"{copied}: the colour of its front view"
    # Its recording is heard on the spot.
    expect(stand.frame.locator(".ds-track")).to_have_count(1)


def test_the_kit_names_every_part_and_opens_its_files(stand):
    stand.dossier("Кот")
    stand.button("Комплект 7 из 8").click()
    expect(stand.kit).to_be_visible()
    expect(stand.frame.locator('[aria-label="Как выглядит"]')).to_be_hidden()
    expect(stand.part("Скелет").locator("small").first).to_have_text("внутри модели")
    expect(stand.part("Собрано в движке").locator("small").first).to_have_text("не хватает")
    expect(stand.part("Металл").locator("small").first).to_have_text("нет, можно без этого")
    stand.part("Вид спереди").locator(".ds-file").click()
    window = stand.page.locator('[role="dialog"]').filter(has_text="front.png")
    expect(window).to_be_visible()
    stand.page.keyboard.press("Escape")
    expect(window).to_be_hidden()
    # The tab is his: another thing opens on it too.
    stand.frame.locator(".ds-back").click()
    stand.dossier("Аня")
    expect(stand.kit).to_be_visible()
    # A part that is missing leads to the step that makes it.
    stand.part("Скелет").get_by_role("button", name="К шагу").click()
    expect(stand.page.locator(".cv-tp-h h2")).to_contain_text("Аня")


def test_the_text_is_read_by_its_headings_and_a_field_is_corrected(stand):
    stand.page.set_viewport_size({"width": 1000, "height": 640})
    stand.dossier("Кот")
    chips = stand.frame.locator(".ds-section")
    expect(chips).to_have_text(["История", "Характер и привычки", "Отношения", "Тело и способности", "Файлы"])
    expect(stand.frame.locator('.ds-section[aria-current="true"]')).to_have_text("История")
    # A real wheel goes past the model, though it is as wide as the window, and the heading he reads under stands out.
    expect(stand.frame.locator(".ds-side img")).to_have_count(4, timeout=30000)
    canvas = stand.frame.locator(".ds-scene canvas")
    canvas.scroll_into_view_if_needed()
    box, before = canvas.bounding_box(), stand.run("() => scrollY")
    stand.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    stand.page.mouse.wheel(0, 60)
    expect(stand.frame.locator(".vw-wheel-hint")).to_contain_text("Нажмите на модель")
    _until(stand, lambda: stand.run("() => scrollY") > before, "the page goes with the wheel")
    stand.page.wait_for_timeout(300)   # it goes there smoothly
    # Once he has pressed on it the wheel is the model's, until the pointer leaves.
    stand.page.mouse.down()
    stand.page.mouse.up()
    expect(stand.frame.locator(".vw-wheel-hint")).to_have_count(0)
    stood = stand.run("() => scrollY")
    stand.page.mouse.wheel(0, 200)
    stand.page.wait_for_timeout(300)
    assert stand.run("() => scrollY") == stood, "the model takes the wheel"
    stand.page.mouse.move(box["x"] + box["width"] / 2, 20)
    for _ in range(30):
        stand.page.mouse.move(500, 400)
        stand.page.mouse.wheel(0, 400)
        stand.page.wait_for_timeout(40)
    expect(stand.frame.locator('.ds-section[aria-current="true"]')).to_have_text("Файлы")
    chips.filter(has_text="История").click()
    expect(stand.frame.locator('.ds-section[aria-current="true"]')).to_have_text("История")
    expect(stand.frame.locator('[data-section="История"]')).to_be_in_viewport()

    field = stand.frame.locator('[data-field="personality"]')
    field.hover()
    field.get_by_role("button", name="Изменить: Характер").click()
    typed = field.locator("textarea, input").first
    typed.fill("ленивый\nхитрый")
    # What is typed is not lost on the way back.
    for way in (stand.frame.locator(".ds-back"), stand.button("Карточка вещи"), stand.frame.locator(".ds-step").first, stand.page.locator(".tv-mode", has_text="Предметы")):
        assert stand.leaving(way.click, stay=True) == LEFT, "asked once, whichever way he goes"
        expect(typed).to_have_value("ленивый\nхитрый")
        expect(stand.page.locator(".tv-mode", has_text="Персонажи")).to_have_attribute("aria-pressed", "true")
    field.get_by_role("button", name="Сохранить").click()
    expect(field).to_contain_text("ваша правка")
    expect(field).to_contain_text("хитрый")
    stand.page.locator('[data-act="refresh"]').first.click()
    stand.page.wait_for_timeout(700)
    expect(field).to_contain_text("хитрый")
    expect(stand.title).to_have_text("Кот")


LONG = {"habits": ["спит на окне"], "wants": ["рыбу"], "voice": "низкий", "haunts": ["кухня"], "passport": [{"key": "eyes", "value": "зелёные"}], "senses": ["шорох"], "summary": "Хозяин дома"}


def _shot(page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


def _row(stand):
    """How the row of headings stands: how far it is moved, how far it may be, which triangles are seen."""
    return stand.frame.locator(".ds-sections").evaluate("""row => ({ at: Math.round(row.scrollLeft), most: row.scrollWidth - row.clientWidth,
        ends: [...row.parentNode.querySelectorAll('.k-slide-end:not([hidden])')].map(b => b.className.includes('is-left') ? 'left' : 'right') })""")


def test_a_long_row_of_headings_is_dragged_and_moved_on_by_its_triangles(stand):
    for field, value in LONG.items():
        cards.set_field(stand.companion, "owner", "hero:cat", field, value)
    stand.page.set_viewport_size({"width": 1000, "height": 850})
    stand.dossier("Кот")
    row, page = stand.frame.locator(".ds-sections"), stand.page
    _until(stand, lambda: _row(stand)["ends"] == ["right"] and _row(stand)["most"] > 100, "at the start there is more only to the right")
    _shot(page, "stamp_row_start")
    stand.frame.get_by_role("button", name="Разделы: правее", include_hidden=True).click()
    _until(stand, lambda: "left" in _row(stand)["ends"], "after a press there is something to the left")
    stand.frame.get_by_role("button", name="Разделы: левее", include_hidden=True).click()
    _until(stand, lambda: _row(stand)["at"] == 0, "and back")
    stood = page.evaluate("() => document.querySelector('.tv-shop-frame').contentWindow.scrollY")
    box = row.bounding_box()
    page.mouse.move(box["x"] + box["width"] - 90, box["y"] + box["height"] / 2)
    page.mouse.down()
    for step in range(1, 11):
        page.mouse.move(box["x"] + box["width"] - 90 - step * 30, box["y"] + box["height"] / 2)
    held = _row(stand)
    page.wait_for_timeout(150)
    page.mouse.up()
    assert abs(held["at"] - min(300, held["most"])) <= 2, f"the row goes with the hand: {held}"
    page.wait_for_timeout(300)
    assert page.evaluate("() => document.querySelector('.tv-shop-frame').contentWindow.scrollY") == stood, "the button he dragged by was not pressed"
    row.evaluate("row => { row.scrollLeft = row.scrollWidth; }")
    _until(stand, lambda: _row(stand)["ends"] == ["left"], "at the end there is more only to the left")
    # A heading chosen by the keyboard is not left under a triangle.
    names = stand.frame.locator(".ds-section")
    names.last.focus()
    for i in range(names.count() - 2, -1, -1):
        page.keyboard.press("Shift+Tab")
        _until(stand, lambda: names.nth(i).evaluate("""b => {
            const r = b.getBoundingClientRect(), end = way => b.closest('.k-slide').querySelector(`.k-slide-end.is-${way}:not([hidden])`)?.getBoundingClientRect();
            const long = r.width + 80 > b.closest('.k-slide-row').clientWidth;   // in a wide font one heading may be longer than the whole row: its beginning is seen
            return document.activeElement === b && (!end('left') || r.left >= end('left').right - 26) && (long || !end('right') || r.right <= end('right').left + 26); }"""), f"heading {i} is clear of the triangles")
    row.evaluate("row => { row.scrollLeft = row.scrollWidth; }")
    last = stand.frame.locator(".ds-section").last
    last.click()
    expect(last).to_have_attribute("aria-current", "true")
    page.wait_for_timeout(1000)   # the page goes there smoothly
    stand.frame.locator(".ds-app").evaluate("() => scrollTo(0, 0)")
    expect(stand.frame.locator(".ds-section").first).to_have_attribute("aria-current", "true")
    _until(stand, lambda: _row(stand)["at"] < 40, "the row goes along with what is read")
    page.set_viewport_size({"width": 1600, "height": 950})
    _until(stand, lambda: _row(stand)["most"] > 1 or _row(stand)["ends"] == [], "a row that fits has no triangles")


def test_the_stamp_is_changed_by_a_press_and_an_agent_answers_it(stand):
    file = stand.product / "art/cat/card.json"
    before = file.read_bytes()
    stand.dossier("Кот")
    page, press, menu = stand.page, stand.frame.locator(".ds-stamp-press"), stand.frame.get_by_role("dialog", name="Сменить печать")
    expect(press).to_have_text("Черновик")
    _shot(page, "stamp_draft")
    press.click()
    expect(menu.locator('[aria-current="true"]')).to_contain_text("Черновик")
    expect(menu.locator('[aria-current="true"]')).to_be_focused()
    _shot(page, "stamp_menu")
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(press).to_be_focused()
    press.click()
    menu.get_by_role("button", name=re.compile("^Утверждено")).click()
    expect(menu).to_be_hidden()
    expect(press).to_have_text("Утверждено")
    page.wait_for_timeout(400)
    _shot(page, "stamp_good")
    assert conveyor_stamp(stand)["value"] == "approved"
    press.click()
    expect(menu.locator('[aria-current="true"]')).to_have_text(re.compile("^Утверждено"))
    expect(menu.locator('[aria-current="true"]')).to_be_focused()
    menu.get_by_role("button", name=re.compile("^На доработку")).click()
    words = menu.get_by_label("Что поправить")
    expect(words).to_be_focused()
    words.fill("Глаза темнее, хвост короче")
    _shot(page, "stamp_ask")
    stand.title.click()   # a press beside shuts it, what is typed is not lost
    expect(menu).to_be_hidden()
    press.click()
    menu.get_by_role("button", name=re.compile("^На доработку")).click()
    expect(words).to_have_value("Глаза темнее, хвост короче")
    menu.get_by_role("button", name="Поставить печать").click()
    expect(press).to_have_text("На доработку")
    expect(stand.frame.locator(".ds-stamp-told")).to_contain_text("Что поправить: Глаза темнее, хвост короче")
    page.wait_for_timeout(400)
    _shot(page, "stamp_redo")
    cards.set_field(stand.companion, "agent:scout", "hero:cat", "status", "review", note="Хвост короче на треть, глаза темнее")
    page.locator('[data-act="refresh"]').first.click()
    expect(press).to_have_text("Ждёт решения")
    expect(stand.frame.locator(".ds-stamp-told")).to_contain_text("Вы просили: Глаза темнее, хвост короче")
    _shot(page, "stamp_answer")
    press.click()
    menu.get_by_role("button", name="Вернуть как в файле: Черновик").click()
    expect(press).to_have_text("Черновик")
    expect(stand.frame.locator(".ds-stamp-told")).to_be_hidden()
    assert file.read_bytes() == before, "the card of the project is not written"


def test_a_stamp_that_was_not_kept_says_so_and_a_shelf_shows_what_is_decided(stand):
    stand.dossier("Кот")
    page, press, menu = stand.page, stand.frame.locator(".ds-stamp-press"), stand.frame.get_by_role("dialog", name="Сменить печать")
    page.route("**/conveyor/card", lambda r: r.fulfill(status=409, json={"detail": "Журнал занят, попробуйте ещё раз"}) if r.request.method == "POST" else r.continue_())
    press.click()
    menu.get_by_role("button", name=re.compile("^Отложено")).click()
    expect(menu.get_by_role("alert")).to_have_text("Журнал занят, попробуйте ещё раз")
    expect(press).to_have_text("Черновик")
    page.unroute("**/conveyor/card")
    menu.get_by_role("button", name=re.compile("^Утверждено")).click()
    expect(press).to_have_text("Утверждено")
    stand.frame.locator(".ds-back").click()
    expect(stand.card("Кот").locator(".k-stamp")).to_have_text("Утверждено")
    expect(stand.card("Аня").locator(".ds-lacks")).not_to_be_empty()
    expect(stand.card("Аня").locator(".k-stamp")).to_have_count(0)
    page.wait_for_timeout(300)
    _shot(page, "stamp_shelf")


def test_a_stamp_belongs_to_the_thing_it_was_opened_on(stand):
    stand.dossier("Кот")
    page, press, menu = stand.page, stand.frame.locator(".ds-stamp-press"), stand.frame.get_by_role("dialog", name="Сменить печать")
    to_anya = stand.frame.locator('[data-field="relations"]').get_by_role("button", name="Аня")
    asked, held = [], []

    def answer(dialog):
        asked.append(dialog.message)
        dialog.dismiss() if len(asked) == 1 else dialog.accept()
    page.on("dialog", answer)
    press.click()
    menu.get_by_role("button", name=re.compile("^На доработку")).click()
    menu.get_by_label("Что поправить").fill("Хвост короче")
    stand.title.click()
    to_anya.click()     # words typed and not sent are not thrown away without a word
    _until(stand, lambda: len(asked) == 1, "he is asked")
    expect(stand.title).to_have_text("Кот")
    page.route("**/tools/dossier/action*", lambda r: held.append(r) if '"open"' in (r.request.post_data or "") else r.continue_())
    to_anya.click()
    _until(stand, lambda: held, "the next dossier is being read")
    assert len(asked) == 2
    expect(stand.frame.locator(".ds-stamping")).to_be_hidden()   # nothing of the cat to press while Anya is read
    expect(stand.frame.locator(".ds-stamp-told")).to_be_hidden()
    held.pop().continue_()
    page.unroute("**/tools/dossier/action*")
    expect(stand.title).to_have_text("Аня")
    expect(press).to_have_text("Без печати")
    press.click()
    menu.get_by_role("button", name=re.compile("^На доработку")).click()
    expect(menu.get_by_label("Что поправить")).to_have_value("")
    assert conveyor_stamp(stand)["from"] == "file", "the cat has no stamp of his"


def test_a_stamp_being_kept_does_not_lose_its_trouble(stand):
    stand.dossier("Кот")
    page, press, menu, held = stand.page, stand.frame.locator(".ds-stamp-press"), stand.frame.get_by_role("dialog", name="Сменить печать"), []
    page.route("**/conveyor/card", lambda r: held.append(r) if r.request.method == "POST" else r.continue_())
    press.click()
    menu.get_by_role("button", name=re.compile("^Отложено")).click()
    _until(stand, lambda: held, "it is being kept")
    stand.title.click()
    page.keyboard.press("Escape")
    held.pop().fulfill(status=409, json={"detail": "Журнал занят, попробуйте ещё раз"})
    expect(menu.get_by_role("alert")).to_have_text("Журнал занят, попробуйте ещё раз")
    expect(press).to_have_text("Черновик")
    page.unroute("**/conveyor/card")
    menu.get_by_role("button", name=re.compile("^Черновик")).click()     # the same as in the file: now it is his own word
    expect(menu).to_be_hidden()
    _until(stand, lambda: conveyor_stamp(stand).get("by") == "owner", "his word is kept")
    press.click()
    menu.get_by_role("button", name="Убрать мой ответ").click()
    _until(stand, lambda: conveyor_stamp(stand)["from"] == "file", "and taken back")


def test_the_card_on_the_conveyor_keeps_the_words_of_a_stamp(stand):
    cards.take(stand.companion, "owner", "hero:cat")
    cards.set_field(stand.companion, "owner", "hero:cat", "status", "rework", note="хвост короче")
    stand.dossier("Кот")
    page = stand.page
    stand.button("Карточка вещи").click()
    field = page.locator('[data-field="status"]').first
    expect(field).to_contain_text("хвост короче", timeout=20000)
    count = len(cards.card(stand.companion, "hero:cat")["edits"])
    field.get_by_role("button", name="Изменить: Печать").click()
    words = field.get_by_label("Что поправить")
    expect(words).to_have_value("хвост короче")
    _shot(page, "stamp_pencil")
    field.get_by_role("button", name="Сохранить").click()    # nothing is changed: nothing is written
    expect(field.get_by_role("button", name="Изменить: Печать")).to_be_visible()
    assert len(cards.card(stand.companion, "hero:cat")["edits"]) == count and conveyor_stamp(stand)["note"] == "хвост короче"
    field.get_by_role("button", name="Изменить: Печать").click()
    words.fill("хвост короче, уши острее")
    field.get_by_role("button", name="Сохранить").click()
    expect(field.locator(".tc-note")).to_have_text("хвост короче, уши острее")
    field.get_by_role("button", name="Изменить: Печать").click()
    field.locator("select").select_option("hold")
    expect(words).to_be_hidden()
    field.get_by_role("button", name="Сохранить").click()
    _until(stand, lambda: (conveyor_stamp(stand)["value"], conveyor_stamp(stand).get("note")) == ("hold", None), "the words go away with their stamp")
    expect(field.get_by_role("button", name="Изменить: Печать")).to_be_visible()
    expect(field.locator(".tc-note")).to_have_count(0)


def conveyor_stamp(stand):
    return next(f for g in cards.card(stand.companion, "hero:cat")["groups"] for f in g["fields"] if f["id"] == "status")


def test_from_one_dossier_to_another_and_back(stand):
    stand.dossier("Кот")
    stand.frame.locator('[data-field="relations"]').get_by_role("button", name="Аня").click()
    expect(stand.title).to_have_text("Аня")
    expect(stand.frame.locator(".ds-back")).to_have_text("Кот")
    stand.frame.locator(".ds-back").click()
    expect(stand.title).to_have_text("Кот")
    stand.frame.locator(".ds-back").click()
    expect(stand.cards).to_have_count(2)
    # The page opens where he left it.
    stand.dossier("Аня")
    stand.page.reload()
    stand.open()
    expect(stand.title).to_have_text("Аня")


def test_a_thing_is_taken_into_work_and_a_new_one_is_added(stand):
    stand.shelf("Предметы")
    stand.dossier("Чашка")
    expect(stand.frame.locator(".ds-scene img")).to_be_visible()
    expect(stand.frame.locator(".ds-nomodel")).to_have_text("Модели пока нет")
    expect(stand.frame.locator(".ds-step")).to_have_count(0)
    stand.button("Взять в работу").click()
    expect(stand.frame.locator(".ds-step").first).to_be_visible(timeout=15000)
    expect(stand.title).to_have_text("Чашка")
    stand.frame.locator(".ds-back").click()
    expect(stand.card("Чашка").locator(".ds-card-said")).to_contain_text("Готово")
    stand.button("Добавить: предмет").click()
    stand.frame.get_by_role("textbox", name="Имя").fill("Лампа")
    stand.page.keyboard.press("Enter")
    expect(stand.title).to_have_text("Лампа")
    stand.frame.locator(".ds-back").click()
    expect(stand.cards).to_have_count(3)
    # Another look of the same thing is a dossier of its own that leads back to the first.
    stand.shelf("Персонажи")
    stand.dossier("Кот")
    stand.button("+ Новый облик").click()
    stand.frame.get_by_label("Название облика").fill("Кот в плаще")
    stand.button("Создать").click()
    expect(stand.title).to_have_text("Кот в плаще")
    expect(stand.frame.locator(".tc-base")).to_contain_text("Кот")
    stand.frame.locator(".ds-back").click()
    expect(stand.title).to_have_text("Кот")


def test_every_kind_has_a_shelf_and_a_new_thing_goes_to_the_one_that_is_open(stand):
    row = stand.page.locator(".tv-mode")
    expect(row).to_have_count(7)
    expect(row.last).to_have_text("Ещё ▾")
    stand.shelf("Тексты")
    expect(row.last).to_have_text("Тексты ▾")
    expect(stand.frame.locator(".ds-none")).to_contain_text("Здесь пока пусто")
    # A press inside the tool shuts the list as a press beside it does.
    row.last.click()
    expect(stand.page.get_by_role("menuitem", name="Системы", exact=True)).to_be_visible()
    stand.frame.locator(".ds-none").click()
    expect(stand.page.get_by_role("menuitem", name="Системы", exact=True)).to_be_hidden()
    # A search that finds nothing neither moves the shelves nor changes what «Добавить» makes.
    stand.shelf("Предметы")
    stand.frame.get_by_label("Найти по имени").fill("нет такого")
    expect(stand.cards).to_have_count(0)
    expect(row).to_have_count(7)
    expect(stand.page.locator(".tv-mode", has_text="Предметы")).to_have_attribute("aria-pressed", "true")
    stand.button("Добавить: предмет").click()
    stand.frame.get_by_role("textbox", name="Имя").fill("Лампа")
    stand.page.keyboard.press("Enter")
    expect(stand.title).to_have_text("Лампа")
    assert [t["kind"] for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Лампа"] == ["prop"]


def test_a_long_shelf_is_read_on_and_he_comes_back_to_his_place(stand):
    for i in range(130):
        conveyor.add_thing(stand.companion, "owner", "prop", f"Коробка {i:03}")
    stand.shelf("Предметы")
    expect(stand.cards).to_have_count(60)
    more = stand.frame.get_by_role("button", name=re.compile("^Показать ещё"))
    more.dblclick()
    expect(stand.cards).to_have_count(120)
    names = stand.frame.locator(".ds-card-name").all_text_contents()
    assert len(set(names)) == 120, "pressed twice, brought once"
    expect(stand.cards.nth(110).locator(".ds-lacks")).to_contain_text("Осталось")
    stand.dossier(names[110])
    stand.frame.locator(".ds-back").click()
    expect(stand.cards).to_have_count(120)
    stand.page.wait_for_timeout(600)
    expect(stand.cards).to_have_count(120)
    expect(stand.card(names[110])).to_be_in_viewport()


def test_a_late_answer_does_not_touch_the_thing_he_has_gone_on_to(stand):
    held = []
    stand.page.route("**/conveyor/card", lambda route: held.append(route))
    stand.dossier("Кот")
    field = stand.frame.locator('[data-field="personality"]')
    field.hover()
    field.get_by_role("button", name="Изменить: Характер").click()
    field.locator("textarea, input").first.fill("храбрый")
    field.get_by_role("button", name="Сохранить").click()
    stand.page.wait_for_timeout(200)
    assert len(held) == 1
    assert stand.leaving(stand.frame.locator(".ds-back").click, stay=False) == LEFT
    stand.dossier("Аня")
    held[0].continue_()
    stand.page.wait_for_timeout(1200)
    expect(stand.title).to_have_text("Аня")
    expect(stand.frame.locator(".ds-text")).not_to_contain_text("храбрый")
    # What he had pressed is saved all the same, and the buttons of this thing work.
    stand.page.unroute("**/conveyor/card")
    stand.button("+ Новый облик").click()
    look = stand.frame.get_by_label("Название облика")
    look.fill("Аня в шляпе")
    stand.page.locator('[data-act="refresh"]').first.click()
    stand.page.wait_for_timeout(900)
    expect(look).to_have_value("Аня в шляпе")
    assert stand.leaving(stand.frame.locator(".ds-back").click, stay=False) == LEFT
    stand.dossier("Кот")
    expect(stand.frame.locator('[data-field="personality"]')).to_contain_text("храбрый")


def test_a_file_written_anew_is_shown_and_a_picture_opens_from_the_keyboard(stand):
    model, facts = stand.product / "art/girl/models/girl.glb", stand.frame.locator(".k-model-facts")
    was = model.read_bytes()
    stand.dossier("Аня")
    stand.page.locator('[data-act="refresh"]').first.click()   # while the model is still on its way
    expect(stand.frame.locator(".ds-side img")).to_have_count(4, timeout=30000)
    expect(facts).to_be_visible()
    before, bones = facts.text_content(), stand.frame.locator(".ds-scene").get_by_role("button", name="Кости")
    expect(bones).to_be_hidden()
    assert was == bare_model()
    model.write_bytes((stand.product / "art/cat/models/cat.glb").read_bytes())
    try:
        stand.page.locator('[data-act="refresh"]').first.click()
        expect(bones).to_be_visible(timeout=30000)
        assert before
    finally:
        model.write_bytes(was)
    stand.frame.locator(".ds-back").click()
    stand.shelf("Предметы")
    stand.dossier("Чашка")
    picture = stand.frame.get_by_role("button", name="Чашка", exact=True)
    picture.focus()
    stand.page.keyboard.press("Enter")
    expect(stand.page.locator('[role="dialog"]').filter(has_text="a.png")).to_be_visible()


def _picture(red, side=4):
    return png_bytes(side, side, lambda x, y: (red, 90, 40))


def _seen(shot, colour, near=6):
    """How many points of a picture of the screen have this colour."""
    with Image.open(BytesIO(shot)) as image:
        return sum(n for n, c in image.convert("RGB").getcolors(1 << 24) if max(abs(a - b) for a, b in zip(c, colour)) <= near)


def test_the_maps_of_a_material_are_seen_on_the_model(stand):
    stand.materials("Аня")
    maps, channels, canvas = stand.frame.get_by_role("region", name="Карты материала"), stand.frame.locator(".ds-channels"), stand.frame.locator(".ds-mats .ds-scene canvas")
    expect(canvas).to_be_visible(timeout=30000)
    expect(maps.locator(".k-panel-head small")).to_have_text("есть 2 из 7")
    # The model has a colour of its own, the files are beside it: he chooses which to look at.
    expect(stand.tile("Цвет")).to_contain_text("внутри модели")
    expect(stand.tile("Рельеф")).to_contain_text("girl_normal.png")
    expect(stand.tile("Металл")).to_contain_text("нет")
    assert channels.get_by_role("button").all_text_contents() == ["Полный материал", "Цвет", "Развёртка", "Глина", "Сетка"]
    stand.button("Из файлов").click()
    expect(channels.get_by_role("button")).to_have_text(["Полный материал", "Цвет", "Рельеф", "Развёртка", "Глина", "Сетка"])
    expect(stand.tile("Цвет")).to_contain_text("girl_basecolor.png")
    expect(stand.tile("Цвет")).to_contain_text("8 px")
    # A press on a map shows it on the model as it is written, without light and shade.
    assert _seen(canvas.screenshot(), (200, 120, 60)) < 200
    stand.tile("Цвет").locator("button.ds-tile-pic").click()
    expect(channels.get_by_role("button", name="Цвет")).to_have_attribute("aria-pressed", "true")
    stand.page.wait_for_timeout(300)
    assert _seen(canvas.screenshot(), (200, 120, 60)) > 2000
    channels.get_by_role("button", name="Развёртка").click()
    expect(stand.tile("Цвет").locator("button.ds-tile-pic")).to_have_attribute("aria-pressed", "false")
    stand.page.wait_for_timeout(300)
    assert _seen(canvas.screenshot(), (200, 120, 60)) < 200
    # Back at the text the model is as it was made, and its sides are photographed from it.
    stand.turn("text")
    expect(stand.frame.locator(".ds-side img")).to_have_count(4, timeout=30000)
    stand.turn("mats")
    expect(channels.get_by_role("button", name="Полный материал")).to_have_attribute("aria-pressed", "true")
    # A sound has neither maps nor sides.
    stand.frame.locator(".ds-back").click()
    stand.shelf("Звуки")
    stand.dossier("Погоня")
    expect(stand.frame.locator(".ds-text")).to_be_visible()
    expect(stand.frame.locator('.ds-turn [data-id="mats"]')).to_be_hidden()


def test_a_map_out_of_a_file_lies_on_the_model_as_its_own_does(stand):
    """The model takes only the right half of its picture: the same picture out of a file must not show the left one."""
    halves = png_bytes(64, 64, lambda x, y: (210, 40, 40) if x < 32 else (40, 70, 200))
    files = {stand.product / f"art/girl/{rel}": data for rel, data in
             (("models/girl.glb", bare_model(halves, {"scale": [.5, 1], "offset": [.5, 0]})), ("textures/girl_basecolor.png", halves))}
    were = {path: path.read_bytes() for path in files}
    for path, data in files.items():
        path.write_bytes(data)
    stand.materials("Аня")
    canvas, seen = stand.frame.locator(".ds-mats .ds-scene canvas"), []
    expect(canvas).to_be_visible(timeout=30000)
    for source in ("Из модели", "Из файлов"):
        stand.button(source).click()
        stand.frame.locator(".ds-channels").get_by_role("button", name="Цвет").click()
        expect(stand.tile("Цвет")).to_contain_text("внутри модели" if source == "Из модели" else "girl_basecolor.png")
        stand.page.wait_for_timeout(400)
        shot = canvas.screenshot()
        seen.append((_seen(shot, (40, 70, 200)) > 2000, _seen(shot, (210, 40, 40))))
    for path, data in were.items():
        path.write_bytes(data)
    assert seen == [(True, 0), (True, 0)]


def test_files_dropped_on_the_page_find_their_places_and_are_kept_in_the_card(stand):
    stand.materials("Аня")
    stand.drop(".ds-drop", ("girl_basecolor.png", png_bytes(8, 8, lambda x, y: (200, 120, 60))), ("girl_normal.png", _picture(1)), ("girl_rough.png", _picture(2)), ("girl_top.png", _picture(3)), ("IMG_0412.png", _picture(4)))
    expect(stand.window.locator(".pk-file")).to_have_count(5, timeout=20000)
    expect(stand.window.locator(".pk-thing b")).to_have_text("Аня")
    assert stand.rows() == [["girl_basecolor.png", "Карта цвета", "вместо прежнего", True], ["girl_normal.png", "Карта нормалей", "вместо прежнего", True],
                            ["girl_rough.png", "Карта шероховатости", "новый", True], ["girl_top.png", "Вид сверху", "новый", True], ["IMG_0412.png", "— что это —", "не узнан по имени: выберите, что это", False]]
    expect(stand.window.locator(".pk-sec h4 .cx-muted").first).to_have_text("узнано по имени 4 из 5 · вместо прежних 2 · 2 новых")
    stand.save()
    expect(stand.frame.get_by_role("region", name="Карты материала").locator(".k-panel-head small")).to_have_text("есть 3 из 7")
    expect(stand.tile("Шероховатость")).to_contain_text("4 px")
    girl = next(t for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Аня")
    kept = packages.manifest(stand.companion, girl["id"], 1)["files"]
    assert sorted(f["role"] for f in kept) == ["maps.basecolor", "maps.normal", "maps.roughness", "view.top"]
    # The same file once more is told to be there already, though its name alone would say nothing (a rough sketch is called so too),
    # and the place he has dropped a file on goes before its name.
    stand.drop(".ds-drop", ("girl_rough.png", _picture(2)))
    expect(stand.window.locator(".pk-fate")).to_have_text("такой же файл у вещи уже есть", timeout=20000)
    assert stand.rows()[0][1] == "Карта шероховатости"
    stand.window.get_by_role("button", name="Отмена").click()
    expect(stand.window).to_have_count(0)
    stand.drop('.ds-tile[data-id="ao"]', ("girl_rough.png", _picture(9)))
    expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
    assert stand.rows() == [["girl_rough.png", "Карта затенения", "новый", True]]
    stand.window.get_by_role("button", name="Отмена").click()
    expect(stand.window).to_have_count(0)
    # One more map later joins those that wait for his decision; told to, it stands alone.
    stand.drop(".ds-drop", ("girl_metallic.png", _picture(11)))
    add = stand.window.get_by_label("Добавить к варианту 1, который ждёт решения: 4 файла")
    expect(add).to_be_checked(timeout=20000)
    stand.window.get_by_label("Шаг").select_option("concept")
    expect(add).to_be_hidden()
    stand.window.get_by_label("Шаг").select_option("textures")
    add.uncheck()
    expect(stand.window.locator(".pk-step .pk-hint")).to_have_text("Здесь уже ждёт решения вариант 1. Новый его заменит.")
    add.check()
    expect(stand.window.locator(".pk-step .pk-hint")).to_be_hidden()
    stand.save()
    expect(stand.frame.get_by_role("region", name="Карты материала").locator(".k-panel-head small")).to_have_text("есть 4 из 7")
    # On the shelf nobody knows whose the file is, and the page stays.
    stand.frame.locator(".ds-back").click()
    stand.drop(".ds-shelf", ("a.png", _picture(5)))
    expect(stand.frame.locator(".cx-toast")).to_contain_text("Откройте вещь")
    expect(stand.cards).to_have_count(2)


def test_what_the_character_puts_on_takes_maps_of_its_own(stand):
    stand.materials("Кот")
    worn = stand.frame.get_by_role("region", name="Снимаемые вещи")
    cap, bag = worn.locator('[data-name="Кепка"]'), worn.locator('[data-name="Рюкзак"]')
    expect(worn.locator(".k-panel-head small")).to_have_text("с файлами 1 из 2")
    expect(cap).to_contain_text("красная, с козырьком")
    expect(cap.locator(".ds-meter")).to_have_text("карт 2 из 7")
    expect(bag).to_contain_text("модели нет")
    with stand.page.expect_file_chooser() as chosen:
        cap.get_by_role("button", name="Добавить файлы: Кепка").click()
    folder = stand.companion.parent / "mine"
    folder.mkdir()
    (folder / "cap_roughness.png").write_bytes(_picture(7))
    chosen.value.set_files(str(folder / "cap_roughness.png"))
    expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
    assert stand.rows() == [["cap_roughness.png", "Снимаемая вещь: шероховатость", "новый", True]]
    expect(stand.window.get_by_label("Имя файла cap_roughness.png")).to_have_value("Кепка")
    stand.save()
    expect(cap.locator(".ds-meter")).to_have_text("карт 3 из 7")
    expect(bag.locator(".ds-meter")).to_have_text("карт 0 из 7")
    expect(stand.tile("Шероховатость")).to_contain_text("нет")


def test_two_things_may_wear_the_same_map_and_neither_is_the_character(stand):
    stand.materials("Кот")
    for name in ("Кепка", "Рюкзак"):
        stand.drop(f'[data-name="{name}"]', ("flat_metallic.png", _picture(3)))
        expect(stand.window.locator(".pk-fate")).to_have_text("новый", timeout=20000)
        expect(stand.window.locator(".pk-step .pk-hint")).to_contain_text("сам шаг останется как есть")
        stand.save(asks=name == "Кепка")
    worn = stand.frame.get_by_role("region", name="Снимаемые вещи")
    expect(worn.locator('[data-name="Рюкзак"] .ds-meter')).to_have_text("карт 1 из 7")
    expect(worn.locator('[data-name="Кепка"] .ds-meter')).to_have_text("карт 3 из 7")
    expect(stand.tile("Металл")).to_contain_text("нет")
    # Told by hand to be of a thing that is worn, a file is asked whose it is.
    stand.drop(".ds-drop", ("photo.png", _picture(8)))
    pick = stand.window.get_by_label("Что это: photo.png")
    pick.select_option(label="Снимаемая вещь: цвет", timeout=20000)
    expect(stand.window.locator(".pk-fate")).to_have_text("чьё это: впишите имя вещи")
    stand.window.get_by_label("Мой").check()
    stand.window.get_by_role("button", name="Сохранить", exact=True).click()
    expect(stand.window.locator(".pk-error")).to_contain_text("Впишите, что это за вещь на персонаже: photo.png")
    stand.window.get_by_label("Имя файла photo.png").fill("Шарф")
    stand.window.get_by_role("button", name="Сохранить", exact=True).click()
    expect(stand.window).to_have_count(0, timeout=20000)
    expect(stand.frame.get_by_role("region", name="Нет в карточке").locator('[data-name="Шарф"] .ds-meter')).to_have_text("карт 1 из 7")


def test_a_slow_answer_loses_neither_the_files_nor_what_waits(stand):
    stand.materials("Аня")
    held, slow = [], lambda route: held.append(route)  # noqa: E731
    # The list of the things is still being read: he cannot press past it, and the files are taken when it has come.
    stand.page.route("**/conveyor", slow)
    stand.drop(".ds-drop", ("girl_metallic.png", _picture(11)))
    expect(stand.window).to_be_visible()
    expect(stand.window.get_by_role("button", name="+ С компьютера")).to_be_disabled()
    stand.page.wait_for_timeout(300)
    held.pop().continue_()
    stand.page.unroute("**/conveyor")
    expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
    stand.save()
    girl = next(t for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Аня")
    kept = lambda n: sorted(f["role"] for f in packages.manifest(stand.companion, girl["id"], n)["files"])  # noqa: E731
    reads = re.compile(r"/conveyor/things/[^/]+/packages$")
    # What waits is not read yet, or cannot be read: it is not thrown away.
    for n, (name, red, answer) in enumerate((("girl_ao.png", 12, lambda r: r.continue_()), ("girl_height.png", 13, lambda r: r.fulfill(status=500, json={"detail": "диск занят"}))), 2):
        stand.page.route(reads, lambda r: held.append(r) if r.request.method == "GET" else r.continue_())
        stand.drop(".ds-drop", (name, _picture(red)))
        expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
        stand.window.get_by_label("Мой").check()
        stand.window.get_by_role("button", name="Сохранить", exact=True).click()
        stand.page.wait_for_timeout(400)
        assert held and not (stand.companion / f"packages/{girl['id']}/v{n}").exists(), "nothing is saved before it is known"
        while held:
            answer(held.pop())
        expect(stand.window).to_have_count(0, timeout=20000)
        stand.page.unroute(reads)
    assert kept(3) == ["maps.ao", "maps.height", "maps.metallic"]


def test_the_sides_are_photographed_from_the_model(stand):
    stand.materials("Кот")
    stand.button("Снять с модели").click(timeout=30000)
    expect(stand.window.locator(".pk-file")).to_have_count(3, timeout=30000)
    assert [r[1:3] for r in stand.rows()] == [["Вид спереди", "вместо прежнего"], ["Вид сбоку", "вместо прежнего"], ["Вид сзади", "вместо прежнего"]]
    expect(stand.window.locator(".pk-file-n small").first).to_contain_text("1024")
    # The pictures are made of the model: he is asked whose the model is, not the pictures.
    expect(stand.window.locator(".pk-sec h4").filter(has_text="Чей")).to_have_text("Чей файл cat.glb?")
    assert "made" not in stand.window.get_by_label("Шаг").inner_text()
    stand.save("Сохранить и принять")
    expect(stand.tile("Вид сзади")).to_contain_text("kot_back.png")
    shots = [stand.companion / "packages" / p for p in stand.run("() => [...document.querySelectorAll('.ds-tile-pic img')].map(i => new URL(i.src).searchParams.get('path')).filter(p => /kot_/.test(p))")]
    assert len(shots) == 3


def test_a_card_nobody_has_taken_goes_into_work_with_its_first_files(stand):
    stand.shelf("Предметы")
    stand.dossier("Чашка")
    with stand.page.expect_file_chooser() as chosen:
        stand.button("Добавить файлы").click()
    folder = stand.companion.parent / "mine"
    folder.mkdir()
    (folder / "cup_albedo.png").write_bytes(_picture(8))
    chosen.value.set_files(str(folder / "cup_albedo.png"))
    expect(stand.window.locator(".pk-thing")).to_contain_text("ещё не на конвейере", timeout=20000)
    expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
    # Closed without saving, it leaves the card as it was.
    stand.window.get_by_role("button", name="Отмена").click()
    assert not [t for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Чашка"]
    with stand.page.expect_file_chooser() as chosen:
        stand.button("Добавить файлы").click()
    chosen.value.set_files(str(folder / "cup_albedo.png"))
    expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
    stand.save()
    expect(stand.frame.locator(".ds-step").first).to_be_visible(timeout=15000)
    expect(stand.title).to_have_text("Чашка")
    stand.turn("mats")
    expect(stand.tile("Цвет")).to_contain_text("chashka_basecolor.png")   # a package names its files after the thing


def test_a_melody_is_heard_and_a_room_is_read_across_the_page(stand):
    stand.shelf("Звуки")
    stand.dossier("Погоня")
    track = stand.frame.locator(".ds-track")
    expect(track).to_have_count(1)
    expect(stand.frame.locator('[aria-label="Как выглядит"] .ds-scene')).to_be_hidden()
    track.get_by_role("button").first.click()
    expect(track.get_by_role("button", name="Остановить: chase.wav")).to_have_count(1)
    stand.shelf("Уровни")
    stand.dossier("Кухня")
    expect(stand.frame.locator('[aria-label="Как выглядит"]')).to_be_hidden()
    expect(stand.frame.get_by_role("group", name="Что показать")).to_be_hidden()
    wide = stand.frame.locator(".ds-said").bounding_box()["width"]
    assert wide > stand.frame.locator(".ds-stages").bounding_box()["width"] - 4


def test_the_page_of_a_thing_and_its_dossier_lead_to_each_other(stand):
    stand.dossier("Кот")
    stand.button("Карточка вещи").click()
    expect(stand.page.locator(".cv-tp-h h2")).to_contain_text("Кот")
    stand.page.locator('[data-act="dossier"]').click()
    expect(stand.title).to_have_text("Кот")
    # Opened from elsewhere while the shelf of sounds was the last one, a character stands on his own shelf.
    stand.frame.locator(".ds-back").click()
    stand.shelf("Звуки")
    expect(stand.card("Погоня")).to_be_visible()
    cat = next(t["id"] for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Кот")
    stand.page.evaluate("([p, t]) => window.BBConnected.openThing(p, t)", [stand.project, cat])
    stand.page.locator('[data-act="dossier"]').click()
    expect(stand.title).to_have_text("Кот")
    expect(stand.page.locator('.tv-mode[aria-pressed="true"]')).to_have_text("Персонажи")
    expect(stand.frame.locator(".ds-back")).to_have_text("Персонажи")
    stand.frame.locator(".ds-back").click()
    expect(stand.card("Аня")).to_be_visible()
    expect(stand.cards).to_have_count(2)


def test_a_step_made_in_the_files_takes_his_word(stand):
    cat = next(t for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Кот")
    assert [(s["id"], s["state"], bool(s["takes"])) for s in cat["steps"]][:2] == [("concept", "made", True), ("mesh", "made", True)]
    # Pressed on a step the files closed, both answers were refused: the page did not say which take they are about.
    stand.page.evaluate("([p, t]) => window.BBConnected.openThing(p, t)", [stand.project, cat["id"]])
    page = stand.page.locator(".cv-thingpage")
    steps = page.locator("li [data-act=step]")
    steps.nth(0).click()
    page.get_by_role("button", name="Посмотрел, годится").click()
    steps.nth(0).click()
    expect(page.locator(".cv-done")).to_contain_text("Вы приняли")
    steps.nth(1).click()
    page.get_by_role("button", name="Переделать", exact=True).click()
    page.locator("textarea:visible").fill("Уши тоньше")
    with stand.page.expect_response(re.compile("/steps/mesh$")) as answer:
        page.get_by_role("button", name="Вернуть на переделку").click()
    assert answer.value.ok, answer.value.text()
    now = {s["id"]: s for s in next(t for t in conveyor.state(stand.companion, milestone=False)["things"] if t["id"] == cat["id"])["steps"]}
    assert now["concept"]["state"] == "ok" and now["concept"]["decision"]
    assert now["mesh"]["takes"][-1]["state"] == "rej"


def test_the_looks_of_a_thing_stand_in_a_wardrobe(stand):
    stand.looks("Кот")
    expect(stand.rack.locator("h2")).to_have_text("Гардероб")
    expect(stand.rack.locator(".ds-look-card")).to_have_count(1)
    expect(stand.rack.locator(".ds-look-card")).to_contain_text("Готово 88 %")
    expect(stand.button("Сравнить два")).to_have_count(0)
    chosen = stand.frame.get_by_role("region", name="Выбранный облик")
    expect(chosen.locator("canvas")).to_be_visible(timeout=30000)
    expect(chosen.locator(".ds-call")).to_have_text(["ГоловаКепкане надето"], timeout=30000)   # what can be put on stands beside the model
    expect(chosen.locator(".ds-wear")).to_have_text(["Рюкзакмодели нет"])
    # A name the thing has already is refused where it is typed.
    stand.button("Новый облик").click()
    asked = stand.frame.locator("dialog.ds-ask")
    asked.get_by_label("Название облика").fill("кот")
    asked.get_by_role("button", name="Создать").click()
    expect(asked.get_by_role("alert")).to_contain_text("иначе")
    asked.get_by_role("button", name="Закрыть").click()
    stand.new_look("Кот в плаще")
    look = stand.rack.locator('[aria-pressed="true"]')
    expect(look).to_contain_text("Готово 0 %")
    expect(look).to_contain_text("Черновик")
    expect(stand.frame.locator('.ds-turn [data-id="looks"]')).to_have_text("Облики 2")
    expect(stand.title).to_have_text("Кот")
    # It has nothing yet: the sheet tells an artist what to draw, and a picture dropped on its place goes to the look, not to the cat.
    front = stand.sheet.locator('.is-empty[data-id="front"]')
    expect(front).to_contain_text("Свет ровный")
    stand.drop('.ds-sheet .is-empty[data-id="front"]', ("photo.png", _picture(7)))
    expect(stand.window.locator(".pk-file")).to_have_count(1, timeout=20000)
    expect(stand.window.locator(".pk-thing b")).to_have_text("Кот в плаще")
    assert stand.rows() == [["photo.png", "Вид спереди", "новый", True]]
    stand.save()
    expect(stand.sheet.locator(".k-panel-head small")).to_have_text(re.compile("^есть 1 из"))
    # It has no model yet: what it wears is tried on the body of the cat, and that is said. Its picture is on the sheet.
    expect(chosen.locator("canvas")).to_be_visible(timeout=30000)
    expect(chosen.locator(".ds-fit-told")).to_contain_text("Своей модели у облика пока нет: вещи примеряются на модели «Кот»")
    # What an artist draws beside the views is told by its name.
    stand.drop(".ds-head", ("mat_1.png", _picture(8)), ("plash_detail.png", _picture(9)))
    expect(stand.window.locator(".pk-file")).to_have_count(2, timeout=20000)
    assert [r[1] for r in stand.rows()] == ["Лист для художника: ткань", "Лист для художника: деталь"]
    stand.save()
    expect(stand.sheet.get_by_role("group", name="Ткань и детали").locator("[data-file] b")).to_have_text(["Ткань", "Детали"])
    # The dossier of the look leads back to the thing it is a look of; the model of the cat is on its own page again.
    stand.button("Открыть досье облика").click()
    expect(stand.title).to_have_text("Кот в плаще")
    expect(stand.frame.locator(".ds-said")).to_be_visible()
    stand.frame.locator(".ds-under").get_by_role("button", name="Кот", exact=True).click()
    expect(stand.title).to_have_text("Кот")
    expect(stand.frame.locator(".ds-look .ds-scene canvas")).to_be_visible(timeout=30000)
    things = conveyor.state(stand.companion, milestone=False)["things"]
    assert [len(s["takes"]) for t in things if t["name"] == "Кот" for s in t["steps"]][:2] == [1, 1]


def test_a_picture_of_the_sheet_takes_his_mark_and_the_review_board_knows_it(stand):
    stand.looks("Кот")
    front, side = (stand.sheet.locator(f'[data-file="art/cat/views/{n}.png"]') for n in ("front", "side"))
    front.get_by_role("button", name="Утвердить: Вид спереди").click()
    expect(front.locator(".ds-chip")).to_have_text("Утверждено")
    side.get_by_role("button", name="На доработку: Вид сбоку").click()
    why = side.get_by_label("Что исправить: Вид сбоку")
    expect(why).to_be_focused()
    stand.page.keyboard.type("Хвост короче")
    # Another picture is pressed while the words are not saved yet: both are kept.
    front.get_by_role("button", name="Утвердить: Вид спереди").click()
    expect(front.locator(".ds-chip")).to_have_count(0)
    expect(why).to_have_value("Хвост короче")
    assert stand.marks() == {"product:art/cat/views/side.png": ("rework", "Хвост короче")}
    stand.run("() => { navigator.clipboard.writeText = async t => { window.copied = t; }; }")   # his own clipboard is left alone
    stand.button("Скопировать задание").click()
    expect(stand.frame.locator(".cx-toast")).to_have_text("Задание скопировано")
    told = stand.run("() => window.copied")
    assert "Исправить:\n1. Вид сбоку, side.png. Хвост короче" in told and "- Кепка: красная, с козырьком" in told
    # A mark pressed right after typing takes the words along, without Enter.
    why.press("End")
    stand.page.keyboard.type(" и тоньше")
    side.get_by_role("button", name="Утвердить: Вид сбоку").click()
    expect(side.locator(".ds-chip")).to_have_text("Утверждено")
    assert stand.marks() == {"product:art/cat/views/side.png": ("like", "Хвост короче и тоньше")}
    side.get_by_role("button", name="На доработку: Вид сбоку").click()
    expect(why).to_have_value("Хвост короче и тоньше")
    # Drawn anew after his word, it waits for another one; what he said stays to be read.
    stand.page.wait_for_timeout(1100)
    drawn = stand.product / "art/cat/views/side.png"
    was = drawn.read_bytes()
    drawn.write_bytes(_picture(31))
    stand.page.locator('[data-act="refresh"]').click()
    expect(side.locator(".ds-chip")).to_have_text("Перерисовано, оцените заново", timeout=20000)
    expect(side.locator(".ds-chip")).to_have_attribute("title", "Было сказано: Хвост короче и тоньше")
    side.get_by_role("button", name="Утвердить: Вид сбоку").click()
    expect(side.locator(".ds-chip")).to_have_text("Утверждено")
    assert stand.marks()["product:art/cat/views/side.png"][0] == "like"
    # The whole sheet is one picture to be sent.
    with stand.page.expect_download() as kept:
        stand.button("Сохранить лист картинкой").click()
    assert kept.value.suggested_filename == "kot_list.png"
    sheet = Image.open(kept.value.path()).convert("RGB")
    assert sheet.width == 2000 and sheet.height > 1200
    assert any(all(abs(a - b) < 6 for a, b in zip(sheet.getpixel((x, 700)), (200, 120, 60))) for x in range(0, 2000, 20))
    drawn.write_bytes(was)


def test_two_looks_are_seen_side_by_side(stand):
    stand.looks("Кот")
    stand.new_look("Кот в плаще")
    stand.drop(".ds-head", ("plash.glb", bare_model()), ("plash_front.png", _picture(7)))
    expect(stand.window.locator(".pk-file")).to_have_count(2, timeout=20000)
    stand.save()
    expect(stand.frame.locator(".ds-fitting canvas")).to_be_visible(timeout=30000)
    stand.button("Сравнить два").click()
    expect(stand.duel.locator("canvas")).to_be_visible(timeout=30000)
    expect(stand.frame.locator(".ds-fitting")).to_be_hidden()
    assert [stand.duel.get_by_label(f"{n} облик").input_value() != "" for n in ("Первый", "Второй")] == [True, True]
    row = stand.duel.locator("tbody tr")
    expect(row.first).to_contain_text("Готовность")
    expect(row.filter(has=stand.frame.get_by_text("Рост", exact=True))).to_have_count(0)   # the height is common to both
    # The two stand apart under one camera: there is something on both halves of the window.
    stand.page.wait_for_timeout(1500)
    shot = Image.open(BytesIO(stand.duel.locator("canvas").screenshot())).convert("RGB")
    halves = [shot.crop((int(shot.width * a), int(shot.height * .3), int(shot.width * b), int(shot.height * .7))) for a, b in ((.15, .35), (.65, .85))]
    assert all(len(half.getcolors(200000)) > 30 for half in halves)
    stand.duel.get_by_role("group", name="Что сравнить").get_by_role("button", name="Вид спереди").click()
    expect(stand.duel.locator(".ds-duel-pic img")).to_have_count(2)
    # The same look cannot stand on both sides: the other one gives way.
    first, second = stand.duel.get_by_label("Первый облик"), stand.duel.get_by_label("Второй облик")
    was = first.input_value(), second.input_value()
    held = []
    stand.page.route(lambda url: ".glb" in url, lambda route: held.append(route))
    stand.duel.get_by_role("button", name="Модель").click()
    first.select_option(was[1])
    expect(second).to_have_value(was[0])
    # He is through with it while the first model is still on its way: the second one does not come up beside it afterwards.
    while not held:
        stand.page.wait_for_timeout(50)
    stand.button("Закончить").click()
    expect(stand.duel).to_be_hidden()
    for route in held:
        route.continue_()
    stand.page.unroute_all(behavior="wait")
    expect(stand.frame.locator(".ds-fitting canvas")).to_be_visible(timeout=30000)
    stand.page.wait_for_timeout(2500)
    expect(stand.frame.locator(".ds-fitting .k-model-facts")).not_to_contain_text("Слева")


def test_files_go_to_the_look_that_is_shown_and_to_no_other(stand):
    stand.looks("Кот")
    stand.new_look("Кот в плаще")
    held, toast = [], stand.frame.locator(".cx-toast")
    stand.looks_anew()
    expect(stand.rack.locator(".ds-look-card")).to_have_count(2)
    expect(stand.rack.locator('[aria-pressed="true"] b')).to_have_text("Кот в плаще")
    stand.rack.get_by_role("button", name="Кот Готово").click()
    expect(stand.sheet.locator('[data-file="art/cat/views/front.png"]')).to_be_visible(timeout=20000)
    stand.looks_anew()
    expect(stand.rack.locator(".ds-look-card")).to_have_count(2)
    # The look he has pressed is still being read: a file let go now is not to land in the cat.
    asks_look = lambda route: held.append(route) if '"open"' in (route.request.post_data or "") else route.continue_()   # noqa: E731
    stand.page.route("**/api/workbench/tools/dossier/action", asks_look)
    stand.rack.get_by_role("button", name="Кот в плаще").click()
    while not held:
        stand.page.wait_for_timeout(50)
    stand.drop(".ds-head", ("plash_front.png", _picture(7)))
    expect(toast).to_contain_text("Облик ещё не прочитан")
    expect(stand.window).to_have_count(0)
    for route in held:
        route.continue_()
    stand.page.unroute_all(behavior="wait")
    expect(stand.sheet.locator('.is-empty[data-id="front"]')).to_be_visible(timeout=20000)
    # The button in the head of the page means the look as well.
    with stand.page.expect_file_chooser() as chosen:
        stand.button("Добавить файлы").click()
    chosen.value.set_files({"name": "plash_front.png", "mimeType": "image/png", "buffer": _picture(7)})
    expect(stand.window.locator(".pk-thing b")).to_have_text("Кот в плаще", timeout=20000)
    stand.page.keyboard.press("Escape")
    expect(stand.window).to_have_count(0)
    # Of two looks side by side he says which one.
    stand.button("Сравнить два").click()
    expect(stand.duel).to_be_visible()
    stand.drop(".ds-head", ("plash_front.png", _picture(7)))
    which = stand.frame.get_by_role("dialog", name="Какому облику эти файлы?")
    which.get_by_role("button", name="Кот в плаще").click()
    expect(stand.window.locator(".pk-thing b")).to_have_text("Кот в плаще", timeout=20000)


def _kept(stand):
    """What BuildBible has written of the fitting room: the thing → its numbers."""
    file = stand.companion / "conveyor" / "fitting.json"
    cards = json.loads(file.read_text(encoding="utf-8"))["cards"] if file.exists() else {}
    return {key: {i["name"]: i for i in card["items"]} for key, card in cards.items()}


def _until(stand, true, what):
    for _ in range(200):
        if true():
            return
        stand.page.wait_for_timeout(50)
    raise AssertionError(what)


def test_a_thing_is_put_on_moved_and_taken_off_and_stands_where_it_was_left(stand):
    cat = "data/hero/cat.json"
    stand.looks("Кот")
    room = stand.frame.get_by_role("region", name="Выбранный облик")
    cap, strip, canvas = room.locator('.ds-call[data-name="Кепка"]'), room.locator(".ds-strip"), room.locator("canvas")
    expect(cap).to_contain_text("Голова", timeout=30000)
    expect(cap).to_contain_text("не надето")
    assert _kept(stand) == {}
    room.get_by_role("button", name="Надеть: Кепка").click()
    expect(cap).to_have_class(re.compile("is-on"), timeout=20000)
    expect(strip.get_by_label("Место")).to_have_value("head")
    _until(stand, lambda: _kept(stand), "a thing that was put on is written down at once")
    (key, first), = _kept(stand).items()
    assert first["Кепка"]["on"] and first["Кепка"]["place"] == "head" and first["Кепка"]["by"] == "owner", key
    # A number is typed: the thing goes there, and that is what is written.
    up = strip.get_by_label("Вверх, см")
    was = float(up.input_value())
    up.fill(str(was + 5))
    up.press("Enter")
    _until(stand, lambda: abs(_kept(stand)[key]["Кепка"]["at"][1] - first["Кепка"]["at"][1] - .05) < 1e-3, "five centimetres up")
    strip.get_by_role("button", name="Размер").click()
    side = strip.get_by_label("Наибольшая сторона, см")
    big = float(side.input_value())
    side.fill(str(big * 2))
    side.press("Enter")
    _until(stand, lambda: abs(_kept(stand)[key]["Кепка"]["size"] / first["Кепка"]["size"] - 2) < .02, "twice as large")
    room.get_by_role("button", name="Отменить").click()
    _until(stand, lambda: abs(_kept(stand)[key]["Кепка"]["size"] / first["Кепка"]["size"] - 1) < 1e-3, "one step back")
    # It is pulled by the arrow with the mouse; the camera stays where it is meanwhile.
    strip.get_by_role("button", name="Двигать").click()
    canvas.scroll_into_view_if_needed()
    line, box = room.locator(".ds-threads line.is-chosen"), canvas.bounding_box()
    layer = room.locator(".ds-lay").bounding_box()
    x, y = layer["x"] + float(line.get_attribute("x2")), layer["y"] + float(line.get_attribute("y2"))
    assert box["x"] < x < box["x"] + box["width"] and box["y"] < y < box["y"] + box["height"]
    before = _kept(stand)[key]["Кепка"]["at"]
    stand.page.mouse.move(x, y + 46)   # the lower arrow
    stand.page.wait_for_timeout(150)
    stand.page.mouse.down()
    stand.page.mouse.move(x, y + 66, steps=6)
    stand.page.mouse.move(x, y + 86, steps=6)
    stand.page.mouse.up()
    _until(stand, lambda: _kept(stand)[key]["Кепка"]["at"][1] < before[1] - .01, "pulled down by its arrow")
    after = _kept(stand)[key]["Кепка"]["at"]
    assert abs(after[0] - before[0]) < 1e-3 and abs(after[2] - before[2]) < 1e-3, "along one axis only"
    # Pressed once more it is let go: no handles, no numbers, and it can be chosen again.
    room.get_by_role("button", name="Выбрать: Кепка").click()
    expect(strip).to_be_hidden()
    room.get_by_role("button", name="Выбрать: Кепка").click()
    expect(strip).to_be_visible()
    # Read anew it stands the same.
    stand.page.locator('[data-act="refresh"]').click()
    expect(strip).to_be_hidden(timeout=20000)
    expect(cap).to_have_class(re.compile("is-on"), timeout=30000)
    room.get_by_role("button", name="Выбрать: Кепка").click()
    assert abs(float(up.input_value()) / 100 - (was + 5) / 100 - (after[1] - before[1])) < 2e-3
    room.get_by_role("button", name="Снять: Кепка").click()
    expect(cap).not_to_have_class(re.compile("is-on"))
    _until(stand, lambda: _kept(stand)[key]["Кепка"]["on"] is False, "taken off")
    assert _kept(stand)[key]["Кепка"]["at"] == after, "taken off it remembers its place"
    # Another tab of the dossier has no things on its model.
    room.get_by_role("button", name="Надеть: Кепка").click()
    expect(cap).to_have_class(re.compile("is-on"))
    stand.turn("text")
    expect(stand.frame.locator(".ds-look .ds-scene canvas")).to_be_visible()
    expect(stand.frame.locator(".ds-lay")).to_have_count(0)
    assert cat in stand.files()


def test_what_goes_into_the_body_is_told_and_moved_out(stand):
    stand.looks("Кот")
    room = stand.frame.get_by_role("region", name="Выбранный облик")
    room.get_by_role("button", name="Надеть: Кепка").click()
    strip, trouble = room.locator(".ds-strip"), room.locator(".ds-trouble")
    expect(strip).to_be_visible(timeout=30000)
    # A thing for the back pushed right into the middle of the body.
    strip.get_by_label("Место").select_option("back")
    _until(stand, lambda: [c["Кепка"]["place"] for c in _kept(stand).values()] == ["back"], "the place he has chosen")
    ahead = strip.get_by_label("Вперёд, см")
    ahead.fill("0")
    with stand.page.expect_response(lambda r: '"save_fitting"' in (r.request.post_data or "")):
        ahead.press("Enter")
    expect(trouble).to_contain_text(re.compile(r"«Кепка» входит в тело на \d+ мм"))
    place = lambda: next(c["Кепка"]["at"] for c in _kept(stand).values())   # noqa: E731
    deep = _kept(stand)
    room.get_by_role("button", name="Раздвинуть: Кепка").click()
    _until(stand, lambda: _kept(stand) != deep, "it is moved")
    if trouble.count():   # what does not come out by itself is said, and no button promises it
        expect(trouble).to_contain_text("Дальше само не разводится")
        expect(room.get_by_role("button", name="Раздвинуть: Кепка")).to_have_count(0)
    room.get_by_role("button", name="Отменить").click()
    _until(stand, lambda: [place()] == [c["Кепка"]["at"] for c in deep.values()], "and back")
    expect(trouble).to_have_count(1)


def test_a_look_wears_what_its_base_does_and_an_agent_moves_only_its_own(stand):
    card = lambda name: cards.page(stand.companion, name)["card"]   # noqa: E731
    cat = next(t["id"] for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Кот")
    fitting.propose(stand.companion, card(cat), {"name": "Кепка", "place": "head", "at": [1, .9, 0], "turn": [0, 0, 0], "size": .2}, ["Кепка"], "agent:claude")
    stand.looks("Кот")
    room = stand.frame.get_by_role("region", name="Выбранный облик")
    cap, told = room.locator('.ds-call[data-name="Кепка"]'), room.locator(".ds-fit-told")
    expect(cap).to_contain_text("поставил агент", timeout=30000)
    expect(cap).to_have_class(re.compile("is-on"))
    # A look with no model of its own tries the things on the body of its base, where the base has them.
    stand.new_look("Кот в плаще")
    expect(told).to_contain_text("вещи примеряются на модели «Кот»", timeout=20000)
    expect(told).to_contain_text("Положения взяты у основы")
    expect(cap).to_have_class(re.compile("is-on"), timeout=30000)
    room.get_by_role("button", name="Выбрать: Кепка").click()
    room.get_by_label("Вверх, см").fill("80")
    room.get_by_label("Вверх, см").press("Enter")
    expect(told).not_to_contain_text("Положения взяты у основы")
    expect(cap).not_to_contain_text("поставил агент")
    _until(stand, lambda: len(_kept(stand)) == 2, "the look has places of its own")
    look = next(t["id"] for t in conveyor.state(stand.companion, milestone=False)["things"] if t["name"] == "Кот в плаще")
    assert fitting.read(stand.companion, card(cat))["items"][0]["by"] == "agent:claude"
    with pytest.raises(ValueError, match="поставил владелец"):
        fitting.propose(stand.companion, card(look), {"name": "Кепка", "place": "head", "at": [1, .9, 0], "turn": [0, 0, 0], "size": .2}, ["Кепка"], "agent:claude")
    # Another window puts one more thing on meanwhile: his next change keeps it. This card has no such thing, and he is told whose place it is.
    fitting.save(stand.companion, card(look), [{"name": "Старая шляпа", "place": "head", "at": [1, .5, 0], "turn": [0, 0, 0], "size": 1}])
    room.get_by_label("Вверх, см").fill("85")
    room.get_by_label("Вверх, см").press("Enter")
    names = lambda: sorted(i["name"] for i in fitting.read(stand.companion, card(look))["items"])   # noqa: E731
    expect(told).to_contain_text("чего в этой карточке нет: «Старая шляпа»")
    assert names() == ["Кепка", "Старая шляпа"]
    room.get_by_role("button", name="Забыть их").click()
    expect(told).not_to_contain_text("Старая шляпа")
    assert names() == ["Кепка"]


def test_a_look_follows_its_base_and_is_saved_after_the_base_was_changed(stand):
    stand.looks("Кот")
    room = stand.frame.get_by_role("region", name="Выбранный облик")
    cap, told, up, undo = room.locator('.ds-call[data-name="Кепка"]'), room.locator(".ds-fit-told"), room.get_by_label("Вверх, см"), room.get_by_role("button", name="Отменить")
    room.get_by_role("button", name="Надеть: Кепка").click()
    expect(up).to_be_visible(timeout=30000)
    stand.new_look("Кот в плаще")
    expect(told).to_contain_text("Положения взяты у основы", timeout=20000)
    expect(cap).to_have_class(re.compile("is-on"), timeout=30000)
    # Back to the base; there the cap goes up, and the look it is read for already goes up with it.
    looks = stand.frame.locator(".ds-look-card")
    looks.filter(has_text="Кот").first.click()
    expect(told).to_be_hidden(timeout=20000)
    room.get_by_role("button", name="Выбрать: Кепка").click(timeout=30000)
    up.fill("83")
    up.press("Enter")
    _until(stand, lambda: len(_kept(stand)) == 1 and abs(float(up.input_value()) - 83) < .1, "moved on the base")
    stand.page.wait_for_timeout(500)
    looks.filter(has_text="Кот в плаще").click()
    expect(told).to_contain_text("Положения взяты у основы", timeout=20000)
    room.get_by_role("button", name="Выбрать: Кепка").click(timeout=30000)
    expect(up).to_have_value("83")
    up.fill("88")
    up.press("Enter")
    _until(stand, lambda: len(_kept(stand)) == 2, "the look has got its own places")
    expect(told).not_to_contain_text("Положения взяты у основы")
    # A number is typed and another button pressed at once: the press comes through, and it is that very number that goes back.
    up.fill("95")
    undo.click()
    expect(up).to_have_value("88")
    # However long the button is held down.
    up.fill("95")
    undo.hover()
    stand.page.mouse.down()
    stand.page.wait_for_timeout(1200)
    stand.page.mouse.up()
    expect(up).to_have_value("88")
    # By the keyboard one step after another: the button keeps the focus.
    for value in ("90", "91"):
        up.fill(value)
        up.press("Enter")
    undo.focus()
    stand.page.keyboard.press("Enter")
    expect(up).to_have_value("90")
    stand.page.keyboard.press("Enter")
    expect(up).to_have_value("88")


def test_a_look_made_while_its_base_is_being_saved_wears_what_the_base_does(stand):
    stand.looks("Кот")
    room, held = stand.frame.get_by_role("region", name="Выбранный облик"), []
    keep = lambda route: held.append(route) if "save_fitting" in (route.request.post_data or "") else route.fallback()   # noqa: E731
    stand.page.route("**/api/workbench/tools/dossier/action*", keep)
    room.get_by_role("button", name="Надеть: Кепка").click()
    expect(room.get_by_label("Вверх, см")).to_be_visible(timeout=30000)
    _until(stand, lambda: held, "on its way")
    stand.new_look("Кот в плаще")
    cap, told = room.locator('.ds-call[data-name="Кепка"]'), room.locator(".ds-fit-told")
    expect(told).to_contain_text("вещи примеряются на модели «Кот»", timeout=20000)
    expect(cap).not_to_have_class(re.compile("is-on"))
    held[0].continue_()
    expect(told).to_contain_text("Положения взяты у основы", timeout=20000)
    expect(cap).to_have_class(re.compile("is-on"), timeout=30000)
    assert len(_kept(stand)) == 1, "the look itself has nothing of its own yet"


def test_a_thing_that_did_not_open_is_asked_for_again(stand):
    stand.looks("Кот")
    room = stand.frame.get_by_role("region", name="Выбранный облик")
    cap = room.locator('.ds-call[data-name="Кепка"]')
    room.get_by_role("button", name="Надеть: Кепка").click()
    expect(room.locator(".ds-strip")).to_be_visible(timeout=30000)
    _until(stand, lambda: _kept(stand), "written down")
    before, shut = _kept(stand), lambda route: route.abort()   # noqa: E731
    stand.page.route(re.compile(r"cap\.glb"), shut)
    stand.page.locator('[data-act="refresh"]').click()
    expect(cap).to_contain_text("не открылась, нажмите ещё раз", timeout=30000)
    stand.page.unroute(re.compile(r"cap\.glb"), shut)
    cap.locator(".ds-call-main").click()
    expect(room.locator(".ds-strip")).to_be_visible(timeout=30000)
    expect(cap).not_to_contain_text("не открылась")
    assert _kept(stand) == before, "shown again it is not changed"


def test_a_dressed_look_is_photographed_and_the_words_go_under_a_narrow_picture(stand):
    stand.looks("Кот")
    room = stand.frame.get_by_role("region", name="Выбранный облик")
    room.get_by_role("button", name="Надеть: Кепка").click()
    expect(room.locator(".ds-strip")).to_be_visible(timeout=30000)
    room.get_by_role("button", name="Снять виды облика").click()
    expect(stand.window.locator(".pk-file")).to_have_count(3, timeout=30000)
    assert [r[1] for r in stand.rows()] == ["Вид спереди", "Вид сбоку", "Вид сзади"]
    stand.page.keyboard.press("Escape")
    expect(stand.window).to_have_count(0)
    expect(room.locator(".ds-lay")).to_be_visible()
    expect(room.locator(".ds-calls.is-below")).to_be_hidden()
    stand.page.set_viewport_size({"width": 600, "height": 900})
    expect(room.locator(".ds-calls.is-below .ds-call")).to_have_count(1)
    expect(room.locator(".ds-lay")).to_be_hidden()
    assert stand.run(SIDEWAYS) <= 0


MODEL_BUTTONS = ".ds-scene .k-model-tools:not([hidden])"
# Buttons over a model that are above or below the window of the model, which cuts them off.
OUT_OF_SCENE = """scene => { const whole = scene.getBoundingClientRect(); return [...scene.querySelectorAll('.k-model-tools :is(button, select)')].filter(n => n.checkVisibility())
  .filter(n => { const at = n.getBoundingClientRect(); return at.top < whole.top || at.bottom > whole.bottom; }).map(n => n.getAttribute('aria-label') || n.textContent.trim()); }"""


def test_every_button_over_a_model_is_seen(stand):
    """A narrow or a low window lays the buttons in several rows: the window of the model grows, no row goes out of it."""
    for width, height in [*SIZES, (1000, 700), (400, 640)]:
        stand.page.set_viewport_size({"width": width, "height": height})
        stand.dossier("Кот")
        expect(stand.frame.locator(MODEL_BUTTONS)).to_be_visible(timeout=30000)
        assert not edge_flaws(stand.page), f"at {width}x{height}"
        assert not stand.frame.locator(".ds-scene").first.evaluate(OUT_OF_SCENE), f"at {width}x{height}"
        assert stand.frame.locator(".ds-scene .k-model-stage").first.bounding_box()["height"] >= 219, f"the model at {width}x{height}"
        stand.frame.locator(".ds-back").click()


def test_it_fits_every_window(stand):
    cards.set_field(stand.companion, "owner", "hero:cat", "status", "rework", note="Глаза темнее, хвост короче на треть")
    for width, height in SIZES:
        stand.page.set_viewport_size({"width": width, "height": height})
        expect(stand.cards.first).to_be_visible()
        assert stand.run(SIDEWAYS) <= 0, f"the shelf at {width}"
        assert not edge_flaws(stand.page), f"the shelf at {width}"
        stand.dossier("Кот")
        expect(stand.frame.locator(MODEL_BUTTONS)).to_be_visible(timeout=30000)   # they come together with the model
        assert stand.run(SIDEWAYS) <= 0, f"the dossier at {width}"
        assert not edge_flaws(stand.page), f"the dossier at {width}"
        _shot(stand.page, f"dossier_size_{width}")
        stand.frame.locator(".ds-stamp-press").click()
        menu = stand.frame.get_by_role("dialog", name="Сменить печать").bounding_box()
        frame = stand.page.locator(".tv-shop-frame").bounding_box()
        assert menu["x"] >= frame["x"] and menu["x"] + menu["width"] <= frame["x"] + frame["width"], f"the stamps at {width}: {menu}"
        _shot(stand.page, f"stamp_size_{width}")
        stand.page.keyboard.press("Escape")
        stand.button("Комплект 7 из 8").click()
        expect(stand.kit).to_be_visible()
        assert stand.run(SIDEWAYS) <= 0, f"the kit at {width}"
        stand.turn("mats")
        expect(stand.frame.locator(".ds-mats .ds-scene canvas")).to_be_visible()
        assert stand.run(SIDEWAYS) <= 0, f"the materials at {width}"
        stand.turn("looks")
        expect(stand.frame.locator(".ds-fitting canvas")).to_be_visible(timeout=30000)
        assert stand.run(SIDEWAYS) <= 0, f"the looks at {width}"
        stand.turn("text")
        stand.frame.locator(".ds-back").click()
