"""One lock per machine for a scarce resource (the GPU), shared by every BuildBible process.

A file in the user state dir (``BUILDBIBLE_STATE_DIR``, so on F: here) made with an exclusive
create; its content says who holds it (pid, job, time). A holder that died leaves a stale file:
the next waiter sees that the pid is gone and takes the lock over. Inside one process threads
are serialised first, so a file carrying our own pid that nobody in this process holds is stale
too (a crash of an earlier run whose pid was reused).

The lock is released by its holder when the work finishes or is cancelled; a crash is covered by
the stale check. The known limit: a pid reused by an unrelated program keeps a dead holder's
lock alive until that program ends.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Optional

from .proctree import pid_alive

_threads: Dict[str, threading.Lock] = {}
_threads_guard = threading.Lock()


def state_dir() -> Path:
    from ..storage.db import get_default_db_path
    return Path(get_default_db_path()).parent


class Busy(Exception):
    """The resource is held by someone alive (or the wait was cancelled)."""


class Cancelled(Exception):
    """The wait was abandoned because the job was cancelled."""


def _thread_lock(name: str) -> threading.Lock:
    with _threads_guard:
        return _threads.setdefault(name, threading.Lock())


def _read(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def holder(name: str, directory: Optional[Path] = None) -> Optional[dict]:
    """Who holds the lock now (None when it is free or stale)."""
    path = (directory or state_dir()) / "locks" / f"{name}.lock"
    info = _read(path)
    if info and isinstance(info.get("pid"), int) and pid_alive(info["pid"]):
        return info
    return None


def stale(name: str, directory: Optional[Path] = None) -> Optional[dict]:
    """What a dead holder left behind: the lock file's content when its pid no longer runs, else None.
    Harmless (the next waiter takes such a lock over), but worth telling the owner about."""
    path = (directory or state_dir()) / "locks" / f"{name}.lock"
    info = _read(path)
    if info and isinstance(info.get("pid"), int) and not pid_alive(info["pid"]):
        return info
    return None


def release_stale(name: str, directory: Optional[Path] = None) -> bool:
    """Remove a lock whose holder is dead. A live holder's lock is never touched (True = removed)."""
    path = (directory or state_dir()) / "locks" / f"{name}.lock"
    info = stale(name, directory)
    if info is None:
        return False
    aside = path.with_name(f"{name}.stale-{uuid.uuid4().hex}")
    try:
        os.replace(path, aside)
    except OSError:
        return False
    moved = _read(aside)
    if moved is not None and moved.get("token") != info.get("token"):
        try:  # a fresh lock slipped in between: put it back
            os.link(aside, path)
        except OSError:
            pass
    try:
        os.unlink(aside)
    except OSError:
        pass
    return moved is None or moved.get("token") == info.get("token")


def _remove(path: Path) -> None:
    """Windows does not delete a file somebody reads at this very moment, and others look who holds the lock all the
    time. A lock left behind would count as held for as long as this program lives, so it is tried again."""
    for pause in (0, 0.01, 0.03, 0.1, 0.3, 1.0):
        time.sleep(pause)
        try:
            os.unlink(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            continue


class MachineLock:
    def __init__(self, name: str, owner: str, directory: Optional[Path] = None, title: str = ""):
        self.name, self.owner, self.title = name, owner, title  # the title tells other processes what goes on
        self.path = (directory or state_dir()) / "locks" / f"{name}.lock"
        self.token = uuid.uuid4().hex
        self._thread = _thread_lock(name)
        self._file = False
        self._thread_held = False

    def acquire(self, cancelled: Callable[[], bool] = lambda: False, poll: float = 0.1,
                timeout: Optional[float] = None) -> "MachineLock":
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._thread_held:  # threads of this process wait in a line, politely
            if self._thread.acquire(timeout=poll):
                self._thread_held = True
            elif cancelled():
                raise Cancelled(self.name)
            elif deadline is not None and time.monotonic() > deadline:
                raise Busy(self.name)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            while True:
                if self._try_create():
                    self._file = True
                    return self
                self._break_if_stale()
                if cancelled():
                    raise Cancelled(self.name)
                if deadline is not None and time.monotonic() > deadline:
                    raise Busy(self.name)
                time.sleep(poll)
        except BaseException:
            self._release_thread()
            raise

    def _try_create(self) -> bool:
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"pid": os.getpid(), "owner": self.owner, "token": self.token,
                       **({"title": self.title} if self.title else {}),
                       "at": datetime.now(timezone.utc).isoformat()}, stream)
        return True

    def _break_if_stale(self) -> None:
        info = _read(self.path)
        if info is None:
            # unreadable: a holder may be writing it right now; only an old empty file is stale
            try:
                if time.time() - self.path.stat().st_mtime < 5:
                    return
            except OSError:
                return
        elif info.get("pid") != os.getpid() and isinstance(info.get("pid"), int) and pid_alive(info["pid"]):
            return
        # a dead pid, or our own pid while we (the only holder in this process) are still waiting
        aside = self.path.with_name(f"{self.name}.stale-{uuid.uuid4().hex}")
        try:
            os.replace(self.path, aside)
        except OSError:
            return
        moved = _read(aside)
        if info is not None and moved is not None and moved.get("token") != info.get("token"):
            try:  # a fresh lock slipped in between: put it back
                os.link(aside, self.path)
            except OSError:
                pass
        try:
            os.unlink(aside)
        except OSError:
            pass

    def _release_thread(self) -> None:
        if self._thread_held:
            self._thread_held = False
            self._thread.release()

    def release(self) -> None:
        if self._file:
            self._file = False
            info = _read(self.path)
            if info and info.get("token") == self.token:
                _remove(self.path)
        self._release_thread()

    def __enter__(self) -> "MachineLock":
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()
