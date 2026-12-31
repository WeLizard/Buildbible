"""«Лицо из видео»: a face video -> a track of the 52 ARKit channels; calibration takes -> a face profile.

The arithmetic (``face_track``) is tested on made-up measurements. The operations run end to end through the
job contract with a stand-in for the program that needs the face library, so the tests need neither the
library nor a model; the screen is checked to be part of the Studio; one more test runs the real library on
the owner's test takes where they are.
"""
import importlib
import json
import math
import random
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from buildbible.extensions.media_workbench import face_colour as fc
from buildbible.extensions.media_workbench import face_track as ft
from buildbible.extensions.media_workbench import face_worker as fw
from buildbible.onboarding import jobs, services

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "buildbible" / "web"
NAMES = [c for c in ft.ARKIT if c != "tongueOut"]  # the network gives 51 of the 52

# A stand-in for face_worker.py: the same command line and the same file. A video is a JSON list of frames,
# each {"face": bool, "s": {channel: score}, "g": [six measurements]}; every run is counted in a file.
FAKE_WORKER = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
get = lambda k: args[args.index(k) + 1]
video = Path(get("--video"))
counter = Path(__file__).with_name("runs.txt")
counter.write_text(str(int(counter.read_text() or 0) + 1) if counter.exists() else "1")
spec = json.loads(video.read_text())
if spec == "broken":
    print("ERROR: в видео нет кадров", flush=True)
    sys.exit(2)
names = NAMES
frames = []
for i, f in enumerate(spec):
    if not f.get("face", True):
        frames.append({"ok": 0, "s": None, "h": None, "g": None})
    else:
        frames.append({"ok": 1, "s": [f.get("s", {}).get(c, 0.05) for c in names], "h": [0, 0, 0],
                       "g": f.get("g", [0.3, 0.3, 0.9, 0.0, 1.0, 0.0]),
                       **({"d": [100, 200, 300, 400]} if "--dots" in args else {})})
    print(f"PROGRESS {i + 1} {len(spec)}", flush=True)
Path(get("--out")).write_text(json.dumps({"fps": float(get("--fps")), "size": [64, 64], "channels": names,
                                          "geometry": ["lid_l", "lid_r", "mouth_w", "lip_gap", "cheek_w", "corner"],
                                          "dots": [["lips", 2, True]],
                                          "frames": frames}))
