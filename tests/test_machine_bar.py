"""The machine bar: one cheap status of the computer, «stop everything» for the owner, a daily look-over.

Everything here is read from the cores that own it (onboarding/machine.py): the GPU lock, the jobs of all
projects, agent runs, services, memory and disk. Stop-all ends only what BuildBible started; the look-over
reports and repairs nothing.
"""
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from buildbible.onboarding import agent_setup, environment, jobs, machine, machine_lock, proctree, runs, services
from buildbible.onboarding.proctree import pid_alive
from buildbible.server.app import create_app
from conftest import owner_client

ROOT = Path(__file__).resolve().parents[1]
REAL_GPU_MEMORY_NOW = environment.gpu_memory_now
REAL_GPU_LOAD_NOW = environment.gpu_load_now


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
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(environment, "gpu_memory_now", lambda timeout=3.0: [
        {"name": "Test card", "used_gb": 3.5, "total_gb": 16.0}])
    monkeypatch.setattr(environment, "gpu_load_now", lambda timeout=3.0: [
        {"name": "Test card", "util_percent": 17}])
    machine.forget_cache()
    yield
    machine.forget_cache()
    for name in list(jobs.OPERATIONS):
        if name.startswith("mb-"):
            jobs.OPERATIONS.pop(name)


@pytest.fixture
def studio(tmp_path):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "README.md").write_text("# Demo\n", encoding="utf-8")
    (product / "art" / "skin.bin").write_bytes(b"\x01\x02\x03")
    app = create_app(tmp_path / "state" / "bb.db")
    client = owner_client(app)
    data = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()
    companion = Path(data["companion"])
    sha = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    yield app, client, companion, data["project_id"], {"source": f"skin@{sha}"}


def _gpu_op(name, gate, started=None):
    def run(inputs, params, out):
        if started is not None:
            started.set()
        while not gate.wait(0.05):
            jobs.check_cancelled()
        target = out / "result.bin"
        target.write_bytes(b"ok")
        return {"result": target}
    return jobs.register(jobs.Operation(name, "Тяжёлая работа", ["source"], Nothing, run, ["result"], gpu=True))


# ---- readings -----------------------------------------------------------------------------------------

def test_video_memory_is_read_through_proctree_with_a_timeout(monkeypatch):
    calls = []
    monkeypatch.setattr(environment, "gpu_memory_now", REAL_GPU_MEMORY_NOW)  # the real one, a fake program behind
    monkeypatch.setattr(environment.shutil, "which", lambda name, *a, **k: "nvidia-smi" if name == "nvidia-smi" else None)
    monkeypatch.setattr(proctree, "run_output", lambda argv, timeout=5.0, cwd=None: calls.append((argv, timeout))
                        or "Card A, 2048, 8192\nbroken line\nCard B, x, 1")
    cards = environment.gpu_memory_now(timeout=2.5)
    assert cards == [{"name": "Card A", "used_gb": 2.0, "total_gb": 8.0}]
    assert calls[0][0][0] == "nvidia-smi" and "memory.used,memory.total" in calls[0][0][1] and calls[0][1] == 2.5
    monkeypatch.setattr(proctree, "run_output", lambda *a, **k: None)
    assert environment.gpu_memory_now() == [], "no answer in time is no card, not an error"
    monkeypatch.setattr(environment.shutil, "which", lambda *a, **k: None)
    assert environment.gpu_memory_now() == []


def test_gpu_load_is_read_separately_from_video_memory(monkeypatch):
    calls = []
    monkeypatch.setattr(environment, "gpu_load_now", REAL_GPU_LOAD_NOW)
    monkeypatch.setattr(environment.shutil, "which", lambda name, *a, **k: "nvidia-smi" if name == "nvidia-smi" else None)
    monkeypatch.setattr(proctree, "run_output", lambda argv, timeout=5.0, cwd=None: calls.append((argv, timeout))
                        or "Card A, 37\nbroken line\nCard B, [N/A]\nCard C, 250")
    cards = environment.gpu_load_now(timeout=2.5)
    assert cards == [{"name": "Card A", "util_percent": 37}]
    assert calls[0][0][0] == "nvidia-smi" and "utilization.gpu" in calls[0][0][1] and calls[0][1] == 2.5
    monkeypatch.setattr(proctree, "run_output", lambda *a, **k: None)
    assert environment.gpu_load_now() == []
    monkeypatch.setattr(environment.shutil, "which", lambda *a, **k: None)
    assert environment.gpu_load_now() == []


