"""«Перенести движение и проверить»: the bench's own carrying of a movement, started without a window for an agent."""
import json
import math
import struct
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from buildbible.extensions.motion_studio import checks, engine_exec, glb_utils, loop_utils, take_sheet, two_view, worker
from buildbible.extensions.workbench import face, motion, motion_carry
from buildbible.onboarding import jobs

MAN = checks.SCRIPT.parent / "ui" / "figures" / "man.glb"
HEAD = "mixamorig:Head"
FPS, N = 24, 49
BONES = {  # a figure of 1.7 m in a T-pose: x to its left, y up, z ahead
    "Hips": (0, .95, 0), "Spine": (0, 1.05, 0), "Spine1": (0, 1.17, 0), "Spine2": (0, 1.28, 0), "Neck": (0, 1.43, 0), "Head": (0, 1.5, .02),
    "LeftShoulder": (.06, 1.4, 0), "LeftArm": (.17, 1.4, 0), "LeftForeArm": (.43, 1.4, 0), "LeftHand": (.68, 1.4, 0),
    "LeftUpLeg": (.09, .9, 0), "LeftLeg": (.09, .5, .01), "LeftFoot": (.09, .09, 0), "LeftToeBase": (.09, .02, .12),
}


def turn_x(angle):
    c, s = np.cos(angle), np.sin(angle)
    zero, one = np.zeros_like(c), np.ones_like(c)
    return np.stack([np.stack([one, zero, zero], -1), np.stack([zero, c, -s], -1), np.stack([zero, s, c], -1)], -2)


REST = {n: np.array(BONES.get(n) or [-BONES[n.replace("Right", "Left")][0], *BONES[n.replace("Right", "Left")][1:]], float)
        for n, _ in two_view.NAMES if n in BONES or n.replace("Right", "Left") in BONES}


def write_walk(path):
    """A bare skeleton that marches on the spot: thighs swing, knees bend, everything else hangs still."""
    phase = 2 * math.pi * np.arange(N) / 24
    turn = {n: np.repeat(np.eye(3)[None], N, 0) for n in REST}
    for side, sign in (("Left", 1), ("Right", -1)):
        lift = np.maximum(0, sign * np.sin(phase)) * .7
        turn[f"{side}UpLeg"] = turn_x(-lift)
        turn[f"{side}Leg"] = turn_x(lift)
        for end in ("Foot", "ToeBase"):
            turn[f"{side}{end}"] = turn_x(lift * 0)
    two_view.write_glb(path, REST, turn, np.repeat(REST["Hips"][None], N, 0), FPS, "march")
    return path


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    return write_walk(tmp_path_factory.mktemp("walk") / "walk.glb")


def carried(tmp_path, inputs, **params):
    out = tmp_path / "out"
    out.mkdir()
    made = motion_carry._run(inputs, motion_carry.CarryParams(**{"film": False, **params}), out, tmp_path)
    assert sorted(p.name for p in out.iterdir()) == sorted(["clip.glb", "report.json", "sheet.png", *(["clip.mp4"] if "film" in made else [])])  # nothing of the work is left
    return made, json.loads(made["report"].read_text(encoding="utf-8"))


def test_a_movement_is_laid_on_another_skeleton_and_looked_over(walk, tmp_path):
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, name="марш", frames=4)
    assert report["carried"] and report["character"]["name"] == "man.glb" and report["character"]["skin"]
    assert report["clip"]["name"] == "марш" and report["clip"]["frames"] == N and report["clip"]["fps"] == FPS
    assert report["like_video"] is None  # no video was read with this movement, so nothing is claimed
    assert report["sheet"] == {"frames": [0, 16, 32, 48], "columns": ["спереди", "сбоку"]}  # a figure without shapes of a face
    raw = made["clip_glb"].read_bytes()
    told = json.loads(raw[20:20 + int.from_bytes(raw[12:16], "little")])
    assert "марш" in [a["name"] for a in told["animations"]] and told["meshes"]  # the character itself goes out with it
    picture = np.asarray(Image.open(made["sheet"]).convert("RGB")).reshape(-1, 3)
    assert len(np.unique(picture, axis=0)) > 200  # a figure stands there, not an empty room


def test_without_a_character_the_movement_is_looked_over_on_its_own_bones(walk, tmp_path):
    made, report = carried(tmp_path, {"motion": walk}, frames=2)
    assert not report["carried"] and not report["character"]["skin"] and report["surface"] == []
    assert report["sheet"]["columns"] == ["спереди", "сбоку"]  # no face is promised where none is drawn
    assert Image.open(made["sheet"]).size[1] == 300


def _without_clips(source, target):
    """The same model with its animations taken out: a character that has never moved."""
    raw = source.read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + size])
    assert doc.pop("animations")
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    rest = raw[20 + size:]
    target.write_bytes(raw[:8] + struct.pack("<II", 20 + len(text) + len(rest), len(text)) + b"JSON" + text + rest)
    return target


def test_a_file_without_a_movement_is_refused_in_words(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="нет ни одного клипа"):
        motion_carry._run({"motion": _without_clips(MAN, tmp_path / "still.glb")}, motion_carry.CarryParams(), out, tmp_path)
    assert list(out.iterdir()) == []


def test_a_clip_that_is_not_there_is_named_with_those_that_are(walk, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="нет клипа «бег»; есть: march"):
        motion_carry._run({"motion": walk}, motion_carry.CarryParams(clip="бег"), out, tmp_path)


def _assembly(path, **saved):
    path.write_text(json.dumps({"schema": "motion-bench/v1", **saved}), encoding="utf-8")
    return path


