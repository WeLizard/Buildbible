'''Stored-observation recurrence: exact fingerprints are candidates, not incidents.'''
import asyncio,json,os,subprocess,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
import pytest
from buildbible.onboarding.feedback import FeedbackStore
from buildbible.onboarding.changes import read_events
from test_manual_work import _connected,_manual,_snapshot


def report(st,key,**extra):
    return st.report(key,{"category":"ux","title":"Hidden choice","actual":"Button not displayed","version":"v1","component_id":"studio",**extra})


def test_exact_recurrence_counts_distinct_sources_not_merged_issues(tmp_path):
    app,client,product,c,db,pid=_connected(tmp_path,git=False)
    a=FeedbackStore.project(c,"agent:alpha")
    b=FeedbackStore.project(c,"agent:beta")
    own=FeedbackStore.project(c,"owner",owner=True)
    assert a.recurrences()=={"scope":pid,"total":0,"groups":[]}
    assert not a.path.exists()
    first=report(a,"r1",task_id="T1",run_id="run-a",confidence="observed")
    assert report(a,"r1",task_id="T1",run_id="run-a",confidence="observed")==first
    second=report(b,"r2",title=" HIDDEN   CHOICE ",task_id="T1",run_id="run-b",confidence="reproduced")
    third=report(a,"r3",task_id="T2",confidence="unknown")
    other=report(a,"r4",version="v2",task_id="T3")
    fourth=report(a,"r5",version="v2",task_id="T3")
    diff_adapter=report(a,"r6",version="v1",adapter_version="new")
    # Manual merge may combine two fingerprints; recurrence still follows source observations.
    own.decide(first["issue_id"],"merge",{"action":"merge","expected_revision":1,"reason":"Related","source_issue_id":other["issue_id"],"source_revision":1})
    events=read_events(c);files=_snapshot(product);db_before=own.path.read_bytes()
    groups=own.recurrences()
    assert groups["total"]==2
    g=groups["groups"][0]
    assert g["observation_count"]==3 and g["actor_count"]==2
    assert g["task_count"]==2 and g["task_context_observations"]==3
    assert g["run_count"]==2 and g["run_context_observations"]==2
    assert set(g["issue_ids"])=={first["issue_id"],second["issue_id"],third["issue_id"]}
    assert g["reproduced_count"]==1 and g["observed_count"]==1
    assert g["after_resolution_reports"]==0 and g["after_resolution_reproduced"]==0
    assert groups["groups"][1]["observation_count"]==2
    assert set(groups["groups"][1]["issue_ids"])=={first["issue_id"],fourth["issue_id"]}
    assert own.recurrences(limit=1,offset=1)["groups"]==groups["groups"][1:]
    assert own.recurrences(min_observations=3)["total"]==1
    assert own.path.read_bytes()==db_before and read_events(c)==events and _snapshot(product)==files
    with pytest.raises(ValueError):own.recurrences(limit=101)
    with pytest.raises(ValueError):own.recurrences(min_observations=1)


def test_dated_repeat_after_owner_resolution_is_candidate_not_regression(tmp_path,monkeypatch):
    from buildbible.onboarding import feedback
    app,client,product,c,db,pid=_connected(tmp_path,git=False)
    now=[datetime(2026,1,1,12,tzinfo=timezone.utc)]
    monkeypatch.setattr(feedback,"_now",lambda:now[0].isoformat())
    a=FeedbackStore.project(c,"agent:alpha");own=FeedbackStore.project(c,"owner",owner=True)
    first=report(a,"first",confidence="reproduced")
    task=own.task_candidates()["tasks"][0]["id"]
    issue=first["issue_id"]
    own.link_task(issue,"link",{"expected_revision":1,"task_id":task,"reason":"Existing","target_project_id":pid},own)
    for action in ("take","evidence"):
        assert _manual(client,pid,action,task=task).status_code==201
    result=_manual(client,pid,"result",task=task).json()
    assert client.post(f"/api/connected/{pid}/events",json={"kind":"accept","target":task,"ref":result["id"],"text":"Owner accepted"}).status_code==200
    row=own.get(issue);proof=row["task_link"]["proof"]
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v1","before":"Before","after":"After","reason":"Review","evidence_ids":proof["evidence_ids"],"evidence_refs":[]}
    verified=own.verify_resolution(issue,"verify",body,own)
    now[0]+=timedelta(seconds=1)
    report(a,"only-verified",confidence="reproduced")
    assert own.recurrences()["groups"][0]["after_resolution_reports"]==0
    now[0]+=timedelta(seconds=1)
    row=own.get(issue)
    resolution=own.resolve(issue,"resolve",{"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":verified["verification_id"],"reason":"Manual solution","instruction":"Use fixture"},own)
    resolved_at=now[0].isoformat()
    now[0]+=timedelta(seconds=1)
    unknown=report(a,"after-unknown",confidence="unknown")
    reproduced=report(FeedbackStore.project(c,"agent:beta"),"after-reproduced",confidence="reproduced")
    report(a,"different-version",version="v2",confidence="reproduced")
    g=own.recurrences()["groups"][0]
    assert g["last_resolution"]["resolution_id"]==resolution["resolution_id"]
    assert g["last_resolution"]["resolved_at"]==resolved_at and not g["last_resolution"]["symptom_coverage_inferred"]
    assert g["after_resolution_reports"]==2 and g["after_resolution_reproduced"]==1 and g["after_resolution_open_reproduced"]==1
    assert g["candidate_only"] is True
    assert own.get(issue)["status"]=="RESOLVED"
    assert own.get(unknown["issue_id"])["status"]=="NEW" and own.get(reproduced["issue_id"])["status"]=="NEW"
    own.decide(reproduced["issue_id"],"rejected-after",{"action":"reject","expected_revision":1,"reason":"Historical disposition"})
    later=own.recurrences()["groups"][0]
    assert later["after_resolution_reproduced"]==1 and later["after_resolution_open_reproduced"]==0
    assert later["issue_refs"][0]["status"]=="NEW"


