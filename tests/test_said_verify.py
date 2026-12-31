"""An agent checks the stages the owner passed by their word against the files; the owner decides.

Neutral fixtures. The agent only reads the product and reports; it never accepts (rule 7).
"""
import asyncio

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import changes, route
from buildbible.onboarding.brief import build_brief, render_compact
from test_mcp_server import _session_run, _text
from test_route_studio import _said, _snapshot, _stage, studio  # noqa: F401  (studio is a fixture)


def _ask(client, pid, stages):
    return client.post(f"/api/connected/{pid}/route/verify-said", json={"stages": stages})


def _view(client, pid):
    return client.get(f"/api/connected/{pid}/route").json()


def _kinds(companion, start=0):
    return [e["kind"] for e in changes.read_events(companion)[start:]]


def _route_line(companion):
    return next(l for l in render_compact(build_brief(companion)).splitlines() if l.startswith("ROUTE"))


def test_request_is_owner_only_and_must_be_said_stages(studio):
    app, client, product, companion, pid = studio
    ids = _said(companion)
    url = f"/api/connected/{pid}/route/verify-said"
    assert TestClient(app).post(url, json={"stages": ids[:1]}).status_code in (401, 403)
    journal = len(changes.read_events(companion))
    for wrong in ({"stages": []}, {"stages": [ids[3]]}, {"stages": ["nope:nope"]}, {"stages": ids[:1], "by": "x"}):
        assert client.post(url, json=wrong).status_code == 422, wrong
    assert len(changes.read_events(companion)) == journal
    done = _ask(client, pid, ids[:2]).json()
    assert done["requested"] == ids[:2]
    events = changes.read_events(companion)[journal:]
    assert [e["kind"] for e in events] == ["stage_verify_requested"] * 2 and all(e["by"] == "owner" for e in events)
    assert _ask(client, pid, ids[:2]).json()["already_requested"] == ids[:2], "no duplicate request"
    assert len(changes.read_events(companion)) == journal + 2
    view = _view(client, pid)
    assert _stage(view, ids[0])["said"] is True and _stage(view, ids[3])["said"] is False
    assert _stage(view, ids[0])["verify"]["state"] == "requested" and _stage(view, ids[2])["verify"] is None
    assert view["agents"] == []
    assert all(s["status"] != "accepted" for s in view["stages"])


def test_confirmed_report_hands_the_stage_in_and_the_owner_accepts_on_evidence(studio):
    app, client, product, companion, pid = studio
    ids = _said(companion)
    before = _snapshot(product)
    _ask(client, pid, ids[:1])
    todo = route.said_stages_to_verify(companion)
    assert [r["id"] for r in todo] == [ids[0]]
    assert todo[0]["evidence_types"] and todo[0]["position"]["stage"] == ids[3]
    done = route.report_said_stage(companion, "checker", ids[0], "confirmed", "Файл очереди на месте",
                                   [{"path": "TASKS.md", "note": "очередь"}])
    view = _view(client, pid)
    stage = _stage(view, ids[0])
    assert stage["status"] == "submitted" and stage["said"] is False
    assert stage["work"]["result"]["agent"] == "checker" and stage["work"]["result"]["files"] == [
        {"path": "TASKS.md", "note": "очередь"}]
    assert stage["work"]["decision"] is None, "an agent never accepts"
    verify = stage["verify"]
    assert verify["state"] == "confirmed" and verify["result_id"] == done["result"] == stage["work"]["result"]["id"]
    assert verify["by"] == "agent:checker" and verify["evidence"] == [{"path": "TASKS.md", "note": "очередь"}]
    assert view["accepted"] == []
    ok = client.post(f"/api/connected/{pid}/events", json={"kind": "accept", "target": stage["target"],
                                                          "text": "Принято по свидетельству", "ref": done["result"]})
    assert ok.status_code == 200
    assert _view(client, pid)["accepted"] == [ids[0]]
    assert _snapshot(product) == before, "the product is read-only"


