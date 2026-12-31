"""Nothing is spoiled by an edge on the screens of the Studio, in its windows and on the page of every tool of the menu, in a
wide and in a narrow window: the frame around the chosen button or field is whole, and no button lies over the line of its panel.

    python -m pytest tools/e2e/edges_check.py -q -p no:cacheprovider

The browser draws the frame outside of a control, and a box that scrolls cuts off what does not fit into it (31.12.2026: the
left side of a chosen field of the report was missing; the same day two buttons with long names lay over the edge of their
panel). The project here is nearly empty: what a tool shows with work in it is measured by the check of that tool, with the same
``edge_flaws``.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect, sync_playwright

from studio_stand import edge_flaws, owner_page, running

FILES = {"README.md": b"# Try\n", "TASKS.md": "# Задачи\n\n- [ ] T-1 Первая\n".encode(), "a.srt": b"1\n00:00:01,000 --> 00:00:03,000\nHi\n"}
WINDOWS = ("own-tools", "nav-report")
WIDTHS = [(1440, 900), (400, 850)]
SHOWN = """() => [...document.querySelectorAll('button, input, select, textarea, a[href], summary')].filter(n => n.checkVisibility()).length"""
ROWS = "[...document.querySelectorAll('#nav-daily .nav-tool')]"

pytestmark = pytest.mark.timeout(600)


@pytest.fixture(scope="module", params=WIDTHS, ids=lambda size: str(size[0]))
def stand(request, tmp_path_factory):
    here = tmp_path_factory.mktemp("frames")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(here / "state") as studio, owner_page(browser, studio, here / "film", here / "companion", FILES) as (page, project):
            page.set_default_timeout(15_000)
            page.set_viewport_size(dict(zip(("width", "height"), request.param)))
            yield page, f"{studio[1]}/?project={project}&tab=tools"
        browser.close()


def settle(page):
    """Waits until nothing more appears on the page of the open tool (or on the Studio itself, for a tool without one)."""
    before = -1
    for _ in range(20):
        frame = page.locator(".tv-shop-frame:visible")
        place = (frame.first.element_handle().content_frame() if frame.count() else None) or page
        now = place.evaluate(SHOWN) if place.evaluate("document.readyState") == "complete" else -1
        if now > 0 and now == before:
            break
        before = now
        page.wait_for_timeout(600)


def test_the_screens_and_the_windows_of_the_studio(stand):
    page, tools = stand
    cut = {}
    views = page.evaluate("() => [...new Set([...document.querySelectorAll('[data-view]')].map(n => n.dataset.view))]")
    assert len(views) > 8, views
    for view in views:
        page.evaluate("v => document.querySelector(`[data-view=\"${v}\"]`).click()", view)
        page.wait_for_timeout(600)
        cut[view] = edge_flaws(page)
    page.goto(tools)
    page.locator('[data-act="own-tools"]').wait_for(state="attached")
    for window in WINDOWS:
        page.locator(f'[data-act="{window}"], #{window}').first.evaluate("n => n.click()")
        expect(page.locator("dialog[open]"), window).to_be_visible(timeout=15_000)
        page.wait_for_timeout(500)
        cut[window] = edge_flaws(page)
        page.keyboard.press("Escape")
        page.locator("dialog[open]").wait_for(state="detached")
    assert not {place: found for place, found in cut.items() if found}


def test_the_page_of_every_tool(stand):
    page, tools = stand
    page.goto(tools)
    page.wait_for_function(f"() => {ROWS}.length > 8")   # the menu comes in parts
    page.wait_for_load_state("networkidle")
    names = page.evaluate(f"() => {ROWS}.map(n => n.textContent.trim())")
    cut = {}
    for name in names:
        page.evaluate(f"name => {ROWS}.find(n => n.textContent.trim() === name).click()", name)
        page.wait_for_timeout(600)
        settle(page)
        cut[name] = edge_flaws(page)
    assert not {place: found for place, found in cut.items() if found}
