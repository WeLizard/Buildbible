import json

import numpy as np
import pytest

from buildbible.extensions.workbench import motion_carry
from test_motion_carry import FPS, MAN, N, REST, two_view, turn_x, write_walk


def write_arm_donor(path):
    phase = 2 * np.pi * np.arange(N) / N
    turn = {name: np.repeat(np.eye(3)[None], N, axis=0) for name in REST}
    turn["LeftArm"] = turn_x(0.35 * np.sin(phase))
    two_view.write_glb(path, REST, turn, np.repeat(REST["Hips"][None], N, axis=0), FPS, "donor")
    return path


def test_blend_edits_reach_the_real_take_cli_through_safe_project_paths(tmp_path, monkeypatch):
    companion = tmp_path / "companion"
    companion.mkdir()
    motion = write_walk(companion / "walk.glb")
    donor = write_arm_donor(companion / "donor.glb")
    monkeypatch.setattr(motion_carry.jobs, "current_companion", lambda: companion)
    out = tmp_path / "out"
    out.mkdir()

    params = motion_carry.CarryParams(
        frames=2,
        film=False,
        hold_feet=False,
        edits={
            "blends": [{
                "file": {"root": "companion", "path": "donor.glb", "clip": "donor"},
                "base": [0.2, 0.8, 1.8],
                "donor": [0.2, 0.9, 1.8],
                "parts": ["armL"],
                "weight": 0.65,
            }],
        },
    )
    made = motion_carry._run({"motion": motion, "character": MAN}, params, out, tmp_path)
    report = json.loads(made["report"].read_text(encoding="utf-8"))

    blend = report["done"]["blends"][0]
    assert blend["file"] == donor.name
    assert blend["clip"] == "donor"
    assert blend["base"] == [0.2, 0.8, 1.8]
    assert blend["donor"] == [0.2, 0.9, 1.8]
    assert blend["parts"] == ["armL"]
    assert blend["weight"] == 0.65


@pytest.mark.parametrize("blends", [1, [None], [{"file": {"root": [], "path": "clip.glb"}}]])
def test_blend_rejects_malformed_input(blends, tmp_path, monkeypatch):
    monkeypatch.setattr(motion_carry.jobs, "current_companion", lambda: tmp_path)
    with pytest.raises(ValueError):
        motion_carry.clips_of({"blends": blends})


def test_blend_donor_cannot_escape_the_companion(tmp_path, monkeypatch):
    companion = tmp_path / "companion"
    companion.mkdir()
    motion = write_walk(companion / "walk.glb")
    monkeypatch.setattr(motion_carry.jobs, "current_companion", lambda: companion)
    out = tmp_path / "out"
    out.mkdir()
    params = motion_carry.CarryParams(
        frames=2,
        film=False,
        hold_feet=False,
        edits={
            "blends": [{
                "file": {"root": "companion", "path": "../outside.glb", "clip": "donor"},
                "base": [0.2, 0.8, 1.8],
                "donor": [0.2, 0.9, 1.8],
                "parts": ["armL"],
                "weight": 0.65,
            }],
        },
    )
    with pytest.raises(ValueError, match="за пределами проекта"):
        motion_carry._run({"motion": motion, "character": MAN}, params, out, tmp_path)