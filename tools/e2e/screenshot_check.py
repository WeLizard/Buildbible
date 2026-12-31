"""«Снимок» in the page (V-190): the screen of the Studio with an open tool in it, marks, what is painted over, a picture from a
file, a big picture in pieces, a lost connection, words that were hidden, work that must not be lost. Real Studio, real browser;
the files that come to the project are looked at."""
from __future__ import annotations

import io
import json
import os
import random
from pathlib import Path

import pytest
from PIL import Image, ImageStat
from playwright.sync_api import expect, sync_playwright

from studio_stand import owner_page, running

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the window is also photographed at every size


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    folder = tmp_path_factory.mktemp("shot")
    with running(folder / "state") as studio, sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-gpu"])
        with owner_page(browser, studio, folder / "Cat", folder / "Cat-bb", {"README.md": b"# Cat"}) as (page, project):
            page.locator("#project-button").click()
            page.locator("#project-switch").get_by_role("button", name="Cat").click()
            expect(page.locator("#cx-detail .tb-more").first).to_be_visible()
            # the page has been read to the end: what comes later would be on one of the two pictures only
            expect(page.locator(".nav-page.active").first).to_be_visible()
            expect(page.locator("#cx-detail")).not_to_contain_text("Читаю", timeout=30_000)
            expect(page.locator("#machine-bar .mb-say").first).to_be_visible(timeout=30_000)
            expect(page.locator('.nav-item[data-view="start"]')).to_be_visible(timeout=30_000)
            page.taken = folder / "Cat-bb" / "inbox" / "snapshots"
            page.project = project
            yield page
        browser.close()


def window(page):
    return page.locator("dialog.shot")


def take(page, what="Этот экран Студии"):
    page.locator("#btn-snip-more").click()
    page.get_by_role("menuitem", name=what).click()
    expect(window(page)).to_be_visible(timeout=30_000)
    expect(window(page).locator("canvas")).to_be_visible()


def drag(page, tool, a, b):
    """From one place of the picture to another, in parts of it."""
    window(page).get_by_role("button", name=tool, exact=True).click()
    box = window(page).locator("canvas").bounding_box()
    at = lambda p: (box["x"] + box["width"] * p[0], box["y"] + box["height"] * p[1])  # noqa: E731
    page.mouse.move(*at(a))
    page.mouse.down()
    page.mouse.move(*at(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)))
    page.mouse.move(*at(b))
    page.mouse.up()


def write(page, place, text):
    window(page).get_by_role("button", name="Подпись", exact=True).click()
    box = window(page).locator("canvas").bounding_box()
    page.mouse.click(box["x"] + box["width"] * place[0], box["y"] + box["height"] * place[1])
    page.keyboard.type(text)
    page.keyboard.press("Enter")


def small_file(tmp_path):
    file = tmp_path / "small.png"
    Image.new("RGB", (300, 200), (10, 200, 10)).save(file)
    return str(file)


def sent(page, note):
    window(page).get_by_label("Что на снимке").fill(note)
    window(page).get_by_role("button", name="Отправить").click()
    expect(window(page)).to_contain_text("Снимок отправлен", timeout=30_000)
    window(page).get_by_role("button", name="Готово").click()
    expect(window(page)).to_have_count(0)
    folder = max(page.taken.iterdir(), key=lambda p: p.name)
    return (json.loads((folder / "snapshot.json").read_text(encoding="utf-8")),
            Image.open(folder / "original.png").convert("RGB"), Image.open(folder / "preview.png").convert("RGB"))


def like(a, b, by=40):
    return all(abs(x - y) <= by for x, y in zip(a, b))


def test_the_screen_is_taken_as_it_stands_and_comes_to_the_project_with_its_marks(page):
    real = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    take(page)
    drag(page, "Рамка", (.2, .3), (.5, .6))
    drag(page, "Стрелка", (.8, .8), (.6, .6))
    drag(page, "Закрасить", (.0, .0), (.1, .1))
    write(page, (.3, .7), "вот тут")
    if SHOTS:
        for w, h in ((1600, 950), (1000, 850), (820, 900), (600, 900), (400, 850)):
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(150)
            page.screenshot(path=str(Path(SHOTS) / f"shot_{w}.png"))
        page.set_viewport_size({"width": 1440, "height": 900})
    data, original, preview = sent(page, "Кнопка\n съехала")
    assert (data["note"], data["private"]) == ("Кнопка съехала", False)
    assert [s["type"] for s in data["shapes"]] == ["rect", "arrow", "blur", "text"] and data["shapes"][3]["text"] == "вот тут"
    assert original.size == real.size == (data["size"]["w"], data["size"]["h"])
    w, h = real.size
    if SHOTS:
        real.save(Path(SHOTS) / "real.png")
        original.save(Path(SHOTS) / "taken.png")
    # the same picture as the browser's own, outside what was painted over; the window of the snapshot is not on it
    a, b = (im.crop((int(w * .12), int(h * .12), w, h)).resize((64, 40)).tobytes() for im in (real, original))
    apart = [sum(abs(a[i + c] - b[i + c]) for c in range(3)) / 3 for i in range(0, len(a), 3)]
    assert sum(apart) / len(apart) < 6 and max(apart) < 60, (sum(apart) / len(apart), max(apart))
    # what was painted over is gone from both files; the frame is on the one with the marks only
    covered = original.crop((4, 4, int(w * .1) - 8, int(h * .1) - 8)).getcolors(100_000)
    assert len(covered) == 1, covered[:5]
    edge = (int(w * .35), int(h * .3))
    assert like(preview.getpixel(edge), (229, 57, 53)) and not like(original.getpixel(edge), (229, 57, 53))
    assert data["context"]["source"] == "studio" and data["context"]["project"] == page.project


