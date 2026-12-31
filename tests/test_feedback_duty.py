'''Synthetic fake adapter only; never launches an AI client.'''
from datetime import datetime,timedelta,timezone
import pytest
from buildbible.onboarding import duty,feedback
from buildbible.onboarding.feedback import FeedbackStore,Conflict
from buildbible.onboarding.feedback_duty import ACTOR,MAX_BATCH,MAX_SECONDS,MAX_TURNS
from test_manual_work import _connected,_snapshot

T0=datetime(2026,1,1,12,tzinfo=timezone.utc)

@pytest.fixture
def fixture(tmp_path,monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR",str(tmp_path/"isolated-state"))
    now=[T0]
    monkeypatch.setattr(feedback,"_analysis_now",lambda:now[0])
    app,client,product,c,db,pid=_connected(tmp_path,git=False)
    store=FeedbackStore.project(c,"agent:alpha")
    return client,product,c,pid,store,now

class Fake:
    def __init__(self):
        self.calls=[];self.results={};self.live=set()
    def review(self,c,runner,session,**kwargs):
        self.calls.append((runner,session,kwargs))
        ident=f"r-20260101-120000-{len(self.calls):06x}"
        self.live.add(ident)
        return {"id":ident,"status":"running"}
    def normal(self,*args,**kw):
        raise AssertionError("Ordinary launcher must not be used by feedback")
    def options(self):
        return dict(start=self.normal,review_start=self.review,run_alive=lambda c,r:r in self.live,
                    load_summary=lambda c,r:self.results[r],busy=lambda c:bool(self.live))
    def end(self,ident,status):
        self.live.discard(ident);self.results[ident]={"status":status}

def config(c,on=True,**kw):
    duty.set_settings(c,{"enabled":True,"worker":"studio","runner":"claude_code","allow_edits":True,
                         "feedback_review_daily":on,"feedback_review_hour":0,**kw})

def report(st,key):
    return st.report(key,{"category":"bug","title":"Fixture "+key,"actual":"Synthetic feedback"})

def test_disabled_and_unavailable_never_start(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();report(store,"one")
    assert duty.settings(c)["feedback_review_daily"] is False
    assert duty.tick(c,now=now[0],**fake.options())["started"] is None
    # Public owner API rejects enabling an unverified production launcher.
    resp=client.put(f"/api/connected/{pid}/duty/settings",json={"feedback_review_daily":True})
    assert resp.status_code==409 and not duty.settings(c)["feedback_review_daily"]
    config(c)
    kw=fake.options();kw.pop("review_start")
    result=duty.tick(c,now=now[0],**kw)
    assert result["feedback_review"]=="adapter_unavailable" and not fake.calls
    assert not duty.inbox(c)
    view=client.get(f"/api/connected/{pid}/duty").json()["feedback_review"]
    assert view["configured"] and not view["available"] and view["status"]=="adapter_unavailable"

def test_empty_daily_review_is_noop_no_db_or_model(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c)
    result=duty.tick(c,now=now[0],**fake.options())
    assert result["feedback_review"]=="empty" and result["started"] is None
    assert not store.path.exists() and not fake.calls and not duty.inbox(c)
    report(store,"one")
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="already_checked"
    now[0]+=timedelta(days=1)
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="started"

def test_bounded_review_reserves_only_feedback_and_release_on_cancel(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c)
    items=[report(store,str(i)) for i in range(22)]
    product_before=_snapshot(product)
    result=duty.tick(c,now=now[0],**fake.options());rid=result["started"]
    assert result["feedback_review"]=="started" and rid
    runner,session,opts=fake.calls[0]
    assert len(session.items)==MAX_BATCH and opts=={"allow_edits":False,"profile":"feedback-review","max_seconds":MAX_SECONDS,"max_turns":MAX_TURNS}
    row=session.items[0];issue=row["issue_id"]
    unrelated=next(i for i in items if i["issue_id"] not in {x["issue_id"] for x in session.items})
    with pytest.raises(Conflict):session.get(unrelated["issue_id"])
    with pytest.raises(Conflict):session.propose(issue,"stale",{"expected_revision":-1})
    source=session.get(issue)["observations"][0]["id"]
    payload={"expected_revision":row["revision"],"source_observation_ids":[source],"confirmed_facts":"Fixture fact",
             "proposed_change":"Review","write_scope":"One synthetic test","acceptance_criteria":"Check visible","reproduction":"observed"}
    assert session.propose(issue,"proposal",payload)["proposal_id"]
    assert len(duty.inbox(c))==1 and duty.inbox(c)[0]["kind"]=="feedback_review"
    # Ordinary events cannot be captured even if queued while review is running.
    duty.post(c,"owner","Ordinary task note",now=now[0])
    assert duty.tick(c,now=now[0],**fake.options())["waiting"]=="agent_running"
    assert duty.inbox(c)[0]["status"]=="pending" or any(e["kind"]=="note" and e["status"]=="pending" for e in duty.inbox(c))
    fake.end(rid,"cancelled")
    # Keep ordinary runner disabled in this fixture to inspect reconciliation only.
    duty.set_settings(c,{"enabled":False})
    duty.tick(c,now=now[0]+timedelta(seconds=30),**fake.options())
    assert FeedbackStore.project(c,ACTOR).batch_status()["issues"]==[]
    assert [e for e in duty.inbox(c) if e["kind"]=="feedback_review"][0]["outcome"]=="review_cancelled"
    assert any(e["kind"]=="note" and e["status"]=="pending" for e in duty.inbox(c))
    assert _snapshot(product)==product_before
    assert store.get(issue)["status"]=="PROPOSED"

def test_timeout_or_lost_launcher_same_day_no_retry(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c)
    first=report(store,"one")
    result=duty.tick(c,now=now[0],**fake.options());rid=result["started"]
    fake.end(rid,"failed");now[0]+=timedelta(seconds=MAX_SECONDS)
    result=duty.tick(c,now=now[0],**fake.options())
    assert result["feedback_review"]=="already_checked" and len(fake.calls)==1
    assert FeedbackStore.project(c,ACTOR).batch_status()["issues"]==[]
    assert store.get(first["issue_id"])["status"]=="NEW"
    now[0]+=timedelta(days=1)
    def lost(*a,**kw):raise OSError("Uncertain launcher reply")
    opts=fake.options();opts["review_start"]=lost
    assert duty.tick(c,now=now[0],**opts)["feedback_review"]=="failed"
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="already_checked"
    assert FeedbackStore.project(c,ACTOR).batch_status()["issues"]==[]

def test_daily_budget_and_ordinary_priority(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c,max_runs_per_day=1)
    report(store,"one")
    duty.post(c,"owner","Ordinary owner note",now=now[0])
    calls=[]
    def normal(*args,**kwargs):
        calls.append((args,kwargs));ident="r-20260101-120000-abcdef";fake.live.add(ident);return {"id":ident,"status":"running"}
    opts=fake.options();opts["start"]=normal
    out=duty.tick(c,now=now[0],**opts)
    assert out["started"] and calls and not fake.calls
    assert calls[0][0][5] is True # ordinary configured allow_edits preserved
    fake.end(out["started"],"finished")
    assert duty.tick(c,now=now[0],**opts)["waiting"]=="daily_limit"
    assert not fake.calls and store.list()["total"]==1


def test_crash_after_durable_reservation_recovers_without_duplicate(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c)
    report(store,"one")
    class SimulatedProcessDeath(BaseException):pass
    def death(*args,**kwargs):raise SimulatedProcessDeath()
    opts=fake.options();opts["review_start"]=death
    with pytest.raises(SimulatedProcessDeath):
        duty.tick(c,now=now[0],**opts)
    assert duty.inbox(c)[0]["kind"]=="feedback_review" and duty.inbox(c)[0]["status"]=="taken"
    assert duty.tick(c,now=now[0]+timedelta(seconds=30),**fake.options())["waiting"]=="taken"
    now[0]+=timedelta(seconds=901)
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="already_checked"
    assert not fake.calls and duty.inbox(c)[0]["status"]=="failed"
    assert FeedbackStore.project(c,ACTOR).batch_status()["issues"]==[]
    now[0]+=timedelta(days=1)
    assert duty.tick(c,now=now[0],**fake.options())["started"]


def test_expired_pre_marker_receipt_does_not_launch(fixture):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c);report(store,"one")
    agent=FeedbackStore.project(c,ACTOR)
    reserved=agent.take_batch("duty-review:"+duty._local_day(now[0]))
    assert reserved["issues"]
    now[0]+=timedelta(seconds=901)
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="expired"
    assert not fake.calls and not duty.inbox(c)


def test_existing_worker_no_inbox_can_use_injected_review_only_seam(fixture,monkeypatch):
    client,product,c,pid,store,now=fixture
    fake=Fake();config(c);report(store,"one")
    assert not (c/"duty"/"inbox.json").exists()
    projects=lambda:[{"id":pid,"companion":str(c)}]
    assert duty.Worker(projects).run_once()=={}
    # Actual public worker construction supplies no adapter. This test injects
    # a fake and drives the ordinary Worker.run_once, not a second scheduler.
    original=duty.tick
    def tick_at(path,**kwargs):
        return original(path,now=now[0],review_start=kwargs.get("review_start"),start=fake.normal,
                        load_summary=lambda c,r:fake.results[r],run_alive=lambda c,r:r in fake.live,
                        busy=lambda c:bool(fake.live))
    monkeypatch.setattr(duty,"tick",tick_at)
    assert duty.Worker(projects,review_start=fake.review).run_once()[pid]["feedback_review"]=="started"
    assert len(fake.calls)==1


def test_legacy_config_read_is_additive_and_ordinary_work_unchanged(fixture):
    import json
    from buildbible.onboarding import changes
    client,product,c,pid,store,now=fixture
    path=c/"duty"/"settings.json"
    changes._write_json(path,{"enabled":True,"worker":"studio","runner":"claude_code","allow_edits":True,
                              "max_runs_per_day":3,"max_reports_per_day":2,"paused":None})
    old=path.read_bytes()
    settings=duty.settings(c)
    assert settings["feedback_review_daily"] is False and settings["feedback_review_hour"]==9
    assert path.read_bytes()==old
    view=client.get(f"/api/connected/{pid}/duty").json()["feedback_review"]
    assert view["status"]=="off" and not view["available"]
    assert path.read_bytes()==old
    assert client.put(f"/api/connected/{pid}/duty/settings",json={"feedback_review_daily":True}).status_code==409
    assert path.read_bytes()==old
    fake=Fake();duty.post(c,"owner","Ordinary legacy note",now=now[0])
    calls=[]
    def normal(*args,**kw):
        calls.append(args);ident="r-20260101-120000-abcdef";fake.live.add(ident);return {"id":ident,"status":"running"}
    opts=fake.options();opts["start"]=normal
    result=duty.tick(c,now=now[0],**opts)
    assert result["started"] and calls[0][5] is True and not fake.calls
    fake.end(result["started"],"finished")
    assert duty.tick(c,now=now[0],**opts)["started"] is None
    assert duty.inbox(c)[0]["outcome"]=="done"
    assert path.read_bytes()==old and not store.path.exists()


def test_unavailable_feedback_not_misreported_as_empty(fixture):
    client,product,c,pid,store,now=fixture
    config(c);fake=Fake()
    store.path.write_bytes(b"not a SQLite DB")
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="unavailable"
    assert not fake.calls
    assert duty.tick(c,now=now[0],**fake.options())["feedback_review"]=="already_checked"
    assert store.path.read_bytes()==b"not a SQLite DB"


def test_disabling_review_preference_does_not_resume_ordinary_pause(fixture):
    client,product,c,pid,store,now=fixture
    config(c)
    duty._pause(c,"Synthetic ordinary pause")
    before=duty.settings(c)["paused"]
    response=client.put(f"/api/connected/{pid}/duty/settings",json={"feedback_review_daily":False})
    assert response.status_code==200,response.text
    assert response.json()["paused"]==before and not response.json()["feedback_review_daily"]
