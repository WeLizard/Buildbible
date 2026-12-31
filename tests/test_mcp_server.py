"""BuildBible over MCP: a real MCP client starts the server as a separate process, like Claude Code or Codex."""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from buildbible.onboarding import checks
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import read_events, record_owner_event

SRC = Path(__file__).resolve().parents[1] / "src"


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _project(tmp_path):
    product = tmp_path / "product"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Сложение.**\n")
    _write(product, "calc.py", "def add(a, b):\n    return a + b\n")
    _write(product, "check.py", "from calc import add\nassert add(2, 2) == 4\nprint('ok')\n")
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run(git + args, cwd=product, check=True, capture_output=True)
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return companion


async def _session_run(companion, steps):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "buildbible.cli", "mcp", str(companion), "--agent", "claude"], env=env)
    # Do not let the SDK retain pytest's short-lived Windows capture stream.
    with (companion / "mcp-test-stderr.log").open("w", encoding="utf-8") as err:
        async with stdio_client(params, errlog=err) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await steps(session)


def _text(result):
    return "".join(getattr(c, "text", "") for c in result.content)


def _field(result, key):
    """Use the wire field across SDKs with isError or its Python alias is_error."""
    return result.model_dump(by_alias=True)[key]


def test_an_agent_works_a_task_through_mcp(tmp_path):
    companion = _project(tmp_path)
    checks.approve(companion, argv=[sys.executable, "-B", "check.py"])  # the owner's decision, not an agent tool
    record_owner_event(companion, "note", "T1", "Проверь отрицательные числа")

    async def steps(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        before = read_events(companion)
        entry = json.loads(_text(await session.call_tool("agent_entry", {})))
        assert entry["schema"] == "buildbible.agent_entry/1"
        assert entry["scope"] == "project" and entry["task_access"]
        assert entry["queue"]["open_candidates"][0]["id"] == "T1"
        assert entry["pending"]["owner_count"] >= 1
        assert entry["next_action"]["tool"] == "pending_changes"
        assert read_events(companion) == before
        brief = _text(await session.call_tool("project_brief", {}))
        pending = _text(await session.call_tool("pending_changes", {}))
        await session.call_tool("take_task", {"task_id": "T1"})
        resumed = json.loads(_text(await session.call_tool("agent_entry", {"task_id": "T1"})))
        assert resumed["queue"]["active_for_agent"][0]["id"] == "T1"
        assert resumed["queue"]["selected"]["work"]["by"] == "claude"
        assert not resumed["queue"]["open_candidates"]
        check = _text(await session.call_tool("run_check", {"task_id": "T1",
                                                            "command": [sys.executable, "-B", "check.py"]}))
        verdict = _text(await session.call_tool("report_result", {"task_id": "T1", "summary": "Проверено",
                                                                  "link": "https://example.invalid/pr/1",
                                                                  "files": [{"path": "check.py", "note": "Проверка"}]}))
        bad = await session.call_tool("report_result", {"task_id": "T1", "summary": "x", "link": "javascript:alert(1)"})
        return tools, brief, pending, check, verdict, bad

    tools, brief, pending, check, verdict, bad = asyncio.run(_session_run(companion, steps))
    result = next(event for event in read_events(companion) if event["kind"] == "result")
    assert result["files"] == [{"path": "check.py", "note": "Проверка"}]
    assert {"project_brief", "pending_changes", "acknowledge", "take_task", "run_check",
            "report_result", "task_status"} <= tools
    assert not tools & {"note", "accept", "answer"}, "owner actions are not agent tools"
    assert ". T1 Сложение @TASKS.md:1" in brief
    assert "Проверь отрицательные числа" in pending
    assert check.startswith("пройдено")
    assert verdict == "T1: сдано, проверки пройдены на этом состоянии кода"
    assert _field(bad, "isError") is True and "http(s)" in _text(bad), \
        "the agent learns why its input was rejected"


def test_the_server_refuses_a_folder_that_is_not_a_companion(tmp_path):
    result = subprocess.run([sys.executable, "-m", "buildbible.cli", "mcp", str(tmp_path), "--agent", "claude"],
                            capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONPATH": str(SRC)},
                            timeout=60)
    assert result.returncode != 0 and "not a BuildBible companion" in result.stderr

def test_first_entry_cli_matches_mcp_and_never_takes_work(tmp_path):
    companion = _project(tmp_path)
    from buildbible.onboarding.agent_entry import project_entry
    from buildbible.onboarding.work import take

    before = read_events(companion)
    expected = project_entry(companion, "claude")
    assert expected["next_action"]["tool"] == "project_brief"
    proc = subprocess.run([sys.executable, "-m", "buildbible.cli", "agent-entry", str(companion),
                           "--agent", "claude"], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONPATH": str(SRC)}, timeout=30, check=True)
    assert json.loads(proc.stdout) == expected
    assert read_events(companion) == before

    take(companion, "other", "T1")
    state = project_entry(companion, "claude", task_id="T1")
    assert not state["queue"]["open_candidates"]
    assert state["queue"]["selected"]["work"]["by"] == "other"

    async def entry(session):
        return json.loads(_text(await session.call_tool("agent_entry", {"task_id": "T1"})))
    assert asyncio.run(_session_run(companion, entry)) == state


def test_quiet_session_announces_agent_entry(tmp_path):
    from buildbible.onboarding.changes import hook
    companion = _project(tmp_path)
    out = hook(companion, "claude", {"hook_event_name": "SessionStart", "session_id": "cold"})
    assert "agent_entry" in out["hookSpecificOutput"]["additionalContext"]
    assert "No pending changes" in out["hookSpecificOutput"]["additionalContext"]

def test_entry_keeps_removed_work_and_refreshes_direct_queue_edits(tmp_path):
    from buildbible.onboarding.agent_entry import project_entry
    from buildbible.onboarding.changes import detect_queue_changes, source_path
    from buildbible.onboarding.work import take, report
    companion = _project(tmp_path)
    product = source_path(companion, "product")
    detect_queue_changes(companion)
    take(companion, "claude", "T1")
    (product / "TASKS.md").write_text("- [ ] **T2 Another task.**\n", encoding="utf-8")
    before = read_events(companion)
    state = project_entry(companion, "claude")
    assert state["queue"]["active_for_agent"][0]["id"] == "T1"
    assert state["queue"]["active_for_agent"][0]["status"] == "journal_only"
    assert state["required_before_work"]["tool"] == "pending_changes"
    assert read_events(companion) == before
    assert {e["kind"] for e in detect_queue_changes(companion)} == {"queue_added", "queue_removed"}
    result = report(companion, "claude", "T1", "Needs review")
    record_owner_event(companion, "return", "T1", "Fix the result", ref=result["id"])
    state = project_entry(companion, "claude")
    assert state["queue"]["returned_for_agent"][0]["id"] == "T1"
    assert state["queue"]["unresolved_for_agent_count"] == 1


def test_entry_corrupt_journal_never_offers_free_work(tmp_path):
    from buildbible.onboarding.agent_entry import project_entry
    from buildbible.onboarding.changes import hook
    companion = _project(tmp_path)
    path = companion / "events" / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f:
        f.write(b'{"id":"broken","target":"T1"}\n')
        f.write(b'{"id":[],"kind":"take","by":"agent:x","at":"now","text":"x","target":"T1"}\n')
    before = path.read_bytes()
    state = project_entry(companion, "claude")
    assert state["state"] == "unavailable"
    assert state["pending"]["journal_errors"] == 2
    assert state["queue"]["open_candidates"] == []
    assert state["next_action"]["tool"] == "ask_owner"
    assert path.read_bytes() == before
    context = hook(companion, "claude", {"hook_event_name":"SessionStart", "session_id":"bad"})["hookSpecificOutput"]["additionalContext"]
    assert "damaged" in context and "No pending changes" not in context

def test_entry_result_only_and_nonregular_journal(tmp_path):
    from buildbible.onboarding.agent_entry import project_entry
    from buildbible.onboarding.work import report
    companion = _project(tmp_path)
    report(companion, "claude", "T1", "Legacy result")
    state = project_entry(companion, "claude")
    assert state["queue"]["awaiting_review_for_agent"][0]["id"] == "T1"
    companion2 = tmp_path / "companion-two"
    product2 = tmp_path / "product-two"
    _write(product2, "TASKS.md", "- [ ] **T2 Task.**\n")
    adopt_project(product2, companion2, db_path=tmp_path / "bb-two.db")
    journal = companion2 / "events" / "events.jsonl"
    journal.mkdir(parents=True)
    state = project_entry(companion2, "claude")
    assert state["state"] == "unavailable"
    assert not state["queue"]["open_candidates"]



def test_checkpoint_visible_at_cold_entry(tmp_path):
    from buildbible.onboarding.agent_entry import project_entry
    companion = _project(tmp_path)
    async def steps(session):
        from buildbible.onboarding.work import take
        claim = take(companion, "claude", "T1")
        result = await session.call_tool("task_checkpoint", {
            "task_id": "T1", "claim_id": claim["id"],
            "next_step": "run focused tests", "summary": "patch saved", "revision": "head-abc"
        })
        event = json.loads(_text(result))
        entry = json.loads(_text(await session.call_tool("agent_entry", {})))
        state = json.loads(_text(await session.call_tool("task_status", {"task_id": "T1"})))
        assert entry["resume"]["exact_checkpoint"] == event == state["claim"]["checkpoint"]
        assert project_entry(companion, "other", task_id="T1")["resume"]["exact_checkpoint"] is None
        return event
    cp = asyncio.run(_session_run(companion, steps))
    assert project_entry(companion, "claude")["resume"]["exact_checkpoint"] == cp


def test_entry_resume_distinguishes_inherited_checkpoint_and_current_claim(tmp_path):
    from buildbible.onboarding.agent_entry import project_entry
    from buildbible.onboarding.claims import save_checkpoint, transition_claim
    from buildbible.onboarding.work import take
    companion = _project(tmp_path)
    a = take(companion, "alpha", "T1")
    cp = save_checkpoint(companion, "agent:alpha", "T1", a["id"], "x" * 1000, "S" * 10000, "rev")
    release = transition_claim(companion, "agent:alpha", "T1", a["id"], cp["id"], reason="pause")
    free = project_entry(companion, "beta")
    assert free["queue"]["open_candidates"][0]["work"]["claim"]["resume_from"]["id"] == cp["id"]
    assert free["resume"]["exact_checkpoint"] is None
    b = take(companion, "beta", "T1")
    entry = project_entry(companion, "beta", task_id="T1")
    assert entry["resume"]["current_claim_id"] == b["id"]
    assert entry["resume"]["previous_checkpoint_id"] is None
    assert entry["resume"]["checkpoint_inherited"] is True
    assert entry["resume"]["exact_checkpoint"] == cp
    preview = entry["queue"]["selected"]["work"]["claim"]["resume_from"]
    assert len(preview["next_step"]) == 240 and "text" not in preview
    assert entry["resume"]["exact_checkpoint"]["claim_id"] != entry["resume"]["current_claim_id"]
