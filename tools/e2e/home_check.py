"""The main page of the Studio (V-170): what waits for the owner, what the computer does and his projects, in a real browser
over a real Studio with throwaway projects. Only the work of the computer is made up: its status is answered by the check.

    python -m pytest tools/e2e/home_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]
from buildbible.onboarding import cards, changes, duty, questions, work  # noqa: E402
from buildbible.onboarding.route import set_route  # noqa: E402
from dossier_project import describe, project_files  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
TASKS = """# Очередь

- [ ] **T1 Мост через ручей.** Доски скрипят.
- [ ] **T2 Фонари на опушке.** Светят вечером.
- [ ] **T3 Лодка.** Не тонет.
- [ ] **T4 Сова на ветке.** Крутит головой.
- [ ] **T5 Туман.** Стелется по земле.
- [ ] **T6 Грибы.** Растут кольцом.
"""
SMALL = "# Очередь\n\n- [ ] **T1 Стул.** Четыре ножки.\n"
CI = ".github/workflows/ci.yml", b"on: push\njobs: {t: {runs-on: ubuntu-latest, steps: [{run: make}]}}\n"  # so that BuildBible has nothing to ask about it


def _picture(colour):
    """A sky over a ground of this colour: neither a mask nor an empty sheet."""
    sky = Image.linear_gradient("L").resize((640, 400))
    out = io.BytesIO()
    Image.composite(Image.new("RGB", sky.size, colour), Image.new("RGB", sky.size, "#cfe8ff"), sky).save(out, format="PNG")
    return out.getvalue()


def _ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


class Stand:
    def __init__(self, page, base, forest, others):
        self.page, self.base, self.forest, self.others = page, base, forest, others
        self.home, self.whole = page.locator("#home"), page.locator("#attention-body")
        self.rows, self.jobs = self.home.locator(".hm-w"), None
        self.quiet = page.context.request.get(base + "/api/machine/status").json()  # of this computer, without its work

    def back_home(self):
        self.whole.get_by_role("button", name="← Главная", exact=True).click()

    def row(self, text):
        return self.rows.filter(has_text=text)

    def card(self, name):
        return self.home.locator(".hm-p").filter(has=self.page.get_by_role("button", name=name, exact=True))

    def point(self, what):
        """A click at the middle of it, whatever lies there: the button of a card covers all of the card."""
        what.scroll_into_view_if_needed()
        box = what.bounding_box()
        self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def answer(self, task, text, companion=None, **more):
        companion = companion or self.forest[1]
        claim = work.take(companion, "claude", task)["id"]
        work.report(companion, "claude", task, text, claim_id=claim, **more)

    def works(self, **status):
        """What the computer does from now on."""
        self.jobs = {"running": [], "queued": [], "failed": [], "runs": [], **status}
        self.page.evaluate("BBMachine.refresh()")

    def _status(self, route):
        jobs = self.jobs or {"running": [], "queued": [], "failed": [], "runs": []}
        route.fulfill(json={**self.quiet, "running": jobs["running"], "queued": jobs["queued"], "failed": jobs["failed"], "runs": {"running": len(jobs["runs"]), "items": jobs["runs"]},
                            "jobs": {"running": len(jobs["running"]), "queued": len(jobs["queued"]), "failed": len(jobs["failed"])}})

    def open(self):
        self.page.goto(self.base)
        self.page.locator('.nav-item[data-view="attention"]').click()
        expect(self.home).to_be_visible()
        expect(self.home).not_to_contain_text("Читаю, что ждёт")

    def events(self, *kinds, companion=None):
        return [e for e in changes.read_events(companion or self.forest[1]) if e["kind"] in kinds]

    def wrote(self, times, *kinds):
        for _ in range(100):
            if len(self.events(*kinds)) == times:
                return
            self.page.wait_for_timeout(50)
        raise AssertionError(f"{times} of {kinds} awaited, there are {self.events(*kinds)}")


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(args=["--disable-gpu"])
        yield opened
        opened.close()


@pytest.fixture
def stand(browser, tmp_path):
    with running(tmp_path) as studio:
        forest = tmp_path / "Лесная сказка", tmp_path / "forest"
        files = {"TASKS.md": TASKS.encode(), CI[0]: CI[1], "AGENTS.md": b"Queue: `TASKS.md`.\n", "art/bridge_was.png": _picture("#7a4a2a"), "art/bridge.png": _picture("#2f5d3a"),
                 "art/lamp.png": _picture("#1d2f5d"), "README.md": "# Сказка\n\n![лес](art/lamp.png)\n".encode()}
        with owner_page(browser, studio, *forest, files) as (page, project):
            others = {}
            for name in ("Мебель", "Поваренная книга"):
                product, companion = tmp_path / name, tmp_path / f"c{len(others)}"
                (product / CI[0]).parent.mkdir(parents=True)
                (product / CI[0]).write_bytes(CI[1])
                (product / "TASKS.md").write_text(SMALL, encoding="utf-8")
                made = page.context.request.post(studio[1] + "/api/connected", data={"product": str(product), "companion": str(companion)}, headers={"Origin": studio[1]})
                assert made.ok, made.text()
                others[name] = (made.json()["project_id"], companion)
            for code in (project, *(o[0] for o in others.values())):
                assert page.context.request.get(f"{studio[1]}/api/connected/{code}").ok  # read once, as when he opens it: the tasks have names
            stand = Stand(page, studio[1], (project, forest[1], forest[0]), others)
            page.route("**/api/machine/status", stand._status)
            yield stand


def test_the_first_seconds_are_not_an_empty_screen(stand):
    page, held = stand.page, []
    page.route("**/api/session*", lambda route: held.append(route))
    page.reload()
    opening = page.get_by_text("Открываю…", exact=True)
    expect(opening).to_be_visible()
    held[0].continue_()
    expect(page.get_by_role("heading", name=re.compile("^(Первые шаги|Добавить проекты)$"))).to_be_visible()  # where this page was before: which of the two depends on whether the projects were there when it was first opened
    expect(opening).to_be_hidden()
    page.unroute("**/api/session*")


def test_a_thing_is_accepted_right_on_its_row(stand):
    page = stand.page
    stand.answer("T1", "Мост больше не скрипит: доски прибиты заново.", shows=[{"was": {"path": "art/bridge_was.png"}, "now": {"path": "art/bridge.png"}}])
    stand.answer("T2", "Фонари горят с шести вечера.")
    stand.open()
    expect(stand.home.locator(".hm-waits .hm-n")).to_have_text("2")
    first = stand.rows.first
    expect(first).to_contain_text("Фонари на опушке"), "the newest is the first"
    bridge = stand.row("Мост через ручей")
    expect(bridge).to_contain_text("Мост больше не скрипит")
    expect(bridge).to_contain_text("агент claude, сегодня в")
    expect(bridge.locator("img:not(.pj-icon img)")).to_have_js_property("complete", True)
    assert bridge.locator(".hm-w-pic img").evaluate("i => i.naturalWidth") > 100
    stand.point(bridge.locator(".hm-w-pic"))  # a press on the picture opens the thing, as anywhere on the card
    expect(stand.whole.locator(".at-d-title")).to_have_text("Мост через ручей")
    stand.back_home()
    bridge.get_by_role("button", name="Принять").click()
    expect(stand.home.locator(".hm-list .at-done")).to_have_text("✓ Принято: Мост через ручей")
    expect(stand.home.locator(".hm-waits .hm-n")).to_have_text("1")
    stand.wrote(1, "accept")
    assert "[x] **T1" in (stand.forest[2] / "TASKS.md").read_text(encoding="utf-8"), "the button says that the task is ticked in the list too"
    expect(page.locator("#nav-attention")).to_have_text("1")
    stand.open()
    expect(stand.rows).to_have_count(1)


def test_a_card_an_agent_has_put_right_is_approved_or_sent_back_on_its_row(stand):
    (_, companion), product = stand.others["Мебель"], stand.forest[2].parent / "Мебель"
    for rel, data in project_files().items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    describe(companion)
    before = (product / "art/cat/card.json").read_bytes()

    def answered(asked, said):
        cards.set_field(companion, "owner", "hero:cat", "status", "rework", note=asked)
        cards.set_field(companion, "agent:claude", "hero:cat", "status", "review", note=said)

    def stamp():
        return next(f for s in cards.card(companion, "hero:cat")["groups"] for f in s["fields"] if f["id"] == "status")

    answered("Хвост короче", "Хвост стал короче на треть")
    stand.open()
    cat = stand.row("Хвост стал короче на треть")
    expect(cat.locator(".hm-w-title")).to_have_text("Кот")
    cat.get_by_role("button", name="На доработку").click()
    words = stand.whole.get_by_role("textbox")
    expect(words).to_be_focused()
    words.fill("Ещё короче, и пушистее")
    stand.whole.get_by_role("button", name="Вернуть на доработку").last.click()
    expect(stand.whole.get_by_text("Возвращено на доработку: Кот")).to_be_visible()
    assert (stamp()["value"], stamp()["note"], stamp()["by"]) == ("rework", "Ещё короче, и пушистее", "owner")

    answered("Ещё короче", "Теперь вдвое короче")
    stand.open()
    stand.row("Теперь вдвое короче").get_by_role("button", name="Утвердить").click()
    expect(stand.home.locator(".hm-list .at-done")).to_have_text("✓ Утверждено: Кот")
    assert (stamp()["value"], stamp()["by"]) == ("approved", "owner") and (product / "art/cat/card.json").read_bytes() == before


def test_an_answer_changed_meanwhile_is_not_accepted_unseen(stand):
    stand.answer("T1", "Мост готов")
    stand.open()
    expect(stand.row("Мост готов")).to_be_visible()
    held = work.read_task_status(stand.forest[1], "T1")["claim"]["claim_id"]
    work.report(stand.forest[1], "claude", "T1", "Мост перекрашен", claim_id=held)
    stand.row("Мост через ручей").get_by_role("button", name="Принять").click()
    expect(stand.row("Мост перекрашен")).to_be_visible()
    assert not stand.events("accept")
    stand.row("Мост через ручей").get_by_role("button", name="Принять").click()
    stand.wrote(1, "accept")


def test_a_decision_is_told_though_the_queue_was_read_anew_meanwhile_and_the_keyboard_goes_on(stand):
    page = stand.page
    stand.answer("T1", "Мост готов")
    stand.answer("T2", "Фонари готовы")
    stand.answer("T3", "Лодка готова")
    stand.open()
    held = []
    page.route("**/tasks/decide*", lambda r: held.append(r))
    stand.row("Фонари на опушке").get_by_role("button", name="Принять").focus()
    page.keyboard.press("Enter")
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    for _ in range(2):  # the queue is read twice before the answer comes: his row stands as it stood
        with page.expect_response("**/api/attention"):
            page.evaluate("document.dispatchEvent(new CustomEvent('bb:soft-refresh'))")
    expect(stand.row("Фонари на опушке").get_by_role("button", name="Принять")).to_be_disabled()
    held.pop().continue_()
    said = stand.home.locator(".hm-list > li")
    expect(said.nth(1)).to_have_text("✓ Принято: Фонари на опушке")
    expect(stand.home.locator(".hm-waits .hm-n")).to_have_text("2")
    expect(stand.row("Мост через ручей").locator(".hm-w-title")).to_be_focused()
    with page.expect_response("**/api/attention"):
        page.evaluate("document.dispatchEvent(new CustomEvent('bb:soft-refresh'))")
    page.wait_for_timeout(200)
    expect(said.nth(1)).to_have_text("✓ Принято: Фонари на опушке")
    expect(said).to_have_count(3)
    # one that failed gives the button back, under the same keyboard
    page.unroute("**/tasks/decide*")
    page.route("**/tasks/decide*", lambda r: r.fulfill(status=500, json={"detail": "Диск занят"}))
    stand.row("Лодка").get_by_role("button", name="Принять").focus()
    page.keyboard.press("Enter")
    expect(page.locator(".cx-toast")).to_contain_text("Диск занят")
    expect(stand.row("Лодка").get_by_role("button", name="Принять")).to_be_focused()
    expect(stand.rows).to_have_count(2)
    # he has sent the accepted one back after all, and the agent has answered anew: the new answer stands there instead of the line
    page.unroute("**/tasks/decide*")
    changes.record_owner_event(stand.forest[1], "return", "T2", "Свет холодный", ref=stand.events("accept")[-1]["ref"])
    stand.answer("T2", "Фонари теперь теплее")
    page.evaluate("document.dispatchEvent(new CustomEvent('bb:soft-refresh'))")
    expect(stand.rows.first).to_contain_text("Фонари теперь теплее")
    expect(stand.home.locator(".hm-list .at-done")).to_have_count(0)


def test_what_nobody_hurries_him_with_stands_last_and_the_rest_by_time(stand):
    mapping = stand.others["Мебель"][1] / "onboarding" / "mapping.json"
    said = json.loads(mapping.read_text(encoding="utf-8"))
    mapping.write_text(json.dumps({**said, "owner_questions": [{"topic": "queue", "question": "Где список задач?"}]}, ensure_ascii=False), encoding="utf-8")
    stand.answer("T1", "Мост готов")
    duty.report(stand.others["Поваренная книга"][1], "claude", "Ночью собрал книгу")
    stand.page.wait_for_timeout(1100)  # the journal keeps whole seconds
    stand.answer("T2", "Фонари готовы")
    stand.open()
    expect(stand.rows).to_have_count(4)
    names = [stand.rows.nth(n).locator(".hm-w-title").inner_text() for n in range(4)]
    assert names[0] == "Фонари на опушке" and set(names[1:3]) == {"Мост через ручей", "Ночью собрал книгу"} and names[3] == "Где список задач?", names


def test_one_project_is_gone_through_alone_and_the_others_wait(stand):
    inside = stand.others["Мебель"][1]
    stand.answer("T1", "Мост готов")
    stand.answer("T1", "Стул стоит ровно", companion=inside)
    duty.report(inside, "claude", "Клей закончился")
    stand.open()
    stand.card("Мебель").get_by_role("button", name="Мебель: ждут вас 2").click()
    stand.home.get_by_role("button", name="Разобрать подряд: 2").click()
    queue = stand.whole.locator(".at-q")
    expect(queue).to_have_count(2)
    expect(stand.whole.locator(".at-queue")).not_to_contain_text("Мост")
    queue.filter(has_text="Клей закончился").click()
    stand.whole.get_by_role("button", name="Прочитано").click()
    expect(queue).to_have_count(1)
    expect(stand.whole.locator(".at-d-title")).to_have_text("Стул")
    expect(stand.whole.locator(".at-d-title")).to_be_focused()
    stand.whole.get_by_role("button", name="Принять", exact=True).click()
    expect(stand.whole).to_contain_text("В проекте Мебель вас ничего не ждёт")
    stand.whole.get_by_role("button", name="Разобрать остальные проекты: 1").click()
    expect(stand.whole.locator(".at-d-title")).to_have_text("Мост через ручей")


def test_an_answer_that_did_not_come_is_told_and_what_was_known_stays(stand):
    page = stand.page
    stand.answer("T1", "Мост готов")
    stand.open()
    stand.works(running=[{"project_id": stand.forest[0], "project": "Лесная сказка", "job": "j-" + "1" * 24, "status": "running", "operation": "Картинка по словам", "gpu": True, "since": _ago(1), "fraction": .4, "doing": None, "who": "вы"}])
    pc, cover = stand.home.locator(".hm-pc"), stand.card("Лесная сказка").locator(".hm-cover.has-pic")
    expect(pc).to_contain_text("Картинка по словам")
    expect(cover).to_be_visible()
    refuse = lambda r: r.fulfill(status=500, json={"detail": "Журнал занят"})  # noqa: E731
    for path in ("**/api/attention", "**/front", "**/api/machine/status"):
        page.route(path, refuse)
    with page.expect_response("**/front"):
        page.evaluate("() => { document.dispatchEvent(new CustomEvent('bb:soft-refresh')); BBMachine.refresh(); }")
    expect(stand.home.locator(".hm-said")).to_contain_text("Очередь не обновилась: Журнал занят. Здесь то, что было сегодня в")
    expect(stand.row("Мост через ручей")).to_be_visible()
    expect(pc).to_contain_text("Студия не отвечает. Здесь то, что было сегодня в")
    expect(pc).to_contain_text("Картинка по словам")
    page.wait_for_timeout(200)
    expect(cover).to_be_visible()
    stand.row("Мост через ручей").get_by_role("button", name="Принять").click()  # decided over an old queue all the same
    stand.wrote(1, "accept")
    for path in ("**/api/attention", "**/front", "**/api/machine/status"):
        page.unroute(path, refuse)
    page.evaluate("() => { BBConnected.page.refreshNav(); BBMachine.refresh(); }")
    expect(stand.home.locator(".hm-said")).to_have_text("")
    expect(pc.locator(".cx-warn")).to_be_hidden()


def test_it_is_sent_back_with_words_over_the_page_and_the_page_comes_back(stand):
    page = stand.page
    stand.answer("T1", "Мост готов")
    stand.answer("T2", "Фонари готовы")
    stand.open()
    stand.row("Мост через ручей").get_by_role("button", name="На доработку").click()
    expect(stand.home).to_be_hidden()
    expect(stand.whole.locator(".at-q.is-on")).to_contain_text("Мост через ручей")
    words = stand.whole.get_by_label("Замечание")
    expect(words).to_be_focused()
    page.keyboard.type("Перила")
    stand.back_home()
    stand.row("Мост через ручей").get_by_role("button", name="На доработку").click()
    expect(words).to_be_focused()
    expect(words).to_have_value("Перила")  # what he has begun to write waits for him
    page.keyboard.press("End")
    page.keyboard.type(" ниже")
    stand.whole.get_by_role("button", name="На доработку", exact=True).click()
    expect(stand.whole.locator(".at-done")).to_contain_text("Возвращено на доработку: Мост через ручей")
    expect(stand.whole.locator(".at-q.is-on")).to_contain_text("Фонари на опушке")
    stand.wrote(1, "return")
    stand.back_home()
    expect(stand.whole).to_be_hidden()
    expect(stand.rows).to_have_count(1)
    stand.point(stand.row("Фонари на опушке").locator(".hm-w-more"))  # the whole card opens it
    expect(stand.whole.locator(".at-d-title")).to_have_text("Фонари на опушке")
    stand.back_home()
    expect(stand.row("Фонари на опушке").locator(".hm-w-title")).to_be_focused()
    page.locator('.nav-item[data-view="attention"]').click()
    expect(stand.home).to_be_visible()


def test_the_newest_are_shown_first_and_the_rest_by_a_press(stand):
    for n in range(1, 7):
        stand.answer(f"T{n}", f"Готово {n}")
    (stand.forest[2].parent / "Мебель" / "цвет.png").write_bytes(_picture("#7a2a4a"))
    questions.ask_owner(stand.others["Мебель"][1], "codex", "Какого цвета обивка?", options=["Зелёная", {"text": "Синяя", "image": "цвет.png"}])
    stand.open()
    expect(stand.rows).to_have_count(4)
    expect(stand.rows.first).to_contain_text("Какого цвета обивка?")
    expect(stand.rows.first.locator(".hm-w-pic img")).to_have_js_property("naturalWidth", 480)  # what is asked about is seen at once
    stand.home.get_by_role("button", name="Показать ещё 3").click()
    expect(stand.rows).to_have_count(7)
    # one project only, from its card
    stand.card("Мебель").get_by_role("button", name="Мебель: ждут вас 1").click()
    expect(stand.rows).to_have_count(1)
    expect(stand.home.locator(".hm-waits .hm-n")).to_have_text("7")
    stand.home.get_by_role("button", name="Только Мебель ✕").click()
    expect(stand.rows).to_have_count(4)
    # a question is answered over the page; the deck asks one after another
    stand.row("Какого цвета обивка?").get_by_role("button", name="Ответить").click()
    expect(stand.whole.locator(".at-side")).to_contain_text("Какого цвета обивка?")
    expect(stand.whole.locator(".at-side .qs-card")).to_be_focused()
    stand.back_home()
    expect(stand.home.locator(".hm-one").first).to_contain_text("1 вопрос")
    stand.home.get_by_role("button", name="Отвечать по одному").click()
    expect(stand.whole.locator(".qs-deck")).to_contain_text("Какого цвета обивка?")
    stand.whole.get_by_role("radio", name="Синяя").or_(stand.whole.get_by_role("button", name="Синяя")).first.click()


def test_what_the_computer_does_is_told_as_it_goes(stand):
    page = stand.page
    stand.open()
    forest = {"project_id": stand.forest[0], "project": "Лесная сказка"}
    pc = stand.home.locator(".hm-pc")
    stand.works()
    expect(pc).to_contain_text("Сейчас компьютер ничего не считает")
    job = {**forest, "job": "j-" + "1" * 24, "status": "running", "operation": "Картинка по словам", "gpu": True, "since": _ago(12), "fraction": .4, "doing": "Рисую второй вариант", "who": "вы"}
    waits = {**forest, "job": "j-" + "2" * 24, "status": "queued", "operation": "Нарезка видов", "gpu": False, "since": _ago(3), "waits": "ждёт памяти: нужно 6 ГБ", "can_hurry": True, "who": "вы"}
    broke = {**forest, "job": "j-" + "3" * 24, "operation": "Звук шагов", "who": "claude", "at": _ago(30), "why": "не хватило видеопамяти", "hint": "Закройте игру и запустите снова", "can_again": True, "by": "agent:claude"}
    run = {"id": "r-1", "agent": "codex", "runner_title": "Codex", "title": "Проверить мост", "started_at": _ago(2), "doing": "читает файлы", **forest}
    stand.works(running=[job], queued=[waits], failed=[broke], runs=[run])
    going = pc.locator(".hm-j").filter(has_text="Картинка по словам")
    expect(going).to_contain_text("40%")
    expect(going).to_contain_text("идёт 12 мин")
    expect(going).to_contain_text("Рисую второй вариант")
    expect(pc.locator("h4").first).to_have_text("Идут сейчас: 2")
    expect(pc.locator(".hm-j").filter(has_text="Проверить мост")).to_contain_text("Codex: читает файлы")
    expect(pc.locator(".hm-j.is-queued")).to_contain_text("Ждёт памяти: нужно 6 ГБ")
    expect(pc.locator(".hm-failed")).to_contain_text("не хватило видеопамяти")
    # it goes on: the same row, further; how long it takes is told by its own pace
    going.evaluate("n => { n.dataset.same = 'yes'; }")
    page.evaluate("() => { const now = Date.now; Date.now = () => now() + 60000; }")
    stand.works(running=[{**job, "fraction": .6}], queued=[waits], failed=[broke], runs=[run])
    expect(going).to_contain_text("60%")
    expect(going).to_contain_text("ещё около 2 мин")
    expect(going).to_have_attribute("data-same", "yes")
    asked = []
    page.route("**/api/machine/failures/*", lambda r: (asked.append((r.request.url.rsplit("/", 1)[1], r.request.post_data_json)), r.fulfill(json={}))[1])
    page.route("**/hurry", lambda r: (asked.append(("hurry", r.request.url)), r.fulfill(json={}))[1])
    pc.get_by_role("button", name="Запустить снова").click()
    pc.get_by_role("button", name="Не ждать").click()
    page.wait_for_timeout(300)
    assert [a[0] for a in asked] == ["again", "hurry"] and asked[0][1]["job"] == broke["job"], asked
    stand.works()
    expect(pc).to_contain_text("Сейчас компьютер ничего не считает")
    expect(pc.locator(".hm-j")).to_have_count(0)


def test_a_project_has_its_picture_its_news_and_the_place_where_he_stopped(stand):
    page = stand.page
    set_route(stand.forest[1], "owner", "Игра", ["game"])
    stand.answer("T3", "Лодка держится на воде")
    stand.open()
    card = stand.card("Лесная сказка")
    expect(card.locator(".hm-cover.has-pic img")).to_have_js_property("complete", True)
    expect(card).to_contain_text("Игра")
    expect(card).not_to_contain_text("Продолжить")
    expect(stand.card("Мебель").locator(".hm-cover .pj-icon")).to_be_visible()
    stand.point(card.locator(".hm-cover"))  # the whole card opens the project
    expect(page.locator(".ps-name")).to_have_text("Лесная сказка")
    page.locator(".pj-sec").filter(has_text="Документы").click()
    page.locator('.pj-tab[data-tab="decisions"]').click()
    page.locator('.nav-item[data-view="attention"]').click()
    expect(card.get_by_role("button", name="Продолжить: Решения")).to_contain_text("только что")
    expect(stand.home.locator(".hm-p").first).to_have_attribute("data-project", stand.forest[0])
    # a tool is remembered as well, and opened again with the same project
    page.evaluate("p => BBTools.openShop(BBTools.shops().find(t => t.id === 'review-board'), { project: p })", stand.forest[0])
    expect(page.locator(".tv-shop-frame")).to_be_visible()
    page.locator('.nav-item[data-view="attention"]').click()
    again = card.get_by_role("button", name="Продолжить: Просмотр и оценка")
    page.evaluate("p => BBConnected.choose(p)", stand.others["Мебель"][0])
    again.click()
    expect(page.locator(".tv-shop-frame")).to_be_visible()
    expect(page.locator(".ps-name")).to_have_text("Лесная сказка")


def test_a_notification_opens_the_thing_it_was_about(stand):
    page = stand.page
    stand.answer("T1", "Мост готов")
    stand.answer("T2", "Фонари готовы")
    key = f"{stand.forest[0]}|acceptance|T1"
    page.goto(f"{stand.base}/?view=attention&wait={key.replace('|', '%7C')}")
    expect(stand.whole.locator(".at-q.is-on")).to_contain_text("Мост через ручей")
    assert "wait=" not in page.url
    page.goto(f"{stand.base}/?view=attention&wait={stand.forest[0]}%7Cacceptance%7CT9")
    expect(stand.home).to_be_visible()
    expect(stand.home.locator(".hm-said")).to_contain_text("Это уже решено")


def test_what_he_opens_while_the_page_loads_stays(stand):
    """The screen of the last time comes back only when he has not gone to another one meanwhile."""
    page, held = stand.page, []
    stand.open()  # the last place is now the main page
    page.locator(".nav-item[data-view=\"feedback\"]").first.dispatch_event("click")
    expect(page.locator("#view-feedback")).to_have_class(re.compile(r"\bactive\b"))
    page.route("**/api/session*", lambda route: held.append(route))
    page.reload()
    page.locator('.nav-item[data-view="attention"]').click()
    expect(stand.home).to_be_visible()
    held[0].continue_()
    page.unroute("**/api/session*")
    page.wait_for_timeout(1500)
    expect(stand.home).to_be_visible()


def test_the_page_of_tools_is_not_painted_anew_under_the_hand(stand):
    """It is painted from memory and again with the answers: the buttons that are the same stay, and a press on them is not lost."""
    page, held = stand.page, []
    page.goto(f"{stand.base}/?project={stand.forest[0]}&tab=tools")
    expect(page.locator('[data-act="own-tools"]')).to_be_visible()
    page.route("**/api/programs/catalog*", lambda route: held.append(route))
    page.reload()
    own, cards = page.locator('[data-act="own-tools"]'), page.locator("#pj-panel-tools .tc-card")
    expect(own).to_be_visible()
    page.evaluate("() => document.querySelectorAll('#pj-panel-tools .tc-card, [data-act=own-tools]').forEach(n => { n.seen = true; })")
    expect(page.locator("#pj-panel-tools .tl-run").first).to_contain_text("Читаю список программ")
    page.wait_for_timeout(500)
    for route in held:
        route.continue_()
    page.unroute("**/api/programs/catalog*")
    expect(page.locator("#pj-panel-tools .tl-run").first).not_to_contain_text("Читаю список программ")
    assert cards.count() > 3 and page.evaluate("() => [...document.querySelectorAll('#pj-panel-tools .tc-card, [data-act=own-tools]')].every(n => n.seen)")
    own.click()
    expect(page.locator("dialog.tp-dialog")).to_be_visible()
    page.keyboard.press("Escape")


def test_a_row_of_the_menu_is_not_taken_from_under_the_hand(stand):
    """The menu stands as it was last time and is painted again with every answer: what has not changed is the very same row, and it works."""
    page, held = stand.page, []
    stand.open()
    rows = page.locator("#nav-daily .nav-tool")
    expect(rows.first).to_be_visible()
    page.route("**/api/workbench/tools*", lambda route: held.append(route))
    page.reload()
    expect(rows.first).to_be_visible()   # from memory: the Studio has not answered yet
    page.evaluate("() => document.querySelectorAll('#nav-daily .nav-tool').forEach(n => { n.seen = true; })")
    mine = page.locator('#nav-daily [data-workbench="review-board"]')
    mine.focus()
    for route in held:
        route.continue_()
    page.unroute("**/api/workbench/tools*")
    page.wait_for_timeout(1500)
    assert page.evaluate("() => { const all = [...document.querySelectorAll('#nav-daily .nav-tool')]; return all.length > 3 && all.every(n => n.seen); }")
    expect(mine).to_be_focused()
    mine.click()
    expect(page.locator(".tv-shop-frame")).to_be_visible()
    expect(mine).to_have_class(re.compile(r"\bactive\b"))


def test_nothing_sticks_out_at_any_size(stand):
    page = stand.page
    stand.answer("T1", "Мост больше не скрипит: доски прибиты заново, а перила стали выше на ладонь, чтобы ёжик не упал в воду, когда идёт по нему ночью с фонарём.",
                 shows=[{"now": {"path": "art/bridge.png"}}])
    stand.answer("T2", "Фонари горят с шести вечера.")
    questions.ask_owner(stand.others["Мебель"][1], "codex", "Какого цвета обивка у кресла, которое стоит у окна в самой большой комнате?", options=["Зелёная", "Синяя"])
    stand.answer("T1", "Стул стоит ровно", companion=stand.others["Поваренная книга"][1])
    forest = {"project_id": stand.forest[0], "project": "Лесная сказка"}
    stand.open()
    stand.works(running=[{**forest, "job": "j-" + "1" * 24, "status": "running", "operation": "Картинка по словам", "gpu": True, "since": _ago(12), "fraction": .74, "doing": "Рисую второй вариант", "who": "вы"},
                         {**forest, "job": "j-" + "4" * 24, "status": "running", "operation": "Разбор записи", "gpu": False, "since": _ago(1), "fraction": None, "doing": None, "who": "вы"}],
                queued=[{**forest, "job": "j-" + "2" * 24, "status": "queued", "operation": "Нарезка видов", "gpu": False, "since": _ago(3), "waits": "ждёт памяти: нужно 6 ГБ", "can_hurry": True, "who": "вы"}],
                failed=[{**forest, "job": "j-" + "3" * 24, "operation": "Звук шагов", "who": "claude", "at": _ago(30), "why": "не хватило видеопамяти", "hint": "Закройте игру и запустите снова", "can_again": True, "by": "agent:claude"}])
    expect(stand.home.locator(".hm-failed")).to_be_visible()
    expect(stand.home.locator(".hm-cover.has-pic")).to_have_count(1)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(350)
        out = page.evaluate("""() => { const home = document.getElementById('home'), box = home.getBoundingClientRect();
            return [...home.querySelectorAll('*')].filter(n => n.offsetParent && !n.closest('.hm-cover, .hm-bar, .hm-w-pic')).filter(n => { const r = n.getBoundingClientRect(); return r.width && (r.right > box.right + 1 || r.left < box.left - 1); })
              .map(n => `${n.className} ${n.textContent.slice(0, 40)}`).slice(0, 6); }""")
        assert not out, (width, out)
        view = page.locator("#view-attention")
        assert view.evaluate("v => v.scrollWidth <= v.clientWidth + 1"), width
        assert not edge_flaws(page), width
        over = page.evaluate("""() => { const box = n => n.getBoundingClientRect(), all = [...document.querySelectorAll('.studio-header button, #studio-nav .nav-item[data-view="attention"] > *')].filter(n => n.offsetParent && box(n).width && !n.closest('.mb-panel'));
            const hit = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1, nav = document.querySelector('#studio-nav .nav-item[data-view="attention"]');
            return [...all.flatMap((a, i) => all.slice(i + 1).filter(b => hit(box(a), box(b))).map(b => `${a.textContent} × ${b.textContent}`)), ...(nav.scrollWidth > nav.clientWidth ? ['the menu item is cut'] : [])]; }""")
        assert not over, (width, over)
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(SHOTS) / f"home-{width}.png"))
            view.evaluate("v => { v.scrollTop = v.scrollHeight; }")
            page.wait_for_timeout(150)
            page.screenshot(path=str(Path(SHOTS) / f"home-{width}-end.png"))
            view.evaluate("v => { v.scrollTop = 0; }")
    page.set_viewport_size({"width": 1440, "height": 900})
    stand.row("Мост через ручей").locator(".hm-w-title").click()
    expect(stand.whole.locator(".at-decide")).to_be_visible()
    if SHOTS:
        expect(stand.whole.locator(".ta-side img").first).to_have_js_property("complete", True)
        page.screenshot(path=str(Path(SHOTS) / "whole-1440.png"))
    assert not re.search(r"undefined|null|NaN", stand.whole.inner_text())
