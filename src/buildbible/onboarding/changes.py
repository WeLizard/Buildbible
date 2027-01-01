"""Owner changes reach agents: at session start and while they work (scenario 2, VISION package 1c).

Human + LLM in parallel: the owner answers, notes, cancels or adds work while an
agent is away or busy; the agent learns about it at its next session start or on
its next tool call. Patterned on the Bible hook of the owner's game project:
a cheap file-signature check on every tool call, only counts and a command in the
injected context (never the owner's text itself), per-session memory of what was
already announced.

Everything lives in the companion. Events come from two places: notes the owner
records through BuildBible, and edits the owner makes directly in the canonical
queue (detected by comparing items with the previous snapshot). Each agent keeps
its own acknowledgements (GPT-6): ``applied``,
``acknowledged`` or ``deferred``; deferred events come back, the others do not.
Agent names are labels until agent tokens exist; this is an owner-local tool.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..storage.safe_io import _replace, read_settled
from .brief import queue_items

OWNER_KINDS = {"claim_recover": "владелец забрал задачу у исполнителя", "claim_handoff": "владелец передал задачу другому исполнителю",
               "answer": "ответ владельца", "note": "примечание к задаче", "cancel": "отмена задачи",
               "create": "новая задача", "requirement": "изменение требования",
               "accept": "владелец принял результат", "return": "владелец вернул на доработку",
               # The owner answers a question kept in the product's own register; the file is not touched.
               "question_answer": "ответ владельца на вопрос проекта",
               # A screenshot with markup and context made by the owner's helper (onboarding/snapshots.py).
               "snapshot_added": "снимок экрана от владельца",
               # The owner's own hand on the project's lists and documents (documents.py, owner_lists.py; V-161).
               "document_saved": "владелец исправил документ проекта", "document_new": "владелец создал документ проекта",
               "task_done": "владелец отметил задачу сделанной", "task_reopened": "владелец снял отметку «сделано»",
               "decision_new": "новое решение владельца", "idea_new": "новая идея владельца",
               "idea_state": "владелец решил, что делать с идеей",
               "own_text": "владелец исправил свою запись", "own_removed": "владелец убрал свою запись",
               # The owner's bin (owner_bin.py, V-175).
               "file_binned": "владелец убрал файл в корзину", "file_returned": "владелец вернул файл из корзины",
               "file_burned": "владелец удалил файл навсегда"}
# Kinds that only their own service may write: such an event must point at files and records that really exist.
RESERVED_OWNER_KINDS = frozenset({"snapshot_added", "document_saved", "document_new", "task_done", "task_reopened",
                                  "decision_new", "idea_new", "idea_state", "own_text", "own_removed",
                                  "file_binned", "file_returned", "file_burned",
                                  "claim_handoff", "claim_recover"})
# Owner and agents write these kinds alike (the owner by hand in the Studio); the author is shown apart.
AGENT_KINDS = {"claim_release": "исполнитель отпустил задачу", "checkpoint": "записано, на чём остановилась работа", "take": "взята в работу", "evidence": "доказательство", "result": "сдан результат"}
# Workbench jobs and asset revisions (onboarding/jobs.py), written by the owner or an agent.
JOB_KINDS = {"asset_imported": "файл взят в работу", "job_started": "задание запущено",
             "job_preview": "готов предпросмотр", "job_failed": "задание не выполнено",
             "job_uncertain": "задание, возможно, ещё идёт во внешней программе",
             "job_running": "задание выполняется", "job_cancelled": "задание остановлено",
             "job_interrupted": "задание прервано: BuildBible остановился",
             "asset_applied": "результат применён к файлу", "asset_undone": "применение отменено"}
# route_position: where the project is when connecting it, by the owner's word or by its files; not an acceptance.
ROUTE_KINDS = {"route_set": "маршрут проекта задан",
               "route_position": "отмечено, где проект сейчас",
               # An owner asks an agent to check a stage "passed by the owner's word" against the files;
               # the agent's report is evidence for the owner, never an acceptance (onboarding/route.py).
               "stage_verify_requested": "владелец просит агента сверить этап, пройденный со слов",
               "stage_verify_report": "отчёт агента о сверке этапа с файлами",
               "stage_said_withdrawn": "владелец снял «пройдено со слов»: этап снова в работе",
               # The stage of tasks and of whole sections of the task file (onboarding/route.py, place_tasks).
               "tasks_placed": "задачи разложены по этапам",
               # Wizard questions an agent proposes; only the owner's answer applies them (onboarding/wizard.py).
               "wizard_question": "агент предложил вопрос мастеру проекта",
               "wizard_question_withdrawn": "агент отозвал свой вопрос мастеру",
               "wizard_question_dismissed": "владелец отклонил вопрос агента"}
# Questions to the owner (onboarding/questions.py). Taking a decision back names it in ``ref``: the journal is only added to.
QUESTION_KINDS = {"question_later": "владелец отложил вопрос",
                  "question_reopened": "владелец забрал своё решение назад: вопрос снова открыт",
                  "question_applied": "ответ владельца применён"}
MOVE_KINDS = {"product_moved": "проект переехал: путь продукта изменён",
              # onboarding/disconnect.py: the project left the list; its folders are as they were
              "project_disconnected": "проект убран из списка BuildBible"}
# onboarding/kit_install.py: only the owner connects and disconnects.
KIT_KINDS = {"kit_connected": "подключён инструмент проекта", "kit_disconnected": "отключён инструмент проекта"}
# The owner gives work to an agent from the Studio and BuildBible runs it (onboarding/runs.py, A.2).
RUN_KINDS = {"agent_run_started": "владелец поручил работу агенту",
             "agent_run_finished": "агент закончил поручение",
             "agent_run_failed": "поручение агенту не выполнено",
             "agent_run_cancelled": "владелец остановил агента",
             "agent_question": "агент спрашивает владельца",
             "agent_question_answer": "владелец ответил на вопрос агента"}
# The agent on duty (onboarding/duty.py): its messages to the owner, reminders it set itself, the owner's reading.
DUTY_KINDS = {"duty_report": "агент на дежурстве сообщает",
              "duty_report_read": "владелец прочёл сообщение агента",
              "duty_follow_up_set": "агент поставил себе напоминание",
              "duty_paused": "дежурство приостановлено"}
# One-off actions the owner runs on the project from BuildBible (onboarding/actions.py).
ACTION_KINDS = {"action_done": "действие выполнено", "action_failed": "действие не удалось",
                "action_cancelled": "действие остановлено"}
QUEUE_KINDS = {"detail_changed": "изменилось описание задачи", "queue_added": "в очереди появился пункт", "queue_removed": "пункт ушёл из очереди",
               "status_changed": "изменился статус", "title_changed": "изменилась формулировка"}
# Pipelines with the owner's gates (onboarding/pipelines.py): runs, verdicts on takes with comments.
PIPELINE_KINDS = {"pipeline_started": "конвейер запущен", "pipeline_verdict": "оценка варианта",
                  "pipeline_stopped": "конвейер остановлен"}
# The conveyor (onboarding/conveyor.py): things of the project and their steps. Accepts, returns, skips,
# reopens, rechecks, removals and releases are the owner's; the rest anyone writes.
CONVEYOR_KINDS = {"thing_added": "в проекте новая вещь", "thing_changed": "вещь изменена",
                  "thing_removed": "вещь убрана из проекта", "thing_rechecked": "устаревшая вещь перепроверена",
                  "step_started": "шаг вещи начат", "step_submitted": "сдан вариант по шагу",
                  "step_checks": "автопроверки варианта", "step_comment": "комментарий к варианту",
                  "step_accepted": "шаг вещи принят", "step_redo": "шаг вещи возвращён на доработку",
                  "step_skipped": "шаг вещи пропущен", "step_reopened": "шаг вещи открыт заново",
                  "release_made": "собран выпуск"}
# A field of a thing's card filled or changed in BuildBible (onboarding/cards.py); it moves no step.
CARD_KINDS = {"card_changed": "изменена карточка вещи"}
# Every kind with its label: one table for the journal, the timeline and the Studio.
EVENT_LABELS = {**OWNER_KINDS, **QUEUE_KINDS, **AGENT_KINDS, **JOB_KINDS, **ROUTE_KINDS, **MOVE_KINDS, **KIT_KINDS,
                **RUN_KINDS, **ACTION_KINDS, **DUTY_KINDS, **PIPELINE_KINDS, **CONVEYOR_KINDS, **CARD_KINDS,
                **QUESTION_KINDS}
# Kinds both the owner and agents write: their author is shown beside them.
AUTHORED_KINDS = frozenset({**AGENT_KINDS, **JOB_KINDS, **ROUTE_KINDS, **RUN_KINDS, **ACTION_KINDS,
                            **DUTY_KINDS, **PIPELINE_KINDS, **CONVEYOR_KINDS, **CARD_KINDS, **QUESTION_KINDS})
ACK_STATUSES = ("applied", "acknowledged", "deferred")
# Version of the item id scheme in the queue snapshot. When ids are derived differently,
# the next run takes a fresh snapshot instead of reporting every item as removed and added.
SNAPSHOT_IDS = 4  # 4: a title written on two lines is read to its end; 3: a key at the start of a title is the id and is no longer part of the title
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
# An agent signs with a name the person reads: «аниматор» as well as «animator». One alphabet in a name: with two of them
# one name could be written to look like another.
AGENT_NAME = re.compile(r"(?:[A-Za-z0-9_.-]{1,80}|[А-Яа-яЁё0-9_.-]{1,80})\Z")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, data: Any, *, lasting: bool = False) -> None:
    """``lasting``: on the disk itself before the answer, not only in its cache — for a record other files depend on."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1)
            if lasting:
                stream.flush()
                os.fsync(stream.fileno())
        _replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_json(path: Path, default: Any) -> Any:
    """What the file says; ``default`` when there is none or it is damaged. One that is being replaced right now is waited for."""
    try:
        body = read_settled(path) if path.is_file() else None
        return default if body is None else json.loads(body.decode("utf-8"))
    except (OSError, ValueError):
        return default


