"""The full screen of the review board (V-180) in real Chromium over a real Studio: the owner decides, writes, chooses a stretch and points at
a place without leaving the film, and an agent gets the seconds, the place and the frames.

    python -m pytest tools/e2e/review_full_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import os
import re
import time
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from review_bin_check import Board, _accepted_replacement, _png, _wav
from small_film import film as filmed
from studio_nav import open_project
from studio_stand import SIZES, owner_page, running

WALK, RUN, JUMP = "product:take/walk.webm", "product:take/run.webm", "product:take/jump.webm"
FPS, LONG = 24, 6
IDLE = re.compile("is-idle")
# The ground turns from dark to light with the seconds, a square goes from the left to the right: a frame tells its own moment.
DRAW = """(g, i, w, h) => { const s = i / 24; g.fillStyle = `rgb(${40 + Math.floor(s) * 30}, 60, 90)`; g.fillRect(0, 0, w, h);
  g.fillStyle = '#ffd36b'; g.fillRect(i / 144 * (w - 40), h * .55, 40, 40); g.fillStyle = '#fff'; g.font = '600 40px sans-serif'; g.fillText(s.toFixed(2), 20, 60); }"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(args=["--mute-audio", "--disable-gpu"])
        yield opened
        opened.close()


@pytest.fixture(scope="module")
def film(browser):
    return filmed(browser, DRAW, list(range(FPS * LONG)), fps=FPS, size=(640, 360))


class Full(Board):
    """The board with one of its cards on the whole screen."""

    @property
    def large(self):
        return self.frame.locator(".rb-card.is-full")

    def enlarge(self, key):
        card = self.card(key)
        card.get_by_role("button", name="На весь экран").click()
        expect(self.large).to_have_attribute("data-key", key)
        # The browser takes its time over the whole screen, and everything on the page moves with it: a hand waits until it stands still.
        self.frame.locator("body").evaluate("() => new Promise(ok => { const t = setInterval(() => { if (document.fullscreenElement) { clearInterval(t); requestAnimationFrame(() => requestAnimationFrame(ok)); } }, 30); setTimeout(ok, 8000); })")
        return self.large

    @property
    def field(self):
        return self.large.get_by_label("Слова об этом месте")

    def at(self, seconds):
        """The film stands on this moment."""
        video = self.large.locator("video")
        video.evaluate("(v, t) => new Promise(ok => { v.pause(); if (Math.abs(v.currentTime - t) < 1e-4) return ok(); v.addEventListener('seeked', ok, { once: true }); v.currentTime = t; })", seconds)
        return video

    def said(self, key):
        return self.act("list_verdicts")["verdicts"].get(key, {})

    def save_words(self, text, *, click=False):
        def saved(response):
            if not response.ok or not response.url.endswith("/review-board/action") or response.request.method != "POST":
                return False
            data = response.request.post_data_json
            return data["action"] == "save_remark" and data["payload"]["remark"]["text"] == text

        with self.page.expect_response(saved):
            self.field.fill(text)
            if click:
                self.large.get_by_role("button", name="Сохранить", exact=True).click()
            else:
                self.field.press("Enter")

    def remarks(self, key, n, *, matching=None):
        """What the Studio keeps once there are ``n`` remarks and the expected edit has arrived."""
        for _ in range(60):
            found = self.said(key).get("remarks", [])
            if len(found) == n and (matching is None or matching(found)):
                return found
            time.sleep(.1)
        raise AssertionError(f"Expected {n} remarks with the requested edits, found: {found}")

    def pictured(self, key, n=1):
        """The same, once the last of them has its picture: it goes after the words."""
        for _ in range(80):
            found = self.remarks(key, n)
            if all(r["shot"] for r in found):
                return found
            time.sleep(.1)
        raise AssertionError(f"no picture: {found}")

    def pull(self, a, b):
        """A pull along the line of the stretches; he sees the part he took before he says anything of it."""
        lane, mouse = self.large.locator(".k-lane").bounding_box(), self.page.mouse
        x, y = lambda t: lane["x"] + lane["width"] * t / LONG, lane["y"] + lane["height"] / 2
        mouse.move(x(a), y)
        mouse.down()
        mouse.move(x(b), y, steps=4)
        mouse.up()
        expect(self.large.locator(".k-lane-part")).to_be_visible()

    def draw_on(self):
        self.large.get_by_role("button", name="Правка", exact=True).click()
        expect(self.large.locator(".rb-hint")).to_be_visible()

    def on(self, x, y):
        """A place of the picture, in shares of it, as a point of the window."""
        box = self.large.locator("video").bounding_box()
        k = min(box["width"] / 640, box["height"] / 360)
        return box["x"] + box["width"] / 2 + (x - .5) * 640 * k, box["y"] + box["height"] / 2 + (y - .5) * 360 * k

    def stroke(self, *places):
        mouse = self.page.mouse
        mouse.move(*self.on(*places[0]))
        mouse.down()
        for place in places[1:]:
            mouse.move(*self.on(*place), steps=4)
        mouse.up()

    def shot_of(self, state, remark):
        file = Path(state) / "workbench/review_shots" / self.project / remark["shot"]
        return Image.open(io.BytesIO(file.read_bytes())).convert("RGB")

    def look(self, name):
        folder = os.environ.get("BUILDBIBLE_SHOTS")
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=f"{folder}/{name}.png")


@pytest.fixture
def board(browser, film, tmp_path):
    files = {"AGENTS.md": b"Rules.\n", "take/walk.webm": film, "take/run.webm": film, "take/jump.webm": film, "take/tree.png": _png(30, (900, 600)), "voice/line.wav": _wav(12)}
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", tmp_path / "companion", files) as (page, project):
        for i, name in enumerate(("walk", "run", "jump")):   # in this order on the board
            os.utime(tmp_path / f"product/take/{name}.webm", (1_760_000_000 - i * 100,) * 2)
        open_project(page, project)
        made = Full(studio[1], page, tmp_path / "product", tmp_path / "companion", project)
        made.state = tmp_path
        made.open()
        expect(made.cards).to_have_count(3)
        yield made


def _playing(video):
    return video.evaluate("v => !v.paused")


def _apart(board, *parts):
    """Every part is inside the window and none lies on another."""
    page = board.page.viewport_size
    boxes = [(p, board.large.locator(p).first.bounding_box()) for p in parts]
    for name, b in boxes:
        assert b and b["x"] >= -1 and b["y"] >= -1 and b["x"] + b["width"] <= page["width"] + 1 and b["y"] + b["height"] <= page["height"] + 1, f"{name} leaves the window {page}: {b}"
    for i, (one, a) in enumerate(boxes):
        for other, b in boxes[i + 1:]:
            over = min(a["x"] + a["width"], b["x"] + b["width"]) - max(a["x"], b["x"]) > 1 and min(a["y"] + a["height"], b["y"] + b["height"]) - max(a["y"], b["y"]) > 1
            assert not over, f"{one} {a} lies on {other} {b} in {page}"


