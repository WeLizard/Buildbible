"""Event bus providing SQLite event log queries and real-time pub/sub."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import List, Dict, Any, Optional

from ..core.models import Event, utc_now
from ..storage.db import DatabaseManager


class EventBus:
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager
        self._subscribers: List[asyncio.Queue] = []

    def publish_event(
        self,
        project_id: str,
        actor_id: str,
        event_type: str,
        payload: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        correlation_id: Optional[str] = None,
        task_id: Optional[str] = None,
        run_id: Optional[str] = None
    ) -> Event:
        """Persists event to database and dispatches to active subscribers.
        If idempotency_key is provided and already recorded, returns the existing event.
        """
        p_load = payload or {}
        now = utc_now()

        with self.db_manager.get_connection() as conn:
            # Idempotency deduplication check
            if idempotency_key:
                cur = conn.execute(
                    "SELECT * FROM events WHERE idempotency_key = ?",
                    (idempotency_key,)
                )
                existing = cur.fetchone()
                if existing:
                    return Event(
                        event_id=existing["event_id"],
                        project_id=existing["project_id"],
                        actor_id=existing["actor_id"],
                        event_type=existing["event_type"],
                        payload=json.loads(existing["payload_json"] or "{}"),
                        idempotency_key=existing["idempotency_key"],
                        correlation_id=existing["correlation_id"],
                        task_id=existing["task_id"],
                        run_id=existing["run_id"],
                        created_at=datetime.fromisoformat(existing["created_at"]) if isinstance(existing["created_at"], str) else existing["created_at"]
                    )

            cur = conn.execute(
                """
                INSERT INTO events (
                    project_id, actor_id, event_type, payload_json,
                    idempotency_key, correlation_id, task_id, run_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id, actor_id, event_type, json.dumps(p_load),
                    idempotency_key, correlation_id, task_id, run_id, now.isoformat()
                )
            )
            event_id = cur.lastrowid
            conn.commit()

        event = Event(
            event_id=event_id,
            project_id=project_id,
            actor_id=actor_id,
            event_type=event_type,
            payload=p_load,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            task_id=task_id,
            run_id=run_id,
            created_at=now
        )

        # Notify in-memory async listeners
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except Exception:
                pass

        return event

    def list_events(
        self,
        project_id: Optional[str] = None,
        limit: int = 50,
        since_event_id: Optional[int] = None
    ) -> List[Event]:
        """Queries recent events or events since a durable resume cursor."""
        with self.db_manager.get_connection() as conn:
            if since_event_id is not None:
                if project_id:
                    cur = conn.execute(
                        "SELECT * FROM events WHERE project_id = ? AND event_id > ? ORDER BY event_id ASC LIMIT ?",
                        (project_id, since_event_id, limit)
                    )
                else:
                    cur = conn.execute(
                        "SELECT * FROM events WHERE event_id > ? ORDER BY event_id ASC LIMIT ?",
                        (since_event_id, limit)
                    )
            else:
                if project_id:
                    cur = conn.execute(
                        "SELECT * FROM events WHERE project_id = ? ORDER BY event_id DESC LIMIT ?",
                        (project_id, limit)
                    )
                else:
                    cur = conn.execute(
                        "SELECT * FROM events ORDER BY event_id DESC LIMIT ?",
                        (limit,)
                    )
            rows = cur.fetchall()
            events = []
            for r in rows:
                events.append(Event(
                    event_id=r["event_id"],
                    project_id=r["project_id"],
                    actor_id=r["actor_id"],
                    event_type=r["event_type"],
                    payload=json.loads(r["payload_json"] or "{}"),
                    idempotency_key=r["idempotency_key"] if "idempotency_key" in r.keys() else None,
                    correlation_id=r["correlation_id"] if "correlation_id" in r.keys() else None,
                    task_id=r["task_id"] if "task_id" in r.keys() else None,
                    run_id=r["run_id"] if "run_id" in r.keys() else None,
                    created_at=datetime.fromisoformat(r["created_at"]) if isinstance(r["created_at"], str) else r["created_at"]
                ))
            return events

    def subscribe(self) -> asyncio.Queue:
        """Subscribes an async queue to live events."""
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)
