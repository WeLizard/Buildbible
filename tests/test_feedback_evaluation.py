'''Optional approved evaluation plan: same scenario, explicit exposure before/after, no auto success.'''
import pytest
from buildbible.onboarding.feedback import FeedbackStore,Conflict
from buildbible.onboarding.changes import read_events
from test_feedback_proposals import setup,proposal
from test_manual_work import _manual,_snapshot


def plan(first,**extra):
    return {"case_id":"fixture-hidden-control","conditions_id":"fixture-layout-v1","conditions":"Same fixture viewport and input, same check procedure",
            "baseline_observation_id":first["observation_id"],"baseline_ref":"baseline-fixture-run-001",
            "baseline_exposure":"exercised","baseline_signal":"present","measure":"Whether UI control disappears after reopening",
            "success_target":"absent","guard_success_criterion":"Ordinary next action remains accessible and read-only protection remains intact",**extra}


def test_inconclusive_comparison_does_not_verify_or_resolve_then_fresh_evidence(tmp_path):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];task=owner.task_candidates()["tasks"][0]["id"]
    evaluation=plan(first)
    p=a.propose(issue,"plan",proposal(first,1,evaluation_plan=evaluation))
    assert a.propose(issue,"plan",proposal(first,1,evaluation_plan=evaluation))==p
    owner.decide(issue,"approve",{"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Owner reviewed exact plan"})
    owner.link_task(issue,"link",{"expected_revision":3,"task_id":task,"target_project_id":pid,"reason":"Existing fixture"},owner)
    for action,text in (("take","Work"),("evidence","First fixture did not exercise the relevant action"),
                        ("evidence","Second fixture: no complaint but ordinary next action inaccessible"),
                        ("evidence","Third independent fixture exercised the relevant action and next action remained accessible")):
        result=_manual(client,pid,action,task=task,text=text)
        assert result.status_code==201,result.text
    result=_manual(client,pid,"result",task=task).json()
    assert client.post(f"/api/connected/{pid}/events",json={"kind":"accept","target":task,"ref":result["id"],"text":"Owner accepted manual fixture work"}).status_code==200
    row=owner.get(issue);proof=row["task_link"]["proof"]
    assert row["evaluation_plan"]==evaluation and row["evaluation_proposal_id"]==p["proposal_id"]
    assert len(proof["evidence_ids"])==3 and proof["verdict"]!="checks_passed"
    before=read_events(c);files=_snapshot(product)
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v2",
          "before":"Before","after":"First run did not exercise action","reason":"Review attached evidence",
          "evidence_ids":proof["evidence_ids"],"evidence_refs":[]}
    with pytest.raises(ValueError):
        owner.verify_resolution(issue,"missing",body,owner)
    comp={"proposal_id":p["proposal_id"],"case_id":evaluation["case_id"],"conditions_id":evaluation["conditions_id"],
          "baseline_ref":evaluation["baseline_ref"],"after_ref":proof["evidence_ids"][0],
          "conditions_match":"same","after_exposure":"not_exercised","after_signal":"absent","note":"No opportunity to see the obstacle",
          "after_guard":"unknown","guard_ref":"","guard_note":"Normal action not exercised"}
    with pytest.raises(Conflict):
        owner.verify_resolution(issue,"bad-case",{**body,"comparison":{**comp,"case_id":"other-case"}},owner)
    with pytest.raises(Conflict):
        owner.verify_resolution(issue,"bad-proof",{**body,"comparison":{**comp,"after_ref":"not-in-accepted-ordinary-evidence"}},owner)
    first_attempt=owner.verify_resolution(issue,"inconclusive",{**body,"comparison":comp},owner)
    assert first_attempt["verified"] is False and first_attempt["comparison_outcome"]=="inconclusive"
    assert owner.verify_resolution(issue,"inconclusive",{**body,"comparison":comp},owner)==first_attempt
    row=owner.get(issue)
    assert row["status"]=="LINKED" and row["verification"] is None
    assert row["comparison_attempt"]["outcome"]=="inconclusive" and not row["comparison_attempt"]["meets_declared_target"]
    assert row["evaluation_used_after_refs"]==[proof["evidence_ids"][0]]
    with pytest.raises(Conflict):
        owner.resolve(issue,"premature",{"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":first_attempt["comparison_id"],"reason":"No","instruction":"No"},owner)
    # A new text assertion against the same after reference is not a new experiment.
    good={**comp,"after_exposure":"exercised","after_signal":"absent","note":"New run exercised fixture",
          "after_guard":"passed","guard_ref":proof["evidence_ids"][0],"guard_note":"Ordinary next action works"}
    with pytest.raises(Conflict):
        owner.verify_resolution(issue,"reuse",{**body,"expected_revision":row["revision"],"comparison":good},owner)
    regression={**good,"after_ref":proof["evidence_ids"][1],"after_guard":"failed","guard_ref":proof["evidence_ids"][1],
                "guard_note":"COLD01-like: no complaint but ordinary next action inaccessible"}
    failed=owner.verify_resolution(issue,"guard-failure",{**body,"expected_revision":row["revision"],"comparison":regression},owner)
    assert failed["verified"] is False and failed["comparison_outcome"]=="reported_regression"
    row=owner.get(issue);assert row["status"]=="LINKED" and row["verification"] is None
    assert row["comparison_attempt"]["comparison"]["after_guard"]=="failed"
    reused_guard={**good,"after_ref":proof["evidence_ids"][2],"guard_ref":proof["evidence_ids"][1],
                  "guard_note":"Attempt to reinterpret formerly failed guard as passed"}
    with pytest.raises(Conflict,match="already been compared"):
        owner.verify_resolution(issue,"reused-guard",{**body,"expected_revision":row["revision"],"comparison":reused_guard},owner)
    fresh={**good,"after_ref":proof["evidence_ids"][2],"guard_ref":proof["evidence_ids"][2]}
    verified=owner.verify_resolution(issue,"third",{**body,"expected_revision":row["revision"],"after":"Third exercised fixture; obstacle absent and ordinary next action accessible","comparison":fresh},owner)
    assert verified["verified"] is True and verified["comparison_outcome"]=="reported_absent"
    row=owner.get(issue)
    assert row["status"]=="VERIFIED" and row["verification"]["current"]
    assert row["comparison_attempt"]["meets_declared_target"] is True
    assert row["comparison_attempt"]["outcome"]=="reported_absent"
    assert read_events(c)==before and _snapshot(product)==files
    resolved=owner.resolve(issue,"resolve",{"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":verified["verification_id"],"reason":"Manual owner decision after declared comparison","instruction":"Follow reviewed fixture path"},owner)
    assert owner.get(issue)["status"]=="RESOLVED"
    assert read_events(c)==before and _snapshot(product)==files


