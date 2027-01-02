"""«Эффекты» (V-145, V-168) in real Chromium over a real Studio with a throwaway project: a recipe is looked at and taken into work, layers
are moved on the scene and on the line of time, versions are kept and brought back, a file for the engine comes out, and the project's own
files stay as they were.

    python -m pytest tools/e2e/effects_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from dossier_project import bare_model, describe  # noqa: E402
from effects_project import HOME, project_files  # noqa: E402
from effects_project import picture as spot  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402


def _files():
    hero = {"data/hero/girl.json": json.dumps({"id": "hero:girl", "card": "art/girl/card.json"}).encode(),
            "art/girl/card.json": json.dumps({"name": "Аня"}, ensure_ascii=False).encode(), "art/girl/models/girl.glb": bare_model()}
    return {**project_files(), **hero}


expect.set_options(timeout=15_000)   # without a video card the first picture of an effect takes longer than the usual five seconds


class Stand:
    """The tool in the owner's Studio, the project behind it and what was written for it."""

    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.recipes, self.layers, self.stage = self.frame.locator(".ef-recipes button"), self.frame.locator(".ef-layer"), self.frame.locator(".ef-stage")
        self.status, self.title = self.frame.locator(".ef-layout-doc > small"), self.frame.get_by_label("Название эффекта")
        self.dialog, self.play = self.frame.locator("dialog[open]"), self.frame.locator(".ef-play")

    def open(self):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'effects')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'effects'), { project: p })", self.project)
        self.shelf("Рецепты")
        expect(self.recipes.first).to_be_visible()

    def shelf(self, words):
        """A tab of the library on the left."""
        self.frame.get_by_role("tab", name=words, exact=True).click()

    def reload(self):
        self.page.reload()
        self.open()

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def command(self, menu, words):
        """A command of the row over the workshop that lies in a menu: «Файл» or «Экспорт»."""
        self.menu(menu).locator(".ef-menu-btn").click()
        self.menu(menu).locator(".ef-menu-panel").get_by_role("button", name=words, exact=True).click()

    def menu(self, words):
        return self.frame.locator(".ef-menu").filter(has=self.page.locator(".ef-menu-btn", has_text=re.compile(f"^{words}$")))

    def scene_options(self):
        """What stands round the effect: the panel «Вид» over the scene."""
        self.menu("Вид").locator(".ef-menu-btn").click()
        expect(self.frame.get_by_label("Стенд", exact=True)).to_be_visible()

    def details(self, *parts):
        """All the numbers of what is in hand, and the ``parts`` of them by their names."""
        for words in ("Подробные настройки", *parts):
            part = self.frame.locator(".ef-layer-settings details").filter(has=self.page.locator(":scope > summary", has_text=re.compile(f"^{words}$")))
            if part.get_attribute("open") is None:
                part.locator("> summary").click()

    def whole(self):
        """The whole effect in hand."""
        self.frame.locator(".ef-row").filter(has_text="Весь эффект").get_by_role("button").first.click()

    def add(self, words):
        """An empty layer of this kind from the window «Новый слой»."""
        self.button("Добавить слой").click()
        self.dialog.get_by_role("button", name=words, exact=True).click()

    def recipe(self, words):
        return self.recipes.filter(has_text=re.compile(f"^{words}$"))

    def begin(self, words="Стук в дверь"):
        self.shelf("Рецепты")
        self.recipe(words).click()
        expect(self.title).to_have_value(words)
        self.button("Создать из рецепта").click()
        expect(self.status).to_have_text("не сохранён")

    def save(self, version):
        self.button("Сохранить").click()
        expect(self.status).to_have_text(f"версия {version}")

    def kept(self):
        """What the tool has written down."""
        file = self.companion / "effects/library.json"
        return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}

    def effect(self, ident, version):
        return json.loads((self.companion / "effects" / ident / f"v{version}.vfx.json").read_text(encoding="utf-8"))

    def act(self, action, payload):
        """The same action from another window."""
        said = self.page.context.request.post(f"{self.base}/api/workbench/tools/effects/action", data={"action": action, "payload": {"project": self.project, **payload}}, headers={"Origin": self.base})
        assert said.ok, said.text()
        return said.json()

    def middle(self, locator):
        box = locator.bounding_box()
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def drag(self, start, by):
        mouse = self.page.mouse
        mouse.move(*start)
        mouse.down()
        for part in (.3, .7, 1):
            mouse.move(start[0] + by[0] * part, start[1] + by[1] * part)
        mouse.up()

    def value(self, label):
        return float(self.frame.get_by_role("spinbutton", name=label, exact=True).input_value())

    def expect_value(self, label, value):
        expect(self.frame.get_by_role("spinbutton", name=label, exact=True)).to_have_value(f"{value:g}")

    def bring(self, name, effect):
        with self.page.expect_file_chooser() as chosen:
            self.command("Файл", "Открыть из файла")
        chosen.value.set_files([{"name": name, "mimeType": "application/json", "buffer": effect if isinstance(effect, bytes) else json.dumps(effect).encode()}])

    @contextmanager
    def late(self, action, key=""):
        """The first answer to ``action`` waits until ``go`` is called; the ones after it come at once. ``key`` — every answer about this effect
        waits: the little pictures in a list ask for it too."""
        held, sent, address = [], [], "**/api/workbench/tools/effects/action"

        def hold(route):
            said = route.request.post_data_json
            if not sent and said["action"] == action and (said["payload"].get("key") == key if key else not held):
                held.append(route)
            else:
                route.continue_()

        def go():
            assert held, f"{action} was not asked for"
            if not sent:
                sent.append(True)
                for route in held:
                    route.continue_()

        self.page.route(address, hold)
        try:
            yield go
        finally:
            go()
            self.page.unroute(address)

    def pause(self):
        self.play.click()
        expect(self.play).to_have_attribute("data-on", "false")

    def seen(self):
        """How much of the canvas is painted, in points."""
        self.page.wait_for_timeout(150)
        return self.frame.locator(".ef-canvas").evaluate("""c => { const o = document.createElement('canvas'); o.width = c.width; o.height = c.height; const x = o.getContext('2d'); x.drawImage(c, 0, 0);
            const d = x.getImageData(0, 0, o.width, o.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 20) n += 1; return n; }""")


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        yield opened
        opened.close()


