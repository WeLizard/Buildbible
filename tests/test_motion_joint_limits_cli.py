"""Anatomical limits travel through the regular motion-carry CLI and into the exported clip."""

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
