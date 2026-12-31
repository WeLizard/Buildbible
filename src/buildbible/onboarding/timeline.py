"""Owner's read model of the route, tasks and the journal behind them."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from . import agent_clients, changes, jobs, snapshots, viewer_files
from .brief import route_view
from .registers import put_off, registers_view
from .result_files import attachment_roots, resolve_attachment
from .route import task_words
from .questions import agent_questions
from .stage_work import named_stage, task_rows


LABELS = changes.EVENT_LABELS
# Queue creation and removal already appear on the task branch itself.
QUEUE_BOUNDARIES = {"queue_added", "queue_removed"}


def _external_url(url):
    if not isinstance(url, str) or any(c.isspace() for c in url) or "\\" in url:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None:
            return url
    except ValueError:
        return None
    return None


def _file_entries(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _journal_files(companion, event):
    kind = event["kind"]
    if kind == "result":
        for file in _file_entries(event.get("files")):
            yield file.get("root", "product"), file.get("path"), file.get("note")
    elif kind == "stage_verify_report":
        for file in _file_entries(event.get("evidence")):
            yield "product", file.get("path"), file.get("note")
    elif kind == "evidence":
        yield "companion", event.get("file"), "Квитанция проверки"
    elif kind == "snapshot_added":
        snap = event.get("snapshot")
        if isinstance(snap, str) and snapshots.SNAPSHOT_ID.fullmatch(snap):
            yield "companion", f"inbox/snapshots/{snap}/preview.png", "Снимок экрана"
    elif kind == "job_preview":
        job = event.get("ref")
        outputs = event.get("outputs")
        if isinstance(job, str) and jobs.JOB_ID.fullmatch(job) and isinstance(outputs, dict):
            for label, output in outputs.items():
                relative = output.get("file") if isinstance(output, dict) else None
                if isinstance(relative, str):
                    try:
                        parts = viewer_files.clean_relative(relative)
                    except ValueError:
                        continue
                    if parts and parts[0] == "out":
                        yield "companion", f"jobs/{job}/{'/'.join(parts)}", label
    elif kind in ("asset_imported", "asset_applied", "asset_undone"):
        asset, sha = event.get("asset"), event.get("sha")
        if isinstance(asset, str) and isinstance(sha, str) and jobs.ASSET_ID.fullmatch(asset) and jobs.SHA.fullmatch(sha):
            try:
                viewer_files.resolve(companion, f"assets/{asset}/revs/{sha}", "dir")
                revision = jobs._revision_file(companion, asset, sha)
            except (ValueError, OSError):
                return
            yield "companion", revision.relative_to(companion).as_posix(), revision.name


def _attachments(event, base, companion, roots, private_roots):
    files = []
    for root, path, note in _journal_files(companion, event):
        if not isinstance(root, str) or not isinstance(path, str):
            continue
        try:
            file = resolve_attachment(roots, private_roots, root, path)
        except (OSError, ValueError):
            continue
        relative = "/".join(viewer_files.clean_relative(path))
        kind = viewer_files.kind_of(file.name)
        url = f"{base}/file?{urlencode({'root': root, 'path': relative})}"
        attachment_kind = {"image": "image", "video": "video", "text": "report"}.get(kind, "link")
        files.append({"kind": attachment_kind, "label": note if isinstance(note, str) and note else file.name,
                      "url": url, "root": root, "path": relative})
    if link := _external_url(event.get("link")):
        files.append({"kind": "link", "label": "Открыть ссылку", "url": link})
    return files


def _status_change(event, title):
    """Both statuses of a change in the task file. Older entries keep them only in the text
    "<was> → <now>: <title>"; the known title is cut from its end before the arrow is looked for."""
    if isinstance(event.get("status_from"), str) and isinstance(event.get("status_to"), str):
        return event["status_from"], event["status_to"]
    text = event["text"]
    # A long title is shown shortened with "…": its beginning still finds where it starts in the text.
    cut = text.rfind(": " + title.rstrip("…")) if isinstance(title, str) and title.rstrip("…") else -1
    if cut > 0:
        text = text[:cut]
    elif ": " in text:
        text = text.rsplit(": ", 1)[0] if text.count(" → ") == 1 else text
    was, arrow, now = text.partition(" → ")
    return (was.strip(), now.strip()) if arrow and was.strip() and now.strip() else None


def _question(item, text, answer_url, answer_body):
    answer = item.get("answer") or {}
    return {"id": item["id"], "text": text, "answer": answer.get("text"), "answer_at": answer.get("at"),
            "answer_url": None if answer else answer_url, "answer_body": answer_body}


def _work_summary(work):
    if not work:
        return None
    result = work.get("result")
    return {"agent": work.get("agent"), "verdict": work["verdict"], "verdict_text": work["verdict_text"],
            "result": {"id": result["id"]} if result else None,
            "claim_status": (work.get("claim") or {}).get("status")}


def timeline_view(companion: Path, project_id: str) -> dict:
    companion = companion.resolve()
    base = f"/api/connected/{quote(project_id, safe='')}"
    errors = []
    queue = changes.canonical_queue(companion, include_closed=True) or {}
    if queue.get("unreadable"):
        errors.append(f"Файл задач не читается: {queue['path']}")
    bad_lines = []
    all_events = changes.read_events(companion, bad_lines)
    events = [event for event in all_events
              if all(isinstance(event.get(key), str) for key in ("id", "kind", "at", "by", "text"))
              and all(event.get(key) is None or isinstance(event[key], str) for key in ("target", "ref"))]
    if bad_lines:
        errors.append("Журнал событий повреждён. Строки: " + ", ".join(map(str, bad_lines)))
    if len(events) != len(all_events):
        errors.append("В журнале есть записи с недопустимыми полями.")
    try:
        route = route_view(companion)
    except (OSError, ValueError, KeyError) as error:
        errors.append(f"Маршрут не читается: {error}")
        route = {"status": "error"}
    roots, private_roots = attachment_roots(companion)

    stages = []
    active_stages = [stage["id"] for stage in route.get("stages", [])]
    current = {point["stage"] for point in route.get("here", [])}
    for source, removed in (("stages", False), ("removed_stages", True)):
        for stage in route.get(source, []):
            keys = ("id", "target", "title", "track_id", "requires", "status", "said")
            stages.append({**{key: stage.get(key) for key in keys}, "work": _work_summary(stage["work"]),
                           "current": stage["id"] in current, "removed": removed, "events": []})
    branches = {key: stage["events"] for stage in stages for key in (stage["target"], stage["id"])}

    # Only a stage somebody named: a guess belongs to «Путь», where it is shown as a guess.
    from .queue_identity import queue_view
    if not bad_lines and len(events) == len(all_events):
        queue = queue_view(companion, queue, events) or {}
    aliases = queue.get("identity_aliases", {})
    words = task_words(events, active_stages, aliases=aliases)
    tasks = []
    for row in task_rows(events, queue, branches):
        word = named_stage(words, row)
        task = {**row, "work": _work_summary(row["work"]), "events": [], "stage_id": word["stage"] if word else None}
        branches[task["id"]] = task["events"]
        tasks.append(task)

    task_titles = {task["id"]: task["title"] for task in tasks}
    questions, later = {question["id"]: question for question in agent_questions(events)}, put_off(events)
    registered = registers_view(companion)["questions"]
    if registered["truncated"]:
        errors.append("Реестр вопросов показан частично.")
    register_ids = {item["id"] for item in registered["items"]}
    general = []
    for event in events:
        kind, target = event["kind"], event.get("target")
        if (kind in QUEUE_BOUNDARIES or (kind == "agent_question_answer" and event.get("ref") in questions)
                or (kind == "question_answer" and target in register_ids)
                or (kind in ("question_later", "question_reopened") and (target in questions or target in register_ids))):
            continue  # the question itself shows its state and its answer
        if kind == "question_applied" and target in questions:
            target = questions[target]["about"]  # what was done by an answer lies where the question lies
        keys = ("id", "kind", "by", "at", "text", "target", "ref", "passed", "evidence_kind", "evidence_type")
        row = {key: event[key] for key in keys if key in event}
        row["label"] = "Ручная проверка" if event.get("evidence_kind") == "manual" else LABELS.get(kind, kind)
        row["attachments"] = _attachments(event, base, companion, roots, private_roots)
        branch_target = aliases.get(target, target)
        if kind == "status_changed" and (change := _status_change(event, task_titles.get(branch_target))):
            row["status_from"], row["status_to"] = change
        if item := questions.get(event["id"]):
            answer_url = None if item["id"] in later else f"{base}/agent-questions/{quote(item['id'], safe='')}/answer"
            row["question"] = _question(item, item["text"], answer_url, {})
        branches.get(branch_target, general).append(row)

    for item in registered["items"]:
        text = "\n\n".join(dict.fromkeys(x for x in (item["title"], item["text"]) if x))
        answer_url = f"{base}/registers/answer" if item["bucket"] == "open" else None
        label = {"history": "История вопросов", "later": "Вопрос на потом", "comment": "Комментарий",
                 "issue": "Замечание"}.get(item["bucket"], "Вопрос проекта")
        general.append({"id": f"register:{item['id']}", "kind": "project_question", "at": item.get("date"), "text": text,
                        "label": label, "attachments": [],
                        "question": _question(item, text, answer_url, {"item_id": item["id"]})})

    # Who wrote each entry, signed once per author: a name, the program behind an agent and its logo.
    actors = {by: agent_clients.actor(by) for by in dict.fromkeys(event["by"] for event in events)}
    return {"route_status": route["status"], "tracks": route.get("tracks", []), "stages": stages,
            "tasks": tasks, "events": general, "actors": actors, "errors": errors}