def test_he_decides_and_writes_while_he_looks(board):
    large = board.enlarge(WALK)
    box = large.bounding_box()
    assert box["width"] == board.page.viewport_size["width"] and box["height"] >= board.page.viewport_size["height"] - 1, "the whole screen, not the frame of the tool"
    large.get_by_role("button", name="Утвердить").click()
    expect(large.locator(".rb-seal")).to_contain_text("Утверждено")
    video = board.at(2)
    large.get_by_role("button", name="Смотреть").click()
    # He begins to write: the film waits, and the words are of this very moment.
    board.field.click()
    assert not _playing(video)
    at = video.evaluate("v => v.currentTime")
    expect(large.locator(".rb-chip")).to_contain_text("0:0")
    board.page.keyboard.type("нога едет по полу")
    board.page.keyboard.press("Enter")
    [remark] = board.pictured(WALK)
    assert remark["text"] == "нога едет по полу" and abs(remark["at"] - at) < .002 and remark["where"] == "video" and remark["what"] == "fix"
    assert board.said(WALK)["verdict"] == "like"
    shot = board.shot_of(board.state, remark)   # the frame he saw: the ground of its own second, the square where it was
    assert shot.size == (640, 360) and abs(shot.getpixel((620, 20))[0] - (40 + int(at) * 30)) < 14
    x = at * FPS / 144 * 600 + 20
    assert shot.getpixel((round(x), 218))[0] > 220
    expect(board.field).to_have_value("")
    assert _playing(video), "and it goes on when he has said it"
    # The words of the whole file are written here as well.
    large.get_by_role("button", name="Всё видео").click()
    large.get_by_label("Комментарий").fill("в целом годится")
    board.page.keyboard.press("Enter")
    expect(large.locator(".rb-status")).to_have_text("Сохранено")
    assert board.said(WALK)["comment"] == "в целом годится"
    large.get_by_role("button", name="Свернуть").click()
    expect(board.large).to_have_count(0)
    expect(board.card(WALK).locator(".rb-remarks")).to_contain_text("нога едет по полу")


def test_attempts_with_one_name_become_one_card(board, film):
    """Two takes of one work without a series stood as two cards; one press in «О файле» makes them versions (V-99)."""
    folder = board.product / "take"
    (folder / "walk_v2.webm").write_bytes(film)
    board.page.locator('.tv-actions [data-act="refresh"]').click()
    expect(board.cards).to_have_count(4)
    board.card(WALK).locator(".rb-about").click()
    dialog = board.frame.get_by_role("dialog", name="О файле")
    expect(dialog.locator(".rb-takes")).to_contain_text("Рядом ещё одна попытка — walk_v2.webm")
    board.look("takes-beside")
    dialog.get_by_role("button", name="Собрать в одну карточку").click()
    expect(dialog).to_have_count(0)
    expect(board.cards).to_have_count(3)
    newest = board.card("product:take/walk_v2.webm")
    newest.get_by_role("button", name="v2 / 2").click()
    expect(board.cards).to_have_count(4)
    # Once they are together nothing is offered, and a file of another name has nobody beside it.
    newest.locator(".rb-about").click()
    expect(dialog.get_by_label("Серия")).to_have_value("take/walk")
    expect(dialog.locator(".rb-takes")).to_be_hidden()


def test_a_stretch_is_pulled_out_plays_round_and_is_told_by_six_frames(board):
    large, mouse = board.enlarge(WALK), board.page.mouse
    video, lane = board.at(0), large.locator(".k-lane").bounding_box()
    x, y = lambda t: lane["x"] + lane["width"] * t / LONG, lane["y"] + lane["height"] / 2
    mouse.move(x(3), y)
    mouse.down()
    for t in (3.5, 4.2, 5):
        mouse.move(x(t), y)
    assert abs(video.evaluate("v => v.currentTime") - 5) < .05, "the picture follows the hand"
    mouse.up()
    chip = large.locator(".rb-chip")
    expect(chip).to_have_text("0:03 – 0:05")
    # An end is moved by itself, with the mouse and with an arrow.
    grip = large.get_by_role("slider", name="Начало участка").bounding_box()
    mouse.move(grip["x"] + grip["width"] / 2, y)
    mouse.down()
    mouse.move(x(3.5), y, steps=4)
    mouse.up()
    expect(chip).to_have_text("0:03,5 – 0:05")
    large.get_by_role("slider", name="Конец участка").press("ArrowLeft")
    expect(chip).to_have_text("0:03,5 – 0:05")   # a frame is less than a tenth
    large.get_by_role("button", name="Смотреть").click()
    seen = video.evaluate("v => new Promise(ok => { const all = []; const t = setInterval(() => all.push(v.currentTime), 40); setTimeout(() => { clearInterval(t); ok(all); }, 2600); })")
    assert min(seen) > 3.4 and max(seen) < 5.1 and any(b < a for a, b in zip(seen, seen[1:])), "round and round inside the stretch"
    board.field.click()
    assert _playing(video), "the stretch goes on while he writes of it"
    board.page.keyboard.type("руки деревянные")
    large.get_by_role("button", name="Сохранить", exact=True).click()
    [remark] = board.pictured(WALK)
    assert abs(remark["at"] - 3.5) < .03 and 4.9 < remark["until"] < 5 and remark["spot"] is None
    sheet = board.shot_of(board.state, remark)
    assert sheet.size == (3 * 420 + 8, 2 * 236 + 4)
    grounds = [sheet.getpixel((c * 424 + 400, r * 240 + 30))[0] for r in range(2) for c in range(3)]
    assert all(abs(g - (40 + int(3.5 + i * .292) * 30)) < 14 for i, g in enumerate(grounds)), grounds
    expect(large.locator(".k-lane-part")).to_be_hidden()
    expect(large.locator(".k-lane-marks i")).to_have_count(1)
    # The remark opened again brings its stretch back; other words leave the picture as it was.
    before = sheet.tobytes()
    large.locator(".rb-said").click()
    expect(chip).to_have_text("0:03,5 – 0:05")
    board.field.fill("руки деревянные, особенно левая")
    board.page.keyboard.press("Enter")
    expect(large.locator(".rb-said")).to_have_text("руки деревянные, особенно левая")
    [again] = board.remarks(WALK, 1)
    assert again["id"] == remark["id"] and again["shot"] and board.shot_of(board.state, again).tobytes() == before


