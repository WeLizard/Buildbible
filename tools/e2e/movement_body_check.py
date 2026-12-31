"""A movement is put on the body of its character (V-205), in real Chromium over a real Studio with a throwaway project: the model lies in the
project more than once, as it does in a game with an engine, and the owner has not been to the stand of rigs before.

    python -m pytest tools/e2e/movement_body_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest
from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import character_model  # noqa: E402
from movement_home_check import _at_every_width, _bench, _shot  # noqa: E402
from review_bin_check import Board, browser, film  # noqa: E402,F401 - the browser and a film it has recorded itself
from studio_nav import open_project  # noqa: E402
from studio_stand import owner_page, running  # noqa: E402

from buildbible.extensions.motion_studio.glb_utils import join_glb, split_glb  # noqa: E402

BODY, OTHER, CLIP = "art/heroes/scout/models/scout.glb", "art/heroes/guard/models/guard.glb", "rig/scout/a01_nod_v01.glb"
MAP = {"stages": ["Проба", "Риг"], "tracks": [{"prefix": "a", "title": "Разведчик", "folders": [["shots/scout"], ["rig/scout"]]},
                                              {"prefix": "b", "title": "Сторож", "folders": [["shots/guard"], ["rig/guard"]]}]}


def _bones_alone(body: bytes) -> bytes:
    """What a transfer of a movement leaves: the bones and their movement, no skin."""
    doc, binary = split_glb(body)
    for node in doc["nodes"]:
        node.pop("mesh", None), node.pop("skin", None)
    for part in ("meshes", "skins", "materials", "textures", "images"):
        doc.pop(part, None)
    return join_glb(doc, binary)


BROKEN = """() => [...document.querySelectorAll('.rb button')].filter(b => b.offsetParent).flatMap(b => {
  const walk = document.createTreeWalker(b, NodeFilter.SHOW_TEXT), cut = [];
  for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[\\p{L}\\p{N}]+/gu)) {
    const r = document.createRange(); r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
    if (new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1) cut.push(m[0]);
  }
  return cut;
})"""


def _no_word_is_broken(bench):
    """A name on a button is read whole: no word goes on in the next line."""
    assert bench.locator("body").evaluate(BROKEN) == []


@pytest.fixture
def board(browser, film, tmp_path):  # noqa: F811
    body = character_model.write(tmp_path / "body.glb", character_model.parts(.5), bones=True).read_bytes()
    copy = b"a copy in another format" * 40
    files = {"docs/review-board.json": json.dumps(MAP, ensure_ascii=False).encode(), BODY: body, OTHER: body, CLIP: _bones_alone(body),
             "art/heroes/scout/models/scout.fbx": copy, "Game/Assets/Characters/scout.fbx": copy, "effects/references/scout.glb": body,
             **{f"{name}.webm": film + bytes(i) for i, name in enumerate(("shots/scout/a01_nod_v01", "rig/scout/a01_nod_v01", "shots/guard/b01_wait_v01"))}}
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", tmp_path / "companion", files) as (page, project):
        open_project(page, project)
        yield Board(studio[1], page, tmp_path / "product", tmp_path / "companion", project)


def test_a_movement_opens_on_the_body_of_its_character(board):
    page, read = board.page, []
    page.on("request", lambda r: read.append(unquote(r.url)))
    bench = _bench(board, f"product:{CLIP}")
    expect(bench.locator(".bn-head-box")).to_contain_text("a01", timeout=30000)
    page.wait_for_function("name => performance.getEntriesByType && [...document.querySelector('.tv-shop-frame').contentWindow.performance.getEntriesByType('resource')].some(e => decodeURIComponent(e.name).includes(name))",
                           arg=CLIP, timeout=60000)
    _shot(page, "body")
    assert any(BODY in url for url in read), "the movement stands as bare bones: the model of its character was not asked for"
    assert not any(name in url for url in read for name in ("references/scout.glb", "scout.fbx", OTHER)), "another file was taken for him"
    expect(bench.locator("body")).not_to_contain_text("Не нашла модель персонажа")

    bench.get_by_role("button", name="Риггинг", exact=True).click()      # the stand takes him from the movement, nobody is chosen again
    expect(bench.locator(".rb-left")).to_contain_text("21 кость", timeout=30000)
    expect(bench.locator(".rb-left summary").first).to_have_text("Разведчик")
    _no_word_is_broken(bench)
    _shot(page, "body-stand")


def test_a_hero_is_seen_on_the_stand_after_a_video(board):
    """A video covers the scene: the stand that is opened from it has the scene back."""
    page = board.page
    bench = _bench(board, "product:shots/scout/a01_nod_v01.webm")
    expect(bench.locator(".bench.is-watch")).to_be_attached(timeout=30000)
    bench.get_by_role("button", name="Риггинг", exact=True).click()
    hero = bench.locator(".rb-cast").first.get_by_role("button", name="Сторож")
    expect(hero).to_be_enabled(timeout=30000)
    hero.click()
    expect(bench.locator(".rb-left")).to_contain_text("21 кость", timeout=30000)
    expect(bench.locator(".bn-canvas canvas").first).to_be_visible()
    page.wait_for_timeout(1500)      # the figure is drawn by the next frames
    _shot(page, "body-after-video")
    bench.get_by_role("button", name=re.compile("^Видео")).first.click()
    expect(bench.locator(".bench.is-watch")).to_be_attached()      # and the video is there again


def test_a_search_cut_short_is_said_above_the_bench(board):
    """A busy computer answers with a part of the files: the screen says so until they are read whole."""
    page, cut = board.page, []

    def part(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), **({"files": [], "truncated": True, "stopped": True} if cut else {})})

    page.route("**/find?*", part)
    bench = _bench(board, "product:shots/scout/a01_nod_v01.webm")
    stage = lambda name: bench.get_by_role("button", name=re.compile(rf"^{name}")).first.click()  # noqa: E731
    said, stand = bench.locator(".ms-banner"), bench.locator(".rb-cast").first
    expect(said).to_be_hidden()
    stage("Риггинг")
    for name in ("Разведчик", "Сторож"):
        expect(stand.get_by_role("button", name=name)).to_be_enabled(timeout=30000)      # a body with bones, not "Без рига"
    _no_word_is_broken(bench)

    def reread():
        stage("Видео")
        page.wait_for_timeout(300)
        bench.locator(".bn-word").first.click()
        bench.get_by_role("button", name="Перечитать файлы проекта").click()
        bench.locator("body").dispatch_event("pointerdown")      # a press beside the menu closes it

    cut.append(True)
    reread()
    expect(said).to_contain_text("прочитана не до конца: компьютер занят", timeout=15000)
    expect(said).to_contain_text("перечитай файлы проекта")
    _at_every_width(page, bench, "body-cut")
    stage("Риггинг")
    expect(stand.get_by_role("button", name="Разведчик")).to_be_visible(timeout=15000)      # nobody has left the stand
    expect(stand.get_by_role("button", name="Сторож")).to_be_visible()
    _at_every_width(page, bench, "body-cast")
    cut.clear()
    reread()
    expect(said).to_be_hidden(timeout=15000)
    page.unroute_all(behavior="ignoreErrors")
