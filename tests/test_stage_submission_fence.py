"""No stage result bypasses current prerequisites during submission."""
import asyncio
import pytest
from buildbible.onboarding import changes,route,work
from test_route import project,rail
from test_entry_identity_projection import _session_run
from test_mcp_server import _text


def test_prerequisite_return_during_report_scan_refuses_stage_result(project,monkeypatch):
    _,c=project;rail(c)
    route.set_route(c,'owner','Synthetic route',['custom'])
    first=route.submit_stage(c,'owner','custom:first','First result')
    changes.record_owner_event(c,'accept',first['target'],'Accepted',ref=first['id'],require_current_result=True)
    target=route.stage_target('custom:finish')
    a=work.take(c,'alpha',target)
    original=work.project_state
    def racing(companion,cwd):
        state=original(companion,cwd)
        changes.record_owner_event(c,'return',first['target'],'Needs change',ref=first['id'],require_current_result=True)
        return state
    monkeypatch.setattr(work,'project_state',racing)
    with pytest.raises(ValueError):
        route.submit_stage(c,'agent:alpha','custom:finish','Late result',claim_id=a['id'])
    assert not [e for e in changes.read_events(c) if e['target']==target and e['kind']=='result']


def test_generic_mcp_report_cannot_submit_blocked_stage(project):
    _,c=project;rail(c)
    route.set_route(c,'owner','Synthetic route',['custom'])
    target=route.stage_target('custom:finish')
    async def steps(session):
        result=await session.call_tool('report_result',{'task_id':target,'summary':'Blocked stage'})
        assert getattr(result,'isError',getattr(result,'is_error',None)) is True
    asyncio.run(_session_run(c,steps))
    assert not [e for e in changes.read_events(c) if e['target']==target and e['kind']=='result']


def test_plan_replaced_while_current_stage_result_is_prepared(project,monkeypatch):
    _,c=project;rail(c)
    route.set_route(c,'owner','Original',['custom'])
    target=route.stage_target('custom:first')
    a=work.take(c,'alpha',target)
    original=work.project_state
    def racing(companion,cwd):
        state=original(companion,cwd)
        route.set_route(c,'owner','Different',['software'])
        return state
    monkeypatch.setattr(work,'project_state',racing)
    with pytest.raises(ValueError):
        route.submit_stage(c,'agent:alpha','custom:first','Stale stage result',claim_id=a['id'])
    assert not [e for e in changes.read_events(c) if e['target']==target and e['kind']=='result']


def test_owner_manual_result_cannot_bypass_stage_prerequisite(tmp_path):
    from test_manual_work import _connected
    _,client,_,c,_,pid=_connected(tmp_path)
    route.set_route(c,'owner','Synthetic route',['software'])
    target=route.stage_target('software:requirements')
    resp=client.post(f'/api/connected/{pid}/manual-work',json={'action':'result','task':target,'text':'Blocked stage'})
    assert resp.status_code==422
    assert not [e for e in changes.read_events(c) if e['target']==target and e['kind']=='result']


from test_route_studio import studio, _said  # noqa: F401


def test_withdrawn_owner_word_during_verification_does_not_create_result(studio,monkeypatch):
    _,client,_,c,pid=studio
    ids=_said(c)
    assert client.post(f'/api/connected/{pid}/route/verify-said',json={'stages':ids[:1]}).status_code==200
    target=route.stage_target(ids[0])
    original=work.project_state
    def racing(companion,cwd):
        state=original(companion,cwd)
        route.decide_said_stage(c,'owner',ids[0],'withdraw','Owner changed decision')
        return state
    monkeypatch.setattr(work,'project_state',racing)
    with pytest.raises(ValueError):
        route.report_said_stage(c,'checker',ids[0],'confirmed','Proof',[{'path':'TASKS.md'}])
    assert not [e for e in changes.read_events(c) if e['target']==target and e['kind']=='result']
