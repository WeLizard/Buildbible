"""End-to-end tests for the built-in global Motion Studio workbench."""
from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import jobs, mcp_server
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
ORIGIN = "https://bb.example.test"

REPO_ROOT = Path(__file__).resolve().parents[1]
SOMA30_PATH = REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "skeletons" / "soma30.json"


def _load_soma30() -> Dict[str, Any]:
    return json.loads(SOMA30_PATH.read_text(encoding="utf-8"))


def _pack_glb(doc: Dict[str, Any], binary: bytearray) -> bytes:
    bin_bytes = bytes(binary)
    if bin_bytes:
        bin_bytes += b"\0" * (-len(bin_bytes) % 4)
        doc["buffers"] = [{"byteLength": len(bin_bytes)}]
    else:
        doc["buffers"] = []
    js = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    js += b" " * (-len(js) % 4)
    if bin_bytes:
        total = 12 + 8 + len(js) + 8 + len(bin_bytes)
        return (
            struct.pack("<III", GLB_MAGIC, 2, total)
            + struct.pack("<II", len(js), CHUNK_JSON)
            + js
            + struct.pack("<II", len(bin_bytes), CHUNK_BIN)
            + bin_bytes
        )
    total = 12 + 8 + len(js)
    return struct.pack("<III", GLB_MAGIC, 2, total) + struct.pack("<II", len(js), CHUNK_JSON) + js


def _unpack_glb_json(raw: bytes) -> Dict[str, Any]:
    assert len(raw) >= 20 and raw[:4] == b"glTF"
    magic, version, total = struct.unpack_from("<III", raw, 0)
    assert magic == GLB_MAGIC and version == 2 and total <= len(raw)
    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    assert chunk_type == CHUNK_JSON
    return json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))


def _append_view(binary: bytearray, views: List[Dict[str, Any]], payload: bytes) -> int:
    while len(binary) % 4:
        binary.append(0)
    offset = len(binary)
    binary.extend(payload)
    views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(payload)})
    return len(views) - 1


def _rest_world_positions(skel: Dict[str, Any], root_y: float = 0.99) -> List[List[float]]:
    names = skel["names"]
    parents = skel["parents"]
    offsets = skel["offsets"]
    world: List[List[float]] = []
    for i in range(len(names)):
        ox, oy, oz = offsets[i]
        p = parents[i]
        if p < 0:
            world.append([float(ox), float(oy) + root_y, float(oz)])
        else:
            px, py, pz = world[p]
            world.append([px + float(ox), py + float(oy), pz + float(oz)])
    return world


def _write_synthetic_rigged_glb(target: Path, *, root_y: float = 0.99) -> None:
    """Create a valid rigged SOMA30 GLB 2.0 with skinned boxes on body, head, arms and feet."""
    skel = _load_soma30()
    names = skel["names"]
    parents = skel["parents"]
    offsets = skel["offsets"]
    world = _rest_world_positions(skel, root_y=root_y)
    name_to_idx = {n: i for i, n in enumerate(names)}

    positions: List[Tuple[float, float, float]] = []
    joints: List[Tuple[int, int, int, int]] = []
    weights: List[Tuple[float, float, float, float]] = []
    indices: List[int] = []

    box_tris = [
        (0, 1, 2), (0, 2, 3),
        (4, 6, 5), (4, 7, 6),
        (0, 4, 5), (0, 5, 1),
        (1, 5, 6), (1, 6, 2),
        (2, 6, 7), (2, 7, 3),
        (3, 7, 4), (3, 4, 0),
    ]

    def add_joint_box(joint_name: str, hx: float, hy: float, hz: float) -> None:
        j_idx = name_to_idx[joint_name]
        cx, cy, cz = world[j_idx]
        base = len(positions)
        corners = [
            (cx - hx, cy - hy, cz - hz),
            (cx + hx, cy - hy, cz - hz),
            (cx + hx, cy + hy, cz - hz),
            (cx - hx, cy + hy, cz - hz),
            (cx - hx, cy - hy, cz + hz),
            (cx + hx, cy - hy, cz + hz),
            (cx + hx, cy + hy, cz + hz),
            (cx - hx, cy + hy, cz + hz),
        ]
        for pt in corners:
            positions.append(pt)
            joints.append((j_idx, 0, 0, 0))
            weights.append((1.0, 0.0, 0.0, 0.0))
        for a, b, c in box_tris:
            indices.extend((base + a, base + b, base + c))

    # Minimum 8 vertices per body part so Fit QA ConvexHull works cleanly without coplanar errors.
    add_joint_box("Hips", 0.11, 0.10, 0.08)
    add_joint_box("Spine2", 0.10, 0.08, 0.07)
    add_joint_box("Head", 0.08, 0.09, 0.08)
    add_joint_box("LeftLeg", 0.05, 0.08, 0.05)
    add_joint_box("RightLeg", 0.05, 0.08, 0.05)
    add_joint_box("LeftFoot", 0.04, 0.004, 0.06)
    add_joint_box("RightFoot", 0.04, 0.004, 0.06)
    add_joint_box("LeftForeArm", 0.04, 0.04, 0.04)
    add_joint_box("RightForeArm", 0.04, 0.04, 0.04)

    binary = bytearray()
    views: List[Dict[str, Any]] = []
    pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    pos_min = [min(p[k] for p in positions) for k in range(3)]
    pos_max = [max(p[k] for p in positions) for k in range(3)]
    v_pos = _append_view(binary, views, pos_bytes)

    jnt_bytes = b"".join(struct.pack("<4H", *j) for j in joints)
    v_jnt = _append_view(binary, views, jnt_bytes)

    wgt_bytes = b"".join(struct.pack("<4f", *w) for w in weights)
    v_wgt = _append_view(binary, views, wgt_bytes)

    idx_bytes = b"".join(struct.pack("<H", i) for i in indices)
    v_idx = _append_view(binary, views, idx_bytes)

    ibm_bytes = bytearray()
    for wx, wy, wz in world:
        ibm_bytes.extend(
            struct.pack(
                "<16f",
                1.0, 0.0, 0.0, 0.0,
                0.0, 1.0, 0.0, 0.0,
                0.0, 0.0, 1.0, 0.0,
                -wx, -wy, -wz, 1.0,
            )
        )
    v_ibm = _append_view(binary, views, bytes(ibm_bytes))

    accessors = [
        {"bufferView": v_pos, "componentType": 5126, "count": len(positions), "type": "VEC3", "min": pos_min, "max": pos_max},
        {"bufferView": v_jnt, "componentType": 5123, "count": len(joints), "type": "VEC4"},
        {"bufferView": v_wgt, "componentType": 5126, "count": len(weights), "type": "VEC4"},
        {"bufferView": v_idx, "componentType": 5123, "count": len(indices), "type": "SCALAR"},
        {"bufferView": v_ibm, "componentType": 5126, "count": len(names), "type": "MAT4"},
    ]

    nodes: List[Dict[str, Any]] = []
    for j, name in enumerate(names):
        node: Dict[str, Any] = {"name": name}
        if j == 0:
            node["translation"] = [0.0, root_y, 0.0]
        else:
            node["translation"] = [float(v) for v in offsets[j]]
        kids = [c for c, p in enumerate(parents) if p == j]
        if kids:
            node["children"] = kids
        nodes.append(node)
    nodes.append({"name": "Body", "mesh": 0, "skin": 0})

    doc: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "BuildBible Synthetic Test"},
        "scene": 0,
        "scenes": [{"nodes": [0, len(names)]}],
        "nodes": nodes,
        "meshes": [
            {
                "name": "Body",
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2},
                        "indices": 3,
                    }
                ],
            }
        ],
        "skins": [{"joints": list(range(len(names))), "skeleton": 0, "inverseBindMatrices": 4}],
        "bufferViews": views,
        "accessors": accessors,
    }
    target.write_bytes(_pack_glb(doc, binary))