def test_machine_bar_shows_gpu_load_apart_from_video_memory():
    source = (ROOT / "src" / "buildbible" / "web" / "machine-bar.js").read_text(encoding="utf-8")
    assert "cell('gpuload'" in source and "s.gpu_load" in source and "util_percent" in source
    assert "cell('gpu'" in source and "used_gb" in source


def test_run_output_stops_a_program_that_does_not_answer():
    began = time.monotonic()
    assert proctree.run_output([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5) is None
    assert time.monotonic() - began < 10
    assert proctree.run_output([sys.executable, "-c", "print('hi')"]) == "hi"
    assert proctree.run_output(["no-such-program-anywhere"]) is None


def test_memory_and_disk_are_read_from_the_system(tmp_path):
    memory = environment.memory_now()
    assert memory and memory["total_gb"] > 0 and 0 <= memory["used_gb"] <= memory["total_gb"]
    disk = environment.disk_now(tmp_path)
    assert disk["total_gb"] > 0 and 0 <= disk["free_gb"] <= disk["total_gb"] and disk["drive"]


# ---- status ---------------------------------------------------------------------------------------------

def test_status_says_who_holds_the_video_card_and_counts_jobs_of_all_projects(studio):
    app, client, companion, pid, refs = studio
    gate, started = threading.Event(), threading.Event()
    _gpu_op("mb-heavy", gate, started)
    try:
        idle = client.get("/api/machine/status").json()
        assert idle["busy"] is False and idle["gpu_lock"] is None
        assert idle["jobs"] == {"queued": 0, "running": 0, "failed": 0, "waiting_gpu": 0}
        assert idle["gpu"] == [{"name": "Test card", "used_gb": 3.5, "total_gb": 16.0}]
        assert idle["gpu_load"] == [{"name": "Test card", "util_percent": 17}]
        assert idle["memory"]["total_gb"] > 0 and idle["disk"]["free_gb"] >= 0
        clients = {a["client"]: a for a in idle["agents"]}
        assert set(agent_setup.CLIENTS) < set(clients), "the catalog also lists programs that are only shown"
        assert clients["claude"]["title"] == "Claude Code" and clients["claude"]["found"], "the fake client is on PATH"
        assert clients["claude"]["state"] == "not_connected" and clients["claude"]["skills"]["missing"] > 0

        first = client.post(f"/api/connected/{pid}/jobs", json={"operation": "mb-heavy", "inputs": refs}).json()["id"]
        assert started.wait(15)
        second = client.post(f"/api/connected/{pid}/jobs",
                             json={"operation": "mb-heavy", "inputs": refs, "key": "two"}).json()["id"]
        busy = _wait(lambda: (s := client.get("/api/machine/status").json())["jobs"]["queued"] == 1 and s,
                     what="second job waits")
        assert busy["busy"] is True
        lock = busy["gpu_lock"]
        assert lock["job"] == first and lock["project_id"] == pid and lock["operation"] == "Тяжёлая работа"
        assert lock["who"] == "владелец" and lock["this_studio"] is True
        assert busy["jobs"] == {"queued": 1, "running": 1, "failed": 0, "waiting_gpu": 1}
        assert [r["job"] for r in busy["running"]] == [first]
        assert second != first
    finally:
        gate.set()
    _wait(lambda: client.get("/api/machine/status").json()["jobs"]["running"] == 0 and not jobs.ACTIVE,
          what="jobs done")


def test_the_status_says_how_far_the_work_is_and_what_an_agent_does_now(studio, monkeypatch):
    """The main page draws a job as a bar with words, and an agent with the project it works in."""
    app, client, companion, pid, refs = studio
    gate, started = threading.Event(), threading.Event()

    def run(inputs, params, out):
        jobs.report_progress(.4, "Рисую второй вариант")
        started.set()
        while not gate.wait(0.05):
            jobs.check_cancelled()
        (out / "result.bin").write_bytes(b"ok")
        return {"result": out / "result.bin"}

    jobs.register(jobs.Operation("mb-far-along", "Картинка", ["source"], Nothing, run, ["result"]))
    talk = SimpleNamespace(id="r-1", companion=companion, done=threading.Event(),
                           summary={"agent": "codex", "runner_title": "Codex", "title": "Проверить мост", "started_at": "2026-01-01T00:00:00+00:00", "doing": "читает файлы"})
    over = SimpleNamespace(id="r-0", companion=companion, done=threading.Event(), summary={})
    over.done.set()
    monkeypatch.setattr(runs, "_ACTIVE", {"r-0": over, "r-1": talk})
    try:
        client.post(f"/api/connected/{pid}/jobs", json={"operation": "mb-far-along", "inputs": refs})
        assert started.wait(15)
        said = client.get("/api/machine/status").json()
        [job] = said["running"]
        assert (job["fraction"], job["doing"], job["project_id"]) == (.4, "Рисую второй вариант", pid)
        assert said["runs"]["running"] == 1
        [errand] = said["runs"]["items"]
        assert (errand["title"], errand["doing"], errand["project_id"]) == ("Проверить мост", "читает файлы", pid)
        assert [r["project_id"] for r in client.get("/api/machine/stop-plan").json()["runs"]] == [pid]
    finally:
        gate.set()
    _wait(lambda: not jobs.ACTIVE, what="job done")


def test_machine_routes_are_owner_only_and_take_no_commands(studio):
    app, client, *_ = studio
    anon = TestClient(app)
    for method, path in (("get", "/api/machine/status"), ("get", "/api/machine/stop-plan"),
                         ("post", "/api/machine/stop-all"), ("get", "/api/machine/attention"),
                         ("post", "/api/machine/checks"), ("get", "/api/machine/processes")):
        assert getattr(anon, method)(path).status_code == 401, path
    assert client.post("/api/machine/stop-all", json={"services": ["../x"]}).status_code == 422
    assert client.post("/api/machine/stop-all", json={"argv": ["calc.exe"]}).status_code == 422
    assert client.post("/api/machine/stop-all", json={"services": "all"}).status_code == 422
    listed = client.get("/api/machine/processes").json()
    assert "available" in listed and listed["at"], "the owner sees which programs load the computer"


# ---- stop everything --------------------------------------------------------------------------------

def test_stop_all_cancels_buildbible_jobs_frees_the_card_and_leaves_foreign_things_alone(studio, tmp_path):
    app, client, companion, pid, refs = studio
    gate, started = threading.Event(), threading.Event()
    _gpu_op("mb-stop", gate, started)
    foreign = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    state = Path(os.environ["BUILDBIBLE_STATE_DIR"])
    services.add(state, "theirs", {"title": "Чужая служба", "health_url": "http://127.0.0.1:9/health"})
    try:
        first = client.post(f"/api/connected/{pid}/jobs", json={"operation": "mb-stop", "inputs": refs}).json()["id"]
        assert started.wait(15)
        second = client.post(f"/api/connected/{pid}/jobs",
                             json={"operation": "mb-stop", "inputs": refs, "key": "q"}).json()["id"]
        _wait(lambda: machine_lock.holder(jobs.GPU_LOCK), what="lock held")
        plan = client.get("/api/machine/stop-plan").json()
        assert sorted(j["job"] for j in plan["jobs"]) == sorted([first, second])
        assert plan["gpu_lock"]["job"] == first
        assert [(s["id"], s["can_stop"]) for s in plan["services"]] == [("theirs", False)]

        done = client.post("/api/machine/stop-all", json={"services": ["theirs"]}).json()
        assert {j["job"]: j["stopped"] for j in done["jobs"]} == {first: True, second: True}
        assert done["gpu_lock"]["free"] is True and machine_lock.holder(jobs.GPU_LOCK) is None
        assert done["services"][0]["stopped"] is False
        assert "was not started by BuildBible" in done["services"][0]["note"]
        for job in (first, second):
            receipt = jobs.job_state(companion, job)["receipt"]
            assert receipt["status"] == "cancelled" and receipt["by"] == "owner" and "владельцем" in receipt["text"]
        assert pid_alive(foreign.pid), "a process BuildBible did not start is never touched"
        after = client.get("/api/machine/status").json()
        assert after["busy"] is False and after["jobs"]["running"] == after["jobs"]["queued"] == 0
    finally:
        gate.set()
        foreign.kill()
        foreign.wait(10)


def test_stop_all_with_nothing_running_is_a_calm_no_op(studio):
    app, client, *_ = studio
    done = client.post("/api/machine/stop-all", json={}).json()
    assert done["jobs"] == [] and done["runs"] == [] and done["services"] == [] and done["gpu_lock"]["free"]


WORKER = textwrap.dedent('''
    import sys, time
    from pathlib import Path
    from pydantic import BaseModel
    from buildbible.onboarding import heavy, jobs

    heavy.measure = lambda: heavy.Reading()  # what else loads this computer now is not what the test is about

    class P(BaseModel):
        pass

    def run(inputs, params, out):
        while True:  # an agent's long job in its own (MCP) process
            jobs.check_cancelled()
            time.sleep(0.05)

    jobs.register(jobs.Operation("mb-far", "Работа агента", ["source"], P, run, ["result"], gpu=True))
    job = jobs.start_job(Path(sys.argv[1]), "agent:helper", "mb-far", {"source": sys.argv[2]}, {}, background=True)
    print(job["id"], flush=True)
    while not jobs.job_state(Path(sys.argv[1]), job["id"])["finished"]:
        time.sleep(0.05)
    time.sleep(0.5)  # the worker's own cleanup (the GPU lock) happens just after the receipt
    print("ended", flush=True)
''')


def test_the_owner_stops_a_job_that_runs_in_an_agents_process(studio, tmp_path):
    app, client, companion, pid, refs = studio
    script = tmp_path / "worker.py"
    script.write_text(WORKER, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    proc = subprocess.Popen([sys.executable, str(script), str(companion), refs["source"]], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        job = proc.stdout.readline().strip()
        _wait(lambda: jobs.job_state(companion, job)["status"] == "running", what="agent job runs")
        lock = _wait(lambda: client.get("/api/machine/status").json()["gpu_lock"], what="lock seen")
        assert lock["job"] == job and lock["who"] == "агент helper" and lock["this_studio"] is False
        done = client.post("/api/machine/stop-all", json={}).json()
        assert [(j["job"], j["stopped"]) for j in done["jobs"]] == [(job, True)]
        receipt = jobs.job_state(companion, job)["receipt"]
        assert receipt["status"] == "cancelled" and receipt["by"] == "owner"
        assert proc.stdout.readline().strip() == "ended"
        assert proc.wait(15) == 0
        assert done["gpu_lock"]["free"] is True
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(10)


# ---- the look-over ---------------------------------------------------------------------------------------

def _dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(10)
    return proc.pid


def test_the_look_over_reports_what_needs_the_owner_and_repairs_nothing(studio, tmp_path, _fake_agent_home, monkeypatch):
    app, client, companion, pid, refs = studio
    # the disk of this computer may really be nearly full; the low-disk finding has its own numbers here
    monkeypatch.setattr(environment, "disk_now", lambda folder: {"drive": "X:", "free_gb": 500.0, "total_gb": 1000.0})
    state = Path(os.environ["BUILDBIBLE_STATE_DIR"])
    home = _fake_agent_home
    # a GPU lock left by a process that is gone
    locks = state / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    (locks / "gpu.lock").write_text(json.dumps({"pid": _dead_pid(), "owner": "j-" + "a" * 24, "token": "t"}),
                                    encoding="utf-8")
    # a skill copy that differs from its source, and a hook that leads to a folder that no longer exists
    rows = agent_setup.skill_targets("claude")
    rows[0]["path"].parent.mkdir(parents=True)
    rows[0]["path"].write_text("old copy\n", encoding="utf-8")
    hook = f'"{sys.executable}" "{agent_setup.ENTRY}" hook "{tmp_path / "gone"}" --agent helper'
    settings = home / ".claude" / "settings.json"
    settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": hook}]}]}}),
                        encoding="utf-8")
    # a service BuildBible started that does not answer; nobody waits two minutes here. The record is of the time the process really
    # began: a process younger than its record is another program that got the number (services._named_in)
    monkeypatch.setattr(machine, "SILENT_SERVICE_AFTER", 0.0)
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    services.add(state, "silent", {"title": "Молчун", "health_url": "http://127.0.0.1:9/health"})
    record = state / "workbench" / "services" / "silent.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"pid": sleeper.pid, "started_at": time.time(), "argv": ["x"]}),
                      encoding="utf-8")
    # a program a tool needs that was moved away; one that is in its place is not named
    services.set_runtime(state, "moved", {"python": str(tmp_path / "gone" / "python.exe"), "title": "Модель звука"})
    services.set_runtime(state, "present", {"python": sys.executable, "note": "not a path"})
    # a job whose worker is gone
    jobs_dir = companion / "jobs" / ("j-" + "b" * 24)
    (jobs_dir / "out").mkdir(parents=True)
    (jobs_dir / "manifest.json").write_text(json.dumps({"id": "j-" + "b" * 24, "operation": "mb-lost", "by": "owner",
                                                        "at": "2026-11-04T00:00:00+00:00"}), encoding="utf-8")
    (jobs_dir / "worker.json").write_text(json.dumps({"pid": _dead_pid()}), encoding="utf-8")
    from buildbible.onboarding.changes import _record
    _record(companion, "owner", "job_started", None, "mb-lost", ref="j-" + "b" * 24, operation="mb-lost")
    try:
        before = client.get("/api/machine/attention").json()  # the lost job needs no look-over to be seen
        assert [i["kind"] for i in before["items"]] == ["job"] and before["checked_at"] is None
        found = client.post("/api/machine/checks").json()
        assert found["count"] == len(found["items"]) and found["checked_at"]
        assert {i["scope"] for i in found["items"]} == {"machine"}
        texts = {}
        for item in found["items"]:
            texts.setdefault(item["kind"], []).append(item["text"])
        assert sorted(texts) == ["hook", "job", "lock", "runtime", "service", "skill"], texts
        assert any("Молчун" in t and "не отвечает" in t for t in texts["service"])
        assert len(texts["runtime"]) == 1 and "Модель звука" in texts["runtime"][0] and "python.exe" in texts["runtime"][0]
        assert any("старой инструкции" in t for t in texts["skill"]) and any("gone" in t for t in texts["hook"])
        assert texts["job"] == ["mb-lost: BuildBible остановился, пока задание шло"]
        assert any("Видеокарта числилась занятой" in t and "исправил" in t for t in texts["lock"])
        assert not (locks / "gpu.lock").exists(), "a dead holder's lock is removed; a live one never is"
        assert pid_alive(sleeper.pid), "a silent service is reported, not killed or restarted"
        assert rows[0]["path"].read_text(encoding="utf-8") == "old copy\n", "skill copies are not rewritten"
        # the button beside that finding does it: the old copy is kept, a missing one is written, the finding goes
        assert client.post("/api/machine/agents/renew", json={"client": "nobody"}).status_code == 422
        after = client.post("/api/machine/agents/renew", json={"client": "claude"}).json()
        assert not [i for i in after["items"] if i["kind"] == "skill" and i["client"] == "claude"]
        assert {r["state"] for r in agent_setup.skill_targets("claude")} == {"same"}
        kept = [p for p in (state / "skill-backups" / rows[0]["skill"]).rglob("SKILL.md")]
        assert [p.read_text(encoding="utf-8") for p in kept] == ["old copy\n"]
        assert jobs.job_state(companion, "j-" + "b" * 24)["status"] == "interrupted"
        now = client.get("/api/machine/status").json()
        assert now["checks"]["count"] + now["jobs"]["failed"] == after["count"] < found["count"]
    finally:
        sleeper.kill()
        sleeper.wait(10)


def test_a_live_lock_is_never_removed(tmp_path):
    directory = tmp_path / "s"
    lock = machine_lock.MachineLock("gpu", "j-" + "c" * 24, directory).acquire()
    try:
        assert machine_lock.stale("gpu", directory) is None
        assert machine_lock.release_stale("gpu", directory) is False
        assert machine_lock.holder("gpu", directory)["owner"] == "j-" + "c" * 24
    finally:
        lock.release()


def test_the_watcher_looks_over_at_start_and_stops_with_the_studio(tmp_path):
    seen = []
    watcher = machine.Watcher(tmp_path, lambda: seen.append(1) or [], first_delay=0.05, every=3600)
    watcher.start()
    _wait(lambda: (tmp_path / "machine" / "checks.json").is_file(), what="first look-over")
    watcher.stop()
    watcher.thread.join(5)
    assert not watcher.thread.is_alive() and seen


def test_windows_local_disks_exclude_network_optical_and_unreadable(monkeypatch):
    from buildbible.onboarding.environment import _windows_local_drives, local_disks_now
    import ctypes
    from types import SimpleNamespace

    letters = 'CDENX'
    kinds = dict(zip(letters, (3, 2, 5, 4, 3)))
    kernel = SimpleNamespace(
        GetLogicalDrives=lambda: sum(1 << (ord(letter) - 65) for letter in letters),
        GetDriveTypeW=lambda root: kinds[root.value[0]],
    )
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
    assert _windows_local_drives() == ["C:\\", "D:\\", "X:\\"]
    reads = []

    def usage(path):
        reads.append(path)
        if path.startswith("X"):
            raise OSError("no media")
        return SimpleNamespace(total=100 << 30, free=25 << 30)

    monkeypatch.setattr(environment.shutil, "disk_usage", usage)
    monkeypatch.setattr(environment, "sys", SimpleNamespace(platform="win32"))
    assert [row["drive"] for row in local_disks_now()] == ["C:\\", "D:\\"]
    assert reads == ["C:\\", "D:\\", "X:\\"]
    monkeypatch.setattr(environment, "sys", SimpleNamespace(platform="linux"))
    assert local_disks_now() is None


# ---- jobs that did not finish (onboarding/failures.py) ----------------------------------------------------

def _stops_once(name, state):
    def run(inputs, params, out):
        if state["bad"]:
            raise ValueError("Файл повреждён")
        (out / "result.bin").write_bytes(b"ok")
        return {"result": out / "result.bin"}
    return jobs.register(jobs.Operation(name, "Капризная работа", ["source"], Nothing, run, ["result"]))


def _failed(client):
    return client.get("/api/machine/status").json()["failed"]


def test_a_job_whose_folder_is_gone_does_not_hide_the_others(studio):
    """The journal remembers a job whose folder was removed by hand: the other jobs of the project are still told of."""
    from buildbible.onboarding.changes import _record

    _, client, companion, project, refs = studio
    gate, started = threading.Event(), threading.Event()
    _record(companion, "owner", "job_started", None, "mb-gone", ref="j-" + "c" * 24, operation="mb-gone")
    _gpu_op("mb-beside", gate, started)
    job = jobs.start_job(companion, "owner", "mb-beside", refs, {}, background=True)["id"]
    try:
        _wait(started.is_set, what="the job runs")
        said = client.get("/api/machine/status").json()
        assert said["jobs"]["running"] == 1 and said["failed"] == []
        assert client.get(f"/api/connected/{project}/now").status_code == 200
    finally:
        gate.set()
        _wait(lambda: jobs.job_state(companion, job)["finished"], what="the job ends")


def test_a_job_that_ends_while_the_status_is_read_is_not_called_lost(studio, monkeypatch):
    """The journal is read first and the worker is asked about after it: in between the job may end well."""
    _, client, companion, _, refs = studio
    gate, started = threading.Event(), threading.Event()
    _gpu_op("mb-quick", gate, started)
    job = jobs.start_job(companion, "owner", "mb-quick", refs, {}, background=True)["id"]
    _wait(started.is_set, what="the job runs")
    ask = jobs.worker_alive

    def ends_first(where, name):
        gate.set()
        _wait(lambda: not ask(where, name), what="the job ends")
        return ask(where, name)

    monkeypatch.setattr(jobs, "worker_alive", ends_first)
    said = client.get("/api/machine/status").json()
    assert jobs.job_state(companion, job)["status"] == "preview"
    assert said["failed"] == [] and said["jobs"]["failed"] == 0 and said["jobs"]["running"] == 0


def test_a_job_that_did_not_finish_says_why_and_leaves_the_list_when_the_same_work_is_started_again(studio):
    _, client, companion, pid, refs = studio
    state = {"bad": True}
    _stops_once("mb-moody", state)
    first = jobs.start_job(companion, "agent:helper", "mb-moody", refs, {})
    row, = _failed(client)
    assert (row["job"], row["operation"], row["who"]) == (first["id"], "Капризная работа", "агент helper")
    assert row["why"] == "Файл повреждён" and row["hint"] and row["can_again"] is True and row["project_id"] == pid
    assert client.get("/api/machine/status").json()["jobs"]["failed"] == 1
    state["bad"] = False
    made = client.post("/api/machine/failures/again", json={"project": pid, "job": first["id"]})
    twice = client.post("/api/machine/failures/again", json={"project": pid, "job": first["id"]})
    assert twice.json()["id"] == made.json()["id"], "pressed in another tab as well: still one job"
    assert made.status_code == 202 and made.json()["id"] != first["id"]
    done = _wait(lambda: (s := jobs.job_state(companion, made.json()["id"]))["finished"] and s, what="made again")
    assert done["status"] == "preview" and done["by"] == "owner" and done["inputs"] == first["inputs"]
    assert _failed(client) == [], "the same work was started again: the old failure is made up for"
    assert jobs.job_state(companion, first["id"])["status"] == "failed", "the journal keeps it"


def test_the_usual_words_of_agent_programs_are_told_in_russian_and_the_original_is_kept():
    from buildbible.onboarding import failures
    said = "Капризная работа: Программа оборвалась (код 1). You've hit your usage limit. Visit x.com or try again at Dec 22nd, 2026 5:18 PM."
    row = failures._row({"id": "j", "operation": "Капризная работа"}, "failed", None, said)
    assert row["why"].startswith("у программы кончился лимит запросов") and row["why"].endswith(": 22 декабря в 17:18")
    assert row["said"].startswith("Программа оборвалась") and "Dec 22nd, 2026 5:18 PM" in row["said"]
    for english, russian in (("12:05 AM", "0:05"), ("12:30 pm", "12:30"), ("Jan 3, 2027", "3 января"), ("2 hours", "2 hours")):
        assert failures._time_in_words(english) == russian
    for year, told in ((2020, "уже прошло"), (2999, "Подождите")):  # the hint looks at the clock, not only at the words
        limit = failures._row({"id": "j", "operation": "o"}, "failed", None, f"usage limit, try again at Dec 22nd, {year} 5:18 PM.")
        assert told in limit["hint"]
    assert "Подождите" in failures._row({"id": "j", "operation": "o"}, "failed", None, "usage limit, try again at 5:18 PM.")["hint"]
    plain = failures._row({"id": "j", "operation": "Капризная работа"}, "failed", None, "Капризная работа: Файл повреждён")
    assert (plain["why"], plain["said"]) == ("Файл повреждён", "")


def test_work_that_fails_again_is_one_line_and_other_work_does_not_hide_it(studio):
    _, client, companion, pid, refs = studio
    _stops_once("mb-moody", {"bad": True})
    _stops_once("mb-calm", {"bad": False})
    jobs.start_job(companion, "owner", "mb-moody", refs, {})
    second = jobs.start_job(companion, "owner", "mb-moody", refs, {})
    jobs.start_job(companion, "owner", "mb-calm", refs, {})
    assert [r["job"] for r in _failed(client)] == [second["id"]]


def test_the_owner_puts_failures_away_and_old_ones_go_by_themselves(studio, monkeypatch):
    from datetime import timedelta
    from buildbible.onboarding import failures
    _, client, companion, pid, refs = studio
    _stops_once("mb-moody", {"bad": True})
    _stops_once("mb-moody-2", {"bad": True})
    one = jobs.start_job(companion, "owner", "mb-moody", refs, {})["id"]
    two = jobs.start_job(companion, "owner", "mb-moody-2", refs, {})["id"]
    left = client.post("/api/machine/failures/away", json={"jobs": [{"project": pid, "job": one}]}).json()
    assert [i["job"] for i in left["items"]] == [two] and [r["job"] for r in _failed(client)] == [two]
    monkeypatch.setattr(failures, "SHOWN_FOR", timedelta(0))
    assert _failed(client) == []
    assert client.post("/api/machine/failures/away", json={"jobs": [{"project": "nope", "job": one}]}).status_code == 404
    gone = {"project": pid, "job": "j-" + "0" * 24}
    assert client.post("/api/machine/failures/away", json={"jobs": [gone]}).status_code == 422
    assert client.post("/api/machine/failures/again", json=gone).status_code == 422


def test_a_step_of_a_pipeline_is_shown_but_repeated_only_in_its_pipeline(studio):
    _, client, companion, pid, refs = studio
    _stops_once("mb-moody", {"bad": True})
    job = jobs.start_job(companion, "owner", "mb-moody", refs, {}, origin={"pipeline_run": "p-" + "1" * 20, "step": "a"})
    row, = _failed(client)
    assert row["can_again"] is False and "цепочки" in row["hint"]
    refused = client.post("/api/machine/failures/again", json={"project": pid, "job": job["id"]})
    assert refused.status_code == 409 and "цепочки" in refused.json()["detail"]
