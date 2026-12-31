"""«Догенерировать кусок» (V-128): a stretch of a movement made anew by words, everything around it left as it is.

The models themselves are not asked here: an engine of this file stands for one. The browser check of the screen
(``tools/e2e/motion_piece_check.py``) takes the same engine."""
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from test_motion_carry import FPS, MAN, N, write_walk

from buildbible.extensions.motion_studio import bricks_piece, glb_utils, providers, unimate_blender, unimate_piece, worker
from buildbible.extensions.workbench import motion, motion_carry, motion_piece
from buildbible.onboarding import engines, jobs

ENGINE = {"id": "fixture-piece", "title": "Проверочный движок", "slot": "motion-piece", "executor": "motion-piece", "about": "Поднимает правую руку.",
          "body": {"maker": "fixture", "kind": "human", "skeleton": "soma30", "rank": 1, "defaults": {"margin": 20, "most": 300, "least": 8, "takes": 1}}}
JOINTS = json.loads((Path(motion_piece.engine_exec.HERE) / "skeletons" / "soma30.json").read_text(encoding="utf-8"))["names"]


def raise_the_arm(engine, merged, character, ask):
    """Stands for a model: the frames it was given, with the right arm lifted inside the stretch."""
    around, out = Path(ask["context"]), Path(ask["out"])
    shutil.copyfile(around / "root_positions.f32", out / "root_positions.f32")
    turns = np.fromfile(around / "local_rotations_xyzw.f32", np.float32).reshape(-1, len(JOINTS), 4).copy()
    first, last = ask["free"]
    lift = np.zeros(len(turns))
    lift[first:last + 1] = 1.2 * np.sin(np.linspace(0, np.pi, last - first + 1)) ** 2
    arm = next(i for i, n in enumerate(JOINTS) if n.lower() == "rightarm")
    about_z = np.stack([0 * lift, 0 * lift, np.sin(lift / 2), np.cos(lift / 2)], -1)
    turns[:, arm] = (Rotation.from_quat(turns[:, arm]) * Rotation.from_quat(about_z)).as_quat()
    turns.tofile(out / "local_rotations_xyzw.f32")
    return {"made_by": "fixture"}


def clip_of(path):
    """Every channel of the last clip of a file: {(node, path): a row for every frame}; a character's own clips stand
    before it. The shapes of a face lie in one line in the file."""
    doc, blob = glb_utils.split_glb(Path(path).read_bytes())
    anim = doc["animations"][-1]
    read = lambda index: np.asarray(glb_utils.read_accessor(doc, blob, index))
    return {(doc["nodes"][c["target"]["node"]]["name"], c["target"]["path"]): read(s["output"]).reshape(len(read(s["input"])), -1)
            for c in anim["channels"] for s in [anim["samplers"][c["sampler"]]]}


def apart(was, now):
    """How far two clips are from each other, frame by frame, over all of their bones and the shapes of the face."""
    assert was.keys() == now.keys(), was.keys() ^ now.keys()
    each = [1 - np.abs((v * now[k]).sum(-1)) if k[1] == "rotation" else np.abs(v - now[k]).max(-1) for k, v in was.items()]
    frames = max(map(len, each))
    return np.max([e if len(e) == frames else np.repeat(e.max(), frames) for e in each], axis=0)


@pytest.fixture(scope="module")
def on_man(tmp_path_factory):
    """The march laid on a figure, as the owner has it before a stretch of it is made anew."""
    folder = tmp_path_factory.mktemp("piece")
    (folder / "out").mkdir()
    return motion_carry._run({"motion": write_walk(folder / "walk.glb"), "character": MAN}, motion_carry.CarryParams(stance=False, hold_feet=False, frames=2), folder / "out", None)["clip_glb"]


def made(monkeypatch, tmp_path, inputs, maker=raise_the_arm, **params):
    monkeypatch.setitem(motion_piece.MAKERS, "fixture", maker)
    out = tmp_path / "out"
    out.mkdir()
    engine = engines.parse_engine(ENGINE, tmp_path, "fixture.json")
    files = motion_piece.executor(lambda: None).run(engine, {}, inputs, {"prompt": "raises  the right arm", "auto_translate": False, "from_s": 14 / FPS, "to_s": 36 / FPS, "frames": 2, **params}, out)
    assert sorted(p.name for p in out.iterdir()) == ["clip.glb", "piece.glb", "report.json", "sheet.png"]  # nothing of the work is left
    return files, json.loads(files["report"].read_text(encoding="utf-8"))


