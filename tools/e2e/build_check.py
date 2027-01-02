"""The build of a character (V-143, BB-54) in real Chromium over a real Studio with a throwaway project and the real operations: a person moves
a head on its body with the mouse, tries a face, puts right a point of it, watches the character walk, and takes the file for a game.

    python -m pytest tools/e2e/build_check.py -q -p no:cacheprovider

The film of a show is staged in earnest, but a moving test picture of the same length stands in for what the camera sees: without a video card
it is filmed for a quarter of an hour. The camera has its own checks: tests/test_film_camera.mjs and tools/e2e/motion_film_check.py.
BUILDBIBLE_SHOTS — a folder: every stage is also photographed there.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

import character_model as figure  # noqa: E402
from buildbible.extensions.character import mesh  # noqa: E402
from buildbible.extensions.dossier import build  # noqa: E402
from buildbible.extensions.workbench import motion_film  # noqa: E402
from buildbible.onboarding import conveyor, jobs, packages  # noqa: E402
from dossier_project import describe, project_files  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")
SIDEWAYS = "n => n.scrollWidth - n.clientWidth"
LONG = 60_000
FILM = 240_000          # the scene of a film is staged in earnest, and on a busy machine that is a matter of minutes

# How long the machine takes is not what is checked here: another program may hold the processor.
pytestmark = pytest.mark.timeout(900)
expect.set_options(timeout=30_000)


class Stand:
    """The page of the build of one character, and the companion behind it."""

    def __init__(self, page, companion, project, thing):
        self.page, self.companion, self.project, self.thing = page, companion, project, thing
        self.frame = page.frame_locator(".tv-shop-frame")

    def asset(self, name, path):
        return f"{name}@{jobs.add_asset_bytes(self.companion, 'owner', name, f'{name}.glb', path.read_bytes())['sha']}"

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def stage(self, words):
        self.frame.locator(".bd-step", has_text=words).click()
        expect(self.frame.locator(".bd-step[aria-current]")).to_contain_text(words)

    def takes(self, cell):
        return build.read(self.companion, self.thing)["cells"][cell]["takes"]

    def made(self, many):
        """So many takes lie in the row, and the last one waits for a word."""
        expect(self.frame.locator(".bd-take")).to_have_count(many, timeout=LONG)
        expect(self.frame.locator(".bd-right .bd-badge")).to_have_text("Ждёт оценки", timeout=LONG)

    def shot(self, name):
        if SHOTS:
            self.page.screenshot(path=Path(SHOTS) / f"build-{name}.png")

    def look(self):
        """What the window with the model shows now, as bytes."""
        self.page.wait_for_timeout(250)
        return self.frame.locator(".k-model-canvas").screenshot()

    def fits(self, name):
        """At every width the owner keeps the Studio in nothing goes past the edge."""
        for w, h in SIZES:
            self.page.set_viewport_size({"width": w, "height": h})
            self.page.wait_for_timeout(350)
            assert self.frame.locator("html").evaluate(SIDEWAYS) <= 0, f"{name}, {w}"
            assert not edge_flaws(self.page), f"{name}, {w}"
            self.shot(f"{name}-{w}")
        self.page.set_viewport_size({"width": 1440, "height": 900})


def _instead_of_the_camera(inputs, params, out, state):
    long, (w, h) = json.loads((out / "plan.json").read_text(encoding="utf-8"))["seconds"], (360, 640)
    subprocess.run([motion_film.binaries()[0], "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={params.fps}:d={long}", "-pix_fmt", "yuv420p", "-c:v", "libx264",
                    "-preset", "ultrafast", str(out / "film.mp4")], check=True)
    (out / "report.json").write_text(json.dumps({"width": w, "height": h}), encoding="utf-8")
    return {"film": out / "film.mp4", "report": out / "report.json"}


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(motion_film, "shoot", _instead_of_the_camera)
        patch.setattr(motion_film, "problem", lambda state: None)
        with running(tmp_path_factory.mktemp("state")) as here:
            yield here


@pytest.fixture
def stand(studio, tmp_path):
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] if os.environ.get("CI") else [])
        with owner_page(browser, studio, tmp_path / "product", tmp_path / "companion", {"AGENTS.md": b"Rules.\n", **project_files()}) as (page, project):
            companion = tmp_path / "companion"
            describe(companion)
            thing = next(t["id"] for t in conveyor.state(companion)["things"] if t["name"] == "Кот")
            here = Stand(page, companion, project, thing)
            here.folder = tmp_path
            yield here
        browser.close()


def _open(stand, name="Кот"):
    page, frame = stand.page, stand.frame
    page.reload()
    open_project(page, stand.project)
    page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'dossier')")
    page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'dossier'), { project: p })", stand.project)
    frame.locator(".ds-card:visible, .bd-body:visible").first.wait_for()        # it opens where he has left it
    if not (frame.locator(".bd-body").is_visible() and name in frame.locator(".bd-head h1").inner_text()):
        _shelf(stand)
        _board(stand, name)


def _shelf(stand):
    """Back from the board, and from the card, to all the cards."""
    for back in (".bd-head .k-back", ".ds-back"):
        if stand.frame.locator(back).is_visible():
            stand.frame.locator(back).click()
    expect(stand.frame.locator(".ds-card").first).to_be_visible()


def _board(stand, name):
    frame = stand.frame
    frame.locator(".ds-card").filter(has=frame.get_by_text(name, exact=True)).click()
    stand.button("Собрать персонажа").click()
    expect(frame.locator(".bd-body")).to_be_visible()
    expect(frame.locator(".bd-head h1")).to_contain_text(name)


def _other(a, b):
    """How much of the picture is another: the share of its points that differ enough to be seen. The edge is left out: the page stands there
    on a part of a point, and the edge of the window is mixed with what is behind it."""
    one, two = (figure.np.asarray(Image.open(BytesIO(x)).convert("RGB"), int)[4:-4, 4:-4] for x in (a, b))
    return float((abs(one - two).max(2) > 12).mean())


def _near(a, b, far=2.5):
    assert all(abs(a[k] - b[k]) <= far for k in ("x", "y", "width", "height")), (a, b)


def test_a_head_is_moved_by_the_mouse_and_sits_just_there_when_it_is_made(stand):
    at, faces = figure.trunk(2.0, low=.735)
    body, head = figure.write(stand.folder / "body.glb", figure.parts(tail=False)), figure.write(stand.folder / "head.glb", [(at, faces, None)], way=figure.np.eye(3) * 6, shift=(1, 2, 3))
    build.give(stand.companion, "owner", stand.thing, "model-body", stand.asset("telo", body))
    build.give(stand.companion, "owner", stand.thing, "model-head", stand.asset("golova", head))
    _open(stand)
    frame = stand.frame
    stand.stage("Сборка")
    stand.button("Посадить голову").click()
    stand.made(1)
    sliders, grip, side = frame.locator(".bd-seat .k-said"), frame.locator('.bd-join-half[data-side="front"] .bd-join-head'), frame.locator('.bd-join-half[data-side="side"] .bd-join-head')
    expect(sliders).to_have_count(6, timeout=LONG)
    assert sliders.all_inner_texts() == ["100 %", "0 см", "0 см", "0 см", "0°", "0°"]
    expect(stand.button("Принять посадку")).to_be_visible()
    expect(stand.button("Посадить так")).to_be_hidden()
    expect(frame.locator(".bd-level b")).to_have_text([re.compile("^Макушка 70 см$"), re.compile("^Шея 5")])      # 0,7 m in the card
    was, wide = grip.bounding_box(), side.bounding_box()

    # to the right and up with the mouse; from the side it goes up as well and not forward
    x, y = was["x"] + was["width"] / 2, was["y"] + was["height"] / 2
    stand.page.mouse.move(x, y)
    stand.page.mouse.down()
    stand.page.mouse.move(x + 12, y - 8, steps=3)
    stand.page.mouse.move(x + 24, y - 14, steps=3)
    stand.page.mouse.up()
    now = grip.bounding_box()
    _near(now, {**was, "x": was["x"] + 24, "y": was["y"] - 14})
    _near(side.bounding_box(), {**wide, "y": wide["y"] - 14})
    # and forward by the keys, in the look from the side: it looks to the left
    side.press("Shift+ArrowLeft")
    assert side.bounding_box()["x"] < wide["x"] - 5
    said = sliders.all_inner_texts()
    assert all(re.match(r"\+\d", w) for w in said[1:4]) and said[0] == "100 %"
    expect(stand.button("Принять посадку")).to_be_hidden()
    stand.shot("join-moved")

    # the take is made where he has put it
    top = lambda: float(re.search(r"[\d,]+", frame.locator(".bd-level b").first.inner_text())[0].replace(",", "."))  # noqa: E731
    front, aside, crown = grip.bounding_box(), side.bounding_box(), top()
    assert crown > 71
    stand.button("Посадить так").click()
    stand.made(2)
    expect(sliders).to_have_count(6, timeout=LONG)
    expect(stand.button("Посадить так")).to_be_hidden()
    assert sliders.all_inner_texts() == said and stand.takes("join")[-1]["params"]["up"] > 0
    stand.page.wait_for_timeout(500)
    # the neck is cut elsewhere now, so the frames differ in height: the head itself is as wide, as high and as far to the side
    now_front, now_side = grip.bounding_box(), side.bounding_box()
    k = now_front["width"] / front["width"]
    middle = frame.locator('.bd-join-half[data-side="front"]').bounding_box()
    centre = middle["x"] + middle["width"] / 2
    assert .95 < k < 1.05 and abs(top() - crown) < .3 and abs(now_side["width"] / k - aside["width"]) < 3, (k, top(), crown)
    assert abs((now_front["x"] + now_front["width"] / 2 - centre) / k - (front["x"] + front["width"] / 2 - centre)) < 3

    # put back, and only then it may be accepted
    frame.get_by_label("Размер", exact=True).fill("1.2")
    expect(stand.button("Посадить так")).to_be_visible()
    stand.button("Вернуть, как было").click()
    expect(stand.button("Посадить так")).to_be_hidden()
    assert sliders.all_inner_texts() == said
    frame.locator('.bd-layer[data-id="head"]').click()
    expect(grip).to_be_hidden()
    frame.locator('.bd-layer[data-id="head"]').click()
    stand.button("Со всех сторон").click()
    expect(frame.locator(".bd-join")).to_be_hidden()
    stand.button("Спереди и сбоку").click()
    stand.fits("join")
    stand.button("Принять посадку").click()
    expect(frame.locator(".bd-right .bd-badge")).to_have_text("Принято")
    assert stand.takes("join")[-1]["status"] == "approved"


def _still(stand, dots):
    """Every one of these points is seen and has come to its place: the camera goes there in its own time, and longer on a busy machine."""
    was, calm = None, 0
    for _ in range(300):
        stand.frame.locator("html").evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")   # what has just been done is drawn: a slow machine draws a few pictures in a second
        now = [d.bounding_box() for d in dots]
        calm = calm + 1 if None not in now and now == was else 0
        if calm == 3:
            return
        was = now
        stand.page.wait_for_timeout(100)
    raise AssertionError(f"the points have not come to rest: {was}")


def _face(stand, clip=True):
    """The stage of the face with its first take."""
    build.set_input(stand.companion, "owner", stand.thing, "rigged", stand.asset("skelet", figure.write(stand.folder / "rig.glb", figure.parts(), bones=True, clip=clip)))
    _open(stand)
    stand.stage("Лицо")
    stand.button("Сделать мимику").click()
    stand.made(1)
    return stand.frame


def test_a_face_is_tried(stand):
    frame = _face(stand)
    pictures = frame.locator(".bd-face img")
    expect(pictures).to_have_count(13, timeout=LONG)
    assert len(set(pictures.evaluate_all("all => all.map(n => n.src)"))) == 13, "every ready face has a picture of its own"
    rest = stand.look()

    # a ready face, weaker, on one side, and the face at rest again
    frame.locator('.bd-face[data-id="joy"]').click()
    expect(frame.locator(".bd-mid h2")).to_contain_text("радость")
    joy = stand.look()
    assert _other(joy, rest) > .002
    frame.get_by_role("group", name="Сила", exact=True).get_by_text("½").click()
    expect(frame.locator('.bd-strong .k-said')).to_have_text("50 %")
    half = stand.look()
    assert min(_other(half, rest), _other(half, joy)) > .001
    stand.button("Левая").click()
    left = stand.look()
    assert min(_other(left, rest), _other(left, half)) > .0005
    stand.button("Лицо в покое").click()
    stand.button("Обе стороны").click()
    assert _other(stand.look(), rest) < .0002
    frame.get_by_label("Моргание", exact=True).fill("1")
    assert _other(stand.look(), rest) > .002
    stand.button("Лицо в покое").click()

    # the line of the test goes by itself, stands, and is moved by its stops
    line = frame.locator(".bd-line output")
    stand.button("Проиграть всё").click()
    expect(line).not_to_have_text(re.compile("^0,0"), timeout=5000)
    stand.button("Пауза").click()
    stood = line.inner_text()
    stand.page.wait_for_timeout(400)
    assert line.inner_text() == stood
    frame.locator(".bd-stop", has_text="Глаза закрыты").click()
    expect(frame.locator('.bd-stop[aria-pressed="true"]')).to_have_text("Глаза закрыты")
    assert _other(stand.look(), rest) > .002
    stand.shot("face")
    stand.fits("face")
    stand.button("Принять лицо").click()
    expect(frame.locator(".bd-right .bd-badge")).to_have_text("Принято")
    stand.button("Дальше: Проверка").click()
    expect(stand.button("Дать движения")).to_be_enabled()


def test_a_character_is_alive_before_it_goes_to_a_game(stand):
    """It gets movements, goes by itself in the window, makes faces while it goes, and learns one more from a file."""
    frame, page = _face(stand, clip=False), stand.page
    stand.stage("Проверка")
    expect(frame.locator(".bd-move")).to_have_count(1, timeout=LONG)        # it can only stand yet
    stand.button("Дать движения").click()
    stand.made(1)
    moves = frame.locator(".bd-move")
    expect(moves.locator("b")).to_have_text(["Покой", "Шаг", "Бег", "Без движения"], timeout=LONG)
    expect(frame.locator('.bd-move[aria-pressed="true"] b')).to_have_text("Шаг")
    expect(frame.locator(".bd-face")).to_have_count(14, timeout=LONG)       # 13 faces and none
    pictures = frame.locator(".bd-face img").evaluate_all("all => all.map(n => n.src)")
    assert len(set(pictures)) == 13, "the pictures are of this face, whatever the body does meanwhile"

    # it goes by itself, stands when it is told to, and is put to any moment
    line = frame.locator(".bd-line output")
    first = stand.look()
    page.wait_for_timeout(200)
    assert _other(stand.look(), first) > .002, "it walks"
    frame.get_by_text("Моргать", exact=True).click()
    stand.button("Пауза").click()
    stood, said = stand.look(), line.inner_text()
    page.wait_for_timeout(300)
    assert _other(stand.look(), stood) < .0002 and line.inner_text() == said
    frame.get_by_label("Место в движении").fill("0.5")
    expect(line).to_have_text(re.compile("^0,5 из"))
    assert _other(stand.look(), stood) > .002
    frame.locator(".bd-move", has_text="Без движения").click()
    still = stand.look()
    page.wait_for_timeout(300)
    assert _other(stand.look(), still) < .0002
    stand.shot("test-still")

    # a face while it runs: the camera comes to the head and goes with it, then back to the whole figure
    frame.locator(".bd-move", has_text="Бег").click()
    frame.locator('.bd-face[data-id="joy"]').click()
    expect(frame.locator('.bd-headed [data-id="face"]')).to_have_attribute("aria-pressed", "true")
    expect(frame.locator(".bd-right")).to_contain_text("Сила выражения")
    stand.shot("test-face")
    glad = stand.look()
    frame.locator('.bd-face[data-id=""]').click()
    assert _other(stand.look(), glad) > .002
    stand.button("Лица подряд").click()
    stand.button("Лица подряд").click()
    frame.locator(".bd-headed").get_by_text("Тело", exact=True).click()
    stand.shot("test")
    stand.fits("test")

    # one more movement from a file of this computer: it is laid on this skeleton at once
    dance = figure.write(stand.folder / "nod.glb", figure.parts(), bones=True)
    stand.button("Добавить движение").click()
    with page.expect_file_chooser() as chooser:
        frame.get_by_role("button", name=re.compile("компьютер")).click()
    chooser.value.set_files(str(dance))
    stand.made(2)
    expect(moves.locator("b")).to_have_text(["Покой", "Шаг", "Бег", "Кивок", "Без движения"], timeout=LONG)
    frame.locator(".bd-move", has_text="Кивок").click()
    expect(frame.locator(".bd-mid h2")).to_contain_text("кивок")
    stand.button("Принять движения").click()
    expect(frame.locator(".bd-right .bd-badge")).to_have_text("Принято")
    stand.button("Дальше: В игру").click()
    stand.button("Собрать файл").click()
    stand.made(1)
    row = frame.locator(".bd-facts dt", has_text=re.compile("^Движения$")).locator("xpath=following-sibling::dd[1]")
    expect(row).to_contain_text("4")


def test_every_take_is_filmed_and_two_films_go_together(stand):
    """Nobody presses anything for a film: two takes of the movements are filmed by themselves, stand side by side and do the same at the same moment."""
    frame, page = _face(stand, clip=False), stand.page
    stand.stage("Проверка")
    stand.button("Дать движения").click()
    stand.made(1)
    ways = frame.locator(".bd-headed")
    ways.get_by_text("Смотр", exact=True).click(timeout=LONG)
    waits = frame.locator(".bd-show-wait")
    if waits.count():                                                     # it is told what is going on while it is filmed
        expect(waits).not_to_have_text("")
        stand.shot("show-wait")
    videos = frame.locator(".bd-show video")
    expect(videos).to_have_count(1, timeout=FILM)
    chapters = frame.locator(".bd-left .bd-move")
    expect(chapters.first).to_be_visible()
    assert chapters.locator("b").all_inner_texts()[:6] == ["Оборот", "Позы", "Шаг", "Бег", "Лицо", "Звуки речи"]
    assert frame.locator(".bd-beside").count() == 0, "there is nothing yet to stand beside"

    # one more take: it gets a film as well, and the film of the one before stands beside it
    frame.locator(".bd-again").click()
    stand.made(2)
    expect(videos).to_have_count(2, timeout=FILM)
    names = frame.locator(".bd-show figcaption b")
    expect(names).to_have_text(["Дубль 1", "Дубль 2"])
    at = lambda: videos.evaluate_all("all => all.map(v => ({ at: v.currentTime, long: v.duration, stands: v.paused, wide: v.videoWidth }))")  # noqa: E731
    page.wait_for_timeout(1500)
    one, two = at()
    assert one["wide"] and two["wide"] and not one["stands"] and not two["stands"] and 0 < two["at"] and abs(one["at"] - two["at"]) < .25, (one, two)

    # a chapter is chosen in both at once, and a moment of it stands
    chapters.filter(has_text="Лицо").click()
    expect(frame.locator(".bd-mid h2")).to_contain_text("лицо")
    page.wait_for_timeout(700)
    one, two = at()
    assert two["at"] > 5 and abs(one["at"] - two["at"]) < .25, (one, two)
    stand.button("Пауза").click()
    page.wait_for_timeout(500)
    one, two = at()
    assert one["stands"] and two["stands"] and abs(one["at"] - two["at"]) < .05, (one, two)
    page.wait_for_timeout(300)
    assert at() == [one, two]
    # the screen draws nothing for a while (a hidden window, a busy machine) and the films go on: stopped then, they stand at one moment all the same
    stand.button("Пуск").click()
    videos.first.evaluate("""async v => {
        const page = v.ownerDocument, w = page.defaultView, own = w.requestAnimationFrame, held = [];
        w.requestAnimationFrame = f => held.push(f);
        await new Promise(r => setTimeout(r, 900));
        [...page.querySelectorAll('button')].find(b => b.textContent.trim() === 'Пауза').click();
        w.requestAnimationFrame = own; held.forEach(f => own.call(w, f));
    }""")
    page.wait_for_timeout(500)
    three, four = at()
    assert three["at"] > one["at"] + .4 and three["stands"] and four["stands"] and abs(three["at"] - four["at"]) < .05, (three, four)
    frame.get_by_label("Место в ролике").fill("1.5")
    page.wait_for_timeout(500)
    assert all(abs(v["at"] - 1.5) < .06 for v in at()), at()
    stand.shot("show")
    stand.fits("show")

    # the other one is put away, and back to the living figure
    frame.locator(".bd-beside select").select_option("none")
    expect(videos).to_have_count(1)
    ways.get_by_text("Тело", exact=True).click()
    expect(frame.locator(".bd-show")).to_be_hidden()
    expect(frame.locator(".bd-face").first).to_be_visible(timeout=LONG)


def test_the_points_of_a_face_are_put_right(stand):
    frame = _face(stand)
    # the points: a part of the face is run round with the pencil, on one side, and the other side is set alike
    stand.button("Поправить разметку").click()
    dots = frame.locator(".bd-dot-grip")
    expect(dots).to_have_count(75)
    frame.locator(".bd-mark-part", has_text="Глаза").click()
    expect(frame.locator(".bd-hint-card")).to_contain_text("Обведите глаз")
    ring = [f"eye_l_{k}" for k in ("in", "top_in", "top", "top_out", "out", "low_out", "low", "low_in")]
    seen = [frame.locator(f'.bd-dot-grip[data-id="{k}"]') for k in [*ring, "eye_r_top", "eye_r_out", "nose"]]
    _still(stand, seen)
    where = lambda: {k: (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2) for k in [*ring, "eye_r_top", "eye_r_out", "nose"] for b in [frame.locator(f'.bd-dot-grip[data-id="{k}"]').bounding_box()]}  # noqa: E731
    was = where()
    cx, cy = (sum(was[k][i] for k in ring) / 8 for i in (0, 1))
    line = [(cx + (was[k][0] - cx) * 1.3, cy + (was[k][1] - cy) * 1.3) for k in [*ring, ring[0]]]
    stand.page.mouse.move(*line[0])
    stand.page.mouse.down()
    for x, y in line[1:]:
        stand.page.mouse.move(x, y, steps=5)
    stand.shot("face-pencil")
    stand.page.mouse.up()
    expect(stand.button("Отменить")).to_be_enabled()
    _still(stand, seen)
    now, middle = where(), (was["eye_l_out"][0] + was["eye_r_out"][0]) / 2
    for k, (x, y) in zip(ring, line):
        assert abs(now[k][0] - x) + abs(now[k][1] - y) < 9, (k, now[k], (x, y))
    assert abs(now["eye_l_top"][1] - now["eye_r_top"][1]) < 2.5 and abs((now["eye_l_out"][0] + now["eye_r_out"][0]) / 2 - middle) < 2.5
    expect(stand.button("Точки")).to_have_attribute("aria-pressed", "true")

    # taken back, and a line that will not do is told about and moves nothing
    stand.button("Отменить").click()
    expect(stand.button("Сделать лицо по этим точкам")).to_be_hidden()
    _still(stand, seen)
    for k, (x, y) in where().items():
        assert abs(x - was[k][0]) + abs(y - was[k][1]) < 2, k
    stand.button("Карандаш").click()
    stand.page.mouse.move(*was["eye_l_in"])
    stand.page.mouse.down()
    stand.page.mouse.move(*was["eye_l_top"], steps=6)
    stand.page.mouse.move(*was["eye_l_out"], steps=6)
    stand.page.mouse.up()
    expect(frame.locator(".bd-mark-said")).to_contain_text("не замкнулась")
    expect(stand.button("Отменить")).to_be_disabled()

    # a point is taken from aside of it, stands out while it is held, and goes as far as the hand does; the camera stays
    frame.locator(".bd-mark-part", has_text="Челюсть").click()
    stand.button("Точки").click()
    chin = frame.locator('.bd-dot-grip[data-id="chin"]')
    frame.locator("canvas").first.evaluate("n => n.scrollIntoView({ block: 'center', behavior: 'instant' })")   # at the very end of the page the page itself would move: the words beside grow shorter
    _still(stand, [chin])
    centre = lambda n: [b[k] + b[w] / 2 for b in [n.bounding_box()] for k, w in (("x", "width"), ("y", "height"))]  # noqa: E731 (of one moment: the point grows small as it is let go)
    (x, y), size = centre(chin), chin.bounding_box()["width"]
    stand.page.mouse.move(x + 9, y + 9)
    stand.page.mouse.down()
    stand.page.mouse.move(x + 9, y + 3, steps=3)
    expect(chin).to_have_class(re.compile("is-held"))
    expect(chin).to_have_css("width", "32px")   # a busy machine draws it large in its own time
    assert chin.bounding_box()["width"] > size * 1.4
    expect(frame.locator(".bd-mark-tag")).to_have_text("Низ подбородка")
    stand.shot("face-points")
    stand.page.mouse.up()
    _still(stand, [chin])   # it runs after the hand picture by picture
    now = centre(chin)
    assert abs(now[0] - x) < 2 and abs(now[1] - (y - 6)) < 2, (now, x, y)
    before = next(p["at"] for p in stand.takes("face")[-1]["report"]["points"] if p["id"] == "chin")
    stand.button("Сделать лицо по этим точкам").click()
    stand.made(2)
    take = stand.takes("face")[-1]
    after = next(p["at"] for p in take["report"]["points"] if p["id"] == "chin")
    assert list(take["params"]["points"]) == ["chin"] and after[1] > before[1] and take["report"]["by"] == "person"
    expect(frame.locator(".bd-facts dd").first).to_have_text("по вашим точкам")
    expect(frame.locator(".bd-marks")).to_be_hidden()
    stand.button("Поправить разметку").click()
    frame.locator(".bd-mark-part", has_text="Линия рта").click()
    stand.fits("face-marks")
    stand.button("Закончить разметку").click()
    expect(frame.locator(".bd-marks")).to_be_hidden()
    expect(frame.locator(".bd-face img")).to_have_count(13, timeout=LONG)


def test_the_file_for_a_game_is_as_tall_as_the_card_says_or_he_does(stand):
    build.set_input(stand.companion, "owner", stand.thing, "rigged", stand.asset("skelet", figure.write(stand.folder / "rig.glb", figure.parts(), bones=True)))
    _open(stand)
    frame = stand.frame
    stand.stage("В игру")
    stand.button("Собрать файл").click()
    stand.made(1)
    row = lambda name: frame.locator(".bd-facts dt", has_text=re.compile(f"^{name}$")).locator("xpath=following-sibling::dd[1]")  # noqa: E731
    expect(row("Рост")).to_have_text("0,70 м")
    expect(row("Мимика")).to_have_text("нет")
    expect(row("Второй файл, FBX")).to_contain_text("МБ")
    for words, name, inside in (("Скачать GLB", "Кот.glb", b"glTF"), ("Скачать FBX", "Кот-fbx.zip", b"PK")):
        with stand.page.expect_download() as got:
            frame.get_by_role("link", name=words).click()
        assert got.value.suggested_filename == name and Path(got.value.path()).read_bytes().startswith(inside)
    frame.get_by_label("Рост, м").fill("1.5")
    frame.get_by_label("Рост, м").press("Tab")
    stand.button("Собрать с этими настройками").click()
    stand.made(2)
    expect(row("Рост")).to_have_text("1,50 м")
    stand.fits("pack")
    stand.button("Принять файл").click()
    expect(frame.locator(".bd-step", has_text="В игру")).to_contain_text("готово")


def test_a_character_that_has_a_skeleton_in_its_card_goes_to_the_end_by_one_press(stand):
    """Nothing is drawn and modelled anew: the board begins with what the card has, and every take waits for his word."""
    ref = stand.asset("skelet", figure.write(stand.folder / "rig.glb", figure.parts(), bones=True)).partition("@")[0]
    packages.save(stand.companion, "owner", stand.thing, "rig", [{"from": f"asset:{ref}", "role": "rig"}], text="Готовый скелет", origin="own", accept=True)
    _open(stand)
    frame = stand.frame
    expect(frame.locator(".bd-head .bd-note")).to_contain_text("В карточке есть")
    expect(frame.get_by_role("button", name=re.compile("^Взять .+ из карточки$"))).to_have_count(1)
    stand.fits("card")
    stand.button("Собрать с готовой моделью").click()
    expect(frame.locator(".bd-step", has_text="Скелет")).to_contain_text("взято готовое")
    expect(frame.locator(".bd-step", has_text="В игру")).to_contain_text("ждёт оценки", timeout=3 * LONG)
    expect(frame.locator(".bd-go")).to_contain_text("Собрано")
    assert {c: [t["status"] for t in stand.takes(c)] for c in ("body-front", "model-body", "rig", "face", "moves", "pack")} == {"body-front": [], "model-body": [], "rig": [], "face": ["review"], "moves": ["review"], "pack": ["review"]}

    # the stages behind are not grey: they show the model that has passed them, and may be made here all the same
    stand.stage("Виды")
    expect(frame.locator(".bd-right .bd-badge")).to_have_text("Взято готовое")
    expect(frame.locator(".bd-grid")).to_be_hidden()
    expect(frame.locator(".k-model-facts")).to_contain_text("треуг", timeout=LONG)
    stand.fits("given")
    stand.button("Нарисовать и свои виды").click()
    expect(frame.locator(".bd-tile")).to_have_count(8)
    stand.stage("Модель")
    stand.button("Дальше: Лицо").click()
    expect(frame.locator(".bd-step[aria-current]")).to_contain_text("Лицо")


def test_what_he_has_written_goes_before_the_drawing(stand, monkeypatch):
    """The engine that draws is not here: what matters is what the board knows when it is called."""
    asked = []
    monkeypatch.setattr(build, "run", lambda companion, by, name, ident, params=None, state_dir=None: asked.append((ident, build.read(companion, name, start=False)["about"])) or stand.thing)
    _open(stand)
    frame = stand.frame
    about = frame.get_by_label("Как выглядит")
    expect(frame.locator(".bd-left")).to_contain_text("Слова из карточки. По ним рисуется первый вид.")
    about.fill("Рыжий кот в синем шарфе")
    stand.button("Нарисовать").click()       # at once: he does not wait until the words are written down
    stand.page.wait_for_timeout(700)
    assert asked == [("body-front", "Рыжий кот в синем шарфе")]
    expect(about).to_have_value("Рыжий кот в синем шарфе")
    expect(frame.locator(".bd-left")).to_contain_text("Эти слова уходят в рисунки тела.")
    # the words of the card again; with a picture they stay in the card
    frame.get_by_role("button", name="Взять из карточки").click()
    expect(about).not_to_have_value("Рыжий кот в синем шарфе")
    build.set_input(stand.companion, "owner", stand.thing, "picture", f"sketch@{jobs.add_asset_bytes(stand.companion, 'owner', 'sketch', 'sketch.png', project_files()['art/cat/views/front.png'])['sha']}")
    _open(stand)
    expect(frame.locator(".bd-left")).to_contain_text("Слова из карточки в них не идут, пока вы их не поправите.")
    stand.fits("passport")


def test_a_file_goes_to_the_one_it_was_brought_for_and_whose_it_is_is_asked_once(stand):
    page = stand.page
    telo = figure.write(stand.folder / "telo.glb", figure.parts(tail=False))
    _open(stand)
    frame, held = stand.frame, []
    stand.stage("Модель")
    page.route("**/assets/*/content?*", lambda route: held.append(route))
    stand.button("Дать свой файл").click()
    with page.expect_file_chooser() as chooser:
        frame.get_by_role("button", name=re.compile("компьютер")).click()
    chooser.value.set_files(str(telo))
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    # it is long on its way, and he has gone to another character meanwhile
    _shelf(stand)
    _board(stand, "Аня")
    held[0].continue_()
    page.unroute("**/assets/*/content?*")
    girl = next(t["id"] for t in conveyor.state(stand.companion)["things"] if t["name"] == "Аня")
    for _ in range(100):
        if stand.takes("model-body"):
            break
        page.wait_for_timeout(100)
    assert len(stand.takes("model-body")) == 1 and not any(c["takes"] for c in build.read(stand.companion, girl)["cells"].values())
    expect(frame.locator(".bd-head h1")).to_contain_text("Аня")

    # whose a file from outside is he says once, in full; the body alone is his character when he wants no head apart
    build.skip(stand.companion, stand.thing, "head", True)
    _open(stand)
    stand.stage("Модель")
    stand.button("Положить в карточку").click()
    ask = frame.get_by_role("dialog", name="Чей это файл?")
    expect(ask).to_contain_text("telo")
    done = ask.get_by_role("button", name="Положить в карточку")
    expect(done).to_be_disabled()
    ask.get_by_text("Со стороны", exact=True).click()
    ask.get_by_label("Откуда").fill("example.org/telo")
    expect(done).to_be_disabled()
    stand.fits("whose")
    ask.get_by_label("На каких условиях").fill("CC BY 4.0")
    done.click()
    expect(ask).to_be_hidden()
    expect(stand.button("Положить в карточку")).to_be_hidden()
    kept = [f for n in packages.numbers(stand.companion, stand.thing) for f in packages.manifest(stand.companion, stand.thing, n)["files"]]
    assert [(f["license"], f["source"]) for f in kept if f["role"] == "mesh"] == [("CC BY 4.0", "example.org/telo")]


def test_a_take_he_has_accepted_is_made_anew_and_a_look_that_failed_is_asked_for_again(stand, monkeypatch):
    fine = mesh.look

    def broken(path):
        raise ValueError("не хватило памяти")

    monkeypatch.setattr(mesh, "look", broken)
    at, faces = figure.trunk(2.0, low=.735)
    build.give(stand.companion, "owner", stand.thing, "model-body", stand.asset("telo", figure.write(stand.folder / "body.glb", figure.parts(tail=False))))
    build.give(stand.companion, "owner", stand.thing, "model-head", stand.asset("golova", figure.write(stand.folder / "head.glb", [(at, faces, None)])))
    _open(stand)
    frame = stand.frame
    stand.stage("Модель")
    expect(frame.locator(".bd-right")).to_contain_text("Осмотр сетки: не хватило памяти", timeout=LONG)
    stand.shot("look-failed")
    monkeypatch.setattr(mesh, "look", fine)
    frame.get_by_role("button", name="Осмотреть ещё раз").click()
    expect(frame.locator(".bd-right")).to_contain_text("реугольник", timeout=LONG)
    expect(frame.locator(".bd-right")).not_to_contain_text("не хватило памяти")

    # accepted, and he has thought better of it: one press, the old take is told to be wrong
    stand.stage("Сборка")
    stand.button("Посадить голову").click()
    stand.made(1)
    stand.button("Принять посадку").click()
    expect(frame.locator(".bd-right .bd-badge")).to_have_text("Принято")
    frame.get_by_label("Размер", exact=True).fill("1.1")
    stand.button("Посадить так").click()
    stand.made(2)
    assert [t["status"] for t in stand.takes("join")] == ["approved", "review"]
    # a body that is another makes both of them old
    build.give(stand.companion, "owner", stand.thing, "model-body", stand.asset("telo2", figure.write(stand.folder / "body2.glb", figure.parts(fine=1.2, tail=False))))
    _open(stand)
    stand.stage("Сборка")
    expect(frame.locator(".bd-right .bd-badge")).to_have_text("Устарело")
    expect(frame.locator(".bd-step", has_text="Сборка")).to_contain_text("устарело")
    expect(frame.locator(".bd-right")).to_contain_text("Сделан из прежнего")
    # the approved take stands in the window with the head as it was made; the second one, when he looks at it, with its own
    size = frame.locator(".bd-seat .k-said").first
    expect(frame.locator(".bd-mid h2")).to_contain_text("дубль 1")
    expect(size).to_have_text("100 %", timeout=LONG)
    stand.fits("old")
    frame.locator(".bd-take").nth(1).click()
    expect(size).to_have_text("110 %", timeout=LONG)


def test_a_character_drawn_from_every_side_begins_with_its_drawings(stand, monkeypatch):
    """The model itself is made by a program that is not here: what matters is what the board gives it."""
    begun = []
    monkeypatch.setattr(build, "go", lambda companion, by, name, on: begun.append((by, on)))
    (stand.folder / "product" / "art/cat/models/cat.glb").unlink()       # with a model in the card there is nothing to begin from drawings
    _open(stand)
    frame = stand.frame
    expect(frame.locator(".bd-head .bd-note")).to_have_text("В карточке есть рисунки: спереди, сзади. Модель сделается по ним")
    stand.button("Собрать по готовым рисункам").click()
    expect(stand.button("Собрать до конца")).to_be_visible(timeout=LONG)
    for _ in range(100):   # the drawings are taken first, and only then the build is told to go
        if begun:
            break
        stand.page.wait_for_timeout(100)
    assert begun == [("owner", True)]
    assert {c: [t["status"] for t in stand.takes(c)] for c in ("body-front", "body-left", "body-right", "body-back")} == {"body-front": ["approved"], "body-left": [], "body-right": [], "body-back": ["approved"]}

    # a head apart is what a character is made of unless he says otherwise
    apart = frame.get_by_label("Подробная голова отдельно")
    expect(apart).to_be_checked()
    expect(frame.locator(".bd-tile")).to_have_count(8)
    stand.shot("views")
    apart.uncheck()
    expect(frame.locator(".bd-tile")).to_have_count(4)
    expect(frame.locator(".bd-step", has_text="Сборка")).to_contain_text("не нужен")
    stand.fits("whole")
    apart.check()
    expect(frame.locator(".bd-tile")).to_have_count(8)
