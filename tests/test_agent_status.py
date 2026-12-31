"""V-185: explicit local scope, live proofs and read-only delivery."""
from __future__ import annotations

import json
from pathlib import Path
import threading

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import answers, changes, jobs, questions, route, runs, work
from buildbible.onboarding.agent_status import Destination, Profile, snapshot
from buildbible.server import agent_status as adapter
from buildbible.server.app import create_app
from conftest import owner_client
from test_agent_runs import studio, _start


def config(studio):
    _, _, _, _, pid, tmp = studio
    profile = {"schema_version": 1, "projects": {pid: {"label": "Проект", "titles": {"T1": "Пример"},
               "stages": {"software:tests": "Тесты"}}}, "agents": {"bot": "Помощник", "claude": "Агент"}}
    path = tmp / "state" / "agent-status.json"
    path.write_text(json.dumps(profile), encoding="utf-8")
    return path, profile


def test_endpoint_is_owner_only_opt_in_and_does_not_read_arbitrary_projects(studio):
    app, client, _, companion, pid, tmp = studio
    url = "/api/agent-status"
    assert TestClient(app).get(url).status_code == 401
    assert client.get(url).status_code == 404
    path, profile = config(studio)
    assert client.get(url).headers["cache-control"] == "no-store"
    assert client.post(url, json={}).status_code == 405
    assert owner_client(create_app(tmp / "other" / "bb.db")).get(url).status_code == 404
    public = create_app(tmp / "state" / "bb.db", allowed_hosts=["testserver"])
    assert owner_client(public).get(url).status_code == 404
    profile["projects"]["absent"] = profile["projects"].pop(pid)
    path.write_text(json.dumps(profile))
    assert client.get(url).json()["partial"]
    assert client.get(url, params={"project_id": pid}).json()["rows"] == []
    path.write_text('{"bad":"private"}')
    assert client.get(url).status_code == 503
    assert "private" not in client.get(url).text


def test_claim_decision_and_question_are_separate_and_private(studio):
    _, client, _, root, _, _ = studio
    config(studio)
    route.set_route(root, "owner", "secret-plan", ["software"])
    claim = work.take(root, "bot", "T1", "secret-note", stage="software:tests")
    q = questions.ask_owner(root, "bot", "secret-question", about="T1")
    before = changes.read_events(root)
    packet = client.get("/api/agent-status").json()
    assert not packet["partial"]
    assert [r["state"] for r in packet["rows"]] == ["question", "assigned"]
    assert all(r["stage"] == "Тесты" and r["title"] == "Пример" for r in packet["rows"])
    assert "secret" not in json.dumps(packet) and str(root) not in str(packet)
    assert changes.read_events(root) == before
    questions.answer_agent(root, q["id"], "secret-answer")
    route.place_tasks(root, "owner", {"T1": "software:implementation"})
    result = work.report(root, "bot", "T1", "secret-result", claim_id=claim["id"])
    reviewed = client.get("/api/agent-status").json()["rows"]
    assert len(reviewed) == 1 and reviewed[0]["state"] == "review"
    assert reviewed[0]["stage"] == "software:implementation"
    assert "secret" not in str(reviewed)
    answers.decide(root, "T1", "return", result["id"], "secret-rework")
    assert client.get("/api/agent-status").json()["rows"][0]["state"] == "returned"
    result = work.report(root, "bot", "T1", "another result", claim_id=claim["id"])
    answers.decide(root, "T1", "accept", result["id"])
    assert client.get("/api/agent-status").json()["rows"] == []


def test_actual_studio_child_is_running_only_until_exit(studio, monkeypatch):
    _, client, _, root, pid, tmp = studio
    path, profile = config(studio)
    runner = runs.load_catalog()["runners"]["claude_code"]
    profile["agents"][runner["agent"]] = "Агент"
    path.write_text(json.dumps(profile))
    monkeypatch.setenv("FAKE_AGENT_MODE", "slow")
    monkeypatch.setenv("FAKE_AGENT_PIDS", str(tmp / "test-pids"))
    run = _start(client, pid, kind="task", item="T1", note="never-serialize").json()
    try:
        rows = client.get("/api/agent-status").json()["rows"]
        assert [(r["task"], r["evidence"], r["state"]) for r in rows] == [("T1", "run", "running")]
        assert rows[0]["stage"] is None
        assert "never-serialize" not in str(rows)
    finally:
        runs.cancel(root, run["id"])
    assert not any(r["state"] == "running" for r in client.get("/api/agent-status").json()["rows"])


def test_running_job_needs_live_context_and_agent(studio, monkeypatch):
    _, client, _, root, _, _ = studio
    config(studio)
    from pydantic import BaseModel

    class Empty(BaseModel):
        pass

    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def operation(inputs, params, out):
        started.set()
        release.wait(8)
        f = out / "out.txt"
        f.write_text("test")
        finished.set()
        return {"result": f}

    op = jobs.Operation("status-test", "Test", [], Empty, operation, ["result"])
    monkeypatch.setitem(jobs.OPERATIONS, op.id, op)
    job = jobs.start_job(root, "agent:bot", op.id, {}, {}, task="T1", background=True)
    try:
        assert started.wait(5)
        rows = client.get("/api/agent-status").json()["rows"]
        assert [(r["evidence"], r["state"], r["task"]) for r in rows] == [("job", "running", "T1")]
        with monkeypatch.context() as patch:
            patch.setattr(jobs, "ACTIVE", {})
            assert client.get("/api/agent-status").json()["rows"] == []
    finally:
        release.set()
        assert finished.wait(5)
        ctx = jobs.ACTIVE.get(jobs._key(root, job["id"]))
        if ctx:
            assert ctx.done.wait(5)


