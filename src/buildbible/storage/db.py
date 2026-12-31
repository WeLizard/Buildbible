"""SQLite database management for BuildBible executions, events, and locks."""
from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects_index (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    correlation_id TEXT,
    task_id TEXT,
    run_id TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS task_runs (
    run_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    stage_id TEXT,
    actor_id TEXT NOT NULL,
    generation INTEGER DEFAULT 1,
    attempt INTEGER DEFAULT 1,
    fencing_token TEXT,
    pid INTEGER,
    command_json TEXT DEFAULT '[]',
    process_receipt_json TEXT DEFAULT '{}',
    status TEXT NOT NULL,
    write_scope_json TEXT DEFAULT '[]',
    lease_expires_at TEXT NOT NULL,
    started_at TEXT DEFAULT CURRENT_TIMESTAMP,
    ended_at TEXT,
    exit_code INTEGER,
    result_summary TEXT,
    artifacts_json TEXT DEFAULT '[]',
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    blockers TEXT,
    next_action TEXT,
    artifacts_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS active_locks (
    resource_key TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    owner_actor_id TEXT NOT NULL,
    lease_expires_at TEXT NOT NULL,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS ecc_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT,
    command TEXT NOT NULL,
    cwd TEXT,
    exit_code INTEGER NOT NULL,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ecc_tools (
    tool_id TEXT PRIMARY KEY,
    project_id TEXT,
    pattern TEXT NOT NULL,
    occurrences INTEGER NOT NULL,
    confidence_score REAL NOT NULL,
    proposed_function_name TEXT NOT NULL,
    proposed_test TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def user_data_dir() -> Path:
    """The per-user data folder: state of an installed app belongs here, not in the code folder."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "BuildBible"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "buildbible"


def get_default_db_path() -> Path:
    """Where the database lives, in this order (BB-30):

    1. ``BUILDBIBLE_STATE_DIR`` - an explicit state folder;
    2. ``BUILDBIBLE_HOME`` - older setups: ``<home>/.buildbible_state``;
    3. the per-user data folder (``%LOCALAPPDATA%/BuildBible``, ``$XDG_DATA_HOME/buildbible``) -
       or the folder named in its ``state_dir.txt``: the owner keeps his data elsewhere, and every
       way to start BuildBible without the variable (another launcher, a bare command) finds the
       same data instead of an empty Studio.
    """
    env_dir = os.environ.get("BUILDBIBLE_STATE_DIR")
    if env_dir:
        return Path(env_dir) / "buildbible.db"
    home = os.environ.get("BUILDBIBLE_HOME")
    if home:
        return Path(home) / ".buildbible_state" / "buildbible.db"
    return moved_state_dir(user_data_dir()) / "buildbible.db"


POINTER = "state_dir.txt"


def moved_state_dir(default: Path) -> Path:
    """The folder named in ``<default>/state_dir.txt`` when it exists; otherwise ``default``."""
    try:
        target = (Path(default) / POINTER).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return Path(default)
    return Path(target) if target and Path(target).is_absolute() and Path(target).is_dir() else Path(default)


class DatabaseManager:
    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            db_path = get_default_db_path()
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with self.get_connection() as conn:
            conn.executescript(SCHEMA_SQL)
            self._migrate_db(conn)
            conn.commit()

    def _migrate_db(self, conn: sqlite3.Connection) -> None:
        cur = conn.execute("PRAGMA table_info(task_runs)")
        existing_cols = {row["name"] for row in cur.fetchall()}
        for col, col_type in [
            ("attempt", "INTEGER DEFAULT 1"),
            ("fencing_token", "TEXT"),
            ("pid", "INTEGER"),
            ("command_json", "TEXT DEFAULT '[]'"),
            ("process_receipt_json", "TEXT DEFAULT '{}'"),
        ]:
            if col not in existing_cols:
                conn.execute(f"ALTER TABLE task_runs ADD COLUMN {col} {col_type}")

        cur = conn.execute("PRAGMA table_info(events)")
        existing_event_cols = {row["name"] for row in cur.fetchall()}
        for col, col_type in [
            ("idempotency_key", "TEXT"),
            ("correlation_id", "TEXT"),
            ("task_id", "TEXT"),
            ("run_id", "TEXT"),
        ]:
            if col not in existing_event_cols:
                conn.execute(f"ALTER TABLE events ADD COLUMN {col} {col_type}")

        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_events_idempotency ON events(idempotency_key) WHERE idempotency_key IS NOT NULL;")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_resume ON events(project_id, event_id);")

    @contextmanager
    def get_connection(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
        finally:
            conn.close()
