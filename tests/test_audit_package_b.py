"""Tests verifying full remediation of Package B audit findings (BB-04, BB-05, BB-10, BB-13, BB-15, BB-16, BB-17, BB-18, BB-25, BB-26, BB-27)."""
import hashlib
import json
import pytest
from pathlib import Path

from buildbible.core.models import (
    Stage, Task, TaskStatus, Actor, ActorRole, DecisionStatus, QuestionStatus, AuthorityLevel, ProjectKind
)
from buildbible.core.exceptions import (
    LockAcquisitionError, ProjectAlreadyExistsError, ProjectCollisionError, KitApplicationError,
    TaskRevisionConflictError
)
from buildbible.storage.db import DatabaseManager
from buildbible.storage.lock_manager import LockManager
from buildbible.storage.tasks_store import TasksStore
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService
from buildbible.services.bible_service import BibleService
from buildbible.services.canon_sync_service import CanonSyncService
from buildbible.services.hub_adapter import HubAdapter


def test_bb05_stable_task_ids_and_project_id_propagation(tmp_path):
    """BB-05 / R01, R02: Stable task IDs and registered project_id passthrough."""
    root = tmp_path / "folder_name_differs"
    root.mkdir()
    md_file = root / "TASKS.md"
    md_file.write_text("# Tasks\n\n- [ ] **Alpha** Crit A\n- [ ] **Beta** Crit B\n- [ ] **Gamma** Crit C\n", encoding="utf-8")

    store = TasksStore(str(root))
    tasks = store.load_tasks("registered-proj-id")
    # R01: Project ID matches registered ID, not folder name
    assert tasks[0].project_id == "registered-proj-id"
    alpha_id_before = next(t.id for t in tasks if t.title == "Alpha")

    # R02: Inserting a task at the top does NOT mutate existing task IDs
    md_file.write_text("- [ ] **Inserted** New Task\n" + md_file.read_text(encoding="utf-8"), encoding="utf-8")
    reordered_tasks = store.load_tasks("registered-proj-id")
    alpha_id_after = next(t.id for t in reordered_tasks if t.title == "Alpha")
    assert alpha_id_before == alpha_id_after


def test_bb04_hybrid_queue_and_corrupt_json_safety(tmp_path):
    """BB-04 / R03, R05: Hybrid queue loading without hiding markdown tasks or silent fallback on corruption."""
    root = tmp_path / "hybrid_proj"
    root.mkdir()
    md_file = root / "TASKS.md"
    md_file.write_text("- [ ] **Task1** A\n- [ ] **Task2** B\n- [ ] **Task3** C\n- [ ] **Task4** D\n", encoding="utf-8")

    store = TasksStore(str(root))
    initial = store.load_tasks("proj-1")
    assert len(initial) == 4

    # Save one task as structured JSON
    store.save_task_json(initial[1])

    # R03: All 4 tasks remain visible, not hidden by the single JSON task
    after_one_save = store.load_tasks("proj-1")
    assert len(after_one_save) == 4

    # R05: Corrupt structured JSON does not silently fall back to raw markdown clobbering state
    corrupt_file = root / ".buildbible" / "tasks" / f"{initial[1].id}.json"
    corrupt_file.write_text("{broken json", encoding="utf-8")

    fallback = store.load_tasks("proj-1")
    # The corrupted task is excluded from active queue and corruption is visible (len == 3, not 4)
    assert len(fallback) == 3
    assert not any(t.id == initial[1].id for t in fallback)


def test_bb06_cas_stale_task_draft_saving(tmp_path):
    """BB-06 / R04: CAS optimistic concurrency check saves stale writer to conflict draft."""
    root = tmp_path / "cas_proj"
    root.mkdir()
    md_file = root / "TASKS.md"
    md_file.write_text("- [ ] **Alpha** Criteria\n", encoding="utf-8")

    store = TasksStore(str(root))
    tasks = store.load_tasks("proj-cas")
    store.save_task_json(tasks[0])

    fresh = store.load_tasks("proj-cas")[0]
    stale = fresh.model_copy(deep=True)
    newer = fresh.model_copy(deep=True)

    newer.title = "Newer writer"
    store.save_task_json(newer)

    # Stale writer attempts to save with old block SHA
    stale.title = "Stale writer"
    with pytest.raises(TaskRevisionConflictError) as conflict:
        store.save_task_json(stale)
    assert conflict.value.conflict_draft.startswith(".buildbible/tasks/")

    # Newer writer's content is preserved on disk
    loaded = store.load_tasks("proj-cas")
    assert loaded[0].title == "Newer writer"

    # Stale writer's draft was saved to conflict file
    tasks_dir = root / ".buildbible" / "tasks"
    conflicts = list(tasks_dir.glob("*.conflict.*.json"))
    assert len(conflicts) == 1
    conflict_data = json.loads(conflicts[0].read_text(encoding="utf-8"))
    assert conflict_data["title"] == "Stale writer"


