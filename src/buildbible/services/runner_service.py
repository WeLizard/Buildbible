"""Execution runner service managing runs, write scope boundaries, leases, process execution, and crash recovery."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional, Dict, Any

from ..core.models import TaskRun, RunStatus, utc_now
from ..core.exceptions import (
    RunNotFoundError,
    WriteScopeCollisionError,
    LockAcquisitionError
)
from ..core.process_utils import is_process_running
from ..onboarding.proctree import Tree, tree_gone
from ..storage.db import DatabaseManager
from ..storage.lock_manager import LockManager
from .task_service import TaskService


class _Execution:
    """Only the interpreter which spawned a tree can use its handles."""
    def __init__(self):
        self.name = "bb-run-" + uuid.uuid4().hex
        self.lock = threading.RLock()
        self.tree: Optional[Tree] = None

    def stop(self):
        if self.tree is None:
            return
        try:
            if self.tree.kill(grace=1.0):
                self.tree.close()
                self.tree = None
                return
        except OSError as exc:
            raise WriteScopeCollisionError(f"Cannot confirm stop of tree {self.tree.pid}: {exc}") from exc
        raise WriteScopeCollisionError(f"Cannot confirm stop of tree {self.tree.pid}; locks retained")


# The API and a worker can have different service instances for the same database.
_executions = {}
_registry_lock = threading.Lock()


class RunnerService:
    def __init__(self, db_manager: DatabaseManager, task_service: TaskService):
        self.db_manager = db_manager
        self.lock_manager = LockManager(db_manager)
        self.task_service = task_service

    def _key(self, run):
        return os.getpid(), self.db_manager.db_path.resolve(), run.run_id, run.fencing_token

    def _owner(self, run):
        with _registry_lock:
            return _executions.get(self._key(run))

    def _forget(self, run):
        with _registry_lock:
            _executions.pop(self._key(run), None)

    def _normalize_scope_item(self, project_id: str, item: str) -> str:
        clean = item.strip().replace("\\", "/").strip("/")
        return f"{project_id}:{clean}"

    def start_run(
        self,
        project_id: str,
        task_id: str,
        actor_id: str,
        write_scope: Optional[List[str]] = None,
        lease_seconds: int = 60,
        stage_id: Optional[str] = None,
        command: Optional[List[str]] = None,
        attempt: int = 1,
        generation: int = 1,
        pid: Optional[int] = None,
        fencing_token: Optional[str] = None,
        extensions: Optional[Dict[str, Any]] = None,
        *, _execution: Optional[_Execution] = None,
    ) -> TaskRun:
        """Starts an execution run, acquiring exclusive locks on declared write scope with fencing tokens."""
        scope = write_scope or []
        now = utc_now()
        expires_at = now + timedelta(seconds=lease_seconds)
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        cmd = command or []
        token = fencing_token or f"{run_id}:{attempt}:{generation}:{uuid.uuid4().hex[:6]}"

        tree = _execution.name if _execution else None
        receipt = {"tree": tree, "supervisor": os.getpid()} if tree else {}
        run = TaskRun(
            run_id=run_id,
            project_id=project_id,
            task_id=task_id,
            stage_id=stage_id,
            actor_id=actor_id,
            generation=generation,
            attempt=attempt,
            fencing_token=token,
            pid=pid,
            command=cmd,
            process_receipt=receipt,
            status=RunStatus.RUNNING,
            write_scope=scope,
            lease_seconds=lease_seconds,
            lease_expires_at=expires_at,
            started_at=now,
            extensions=extensions or {}
        )

        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self.lock_manager.acquire_in(
                    conn, [self._normalize_scope_item(project_id, item) for item in scope],
                    project_id, actor_id, lease_seconds,
                    {"run_id": run_id, "task_id": task_id, "attempt": attempt, "generation": generation,
                     "fencing_token": token, "pid": pid, "tree": tree},
                )
            except LockAcquisitionError as ex:
                raise WriteScopeCollisionError(f"Cannot start run: write scope conflict on '{ex}'") from ex
            conn.execute(
                """
                INSERT INTO task_runs (
                    run_id, project_id, task_id, stage_id, actor_id, generation,
                    attempt, fencing_token, pid, command_json, process_receipt_json,
                    status, write_scope_json, lease_expires_at, started_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id, run.project_id, run.task_id, run.stage_id, run.actor_id,
                    run.generation, run.attempt, run.fencing_token, run.pid,
                    json.dumps(run.command), json.dumps(run.process_receipt),
                    run.status.value, json.dumps(run.write_scope),
                    run.lease_expires_at.isoformat(), run.started_at.isoformat()
                )
            )
            # Record run_started event with idempotency key
            conn.execute(
                """
                INSERT INTO events (
                    project_id, actor_id, event_type, payload_json,
                    idempotency_key, correlation_id, task_id, run_id
                )
                VALUES (?, ?, 'run_started', ?, ?, ?, ?, ?)
                """,
                (
                    project_id, actor_id, json.dumps({
                        "run_id": run.run_id,
                        "task_id": task_id,
                        "stage_id": stage_id,
                        "write_scope": scope,
                        "attempt": attempt,
                        "fencing_token": token
                    }),
                    f"start:{run.run_id}", run.run_id, task_id, run.run_id
                )
            )
            if _execution:
                with _registry_lock:
                    _executions[self._key(run)] = _execution
            try:
                conn.commit()
            except BaseException:
                if _execution:
                    self._forget(run)
                raise

        return run

    def update_run_process(self, run_id: str, pid: int, command: Optional[List[str]] = None) -> None:
        """A PID is an observation, never authority to signal the process."""
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self.get_run(run_id)
            if (run.status != RunStatus.RUNNING or run.process_receipt.get("tree")
                    or (run.pid is not None and run.pid != pid and is_process_running(run.pid))):
                raise WriteScopeCollisionError("Cannot replace the process of this run")
            conn.execute("UPDATE task_runs SET pid = ?, command_json = ? WHERE run_id = ?",
                         (pid, json.dumps(run.command if command is None else command), run_id))
            for key, meta in self.lock_manager.run_locks(conn, run_id, run.actor_id):
                meta["pid"] = pid
                conn.execute("UPDATE active_locks SET metadata_json = ? WHERE resource_key = ?",
                             (json.dumps(meta), key))
            conn.commit()

    def heartbeat(
        self,
        run_id: str,
        actor_id: str,
        additional_seconds: int = 60,
        fencing_token: Optional[str] = None
    ) -> TaskRun:
        """Renews heartbeat and lease for run and all associated write locks with ownership and fencing verification."""
        run = self.get_run(run_id)
        if run.actor_id != actor_id:
            raise WriteScopeCollisionError(f"Actor '{actor_id}' does not own run '{run_id}'")
        if run.status != RunStatus.RUNNING:
            raise WriteScopeCollisionError(f"Run '{run_id}' is not active ({run.status.value})")
        if fencing_token and run.fencing_token and fencing_token != run.fencing_token:
            raise WriteScopeCollisionError(f"Fencing token mismatch for run '{run_id}'")

        now = utc_now()
        new_expires = now + timedelta(seconds=additional_seconds)

        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("UPDATE task_runs SET lease_expires_at = ? WHERE run_id = ? AND status = 'running'",
                               (new_expires.isoformat(), run_id))
            locks = list(self.lock_manager.run_locks(conn, run_id, actor_id))
            if not row.rowcount or len(locks) != len(set(run.write_scope)):
                raise WriteScopeCollisionError(f"Run '{run_id}' no longer owns its scope")
            for key, _ in locks:
                conn.execute("UPDATE active_locks SET lease_expires_at = ? WHERE resource_key = ?",
                             (new_expires.isoformat(), key))
            conn.commit()

        run.lease_expires_at = new_expires
        return run

    def complete_run(
        self,
        run_id: str,
        actor_id: str,
        exit_code: int = 0,
        result_summary: str = "",
        artifacts: Optional[List[str]] = None,
        fencing_token: Optional[str] = None,
        process_receipt: Optional[Dict[str, Any]] = None,
        project_root: Optional[str] = None,
        verify_artifacts_exist: bool = False,
        *, _execution: Optional[_Execution] = None, timed_out: bool = False,
    ) -> TaskRun:
        """Finishes run, records outcome/artifacts, releases locks, and updates stage if applicable.
        Publication of results is idempotent and strictly verifies ownership and fencing tokens.
        """
        run = self.get_run(run_id)

        # 1. Verify actor ownership
        if run.actor_id != actor_id:
            raise WriteScopeCollisionError(f"Actor '{actor_id}' does not own run '{run_id}'")

        # 2. Idempotency: if already completed, return existing run without duplicating events
        if run.status == RunStatus.COMPLETED:
            return run

        # 3. Verify active status
        if run.status != RunStatus.RUNNING:
            raise WriteScopeCollisionError(f"Run '{run_id}' cannot be completed because status is {run.status.value}")

        # 4. Verify fencing token
        if fencing_token and run.fencing_token and fencing_token != run.fencing_token:
            raise WriteScopeCollisionError(f"Fencing token mismatch for run '{run_id}'")

        if run.process_receipt.get("tree") and (
            _execution is None or self._owner(run) is not _execution or _execution.tree is not None
        ):
            raise WriteScopeCollisionError(f"Owned process tree of run '{run_id}' has not stopped")

        arts = artifacts or []
        receipt = process_receipt or run.process_receipt or {}

        # 5. Check artifact existence if verification is requested or project root is provided
        if exit_code == 0 and arts and verify_artifacts_exist:
            root_p = Path(project_root) if project_root else None
            for art in arts:
                target_p = root_p / art if root_p else Path(art)
                if not target_p.exists():
                    exit_code = 1
                    result_summary = f"Artifact verification failed: artifact '{art}' not found on disk"
                    break

        now = utc_now()
        final_status = (RunStatus.TIMED_OUT if timed_out else
                        RunStatus.COMPLETED if exit_code == 0 else RunStatus.FAILED)
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # An observation can arrive during artifact checks. Check it inside
            # the same transaction that will publish the result and unlock.
            if _execution is None:
                row = conn.execute("SELECT pid FROM task_runs WHERE run_id = ? AND status = 'running'",
                                   (run_id,)).fetchone()
                if row and row["pid"] is not None and is_process_running(row["pid"]):
                    raise WriteScopeCollisionError("Observed process is still running; locks retained")
            updated = conn.execute(
                """
                UPDATE task_runs
                SET status = ?, ended_at = ?, exit_code = ?, result_summary = ?,
                    artifacts_json = ?, process_receipt_json = ?
                WHERE run_id = ? AND status = 'running'
                """,
                (
                    final_status.value, now.isoformat(), exit_code, result_summary,
                    json.dumps(arts), json.dumps(receipt), run_id
                )
            )
            if not updated.rowcount:
                return self.get_run(run_id)
            self.lock_manager.release_run(conn, run_id, actor_id)
            # Record checkpoint
            chk_id = f"chk-{uuid.uuid4().hex[:8]}"
            conn.execute(
                """
                INSERT INTO checkpoints (checkpoint_id, run_id, task_id, summary, artifacts_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (chk_id, run_id, run.task_id, result_summary or f"Run {final_status.value}", json.dumps(arts))
            )
            # Record event with idempotency key
            conn.execute(
                """
                INSERT INTO events (
                    project_id, actor_id, event_type, payload_json,
                    idempotency_key, correlation_id, task_id, run_id
                )
                VALUES (?, ?, 'run_completed', ?, ?, ?, ?, ?)
                """,
                (
                    run.project_id, actor_id, json.dumps({
                        "run_id": run_id,
                        "exit_code": exit_code,
                        "status": final_status.value,
                        "artifacts": arts,
                        "fencing_token": run.fencing_token
                    }),
                    f"complete:{run_id}", run_id, run.task_id, run_id
                )
            )
            conn.commit()

        # 7. Update stage evidence if run succeeded
        if exit_code == 0 and run.stage_id:
            try:
                self.task_service.update_stage(
                    project_id=run.project_id,
                    task_id=run.task_id,
                    stage_id=run.stage_id,
                    is_completed=True,
                    evidence_summary=result_summary or f"Run {run_id} completed"
                )
            except Exception:
                pass

        run.status = final_status
        run.ended_at = now
        run.exit_code = exit_code
        run.result_summary = result_summary
        run.artifacts = arts
        run.process_receipt = receipt
        return run

    def cancel_run(self, run_id: str, actor_id: str, reason: str = "Run cancelled") -> TaskRun:
        """Cancels an active run, terminates any running process, and releases write locks."""
        run = self.get_run(run_id)
        if run.actor_id != actor_id:
            raise WriteScopeCollisionError(f"Actor '{actor_id}' does not own run '{run_id}'")

        if run.status != RunStatus.RUNNING:
            return run
        owner = self._owner(run)
        if owner:
            with owner.lock:
                run = self.get_run(run_id)
                if run.status != RunStatus.RUNNING:
                    return run
                if owner.name != run.process_receipt.get("tree"):
                    raise WriteScopeCollisionError("Process ownership changed")
                owner.stop()
                stopped = self._cancel(run, reason)
                self._forget(run)
                return stopped
        return self._cancel(run, reason)

    def _cancel(self, run, reason):
        run_id, actor_id = run.run_id, run.actor_id
        now = utc_now()
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self.get_run(run_id)
            if current.status != RunStatus.RUNNING:
                return current
            if (current.pid is not None or current.process_receipt.get("tree")) and not self._owner(current):
                raise WriteScopeCollisionError(f"No owned process tree for PID {current.pid}; locks retained")
            conn.execute("UPDATE task_runs SET status = 'cancelled', ended_at = ?, error_message = ? WHERE run_id = ?",
                         (now.isoformat(), reason, run_id))
            self.lock_manager.release_run(conn, run_id, actor_id)
            # Record cancellation event
            conn.execute(
                """
                INSERT INTO events (
                    project_id, actor_id, event_type, payload_json,
                    idempotency_key, correlation_id, task_id, run_id
                )
                VALUES (?, ?, 'run_cancelled', ?, ?, ?, ?, ?)
                """,
                (
                    run.project_id, actor_id, json.dumps({
                        "run_id": run_id,
                        "reason": reason
                    }),
                    f"cancel:{run_id}", run_id, run.task_id, run_id
                )
            )
            conn.commit()

        run.status = RunStatus.CANCELLED
        run.ended_at = now
        run.error_message = reason
        return run

    def execute_process_run(
        self,
        project_id: str,
        task_id: str,
        actor_id: str,
        command: List[str],
        write_scope: Optional[List[str]] = None,
        cwd: Optional[str] = None,
        timeout_seconds: int = 30,
        lease_seconds: int = 60,
        stage_id: Optional[str] = None,
        expected_artifacts: Optional[List[str]] = None,
        project_root: Optional[str] = None,
    ) -> TaskRun:
        """Executes a real deterministic process within runner lifecycle, tracking PID and output receipts."""
        owner = _Execution()
        work_dir = cwd or project_root or "."
        env = os.environ.copy()
        if project_root:
            tmp_dir = Path(project_root) / ".buildbible" / "temp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            env["TEMP"] = env["TMP"] = str(tmp_dir)

        # Pipes held open by children can block communicate() even after the
        # leader exits. Capture to private files, reading only bounded previews.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            with owner.lock:
                run = self.start_run(project_id, task_id, actor_id, write_scope, lease_seconds,
                                     stage_id, command, _execution=owner)
            started = time.monotonic()
            deadline = started + timeout_seconds
            timed_out = False
            error = None
            try:
                with owner.lock:
                    if self._owner(run) is not owner:
                        return self.get_run(run.run_id)
                    tree = owner.tree = Tree(command, work_dir, env, ownership=owner.name, stdout=out, stderr=err)
                    run.pid = tree.pid
                    with self.db_manager.get_connection() as conn:
                        conn.execute("UPDATE task_runs SET pid = ? WHERE run_id = ?", (tree.pid, run.run_id))
                        conn.commit()
                while True:
                    with owner.lock:
                        if owner.tree is None or tree.finished():
                            break
                    if time.monotonic() >= deadline:
                        timed_out = True
                        break
                    time.sleep(0.025)
            except BaseException as exc:
                error = exc
            with owner.lock:
                if self._owner(run) is not owner:
                    return self.get_run(run.run_id)  # cancellation has already committed
                # A normal leader exit can leave writers too. No terminal state
                # or release if the OS cannot account for the remainder.
                owner.stop()
                exit_code = -1 if error else -2 if timed_out else tree.proc.returncode
                out.seek(0)
                err.seek(0)
                stdout = out.read(8000).decode("utf-8", "replace")[:2000]
                stderr = err.read(8000).decode("utf-8", "replace")[:2000]
                if timed_out:
                    stderr = f"Process timed out after {timeout_seconds}s"
                if error:
                    stderr = str(error)
                hashes = {}
                try:
                    for art in expected_artifacts or []:
                        path = Path(project_root or work_dir) / art
                        if path.is_file():
                            hashes[art] = hashlib.sha256(path.read_bytes()).hexdigest()
                except OSError as exc:
                    stderr = str(exc)
                    if exit_code == 0:
                        exit_code = 1
                missing = [a for a in expected_artifacts or [] if a not in hashes]
                if exit_code == 0 and missing:
                    exit_code = 1
                    stderr = f"Process exited with code 0 but missing expected artifacts: {missing}"
                summary = (stderr if exit_code and stderr else stdout or f"Process completed with exit code {exit_code}")
                receipt = {
                    "command": command, "pid": run.pid, "exit_code": exit_code,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "stdout_preview": stdout, "stderr_preview": stderr[:2000], "artifact_hashes": hashes,
                }
                result = self.complete_run(
                    run.run_id, actor_id, exit_code, summary.strip().splitlines()[-1] if summary.strip() else "",
                    list(hashes), run.fencing_token, receipt, _execution=owner, timed_out=timed_out,
                )
                self._forget(run)
                if error and not isinstance(error, Exception):
                    raise error
                return result

    def recover_crashed_runs(self) -> List[str]:
        """Expired leases cannot supersede a live or unaccounted-for tree."""
        now = utc_now()
        recovered_run_ids = []
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT * FROM task_runs WHERE status IN ('running', 'orphaned')").fetchall()
            for r in rows:
                expires = datetime.fromisoformat(r["lease_expires_at"])
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=timezone.utc)
                if expires >= now:
                    continue
                run_id, pid = r["run_id"], r["pid"]
                receipt = json.loads(r["process_receipt_json"] or "{}")
                if receipt.get("tree"):
                    if self._owner(self.get_run(run_id)):
                        continue  # locally supervised; cancellation remains possible
                    if is_process_running(receipt["supervisor"]):
                        continue  # another interpreter can still be writing its result
                    uncertain = not tree_gone(pid, receipt["tree"])
                else:
                    uncertain = pid and is_process_running(pid)
                if uncertain:
                    if r["status"] == "running":
                        conn.execute(
                            "UPDATE task_runs SET status = 'orphaned', error_message = ? WHERE run_id = ?",
                            ("Heartbeat lease expired; process still running or tree unknown; locks retained", run_id),
                        )
                        recovered_run_ids.append(run_id)
                else:
                    self.lock_manager.release_run(conn, run_id, r["actor_id"])
                    conn.execute(
                        """
                        UPDATE task_runs
                        SET status = 'crashed', ended_at = ?, error_message = 'Heartbeat lease expired without clean completion'
                        WHERE run_id = ?
                        """,
                        (now.isoformat(), run_id)
                    )
                    # Add recovery checkpoint
                    chk_id = f"chk-rec-{uuid.uuid4().hex[:6]}"
                    conn.execute(
                        """
                        INSERT INTO checkpoints (checkpoint_id, run_id, task_id, summary, blockers, next_action)
                        VALUES (?, ?, ?, 'Автоматическое восстановление после падения процесса', 'Истечение аренды heartbeat', 'Повторный запуск задачи')
                        """,
                        (chk_id, run_id, r["task_id"])
                    )
                    recovered_run_ids.append(run_id)

            conn.commit()
        return recovered_run_ids

    def get_run(self, run_id: str) -> TaskRun:
        with self.db_manager.get_connection() as conn:
            cur = conn.execute("SELECT * FROM task_runs WHERE run_id = ?", (run_id,))
            row = cur.fetchone()
            if not row:
                raise RunNotFoundError(f"Run '{run_id}' not found")

            keys = row.keys()
            return TaskRun(
                run_id=row["run_id"],
                project_id=row["project_id"],
                task_id=row["task_id"],
                stage_id=row["stage_id"],
                actor_id=row["actor_id"],
                generation=row["generation"],
                attempt=row["attempt"] if "attempt" in keys and row["attempt"] is not None else 1,
                fencing_token=row["fencing_token"] if "fencing_token" in keys else None,
                pid=row["pid"] if "pid" in keys else None,
                command=json.loads(row["command_json"]) if "command_json" in keys and row["command_json"] else [],
                process_receipt=json.loads(row["process_receipt_json"]) if "process_receipt_json" in keys and row["process_receipt_json"] else {},
                status=RunStatus(row["status"]),
                write_scope=json.loads(row["write_scope_json"] or "[]"),
                lease_expires_at=datetime.fromisoformat(row["lease_expires_at"]),
                started_at=datetime.fromisoformat(row["started_at"]),
                ended_at=datetime.fromisoformat(row["ended_at"]) if row["ended_at"] else None,
                exit_code=row["exit_code"],
                result_summary=row["result_summary"],
                artifacts=json.loads(row["artifacts_json"] or "[]"),
                error_message=row["error_message"]
            )

    def list_task_runs(self, project_id: str, task_id: str) -> List[TaskRun]:
        with self.db_manager.get_connection() as conn:
            cur = conn.execute(
                "SELECT * FROM task_runs WHERE project_id = ? AND task_id = ? ORDER BY started_at DESC",
                (project_id, task_id)
            )
            rows = cur.fetchall()
            runs = []
            for row in rows:
                keys = row.keys()
                runs.append(TaskRun(
                    run_id=row["run_id"],
                    project_id=row["project_id"],
                    task_id=row["task_id"],
                    stage_id=row["stage_id"],
                    actor_id=row["actor_id"],
                    generation=row["generation"],
                    attempt=row["attempt"] if "attempt" in keys and row["attempt"] is not None else 1,
                    fencing_token=row["fencing_token"] if "fencing_token" in keys else None,
                    pid=row["pid"] if "pid" in keys else None,
                    command=json.loads(row["command_json"]) if "command_json" in keys and row["command_json"] else [],
                    process_receipt=json.loads(row["process_receipt_json"]) if "process_receipt_json" in keys and row["process_receipt_json"] else {},
                    status=RunStatus(row["status"]),
                    write_scope=json.loads(row["write_scope_json"] or "[]"),
                    lease_expires_at=datetime.fromisoformat(row["lease_expires_at"]),
                    started_at=datetime.fromisoformat(row["started_at"]),
                    ended_at=datetime.fromisoformat(row["ended_at"]) if row["ended_at"] else None,
                    exit_code=row["exit_code"],
                    result_summary=row["result_summary"],
                    artifacts=json.loads(row["artifacts_json"] or "[]"),
                    error_message=row["error_message"]
                ))
            return runs
