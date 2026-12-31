"""The agent on duty: an agent that wakes up by itself (docs/plan/ALWAYS_ON.md).

An "always-on" agent is asleep most of the time. It wakes on an event, does one run of work, keeps what it
learned and goes back to sleep. Around the ordinary agent loop there are five parts, all kept here, in the
companion (``duty/``), under one inter-process lock of their own:

* **inbox** (``duty/inbox.json``) — every source (the owner's note, a timer, the owner's answer to an
  agent's question) posts an event; a worker takes all waiting events at once. The inbox is the source of
  truth: an event taken by a worker that died goes back and is taken again; three failures and it stays
  ``failed`` for the owner to see. One worker per project at a time.
* **timers** (``duty/timers.json``) — a reminder (once) or a schedule (``daily 09:00``, ``weekly mon 09:00``,
  ``every 3h``). Due timers post an event; a schedule moves to its next time after *now*, so what was missed
  while the Studio was closed fires once. Schedules are the owner's; an agent sets itself reminders only.
* **memory** (``duty/memory/``) — the owner's standing instructions to the project's agents and the agent's
  own notes; only what cannot be looked up again (tasks, decisions and results are in the journal).
* **permissions** — read-only unless the owner allows edits; a daily limit of runs; a question to the owner
  (``ask_owner``) ends the run and the owner's answer comes back as an event that continues it.
* **outbox** — a message to the owner (``duty_report``, a journal event shown in «Ждут меня» until read),
  limited per day: start quiet.

Two kinds of worker: the Studio (``tick`` every few seconds starts the chosen program without a window) or the
agent's own window (its own scheduler wakes it; it calls ``take``/``finish`` through MCP). This module knows no
products and no programs: the program comes from ``catalog/agent_runners.json`` through ``runs``.
"""
from __future__ import annotations

import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import changes as ch

# Two equal ways; the owner picks what suits him, per project, and nothing is chosen for him: one works only in
# the agent's own application, another keeps a command-line agent signed in for the Studio to start.
WORKERS = {"window": "агент в своём окне — его будит планировщик его приложения",
           "studio": "Студия запускает программу агента без окна"}
EVENT_KINDS = {"note": "записка владельца", "timer": "расписание", "follow_up": "напоминание агента",
               "answer": "ответ владельца на вопрос агента"}
DEFAULTS: Dict[str, Any] = {"enabled": False, "worker": None, "runner": None, "allow_edits": False,
                            "max_runs_per_day": 6, "max_reports_per_day": 3, "paused": None,
                            "feedback_review_daily": False, "feedback_review_hour": 9}
TEXT_LIMIT = 8000
MAX_PENDING = 100
KEEP_CLOSED = 200
MAX_ATTEMPTS = 3
WINDOW_LEASE = timedelta(hours=3)
FOLLOW_MIN, FOLLOW_MAX = timedelta(minutes=5), timedelta(days=30)
MAX_AGENT_TIMERS = 5
MAX_TIMERS = 50
SCHEDULE_MIN = timedelta(minutes=15)
INSTRUCTIONS_LIMIT = 8000
NOTE_LIMIT = 4000
MAX_NOTES = 40
NOTE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_WORDS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
REPEAT = re.compile(r"^(?:daily (\d{1,2}):(\d{2})|weekly (mon|tue|wed|thu|fri|sat|sun) (\d{1,2}):(\d{2})"
                    r"|every (\d{1,4})(m|h))$")
EVENT_ID = re.compile(r"^d-[0-9a-f]{12}$")
TIMER_ID = re.compile(r"^t-[0-9a-f]{12}$")


class Busy(RuntimeError):
    """Another worker holds the project's events."""


# ---- Storage --------------------------------------------------------------------------------------------

def _dir(companion: Path) -> Path:
    return Path(companion) / "duty"


def _lock(companion: Path):
    return ch.file_lock(_dir(companion) / ".lock", what="duty queue")


def _utc(now: Optional[datetime] = None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _local_day(dt: datetime) -> str:
    return dt.astimezone().strftime("%Y-%m-%d")


def _text(value: Any, limit: int = TEXT_LIMIT, what: str = "Текст") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what}: пусто")
    value = value.replace("\r\n", "\n").strip()
    if len(value) > limit:
        raise ValueError(f"{what}: длиннее {limit} символов")
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{what}: недопустимые символы")
    return value


def _source(value: str) -> str:
    if value in ("owner", "timer"):
        return value
    if isinstance(value, str) and value.startswith("agent:"):
        ch._check_name("agent", value[len("agent:"):])
        return value
    raise ValueError(f"Неизвестный источник события: {value!r}")


def _inbox(companion: Path) -> Dict[str, Any]:
    data = ch._read_json(_dir(companion) / "inbox.json", {})
    data = data if isinstance(data, dict) else {}
    data["events"] = [e for e in data.get("events", []) if isinstance(e, dict) and EVENT_ID.match(str(e.get("id")))]
    data.setdefault("runs", {})
    return data


def _save_inbox(companion: Path, data: Dict[str, Any]) -> None:
    events = data["events"]
    open_ = [e for e in events if e["status"] in ("pending", "taken")]
    # The newest closed ones by when they were closed: an old event finished just now keeps its summary.
    closed = sorted((e for e in events if e["status"] not in ("pending", "taken")),
                    key=lambda e: e.get("finished_at") or e["at"])[-KEEP_CLOSED:]
    data["events"] = sorted(open_ + closed, key=lambda e: e["at"])
    ch._write_json(_dir(companion) / "inbox.json", data)


def _timers(companion: Path) -> List[Dict[str, Any]]:
    data = ch._read_json(_dir(companion) / "timers.json", {})
    rows = data.get("timers", []) if isinstance(data, dict) else []
    return [t for t in rows if isinstance(t, dict) and TIMER_ID.match(str(t.get("id")))]


