"""V-192: two projects are carried over from another computer with their histories; «Добавить проекты» opens both, in a wide and a narrow window.

    python -m pytest tools/e2e/ready_projects_check.py -q -p no:cacheprovider

The folder is given to the page instead of being clicked through the picker, which ``studio_depot_check.py`` goes through.
Set ``BB_SHOTS`` to a folder to keep the pictures.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from buildbible.onboarding import work
from buildbible.onboarding.adopt import adopt_project
from studio_nav import open_places
from studio_stand import edge_flaws, owner_page, running

FILES = {"README.md": b"# Film\n", "TASKS.md": "# Задачи\n\n- [ ] T-1 Первая\n".encode()}
pytestmark = pytest.mark.timeout(300)


def _carried(here: Path) -> Path:
    """Two projects with their histories, made in one place and moved to another."""
    old = here / "old"
    for name, title in (("lighthouse", "Маяк"), ("bakery", "Сайт пекарни")):
        (old / name).mkdir(parents=True)
        (old / name / "TASKS.md").write_text(f"# {title}\n\n- [ ] **T1 Первая задача.**\n- [ ] **T2 Вторая.**\n", encoding="utf-8")
        papers = [here / "papers"] if name == "bakery" else []  # a private folder that stays on the old computer
        for folder in papers:
            folder.mkdir()
        adopt_project(old / name, old / "_buildbible" / name, name=title, project_id=name, private_paths=papers, db_path=here / "old_state" / "buildbible.db")
        taken = work.take(old / "_buildbible" / name, "художник", "T1", "начал")
        work.report(old / "_buildbible" / name, "художник", "T1", "Сделано на старом компьютере.", claim_id=taken["id"])
    new = here / "computer" / "new"
    new.parent.mkdir()
    shutil.move(str(old), str(new))
    shutil.move(str(new / "bakery"), str(here / "bakery far away"))  # this one was put somewhere else
    return new


def test_what_was_carried_over_opens_with_its_history(tmp_path):
    shelf, shots = _carried(tmp_path), os.environ.get("BB_SHOTS")

    def shot(name):
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(shots) / f"{name}.png"))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(tmp_path / "state") as studio, owner_page(browser, studio, tmp_path / "film", tmp_path / "companion", FILES) as (page, _):
            page.set_default_timeout(15_000)
            page.set_viewport_size({"width": 1440, "height": 960})
            page.goto(studio[1])
            asked = []
            page.on("dialog", lambda d: (asked.append(d.message), d.accept()))

            def gives(folder):
                page.evaluate("f => { window.BBFolderPicker.pick = async () => f; }", str(folder))

            open_places(page)
            block = page.locator(".pl-ready")
            expect(block).to_contain_text("Перенесли с другого компьютера или диска?")
            shot("0-before")
            gives(tmp_path / "film")
            block.get_by_role("button", name="Открыть готовый проект…").click()
            expect(block).to_contain_text("Готовых проектов здесь нет")
            gives(shelf / "_buildbible")
            block.get_by_role("button", name="Показать другую папку…").click()
            expect(block).to_contain_text("В этой папке 2 готовых проекта.")
            light, bread = block.locator("li", has_text="Маяк"), block.locator("li", has_text="Сайт пекарни")
            expect(light).to_have_attribute("data-state", "ready")
            expect(bread).to_have_attribute("data-state", "lost")
            expect(bread).to_contain_text("здесь этой папки нет")
            for width in (1440, 1000, 820, 600, 400):
                page.set_viewport_size({"width": width, "height": 960})
                page.wait_for_timeout(300)
                block.evaluate("n => n.scrollIntoView({ block: 'center' })")
                shot(f"1-{width}")
                assert block.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), width
                assert not edge_flaws(page), width
            page.set_viewport_size({"width": 1440, "height": 960})

            light.get_by_role("button", name="Открыть", exact=True).click()
            expect(page.locator("#cx-detail .tb-title")).to_have_text("Маяк")
            assert len(asked) == 1 and "это тот же проект" in asked[0] and str(shelf / "lighthouse") in asked[0], asked
            expect(page.locator("#cx-detail").get_by_text("Первая задача").locator("visible=true").first).to_be_visible()
            shot("2-opened")

            open_places(page)
            expect(light).to_have_attribute("data-state", "connected")
            gives(tmp_path / "bakery far away")
            bread.get_by_role("button", name="Указать папку…").click()
            expect(bread).to_contain_text("Проект открыт, но эти его папки не нашлись")  # said before the project is shown
            expect(bread).to_contain_text("papers")
            page.set_viewport_size({"width": 400, "height": 960})
            block.evaluate("n => n.scrollIntoView({ block: 'center' })")
            page.wait_for_timeout(300)
            shot("3-not-all-found")
            assert not edge_flaws(page) and block.evaluate("n => [...n.querySelectorAll('*')].every(e => e.scrollWidth <= e.clientWidth + 1 || getComputedStyle(e).display === 'inline')")
            page.set_viewport_size({"width": 1440, "height": 960})
            bread.get_by_role("button", name="Перейти").click()
            expect(page.locator("#cx-detail .tb-title")).to_have_text("Сайт пекарни")
            known = {r["id"]: r for r in page.evaluate("fetch('/api/connected').then(r => r.json())")}
            assert Path(known["bakery"]["product"]) == tmp_path / "bakery far away" and Path(known["lighthouse"]["product"]) == shelf / "lighthouse"
            view = page.evaluate("fetch('/api/connected/bakery').then(r => r.json())")
            assert re.search(r"Сделано на старом компьютере", json.dumps(view, ensure_ascii=False))

            many = tmp_path / "many"
            for n in range(40):
                (many / f"project-{n}" / ".git").mkdir(parents=True)
            page.evaluate("f => fetch('/api/places', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder: f }) })", str(many))
            page.reload()
            open_places(page)
            expect(page.locator(".pl-found .cx-depot-row").first).to_be_visible()
            for width in (1440, 1000, 400):  # forty projects are found: the block stays right under the list of his places
                page.set_viewport_size({"width": width, "height": 960})
                page.wait_for_timeout(300)
                page.locator(".pl-list").evaluate("n => n.scrollIntoView({ block: 'start' })")
                shot(f"4-many-{width}")
                gap = page.evaluate("() => document.querySelector('.pl-ready').getBoundingClientRect().top - document.querySelector('.pl-list').getBoundingClientRect().bottom")
                assert 0 <= gap <= 40, (width, gap)
                assert not edge_flaws(page), width
        browser.close()


@pytest.mark.parametrize("moment", ["he is choosing the folder", "the project is open"])
def test_an_answer_that_comes_late_does_not_close_the_project_again(tmp_path, moment):
    """The list is read anew each time the page is shown. He may open a project before that answer comes."""
    shelf = _carried(tmp_path)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(tmp_path / "state") as studio, owner_page(browser, studio, tmp_path / "film", tmp_path / "companion", FILES) as (page, _):
            page.set_default_timeout(15_000)
            page.goto(studio[1])
            page.on("dialog", lambda d: d.accept())  # is it the same project: yes
            open_places(page)
            page.evaluate("f => { window.BBFolderPicker.pick = async () => f; }", str(shelf / "_buildbible"))
            block = page.locator(".pl-ready")
            with page.expect_response("**/api/connected/ready") as first:
                block.get_by_role("button", name="Открыть готовый проект…").click()
            before = first.value.json()
            bread = block.locator("li", has_text="Сайт пекарни")
            expect(bread).to_have_attribute("data-state", "lost")

            late = []
            page.route("**/api/connected/ready", lambda route: route.continue_() if late else late.append(route))
            open_places(page)
            page.evaluate("() => { window.BBFolderPicker.pick = () => new Promise(done => { window.chosen = done; }); }")
            bread.get_by_role("button", name="Указать папку…").click()
            page.wait_for_function("() => Boolean(window.chosen)")
            assert len(late) == 1

            def answer():
                with page.expect_response("**/api/connected/ready"):
                    late[0].fulfill(json=before)
                page.wait_for_timeout(300)

            if moment == "he is choosing the folder":
                answer()
            page.evaluate("f => window.chosen(f)", str(tmp_path / "bakery far away"))
            expect(bread).to_contain_text("Проект открыт, но эти его папки не нашлись")
            if moment == "the project is open":
                answer()
            expect(bread).to_have_attribute("data-state", "connected")
            expect(bread.get_by_role("button", name="Перейти")).to_be_visible()
        browser.close()


@pytest.mark.parametrize("moment", ["he is choosing the folder", "the project is being opened"])
def test_a_folder_that_cannot_be_read_anew_does_not_break_the_opening(tmp_path, moment):
    """While he opens a project the list is read anew and that fails. The project opens, and another folder can be shown after it."""
    shelf = _carried(tmp_path)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(tmp_path / "state") as studio, owner_page(browser, studio, tmp_path / "film", tmp_path / "companion", FILES) as (page, _):
            page.set_default_timeout(15_000)
            page.goto(studio[1])
            page.on("dialog", lambda d: d.accept())
            open_places(page)
            page.evaluate("f => { window.BBFolderPicker.pick = async () => f; }", str(shelf / "_buildbible"))
            block = page.locator(".pl-ready")
            block.get_by_role("button", name="Открыть готовый проект…").click()
            bread = block.locator("li", has_text="Сайт пекарни")
            expect(bread).to_have_attribute("data-state", "lost")

            read, opened = [], []   # the first of each waits
            page.route("**/api/connected/ready", lambda route: route.continue_() if read else read.append(route))
            page.route("**/api/connected/open", lambda route: route.continue_() if opened else opened.append(route))
            open_places(page)
            page.evaluate("() => { window.BBFolderPicker.pick = () => new Promise(done => { window.chosen = done; }); }")
            bread.get_by_role("button", name="Указать папку…").click()
            page.wait_for_function("() => Boolean(window.chosen)")

            def lose():
                with page.expect_response("**/api/connected/ready"):
                    read[0].fulfill(status=404, json={"detail": "Папки нет"})
                page.wait_for_timeout(300)

            if moment == "he is choosing the folder":
                lose()
            with page.expect_request("**/api/connected/open"):
                page.evaluate("f => window.chosen(f)", str(tmp_path / "bakery far away"))
            if moment == "the project is being opened":
                lose()
            while not opened:   # it is sent, and comes to the route a moment later
                page.wait_for_timeout(20)
            opened[0].continue_()
            expect(bread).to_contain_text("Проект открыт, но эти его папки не нашлись")
            expect(bread.get_by_role("button", name="Перейти")).to_be_visible()

            page.evaluate("f => { window.BBFolderPicker.pick = async () => f; }", str(shelf))
            with page.expect_response("**/api/connected/ready") as again:
                block.get_by_role("button", name="Показать другую папку…").click()
            assert again.value.ok
            expect(block.locator("li", has_text="Маяк")).to_be_visible()
        browser.close()