def test_a_picture_of_this_device_is_cut_and_a_big_one_goes_in_pieces(page, tmp_path):
    noise = Image.frombytes("RGB", (1600, 1200), random.Random(1).randbytes(1600 * 1200 * 3))
    noise.paste((10, 200, 10), (800, 0, 1600, 1200))
    file = tmp_path / "phone.png"
    noise.save(file)
    asked = []
    page.on("request", lambda r: asked.append(r.url) if r.url.split("?")[0].endswith("/snapshots") else None)
    with page.expect_file_chooser() as chooser:
        page.locator("#btn-snip-more").click()
        page.get_by_role("menuitem", name="Картинка из файла").click()
    chooser.value.set_files(str(file))
    expect(window(page).locator("canvas")).to_be_visible()
    expect(window(page).locator(".shot-size")).to_have_text("1600 × 1200")
    drag(page, "Обрезать", (.25, .0), (1, .5))
    expect(window(page).locator(".shot-size")).to_have_text("1200 × 600")
    drag(page, "Обрезать", (.0, .0), (.5, .5))
    page.keyboard.press("Control+z")
    expect(window(page).locator(".shot-size")).to_have_text("1200 × 600")
    window(page).get_by_label("Только для меня").check()
    data, original, _ = sent(page, "Снимок телефона")
    assert original.size == (1200, 600) and data["private"] is True and data["context"]["source"] == "picture" and "address" not in data["context"]
    assert original.getpixel((600, 100)) == (10, 200, 10)
    assert original.getpixel((0, 0)) == noise.getpixel((400, 0)), "not a pixel is changed on the way"
    assert len(asked) >= 2 and all("upload=" in url for url in asked), asked


def test_what_was_not_sent_stays(page):
    take(page)
    window(page).get_by_role("button", name="Отправить").click()
    expect(window(page).locator(".shot-status")).to_contain_text("Напишите, что на снимке")
    drag(page, "Маркер", (.2, .2), (.4, .4))
    window(page).get_by_label("Что на снимке").fill("Список пуст")
    page.route("**/snapshots*", lambda route: route.fulfill(status=503, json={"detail": "ПК"}))
    window(page).get_by_role("button", name="Отправить").click()
    expect(window(page).locator(".shot-status")).to_contain_text("Домашний ПК сейчас не отвечает. Снимок остался здесь", timeout=15_000)
    page.unroute("**/snapshots*")
    page.keyboard.press("Escape")
    expect(window(page)).to_be_hidden()
    take(page)
    expect(window(page).locator(".shot-status")).to_contain_text("неотправленный снимок")
    data, _, _ = sent(page, "Список пуст")
    assert [s["type"] for s in data["shapes"]] == ["marker"]


def test_an_open_menu_and_a_window_over_the_page_are_taken_with_a_delay(page):
    take(page)
    window(page).get_by_role("button", name="Экран через 5 с").click()
    expect(page.locator(".shot-count")).to_contain_text("Снимаю через")
    page.locator("#project-button").click()
    page.wait_for_timeout(300)
    real = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    expect(window(page)).to_be_visible(timeout=20_000)
    data, original, _ = sent(page, "Меню проектов")
    box = page.locator("#project-switch").bounding_box() or {"x": 20, "y": 70, "width": 200, "height": 100}
    at = tuple(int(v) for v in (box["x"] + 6, box["y"] + 6, box["x"] + 200, box["y"] + 90))
    mean = lambda im: ImageStat.Stat(im.crop(at)).mean  # noqa: E731
    assert like(mean(real), mean(original), 8), (mean(real), mean(original))


