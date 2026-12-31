"""Independent final-review regressions; no live projects or tools."""
import sys
import pytest
from buildbible.onboarding import changes,route,work,checks,evidence_scope,result_files
from test_manual_work import _connected
from test_check_explicit_input_regressions import _git
from test_route_studio import studio, _said  # noqa: F401


@pytest.mark.parametrize('flag',['--assume-unchanged','--skip-worktree'])
@pytest.mark.parametrize('after_check',[False,True])
def test_hidden_git_explicit_script_does_not_count_as_current_proof(tmp_path,flag,after_check):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    script=product/'check.py'
    script.write_text('pass\n',encoding='utf-8')
    _git(product,'add','check.py');_git(product,'commit','-qm','verify')
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    if not after_check:
        _git(product,'update-index',flag,'check.py')
    assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==0
    if after_check:
        _git(product,'update-index',flag,'check.py')
    script.write_text('raise SystemExit(1)\n',encoding='utf-8')
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']!='checks_passed'


def test_new_failure_cannot_leave_previously_verified_result_green(tmp_path,monkeypatch):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'check.py').write_text('import os\nraise SystemExit(int(os.getenv("BB_TEST_EXIT","0")))\n',encoding='utf-8')
    evidence_scope.configure(c,['check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    monkeypatch.setenv('BB_TEST_EXIT','0')
    assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==0
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='checks_passed'
    monkeypatch.setenv('BB_TEST_EXIT','1')
    assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==1
    assert work.work_state(changes.read_events(c))['T1']['verdict']!='checks_passed'


@pytest.mark.parametrize('verdict',['missing','contradicts','confirmed'])
def test_withdrawal_during_file_validation_rejects_all_verification_reports(studio,monkeypatch,verdict):
    _,client,_,c,pid=studio
    ids=_said(c)
    assert client.post(f'/api/connected/{pid}/route/verify-said',json={'stages':ids[:1]}).status_code==200
    target=route.stage_target(ids[0])
    original=result_files.validate_files
    raced=False
    def racing(companion,files,**kwargs):
        nonlocal raced
        result=original(companion,files,**kwargs)
        if not raced:
            raced=True
            route.decide_said_stage(c,'owner',ids[0],'withdraw','Owner changed decision')
        return result
    monkeypatch.setattr(result_files,'validate_files',racing)
    with pytest.raises(ValueError):
        route.report_said_stage(c,'checker',ids[0],verdict,'Proof',[{'path':'TASKS.md'}])
    assert not [e for e in changes.read_events(c) if e['target']==target and e['kind'] in ('result','stage_verify_report')]