def test_a_place_is_pointed_at_on_the_very_frame(board):
    large, mouse = board.enlarge(WALK), board.page.mouse
    video = board.at(2)
    large.evaluate("n => n.dispatchEvent(new KeyboardEvent('keydown', { key: 'ь', code: 'KeyM', bubbles: true, cancelable: true }))")   # M with Russian letters on
    expect(large.locator(".rb-hint")).to_be_visible()
    expect(large.locator(".k-film-controls")).to_be_visible()   # the next place is looked for without leaving the mode
    box = video.bounding_box()
    k = min(box["width"] / 640, box["height"] / 360)
    left, top = box["x"] + (box["width"] - 640 * k) / 2, box["y"] + (box["height"] - 360 * k) / 2
    centre = (left + (2 * FPS / 144 * 600 + 20) * k, top + 218 * k)
    ring = [(centre[0] + dx * k, centre[1] + dy * k) for dx, dy in ((-34, -34), (0, -40), (34, -34), (40, 0), (34, 34), (0, 40), (-34, 34), (-40, 0), (-34, -32))]
    mouse.move(*ring[0])
    mouse.down()
    for p in ring[1:]:
        mouse.move(*p, steps=3)
    mouse.up()
    expect(board.field).to_be_focused()
    [blank] = board.remarks(WALK, 1)
    assert blank["text"] == ""
    board.look("place-0")
    board.save_words("здесь рука входит в тело")
    large.get_by_role("button", name="Готово", exact=True).click()
    [remark] = board.pictured(WALK)
    assert remark["id"] == blank["id"] and remark["text"] == "здесь рука входит в тело"
    line, spot = remark["spot"]["line"], remark["spot"]
    assert spot["on"] == "video" and spot["file"] == WALK and abs(spot["moment"] - 2) < .002 and abs(remark["at"] - 2) < .002
    assert abs((min(p[0] for p in line) + max(p[0] for p in line)) / 2 - (2 * FPS / 144 * 600 + 20) / 640) < .01 and len(line) >= 6
    shot = board.shot_of(board.state, remark)
    shot.save(f"{os.environ.get('BUILDBIBLE_SHOTS', str(board.state))}/place-shot.png")
    assert shot.width > 640, "the whole frame and the place close up beside it"
    # The number stands over the film at its moment and nowhere else; a press on it opens the remark.
    pin = large.locator(".rb-spots .rb-pin")
    board.at(2)
    expect(pin).to_have_text("1")
    board.look("place-1")
    board.at(4)
    expect(pin).to_have_count(0)
    large.locator(".rb-remarks .k-link").first.click()
    expect(pin).to_have_count(1)
    pin.click()
    expect(board.field).to_have_value("здесь рука входит в тело")
    large.get_by_role("button", name="Исправлено").click()
    for _ in range(40):
        if board.said(WALK)["remarks"][0]["done"]:
            break
        time.sleep(.1)
    assert board.said(WALK)["remarks"][0]["done"]
    expect(pin).to_have_count(0)
    large.locator(".rb-said").click()
    large.get_by_role("button", name="Удалить", exact=True).click()
    large.locator(".rb-say").get_by_role("button", name="Точно удалить?").click()
    assert board.remarks(WALK, 0) == []
    assert not list(board.state.glob("workbench/review_shots/*/*.jpg")), "the picture goes with the remark"


def test_review_time_chip_keeps_its_width_and_duration_input_is_compact(board):
    board.page.set_viewport_size({"width": 1920, "height": 1080})
    large = board.enlarge(WALK)
    chip = large.locator(".rb-chip")
    board.at(2)
    expect(chip).to_have_text("0:02")
    whole_second = chip.bounding_box()
    board.at(2.2)
    expect(chip).to_have_text("0:02,2")
    fractional_second = chip.bounding_box()
    assert abs(whole_second["width"] - fractional_second["width"]) <= 1
    duration = large.get_by_role("spinbutton", name="Длительность в секундах")
    expect(duration).to_be_visible()
    expect(duration).to_have_attribute("type", "number")
    assert duration.bounding_box()["width"] <= 100
    field, send = board.field.bounding_box(), large.get_by_role("button", name="Сохранить", exact=True).bounding_box()
    assert 300 < field["width"] < 650
    assert 0 < send["x"] - field["x"] - field["width"] <= 16
    assert abs(field["y"] - send["y"]) <= 2


@pytest.mark.parametrize("seconds", [0.2, 1.25], ids=["short", "fractional"])
def test_strokes_of_one_frame_share_a_remark_until_it_is_saved(board, seconds):
    large = board.enlarge(WALK)
    start = 2
    board.at(start)
    duration = large.get_by_role("spinbutton", name="Длительность в секундах")
    duration.fill(str(seconds))
    duration.press("Enter")
    expect(large.locator(".k-lane-part")).to_be_visible()
    board.draw_on()
    mouse = board.page.mouse
    mouse.click(*board.on(.4, .5))
    [point] = board.remarks(WALK, 1)
    expect(board.field).to_be_focused()
    assert len(point["spot"]["line"]) == 1 and point["text"] == ""
    board.stroke((.52, .45), (.55, .55), (.6, .48))
    [grouped] = board.remarks(WALK, 1, matching=lambda rows: len(rows[0]["spot"].get("extra_lines", [])) == 1)
    assert grouped["id"] == point["id"] and grouped["spot"]["line"] == point["spot"]["line"] and len(grouped["spot"]["extra_lines"][0]) >= 3
    assert (grouped["at"], grouped["until"]) == pytest.approx((start, start + seconds), abs=.002)
    assert grouped["spot"]["file"] == WALK
    outlines, pin = large.locator(".rb-spots .is-line"), large.locator(".rb-spots .rb-pin")
    mouse.click(*board.on(.47, .7))
    board.remarks(WALK, 1, matching=lambda rows: len(rows[0]["spot"]["extra_lines"]) == 2)
    expect(outlines).to_have_count(3)
    expect(pin).to_have_count(1)
    large.get_by_role("button", name="Отменить штрих").click()
    board.remarks(WALK, 1, matching=lambda rows: rows[0]["spot"] == grouped["spot"])
    text = "точка и линия об одной правке"
    board.save_words(text, click=seconds == .2)
    # It is said: the next stroke, on the very same frame, is of another remark. Nothing had to be pressed twice for it.
    expect(board.field).to_have_value("")
    expect(large.locator(".rb-hint")).to_contain_text("Сохранено")
    mouse.click(*board.on(.47, .7))
    saved = {remark["id"]: remark for remark in board.remarks(WALK, 2)}
    assert saved[point["id"]]["spot"] == grouped["spot"] and saved[point["id"]]["text"] == text
    [other] = [remark for rid, remark in saved.items() if rid != point["id"]]
    assert len(other["spot"]["line"]) == 1 and not other["spot"].get("extra_lines") and other["text"] == ""
    large.get_by_role("button", name="Удалить", exact=True).click()   # a stroke without words goes at once
    board.remarks(WALK, 1)
    done = large.get_by_role("button", name="Готово", exact=True)
    done.click()
    expect(done).to_be_hidden()

    board.at(start + seconds / 2)
    expect(pin).to_have_text("1")
    expect(outlines).to_have_count(2)
    for outside in (start - .25, start + seconds + .25):
        board.at(outside)
        expect(pin).to_have_count(0)
        expect(outlines).to_have_count(0)
    large.locator(".rb-said").filter(has_text=text).click()
    expect(board.field).to_have_value(text)
    expect(outlines).to_have_count(2)
    if seconds == 1.25:
        board.look("grouped")


def test_remarks_follow_one_another_without_leaving_the_mode(board):
    """The owner, 31.12.2026: a place, its stretch on the line, «Сохранить», and the next one; it used to jump back to the first."""
    large = board.enlarge(WALK)
    video, chip = board.at(1), large.locator(".rb-chip")
    board.draw_on()
    controls, picture = large.locator(".k-film-controls").bounding_box(), video.bounding_box()
    assert picture["y"] + picture["height"] <= controls["y"] + 1, "nothing lies over the picture he draws on"
    board.stroke((.3, .3), (.4, .25), (.45, .4), (.3, .42), (.3, .31))
    board.remarks(WALK, 1)
    board.look("mode-1-place")
    board.pull(1.02, 2.5)   # beside the slider: the very frame of the place is taken
    expect(chip).to_have_text("0:01 – 0:02,5")
    expect(video).to_have_js_property("currentTime", 1)
    board.look("mode-2-stretch")
    large.get_by_role("button", name="Сохранить", exact=True).click()
    expect(large.locator(".k-lane-part")).to_be_hidden()
    board.at(4)
    board.stroke((.6, .3), (.7, .25), (.75, .4), (.6, .42), (.6, .31))
    both = board.remarks(WALK, 2)
    expect(video).to_have_js_property("currentTime", 4)
    # The end of it is where he has gone on the slider.
    board.at(5.5)
    large.get_by_role("button", name="До этого кадра").click()
    expect(chip).to_have_text("0:04 – 0:05,5")
    expect(video).to_have_js_property("currentTime", 5.5)
    board.field.fill("вторая")
    board.look("mode-3-second")
    # A stroke of another frame begins the next one by itself; what was said of this one is kept.
    board.at(3)
    board.page.mouse.click(*board.on(.5, .5))
    expect(video).to_have_js_property("currentTime", 3)
    first, third, second = board.remarks(WALK, 3, matching=lambda rows: rows[2]["text"] == "вторая")
    assert {first["id"], second["id"]} == {r["id"] for r in both}
    assert (first["at"], second["at"], third["at"]) == pytest.approx((1, 4, 3), abs=.002)
    assert (first["until"], second["until"]) == pytest.approx((2.5, 5.5), abs=.03) and third["until"] is None
    large.get_by_role("button", name="Готово", exact=True).click()
    expect(large.locator(".k-lane-marks i")).to_have_count(3)
    assert all(r["shot"] for r in board.pictured(WALK, 3))


