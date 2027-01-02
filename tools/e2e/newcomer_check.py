"""The first ten minutes of a new person, in real Chromium over a real Studio that knows nothing yet: no projects, no agents, no
internet. A robot goes the whole way in one piece and with the buttons a person has: the first steps, a folder that already is
there, the wizard for a game, a program and a film (one answer and several), the ready-made tools, the sketches of future ones,
the first task, an errand while there is no agent, a report about BuildBible. A press after which nothing on the page has changed
stops it: that is how the wizard failed its first person (V-33).

    python -m pytest tools/e2e/newcomer_check.py -q -p no:cacheprovider

BUILDBIBLE_SHOTS — a folder: every stage is also photographed there.
"""
from __future__ import annotations

import os
import re
import socket
import sys
import time
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from buildbible.onboarding import updates  # noqa: E402
from studio_nav import open_tab  # noqa: E402
from studio_stand import edge_flaws, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")
WINDOWS = {1440: 900, 1000: 850, 400: 850}
PROJECT = ".pj-sec:visible, .pj-section-picker select:visible"  # the parts of a project: a row, and one list in a narrow window
PATIENCE = 3.0  # seconds: a button that has shown nothing for so long is silent for a person

pytestmark = pytest.mark.timeout(600)
expect.set_options(timeout=15_000)

# All a person can see of a page: its words, what is pressed, opened, filled in, greyed out or asked for. Where the cursor stands is
# not seen, and the numbers of the computer at the top change by themselves.
SEEN = """() => {
  const own = document.querySelector('.mb'), says = [...document.body.children].flatMap(n => n.contains(own) ? [...n.children].filter(c => !c.contains(own)) : [n]).map(n => n.innerText);
  for (const n of document.querySelectorAll('button, input, select, textarea, summary, details, dialog, [aria-pressed], [aria-expanded], iframe')) {
    if (own?.contains(n) || !n.checkVisibility()) continue;
    says.push([n.tagName, n.className, n.value, n.checked, n.disabled, n.open, ...['aria-pressed', 'aria-expanded', 'aria-invalid', 'src'].map(a => n.getAttribute(a))].join());
  }
  return says.join('\\n');
}"""


# A busy computer: this answer of the Studio comes a second and a half later.
LATE = """{ const ask = window.fetch; window.fetch = async (what, ...how) => {
  if (new URL(what.url || what, location.href).pathname === '%s') await new Promise(go => setTimeout(go, 1500));
  return ask(what, ...how); }; }"""