def test_a_correction_an_agent_wrote_goes_into_the_clip(walk, tmp_path):
    """The memo of the tool shows such a file: only what is changed, the rest is filled in."""
    clips = {}
    for name in ("plain", "bent"):
        out = tmp_path / name
        out.mkdir()
        inputs = {"motion": walk, "character": MAN}
        if name == "bent":
            keys = [{"t": 0.4, "v": [0, 0, 0]}, {"t": 0.8, "v": [0, 40, 0]}, {"t": 1.2, "v": [0, 0, 0]}]
            inputs["assembly"] = _assembly(tmp_path / "fix.bench.json", layers=[{"name": "Head", "bones": {HEAD: {"r": keys}}}])
        made = motion_carry._run(inputs, motion_carry.CarryParams(), out, tmp_path)
        clips[name] = json.loads(made["report"].read_text(encoding="utf-8")), made["clip_glb"].read_bytes()
    assert not clips["plain"][0]["done"]["by_hand"] and clips["bent"][0]["done"]["by_hand"]
    assert HEAD in clips["bent"][0]["character"]["bones"]["head"]
    assert clips["plain"][1] != clips["bent"][1]


@pytest.mark.parametrize("saved,said", [
    ({"layers": [{"name": "x", "bones": {"Elbow": {"r": [{"t": 0, "v": [0, 0, 0]}]}}}]}, "кости, которых нет у персонажа: Elbow"),
    ({"layers": [{"name": "x", "shapes": {"frown": [{"t": 0, "v": [1]}]}}]}, "формы лица, которых нет у персонажа: frown"),
    ({"autos": {"sway:wings": {"on": True}}}, "сам не умеет: sway:wings"),
])
def test_a_correction_of_what_is_not_there_is_refused_in_words(walk, tmp_path, saved, said):
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match=said):
        motion_carry._run({"motion": walk, "character": MAN, "assembly": _assembly(tmp_path / "fix.bench.json", **saved)},
                          motion_carry.CarryParams(), out, tmp_path)


def test_without_node_the_operation_says_what_it_needs(monkeypatch):
    monkeypatch.setattr(motion_carry.programs, "find", lambda entry: None)
    assert "Node" in motion_carry.problem()


def test_an_old_node_is_told_apart(monkeypatch):
    monkeypatch.setattr(motion_carry.programs, "find", lambda entry: sys.executable)
    monkeypatch.setattr(motion_carry, "_NODE_AGE", {sys.executable: 16})
    assert "найден 16" in motion_carry.problem()


def test_the_operation_is_offered_by_the_studio():
    motion.configure(None)
    operation = jobs.OPERATIONS[motion_carry.CARRY]
    assert operation.inputs == ["motion"] and operation.derives
    assert set(operation.optional) == {"character", "video", "assembly", "physics", "other", "face", "prop", "target"} and operation.extra_outputs == ["film"]
    assert {*operation.inputs, *operation.optional, *operation.outputs, *operation.extra_outputs} == set(operation.labels)
    assert motion_carry.CARRY in jobs.TOOLS["motion-studio"].operations


def test_the_face_of_a_character_is_measured_once_for_the_screen_and_for_an_agent(tmp_path):
    body, other = tmp_path / "body.glb", tmp_path / "other.glb"
    body.write_bytes(b"one"), other.write_bytes(b"two")
    assert face.face_of_character(tmp_path, body) is None
    face.remember_face(tmp_path, body, {"names": ["curve"], "rest": [.1], "change": {}})
    copy = tmp_path / "copy.glb"  # a job gets its own copy of the file
    copy.write_bytes(b"one")
    assert face.face_of_character(tmp_path, copy)["rest"] == [.1]
    assert face.face_of_character(tmp_path, other) is None
    assert face.face_of_character(None, body) is None


def _refused(tmp_path, inputs, said, **params):
    out = tmp_path / f"no{len(list(tmp_path.iterdir()))}"
    out.mkdir()
    with pytest.raises(ValueError, match=said):
        motion_carry._run(inputs, motion_carry.CarryParams(**params), out, tmp_path)
    assert list(out.iterdir()) == []


def _nod(degrees=40):
    keys = [{"t": 0.4, "v": [0, 0, 0]}, {"t": 0.8, "v": [0, degrees, 0]}, {"t": 1.2, "v": [0, 0, 0]}]
    return [{"name": "Кивок", "bones": {HEAD: {"r": keys}}}]


def _turns(path):
    """How each bone of a clip turns, by the bone's name."""
    doc, raw = glb_utils.split_glb(Path(path).read_bytes())
    clip = doc["animations"][-1]
    return {doc["nodes"][c["target"]["node"]]["name"]: glb_utils.read_accessor(doc, raw, clip["samplers"][c["sampler"]]["output"])
            for c in clip["channels"] if c["target"]["path"] == "rotation"}


@pytest.mark.parametrize("psd", [{}, {"psd": False}])
def test_volume_is_measured_on_the_recipient_and_written_to_its_glb(walk, tmp_path, psd):
    settings = {"zone": "leg", "lift": 0.6, "compression": 0.4, "spread": 0.75, **psd}
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, edits={"volume": settings})
    layer = report["done"]["volume"]
    assert layer["settings"] == settings
    assert sorted(layer["targets"]) == ["BB_Volume_legL_Lift", "BB_Volume_legR_Lift"]
    raw = made["clip_glb"].read_bytes()
    model = json.loads(raw[20:20 + int.from_bytes(raw[12:16], "little")])
    weights = [c["target"]["node"] for c in model["animations"][0]["channels"] if c["target"]["path"] == "weights"]
    assert len(weights) == 1
    mesh = model["meshes"][model["nodes"][weights[0]]["mesh"]]
    assert mesh["extras"]["targetNames"] == layer["targets"]