def test_missing_and_contradicts_are_recorded_without_a_status_change(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)
    _ask(client, pid, ids[:2])
    route.report_said_stage(companion, "checker", ids[0], "missing", "Нет нужного файла")
    route.report_said_stage(companion, "checker", ids[1], "contradicts", "Файл говорит обратное",
                            [{"path": "AGENTS.md", "note": "противоречие"}])
    view = _view(client, pid)
    assert _stage(view, ids[0])["verify"]["state"] == "missing" and _stage(view, ids[0])["verify"]["result_id"] is None
    assert _stage(view, ids[1])["verify"]["state"] == "contradicts"
    assert _stage(view, ids[1])["verify"]["evidence"][0]["path"] == "AGENTS.md"
    assert _stage(view, ids[0])["status"] == "open" and _stage(view, ids[1])["status"] == "waiting"
    assert _stage(view, ids[0])["said"] is True and route.said_stages_to_verify(companion) == []
    assert "result" not in _kinds(companion) and "accept" not in _kinds(companion)
    _ask(client, pid, ids[:1])  # a new request after a report resets it
    assert _stage(_view(client, pid), ids[0])["verify"]["state"] == "requested"


def test_the_agent_cannot_report_unasked_stages_or_foreign_files(studio, tmp_path):
    _, client, product, companion, pid = studio
    ids = _said(companion)
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")
    _ask(client, pid, ids[:1])
    journal = len(changes.read_events(companion))
    bad = [(ids[1], "missing", "x", []), (ids[3], "confirmed", "x", [{"path": "TASKS.md"}]),
           (ids[0], "accepted", "x", []), (ids[0], "confirmed", "x", []),
           (ids[0], "confirmed", "x", [{"path": "../outside.txt"}]),
           (ids[0], "confirmed", "x", [{"path": str(tmp_path / "outside.txt")}]),
           (ids[0], "missing", "x", [{"path": "no/such/file"}]),
           (ids[0], "missing", "", []), (ids[0], "missing", "x", [{"note": "no path"}])]
    for stage, verdict, text, evidence in bad:
        with pytest.raises(ValueError):
            route.report_said_stage(companion, "checker", stage, verdict, text, evidence)
    assert len(changes.read_events(companion)) == journal, "a refused report writes nothing"


def test_a_confirmed_stage_may_follow_another_stage_still_to_be_accepted(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)
    _ask(client, pid, ids[:3])
    for stage in ids[:3]:
        route.report_said_stage(companion, "checker", stage, "confirmed", "ok", [{"path": "TASKS.md"}])
    assert [s["status"] for s in _view(client, pid)["stages"][:3]] == ["submitted"] * 3


def test_withdraw_reopens_the_stage_and_later_stages_wait(studio):
    app, client, _, companion, pid = studio
    ids = _said(companion)
    url = f"/api/connected/{pid}/route/stages/{ids[0]}/said"
    assert TestClient(app).post(url, json={"action": "withdraw"}).status_code in (401, 403)
    assert client.post(url, json={"action": "bogus"}).status_code == 422
    assert client.post(f"/api/connected/{pid}/route/stages/{ids[3]}/said", json={"action": "withdraw"}).status_code == 422
    _ask(client, pid, ids[:1])
    done = client.post(url, json={"action": "withdraw", "text": "Это было ошибкой"})
    assert done.status_code == 200 and done.json()["withdrawn"] == ids[0]
    view = _view(client, pid)
    first = _stage(view, ids[0])
    assert first["said"] is False and first["status"] == "open" and first["verify"] is None
    assert view["position"]["stage"] == ids[3] and view["position"]["withdrawn"] == [ids[0]]
    assert [s["id"] for s in view["stages"] if s["said"]] == ids[1:3]
    assert _stage(view, ids[1])["status"] == "waiting" and _stage(view, ids[1])["blocked_by"] == [ids[0]]
    assert client.post(f"/api/connected/{pid}/route/accept-said", json={"stages": ids[1:3]}).status_code == 422, \
        "later stages wait for the reopened one"
    assert client.post(url, json={"action": "withdraw"}).status_code == 422, "no longer said"
    with pytest.raises(ValueError):  # a moot request cannot be answered
        route.report_said_stage(companion, "checker", ids[0], "missing", "x")