def _write_synthetic_clip_glb(
    target: Path,
    *,
    clip_name: str = "Idle",
    frames: int = 12,
    fps: int = 30,
    root_y: float = 0.99,
    swing_rad: float = 0.08,
) -> None:
    """Create a valid SOMA30 skeleton animation GLB 2.0."""
    skel = _load_soma30()
    names = skel["names"]
    parents = skel["parents"]
    offsets = skel["offsets"]

    times = [f / float(fps) for f in range(frames)]
    roots = []
    for f in range(frames):
        phase = (2.0 * math.pi * f) / max(1, frames - 1)
        roots.append((0.0, root_y + 0.008 * math.sin(phase), 0.0))

    forearm_l = names.index("LeftForeArm")
    forearm_r = names.index("RightForeArm")

    binary = bytearray()
    views: List[Dict[str, Any]] = []
    v_t = _append_view(binary, views, b"".join(struct.pack("<f", t) for t in times))
    v_root = _append_view(binary, views, b"".join(struct.pack("<3f", *r) for r in roots))

    accessors: List[Dict[str, Any]] = [
        {"bufferView": v_t, "componentType": 5126, "count": frames, "type": "SCALAR", "min": [times[0]], "max": [times[-1]]},
        {"bufferView": v_root, "componentType": 5126, "count": frames, "type": "VEC3"},
    ]

    for j in range(len(names)):
        rots: List[Tuple[float, float, float, float]] = []
        for f in range(frames):
            phase = (2.0 * math.pi * f) / max(1, frames - 1)
            if j in (forearm_l, forearm_r):
                ang = swing_rad * math.sin(phase)
                rots.append((math.sin(ang * 0.5), 0.0, 0.0, math.cos(ang * 0.5)))
            else:
                rots.append((0.0, 0.0, 0.0, 1.0))
        v_r = _append_view(binary, views, b"".join(struct.pack("<4f", *q) for q in rots))
        accessors.append({"bufferView": v_r, "componentType": 5126, "count": frames, "type": "VEC4"})

    nodes: List[Dict[str, Any]] = []
    for j, name in enumerate(names):
        node: Dict[str, Any] = {"name": name}
        if j == 0:
            node["translation"] = [0.0, root_y, 0.0]
        else:
            node["translation"] = [float(v) for v in offsets[j]]
        kids = [c for c, p in enumerate(parents) if p == j]
        if kids:
            node["children"] = kids
        nodes.append(node)

    samplers: List[Dict[str, Any]] = [{"input": 0, "output": 1, "interpolation": "LINEAR"}]
    channels: List[Dict[str, Any]] = [{"sampler": 0, "target": {"node": 0, "path": "translation"}}]
    for j in range(len(names)):
        samplers.append({"input": 0, "output": 2 + j, "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": j, "path": "rotation"}})

    doc: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "BuildBible Synthetic Clip"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "bufferViews": views,
        "accessors": accessors,
        "animations": [{"name": clip_name, "samplers": samplers, "channels": channels}],
        "extras": {"skeleton": "soma30", "fps": fps},
    }
    target.write_bytes(_pack_glb(doc, binary))


def _wait_job(client: TestClient, project_url: str, job_id: str, timeout_s: float = 30.0) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        state = client.get(f"{project_url}/jobs/{job_id}").json()
        if state["finished"]:
            return state
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s")


def _cleanup_motion_ops() -> None:
    for op_id in (
        "motion-rig-character",
        "motion-generate-clip",
        "motion-export-pack",
        "motion-video-frame",
        "video-steady",
    ):
        jobs.OPERATIONS.pop(op_id, None)
    jobs.OPERATIONS.pop("motion-film", None)
    jobs.TOOLS.pop("motion-studio", None)