@pytest.fixture
def stand(request, browser, tmp_path):
    product, files = tmp_path / "product", {**_files(), **getattr(request, "param", {})}
    with running(tmp_path) as studio, owner_page(browser, studio, product, tmp_path / "companion", files) as (page, project):
        describe(tmp_path / "companion")
        open_project(page, project)
        made = Stand(studio[1], page, product, tmp_path / "companion", project)
        made.open()
        yield made
    assert {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()} == files, "the project was written into"


def test_a_recipe_is_found_played_and_taken_into_work(stand):
    frame = stand.frame
    frame.get_by_label("Действие", exact=True).select_option(label="Стук")
    expect(stand.recipes).to_have_count(1)
    frame.get_by_label("Действие", exact=True).select_option("")
    frame.get_by_label("Найти рецепт").fill("вспышка и след")
    expect(stand.recipes).to_have_text(["Стук в дверь"])
    stand.recipes.first.click()
    expect(stand.title).to_have_value("Стук в дверь")
    expect(frame.locator(".ef-about")).to_have_text("Вспышка и след на двери.")
    expect(stand.layers).to_have_count(2)
    stand.pause()
    frame.get_by_label("Текущая секунда").press("Home")
    nothing = stand.seen()
    for _ in range(12):
        stand.button("На кадр вперёд").click()
    assert stand.seen() > nothing + 200, "the flash is not on the scene"
    stand.button("Создать из рецепта").click()
    expect(stand.status).to_have_text("не сохранён")
    expect(stand.button("Создать из рецепта")).to_be_disabled()
    expect(stand.layers.first).to_have_attribute("aria-pressed", "true")
    assert stand.kept() == {}, "nothing is kept before he says so"


