"""C.1/C.3: a project's route and stage work, independent of its domain.

Plans are immutable content-addressed JSON. The last owner ``route_set`` chooses
one; progress is derived from the existing work journal, never a second database.
Submissions use the shared work service; C.4 supplies its UI and agent adapters.

The architect's C.1 policy deliberately preserves acceptance by qualified stage
ID across route changes. It does not certify a changed stage definition again.
``done`` means all terminal IDs are accepted; it is not automatic test evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from ..storage.safe_io import atomic_update_file_cas, is_inside
from ..tracks.service import ProductionTracks, TrackLink
from .changes import (
    AGENT_NAME, TASK_ID, _append_locked, _journal_lock, _now, _record, canonical_queue, read_events, record_checked,
    task_event_target,
)
from .work import kinds_of, record_manual_work, report, work_state

QUALIFIED = re.compile(r"[a-z][a-z0-9_]*:[a-z][a-z0-9_]*")
TARGET = re.compile(r"stage\.([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)")
SHA = re.compile(r"[0-9a-f]{64}")
PLAN_LIMIT = 8 * 1024 * 1024
_ANY_PLAN = object()


def stage_target(qualified_id: str) -> str:
    """A stage is a shared work target, with no separate result/decision store."""
    if not isinstance(qualified_id, str) or not QUALIFIED.fullmatch(qualified_id):
        raise ValueError("Expected a qualified stage ID: track:stage")
    target = "stage." + qualified_id.replace(":", ".")
    if not TASK_ID.fullmatch(target):
        raise ValueError("Stage ID is too long for the shared task journal")
    return target


def stage_of(target: str) -> Optional[str]:
    """Inverse for stage tasks; ordinary queue IDs are not stage tasks."""
    if not isinstance(target, str) or not TASK_ID.fullmatch(target):
        return None
    found = TARGET.fullmatch(target)
    return f"{found[1]}:{found[2]}" if found else None


def _inside(root: Path, relative: str) -> Path:
    path = root / relative
    # Static names or validated hashes only; no user paths or linked stores.
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("Linked route/rails stores are not allowed")
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError("Cannot resolve route storage") from exc
    if not is_inside(resolved, root):
        raise ValueError("Route storage must stay inside the companion")
    return path


def _events(root: Path) -> list[dict[str, Any]]:
    path = _inside(root, "events/events.jsonl")
    if not path.exists():
        return []  # querying an unconfigured project is read-only
    errors: list[int] = []
    with _journal_lock(root):
        events = read_events(root, errors)
    if errors:
        raise ValueError("Журнал событий повреждён; строки: " + ", ".join(map(str, errors)))
    if any(not all(key in e for key in ("id", "kind", "by", "at", "text")) for e in events):
        raise ValueError("Журнал событий содержит неполную запись")
    return events


def _load_plan(root: Path, digest: str) -> dict[str, Any]:
    if not isinstance(digest, str) or not SHA.fullmatch(digest):
        raise ValueError("Invalid route plan SHA in the journal")
    _inside(root, "route")
    path = _inside(root, f"route/{digest}.json")
    try:
        if not path.is_file() or path.stat().st_size > PLAN_LIMIT:
            raise ValueError("Route plan is missing or exceeds the size limit")
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError("Route plan cannot be read") from exc
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Route plan SHA mismatch: the saved plan is corrupted")
    try:
        plan = json.loads(data)
        if (not isinstance(plan, dict) or plan.get("schema_version") != "bb.track_plan/1"
                or not isinstance(plan.get("stages"), list) or not plan["stages"]
                or not plan.get("terminal_stage_ids")):
            raise ValueError()
        for stage in plan["stages"]:
            stage_target(stage["id"])
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError("Invalid saved route plan") from exc
    return plan


def _validate_task_stages(task_stages: dict[str, str], stage_ids: set[str]) -> None:
    if not isinstance(task_stages, dict):
        raise ValueError("Привязки задач должны быть словарём вида задача → этап")
    for task, stage in task_stages.items():
        if not isinstance(task, str) or not TASK_ID.fullmatch(task) or stage_of(task):
            raise ValueError(f"Недопустимый ID задачи: {task!r}")
        if not isinstance(stage, str) or stage not in stage_ids:
            raise ValueError(f"Этап {stage!r} для задачи {task} отсутствует в маршруте")


def set_route(companion: Path, by: str, goal: str, track_ids: list[str],
              links: Sequence[TrackLink] = (), *, task_stages: Optional[dict[str, str]] = None,
              expected_plan: str | None | object = _ANY_PLAN, **shape: Any) -> dict[str, Any]:
    """Assign an explicit owner route. Adapters must authenticate ``by`` themselves.

    The compiled plan is saved before its event, so an interrupted write cannot
    publish a route pointing at a partial plan. A crash before the event can leave
    an unreferenced plan file; it is not an active route and never replaces one.
    Task placement belongs to the selection event, so changes to placement leave
    the stage plan SHA and the journal of work intact. Omitting placement keeps what
    was said before (``task_words``). ``shape`` — a shorter route, stages taken out, put
    in or renamed: ``sizes``, ``cut``, ``added`` and ``titles`` of ``ProductionTracks.preview``.
    """
    if by != "owner":
        raise ValueError("Only the owner may assign a project route")
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("An explicit project goal is required")
    root = Path(companion).resolve()
    rails, folder = _inside(root, "rails"), _inside(root, "route")
    events = _events(root)  # refuse a known-corrupt journal before publishing more work
    # Explicit per-project catalog. Do not silently use another project's
    # catalog via process environment when this companion has no rails yet.
    rails.mkdir(parents=True, exist_ok=True)
    plan = ProductionTracks(catalog_dir=rails).preview(goal, track_ids, list(links), **shape)
    for stage in plan["stages"]:
        stage_target(stage["id"])
    if task_stages is not None:
        _validate_task_stages(task_stages, {stage["id"] for stage in plan["stages"]})
        if task_stages:
            queue = canonical_queue(root, include_closed=True) or {}
            known = {item["id"] for item in queue.get("items", []) + queue.get("closed", [])}
            known.update(task for event in events if (task := task_event_target(event)))
            if missing := sorted(task_stages.keys() - known):
                raise ValueError("Задачи не найдены: " + ", ".join(missing))
    data = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    if len(data) > PLAN_LIMIT:
        raise ValueError("Route plan exceeds the size limit")
    digest = hashlib.sha256(data).hexdigest()
    folder.mkdir(exist_ok=True)
    path = _inside(root, f"route/{digest}.json")

    def keep_or_create(previous: Optional[bytes]) -> bytes:
        if previous is not None and previous != data:
            raise ValueError("Content-addressed route plan was modified; refusing overwrite")
        return data

    atomic_update_file_cas(path, keep_or_create)

    def check_current(events: list[dict[str, Any]]) -> None:
        if expected_plan is _ANY_PLAN:
            return
        current = next((e.get("plan") for e in reversed(events) if e.get("kind") == "route_set"), None)
        if current != expected_plan:
            raise ValueError("Маршрут уже изменился. Обнови страницу и проверь новый маршрут")

    record_checked(root, by, "route_set", None, goal.strip(), check_current, plan=digest, task_stages=task_stages)
    return route_state(root)


def task_words(events: list[dict[str, Any]], stage_ids: Iterable[str], *, aliases: Optional[dict[str, str]] = None) -> dict[str, dict[str, dict[str, Any]]]:
    """Who put which task, and which whole section of the task file, on which of the route's stages ``stage_ids``.

    ``{"tasks": {id: word}, "sections": {title: word}}``, a word is ``{"stage", "by", "order"}``. The latest word
    stands, and an agent's never replaces the owner's. A take or a result that names its stage is such a word too.
    A word about a stage the route no longer has is silent, the owner's too: an agent may then place the task.
    It speaks again when the owner puts the stage back.
    """
    tasks: dict[str, dict[str, dict[str, Any]]] = {}  # key -> {"owner": word, "agent": word said after it}
    sections: dict[str, dict[str, dict[str, Any]]] = {}

    def say(words: dict[str, dict[str, dict[str, Any]]], key: str, stage: Any, by: str, order: int) -> None:
        if not isinstance(key, str) or not (stage is None or isinstance(stage, str)):
            return
        if words is tasks and aliases:
            key = aliases.get(key, key)
        word = {"stage": stage, "by": by, "order": order} if stage is not None else None
        if by == "owner":
            words[key] = {"owner": word}  # his word, or its absence, starts anew
        else:
            words.setdefault(key, {})["agent"] = word

    # Implicit stage binding from a take/result follows the same claim
    # reducer as work and review. Explicit task/section placement remains a
    # separate owner/agent word and keeps its existing precedence.
    from .claims import claim_state
    grouped: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        if isinstance(event.get("target"), str):
            grouped.setdefault(event["target"], []).append(event)
    claims = {target: claim_state(rows, target) for target, rows in grouped.items()}
    bound_sources = {}
    for target, claim in claims.items():
        if not claim.get("generation_required") or not claim.get("stage_binding"):
            continue
        binding = claim["stage_binding"]
        ignored = set(claim["ignored_events"])
        matching = next((e["id"] for e in reversed(grouped[target])
                         if e.get("kind") in ("take", "result") and e["id"] not in ignored
                         and e.get("task_stage") == binding.get("stage")
                         and e.get("task_stage_plan") == binding.get("plan")), None)
        if matching:
            bound_sources[target] = matching
    for order, event in enumerate(events):
        kind, by = event.get("kind"), event.get("by")
        if not isinstance(by, str) or (by != "owner" and not by.startswith("agent:")):
            continue
        if kind == "route_set" and by == "owner" and isinstance(event.get("task_stages"), dict):
            for said in tasks.values():
                said.pop("owner", None)  # the owner gave the whole list anew
            for task, stage in event["task_stages"].items():
                say(tasks, task, stage, by, order)
        elif kind in ("take", "result") and event.get("task_stage"):
            target = event.get("target")
            claim = claims.get(target) or {}
            if claim.get("status") == "conflict" or event["id"] in claim.get("ignored_events", []):
                continue
            if claim.get("generation_required") and bound_sources.get(target) != event["id"]:
                continue
            say(tasks, target, event["task_stage"], by, order)
        elif kind == "tasks_placed":
            for words, given in ((tasks, event.get("tasks")), (sections, event.get("sections"))):
                for key, stage in (given.items() if isinstance(given, dict) else ()):
                    say(words, key, stage, by, order)
    known = set(stage_ids)

    def heard(words: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        spoken = {key: next((w for who in ("owner", "agent") if (w := said.get(who)) and w["stage"] in known), None)
                  for key, said in words.items()}
        return {key: word for key, word in spoken.items() if word}

    return {"tasks": heard(tasks), "sections": heard(sections)}


def _placed_text(state: dict[str, Any], tasks: dict[str, Optional[str]], sections: dict[str, Optional[str]]) -> str:
    """One line for the journal: what went where, the longest lists cut."""
    titles = {s["id"]: s["title"] for s in state["stages"]}
    parts = []
    for stage in dict.fromkeys([*sections.values(), *tasks.values()]):
        names = [f"раздел «{title}»" if title else "задачи без раздела" for title, to in sections.items() if to == stage]
        names += [task for task, to in tasks.items() if to == stage]
        shown = ", ".join(names[:6]) + (f" и ещё {len(names) - 6}" if len(names) > 6 else "")
        parts.append(f"{shown} → " + (f"«{titles[stage]}»" if stage else "этап не указан"))
    return "; ".join(parts)


def place_tasks(companion: Path, by: str, tasks: Optional[dict[str, Optional[str]]] = None,
                sections: Optional[dict[str, Optional[str]]] = None) -> dict[str, Any]:
    """Put tasks and whole sections of the task file on stages of the route; ``None`` takes the word back.

    The task file itself is not touched. An agent does not move what the owner placed: such items are
    left where they are and named in ``kept``. Adapters authenticate ``by``.
    """
    if by != "owner" and not (isinstance(by, str) and by.startswith("agent:") and AGENT_NAME.fullmatch(by[6:])):
        raise ValueError("Expected owner or agent:<name> as the author")
    tasks, sections = dict(tasks or {}), dict(sections or {})
    if not tasks and not sections:
        raise ValueError("Не названо ни одной задачи и ни одного раздела")
    root = Path(companion).resolve()
    with _journal_lock(root):
        # The route and queue must be observed under the same writer lock as
        # the placement. Do not write into a stale plan or incomplete journal.
        _inside(root, "events/events.jsonl")
        errors: list[int] = []
        events = read_events(root, errors)
        if errors:
            raise ValueError("Cannot place tasks with a damaged event journal.")
        state = route_state(root, _snapshot=events)
        if state["plan"] is None:
            raise ValueError("Маршрут не задан: сначала его задаёт владелец в мастере")
        stage_ids = [s["id"] for s in state["stages"]]
        for stage in {*tasks.values(), *sections.values()} - {None}:
            if stage not in stage_ids:
                raise ValueError(f"В маршруте нет этапа {stage!r}. Есть: " + ", ".join(stage_ids))
        queue = canonical_queue(root, include_closed=True) or {}
        if queue.get("unreadable"):
            raise ValueError("Canonical queue unreadable; cannot place tasks until it is reconciled.")
        from .queue_identity import queue_view
        queue = queue_view(root, queue, events) or {}
        aliases = queue.get("identity_aliases", {})
        conflicts = set(queue.get("identity_conflicts", []))
        if any(task in aliases or task in conflicts for task in tasks):
            raise ValueError("Alternate or disputed queue identity; refresh task_status and reconcile before placement.")
        items = queue.get("items", []) + queue.get("closed", [])
        # Cooperating writers cannot change the journal under this lock;
        # still fail closed if an external writer damages/replaces it.
        errors = []
        latest = read_events(root, errors)
        if errors or latest != events:
            raise ValueError("Cannot place tasks with a damaged or changing event journal.")
        known = {item["id"] for item in items} | {task for event in events if (task := task_event_target(event))}
        if missing := sorted(str(t) for t in tasks if t not in known or stage_of(t)):
            raise ValueError("Задачи не найдены: " + ", ".join(missing[:20]))
        words = task_words(events, stage_ids, aliases=aliases)
        titles = {item.get("section") or "" for item in items} | words["sections"].keys()
        if unknown := sorted(repr(s) for s in sections if s not in titles):
            raise ValueError("В файле задач нет таких разделов: " + ", ".join(unknown[:20]))
        kept = {"tasks": [], "sections": []}
        if by != "owner":
            for name, given in (("tasks", tasks), ("sections", sections)):
                kept[name] = [key for key in given if (words[name].get(key) or {}).get("by") == "owner"]
                for key in kept[name]:
                    del given[key]
        event = None
        if tasks or sections:
            event = _append_locked(root, {
                "id": "e-" + uuid.uuid4().hex, "at": _now(), "by": by, "kind": "tasks_placed", "target": None,
                "text": _placed_text(state, tasks, sections), "tasks": tasks, "sections": sections})
    return {"event": event, "kept": kept}


def _stage_status(stage: dict[str, Any], work: Optional[dict[str, Any]],
                  accepted: set[str]) -> dict[str, Any]:
    blocked = [prior for prior in stage["requires"] if prior not in accepted]
    claim = (work or {}).get("claim") or {}
    claim_status = claim.get("status")
    if claim_status == "cancelled":
        status = "cancelled"
    elif claim_status == "conflict":
        status = "blocked"
    elif claim.get("generation_required") and claim_status == "free":
        status = "waiting" if blocked else "open"
    elif work and work.get("decision"):
        status = "accepted" if work["decision"]["kind"] == "accept" else "in_work"
    elif work and work.get("result"):
        status = "submitted"
    elif work and (work.get("agent") or work.get("evidence")):
        status = "in_work"
    else:
        status = "waiting" if blocked else "open"
    # A kind counts only when the author named it (``evidence_type``) on an evidence entry or
    # on the submitted result. Never guessed from text; older entries without it count for none.
    # Naming a kind is a statement, not a test: it never sets ``checks_passed``.
    row = work or {}
    active_evidence = row.get("evidence", [])
    active_result = row.get("result") or {}
    if claim.get("generation_required"):
        ident = claim.get("claim_id")
        if not ident or claim_status in ("free", "cancelled", "conflict"):
            active_evidence, active_result = [], {}
        else:
            active_evidence = [e for e in active_evidence if e.get("claim_id") == ident]
            if active_result.get("claim_id") != ident:
                active_result = {}
    named = {kind for e in [*active_evidence, active_result] for kind in kinds_of(e.get("evidence_type"))}
    present = [kind for kind in stage["evidence_types"] if kind in named]
    return {**stage, "target": stage_target(stage["id"]), "status": status,
            "blocked_by": blocked, "work": work, "present_evidence_types": present,
            "missing_evidence_types": [kind for kind in stage["evidence_types"] if kind not in present]}


VERDICTS = ("confirmed", "missing", "contradicts")


def _verify_states(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Reduce owner requests and their answers; a new request has its own identity.

    A route/position replacement or withdrawal cancels pending requests. New
    confirmed results carry the request ID on the result itself, so a crash
    before its separate historical report cannot lose the confirmed state.
    Older journals retain their existing request/report interpretation.
    """
    found: dict[str, dict[str, Any]] = {}
    for e in events:
        kind, by = e.get("kind"), e.get("by", "")
        stage = stage_of(e.get("target"))
        if by == "owner" and kind in ("route_set", "route_position"):
            found = {key: value for key, value in found.items() if value["state"] != "requested"}
            continue
        if by == "owner" and kind == "stage_said_withdrawn":
            if (found.get(stage) or {}).get("state") == "requested":
                found.pop(stage, None)
            continue
        if stage is None:
            continue
        previous = found.get(stage) or {}
        request_id = previous.get("request_id")
        scoped_request = bool(previous.get("scoped_request"))
        if kind == "stage_verify_requested" and by == "owner":
            state, result, evidence = "requested", None, []
            request_id = e["id"]
            scoped_request = bool(e.get("route_event") and e.get("position_event"))
        elif kind == "result" and by.startswith("agent:") and e.get("verification_request_id"):
            if e["verification_request_id"] != request_id or previous.get("state") != "requested":
                continue
            state, result, evidence = "confirmed", e["id"], e.get("files") or []
        elif (kind == "stage_verify_report" and by.startswith("agent:") and e.get("verdict") in VERDICTS):
            if not request_id or ((scoped_request or e.get("request_id")) and e.get("request_id") != request_id):
                continue
            state = e["verdict"]
            result = e.get("ref") if isinstance(e.get("ref"), str) else None
            evidence = e.get("evidence") or []
        else:
            continue
        evidence = [{"path": str(i.get("path")), "note": str(i.get("note", ""))}
                    for i in evidence if isinstance(i, dict) and i.get("path")] if isinstance(evidence, list) else []
        found[stage] = {"state": state, "at": e.get("at"), "by": by, "text": e.get("text", ""),
                         "evidence": evidence, "result_id": result, "request_id": request_id,
                         "scoped_request": scoped_request}
    return found


