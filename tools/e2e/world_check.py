"""«План мира» (V-22, V-146) in real Chromium over a real Studio with a throwaway project: the district and the house inside by one hand — things are pulled,
walls are moved, rooms are cut and joined, doors are put — and what is saved lies in the companion, the project's own files stay as they were.

    python -m pytest tools/e2e/world_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

import world_project as town  # noqa: E402
from buildbible.onboarding import world_map as wm  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402


class Stand:
    """The tool in the owner's Studio, the hand over its sheet and what is written for it."""

    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame, self.folder = page.frame_locator(".tv-shop-frame"), companion / "world" / town.MAP
        self.keep, self.head = self.frame.locator(".wp-keep"), self.frame.locator(".wp-right .wp-chosen h2")

    def open(self):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'world')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'world'), { project: p })", self.project)
        expect(self.frame.locator(".wp-layers li, .wp-card").first).to_be_visible()   # the page comes back in the mode it was left in
        self.inner = next(f for f in self.page.frames if "/workbench/ui/world/" in f.url)
        self.inner.wait_for_function("() => window.BBWorld?.housesAsked && !window.BBWorld.busy")

    def reload(self):
        self.page.reload()
        self.open()

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def mode(self, words):
        self.page.get_by_role("button", name=words, exact=True).first.click()   # the Studio's own bar holds the modes of a tool

    def tool(self, words):
        self.frame.locator(".wp-tool", has_text=words).click()
        self.settled()

    def inside(self, room="", level=""):
        self.mode("Редактор дома")
        expect(self.frame.locator(".wp-floors")).to_be_visible()
        if level:
            self.frame.locator(f".wp-tiles [data-id={level}]").click()
        if room:
            self.frame.locator(f".wp-tiles [data-id={room}]").click()
        self.settled()

    def checked(self):
        self.mode("Проверка карты")
        self.answered()

    def answered(self):
        self.inner.wait_for_function("() => { const { mode } = window.BBWorld; return mode.answer && !mode.stale && !mode.hint(); }")
        self.settled()

    def another(self, house, changes):
        """Somebody else saves the plan of a house while this page is open."""
        said = self.page.context.request.post(f"{self.base}/api/workbench/tools/world/action", headers={"Origin": self.base},
                                              data={"action": "house_save", "payload": {"project": self.project, "map": town.MAP, "house": house, "changes": changes, "base": ""}})
        assert said.ok, said.text()

    def filling(self, room="", level=""):
        """«Наполнение» with the house in it and one of its rooms."""
        self.mode("Наполнение")
        self.inner.wait_for_function("() => window.BBWorld.mode.id === 'fill' && window.BBWorld.store.rows.length")
        self.frame.get_by_role("combobox", name="Где ставить").select_option(town.HOUSE)
        expect(self.frame.locator(".wp-floors")).to_be_visible()
        for ident in filter(None, (level, room)):
            self.frame.locator(f".wp-tiles [data-id={ident}]").click()
        self.settled()

    def sending(self):
        self.mode("Отправка в игру")
        self.inner.wait_for_function("() => window.BBWorld.mode.id === 'send' && window.BBWorld.mode.told")
        self.settled()

    @property
    def engine(self):
        """The scene that is open in the engine, played by the double of the adapter."""
        return town.Engine(self.folder)

    def engine_answers(self, wrong=(), scene="Assets/Scenes/Town.unity"):
        """What the adapter in the engine does when it takes what was asked; ``wrong`` - the kinds of edits that have not come out."""
        asked = self.kept("send/request.json")
        self.engine.take(wrong=wrong, scene=scene)
        return asked

    def take(self, words):
        """A thing of the warehouse into the hand."""
        self.frame.get_by_role("searchbox", name="Найти на складе").fill(words)
        self.frame.locator(".wp-good[data-id]").first.click()
        self.settled()

    def put(self):
        return [e for e in self.inner.evaluate("() => window.BBWorld.work.edits") if e["op"] == "place"]

    def generator(self, kind="Посёлок", **rules):
        """The nine plans of small places: they are made in a moment. The first nine come by themselves, without a button."""
        self.mode("Генератор карт")
        self.inner.wait_for_function("() => window.BBWorld.mode.id === 'gen' && window.BBWorld.mode.rules")
        self.frame.get_by_role("group", name="Тип локации").get_by_role("button", name=kind, exact=True).click()
        self.made()
        expect(self.frame.locator(".wp-card canvas")).to_have_count(9)
        self.inner.evaluate("r => { Object.assign(window.BBWorld.mode.rules, r); window.BBWorld.show(); }", rules or {"size": 90, "houses": 3})
        self.settled()
        self.button("Предложить варианты").click()
        return self.made()

    def made(self):
        self.settled()
        self.inner.wait_for_function("() => { const m = window.BBWorld.mode; return !m.making && m.cards.filter(c => c.kind === m.kind).length === 9; }", timeout=60000)
        return self.plans()

    def plans(self):
        return self.inner.evaluate("() => { const m = window.BBWorld.mode; return m.cards.filter(c => c.kind === m.kind).map(c => c.plan); }")

    def card(self, words):
        return self.frame.locator(".wp-card").filter(has=self.frame.get_by_role("heading", name=words))

    def settled(self):
        """What was asked to be drawn is drawn, and what was changing its size smoothly has come to it.
        What lies in a folded block is not waited for: the browser puts off the end of its changes until it is unfolded."""
        self.inner.evaluate("""async () => {
            await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
            await Promise.all(document.getAnimations().filter(a => Number.isFinite(a.effect.getComputedTiming().endTime) && a.effect.target?.checkVisibility()).map(a => a.finished.catch(() => null)));
        }""")

    def at(self, x, z):
        """A point of the plan on the screen of the page."""
        px, py = self.inner.evaluate("([x, z]) => window.BBWorld.sheet.toScreen(x, z)", [x, z])
        box = self.frame.locator(".wp-canvas").bounding_box()
        return box["x"] + px, box["y"] + py

    def clear(self, x, z):
        """The point of the plan is not under a panel that lies over the sheet: the hand could not reach it."""
        over = self.inner.evaluate("([x, z]) => { const r = window.BBWorld.sheet.canvas.getBoundingClientRect(), [px, py] = window.BBWorld.sheet.toScreen(x, z), at = document.elementFromPoint(r.x + px, r.y + py); return at === window.BBWorld.sheet.canvas ? '' : at?.className || 'nothing'; }", [x, z])
        assert not over, f"({x}, {z}) is under {over}"

    def click(self, x, z, **more):
        self.clear(x, z)
        self.page.mouse.move(*self.at(x, z))
        self.page.mouse.click(*self.at(x, z), **more)
        self.settled()

    def pull(self, start, end):
        self.clear(*start)
        mouse, a, b = self.page.mouse, self.at(*start), self.at(*end)
        mouse.move(*a)
        mouse.down()
        for part in (.3, .7, 1):
            mouse.move(a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part)
        mouse.up()
        self.settled()

    def value(self, label):
        return float(self.frame.get_by_role("spinbutton", name=label, exact=True).first.input_value())

    def room(self, ident):
        return self.inner.evaluate("id => window.BBWorld.modes.get('house').plan.areas.find(r => r.id === id) || null", ident)

    def link(self, ident):
        return self.inner.evaluate("id => window.BBWorld.modes.get('house').plan.links.find(r => r.id === id) || null", ident)

    def rooms(self):
        return self.inner.evaluate("() => { const m = window.BBWorld.modes.get('house'); return m.plan.areas.filter(r => r.level === m.level).map(r => r.name); }")

    def save(self):
        self.button("Сохранить").click()
        expect(self.keep).to_contain_text("Всё сохранено")

    def kept(self, name):
        file = self.folder / name
        return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}

    def changes(self):
        return self.kept("plans.json").get("houses", {}).get(town.HOUSE, {}).get("changes", {})


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def stand(browser, tmp_path):
    product, companion = tmp_path / "game", tmp_path / "comp"
    files = town.files()
    with running(tmp_path / "state") as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        town.put_map(companion)
        made = Stand(studio[1], page, product, companion, project)
        made.files = files
        made.open()
        yield made
    assert {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()} == files, "the project's own files are not touched"


