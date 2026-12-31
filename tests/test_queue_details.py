"""Owner task requirements must reach a resumed agent even beyond preview length."""
import json
import pytest
from buildbible.onboarding import changes as ch
from buildbible.onboarding.adopt import adopt_project


def _project(tmp_path, body):
    p=tmp_path/'product'; p.mkdir()
    (p/'AGENTS.md').write_text('Queue: `TASKS.md`.\n',encoding='utf-8')
    q=p/'TASKS.md'; q.write_text(body,encoding='utf-8')
    c=tmp_path/'companion'; adopt_project(p,c,db_path=tmp_path/'bb.db')
    assert ch.detect_queue_changes(c)==[]
    return q,c


@pytest.mark.parametrize('before,after', [
    ('- [ ] **T1 Fix addition.** Complete integers.\n', '- [ ] **T1 Fix addition.** Include zero and negatives.\n'),
    ('- [ ] **T1 Fix addition.** '+ 'a'*400+' first\n', '- [ ] **T1 Fix addition.** '+'a'*400+' second\n'),
    ('- [ ] **T1 Fix addition.** Complete integers.\n  - [ ] test positive\n', '- [ ] **T1 Fix addition.** Complete integers.\n  - [ ] test zero\n'),
    ('| ID | Task | Status | Details |\n|---|---|---|---|\n| T1 | Fix addition | open | positive |\n', '| ID | Task | Status | Details |\n|---|---|---|---|\n| T1 | Fix addition | open | zero |\n'),
    ('### BG-P0-01: Fix addition\n- Status: open\n- Done when: positive\n', '### BG-P0-01: Fix addition\n- Status: open\n- Done when: zero\n'),
])
def test_detail_edits_are_reported_once_and_acknowledged(tmp_path,before,after):
    q,c=_project(tmp_path,before)
    q.write_text(after,encoding='utf-8')
    events=ch.detect_queue_changes(c)
    assert len(events)==1 and events[0]['kind']=='detail_changed'
    assert events[0]['detail_hash']!=events[0]['detail_from']
    assert 'TASKS.md:' in events[0]['text']
    assert len(events[0]['text'])<500
    assert ch.detect_queue_changes(c)==[]
    assert [e['id'] for e in ch.pending(c,'alpha')]==[events[0]['id']]
    ch.ack(c,'alpha',[events[0]['id']],'applied')
    assert ch.pending(c,'alpha')==[]


def test_legacy_snapshot_baseline_preserves_real_status_and_addition(tmp_path):
    q,c=_project(tmp_path,'- [ ] **T1 Fix addition.** old\n')
    snap=c/'events'/'queue_snapshot.json'
    data=json.loads(snap.read_text(encoding='utf-8'))
    for item in data['items'].values():
        item.pop('detail_hash',None);item.pop('detail',None)
    snap.write_text(json.dumps(data),encoding='utf-8')
    q.write_text('- [~] **T1 Fix addition.** new\n- [ ] **T2 Candidate.**\n',encoding='utf-8')
    assert sorted(e['kind'] for e in ch.detect_queue_changes(c))==['queue_added','status_changed']
    q.write_text('- [~] **T1 Fix addition.** further\n- [ ] **T2 Candidate.**\n',encoding='utf-8')
    assert [e['kind'] for e in ch.detect_queue_changes(c)]==['detail_changed']


def test_after_preview_change_during_crash_has_distinct_event_id(tmp_path,monkeypatch):
    q,c=_project(tmp_path,'- [ ] **T1 Fix addition.** '+'a'*400+' first\n')
    q.write_text('- [ ] **T1 Fix addition.** '+'a'*400+' second\n',encoding='utf-8')
    original=ch._write_json
    def fail_snapshot(path,data):
        if path.name=='queue_snapshot.json':
            raise OSError('synthetic crash')
        return original(path,data)
    monkeypatch.setattr(ch,'_write_json',fail_snapshot)
    with pytest.raises(OSError,match='synthetic crash'):
        ch.detect_queue_changes(c)
    monkeypatch.setattr(ch,'_write_json',original)
    q.write_text('- [ ] **T1 Fix addition.** '+'a'*400+' third\n',encoding='utf-8')
    ch.detect_queue_changes(c)
    rows=[e for e in ch.read_events(c) if e['kind']=='detail_changed']
    assert len(rows)==2 and len({e['id'] for e in rows})==2
    assert ch.detect_queue_changes(c)==[]



def test_detail_retry_after_line_move_does_not_duplicate(tmp_path,monkeypatch):
    q,c=_project(tmp_path,'- [ ] **T1 Fix addition.** old\n')
    q.write_text('- [ ] **T1 Fix addition.** new\n',encoding='utf-8')
    original=ch._write_json
    def fail_snapshot(path,data):
        if path.name=='queue_snapshot.json':
            raise OSError('synthetic crash')
        return original(path,data)
    monkeypatch.setattr(ch,'_write_json',fail_snapshot)
    with pytest.raises(OSError):
        ch.detect_queue_changes(c)
    monkeypatch.setattr(ch,'_write_json',original)
    q.write_text('\n- [ ] **T1 Fix addition.** new\n',encoding='utf-8')
    ch.detect_queue_changes(c)
    assert len([e for e in ch.read_events(c) if e['kind']=='detail_changed'])==1
    assert ch.detect_queue_changes(c)==[]


def test_detail_change_never_disappears_among_other_agents_events(tmp_path):
    q,c=_project(tmp_path,'- [ ] **T1 Fix addition.** old\n')
    q.write_text('- [ ] **T1 Fix addition.** new\n',encoding='utf-8')
    event=ch.detect_queue_changes(c)[0]
    noisy=[{'id':f'e-{i}', 'kind':'note','by':'agent:other','at':'2026','target':'T2','text':'noise'} for i in range(80)]
    shown=ch.render_changes([event,*noisy],'alpha',everything=False)
    assert event['id'] in shown and 'TASKS.md:1' in shown