def _save_timers(companion: Path, rows: List[Dict[str, Any]]) -> None:
    active = [t for t in rows if t["status"] == "active"]
    closed = [t for t in rows if t["status"] != "active"][-KEEP_CLOSED:]
    ch._write_json(_dir(companion) / "timers.json", {"timers": active + closed})


# ---- Settings (the owner's) -----------------------------------------------------------------------------

def settings(companion: Path) -> Dict[str, Any]:
    data = ch._read_json(_dir(companion) / "settings.json", {})
    out = dict(DEFAULTS)
    if isinstance(data, dict):
        out.update({k: data[k] for k in DEFAULTS if k in data})
    return out


def _known_runner(runner: Any) -> bool:
    from .runs import load_catalog  # lazy: runs imports the route and the brief
    return isinstance(runner, str) and runner in load_catalog()["runners"]


def set_settings(companion: Path, changes: Dict[str, Any]) -> Dict[str, Any]:
    """Owner only. Saving the settings also lifts a pause: the owner has seen why it stopped."""
    unknown = set(changes) - (set(DEFAULTS) - {"paused"})
    if unknown:
        raise ValueError(f"Неизвестные настройки: {', '.join(sorted(unknown))}")
    for key in ("enabled", "allow_edits", "feedback_review_daily"):
        if key in changes and not isinstance(changes[key], bool):
            raise ValueError(f"{key}: нужно да или нет")
    if "worker" in changes and changes["worker"] is not None and changes["worker"] not in WORKERS:
        raise ValueError("Работник — studio или window")
    if "runner" in changes and changes["runner"] is not None and not _known_runner(changes["runner"]):
        raise ValueError("Такого агента нет в каталоге")
    limits = {"max_runs_per_day": (1, 48), "max_reports_per_day": (0, 20), "feedback_review_hour": (0, 23)}
    for key, (low, high) in limits.items():
        if key in changes and (not isinstance(changes[key], int) or isinstance(changes[key], bool)
                               or not low <= changes[key] <= high):
            raise ValueError(f"{key}: целое от {low} до {high}")
    with _lock(companion):
        current = settings(companion)
        current.update(changes)
        # Disabling an unavailable review preference is not an instruction to
        # resume the owner's independently paused ordinary duty.
        if not changes or set(changes)-{"feedback_review_daily","feedback_review_hour"}:
            current["paused"] = None
        if current["enabled"] and not current["worker"]:
            raise ValueError("Выберите, кто будет работать: агент в своём окне или Студия")
        if current["enabled"] and current["worker"] == "studio" and not current["runner"]:
            raise ValueError("Выберите агента, которого Студия будет запускать")
        current["updated_at"] = _iso(_utc())
        ch._write_json(_dir(companion) / "settings.json", current)
    return settings(companion)


def _pause(companion: Path, reason: str) -> None:
    with _lock(companion):
        current = settings(companion)
        if current.get("paused"):
            return
        current["paused"] = {"reason": reason[:400], "at": _iso(_utc())}
        ch._write_json(_dir(companion) / "settings.json", current)
    ch._record(companion, "owner", "duty_paused", None, f"Дежурство приостановлено: {reason[:400]}")


# ---- Inbox ----------------------------------------------------------------------------------------------

def _post_locked(data: Dict[str, Any], source: str, text: str, kind: str, now: datetime,
                 dedupe: Optional[str], resume_run: Optional[str], question: Optional[str],
                 timer: Optional[str]) -> Dict[str, Any]:
    if dedupe:
        same = next((e for e in data["events"] if e.get("dedupe") == dedupe), None)
        if same is not None:
            return same
    if sum(1 for e in data["events"] if e["status"] == "pending") >= MAX_PENDING:
        raise ValueError(f"В очереди уже {MAX_PENDING} событий: дождитесь, пока агент их разберёт")
    event = {"id": "d-" + uuid.uuid4().hex[:12], "at": _iso(now), "source": source, "kind": kind,
             "text": text, "status": "pending", "attempts": 0}
    for key, value in (("dedupe", dedupe), ("resume_run", resume_run), ("question", question), ("timer", timer)):
        if value:
            event[key] = value
    data["events"].append(event)
    return event


