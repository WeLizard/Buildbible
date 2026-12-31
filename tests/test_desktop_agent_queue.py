"""A desktop agent without a command line takes work from the project's queue and hands the result back (V-102).

Such an agent lives in its own application window and reaches BuildBible only through the project's local MCP
server. The queue it works from is the existing one of the agent on duty (``onboarding/duty.py``, worker
``window``): the owner posts a note, the agent takes it with ``duty_take`` and closes it with ``duty_finish``.

Everything here is isolated: the project, its companion and the state folder live in pytest's ``tmp_path``.
The MCP server is started by a real MCP client as a separate process, as a desktop application starts it.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from buildbible.onboarding import changes, duty
from test_mcp_server import SRC, _project, _text

PING = "Ответь одной строкой: BB_PING_OK"


@pytest.fixture
def companion(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state-dir"))
    c = _project(tmp_path)
    duty.set_settings(c, {"enabled": True, "worker": "window"})  # the owner's choice in the Studio
    return c


def _env(companion):
    return {**os.environ, "PYTHONPATH": str(SRC),
            "BUILDBIBLE_STATE_DIR": str(Path(companion).parent / "state-dir")}


def _mcp(companion, agent, steps):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        params = StdioServerParameters(command=sys.executable, env=_env(companion),
                                       args=["-m", "buildbible.cli", "mcp", str(companion), "--agent", agent])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await steps(session)
    return asyncio.run(run())


def _call(companion, agent, tool, args=None):
    async def steps(session):
        result = await session.call_tool(tool, args or {})
        return _text(result), getattr(result, "is_error", getattr(result, "isError", None)) is True
    return _mcp(companion, agent, steps)


def _files(root):
    """Every file under the companion with its bytes: what a call left behind."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


RACER = """
import json, sys, time
from pathlib import Path
from buildbible.onboarding import duty
companion, agent, go = sys.argv[1], sys.argv[2], Path(sys.argv[3])
print("ready", flush=True)
while not go.exists():
    time.sleep(0.002)
taken = duty.take_for_window(Path(companion), agent)
print(json.dumps({"agent": agent, "events": [e["id"] for e in taken["events"]], "why": taken["why"]}))
"""


