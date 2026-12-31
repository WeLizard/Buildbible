"""First entry describes production kinds without crawling every thing or command."""
import sys
from buildbible.onboarding import changes, checks, conveyor, cards
from buildbible.onboarding.agent_entry import project_entry
from test_conveyor import game  # fixture
from test_manual_work import _connected


def test_entry_names_active_production_kinds_without_scanning_cards(game,monkeypatch):
    c,_=game
    spec=conveyor.active_spec(c)
    assert spec
    def forbidden(*args,**kwargs):
        raise AssertionError('first entry must not scan full conveyor/card files')
    monkeypatch.setattr(cards,'listing',forbidden)
    monkeypatch.setattr(conveyor,'state',forbidden)
    before=changes.read_events(c)
    entry=project_entry(c,'alpha')
    prod=entry['production']
    assert prod['status']=='configured'
    assert prod['kind_count']==len(spec['kinds'])
    assert 'character' in [item['id'] for item in prod['kinds']]
    assert prod['inspect_with']==['conveyor_state','find_cards']
    assert changes.read_events(c)==before


def test_entry_bounds_approved_checks_but_names_their_working_folder(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'verify').mkdir()
    for i in range(18):
        checks.approve(c,argv=[sys.executable,'-B','-c',f'print({i})'],cwd='verify')
    before=changes.read_events(c)
    entry=project_entry(c,'alpha')
    assert entry['approved_check_count']==18 and len(entry['approved_checks'])==12
    assert all(x['cwd']=='verify' for x in entry['approved_checks'])
    assert entry['approved_checks_inspect_with']=='list_checks'
    assert entry['production']['status']=='not_configured'
    assert changes.read_events(c)==before
