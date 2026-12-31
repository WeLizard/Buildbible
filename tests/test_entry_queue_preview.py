"""Entry distinguishes journal from source edits not imported yet."""
import asyncio
import pytest
from buildbible.onboarding import changes as ch
from buildbible.onboarding.agent_entry import project_entry
from test_manual_work import _connected
from test_mcp_server import _session_run, _text


def test_read_only_entry_previews_unjournaled_edits_without_import(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    ch.detect_queue_changes(c)
    snap=c/'events'/'queue_snapshot.json'
    old=snap.read_bytes(); journal=ch.read_events(c)
    p=product/'TASKS.md';p.write_text(p.read_text(encoding='utf-8')+'- [ ] **T2 Candidate.**\n',encoding='utf-8')
    entry=project_entry(c,'claude')
    assert entry['pending']['count']==0
    assert entry['pending']['queue_delta']['status']=='known'
    assert entry['pending']['queue_delta']['unjournaled_count']==1
    assert entry['next_action']['tool']=='pending_changes'
    assert snap.read_bytes()==old and ch.read_events(c)==journal
    ch.detect_queue_changes(c)
    entry=project_entry(c,'claude')
    assert entry['pending']['count']==1 and entry['pending']['queue_delta']['unjournaled_count']==0


def test_preview_does_not_count_already_journaled_event_after_snapshot_crash(tmp_path,monkeypatch):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    ch.detect_queue_changes(c)
    p=product/'TASKS.md';p.write_text(p.read_text(encoding='utf-8')+'- [ ] **T2 Candidate.**\n',encoding='utf-8')
    original=ch._write_json
    def fail_snapshot(path,data):
        if path.name=='queue_snapshot.json':
            raise OSError('synthetic crash')
        return original(path,data)
    monkeypatch.setattr(ch,'_write_json',fail_snapshot)
    with pytest.raises(OSError):ch.detect_queue_changes(c)
    monkeypatch.setattr(ch,'_write_json',original)
    entry=project_entry(c,'claude')
    delta=entry['pending']['queue_delta']
    assert delta['snapshot_delta_count']==1 and delta['unjournaled_count']==0
    assert entry['pending']['count']==1
    assert ch.detect_queue_changes(c)==[]


def test_unreadable_queue_does_not_imply_no_changes_in_mcp_or_hook(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    ch.detect_queue_changes(c)
    (product/'TASKS.md').rename(product/'queue-offline.md')
    entry=project_entry(c,'claude')
    assert entry['pending']['queue_delta']['status']=='unreadable'
    assert entry['pending']['queue_delta']['unjournaled_count'] is None
    async def steps(session):
        result=_text(await session.call_tool('pending_changes',{}))
        assert 'Canonical queue unreadable' in result
    asyncio.run(_session_run(c,steps))
    hook=ch.hook(c,'claude',{'hook_event_name':'SessionStart','session_id':'cold'})['hookSpecificOutput']['additionalContext']
    assert 'Canonical queue unreadable' in hook and 'No pending changes.' not in hook
