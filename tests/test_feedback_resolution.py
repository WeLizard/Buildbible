'''Feedback C: resolution is an owner record of current ordinary acceptance, never implicit.'''
import pytest
from buildbible.onboarding.feedback import FeedbackStore, Conflict
from buildbible.onboarding.changes import read_events
from test_manual_work import _connected, _manual, _snapshot
from test_feedback_proposals import setup
from conftest import owner_client


def test_connected_explicit_verify_resolve_return_reopen(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];scope="project:"+pid
    task=owner.task_candidates()["tasks"][0]["id"]
    link=owner.link_task(issue,"link",{"expected_revision":1,"task_id":task,"reason":"Existing audit","target_project_id":pid},owner)
    base="/api/feedback/issues/"+issue
    def open_issue():
        return client.get(base,params={"scope":scope}).json()
    def post(path,key,payload):
        return client.post(base+path,json={"scope":scope,"key":key,"payload":payload})
    row=open_issue();assert not row["task_link"]["proof"]["accepted"]
    assert row["status"]=="LINKED"
    assert _manual(client,pid,"take",task=task).status_code==201
    assert _manual(client,pid,"evidence",task=task,text="Manual before/after fixture evidence").status_code==201
    result=_manual(client,pid,"result",task=task,text="Manual result, not executed tests")
    assert result.status_code==201,result.text
    # Owner must accept the ordinary task separately.
    row=open_issue();assert not row["task_link"]["proof"]["accepted"]
    decision=client.post(f"/api/connected/{pid}/events",json={"kind":"accept","target":task,"text":"Owner accepted manual fixture","ref":result.json()["id"]})
    assert decision.status_code==200,decision.text
    row=open_issue();proof=row["task_link"]["proof"]
    assert proof["accepted"] and proof["result_id"]==result.json()["id"] and proof["verdict"]!="checks_passed"
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"synthetic-v2","before":"Observed control disappearance","after":"Control remains visible in manual review","reason":"Reviewed current accepted result","evidence_ids":proof["evidence_ids"],"evidence_refs":[]}
    with pytest.raises(ValueError):
        a.verify_resolution(issue,"fake",body,owner)
    before=read_events(c);files=_snapshot(product)
    verified=post("/verify","verify",body)
    assert verified.status_code==200,verified.text
    assert post("/verify","verify",body).json()==verified.json()
    row=open_issue();assert row["status"]=="VERIFIED" and row["verification"]["current"]
    resolution={"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":verified.json()["verification_id"],"reason":"Owner records solution","instruction":"Use the reviewed UI path."}
    assert read_events(c)==before and _snapshot(product)==files
    resolved=post("/resolve","resolve",resolution);assert resolved.status_code==200,resolved.text
    assert post("/resolve","resolve",resolution).json()==resolved.json()
    row=open_issue();assert row["status"]=="RESOLVED" and row["resolution"]["current"]
    assert row["verification"]["version"]=="synthetic-v2"
    assert read_events(c)==before and _snapshot(product)==files
    # Manual ordinary return makes old resolution historical, not deleted.
    returned=client.post(f"/api/connected/{pid}/events",json={"kind":"return","target":task,"text":"Owner reopened work","ref":result.json()["id"]})
    assert returned.status_code==200,returned.text
    row=open_issue();assert row["status"]=="RESOLVED" and not row["resolution"]["current"]
    reopened=post("/reopen","reopen",{"expected_revision":row["revision"],"reason":"Repeated regression after accepted result"})
    assert reopened.status_code==200,reopened.text
    row=open_issue();assert row["status"]=="REOPENED" and not row["resolution"]["current"] and not row["task_link"]["proof"]["accepted"]
    assert post("/verify","bad",{**body,"expected_revision":row["revision"]}).status_code==409
    repeat=a.report("regression",{"category":"integration","title":"Git subprocess blocked","actual":"Noninteractive check waited on inherited stdin"})
    assert repeat["issue_id"]!=issue
    assert issue in a.get(repeat["issue_id"])["similar_issue_ids"]