'''.replace("names = NAMES", f"names = {NAMES!r}")

REST = [0.3, 0.3, 0.9, 0.0, 1.0, 0.0]


def _frames(n):
    return [{"s": {}, "g": list(REST)} for _ in range(n)]


def _raw(frames, fps=10.0):
    return {"fps": fps, "channels": NAMES, "frames": [
        {"ok": 1, "s": [f.get("s", {}).get(c, 0.05) for c in NAMES], "h": [0, 0, 0], "g": f.get("g", REST)}
        if f.get("face", True) else {"ok": 0, "s": None, "h": None, "g": None} for f in frames]}


def _rom():
    """A range-of-motion take: rest, then lids shut, a wide open mouth, a kiss, puffed cheeks, a sad mouth."""
    take = _frames(10)
    take += [{"s": {"browInnerUp": 0.6}, "g": [0.08, 0.08, 0.9, 0.0, 1.0, 0.0]} for _ in range(8)]       # lids shut
    take += [{"s": {"jawOpen": 0.5}, "g": [0.3, 0.3, 0.95, 0.4, 1.0, 0.0]} for _ in range(8)]           # mouth open
    take += [{"s": {}, "g": [0.3, 0.3, 0.2, 0.05, 1.0, 0.0]} for _ in range(8)]                         # a kiss
    take += [{"s": {}, "g": [0.3, 0.3, 0.88, 0.0, 1.12, -0.01]} for _ in range(8)]                      # cheeks
    take += [{"s": {}, "g": [0.3, 0.3, 0.9, 0.0, 1.0, -0.04]} for _ in range(8)]                        # sad
    return take


def _value(track, frame, channel):
    return track["data"][frame * len(track["channels"]) + track["channels"].index(channel)]


# ---- the arithmetic -------------------------------------------------------------------------------------

def test_track_starts_at_zero_on_a_face_that_sits_off_zero_at_rest():
    frames = [{"s": {"mouthPucker": 0.9, "browOuterUpLeft": 0.7}, "g": REST} for _ in range(10)]
    frames += [{"s": {"mouthPucker": 0.9, "browOuterUpLeft": 0.7, "jawOpen": 0.8}, "g": REST} for _ in range(10)]
    track = ft.make_track(ft.Raw(_raw(frames)), "take", neutral_sec=0.5)
    assert track["channels"] == ft.ARKIT and track["n"] == 20 and len(track["data"]) == 20 * 52
    assert _value(track, 2, "mouthPucker") == 0 and _value(track, 2, "browOuterUpLeft") == 0
    assert _value(track, 18, "jawOpen") > 0.7 and _value(track, 18, "mouthPucker") == 0
    assert _value(track, 18, "tongueOut") == 0       # a channel the network does not give stays at zero
    assert len(track["head"]) == 20 * 3 and track["face_found"] == 1.0
    assert ft.check_track(json.loads(json.dumps(track))) is not None


def test_frames_without_a_face_are_filled_from_their_neighbours():
    frames = _frames(10) + [{"s": {"jawOpen": 0.6}}] + [{"face": False}] * 3 + [{"s": {"jawOpen": 0.6}}] * 6
    raw = ft.Raw(_raw(frames), still=True)
    assert raw.face_found == pytest.approx(17 / 20)
    j = ft.IX["jawOpen"]
    assert [round(raw.scores[i][j], 3) for i in range(10, 15)] == [0.6] * 5


def test_a_frame_is_believed_by_the_nearest_one_with_a_face():
    seen = [False] * 3 + [True] + [False] * 40 + [True] + [False] * 30
    raw = ft.Raw(_raw([{"s": {}, "face": good} for good in seen]))
    known = [i for i, good in enumerate(seen) if good]
    assert raw.believed == [1.0 - ft.ramp(min(abs(i - k) for k in known) / raw.fps, *ft.UNSEEN) for i in range(len(seen))]


def test_a_track_says_where_the_face_was_not_seen():
    """A blink of the reader is drawn over by a line; a longer stretch is told, else a calm face passes for what was filmed."""
    seen = [True] * 10 + [False] * 2 + [True] * 6 + [False] * 5 + [True] * 4 + [False] * 6
    raw = ft.Raw(_raw([{"s": {}, "face": good} for good in seen], fps=20))
    assert ft.make_track(raw, "x")["unseen"] == [[18, 23], [27, 33]]
    assert "unseen" not in ft.make_track(ft.Raw(_raw(_frames(20))), "x")


def test_the_trembling_goes_and_the_movements_stay():
    """A brow that is held low is read a little higher and lower three times a second. A blink and a start are as quick,
    but far larger, and they stay as they are."""
    dice, fps, n = random.Random(7), 24, 144
    held = [min(1.0, max(0.0, (i - 24) / 6)) for i in range(n)]                        # a brow goes down in a quarter of a second
    blink = [{70: .5, 71: 1.0, 72: 1.0, 73: .5}.get(i, 0.0) for i in range(n)]
    error = [.03 * math.sin(i * 1.1 + 1) + dice.gauss(0, .015) for i in range(n)]
    rows = [[a + e, b + e] for a, b, e in zip(held, blink, error)]
    noise = [.03, .03]

    def turns(line):
        way = [b - a for a, b in zip(line, line[1:]) if abs(b - a) > .004]
        return sum((a > 0) != (b > 0) for a, b in zip(way, way[1:]))
    for told in (noise, None):  # the error as the reader says it, and as it is seen in the numbers themselves
        out = ft.quiet(rows, fps, told)
        brow, lid = ft.column(out, 0), ft.column(out, 1)
        assert turns(ft.column(rows, 0)[40:]) > 25 and turns(brow[40:]) <= 3
        assert max(abs(v - 1) for v in brow[40:-3]) < .03
        # a blink of two frames loses to the short blur what it always lost, and nothing more
        assert max(lid) > .97 * max(ft.column(ft.smooth(rows, 1), 1)) > .7 and max(lid[:66] + lid[78:]) < .06
        half = next(i for i, v in enumerate(brow) if v > .5)
        assert abs(half - 27) <= 1 and brow[22] < .1 and brow[33] > .9  # neither late nor blurred
    assert ft.quiet(rows[:2], fps, noise) == rows[:2]


@pytest.mark.parametrize("rate", [10, 15, 20, 30])
def test_a_slow_reader_of_a_camera_trembles_as_much_as_a_quick_one(rate):
    """The page reads as many moments a second as it can and draws the ones between by a line: they say of no error."""
    dice, fps = random.Random(3), 30
    read = [.5 + dice.gauss(0, .02) for _ in range(rate * 12 + 2)]
    row = [read[int(x)] + (read[int(x) + 1] - read[int(x)]) * (x % 1) for x in (i * rate / fps for i in range(fps * 12))]
    at = sorted({round(i * fps / rate) for i in range(rate * 12)})
    # a read moment that falls between two even ones is already a little calmer: two thirds of the error (.02) at least
    assert .02 * 2 / 3 < ft.error_of([row[i] for i in at]) < .025
    calm = ft.column(ft.quiet([[v] for v in row], fps, None, at), 0)
    spread = lambda line: math.sqrt(sum((v - .5) ** 2 for v in line) / len(line))
    assert spread(calm) < .6 * spread(row)


def test_the_square_of_the_face_does_not_breathe():
    frames = [{"ok": 1, "at": [.5 + i / 1000, .3, .2 + (.01 if i % 2 else -.01)]} for i in range(48)]
    frames[20] = {"ok": 0, "at": None}
    at = ft.places(frames, 24)
    sides = [s for i, s in enumerate(at[2::3]) if i != 20]  # read .02 wider and narrower by turns
    assert at[60:63] == [0, 0, 0] and at[0] == .5 and at[3] == .501
    assert max(abs(a - b) for a, b in zip(sides, sides[1:])) < .0015 and all(abs(s - .2) < .006 for s in sides)
    assert ft.places([{"ok": 0}], 24) == [0, 0, 0]


def _mouth(network=0.0, apart=0.0, teeth=0.0, **went):
    """What a track makes of a mouth: ``network``: the smile the network sees, ``went``: how far the points are from rest."""
    g = [went.get(name, 1.0 if name in ("lid_l", "lid_r", "mouth_w", "lip_gap", "cheek_w") else 0.0) for name in ft.GEO]
    row = [network if c.startswith("mouthSmile") else 0.0 for c in ft.ARKIT]
    out = ft.by_shape([row], SimpleNamespace(shaped=True, geo=[g], apart=[apart], teeth=[teeth]))[0]
    return {c: out[ft.IX[c + "Left"] if c + "Left" in ft.IX else ft.IX[c]] for c in ("mouthSmile", "mouthStretch", "mouthFrown", "jawOpen")}


def test_a_mouth_drawn_wide_by_crying_is_no_smile():
    """Measured on films of a drawn face: the network calls every wide mouth a smile, where its corners lie tells it from a snarl."""
    cry = _mouth(.45, apart=.22, teeth=.33, mouth_w=2.28, curve=-.035, chin=-.07)
    assert cry["mouthSmile"] == 0 and cry["mouthStretch"] > .9 and cry["mouthFrown"] > .2
    rage = _mouth(.45, apart=.16, teeth=.97, mouth_w=2.2, curve=-.07, chin=.04)
    assert rage["mouthSmile"] == 0 and rage["mouthFrown"] > .6 and rage["jawOpen"] == 0  # bared teeth do not open the jaw
    laugh = _mouth(.9, apart=.42, teeth=.44, mouth_w=2.2, curve=.17, chin=-.03)
    assert laugh["mouthSmile"] > .9 and laugh["mouthStretch"] < .1 and laugh["jawOpen"] > .5
    grin, small = _mouth(.9, apart=.26, teeth=.88, mouth_w=2.4, curve=.1, chin=-.03), _mouth(.5, mouth_w=1.27, curve=.022)
    assert grin["mouthSmile"] > .85 and grin["jawOpen"] < .02 and small["mouthSmile"] > .45 and small["mouthStretch"] < .1


def test_a_scream_opens_the_jaw_the_network_calls_shut():
    assert _mouth(apart=.28, mouth_w=1.05, chin=-.53)["jawOpen"] > .45
    assert _mouth(apart=.0, chin=-.17)["jawOpen"] == 0      # a head thrown back with its lips shut
    assert _mouth(apart=.12, chin=-.02)["jawOpen"] == 0     # lips that are parted
    assert _mouth(apart=.40, chin=0)["jawOpen"] > .5        # two rows of teeth do not take so much
    assert _mouth(apart=.40, chin=0, teeth=.95)["jawOpen"] == 0  # unless nothing but teeth is seen between the lips
    assert _mouth(apart=.40, chin=-.03, teeth=.4)["jawOpen"] > .5


def test_an_eye_that_shows_neither_white_nor_iris_is_shut():
    """Squeezed eyes of a drawn face are read as narrowed ones; what the picture shows tells them apart."""
    def lids(open_, lid=.19):
        frames = [{"ok": 1, "s": [.05] * len(NAMES), "h": [0, 0, 0], "g": [.3, .3, .9, 0, 1, 0], "p": [0.0] * (len(ft.KEYS) * 3 + 4), "c": [1, 1, 0]} for _ in range(20)]
        for f in frames[10:]:
            f.update(g=[lid, lid, .9, 0, 1, 0], c=[open_, 1, 0])
        return ft.make_track(ft.Raw({"fps": 10, "channels": NAMES, "keys": ft.KEYS, "frames": frames}), "x")
    shut, narrow, unknown = lids(0), lids(.25), lids(1)
    assert _value(shut, 15, "eyeBlinkLeft") == 1 and _value(shut, 15, "eyeBlinkRight") < .1  # each eye by itself
    assert _value(narrow, 15, "eyeSquintLeft") > .6 > .3 > _value(narrow, 15, "eyeBlinkLeft")
    assert _value(unknown, 15, "eyeBlinkLeft") == _value(unknown, 15, "eyeBlinkRight") < .1
    assert _value(lids(1, .45), 15, "eyeWideLeft") > .9  # an eye thrown open stays so


def _squares(shares, own=70, skin=20):
    """Squares round an eye: the middle is as much of the eye's own colour as told, the rest is skin."""
    y, x = np.mgrid[:fc.SIDE, :fc.SIDE] / (fc.SIDE - 1) * 2 - 1
    return [None if s is None else np.where(np.hypot(x, y / max(s, 1e-6)) < .5, own, skin).astype(np.uint8) for s in shares]


def test_how_much_of_an_eye_is_seen_is_learnt_from_the_video_itself():
    shares, lids = [1, 1, 1, .5, 0, None, 0, 1, 1, 1], [.3, .3, .3, .25, .2, 0, .2, .3, .3, .3]
    seen = fc.opened(_squares(shares), lids)
    assert seen[0] == 1 and .4 < seen[3] < .6 and seen[4] == seen[6] == 0 and seen[5] == 1  # a face that was not seen tells nothing
    assert fc.opened(_squares(shares, own=20), lids) == [1.0] * 10, "an eye of the colour of the skin tells nothing"
    assert fc.opened([None, None], [0, 0]) == [1.0, 1.0]


def test_the_lips_go_to_the_edges_of_the_mouth_in_the_picture():
    points = [(0.0, 0.0, 7.0)] * 478
    points[33], points[263] = (50.0, 50.0, 7.0), (150.0, 50.0, 7.0)
    for line, y in ((fc.UP, 98), (fc.LOW[::-1], 102)):
        for k, i in enumerate(line):
            points[i] = (80 + 40 * k / (len(line) - 1), y if 0 < k < len(line) - 1 else 100, 7.0)
    for outer, inner in fc.OUTER.items():
        points[outer] = (points[inner][0], points[inner][1] + (5 if outer in (17, 84, 91, 314, 321) else -5), 7.0)
    wide = np.arange(81)
    snarl = {"left": 60, "top": 90 + abs(wide - 40) * .25, "low": 110 + abs(wide - 40) * .25, "way": np.array([[1.0, 0, 0], [0, 1.0, 0]])}
    out = fc.outlined(points, snarl)
    assert out[78][0] == 60 and out[308][0] == 140 and out[78][1] > 108 and out[13][1] == 90 and out[14][1] == 110  # corners down, teeth bared
    assert out[0][:2] == (points[0][0], out[13][1] - 5) and out[61][0] == 60 - (points[78][0] - points[61][0]) and out[13][2] == 7
    assert abs(fw.geometry(points)[5] - fw.geometry(out)[5] - .095) < .003  # the corners went down by as much as they are drawn lower
    assert fc.outlined(points, snarl, .5)[78][0] == 70 and points[78][0] == 80


DRAWN = r'''
import json, math, sys
sys.path.insert(0, sys.argv[1])
import cv2
import numpy as np
import face_colour as fc