def test_versions_are_kept_opened_and_brought_back(stand):
    frame, page = stand.frame, stand.page
    stand.begin()
    stand.title.fill("Стук кулаком")
    stand.save(1)
    kept = stand.kept()["own"]
    assert list(kept) == ["stuk_kulakom"] and kept["stuk_kulakom"]["home"] == HOME, kept
    assert stand.effect("stuk_kulakom", 1)["schema"] == "sample.vfx/1.4", "the family of the project's own effects"
    before = stand.effect("stuk_kulakom", 1)["layers"][0]["scaleStart"]
    stand.whole()
    stand.details()
    frame.get_by_label("Сила", exact=True).fill("2")
    expect(stand.status).to_have_text("версия 1, есть правки")
    page.keyboard.press("Control+s")
    expect(stand.status).to_have_text("версия 2")
    assert stand.effect("stuk_kulakom", 2)["layers"][0]["scaleStart"] != before
    # A reload comes back to the same effect; what was not kept is still there and still not kept.
    stand.title.fill("Стук ногой")
    stand.reload()
    expect(stand.title).to_have_value("Стук ногой")
    expect(stand.status).to_have_text("версия 2, есть правки")
    stand.command("Файл", "Новый эффект")
    expect(stand.dialog).to_contain_text("Сохранить «Стук ногой»?")
    stand.dialog.get_by_role("button", name="Отмена").click()
    expect(stand.title).to_have_value("Стук ногой")
    stand.command("Файл", "Новый эффект")
    stand.dialog.get_by_role("button", name="Сохранить", exact=True).click()
    expect(stand.title).to_have_value("Новый эффект")
    expect(stand.layers).to_have_count(0)
    # The window of the library: the last one, an older version, a file of the project.
    stand.command("Файл", "Открыть другой эффект")
    stand.dialog.get_by_role("button", name="Стук ногой").first.click()
    expect(stand.status).to_have_text("версия 3")
    stand.command("Файл", "Открыть другой эффект")
    stand.dialog.get_by_label("Открыть версию").select_option("1")
    expect(stand.status).to_have_text("версия 1")
    stand.command("Файл", "Открыть другой эффект")
    stand.dialog.get_by_role("button", name="Убрать «Стук ногой»").click()
    expect(stand.dialog).to_contain_text("убран из библиотеки")
    expect(stand.status).to_have_text("не сохранён")
    stand.dialog.get_by_role("button", name="Вернуть").click()
    expect(stand.dialog.get_by_role("button", name="Убрать «Стук ногой»")).to_be_visible()
    expect(stand.status).to_have_text("версия 1")
    stand.dialog.get_by_role("button", name="StepDust").click()
    expect(stand.title).to_have_value("StepDust")
    expect(stand.status).to_have_text("файл проекта")


def test_two_windows_do_not_write_over_each_other(stand):
    stand.begin()
    stand.save(1)
    other = stand.act("open", {"key": "own:knock"})
    stand.act("save", {"id": "knock", "base": 1, "title": other["title"], "name": "Knock", "home": HOME, "effect": {**other["effect"], "duration": 1.5}})
    stand.title.fill("Стук мой")
    stand.button("Сохранить").click()
    expect(stand.dialog).to_contain_text("Эффект уже сохранил кто-то ещё")
    stand.dialog.get_by_role("button", name="Сохранить отдельно").click()
    expect(stand.status).to_have_text("версия 1")
    assert stand.kept()["own"]["knock"]["versions"][-1]["v"] == 2 and "stuk_moi" in stand.kept()["own"], stand.kept()["own"].keys()
    # Taken out of the library elsewhere: his work is not lost either.
    stand.act("remove", {"id": "stuk_moi"})
    stand.title.fill("Стук последний")
    stand.button("Сохранить").click()
    expect(stand.dialog).to_contain_text("Эффекта в библиотеке уже нет")
    expect(stand.dialog.get_by_role("button", name="Открыть новую версию")).to_have_count(0)
    stand.dialog.get_by_role("button", name="Сохранить отдельно").click()
    expect(stand.status).to_have_text("версия 1")
    assert "stuk_poslednii" in stand.kept()["own"], stand.kept()["own"].keys()


def test_unkept_work_is_not_lost_under_a_recipe(stand):
    frame, page = stand.frame, stand.page
    stand.begin()
    stand.title.fill("Моя работа")
    stand.recipe("Крошки").click()
    strip = frame.locator(".ef-strip")
    expect(strip).to_contain_text("есть несохранённые правки")
    expect(stand.title).to_have_value("Моя работа")
    expect(stand.button("Дальше")).to_be_disabled()
    stand.layers.first.click()
    page.keyboard.press("Delete")
    assert stand.layers.count() > 0
    strip.get_by_role("button", name="Вернуться к правкам").click()
    expect(strip).to_be_hidden()
    expect(stand.layers).to_have_count(2)
    # «Создать из рецепта» asks about it too.
    stand.recipe("Крошки").click()
    stand.button("Создать из рецепта").click()
    stand.dialog.get_by_role("button", name="Не сохранять").click()
    expect(stand.title).to_have_value("Крошки")
    expect(strip).to_be_hidden()


