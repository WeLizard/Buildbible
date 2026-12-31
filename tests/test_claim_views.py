"""Cross-view invariants: ownership and current evidence must not diverge."""
import pytest

from buildbible.onboarding import changes, route, work
from buildbible.onboarding.claims import save_checkpoint, transition_claim
from buildbible.onboarding.route import _stage_status
from buildbible.onboarding.brief import build_brief, render_compact
from buildbible.onboarding.timeline import timeline_view
from buildbible.onboarding.attention import attention
from test_manual_work import _connected


def test_released_stage_is_open_and_prior_evidence_does_not_count(tmp_path):
    task = "stage.software.goal"
    stage = {"id":"software:goal", "requires":[], "evidence_types":["prototype","review"]}
    a = work.take(tmp_path, "alpha", task)
    changes.record_agent_event(tmp_path, "alpha", "evidence", task, "prototype", evidence_type="prototype")
    cp = save_checkpoint(tmp_path, "agent:alpha", task, a["id"], "test", "saved", "rev")
    transition_claim(tmp_path, "agent:alpha", task, a["id"], cp["id"], reason="pause")
    row = _stage_status(stage, work.work_state(changes.read_events(tmp_path))[task], set())
    assert row["status"] == "open" and row["present_evidence_types"] == []
    b = work.take(tmp_path, "beta", task)
    changes.record_agent_event(tmp_path, "beta", "evidence", task, "review", evidence_type="review", claim_id=b["id"])
    row = _stage_status(stage, work.work_state(changes.read_events(tmp_path))[task], set())
    assert row["status"] == "in_work" and row["present_evidence_types"] == ["review"]


def test_cancelled_result_does_not_appear_as_awaiting_acceptance(tmp_path):
    _, _, _, companion, _, pid = _connected(tmp_path)
    work.take(companion, "alpha", "T1")
    work.report(companion, "alpha", "T1", "ready")
    changes.record_owner_event(companion, "cancel", "T1", "stop")
    assert not [r for r in attention(companion)["items"]
                if r.get("target") == "T1" and r["kind"] in ("failed", "acceptance")]
    state = build_brief(companion)
    assert state["work"]["T1"]["claim_status"] == "cancelled"
    assert "cancelled" in render_compact(state)
    row = next(t for t in timeline_view(companion, pid)["tasks"] if t["id"] == "T1")
    assert row["status"] == "cancelled"


def test_conflicting_legacy_claim_is_blocked_in_timeline_and_brief(tmp_path):
    _, _, _, companion, _, pid = _connected(tmp_path)
    changes._record(companion, "agent:alpha", "take", "T1", "old")
    changes._record(companion, "agent:beta", "take", "T1", "old")
    row = next(t for t in timeline_view(companion, pid)["tasks"] if t["id"] == "T1")
    assert row["status"] == "blocked" and row["work"]["claim_status"] == "conflict"
    brief = build_brief(companion)["work"]["T1"]
    assert brief["claim_status"] == "conflict" and brief["by"] is None


def test_returned_task_remains_held_in_compact_brief(tmp_path):
    _, _, _, companion, _, _ = _connected(tmp_path)
    work.take(companion, "alpha", "T1")
    result = work.report(companion, "alpha", "T1", "ready")
    changes.record_owner_event(companion, "return", "T1", "revise", ref=result["id"])
    brief = build_brief(companion)
    assert brief["work"]["T1"]["claim_status"] == "returned"
    assert brief["work"]["T1"]["by"] == "alpha"


def test_new_manual_observation_counts_only_for_current_stage_generation(tmp_path):
    _, _, _, companion, _, _ = _connected(tmp_path)
    task="stage.software.goal"
    stage={"id":"software:goal","requires":[],"evidence_types":["prototype","review"]}
    a=work.take(companion,"alpha",task)
    work.record_manual_work(companion,task,"evidence","old observation",evidence_type="prototype")
    cp=save_checkpoint(companion,"agent:alpha",task,a["id"],"next","saved","rev")
    b=transition_claim(companion,"owner",task,a["id"],cp["id"],successor="agent:beta",reason="transfer")
    work.record_manual_work(companion,task,"evidence","new observation",evidence_type="review")
    row=_stage_status(stage,work.work_state(changes.read_events(companion))[task],set())
    assert row["present_evidence_types"] == ["review"]
    assert row["work"]["manual_evidence_count"] == 2  # history remains visible
    assert row["work"]["claim"]["claim_id"] == b["id"]


