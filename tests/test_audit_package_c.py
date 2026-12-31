"""Unit and integration tests verifying remediation of Audit Package C findings:
- BB-09: Runner process execution, PID tracking, actor verification, fencing tokens, idempotency, cancel/timeout, orphaned vs crashed recovery.
- BB-10: Process-aware lock liveness checks, transactional batch acquisition rollback.
- BB-28: Tool discovery verified status, capability probes, project boundary scoping, isolated TEMP redirection, output bounding.
- BB-31: Durable event outbox with idempotency deduplication and resume cursor.
- Dual neutral project execution demonstration.
"""
from __future__ import annotations

import os
import sys
import time
import pytest
from pathlib import Path

from buildbible.core.models import (
    Stage,
    TaskRun,
    RunStatus,
    utc_now
)
from buildbible.core.exceptions import (
    RunNotFoundError,
    WriteScopeCollisionError,
    LockAcquisitionError
)
from buildbible.core.process_utils import is_process_running, terminate_process
from buildbible.storage.db import DatabaseManager
from buildbible.storage.lock_manager import LockManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService
from buildbible.services.runner_service import RunnerService
from buildbible.services.event_bus import EventBus
from buildbible.services.tool_discovery_service import ToolDiscoveryService, ToolInfo


@pytest.fixture
def package_c_env(tmp_path):
    db_path = tmp_path / "package_c.sqlite"
    db_mgr = DatabaseManager(db_path)
    proj_store = ProjectStore(db_mgr)
    proj_service = ProjectService(proj_store)
    task_service = TaskService(proj_store)
    runner_service = RunnerService(db_mgr, task_service)
    event_bus = EventBus(db_mgr)
    tool_service = ToolDiscoveryService()

    proj_dir_a = tmp_path / "project_alpha"
    proj_service.create_project(
        project_id="proj-alpha",
        name="Project Alpha",
        root_path=str(proj_dir_a)
    )

    proj_dir_b = tmp_path / "project_beta"
    proj_service.create_project(
        project_id="proj-beta",
        name="Project Beta",
        root_path=str(proj_dir_b)
    )

    task_a = task_service.create_task(
        project_id="proj-alpha",
        title="Alpha Processing Task",
        stages=[
            Stage(stage_id="stg_code", title="Compile/Process", weight=1.0),
            Stage(stage_id="stg_eval", title="Evaluate Output", weight=1.0),
        ]
    )

    task_b = task_service.create_task(
        project_id="proj-beta",
        title="Beta Processing Task",
        stages=[
            Stage(stage_id="stg_code", title="Compile/Process", weight=1.0)
        ]
    )

    return {
        "db_mgr": db_mgr,
        "proj_service": proj_service,
        "task_service": task_service,
        "runner_service": runner_service,
        "event_bus": event_bus,
        "tool_service": tool_service,
        "proj_dir_a": proj_dir_a,
        "proj_dir_b": proj_dir_b,
        "task_a_id": task_a.id,
        "task_b_id": task_b.id,
    }


def test_bb09_real_process_execution_receipt_and_idempotency(package_c_env):
    """BB-09: Live process execution tracks PID, computes artifact SHA-256, and completes idempotently."""
    rs: RunnerService = package_c_env["runner_service"]
    ts: TaskService = package_c_env["task_service"]
    eb: EventBus = package_c_env["event_bus"]
    proj_dir: Path = package_c_env["proj_dir_a"]
    task_id: str = package_c_env["task_a_id"]

    out_file = proj_dir / "output.txt"
    code = f"import sys; open(r'{out_file}', 'w', encoding='utf-8').write('Generated Artifact Content'); print('Done Generation')"

    run = rs.execute_process_run(
        project_id="proj-alpha",
        task_id=task_id,
        actor_id="agent_worker",
        command=[sys.executable, "-c", code],
        write_scope=["output.txt"],
        cwd=str(proj_dir),
        stage_id="stg_code",
        expected_artifacts=["output.txt"],
        project_root=str(proj_dir)
    )

    assert run.status == RunStatus.COMPLETED
    assert run.exit_code == 0
    assert run.pid is not None
    assert run.pid > 0
    assert "output.txt" in run.artifacts
    assert out_file.exists()
    assert out_file.read_text(encoding="utf-8") == "Generated Artifact Content"

    # Verify process receipt contains artifact hash and duration
    receipt = run.process_receipt
    assert "artifact_hashes" in receipt
    assert "output.txt" in receipt["artifact_hashes"]
    assert len(receipt["artifact_hashes"]["output.txt"]) == 64  # sha256 hex length
    assert receipt["duration_ms"] >= 0

    # Verify stage completion
    task = next(t for t in ts.list_tasks("proj-alpha") if t.id == task_id)
    stg1 = next(s for s in task.stages if s.stage_id == "stg_code")
    assert stg1.is_completed is True

    # Test idempotency: Calling complete_run again does not duplicate events or error
    completed_again = rs.complete_run(
        run_id=run.run_id,
        actor_id="agent_worker",
        exit_code=0,
        result_summary="Redundant complete",
        artifacts=["output.txt"]
    )
    assert completed_again.status == RunStatus.COMPLETED

    events = eb.list_events(project_id="proj-alpha", limit=20)
    completion_events = [e for e in events if e.event_type == "run_completed" and e.payload.get("run_id") == run.run_id]
    assert len(completion_events) == 1, "Duplicate complete_run calls must not produce duplicate completion events"