def test_a_layer_is_moved_on_the_scene(stand):
    frame = stand.frame
    stand.begin()
    stand.pause()
    stand.layers.filter(has_text="Вспышка").click()
    frame.get_by_label("Текущая секунда").press("Home")
    for _ in range(12):
        stand.button("На кадр вперёд").click()
    stand.details("Место и наклон")
    assert stand.value("Вправо: в начале") == stand.value("Вправо: в конце") == 0
    # By its picture both ends go.
    x, y = stand.middle(frame.locator(".ef-end.is-start"))
    stand.drag((x + 9, y + 24), (60, -40))
    right, up = stand.value("Вправо: в начале"), stand.value("Вверх: в начале")
    assert right > .2 and up > .1 and right == stand.value("Вправо: в конце"), (right, up)
    # By one end only that end goes, and the way of the layer is drawn.
    stand.drag(stand.middle(frame.locator(".ef-end.is-end")), (70, 0))
    assert stand.value("Вправо: в конце") > right + .2 and stand.value("Вправо: в начале") == right
    expect(frame.locator(".ef-end-said", has_text="Конец 0,300 с")).to_be_visible()
    # Two presses of the hand — two steps back, by the keys.
    stand.page.keyboard.press("Control+z")
    stand.expect_value("Вправо: в конце", right)
    stand.page.keyboard.press("Control+z")
    stand.expect_value("Вправо: в начале", 0)
    stand.page.keyboard.press("Control+Shift+z")
    stand.expect_value("Вправо: в начале", right)
    # A press without a move is not a step.
    frame.locator(".ef-end.is-end").click()
    stand.button("Отменить").click()
    stand.expect_value("Вправо: в начале", 0)
    expect(stand.button("Отменить")).to_be_disabled()


def test_the_line_of_time_moves_layers_and_their_marks(stand):
    frame = stand.frame
    stand.begin()
    stand.pause()
    row = frame.locator(".ef-row").filter(has_text="Вспышка")
    ruler = frame.locator(".ef-ruler").bounding_box()
    second = ruler["width"] / .8

    def mark(part):
        # The page draws what has changed at the next frame, and a press of a key comes back before it.
        row.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        return float(row.locator(f'[data-part="{part}"]').get_attribute("aria-valuenow"))
    assert (mark("start"), mark("end")) == (.1, .3)
    stand.drag(stand.middle(row.locator('[data-part="end"]')), (.2 * second, 0))
    assert mark("start") == .1 and mark("end") == pytest.approx(.5, abs=.02)
    stand.drag(stand.middle(row.locator(".ef-bar")), (.1 * second, 0))
    assert mark("start") == pytest.approx(.2, abs=.02) and mark("end") == pytest.approx(.6, abs=.03)
    was = mark("start")
    row.locator('[data-part="start"]').press("ArrowRight")
    assert mark("start") == pytest.approx(was + .01)
    # A press on the ruler shows that second; the buttons put the layer there.
    stand.page.mouse.click(ruler["x"] + .4 * second, ruler["y"] + 6)
    expect(frame.locator(".ef-clock b")).to_have_text(re.compile("^0,(39|40)"))
    stand.details("Время")
    stand.button("Закончить сейчас").click()
    assert mark("end") == pytest.approx(.4, abs=.01)
    # A longer effect: what lasted to its end goes on lasting to it.
    frame.get_by_label("Длительность эффекта, с").fill("2")
    frame.get_by_label("Длительность эффекта, с").press("Enter")
    expect(frame.locator(".ef-row").filter(has_text="Пятно").locator('[data-part="end"]')).to_have_attribute("aria-valuenow", "2")
    assert mark("end") == pytest.approx(.4, abs=.01)


def test_layers_are_added_ordered_copied_hidden_and_deleted(stand):
    frame = stand.frame
    stand.begin()
    names = lambda: stand.layers.locator("b").all_inner_texts()  # noqa: E731
    first, second = names()
    stand.button("Дальше").click()
    expect(stand.layers.locator("b")).to_have_text([second, first])
    frame.locator(".ef-layers li").nth(1).drag_to(frame.locator(".ef-layers li").nth(0))
    expect(stand.layers.locator("b")).to_have_text([first, second])
    stand.add("Частицы")
    expect(stand.layers).to_have_count(3)
    expect(stand.layers.first).to_have_attribute("aria-pressed", "true")
    stand.details()
    frame.get_by_label("Название слоя").fill("Искры")
    frame.get_by_label("Название слоя").press("Enter")
    expect(stand.layers.first).to_contain_text("Искры")
    count = frame.get_by_role("spinbutton", name="Количество частиц")
    count.fill("40")
    count.press("Enter")
    stand.button("Сделать копию").click()
    expect(stand.layers.first).to_contain_text("Искры, копия")
    assert stand.value("Количество частиц") == 40
    frame.get_by_label("Показывать «Искры, копия»").click()
    expect(frame.get_by_label("Показывать «Искры, копия»")).to_have_attribute("aria-pressed", "false")
    stand.layers.first.click()
    stand.page.keyboard.press("Delete")
    expect(stand.layers).to_have_count(3)
    stand.save(1)
    layers = stand.effect("knock", 1)["layers"]
    assert [one.get("particleCount") for one in layers if one["name"] == "Искры"] == [40]


