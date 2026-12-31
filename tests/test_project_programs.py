"""Programs of a project: the owner starts them from the project's page instead of hunting for a launcher.

The "programs" here are tiny Python scripts; projects are made-up folders in the test's temp directory.
"""
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import services
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding import proctree
from buildbible.onboarding.proctree import pid_alive
from buildbible.server.app import create_app
from conftest import owner_client

# Writes its last argument into the file named by the first one, then stays up like an editor would.
CODE = "import sys, time; open(sys.argv[1], 'w', encoding='utf-8').write(sys.argv[2]); time.sleep(120)"


def _wait(predicate, timeout=30.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timeout: {what}")


def _program(marker, said="up", **extra):
    return {"kind": "program", "title": "Редактор", "start": {"argv": [sys.executable, "-c", CODE, str(marker), said]}, **extra}


def _pid(state, ident, project=None):
    return json.loads(services._record_file(state, ident, project).read_text(encoding="utf-8"))["pid"]


@pytest.fixture
def state(tmp_path):
    directory = tmp_path / "state"
    yield directory
    for ident in list(services.registered(directory)) if services.registry_path(directory).is_file() else []:
        try:
            services.stop(directory, ident)
        except ValueError:
            pass


@pytest.fixture
def two_projects(tmp_path, state):
    products = {}
    for pid in ("alpha", "beta"):
        product = tmp_path / pid
        product.mkdir()
        (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
        adopt_project(product, tmp_path / f"{pid}-bb", project_id=pid, db_path=state / "buildbible.db")
        products[pid] = product.resolve()
    return products


def test_a_program_runs_while_its_process_lives_and_only_ours_is_stopped(tmp_path, state):
    marker = tmp_path / "marker.txt"
    services.add(state, "editor", _program(marker))
    row = services.list_services(state)[0]
    assert (row["kind"], row["state"], row["can_start"], row["per_project"]) == ("program", "stopped", True, False)
    started = services.start(state, "editor")
    assert started["result"] == "started" and started["state"] == "running" and started["started_by_us"]
    _wait(marker.exists, what="the program wrote its marker")
    pid = _pid(state, "editor")
    assert services.start(state, "editor")["result"] == "already_running" and _pid(state, "editor") == pid, \
        "a second click starts nothing"
    assert services.start(state, "editor", "any-project")["result"] == "already_running", \
        "a program whose command does not name the product is one for all projects"
    stopped = services.stop(state, "editor")
    assert stopped["result"] == "stopped" and stopped["state"] == "stopped" and not pid_alive(pid)
    with pytest.raises(ValueError, match="was not started by BuildBible"):
        services.stop(state, "editor")


def test_a_program_that_is_not_on_this_computer_is_named_not_offered(tmp_path, state):
    gone = tmp_path / "uninstalled" / "editor.exe"
    services.add(state, "absent", {"kind": "program", "title": "Удалённая", "start": {"argv": [str(gone)]}})
    services.add(state, "by-path", {"kind": "program", "title": "Из PATH", "start": {"argv": ["editor", "{product}"]}})
    services.add(state, "here", _program(tmp_path / "marker.txt"))
    rows = {r["id"]: r for r in services.list_services(state)}
    assert rows["absent"]["missing"] == str(gone), "the owner sees which file is not there"
    assert rows["by-path"]["missing"] is None and rows["here"]["missing"] is None, \
        "a launcher found through PATH or a path with {product} is not judged"
    with pytest.raises(ValueError, match="did not start"):
        services.start(state, "absent")


def test_what_buildbible_starts_gets_no_window_on_the_owners_screen(tmp_path, state, monkeypatch):
    """Started detached on Windows, a launcher's real program (a virtual environment's python.exe, a
    .cmd) had no console to inherit and got a visible terminal window for every start."""
    calls = []
    real = services.subprocess.Popen

    def spy(argv, **kwargs):
        calls.append(kwargs)
        return real(argv, **kwargs)

    monkeypatch.setattr(services.subprocess, "Popen", spy)
    services.add(state, "editor", _program(tmp_path / "marker.txt"))
    services.start(state, "editor")
    started = calls[0]
    if os.name == "nt":
        flags = started["creationflags"]
        assert flags & 0x08000000, "CREATE_NO_WINDOW: a hidden console the whole process tree shares"
        assert not flags & 0x00000008, "not DETACHED_PROCESS: its children would open a terminal window"
        assert flags == services.HIDDEN_CONSOLE
    else:
        assert started["start_new_session"] is True
    assert started["stdin"] == services.subprocess.DEVNULL and started["stdout"] is not None, "output goes to the log"


@pytest.mark.parametrize("change", [
    {"health_url": "http://127.0.0.1:9/health"},  # an entry with an address is a service
    {"open_url": "http://127.0.0.1:9/"},
    {"start": None},  # a program without a command can never run
    {"kind": "shell"},
    {"projects": "alpha"},
    {"projects": ["../outside"]},
    {"start": {"argv": ["x"], "cwd": "relative/{product}"}},
])
def test_registration_refuses_entries_that_make_no_sense(tmp_path, state, change):
    spec = {k: v for k, v in {**_program(tmp_path / "m"), **change}.items() if v is not None}
    with pytest.raises(ValueError):
        services.add(state, "bad", spec)
    assert not services.registry_path(state).is_file()
    with pytest.raises(ValueError):  # the address a service is opened at stays on this computer too
        services.add(state, "web", {"title": "Сайт", "health_url": "http://127.0.0.1:9/", "open_url": "http://example.com/"})


def test_entries_are_shown_for_their_projects_and_started_for_the_project_asked(tmp_path, state, two_projects):
    marker = tmp_path / "marker.txt"
    services.add(state, "editor", _program(marker, said="{product}"))  # every project, started per project
    services.add(state, "alpha-only", {**_program(tmp_path / "only.txt"), "title": "Сборка", "projects": ["alpha"]})
    services.add(state, "shared", {"title": "Общая служба", "health_url": "http://127.0.0.1:9/health",
                                   "open_url": "http://127.0.0.1:9/"})
    assert [r["id"] for r in services.list_services(state, "alpha")] == ["alpha-only", "editor", "shared"]
    assert [r["id"] for r in services.list_services(state, "beta")] == ["editor", "shared"]
    assert next(r for r in services.list_services(state) if r["id"] == "shared")["open_url"] == "http://127.0.0.1:9/"
    with pytest.raises(ValueError, match="страницы проекта"):
        services.start(state, "editor")  # the command names the product: there is no project to take it from
    with pytest.raises(ValueError, match="не записана для проекта beta"):
        services.start(state, "alpha-only", "beta", two_projects["beta"])

    assert services.start(state, "editor", "alpha", two_projects["alpha"])["result"] == "started"
    _wait(lambda: marker.exists() and marker.read_text(encoding="utf-8") == str(two_projects["alpha"]),
          what="the program got alpha's product folder")
    alpha_pid = _pid(state, "editor", "alpha")
    by_project = {p: next(r for r in services.list_services(state, p) if r["id"] == "editor")["state"]
                  for p in ("alpha", "beta")}
    assert by_project == {"alpha": "running", "beta": "stopped"}
    assert services.start(state, "editor", "beta", two_projects["beta"])["result"] == "started"
    beta_pid = _pid(state, "editor", "beta")
    whole = next(r for r in services.list_services(state) if r["id"] == "editor")
    assert whole["state"] == "running" and whole["running_for"] == ["alpha", "beta"] and whole["per_project"]

    assert services.stop(state, "editor", "alpha")["result"] == "stopped"
    assert not pid_alive(alpha_pid) and pid_alive(beta_pid), "stopping for one project leaves the other's program"
    assert services.stop(state, "editor")["result"] == "stopped" and not pid_alive(beta_pid), \
        "the machine-wide stop ends every process of the entry"
    with pytest.raises(ValueError, match="Bad project id"):
        services.list_services(state, "../x")


def test_a_number_given_to_another_program_is_not_stopped_as_ours(tmp_path, state):
    """After a restart of the computer the number of a program of ours goes to any other one: «Остановить» would end it."""
    marker = tmp_path / "marker.txt"
    services.add(state, "editor", _program(marker))
    services.start(state, "editor")
    _wait(marker.exists, what="the program wrote its marker")
    pid, record = _pid(state, "editor"), services._record_file(state, "editor")
    written = record.read_text(encoding="utf-8")
    ours = json.loads(written)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        others = [{**ours, "pid": other.pid}] if ours["born"] else []
        if proctree.WINDOWS:  # a record of an older version has no mark: the time tells
            others.append({**ours, "born": None, "started_at": time.time() - 3600})
        assert others or not sys.platform.startswith(("win", "linux"))
        for stale in others:
            record.write_text(json.dumps(stale), encoding="utf-8")
            assert services.started_pids(state) == []
            with pytest.raises(ValueError, match="was not started by BuildBible"):
                services.stop(state, "editor")
            assert pid_alive(stale["pid"]), "somebody else's program goes on"
        # the clock of the computer was put right since: ours stays ours
        if ours["born"]:
            record.write_text(json.dumps({**ours, "started_at": time.time() - 3600}), encoding="utf-8")
            assert services.started_pids(state) == [pid]
    finally:
        other.kill()
        other.wait()
        record.write_text(written, encoding="utf-8")
        assert services.started_pids(state) == [pid]
        assert services.stop(state, "editor")["result"] == "stopped" and not pid_alive(pid)


def test_the_project_page_lists_starts_and_stops_through_owner_routes(tmp_path, state, two_projects):
    marker = tmp_path / "marker.txt"
    services.add(state, "editor", _program(marker, said="{product}", projects=["alpha"]))
    app = create_app(state / "buildbible.db")
    assert TestClient(app).get("/api/services?project=alpha").status_code == 401
    assert TestClient(app).post("/api/services/editor/start?project=alpha").status_code == 401
    owner = owner_client(app)
    assert [r["id"] for r in owner.get("/api/services?project=alpha").json()["services"]] == ["editor"]
    assert owner.get("/api/services?project=beta").json()["services"] == []
    assert owner.get("/api/services?project=nobody").status_code == 404
    assert owner.post("/api/services/editor/start?project=nobody").status_code == 404
    assert owner.post("/api/services/editor/start").status_code == 422, "needs a project: the command names its folder"
    assert owner.post("/api/services/editor/start?project=beta").status_code == 422, "not registered for beta"
    started = owner.post("/api/services/editor/start?project=alpha")
    assert started.status_code == 202 and started.json()["result"] == "started"
    _wait(lambda: marker.exists() and marker.read_text(encoding="utf-8") == str(two_projects["alpha"]), what="started")
    assert owner.get("/api/services?project=alpha").json()["services"][0]["state"] == "running"
    assert owner.get("/api/services").json()["services"][0]["running_for"] == ["alpha"]
    assert owner.post("/api/services/editor/stop?project=alpha").json()["result"] == "stopped"
    assert owner.get("/api/services?project=alpha").json()["services"][0]["state"] == "stopped"


def test_the_owner_registers_and_starts_a_program_from_the_command_line(tmp_path, state, two_projects, monkeypatch, capsys):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    marker = tmp_path / "marker.txt"
    assert cli.main(["service", "add", "editor", "--kind", "program", "--title", "Редактор", "--project", "alpha",
                     "--", sys.executable, "-c", CODE, str(marker), "{product}"]) == 0
    assert services.registered(state)["editor"]["projects"] == ["alpha"]
    assert cli.main(["service", "list", "--project", "alpha"]) == 0
    out = capsys.readouterr().out
    assert "Редактор" in out and "program" in out and "alpha" in out
    assert cli.main(["service", "list", "--project", "beta"]) == 0
    assert "Редактор" not in capsys.readouterr().out
    assert cli.main(["service", "start", "editor", "--project", "alpha"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == "started"
    _wait(lambda: marker.exists() and marker.read_text(encoding="utf-8") == str(two_projects["alpha"]), what="started")
    assert cli.main(["service", "stop", "editor", "--project", "alpha"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == "stopped"


def test_a_stopped_service_is_known_at_once_and_a_running_one_answers():
    """Windows knocks at a closed port for two seconds; a screen asks for every stopped service at each reading."""
    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/health" else 503)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    assert services.probe(address + "/health") is True
    assert services.probe(address + "/broken") is False, "something stands there, but it is not well"
    server.shutdown()
    server.server_close()
    asked = time.monotonic()
    assert services.probe(address + "/health") is False
    assert time.monotonic() - asked < 1.5
