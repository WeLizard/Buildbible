"""Lease-based lock manager to prevent concurrent writers and collision."""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from .db import DatabaseManager
from ..core.exceptions import LockAcquisitionError
from ..core.process_utils import is_process_running


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_key(key: str) -> str:
    """Normalizes resource keys for case-insensitive and slash-canonicalized comparison."""
    norm = key.replace("\\", "/").casefold().strip()
    while "//" in norm:
        norm = norm.replace("//", "/")
    if norm.endswith("/") and len(norm) > 1:
        norm = norm.rstrip("/")
    return norm


class LockManager:
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager

    def acquire_locks_batch(
        self,
        resource_keys: List[str],
        project_id: str,
        actor_id: str,
        lease_seconds: int = 60,
        metadata: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        """Claim a batch in one transaction, including collision checks."""
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self.acquire_in(conn, resource_keys, project_id, actor_id, lease_seconds, metadata or {})
            conn.commit()
        return list(resource_keys)

    def acquire_lock(
        self, resource_key: str, project_id: str, actor_id: str, lease_seconds: int = 60,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        self.acquire_locks_batch([resource_key], project_id, actor_id, lease_seconds, metadata)
        return True

    @staticmethod
    def acquire_in(conn, keys, project_id, actor_id, lease_seconds, metadata):
        """Called inside BEGIN IMMEDIATE. Even the same actor can have two distinct runs."""
        now = utc_now()
        expires = (now + timedelta(seconds=lease_seconds)).isoformat()
        for key in keys:
            norm = normalize_key(key)
            existing = None
            for row in conn.execute("SELECT * FROM active_locks"):
                other = normalize_key(row["resource_key"])
                if not (other == norm or other.startswith(norm + "/") or norm.startswith(other + "/")):
                    continue
                if other == norm:
                    existing = row["resource_key"]
                old = json.loads(row["metadata_json"] or "{}")
                if row["owner_actor_id"] == actor_id and not old.get("tree") and not metadata.get("tree"):
                    if (old.get("pid") and is_process_running(old["pid"])
                            and (not old.get("run_id") or old["run_id"] != metadata.get("run_id"))):
                        raise LockAcquisitionError(f"Resource '{key}' still has an active writer")
                    continue  # manual leases can be superseded by the same actor
                if old.get("tree") and old["tree"] == metadata.get("tree"):
                    continue
                until = datetime.fromisoformat(row["lease_expires_at"])
                if until.tzinfo is None:
                    until = until.replace(tzinfo=timezone.utc)
                if old.get("tree") or until > now:
                    raise LockAcquisitionError(f"Resource '{key}' conflicts with lock '{other}' held by '{row['owner_actor_id']}'")
                if old.get("pid") and is_process_running(old["pid"]):
                    raise LockAcquisitionError(f"Resource '{key}' owner process PID {old['pid']} is still active")
            conn.execute(
                "INSERT OR REPLACE INTO active_locks "
                "(resource_key, owner_actor_id, project_id, lease_expires_at, metadata_json) VALUES (?, ?, ?, ?, ?)",
                (existing or norm, actor_id, project_id, expires, json.dumps(metadata)),
            )

    @staticmethod
    def run_locks(conn, run_id, actor_id):
        for row in conn.execute("SELECT resource_key, metadata_json FROM active_locks WHERE owner_actor_id = ?",
                                (actor_id,)).fetchall():
            meta = json.loads(row["metadata_json"] or "{}")
            if meta.get("run_id") == run_id:
                yield row["resource_key"], meta

    @classmethod
    def release_run(cls, conn, run_id, actor_id):
        """Only in the transaction recording the terminal state."""
        for key, _ in cls.run_locks(conn, run_id, actor_id):
            conn.execute("DELETE FROM active_locks WHERE resource_key = ?", (key,))

    def release_lock(self, resource_key: str, actor_id: str, run_id: Optional[str] = None) -> bool:
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for row in conn.execute("SELECT * FROM active_locks WHERE owner_actor_id = ?", (actor_id,)):
                if normalize_key(row["resource_key"]) != normalize_key(resource_key):
                    continue
                meta = json.loads(row["metadata_json"] or "{}")
                if (meta.get("tree") or meta.get("run_id") not in (None, run_id)
                        or (meta.get("pid") and is_process_running(meta["pid"]))):
                    return False
                conn.execute("DELETE FROM active_locks WHERE resource_key = ?", (row["resource_key"],))
                conn.commit()
                return True
            return False