def route_state(companion: Path, *, _snapshot: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """Read one journal snapshot. Catalog edits do not rewrite saved route history.

    Removed stage definitions stay visible with their latest shared work status.
    No claims of installation, executed checks or owner acceptance are invented.
    """
    root = Path(companion).resolve()
    # Internal callers holding the journal lock reuse their validated event
    # snapshot. The normal read path acquires the lock itself; never re-enter.
    events = _events(root) if _snapshot is None else _snapshot
    selections = [e for e in events if e["kind"] == "route_set"]
    if any(e["by"] != "owner" for e in selections):
        raise ValueError("Route journal contains a non-owner assignment")
    if not selections:
        return {"schema_version": "bb.route_state/1", "status": "unset", "message": "Маршрут не задан",
                "plan": None, "route_event": None, "goal": None, "track_ids": [], "stages": [],
                "current": [], "accepted": [], "effective_accepted": [], "terminal_stage_ids": [], "done": False,
                "history": [], "removed_stages": [], "task_stages": {}}
    plans: dict[str, dict[str, Any]] = {}
    definitions: dict[str, dict[str, Any]] = {}
    history = []
    for event in selections:
        digest = event.get("plan")
        if not isinstance(digest, str) or not SHA.fullmatch(digest):
            raise ValueError("Invalid route plan SHA in the journal")
        if digest not in plans:
            plans[digest] = _load_plan(root, digest)
        saved = plans[digest]
        definitions.update({s["id"]: s for s in saved["stages"]})
        stage_ids = [s["id"] for s in saved["stages"]]
        if "task_stages" in event:
            _validate_task_stages(event["task_stages"], set(stage_ids))
        history.append({"event_id": event["id"], "at": event["at"], "by": event["by"],
                        "plan": digest, "goal": saved["goal"],
                        "stage_ids": stage_ids})
    # Use the same reducer as Studio/MCP; only owner decisions are authoritative.
    activity = [e for e in events if stage_of(e.get("target")) is not None
                and (e["kind"] not in ("accept", "return") or e["by"] == "owner")]
    work = work_state(activity)
    accepted = {stage_of(target) for target, row in work.items()
                if (row.get("decision") or {}).get("kind") == "accept"
                and (row.get("claim") or {}).get("status") not in ("cancelled", "conflict")}
    chosen = selections[-1]
    plan = plans[chosen["plan"]]
    # An explicit return of a previously accepted prerequisite suspends
    # completion of the dependent path until it is accepted again. Keep
    # historical owner decisions AND the existing C.1 plan-rebuild contract:
    # newly introduced (never-accepted) stages do not erase terminal acceptance.
    reopened = {s["id"] for s in plan["stages"]
                if (work.get(stage_target(s["id"]), {}).get("claim") or {}).get("reopened_accepted")}
    affected = set(reopened)
    for _ in plan["stages"]:
        blocked = {s["id"] for s in plan["stages"] if any(req in affected for req in s["requires"])}
        if blocked <= affected:
            break
        affected.update(blocked)
    effective_accepted = accepted - affected
    stages = [_stage_status(s, work.get(stage_target(s["id"])), effective_accepted) for s in plan["stages"]]
    verify = _verify_states(events)
    for row in stages:  # ``said`` is filled in by brief.route_view, which knows the owner's position
        row["said"], row["verify"] = False, verify.get(row["id"])
    current_ids = {s["id"] for s in stages}
    # A stage keeps its ID when the route is rebuilt, so a task stays where it was put while that stage is there.
    from .queue_identity import queue_view
    try:
        queue = queue_view(root, canonical_queue(root, include_closed=True), events) or {}
    except (OSError, ValueError, KeyError, TypeError):
        queue = {}  # saved route remains readable; no inferred identity mapping
    task_stages = {task: word["stage"] for task, word in task_words(events, current_ids, aliases=queue.get("identity_aliases"))["tasks"].items()
                   if word["by"] == "owner"}
    removed = [_stage_status(s, work.get(stage_target(s["id"])), accepted)
               for key, s in definitions.items() if key not in current_ids]
    terminals = plan["terminal_stage_ids"]
    done = bool(terminals) and all(ident in effective_accepted for ident in terminals)
    return {"schema_version": "bb.route_state/1", "status": "complete" if done else "active",
            "message": "Финальные этапы приняты" if done else "Маршрут задан",
            "plan": chosen["plan"], "route_event": chosen, "goal": plan["goal"],
            "track_ids": plan["track_ids"], "stages": stages,
            "task_stages": task_stages,
            "current": [s["id"] for s in stages if s["status"] in ("open", "in_work")],
            "accepted": [s["id"] for s in stages if s["status"] == "accepted"],
            "effective_accepted": [s["id"] for s in stages if s["id"] in effective_accepted],
            "reopened_prerequisites": sorted(reopened),
            "terminal_stage_ids": terminals, "done": done,
            "completion_basis": "terminal_acceptance_by_stage_id",
            "history": history, "removed_stages": removed}


def check_evidence_type(companion: Path, stage: str, evidence_type: Optional[str]) -> None:
    """The kind must be one the stage lists in its ``evidence_types`` (current route)."""
    if not evidence_type:
        return
    state = route_state(Path(companion).resolve())
    current = next((row for row in state["stages"] if row["id"] == stage), None)
    if current is None:
        raise ValueError(f"Этап {stage} отсутствует в текущем маршруте")
    _known_kinds(current, evidence_type)


def _known_kinds(stage: dict[str, Any], evidence_type: Optional[str]) -> None:
    for kind in kinds_of(evidence_type):
        if kind not in stage["evidence_types"]:
            raise ValueError(f"Вид доказательства {kind} не предусмотрен этапом {stage['id']}")


def _stage_submission_guard(companion: Path, stage: str, evidence_type: Optional[str],
                            events: list[dict[str, Any]], *, verification: bool = False,
                            check_prerequisites: bool = True) -> dict[str, Any]:
    """Evaluate the same current plan and prerequisites at both ends of a result capture."""
    state = route_state(companion, _snapshot=events)
    if state["plan"] is None:
        raise ValueError("Маршрут не задан")
    current = next((row for row in state["stages"] if row["id"] == stage), None)
    if current is None:
        raise ValueError(f"Этап {stage} отсутствует в текущем маршруте")
    guard = {"stage": stage, "evidence_type": evidence_type, "route_id": state["route_event"]["id"],
             "verification": verification, "check_prerequisites": check_prerequisites}
    allowed = []
    if verification:
        # Only the dedicated report_said_stage operation may use this exception.
        # Reconstruct the owner's word from the SAME checked journal snapshot.
        from .brief import _route_position
        state["position"] = _route_position(events, state["plan"])
        said = said_stages(state)
        if stage not in said or (current.get("verify") or {}).get("state") != "requested":
            raise ValueError(f"Проверка этапа {stage} больше не запрошена владельцем")
        request_id = current["verify"].get("request_id")
        if not request_id:
            raise ValueError("Verification request is missing")
        guard.update(position_id=state["position"]["event"], request_id=request_id)
        allowed = _verified_chain(state, said, stage)
    waiting = [b for b in current["blocked_by"] if b not in allowed]
    if check_prerequisites and waiting:
        raise ValueError("Сначала примите " + ", ".join(waiting))
    _known_kinds(current, evidence_type)
    return guard


def prepare_stage_submission(companion: Path, stage: str, evidence_type: Optional[str] = None,
                             *, verification: bool = False, check_prerequisites: bool = True) -> dict[str, Any]:
    """Capture a plan/request identity before potentially slow result preparation."""
    root = Path(companion).resolve()
    return _stage_submission_guard(root, stage, evidence_type, _events(root), verification=verification,
                                   check_prerequisites=check_prerequisites)


def validate_stage_submission(companion: Path, guard: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """The common result writer calls this while holding the journal lock."""
    actual = _stage_submission_guard(companion, guard["stage"], guard["evidence_type"], events,
                                     verification=guard["verification"], check_prerequisites=guard["check_prerequisites"])
    if actual != guard:
        raise ValueError("Маршрут или запрос проверки изменился; обновите этап перед сдачей результата")


def submit_stage(companion: Path, by: str, stage: str, text: str,
                 link: Optional[str] = None, evidence_type: Optional[str] = None,
                 files: Optional[list[dict[str, str]]] = None,
                 *, claim_id: Optional[str] = None) -> dict[str, Any]:
    """Submit a current, unblocked stage through the same fenced work service.

    Adapters authenticate the author; this service validates its explicit label.
    The current route and prerequisites are rechecked under the result append lock.
    """
    target = stage_target(stage)
    if by != "owner" and not (isinstance(by, str) and by.startswith("agent:")
                              and AGENT_NAME.fullmatch(by[6:])):
        raise ValueError("Expected owner or agent:<name> as the stage author")
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise ValueError("Нужно описание от 1 до 20000 символов")
    root = Path(companion).resolve()
    guard = prepare_stage_submission(root, stage, evidence_type or None)
    if by == "owner":
        return record_manual_work(root, target, "result", text, link, evidence_type or None,
                                  claim_id=claim_id, _stage_guard=guard)
    return report(root, by[6:], target, text, link, evidence_type=evidence_type or None,
                  files=files, claim_id=claim_id, _stage_guard=guard)


SAID_RESULT = "Этап пройден до подключения к BuildBible — со слов владельца. Доказательства не прикладывались."
SAID_ACCEPT = "Принят со слов владельца: этап пройден до подключения к BuildBible. Это не проверка и не тест."
FILES_RESULT = "Этап пройден до подключения к BuildBible — по файлам проекта ({found}). Это наблюдение, не проверка."
FILES_ACCEPT = "Принят владельцем: по файлам проекта этап пройден до подключения к BuildBible. Это не проверка и не тест."
INFERRED_RESULT = ("Этап отмечен пройденным до подключения к BuildBible: своих следов в файлах нет, "
                   "но дальше по маршруту нашлась работа. Доказательства не прикладывались.")
INFERRED_ACCEPT = "Принят владельцем: этап пройден до подключения к BuildBible. Это не проверка и не тест."


def _said_words(view: dict[str, Any], stage_id: str) -> tuple[str, str, str]:
    """Result text, acceptance text and basis for a stage passed before BuildBible."""
    position = view.get("position") or {}
    basis = (position.get("said") or {}).get(stage_id, "owner_word")
    if basis == "files":
        rows = (position.get("evidence") or {}).get(stage_id) or []
        found = "; ".join(f"{r.get('label')}: {', '.join(r.get('files') or [])}" for r in rows if isinstance(r, dict))
        return FILES_RESULT.format(found=found or "следы работы этапа"), FILES_ACCEPT, "files"
    if basis == "inferred":
        return INFERRED_RESULT, INFERRED_ACCEPT, "inferred"
    return SAID_RESULT, SAID_ACCEPT, "owner_word"


def said_stages(view: dict[str, Any]) -> list[str]:
    """Stages the owner said were passed (wizard position) that have no work in the journal yet.

    A stage the owner withdrew is no longer in ``position.before``, so it is not said any more."""
    before = set(((view.get("position") or {}).get("before")) or [])
    return [s["id"] for s in view.get("stages", []) if s["id"] in before and s["status"] in ("open", "waiting")]


def _accept_said(root: Path, view: dict[str, Any], said: list[str], accepted: set[str]) -> dict[str, Any]:
    """Write owner-word result + acceptance for ``said`` stages (route order); ``accepted`` are
    the stages counted as accepted when checking prerequisites."""
    for stage in view["stages"]:
        if stage["id"] in said:
            missing = [r for r in stage["requires"] if r not in accepted]
            if missing:
                raise ValueError(f"Этап {stage['id']} ждёт приёмки {', '.join(missing)}: "
                                 "примите их по отдельности, затем повторите")
    # Nothing is written before every one of them can be: half of a list accepted is worse than a refusal.
    from .claims import claim_state, claim_task
    errors: list[int] = []
    events = read_events(root, errors)
    if errors:
        raise ValueError("Cannot accept stages with a damaged event journal.")
    claims = {s["id"]: claim_state(events, s["target"]) for s in view["stages"] if s["id"] in said}
    for stage_id, claim in claims.items():
        if claim["status"] in ("conflict", "awaiting_review", "accepted") or claim["holder"] not in (None, "owner"):
            raise ValueError(f"Этап {stage_id} уже в работе: сначала решите его отдельно в карточке этапа")
    done = []
    for stage in [s for s in view["stages"] if s["id"] in said]:  # route order: each unblocks the next
        result_text, accept_text, basis = _said_words(view, stage["id"])
        claim = claims[stage["id"]]
        # a stage somebody let go of, or was taken off, is written into only under a new claim: his own
        mine = (claim_task(root, "owner", stage["target"], result_text)["id"]
                if claim["generation_required"] and not claim["claim_id"] or claim["status"] == "cancelled" else claim["claim_id"])
        result = submit_stage(root, "owner", stage["id"], result_text, claim_id=mine)
        decision = _record(root, "owner", "accept", stage["target"], accept_text,
                           ref=result["id"], basis=basis)
        done.append({"stage": stage["id"], "result": result["id"], "accept": decision["id"]})
    return {"accepted": [d["stage"] for d in done], "events": done}


def _said_view(companion: Path) -> tuple[Path, dict[str, Any], list[str]]:
    from .brief import route_view  # lazy, like brief's own import of this module: changes imports brief

    root = Path(companion).resolve()
    view = route_view(root)
    if view["plan"] is None:
        raise ValueError("Маршрут не задан")
    return root, view, said_stages(view)


def accept_said_stages(companion: Path, by: str, stage_ids: Sequence[str]) -> dict[str, Any]:
    """The owner accepts, in one go, the stages they said were passed before the project's position.

    ``stage_ids`` is the list the owner saw; it must match the stages still said and
    unaccepted, or nothing is written. Each stage keeps its own entries in the shared
    journal, by the owner: a result handed in "from the owner's word" and a separate
    acceptance of exactly that result (``basis: owner_word``). No check is claimed:
    ``checks_passed`` never comes from this. Stages with work of their own are left
    to their ordinary decision.
    """
    if by != "owner":
        raise ValueError("Only the owner may accept stages")
    root, view, said = _said_view(companion)
    if not said:
        raise ValueError("Непринятых этапов, пройденных со слов владельца, нет")
    wanted = list(stage_ids or [])
    if sorted(set(wanted)) != sorted(said) or len(wanted) != len(said):
        raise ValueError("Список этапов изменился — обновите страницу и проверьте его ещё раз")
    return _accept_said(root, view, said, set(view.get("effective_accepted", view["accepted"])) | set(said))


def decide_said_stage(companion: Path, by: str, stage: str, action: str,
                      text: Optional[str] = None) -> dict[str, Any]:
    """The owner's decision on ONE stage passed by their word.

    ``accept``: the single-stage form of ``accept_said_stages`` (same texts and events; its
    prerequisites must already be accepted). ``withdraw``: the stage is no longer passed by the
    owner's word; it is ordinary open work again and later stages wait for it as usual. The
    owner's position event stays in the journal."""
    if by != "owner":
        raise ValueError("Only the owner may decide on stages")
    if action not in ("accept", "withdraw"):
        raise ValueError("Действие: accept или withdraw")
    root, view, said = _said_view(companion)
    if stage not in said:
        raise ValueError(f"Этап {stage} не числится пройденным со слов владельца")
    if action == "accept":
        return _accept_said(root, view, [stage], set(view.get("effective_accepted", view["accepted"])))
    note = (text or "").strip()[:2000]
    event = _record(root, "owner", "stage_said_withdrawn", stage_target(stage),
                    note or "Владелец снял «пройдено со слов»: этап снова в работе", plan=view["plan"])
    return {"withdrawn": stage, "event": event["id"]}


def request_verify_said(companion: Path, by: str, stage_ids: Sequence[str]) -> dict[str, Any]:
    """The owner requests verification of the currently stated position; accepts nothing."""
    if by != "owner":
        raise ValueError("Only the owner may ask for verification")
    wanted = list(dict.fromkeys(stage_ids or []))
    if not wanted:
        raise ValueError("Не указано ни одного этапа")
    root = Path(companion).resolve()
    from .brief import _route_position
    with _journal_lock(root):
        errors: list[int] = []
        events = read_events(root, errors)
        if errors:
            raise ValueError("Cannot request verification with a damaged event journal.")
        view = route_state(root, _snapshot=events)
        view["position"] = _route_position(events, view["plan"])
        said = said_stages(view)
        unknown = [w for w in wanted if w not in said]
        if unknown:
            raise ValueError("Не числятся пройденными со слов владельца: " + ", ".join(unknown))
        states = {s["id"]: s.get("verify") for s in view["stages"]}
        requested, already = [], []
        for stage in [s for s in said if s in wanted]:
            if (states.get(stage) or {}).get("state") == "requested":
                already.append(stage)
                continue
            event = _append_locked(root, {"id": "e-" + uuid.uuid4().hex, "at": _now(), "by": "owner",
                                          "kind": "stage_verify_requested", "target": stage_target(stage),
                                          "text": "Владелец просит агента сверить этап с файлами проекта: этап пройден со слов владельца.",
                                          "route_event": view["route_event"]["id"], "position_event": view["position"]["event"]})
            requested.append({"stage": stage, "event": event["id"]})
    return {"requested": [r["stage"] for r in requested], "events": requested, "already_requested": already}


def said_stages_to_verify(companion: Path) -> list[dict[str, Any]]:
    """Stages the owner asked to verify and no agent has answered yet, with what the stage needs."""
    _, view, said = _said_view(companion)
    position = view.get("position")
    rows = []
    asked = [s["id"] for s in view["stages"]
             if s["id"] in said and (s.get("verify") or {}).get("state") == "requested"]
    try:  # where to look first; a failed hint lookup never hides the stage
        from .wizard import stage_hints
        hints = {h["stage"]: h for h in stage_hints(companion, asked)}
    except Exception:
        hints = {}
    for s in view["stages"]:
        if s["id"] in said and (s.get("verify") or {}).get("state") == "requested":
            rows.append({"id": s["id"], "title": s["title"], "track_id": s["track_id"], "target": s["target"],
                         "needs": s.get("needs", []), "outputs": s.get("outputs", []),
                         "output_labels": s.get("output_labels") or {},
                         "evidence_types": s.get("evidence_types", []),
                         "evidence_labels": s.get("evidence_labels") or {},
                         "blocked_by": s.get("blocked_by", []),
                         "requested_at": s["verify"]["at"], "position": position,
                         "hints": ([{k: hints[s["id"]][k] for k in ("label", "weak", "files")}]
                                   if s["id"] in hints else [])})
    return rows


def _verified_chain(view: dict[str, Any], said: list[str], stage: str) -> list[str]:
    """Earlier stages that may still wait for the owner's acceptance when ``stage`` is confirmed:
    those still passed by word and those an agent has already confirmed (handed in, not accepted)."""
    handed = [s["id"] for s in view["stages"]
              if s["status"] == "submitted" and (s.get("verify") or {}).get("state") == "confirmed"]
    return [s for s in [*said, *handed] if s != stage]


def report_said_stage(companion: Path, agent: str, stage: str, verdict: str, text: str,
                      evidence: Any = (), evidence_type: Optional[str] = None) -> dict[str, Any]:
    """An agent's answer to the owner's request to verify a stage passed by the owner's word.

    Only for a stage the owner asked about and that is still said. ``confirmed`` (needs evidence)
    hands the stage in through ``submit_stage`` like any agent result, with the files attached; the
    owner then accepts it through the ordinary accept. ``missing`` / ``contradicts`` are only a
    report event with no status change. An agent cannot accept."""
    if not (isinstance(agent, str) and AGENT_NAME.fullmatch(agent)):
        raise ValueError("Некорректное имя агента")
    if verdict not in VERDICTS:
        raise ValueError("verdict: confirmed, missing или contradicts")
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise ValueError("Нужно описание от 1 до 20000 символов")
    target = stage_target(stage)
    root = Path(companion).resolve()
    guard = prepare_stage_submission(root, stage, (evidence_type or None) if verdict == "confirmed" else None,
                                     verification=True, check_prerequisites=verdict == "confirmed")
    from .result_files import validate_files
    files = validate_files(root, evidence, stage=True)
    by = f"agent:{agent}"
    if verdict == "confirmed":
        if not files:
            raise ValueError("confirmed требует доказательств: укажи файлы продукта в evidence")
        # Edge validation and the matching verification report are committed by
        # the same locked result writer, not a second unguarded write.
        result = report(root, agent, target, text, evidence_type=evidence_type, files=files,
                        _stage_guard=guard)
        return {"stage": stage, "verdict": verdict, "result": result["id"],
                "event": result["verification_report_id"]}
    with _journal_lock(root):
        errors: list[int] = []
        events = read_events(root, errors)
        if errors:
            raise ValueError("Cannot report verification with a damaged event journal.")
        validate_stage_submission(root, guard, events)
        done = _append_locked(root, {"id": "e-" + uuid.uuid4().hex, "at": _now(), "by": by,
                                     "kind": "stage_verify_report", "target": target, "text": text.strip(),
                                     "verdict": verdict, "evidence": files, "request_id": guard["request_id"]})
    return {"stage": stage, "verdict": verdict, "result": None, "event": done["id"]}