@pytest.mark.parametrize("as_assembly", [False, True])
def test_psd_mode_survives_carry_and_reports_the_sheet_frames(walk, tmp_path, as_assembly):
    inputs = {"motion": walk, "character": MAN}
    settings = {"zone": "leg", "lift": 1, "compression": 0.4, "spread": 0.75, "psd": True}
    params = {} if as_assembly else {"edits": {"volume": settings}}
    if as_assembly:
        inputs["assembly"] = _assembly(tmp_path / "psd.bench.json", layers=[{"name": "Объём", "volume": settings}])
    made, report = carried(tmp_path, inputs, frames=4, **params)
    volume = report["done"]["volume"]
    assert volume["settings"] == settings
    assert volume["targets"]
    assert [row["frame"] for row in volume["frames"]] == report["sheet"]["frames"]
    joints = [joint for row in volume["frames"] for joint in row["joints"]]
    assert joints and {joint["key"] for joint in joints} == {"legL", "legR"}
    assert all(math.isfinite(joint[key]) for joint in joints for key in ("before", "after", "angle"))
    assert any(abs(joint["after"] - joint["before"]) > 0.1 for joint in joints)
    model, _ = glb_utils.split_glb(made["clip_glb"].read_bytes())
    targets = {name for mesh in model["meshes"] for name in mesh.get("extras", {}).get("targetNames", [])}
    assert set(volume["targets"]) <= targets


@pytest.mark.parametrize("as_assembly", [False, True])
def test_psd_mode_requires_a_boolean(walk, tmp_path, as_assembly):
    inputs = {"motion": walk, "character": MAN}
    settings = {"psd": "true"}
    params = {} if as_assembly else {"edits": {"volume": settings}}
    if as_assembly:
        inputs["assembly"] = _assembly(tmp_path / "bad.bench.json", layers=[{"volume": settings}])
    _refused(tmp_path, inputs, r"(?i)psd.*true.*false", **params)


def test_assembly_rejects_multiple_volume_layers(walk, tmp_path):
    saved = _assembly(tmp_path / "duplicate.bench.json", layers=[
        {"volume": {"zone": "arm"}, "on": False},
        {"volume": {"zone": "leg", "psd": True}},
    ])
    _refused(tmp_path, {"motion": walk, "character": MAN, "assembly": saved}, "уже есть слой объёма")


def test_corrections_go_with_the_order_itself_without_a_file(walk, tmp_path):
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, edits={"layers": _nod(), "range": [0.5, 1.5]})
    assert report["done"]["by_hand"] and report["clip"]["seconds"] == 1.0
    assert report["clip"]["piece_of_movement"] == {"from_frame": 12, "to_frame": 36, "whole_seconds": 2.0}
    _refused(tmp_path, {"motion": walk, "character": MAN}, "движение длится 2 с", edits={"range": [5, 6]})
    _refused(tmp_path, {"motion": walk, "character": MAN}, "начало и конец", edits={"range": [1]})


def test_an_agent_tells_how_fast_the_clip_goes_and_the_feet_are_held_to_that_floor(walk, tmp_path):
    """The number a person finds on the screen by the moving floor (V-181), given in words."""
    given = {"motion": walk, "character": MAN}
    for name in ("plain", "loose", "held"):
        (tmp_path / name).mkdir()
    _, plain = carried(tmp_path / "plain", given, frames=2)
    assert "speed" not in plain, "one who marches on the spot goes nowhere"
    made, loose = carried(tmp_path / "loose", given, frames=2, hold_feet=False, edits={"speed": 0.8})
    assert loose["speed"]["m_s"] == pytest.approx(0.8, abs=0.02) and loose["speed"]["by_feet"] == 0 and loose["speed"]["in_place"]
    assert loose["speed"]["foot_off_mark_cm"] > 3 * loose["speed"]["allowed_cm"] and any(m["kind"] == "slide" for m in loose["findings"])
    raw = made["clip_glb"].read_bytes()
    assert json.loads(raw[20:20 + int.from_bytes(raw[12:16], "little")])["scenes"][0]["extras"]["speed_m_s"] == 0.8
    _, held = carried(tmp_path / "held", given, frames=2, edits={"speed": 0.8})
    assert held["done"]["feet_held"] and held["speed"]["foot_off_mark_cm"] < loose["speed"]["foot_off_mark_cm"] / 2
    for wrong in (-1, 40, "быстро"):
        _refused(tmp_path, given, "speed в правках", edits={"speed": wrong})


def test_a_hand_is_put_right_over_a_stretch_by_the_name_of_what_is_done(walk, tmp_path):
    for name in ("plain", "made"):
        (tmp_path / name).mkdir()
    raised = [{"name": "Рука", "bones": {HEAD.replace("Head", "RightArm"): {"r": [{"t": 0, "v": [0, 0, 50]}]}}}]
    plain, _ = carried(tmp_path / "plain", {"motion": walk, "character": MAN}, frames=2, edits={"layers": raised})
    made, report = carried(tmp_path / "made", {"motion": walk, "character": MAN}, frames=2, step_feet=True,
                           edits={"layers": raised, "hands": [{"do": "stay", "side": "L", "at": 0.5}, {"do": "grip", "side": "L", "at": 0.5, "bend": 40}]})
    was, now = _turns(plain["clip_glb"]), _turns(made["clip_glb"])
    moved = {bone for bone, turns in now.items() if bone not in was or abs(turns - was[bone]).max() > 0.02}
    assert any("LeftArm" in bone for bone in moved) and any("LeftHandIndex" in bone for bone in moved)
    assert all("Left" in bone for bone in moved), f"only this arm is touched: {sorted(moved)}"
    assert report["done"]["steps_made"] == [], "a walk has no slides to make steps of"
    _refused(tmp_path, {"motion": walk, "character": MAN}, "нельзя сделать «wave»", edits={"hands": [{"do": "wave", "side": "L"}]})
    _refused(tmp_path, {"motion": walk, "character": MAN}, "hands в правках — список", edits={"hands": {"do": "grip"}})