def test_the_hand_is_not_robbed_of_what_it_presses(stand):
    frame, page = stand.frame, stand.page
    stand.begin()
    stand.pause()
    first, second = stand.layers.locator("b").all_inner_texts()
    # A name still being typed, and at once a press on another layer: both count.
    stand.details()
    frame.get_by_label("Название слоя").fill("Переназван")
    stand.layers.nth(1).click()
    expect(stand.layers.nth(1)).to_have_attribute("aria-pressed", "true")
    expect(stand.layers.locator("b")).to_have_text(["Переназван", second])
    expect(frame.get_by_label("Название слоя")).to_have_value(second)
    frame.get_by_label("Название слоя").fill("И этот")
    frame.get_by_label("Показывать «Переназван»").click()
    expect(frame.get_by_label("Показывать «Переназван»")).to_have_attribute("aria-pressed", "false")
    expect(stand.layers.locator("b")).to_have_text(["Переназван", "И этот"])
    # Delete on a slider is not Delete on the layer.
    slide = frame.locator(".ef-fields").get_by_role("slider").first
    slide.focus()
    page.keyboard.press("Delete")
    page.keyboard.press("Backspace")
    expect(stand.layers).to_have_count(2)
    # The whole layer goes along the line of time by the arrows.
    row = frame.locator(".ef-row").filter(has_text=re.compile("Переназван|И этот")).first
    bar, start, end = row.locator(".ef-bar"), row.locator('[data-part="start"]'), row.locator('[data-part="end"]')
    value = lambda mark: float(mark.get_attribute("aria-valuenow"))  # noqa: E731
    length = frame.get_by_label("Длительность эффекта, с")
    length.fill("3")
    length.press("Enter")
    expect(end).to_have_attribute("aria-valuemax", "3")   # the line of time is drawn a frame later
    while value(end) > 2.8:  # room before the end of the effect
        end.press("Shift+ArrowLeft")
        stand.page.wait_for_timeout(50)
    was = value(start), value(end)
    at = lambda mark, v: expect(mark).to_have_attribute("aria-valuenow", f"{round(v, 3):g}")   # noqa: E731  a press is drawn with the next frame
    bar.press("ArrowRight")
    at(start, was[0] + .01), at(end, was[1] + .01)
    bar.press("Shift+ArrowRight")
    at(start, was[0] + .11), at(end, was[1] + .11)
    # At the end of the effect it stops and keeps its own length.
    for _ in range(4):
        bar.press("Shift+ArrowRight")
    at(end, 3), at(start, 3 - was[1] + was[0])


def test_nothing_is_lost_while_an_answer_is_on_its_way(stand):
    frame = stand.frame
    stand.begin()
    with stand.late("open", f"file:{HOME}/projects/StepDust.vfx.json") as go:
        stand.command("Файл", "Открыть другой эффект")
        stand.dialog.get_by_role("button", name="StepDust").click()
        stand.page.wait_for_timeout(100)
        stand.title.fill("Правил, пока грузилось")
        go()
        expect(stand.dialog).to_contain_text("Сохранить «Правил, пока грузилось»?")
        stand.dialog.get_by_role("button", name="Отмена").click()
    expect(stand.title).to_have_value("Правил, пока грузилось")
    expect(stand.layers).to_have_count(2)
    # The list that was asked for first and has come last does not put the clock back.
    with stand.late("library") as go:
        frame.locator("body").evaluate("() => window.postMessage({ type: 'bb-tool-refresh' }, '*')")
        stand.page.wait_for_timeout(200)
        stand.save(1)
        stand.act("save", {"title": "Лишний", "effect": stand.effect(next(iter(stand.kept()["own"])), 1), "home": HOME})
        go()
        stand.page.wait_for_timeout(600)
    stand.command("Файл", "Открыть другой эффект")
    expect(stand.dialog.get_by_role("button", name="Правил, пока грузилось").first).to_be_visible()


SECOND = {"fx/second/Other.vfx.json": json.dumps({"schema": "sample.vfx/1.4", "duration": 1, "layers": []}).encode(), "fx/second/sprites/flash.webp": spot((16, 16), (0, 255, 0), "WEBP"), "fx/second/sprites/leaf.png": spot((32, 32), (10, 200, 30))}


@pytest.mark.parametrize("stand", [SECOND], indirect=True)
def test_a_step_back_brings_the_folder_of_pictures_too(stand):
    frame = stand.frame
    stand.begin()
    address = lambda: frame.locator(".ef-picture img").get_attribute("src")  # noqa: E731
    stand.layers.filter(has_text="Вспышка").click()
    before = address()
    stand.details()
    stand.button("Заменить").click()
    stand.dialog.get_by_label("Найти картинку").fill("leaf")
    stand.dialog.locator('.ef-pic[title="leaf.png"]').click()   # the common set has leaves of its own
    expect(frame.locator(".ef-picture-words")).to_have_text("leaf")
    assert "second" in address()
    stand.page.keyboard.press("Control+z")
    expect(frame.locator(".ef-picture-words")).to_have_text("flash")
    assert address() == before, "the picture of the same name in the other folder is another one"
    stand.save(1)
    assert stand.kept()["own"]["knock"]["home"] == HOME