SKIN, WHITE, DARK = (235, 190, 160), (242, 242, 238), (60, 18, 22)


def ring(ids, x, y, a, b, start=0.0):
    return {i: (x + a * math.cos(start + 2 * math.pi * k / len(ids)), y + b * math.sin(start + 2 * math.pi * k / len(ids)), 0.0) for k, i in enumerate(ids)}


points = {i: (300.0, 270.0, 0.0) for i in range(478)}
points.update({33: (200.0, 220.0, 0.0), 263: (400.0, 220.0, 0.0), **ring(fc.OVAL, 300, 290, 170, 200, -math.pi / 2)})
for line, high in ((fc.UP, -6), (fc.LOW[::-1], 6)):   # what the reader says: a small mouth, whatever is drawn
    for k, i in enumerate(line):
        points[i] = (260 + 80 * k / 8, 340 + high * math.sin(math.pi * k / 8), 0.0)
points.update({outer: (points[inner][0], points[inner][1] + (-8 if outer in (61, 40, 37, 0, 267, 270) else 8), 0.0) for outer, inner in fc.OUTER.items()})


def mouth(draw, low=6):
    """``low``: how far down the reader has put the lower lip."""
    for k, i in enumerate(fc.LOW[::-1]):
        points[i] = (260 + 80 * k / 8, 340 + low * math.sin(math.pi * k / 8), 0.0)
    face = np.full((600, 600, 3), (120, 150, 170), np.uint8)
    cv2.ellipse(face, (300, 290), (175, 205), 0, 0, 360, SKIN, -1)
    draw(face)
    seen = fc.bared(face, points)
    if not seen:
        return None
    p = fc.outlined([points[i] for i in range(478)], seen)
    return {"beyond": seen["beyond"], "teeth": seen["teeth"], "gap": (p[14][1] - p[13][1]) / 200, "corner": ((p[13][1] + p[14][1]) / 2 - (p[78][1] + p[308][1]) / 2) / 200}


