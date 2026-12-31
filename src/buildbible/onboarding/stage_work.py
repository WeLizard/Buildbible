"""What is being done on each stage of the route: its tasks and its things.

One read model over what is already kept: the task file, the journal and the conveyor. Nothing is stored here.
Where a task lies is decided in this order: the owner's word about the task; an agent's word about it or the
owner's word about its section of the file, whichever is later; an agent's word about the section; a guess
by the words of the stages (``words`` of the track). A task nobody can place lies on the current stage and is
marked so: ``basis`` None. A thing lies on the stage of the step it stands on, by the data of the track.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from . import changes, conveyor
from .brief import route_view
from .route import stage_of, task_words
from .wizard_page import word_pattern
from .work import cancelled_tasks, owner_tasks, work_state
from .workspace import track_registries

# In this order a stage shows its tasks: what waits for the owner first, what is finished last.
ORDER = ("review", "returned", "in_progress", "blocked", "open", "accepted", "done")
CLOSED = frozenset({"accepted", "done"})
GONE = frozenset({"cancelled", "removed"})
ASIDE = re.compile(r"`[^`]*`|\([^()]*\)")  # names of files and remarks in brackets say nothing of the stage
MARKUP = re.compile(r"[*`]")
TITLE_WORDS = 4  # a task is named by how it begins; further on its title tells the circumstances
NO_SECTION = ""  # the key of tasks that stand in the file outside any section


# ---------- the tasks a project has ----------

def _status(source: str, work: Dict[str, Any], cancelled: bool, removed: bool) -> str:
    claim = work.get("claim") or {}
    if cancelled or claim.get("status") == "cancelled":
        return "cancelled"
    if claim.get("status") == "conflict":
        return "blocked"
    if decision := (work.get("decision") or {}).get("kind"):
        return {"accept": "accepted", "return": "returned"}[decision]
    if work.get("result"):
        return "review"
    if source == "done":  # the mark in the list closes it; an agent that still holds it may only hand in
        return "done"
    if claim.get("status") in ("active", "returned") or work.get("agent"):
        return "in_progress"
    if removed:
        return "removed"
    return source


def task_rows(events: List[Dict[str, Any]], queue: Dict[str, Any], skip: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """Every task of the project, of its file and of the journal, with one status; ``work`` is its row of the
    shared work state. ``skip`` — targets that are not tasks (the stages themselves)."""
    source = {item["id"]: item for item in queue.get("items", []) + queue.get("closed", [])}
    aliases = queue.get("identity_aliases", {})
    conflicts = set(queue.get("identity_conflicts", []))
    def resolved(target):
        return aliases.get(target, target)
    titles = {resolved(target): title for target, title in changes.said_titles(events).items()}
    cancelled = {resolved(target) for target in cancelled_tasks(events)}
    own_done = {t["id"] for t in owner_tasks(events, closed=True) if t.get("done")}
    removed = {resolved(e.get("target")) for e in events if e["kind"] == "queue_removed"} - source.keys()
    skipped = set(skip)
    ids = dict.fromkeys(source)
    ids.update(dict.fromkeys(resolved(e["target"]) for e in events if changes.task_event_target(e)))
    work = work_state(events)
    rows = []
    for target in ids:
        if target in skipped or stage_of(target):
            continue
        item, done = source.get(target, {}), work.get(target)
        rows.append({**item, "id": target, "title": item.get("title") or titles.get(target) or target, "work": done,
                     **({"identity_requires_owner": True} if target in conflicts else {}),
                     "status": ("blocked" if target in conflicts and target not in cancelled else
                                _status("done" if target in own_done else item.get("status", "open"), done or {},
                                        target in cancelled, target in removed))})
    return rows


# ---------- where a task lies ----------

def named_stage(words: Dict[str, Dict[str, Dict[str, Any]]], task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The stage somebody named for this task or for its section: ``{"stage", "by", "basis"}``.
    ``words`` — ``task_words`` of the route."""
    def said(kind: str, key: str) -> Optional[Dict[str, Any]]:
        word = words[kind].get(key)
        return {**word, "basis": kind[:-1]} if word else None

    own = said("tasks", task["id"])
    whole = said("sections", task.get("section") or NO_SECTION) if "line" in task else None
    if own and whole and own["by"] != "owner" and whole["by"] == "owner" and whole["order"] > own["order"]:
        return whole
    return own or whole


