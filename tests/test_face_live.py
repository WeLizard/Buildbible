"""The face played before the camera: what the page makes of a moment (``ui/bench/facelive.mjs``) and what the server makes
of the same take (``face_track.make_track``) are one face, or the character would change after the take is stopped."""
from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from buildbible.extensions.media_workbench import face_track as ft
from buildbible.extensions.media_workbench import face_worker
from buildbible.extensions.workbench import face

BENCH = Path(face.__file__).resolve().parents[1] / "motion_studio" / "ui" / "bench"
CHANNELS = [c for c in ft.ARKIT if c != "tongueOut"]


def rows(n: int, seed: int, lively: float):
    """Measurements as the reader gives them: a face of ordinary measures that moves by ``lively``."""
    dice = random.Random(seed)
    base = {"brow_in_l": (.2, .3, .1), "brow_in_r": (-.2, .3, .1), "brow_out_l": (.45, .32, 0), "brow_out_r": (-.45, .32, 0),
            "eye_l": (.33, 0, 0), "eye_r": (-.33, 0, 0), "nose": (0, -.35, .2), "lip_top": (0, -.55, .15), "lip_low": (0, -.57, .15),
            "corner_l": (.25, -.56, .1), "corner_r": (-.25, -.56, .1), "chin": (0, -.95, .1)}
    out = []
    for f in range(n):
        def stir(v, k=1.0):
            return v + lively * k * (dice.random() - .5)
        points = [stir(v, .16) for key in ft.KEYS for v in base[key]]
        out.append({"ok": 1, "s": [min(1.0, max(0.0, stir(.12, 1.6))) for _ in CHANNELS], "h": [stir(3, 90), stir(-6, 30), stir(1, 20)],
                    "g": [stir(.3, .4), stir(.3, .4), stir(.5, .3), max(0.0, stir(.03, .3)), stir(1.1, .1), stir(0, .1)],
                    "p": [*points, *(stir(0, .4) for _ in range(4))], "at": [.5, .5, .4]})
    return out


def node(script: str, payload) -> object:
    program = shutil.which("node")
    assert program, "нужен Node: им исполняется экран"
    done = subprocess.run([program, "--input-type=module", "-e", script], input=json.dumps(payload), capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("mirror", [False, True])
def test_the_page_and_the_server_see_one_face(mirror):
    calm, frames = rows(9, 1, .02), rows(40, 2, 1.0)
    script = f"""
import {{ readFileSync }} from 'node:fs';
import {{ calmOf, mirrored, readFace }} from {json.dumps((BENCH / 'facelive.mjs').as_uri())};
const d = JSON.parse(readFileSync(0, 'utf8')), calm = calmOf(d.calm);
console.log(JSON.stringify(d.frames.map(r => {{ const f = readFace(r, calm, d.channels); return d.mirror ? mirrored(f) : f; }})));"""
    page = node(script, {"calm": calm, "frames": frames, "channels": CHANNELS, "mirror": mirror})
    same = {"fps": 30, "channels": CHANNELS, "keys": ft.KEYS}
    rest = ft.start_of(ft.Raw({**same, "frames": calm}, still=True), 99)
    track = ft.make_track(ft.Raw({**same, "frames": frames}, still=True), "camera", rest=rest, ahead=True)
    track = ft.mirrored(track) if mirror else track
    width, far = len(track["channels"]), 0.0
    for f, seen in enumerate(page):
        for j, name in enumerate(track["channels"]):
            far = max(far, abs(track["data"][f * width + j] - seen["at"].get(name, 0.0)))
        for i in range(3):
            assert math.isclose(track["head"][f * 3 + i], seen["head"][i], abs_tol=.011)
        for i, v in enumerate(seen["moves"]["data"]):
            assert math.isclose(track["moves"]["data"][f * len(ft.MOVES) + i], v, abs_tol=2e-3), ft.MOVES[i]
        assert all(math.isclose(a, b, abs_tol=2e-3) for a, b in zip(track["moves"]["rest"], seen["moves"]["rest"]))
    assert far < 3e-3
    assert max(track["data"]) > .9  # the faces of this check do move


def test_the_page_and_the_reader_hold_on_to_the_same_square():
    """By the eyes and the mouth: a cap over the forehead and an open jaw do not move it."""
    dice = random.Random(4)
    points = [[dice.uniform(300, 500), dice.uniform(200, 420), 0.0] for _ in range(478)]
    other = [list(q) for q in points]
    for i in (10, 152, 234, 454, 172, 397):  # the top, the chin, the cheeks and the jaw
        other[i] = [other[i][0] * 1.4, other[i][1] * 1.4, 0.0]
    script = f"""
import {{ readFileSync }} from 'node:fs';
import {{ held }} from {json.dumps((BENCH / 'facelive.mjs').as_uri())};
console.log(JSON.stringify(JSON.parse(readFileSync(0, 'utf8')).map(held)));"""
    page = node(script, [points, other])
    assert page[0] == page[1] == pytest.approx(face_worker.held(points))


def test_a_take_becomes_a_track_and_a_mirror_changes_sides():
    calm, frames = rows(9, 1, .02), rows(60, 3, 1.0)
    frames[10] = {"ok": 0, "s": None, "h": None, "g": None, "p": None, "at": None}
    ask = {"fps": 30, "channels": CHANNELS, "calm": calm, "frames": frames}
    straight, back = face.take(ask), face.take({**ask, "mirror": True})
    assert ft.check_track(straight)["n"] == 60 and straight["face_found"] < 1
    left, right = (straight["channels"].index(f"mouthSmile{s}") for s in ("Left", "Right"))
    width = len(straight["channels"])
    assert [back["data"][f * width + left] for f in range(60)] == [straight["data"][f * width + right] for f in range(60)]
    assert back["head"][0::3] == [-v for v in straight["head"][0::3]] and back["head"][1::3] == straight["head"][1::3]
    assert ft.mirrored(back) == straight
    assert face.take({**ask, "read": list(range(0, 60, 2))})["n"] == 60
    assert straight["at"][:3] == [.5, .5, .4] and straight["at"][30:33] == [0, 0, 0] and len(straight["at"]) == 180


@pytest.mark.parametrize("change, says", [({"frames": []}, "нет кадров"), ({"fps": 0}, "частота"), ({"channels": ["ear"]}, "каналы"), ({"read": [0, 5]}, "моменты"), ({"read": 3}, "моменты"),
                                          ({"calm": [{"ok": 0}]}, "не найдено"), ({"frames": [{"ok": 1, "s": [1], "h": [0, 0, 0], "g": [1], "p": []}]}, "не прочитана")])
def test_a_broken_take_is_refused_in_words(change, says):
    ask = {"fps": 30, "channels": CHANNELS, "calm": rows(5, 1, .02), "frames": rows(5, 2, .5), **change}
    with pytest.raises(ValueError, match=says):
        face.take(ask)