@pytest.fixture(scope="module")
def alone(tmp_path_factory):
    """A computer without agents and without the internet, whatever the real one has. The one thing the Studio may ask for outside
    is who makes what of the future tools, and only when their section is opened (onboarding/in_work.py)."""
    here = tmp_path_factory.mktemp("alone")
    (here / "no-clients").mkdir()
    was, connect, outside = dict(os.environ), socket.socket.connect, []

    def local_only(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1"):
            outside.append(f"the Studio: {address}")
            raise OSError("no internet here")
        return connect(sock, address)

    def github(url, timeout=0):
        if "/issues?state=open" not in url:
            outside.append(f"the Studio: {url}")
        raise OSError("no internet here")

    asks, updates._open = updates._open, github
    for key in [k for k in os.environ if k.endswith("API_KEY")]:
        del os.environ[key]
    os.environ.update(BUILDBIBLE_AGENT_HOME=str(here / "agent-home"), BUILDBIBLE_CLIENT_BIN_DIR=str(here / "no-clients"),
                      CODEX_HOME=str(here / "agent-home" / ".codex"))
    socket.socket.connect = local_only
    yield outside
    socket.socket.connect, updates._open = connect, asks
    os.environ.clear()
    os.environ.update(was)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-background-networking"])
        yield browser
        browser.close()


class Person:
    """Somebody with a mouse in front of a window of this width."""

    def __init__(self, page, width):
        self.page, self.width, self.n, self.slow = page, width, 0, []

    def press(self, what):
        """A press that shows something, or it is a failure."""
        before = self.page.evaluate(SEEN)
        name = (what.get_attribute("aria-label") or what.inner_text() or "").strip().split("\n")[0]
        what.click()
        begun = time.monotonic()
        while time.monotonic() - begun < PATIENCE:
            try:
                if self.page.evaluate(SEEN) != before:
                    break
            except Error:
                break  # another page is being opened
            self.page.wait_for_timeout(40)
        else:
            raise AssertionError(f"«{name}» was pressed and nothing on the page has changed")
        if (took := time.monotonic() - begun) > .7:
            self.slow.append(f"{name}: {took:.1f} s")

    def button(self, name, where=None):
        return (where or self.page).get_by_role("button", name=name, exact=True)

    def menu(self, item):
        """Through the menu, which a narrow window keeps behind «Меню»."""
        if not item.is_visible() and self.page.locator("#nav-toggle").is_visible():
            self.press(self.page.locator("#nav-toggle"))
        self.press(item)

    def go(self, view):
        self.menu(self.page.locator(f'#studio-nav .nav-item[data-view="{view}"]'))

    def projects(self, row):
        """Through the list of projects under the name at the top."""
        self.press(self.page.locator("#project-button"))
        self.press(self.page.locator(f"#project-switch {row}"))

    def look(self, name):
        """The stage is photographed and nothing on it lies over an edge or wider than the window."""
        self.n += 1
        self.page.wait_for_timeout(350)
        if SHOTS:
            self.page.screenshot(path=Path(SHOTS) / f"{self.width}-{self.n:02}-{name}.png")
        wide = self.page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        assert wide <= 1, f"{name}: the page is wider than the window by {wide}"
        assert not (flaws := edge_flaws(self.page)), f"{name}: {flaws}"


@pytest.fixture(params=WINDOWS, ids=str)
def person(request, browser, alone, tmp_path):
    width, late = request.param if isinstance(request.param, tuple) else (request.param, None)
    with running(tmp_path / "state") as (app, base):
        context = browser.new_context(viewport={"width": width, "height": WINDOWS[width]}, service_workers="block")
        port = urlsplit(base).port

        def network(route):
            url = urlsplit(route.request.url)
            if url.path == "/api/start/folder" and not Path(route.request.post_data_json["folder"]).is_relative_to(tmp_path):
                alone.append(f"a folder of the real computer: {route.request.post_data_json['folder']}")
                route.abort()
            elif url.hostname == "127.0.0.1" and url.port == port:
                route.continue_()
            else:
                alone.append(f"the page: {url.hostname}")
                route.abort()

        context.route("**/*", network)
        if late:
            context.add_init_script(LATE % late)
        page = context.new_page()
        page.set_default_timeout(15_000)
        errors = []
        page.on("pageerror", lambda e: errors.append(f"{e}\n{e.stack or ''}"))
        page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
        yield Person(page, width)
        if SHOTS:
            page.screenshot(path=Path(SHOTS) / f"{width}-99-end.png")   # where he has stopped, if he has
        context.close()
        assert not errors, "\n".join(errors)
        assert not alone, alone


def card_of(wizard, title):
    return wizard.locator(".wz-card", has=wizard.page.locator(".n", has_text=re.compile("^" + title)))


def in_view(what):
    """The words of the question are on the screen and nothing lies over them."""
    return what.locator("h3").evaluate("""n => { const at = n.getBoundingClientRect(), y = at.top + at.height / 2;
      return y > 0 && y < innerHeight && n.contains(document.elementFromPoint(at.left + 5, y)); }""")


@pytest.mark.parametrize("person", [(1000, "/api/start")], indirect=True, ids=str)
def test_a_folder_typed_at_once_is_not_lost(person):
    """The first page tells the Studio that it was opened; the answer finds him typing."""
    folder = person.page.locator("#fs-home")
    folder.fill("X:/Mine")
    person.page.wait_for_timeout(2500)
    expect(folder).to_have_value("X:/Mine")
    expect(folder).to_be_focused()


@pytest.mark.parametrize("person", [(1000, "/api/wizard/step")], indirect=True, ids=str)
def test_two_quick_presses_on_a_busy_computer_both_count(person):
    """The answer of the Studio comes late (V-33): a card is marked at once, and the second press does not take the first one off."""
    page = person.page
    expect(page.locator("#first-steps .fs-step").first).to_be_visible()
    person.projects('[data-view="wizard"]')
    wizard = page.locator("#wizard-body")
    game, film = card_of(wizard, "Игра"), card_of(wizard, "Фильм или ролик")
    expect(game).to_be_visible()
    game.click()
    expect(game).to_have_attribute("aria-pressed", "true", timeout=700)
    film.click()
    expect(film).to_have_attribute("aria-pressed", "true", timeout=700)
    expect(wizard.locator(".wz-group").nth(1)).to_have_attribute("aria-label", "Какая это игра?")   # the answer has come
    page.wait_for_timeout(2000)
    for card in (game, film):
        expect(card).to_have_attribute("aria-pressed", "true")
    expect(game).to_contain_text("основа")


def test_a_new_person_goes_the_whole_way(person, tmp_path):
    page, press, button = person.page, person.press, person.button
    mine = tmp_path / "Old work" / "Моя книга"
    mine.mkdir(parents=True)
    (mine / "Глава 1.md").write_text("# Глава 1\n\nБыл вечер.\n", encoding="utf-8")
    (mine / "Глава 2.md").write_text("# Глава 2\n\nНаступило утро.\n", encoding="utf-8")

    # The first page of a Studio without projects: where to keep them.
    steps = page.locator("#first-steps")
    expect(steps.locator(".fs-step")).to_have_count(5)
    expect(steps.locator(".is-shown .fs-title")).to_have_text("Где хранить проекты")
    person.look("first-steps")
    steps.locator("#fs-home").fill(str(tmp_path / "Projects"))
    press(button("Хранить здесь"))
    expect(steps.locator(".is-shown .fs-title")).to_have_text("Что уже есть на компьютере")
    assert (tmp_path / "Projects").is_dir()
    person.look("computer")
    press(button("Понятно"))
    expect(steps.locator(".is-shown .fs-title")).to_have_text("Первый проект")
    person.look("first-project")

    # A folder that is already there.
    press(button("Проект уже есть"))
    places = page.locator("#cx-places")
    expect(places.locator(".pl-place")).to_have_count(1)
    person.look("places")
    press(places.get_by_role("button", name=re.compile("Добавить место")))
    folders = page.locator(".fp")
    expect(folders.locator(".fp-crumb.here")).to_have_text("Projects")
    press(button("Вверх", folders))
    for name in ("Old work", "Моя книга"):
        press(folders.locator(".fp-open", has=page.get_by_text(name, exact=True)))
        expect(folders.locator(".fp-crumb.here")).to_have_text(name)
    person.look("folders")
    press(button("Выбрать эту папку", folders))
    found = page.locator("#cx-depot .cx-depot-row", has=page.get_by_text("Моя книга", exact=True))
    expect(found).to_be_visible()
    person.look("found")
    expect(found.get_by_role("checkbox")).to_be_checked()   # the only one he has named: nothing more to tick
    press(page.locator("#cx-depot .cx-depot-go"))
    expect(page.locator(PROJECT).first).to_be_visible()
    person.look("my-project")

    # Back to the steps, to the end of them.
    person.go("start")
    expect(steps.locator(".is-shown .fs-title")).to_have_text("ИИ-помощник")
    person.look("agent")
    press(button("Пока без ИИ"))
    expect(steps.locator(".is-shown .fs-title")).to_have_text("Телефон")
    press(button("Не сейчас"))
    expect(steps.locator(".section-title")).to_have_text("Всё готово")
    person.look("steps-done")
    press(button("Открыть Студию"))
    expect(page.locator("#home")).to_be_visible()
    person.look("home")

    # The wizard: a game and a program with one answer each, a film that is a game as well with several.
    for name, kinds, which in (("Лисица", ["Игра"], 1), ("Учёт книг", ["Программа"], 1), ("Маяк", ["Фильм или ролик", "Игра"], 2)):
        person.projects('[data-view="wizard"]')
        wizard = page.locator("#wizard-body")
        expect(wizard.locator(".wz-card").first).to_be_visible()
        card = partial(card_of, wizard)
        if name == "Лисица":
            person.look("wizard")
            press(button("Создать проект", wizard))   # too early: it says what is missing
            expect(wizard.get_by_label("Название проекта")).to_have_attribute("aria-invalid", "true")
        for title in kinds:
            press(card(title))
        for title in kinds:
            expect(card(title)).to_have_attribute("aria-pressed", "true")
        question = wizard.locator(".wz-group").nth(1)
        expect(question).to_be_attached()
        person.look(f"answered-{kinds[0]}")
        if not in_view(question):   # a small window: the next question is below its edge, and that is said
            onward = wizard.locator(".wz-next")
            expect(onward).to_contain_text(question.get_attribute("aria-label"))
            press(onward)
            person.look(f"onward-{kinds[0]}")
        assert in_view(question), "the next question is out of sight and nothing leads to it"
        more = question.locator(".wz-card")
        for i in range(which):
            press(more.nth(i))
        for i in range(which):
            expect(more.nth(i)).to_have_attribute("aria-pressed", "true")
        expect(wizard.locator(".wz-line .st").first).to_be_visible()
        expect(wizard.locator(".wz-shelf").first).to_be_visible()
        person.look(f"wizard-{which}-{kinds[0]}")
        wizard.get_by_label("Название проекта").fill(name)
        press(button("Создать проект", wizard))
        opened = page.locator(f".kt, {PROJECT}").first
        expect(opened).to_be_visible()
        person.look(f"made-{name}")
        if page.locator(".kt").is_visible():
            press(button("Открыть проект"))
        expect(page.locator(PROJECT).first).to_be_visible()
        expect(page.locator("#project-button")).to_contain_text(name)
        person.look(f"project-{name}")
    assert len([p for p in (tmp_path / "Projects").iterdir() if p.name != "_buildbible"]) == 3   # each project got its own folder

    # What BuildBible asks about the last project is answered in place.
    press(page.locator(".nw-you").get_by_role("button", name=re.compile("Отвечать|Ответить")).first)
    question = page.locator('.pj-panel[data-panel="questions"]')
    expect(question).to_contain_text("Где вы ведёте список задач?")
    person.look("question")
    press(button("Ответить", question))   # no words yet: it asks for them
    question.get_by_role("textbox").fill("Здесь, в Студии")
    press(button("Ответить", question))
    expect(question).to_contain_text("Ответ сохранён")
    person.look("next-question")

    # The ready-made tools and the sketches of future ones.
    person.go("catalog")
    tools = page.locator("#cat-body")
    expect(tools.locator(".cat-card").first).to_be_visible()
    person.look("tools")
    press(tools.locator(".cat-card-open").first)
    expect(page.locator("#cat-detail")).to_be_visible()
    person.look("tool")
    press(button("Закрыть подробности"))
    tools.get_by_role("searchbox").fill("музыка")
    person.look("tools-found")
    person.menu(page.locator("#nav-tools summary", has_text="Будущие"))
    person.look("future-menu")
    press(page.locator("#nav-tools [data-stubs]").first)
    expect(page.locator("#tool-view")).to_contain_text("Будущие инструменты и функции")
    person.look("future")
    expect(page.locator("#tool-view .iw-board")).to_contain_text("GitHub не ответил")   # it was asked, and the page is whole without it
    press(page.locator("#tool-view .sb-ov-row").first)
    person.look("future-one")

    # The first task of his own.
    person.projects('.nav-project:has-text("Лисица")')
    open_tab(page, "now")
    person.look("now")
    press(button("Записать задачу"))
    person.look("task-form")
    press(button("Добавить задачу"))   # nothing written yet: it says so
    page.locator(".pj-new textarea").fill("Придумать имя лисице")
    press(button("Добавить задачу"))
    expect(page.locator('.pj-list[data-list="tasks"]')).to_contain_text("Придумать имя лисице")
    person.look("task")

    # A question to an agent from the first page of the project, on a computer without one: it is written down, and it
    # is said that there is nobody to read it yet and what to do about it.
    open_tab(page, "now")
    press(button("Дать работу агенту"))
    expect(page.locator(".ag-assign:visible")).to_contain_text("ИИ-агента на этом компьютере нет")
    person.look("errand")
    press(button("Оставить поручение"))   # nothing written yet: it says so
    page.locator(".ag-assign:visible textarea").fill("Какие имена подходят лисице?")
    press(button("Оставить поручение"))
    expect(page.locator("body")).to_contain_text("Прочитать его пока некому")
    person.look("errand-left")
    press(page.get_by_role("button", name="Ещё действия", exact=True))
    press(page.get_by_role("menuitem", name="Подключить агента…"))
    expect(page.locator(".cx-agent-setup [data-absent]")).to_be_visible()   # the program is not on this computer
    person.look("connect-agent")

    # Nobody to give the task to: it is said, and he takes it himself.
    open_tab(page, "tasks")
    card = page.locator(".cx-task", has_text="Придумать имя лисице")
    if not card.is_visible():
        press(page.locator('.pj-list[data-list="tasks"] .pj-row', has_text="Придумать имя лисице"))
    expect(card).to_be_visible()
    person.look("task-card")
    press(card.get_by_role("button", name=re.compile("Поручить")).first)
    person.look("no-agent")
    expect(card).to_contain_text("Работать можно и без неё")
    press(button("Закрыть", card))
    press(button("Делаю сам", card))
    expect(card).to_contain_text("делаете вы")
    person.look("mine")

    # Something went wrong, and he says so: the text is made here and nothing is sent.
    person.menu(page.locator("#nav-report"))
    window = page.locator("dialog[open]")
    person.look("report")
    window.locator('[data-field="what"]').fill("Не понял, куда нажимать")
    expect(window.locator(".tp-text")).to_contain_text("Не понял, куда нажимать")
    person.look("report-text")
    press(button("Закрыть", window))
    expect(window).to_have_count(0)
    print(f"\n{person.width}: slow presses: {person.slow or 'none'}")
