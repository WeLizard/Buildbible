"""Returning an accepted prerequisite cannot leave the route falsely complete."""
from buildbible.onboarding import changes, route
from test_route import project, rail


def test_reopening_accepted_ancestor_breaks_completion_without_erasing_other_decisions(project):
    _,c=project
    rail(c,with_middle=True)
    route.set_route(c,'owner','Synthetic route',['custom'])
    accepted={}
    for name in ('first','middle','finish'):
        ident=f'custom:{name}'
        result=route.submit_stage(c,'owner',ident,'Completed')
        changes.record_owner_event(c,'accept',route.stage_target(ident),'Accepted',ref=result['id'],require_current_result=True)
        accepted[ident]=result['id']
    assert route.route_state(c)['done']
    first='custom:first';middle='custom:middle';finish='custom:finish'
    changes.record_owner_event(c,'return',route.stage_target(first),'Needs correction',ref=accepted[first],require_current_result=True)
    state=route.route_state(c)
    assert not state['done'] and state['status']=='active'
    stages={s['id']:s for s in state['stages']}
    assert stages[first]['status']=='in_work'
    assert stages[middle]['blocked_by']==[first] and stages[finish]['blocked_by']==[middle]
    for ident in (middle,finish):
        assert stages[ident]['work']['decision']['kind']=='accept'
        assert stages[ident]['work']['result']['id']==accepted[ident]
    assert set(state['accepted'])=={middle,finish}  # historical owner decisions remain visible
    assert state['effective_accepted']==[]
    new=route.submit_stage(c,'owner',first,'Corrected')
    changes.record_owner_event(c,'accept',route.stage_target(first),'Accepted new result',ref=new['id'],require_current_result=True)
    final=route.route_state(c)
    assert final['done'] and set(final['effective_accepted'])=={first,middle,finish}
