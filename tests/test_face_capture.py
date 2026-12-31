"""Live face capture (extensions/workbench/face_capture.py): what goes to Faceit, who owns the stream, the
models it downloads and the files the page gets. No camera, no network, no Blender: a local UDP socket stands
in for Faceit and the download reads a local file."""
from __future__ import annotations

import hashlib
import socket
import struct
import time
from pathlib import Path

import pytest

from buildbible.extensions.workbench import face_capture as fc
from buildbible.onboarding import jobs


def _unpack(packet: bytes):
    def string(at):
        end = packet.index(b"\x00", at)
        return packet[at:end].decode(), (end + 4) & ~3
    address, at = string(0)
    tags, at = string(at)
    values = []
    for tag in tags[1:]:
        values.append(struct.unpack(">i" if tag == "i" else ">f", packet[at:at + 4])[0])
        at += 4
    return address, values


@pytest.fixture(autouse=True)
def fresh_stream():
    fc.STREAM.close()
    yield
    fc.STREAM.close()


def test_frame_packets_follow_face_cap_and_faceit_head_order():
    weights = [i / 100 for i in range(52)]
    out = [_unpack(p) for p in fc.packets(weights, (10.0, -5.0, 2.0), None, "arkit52")]
    assert [a for a, _ in out[:52]] == ["/W"] * 52
    assert out[51][1][0] == 51 and out[51][1][1] == pytest.approx(0.51)
    # the page sends (yaw, pitch, roll); Faceit's Face Cap receiver reads /HR pitch yaw roll
    assert out[-1] == ("/HR", [pytest.approx(-5.0), pytest.approx(10.0), pytest.approx(2.0)])


def test_openxr_channels_only_when_chosen():
    weights, xr = [0.0] * 52, [0.5] * 68
    assert not any(a == "/XR/W" for a, _ in map(_unpack, fc.packets(weights, (0, 0, 0), xr, "arkit52")))
    both = [a for a, _ in map(_unpack, fc.packets(weights, (0, 0, 0), xr, "both"))]
    assert both.count("/W") == 52 and both.count("/XR/W") == 68
    only = [a for a, _ in map(_unpack, fc.packets(weights, (0, 0, 0), xr, "openxr68"))]
    assert only.count("/W") == 0 and only.count("/XR/W") == 68 and only[-1] == "/HR"


def test_stream_goes_to_local_faceit_only_with_the_key(monkeypatch):
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    monkeypatch.setattr(fc, "FACEIT", receiver.getsockname())
    try:
        started = fc.action("start", {"transmit": False}, None)
        key = started["session"]
        frame = {"timestamp": 1.0, "weights": [0.25] * 52, "rotation": [1.0, 2.0, 3.0]}
        with pytest.raises(fc.Refused):
            fc.action("frame", {"session": "someone-else", "frame": frame}, None)
        with pytest.raises(fc.Refused):  # a second page cannot take the stream over
            fc.action("start", {}, None)
        fc.action("output", {"session": key, "enabled": True}, None)
        assert fc.action("frame", {"session": key, "frame": frame}, None)["frames"] == 1
        got = [_unpack(receiver.recvfrom(256)[0]) for _ in range(53)]
        assert got[0][0] == "/W" and got[-1][0] == "/HR"
        with pytest.raises(fc.Refused):  # time must go forward
            fc.action("frame", {"session": key, "frame": frame}, None)
        with pytest.raises(fc.Refused):  # the page names no address: an extra field is refused
            fc.action("frame", {"session": key, "frame": dict(frame, timestamp=2.0, host="10.0.0.1")}, None)
        with pytest.raises(fc.Refused):
            fc.action("frame", {"session": key, "frame": dict(frame, timestamp=2.0, weights=[2.0] * 52)}, None)
        fc.action("stop", {"session": key}, None)
        assert fc.action("status", {}, None)["running"] is False
    finally:
        receiver.close()


def test_stream_closes_when_the_page_goes_silent(monkeypatch):
    monkeypatch.setattr(fc, "LEASE_SECONDS", 0.05)
    fc.action("start", {}, None)
    time.sleep(0.3)
    assert fc.STREAM.key is None


def _fake_model(monkeypatch, tmp_path, data: bytes, sha: str):
    source = tmp_path / "remote.tflite"
    source.write_bytes(data)
    monkeypatch.setitem(fc.MODELS, "expression_mapper",
                        {"url": source.as_uri(), "sha256": sha, "size": len(data)})