def test_the_district_a_thing_is_put_moved_and_taken_back(stand):
    stand.tool("Проп")
    stand.frame.locator(".wp-stock [data-id='Assets/Bench.prefab']").click()
    stand.click(20, 10)
    stand.tool("Перемещение")
    expect(stand.head).to_have_text("Скамья")
    stand.pull((20, 10), (24, 12))
    assert (stand.value("X"), stand.value("Z")) == (24, 12)
    stand.tool("Масштаб")
    stand.frame.get_by_role("spinbutton", name="Масштаб").fill("2")
    stand.page.keyboard.press("Enter")
    stand.tool("Отмена")
    assert stand.value("Масштаб") == 1
    stand.tool("Повтор")
    assert stand.value("Масштаб") == 2
    stand.save()
    edit, = stand.kept("edits.json")["edits"]
    assert (edit["op"], edit["x"], edit["z"], edit["scale"]) == ("place", 24, 12, 2)
    stand.reload()
    expect(stand.frame.locator(".wp-part", has_text="Правки").locator("li")).to_have_count(1)


def test_a_map_from_a_file_keeps_its_name_and_takes_another(stand):
    dump = {**town.district(), "objects": [town.slab("Земля", -30, -30, 30, 30, y=0.0), town.box("house-1__house", -10, 0, -6, -2, 5, 4), town.box("Скала", 8, 0, 8, 14, 6, 13)], "instances": [], "lights": []}
    stand.frame.locator("input[type=file]").set_input_files({"name": "Тихий остров.json", "mimeType": "application/json", "buffer": json.dumps(dump).encode()})
    maps = stand.frame.get_by_role("combobox", name="Карта")
    expect(maps).to_have_value("tikhiy-ostrov")
    expect(maps.locator("option:checked")).to_have_text("Тихий остров")
    expect(stand.frame.locator(".wp-layers")).to_contain_text("Камни и скалы")
    expect(stand.frame.locator(".wp-right")).to_contain_text("Дом 1")
    for name, seen in (("Остров бурь", "Остров бурь"), ("", "tikhiy-ostrov")):
        stand.button("Назвать карту").click()
        window = stand.frame.get_by_role("dialog", name="Название карты")
        window.get_by_role("textbox").fill(name)
        window.get_by_role("button", name="Сохранить").click()
        expect(window).to_have_count(0)
        expect(maps.locator("option:checked")).to_have_text(seen)
    stand.reload()
    expect(maps.locator("option:checked")).to_have_text("tikhiy-ostrov")


def test_roads_and_a_platform_are_drawn_by_clicks(stand):
    stand.tool("Дорога")
    stand.click(12, 20)
    stand.click(30, 20)
    stand.page.mouse.dblclick(*stand.at(30, 5))
    stand.settled()
    stand.tool("Площадка")
    for corner in ((14, 0), (18, 0), (18, 4)):
        stand.click(*corner)
    stand.page.keyboard.press("Enter")
    stand.save()
    road, slab = stand.kept("edits.json")["edits"]
    assert road["points"] == [12, 20, 30, 20, 30, 5] and slab["op"] == "platform" and len(slab["points"]) == 6


def test_the_house_opens_from_the_district_and_a_thing_carries_what_stands_on_it(stand):
    stand.click(-12, 6)
    expect(stand.head).to_have_text("TownHouse")
    stand.button("Внутрь дома").click()
    expect(stand.frame.locator(".wp-floors")).to_be_visible()
    assert stand.rooms() == ["Прихожая", "Кухня", "Кладовая"]
    stand.inside("G2")
    stand.click(-12.8, 7.2)
    expect(stand.head).to_have_text("Стол")
    expect(stand.frame.locator(".wp-facts")).to_contain_text("Чашка")
    stand.pull((-12.8, 7.2), (-12.3, 6.7))
    assert (stand.value("X"), stand.value("Z")) == (-12, 6.5)
    stand.save()
    edits = {e["target"]: e for e in stand.kept("edits.json")["edits"]}
    assert (edits["obj-table"]["x"], edits["obj-table"]["z"]) == (-12, 6.5) and (edits["obj-cup"]["x"], edits["obj-cup"]["y"]) == (-11.8, 0.75), "the cup goes with the table"
    assert not stand.changes(), "a moved thing is no change of the plan"


def test_what_stands_in_the_scene_without_the_plan_is_moved_like_the_rest(stand):
    dump = town.scene()
    dump["instances"] += [town.stands("basket", "House/Fill/G3/basket/Model", "Assets/Props/basket.fbx", [-14, 0, 12], [0.6, 0.4, 0.6]),
                          town.stands("vase", "House/Furniture/O1_Table/OnTop/vase/Model", "Assets/Props/vase.fbx", [-12.9, 0.95, 7.2], [0.3, 0.4, 0.3], foot=0.2)]    # a model made about its middle
    town.put_map(stand.companion, dump)
    stand.reload()
    stand.inside("G3", "G")
    stand.click(-14, 12)
    expect(stand.head).to_have_text("Корзина")
    expect(stand.frame.locator(".wp-right .wp-chosen")).to_contain_text("Стоит в сцене")
    stand.pull((-14, 12), (-13, 11.5))
    stand.save()
    edit, = stand.kept("edits.json")["edits"]
    assert (edit["op"], edit["target"], edit["x"], edit["z"], edit["y"]) == ("move", "basket", pytest.approx(-13, abs=0.1), pytest.approx(11.5, abs=0.1), 0)
    stand.inside("G2", "G")
    stand.click(-12.9, 7.2)
    expect(stand.head).to_have_text("Ваза")
    expect(stand.frame.locator(".wp-facts")).to_contain_text("Стол")
    stand.pull((-12.9, 7.2), (-12.6, 7.1))
    assert stand.value("Высота") == .95, "it stands on the table with its bottom and does not sink into it"
    stand.pull((-12.6, 7.1), (-14, 8.2))
    assert stand.value("Высота") == .2
    # it is taken away, sent, and the scene is exported without it: the list still knows what it was, and it can be put back
    stand.inside("G3", "G")
    stand.click(-13, 11.5)
    stand.button("Убрать из сцены").click()
    stand.save()
    dump["instances"] = [i for i in dump["instances"] if i["id"] != "basket"]
    town.put_map(stand.companion, dump)
    stand.reload()
    stand.inside("G3", "G")
    expect(stand.frame.locator(".wp-right")).to_contain_text("Корзина")
    assert "GlobalObjectId" not in stand.frame.locator(".wp-right").inner_text()
    stand.click(-14, 12)
    expect(stand.head).to_have_text("Корзина")
    stand.button("Вернуть на место").click()
    stand.save()
    assert [e["target"] for e in stand.kept("edits.json")["edits"]] == ["vase"]


