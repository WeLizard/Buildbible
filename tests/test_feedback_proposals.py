"""Feedback B: owner-approved proposal revisions and exactly-once ordinary queue linkage."""
import pytest
from buildbible.onboarding.feedback import FeedbackStore, Conflict
from buildbible.onboarding.changes import read_events
from test_manual_work import _connected, _snapshot


def setup(tmp_path):
    app,client,product,companion,db,pid=_connected(tmp_path,git=False)
    owner=FeedbackStore.project(companion,"owner",owner=True)
    agent=FeedbackStore.project(companion,"agent:alpha")
    first=agent.report("report",{"category":"integration","title":"Git subprocess blocked","actual":"Noninteractive check waited on inherited stdin"})
    return owner,agent,first,product,companion,pid,client


def proposal(first, revision, **extra):
    return {"expected_revision":revision,"source_observation_ids":[first["observation_id"]],
            "confirmed_facts":"Reproduced wait for input","hypotheses":"No other cause established",
            "reproduction":"reproduced","proposed_change":"Use explicit noninteractive input",
            "write_scope":"One implementation and its regression test",
            "acceptance_criteria":"Check completes via normal caller; no inherited stdin",**extra}


def test_revisioned_proposal_and_owner_only_exact_approval(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];before=read_events(c)
    p=a.propose(issue,"proposal-1",proposal(first,1))
    assert a.propose(issue,"proposal-1",proposal(first,1))==p
    assert a.get(issue)["status"]=="PROPOSED"
    with pytest.raises(Conflict):
        a.propose(issue,"stale",proposal(first,1))
    decision={"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Reviewed"}
    with pytest.raises(ValueError):
        a.decide(issue,"approve",decision)
    approved=owner.decide(issue,"approve",decision)
    assert owner.decide(issue,"approve",decision)==approved
    assert owner.get(issue)["approval"]["proposal_id"]==p["proposal_id"]
    newer=a.propose(issue,"proposal-2",proposal(first,3,proposed_change="New exact revision"))
    row=owner.get(issue)
    assert row["status"]=="PROPOSED"
    assert row["latest_proposal"]["id"]==newer["proposal_id"]
    assert row["approval"]["current"] is False
    with pytest.raises(Conflict):
        owner.decide(issue,"old",{"action":"approve","expected_revision":4,"proposal_id":p["proposal_id"],"reason":"Old revision"})
    assert read_events(c)==before


def test_link_existing_task_never_creates_or_crosses_scope(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];before=read_events(c);files=_snapshot(product)
    candidates=owner.task_candidates()
    task=candidates["tasks"][0]["id"]
    body={"expected_revision":1,"task_id":task,"reason":"Already investigated","target_project_id":pid}
    with pytest.raises(ValueError):
        a.link_task(issue,"bad",body,owner)
    result=owner.link_task(issue,"link",body,owner)
    assert owner.link_task(issue,"link",body,owner)==result
    row=owner.get(issue)
    assert row["status"]=="LINKED" and row["task_link"]["task_id"]==task
    assert read_events(c)==before and _snapshot(product)==files


def approve(owner,a,first):
    issue=first["issue_id"]
    p=a.propose(issue,"analysis",proposal(first,1))
    owner.decide(issue,"approved",{"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Confirmed scope"})
    return {"expected_revision":3,"proposal_id":p["proposal_id"],"target_project_id":owner.scope,"reason":"Add ordinary task"}


def test_create_reservation_recovers_after_journal_before_link(tmp_path,monkeypatch):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];files=_snapshot(product)
    body=approve(owner,a,first)
    original=owner._finalize_creation
    def crash(*args,**kwargs):
        raise OSError("crash after durable queue event")
    monkeypatch.setattr(owner,"_finalize_creation",crash)
    with pytest.raises(OSError):
        owner.create_task(issue,"create-once",body,owner)
    events=[e for e in read_events(c) if e["kind"]=="create"]
    assert len(events)==1
    pending=owner.get(issue)["pending_creation"]
    assert pending["key"]=="create-once" and pending["task_id"]==events[0]["target"]
    assert a.get(issue)["pending_creation"]=={"status":"reserved"}
    with pytest.raises(Conflict):
        owner.decide(issue,"reject",{"action":"reject","expected_revision":3,"reason":"Cannot invalidate in-flight task"})
    restarted=FeedbackStore.project(c,"owner",owner=True)
    result=restarted.create_task(issue,"create-once",body,restarted)
    assert result["task_id"]==events[0]["target"]
    assert restarted.create_task(issue,"create-once",body,restarted)==result
    with pytest.raises(Conflict):
        restarted.create_task(issue,"second-click",body,restarted)
    assert len([e for e in read_events(c) if e["kind"]=="create"])==1
    row=restarted.get(issue)
    assert row["status"]=="LINKED" and row["task_link"]["task_id"]==result["task_id"]
    assert row["pending_creation"] is None
    ids=[t["id"] for t in restarted.task_candidates()["tasks"]]
    assert ids[-1]==result["task_id"]
    assert _snapshot(product)==files


