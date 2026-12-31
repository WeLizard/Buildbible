import pytest
import tempfile
from pathlib import Path
from starlette.testclient import TestClient
from conftest import owner_client

from buildbible.server.app import create_app
from buildbible.services.mesh_inspector import create_test_glb_bytes, parse_glb_mesh_stats
from buildbible.storage.safe_io import calc_file_sha256


@pytest.fixture
def package_a_client():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        db_path = tmp_path / "test_package_a.db"
        app = create_app(db_path=db_path)
        client = owner_client(app)
        yield client, tmp_path, app


def test_bb01_pipeline_graph_and_mesh_validation(package_a_client):
    """BB-01: Verifies graph validation, cycle detection, real GLB parsing, and isolated note binding."""
    client, tmp_path, _ = package_a_client

    proj_dir = tmp_path / "bb01_project"
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "docs").mkdir(parents=True, exist_ok=True)
    (proj_dir / "docs" / "GDD.md").write_text("# Game Design Document\nValid content", encoding="utf-8")

    # Write a valid test GLB with 10 triangles
    valid_glb_bytes = create_test_glb_bytes(10)
    models_dir = proj_dir / "assets" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    glb_path = models_dir / "character.glb"
    glb_path.write_bytes(valid_glb_bytes)

    # Verify mesh inspector stats
    stats = parse_glb_mesh_stats(valid_glb_bytes)
    assert stats["triangles"] == 10
    assert stats["vertices"] == 30

    # Create project
    resp = client.post("/api/projects", json={
        "id": "bb01_proj",
        "name": "Pipeline Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })
    assert resp.status_code == 201

    # Create tasks: task1 (unrelated) and task2 (target)
    client.post("/api/projects/bb01_proj/tasks", json={
        "title": "Task 1: Unrelated task",
        "priority": "normal"
    })
    resp_t2 = client.post("/api/projects/bb01_proj/tasks", json={
        "title": "Task 2: 3D Model Review",
        "priority": "high"
    })
    target_task_id = resp_t2.json()["id"]

    # 1. Pipeline execution with cycle should fail validation
    cycle_graph = {
        "nodes": [
            {"id": "n1", "type": "doc_check", "data": {"doc_path": "docs/GDD.md"}},
            {"id": "n2", "type": "doc_check", "data": {"doc_path": "docs/GDD.md"}},
        ],
        "wires": [
            {"source": "n1", "target": "n2"},
            {"source": "n2", "target": "n1"},
        ]
    }
    resp_cycle = client.post("/api/projects/bb01_proj/pipelines/execute", json={
        "graph": cycle_graph,
        "target_task_id": target_task_id
    })
    assert resp_cycle.status_code == 400
    assert resp_cycle.json().get("detail") is not None

    # 2. Pipeline execution with valid graph and polygon check passes
    valid_graph = {
        "nodes": [
            {
                "id": "node_doc",
                "type": "doc_check",
                "data": {"doc_path": "docs/GDD.md"}
            },
            {
                "id": "node_mesh",
                "type": "mesh_check",
                "data": {
                    "model_path": "assets/models/character.glb",
                    "max_triangles": 1000
                }
            }
        ],
        "wires": [
            {"source": "node_doc", "target": "node_mesh"}
        ]
    }
    resp_exec = client.post("/api/projects/bb01_proj/pipelines/execute", json={
        "graph": valid_graph,
        "target_task_id": target_task_id
    })
    assert resp_exec.status_code == 200
    res_data = resp_exec.json()
    assert res_data["passed"] is True
    assert res_data["evidence"]["mesh_stats"]["triangles"] == 10

    # 3. Check notes: task2 received note, task1 did NOT receive note
    tasks = client.get("/api/projects/bb01_proj/tasks").json()
    t1 = next(t for t in tasks if t["title"].startswith("Task 1"))
    t2 = next(t for t in tasks if t["id"] == target_task_id)

    assert "верификация конвейера" not in (t1.get("acceptance_criteria") or "")
    assert "верификация конвейера" in t2.get("acceptance_criteria", "")
    assert "10 tris" in t2.get("acceptance_criteria", "")

    # 4. Pipeline with corrupt GLB fails mesh check gracefully
    corrupt_glb_path = models_dir / "corrupt.glb"
    corrupt_glb_path.write_bytes(b"NOT_A_GLB_HEADER_DATA")

    corrupt_graph = {
        "nodes": [
            {
                "id": "node_mesh_corrupt",
                "type": "mesh_check",
                "data": {"model_path": "assets/models/corrupt.glb", "max_triangles": 100}
            }
        ],
        "wires": []
    }
    resp_corrupt = client.post("/api/projects/bb01_proj/pipelines/execute", json={
        "graph": corrupt_graph,
        "target_task_id": target_task_id
    })
    assert resp_corrupt.status_code == 200
    assert resp_corrupt.json()["passed"] is False
    assert any("сбой валидации GLB" in log or "Неверный GLB" in log for log in resp_corrupt.json()["logs"])


def test_bb02_owner_authorization_and_session(package_a_client):
    """BB-02 (WeLizard/BuildBible#2): the owner role comes only from a verified session.

    Replaces the earlier test, which asserted that /api/session hands the owner
    token to any loopback client and thereby locked the defect in place.
    """
    client, tmp_path, app = package_a_client

    proj_dir = tmp_path / "bb02_project"
    proj_dir.mkdir(parents=True, exist_ok=True)
    assert client.post("/api/projects", json={
        "id": "bb02_proj",
        "name": "Auth Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    }).status_code == 201
    task_id = client.post("/api/projects/bb02_proj/tasks", json={
        "title": "Important review task",
        "priority": "high"
    }).json()["id"]

    anonymous = TestClient(app)

    # A loopback client without credentials is not the owner and gets no token.
    session_res = anonymous.get("/api/session").json()
    assert session_res["is_owner"] is False
    assert "owner_token" not in session_res

    # Claiming the owner role in the payload does not help.
    resp_anon = anonymous.patch(
        f"/api/projects/bb02_proj/tasks/{task_id}/status",
        json={"status": "done", "actor_role": "owner"}
    )
    assert resp_anon.status_code == 401

    resp_fake = anonymous.patch(
        f"/api/projects/bb02_proj/tasks/{task_id}/status",
        headers={"X-BuildBible-Owner-Token": "invalid_fake_token"},
        json={"status": "done", "actor_role": "owner"}
    )
    assert resp_fake.status_code == 401

    # The verified owner session can complete the task.
    resp_auth = client.patch(
        f"/api/projects/bb02_proj/tasks/{task_id}/status",
        json={"status": "done", "actor_role": "owner"}
    )
    assert resp_auth.status_code == 200
    assert resp_auth.json()["status"] == "done"


def test_bb03_tool_execution_authentication(package_a_client, monkeypatch):
    """BB-03: tool execution needs the owner session and an explicit opt-in."""
    client, tmp_path, app = package_a_client
    anonymous = TestClient(app)

    resp_no_auth = anonymous.post("/api/tools/python/execute", json={"args": ["-c", "print(1)"]})
    assert resp_no_auth.status_code == 401

    resp_wrong = anonymous.post(
        "/api/tools/python/execute",
        headers={"X-BuildBible-Owner-Token": "wrong_token"},
        json={"args": ["-c", "print(1)"]}
    )
    assert resp_wrong.status_code == 401

    # Even the owner cannot run arbitrary arguments until execution is enabled explicitly.
    monkeypatch.delenv("BUILDBIBLE_ENABLE_TOOL_EXECUTE", raising=False)
    resp_disabled = client.post("/api/tools/python/execute", json={"args": ["-c", "print(1)"]})
    assert resp_disabled.status_code == 403
    assert "disabled" in resp_disabled.json()["detail"]

    monkeypatch.setenv("BUILDBIBLE_ENABLE_TOOL_EXECUTE", "1")
    resp_nonexistent = client.post("/api/tools/nonexistent_tool_xyz/execute", json={"args": []})
    assert resp_nonexistent.status_code == 404


def test_bb06_cas_concurrency_file_editing(package_a_client):
    """BB-06: Verifies optimistic locking with SHA-256 CAS prevents lost updates."""
    client, tmp_path, _ = package_a_client

    proj_dir = tmp_path / "bb06_project"
    proj_dir.mkdir(parents=True, exist_ok=True)
    doc_path = proj_dir / "Design.md"
    doc_path.write_text("Version 1 Initial Text\n", encoding="utf-8")

    client.post("/api/projects", json={
        "id": "bb06_proj",
        "name": "CAS Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Read file content and hash
    read_resp = client.get("/api/projects/bb06_proj/files/content?path=Design.md").json()
    sha_v1 = read_resp["sha256"]
    assert sha_v1 == calc_file_sha256(doc_path)

    # Successful update with correct expected_sha256
    update_v2 = client.put("/api/projects/bb06_proj/files/content", json={
        "path": "Design.md",
        "content": "Version 2 Updated Text\n",
        "expected_sha256": sha_v1
    })
    assert update_v2.status_code == 200
    sha_v2 = update_v2.json()["sha256"]
    assert sha_v2 != sha_v1

    # Concurrent stale update with sha_v1 should fail with 409 Conflict
    stale_update = client.put("/api/projects/bb06_proj/files/content", json={
        "path": "Design.md",
        "content": "Version 3 Conflict Overwrite\n",
        "expected_sha256": sha_v1
    })
    assert stale_update.status_code == 409
    conflict_detail = stale_update.json()["detail"]
    assert conflict_detail["error"] == "ConflictError"
    assert conflict_detail["current_sha256"] == sha_v2
    assert conflict_detail["expected_sha256"] == sha_v1

    # Verify disk content was NOT overwritten
    assert doc_path.read_text(encoding="utf-8") == "Version 2 Updated Text\n"


def test_bb08_path_traversal_and_id_sanitization(package_a_client):
    """BB-08: Verifies path containment and ID sanitization across endpoints."""
    client, tmp_path, _ = package_a_client

    proj_dir = tmp_path / "bb08_project"
    proj_dir.mkdir(parents=True, exist_ok=True)

    client.post("/api/projects", json={
        "id": "bb08_proj",
        "name": "Traversal Test Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Path traversal via files/content
    assert client.get("/api/projects/bb08_proj/files/content?path=../../etc/passwd").status_code == 400
    assert client.get("/api/projects/bb08_proj/files/content?path=..\\windows\\system32").status_code == 400

    # Path traversal via project ID
    assert client.get("/api/projects/..evil_project/files").status_code == 400

    # Malicious object ID
    resp_evil_obj = client.post("/api/projects/bb08_proj/objects", json={
        "object_id": "../evil_obj_id",
        "name": "Evil",
        "kind": "asset_3d"
    })
    assert resp_evil_obj.status_code == 400

    # Malicious question ID in Bible service
    resp_evil_q = client.post("/api/projects/bb08_proj/questions", json={
        "id": "../evil_question_id",
        "title": "What is life?",
        "source_path": "../../boot.ini",
    })
    assert resp_evil_q.status_code == 400


def test_bb14_task_note_contract_and_file_metadata(package_a_client):
    """BB-14: Verifies task note contract flexibility and genuine file metadata (SHA, EOL, BOM)."""
    client, tmp_path, _ = package_a_client

    proj_dir = tmp_path / "bb14_project"
    proj_dir.mkdir(parents=True, exist_ok=True)

    # Create file with CRLF line endings
    crlf_file = proj_dir / "crlf_sample.txt"
    crlf_file.write_bytes(b"Hello\r\nWorld\r\n")

    # Create file with UTF-8 BOM
    bom_file = proj_dir / "bom_sample.txt"
    bom_file.write_bytes(b"\xef\xbb\xbfWith BOM\n")

    client.post("/api/projects", json={
        "id": "bb14_proj",
        "name": "Metadata Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Check CRLF metadata
    meta_crlf = client.get("/api/projects/bb14_proj/files/content?path=crlf_sample.txt").json()
    assert meta_crlf["eol"] == "CRLF"
    assert meta_crlf["bom"] is False
    assert len(meta_crlf["sha256"]) == 64
    assert meta_crlf["bytes"] == len(b"Hello\r\nWorld\r\n")

    # Check BOM metadata
    meta_bom = client.get("/api/projects/bb14_proj/files/content?path=bom_sample.txt").json()
    assert meta_bom["bom"] is True
    assert meta_bom["eol"] == "LF"

    # Create task
    t_resp = client.post("/api/projects/bb14_proj/tasks", json={
        "title": "BB-14 Note Test",
        "priority": "normal"
    })
    task_id = t_resp.json()["id"]

    # 1. Note payload using backend contract {note, actor_id}
    res1 = client.post(f"/api/projects/bb14_proj/tasks/{task_id}/notes", json={
        "note": "Standard backend contract note",
        "actor_id": "qa_specialist"
    })
    assert res1.status_code in (200, 201)

    # 2. Note payload using legacy/frontend contract {text, author}
    res2 = client.post(f"/api/projects/bb14_proj/tasks/{task_id}/notes", json={
        "text": "Frontend contract note",
        "author": "ui_developer"
    })
    assert res2.status_code in (200, 201)

    all_tasks = client.get("/api/projects/bb14_proj/tasks").json()
    task_data = next(t for t in all_tasks if t["id"] == task_id)
    crit = task_data.get("acceptance_criteria", "")
    assert "Standard backend contract note" in crit
    assert "@qa_specialist" in crit
    assert "Frontend contract note" in crit
    assert "@ui_developer" in crit
