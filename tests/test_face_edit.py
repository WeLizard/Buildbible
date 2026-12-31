"""What a person changes in a face track: the page counts it on every move of a slider (``face_video/ui/edit.mjs``), the
server counts what is saved (``media_workbench/face_edit.py``). Every rule is checked on both, or the face in the window
would not be the one in the file."""
from __future__ import annotations

import json
import math
import random

import pytest
from test_face_live import node

from buildbible.extensions.media_workbench import face_edit as fe
from buildbible.extensions.media_workbench import face_track as ft
from buildbible.extensions.workbench import face_tool

EDIT = face_tool.UI_DIR / "edit.mjs"
FPS, N = 24.0, 120


def track(**courses):
    """A track of five seconds: every channel trembles a little; the named ones go as they are told."""
    dice = random.Random(5)
    data = [round(ft.clip01(courses[c][i] if c in courses else .2 + .2 * math.sin(i / 14 + j) + dice.gauss(0, .012)), 4) for i in range(N) for j, c in enumerate(ft.ARKIT)]
    return {"source": "face_landmarker:x.mp4", "fps": FPS, "channels": ft.ARKIT, "n": N, "data": data, "face_found": 1.0,
            "head": [round(12 * math.sin(i / 20 + k) + dice.gauss(0, .3), 2) for i in range(N) for k in range(3)],
            "moves": {"names": ft.MOVES, "data": [round(.05 * math.sin(i / 11 + k), 4) for i in range(N) for k in range(len(ft.MOVES))], "rest": [.1] * len(ft.MOVES)}}


def both(read, edit):
    """The track with the changes, counted by the server; the page must come to the same numbers."""
    done = fe.edited(read, fe.check(edit, read["channels"]))
    page = node(f"import {{ readFileSync }} from 'node:fs'; import {{ edited, still }} from {json.dumps(EDIT.as_uri())};"
                "const d = JSON.parse(readFileSync(0, 'utf8')); console.log(JSON.stringify(edited(d.track, { ...still(), ...d.edit })));", {"track": read, "edit": edit})
    assert set(page) == set(done)
    for name in ("data", "head"):
        assert page[name] == pytest.approx(done[name], abs=1.5e-4 if name == "data" else 1.5e-2)
    assert page["moves"]["data"] == pytest.approx(done["moves"]["data"], abs=1.5e-4)
    if "hand" in done:
        assert page["hand"]["names"] == done["hand"]["names"] and page["hand"]["data"] == pytest.approx(done["hand"]["data"], abs=1.5e-4)
    return done


def course(of, channel):
    if channel in fe.HEAD:
        return of["head"][fe.HEAD.index(channel)::3]
    return of["data"][of["channels"].index(channel)::len(of["channels"])]


def key(c, t, v, spread=.25):
    return {"c": c, "t": t, "v": v, "spread": spread}


def test_nothing_is_changed_by_sliders_at_their_zero_and_by_a_lock_alone():
    read = track()
    assert both(read, {}) == read and both(read, {"held": ["mouth"]}) == read
    assert "edit" not in fe.edited({**read, "edit": {"calm": 1}, "hand": {}}, fe.check({}, ft.ARKIT)), "what was changed before is not in a track made anew"


def test_the_trembling_goes_and_a_blink_stays():
    dice = random.Random(1)
    blink = [{50: .6, 51: 1, 52: 1, 53: .6}.get(i, 0) for i in range(N)]
    brow = [.5 + dice.gauss(0, .02) for _ in range(N)]
    out = both(track(eyeBlinkLeft=blink, browInnerUp=brow), {"calm": .5})
    step = lambda line: sum(abs(b - a) for a, b in zip(line, line[1:]))
    assert step(course(out, "browInnerUp")) < .35 * step(brow)
    lid = course(out, "eyeBlinkLeft")
    assert lid[50:54] == [.6, 1, 1, .6] and not any(lid[:50]) and not any(lid[54:]), "the blink is what it was, and the frames beside it know nothing of it"


