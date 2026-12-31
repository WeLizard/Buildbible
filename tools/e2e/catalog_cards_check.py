"""The cards of ready tools are whole in a window of any width: no button lies over the edge of its card and no words are cut off.

    python -m pytest tools/e2e/catalog_cards_check.py -q -p no:cacheprovider

A grid makes its cards narrow and wide in turn while the window grows, so a few chosen widths are not enough (31.12.2026: between
them the second button hung over the edge of every card).
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect, sync_playwright

from studio_stand import owner_page, running, stuck_out

CUT = """() => [...document.querySelectorAll('.cat-ready, .cat-kind, .cat-card-acts button')].filter(n => n.scrollWidth > n.clientWidth + 1)
  .map(n => `«${n.textContent.trim()}» ${n.clientWidth} of ${n.scrollWidth}`)"""
WIDTHS = [*range(1600, 400, -50), 400, 360]

pytestmark = pytest.mark.timeout(300)


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    here = tmp_path_factory.mktemp("cards")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(here / "state") as studio, owner_page(browser, studio, here / "film", here / "companion", {"README.md": b"# Try\n"}) as (page, _):
            page.goto(f"{studio[1]}/?view=catalog")
            expect(page.locator("#view-catalog .cat-card").first).to_be_visible(timeout=20_000)
            yield page
        browser.close()


def flaws(page) -> dict:
    found = {}
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(80)
        spoiled = stuck_out(page) + page.evaluate(CUT)
        if spoiled:
            found[width] = (len(spoiled), spoiled[:3])
    return found


def test_the_cards_are_whole_at_every_width(catalog):
    assert flaws(catalog) == {}


def test_the_cards_are_whole_beside_an_open_one_and_after_a_decision(catalog):
    catalog.set_viewport_size({"width": 1600, "height": 900})
    first = catalog.locator(".cat-card").first
    first.get_by_role("button", name="Хочу подключить").click()
    expect(first).to_contain_text("Изменить")
    catalog.locator(".cat-card-open").nth(2).click()
    expect(catalog.locator(".cat-detail").first).to_be_visible()
    assert flaws(catalog) == {}
