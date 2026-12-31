"""BB-06: deterministic CAS, safe task writes, and real subprocess contention.

These tests intentionally use separate Python interpreters; a thread-only lock
would not establish the interprocess guarantee required by BuildBible.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from buildbible.core.exceptions import (
    InvalidPathOrIdentifierError,
    OptimisticLockError,
    TaskConflictError,
    TaskRevisionConflictError,
)
from buildbible.core.models import Task
from buildbible.storage.safe_io import atomic_update_file_cas, atomic_write_file_cas
from buildbible.storage.tasks_store import TasksStore


def _child(code: str, *args: object) -> subprocess.Popen[str]:
    env = os.environ.copy()
    source = Path(__file__).resolve().parents[1] / "src"
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(source), env.get("PYTHONPATH", "")) if part
    )
    return subprocess.Popen(
        [sys.executable, "-c", code, *(str(arg) for arg in args)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def _release_when_ready(children: list[subprocess.Popen[str]], ready: list[Path], gate: Path):
    deadline = time.monotonic() + 25
    while not all(p.exists() for p in ready):
        if any(p.poll() is not None for p in children):
            raise AssertionError("Worker failed before entering the contention gate")
        if time.monotonic() > deadline:
            raise AssertionError("Timed out starting subprocess workers")
        time.sleep(0.025)
    gate.touch()


def _collect(children: list[subprocess.Popen[str]]) -> list[tuple[int, str, str]]:
    results = []
    for proc in children:
        out, err = proc.communicate(timeout=30)
        results.append((proc.returncode, out, err))
    return results


def test_cas_requires_exact_old_hash_and_supports_create_only(tmp_path):
    path = tmp_path / "doc.md"
    first = atomic_write_file_cas(path, "one", expected_sha256="")
    assert first == hashlib.sha256(b"one").hexdigest()
    with pytest.raises(OptimisticLockError):
        atomic_write_file_cas(path, "overwrite", expected_sha256="")
    with pytest.raises(OptimisticLockError):
        atomic_write_file_cas(path, "overwrite", expected_sha256="0" * 64)
    assert path.read_bytes() == b"one"

    second = atomic_write_file_cas(path, "two", expected_sha256=first)
    assert second == hashlib.sha256(b"two").hexdigest()
    assert path.read_bytes() == b"two"


def test_cas_has_one_winner_across_separate_processes(tmp_path):
    target = tmp_path / "same.txt"
    target.write_text("base", encoding="utf-8")
    expected = hashlib.sha256(b"base").hexdigest()
    gate = tmp_path / "start"
    ready = [tmp_path / "ready_1", tmp_path / "ready_2"]
    script = """
import sys, time
from pathlib import Path
from buildbible.storage.safe_io import atomic_write_file_cas
from buildbible.core.exceptions import OptimisticLockError
path, start, marker, expected, payload = sys.argv[1:]
Path(marker).touch()
while not Path(start).exists():
    time.sleep(0.01)
try:
    atomic_write_file_cas(Path(path), payload, expected_sha256=expected)
except OptimisticLockError:
    sys.exit(17)
"""
    children = [
        _child(script, target, gate, ready[i], expected, f"writer-{i}")
        for i in range(2)
    ]
    try:
        _release_when_ready(children, ready, gate)
        results = _collect(children)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate()
    assert sorted(code for code, _out, _err in results) == [0, 17], results
    assert target.read_text(encoding="utf-8") in {"writer-0", "writer-1"}
    assert not list(tmp_path.glob(".same.txt.tmp_*"))


def test_markdown_append_keeps_all_parallel_writers_and_crlf(tmp_path):
    path = tmp_path / "TASKS.md"
    path.write_bytes(b"# TASKS\r\n\r\n")
    gate = tmp_path / "start"
    ready = [tmp_path / f"ready_{i}" for i in range(3)]
    script = """
import sys, time
from pathlib import Path
from buildbible.core.models import Task
from buildbible.storage.tasks_store import TasksStore
root, start, marker, worker, count = sys.argv[1:]
Path(marker).touch()
while not Path(start).exists():
    time.sleep(0.01)
store = TasksStore(root)
for i in range(int(count)):
    label = f"W{worker}-{i}"
    store.append_task_to_markdown(Task(id=label, project_id="p", title=label))