def test_one_task_goes_to_one_executor_even_when_several_ask_at_once(companion, tmp_path):
    event = duty.post(companion, "owner", PING)
    go = tmp_path / "go"
    racers = [subprocess.Popen([sys.executable, "-c", RACER, str(companion), f"agent{i}", str(go)],
                               env=_env(companion), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
              for i in range(4)]
    answers = []
    try:
        for p in racers:  # a barrier: every process has imported BuildBible and waits for the start
            assert p.stdout.readline().strip() == "ready", p.stderr.read()
        go.write_text("go", encoding="utf-8")
        for p in racers:
            out, err = p.communicate(timeout=60)
            assert p.returncode == 0, err
            answers.append(json.loads(out.strip().splitlines()[-1]))
    finally:
        for p in racers:
            if p.poll() is None:
                p.kill()
                p.communicate()
    winners = [a for a in answers if a["events"]]
    assert len(winners) == 1, answers
    assert winners[0]["events"] == [event["id"]]
    assert all(a["why"] == "события этого проекта уже разбирает другой работник" for a in answers if not a["events"])
    held = [e for e in duty.inbox(companion) if e["status"] == "taken"]
    assert [(e["id"], e["taken_by"]) for e in held] == [(event["id"], "window:" + winners[0]["agent"])]


def test_bb_ping_ok_comes_back_into_the_same_card_and_a_repeat_writes_nothing(companion):
    event = duty.post(companion, "owner", PING)
    journal = changes.read_events(companion)

    taken, error = _call(companion, "antigravity", "duty_take")
    assert not error and event["id"] in taken and PING in taken and "duty_finish" in taken

    # Another executor neither gets the task nor can close it.
    other, error = _call(companion, "codex", "duty_take")
    assert not error and other.startswith("Работы нет") and "другой работник" in other
    refused, error = _call(companion, "codex", "duty_finish", {"event_ids": [event["id"]], "summary": "чужой итог"})
    assert error and "не у тебя в работе" in refused

    done, error = _call(companion, "antigravity", "duty_finish", {"event_ids": [event["id"]], "summary": "BB_PING_OK"})
    assert not error and done == "Закрыто событий: 1"
    after_first = _files(companion)

    again, error = _call(companion, "antigravity", "duty_finish",
                         {"event_ids": [event["id"]], "summary": "BB_PING_OK"})
    assert not error and again.startswith("Закрыто событий: 0; уже были закрыты тобой раньше: 1")
    assert _files(companion) == after_first, "a repeated hand-in writes nothing"

    rows = [e for e in duty.inbox(companion) if e["id"] == event["id"]]
    assert len(rows) == 1 and rows[0]["status"] == "done" and rows[0]["summary"] == "BB_PING_OK"
    assert rows[0]["taken_by"] == "window:antigravity"
    assert sum(e.get("summary") == "BB_PING_OK" for e in duty.inbox(companion)) == 1
    # The owner sees it in the same row of the Studio's duty view, and the journal got no copies.
    shown = [e for e in duty.view(companion, "Демо")["inbox"] if e["id"] == event["id"]]
    assert shown[0]["summary"] == "BB_PING_OK" and shown[0]["status"] == "done"
    assert changes.read_events(companion) == journal
    # Taking again gives nothing: the closed card does not come back.
    later, _ = _call(companion, "antigravity", "duty_take")
    assert later.startswith("Работы нет")


def test_an_empty_queue_creates_no_work(companion):
    before = _files(companion)
    answer, error = _call(companion, "antigravity", "duty_take")
    assert not error and answer == "Работы нет: событий нет. Закончи, ничего не сообщая."
    assert _files(companion) == before, "asking an empty queue leaves no trace"

    started = []
    out = duty.tick(companion, start=lambda *a, **k: started.append(a) or {"id": "x"},
                    run_alive=lambda c, r: False, busy=lambda c: False)
    assert out["started"] is None and not started, "the Studio's pass starts nobody for an empty queue"
    assert not (companion / "runs").exists()
    assert duty.inbox(companion) == []


def test_a_hand_in_closes_all_named_cards_or_none(companion):
    mine = duty.post(companion, "owner", "Раз")
    duty.take_for_window(companion, "antigravity")
    late = duty.post(companion, "owner", "Два")  # posted after the take: not this worker's
    with pytest.raises(ValueError, match="не у тебя в работе"):
        duty.finish(companion, [mine["id"], late["id"]], "window:antigravity", "BB_PING_OK")
    rows = {e["id"]: e for e in duty.inbox(companion)}
    assert rows[mine["id"]]["status"] == "taken" and "summary" not in rows[mine["id"]]
    assert rows[late["id"]]["status"] == "pending"


def test_a_stale_executor_cannot_close_a_card_that_went_back_to_the_queue(companion):
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
    event = duty.post(companion, "owner", PING, now=t0)
    duty.take_for_window(companion, "antigravity", now=t0)
    # The lease ran out: another executor gets the card, the first one can neither close it nor call it a repeat.
    later = t0 + duty.WINDOW_LEASE + timedelta(minutes=1)
    assert [e["id"] for e in duty.take_for_window(companion, "codex", now=later)["events"]] == [event["id"]]
    with pytest.raises(ValueError, match="не у тебя в работе"):
        duty.finish(companion, [event["id"]], "window:antigravity", "BB_PING_OK")
    done = duty.finish(companion, [event["id"]], "window:codex", "BB_PING_OK")
    assert [e.get("repeated") for e in done] == [None]


def test_a_repeat_together_with_new_cards_closes_only_the_new_ones(companion):
    first = duty.post(companion, "owner", "Раз")
    duty.take_for_window(companion, "antigravity")
    duty.finish(companion, [first["id"]], "window:antigravity", "BB_PING_OK")
    second = duty.post(companion, "owner", "Два")
    duty.take_for_window(companion, "antigravity")
    done = {e["id"]: e for e in duty.finish(companion, [first["id"], second["id"]], "window:antigravity", "другой итог")}
    assert done[first["id"]]["repeated"] and done[first["id"]]["summary"] == "BB_PING_OK"
    assert not done[second["id"]].get("repeated") and done[second["id"]]["summary"] == "другой итог"
    rows = {e["id"]: e for e in duty.inbox(companion)}
    assert rows[first["id"]]["summary"] == "BB_PING_OK" and "repeated" not in rows[first["id"]]


def test_a_card_finished_late_keeps_its_summary_when_old_history_is_trimmed(companion, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(duty, "KEEP_CLOSED", 3)
    t0 = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
    old = duty.post(companion, "owner", PING, now=t0)
    duty.take_for_window(companion, "antigravity", now=t0)
    for n in range(4):  # newer cards, closed while the old one is still in work
        e = duty.post(companion, "owner", f"e{n}", now=t0 + timedelta(minutes=n + 1))
        duty.dismiss(companion, e["id"])
    duty.finish(companion, [old["id"]], "window:antigravity", "BB_PING_OK",
                now=datetime.now(timezone.utc) + timedelta(hours=1))  # after the dismissals, which use the real clock
    assert [e["summary"] for e in duty.inbox(companion) if e["id"] == old["id"]] == ["BB_PING_OK"]
    assert duty.finish(companion, [old["id"]], "window:antigravity", "BB_PING_OK")[0]["repeated"]