# Task ids come from the project (table keys may be Cyrillic, '#12'): letters, digits and . _ - #,
# no path separators, not starting with a dot, so an id is also a safe evidence folder name.
TASK_ID = re.compile(r"^(?!\.)[\w.#-]{1,80}$")
_TASK_EVENT_KINDS = {"create", "cancel", "take", "checkpoint", "claim_handoff", "claim_release", "claim_recover", "result", "evidence", "queue_added", "queue_removed", "detail_changed",
                     "asset_imported", "asset_applied", "asset_undone", "job_started", "job_preview"}


def task_event_target(event: Dict[str, Any]) -> Optional[str]:
    """Return the task ID when this event can establish a task branch."""
    target = event.get("target")
    kind = event.get("kind")
    if (isinstance(target, str) and TASK_ID.fullmatch(target)
            and isinstance(kind, str) and kind in _TASK_EVENT_KINDS):
        return target
    return None


def _check_name(kind: str, value: str, pattern: "re.Pattern[str]" = SAFE_NAME) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError(f"Invalid {kind}: {value!r}")
    return value


def check_agent(name: str) -> str:
    """The name an agent signs with: the same rule for its MCP server and for the command line."""
    return _check_name("agent", name, AGENT_NAME)


def _events_file(companion: Path) -> Path:
    return companion / "events" / "events.jsonl"