def test_native_exact_revision_acceptance_and_invalidation(tmp_path):
    from buildbible.server.app import create_app
    from buildbible.storage.tasks_store import TasksStore
    db=tmp_path/"state"/"bb.db";root=tmp_path/"native";pid="native-c"
    client=owner_client(create_app(db))
    assert client.post("/api/projects",json={"id":pid,"name":"Native fixture","root_path":str(root),"kind":"code","kits":["code_app"]}).status_code==201
    task=client.post(f"/api/projects/{pid}/tasks",json={"title":"Verify ordinary task"}).json()["id"]
    scope="project:"+pid
    first=client.post("/api/feedback/observations",json={"scope":scope,"key":"report","payload":{"category":"ux","title":"Native owner review","actual":"Synthetic fixture"}}).json()
    base="/api/feedback/issues/"+first["issue_id"]
    def open_issue():
        return client.get(base,params={"scope":scope}).json()
    def post(path,key,payload):
        return client.post(base+path,json={"scope":scope,"key":key,"payload":payload})
    assert post("/link","link",{"expected_revision":1,"task_id":task,"reason":"Existing","target_project_id":pid}).status_code==200
    assert not open_issue()["task_link"]["proof"]["accepted"]
    accepted=client.put(f"/api/projects/{pid}/tasks/{task}/status",json={"status":"done"})
    assert accepted.status_code==200 and accepted.json()["status"]=="done",accepted.text
    row=open_issue();proof=row["task_link"]["proof"]
    assert proof["accepted"] and proof["kind"]=="native" and proof["verdict"]=="owner_accepted"
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"native-fixture","before":"Synthetic before","after":"Manual owner after","reason":"Manual review of native accepted revision","evidence_ids":[],"evidence_refs":[]}
    v=post("/verify","verify",body);assert v.status_code==200,v.text
    row=open_issue();assert row["verification"]["current"]
    # Modify ordinary accepted revision, then old verification may not resolve.
    store=TasksStore(root);t=next(t for t in store.load_tasks(pid) if t.id==task)
    t.notes.append({"text":"Ordinary task changed"});store.save_task_json(t)
    row=open_issue();assert not row["verification"]["current"]
    resolve={"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":v.json()["verification_id"],"reason":"Old proof must fail","instruction":"Instruction"}
    assert post("/resolve","stale",resolve).status_code==409
    new_proof=row["task_link"]["proof"]
    v2=post("/verify","verify-new",{**body,"expected_revision":row["revision"],"proof_token":new_proof["token"]})
    assert v2.status_code==200,v2.text
    row=open_issue()
    result=post("/resolve","resolve-new",{**resolve,"expected_revision":row["revision"],"proof_token":new_proof["token"],"verification_id":v2.json()["verification_id"]})
    assert result.status_code==200,result.text
    assert open_issue()["resolution"]["current"]


