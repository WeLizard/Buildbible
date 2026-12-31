"""U1.2: jobs through MCP for agents, operations registered at startup, services under care.

Operations here are neutral fakes; the "program" is a tiny HTTP server in a Python script.
"""
import asyncio
import json
import os
import socket
import sys
import textwrap
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from buildbible.onboarding import jobs, services
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.mcp_server import build_server
from buildbible.onboarding.proctree import pid_alive
from buildbible.server.app import create_app
from conftest import owner_client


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


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    yield
    for name in list(jobs.OPERATIONS):
        if name.startswith("u12-") or name == "texture-model-edit":
            jobs.OPERATIONS.pop(name)


# ---- the fake program: GET /health -> 200, POST /free -> remembered ------------------------------

FAKE_PROGRAM = textwrap.dedent('''
    import json, os, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    port, note = int(sys.argv[1]), sys.argv[2]
    open(note, "w").write(json.dumps({"pid": os.getpid(), "temp": os.environ.get("TEMP"), "cwd": os.getcwd()}))
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            open(note + ".free", "wb").write(body)
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        def log_message(self, *a): pass
    HTTPServer(("127.0.0.1", port), H).serve_forever()
''')


class _InProcessProgram:
    """An already-running program the owner started himself: the service must attach, never start or kill it."""

    def __init__(self):
        self.port = _port()
        self.hits = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits.append(("GET", self.path))
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                outer.hits.append(("POST", self.path, json.loads(self.rfile.read(length) or b"{}")))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def running_program():
    program = _InProcessProgram()
    yield program
    program.close()


def _spec(tmp_path, port, **extra):
    script = tmp_path / "fake_program.py"
    script.write_text(FAKE_PROGRAM, encoding="utf-8")
    note = tmp_path / "note.json"
    work = tmp_path / "install"
    work.mkdir(exist_ok=True)
    return {"kind": "service", "title": "Фиктивная служба", "health_url": f"http://127.0.0.1:{port}/health",
            "start": {"argv": [sys.executable, str(script), str(port), str(note)], "cwd": str(work)},
            "free": {"url": f"http://127.0.0.1:{port}/free", "body": {"free_memory": True}}, **extra}, note


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


# ---- services: probe, attach, start, stop, free ----------------------------------------------------------

def test_attach_when_already_running_starts_nothing_and_stop_refuses_the_foreign_program(tmp_path, state, running_program):
    spec, note = _spec(tmp_path, running_program.port)
    services.add(state, "fake", spec)
    listed = services.list_services(state)
    assert listed[0]["state"] == "running" and listed[0]["attached"] and not listed[0]["started_by_us"]
    done = services.start(state, "fake")
    assert done["result"] == "attached" and not note.exists(), "the launcher must not run"
    with pytest.raises(ValueError, match="not started by BuildBible"):
        services.stop(state, "fake")
    assert services.probe(spec["health_url"]), "the owner's own program is untouched"
    assert services.free(state, "fake") == {"id": "fake", "freed": True}
    assert ("POST", "/free", {"free_memory": True}) in running_program.hits


def test_start_with_a_fake_launcher_detached_temp_in_state_and_stop_only_what_we_started(tmp_path, state):
    port = _port()
    spec, note = _spec(tmp_path, port)
    services.add(state, "fake", spec)
    assert services.list_services(state)[0]["state"] == "stopped"
    started = services.start(state, "fake")
    pid = None
    try:
        assert started["result"] == "started" and started["started_by_us"]
        _wait(lambda: services.status(state, "fake")["state"] == "running", what="service up")
        info = json.loads(note.read_text())
        pid = info["pid"]
        assert Path(info["temp"]).resolve() == (state / "tmp" / "services" / "fake").resolve()
        assert Path(info["cwd"]).resolve() == (tmp_path / "install").resolve()
        again = services.start(state, "fake")
        assert again["result"] == "attached" and again["started_by_us"], "a second click starts nothing"
        assert len(services.started_pids(state)) == 1, "the restart script tells it from the Studio's own work"
        assert json.loads(note.read_text())["pid"] == pid
        assert services.free(state, "fake")["freed"]
        assert json.loads(Path(str(note) + ".free").read_text()) == {"free_memory": True}
        # the Studio stopping does not end it: nothing in the app's shutdown touches services
        from buildbible.server import service_routes
        assert "kill" not in Path(service_routes.__file__).read_text().lower()
    finally:
        try:
            stopped = services.stop(state, "fake")
        except ValueError:
            stopped = None
    assert stopped and stopped["result"] == "stopped"
    _wait(lambda: not pid_alive(pid), what="process ended")
    assert services.status(state, "fake")["state"] == "stopped"


def test_a_long_log_of_earlier_starts_makes_room_for_a_new_one(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "LOG_LIMIT", 10)
    log = tmp_path / "service-fake.log"
    services._set_aside(log)  # nothing was written yet
    log.write_text("short", encoding="utf-8")
    services._set_aside(log)
    assert log.read_text(encoding="utf-8") == "short"
    for text in ("a long log, one", "a long log, two"):
        log.write_text(text, encoding="utf-8")
        services._set_aside(log)
        assert not log.exists()
    assert [p.name for p in tmp_path.iterdir()] == ["service-fake.old.log"]
    assert (tmp_path / "service-fake.old.log").read_text(encoding="utf-8") == "a long log, two"


