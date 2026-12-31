"""An approved check includes its execution folder, not merely argv text."""
import sys
import pytest
from buildbible.onboarding import changes, checks, work
from test_manual_work import _connected


def _setup(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    for name,value in [('first',1),('second',0)]:
        path=product/name;path.mkdir()
        (path/'check.py').write_text(f'raise SystemExit({value})\n',encoding='utf-8')
    argv=[sys.executable,'-B','check.py']
    a=work.take(c,'alpha','T1')
    return product,c,argv,a['id']


def test_check_id_cannot_be_reused_in_other_working_directory(tmp_path):
    product,c,argv,claim=_setup(tmp_path)
    check=checks.approve(c,argv=argv,cwd='first')
    before=changes.read_events(c)
    with pytest.raises(ValueError):
        work.run_check(c,'alpha','T1',check['id'],cwd=product/'second',claim_id=claim)
    assert changes.read_events(c)==before
    assert work.run_check(c,'alpha','T1',check['id'],cwd=product/'first',claim_id=claim)['exit']==1


def test_identical_argv_in_two_approved_folders_requires_unique_id(tmp_path):
    product,c,argv,claim=_setup(tmp_path)
    a=checks.approve(c,argv=argv,cwd='first')
    b=checks.approve(c,argv=argv,cwd='second')
    assert a['id']!=b['id']
    with pytest.raises(ValueError):
        work.run_check(c,'alpha','T1',argv,claim_id=claim)
    assert work.run_check(c,'alpha','T1',a['id'],claim_id=claim)['exit']==1
    assert work.run_check(c,'alpha','T1',b['id'],claim_id=claim)['exit']==0


def test_different_approved_checks_with_same_argv_do_not_overwrite_results(tmp_path):
    product,c,argv,claim=_setup(tmp_path)
    a=checks.approve(c,argv=argv,cwd='first')
    b=checks.approve(c,argv=argv,cwd='second')
    assert work.run_check(c,'alpha','T1',a['id'],claim_id=claim)['exit']==1
    assert work.run_check(c,'alpha','T1',b['id'],claim_id=claim)['exit']==0
    work.report(c,'alpha','T1','done',claim_id=claim)
    state=work.work_state(changes.read_events(c))['T1']
    assert state['verdict']=='checks_failed' and state['checks_on_result']==2
