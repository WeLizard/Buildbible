"""Relocation keeps one owner contract and gives an existing agent a fresh read-only path."""
import asyncio
import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import changes as ch
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client
from test_mcp_server import _session_run, _text


@pytest.fixture
def world(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "profile")
    product, companion = tmp_path / "original", tmp_path / "companion"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Example task.**\n", encoding="utf-8")
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    db = state / "buildbible.db"
    adopt_project(product, companion, project_id="sample", db_path=db)
    app = create_app(db)
    moved = tmp_path / "moved"
    return app, owner_client(app), product, moved, companion


@pytest.mark.parametrize("confirmation", ["true", "false", 1, 0])
def test_relink_requires_a_boolean_confirmation(world, confirmation):
    _, client, product, moved, companion = world
    product.rename(moved)
    response = client.post("/api/connected/sample/relink",
                           json={"folder": str(moved), "confirm_no_git": confirmation})
    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], list), "Invalid types are rejected before the operation"
    assert ch.source_path(companion, "product") == product
    assert ch.read_events(companion) == []


def test_relink_owner_gate_and_explicit_confirmation(world):
    app, client, product, moved, companion = world
    product.rename(moved)
    body = {"folder": str(moved), "confirm_no_git": True}
    assert TestClient(app).post("/api/connected/sample/relink", json=body).status_code in (401, 403)
    assert client.post("/api/connected/sample/relink", json={**body, "by": "owner"}).status_code == 422
    assert client.post("/api/connected/missing/relink", json=body).status_code == 404
    result = client.post("/api/connected/sample/relink", json=body)
    assert result.status_code == 200, result.text
    assert Path(result.json()["new"]) == moved
    assert ch.source_path(companion, "product") == moved
    assert ch.read_events(companion)[-1]["by"] == "owner"


def test_http_reports_concurrent_metadata_edit_as_conflict(world, monkeypatch):
    _, client, product, moved, companion = world
    product.rename(moved)
    meta = companion / ".buildbible/project.json"
    storage = importlib.import_module("buildbible.storage.project_store")
    actual_write = storage.atomic_write_file_cas

    def concurrent_write(path, content, *args, **kwargs):
        if Path(path) == meta:
            data = json.loads(meta.read_bytes())
            data["metadata"]["concurrent_note"] = "Preserve this edit"
            actual_write(meta, json.dumps(data))
        return actual_write(path, content, *args, **kwargs)

    monkeypatch.setattr(storage, "atomic_write_file_cas", concurrent_write)
    response = client.post("/api/connected/sample/relink",
                           json={"folder": str(moved), "confirm_no_git": True})
    assert response.status_code == 409, response.text
    assert response.json()["detail"]
    assert json.loads(meta.read_bytes())["metadata"]["concurrent_note"] == "Preserve this edit"
    assert ch.source_path(companion, "product") == product
    assert ch.read_events(companion) == []


def test_live_mcp_reads_new_path_without_restart_or_owner_authority(world):
    _, client, product, moved, companion = world

    async def steps(session):
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert "project_path" in tools
        assert not tools.keys() & {"relink", "relink_project", "set_depot", "adopt_project"}
        schema = getattr(tools["project_path"], "input_schema", getattr(tools["project_path"], "inputSchema", {}))
        assert not schema.get("properties")
        meta = companion / ".buildbible/project.json"
        before = meta.read_bytes()
        response = json.loads(_text(await session.call_tool("project_path", {})))
        assert Path(response["product"]) == product and Path(response["companion"]) == companion
        assert meta.read_bytes() == before and ch.read_events(companion) == []
        product.rename(moved)
        result = client.post("/api/connected/sample/relink",
                             json={"folder": str(moved), "confirm_no_git": True})
        assert result.status_code == 200, result.text
        after, events_after = meta.read_bytes(), ch.read_events(companion)
        response = json.loads(_text(await session.call_tool("project_path", {})))
        assert Path(response["product"]) == moved
        assert meta.read_bytes() == after and ch.read_events(companion) == events_after
        changes = _text(await session.call_tool("pending_changes", {}))
        assert "product_moved" in changes or "проект переехал" in changes
        assert str(moved).replace("\\", "/") in changes.replace("\\", "/")

    asyncio.run(_session_run(companion, steps))
