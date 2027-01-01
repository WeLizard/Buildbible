import os
import subprocess
import sys
from pathlib import Path

import pytest

from buildbible.onboarding import changes, claims, work
from buildbible.onboarding.claims import claim_state


@pytest.fixture(autouse=True)
def register_synthetic_product(tmp_path):
    import json
    manifest = tmp_path / ".buildbible" / "project.json"
    manifest.parent.mkdir()
    manifest.write_text(json.dumps({"sources": [{"source_id": "product", "uri_or_path": str(tmp_path)}]}),
                        encoding="utf-8")


def test_claim_idempotent_and_refuses_other_actor(tmp_path):
    a = work.take(tmp_path, "alpha", "T1")
    assert work.take(tmp_path, "alpha", "T1") == a
    with pytest.raises(ValueError, match="already held"):
        work.take(tmp_path, "beta", "T1")
    with pytest.raises(ValueError, match="already held"):
        work.record_manual_work(tmp_path, "T1", "take", "start")
    assert changes.read_events(tmp_path) == [a]
    assert claim_state([a], "T1")["holder"] == "agent:alpha"


def test_an_agent_may_sign_in_russian(tmp_path):
    """The name is what the person reads on the screen: it goes the whole way, from the task to the changes the agent has read."""
    taken = work.take(tmp_path, "аниматор", "T1")
    assert taken["by"] == "agent:аниматор"
    stop = _checkpoint(tmp_path, "аниматор", "T1", taken)
    claims.transition_claim(tmp_path, "owner", "T1", taken["id"], stop["id"], successor="agent:звуковик", reason="дальше звук")
    assert claim_state(changes.read_events(tmp_path), "T1")["holder"] == "agent:звуковик"
    asked = changes.record_owner_event(tmp_path, "note", "T1", "Шаг короче")
    assert asked["id"] in [e["id"] for e in changes.pending(tmp_path, "аниматор")]
    changes.ack(tmp_path, "аниматор", [asked["id"]], "applied")
    assert asked["id"] not in [e["id"] for e in changes.pending(tmp_path, "аниматор")]
    assert (tmp_path / "events" / "acks" / "аниматор.json").is_file()


def test_a_name_keeps_to_one_alphabet(tmp_path):
    for name in ("alphа", "клоd", "Старший художник", "../аниматор", "аниматор\n", "", "ж" * 81):  # the first two look like a name of one alphabet
        with pytest.raises(ValueError, match="Invalid agent"):
            work.take(tmp_path, name, "T1")
    assert changes.check_agent("звуковик-2.Ё") == "звуковик-2.Ё"


