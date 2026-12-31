import time
import pytest
from buildbible.core.models import Stage, RunStatus
from buildbible.core.exceptions import WriteScopeCollisionError
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService
from buildbible.services.runner_service import RunnerService
from buildbible.services.event_bus import EventBus


@pytest.fixture
def runner_fixture(tmp_path):
    db_path = tmp_path / "runner_test.sqlite"
    db_mgr = DatabaseManager(db_path)
    proj_store = ProjectStore(db_mgr)
    proj_service = ProjectService(proj_store)
    task_service = TaskService(proj_store)
    runner_service = RunnerService(db_mgr, task_service)
    event_bus = EventBus(db_mgr)

    proj_dir = tmp_path / "proj"
    proj_service.create_project(
        project_id="test-p",
        name="Runner Test Project",
        root_path=str(proj_dir)
    )

    task = task_service.create_task(
        project_id="test-p",
        title="Automated Model Pass",
        stages=[
            Stage(stage_id="stg1", title="Extract Mesh", weight=1.0),
            Stage(stage_id="stg2", title="Bake Rig", weight=1.0),
        ]
    )

    return {
        "db_mgr": db_mgr,
        "task_service": task_service,
        "runner_service": runner_service,
        "event_bus": event_bus,
        "project_id": "test-p",
        "task_id": task.id
    }


def test_runner_start_and_complete(runner_fixture):
    rs: RunnerService = runner_fixture["runner_service"]
    ts: TaskService = runner_fixture["task_service"]
    pid = runner_fixture["project_id"]
    tid = runner_fixture["task_id"]

    # 1. Start run
    run = rs.start_run(
        project_id=pid,
        task_id=tid,
        actor_id="worker_codex",
        stage_id="stg1",
        write_scope=["art/models/character.blend"],
        lease_seconds=30
    )
    assert run.status == RunStatus.RUNNING
    assert run.actor_id == "worker_codex"

    # 2. Complete run
    completed = rs.complete_run(
        run_id=run.run_id,
        actor_id="worker_codex",
        exit_code=0,
        result_summary="Mesh extracted successfully",
        artifacts=["art/models/character.glb"]
    )
    assert completed.status == RunStatus.COMPLETED
    assert "art/models/character.glb" in completed.artifacts

    # 3. Verify stage is updated
    tasks = ts.list_tasks(pid)
    target = next(t for t in tasks if t.id == tid)
    stage1 = next(s for s in target.stages if s.stage_id == "stg1")
    assert stage1.is_completed is True
    assert "Mesh extracted successfully" in (stage1.evidence_summary or "")


def test_runner_write_scope_collision(runner_fixture):
    rs: RunnerService = runner_fixture["runner_service"]
    pid = runner_fixture["project_id"]
    tid = runner_fixture["task_id"]

    # Worker A starts run on output file
    run_a = rs.start_run(
        project_id=pid,
        task_id=tid,
        actor_id="worker_a",
        write_scope=["outputs/model.fbx"],
        lease_seconds=10
    )
    assert run_a.status == RunStatus.RUNNING

    # Worker B attempts to write to the same file -> rejected
    with pytest.raises(WriteScopeCollisionError):
        rs.start_run(
            project_id=pid,
            task_id=tid,
            actor_id="worker_b",
            write_scope=["outputs/model.fbx"],
            lease_seconds=10
        )

    # Worker A completes run -> locks released
    rs.complete_run(run_a.run_id, "worker_a", exit_code=0)

    # Now Worker B can acquire write scope
    run_b = rs.start_run(
        project_id=pid,
        task_id=tid,
        actor_id="worker_b",
        write_scope=["outputs/model.fbx"],
        lease_seconds=10
    )
    assert run_b.status == RunStatus.RUNNING


def test_runner_crash_and_recovery(runner_fixture):
    rs: RunnerService = runner_fixture["runner_service"]
    pid = runner_fixture["project_id"]
    tid = runner_fixture["task_id"]

    # Process starts run with 1-second lease
    run = rs.start_run(
        project_id=pid,
        task_id=tid,
        actor_id="crashing_agent",
        write_scope=["temp/unstable.tmp"],
        lease_seconds=1
    )

    # Wait for lease to expire
    time.sleep(1.2)

    # Recovery scanner detects expired lease
    crashed = rs.recover_crashed_runs()
    assert run.run_id in crashed

    # Verify status changed to crashed
    recovered_run = rs.get_run(run.run_id)
    assert recovered_run.status == RunStatus.CRASHED

    # Verify lock is now free for another worker
    run_new = rs.start_run(
        project_id=pid,
        task_id=tid,
        actor_id="healthy_agent",
        write_scope=["temp/unstable.tmp"],
        lease_seconds=10
    )
    assert run_new.status == RunStatus.RUNNING


def test_event_bus(runner_fixture):
    eb: EventBus = runner_fixture["event_bus"]
    pid = runner_fixture["project_id"]

    eb.publish_event(
        project_id=pid,
        actor_id="claude",
        event_type="test_event",
        payload={"message": "hello event bus"}
    )

    events = eb.list_events(project_id=pid)
    assert len(events) >= 1
    assert events[0].event_type == "test_event"
    assert events[0].payload["message"] == "hello event bus"