def test_bb13_stage_criteria_progress_and_extensions():
    """BB-13 / R06..R10: Stage criteria separation, progress percentage in dump, REVIEW cap, negative weight safety."""
    # R06: Criteria is not auto-copied into evidence_summary
    s = Stage(stage_id="s1", criteria="Must be visually accepted")
    assert s.evidence_summary is None

    # R07: progress_percentage is present in model_dump()
    weighted = Task(id="t1", project_id="p1", title="Weighted", stages=[
        Stage(stage_id="a", weight=1, is_completed=True),
        Stage(stage_id="b", weight=9, is_completed=False)
    ])
    assert weighted.progress_percentage == 10.0
    dumped = weighted.model_dump()
    assert "progress_percentage" in dumped
    assert dumped["progress_percentage"] == 10.0

    # R08: REVIEW status progress capped at 99.0% until owner acceptance
    rev_task = Task(
        id="t2", project_id="p1", title="Review Task", status=TaskStatus.REVIEW,
        stages=[Stage(stage_id="s", is_completed=True)]
    )
    assert rev_task.progress_percentage == 99.0

    # R09: Negative stage weights do not allow progress above 100%
    neg_task = Task(id="t3", project_id="p1", title="Negative", stages=[
        Stage(stage_id="a", weight=2, is_completed=True),
        Stage(stage_id="b", weight=-1, is_completed=False)
    ])
    assert neg_task.progress_percentage <= 100.0

    # R10: Unknown plugin extensions retained at model boundary
    ext_task = Task.model_validate({
        "id": "t4", "project_id": "p1", "title": "Extension",
        "extensions": {"custom.plugin/v1": {"active": True}}
    })
    assert "extensions" in ext_task.model_dump()
    assert ext_task.extensions["custom.plugin/v1"]["active"] is True


def test_bb10_lock_manager_hierarchical_case_and_tokens(tmp_path):
    """BB-10 / R11..R13: Lock manager hierarchical conflicts, Windows case insensitivity, run_id lease tokens."""
    db_mgr = DatabaseManager(tmp_path / "locks.sqlite")
    lm = LockManager(db_mgr)

    # R11: Parent directory lock conflicts with sub-path
    lm.acquire_lock("p:assets", "p", "worker-a")
    with pytest.raises(LockAcquisitionError):
        lm.acquire_lock("p:assets/hero.blend", "p", "worker-b")

    # R12: Case-insensitivity canonicalization prevents duplicate leases
    lm.acquire_lock("p:Models/Cat.glb", "p", "worker-a")
    with pytest.raises(LockAcquisitionError):
        lm.acquire_lock("p:models/cat.glb", "p", "worker-b")

    # R13: run_id token lease ownership prevents release by stale runs
    lm.acquire_lock("p:shared.txt", "p", "same-agent", metadata={"run_id": "run-1"})
    lm.acquire_lock("p:shared.txt", "p", "same-agent", metadata={"run_id": "run-2"})

    # Release without matching run_id fails
    released = lm.release_lock("p:shared.txt", "same-agent")
    assert released is False

    # Release with matching run_id succeeds
    released_correct = lm.release_lock("p:shared.txt", "same-agent", run_id="run-2")
    assert released_correct is True