def test_only_the_frames_of_the_stretch_change(monkeypatch, tmp_path, on_man):
    files, report = made(monkeypatch, tmp_path, {"motion": on_man})
    piece, off = report["piece"], apart(clip_of(on_man), clip_of(files["clip_glb"]))
    assert (piece["from_frame"], piece["to_frame"], piece["says"], piece["engine"]) == (14, 36, "raises the right arm", "fixture-piece")
    assert piece["other_frames_moved_cm"] == 0 and piece["other_frames"] == N - 21 and piece["engine_says"] == {"made_by": "fixture"}
    assert off[:15].max() < 1e-4 and off[36:].max() < 1e-4 and off[15:36].max() > .01
    note = glb_utils.split_glb(files["piece_glb"].read_bytes())[0]
    assert any((n.get("extras") or {}).get("piece", {}).get("says") == "raises the right arm" for n in [*note["nodes"], *note["scenes"]])


def test_only_the_named_part_of_the_body_changes(monkeypatch, tmp_path, on_man):
    files, report = made(monkeypatch, tmp_path, {"motion": on_man}, parts="armR")
    was, now = clip_of(on_man), clip_of(files["clip_glb"])
    moved = {k[0] for k, v in was.items() if np.abs(v - now[k]).max() > 1e-3}
    assert report["piece"]["parts"] == ["armR"] and moved and all("Right" in name and ("Arm" in name or "Hand" in name or "Shoulder" in name) for name in moved)


@pytest.mark.parametrize("params,said", [
    ({"to_s": 15 / FPS}, "выделите больше кадров"),
    ({"to_s": 9.0}, "не лежит в движении"),
    ({"parts": "wingL"}, "у персонажа нет частей wingL"),
])
def test_a_stretch_that_cannot_be_made_is_refused_before_the_model_is_asked(monkeypatch, tmp_path, on_man, params, said):
    with pytest.raises(ValueError, match=said):
        made(monkeypatch, tmp_path, {"motion": on_man}, lambda *_: pytest.fail("the model was asked"), **params)
    assert list((tmp_path / "out").iterdir()) == []


def test_an_engine_that_gives_back_other_frames_is_told_of(monkeypatch, tmp_path, on_man):
    def half(engine, merged, character, ask):
        raise_the_arm(engine, merged, character, ask)
        turns = np.fromfile(Path(ask["out"]) / "local_rotations_xyzw.f32", np.float32)
        turns[:len(JOINTS) * 40].tofile(Path(ask["out"]) / "local_rotations_xyzw.f32")

    with pytest.raises(ValueError, match="не столько кадров"):
        made(monkeypatch, tmp_path, {"motion": on_man}, half)


def test_a_knee_the_model_bends_back_bends_forward(monkeypatch, tmp_path, on_man):
    """A model may bend a joint against itself, and so may what is given out at the edges: neither gets into the clip."""
    def knee_back(engine, merged, character, ask):
        raise_the_arm(engine, merged, character, ask)
        path = Path(ask["out"]) / "local_rotations_xyzw.f32"
        turns, (first, last), shin = np.fromfile(path, np.float32).reshape(-1, len(JOINTS), 4), ask["free"], JOINTS.index("LeftShin")
        turns[first + 1:last, shin] = Rotation.from_euler("x", -50, degrees=True).as_quat()
        turns.tofile(path)

    _, report = made(monkeypatch, tmp_path, {"motion": on_man}, knee_back)
    assert not [f["what"] for f in report["findings"] if "в обратную сторону" in f["what"]]
    assert report["piece"]["other_frames_moved_cm"] == 0


def test_the_studio_offers_the_piece_with_an_engine_for_people_and_one_for_any_rig():
    motion.configure(None)
    operation = jobs.OPERATIONS["motion-piece"]
    assert operation.inputs == ["motion"] and set(operation.optional) == {"character"} and operation.derives
    assert "motion-piece" in jobs.TOOLS["motion-studio"].agent_operations  # the memo of the tool names it to an agent
    kinds = {e["id"]: (e["kind"], [round(s, 2) for s in e["seconds"]]) for e in providers.get_status(None)["pieces"]}
    assert kinds["kimodo-piece"] == ("human", [.27, 9.7]) and kinds["unimate-piece"] == ("own", [.2, 9.7]) and kinds["bricks-piece"] == ("human", [.47, 2.1])
    assert [e["id"] for e in providers.get_status(None)["pieces"] if not e["words"]] == ["bricks-piece"]


