"""Opt-in projection for a personal status display. No prompts, paths or event text."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Callable

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import changes, jobs, questions, route, runs, stage_work, work
from .queue_identity import queue_view

SCHEMA = "buildbible.agent-status/1"
LIMIT = 60
Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=84,
                                         pattern=r"^[\p{L}\p{N} ._()«»,+№—–-]+$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Project(Strict):
    label: Label = Field(max_length=40)
    titles: dict[str, Label] = Field(default_factory=dict, max_length=512)
    stages: dict[str, Label] = Field(default_factory=dict, max_length=128)


class Destination(Strict):
    host: Key
    # Relative to this SSH user's home. Fixed output filename and no batch syntax.
    directory: str = Field(max_length=160, pattern=r"^(?:\.local/share/)?[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*$")


class Profile(Strict):
    schema_version: int = Field(ge=1, le=1)
    projects: dict[Key, Project] = Field(min_length=1, max_length=24)
    agents: dict[Key, Annotated[Label, Field(max_length=48)]] = Field(min_length=1, max_length=80)
    sftp: Destination | None = None
    mcp_sessions: bool = False


def load_profile(state: Path) -> Profile | None:
    path = state / "agent-status.json"
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 262144:
        raise ValueError("Invalid local display profile")
    return Profile.model_validate_json(path.read_bytes())


def _stamp(value):
    try:
        when = datetime.fromisoformat(value)
        if when.tzinfo:
            return when.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _live(root, events):
    """Only executions owned by this Studio, never a persisted running flag or PID."""
    with runs._LOCK:
        current = list(runs._ACTIVE.values())
    for r in current:
        if r.companion != root or r.done.is_set() or r.stop_reason or r.summary.get("status") != "running":
            continue
        try:
            if r.tree.leader_exited():
                continue
        except (OSError, ValueError):
            continue
        data = r.summary
        yield (data.get("agent"), data.get("target") if data.get("kind") in ("task", "stage") else None,
               "run", data.get("started_at"))

    opened = jobs.open_jobs(root, events)
    with jobs._ACTIVE_GUARD:
        active = dict(jobs.ACTIVE)
    for e in reversed(events):
        job = e.get("ref")
        if e["kind"] != "job_running" or opened.pop(job, None) != "running":
            continue
        ctx = active.get((str(root), job))
        if (ctx and not ctx.done.is_set() and not ctx.cancel.is_set() and ctx.by.startswith("agent:")
                and ctx.by == e["by"] and ctx.task == e.get("target")):
            yield ctx.by[6:], ctx.task, "job", e["at"]


class _Changed(ValueError):
    """Retry once on a concurrent append before reporting a partial snapshot."""


def _project(root, scope, agents, state_dir=None):
    errors = []
    journal = changes.read_events(root, errors)
    if errors:
        raise ValueError("Incomplete journal")
    events = [e for e in journal if not e.get("private")]
    queue = queue_view(root, changes.canonical_queue(root, include_closed=True), events) or {}
    plan = route.route_state(root, _snapshot=events)
    stages = {s["id"] for s in plan["stages"]}
    aliases = queue.get("identity_aliases", {})
    words = route.task_words(events, stages, aliases=aliases)
    tasks = {t["id"]: t for t in stage_work.task_rows(events, queue)}
    targets = {route.stage_target(s): s for s in stages}
    if targets:
        for key, status in work.work_state([e for e in events if e.get("target") in targets]).items():
            tasks[key] = {"id": key, "work": status}
    updates = {e["id"]: e["at"] for e in events}
    rows, live = [], set()

    def add(agent, target, state, evidence, when, session=None, activity=None):
        if agent not in agents:
            return
        key = aliases.get(target, target)
        task = tasks.get(key)
        # A question's 'about' and a free run's title can be arbitrary prose.
        if not task:
            key = None
        stage = targets.get(key) or ((stage_work.named_stage(words, task) or {}).get("stage") if task else None)
        if task and task.get("identity_requires_owner"):
            stage = None
        # A project may choose to publish friendly captions. Never infer them
        # from untrusted queue text, discussion, session names or prompts.
        label = scope.titles.get(key)
        code = key if key and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", key) else None
        rows.append({"project": scope.label, "agent": agents[agent], "task": code, "title": label,
                     "stage": (scope.stages.get(stage) or stage)[:64] if stage else None,
                     "state": state, "evidence": evidence, "updated_at": _stamp(when)})
        if session:
            rows[-1]["session"] = session
        if activity:
            rows[-1]["activity"] = activity

    for agent, target, kind, when in _live(root, events):
        key = (agent, aliases.get(target, target))
        if key not in live:
            add(agent, target, "running", kind, when)
            live.add(key)

    from .mcp_presence import observe
    issue = False
    try:
        sessions, links = observe(state_dir, root, agents)
    except (OSError, sqlite3.Error, TypeError, ValueError):
        sessions, links, issue = [], {}, True
    owned = {}
    for key, task in tasks.items():
        claim = (task.get("work") or {}).get("claim") or {}
        if (claim.get("claim_id") and claim.get("status") in {"active", "returned"}
                and not task.get("identity_requires_owner") and task.get("status") not in stage_work.GONE
                and task.get("status") not in stage_work.CLOSED):
            owned[claim.get("holder"), claim["claim_id"]] = key
    for agent, sid, activity, at, ref, busy in sessions:
        key = owned.get(("agent:" + agent, ref))
        if ref and not key:
            continue  # The claim was released, transferred, submitted or closed.
        add(agent, key, "running" if busy else "recent", "mcp", at, sid, activity)
        if key:
            live.add((agent, key))

    for key, t in tasks.items():
        claim = (t.get("work") or {}).get("claim") or {}
        state = {"active": "assigned", "awaiting_review": "review", "returned": "returned",
                 "conflict": "conflict"}.get(claim.get("status"))
        if not state or t.get("status") in stage_work.GONE:
            continue
        if t.get("identity_requires_owner"):
            state = "conflict"
        holders = claim.get("conflicting_actors") or [claim.get("holder")]
        for actor in holders:
            if not actor or not actor.startswith("agent:"):
                continue
            if state == "assigned" and ((actor[6:], key) in live or t.get("status") in stage_work.CLOSED):
                continue
            ref = claim.get("result_id") if state == "review" else claim.get("claim_id")
            when = updates.get(ref)
            if state == "returned":
                when = ((t.get("work") or {}).get("decision") or {}).get("at")
            if state == "assigned":
                when = (claim.get("checkpoint") or {}).get("at") or when
            add(actor[6:], key, state, "claim", when, links.get((actor[6:], ref), (None, None))[0])
    for q in questions.agent_questions(events):
        if not q["answer"]:
            sid, claim_id = links.get((q["agent"], q["id"]), (None, None))
            about = aliases.get(q["about"], q["about"])
            if sid:
                # The agent can ask about anything. Only an exact current claim
                # proves which task this particular session is working on.
                current = owned.get(("agent:" + q["agent"], claim_id))
                about = current if about in (None, current) else None
            add(q["agent"], about, "question", "question", q["at"], sid)
    if changes.read_events(root, errors) != journal or errors:
        raise _Changed("Concurrent project update")
    return rows, issue


def snapshot(profile: Profile, resolve: Callable[[str], Path], *, state: Path | None = None) -> dict:
    observed = datetime.now(timezone.utc).isoformat()
    rows = []
    partial = False
    for pid, scope in profile.projects.items():
        try:
            root = resolve(pid).resolve(strict=True)
            meta = json.loads((root / ".buildbible/project.json").read_text(encoding="utf-8-sig"))
            if meta["id"] != pid:
                raise ValueError("Project identity changed")
            cache = state if profile.mcp_sessions else None
            try:
                items, issue = _project(root, scope, profile.agents, cache)
            except _Changed:
                items, issue = _project(root, scope, profile.agents, cache)
            rows.extend(items)
            partial |= issue
        except (OSError, ValueError, TypeError, LookupError):
            partial = True
    priority = ("running", "question", "conflict", "recent", "review", "returned", "assigned")
    rows.sort(key=lambda r: r["updated_at"] or "", reverse=True)
    rows.sort(key=lambda r: priority.index(r["state"]))
    return {"schema": SCHEMA, "observed_at": observed, "partial": partial or len(rows) > LIMIT, "rows": rows[:LIMIT]}