def test_a_press_on_the_line_or_on_a_stroke_takes_it_away(board):
    large, mouse, keys = board.enlarge(WALK), board.page.mouse, board.page.keyboard
    marks, outlines, wipe = large.locator(".k-lane-marks i"), large.locator(".rb-spots .is-line"), large.locator(".rb-wipe")
    board.at(1)
    board.draw_on()
    board.stroke((.2, .5), (.35, .5))
    board.stroke((.5, .5), (.65, .5))
    board.stroke((.8, .5), (.95, .5))
    board.pull(1, 2)
    board.save_words("три места")
    for at, words in ((3, ""), (4, "со словами")):
        board.at(at)
        board.stroke((.4, .3), (.6, .3))
        board.save_words(words) if words else large.get_by_role("button", name="Сохранить", exact=True).click()
    expect(marks).to_have_count(3)
    # One stroke of three: pressed while he draws, it is chosen and no point is put there.
    board.at(1.5)
    mouse.click(*board.on(.57, .5))
    expect(wipe).to_have_text("Стереть обводку")
    expect(large.locator("video")).to_have_js_property("currentTime", 1.5)
    bin_, (x, y) = wipe.bounding_box(), board.on(.65, .5)
    assert 0 < bin_["x"] - x < 40 and abs(bin_["y"] + bin_["height"] - y) < 30, "the bin stands by the very stroke"
    board.look("erase-stroke")
    wipe.click()
    left = board.remarks(WALK, 3, matching=lambda rows: len(rows[0]["spot"]["extra_lines"]) == 1)[0]
    assert left["text"] == "три места" and [line[0][0] for line in (left["spot"]["line"], *left["spot"]["extra_lines"])] == pytest.approx([.2, .8], abs=.01)
    expect(outlines).to_have_count(2)
    mouse.click(*board.on(.27, .5))
    expect(wipe).to_be_visible()
    mouse.click(*board.on(.5, .8))   # beside it: let go of, no point
    expect(wipe).to_be_hidden()
    expect(outlines).to_have_count(2)
    mouse.click(*board.on(.27, .5))
    keys.press("Delete")   # of the stroke, not of the file
    left = board.remarks(WALK, 3, matching=lambda rows: not rows[0]["spot"]["extra_lines"])[0]
    assert left["spot"]["line"][0][0] == pytest.approx(.8, abs=.01) and (board.product / "take/walk.webm").exists()
    large.get_by_role("button", name="Готово", exact=True).click()
    # A point is a ring: the press in the very middle of it takes the point and does not put another one there.
    board.at(5)
    board.draw_on()
    mouse.click(*board.on(.5, .5))
    board.stroke((.7, .3), (.8, .3))
    board.remarks(WALK, 4, matching=lambda rows: len(rows[3]["spot"].get("extra_lines", [])) == 1)
    mouse.click(*board.on(.5, .5))
    expect(wipe).to_have_text("Стереть обводку")
    wipe.click()
    board.remarks(WALK, 4, matching=lambda rows: not rows[3]["spot"]["extra_lines"] and len(rows[3]["spot"]["line"]) > 1)
    large.locator(".rb-tag").get_by_role("button", name="Удалить правку").click()
    board.remarks(WALK, 3)
    large.get_by_role("button", name="Готово", exact=True).click()
    # The whole of it, by its mark on the line. Without words it goes at once, words are asked about.
    lane = large.locator(".k-lane").bounding_box()
    press = lambda t: mouse.click(lane["x"] + lane["width"] * t / LONG, lane["y"] + lane["height"] / 2)
    press(3)
    tag = large.locator(".rb-tag")
    expect(tag).to_contain_text("Правка 2 · 0:03")
    expect(large.locator("video")).to_have_js_property("currentTime", 3)
    board.look("erase-remark")
    tag.get_by_role("button", name="Удалить правку").click()
    assert [r["text"] for r in board.remarks(WALK, 2)] == ["три места", "со словами"]
    press(4)
    expect(tag).to_contain_text("Правка 2 · 0:04")
    tag.get_by_role("button", name="Удалить правку").click()
    tag.get_by_role("button", name="Точно удалить?").click()
    assert [r["text"] for r in board.remarks(WALK, 1)] == ["три места"]
    # While he only looks a stroke is pressed as well; its words stay when it was the last one.
    board.at(1.5)
    mouse.click(*board.on(.87, .5))
    wipe.click()
    [words] = board.remarks(WALK, 1, matching=lambda rows: rows[0]["spot"] is None)
    assert words["text"] == "три места" and (words["at"], words["until"]) == pytest.approx((1, 2), abs=.03)
    assert (board.product / "take/walk.webm").exists()


