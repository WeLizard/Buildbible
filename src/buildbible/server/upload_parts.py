"""One big request sent in pieces: the entrance from outside takes a megabyte at a time, a picture of a screen is several (V-190).

The pieces wait in memory, come in any order and may come twice (a phone loses its connection). What was not finished in ten
minutes is forgotten. A finished upload is remembered for as long, so that a repeated last piece gets the answer it missed;
one that comes while the first is still being saved waits for it (``made``).
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

MAX_PIECES = 200
KEEP_SECONDS = 600
OPEN_AT_ONCE = 4
SAVING_SECONDS = 30


class Pieces:
    def __init__(self, limit: int, clock=time.monotonic) -> None:
        self.limit, self.clock = limit, clock
        self._lock = threading.Lock()
        self._open: Dict[str, Dict[str, Any]] = {}
        self._made: Dict[str, tuple] = {}
        self._saving: Dict[str, threading.Event] = {}

    def _forget(self) -> None:
        now = self.clock()
        self._open = {k: v for k, v in self._open.items() if now - v["at"] < KEEP_SECONDS}
        self._made = {k: v for k, v in self._made.items() if now - v[0] < KEEP_SECONDS}

    def add(self, key: str, part: int, of: int, data: bytes) -> Optional[bytes]:
        """The whole request once its last missing piece is here, None before that. Whoever gets it says ``finish`` in the end.
        ValueError: too big or not the same upload."""
        with self._lock:
            self._forget()
            if part >= of or self._open.get(key, {"of": of})["of"] != of:
                raise ValueError("Части снимка не сходятся, отправьте его заново")
            upload = self._open.setdefault(key, {"of": of, "parts": {}, "at": 0.0})
            upload["at"] = self.clock()
            upload["parts"][part] = data
            if sum(len(p) for p in upload["parts"].values()) > self.limit:
                del self._open[key]
                raise ValueError("Снимок слишком большой")
            while len(self._open) > OPEN_AT_ONCE:  # the longest silent one gives way
                del self._open[min(self._open, key=lambda k: self._open[k]["at"])]
            if len(upload["parts"]) < of:
                return None
            del self._open[key]
            self._saving[key] = threading.Event()
            return b"".join(upload["parts"][i] for i in range(of))

    def finish(self, key: str, answer: Any = None) -> None:
        """No answer: it was not saved, the same upload may come again from its first piece."""
        with self._lock:
            if answer is not None:
                self._made[key] = (self.clock(), answer)
            saving = self._saving.pop(key, None)
        if saving:
            saving.set()

    def made(self, key: str) -> Any:
        """The answer to a finished upload. It may take a while: call it from a thread."""
        with self._lock:
            saving = self._saving.get(key)
        if saving:
            saving.wait(SAVING_SECONDS)
        with self._lock:
            self._forget()
            return self._made.get(key, (0, None))[1]
