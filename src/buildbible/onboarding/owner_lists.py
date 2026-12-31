"""The owner's hand on the project's lists (V-161): the whole task list with what is done, his own decisions and ideas.

What stands in the project's files stays there (``documents.py`` edits it in place). What the owner writes here before
it has a place in a file lives in the companion's journal, is shown among the rest with a mark, and reaches the agents
as his change; once the same title appears in the project's file, the file is shown instead.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List

from . import changes as ch
from .answers import said_answers
from .queue_identity import queue_view
from .registers import own_records, registers_view, same_title
from .work import cancelled_tasks, owner_tasks

TEXT_LIMIT = 20000
IDEA_STATES = ("new", "later", "no", "task")


def _words(text: Any) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > TEXT_LIMIT:
        raise ValueError("Напишите текст: от одного знака до 20 000")
    return text.strip()


def tasks_view(companion: Path, *, files: bool = True) -> Dict[str, Any]:
    """Every task of the project in the order of its file, with the done ones and those the owner cancelled. Without
    ``files``: only which tasks wait for his word, not the pictures they name."""
    companion = Path(companion)
    events = ch.read_events(companion)
    queue = queue_view(companion, ch.canonical_queue(companion, include_closed=True), events)
    own = owner_tasks(events, closed=True)
    if queue is None or queue.get("unreadable"):
        return {"file": None, "items": [], "own": own}
    mapping, cancelled = ch._read_json(companion / "onboarding" / "mapping.json", {}), cancelled_tasks(events)
    items = [{**i, "cancelled": True} if i["id"] in cancelled else i for i in sorted(queue["items"] + queue["closed"], key=lambda i: i["line"])]
    said = said_answers(companion, items, events, files=files)  # «ждёт слова владельца» in the text: an answer that nobody handed in
    items = [{**i, "said": said[i["id"]]} if i["id"] in said else i for i in items]
    touched = {e["target"]: e["at"] for e in events if e.get("target")}  # the last time anything was heard about it
    items = [{**i, "touched": touched[i["id"]]} if i["id"] in touched else i for i in items]
    return {"file": {"source": mapping["source_id"], "path": queue["path"], "method": queue["method"]}, "items": items, "own": own,
            "watched_since": events[0]["at"] if events else None}


def add(companion: Path, kind: str, text: str) -> Dict[str, Any]:
    """A decision or an idea in the owner's words."""
    event = {"decision": "decision_new", "idea": "idea_new"}.get(kind)
    if event is None:
        raise ValueError("Неизвестный вид записи")
    text = _words(text)
    title = text.partition("\n")[0].strip(" #*")
    twin = next((i for i in registers_view(Path(companion))[kind + "s"]["items"] if same_title(i["title"]) == same_title(title)), None)
    if twin:  # it would be taken for that one and not shown apart
        raise ValueError(f"Такая запись уже есть{': ' + twin['source'] if twin.get('source') else ''}. Начните другими словами или поправьте ту.")
    target = "own-" + uuid.uuid4().hex[:10]
    ch._record(Path(companion), "owner", event, target, text)
    return {"id": target}


def _own_ids(events: List[Dict[str, Any]]) -> set:
    return {t["id"] for t in owner_tasks(events, closed=True)} | {r["id"] for k in ("decisions", "ideas") for r in own_records(events, k)}


def rewrite(companion: Path, item: str, text: str) -> Dict[str, Any]:
    """New words for a task, a decision or an idea the owner himself wrote in the Studio."""
    if item not in _own_ids(ch.read_events(Path(companion))):
        raise ValueError("Этой записи уже нет")
    ch._record(Path(companion), "owner", "own_text", item, _words(text))
    return {"id": item}


def remove(companion: Path, item: str) -> Dict[str, Any]:
    """The owner takes away a decision or an idea of his own; the journal keeps both facts."""
    events = ch.read_events(Path(companion))
    record = next((r for k in ("decisions", "ideas") for r in own_records(events, k) if r["id"] == item), None)
    if record is None:
        raise ValueError("Этой записи уже нет")
    ch._record(Path(companion), "owner", "own_removed", item, record["title"])
    return {"id": item}


def set_idea(companion: Path, item: str, state: str, text: str = "") -> Dict[str, Any]:
    """What becomes of an idea: a task, not now, no — or a fresh idea again."""
    if state not in IDEA_STATES:
        raise ValueError("Неизвестное решение об идее")
    companion = Path(companion)
    idea = next((i for i in registers_view(companion)["ideas"]["items"] if i["id"] == item), None)
    if idea is None:
        raise ValueError("Этой идеи больше нет в файлах проекта")
    task = None
    if state == "task":
        if (idea.get("state") or {}).get("state") == "task":
            raise ValueError("Эта идея уже стала задачей")
        origin = f"Из идеи: {idea['source']}, строка {idea['line']}." if idea.get("source") and idea.get("line") else ""
        body = "\n\n".join(x for x in (idea["title"], idea.get("text", ""), text.strip(), origin) if x)
        task = ch.record_owner_event(companion, "create", None, body[:TEXT_LIMIT])["target"]
    said = {"task": "стала задачей", "later": "позже", "no": "не берём", "new": "снова на рассмотрении"}[state]
    ch._record(companion, "owner", "idea_state", item, f"{idea['title']}: {said}" + (f". {text.strip()}" if text.strip() else ""), state=state, task=task)
    return {"id": item, "state": state, "task": task}