def test_a_part_of_the_body_is_taken_from_another_movement(walk, tmp_path):
    """The other movement is the same walk with a nod: only the head may differ from the plain one."""
    (tmp_path / "nod").mkdir()
    nod = motion_carry._run({"motion": walk, "character": MAN}, motion_carry.CarryParams(frames=2, edits={"layers": _nod()}), tmp_path / "nod", tmp_path)["clip_glb"]
    (tmp_path / "plain").mkdir()
    plain = motion_carry._run({"motion": walk, "character": MAN}, motion_carry.CarryParams(frames=2), tmp_path / "plain", tmp_path)["clip_glb"]
    made, report = carried(tmp_path, {"motion": walk, "character": MAN, "other": nod}, frames=2, other_parts="head")
    assert report["done"]["from_other_clip"]
    was, now = _turns(plain), _turns(made["clip_glb"])
    apart = {name: float(np.abs(np.abs(np.sum(was[name] * now[name], -1)) - 1).max()) for name in now if len(was.get(name, ())) == len(now[name])}
    assert apart[HEAD] > .01 and all(gap < 1e-3 for name, gap in apart.items() if "Leg" in name or "Arm" in name), apart
    _refused(tmp_path, {"motion": walk, "character": MAN, "other": nod}, "нужны вместе")
    _refused(tmp_path, {"motion": walk, "character": MAN}, "нужны вместе", other_parts="head")
    _refused(tmp_path, {"motion": walk, "character": MAN, "other": nod}, "wings", other_parts="wings")


@pytest.mark.parametrize("part,word", [("hands", "кисть"), ("feet", "стопа")])
def test_hands_and_feet_are_drawn_close(walk, tmp_path, part, word):
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, closeup=part)
    assert [c.split(":")[0] for c in report["sheet"]["columns"]] == [f"левая {word}", f"правая {word}"]
    picture = np.asarray(Image.open(made["sheet"]).convert("L"), float)
    assert picture[:, picture.shape[1] // 3:].std() > 10  # something is drawn beside the face


FACE = ["jawOpen", "mouthSmileLeft", "mouthSmileRight", "cheekSquintLeft", "cheekSquintRight", "browInnerUp"]


@pytest.fixture(scope="module")
def speaker(tmp_path_factory):
    """The figure with shapes of a face, and with no movement of its own."""
    raw = _without_clips(MAN, tmp_path_factory.mktemp("speaker") / "speaker.glb").read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    doc, body = json.loads(raw[20:20 + size]), bytearray(raw[28 + size:])
    part = doc["meshes"][0]["primitives"][0]
    place = doc["accessors"][part["attributes"]["POSITION"]]
    view = doc["bufferViews"][place["bufferView"]]
    points = np.frombuffer(bytes(body), "<f4", place["count"] * 3, view.get("byteOffset", 0) + place.get("byteOffset", 0)).reshape(-1, 3)
    part["targets"] = []
    for n, _name in enumerate(FACE):
        moved = np.zeros_like(points)
        moved[points[:, 1] > .93, n % 3] = .01
        body += b"\0" * (-len(body) % 4)
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(body), "byteLength": moved.nbytes})
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126, "count": len(points), "type": "VEC3",
                                 "min": moved.min(0).tolist(), "max": moved.max(0).tolist()})
        part["targets"].append({"POSITION": len(doc["accessors"]) - 1})
        body += moved.tobytes()
    doc["meshes"][0]["extras"] = {"targetNames": FACE}
    doc["buffers"][0]["byteLength"] = len(body)
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    body += b"\0" * (-len(body) % 4)
    path = tmp_path_factory.mktemp("face") / "speaker.glb"
    path.write_bytes(raw[:8] + struct.pack("<II", 28 + len(text) + len(body), len(text)) + b"JSON" + text + struct.pack("<I", len(body)) + b"BIN\0" + bytes(body))
    return path


def _speech(path, seconds=3.0, fps=60):
    """A mouth that opens and closes twice a second."""
    n = round(seconds * fps)
    jaw = .5 - .5 * np.cos(np.arange(n) * 4 * math.pi / fps)
    path.write_text(json.dumps({"source": "audio2face:test", "fps": fps, "channels": ["jawOpen"], "n": n, "data": jaw.round(4).tolist(), "head": [0.0] * (3 * n)}), encoding="utf-8")
    return path


def _strengths(path):
    """How strong every shape of the face is in the clip: name -> (times, values)."""
    raw = path.read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    doc, body = json.loads(raw[20:20 + size]), raw[28 + size:]

    def read(i):
        a = doc["accessors"][i]
        v = doc["bufferViews"][a["bufferView"]]
        return np.frombuffer(body, "<f4", a["count"], v.get("byteOffset", 0) + a.get("byteOffset", 0))
    clip = doc["animations"][-1]
    track = next(c for c in clip["channels"] if c["target"]["path"] == "weights")
    sampler = clip["samplers"][track["sampler"]]
    return read(sampler["input"]), dict(zip(FACE, read(sampler["output"]).reshape(-1, len(FACE)).T))


def test_a_voice_goes_on_a_figure_that_only_stands(speaker, tmp_path):
    """Lips need no movement: the character himself stands for it, as long as the speech is."""
    made, report = carried(tmp_path, {"motion": speaker, "face": _speech(tmp_path / "line.face.json")}, frames=3, closeup="face",
                           edits={"layers": [{"feel": {"id": "joy", "at": 1, "len": 1}}, {"feel": {"code": "1E", "at": 2.2, "len": .6}}]})
    assert report["clip"]["seconds"] == pytest.approx(3, abs=.05) and report["done"]["face"]["from_frame"] == 0
    assert report["sheet"]["columns"] == ["лицо прямо", "лицо вполоборота"] and {45, 75} <= set(report["sheet"]["frames"])  # where the feelings are held
    times, strong = _strengths(made["clip_glb"])
    at = lambda name, t: float(np.interp(t, times, strong[name]))  # noqa: E731
    assert at("jawOpen", .25) > .3 > .1 > at("jawOpen", .5)  # the mouth opens twice a second
    assert at("mouthSmileLeft", 1.5) > .2 and at("mouthSmileLeft", .5) < .01  # the smile is held where it was asked for
    assert at("jawOpen", 1.5) < .1 and at("jawOpen", 1.75) > .3  # and leaves the mouth to the words
    assert at("browInnerUp", 2.5) > .5 > .01 > at("browInnerUp", 1.5)
    assert report["character"]["feelings"][0] == "joy"