def test_route_stage_cancelled_or_conflicted_is_not_submitted(tmp_path):
    stage={"id":"software:goal","requires":[],"evidence_types":[]}
    task="stage.software.goal"
    a=work.take(tmp_path,"alpha",task)
    changes.record_agent_event(tmp_path,"alpha","result",task,"ready")
    changes.record_owner_event(tmp_path,"cancel",task,"stop")
    row=_stage_status(stage,work.work_state(changes.read_events(tmp_path))[task],set())
    assert row["status"] == "cancelled"
    other="stage.software.tests"
    changes._record(tmp_path,"agent:alpha","take",other,"old")
    changes._record(tmp_path,"agent:beta","take",other,"old")
    row=_stage_status({**stage,"id":"software:tests"},work.work_state(changes.read_events(tmp_path))[other],set())
    assert row["status"] == "blocked"


def test_corrupt_journal_never_advances_queue_snapshot_or_advertises_review(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path)
    changes.detect_queue_changes(companion)
    work.take(companion, "alpha", "T1")
    work.report(companion, "alpha", "T1", "ready")
    snapshot=companion/"events"/"queue_snapshot.json"
    before_snap=snapshot.read_bytes()
    path=companion/"events"/"events.jsonl"
    with path.open("ab") as stream:
        stream.write(b'{"broken": true}\n')
    before_journal=path.read_bytes()
    (product/"TASKS.md").write_text("- [ ] **T2 New task.**\n",encoding="utf-8")
    assert changes.detect_queue_changes(companion) == []
    assert snapshot.read_bytes() == before_snap and path.read_bytes() == before_journal
    brief=build_brief(companion)
    assert brief["work_available"] is False and not brief["work"]
    assert "WORK unavailable" in render_compact(brief)
    attn=attention(companion)
    assert attn["journal_errors"] and not [i for i in attn["items"] if i["kind"] in ("failed","acceptance")]


def test_owner_can_submit_stage_after_explicit_transfer_not_before(tmp_path):
    import pytest
    from buildbible.onboarding.route import set_route, submit_stage
    _, _, _, companion, _, _ = _connected(tmp_path)
    set_route(companion,"owner","Demo",["software"])
    task="stage.software.goal"
    a=work.take(companion,"alpha",task)
    with pytest.raises(ValueError,match="assignment changed"):
        submit_stage(companion,"owner","software:goal","my result")
    cp=save_checkpoint(companion,"agent:alpha",task,a["id"],"review","saved","rev")
    owner=transition_claim(companion,"owner",task,a["id"],cp["id"],successor="owner",reason="manual review")
    with pytest.raises(ValueError,match="claim_id required"):
        submit_stage(companion,"owner","software:goal","my result")
    result=submit_stage(companion,"owner","software:goal","my result",claim_id=owner["id"])
    assert result["by"] == "owner" and result["claim_id"] == owner["id"]


def test_one_hand_in_may_name_several_kinds():
    assert work._evidence_type(" prototype , review,prototype") == "prototype,review"
    assert work.kinds_of("prototype,review") == ["prototype", "review"] and work.kinds_of(None) == []
    stage = {"id": "software:goal", "evidence_types": ["prototype", "review"]}
    route._known_kinds(stage, "prototype,review")
    for bad in ("prototype,film", "film"):
        with pytest.raises(ValueError, match="film"):
            route._known_kinds(stage, bad)
    for bad in (",", "a b", "А", ",".join(f"k{n}" for n in range(9))):
        with pytest.raises(ValueError):
            work._evidence_type(bad)
