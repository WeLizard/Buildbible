"""Cold-start audit: distinguish observation mode, task permission, queue and evidence binding."""
import asyncio
import json
import os
import subprocess
import sys
from buildbible.onboarding import changes, checks, work
from buildbible.onboarding.agent_entry import project_entry
from buildbible.onboarding.brief import build_brief, render_brief, render_compact
from test_manual_work import _connected
from test_mcp_server import _session_run, _text, SRC


def test_read_only_observation_is_not_a_blanket_editor_ban(tmp_path):
    _, _, _, companion, _, _ = _connected(tmp_path, git=False)
    brief=build_brief(companion)
    compact=render_compact(brief)
    assert 'product observation: read-only' in compact
    assert 'External edits require explicit owner authorization' in compact
    assert 'mapping proposal, not write permission' in compact
    assert 'external editor' in render_brief(brief).lower()
    entry=project_entry(companion,'claude')
    assert entry['access']['observation']=='read_only'
    assert entry['access']['external_edits']=='explicit_owner_authorization_required'
    assert entry['queue']['source_status']=='proposed'
    assert 'if the state is known' in next(x['why'] for x in entry['workflow'] if x['step']=='verify')
    discovery=project_entry(companion,'claude',discovery_only=True)
    assert discovery['task_access'] is False
    assert 'access' not in discovery


def test_missing_queue_does_not_advertise_new_work(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    changes.record_owner_event(companion,'create','T2','another owner task')
    (product/'TASKS.md').rename(product/'queue-offline.md')
    entry=project_entry(companion,'claude')
    assert entry['state']=='partial'
    assert entry['queue']['source_status']=='unreadable'
    assert not entry['queue']['readable'] and not entry['queue']['open_candidates']
    assert entry['pending']['refresh_required']


def test_non_git_check_warns_in_the_actual_mcp_and_cli_response(tmp_path):
    _, _, _, companion, _, _ = _connected(tmp_path, git=False)
    check=checks.approve(companion,argv=[sys.executable,'-B','-c','print("good")'])
    async def steps(session):
        data=_text(await session.call_tool('run_check',{'task_id':'T1','check_id':check['id']}))
        assert 'Evidence binding: unknown' in data and 'good' in data
        assert 'does not prove' in data
    asyncio.run(_session_run(companion,steps))
    proc=subprocess.run([sys.executable,'-m','buildbible.cli','check',str(companion),'--task','T1','--agent','claude','--id',check['id']],capture_output=True,text=True,encoding='utf-8',env={**os.environ,'PYTHONPATH':str(SRC)},timeout=60)
    assert proc.returncode==0, proc.stderr
    assert 'Evidence binding: unknown' in proc.stdout and 'does not prove' in proc.stdout
    events=changes.read_events(companion)
    assert [e.get('evidence_binding') for e in events if e['kind']=='evidence']==['unknown','unknown']


def test_check_binding_distinguishes_known_changed_and_missing_state():
    state={'head':'abc','known':True,'dirty':False,'changes':None}
    assert work.execution_binding({**state,'after':state})=='bound_at_execution'
    assert work.execution_binding({**state,'after':{**state,'dirty':True,'changes':'other'}})=='changed_during_check'
    assert work.execution_binding({'known':False,'after':{'known':False}})=='unknown'
    assert work.execution_binding({**state,'after':{'known':False}})=='unknown'


def test_entry_explains_movement_gates_before_expensive_work():
    from buildbible.onboarding.agent_entry import _base
    assert any("check_movement_stage" in rule and "owner-selected required stages" in rule and "different inputs" in rule.lower() for rule in _base("project", "scout")["rules"])
