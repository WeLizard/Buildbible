import pytest
from fastapi.testclient import TestClient
from conftest import owner_client
from buildbible.server.app import create_app


@pytest.fixture
def api_client(tmp_path):
    db_path = tmp_path / "api_test.sqlite"
    app = create_app(db_path)
    client = owner_client(app)
    return client, tmp_path


def test_api_project_lifecycle_and_hub_compatibility(api_client):
    client, tmp_path = api_client

    proj_dir = tmp_path / "neutral_app"
    # 1. Create project
    resp = client.post("/api/projects", json={
        "id": "neutral-api-proj",
        "name": "Neutral API Project",
        "root_path": str(proj_dir),
        "kind": "code",
        "description": "Tested via API",
        "kits": ["code_app"]
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"] == "neutral-api-proj"
    assert "code_app" in data["kits"]

    # 2. Add task
    resp_task = client.post("/api/projects/neutral-api-proj/tasks", json={
        "title": "API Smoke Task",
        "acceptance_criteria": "Verify via test client"
    })
    assert resp_task.status_code == 201

    # 3. Hub compatibility check: GET /api/hub/projects
    resp_hub_projects = client.get("/api/hub/projects")
    assert resp_hub_projects.status_code == 200
    hub_proj_data = resp_hub_projects.json()
    assert hub_proj_data["total"] >= 1
    found = any(p["id"] == "neutral-api-proj" for p in hub_proj_data["projects"])
    assert found

    # 4. Hub compatibility check: GET /api/hub/projects/:id/tasks
    resp_hub_tasks = client.get("/api/hub/projects/neutral-api-proj/tasks")
    assert resp_hub_tasks.status_code == 200
    hub_tasks_data = resp_hub_tasks.json()
    assert any(t["title"] == "API Smoke Task" for t in hub_tasks_data["tasks"])


def test_api_canonical_documents_and_file_editing(api_client):
    client, tmp_path = api_client
    proj_dir = tmp_path / "doc_test_proj"
    
    # 1. Create project
    client.post("/api/projects", json={
        "id": "doc-proj",
        "name": "Doc Test Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Create dummy files: canonical vs external
    (proj_dir / "docs").mkdir(parents=True, exist_ok=True)
    (proj_dir / "docs" / "workflow.md").write_text("# Workflow", encoding="utf-8")
    (proj_dir / "external" / "vendor").mkdir(parents=True, exist_ok=True)
    (proj_dir / "external" / "vendor" / "lib.md").write_text("# Vendor Lib", encoding="utf-8")

    # 2. GET documents (canonical mode)
    resp_docs = client.get("/api/projects/doc-proj/documents?mode=canonical")
    assert resp_docs.status_code == 200
    docs = resp_docs.json()
    doc_paths = [d["path"] for d in docs]
    assert "README.md" in doc_paths
    assert "docs/workflow.md" in doc_paths
    assert "external/vendor/lib.md" not in doc_paths  # Excluded from canonical!

    # 3. PUT file content (edit markdown in browser)
    new_content = "# Updated Readme\nLive edit from browser studio"
    resp_save = client.put("/api/projects/doc-proj/files/content", json={
        "path": "README.md",
        "content": new_content
    })
    assert resp_save.status_code == 200

    # 4. GET file content to verify
    resp_read = client.get("/api/projects/doc-proj/files/content?path=README.md")
    assert resp_read.status_code == 200
    assert resp_read.json()["content"] == new_content

    # 5. Verify document_edited event was emitted
    resp_events = client.get("/api/projects/doc-proj/events")
    assert resp_events.status_code == 200
    events = resp_events.json()
    assert any(e["event_type"] == "document_edited" for e in events)


def test_api_project_graph_mermaid(api_client):
    client, tmp_path = api_client
    proj_dir = tmp_path / "graph_proj"

    client.post("/api/projects", json={
        "id": "graph-proj",
        "name": "Graph Visualization Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d", "code_app"]
    })

    client.post("/api/projects/graph-proj/tasks", json={
        "title": "Build 3D Rig Pipeline",
        "acceptance_criteria": "Export glTF"
    })

    resp = client.get("/api/projects/graph-proj/graph")
    assert resp.status_code == 200
    data = resp.json()
    assert data["project_id"] == "graph-proj"
    mermaid = data["mermaid"]
    assert "graph TD" in mermaid
    assert "Graph Visualization Project" in mermaid
    assert "Комплект: game_3d" in mermaid
    assert "Build 3D Rig Pipeline" in mermaid


def test_api_3d_assets_and_raw_files(api_client):
    client, tmp_path = api_client
    proj_dir = tmp_path / "model_3d_proj"

    client.post("/api/projects", json={
        "id": "model-3d-proj",
        "name": "3D Assets Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Create dummy 3d asset
    models_dir = proj_dir / "assets" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    glb_file = models_dir / "hero.glb"
    glb_content = b"glTF_BINARY_TEST_DATA_HEADER"
    glb_file.write_bytes(glb_content)

    # 1. Test listing 3D assets
    resp_assets = client.get("/api/projects/model-3d-proj/assets/3d")
    assert resp_assets.status_code == 200
    assets = resp_assets.json()
    assert len(assets) == 1
    assert assets[0]["name"] == "hero.glb"
    assert assets[0]["ext"] == ".glb"

    # 2. Test fetching raw binary file
    resp_raw = client.get(f"/api/projects/model-3d-proj/files/raw?path={assets[0]['path']}")
    assert resp_raw.status_code == 200
    assert resp_raw.content == glb_content


def test_api_tool_discovery_and_pipeline_execution(api_client):
    client, tmp_path = api_client
    proj_dir = tmp_path / "pipeline_proj"

    # 1. Create project with task
    client.post("/api/projects", json={
        "id": "pipe-proj",
        "name": "Dataflow Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })
    client.post("/api/projects/pipe-proj/tasks", json={
        "title": "Character Pipeline Task",
        "acceptance_criteria": "Verify assets and specs"
    })

    from buildbible.services.mesh_inspector import create_test_glb_bytes

    # Create real valid 3d asset with 42 triangles
    (proj_dir / "character.glb").write_bytes(create_test_glb_bytes(num_triangles=42))

    # 2. Test Tool Discovery GET /api/tools
    resp_tools = client.get("/api/tools")
    assert resp_tools.status_code == 200
    tools = resp_tools.json()
    assert isinstance(tools, list)
    tool_ids = [t["tool_id"] for t in tools]
    assert "python" in tool_ids
    assert "git" in tool_ids

    # 3. Test Tool Redetection POST /api/tools/detect
    resp_detect = client.post("/api/tools/detect")
    assert resp_detect.status_code == 200
    assert len(resp_detect.json()) == len(tools)

    # 4. Test Tool Execution POST /api/tools/python/execute
    # Arbitrary tool execution is opt-in since package 0B (WeLizard/BuildBible#2).
    import os
    os.environ["BUILDBIBLE_ENABLE_TOOL_EXECUTE"] = "1"
    try:
        resp_exec = client.post("/api/tools/python/execute", json={
            "args": ["-c", "print('BuildBible Tooling OK')"]
        })
    finally:
        os.environ.pop("BUILDBIBLE_ENABLE_TOOL_EXECUTE", None)
    assert resp_exec.status_code == 200
    exec_data = resp_exec.json()
    assert exec_data["is_success"] is True
    assert "BuildBible Tooling OK" in exec_data["stdout"]

    # 5. Test Dataflow Pipeline Execution POST /api/projects/:id/pipeline/execute
    resp_pipe = client.post("/api/projects/pipe-proj/pipeline/execute", json={
        "nodes": [{"id": "node_1", "type": "validator"}],
        "wires": []
    })
    assert resp_pipe.status_code == 200
    pipe_data = resp_pipe.json()
    assert pipe_data["status"] == "success"
    assert any("Инициализация выполнения" in line for line in pipe_data["logs"])
    assert any("Источник 3D" in line for line in pipe_data["logs"])
    assert pipe_data["evidence"]["assets_checked"] >= 1



