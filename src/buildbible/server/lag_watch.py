"""What held the Studio up. One thread answers every screen; when something keeps it, all of them stand still together and nobody can
say afterwards why. This watch asks it for a word four times a second and, when the word is late, writes down what every thread was
doing: ``logs/studio-slow.log`` of the state folder. ``busy`` tells a Studio that worked from one that was not given the processor."""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Optional

LATE, EVERY = 0.6, 0.25      # seconds
LOG_LIMIT = 400_000          # one earlier log is kept
DEEP = 14                    # the last calls of a thread
_IDLE = (("threading.py", "wait"), ("queue.py", "get"), ("thread.py", "_worker"), ("selectors.py", "select"), ("windows_events.py", "_poll"), ("socket.py", "accept"))


def threads_now(skip: Optional[int] = None) -> str:
    """The threads that do something, each with its last calls."""
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        calls = []
        while frame is not None:
            code = frame.f_code
            calls.append((Path(code.co_filename).name, code.co_name, frame.f_lineno))
            frame = frame.f_back
        if ident == skip or not calls or calls[0][:2] in _IDLE:
            continue
        out.append(f"  {names.get(ident, ident)}: " + " < ".join(f"{file}:{line} {name}" for file, name, line in calls[:DEEP]))
    return "\n".join(out)


class LagWatch:
    def __init__(self, log: Path, late: float = LATE, every: float = EVERY):
        self.log, self.late, self.every = Path(log), late, every
        self._stop = threading.Event()

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        threading.Thread(target=self._run, args=(loop,), name="lag-watch", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, loop: asyncio.AbstractEventLoop) -> None:
        while not self._stop.wait(self.every):
            heard, since, worked = threading.Event(), time.perf_counter(), time.process_time()
            try:
                loop.call_soon_threadsafe(heard.set)
            except RuntimeError:     # the Studio is closing
                return
            if heard.wait(self.late):
                continue
            seen = threads_now(threading.get_ident())
            heard.wait(120)
            took = time.perf_counter() - since
            self._write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} late {took:.1f} s, busy {100 * (time.process_time() - worked) / took:.0f} %\n{seen}\n")

    def _write(self, text: str) -> None:
        try:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            if self.log.is_file() and self.log.stat().st_size > LOG_LIMIT:
                self.log.replace(self.log.with_suffix(".old.log"))
            with self.log.open("a", encoding="utf-8") as out:
                out.write(text)
        except OSError:
            pass
