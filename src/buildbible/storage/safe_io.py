"""Safe IO operations: Atomic writes with CAS, path boundary validation, and safe IDs."""
from __future__ import annotations

import json
import os
import re
import hashlib
import stat
import threading
import time
from contextlib import contextmanager
from uuid import uuid4
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Union

from buildbible.core.exceptions import (
    OptimisticLockError,
    InvalidPathOrIdentifierError,
)

# Safe identifier pattern: alphanumeric, hyphen, underscore, dot, and optional colon for namespace
SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-\.:]*$")


def validate_safe_id(identifier: str, allow_colon: bool = True) -> str:
    """Validates that an identifier does not contain path traversal or illegal characters.
    Rejects slashes, backslashes, relative dots (..), and control characters.
    """
    if not identifier or not isinstance(identifier, str):
        raise InvalidPathOrIdentifierError("Identifier cannot be empty")

    if not allow_colon and ":" in identifier:
        raise InvalidPathOrIdentifierError(f"Identifier '{identifier}' must not contain colons")

    if "/" in identifier or "\\" in identifier or ".." in identifier or "\0" in identifier:
        raise InvalidPathOrIdentifierError(f"Identifier '{identifier}' contains path traversal or separator characters")

    if not SAFE_ID_PATTERN.match(identifier):
        raise InvalidPathOrIdentifierError(
            f"Identifier '{identifier}' contains forbidden characters. Must match alphanumeric, _, -, ., or :"
        )

    return identifier


_EXTENDED_PREFIX = "\\\\?\\"


def plain_path(path: Union[Path, str]) -> Path:
    """Drop the Windows extended-length prefix that ``resolve()`` sometimes adds.

    While another thread is creating a file, ``resolve()`` can return the same location
    as ``//?/F:/...``. The UNC form of the prefix is left untouched, so a network path
    never compares equal to a local root.
    """
    text = str(path)
    if text.startswith(_EXTENDED_PREFIX) and not text[len(_EXTENDED_PREFIX):].upper().startswith("UNC\\"):
        return Path(text[len(_EXTENDED_PREFIX):])
    return Path(path)


def is_inside(path: Union[Path, str], root: Union[Path, str]) -> bool:
    """True if resolved ``path`` lies inside resolved ``root`` (or equals it).

    Both arguments must already be resolved by the caller; this only compares them,
    ignoring the extended-length prefix.
    """
    return plain_path(path).is_relative_to(plain_path(root))


def safe_resolve_path(root_dir: Union[Path, str], relative_path: str) -> Path:
    """Safely resolves relative_path against root_dir and guarantees that
    the resolved path does NOT escape root_dir.
    """
    root = Path(root_dir).resolve()
    # Normalize path separators
    clean_rel = relative_path.replace("\\", "/").strip()
    if clean_rel.startswith("/"):
        clean_rel = clean_rel.lstrip("/")

    target = (root / clean_rel).resolve()
    is_safe = is_inside(target, root)

    if not is_safe:
        raise InvalidPathOrIdentifierError(
            f"Path '{relative_path}' resolves outside the allowed root directory '{root}'"
        )

    return target


def calc_file_sha256(file_path: Path) -> Optional[str]:
    """Calculates SHA-256 hash of a file on disk. Returns None if file does not exist."""
    if not file_path.exists() or not file_path.is_file():
        return None

    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


@contextmanager
def _exclusive_file_lock(target: Path, timeout_seconds: float = 30.0) -> Iterator[None]:
    """Cooperative, cross-process lock for one canonical file on Windows and POSIX.

    Lock files live outside the project in the user's home directory. Do not
    remove them after use: unlinking a live lock can let another process lock
    a different inode. All BuildBible writers must use this protocol.
    """
    lock_dir = Path.home() / ".buildbible" / "locks"
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    # One file — one lock: while it is being created ``resolve()`` may give its extended-length form (plain_path), and
    # two writers would each hold a lock of their own.
    canonical = os.path.normcase(str(plain_path(target.resolve()))).replace("\\\\?\\unc\\", "\\\\")
    lock_name = hashlib.sha256(os.fsencode(canonical)).hexdigest() + ".lock"
    fd = os.open(lock_dir / lock_name, os.O_RDWR | os.O_CREAT, 0o600)
    locked = False

    try:
        if os.name == "nt":
            import msvcrt

            # msvcrt.locking locks bytes from the current file position. The byte is a
            # courtesy only (Windows locks past the end of a file too): when another process
            # already holds the lock on byte 0 of a fresh file, the write is refused, and
            # that is fine — acquire() below waits for the lock as usual.
            if os.fstat(fd).st_size == 0:
                try:
                    os.write(fd, b"\0")
                except PermissionError:
                    pass

            def acquire() -> None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

            def release() -> None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def acquire() -> None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release() -> None:
                fcntl.flock(fd, fcntl.LOCK_UN)

        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                acquire()
                locked = True
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out acquiring BuildBible file lock: {target}") from exc
                time.sleep(min(0.05, max(0.001, deadline - time.monotonic())))

        yield
    finally:
        try:
            if locked:
                release()
        finally:
            os.close(fd)


exclusive_lock = _exclusive_file_lock   # for work on several files that must not run twice at a time


def _fsync_parent_directory(parent: Path) -> None:
    """Best-effort POSIX directory flush after rename (unsupported on Windows)."""
    if os.name != "posix":
        return
    try:
        fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        try:
            os.fsync(fd)
        except OSError:
            # Some filesystems, e.g. network mounts, do not support fsync(dir).
            pass
    finally:
        os.close(fd)


