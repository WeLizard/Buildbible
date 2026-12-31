import json

import numpy as np
import pytest

from buildbible.extensions.workbench import motion_carry
from test_motion_carry import FPS, MAN, N, REST, two_view, turn_x
from test_motion_carry import things as things


def write_jagged_walk(path):
    phase = 2 * np.pi * np.arange(N) / 24
    turn = {name: np.repeat(np.eye(3)[None], N, 0) for name in REST}
    for side, sign in (("Left", 1), ("Right", -1)):
        lift = np.maximum(0, sign * np.sin(phase)) * 0.7
        if side == "Left":
            wobble = np.zeros(N)
            wobble[[9, 10, 21, 22, 38, 39]] = [0.24, -0.18, -0.22, 0.17, 0.2, -0.16]
            lift = lift + wobble
        turn[f"{side}UpLeg"] = turn_x(-lift)
        turn[f"{side}Leg"] = turn_x(lift)
        for end in ("Foot", "ToeBase"):
            turn[f"{side}{end}"] = turn_x(lift * 0)
    two_view.write_glb(path, REST, turn, np.repeat(REST["Hips"][None], N, 0), FPS, "march")
    return path


def test_arc_edits_reach_the_real_take_cli_and_validate_the_clip_range(tmp_path):
    motion = write_jagged_walk(tmp_path / "walk.glb")
    out = tmp_path / "out"
    out.mkdir()
    params = motion_carry.CarryParams(
        frames=2,
        film=False,
        hold_feet=False,
        edits={"arcs": [{"limb": "legL", "from": 0.1, "to": 1.8, "strength": 0.65}]},
    )

    made = motion_carry._run({"motion": motion, "character": MAN}, params, out, tmp_path)
    report = json.loads(made["report"].read_text(encoding="utf-8"))
    assert report["done"]["arcs"][0]["limb"] == "legL"
    assert report["done"]["arcs"][0]["from"] == 0.1
    assert report["done"]["arcs"][0]["to"] == 1.8
    assert report["done"]["arcs"][0]["miss"] >= 0

    bad_out = tmp_path / "bad-out"
    bad_out.mkdir()
    bad = motion_carry.CarryParams(
        frames=2,
        film=False,
        hold_feet=False,
        edits={"arcs": [{"limb": "legL", "from": 0.1, "to": 99}]},
    )
    with pytest.raises(ValueError, match="отрезок дуги legL должен быть внутри клипа"):
        motion_carry._run({"motion": motion, "character": MAN}, bad, bad_out, tmp_path)


@pytest.mark.parametrize("limb", ["armL", "armR", "legL"])
def test_holding_in_both_hands_only_protects_the_arms(tmp_path, things, limb):
    inputs = {"motion": write_jagged_walk(tmp_path / "walk.glb"), "character": MAN, "prop": things["prop"]}
    params = motion_carry.CarryParams(
        frames=2, film=False, hold_feet=False, prop_hand="both_left", prop_length_cm=90,
        edits={"arcs": [{"limb": limb, "from": 0.1, "to": 1.8}]},
    )
    out = tmp_path / "out"
    out.mkdir()
    if limb.startswith("arm"):
        with pytest.raises(ValueError, match=f"дугу {limb} нельзя сглаживать"):
            motion_carry._run(inputs, params, out, tmp_path)
    else:
        made = motion_carry._run(inputs, params, out, tmp_path)
        report = json.loads(made["report"].read_text(encoding="utf-8"))
        assert report["done"]["arcs"][0]["limb"] == limb
        assert report["prop"]["hands"].startswith("обе")
