"""Comprehensive automated test suite for Audit Package E Remediation.
Verifies BB-19, BB-29, BB-30, BB-31, BB-32, BB-33:
- BB-19: Universal core decoupled from named-product modules; neutral projects run purely.
- BB-29: Genuine GLB verification and no fake positive test assertions.
- BB-30: Portable paths, environment derivation, no hardcoded 'F:' drive, clean startup.
- BB-31: Lossless roundtrip of unknown extension namespaces on core models.
- BB-32: External adapter supports git worktrees, dereferences refs, labels signature, enforces policy.
- BB-33: Persistent ECC continuous learning synthesizer, collision-free IDs, genuine test generation.
"""
import os
import shutil
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from conftest import owner_client

from buildbible.server.app import create_app
from buildbible.storage.db import DatabaseManager, get_default_db_path
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService
from buildbible.services.mesh_inspector import parse_glb_mesh_stats, create_test_glb_bytes
from buildbible.services.external_project_adapter import ExternalProjectAdapter
from buildbible.services.ecc_service import ECCToolSynthesizer
from buildbible.core.models import ProjectKind, Task, Project, Stage, TaskStatus


# ---------------------------------------------------------------------------
# BB-19: Universal Core decoupling from named domain modules
# ---------------------------------------------------------------------------

def test_bb19_universal_core_without_named_product_modules(tmp_path):
    """Verifies that a pure neutral instance of BuildBible runs without named product routes."""
    db_path = tmp_path / "neutral_core.sqlite"
    app = create_app(db_path=db_path)
    client = owner_client(app)

    # Core routes must be available
    proj_dir = tmp_path / "pure_project"
    resp = client.post("/api/projects", json={
        "id": "pure-core-proj",
        "name": "Pure Core Project",
        "root_path": str(proj_dir),
        "kind": "code",
        "kits": ["code_app"]
    })
    assert resp.status_code == 201

    resp_task = client.post("/api/projects/pure-core-proj/tasks", json={
        "title": "Universal Task",
        "acceptance_criteria": "Verify core functionality"
    })
    assert resp_task.status_code == 201

    # Named-product domain routes must NOT be mounted: see test_clean_startup.py
    assert client.get("/api/projects/pure-core-proj/lifecycle").status_code == 404


# ---------------------------------------------------------------------------
# BB-29: Genuine GLB verification and rejection of corrupt inputs
# ---------------------------------------------------------------------------

def test_bb29_corrupted_glb_rejected():
    """Verifies that corrupted or non-GLB files are strictly rejected with ValueError."""
    with pytest.raises(ValueError, match="too small"):
        parse_glb_mesh_stats(b"short")

    with pytest.raises(ValueError, match="Invalid GLB magic header"):
        parse_glb_mesh_stats(b"NOT_A_GLTF_BINARY_HEADER_AT_ALL_XXXX")

    # Valid glTF generated programmatically must succeed and accurately report triangles
    valid_glb = create_test_glb_bytes(num_triangles=42)
    stats = parse_glb_mesh_stats(valid_glb)
    assert stats["is_valid_glb"] is True
    assert stats["triangles"] == 42
    assert stats["vertices"] == 126


# ---------------------------------------------------------------------------
# BB-30: Portable paths, environment derivation, and clean startup
# ---------------------------------------------------------------------------

def test_bb30_portable_path_derivation_without_drive_letter(tmp_path, monkeypatch):
    """Verifies that DB and workspace paths are derived dynamically from environment/repo."""
    # Custom BUILDBIBLE_STATE_DIR
    custom_state = tmp_path / "custom_state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(custom_state))

    derived_path = get_default_db_path()
    assert str(custom_state) in str(derived_path)
    assert derived_path.name == "buildbible.db"

    # Verify pyproject.toml exists in root
    repo_root = Path(__file__).resolve().parent.parent
    pyproject = repo_root / "pyproject.toml"
    assert pyproject.exists(), "pyproject.toml must exist in repo root"
    content = pyproject.read_text(encoding="utf-8")
    assert "name = \"buildbible\"" in content
    assert "fastapi" in content


def test_bb30_clean_database_has_no_projects(tmp_path):
    """Verifies that a clean database starts without bundled projects."""
    db_path = tmp_path / "clean_start.sqlite"
    db_mgr = DatabaseManager(db_path)
    proj_store = ProjectStore(db_mgr)
    proj_service = ProjectService(proj_store)

    # Empty store must have 0 projects
    assert len(proj_service.list_projects()) == 0


# ---------------------------------------------------------------------------
# BB-31: Lossless roundtrip of unknown extension namespaces on core models
# ---------------------------------------------------------------------------

