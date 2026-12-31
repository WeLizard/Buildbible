"""A.2: the owner gives work to an agent from the Studio; BuildBible runs it and shows what it does.

A fake client (``fake_agent_cli.py``) speaks the stream-json shape of a headless CLI and calls the
project's real BuildBible MCP server from the config the run writes. The catalog under test is the
real data entry with only the program swapped for the fake: argv comes from data, never from HTTP.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import changes, runs
from buildbible.onboarding.attention import attention
from buildbible.onboarding.proctree import pid_alive
from buildbible.onboarding.questions import ask_owner
from buildbible.server.app import create_app
from conftest import owner_client
from test_route_studio import _said, _snapshot

ROOT = Path(__file__).resolve().parents[1]
FAKE = Path(__file__).resolve().parent / "fake_agent_cli.py"


def _catalog(tmp_path, **override):
    data = json.loads((ROOT / "catalog" / "agent_runners.json").read_text(encoding="utf-8"))
    runner = next(r for r in data["runners"] if r["id"] == "claude_code")
    runner.update({"program": sys.executable, "argv": [str(FAKE)] + runner["argv"], **override})
    path = tmp_path / "runners.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def studio(tmp_path, monkeypatch):
    product = tmp_path / "product"
    product.mkdir()
    (product / "README.md").write_text("# Demo\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Первая задача.**\n", encoding="utf-8")
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       cwd=product, capture_output=True, check=True)
    monkeypatch.setenv("BUILDBIBLE_AGENT_RUNNERS", str(_catalog(tmp_path)))
    monkeypatch.setenv("FAKE_AGENT_LOG", str(tmp_path / "agent.log"))
    monkeypatch.setenv("CLAUDECODE", "1")  # the Studio may itself run inside a client session
    monkeypatch.delenv("FAKE_AGENT_MODE", raising=False)
    app = create_app(tmp_path / "state" / "bb.db")
    client = owner_client(app)
    data = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "companion")}).json()
    yield app, client, product, Path(data["companion"]), data["project_id"], tmp_path
    runs.stop_all("shutdown")


def _wait(client, pid, run_id, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view = client.get(f"/api/connected/{pid}/runs/{run_id}").json()
        if view["run"]["status"] != "running":
            return view
        time.sleep(0.1)
    raise AssertionError("the run did not finish")


def _calls(tmp_path):
    return [json.loads(l) for l in (tmp_path / "agent.log").read_text(encoding="utf-8").splitlines()]


def _start(client, pid, **body):
    return client.post(f"/api/connected/{pid}/runs", json={"runner": "claude_code", **body})


def test_catalog_is_data_and_never_skips_permissions(tmp_path):
    cat = runs.load_catalog(ROOT / "catalog" / "agent_runners.json")
    claude = cat["runners"]["claude_code"]
    flat = json.dumps(claude["argv"])
    assert "dangerously" not in flat and "bypassPermissions" not in flat
    assert "Edit" in claude["modes"]["read"]["denied"] and "Bash" in claude["modes"]["read"]["denied"]
    assert "Edit" not in claude["modes"]["read"]["builtin_tools"]
    for bad in ({"argv": ["--dangerously-skip-permissions"]}, {"argv": ["{shell}"]},
                {"modes": {"read": {"permission_mode": "bypassPermissions"}, "edit": {}}}, {"format": "html"}):
        path = _catalog(tmp_path, **bad)
        with pytest.raises(ValueError):
            runs.load_catalog(path)
    # A group with an empty value is dropped whole; other placeholders are filled.
    assert runs.expand_argv(["-p", ["--resume", "{session_id}"], "--max-turns", "{max_turns}"],
                            {"session_id": "", "max_turns": "5"}) == ["-p", "--max-turns", "5"]


def test_only_the_owner_gives_work_and_the_request_carries_no_command(studio):
    app, client, product, companion, pid, tmp = studio
    anon = TestClient(app)
    assert anon.get(f"/api/connected/{pid}/runs").status_code == 401
    assert anon.post(f"/api/connected/{pid}/runs", json={"runner": "claude_code", "kind": "free", "note": "x"}).status_code == 401
    assert anon.post(f"/api/connected/{pid}/agent-questions/e-x/answer", json={"text": "x"}).status_code == 401
    for body in ({"kind": "free", "note": "x", "argv": ["calc.exe"]}, {"kind": "free", "note": "x", "program": "sh"},
                 {"kind": "shell", "note": "x"}, {"kind": "task", "item": "NOPE"}, {"kind": "free", "note": ""},
                 {"kind": "free", "note": "x", "allow_edits": "yes"}):
        assert _start(client, pid, **body).status_code == 422, body
    assert client.post(f"/api/connected/{pid}/runs", json={"runner": "nope", "kind": "free", "note": "x"}).status_code == 422
    assert not (companion / "runs").exists() or not any((companion / "runs").iterdir())
    assert client.get(f"/api/connected/{pid}/runs/../../etc").status_code in (404, 422)
    assert client.get(f"/api/connected/{pid}/runs/r-bad").status_code == 422


def test_a_run_streams_into_the_companion_and_lands_in_the_journal(studio):
    app, client, product, companion, pid, tmp = studio
    before = _snapshot(product)
    started = _start(client, pid, kind="task", item="T1", note="Сначала прочитай README")
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]
    view = _wait(client, pid, run_id)
    run = view["run"]
    assert run["status"] == "finished" and run["turns"] == 3 and run["cost_usd"] == 0.0123
    assert run["session_id"] == "fake-session-0001" and run["connected"] is True
    assert run["result"] == "Итог: задал вопрос владельцу."
    folder = companion / "runs" / run_id
    assert (folder / "events.jsonl").is_file() and (folder / "run.json").is_file() and (folder / "mcp.json").is_file()
    kinds = [s["kind"] for s in view["steps"]]
    assert kinds[:2] == ["start", "say"] and "result" in kinds
    tools = [s for s in view["steps"] if s["kind"] == "tool"]
    assert tools[0]["text"] == "читает README.md", "paths are shown relative to the product"
    assert tools[1]["tool"] == "bb:ask_owner" and tools[1]["text"].startswith("спрашивает вас: Для кого")
    results = [s for s in view["steps"] if s["kind"] == "tool_result"]
    assert results[1]["ok"] and "передан владельцу" in results[1]["text"], "the real MCP server answered"

    # Started from data in the product folder, read-only tools, no client session marker, temp on the run.
    call = _calls(tmp)[0]
    argv = call["argv"]
    assert Path(call["cwd"]).resolve() == product.resolve()
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob,TodoWrite"
    assert "Edit" in argv[argv.index("--disallowedTools") + 1].split(",")
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk" and "--strict-mcp-config" in argv
    assert "--resume" not in argv and call["claudecode"] is None
    assert Path(call["temp"]).resolve().is_relative_to(folder.resolve()) and call["run_env"] == run_id
    assert "T1" in call["prompt"] and "Первая задача" in call["prompt"] and "Только чтение" in call["prompt"]
    assert "Сначала прочитай README" in call["prompt"] and "ask_owner" in call["prompt"]

    events = changes.read_events(companion)
    mine = [e for e in events if e.get("run") == run_id]
    assert [e["kind"] for e in mine] == ["agent_run_started", "agent_question", "agent_run_finished"]
    assert mine[0]["by"] == "owner" and mine[0]["target"] == "T1"
    assert mine[1]["by"] == "agent:claude" and mine[1]["target"] == "T1", "the question is about the run's item"
    assert view["questions"][0]["title"] == "Для кого этот проект?"
    waits = attention(companion)["items"]
    assert any(i["kind"] == "agent_question" and i["run"] == run_id for i in waits)
    assert _snapshot(product) == before and run["product_changed"] is False
    listed = client.get(f"/api/connected/{pid}/runs").json()
    assert listed["runs"][0]["id"] == run_id and listed["active"] is None
    assert listed["runners"][0]["id"] == "claude_code" and listed["runners"][0]["available"]
    assert "agent_run_started" in client.get(f"/api/connected/{pid}").json()["kind_labels"]


def test_editing_the_product_needs_the_owners_tick(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    run_id = _start(client, pid, kind="free", note="Поправь опечатку в README", allow_edits=True).json()["id"]
    _wait(client, pid, run_id)
    argv = _calls(tmp)[0]["argv"]
    tools = argv[argv.index("--tools") + 1].split(",")
    assert {"Edit", "Write", "Bash"} <= set(tools)
    allowed = argv[argv.index("--allowedTools") + 1]
    assert "Bash(git status:*)" in allowed and "Bash(*)" not in allowed and "Bash," not in allowed + ","
    assert "Bash(git push:*)" in argv[argv.index("--disallowedTools") + 1]
    assert "разрешил менять файлы" in _calls(tmp)[0]["prompt"]
    started = next(e for e in changes.read_events(companion) if e.get("run") == run_id)
    assert started["allow_edits"] is True


def test_the_owner_sees_which_files_the_agent_read_and_changed_and_how(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "edit")
    run_id = _start(client, pid, kind="free", note="Добавь вторую задачу", allow_edits=True).json()["id"]
    _wait(client, pid, run_id)
    before = _snapshot(product)
    got = client.get(f"/api/connected/{pid}/runs/{run_id}/files")
    assert got.status_code == 200, got.text
    files = got.json()
    assert files["git"] is True and files["running"] is False
    changed = {r["path"]: r for r in files["changed"]}
    beside = next(p for p in changed if p.endswith("beside.txt"))
    assert set(changed) == {"TASKS.md", "notes/new.md", beside}, "a refused Edit of README.md is no change"
    assert changed["TASKS.md"]["state"] == "M" and changed["TASKS.md"]["read"] == 1, "read and changed: one row"
    assert changed["TASKS.md"]["changed_before"] is False
    assert changed["notes/new.md"]["state"] == "??" and changed["notes/new.md"]["inside"] is True
    assert changed[beside]["inside"] is False and changed[beside]["state"] is None
    read = {r["path"]: r for r in files["read"]}
    assert "README.md" in read and read["README.md"]["inside"] is True
    outside = [r for r in files["read"] if not r["inside"]]
    assert len(outside) == 1 and outside[0]["path"].endswith("outside.txt") and outside[0]["state"] is None

    diff = client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff", params={"path": "TASKS.md"}).json()
    assert "+- [ ] **T2 Вторая задача.**" in diff["diff"] and diff["cut"] is False
    new = client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff", params={"path": "notes/new.md"}).json()
    assert new["diff"].startswith("новый файл") and "+Заметка агента" in new["diff"]
    # A committed change still shows: the difference is with the commit the run started on.
    for args in (["add", "TASKS.md"], ["commit", "-qm", "agent"]):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       cwd=product, capture_output=True, check=True)
    after = client.get(f"/api/connected/{pid}/runs/{run_id}/files").json()
    assert {r["path"]: r["state"] for r in after["changed"]}["TASKS.md"] == "committed"
    assert "T2" in client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff", params={"path": "TASKS.md"}).json()["diff"]

    # Only files the agent changed, only inside the project, only runs that exist.
    for bad in ("README.md", "../outside.txt", str(tmp / "outside.txt"), "nope.md", "../beside.txt", str(tmp / "beside.txt")):
        r = client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff", params={"path": bad})
        assert r.status_code == 422, (bad, r.text)
    assert client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff").status_code == 422
    assert client.get(f"/api/connected/{pid}/runs/r-20260101-000000-abcdef/files").status_code == 404
    assert TestClient(app).get(f"/api/connected/{pid}/runs/{run_id}/files").status_code == 401
    assert _snapshot(product) == before, "looking changes nothing in the product"
    # A file inside a folder git does not track is said so, not «as at the start».
    (product / ".gitignore").write_text("notes/\n", encoding="utf-8")
    after = client.get(f"/api/connected/{pid}/runs/{run_id}/files").json()
    assert {r["path"]: r["state"] for r in after["changed"]}["notes/new.md"] == "!!"


def test_a_file_changed_before_the_run_is_flagged_and_a_deleted_one_still_shows(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    (product / "TASKS.md").write_text("- [ ] **T1 Первая задача, правка владельца.**\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_AGENT_MODE", "edit")
    run_id = _start(client, pid, kind="free", note="Добавь вторую задачу", allow_edits=True).json()["id"]
    _wait(client, pid, run_id)
    changed = {r["path"]: r for r in client.get(f"/api/connected/{pid}/runs/{run_id}/files").json()["changed"]}
    assert changed["TASKS.md"]["changed_before"] is True and changed["notes/new.md"]["changed_before"] is False
    # Deleted and committed since the start: still a difference with the start, not «no file».
    for args in (["rm", "-qf", "TASKS.md"], ["commit", "-qm", "drop"]):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       cwd=product, capture_output=True, check=True)
    diff = client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff", params={"path": "TASKS.md"}).json()
    assert "-- [ ] **T1 Первая задача.**" in diff["diff"]
    # A new binary file is not dumped as text.
    (product / "notes" / "new.md").write_bytes(b"\x00\x01\x02 binary")
    binary = client.get(f"/api/connected/{pid}/runs/{run_id}/files/diff", params={"path": "notes/new.md"}).json()
    assert binary["binary"] is True and binary["diff"] == ""


def test_an_ended_conversation_is_unread_until_the_owner_reads_it(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    run_id = _start(client, pid, kind="free", note="Прочитай README").json()["id"]
    _wait(client, pid, run_id)
    listed = lambda: next(r for r in client.get(f"/api/connected/{pid}/runs").json()["runs"] if r["id"] == run_id)
    waiting = lambda: [i for i in attention(companion)["items"] if i["kind"] == "run_done"]
    assert listed()["unread"] is True
    assert [i["target"] for i in waiting()] == [run_id] and waiting()[0]["text"] == "Итог: задал вопрос владельцу."
    events = len(changes.read_events(companion))
    seen = client.post(f"/api/connected/{pid}/runs/{run_id}/seen", json={"seen": True})
    assert seen.status_code == 200 and seen.json()["unread"] is False
    assert listed()["unread"] is False and not waiting()
    assert len(changes.read_events(companion)) == events, "a read mark is not a change of the work"
    assert client.post(f"/api/connected/{pid}/runs/{run_id}/seen", json={"seen": False}).json()["unread"] is True
    assert listed()["unread"] is True and waiting()
    # Read, then the conversation goes on (more of its stream): unread again.
    client.post(f"/api/connected/{pid}/runs/{run_id}/seen", json={"seen": True})
    with (companion / "runs" / run_id / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "ещё"}]}}) + "\n")
    assert listed()["unread"] is True
    # A run from before the read marks counts as read; the owner can still mark it unread.
    path = companion / "runs" / run_id / "run.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary.pop("read_marks")
    path.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (companion / "runs" / run_id / "seen.json").unlink()
    assert listed()["unread"] is False and not waiting()
    assert client.post(f"/api/connected/{pid}/runs/{run_id}/seen", json={"seen": False}).json()["unread"] is True
    for bad in ({}, {"seen": "yes"}, {"seen": True, "extra": 1}):
        assert client.post(f"/api/connected/{pid}/runs/{run_id}/seen", json=bad).status_code == 422
    assert client.post(f"/api/connected/{pid}/runs/r-20260101-000000-abcdef/seen", json={"seen": True}).status_code == 404
    assert TestClient(app).post(f"/api/connected/{pid}/runs/{run_id}/seen", json={"seen": True}).status_code == 401


def test_the_owner_turns_phone_notifications_off_for_one_conversation(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    run_id = _start(client, pid, kind="free", note="Прочитай README").json()["id"]
    _wait(client, pid, run_id)
    ask_owner(companion, "claude", "Какой цвет?", run_id=run_id)  # a question asked in this conversation
    conv = f"/api/connected/{pid}/runs/{run_id}"
    about = lambda: [i for i in attention(companion)["items"]
                     if (i["kind"] == "run_done" and i["target"] == run_id) or i.get("run") == run_id]
    assert {i["kind"] for i in about()} == {"run_done", "agent_question"} and not any(i["quiet"] for i in about())
    assert client.get(conv).json()["run"]["quiet"] is False
    events = len(changes.read_events(companion))
    assert client.post(f"{conv}/quiet", json={"quiet": True}).json() == {"id": run_id, "quiet": True}
    assert client.get(conv).json()["run"]["quiet"] is True
    assert len(about()) >= 2 and all(i["quiet"] for i in about()), "it still waits in «Ждут меня», only no notification"
    assert len(changes.read_events(companion)) == events, "the owner's own mark, not a change of the work"
    assert client.post(f"{conv}/quiet", json={"quiet": False}).json()["quiet"] is False
    assert not any(i["quiet"] for i in about()) and not (companion / "runs" / run_id / "quiet.json").exists()
    assert runs.is_quiet(companion, "../" + run_id) is False and runs.is_quiet(companion, None) is False
    for bad in ({}, {"quiet": "yes"}, {"quiet": True, "extra": 1}):
        assert client.post(f"{conv}/quiet", json=bad).status_code == 422
    assert client.post(f"/api/connected/{pid}/runs/r-20260101-000000-abcdef/quiet", json={"quiet": True}).status_code == 404
    assert TestClient(app).post(f"{conv}/quiet", json={"quiet": True}).status_code == 401


def _until(read, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = read()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("waited in vain")


def test_a_full_conversation_is_summed_up_and_goes_on_in_a_new_one(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    monkeypatch.setenv("FAKE_CONTEXT_USED", "150000")
    run_id = _start(client, pid, kind="task", item="T1", allow_edits=True).json()["id"]
    base = f"/api/connected/{pid}/runs/{run_id}"
    first = _wait(client, pid, run_id)["run"]
    assert first["context"] == {"used": 150000, "window": 200000, "percent": 75}, "the main conversation, not its helper"
    assert first["handoff"]["can"] and first["handoff"]["suggest"] and first["handoff"]["at"] == 70

    events = len(changes.read_events(companion))
    assert client.post(f"{base}/handoff/later", json={}).json() == {"id": run_id, "never": False}
    later = client.get(base).json()["run"]["handoff"]
    assert later["can"] and not later["suggest"], "«Позже» hides the offer, the button stays"
    assert len(changes.read_events(companion)) == events, "the owner's own mark, not a change of the work"
    marks = json.loads((companion / "runs" / "handoff.json").read_text(encoding="utf-8"))
    marks["fake-session-0001"]["later_ts"] = time.time() - 1  # a day has passed
    (companion / "runs" / "handoff.json").write_text(json.dumps(marks), encoding="utf-8")
    assert client.get(base).json()["run"]["handoff"]["suggest"]

    calls = len(_calls(tmp))
    started = client.post(f"{base}/handoff", json={"text": "Теперь допиши раздел про установку"})
    assert started.status_code == 201, started.text
    hand = started.json()
    assert hand["resume_of"] == run_id and hand["session_id"] == "fake-session-0001" and hand["allow_edits"] is False
    assert hand["handoff_plan"] == {"of": run_id, "then": "Теперь допиши раздел про установку", "allow_edits": True}
    again = client.post(f"{base}/handoff", json={})
    assert again.status_code == 409 and "уже подводится" in again.json()["detail"], "one handoff at a time"
    _wait(client, pid, hand["id"])
    hand_url = f"/api/connected/{pid}/runs/{hand['id']}"
    done = _until(lambda: (lambda h: h if h.get("next") or h.get("error") else None)(client.get(hand_url).json()["run"]["handoff"]))
    assert "error" not in done and done["is_handoff"]
    asked, told = _until(lambda: len(_calls(tmp)) >= calls + 2 and _calls(tmp)[calls:calls + 2])
    assert asked["argv"][asked["argv"].index("--resume") + 1] == "fake-session-0001"
    assert asked["prompt"] == runs.HANDOFF_PROMPT, "the agent is asked for a handoff and nothing else"
    assert "--resume" not in told["argv"], "the new conversation starts afresh"
    assert "Передача дел: README прочитан, осталось ответить владельцу." in told["prompt"]
    assert "Теперь допиши раздел про установку" in told["prompt"] and "T1" in told["prompt"]

    new = _wait(client, pid, done["next"])["run"]
    assert new["resume_of"] == hand["id"] and new["handoff"]["from"] == hand["id"] and new["allow_edits"] is True
    assert new["item"] == "T1" and new["title"] == first["title"] and new["note"] == "Теперь допиши раздел про установку"
    assert not runs.is_unread(companion, runs.load_summary(companion, hand["id"])), "a step on the way, read"
    old = client.get(base).json()["run"]["handoff"]
    assert old["handed_off"] == hand["id"] and not old["can"] and not old["suggest"]
    refused = client.post(f"{base}/handoff", json={})
    assert refused.status_code == 422 and "уже подведён" in refused.json()["detail"]

    assert client.post(f"/api/connected/{pid}/runs/{new['id']}/handoff/later", json={"never": True}).json()["never"]
    assert not client.get(f"/api/connected/{pid}/runs/{new['id']}").json()["run"]["handoff"]["suggest"]
    for bad in ({"never": "yes"}, {"extra": 1}):
        assert client.post(f"{base}/handoff/later", json=bad).status_code == 422
    assert client.post(f"{base}/handoff", json={"text": 5}).status_code == 422
    assert client.post(f"/api/connected/{pid}/runs/r-20260101-000000-abcdef/handoff", json={}).status_code == 404
    assert TestClient(app).post(f"{base}/handoff", json={}).status_code == 401


def test_how_full_a_conversation_is_comes_only_from_what_the_client_said(tmp_path):
    stream = {"format": "stream_json", "argv": ["--resume", "{session_id}"]}
    one_shot = {"format": "stream_json", "argv": ["-p"]}
    usage = lambda **u: {"type": "assistant", "message": {"usage": u}}
    assert runs.context_usage(usage(input_tokens=5, cache_read_input_tokens=90, output_tokens=5), stream) == {"used": 100}
    assert runs.context_usage(usage(input_tokens=0), stream) == {}
    assert runs.context_usage(usage(input_tokens="9", output_tokens=True), stream) == {}, "numbers only"
    assert runs.context_usage({**usage(input_tokens=5), "parent_tool_use_id": "t"}, stream) == {}
    assert runs.context_usage(usage(input_tokens=5), {"format": "exec_jsonl"}) == {}
    result = {"type": "result", "modelUsage": {"big": {"inputTokens": 1, "contextWindow": 10 ** 6},
                                               "main": {"inputTokens": 500, "contextWindow": 200000}}}
    assert runs.context_usage(result, stream) == {"window": 200000}, "the model that read the most"
    assert runs.context_usage(result, stream, "big") == {"window": 10 ** 6}, "the model the conversation started with"
    assert runs.context_usage({"type": "result", "modelUsage": {"m": {"contextWindow": "x"}}}, stream) == {}

    companion = tmp_path / "companion"
    (companion / "runs").mkdir(parents=True)
    summary = {"id": "r-20260101-000000-aaaaaa", "status": "finished", "session_id": "s-123456",
               "context": {"used": 180000}, "resume_of": "r-20260101-000000-bbbbbb"}
    earlier = {"id": "r-20260101-000000-bbbbbb", "status": "finished", "session_id": "s-123456",
               "context": {"used": 90000, "window": 200000}}
    (companion / "runs" / earlier["id"]).mkdir()
    (companion / "runs" / earlier["id"] / "run.json").write_text(json.dumps(earlier), encoding="utf-8")
    assert runs.context_view(companion, summary) == {"used": 180000, "window": 200000, "percent": 90}, \
        "the window of the earlier answers of the same conversation"
    assert runs.context_view(companion, {**summary, "session_id": "s-other1"})["percent"] is None
    assert runs.context_view(companion, {"status": "finished"}) is None
    assert runs.handoff_view(companion, summary, stream)["suggest"] is True
    assert runs.handoff_view(companion, summary, one_shot)["can"] is False, "a client that cannot go on has no one to sum up"
    assert runs.handoff_view(companion, {**summary, "status": "running"}, stream)["can"] is False
    refused = {"status": "failed", "session_id": "s-123456"}
    assert runs.handoff_view(companion, refused, stream)["can"] is False, "a run that said nothing has nothing to sum up"
    assert runs.handoff_view(companion, {**summary, "status": "failed"}, stream)["can"] is True, "it talked, then failed"


def test_a_handoff_that_failed_or_was_asked_again_leaves_the_conversation_in_one_clear_state(tmp_path, monkeypatch):
    companion = tmp_path / "companion"
    stream = {"format": "stream_json", "argv": ["--resume", "{session_id}"]}

    def save(**summary):
        (companion / "runs" / summary["id"]).mkdir(parents=True)
        (companion / "runs" / summary["id"] / "run.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    ids = {k: f"r-20260101-00000{n}-aaaaaa" for n, k in enumerate(("base", "h1", "h2", "next"))}
    base = save(id=ids["base"], status="finished", session_id="s-123456", handed_off=ids["h1"])
    h1 = save(id=ids["h1"], status="failed", session_id="s-123456", handoff_plan={"of": ids["base"]}, handed_off=ids["h2"])
    h2 = save(id=ids["h2"], status="finished", session_id="s-123456", handoff_plan={"of": ids["base"]})
    with monkeypatch.context() as live:  # a live run is read from memory
        live.setitem(runs._ACTIVE, ids["h2"], type("Live", (), {"summary": {**h2, "status": "running"}})())
        busy = runs.handoff_view(companion, base, stream)
    assert busy["can"] is False and busy["busy"] is True, "a handoff asked again is still running"
    h2.update(handoff_next=ids["next"])
    (companion / "runs" / ids["h2"] / "run.json").write_text(json.dumps(h2), encoding="utf-8")
    for run in (base, h1):
        assert runs.handoff_view(companion, run, stream)["can"] is False, "the work moved on through the handoff asked again"
    stuck = runs.handoff_view(companion, {**h2, "handoff_next": None}, stream)
    assert "Студия остановилась" in stuck["error"] and stuck["can"] is True, "never «starting…» for good"

    started = []
    monkeypatch.setattr(runs, "start_run", lambda *a, **k: started.append(k["prompt"]) or {"id": "x", "status": "failed",
                                                                                            "error": "нет программы"})
    monkeypatch.setattr(runs, "build_prompt", lambda *a, **k: "ПОРУЧЕНИЕ")
    monkeypatch.setattr(runs, "_target_of", lambda *a, **k: {})
    work = save(id="r-20260101-000009-aaaaaa", status="finished", runner="claude_code", kind="free", product=str(tmp_path))
    ended = {"id": ids["h1"], "handoff_plan": {"of": work["id"], "then": ""}}
    long = "НАЧАЛО " + "x" * (runs.HANDOFF_LIMIT * 2) + " СЛЕДУЮЩИЙ ШАГ"
    runs._continue_from_handoff(companion, ended, long)
    assert "handoff_next" not in ended and "нет программы" in ended["handoff_error"], "a new run that did not start is no next"
    assert "НАЧАЛО" in started[0] and "СЛЕДУЮЩИЙ ШАГ" in started[0] and len(started[0]) < runs.HANDOFF_LIMIT + 2000, \
        "a long handoff keeps its end: what is left and the next step"


def test_one_run_per_project_and_stop_kills_the_whole_tree(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    pids_file = tmp / "pids.txt"
    monkeypatch.setenv("FAKE_AGENT_MODE", "slow")
    monkeypatch.setenv("FAKE_AGENT_PIDS", str(pids_file))
    run_id = _start(client, pid, kind="free", note="долгая работа").json()["id"]
    assert _start(client, pid, kind="free", note="ещё одна").status_code == 409
    deadline = time.monotonic() + 30
    while not pids_file.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    parent, grandchild = map(int, pids_file.read_text().split())
    assert pid_alive(parent) and pid_alive(grandchild)
    live = client.get(f"/api/connected/{pid}/runs/{run_id}").json()
    assert live["run"]["status"] == "running" and any(s["kind"] == "say" for s in live["steps"])
    after = client.get(f"/api/connected/{pid}/runs/{run_id}?after={live['next']}").json()
    assert all(s["line"] >= live["next"] for s in after["steps"]), "polling reads only new lines"
    stopped = client.post(f"/api/connected/{pid}/runs/{run_id}/cancel")
    assert stopped.status_code == 200 and stopped.json()["run"]["status"] == "cancelled"
    deadline = time.monotonic() + 10
    while (pid_alive(parent) or pid_alive(grandchild)) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not pid_alive(parent) and not pid_alive(grandchild), "the grandchild must die with the run"
    last = [e for e in changes.read_events(companion) if e.get("run") == run_id][-1]
    assert last["kind"] == "agent_run_cancelled" and last["by"] == "owner"
    assert _start(client, pid, kind="free", note="теперь можно").status_code == 201


def test_time_limit_and_studio_shutdown_stop_the_agent(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "slow")
    monkeypatch.setenv("FAKE_AGENT_PIDS", str(tmp / "pids.txt"))
    short = tmp / "short"
    short.mkdir()
    monkeypatch.setenv("BUILDBIBLE_AGENT_RUNNERS", str(_catalog(short, max_seconds=2)))
    run_id = _start(client, pid, kind="free", note="зависнет").json()["id"]
    view = _wait(client, pid, run_id, timeout=30)
    assert view["run"]["status"] == "failed" and "Превышено время" in view["run"]["error"]
    assert changes.read_events(companion)[-1]["kind"] == "agent_run_failed"
    monkeypatch.setenv("BUILDBIBLE_AGENT_RUNNERS", str(_catalog(tmp)))
    run_id = _start(client, pid, kind="free", note="Студия закроется").json()["id"]
    runs.stop_all("shutdown")
    view = client.get(f"/api/connected/{pid}/runs/{run_id}").json()
    assert view["run"]["status"] == "interrupted"


def test_failure_is_reported_and_secrets_are_not_stored(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "fail")
    run_id = _start(client, pid, kind="free", note="упадёт").json()["id"]
    view = _wait(client, pid, run_id)
    assert view["run"]["status"] == "failed" and "кодом 3" in view["run"]["error"] and "fake failure" in view["run"]["error"]
    secret = "sk-test-0123456789abcdef"
    monkeypatch.setenv("FAKE_AGENT_MODE", "secret")
    monkeypatch.setenv("FAKE_SECRET_TOKEN", secret)
    run_id = _start(client, pid, kind="free", note="покажи токен").json()["id"]
    _wait(client, pid, run_id)
    stored = "".join(p.read_text(encoding="utf-8", errors="replace") for p in (companion / "runs" / run_id).rglob("*") if p.is_file())
    assert secret not in stored and "[скрыто]" in stored
    assert secret not in (companion / "events" / "events.jsonl").read_text(encoding="utf-8")


def test_a_missing_sign_in_is_remembered_for_the_computer_and_a_good_run_clears_it(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    assert runs._signin_mark("failed", "error in design input") is None, "a word inside another is not a sign-in"
    assert runs._signin_mark("cancelled", "Not logged in") is None and runs._signin_mark("failed", "fake failure") is None
    runner = lambda: next(r for r in client.get(f"/api/connected/{pid}/runs").json()["runners"] if r["id"] == "claude_code")  # noqa: E731
    assert runner()["signed_out"] is False and runner()["signin_error"] is None
    monkeypatch.setenv("FAKE_AGENT_MODE", "signedout")
    _wait(client, pid, _start(client, pid, kind="free", note="сверь").json()["id"])
    out = runner()
    assert out["signed_out"] is True and "authenticate" in out["signin_error"] and out["signin_at"]
    # The mark belongs to the computer: another project sees it before its first run.
    other = tmp / "other"
    other.mkdir()
    (other / "README.md").write_text("# Other\n", encoding="utf-8")
    second = client.post("/api/connected", json={"product": str(other), "companion": str(tmp / "other-companion")}).json()["project_id"]
    assert next(r for r in client.get(f"/api/connected/{second}/runs").json()["runners"] if r["id"] == "claude_code")["signed_out"]
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    _wait(client, pid, _start(client, pid, kind="free", note="ещё раз").json()["id"])
    assert runner()["signed_out"] is False, "a finished run means the program is signed in again"


def test_the_owner_answers_and_the_agent_continues_the_same_conversation(studio):
    app, client, product, companion, pid, tmp = studio
    run_id = _start(client, pid, kind="task", item="T1").json()["id"]
    _wait(client, pid, run_id)
    question = next(i for i in attention(companion)["items"] if i["kind"] == "agent_question")
    url = f"/api/connected/{pid}/agent-questions/{question['target']}/answer"
    before_runs = [r["id"] for r in client.get(f"/api/connected/{pid}/runs").json()["runs"]]
    before_calls = len(_calls(tmp))

    refused = client.post(url, json={"text": "не должно сохраниться", "continue_run": True})
    assert refused.status_code == 422, "the answer route takes no continuation switch"
    questions = client.get(f"/api/connected/{pid}/runs").json()["questions"]
    assert next(q for q in questions if q["id"] == question["target"])["answer"] is None
    assert len(_calls(tmp)) == before_calls, "a refused answer starts nothing"

    answered = client.post(url, json={"text": "Для учителей начальной школы"})
    assert answered.status_code == 200, answered.text
    assert answered.json()["answer"]["text"] == "Для учителей начальной школы"
    assert answered.json().get("run") is None
    after_answer = client.get(f"/api/connected/{pid}/runs").json()
    assert [r["id"] for r in after_answer["runs"]] == before_runs, "answer alone starts no run"
    assert after_answer["active"] is None and len(_calls(tmp)) == before_calls

    done = client.post(f"/api/connected/{pid}/runs/{run_id}/continue",
                       json={"text": "Для учителей начальной школы", "question_id": question["target"]})
    assert done.status_code == 201, done.text
    follow = done.json()["run"]
    assert follow["resume_of"] == run_id and follow["session_id"] == "fake-session-0001"
    first = client.get(f"/api/connected/{pid}/runs/{run_id}").json()["run"]
    assert follow["note"] == "Для учителей начальной школы" and follow["title"] == first["title"] and follow["item"] == "T1"
    _wait(client, pid, follow["id"])
    call = _calls(tmp)[-1]
    assert call["argv"][call["argv"].index("--resume") + 1] == "fake-session-0001"
    assert "Для учителей начальной школы" in call["prompt"] and "Для кого этот проект?" in call["prompt"]
    assert not any(i["kind"] == "agent_question" and i["target"] == question["target"] for i in attention(companion)["items"])
    assert client.post(url, json={"text": "ещё раз"}).status_code == 422, "one answer per question"
    answer = next(e for e in changes.read_events(companion) if e["kind"] == "agent_question_answer")
    assert answer["by"] == "owner" and answer["ref"] == question["target"]


def test_verify_said_stages_asks_through_the_journal_then_runs(studio, monkeypatch):
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    ids = _said(companion)
    run_id = _start(client, pid, kind="verify").json()["id"]
    _wait(client, pid, run_id)
    asked = [e for e in changes.read_events(companion) if e["kind"] == "stage_verify_requested"]
    assert len(asked) == 3 and all(e["by"] == "owner" for e in asked)
    prompt = _calls(tmp)[0]["prompt"]
    assert "said_stages_to_verify" in prompt and ids[0] in prompt


def test_a_live_run_is_read_from_memory_not_from_its_file(tmp_path, monkeypatch):
    """The run's thread rewrites run.json while the Studio reads it; on Windows reading a file that is being
    replaced fails, so a live run must not touch the file at all."""
    folder = tmp_path / "companion" / "runs" / "r-20261210-000000-abcdef"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"id": folder.name, "status": "running"}), encoding="utf-8")

    class Live:
        summary = {"id": folder.name, "status": "running", "status_text": "из памяти"}

    monkeypatch.setitem(runs._ACTIVE, folder.name, Live())
    real = Path.read_text

    def locked(self, *args, **kwargs):
        if self.name == "run.json":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked)
    monkeypatch.setattr(runs, "_run_dir", lambda companion, run_id: folder)
    assert runs.load_summary(tmp_path / "companion", folder.name)["status_text"] == "из памяти"

def test_editing_run_does_not_override_external_task_claim(studio):
    from buildbible.onboarding.work import take
    app, client, product, companion, pid, tmp = studio
    take(companion, "other-agent", "T1")
    before = changes.read_events(companion)
    response = _start(client, pid, kind="task", item="T1", note="work", allow_edits=True)
    assert response.status_code == 422, response.text
    assert "уже делает агент other-agent" in response.json()["detail"]
    assert changes.read_events(companion) == before
    assert not (tmp / "agent.log").exists()

def test_prompt_explains_claim_generation_before_editing(studio):
    _, _, product, companion, _, _ = studio
    target = runs.resolve_item(companion, "task", "T1")
    prompt = runs.build_prompt(companion, target, "", True, product)
    assert "agent_entry(task_id='T1')" in prompt
    assert all(x in prompt for x in ("claim_id", "task_checkpoint", "resume_from", "release_task"))
