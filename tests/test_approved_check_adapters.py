"""Real stdio MCP/CLI clients observe the same approved check identity and fence."""
import asyncio
import os
import subprocess
import sys
from buildbible.onboarding import changes, checks, work
from test_manual_work import _connected
from test_mcp_server import SRC, _session_run, _text


def test_approved_check_identity_and_acceptance_over_real_adapters(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    for name in ('one','two'):
        d=product/name;d.mkdir()
        (d/'check.py').write_text('print("synthetic check")\n',encoding='utf-8')
    argv=[sys.executable,'-B','check.py']
    a=checks.approve(c,argv=argv,cwd='one')
    b=checks.approve(c,argv=argv,cwd='two')
    def bad(result):
        return getattr(result,"is_error",getattr(result,"isError",None)) is True
    async def session_steps(session):
        await session.call_tool('agent_entry',{})
        assert not bad(await session.call_tool('take_task',{'task_id':'T1'}))
        before=changes.read_events(c)
        assert bad(await session.call_tool('run_check',{'task_id':'T1','command':argv}))
        assert bad(await session.call_tool('run_check',{'task_id':'T1','check_id':a['id'],'cwd':'two'}))
        assert changes.read_events(c)==before
        wrong=subprocess.run([sys.executable,'-B','-m','buildbible.cli','check',str(c),'--agent','claude','--task','T1','--id',a['id'],'--cwd','two'],
                             capture_output=True,env={**os.environ,'PYTHONPATH':str(SRC)},timeout=60)
        assert wrong.returncode!=0 and changes.read_events(c)==before
        good=await session.call_tool('run_check',{'task_id':'T1','check_id':b['id'],'cwd':'two'})
        assert not bad(good) and 'bound_at_execution' in _text(good)
        result=await session.call_tool('report_result',{'task_id':'T1','summary':'verified'})
        assert not bad(result)
        state=work.work_state(changes.read_events(c))['T1']
        assert state['verdict']=='checks_passed' and state['evidence'][0]['check_id']==b['id']
        changes.record_owner_event(c,'accept','T1','accepted',ref=state['result']['id'],require_current_result=True)
        before=changes.read_events(c)
        assert bad(await session.call_tool('report_result',{'task_id':'T1','summary':'late'}))
        assert bad(await session.call_tool('run_check',{'task_id':'T1','check_id':b['id']}))
        assert changes.read_events(c)==before
    asyncio.run(_session_run(c,session_steps))