@pytest.mark.parametrize("extra",[
    {"baseline_observation_id":"fo-00000000000000000000000000000000"},
    {"conditions_id":""},{"baseline_ref":"x\ny"},{"success_target":"automatic_pass"},
    {"baseline_exposure":"definitely"},{"baseline_signal":"reduced"},{"guard_success_criterion":""}
])
def test_evaluation_plan_requires_pinned_sources_and_bounded_values(tmp_path,extra):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    with pytest.raises(ValueError):
        a.propose(first["issue_id"],"bad",proposal(first,1,evaluation_plan=plan(first,**extra)))
    assert owner.get(first["issue_id"])["status"]=="NEW"


@pytest.mark.parametrize("baseline_exposure,baseline_signal,conditions_match,after_exposure,after_signal,target,outcome,meets",[
    ("not_exercised","present","same","exercised","absent","absent","inconclusive",False),
    ("unknown","unknown","same","exercised","absent","absent","inconclusive",False),
    ("exercised","absent","same","exercised","absent","absent","inconclusive",False),
    ("exercised","present","changed","exercised","absent","absent","inconclusive",False),
    ("exercised","present","same","unknown","absent","absent","inconclusive",False),
    ("exercised","present","same","exercised","unknown","absent","inconclusive",False),
    ("exercised","present","same","exercised","present","absent","still_present",False),
    ("exercised","present","same","exercised","reduced","absent","reported_reduced",False),
    ("exercised","present","same","exercised","reduced","reduced_or_absent","reported_reduced",True),
    ("exercised","present","same","exercised","absent","absent","reported_absent",True),
])
def test_comparison_outcome_never_counts_unexercised_as_success(baseline_exposure,baseline_signal,conditions_match,after_exposure,after_signal,target,outcome,meets):
    from buildbible.onboarding.feedback import comparison_outcome
    result=comparison_outcome({"baseline_exposure":baseline_exposure,"baseline_signal":baseline_signal,"success_target":target},
                               {"conditions_match":conditions_match,"after_exposure":after_exposure,"after_signal":after_signal,"after_guard":"passed"})
    assert result=={"outcome":outcome,"meets_declared_target":meets}