_nested_locks = threading.local()


@contextmanager
def reentrant_lock(target: Path, timeout_seconds: float = 30.0) -> Iterator[None]:
    """For synchronous nested writers only. Other threads and processes still wait."""
    target = Path(target).resolve()
    held = getattr(_nested_locks, "held", set())
    if target in held:
        yield
        return
    with exclusive_lock(target, timeout_seconds):
        _nested_locks.held = held | {target}
        try:
            yield
        finally:
            _nested_locks.held = held


def _replace(source: Path, target: Path, timeout_seconds: float = 5.0) -> None:
    """os.replace that survives readers on Windows.

    Windows refuses to replace a file another thread or process has open for reading
    (readers do not take the writer lock, they open the file briefly). Retry for a
    short while; on POSIX the first attempt always succeeds.
    """
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def read_settled(file_path: Path, timeout_seconds: float = 2.0) -> Optional[bytes]:
    """The bytes of a file other processes replace whole; None when there is no file.

    Windows refuses a reader for the moment of the replacement: that is not a missing and not a damaged file.
    """
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            return Path(file_path).read_bytes()
        except FileNotFoundError:
            return None
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def read_after_writers(file_path: Path) -> Optional[bytes]:
    """The bytes of a file once every writer that has begun is done; None when there is no file."""
    target = plain_path(Path(file_path).resolve())
    with _exclusive_file_lock(target):
        return read_settled(target)


def update_json_file(
    file_path: Path, read: Callable[[Optional[bytes]], Any], change: Callable[[Any], Any], indent: Optional[int] = 2,
) -> Any:
    """Read, change and replace one JSON document as one step for every BuildBible process (the Studio, an agent's
    server, a job). Returns what ``change`` returned.

    ``read`` makes the document out of the bytes (None: no file yet) and refuses a damaged one: taken for an empty
    one, it would be written over. ``change`` edits the document in place; what it raises leaves the file as it was.
    """
    result: Any = None

    def update(raw: Optional[bytes]) -> bytes:
        nonlocal result
        document = read(raw)
        result = change(document)
        return (json.dumps(document, ensure_ascii=False, indent=indent) + "\n").encode("utf-8")

    atomic_update_file_cas(file_path, update)
    return result


def remove_file_checked(file_path: Path, check: Callable[[bytes], None], timeout_seconds: float = 5.0) -> None:
    """Remove a file its writers keep under ``atomic_update_file_cas``, by the same lock. ``check`` sees what it holds
    now and refuses by raising; a file that is not there is no error."""
    target = plain_path(Path(file_path).resolve())
    with _exclusive_file_lock(target):
        held = read_settled(target)
        if held is None:
            return
        check(held)
        remove_file(target, timeout_seconds)


def remove_file(target: Path, timeout_seconds: float = 5.0) -> None:
    """For who holds its lock already. On Windows a file that somebody is reading goes a moment later."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            target.unlink(missing_ok=True)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def atomic_update_file_cas(
    file_path: Path,
    update: Callable[[Optional[bytes]], bytes],
    expected_sha256: Optional[str] = None,
) -> str:
    """Read, validate, transform and replace a single file under the same lock.

    None means an unconditional update; "" requires a missing file; a SHA-256
    requires that exact current content. update receives None for a missing
    file and MUST have no external side effects. The lock coordinates
    BuildBible writers, not arbitrary applications running as the same user.
    """
    target = plain_path(Path(file_path).resolve())
    target.parent.mkdir(parents=True, exist_ok=True)

    with _exclusive_file_lock(target):
        if target.exists() and not target.is_file():
            raise IsADirectoryError(target)

        previous = read_settled(target)
        actual_sha = hashlib.sha256(previous).hexdigest() if previous is not None else None
        if expected_sha256 is not None and expected_sha256 != (actual_sha or ""):
            raise OptimisticLockError(
                f"Concurrent modification detected on '{target.name}': "
                f"expected {expected_sha256[:8] or '<absent>'}, "
                f"found {(actual_sha or '<absent>')[:8]}.",
                current_sha256=actual_sha,
                expected_sha256=expected_sha256,
            )

        data = update(previous)
        if not isinstance(data, bytes):
            raise TypeError("atomic_update_file_cas callback must return bytes")

        if previous is not None and data == previous:
            return actual_sha

        new_sha = hashlib.sha256(data).hexdigest()
        temp_path = target.with_name(f".{target.name}.tmp_{uuid4().hex}")
        try:
            with open(temp_path, "xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())

            # Preserve executable bits and document permissions on POSIX.
            if previous is not None and os.name == "posix":
                os.chmod(temp_path, stat.S_IMODE(target.stat().st_mode))

            _replace(temp_path, target)
            _fsync_parent_directory(target.parent)
        finally:
            if temp_path.exists():
                temp_path.unlink()

        return new_sha


def atomic_write_file_cas(
    file_path: Path,
    content: Union[str, bytes],
    expected_sha256: Optional[str] = None,
    encoding: str = "utf-8",
) -> str:
    """Atomically publish bytes after an interprocess-locked SHA-256 check."""
    payload = content.encode(encoding) if isinstance(content, str) else content
    return atomic_update_file_cas(
        file_path, lambda _previous: payload, expected_sha256=expected_sha256
    )