def test_a_heavy_effect_stays_within_what_can_be_kept(stand):
    frame = stand.frame
    cloud = {"asset": "", "renderMode": "burst3d", "end": 1, "visible": False}   # a million of them is not drawn without a video card, only counted
    stand.bring("Туча.vfx.json", {"schema": "sample.vfx/1.6", "duration": 1, "layers": [{**cloud, "id": f"c{i}", "name": f"Туча {i}", "particleCount": 199_972 if i == 4 else 200_000} for i in range(5)]})
    expect(stand.title).to_have_value("Туча")
    stand.add("Частицы")
    stand.details()
    count = frame.get_by_role("spinbutton", name="Количество частиц")
    count.fill("90")
    count.press("Enter")
    expect(count).to_have_value("28")
    expect(frame.locator(".cx-toast").last).to_contain_text(re.compile(r"до 1\s000\s000"))
    stand.add("Частицы")
    expect(frame.locator(".cx-toast").last).to_contain_text(re.compile(r"уже 1\s000\s000"))
    expect(stand.layers).to_have_count(6)
    stand.reload()
    expect(stand.title).to_have_value("Туча")
    expect(stand.layers).to_have_count(6)
    # Nobody has chosen a name for the engine, so a Russian file is no hindrance.
    stand.save(1)
    assert stand.kept()["own"]["tucha"]["name"] == "tucha"


def test_a_picture_turned_into_a_sign_is_seen(stand):
    frame = stand.frame
    stand.begin()
    stand.pause()
    frame.get_by_label("Показывать «Пятно»").click()
    stand.layers.filter(has_text="Вспышка").click()
    frame.get_by_label("Текущая секунда").press("Home")
    for _ in range(12):
        stand.button("На кадр вперёд").click()
    nothing = frame.get_by_label("Показывать «Вспышка»")
    nothing.click()
    empty = stand.seen()
    nothing.click()
    stand.details()
    frame.get_by_label("Чем слой рисуется").select_option(label="Знак")
    assert stand.seen() > empty + 200


def test_own_pictures_become_layers(stand):
    frame = stand.frame
    stand.begin()
    frame.get_by_role("tab", name="Спрайты").click()
    pictures = frame.locator('.ef-pic:not([data-id^="|set/"])')
    expect(pictures).to_have_count(3)
    expect(frame.locator(".ef-pics .is-set")).to_have_text("Общий набор")   # what every project has stands under its own name, after the pictures of this one
    assert frame.locator(".ef-pics > li").evaluate_all("list => list.findIndex(n => n.matches('.is-set'))") == 3
    with stand.page.expect_file_chooser() as chosen:
        stand.button("Добавить").click()
    chosen.value.set_files([{"name": "искра большая.png", "mimeType": "image/png", "buffer": spot((48, 48), (120, 220, 255))}])
    mine = pictures.filter(has_text="искра большая")
    expect(mine).to_be_visible()
    mine.click()
    expect(stand.layers.first).to_contain_text("искра большая")
    # Let go over the scene, a picture begins where it was let go.
    box = stand.stage.bounding_box()
    pictures.filter(has_text="star_gold").drag_to(stand.stage, target_position={"x": box["width"] * .8, "y": box["height"] * .3})
    expect(stand.layers.first).to_contain_text("star_gold")
    stand.details("Место и наклон")
    assert stand.value("Вправо: в начале") > .3 and stand.value("Вверх: в начале") > .1
    # Another picture in the same layer.
    stand.button("Заменить").click()
    stand.dialog.get_by_label("Найти картинку").fill("puff")
    stand.dialog.locator(".ef-pic").click()
    expect(frame.locator(".ef-picture-words")).to_have_text("puff_01")
    # Out of the list it goes; the layer still has it.
    stand.button("Убрать «искра большая» из списка").click()
    expect(pictures).to_have_count(3)
    stand.save(1)
    stand.reload()
    expect(stand.layers).to_have_count(4)
    expect(frame.locator(".ef-said")).to_have_text("")
    assert any(one["asset"].startswith("bb/") for one in stand.effect("knock", 1)["layers"])


