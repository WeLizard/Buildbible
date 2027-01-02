"""The name at the top of the Studio is the choice of a project (V-172), in a real browser over made-up answers of the Studio.

    python -m pytest tools/e2e/studio_header_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import mimetypes
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from studio_stand import owner_page, running

WEB = Path(__file__).resolve().parents[2] / "src/buildbible/web"
NAMES = ["Alpha", "Bravo", "Cat", "Delta", "Echo", "Foxtrot", "Golf"]
SHOP = "/api/workbench/ui/review-board/"


class Studio:
    slow: list | None      # reads of the list wait here

    def __init__(self):
        self.rows = [{"id": n.lower(), "name": n, "attention": i % 3, "group": "Games" if n in ("Foxtrot", "Golf") else ""} for i, n in enumerate(NAMES)]
        self.fails = 0        # how many reads of the list go wrong
        self.slow = None
        self.asked = []       # what the page asked the Studio for
        self.page = None      # another page of the tool than the usual one

    def answer(self, route):
        path = urlsplit(route.request.url).path
        self.asked.append(path)
        file = WEB / "index.html" if path == "/" else WEB / path.removeprefix("/static/") if path.startswith("/static/") else None
        if file is not None and file.is_file():
            kind = "text/javascript" if file.suffix in (".js", ".mjs") else mimetypes.guess_type(file.name)[0]
            route.fulfill(content_type=kind, body=file.read_bytes())
        elif path == "/api/connected":
            if self.fails > 0:
                self.fails -= 1
                route.fulfill(status=500, json={"detail": "Диск полон"})
            elif self.slow is not None:
                self.slow.append(route)
            else:
                route.fulfill(json=self.rows)
        elif path == "/api/session":
            route.fulfill(json={"is_owner": True})
        elif path == "/api/projects":
            route.fulfill(json=[{"id": "old", "name": "Old", "root": "C:/old"}])
        elif path == "/api/attention":
            route.fulfill(json=[])
        elif path == "/api/workbench/tools":
            route.fulfill(json={"tools": [{"id": "review-board", "title": "Просмотр и оценка", "offers": [], "ui_url": SHOP, "ui_title": "Просмотр"}]})
        elif path == SHOP:
            route.fulfill(content_type="text/html", body=self.page or "<!doctype html><button id=inside>Внутри</button><textarea></textarea>")
        else:
            route.fulfill(status=404, json={"detail": "Нет"})


@contextmanager
def opened(studio, address="/", **viewport):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-gpu"])
        page = browser.new_context(viewport={"width": 1400, "height": 860, **viewport}).new_page()
        page.route("**/*", studio.answer)
        try:
            page.goto(f"http://studio.test{address}")
            yield page
        finally:
            for route in studio.slow or []:
                route.fulfill(json=studio.rows)
            browser.close()


def name(page):
    return page.locator(".ps-name")


def switch(page):
    return page.locator("#project-switch")


def choose(page, project):
    page.locator("#project-button").click()
    switch(page).get_by_role("button", name=project).click()


def tool(page):
    page.locator("#nav-daily").get_by_role("button", name="Просмотр и оценка").click()
    expect(page.locator(".tv-shop-frame")).to_be_visible()


def test_long_tool_title_stays_readable_beside_phone_actions():
    with opened(Studio()) as page:
        choose(page, "Alpha")
        tool(page)
        expect(page.frame_locator(".tv-shop-frame").locator("#inside")).to_be_visible()
        title = page.locator(".tv-title")
        title.evaluate("e => e.textContent = 'Сравнение изображений и материалов проекта'")
        page.set_viewport_size({"width": 390, "height": 850})
        page.wait_for_function("""() => {
            const heading = document.querySelector('.tv-title'), actions = document.querySelector('.tv-actions');
            const words = heading.getBoundingClientRect(), buttons = actions.getBoundingClientRect();
            return heading.scrollWidth <= heading.clientWidth + 1 && getComputedStyle(heading).whiteSpace === 'normal'
                && heading.offsetHeight <= 3 * parseFloat(getComputedStyle(heading).lineHeight) + 1
                && (buttons.top >= words.bottom || buttons.left >= words.right)
                && actions.scrollWidth <= actions.clientWidth + 1 && buttons.right <= innerWidth;
        }""", timeout=3500)
        expect(page.locator(".tv-close")).to_be_in_viewport()


def test_legacy_context_stays_with_its_view_when_the_menu_is_closed():
    with opened(Studio()) as page:
        page.route("**/api/projects", lambda r: r.fulfill(json=[
            {"id": "old", "name": "Old", "root": "C:/old"},
            {"id": "next", "name": "Next", "root": "C:/next"},
        ]))
        page.locator(".nav-legacy summary").click()
        page.locator('.nav-legacy [data-view="graph"]').click()
        where = page.locator("#view-graph .legacy-project-context")
        expect(where).to_contain_text("Old")
        page.locator("#project-select").select_option("next")
        expect(where).to_contain_text("Next")
        page.locator(".nav-legacy summary").click()
        page.set_viewport_size({"width": 390, "height": 850})
        expect(where).to_be_in_viewport()
        expect(where).to_contain_text("Next")
        expect(name(page)).to_have_text("BuildBible Studio")


def test_without_a_project_the_studio_opens_on_its_main_page():
    with opened(Studio()) as page:
        expect(name(page)).to_have_text("BuildBible Studio")
        expect(page.locator("#view-attention")).to_be_visible()
        page.locator("#project-button").click()
        expect(page.locator("#ps-waits")).to_have_text("6")
        expect(page.locator("#ps-home")).to_have_class("ps-home active")


def test_the_main_page_waits_neither_for_the_projects_nor_for_the_old_screens():
    studio = Studio()
    studio.slow = []
    with opened(studio) as page:
        expect(page.locator("#view-attention")).to_be_visible()
        expect(page.locator("#home .hm-waits")).to_contain_text("Сейчас вас ничего не ждёт")
        page.wait_for_timeout(300)
        assert studio.slow and not page.locator(".nav-project").count(), "the list is still on its way"
        old = [p for p in studio.asked if p.startswith("/api/projects/")]
        assert not old, "a browser keeps six requests at a time: nobody has opened these screens"
        page.evaluate("document.querySelector('.nav-legacy').open = true")
        page.locator('.nav-item[data-view="graph"]').click()
        page.wait_for_timeout(300)
        assert {p for p in studio.asked if p.startswith("/api/projects/")} == {"/api/projects/old/graph", "/api/projects/old/tasks"}
        # a reload comes back to the old screen, and it reads its own
        studio.asked.clear()
        page.reload()
        expect(page.locator("#view-graph")).to_be_visible()
        page.wait_for_timeout(300)
        assert {p for p in studio.asked if p.startswith("/api/projects/")} == {"/api/projects/old/graph", "/api/projects/old/tasks"}


def test_a_studio_without_projects_begins_with_the_first_one():
    studio = Studio()
    studio.rows = []
    with opened(studio) as page:
        expect(page.locator("#cx-places")).to_be_visible()
        expect(name(page)).to_have_text("BuildBible Studio")


def test_the_chosen_project_is_the_name_at_the_top_and_stays_after_a_reload():
    studio = Studio()
    with opened(studio) as page:
        choose(page, "Cat")
        expect(switch(page)).to_be_hidden()
        expect(name(page)).to_have_text("Cat")
        # a screen of the menu keeps the project
        page.locator('.nav-item[data-view="attention"]').click()
        expect(name(page)).to_have_text("Cat")
        # the list may come late: the name does not turn into that of the program meanwhile
        studio.slow = []
        page.reload()
        expect(name(page)).to_have_text("Cat")
        page.wait_for_timeout(300)
        assert studio.slow, "the list is still on its way"
        routes, studio.slow = studio.slow, None
        for route in routes:
            route.fulfill(json=studio.rows)
        expect(page.locator(".nav-project")).to_have_count(len(NAMES))
        expect(name(page)).to_have_text("Cat")
        # it was taken off the list since: no project over the same screen
        studio.rows = [r for r in studio.rows if r["id"] != "cat"]
        page.reload()
        expect(name(page)).to_have_text("BuildBible Studio")
        expect(page.locator("#view-attention")).to_be_visible()
        studio.rows = Studio().rows
        page.reload()
        choose(page, "Cat")
        # and back to no project
        page.locator("#project-button").click()
        page.locator("#ps-home").click()
        expect(name(page)).to_have_text("BuildBible Studio")
        page.reload()
        expect(page.locator(".nav-project")).to_have_count(len(NAMES))
        expect(name(page)).to_have_text("BuildBible Studio")


def test_the_page_he_left_is_read_beside_the_list_and_not_after_it():
    studio = Studio()
    with opened(studio) as page:
        choose(page, "Cat")
        studio.slow = []
        studio.asked.clear()
        page.reload()
        expect(page.locator(".nav-project")).to_have_count(len(NAMES))   # as the list was last time
        page.wait_for_timeout(300)
        assert studio.slow and studio.asked.count("/api/connected") == 1 and "/api/connected/cat" in studio.asked, studio.asked
        # the list has come: he has one more project, and the page of his is not read again
        routes, studio.slow = studio.slow, None
        studio.rows = [*studio.rows, {"id": "hotel", "name": "Hotel", "attention": 0, "group": ""}]
        for route in routes:
            route.fulfill(json=studio.rows)
        expect(page.locator(".nav-project")).to_have_count(len(NAMES) + 1)
        assert studio.asked.count("/api/connected/cat") == 1
        expect(page.locator(".nav-project.active")).to_have_attribute("data-project", "cat")
        # the project was taken off the list since: the main page, as with any project that is not there
        studio.rows = [r for r in studio.rows if r["id"] != "cat"]
        page.reload()
        expect(page.locator("#view-attention")).to_be_visible()
        expect(name(page)).to_have_text("BuildBible Studio")


def test_the_settings_of_folders_wait_for_the_list_itself(tmp_path):
    """The folders are not kept in the browser. Were the settings open without them, a folder added now would put out the others."""
    held = []
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_bytes(b"# A")
    with running(tmp_path / "state") as studio, sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-gpu"])
        with owner_page(browser, studio, tmp_path / "Cat", tmp_path / "Cat-bb", {"README.md": b"# Cat"}) as (page, project):
            base = studio[1]
            saved = page.context.request.put(f"{base}/api/connected/{project}/private", data={"folders": [str(notes)]}, headers={"Origin": base})
            assert saved.ok, saved.text()
            choose(page, "Cat")
            more = page.locator("#cx-detail .tb-more")
            expect(more).to_be_visible()
            page.route("**/api/connected", lambda route: held.append(route), times=1)
            page.reload()
            more.click()
            page.get_by_role("menuitem", name="Подключение и папки").click()
            settings = page.locator("#cx-detail .pc")
            expect(settings).to_have_text("Читаю папки проекта…")
            assert held and "notes" not in page.evaluate("() => JSON.stringify(localStorage)")
            for route in held:
                route.continue_()
            expect(settings.locator(".pc-folder-path")).to_contain_text(["notes"])
            expect(settings).to_contain_text("Cat-bb")
        browser.close()


def test_an_open_menu_of_the_project_is_not_drawn_anew_under_the_hand(tmp_path):
    """The registers are read after the page is drawn, and the page is drawn again with them: a menu opened in between stays."""
    held = []
    with running(tmp_path / "state") as studio, sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-gpu"])
        with owner_page(browser, studio, tmp_path / "Cat", tmp_path / "Cat-bb", {"README.md": b"# Cat"}) as (page, _project):
            page.route("**/registers", lambda route: held.append(route), times=1)
            choose(page, "Cat")
            more = page.locator("#cx-detail .tb-more")
            more.click()
            item = page.get_by_role("menuitem", name="Подключение и папки")
            expect(item).to_be_visible()
            drawn = more.element_handle()
            page.wait_for_timeout(300)
            assert held, "the page did not ask for the registers"
            with page.expect_response("**/registers"):
                held[0].continue_()
            page.wait_for_timeout(600)
            expect(item).to_be_visible()
            page.keyboard.press("Escape")
            expect(item).to_be_hidden()
            page.wait_for_function("e => !e.isConnected", arg=drawn, timeout=5000)  # closed: the page takes what came
        browser.close()


def test_the_menu_of_tools_stands_as_it_was_until_it_is_read():
    studio = Studio()
    with opened(studio) as page:
        expect(page.locator("#nav-daily").get_by_role("button", name="Просмотр и оценка")).to_be_visible()
        page.route("**/api/workbench/tools", lambda route: None)
        page.reload()
        expect(page.locator("#nav-daily").get_by_role("button", name="Просмотр и оценка")).to_be_visible()


def test_the_list_is_walked_with_the_keys():
    with opened(Studio()) as page:
        expect(page.locator(".nav-project")).to_have_count(len(NAMES))
        page.keyboard.press("/")
        expect(page.locator("#nav-search")).to_be_focused()
        page.keyboard.type("golf")
        shown = switch(page).locator(".nav-project-name")
        expect(shown.filter(visible=True)).to_have_text(["Golf"])
        page.keyboard.press("Enter")
        expect(switch(page)).to_be_hidden()
        expect(name(page)).to_have_text("Golf")
        # what was looked for last time does not hide the list the next time
        page.keyboard.press("/")
        expect(page.locator("#nav-search")).to_have_value("")
        expect(shown.filter(visible=True)).to_have_count(len(NAMES))
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Escape")
        expect(switch(page)).to_be_hidden()
        expect(name(page)).to_have_text("Golf")


def test_a_list_opened_before_the_projects_have_come_takes_the_keyboard_to_the_search():
    studio = Studio()
    studio.slow = []
    with opened(studio) as page:
        page.wait_for_timeout(300)
        page.keyboard.press("/")
        expect(switch(page)).to_be_visible()
        routes, studio.slow = studio.slow, None
        for route in routes:
            route.fulfill(json=studio.rows)
        expect(page.locator("#nav-search")).to_be_focused()
        # the main page has opened by itself meanwhile: only his own press closes the list
        expect(page.locator("#view-attention")).to_be_visible()
        expect(switch(page)).to_be_visible()


def test_a_tool_goes_back_to_where_it_was_opened_from():
    with opened(Studio()) as page:
        choose(page, "Cat")
        tool(page)
        expect(name(page)).to_have_text("Cat")
        page.locator(".tv-close").click()
        expect(page.locator("#view-connected")).to_be_visible()
        expect(name(page)).to_have_text("Cat")
        # from the main page: the tool shows the files of the last project, and the name says so
        page.locator("#project-button").click()
        page.locator("#ps-home").click()
        tool(page)
        expect(name(page)).to_have_text("Cat")
        page.locator(".tv-close").click()
        expect(page.locator("#view-attention")).to_be_visible()
        expect(name(page)).to_have_text("BuildBible Studio")


def test_closing_a_screen_that_a_reload_brought_back_leads_to_the_main_page():
    """There is nothing before it to go back to; «Добавить проекты» is not a place he came from."""
    with opened(Studio()) as page:
        page.evaluate("""() => localStorage.setItem('bb_studio_place_v1', JSON.stringify({ kind: 'stubs', group: '' }))""")
        page.reload()
        expect(page.locator("#view-tool")).to_be_visible()
        page.locator(".tv-close").click()
        expect(page.locator("#view-attention")).to_be_visible()


def test_a_tool_that_came_without_a_part_says_so():
    """Its page is newer than the shared files it got: nothing starts, and an empty rectangle explains nothing."""
    studio = Studio()
    studio.page = "<!doctype html><main></main><script type=module src=/api/lost/film.mjs></script>"
    with opened(studio) as page:
        choose(page, "Alpha")
        tool(page)
        expect(page.locator(".tv-loading")).to_contain_text("«Просмотр и оценка» не запустился")
        expect(page.locator(".tv-loading")).to_contain_text("film.mjs")
        studio.page = None
        page.locator('.tv-bar [data-act="refresh"]').click()
        expect(page.locator(".tv-loading")).to_be_hidden()
        expect(page.frame_locator(".tv-shop-frame").locator("#inside")).to_be_visible()


def test_the_list_over_an_open_tool():
    with opened(Studio()) as page:
        choose(page, "Cat")
        tool(page)
        frame = page.frame_locator(".tv-shop-frame")
        expect(frame.locator("#inside")).to_be_visible()
        page.locator("#project-button").click()
        # the way from the button to the list goes over the tool: it does not take the keyboard away
        page.mouse.move(900, 500)
        page.wait_for_timeout(100)
        page.keyboard.type("del")
        expect(page.locator("#nav-search")).to_have_value("del")
        # a press in the tool closes the list
        page.mouse.click(900, 500)
        expect(switch(page)).to_be_hidden()
        choose(page, "Delta")
        expect(name(page)).to_have_text("Delta")
        expect(page.locator("#view-connected")).to_be_visible()


def test_adding_projects_chooses_none_of_them():
    with opened(Studio()) as page:
        expect(name(page)).to_have_text("BuildBible Studio")
        page.locator("#project-button").click()
        switch(page).get_by_role("button", name="+ Добавить проекты").click()
        expect(page.locator("#cx-places")).to_be_visible()
        page.wait_for_timeout(300)
        expect(name(page)).to_have_text("BuildBible Studio")
        page.locator("#btn-refresh").click()
        page.wait_for_timeout(300)
        expect(name(page)).to_have_text("BuildBible Studio")


def test_a_list_that_did_not_come_is_told_on_the_page_and_read_again():
    studio = Studio()
    studio.fails = 1
    with opened(studio) as page:
        expect(page.locator("#workspace-status")).to_contain_text("Не удалось загрузить проекты: Диск полон")
        expect(page.locator(".nav-project")).to_have_count(len(NAMES))
        expect(page.locator("#workspace-status")).to_be_hidden()


def test_a_studio_that_went_away_is_told_in_plain_words():
    """The Studio is restarted or the computer sleeps: the page is open and nobody answers it. The browser says «Failed to fetch»; he does not see that."""
    studio = Studio()
    with opened(studio) as page:
        expect(name(page)).to_be_visible()
        page.route("**/api/**", lambda route: route.abort())
        assert page.evaluate("() => fetch('/api/duty').then(() => '', e => e.message)") == "Нет связи со Студией"
        page.reload()
        expect(page.locator("#btn-duty")).to_have_attribute("title", "Дежурство: Нет связи со Студией")
        expect(page.locator("body")).to_contain_text("Нет связи со Студией")
        assert "failed to fetch" not in page.content().lower()


def test_on_a_phone_the_menu_and_the_list_are_not_open_together():
    with opened(Studio(), width=390, height=780) as page:
        choose(page, "Cat")
        expect(name(page)).to_have_text("Cat")
        menu = page.get_by_role("button", name="Меню", exact=True)
        menu.click()
        expect(page.locator("#nav-daily")).to_be_visible()
        page.locator("#project-button").click()
        expect(menu).to_have_attribute("aria-expanded", "false")
        expect(switch(page)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        box = switch(page).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] + box["height"] <= 780