def test_a_stroke_of_another_moment_does_not_carry_the_words_away(board):
    large, mouse = board.enlarge(WALK), board.page.mouse
    marks, wipe, hint = large.locator(".k-lane-marks i"), large.locator(".rb-wipe"), large.locator(".rb-hint")
    board.at(2)
    board.save_words("только слова")
    [words] = board.remarks(WALK, 1)
    # Words without a drawing are opened, he goes on along the film and draws there: it is another remark.
    board.draw_on()
    marks.first.click(position={"x": 3, "y": 3})
    expect(board.field).to_have_value("только слова")
    board.at(4)
    board.stroke((.3, .4), (.5, .4))
    first, second = board.remarks(WALK, 2)
    assert (first["id"], first["at"], first["text"], first["spot"]) == (words["id"], words["at"], "только слова", None)
    assert second["at"] == pytest.approx(4, abs=.002) and second["text"] == ""
    # On its own frame the drawing is of these words.
    large.get_by_role("button", name="Сохранить", exact=True).click()
    marks.first.click(position={"x": 3, "y": 3})
    board.stroke((.3, .4), (.5, .4))
    first, second = board.remarks(WALK, 2, matching=lambda rows: bool(rows[0]["spot"]))
    assert first["id"] == words["id"] and first["text"] == "только слова"
    # Words that are not saved yet are of their moment as well.
    large.get_by_role("button", name="Сохранить", exact=True).click()
    board.at(5)
    board.field.fill("ещё слова")
    board.at(5.5)
    board.stroke((.3, .4), (.5, .4))
    rows = board.remarks(WALK, 4)
    assert [(r["text"], bool(r["spot"])) for r in rows[2:]] == [("ещё слова", False), ("", True)]
    # A stretch he has only chosen is let go of when he draws beside it.
    large.get_by_role("button", name="Сохранить", exact=True).click()
    board.pull(2.5, 3)
    board.at(3.5)
    board.stroke((.3, .4), (.5, .4))
    rows = board.remarks(WALK, 5)
    assert [r["until"] for r in rows] == [None] * 5 and rows[1]["at"] == pytest.approx(3.5, abs=.002)
    # A stroke he chose is not chosen any more when its frame is left: neither Delete nor a press is of it.
    large.get_by_role("button", name="Сохранить", exact=True).click()
    board.at(4)
    board.stroke((.6, .7), (.8, .7))
    large.get_by_role("button", name="Сохранить", exact=True).click()
    before = board.pictured(WALK, 6)  # with the pictures: they come after the words and would tell the two lists apart
    mouse.click(*board.on(.7, .7))
    expect(hint).to_contain_text("Обводка выбрана")
    board.at(1)
    expect(wipe).to_be_hidden()
    expect(hint).not_to_contain_text("Обводка выбрана")
    mouse.click(*board.on(.5, .5))
    rows = board.remarks(WALK, 7)
    assert rows[0]["at"] == pytest.approx(1, abs=.002) and rows[1:] == before
    large.locator(".rb-tag").get_by_role("button", name="Удалить правку").click()   # the point he has just put, not the stroke he has left
    assert board.remarks(WALK, 6) == before


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (1000, 760), (820, 760), (600, 800), (400, 850)], ids=lambda size: str(size[0]))
def test_the_line_and_the_picture_stay_under_his_hand(board, size):
    """What comes and goes with a remark must not move the line he reaches for, nor the picture he draws on."""
    board.page.set_viewport_size({"width": size[0], "height": size[1]})
    large, mouse = board.enlarge(WALK), board.page.mouse
    board.at(2)
    board.draw_on()
    where = lambda: {part: tuple(round(large.locator(part).bounding_box()[k]) for k in ("y", "height")) for part in (".k-lane", ".k-film-box")}  # noqa: E731
    start, moved = where(), {}

    def still(step):
        board.page.wait_for_timeout(120)
        if (now := where()) != start:
            moved[step] = now

    board.stroke((.3, .4), (.5, .4), (.5, .6))
    still("a stroke")
    board.pull(2, 3.5)
    still("a stretch")
    board.save_words("слова")
    still("saved")
    lane = large.locator(".k-lane").bounding_box()
    mouse.click(lane["x"] + lane["width"] * 3 / LONG, lane["y"] + lane["height"] / 2)
    tag = large.locator(".rb-tag")
    expect(tag).to_be_visible()
    expect(large.locator(".rb-hint")).to_contain_text("Открыта правка 1")
    still("opened")
    board.look(f"opened-{size[0]}")
    tag.get_by_role("button", name="Удалить правку").click()
    expect(tag.get_by_role("button", name="Точно удалить?")).to_be_visible()
    still("asked")
    tag.get_by_role("button", name="Точно удалить?").click()
    board.remarks(WALK, 0)
    still("deleted")
    assert not moved, f"{start} -> {moved}"


