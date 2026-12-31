from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from buildbible.onboarding.feedback import FeedbackStore, Conflict


def scope(tmp_path, name="p"):
    root = tmp_path / name
    (root / ".buildbible").mkdir(parents=True)
    (root / ".buildbible/project.json").write_text(json.dumps({"id":name,"metadata":{"layout":"companion"}}), encoding="utf-8")
    return root


def report(s, key, **extra):
    return s.report(key, {"category":"bug","title":"Wrong frame","actual":"Output absent","component_id":"bridge", "version":"1",**extra})


def test_independent_observations_and_retry(tmp_path):
    root=scope(tmp_path)
    a=FeedbackStore.project(root,"agent:alpha")
    first=report(a,"a")
    assert report(a,"a")==first
    with pytest.raises(Conflict):
        report(a,"a",actual="different")
    b=FeedbackStore.project(root,"agent:beta")
    second=report(b,"a")
    assert first["observation_id"]!=second["observation_id"]
    assert first["issue_id"]!=second["issue_id"]
    row=b.get(second["issue_id"])
    assert row["similar_issue_ids"]==[first["issue_id"]]
    third=report(a,"b",version="2")
    assert a.get(third["issue_id"])["similar_issue_ids"]==[]
    assert a.list()["total"]==3


def test_concurrent_idempotency(tmp_path):
    root=scope(tmp_path)
    def submit(_):
        return report(FeedbackStore.project(root,"agent:alpha"),"retry")
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows=list(pool.map(submit,range(10)))
    assert all(r==rows[0] for r in rows)
    assert FeedbackStore.project(root,"agent:alpha").list()["total"]==1


def test_owner_merge_split_clarification_and_scope(tmp_path):
    root=scope(tmp_path)
    other=scope(tmp_path,"q")
    a=FeedbackStore.project(root,"agent:alpha")
    b=FeedbackStore.project(root,"agent:beta")
    own=FeedbackStore.project(root,"owner",owner=True)
    one=report(a,"one"); two=report(b,"two")
    with pytest.raises(ValueError):
        FeedbackStore.project(other,"agent:alpha").get(one["issue_id"])
    with pytest.raises(ValueError):
        b.clarify(one["observation_id"],"new","text")
    a.clarify(one["observation_id"],"new","More facts")
    first=own.get(one["issue_id"]); second=own.get(two["issue_id"])
    body={"action":"merge","source_issue_id":two["issue_id"],"expected_revision":first["revision"],"source_revision":second["revision"],"reason":"Same actual cause"}
    with pytest.raises(ValueError):
        a.decide(one["issue_id"],"merge",body)
    merged=own.decide(one["issue_id"],"merge",body)
    assert own.decide(one["issue_id"],"merge",body)==merged
    row=own.get(one["issue_id"])
    assert len(row["observations"])==2 and row["observations"][0]["id"]==one["observation_id"]
    assert own.get(two["issue_id"])["status"]=="DUPLICATE"
    with pytest.raises(Conflict):
        own.decide(one["issue_id"],"stale",{"action":"triage","expected_revision":first["revision"],"reason":"old"})
    split=own.decide(one["issue_id"],"split",{"action":"split","expected_revision":row["revision"],"observation_ids":[two["observation_id"]],"reason":"Different cause"})
    assert len(own.get(split["issue_id"])["observations"])==1
    assert len(own.get(one["issue_id"])["observations"])==1
    assert own.get(one["issue_id"])["observations"][0]["actual"]=="Output absent"
    assert own.get(one["issue_id"])["observations"][0]["clarifications"][0]["text"]=="More facts"
    assert "merge" in [item["action"] for item in own.get(one["issue_id"])["history"]]
    assert "split" in [item["action"] for item in own.get(one["issue_id"])["history"]]


def test_empty_read_does_not_create_database(tmp_path):
    root=scope(tmp_path)
    a=FeedbackStore.project(root,"agent:alpha")
    assert a.list()["total"]==0
    assert not a.path.exists()


def test_reject_spoofing_and_paths(tmp_path):
    root=scope(tmp_path)
    a=FeedbackStore.project(root,"agent:alpha")
    for bad in ({"actor_id":"owner"},{"project_id":"q"},{"evidence_refs":["../../secret"]},{"actual":"Authorization: Bearer abcsecret"}):
        with pytest.raises(ValueError):
            report(a,"a",**bad)
    assert a.list()["total"]==0