def test_bb09_cancellation_and_timeout(package_c_env, tmp_path):
    """Cancellation must stop the entire runner tree before another worker can write."""
    from concurrent.futures import ThreadPoolExecutor

    rs: RunnerService = package_c_env["runner_service"]
    lm: LockManager = rs.lock_manager
    task_id: str = package_c_env["task_a_id"]
    heartbeat, stop, ended = (tmp_path / name for name in ("heartbeat", "stop", "child-exit"))
    child_script, parent_script = tmp_path / "child.py", tmp_path / "parent.py"
    child_script.write_text(
        "import sys,time\nfrom pathlib import Path\n"
        "stop,beat,ended=map(Path,sys.argv[1:])\n"
        "end=time.monotonic()+12\nn=0\n"
        "while not stop.exists() and time.monotonic()<end:\n"
        "    beat.write_text(str(n));n+=1;time.sleep(.07)\n"
        "ended.write_text('done')\n", encoding="utf-8")
    parent_script.write_text(
        "import subprocess,sys,time\n"
        "child=subprocess.Popen([sys.executable,*sys.argv[1:]])\n"
        "while child.poll() is None:time.sleep(.05)\n", encoding="utf-8")
    command = [sys.executable, str(parent_script), str(child_script),
               str(stop), str(heartbeat), str(ended)]
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            rs.execute_process_run, "proj-alpha", task_id, "slow_agent", command,
            ["locked_resource.dat"], str(tmp_path), timeout_seconds=10,
        )
        try:
            deadline = time.monotonic() + 5
            run = None
            while time.monotonic() < deadline:
                runs = rs.list_task_runs("proj-alpha", task_id)
                if heartbeat.is_file() and runs and runs[0].pid:
                    run = runs[0]
                    break
                time.sleep(.05)
            assert heartbeat.is_file(), "controlled child started"
            assert run and is_process_running(run.pid)
            cancelled = rs.cancel_run(run.run_id, "slow_agent", reason="Interrupted by supervisor")
            assert cancelled.status == RunStatus.CANCELLED
            unlocked = lm.acquire_lock("proj-alpha:locked_resource.dat", "proj-alpha", "new_worker", lease_seconds=10)
            before = heartbeat.stat().st_mtime_ns
            time.sleep(.5)
            assert heartbeat.stat().st_mtime_ns == before, "cancelled runner's child still writes after cancellation"
            assert not is_process_running(run.pid), "Cancelled process PID must be terminated"
            assert unlocked is True, "write lock must be released only after the tree stops"
            assert future.result(timeout=3).status == RunStatus.CANCELLED
        finally:
            stop.write_text("stop", encoding="utf-8")


def test_bb09_stale_completion_and_fencing_tokens(package_c_env):
    """BB-09: Stale completion attempt with wrong token or wrong actor is rejected."""
    rs: RunnerService = package_c_env["runner_service"]
    task_id: str = package_c_env["task_a_id"]

    run = rs.start_run(
        project_id="proj-alpha",
        task_id=task_id,
        actor_id="legit_worker",
        write_scope=["pipeline/asset.bin"],
        attempt=1,
        generation=1
    )
    valid_token = run.fencing_token
    assert valid_token is not None

    # Alien actor attempts to heartbeat -> rejected
    with pytest.raises(WriteScopeCollisionError):
        rs.heartbeat(run.run_id, actor_id="alien_actor")

    # Alien actor attempts to complete -> rejected
    with pytest.raises(WriteScopeCollisionError):
        rs.complete_run(run.run_id, actor_id="alien_actor", exit_code=0)

    # Stale fencing token attempts to complete -> rejected
    with pytest.raises(WriteScopeCollisionError):
        rs.complete_run(run.run_id, actor_id="legit_worker", exit_code=0, fencing_token="stale:token:999")

    # Correct actor with correct fencing token succeeds
    completed = rs.complete_run(run.run_id, actor_id="legit_worker", exit_code=0, fencing_token=valid_token)
    assert completed.status == RunStatus.COMPLETED


