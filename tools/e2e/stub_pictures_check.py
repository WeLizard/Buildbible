"""Pictures of future tools (V-197) in real Chromium over a real Studio: the list begins with what can be seen, a card opens on its picture and
says it is a mock-up, the sketch is one press away, the picture opens large and turns pages, and a lost picture gives its place to words.

    python -m pytest tools/e2e/stub_pictures_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from studio_stand import SIZES, owner_page, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the pages are also photographed at every size
CATALOG = json.loads((Path(__file__).resolve().parents[2] / "catalog" / "stubs.json").read_text(encoding="utf-8"))
DRAWN = [s for s in CATALOG["stubs"] if s.get("pictures")]
HINT = {"picture": "Кнопки на картинке не нажимаются", "sketch": "Это макет: кнопок на нём нет"}


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    home = tmp_path_factory.mktemp("stubs")
    (home / "product").mkdir()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(home) as studio, owner_page(browser, studio, home / "product", home / "companion", {"readme.md": b"# demo\n"}) as (page, _):
            page.wait_for_function("() => window.BBTools && window.BBStubs")
            yield page
        browser.close()


def _open(page, stub_id: str):
    page.evaluate("id => window.BBTools.openStub(id)", stub_id)
    expect(page.locator(f'.sb[data-stub="{stub_id}"]')).to_be_visible()


@contextmanager
def _catalog(page, change):
    """The Studio over another list: ``change`` is given a copy of the catalog."""
    other = json.loads(json.dumps(CATALOG))
    change({s["id"]: s for s in other["stubs"]})
    page.route("**/api/stubs*", lambda route: route.fulfill(json=other))
    try:
        page.evaluate("() => window.BBStubs.load(true)")
        yield
    finally:
        page.unroute("**/api/stubs*")
        page.evaluate("() => window.BBStubs.load(true)")


def _loaded(picture) -> bool:
    picture.scroll_into_view_if_needed()
    return picture.evaluate("async img => { await img.decode(); return img.naturalWidth > 0; }")


def test_the_list_begins_with_what_can_be_seen(page):
    page.evaluate("() => window.BBTools.openStubs('')")
    groups = page.locator(".sb-ov-group")
    expect(groups).to_have_count(len(CATALOG["groups"]))
    for i in range(groups.count()):
        marks = groups.nth(i).locator(".sb-thumb").evaluate_all("list => list.map(n => n.classList.contains('is-sketch'))")
        assert marks == sorted(marks) and not marks[0], f"group {i}: pictures stand before sketches"
        assert _loaded(groups.nth(i).locator(".sb-thumb img").first)


def test_a_card_opens_on_its_picture_and_keeps_the_sketch(page):
    stub = DRAWN[0]
    _open(page, stub["id"])
    sheet = page.locator(".sb")
    expect(sheet.locator(".sb-kind")).to_have_text("Макет" if stub["pictures"][0]["kind"] == "mockup" else "Снимок работающего")
    expect(sheet.locator(".sb-pic figcaption")).to_contain_text(stub["pictures"][0]["caption"])
    assert _loaded(sheet.locator(".sb-pic img"))
    expect(sheet.locator(".sb-grid")).to_have_count(0)
    expect(sheet.locator(".sb-hint")).to_contain_text(HINT["picture"])
    sketch, picture = (sheet.get_by_role("button", name=name, exact=True) for name in ("Схема", "Картинка"))
    sketch.click()
    expect(sheet.locator(".sb-grid")).to_be_visible()
    expect(sheet.locator(".sb-pic")).to_have_count(0)
    expect(sheet.locator(".sb-hint")).to_contain_text(HINT["sketch"])
    expect(sketch).to_be_focused()  # the keyboard stays on the button that was pressed
    picture.click()
    expect(sheet.locator(".sb-pic")).to_be_visible()
    expect(picture).to_be_focused()


def test_a_card_without_a_picture_is_the_sketch(page):
    with _catalog(page, lambda stubs: stubs[DRAWN[0]["id"]].pop("pictures")):
        _open(page, DRAWN[0]["id"])
        expect(page.locator(".sb .sb-grid")).to_be_visible()
        expect(page.locator(".sb .sb-views")).to_have_count(0)
        expect(page.locator(".sb .sb-hint")).to_contain_text(HINT["sketch"])


def test_the_picture_opens_large_and_gives_the_focus_back(page):
    _open(page, DRAWN[0]["id"])
    opener = page.locator(".sb-pic-open")
    opener.click()
    dialog = page.locator("dialog.sb-look")
    expect(dialog).to_be_visible()
    assert _loaded(dialog.locator("img"))
    size, window = dialog.locator("img").bounding_box(), page.viewport_size
    assert size["height"] <= window["height"] and size["width"] <= window["width"], "the whole picture is seen at once"
    expect(dialog.get_by_role("button", name="Дальше")).to_have_count(0)  # one picture: nothing to turn
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()


def test_the_large_picture_fits_a_low_window(page):
    longest = max(DRAWN, key=lambda s: len(s["pictures"][0]["caption"]) + len(s["pictures"][0].get("works", "")))
    page.set_viewport_size({"width": 1280, "height": 620})
    try:
        _open(page, longest["id"])
        page.locator(".sb-pic-open").click()
        dialog = page.locator("dialog.sb-look")
        assert _loaded(dialog.locator("img"))
        assert dialog.evaluate("n => n.scrollHeight <= n.clientHeight + 1"), "the picture and its words stand without a scroll"
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
    finally:
        page.set_viewport_size({"width": 1440, "height": 900})


def test_the_short_card_keeps_room_for_its_words(page):
    page.set_viewport_size({"width": 400, "height": 860})
    try:
        room = page.evaluate("""async id => {
            const data = await window.BBStubs.load(), stub = data.stubs.find(s => s.id === id), card = window.BBStubs.card(stub, () => {});
            document.body.append(card);
            const width = card.querySelector('p').getBoundingClientRect().width / card.getBoundingClientRect().width;
            card.remove();
            return width;
        }""", DRAWN[0]["id"])
        assert room > .8, "on a phone the picture stands over the words, not beside them"
    finally:
        page.set_viewport_size({"width": 1440, "height": 900})


def test_several_pictures_turn_and_a_lost_one_says_so(page):
    missing = {"file": "lost.webp", "kind": "screen", "caption": "Потерянная."}
    three = [*DRAWN[0]["pictures"][:1], *DRAWN[1]["pictures"][:1], missing]
    with _catalog(page, lambda stubs: stubs[DRAWN[0]["id"]].update(pictures=three)):
        _open(page, DRAWN[0]["id"])
        small = page.locator(".sb-pics-one")
        expect(small).to_have_count(3)
        small.nth(1).click()
        expect(page.locator(".sb-pic figcaption")).to_contain_text(DRAWN[1]["pictures"][0]["caption"])
        assert small.evaluate_all("list => list.map(n => n.getAttribute('aria-pressed'))") == ["false", "true", "false"]
        page.locator(".sb-pic-open").click()
        dialog = page.locator("dialog.sb-look")
        expect(dialog.get_by_role("status")).to_contain_text("2 из 3")
        page.keyboard.press("ArrowRight")
        expect(dialog.get_by_role("status")).to_contain_text("3 из 3")
        expect(dialog.locator(".sb-lost")).to_be_visible()
        expect(dialog.locator(".sb-kind")).to_have_text("Снимок работающего")
        page.keyboard.press("ArrowRight")
        expect(dialog.get_by_role("status")).to_contain_text("1 из 3")
        dialog.get_by_role("button", name="Закрыть").click()
        expect(dialog).to_have_count(0)
        small.nth(2).click()  # a lost one is told in words, there is nothing to open large
        expect(page.locator(".sb-pic .sb-lost")).to_be_visible()
        expect(page.locator(".sb-pic-open")).to_have_count(0)


@pytest.mark.parametrize("width,height", SIZES)
def test_nothing_sticks_out_at_any_width(page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    try:
        for name, show in (("list", "() => window.BBTools.openStubs('')"), ("card", f"() => window.BBTools.openStub({json.dumps(DRAWN[0]['id'])})")):
            page.evaluate(show)
            expect(page.locator(".sb-ov-row, .sb-pic").first).to_be_visible()
            out = page.evaluate("""() => [...document.querySelectorAll('.sb-ov *, .sb *')].filter(n => !n.closest('svg'))
                .filter(n => { const r = n.getBoundingClientRect(); return r.width && (r.right > innerWidth + 1 || r.left < -1); }).map(n => n.className || n.tagName)""")
            assert out == [], f"{name} at {width}"
            assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), f"{name} at {width}: the page scrolls sideways"
            if SHOTS:
                page.screenshot(path=str(Path(SHOTS) / f"stubs-{name}-{width}.png"))
    finally:
        page.set_viewport_size({"width": 1440, "height": 900})
