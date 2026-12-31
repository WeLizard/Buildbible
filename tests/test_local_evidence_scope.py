"""Owner-approved, bounded, non-Git evidence scope; never implicit whole-project proof."""
import os
import subprocess
import sys
import pytest
from buildbible.onboarding import changes, checks, work
from buildbible.onboarding import evidence_scope as scope
from test_manual_work import _connected


def _files(product):
    (product/'calc.py').write_text('def add(a,b): return a+b\n',encoding='utf-8')
    (product/'check.py').write_text('from calc import add\nassert add(2,3)==5\n',encoding='utf-8')


def test_scope_is_owner_approved_and_same_file_inputs_bind_check(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    assert not work.project_state(c,product)['known']
    configured=scope.configure(c,['calc.py','check.py'])
    assert configured['approved_by']=='owner'
    assert scope.configure(c,['check.py','calc.py'])['id']==configured['id']  # safe retry
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    result=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert result['exit']==0 and result['evidence_binding']=='bound_at_execution'
    assert result['kind']=='file_scope' and result['scope_id']==configured['id']
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    status=work.work_state(changes.read_events(c))['T1']
    assert status['verdict']=='checks_passed' and status['checks_on_result']==1
    assert 'сверено выбранных файлов: 2, а не весь проект' in status['verdict_text'] and status['decision'] is None


def test_input_or_scope_revision_change_invalidates_evidence(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    cfg=scope.configure(c,['calc.py','check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    (product/'calc.py').write_text('def add(a,b): return a+b+1\n',encoding='utf-8')
    work.report(c,'alpha','T1','changed',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'
    scope.clear(c)
    assert scope.configure(c,['calc.py','check.py'])['id']!=cfg['id']
    (product/'check.py').unlink()
    assert not work.project_state(c,product)['known']


@pytest.mark.parametrize('bad',[['../outside.txt'],['C:/outside.txt'],['calc.py:secret'],['*.py'],['.'],['calc.py','calc.py']])
def test_scope_rejects_escaping_ambiguous_or_duplicate_paths(tmp_path,bad):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    with pytest.raises(ValueError):scope.configure(c,bad)
    assert not work.project_state(c,product)['known']


def test_scope_rejects_links_and_budget(tmp_path,monkeypatch):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    (product/'extra.bin').write_bytes(b'a'*100)
    monkeypatch.setattr(scope,'MAX_TOTAL_BYTES',40)
    with pytest.raises(ValueError):scope.configure(c,['extra.bin'])
    # Exercise refusal on the reparse-point detector even when Windows does
    # not allow creation of real symlinks in this test account.
    (product/'link.txt').write_text('fixture',encoding='utf-8')
    original=scope._linked
    monkeypatch.setattr(scope,'_linked',lambda p: p.name=='link.txt' or original(p))
    with pytest.raises(ValueError,match='Linked'):scope.configure(c,['link.txt'])


def test_git_root_outside_registered_product_is_not_hashed(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    subprocess.run(['git','init','-q',str(tmp_path)],check=True,capture_output=True)
    subprocess.run(['git','-C',str(tmp_path),'add','product'],check=True,capture_output=True)
    subprocess.run(['git','-C',str(tmp_path),'-c','user.name=test','-c','user.email=test@example.invalid','commit','-qm','outside'],check=True,capture_output=True)
    assert work.code_state(product)['known']  # old unbounded helper would climb into parent
    assert not work.project_state(c,product)['known']
    scope.configure(c,['calc.py','check.py'])
    assert work.project_state(c,product)['kind']=='file_scope'



def test_scope_capture_detects_input_modified_during_read(tmp_path,monkeypatch):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    scope.configure(c,['calc.py','check.py'])
    original=scope._probe;seen=[]
    def racing(root,private,rel):
        if rel=='calc.py':
            seen.append(rel)
            if len(seen)==2:
                (product/'calc.py').write_text('def add(a,b): return 0\n',encoding='utf-8')
        return original(root,private,rel)
    monkeypatch.setattr(scope,'_probe',racing)
    assert not work.project_state(c,product)['known']



def test_scope_owner_api_rejects_stale_or_unconfirmed_forms_and_agent_read_only(tmp_path):
    import asyncio
    from fastapi.testclient import TestClient
    from buildbible.onboarding.agent_entry import project_entry
    from test_mcp_server import _session_run
    app,client,product,c,_,pid=_connected(tmp_path,git=False);_files(product)
    url=f'/api/connected/{pid}/evidence-scope'
    assert client.get(url).json()['status']=='not_configured'
    assert TestClient(app).post(url,json={'action':'set','inputs':['calc.py'],'confirm':True}).status_code in (401,403)
    assert client.post(url,json={'action':'set','inputs':['calc.py'],'confirm':False}).status_code==422
    config=client.post(url,json={'action':'set','inputs':['calc.py','check.py'],'confirm':True,'expected_id':None}).json()
    assert config['status']=='configured' and config['id'].startswith('scope-')
    assert client.post(url,json={'action':'set','inputs':['calc.py'],'confirm':True,'expected_id':None}).status_code==422
    assert client.get(url).json()['id']==config['id']
    entry=project_entry(c,'claude');assert entry['evidence_scope']['status']=='configured' and entry['evidence_scope']['input_count']==2
    assert 'evidence_scope' not in project_entry(c,'claude',discovery_only=True)
    async def tools(session):
        names={t.name for t in (await session.list_tools()).tools}
        assert not any(n in names for n in ('configure_evidence_scope','approve_evidence_scope','clear_evidence_scope'))
    asyncio.run(_session_run(c,tools))
    assert client.post(url,json={'action':'clear','confirm':True,'expected_id':config['id']}).json()['status']=='not_configured'


def test_scope_owner_cli_configures_and_clears(tmp_path):
    from test_mcp_server import SRC
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    def run(*args):
        return subprocess.run([sys.executable,'-m','buildbible.cli','evidence-scope',str(c),*args],capture_output=True,text=True,encoding='utf-8',env={**os.environ,'PYTHONPATH':str(SRC)},timeout=60)
    r=run('--file','calc.py','--file','check.py');assert r.returncode==0,r.stderr
    import json
    config=json.loads(r.stdout);assert config['status']=='configured' and len(config['inputs'])==2
    assert json.loads(run('--clear').stdout)['status']=='not_configured'


def test_scope_reapproval_invalidates_identical_file_state(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False);_files(product)
    cfg=scope.configure(c,['calc.py','check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1');work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    scope.clear(c); config2=scope.configure(c,['calc.py','check.py'])
    assert config2['id']!=cfg['id']
    work.report(c,'alpha','T1','same files, new approval',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'