def test_the_pictures_and_drawings_of_the_house_lie_beside_its_plan(stand):
    from PIL import Image
    folder = stand.product / "docs/house/drawings"
    folder.mkdir()
    Image.new("RGB", (640, 480), "#c8b28a").save(folder / "G_render.png")
    Image.new("RGB", (640, 480), "#8ab2c8").save(folder / "U_render.png")
    script = "<script>parent.document.title = 'no'</script>"
    (folder / "07_SECTION_S1.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20" width="400" height="200">{script}<rect width="40" height="20" fill="#7a5"/></svg>', encoding="utf-8")
    (folder / "ATLAS.pdf").write_bytes(b"%PDF-1.4\n")
    stand.files.update({f"docs/house/drawings/{p.name}": p.read_bytes() for p in folder.iterdir()})   # the project has them: the tool only reads
    stand.reload()
    stand.inside(level="G")
    part = stand.frame.locator(".wp-part", has_text="Материалы плана")
    part.scroll_into_view_if_needed()
    seen = "() => [...document.querySelectorAll('.wp-papers img')].map(i => i.complete && i.naturalWidth > 0)"
    stand.inner.wait_for_function(f"() => ({seen})().length === 2 && ({seen})().every(Boolean)")
    expect(part.locator(".wp-good-name")).to_have_text(["Рендер", "Разрез S1"])
    expect(part.get_by_role("link")).to_have_attribute("download", "ATLAS.pdf")
    part.locator(".wp-good").first.click()
    window = stand.frame.get_by_role("dialog", name="Материалы плана")
    expect(window.get_by_role("img")).to_have_attribute("alt", "Рендер · Первый этаж")
    window.get_by_role("button", name="Следующий").click()
    expect(window.get_by_role("img")).to_have_attribute("alt", "Рендер · Второй этаж")
    window.get_by_role("combobox", name="Что показать").select_option(label="Разрез S1 — 07_SECTION_S1.svg")
    stand.inner.wait_for_function("() => document.querySelector('.wp-paper-in img')?.naturalWidth > 0")
    assert stand.inner.evaluate("() => document.title") != "no", "a script inside a drawing does not run"
    window.get_by_role("button", name="Крупно").click()
    expect(window.get_by_role("button", name="Вписать в окно")).to_be_focused()
    stand.page.keyboard.press("Escape")
    expect(window).to_have_count(0)
    stand.inside(level="U")
    expect(part.locator(".wp-good").first).to_have_attribute("data-path", "docs/house/drawings/U_render.png")
    Image.new("RGB", (64, 48), "#333333").save(folder / "U_sketch.png")
    stand.files["docs/house/drawings/U_sketch.png"] = (folder / "U_sketch.png").read_bytes()
    stand.frame.get_by_role("button", name="Перечитать").first.click()      # the floor stays open, a new picture is there; nothing breaks while the plan is read anew
    expect(part.locator(".wp-good-name")).to_have_text(["Рендер", "Набросок", "Разрез S1"])


def test_a_wall_goes_with_both_rooms_and_the_doors_in_it(stand):
    stand.inside()
    stand.tool("Стены")
    stand.pull((-15, 8.5), (-16, 8.5))
    assert stand.room("G1")["polygon"][1][0] == -16.1 and stand.room("G2")["polygon"][0][0] == -15.9 and stand.room("G3")["polygon"][0][0] == -15.9
    assert (stand.link("D2")["at"], stand.link("D3")["at"]) == (-16, -16)
    stand.page.keyboard.press("Control+z")
    stand.settled()
    assert stand.link("D2")["at"] == -15 and "несохран" not in stand.keep.inner_text()


def test_a_room_is_cut_by_a_wall_gets_a_door_and_is_joined_again(stand):
    stand.inside()
    stand.tool("Стены")
    stand.click(-12.5, 11)   # the store is wider than deep: the wall stands across its longer side
    assert stand.rooms() == ["Прихожая", "Кухня", "Кладовая", "Кладовая, часть"]
    new = stand.inner.evaluate("() => window.BBWorld.sel.id")
    stand.tool("Двери")
    stand.click(-12.5, 10)
    door = stand.inner.evaluate("() => window.BBWorld.modes.get('house').plan.links.at(-1)")
    assert sorted(door["between"]) == sorted(["G3", new]) and door["axis"] == "x" and door["at"] == -12.5
    stand.save()
    assert new in stand.changes()["areas"] and door["id"] in stand.changes()["links"]
    stand.reload()
    stand.inside()
    stand.click(-12.5, 11.5)
    stand.button("Убрать стену").click()
    assert stand.rooms() == ["Прихожая", "Кухня", "Кладовая"] and stand.link(door["id"]) is None, "the door went with the wall"
    stand.save()
    assert stand.changes() == {}, "the house is as it was measured again"


def test_a_window_a_stair_a_way_and_a_new_floor(stand):
    stand.inside()
    stand.tool("Окна")
    stand.click(-12.5, 5.1)
    stand.tool("Пути")
    low = stand.frame.locator(".wp-keep").bounding_box()
    for at in ((-16, 8), (-16, 10)):
        stand.click(*at)
    assert stand.frame.locator(".wp-keep").bounding_box() == low, "«Сохранить» does not run under the hand that comes to the plan"
    stand.page.keyboard.press("Enter")
    stand.button("Добавить этаж").click()
    stand.button("Сверху").click()
    expect(stand.frame.locator(".wp-tiles.is-floors")).to_contain_text("Новый этаж")
    stand.frame.locator(".wp-tiles [data-id=U]").click()
    stand.settled()
    stand.tool("Лестница")
    stand.pull((-14, 6), (-13, 10))
    expect(stand.head).to_have_text("Лестница на новый этаж")
    stand.save()
    got = stand.changes()
    assert next(iter(got["windows"].values()))["area"] == "G2" and next(iter(got["paths"].values()))["points"] == [[-16, 8], [-16, 10]]
    stair = next(iter(got["stairs"].values()))
    assert stair["levels"] == ["U", "L1"] and stair["path"][0][1] == 3 and stair["path"][1][1] == got["levels"]["L1"]["y"] == 5.9


def test_a_thing_from_the_list_stands_on_the_floor_of_its_room(stand):
    stand.inside("U1", "U")
    stand.tool("Мебель")
    stand.frame.get_by_role("searchbox", name="Найти на складе").fill("диван")
    stand.frame.locator(".wp-stock [data-id='Assets/Props/Sofa.fbx']").click()
    stand.click(-15, 9)
    stand.tool("Выбор")
    expect(stand.head).to_have_text("Диван")
    stand.page.keyboard.press("r")
    stand.save()
    edit, = stand.kept("edits.json")["edits"]
    assert (edit["y"], edit["yaw"], edit["centre"]) == (3, 15, True), "the floor above is three metres up"


def test_a_room_is_filled_by_its_kind_and_what_the_hand_moved_stays(stand):
    stand.filling("G2")
    stand.button("Наполнить: Кухня").click()
    told = stand.frame.locator(".wp-told")
    expect(told).to_contain_text("Нет на складе, стоят заглушки")
    first = stand.put()
    assert first and all(-14.9 <= e["x"] <= -10.2 and 5.2 <= e["z"] <= 8.9 for e in first)
    expect(stand.frame.locator("[data-part=fill-missing], .wp-part", has_text="Нет на складе").locator("[data-id='Мойка']")).to_be_visible()
    sink = next(e for e in first if e["name"] == "Мойка")
    stand.click(sink["x"], sink["z"])
    expect(stand.head.first).to_have_text("Мойка")
    stand.page.keyboard.press("r")
    moved = next(e for e in stand.put() if e["id"] == sink["id"])
    assert moved["yaw"] != sink["yaw"]
    stand.frame.locator(".wp-tiles [data-id=G2]").click()
    before = stand.inner.evaluate("() => JSON.stringify(window.BBWorld.work.edits)")
    stand.button("Другая расстановка").click()
    stand.inner.wait_for_function("was => JSON.stringify(window.BBWorld.work.edits) !== was", arg=before)
    second = stand.put()
    assert moved in second and sum(e["name"] == "Мойка" for e in second) == 1, "what was moved by hand stays and is counted"
    assert {(e["name"], e["x"], e["z"]) for e in second} != {(e["name"], e["x"], e["z"]) for e in first}
    stand.save()
    assert stand.kept("edits.json")["edits"] == second
    stand.checked()
    assert not stand.inner.evaluate("() => window.BBWorld.mode.answer.problems.filter(p => p.kind === 'shut' || p.kind === 'cut').length"), "everyone still gets everywhere"


def test_things_are_put_one_by_the_wall_in_a_row_by_a_brush_and_rubbed_out(stand):
    stand.filling("U1", "U")
    stand.take("диван")
    stand.click(-15, 12.4)
    sofa, = stand.put()
    assert (sofa["prefab"], sofa["y"], sofa["yaw"]) == ("Assets/Props/Sofa.fbx", 3, 180) and 12.3 < sofa["z"] < 12.4, "its back is by the wall"
    stand.take("стул")
    stand.button("Рядом").click()
    stand.pull((-17, 8), (-13, 8))
    chairs = [e for e in stand.put() if e["name"] == "Стул"]
    assert len(chairs) == 6 and {e["z"] for e in chairs} == {8} and {e["yaw"] for e in chairs} == {180}
    stand.frame.get_by_role("button", name="Отменить последнее").click()
    assert len(stand.put()) == 1, "a row is one step back"
    stand.button("Рассыпать").click()
    stand.pull((-17, 8), (-13, 8))
    strewn = len(stand.put()) - 1
    assert strewn > 2
    stand.button("Ластик").click()
    stand.pull((-17, 8), (-13, 8))
    assert len(stand.put()) < strewn
    stand.frame.get_by_role("button", name="Отменить последнее").click()
    assert len(stand.put()) == strewn + 1


def test_a_stand_in_gives_its_place_to_a_thing_of_the_warehouse(stand):
    stand.filling("U1", "U")
    stand.frame.locator(".wp-good.is-stub").click()
    stand.frame.get_by_role("combobox", name="Что это будет").select_option(label="Диван")
    stand.click(-15, 9)
    stub, = stand.put()
    assert stub["name"] == "Диван" and "prefab" not in stub and len(stub["stub"]) == 3
    stand.button("Выбор").click()
    stand.click(stub["x"], stub["z"])
    stand.take("диван")
    stand.button("Поставить вместо неё «Диван»").click()
    thing, = stand.put()
    assert thing["prefab"] == "Assets/Props/Sofa.fbx" and "stub" not in thing and thing["id"] == stub["id"]
    stand.save()
    assert stand.kept("edits.json")["edits"] == [thing]


def test_what_another_has_saved_meanwhile_stays_beside_mine(stand):
    stand.inside("G2")
    stand.frame.get_by_role("textbox", name="Название").fill("Столовая")
    stand.page.keyboard.press("Tab")
    stand.another(town.HOUSE, {"areas": {"G3": {"name": "Склад"}}})
    stand.save()
    assert stand.changes() == {"areas": {"G3": {"name": "Склад"}, "G2": {"name": "Столовая"}}} and stand.rooms() == ["Прихожая", "Столовая", "Склад"]


def test_two_rooms_drawn_at_once_by_two_are_two_rooms(stand):
    stand.inside("G2")
    stand.tool("Стены")
    stand.click(-12.5, 7)
    mine, = [i for i in stand.inner.evaluate("() => Object.keys(window.BBWorld.work.changes.areas)") if i != "G2"]
    name = stand.room(mine)["name"]
    stand.another(town.HOUSE, {"areas": {mine: {"level": "U", "name": "Чулан", "polygon": town.rect(-12, 5.2, -10.2, 7)}}})
    stand.save()
    kept = stand.changes()["areas"]
    assert kept[mine]["name"] == "Чулан" and [r["name"] for i, r in kept.items() if i not in ("G2", mine)] == [name], "neither has gone over the other"


def test_a_house_that_is_not_opened_is_not_checked_in_place_of_another(stand):
    stand.another("Сарай", {"levels": {"L1": {"name": "Первый этаж", "y": 0, "height": 2.7, "walls": True}}, "areas": {"L1-1": {"level": "L1", "name": "Склад", "polygon": town.rect(0, 0, 5, 4)}}})
    stand.inner.evaluate("() => window.BBWorld.loadHouses(true)")
    stand.inside("G2")
    stand.frame.get_by_role("textbox", name="Название").fill("Столовая")
    stand.page.keyboard.press("Tab")
    stand.checked()
    where = stand.frame.get_by_role("combobox", name="Что проверить")
    where.select_option("Сарай")
    stand.button("Отмена").click()
    stand.answered()
    assert where.input_value() == town.HOUSE == stand.inner.evaluate("() => window.BBWorld.mode.answer.house")
    where.select_option("Сарай")
    stand.button("Не сохранять").click()
    stand.answered()
    assert where.input_value() == "Сарай" == stand.inner.evaluate("() => window.BBWorld.mode.answer.house") and not stand.changes()


def test_a_house_without_a_plan_is_drawn(browser, tmp_path):
    product, companion = tmp_path / "game", tmp_path / "comp"
    with running(tmp_path / "state") as studio, owner_page(browser, studio, product, companion, {"readme.txt": b"-"}) as (page, project):
        town.put_map(companion, town.district())
        stand = Stand(studio[1], page, product, companion, project)
        stand.open()
        stand.mode("Редактор дома")
        stand.button(town.HOUSE).click()
        expect(stand.frame.locator(".wp-floors")).to_contain_text("Комната 1")
        assert stand.room("L1-1")["polygon"] == [[-19.8, 5.2], [-10.2, 5.2], [-10.2, 12.8], [-19.8, 12.8]]


def test_the_check_finds_a_narrow_door_shows_it_and_leads_to_it(stand):
    stand.inside()
    stand.click(-15, 11)
    expect(stand.head).to_have_text("Дверь")
    width = stand.frame.get_by_role("spinbutton", name="Ширина", exact=True)
    width.fill("0.45")
    stand.page.keyboard.press("Tab")
    stand.checked()
    found = stand.frame.locator(".wp-problem")
    expect(found).to_have_count(1)
    expect(found).to_contain_text("Дверь узкая: 0,45 м")
    expect(stand.frame.locator("[data-sum=percent]")).not_to_contain_text("100")
    found.get_by_role("button", name="Показать").click()
    stand.settled()
    assert stand.inner.evaluate("() => { const { me } = window.BBWorld.mode.eyes; return Math.hypot(me.x + 15, me.z - 11) < 1.5 && me.level === 'G'; }"), "the eyes stand before the door"
    stand.clear(-15, 11)
    found.get_by_role("button", name="Исправить").click()
    expect(stand.head).to_have_text("Дверь")
    width.fill("0.9")
    stand.page.keyboard.press("Tab")
    stand.checked()
    expect(stand.frame.locator(".wp-found h2")).to_have_text("Найдено проблем: 0")
    assert not stand.changes(), "a check saves nothing"


def test_a_walk_by_the_eyes_goes_up_the_stair_and_by_hand(stand):
    stand.inside()
    stand.checked()
    assert not stand.inner.evaluate("() => window.BBWorld.mode.eyes.broken")
    stand.frame.get_by_role("slider", name="Скорость").fill("4")
    stand.button("Старт").click()
    stand.inner.wait_for_function("() => window.BBWorld.mode.eyes.me.level === 'U' && !window.BBWorld.mode.eyes.going")
    expect(stand.frame.get_by_role("combobox", name="Этаж")).to_have_value("U")
    expect(stand.frame.locator(".wp-facts-of")).to_contain_text("Спальня")
    seen = stand.inner.evaluate("""() => { const { canvas } = window.BBWorld.mode.eyes, c = document.createElement('canvas'); c.width = c.height = 40; window.BBWorld.mode.eyes.draw();
        return new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => { window.BBWorld.mode.eyes.look(); const g = c.getContext('2d'); g.drawImage(canvas, 0, 0, 40, 40); done(new Set([...new Uint32Array(g.getImageData(0, 0, 40, 40).data.buffer)]).size); }))); }""")
    assert seen > 8, "there is a room before the eyes, not an empty picture"
    stand.click(-14, 8)
    before = stand.inner.evaluate("() => ({ ...window.BBWorld.mode.eyes.me })")
    assert abs(before["x"] + 14) < .1 and abs(before["z"] - 8) < .1
    stand.frame.locator(".wp-eyes").focus()
    stand.page.keyboard.down("ArrowUp")
    stand.inner.wait_for_function("([x, z]) => { const { me } = window.BBWorld.mode.eyes; return Math.hypot(me.x - x, me.z - z) > .3; }", arg=[before["x"], before["z"]])
    stand.page.keyboard.up("ArrowUp")


def test_the_district_is_walked_from_the_street_to_the_house(stand):
    stand.mode("Проверка карты")
    stand.answered()
    expect(stand.frame.locator(".wp-found h2")).to_have_text("Найдено проблем: 0")
    expect(stand.frame.locator(".wp-body")).to_have_count(2)
    stand.frame.get_by_role("combobox", name="Что проверить").select_option(town.HOUSE)
    stand.answered()
    expect(stand.frame.get_by_role("combobox", name="Этаж")).to_be_visible()


def test_nine_plans_what_is_liked_is_locked_and_the_chosen_one_becomes_a_map(stand):
    first = stand.generator()
    expect(stand.frame.locator(".wp-card canvas")).to_have_count(9)
    expect(stand.button("Применить выбранный в проект")).to_be_disabled()
    stand.card("Квартальный").get_by_role("button", name="Закрепить", exact=True).click()
    square = stand.card("Центральная площадь")
    square.get_by_role("button", name="Закрепить", exact=True).click()
    square.get_by_role("button", name="Дома", exact=True).click()
    square.get_by_role("button", name="Выбрать для проекта").click()
    expect(stand.frame.locator(".wp-pinned")).to_contain_text("2 варианта закреплено: 2, 3")
    stand.button("Перегенерировать остальные 8").click()
    second = stand.made()
    assert second[1] == first[1], "the locked plan has not moved"
    assert [k for k in ("plaza", "roads", "water", "houses") if second[2][k] != first[2][k]] == ["houses"], "of the plan locked in parts only the open part is new"
    assert all(a != b for n, (a, b) in enumerate(zip(first, second)) if n not in (1,))
    stand.button("Вернуть прежние").click()
    stand.settled()
    assert stand.plans() == first
    stand.page.wait_for_timeout(900)      # the cards go to the project half a second after the last change
    stand.reload()
    stand.mode("Генератор карт")
    expect(stand.frame.locator(".wp-card.is-pinned")).to_have_count(2)
    assert stand.plans() == first, "the next day the plans are where they were left"
    stand.card("Центральная площадь").get_by_role("button", name="Крупно").click()
    expect(stand.frame.locator(".wp-big")).to_contain_text("Дойти можно до всего")
    stand.page.keyboard.press("Escape")
    stand.button("Применить выбранный в проект").click()
    stand.frame.get_by_label("Имя карты").fill("Слобода")
    stand.button("Создать карту").click()
    stand.inner.wait_for_function("() => window.BBWorld.mode.id === 'district' && !window.BBWorld.busy && window.BBWorld.data?.analysis.source.kind === 'made'", timeout=60000)
    folder = stand.companion / "world" / "Sloboda"
    assert len(json.loads((folder / "made.json").read_text(encoding="utf-8"))["variant"]["plan"]["houses"]) == len(first[2]["houses"])
    assert stand.inner.evaluate("() => window.BBWorld.data.analysis.houses.length") == len(first[2]["houses"])
    assert (folder / "plans.json").is_file(), "the houses have rooms: nobody asked to leave them empty"
    stand.button("Убрать карту").click()
    stand.button("Убрать").click()
    stand.inner.wait_for_function("() => !window.BBWorld.busy && window.BBWorld.map === 'Town'")
    assert not folder.exists() and list((stand.companion / "world" / "_removed").iterdir())


def test_nine_houses_the_liked_floor_is_locked_and_the_chosen_one_opens_with_its_rooms(stand):
    first = stand.generator("Дом", area=130, floors=2, bedrooms=2)
    floor = lambda p, low: [a for a in p["areas"] if (a["level"] in ("F1", "OUT")) == low]
    stand.card("Коридор насквозь").get_by_role("button", name="Закрепить", exact=True).click()
    wing = stand.card("С крылом")
    lock = wing.get_by_role("button", name="Закрепить", exact=True)
    lock.click()
    wing.get_by_role("button", name="Коридор и лестница", exact=True).click()
    expect(lock).to_be_visible()      # the rooms are set free with the walls they lean on: nothing is left locked
    lock.click()
    wing.get_by_role("button", name="Верхние этажи", exact=True).click()
    stand.button("Перегенерировать остальные 8").click()
    second = stand.made()
    assert second[0] == first[0] and second[5]["frame"] == first[5]["frame"] and floor(second[5], True) == floor(first[5], True)
    assert all(a != b for a, b in zip(first[1:5], second[1:5]))
    wing.get_by_role("button", name="Выбрать для проекта").click()
    stand.button("Применить выбранный в проект").click()
    stand.frame.get_by_label("Имя карты").fill("Дом с крылом")
    stand.button("Создать карту").click()
    stand.inner.wait_for_function("() => window.BBWorld.mode.id === 'house' && !window.BBWorld.busy && window.BBWorld.mode.plan?.areas.length && window.BBWorld.map === 'Dom_s_krylom'", timeout=60000)
    assert [a["name"] for a in stand.inner.evaluate("() => window.BBWorld.mode.plan.areas")] == [a["name"] for a in second[5]["areas"]]
    expect(stand.frame.locator(".wp-floors").get_by_role("button", name="Второй этаж")).to_be_visible()
    stand.mode("Редактор района")
    x0, x1 = stand.inner.evaluate("() => { const { bounds } = window.BBWorld.data.analysis, s = window.BBWorld.sheet; return [s.toScreen(bounds[0], 0)[0], s.toScreen(bounds[2], 0)[0]]; }")
    assert x1 - x0 > 0.5 * min(stand.frame.locator(".wp-canvas").bounding_box()[k] for k in ("width", "height")), "another map is seen whole and not by the scale of the last one"
    stand.mode("Проверка карты")
    stand.answered()
    expect(stand.frame.locator("[data-sum=count]")).to_contain_text("Проблем: 0")


def test_a_land_keeps_its_relief_and_is_walked_from_place_to_place(stand):
    first = stand.generator("Местность", size=140, relief=25, woods=30)
    card = stand.card("Каньон")
    card.get_by_role("button", name="Закрепить", exact=True).click()
    card.get_by_role("button", name="Лес и камни", exact=True).click()      # the wood is set free, the relief and the trails stay
    stand.button("Перегенерировать остальные 9").click()
    second = stand.made()
    was, now = (next(p for p in all_ if p["layout"] == "canyon") for all_ in (first, second))
    assert now["heights"] == was["heights"] and now["trails"] == was["trails"] and now["trees"] != was["trees"]
    card.get_by_role("button", name="Выбрать для проекта").click()
    stand.button("Применить выбранный в проект").click()
    stand.frame.get_by_label("Имя карты").fill("Каньон")
    stand.button("Создать карту").click()
    stand.inner.wait_for_function("() => window.BBWorld.mode.id === 'district' && !window.BBWorld.busy && window.BBWorld.map === 'Kanon'", timeout=60000)
    expect(stand.frame.locator(".wp-layers").get_by_text("Рельеф")).to_be_visible()
    heights = stand.inner.evaluate("() => window.BBWorld.data.points.map(p => [window.BBWorld.ground(p.at[0], p.at[2]), p.at[1]])")
    assert len(heights) == 4 and all(abs(a - b) < 0.2 for a, b in heights), "the plan knows how high its places are"
    stand.mode("Проверка карты")
    stand.answered()
    expect(stand.frame.locator(".wp-ok")).to_have_text("Дойти можно до каждого места.")
    stand.frame.get_by_label("Куда", exact=True).select_option(label="Стоянка")
    stand.answered()
    assert stand.inner.evaluate("() => window.BBWorld.mode.answer.bodies[0].route.to") == "camp"


def test_a_map_is_drawn_by_hand_and_nine_places_are_made_by_it(stand):
    stand.mode("Рисунок карты")
    sheet = stand.frame.locator(".wp-heat-map")
    expect(sheet).to_be_visible(timeout=15000)
    expect(stand.button("Построить по рисунку")).to_be_disabled()

    def draw(*points):
        b = sheet.bounding_box()
        at = [(b["x"] + u * b["width"], b["y"] + (1 - v) * b["height"]) for u, v in points]
        stand.page.mouse.move(*at[0])
        stand.page.mouse.down()
        for p in at[1:]:
            stand.page.mouse.move(*p, steps=8)
        stand.page.mouse.up()
    layer = lambda name: stand.frame.locator(f'.wp-sk-layers [data-id="{name}"]').click()
    draw((0.2, 0.8), (0.3, 0.85))
    layer("water")
    draw((0.01, 0.45), (0.5, 0.5), (0.99, 0.55))
    layer("roads")
    draw((0.45, 0.01), (0.5, 0.5), (0.55, 0.99))
    layer("homes")
    draw((0.7, 0.7), (0.85, 0.75))
    expect(stand.frame.locator(".wp-heat-state")).to_have_text("Сохранено", timeout=5000)
    stand.button("Назад").click()
    assert stand.inner.evaluate("() => window.BBWorld.mode.drawing.homes.every(v => !v)"), "a step back takes the houses away"
    stand.button("Вперёд").click()
    stand.button("Построить по рисунку").click()
    stand.inner.wait_for_function("() => { const m = window.BBWorld.mode; return m.id === 'gen' && !m.making && m.cards.filter(c => c.kind === 'drawn').length === 9; }", timeout=90000)
    expect(stand.frame.locator(".wp-card canvas")).to_have_count(9)
    assert len(list((stand.companion / "world" / "sketches").glob("*.json"))) == 1


def test_a_drawing_goes_back_step_by_step_and_two_windows_do_not_spoil_it(stand):
    save = "([id, title, base, water]) => window.BBWorld.act('sketch_save', { id, base, sketch: { title, water: Array(128).fill((water ? '1' : '0').repeat(128)), homes: Array(128).fill('1'.repeat(8) + '0'.repeat(120)) } })"
    old, last = (stand.inner.evaluate(save, ["", title, "", False]) for title in ("Долина", "Берег"))
    wet, state = lambda: stand.inner.evaluate("() => window.BBWorld.mode.drawing.water.some(Boolean)"), stand.frame.locator(".wp-heat-state")
    stand.mode("Генератор карт")
    stand.frame.get_by_role("button", name="По рисунку").click()
    stand.frame.get_by_role("combobox", name="Рисунок").select_option(label="Долина")
    stand.button("Открыть").click()
    names = stand.frame.get_by_role("combobox", name="Рисунок")
    expect(names.locator("option:checked")).to_have_text("Долина", timeout=15000)

    top = stand.frame.get_by_role("spinbutton", name="Самое высокое")
    top.fill("80")
    top.press("Tab")
    stand.frame.locator('.wp-sk-layers [data-id="water"]').click()
    stand.button("Заливка").click()
    stand.frame.locator(".wp-heat-map").click()
    assert wet()
    stand.button("Назад").click()
    assert not wet()
    stand.button("Назад").click()
    assert not wet() and stand.inner.evaluate("() => window.BBWorld.mode.drawing.scale[1]") == 40, "what was taken back does not return with the step before it"
    expect(state).to_have_text("Сохранено", timeout=5000)

    base = stand.inner.evaluate("id => window.BBWorld.act('sketch', { id }).then(r => r.sha256)", old["id"])
    stand.inner.evaluate(save, [old["id"], "Долина", base, True])      # another window
    stand.frame.locator(".wp-heat-map").click()
    stand.button("Отмена").click(timeout=5000)
    expect(state).to_contain_text("изменён в другом окне")
    names.select_option(label="Берег")
    stand.button("Сохранить отдельно").click()
    expect(names.locator("option")).to_have_count(3, timeout=5000)
    assert sorted(names.locator("option").all_inner_texts()) == ["Берег", "Долина", "Долина (второй)"]
    stand.inner.wait_for_function("id => window.BBWorld.kept.sketch.id === id", arg=last["id"])      # and the one he was going to is open


def test_a_picture_and_a_heat_map_become_a_drawing(stand, tmp_path):
    from PIL import Image, ImageDraw

    plain = Image.new("RGB", (600, 600), "#b9c98a")
    d = ImageDraw.Draw(plain)
    d.ellipse((30, 380, 230, 570), fill="#3c6b35")
    d.rectangle((0, 280, 600, 325), fill="#4a86b8")
    d.line((300, 0, 300, 600), fill="#d9c9a0", width=14)
    plain.save(tmp_path / "map.png")
    Image.linear_gradient("L").rotate(90).resize((600, 600)).save(tmp_path / "heights.png")
    stand.mode("Рисунок карты")
    stand.button("Из картинки").click()
    files = stand.frame.locator(".wp-read-slot input[type=file]")
    files.nth(0).set_input_files(tmp_path / "map.png")
    expect(stand.frame.get_by_text("Дорог найдено: 1.")).to_be_visible(timeout=20000)
    expect(stand.button("Найти предметы")).to_be_visible()
    files.nth(1).set_input_files(tmp_path / "heights.png")
    expect(stand.frame.get_by_text("Высота понята везде.")).to_be_visible(timeout=20000)
    stand.frame.get_by_role("spinbutton", name="Сторона карты").fill("400")
    stand.frame.get_by_role("spinbutton", name="Сторона карты").press("Tab")
    stand.button("Перенести на рисунок").click()
    got = stand.inner.evaluate("() => { const d = window.BBWorld.mode.drawing, at = (rows, u, v) => rows[Math.floor(v * 128) * 128 + Math.floor(u * 128)]; return { size: d.size, roads: d.roads.length, water: at(d.water, .1, .5), wood: at(d.woods, .2, .2), low: at(d.heights, .05, .9), high: at(d.heights, .95, .9) }; }")
    assert got["size"] == 400 and got["roads"] == 1 and got["water"] == 1 and got["wood"] == 1 and abs(got["high"] - got["low"]) > 30
    expect(stand.frame.locator(".wp-heat-state")).to_have_text("Сохранено", timeout=5000)


def test_a_dungeon_opens_as_a_plan_and_its_key_is_before_its_door(stand):
    first = stand.generator("Подземелье", size=60, rooms=7)
    stand.card("Кольцо").get_by_role("button", name="Выбрать для проекта").click()
    stand.button("Применить выбранный в проект").click()
    stand.frame.get_by_label("Имя карты").fill("Склеп")
    stand.button("Создать карту").click()
    stand.inner.wait_for_function("() => window.BBWorld.mode.id === 'house' && !window.BBWorld.busy && window.BBWorld.mode.plan?.areas.length && window.BBWorld.map === 'Sklep'", timeout=60000)
    ring = next(p for p in first if p["layout"] == "ring")
    assert [a["name"] for a in stand.inner.evaluate("() => window.BBWorld.mode.plan.areas")] == [a["name"] for a in ring["areas"]]
    expect(stand.frame.get_by_text("Ключ на подставке")).to_be_visible()
    stand.mode("Редактор района")
    stand.mode("Проверка карты")
    stand.answered()
    assert stand.inner.evaluate("() => window.BBWorld.mode.place") == "Dungeon_01", "there is nothing to walk to on the ground over it"
    expect(stand.frame.locator("[data-sum=count]")).to_contain_text("Проблем: 0")


def test_a_description_sets_the_rules_and_a_long_making_can_be_stopped(stand):
    stand.page.route("**/actions/make*", lambda route: (stand.page.wait_for_timeout(300), route.continue_()))
    stand.mode("Генератор карт")
    stand.button("Остановить").click()
    expect(stand.button("Предложить варианты")).to_be_enabled()
    assert len(stand.plans()) < 9, "what the person has stopped does not begin again by itself"
    words = stand.frame.get_by_label("Описание")
    words.fill("хутор: 5 домов у пруда, дворы за забором")
    words.blur()
    expect(stand.frame.locator(".wp-gen-left [role=status]")).to_contain_text("дворы за забором")
    assert stand.inner.evaluate("() => { const { houses, needs } = window.BBWorld.mode.rules; return [houses, ...needs]; }") == [5, "water", "fence"]
    expect(stand.frame.get_by_label("Дворы за забором")).to_be_checked()
    stand.button("Предложить варианты").click()
    stand.button("Остановить").click()
    expect(stand.button("Предложить варианты")).to_be_enabled()
    assert len(stand.plans()) < 9
    stand.frame.get_by_role("group", name="Тип локации").get_by_role("button", name="По рисунку", exact=True).click()
    expect(stand.frame.locator(".wp-card")).to_have_count(0)
    stand.button("Нарисовать карту").click()
    expect(stand.frame.locator(".wp-heat-map")).to_be_visible(timeout=15000)


def test_what_is_ticked_goes_to_the_engine_and_comes_back(stand):
    stand.tool("Проп")
    stand.frame.locator(".wp-stock [data-id='Assets/Bench.prefab']").click()
    stand.click(20, 10)
    stand.inside("G2")
    stand.click(-12.8, 7.2)
    stand.pull((-12.8, 7.2), (-12.3, 6.7))
    stand.sending()
    rows = stand.frame.locator(".wp-send-group .wp-row")
    expect(rows).to_have_count(3)                       # the cup goes with the table it stands on
    expect(stand.frame.get_by_role("group", name="Передвинуто")).to_contain_text("Стол")
    assert stand.inner.evaluate("() => [window.BBWorld.mode.place, window.BBWorld.mode.level]") in ([town.HOUSE, "G"], ["", ""])
    stand.frame.get_by_role("checkbox", name="Отправить: Скамья").uncheck()
    expect(stand.frame.locator(".wp-send-sum")).to_contain_text("Отмечено 2 из 3")
    stand.button("Отправить в игру").click()             # what is not saved is saved on the way
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
    asked = stand.engine_answers()
    assert sorted((e["op"], e["target"]) for e in asked["edits"]) == [("move", "obj-cup"), ("move", "obj-table")] and len(stand.kept("edits.json")["edits"]) == 3
    expect(stand.frame.get_by_role("heading", name="Сделано: 2")).to_be_visible(timeout=15000)
    expect(rows).to_have_count(1)

    stand.button("Выбрать все").click()
    stand.button("Отправить в игру").click()
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
    stand.engine_answers(wrong=["place"])
    expect(stand.frame.get_by_role("heading", name="Не вышло: 1")).to_be_visible(timeout=15000)
    expect(stand.frame.get_by_text("нет такой модели")).to_be_visible()
    expect(rows).to_have_count(1)

    stand.button("Вернуть как было").click()
    stand.button("Вернуть").click()
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
    stand.button("Отозвать").click()
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_have_count(0)
    expect(rows).to_have_count(1)


def test_the_page_believes_the_scene_and_not_what_was_sent(stand):
    stand.inside("G2")
    stand.click(-12.8, 7.2)
    stand.pull((-12.8, 7.2), (-12.3, 6.7))
    stand.save()
    stand.sending()
    rows = stand.frame.locator(".wp-send-group .wp-row")
    expect(rows).to_have_count(2)
    # an agent saves while the page is open: the list is read again and goes, it is not refused time after time
    edits = stand.kept("edits.json")["edits"]
    wm.save_edits(stand.companion, town.MAP, {"edits": [*edits, {"id": "agent-1", "op": "place", "prefab": "Assets/Bench.prefab", "x": 4, "z": 2, "yaw": 0}]}, wm.read_edits(stand.companion, town.MAP)[1], "agent")
    stand.button("Отправить в игру").click()
    expect(rows).to_have_count(3)                       # what was not seen is shown first
    assert not (stand.folder / "send").exists()
    stand.button("Отправить в игру").click()
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
    stand.engine.claim(stand.kept("send/request.json")["id"])
    expect(stand.frame.get_by_text("Unity применяет правки")).to_be_visible(timeout=15000)
    expect(stand.button("Отозвать")).to_have_count(0)
    (stand.folder / "send" / f"{stand.kept('send/request.json')['id']}.taken").unlink()
    stand.engine_answers()
    expect(stand.frame.get_by_text("Без сохранения правки вернутся")).to_be_visible(timeout=15000)
    expect(rows).to_have_count(0)

    engine = stand.engine
    table = next(e["id"] for e in edits if e["target"] == "obj-table")
    engine.tell(engine.stands, hands=[table], unsaved=False)
    expect(rows).to_have_count(1, timeout=15000)
    expect(rows).to_contain_text("передвинута руками")
    expect(rows.get_by_role("checkbox")).not_to_be_checked()
    expect(stand.frame.get_by_text("Сцена сохранена")).to_be_visible()
    engine.tell({k: v for k, v in engine.stands.items() if k != "agent-1"}, unsaved=False)
    expect(rows).to_have_count(1, timeout=15000)
    expect(stand.frame.get_by_role("checkbox", name="Отправить: Bench")).to_be_checked()
    stand.button("Отправить в игру").click()
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
    stand.engine_answers()
    expect(stand.frame.get_by_role("heading", name="Сделано: 1")).to_be_visible(timeout=15000)
    stand.button("Отправить всё заново").click()
    expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
    stand.engine_answers()
    expect(stand.frame.get_by_role("heading", name="Сделано: 3")).to_be_visible(timeout=15000)


def test_walls_that_are_drawn_and_not_saved_yet_are_in_the_list(stand):
    stand.inside("G2")
    stand.inner.evaluate("() => { const { work } = window.BBWorld; work.change(() => work.put('areas', 'G2', { name: 'Столовая' })); window.BBWorld.show(); }")
    stand.sending()
    expect(stand.frame.get_by_text("в сцену они не уходят")).to_be_visible()


def test_both_plans_go_together_and_a_change_is_found_on_them(stand):
    stand.inside("G2")
    stand.click(-12.8, 7.2)
    stand.pull((-12.8, 7.2), (-12.3, 6.7))
    stand.save()
    stand.sending()
    view = lambda: stand.inner.evaluate("() => { const { before, after } = window.BBWorld.mode.sheets; return [before, after].map(s => [s.view.cx, s.view.cz, s.view.s]); }")
    whole = view()
    assert whole[0] == whole[1]
    expect(stand.frame.locator(".wp-send-top")).to_contain_text("Сдвиг 0 м")
    stand.frame.get_by_role("button", name="Стол").click()
    stand.settled()
    near = view()
    assert near[0] == near[1] and near[0][2] > whole[0][2], "both come to the thing"
    after = stand.frame.get_by_label("Как станет", exact=True)
    after.hover()
    stand.page.mouse.wheel(0, -300)
    stand.settled()
    assert view()[0] == view()[1] and view()[0][2] > near[0][2]
    stand.frame.get_by_role("checkbox", name="Синхронный зум").uncheck()
    stand.page.mouse.move(*[v + 40 for v in (after.bounding_box()["x"], after.bounding_box()["y"])])
    stand.page.mouse.wheel(0, -300)
    stand.settled()
    assert view()[0] != view()[1]


# what is smaller than a finger: a tick is aimed at with its words
SMALL = """() => [...document.querySelectorAll('.wp-app :is(button, a[href], input:not([type=hidden]), select, textarea, summary)')].filter(n => n.checkVisibility({ visibilityProperty: true, opacityProperty: true }))
  .map(n => [n, (n.matches('[type=checkbox], [type=radio]') && n.closest('label') || n).getBoundingClientRect()]).filter(([, b]) => b.width > 1 && Math.min(b.width, b.height) < 36)
  .map(([n, b]) => `${n.getAttribute('aria-label') || n.textContent || n.className}: ${Math.round(b.width)}x${Math.round(b.height)}`)"""


@pytest.mark.parametrize("mode", ["", "Редактор дома", "Генератор карт", "Проверка карты", "Наполнение", "Отправка в игру"])
def test_on_a_phone_the_plan_is_in_sight_and_every_control_is_for_a_finger(stand, mode):
    if mode == "Генератор карт":
        stand.generator()
        stand.card("Центральная площадь").get_by_role("button", name="Закрепить", exact=True).click()
    elif mode == "Наполнение":
        stand.filling("G2")
    elif mode == "Отправка в игру":
        stand.sending()
    elif mode:
        stand.inside("G2")
        if mode == "Проверка карты":
            stand.checked()
    for width, height in ((390, 844), (360, 740)):
        stand.page.set_viewport_size({"width": width, "height": height})
        stand.settled()
        assert not stand.inner.evaluate(SMALL), width
        assert not edge_flaws(stand.page), width
        assert stand.page.locator(".tv-modes").bounding_box()["height"] < 56, f"{width}: the modes stand in one row"
        now = stand.page.locator('.tv-mode[aria-pressed="true"]').bounding_box()
        assert now["x"] >= 0 and now["x"] + now["width"] <= width, f"{width}: the open mode is out of sight"
        if mode == "Генератор карт":
            assert stand.frame.locator(".wp-gen-foot").bounding_box()["height"] < 64, f"{width}: the buttons under the plans take one row"
        elif mode != "Отправка в игру":
            assert stand.frame.locator(".wp-stage").bounding_box()["y"] < height * .6, f"{width}: the plan begins too low"


@pytest.mark.parametrize("width, height", [(1440, 900), (1024, 768), (600, 900)])
def test_a_mode_looks_the_same_whatever_was_open_before_it(stand, width, height):
    """What one mode leaves in the page after itself does not stretch the others."""
    stand.page.set_viewport_size({"width": width, "height": height})
    modes = [("district", lambda: stand.mode("Редактор района")), ("house", stand.inside), ("gen", lambda: (stand.mode("Генератор карт"), stand.made())), ("fill", stand.filling),
             ("check", stand.checked), ("send", stand.sending)]

    def looks(mode):
        mode[1]()
        stand.inner.wait_for_function("id => document.querySelector('.wp-board').dataset.mode === id && !window.BBWorld.busy", arg=mode[0])
        stand.settled()
        return stand.inner.evaluate("""() => [...document.querySelectorAll('.wp-app, .wp-board, .wp-stage, .wp-left, .wp-right, .wp-page')].filter(n => n.checkVisibility())
            .map(n => { const b = n.getBoundingClientRect(); return `${n.className} ${[b.x, b.y, b.width, b.height].map(Math.round)}`; })""")

    fresh = []
    for mode in modes:
        looks(modes[0])             # the page comes back in the mode it was left in: with the district, and nothing else has been open yet
        stand.reload()
        fresh.append(looks(mode))
    for mode in modes:
        looks(mode)
    for mode, was in [*zip(modes, fresh), *reversed([*zip(modes, fresh)])]:
        assert looks(mode) == was, mode[0]


@pytest.mark.parametrize("mode", ["", "Редактор дома", "Генератор карт", "Проверка карты", "Наполнение", "Отправка в игру"])
def test_nothing_goes_past_the_side_of_a_narrow_window(stand, mode):
    if mode == "Редактор дома":
        stand.inside()
    elif mode == "Наполнение":
        stand.filling("G2")
        stand.button("Наполнить: Кухня").click()
        expect(stand.frame.locator(".wp-told")).to_be_visible()
    elif mode == "Генератор карт":
        stand.generator()
        stand.card("Центральная площадь").get_by_role("button", name="Закрепить", exact=True).click()
    elif mode == "Отправка в игру":
        stand.inside("G2")
        stand.click(-12.8, 7.2)
        stand.pull((-12.8, 7.2), (-12.3, 6.7))
        stand.sending()
        stand.button("Отправить в игру").click()
        expect(stand.frame.get_by_text("Отправлено, ждёт Unity")).to_be_visible()
        stand.engine_answers(scene="Assets/BuildBible/Maps/A_very_long_name_of_a_scene_without_a_single_break.unity")
        expect(stand.frame.get_by_role("heading", name="Сделано: 2")).to_be_visible(timeout=15000)
    elif mode:
        stand.inside()
        stand.checked()
    for width, height in SIZES:
        stand.page.set_viewport_size({"width": width, "height": height})
        stand.settled()
        wide = stand.inner.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")
        assert wide[0] <= wide[1], f"{width}: {wide}"
        cut = stand.inner.evaluate("""() => [...document.querySelectorAll('.wp-tool > span, .wp-keep button, .wp-strip button, .wp-top button, .wp-does button, .wp-sum, .wp-body, .wp-problem h3, .wp-gen button, .wp-card h3')].filter(n => n.offsetParent && n.scrollWidth > n.clientWidth + 1).map(n => n.textContent)""")
        assert not cut, f"{width}: words are cut: {cut}"
        if mode == "Генератор карт":
            shown = stand.frame.locator(".wp-card canvas").first.bounding_box()
            assert shown["width"] > 150 and shown["height"] > 150, f"{width}: the plans are too small to see"
            continue
        if mode == "Отправка в игру":
            halves = [stand.frame.get_by_label(name, exact=True).bounding_box() for name in ("Как было", "Как станет")]
            assert all(b["width"] > 220 and b["height"] > 200 for b in halves), f"{width}: the plans are too small to see"
            tight = stand.inner.evaluate("() => [...document.querySelectorAll('.wp-send-right, .wp-send-right section, .wp-send-top')].filter(n => n.scrollWidth > n.clientWidth + 1).map(n => n.className)")
            assert not tight, f"{width}: {tight}"
            continue
        strip = stand.frame.locator(".wp-strip").bounding_box()
        stage = stand.frame.locator(".wp-stage").bounding_box()
        if mode == "Наполнение":
            goods = stand.frame.locator(".wp-goods .wp-good").first.bounding_box()
            stub, top = stand.frame.locator(".wp-good.is-stub").bounding_box(), stand.frame.locator(".wp-left .wp-stock").bounding_box()
            assert goods["height"] > 60 and top["height"] > 100 and stub["y"] >= top["y"] + top["height"] - 1, f"{width}: the warehouse is squeezed"
        assert stage["height"] >= 300, f"{width}: the plan has no room"
        assert strip["x"] >= stage["x"] and strip["x"] + strip["width"] <= stage["x"] + stage["width"] + 1, f"{width}: the strip is out of the sheet"
