"""C.4: the project's path in the Studio (HTTP), for an agent (MCP) and in the compact brief.

One journal and one set of owner decisions: a stage is a work target, accepted
with the same accept/return events as a task. Only the owner sets a route and
accepts a stage; the owner's stated position is shown apart from acceptance.
"""
import asyncio
import hashlib
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import changes
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.brief import build_brief, render_compact
from buildbible.onboarding.route import route_state, set_route
from buildbible.server.app import create_app
from conftest import owner_client
from test_mcp_server import _session_run, _text

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts}


def _product(tmp_path):
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Первая задача.**\n", encoding="utf-8")
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       cwd=product, capture_output=True, check=True)
    return product


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    product = _product(tmp_path)
    app = create_app(tmp_path / "state" / "bb.db")
    client = owner_client(app)
    data = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "companion")}).json()
    return app, client, product, Path(data["companion"]), data["project_id"]


def _stage(view, ident):
    return next(s for s in view["stages"] if s["id"] == ident)


def test_initialize_route_from_existing_project_plan(studio):
    app, client, product, companion, pid = studio
    base = f"/api/connected/{pid}"
    task_id = changes.canonical_queue(companion)["items"][0]["id"]
    body = {"goal": "План проекта", "track_ids": ["software"],
            "task_stages": {task_id: "software:goal"}}
    assert TestClient(app).post(base + "/route", json=body).status_code in (401, 403)
    assert client.post(base + "/route", json=body).status_code == 201
    assert client.post(base + "/route", json=body).status_code == 422
    [task] = client.get(base + "/timeline").json()["tasks"]
    assert (task["id"], task["stage_id"], task["status"]) == (task_id, "software:goal", "open")
    assert not task["events"] and not client.get(base + "/route").json()["accepted"]


def test_owner_walks_a_stage_take_submit_accept_over_http(studio):
    app, client, product, companion, pid = studio
    before = _snapshot(product)
    base = f"/api/connected/{pid}/route"
    unset = client.get(base).json()
    assert unset["plan"] is None and unset["status"] == "unset" and unset["here"] == []
    set_route(companion, "owner", "Сервис и игра", ["software", "game"])

    view = client.get(base).json()
    assert [t["id"] for t in view["tracks"]] == ["software", "game"]
    assert all(t["title"] and t["title"] != t["id"] for t in view["tracks"]), "readable direction names"
    assert {h["track_id"]: (h["stage"], h["basis"]) for h in view["here"]} == {
        "software": ("software:goal", "work"), "game": ("game:vision", "work")}
    assert _stage(view, "software:requirements")["status"] == "waiting"

    early = client.post(f"{base}/stages/software:requirements/submit", json={"text": "Готово"})
    assert early.status_code == 422 and "Сначала примите" in early.json()["detail"]

    target = "stage.software.goal"
    taken = client.post(f"/api/connected/{pid}/manual-work", json={"action": "take", "task": target, "text": "Делаю сам"})
    assert taken.status_code == 201
    assert _stage(client.get(base).json(), "software:goal")["status"] == "in_work"
    evidence = client.post(f"/api/connected/{pid}/manual-work",
                           json={"action": "evidence", "task": target, "text": "Обсудили цель с заказчиком"})
    assert evidence.status_code == 201

    submitted = client.post(f"{base}/stages/software:goal/submit",
                            json={"text": "Цель записана", "link": "https://example.invalid/goal"})
    assert submitted.status_code == 201, submitted.text
    result = submitted.json()
    assert result["by"] == "owner" and result["kind"] == "result" and result["target"] == target
    stage = _stage(client.get(base).json(), "software:goal")
    assert stage["status"] == "submitted" and stage["work"]["result"]["id"] == result["id"]
    assert stage["present_evidence_types"] == [], "a manual statement with no named kind proves no kind"
    assert stage["missing_evidence_types"] == ["owner_decision"]

    # The same owner decision as for a task: accept with a reference to the result seen.
    accepted = client.post(f"/api/connected/{pid}/events", json={
        "kind": "accept", "target": target, "text": "Принимаю", "ref": result["id"]})
    assert accepted.status_code == 200
    view = client.get(base).json()
    assert _stage(view, "software:goal")["status"] == "accepted" and view["accepted"] == ["software:goal"]
    assert _stage(view, "software:requirements")["status"] == "open"
    assert dict((h["track_id"], h["stage"]) for h in view["here"])["software"] == "software:requirements"
    overview = client.get(f"/api/connected/{pid}").json()
    assert overview["work"][target]["decision"]["kind"] == "accept"

    # Return sends the next stage back to work, with the same reducer.
    client.post(f"/api/connected/{pid}/manual-work", json={"action": "take", "task": "stage.software.requirements", "text": "Сам"})
    second = client.post(f"{base}/stages/software:requirements/submit", json={"text": "Требования"}).json()
    client.post(f"/api/connected/{pid}/events", json={"kind": "return", "target": "stage.software.requirements",
                                                       "text": "Мало деталей", "ref": second["id"]})
    assert _stage(client.get(base).json(), "software:requirements")["status"] == "in_work"
    assert _snapshot(product) == before, "the owner's project is only read"


