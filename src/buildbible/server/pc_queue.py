"""Orders the owner leaves while the project PC is unreachable (V-112).

The remote Studio on the always-on server keeps only the order itself — which route of which project, the request
body and its state — never project data: tasks, journals and files stay on the PC. Every order carries the key the
browser gave it (``Idempotency-Key``); the same key never makes a second order, and the PC's Studio answers a
repeated key with the first answer (``server/idempotency.py``), so a lost connection after the start never starts
the work twice. When the PC is back, ``deliver`` hands the waiting orders over through the same authenticated relay
the browser uses, oldest first, and keeps the PC's answer.

States: ``waiting`` (the PC is unreachable), ``sending`` (being handed over; it can no longer be taken back),
``delivered`` (the PC took it; the PC's answer is kept for two weeks, so the owner sees what came of it), ``failed``
(the PC refused it, with its reason). An order that waits is never shown as started. A ``sending`` order whose
sender died is sent again: the PC answers a repeated key with its first answer. One process delivers (the frontend
runs as one uvicorn worker).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .public_policy import CONNECTED

KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{15,63}$")
# What may wait for the PC: a task, a note or an answer to the project's journal, a word on a task, and an agent run. Program starts,
# jobs and file writes act on the PC at once and are refused while it is away.
ORDER_ROUTES = re.compile(rf"(?P<project>{CONNECTED})/(?:events|runs|tasks/decide)")
BODY_LIMIT = 1024 * 1024  # a decision carries the pictures of his marks; the page keeps them within it
KEEP_SECONDS = 14 * 24 * 3600
WAITING_LIMIT = 200
STATES = ("waiting", "sending", "delivered", "failed")
OPEN = ("waiting", "sending")
SETTLED = ("delivered", "failed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def order_route(method: str, path: str) -> Optional[str]:
    """The project id of a route that may wait for the PC, or None."""
    if method != "POST":
        return None
    match = ORDER_ROUTES.fullmatch(path)
    return match.group("project").rsplit("/", 1)[1] if match else None


class OrderQueue:
    """One JSON file per order in ``folder``; writes are atomic and serialized in this process."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._lock = threading.Lock()

    def _file(self, key: str) -> Path:
        if not KEY.match(key):
            raise ValueError("Номер поручения — от 16 до 64 латинских букв, цифр и дефисов")
        return self.folder / f"{key}.json"

    def _write(self, order: Dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._file(order["key"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(order, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(self._file(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def put(self, key: str, method: str, path: str, body: bytes) -> Tuple[Dict[str, Any], bool]:
        """The order with this key; ``created`` is False when the key was already taken (nothing new is made)."""
        project = order_route(method, path)
        if project is None:
            raise ValueError("Это действие не может ждать ПК: оно выполняется на ПК сразу")
        if len(body) > BODY_LIMIT:
            raise ValueError("Поручение слишком большое")
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Тело поручения — не JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("Тело поручения — не объект JSON")
        with self._lock:
            existing = self.get(key)
            if existing is not None:
                if existing["path"] != path or existing["body"] != payload:
                    raise ValueError("Этот номер поручения уже занят другим поручением")
                return existing, False
            if len(self.waiting()) >= WAITING_LIMIT:
                raise ValueError(f"Без ПК ждут уже {WAITING_LIMIT} поручений: новые — когда ПК их заберёт")
            order = {"key": key, "project": project, "method": method, "path": path, "body": payload,
                     "at": _now(), "seq": time.time_ns(), "state": "waiting", "tries": 0, "last_try": None,
                     "answer": None, "detail": ""}
            self._write(order)
            return order, True

    def orders(self) -> List[Dict[str, Any]]:
        rows = []
        for path in self.folder.glob("*.json") if self.folder.is_dir() else []:
            try:
                rows.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return sorted(rows, key=lambda o: (o.get("seq") or 0, o.get("at") or ""))

    def waiting(self) -> List[Dict[str, Any]]:
        """Orders still to hand over, oldest first (a ``sending`` one whose sender stopped included)."""
        return [o for o in self.orders() if o.get("state") in OPEN]

    def claim(self, key: str) -> bool:
        """Mark an order as being handed over; False when it was taken back meanwhile."""
        with self._lock:
            order = self.get(key)
            if order is None or order.get("state") not in OPEN:
                return False
            order["state"] = "sending"
            self._write(order)
            return True

    def settle(self, key: str, state: str, *, answer: Any = None, detail: str = "") -> Optional[Dict[str, Any]]:
        """Record what came of an order. A settled order is never put back to waiting."""
        if state not in STATES:
            raise ValueError(f"Unknown order state {state}")
        with self._lock:
            order = self.get(key)
            if order is None:
                return None
            if order.get("state") in SETTLED and state not in SETTLED:
                return order
            order.update(state=state, answer=answer, detail=detail[:500], tries=order["tries"] + 1, last_try=_now(),
                         settled_at=_now() if state != "waiting" else None)
            self._write(order)
            return order

    def prune(self, now: Optional[float] = None) -> int:
        """Settled orders leave after two weeks; a waiting one stays until the PC takes it or the owner removes it."""
        now = time.time() if now is None else now
        gone = 0
        for order in self.orders():
            if order.get("state") == "waiting" or not order.get("settled_at"):
                continue
            settled = datetime.fromisoformat(order["settled_at"]).timestamp()
            if now - settled > KEEP_SECONDS:
                self._file(order["key"]).unlink(missing_ok=True)
                gone += 1
        return gone

    def remove(self, key: str) -> bool:
        """The owner takes back an order that still waits."""
        with self._lock:
            order = self.get(key)
            if order is None or order.get("state") != "waiting":
                return False  # being handed over or already settled: it is the PC's now
            self._file(key).unlink(missing_ok=True)
            return True


# send(order) -> (status, answer): status None when the PC cannot be reached at all.
Sender = Callable[[Dict[str, Any]], Tuple[Optional[int], Any]]


def deliver(queue: OrderQueue, send: Sender) -> Dict[str, int]:
    """Hand the waiting orders to the PC, oldest first. Stops at the first order the PC cannot take for now: the
    rest keep their order. An answer the PC gives with the same key is the first one, so a resend is harmless."""
    done = {"delivered": 0, "failed": 0, "waiting": 0}
    pending = queue.waiting()
    for index, order in enumerate(pending):
        if not queue.claim(order["key"]):
            continue  # taken back by the owner a moment ago
        status, answer = send(order)
        if status is None or status in RETRY or status == 409 and _busy(answer):
            queue.settle(order["key"], "waiting", detail=_detail(answer) or "ПК недоступен")
            done["waiting"] += len(pending) - index
            break
        if 200 <= status < 300:
            queue.settle(order["key"], "delivered", answer=answer)
            done["delivered"] += 1
        else:
            queue.settle(order["key"], "failed", answer=answer, detail=_detail(answer) or f"ПК ответил {status}")
            done["failed"] += 1
    return done


RETRY = (408, 429, 502, 503, 504)


def _detail(answer: Any) -> str:
    if isinstance(answer, dict) and isinstance(answer.get("detail"), str):
        return answer["detail"]
    return ""


def _busy(answer: Any) -> bool:
    """The PC's Studio is still answering the same key (a first request is in progress): try again later."""
    return isinstance(answer, dict) and answer.get("in_progress") is True