def test_resource_proof_uses_current_authorized_content_hash(tmp_path):
    import os
    from test_shared_workspace import _make_game_project
    from buildbible.onboarding import workspace
    _,_,product,_,_,companion=_make_game_project(tmp_path)
    owner=FeedbackStore.project(companion,"owner",owner=True)
    ref=workspace.workspace_search(companion,"hero_avatar")["items"][0]["id"]
    foreign=workspace.workspace_search(companion,"PlayerMove")["items"][0]["id"]
    seed=owner._proof_refs(owner,[ref])
    assert len(seed[0]["sha256"])==64
    with pytest.raises(ValueError):
        owner._proof_refs(owner,[foreign])
    path=product/"export"/"hero_avatar.glb"
    original=path.read_bytes()
    # Same size and same coarse workspace revision (mtime seconds), different bytes.
    st=path.stat()
    path.write_bytes(original.replace(b"Idle",b"Walk"))
    os.utime(path,ns=(st.st_atime_ns,(st.st_mtime_ns//1_000_000_000)*1_000_000_000+((st.st_mtime_ns+100_000_000)%1_000_000_000)))
    next_proof=owner._proof_refs(owner,[ref])
    assert next_proof[0]["sha256"]!=seed[0]["sha256"]


def test_connected_cooperative_return_waits_for_feedback_verification(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];task=owner.task_candidates()["tasks"][0]["id"]
    owner.link_task(issue,"link",{"expected_revision":1,"task_id":task,"reason":"Existing","target_project_id":pid},owner)
    for action in ("take","evidence"):
        assert _manual(client,pid,action,task=task).status_code==201
    result=_manual(client,pid,"result",task=task).json()
    assert client.post(f"/api/connected/{pid}/events",json={"kind":"accept","target":task,"ref":result["id"],"text":"Owner accepted"}).status_code==200
    row=owner.get(issue);proof=row["task_link"]["proof"]
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v2","before":"Before","after":"After","reason":"Review","evidence_ids":proof["evidence_ids"],"evidence_refs":[]}
    entered=Event();done=Event();future=None
    def return_task():
        entered.set()
        try:
            return client.post(f"/api/connected/{pid}/events",json={"kind":"return","target":task,"ref":result["id"],"text":"Concurrent return"})
        finally:done.set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        def while_holding(target,refs):
            nonlocal future
            future=pool.submit(return_task)
            assert entered.wait(2)
            assert not done.wait(.2), "Ordinary writer bypassed verification journal lock"
            return []
        monkeypatch.setattr(owner,"_proof_refs",while_holding)
        verified=owner.verify_resolution(issue,"verify",body,owner)
        assert future.result(timeout=10).status_code==200
    row=owner.get(issue)
    assert row["status"]=="VERIFIED" and not row["verification"]["current"]
    with pytest.raises(Conflict):
        owner.resolve(issue,"stale",{"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":verified["verification_id"],"reason":"Must fail","instruction":"No stale resolution"},owner)


def test_native_task_revision_writer_waits_for_feedback_resolution(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from buildbible.server.app import create_app
    from buildbible.storage.tasks_store import TasksStore
    db=tmp_path/"state"/"bb.db";root=tmp_path/"native";pid="native-c-lock"
    client=owner_client(create_app(db))
    assert client.post("/api/projects",json={"id":pid,"name":"Native fixture","root_path":str(root),"kind":"code","kits":["code_app"]}).status_code==201
    task=client.post(f"/api/projects/{pid}/tasks",json={"title":"Verify ordinary task"}).json()["id"]
    owner=FeedbackStore.project(root,"owner",owner=True)
    first=owner.report("report",{"category":"bug","title":"Native feedback","actual":"Synthetic fixture"});issue=first["issue_id"]
    owner.link_task(issue,"link",{"expected_revision":1,"task_id":task,"reason":"Existing","target_project_id":pid},owner)
    assert client.put(f"/api/projects/{pid}/tasks/{task}/status",json={"status":"done"}).json()["status"]=="done"
    row=owner.get(issue);proof=row["task_link"]["proof"]
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v2","before":"Before","after":"After","reason":"Review","evidence_ids":[],"evidence_refs":[]}
    verified=owner.verify_resolution(issue,"verify",body,owner)
    row=owner.get(issue)
    resolve={"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":verified["verification_id"],"reason":"Solution","instruction":"Manual note"}
    entered=Event();done=Event();future=None
    def change():
        store=TasksStore(root);t=next(t for t in store.load_tasks(pid) if t.id==task)
        t.notes.append({"text":"Concurrent ordinary change"})
        entered.set()
        try:store.save_task_json(t)
        finally:done.set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        def while_holding(target,refs):
            nonlocal future
            future=pool.submit(change)
            assert entered.wait(2)
            assert not done.wait(.2), "Ordinary writer bypassed verification task JSON lock"
            return []
        monkeypatch.setattr(owner,"_proof_refs",while_holding)
        assert owner.resolve(issue,"resolve",resolve,owner)["resolution_id"]
        future.result(timeout=10)
    row=owner.get(issue)
    assert row["status"]=="RESOLVED" and not row["resolution"]["current"]
