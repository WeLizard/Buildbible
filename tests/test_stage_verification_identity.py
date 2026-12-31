"""Verification requests are distinct owner decisions, even for the same stage ID."""
import asyncio
import sys
import pytest
from buildbible.onboarding import changes,route,work,checks,evidence_scope,result_files
from test_manual_work import _connected
from test_route import project,rail
from test_route_studio import studio, _said  # noqa: F401
from test_entry_identity_projection import _session_run


@pytest.mark.parametrize('verdict',['missing','contradicts','confirmed'])
def test_repeated_owner_position_keeps_new_request_when_old_answer_arrives(studio,monkeypatch,verdict):
    _,_,_,c,_=studio
    ids=_said(c)
    first=route.request_verify_said(c,'owner',ids[:1])['events'][0]['event']
    target=route.stage_target(ids[0])
    original=result_files.validate_files
    replacement=[]
    def racing(companion,files,**kwargs):
        checked=original(companion,files,**kwargs)
        if not replacement:
            # Even the same stage and plan can be an explicitly new owner position.
            plan=route.route_state(c)['plan']
            changes._record(c,'owner','route_position',None,'New position',plan=plan,
                            stage=ids[3],before=ids[:3])
            replacement.append(route.request_verify_said(c,'owner',ids[:1])['events'][0]['event'])
        return checked
    monkeypatch.setattr(result_files,'validate_files',racing)
    with pytest.raises(ValueError):
        route.report_said_stage(c,'checker',ids[0],verdict,'Old answer',[{'path':'TASKS.md'}])
    assert replacement and replacement[0]!=first
    events=changes.read_events(c)
    assert not [e for e in events if e['target']==target and e['kind'] in ('result','stage_verify_report')]
    assert route._verify_states(events)[ids[0]]['request_id']==replacement[0]
    assert route._verify_states(events)[ids[0]]['state']=='requested'


def test_confirmed_result_recovers_verification_without_secondary_event(studio):
    _,_,_,c,_=studio
    ids=_said(c)
    request=route.request_verify_said(c,'owner',ids[:1])['events'][0]['event']
    submitted=route.report_said_stage(c,'checker',ids[0],'confirmed','Proof',[{'path':'TASKS.md'}])
    events=changes.read_events(c)
    result,report=events[-2:]
    assert result['id']==submitted['result'] and report['id']==submitted['event']
    assert result['verification_request_id']==report['request_id']==request
    assert report['ref']==result['id']
    # A persisted result is sufficient if a crash happened before the secondary
    # historical line. It remains submitted, never automatically accepted.
    state=route.route_state(c,_snapshot=events[:-1])
    row=next(s for s in state['stages'] if s['id']==ids[0])
    assert row['status']=='submitted' and row['verify']['state']=='confirmed'
    assert row['verify']['result_id']==result['id'] and row['work']['decision'] is None


def test_unblocked_generic_mcp_stage_submission_still_works(project):
    _,c=project;rail(c)
    route.set_route(c,'owner','Synthetic route',['custom'])
    target=route.stage_target('custom:first')
    async def steps(session):
        result=await session.call_tool('report_result',{'task_id':target,'summary':'Current stage'})
        assert not getattr(result,"isError",getattr(result,"is_error",None)), str(result)
    asyncio.run(_session_run(c,steps))
    state=route.route_state(c)
    assert state['stages'][0]['status']=='submitted' and not state['accepted']


def test_untracked_explicit_git_script_remains_covered(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    (product/'untracked_check.py').write_text('pass\n',encoding='utf-8')
    check=checks.approve(c,argv=[sys.executable,'-B','untracked_check.py'])
    a=work.take(c,'alpha','T1')
    ev=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert ev['exit']==0 and ev['evidence_binding']=='bound_at_execution'
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='checks_passed'


def test_git_observation_does_not_inherit_mcp_stdin(tmp_path,monkeypatch):
    from buildbible.onboarding import observe
    import subprocess
    (tmp_path/'.git').mkdir()
    def fake_run(argv,**kwargs):
        assert kwargs['stdin']==subprocess.DEVNULL
        return subprocess.CompletedProcess(argv,0,stdout=b'TASKS.md\0',stderr=b'')
    monkeypatch.setattr(observe.subprocess,'run',fake_run)
    assert observe._git_listed_files(tmp_path)==['TASKS.md']


def test_legacy_or_old_answer_cannot_close_a_new_scoped_request(studio):
    _,_,_,c,_=studio
    ids=_said(c)
    old=route.request_verify_said(c,'owner',ids[:1])['events'][0]['event']
    plan=route.route_state(c)['plan']
    changes._record(c,'owner','route_position',None,'New position',plan=plan,
                    stage=ids[3],before=ids[:3])
    new=route.request_verify_said(c,'owner',ids[:1])['events'][0]['event']
    assert new != old
    for extra in ({},{'request_id':old}):
        changes._record(c,'agent:old','stage_verify_report',route.stage_target(ids[0]),
                        'Stale answer',verdict='missing',**extra)
        row=route._verify_states(changes.read_events(c))[ids[0]]
        assert row['state']=='requested' and row['request_id']==new
