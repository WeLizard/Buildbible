from __future__ import annotations

import json
import struct

import pytest

from buildbible.extensions.motion_studio import contact_tools as tools


def _glb(doc: dict) -> bytes:
    raw = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    raw += b" " * (-len(raw) % 4)
    total = 12 + 8 + len(raw)
    return struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<II", len(raw), 0x4E4F534A) + raw


def _valid() -> bytes:
    return _glb({"asset": {"version": "2.0"}, "buffers": [{"byteLength": 0}]})


def test_validate_glb_accepts_self_contained_glb_and_data_uri() -> None:
    doc = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 1, "uri": "data:application/octet-stream;base64,AA=="}]}
    assert tools._validate_glb(_glb(doc))["asset"]["version"] == "2.0"


@pytest.mark.parametrize("bad", [b"", b"not glb", b"glTF" + b"\x00" * 20])
def test_validate_glb_rejects_bad_containers(bad: bytes) -> None:
    with pytest.raises(tools.ContactToolError):
        tools._validate_glb(bad)


@pytest.mark.parametrize("uri", ["textures/diffuse.png", "../outside.bin", "https://example.test/a.bin", "C:\\outside.bin"])
def test_validate_glb_rejects_external_or_parent_uri(uri: str) -> None:
    with pytest.raises(tools.ContactToolError):
        tools._validate_glb(_glb({"asset": {"version": "2.0"}, "images": [{"uri": uri}]}))


@pytest.mark.parametrize("grip", [[0.5, 0.5], [0, 0, 1.1], [True, 0.5, 0.5], [float("nan"), 0.5, 0.5]])
def test_validate_grip_rejects_bad_values(grip: list[float]) -> None:
    with pytest.raises(tools.ContactToolError):
        tools._validate_grip(grip)


def test_validate_grip_returns_three_fractions() -> None:
    assert tools._validate_grip([0, 0.5, 1]) == (0.0, 0.5, 1.0)


def test_safe_summary_drops_upstream_paths() -> None:
    data = tools._safe_summary({
        "holds": True,
        "grips": [{"holds": True, "squeeze": 2.0, "at": {"theta": 1, "path": "C:\\secret"}}],
        "exports": {"glb": "C:\\Temp\\private.glb"},
        "animations": [{"name": "Grip", "seconds": 1, "channels": 20}],
    }, (0.5, 0.5, 0.5))
    value = json.loads(data)
    assert value["holds"] is True
    assert "C:\\Temp" not in data.decode("utf-8")
    assert "path" not in value["grips"][0]["at"]


def test_catalog_exposes_only_the_supported_input_contracts(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("BUILDBIBLE_MOTION_HOME", str(tmp_path))
    archive = tools.foot_contact_package()
    archive.parent.mkdir()
    missing = next(item for item in tools.catalog() if item["id"] == "blender-foot-contact")
    assert missing["state"] == "source_only"
    assert missing["local_archive_available"] is False
    archive.touch()
    entries = {item["id"]: item for item in tools.catalog()}
    assert entries["handhold"]["state"] == "ready"
    assert entries["handhold"]["operation"] == "hold_bytes"
    assert entries["intent-retarget"]["state"] == "local_cli_ready"
    assert entries["intent-retarget"]["operation"] is None
    assert entries["intent-retarget"]["inputs"][0]["allow_pickle"] is False
    assert entries["blender-foot-contact"]["state"] == "local_addon_archive_available"
    assert entries["blender-foot-contact"]["operation"] is None


def test_the_folder_of_the_tools_is_the_owners_setting(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("BUILDBIBLE_MOTION_HOME", raising=False)
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path))
    assert tools.motion_home() == tmp_path / "motion-lab"
    (tmp_path / "settings.json").write_text(json.dumps({"motion_home": str(tmp_path / "mine")}), encoding="utf-8")
    assert tools.motion_home() == tmp_path / "mine"
    monkeypatch.setenv("BUILDBIBLE_MOTION_HOME", str(tmp_path / "said"))
    assert tools.motion_home() == tmp_path / "said"


def test_local_npz_validation_refuses_pickle_arrays(tmp_path) -> None:
    import numpy as np

    path = tmp_path / "unsafe.npz"
    np.savez(
        path,
        world=np.zeros((1, 1, 4, 4), dtype=np.float32),
        names=np.array(["Root"]),
        parents=np.array([-1], dtype=np.int32),
        rest=np.zeros((1, 4, 4), dtype=np.float32),
        payload=np.array([{"execute": "no"}], dtype=object),
    )
    with pytest.raises(tools.ContactToolError, match="object array|pickle"):
        tools._validate_local_npz(path)