def test_the_engine_gets_a_file_with_the_pictures(stand):
    page = stand.page
    stand.begin()
    stand.command("Экспорт", "Для движка")
    name = stand.dialog.get_by_label("Имя в движке")
    expect(name).to_have_value("Knock")
    name.fill("Стук")
    stand.dialog.get_by_role("button", name="Собрать файл").click()
    expect(stand.dialog).to_contain_text("только латинские буквы")
    name.fill("KnockHard")
    stand.dialog.get_by_role("button", name="Собрать файл").click()
    expect(stand.dialog).to_contain_text("KnockHard.samplevfx", timeout=60000)
    expect(stand.status).to_have_text("версия 1")
    with page.expect_download() as got:
        stand.dialog.get_by_role("link", name="Скачать").click()
    assert got.value.suggested_filename == "KnockHard.samplevfx"
    with zipfile.ZipFile(io.BytesIO(got.value.path().read_bytes())) as pack:
        inner = json.loads(pack.read(json.loads(pack.read("bundle.json"))["projectFile"]))
        assert inner["name"] == "KnockHard" and any(n.endswith("flash.webp") or "flash" in n for n in pack.namelist()), pack.namelist()
    # The same file goes into the card of a thing through the common window.
    stand.dialog.get_by_role("button", name="В карточку вещи").click()
    window = page.locator("dialog.pk-dialog")
    expect(window.locator(".pk-file:not(.off)")).to_have_count(1)


def test_a_shot_goes_where_it_is_aimed_and_comes_out_in_three_files(stand):
    frame, page = stand.frame, stand.page
    stand.shelf("Элементы")
    stand.button("Бой").click()
    frame.locator("[data-id='fireball']").first.click()
    flight = frame.locator(".ef-aim")
    expect(flight).to_be_visible()
    stand.pause()
    way, aim = frame.locator(".ef-flight"), frame.locator(".ef-aim-hand").nth(1)

    def middle():
        box = aim.bounding_box()
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    was, line = middle(), way.get_attribute("d")
    stand.drag(was, (-60, 50))
    now = middle()
    assert abs(now[0] - was[0] + 60) < 4 and abs(now[1] - was[1] - 50) < 4, (was, now)
    assert way.get_attribute("d") != line
    # Escape while the mark is held gives the aim back.
    page.mouse.move(*now)
    page.mouse.down()
    page.mouse.move(now[0] - 40, now[1] - 40)
    page.keyboard.press("Escape")
    page.mouse.up()
    for _ in range(40):      # the picture is drawn anew with the next frame, on a slow machine not at once
        there = middle()
        if all(abs(a - b) < 2 for a, b in zip(there, now)):
            break
        page.wait_for_timeout(50)
    else:
        raise AssertionError((there, now))
    # One part alone, as the game gets it, and back to the whole shot.
    flight.get_by_role("button", name="Попадание", exact=True).click()
    expect(stand.status).to_have_text("часть выстрела")
    expect(stand.title).to_be_disabled()
    expect(stand.button("Сохранить")).to_be_disabled()
    stand.button("Вернуться к выстрелу").click()
    expect(flight).to_be_visible()
    # Three files for the engine, and nothing is kept in the library for it.
    stand.command("Экспорт", "Для движка")
    stand.dialog.get_by_label("Имя в движке").fill("Fire")
    stand.dialog.get_by_role("button", name="Каст, полёт, попадание").click()
    stand.dialog.get_by_role("button", name="Собрать файлы").click()
    links = stand.dialog.get_by_role("link", name="Скачать")
    expect(links).to_have_count(3, timeout=90000)
    got = {}
    for i in range(3):
        with page.expect_download() as one:
            links.nth(i).click()
        with zipfile.ZipFile(io.BytesIO(one.value.path().read_bytes())) as pack:
            got[one.value.suggested_filename.split(".")[0]] = json.loads(pack.read(json.loads(pack.read("bundle.json"))["projectFile"]))
    assert set(got) == {"Fire_cast", "Fire_flight", "Fire_hit"}
    assert got["Fire_flight"]["loop"] is True and not got["Fire_hit"].get("loop")
    assert not stand.kept().get("own"), "a part is not kept in the library"
    page.keyboard.press("Escape")
    # It stops being a shot and becomes one again.
    flight.get_by_role("button", name="Не бросать").click()
    expect(flight).to_have_count(0)
    stand.button("Запустить снарядом").click()
    expect(flight).to_be_visible()