@contextlib.contextmanager
def file_lock(lock_path: Path, timeout: float = 15.0, what: str = "event journal"):
    """An inter-process lock on one file. Not re-entrant: never take the same lock twice in one thread."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + timeout
    try:
        if sys.platform == "win32":
            import msvcrt
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"{what} is locked")
                    time.sleep(0.02)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


_own_journals = threading.local()


@contextlib.contextmanager
def _journal_lock(companion: Path, timeout: float = 15.0):
    """One inter-process lock for the event journal, acknowledgements and the queue snapshot.

    Several agents and the Studio write here concurrently; read-modify-write without a
    lock lets one acknowledgement overwrite another (found in review).
    The thread that holds it enters again at once: the bin keeps the journal still while it asks what the
    files are, and that question reads the journal too. Other threads and processes wait.
    """
    path = Path(companion) / "events" / ".lock"
    own, held = os.path.normcase(os.path.realpath(path)), getattr(_own_journals, "held", frozenset())
    if own in held:
        yield
        return
    with file_lock(path, timeout):
        _own_journals.held = held | {own}
        try:
            yield
        finally:
            _own_journals.held = held


def _append_locked(companion: Path, event: Dict[str, Any]) -> Dict[str, Any]:
    """Append one event; the caller holds the journal lock."""
    path = _events_file(companion)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                stream.write(b"\n")  # a torn line from a crash must not swallow the next event
        stream.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())
    return event


def read_events(companion: Path, errors: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    """Events in journal order. Unreadable lines are not hidden: their numbers go to ``errors``."""
    path = _events_file(companion)
    import stat
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return []
    if not stat.S_ISREG(mode):
        raise ValueError("BuildBible event journal is not a regular file")
    events = []
    for number, line in enumerate(path.read_bytes().splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line.decode("utf-8"))
            if (not isinstance(event, dict)
                    or any(not isinstance(event.get(key), str) for key in ("id", "kind", "by", "at", "text"))
                    or not event["id"] or not event["kind"] or not event["by"]
                    or (event.get("target") is not None and not isinstance(event["target"], str))):
                raise ValueError("Malformed event envelope")
            events.append(event)
        except ValueError:
            if errors is not None:
                errors.append(number)
    return events


def journal_errors(companion: Path) -> List[int]:
    errors: List[int] = []
    read_events(Path(companion), errors)
    return errors


def _record(companion: Path, by: str, kind: str, target: Optional[str], text: str,
            event_id: Optional[str] = None, **fields: Any) -> Dict[str, Any]:
    event = {"id": event_id or "e-" + uuid.uuid4().hex, "at": _now(), "by": by, "kind": kind,
             "target": target, "text": text.strip(), **{k: v for k, v in fields.items() if v is not None}}
    companion = Path(companion)
    with _journal_lock(companion):
        return _append_locked(companion, event)


def record_checked(companion: Path, by: str, kind: str, target: Optional[str], text: str,
                   check, **fields: Any) -> Dict[str, Any]:
    """Like ``_record``, but ``check(events)`` sees the journal and may refuse (raise) under the same lock."""
    event = {"id": "e-" + uuid.uuid4().hex, "at": _now(), "by": by, "kind": kind,
             "target": target, "text": text.strip(), **{k: v for k, v in fields.items() if v is not None}}
    companion = Path(companion)
    with _journal_lock(companion):
        check(read_events(companion))
        return _append_locked(companion, event)


def record_owner_event(companion: Path, kind: str, target: Optional[str], text: str,
                       ref: Optional[str] = None, *, require_current_result: bool = False,
                       extra: Optional[Dict[str, Any]] = None,
                       check: Optional[Callable[[List[Dict[str, Any]]], None]] = None) -> Dict[str, Any]:
    """``ref`` names the agent result an accept or return decides on: the owner decides on
    what they saw, not on whatever was handed in last. ``extra``: what goes with such a decision (``answers.py``);
    ``check`` sees the journal under its lock and refuses by raising."""
    if kind not in OWNER_KINDS or kind in RESERVED_OWNER_KINDS:
        raise ValueError(f"Unknown owner event kind: {kind}")
    if kind in ("accept", "return") and not ref:
        raise ValueError("accept and return must name the result they decide on")
    event_id = uuid.uuid4().hex
    if kind == "create" and not target:
        target = "new-" + event_id[:8]  # a task the owner adds gets an id agents can take
    if kind in ("accept", "return", "cancel") and target:
        from .claims import claim_state
        from .queue_identity import assert_identity
        companion = Path(companion)
        # A stale result ref remains harmless history as before; an explicitly
        # stopped or conflicting assignment must not produce a success response.
        with _journal_lock(companion):
            errors: List[int] = []
            events = read_events(companion, errors)
            if errors:
                raise ValueError("Cannot decide a result with a damaged event journal.")
            queue_label = assert_identity(companion, target, events, allow_existing_owner_decision=True)
            if kind in ("accept", "return"):
                current = claim_state(events, target)
                status = current["status"]
                if status in ("cancelled", "conflict"):
                    raise ValueError(f"{target}: {status}; reload task_status before deciding.")
                if check:
                    check(events)
                if require_current_result and current["result_id"] != ref:
                    raise ValueError(f"{target}: result changed since review; reload before deciding.")
            event = {"id": "e-" + event_id, "at": _now(), "by": "owner", "kind": kind,
                     "target": target, "text": text.strip()}
            if ref is not None:
                event["ref"] = ref
            if queue_label:
                event["queue_label"] = queue_label
            event.update({k: v for k, v in (extra or {}).items() if v is not None and k not in event})
            return _append_locked(companion, event)
    return _record(companion, "owner", kind, target, text, event_id="e-" + event_id, ref=ref)


def record_agent_event(companion: Path, agent: str, kind: str, target: str, text: str,
                       **fields: Any) -> Dict[str, Any]:
    if kind not in AGENT_KINDS:
        raise ValueError(f"Unknown agent event kind: {kind}")
    by = f"agent:{check_agent(agent)}"
    from .claims import append_work_event, claim_task
    if kind == "take":
        return claim_task(companion, by, target, text, **fields)
    if kind in ("evidence", "result"):
        return append_work_event(companion, by, kind, target, text, **fields)
    # Specialized operations must not be manufactured through the generic writer.
    raise ValueError(f"Use the dedicated task operation for {kind}")


def source_path(companion: Path, source_id: str) -> Path:
    """Local path of a source registered in the companion's project definition."""
    project = _read_json(Path(companion) / ".buildbible" / "project.json", {})
    for source in project.get("sources", []):
        if source["source_id"] == source_id:
            return Path(source["uri_or_path"])
    raise ValueError(f"Source '{source_id}' is not registered in {companion}")


