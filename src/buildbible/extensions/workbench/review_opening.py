"""What «Просмотр и оценка» shows at once, before the folders are walked (V-189).

A walk of the folders and a look at every take cost a second or two, on a busy computer far more, and he waited for them before
the first card. What was found last time is kept in the cache of the Studio and told first, in one answer with his marks, which
are always read anew; the page then asks for the walk itself. Nothing here decides anything: a mark is checked against the file
when it is given, and the cache may be deleted at any time.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Container, Dict, Mapping, Optional

from ...onboarding import last_answers
from ...onboarding.workspace import is_temp_source
from . import review_files

AREA = "review_board"
sign_of = last_answers.sign_of


def keep(state: Optional[Path], pid: str, what: str, told: Any, sign: str = "") -> None:
    last_answers.keep(state, AREA, f"{pid}|{what}", told, sign)


def kept(state: Optional[Path], pid: str, what: str) -> Any:
    return last_answers.kept(state, AREA, f"{pid}|{what}")


def _place(folder: Path, root: str, settings: Mapping[str, Mapping[str, Any]]) -> list:
    """Of which folder a list was made and what of it he wanted to see: a list of anything else is not shown."""
    return [str(folder), *review_files.folders_of(root, settings)]


def keep_files(state: Optional[Path], pid: str, roots: Mapping[str, Path], settings: Mapping[str, Mapping[str, Any]]):
    """For ``review_files.listing``: every whole list goes to the cache."""
    return lambda root, whole, sign: keep(state, pid, f"files:{root}", {"of": _place(roots[root], root, settings), "sign": sign, **whole}, sign + sign_of(_place(roots[root], root, settings)))


def files(state: Optional[Path], pid: str, roots: Mapping[str, Path], settings: Mapping[str, Mapping[str, Any]], gone: Container[str]) -> Dict[str, Any]:
    """The lists of the sources as they were found last time, without what lies in his bin by now."""
    out: Dict[str, Any] = {}
    for root, folder in roots.items():
        told = kept(state, pid, f"files:{root}")
        if not isinstance(told, dict) or told.pop("of", None) != _place(folder, root, settings):
            continue
        less = False
        for folders in told["files"].values():
            for name, cells in list(folders.items()):
                left = [c for c in cells if f"{root}:{f'{name}/' if name else ''}{c['name']}" not in gone]
                if len(left) < len(cells):
                    folders[name], less = left, True
        out[root] = {**told, "sign": "" if less else told["sign"]}   # another list than the one that was signed is asked for anew
    return out


def sources(data: Mapping[str, Any]) -> list:
    """The sources of a project for the choice of folders, from its manifest."""
    out = []
    for src in data.get("sources") or []:
        path = Path(src.get("uri_or_path") or "")
        out.append({"id": src["source_id"], "name": src.get("name") or src["source_id"], "available": path.is_absolute() and path.is_dir(),
                    "temp": is_temp_source(src["source_id"], str(src.get("authority") or ""))})
    return out


def opening(state: Optional[Path], pid: str) -> Dict[str, Any]:
    from . import review_board, review_bin, review_guide
    found = review_guide._registered(state, pid)
    if not found:
        raise ValueError("Проект не подключён")
    marks = review_board._run_action("list_verdicts", {"project_id": pid, "attention": "kept", "seen": ""}, state)
    roots = review_guide.roots(state, pid, private=True)
    return {"project_id": pid, "name": str(found[1].get("name") or pid), "sources": sources(found[1]), "marks": marks,
            "files": files(state, pid, roots, marks["board_settings"]["roots"], review_bin.gone(state, pid))}
