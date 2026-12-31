"""Process-tree cancellation and write-lock integration contracts."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import owner_client

from buildbible.core.exceptions import LockAcquisitionError, WriteScopeCollisionError
from buildbible.core.models import RunStatus, Stage
from buildbible.core.process_utils import is_process_running
from buildbible.onboarding.proctree import Tree, run_output, stay_responsive
from buildbible.server.app import create_app
from buildbible.services.project_service import ProjectService
from buildbible.services.runner_service import RunnerService
from buildbible.services.task_service import TaskService
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore


@pytest.fixture
def process_runners(tmp_path):
    db_path = tmp_path / "runs.sqlite"
    db = DatabaseManager(db_path)
    projects = ProjectService(ProjectStore(db))
    tasks = TaskService(ProjectStore(db))
    projects.create_project(project_id="p", name="Process tree test", root_path=str(tmp_path / "project"))
    task = tasks.create_task(project_id="p", title="Run", stages=[Stage(stage_id="s", title="Run", weight=1)])
    app = create_app(db_path=db_path)
    api = owner_client(app)
    yield RunnerService(db, tasks), api, task.id
    api.close()


def _wait_for(path: Path, timeout: float = 5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.02)
    pytest.fail(f"process did not create {path.name}")


def _command(code: str, *args):
    return [sys.executable, "-c", code, *(str(arg) for arg in args)]


def _published(runner, task_id):
    # A worker can touch its first file before the PID transaction commits.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        runs = runner.list_task_runs("p", task_id)
        if runs and runs[0].pid:
            return runs[0]
        time.sleep(.02)
    pytest.fail("runner did not publish the PID")


def test_api_cancel_owned_tree_stops_child_before_releasing_lock(process_runners, tmp_path):
    owner, api, task_id = process_runners
    second = RunnerService(owner.db_manager, owner.task_service)
    beat = tmp_path / "beat"
    child = ("import os,pathlib,sys,time; p=pathlib.Path(sys.argv[1]); end=time.monotonic()+12\n"
             "p.with_suffix('.pid').write_text(str(os.getpid()))\n"
             "while time.monotonic()<end: p.write_text(str(time.monotonic_ns())); time.sleep(.04)")
    parent = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',*sys.argv[1:]]); time.sleep(15)"
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(second.execute_process_run, "p", task_id, "worker", _command(parent, child, beat),
                             ["out.dat"], str(tmp_path), 12, 60)
        _wait_for(beat)
        run = _published(second, task_id)
        child_pid = int(beat.with_suffix(".pid").read_text())
        assert is_process_running(child_pid)
        response = api.post(f"/api/runs/{run.run_id}/cancel", json={"actor_id": "worker"})
        assert response.status_code == 200
        assert response.json()["status"] == RunStatus.CANCELLED.value
        assert not is_process_running(child_pid)
        assert not is_process_running(run.pid)
        stamp = beat.stat().st_mtime_ns
        time.sleep(.15)
        assert beat.stat().st_mtime_ns == stamp
        assert owner.lock_manager.acquire_lock("p:out.dat", "p", "next", lease_seconds=5)
        assert future.result(timeout=5).status == RunStatus.CANCELLED


def test_observed_pid_is_not_owned_or_cancelled(process_runners, tmp_path):
    runner, _, task_id = process_runners
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    try:
        run = runner.start_run("p", task_id, "worker", ["out.dat"], pid=proc.pid)
        runner.update_run_process(run.run_id, proc.pid)
        with pytest.raises(WriteScopeCollisionError):
            runner.cancel_run(run.run_id, "worker")
        with pytest.raises(WriteScopeCollisionError):
            runner.complete_run(run.run_id, "worker")
        with pytest.raises(WriteScopeCollisionError):
            runner.update_run_process(run.run_id, os.getpid())
        with pytest.raises(WriteScopeCollisionError):
            runner.start_run("p", task_id, "worker", ["out.dat"])
        assert not runner.lock_manager.release_lock("p:out.dat", "worker", run.run_id)
        assert proc.poll() is None
        with pytest.raises(WriteScopeCollisionError):
            runner.start_run("p", task_id, "next", ["out.dat"], lease_seconds=5)
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    assert runner.complete_run(run.run_id, "worker").status == RunStatus.COMPLETED


def test_probe_timeout_stops_worker_after_leader_exit(tmp_path):
    child = ("import os,pathlib,signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
             "pathlib.Path('worker').write_text(str(os.getpid())); time.sleep(8)")
    parent = "import subprocess,sys; subprocess.Popen([sys.executable,'-c',sys.argv[1]])"
    assert run_output(_command(parent, child), timeout=1.5, cwd=str(tmp_path)) is None
    worker, deadline = int((tmp_path / "worker").read_text()), time.monotonic() + 3  # left alone it would live for 8 seconds
    while is_process_running(worker) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not is_process_running(worker)


def test_complete_cancel_race_has_one_terminal_result_and_unlocks_once(process_runners):
    runner, _, task_id = process_runners
    run = runner.start_run("p", task_id, "worker", ["out.dat"])
    barrier = threading.Barrier(2)

    def finish():
        barrier.wait()
        return runner.complete_run(run.run_id, "worker", exit_code=0)

    def cancel():
        barrier.wait()
        return runner.cancel_run(run.run_id, "worker")

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(action) for action in (finish, cancel)]
        results = []
        for future in outcomes:
            try:
                results.append(future.result(timeout=5).status)
            except WriteScopeCollisionError:
                pass

    stored = runner.get_run(run.run_id)
    assert stored.status in (RunStatus.COMPLETED, RunStatus.CANCELLED)
    assert results and set(results) == {stored.status}
    assert runner.lock_manager.acquire_lock("p:out.dat", "p", "next", lease_seconds=5)


def test_execute_timeout_reports_timed_out_and_releases_after_tree_stop(process_runners, tmp_path):
    runner, _, task_id = process_runners
    beat = tmp_path / "timeout"
    child = ("import sys,time,pathlib; end=time.monotonic()+8; p=pathlib.Path(sys.argv[1])\n"
             "while time.monotonic()<end: p.write_text('tick'); time.sleep(.04)")
    parent = "import sys,subprocess,time; subprocess.Popen([sys.executable,'-c',*sys.argv[1:]]); time.sleep(9)"
    run = runner.execute_process_run("p", task_id, "worker", _command(parent, child, beat),
                                     ["out.dat"], str(tmp_path), timeout_seconds=1.5)
    stamp = beat.stat().st_mtime_ns
    time.sleep(.18)
    assert beat.stat().st_mtime_ns == stamp
    assert run.status == RunStatus.TIMED_OUT
    assert runner.lock_manager.acquire_lock("p:out.dat", "p", "next", lease_seconds=5)


def test_tree_kill_waits_for_child_after_leader_exits(tmp_path):
    beat = tmp_path / "beat"
    child = ("import pathlib,sys,time,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
             "p=pathlib.Path(sys.argv[1]); end=time.monotonic()+12\n"
             "while time.monotonic()<end: p.write_text(str(time.monotonic_ns())); time.sleep(.03)")
    parent = "import subprocess,sys; subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]])"
    tree = Tree(_command(parent, child, beat), str(tmp_path), dict(os.environ), ownership=uuid.uuid4().hex,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_for(beat)
        assert tree.kill(grace=0.1) is True
        stamp = beat.stat().st_mtime_ns
        time.sleep(.12)
        assert beat.stat().st_mtime_ns == stamp
    finally:
        tree.kill(grace=0.1)
        tree.close()


def test_success_waits_for_the_last_writer(process_runners, tmp_path):
    runner, _, task_id = process_runners
    script = "import pathlib,time; time.sleep(.25); pathlib.Path('done').write_text('ok')"
    command = _command("import subprocess,sys; subprocess.Popen([sys.executable,'-c',sys.argv[1]])", script)
    run = runner.execute_process_run("p", task_id, "worker", command, ["out"], str(tmp_path),
                                     timeout_seconds=5, expected_artifacts=["done"])
    assert run.status == RunStatus.COMPLETED
    assert run.artifacts == ["done"]
    assert runner.lock_manager.acquire_lock("p:out", "p", "next")


def test_exit_not_reaped_by_liveness_probe():
    code = 259 if os.name == "nt" else 17
    proc = subprocess.Popen(_command(f"raise SystemExit({code})"))
    try:
        until = time.monotonic() + 4
        while is_process_running(proc.pid) and time.monotonic() < until:
            time.sleep(.02)
        assert not is_process_running(proc.pid)
    finally:
        assert proc.wait(timeout=4) == code


@pytest.mark.requires_windows
def test_no_job_no_start(process_runners, tmp_path, monkeypatch):
    runner, _, task_id = process_runners
    marker = tmp_path / "must-not-run"
    monkeypatch.setattr(Tree, "_make_job", staticmethod(lambda name: None))
    run = runner.execute_process_run("p", task_id, "worker",
                                     _command("import pathlib,sys; pathlib.Path(sys.argv[1]).touch()", marker),
                                     ["out"], str(tmp_path))
    assert run.status == RunStatus.FAILED
    assert not marker.exists()
    assert runner.lock_manager.acquire_lock("p:out", "p", "next")


def test_unconfirmed_stop_retains_expired_scope_and_can_retry(process_runners, tmp_path, monkeypatch):
    runner, _, task_id = process_runners
    beat = tmp_path / "ready"
    cmd = _command("import pathlib,sys,time; pathlib.Path(sys.argv[1]).touch(); time.sleep(8)", beat)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runner.execute_process_run, "p", task_id, "worker", cmd, ["out"], str(tmp_path), 6, 0)
        _wait_for(beat)
        run = _published(runner, task_id)
        with monkeypatch.context() as patch:
            patch.setattr(Tree, "kill", lambda *_a, **_kw: False)
            with pytest.raises(WriteScopeCollisionError, match=str(run.pid)):
                runner.cancel_run(run.run_id, "worker")
            with pytest.raises(WriteScopeCollisionError):
                runner.complete_run(run.run_id, "worker")
            with pytest.raises(WriteScopeCollisionError):
                runner.update_run_process(run.run_id, os.getpid())
            assert not runner.recover_crashed_runs()
            assert runner.get_run(run.run_id).status == RunStatus.RUNNING
            assert not runner.lock_manager.release_lock("p:out", "worker", run.run_id)
            for actor in ("worker", "other"):
                with pytest.raises(LockAcquisitionError):
                    runner.lock_manager.acquire_lock("p:out/part", "p", actor)
            assert runner.lock_manager.acquire_lock("p:unrelated", "p", "other")
        assert runner.cancel_run(run.run_id, "worker").status == RunStatus.CANCELLED
        assert future.result(timeout=3).status == RunStatus.CANCELLED
        assert runner.lock_manager.acquire_lock("p:out", "p", "next")


def test_lost_owner_never_signals_a_reused_pid(process_runners, monkeypatch, request):
    from buildbible.services import runner_service

    runner, _, task_id = process_runners
    other = subprocess.Popen(_command("import time; time.sleep(8)"))
    request.addfinalizer(lambda: (other.terminate(), other.wait(timeout=3)))
    run = runner.start_run("p", task_id, "old", ["out"], lease_seconds=0, pid=other.pid)
    # Simulate the durable record surviving an interpreter crash.
    with runner.db_manager.get_connection() as conn:
        conn.execute("""UPDATE task_runs SET process_receipt_json = '{"tree":"old","supervisor":-1}'""")
        conn.execute("""UPDATE active_locks SET metadata_json = json_set(metadata_json, '$.tree', 'old')""")
        conn.commit()
    with pytest.raises(WriteScopeCollisionError):
        runner.cancel_run(run.run_id, "old")
    monkeypatch.setattr(runner_service, "tree_gone", lambda *_: False)
    assert runner.recover_crashed_runs() == [run.run_id]
    assert runner.get_run(run.run_id).status == RunStatus.ORPHANED
    with pytest.raises(LockAcquisitionError):
        runner.lock_manager.acquire_lock("p:out", "p", "new")
    monkeypatch.setattr(runner_service, "tree_gone", lambda *_: True)
    assert runner.recover_crashed_runs() == [run.run_id]
    assert runner.get_run(run.run_id).status == RunStatus.CRASHED
    assert other.poll() is None
    assert runner.lock_manager.acquire_lock("p:out", "p", "new")


def test_recover_after_real_supervisor_loss(process_runners, tmp_path):
    """Only our temporary supervisor exits abruptly. Its worker self-stops on POSIX."""
    runner, _, task_id = process_runners
    ready, stop = tmp_path / "ready", tmp_path / "stop"
    worker = (
        "import pathlib,sys,time; ready,stop=map(pathlib.Path,sys.argv[1:]); "
        "ready.touch(); end=time.monotonic()+12\n"
        "while not stop.exists() and time.monotonic()<end: time.sleep(.03)"
    )
    supervisor = """