def said_titles(events: List[Dict[str, Any]]) -> Dict[str, str]:
    """The last name the journal gave every task."""
    return {e["target"]: e["text"] for e in events
            if e["kind"] in ("create", "own_text", "queue_added", "queue_removed", "title_changed") and e.get("target")}


def task_titles(companion: Path, events: List[Dict[str, Any]]) -> Dict[str, str]:
    """The last known name of every task in one line, also of those that have left the project's file.
    Quick: the project itself is not read."""
    seen = _read_json(Path(companion) / "events" / "queue_snapshot.json", None) or {}
    titles = {**said_titles(events), **{k: v.get("title") for k, v in (seen.get("items") or {}).items() if isinstance(v, dict)}}
    return {k: str(v).strip().split("\n")[0] for k, v in titles.items() if v and str(v).strip()}


def _canonical(companion: Path):
    mapping = _read_json(companion / "onboarding" / "mapping.json", {})
    rel = (mapping.get("queue") or {}).get("canonical")
    if not rel:
        return None, None
    return source_path(companion, mapping["source_id"]), rel


def canonical_queue(companion: Path, *, include_closed: bool = False) -> Optional[Dict[str, Any]]:
    root, rel = _canonical(companion)
    return queue_items(root, rel, include_closed=include_closed) if root is not None else None


def _queue_items_for_snapshot(queue: Dict[str, Any]) -> Dict[str, Any]:
    return {i["id"]: {"status": i.get("raw_status") or i["status"], "title": i["title"], "line": i["line"],
                       "title_hash": i.get("title_hash"), "detail_hash": i.get("detail_hash"),
                       "detail": i.get("detail", "")} for i in queue["items"]}


def _previous_snapshot(companion: Path, rel: str) -> Optional[Dict[str, Any]]:
    previous = _read_json(companion / "events" / "queue_snapshot.json", None)
    if (not isinstance(previous, dict) or previous.get("queue") != rel
            or previous.get("ids") != SNAPSHOT_IDS or not isinstance(previous.get("items"), dict)):
        return None
    if not all(isinstance(v, dict) and "title" in v and "status" in v for v in previous["items"].values()):
        return None
    return previous["items"]


