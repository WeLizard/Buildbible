"""Symbolic owner queue labels must not create parallel work identities."""
import pytest
from buildbible.onboarding import changes, work
from buildbible.onboarding.agent_entry import project_entry
from buildbible.onboarding.claims import save_checkpoint
from test_manual_work import _connected

LABEL = "BB-AGENT-ENTRY-RESUME"


def _queue(product, title="Agent onboarding"):
    (product / "TASKS.md").write_text(f"- [ ] **{LABEL} {title}.**\n", encoding="utf-8")


def test_literal_label_and_hash_cannot_be_taken_independently(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    row = changes.canonical_queue(companion)["items"][0]
    assert row["id"] != LABEL  # historical parser contract, not a migration
    a = work.take(companion, "alpha", row["id"])
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "beta", LABEL)
    with pytest.raises(ValueError, match="identity"):
        changes.record_agent_event(companion, "beta", "result", LABEL, "wrong")
    assert changes.read_events(companion) == [a]
    entry = project_entry(companion, "beta", task_id=LABEL)
    assert entry["queue"]["selected"]["id"] == row["id"]


def test_renamed_title_keeps_existing_claim_and_blocks_new_hash(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    changes.detect_queue_changes(companion)
    old = changes.canonical_queue(companion)["items"][0]["id"]
    a = work.take(companion, "alpha", old)
    cp = save_checkpoint(companion, "agent:alpha", old, a["id"], "next", "saved", "revision")
    _queue(product, "Renamed title")
    new = changes.canonical_queue(companion)["items"][0]["id"]
    assert old != new
    changes.detect_queue_changes(companion)  # moved snapshot; removed event preserves the old label
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "beta", new)
    assert work.take(companion, "alpha", old) == a
    entry = project_entry(companion, "alpha", task_id=LABEL)
    assert entry["queue"]["selected"]["id"] == old
    assert entry["resume"]["exact_checkpoint"]["id"] == cp["id"]
    assert not entry["queue"]["open_candidates"]


def test_existing_literal_label_claim_preserved(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    changes._record(companion, "agent:alpha", "take", LABEL, "legacy")
    row = changes.canonical_queue(companion)["items"][0]
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "beta", row["id"])
    assert work.take(companion, "alpha", LABEL)["target"] == LABEL
    assert not project_entry(companion, "beta")["queue"]["open_candidates"]


def test_ambiguous_label_does_not_silently_grant_work(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    (product / "TASKS.md").write_text(f"- [ ] **{LABEL} first.**\n- [ ] **{LABEL} second.**\n", encoding="utf-8")
    rows = changes.canonical_queue(companion)["items"]
    for key in [LABEL, *(r["id"] for r in rows)]:
        with pytest.raises(ValueError, match="identity"):
            work.take(companion, "alpha", key)
    entry = project_entry(companion, "alpha", task_id=LABEL)
    assert entry["next_action"]["tool"] == "ask_owner"
    assert not entry["queue"]["open_candidates"]



def test_take_records_label_for_rename_before_queue_snapshot(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    old = changes.canonical_queue(companion)["items"][0]["id"]
    a = work.take(companion, "alpha", old)
    assert a["queue_label"] == LABEL
    _queue(product, "Renamed title without polling")
    new = changes.canonical_queue(companion)["items"][0]["id"]
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "beta", new)
    assert project_entry(companion, "alpha", task_id=LABEL)["queue"]["selected"]["id"] == old


def test_split_legacy_history_needs_owner_and_does_not_resume(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    row = changes.canonical_queue(companion)["items"][0]
    for agent, ident in (("alpha", LABEL), ("beta", row["id"])):
        changes._record(companion, "agent:" + agent, "take", ident, "old")
    entry = project_entry(companion, "alpha")
    assert entry["next_action"]["tool"] == "ask_owner"
    assert entry["resume"]["current_claim_id"] is None
    assert not entry["queue"]["open_candidates"]
    before = changes.read_events(companion)
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "alpha", LABEL)
    assert changes.read_events(companion) == before



def test_duplicate_label_in_closed_history_blocks_open_candidate(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    (product / "TASKS.md").write_text(f"- [x] **{LABEL} earlier.**\n- [ ] **{LABEL} later.**\n", encoding="utf-8")
    entry = project_entry(companion, "alpha", task_id=LABEL)
    assert entry["next_action"]["tool"] == "ask_owner"
    assert not entry["queue"]["open_candidates"]
    row = changes.canonical_queue(companion)["items"][0]
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "alpha", row["id"])



def test_owner_cancel_cannot_target_unused_label_instead_of_active_hash(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    task = changes.canonical_queue(companion)["items"][0]["id"]
    a = work.take(companion, "alpha", task)
    with pytest.raises(ValueError, match="identity"):
        changes.record_owner_event(companion, "cancel", LABEL, "stop")
    assert changes.read_events(companion) == [a]
    changes.record_owner_event(companion, "cancel", task, "stop exact task")
    with pytest.raises(ValueError, match="cancelled"):
        work.take(companion, "alpha", task)


def test_legacy_report_without_take_stamps_symbolic_label(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    old = changes.canonical_queue(companion)["items"][0]["id"]
    report = changes.record_agent_event(companion, "alpha", "result", old, "done")
    assert report["queue_label"] == LABEL
    _queue(product, "Renamed title without polling")
    new = changes.canonical_queue(companion)["items"][0]["id"]
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "beta", new)
    assert project_entry(companion, "alpha", task_id=LABEL)["queue"]["selected"]["id"] == old


def test_owner_can_cancel_specific_historical_identity_in_split_history(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    _queue(product)
    row = changes.canonical_queue(companion)["items"][0]
    for agent, ident in (("alpha", LABEL), ("beta", row["id"])):
        changes._record(companion, "agent:" + agent, "take", ident, "old")
    # An explicit cancellation in a conflicting historical branch is allowed;
    # no automatic grant of the other branch or history rewrite is implied.
    event = changes.record_owner_event(companion, "cancel", LABEL, "stop this exact historical task")
    assert event["target"] == LABEL
    with pytest.raises(ValueError, match="identity"):
        work.take(companion, "beta", row["id"])