"""
    children = [
        _child(script, tmp_path, gate, ready[i], i, 12)
        for i in range(3)
    ]
    try:
        _release_when_ready(children, ready, gate)
        results = _collect(children)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate()
    assert all(code == 0 for code, _out, _err in results), results
    raw = path.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n"), "CRLF must be preserved"
    loaded = TasksStore(str(tmp_path)).load_tasks_from_markdown()
    assert len(loaded) == 36
    assert {task.title for task in loaded} == {
        f"W{worker}-{i}" for worker in range(3) for i in range(12)
    }
    assert not list(tmp_path.glob(".TASKS.md.tmp_*"))


def test_callback_failure_does_not_replace_current_contents(tmp_path):
    path = tmp_path / "doc.bin"
    path.write_bytes(b"original")

    def broken(_previous: bytes | None) -> bytes:
        raise RuntimeError("injected transform failure")

    with pytest.raises(RuntimeError, match="injected"):
        atomic_update_file_cas(path, broken)
    assert path.read_bytes() == b"original"
    assert not list(tmp_path.glob(".doc.bin.tmp_*"))


def test_json_task_revisions_cover_notes_and_preserve_stale_drafts(tmp_path):
    store = TasksStore(str(tmp_path))
    task = Task(id="t1", project_id="p1", title="Shared")
    store.save_task_json(task)
    old_rev = task.block_sha256
    fresh = store.load_tasks("p1")[0]
    stale = fresh.model_copy(deep=True)

    fresh.notes.append({"text": "winner"})
    store.save_task_json(fresh)
    assert fresh.block_sha256 != old_rev
    stale.notes.append({"text": "stale"})
    with pytest.raises(TaskRevisionConflictError) as conflict:
        store.save_task_json(stale)
    assert conflict.value.current_sha256 == fresh.block_sha256
    assert conflict.value.expected_sha256 == old_rev
    assert conflict.value.conflict_draft.startswith(".buildbible/tasks/")

    reloaded = store.load_tasks("p1")[0]
    assert reloaded.notes == [{"text": "winner"}]
    conflicts = list((tmp_path / ".buildbible" / "tasks").glob("t1.conflict.*.json"))
    assert len(conflicts) == 1
    assert json.loads(conflicts[0].read_text(encoding="utf-8"))["notes"] == [
        {"text": "stale"}
    ]


def test_corrupt_json_fails_closed_instead_of_destroying_evidence(tmp_path):
    store = TasksStore(str(tmp_path))
    task = Task(id="t1", project_id="p1", title="Shared")
    store.save_task_json(task)
    target = tmp_path / ".buildbible" / "tasks" / "t1.json"
    target.write_bytes(b'{"broken":')
    with pytest.raises(TaskConflictError, match="corrupt JSON"):
        store.save_task_json(task)
    assert target.read_bytes() == b'{"broken":'


def test_append_rejects_paths_outside_project(tmp_path):
    store = TasksStore(str(tmp_path))
    with pytest.raises(InvalidPathOrIdentifierError):
        store.append_task_to_markdown(
            Task(id="a", project_id="p1", title="Outside"), "../outside.md"
        )
    assert not (tmp_path.parent / "outside.md").exists()


def test_atomic_replace_preserves_existing_posix_permissions(tmp_path):
    target = tmp_path / "script.sh"
    target.write_text("echo old\n", encoding="utf-8")
    if os.name == "posix":
        target.chmod(0o750)
    atomic_write_file_cas(target, "echo new\n")
    if os.name == "posix":
        assert target.stat().st_mode & 0o777 == 0o750
    assert target.read_text(encoding="utf-8") == "echo new\n"


def test_http_stale_task_update_is_conflict_not_success(tmp_path, monkeypatch):
    """The API must never return HTTP 200 for an edit that was only saved as a draft."""
    from fastapi.testclient import TestClient
    from buildbible.server.app import create_app

    app = create_app(tmp_path / "http-conflict.db")
    client = TestClient(
        app, headers={"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}
    )
    root = tmp_path / "project"
    assert client.post(
        "/api/projects",
        json={"id": "proj", "name": "Project", "root_path": str(root)},
    ).status_code == 201

    created = client.post(
        "/api/projects/proj/tasks", json={"title": "Shared task"}
    )
    assert created.status_code == 201
    task_id = created.json()["id"]

    original_save = TasksStore.save_task_json
    interleaved = {"done": False}

    def write_between_read_and_save(store, task):
        if task.id == task_id and not interleaved["done"]:
            interleaved["done"] = True
            other = next(item for item in store.load_tasks("proj") if item.id == task_id)
            other.title = "First writer"
            original_save(store, other)
        return original_save(store, task)

    monkeypatch.setattr(TasksStore, "save_task_json", write_between_read_and_save)
    response = client.post(
        f"/api/projects/proj/tasks/{task_id}/status",
        json={"status": "in_progress", "actor_role": "agent", "actor_id": "worker"},
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error"] == "ConflictError"
    assert detail["conflict_draft"].startswith(".buildbible/tasks/")
    assert (root / detail["conflict_draft"]).is_file()
    assert next(item for item in TasksStore(str(root)).load_tasks("proj") if item.id == task_id).title == "First writer"


def test_new_markdown_and_json_task_share_one_stable_id(tmp_path):
    """BB-04/05: adding one task must not create a second shadow task in the queue."""
    from buildbible.storage.db import DatabaseManager
    from buildbible.storage.project_store import ProjectStore
    from buildbible.services.project_service import ProjectService
    from buildbible.services.task_service import TaskService

    projects = ProjectStore(DatabaseManager(tmp_path / "shared-id.db"))
    roots = ProjectService(projects)
    project_root = tmp_path / "one-project"
    roots.create_project("test-project", "A Project", str(project_root))
    service = TaskService(projects)

    task = service.create_task(
        "test-project", "Fix real bug", acceptance_criteria="Must pass regression test"
    )
    markdown = (project_root / "TASKS.md").read_text(encoding="utf-8")
    assert f"<!-- id:{task.id} -->" in markdown
    scanned = TasksStore(str(project_root)).load_tasks_from_markdown(
        project_id="test-project"
    )
    assert sum(item.id == task.id for item in scanned) == 1
    assert next(item for item in scanned if item.id == task.id).acceptance_criteria == "Must pass regression test"

    loaded = service.list_tasks("test-project")
    assert sum(item.id == task.id for item in loaded) == 1
    assert len(loaded) == len(scanned), "Hybrid queue must not duplicate the new task"