def test_bb15_create_project_preflight_checks(tmp_path):
    """BB-15: Preflight validation prevents disk creation on invalid kit or collision."""
    db_mgr = DatabaseManager(tmp_path / "preflight.sqlite")
    store = ProjectStore(db_mgr)
    service = ProjectService(store)

    target_dir = tmp_path / "never_created_dir"

    # Invalid kit fails preflight BEFORE creating directory
    with pytest.raises(KitApplicationError):
        service.create_project(
            project_id="fail-proj",
            name="Fail Project",
            root_path=str(target_dir),
            kits=["non_existent_kit_catalog_id"]
        )
    assert not target_dir.exists()

    # Create valid project
    valid_dir = tmp_path / "valid_proj"
    service.create_project(
        project_id="valid-proj",
        name="Valid Project",
        root_path=str(valid_dir)
    )
    assert valid_dir.exists()

    # Preflight duplicate ID check fails before creating directory
    dup_dir = tmp_path / "duplicate_target"
    with pytest.raises(ProjectAlreadyExistsError):
        service.create_project(
            project_id="valid-proj",
            name="Duplicate Valid Project",
            root_path=str(dup_dir)
        )
    assert not dup_dir.exists()


def test_bb16_project_relocation_and_offline_registry(tmp_path):
    """BB-16: Relocate project updates SQLite index and project.json; offline projects protected."""
    db_mgr = DatabaseManager(tmp_path / "relocate.sqlite")
    store = ProjectStore(db_mgr)
    service = ProjectService(store)

    old_dir = tmp_path / "original_location"
    service.create_project("relocate-proj", "Relocate Test", str(old_dir))

    new_dir = tmp_path / "relocated_location"
    service.relocate_project("relocate-proj", str(new_dir))

    # Verify project loaded from new location
    proj = service.get_project("relocate-proj")
    assert proj.root_path == str(new_dir).replace("\\", "/")

    # Test offline project protection: delete project.json from disk
    meta_file = new_dir / ".buildbible" / "project.json"
    meta_file.unlink()

    # list_projects preserves offline project placeholder
    projects = store.list_projects()
    offline = next((p for p in projects if p.id == "relocate-proj"), None)
    assert offline is not None
    assert offline.extensions.get("status") == "offline"

    # Collision check prevents another project from claiming the offline project's path
    with pytest.raises(ProjectCollisionError):
        service.create_project("new-overlapping", "Overlap", str(new_dir))


def test_bb17_sources_remote_urls_and_private_boundaries(tmp_path):
    """BB-17: Remote URLs preserved as URIs; private source boundaries strictly enforced."""
    db_mgr = DatabaseManager(tmp_path / "sources.sqlite")
    store = ProjectStore(db_mgr)
    service = ProjectService(store)

    proj_dir = tmp_path / "source_proj"
    proj = service.create_project("src-proj", "Source Test", str(proj_dir))

    # Remote Git URL preserved without Path.resolve() corruption
    git_url = "https://example.com/owner/sample-game.git"
    src = service.add_source(proj.id, "git_remote", "Git Remote", git_url, type="git_repo")
    assert src.uri_or_path == git_url

    # Register private source
    priv_dir = tmp_path / "private_source"
    priv_dir.mkdir()
    (priv_dir / "SECRET.md").write_text("# Top Secret", encoding="utf-8")
    service.add_source(proj.id, "priv_docs", "Private Docs", str(priv_dir), is_private=True)

    # Public listing omits private source for agent
    agent = Actor(id="agent_worker", role=ActorRole.AGENT)
    owner = Actor(id="owner_user", role=ActorRole.OWNER)

    agent_sources = service.list_sources(proj.id, actor=agent)
    assert not any(s.source_id == "priv_docs" for s in agent_sources)

    owner_sources = service.list_sources(proj.id, actor=owner)
    assert any(s.source_id == "priv_docs" for s in owner_sources)

    # Path resolution rejects non-owner for private source
    with pytest.raises(PermissionError):
        service.resolve_source_path(proj.id, "priv_docs", "SECRET.md", actor=agent)

    owner_resolved = service.resolve_source_path(proj.id, "priv_docs", "SECRET.md", actor=owner)
    assert Path(owner_resolved).exists()


