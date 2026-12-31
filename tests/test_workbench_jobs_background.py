"""BB-50 foundation: jobs run in the background, report progress, can be cancelled with their whole
process tree, never stay "running" after a crash, and share one GPU lock per machine.

The operations here are neutral fakes: the contract knows no domain.
"""
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from buildbible.onboarding import jobs, machine_lock
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.proctree import pid_alive
from buildbible.server.app import create_app
from conftest import owner_client

ROOT = Path(__file__).resolve().parents[1]


class Nothing(BaseModel):
    pass


def _wait(predicate, timeout=30.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timeout: {what}")


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    existing_threads = set(threading.enumerate())
    yield
    # A terminal journal record is visible before a worker releases its
    # resources and exits. Do not let worker/cancellation threads from this
    # test run under the following test's state directory or operation table.
    try:
        _wait(lambda: not any(
            t not in existing_threads and t.name.startswith("job-")
            for t in threading.enumerate()
        ), what="this test's job threads to finish")
    finally:
        for name in list(jobs.OPERATIONS):
            if name.startswith("bg-"):
                jobs.OPERATIONS.pop(name)


@pytest.fixture
def project(tmp_path):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Поправить текстуру.**\n", encoding="utf-8")
    (product / "art" / "skin.bin").write_bytes(b"\x01\x02\x03")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    sha = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    return product, companion, {"source": f"skin@{sha}"}


def _op(name, run, **kw):
    return jobs.register(jobs.Operation(name, "Тестовая работа", ["source"], Nothing, run, ["result"], **kw))


def _write_result(out, text="ok"):
    target = out / "result.bin"
    target.write_bytes(text.encode())
    return {"result": target}


def test_start_returns_at_once_progress_is_visible_and_the_job_finishes(project):
    _, companion, refs = project
    go, reached = threading.Event(), threading.Event()

    def slow(inputs, params, out):
        jobs.report_progress(0.25, "Готово 25 %")
        part = out / "part.txt"
        part.write_text("half")
        jobs.report_progress(0.5, "Половина", artifact=part)
        reached.set()
        assert go.wait(30)
        jobs.check_cancelled()
        return _write_result(out)

    _op("bg-slow", slow)
    began = time.monotonic()
    job = jobs.start_job(companion, "owner", "bg-slow", refs, {}, background=True)
    assert time.monotonic() - began < 2 and job["status"] in ("queued", "running")
    assert reached.wait(10)
    seen = jobs.job_state(companion, job["id"])
    assert seen["status"] == "running" and seen["finished"] is False
    assert seen["progress"]["fraction"] == 0.5 and seen["progress"]["text"] == "Половина"
    assert seen["progress"]["artifacts"][0]["file"] == "out/part.txt"
    assert jobs.list_jobs(companion)[0]["progress"]["fraction"] == 0.5
    go.set()
    done = _wait(lambda: (s := jobs.job_state(companion, job["id"]))["finished"] and s, what="job done")
    assert done["status"] == "preview" and done["receipt"]["status"] == "preview" and "result" in done["outputs"]
    # the end is written first, then the worker closes its processes and leaves
    _wait(lambda: not jobs.ACTIVE, what="a finished job leaves no worker behind")


def test_an_intermediate_file_must_stay_inside_the_job_folder(project, tmp_path):
    _, companion, refs = project
    stray = tmp_path / "stray.txt"
    stray.write_text("x")

    def bad(inputs, params, out):
        jobs.report_progress(0.1, "x", artifact=stray)
        return _write_result(out)

    _op("bg-stray", bad)
    job = jobs.start_job(companion, "owner", "bg-stray", refs, {})
    assert job["status"] == "failed" and "out folder" in job["error"]


CHILD_TREE = textwrap.dedent('''
    import subprocess, sys, time, pathlib
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    pathlib.Path(sys.argv[1]).write_text(str(child.pid))
    print("started", flush=True)
    time.sleep(120)
''')


def test_cancel_kills_the_whole_process_tree_and_the_receipt_says_so(project, tmp_path):
    _, companion, refs = project
    script = tmp_path / "tree.py"
    script.write_text(CHILD_TREE, encoding="utf-8")
    pidfile = tmp_path / "child.pid"
    lines = []

    def external(inputs, params, out):
        jobs.run_program([sys.executable, str(script), str(pidfile)], on_line=lambda l: (
            lines.append(l), jobs.report_progress(0.1, "Программа запущена")))
        return _write_result(out)

    _op("bg-tree", external)
    job = jobs.start_job(companion, "owner", "bg-tree", refs, {}, background=True)
    child = int(_wait(lambda: pidfile.exists() and pidfile.read_text() or None, what="child started"))
    assert pid_alive(child)
    _wait(lambda: jobs.job_state(companion, job["id"])["progress"], what="progress from a program line")
    state = jobs.cancel_job(companion, "owner", job["id"])
    assert state["status"] == "cancelled" and "остановлено владельцем" in state["receipt"]["text"]
    _wait(lambda: not pid_alive(child), what="child of the tree stopped")
    time.sleep(0.5)  # the worker winds down: it must not write a second final record
    assert jobs.job_state(companion, job["id"])["status"] == "cancelled"
    assert not jobs.ACTIVE
    with pytest.raises(jobs.Conflict):
        jobs.cancel_job(companion, "owner", job["id"])


def test_a_queued_job_waiting_for_the_gpu_can_be_cancelled(project):
    _, companion, refs = project
    go = threading.Event()
    _op("bg-hold", lambda i, p, out: (go.wait(30), _write_result(out))[1], gpu=True)
    first = jobs.start_job(companion, "owner", "bg-hold", refs, {}, background=True)
    _wait(lambda: jobs.job_state(companion, first["id"])["status"] == "running")
    second = jobs.start_job(companion, "owner", "bg-hold", refs, {}, background=True)
    waiting = _wait(lambda: (s := jobs.job_state(companion, second["id"]))["progress"] and s, what="wait text")
    assert waiting["status"] == "queued" and "видеокарт" in waiting["progress"]["text"]
    assert jobs.cancel_job(companion, "owner", second["id"])["status"] == "cancelled"
    go.set()
    _wait(lambda: jobs.job_state(companion, first["id"])["status"] == "preview")
    assert jobs.job_state(companion, second["id"])["status"] == "cancelled", "a cancelled job never starts"


def test_gpu_lock_serialises_gpu_jobs_and_is_released(project, tmp_path):
    _, companion, refs = project
    spans = []

    def gpu_work(inputs, params, out):
        start = time.monotonic()
        time.sleep(0.4)
        spans.append((start, time.monotonic()))
        return _write_result(out)

    _op("bg-gpu", gpu_work, gpu=True)
    ids = [jobs.start_job(companion, "owner", "bg-gpu", refs, {}, background=True)["id"] for _ in range(2)]
    for job in ids:
        _wait(lambda job=job: jobs.job_state(companion, job)["finished"], what="gpu job")
    assert [jobs.job_state(companion, j)["status"] for j in ids] == ["preview", "preview"]
    first, second = sorted(spans)
    assert first[1] <= second[0] + 0.01, "two GPU jobs never overlap"
    # the outcome is written first, the worker gives the card back while it leaves: a moment later on a busy machine
    _wait(lambda: not any(jobs._key(companion, job) in jobs.ACTIVE for job in ids), what="the workers to leave")
    assert not (tmp_path / "state" / "locks" / "gpu.lock").exists(), "the lock is released"


def test_a_stale_gpu_lock_of_a_dead_process_is_taken_over(project, tmp_path):
    _, companion, refs = project
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    lock = tmp_path / "state" / "locks" / "gpu.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"pid": dead.pid, "owner": "j-old", "token": "x"}), encoding="utf-8")
    assert machine_lock.holder("gpu") is None
    _op("bg-gpu2", lambda i, p, out: _write_result(out), gpu=True)
    job = jobs.start_job(companion, "owner", "bg-gpu2", refs, {}, background=True)
    done = _wait(lambda: (s := jobs.job_state(companion, job["id"]))["finished"] and s, what="job over stale lock")
    assert done["status"] == "preview"
    _wait(lambda: not lock.exists(), what="the lock let go")  # the job tells it is done a moment before that


def test_a_lock_is_let_go_even_while_somebody_reads_it(tmp_path):
    lock = machine_lock.MachineLock("gpu", "j-one").acquire()
    with open(lock.path, encoding="utf-8") as reader:  # Windows does not delete an open file
        threading.Timer(0.2, reader.close).start()
        lock.release()
    assert not lock.path.exists()


def test_a_live_gpu_lock_of_another_process_blocks(project, tmp_path):
    _, companion, refs = project
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        lock = tmp_path / "state" / "locks" / "gpu.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text(json.dumps({"pid": holder.pid, "owner": "j-other", "token": "x"}), encoding="utf-8")
        _op("bg-gpu3", lambda i, p, out: _write_result(out), gpu=True)
        job = jobs.start_job(companion, "owner", "bg-gpu3", refs, {}, background=True)
        time.sleep(0.6)
        state = jobs.job_state(companion, job["id"])
        assert state["status"] == "queued" and "j-other" in state["progress"]["text"]
        holder.kill()
        holder.wait()
        assert _wait(lambda: jobs.job_state(companion, job["id"])["finished"], what="job after holder died")
    finally:
        holder.kill()


CRASH = textwrap.dedent('''
    import os, sys, time
    from pathlib import Path
    from pydantic import BaseModel
    from buildbible.onboarding import jobs

    class P(BaseModel):
        pass

    def run(inputs, params, out):
        jobs.report_progress(0.3, "Идёт работа")
        time.sleep(120)

    jobs.register(jobs.Operation("bg-crash", "Падающая работа", ["source"], P, run, ["result"],
                                 remote=sys.argv[3] == "remote"))
    job = jobs.start_job(Path(sys.argv[1]), "owner", "bg-crash", {"source": sys.argv[2]}, {}, background=True)
    print(job["id"], flush=True)
    # dies once the job runs AND has told its progress (the progress file is written just after "running")
    while (lambda s: s["status"] != "running" or not s["progress"])(jobs.job_state(Path(sys.argv[1]), job["id"])):
        time.sleep(0.05)
    os._exit(3)  # the process dies without any cleanup
''')


def _crashed_job(companion, ref, tmp_path, mode):
    script = tmp_path / "crash.py"
    script.write_text(CRASH, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    done = subprocess.run([sys.executable, str(script), str(companion), ref, mode], env=env, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 3, done.stderr
    job_id = done.stdout.strip()
    assert jobs.JOB_ID.fullmatch(job_id), done.stdout
    return job_id


def test_after_a_crash_a_running_job_becomes_interrupted_not_running_forever(project, tmp_path):
    _, companion, refs = project
    job = _crashed_job(companion, refs["source"], tmp_path, "local")
    assert jobs.job_state(companion, job)["status"] == "running", "the journal alone cannot know yet"
    assert jobs.recover_jobs(companion) == [job]
    state = jobs.job_state(companion, job)
    assert state["status"] == "interrupted" and state["finished"]
    assert "остановился" in state["receipt"]["text"] and state["receipt"]["at"]
    assert state["progress"]["fraction"] == 0.3, "what was reported before the crash is kept"
    assert jobs.recover_jobs(companion) == [], "recovery is idempotent"
    with pytest.raises(jobs.Conflict):
        jobs.cancel_job(companion, "owner", job)


def test_a_crashed_remote_job_is_uncertain_and_never_retried(project, tmp_path):
    _, companion, refs = project
    job = _crashed_job(companion, refs["source"], tmp_path, "remote")
    jobs.recover_jobs(companion)
    state = jobs.job_state(companion, job)
    assert state["status"] == "uncertain" and "внешнюю программу" in state["error"]
    calls = []
    _op("bg-crash", lambda i, p, out: calls.append(1) or _write_result(out), remote=True)
    again = jobs.list_jobs(companion)
    assert [j["status"] for j in again if j["id"] == job] == ["uncertain"] and not calls
    with pytest.raises(ValueError):
        jobs.apply(companion, "owner", job, "result", "skin", expected=refs["source"].split("@")[1])


def test_uncertain_submission_in_the_background_is_not_repeated(project):
    _, companion, refs = project
    calls = []

    def handed_over(inputs, params, out):
        calls.append(1)
        raise jobs.RemoteUncertain("no reply", {"remote_id": "abc"})

    _op("bg-remote", handed_over, remote=True)
    job = jobs.start_job(companion, "owner", "bg-remote", refs, {}, key="k", background=True)
    done = _wait(lambda: (s := jobs.job_state(companion, job["id"]))["finished"] and s)
    assert done["status"] == "uncertain" and done["ticket"] == {"remote_id": "abc"}
    again = jobs.start_job(companion, "owner", "bg-remote", refs, {}, key="k", background=True)
    time.sleep(0.3)
    assert again["id"] == job["id"] and again["status"] == "uncertain" and len(calls) == 1


def test_cancel_of_a_remote_job_says_the_remote_work_may_continue(project):
    _, companion, refs = project
    go = threading.Event()
    _op("bg-remote2", lambda i, p, out: (go.wait(30), _write_result(out))[1], remote=True)
    job = jobs.start_job(companion, "owner", "bg-remote2", refs, {}, background=True)
    _wait(lambda: jobs.job_state(companion, job["id"])["status"] == "running")
    state = jobs.cancel_job(companion, "owner", job["id"])
    go.set()
    assert state["status"] == "cancelled" and "могла уже уйти" in state["receipt"]["text"]


def test_a_failing_background_job_is_reported_failed(project):
    _, companion, refs = project

    def boom(inputs, params, out):
        raise RuntimeError("operation crashed")

    _op("bg-boom", boom)
    job = jobs.start_job(companion, "agent:claude", "bg-boom", refs, {}, background=True)
    done = _wait(lambda: (s := jobs.job_state(companion, job["id"]))["finished"] and s)
    assert done["status"] == "failed" and "operation crashed" in done["receipt"]["text"]


# ---- HTTP: owner only ---------------------------------------------------------------------------

@pytest.fixture
def studio(tmp_path, monkeypatch):
    product = tmp_path / "product2"
    (product / "art").mkdir(parents=True)
    (product / "README.md").write_text("# Demo\n", encoding="utf-8")
    (product / "art" / "skin.bin").write_bytes(b"\x01\x02\x03")
    app = create_app(tmp_path / "state" / "bb.db")
    client = owner_client(app)
    data = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp2")}).json()
    companion = Path(data["companion"])
    sha = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    yield app, client, companion, data["project_id"], {"source": f"skin@{sha}"}


def test_job_routes_are_owner_only_and_start_returns_202_at_once(studio):
    app, client, companion, pid, refs = studio
    go = threading.Event()
    _op("bg-http", lambda i, p, out: (jobs.report_progress(0.4, "Идёт"), go.wait(30), _write_result(out))[2])
    anon = TestClient(app)
    base = f"/api/connected/{pid}/jobs"
    body = {"operation": "bg-http", "inputs": refs, "params": {}}
    assert anon.post(base, json=body).status_code == 401
    assert anon.get(base).status_code == 401
    assert anon.get(f"{base}/j-{'0' * 24}").status_code == 401
    assert anon.post(f"{base}/j-{'0' * 24}/cancel").status_code == 401

    began = time.monotonic()
    started = client.post(base, json=body)
    assert started.status_code == 202, started.text
    assert time.monotonic() - began < 2
    job = started.json()["id"]
    state = _wait(lambda: (s := client.get(f"{base}/{job}").json())["status"] == "running" and
                  s["progress"] and s, what="running with progress")
    assert state["progress"]["fraction"] == 0.4
    assert [j["id"] for j in client.get(base).json()["jobs"]] == [job]
    cancelled = client.post(f"{base}/{job}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert client.post(f"{base}/{job}/cancel").status_code == 409, "a finished job cannot be cancelled again"
    go.set()


def test_job_routes_refuse_bad_requests(studio):
    app, client, companion, pid, refs = studio
    base = f"/api/connected/{pid}/jobs"
    assert client.post(base, json={"operation": "bg-none", "inputs": refs, "params": {}}).status_code == 422
    assert client.post(base, json={"operation": "x", "inputs": {}, "params": {}, "argv": ["calc.exe"]}).status_code == 422
    assert client.post(base, json={"operation": "", "inputs": {}}).status_code == 422
    assert client.get(f"{base}/j-{'0' * 24}").status_code == 404
    assert client.get(f"{base}/not-a-job").status_code == 404
    assert client.post(f"{base}/j-{'0' * 24}/cancel").status_code == 404
    assert client.get("/api/connected/nope/jobs").status_code == 404


@pytest.mark.parametrize(("mode", "expected"), [("local", "interrupted"), ("remote", "uncertain")])
def test_the_studio_start_recovers_jobs_of_a_dead_process(studio, tmp_path, mode, expected):
    app, client, companion, pid, refs = studio
    job = _crashed_job(companion, refs["source"], tmp_path, mode)
    assert jobs.job_state(companion, job)["status"] == "running"
    with TestClient(app, headers=dict(client.headers)) as started:  # runs the startup hooks
        # The HTTP GET itself calls recover_jobs, so checking only the response
        # could pass even if startup recovery never ran.
        recovered = jobs.job_state(companion, job)
        assert recovered["status"] == expected and recovered["finished"]
        assert recovered["receipt"]["at"]
        assert recovered["progress"]["fraction"] == 0.3
        assert started.get(f"/api/connected/{pid}/jobs/{job}").json()["status"] == expected
        assert jobs.recover_jobs(companion) == []
        assert jobs.job_state(companion, job)["receipt"] == recovered["receipt"]