def test_a_voice_longer_than_a_movement_is_told_of(walk, speaker, tmp_path):
    long = _speech(tmp_path / "long.face.json", 5)
    _, report = carried(tmp_path, {"motion": walk, "character": speaker, "face": long}, frames=2)
    assert report["clip"]["seconds"] == pytest.approx(6, abs=.1)  # a step that repeats goes on under it, by whole rounds
    assert "left_out_s" not in report["done"]["face"]


def test_a_face_that_cannot_be_put_on_is_refused_in_words(walk, speaker, tmp_path):
    good, bad = _speech(tmp_path / "a.face.json"), tmp_path / "b.face.json"
    bad.write_text("{}", encoding="utf-8")
    _refused(tmp_path, {"motion": walk, "character": speaker, "face": bad}, "не дорожка лица")
    _refused(tmp_path, {"motion": walk, "character": MAN, "face": good}, "нет форм лица")
    _refused(tmp_path, {"motion": walk, "character": speaker, "face": good}, "раньше этого лицо", face_at_s=9)
    _refused(tmp_path, {"motion": walk, "character": speaker}, "joy — радость", edits={"layers": [{"feel": {"id": "радость"}}]})
    _refused(tmp_path, {"motion": walk, "character": speaker}, "нет такой единицы действия", edits={"layers": [{"feel": {"code": "99"}}]})


@pytest.mark.parametrize("face,seen,named", [
    (60, {"x": .5, "y": .3, "side": .2, "seen": True}, ["кадр ролика", "лицо ролика над лицом персонажа"]),
    (0, {"x": .5, "y": .3, "side": .2, "seen": True}, ["кадр ролика", "лицо ролика"]),
    (60, None, ["кадр ролика", "лицо персонажа"])])
def test_the_sheet_says_whose_faces_stand_on_it(tmp_path, face, seen, named):
    lines = [[[10, 10, 20, 90]], [[10, 10, 20, 90]]]
    told = {"row": 120, "sharp": 1, "wide": 100, "face": face, "close": "", "bare": not face, "materials": [],
            "shots": [{"frame": 0, "time": 0, "lines": lines, **({"face": seen} if seen else {})}]}
    (tmp_path / "report.json").write_text(json.dumps({"pictures": told}), encoding="utf-8")
    np.zeros(2 * 100 * 120 * 4 + 60 * 60 * 4, np.float32).tofile(tmp_path / "pictures.bin")
    Image.new("RGB", (160, 90), "white").save(tmp_path / "film.png")
    assert take_sheet.draw(tmp_path, [tmp_path / "film.png"], take_sheet.Paint([], []), tmp_path / "sheet.png") == [*named, "спереди", "сбоку"]


def _painted_outside(path):
    """The figure whose skin is a file beside it, as an FBX has it, and not a part of it."""
    raw = MAN.read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + size])
    doc["images"] = [{"uri": "skin.png"}]
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw[:8] + struct.pack("<II", len(raw) - size + len(text), len(text)) + b"JSON" + text + raw[20 + size:])
    return path


@pytest.mark.parametrize("copied", (False, True))
def test_the_skin_that_lies_beside_the_character_is_on_the_sheet(walk, tmp_path, monkeypatch, copied):
    """Also when the character was taken into work as a copy: its passport tells where the original lies."""
    at_home = _painted_outside(tmp_path / "project" / "cast" / "man.glb")
    Image.new("RGB", (64, 64), (200, 20, 20)).save(at_home.parent / "skin.png")
    who = _painted_outside(tmp_path / "work" / "man.glb") if copied else at_home
    if copied:
        (who.parent / "meta.json").write_text(json.dumps({"origin": {"import": {"source": "product", "path": "cast/man.glb"}}}), encoding="utf-8")
        monkeypatch.setattr(motion_carry.jobs, "current_companion", lambda: tmp_path)
        passport = tmp_path / ".buildbible" / "project.json"
        passport.parent.mkdir()
        passport.write_text(json.dumps({"sources": [{"source_id": "product", "uri_or_path": str(tmp_path / "project")}]}), encoding="utf-8")
    made, _ = carried(tmp_path, {"motion": walk, "character": who}, frames=2)
    page = np.asarray(Image.open(made["sheet"]).convert("RGB")).astype(int)
    red = (page[..., 0] > 60) & (page[..., 1] < page[..., 0] / 4)
    figure = np.abs(page - np.array(take_sheet.ROOM)).max(-1) > 25
    assert red.sum() > .5 * figure.sum() > 1000


def test_a_moment_the_video_does_not_have_leaves_its_place_empty(tmp_path, monkeypatch):
    """The video is shorter than the movement: its last moments are empty, the rest is drawn and it is said."""
    asked = []

    def decoder(argv, **_):
        asked.append(float(argv[argv.index("-ss") + 1]))
        if asked[-1] < 1:
            Path(argv[-1]).write_bytes(b"frame")

    monkeypatch.setattr(motion_carry.programs, "find", lambda entry: "ffmpeg")
    monkeypatch.setattr(motion_carry.jobs, "run_program", decoder)
    film = motion_carry._film(tmp_path / "film.mp4", [0.0, 0.5, 3.0], tmp_path)
    assert [bool(f) for f in film] == [True, True, False] and asked[0] == 0.0 and asked[1] == .49
    legend = motion_carry._legend([{"frame": 0}, {"frame": 12}, {"frame": 72}], film, True, ["спереди"])
    assert legend["columns"] == ["спереди"] and "для кадров 72 в нём ничего нет" in legend["note"]
    nothing = motion_carry._legend([{"frame": 0}], [None], True, [])
    assert "не прочитаны" in nothing["note"]


