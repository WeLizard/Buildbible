"""Tests for Package 6: Real Projects, Multi-Sources, questions and decisions."""
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from conftest import owner_client

from buildbible.server.app import create_app
from buildbible.core.models import (
    ProjectKind,
    AuthorityLevel,
    QuestionStatus,
    Actor,
    ActorRole
)
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.bible_service import BibleService
from buildbible.services.canon_sync_service import CanonSyncService
from buildbible.services.external_project_adapter import ExternalProjectAdapter


@pytest.fixture
def workspace_env(tmp_path):
    db_file = tmp_path / "test_p6.db"
    db_mgr = DatabaseManager(db_file)
    store = ProjectStore(db_mgr)
    proj_srv = ProjectService(store)
    bible_srv = BibleService(store)
    canon_srv = CanonSyncService(proj_srv, bible_srv)
    ext_adapter = ExternalProjectAdapter()

    # Create test project
    proj_root = tmp_path / "test_project"
    project = proj_srv.create_project(
        project_id="p6_alpha",
        name="Package 6 Alpha",
        root_path=str(proj_root),
        kind=ProjectKind.GAME_DEV,
        description="Test project for real sources and Bible operating model"
    )

    return {
        "tmp_path": tmp_path,
        "db_file": db_file,
        "store": store,
        "proj_service": proj_srv,
        "bible_service": bible_srv,
        "canon_service": canon_srv,
        "external_adapter": ext_adapter,
        "project": project,
        "root": proj_root
    }


def test_multi_source_registration_and_boundaries(workspace_env):
    srv = workspace_env["proj_service"]
    project = workspace_env["project"]
    tmp_path = workspace_env["tmp_path"]

    # 1. Register secondary external source (e.g. private documentation)
    private_doc_dir = tmp_path / "private_knowledge"
    private_doc_dir.mkdir(parents=True, exist_ok=True)
    (private_doc_dir / "SECRET_SPEC.md").write_text("# Secret Spec", encoding="utf-8")

    src = srv.add_source(
        project_id=project.id,
        source_id="private_docs",
        name="Private Docs Root",
        uri_or_path=str(private_doc_dir),
        type="doc_dir",
        authority=AuthorityLevel.CANONICAL,
        is_private=True
    )
    assert src.source_id == "private_docs"
    assert src.is_private is True

    # 2. List sources
    # Private sources are listed only for a verified owner (fail-closed, WeLizard/BuildBible#2).
    from buildbible.core.models import Actor, ActorRole
    assert all(not s.is_private for s in srv.list_sources(project.id))
    sources = srv.list_sources(project.id, actor=Actor(id="owner", role=ActorRole.OWNER))
    assert len(sources) == 2
    assert any(s.source_id == "primary_root" for s in sources)
    assert any(s.source_id == "private_docs" for s in sources)

    # 3. Path resolution within source
    resolved = srv.resolve_source_path(project.id, "private_docs", "SECRET_SPEC.md",
                                       actor=Actor(id="owner", role=ActorRole.OWNER))
    assert Path(resolved).exists()
    assert resolved.endswith("SECRET_SPEC.md")

    # 4. Path traversal boundary protection
    with pytest.raises(PermissionError):
        srv.resolve_source_path(project.id, "private_docs", "../../outside.txt",
                                actor=Actor(id="owner", role=ActorRole.OWNER))


def test_bible_operating_model_questions_and_decisions(workspace_env):
    bible_srv = workspace_env["bible_service"]
    project = workspace_env["project"]

    # 1. Create Question with quotation anchor
    q = bible_srv.create_question(
        project_id=project.id,
        question_id="Q-001",
        title="Clavicle Deformation Model",
        domain="art_3d",
        description="Should we implement a 2-segment clavicle or single bone IK?",
        options=["2-segment clavicle", "Single bone IK"],
        source_path="docs/art/CHARACTER_RIG_PIPELINE.md",
        source_sha="abc12345",
        source_offset=412,
        source_quote="clavicle pivot elevation requirement"
    )
    assert q.id == "Q-001"
    assert q.status == QuestionStatus.OPEN

    # 2. Answer question (Owner action)
    # Verifies rule: answering and application are strictly separate states!
    actor_owner = Actor(id="owner_user", role=ActorRole.OWNER, session_id="test_sess")
    q_answered = bible_srv.answer_question(
        project_id=project.id,
        question_id="Q-001",
        answer="We use 2-segment clavicle with vertical elevation.",
        actor=actor_owner
    )
    assert q_answered.status == QuestionStatus.ANSWERED
    assert q_answered.answer == "We use 2-segment clavicle with vertical elevation."
    assert q_answered.answered_by == "owner_user"
    assert q_answered.applied_at is None

    # Cannot re-apply an un-answered question or invalid state
    # 3. Apply question (Agent action)
    actor_agent = Actor(id="agent_claude", role=ActorRole.AGENT, session_id="test_sess")
    q_applied = bible_srv.apply_question(
        project_id=project.id,
        question_id="Q-001",
        applied_files=["docs/art/CHARACTER_RIG_PIPELINE.md"],
        actor=actor_agent
    )
    assert q_applied.status == QuestionStatus.APPLIED
    assert q_applied.applied_by == "agent_claude"
    assert "docs/art/CHARACTER_RIG_PIPELINE.md" in q_applied.applied_files

    # 4. Create Decision (ADR)
    decision = bible_srv.create_decision(
        project_id=project.id,
        decision_id="ADR-001",
        title="2-Segment Clavicle Standard",
        context="Shoulder volume collapses above 90 degree arm raises without dedicated pivot.",
        decision="Adopt 2-segment anatomical clavicle across all humanoid characters.",
        consequences="Preserves shoulder silhouette and volume during vertical arm movement.",
        actor=actor_owner
    )
    assert decision.id == "ADR-001"
    decisions = bible_srv.list_decisions(project.id)
    assert len(decisions) == 1
    assert decisions[0].title == "2-Segment Clavicle Standard"