def test_native_plan_uses_actual_completed_stage_evidence_through_owner_routes(tmp_path):
    from buildbible.server.app import create_app
    from conftest import owner_client
    from buildbible.storage.tasks_store import TasksStore
    db=tmp_path/"state"/"bb.db";root=tmp_path/"native";pid="native-evaluation"
    client=owner_client(create_app(db))
    assert client.post("/api/projects",json={"id":pid,"name":"Native fixture","root_path":str(root),"kind":"code","kits":["code_app"]}).status_code==201
    owner=FeedbackStore.project(root,"owner",owner=True)
    first=owner.report("r",{"category":"bug","title":"Native obstacle","actual":"Fixture issue"})
    issue=first["issue_id"];evaluation=plan(first)
    p=owner.propose(issue,"plan",proposal(first,1,evaluation_plan=evaluation))
    scope="project:"+pid;base="/api/feedback/issues/"+issue
    def post(path,key,payload):
        return client.post(base+path,json={"scope":scope,"key":key,"payload":payload})
    approved=post("/decisions","approve",{"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Owner reviewed"});assert approved.status_code==200
    created=post("/create-task","create",{"expected_revision":3,"proposal_id":p["proposal_id"],"target_project_id":pid,"reason":"Add ordinary task"})
    assert created.status_code==200,created.text
    task=created.json()["task_id"];taskbase=f"/api/projects/{pid}/tasks/{task}"
    stage=client.post(taskbase+"/stages",json={"name":"Independent same fixture","criteria":"Compare before/after exposure","weight":1})
    assert stage.status_code==201,stage.text
    stage_id=stage.json()["stages"][-1]["stage_id"]
    complete=client.put(taskbase+"/stages/"+stage_id,json={"is_completed":True,"evidence_summary":"Manual fixture exercised, control visible and normal action remains usable"})
    assert complete.status_code==200,complete.text
    accepted=client.put(taskbase+"/status",json={"status":"done"});assert accepted.status_code==200 and accepted.json()["status"]=="done"
    row=client.get(base,params={"scope":scope}).json()
    proof=row["task_link"]["proof"]
    assert proof["accepted"] and proof["kind"]=="native" and proof["evidence_ids"]==[stage_id]
    comp={"proposal_id":p["proposal_id"],"case_id":evaluation["case_id"],"conditions_id":evaluation["conditions_id"],
          "baseline_ref":evaluation["baseline_ref"],"after_ref":stage_id,"conditions_match":"same",
          "after_exposure":"exercised","after_signal":"absent","note":"Independent manual stage","after_guard":"passed",
          "guard_ref":stage_id,"guard_note":"Ordinary native stage action remains usable"}
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v2",
          "before":"Before","after":"Observed on independent manual stage","reason":"Review attached evidence",
          "evidence_ids":[stage_id],"evidence_refs":[],"comparison":comp}
    path=root/".buildbible"/"tasks"/(task+".json");before=path.read_bytes()
    verified=post("/verify","verify",body)
    assert verified.status_code==200 and verified.json()["verified"] is True,verified.text
    assert path.read_bytes()==before
    row=client.get(base,params={"scope":scope}).json()
    resolved=post("/resolve","resolve",{"expected_revision":row["revision"],"proof_token":proof["token"],"verification_id":verified.json()["verification_id"],"reason":"Separate owner decision","instruction":"Use fixture"})
    assert resolved.status_code==200,resolved.text
    assert path.read_bytes()==before
    t=next(t for t in TasksStore(root).load_tasks(pid) if t.id==task)
    assert "fixture-hidden-control" in t.intent and t.status.value=="done"