def test_a_clip_cut_and_made_faster_is_laid_beside_the_same_moments_of_its_video(walk, tmp_path, monkeypatch):
    """The sheet of a clip that was made of such a clip still shows the figure next to the frame it was filmed in."""
    asked = []

    def film(video, seconds, work):
        asked.append(seconds)
        return [None for _ in seconds]

    monkeypatch.setattr(motion_carry, "_film", film)
    video, clip = tmp_path / "film.mp4", tmp_path / "clip.glb"
    video.write_bytes(b"film")
    edits = {"range": [0.5, 2.0], "tempo": [{"from": 0.5, "to": 2.0, "rate": 1.5}]}
    made, report = carried(tmp_path, {"motion": walk, "character": MAN, "video": video}, frames=3, video_start_s=2.5, edits=edits)
    assert report["clip"]["seconds"] == pytest.approx(1.0, abs=.01) and report["clip"]["video_start_s"] == 2.5
    assert asked[0][0] == pytest.approx(3.0, abs=.01) and asked[0][-1] > 4.0
    clip.write_bytes(made["clip_glb"].read_bytes())
    (tmp_path / "again").mkdir()
    _, report = carried(tmp_path / "again", {"motion": clip, "video": video}, frames=3)
    assert report["clip"]["video_start_s"] == pytest.approx(3.0, abs=.01)
    assert asked[1] == pytest.approx([3.0, 3.75, 4.5], abs=.12)


def test_a_loop_cut_out_of_a_clip_takes_the_same_moments_of_its_video_and_face(walk, tmp_path):
    """Each row told of the video is the number of its frame here, so it shows which moment it came from."""
    ramp = [float(i) for i in range(N)]
    doc, raw = glb_utils.split_glb(walk.read_bytes())
    doc["scenes"][0]["extras"] = {
        "measured": True, "video_start_s": 1.0, "video_times": [[0, 5.0], [1.0, 7.0], [(N - 1) / FPS, 6.0 + (N - 1) / FPS]],
        "filmed": {"n": N, "fps": FPS, "at": [v for i in ramp for v in (i, -i)], "sure": ramp, "hands": {"L": ramp}},
        "face": {"n": N, "fps": FPS, "names": ["jawOpen"], "data": ramp, "head": ramp}}
    whole, loop = tmp_path / "whole.glb", tmp_path / "loop.glb"
    whole.write_bytes(glb_utils.join_glb(doc, raw))
    cut = loop_utils.trim_and_blend_loop_glb(whole, loop, fps=30, min_s=0.8, max_s=1.2)
    assert cut["applied"]
    doc, raw = glb_utils.split_glb(loop.read_bytes())
    told, clip = doc["scenes"][0]["extras"], doc["animations"][0]
    seconds = float(glb_utils.read_accessor(doc, raw, clip["samplers"][0]["input"])[-1, 0])
    begins = cut["start_frame"] / 30
    assert told["measured"] and told["video_start_s"] == pytest.approx(1 + begins, abs=1e-3)
    where = [5 + 2 * t if t < 1 else 6 + t for t in (begins, begins + seconds)]  # the clip went there twice as fast at first
    assert [told["video_times"][k][1] for k in (0, -1)] == pytest.approx(where, abs=2e-3)
    assert [told["video_times"][k][0] for k in (0, -1)] == pytest.approx([0, seconds], abs=1e-3)
    assert len(told["video_times"]) == (3 if begins < 1 < begins + seconds else 2)
    count = round(seconds * FPS) + 1
    for name, tracks in (("filmed", ("sure", "at")), ("face", ("data", "head"))):
        assert told[name]["n"] == count, name
        for track in tracks:
            rows = np.asarray(told[name][track]).reshape(count, -1)
            middle = count // 2  # the end goes over into the start, the middle is as it was filmed
            assert rows[middle, 0] == pytest.approx(begins * FPS + middle, abs=.02), (name, track)
    assert len(told["filmed"]["hands"]["L"]) == count


def test_what_the_loop_cannot_read_of_a_video_is_dropped_not_left_from_another_moment():
    more = {"filmed": {"n": 5, "fps": 24, "at": [1.0, 2.0]}, "face": {"n": 5}, "measured": True}
    loop_utils._cut_told(more, 0.1, 0.1, 0.05)
    assert more == {"measured": True}


def test_the_clip_remembers_where_in_the_video_it_began(walk, tmp_path):
    clip = tmp_path / "clip.glb"
    clip.write_bytes(walk.read_bytes())
    worker._from_video(clip, 2.5)
    made, report = carried(tmp_path, {"motion": clip}, frames=2)
    assert report["clip"]["video_start_s"] == 2.5
    told = glb_utils.split_glb(made["clip_glb"].read_bytes())[0]["scenes"][0]["extras"]
    assert "video_start_s" not in told and told["video_times"] == [[0, 2.5], [2, 4.5]]
    capture, words = (SimpleNamespace(id="any", slot=slot) for slot in ("video-to-motion", "text-to-motion"))
    assert "--video-start=2.5" in engine_exec._finish_args(tmp_path, clip, {"clip_start_s": 2.5}, capture)
    assert not any("video-start" in a for a in engine_exec._finish_args(tmp_path, clip, {}, words))


def _checked(tmp_path, clip, fps):
    """The report a capture leaves beside its clip."""
    told = worker._analyze_and_render_glb_clip(clip, tmp_path, fps=fps)
    assert json.loads((tmp_path / "checks.json").read_text(encoding="utf-8")) == told and (tmp_path / "sheet.png").is_file()
    return told


def test_a_capture_is_looked_over_by_the_check_of_the_screen(walk, tmp_path):
    told = _checked(tmp_path, walk, FPS)
    assert told["checked"] and told["frames"] == N
    assert not [f for f in told["findings"] if f["kind"] in ("slide", "jump")]  # its feet land where they left
    assert told["loop_ok"] is True


