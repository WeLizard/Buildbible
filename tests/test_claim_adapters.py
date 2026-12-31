"""Real HTTP owner and MCP agent adapters for task generation handoff."""
import asyncio
import json

from fastapi.testclient import TestClient

from buildbible.onboarding import changes, work
from test_manual_work import _connected
from test_mcp_server import _session_run, _text


def test_owner_route_handoff_and_mcp_stale_worker(tmp_path):
    app, owner, _, companion, _, pid = _connected(tmp_path)
    root = f"/api/connected/{pid}"

    async def steps(session):
        claim = work.take(companion, "claude", "T1")
        checkpoint = json.loads(_text(await session.call_tool("task_checkpoint", {
            "task_id": "T1", "claim_id": claim["id"], "summary": "saved",
            "next_step": "run tests", "revision": "head-1"
        })))
        payload = {"task": "T1", "claim_id": claim["id"], "checkpoint_id": checkpoint["id"],
                   "successor": "agent:beta", "reason": "explicit owner handoff"}
        original = changes.read_events(companion)
        assert TestClient(app).post(root + "/task-handoff", json=payload).status_code == 401
        raw = owner.post(root + "/events", json={"kind": "claim_handoff", "target": "T1",
                                               "text": "fake", "ref": claim["id"]})
        assert raw.status_code == 422
        assert changes.read_events(companion) == original
        wrong = owner.post(root + "/task-handoff", json={**payload, "checkpoint_id": "stale"})
        assert wrong.status_code == 422
        response = owner.post(root + "/task-handoff", json=payload)
        assert response.status_code == 201, response.text
        handoff = response.json()
        assert owner.post(root + "/task-handoff", json=payload).json() == handoff
        names = {t.name for t in (await session.list_tools()).tools}
        assert "release_task" in names and "task_handoff" not in names
        error = await session.call_tool("report_result", {"task_id": "T1", "summary": "late",
                                                          "claim_id": claim["id"]})
        assert getattr(error, "isError", getattr(error, "is_error", None))
        status = json.loads(_text(await session.call_tool("task_status", {"task_id": "T1"})))
        assert status["claim"]["holder"] == "agent:beta"
        assert owner.get(root).json()["work"]["T1"] == status
        assert status["claim"]["resume_from"] == checkpoint
        return handoff

    b = asyncio.run(_session_run(companion, steps))
    from buildbible.cli import main
    assert main(["checkpoint", str(companion), "T1", "--agent", "beta", "--claim-id", b["id"],
                 "--next-step", "report", "--summary", "tested", "--revision", "head-2"]) == 0
    assert main(["report", str(companion), "--agent", "beta", "--task", "T1",
                 "--summary", "new result", "--claim-id", b["id"]]) == 0
    result = owner.get(root).json()["work"]["T1"]["result"]
    response = owner.post(root + "/events", json={"kind": "accept", "target": "T1",
                                                "text": "accepted", "ref": result["id"]})
    assert response.status_code == 200
    assert owner.get(root).json()["work"]["T1"]["decision"]["kind"] == "accept"


def test_recovery_owner_only_and_cannot_use_generic_events(tmp_path):
    app, owner, _, companion, _, pid = _connected(tmp_path)
    root = f"/api/connected/{pid}"
    a = work.take(companion, "alpha", "T1")
    payload = {"task":"T1", "expected_version":a["id"], "reason":"old agent stopped",
               "successor":"agent:beta", "confirm_stopped":True}
    before = changes.read_events(companion)
    assert TestClient(app).post(root + "/task-recover", json=payload).status_code == 401
    assert owner.post(root + "/task-recover", json={**payload,"confirm_stopped":False}).status_code == 422
    assert owner.post(root + "/events", json={"kind":"claim_recover","target":"T1",
                                             "text":"fake","ref":a["id"]}).status_code == 422
    assert changes.read_events(companion) == before
    reply = owner.post(root + "/task-recover", json=payload)
    assert reply.status_code == 201, reply.text
    assert owner.get(root).json()["work"]["T1"]["claim"]["recovery"]["checkpoint_unknown"] is True


def test_stale_owner_form_returns_error_and_does_not_append_or_wake(tmp_path):
    _, owner, _, companion, _, pid = _connected(tmp_path)
    root = f"/api/connected/{pid}"
    a = work.take(companion, "alpha", "T1")
    first = work.report(companion, "alpha", "T1", "first", claim_id=a["id"])
    second = work.report(companion, "alpha", "T1", "second", claim_id=a["id"])
    before = changes.read_events(companion)
    for kind in ("accept", "return"):
        response = owner.post(root + "/events", json={"kind":kind,"target":"T1",
                                                      "text":"old form","ref":first["id"]})
        assert response.status_code == 422
        assert changes.read_events(companion) == before
    reply = owner.post(root + "/events", json={"kind":"accept","target":"T1",
                                               "text":"current form","ref":second["id"]})
    assert reply.status_code == 200
    assert owner.get(root).json()["work"]["T1"]["decision"]["kind"] == "accept"