def test_a_file_of_an_effect_goes_out_and_comes_back(stand):
    frame, page = stand.frame, stand.page
    stand.begin()
    with page.expect_download() as got:
        stand.command("Экспорт", "В файл")
    assert got.value.suggested_filename == "Knock.vfx.json"
    told = json.loads(got.value.path().read_text(encoding="utf-8"))
    assert told["schema"] == "sample.vfx/1.4" and len(told["layers"]) == 2
    told["layers"].append({**told["layers"][0], "id": "lost", "name": "Чужая", "asset": "nowhere.png"})
    stand.bring("Привезённый.vfx.json", told)
    expect(stand.title).to_have_value("Привезённый")
    expect(stand.layers).to_have_count(3)
    expect(frame.locator(".ef-said")).to_contain_text("Не нашлись картинки: nowhere.png")
    stand.button("Сохранить").click()
    expect(frame.locator(".cx-toast").last).to_contain_text("Нет картинок: nowhere.png")
    stand.layers.filter(has_text="Чужая").click()
    page.keyboard.press("Delete")
    stand.save(1)
    stand.bring("broken.vfx.json", b"{no")
    expect(frame.locator(".cx-toast").last).to_contain_text("это не файл эффекта")
    expect(stand.title).to_have_value("Привезённый")


def test_the_stand_holds_a_character_of_the_project(stand):
    frame = stand.frame
    stand.begin()
    stand.pause()
    frame.get_by_label("Текущая секунда").press("Home")   # nothing of the effect is seen yet: only what stands there is counted
    stand.scene_options()
    where = frame.get_by_label("Стенд", exact=True)
    empty = stand.seen()
    where.select_option(label="Персонаж")
    dummy = stand.seen()
    assert dummy > empty + 2000, (empty, dummy)
    who = frame.get_by_label("Кто на стенде")
    who.select_option(label="Аня")
    expect(who.locator("option:checked")).to_have_text("Аня")
    expect(frame.locator(".ef-standing [role=status]")).to_have_text("У модели нет скелета: двигаться она не может")
    with stand.page.expect_file_chooser() as chosen:
        who.select_option("file")
    chosen.value.set_files([{"name": "hero.glb", "mimeType": "model/gltf-binary", "buffer": bare_model(radius=.5)}])
    expect(who).to_have_value("own")
    expect(who.locator("option:checked")).to_have_text("hero.glb")
    assert abs(stand.seen() - dummy) > 500, "the model stands there instead of the dummy"
    with stand.page.expect_file_chooser() as chosen:
        who.select_option("file")
    chosen.value.set_files([{"name": "bad.glb", "mimeType": "model/gltf-binary", "buffer": b"nothing"}])
    expect(frame.locator(".ef-standing")).to_contain_text("Модель не открылась")
    expect(who).to_have_value("own")
    for kind in ("Пол", "Стена"):
        where.select_option(label=kind)
        expect(who).to_be_hidden()
        assert stand.seen() > empty + 2000
    where.select_option(label="Без окружения")
    expect(frame.locator(".ef-standing")).to_be_hidden()


def test_the_workshop_fits_every_window(stand):
    page, frame = stand.page, stand.frame
    stand.begin()
    stand.scene_options()
    frame.get_by_label("Стенд", exact=True).select_option(label="Персонаж")
    inner = next(f for f in page.frames if "/effects/" in f.url)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(300)
        over = inner.evaluate("""() => { const w = document.documentElement.clientWidth, inside = n => { for (let p = n.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p); if (o.overflowX !== 'visible') return true; } return false; };
          const box = s => document.querySelector(s).getBoundingClientRect(), stage = box('.ef-stage'), hits = [...document.querySelectorAll('.ef-scene-tools > *, .ef-playing > *, .ef-top > *')].filter(n => n.checkVisibility()).map(n => [n, n.getBoundingClientRect()]);
          return { page: document.documentElement.scrollWidth - w, stage: [stage.width, stage.height],
            out: [...document.querySelectorAll('.k-page main *')].filter(n => n.checkVisibility() && n.getBoundingClientRect().right > w + 1 && !inside(n)).slice(0, 4).map(n => n.className || n.tagName),
            over: hits.flatMap(([a, p], i) => hits.slice(i + 1).filter(([b, q]) => !a.contains(b) && Math.min(p.right, q.right) - Math.max(p.left, q.left) > 1 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1).map(([b]) => [a.textContent, b.textContent])) }; }""")
        assert over["page"] <= 0 and not over["out"] and not over["over"] and over["stage"][1] >= 200, (width, over)
        assert not edge_flaws(page), width
        for words in ("Файл", "Экспорт"):
            menu = stand.menu(words)
            menu.locator(".ef-menu-btn").click()
            place = menu.locator(".ef-menu-panel").bounding_box()
            assert place["x"] >= 0 and place["x"] + place["width"] <= width and not edge_flaws(page), (width, words, place)
            page.keyboard.press("Escape")
            expect(menu.locator(".ef-menu-panel")).to_be_hidden()