@pytest.fixture
def motion_studio_env(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    app = create_app(state / "bb.db")
    owner = owner_client(app)

    projects: Dict[str, Tuple[str, Path, Path]] = {}
    for pid in ("alpha", "beta"):
        prod = tmp_path / f"{pid}-prod"
        comp = tmp_path / f"{pid}-comp"
        prod.mkdir()
        if pid == "alpha":
            _write_synthetic_rigged_glb(prod / "hero_rigged.glb")
            _write_synthetic_clip_glb(prod / "idle_clip.glb", clip_name="IdleSrc", swing_rad=0.06)
            _write_synthetic_clip_glb(prod / "walk_clip.glb", clip_name="WalkSrc", swing_rad=0.14)
        res = owner.post("/api/connected", json={"product": str(prod), "companion": str(comp)})
        assert res.status_code in (200, 201), res.text
        proj_id = res.json()["project_id"]
        projects[pid] = (f"/api/connected/{proj_id}", prod, comp)

    yield state, app, owner, projects
    _cleanup_motion_ops()


@pytest.mark.parametrize("libraries, source", [(True, "system:py-3"), (False, "studio:sys.executable")])
def test_a_system_python_without_the_libraries_does_not_stand_before_the_studios_own(monkeypatch, tmp_path, libraries, source):
    from buildbible.extensions.motion_studio import providers
    monkeypatch.delenv("BB_MOTION_PYTHON", raising=False)
    monkeypatch.setattr(providers.shutil, "which", lambda name: "py.exe")
    monkeypatch.setattr(providers, "_probe", lambda cmd, force=False: {"command": cmd, "ok": True, "numpy": libraries, "scipy": False, "PIL": libraries})
    found = providers.probe_python(tmp_path)
    assert found["source"] == source and found["command"] == providers.python_cmd(tmp_path) == (["py.exe", "-3"] if libraries else [sys.executable])


def test_motion_studio_global_registration_and_status(motion_studio_env):
    _state, _app, owner, projects = motion_studio_env

    tools = owner.get("/api/workbench/tools").json()["tools"]
    motion_tools = [t for t in tools if t["id"] == "motion-studio"]
    assert len(motion_tools) == 1
    tool = motion_tools[0]
    assert tool["project"] is None
    assert tool["has_status"] is True
    assert tool["has_action"] is True
    assert tool["ui_url"] == "/api/workbench/ui/motion-studio/index.html"
    assert set(tool["operations"]) == {
        "motion-rig-character",
        "motion-generate-clip",
        "motion-export-pack",
        "motion-video-frame",
        "motion-carry",
        "motion-film",
        "motion-animator",
        "rig-seat",
        "video-steady",
    }

    for pid in ("alpha", "beta"):
        wb = owner.get(f"{projects[pid][0]}/workbench").json()
        assert "motion-studio" in {t["id"] for t in wb["tools"]}
        assert set(tool["operations"]) <= {o["id"] for o in wb["operations"]}

    status_res = owner.get("/api/workbench/tools/motion-studio/status")
    assert status_res.status_code == 200, status_res.text
    status = status_res.json()
    assert status["tool_id"] == "motion-studio"
    assert set(status["stages"].keys()) == {"rig", "motion", "qa", "export"}
    assert {p["id"] for p in status["stages"]["rig"]} >= {"skintokens", "passthrough_rig", "blender_manual_rig"}
    motion_ids = [p["id"] for p in status["stages"]["motion"]]
    assert {"engine:kimodo", "clip_library", "clip_import", "engine:gemx", "engine:sam3d-comfy", "engine:rgbmocap"} <= set(motion_ids)
    assert motion_ids.index("engine:gemx") < motion_ids.index("engine:sam3d-comfy")
    by_id = {p["id"]: p for p in status["stages"]["motion"]}
    assert by_id["engine:gemx"]["operation"] == "video-to-motion" and by_id["engine:gemx"]["kind"] == "video"
    assert by_id["engine:kimodo"]["operation"] == "text-to-motion" and by_id["engine:kimodo"]["kind"] == "text"
    # Not set up on a fresh state: the engine names what is missing instead of failing later.
    assert by_id["engine:rgbmocap"]["status"] == "not_configured" and "dir" in by_id["engine:rgbmocap"]["detail"]
    assert [p["id"] for p in status["stages"]["qa"]] == ["motion_checks"]
    assert {p["id"] for p in status["stages"]["export"]} >= {"merged_glb", "clip_folder_pack"}
    assert {p["id"] for p in status["presets"]} >= {"locomotion", "combat", "custom"}
    assert "translator" in status and "clip_library" in status


def test_motion_studio_runtimes_and_mobile_guard(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    db_path = state / "mobile.db"
    local = create_app(db_path=db_path, mobile_origin=ORIGIN)
    mobile = create_app(db_path=db_path, mobile_origin=ORIGIN, mobile_only=True)
    owner = owner_client(local)
    phone = TestClient(mobile, base_url=ORIGIN)

    headers = {"X-BuildBible-Owner-Token": local.state.session_mgr.owner_token}
    pairing = owner.post("/api/mobile-device/pairings", json={"label": "Phone"}, headers=headers).json()
    code = urlsplit(pairing["url"]).fragment
    assert phone.post("/pair", json={"code": code}, headers={"Origin": ORIGIN}).status_code == 204
    verif = phone.get("/pair/status").json()["verification"]
    devices = owner.get("/api/mobile-device/status", headers=headers).json()["devices"]
    dev = next(d for d in devices if d["verification"] == verif)
    assert owner.post(f"/api/mobile-device/{dev['id']}/approve", headers=headers).status_code == 204

    try:
        assert owner.get("/api/workbench/tools").status_code == 200
        assert owner.get("/api/workbench/runtimes").status_code == 200

        put_res = owner.put(
            "/api/workbench/runtimes/motion-bricks",
            json={"values": {"bin": "missing-cli.exe", "model": "missing-model"}},
        )
        assert put_res.status_code == 200, put_res.text
        assert put_res.json()["name"] == "motion-bricks"
        assert "motion-bricks" in owner.get("/api/workbench/runtimes").json()["runtimes"]

        clr_res = owner.put(
            "/api/workbench/runtimes/motion-bricks",
            json={"values": {"bin": None, "model": None}},
        )
        assert clr_res.status_code == 200

        bad_name = owner.put("/api/workbench/runtimes/bad_name", json={"values": {"bin": "x"}})
        assert bad_name.status_code == 422

        origin_hdr = {"Origin": ORIGIN}
        assert phone.get("/api/workbench/runtimes").status_code == 403
        assert phone.put("/api/workbench/runtimes/kimodo", json={"values": {"bin": "x"}}, headers=origin_hdr).status_code == 403
        assert phone.get("/api/workbench/tools/motion-studio/status").status_code == 403
    finally:
        _cleanup_motion_ops()


def test_motion_studio_ui_assets_served_cleanly(motion_studio_env):
    _state, _app, owner, _projects = motion_studio_env
    assert owner.get("/api/workbench/tools").status_code == 200

    idx = owner.get("/api/workbench/ui/motion-studio/index.html")
    assert idx.status_code == 200
    assert "text/html" in idx.headers["content-type"]
    assert "./motion-studio.js" in idx.text
    # the page opens on one quiet line, never on a layout that gives way to another
    assert 'class="ms-app is-waiting"' in idx.text
    assert ".ms-app.is-waiting > :not(.ms-wait) { display: none !important; }" in owner.get("/api/workbench/ui/motion-studio/motion-studio.css").text

    css = owner.get("/api/workbench/ui/motion-studio/motion-studio.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]

    js = owner.get("/api/workbench/ui/motion-studio/motion-studio.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert forbidden not in js.text, f"Forbidden string {forbidden!r} found in motion-studio.js"
    js_without_svg_ns = js.text.replace("http://www.w3.org/2000/svg", "")
    for forbidden in ("http://", "https://"):
        assert forbidden not in js_without_svg_ns, f"Forbidden string {forbidden!r} found in motion-studio.js"

    bad = owner.get("/api/workbench/ui/motion-studio/..%2F..%2Fapp.py")
    assert bad.status_code in (400, 404, 422)


def _job_output(owner: TestClient, base: str, job: Dict[str, Any], key: str):
    rel = f"jobs/{job['id']}/{job['outputs'][key]['file']}"
    res = owner.get(f"{base}/file", params={"root": "companion", "path": rel})
    assert res.status_code == 200, res.text
    return res


def test_motion_studio_e2e_synthetic_pipeline(motion_studio_env):
    _state, _app, owner, projects = motion_studio_env
    base, _prod, _comp = projects["alpha"]

    assert owner.get("/api/workbench/tools").status_code == 200
    status = owner.get("/api/workbench/tools/motion-studio/status").json()
    if not status["python"]["ok"] or not status["python"]["numpy"] or not status["python"]["PIL"]:
        pytest.fail(f"Worker Python lacks required libs (numpy/PIL): {status['python']}")

    hero_src = owner.post(f"{base}/assets", json={"asset": "hero-src", "source": "product", "path": "hero_rigged.glb"}).json()
    idle_src = owner.post(f"{base}/assets", json={"asset": "idle-src", "source": "product", "path": "idle_clip.glb"}).json()
    walk_src = owner.post(f"{base}/assets", json={"asset": "walk-src", "source": "product", "path": "walk_clip.glb"}).json()

    # 1. Rig (passthrough_rig)
    rig_job = owner.post(
        f"{base}/jobs",
        json={"operation": "motion-rig-character", "inputs": {"mesh": f"hero-src@{hero_src['sha']}"}, "params": {"provider": "passthrough_rig"}},
    )
    assert rig_job.status_code == 202, rig_job.text
    rig_done = _wait_job(owner, base, rig_job.json()["id"])
    assert rig_done["status"] == "preview", rig_done
    rig_report = _job_output(owner, base, rig_done, "rig_report").json()
    assert rig_report["bone_count"] == 30
    kept_char = owner.post(f"{base}/jobs/{rig_done['id']}/keep", json={"output": "rigged_glb", "asset": "char-rig"}).json()
    char_ref = f"char-rig@{kept_char['sha']}"

    # 2. Generate (clip_import for idle and walk)
    motion_refs: Dict[str, str] = {}
    for slot_name, src in (("idle", idle_src), ("walk", walk_src)):
        gen_job = owner.post(
            f"{base}/jobs",
            json={
                "operation": "motion-generate-clip",
                "inputs": {"clip": f"{slot_name}-src@{src['sha']}"},
                "params": {"provider": "clip_import", "slot": slot_name, "fps": 30},
            },
        )
        assert gen_job.status_code == 202, gen_job.text
        gen_done = _wait_job(owner, base, gen_job.json()["id"])
        assert gen_done["status"] == "preview", gen_done
        sheet_bytes = _job_output(owner, base, gen_done, "sheet_png").content
        assert sheet_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        checks_json = _job_output(owner, base, gen_done, "checks_json").json()
        assert checks_json["frames"] >= 2
        kept_motion = owner.post(f"{base}/jobs/{gen_done['id']}/keep", json={"output": "motion_glb", "asset": f"motion-{slot_name}"}).json()
        motion_refs[slot_name] = f"motion-{slot_name}@{kept_motion['sha']}"

    # 3. Export Pack (merged_glb + clip_folder_pack + manifest.json)
    spec_payload = json.dumps(
        {
            "clips": [
                {"slot": "idle", "title": "Idle", "asset": motion_refs["idle"]},
                {"slot": "walk", "title": "Walk", "asset": motion_refs["walk"]},
            ]
        },
        ensure_ascii=False,
    ).encode("utf-8")
    spec_res = owner.post(
        f"{base}/assets/upload",
        json={
            "asset": "motion-studio-pack-spec",
            "name": "pack_spec.json",
            "data_base64": base64.b64encode(spec_payload).decode("ascii"),
        },
    )
    assert spec_res.status_code == 201, spec_res.text
    spec_ref = f"motion-studio-pack-spec@{spec_res.json()['sha']}"

    exp_job = owner.post(
        f"{base}/jobs",
        json={
            "operation": "motion-export-pack",
            "inputs": {"character": char_ref, "pack_spec": spec_ref},
            "params": {"provider": "both"},
        },
    )
    assert exp_job.status_code == 202, exp_job.text
    exp_done = _wait_job(owner, base, exp_job.json()["id"])
    assert exp_done["status"] == "preview", exp_done

    merged_raw = _job_output(owner, base, exp_done, "merged_glb").content
    merged_doc = _unpack_glb_json(merged_raw)
    assert len(merged_doc.get("animations") or []) == 2
    assert [a["name"] for a in merged_doc["animations"]] == ["idle", "walk"]

    manifest = _job_output(owner, base, exp_done, "manifest_json").json()
    assert manifest["clip_count"] == 2
    assert [c["slot"] for c in manifest["clips"]] == ["idle", "walk"]

    zip_file = _comp / "jobs" / exp_done["id"] / exp_done["outputs"]["pack_zip"]["file"]
    with zipfile.ZipFile(zip_file, "r") as zf:
        names = set(zf.namelist())
        assert {"character.glb", "clips/idle.glb", "clips/walk.glb", "manifest.json"} <= names


def _gated_take(owner: TestClient, base: str, operation: str, inputs: Dict[str, str], params: Dict[str, Any],
                timeout_s: float = 60.0) -> Tuple[str, Dict[str, Any]]:
    """Start one operation with the owner's gate, wait for its take to stand at the gate and approve it."""
    res = owner.post(f"{base}/gated-runs", json={"operation": operation, "inputs": inputs, "params": params})
    assert res.status_code == 202, res.text
    run = res.json()["id"]
    deadline = time.time() + timeout_s
    while True:
        state = owner.get(f"{base}/pipeline-runs/{run}").json()
        take = state["steps"][0]["takes"][-1]
        if take["status"] not in ("queued", "running"):
            break
        assert time.time() < deadline, f"{operation}: дубль не дошёл до ворот"
        time.sleep(0.2)
    assert take["status"] == "review", take
    done = owner.post(f"{base}/pipeline-runs/{run}/takes/take/{take['n']}/verdict", json={"verdict": "approved"})
    assert done.status_code == 200, done.text
    approved = done.json()["steps"][0]["takes"][-1]
    assert approved["status"] == "approved" and approved["kept"], approved
    return run, approved


def test_character_animation_goes_through_a_gate_at_every_stage(motion_studio_env):
    """The workplace «Анимация персонажа»: rig, motion and pack are each a take the owner approves;
    an approved take is the next stage's input (V-89)."""
    _state, _app, owner, projects = motion_studio_env
    base, _prod, _comp = projects["alpha"]
    assert owner.get("/api/workbench/tools").status_code == 200
    hero = owner.post(f"{base}/assets", json={"asset": "hero-src", "source": "product", "path": "hero_rigged.glb"}).json()
    idle = owner.post(f"{base}/assets", json={"asset": "idle-src", "source": "product", "path": "idle_clip.glb"}).json()

    _run, rig = _gated_take(owner, base, "motion-rig-character", {"mesh": f"hero-src@{hero['sha']}"},
                            {"provider": "passthrough_rig"})
    character = rig["kept"]["rigged_glb"]
    _run, motion = _gated_take(owner, base, "motion-generate-clip", {"clip": f"idle-src@{idle['sha']}"},
                               {"provider": "clip_import", "slot": "idle", "fps": 30})

    spec = json.dumps({"clips": [{"slot": "idle", "title": "Idle", "asset": motion["kept"]["motion_glb"]}]}).encode("utf-8")
    spec_res = owner.post(f"{base}/assets/upload", json={"asset": "pack-spec", "name": "pack-spec.json",
                                                         "data_base64": base64.b64encode(spec).decode("ascii")})
    assert spec_res.status_code == 201, spec_res.text
    _run, pack = _gated_take(owner, base, "motion-export-pack",
                             {"character": character, "pack_spec": f"pack-spec@{spec_res.json()['sha']}"},
                             {"provider": "merged_glb", "pack_name": "hero"})
    merged = owner.get(f"{base}/file", params={"root": "companion", "path": f"jobs/{pack['job']}/{pack['outputs']['merged_glb']['file']}"})
    assert [a["name"] for a in _unpack_glb_json(merged.content)["animations"]] == ["idle"]


def test_motion_studio_negative_and_security(motion_studio_env):
    _state, _app, owner, projects = motion_studio_env
    base, _prod, _comp = projects["alpha"]

    assert owner.get("/api/workbench/tools").status_code == 200
    hero_src = owner.post(f"{base}/assets", json={"asset": "hero-src", "source": "product", "path": "hero_rigged.glb"}).json()
    char_ref = f"hero-src@{hero_src['sha']}"

    # Traversal in pack_spec must fail inside worker validation.
    bad_spec = json.dumps({"clips": [{"slot": "idle", "asset": f"../evil@{'0' * 64}"}]}).encode("utf-8")
    spec_res = owner.post(
        f"{base}/assets/upload",
        json={"asset": "bad-pack-spec", "name": "pack_spec.json", "data_base64": base64.b64encode(bad_spec).decode("ascii")},
    ).json()
    exp_bad = owner.post(
        f"{base}/jobs",
        json={"operation": "motion-export-pack", "inputs": {"character": char_ref, "pack_spec": f"bad-pack-spec@{spec_res['sha']}"}, "params": {"provider": "both"}},
    )
    assert exp_bad.status_code == 202
    exp_done = _wait_job(owner, base, exp_bad.json()["id"])
    assert exp_done["status"] == "failed"

    # A video engine without a video input must fail cleanly.
    sam_bad = owner.post(
        f"{base}/jobs",
        json={"operation": "video-to-motion", "inputs": {}, "params": {"engine": "sam3d-comfy"}},
    )
    # The slot needs a video: the job is refused before it starts, not failed later.
    assert sam_bad.status_code == 422 and "video" in sam_bad.text, sam_bad.text


def test_motion_studio_mcp_visibility(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    prod = tmp_path / "prod"
    comp = tmp_path / "comp"
    prod.mkdir()
    adopt_project(prod, comp, db_path=state / "bb.db")

    jobs.load_operations(state)
    try:
        full_server = mcp_server.build_server(comp, "tester", discovery_only=False)
        disc_server = mcp_server.build_server(comp, "tester", discovery_only=True)

        disc_tools = {t.name for t in asyncio.run(disc_server.list_tools())}
        assert disc_tools == {
            "agent_entry",
            "search_capabilities",
            "describe_capability",
            "import_asset",
            "start_job",
            "job_status",
            "cancel_job",
            "list_assets",
            "skill_catalog",
            "read_skill",
        }

        res = asyncio.run(full_server.call_tool("list_operations", {}))
        blocks = res.content if hasattr(res, "content") else res
        ops_text = "\n".join(getattr(b, "text", str(b)) for b in blocks)
        for op_id in (
            "motion-rig-character",
            "motion-generate-clip",
            "motion-export-pack",
        ):
            assert op_id in ops_text, f"{op_id} missing from MCP list_operations"
    finally:
        _cleanup_motion_ops()


def _write_synthetic_ue5_library_glb(target: Path) -> None:
    """Create a multi-clip UE5/UAL2-named GLB with a repeating sub-cycle and a broken frame tail."""
    bones: List[Tuple[str, int, List[float]]] = [
        ("pelvis", -1, [0.0, 0.98, 0.0]),
        ("spine_01", 0, [0.0, 0.12, 0.0]),
        ("spine_02", 1, [0.0, 0.14, 0.0]),
        ("spine_03", 2, [0.0, 0.14, 0.0]),
        ("neck_01", 3, [0.0, 0.18, 0.0]),
        ("Head", 4, [0.0, 0.11, 0.0]),
        ("clavicle_l", 3, [0.06, 0.14, 0.0]),
        ("upperarm_l", 6, [0.14, 0.0, 0.0]),
        ("lowerarm_l", 7, [0.26, 0.0, 0.0]),
        ("hand_l", 8, [0.24, 0.0, 0.0]),
        ("clavicle_r", 3, [-0.06, 0.14, 0.0]),
        ("upperarm_r", 10, [-0.14, 0.0, 0.0]),
        ("lowerarm_r", 11, [-0.26, 0.0, 0.0]),
        ("hand_r", 12, [-0.24, 0.0, 0.0]),
        ("thigh_l", 0, [0.10, -0.08, 0.0]),
        ("calf_l", 14, [0.0, -0.42, 0.0]),
        ("foot_l", 15, [0.0, -0.40, 0.0]),
        ("ball_l", 16, [0.0, -0.05, 0.12]),
        ("thigh_r", 0, [-0.10, -0.08, 0.0]),
        ("calf_r", 18, [0.0, -0.42, 0.0]),
        ("foot_r", 19, [0.0, -0.40, 0.0]),
        ("ball_r", 20, [0.0, -0.05, 0.12]),
    ]
    fps = 30
    binary = bytearray()
    views: List[Dict[str, Any]] = []
    accessors: List[Dict[str, Any]] = []
    animations: List[Dict[str, Any]] = []

    def add_clip(name: str, frames: int, *, break_ends: bool) -> None:
        times = [f / float(fps) for f in range(frames)]
        v_t = _append_view(binary, views, b"".join(struct.pack("<f", t) for t in times))
        acc_t = len(accessors)
        accessors.append({"bufferView": v_t, "componentType": 5126, "count": frames, "type": "SCALAR", "min": [times[0]], "max": [times[-1]]})

        roots = []
        for f in range(frames):
            y = 0.98 + 0.02 * math.sin(2.0 * math.pi * f / 30.0)
            if break_ends and (f < 8 or f > frames - 8):
                y += 0.22
            roots.append((0.0, y, 0.0))
        v_r = _append_view(binary, views, b"".join(struct.pack("<3f", *r) for r in roots))
        acc_root = len(accessors)
        accessors.append({"bufferView": v_r, "componentType": 5126, "count": frames, "type": "VEC3"})

        samplers: List[Dict[str, Any]] = [{"input": acc_t, "output": acc_root, "interpolation": "LINEAR"}]
        channels: List[Dict[str, Any]] = [{"sampler": 0, "target": {"node": 0, "path": "translation"}}]
        for j, (bname, _p, _off) in enumerate(bones):
            rots: List[Tuple[float, float, float, float]] = []
            for f in range(frames):
                ang = 0.0
                if bname in ("upperarm_l", "upperarm_r", "thigh_l", "thigh_r", "calf_l", "calf_r"):
                    ang = 0.25 * math.sin(2.0 * math.pi * f / 30.0)
                if break_ends and bname in ("upperarm_l", "thigh_r"):
                    if f < 8:
                        ang += 0.8
                    elif f > frames - 8:
                        ang -= 0.75
                rots.append((math.sin(0.5 * ang), 0.0, 0.0, math.cos(0.5 * ang)))
            v_q = _append_view(binary, views, b"".join(struct.pack("<4f", *q) for q in rots))
            acc_q = len(accessors)
            accessors.append({"bufferView": v_q, "componentType": 5126, "count": frames, "type": "VEC4"})
            samplers.append({"input": acc_t, "output": acc_q, "interpolation": "LINEAR"})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": j, "path": "rotation"}})

        animations.append({"name": name, "samplers": samplers, "channels": channels})

    add_clip("UE_Idle_Loop", 31, break_ends=False)
    add_clip("BrokenEnd_Walk", 90, break_ends=True)

    nodes: List[Dict[str, Any]] = []
    for j, (bname, parent, off) in enumerate(bones):
        node: Dict[str, Any] = {"name": bname, "translation": off}
        kids = [c for c, (_bn, p, _o) in enumerate(bones) if p == j]
        if kids:
            node["children"] = kids
        nodes.append(node)

    doc: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "BuildBible UE5 MultiClip Fixture"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "bufferViews": views,
        "accessors": accessors,
        "animations": animations,
    }
    target.write_bytes(_pack_glb(doc, binary))


def test_motion_studio_action_routes_and_mobile_guard(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    _write_synthetic_ue5_library_glb(lib_dir / "pack.glb")
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))

    db_path = state / "mobile.db"
    local = create_app(db_path=db_path, mobile_origin=ORIGIN)
    mobile = create_app(db_path=db_path, mobile_origin=ORIGIN, mobile_only=True)
    owner = owner_client(local)
    phone = TestClient(mobile, base_url=ORIGIN)

    headers = {"X-BuildBible-Owner-Token": local.state.session_mgr.owner_token}
    pairing = owner.post("/api/mobile-device/pairings", json={"label": "Phone"}, headers=headers).json()
    code = urlsplit(pairing["url"]).fragment
    assert phone.post("/pair", json={"code": code}, headers={"Origin": ORIGIN}).status_code == 204
    verif = phone.get("/pair/status").json()["verification"]
    devices = owner.get("/api/mobile-device/status", headers=headers).json()["devices"]
    dev = next(d for d in devices if d["verification"] == verif)
    assert owner.post(f"/api/mobile-device/{dev['id']}/approve", headers=headers).status_code == 204

    try:
        assert owner.get("/api/workbench/tools").status_code == 200
        assert owner.put("/api/workbench/runtimes/clip-library", json={"values": {"dir": str(lib_dir)}}).status_code == 200

        clips_res = owner.post(
            "/api/workbench/tools/motion-studio/action",
            json={"action": "library_clips", "payload": {"file": "pack.glb"}},
        )
        assert clips_res.status_code == 200, clips_res.text
        assert clips_res.json()["clips"] == ["UE_Idle_Loop", "BrokenEnd_Walk"]

        bad_path = owner.post(
            "/api/workbench/tools/motion-studio/action",
            json={"action": "library_clips", "payload": {"file": "../evil.glb"}},
        )
        assert bad_path.status_code == 422

        bad_act = owner.post(
            "/api/workbench/tools/motion-studio/action",
            json={"action": "bogus", "payload": {}},
        )
        assert bad_act.status_code == 422

        mob_act = phone.post(
            "/api/workbench/tools/motion-studio/action",
            json={"action": "library_clips", "payload": {"file": "pack.glb"}},
            headers={"Origin": ORIGIN},
        )
        assert mob_act.status_code == 403
    finally:
        _cleanup_motion_ops()


def test_motion_studio_library_and_auto_loop(motion_studio_env, tmp_path):
    _state, _app, owner, projects = motion_studio_env
    base, _prod, _comp = projects["alpha"]

    lib_dir = tmp_path / "ue5_lib"
    lib_dir.mkdir()
    _write_synthetic_ue5_library_glb(lib_dir / "pack.glb")

    assert owner.get("/api/workbench/tools").status_code == 200
    assert owner.put("/api/workbench/runtimes/clip-library", json={"values": {"dir": str(lib_dir)}}).status_code == 200

    status = owner.get("/api/workbench/tools/motion-studio/status").json()
    assert status["clip_library"]["ready"] is True
    assert status["clip_library"]["files"][0]["file"] == "pack.glb"
    assert status["clip_library"]["files"][0]["clip_count"] == 2

    # Extract BrokenEnd_Walk + trim into a seamless cycle.
    gen_job = owner.post(
        f"{base}/jobs",
        json={
            "operation": "motion-generate-clip",
            "inputs": {},
            "params": {
                "provider": "clip_library",
                "library_file": "pack.glb",
                "library_clip": "BrokenEnd_Walk",
                "slot": "walk",
                "fps": 30,
                "auto_loop": True,
                "loop_min_s": 0.8,
                "loop_max_s": 2.0,
            },
        },
    )
    assert gen_job.status_code == 202, gen_job.text
    gen_done = _wait_job(owner, base, gen_job.json()["id"])
    assert gen_done["status"] == "preview", gen_done

    checks_json = _job_output(owner, base, gen_done, "checks_json").json()
    loop_trim = checks_json["loop_trim"]
    assert loop_trim["applied"] is True
    assert loop_trim["seam_after_m"] < 0.05
    assert loop_trim["seam_after_m"] <= loop_trim["seam_before_m"]

    # The GEM-X engine without a video is refused.
    gx_job = owner.post(
        f"{base}/jobs",
        json={"operation": "video-to-motion", "inputs": {}, "params": {"engine": "gemx"}},
    )
    assert gx_job.status_code == 422 and "video" in gx_job.text, gx_job.text


def _engine(body: Dict[str, Any], **over: Any):
    from buildbible.onboarding import engines
    data = {"id": "fake-capture", "title": "Тестовый захват", "slot": "video-to-motion",
            "executor": "motion-command", "runtime": "fake-capture", "body": body, **over}
    return engines.parse_engine(data, source="fake-capture.json")


def test_engine_settings_are_checked_from_the_engine_file(tmp_path):
    from buildbible.onboarding import engines
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    tool = tmp_path / "tool.exe"
    tool.write_text("x", encoding="utf-8")
    eng = _engine({"required": ["exe", "repo"], "files": ["exe"], "dirs": ["repo"], "paths": ["model"],
                   "contains": {"repo": ["scripts/predict.py"]}, "defaults": {"model": str(tmp_path)}})
    assert engines.check_settings(eng, {}) == "не заданы exe, repo (buildbible runtime set fake-capture …)"
    assert engines.check_settings(eng, {"exe": str(repo), "repo": str(repo)}).startswith("нет файла exe")
    assert engines.check_settings(eng, {"exe": str(tool), "repo": str(tool)}).startswith("нет папки repo")
    assert engines.check_settings(eng, {"exe": str(tool), "repo": str(repo)}).startswith("в repo нет scripts/predict.py")
    (repo / "scripts" / "predict.py").write_text("", encoding="utf-8")
    # A setting filled in on this computer wins over the file's default; an empty one does not.
    assert engines.check_settings(eng, {"exe": str(tool), "repo": str(repo), "model": ""}) is None
    assert engines.check_settings(eng, {"exe": str(tool), "repo": str(repo),
                                        "model": str(tmp_path / "gone")}).startswith("не найден model")


def test_capture_command_line_comes_from_the_template(tmp_path):
    from buildbible.extensions.motion_studio import engine_exec
    eng = _engine({"argv": ["{{runtime.script}}", "--video", "{{video}}", "--out", "{{out}}/motion.glb"],
                   "optional_args": [["--prompt", "{{prompt}}"], ["--start", "{{clip_start_s}}"]]},
                  settings=[{"key": "script", "label": "Скрипт"}])
    out, video = tmp_path / "out", tmp_path / "in.mp4"
    (argv,) = engine_exec.command_lines(eng, {"script": "C:/capture/run.py"}, {"video": video},
                                        {"prompt": "", "clip_start_s": 1.5}, out, ["py", "-3"])
    # A .py program runs under the worker Python; an optional group drops out while its value is empty.
    assert argv == ["py", "-3", "C:/capture/run.py", "--video", str(video), "--out", f"{out}/motion.glb",
                    "--start", "1.5"]
    broken = _engine({"argv": ["{{runtime.exe}}", "{{nowhere}}"]})
    with pytest.raises(ValueError, match="неизвестное место"):
        engine_exec.command_lines(broken, {"exe": "x"}, {}, {}, out, [])
    assert engine_exec._template_problem(_engine({})) == "в файле движка нет шаблона argv"
    assert "result" in engine_exec._template_problem(_engine({"argv": ["x"], "result": "../motion.glb"}))
    # A misspelt place is named by the readiness check, before anything runs; the form shows only used fields.
    from buildbible.onboarding import engines
    engines.register_pack(REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "pack")
    assert engine_exec._template_problem(eng) is None
    assert engine_exec._template_problem(_engine({"argv": ["x", "{{vidoe}}"]})) == \
        "в шаблоне неизвестные места: {{vidoe}}"
    assert engine_exec.uses(eng) == ["clip_start_s", "prompt"]
    assert engine_exec.uses(engines.ENGINES["gemx"]) == ["camera_mode", "clip_start_s", "seconds"]
    assert engine_exec.uses(engines.ENGINES["rgbmocap"]) == ["camera_mode", "clip_start_s", "seconds"]
    # A slot id that starts with "-" must not read as an option of the finishing step.
    assert "--slot=-odd" in engine_exec._finish_args(out, out / "m.glb", {"slot": "-odd"}, eng)


def test_kimodo_finds_its_tokenizer_next_to_a_model(tmp_path):
    from buildbible.extensions.motion_studio import engine_exec
    text = tmp_path / "enc" / "text.gguf"
    motion = tmp_path / "motion"
    text.parent.mkdir()
    motion.mkdir()
    assert engine_exec.kimodo_tokenizer({"text": str(text), "motion": str(motion)}) is None
    (motion / "tokenizer.gguf").write_bytes(b"t")
    assert engine_exec.kimodo_tokenizer({"text": str(text), "motion": str(motion)}) == motion / "tokenizer.gguf"
    (text.parent / "tokenizer.gguf").write_bytes(b"t")
    assert engine_exec.kimodo_tokenizer({"text": str(text), "motion": str(motion)}) == text.parent / "tokenizer.gguf"


def test_rgb_mocap_is_called_in_two_steps_with_its_own_words(tmp_path):
    """The program first reconstructs the motion into its project, then exports the skeleton; the fragment is given
    by its end, and the slot's camera choice is said in the program's words."""
    from buildbible.extensions.motion_studio import engine_exec
    from buildbible.onboarding import engines
    engines.register_pack(REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "pack")
    eng, out = engines.ENGINES["rgbmocap"], tmp_path / "out"
    assert engine_exec._template_problem(eng) is None
    params = {"clip_start_s": 1.5, "seconds": 4.0, "camera_mode": "background"}
    first, second = engine_exec.command_lines(eng, {"dir": "X:/cap"}, {"video": tmp_path / "in.mp4"}, params, out, ["py"])
    work = f"{out / '_work'}/take"
    assert first[0] == second[0] == "X:/cap/runtime/python.exe" and first[7:9] == ["reconstruct", str(tmp_path / "in.mp4")]
    said = dict(zip(first[9::2], first[10::2]))
    assert said["--model"] == "exmr" and said["--project"] == work and said["--camera"] == "moving"
    assert said["--start"] == "1.5" and first[-2:] == ["--end", "5.5"]
    assert second[7:9] == ["export", work] and f"{out}/capture.fbx" in second
    params["camera_mode"] = "static"
    assert "static" in engine_exec.command_lines(eng, {"dir": "X:/cap"}, {"video": tmp_path / "v"}, params, out, [])[0]


def test_a_foreign_clip_format_goes_through_blender_and_says_so(tmp_path):
    from buildbible.extensions.motion_studio import clip_convert
    clip = tmp_path / "take.glb"
    clip.write_bytes(b"glb bytes")
    assert clip_convert.as_glb(clip, tmp_path / "motion.glb", None).read_bytes() == b"glb bytes"
    for name in ("suit.bvh", "capture.FBX"):
        with pytest.raises(ValueError, match="переводит Blender"):
            clip_convert.as_glb(tmp_path / name, tmp_path / "motion.glb", None)
    with pytest.raises(ValueError, match="понимаю .glb, .fbx, .bvh"):
        clip_convert.as_glb(tmp_path / "take.gltf", tmp_path / "motion.glb", None)


CAPTURE_SCRIPT = """
import argparse, shutil
ap = argparse.ArgumentParser()
ap.add_argument("--video"); ap.add_argument("--clip"); ap.add_argument("--out")
a = ap.parse_args()
assert open(a.video, "rb").read() == b"fake video"
shutil.copyfile(a.clip, a.out)
"""


def test_a_capture_program_described_by_one_file_makes_a_checked_clip(motion_studio_env, tmp_path):
    """A new video → motion program is one engine file: the slot runs it by its template and finishes the clip
    like any other engine (motion checks and a contact sheet)."""
    from buildbible.onboarding import engines
    _state, _app, owner, projects = motion_studio_env
    base, prod, _comp = projects["alpha"]
    assert owner.get("/api/workbench/tools").status_code == 200
    script = tmp_path / "capture.py"
    script.write_text(CAPTURE_SCRIPT, encoding="utf-8")
    (prod / "take.mp4").write_bytes(b"fake video")
    pack = tmp_path / "pack"
    (pack / "engines").mkdir(parents=True)
    (pack / "engines" / "fake-capture.json").write_text(json.dumps({
        "id": "fake-capture", "title": "Тестовый захват", "slot": "video-to-motion", "executor": "motion-command",
        "body": {"defaults": {"script": str(script), "clip": str(prod / "walk_clip.glb")},
                 "required": ["script"], "files": ["script", "clip"],
                 "argv": ["{{runtime.script}}", "--video", "{{video}}", "--clip", "{{runtime.clip}}",
                          "--out", "{{out}}/capture.glb"],
                 "result": "capture.glb", "timeout": 120}}), encoding="utf-8")
    try:
        assert engines.register_pack(pack) == {"slots": [], "engines": ["fake-capture"]}
        status = owner.get("/api/workbench/tools/motion-studio/status").json()
        way = next(p for p in status["stages"]["motion"] if p["id"] == "engine:fake-capture")
        assert way["ready"] is True and way["kind"] == "video" and way["operation"] == "video-to-motion"
        video = owner.post(f"{base}/assets", json={"asset": "take", "source": "product", "path": "take.mp4"}).json()
        job = owner.post(f"{base}/jobs", json={
            "operation": "video-to-motion", "inputs": {"video": f"take@{video['sha']}"},
            "params": {"engine": "fake-capture", "slot": "walk", "auto_loop": False}})
        assert job.status_code == 202, job.text
        done = _wait_job(owner, base, job.json()["id"], timeout_s=120)
        assert done["status"] == "preview", done
        assert _job_output(owner, base, done, "sheet_png").content.startswith(b"\x89PNG\r\n\x1a\n")
        checks = _job_output(owner, base, done, "checks_json").json()
        assert checks["frames"] >= 2 and checks["engine"] == "fake-capture"
        assert _unpack_glb_json(_job_output(owner, base, done, "motion_glb").content)["animations"]
    finally:
        engines.ENGINES.pop("fake-capture", None)
        engines.register_pack(REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "pack")


TWO_STEP_SCRIPT = """
import json, pathlib, shutil, sys
step, project, *rest = sys.argv[1:]
project = pathlib.Path(project)
if step == "reconstruct":
    if rest[1] == "static":
        print(json.dumps({"ok": False, "error": "No person was found in the video"})); sys.exit(1)
    project.mkdir(parents=True); shutil.copyfile(rest[0], project / "take.glb")
else:
    shutil.copyfile(project / "take.glb", rest[0])
"""


def test_a_capture_program_of_two_steps_keeps_its_project_only_while_it_works(motion_studio_env, tmp_path):
    from buildbible.onboarding import engines
    _state, _app, owner, projects = motion_studio_env
    base, prod, _comp = projects["alpha"]
    assert owner.get("/api/workbench/tools").status_code == 200
    script = tmp_path / "two.py"
    script.write_text(TWO_STEP_SCRIPT, encoding="utf-8")
    (prod / "take.mp4").write_bytes(b"fake video")
    pack = tmp_path / "pack"
    (pack / "engines").mkdir(parents=True)
    (pack / "engines" / "fake-two.json").write_text(json.dumps({
        "id": "fake-two", "title": "Захват в два шага", "slot": "video-to-motion", "executor": "motion-command",
        "body": {"defaults": {"script": str(script), "clip": str(prod / "walk_clip.glb")},
                 "steps": [{"title": "захват", "argv": ["{{runtime.script}}", "reconstruct", "{{work}}/take",
                                                        "{{runtime.clip}}", "{{camera_mode}}"]},
                           {"title": "выгрузка", "argv": ["{{runtime.script}}", "export", "{{work}}/take",
                                                          "{{out}}/capture.glb"]}],
                 "result": "capture.glb", "timeout": 120}}), encoding="utf-8")
    try:
        engines.register_pack(pack)
        video = owner.post(f"{base}/assets", json={"asset": "take", "source": "product", "path": "take.mp4"}).json()

        def run(camera):
            job = owner.post(f"{base}/jobs", json={
                "operation": "video-to-motion", "inputs": {"video": f"take@{video['sha']}"},
                "params": {"engine": "fake-two", "slot": "walk", "camera_mode": camera}})
            assert job.status_code == 202, job.text
            return _wait_job(owner, base, job.json()["id"], timeout_s=120)

        done = run("background")
        assert done["status"] == "preview", done
        clip = _job_output(owner, base, done, "motion_glb").content
        assert _unpack_glb_json(clip)["animations"]
        # Neither the program's project nor a second copy of the clip stays in the take.
        assert not [p for p in _comp.rglob("*") if p.name in ("_work", "capture.glb")]
        # A refusal is told in the program's own words.
        lost = run("static")
        assert lost["status"] == "failed" and "No person was found in the video" in json.dumps(lost, ensure_ascii=False)
    finally:
        engines.ENGINES.pop("fake-two", None)
        engines.register_pack(REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "pack")


def test_motion_studio_gemx_math_unit():
    script = """
import numpy as np
from buildbible.extensions.motion_studio.gemx_adapter import SOMA30_IN_SOMA78_INDICES, world_transforms78_to_soma30
from buildbible.extensions.motion_studio.skeleton import load_skeleton

skel = load_skeleton("soma30")
rng = np.random.default_rng(7)
rest = np.broadcast_to(np.eye(4), (78, 4, 4)).copy()
# Apply non-identity rest bone orientation on parent (Chest=4) and LeftArm (idx 13 in SOMA78).
c, s = np.cos(0.61), np.sin(0.61)
rz = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
rest[4, :3, :3] = rz
c2, s2 = np.cos(-0.42), np.sin(-0.42)
ry = np.array([[c2, 0.0, s2], [0.0, 1.0, 0.0], [-s2, 0.0, c2]])
rest[13, :3, :3] = ry

tw = np.broadcast_to(rest, (3, 78, 4, 4)).copy()
# Frame 1: apply exact 45 deg rotation around X axis as world delta on LeftArm (SOMA78=13, SOMA30=11).
ang = np.deg2rad(45.0)
rx45 = np.array([[1.0, 0.0, 0.0], [0.0, np.cos(ang), -np.sin(ang)], [0.0, np.sin(ang), np.cos(ang)]])
tw[1, 13, :3, :3] = rx45 @ rest[13, :3, :3]
tw[1, 1, :3, 3] = [0.1, 0.99, -0.2]

# Frame 2: apply rigid 30 deg Y rotation to both LeftShoulder (SOMA78=12) and LeftArm (SOMA78=13); child local delta must be identity.
ang30 = np.deg2rad(30.0)
ry30 = np.array([[np.cos(ang30), 0.0, np.sin(ang30)], [0.0, 1.0, 0.0], [-np.sin(ang30), 0.0, np.cos(ang30)]])
tw[2, 12, :3, :3] = ry30 @ rest[12, :3, :3]
tw[2, 13, :3, :3] = ry30 @ rest[13, :3, :3]

roots, quats = world_transforms78_to_soma30(tw, rest, skel.parents)
# Frame 0 must produce identity (0, 0, 0, 1) on every joint.
ident_err = np.max(np.abs(np.abs(quats[0]) - np.array([0.0, 0.0, 0.0, 1.0])))
assert ident_err < 1e-6, f"rest identity error {ident_err}"

# Frame 1 LeftArm (index 11 in SOMA30) must match half-angle 22.5 deg around X axis in xyzw.
expected = np.array([np.sin(0.5 * ang), 0.0, 0.0, np.cos(0.5 * ang)])
got = quats[1, 11]
if np.dot(got, expected) < 0:
    got = -got
q_err = np.max(np.abs(got - expected))
assert q_err < 1e-5, f"LeftArm quaternion mismatch: got={got}, expected={expected}, err={q_err}"
assert np.allclose(roots[1], [0.1, 0.99, -0.2], atol=1e-5)

# Frame 2 LeftArm (index 11 in SOMA30) underwent rigid parent+child rotation -> local delta identity.
child_ident_err = np.max(np.abs(np.abs(quats[2, 11]) - np.array([0.0, 0.0, 0.0, 1.0])))
assert child_ident_err < 1e-6, f"rigid parent+child delta error {child_ident_err}"
print("GEMX_MATH_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src")),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"GEM-X math unit test failed:\n{proc.stdout}\n{proc.stderr}")
    assert "GEMX_MATH_OK" in proc.stdout


@pytest.mark.requires_local_data
def test_motion_studio_local_pc_engines(tmp_path, monkeypatch):
    """Real engines of the owner's machine. Where they live comes from the environment
    (BUILDBIBLE_LOCAL_STATE_DIR — the Studio state folder with ``workbench/backends.json``,
    BUILDBIBLE_UAL2_GLB — the UAL2_Standard.glb archive file), never written here."""
    local_state = os.environ.get("BUILDBIBLE_LOCAL_STATE_DIR", "")
    ual2_path = os.environ.get("BUILDBIBLE_UAL2_GLB", "")
    backends_src = Path(local_state) / "workbench" / "backends.json" if local_state else None
    ual2_file = Path(ual2_path) if ual2_path else None
    if backends_src is None or ual2_file is None or not backends_src.is_file() or not ual2_file.is_file():
        pytest.skip("Local machine motion runtimes or UAL2 archive are absent "
                    "(set BUILDBIBLE_LOCAL_STATE_DIR and BUILDBIBLE_UAL2_GLB)")

    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    shutil.copy2(backends_src, state / "workbench" / "backends.json")
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))

    app = create_app(state / "bb.db")
    owner = owner_client(app)
    prod = tmp_path / "prod"
    comp = tmp_path / "comp"
    prod.mkdir()
    _write_synthetic_rigged_glb(prod / "hero_rigged.glb")
    conn = owner.post("/api/connected", json={"product": str(prod), "companion": str(comp)}).json()
    base = f"/api/connected/{conn['project_id']}"

    try:
        assert owner.get("/api/workbench/tools").status_code == 200
        status = owner.get("/api/workbench/tools/motion-studio/status").json()
        assert status["translator"]["ready"] is True, status["translator"]
        assert status["clip_library"]["ready"] is True, status["clip_library"]
        ual2_entry = next((f for f in status["clip_library"]["files"] if f["file"] == "UAL2_Standard.glb"), None)
        assert ual2_entry is not None and ual2_entry["clip_count"] >= 40

        motion_map = {p["id"]: p for p in status["stages"]["motion"]}
        assert motion_map["engine:gemx"]["status"] == "ready", motion_map["engine:gemx"]

        tr = owner.post(
            "/api/workbench/tools/motion-studio/action",
            json={"action": "translate", "payload": {"text": "Человек спокойно идёт вперёд"}},
        )
        assert tr.status_code == 200, tr.text
        en = tr.json()["translated"]
        assert en and en.isascii()

        gen = owner.post(
            f"{base}/jobs",
            json={
                "operation": "motion-generate-clip",
                "inputs": {},
                "params": {"provider": "clip_library", "library_file": "UAL2_Standard.glb", "library_clip": "Idle_FoldArms_Loop", "slot": "idle"},
            },
        )
        gen_done = _wait_job(owner, base, gen.json()["id"])
        assert gen_done["status"] == "preview", gen_done
    finally:
        _cleanup_motion_ops()


def test_a_loop_begins_at_the_origin_and_keeps_its_way_forward(tmp_path):
    script = """
from pathlib import Path
import numpy as np
from buildbible.extensions.motion_studio import glb_utils, loop_utils, skeleton

tmp = Path(r"{tmp_dir}")
clip_glb = tmp / "soma_idle.glb"

skel = skeleton.load_skeleton("soma30")
frames = 60
roots = np.zeros((frames, 3), dtype=np.float32)
roots[:, 2] = np.linspace(0.0, 3.0, frames, dtype=np.float32)
rots = np.broadcast_to([0.0, 0.0, 0.0, 1.0], (frames, len(skel.names), 4)).copy().astype(np.float32)
glb_utils.write_skeleton_glb(clip_glb, roots, rots, skel, fps=30, clip_name="WalkFwd")

loop_glb = tmp / "looped.glb"
res = loop_utils.trim_and_blend_loop_glb(clip_glb, loop_glb, fps=30, min_s=0.8, max_s=1.2)
assert res["applied"] is True, res
ldoc, lbin = glb_utils.split_glb(loop_glb.read_bytes())
t_ch = next(c for c in ldoc["animations"][0]["channels"] if c["target"]["path"] == "translation")
r_vals = glb_utils.read_accessor(ldoc, lbin, ldoc["animations"][0]["samplers"][t_ch["sampler"]]["output"])
assert abs(float(r_vals[0, 0])) < 1e-4 and abs(float(r_vals[0, 2])) < 1e-4, r_vals[0]
assert float(r_vals[-1, 2]) > 0.5, f"expected forward loop displacement preserved, got {{r_vals[-1]}}"
print("RECENTER_OK")
""".format(tmp_dir=str(tmp_path).replace("\\", "\\\\"))
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src")),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "RECENTER_OK" in proc.stdout


def test_a_video_with_two_views_is_captured_by_the_program_of_motion_studio_itself(tmp_path):
    """The program lies beside Motion Studio and runs in its own Python; what it remembers of a character goes to the
    cache of this computer, and nothing is remembered of a take that names nobody."""
    from buildbible.extensions.motion_studio import engine_exec
    from buildbible.onboarding import engines
    engines.register_pack(REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "pack")
    eng, out = engines.ENGINES["two-view"], tmp_path / "out"
    assert engine_exec._template_problem(eng) is None
    assert engine_exec.uses(eng) == ["clip_start_s", "seconds", "who"]
    have = {"python": "X:/py/python.exe", "pose": "X:/m/pose.onnx", "face": "X:/m/face.task"}
    params = {"clip_start_s": 0.0, "seconds": 6.5, "who": "game cook", "slot": ""}
    (argv,) = engine_exec.command_lines(eng, have, {"video": tmp_path / "in.mp4"}, params, out, ["py"], tmp_path / "state")
    program = Path(argv[argv.index("-B") + 1])
    assert argv[0] == "X:/py/python.exe" and program.name == "film_capture.py" and program.is_file()
    said = dict(zip(argv[argv.index("--pose")::2], argv[argv.index("--pose") + 1::2]))
    assert said["--who"] == "game cook" and Path(said["--memory"]) == tmp_path / "state" / "cache" / "motion-studio"
    assert said["--seconds"] == "6.5" and said["--face"] == "X:/m/face.task" and "--det" not in said
    (nobody,) = engine_exec.command_lines(eng, have, {"video": tmp_path / "v"}, {**params, "who": ""}, out, [], tmp_path)
    assert "--memory" not in nobody


def test_flowhmr_uses_soma_x_without_extra_hamer_refinement(tmp_path):
    from buildbible.extensions.motion_studio import engine_exec
    from buildbible.onboarding import engines
    engines.register_pack(REPO_ROOT / "src" / "buildbible" / "extensions" / "motion_studio" / "pack")
    eng = engines.ENGINES["rgbmocap-flow"]
    assert engine_exec._template_problem(eng) is None and eng.runtime == engines.ENGINES["rgbmocap"].runtime
    take, export = engine_exec.command_lines(eng, {"dir": "X:/cap"}, {"video": tmp_path / "v"},
                                             {"clip_start_s": 0.0, "seconds": 4.0, "camera_mode": "static"}, tmp_path, [])
    for argv in (take, export):  # the licence of what comes out hangs on these
        assert argv[argv.index("--model") + 1] == "flowhmr" and argv[argv.index("--body-model") + 1] == "soma_x"
    assert "--no-hamer" in take


def test_a_program_that_tells_how_far_it_is_moves_the_bar_of_its_step(monkeypatch):
    from buildbible.extensions.motion_studio import engine_exec
    seen = []
    monkeypatch.setattr(engine_exec.jobs, "report_progress", lambda f, t: seen.append((round(f, 3), t)))
    hear = engine_exec._heard("Захват", 0.45, 0.35)
    for line in ("loading", '{"progress": 0.5, "say": "Смотрю на лицо"}', '{"progress": 7}', '{"progress": null}', '{"progress": true}'):
        hear(line)
    assert seen == [(0.625, "Захват: Смотрю на лицо"), (0.8, "Захват: идёт")]