def test_new_clarification_invalidates_proposal_approval(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    body=approve(owner,a,first)
    a.clarify(first["observation_id"],"new-fact","Now reproducible differently")
    row=owner.get(first["issue_id"])
    assert row["approval"]["current"] is False
    with pytest.raises(Conflict):
        owner.create_task(first["issue_id"],"create",body,owner)
    assert not [e for e in read_events(c) if e["kind"]=="create"]



def test_analysis_batch_leases_are_exclusive_and_resumable(tmp_path,monkeypatch):
    from datetime import datetime, timezone, timedelta
    from buildbible.onboarding import feedback
    owner,a,first,product,c,pid,client=setup(tmp_path)
    b=FeedbackStore.project(c,"agent:beta")
    second=b.report("second",{"category":"bug","title":"Other","actual":"Other"})
    now=datetime(2026,1,1,tzinfo=timezone.utc)
    monkeypatch.setattr(feedback,"_analysis_now",lambda:now)
    allocated=a.take_batch("batch-a",limit=1,lease_seconds=10)
    retry=a.take_batch("batch-a",limit=1,lease_seconds=10)
    assert allocated==retry and len(allocated["issues"])==1
    other=b.take_batch("batch-b",limit=20,lease_seconds=10)
    assert {i["issue_id"] for i in allocated["issues"]}.isdisjoint({i["issue_id"] for i in other["issues"]})
    claimed=allocated["issues"][0]
    source=a.get(claimed["issue_id"])["observations"][0]["id"]
    body=proposal({"observation_id":source},claimed["revision"])
    with pytest.raises(Conflict):
        b.propose(claimed["issue_id"],"wrong",body)
    assert a.batch_status()["token"]==allocated["token"]
    # A expired window cannot write even with the right old token.
    now += timedelta(seconds=11)
    newer=b.take_batch("newer",limit=20,lease_seconds=30)
    assert claimed["issue_id"] in [i["issue_id"] for i in newer["issues"]]
    with pytest.raises(Conflict):
        a.propose(claimed["issue_id"],"old",dict(body,batch_token=allocated["token"]))
    accepted=b.propose(claimed["issue_id"],"new",dict(body,batch_token=newer["token"]))
    assert b.get(claimed["issue_id"])["latest_proposal"]["id"]==accepted["proposal_id"]
    released=b.release_batch("release",newer["token"])
    assert b.release_batch("release",newer["token"])==released
    assert a.batch_status()["issues"]==[]


def test_concurrent_create_same_receipt_exactly_one_task(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    owner,a,first,product,c,pid,client=setup(tmp_path)
    body=approve(owner,a,first);issue=first["issue_id"]
    def create(_):
        st=FeedbackStore.project(c,"owner",owner=True)
        return st.create_task(issue,"one-key",body,st)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(create,range(2)))
    assert rows[0]==rows[1]
    assert len([e for e in read_events(c) if e["kind"]=="create"])==1



def test_mcp_proposal_owner_http_approval_and_single_create(tmp_path):
    import asyncio,json
    from test_entry_identity_projection import _session_run
    from test_mcp_server import _text
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];scope="project:"+pid
    async def steps(session):
        names={tool.name for tool in (await session.list_tools()).tools}
        assert {"feedback_propose","feedback_take_batch","feedback_batch_status","feedback_release_batch"}<=names
        assert not {"feedback_approve","feedback_create_task"} & names
        guide=_text(await session.call_tool("tool_help",{"tool":"feedback_report"}))
        assert "feedback_report(key, payload)" in guide and "never changes work or priority" in guide
        assert "feedback_propose" in _text(await session.call_tool("tool_help",{"tool":"feedback"}))
        batch=json.loads(_text(await session.call_tool("feedback_take_batch",{"key":"walk","limit":1})))
        selected=batch["issues"][0]
        result=await session.call_tool("feedback_propose",{"issue_id":selected["issue_id"],"key":"suggest",
            "payload":proposal(first,selected["revision"],batch_token=batch["token"])})
        assert not getattr(result,"isError",getattr(result,"is_error",None)),_text(result)
        return json.loads(_text(result))
    p=asyncio.run(_session_run(c,steps))
    base=f"/api/feedback/issues/{issue}"
    approve_body={"scope":scope,"key":"owner-approval","payload":{"action":"approve","expected_revision":2,
        "proposal_id":p["proposal_id"],"reason":"Reviewed"}}
    approved=client.post(base+"/decisions",json=approve_body)
    assert approved.status_code==200,approved.text
    candidates=client.get("/api/feedback/tasks",params={"scope":scope}).json()
    assert candidates["tasks"]
    data={"scope":scope,"key":"create","payload":{"expected_revision":3,"proposal_id":p["proposal_id"],
             "target_project_id":pid,"reason":"Add after current queue"}}
    result=client.post(base+"/create-task",json=data)
    assert result.status_code==200,result.text
    assert client.post(base+"/create-task",json=data).json()==result.json()
    assert len([e for e in read_events(c) if e["kind"]=="create"])==1
    row=client.get(base,params={"scope":scope}).json()
    assert row["task_link"]["task_id"]==result.json()["task_id"]