def test_a_stronger_expression_leaves_the_lids_the_look_and_the_head():
    read = track(mouthSmileLeft=[.3] * N, eyeBlinkLeft=[.4] * N, eyeLookInLeft=[.2] * N, jawOpen=[.9] * N)
    out = both(read, {"gain": 1.5})
    assert course(out, "mouthSmileLeft") == [.45] * N and set(course(out, "jawOpen")) == {1.0}
    assert course(out, "eyeBlinkLeft") == [.4] * N and course(out, "eyeLookInLeft") == [.2] * N and out["head"] == read["head"]
    assert out["moves"]["data"] == pytest.approx([round(v * 1.5, 4) for v in read["moves"]["data"]], abs=2e-4), "how far the face went is told as much further"
    # what the reader gave above the top already is not cut
    assert course(fe.edited({**read, "data": [1.2] * len(read["data"])}, fe.check({"gain": 1.5}, ft.ARKIT)), "jawOpen")[0] == 1.2


def test_a_part_may_be_calm_and_a_part_may_be_held():
    read = track()
    out = both(read, {"calm": .4, "gain": 1.3, "off": ["eyes", "head"], "held": ["mouth"]})
    assert not any(course(out, "eyeBlinkLeft")) and not any(out["head"])
    assert course(out, "jawOpen") == course(read, "jawOpen") and course(out, "browInnerUp") != course(read, "browInnerUp")


def test_a_key_moves_the_course_round_itself_only():
    read = track(jawOpen=[.2] * N)
    out = both(read, {"keys": [key("jawOpen", 2, .9), key("headYaw", 1, -40, .5)]})
    jaw, yaw = course(out, "jawOpen"), course(out, "headYaw")
    assert jaw[48] == .9 and jaw[42] == .2 and jaw[54] == .2 and jaw[45] == jaw[51] == pytest.approx(.55, abs=.01)
    assert yaw[24] == -40 and yaw[:12] == course(read, "headYaw")[:12] and yaw[37:] == course(read, "headYaw")[37:]
    assert out["hand"]["names"] == ["jawOpen"] and out["hand"]["data"][48] == pytest.approx(.7)
    assert out["moves"] == read["moves"], "a value given by a person is no measurement of the face"


def test_between_two_keys_that_stand_close_the_course_goes_straight():
    out = course(both(track(jawOpen=[0] * N), {"keys": [key("jawOpen", 1, .8, .3), key("jawOpen", 1.5, .8, .3), key("jawOpen", 4, 1, .1)]}), "jawOpen")
    assert set(out[24:37]) == {.8} and not any(out[50:90]) and out[96] == 1, "and falls back between the ones that stand apart"
    # a key of a part that is made calm waits for the part
    off = both(track(jawOpen=[0] * N), {"off": ["mouth"], "keys": [key("jawOpen", 1, .8)]})
    assert not any(course(off, "jawOpen")) and "hand" not in off


def test_keys_at_the_ends_and_beyond_them():
    out = course(both(track(jawOpen=[.1] * N), {"keys": [key("jawOpen", 0, .7), key("jawOpen", 99, .6)]}), "jawOpen")
    assert out[0] == .7 and out[-1] == .6 and out[60] == .1


def test_the_last_of_two_keys_at_one_moment_counts():
    keys = [key("jawOpen", 2, .9), key("jawOpen", 2, .4)]
    assert course(both(track(jawOpen=[.1] * N), {"keys": keys}), "jawOpen")[48] == .4
    assert [k["v"] for k in fe.check({"keys": keys}, ft.ARKIT)["keys"]] == [.4]


@pytest.mark.parametrize("bad, words", [
    ([], "описаны неверно"), ({"speed": 1}, "незнакомое: speed"), ({"calm": 2}, "Приглушить дрожь"), ({"gain": 0}, "Усилить эмоцию"), ({"gain": float("nan")}, "Усилить эмоцию"),
    ({"calm": True}, "Приглушить дрожь"), ({"off": ["ears"]}, "части лица"), ({"held": "mouth"}, "части лица"), ({"keys": [1]}, "ключи руками"),
    ({"keys": [{"c": "earLeft", "t": 0, "v": 1}]}, "нет канала"), ({"keys": [{"c": "jawOpen", "t": 0, "v": 1.2}]}, "jawOpen"), ({"keys": [{"c": "headYaw", "t": 0, "v": 120}]}, "headYaw"),
    ({"keys": [{"c": "jawOpen", "t": -1, "v": 1}]}, "время ключа"), ({"keys": [{"c": "jawOpen", "t": 0, "v": 1, "spread": 9}]}, "охват ключа")])
def test_changes_that_make_no_sense_are_refused_in_words(bad, words):
    with pytest.raises(ValueError, match=words):
        fe.check(bad, ft.ARKIT)