import os, sys, threading, time
from pathlib import Path
from buildbible.services.runner_service import RunnerService
from buildbible.storage.db import DatabaseManager
def crash():
    while not Path("crash").exists():
        time.sleep(.02)
    os._exit(22)
threading.Thread(target=crash, daemon=True).start()
RunnerService(DatabaseManager(Path(sys.argv[1])), None).execute_process_run(
    "p", sys.argv[2], "gone", [sys.executable, "-c", *sys.argv[3:]], ["out"], timeout_seconds=15, lease_seconds=0)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    proc = subprocess.Popen(_command(supervisor, runner.db_manager.db_path, task_id, worker, ready, stop),
                            cwd=tmp_path, env=env)
    try:
        _wait_for(ready, timeout=9)
        run = _published(runner, task_id)
        (tmp_path / "crash").touch()
        assert proc.wait(timeout=4) == 22
        runner.recover_crashed_runs()
        if os.name == "posix":
            assert runner.get_run(run.run_id).status == RunStatus.ORPHANED
            with pytest.raises(LockAcquisitionError):
                runner.lock_manager.acquire_lock("p:out", "p", "next")
    finally:
        stop.touch()
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=4)
    deadline = time.monotonic() + 5
    while runner.get_run(run.run_id).status != RunStatus.CRASHED and time.monotonic() < deadline:
        time.sleep(.05)
        runner.recover_crashed_runs()
    assert runner.get_run(run.run_id).status == RunStatus.CRASHED
    assert runner.lock_manager.acquire_lock("p:out", "p", "next")