def test_a_starting_service_is_not_started_twice(tmp_path, state):
    port = _port()
    spec, note = _spec(tmp_path, port)
    spec["start"]["argv"] = [sys.executable, "-c", "import time; time.sleep(60)"]  # never answers its URL
    services.add(state, "slow", spec)
    first = services.start(state, "slow")
    try:
        assert first["result"] == "started" and first["state"] == "starting"
        assert services.start(state, "slow")["result"] == "already_starting"
    finally:
        services.stop(state, "slow")


def test_stop_never_touches_a_process_without_our_record(tmp_path, state):
    import subprocess
    foreign = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        spec, _ = _spec(tmp_path, _port())
        services.add(state, "fake", spec)
        with pytest.raises(ValueError, match="not started by BuildBible"):
            services.stop(state, "fake")
        # a stale record of a dead pid is dropped, and still does not make a stranger "ours"
        record = services._record_file(state, "fake")
        record.parent.mkdir(parents=True, exist_ok=True)
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        record.write_text(json.dumps({"pid": dead.pid}))
        with pytest.raises(ValueError, match="not started by BuildBible"):
            services.stop(state, "fake")
        assert not record.exists()
        assert foreign.poll() is None, "a foreign process is never killed"
    finally:
        foreign.kill()
        foreign.wait()


def test_a_service_without_a_start_command_says_who_must_register_one(tmp_path, state):
    spec, _ = _spec(tmp_path, _port())
    del spec["start"]
    services.add(state, "bare", spec)
    with pytest.raises(ValueError, match="no start command"):
        services.start(state, "bare")
    assert services.list_services(state)[0]["can_start"] is False


@pytest.mark.parametrize("change", [
    {"health_url": "http://example.com/health"},
    {"health_url": "https://127.0.0.1:1/health"},
    {"health_url": "http://user:pw@127.0.0.1:9/health"},
    {"free": {"url": "http://127.0.0.1:1/free"}},  # another address than health_url
    {"start": {"argv": []}},
    {"start": {"argv": ["x"], "cwd": "relative/path"}},
    {"unknown": 1},
])
def test_registration_refuses_unsafe_entries(tmp_path, state, change):
    spec, _ = _spec(tmp_path, 5)
    with pytest.raises(ValueError):
        services.add(state, "bad", {**spec, **change})
    assert services.registered(state) == {}


def test_services_share_the_registry_file_with_model_backends(tmp_path, state):
    path = services.registry_path(state)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema": "buildbible.texture_backends/1", "backends": {}}), encoding="utf-8")
    spec, _ = _spec(tmp_path, 5)
    services.add(state, "fake", spec)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["backends"] == {} and "fake" in saved["services"]
    assert services.remove(state, "fake") and services.registered(state) == {}


# ---- Studio: operations at startup, owner-only routes -----------------------------------------------------

def _model_registry(state, tmp_path, with_service=None):
    """A valid owner registry with one model backend allowed for a project, plus optional services."""
    template = json.loads((Path(__file__).resolve().parents[1] / "examples" / "texture-workbench"
                           / "comfy-owner-template.json").read_text(encoding="utf-8"))
    path = services.registry_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": "buildbible.texture_backends/1",
            "backends": {template["id"]: {"binding": template, "allow_model_request": True,
                                          "projects": {"p-1": {"companion": str(tmp_path / "comp")}}}}}
    if with_service:
        data["services"] = with_service
    path.write_text(json.dumps(data), encoding="utf-8")
    return template["id"]


def test_operations_exist_after_the_studio_starts_including_the_owners_model_backend(tmp_path, state):
    spec, _ = _spec(tmp_path, _port())
    _model_registry(state, tmp_path, with_service={"fake": spec})
    assert "texture-model-edit" not in jobs.OPERATIONS
    with TestClient(create_app(state / "bb.db")):  # the Studio's startup registers the operations
        pass
    assert {"texture-fill", "texture-blur", "texture-patch", "texture-model-edit"} <= set(jobs.OPERATIONS)
    assert not jobs.LOAD_ERRORS, jobs.LOAD_ERRORS


def test_service_routes_are_owner_only_start_attaches_and_stop_refuses_foreign(tmp_path, state, running_program):
    spec, note = _spec(tmp_path, running_program.port)
    services.add(state, "fake", spec)
    app = create_app(state / "bb.db")
    anon = TestClient(app)
    assert anon.get("/api/services").status_code == 401
    assert anon.post("/api/services/fake/start").status_code == 401
    helper = TestClient(app, headers={"X-BuildBible-Helper-Token": app.state.helper_token})
    assert helper.get("/api/services").status_code == 403, "the screenshot helper token does not cover services"
    assert helper.post("/api/services/fake/start").status_code == 403
    owner = owner_client(app)
    rows = owner.get("/api/services").json()["services"]
    assert rows[0]["id"] == "fake" and rows[0]["state"] == "running" and rows[0]["attached"]
    started = owner.post("/api/services/fake/start")
    assert started.status_code == 202 and started.json()["result"] == "attached" and not note.exists()
    assert owner.post("/api/services/fake/stop").status_code == 422
    assert owner.post("/api/services/nope/start").status_code == 404
    assert owner.post("/api/services/fake/free").json()["freed"] is True