def test_v1_store_remains_readable_and_migrates_additively(tmp_path):
    import sqlite3
    owner,a,first,product,c,pid,client=setup(tmp_path)
    with sqlite3.connect(owner.path) as conn:
        for table in ("analysis_leases","task_intents","task_links","approvals","proposals"):
            conn.execute("DROP TABLE "+table)
        conn.execute("UPDATE metadata SET value='1' WHERE name='schema'")
    assert owner.get(first["issue_id"])["observations"][0]["id"]==first["observation_id"]
    a.propose(first["issue_id"],"migration",proposal(first,1))
    row=owner.get(first["issue_id"])
    assert row["latest_proposal"] and row["observations"][0]["id"]==first["observation_id"]



def test_audit_pilot_keeps_active_checkpoint_and_queue_on_repeated_link(tmp_path):
    from buildbible.onboarding import changes, work
    from buildbible.onboarding.claims import save_checkpoint
    owner,a,first,product,c,pid,client=setup(tmp_path)
    task=owner.task_candidates()["tasks"][0]["id"]
    claim=work.take(c,"alpha",task)
    save_checkpoint(c,"agent:alpha",task,claim["id"],"Run independent UI checks","Synthetic audit checkpoint","pilot-checkpoint")
    state=work.read_task_status(c,task)
    queue=changes.canonical_queue(c)
    journal=read_events(c);files=_snapshot(product)
    for code,title in [("COLD01","Read-only cue ambiguity"),("COLD19","Open draft disappears on same-project reopen")]:
        msg=a.report(code,{"category":"ux","title":title,"actual":"Synthetic record of night audit finding; candidate changed, owner acceptance not recorded","task_id":task})
        p=a.propose(msg["issue_id"],code+"-analysis",proposal(msg,1,confirmed_facts="Audit reproduction in isolated candidate",proposed_change="Review existing candidate fix without changing queue"))
        body={"expected_revision":2,"task_id":task,"reason":"Existing audit task covers this; no acceptance implied","target_project_id":pid}
        # Lost result: retry the exact owner decision against a newly opened store.
        link=owner.link_task(msg["issue_id"],code+"-link",body,owner)
        restarted=FeedbackStore.project(c,"owner",owner=True)
        assert restarted.link_task(msg["issue_id"],code+"-link",body,restarted)==link
        row=restarted.get(msg["issue_id"])
        assert row["status"]=="LINKED" and row["task_link"]["task_id"]==task
        assert row["approval"] is None
    assert changes.canonical_queue(c)==queue and read_events(c)==journal
    assert work.read_task_status(c,task)==state and _snapshot(product)==files


