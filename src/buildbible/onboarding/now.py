"""The first screen of a project (V-161): what is being done now, what did not finish and what was made lately.

Nothing is stored here. «Made» comes from two places: the journal (what the owner accepted or ticked, what the agents
and the tools finished) and the project's own git history, where the work is described in the words of those who did it.
What waits for the owner is a list of its own (``attention.py``).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import machine, observe, runs
from .changes import read_events, source_path, task_titles
from .route import route_state, stage_of, stage_target

LATELY = timedelta(days=14)
COMMITS = 200
# What of the journal is a finished piece of work, in one or two words. Everything else is how the work went.
MADE = {
    "accept": "принято вами", "task_done": "задача сделана", "step_accepted": "принято вами", "release_made": "собран выпуск",
    "agent_run_finished": "агент закончил", "decision_new": "ваше решение", "document_new": "новый документ",
}
PICTURES = (".png", ".jpg", ".jpeg", ".webp")
# The result worth opening among the files of a job: something to look at first, a report last.
WORTH = (*PICTURES, ".gif", ".mp4", ".webm", ".glb", ".gltf", ".fbx", ".wav", ".mp3", ".ogg", ".html", ".md", ".txt", ".json")


def names(companion: Path, events: List[Dict[str, Any]]) -> Dict[str, str]:
    """What a person calls each target of the journal: a task by its title, a stage of the route by its name."""
    found = task_titles(companion, events)
    if any(stage_of(str(e.get("target") or "")) for e in events if e["kind"] in ("result", "accept", "return")):
        try:
            route = route_state(companion)
        except (OSError, ValueError, KeyError):
            return found
        found.update({stage_target(s["id"]): f"Этап «{s.get('title') or s['id']}»" for s in route["stages"] + route["removed_stages"]})
    return found


def _at(value: Any) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _first_line(text: Any) -> str:
    return next((line.strip() for line in str(text or "").splitlines() if line.strip()), "")


def _commits(companion: Path, since: datetime, limit: int = COMMITS) -> List[Dict[str, Any]]:
    """What the project's git history says was done; a project without git simply has none."""
    try:
        product = source_path(companion, "product")
    except (OSError, ValueError, KeyError):
        return []
    inside = ["--", "."] if (observe._git(product, "rev-parse", "--show-prefix") or "").strip() else []  # a folder of a larger repository
    said = observe._git(product, "log", "--no-merges", "-n", str(limit), f"--since={since.isoformat()}", "--format=%cI%x1f%h%x1f%s", *inside)
    rows = []
    for line in (said or "").splitlines():
        at, _, rest = line.partition("\x1f")
        code, _, title = rest.partition("\x1f")
        if title.strip():
            rows.append({"kind": "commit", "at": at, "title": title.strip(), "word": "", "id": code})
    return rows


def _view(event: Dict[str, Any]) -> Optional[str]:
    outputs = event.get("outputs")
    files = [o["file"] for o in outputs.values() if isinstance(o, dict) and isinstance(o.get("file"), str)] if isinstance(outputs, dict) else []
    known = [f for f in files if f.lower().endswith(WORTH)]
    if not known or not isinstance(event.get("ref"), str):
        return None
    best = min(known, key=lambda f: next(i for i, end in enumerate(WORTH) if f.lower().endswith(end)))
    return f"jobs/{event['ref']}/{best}"


def _made(companion: Path, events: List[Dict[str, Any]], since: datetime, said: Dict[str, str]) -> List[Dict[str, Any]]:
    """``said`` — the names of the agents' errands by their run."""
    titles = names(companion, events)
    taken = {e.get("target") for e in events if e["kind"] == "accept"}
    rows: List[Dict[str, Any]] = []
    series: Dict[tuple, Dict[str, Any]] = {}  # the same tool run many times a day is one line with a count
    for event in reversed(events):
        at = _at(event.get("at"))
        if at is None or at < since:
            continue
        kind, target = event["kind"], event.get("target")
        if kind == "job_preview":
            title = event["text"].split(": ", 1)[0]
            key = (title, at.astimezone().date())
            if key in series:
                series[key]["n"] += 1
                continue
            view = _view(event)
            row = {"kind": "job", "at": event["at"], "title": title, "word": "готов результат", "n": 1, "view": view,
                   "picture": bool(view and view.lower().endswith(PICTURES))}
            series[key] = row
            rows.append(row)
        elif kind == "task_done" and target in taken:
            continue  # the owner's «принято вами» says the same of the same task
        elif kind in MADE:
            run = event.get("run") if kind == "agent_run_finished" else None
            rows.append({"kind": kind, "at": event["at"], "word": MADE[kind], "id": run or target,
                         "title": said.get(run) or titles.get(target) or _first_line(event["text"])})
    return rows


def state(companion: Path, project_id: str, name: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    companion = Path(companion)
    since = (now or datetime.now(timezone.utc)) - LATELY
    jobs = machine.project_jobs({"id": project_id, "name": name, "companion": str(companion)})
    errands = runs.list_runs(companion, limit=40)
    going = [{"kind": "run", "id": r["id"], "title": r.get("title") or "Поручение", "who": r.get("agent"), "since": r.get("started_at"),
              "doing": r.get("doing")} for r in errands if r.get("status") == "running"]
    going += [{"kind": "job", "id": j["job"], "title": j["operation"], "who": j["who"], "since": j["since"], "waits": j["waits"] if j["status"] == "queued" else None,
               "queued": j["status"] == "queued"} for j in jobs["items"]]
    made = [*_commits(companion, since), *_made(companion, read_events(companion), since,
                                                {r["id"]: r["title"] for r in errands if r.get("title")})]
    made.sort(key=lambda r: _at(r["at"]) or since, reverse=True)
    return {"going": going, "failed": jobs["failed"], "made": made, "days": LATELY.days}