def post(companion: Path, source: str, text: str, *, kind: str = "note", dedupe: Optional[str] = None,
         resume_run: Optional[str] = None, question: Optional[str] = None, allow_edits: Optional[bool] = None,
         answers: Optional[List[str]] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Put an event in the project's inbox. The same ``dedupe`` key is never posted twice. ``answers``: ids of the
    owner's answers it carries; taking one back takes the event out (drop_answers)."""
    source, text = _source(source), _text(text)
    if kind not in EVENT_KINDS:
        raise ValueError(f"Неизвестный вид события: {kind}")
    if dedupe is not None and (not isinstance(dedupe, str) or len(dedupe) > 200):
        raise ValueError("Ключ события — строка до 200 символов")
    with _lock(companion):
        data = _inbox(companion)
        event = _post_locked(data, source, text, kind, _utc(now), dedupe, resume_run, question, None)
        if allow_edits is not None and event.get("allow_edits") is None:
            event["allow_edits"] = bool(allow_edits)
        if answers:
            event["answers"] = list(answers)
        _save_inbox(companion, data)
    return event


def drop_answers(companion: Path, answers: List[str]) -> None:
    """The owner took these answers back: what waits in the queue to carry them to an agent leaves it."""
    with _lock(companion):
        data = _inbox(companion)
        gone = [e for e in data["events"] if e["status"] == "pending" and e["kind"] == "answer"
                and (set(e.get("answers") or []) & set(answers) or e.get("dedupe") in [f"answer:{a}" for a in answers])]
        for e in gone:
            _close(e, "dismissed", _utc(), "dismissed")
        if gone:
            _save_inbox(companion, data)


# The owner's own work in the journal that wakes the agent on duty (owner's decision 2026-12-03): writing a task
# or a note to a task is enough, no separate note for the agent on duty is needed.
WAKING_OWNER_KINDS = {"create": "новая задача", "note": "записка к задаче"}


def wake_on_owner_event(companion: Path, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Post the owner's new task or task note to the inbox when the project has duty on.

    Returns the inbox event, or None when duty is off here or the journal event does not wake anybody.
    The journal event is already saved: a full inbox must not undo the owner's task, so it raises nothing.
    """
    if event.get("by") != "owner" or event.get("kind") not in WAKING_OWNER_KINDS:
        return None
    if not settings(companion)["enabled"]:
        return None
    head = f"{WAKING_OWNER_KINDS[event['kind']].capitalize()} {event.get('target') or ''}".rstrip() + ": "
    body = str(event.get("text") or "").replace("\r\n", "\n")
    body = "".join(c if ord(c) >= 32 or c in "\n\t" else " " for c in body).strip()  # pasted text: no silent refusal
    if len(head) + len(body) > TEXT_LIMIT:
        body = body[: TEXT_LIMIT - len(head) - 1] + "…"
    try:
        return post(companion, "owner", head + body, dedupe="journal:" + str(event["id"]))
    except (ValueError, OSError):  # a full queue, a busy lock (TimeoutError) or a failed write
        return None


def wake_note(companion: Path) -> str:
    """What happens to the owner's task now in the inbox: said to him right after he writes it."""
    s = settings(companion)
    if s["worker"] == "window":
        return "Дежурный агент получит её в своём окне при следующем сообщении."
    if s["paused"]:
        return "Она ждёт в очереди дежурного: дежурство на паузе."
    if not master_on():
        return "Она ждёт в очереди дежурного: общий переключатель дежурства выключен."
    if not s["runner"]:
        return "Она ждёт в очереди дежурного: не выбрана программа агента."
    return "Дежурный агент разбужен; его ответ — в «Ждут меня»."


def inbox(companion: Path, limit: int = 50) -> List[Dict[str, Any]]:
    """Open events first, then the newest closed ones."""
    events = _inbox(companion)["events"]
    open_ = [e for e in events if e["status"] in ("pending", "taken")]
    closed = [e for e in events if e["status"] not in ("pending", "taken")]
    return open_ + list(reversed(closed))[: max(0, limit - len(open_))]


def _run_alive_from_file(companion: Path, run_id: str) -> bool:
    """Outside the Studio a run cannot be asked: its file says whether it still works."""
    data = ch._read_json(Path(companion) / "runs" / run_id / "run.json", {})
    return isinstance(data, dict) and data.get("status") == "running"


def _claim_alive(companion: Path, event: Dict[str, Any], now: datetime,
                 run_alive: Callable[[Path, str], bool]) -> bool:
    by = str(event.get("taken_by") or "")
    if by.startswith("run:"):
        return run_alive(companion, by[4:])
    taken = _parse_time(event.get("taken_at"))
    lease=timedelta(seconds=900) if event.get("kind")=="feedback_review" else WINDOW_LEASE
    return taken is not None and now - taken < lease


def _close(event: Dict[str, Any], status: str, now: datetime, outcome: str, summary: str = "") -> None:
    event.update(status=status, finished_at=_iso(now), outcome=outcome)
    if summary:
        event["summary"] = summary[:2000]


def _release(event: Dict[str, Any], now: datetime, error: str, count: bool = True) -> None:
    """Back to the queue; after MAX_ATTEMPTS failures the event stays failed for the owner to see."""
    for key in ("taken_by", "taken_at"):
        event.pop(key, None)
    if error:
        event["error"] = error[:600]
    if count:
        event["attempts"] = int(event.get("attempts") or 0) + 1
    if event["attempts"] >= MAX_ATTEMPTS:
        _close(event, "failed", now, "failed", error)
    else:
        event["status"] = "pending"


def take(companion: Path, worker: str, select: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]],
         *, now: Optional[datetime] = None, run_alive: Callable[[Path, str], bool] = _run_alive_from_file
         ) -> List[Dict[str, Any]]:
    """Take the events ``select`` picks from the waiting ones, all at once. Refused (``Busy``) while another
    worker holds events of this project: one worker at a time. Nothing is written when nothing changed:
    asking an empty queue leaves no trace."""
    now = _utc(now)
    with _lock(companion):
        data = _inbox(companion)
        held = [e for e in data["events"] if e["status"] == "taken"]
        live = [e for e in held if _claim_alive(companion, e, now, run_alive)]
        for e in held:
            if e not in live:  # its worker died: ordinary event goes back; feedback waits until next day
                if e.get("kind")=="feedback_review":
                    from .feedback_duty import _finish
                    _finish(companion,e,now,"interrupted")
                    data.get("feedback_review",{}).update(status="failed")
                else:
                    _release(e, now, "Работник пропал, не закончив", count=True)
        if any(e.get("taken_by") != worker for e in live):
            if len(live) != len(held):
                _save_inbox(companion, data)
            raise Busy("События этого проекта уже разбирает другой работник")
        chosen = select([e for e in data["events"] if e["status"] == "pending"])
        for e in chosen:
            e.update(status="taken", taken_by=worker, taken_at=_iso(now))
        if chosen or len(live) != len(held):
            _save_inbox(companion, data)
    return live + chosen  # the same worker asking again (a new session of that agent) gets its own back


def _update(companion: Path, event_ids: List[str], worker: Optional[str], fn: Callable[[Dict[str, Any]], None]
            ) -> List[Dict[str, Any]]:
    with _lock(companion):
        data = _inbox(companion)
        out = []
        for e in data["events"]:
            if e["id"] in event_ids and e["status"] == "taken" and (worker is None or e.get("taken_by") == worker):
                fn(e)
                out.append(e)
        _save_inbox(companion, data)
    return out