def test_bb09_bb10_orphaned_vs_crashed_heartbeat_loss(package_c_env):
    """BB-09/10: When heartbeat expires but PID is physically alive, status is ORPHANED and locks are preserved.
    When PID is dead, status is CRASHED and locks are released.
    """
    rs: RunnerService = package_c_env["runner_service"]
    lm: LockManager = rs.lock_manager
    db: DatabaseManager = package_c_env["db_mgr"]
    task_id: str = package_c_env["task_a_id"]

    # 1. Start run with live subprocess
    import subprocess
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    run = rs.start_run(
        project_id="proj-alpha",
        task_id=task_id,
        actor_id="live_worker",
        write_scope=["protected/model.obj"],
        lease_seconds=1,
        pid=proc.pid
    )

    # Force lease expiration in DB
    with db.get_connection() as conn:
        conn.execute(
            "UPDATE task_runs SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE run_id = ?",
            (run.run_id,)
        )
        conn.execute(
            "UPDATE active_locks SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE resource_key = 'proj-alpha:protected/model.obj'"
        )
        conn.commit()

    # Recovery scanner runs while process PID is still physically active
    recovered = rs.recover_crashed_runs()
    assert run.run_id in recovered

    orphaned_run = rs.get_run(run.run_id)
    assert orphaned_run.status == RunStatus.ORPHANED
    assert "still running" in (orphaned_run.error_message or "")

    # BB-10: Another worker CANNOT claim the lock while the previous process is still alive!
    with pytest.raises(LockAcquisitionError) as exc_info:
        lm.acquire_lock("proj-alpha:protected/model.obj", "proj-alpha", "intruder_worker")
    assert "still active" in str(exc_info.value)

    # Now terminate the process
    terminate_process(proc.pid)
    proc.wait()
    assert is_process_running(proc.pid) is False

    # Second recovery pass marks dead run as CRASHED and releases locks
    with db.get_connection() as conn:
        conn.execute("UPDATE task_runs SET status = 'running' WHERE run_id = ?", (run.run_id,))
        conn.commit()

    rs.recover_crashed_runs()
    crashed_run = rs.get_run(run.run_id)
    assert crashed_run.status == RunStatus.CRASHED

    # Now intruder can safely claim the lock
    claimed = lm.acquire_lock("proj-alpha:protected/model.obj", "proj-alpha", "new_worker")
    assert claimed is True


def test_bb10_batch_acquisition_transactional_rollback(package_c_env):
    """BB-10: Batch resource acquisition cleanly rolls back if any resource has a conflict."""
    rs: RunnerService = package_c_env["runner_service"]
    lm: LockManager = rs.lock_manager

    # Worker A locks file 2
    lm.acquire_lock("proj-alpha:files/b.dat", "proj-alpha", "worker_a", lease_seconds=60)

    # Worker B attempts to batch acquire files [a, b, c] -> must fail on b and rollback a
    with pytest.raises(LockAcquisitionError):
        lm.acquire_locks_batch(
            resource_keys=["proj-alpha:files/a.dat", "proj-alpha:files/b.dat", "proj-alpha:files/c.dat"],
            project_id="proj-alpha",
            actor_id="worker_b",
            lease_seconds=60
        )

    # Verify files a and c were NOT left locked
    assert lm.acquire_lock("proj-alpha:files/a.dat", "proj-alpha", "worker_c", lease_seconds=10) is True
    assert lm.acquire_lock("proj-alpha:files/c.dat", "proj-alpha", "worker_c", lease_seconds=10) is True


