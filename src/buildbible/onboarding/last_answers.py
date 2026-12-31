"""The last answer to a question that takes seconds: a page shows it at once and has it checked beside (V-189).

A list of models, characters or takes is found by walking the folders of the project, which costs a second or two and far more
on a busy computer. The answer is kept in the cache of the Studio, so the next opening begins with what was there last time.
Nothing is decided by it, and the cache may be deleted at any time.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional

MOST = 200   # answers of one area; the ones written longest ago make room

_written: Dict[Path, str] = {}   # what this Studio has put on the disk already: the same is not written again


def sign_of(told: Any) -> str:
    return hashlib.sha256(json.dumps(told, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def file_of(state: Path, area: str, name: str) -> Path:
    return Path(state) / "cache" / area / f"{hashlib.sha256(name.encode('utf-8')).hexdigest()[:32]}.json"


def keep(state: Optional[Path], area: str, name: str, told: Any, sign: str = "") -> None:
    """A full disk or a locked file costs only the speed of the next opening."""
    if state is None:
        return
    file, sign = file_of(state, area, name), sign or sign_of(told)
    if _written.get(file) == sign and file.is_file():
        return
    part = file.with_suffix(f".{os.getpid()}-{threading.get_ident()}.part")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        fresh = not file.exists()
        part.write_text(json.dumps(told, ensure_ascii=False), encoding="utf-8")
        part.replace(file)
        _written[file] = sign
        if fresh:
            _make_room(file.parent)
    except OSError:
        part.unlink(missing_ok=True)


def _make_room(folder: Path) -> None:
    files = sorted(folder.glob("*.json"), key=lambda f: f.stat().st_mtime)
    for old in files[:max(0, len(files) - MOST)]:
        old.unlink(missing_ok=True)
        _written.pop(old, None)


def kept(state: Optional[Path], area: str, name: str) -> Any:
    """What was kept under this name; None when there is nothing, or it cannot be read."""
    if state is None:
        return None
    file = file_of(state, area, name)
    try:
        return json.loads(file.read_bytes())
    except (OSError, ValueError):
        _written.pop(file, None)   # a damaged one is written again
        return None


def ask(state: Optional[Path], area: str, name: str, have: Optional[str], work: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """``have`` is what the page has on the screen already. "" — nothing yet: the last answer is given at once, when there is one:
    ``{sign, answer, kept: True}``. The sign of that answer — the question is worked out anew, and the same answer is not sent a
    second time: ``{sign, same: True}``. None — the page does not ask so: it gets the answer itself, and the next opening begins
    with it. An answer that says itself it is not finished (``later``) is not kept."""
    if have == "":
        told = kept(state, area, name)
        if isinstance(told, dict):
            return {"sign": sign_of(told), "answer": told, "kept": True}
    answer = work()
    sign = sign_of(answer)
    if not answer.get("later"):
        keep(state, area, name, answer, sign)
    if have is None:
        return answer
    return {"sign": sign, "same": True} if sign == have else {"sign": sign, "answer": answer}