def finish(companion: Path, event_ids: List[str], worker: str, summary: str = "", *,
           now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """The worker did the work of these events: all of them are closed, or none.

    A repeated call by the same worker (its answer was lost, it asked again) changes nothing: the events it
    already closed come back marked ``repeated`` with the first summary, and nothing is written twice.
    """
    now = _utc(now)
    if not isinstance(event_ids, list) or not all(isinstance(i, str) for i in event_ids):
        raise ValueError("Нужен список кодов событий")
    if summary and len(summary) > 2000:
        raise ValueError("Итог — до 2000 символов")
    wanted = set(event_ids)
    with _lock(companion):
        data = _inbox(companion)
        mine = [e for e in data["events"] if e["id"] in wanted and e.get("taken_by") == worker]
        open_ = [e for e in mine if e["status"] == "taken"]
        again = [e for e in mine if e["status"] == "done"]
        missing = sorted(wanted - {e["id"] for e in open_ + again})
        if missing:
            raise ValueError(f"Эти события не у тебя в работе: {', '.join(missing)}")
        for e in open_:
            _close(e, "done", now, "done", summary or "")
        if open_:
            _save_inbox(companion, data)
    return open_ + [dict(e, repeated=True) for e in again]


def set_worker(companion: Path, event_ids: List[str], old: str, new: str) -> None:
    _update(companion, event_ids, old, lambda e: e.update(taken_by=new))


def release(companion: Path, event_ids: List[str], worker: str, error: str, *, count: bool = True,
            now: Optional[datetime] = None) -> None:
    now = _utc(now)
    _update(companion, event_ids, worker, lambda e: _release(e, now, error, count))


def dismiss(companion: Path, event_id: str) -> Dict[str, Any]:
    """Owner only: a waiting event is taken out of the queue; a failed one stops waiting for him."""
    now = _utc()
    with _lock(companion):
        data = _inbox(companion)
        event = next((e for e in data["events"] if e["id"] == event_id), None)
        if event is None:
            raise ValueError("Такого события нет")
        if event["status"] == "failed":
            event["seen"] = True
        elif event["status"] == "pending":
            _close(event, "dismissed", now, "dismissed")
        else:
            raise ValueError("Убрать можно ждущее или невыполненное событие")
        _save_inbox(companion, data)
    return event


# ---- Timers ---------------------------------------------------------------------------------------------

def parse_repeat(spec: Any) -> str:
    spec = spec.strip().lower() if isinstance(spec, str) else ""
    m = REPEAT.match(spec)
    if not m:
        raise ValueError("Повтор: «daily 09:00», «weekly mon 09:00» или «every 3h» / «every 30m»")
    hour, minute = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(5))
    if hour is not None and (int(hour) > 23 or int(minute) > 59):
        raise ValueError("Время повтора: часы 0–23, минуты 0–59")
    if m.group(6):
        step = timedelta(minutes=int(m.group(6))) if m.group(7) == "m" else timedelta(hours=int(m.group(6)))
        if step < SCHEDULE_MIN or step > timedelta(days=30):
            raise ValueError("Повтор — не чаще раза в 15 минут и не реже раза в 30 дней")
    return spec


def describe_repeat(spec: str) -> str:
    m = REPEAT.match(spec)
    if not m:
        return spec
    if m.group(1):
        return f"каждый день в {int(m.group(1)):02d}:{m.group(2)}"
    if m.group(3):
        return f"каждую неделю, {DAY_WORDS[DAYS.index(m.group(3))]} в {int(m.group(4)):02d}:{m.group(5)}"
    n = int(m.group(6))
    return f"каждые {n} {'мин' if m.group(7) == 'm' else 'ч'}"


def next_due(spec: str, after: datetime) -> datetime:
    """The first time of ``spec`` strictly after ``after`` (daily and weekly ones in the computer's local time)."""
    m = REPEAT.match(spec)
    if not m:
        raise ValueError(f"Bad repeat: {spec}")
    if m.group(6):
        step = timedelta(minutes=int(m.group(6))) if m.group(7) == "m" else timedelta(hours=int(m.group(6)))
        return after + step
    local = after.astimezone()
    hour, minute = (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(4)), int(m.group(5)))
    candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if m.group(3):
        candidate += timedelta(days=(DAYS.index(m.group(3)) - candidate.weekday()) % 7)
        while candidate <= local:
            candidate += timedelta(days=7)
    else:
        while candidate <= local:
            candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc)