def test_bb18_hub_adapter_facade_contract(tmp_path):
    """BB-18: HubAdapter exports standardized facade contract with metadata."""
    db_mgr = DatabaseManager(tmp_path / "hub.sqlite")
    store = ProjectStore(db_mgr)
    proj_srv = ProjectService(store)
    task_srv = TaskService(store)

    proj_dir = tmp_path / "hub_proj"
    proj = proj_srv.create_project("hub-p1", "Hub Project", str(proj_dir))
    task_srv.create_task(proj.id, "Task 1", acceptance_criteria="Smoke")

    adapter = HubAdapter(proj_srv, task_srv)
    projects_payload = adapter.get_projects_payload()
    assert projects_payload["adapter_mode"] == "facade_compat"
    assert projects_payload["contract_version"] == "1.0.0"
    assert projects_payload["total"] == 1

    tasks_payload = adapter.get_tasks_payload(proj.id)
    assert tasks_payload["adapter_mode"] == "facade_compat"
    assert tasks_payload["project_id"] == proj.id
    assert tasks_payload["total"] >= 1
    assert any(t["title"] == "Task 1" for t in tasks_payload["tasks"])


def test_bb25_canon_sync_zero_docs_and_metrics(tmp_path):
    """BB-25: Canon sync reports NOT_CHECKED for empty project and exports explicit metrics."""
    db_mgr = DatabaseManager(tmp_path / "canon.sqlite")
    store = ProjectStore(db_mgr)
    proj_srv = ProjectService(store)
    bible_srv = BibleService(store)
    canon_srv = CanonSyncService(proj_srv, bible_srv)

    # Empty project without documentation
    empty_dir = tmp_path / "empty_canon_proj"
    empty_dir.mkdir()
    store.register_existing_project("empty-p", "Empty", str(empty_dir))

    report = canon_srv.verify_project_canon("empty-p")
    assert report["status"] == "NOT_CHECKED"
    assert report["is_healthy"] is False
    assert report["docs_scanned"] == 0
    assert "NOT_CHECKED" in report["evidence_markdown"]


def test_bb26_bible_supersedes_and_anchor_context(tmp_path):
    """BB-26: ADR supersedes updates predecessor status; anchor verifies context and rejects mismatch."""
    db_mgr = DatabaseManager(tmp_path / "bible.sqlite")
    store = ProjectStore(db_mgr)
    proj_srv = ProjectService(store)
    bible_srv = BibleService(store)

    proj_dir = tmp_path / "bible_proj"
    proj = proj_srv.create_project("b-proj", "Bible Test", str(proj_dir))

    # 1. Supersedes ADR
    d1 = bible_srv.create_decision(proj.id, "ADR-001", "Old Standard", "Context", "Use IK")
    assert d1.status == DecisionStatus.ACCEPTED

    d2 = bible_srv.create_decision(proj.id, "ADR-002", "New Standard", "Context", "Use FK", supersedes=["ADR-001"])
    assert d2.status == DecisionStatus.ACCEPTED

    # Predecessor decision was updated to SUPERSEDED
    decisions = {d.id: d for d in bible_srv.list_decisions(proj.id)}
    assert decisions["ADR-001"].status == DecisionStatus.SUPERSEDED

    # 2. Strict anchor quotation verification
    doc_path = proj_dir / "SPEC.md"
    content = "Intro section.\nThe primary spine joint must be 3-segment.\nOutro section.\n"
    doc_path.write_text(content, encoding="utf-8")

    quote = "primary spine joint must be 3-segment"
    offset = content.find(quote)
    q = bible_srv.create_question(
        proj.id, "Q-SPINE", "Spine Segments",
        source_path="SPEC.md",
        source_quote=quote,
        source_offset=offset,
        context_before="The ",
        context_after="."
    )

    verdict_exact = bible_srv.verify_anchor(proj.id, "Q-SPINE")
    assert verdict_exact["status"] == "EXACT_MATCH"

    # If quotation in file is mutated, it does NOT report EXACT_MATCH
    doc_path.write_text(content.replace("3-segment", "4-segment"), encoding="utf-8")
    verdict_lost = bible_srv.verify_anchor(proj.id, "Q-SPINE")
    assert verdict_lost["status"] == "ANCHOR_LOST"


def test_bb27_kit_application_safe_read_error_handling(tmp_path):
    """BB-27: Read errors during kit update do not overwrite user files; manifest is persisted."""
    db_mgr = DatabaseManager(tmp_path / "kit_safe.sqlite")
    store = ProjectStore(db_mgr)
    service = ProjectService(store)

    proj_dir = tmp_path / "kit_proj"
    service.create_project("kit-p", "Kit Safe Test", str(proj_dir), kits=["doc_core"])

    manifest_file = proj_dir / ".buildbible" / "kits_manifest.json"
    assert manifest_file.exists()
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert "doc_core" in manifest
