"""«Эффекты» (V-227, V-228) in real Chromium: a storyboard becomes effects, a sheet of pictures becomes a cloud of particles, the nodes take
the whole workshop, the scene and the panel are placed as the person likes, and the own effects are seen by their pictures.

    python -m pytest tools/e2e/effects_particles_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter
from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))

from effects_check import Stand, browser, stand  # noqa: E402,F401  (the same stand and the same browser)
from studio_stand import SIZES, edge_flaws  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder for pictures of the screen; nothing is written without it


def _file(name, image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    return {"name": name, "mimeType": "image/png", "buffer": out.getvalue()}


def storyboard(rows=2, columns=8, side=120, gap=8):
    """A picture as people keep them for reference: rows of frames in thin borders, a fire that grows and a blue ring that spreads."""
    page = Image.new("RGB", (gap + columns * (side + gap), gap + rows * (side + gap)), (34, 38, 46))
    for r in range(rows):
        for c in range(columns):
            cell, far = Image.new("RGB", (side, side), (6, 8, 14)), 8 + c * 5
            pen, mid = ImageDraw.Draw(cell), side // 2
            if r == 0:
                pen.ellipse([mid - far, mid - far, mid + far, mid + far], fill=(255, 150, 40))
            else:
                pen.ellipse([mid - far, mid - far, mid + far, mid + far], outline=(90, 190, 255), width=6)
            page.paste(cell.filter(ImageFilter.GaussianBlur(3)), (gap + c * (side + gap), gap + r * (side + gap)))
    return page


def leaves(columns=4, rows=2, side=64):
    """A clean sheet: one drawing of a kind in every cell, each of its own colour."""
    sheet = Image.new("RGBA", (columns * side, rows * side), (0, 0, 0, 0))
    for i in range(columns * rows):
        x, y = i % columns * side, i // columns * side
        far, colour = 14 + i * 5 % 13, [(214, 60, 50), (70, 190, 90), (240, 210, 70), (90, 110, 220)][i * 3 % 4]   # neighbours are nothing like each other
        pen, box = ImageDraw.Draw(sheet), [x + far, y + 30 - far // 2, x + side - far, y + side - 8]
        (pen.ellipse if i % 2 else pen.rectangle)(box, fill=(*colour, 255))
    return sheet


def test_a_storyboard_becomes_effects(stand):
    page, frame = stand.page, stand.frame
    stand.button("Из раскадровки").first.click()
    with page.expect_file_chooser() as chosen:
        stand.button("Выбрать картинку").click()
    chosen.value.set_files([_file("огонь и кольцо.png", storyboard())])
    rows = frame.get_by_role("list", name="Ряды").locator("> li")
    expect(rows).to_have_count(2)
    frame.get_by_role("textbox", name="Название ряда 1", exact=True).fill("Огненный шар")
    frame.get_by_role("textbox", name="Название ряда 2", exact=True).fill("Синее кольцо")
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(150)
        assert not edge_flaws(page), width
        box = frame.locator("dialog.ef-story").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, (width, box)
    page.set_viewport_size({"width": 1600, "height": 950})
    # More frames than one effect holds: told at once, and nothing is put into the library.
    what, across, down = frame.get_by_label("Что на листе"), frame.get_by_label("Кадров в ряду"), frame.get_by_label("Рядов", exact=True)
    what.select_option(value="whole")
    for box, number in ((across, "20"), (down, "16")):
        box.fill(number)
        box.press("Tab")
    expect(frame.locator(".ef-story-said")).to_contain_text("320 кадров, а в одном эффекте помещается 256")
    expect(stand.button("Сделать эффект")).to_be_disabled()
    with page.expect_file_chooser() as chosen:
        stand.button("Другая картинка").click()
    chosen.value.set_files([_file("огонь и кольцо.png", storyboard())])
    expect(rows).to_have_count(2)
    frame.get_by_role("textbox", name="Название ряда 1", exact=True).fill("Огненный шар")
    frame.get_by_role("textbox", name="Название ряда 2", exact=True).fill("Синее кольцо")
    stand.button("Сделать эффекты").click()
    expect(frame.locator("dialog.ef-story")).to_have_count(0, timeout=40000)   # the first file put in makes a new Studio read all it has
    kept = stand.kept()["own"]
    assert sorted(one["title"] for one in kept.values()) == ["Огненный шар", "Синее кольцо"]
    fire = next(stand.effect(i, 1) for i, one in kept.items() if one["title"] == "Огненный шар")
    sheet = next(one for one in fire["layers"] if one["asset"])
    assert (stand.companion / "effects/pictures").exists() or sheet["asset"].startswith("bb/"), sheet["asset"]
    assert any(one["renderMode"] == "burst3d" and not one["asset"] for one in fire["layers"]), "living particles lie over the frames"
    # Both stand among the own ones beside the file of the project, and each is seen by its picture.
    frame.get_by_role("tab", name="Мои").click()
    pictures = frame.locator("canvas.ef-thumb:visible")
    expect(pictures).to_have_count(3)
    page.wait_for_function("""() => { const f = [...document.querySelectorAll('iframe')].map(i => i.contentDocument).find(d => d?.querySelector('canvas.ef-thumb')); return [...f.querySelectorAll('canvas.ef-thumb')].filter(c => c.checkVisibility()).every(c => {
      if (!c.width) return false; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; const seen = new Set(); for (let i = 0; i < d.length; i += 64) seen.add(d[i] + ',' + d[i + 1] + ',' + d[i + 2]); return seen.size > 6; }); }""", timeout=20000)


def cartoon():
    """Six wide drawings of one puff on nothing: three in a row, two rows."""
    sheet = Image.new("RGBA", (3 * 240, 2 * 120), (0, 0, 0, 0))
    pen = ImageDraw.Draw(sheet)
    for i in range(6):
        x, y, wide = (i % 3) * 240 + 120, (i // 3) * 120 + 60, 20 + i * 15
        pen.ellipse((x - wide, y - 14 - i * 4, x + wide, y + 14 + i * 4), fill=(246, 222, 170, 255), outline=(30, 20, 20, 255), width=5)
    return sheet


def test_a_ready_sheet_plays_drawing_after_drawing(stand):
    page, frame = stand.page, stand.frame
    stand.button("Из раскадровки").first.click()
    with page.expect_file_chooser() as chosen:
        stand.button("Выбрать картинку").click()
    chosen.value.set_files([_file("рывок.png", cartoon())])
    expect(frame.get_by_role("list", name="Ряды").locator("> li")).to_have_count(1)
    # The grid is found by itself, the background is not touched, and a cartoon needs no particles of its own.
    assert (frame.get_by_label("Кадров в ряду").input_value(), frame.get_by_label("Рядов").input_value()) == ("3", "2")
    assert frame.get_by_label("Что на листе").input_value() == "whole"
    assert frame.get_by_label("Как играет").input_value() == "drawn"
    expect(frame.get_by_label("Плотность тел")).to_be_hidden()
    stand.button("Сделать эффект").click()
    expect(frame.locator("dialog.ef-story")).to_have_count(0, timeout=40000)
    (key, kept), = stand.kept()["own"].items()
    made = stand.effect(key, 1)
    layer, = made["layers"]
    sheet = next(node for node in layer["flow"]["nodes"] if node["type"] == "sheet")["params"]
    assert kept["title"] == "рывок" and (sheet["count"], sheet["smooth"]) == (6, 0), sheet
    assert "light" not in made["stage"] and made["duration"] == 0.5
    # A wide drawing stays wide: twice as long as it is high on the stage as well.
    assert layer["particleSize"] == 1.5 and layer["aspectMode"] == "native"


def test_a_sheet_of_pictures_becomes_a_cloud(stand):
    frame = stand.frame
    stand.begin()
    frame.get_by_role("tab", name="Спрайты").click()
    with stand.page.expect_file_chooser() as chosen:
        stand.button("Добавить").click()
    chosen.value.set_files([_file("листья 4x2.png", leaves())])
    frame.locator(".ef-pic").filter(has_text="листья 4x2").click()
    expect(stand.layers.first).to_contain_text("листья")
    stand.save(1)
    layer = next(one for one in stand.effect("knock", 1)["layers"] if "bb/" in one["asset"])
    sheet = next(node for node in layer["flow"]["nodes"] if node["type"] == "sheet")["params"]
    assert layer["renderMode"] == "burst3d" and (sheet["columns"], sheet["rows"], sheet["take"]) == (4, 2, "own"), sheet
    assert layer["particleCount"] > 4


def test_matters_are_mixed_into_the_effect_itself(stand):
    """V-230: lightning and the rest change what is there, one at a time and together, and go without a trace."""
    page, frame = stand.page, stand.frame
    stand.begin()
    before = stand.layers.count()
    stand.button("Примеси").click()
    storm, ice = (frame.get_by_role("region", name="Примеси").get_by_role("button", name=name) for name in ("Молния", "Лёд"))
    storm.click()
    expect(storm).to_have_attribute("aria-pressed", "true")
    expect(frame.locator(".ef-mix-said")).to_have_text("Подмешано: молния")
    with_one = stand.layers.count()
    assert with_one > before
    ice.click()
    expect(frame.locator(".ef-mix-said")).to_have_text("Подмешано: лёд, молния")
    strength = frame.get_by_role("slider", name="Сила: Лёд")
    strength.fill("0.5")
    strength.dispatch_event("change")
    stand.save(1)
    kept = stand.effect("knock", 1)
    assert kept["mixture"]["matters"] == {"storm": 0.8, "ice": 0.5}, kept["mixture"]
    dyes = [node for one in kept["layers"] if not one["id"].startswith("mix-") for node in one.get("flow", {}).get("nodes", []) if node["type"] == "tinge"]
    assert dyes or kept["mixture"]["tints"], "the layers of the effect itself take other colours"
    inner = next(f for f in page.frames if "/effects/" in f.url)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(200)
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/matters-{width}.png")
        assert inner.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0 and not edge_flaws(page), width
    page.set_viewport_size({"width": 1600, "height": 950})
    stand.button("Убрать все").click()
    expect(storm).to_have_attribute("aria-pressed", "false")
    expect(stand.layers).to_have_count(before)
    page.keyboard.press("Control+z")
    expect(storm).to_have_attribute("aria-pressed", "true")


def test_nodes_are_put_together_by_hand(stand):
    """V-246: the nodes take almost the whole workshop, each is added from the list with pictures, and its card shows what has come of it."""
    page, frame = stand.page, stand.frame
    stand.begin()
    stand.button("Ноды").click()
    board, stage, cards = frame.locator(".ef-flow-board"), stand.stage, frame.locator(".ef-flow-card")
    expect(board).to_be_visible()
    wide, seen = board.bounding_box(), stage.bounding_box()
    assert wide["width"] > seen["width"] * 1.8 and seen["x"] >= wide["x"] + wide["width"], (wide, seen)
    frame.get_by_role("button", name="Друг под другом:").click()
    stand.reload()
    stand.button("Ноды").click()
    expect(frame.get_by_role("button", name="Друг под другом:")).to_have_attribute("aria-pressed", "true")
    frame.get_by_role("button", name="На весь размер").click()
    # An empty layer of particles, and nodes for it: by a press and by the hand.
    stand.button("Слой частиц").first.click()
    stand.dialog.get_by_role("button", name="Частицы", exact=True).click()
    expect(stand.layers).to_have_count(3)
    page.wait_for_timeout(300)   # the board is drawn a frame later
    before = cards.count()
    nodes = frame.get_by_role("tabpanel", name="Ноды")
    nodes.get_by_role("button", name=re.compile("^Форма выпуска")).click()
    expect(cards).to_have_count(before + 1)
    box = board.bounding_box()
    nodes.get_by_role("button", name=re.compile("^Ветер")).drag_to(board, target_position={"x": box["width"] * .85, "y": box["height"] * .7})
    expect(cards).to_have_count(before + 2)
    put = frame.locator('.ef-flow-card[data-name="Ветер"]').bounding_box()
    assert put["y"] > box["y"] + box["height"] * .5, "it stands where it was let go"
    expect(frame.locator(".ef-zone")).to_have_count(2)
    page.wait_for_function("""() => { const f = [...document.querySelectorAll('iframe')].map(i => i.contentDocument).find(d => d?.querySelector('.ef-flow-seen')); return [...f.querySelectorAll('.ef-flow-seen')].every(c => {
      if (!c.width) return false; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; const seen = new Set(); for (let i = 0; i < d.length; i += 16) seen.add(d[i] + ',' + d[i + 1] + ',' + d[i + 2]); return seen.size > 6; }); }""", timeout=60000)
    inner = next(f for f in page.frames if "/effects/" in f.url)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(200)
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/nodes-{width}.png")
        assert inner.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0 and not edge_flaws(page), width


def test_the_scene_and_the_panel_stand_as_asked(stand):
    page, frame = stand.page, stand.frame
    stand.begin()
    line = frame.locator(".ef-lower")
    frame.get_by_role("button", name="Рядом:").click()
    page.wait_for_timeout(200)
    scene, panel = stand.stage.bounding_box(), line.bounding_box()
    assert panel["x"] >= scene["x"] + scene["width"] - 2, (scene, panel)
    frame.get_by_role("button", name="Друг под другом:").click()
    page.wait_for_timeout(200)
    scene, panel = stand.stage.bounding_box(), line.bounding_box()
    assert panel["y"] >= scene["y"] + scene["height"] - 2, (scene, panel)
    frame.get_by_role("button", name="Рядом:").click()
    stand.reload()
    page.wait_for_timeout(300)
    scene, panel = stand.stage.bounding_box(), line.bounding_box()
    assert panel["x"] >= scene["x"] + scene["width"] - 2, "the way is remembered"
    inner = next(f for f in page.frames if "/effects/" in f.url)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(200)
        assert inner.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0 and not edge_flaws(page), width


def test_the_tool_opens_in_a_window_of_its_own(stand):
    page = stand.page
    with page.context.expect_page() as opened:
        page.get_by_role("link", name="В отдельном окне").or_(page.get_by_role("button", name="В отдельном окне")).first.click()
    alone = opened.value
    try:
        alone.wait_for_load_state()
        expect(alone.locator(".ef-stage")).to_be_visible(timeout=15000)
        # Asked for again it is brought forward as it is, not read anew.
        alone.evaluate("() => { window.stays = true; }")
        page.get_by_role("button", name="В отдельном окне").first.click()
        page.wait_for_timeout(500)
        assert alone.evaluate("() => window.stays === true") and len(page.context.pages) == 2
    finally:
        alone.close()