def band(bend):
    """Teeth from corner to corner; the ends hang down by ``bend``."""
    x = np.linspace(-1, 1, 21)
    way = [np.column_stack([300 + 85 * x, 338 + side * 30 * (1 - .4 * x * x) + bend * x * x]) for side in (-1, 1)]
    return lambda face: cv2.fillPoly(face, [np.int32(np.vstack([way[0], way[1][::-1]]))], WHITE)


def shout(face):
    cv2.ellipse(face, (300, 350), (70, 60), 0, 0, 360, DARK, -1)
    cv2.rectangle(face, (262, 302), (338, 318), WHITE, -1)


def tongue(face):
    """Upper teeth, and under them a tongue of the colour of the lips."""
    cv2.ellipse(face, (300, 365), (42, 45), 0, 0, 360, (205, 110, 110), -1)
    cv2.rectangle(face, (255, 315), (345, 338), WHITE, -1)


print(json.dumps({
    "lip": mouth(band(10), 42), "tongue": mouth(tongue, 65),
    "snarl": mouth(band(40)), "grin": mouth(band(-40)), "shout": mouth(shout),
    "shut": mouth(lambda face: cv2.line(face, (262, 340), (338, 340), (120, 70, 60), 2)),
    "glare": mouth(lambda face: cv2.rectangle(face, (285, 200), (599, 345), WHITE, -1)),
    "collar": mouth(lambda face: cv2.rectangle(face, (0, 440), (599, 599), WHITE, -1))}))