def test_a_wrong_engine_file_is_told_of_in_words(tmp_path):
    wrong = engines.parse_engine({**ENGINE, "body": {**ENGINE["body"], "maker": "nobody"}}, tmp_path, "wrong.json")
    assert "maker" in motion_piece.executor(lambda: None).problem(wrong, {})


# ---- a whole movement by words: two builds of one model ----------------------------------------------------------------
def _by_words(tmp_path, generate, **params):
    return worker._adapter_kimodo({"engine": "kimodo-full", "settings": {}, "body": {}, "params": {"auto_translate": False, "seed": 5, **params}}, tmp_path, tmp_path / "motion.glb", None, generate)


@pytest.mark.parametrize("params,steps", [
    ({"prompt": "walks", "seconds": 2.0}, [("walks", 60)]),
    ({"steps_json": json.dumps([{"prompt": "walks", "seconds": 1}, {"prompt": "sits", "seconds": 1.5}])}, [("walks", 30), ("sits", 45)]),
])
def test_either_build_is_given_the_same_steps_and_leaves_a_checked_clip(tmp_path, params, steps):
    asked = {}

    def generate(request, work, got, seed, transition):
        asked.update(steps=[(s["prompt"], s["frames"]) for s in got], seed=seed, transition=transition)
        count = sum(s["frames"] for s in got)
        np.tile(np.float32([0, .95, 0]), (count, 1)).astype("<f4").tofile(work / "root_positions.f32")
        np.tile(np.float32([0, 0, 0, 1]), (count, len(JOINTS), 1)).astype("<f4").tofile(work / "local_rotations_xyzw.f32")

    assert _by_words(tmp_path, generate, **params) == 0
    assert asked == {"steps": steps, "seed": 5, "transition": 10}
    assert {"motion.glb", "sheet.png", "checks.json"} <= {p.name for p in tmp_path.iterdir()}
    assert json.loads((tmp_path / "checks.json").read_text(encoding="utf-8"))["frames"] == sum(n for _, n in steps)


def test_what_goes_wrong_in_the_python_of_the_model_is_told(tmp_path):
    settings = {"python": sys.executable, **{k: str(tmp_path / "none") for k in ("code", "model", "text", "adapter")}, "steps": 2, "guidance": [2.0, 2.0]}
    with pytest.raises(ValueError, match="^Kimodo: .+"):
        worker._kimodo_whole({"settings": settings}, tmp_path, [{"prompt": "walks", "frames": 30}], 1, 10)


def test_the_build_that_hears_the_words_better_stands_first():
    motion.configure(None)
    order = [e["id"] for e in next(s for s in engines.describe(None) if s["id"] == "text-to-motion")["engines"]]
    assert order.index("kimodo") < order.index("kimodo-full")
    assert engines.ENGINES["kimodo-full"].runtime == engines.ENGINES["kimodo-piece"].runtime  # set up once for both


# ---- an assembly with pieces and with parts of other clips, without the screen -------------------------------------
def _project(tmp_path, monkeypatch):
    product, companion = tmp_path / "game", tmp_path / "game-comp"
    (product / "clips").mkdir(parents=True)
    (companion / ".buildbible").mkdir(parents=True)
    (companion / ".buildbible" / "project.json").write_text(json.dumps({"sources": [{"source_id": "product", "uri_or_path": str(product)}]}), encoding="utf-8")
    monkeypatch.setattr(jobs, "current_companion", lambda: companion)
    return product, companion


def _strip(root, path, **more):
    return {"id": f"s-{more.get('part')}", "at": 14 / FPS, "len": 22 / FPS, "from": 0, "rate": 1, "loop": False, "fadeIn": 0, "fadeOut": 0, "src": {"root": root, "path": path, "clip": more.pop("clip", "march")}, **more}


def carry(tmp_path, name, inputs, **params):
    out = tmp_path / name
    out.mkdir()
    return motion_carry._run(inputs, motion_carry.CarryParams(stance=False, hold_feet=False, frames=2, **params), out, None)["clip_glb"]