def test_canon_sync_verification_evidence(workspace_env):
    canon_srv = workspace_env["canon_service"]
    project = workspace_env["project"]
    root = workspace_env["root"]

    # 1. Verify clean documentation
    report_clean = canon_srv.verify_project_canon(project.id)
    assert report_clean["is_healthy"] is True
    assert report_clean["status"] == "HEALTHY"
    assert report_clean["broken_links_count"] == 0
    assert "✅ No broken references" in report_clean["evidence_markdown"]

    # 2. Introduce a broken link in docs/README.md
    readme_path = root / "docs" / "README.md"
    readme_path.parent.mkdir(parents=True, exist_ok=True)
    readme_path.write_text("# Project Docs\nSee missing spec at [Dangling Doc](NON_EXISTENT_DOC.md)", encoding="utf-8")

    report_broken = canon_srv.verify_project_canon(project.id)
    assert report_broken["is_healthy"] is False
    assert report_broken["status"] == "DRIFT_DETECTED"
    assert report_broken["broken_links_count"] == 1
    defect = report_broken["broken_links"][0]
    assert "NON_EXISTENT_DOC.md" in defect["target"]
    assert "DRIFT_DETECTED" in report_broken["evidence_markdown"]


def test_external_project_read_only_adapter(tmp_path):
    root = tmp_path / "external_product"
    (root / "docs").mkdir(parents=True)
    (root / "tools" / "custom_tool").mkdir(parents=True)
    (root / "README.md").write_text("# External product\n", encoding="utf-8")
    (root / "TASKS.md").write_text("- [ ] Review output\n", encoding="utf-8")
    (root / "docs" / "SPEC.md").write_text("Owner specification\n", encoding="utf-8")
    before = {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
              for p in root.rglob("*") if p.is_file()}

    report = ExternalProjectAdapter().audit_external_project(str(root), migration_policy="last")

    assert report["read_only_verified"] is True
    assert report["structure"]["has_docs"] is True
    assert report["structure"]["has_tools"] is True
    assert report["structure"]["tool_dirs"] == ["custom_tool"]
    assert any("migration-last" in risk for risk in report["boundary_risks"])
    after = {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
             for p in root.rglob("*") if p.is_file()}
    assert after == before


def test_api_package6_endpoints(workspace_env):
    client = owner_client(create_app(workspace_env["db_file"]))
    p_id = workspace_env["project"].id

    # 1. Sources endpoint
    res_sources = client.get(f"/api/projects/{p_id}/sources")
    assert res_sources.status_code == 200
    assert len(res_sources.json()) >= 1

    # Register new source via API
    res_add_src = client.post(f"/api/projects/{p_id}/sources", json={
        "source_id": "api_source",
        "name": "API External Source",
        "uri_or_path": str(workspace_env["tmp_path"]),
        "authority": "proposal",
        "is_private": False
    })
    assert res_add_src.status_code == 201

    # 2. Questions lifecycle via API
    res_create_q = client.post(f"/api/projects/{p_id}/questions", json={
        "id": "Q-API-01",
        "title": "Camera Angle Default",
        "domain": "camera",
        "options": ["Perspective", "Isometric"]
    })
    assert res_create_q.status_code == 201

    res_answer_q = client.post(f"/api/projects/{p_id}/questions/Q-API-01/answer", json={
        "answer": "Isometric 45-degree angle",
        "actor_id": "owner"
    })
    assert res_answer_q.status_code == 200
    assert res_answer_q.json()["status"] == "answered"

    res_apply_q = client.post(f"/api/projects/{p_id}/questions/Q-API-01/apply", json={
        "applied_files": ["docs/camera_spec.md"],
        "actor_id": "agent"
    })
    assert res_apply_q.status_code == 200
    assert res_apply_q.json()["status"] == "applied"

    # 3. Decisions endpoint
    res_create_d = client.post(f"/api/projects/{p_id}/decisions", json={
        "id": "ADR-API-01",
        "title": "Camera Spec ADR",
        "context": "Need fixed perspective",
        "decision": "Use isometric camera"
    })
    assert res_create_d.status_code == 201

    res_list_d = client.get(f"/api/projects/{p_id}/decisions")
    assert res_list_d.status_code == 200
    assert len(res_list_d.json()) >= 1

    # 4. Canon sync endpoint
    res_canon = client.get(f"/api/projects/{p_id}/canon-sync")
    assert res_canon.status_code == 200
    assert "evidence_hash" in res_canon.json()
