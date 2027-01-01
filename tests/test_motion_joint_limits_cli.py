"""Anatomical limits travel through the regular motion-carry CLI and into the exported clip."""

import json

import numpy as np

from test_motion_carry import FPS, N, _turns, carried, write_walk


def test_limits_reports_full_clip_even_when_the_export_is_trimmed(tmp_path):
    source = write_walk(tmp_path / "walk.glb")
    wrist = "mixamorig:LeftHand"
    edits = {"range": [0.5, 1.5], "layers": [{"name": "Wrist", "bones": {wrist: {"r": [{"t": 0, "v": [148, 0, 0]}]}}}]}
    plain_dir, limited_dir = tmp_path / "plain", tmp_path / "limited"
    plain_dir.mkdir()
    limited_dir.mkdir()
    params = {"frames": 2, "hold_feet": False, "stance": False}
    plain, before = carried(plain_dir, {"motion": source}, edits=edits, **params)
    limited, after = carried(limited_dir, {"motion": source}, edits={**edits, "limits": True}, **params)

    assert "limits" not in before["done"]
    assert before["clip"]["frames"] == after["clip"]["frames"] == FPS + 1
    stats = after["done"]["limits"]
    assert set(stats) == {"before", "after", "frames", "changed"}
    assert stats["frames"] >= N - 1
    assert 0 < stats["changed"] <= stats["frames"]
    assert 0 <= stats["after"] < stats["before"] <= stats["frames"]
    assert any(m["kind"] == "limit" and m["bone"] == wrist for m in before["findings"])
    assert not any(m["kind"] == "limit" and m["bone"] == wrist for m in after["findings"])

    original = _turns(plain["clip_glb"])[wrist]
    corrected = _turns(limited["clip_glb"])[wrist]
    assert np.abs((original * corrected).sum(axis=-1)).min() < 0.99


def test_the_limits_beside_a_model_are_its_limits_everywhere(tmp_path):
    source = write_walk(tmp_path / "fox_red.glb")
    wrist = "mixamorig:LeftHand"
    edits = {"layers": [{"name": "Wrist", "bones": {wrist: {"r": [{"t": 0, "v": [60, 0, 0]}]}}}]}
    told = lambda report: [m["what"] for m in report["findings"] if m["kind"] == "limit" and m["bone"] == wrist]
    out = [tmp_path / name for name in ("people", "own", "mended")]
    for folder in out:
        folder.mkdir()
    params = {"frames": 2, "hold_feet": False, "stance": False}
    assert told(carried(out[0], {"motion": source}, edits=edits, **params)[1]) == [], "a hand of a person goes so far"
    (tmp_path / "joint_limits_fox.json").write_text(json.dumps({"about": "x", "joints": {"wrist": {"palm": 45, "back": 45, "turn_in": 45, "turn_out": 45}}}), encoding="utf-8")
    own = told(carried(out[1], {"motion": source}, edits=edits, **params)[1])
    assert len(own) == 1 and "у этой модели до 45°" in own[0], own
    mended, report = carried(out[2], {"motion": source}, edits={**edits, "limits": True}, **params)
    assert told(report) == [] and report["done"]["limits"]["after"] < report["done"]["limits"]["before"]