def test_single_stage_accept_matches_the_batch_texts(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)

    def url(stage):
        return f"/api/connected/{pid}/route/stages/{stage}/said"

    assert client.post(url(ids[1]), json={"action": "accept"}).status_code == 422, "needs the first one accepted"
    journal = len(changes.read_events(companion))
    done = client.post(url(ids[0]), json={"action": "accept"}).json()
    assert done["accepted"] == [ids[0]]
    result, accept = changes.read_events(companion)[journal:]
    assert (result["kind"], accept["kind"]) == ("result", "accept") and accept["ref"] == result["id"]
    assert result["text"] == route.SAID_RESULT and accept["text"] == route.SAID_ACCEPT
    assert accept["basis"] == "owner_word"
    view = _view(client, pid)
    assert view["accepted"] == [ids[0]] and [s["id"] for s in view["stages"] if s["said"]] == ids[1:3]
    assert _stage(view, ids[1])["blocked_by"] == []


def test_the_brief_tells_the_agent_to_verify(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)
    assert "VERIFY" not in render_compact(build_brief(companion))
    _ask(client, pid, ids[:2])
    assert f"VERIFY {ids[0]} {ids[1]}" in _route_line(companion)
    route.report_said_stage(companion, "checker", ids[0], "missing", "нет")
    line = _route_line(companion)
    assert f"VERIFY {ids[1]}:" in line and ids[0] not in line.split("VERIFY")[1]


def test_old_journals_without_these_events_still_load(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)
    view = _view(client, pid)
    assert all(s["verify"] is None for s in view["stages"]) and view["position"]["withdrawn"] == []
    assert route.said_stages_to_verify(companion) == []
    # forged lines are ignored: an agent cannot request, an owner-signed report is not an agent's
    target = route.stage_target(ids[0])
    changes._record(companion, "agent:x", "stage_verify_requested", target, "forged")
    changes._record(companion, "owner", "stage_verify_report", target, "forged", verdict="confirmed")
    changes._record(companion, "agent:x", "stage_said_withdrawn", target, "forged")
    view = _view(client, pid)
    assert _stage(view, ids[0])["verify"] is None and _stage(view, ids[0])["said"] is True


def test_the_agent_works_through_mcp(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)
    changes.ack(companion, "claude", [changes.read_events(companion)[-1]["id"]], "acknowledged")
    assert _view(client, pid)["agents"] == ["claude"]
    _ask(client, pid, ids[:2])

    async def steps(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        listed = _text(await session.call_tool("said_stages_to_verify", {}))
        routed = _text(await session.call_tool("project_route", {}))
        ok = _text(await session.call_tool("report_said_stage", {
            "stage": ids[0], "verdict": "confirmed", "text": "Нашла", "evidence": [{"path": "TASKS.md", "note": "n"}]}))
        refused = await session.call_tool("report_said_stage", {"stage": ids[2], "verdict": "missing", "text": "x"})
        outside = await session.call_tool("report_said_stage", {
            "stage": ids[1], "verdict": "confirmed", "text": "x", "evidence": [{"path": "../x"}]})
        return tools, listed, routed, ok, refused, outside

    tools, listed, routed, ok, refused, outside = asyncio.run(_session_run(companion, steps))
    assert {"said_stages_to_verify", "report_said_stage"} <= tools
    assert not {t for t in tools if "accept" in t}
    assert ids[0] in listed and ids[1] in listed and ids[2] not in listed
    assert "VERIFY" in routed and ids[0] in routed
    assert "подтверждено" in ok
    assert all(getattr(r, "isError", getattr(r, "is_error", None)) for r in (refused, outside))
    assert _stage(_view(client, pid), ids[0])["status"] == "submitted"
