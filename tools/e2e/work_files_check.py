"""«Рабочие файлы» (V-205) in real Chromium over a real Studio with a throwaway project: a copy whose file in the project has changed says so,
and one press makes the new content the next version of the same copy.

    python -m pytest tools/e2e/work_files_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from buildbible.onboarding import jobs  # noqa: E402
from review_bin_check import Board, browser, film  # noqa: E402, F401 - the browser and a film it has recorded itself
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402
from synthetic_media import brick_png  # noqa: E402

WAIT = 30_000  # the files of the project are read when the page opens, and a busy computer takes its time
SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
RED, BLUE = brick_png(), brick_png(tint=(60, 92, 190))
MAN = Path(__file__).resolve().parents[2] / "src/buildbible/extensions/motion_studio/ui/figures/man.glb"
MAP = {"stages": ["Проба", "Риг"], "tracks": [{"prefix": "a", "title": "Герой", "folders": [["shots"], ["rig"]]}]}


@pytest.fixture
def stand(browser, tmp_path):  # noqa: F811
    product, companion = tmp_path / "product", tmp_path / "companion"
    files = {"TASKS.md": "- [ ] **T1 Перекрасить стену.**\n".encode(), "art/wall.png": RED, "art/wall-mask.png": RED, "art/roof.png": RED}
    with running(tmp_path / "state") as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        for name in ("wall-picture", "wall-mask", "roof"):
            jobs.import_asset(companion, "agent:painter", name, "product", f"art/{ {'wall-picture': 'wall'}.get(name, name) }.png")
        page.reload()
        yield page, project, product, companion


def test_a_copy_that_has_fallen_behind_is_renewed_with_one_press(stand):
    page, project, product, companion = stand
    old = jobs.asset_state(companion, "roof")["sha"]
    (product / "art/roof.png").write_bytes(BLUE + b"\0")
    open_project(page, project, "workbench")
    roof, wall = (page.locator(f'.wf-card[data-assets*="{name}"]') for name in ("roof", "wall-mask"))
    expect(roof.locator(".wf-old")).to_contain_text("В проекте файл новее", timeout=WAIT)
    expect(wall.locator(".wf-old")).to_have_count(0)
    before = roof.locator("img").get_attribute("src")
    roof.get_by_role("button", name="Обновить", exact=True).click()
    expect(roof.locator(".wf-old")).to_have_count(0)
    assert roof.locator("img").get_attribute("src") != before
    assert [a["asset"] for a in jobs.list_assets(companion)] == ["roof", "wall-mask", "wall-picture"]
    now = jobs.asset_state(companion, "roof")
    assert (companion / now["file"]).read_bytes() == BLUE + b"\0" and now["log"][-1]["by"] == "owner"
    # what was before is one press away, and then nobody nags about the newer file any more
    roof.locator("summary", has_text="Прежняя версия").click()
    roof.get_by_role("button", name="Вернуть", exact=True).click()
    expect(roof.locator("img")).to_have_attribute("src", before)
    assert jobs.asset_state(companion, "roof")["sha"] == old
    expect(roof.locator(".wf-old")).to_have_count(0)


def test_several_files_of_one_work_are_renewed_one_by_one_and_fit_every_window(stand):
    page, project, product, companion = stand
    for name in ("wall", "wall-mask"):
        (product / f"art/{name}.png").write_bytes(BLUE + b"\0")
    open_project(page, project, "workbench")
    wall = page.locator('.wf-card[data-assets*="wall-mask"]')
    buttons = wall.locator(".wf-old button")
    expect(buttons).to_have_count(2, timeout=WAIT)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(200)
        assert not edge_flaws(page), f"{width}: {edge_flaws(page)}"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/work_files_{width}.png")
    page.set_viewport_size({"width": 1440, "height": 900})
    buttons.filter(has_text="mask").click()
    expect(buttons).to_have_count(1)
    expect(buttons).to_have_text("Обновить")
    assert jobs.asset_state(companion, "wall-mask")["generation"] == 2 and jobs.asset_state(companion, "wall-picture")["generation"] == 1


def test_all_that_has_fallen_behind_is_renewed_at_once(stand):
    page, project, product, companion = stand
    for name in ("wall", "wall-mask", "roof"):
        (product / f"art/{name}.png").write_bytes(BLUE + b"\0")
    open_project(page, project, "workbench")
    line = page.locator("[data-old]")
    expect(line).to_contain_text("В проекте новее: 3", timeout=WAIT)
    line.get_by_role("button", name="Обновить все").click()
    expect(line).to_have_count(0)
    expect(page.locator(".wf-old")).to_have_count(0)
    assert [a["generation"] for a in jobs.list_assets(companion)] == [2, 2, 2]
    expect(page.locator(".toast.bad, .cx-toast.bad")).to_have_count(0)


@pytest.mark.parametrize("fixed", [False, True])
def test_a_movement_goes_on_with_its_model_and_tells_when_an_old_one_is_fixed_for_it(browser, film, tmp_path, fixed):  # noqa: F811
    files = {"AGENTS.md": b"Rules.\n", "docs/review-board.json": json.dumps(MAP, ensure_ascii=False).encode(), "shots/a01_walk_v01.webm": film, "models/fox.glb": MAN.read_bytes()}
    product, companion = tmp_path / "product", tmp_path / "companion"
    with running(tmp_path / "state") as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        board = Board(studio[1], page, product, companion, project)
        first = jobs.import_asset(companion, "owner", "fox", "product", "models/fox.glb")
        given = {"track": "a", "character": f"companion:{first['file']}", "kind": "human", "auto": True, "previous_character": ""}
        board.act("set_movement_way", **given, **({"character_sha256": first["sha"]} if fixed else {}))
        (product / "models/fox.glb").write_bytes(MAN.read_bytes() + bytes(4))
        page.goto(f"{studio[1]}/api/workbench/ui/motion-studio/index.html?project={project}")
        name = page.locator('.bn-move-name[title^="a01"]')
        expect(page.locator(".bn-head-box")).to_be_visible(timeout=WAIT)
        if not name.is_visible():
            page.get_by_role("button", name="Все", exact=True).click(timeout=WAIT)
        name.click(timeout=WAIT)
        way = page.locator("details.bn-box", has_text="Как делать")
        way.locator("summary").first.click(timeout=WAIT)
        chosen, take = way.get_by_label("Персонаж"), way.get_by_role("button", name="Взять новую")
        if fixed:
            expect(way.locator("summary").first).to_contain_text("есть модель новее", timeout=WAIT)
            assert chosen.input_value() == given["character"]
            expect(chosen.locator("option:checked")).to_have_text("fox.glb, рабочая копия «fox»")
            for width, height in SIZES:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(200)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
                if SHOTS:
                    page.screenshot(path=f"{SHOTS}/fixed_model_{width}.png")
            page.set_viewport_size({"width": 1440, "height": 900})
            take.click()
        expect(chosen).to_have_value("product:models/fox.glb", timeout=WAIT)
        expect(take).to_have_count(0)
        expect(way.locator("summary").first).not_to_contain_text("новее")