def add_timer(companion: Path, by: str, text: str, *, at: Optional[datetime] = None, repeat: Optional[str] = None,
              resume_run: Optional[str] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """A reminder (``at``) or a schedule (``repeat``, the owner's only)."""
    by, text, now = _source(by), _text(text, 2000), _utc(now)
    if by == "timer":
        raise ValueError("Таймер ставит владелец или агент")
    agent = by.startswith("agent:")
    if repeat is not None:
        if agent:
            raise ValueError("Расписание ставит только владелец; себе агент ставит разовое напоминание")
        repeat = parse_repeat(repeat)
    elif at is None:
        raise ValueError("Нужно время напоминания или повтор")
    if at is not None:
        at = _utc(at)
        if at <= now and not repeat:
            raise ValueError("Время напоминания уже прошло")
        if agent and not FOLLOW_MIN <= at - now <= FOLLOW_MAX:
            raise ValueError("Напоминание себе — не раньше чем через 5 минут и не позже чем через 30 дней")
    due = at if at is not None and at > now else next_due(repeat, now)  # type: ignore[arg-type]
    timer = {"id": "t-" + uuid.uuid4().hex[:12], "by": by, "kind": "schedule" if repeat else "once", "text": text,
             "due_at": _iso(due), "status": "active", "created_at": _iso(now), "fired": 0}
    if repeat:
        timer["repeat"] = repeat
    if resume_run:
        timer["resume_run"] = resume_run
    with _lock(companion):
        rows = _timers(companion)
        active = [t for t in rows if t["status"] == "active"]
        if len(active) >= MAX_TIMERS:
            raise ValueError(f"У проекта уже {MAX_TIMERS} таймеров")
        if agent and sum(1 for t in active if t["by"] == by) >= MAX_AGENT_TIMERS:
            raise ValueError(f"У тебя уже {MAX_AGENT_TIMERS} напоминаний: отмени лишнее (cancel_follow_up)")
        rows.append(timer)
        _save_timers(companion, rows)
    if agent:
        ch._record(companion, by, "duty_follow_up_set", None,
                   f"Напомнить себе {_local_text(due)}: {text[:300]}", timer=timer["id"])
    return timer


def _local_text(dt: datetime) -> str:
    return dt.astimezone().strftime("%d.%m %H:%M")


def cancel_timer(companion: Path, timer_id: str, by: str) -> Dict[str, Any]:
    by = _source(by)
    with _lock(companion):
        rows = _timers(companion)
        timer = next((t for t in rows if t["id"] == timer_id and t["status"] == "active"), None)
        if timer is None:
            raise ValueError("Такого таймера нет или он уже закрыт")
        if by != "owner" and timer["by"] != by:
            raise ValueError("Агент отменяет только свои напоминания")
        timer.update(status="cancelled", closed_at=_iso(_utc()))
        _save_timers(companion, rows)
    return timer


def timers(companion: Path) -> List[Dict[str, Any]]:
    rows = _timers(companion)
    out = sorted((t for t in rows if t["status"] == "active"), key=lambda t: t["due_at"])
    for t in out:
        t["when"] = describe_repeat(t["repeat"]) if t.get("repeat") else "один раз"
        due = _parse_time(t["due_at"])
        t["due_text"] = _local_text(due) if due else t["due_at"]
    return out


def fire_due(companion: Path, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Every due timer puts its event in the inbox (once per due time, whatever happens between the two)."""
    now = _utc(now)
    posted = []
    with _lock(companion):
        rows = _timers(companion)
        due = [t for t in rows if t["status"] == "active" and (_parse_time(t["due_at"]) or now) <= now]
        if not due:
            return []
        data = _inbox(companion)
        for t in due:
            agent = t["by"].startswith("agent:")
            kind = "follow_up" if agent else "timer"
            source = t["by"] if agent else "timer"
            try:
                event = _post_locked(data, source, t["text"], kind, now, f"timer:{t['id']}:{t['due_at']}",
                                     t.get("resume_run"), None, t["id"])
            except ValueError:  # the inbox is full: the timer waits for the next pass
                continue
            posted.append(event)
            t["fired"] = int(t.get("fired") or 0) + 1
            t["last_fired_at"] = _iso(now)
            if t.get("repeat"):
                t["due_at"] = _iso(next_due(t["repeat"], now))
            else:
                t.update(status="done", closed_at=_iso(now))
        _save_inbox(companion, data)
        _save_timers(companion, rows)
    return posted


# ---- Memory ---------------------------------------------------------------------------------------------

def _memory(companion: Path) -> Path:
    return _dir(companion) / "memory"


def instructions(companion: Path) -> str:
    try:
        return (_memory(companion) / "instructions.md").read_text(encoding="utf-8")
    except OSError:
        return ""


def set_instructions(companion: Path, text: str) -> str:
    """Owner only: standing instructions every run of the project's agents reads first."""
    text = (text or "").replace("\r\n", "\n").strip()
    if len(text) > INSTRUCTIONS_LIMIT:
        raise ValueError(f"Указания — до {INSTRUCTIONS_LIMIT} символов")
    path = _memory(companion) / "instructions.md"
    with _lock(companion):
        if text:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text + "\n", encoding="utf-8")
            tmp.replace(path)
        elif path.exists():
            path.unlink()
    return text


def _note_path(companion: Path, name: str) -> Path:
    if not isinstance(name, str) or not NOTE_NAME.match(name):
        raise ValueError("Имя заметки: латиница в нижнем регистре, цифры, - и _, до 60 символов")
    return _memory(companion) / "notes" / f"{name}.md"


def notes(companion: Path) -> List[Dict[str, Any]]:
    """The index: name, first line, size and date of each note."""
    root = _memory(companion) / "notes"
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.glob("*.md")):
        if not NOTE_NAME.match(p.stem):
            continue
        try:
            text = p.read_text(encoding="utf-8")
            stat = p.stat()
        except OSError:
            continue
        first = next((ln.strip().lstrip("#").strip() for ln in text.splitlines() if ln.strip()), "")
        out.append({"name": p.stem, "title": first[:160], "size": len(text),
                    "at": _iso(datetime.fromtimestamp(stat.st_mtime, timezone.utc))})
    return out


def read_note(companion: Path, name: str) -> str:
    path = _note_path(companion, name)
    if not path.is_file():
        raise ValueError(f"Заметки {name} нет")
    return path.read_text(encoding="utf-8")


def write_note(companion: Path, name: str, text: str) -> Dict[str, Any]:
    """An agent keeps what it learned (replaces the note of that name). Empty text deletes it."""
    path = _note_path(companion, name)
    text = (text or "").replace("\r\n", "\n").strip()
    if len(text) > NOTE_LIMIT:
        raise ValueError(f"Заметка — до {NOTE_LIMIT} символов: раздели или сократи")
    with _lock(companion):
        if not text:
            if path.exists():
                path.unlink()
            return {"name": name, "deleted": True}
        if not path.exists() and len(notes(companion)) >= MAX_NOTES:
            raise ValueError(f"Заметок уже {MAX_NOTES}: объедини или удали устаревшие")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text + "\n", encoding="utf-8")
        tmp.replace(path)
    return {"name": name, "size": len(text)}


