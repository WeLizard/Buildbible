"""V-186: real stdio transports plus the owner's read-only projection."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time

from buildbible.onboarding import answers, changes, mcp_presence as presence, questions, route, work
from buildbible.onboarding.agent_status import load_profile, snapshot
from test_mcp_server import _project, _session_run, _text
from test_profile_mcp import _make_product, _run_profile, _install_test_workbench


def configure(tmp, root, monkeypatch, enabled=True):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp))
    for k in ("BUILDBIBLE_RUN_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    pid = json.loads((root / ".buildbible/project.json").read_bytes())["id"]
    (tmp / "agent-status.json").write_text(json.dumps({
        "schema_version": 1, "projects": {pid: {"label": "Пример"}},
        "agents": {"claude": "Агент", "codex": "Другой"}, "mcp_sessions": enabled
    }), encoding="utf-8")

    def get():
        result = snapshot(load_profile(tmp), lambda _: root, state=tmp)
        assert not result["partial"]
        assert "secret" not in json.dumps(result)
        return result["rows"]
    return get


def test_stdio_question_report_and_decision_link_to_the_exact_session(tmp_path, monkeypatch):
    root = _project(tmp_path)
    get = configure(tmp_path, root, monkeypatch)
    route.set_route(root, "owner", "plan", ["software"])
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "secret-external-session")

    async def steps(session):
        assert not get()  # initialization alone is not work
        async def call(name, **args):
            r = await session.call_tool(name, args)
            assert not r.model_dump(by_alias=True)["isError"], _text(r)
        await call("ask_owner", question="secret unrelated question", about="T1")
        q, = get()
        assert q["session"] and q["task"] is None and q["stage"] is None
        questions.answer_agent(root, questions.agent_questions(changes.read_events(root))[-1]["id"], "reply")
        await call("take_task", task_id="T1", stage="software:tests")
        r, = get()
        assert (r["agent"], r["task"], r["stage"]) == ("Агент", "T1", "software:tests")
        assert r["state"] == "recent" and r["activity"] == "task"
        sid = r["session"]
        assert len(sid) == 8
        await call("project_brief")
        assert get()[0]["session"] == sid and get()[0]["task"] == "T1"
        await call("task_status", task_id="T1")
        assert get()[0]["task"] == "T1"
        presence.hook(root, "claude", "Stop", "secret-external-session")
        assert [x["state"] for x in get()] == ["assigned"]
        await call("agent_entry", task_id="T1")
        assert get()[0]["task"] == "T1" and get()[0]["session"] == sid
        await call("ask_owner", question="secret question", about="T1")
        q = next(x for x in get() if x["state"] == "question")
        assert q["session"] == sid and q["task"] == "T1"
        questions.answer_agent(root, questions.agent_questions(changes.read_events(root))[-1]["id"], "secret reply")
        assert [x["state"] for x in get()] == ["assigned"]
        await call("project_brief")
        assert get()[0]["task"] == "T1"
        await call("report_result", task_id="T1", summary="secret result")
        r, = get()
        assert r["state"] == "review" and r["session"] == sid
        ref = work.work_state(changes.read_events(root))["T1"]["claim"]["result_id"]
        answers.decide(root, "T1", "accept", ref)
        assert not get()

    asyncio.run(_session_run(root, steps))
    assert b"secret" not in presence._db(tmp_path).read_bytes()


def test_simultaneous_transports_abort_stop_and_generation(tmp_path, monkeypatch):
    root = _project(tmp_path)
    get = configure(tmp_path, root, monkeypatch)
    focus = work.take(root, "claude", "T1")

    class Server:
        def tool(self):
            return lambda fn: fn

    def begin(identity):
        tools = presence.ObservedTools(Server(), "claude", root)
        tools.identity = identity
        @tools.tool()
        def take_task():
            presence.receipt(focus)
        take_task()
        return tools

    a, b = begin("first"), begin("second")
    rows = get()
    assert len({r["session"] for r in rows}) == 2
    assert {r["task"] for r in rows} == {"T1"}
    call = a.begin("use_tool", {})
    try:
        assert sorted(r["state"] for r in get()) == ["recent", "running"]
        presence.hook(root, "claude", "Stop", "second")
        assert [r["state"] for r in get()] == ["running"]
        with sqlite3.connect(presence._db(tmp_path)) as db:
            db.execute("UPDATE calls SET at=?", (time.time()-91,))
        assert not any(r["state"] == "running" for r in get())
        with sqlite3.connect(presence._db(tmp_path)) as db:
            db.execute("UPDATE calls SET at=?", (time.time()-305,))
        assert get()[0]["state"] == "assigned"
    finally:
        call.finish(False)
    begin("third")
    result = work.report(root, "claude", "T1", "secret")
    assert [r["state"] for r in get()] == ["review"] and "session" not in get()[0]
    answers.decide(root, "T1", "accept", result["id"])
    assert not get()


def test_disabled_and_studio_owned_runs_write_nothing(tmp_path, monkeypatch):
    root = _project(tmp_path)
    get = configure(tmp_path, root, monkeypatch, enabled=False)
    tools = presence.ObservedTools(None, "codex", root)
    assert tools.begin("use_tool", {}) is None
    get = configure(tmp_path, root, monkeypatch)
    assert presence.ObservedTools(None, "other", root).begin("take_task", {}) is None
    monkeypatch.setenv("BUILDBIBLE_RUN_ID", "internal")
    assert tools.begin("use_tool", {}) is None
    assert not get() and not presence._db(tmp_path).exists()


def test_profile_stdio_respects_allowlist(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    product, root = _make_product(tmp_path, "pilot", state / "buildbible.db")
    other, _ = _make_product(tmp_path, "other", state / "buildbible.db")
    _install_test_workbench(state, tmp_path / "plugin", other)
    monkeypatch.setenv("BB_TEST_OTHER_PRODUCT", str(other))
    get = configure(state, root, monkeypatch)

    async def steps(session):
        await session.call_tool("list_projects", {})
        await session.call_tool("agent_entry", {"project_id": "other"})
        assert not get()
        await session.call_tool("agent_entry", {"project_id": "pilot"})
        r, = get()
        assert r["agent"] == "Другой" and r["task"] is None and r["state"] == "recent"
    asyncio.run(_run_profile(state, product, tmp_path / "plugin", steps, project_ids=["pilot"]))


def test_sender_reacts_to_session_activity_without_polling_the_api(tmp_path, monkeypatch):
    from buildbible.server import agent_status as adapter
    import threading
    from conftest import owner_client
    from buildbible.server.app import create_app

    root = _project(tmp_path)
    configure(tmp_path, root, monkeypatch)
    path = tmp_path / "agent-status.json"
    d = json.loads(path.read_bytes())
    d["sftp"] = {"host": "example", "directory":"private"}
    path.write_text(json.dumps(d), encoding="utf-8")
    initial, changed = threading.Event(), threading.Event()

    def send(state, target, packet):
        (changed if any(r["evidence"] == "mcp" for r in packet["rows"]) else initial).set()

    monkeypatch.setattr(adapter, "MCP_POLL", .05)
    monkeypatch.setattr(adapter, "deliver", send)
    client = owner_client(create_app(tmp_path / "bb.db"))
    with client:
        assert initial.wait(5)
        call = presence.ObservedTools(None, "codex", root).begin("use_tool", {})
        try:
            assert changed.wait(5)
        finally:
            call.finish(True)
