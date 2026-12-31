"""One order, one run (V-112): a repeated request with the same order key gets the first answer.

The browser gives every order (a task, a note, an agent run) its own key: the ``Idempotency-Key`` header or, through
the PC relay that passes only a few headers, the ``idem`` query parameter. When the connection breaks after the
Studio already acted, the browser or the remote Studio's queue sends the order again with the same key, and the
Studio answers with what it answered the first time instead of acting twice. Only successful answers are kept: a
refused order may be sent again after the reason is gone. A second request with the same key while the first one
is still running is answered ``409`` with ``in_progress``; the sender tries later.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Set
from urllib.parse import parse_qs

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .pc_queue import BODY_LIMIT, KEY, order_route

KEEP_SECONDS = 14 * 24 * 3600
HEADER = "idempotency-key"
QUERY = "idem"


def digest(path: str, body: bytes) -> str:
    """What makes two requests the same order: the route and the meaning of the JSON body, not its spelling — the
    browser sends Cyrillic as is, the remote Studio's queue as ``\\u`` escapes."""
    try:
        canon = json.dumps(json.loads(body.decode("utf-8")), ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8") if body.strip() else b""
    except (UnicodeDecodeError, ValueError):
        canon = body
    return hashlib.sha256(path.encode("utf-8") + b"\0" + canon).hexdigest()


def order_key(scope: Scope) -> Optional[str]:
    """The order key a request carries, or None."""
    keys = Headers(scope=scope).getlist(HEADER)
    if not keys:
        keys = parse_qs(scope.get("query_string", b"").decode("latin-1")).get(QUERY, [])
    return keys[0] if len(keys) == 1 else ("" if keys else None)


class IdempotentOrders:
    """ASGI middleware: answers a repeated order from the store in ``folder``."""

    def __init__(self, app: ASGIApp, folder: Path):
        self.app = app
        self.folder = Path(folder)
        self._lock = threading.Lock()
        self._running: Set[str] = set()
        self._pruned = 0.0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or order_route(scope["method"], scope["path"]) is None:
            await self.app(scope, receive, send)
            return
        key = order_key(scope)
        if key is None:
            await self.app(scope, receive, send)
            return
        if not KEY.match(key):
            await JSONResponse({"detail": "Номер поручения — от 16 до 64 латинских букв, цифр и дефисов"}, 422)(
                scope, receive, send)
            return
        body = b""
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > BODY_LIMIT:
                await JSONResponse({"detail": "Поручение слишком большое"}, 413)(scope, receive, send)
                return
        same = digest(scope["path"], body)
        kept = self._read(key)
        if kept is not None:
            if kept.get("digest") != same:
                answer = JSONResponse({"detail": "Этот номер поручения уже занят другим поручением"}, 422)
            else:
                answer = JSONResponse(kept["answer"], kept["status"], headers={"Idempotent-Replayed": "true"})
            await answer(scope, receive, send)
            return
        with self._lock:
            busy = key in self._running
            if not busy:
                self._running.add(key)
        if busy:
            await JSONResponse({"detail": "Это поручение ещё выполняется", "in_progress": True}, 409)(
                scope, receive, send)
            return
        try:
            await self._run(scope, send, key, same, body)
        finally:
            with self._lock:
                self._running.discard(key)

    async def _run(self, scope: Scope, send: Send, key: str, digest: str, body: bytes) -> None:
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        status, chunks = 0, []

        async def capture(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
            await send(message)

        await self.app(scope, replay, capture)
        if 200 <= status < 300:
            try:
                answer: Any = json.loads(b"".join(chunks) or b"null")
            except ValueError:
                return  # not a JSON answer: nothing the queue could show, and nothing to keep
            self._write(key, {"key": key, "digest": digest, "status": status, "answer": answer, "at": time.time()})

    def _file(self, key: str) -> Path:
        return self.folder / f"{key}.json"

    def _read(self, key: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(self._file(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write(self, key: str, record: Dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._file(key)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        self._prune()

    def _prune(self) -> None:
        now = time.time()
        if now - self._pruned < 3600:
            return
        self._pruned = now
        for path in self.folder.glob("*.json"):
            try:
                if now - path.stat().st_mtime > KEEP_SECONDS:
                    path.unlink()
            except OSError:
                continue
