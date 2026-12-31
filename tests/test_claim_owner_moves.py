"""The owner's own moves on a task that an agent holds or held: back on the list, taken after a cancel, ticked done.

The same ids stand in his list, in the project's file and in the journal, also after a task was renamed.
"""
import pytest
from buildbible.onboarding import changes, documents, evidence_scope, owner_lists, work
from buildbible.onboarding.claims import claim_state, save_checkpoint
from test_manual_work import _connected


@pytest.fixture
def place(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    (product / "TASKS.md").write_text("# План\n\n- [ ] **T-1 Первая задача**\n- [ ] **T-2 Вторая задача**\n", encoding="utf-8")
    return product, companion


def _id(companion, words):
    return next(i["id"] for i in owner_lists.tasks_view(companion)["items"] if words in i["title"])


def _state(companion, task):
    return claim_state([e for e in changes.read_events(companion) if e.get("target") == task], task)


def test_taken_off_the_agent_its_late_words_are_refused_and_the_next_one_starts_afresh(place):
    product, companion = place
    task = _id(companion, "Первая")
    held = work.take(companion, "alpha", task)
    save_checkpoint(companion, "agent:alpha", task, held["id"], "начато", "дописать", "r1")
    documents.set_task_status(companion, task, "open")
    assert _state(companion, task)["status"] == "free" and _state(companion, task)["holder"] is None
    for late in (lambda: work.report(companion, "alpha", task, "готово"),
                 lambda: work.report(companion, "alpha", task, "готово", claim_id=held["id"]),
                 lambda: save_checkpoint(companion, "agent:alpha", task, held["id"], "ещё", "ещё", "r2")):
        with pytest.raises(ValueError):
            late()
    assert not [e for e in changes.read_events(companion) if e["kind"] == "result"]
    fresh = work.take(companion, "beta", task)
    assert fresh["id"] != held["id"] and _state(companion, task)["holder"] == "agent:beta"
    work.report(companion, "beta", task, "готово", claim_id=fresh["id"])
    assert _state(companion, task)["status"] == "awaiting_review"


def test_accepted_work_put_back_needs_a_new_result_and_a_new_acceptance(place):
    product, companion = place
    task = _id(companion, "Первая")
    work.take(companion, "alpha", task)
    first = work.report(companion, "alpha", task, "готово")
    changes.record_owner_event(companion, "accept", task, "", ref=first["id"])
    assert _state(companion, task)["status"] == "accepted"
    documents.set_task_status(companion, task, "open")
    row = work.work_state(changes.read_events(companion))[task]
    assert row["result"] is None and row["decision"] is None
    with pytest.raises(ValueError, match="changed since review"):  # what the Studio's button asks for
        changes.record_owner_event(companion, "accept", task, "", ref=first["id"], require_current_result=True)
    changes.record_owner_event(companion, "accept", task, "", ref=first["id"])  # an old mark in the journal decides nothing
    assert work.work_state(changes.read_events(companion))[task]["decision"] is None
    assert _state(companion, task)["status"] == "free"


def test_he_takes_a_cancelled_task_himself_and_an_agent_still_may_not(place):
    product, companion = place
    task = _id(companion, "Первая")
    held = work.take(companion, "alpha", task)
    changes.record_owner_event(companion, "cancel", task, "не нужно")
    with pytest.raises(ValueError, match="cancelled"):
        work.take(companion, "alpha", task)
    work.record_manual_work(companion, task, "take", "всё-таки сделаю")
    assert _state(companion, task)["holder"] == "owner"
    with pytest.raises(ValueError):
        work.report(companion, "alpha", task, "готово", claim_id=held["id"])
    assert not next(i for i in owner_lists.tasks_view(companion)["items"] if i["id"] == task).get("cancelled")


def test_his_tick_frees_his_own_hands_but_does_not_take_the_task_from_an_agent(place):
    product, companion = place
    mine, theirs = _id(companion, "Первая"), _id(companion, "Вторая")
    work.record_manual_work(companion, mine, "take", "делаю сам")
    held = work.take(companion, "alpha", theirs)
    for task in (mine, theirs):
        documents.set_task_status(companion, task, "done")
    assert (product / "TASKS.md").read_text(encoding="utf-8").count("[x]") == 2
    assert _state(companion, mine)["status"] == "free"
    assert _state(companion, theirs)["claim_id"] == held["id"], "the agent may still hand in what it has"


def test_a_renamed_task_is_one_task_in_his_list_and_its_tick_lands_in_the_file(tmp_path):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    tasks, label = product / "TASKS.md", "BB-AGENT-ENTRY-RESUME"
    tasks.write_text(f"- [ ] **{label} Прежнее имя.**\n", encoding="utf-8")
    changes.detect_queue_changes(companion)
    task = _id(companion, "Прежнее имя")
    work.take(companion, "alpha", task)
    tasks.write_text(f"- [ ] **{label} Новое имя.**\n", encoding="utf-8")
    assert changes.canonical_queue(companion)["items"][0]["id"] != task, "the parser alone would call it another task"
    assert _id(companion, "Новое имя") == task
    documents.set_task_status(companion, task, "done")
    assert "- [x]" in tasks.read_text(encoding="utf-8")
    assert [e["target"] for e in changes.read_events(companion) if e["kind"] == "task_done"] == [task]


def test_the_list_of_files_to_watch_is_offered_only_without_a_history(place, tmp_path_factory):
    _, companion = place
    assert evidence_scope.describe(companion)["git"] is False
    _, _, _, other, _, _ = _connected(tmp_path_factory.mktemp("with-git"), git=True)
    assert evidence_scope.describe(other) == {"status": "not_configured", "inputs": [], "git": True}


def test_a_task_gone_from_the_file_is_still_let_go(place):
    """An agent holds a task somebody cut out of the file: there is no box to tick, and the owner still frees it."""
    product, companion = place
    task = _id(companion, "Первая")
    held = work.take(companion, "alpha", task)
    (product / "TASKS.md").write_text("# План\n\n- [ ] **T-2 Вторая задача**\n", encoding="utf-8")
    with pytest.raises(documents.DocumentError, match="больше нет"):
        documents.set_task_status(companion, task, "done")
    documents.set_task_status(companion, task, "open")
    assert _state(companion, task)["status"] == "free"
    with pytest.raises(ValueError):
        work.report(companion, "alpha", task, "готово", claim_id=held["id"])
    with pytest.raises(documents.DocumentError, match="больше нет"):  # nobody holds it now: there is nothing to undo
        documents.set_task_status(companion, task, "open")
    assert (product / "TASKS.md").read_text(encoding="utf-8").count("Вторая") == 1
