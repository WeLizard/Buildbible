"""«Лицо из видео» (V-168, V-170) in real Chromium over a real Studio with a throwaway project: a video is read into a track, a figure plays it
beside the video, the track is put right on the line of time, saved and opened again. The reader of faces is a stand-in that knows what the
drawn face of the video does.

    python -m pytest tools/e2e/face_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import importlib
import io
import json
import math
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from buildbible.extensions.media_workbench import face_track as ft  # noqa: E402
from buildbible.onboarding import jobs, services  # noqa: E402
from dossier_project import describe  # noqa: E402
from face_model import SHAPES, figure  # noqa: E402
from small_film import film  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
FPS, SECONDS, SIDE = 24, 6, 360
NAMES = [c for c in ft.ARKIT if c != "tongueOut"]

# What the face does, second by second: (smile, jaw, brows up, blink, turn of the head in degrees)
MOMENTS = [(0, 0, 0, 0, 0, 0), (.7, 0, 0, 0, 0, 0), (1.2, .95, .1, .2, 0, 4), (2.2, .95, .1, .2, 0, 6), (2.6, 0, 0, 0, 0, 0), (2.7, 0, 0, 0, 1, 0), (2.85, 0, 0, 0, 0, 0),
           (3.1, 0, .85, .9, 0, -10), (4.1, 0, .85, .9, 0, -12), (4.6, 0, 0, 0, 0, 0), (6, 0, 0, 0, 0, 0)]

DRAW = """(g, f, w, h) => {
  g.fillStyle = '#5d7686'; g.fillRect(0, 0, w, h);
  g.fillStyle = '#31404b'; g.beginPath(); g.ellipse(w / 2, h * 1.12, w * .42, h * .3, 0, 0, 7); g.fill();
  const [cx, cy, r] = f.head; g.fillStyle = '#5a3a28'; g.beginPath(); g.ellipse(cx, cy - r * .22, r * .92, r * 1.08, 0, 0, 7); g.fill();
  g.fillStyle = '#edc3a2'; g.beginPath(); g.ellipse(cx, cy, r * .8, r, 0, 0, 7); g.fill();
  const shape = (points, colour) => { g.fillStyle = colour; g.beginPath(); points.forEach(([x, y], i) => g[i ? 'lineTo' : 'moveTo'](x, y)); g.closePath(); g.fill(); };
  for (const eye of f.eyes) { shape(eye, '#fff'); }
  for (const [x, y, k] of f.pupils) { g.fillStyle = '#2b4c63'; g.beginPath(); g.ellipse(x, y, r * .06, Math.max(.6, r * .06 * k), 0, 0, 7); g.fill(); }
  shape(f.lips, '#9c3f48'); g.strokeStyle = '#4a2d1f'; g.lineWidth = r * .07; g.lineCap = 'round';
  for (const brow of f.brows) { g.beginPath(); brow.forEach(([x, y], i) => g[i ? 'lineTo' : 'moveTo'](x, y)); g.stroke(); }
}"""

WORKER = r'''
import json, sys, time
from pathlib import Path
args = sys.argv[1:]
get = lambda k: args[args.index(k) + 1]
here = Path(__file__).parent
if "--cards" in args:
    print("ERROR: лица на снимках не видно", flush=True)
    sys.exit(2)
told = json.loads((here / "seen.json").read_text(encoding="utf-8"))
n = len(told["frames"])
for i in range(0, n, 12):
    print(f"PROGRESS {i + 1} {n}", flush=True)
    while (here / "hold").exists() and i >= n // 3:
        time.sleep(.05)
if (here / "blind").exists():
    print("ERROR: лица в ролике не видно", flush=True)
    sys.exit(2)
Path(get("--out")).write_text(json.dumps({**told, "fps": float(get("--fps"))}), encoding="utf-8")
'''


def _acting(t):
    after = next(i for i, m in enumerate(MOMENTS) if m[0] >= t) or 1
    a, b = MOMENTS[after - 1], MOMENTS[after]
    k = (t - a[0]) / (b[0] - a[0])
    k = k * k * (3 - 2 * k)
    return [x + (y - x) * k for x, y in zip(a[1:], b[1:])]


def _frame(i):
    """The drawn face of a frame, and what the reader says of it."""
    smile, jaw, brow, blink, turn = _acting(i / FPS)
    tremble = .035 * math.sin(i * 2.1) + .02 * math.sin(i * 3.7)  # the reader is never quite still
    r, cx, cy = SIDE * .3, SIDE * (.5 + turn / 260), SIDE * .47
    ring = lambda x, y, a, b, n: [(cx + r * (x + a * math.cos(2 * math.pi * k / n)), cy + r * (y + b * math.sin(2 * math.pi * k / n))) for k in range(n)]  # noqa: E731
    look = turn / 90
    eyes = [ring(s * .32 + look, -.12, .15, .1 * (1 - .92 * blink), 10) for s in (-1, 1)]
    brows = [[(cx + r * (s * x + look), cy + r * (y - .16 * brow)) for x, y in ((.16, -.31), (.3, -.38), (.48, -.33))] for s in (-1, 1)]
    wide, high = .24 + .1 * smile - .05 * jaw, .035 + .2 * jaw
    lips = [(x, y - r * .16 * smile * (abs(x - cx - look * r) / (r * wide)) ** 2) for x, y in ring(look, .46 + .1 * jaw, wide, high, 16)]
    oval = [(cx + r * .8 * math.cos(2 * math.pi * k / 24), cy + r * math.sin(2 * math.pi * k / 24)) for k in range(24)]
    says = {"mouthSmileLeft": .85 * smile, "mouthSmileRight": .8 * smile, "cheekSquintLeft": .3 * smile, "cheekSquintRight": .3 * smile, "jawOpen": .7 * jaw, "browInnerUp": .7 * brow,
            "browOuterUpLeft": .6 * brow, "browOuterUpRight": .6 * brow, "eyeWideLeft": .4 * brow, "eyeWideRight": .4 * brow, "eyeBlinkLeft": .8 * blink, "eyeBlinkRight": .8 * blink}
    scores = [round(min(1, max(0, .05 + says.get(c, 0) + (tremble if c.startswith(("brow", "mouthSmile")) else 0))), 4) for c in NAMES]
    lines = [oval, *eyes, lips, *brows]
    return ({"head": [cx, cy, r], "eyes": eyes, "lips": lips, "brows": brows, "pupils": [[cx + r * (s * .32 + look * 1.3), cy - r * .12, 1 - .92 * blink] for s in (-1, 1)]},
            {"ok": 1, "s": scores, "h": [turn, 0, 0], "g": [.3 * (1 - .9 * blink), .3 * (1 - .9 * blink), .9 + .1 * smile, .5 * jaw, 1.0, .02 * smile],
             "d": [round(v / SIDE * 10000) for line in lines for point in line for v in point]})


FRAMES = [_frame(i) for i in range(FPS * SECONDS)]
DOTS = [["oval", 24, True], ["eye_l", 10, True], ["eye_r", 10, True], ["lips", 16, True], ["brow_l", 3, False], ["brow_r", 3, False]]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--mute-audio"])
        yield opened
        opened.close()


@pytest.fixture(scope="module")
def take(browser):
    return film(browser, DRAW, [drawn for drawn, _ in FRAMES], FPS, (SIDE, SIDE))


class Stand:
    def __init__(self, base, page, product, companion, project, reader):
        self.base, self.page, self.product, self.companion, self.project, self.reader = base, page, product, companion, project, reader
        self.frame = page.frame_locator(".tv-shop-frame")
        self.tabs, self.line = self.frame.locator(".fv-tab"), self.frame.get_by_role("region", name="Лента времени")
        self.source, self.head, self.strip = (self.frame.get_by_role("region", name=n) for n in ("Исходный ролик", "Лицо персонажа", "Правка и чтение"))
        self.dialog, self.video, self.feel = self.frame.locator("dialog[open]"), self.source.locator("video"), self.source.locator(".fv-feel")

    def open(self):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'face')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'face'), { project: p })", self.project)
        expect(self.source).to_be_visible(timeout=15000)

    def button(self, words, inside=None):
        return (inside or self.frame).get_by_role("button", name=words, exact=True)

    def import_film(self, name, data):
        """The video lies among the files in work, as if it had been taken there before."""
        folder = self.companion.parent / "brought"
        folder.mkdir(exist_ok=True)
        (folder / f"{name}.webm").write_bytes(data)
        return jobs.add_asset_file(self.companion, "owner", name, f"{name}.webm", folder / f"{name}.webm")["sha"]

    def read_before(self, name, data):
        """And has been read."""
        sha = self.import_film(name, data)
        done = jobs.start_job(self.companion, "owner", "face-track", {"video": f"{name}@{sha}"}, {})
        assert done["status"] == "preview", done["error"]
        return done

    def seconds(self):
        return self.video.evaluate("v => v.currentTime")

    def watch(self):
        """From now on the second of the picture on the screen is known: the clock of a video goes ahead of it, on a slow machine by several frames."""
        self.video.evaluate("""v => { const next = (now, { mediaTime }) => { v.pictured = mediaTime; v.requestVideoFrameCallback(next); };
            v.requestVideoFrameCallback(next); }""")

    def pictured(self):
        return self.video.evaluate("v => v.pictured")

    def track(self, name):
        return json.loads((self.companion / jobs.asset_state(self.companion, name)["file"]).read_text(encoding="utf-8"))

    def shoot(self, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


@pytest.fixture
def stand(browser, tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    (tmp_path / "face.task").write_bytes(b"model")
    reader = tmp_path / "reader"
    reader.mkdir()
    (reader / "face_worker.py").write_text(WORKER, encoding="utf-8")
    (reader / "seen.json").write_text(json.dumps({"fps": FPS, "size": [SIDE, SIDE], "channels": NAMES, "geometry": ["lid_l", "lid_r", "mouth_w", "lip_gap", "cheek_w", "corner"],
                                                  "dots": DOTS, "frames": [said for _, said in FRAMES]}), encoding="utf-8")
    services.set_runtime(state, "face", {"model": str(tmp_path / "face.task"), "python": sys.executable})
    jobs.load_operations(state)
    face, media = (importlib.import_module(f"buildbible.extensions.workbench.{name}") for name in ("face", "media"))
    monkeypatch.setattr(face, "WORKER", reader / "face_worker.py")
    monkeypatch.setattr(media, "_decoder", lambda: ["decoder-not-used"])
    monkeypatch.setattr(media, "_prober", lambda: None)
    monkeypatch.setattr(media, "sound_inside", lambda video, work: "")
    figures = figure()
    files = {"AGENTS.md": b"Rules.\n", "data/hero/actor.json": json.dumps({"id": "hero:actor", "card": "art/actor/card.json"}).encode(), "art/actor/card.json": json.dumps({"name": "Актёр"}).encode(), "art/actor/models/actor.glb": figures,
             "art/plain/models/plain.glb": (Path(face.__file__).parents[1] / "motion_studio/ui/figures/man.glb").read_bytes()}
    product, companion = tmp_path / "product", tmp_path / "companion"
    before = {rel: data for rel, data in files.items()}
    with running(state) as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        describe(companion)
        yield Stand(studio[1], page, product, companion, project, reader)
        after = {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()}
        assert {k: v for k, v in after.items() if not k.endswith("take.webm")} == before, "the project itself is never written to"


def _shown(stand, name):
    expect(stand.head.locator(".fv-who")).to_contain_text(name, timeout=30000)
    expect(stand.head.locator(".fv-plays")).to_be_visible(timeout=30000)


def test_a_video_becomes_a_track_and_the_figure_plays_it(stand, take):
    stand.import_film("smile", take)
    stand.open()
    expect(stand.source).to_contain_text("Нужен ролик")
    stand.shoot("empty")
    stand.button("Загрузить ролик", stand.frame.locator(".fv-tabs")).click()
    expect(stand.dialog).to_contain_text("smile.webm")
    stand.shoot("picker")
    stand.dialog.get_by_role("button", name=re.compile("smile")).click()
    expect(stand.tabs).to_have_count(1)
    expect(stand.source.locator(".fv-chip")).to_contain_text("360")
    expect(stand.line).to_contain_text("Здесь встанут")
    (stand.reader / "hold").touch()
    stand.button("Сделать дорожку").click()
    expect(stand.strip).to_contain_text(re.compile("кадр"), timeout=20000)
    expect(stand.tabs).to_contain_text("читаю")
    stand.shoot("reading")
    (stand.reader / "hold").unlink()
    expect(stand.line.locator(".fv-row[data-id=brows] .fv-dot").first).to_be_visible(timeout=20000)
    _shown(stand, "Актёр")
    expect(stand.head.locator(".fv-plays")).to_contain_text(f"{len(SHAPES)}")
    expect(stand.button("Сохранить дорожку в проект")).to_be_visible()


def _saved(stand, name):
    """The words of a hidden mark are still its words: it is looked at, too."""
    mark = stand.head.locator(".k-held")
    expect(mark).to_be_visible()
    expect(mark).to_have_text(f"В проекте: {name}")


def _until(true, words, seconds=8):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, words
        time.sleep(.05)


def _look(stand, second):
    """The page is taken to a moment of the video; the picture of the head at it."""
    stand.line.locator(".fv-axis").click(position={"x": stand.line.locator(".fv-axis").bounding_box()["width"] * second / SECONDS, "y": 12})
    stand.page.wait_for_function("t => Math.abs(document.querySelector('.tv-shop-frame').contentDocument.querySelector('.fv-source video').currentTime - t) < .06", arg=second)
    stand.page.wait_for_timeout(250)
    return np.asarray(Image.open(io.BytesIO(stand.head.locator(".k-model-stage").screenshot())).convert("L"), float)


def _refresh(stand):
    """The list is read anew by the button of the Studio."""
    with stand.page.expect_response(lambda r: "/tools/face/action" in r.url and "shelf" in (r.request.post_data or "")):
        stand.page.locator('[data-act="refresh"]').first.click()
    stand.page.wait_for_timeout(250)


def _row(stand, part):
    return stand.line.locator(f".fv-row[data-id={part}]")


def _opened(stand, take, name="smile"):
    done = stand.read_before(name, take)
    stand.open()
    expect(stand.tabs).to_have_count(1)
    _shown(stand, "Актёр")
    return done


def test_the_first_of_a_half_read_list_gives_way_to_the_first_of_the_whole_one(stand, take):
    """After a restart the models are read anew: until then the list has neither its names nor its order."""
    stand.read_before("smile", take)
    jobs.add_asset_file(stand.companion, "owner", "old", "old.glb", stand.product / "art/actor/models/actor.glb")
    told = []

    def heads(route):
        if (route.request.post_data_json or {}).get("action") != "heads":
            return route.continue_()
        answer = route.fetch()
        said = answer.json()
        listed = said if "faces" in said else said["result"]
        if not told and len(listed["faces"]) == 2:
            listed.update(later=True, faces=[{**f, "name": f["path"].split("/")[-1]} for f in reversed(listed["faces"])])
        if len(listed["faces"]) == 2:
            told.append([f["name"] for f in listed["faces"]])
        route.fulfill(response=answer, json=said)

    stand.page.route("**/api/workbench/tools/face/action*", heads)
    stand.open()
    _shown(stand, "old.glb")
    _shown(stand, "Актёр")
    assert told == [["old.glb", "actor.glb"], ["Актёр", "old"]]
    stand.head.locator(".fv-who").click()
    stand.dialog.locator(".fv-face").filter(has_text="old").click()
    _shown(stand, "old")
    stand.page.locator('[data-act="refresh"]:visible').click()
    _until(lambda: stand.frame.locator(".fv-who").inner_text().strip() == "old", "whom he chose stays")


def test_the_video_the_head_and_the_line_go_together(stand, take):
    _opened(stand, take)
    stand.shoot("ready")
    calm = _look(stand, .3)
    expect(stand.feel).to_be_hidden()
    smile = _look(stand, 1.7)
    stand.shoot("smile")
    expect(stand.feel).to_contain_text("%")
    assert np.abs(smile - calm).mean() > .3, "the face of the figure has changed"
    points = stand.source.locator(".fv-points")
    expect(points).to_be_visible()
    stand.button("Точки").click()
    expect(points).to_be_hidden()
    expect(stand.button("Точки")).to_have_attribute("aria-pressed", "false")
    at = stand.seconds()
    stand.watch()
    stand.source.locator("h2").click()
    stand.page.keyboard.press("ArrowRight")
    _until(lambda: stand.seconds() > at + .02, "an arrow goes one frame on")
    assert stand.seconds() < at + .06, "one frame, not a second"
    stand.page.keyboard.press("Space")
    # played until the picture has gone on: a busy machine shows one frame while the clock runs half a second ahead
    _until(lambda: stand.seconds() > at + .5 and (stand.pictured() or 0) > at + .3, "the space bar plays, and the picture goes on")
    stand.page.keyboard.press("Space")
    x = lambda: float(stand.line.locator(".fv-playhead").evaluate("n => n.style.getPropertyValue('--x')"))  # noqa: E731
    expect(stand.video).to_have_js_property("paused", True)
    _until(lambda: abs(x() * SECONDS - stand.pictured()) < .02, "the mark on the line stands at the picture that is shown")
    assert stand.pictured() > at + .3, "the picture has gone on"


def _slide(place, name, value):
    place.get_by_role("slider", name=name, exact=True).fill(str(value))


def test_the_changes_are_seen_undone_and_saved(stand, take):
    _opened(stand, take)
    undo, redo = stand.button("Отменить"), stand.button("Вернуть")
    expect(undo).to_be_disabled()
    _slide(stand.strip, "Приглушить дрожь", .6)
    _slide(stand.strip, "Усилить эмоцию", 1.5)
    expect(stand.strip).to_contain_text("60 %")
    expect(stand.strip).to_contain_text("1,5×")
    _row(stand, "brows").get_by_role("button", name="Брови: сделать спокойными").click()
    expect(_row(stand, "brows")).to_have_attribute("data-off", "")
    expect(_row(stand, "brows").locator(".fv-dot")).to_have_count(0)
    undo.click()
    expect(_row(stand, "brows").locator(".fv-dot").first).to_be_visible()
    redo.click()
    expect(_row(stand, "brows")).to_have_attribute("data-off", "")
    stand.button("Сохранить дорожку в проект").click()
    _saved(stand, "smile-face")
    expect(stand.tabs.locator(".fv-mark")).to_have_count(0)
    kept = stand.track("smile-face")
    assert kept["edit"]["calm"] == .6 and kept["edit"]["gain"] == 1.5 and kept["edit"]["off"] == ["brows"]
    brow = kept["channels"].index("browInnerUp")
    assert max(kept["data"][brow::len(kept["channels"])]) == 0
    assert max(kept["data"][kept["channels"].index("mouthSmileLeft")::len(kept["channels"])]) > .9
    # opened again, it goes on from the same place: every change can still be taken back
    stand.page.reload()
    stand.open()
    expect(stand.strip).to_contain_text("60 %", timeout=15000)
    expect(_row(stand, "brows")).to_have_attribute("data-off", "")
    stand.button("Как прочитано").click()
    expect(_row(stand, "brows").locator(".fv-dot").first).to_be_visible()
    # not saved, and not lost when the page is left
    stand.page.reload()
    stand.open()
    expect(stand.tabs.locator(".fv-mark")).to_have_count(1, timeout=15000)
    expect(stand.strip).to_contain_text("1×")
    stand.button("Сохранить дорожку").click()
    _saved(stand, "smile-face")
    assert max(stand.track("smile-face")["data"][brow::len(kept["channels"])]) > .5


def test_a_key_is_put_dragged_and_removed(stand, take):
    _opened(stand, take)
    _look(stand, 1.7)
    stand.button("Править ключ руками").click()
    editor = stand.line.locator(".fv-editor")
    expect(editor).to_be_visible()
    # the whole of the opened row comes into sight by itself: nobody drags what is below the edge of the window
    _until(lambda: (lambda b: b["y"] + b["height"])(editor.bounding_box()) <= 900, "the curves are in sight")
    expect(stand.line.get_by_role("button", name=re.compile("^Рот"), expanded=True)).to_be_visible()  # the part that moves most just now
    expect(stand.head.locator(".k-model-stage")).to_be_in_viewport()
    smile = editor.locator(".fv-channel[data-id=mouthSmileLeft]")
    smile.click()
    before = float(smile.locator("b").inner_text().split()[0])
    editor.get_by_role("slider").first.fill("0.2")
    expect(smile.locator("b")).to_have_text("20 %")
    assert before > 60
    key = editor.locator(".fv-keys .fv-dot")
    expect(key).to_have_count(1)
    stand.shoot("key")
    box = key.bounding_box()
    stand.page.mouse.move(box["x"] + 6, box["y"] + 6)
    stand.page.mouse.down()
    stand.page.mouse.move(box["x"] + 60, box["y"] - 40, steps=6)
    stand.page.mouse.up()
    expect(key).to_have_count(1)
    gone = lambda: (lambda b: (b["x"] - box["x"], b["y"] - box["y"]))(key.bounding_box())  # noqa: E731
    _until(lambda: abs(gone()[0] - 54) < 8 and abs(gone()[1] + 46) < 8, "the key has gone after the pointer")
    expect(key).to_be_focused()
    stand.page.keyboard.press("ArrowUp")
    expect(key).to_have_count(1)
    stand.page.keyboard.press("Delete")
    expect(key).to_have_count(0)
    stand.page.keyboard.press("Control+z")
    expect(key).to_have_count(1)
    stand.button("Править ключ руками").click()
    expect(editor).to_have_count(0)
    expect(_row(stand, "mouth").locator(".fv-dot.is-key")).to_have_count(1)


def test_a_slider_and_a_key_follow_the_mouse_to_the_end(stand, take):
    """By a real mouse held down: the line is drawn anew at every move, and nothing may fall out of the hand."""
    _opened(stand, take)
    _look(stand, 1)
    stand.button("Править ключ руками").click()
    editor, mouse = stand.line.locator(".fv-editor"), stand.page.mouse
    smile = editor.locator(".fv-channel[data-id=mouthSmileLeft]")
    _until(lambda: (lambda b: b["y"] + b["height"])(editor.bounding_box()) <= 900, "the curves are in sight")
    smile.click()
    strength = editor.get_by_role("slider").first
    box = strength.bounding_box()
    at = lambda share: box["x"] + 8 + (box["width"] - 16) * share  # noqa: E731
    mouse.move(at(.1), box["y"] + box["height"] / 2)
    mouse.down()
    for share in (.3, .5, .7, .9):
        mouse.move(at(share), box["y"] + box["height"] / 2, steps=4)
        stand.page.wait_for_timeout(60)
        _until(lambda: abs(float(strength.input_value()) - share) < .06, f"the slider has stopped on the way at {strength.input_value()}")
    mouse.up()
    assert abs(float(smile.locator("b").inner_text().split()[0]) - 90) <= 6
    keys = editor.locator(".fv-keys .fv-dot")
    expect(keys).to_have_count(1)
    _look(stand, 1.5)
    strength.fill("0.4")
    expect(keys).to_have_count(2)
    at_first = min(keys.evaluate_all("all => all.map(k => k.getBoundingClientRect().x)"))   # the points are drawn anew: all of them in one look
    # the first one goes over the second and beyond it, the mouse leaves the field on the way
    first, second = (keys.nth(n).bounding_box() for n in (0, 1))
    mouse.move(first["x"] + 6, first["y"] + 6)
    mouse.down()
    mouse.move(second["x"] + 6, second["y"] + 6, steps=8)
    mouse.move(second["x"] + 60, second["y"] - 260, steps=8)
    stand.page.wait_for_timeout(120)
    mouse.move(second["x"] + 90, second["y"] + 20, steps=4)
    mouse.up()
    expect(keys).to_have_count(2)
    left = sorted(k.bounding_box()["x"] for k in keys.all())
    assert abs(left[0] - second["x"]) < 3 and abs(left[1] - second["x"] - 84) < 10, "the one that was passed over stands where it stood"
    stand.page.mouse.move(400, 300)
    stand.page.keyboard.press("Control+z")
    expect(keys).to_have_count(2)
    _until(lambda: abs(min(keys.evaluate_all("all => all.map(k => k.getBoundingClientRect().x)")) - at_first) < 3, "one dragging is taken back at once")


def test_changes_outlive_a_new_reading_and_another_video(stand, take):
    done = _opened(stand, take)
    film = done["inputs"]["video"]
    other = stand.import_film("other", take)
    jobs.start_job(stand.companion, "owner", "face-track", {"video": f"other@{other}"}, {})
    _refresh(stand)
    expect(stand.tabs).to_have_count(2)
    stand.tabs.filter(has_text="smile").click()
    expect(stand.strip.get_by_role("slider").first).to_be_enabled()
    _slide(stand.strip, "Усилить эмоцию", 1.5)
    stand.tabs.filter(has_text="other").click()
    expect(stand.strip).to_contain_text("1×")
    jobs.start_job(stand.companion, "agent:x", "face-track", {"video": f"{film['asset']}@{film['sha']}"}, {})
    _refresh(stand)
    stand.tabs.filter(has_text="smile").click()
    expect(stand.strip).to_contain_text("1,5×")
    stand.button("Сохранить дорожку в проект").click()
    _saved(stand, "smile-face")
    assert stand.track("smile-face")["edit"]["gain"] == 1.5


def test_what_an_agent_has_read_is_shown_without_opening_anew(stand, take):
    sha = stand.import_film("smile", take)
    stand.open()
    stand.button("Загрузить ролик").first.click()
    stand.dialog.get_by_role("button", name=re.compile("^smile")).first.click()
    expect(stand.tabs).to_have_count(1)
    expect(stand.button("Сделать дорожку")).to_be_visible()
    jobs.start_job(stand.companion, "agent:x", "face-track", {"video": f"smile@{sha}"}, {})
    _refresh(stand)
    expect(stand.strip.get_by_role("slider").first).to_be_enabled()
    expect(stand.button("Сохранить дорожку в проект")).to_be_visible()


def test_the_live_capture_does_not_wait_for_ever(stand, take):
    held, waits = [], [True]
    stand.page.route("**/api/workbench/tools/face/action*", lambda route: held.append(route) if waits else route.continue_())
    stand.open()
    stand.page.locator(".tv-mode[data-mode=live]").click()
    live = stand.frame.locator(".fv-live")
    expect(live).to_contain_text("Читаю, что установлено")
    waits.clear()
    for route in held:
        route.continue_()
    expect(live).not_to_contain_text("Читаю, что установлено")
    assert live.locator("iframe").count() or "не собран" in live.inner_text()


def test_live_capture_controls_in_the_studio(stand, monkeypatch):
    # The shell and channel meters work without the optional camera runtime in CI.
    from buildbible.extensions.workbench import face_capture

    monkeypatch.setattr(face_capture, "page_ready", lambda state: True)
    stand.open()
    stand.page.locator(".tv-mode[data-mode=live]").click()
    frame = stand.frame.frame_locator(".fv-live iframe")
    controls = frame.locator(".fc-channels-controls")
    expect(frame.get_by_role("button", name="Включить камеру")).to_be_visible(timeout=15000)
    expect(frame.locator(".fc-channel-row")).to_have_count(52)
    expect(frame.get_by_role("button", name="Сохранить дубль в проект")).to_be_disabled()
    assert frame.locator(".capture").evaluate("el => getComputedStyle(el).getPropertyValue('--sheet').trim() !== ''")
    for width in (1600, 1100, 440):
        stand.page.set_viewport_size({"width": width, "height": 1000})
        expect(controls).to_be_visible()
        assert controls.evaluate("""el => {
            const doc = el.ownerDocument.documentElement;
            return doc.scrollWidth <= doc.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1;
        }""")
        stand.shoot(f"live-{width}")
    frame.get_by_role("button", name="68 OpenXR", exact=True).click()
    expect(frame.locator(".fc-channel-row")).to_have_count(68)
    frame.locator(".fc-channel-row").first.click()
    expect(frame.locator("dialog[open]")).to_contain_text("/XR/W")
    frame.locator("dialog[open]").get_by_role("button", name="Закрыть").click()
    frame.get_by_role("button", name="52 ARKit", exact=True).click()
    frame.get_by_role("button", name="Закрыть график").click()
    expect(frame.locator(".osc-panel")).to_have_count(0)
    frame.get_by_role("button", name="График OSC").click()
    expect(frame.locator(".osc-panel")).to_be_visible()


def test_the_line_comes_nearer_and_goes(stand, take):
    _opened(stand, take)
    whole = _row(stand, "mouth").locator(".fv-span").first.bounding_box()["width"]
    stand.button("Приблизить").click()
    stand.button("Приблизить").click()
    _until(lambda: _row(stand, "mouth").locator(".fv-span").first.bounding_box()["width"] > whole * 1.5, "the line comes nearer")
    pan = stand.line.get_by_role("slider", name="Какая часть времени видна")
    expect(pan).to_be_visible()
    first = stand.line.locator(".fv-axis span").first.inner_text()
    pan.fill("1")
    expect(stand.line.locator(".fv-axis span").first).not_to_have_text(first)
    stand.shoot("near")
    for _ in range(4):
        stand.button("Показать больше времени").click()
    expect(pan).to_be_hidden()


def _told(stand, change):
    """What the reader says of the video is changed: ``change(frames)``."""
    seen = json.loads((stand.reader / "seen.json").read_text(encoding="utf-8"))
    change(seen["frames"])
    (stand.reader / "seen.json").write_text(json.dumps(seen), encoding="utf-8")


def test_the_page_says_where_the_face_was_not_seen(stand, take):
    def hide(frames):
        for a, b in ((60, 78), (110, 114), (120, 121)):  # a turned head, a hand; one lost picture is nothing to speak of
            frames[a:b] = [{"ok": 0, "s": None, "h": None, "g": None, "d": None}] * (b - a)
    _told(stand, hide)
    _opened(stand, take)
    lost = stand.source.locator(".fv-lost")
    expect(lost).to_have_text("Не видно лица: 0,9 с")
    expect(_row(stand, "mouth").locator(".fv-blind")).to_have_count(2)
    lost.click()
    _until(lambda: abs(stand.seconds() - 60 / FPS) < .05, "the first press goes to the first such place")
    expect(stand.feel).to_have_text("Лица не видно")
    stand.shoot("unseen")
    lost.click()
    _until(lambda: abs(stand.seconds() - 110 / FPS) < .05, "the next one to the next")
    lost.click()
    _until(lambda: abs(stand.seconds() - 60 / FPS) < .05, "after the last comes the first")
    _look(stand, 5.4)
    expect(stand.feel).not_to_have_text("Лица не видно")


def test_a_video_without_a_face_says_so(stand, take):
    stand.import_film("wall", take)
    (stand.reader / "blind").touch()
    stand.open()
    stand.button("Загрузить ролик", stand.frame.locator(".fv-tabs")).click()
    stand.dialog.get_by_role("button", name=re.compile("wall")).click()
    stand.button("Сделать дорожку").click()
    expect(stand.strip).to_contain_text("лица в ролике не видно", timeout=20000)
    stand.shoot("blind")
    expect(stand.button("Сохранить дорожку в проект")).to_be_hidden()
    (stand.reader / "blind").unlink()
    stand.button("Сделать дорожку").click()
    expect(_row(stand, "brows").locator(".fv-dot").first).to_be_visible(timeout=20000)
    expect(stand.strip).not_to_contain_text("лица в ролике не видно")


def test_a_track_without_a_video_is_played_by_a_clock(stand, take):
    done = stand.read_before("smile", take)
    track = json.loads((stand.companion / "jobs" / done["id"] / done["outputs"]["track"]["file"]).read_text(encoding="utf-8"))
    track.pop("of", None)
    track["source"] = "camera"
    brought = stand.companion.parent / "brought" / "live.face.json"
    brought.write_text(json.dumps(track), encoding="utf-8")
    jobs.add_asset_file(stand.companion, "owner", "live-take", "live.face.json", brought)
    stand.open()
    expect(stand.tabs).to_have_count(2)
    stand.tabs.filter(has_text="live-take").click()
    _shown(stand, "Актёр")
    expect(stand.video).to_have_count(0)
    expect(stand.button("Прочитать заново")).to_be_hidden()
    x = lambda: float(stand.line.locator(".fv-playhead").evaluate("n => n.style.getPropertyValue('--x')"))  # noqa: E731
    stand.button("Смотреть (пробел)", stand.source).click()
    _until(lambda: x() * SECONDS > .8, "the clock goes")
    stand.shoot("alone")
    _slide(stand.strip, "Усилить эмоцию", 1.4)
    stand.button("Сохранить дорожку").click()
    _saved(stand, "live-take")
    assert stand.track("live-take")["edit"]["gain"] == 1.4


@pytest.mark.parametrize("seen", [False, True], ids=["unknown", "after a refresh"])
def test_somebody_elses_save_is_not_overwritten(stand, take, seen):
    _opened(stand, take)
    stand.button("Сохранить дорожку в проект").click()
    _saved(stand, "smile-face")
    kept = jobs.asset_state(stand.companion, "smile-face")
    tool = importlib.import_module("buildbible.extensions.workbench.face_tool")
    _slide(stand.strip, "Усилить эмоцию", 1.5)
    tool.save(stand.companion, "agent:sample", f"asset:smile-face@{kept['sha']}", {"calm": .4})
    if seen:   # the list knows of that save, but he still looks at the track from before it
        _refresh(stand)
    stand.button("Сохранить дорожку").click()
    told = stand.frame.locator(".fv-said")
    expect(told).to_contain_text("успели сохранить заново")
    assert stand.track("smile-face")["edit"]["calm"] == .4 and stand.track("smile-face")["edit"]["gain"] == 1
    stand.button("Открыть сохранённую", told).click()
    expect(stand.strip).to_contain_text("40 %")
    expect(stand.strip).to_contain_text("1×")
    expect(told).to_be_hidden()


def test_a_saved_track_goes_into_the_card_of_the_character(stand, take):
    _opened(stand, take)
    into = stand.button("В карточку вещи")
    expect(into).to_be_hidden()
    stand.button("Сохранить дорожку в проект").click()
    into.click()
    window = stand.page.locator("dialog.pk-dialog")
    expect(window.locator(".pk-file:not(.off)")).to_have_count(1)
    expect(window.locator("textarea")).to_have_value("Мимика: smile.webm")
    stand.shoot("card")


def test_the_profile_of_a_face_is_made_and_goes_with_the_reading(stand, take):
    stand.import_film("range", take)
    _opened(stand, take)
    stand.strip.locator(".fv-profile-of").click()
    make = stand.button("Сделать профиль", stand.dialog)
    expect(stand.dialog).to_contain_text("Выберите хотя бы один дубль")
    stand.dialog.locator(".fv-take", has_text="range").click()
    expect(stand.dialog).to_contain_text("дубль 1")
    stand.dialog.get_by_role("textbox", name="Чьё это лицо").fill("Sample")
    stand.shoot("profile")
    make.click()
    row = stand.dialog.get_by_role("button", name=re.compile("^sample"))
    expect(row).to_have_attribute("aria-pressed", "true", timeout=30000)
    expect(row).to_contain_text("усилено")
    stand.page.keyboard.press("Escape")
    expect(stand.strip.locator(".fv-profile-of")).to_have_text("Профиль: sample")
    stand.button("Прочитать заново").click()
    last = lambda: jobs.list_jobs(stand.companion, 5, operation="face-track")[0]  # noqa: E731
    _until(lambda: last()["status"] == "preview" and last()["inputs"].get("profile"), "read by the profile", 20)
    assert last()["inputs"]["profile"]["asset"].startswith("face-profile-")


@pytest.mark.parametrize("width,height", SIZES)
def test_the_page_at_every_size(stand, take, width, height):
    stand.page.set_viewport_size({"width": width, "height": height})
    _opened(stand, take)
    _look(stand, 3.5) if width > 860 else None
    inner = stand.frame.locator("html")
    assert inner.evaluate("n => n.scrollWidth - n.clientWidth") <= 0, "nothing sticks out sideways"
    if width >= 1440:
        bottom = _row(stand, "head").bounding_box()
        assert bottom["y"] + bottom["height"] <= height, "the whole line of time is in sight without a scroll"
    stand.page.wait_for_timeout(300)
    stand.shoot(f"size-{width}")
    assert not edge_flaws(stand.page)
    inner.evaluate("n => n.ownerDocument.scrollingElement.scrollTo(0, 1e5)")
    stand.page.wait_for_timeout(200)
    stand.shoot(f"size-{width}-low")
