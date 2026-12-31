"""Auto-balance is an explicit motion-carry edit and its report follows the exported clip."""

import numpy as np
import pytest

from buildbible.extensions.motion_studio import glb_utils, two_view
from buildbible.extensions.workbench import motion_carry

from test_motion_carry import FPS, REST, _turns, carried, turn_x, write_walk


def _write_lean(path):
    t = np.arange(3 * FPS + 1) / FPS
    ramp = np.clip(np.minimum(t - 0.15, 2.85 - t) / 0.85, 0, 1)
    angle = 0.57 * ramp ** 2 * (3 - 2 * ramp)
    turn = {bone: turn_x(0 * t) for bone in REST}
    for side in ("Left", "Right"):
        for bone in ("UpLeg", "Leg"):
            turn[side + bone] = turn_x(angle)
    hips = np.repeat(REST["Hips"][None], len(t), axis=0)
    leg_drop = REST["LeftUpLeg"][1] - REST["LeftFoot"][1]
    hips[:, 1] -= leg_drop * (1 - np.cos(angle))
    hips[:, 2] += leg_drop * np.sin(angle)
    two_view.write_glb(path, REST, turn, hips, FPS, "Lean")
    model, binary = glb_utils.split_glb(path.read_bytes())
    # A small morph track on a separate mesh makes export prove it preserves the source weights.
    add = glb_utils._append_accessor
    vertices = np.array([[0, 0, 0], [0.01, 0, 0], [0, 0.01, 0]], dtype="<f4")
    position = add(binary, model, vertices.tobytes(), kind="VEC3", count=3,
                   min_vals=vertices.min(axis=0).tolist(), max_vals=vertices.max(axis=0).tolist())
    moved = vertices * 0.1
    delta = add(binary, model, moved.tobytes(), kind="VEC3", count=3,
                min_vals=moved.min(axis=0).tolist(), max_vals=moved.max(axis=0).tolist())
    model["meshes"] = [{"primitives": [{"attributes": {"POSITION": position}, "targets": [{"POSITION": delta}]}]}]
    mesh_node = len(model["nodes"])
    model["nodes"].append({"name": "Morph", "mesh": 0, "translation": [0, 1, 0]})
    model["scenes"][0]["nodes"].append(mesh_node)
    clip = model["animations"][0]
    weights = np.linspace(0, 1, len(t), dtype="<f4")
    output = add(binary, model, weights.tobytes(), kind="SCALAR", count=len(t))
    clip["channels"].append({"sampler": len(clip["samplers"]), "target": {"node": mesh_node, "path": "weights"}})
    clip["samplers"].append({"input": clip["samplers"][0]["input"], "output": output, "interpolation": "STEP"})
    model["buffers"][0]["byteLength"] = len(binary)
    path.write_bytes(glb_utils.join_glb(model, binary))
    return path


def _morph_weights(path):
    model, binary = glb_utils.split_glb(path.read_bytes())
    clip = model["animations"][0]
    track = next(c for c in clip["channels"] if c["target"]["path"] == "weights")
    sampler = clip["samplers"][track["sampler"]]
    assert sampler["interpolation"] == "STEP"
    return tuple(glb_utils.read_accessor(model, binary, sampler[key]) for key in ("input", "output"))


def test_auto_balance_is_opt_in_and_baked_into_the_same_skeleton(tmp_path):
    source = _write_lean(tmp_path / "lean.glb")
    plain_dir, balanced_dir = tmp_path / "plain", tmp_path / "balanced"
    plain_dir.mkdir()
    balanced_dir.mkdir()
    params = {"frames": 2, "hold_feet": False, "stance": False}
    plain, before = carried(plain_dir, {"motion": source}, **params)
    balanced, after = carried(balanced_dir, {"motion": source}, edits={"auto_balance": True}, **params)

    assert "auto_balance" not in before["done"]
    assert before["done"]["feet_held"] == after["done"]["feet_held"] == []
    assert before["clip"]["frames"] == after["clip"]["frames"]
    stats = after["done"]["auto_balance"]
    assert stats.keys() == {"changed", "before", "after", "peakBefore", "peakAfter", "reason"}
    assert stats["changed"] is True
    assert stats["before"] == sum(mark["kind"] == "balance" for mark in before["findings"]) > 0
    assert stats["after"] == sum(mark["kind"] == "balance" for mark in after["findings"])
    assert 0 <= stats["after"] <= stats["before"]
    assert 0 <= stats["peakAfter"] <= stats["peakBefore"]

    for original, exported in zip(_morph_weights(source), _morph_weights(balanced["clip_glb"])):
        np.testing.assert_array_equal(original, exported)

    plain_turns = _turns(plain["clip_glb"])
    balanced_turns = _turns(balanced["clip_glb"])
    assert plain_turns.keys() == balanced_turns.keys()
    assert any(np.abs((plain_turns[name] * balanced_turns[name]).sum(axis=-1)).min() < 0.99999 for name in plain_turns)


@pytest.mark.parametrize("value", [1, "true", None, {}])
def test_auto_balance_rejects_non_booleans(value, tmp_path):
    walk = write_walk(tmp_path / "walk.glb")
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="auto_balance.*true или false"):
        motion_carry._run({"motion": walk}, motion_carry.CarryParams(edits={"auto_balance": value}), out, tmp_path)
    assert list(out.iterdir()) == []
