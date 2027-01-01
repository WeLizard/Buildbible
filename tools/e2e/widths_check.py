"""No button is cut off, no words are missing and nothing hangs over the edge of its panel in a window of any width: the screens of the
Studio, a full project, the windows, the panels of the header and the page of every tool, from 1600 px down to a phone.

    python -m pytest tools/e2e/widths_check.py -q -p no:cacheprovider

A few chosen widths are not enough: a grid makes its cards narrow and wide in turn while the window grows, and the header gives up its
parts one by one (31.12.2026: between 1440 and 400 the second button hung over the edge of every card of the ready tools, and at 650
the state of the computer lay over the buttons). What a tool shows with work in it is measured by the check of that tool.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]
from buildbible.onboarding import questions, work  # noqa: E402
from dossier_project import describe, project_files  # noqa: E402
from studio_stand import WIDTHS, cut_off, flaws_at_every_width, open_tool, owner_page, running, tools_of_the_menu  # noqa: E402
from synthetic_media import png_bytes  # noqa: E402

TASKS = "# Очередь\n\n- [ ] **T1 Мост через ручей.** Доски скрипят.\n- [ ] **T2 Фонари на опушке.** Светят вечером.\n- [ ] **T3 Лодка.** Не тонет.\n"
FILES = {"TASKS.md": TASKS.encode(), "README.md": "# Сказка\n".encode(), **project_files(),
         **{f"art/bridge/{name}.png": png_bytes(320, 200, lambda x, y, tone=tone: (tone, y, 90)) for name, tone in (("was", 120), ("now", 40))}}
PANELS = ("status", "ram", "jobs", "agents", "services")   # of the header, by the names of its cells
WINDOWS = {
    "own tools": "() => BBOwnTools.open()",
    "report": "() => document.getElementById('nav-report').click()",
    "memo of a tool": "project => BBToolGuide.open({ title: 'Просмотр и оценка', project, projectName: 'Лесная сказка', tool: 'review-board' })",
    "stop": "() => document.querySelector('.mb-stop').click()",
    "phone": "() => document.getElementById('mobile-device-open').click()",
    "to a card": "project => { BBPackages.save({ projectId: project, sources: [{ from: 'art/cat/concept/one.png' }] }); }",
    "picture of the screen": "async () => (await import('/static/screenshot.js')).openShot('picture')",
}

pytestmark = pytest.mark.timeout(300)


class Stand:
    def __init__(self, page, base, project):
        self.page, self.base, self.project, self.spoiled = page, base, project, {}

    def look(self, where):
        """The window goes through all the widths over what is open now."""
        found = flaws_at_every_width(self.page)
        if found:
            self.spoiled[where] = found

    def whole(self):
        assert not self.spoiled, "\n" + "\n".join(f"{where}: {flaw} ({widths})" for where, found in self.spoiled.items() for flaw, widths in found.items())

    def view(self, name):
        self.page.evaluate("v => document.querySelector(`[data-view=\"${v}\"]`).click()", name)

    def tab(self, name):
        self.page.evaluate("t => document.querySelector(`.pj-tab[data-tab=\"${t}\"]`).click()", name)

    def of_project(self, tab):
        self.page.goto(f"{self.base}/?project={self.project}&tab={tab}")
        self.page.locator(".pj-tab").first.wait_for(state="attached")
        self.page.wait_for_load_state("networkidle")


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    here = tmp_path_factory.mktemp("widths")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(here / "state") as one, owner_page(browser, one, here / "Лесная сказка", here / "companion", FILES) as (page, project):
            page.set_default_timeout(15_000)
            page.set_viewport_size({"width": WIDTHS[0], "height": 900})
            describe(here / "companion")
            work.report(here / "companion", "claude", "T1", "Мост больше не скрипит: доски прибиты заново, а перила стали выше на ладонь.",
                        claim_id=work.take(here / "companion", "claude", "T1")["id"], shows=[{"was": {"path": "art/bridge/was.png"}, "now": {"path": "art/bridge/now.png"}}])
            questions.ask_owner(here / "companion", "codex", "Какого цвета обивка у кресла, которое стоит у окна в самой дальней комнате?", options=["Зелёная, как листья на опушке", "Синяя"])
            yield Stand(page, one[1], project)
        browser.close()


@pytest.fixture
def stand(studio):
    studio.spoiled = {}
    return studio


CUT = {   # how a button «Да» lies in a page → what is said of it, or None when he sees it whole or scrolls to it
    '<div style="height:60px;overflow:hidden"><button style="margin-top:-12px">Да</button></div>': "above",
    '<div style="height:60px;overflow:hidden"><button style="margin-top:50px">Да</button></div>': "below",
    '<div style="height:60px;overflow:clip"><p><button style="position:relative;top:70px">Да</button></p></div>': "below",
    '<div style="height:60px;overflow:auto"><button style="margin-top:300px">Да</button></div>': None,
    '<div style="height:60px;overflow:auto;display:flex;flex-direction:column;justify-content:center"><button style="flex:none;height:200px">Да</button></div>': "above",
    '<div style="height:60px;overflow:hidden"><button style="position:absolute;top:200px">Да</button></div>': None,   # the box does not hold it
    '<div style="position:relative;height:60px;overflow:hidden"><button style="position:absolute;top:200px">Да</button></div>': "below",
    '<button style="position:fixed;bottom:-20px">Да</button>': "window",
    '<button style="margin-top:3000px">Да</button>': None,
    '<style>body { height: 100vh; overflow: hidden }</style><button style="margin-top:3000px">Да</button>': "window",
    '<div style="width:60px;overflow:hidden"><button style="margin-left:50px">Да</button></div>': "right of",
    '<div style="width:60px;overflow:hidden"><button style="margin-left:-9px">Да</button></div>': "left of",
    '<div style="width:60px;overflow:auto"><button style="margin-left:300px">Да</button></div>': None,
    '<div style="width:300px;height:60px;overflow:hidden"><button>Да</button></div>': None,
    '<div style="position:relative;height:60px;overflow:hidden;pointer-events:none"><button style="position:absolute;top:0;transform:translate(9px,200px)">Да</button></div>': None,   # a point of a picture
    # A list that scrolls and is cut off itself: its first line is seen, its last one never comes into sight.
    '<div style="height:90px;overflow:hidden"><div style="height:120px;overflow:auto"><button>Да</button><p style="height:500px"></p></div></div>': None,
    '<div style="height:90px;overflow:hidden"><div style="height:120px;overflow:auto"><p style="height:500px"></p><button>Да</button></div></div>': "below",
    '<div style="height:60px;overflow:hidden"><div style="margin-top:70px;height:60px;overflow:auto"><button>Да</button></div></div>': "below",
    '<div style="height:9px;overflow:auto"><button>Да</button></div>': "below",
    '<div style="height:200px;overflow:auto"><textarea style="height:600px" aria-label="Да"></textarea></div>': None,   # read in parts
}


def test_the_measure_sees_a_button_cut_at_any_side(stand):
    page = stand.page.context.new_page()
    try:
        for laid, said in CUT.items():
            page.set_content(laid)
            found = cut_off(page)
            assert bool(found) == bool(said) and all(said in one for one in found), (laid, found)
    finally:
        page.close()


def test_the_screens(stand):
    page = stand.page
    page.goto(stand.base)
    page.locator('.nav-item[data-view="attention"]').wait_for()
    views = page.evaluate("() => [...new Set([...document.querySelectorAll('[data-view]')].map(n => n.dataset.view))]")
    assert len(views) > 8, views
    for view in views:
        stand.view(view)
        page.wait_for_timeout(300)
        if view == "catalog":
            expect(page.locator("#view-catalog .cat-card").first).to_be_visible(timeout=20_000)
        stand.look(view)
    # A card of the ready tools is opened beside the others, and one of them has a decision.
    stand.view("catalog")
    first = page.locator(".cat-card").first
    first.get_by_role("button", name="Хочу подключить").click()
    expect(first).to_contain_text("Изменить")
    page.locator(".cat-card-open").nth(2).click()
    expect(page.locator(".cat-detail").first).to_be_visible()
    page.wait_for_timeout(300)
    stand.look("catalog, a card is open")
    stand.whole()


def test_the_page_of_a_project(stand):
    page = stand.page
    stand.of_project("now")
    tabs = page.evaluate("() => [...document.querySelectorAll('.pj-tab')].map(n => n.dataset.tab)")
    assert len(tabs) > 8, tabs
    for tab in tabs:
        stand.tab(tab)
        page.wait_for_load_state("networkidle")
        # What unfolds on the page is unfolded: a task, a question, the parts that are closed at first.
        page.evaluate("""() => [...document.querySelectorAll('#view-connected :is(button.pj-row-open, summary, button[aria-expanded="false"]:not([aria-haspopup]))')]
          .filter(n => n.checkVisibility()).slice(0, 6).forEach(n => n.click())""")
        page.wait_for_timeout(300)
        stand.look(tab)
    stand.whole()


def test_the_windows_and_the_panels_of_the_header(stand):
    page = stand.page
    stand.of_project("tools")
    for name in PANELS:
        page.locator(f".mb-{name}").evaluate("n => n.click()")
        expect(page.locator(".mb-panel")).to_be_visible()
        page.wait_for_timeout(300)
        stand.look(f"panel {name}")
        page.keyboard.press("Escape")
    for name, opens in WINDOWS.items():
        page.evaluate(opens, stand.project)
        expect(page.locator("dialog[open]").first, name).to_be_visible()
        page.wait_for_timeout(300)
        stand.look(name)
        page.evaluate("() => document.querySelectorAll('dialog[open]').forEach(d => d.close())")
    page.locator("#project-button").click()
    stand.look("list of projects")
    page.keyboard.press("Escape")
    # The header has the most in it while the computer works and a picture of the screen is being made ready.
    page.evaluate("() => { document.querySelector('.mb-stop').hidden = false; document.querySelector('.snip-note').textContent = 'Окно снимка не открылось. Обновите страницу.'; }")
    stand.look("header at work")
    stand.whole()


def test_the_page_of_every_tool(stand):
    stand.of_project("tools")
    for name in tools_of_the_menu(stand.page):
        open_tool(stand.page, name)
        stand.look(name)
    stand.whole()