def test_words_that_were_hidden_or_cut_off_are_nowhere(page):
    take(page)
    write(page, (.3, .7), "тайна")
    write(page, (.7, .3), "отрезано")
    write(page, (.2, .3), "видно")
    drag(page, "Закрасить", (.25, .62), (.5, .8))
    drag(page, "Обрезать", (0, .1), (.6, 1))
    data, _, _ = sent(page, "Личное спрятано")
    assert [(s["type"], s.get("text")) for s in data["shapes"]] == [("text", "видно"), ("blur", None)], data["shapes"]
    assert not any(word in json.dumps(data, ensure_ascii=False) for word in ("тайна", "отрезано"))


def test_what_goes_beside_the_picture_is_said_and_may_be_left_out(page):
    take(page)
    facts = window(page).get_by_label("Приложить адрес и ошибки экрана")
    expect(facts).to_be_checked()
    facts.uncheck()
    data, _, _ = sent(page, "Только картинка")
    assert sorted(data["context"]) == ["source", "taken"], data["context"]


def test_an_answer_lost_on_the_way_makes_no_second_snapshot(page):
    take(page)
    before, asked = len(list(page.taken.iterdir())), []

    def lose_the_first(route):
        answer = route.fetch()
        asked.append(answer.status)
        route.abort() if len(asked) == 1 else route.fulfill(response=answer)

    page.route("**/snapshots*", lose_the_first)
    sent(page, "Ответ потерялся")
    page.unroute("**/snapshots*")
    assert asked == [201, 201] and len(list(page.taken.iterdir())) == before + 1


def test_a_new_picture_and_a_closed_window_lose_nothing(page, tmp_path):
    take(page)
    drag(page, "Рамка", (.2, .2), (.4, .4))
    size, status = window(page).locator(".shot-size"), window(page).locator(".shot-status")
    was = size.inner_text()
    note = window(page).get_by_label("Что на снимке")
    # a table in the clipboard is words and a picture at once: in the field it is words
    note.evaluate("""n => { const data = new DataTransfer(); data.setData('text/plain', 'ячейка'); data.items.add(new File([new Uint8Array(9)], 'a.png', { type: 'image/png' }));
        n.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true })); }""")
    expect(size).to_have_text(was)
    with page.expect_file_chooser() as chooser:
        window(page).get_by_role("button", name="Картинка", exact=True).click()
    chooser.value.set_files(small_file(tmp_path))
    expect(size).to_have_text("300 × 200")
    expect(status).to_contain_text("Прежнюю с пометками вернёт «Отменить»")
    window(page).get_by_role("button", name="Отменить", exact=True).click()
    expect(size).to_have_text(was)
    expect(window(page).get_by_role("button", name="Этот экран")).to_have_attribute("aria-pressed", "true")
    # it is being sent: nothing in the window changes it, and it may be closed
    held = []
    page.route("**/snapshots*", lambda route: held.append(route), times=1)
    note.fill("Отправлен и закрыт")
    window(page).get_by_role("button", name="Отправить").click()
    expect(window(page).get_by_role("button", name="Картинка", exact=True)).to_be_disabled()
    page.wait_for_function("() => document.querySelector('.shot-stage').inert")
    page.wait_for_timeout(500)
    page.keyboard.press("Escape")
    expect(window(page)).to_be_hidden()
    assert len(held) == 1
    held[0].continue_()
    expect(page.locator(".cx-toast")).to_contain_text("Снимок отправлен в проект «Cat»", timeout=30_000)
    expect(window(page)).to_have_count(0)
    folder = max(page.taken.iterdir(), key=lambda p: p.name)
    data = json.loads((folder / "snapshot.json").read_text(encoding="utf-8"))
    assert data["note"] == "Отправлен и закрыт" and [s["type"] for s in data["shapes"]] == ["rect"]


def test_nobody_takes_the_first_project_of_the_list_for_him(page, tmp_path):
    page.route("**/api/snip/projects", lambda route: route.fulfill(json=[{"id": "first", "name": "First"}, {"id": page.project, "name": "Cat"}]))
    page.locator("#project-button").click()
    page.locator("#ps-home").click()
    with page.expect_file_chooser() as chooser:
        page.locator("#btn-snip-more").click()
        page.get_by_role("menuitem", name="Картинка из файла").click()
    expect(window(page).locator(".shot-message")).to_contain_text("вставьте скопированную картинку")
    chooser.value.set_files(small_file(tmp_path))
    window(page).get_by_label("Что на снимке").fill("Чья она")
    window(page).get_by_role("button", name="Отправить").click()
    expect(window(page).locator(".shot-status")).to_have_text("Выберите проект.")
    window(page).get_by_label("Проект", exact=True).select_option("Cat")
    data, original, _ = sent(page, "Чья она")
    assert original.size == (300, 200) and data["context"]["source"] == "picture"
    page.unroute("**/api/snip/projects")
