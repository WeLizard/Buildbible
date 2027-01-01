"""A file written anew with the same contents is the version the owner has seen: a clone of the repository, another branch and back,
a folder brought through a cloud give every file a new time, and by the time alone all his marks would be of earlier versions.

Only a mark that knows the contents it was given to can say so (``sha256``). What is found out is kept with the mark as ``same_at``,
the time of the file that is the same: ``review_guide._said_after`` and the page (``rules.mjs``) take it as an answer.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import review_guide
from .review_video_index import _safe_file, _sha

EVERY, AT_ONCE = 10.0, 3.0   # seconds: how often the files of a project are looked at; how long one answer of the board may take for it
_looked: Dict[Tuple[str, str], float] = {}


def contents(state: Optional[Path], project_id: str, key: str) -> str:
    """The sha256 of a file the board may name; nothing for one that cannot be read whole."""
    if state is None or ":" not in key:
        return ""
    try:
        file = _safe_file(review_guide.roots(state, project_id, private=True), key)
        return _sha(file) or "" if file else ""
    except (OSError, ValueError, RuntimeError):
        return ""


def recognize(state: Path, project_id: str, marks: Dict[str, Dict[str, Any]]) -> Dict[str, float]:
    """Marks whose file has another time and the same contents → that time. What does not fit into ``AT_ONCE`` waits for the next look."""
    from .review_movements import _time
    told, now = (str(state), project_id), time.monotonic()
    if now - _looked.get(told, -EVERY) < EVERY or not any(said.get("sha256") for said in marks.values()):
        return {}
    roots, found = review_guide.roots(state, project_id, private=True), {}
    for key, said in marks.items():
        if not said.get("sha256") or not (modified := _time(roots, key)) or not review_guide.outdated(said, modified):
            continue
        if time.monotonic() - now > AT_ONCE:
            return found
        if (file := _safe_file(roots, key)) and _sha(file) == said["sha256"]:
            found[key] = modified
    _looked[told] = now
    return found