def test_http_cli_mcp_same_scope_and_no_queue_change(tmp_path):
    import asyncio
    import os
    import subprocess
    import sys
    from pathlib import Path
    from fastapi.testclient import TestClient
    from test_manual_work import _connected, _snapshot
    from test_entry_identity_projection import _session_run
    from test_mcp_server import _text
    from buildbible.onboarding.changes import read_events
    app,client,product,companion,db,pid=_connected(tmp_path,git=False)
    before=_snapshot(product)
    journal=read_events(companion)
    scope_key="project:"+pid
    url="/api/feedback/issues"
    body={"category":"ux","title":"Hidden choice","actual":"No feedback"}
    assert TestClient(app).get(url).status_code in (401,403)
    assert TestClient(app).post("/api/feedback/observations",json={"scope":scope_key,"key":"x","payload":body}).status_code in (401,403)
    human=client.post("/api/feedback/observations",json={"scope":scope_key,"key":"human","payload":body})
    assert human.status_code==201,human.text
    first=human.json()
    proc=subprocess.run([sys.executable,"-B","-m","buildbible.cli","feedback","add",str(companion),"--agent","claude","--key","agent-one","--payload",json.dumps(body)],capture_output=True,encoding="utf-8",timeout=30,env={**os.environ,"PYTHONPATH":str(Path(__file__).resolve().parents[1]/"src")})
    assert proc.returncode==0,proc.stderr
    second=json.loads(proc.stdout)
    assert second["issue_id"]!=first["issue_id"]
    async def steps(session):
        names={tool.name for tool in (await session.list_tools()).tools}
        assert {"feedback_report","feedback_list","feedback_get","feedback_clarify"}<=names
        assert "feedback_decide" not in names
        result=await session.call_tool("feedback_report",{"key":"agent-one","payload":body})
        assert json.loads(_text(result))==second
        listed=json.loads(_text(await session.call_tool("feedback_list",{})))
        assert listed["total"]==2
        shown=json.loads(_text(await session.call_tool("feedback_get",{"issue_id":first["issue_id"]})))
        assert shown["observations"][0]["actor_id"]=="owner"
        denied=await session.call_tool("feedback_report",{"key":"spoof","payload":{**body,"actor_id":"owner"}})
        assert getattr(denied,"isError",getattr(denied,"is_error",None))
    asyncio.run(_session_run(companion,steps))
    all_rows=client.get(url).json()
    assert all_rows["total"]==2
    assert {r["id"] for r in all_rows["issues"]}=={first["issue_id"],second["issue_id"]}
    row=client.get(f"/api/feedback/issues/{first['issue_id']}",params={"scope":scope_key}).json()
    assert row["observations"][0]["actor_id"]=="owner"
    assert client.get(f"/api/feedback/issues/{first['issue_id']}",params={"scope":"studio"}).status_code==404
    assert client.post(f"/api/feedback/issues/{first['issue_id']}/decisions",json={"scope":scope_key,"key":"merge","payload":{"action":"merge","source_issue_id":second["issue_id"],"expected_revision":1,"source_revision":1,"reason":"Same cause"}}).status_code==200
    assert len(client.get(f"/api/feedback/issues/{first['issue_id']}",params={"scope":scope_key}).json()["observations"])==2
    assert read_events(companion)==journal
    assert _snapshot(product)==before


def test_discovery_cannot_use_feedback(tmp_path,monkeypatch):
    from buildbible.onboarding.mcp_server import registered_tool_names
    from buildbible.cli import main
    from buildbible.server.public_policy import owner_route, pc_owner_route
    root=scope(tmp_path)
    assert not any(n.startswith("feedback_") for n in registered_tool_names(True))
    monkeypatch.setenv("BUILDBIBLE_MCP_PROFILE","discovery")
    with pytest.raises(SystemExit):
        main(["feedback","list",str(root),"--agent","alpha"])
    assert not owner_route("POST","/api/feedback/observations")
    assert not pc_owner_route("POST","/api/feedback/observations")



