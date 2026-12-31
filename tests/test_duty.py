"""The agent on duty (docs/plan/ALWAYS_ON.md): inbox, timers, memory, permissions, outbox, and the worker.

The pure parts are driven with a fixed clock and fake starters; one test goes end to end with the fake
headless client of test_agent_runs: a note from the owner -> the Studio's pass starts the agent -> the next
pass closes the event from the finished run.
"""
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from buildbible.onboarding import changes, duty, runs
from buildbible.onboarding.attention import attention
from test_agent_runs import studio  # noqa: F401  (fixture)

T0 = datetime(2026, 11, 16, 8, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _own_state(tmp_path, monkeypatch):
    """The header's switch lives in the state folder: never the owner's real one."""
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state-dir"))


@pytest.fixture
def comp(tmp_path):
    c = tmp_path / "companion"
    (c / ".buildbible").mkdir(parents=True)
    (c / ".buildbible" / "project.json").write_text("{}", encoding="utf-8")
    return c


def _write_settings(c, **values):
    """Settings without the catalog check (the pure tests use a runner id that only they know)."""
    s = dict(duty.DEFAULTS)
    s.update(values)
    changes._write_json(c / "duty" / "settings.json", s)


# ---- Inbox --------------------------------------------------------------------------------------------

def test_an_event_is_posted_once_per_key_and_the_queue_is_bounded(comp):
    a = duty.post(comp, "owner", "Посмотри сборку", dedupe="k1", now=T0)
    b = duty.post(comp, "owner", "Посмотри сборку ещё раз", dedupe="k1", now=T0)
    assert a["id"] == b["id"] and len(duty.inbox(comp)) == 1
    with pytest.raises(ValueError):
        duty.post(comp, "someone", "x")
    with pytest.raises(ValueError):
        duty.post(comp, "owner", "   ")
    for n in range(duty.MAX_PENDING - 1):
        duty.post(comp, "owner", f"e{n}")
    with pytest.raises(ValueError, match="очереди"):
        duty.post(comp, "owner", "one too many")


def test_one_worker_at_a_time_and_a_vanished_worker_gives_the_events_back(comp):
    duty.post(comp, "owner", "Раз", now=T0)
    duty.post(comp, "owner", "Два", now=T0)
    taken = duty.take(comp, "window:claude", lambda p: p, now=T0)
    assert len(taken) == 2, "waiting events are taken together"
    assert len(duty.take(comp, "window:claude", lambda p: p, now=T0)) == 2
    with pytest.raises(duty.Busy):
        duty.take(comp, "window:codex", lambda p: p, now=T0 + timedelta(minutes=10))
    with pytest.raises(ValueError, match="не у тебя"):
        duty.finish(comp, [taken[0]["id"]], "window:codex")
    # The worker took them and disappeared: after the lease they are back and counted as a failed attempt.
    again = duty.take(comp, "window:codex", lambda p: p, now=T0 + duty.WINDOW_LEASE + timedelta(minutes=1))
    assert {e["id"] for e in again} == {e["id"] for e in taken} and all(e["attempts"] == 1 for e in again)
    done = duty.finish(comp, [e["id"] for e in again], "window:codex", "сделано")
    assert all(e["status"] == "done" and e["summary"] == "сделано" for e in done)


def test_after_three_failures_an_event_stays_failed_for_the_owner(comp):
    ev = duty.post(comp, "owner", "Не выходит", now=T0)
    for n in range(duty.MAX_ATTEMPTS):
        duty.take(comp, "w", lambda p: p, now=T0)
        duty.release(comp, [ev["id"]], "w", f"ошибка {n}")
    row = next(e for e in duty.inbox(comp) if e["id"] == ev["id"])
    assert row["status"] == "failed" and row["error"] == "ошибка 2"
    assert [i["at"] for i in attention(comp)["items"] if i["kind"] == "duty_failed"] == [row["finished_at"]]
    duty.dismiss(comp, ev["id"])
    assert not any(i["kind"] == "duty_failed" for i in attention(comp)["items"])


# ---- Timers -------------------------------------------------------------------------------------------

def test_repeat_specs_and_their_next_time():
    assert duty.parse_repeat(" Daily 9:05 ") == "daily 9:05"
    for bad in ("daily 25:00", "every 5m", "hourly", "weekly xyz 09:00", "every 0h"):
        with pytest.raises(ValueError):
            duty.parse_repeat(bad)
    after = T0
    nxt = duty.next_due("every 3h", after)
    assert nxt == after + timedelta(hours=3)
    daily = duty.next_due("daily 09:00", after)
    assert daily > after and daily - after <= timedelta(days=1)
    assert daily.astimezone().strftime("%H:%M") == "09:00"
    weekly = duty.next_due("weekly mon 09:00", after)
    assert weekly.astimezone().weekday() == 0 and timedelta(0) < weekly - after <= timedelta(days=7)
    assert "каждый день" in duty.describe_repeat("daily 09:00")


def test_a_missed_schedule_fires_once_and_a_reminder_closes(comp):
    sched = duty.add_timer(comp, "owner", "Утренний обзор", repeat="every 1h", now=T0)
    once = duty.add_timer(comp, "owner", "Посмотреть рендер", at=T0 + timedelta(minutes=30), now=T0)
    assert duty.fire_due(comp, T0 + timedelta(minutes=10)) == []
    # The Studio was closed for five hours: the hourly schedule fires once, not five times.
    late = T0 + timedelta(hours=5, minutes=1)
    fired = duty.fire_due(comp, late)
    assert sorted(e["text"] for e in fired) == ["Посмотреть рендер", "Утренний обзор"]
    assert duty.fire_due(comp, late) == [], "fired once per due time"
    rows = {t["id"]: t for t in duty._timers(comp)}
    assert rows[once["id"]]["status"] == "done"
    assert duty._parse_time(rows[sched["id"]]["due_at"]) == late + timedelta(hours=1)
    kinds = {e["kind"] for e in duty.inbox(comp)}
    assert kinds == {"timer"}


def test_an_agent_sets_itself_reminders_only_within_limits(comp):
    with pytest.raises(ValueError, match="владелец"):
        duty.add_timer(comp, "agent:claude", "каждый час", repeat="every 1h", now=T0)
    with pytest.raises(ValueError, match="5 минут"):
        duty.add_timer(comp, "agent:claude", "скоро", at=T0 + timedelta(minutes=1), now=T0)
    with pytest.raises(ValueError, match="30 дней"):
        duty.add_timer(comp, "agent:claude", "нескоро", at=T0 + timedelta(days=40), now=T0)
    mine = [duty.add_timer(comp, "agent:claude", f"проверка {n}", at=T0 + timedelta(hours=1 + n), now=T0)
            for n in range(duty.MAX_AGENT_TIMERS)]
    with pytest.raises(ValueError, match="напоминаний"):
        duty.add_timer(comp, "agent:claude", "ещё", at=T0 + timedelta(hours=9), now=T0)
    with pytest.raises(ValueError, match="только свои"):
        duty.cancel_timer(comp, mine[0]["id"], "agent:codex")
    duty.cancel_timer(comp, mine[0]["id"], "agent:claude")
    assert any(e["kind"] == "duty_follow_up_set" for e in changes.read_events(comp)), "the owner sees it"
    fired = duty.fire_due(comp, T0 + timedelta(hours=2, minutes=1))
    assert [e["kind"] for e in fired] == ["follow_up"] and fired[0]["source"] == "agent:claude"


# ---- Memory and outbox --------------------------------------------------------------------------------

def test_memory_holds_instructions_and_the_agents_notes(comp):
    duty.set_instructions(comp, "Отвечай коротко.\nНе трогай папку art/.")
    assert duty.instructions(comp).startswith("Отвечай коротко")
    duty.write_note(comp, "owner-style", "# Как он работает\nЛюбит таблицы.")
    duty.write_note(comp, "progress-t1", "Шаг 2 из 5")
    assert [(n["name"], n["title"]) for n in duty.notes(comp)] == [("owner-style", "Как он работает"),
                                                                   ("progress-t1", "Шаг 2 из 5")]
    for bad in ("../x", "Bad Name", ""):
        with pytest.raises(ValueError):
            duty.write_note(comp, bad, "x")
    with pytest.raises(ValueError):
        duty.write_note(comp, "big", "x" * (duty.NOTE_LIMIT + 1))
    duty.write_note(comp, "progress-t1", "")
    assert [n["name"] for n in duty.notes(comp)] == ["owner-style"]
    lines = "\n".join(duty.wake_lines(comp, [duty.post(comp, "owner", "Проверь сборку", now=T0)]))
    assert "Проверь сборку" in lines and "Не трогай папку art/" in lines and "owner-style: Как он работает" in lines


def test_messages_to_the_owner_are_limited_and_wait_until_read(comp):
    _write_settings(comp, max_reports_per_day=2)
    a = duty.report(comp, "claude", "Сборка упала на шаге упаковки")
    duty.report(comp, "claude", "Второе")
    with pytest.raises(ValueError, match="предел 2"):
        duty.report(comp, "claude", "Третье")
    items = [i for i in attention(comp)["items"] if i["kind"] == "duty_report"]
    assert len(items) == 2 and items[-1]["text"] == "Сборка упала на шаге упаковки" and items[-1]["at"] == a["at"]
    duty.mark_read(comp, a["id"])
    with pytest.raises(ValueError):
        duty.mark_read(comp, a["id"])
    assert [i["target"] for i in attention(comp)["items"] if i["kind"] == "duty_report"] != [a["id"]]


# ---- The Studio worker with fakes ---------------------------------------------------------------------

class Fakes:
    def __init__(self):
        self.started, self.followed, self.status, self.alive = [], [], {}, set()

    def start(self, companion, runner, kind, item, note, allow_edits, prompt=None, title=None):
        rid = f"r-20261116-080000-{len(self.started):06x}"
        self.started.append({"runner": runner, "kind": kind, "prompt": prompt, "title": title, "edits": allow_edits})
        self.alive.add(rid)
        return {"id": rid, "status": "running"}

    def follow(self, companion, run_id, text, allow_edits=None, question=None):
        rid = f"r-20261116-090000-{len(self.followed):06x}"
        self.followed.append({"of": run_id, "text": text, "question": question, "edits": allow_edits})
        self.alive.add(rid)
        return {"id": rid, "status": "running"}

    def end(self, rid, status="finished", **extra):
        self.alive.discard(rid)
        self.status[rid] = {"status": status, **extra}

    def kw(self):
        return dict(start=self.start, follow=self.follow, load_summary=lambda c, r: self.status[r],
                    run_alive=lambda c, r: r in self.alive, busy=lambda c: bool(self.alive))


def test_the_studio_wakes_the_agent_with_all_waiting_events_and_closes_them_from_the_run(comp):
    f = Fakes()
    _write_settings(comp, enabled=True, worker="studio", runner="fake")
    duty.set_instructions(comp, "Пиши по-русски.")
    duty.post(comp, "owner", "Посмотри, почему упала сборка", now=T0)
    duty.post(comp, "owner", "И обнови описание", now=T0)
    from unittest import mock
    with mock.patch("buildbible.onboarding.runs.build_prompt", lambda c, item, n, e, p: "\n".join(item["lines"])), \
            mock.patch.object(changes, "source_path", lambda c, s: Path(c)):
        out = duty.tick(comp, now=T0, **f.kw())
        assert out["started"] and len(f.started) == 1
        assert f.started[0]["kind"] == "duty" and f.started[0]["edits"] is False
        prompt = f.started[0]["prompt"]
        assert "почему упала сборка" in prompt and "обнови описание" in prompt and "Пиши по-русски." in prompt
        assert duty.tick(comp, now=T0, **f.kw())["waiting"] == "agent_running"
        f.end(out["started"], result="Нашла: не хватает файла.")
        duty.tick(comp, now=T0 + timedelta(seconds=20), **f.kw())
    rows = duty.inbox(comp)
    assert all(e["status"] == "done" and e["summary"] == "Нашла: не хватает файла." for e in rows)


def test_a_signed_out_program_pauses_the_duty_instead_of_retrying_every_pass(comp):
    f = Fakes()
    _write_settings(comp, enabled=True, worker="studio", runner="fake")
    ev = duty.post(comp, "owner", "Сделай обзор", now=T0)
    from unittest import mock
    with mock.patch("buildbible.onboarding.runs.build_prompt", lambda *a: "p"), \
            mock.patch.object(changes, "source_path", lambda c, s: Path(c)):
        rid = duty.tick(comp, now=T0, **f.kw())["started"]
        f.end(rid, "failed", error="Failed to authenticate: OAuth session expired")
        out = duty.tick(comp, now=T0 + timedelta(seconds=20), **f.kw())
    assert out["started"] is None and len(f.started) == 1
    row = next(e for e in duty.inbox(comp) if e["id"] == ev["id"])
    assert row["status"] == "pending" and row["attempts"] == 0, "a sign-in failure is not the event's fault"
    paused = duty.settings(comp)["paused"]
    assert [i["at"] for i in attention(comp)["items"] if i["kind"] == "duty_paused"] == [paused["at"]] != [None]


def test_the_daily_limit_of_runs_holds_new_work_but_not_the_owners_answers(comp):
    f = Fakes()
    _write_settings(comp, enabled=True, worker="studio", runner="fake", max_runs_per_day=1)
    from unittest import mock
    with mock.patch("buildbible.onboarding.runs.build_prompt", lambda *a: "p"), \
            mock.patch.object(changes, "source_path", lambda c, s: Path(c)):
        duty.post(comp, "owner", "Первое", now=T0)
        rid = duty.tick(comp, now=T0, **f.kw())["started"]
        f.end(rid)
        duty.post(comp, "owner", "Второе", now=T0)
        assert duty.tick(comp, now=T0 + timedelta(minutes=1), **f.kw())["waiting"] == "daily_limit"
        duty.post(comp, "owner", "Для учителей", kind="answer", resume_run="r-20261116-070000-aaaaaa",
                  question="Для кого?", now=T0)
        out = duty.tick(comp, now=T0 + timedelta(minutes=2), **f.kw())
    assert out["started"] and f.followed == [{"of": "r-20261116-070000-aaaaaa", "text": "Для учителей",
                                              "question": "Для кого?", "edits": None}]


def test_answers_continue_their_conversation_even_with_the_duty_off(comp):
    f = Fakes()
    duty.post(comp, "owner", "Записка", now=T0)  # duty is off: a note waits
    duty.post(comp, "owner", "Да", kind="answer", resume_run="r-20261116-070000-bbbbbb", question="Можно?", now=T0)
    out = duty.tick(comp, now=T0, **f.kw())
    assert out["started"] and len(f.followed) == 1 and not f.started
    assert [e["status"] for e in duty.inbox(comp) if e["kind"] == "note"] == ["pending"]


def test_an_agent_in_its_own_window_takes_and_finishes(comp):
    duty.post(comp, "owner", "Глянь очередь", now=T0)
    assert duty.take_for_window(comp, "claude")["why"] == "дежурство выключено"
    _write_settings(comp, enabled=True, worker="window")
    taken = duty.take_for_window(comp, "claude")
    text = duty.render_take(comp, taken)
    assert "Глянь очередь" in text and "duty_finish" in text
    assert [e["id"] for e in duty.take_for_window(comp, "claude")["events"]] == [e["id"] for e in taken["events"]],         "the same agent asking again gets its own events back"
    duty.finish(comp, [e["id"] for e in taken["events"]], "window:claude", "ок")
    assert duty.render_take(comp, duty.take_for_window(comp, "claude")).startswith("Работы нет")
    assert "duty_take" in duty.window_task_text(comp, "Демо")


# ---- Through the Studio, end to end -------------------------------------------------------------------

def test_studio_end_to_end_a_note_wakes_the_agent_and_the_next_pass_closes_it(studio, monkeypatch):  # noqa: F811
    app, client, product, companion, pid, tmp = studio
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    base = f"/api/connected/{pid}/duty"
    assert client.get(base).json()["settings"]["worker"] is None, "nothing is chosen for the owner"
    assert client.put(f"{base}/settings", json={"enabled": True}).status_code == 422, "he picks who works"
    assert client.put(f"{base}/settings", json={"enabled": True, "worker": "studio"}).status_code == 422,         "the Studio needs an agent to start"
    ok = client.put(f"{base}/settings", json={"enabled": True, "worker": "studio", "runner": "claude_code"})
    assert ok.status_code == 200 and ok.json()["enabled"] is True
    assert client.put(f"{base}/settings", json={"worker": "cloud"}).status_code == 422
    assert client.post(f"{base}/events", json={"text": "Проверь README"}).status_code == 201
    assert client.post(f"{base}/timers", json={"text": "Утренний обзор", "repeat": "daily 09:00"}).status_code == 201
    assert client.post(f"{base}/timers", json={"text": "x", "repeat": "every 1m"}).status_code == 422
    assert client.put(f"{base}/instructions", json={"text": "Только чтение."}).json()["text"] == "Только чтение."
    started = client.post(f"{base}/tick").json()["started"]
    assert started
    deadline = time.monotonic() + 60
    while client.get(f"/api/connected/{pid}/runs/{started}").json()["run"]["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.1)
    run = client.get(f"/api/connected/{pid}/runs/{started}").json()["run"]
    assert run["kind"] == "duty" and run["allow_edits"] is False
    prompt = (companion / "runs" / started / "prompt.txt").read_text(encoding="utf-8")
    assert "Проверь README" in prompt and "Только чтение." in prompt and "duty_report" in prompt
    client.post(f"{base}/tick")
    view = client.get(base).json()
    assert [e["status"] for e in view["inbox"]] == ["done"]
    assert view["timers"][0]["when"] == "каждый день в 09:00" and view["runs_today"] == 1
    assert "duty_take" in view["window_task"]


def test_an_answer_while_the_agent_is_busy_waits_in_the_queue(studio, monkeypatch):  # noqa: F811
    app, client, product, companion, pid, tmp = studio
    first = client.post(f"/api/connected/{pid}/runs", json={"runner": "claude_code", "kind": "task", "item": "T1"}).json()
    deadline = time.monotonic() + 60
    while client.get(f"/api/connected/{pid}/runs/{first['id']}").json()["run"]["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.1)
    question = next(i for i in attention(companion)["items"] if i["kind"] == "agent_question")
    monkeypatch.setenv("FAKE_AGENT_MODE", "slow")
    busy = client.post(f"/api/connected/{pid}/runs", json={"runner": "claude_code", "kind": "free", "note": "другое"}).json()
    try:
        answered = client.post(f"/api/connected/{pid}/agent-questions/{question['target']}/answer",
                               json={"text": "Для учителей"})
        assert answered.status_code == 200, answered.text
        assert not [e for e in duty.inbox(companion) if e["kind"] == "answer"], "a plain answer queues no run"
        done = client.post(f"/api/connected/{pid}/runs/{first['id']}/continue",
                           json={"text": "Для учителей", "question_id": question["target"]})
        assert done.status_code == 201, done.text
        queued = done.json()["queued"]
        assert queued["kind"] == "answer" and queued["resume_run"] == first["id"]
        assert client.post(f"/api/connected/{pid}/duty/tick").json()["waiting"] == "agent_running"
        # The owner changes his mind while the agent is busy: the first answer leaves the queue, the new one waits.
        back = client.post(f"/api/connected/{pid}/questions/take-back", json={"events": [answered.json()["answer"]["id"]]})
        assert back.json()["done"][0]["item"]["bucket"] == "open"
        decided = client.post(f"/api/connected/{pid}/questions/decide", json={"decisions": [{"id": question["target"], "text": "Для всех"}]}).json()
        assert decided["runs"] == [{"run": first["id"], "question": question["target"], "left": 0}]
        client.post(f"/api/connected/{pid}/runs/{first['id']}/continue", json={"text": "Ответ владельца", "question_id": question["target"]})
        assert [(e["text"], e["status"]) for e in duty._inbox(companion)["events"] if e["kind"] == "answer"] == [
            ("Для учителей", "dismissed"), ("Для всех", "pending")]
    finally:
        runs.cancel(companion, busy["id"])
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    follow = client.post(f"/api/connected/{pid}/duty/tick").json()["started"]
    assert follow
    summary = json.loads((companion / "runs" / follow / "run.json").read_text(encoding="utf-8"))
    assert summary["resume_of"] == first["id"] and summary["question"] == "Для кого этот проект?" and summary["note"] == "Для всех"


def test_the_header_switch_stops_every_project_and_shows_what_waits(studio):  # noqa: F811
    app, client, product, companion, pid, tmp = studio
    assert client.get("/api/duty").json()["on"] is True, "on by default: each project's duty is off by itself"
    client.put(f"/api/connected/{pid}/duty/settings", json={"enabled": True, "worker": "window"})
    client.post(f"/api/connected/{pid}/duty/events", json={"text": "Проверь README"})
    client.post(f"/api/connected/{pid}/duty/timers", json={"text": "Обзор", "repeat": "daily 09:00"})
    off = client.put("/api/duty", json={"on": False}).json()
    assert off["on"] is False and off["on_duty"] == 1 and off["pending"] == 1 and off["next"]["text"]
    assert client.post(f"/api/connected/{pid}/duty/tick").json() == {"fired": [], "started": None, "waiting": "off"}
    assert client.put("/api/duty", json={"on": "yes"}).status_code == 422
    assert client.put("/api/duty", json={"on": True}).json()["on"] is True


# ---- The owner's task wakes the agent on duty (owner's decision 2026-12-03) ---------------------------------

def test_the_owners_task_or_task_note_wakes_the_agent_only_with_duty_on(comp):
    task = changes.record_owner_event(comp, "create", None, "Перезапусти службу")
    assert duty.wake_on_owner_event(comp, task) is None and duty.inbox(comp) == [], "duty is off: nothing wakes"
    _write_settings(comp, enabled=True, worker="studio", runner="claude_code")
    woke = duty.wake_on_owner_event(comp, task)
    assert woke["source"] == "owner" and woke["kind"] == "note" and woke["status"] == "pending"
    assert woke["text"] == f"Новая задача {task['target']}: Перезапусти службу"
    assert duty.wake_on_owner_event(comp, task)["id"] == woke["id"], "the same journal event wakes once"
    note = changes.record_owner_event(comp, "note", task["target"], "x" * 9000)
    noted = duty.wake_on_owner_event(comp, note)
    assert noted["text"].startswith(f"Записка к задаче {task['target']}: ") and len(noted["text"]) == duty.TEXT_LIMIT
    cancel = changes.record_owner_event(comp, "cancel", task["target"], "не надо")
    assert duty.wake_on_owner_event(comp, cancel) is None, "only a task or a task note wakes"
    assert duty.wake_on_owner_event(comp, {**task, "id": "e-other", "by": "agent:codex"}) is None
    for n in range(duty.MAX_PENDING - 2):
        duty.post(comp, "owner", f"e{n}")
    late = changes.record_owner_event(comp, "create", None, "Ещё одна")
    assert duty.wake_on_owner_event(comp, late) is None, "a full queue keeps the task and raises nothing"
    assert any(e["target"] == late["target"] for e in changes.read_events(comp))



def test_a_pasted_task_or_a_busy_queue_never_fails_the_owners_write(comp, monkeypatch):
    _write_settings(comp, enabled=True, worker="studio", runner="claude_code")
    pasted = changes.record_owner_event(comp, "create", None, "Строка\rвторая\x07\r\nтретья")
    assert duty.wake_on_owner_event(comp, pasted)["text"].endswith(": Строка вторая \nтретья")

    def busy(*a, **k):
        raise TimeoutError("lock")
    monkeypatch.setattr(duty, "post", busy)
    late = changes.record_owner_event(comp, "note", pasted["target"], "Ещё")
    assert duty.wake_on_owner_event(comp, late) is None, "the journal event stays; the queue error is not the owner's"


def test_the_owner_is_told_truly_whether_the_agent_on_duty_starts(comp):
    _write_settings(comp, enabled=True, worker="studio", runner="claude_code")
    assert duty.wake_note(comp).startswith("Дежурный агент разбужен")
    duty.set_master(False)
    assert "переключатель" in duty.wake_note(comp)
    duty.set_master(True)
    duty._pause(comp, "лимит")
    assert "на паузе" in duty.wake_note(comp)
    _write_settings(comp, enabled=True, worker="studio", runner=None)
    assert "не выбрана программа" in duty.wake_note(comp)
    _write_settings(comp, enabled=True, worker="window")
    assert "в своём окне" in duty.wake_note(comp)

def test_studio_a_task_written_in_the_studio_wakes_the_agent_on_duty(studio, monkeypatch):  # noqa: F811
    app, client, product, companion, pid, tmp = studio
    events = f"/api/connected/{pid}/events"
    assert client.post(events, json={"kind": "create", "text": "Сначала без дежурства"}).json()["duty_event"] is None
    base = f"/api/connected/{pid}/duty"
    assert client.put(f"{base}/settings", json={"enabled": True, "worker": "studio", "runner": "claude_code"}
                      ).status_code == 200
    made = client.post(events, json={"kind": "create", "text": "Перезапусти службу удалённого доступа"}).json()
    inbox = client.get(base).json()["inbox"]
    assert made["duty_event"] == inbox[0]["id"] and len(inbox) == 1
    assert made["duty_note"].startswith("Дежурный агент разбужен")
    assert inbox[0]["text"] == f"Новая задача {made['target']}: Перезапусти службу удалённого доступа"
    monkeypatch.setenv("FAKE_AGENT_MODE", "plain")
    started = client.post(f"{base}/tick").json()["started"]
    assert started
    deadline = time.monotonic() + 60
    while client.get(f"/api/connected/{pid}/runs/{started}").json()["run"]["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.1)
    prompt = (companion / "runs" / started / "prompt.txt").read_text(encoding="utf-8")
    assert "Перезапусти службу удалённого доступа" in prompt and made["target"] in prompt

def test_owner_window_wake_api_shows_delivery_separately(studio):
    from buildbible.onboarding import window_wake
    from buildbible.server.public_policy import pc_owner_route
    app, client, product, companion, pid, tmp = studio
    base=f"/api/connected/{pid}/duty"
    assert client.put(f"{base}/settings", json={"enabled": True,"worker":"window"}).status_code == 200
    assert client.post(f"{base}/window-wake").status_code == 422
    window_wake.bind(companion, "desktop", "buildbible-test", "Test desktop")
    assert client.post(f"{base}/events", json={"text":"test"}).status_code == 201
    result=client.post(f"{base}/window-wake")
    assert result.status_code == 202
    assert client.post(f"{base}/window-wake").json()["id"] == result.json()["id"]
    assert client.get(base).json()["window_wake"]["state"] == "pending"
    assert not pc_owner_route("POST",f"{base}/window-wake")
