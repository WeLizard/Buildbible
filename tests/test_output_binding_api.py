"""Public HTTP inputs keep movement binding in the existing authenticated work paths."""

from __future__ import annotations

from buildbible.server.app import create_app
from conftest import owner_client


def _studio(tmp_path):
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Клип.**\n", encoding="utf-8")
    app = create_app(tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "companion")}).json()
    return app, owner, f"/api/connected/{made['project_id']}"


def test_http_binding_is_forwarded_to_existing_owner_paths_and_remains_owner_only(tmp_path, monkeypatch):
    from buildbible.onboarding import jobs, pipelines

    app, owner, base = _studio(tmp_path)
    binding = {"code": "MV-1", "stage": 1, "role": "attempt", "output": "clip", "note": "run", "title": "Walk"}
    calls = []

    def start_job_legacy(companion, by, operation, inputs, params, *, key, task, background, state_dir, version, origin):
        calls.append(("job", by, operation, None))
        return {"id": "j-000000000000000000000000", "status": "queued"}

    def keep_output_legacy(companion, by, job, output, asset, *, task):
        calls.append(("keep", by, output, None))
        return {"asset": asset, "sha": "a" * 64, "file": "clip.mp4"}

    def import_asset_legacy(companion, by, asset, source, path, *, task, reuse):
        calls.append(("import", by, path, None))
        return {"asset": asset, "sha": "b" * 64, "file": path}

    def start_run_legacy(companion, by, pipeline, inputs, params, *, state_dir):
        calls.append(("pipeline", by, pipeline, None))
        return {"id": "p-000000000000000000000000", "status": "running"}

    def keep_output_bound(companion, by, job, output, asset, *, task, binding):
        calls.append(("keep", by, output, binding))
        return {"asset": asset, "sha": "a" * 64, "file": "clip.mp4"}

    def import_asset_bound(companion, by, asset, source, path, *, task, reuse, binding):
        calls.append(("import", by, path, binding))
        return {"asset": asset, "sha": "b" * 64, "file": path}

    def start_job_bound(companion, by, operation, inputs, params, *, key, task, background, state_dir, version, origin, binding):
        calls.append(("job", by, operation, binding))
        return {"id": "j-000000000000000000000000", "status": "queued"}

    def start_run_bound(companion, by, pipeline, inputs, params, *, state_dir, binding):
        calls.append(("pipeline", by, pipeline, binding))
        return {"id": "p-000000000000000000000000", "status": "running"}

    def verdict_legacy(companion, run, step, n, value, comment="", *, again, edits, state_dir,
                       review_revision, review_target):
        calls.append(("verdict", value, step, None))
        return {"id": run, "status": "running"}

    def verdict_bound(companion, run, step, n, value, comment="", *, again, edits, state_dir,
                      review_revision, review_target, binding):
        calls.append(("verdict", value, step, binding))
        return {"id": run, "status": "running"}

    monkeypatch.setattr(jobs, "load_operations", lambda *_: None)
    monkeypatch.setattr(jobs, "start_job", start_job_legacy)
    monkeypatch.setattr(jobs, "keep_output", keep_output_legacy)
    monkeypatch.setattr(jobs, "import_asset", import_asset_legacy)
    monkeypatch.setattr(pipelines, "start_run", start_run_legacy)
    monkeypatch.setattr(pipelines, "verdict", verdict_legacy)

    # Legacy calls do not receive a new keyword, so existing adapters and mocks remain valid.
    assert owner.post(f"{base}/jobs", json={"operation": "local.test"}).status_code == 202
    assert owner.post(f"{base}/jobs/j-000000000000000000000000/keep",
                      json={"output": "clip", "asset": "kept"}).status_code == 201
    assert owner.post(f"{base}/assets", json={"asset": "source", "path": "clip.mp4"}).status_code == 201
    assert owner.post(f"{base}/pipelines/pipe/runs", json={"params": {}}).status_code == 202
    verdict_url = f"{base}/pipeline-runs/p-000000000000000000000000/takes/capture/1/verdict"
    assert owner.post(verdict_url, json={"verdict": "approved"}).status_code == 200

    monkeypatch.setattr(jobs, "start_job", start_job_bound)
    monkeypatch.setattr(jobs, "keep_output", keep_output_bound)
    monkeypatch.setattr(jobs, "import_asset", import_asset_bound)
    monkeypatch.setattr(pipelines, "start_run", start_run_bound)
    monkeypatch.setattr(pipelines, "verdict", verdict_bound)

    assert owner.post(f"{base}/jobs", json={"operation": "local.test", "binding": binding}).status_code == 202
    assert owner.post(f"{base}/jobs/j-000000000000000000000000/keep",
                      json={"output": "clip", "asset": "kept-2", "binding": binding}).status_code == 201
    assert owner.post(f"{base}/assets", json={"asset": "source-2", "path": "clip.mp4", "binding": binding}).status_code == 201
    pipeline_binding = {**binding, "step": "capture"}
    assert owner.post(f"{base}/pipelines/pipe/runs",
                      json={"params": {}, "binding": pipeline_binding}).status_code == 202
    assert owner.post(verdict_url, json={"verdict": "approved", "binding": pipeline_binding}).status_code == 200

    assert [call[0] for call in calls] == ["job", "keep", "import", "pipeline", "verdict"] * 2
    assert [c[3] for c in calls[:5]] == [None] * 5
    assert [c[3] for c in calls[5:]] == [binding] * 3 + [pipeline_binding] * 2

    from fastapi.testclient import TestClient
    anonymous = TestClient(app)
    assert anonymous.post(f"{base}/jobs", json={"operation": "local.test", "binding": binding}).status_code == 401


def test_single_project_mcp_exposes_binding_on_asset_job_keep_and_pipeline_tools(tmp_path):
    import asyncio

    from buildbible.onboarding.mcp_server import build_server

    product = tmp_path / "agent-product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Клип.**\n", encoding="utf-8")
    companion = tmp_path / "agent-companion"
    from buildbible.onboarding.adopt import adopt_project
    adopt_project(product, companion, project_id="agent-project", name="Agent project")
    server = build_server(companion, "tester")
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}

    for name in ("import_asset", "start_job", "keep_output", "start_pipeline"):
        assert "binding" in tools[name].model_dump(by_alias=True)["inputSchema"]["properties"]