def _wait(state, key):
    for _ in range(200):
        info = fc.models_status(state)["models"][key]
        if info["cached"] or info.get("error"):
            return info
        time.sleep(0.02)
    raise AssertionError("download did not finish")


def test_model_is_kept_only_when_its_checksum_matches(monkeypatch, tmp_path):
    state = tmp_path / "state"
    fc._DOWNLOADS.clear()
    _fake_model(monkeypatch, tmp_path, b"not the published file", "0" * 64)
    fc.action("models-download", {"model": "expression_mapper", "retry": True}, state)
    info = _wait(state, "expression_mapper")
    assert not info["cached"] and "контрольная сумма" in info["error"]
    # polls do not restart a failed download; only the page's explicit retry does
    assert fc.action("models-download", {"model": "expression_mapper"}, state)["models"]["expression_mapper"]["error"]
    data = b"model bytes"
    _fake_model(monkeypatch, tmp_path, data, hashlib.sha256(data).hexdigest())
    fc.action("models-download", {"model": "expression_mapper", "retry": True}, state)
    assert _wait(state, "expression_mapper")["cached"]
    served = fc.ui_file("models/gnm/expression_mapper.tflite", state)
    assert served is not None and served.read_bytes() == data
    assert fc.ui_file("models/gnm/../../secret.tflite", state) is None
    fc.action("models-clear", {}, state)
    assert not fc.models_status(state)["models"]["expression_mapper"]["cached"]


def test_the_model_of_a_body_is_found_beside_the_model_of_a_face(monkeypatch, tmp_path):
    monkeypatch.setattr(fc, "UI_DIR", tmp_path / "ui")
    models, state = tmp_path / "models", tmp_path / "state"
    models.mkdir()
    face = models / "face_landmarker.task"
    face.write_bytes(b"face")
    assert fc.ui_file("models/pose_landmarker.task", state) is None, "nothing is named yet"
    monkeypatch.setattr(fc.services, "runtimes", lambda _state: {"face": {"model": str(face)}})
    assert fc.ui_file("models/face_landmarker.task", state) == face
    assert fc.ui_file("models/pose_landmarker.task", state) is None, "the owner has no such model"
    (models / "pose_landmarker_lite.task").write_bytes(b"lite")
    assert fc.ui_file("models/pose_landmarker.task", state).name == "pose_landmarker_lite.task"
    (models / "pose_landmarker_full.task").write_bytes(b"full")
    assert fc.ui_file("models/pose_landmarker.task", state).name == "pose_landmarker_full.task"
    assert fc.ui_file("models/pose_landmarker_full.task", state) is None, "only the one name is given out"


def test_unknown_action_and_model_are_refused():
    with pytest.raises(fc.Refused):
        fc.action("shell", {}, None)
    with pytest.raises(fc.Refused):
        fc.action("models-download", {"model": "anything"}, Path("."))


def test_capture_is_a_part_of_the_face_tool_not_a_menu_item(monkeypatch, tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setattr(fc, "UI_DIR", ui)
    monkeypatch.setitem(jobs.TOOLS, "x", jobs.TOOLS.get("x"))  # keep the registry restorable
    jobs.TOOLS.pop("x", None)
    fc.configure(None)
    try:
        assert fc.TOOL in jobs.TOOLS
        assert fc.TOOL not in [t["id"] for t in jobs.describe_tools(None, every=True)]
        assert jobs.tool_ui_file(fc.TOOL, "index.html") == ui / "index.html"
    finally:
        jobs.TOOLS.pop(fc.TOOL, None)


def test_page_is_ready_only_with_its_runtimes_and_a_face_model(monkeypatch, tmp_path):
    # a copy of the Studio without the build's runtimes (they are not in git) shows a note, not a broken page
    ui = tmp_path / "ui"
    (ui / "models").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setattr(fc, "UI_DIR", ui)
    state = tmp_path / "state"
    assert fc.action("status", {}, state)["page_ready"] is False
    (ui / "wasm").mkdir()
    (ui / "wasm" / "vision_wasm_internal.wasm").write_bytes(b"\0asm")
    (ui / "litert-wasm").mkdir()
    assert fc.page_ready(state) is False  # no face model yet
    (ui / "models" / "face_landmarker.task").write_bytes(b"model")
    assert fc.action("status", {}, state)["page_ready"] is True
