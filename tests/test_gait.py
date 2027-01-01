"""Ходьба и бег по рецепту: опорная стопа стоит, клип замыкается, скорость та, что заказана, а рост меняет походку, а не ломает её."""
import json
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from buildbible.extensions.motion_studio import engine_exec, gait
from buildbible.extensions.motion_studio.glb_utils import inspect_glb_rig, write_skeleton_glb
from buildbible.extensions.motion_studio.skeleton import Skeleton
from buildbible.extensions.workbench import motion_carry
from buildbible.onboarding import engines

PACK = Path(gait.__file__).parent / "pack"
GAITS = [("walk", .4, None, .85), ("walk", 1.3, None, .85), ("walk", 1.3, .45, .85), ("walk", 1.3, .84, .85), ("walk", 2.2, None, .85), ("walk", .7, None, .3),
         ("run", 1.6, None, .85), ("run", 3, None, .85), ("run", 3, 1.4, .85), ("run", 5, None, .85), ("run", 4.4, None, 1.7)]
# Края: самая частая и самая редкая походка на каждой скорости, какую пропускает рецепт.
EDGES = [(mode, speed, round(gait.limits(mode, .85, speed)["step"][end], 3), .85) for mode, speeds in (("walk", (.3, .8, 1.4, 2.2)), ("run", (1.6, 2.2, 3, 4, 5))) for speed in speeds for end in (0, 1)]


def _made(mode, speed, step, hips):
    recipe = gait.parse(json.dumps({"mode": mode, "speed": speed, "step": step, "hips": hips, "seconds": 2}))
    skeleton, root, turns, made = gait.build(recipe)
    world, place = [], []
    for j, parent in enumerate(skeleton.parents):
        own = Rotation.from_quat(turns[:, j]).as_matrix()
        world.append(own if parent < 0 else world[parent] @ own)
        place.append(root if parent < 0 else place[parent] + world[parent] @ skeleton.offsets[j])
    return skeleton.names, root, turns, made, world, place


@pytest.mark.parametrize(("mode", "speed", "step", "hips"), GAITS + EDGES)
def test_the_standing_foot_stays_and_the_clip_closes(mode, speed, step, hips):
    names, root, turns, made, world, place = _made(mode, speed, step, hips)
    size, frames = hips / gait.BASE, len(root) - 1
    air = []
    for shift, side in ((0, "Left"), (.5, "Right")):
        foot, toe = names.index(f"{side}Foot"), names.index(f"{side}ToeBase")
        heel = place[foot] + world[foot] @ (np.array([0, -gait.ANKLE, -gait.HEEL]) * size)
        ball = place[toe]
        tip = ball + world[toe] @ (np.array([0, 0, gait.TIP]) * size)
        low = np.minimum(np.minimum(heel[:, 1], ball[:, 1]), tip[:, 1])
        assert low.min() > -.0015 * size  # в пол не уходит
        own = (np.arange(frames + 1) * made["laps"] / frames + shift) % 1
        stands = own < made["stands_share"]
        assert low[stands].max() < .004 * size  # на опоре не висит
        for k in np.flatnonzero(stands[:-1] & stands[1:] & (np.diff(own) > 0)):
            touching = [np.linalg.norm(p[k + 1] - p[k]) for p in (heel, ball) if max(p[k, 1], p[k + 1, 1]) < .004 * size]
            assert touching and min(touching) < .003 * size  # то, на чём нога стоит, не едет
        swing = (own - made["stands_share"]) / (1 - made["stands_share"])
        assert low[(swing > .15) & (swing < .85)].min() > .004 * size  # в шаге не шаркает
        air.append(~stands)
    assert np.any(air[0] & air[1]) == (mode == "run")  # в беге есть полёт, в ходьбе его нет
    seam = [(Rotation.from_quat(turns[0, j]).inv() * Rotation.from_quat(turns[-1, j])).magnitude() for j in range(len(names))]
    assert max(seam) < 1e-6
    assert np.allclose(root[-1] - root[0], [0, 0, speed * frames / gait.FPS], atol=1e-9)
    assert made["step_m"] == pytest.approx(step or gait.usual_step(mode, speed, hips), rel=.08)
    low, high = made["knee_deg"]
    assert low >= gait.STRAIGHT - .1 and high < 125


def test_no_joint_jumps():
    for mode, speed, step, hips in GAITS + EDGES:
        _names, _root, turns, *_ = _made(mode, speed, step, hips)
        step_deg = [np.degrees((Rotation.from_quat(turns[:-1, j]).inv() * Rotation.from_quat(turns[1:, j])).magnitude()).max() for j in range(turns.shape[1])]
        assert max(step_deg) < (27 if mode == "run" else 15), (mode, speed, step, hips)