def guesser(companion: Path, stages: List[Dict[str, Any]]) -> Callable[..., Optional[str]]:
    """A guess which of ``stages`` a title speaks of: the one more of whose words it has; a draw is no guess.
    ``limit`` — how many words of the title are looked at (all of them for a section of the file)."""
    registries = track_registries(companion)
    patterns = []
    for stage in stages:
        words = next((found for r in registries if (found := r.stage_words(stage["id"]))), [])
        # A stage the owner added or renamed has no words of its own: its title is one.
        patterns.append((stage["id"], [word_pattern(w) for w in dict.fromkeys([*words, stage["title"]])]))

    def guess(title: str, limit: Optional[int] = None) -> Optional[str]:
        text = " ".join(ASIDE.sub(" ", title).casefold().replace("ё", "е").split()[:limit])
        found = sorted(((len({m.start() for p in own for m in p.finditer(text)}), stage) for stage, own in patterns),
                       reverse=True)
        if not found or not found[0][0] or (len(found) > 1 and found[1][0] == found[0][0]):
            return None
        return found[0][1]

    return guess


# ---------- where a thing lies ----------

def _thing_stages(companion: Path, spec: Dict[str, Any], stage_ids: List[str]) -> Callable[[Dict[str, Any]], Optional[str]]:
    """The stage of the step a thing stands on. A short route may lack it: then the nearest later stage of the
    same track that the route has, or the nearest earlier one."""
    own = {(kind["id"], step["id"]): step.get("stage") for kind in spec["kinds"] for step in kind["steps"]}
    registries = track_registries(companion)

    def nearest(stage: Optional[str]) -> Optional[str]:
        if stage is None or stage in stage_ids:
            return stage
        order = next((ids for r in registries if stage in (ids := r.stage_ids(stage.partition(":")[0]))), [])
        at = order.index(stage) if stage in order else 0
        return next((s for s in [*order[at + 1:], *reversed(order[:at])] if s in stage_ids), None)

    found = {key: nearest(stage) for key, stage in own.items()}
    return lambda thing: found.get((thing["kind"], thing["steps"][thing["current"]]["id"])) if thing["steps"] else None


# ---------- the view ----------

def _empty() -> Dict[str, int]:
    return {"tasks": 0, "tasks_review": 0, "tasks_done": 0, "things": 0, "things_review": 0, "things_done": 0}