def test_route_needs_the_owner_and_refuses_claimed_authors(studio):
    app, client, _, companion, pid = studio
    set_route(companion, "owner", "Сервис", ["software"])
    before = changes.read_events(companion)
    plain = TestClient(app)
    assert plain.get(f"/api/connected/{pid}/route").status_code in (401, 403)
    assert plain.post(f"/api/connected/{pid}/route/stages/software:goal/submit", json={"text": "x"}).status_code in (401, 403)
    for extra in ({"by": "agent:x"}, {"state": {"known": True}}, {"passed": True}):
        bad = client.post(f"/api/connected/{pid}/route/stages/software:goal/submit", json={"text": "x", **extra})
        assert bad.status_code == 422
    for stage, body in (("software:nope", {"text": "x"}), ("../escape", {"text": "x"}),
                        ("software:goal", {"text": "x", "link": "javascript:alert(1)"})):
        assert client.post(f"/api/connected/{pid}/route/stages/{stage}/submit", json=body).status_code in (404, 422)
    assert client.get("/api/connected/unknown-project/route").status_code == 404
    assert changes.read_events(companion) == before


def test_the_owners_word_is_shown_apart_from_acceptance(studio):
    _, client, _, companion, pid = studio
    route = set_route(companion, "owner", "Сервис", ["software"])
    ids = [s["id"] for s in route["stages"]]
    changes._record(companion, "owner", "route_position", None, "Со слов владельца", plan=route["plan"],
                    stage=ids[3], before=ids[:3])
    view = client.get(f"/api/connected/{pid}/route").json()
    assert view["position"]["stage"] == ids[3] and view["position"]["before"] == ids[:3]
    assert view["here"] == [{"track_id": "software", "stage": ids[3], "basis": "owner_word"}]
    assert view["accepted"] == [] and all(s["status"] in ("open", "waiting") for s in view["stages"])
    line = next(l for l in render_compact(build_brief(companion)).splitlines() if l.startswith("ROUTE "))
    assert line.startswith(f"ROUTE software: {ids[0]}. {ids[3]}! {ids[4]}!")
    assert f"owner's word: at {ids[3]}, not an acceptance" in line
    # A position from an older plan is stale and not shown.
    set_route(companion, "owner", "Сервис и игра", ["software", "game"])
    assert client.get(f"/api/connected/{pid}/route").json()["position"] is None


def test_compact_brief_has_the_route_line(studio):
    _, client, _, companion, pid = studio
    assert "ROUTE none" in render_compact(build_brief(companion))
    route = set_route(companion, "owner", "Сервис и игра", ["software", "game"])
    compact = render_compact(build_brief(companion))
    line = next(l for l in compact.splitlines() if l.startswith("ROUTE "))
    assert line.startswith("ROUTE software,game: software:goal. game:vision.")
    assert "software:requirements!" in line and "accepted 0/" in line
    goal = client.post(f"/api/connected/{pid}/route/stages/software:goal/submit", json={"text": "Цель"}).json()
    line = next(l for l in render_compact(build_brief(companion)).splitlines() if l.startswith("ROUTE "))
    assert "software:goal^" in line, "submitted: the owner decides"
    changes.record_owner_event(companion, "accept", "stage.software.goal", "ok", ref=goal["id"])
    line = next(l for l in render_compact(build_brief(companion)).splitlines() if l.startswith("ROUTE "))
    assert "software:goal" not in line and "software:requirements." in line and "accepted 1/" in line
    assert len(route["stages"]) == int(re.search(r"accepted 1/(\d+)", line)[1])