def test_detail_is_bounded_and_can_resume_pages(tmp_path):
    root=scope(tmp_path)
    a=FeedbackStore.project(root,"agent:alpha")
    first=report(a,"first")
    for n in range(7):
        a.clarify(first["observation_id"],"clarify"+str(n),"fact"+str(n))
    row=a.get(first["issue_id"],history_limit=2,clarification_limit=2)
    assert row["history_total"]==8 and len(row["history"])==2
    assert row["observations"][0]["clarification_total"]==7
    assert len(row["observations"][0]["clarifications"])==2
    next_page=a.get(first["issue_id"],history_limit=2,history_offset=2,clarification_limit=2,clarification_offset=2)
    assert [h["seq"] for h in row["history"]]!=[h["seq"] for h in next_page["history"]]
    assert [c["text"] for c in next_page["observations"][0]["clarifications"]]==["fact2","fact3"]
    own=FeedbackStore.project(root,"owner",owner=True)
    second=report(a,"second")
    own.decide(first["issue_id"],"merge",{"action":"merge","source_issue_id":second["issue_id"],
        "expected_revision":row["revision"],"source_revision":1,"reason":"Verified"})
    assert own.get(first["issue_id"],observation_limit=1)["observation_total"]==2
    assert own.get(first["issue_id"],observation_limit=1,observation_offset=1)["observations"][0]["id"]==second["observation_id"]


def test_corrupt_storage_is_explicit_and_never_reported_saved(tmp_path):
    from buildbible.onboarding.feedback import StorageUnavailable
    root=scope(tmp_path)
    a=FeedbackStore.project(root,"agent:alpha")
    a.path.write_bytes(b"not a database")
    before=a.path.read_bytes()
    with pytest.raises(StorageUnavailable):
        report(a,"bad")
    with pytest.raises(StorageUnavailable):
        a.list()
    assert a.path.read_bytes()==before


def test_http_unavailable_scope_not_counted_as_empty(tmp_path):
    from test_manual_work import _connected
    app,client,product,companion,db,pid=_connected(tmp_path,git=False)
    scope_key="project:"+pid
    path=FeedbackStore.project(companion,"agent:alpha").path
    path.write_bytes(b"not a database")
    response=client.get("/api/feedback/issues",params={"scope":scope_key})
    assert response.status_code==503
    all_response=client.get("/api/feedback/issues")
    assert all_response.status_code==200
    assert scope_key in all_response.json()["unavailable_scopes"]
    response=client.post("/api/feedback/observations",json={"scope":scope_key,"key":"x","payload":{"category":"bug","title":"Test","actual":"Test"}})
    assert response.status_code==503
    assert path.read_bytes()==b"not a database"



def test_casefold_search_version_and_source_filters(tmp_path):
    root=scope(tmp_path)
    a=FeedbackStore.project(root,"agent:alpha")
    first=report(a,"first",title="Курилка не отвечает",version="2",confidence="observed")
    report(FeedbackStore.project(root,"agent:beta"),"second",title="КУРИЛКА связана",version="1")
    assert a.list(query="курилка")["total"]==2
    assert a.list(query="КУРИЛКА",version="2")["issues"][0]["id"]==first["issue_id"]
    assert a.list(actor="agent:alpha",confidence="observed")["total"]==1


def test_bad_input_is_never_an_unhandled_exception(tmp_path):
    root=scope(tmp_path)
    own=FeedbackStore.project(root,"owner",owner=True)
    row=report(own,"first")
    for action in ([],{},None,5):
        with pytest.raises(ValueError):
            own.decide(row["issue_id"],"bad",{"action":action,"expected_revision":1,"reason":"bad"})
    with pytest.raises(ValueError):
        own.get(row["issue_id"],observation_offset=10**100)
    with pytest.raises(ValueError):
        own.get("../outside")



def test_evidence_reference_resolves_existing_workspace_and_rejects_other_sources(tmp_path):
    from test_shared_workspace import _make_game_project
    from buildbible.onboarding import workspace
    _,_,_,_,_,companion=_make_game_project(tmp_path)
    product=workspace.workspace_search(companion,"hero_avatar")["items"][0]
    foreign=workspace.workspace_search(companion,"PlayerMove")["items"][0]
    a=FeedbackStore.project(companion,"agent:alpha")
    first=report(a,"ref",evidence_refs=[product["id"]])
    assert a.get(first["issue_id"])["observations"][0]["evidence_refs"]==[product["id"]]
    with pytest.raises(ValueError):
        report(a,"foreign",evidence_refs=[foreign["id"]])
    with pytest.raises(ValueError):
        report(a,"missing",evidence_refs=["res:000000000000"])
    assert a.list()["total"]==1
