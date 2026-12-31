"""Pictures and drawings of a house beside its plan (V-22): the floors drawn or rendered, sections and details the project keeps with its measured plan.

Nobody lists them. What lies in the folder of the plan belongs to it, and so does a folder where the pictures are named after the
floors («B_reference.png», «G_reference.png»): it is met while the project is looked through for plans, see ``plan.look_for``.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Sequence

from ..workbench.folders import inside, project_path, skipped

PICTURES, DRAWINGS, PAPERS = (".png", ".jpg", ".jpeg", ".webp"), (".svg",), (".pdf",)
DATA = {"data", "json", "source", "sources", "export", "meta"}   # a folder of numbers inside the folder of the plan
SHARED = {"docs", "doc", "documents", "documentation", "design", "designs", "assets", "art", "plans", "levels", "maps", "world"}   # not of one house: what lies in such a folder is of the whole project
DEEP, MOST, HEAD = 2, 150, 2048
KINDS = {"section": "Разрез", "profile": "Профиль", "detail": "Узел", "elevation": "Фасад", "facade": "Фасад", "atlas": "Атлас", "render": "Рендер", "reference": "Рендер", "scheme": "Схема", "sketch": "Набросок"}
FLOORS = {"site": "участ", "yard": "участ", "basement": "подвал", "cellar": "подвал", "ground": "перв", "first": "перв", "upper": "втор", "second": "втор", "third": "трет", "attic": "чердак", "roof": "крыш", "roofs": "крыш"}
MARKED = {"section", "profile", "detail", "elevation", "facade"}   # a letter after these is their own mark: «SECTION_A-A» is no floor A
CHANNELS = {"R", "G", "B", "A"}     # «wall_R.png», «wall_G.png» are the channels of one texture, not a roof and a ground floor
_FLOOR = {"floor", "level", "storey", "story", "этаж", "этажа"}
_PLAIN = {"visual", "drawing", "plan", "floor", "synced", "image", "picture"}


def _parts(name: str) -> List[str]:
    return [p for p in re.split(r"[^0-9A-Za-zА-Яа-яЁё]+", PurePosixPath(name).stem) if p]


def _level(name: str, levels: Iterable[Any], far: bool = False) -> str:
    """The floor a file is called after, "" - none. A number is a floor beside the word «floor», and in the folder of the house also at the start
    of the name: «floor_2», «1_render». ``far`` - the file lies elsewhere in the project, where «1_render» may be of anything."""
    parts, ids = _parts(name), {str(v) for v in levels}
    marked = next((n for n, p in enumerate(parts) if p.lower() in MARKED), len(parts))
    for n in range(len(parts) - 1, -1, -1):
        p = parts[n]
        if p not in ids or n > marked:
            continue
        if not p.isdigit() or any(parts[k].lower() in _FLOOR for k in (n - 1, n + 1) if 0 <= k < len(parts)) or n == 0 and len(parts) > 1 and not far:
            return p
    return ""


def after_floors(folders: Dict[str, List[str]], levels: Sequence[Any]) -> List[str]:
    """The folders of the project where the pictures are named after most of the floors of a house: of three at least, of two when the floors have real names."""
    want = {str(v) for v in levels}
    least = 3 if any(len(v) < 3 and not v.isdigit() for v in want) else 2
    return sorted(f for f, names in folders.items() if len(met := {_level(n, want, True) for n in names} - {""}) >= least and len(met) >= 0.6 * len(want)
                  and (met == want or not met <= CHANNELS))


def of(product: Path, source: Dict[str, Any], plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What there is to look at beside the plan: ``{path, kind, what, level, title}`` - floors first, from below. ``MOST`` of every floor, of what
    is common and of the papers: a hundred pictures of one floor do not push the sections out."""
    levels = [v["id"] for v in plan["levels"]]
    home, deep = PurePosixPath(source["layout"]).parent, DEEP
    if home.name.lower() in DATA and home.parent.name.lower() not in SHARED | {""}:
        home = home.parent
    if home.name.lower() in SHARED | {""}:      # the folder is not of this house alone: only what lies right beside the plan is of it
        deep = 0
    paths = _under(product, home, deep)
    for folder in source.get("pictures") or []:
        paths += [p for p in _under(product, PurePosixPath(folder), 0) if _level(p.name, levels, True)]
    rank, taken, rows = {v: n for n, v in enumerate(levels)}, {}, []
    for r in sorted((_row(product, p, plan) for p in dict.fromkeys(paths)), key=lambda r: (rank.get(r.get("level"), len(rank)), ("picture", "drawing", "paper").index(r["kind"]), r["path"])):
        group = "paper" if r["kind"] == "paper" else r.get("level", "")
        taken[group] = taken.get(group, 0) + 1
        if taken[group] <= MOST:
            rows.append(r)
    return rows


def _under(product: Path, folder: PurePosixPath, deep: int) -> List[PurePosixPath]:
    try:
        top = inside(product, folder if str(folder) == "." else project_path(folder.as_posix()))
    except (ValueError, OSError):
        return []
    out: List[PurePosixPath] = []
    for at, folders, files in os.walk(top):
        rel = PurePosixPath(Path(at).relative_to(top).as_posix())
        folders[:] = sorted(f for f in folders if not skipped(f) and not _leads_out(os.path.join(at, f))) if len(rel.parts) < deep else []
        out += [folder / rel / f for f in sorted(files) if PurePosixPath(f).suffix.lower() in PICTURES + DRAWINGS + PAPERS]
        if len(out) > 20 * MOST:
            break
    return out


def _leads_out(folder: str) -> bool:
    """A link or a junction: what lies behind it is not of this folder."""
    try:
        info = os.lstat(folder)
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _row(product: Path, path: PurePosixPath, plan: Dict[str, Any]) -> Dict[str, Any]:
    parts, suffix = _parts(path.name), path.suffix.lower()
    kind = "picture" if suffix in PICTURES else "drawing" if suffix in DRAWINGS else "paper"
    names, stairs = {v["id"]: v.get("name") or v["id"] for v in plan["levels"]}, {s["id"]: s.get("name") or s["id"] for s in plan["stairs"]}
    what = next((KINDS[p.lower()] for p in parts if p.lower() in KINDS), "Чертёж" if kind == "drawing" else "Картинка" if kind == "picture" else "")
    stair = next((stairs[p] for p in parts if p in stairs), "")
    level = "" if stair else _level(path.name, names) or (_told(product / path) if kind == "drawing" else "")
    if level not in names:
        word = next((FLOORS[p.lower()] for p in parts if p.lower() in FLOORS), "") if not stair else ""
        level = next((k for k, name in names.items() if word and word in name.lower()), "")
    rest = " ".join(p for p in parts if not (p.isdigit() and what) and p.lower() not in KINDS and p.lower() not in _PLAIN)
    return {"path": path.as_posix(), "kind": kind, "what": what, "title": " · ".join(filter(None, [what, names[level] if level else stair])) if level or stair else f"{what} {rest}".strip(), **({"level": level} if level else {})}


def _told(path: Path) -> str:
    """The floor a drawing itself tells of: ``data-level`` at its start."""
    try:
        with open(path, "rb") as f:
            head = f.read(HEAD).decode("utf-8", "replace")
    except OSError:
        return ""
    found = re.search(r'\bdata-level="([^"]{1,64})"', head)
    return found.group(1) if found else ""


__all__ = ["after_floors", "of"]