@pytest.mark.parametrize(("recipe", "error"), [
    ("null", "walk или run"), ("{", "JSON"), ('{"mode":[]}', "walk или run"), ('{"mode":"walk","speed":' + "9" * 400 + "}", "скорость"), ('{"mode":"walk","speed":Infinity}', "скорость"), ('{"mode":"gesture","seconds":4,"events":[]}', "walk или run"), ('{"mode":"walk","args":"--out=x"}', "walk или run"),
    ('{"mode":"walk","speed":3}', "скорость от 0,3 до 2,2 м/с"), ('{"mode":"walk","speed":1.4,"hips":0.3}', "скорость от 0,18 до 1,31"), ('{"mode":"run","speed":NaN}', "скорость"),
    ('{"mode":"run","speed":true}', "скорость"), ('{"mode":"run","step":3}', "длина шага от 0,75 до 1,64"), ('{"mode":"run","speed":1.6,"step":1.7}', "длина шага от 0,4 до 0,87"), ('{"mode":"walk","speed":2.2,"step":0.2}', "росте и скорости: длина шага от 0,66"), ('{"mode":"walk","seconds":60}', "Длительность"), ('{"mode":"walk","hips":0}', "Высота таза"),
    ('{"mode":"walk","label":" "}', "Название"),
])
def test_a_wrong_recipe_says_what_is_wrong(recipe, error):
    with pytest.raises(ValueError, match=error):
        gait.parse(recipe)


def test_the_engine_needs_nothing_and_leaves_its_recipe(tmp_path):
    read = lambda name: json.loads((PACK / name).read_text(encoding="utf-8"))
    slot, engine = engines.parse_slot(read("slots/procedural-motion.json")), engines.parse_engine(read("engines/gait-motion.json"))
    assert engine.slot == slot.id and engine.body["adapter"] in engine_exec.ADAPTERS and not engine.fields and not engine.runtime
    meta = gait.generate({"engine": engine.id, "params": {"recipe_json": '{"mode":"run","label":"Бег трусцой","seconds":1.5,"speed":2.2}'}}, tmp_path)
    info = inspect_glb_rig(tmp_path / "motion.glb")
    assert info["animation_count"] == 1 and "Бег трусцой" in json.dumps(info["animations"], ensure_ascii=False)
    assert meta["cycle"] and meta["license"] == "MIT" and gait.parse((tmp_path / "recipe.json").read_text(encoding="utf-8")) == meta["recipe"]
    for name in ("sheet.png", "checks.json"):
        (tmp_path / name).touch()
    assert set(engine_exec._outputs(tmp_path, engine)) == set(slot.outputs)


def test_half_a_round_goes_up_as_on_the_page():
    *_, made = gait.build(gait.parse('{"mode":"walk","speed":1,"step":0.5,"seconds":2.5}'))
    assert made["laps"] == 3


def test_a_character_without_toes_goes_at_the_speed_that_was_asked(tmp_path):
    """Его рост меряют по лодыжкам, и высота таза в рецепте считается от них (gait.mjs `hipsOf`)."""
    names, parents, offsets = gait._rest()
    keep = [i for i, name in enumerate(names) if "ToeBase" not in name]
    own = [names[i].replace("Left", "l_").replace("Right", "r_").lower() for i in keep]
    offsets = offsets[keep] * 1.1
    hips = offsets[0, 1] = (gait.THIGH + gait.SHIN) * 1.1 * gait.BASE / (gait.THIGH + gait.SHIN)
    body = Skeleton("body", own, [keep.index(parents[i]) if parents[i] >= 0 else -1 for i in keep], offsets, (0,), tuple(own.index(n) for n in ("l_foot", "r_foot", "l_hand", "r_hand")))
    write_skeleton_glb(tmp_path / "body.glb", np.tile(offsets[0], (2, 1)), np.tile([0, 0, 0, 1.0], (2, len(own), 1)), body, fps=30, clip_name="rest", root_rest=True)
    skeleton, root, turns, _ = gait.build(gait.parse(json.dumps({"mode": "walk", "speed": 1.3, "step": None, "hips": round(hips, 3), "seconds": 2})))
    write_skeleton_glb(tmp_path / "walk.glb", root, turns, skeleton, fps=gait.FPS, clip_name="walk", root_rest=True)
    out = tmp_path / "out"
    out.mkdir()
    made = motion_carry._run({"motion": tmp_path / "walk.glb", "character": tmp_path / "body.glb"}, motion_carry.CarryParams(film=False), out, tmp_path)
    report = json.loads(made["report"].read_text(encoding="utf-8"))
    assert report["carried"] and report["speed"]["m_s"] == pytest.approx(1.3, abs=.02)
