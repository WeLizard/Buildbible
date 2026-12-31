from __future__ import annotations

import json
from pathlib import Path

import pytest

from buildbible.extensions.workbench import motion, motion_capture_log as logs
from buildbible.onboarding import jobs


def _file(root: Path, name: str, data: dict) -> str:
    folder = root / "docs/media/poses"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path.relative_to(root).as_posix()


def test_lists_only_direct_pose_json_files(tmp_path: Path) -> None:
    _file(tmp_path, "pose_cat.json", {"unity": True})
    _file(tmp_path, "not-a-pose.json", {})
    dated = tmp_path / "docs/media/poses/20261226-123456"
    dated.mkdir()
    (dated / "pose_mouse.json").write_text("{}", encoding="utf-8")
    nested = tmp_path / "docs/media/poses/extra"
    nested.mkdir()
    (nested / "pose_ignored.json").write_text("{}", encoding="utf-8")
    assert logs.list_logs(tmp_path)["logs"] == [
        {"path": "docs/media/poses/20261226-123456/pose_mouse.json", "size": (dated / "pose_mouse.json").stat().st_size},
        {"path": "docs/media/poses/pose_cat.json", "size": (tmp_path / "docs/media/poses/pose_cat.json").stat().st_size},
    ]


def test_reads_legacy_fields_and_one_frame(tmp_path: Path) -> None:
    path = _file(tmp_path, "pose_cat.json", {
        "unity": True, "fps": 30, "rest": {"Root": [0, 0, 0, 0, 0, 0, 1]},
        "frames": {"0": {"Root": [1, 2, 3, 0, 0, 0, 1]}, "1": {"Root": [2, 3, 4, 0, 0, 0, 1]}},
    })
    result = logs.read_log(tmp_path, path, 1)
    assert result["unity"] is True and result["fps"] == 30
    assert result["rest"]["Root"] == [0, 0, 0, 0, 0, 0, 1]
    assert result["channels"] == ["Root"] and result["frame_count"] == 2
    assert result["frames"] == {"1": {"Root": [2, 3, 4, 0, 0, 0, 1]}}


def test_reads_unity_poses_v2_sample_and_root_space_frame(tmp_path: Path) -> None:
    path = _file(tmp_path, "pose_mouse.json", {
        "schema": "unity-poses/2", "actor": "mouse", "fps": 24, "parents": {"Root": None, "Hand": "Root"},
        "samples": [{"time": 0, "stamp": "a", "root": [0, 0, 0], "before": {}, "beforeRoot": [0, 0, 0], "clips": []}],
        "frames": {"0": {"Hand": [0, 0, 0, 0, 0, 0, 1]}},
    })
    result = logs.read_log(tmp_path, path, 0)
    assert result["schema"] == "unity-poses/2" and result["actor"] == "mouse"
    assert result["channels"] == ["Hand", "Root"]
    assert result["samples"][0]["root"] == [0, 0, 0]
    assert result["frames"]["0"]["Hand"] == [0, 0, 0, 0, 0, 0, 1]


def test_reads_actual_unity_dictionary_without_shifting_missing_frames(tmp_path: Path) -> None:
    sample = {"time": .2, "stamp": 471, "root": [1, 2, 3], "blendshapes": {"Blink_L": 12}}
    path = _file(tmp_path, "pose_cat.json", {
        "schema": "unity-poses/2", "actor": "cat", "fps": 10,
        "samples": {"0": {}, "2": sample}, "frames": {"0": {}, "2": {"Hand": [0, 0, 0, 0, 0, 0, 1]}},
    })
    result = logs.pose_logs(tmp_path, path, frame=2)
    assert result["samples"] == {"2": sample}
    assert list(result["frames"]) == ["2"]
    with pytest.raises(ValueError, match="нет кадра"):
        logs.pose_logs(tmp_path, path, frame=1)


def test_rejects_paths_outside_pose_folder_and_bad_frame(tmp_path: Path) -> None:
    outside = tmp_path / "docs/media/poses-other/pose_bad.json"
    outside.parent.mkdir(parents=True)
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        logs.read_log(tmp_path, "docs/media/poses-other/pose_bad.json")
    path = _file(tmp_path, "pose_cat.json", {"frames": {"0": {}}})
    with pytest.raises(ValueError):
        logs.read_log(tmp_path, path, -1)


def test_refuses_oversized_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _file(tmp_path, "pose_cat.json", {"frames": {"0": {}}})
    monkeypatch.setattr(logs, "MAX_FILE_BYTES", 1)
    with pytest.raises(ValueError, match="лимита"):
        logs.read_log(tmp_path, path)


def test_motion_studio_registers_and_dispatches_pose_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tool = jobs.TOOLS["motion-studio"]
    assert "pose_logs" in tool.agent_actions
    assert "protectedFrames" in tool.agent_actions["motion_lab"].fields
    monkeypatch.setattr(motion, "project_folders", lambda _state, _project: (tmp_path, tmp_path))
    monkeypatch.setattr(motion.motion_capture_log, "pose_logs", lambda product, path=None, frame=None: {
        "product": str(product), "path": path, "frame": frame,
    })
    assert motion._run_tool_action("pose_logs", {"project": "p", "path": "docs/media/poses/pose_x.json", "frame": 2}, None) == {
        "product": str(tmp_path), "path": "docs/media/poses/pose_x.json", "frame": 2,
    }
