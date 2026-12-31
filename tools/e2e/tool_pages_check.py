"""Every page of a tool can be scrolled by hand: with the wheel and the keys, in every browser that is installed.

    python -m pytest tools/e2e/tool_pages_check.py -q -p no:cacheprovider

A page that takes the Studio's styles takes its «nothing scrolls» too, and scrolling from a script goes past that: only a
real wheel shows it (24.12.2026: three new screens could not be scrolled at all while their checks passed).
"""
from __future__ import annotations

import mimetypes
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright

from buildbible.server.tool_pages import SHARED_URL, WEB_DIR, page_bytes

EXTENSIONS = Path(__file__).resolve().parents[2] / "src/buildbible/extensions"
PAGES = {page.parts[-3]: page for page in sorted(EXTENSIONS.glob("*/ui/index.html"))}
STILL = {"motion_studio"}  # one screen high on purpose: its panels scroll inside


def _installed():
    with sync_playwright() as pw:
        return [name for name in ("chromium", "firefox") if Path(getattr(pw, name).executable_path).exists()]


@pytest.fixture(scope="module", params=_installed())
def browser(request):
    with sync_playwright() as pw:
        opened = getattr(pw, request.param).launch()
        yield opened
        opened.close()


def _answer(ui):
    def answer(route):
        path = urlsplit(route.request.url).path
        file = ui / "index.html" if path == "/tool/" else ui / path.removeprefix("/tool/") if path.startswith("/tool/") \
            else WEB_DIR / path.removeprefix(SHARED_URL) if path.startswith(SHARED_URL) else None
        if file is None or not file.is_file():
            route.fulfill(status=404, json={"detail": "none"})
        else:
            route.fulfill(content_type="text/javascript" if file.suffix in (".mjs", ".js") else mimetypes.guess_type(file.name)[0], body=page_bytes(file))
    return answer


@pytest.mark.parametrize("tool", sorted(PAGES.keys() - STILL))
@pytest.mark.parametrize("width", [1440, 400])
def test_the_wheel_and_the_keys_scroll_the_page(browser, tool, width):
    page = browser.new_page(viewport={"width": width, "height": 700})
    try:
        page.route("**/*", _answer(PAGES[tool].parent))
        page.goto("http://studio.test/tool/")
        page.evaluate("""() => { const long = document.createElement('div'); long.style.cssText = 'height: 3000px; flex: none'; document.body.prepend(long); }""")
        page.mouse.move(width / 2, 300)
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(500)
        wheeled = page.evaluate("scrollY")
        assert wheeled > 300, "the wheel does nothing"
        page.keyboard.press("End")
        page.wait_for_timeout(500)
        assert page.evaluate("scrollY") > wheeled, "the keys do nothing"
    finally:
        page.close()


def test_pages_that_hold_still_are_named_on_purpose():
    assert STILL <= PAGES.keys()