# ---- Outbox ---------------------------------------------------------------------------------------------

def reports(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Messages of agents on duty, newest first, with whether the owner has read them."""
    read = {e.get("ref") for e in events if e["kind"] == "duty_report_read" and e.get("by") == "owner"}
    out = [{"id": e["id"], "agent": str(e["by"]).removeprefix("agent:"), "text": e["text"], "at": e["at"],
            "run": e.get("run"), "read": e["id"] in read}
           for e in events if e["kind"] == "duty_report" and str(e.get("by", "")).startswith("agent:")]
    return list(reversed(out))


def report(companion: Path, agent: str, text: str, run_id: Optional[str] = None,
           now: Optional[datetime] = None) -> Dict[str, Any]:
    """A message to the owner. Limited per day: an agent that says too much is noise."""
    ch._check_name("agent", agent)
    text = _text(text, 4000, "Сообщение")
    limit = settings(companion)["max_reports_per_day"]
    day = _local_day(_utc(now))

    def check(events: List[Dict[str, Any]]) -> None:
        today = sum(1 for e in events if e["kind"] == "duty_report" and _local_day(_parse_time(e["at"]) or _utc())
                    == day)
        if today >= limit:
            raise ValueError(f"Сегодня сообщений владельцу уже {today} (предел {limit}). Не важное — запиши "
                             "в заметку (duty_note) и скажи в следующий раз; срочное — спроси через ask_owner.")
    return ch.record_checked(companion, f"agent:{agent}", "duty_report", None, text, check, run=run_id)


def mark_read(companion: Path, report_id: str) -> Dict[str, Any]:
    def check(events: List[Dict[str, Any]]) -> None:
        found = next((r for r in reports(events) if r["id"] == report_id), None)
        if found is None:
            raise ValueError("Такого сообщения нет")
        if found["read"]:
            raise ValueError("Уже прочитано")
    return ch.record_checked(companion, "owner", "duty_report_read", None, "Прочитано", check, ref=report_id)


# ---- What a waking agent reads ------------------------------------------------------------------------

def _source_words(event: Dict[str, Any]) -> str:
    src = event["source"]
    if src == "owner":
        return "владелец" if event["kind"] != "answer" else "ответ владельца"
    if src == "timer":
        return "расписание"
    return "твоё напоминание"


def wake_lines(companion: Path, events: List[Dict[str, Any]]) -> List[str]:
    """Why the agent woke, the owner's instructions and the index of its notes."""
    lines = ["Тебя разбудили события (агент на дежурстве: проснулся — сделал — записал — снова спит):"]
    for e in events:
        lines.append(f"- `{e['id']}` {e['at'][:16].replace('T', ' ')} UTC, {_source_words(e)}: {e['text'][:3000]}")
    own = instructions(companion).strip()
    lines += ["", "Постоянные указания владельца агентам этого проекта:", own if own else "— (нет)"]
    index = notes(companion)
    lines += ["", "Твои заметки с прошлых запусков (оглавление; текст — duty_notes с именем):"]
    lines += [f"- {n['name']}: {n['title']}" for n in index] or ["— (пока нет)"]
    return lines


FINISH_RULES = [
    "Чем закончить: одно из трёх. (1) Владельцу нужно что-то знать или решить — одно короткое сообщение через "
    "duty_report. (2) Сообщать нечего — ничего не отправляй, это нормальный итог. (3) Без ответа владельца "
    "дальше нельзя — ask_owner, и закончи.",
    "Начинай тихо: сообщай только то, что владелец не увидит сам и что ему важно. Повторять сказанное раньше нельзя.",
    "Что пригодится в следующий раз (что узнал о проекте и о том, как владелец хочет работать, ход долгой "
    "задачи) — duty_note. Только то, чего нельзя найти заново: задачи, решения и итоги уже есть в BuildBible.",
    "Нужно проверить позже (рендер, сборка, ответ) — set_follow_up: напоминание себе через 5 минут — 30 дней.",
]


def window_task_text(companion: Path, project_name: str) -> str:
    """The text of a scheduled task for an agent working in its own window (its own app's scheduler)."""
    try:
        where = f" Папка проекта: {ch.source_path(Path(companion), 'product')}."
    except ValueError:
        where = ""
    return "\n".join([
        f"Дежурство по проекту «{project_name}» в BuildBible.{where}",
        "1. Вызови duty_take у MCP-сервера buildbible этого проекта.",
        "2. Если событий нет — закончи сразу, ничего не пиши.",
        "3. Если есть — сделай по ним работу по правилам проекта и указаниям из ответа duty_take; итог отдай "
        "через duty_finish с кодами событий.",
        "4. Владельцу — только duty_report (если ему нужно знать или решить) или ask_owner (если без него нельзя).",
    ])


# ---- The owner's master switch (the Studio's header): agents of no project wake by themselves ------------

def _master_file() -> Path:
    from .machine_lock import state_dir  # lazy: the state dir follows BUILDBIBLE_STATE_DIR
    return state_dir() / "machine" / "duty.json"


def master_on() -> bool:
    data = ch._read_json(_master_file(), {})
    return not (isinstance(data, dict) and data.get("on") is False)


def set_master(on: bool) -> Dict[str, Any]:
    if not isinstance(on, bool):
        raise ValueError("on: да или нет")
    ch._write_json(_master_file(), {"on": on, "at": _iso(_utc())})
    return {"on": on}


def overview(projects: List[Dict[str, Any]]) -> Dict[str, Any]:
    """For the header: the switch, and per project whether its duty is on, what waits and what is next."""
    rows = []
    for p in projects:
        companion = Path(p["companion"])
        if not _dir(companion).is_dir():
            continue
        s = settings(companion)
        events = _inbox(companion)["events"]
        due = timers(companion)
        rows.append({"id": p["id"], "name": p.get("name") or p["id"], "enabled": s["enabled"], "worker": s["worker"],
                     "paused": bool(s["paused"]), "pending": sum(1 for e in events if e["status"] == "pending"),
                     "working": sum(1 for e in events if e["status"] == "taken"),
                     "next": ({"at": due[0]["due_at"], "text": due[0]["due_text"]} if due else None)})
    on_duty = [r for r in rows if r["enabled"]]
    nexts = sorted((r["next"]["at"], r["next"]["text"], r["name"]) for r in on_duty if r["next"])
    return {"on": master_on(), "projects": rows, "on_duty": len(on_duty),
            "pending": sum(r["pending"] for r in rows), "working": sum(r["working"] for r in rows),
            "paused": sum(1 for r in on_duty if r["paused"]),
            "next": {"text": nexts[0][1], "project": nexts[0][2]} if nexts else None}


# ---- The Studio worker --------------------------------------------------------------------------------

def _eligible(event: Dict[str, Any], s: Dict[str, Any], worker: str) -> bool:
    if event.get("kind")=="feedback_review":
        return False  # never mix review-only events with ordinary/window duty
    if worker == "studio":
        if event["kind"] == "answer":  # the owner's direct command: the program is known from the run
            return bool(event.get("resume_run"))
        return bool(s["enabled"] and s["worker"] == "studio" and not s["paused"]
                    and (s["runner"] or event.get("resume_run")))
    return bool(s["enabled"] and s["worker"] == "window" and event["kind"] != "answer")


def _batch(events: List[Dict[str, Any]], s: Dict[str, Any], budget_left: bool) -> List[Dict[str, Any]]:
    """The owner's answers continue their conversation first, one conversation per run; the rest go together."""
    ok = [e for e in events if _eligible(e, s, "studio")]
    answers = [e for e in ok if e["kind"] == "answer"]
    if answers:
        run = answers[0]["resume_run"]
        return [e for e in answers if e["resume_run"] == run]
    if not budget_left:
        return []
    resumed = [e for e in ok if e.get("resume_run")]
    if resumed:
        run = resumed[0]["resume_run"]
        return [e for e in ok if e.get("resume_run") == run]
    return [e for e in ok if not e.get("resume_run")]


def _studio_run_alive(companion: Path, run_id: str) -> bool:
    from . import runs  # in the Studio a run is alive only while this process owns it
    run = runs._ACTIVE.get(run_id)
    return run is not None and not run.done.is_set()


def _reconcile(companion: Path, now: datetime, load_summary: Callable[[Path, str], Dict[str, Any]],
               run_alive: Callable[[Path, str], bool]) -> Optional[str]:
    """Close the events of runs that ended. Returns a reason to pause when a program is not signed in."""
    from .runs import AUTH_ERROR
    with _lock(companion):
        data = _inbox(companion)
        held = [e for e in data["events"] if e["status"] == "taken" and str(e.get("taken_by", "")).startswith("run:")]
        pause = None
        for e in held:
            run_id = e["taken_by"][4:]
            if run_alive(companion, run_id):
                continue
            try:
                summary = load_summary(companion, run_id)
            except (OSError, ValueError):
                summary = {"status": "failed", "error": "Запуск не найден"}
            status = summary.get("status")
            if e.get("kind")=="feedback_review":
                from .feedback_duty import _finish
                _finish(companion,e,now,status)
                data.get("feedback_review",{}).update(status=e.get("outcome","review_incomplete"),proposals=e.get("review_proposals",0))
                continue
            if status == "finished":
                _close(e, "done", now, "done", str(summary.get("result") or "")[:2000])
            elif status == "cancelled":
                _close(e, "done", now, "cancelled", "Владелец остановил запуск")
            else:
                error = str(summary.get("error") or status or "запуск не удался")
                signin = bool(AUTH_ERROR.search(error))
                _release(e, now, error, count=not signin)
                if signin:
                    pause = f"программа агента не вошла в учётную запись ({error[:200]})"
        if held:
            _save_inbox(companion, data)
    return pause


def tick(companion: Path, *, now: Optional[datetime] = None,
         start: Optional[Callable[..., Dict[str, Any]]] = None,
         follow: Optional[Callable[..., Dict[str, Any]]] = None,
         load_summary: Optional[Callable[[Path, str], Dict[str, Any]]] = None,
         run_alive: Optional[Callable[[Path, str], bool]] = None,
         busy: Optional[Callable[[Path], bool]] = None,
         review_start: Optional[Callable[..., Dict[str, Any]]] = None) -> Dict[str, Any]:
    """One pass of the Studio worker over one project: timers -> finished runs -> one new run."""
    from . import runs
    companion = Path(companion).resolve()
    now = _utc(now)
    start = start or runs.start_run
    follow = follow or runs.follow_up
    load_summary = load_summary or runs.load_summary
    run_alive = run_alive or _studio_run_alive
    busy = busy or (lambda c: runs._active_for(c) is not None)
    if not master_on():  # the owner switched duty off in the header: nothing wakes by itself
        return {"fired": [], "started": None, "waiting": "off"}
    s = settings(companion)
    fired = fire_due(companion, now) if s["enabled"] else []
    pause = _reconcile(companion, now, load_summary, run_alive)
    if pause:
        _pause(companion, pause)
        s = settings(companion)
    out: Dict[str, Any] = {"fired": [e["id"] for e in fired], "started": None}
    if busy(companion):
        out["waiting"] = "agent_running"
        return out
    day = _local_day(now)
    counted = _inbox(companion)["runs"].get(day, 0)
    budget_left = counted < s["max_runs_per_day"]
    claim = "studio:" + uuid.uuid4().hex[:8]
    try:
        batch = take(companion, claim, lambda pending: _batch(pending, s, budget_left), now=now, run_alive=run_alive)
    except Busy:
        out["waiting"] = "taken"
        return out
    if not batch:
        if not budget_left:
            out["waiting"] = "daily_limit"
        elif s.get("feedback_review_daily"):
            from .feedback_duty import start_due
            out.update(start_due(companion,s,now,claim,review_start,busy))
        return out
    ids = [e["id"] for e in batch]
    first = batch[0]
    try:
        if first.get("resume_run"):
            text = "\n\n".join(f"[{_source_words(e)}] {e['text']}" for e in batch) if len(batch) > 1 or \
                first["kind"] != "answer" else first["text"]
            edits = first.get("allow_edits") if first["kind"] == "answer" else s["allow_edits"]
            run = follow(companion, first["resume_run"], text, edits, question=first.get("question"))
        else:
            item = {"kind": "duty", "id": None, "target": None,
                    "title": "Дежурство: " + first["text"][:100].replace("\n", " "), "lines": wake_lines(companion, batch)}
            from .runs import build_prompt
            product = ch.source_path(companion, "product")
            prompt = build_prompt(companion, item, "", s["allow_edits"], product)
            run = start(companion, s["runner"], "duty", None, "", s["allow_edits"], prompt=prompt, title=item["title"])
    except runs.RunBusy:
        release(companion, ids, claim, "", count=False)
        out["waiting"] = "agent_running"
        return out
    except (ValueError, FileNotFoundError, OSError) as exc:
        release(companion, ids, claim, str(exc), count=first["kind"] == "answer")
        if first["kind"] != "answer":
            _pause(companion, str(exc))
        out["error"] = str(exc)
        return out
    set_worker(companion, ids, claim, f"run:{run['id']}")
    if first["kind"] != "answer":
        with _lock(companion):
            data = _inbox(companion)
            data["runs"] = {day: data["runs"].get(day, 0) + 1}
            _save_inbox(companion, data)
    if run.get("status") == "failed":  # the program did not even start: closed at the next pass
        out["error"] = run.get("error")
    out["started"] = run["id"]
    return out


# ---- An agent in its own window -------------------------------------------------------------------------

def take_for_window(companion: Path, agent: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    ch._check_name("agent", agent)
    s = settings(companion)
    if not s["enabled"] or s["worker"] != "window":
        why = "дежурство выключено" if not s["enabled"] else "события разбирает Студия, не окно агента"
        return {"events": [], "why": why}
    try:
        events = take(companion, f"window:{agent}", lambda pending: [e for e in pending if _eligible(e, s, "window")],
                      now=now)
    except Busy:  # another worker holds them: for this one there is no work, not an error
        return {"events": [], "why": "события этого проекта уже разбирает другой работник"}
    return {"events": events, "why": None if events else "событий нет"}


def render_take(companion: Path, taken: Dict[str, Any]) -> str:
    if not taken["events"]:
        return f"Работы нет: {taken['why']}. Закончи, ничего не сообщая."
    lines = wake_lines(companion, taken["events"]) + ["", "## Что делать"] + [f"- {r}" for r in FINISH_RULES]
    ids = ", ".join(e["id"] for e in taken["events"])
    lines += [f"- Сделав работу, закрой события: duty_finish([{ids}], итог). Если не вышло — duty_finish не "
              "вызывай: через 3 часа события вернутся в очередь.", "",
              "Правила проекта и задачи — project_brief и pending_changes."]
    return "\n".join(lines)


# ---- The view for the Studio --------------------------------------------------------------------------

def view(companion: Path, project_name: str = "") -> Dict[str, Any]:
    from .runs import runners_view
    events = ch.read_events(Path(companion))
    s = settings(companion)
    data = _inbox(companion)
    today = data["runs"].get(_local_day(_utc()), 0)
    rows = inbox(companion)
    for e in rows:
        e["source_text"] = _source_words(e)
    from .feedback_duty import status as feedback_review_status
    return {"settings": s, "feedback_review":feedback_review_status(companion,s,data), "workers": WORKERS, "runners": runners_view(),
            "inbox": rows, "pending": sum(1 for e in rows if e["status"] == "pending"),
            "timers": timers(companion), "instructions": instructions(companion), "notes": notes(companion),
            "reports": reports(events)[:30], "runs_today": today,
            "window_task": window_task_text(companion, project_name or Path(companion).name)}


class Worker:
    """The Studio's worker: a pass over every project every ``every`` seconds, in a background thread."""

    def __init__(self, projects: Callable[[], List[Dict[str, Any]]], every: float = 20.0, first_delay: float = 8.0,
                 *, review_start: Optional[Callable[..., Dict[str, Any]]] = None):
        self.projects, self.every, self.first_delay = projects, every, first_delay
        self.review_start = review_start  # trusted dedicated adapter only; production currently None
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.last: Dict[str, Any] = {}

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="duty-worker", daemon=True)
            self.thread.start()

    def run_once(self) -> Dict[str, Any]:
        out = {}
        for p in self.projects():
            companion = Path(p["companion"])
            if not (_dir(companion) / "inbox.json").is_file() and not (_dir(companion) / "timers.json").is_file():
                if self.review_start is None or not settings(companion).get("feedback_review_daily"):
                    continue  # ordinary idle project stays untouched
            try:
                out[p["id"]] = tick(companion,review_start=self.review_start) if self.review_start else tick(companion)
            except Exception as exc:  # one broken project must not stop the others
                out[p["id"]] = {"error": str(exc)}
        self.last = out
        return out

    def _loop(self) -> None:
        delay = self.first_delay
        while not self.stop_event.wait(delay):
            try:
                self.run_once()
            except Exception:
                pass
            delay = self.every

    def stop(self) -> None:
        self.stop_event.set()
