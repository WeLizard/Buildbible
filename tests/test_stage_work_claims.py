"""The new Path tab and timeline preserve claim-generation placement and guards."""
from buildbible.onboarding import changes, work
from buildbible.onboarding.claims import save_checkpoint, transition_claim, recover_claim, claim_task
from buildbible.onboarding.route import task_words
from buildbible.onboarding.stage_work import task_rows


def test_late_old_result_cannot_move_task_after_handoff(tmp_path):
    a=claim_task(tmp_path,'agent:alpha','T1','start',task_stage='software:goal',task_stage_plan='plan')
    cp=save_checkpoint(tmp_path,'agent:alpha','T1',a['id'],'next','saved','rev')
    b=transition_claim(tmp_path,'owner','T1',a['id'],cp['id'],successor='agent:beta',reason='transfer')
    changes._record(tmp_path,'agent:alpha','result','T1','late old result',task_stage='software:tests',task_stage_plan='plan',claim_id=a['id'])
    events=changes.read_events(tmp_path)
    words=task_words(events,['software:goal','software:tests'])
    assert words['tasks']['T1']['stage']=='software:goal'
    row=task_rows(events,{'items':[{'id':'T1','title':'Example','status':'open'}]})[0]
    assert row['status']=='in_progress' and row['work']['claim']['claim_id']==b['id']
    changes._record(tmp_path,'owner','tasks_placed',None,'explicit owner placement',tasks={'T1':'software:tests'},sections={})
    assert task_words(changes.read_events(tmp_path),['software:goal','software:tests'])['tasks']['T1']['stage']=='software:tests'


def test_disputed_implicit_stage_does_not_survive_owner_recovery(tmp_path):
    changes._record(tmp_path,'agent:alpha','take','T1','old',task_stage='software:goal',task_stage_plan='plan')
    changes._record(tmp_path,'agent:beta','take','T1','old',task_stage='software:tests',task_stage_plan='plan')
    events=changes.read_events(tmp_path)
    row=task_rows(events,{'items':[{'id':'T1','title':'Example','status':'open'}]})[0]
    assert row['status']=='blocked'
    assert 'T1' not in task_words(events,['software:goal','software:tests'])['tasks']
    recover_claim(tmp_path,'T1',row['work']['claim']['version'],'prior writers stopped',successor='agent:new',confirm_stopped=True)
    assert 'T1' not in task_words(changes.read_events(tmp_path),['software:goal','software:tests'])['tasks']



def test_placement_refuses_corruption_after_route_view(tmp_path,monkeypatch):
    import pytest
    from buildbible.onboarding import route
    from test_manual_work import _connected
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    route.set_route(c,'owner','goal',['software'])
    original=route.route_state; evidence=[]
    def racing(root, **kwargs):
        state=original(root, **kwargs)
        journal=c/'events'/'events.jsonl'
        with journal.open('ab') as stream:stream.write(b'{"broken":true}\n')
        evidence.append(journal.read_bytes())
        return state
    monkeypatch.setattr(route,'route_state',racing)
    with pytest.raises(ValueError,match='damaged'):
        route.place_tasks(c,'owner',{'T1':'software:goal'})
    assert (c/'events'/'events.jsonl').read_bytes()==evidence[0]



def test_placement_observes_new_plan_under_lock(tmp_path,monkeypatch):
    import pytest
    from contextlib import contextmanager
    from buildbible.onboarding import route
    from test_manual_work import _connected
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    route.set_route(c,'owner','goal',['software'])
    original=route._journal_lock;seen=[]
    @contextmanager
    def interleaved(root,*args,**kwargs):
        if not seen:
            seen.append(True)
            route.set_route(c,'owner','changed',['software'],cut=['software:release'])
        with original(root,*args,**kwargs):yield
    monkeypatch.setattr(route,'_journal_lock',interleaved)
    with pytest.raises(ValueError,match='software:release'):
        route.place_tasks(c,'owner',{'T1':'software:release'})
    assert not [e for e in changes.read_events(c) if e['kind']=='tasks_placed']
