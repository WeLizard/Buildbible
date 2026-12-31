"""Local, opt-in observations of stdio calls. Never persist arguments or tool output."""
from __future__ import annotations

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time

from .machine_lock import state_dir

LEASE = 90
RECENT = 300
MAX_FOCUS = 8 * 3600
MAX_LINK = 30 * 86400
ACTIONS = {"take_task": "task", "task_checkpoint": "checkpoint", "run_check": "check",
           "start_job": "operation", "start_pipeline": "operation", "keep_output": "operation",
           "import_asset": "operation", "use_tool": "tool", "capture_draft": "operation"}
STOP = {"release_task", "ask_owner", "submit_stage", "report_result"}
_current = ContextVar("mcp_observation", default=None)


def receipt(event):
    """Only the handler that obtained this exact event may associate it."""
    call = _current.get()
    if call is not None and isinstance(event, dict) and event.get("by") == "agent:" + call.agent:
        if not event.get("private"):
            call.event = (event.get("kind"), event.get("id"), event.get("claim_id"), event.get("target"))
    return event


def resume(task, claim):
    """Called only for an explicitly selected task that project_entry says is resumable."""
    call = _current.get()
    if call is not None and task and claim:
        call.event = ("resume", None, claim, task)


def _db(state):
    return state / "agent-status-sessions.sqlite3"


@contextmanager
def _connect(state, *, write=False):
    path = _db(state)
    if path.is_symlink():
        raise ValueError("Invalid status cache")
    uri = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=.25)) as db, db:
        if write:
            if os.name != "nt":
                path.chmod(0o600)
            db.execute("CREATE TABLE IF NOT EXISTS local(id INTEGER PRIMARY KEY, seed BLOB)")
            db.execute("INSERT OR IGNORE INTO local VALUES(1,randomblob(32))")
            db.execute("CREATE TABLE IF NOT EXISTS focus(scope, sid, claim, task, at, PRIMARY KEY(scope,sid))")
            db.execute("CREATE TABLE IF NOT EXISTS links(scope, ref, sid, claim, at, PRIMARY KEY(scope,ref))")
            db.execute("CREATE TABLE IF NOT EXISTS calls(scope, sid, nonce PRIMARY KEY, activity, at, claim, busy)")
        seed = db.execute("SELECT seed FROM local WHERE id=1").fetchone()[0]
        yield db, seed


def _alias(seed, *parts):
    return hmac.digest(seed, "\0".join(parts).encode(), "sha256").hex().upper()[:32]


def _scope(seed, root, agent):
    return _alias(seed, "scope", os.path.normcase(str(root.resolve())), agent)


def _enabled(state, root, agent):
    from .agent_status import load_profile
    if os.environ.get("BUILDBIBLE_RUN_ID"):
        return False
    profile = load_profile(state)
    if not profile or not profile.mcp_sessions or agent not in profile.agents:
        return False
    manifest = json.loads((root / ".buildbible/project.json").read_text(encoding="utf-8-sig"))
    return manifest["id"] in profile.projects


def _tidy(db, now):
    for table, ttl in (("calls", RECENT), ("focus", MAX_FOCUS), ("links", MAX_LINK)):
        db.execute(f"DELETE FROM {table} WHERE at < ? OR at > ?", (now - ttl, now + 5))


def _identity(agent):
    # A configured stdio child serves a single transport. Never accept a session
    # id from MCP tool arguments or reuse a PID as the connection identity.
    native = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}.get(agent)
    return (os.environ.get(native) if native else None) or secrets.token_hex(24)


