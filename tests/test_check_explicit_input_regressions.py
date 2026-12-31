"""Explicitly invoked local check inputs must not escape evidence identity."""
import sys
import subprocess
from buildbible.onboarding import changes, checks, work, evidence_scope
from test_manual_work import _connected


def _git(product,*args):
    subprocess.run(['git','-C',str(product),'-c','user.name=test','-c','user.email=test@example.invalid',*args],
                   check=True,capture_output=True)


def test_git_ignored_explicit_script_cannot_supply_bound_evidence(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    (product/'.gitignore').write_text('check.py\n',encoding='utf-8')
    _git(product,'add','.gitignore');_git(product,'commit','-qm','ignore')
    script=product/'check.py'
    script.write_text('raise SystemExit(0)\n',encoding='utf-8')
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    ev=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert ev['exit']==0 and ev['evidence_binding']=='unknown'
    script.write_text('raise SystemExit(1)\n',encoding='utf-8')
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'


def test_new_explicit_file_outside_scope_invalidates_result_coverage(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'calc.py').write_text('pass\n',encoding='utf-8')
    (product/'check.py').write_text('import sys\nfrom pathlib import Path\nraise SystemExit(int(Path(sys.argv[1]).exists()))\n',encoding='utf-8')
    evidence_scope.configure(c,['calc.py','check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py','cfg.json'])
    a=work.take(c,'alpha','T1')
    assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==0
    (product/'cfg.json').write_text('{}',encoding='utf-8')
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    state=work.work_state(changes.read_events(c))['T1']
    assert state['verdict']=='not_checked' and state['result']['coverage_rejections']


def test_git_new_ignored_path_argument_invalidates_result_coverage(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    (product/'.gitignore').write_text('cfg.json\n',encoding='utf-8')
    (product/'check.py').write_text('import sys\nfrom pathlib import Path\nraise SystemExit(int(Path(sys.argv[1]).exists()))\n',encoding='utf-8')
    _git(product,'add','.gitignore','check.py');_git(product,'commit','-qm','verify')
    check=checks.approve(c,argv=[sys.executable,'-B','check.py','cfg.json'])
    a=work.take(c,'alpha','T1')
    assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==0
    (product/'cfg.json').write_text('{}',encoding='utf-8')
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    state=work.work_state(changes.read_events(c))['T1']
    assert state['verdict']=='not_checked' and state['result']['coverage_rejections']


def test_absent_optional_file_can_still_bind_when_absent_at_submission(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'calc.py').write_text('pass\n',encoding='utf-8')
    (product/'check.py').write_text('import sys\nfrom pathlib import Path\nraise SystemExit(int(Path(sys.argv[1]).exists()))\n',encoding='utf-8')
    evidence_scope.configure(c,['calc.py','check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py','optional'])
    a=work.take(c,'alpha','T1')
    ev=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert ev['exit']==0 and ev['evidence_binding']=='bound_at_execution'
    work.report(c,'alpha','T1','done',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='checks_passed'


def test_owner_manual_result_revalidates_current_explicit_inputs(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'check.py').write_text('import sys\nfrom pathlib import Path\nraise SystemExit(int(Path(sys.argv[1]).exists()))\n',encoding='utf-8')
    evidence_scope.configure(c,['check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py','cfg.json'])
    assert work.run_check(c,'alpha','T1',check['id'])['exit']==0
    (product/'cfg.json').write_text('{}',encoding='utf-8')
    work.record_manual_work(c,'T1','result','Result by owner')
    state=work.work_state(changes.read_events(c))['T1']
    assert state['verdict']=='not_checked' and state['result']['coverage_rejections']


def test_check_after_submission_cannot_lend_newly_covered_arguments_to_old_result(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'check.py').write_text('import sys\nfrom pathlib import Path\nraise SystemExit(int(Path(sys.argv[1]).exists()))\n',encoding='utf-8')
    evidence_scope.configure(c,['check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py','cfg.json'])
    a=work.take(c,'alpha','T1')
    cfg=product/'cfg.json';cfg.write_text('{}',encoding='utf-8')
    work.report(c,'alpha','T1','Result before check',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'
    cfg.unlink()
    assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==0
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='not_checked'
    work.report(c,'alpha','T1','New result after check',claim_id=a['id'])
    assert work.work_state(changes.read_events(c))['T1']['verdict']=='checks_passed'


def test_repeated_check_before_submission_has_no_false_late_warning(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'check.py').write_text('pass\n',encoding='utf-8')
    evidence_scope.configure(c,['check.py'])
    check=checks.approve(c,argv=[sys.executable,'-B','check.py'])
    a=work.take(c,'alpha','T1')
    for _ in range(2):
        assert work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])['exit']==0
    work.report(c,'alpha','T1','Result after repeated check',claim_id=a['id'])
    state=work.work_state(changes.read_events(c))['T1']
    assert state['verdict']=='checks_passed'
    assert 'resubmit after checks' not in state['verdict_text']