@pytest.mark.parametrize("exposure,signal",[("unknown","unknown"),("not_exercised","present"),("exercised","absent")])
def test_unestablished_baseline_can_draft_but_not_approve(tmp_path,exposure,signal):
    owner,a,first,product,c,pid,client=setup(tmp_path)
    issue=first["issue_id"];before=read_events(c)
    incomplete=a.propose(issue,"draft",proposal(first,1,evaluation_plan=plan(first,baseline_exposure=exposure,baseline_signal=signal)))
    assert owner.get(issue)["status"]=="PROPOSED"
    with pytest.raises(Conflict,match="baseline not established"):
        owner.decide(issue,"bad",{"action":"approve","expected_revision":2,"proposal_id":incomplete["proposal_id"],"reason":"Must wait"})
    assert owner.get(issue)["approval"] is None and read_events(c)==before
    established=a.propose(issue,"new",proposal(first,2,evaluation_plan=plan(first)))
    assert owner.decide(issue,"ok",{"action":"approve","expected_revision":3,"proposal_id":established["proposal_id"],"reason":"Reviewed baseline"})["revision"]==4
    assert owner.get(issue)["approval"]["current"]
    assert owner.get(issue,proposal_id=incomplete["proposal_id"])["selected_proposal"]["evaluation_plan"]["baseline_exposure"]==exposure
    assert read_events(c)==before


@pytest.mark.parametrize("guard,outcome",[("failed","reported_regression"),("unknown","inconclusive")])
def test_silent_regression_or_unknown_guard_never_meets_target(guard,outcome):
    from buildbible.onboarding.feedback import comparison_outcome
    result=comparison_outcome({"baseline_exposure":"exercised","baseline_signal":"present","success_target":"absent"},
        {"conditions_match":"same","after_exposure":"exercised","after_signal":"absent","after_guard":guard})
    assert result=={"outcome":outcome,"meets_declared_target":False}


def test_accepted_ordinary_failed_checks_block_opt_in_comparison(tmp_path):
    import sys
    from test_manual_work import _connected,approve_check,_run_check
    app,client,product,c,db,pid=_connected(tmp_path,git=True)
    owner=FeedbackStore.project(c,"owner",owner=True);a=FeedbackStore.project(c,"agent:alpha")
    first=a.report("r",{"category":"bug","title":"Fixture obstacle","actual":"Fixture"})
    issue=first["issue_id"];evaluation=plan(first);task=owner.task_candidates()["tasks"][0]["id"]
    p=a.propose(issue,"plan",proposal(first,1,evaluation_plan=evaluation))
    owner.decide(issue,"approve",{"action":"approve","expected_revision":2,"proposal_id":p["proposal_id"],"reason":"Owner reviewed"})
    owner.link_task(issue,"link",{"expected_revision":3,"task_id":task,"target_project_id":pid,"reason":"Existing fixture"},owner)
    failing=[sys.executable,"-B","-c","raise SystemExit(1)"]
    approve_check(c,argv=failing)
    _run_check(c,"tester",task,failing)
    assert _manual(client,pid,"evidence",task=task,text="Manual complaint absent and next action appears usable").status_code==201
    submitted=_manual(client,pid,"result",task=task).json()
    assert client.post(f"/api/connected/{pid}/events",json={"kind":"accept","target":task,"ref":submitted["id"],"text":"Manual owner decision"}).status_code==200
    row=owner.get(issue);proof=row["task_link"]["proof"]
    assert proof["accepted"] and proof["verdict"]=="checks_failed" and proof["evidence_ids"]
    ref=proof["evidence_ids"][-1]
    comp={"proposal_id":p["proposal_id"],"case_id":evaluation["case_id"],"conditions_id":evaluation["conditions_id"],
          "baseline_ref":evaluation["baseline_ref"],"after_ref":ref,"conditions_match":"same","after_exposure":"exercised",
          "after_signal":"absent","note":"Complaint absent","after_guard":"passed","guard_ref":ref,"guard_note":"Manual claim"}
    body={"expected_revision":row["revision"],"proof_token":proof["token"],"version":"v2",
          "before":"Before","after":"After","reason":"Review attached evidence","evidence_ids":[ref],"evidence_refs":[],"comparison":comp}
    journal=read_events(c)
    out=owner.verify_resolution(issue,"compare",body,owner)
    assert out["verified"] is False and out["comparison_outcome"]=="ordinary_checks_failed"
    assert owner.get(issue)["status"]=="LINKED" and read_events(c)==journal
