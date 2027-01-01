"""The first steps of a newcomer: where things will be kept, what this computer has, the first project, an agent, the phone.

Nothing here does the work of another part: the places are ``depot.py``, the programs and the agents come from their data,
a project is connected on its own page. This module says which steps are done, remembers what the owner skipped, makes the
folder of projects and tells whether the data folder can move. The move itself needs the Studio closed: ``desktop.py``.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..storage import db, studio_settings
from ..storage.safe_io import atomic_write_file_cas, is_inside
from . import agent_clients, agent_setup, changes, depot, programs

KEY = "first_steps"
STEPS = ("storage", "computer", "project", "agent", "phone")
FOLDER_NAME = "BuildBible Projects"


def _kept(state_dir: Path) -> Dict[str, Any]:
    return _kept_in(studio_settings.read(state_dir))


def _kept_in(settings: Dict[str, Any]) -> Dict[str, Any]:
    kept = settings.get(KEY)
    kept = kept if isinstance(kept, dict) else {}
    return {"passed": [s for s in kept.get("passed") or [] if s in STEPS], "closed": kept.get("closed") is True, "known": bool(kept)}


def _put(state_dir: Path, **values: Any) -> None:
    """Into ``settings.json`` of the data folder; None takes a value away."""
    def put(settings: Dict[str, Any]) -> None:
        for name, value in values.items():
            settings.pop(name, None) if value is None else settings.update({name: value})
    studio_settings.change(state_dir, put)


def free_space(path: Path) -> Optional[int]:
    """Of the drive where ``path`` is or will be."""
    for place in (Path(path), *Path(path).parents):
        if place.exists():
            try:
                return shutil.disk_usage(place).free
            except OSError:
                return None
    return None


def size_of(folder: Path, seconds: float = 1.5) -> Dict[str, Any]:
    """Bytes of the folder; ``whole`` is False when it is too large to count while a page waits."""
    total, until = 0, time.monotonic() + seconds
    for root, _dirs, files in os.walk(folder):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass  # a file that has just gone
        if time.monotonic() > until:
            return {"bytes": total, "whole": False}
    return {"bytes": total, "whole": True}


def suggested_folder() -> Path:
    """In the home folder, or on the drive with much more room: pictures and models are heavy."""
    home = Path.home()
    best, room = home, (free_space(home) or 0) * 2
    for root in depot.roots():
        drive = Path(root)
        if os.name != "nt" or drive == Path(home.anchor) or not _fixed(root):
            continue
        free = free_space(drive) or 0
        if free > room:
            best, room = drive, free
    return best / FOLDER_NAME


def _fixed(root: str) -> bool:
    """A stick or a network drive may be away tomorrow."""
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(root) == 3


def make_projects_folder(state_dir: Path, folder: str) -> Dict[str, Any]:
    """The folder becomes the first place of projects; it is created when only its last part is missing."""
    path = Path((folder or "").strip()).expanduser()
    made = path.is_absolute() and not path.exists()
    if made:
        if not path.parent.is_dir():
            raise ValueError(f"Нет папки, в которой её создать: {path.parent}")
        path.mkdir()
    try:
        path = depot._checked_folder(str(path))
        if not any(depot._same(p, str(path)) for p in depot.places(state_dir)):
            depot.add_place(state_dir, str(path))
        depot.set_place_kind(state_dir, str(path), "projects")
    except ValueError:
        if made:
            path.rmdir()
        raise
    return {"folder": str(path), "made": made}


def fixed_at_start() -> bool:
    """Whoever starts the Studio named its data folder: it changes there, not on a page."""
    return bool(os.environ.get("BUILDBIBLE_STATE_DIR") or os.environ.get("BUILDBIBLE_HOME"))


def why_not_move(here: Path, there: Path, projects: List[Dict[str, Any]] = ()) -> str:
    """Empty when the data folder may move from ``here`` to ``there``."""
    if fixed_at_start():
        return "Папка данных задана при запуске, там же она и меняется."
    if not there.is_absolute():
        return "Нужен полный путь к папке."
    if there.exists() and (not there.is_dir() or any(there.iterdir())):
        return "В этой папке уже что-то лежит. Выберите пустую или новую."
    if not there.exists() and not there.parent.is_dir():
        return f"Нет папки, в которой её создать: {there.parent}"
    if is_inside(there.resolve(), here.resolve()) or is_inside(here.resolve(), there.resolve()):
        return "Новая папка лежит внутри прежней или наоборот. Выберите другую."
    kept_here = [p["name"] for p in projects if p.get("root") and is_inside(Path(p["root"]).resolve(), here.resolve())]
    if kept_here:
        return f"В папке данных лежит проект «{kept_here[0]}»: после переноса его бы не нашли."
    free = free_space(there)
    if free is not None and free < size_of(here, 20)["bytes"] * 1.1:
        return "На том диске не хватит места."
    return ""


def move_data(here: Path, there: Path) -> None:
    """Copy the data and point every start of BuildBible to the copy. The Studio must be closed.

    The old folder stays whole: it is the way back, and only its owner may throw it away.
    """
    made, pointer = not there.exists(), here / db.POINTER
    try:
        shutil.copytree(here, there, dirs_exist_ok=True, ignore=lambda folder, names: [db.POINTER] if Path(folder) == here else [])
        for file in here.rglob("*"):
            if not file.is_file() or file == pointer:
                continue
            copy = there / file.relative_to(here)
            if not copy.is_file() or copy.stat().st_size != file.stat().st_size:
                raise OSError(f"не скопировалось: {file}")
        _put(there, moved_from=str(here), move_failed=None)
        db.user_data_dir().mkdir(parents=True, exist_ok=True)
        atomic_write_file_cas(db.user_data_dir() / db.POINTER, str(there))
    except OSError as exc:
        if made:
            shutil.rmtree(there, ignore_errors=True)
        _put(here, move_failed=f"Перенести не получилось: {exc}. Всё осталось на прежнем месте.")
        raise


def _agents(projects: List[Dict[str, Any]]) -> Dict[str, Any]:
    """AI helpers of this computer, and whether one of them already works with one of the projects."""
    known = agent_clients.load(connectors=agent_setup.CLIENTS)
    here = [e for e in known if agent_clients.find(e)]
    roots = {os.path.normcase(os.path.normpath(p["root"])) for p in projects if p.get("root")}
    listed = set()
    for client in agent_setup.CLIENTS if roots else ():
        lists = changes._read_json(agent_setup.projects_file(client), {}).get("agents")
        for rows in (lists if isinstance(lists, dict) else {}).values():
            listed |= {os.path.normcase(os.path.normpath(r)) for r in rows if isinstance(r, str)}
    return {"ready": [{"id": e["id"], "title": e["title"]} for e in here if e.get("connect")],  # one press connects these wholly
            "others": [e["title"] for e in here if not e.get("connect")],
            "known": [e["title"] for e in known if e.get("connect")], "connected": bool(roots & listed)}


def overview(state_dir: Path, projects: List[Dict[str, Any]], *, movable: bool) -> Dict[str, Any]:
    """``projects``: connected ones, ``{"id", "name", "root"}``. ``movable``: this Studio can close and open itself again."""
    state_dir = Path(state_dir)
    settings = studio_settings.read(state_dir)
    kept = _kept_in(settings)
    homes = [str(p) for p in depot._folders(state_dir) if p.is_dir()]
    known = programs.load()
    have = [{"id": i, "title": e.get("title") or i} for i, e in known.items() if e.get("kind") != "page" and programs.find(e)]
    agents = _agents(projects)
    done = {"storage": bool(homes), "project": bool(projects), "agent": agents["connected"]}
    steps = [{"id": s, "state": "done" if done.get(s) else "passed" if s in kept["passed"] else "open"} for s in STEPS]
    suggested = suggested_folder()
    why = ("Папка данных задана при запуске, там же она и меняется." if fixed_at_start()
           else "" if movable else "Перенести её может только установленная программа.")
    return {
        # whoever already worked here before this page existed is not a newcomer
        "show": wanted(state_dir, bool(projects)), "known": kept["known"],
        "steps": steps, "left": sum(s["state"] == "open" for s in steps),
        "projects_folder": {"path": homes[0] if homes else None, "more": max(0, len(homes) - 1),
                            "free": free_space(Path(homes[0])) if homes else None,
                            "suggested": str(suggested), "suggested_free": free_space(suggested)},
        "data_folder": {"path": str(state_dir), "size": size_of(state_dir), "free": free_space(state_dir), "movable": not why, "why": why,
                        "moved_from": settings.get("moved_from"), "failed": settings.get("move_failed")},
        "programs": have, "agents": agents,
        "projects": [{"id": p["id"], "name": p["name"]} for p in projects],
    }


def wanted(state_dir: Path, projects: bool) -> bool:
    """Whether the menu shows the first steps: asked at every opening of the Studio, so nothing is searched for."""
    kept = _kept(state_dir)
    return not kept["closed"] and (kept["known"] or not projects)


def mark(state_dir: Path, action: str, step: str = "") -> None:
    """``open``: the page was shown; ``pass`` / ``return``: a step is skipped or taken back; ``close``: no more of it."""
    if action in ("pass", "return") and step not in STEPS:
        raise ValueError(f"Нет такого шага: {step}")

    def put(settings: Dict[str, Any]) -> None:
        kept = _kept_in(settings)
        passed = {s for s in kept["passed"] if s != step} | ({step} if action == "pass" else set())
        closed = action == "close" or (kept["closed"] and action != "open")
        settings[KEY] = {"passed": [s for s in STEPS if s in passed], "closed": closed}
    studio_settings.change(state_dir, put)