'''


@pytest.mark.requires_local_data
def test_a_drawn_mouth_is_outlined_by_its_colours(tmp_path):
    """OpenCV is there only in the Python of the face library (BUILDBIBLE_FACE_PYTHON)."""
    import os
    import subprocess
    python = os.environ.get("BUILDBIBLE_FACE_PYTHON", "")
    if not (python and Path(python).is_file()):
        pytest.skip("the owner's face environment is not named on this computer")
    program = tmp_path / "drawn.py"
    program.write_text(DRAWN, encoding="utf-8")
    ran = subprocess.run([python, "-I", str(program), str(Path(fc.__file__).parent)], capture_output=True, text=True, encoding="utf-8")
    assert ran.returncode == 0, ran.stderr
    told = json.loads(ran.stdout)
    assert told["snarl"]["corner"] < -.05 and told["snarl"]["teeth"] > .9 and told["snarl"]["beyond"] > .5
    assert told["grin"]["corner"] > .05 and told["grin"]["beyond"] > .5
    # a piece of the lip the reader took for the mouth is not added to shut teeth; a tongue that is out is
    assert told["lip"]["teeth"] > .9 and told["lip"]["gap"] < .32 and told["tongue"]["teeth"] < .7 and told["tongue"]["gap"] > .4
    assert told["shout"]["teeth"] < .5 and told["shout"]["gap"] > .3
    assert told["shut"] is None and told["glare"] is None and told["collar"] is None


# ---- a face the library does not recognise as it is -----------------------------------------------------

def _seen(x=100.0, y=100.0, size=40.0, mouth=30.0, aside=0.0):
    """What the library says of a face at a place: the points that are used, the rest in the middle. ``aside``: how far
    the lines lie from where they are, in shares of the eyes' distance."""
    p = [[x, y, 0.0] for _ in range(478)]
    for (a, b), right in ((fw.EYE_R["corners"], -1), (fw.EYE_L["corners"], 1)):
        inner, outer = (a, b) if right > 0 else (b, a)
        p[outer], p[inner] = [x + right * size / 2, y, 0.0], [x + right * size / 6, y, 0.0]
    p[fw.MOUTH[0]], p[fw.MOUTH[1]] = [x - mouth / 2, y + size * .8, 0.0], [x + mouth / 2, y + size * .8, 0.0]
    p[10], p[152] = [x, y - size * .6, 0.0], [x, y + size * 1.4, 0.0]
    return {"points": [[a + aside * size, b, c] for a, b, c in p], "m": [[float(i == j) for j in range(4)] for i in range(4)], "scores": {"jawOpen": .5}}


def test_softened_looks_are_believed_when_a_few_of_them_see_the_same():
    same = [_seen(aside=v) for v in (0, .02, .04)]
    assert fw.alike([*same, _seen(x=300), _seen(x=500)])["points"][10] == pytest.approx([100 + .02 * 40, 76, 0])
    assert fw.alike([_seen(x=300), *same[:2], _seen(x=500)]) is None  # two are no company
    assert fw.alike([]) is None


def test_the_eyes_of_the_same_face_stay_where_they_were():
    last = _seen()
    assert fw.stays(_seen(x=106), last) and fw.stays(_seen(mouth=70), last)     # a scream moves the mouth, not the eyes
    assert not fw.stays(_seen(y=80), last)                                      # a face made of the fringe and the lashes
    assert not fw.stays(_seen(size=24), last)
    assert fw.stays(_seen(x=112), last, gap=10) and not fw.stays(_seen(x=112), last)  # what was not seen for long has gone farther


class _Reader:
    """A library that knows the face as it is in some frames only and in softened pictures always. ``plain``: what it says
    of every frame as it is; ``soft``: what the softened looks say."""

    def __init__(self, plain, soft):
        self.plain, self.soft, self.n, self.asked = plain, soft, -1, []
        self.follow = fw.Follower(self.look, ease=self.ease)

    def near(self, seen, square):
        return seen and math.dist(square[:2], fw.held(seen["points"])[:2]) < square[2] / 2 and seen

    def look(self, square):
        seen = self.plain[self.n]
        return self.near(seen(square) if callable(seen) else seen, square)

    def ease(self, square):
        self.asked.append((self.n, square))
        return [self.near(s, square) for s in self.soft[self.n]]

    def run(self):
        out = []
        for self.n in range(len(self.plain)):
            out.append(self.follow.next(400, 300))
        return out


def test_a_lost_face_is_read_by_softened_looks_where_it_was():
    """The square stays as large as the last face seen as it is: by softened lines it would shrink from frame to frame."""
    n = 40
    plain = [_seen() if i < 5 or i > 34 else None for i in range(n)]
    soft = [[_seen(x=100 + i, mouth=16, aside=.01 * k) for k in range(4)] + [None, _seen(x=250)] for i in range(n)]
    for i in range(35, n):
        plain[i] = _seen(x=134)
    reader = _Reader(plain, soft)
    out = reader.run()
    assert all(out) and ["eased" in s for s in out] == [5 <= i < 35 for i in range(n)]
    assert {round(square[2]) for _n, square in reader.asked} == {round(fw.held(_seen()["points"])[2])}
    assert reader.asked[-1][1][0] == pytest.approx(134, abs=2)  # and goes with the eyes


def test_nonsense_is_not_taken_for_a_lost_face():
    lost = [_seen()] * 3 + [None] * 10
    for told in ([_seen(y=60)] * 6,                                  # all agree on a face made of the fringe
                 [_seen(), None, _seen(x=300), None, None, None],    # one look by chance
                 [None] * 6):
        assert [bool(s) for s in _Reader(lost, [told] * 13).run()] == [True] * 3 + [False] * 10
    # it is looked for in every frame for a second, then now and then
    reader = _Reader([_seen()] * 3 + [None] * 60, [[None] * 6] * 63)
    reader.run()
    assert [n for n, _square in reader.asked if n >= 28] == [n for n in range(28, 63) if (n - 3) % 6 == 0]


def test_a_face_that_jumps_is_taken_only_when_it_is_seen_from_aside_too():
    """Another shot of the film is followed; a face seen in a grimace that is still there is not."""
    cut = [_seen()] * 3 + [_seen(x=112, y=112)] * 3
    assert all(_Reader(cut, [[None] * 6] * 6).run())

    def chance(square):  # the same place from another square: another face
        return _seen(x=112, y=112, aside=square[0] % 7 / 7)
    out = _Reader([_seen()] * 3 + [chance] + [_seen()] * 3, [[None] * 6] * 7).run()
    assert [bool(s) for s in out] == [True] * 3 + [False] + [True] * 3


def _wide(*widths):
    return [{"ok": 1, "g": [.3, .3, w, 0, 1, 0]} if w else dict(fw.NOTHING) for w in widths]


def test_a_softened_stretch_goes_on_from_the_frames_beside_it():
    puffed = _wide(.25, .25, .6, .6, .6, .6, .3, .3)            # a kiss does not get twice as wide between two pictures
    assert fw.doubted(puffed, [2, 3, 4, 5]) == [2, 3, 4, 5]
    assert fw.doubted(_wide(.25, .25, .6, .6, .6, .6, 0, .3), [2, 3, 4, 5]) == [2, 3, 4, 5]
    scream = _wide(.5, .5, .38, .5, .6, .7, .75, .75)           # begins quickly, ends evenly: a face that was read
    assert fw.doubted(scream, [2, 3, 4, 5]) == []
    assert fw.doubted(_wide(0, .6, .6, .6, .6, 0), [1, 2, 3, 4]) == []   # nothing to judge by
    twitch = _wide(.8, .75, .8, .8, .74, .74, .74, .8)
    assert fw.doubted(twitch, [1, 4, 5, 6]) == [1]              # a frame between two is a line; three are not
    assert fw.doubted(_wide(.7, .7, .7), [2]) == []             # the end of the video


def test_no_face_at_all_is_said_plainly():
    with pytest.raises(ValueError, match="лицо не найдено"):
        ft.Raw(_raw([{"face": False}] * 5))


def test_calibration_measures_the_extremes_and_turns_on_only_what_it_saw():
    profile = ft.calibrate([ft.Raw(_raw(_rom()))], ["rom.mp4"], neutral_sec=1.0)
    assert profile["kind"] == "face-profile" and profile["takes"] == ["rom.mp4"]
    assert all(profile["seen"].values()), profile["seen"]
    assert profile["lid_closed"] < 0.5 and profile["gap_open"] > 0.3 and profile["cheek_wide"] > 1.1
    assert profile["corner_low"] < -0.03
    assert "browInnerUp" in profile["gain"] and "jawOpen" in profile["gain"]
    assert "mouthPucker" not in profile["gain"]      # comes from the measurements, never stretched
    only_brows = ft.calibrate([ft.Raw(_raw(_frames(10) + [{"s": {"browInnerUp": 0.5}, "g": REST}] * 10))], neutral_sec=1.0)
    assert not any(only_brows["seen"].values())


def test_a_profile_takes_from_the_measurements_what_the_network_misses():
    profile = ft.calibrate([ft.Raw(_raw(_rom()))], neutral_sec=1.0)
    take = _frames(10) + [{"s": {}, "g": [0.08, 0.08, 0.9, 0.0, 1.0, 0.0]}] * 5 + \
        [{"s": {}, "g": [0.3, 0.3, 0.2, 0.05, 1.0, 0.0]}] * 5 + [{"s": {}, "g": [0.3, 0.3, 0.9, 0.0, 1.0, -0.06]}] * 5
    raw = ft.Raw(_raw(take), still=True)
    plain = ft.make_track(raw, "t", neutral_sec=1.0)
    tuned = ft.make_track(raw, "t", profile, neutral_sec=1.0)
    assert _value(plain, 12, "eyeBlinkLeft") == 0 and _value(tuned, 12, "eyeBlinkLeft") == 1
    assert _value(tuned, 17, "mouthPucker") > 0.9 and _value(plain, 17, "mouthPucker") == 0
    assert _value(tuned, 22, "mouthFrownLeft") == 1 and _value(tuned, 22, "mouthFrownRight") == 1
    off = dict(profile, seen={k: False for k in profile["seen"]})
    assert _value(ft.make_track(raw, "t", off, neutral_sec=1.0), 12, "eyeBlinkLeft") == 0


def test_a_bowed_head_does_not_shut_its_eyes():
    """An open eye of a bowed head is lower in the picture; only a gap that is lower than that is a lid going down."""
    assert ft.tilted(0) == 1 and ft.tilted(30) == pytest.approx(0.866, abs=1e-3)
    assert ft.tilted(-30) == ft.tilted(30) and ft.tilted(80) == ft.tilted(ft.TILT_FAR)
    profile = ft.calibrate([ft.Raw(_raw(_rom()))], neutral_sec=1.0)
    low = math.cos(math.radians(40)) * 0.3
    data = _raw(_frames(10) + [{"s": {}, "g": [low, low, 0.9, 0.0, 1.0, 0.0]}] * 6 + [{"s": {}, "g": [0.06, 0.06, 0.9, 0.0, 1.0, 0.0]}] * 6)
    straight = ft.make_track(ft.Raw(data, still=True), "t", profile, neutral_sec=1.0)
    for f in data["frames"][10:]:
        f["h"] = [0, 40, 0]
    bowed = ft.make_track(ft.Raw(data, still=True), "t", profile, neutral_sec=1.0)
    assert _value(straight, 13, "eyeBlinkLeft") > 0.1    # the same gap on a head held straight is a lid half down
    assert _value(bowed, 13, "eyeBlinkLeft") == 0 and _value(bowed, 13, "eyeBlinkRight") == 0
    assert _value(bowed, 19, "eyeBlinkLeft") > 0.9       # eyes that are shut under a bowed head stay shut


def test_a_head_turned_aside_does_not_wink():
    """From aside one open eye is read as a shut one; a face that looks at the camera may wink, and a blink stays."""
    profile = ft.calibrate([ft.Raw(_raw(_rom()))], neutral_sec=1.0)
    wink = {"s": {"eyeBlinkLeft": 0.5}, "g": [0.12, 0.3, 0.9, 0.0, 1.0, 0.0]}
    shut = {"s": {"eyeBlinkLeft": 0.8, "eyeBlinkRight": 0.7}, "g": [0.05, 0.08, 0.9, 0.0, 1.0, 0.0]}
    data = _raw(_frames(10) + [wink] * 6 + [shut] * 6)
    for given in (None, profile):
        ahead = ft.make_track(ft.Raw(data, still=True), "t", given, neutral_sec=1.0)
        assert _value(ahead, 13, "eyeBlinkLeft") > 0.4 and _value(ahead, 13, "eyeBlinkRight") == 0
        for yaw in (-33, 33):
            aside = {**data, "frames": [{**f, "h": [yaw if i >= 10 else 0, 0, 0]} for i, f in enumerate(data["frames"])]}
            track = ft.make_track(ft.Raw(aside, still=True), "t", given, neutral_sec=1.0)
            assert _value(track, 13, "eyeBlinkLeft") == _value(track, 13, "eyeBlinkRight") == 0
            assert _value(track, 19, "eyeBlinkLeft") == _value(track, 19, "eyeBlinkRight") > 0.6


def test_a_broken_profile_is_refused():
    with pytest.raises(ValueError, match="не профиль"):
        ft.check_profile({"gain": {}})
    good = ft.calibrate([ft.Raw(_raw(_rom()))], neutral_sec=1.0)
    with pytest.raises(ValueError, match="усиления"):
        ft.check_profile(dict(good, gain={"notAChannel": 2}))
    with pytest.raises(ValueError, match="кадрам"):
        ft.check_track({"channels": ["a"], "n": 2, "data": [0], "fps": 24})
    whole = {"channels": ["a"], "n": 2, "data": [0, 0], "fps": 24}
    assert ft.check_track({**whole, "unseen": [[0, 2]]})
    for wrong in ([[0, 3]], [[1, 1]], [[0, .5]], ["ab"], [[0]]):
        with pytest.raises(ValueError, match="лица не видно"):
            ft.check_track({**whole, "unseen": wrong})


# ---- the operations through the job contract -------------------------------------------------------------

@pytest.fixture
def face(tmp_path, monkeypatch):
    """The face operations of a fresh state: the runtime named, the worker and the decoder are stand-ins."""
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    model = tmp_path / "face.task"
    model.write_bytes(b"model")
    services.set_runtime(state, "face", {"model": str(model), "python": sys.executable})
    jobs.load_operations(state)
    module = importlib.import_module("buildbible.extensions.workbench.face")
    media = importlib.import_module("buildbible.extensions.workbench.media")
    worker = tmp_path / "bin" / "face_worker.py"
    worker.parent.mkdir()
    worker.write_text(FAKE_WORKER, encoding="utf-8")
    monkeypatch.setattr(module, "WORKER", worker)
    monkeypatch.setattr(media, "_decoder", lambda: ["decoder-not-used"])
    monkeypatch.setattr(media, "_prober", lambda: None)
    monkeypatch.setattr(media, "sound_inside", lambda video, work: "data:audio/webm;base64,AA==" if "voiced" in video.name else "")
    module.configure(state)
    return {"state": state, "module": module, "runs": worker.with_name("runs.txt")}


def _video(companion, name, frames):
    folder = companion.parent / "src"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.mp4").write_text(json.dumps(frames))
    done = jobs.add_asset_file(companion, "owner", name, f"{name}.mp4", folder / f"{name}.mp4")
    return f"{name}@{done['sha']}"


def test_calibrate_keep_the_profile_and_make_a_track_with_it(face, tmp_path):
    companion = tmp_path / "comp"
    companion.mkdir()
    rom = _video(companion, "rom", _rom())
    cal = jobs.start_job(companion, "owner", "face-calibrate", {"take1": rom}, {"neutral_sec": 1.0})
    assert cal["status"] == "preview", cal["error"]
    kept = jobs.keep_output(companion, "agent:test", cal["id"], "profile", "face-profile")
    profile = json.loads((companion / kept["file"]).read_text(encoding="utf-8"))
    assert profile["kind"] == "face-profile" and profile["takes"] == ["rom.mp4"]

    take = _video(companion, "take", _frames(10) + [{"s": {}, "g": [0.08, 0.08, 0.9, 0.0, 1.0, 0.0]}] * 6)
    done = jobs.start_job(companion, "owner", "face-track", {"video": take, "profile": f"face-profile@{kept['sha']}"},
                          {"neutral_sec": 1.0})
    assert done["status"] == "preview", done["error"]
    track = json.loads((companion / "jobs" / done["id"] / done["outputs"]["track"]["file"]).read_text())
    report = json.loads((companion / "jobs" / done["id"] / done["outputs"]["report"]["file"]).read_text(encoding="utf-8"))
    assert track["n"] == 16 and _value(track, 13, "eyeBlinkLeft") == 1
    assert report["profile"] and report["corrections_off"] == [] and report["peaks"][0]["peak"] == 1
    assert done["outputs"]["track"]["file"].endswith("take.face.json")

    runs = int(face["runs"].read_text())
    plain = jobs.start_job(companion, "owner", "face-track", {"video": take}, {"neutral_sec": 1.0})
    assert plain["status"] == "preview" and "без профиля" in plain["progress"]["text"]
    assert int(face["runs"].read_text()) == runs      # the same video is not looked at twice


def test_the_voice_of_a_film_goes_with_its_face(face, tmp_path):
    companion = tmp_path / "comp"
    companion.mkdir()
    for name, sound in (("voiced", "data:audio/webm;base64,AA=="), ("mute", None)):
        done = jobs.start_job(companion, "owner", "face-track", {"video": _video(companion, name, _frames(12))}, {})
        track = json.loads((companion / "jobs" / done["id"] / done["outputs"]["track"]["file"]).read_text())
        assert track.get("sound") == sound


def test_inputs_are_checked_and_a_failure_is_plain(face, tmp_path):
    companion = tmp_path / "comp"
    companion.mkdir()
    take = _video(companion, "take", _frames(5))
    with pytest.raises(ValueError, match="needs inputs"):
        jobs.start_job(companion, "owner", "face-track", {"video": take, "mask": take}, {})
    with pytest.raises(ValueError, match="needs inputs"):
        jobs.start_job(companion, "owner", "face-calibrate", {"take2": take}, {})
    broken = _video(companion, "broken", "broken")
    failed = jobs.start_job(companion, "owner", "face-track", {"video": broken}, {})
    assert failed["status"] == "failed" and "в видео нет кадров" in failed["error"]
    not_profile = jobs.start_job(companion, "owner", "face-track", {"video": take, "profile": take}, {})
    assert not_profile["status"] == "failed" and "Профиль лица не прочитан" in not_profile["error"]


def test_keeping_an_output_never_replaces_an_asset(face, tmp_path):
    companion = tmp_path / "comp"
    companion.mkdir()
    take = _video(companion, "take", _frames(12))
    done = jobs.start_job(companion, "owner", "face-track", {"video": take}, {})
    jobs.keep_output(companion, "owner", done["id"], "track", "take-face")
    with pytest.raises(jobs.Conflict):
        jobs.keep_output(companion, "owner", done["id"], "track", "take-face")
    with pytest.raises(ValueError, match="no output"):
        jobs.keep_output(companion, "owner", done["id"], "nothing", "other")


def test_the_face_of_a_character_is_measured_once_for_the_same_pictures(face, tmp_path):
    """The bench sends pictures of a character with one shape on at a time; the same program that reads videos looks at
    them. A stand-in here: it answers with what it was asked."""
    import base64
    module = importlib.import_module("buildbible.extensions.workbench.face")
    program = tmp_path / "cards_worker.py"
    program.write_text("""
import json, sys
from pathlib import Path
get = lambda k: sys.argv[sys.argv.index(k) + 1]
if Path(get("--cards")).read_bytes().endswith(b"blurred"):
    print("ERROR: лицо не найдено", flush=True); sys.exit(2)
count = Path(__file__).with_name("cards.txt")
count.write_text(count.read_text() + "x" if count.exists() else "x")
Path(get("--out")).write_text(json.dumps({"names": get("--names").split(","), "cell": int(get("--cell"))}))
""", encoding="utf-8")
    keep, module.WORKER = module.WORKER, program
    state = module._STATE
    sheet = lambda data: "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + data).decode()  # what is no JPEG is not looked at
    try:
        first = module.measure_cards(sheet(b"one"), 512, ["jawOpen", "browInnerUp"], state)
        assert first == {"names": ["jawOpen", "browInnerUp"], "cell": 512}
        assert module.measure_cards(sheet(b"one"), 512, ["jawOpen", "browInnerUp"], state) == first
        assert (tmp_path / "cards.txt").read_text() == "x"
        with pytest.raises(ValueError, match="лицо не найдено"):
            module.measure_cards(sheet(b"blurred"), 512, ["jawOpen"], state)
        for bad in (("http://x/y.jpg", 512, ["jawOpen"]), (sheet(b"one"), 5, ["jawOpen"]), (sheet(b"one"), 512, ["--model"])):
            with pytest.raises(ValueError, match="Лист снимков лица"):
                module.measure_cards(*bad, state)
    finally:
        module.WORKER = keep


def test_without_the_runtime_the_operation_says_what_to_set(tmp_path, monkeypatch):
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    jobs.load_operations(state)
    module = importlib.import_module("buildbible.extensions.workbench.face")
    monkeypatch.setattr(module.media, "_decoder", lambda: ["decoder-not-used"])  # a machine without it is told of it first
    module.configure(state)
    found = {o["id"]: o for o in jobs.describe_operations()}
    assert "buildbible runtime set face" in found["face-track"]["problem"]
    assert found["face-track"]["optional"] == ["profile"] and found["face-calibrate"]["optional"] == ["take2", "take3", "take4"]


def test_the_screen_is_a_tool_of_the_studio(tmp_path):
    jobs.load_operations(tmp_path)
    tool = jobs.TOOLS["face"]
    pages = {p.name: p.read_text(encoding="utf-8") for p in Path(tool.ui_dir).glob("*.*js")}
    assert (Path(tool.ui_dir) / tool.ui_entry).is_file() and "'face-track'" in pages["face.mjs"] and "'face-calibrate'" in pages["profile.mjs"]
    assert not [name for name, text in pages.items() if "innerHTML" in text]  # data goes in as text only
    assert "id: 'face'" not in (WEB / "toolview.js").read_text(encoding="utf-8")  # one screen, not the former one beside it


@pytest.mark.requires_local_data
def test_the_real_library_on_the_owners_test_takes(tmp_path):
    """The owner's environment and takes: calibration over the two range-of-motion takes, then the
    emotions take, compared with the tracks the original method made. Where they are is told by the
    environment (BUILDBIBLE_FACE_TAKES, BUILDBIBLE_FACE_PYTHON, BUILDBIBLE_FACE_MODEL), never written here."""
    import os
    where = [os.environ.get(k, "") for k in ("BUILDBIBLE_FACE_TAKES", "BUILDBIBLE_FACE_PYTHON", "BUILDBIBLE_FACE_MODEL")]
    if not all(where):
        pytest.skip("the owner's test takes and face environment are not named on this computer")
    takes, python, model = (Path(w) for w in where)
    if not (takes.is_dir() and python.is_file() and model.is_file()):
        pytest.skip("the owner's test takes or face environment are not on this computer")
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    services.set_runtime(state, "face", {"model": str(model), "python": str(python)})
    jobs.load_operations(state)
    companion = tmp_path / "comp"
    companion.mkdir()
    refs = {}
    for name in ("f01_rom_upper", "f02_rom_mouth", "f03_emotions"):
        refs[name] = f"{name}@{jobs.add_asset_file(companion, 'owner', name, name + '.mp4', takes / (name + '.mp4'))['sha']}"
    cal = jobs.start_job(companion, "owner", "face-calibrate", {"take1": refs["f01_rom_upper"], "take2": refs["f02_rom_mouth"]}, {})
    assert cal["status"] == "preview", cal["error"]
    kept = jobs.keep_output(companion, "owner", cal["id"], "profile", "face-profile")
    done = jobs.start_job(companion, "owner", "face-track", {"video": refs["f03_emotions"], "profile": f"face-profile@{kept['sha']}"}, {})
    assert done["status"] == "preview", done["error"]
    track = json.loads((companion / "jobs" / done["id"] / done["outputs"]["track"]["file"]).read_text())
    ref = json.loads((takes / "cal" / "f03_emotions.arkit.json").read_text())
    width = len(ref["channels"])
    worst = max(abs(_value(track, i, c) - ref["data"][i * width + ref["channels"].index(c)])
                for i in range(ref["n"]) for c in ref["channels"])
    assert track["n"] == ref["n"] and worst < 0.1
