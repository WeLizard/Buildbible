"""Do not bind a check to a different copy or omit an explicit local check file."""
import subprocess
import sys
from buildbible.onboarding import changes, checks, work, evidence_scope
from test_manual_work import _connected


def test_scope_missing_explicit_local_script_is_not_bound(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'calc.py').write_text('def add(a,b): return a+b\n',encoding='utf-8')
    (product/'check.py').write_text('from calc import add\nassert add(1,2)==3\n',encoding='utf-8')
    evidence_scope.configure(c,['calc.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    rec=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert rec['exit']==0 and rec['evidence_binding']=='unknown'
    assert 'check.py' in rec['reason']
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'


def test_same_git_commit_in_two_subdirectories_is_not_same_evidence_root(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    aroot=product/'copyA';aroot.mkdir();(aroot/'check.py').write_text('print("ok")\n',encoding='utf-8')
    def git(cwd,*args):subprocess.run(['git','-C',str(cwd),'-c','user.name=test','-c','user.email=test@example.invalid',*args],check=True,capture_output=True)
    git(aroot,'init','-q');git(aroot,'add','check.py');git(aroot,'commit','-qm','same')
    broot=product/'copyB';git(product,'clone','-q','--local',str(aroot),str(broot))
    assert work.code_state(aroot)==work.code_state(broot)  # old state identity collides
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'],cwd='copyA')
    a=work.take(c,'alpha','T1');work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    work.report(c,'alpha','T1','other copy',cwd=broot,claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'


def test_check_option_file_and_nested_cwd_are_part_of_scope(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'calc.py').write_text('pass\n',encoding='utf-8')
    nested=product/'verify';nested.mkdir()
    (nested/'check.py').write_text('import sys\nassert sys.argv[1]=="--config=cfg.json"\n',encoding='utf-8')
    (nested/'cfg.json').write_text('{}',encoding='utf-8')
    evidence_scope.configure(c,['calc.py','verify/check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py','--config=cfg.json'],cwd='verify')
    a=work.take(c,'alpha','T1')
    missing=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert missing['exit']==0 and missing['evidence_binding']=='unknown'
    assert 'verify/cfg.json' in missing['reason']
    evidence_scope.configure(c,['calc.py','verify/check.py','verify/cfg.json'])
    bound=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert bound['evidence_binding']=='bound_at_execution'
    work.report(c,'alpha','T1','checked',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='checks_passed'


def test_same_repo_from_nested_directory_shares_evidence_root(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    nested=product/'verify';nested.mkdir()
    (nested/'check.py').write_text('print("ok")\n',encoding='utf-8')
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'],cwd='verify')
    a=work.take(c,'alpha','T1')
    result=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert result['evidence_binding']=='bound_at_execution' and result['repo_root']=='.'
    work.report(c,'alpha','T1','checked',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='checks_passed'