class _Call:
    event = None

    def __init__(self, state, root, agent, identity, name, args):
        self.state, self.root, self.agent, self.name = state, root, agent, name
        self.nonce = secrets.token_hex(16)
        self.stop = threading.Event()
        now = time.time()
        with _connect(state, write=True) as (db, seed):
            _tidy(db, now)
            self.key = (_scope(seed, root, agent), _alias(seed, "session", identity))
            previous = db.execute("SELECT claim,task FROM focus WHERE scope=? AND sid=?", self.key).fetchone()
            # A different explicit task will be checked against the exact
            # generation in the journal. Never infer ownership from a task id.
            claim = previous[0] if previous else None
            if args.get("claim_id") and args["claim_id"] != claim:
                claim = None
            selected = args.get("task_id") or args.get("task")
            if name == "take_task" or (selected and previous and previous[1] != _alias(seed, "task", selected)):
                claim = None
            self.focus = claim
            db.execute("INSERT INTO calls VALUES(?,?,?,?,?,?,1)",
                       (*self.key, self.nonce, ACTIONS.get(name, "read"), now, claim))
        thread = threading.Thread(target=self.refresh, daemon=True, name="mcp-observation")
        thread.start()

    def refresh(self):
        while not self.stop.wait(LEASE / 3):
            try:
                if not _enabled(self.state, self.root, self.agent):
                    return
                with _connect(self.state, write=True) as (db, _):
                    db.execute("UPDATE calls SET at=? WHERE nonce=? AND busy=1", (time.time(), self.nonce))
            except Exception:
                return

    def finish(self, success):
        self.stop.set()
        now = time.time()
        with _connect(self.state, write=True) as (db, seed):
            if not success or not _enabled(self.state, self.root, self.agent):
                db.execute("DELETE FROM calls WHERE nonce=?", (self.nonce,))
                return
            if self.event:
                kind, ref, claim, target = self.event
                if kind in {"take", "checkpoint", "resume"}:
                    claim = ref if kind == "take" else claim
                    if claim and target:
                        db.execute("INSERT OR REPLACE INTO focus VALUES(?,?,?,?,?)",
                                   (*self.key, claim, _alias(seed, "task", target), now))
                        db.execute("UPDATE calls SET claim=? WHERE nonce=?", (claim, self.nonce))
                if kind in {"result", "agent_question"}:
                    db.execute("INSERT OR IGNORE INTO links VALUES(?,?,?,?,?)",
                               (self.key[0], ref, self.key[1], self.focus, now))
            db.execute("DELETE FROM calls WHERE scope=? AND sid=? AND busy=0", self.key)
            if self.name in STOP:
                db.execute("DELETE FROM calls WHERE nonce=?", (self.nonce,))
                if self.name != "ask_owner":
                    db.execute("DELETE FROM focus WHERE scope=? AND sid=?", self.key)
            else:
                db.execute("UPDATE calls SET busy=0,at=? WHERE nonce=?", (now, self.nonce))


class ObservedTools:
    """Preserve the SDK tool schema, errors, permission checks and results."""

    def __init__(self, server, agent, root=None, workbench=None):
        self.server, self.agent = server, agent
        self.root, self.workbench = root, workbench
        self.identity = _identity(agent)

    def begin(self, name, args):
        state = self.workbench.state_dir if self.workbench else state_dir()
        if not (state / "agent-status.json").is_file():
            return None
        root = self.root
        if self.workbench:
            if not args.get("project_id"):
                return None
            _, root = self.workbench._project(args["project_id"])
        if _enabled(state, root, self.agent):
            return _Call(state, root, self.agent, self.identity, name, args)

    def tool(self):
        def register(fn):
            @wraps(fn)
            def observed(*args, **kwargs):
                try:
                    call = self.begin(fn.__name__, kwargs)
                except Exception:
                    call = None
                if call is None:
                    return fn(*args, **kwargs)
                token = _current.set(call)
                success = False
                try:
                    result = fn(*args, **kwargs)
                    success = True
                    return result
                finally:
                    _current.reset(token)
                    try:
                        call.finish(success)
                    except Exception:
                        pass  # Observation must never turn a committed action into a failed tool call.
            return self.server.tool()(observed)
        return register


def hook(root, agent, event, session):
    """Existing client hooks can end a turn or confirm another action in a bound session."""
    state = state_dir()
    if not session or not _db(state).is_file() or event not in {"PostToolUse", "Stop", "UserPromptSubmit"}:
        return
    if not _enabled(state, root, agent):
        return
    now = time.time()
    with _connect(state, write=True) as (db, seed):
        key = (_scope(seed, root, agent), _alias(seed, "session", session))
        if event != "PostToolUse":
            db.execute("DELETE FROM calls WHERE scope=? AND sid=? AND busy=0", key)
            db.execute("DELETE FROM focus WHERE scope=? AND sid=?", key)
        else:
            db.execute("UPDATE calls SET at=?,activity='work' WHERE scope=? AND sid=? AND busy=0 "
                       "AND claim IS NOT NULL AND at BETWEEN ? AND ?", (now, *key, now-RECENT, now-2))


def observe(state, root, agents):
    if state is None or not _db(state).is_file():
        return [], {}
    now = time.time()
    rows, links = [], {}
    with _connect(state) as (db, seed):
        for agent in agents:
            scope = _scope(seed, root, agent)
            for ref, sid, claim in db.execute("SELECT ref,sid,claim FROM links WHERE scope=? AND at BETWEEN ? AND ?",
                                       (scope, now-MAX_LINK, now)):
                if re.fullmatch("[0-9A-F]{32}", sid):
                    links[agent, ref] = (sid[:8], claim)
            seen = set()
            for sid, activity, at, claim, busy in db.execute(
                    "SELECT sid,activity,at,claim,busy FROM calls WHERE scope=? AND at BETWEEN ? AND ? "
                    "ORDER BY busy DESC, at DESC", (scope, now-RECENT, now)):
                if sid in seen or not re.fullmatch("[0-9A-F]{32}", sid) or activity not in {*ACTIONS.values(), "read", "work"}:
                    continue
                seen.add(sid)
                live = bool(busy) and now-at < LEASE
                rows.append((agent, sid[:8], activity, datetime.fromtimestamp(at, timezone.utc).isoformat(), claim, live))
    return rows, links
