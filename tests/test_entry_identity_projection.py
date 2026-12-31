"""A stable historical work identity must display its current queue row."""
import asyncio
import json
import os
import subprocess
import sys
from buildbible.onboarding import changes, work
from buildbible.onboarding.agent_entry import project_entry
from test_manual_work import _connected
from test_mcp_server import SRC, _text
from test_queue_identity import LABEL


async def _session_run(companion, steps):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params=StdioServerParameters(command=sys.executable,args=['-m','buildbible.cli','mcp',str(companion),'--agent','claude'],
                                 env={**os.environ,'PYTHONPATH':str(SRC)})
    # Explicit stderr file: Windows MCP's default stream may have been created
    # while pytest was using a short-lived capture file.
    with (companion/'mcp-test-stderr.log').open('w',encoding='utf-8') as err:
        async with stdio_client(params,errlog=err) as (read,write):
            async with ClientSession(read,write) as session:
                await session.initialize()
                return await steps(session)


def _renamed(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Old title.** Old detail.\n',encoding='utf-8')
    old=changes.canonical_queue(c)['items'][0]['id']
    a=work.take(c,'claude',old)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Renamed title.** New required detail.\n',encoding='utf-8')
    new=changes.canonical_queue(c)['items'][0]['id']
    assert old!=new
    return c,old,new,a['id']


def test_entry_keeps_stable_identity_with_current_title_detail_location(tmp_path):
    c,old,new,claim=_renamed(tmp_path)
    entry=project_entry(c,'claude',task_id=LABEL)
    row=entry['queue']['selected']
    assert row['id']==old and row['queue_row_id']==new
    assert 'Renamed title' in row['title'] and 'New required detail' in row['detail']
    assert row['source']=='TASKS.md' and row['line']==1
    assert row['work']['claim']['claim_id']==claim
    assert [r['id'] for r in entry['queue']['active_for_agent']]==[old]
    assert not entry['queue']['open_candidates']


def test_accepted_renamed_alias_still_shows_accepted_result(tmp_path):
    c,old,new,claim=_renamed(tmp_path)
    result=work.report(c,'claude',old,'completed',claim_id=claim)
    changes.record_owner_event(c,'accept',old,'accepted',ref=result['id'])
    entry=project_entry(c,'claude',task_id=new)
    assert entry['queue']['selected']['id']==old
    assert entry['queue']['selected']['work']['claim']['status']=='accepted'
    assert not entry['queue']['open_candidates']


def test_real_mcp_and_cli_status_do_not_report_renamed_alias_free(tmp_path):
    c,old,new,claim=_renamed(tmp_path)
    before=changes.read_events(c)
    async def steps(session):
        for alias in (LABEL,new):
            result=await session.call_tool('task_status',{'task_id':alias})
            current=json.loads(_text(result))
            assert current['task_id']==old and current['requested_task_id']==alias
            assert current['claim']['claim_id']==claim and current['claim']['holder']=='agent:claude'
    asyncio.run(_session_run(c,steps))
    cli=subprocess.run([sys.executable,'-B','-m','buildbible.cli','task-status',str(c),new,'--agent','claude'],
                       capture_output=True,text=True,encoding='utf-8',env={**os.environ,'PYTHONPATH':str(SRC)},timeout=60)
    assert cli.returncode==0,cli.stderr
    current=json.loads(cli.stdout)
    assert current['task_id']==old and current['claim']['claim_id']==claim
    assert changes.read_events(c)==before


def test_ambiguous_mcp_status_refuses_to_show_free(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} One.**\n- [ ] **{LABEL} Two.**\n',encoding='utf-8')
    async def steps(session):
        result=await session.call_tool('task_status',{'task_id':LABEL})
        assert getattr(result,'isError',getattr(result,'is_error',None)) is True
        assert 'identity' in _text(result).lower()
    asyncio.run(_session_run(c,steps))


def test_compact_brief_and_studio_keep_renamed_work_on_one_card(tmp_path):
    from buildbible.onboarding.brief import build_brief, render_compact
    _,client,product,c,_,pid=_connected(tmp_path,git=False)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Old title.** Old detail.\n',encoding='utf-8')
    old=changes.canonical_queue(c)['items'][0]['id']
    a=work.take(c,'claude',old)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Renamed title.** New detail.\n',encoding='utf-8')
    new=changes.canonical_queue(c)['items'][0]['id']
    brief=build_brief(c)
    assert brief['queue']['items'][0]['id']==old
    compact=render_compact(brief)
    assert f'. {old} {LABEL} Renamed title' in compact
    assert f'. {new} ' not in compact
    overview=client.get(f'/api/connected/{pid}').json()
    assert overview['brief']['queue']['items'][0]['id']==old
    assert overview['work'][old]['claim']['claim_id']==a['id']


def test_stage_and_timeline_group_renamed_identity_without_rewriting_events(tmp_path):
    from buildbible.onboarding.route import set_route, place_tasks
    from buildbible.onboarding.stage_work import view
    from buildbible.onboarding.timeline import timeline_view
    import pytest
    _,_,product,c,_,pid=_connected(tmp_path,git=False)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Old title.** Old detail.\n',encoding='utf-8')
    changes.detect_queue_changes(c)
    old=changes.canonical_queue(c)['items'][0]['id']
    a=work.take(c,'claude',old)
    route=set_route(c,'owner','Synthetic route',['software'])
    stage=route['stages'][0]['id']
    place_tasks(c,'owner',{old:stage})
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Renamed title.** New detail.\n',encoding='utf-8')
    new=changes.canonical_queue(c)['items'][0]['id']
    changes.detect_queue_changes(c)
    changes.record_owner_event(c,'note',new,'Note attached to the newly rendered row')
    before=changes.read_events(c)
    assert [(r['id'],r['stage']) for r in view(c)['tasks']]==[(old,stage)]
    timeline=timeline_view(c,pid)
    tasks=[r for r in timeline['tasks'] if r['id'] in (old,new)]
    assert len(tasks)==1 and tasks[0]['id']==old and 'Renamed title' in tasks[0]['title']
    assert any(e.get('target')==new for e in tasks[0]['events'])
    with pytest.raises(ValueError):
        place_tasks(c,'owner',{new:stage})
    assert changes.read_events(c)==before


def test_removed_active_task_remains_visible_on_path(tmp_path):
    from buildbible.onboarding.route import set_route
    from buildbible.onboarding.stage_work import view
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    changes.detect_queue_changes(c)
    a=work.take(c,'claude','T1')
    set_route(c,'owner','Synthetic route',['software'])
    (product/'TASKS.md').write_text('- [ ] **T2 Other work.**\n',encoding='utf-8')
    changes.detect_queue_changes(c)
    tasks={r['id']:r for r in view(c)['tasks']}
    assert tasks['T1']['status']=='in_progress'
    assert project_entry(c,'claude',task_id='T1')['queue']['selected']['work']['claim']['claim_id']==a['id']