def test_competing_processes_one_claim(tmp_path):
    code = (
        "import sys; from pathlib import Path; "
        "from buildbible.onboarding.work import take; "
        "take(Path(sys.argv[1]), sys.argv[2], 'T1')"
    )
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    kwargs = dict(env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    a = subprocess.Popen([sys.executable, "-B", "-c", code, str(tmp_path), "alpha"], **kwargs)
    b = subprocess.Popen([sys.executable, "-B", "-c", code, str(tmp_path), "beta"], **kwargs)
    a.communicate(timeout=15)
    b.communicate(timeout=15)
    assert sorted([a.returncode, b.returncode]) == [0, 1]
    events = changes.read_events(tmp_path)
    assert len(events) == 1 and events[0]["kind"] == "take"


def test_corrupt_journal_no_append(tmp_path):
    folder = tmp_path / "events"
    folder.mkdir()
    path = folder / "events.jsonl"
    original = b'{"bad":1}\n'
    path.write_bytes(original)
    with pytest.raises(ValueError, match="damaged"):
        work.take(tmp_path, "alpha", "T1")
    assert path.read_bytes() == original


def test_result_review_return_and_cancel(tmp_path):
    a = work.take(tmp_path, "alpha", "T1")
    result = changes.record_agent_event(tmp_path, "alpha", "result", "T1", "done")
    with pytest.raises(ValueError, match="awaits owner"):
        work.take(tmp_path, "alpha", "T1")
    changes.record_owner_event(tmp_path, "return", "T1", "revise", ref=result["id"])
    assert work.take(tmp_path, "alpha", "T1") == a
    with pytest.raises(ValueError, match="already held"):
        work.take(tmp_path, "beta", "T1")
    changes.record_owner_event(tmp_path, "cancel", "T1", "stop")
    with pytest.raises(ValueError, match="cancelled"):
        work.take(tmp_path, "alpha", "T1")


def test_historical_conflict_fails_closed(tmp_path):
    changes._record(tmp_path, "agent:alpha", "take", "T1", "old")
    changes._record(tmp_path, "agent:beta", "take", "T1", "old")
    state = claim_state(changes.read_events(tmp_path), "T1")
    assert state["status"] == "conflict"
    assert state["conflicting_actors"] == ["agent:alpha", "agent:beta"]
    with pytest.raises(ValueError, match="conflict"):
        work.take(tmp_path, "alpha", "T1")


def test_a_result_the_owner_accepted_before_claims_stays_accepted(tmp_path):
    """One took it, another handed it in, the owner accepted that very result: his decision is no dispute today."""
    changes._record(tmp_path, "agent:alpha", "take", "T1", "old")
    mine = changes._record(tmp_path, "agent:alpha", "result", "T1", "first")
    result = changes._record(tmp_path, "agent:beta", "result", "T1", "second")
    changes._record(tmp_path, "agent:gamma", "accept", "T1", "not his to decide", ref=result["id"])
    changes._record(tmp_path, "owner", "accept", "T1", "of nothing", ref="e-unknown")
    assert claim_state(changes.read_events(tmp_path), "T1")["status"] == "conflict"
    changes._record(tmp_path, "owner", "accept", "T1", "good", ref=result["id"])
    state = claim_state(changes.read_events(tmp_path), "T1")
    assert (state["status"], state["holder"], state["result_id"]) == ("accepted", "agent:beta", result["id"])
    assert state["conflicting_actors"] == [] and work.work_state(changes.read_events(tmp_path))["T1"]["claim"]["status"] == "accepted"
    with pytest.raises(ValueError, match="accepted"):
        work.take(tmp_path, "alpha", "T1")
    changes.record_owner_event(tmp_path, "return", "T1", "once more", ref=result["id"])
    assert claim_state(changes.read_events(tmp_path), "T1")["holder"] == "agent:beta" and mine["id"] != result["id"]


def test_a_dispute_is_not_settled_by_accepting_one_side_now(tmp_path):
    changes._record(tmp_path, "agent:alpha", "take", "T1", "old")
    result = changes._record(tmp_path, "agent:beta", "result", "T1", "late")
    with pytest.raises(ValueError, match="conflict"):
        changes.record_owner_event(tmp_path, "accept", "T1", "ok", ref=result["id"])
    assert claim_state(changes.read_events(tmp_path), "T1")["status"] == "conflict"


def test_return_of_legacy_result_without_take_creates_claim_once(tmp_path):
    result = changes.record_agent_event(tmp_path, "alpha", "result", "T1", "old")
    changes.record_owner_event(tmp_path, "return", "T1", "revise", ref=result["id"])
    a = work.take(tmp_path, "alpha", "T1")
    assert work.take(tmp_path, "alpha", "T1") == a
    assert len(changes.read_events(tmp_path)) == 3


def test_checkpoint_compare_and_swap_and_retry(tmp_path):
    from buildbible.onboarding.claims import save_checkpoint
    a = work.take(tmp_path, "alpha", "T1")
    one = save_checkpoint(tmp_path, "agent:alpha", "T1", a["id"], "run test", "edited", "abc")
    assert save_checkpoint(tmp_path, "agent:alpha", "T1", a["id"], "run test", "edited", "abc") == one
    with pytest.raises(ValueError, match="checkpoint changed"):
        save_checkpoint(tmp_path, "agent:alpha", "T1", a["id"], "other", "different", "abc")
    with pytest.raises(ValueError, match="actor must match"):
        save_checkpoint(tmp_path, "agent:beta", "T1", a["id"], "run test", "edited", "abc")
    two = save_checkpoint(tmp_path, "agent:alpha", "T1", a["id"], "report", "tests passed", "def", one["id"])
    assert claim_state(changes.read_events(tmp_path), "T1")["checkpoint"] == two
    with pytest.raises(ValueError, match="checkpoint changed"):
        save_checkpoint(tmp_path, "agent:alpha", "T1", a["id"], "stale", "edited", "abc", one["id"])
    changes.record_owner_event(tmp_path, "cancel", "T1", "stop")
    with pytest.raises(ValueError, match="actor must match"):
        save_checkpoint(tmp_path, "agent:alpha", "T1", a["id"], "report", "done", "def", two["id"])


def test_checkpoint_cli_and_status(tmp_path, capsys):
    import json
    from buildbible.cli import main
    a = work.take(tmp_path, "alpha", "T1")
    args = [str(tmp_path), "T1", "--agent", "alpha"]
    assert main(["checkpoint", *args, "--claim-id", a["id"], "--next-step", "check",
                 "--summary", "edited", "--revision", "abc"]) == 0
    event = json.loads(capsys.readouterr().out)
    assert main(["task-status", *args]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["claim"]["checkpoint"] == event


def _checkpoint(companion, agent, task, claim, next_step="continue"):
    from buildbible.onboarding.claims import save_checkpoint
    return save_checkpoint(companion, f"agent:{agent}", task, claim["id"],
                           next_step, "saved", "rev-1")


def _handoff(companion, task, claim, checkpoint, successor):
    from buildbible.onboarding.claims import transition_claim
    return transition_claim(companion, "owner", task, claim["id"], checkpoint["id"],
                            successor=f"agent:{successor}", reason="owner transfer")


def test_handoff_late_result_does_not_replace_accepted_result(tmp_path):
    a = work.take(tmp_path, "alpha", "T1")
    acp = _checkpoint(tmp_path, "alpha", "T1", a)
    b = _handoff(tmp_path, "T1", a, acp, "beta")
    assert _handoff(tmp_path, "T1", a, acp, "beta") == b
    state = claim_state(changes.read_events(tmp_path), "T1")
    assert state["claim_id"] == b["id"] and state["resume_from"] == acp
    assert work.take(tmp_path, "beta", "T1")["id"] == b["id"]
    bcp = _checkpoint(tmp_path, "beta", "T1", b)
    result = work.report(tmp_path, "beta", "T1", "done", cwd=tmp_path, claim_id=b["id"])
    changes.record_owner_event(tmp_path, "accept", "T1", "accepted", ref=result["id"])
    before = changes.read_events(tmp_path)
    with pytest.raises(ValueError):
        _checkpoint(tmp_path, "alpha", "T1", a)
    with pytest.raises(ValueError):
        work.report(tmp_path, "alpha", "T1", "late", cwd=tmp_path, claim_id=a["id"])
    assert changes.read_events(tmp_path) == before
    # Even raw historical events from a stale old client must not reset B's decision.
    changes._record(tmp_path, "agent:alpha", "result", "T1", "old client", claim_id=a["id"])
    changes._record(tmp_path, "agent:alpha", "take", "T1", "old client take")
    observed = work.work_state(changes.read_events(tmp_path))["T1"]
    assert observed["claim"]["checkpoint"] == bcp and observed["claim"]["status"] == "accepted"
    assert observed["result"]["id"] == result["id"] and observed["decision"]["kind"] == "accept"
    assert observed["agent"] == "beta"


def test_handoff_back_to_same_name_requires_new_generation(tmp_path):
    a = work.take(tmp_path, "alpha", "T1")
    acp = _checkpoint(tmp_path, "alpha", "T1", a)
    b = _handoff(tmp_path, "T1", a, acp, "beta")
    bcp = _checkpoint(tmp_path, "beta", "T1", b)
    a2 = _handoff(tmp_path, "T1", b, bcp, "alpha")
    assert a2["id"] != a["id"]
    _checkpoint(tmp_path, "alpha", "T1", a2)
    for stale in (a["id"], None):
        with pytest.raises(ValueError, match="assignment changed|claim_id required"):
            work.report(tmp_path, "alpha", "T1", "old", cwd=tmp_path, claim_id=stale)
    with pytest.raises(ValueError):
        _checkpoint(tmp_path, "alpha", "T1", a)
    changes.record_owner_event(tmp_path, "cancel", "T1", "stop")
    with pytest.raises(ValueError, match="cancelled"):
        work.report(tmp_path, "alpha", "T1", "late", cwd=tmp_path, claim_id=a2["id"])
    with pytest.raises(ValueError):
        _checkpoint(tmp_path, "alpha", "T1", a2)


def test_release_is_self_only_and_retake_preserves_resume(tmp_path):
    from buildbible.onboarding.claims import transition_claim
    a = work.take(tmp_path, "alpha", "T1")
    acp = _checkpoint(tmp_path, "alpha", "T1", a)
    with pytest.raises(ValueError, match="Only the owner"):
        transition_claim(tmp_path, "agent:alpha", "T1", a["id"], acp["id"],
                         successor="agent:beta", reason="no")
    with pytest.raises(ValueError, match="current holder"):
        transition_claim(tmp_path, "agent:beta", "T1", a["id"], acp["id"], reason="no")
    r = transition_claim(tmp_path, "agent:alpha", "T1", a["id"], acp["id"], reason="paused")
    assert transition_claim(tmp_path, "agent:alpha", "T1", a["id"], acp["id"], reason="paused") == r
    with pytest.raises(ValueError):
        work.report(tmp_path, "alpha", "T1", "late", cwd=tmp_path, claim_id=a["id"])
    b = work.take(tmp_path, "beta", "T1")
    state = claim_state(changes.read_events(tmp_path), "T1")
    assert state["claim_id"] == b["id"] and state["resume_from"] == acp
    assert state["checkpoint"] is None and state["generation_required"] is True


def test_running_check_rejected_if_handoff_occurs_before_result(tmp_path, monkeypatch):
    a = work.take(tmp_path, "alpha", "T1")
    acp = _checkpoint(tmp_path, "alpha", "T1", a)
    monkeypatch.setattr(work.approved_checks, "resolve", lambda *args: {"argv": ["fake"], "id": "test"})
    monkeypatch.setattr(work.approved_checks, "checked_cwd", lambda *args: tmp_path)
    monkeypatch.setattr(work, "code_state", lambda *args: {"head": "abc", "known": True, "changes": None})
    def execute(*args):
        _handoff(tmp_path, "T1", a, acp, "beta")
        return 0, b"old checks", b""
    monkeypatch.setattr(work, "_execute", execute)
    with pytest.raises(ValueError, match="assignment changed"):
        work.run_check(tmp_path, "alpha", "T1", "test", claim_id=a["id"])
    assert not [e for e in changes.read_events(tmp_path) if e["kind"] == "evidence"]


def test_owner_recovery_missing_checkpoint_is_versioned_and_never_invents_one(tmp_path):
    from buildbible.onboarding.claims import recover_claim
    a = work.take(tmp_path, "alpha", "T1")
    seen = claim_state(changes.read_events(tmp_path), "T1")["version"]
    with pytest.raises(ValueError, match="Confirm"):
        recover_claim(tmp_path, "T1", seen, "stopped", successor="agent:beta")
    changes.record_owner_event(tmp_path, "note", "T1", "later change")
    with pytest.raises(ValueError, match="task changed"):
        recover_claim(tmp_path, "T1", seen, "stopped", successor="agent:beta", confirm_stopped=True)
    latest = claim_state(changes.read_events(tmp_path), "T1")["version"]
    b = recover_claim(tmp_path, "T1", latest, "checked old process stopped", successor="agent:beta",
                      confirm_stopped=True)
    assert recover_claim(tmp_path, "T1", latest, "checked old process stopped", successor="agent:beta",
                         confirm_stopped=True) == b
    state = claim_state(changes.read_events(tmp_path), "T1")
    assert state["claim_id"] == b["id"] and state["holder"] == "agent:beta"
    assert state["checkpoint"] is None and state["resume_from"] is None
    assert state["recovery"]["checkpoint_unknown"]
    with pytest.raises(ValueError):
        work.report(tmp_path, "alpha", "T1", "late", cwd=tmp_path, claim_id=a["id"])
    cp = _checkpoint(tmp_path, "beta", "T1", b)
    assert claim_state(changes.read_events(tmp_path), "T1")["checkpoint"] == cp


def test_recover_conflicting_legacy_history_then_claim_is_fenced(tmp_path):
    from buildbible.onboarding.claims import recover_claim
    a = changes._record(tmp_path, "agent:alpha", "take", "T1", "legacy")
    changes._record(tmp_path, "agent:beta", "take", "T1", "legacy")
    seen = claim_state(changes.read_events(tmp_path), "T1")
    assert seen["status"] == "conflict"
    r = recover_claim(tmp_path, "T1", seen["version"], "both old processes stopped", confirm_stopped=True)
    state = claim_state(changes.read_events(tmp_path), "T1")
    assert state["status"] == "free" and state["last_claim_id"] == r["id"]
    a2 = work.take(tmp_path, "alpha", "T1")
    assert a2["id"] != a["id"]
    with pytest.raises(ValueError, match="assignment changed"):
        work.report(tmp_path, "alpha", "T1", "old", cwd=tmp_path, claim_id=a["id"])
    assert work.work_state(changes.read_events(tmp_path))["T1"]["agent"] == "alpha"
    assert claim_state(changes.read_events(tmp_path), "T1")["checkpoint"] is None


def test_recovery_refuses_valid_checkpoint_and_after_cancel(tmp_path):
    from buildbible.onboarding.claims import recover_claim
    a = work.take(tmp_path, "alpha", "T1")
    cp = _checkpoint(tmp_path, "alpha", "T1", a)
    with pytest.raises(ValueError, match="normal review or handoff"):
        recover_claim(tmp_path, "T1", cp["id"], "no", confirm_stopped=True)
    stop = changes.record_owner_event(tmp_path, "cancel", "T1", "stop")
    with pytest.raises(ValueError, match="normal review or handoff"):
        recover_claim(tmp_path, "T1", stop["id"], "no", confirm_stopped=True)


def test_late_accept_after_cancel_is_not_a_decision(tmp_path):
    a = work.take(tmp_path, "alpha", "T1")
    result = work.report(tmp_path, "alpha", "T1", "done", cwd=tmp_path, claim_id=a["id"])
    changes.record_owner_event(tmp_path, "cancel", "T1", "stop")
    with pytest.raises(ValueError, match="cancelled"):
        changes.record_owner_event(tmp_path, "accept", "T1", "stale UI", ref=result["id"])
    changes._record(tmp_path, "owner", "accept", "T1", "old client", ref=result["id"])
    state = work.work_state(changes.read_events(tmp_path))["T1"]
    assert state["claim"]["status"] == "cancelled" and state["decision"] is None
