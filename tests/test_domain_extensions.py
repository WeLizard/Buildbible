"""Generic ECC ranking, tool synthesis, and document anchor integrity."""
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from conftest import owner_client

from buildbible.server.app import create_app
from buildbible.core.models import (
    ProjectKind,
    ECCSkill,
    QuestionKind,
    QuestionStatus
)
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.bible_service import BibleService
from buildbible.services.ecc_service import ECCSkillRanker, ECCToolSynthesizer


@pytest.fixture
def env(tmp_path):
    db_file = tmp_path / "test_ext.db"
    db_mgr = DatabaseManager(db_file)
    store = ProjectStore(db_mgr)
    proj_srv = ProjectService(store)
    bible_srv = BibleService(store)

    root = tmp_path / "p_test"
    project = proj_srv.create_project(
        project_id="p_ext",
        name="Extended Domain Test",
        root_path=str(root),
        kind=ProjectKind.GENERIC
    )
    return {
        "db_file": db_file,
        "store": store,
        "proj_service": proj_srv,
        "bible_service": bible_srv,
        "project": project,
        "root": root
    }


def test_ecc_bm25f_skill_ranker():
    ranker = ECCSkillRanker()
    skills = [
        ECCSkill(id="s1", name="Blender Rigging", domain="art_3d", description="Риггинг персонажей и кости", keywords=["rig", "blender", "armature"]),
        ECCSkill(id="s2", name="OrcaSlicer Profiles", domain="cad", description="Настройка температур и экструзии", keywords=["slicer", "filament", "orca"]),
        ECCSkill(id="s3", name="Telegram Bot Runner", domain="bot", description="Запуск викторины", keywords=["bot", "quiz", "telegram"])
    ]

    # Query for 3D rigging
    results = ranker.rank("риггинг blender", skills, top_k=2)
    assert len(results) > 0
    assert results[0]["skill"]["id"] == "s1"
    assert results[0]["score"] > 0

    # Query for slicer
    results_slicer = ranker.rank("slicer filament", skills, top_k=2)
    assert len(results_slicer) > 0
    assert results_slicer[0]["skill"]["id"] == "s2"


def test_ecc_tool_synthesizer_continuous_learning():
    synthesizer = ECCToolSynthesizer()
    # Ingest repeated execution
    synthesizer.record_execution("pytest tests/test_smoke.py", exit_code=0)
    synthesizer.record_execution("pytest tests/test_smoke.py", exit_code=0)
    synthesizer.record_execution("ls -la", exit_code=0)

    candidates = synthesizer.detect_candidates(min_occurrences=2)
    assert len(candidates) == 1
    assert "pytest" in candidates[0]["pattern"]
    assert candidates[0]["occurrences"] == 2
    assert candidates[0]["confidence_score"] >= 0.7


def test_bible_anchor_integrity_adr050(env):
    bible_srv = env["bible_service"]
    project = env["project"]
    root = env["root"]

    doc_path = root / "docs" / "SPEC.md"
    doc_path.parent.mkdir(parents=True, exist_ok=True)
    doc_path.write_text("Anatomical clavicle with vertical elevation pivot requirement.", encoding="utf-8")

    import hashlib
    sha_orig = hashlib.sha256(doc_path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()

    q = bible_srv.create_question(
        project_id=project.id,
        question_id="Q_ANCHOR_1",
        title="Clavicle requirement",
        kind=QuestionKind.COMMENT,
        source_path="docs/SPEC.md",
        source_sha=sha_orig,
        source_quote="vertical elevation pivot",
        context_before="Anatomical clavicle with ",
        context_after=" requirement."
    )

    # 1. Exact match anchor check
    check_exact = bible_srv.verify_anchor(project.id, q.id)
    assert check_exact["status"] == "EXACT_MATCH"

    # 2. Modify document prepending text
    doc_path.write_text("HEADER\nAnatomical clavicle with vertical elevation pivot requirement.", encoding="utf-8")
    check_candidate = bible_srv.verify_anchor(project.id, q.id)
    assert check_candidate["status"] == "CANDIDATE_FOUND"
    assert check_candidate["new_offset"] > 0

    # 3. Delete quoted text
    doc_path.write_text("HEADER\nCompletely rewritten spec.", encoding="utf-8")
    check_lost = bible_srv.verify_anchor(project.id, q.id)
    assert check_lost["status"] == "ANCHOR_LOST"


def test_api_caller_supplied_ecc_catalog(env):
    client = owner_client(create_app(env["db_file"]))

    # 1. ECC Rank Skills endpoint
    # The core ships no built-in skill catalog; the caller supplies one.
    empty = client.post("/api/ecc/rank-skills", json={"query": "blender rig"})
    assert empty.status_code == 200 and empty.json()["matches"] == []
    res_rank = client.post("/api/ecc/rank-skills", json={"query": "blender rig", "skills": [
        {"id": "skill_blend_rig", "name": "Blender rig automation", "domain": "art_3d",
         "description": "Rig and armature setup in Blender", "keywords": ["rig", "blender", "armature"]},
        {"id": "skill_docs", "name": "Docs linter", "domain": "docs",
         "description": "Markdown link checks", "keywords": ["markdown", "links"]},
    ]})
    assert res_rank.status_code == 200
    assert res_rank.json()["matches"][0]["skill"]["id"] == "skill_blend_rig"