def test_a_figure_thrown_aside_is_named_once_and_by_the_real_frame(tmp_path):
    """A 313-frame dance was squeezed into 300 rows once, so a problem at its end was reported about 13 frames early."""
    roots = np.repeat(REST["Hips"][None], 313, 0)
    roots[308:, 0] += .5
    clip = tmp_path / "dance.glb"
    two_view.write_glb(clip, REST, {n: np.repeat(np.eye(3)[None], 313, 0) for n in REST}, roots, 30, "Dance")
    told = _checked(tmp_path, clip, 30)
    assert told["frames"] == 313 and [(f["kind"], f["part"], f["from_frame"], f["to_frame"]) for f in told["findings"]] == [("jump", "root", 307, 308)]
    assert told["markers"][0]["text"] == "Рывок: всё тело за кадр перескочило на 50 см, кадры 307–308"
    kinds = [f["kind"] for f in told["findings"]]
    assert kinds.count("jump") == 1 and "slide" not in kinds  # the feet went with the body


def test_a_clip_nobody_could_look_over_is_not_called_clean(walk, tmp_path, monkeypatch):
    monkeypatch.setattr(worker.programs, "find", lambda entry: None)
    told = _checked(tmp_path, walk, FPS)
    assert told["checked"] is False and "Node.js" in told["why"] and told["findings"] == []


def test_a_check_that_fails_leaves_its_reason_and_the_clip(tmp_path):
    clip = tmp_path / "ball.glb"  # something moves here, but it is no figure
    two_view.write_glb(clip, {"Hips": np.zeros(3)}, {"Hips": np.repeat(np.eye(3)[None], N, 0)}, np.zeros((N, 3)), FPS, "ball")
    looked = worker._look_over(clip, fps=FPS, clip_name="нет такого")
    assert "нет клипа «нет такого»; есть: ball" in looked["why"]


def _write_boxes(path, *boxes):
    """A model of plain boxes, each ``(middle, size)`` in metres."""
    points, corners = [], []
    for middle, size in boxes:
        at = len(points)
        points += [[m + s * k / 2 for m, s, k in zip(middle, size, sign)] for sign in ((x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1))]
        corners += [at + i for i in (0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3)]
    place, index = np.array(points, np.float32), np.array(corners, np.uint32)
    data = place.tobytes() + index.tobytes()
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": path.stem}],
           "materials": [{"name": path.stem, "pbrMetallicRoughness": {"baseColorFactor": [.02, .05, .7, 1]}}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(place), "type": "VEC3", "min": place.min(0).tolist(), "max": place.max(0).tolist()},
                         {"bufferView": 1, "componentType": 5125, "count": len(index), "type": "SCALAR"}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": place.nbytes}, {"buffer": 0, "byteOffset": place.nbytes, "byteLength": index.nbytes}], "buffers": [{"byteLength": len(data)}]}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(data)) + struct.pack("<I", len(text)) + b"JSON" + text + struct.pack("<I", len(data)) + b"BIN\0" + data)
    return path


@pytest.fixture(scope="module")
def things(tmp_path_factory):
    """A paddle of blue: a thin handle and a broad head, and a post to hit."""
    home = tmp_path_factory.mktemp("things")
    return {"prop": _write_boxes(home / "paddle.glb", ((-.15, 0, 0), (.3, .03, .04)), ((.15, 0, 0), (.3, .03, .25))), "target": _write_boxes(home / "post.glb", ((0, 1, 0), (.3, 2, .3)))}


def test_a_thing_is_held_a_target_is_met_and_both_are_told_and_seen(walk, tmp_path, things):
    made, report = carried(tmp_path, {"motion": walk, "character": MAN, **things}, frames=3, prop_length_cm=90, target_length_cm=120, target_ahead_cm=0, target_aside_cm=-75)
    prop, target = report["prop"], report["target"]
    assert prop["file"] == "paddle.glb" and prop["length_cm"] == 90 and prop["in_file_cm"] == 60 and 40 < prop["handle_cm"] < 50
    assert prop["hands"] == "правая" and "RightHand" in prop["bone"] and prop["layers"] == ["Правая кисть держит предмет"]
    assert set(prop["in_bone"]) == {"position", "rotation_xyzw", "scale"} and prop["lowest"]["above_floor_cm"] < 200
    assert target["file"] == "post.glb" and target["length_cm"] == 120 and target["placed"] == "где сказано" and (target["ahead_cm"], target["aside_cm"]) == (0, -75)
    met = bool(target["touches"])
    assert met == (target["nearest"]["cm"] <= 2) and met != any("не достаёт до цели" in f["what"] for f in report["findings"])
    assert not met or motion_carry.said(report).endswith(motion_carry._struck(target))
    page = np.asarray(Image.open(made["sheet"]).convert("RGB")).astype(int)
    assert ((page[..., 2] > 90) & (page[..., 0] < 70)).sum() > 500, "the blue things are on the sheet"
    raw = made["clip_glb"].read_bytes()
    told = json.loads(raw[20:20 + int.from_bytes(raw[12:16], "little")])
    assert not any("paddle" in (n.get("name") or "") for n in told["nodes"]), "the thing itself does not go into the clip"


def test_a_target_that_is_not_told_where_stands_under_the_blow(walk, tmp_path, things):
    _, report = carried(tmp_path, {"motion": walk, "character": MAN, **things}, frames=2, prop_length_cm=90, prop_hand="left", target_length_cm=170)
    assert report["target"]["placed"].startswith("под ударом: кадр ") and report["target"]["touches"], report["target"]
    assert "предмет касается цели: кадр" in motion_carry.said(report) and "LeftHand" in report["prop"]["bone"]


def test_things_that_cannot_be_held_are_refused_in_words(walk, tmp_path, things):
    _refused(tmp_path, {"motion": walk, "character": MAN, "target": things["target"]}, "target нужен вместе со входом prop")
    _refused(tmp_path, {"motion": walk, "prop": things["prop"]}, "поверхност")


