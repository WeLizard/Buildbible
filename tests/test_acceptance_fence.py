"""A new write must not reopen an accepted result, even on the first claim."""
import sys
import pytest
from buildbible.onboarding import changes, checks, work
from test_manual_work import _connected


def test_first_generation_agent_cannot_check_or_resubmit_accepted_task(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=True)
    check=checks.approve(c,argv=[sys.executable,'-B','-c','print("ok")'])
    a=work.take(c,'alpha','T1')
    work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    first=work.report(c,'alpha','T1','done',claim_id=a['id'])
    changes.record_owner_event(c,'accept','T1','accepted',ref=first['id'],require_current_result=True)
    before=changes.read_events(c)
    with pytest.raises(ValueError):
        work.report(c,'alpha','T1','late attempt',claim_id=a['id'])
    with pytest.raises(ValueError):
        work.run_check(c,'alpha','T1',check['id'],claim_id=a['id'])
    assert changes.read_events(c)==before
    changes.record_owner_event(c,'return','T1','reopen explicitly',ref=first['id'],require_current_result=True)
    second=work.report(c,'alpha','T1','reworked',claim_id=a['id'])
    assert second['id']!=first['id']
    state=work.work_state(changes.read_events(c))['T1']
    assert state['claim']['status']=='awaiting_review' and state['decision'] is None