def test_recurrences_mcp_cli_owner_http_scope_and_limits(tmp_path):
    from test_entry_identity_projection import _session_run
    from test_mcp_server import _text
    from fastapi.testclient import TestClient
    app,client,product,c,db,pid=_connected(tmp_path,git=False)
    report(FeedbackStore.project(c,"agent:alpha"),"a")
    report(FeedbackStore.project(c,"agent:beta"),"b")
    scope="project:"+pid
    owner=client.get("/api/feedback/recurrences",params={"scope":scope})
    assert owner.status_code==200,owner.text
    group=owner.json()["groups"][0]
    assert group["scope_key"]==scope and group["actor_count"]==2
    assert TestClient(app).get("/api/feedback/recurrences").status_code in (401,403)
    assert client.get("/api/feedback/recurrences",params={"scope":"project:unknown"}).status_code==404
    assert client.get("/api/feedback/recurrences",params={"scope":"all","offset":1001}).status_code==422
    for i in range(2):
        r=client.post("/api/feedback/observations",json={"scope":"studio","key":f"s{i}","payload":{"category":"ux","title":"Hidden choice","actual":"Button not displayed","version":"v1","component_id":"studio"}})
        assert r.status_code==201
    all_groups=client.get("/api/feedback/recurrences",params={"scope":"all"}).json()["groups"]
    assert {g["scope_key"] for g in all_groups}=={scope,"studio"} and len(all_groups)==2
    assert len({g["fingerprint"] for g in all_groups})==2
    async def mcp(session):
        names={tool.name for tool in (await session.list_tools()).tools}
        assert "feedback_recurrences" in names
        result=await session.call_tool("feedback_recurrences",{"limit":1})
        return json.loads(_text(result))
    actual=asyncio.run(_session_run(c,mcp))
    proc=subprocess.run([sys.executable,"-B","-m","buildbible.cli","feedback","recurrences",str(c),"--agent","claude","--limit","1"],capture_output=True,encoding="utf-8",timeout=30,env={**os.environ,"PYTHONPATH":str(Path(__file__).resolve().parents[1]/"src")})
    assert proc.returncode==0,proc.stderr
    assert json.loads(proc.stdout)==actual
    assert actual["groups"][0]["fingerprint"]==group["fingerprint"]


def test_actionable_recurrences_rank_ahead_of_large_historical_group(tmp_path):
    app,client,product,c,db,pid=_connected(tmp_path,git=False)
    owner=FeedbackStore.project(c,"owner",owner=True)
    for i in range(7):
        a=FeedbackStore.project(c,f"agent:historical-{i}")
        row=report(a,"old",title="Old closed",actual="Prior fixture")
        owner.decide(row["issue_id"],f"close-{i}",{"action":"reject" if i%2 else "external","expected_revision":1,"reason":"Historical disposition"})
    a=FeedbackStore.project(c,"agent:alpha")
    first=report(a,"open-1",title="Open issue",actual="Current fixture")
    second=report(a,"open-2",title="Open issue",actual="Current fixture")
    linked=report(a,"link-1",title="Linked work",actual="Existing ordinary task")
    deferred=report(a,"link-2",title="Linked work",actual="Existing ordinary task")
    target=owner.task_candidates()["tasks"][0]["id"]
    owner.link_task(linked["issue_id"],"link",{"expected_revision":1,"task_id":target,"target_project_id":pid,"reason":"Existing ordinary task"},owner)
    owner.decide(deferred["issue_id"],"defer",{"action":"defer","expected_revision":1,"reason":"Later"})
    rows=owner.recurrences()["groups"]
    assert [r["title"] for r in rows]==["Open issue","Linked work","Old closed"]
    assert rows[0]["open_issue_count"]==2
    assert rows[1]["open_issue_count"]==0 and rows[1]["linked_issue_count"]==1 and rows[1]["deferred_issue_count"]==1
    assert rows[2]["closed_issue_count"]==7 and rows[2]["open_issue_count"]==0
    assert all(r["issue_count"]==r["open_issue_count"]+r["linked_issue_count"]+r["closed_issue_count"]+r["deferred_issue_count"]+r["duplicate_issue_count"] for r in rows)
    # Global sorting respects the same ordering, no cross-scope combination.
    assert [r["title"] for r in client.get("/api/feedback/recurrences",params={"scope":"all"}).json()["groups"]]==[r["title"] for r in rows]


def test_legacy_recurrence_read_has_open_count_without_writing_schema(tmp_path):
    import sqlite3
    app,client,product,c,db,pid=_connected(tmp_path,git=False)
    a=FeedbackStore.project(c,"agent:alpha")
    report(a,"one");report(a,"two")
    with sqlite3.connect(a.path) as conn:
        for name in ("analysis_leases","task_intents","task_links","approvals","proposals"):
            conn.execute("DROP TABLE "+name)
        conn.execute("UPDATE metadata SET value='1' WHERE name='schema'")
    old=a.path.read_bytes()
    row=a.recurrences()["groups"][0]
    assert row["open_issue_count"]==2 and row["linked_issue_count"]==0
    assert a.path.read_bytes()==old