def test_the_film_shows_every_frame_beside_its_video(walk, tmp_path, monkeypatch, things):
    real, sent = motion_carry.jobs.run_program, {}

    def program(argv, **how):
        if argv[0] != "ffmpeg":
            return real(argv, **how)
        if "interact" in how:
            sent["argv"], pages = argv, []
            how["interact"](SimpleNamespace(write=pages.append), None)
            sent["pages"] = pages
            Path(argv[-1]).write_bytes(b"film")
        elif "play%05d.jpg" in argv[-1]:
            for n in range(1, 31):  # the video is shorter than the clip
                Image.new("RGB", (240, motion_carry.REEL), (250, 0, 8 * n)).save(argv[-1].replace("%05d", f"{n:05d}"))
        else:
            Image.new("RGB", (160, 90), "white").save(argv[-1], "JPEG")
        return SimpleNamespace(code=0, stdout="", stderr="", lines=[])

    find = motion_carry.programs.find
    monkeypatch.setattr(motion_carry.programs, "find", lambda entry: "ffmpeg" if entry is motion_carry.DECODER else find(entry))
    monkeypatch.setattr(motion_carry.jobs, "run_program", program)
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    made, report = carried(tmp_path, {"motion": walk, "character": MAN, "video": video, "prop": things["prop"]}, frames=2, film=True)
    assert made["film"].name == "clip.mp4" and report["video"]["columns"] == ["ролик", "спереди", "сбоку"] and report["video"]["fps"] == FPS
    wide, tall = map(int, sent["argv"][sent["argv"].index("-s") + 1].split("x"))
    assert tall == motion_carry.REEL and wide > 240 and len(sent["pages"]) == N and {len(p) for p in sent["pages"]} == {wide * tall * 3}
    pages = [np.frombuffer(p, np.uint8).reshape(tall, wide, 3).astype(int) for p in sent["pages"]]
    seen = [p[tall // 2, 120] for p in pages]
    assert abs(seen[10][2] - 88) < 12 and abs(seen[28][2] - 232) < 12 and seen[10][0] > 230, "each frame stands beside its own moment"
    assert np.abs(seen[-1] - seen[30]).max() < 6, "past its end the last frame of the video stays"
    assert all(((p[:, 240:, 2] > 90) & (p[:, 240:, 0] < 70)).sum() > 100 for p in pages[::12]), "the thing is in the hand on every one"
    assert np.abs(pages[6][:, 240:] - pages[18][:, 240:]).max() > 60, "and the figure moves"


def test_without_the_program_for_films_the_clip_is_still_given(walk, tmp_path, monkeypatch):
    find = motion_carry.programs.find
    monkeypatch.setattr(motion_carry.programs, "find", lambda entry: None if entry is motion_carry.DECODER else find(entry))
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, film=True)
    assert "film" not in made and "ffmpeg" in report["video"]["note"]


def _films_with(monkeypatch, program):
    """What the program for films does, played by ``program(stdin feeder)``; it answers for the film only."""
    real, find = motion_carry.jobs.run_program, motion_carry.programs.find
    monkeypatch.setattr(motion_carry.programs, "find", lambda entry: "ffmpeg" if entry is motion_carry.DECODER else find(entry))
    monkeypatch.setattr(motion_carry.jobs, "run_program", lambda argv, **how: program(argv, how["interact"]) if argv[0] == "ffmpeg" else real(argv, **how))


def test_a_film_that_does_not_come_out_takes_nothing_from_the_clip(walk, tmp_path, monkeypatch):
    def program(argv, feed):
        def write(_):
            raise OSError("the pipe is closed")
        feed(SimpleNamespace(write=write), None)
        Path(argv[-1]).write_bytes(b"half of it")
        return motion_carry.jobs.ProgramResult(1, "", "Unknown encoder 'libx264'")

    _films_with(monkeypatch, program)
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, film=True)
    assert "film" not in made and "libx264" in report["video"]["note"] and "libx264" in motion_carry.said(report)


def test_a_film_whose_pictures_cannot_be_read_to_the_end_is_not_given_as_a_whole_one(walk, tmp_path, monkeypatch):
    """The program for films is content with the pages it has got: that some are missing only their reader knows."""
    from buildbible.extensions.motion_studio import take_sheet
    whole = take_sheet._shots

    def broken(*args):
        pages = whole(*args)
        yield next(pages)
        yield next(pages)
        raise OSError("the disk is gone")

    def program(argv, feed):
        try:
            feed(SimpleNamespace(write=lambda page: None), None)
        except Exception as exc:  # as run_program does with what an exchange raises
            raise ValueError(f"Adapter exchange failed: {exc}") from exc
        Path(argv[-1]).write_bytes(b"two pages of it")
        return motion_carry.jobs.ProgramResult(0, "", "")

    _films_with(monkeypatch, program)
    monkeypatch.setattr(take_sheet, "film", lambda work, told, *rest, film=take_sheet.film: (monkeypatch.setattr(take_sheet, "_shots", broken), film(work, told, *rest))[1])
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, film=True)
    assert "film" not in made and report["video"]["note"] == "видео не собрано: the disk is gone"


def test_a_film_there_is_no_time_for_is_left_out_and_the_clip_is_given(walk, tmp_path, monkeypatch):
    take = motion_carry.take
    monkeypatch.setattr(motion_carry, "take", lambda work, request, *rest: take(work, {**request, "reel_until": 0}, *rest))
    _films_with(monkeypatch, lambda *_: pytest.fail("there is nothing to make a film of"))
    made, report = carried(tmp_path, {"motion": walk, "character": MAN}, frames=2, film=True)
    assert "film" not in made and "не хватило времени" in report["video"]["note"]


def test_a_carry_that_is_cancelled_over_its_film_leaves_no_work_behind(walk, tmp_path, monkeypatch):
    """The one who feeds the program is in the middle of a page then, with the file of the pictures open."""
    began = threading.Event()

    def program(argv, feed):
        def write(_):
            began.set()
            time.sleep(.5)
        threading.Thread(target=feed, args=(SimpleNamespace(write=write), None), daemon=True).start()
        assert began.wait(60)
        raise motion_carry.jobs.JobCancelled()

    _films_with(monkeypatch, program)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(motion_carry.jobs.JobCancelled):
        motion_carry._run({"motion": walk, "character": MAN}, motion_carry.CarryParams(frames=2), out, tmp_path)
    assert not [p.name for p in out.iterdir() if p.is_dir()]