def test_an_assembly_of_the_screen_with_a_piece_is_put_together_by_the_command(monkeypatch, tmp_path, on_man):
    """The owner saved a corrected movement on the screen: an agent gets the very clip the screen gives."""
    files, _ = made(monkeypatch, tmp_path, {"motion": on_man})
    _, companion = _project(tmp_path, monkeypatch)
    (companion / "assets").mkdir()
    shutil.copyfile(files["piece_glb"], companion / "assets" / "piece.glb")
    doc = glb_utils.split_glb(files["piece_glb"].read_bytes())[0]
    note, clip = next(n["extras"]["piece"] for n in [*doc["nodes"], *doc["scenes"]] if "piece" in (n.get("extras") or {})), doc["animations"][0]["name"]
    parts = ["root", "torso", "head", "armL", "armR", "legL", "legR", "toesL", "toesR"]
    saved = {"schema": "motion-bench/v1", "strips": [_strip("companion", "assets/piece.glb", clip=clip, part=p, piece="one", meet=True, **{k: note[k] for k in ("from", "rate")}) for p in parts]}
    (tmp_path / "fix.bench.json").write_text(json.dumps(saved), encoding="utf-8")
    got = carry(tmp_path, "again", {"motion": on_man, "assembly": tmp_path / "fix.bench.json"})
    assert apart(clip_of(files["clip_glb"]), clip_of(got)).max() < 1e-4


@pytest.mark.parametrize("strip,said", [
    (("product", "clips/gone.glb"), "«clips/gone.glb», а его больше нет"),
    (("product", "../secret.glb"), "за пределами проекта"),
    (("dropped", "mine.glb"), "которого нет в проекте"),
])
def test_an_assembly_whose_clip_cannot_be_read_says_which(monkeypatch, tmp_path, on_man, strip, said):
    _project(tmp_path, monkeypatch)
    (tmp_path / "secret.glb").write_bytes(b"x")
    with pytest.raises(ValueError, match=said):
        carry(tmp_path, "out", {"motion": on_man}, edits={"strips": [_strip(*strip, part="armL")]})
    # what is switched off is not missed
    assert carry(tmp_path, "off", {"motion": on_man}, edits={"strips": [_strip(*strip, part="armL", on=False)]}).is_file()