def test_service_route_start_runs_the_fake_launcher(tmp_path, state):
    port = _port()
    spec, note = _spec(tmp_path, port)
    services.add(state, "fake", spec)
    owner = owner_client(create_app(state / "bb.db"))
    try:
        assert owner.get("/api/services").json()["services"][0]["state"] == "stopped"
        assert owner.post("/api/services/fake/start").json()["result"] == "started"
        _wait(lambda: owner.get("/api/services").json()["services"][0]["state"] == "running", what="up")
    finally:
        owner.post("/api/services/fake/stop")
    _wait(lambda: owner.get("/api/services").json()["services"][0]["state"] == "stopped", what="down")


# ---- MCP: agents run and watch jobs, cannot apply or accept --------------------------------------------------

@pytest.fixture
def project(tmp_path):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Поправить текстуру.**\n", encoding="utf-8")
    (product / "art" / "skin.bin").write_bytes(b"\x01\x02\x03")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    sha = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    return companion, {"source": f"skin@{sha}"}


def _call(server, name, arguments=None):
    result = asyncio.run(server.call_tool(name, arguments or {}))
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return "".join(getattr(c, "text", str(c)) for c in content)


def _tools(server):
    return {t.name for t in asyncio.run(server.list_tools())}


def test_an_agent_lists_operations_starts_watches_and_cancels_only_its_own_job(project):
    companion, refs = project
    go = threading.Event()

    def slow(inputs, params, out):
        jobs.report_progress(0.5, "Половина")
        go.wait(30)
        jobs.check_cancelled()
        target = out / "result.bin"
        target.write_bytes(b"ok")
        return {"result": target}

    jobs.register(jobs.Operation("u12-slow", "Медленная работа", ["source"], Nothing, slow, ["result"]))
    server = build_server(companion, "claude")
    assert {"list_operations", "start_job", "job_status", "list_jobs", "cancel_job"} <= _tools(server)
    assert "u12-slow" in _call(server, "list_operations")

    began = time.monotonic()
    line = _call(server, "start_job", {"operation": "u12-slow", "inputs": refs, "key": "k1"})
    assert time.monotonic() - began < 5 and "u12-slow" in line and "agent:claude" in line
    job = line.split()[0]
    assert _call(server, "start_job", {"operation": "u12-slow", "inputs": refs, "key": "k1"}).split()[0] == job
    _wait(lambda: "50%" in _call(server, "job_status", {"job_id": job}), what="progress")
    assert job in _call(server, "list_jobs")

    # another agent and the owner cannot be cancelled by this one; it can cancel its own
    other = jobs.start_job(companion, "owner", "u12-slow", refs, {}, key="owner-job", background=True)
    refused = asyncio.run(_expect_error(server, "cancel_job", {"job_id": other["id"]}))
    assert "запустил не ты" in refused
    assert "[cancelled]" in _call(server, "cancel_job", {"job_id": job})
    jobs.cancel_job(companion, "owner", other["id"])
    go.set()
    _wait(lambda: not jobs.ACTIVE, what="workers end")


async def _expect_error(server, name, arguments):
    try:
        await server.call_tool(name, arguments)
    except Exception as exc:  # the SDK reports a rejected input as a tool error
        return str(exc)
    raise AssertionError("expected a tool error")


def test_an_agent_has_no_tool_to_apply_undo_accept_or_manage_services(project):
    companion, _ = project
    names = _tools(build_server(companion, "claude"))
    # Taking a file of the project into work (import_asset) is allowed: it copies, changes neither the
    # project nor any existing asset, and is written to the journal under the agent's name. Deciding
    # about results stays the owner's.
    forbidden = ("apply", "undo", "accept", "service", "approve")
    assert not [n for n in names if any(word in n for word in forbidden)], names
    assert "import_asset" in names and "list_assets" in names


def test_a_finished_job_is_only_a_preview_for_the_agent(project):
    companion, refs = project

    def quick(inputs, params, out):
        target = out / "result.bin"
        target.write_bytes(b"done")
        return {"result": target}

    jobs.register(jobs.Operation("u12-quick", "Быстрая работа", ["source"], Nothing, quick, ["result"]))
    server = build_server(companion, "claude")
    job = _call(server, "start_job", {"operation": "u12-quick", "inputs": refs}).split()[0]
    text = _wait(lambda: (t := _call(server, "job_status", {"job_id": job})) and "[preview]" in t and t, what="preview")
    assert "применяет он" in text
    assert jobs.asset_state(companion, "skin")["sha"] == refs["source"].split("@")[1], "the asset is unchanged"