def _queue_delta(rel: str, old: Dict[str, Any], items: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Deterministic event envelopes without time or side effects, shared by preview and import."""
    found = [("queue_added", i, items[i]["title"]) for i in items if i not in old]
    for ident in items:
        if ident not in old:
            continue
        if old[ident]["status"] != items[ident]["status"]:
            found.append(("status_changed", ident, f"{old[ident]['status']} \u2192 {items[ident]['status']}: {items[ident]['title']}"))
        if (old[ident]["title"] != items[ident]["title"]
                or (old[ident].get("title_hash") and old[ident]["title_hash"] != items[ident]["title_hash"])):
            found.append(("title_changed", ident, items[ident]["title"]))
        if old[ident].get("detail_hash") and old[ident]["detail_hash"] != items[ident]["detail_hash"]:
            found.append(("detail_changed", ident, f"{items[ident]['title']}: requirements changed; read {rel}:{items[ident]['line']}. {items[ident]['detail']}".rstrip()))
    found += [("queue_removed", i, old[i]["title"]) for i in old if i not in items]
    revision = hashlib.sha1(json.dumps(old, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    result = []
    for kind, ident, text in found:
        identity_text = text
        if kind == "detail_changed":
            identity_text = items[ident]["detail_hash"]
        elif kind == "title_changed" and old[ident]["title"] == items[ident]["title"]:
            identity_text = items[ident]["title_hash"]
        event_id = "q-" + hashlib.sha1(f"{rel}|{revision}|{kind}|{ident}|{identity_text}".encode("utf-8")).hexdigest()[:32]
        event = {"id": event_id, "by": f"queue:{rel}", "kind": kind, "target": ident, "text": text}
        if kind == "status_changed":
            event["status_from"], event["status_to"] = old[ident]["status"], items[ident]["status"]
        if kind == "detail_changed":
            event["detail_hash"], event["detail_from"] = items[ident]["detail_hash"], old[ident]["detail_hash"]
        result.append(event)
    return result


def queue_delta_preview(companion: Path, queue: Optional[Dict[str, Any]], journal: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Read-only estimate against the last stored snapshot, never import or acknowledge."""
    result = {"status": "not_configured", "unjournaled_count": None, "snapshot_delta_count": None}
    if queue is None:
        return result
    if queue.get("unreadable"):
        return {**result, "status": "unreadable"}
    old = _previous_snapshot(Path(companion), queue["path"])
    if old is None:
        return {**result, "status": "baseline_required"}
    delta = _queue_delta(queue["path"], old, _queue_items_for_snapshot(queue))
    known = {e["id"] for e in journal}
    count = sum(e["id"] not in known for e in delta)
    # Old snapshots cannot tell whether a detail changed before the new schema.
    if any(not item.get("detail_hash") or not item.get("title_hash") for item in old.values()):
        return {**result, "status": "baseline_required", "known_delta_lower_bound": count}
    return {"status": "known", "unjournaled_count": count, "snapshot_delta_count": len(delta)}


def pending_source_notice(companion: Path) -> str:
    try:
        queue = canonical_queue(companion)
        errors: List[int] = []
        events = read_events(companion, errors)
        if errors:
            return "Journal damaged; direct queue changes cannot be established."
        delta = queue_delta_preview(companion, queue, events)
    except (OSError, ValueError, KeyError, TypeError):
        return "Canonical queue status unavailable; journal count is not a complete change count."
    if delta["status"] == "unreadable":
        return "Canonical queue unreadable; only already-journaled changes are shown. Do not assume no direct edits."
    if delta["status"] == "not_configured":
        return "No canonical queue configured; only already-journaled changes are shown."
    if delta["status"] == "baseline_required":
        return "Canonical queue baseline is unknown; import a healthy snapshot before assuming no direct edits."
    if delta["unjournaled_count"]:
        return "Canonical queue changed after refresh; call pending_changes again before choosing work."
    return ""


def detect_queue_changes(companion: Path) -> List[Dict[str, Any]]:
    """Turn direct edits into events under one lock before advancing the snapshot.

    IDs are deterministic from the previous snapshot and full change content;
    retry after a failed append/snapshot does not lose or duplicate changes.
    The first observation only establishes a baseline.
    """
    companion = Path(companion)
    snap_path = companion / "events" / "queue_snapshot.json"
    with _journal_lock(companion):
        # Never capture source state before the lock: a delayed older poll
        # must not overwrite a newer snapshot or create phantom removals.
        queue = canonical_queue(companion)
        if queue is None or queue.get("unreadable"):
            return []
        rel = queue["path"]
        items = _queue_items_for_snapshot(queue)
        errors: List[int] = []
        journal = read_events(companion, errors)
        if errors:
            return []  # preserve snapshot and journal on incomplete history
        old = _previous_snapshot(companion, rel)
        snapshot = {"queue": rel, "ids": SNAPSHOT_IDS, "items": items}
        if old is None:
            _write_json(snap_path, snapshot)
            return []
        known = {e["id"] for e in journal}
        appended = [_append_locked(companion, {**e, "at": _now()})
                    for e in _queue_delta(rel, old, items) if e["id"] not in known]
        if items != old:
            _write_json(snap_path, snapshot)
        return appended


def _acks_file(companion: Path, agent: str) -> Path:
    return companion / "events" / "acks" / f"{check_agent(agent)}.json"


def ack(companion: Path, agent: str, event_ids: List[str], status: str) -> Dict[str, str]:
    if status not in ACK_STATUSES:
        raise ValueError(f"Status must be one of {ACK_STATUSES}")
    companion = Path(companion)
    path = _acks_file(companion, agent)
    with _journal_lock(companion):
        known = {e["id"] for e in read_events(companion)}
        unknown = [e for e in event_ids if e not in known]
        if unknown:
            raise ValueError(f"Unknown events: {', '.join(unknown)}")
        acks = _read_json(path, {})
        acks.update({e: status for e in event_ids})  # repeating the same ack changes nothing
        _write_json(path, acks)
    return acks


def taken_back(events: List[Dict[str, Any]]) -> set:
    """Ids of the owner's decisions on questions that he took back: they are not in force."""
    return {e["ref"] for e in events if e.get("kind") == "question_reopened" and e.get("by") == "owner" and e.get("ref")}


def pending(companion: Path, agent: str, errors: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    acks = _read_json(_acks_file(Path(companion), agent), {})
    own = f"agent:{agent}"  # an agent is not told about what it did itself
    events = read_events(Path(companion), errors)
    void = taken_back(events)  # told of by the event that took them back, not as answers to act on
    return [e for e in events
            if e.get("by") != own and acks.get(e["id"]) in (None, "deferred") and e["id"] not in void
            and not e.get("private")]  # "only for me": the owner's private items never reach an agent


def _author(event: Dict[str, Any]) -> str:
    """Who did a take/evidence/result: an agent must not read the owner's own work as another agent's."""
    if event["kind"] not in AUTHORED_KINDS:
        return ""
    who = "владелец" if event["by"] == "owner" else "агент " + event["by"].removeprefix("agent:")
    if event.get("evidence_kind") == "manual":
        return f" ({who}; ручное свидетельство, не тест)"
    return f" ({who})"


FEW = 60  # changes shown at once: a longer list is not read, and the owner's words drown in it
NEWEST = 20  # of what other agents did, when there is more


def pending_identity_notice(companion: Path, pending_events: List[Dict[str, Any]]) -> str:
    """Explain raw journal references without replacing events or their ACK IDs."""
    targets = {e.get("target") for e in pending_events if e.get("target")}
    if not targets:
        return ""
    from .queue_identity import queue_identities
    try:
        errors: List[int] = []
        events = read_events(companion, errors)
        queue = canonical_queue(companion, include_closed=True)
        if errors or not queue or queue.get("unreadable"):
            return ""
        identities = queue_identities(companion, queue, events)
    except (OSError, ValueError, TypeError, KeyError):
        return ""
    lines = []
    for identity in identities:
        related = set(identity["related_ids"])
        if not (targets & related):
            continue
        if identity["requires_owner"]:
            lines.append(f"IDENTITY {identity['label']}: ambiguous task references; ask owner to reconcile, do not claim or merge.")
        elif identity["history_ids"] and (any(qid != identity["effective_id"] for qid in identity["queue_ids"])
                                          or any(t != identity["effective_id"] for t in (targets & related))):
            current = ", ".join(identity["queue_ids"])
            lines.append(f"IDENTITY {identity['label']}: current queue row {current}, working task {identity['effective_id']}; "
                         "the raw remove/add references are not a cancellation or replacement of the existing task. "
                         "Keep the current claim and acknowledge each original event ID.")
        if len(lines) >= 12:
            break
    return "\n".join(lines)


def render_changes(events: List[Dict[str, Any]], agent: str, errors: Optional[List[int]] = None, everything: bool = True,
                   companion: Optional[Path] = None) -> str:
    """The list for an agent. Without ``everything`` a long one keeps all of the owner's changes and the newest of the rest.
    With ``companion`` pictures of his marks are named by their whole path."""
    count, hidden = len(events), 0
    if not everything and count > FEW:
        rest = [e["id"] for e in events if e.get("by") != "owner" and e.get("kind") not in QUEUE_KINDS][:-NEWEST]
        events, hidden = [e for e in events if e["id"] not in set(rest)], len(rest)
    warning = (f"**Журнал событий повреждён: не читаются строки {', '.join(map(str, errors))}.** "
               "Список ниже может быть неполным — сообщи владельцу.\n\n") if errors else ""
    if not events:
        return warning + f"Для агента `{agent}` новых изменений нет.\n"
    names = EVENT_LABELS
    from .answers import marks_told
    lines = ([warning.rstrip()] if warning else []) + [f"# Изменения для агента `{agent}`: {count}", "",
             "Учти в текущей работе в рамках поручения. Отменённое не продолжай. После учёта отметь исходные ID через "
             "MCP acknowledge(event_ids, status=applied|acknowledged|deferred), либо "
             f"`buildbible ack <спутник> --agent {agent} --status applied|acknowledged|deferred <id>…`", ""]
    for e in events:
        target = f" `{e['target']}`" if e.get("target") else ""
        files = (f" [файлы снимка: `{e['path']}` (preview.png — с разметкой, original.png — без, snapshot.json — фигуры и контекст)]"
            if e["kind"] == "snapshot_added" and e.get("path") else "")
        called = f" «{e['task_title']}»" if e.get("task_title") else ""
        marks = "".join(f"\n  {line}" for line in marks_told(e.get("marks") or [], companion).splitlines())
        lines.append(f"- `{e['id']}` {e['at'][:16].replace('T', ' ')} — {names.get(e['kind'], e['kind'])}{target}{called}"
                     f"{_author(e)}: {e['text']}{files}{marks}")
    if hidden:
        lines += ["", f"Не показано более старых записей других агентов: {hidden}. Все изменения владельца — выше. "
                      "Целиком: `pending_changes(everything=true)` или `buildbible changes … --all`."]
    return "\n".join(lines) + "\n"


def _signature(companion: Path) -> List[Any]:
    root, rel = _canonical(companion)
    sig: List[Any] = []
    for path in (_events_file(companion), (root / rel) if root else None):
        try:
            st = path.stat() if path else None
            sig.append([st.st_mtime_ns, st.st_size] if st else None)
        except OSError:
            sig.append(None)
    return sig


# Owner items that make an agent stop-and-handle at the end of its turn (not runs/jobs the owner started).
STOP_KINDS = frozenset(OWNER_KINDS) | {"stage_verify_requested", "stage_said_withdrawn", "agent_question_answer", "question_reopened"}


def _kinds_summary(events: List[Dict[str, Any]]) -> str:
    """Compact facts about owner items for the chat: kinds, targets, snapshot folders; never the owner's text."""
    names = {**OWNER_KINDS, **ROUTE_KINDS, **RUN_KINDS, **QUESTION_KINDS}
    parts = []
    for e in events:
        if e.get("by") != "owner":
            continue
        part = names.get(e["kind"], e["kind"]) + (f" `{e['target']}`" if e.get("target") else "")
        if e["kind"] == "snapshot_added" and e.get("path"):
            part += f" (файлы: `{e['path']}`)"
        parts.append(part)
    return "; ".join(parts[:8]) + (f"; ещё {len(parts) - 8}" if len(parts) > 8 else "")


def hook(companion: Path, agent: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Claude Code / Codex hook for one project: SessionStart, UserPromptSubmit and Stop share one entry
    point (``hook_dispatch`` picks the project). ``PostToolUse`` is still answered for hooks installed
    before 14.11.2026; new connections do not install it, because it ran after every tool call.

    Injects counts and the command to read the changes, never the owner's text: the
    agent reads it deliberately and the context stays small. ``UserPromptSubmit`` reaches an
    agent whose chat waits for the owner; ``Stop`` holds the end of a turn once when owner
    items arrived during it (never when ``stop_hook_active``: the client already continued once).
    """
    companion = Path(companion)
    event_name = payload.get("hook_event_name") or "PostToolUse"
    if not _cwd_belongs(companion, payload.get("cwd")):
        return {}  # hooks are installed per user: stay silent in other projects
    sid = payload.get("session_id")
    if isinstance(sid, str) and SAFE_NAME.fullmatch(sid) and not payload.get("agent_id"):
        try:
            from .mcp_presence import hook as observe_hook
            observe_hook(companion, agent, event_name, sid)
        except Exception:
            pass  # The optional display cannot block the owner's change notifications.
    if event_name == "Stop" and payload.get("stop_hook_active"):
        return {}  # loop prevention: the turn was already continued by a Stop hook
    session = payload.get("session_id")
    session = session if isinstance(session, str) and SAFE_NAME.match(session) else "default"
    state_path = companion / "events" / "sessions" / f"{check_agent(agent)}-{session}.json"
    state = _read_json(state_path, {})
    sig = _signature(companion)
    if event_name in ("PostToolUse",) and state.get("signature") == sig:
        return {}
    errors: List[int] = []
    try:
        ch_errors: List[int] = []
        read_events(companion, ch_errors)
        if not ch_errors:
            detect_queue_changes(companion)
        waiting = pending(companion, agent, errors)
        queue_notice = pending_source_notice(companion)
    except (OSError, ValueError, KeyError, TypeError):
        return {"hookSpecificOutput": {"hookEventName": event_name,
                "additionalContext": "BuildBible: project journal unavailable; do not assume there are no pending changes. Inspect agent_entry and ask the owner if blocked."}} if event_name != "Stop" else {}
    announced = set(state.get("announced", []))
    fresh = [e for e in waiting if e["id"] not in announced]
    skip = set(state.get("stop_skip", []))  # shown at start / in the chat, or already held once by Stop
    new_state = {"signature": _signature(companion), "announced": [e["id"] for e in waiting][-5000:]}
    if event_name == "Stop":
        held = [e for e in waiting if e.get("by") == "owner" and e["kind"] in STOP_KINDS and e["id"] not in skip]
        new_state["stop_skip"] = sorted(skip | {e["id"] for e in held})[-5000:]
        _write_json(state_path, new_state)
        if not held:
            return {}
        return {"decision": "block",
                "reason": (f"BuildBible: за время работы от владельца пришло {len(held)}: {_kinds_summary(held)}. "
                           f"Список — инструмент pending_changes или команда buildbible changes {companion} "
                           f"--agent {agent}; после учёта — acknowledge (buildbible ack).")}
    shown = waiting if event_name == "SessionStart" else fresh
    if event_name in ("SessionStart", "UserPromptSubmit"):
        new_state["stop_skip"] = sorted(skip | {e["id"] for e in shown})[-5000:]
    else:
        new_state["stop_skip"] = sorted(skip)
    _write_json(state_path, new_state)
    if not shown:
        if event_name == "SessionStart":
            # A fresh agent also needs orientation when the project is quiet.
            return {"hookSpecificOutput": {"hookEventName": event_name,
                    "additionalContext": (f"BuildBible: connected project {companion}; first call this project\'s agent_entry. "
                                          + ("Journal damaged; pending changes unknown." if errors else queue_notice or "No pending changes."))}}
        if errors:
            return {"hookSpecificOutput": {"hookEventName": event_name,
                    "additionalContext": "BuildBible: journal damaged; pending changes unknown. Inspect agent_entry."}}
        if queue_notice and event_name == "UserPromptSubmit":
            return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": "BuildBible: " + queue_notice}}
        return {}
    by_owner = sum(e["by"] == "owner" for e in shown)
    # Stated as facts: imperative system-like text in hook output can trip injection defences.
    text = (f"BuildBible: {len(shown)} неучтённых изменений по этому проекту"
            + (f", из них от владельца {by_owner}" if by_owner else "")
            + (f" ({_kinds_summary(shown)})" if event_name == "UserPromptSubmit" and by_owner else "")
            + f". Список — инструмент pending_changes или команда buildbible changes {companion} --agent {agent}; "
            "отметка учтённого — acknowledge (buildbible ack). Порядок работы описан в skill buildbible-session."
            + (" Журнал событий BuildBible повреждён." if errors else ""))
    if event_name == "SessionStart":
        text = "BuildBible first call: agent_entry (connection scope and workflow). " + text
    if queue_notice:
        text += " " + queue_notice
    return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}}


def _cwd_depth(companion: Path, cwd: str) -> Optional[int]:
    """How deep the project's source that holds ``cwd`` lies (its number of path parts), or None
    when the folder is outside every source. A nested project wins over the one around it."""
    project = _read_json(companion / ".buildbible" / "project.json", {})
    try:
        here = Path(cwd).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    best: Optional[int] = None
    for source in project.get("sources", []):
        try:
            root = Path(source["uri_or_path"]).resolve()
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            continue
        if (here == root or root in here.parents) and (best is None or len(root.parts) > best):
            best = len(root.parts)
    return best


def _cwd_belongs(companion: Path, cwd: Any) -> bool:
    """True when the agent works inside one of the project's sources (or the hook got no cwd)."""
    if not isinstance(cwd, str) or not cwd:
        return True
    return _cwd_depth(companion, cwd) is not None


HOOK_PROJECTS_SCHEMA = "buildbible.hook_projects/1"


def connected_companions(projects_file: Path, agent: str) -> List[str]:
    """Companions whose changes the shared hook reports to this agent: the list the owner's
    «Подключить агента» keeps next to the client's settings. A missing or damaged file is an empty list."""
    data = _read_json(Path(projects_file), {})
    rows = data.get("agents", {}).get(agent, []) if isinstance(data, dict) and isinstance(data.get("agents"), dict) else []
    return [row for row in rows if isinstance(row, str) and row] if isinstance(rows, list) else []


def hook_dispatch(projects_file: Path, agent: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """One hook for every connected project. The project is the one whose source folder holds the
    session's working folder; a session anywhere else gets nothing. Without a working folder in the
    payload nothing is said either: the hook cannot know whose changes to report."""
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return {}
    chosen: Optional[Tuple[int, Path]] = None
    for row in connected_companions(projects_file, agent):
        companion = Path(row)
        depth = _cwd_depth(companion, cwd)
        if depth is not None and (chosen is None or depth > chosen[0]):
            chosen = (depth, companion)
    return hook(chosen[1], agent, payload) if chosen else {}


def hook_config(projects_file: Path, agent: str, python: str = "python") -> Dict[str, Any]:
    """The client's hooks block: ONE command per event for all connected projects (``hook_dispatch``).

    The count of entries does not grow with the number of projects, and nothing runs after every
    tool call: the agent hears about changes when a session starts, with each owner prompt and, for
    owner items that arrived during a turn, before the turn ends (``Stop``).
    """
    # The agent name ends up in a command line the owner pastes into client settings.
    check_agent(agent)
    entry_script = Path(__file__).resolve().parents[3] / "tools" / "buildbible_entry.py"
    runner = f'"{python}" "{entry_script}"' if entry_script.is_file() else f'"{python}" -m buildbible.cli'
    command = f'{runner} hook --agent {agent} --projects "{Path(projects_file).resolve()}"'
    entry = [{"hooks": [{"type": "command", "command": command, "timeout": 5}]}]
    # UserPromptSubmit and Stop take no matcher in Claude Code and Codex.
    return {"hooks": {"SessionStart": [{"matcher": "startup|resume|compact", **entry[0]}],
                      "UserPromptSubmit": [dict(entry[0])],
                      "Stop": [dict(entry[0])]}}
