"""What waits for the owner in a project: unanswered questions (the project's and agents') and results to accept.
Besides the projects, the machine itself: findings of the daily look-over (``machine.run_checks``).

Read from the same journal the Studio and agents use; nothing is stored here.
A result whose checks failed is listed apart, so it is not accepted by habit.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from .changes import read_events
from .work import work_state


def _plural(n: int, one: str, few: str, many: str) -> str:
    return one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def attention(companion: Path) -> Dict[str, Any]:
    companion = Path(companion)
    journal_errors: List[int] = []
    events = read_events(companion, journal_errors)
    items: List[Dict[str, Any]] = []
    from . import questions, runs as agent_runs  # lazy: runs imports the route and the registers
    for q in questions.waiting(companion, events):  # ``question``: the whole of it, to be answered right there
        item = {"target": q["id"], "text": (q["text"] or q["title"])[:600], "question": q}
        if q["from"] == "agent":  # asked during a run; the owner answers and may continue the run
            item.update(kind="agent_question", agent=q["author"], run=q["run"], about=q["about"], at=q["date"],
                        quiet=agent_runs.is_quiet(companion, q["run"]))
        else:
            item["kind"] = "question"
        items.append(item)
    from .now import names  # lazy: the first screen reads the machine, which reads this list
    called = names(companion, events)
    from .owner_lists import tasks_view
    listed = tasks_view(companion, files=False) if not journal_errors else {"file": None, "items": [], "own": []}
    state = work_state(events) if not journal_errors else {}
    open_in = {**{t["id"]: "" for t in listed["own"] if not t.get("done")},
               **{i["id"]: listed["file"]["path"] for i in listed["items"] if i["status"] != "done"}}
    for task, w in state.items():
        if w["result"] and not w["decision"] and w["claim"]["status"] == "awaiting_review":
            # «Ждут меня» decides right there: the result's id goes back with «accept»/«return», and the
            # whole summary is shown beside the short line of the queue.
            items.append({"kind": "failed" if w["verdict"] == "checks_failed" else "acceptance",
                          "target": task, "title": called.get(task), "text": (w["result"]["summary"] or "")[:300],
                          "verdict": w["verdict_text"], "result": w["result"]["id"],
                          "summary": w["result"]["summary"] or "", "link": w["result"].get("link"),
                          "agent": w["agent"], "at": w["result"]["at"], "attempts": w["attempts"],
                          **({"listed": open_in[task]} if task in open_in else {})})
    handed = {i["target"] for i in items}
    said = [i["title"] for i in listed["items"] if i.get("said") and not i["said"]["decision"] and i["id"] not in handed]
    if said:  # agents wrote in the list itself that these wait for his word: one line, they are looked at in «Задачи»
        items.append({"kind": "said_tasks", "target": "tasks", "count": len(said), "title": said[0], "tasks": said[:8], "quiet": True,
                      "text": f"{len(said)} {_plural(len(said), 'задача ждёт', 'задачи ждут', 'задач ждут')} вашего слова"})
    from . import conveyor  # takes to decide on, things to look at in the product, things that went stale
    try:
        items.extend(conveyor.waiting(companion))
    except (OSError, ValueError):
        pass  # a broken track or route shows on the conveyor itself; the rest of the list still comes
    from . import cards  # cards agents stamped as done
    items.extend(cards.waiting(companion, events))
    from . import duty  # the agent on duty: its unread messages, a pause, events it could not do
    for r in duty.reports(events):
        if not r["read"]:
            items.append({"kind": "duty_report", "target": r["id"], "text": r["text"][:600], "agent": r["agent"], "at": r["at"]})
    for r in agent_runs.unread_runs(companion):  # conversations that ended since the owner last looked (V-111)
        items.append({"kind": "run_done", "target": r["id"], "text": r["text"], "agent": r.get("agent"),
                      "title": r.get("title"), "status": r.get("status"), "at": r.get("finished_at"),
                      "quiet": agent_runs.is_quiet(companion, r["id"])})
    paused = duty.settings(companion).get("paused")
    if paused:
        items.append({"kind": "duty_paused", "target": "duty", "text": paused.get("reason", ""), "at": paused.get("at")})
    for e in duty.inbox(companion, limit=20):
        if e["status"] == "failed" and not e.get("seen"):
            items.append({"kind": "duty_failed", "target": e["id"], "text": f"{e['text'][:200]} — {e.get('error', '')[:200]}",
                          "at": e.get("finished_at")})
    return {"items": items, "count": len(items), "last_event_at": events[-1]["at"] if events else None,
            "journal_errors": journal_errors}


def machine_attention(state_dir: Path, failed: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Jobs that did not finish (``failed``, as of now) and what the last look-over of this computer found (a dead
    lock, a silent service, outdated agent skills or hooks, a full disk). Only reported: nothing is repaired or
    restarted by itself."""
    from .machine import last_checks  # lazy: machine imports jobs, runs and the services
    data = last_checks(Path(state_dir))
    items = [{**f, "scope": "machine"} for f in [*(failed or []), *data.get("findings", [])]]
    return {"items": items, "count": len(items), "checked_at": data.get("at")}
