"""Copies of project files in work, and the files they were taken from.

A file is taken into work as a copy (``jobs.import_asset``), so a tool never spoils the original. The original goes on
living: a model is built again, a picture is repainted. Here BuildBible tells which copies have fallen behind, so nobody
works on an old model without knowing it. Taking the same file again brings the next version of the same copy.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..core.exceptions import InvalidPathOrIdentifierError
from ..storage.safe_io import safe_resolve_path
from .changes import source_path

_HASHES: Dict[str, Tuple[Tuple[int, int], str]] = {}  # file of a project -> its size and time, its hash
_HASHING = Lock()  # several screens ask at once: a big file is read for all of them once


def _hash(path: Path, stamp: Tuple[int, int]) -> str:
    from .jobs import sha_file
    with _HASHING:
        if _HASHES.get(str(path), (None, ""))[0] != stamp:
            _HASHES[str(path)] = (stamp, sha_file(path))
        return _HASHES[str(path)][1]


def _differs(companion: Path, asset: str, path: Path, entry: Dict[str, Any]) -> bool:
    """Whether the file is not what was copied. It is read only when it is of the same size and was touched since."""
    from .jobs import revision_meta
    now = path.stat()
    size, touched = entry.get("file") or (None, None)
    if size is None:  # taken before the log kept them: the stored copy tells the size and the hour
        meta = revision_meta(companion, asset, entry["sha"])
        size = meta.get("size")
        try:
            if max(now.st_mtime, now.st_ctime) < datetime.fromisoformat(str(meta.get("at"))).timestamp():
                touched = now.st_mtime_ns
        except ValueError:
            pass
    if now.st_size != size:
        return True
    return now.st_mtime_ns != touched and _hash(path, (now.st_size, now.st_mtime_ns)) != entry["sha"]


def behind(companion: Path, row: Dict[str, Any], roots: Optional[Dict[str, Path]] = None) -> Optional[Dict[str, str]]:
    """The file of the project (``source``, ``path``) this copy has fallen behind; None when there is nothing newer to take.
    ``roots`` keeps the folders of the sources from one row of a list to the next.

    A copy somebody has worked on, or one the owner has put back to an earlier version, is not a copy that waits for
    news: its version is a decision.
    """
    from .jobs import taken_from
    roots = {} if roots is None else roots
    entry, last = taken_from(companion, row)
    origin = entry["origin"] if entry and last else {}
    came = origin.get("import")
    if not isinstance(came, dict) or origin.get("binding") or came.get("source") == "companion":
        return None
    try:
        source, rel = came["source"], came["path"]
        if source not in roots:
            roots[source] = source_path(companion, source)
        path = safe_resolve_path(roots[source], rel)
        return {"source": source, "path": rel} if path.is_file() and _differs(companion, row["asset"], path, entry) else None
    except (OSError, ValueError, KeyError, InvalidPathOrIdentifierError):
        return None  # the source is not connected any more, or the file is being written right now


def with_news(companion: Path, rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The assets of a list; those that have fallen behind their file get ``behind``."""
    out, roots = [], {}
    for row in rows:
        newer = behind(Path(companion), row, roots)
        out.append({**row, "behind": newer} if newer else row)
    return out


def old_inputs(companion: Path, inputs: Dict[str, str]) -> List[str]:
    """Which inputs of a job are the current version of a copy that has fallen behind: a line about each for the agent."""
    from .jobs import asset_exists, asset_state
    said = []
    for name, ref in (inputs or {}).items():
        asset, _, sha = str(ref).partition("@")
        try:
            row = asset_state(companion, asset) if sha and asset_exists(companion, asset) else None
        except ValueError:
            continue
        newer = row and row["sha"] == sha and behind(companion, row)
        if newer:
            said.append(f"Вход {name}: «{asset}» — старая копия, в проекте файл новее. Возьми его под тем же именем: "
                        f"import_asset(asset=\"{asset}\", path=\"{newer['path']}\", source=\"{newer['source']}\"), и запусти задание на новой версии.")
    return said
