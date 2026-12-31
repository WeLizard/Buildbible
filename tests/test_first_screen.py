"""The first screen of a project (V-161): what goes on, what was made lately, and tasks the owner takes back."""
import subprocess
import threading
from datetime import datetime, timedelta, timezone

import pytest

from buildbible.onboarding import attention, changes, now, work
from buildbible.server.public_policy import owner_route, pc_owner_route
from test_documents import client, studio  # noqa: F401 - fixtures


def _commit(product, title, days_ago=0):
    at = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "--allow-empty", "-m", title],
                   cwd=product, capture_output=True, check=True, env={**__import__("os").environ, "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at})


def test_what_was_made_lately_comes_from_the_journal_and_from_git(studio):
    _commit(studio.product, "Старая работа", days_ago=now.LATELY.days + 3)
    _commit(studio.product, "Крыша перекрыта")
    studio.ask("POST", "/lists/tasks/status", json={"task": "T1", "status": "done"})
    said = studio.ask("GET", "/now")
    made = {m["title"]: m for m in said["made"]}
    assert made["Крыша перекрыта"]["kind"] == "commit" and "Старая работа" not in made
    assert made["Починить дверь"]["word"] == "задача сделана", "a task is called by its title, not by its number"
    assert said["going"] == [] and said["failed"] == []
    assert [m["at"] for m in said["made"][:1]] and said["days"] == now.LATELY.days


def test_the_same_tool_many_times_a_day_is_one_line(studio):
    for n in range(3):
        changes._record(studio.companion, "owner", "job_preview", "wall", "Плитка: готово", ref=f"j-{n}", outputs={"tile": {"file": "wall.png"}, "log": {"file": "log.txt"}})
    row, = [m for m in studio.ask("GET", "/now")["made"] if m["kind"] == "job"]
    assert row["n"] == 3 and row["title"] == "Плитка" and row["picture"] and row["view"] == "jobs/j-2/wall.png"


def test_the_first_screen_is_read_from_outside_only_through_the_owners_computer():
    assert pc_owner_route("GET", "/api/connected/p/now") and not owner_route("GET", "/api/connected/p/now")
    assert not pc_owner_route("POST", "/api/connected/p/now")


def test_a_result_that_waits_for_the_owner_is_called_by_the_name_of_the_task(studio):
    work.take(studio.companion, "helper", "T2")
    work.report(studio.companion, "helper", "T2", "Два слоя")
    item, = [i for i in attention.attention(studio.companion)["items"] if i["target"] == "T2"]
    assert item["title"] == "Покрасить забор" and item["text"] == "Два слоя"


def test_a_cancelled_task_is_seen_and_taken_back(studio):
    changes.record_owner_event(studio.companion, "cancel", "T4", "не сейчас")
    rows = lambda: {i["id"]: i for i in studio.ask("GET", "/lists/tasks")["items"]}  # noqa: E731
    assert rows()["T4"]["cancelled"]
    before = (studio.product / "TASKS.md").read_bytes()
    studio.ask("POST", "/lists/tasks/status", json={"task": "T4", "status": "open"})
    assert "cancelled" not in rows()["T4"] and (studio.product / "TASKS.md").read_bytes() == before, "the file never said it was cancelled"
    assert "T4" not in work.cancelled_tasks(changes.read_events(studio.companion))


def test_the_owner_frees_a_task_an_agent_holds(studio):
    work.take(studio.companion, "helper", "T1")
    assert work.work_state(changes.read_events(studio.companion))["T1"]["agent"] == "helper"
    studio.ask("POST", "/lists/tasks/status", json={"task": "T1", "status": "open"})
    held = work.work_state(changes.read_events(studio.companion))["T1"]
    assert held["agent"] is None and held["result"] is None
    work.take(studio.companion, "other", "T1")
    assert work.work_state(changes.read_events(studio.companion))["T1"]["agent"] == "other"


def test_a_file_someone_is_reading_is_written_a_moment_later(tmp_path):
    """Windows refuses to replace a file while it is open: the write waits it out instead of failing the work."""
    path = tmp_path / "state.json"
    changes._write_json(path, {"n": 1})
    reading, done = path.open("rb"), threading.Event()
    threading.Timer(0.15, lambda: (reading.close(), done.set())).start()
    changes._write_json(path, {"n": 2})
    assert done.wait(2) and changes._read_json(path, None) == {"n": 2}
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"], "nothing is left beside it"


def test_a_file_that_stays_closed_to_us_is_still_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(changes.time, "sleep", lambda _s: None)
    monkeypatch.setattr(changes.os, "replace", lambda *_a: (_ for _ in ()).throw(PermissionError("closed")))
    with pytest.raises(PermissionError):
        changes._write_json(tmp_path / "state.json", {})
    assert not list(tmp_path.iterdir())


def test_the_timeline_says_what_the_owner_said_of_his_task(studio):
    """A task he renamed and ticked off, and one he cancelled and took back, are not shown as they were before."""
    from buildbible.onboarding.stage_work import task_rows
    own = changes.record_owner_event(studio.companion, "create", None, "Повесить полку\n\nВ прихожей.")["target"]
    studio.ask("PUT", "/lists/records", json={"item": own, "text": "Повесить две полки"})
    studio.ask("POST", "/lists/tasks/status", json={"task": own, "status": "done"})
    changes.record_owner_event(studio.companion, "cancel", "T4", "не сейчас")
    studio.ask("POST", "/lists/tasks/status", json={"task": "T4", "status": "open"})
    rows = {r["id"]: r for r in task_rows(changes.read_events(studio.companion), changes.canonical_queue(studio.companion, include_closed=True))}
    assert (rows[own]["title"], rows[own]["status"]) == ("Повесить две полки", "done")
    assert rows["T4"]["status"] == "open"


def test_a_project_inside_a_larger_repository_shows_only_its_own_commits(studio, tmp_path):
    from buildbible.onboarding.now import _commits
    inner = studio.product / "docs"
    (studio.product / "TASKS.md").write_text("- [ ] другое\n", encoding="utf-8")
    (inner / "README.md").write_text("# Новая книга\n", encoding="utf-8")
    for path, title in (("TASKS.md", "Правка снаружи"), ("docs/README.md", "Правка внутри")):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", title, "--", path], cwd=studio.product, capture_output=True, check=True)
    project = studio.companion / ".buildbible" / "project.json"
    text = changes._read_json(project, {})
    text["sources"][0]["uri_or_path"] = str(inner)
    changes._write_json(project, text)
    titles = [c["title"] for c in _commits(studio.companion, datetime.now(timezone.utc) - timedelta(days=1))]
    assert "Правка внутри" in titles and "Правка снаружи" not in titles


def test_an_old_failure_does_not_make_every_job_be_read(tmp_path, monkeypatch):
    from buildbible.onboarding import failures
    long_ago = (datetime.now(timezone.utc) - failures.SHOWN_FOR - timedelta(days=1)).isoformat()
    events = [{"kind": "job_failed", "ref": "j-" + "0" * 24, "at": long_ago, "text": "x"}]
    events += [{"kind": "job_started", "ref": f"j-{n:024x}", "at": long_ago} for n in range(1, 40)]
    monkeypatch.setattr(failures, "_manifest", lambda *a: pytest.fail("nothing to look for"))
    assert failures.find(tmp_path, events) == []