@pytest.mark.parametrize("section", [False, True], ids=["frame", "sheet"])
def test_agent_sees_the_separate_strokes_in_one_picture(board, section):
    board.page.set_viewport_size({"width": 1280, "height": 720})
    large = board.enlarge(WALK)
    board.at(2)
    if section:
        duration = large.get_by_label("Длительность в секундах")
        duration.fill("1")
        duration.press("Enter")
    large.get_by_role("button", name="Правка", exact=True).click()
    board.page.mouse.click(*board.on(.25, .5))
    board.field.fill("проверить оба места")
    board.stroke((.6875, .4444), (.8125, .5556))
    board.look("drawing-together")
    large.get_by_role("button", name="Готово", exact=True).click()
    board.remarks(WALK, 1, matching=lambda rows: bool(rows[0]["spot"].get("extra_lines")))
    [saved] = board.pictured(WALK)
    assert saved["text"] == "проверить оба места"
    expect(large.locator(".rb-spots .rb-pin")).to_have_count(1)
    expect(large.locator(".rb-said")).to_have_count(1)
    shot = board.shot_of(board.state, saved)
    width, height = (420, 236) if section else (640, 360)

    def marked(x, y):
        area = shot.crop((x - 3, y - 3, x + 4, y + 4))
        return any(r > 160 and g > 110 and b < 130 for _, (r, g, b) in area.getcolors())

    assert marked(width // 4 + 17, height // 2)   # ring around the click
    assert marked(3 * width // 4, height // 2)    # middle of the second stroke
    assert not marked(width // 2, height // 2)    # no line joining the two
    if folder := os.environ.get("BUILDBIBLE_SHOTS"):
        shot.save(Path(folder) / ("group-sheet.png" if section else "group-frame.png"))


def test_large_drawing_can_be_extended_when_reopened(board):
    board.page.set_viewport_size({"width": 1280, "height": 720})
    large, mouse = board.enlarge(WALK), board.page.mouse
    video = board.at(2)
    done = large.get_by_role("button", name="Готово", exact=True)
    board.draw_on()
    board.stroke((.01, .01), (.99, .98), (.01, .99))
    [original] = board.remarks(WALK, 1)
    expect(large.locator(".rb-spots .rb-pin")).to_have_count(1)
    board.at(4)
    done.click()
    large.locator(".rb-said").click()
    expect(video).to_have_js_property("currentTime", 2)
    board.draw_on()
    mouse.click(*board.on(.4, .7))
    done.click()
    [later] = board.remarks(WALK, 1, matching=lambda rows: len(rows[0]["spot"]["extra_lines"]) == 1)
    assert later["id"] == original["id"] and later["spot"]["line"] == original["spot"]["line"] and later["spot"]["moment"] == 2


def test_fast_strokes_and_undo_keep_the_stretch_and_do_not_restore_a_deleted_mark(board):
    board.page.set_viewport_size({"width": 1280, "height": 720})
    large, mouse = board.enlarge(WALK), board.page.mouse
    board.at(2)
    duration = large.get_by_label("Длительность в секундах")
    duration.fill("1.5")
    duration.press("Enter")
    large.get_by_role("button", name="Правка", exact=True).click()
    layer = large.locator(".rb-spots")
    layer.evaluate("""n => n.addEventListener('pointerdown', e => n.dispatchEvent(
        new PointerEvent('pointercancel', {pointerId: e.pointerId})), {once:true})""")
    mouse.click(*board.on(.35, .45))   # the browser takes this one back
    mouse.click(*board.on(.3, .02))   # the very top of the picture: nothing lies over it
    mouse.click(*board.on(.7, .4))
    large.get_by_role("button", name="Отменить штрих").click()
    expect(duration).to_have_value("1.5")
    expect(large.locator(".rb-chip")).to_have_text("0:02 – 0:03,5")
    mouse.click(*board.on(.45, .5))
    large.get_by_role("button", name="Готово", exact=True).click()
    [kept] = board.remarks(WALK, 1, matching=lambda rows: len(rows[0]["spot"].get("extra_lines", [])) == 1 and abs(rows[0]["spot"]["extra_lines"][0][0][0] - .45) < .002)
    assert board.pictured(WALK)[0]["id"] == kept["id"]
    assert (kept["at"], kept["until"]) == (2, 3.5)
    lines = [kept["spot"]["line"], *kept["spot"]["extra_lines"]]
    assert [line[0][1] for line in lines] == pytest.approx([.02, .5], abs=.01)


@pytest.mark.parametrize("caption", [False, True], ids=["undo", "caption"])
def test_exit_during_a_slow_stroke(board, caption):
    large, held = board.enlarge(WALK), []
    box = board.at(2).bounding_box()
    large.get_by_role("button", name="Правка", exact=True).click()

    def delay(route):
        body = route.request.post_data_json
        if body["action"] == "save_remark" and body["payload"].get("create_only"):
            held.append(route)
        else:
            route.continue_()

    board.page.route("**/review-board/action", delay)
    with board.page.expect_request("**/review-board/action"):
        board.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    undo = large.get_by_role("button", name="Отменить штрих")
    expect(undo).to_be_disabled()
    if caption:
        board.field.fill("подпись перед выходом")
        large.evaluate("() => dispatchEvent(new PageTransitionEvent('pagehide'))")
        [early] = board.remarks(WALK, 1)
        assert early["text"] == "подпись перед выходом"
    held[0].continue_()
    expect(undo).to_be_enabled()
    board.page.unroute("**/review-board/action", delay)
    if caption:
        assert board.pictured(WALK)[0]["text"] == early["text"]
        return
    undo.click()
    board.page.goto("about:blank")
    assert board.remarks(WALK, 0) == []


def test_duration_can_be_cleared_or_saved_without_words(board):
    large = board.enlarge(WALK)
    board.at(5)
    duration = large.get_by_label("Длительность в секундах")
    duration.fill("2")
    duration.press("Enter")
    expect(large.locator(".rb-chip")).to_have_text("0:04 – 0:06")
    duration.fill("0")
    duration.press("Enter")
    expect(large.locator(".k-lane-part")).to_be_hidden()
    assert board.remarks(WALK, 0) == []
    duration.fill("20")
    duration.press("Enter")
    large.get_by_role("button", name="Сохранить", exact=True).click()
    [part] = board.pictured(WALK)
    assert part["at"] == 0 and part["until"] == pytest.approx(LONG, abs=.05)
    assert not part["text"] and not part["spot"]


def test_everything_fades_while_he_only_looks_and_comes_back(board):
    large, mouse = board.enlarge(WALK), board.page.mouse
    large.get_by_role("button", name="На доработку").click()
    mouse.move(700, 400)
    expect(large).to_have_class(IDLE, timeout=5000)
    board.page.wait_for_timeout(400)
    board.look("idle")
    faded = lambda part: float(large.locator(part).evaluate("n => getComputedStyle(n).opacity"))  # noqa: E731
    assert faded(".k-film-controls") == faded(".rb-acts") == faded(".rb-say-row") == 0 and faded(".rb-seal") == 1, "only his mark is left over the picture"
    mouse.move(720, 420)
    expect(large).not_to_have_class(IDLE)
    board.field.click()
    board.page.keyboard.type("пока он пишет, поле перед ним")
    mouse.move(700, 300)
    board.page.wait_for_timeout(3300)
    expect(large).not_to_have_class(IDLE)
    # Leaving with words in the field does not lose them.
    board.page.keyboard.press("Escape")
    expect(board.large).to_have_count(0)
    [remark] = board.pictured(WALK)
    assert remark["text"] == "пока он пишет, поле перед ним"


def test_he_goes_through_the_whole_list_without_leaving(board):
    board.frame.get_by_role("group", name="Оценка").first.get_by_role("button", name="Без оценки").click()
    large, keys = board.enlarge(WALK), board.page.keyboard
    expect(large.locator(".rb-view-at")).to_have_text("1 из 3")
    keys.press("1")
    expect(large.locator(".rb-seal")).to_contain_text("Утверждено")
    expect(large.locator(".rb-view-at")).to_have_text("1 из 3")   # it leaves the list only when he goes on
    keys.press("ArrowDown")
    expect(board.large).to_have_attribute("data-key", RUN)
    assert _playing(board.large.locator("video"))
    expect(board.large.locator(".rb-view-at")).to_have_text("1 из 2")
    said = board.frame.locator(".rb-undo")
    expect(said).to_contain_text("walk.webm: утверждено")
    said.get_by_role("button", name="Вернуть").click()
    expect(board.large.locator(".rb-view-at")).to_have_text("2 из 3")
    assert board.said(WALK).get("verdict", "") == ""
    expect(board.large).to_have_attribute("data-key", RUN)
    # A file without a mark is not let into the bin (47589b7): it stays before him and says why.
    keys.press("Delete")
    expect(board.large.locator(".rb-status")).to_contain_text("Не убралось", timeout=15000)
    expect(board.large).to_have_attribute("data-key", RUN)
    assert (board.product / "take/run.webm").exists()
    keys.press("f")
    expect(board.large).to_have_count(0)
    expect(board.cards).to_have_count(3)


def test_a_file_goes_to_the_bin_from_the_whole_screen(board):
    """The bin lets go only of what has gone the whole route of a movement, and movements are shown by another screen (V-203,
    movement_home_check.py). The board's own part, the next file and the way back, is checked on a movement it is told to keep."""
    def kept_here(route):
        if route.request.post_data_json.get("action") != "list_verdicts":
            return route.fallback()
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "movements": {}})

    old, _ = _accepted_replacement(board)
    board.page.route("**/review-board/action", kept_here)
    board.page.locator('[data-act="refresh"]:visible').first.click()
    board.frame.locator(".rb-iter").click()   # two versions of one result: both are shown side by side
    expect(board.cards).to_have_count(5)
    board.enlarge(old)
    board.page.keyboard.press("Delete")
    board.frame.get_by_role("dialog", name="Файлы проекта").get_by_role("button", name="В корзину").click(timeout=15000)
    expect(board.large).not_to_have_attribute("data-key", old, timeout=15000)
    file = board.product / old.partition(":")[2]
    assert not file.exists()
    said = board.frame.locator(".rb-undo")
    expect(said).to_contain_text("в корзине")
    said.get_by_role("button", name="Вернуть").click()
    expect(said).to_be_hidden(timeout=15000)
    assert file.exists()


def test_a_picture_and_a_recording_are_told_of_the_same_way(board):
    board.kind("Фото")
    tree = "product:take/tree.png"
    board.card(tree).locator(".rb-open").click()
    large = board.large
    expect(large).to_have_attribute("data-key", tree)
    expect(large.get_by_role("button", name="Место")).to_have_count(1)
    large.get_by_role("button", name="Место").click()
    box = large.locator(".rb-picture").bounding_box()
    board.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    board.page.keyboard.type("дупло пустое")
    board.page.keyboard.press("Enter")
    [remark] = board.pictured(tree)
    assert remark["at"] is None and remark["where"] == "picture" and remark["spot"]["on"] == "picture" and remark["spot"]["file"] == tree
    assert [abs(v - .5) < .01 for v in remark["spot"]["line"][0]] == [True, True]
    board.look("picture")
    large.get_by_role("button", name="Свернуть").click()
    board.kind("Аудио")
    line = board.card("product:voice/line.wav")
    line.locator(".rb-item-name").hover()
    board.page.keyboard.press("f")
    expect(large).to_have_attribute("data-key", "product:voice/line.wav")
    large.get_by_role("button", name="Участок", exact=True).click()
    board.field.fill("здесь щелчок")
    send = large.get_by_role("button", name="Сохранить")
    expect(send).to_be_enabled()
    expect(send).to_have_css("opacity", "1")
    bar = large.locator(".k-film-controls").bounding_box()
    assert abs(bar["x"] * 2 + bar["width"] - board.page.viewport_size["width"]) < 2, "a recording stands in the middle of the screen"
    board.look("sound")
    board.page.keyboard.press("Enter")
    [remark] = board.remarks("product:voice/line.wav", 1)
    assert remark["at"] == 0 and remark["until"] == 2 and remark["where"] == "sound" and not remark["shot"]
    expect(large.locator(".rb-status")).to_have_text("Сохранено")


def test_what_he_wrote_is_kept_when_the_window_is_closed_at_once(board):
    """The picture of a stretch takes seconds; the words used to wait for it (review of 25.12.2026)."""
    board.enlarge(WALK)
    board.pull(1, 5)
    board.field.fill("руки не двигаются")
    board.page.keyboard.press("Enter")
    board.field.fill("и ещё одно")   # begun and not sent
    board.page.goto("about:blank")
    found = board.remarks(WALK, 2)
    time.sleep(.5)
    assert sorted(r["text"] for r in board.remarks(WALK, 2)) == ["и ещё одно", "руки не двигаются"] == sorted(r["text"] for r in found)


def test_a_remark_he_only_opened_stays_as_it_was(board):
    large = board.enlarge(WALK)
    chip = large.locator(".rb-chip")
    board.pull(1, 3)
    board.field.fill("левая рука")
    board.page.keyboard.press("Enter")
    [first] = board.pictured(WALK)
    large.locator(".rb-said").click()
    expect(board.field).to_have_value("левая рука")
    board.pull(3.5, 5)   # another part: another remark
    expect(board.field).to_have_value("")
    expect(large.get_by_role("button", name="Удалить", exact=True)).to_be_hidden()
    # A part to be taken out needs no words.
    large.get_by_role("button", name="Убрать", exact=True).click()
    large.get_by_role("button", name="Сохранить", exact=True).click()
    both = board.pictured(WALK, 2)
    assert both[0] == first and (both[1]["what"], both[1]["text"]) == ("drop", "") and abs(both[1]["at"] - 3.5) < .03
    # Its end moved is a change of it; a part let go of takes the words with it.
    large.locator(".rb-said").filter(has_text="левая рука").click()
    large.get_by_role("slider", name="Конец участка").press("ArrowRight")
    board.page.keyboard.press("ArrowRight")
    large.get_by_role("button", name="Сохранить", exact=True).click()
    for _ in range(50):
        now = board.remarks(WALK, 2)[0]
        if now["until"] != first["until"] and now["shot"]:
            break
        time.sleep(.1)
    assert now["id"] == first["id"] and abs(now["until"] - first["until"] - 2 / FPS) < .01
    large.locator(".rb-said").filter(has_text="левая рука").click()
    expect(chip).to_contain_text("–")
    large.get_by_role("button", name="Участок", exact=True).click()   # pressed: the part goes
    expect(board.field).to_have_value("")
    assert board.remarks(WALK, 2)[0] == now


@pytest.mark.parametrize("pull", [True, False], ids=["pull", "button"])
def test_a_part_is_taken_though_the_film_is_still_loading(board, pull):
    """The line stands there before the film has told how long it is: a pull of that moment is a part all the same."""
    held = []
    board.page.route(re.compile(r"walk\.webm"), lambda route: route.continue_() if held is None else held.append(route))
    board.page.reload()
    board.open()
    large = board.enlarge(WALK)
    part = large.locator(".k-lane-part")
    assert large.locator("video").evaluate("v => !(v.duration > 0)")
    if pull:
        lane = large.locator(".k-lane").bounding_box()
        y = lane["y"] + lane["height"] / 2
        board.page.mouse.move(lane["x"] + lane["width"] / LONG, y)
        board.page.mouse.down()
        board.page.mouse.move(lane["x"] + lane["width"] * 3 / LONG, y, steps=4)
        board.page.mouse.up()
    else:
        large.get_by_role("button", name="Участок", exact=True).click()
        large.get_by_role("button", name="Участок", exact=True).click()   # nothing is seen yet: he presses again
    expect(part).to_be_hidden()
    late, held = held, None
    for route in late:
        route.continue_()
    expect(part).to_be_visible()
    if pull:
        expect(large.locator(".rb-chip")).to_have_text("0:01 – 0:03")
    board.save_words("левая рука")
    [remark] = board.remarks(WALK, 1)
    assert remark["until"] - remark["at"] > 1 and (not pull or (abs(remark["at"] - 1) < .03 and abs(remark["until"] - 3) < .03)), remark


def test_a_press_is_not_lost_when_the_picture_of_another_remark_comes(board):
    """The picture comes seconds after the words, and the list is painted again with it: what he is pressing at that moment is pressed."""
    large, held = board.enlarge(WALK), []
    board.pull(1, 3)
    board.save_words("левая рука")
    board.pictured(WALK)

    def later(route):
        if route.request.post_data_json["payload"].get("picture_mode") == "attach":
            held.append(route)
        else:
            route.fallback()

    board.page.route("**/review-board/action", later)
    board.pull(3.5, 5)
    board.save_words("правая рука")
    for _ in range(100):
        if held:
            break
        board.page.wait_for_timeout(100)
    assert held, "the picture is on its way"
    row = large.locator(".rb-said").filter(has_text="левая рука")
    expect(row).to_be_visible()
    row.hover()
    board.page.mouse.down()
    held[0].continue_()
    board.pictured(WALK, 2)
    expect(large.locator(".rb-status")).to_have_text("Сохранено")
    board.page.mouse.up()
    expect(board.field).to_have_value("левая рука")


def test_a_place_outside_the_stretch_is_on_the_sheet_too(board):
    large = board.enlarge(WALK)
    video = board.at(5)
    large.get_by_role("button", name="Правка", exact=True).click()
    box = video.bounding_box()
    board.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    board.pull(1, 3)
    board.field.click()
    board.save_words("начинается раньше")
    large.get_by_role("button", name="Готово", exact=True).click()
    [remark] = board.pictured(WALK)
    assert abs(remark["at"] - 1) < .03 and abs(remark["until"] - 3) < .03 and abs(remark["spot"]["moment"] - 5) < .01
    sheet = board.shot_of(board.state, remark)
    grounds = [sheet.getpixel((c * 424 + 400, r * 240 + 30))[0] for r in range(2) for c in range(3)]
    assert abs(grounds[5] - (40 + 5 * 30)) < 14 and all(g < 40 + 4 * 30 for g in grounds[:5]), grounds
    # Without the stretch the words are of the place, at its own moment.
    large.locator(".rb-said").click()
    large.get_by_role("button", name="Участок", exact=True).click()
    expect(large.locator(".rb-chip")).to_have_text("0:01 – 0:03" if board.field.input_value() else "0:01")


def test_a_new_version_of_the_file_comes_while_he_writes(board, browser):
    other = filmed(browser, DRAW.replace("60, 90)", "160, 90)"), list(range(FPS * LONG)), fps=FPS, size=(640, 360))
    keys = board.page.keyboard
    board.enlarge(WALK)
    board.at(1)
    board.field.fill("прежняя пометка")
    keys.press("Enter")
    [old] = board.pictured(WALK)
    board.at(3)
    board.field.click()
    keys.type("рука дёргаетя")
    keys.press("ArrowLeft")
    file = board.product / "take/walk.webm"
    time.sleep(2.2)   # the clocks of a disk and of the Studio may differ by two seconds
    file.write_bytes(other)
    board.page.evaluate("() => document.querySelector('.tv-shop-frame').contentWindow.postMessage({ type: 'bb-tool-refresh' }, location.origin)")   # by itself it is read anew twice a minute
    expect(board.large.locator(".rb-status")).to_contain_text("Файл изменился. Посмотрите новую версию, написанное сохранится к ней", timeout=30000)
    expect(board.field).to_be_focused()
    keys.type("с")   # the cursor stands where it stood
    expect(board.field).to_have_value("рука дёргается")
    past = board.large.locator(".rb-history")
    expect(past).to_contain_text("Пометки прежней версии файла")
    expect(past).to_contain_text("прежняя пометка")
    expect(board.large.locator(".rb-side > .rb-remarks")).to_be_hidden()
    keys.press("Enter")
    expect(past.locator("summary")).to_have_text("Пометки прежних версий: 1")
    [new] = board.pictured(WALK)
    entry = board.said(WALK)
    assert new["text"] == "рука дёргается" and abs(new["at"] - 3) < .01 and [r["id"] for r in entry["previous"][0]["remarks"]] == [old["id"]]
    assert board.shot_of(board.state, new).getpixel((620, 20))[1] > 110, "the frame of the new version: its ground is lighter, 160 against 60"


def test_the_board_behind_the_picture_is_not_reached_with_the_keys(board):
    large = board.enlarge(WALK)
    seen = set()
    for _ in range(60):
        board.page.keyboard.press("Tab")
        seen.add(board.frame.locator("body").evaluate("() => { const at = document.activeElement; return at === document.body ? 'body' : at.closest('.rb-card.is-full') ? 'card' : at.outerHTML.slice(0, 90); }"))
    assert "card" in seen and seen <= {"card", "body"}, seen
    # Esc of a real full screen is the browser's: while he points at a place it takes back the pointing alone.
    large.get_by_role("button", name="Правка", exact=True).click()
    large.evaluate("() => document.exitFullscreen()")
    expect(large.locator(".rb-hint")).to_be_hidden()
    expect(board.large).to_have_count(1)
    board.page.keyboard.press("Escape")
    expect(board.large).to_have_count(0)
    assert board.frame.locator("[inert]").count() == 0


def test_a_film_recorded_by_a_browser_has_its_line_as_well(board):
    """Such a file does not tell its length: nothing on its line could be pressed (review of 25.12.2026)."""
    made = board.page.evaluate("""async () => {
      const c = Object.assign(document.createElement('canvas'), { width: 320, height: 180 }), g = c.getContext('2d'), rec = new MediaRecorder(c.captureStream(24), { mimeType: 'video/webm' }), parts = [];
      rec.ondataavailable = e => parts.push(e.data);
      const over = new Promise(ok => { rec.onstop = ok; });
      rec.start(200);
      for (let i = 0; i < 50; i += 1) { g.fillStyle = `hsl(${i * 7}, 60%, 40%)`; g.fillRect(0, 0, 320, 180); await new Promise(ok => setTimeout(ok, 42)); }
      rec.stop(); await over;
      return [...new Uint8Array(await new Blob(parts).arrayBuffer())];
    }""")
    (board.product / "take/own.webm").write_bytes(bytes(made))
    board.page.locator('[data-act="refresh"]:visible').first.click()
    large = board.enlarge("product:take/own.webm")
    long = large.locator("video").evaluate("v => new Promise(ok => { const t = setInterval(() => { if (Number.isFinite(v.duration) && !v.seeking) { clearInterval(t); ok(v.duration); } }, 50); setTimeout(() => ok(0), 8000); })")
    assert 1.5 < long < 4
    assert large.locator("video").evaluate("v => v.currentTime") == 0
    expect(large.locator(".k-film-time")).to_contain_text("/ 0:0")
    lane = large.locator(".k-lane").bounding_box()
    board.page.mouse.move(lane["x"] + lane["width"] * .25, lane["y"] + 8)
    board.page.mouse.down()
    board.page.mouse.move(lane["x"] + lane["width"] * .75, lane["y"] + 8, steps=4)
    board.page.mouse.up()
    board.field.fill("мигает")
    board.page.keyboard.press("Enter")
    [remark] = board.pictured("product:take/own.webm")
    assert abs(remark["at"] - long * .25) < .1 and abs(remark["until"] - long * .75) < .1


def test_remarks_leave_the_film_visible_in_a_tall_window(board):
    board.page.set_viewport_size({"width": 400, "height": 850})
    large = board.enlarge(WALK)
    board.at(2)
    board.field.click()
    board.save_words("Обратить внимание на положение руки, когда персонаж наклоняется. Ладонь на мгновение уходит за спину, а потом оказывается перед лицом.")
    side = large.locator(".rb-side")
    expect(side).to_be_visible()
    box = side.bounding_box()
    assert box["y"] + box["height"] <= (850 - 400 * 360 / 640) / 2
    _apart(board, ".rb-card-head", ".rb-side", ".k-film-controls", ".rb-say-text", ".rb-say-row .k-btn")
    board.look("phone-remarks")


@pytest.mark.parametrize("size", [(1000, 600), (850, 420)])
def test_the_picture_he_draws_on_is_seen_in_a_low_window(board, size):
    board.page.set_viewport_size({"width": size[0], "height": size[1]})
    large = board.enlarge(WALK)
    board.at(2)
    board.draw_on()
    board.stroke((.3, .4), (.5, .4), (.5, .6), (.3, .6), (.3, .42))
    board.pull(2, 3.5)
    _apart(board, ".rb-hint", ".rb-view", ".k-film-box", ".k-film-controls", ".rb-say-text", ".rb-say-row .k-btn")
    board.look(f"low-{size[0]}")
    assert large.locator(".k-film-box").bounding_box()["height"] > size[1] * .28


@pytest.mark.parametrize("sizes", [SIZES[:3], SIZES[3:]], ids=["wide", "narrow"])
def test_it_fits_every_window(board, sizes):
    for w, h in sizes:
        board.page.set_viewport_size({"width": w, "height": h})
        large = board.enlarge(WALK)
        board.at(2)
        large.get_by_role("button", name="Участок", exact=True).click()
        board.field.fill("слова")
        _apart(board, ".rb-item-name", ".rb-view", ".k-film-controls", ".rb-acts", ".rb-scope", ".rb-what", ".rb-say-text", ".rb-say-row .k-btn")
        board.look(f"full-{w}")
        large.get_by_role("button", name="Не сохранять").click()
        board.at(2)
        board.draw_on()
        board.stroke((.3, .4), (.5, .4), (.5, .6), (.3, .6), (.3, .42))
        board.pull(2, 3.5)
        board.field.fill("слова")
        _apart(board, ".rb-hint", ".rb-view", ".k-film-box", ".k-film-controls", ".rb-acts", ".rb-scope", ".rb-what", ".rb-say-text", ".rb-say-row .k-btn")
        _apart(board, ".k-film-box", ".rb-tag", ".k-lane")
        board.look(f"mode-{w}")
        large.get_by_role("button", name="Готово", exact=True).click()
        large.get_by_role("button", name="Свернуть").click()
        expect(board.large).to_have_count(0)