def test_bb31_lossless_extension_fields_roundtrip():
    """Verifies that unknown extension fields and namespaces survive serialization without data loss."""
    custom_meta = {
        "telemetry_channel": "autonomous_runner_v2",
        "custom_retries": 5,
        "nested_vendor_config": {"model": "claude-3-7-sonnet", "temperature": 0.2}
    }

    # Test Task extra fields
    task = Task.model_validate({
        "id": "task_ext_01",
        "project_id": "proj_ext",
        "title": "Task with vendor extensions",
        "custom_vendor_tag": "high_priority",
        "vendor_payload": custom_meta
    })
    dumped = task.model_dump(mode="json")
    assert dumped["custom_vendor_tag"] == "high_priority"
    assert dumped["vendor_payload"]["custom_retries"] == 5

    # Re-validate
    task2 = Task.model_validate(dumped)
    assert getattr(task2, "custom_vendor_tag", None) == "high_priority"

    # Test Stage extra fields
    stage = Stage.model_validate({
        "stage_id": "s_ext",
        "title": "Extended Stage",
        "custom_runtime_sandbox": "docker://isolate-test"
    })
    stage_dump = stage.model_dump(mode="json")
    assert stage_dump["custom_runtime_sandbox"] == "docker://isolate-test"


# ---------------------------------------------------------------------------
# BB-32: External Project Adapter git worktrees, refs, and migration policy
# ---------------------------------------------------------------------------

def test_bb32_external_adapter_git_worktree_and_policy(tmp_path):
    """Verifies git worktree resolution, ref dereferencing, and project ID migration policy."""
    adapter = ExternalProjectAdapter()

    # 1. Simulate a git worktree structure
    real_git_dir = tmp_path / "shared_main_repo" / ".git" / "worktrees" / "my_branch"
    real_git_dir.mkdir(parents=True, exist_ok=True)
    (real_git_dir / "HEAD").write_text("ref: refs/heads/feature/rig-physics\n", encoding="utf-8")
    ref_file = real_git_dir / "refs" / "heads" / "feature" / "rig-physics"
    ref_file.parent.mkdir(parents=True, exist_ok=True)
    ref_file.write_text("1a2b3c4d5e6f7a8b\n", encoding="utf-8")

    worktree_checkout = tmp_path / "my_worktree_dir"
    worktree_checkout.mkdir(parents=True, exist_ok=True)
    (worktree_checkout / ".git").write_text(f"gitdir: {real_git_dir.resolve()}\n", encoding="utf-8")
    (worktree_checkout / "README.md").write_text("# Worktree Project\n", encoding="utf-8")
    (worktree_checkout / "TASKS.md").write_text("## Queue\n- [ ] Task 1\n", encoding="utf-8")

    # Audit with project_id="sample-game"
    report = adapter.audit_external_project(str(worktree_checkout), project_id="sample-game",
                                            migration_policy="last")

    assert report["read_only_verified"] is True
    assert report["git"]["is_git_repo"] is True
    assert report["git"]["is_worktree"] is True
    assert report["git"]["branch"] == "feature/rig-physics"
    assert report["git"]["head"] == "1a2b3c4d"
    assert report["signature"]["signature_type"] == "metadata_and_content_hash"
    assert "content_sha256" in report["signature"]

    # Migration order is owner data passed in; the core never infers it from a name (BB-19)
    risks = report["boundary_risks"]
    assert any("migration-last" in r for r in risks)
    assert len(report["observations_checklist"]) >= 5
    unnamed = adapter.audit_external_project(str(worktree_checkout), project_id="sample-game")
    assert not any("migration-last" in r for r in unnamed["boundary_risks"])


# ---------------------------------------------------------------------------
# BB-33: Persistent ECC Continuous Learning Synthesizer & stable IDs
# ---------------------------------------------------------------------------

def test_bb33_ecc_continuous_learning_persistence_and_stable_ids(tmp_path):
    """Verifies that synthesized tools persist across restarts and generate collision-free IDs and tests."""
    db_path = tmp_path / "ecc_test.sqlite"
    db_mgr = DatabaseManager(db_path)

    # First session: record repeated executions
    synth1 = ECCToolSynthesizer(db_mgr)
    cmd = "python -m pytest tests/test_smoke.py"
    synth1.record_execution(cmd, exit_code=0, cwd="/app/repo", project_id="p1")
    synth1.record_execution(cmd, exit_code=0, cwd="/app/repo", project_id="p1")

    candidates1 = synth1.detect_candidates(min_occurrences=2, project_id="p1")
    assert len(candidates1) == 1
    tool_id1 = candidates1[0]["tool_id"]
    assert tool_id1.startswith("tool_ecc_python_")
    assert candidates1[0]["occurrences"] == 2
    # Verify factual subprocess test generated instead of assert True
    assert "assert res.returncode == 0" in candidates1[0]["proposed_test"]
    assert "assert True" not in candidates1[0]["proposed_test"]

    # Second session: new instance with same DB (simulating server restart)
    synth2 = ECCToolSynthesizer(db_mgr)
    candidates2 = synth2.detect_candidates(min_occurrences=2, project_id="p1")
    assert len(candidates2) == 1
    # ID must be strictly stable across restarts
    assert candidates2[0]["tool_id"] == tool_id1
    assert candidates2[0]["occurrences"] == 2

    # Different command must get a different tool_id (no collision)
    synth2.record_execution("python -m ruff check .", exit_code=0, cwd="/app/repo", project_id="p1")
    synth2.record_execution("python -m ruff check .", exit_code=0, cwd="/app/repo", project_id="p1")
    all_candidates = synth2.detect_candidates(min_occurrences=2, project_id="p1")
    assert len(all_candidates) == 2
    tool_ids = {c["tool_id"] for c in all_candidates}
    assert len(tool_ids) == 2, "Tool IDs must be unique per command"
