"""Every recording lives on one screen (V-203), in real Chromium over a real Studio with a throwaway project: a movement is not on
the review board, the board leads to it, and there all of it is judged, put into the bin while it plays and taken back.

    python -m pytest tools/e2e/movement_home_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from review_bin_check import Board, _png, browser, film  # noqa: F401 - the browser and a film it has recorded itself
from studio_nav import open_project
from studio_stand import SIZES, owner_page, running

SHOTS = Path(os.environ["BUILDBIBLE_SHOTS"]) if os.environ.get("BUILDBIBLE_SHOTS") else None
MAP = {"stages": ["Проба", "Риг"], "tracks": [{"prefix": "a", "title": "Герой", "folders": [["shots"], ["rig"]]}, {"prefix": "b", "title": "Другой", "folders": [["other"], ["other/rig"]]}]}
MOVES = ("shots/a01_walk_v01", "shots/a01_walk_v02", "rig/a01_walk_v01", "shots/a02_run", "other/a01_side")  # the last one is a material of a01: it lies in the folder of another


@pytest.fixture
def board(browser, film, tmp_path):  # noqa: F811
    files = {"AGENTS.md": b"Rules.\n", "docs/review-board.json": json.dumps(MAP, ensure_ascii=False).encode(),
             **{f"{name}.webm": film + bytes(i) for i, name in enumerate(MOVES) if i > 2}, "props/lamp.webm": film + bytes(9), "pictures/tree.png": _png(30)}
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", tmp_path / "companion", files) as (page, project):
        made = Board(studio[1], page, tmp_path / "product", tmp_path / "companion", project)
        for i, name in enumerate(MOVES):
            path = tmp_path / "product" / f"{name}.webm"
            if i < 3:  # an attempt is judged before the next one is made: the Studio refuses to judge an attempt that is not the newest
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(film + bytes(i))
            os.utime(path, (1_700_000_000 + i * 100,) * 2)
            if i > 2:  # only a01 has gone its whole way: only then an earlier attempt may leave
                continue
            made.act("save_verdict", item_key=f"product:{name}.webm", root="product", path=f"{name}.webm", kind="video", verdict="like", comment="")
        open_project(page, project)
        yield made


def _shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=SHOTS / f"{name}.png")


def _fits(frame):
    return frame.locator("body").evaluate("b => b.ownerDocument.documentElement.scrollWidth <= b.ownerDocument.defaultView.innerWidth + 1")


def _at_every_width(page, frame, name):
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        assert _fits(frame), f"{name} goes over the edge at {width}"
        _shot(page, f"{name}-{width}")
    page.set_viewport_size({"width": 1440, "height": 900})


def _plays(page, name):
    """The video on the scene is the one whose file is called so, and it can be watched."""
    page.wait_for_function("name => [...document.querySelector('.tv-shop-frame').contentDocument.querySelectorAll('.bn-video video')].some(v => decodeURIComponent(v.src).includes(name) && v.readyState >= 2)", arg=name)


def test_a_movement_is_judged_on_its_own_screen_and_the_board_leads_there(board):
    page, frame = board.page, board.frame
    board.open()
    moved = frame.locator(".rb-moved")
    expect(board.cards).to_have_count(1)
    expect(board.card("product:props/lamp.webm")).to_be_visible()
    expect(moved).to_contain_text("Записи движений лежат в «Анимации персонажа»: 2 движения.")
    _at_every_width(page, frame, "board")
    board.kind("Фото")
    expect(board.card("product:pictures/tree.png")).to_be_visible()
    expect(moved).to_be_hidden()
    board.kind("Видео")

    frame.get_by_role("searchbox").first.fill("a01")
    expect(moved).to_contain_text("a01: записи движения лежат в «Анимации персонажа».")
    expect(board.cards).to_have_count(0)
    _shot(page, "board-search")
    moved.get_by_role("button", name="Открыть a01").click()

    bench = page.frame_locator(".tv-shop-frame")
    expect(bench.locator(".bn-head-box")).to_contain_text("a01", timeout=30000)
    _plays(page, "a01_walk_v")
    bench.get_by_role("button", name=re.compile("^a01, Видео")).click()
    tries = bench.get_by_role("group", name="Попытки")
    expect(tries.locator("button")).to_have_count(2)
    expect(tries.locator('button[aria-pressed="true"]')).to_have_text("2")
    tries.locator("button").first.click()
    _plays(page, "a01_walk_v01")

    # into the bin while it plays: Windows does not let go of a file that is being read
    before = board.files()
    bench.get_by_role("button", name="В корзину").click()
    sure = bench.get_by_role("dialog", name="Убрать попытку в корзину?")
    expect(sure).to_contain_text("product:shots/a01_walk_v01.webm", timeout=15000)
    _shot(page, "bench-sure")
    sure.get_by_role("button", name="Отмена").click()
    _plays(page, "a01_walk_v01")
    assert board.files() == before, "nothing goes away without his yes"
    bench.get_by_role("button", name="В корзину").click()
    sure.get_by_role("button", name="В корзину").click()
    gone = bench.locator(".bn-binned")
    expect(gone).to_contain_text("в корзине", timeout=15000)
    assert "shots/a01_walk_v01.webm" not in board.files() and "shots/a01_walk_v02.webm" in board.files()
    _plays(page, "a01_walk_v02")
    _at_every_width(page, bench, "bench")
    gone.get_by_role("button", name="Вернуть").click()
    expect(gone).to_have_count(0)
    expect(tries.locator('button[aria-pressed="true"]')).to_have_text("1", timeout=15000)
    assert board.files() == before


def _bench(board, key):
    page = board.page
    page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'motion-studio')")
    page.evaluate("([p, open]) => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'motion-studio'), { project: p, open })", [board.project, key])
    bench = page.frame_locator(".tv-shop-frame")
    expect(bench.locator(".bn-head-box")).to_be_visible(timeout=30000)
    return bench


def test_an_attempt_that_may_not_leave_says_why_in_its_place(board):
    page, bench = board.page, _bench(board, "product:shots/a02_run.webm")
    before = board.files()
    expect(bench.locator(".bn-head-box")).to_contain_text("a02")
    _plays(page, "a02_run")
    bench.get_by_role("button", name="В корзину").click()
    expect(bench.locator(".bn-saved")).to_contain_text("Не убралось: ", timeout=15000)
    expect(bench.locator(".bn-saved")).to_contain_text("Нет окончательной оценки этой версии")
    _plays(page, "a02_run")
    _shot(page, "bench-refused")
    assert board.files() == before


def test_a_material_of_a_movement_is_judged_beside_it(board):
    page, bench = board.page, _bench(board, "product:shots/a01_walk_v02.webm")
    bench.get_by_role("button", name="Видео движений").click()
    window = bench.get_by_role("dialog", name="Видео движений")
    window.get_by_role("button", name=re.compile("^Материалы")).click()
    expect(window.locator(".bn-video-key").first).to_have_text("product:other/a01_side.webm", timeout=15000)
    _at_every_width(page, bench, "bench-videos")
    window.get_by_role("button", name="Открыть и оценить").click()
    expect(window).to_have_count(0)
    _plays(page, "a01_side")
    aside, saved = bench.locator(".bn-aside"), bench.locator(".bn-saved")
    expect(aside).to_contain_text("Проверочный материал: a01_side.webm")
    # the words and the button right after them are one answer
    bench.get_by_role("textbox", name="Комментарий").fill("не тот герой")
    bench.get_by_role("button", name="Отклонить").click()
    expect(bench.get_by_role("button", name="Отклонить")).to_have_attribute("aria-pressed", "true", timeout=15000)
    expect(saved).to_have_text("Сохранено")
    [kept] = [v for v in board.act("list_movement_videos", limit=100)["videos"] if v["key"] == "product:other/a01_side.webm"]
    assert (kept["verdict"], kept["comment"]) == ("dislike", "не тот герой")
    _at_every_width(page, bench, "bench-material")
    aside.get_by_role("button", name="К попыткам").click()
    _plays(page, "a01_walk_v02")
    expect(aside).to_have_count(0)