def view(companion: str | Path, route: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Tasks and things by stage of the route. ``route`` — the result of ``route_view`` when the caller has it."""
    companion = Path(companion).resolve()
    route = route if route is not None else route_view(companion)
    stages = route.get("stages") or []
    empty = {"current": None, "tasks": [], "things": [], "sections": [], "stages": {}, "unplaced": 0, "done_unplaced": 0}
    if not stages:
        return empty
    stage_ids = [s["id"] for s in stages]
    current = next((h["stage"] for h in route.get("here", []) if h.get("stage")), stage_ids[-1])
    errors: List[int] = []
    events = changes.read_events(companion, errors)
    if errors:
        raise ValueError("Stage work unavailable: damaged event journal.")
    from .queue_identity import queue_view
    queue = queue_view(companion, changes.canonical_queue(companion, include_closed=True), events) or {}
    words = task_words(events, stage_ids, aliases=queue.get("identity_aliases"))
    passed = set((route.get("position") or {}).get("before") or [])
    guess = guesser(companion, [s for s in stages if s["status"] != "accepted" and s["id"] not in passed])
    counts = {stage: _empty() for stage in stage_ids}

    tasks, sections, done_unplaced = [], {}, 0
    guessed: Dict[str, Optional[str]] = {}
    for row in task_rows(events, queue):
        if row["status"] in GONE:
            continue
        closed, title = row["status"] in CLOSED, row.get("section") or NO_SECTION
        word = named_stage(words, row)
        if word is None and closed:
            done_unplaced += 1  # what is finished is not laid out by a guess
            continue
        if word is None:
            if title not in guessed:
                guessed[title] = guess(title)
            stage = guessed[title] or guess(row["title"], TITLE_WORDS)
            basis, by = ("words" if stage else None), None
        else:
            stage, basis, by = word["stage"], word["basis"], word["by"]
        tasks.append({"id": row["id"], "title": row["title"], "status": row["status"], "stage": stage or current,
                      "basis": basis, "by": by, "section": title if "line" in row else None,
                      "detail": row.get("detail") or "", **({"identity_requires_owner": True} if row.get("identity_requires_owner") else {})})
        count = counts[stage or current]
        count["tasks_done" if closed else "tasks"] += 1
        count["tasks_review"] += row["status"] == "review"
        if "line" in row and not closed:
            part = sections.setdefault(title, {"title": title, "name": MARKUP.sub("", title).strip(), "tasks": 0, "stage": None, "by": None, "guess": None})
            part["tasks"] += 1
    for title, part in sections.items():
        word = words["sections"].get(title)
        if word:
            part.update(stage=word["stage"], by=word["by"])
        else:
            part["guess"] = guessed[title] if title in guessed else guess(title)
    tasks.sort(key=lambda t: ORDER.index(t["status"]) if t["status"] in ORDER else ORDER.index("open"))

    things = []
    made = conveyor.state(companion, milestone=False)
    if made["enabled"]:
        place = _thing_stages(companion, made, stage_ids)
        for t in made["things"]:
            stage = place(t) or current
            step = t["steps"][t["current"]] if t["steps"] else {}
            things.append({"id": t["id"], "name": t["name"], "kind_title": t["kind_title"], "station": t["station"],
                           "step": step.get("title"), "step_id": step.get("id"), "progress": t["progress"], "stage": stage})
            done = t["station"] == "published"
            counts[stage]["things_done" if done else "things"] += 1
            counts[stage]["things_review"] += t["station"] == "review"
    return {"current": current, "tasks": tasks, "things": things, "sections": list(sections.values()), "stages": counts,
            "unplaced": sum(1 for t in tasks if t["basis"] is None), "done_unplaced": done_unplaced}


# ---------- laying the tasks out ----------

def unplaced(work: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Open tasks whose stage nobody named: a guess is not a word."""
    return [t for t in work["tasks"] if t["status"] not in CLOSED and t["basis"] in (None, "words")]


def laying(work: Dict[str, Any], find: str = "", offset: int = 0, limit: int = 60) -> List[str]:
    """What an agent needs to lay tasks out: sections of the task file the owner did not place, then the tasks
    nobody placed, by ID. ``find`` — any open tasks by words of the title, the ID or the section instead."""
    def quoted(title: str) -> str:
        return json.dumps(title, ensure_ascii=False)

    query, lines = find.strip().casefold(), []
    if query:
        rows = [t for t in work["tasks"] if t["status"] not in CLOSED
                and query in f"{t['id']} {t['title']} {t['section'] or ''}".casefold()]
    else:
        rows = unplaced(work)
        parts = [s for s in work["sections"] if s["by"] != "owner"]
        if parts and not offset:
            lines.append("Разделы файла задач (открытых задач в каждом):")
            lines += [f"- {quoted(s['title'])}: {s['tasks']}, " + (f"этап {s['stage']}" if s["stage"] else "этап не указан")
                      + (f", похоже на {s['guess']}" if s["guess"] else "") for s in parts]
    order = {s["title"]: at for at, s in enumerate(work["sections"])}
    rows.sort(key=lambda t: order.get(t["section"], len(order)))  # stable: inside a section as the owner sees them
    shown = rows[offset:offset + limit]
    if shown:
        lines.append(f"Задачи {'по запросу' if query else 'без этапа'}: {len(rows)}"
                     + (f", показаны с {offset + 1} по {offset + len(shown)}" if len(shown) < len(rows) else ""))
    for t in shown:
        title = t["title"] if len(t["title"]) <= 160 else t["title"][:159] + "…"
        where = {None: "", "words": f" | похоже на {t['stage']}"}.get(t["basis"], f" | этап {t['stage']} ({t['by']})")
        lines.append(f"- {t['id']} | {title} | " + ("не из файла задач" if t["section"] is None
                                                      else f"раздел {quoted(t['section'])}") + where)
    if offset + len(shown) < len(rows):
        lines.append(f"Дальше: place_tasks(offset={offset + len(shown)}" + (f", find={quoted(find.strip())}" if query else "") + ")")
    return lines