@pytest.mark.requires_windows
def test_the_studio_takes_the_usual_turn_and_its_work_gives_way(tmp_path):
    """A scheduled task starts the Studio below normal: beside a render its answers took minutes."""
    said = tmp_path / "said.txt"
    code = """
import ctypes, sys, os
from pathlib import Path
from buildbible.onboarding.proctree import Tree, stay_responsive
k = ctypes.WinDLL('kernel32'); k.GetCurrentProcess.restype = ctypes.c_void_p; k.GetPriorityClass.argtypes = [ctypes.c_void_p]
now = lambda: k.GetPriorityClass(k.GetCurrentProcess())
before, done, after = now(), stay_responsive(), now()
work = Tree([sys.executable, '-c', "import ctypes;k=ctypes.WinDLL('kernel32');k.GetCurrentProcess.restype=ctypes.c_void_p;k.GetPriorityClass.argtypes=[ctypes.c_void_p];print(k.GetPriorityClass(k.GetCurrentProcess()))"], os.getcwd(), dict(os.environ))
Path(sys.argv[1]).write_text(f"{before} {done} {after} {int(work.proc.communicate(timeout=30)[0])}")
"""
    subprocess.run(_command(code, said), check=True, timeout=60, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    below, usual = subprocess.BELOW_NORMAL_PRIORITY_CLASS, subprocess.NORMAL_PRIORITY_CLASS
    assert said.read_text() == f"{below} True {usual} {below}"


@pytest.mark.requires_windows
def test_a_process_that_has_its_turn_is_left_as_it_is(monkeypatch):
    from buildbible.onboarding import proctree
    monkeypatch.setattr(proctree._k32, "GetPriorityClass", lambda _me: 0x80, raising=False)   # HIGH_PRIORITY_CLASS
    monkeypatch.setattr(proctree._k32, "SetPriorityClass", lambda *_: pytest.fail("not touched"), raising=False)
    assert stay_responsive() is True