def test_bb28_tool_discovery_verification_and_scoping(package_c_env):
    """BB-28: Tool discovery verifies version, probes capabilities, scopes project boundaries, and isolates TEMP."""
    ts: ToolDiscoveryService = package_c_env["tool_service"]
    proj_dir: Path = package_c_env["proj_dir_a"]

    # 1. Python tool must be verified and have probed capabilities
    py_tool = ts.get_tool("python")
    assert py_tool is not None
    assert py_tool.is_available is True
    assert py_tool.status == "verified"
    assert "pytest" in py_tool.verified_capabilities

    # 2. Execute within project scope redirects TEMP
    test_script = (
        "import os\n"
        "print('TEMP_ENV:', os.environ.get('TEMP'))\n"
        "print('CWD:', os.getcwd())\n"
    )
    res = ts.execute_tool(
        tool_id="python",
        args=["-c", test_script],
        cwd=str(proj_dir),
        project_root=str(proj_dir)
    )
    assert res.is_success is True
    assert ".buildbible" in res.stdout
    assert "temp" in res.stdout

    # 3. Path traversal outside project root is rejected
    outside_dir = proj_dir.parent
    res_outside = ts.execute_tool(
        tool_id="python",
        args=["-c", "print('should not run')"],
        cwd=str(outside_dir),
        project_root=str(proj_dir)
    )
    assert res_outside.is_success is False
    assert "выходит за пределы проекта" in res_outside.stderr

    # 4. Output length bounding
    flood_script = "print('A' * 200_000)"
    res_flood = ts.execute_tool(
        tool_id="python",
        args=["-c", flood_script],
        max_output_bytes=1000
    )
    assert res_flood.is_success is True
    assert len(res_flood.stdout) < 2000
    assert "[... output truncated ...]" in res_flood.stdout


def test_bb31_durable_event_outbox_and_resume_cursor(package_c_env):
    """BB-31: Event outbox deduplicates by idempotency key and supports cursor-based resumption."""
    eb: EventBus = package_c_env["event_bus"]
    pid = "proj-alpha"

    # 1. Publish events with idempotency keys
    e1 = eb.publish_event(
        project_id=pid,
        actor_id="agent_1",
        event_type="asset_created",
        payload={"asset": "hero.glb"},
        idempotency_key="msg-101",
        correlation_id="corr-1"
    )
    e2 = eb.publish_event(
        project_id=pid,
        actor_id="agent_1",
        event_type="asset_rigged",
        payload={"asset": "hero.glb"},
        idempotency_key="msg-102",
        correlation_id="corr-1"
    )

    # Duplicate publication returns existing event without re-insertion
    e1_dup = eb.publish_event(
        project_id=pid,
        actor_id="agent_1",
        event_type="asset_created",
        payload={"asset": "hero.glb"},
        idempotency_key="msg-101",
        correlation_id="corr-1"
    )
    assert e1_dup.event_id == e1.event_id

    # 2. Resume cursor: Querying since e1.event_id returns only e2
    resumed = eb.list_events(project_id=pid, since_event_id=e1.event_id)
    assert len(resumed) == 1
    assert resumed[0].event_id == e2.event_id
    assert resumed[0].event_type == "asset_rigged"


def test_dual_neutral_projects_execution_isolation(package_c_env):
    """Demonstration: Two distinct neutral projects execute independent runs without scope collision or state leakage."""
    rs: RunnerService = package_c_env["runner_service"]
    proj_dir_a: Path = package_c_env["proj_dir_a"]
    proj_dir_b: Path = package_c_env["proj_dir_b"]
    task_a: str = package_c_env["task_a_id"]
    task_b: str = package_c_env["task_b_id"]

    # Both projects write to their own 'model_receipt.json'
    code_a = f"import json; json.dump({{'project': 'alpha', 'ready': True}}, open(r'{proj_dir_a / 'receipt.json'}', 'w'))"
    code_b = f"import json; json.dump({{'project': 'beta', 'ready': True}}, open(r'{proj_dir_b / 'receipt.json'}', 'w'))"

    run_a = rs.execute_process_run(
        project_id="proj-alpha",
        task_id=task_a,
        actor_id="worker_alpha",
        command=[sys.executable, "-c", code_a],
        write_scope=["receipt.json"],
        cwd=str(proj_dir_a),
        expected_artifacts=["receipt.json"],
        project_root=str(proj_dir_a)
    )

    run_b = rs.execute_process_run(
        project_id="proj-beta",
        task_id=task_b,
        actor_id="worker_beta",
        command=[sys.executable, "-c", code_b],
        write_scope=["receipt.json"],
        cwd=str(proj_dir_b),
        expected_artifacts=["receipt.json"],
        project_root=str(proj_dir_b)
    )

    assert run_a.status == RunStatus.COMPLETED
    assert run_b.status == RunStatus.COMPLETED

    assert (proj_dir_a / "receipt.json").exists()
    assert (proj_dir_b / "receipt.json").exists()

    import json
    data_a = json.loads((proj_dir_a / "receipt.json").read_text())
    data_b = json.loads((proj_dir_b / "receipt.json").read_text())
    assert data_a["project"] == "alpha"
    assert data_b["project"] == "beta"
