"""The answer to a task and the owner's word on it (V-173), in real Chromium over a real Studio with a throwaway project.

    python -m pytest tools/e2e/task_answer_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import re

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from buildbible.onboarding import answers, work
from buildbible.onboarding.changes import pending, read_events, render_changes
from studio_nav import open_project, open_tab, open_task
from studio_stand import SIZES, owner_page, running

TASKS = """# Очередь

- [ ] **T1 Лицо кота.** Морда острая.
  Сделано, ждёт его слова. Было `art/face_before.png`, стало `art/face_after.png`.
- [~] **T2 Забор.** Покрасить.
- [ ] **T3 Окна.** Вымыть.
- [x] **T4 Дверь.** Не скрипит.
"""


def _png(colour, size=(320, 200)):
    out = io.BytesIO()
    (Image.effect_noise(size, 120).convert("RGB") if colour == "noise" else Image.new("RGB", size, colour)).save(out, format="PNG")
    return out.getvalue()


class Stand:
    """The Studio on its own port, the project behind it and the page of the owner."""

    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.task = lambda code: page.locator(f'.cx-task[data-task-id="{code}"]')
        self.rows = page.locator('.pj-list[data-list="tasks"] .pj-row')

    def answer(self, task, text, **more):
        claim = work.take(self.companion, "claude", task)["id"]
        work.report(self.companion, "claude", task, text, claim_id=claim, **more)

    def open(self, tab="tasks"):
        self.page.reload()
        open_project(self.page, self.project, tab)

    def decisions(self):
        return [(e["kind"], e["target"], e["text"]) for e in read_events(self.companion) if e["kind"] in ("accept", "return")]

    def decided(self, times):
        """Wait until his word is written down: the screen moves on to the next task at once."""
        for _ in range(100):
            if len(self.decisions()) == times:
                return
            self.page.wait_for_timeout(50)
        raise AssertionError(f"{times} decisions awaited, there are {self.decisions()}")


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(args=["--disable-gpu"])
        yield opened
        opened.close()


@pytest.fixture
def studio(tmp_path):
    with running(tmp_path) as opened:
        yield opened


@pytest.fixture
def stand(studio, browser, tmp_path):
    product, companion = tmp_path / "product", tmp_path / "companion"
    files = {"TASKS.md": TASKS.encode(), "AGENTS.md": b"Queue: `TASKS.md`.\n", "art/face_before.png": _png("tomato"), "art/face_after.png": _png("teal"),
             "art/fence_was.png": _png("grey"), "art/fence_now.png": _png("green"), "art/report.txt": b"ok"}
    with owner_page(browser, studio, product, companion, files) as (page, project):
        open_project(page, project, "tasks")
        yield Stand(studio[1], page, product, companion, project)


def test_what_waits_for_him_comes_first_and_every_task_says_where_it_stands(stand):
    page = stand.page
    # An agent only wrote in the list that the task waits: that is an answer too, with its pictures side by side.
    expect(page.locator('.pj-list[data-list="tasks"] [data-chip="review"]')).to_contain_text("1")
    expect(stand.rows).to_have_count(1)
    task = stand.task("T1")
    expect(task).to_contain_text("Агент не сдавал ответа")
    expect(task.locator(".ta-side img")).to_have_count(2)
    for picture in task.locator(".ta-side img").all():
        expect(picture).to_have_js_property("naturalWidth", 320)
    expect(task.get_by_role("img", name="Шаг: На приёмке")).to_be_visible()
    page.locator('.pj-list[data-list="tasks"] [data-chip="all"]').click()
    expect(stand.rows).to_have_count(4)
    steps = {row.get_attribute("data-id"): row.locator(".ta-steps").get_attribute("aria-label") for row in stand.rows.all() if row.locator(".ta-steps").count()}
    assert steps["T1"] == "Шаг: На приёмке" and steps["T2"] == "Шаг: В работе", steps


def test_a_new_task_is_seen_beside_those_that_wait_for_him(stand):
    """The list shows what waits for him, a new task does not wait: written down, it was nowhere to be seen (31.12.2026)."""
    page = stand.page
    expect(stand.rows).to_have_count(1)
    page.get_by_role("button", name="Новая задача").click()
    page.locator(".pj-new textarea").fill("Придумать имя коту")
    page.get_by_role("button", name="Добавить задачу", exact=True).click()
    expect(stand.rows.filter(has_text="Придумать имя коту")).to_be_visible()
    expect(page.locator(".cx-task:visible")).to_contain_text("Придумать имя коту")
    expect(page.locator('.pj-list[data-list="tasks"] [data-chip="review"]')).to_contain_text("1")


def test_a_mark_on_the_picture_goes_back_to_the_agent(stand):
    page, task = stand.page, stand.task("T1")
    decide = task.get_by_role("group", name="Решение по задаче")
    decide.get_by_role("button", name="На доработку").click()
    expect(decide.get_by_role("status").filter(has_text="Напишите, что доделать")).to_be_visible()
    assert not stand.decisions(), "an empty return is no decision"
    decide.get_by_role("button", name="Метка на картинке").click()
    now = task.locator(".ta-side.is-now .ta-layer")
    now.scroll_into_view_if_needed()
    box = now.bounding_box()
    page.mouse.move(box["x"] + box["width"] * .25, box["y"] + box["height"] * .25)
    page.mouse.down()
    for x, y in ((.5, .25), (.5, .5), (.25, .5), (.25, .25)):
        page.mouse.move(box["x"] + box["width"] * x, box["y"] + box["height"] * y, steps=6)
    page.mouse.up()
    field = decide.get_by_label("Метка 1: что не так")
    expect(field).to_be_focused()
    field.fill("нос острый")
    # The page is read again while he writes: neither the mark nor the words are lost.
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(600)
    expect(field).to_have_value("нос острый")
    decide.get_by_role("button", name="На доработку").click()
    stand.decided(1)
    expect(page.locator('.pj-list[data-list="tasks"]')).not_to_contain_text("ждёт вашего слова")
    assert (stand.product / "TASKS.md").read_text(encoding="utf-8") == TASKS, "a return changes nothing in the project"
    open_task(page, "T1")
    expect(task).to_contain_text("Вы вернули на доработку")
    expect(task.get_by_role("img", name="Шаг: Доработка")).to_be_visible()
    told = render_changes(pending(stand.companion, "claude"), "claude")
    assert "Лицо кота" in told and "нос острый" in told and "art/face_after.png" in told
    back = answers.returned_words(work.read_task_status(stand.companion, "T1"), stand.companion)
    with Image.open(re.search(r"\S+\.jpg", back)[0]) as shot:  # the whole picture with the place drawn on it, the place itself closer
        assert shot.width > shot.height and max(abs(a - b) for a, b in zip(shot.convert("RGB").getpixel((5, 5)), (0, 128, 128))) < 12


def test_a_handed_answer_then_the_second_one_and_the_tick(stand):
    page = stand.page
    pair = {"was": "art/fence_was.png", "now": "art/fence_now.png", "note": "слева"}
    stand.answer("T2", "Забор зелёный", shows=[pair], changed="Цвет", checked="Дважды", left="Калитка", files=[{"path": "art/report.txt", "note": "Замеры"}])
    stand.open()
    open_task(page, "T2")
    task = stand.task("T2")
    for words in ("Ответ: было и стало", "Забор зелёный", "Изменилось: Цвет", "Проверено: Дважды", "Осталось: Калитка"):
        expect(task).to_contain_text(words)
    expect(task.get_by_role("button", name="Замеры")).to_be_visible()
    # one picture over the other, and back
    task.get_by_role("button", name="Наложить").click()
    expect(task.locator(".ta-pair")).to_be_hidden()
    task.get_by_label("Где кончается «было»").fill("20")
    assert task.locator(".ta-over").evaluate("n => n.style.getPropertyValue('--cut')") == "20%"
    task.get_by_role("button", name="Рядом").click()
    expect(task.locator(".ta-pair")).to_be_visible()
    task.get_by_label("Замечание").fill("Темнее")
    task.get_by_role("button", name="На доработку", exact=True).click()
    stand.decided(1)

    stand.answer("T2", "Забор тёмно-зелёный", shows=[pair])
    stand.open()
    open_task(page, "T2")
    expect(task).to_contain_text("Попытка 2")
    past = task.locator(".ta-past")
    past.locator("summary").click()
    expect(past).to_contain_text("Забор зелёный")
    expect(past).to_contain_text("Темнее")
    assert "[~] **T2" in (stand.product / "TASKS.md").read_text(encoding="utf-8")
    task.get_by_role("button", name="Принять", exact=True).click()
    stand.decided(2)
    open_task(page, "T2")
    expect(task).to_contain_text("Вы приняли")
    assert "[x] **T2" in (stand.product / "TASKS.md").read_text(encoding="utf-8"), "the tick he left on is his own word"
    assert [d[:2] for d in stand.decisions()] == [("return", "T2"), ("accept", "T2")]


def test_pictures_without_a_pair_stand_side_by_side_under_their_own_names(stand):
    page = stand.page
    names = {"art/fence_now.png": "Исходный забор", "art/wide.png": "Забор после покраски", "art/last.png": "Калитка"}
    for path, colour in (("art/wide.png", "teal"), ("art/last.png", "gray")):
        (stand.product / path).write_bytes(_png(colour))
    stand.answer("T2", "Забор покрашен", files=[{"path": path, "note": note} for path, note in names.items()])
    stand.open()
    open_task(page, "T2")
    task = stand.task("T2")
    sides = task.locator(".ta-show:visible .ta-side")
    expect(sides).to_have_count(2)
    expect(sides.nth(0)).to_contain_text("Исходный забор")
    expect(sides.nth(1)).to_contain_text("Забор после покраски")
    expect(task.locator(".ta-shows")).not_to_contain_text("Стало")
    left, right = (sides.nth(i).bounding_box() for i in (0, 1))
    assert left["x"] + left["width"] <= right["x"] and abs(left["y"] - right["y"]) < 2, "two pictures at once, one beside the other"
    task.get_by_role("button", name="2", exact=True).click()
    expect(sides).to_have_count(1)
    expect(sides).to_contain_text("Калитка")
    # a mark is told by the name of its picture
    task.get_by_role("button", name="Метка на картинке").click()
    sides.locator(".ta-layer").click(position={"x": 40, "y": 40})
    expect(task.locator(".ta-mark-side")).to_have_text("Калитка")


def test_the_main_page_shows_the_answer_and_leads_to_the_words_of_the_list(stand):
    page = stand.page
    stand.answer("T3", "Окна чистые", files=[{"path": "art/face_after.png"}])
    page.locator('.nav-item[data-view="attention"]').click()
    page.reload()
    page.locator("#home .hm-w").filter(has_text="Окна").locator(".hm-w-title").click()
    queue = page.locator("#attention-body")
    decide = queue.locator(".at-decide")
    expect(decide.locator(".ta-side.is-alone img")).to_be_visible()
    expect(decide.locator(".ta-side figcaption")).not_to_contain_text("Стало")  # there is no «Было» beside it
    decide.get_by_role("button", name="Принять", exact=True).click()
    expect(queue.locator(".at-done")).to_contain_text("Принято: ")
    queue.locator(".at-q").filter(has_text="ждёт вашего слова").click()
    queue.get_by_role("button", name="Открыть задачи").click()
    expect(page.locator('.pj-list[data-list="tasks"] [data-chip="review"]')).to_have_attribute("aria-pressed", "true")
    expect(stand.rows).to_have_count(1)
    expect(stand.task("T1")).to_be_visible()


@pytest.mark.parametrize("typed", ["", "Темнее"])
def test_an_answer_given_meanwhile_is_shown_and_his_words_stay(stand, typed):
    page, task = stand.page, stand.task("T2")
    stand.answer("T2", "Первый")
    stand.open()
    open_task(page, "T2")
    expect(task).to_contain_text("Первый")
    task.get_by_label("Замечание").fill(typed)
    work.report(stand.companion, "claude", "T2", "Второй", claim_id=work.read_task_status(stand.companion, "T2")["claim"]["claim_id"])
    task.get_by_role("button", name="Принять", exact=True).click()
    expect(task.get_by_role("status").filter(has_text="новый ответ")).to_be_visible()
    expect(task.locator(".ta-answer").first).to_contain_text("Второй")
    expect(task.get_by_label("Замечание")).to_have_value(typed)
    assert not stand.decisions()
    task.get_by_role("button", name="Принять", exact=True).click()
    stand.decided(1)


def test_an_old_answer_keeps_its_picture(stand):
    page, task, picture = stand.page, stand.task("T2"), stand.product / "art/fence_now.png"
    stand.answer("T2", "Первый", shows=[{"now": "art/fence_now.png"}])
    stand.open()
    open_task(page, "T2")
    task.get_by_label("Замечание").fill("Шире")
    task.get_by_role("button", name="На доработку", exact=True).click()
    stand.decided(1)
    picture.write_bytes(_png("navy", (500, 200)))
    stand.answer("T2", "Второй", shows=[{"now": "art/fence_now.png"}])
    stand.open()
    open_task(page, "T2")
    expect(task.locator(".ta-side.is-alone img")).to_have_js_property("naturalWidth", 500)
    task.locator(".ta-past summary").click()
    expect(task.locator(".ta-past .ta-side.is-alone img")).to_have_js_property("naturalWidth", 320)


def test_an_accepted_task_comes_back_by_the_button_and_by_the_tick(stand):
    page, task = stand.page, stand.task("T1")
    also = task.get_by_role("checkbox", name=re.compile("отметить задачу сделанной"))
    also.uncheck()
    task.get_by_role("button", name="Принять", exact=True).click()
    stand.decided(1)
    page.locator('.pj-list[data-list="tasks"] [data-chip="all"]').click()
    open_task(page, "T1")
    expect(task.locator(".task-badge").first).to_have_text("принята")
    task.get_by_role("button", name="Вернуть на доработку").click()
    task.get_by_label("Замечание").fill("Передумал")
    task.get_by_role("button", name="На доработку", exact=True).click()
    stand.decided(2)
    expect(task.locator(".task-badge").first).to_have_text("возвращена на доработку")

    stand.answer("T2", "Сдано")
    stand.open()
    open_task(page, "T2")
    task = stand.task("T2")
    task.get_by_role("button", name="Принять", exact=True).click()
    stand.decided(3)
    page.locator('.pj-list[data-list="tasks"] [data-chip="all"]').click()
    open_task(page, "T2")
    expect(task.locator(".task-badge").first).to_have_text("сделана")
    task.get_by_role("button", name="Вернуть в список").click()
    expect(task.locator(".task-badge").first).not_to_have_text(re.compile("принята|сделана"))
    expect(task.get_by_role("button", name="Делаю сам")).to_be_visible()
    expect(task).to_contain_text("Вы приняли")
    expect(task.get_by_role("group", name="Решение по задаче")).to_have_count(0)


def test_words_about_one_task_wait_while_he_looks_at_another(stand):
    page = stand.page
    stand.answer("T2", "Забор стоит")
    stand.answer("T3", "Окна чистые")
    page.locator('.nav-item[data-view="attention"]').click()
    page.reload()
    queue = page.locator("#attention-body")
    fence, windows = (queue.locator(".at-q").filter(has_text=name) for name in ("Забор", "Окна"))
    page.locator("#home .hm-w").filter(has_text="Забор").locator(".hm-w-title").click()
    queue.get_by_label("Замечание").fill("Темнее")
    windows.click()
    expect(queue.get_by_label("Замечание")).to_have_value("")
    fence.click()
    expect(queue.get_by_label("Замечание")).to_have_value("Темнее")
    work.report(stand.companion, "claude", "T2", "Забор тёмный", claim_id=work.read_task_status(stand.companion, "T2")["claim"]["claim_id"])
    queue.get_by_role("button", name="На доработку", exact=True).click()
    expect(queue.locator(".at-decide")).to_contain_text("Забор тёмный")
    expect(queue.get_by_label("Замечание")).to_have_value("Темнее")
    assert not stand.decisions()
    queue.get_by_role("button", name="На доработку", exact=True).click()
    stand.decided(1)


def test_many_marks_go_through_the_door_of_the_site(stand):
    page, task = stand.page, stand.task("T2")
    (stand.product / "art/noise.png").write_bytes(_png("noise", (1280, 960)))
    stand.answer("T2", "Готово", shows=[{"now": "art/noise.png"}])
    stand.open()
    open_task(page, "T2")
    task.get_by_role("button", name="Метка на картинке").click()
    layer = task.locator(".ta-side.is-alone .ta-layer")
    for n in range(6):
        layer.click(position={"x": 30 + 30 * n, "y": 40})
        expect(task.get_by_label(f"Метка {n + 1}: что не так")).to_be_focused()
    with page.expect_request(re.compile("/tasks/decide")) as sent:
        task.get_by_role("button", name="На доработку", exact=True).click()
    assert len(sent.value.post_data_buffer) < 1_000_000
    stand.decided(1)
    marks = next(e for e in read_events(stand.companion) if e["kind"] == "return")["marks"]
    for mark in marks:
        with Image.open(stand.companion / mark["picture"]) as shot:
            assert shot.width > 200
    assert len(marks) == 6


@pytest.mark.parametrize("width,height", SIZES)
def test_it_fits_every_window(stand, width, height):
    page = stand.page
    page.set_viewport_size({"width": width, "height": height})
    task = stand.task("T1")
    expect(task.locator(".ta-side img").first).to_be_visible()
    task.get_by_role("button", name="Метка на картинке").scroll_into_view_if_needed()
    wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
    assert wide <= 0, f"{wide} px beyond the edge at {width}"
    cut = task.evaluate("""n => [...n.querySelectorAll('.ta-side, .ta-decide, .ta-decide button, .ta-decide textarea, .ta-steps')].filter(x => x.offsetParent)
        .map(x => [x.className, x.getBoundingClientRect()]).filter(([c, r]) => r.right > innerWidth + 1 || r.left < -1).map(([c]) => c)""")
    assert not cut, cut
