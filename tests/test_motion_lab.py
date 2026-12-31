"""Exercise the local motion API with real temporary project files and no tool processes."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from buildbible.extensions.motion_studio import ardy_local, gnm_prediction, motion_lab
from buildbible.extensions.workbench import motion_capture_log
from buildbible.onboarding import jobs, viewer_files
from buildbible.server.app import create_app
from conftest import owner_client


ROUTE = "/api/workbench/tools/motion-studio/action"
POSE = "docs/media/poses/20261226-114800/pose_hero.json"


def no_process(*args, **kwargs):
    pytest.fail("A rejected operation reached the external process launcher")


@pytest.fixture(autouse=True)
def block_process(monkeypatch):
    # The common runner of external programs, looked up at every start, and not the global subprocess module:
    # this leaves unrelated setup such as a temporary Git repository alone.
    launcher = SimpleNamespace(run=no_process)
    monkeypatch.setattr(jobs, "run_program", lambda *args, **kwargs: launcher.run(*args, **kwargs))
    return launcher


@pytest.fixture
def kit(tmp_path, monkeypatch):
    home = tmp_path / "engine"
    product = tmp_path / "product"
    companion = tmp_path / "companion"
    for folder in (home, product, companion):
        folder.mkdir()
    cfg = {key: str(home / f"{key}.fixture") for key in ("queue", "transition", "blender", "scan")}
    cfg.update(rigs={"hero": str(home / "model.fbx")}, floor=.125)
    for path in (*[cfg[key] for key in ("queue", "transition", "blender", "scan")], cfg["rigs"]["hero"]):
        Path(path).touch()
    (home / "studio.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("BUILDBIBLE_MOTION_HOME", str(home))
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    pose = product / POSE
    pose.parent.mkdir(parents=True)
    data = {"unity": True, "schema": "unity-poses/2", "actor": "hero", "fps": 24, "frames": {
        str(i): {"Head": [0, 0, 0, 0, 0, 0, 1]} for i in range(3)}}
    pose.write_text(json.dumps(data), encoding="utf-8")
    return SimpleNamespace(home=home, product=product, companion=companion, pose=pose, cfg=cfg)


@pytest.fixture
def api(kit, tmp_path):
    app = create_app(db_path=tmp_path / "buildbible.db")
    client = owner_client(app)
    made = client.post("/api/connected", json={"product": str(kit.product), "companion": str(kit.companion)})
    assert made.status_code in (200, 201), made.text
    project = made.json()["project_id"]

    def ask(**fields):
        payload = {"project": project, "kind": "transition", "path": POSE, "actor": "hero",
                   "channel": {"kind": "joint-angle", "name": "Head"}, "fromFrame": 0, "toFrame": 2}
        return client.post(ROUTE, json={"action": "motion_lab", "payload": {**payload, **fields}})

    try:
        yield ask, app
    finally:
        client.close()


def pose_rule(kind="left-hand"):
    return {"type": kind, "frame_indices": [0], "root_positions": [[0, 1, 0]],
            "local_joints_rot": [[[0, 0, 0] for _ in range(30)]]}


def root_rule(*frames):
    return {"type": "root2d", "frame_indices": list(frames), "root_2d": [[.5, 1] for _ in frames]}


def test_ardy_keeps_numeric_constraints_and_normalizes_prompt():
    heading = {**root_rule(2, 8), "global_root_heading": [[1, 0], [0, 1]]}
    request = ardy_local.validated({"prompt": "  Take a step.  ", "frames": 30, "seed": 0,
                                    "constraints": [heading, pose_rule(), pose_rule("right-hand")]})
    assert request == {"prompt": "Take a step.", "frames": 30, "seed": 0,
                       "constraints": [heading, pose_rule(), pose_rule("right-hand")]}
    assert type(request["constraints"][1]["root_positions"][0][1]) is float


@pytest.mark.parametrize("data, message", [
    ({"prompt": " "}, "описание"),
    ({"prompt": "x" * 501}, "500"),
    ({"frames": True}, "30 до 300"),
    ({"frames": 301}, "30 до 300"),
    ({"seed": -1}, "seed"),
    ({"constraints": [root_rule(0)] * 33}, "32 дорожек"),
    ({"constraints": [root_rule(3, 1)]}, "возрастать"),
    ({"constraints": [root_rule(0, 0)]}, "возрастать"),
    ({"constraints": [root_rule(False)]}, "возрастать"),
    ({"constraints": [root_rule(60)]}, "входить в дубль"),
    ({"constraints": [pose_rule(), pose_rule("fullbody")]}, "Два ограничения"),
    ({"constraints": [pose_rule("fullbody"), pose_rule()]}, "Два ограничения"),
    ({"constraints": [{**pose_rule(), "local_joints_rot": [[[0, 0, 0]] * 29]}]}, "число кадров, костей"),
    ({"constraints": [{**root_rule(1), "root_2d": [[float("nan"), 0]]}]}, "конечные координаты"),
    ({"constraints": [{**root_rule(1), "root_2d": [[1001, 0]]}]}, "конечные координаты"),
    ({"constraints": [{**root_rule(1), "global_root_heading": [[0, 1, 2]]}]}, "число кадров, костей"),
    ({"constraints": [{**root_rule(1), "file": "outside.json"}]}, "Неподдерживаемое поле"),
])
def test_ardy_rejects_bad_constraints_and_request_bounds(data, message):
    with pytest.raises(ValueError, match=message):
        ardy_local.validated({"prompt": "Walk", **data})


@pytest.mark.parametrize("path, message", [
    ("/tmp/pose_hero.json", "относительным"),
    ("D:" "/captures/pose_hero.json", "docs/media/poses"),
    (r"\\server\captures\pose_hero.json", "относительным"),
    ("docs/media/poses/../../pose_hero.json", "относительным"),
    ("art/pose_hero.json", "docs/media/poses"),
    ("docs/media/poses/other/pose_hero.json", "yyyyMMdd"),
    ("docs/media/poses/report.json", "pose_*.json"),
    ("docs/media/poses/pose_hero.zip", "pose_*.json"),
    ("docs/media/poses/pose_missing.json", "Файла нет"),
])
def test_api_refuses_paths_before_starting_any_process(api, path, message):
    ask, _ = api
    response = ask(path=path)
    assert response.status_code == 422, response.text
    assert message in response.json()["detail"]


def test_api_refuses_a_link_in_the_pose_folder(api, kit, tmp_path, monkeypatch):
    ask, _ = api
    external = tmp_path / "another-product-pose.json"
    external.write_bytes(kit.pose.read_bytes())
    link = kit.pose.with_name("pose_link.json")
    try:
        link.symlink_to(external)
    except OSError:
        # Windows runners may lack symlink permission. Exercise the check with
        # the same path classified as a reparse point at the filesystem boundary.
        link.write_bytes(external.read_bytes())
        real_linked = viewer_files._linked
        monkeypatch.setattr(viewer_files, "_linked", lambda path: path == link or real_linked(path))
    response = ask(path=link.relative_to(kit.product).as_posix())
    assert response.status_code == 422
    assert "ссылку" in response.json()["detail"]


@pytest.mark.parametrize("fields, message", [
    ({"actor": "shustrik"}, "Персонаж изменился"),
    ({"channel": {"kind": "other", "name": "Head"}}, "Выбери кость"),
    ({"channel": {"kind": "joint-angle", "name": ""}}, "Выбери кость"),
    ({"channel": {"kind": "joint-angle", "name": "a" * 513}}, "Выбери кость"),
    ({"toFrame": 1}, "интервал"),
    ({"toFrame": 301}, "интервал"),
    ({"fromFrame": False}, "интервал"),
    ({"kind": "foot", "floor": 10001}, "Y пола"),
    ({"kind": "unregistered-tool"}, "Неизвестный инструмент"),
])
def test_api_refuses_invalid_replay_and_unknown_kind(api, fields, message):
    ask, _ = api
    response = ask(**fields)
    assert response.status_code == 422, response.text
    assert message in response.json()["detail"]


@pytest.mark.parametrize("marks", [[1], [True], [-1], "2", [.2]])
def test_api_refuses_invalid_or_interior_protected_frames(api, marks):
    ask, _ = api
    response = ask(protectedFrames=marks)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]


def test_api_refuses_legacy_pose_and_oversize_replay(api, kit, monkeypatch):
    ask, _ = api
    kit.pose.write_text('{"unity":true,"actor":"hero"}', encoding="utf-8")
    response = ask()
    assert response.status_code == 422 and "замерами" in response.json()["detail"]
    monkeypatch.setattr(motion_capture_log, "MAX_FILE_BYTES", 8)
    response = ask()
    assert response.status_code == 422 and "меньше 16 МБ" in response.json()["detail"]


def test_unauthenticated_client_cannot_reach_launcher(api):
    _, app = api
    with TestClient(app) as guest:
        response = guest.post(ROUTE, json={"action": "motion_lab", "payload": {"kind": "intent-demo"}})
    assert response.status_code in (401, 403), response.text


@pytest.mark.parametrize("kind", ["transition", "foot"])
def test_api_uses_configured_commands_and_temporary_copy(api, kit, block_process, kind):
    ask, _ = api
    raw = kit.pose.read_bytes()
    work_dirs = []

    def worker(argv, *, cwd, env, timeout):
        work_dirs.append(cwd)
        assert cwd.parent == kit.home / "jobs"
        assert argv[1:4] == ["-I", "-X", "utf8"]
        assert Path(argv[4]) == Path(kit.cfg["queue"])
        assert argv[5:9] == ["run", "--wait", "180", "--"]
        cmd = argv[9:]
        assert env["HF_HUB_OFFLINE"] == env["TRANSFORMERS_OFFLINE"] == "1"
        assert env["TEMP"] == env["TMP"] == str(cwd)
        assert timeout == 600
        assert (cwd / "pose.json").read_bytes() == raw
        assert str(kit.pose) not in [str(item) for item in argv]
        result = cwd / "result"
        result.mkdir()
        if kind == "transition":
            assert cmd[0] == kit.home / "ml-agents/Scripts/python.exe"
            assert cmd[1:6] == ["-I", "-B", "-X", "utf8", kit.cfg["transition"]]
            assert cmd[6:] == ["--single", cwd / "pose.json", "--request", cwd / "request.json", "--out-dir", result]
            request = json.loads((cwd / "request.json").read_bytes())
            assert request == {"actor": "hero", "fromFrame": 0, "toFrame": 2,
                               "channel": {"kind": "joint-angle", "name": "Head"}, "protectedFrames": [0, 2]}
            (result / "transition.json").write_text(json.dumps({"schema": "hero-transition/1",
                                                               "source": {"file": str(cwd / "pose.json")}}))
        else:
            assert cmd[0] == kit.cfg["blender"]
            assert {"--background", "--factory-startup", "--disable-autoexec"} <= set(cmd[1:4])
            assert cmd[-8:] == ["--pose", cwd / "pose.json", "--fbx", kit.cfg["rigs"]["hero"],
                                 "--out", result, "--floor", "0.125"]
            assert all(env["BLENDER_USER_" + key] == str(cwd / key) for key in ("CONFIG", "SCRIPTS", "EXTENSIONS"))
            (result / "unity-contact.json").write_text('{"schema":"hero-foot-contact/1"}')
        return SimpleNamespace(code=0)

    block_process.run = worker
    protection = {"protectedFrames": [0, 2]} if kind == "transition" else {}
    response = ask(kind=kind, executable="wrong.exe", output="outside.json", queue="different-queue.py",
                   channel={"kind": "joint-angle", "name": "Head", "source": "not-a-worker-input.json"}, **protection)
    assert response.status_code == 200, response.text
    if kind == "transition":
        assert response.json()["report"]["source"]["file"] == POSE
    else:
        assert response.json()["report"]["schema"] == "hero-foot-contact/1"
    assert len(work_dirs) == 1 and not work_dirs[0].exists()
    assert kit.pose.read_bytes() == raw


def test_action_has_useful_worker_errors_and_report_limit(api, block_process):
    ask, _ = api

    def worker(argv, *, cwd, **kwargs):
        (cwd / "reason.txt").write_text("Не найдены локальные веса ARDY", encoding="utf-8")
        return SimpleNamespace(code=1)

    block_process.run = worker
    response = ask(kind="ardy", prompt="Walk")
    assert response.status_code == 422 and response.json()["detail"] == "Не найдены локальные веса ARDY"

    def oversized(argv, *, cwd, **kwargs):
        report = cwd / "result/transition.json"
        report.parent.mkdir()
        with report.open("wb") as file:
            file.truncate(8 * 1024 * 1024 + 1)
        return SimpleNamespace(code=0)

    block_process.run = oversized
    response = ask()
    assert response.status_code == 422 and "Нет готового отчёта" in response.json()["detail"]


def test_api_turns_worker_timeout_into_actionable_422(api, block_process):
    ask, _ = api

    def timed_out(argv, *, timeout, **kwargs):
        raise TimeoutError(timeout)

    block_process.run = timed_out
    response = ask()
    assert response.status_code == 422, response.text
    detail = response.json()["detail"].casefold()
    assert "10 минут" in detail and "нагрузку" in detail, detail


def test_api_refuses_an_empty_transition_report(api, block_process):
    ask, _ = api

    def worker(argv, *, cwd, **kwargs):
        report = cwd / "result/transition.json"
        report.parent.mkdir()
        report.write_text("{}", encoding="utf-8")
        return SimpleNamespace(code=0)

    block_process.run = worker
    response = ask()
    assert response.status_code == 422, response.text
    assert "отч" in response.json()["detail"].casefold()


def test_local_input_glb_and_gnm_bounds(kit, monkeypatch):
    monkeypatch.setattr(motion_lab, "LIMIT", 6)
    monkeypatch.setattr(motion_lab, "_gnm_ready", lambda _: True)
    work = kit.home
    data = {"hand": base64.b64encode(b"123456").decode(), "item": base64.b64encode(b"item").decode(),
            "grip": [.25, .5, 1]}
    assert motion_lab._request("handhold", data, work) == {"grip": [.25, .5, 1]}
    assert (work / "hand.glb").read_bytes() == b"123456"
    with pytest.raises(ValueError, match="прочитать GLB"):
        motion_lab._request("handhold", {**data, "hand": "%%%="}, work)
    with pytest.raises(ValueError, match="до 6 МБ"):
        motion_lab._request("handhold", {**data, "hand": base64.b64encode(b"1234567").decode()}, work)
    with pytest.raises(ValueError, match="X, Y, Z"):
        motion_lab._request("handhold", {**data, "grip": [True, 0, 1]}, work)
    with pytest.raises(ValueError, match="900 кадров"):
        motion_lab._request("gnm", {"track": {"frames": [{}] * 901}}, work)


def test_gnm_status_needs_pinned_files_and_installed_runtime(kit, monkeypatch):
    root = kit.home / "gnm"
    runtime = root / "runtime/ai_edge_litert"
    runtime.mkdir(parents=True)
    for name, key, content in (
        ("model.tflite", "MODEL_SHA256", b"fixture model"),
        ("metadata.json", "METADATA_SHA256", b"fixture metadata"),
    ):
        (root / name).write_bytes(content)
        monkeypatch.setattr(gnm_prediction, key, hashlib.sha256(content).hexdigest())
    assert not motion_lab._gnm_ready(root)
    (runtime / "interpreter.py").touch()
    (runtime / "_interpreter_wrapper.pyd").touch()
    assert motion_lab._gnm_ready(root)
    (root / "model.tflite").write_bytes(b"wrong file")
    assert not motion_lab._gnm_ready(root)