def test_an_agent_submits_a_stage_over_mcp_and_the_owner_accepts_it_over_http(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    product = _product(tmp_path)
    companion = tmp_path / "companion"
    db = tmp_path / "bb.db"
    pid = adopt_project(product, companion, db_path=db)["project_id"]

    async def before_route(session):
        return _text(await session.call_tool("project_route", {}))

    assert "Маршрут не задан" in asyncio.run(_session_run(companion, before_route))
    set_route(companion, "owner", "Сервис", ["software"])

    async def steps(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        route = _text(await session.call_tool("project_route", {}))
        early = await session.call_tool("submit_stage", {"stage": "software:requirements", "summary": "Рано"})
        await session.call_tool("take_task", {"task_id": "stage.software.goal"})
        done = _text(await session.call_tool("submit_stage", {"stage": "software:goal", "summary": "Цель согласована",
                                                              "link": "https://example.invalid/pr/1"}))
        after = _text(await session.call_tool("project_route", {}))
        return tools, route, early, done, after

    tools, route, early, done, after = asyncio.run(_session_run(companion, steps))
    assert {"project_route", "submit_stage"} <= tools
    assert not tools & {"set_route", "accept_stage", "accept", "return_stage"}, "only the owner sets a route or accepts"
    assert ". software:goal «" in route and "[stage.software.goal]" in route
    assert "! software:requirements" in route and "сначала владелец примет: software:goal" in route
    assert getattr(early, "is_error", getattr(early, "isError", None)) is True and "Сначала примите" in _text(early)
    assert done.startswith("software:goal: сдано") and "принимает владелец" in done
    assert "^ software:goal" in after

    # An agent's own "accept" line in the journal decides nothing.
    changes._record(companion, "agent:claude", "accept", "stage.software.goal", "сам принял", ref="anything")
    assert route_state(companion)["accepted"] == []

    client = owner_client(create_app(db))
    view = client.get(f"/api/connected/{pid}/route").json()
    stage = _stage(view, "software:goal")
    assert stage["status"] == "submitted" and stage["work"]["result"]["agent"] == "claude"
    ok = client.post(f"/api/connected/{pid}/events", json={"kind": "accept", "target": stage["target"],
                                                          "text": "Принято", "ref": stage["work"]["result"]["id"]})
    assert ok.status_code == 200
    assert client.get(f"/api/connected/{pid}/route").json()["accepted"] == ["software:goal"]


def test_route_js_builds_text_without_html_and_uses_plain_words():
    script = (WEB / "route.js").read_text(encoding="utf-8")
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert unsafe not in script, unsafe
    controls = (WEB / "kit" / "controls.js").read_text(encoding="utf-8")
    assert "globalThis.BBControls.shell" in script and "createTextNode" in controls
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert unsafe not in controls, unsafe
    shown = " ".join(a + b for a, b in re.findall(r"'([^'\n]*)'|`([^`\n]*)`", script))  # string literals
    for railway in ("станц", "рельс", "остановк", "состав", "вагон", "проводник", "депо"):
        assert railway not in shown.lower(), f"plan words stay out of the Studio: {railway}"
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index('src="/static/route.js"') < html.index('src="/static/connected.js"')
    assert "BBRoute.block(" in (WEB / "connected.js").read_text(encoding="utf-8")
    assert ".rt-line" in (WEB / "studio.css").read_text(encoding="utf-8")



def _said(companion, count=3):
    route = set_route(companion, "owner", "Сервис", ["software"])
    ids = [s["id"] for s in route["stages"]]
    changes._record(companion, "owner", "route_position", None, "Со слов владельца", plan=route["plan"],
                    stage=ids[count], before=ids[:count])
    return ids


def test_the_owner_accepts_the_stages_passed_by_their_word_at_once(studio):
    app, client, product, companion, pid = studio
    before = _snapshot(product)
    ids = _said(companion)
    url = f"/api/connected/{pid}/route/accept-said"
    view = client.get(f"/api/connected/{pid}/route").json()
    assert _stage(view, ids[3])["status"] == "waiting" and _stage(view, ids[3])["blocked_by"] == [ids[2]]
    journal = len(changes.read_events(companion))
    assert TestClient(app).post(url, json={"stages": ids[:3]}).status_code in (401, 403)
    for wrong in ({"stages": ids[:2]}, {"stages": ids[:4]}, {"stages": ids[:3], "by": "agent:x"}, {"stages": []}):
        assert client.post(url, json=wrong).status_code == 422, wrong
    assert len(changes.read_events(companion)) == journal, "a refused request writes nothing"

    done = client.post(url, json={"stages": list(reversed(ids[:3]))}).json()
    assert done["accepted"] == ids[:3], "accepted in route order"
    events = changes.read_events(companion)[journal:]
    assert [e["kind"] for e in events] == ["result", "accept"] * 3 and all(e["by"] == "owner" for e in events)
    for result, accept in zip(events[::2], events[1::2]):
        assert accept["ref"] == result["id"] and accept["target"] == result["target"]
        assert accept["basis"] == "owner_word" and "со слов владельца" in accept["text"]
        assert "со слов владельца" in result["text"]
    view = client.get(f"/api/connected/{pid}/route").json()
    assert view["accepted"] == ids[:3]
    assert _stage(view, ids[3])["status"] == "open" and _stage(view, ids[3])["blocked_by"] == []
    assert view["here"] == [{"track_id": "software", "stage": ids[3], "basis": "work"}]
    assert all(_stage(view, i)["work"]["verdict"] != "checks_passed" for i in ids[:3]), "the owner's word is not a test"
    assert client.post(url, json={"stages": ids[:3]}).status_code == 422, "nothing left to accept"
    assert _snapshot(product) == before


def test_a_said_stage_with_its_own_work_is_left_to_its_own_decision(studio):
    _, client, _, companion, pid = studio
    ids = _said(companion)
    changes.record_agent_event(companion, "claude", "take", f"stage.{ids[1].replace(':', '.')}", "беру")
    view = client.get(f"/api/connected/{pid}/route").json()
    assert _stage(view, ids[1])["status"] == "in_work"
    journal = len(changes.read_events(companion))
    reply = client.post(f"/api/connected/{pid}/route/accept-said", json={"stages": [ids[0], ids[2]]})
    assert reply.status_code == 422 and ids[1] in reply.json()["detail"], "the later one waits for the stage in work"
    assert len(changes.read_events(companion)) == journal


def test_said_stages_are_accepted_all_or_none_even_after_somebody_let_go_of_one(studio):
    from buildbible.onboarding import work
    from buildbible.onboarding.claims import save_checkpoint, transition_claim
    _, client, _, companion, pid = studio
    ids = _said(companion)
    url, target = f"/api/connected/{pid}/route/accept-said", f"stage.{ids[1].replace(':', '.')}"
    claim = work.take(companion, "alpha", target)
    point = save_checkpoint(companion, "agent:alpha", target, claim["id"], "next", "saved", "rev")
    transition_claim(companion, "agent:alpha", target, claim["id"], point["id"], reason="pause")
    done = client.post(url, json={"stages": ids[:3]})
    assert done.status_code == 200, done.text
    assert done.json()["accepted"] == ids[:3]
    assert client.get(f"/api/connected/{pid}/route").json()["accepted"] == ids[:3]
    late = claim["id"]
    with pytest.raises(ValueError):  # who let go of it does not write into it any more
        work.report(companion, "alpha", target, "late", claim_id=late)


def test_route_js_offers_to_accept_the_said_stages():
    script = (WEB / "route.js").read_text(encoding="utf-8")
    assert "/route/accept-said" in script and "Принять пройденные этапы" in script
    assert "Примите их, чтобы сдавать следующие" in script


def test_a_stage_waiting_for_the_owner_is_named_on_the_page(studio):
    app, client, product, companion, pid = studio
    assert client.get(f"/api/connected/{pid}").json()["stage_titles"] == {}, "no route, no stage names"
    ids = _said(companion)
    data = client.get(f"/api/connected/{pid}").json()
    view = client.get(f"/api/connected/{pid}/route").json()
    target = "stage." + ids[0].replace(":", ".")
    assert data["stage_titles"][target] == _stage(view, ids[0])["title"]
    assert len(data["stage_titles"]) == len(view["stages"])
