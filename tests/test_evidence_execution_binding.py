"""A check that changed files may not count after the old state is restored."""
from buildbible.onboarding import changes, work


def test_mutating_check_never_counts_even_if_original_state_restored(tmp_path):
    state={'head':'abc','known':True,'dirty':False,'changes':None}
    a=work.take(tmp_path,'alpha','T1')
    changes.record_agent_event(tmp_path,'alpha','evidence','T1','check changed files',evidence='ev-bad',passed=True,state=state,changed_by_check=True,command=['tool'],claim_id=a['id'])
    changes.record_agent_event(tmp_path,'alpha','result','T1','original restored',state=state,claim_id=a['id'])
    status=work.work_state(changes.read_events(tmp_path))['T1']
    assert status['verdict']=='not_checked' and status['checks_on_result']==0
    assert status['evidence'][0]['changed_by_check'] is True


def test_unknown_after_state_does_not_count_an_initially_known_check(tmp_path):
    state={'head':'abc','known':True,'dirty':False,'changes':None}
    a=work.take(tmp_path,'alpha','T1')
    changes.record_agent_event(tmp_path,'alpha','evidence','T1','state disappeared',evidence='ev-bad',passed=True,state=state,evidence_binding='unknown',command=['tool'],claim_id=a['id'])
    changes.record_agent_event(tmp_path,'alpha','result','T1','restored',state=state,claim_id=a['id'])
    status=work.work_state(changes.read_events(tmp_path))['T1']
    assert status['verdict']=='not_checked' and status['checks_on_result']==0
    assert status['evidence'][0]['evidence_binding']=='unknown'



def test_actual_check_writes_file_and_restoring_it_does_not_make_evidence_valid(tmp_path):
    import sys
    from buildbible.onboarding import checks
    from test_manual_work import _connected
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    target=product/'part.txt'; original=target.read_bytes()
    check=checks.approve(c,argv=[sys.executable,'-B','-c',"from pathlib import Path; Path('part.txt').write_text('mutated'); print('done')"])
    a=work.take(c,'alpha','T1')
    rec=work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert rec['exit']==0 and rec['evidence_binding']=='changed_during_check'
    target.write_bytes(original)
    work.report(c,'alpha','T1','restored',claim_id=a['id'])
    status=work.work_state(changes.read_events(c))['T1']
    assert status['verdict']=='not_checked' and status['checks_on_result']==0
    assert status['evidence'][0]['evidence_binding']=='changed_during_check'