def test_a_file_that_is_no_assembly_is_refused_in_words(tmp_path, on_man):
    (tmp_path / "x.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="не сборка"):
        carry(tmp_path, "out", {"motion": on_man, "assembly": tmp_path / "x.json"})


# ---- the model that moves any skeleton ------------------------------------------------------------------------------
NAMES, PARENTS = ["root", "spine", "neck", "head", "leg", "paw"], [-1, 0, 1, 2, 0, 4]
REST = np.array([[0, .5, 0], [0, .55, .2], [0, .6, .4], [0, .7, .5], [.1, .3, -.1], [.1, .05, -.1]], float)


def _stretch(folder, count=24):
    """A stretch of a movement as the bench writes it, and the same skeleton as the other program sees it: turned, in
    other units, with the end of the head as a joint of its own."""
    rng = np.random.default_rng(7)
    world = Rotation.from_rotvec((rng.normal(0, .3, (1, len(NAMES), 3)) * np.linspace(0, 1, count)[:, None, None]).reshape(-1, 3))
    places = REST[0] + np.linspace(0, 1, count)[:, None] * [0, .05, .6]
    folder.mkdir(parents=True, exist_ok=True)
    places.astype("<f4").tofile(folder / "root_positions.f32")
    world.as_quat().astype("<f4").tofile(folder / "world_turns_xyzw.f32")
    (folder / "window.json").write_text(json.dumps({"names": NAMES, "parents": PARENTS, "rest": REST.tolist(), "hips": "root", "count": count}), encoding="utf-8")
    turn, scale, shift = Rotation.from_euler("x", 90, degrees=True).as_matrix(), 1.7, np.array([.2, -.1, .4])
    heads = scale * REST @ turn.T + shift
    return places, world.as_matrix().reshape(count, -1, 3, 3), dict(bone_names=[*NAMES, None], parents=[*PARENTS, 3], heads=[*heads.tolist(), (heads[3] + [0, -.1, .1]).tolist()]), (turn, scale, shift)


def test_a_movement_goes_to_the_model_and_back_unchanged(tmp_path):
    places, world, skeleton, (turn, scale, shift) = _stretch(tmp_path / "in")
    move = unimate_piece.Movement(tmp_path / "in", skeleton)
    p, r = move.given()
    assert np.allclose(p[:, 0], scale * places @ turn.T + shift, atol=1e-4)
    lengths = np.linalg.norm(np.diff(p[:, [0, 1]], axis=1), axis=-1)
    assert np.allclose(lengths, scale * np.linalg.norm(REST[1] - REST[0]), atol=1e-4)  # bones keep their length
    move.write(tmp_path / "out", p, r)
    back = np.fromfile(tmp_path / "out" / "root_positions.f32", "<f4").reshape(-1, 3)
    turns = Rotation.from_quat(np.fromfile(tmp_path / "out" / "world_turns_xyzw.f32", "<f4").reshape(-1, 4)).as_matrix().reshape(world.shape)
    assert np.allclose(back, places, atol=1e-4) and np.allclose(turns, world, atol=1e-4)
    assert json.loads((tmp_path / "out" / "made.json").read_text(encoding="utf-8"))["names"] == NAMES


def test_two_different_skeletons_are_not_taken_for_one(tmp_path):
    *_, skeleton, _ = _stretch(tmp_path)
    with pytest.raises(ValueError, match="не совпали по именам"):
        unimate_piece.Movement(tmp_path, {**skeleton, "bone_names": [f"bone{i}" for i in range(7)]})


def test_beside_an_edge_the_stretch_goes_on_as_it_went_and_does_not_rush():
    """The model keeps the frames it was given and gets to them in two or three: a paw turns by 40 degrees in a frame."""
    count, first, last = 40, 10, 30
    angle = np.zeros(count)
    angle[first + 1:last] = np.linspace(40, 60, last - first - 1)
    turns = Rotation.from_euler("x", np.repeat(angle, 2)[:, None], degrees=True).as_matrix().reshape(count, 2, 3, 3)
    turns[:, 0] = np.eye(3)
    seen = {}

    def kinematics(root, local, skeleton):
        seen["angle"] = np.degrees(Rotation.from_matrix(local[:, 1]).magnitude())
        return root, local

    unimate_piece.carried_on(np.zeros((count, 2, 3)), turns, first, last, True, True, {"parents": [-1, 0]}, kinematics, lambda t, _: t)
    inside = np.abs(np.diff(seen["angle"][first:last + 1]))
    assert inside.max() < 2 and np.array_equal(seen["angle"][:first - 1], angle[:first - 1]) and np.array_equal(seen["angle"][last + 2:], angle[last + 2:])


def test_the_end_of_a_head_is_where_its_skin_ends():
    """A file does not say how long the last bone is and the editor makes one up: a head of eight metres."""
    skeleton = {"bone_names": ["root", "head", None, None], "parents": [-1, 0, 1, 0], "heads": [[0, 0, 1], [0, 0, 1.4], [0, 0, 9.4], [0, 0, .8]], "signature": "old"}
    skin = {"head": np.array([[0, 0, 1.4], [0, .1, 1.5], [0, -.1, 1.6], [0, 0, 1.7], [0, 0, 1.65]])}
    fixed = unimate_blender.true_ends(json.loads(json.dumps(skeleton)), skin, lambda s: "new")
    assert 1.5 < fixed["heads"][2][2] <= 1.7 and fixed["heads"][3] == [0, 0, .8] and fixed["signature"] == "new"
    fine = unimate_blender.true_ends({**skeleton, "heads": [[0, 0, 1], [0, 0, 1.4], [0, 0, 1.7], [0, 0, .8]]}, skin, lambda s: "new")
    assert fine["signature"] == "old"  # an end that is in its place stays there


# ---- without words: from the pose before the stretch to the one after it ----------------------------------------------

BODY = bricks_piece.Body(json.loads((Path(motion_piece.engine_exec.HERE) / "skeletons" / "soma30.json").read_text(encoding="utf-8")))


class Network:
    """Stands for MotionBricks: the poses it is given at both ends, a straight way of every number between them."""
    def __init__(self):
        self.asked = None

    def get_inputs(self):
        ints = ("has_global_root_values", "has_local_root_values", "has_local_poses", "allowed_pred_num_tokens")
        return [SimpleNamespace(name=n, type="tensor(int32)" if n in ints else "tensor(float)") for n in (*ints, "global_root_values", "local_root_values", "local_poses")]

    def get_outputs(self):
        return [SimpleNamespace(name=n) for n in ("pred_global_motions", "pred_num_tokens")]

    def run(self, _, asked):
        self.asked = {k: v[0] for k, v in asked.items()}
        tokens = 6 + int(np.argmax(self.asked["allowed_pred_num_tokens"]))
        known, frames = np.concatenate([self.asked["global_root_values"], self.asked["local_poses"]], 1), np.arange(4 * tokens)
        at = np.array([0, 1, 2, 3, *range(4 * tokens - 4, 4 * tokens)])
        made = np.stack([np.interp(frames, at, column) for column in known.T], 1)
        return [np.pad(made, ((0, 64 - len(made)), (0, 94)))[None], np.array([tokens])]


def _walks_away(frames=60):
    """A body that goes aside and turns, one arm going up, all at an even pace: (root places, turns on the parents)."""
    t = np.arange(frames) / bricks_piece.FPS
    turns = np.tile([0, 0, 0, 1.0], (frames, len(JOINTS), 1))
    turns[:, 0] = Rotation.from_euler("y", (40 + 15 * t)[:, None], degrees=True).as_quat()
    turns[:, JOINTS.index("LeftArm")] = Rotation.from_euler("z", (-60 + 15 * t)[:, None], degrees=True).as_quat()
    return np.column_stack([3 + .8 * t, np.full(frames, .95), 5 - .4 * t]), turns


@pytest.mark.parametrize("first,last,tokens", [(10, 27, 6), (10, 40, 9), (4, 55, 14)])
def test_the_body_goes_from_one_pose_to_the_other_wherever_it_stands(first, last, tokens):
    (roots, turns), network = _walks_away(), Network()
    root, turn, told = bricks_piece.lead(network, BODY, roots, turns, first, last, True, True)
    assert len(root) == last - first + 1 and told["apart_cm"] < .1 and told["made_frames"] == 4 * tokens - 7
    # the network is asked about a body in the middle of the floor that looks along +X
    assert np.allclose(network.asked["global_root_values"][3], [0, .95, 0, 0, 1], atol=1e-5)
    assert network.asked["has_local_root_values"].tolist() == [1, 1, 1, 0, 1, 1, 1, 0]
    # and what comes back is where the movement is: the ends exactly, the way between them near the even one it was
    for edge, k in ((first, 0), (last, -1)):
        assert np.allclose(root[k], roots[edge], atol=1e-6) and np.allclose(np.abs(np.sum(turn[k] * turns[edge], -1)), 1, atol=1e-6)
    places, was = BODY.stand(root, turn)[0], BODY.stand(roots[first:last + 1], turns[first:last + 1])[0]
    assert np.linalg.norm(places - was, axis=-1).max() < .03


def test_a_stretch_at_the_end_of_a_movement_is_led_to_the_poses_there_are():
    (roots, turns), network = _walks_away(), Network()
    bricks_piece.lead(network, BODY, roots, turns, 20, 57, True, True)
    assert network.asked["has_local_poses"].tolist() == [1] * 7 + [0]  # three poses are left after it: the fourth is not known


def test_the_rest_the_network_counts_from_has_its_bones_along_x():
    ways = bricks_piece.turned(bricks_piece.back(BODY.along_x[BODY.parents[1:]]), BODY.offsets[1:])
    long = {n: w / np.linalg.norm(w) for n, w in zip(BODY.names[1:], ways)}
    for name in ("Spine2", "Chest", "Head", "LeftForeArm", "LeftHand", "RightForeArm", "RightHand", "LeftShin", "LeftFoot", "RightShin", "RightFoot"):
        assert abs(long[name][0]) > .999, (name, long[name])


BRICKS = {**ENGINE, "id": "fixture-joins", "body": {**ENGINE["body"], "words": False, "whole": True, "gpu": False, "defaults": {"margin": 4, "most": 72, "least": 14, "takes": 1}}}


def test_it_is_asked_without_words_and_for_the_whole_body(monkeypatch, tmp_path, on_man):
    monkeypatch.setitem(globals(), "ENGINE", BRICKS)
    _, report = made(monkeypatch, tmp_path, {"motion": on_man}, prompt="")
    assert (report["piece"]["says"], report["piece"]["asked"], report["piece"]["other_frames_moved_cm"]) == ("", "", 0)
    shutil.rmtree(tmp_path / "out")
    with pytest.raises(ValueError, match="всё тело целиком"):
        made(monkeypatch, tmp_path, {"motion": on_man}, lambda *_: pytest.fail("the model was asked"), prompt="", parts="armR")


def test_a_pose_on_both_sides_is_needed(tmp_path):
    engine = engines.parse_engine(BRICKS, tmp_path, "fixture.json")
    with pytest.raises(ValueError, match="и до отрезка, и после него"):
        motion_piece.MAKERS["motionbricks"](engine, {"python": "none"}, tmp_path, {"before": True, "after": False})


def test_what_the_processor_does_does_not_wait_for_the_video_card():
    motion.configure(None)
    operation = jobs.OPERATIONS["motion-piece"]
    assert operation.gpu and [operation.needs(operation.params(engine=e)) is not None for e in ("bricks-piece", "kimodo-piece")] == [False, True]