def test_owner_http_native_creation_recovers_after_task_write(tmp_path,monkeypatch):
    from buildbible.server.app import create_app
    from conftest import owner_client
    from buildbible.storage.tasks_store import TasksStore
    db=tmp_path/"state"/"bb.db";root=tmp_path/"native";pid="native-feedback"
    app=create_app(db);client=owner_client(app)
    assert client.post("/api/projects",json={"id":pid,"name":"Native fixture","root_path":str(root),"kind":"code","kits":["code_app"]}).status_code==201
    baseline=client.post(f"/api/projects/{pid}/tasks",json={"title":"First ordinary task","acceptance_criteria":"Keep me"}).json()
    baseline_ids=[t.id for t in TasksStore(root).load_tasks(pid)]
    scope="studio"
    first=client.post("/api/feedback/observations",json={"scope":scope,"key":"report","payload":{"category":"ux","title":"Native owner review","actual":"Synthetic reproduction"}}).json()
    base="/api/feedback/issues/"+first["issue_id"]
    def post(path,key,payload):
        return client.post(base+path,json={"scope":scope,"key":key,"payload":payload})
    p=post("/analyses","proposal",proposal(first,1)).json()
    assert post("/decisions","approve",{"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Reviewed"}).status_code==200
    assert next(s for s in client.get("/api/feedback/scopes").json()["scopes"] if s["key"]=="project:"+pid)["supports_create"]
    body={"expected_revision":3,"proposal_id":p["proposal_id"],"target_project_id":pid,"reason":"Append once"}
    original=FeedbackStore._finalize_creation
    monkeypatch.setattr(FeedbackStore,"_finalize_creation",lambda *a,**k: (_ for _ in ()).throw(OSError("response lost after task write")))
    failed=post("/create-task","create",body)
    assert failed.status_code==503,failed.text
    pending=client.get(base,params={"scope":scope}).json()["pending_creation"]
    assert pending["key"]=="create" and pending["payload"]==body
    task_id=pending["task_id"]
    tasks=TasksStore(root).load_tasks(pid)
    assert [t.id for t in tasks]==baseline_ids+[task_id]
    assert tasks[-1].acceptance_criteria=="Check completes via normal caller; no inherited stdin"
    assert p["proposal_id"] in tasks[-1].intent
    assert tasks[-1].status.value=="backlog" and not tasks[-1].assigned_actor_id
    before=(root/"TASKS.md").read_bytes()
    path=root/".buildbible"/"tasks"/(task_id+".json")
    original_task=path.read_bytes()
    assert before.count(("<!-- id:"+task_id+" -->").encode())==1
    monkeypatch.setattr(FeedbackStore,"_finalize_creation",original)
    client=owner_client(create_app(db))
    retry=post("/create-task","create",body);assert retry.status_code==200,retry.text
    assert retry.json()["task_id"]==task_id and post("/create-task","create",body).json()==retry.json()
    assert post("/create-task","new-key",body).status_code==409
    row=client.get(base,params={"scope":scope}).json()
    assert row["status"]=="LINKED" and row["task_link"]["status"]=="backlog"
    assert row["pending_creation"] is None
    assert (root/"TASKS.md").read_bytes()==before and path.read_bytes()==original_task


def test_closed_owner_decision_needs_explicit_reopen_before_new_proposal(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    for action in ("defer","reject","external"):
        row=owner.get(first["issue_id"])
        owner.decide(row["id"],action,{"action":action,"expected_revision":row["revision"],"reason":"Owner decision"})
        closed=owner.get(row["id"])
        with pytest.raises(Conflict):
            a.propose(row["id"],"override-"+action,proposal(first,closed["revision"]))
        assert owner.get(row["id"])["status"]==closed["status"]
        owner.decide(row["id"],"reopen-"+action,{"action":"reopen","expected_revision":closed["revision"],"reason":"New evidence requested"})
    row=owner.get(first["issue_id"])
    assert a.propose(row["id"],"allowed",proposal(first,row["revision"]))["proposal_id"]
    assert owner.get(row["id"])["status"]=="PROPOSED"


def test_reopened_linked_feedback_is_not_an_analysis_batch_candidate(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    # Construct through real owner task and resolution routes; no manual DB mutation.
    from test_manual_work import _manual
    issue=first["issue_id"];task=owner.task_candidates()["tasks"][0]["id"]
    owner.link_task(issue,"link",{"expected_revision":1,"task_id":task,"reason":"Existing","target_project_id":pid},owner)
    for action in ("take","evidence"):
        assert _manual(client,pid,action,task=task).status_code==201
    result=_manual(client,pid,"result",task=task).json()
    assert client.post(f"/api/connected/{pid}/events",json={"kind":"accept","target":task,"ref":result["id"],"text":"Owner accepted"}).status_code==200
    row=owner.get(issue);proof=row["task_link"]["proof"]
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v2","before":"Before","after":"After","reason":"Review","evidence_ids":proof["evidence_ids"],"evidence_refs":[]}
    v=owner.verify_resolution(issue,"verify",body,owner)
    owner.reopen_linked(issue,"again",{"expected_revision":v["revision"],"reason":"Needs a new accepted ordinary revision"})
    assert owner.get(issue)["status"]=="REOPENED"
    assert a.take_batch("empty")["issues"]==[]
    new=a.report("unlinked",{"category":"bug","title":"New card","actual":"Another fixture"})
    assert a.take_batch("new")["issues"][0]["issue_id"]==new["issue_id"]
