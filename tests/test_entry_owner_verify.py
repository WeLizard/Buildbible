"""Cold entry must surface owner-requested stage verification without changing task priority."""
from buildbible.onboarding import changes,route,work
from buildbible.onboarding.agent_entry import project_entry
from test_manual_work import _connected
from test_route_studio import _said


def _fixture(tmp_path):
    _,_,_,c,_,_=_connected(tmp_path,git=False)
    ids=_said(c)
    route.request_verify_said(c,'owner',ids[:2])
    return c,ids


def _ack(c,agent='alpha'):
    pending=changes.pending(c,agent)
    if pending:
        changes.ack(c,agent,[e['id'] for e in pending],'acknowledged')


def test_cold_entry_surfaces_owner_verification_and_next_step_after_ack(tmp_path):
    c,ids=_fixture(tmp_path)
    before=changes.read_events(c)
    entry=project_entry(c,'alpha')
    assert entry['next_action']['tool']=='pending_changes'
    requested=entry['route']['verification_requests']
    assert requested['count']==2
    assert [row['stage'] for row in requested['items']]==ids[:2]
    assert requested['inspect_with']=='said_stages_to_verify'
    assert changes.read_events(c)==before
    _ack(c)
    entry=project_entry(c,'alpha')
    assert entry['next_action']['tool']=='said_stages_to_verify'
    assert entry['required_before_work']['tool']=='pending_changes'


def test_verification_request_does_not_replace_active_assignment(tmp_path):
    c,ids=_fixture(tmp_path)
    action=work.take(c,'alpha','T1')
    _ack(c)
    entry=project_entry(c,'alpha')
    assert entry['route']['verification_requests']['count']==2
    assert entry['next_action']['tool']=='task_status'
    assert entry['next_action']['arguments']['task_id']=='T1'
    assert entry['resume']['current_claim_id']==action['id']


def test_answered_and_withdrawn_requests_leave_no_current_verification(tmp_path):
    c,ids=_fixture(tmp_path)
    route.report_said_stage(c,'alpha',ids[0],'missing','No evidence yet')
    route.decide_said_stage(c,'owner',ids[1],'withdraw','Not passed yet')
    _ack(c)
    entry=project_entry(c,'alpha')
    assert entry['route']['verification_requests']['count']==0
    assert entry['next_action']['tool']!='said_stages_to_verify'
    discovery=project_entry(c,'alpha',discovery_only=True)
    assert not discovery['task_access'] and 'route' not in discovery


def test_file_verification_reports_are_visible_separately_from_automated_checks(tmp_path):
    import asyncio
    from buildbible.onboarding.brief import build_brief,render_compact
    from test_mcp_server import _session_run,_text
    c,ids=_fixture(tmp_path)
    route.report_said_stage(c,'alpha',ids[0],'confirmed','Goal evidence',[{'path':'TASKS.md'}])
    route.report_said_stage(c,'alpha',ids[1],'contradicts','No requirements',[{'path':'TASKS.md'}])
    _ack(c)
    entry=project_entry(c,'alpha')
    reports=entry['route']['verification_reports']
    assert [(r['stage'],r['verdict']) for r in reports['items']]==[(ids[0],'confirmed'),(ids[1],'contradicts')]
    compact=render_compact(build_brief(c))
    assert f'{ids[0]}=confirmed' in compact and f'{ids[1]}=contradicts' in compact
    async def steps(session):
        return _text(await session.call_tool('project_route',{}))
    text=asyncio.run(_session_run(c,steps))
    assert f'{ids[0]}=confirmed' in text and f'{ids[1]}=contradicts' in text
    assert 'FILE_REPORTS' in text
    state=work.work_state(changes.read_events(c))[route.stage_target(ids[0])]
    assert state['verdict']!='checks_passed' and state['decision'] is None
