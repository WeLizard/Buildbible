"""The first agent entry must never combine journal generations."""
from buildbible.onboarding import brief, changes, work
from buildbible.onboarding.agent_entry import project_entry
from test_manual_work import _connected


def test_entry_retries_when_claim_arrives_during_brief(tmp_path, monkeypatch):
    _, _, _, companion, _, _ = _connected(tmp_path, git=False)
    original = brief.build_brief
    calls = []
    def racing(*args, **kwargs):
        data = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 1:
            work.take(companion, "alpha", "T1")
        return data
    monkeypatch.setattr(brief, "build_brief", racing)
    entry = project_entry(companion, "beta", task_id="T1")
    assert len(calls) == 2  # stale route / pending / ownership read, retry once
    assert entry["queue"]["selected"]["work"]["claim"]["holder"] == "agent:alpha"
    assert entry["next_action"]["tool"] == "pending_changes"
    assert entry["journal_revision"] == changes.read_events(companion)[-1]["id"]
    assert not entry["queue"]["open_candidates"]


def test_busy_journal_fails_closed_instead_of_returning_mixed_entry(tmp_path, monkeypatch):
    _, _, _, companion, _, _ = _connected(tmp_path, git=False)
    original = brief.build_brief
    calls = []
    def racing(*args, **kwargs):
        data = original(*args, **kwargs)
        calls.append(True)
        changes.record_owner_event(companion, "note", None, "new note")
        return data
    monkeypatch.setattr(brief, "build_brief", racing)
    entry = project_entry(companion, "beta")
    assert len(calls) == 2
    assert entry["state"] == "stale"
    assert entry["queue"]["readable"] is False
    assert not entry["queue"]["open_candidates"]
    assert entry["next_action"]["tool"] == "agent_entry"



def test_pending_count_and_ownership_from_same_generation(tmp_path, monkeypatch):
    _, _, _, companion, _, _ = _connected(tmp_path, git=False)
    original = changes.pending
    calls = []
    def racing(*args, **kwargs):
        data = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 1:
            work.take(companion, "alpha", "T1")
        return data
    monkeypatch.setattr(changes, "pending", racing)
    entry = project_entry(companion, "beta", task_id="T1")
    assert len(calls) == 2
    assert entry["pending"]["count"] == len(original(companion, "beta"))
    assert entry["queue"]["selected"]["work"]["claim"]["holder"] == "agent:alpha"
    assert entry["next_action"]["tool"] == "pending_changes"
