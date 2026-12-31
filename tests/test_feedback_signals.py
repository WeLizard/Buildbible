"""Feedback hints use only bounded, explicit BB tool failures from one selected run."""
import json
from pathlib import Path

import pytest
from buildbible.onboarding import feedback_signals as signals
from test_agent_runs import studio  # fake harness and isolated connected project

RUN = "r-20261223-080000-abcdef"

def write_run(root, records, runner="claude_code", status="finished"):
    folder = root / "runs" / RUN
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps({"id": RUN, "runner": runner, "status": status, "kind": "task", "target": "T1", "note": "private NOTE"}), encoding="utf-8")
    (folder / "events.jsonl").write_text("".join(json.dumps(r)+"\n" for r in records), encoding="utf-8")
    return folder

def claude_call(ident, error, tool="mcp__buildbible__agent_entry"):
    return [
        {"type":"assistant","message":{"content":[{"type":"tool_use","id":ident,"name":tool,"input":{"secret":"PRIVATE_ARGUMENT"}}]}},
        {"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":ident,"is_error":error,"content":"PRIVATE_RESULT"}]}},
    ]

def codex_call(ident, error):
    return [
        {"type":"item.started","item":{"type":"mcp_tool_call","id":ident,"server":"buildbible","tool":"agent_entry","arguments":{"secret":"PRIVATE_ARGUMENT"}}},
        {"type":"item.completed","item":{"type":"mcp_tool_call","id":ident,"status":"failed" if error else "completed","error":"PRIVATE_RESULT"}},
    ]

@pytest.mark.parametrize("runner,factory",[("claude_code",claude_call),("codex",codex_call)])
def test_unique_failures_and_recovery_only_metadata(tmp_path,runner,factory):
    events = factory("one",True)+factory("one",True)+factory("two",True)+factory("three",True)+factory("four",False)+factory("five",True)
    folder=write_run(tmp_path,events,runner)
    before={p.name:p.read_bytes() for p in folder.iterdir()}
    data=signals.preview(tmp_path,RUN)
    assert data["coverage"]=="complete"
    row=data["signals"][0]
    assert row["kind"]=="repeated_tool_failure" and row["tool"]=="agent_entry"
    assert row["count"]==3 and row["recovered_later"] is True
    assert row["first_line"]==1 and row["last_line"]==7
    assert data["run_id"]==RUN and data["task_id"]=="T1"
    assert "PRIVATE" not in json.dumps(data)
    assert {p.name:p.read_bytes() for p in folder.iterdir()}==before
    assert not (tmp_path/".buildbible"/"feedback.sqlite3").exists()

def test_no_signal_for_two_failures_or_intentional_shell_errors(tmp_path):
    events=claude_call("one",True)+claude_call("two",True)+claude_call("three",False)+claude_call("four",True)
    events+=sum((claude_call(str(i),True,"Bash") for i in range(10)),[])
    events+=sum((claude_call("unknown"+str(i),True,"mcp__buildbible__NOT_REAL_PRIVATE_NAME") for i in range(5)),[])
    write_run(tmp_path,events)
    assert signals.preview(tmp_path,RUN)["signals"]==[]

def test_missing_trace_and_limits_are_not_clean_verdict(tmp_path,monkeypatch):
    folder=write_run(tmp_path,claude_call("one",True)*20)
    monkeypatch.setattr(signals,"MAX_RECORDS",3)
    assert signals.preview(tmp_path,RUN)["coverage"]=="partial"
    (folder/"events.jsonl").unlink()
    assert signals.preview(tmp_path,RUN)["coverage"]=="unavailable"
    (folder/"run.json").write_text(json.dumps({"id":RUN,"runner":"claude_code","status":"running"}),encoding="utf-8")
    before=(folder/"run.json").read_bytes()
    out=signals.preview(tmp_path,RUN)
    assert out["coverage"]=="unavailable" and (folder/"run.json").read_bytes()==before

def test_invalid_directory_and_unknown_harness_fail_closed(tmp_path):
    write_run(tmp_path,[],"unknown_runner")
    assert signals.preview(tmp_path,RUN)["coverage"]=="unavailable"
    with pytest.raises(ValueError):
        signals.preview(tmp_path,"../something")
    with pytest.raises(FileNotFoundError):
        signals.preview(tmp_path,"r-20261223-080001-abcdef")

def test_actual_owner_endpoint_preview_does_not_create_feedback(studio):
    app,client,product,companion,pid,tmp=studio
    folder=write_run(companion,claude_call("one",True)+claude_call("two",True)+claude_call("three",True))
    before={p.name:p.read_bytes() for p in folder.iterdir()}
    r=client.get(f"/api/connected/{pid}/runs/{RUN}/feedback-signals")
    assert r.status_code==200 and r.json()["signals"][0]["count"]==3
    assert {p.name:p.read_bytes() for p in folder.iterdir()}==before
    assert not (companion/".buildbible"/"feedback.sqlite3").exists()


def test_corrupt_rows_are_partial_and_no_raw_payload(tmp_path):
    folder = write_run(tmp_path, claude_call("one", True)+claude_call("two", True)+claude_call("three", True))
    with (folder/"events.jsonl").open("a", encoding="utf-8") as f:
        f.write("{PRIVATE_CORRUPT\n")
    data=signals.preview(tmp_path,RUN)
    assert data["coverage"]=="partial" and data["malformed_records"]==1
    assert data["signals"][0]["count"]==3 and "PRIVATE" not in json.dumps(data)


def test_pending_call_shows_partial_not_clean(tmp_path):
    write_run(tmp_path, claude_call("one", True)[:1])
    assert signals.preview(tmp_path,RUN)["reason"]=="unmatched_tool_calls"


def test_non_scalar_status_is_not_a_clean_preview(tmp_path):
    write_run(tmp_path,[],status={"invalid":True})
    assert signals.preview(tmp_path,RUN)["coverage"]=="unavailable"


def test_signal_preview_not_exported_to_remote_gateway():
    from buildbible.server.public_policy import owner_route, pc_owner_route
    path=f"/api/connected/project/runs/{RUN}/feedback-signals"
    assert not owner_route("GET",path)
    assert not pc_owner_route("GET",path)