def test_corrupt_or_other_project_cannot_expose_an_assignment(studio):
    _, _, _, root, _, _ = studio
    _, profile = config(studio)
    work.take(root, "bot", "T1")
    p = Profile.model_validate(profile)
    assert snapshot(p, lambda _: root)["rows"][0]["state"] == "assigned"
    with changes._events_file(root).open("ab") as out:
        out.write(b"bad-json\n")
    result = snapshot(p, lambda _: root)
    assert result["partial"] and not result["rows"]


@pytest.mark.parametrize("data", [
    {"host": "-oTerm", "directory": "data"},
    {"host": "name", "directory": "ok\nrm target"},
    {"host": "name", "directory": "../../data"},
    {"host": "name", "directory": "data", "password": "no"},
])
def test_sftp_is_not_a_command_channel(data):
    with pytest.raises(ValueError):
        Destination.model_validate(data)


def test_ssh_destination_is_opt_in_atomic_and_noninteractive(tmp_path, monkeypatch):
    calls = []

    def sent(argv, **kwargs):
        assert json.loads((Path(kwargs["cwd"]) / "status.json").read_bytes()) == {"value": "payload"}
        assert "payload" not in str(argv)
        assert kwargs["timeout"] and not kwargs.get("shell")
        calls.append((argv, kwargs["input"].decode()))

    monkeypatch.setattr(adapter.subprocess, "run", sent)
    adapter.deliver(tmp_path, Destination(host="personal", directory=".local/share/display/state"), {"value": "payload"})
    args, batch = calls[0]
    assert args[-1] == "personal" and "-oStrictHostKeyChecking=yes" in args and "-oBatchMode=yes" in args
    lines = batch.splitlines()
    temp = lines[1].split()[-1]
    assert lines[2:] == [f"chmod 600 {temp}", f"rename {temp} buildbible.json"]
    assert not list(tmp_path.iterdir())


def test_lifespan_delivers_independently_of_get_and_stops(studio, monkeypatch):
    app, client, *_ = studio
    path, profile = config(studio)
    profile["sftp"] = {"host": "example", "directory": "private"}
    path.write_text(json.dumps(profile))
    done = threading.Event()
    calls = []

    def send(state, target, packet):
        calls.append(packet)
        done.set()

    monkeypatch.setattr(adapter, "deliver", send)
    with client:
        assert done.wait(5)
        assert client.get("/api/agent-status").status_code == 200
    assert len(calls) == 1 and calls[0]["schema"] == "buildbible.agent-status/1"

def test_scope_and_racing_updates_are_fail_closed(studio, monkeypatch):
    _, _, _, root, _, _ = studio
    _, profile = config(studio)
    p = Profile.model_validate(profile)
    work.take(root, "bot", "T1")
    questions.ask_owner(root, "hidden", "private question", about="T1")
    questions.ask_owner(root, "bot", "another question", about="a secret path /private")
    rows = snapshot(p, lambda _: root)["rows"]
    assert {r["agent"] for r in rows} == {"Помощник"}
    assert rows[0]["state"] == "question" and rows[0]["task"] is None
    assert "secret" not in str(rows)
    original = changes.read_events

    from itertools import count
    sequence = count()

    def append_during_projection(*args, **kwargs):
        return original(*args, **kwargs) + [{"id": str(next(sequence)), "by": "owner", "kind": "test",
                                            "at": changes._now(), "target": None, "text": "never sent"}]

    monkeypatch.setattr(changes, "read_events", append_during_projection)
    packet = snapshot(p, lambda _: root)
    assert packet["partial"] and not packet["rows"]


def test_untrusted_private_fields_stay_out_of_the_feed(studio):
    _, _, _, root, _, _ = studio
    _, profile = config(studio)
    changes._record(root, "agent:bot", "take", "hidden", "skip", private=True)
    changes._record(root, "agent:bot", "agent_question", "hidden", "skip", private=True)
    assert snapshot(Profile.model_validate(profile), lambda _: root)["rows"] == []


def test_a_partial_profile_does_not_shadow_other_projects(studio):
    _, _, _, root, _, _ = studio
    _, profile = config(studio)
    work.take(root, "bot", "T1")
    profile["projects"]["unrelated"] = {"label": "Другой проект"}
    out = snapshot(Profile.model_validate(profile), lambda _: root)
    assert out["partial"] and len(out["rows"]) == 1
    assert out["rows"][0]["project"] == "Проект"


def test_profile_created_after_start_is_picked_up_without_restarting(studio, monkeypatch):
    _, client, *_ = studio
    sent = threading.Event()
    monkeypatch.setattr(adapter, "INTERVAL", .05)
    monkeypatch.setattr(adapter, "deliver", lambda *_: sent.set())
    with client:
        assert not sent.wait(.15)
        path, profile = config(studio)
        profile["sftp"] = {"host": "example", "directory": "private"}
        path.write_text(json.dumps(profile))
        assert sent.wait(5)
