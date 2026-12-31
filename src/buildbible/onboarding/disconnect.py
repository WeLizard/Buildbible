"""Take a connected project off BuildBible's list — the opposite of ``adopt``.

Nothing is deleted. The product is not touched; the companion stays where it is with its journal,
answers, assets and the project's own description, so connecting the same folder again brings the
project back under the same id. Only BuildBible's own records change: the project leaves the index,
and the owner's registry of programs and model backends no longer names it.

A program recorded only for this project goes with it, unless the owner keeps it: then it becomes
a program shared by all projects (a tool that was connected as if it were a project stays a tool).
A kept program that was started from "the product folder of its project" gets that folder written
out in full: the folder is still there, only the project that named it is not.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..storage.db import DatabaseManager
from ..storage.project_store import ProjectStore
from ..storage.safe_io import reentrant_lock
from . import changes as ch
from . import jobs, kit_install, runs, services


def _project(store: ProjectStore, project_id: str) -> Dict[str, Any]:
    with store.db_manager.get_connection() as conn:
        row = conn.execute("SELECT name, root_path FROM projects_index WHERE project_id = ?",
                           (project_id,)).fetchone()
    if row is None:
        raise ValueError(f"Проект не найден: {project_id}")
    companion = Path(row["root_path"])
    name, product = row["name"], None
    try:  # an unreachable companion must not keep its project on the list for ever
        project = store.get_project(project_id)
        name = project.name
        product = next((s.uri_or_path for s in project.sources if s.source_id == "product"), None)
    except Exception:
        pass
    return {"id": project_id, "name": name, "companion": str(companion), "product": product}


def _programs(state_dir: Path, project_id: str, product: Optional[str]) -> List[Dict[str, Any]]:
    """The registry entries that name this project, and what removing it means for each."""
    raw = services._load(state_dir).get("services") or {}
    specs = services.registered(state_dir)
    rows = []
    for ident in sorted(raw):
        entry = raw[ident]
        projects = entry.get("projects") or [] if isinstance(entry, dict) else []
        if project_id not in projects:
            continue
        spec = specs.get(ident) or {}
        others = [p for p in projects if p != project_id]
        from_product = bool(spec) and services.uses_product(spec)
        rows.append({"id": ident, "title": spec.get("title") or ident, "kind": spec.get("kind"),
                     "others": others, "only_here": not others, "from_product": from_product,
                     # started from the product folder: kept only when that folder is known to write it out
                     "can_keep": not others and bool(spec) and (not from_product or bool(product))})
    return rows


def _blocked(state_dir: Path, project_id: str, companion: Path) -> List[str]:
    """Live work that would be orphaned. The owner stops it first; nothing is stopped here."""
    reasons = []
    if companion.is_dir():
        try:
            open_jobs = jobs.open_jobs(companion)
        except (OSError, ValueError):
            open_jobs = {}
        if open_jobs:
            reasons.append(f"идут задания мастерской ({len(open_jobs)}): дождитесь их или остановите")
        if runs._active_for(companion) is not None:
            reasons.append("агент сейчас работает по поручению: дождитесь его или остановите")
    try:
        rows = services.list_services(state_dir, project_id)
    except ValueError:
        rows = []
    live = [r["title"] for r in rows if r.get("per_project") and r.get("started_by_us")
            and r.get("state") in ("running", "starting")]
    if live:
        reasons.append("запущены программы проекта: " + ", ".join(live) + " — остановите их")
    return reasons


def plan(project_id: str, db_path: Optional[Path] = None, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """What disconnecting would do; changes nothing."""
    manager = DatabaseManager(db_path)
    state_dir = Path(state_dir) if state_dir is not None else manager.db_path.parent
    info = _project(ProjectStore(manager), project_id)
    return {**info, "programs": _programs(state_dir, project_id, info["product"]),
            "blocked": _blocked(state_dir, project_id, Path(info["companion"]))}


def disconnect_project(project_id: str, keep_programs: Iterable[str] = (), db_path: Optional[Path] = None,
                       state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Remove the project from the list. ``keep_programs``: ids of programs recorded only for this
    project that stay as programs shared by all projects; the other such programs are removed."""
    manager = DatabaseManager(db_path)
    state_dir = Path(state_dir) if state_dir is not None else manager.db_path.parent
    store = ProjectStore(manager)
    info = _project(store, project_id)
    companion = Path(info["companion"])
    blocked = _blocked(state_dir, project_id, companion)
    if blocked:
        raise ValueError("Проект сейчас занят — " + "; ".join(blocked))
    programs = {row["id"]: row for row in _programs(state_dir, project_id, info["product"])}
    keep = list(dict.fromkeys(keep_programs))
    for ident in keep:
        row = programs.get(ident)
        if row is None or not row["only_here"]:
            raise ValueError(f"Программа {ident!r} не записана только для этого проекта: оставлять нечего")
        if not row["can_keep"]:
            raise ValueError(f"Программа «{row['title']}» запускается из папки проекта, а где эта папка — неизвестно")

    data = services._load(state_dir)
    registry = data.get("services") or {}
    unbound, kept, removed = [], [], {}
    for ident, row in programs.items():
        entry = registry[ident]
        if row["others"]:
            entry["projects"] = row["others"]
            unbound.append(ident)
        elif ident in keep:
            entry.pop("projects", None)  # no projects named: shown for every project
            if row["from_product"]:
                folder = str(Path(info["product"]))
                start = entry.get("start") or {}
                if isinstance(start.get("argv"), list):
                    start["argv"] = [str(part).replace(services.PRODUCT, folder) for part in start["argv"]]
                if isinstance(start.get("cwd"), str):
                    start["cwd"] = start["cwd"].replace(services.PRODUCT, folder)
            kept.append(ident)
        else:
            removed[ident] = registry.pop(ident)
    grants = []
    for ident, backend in (data.get("backends") or {}).items():
        if isinstance(backend, dict) and isinstance(backend.get("projects"), dict) and project_id in backend["projects"]:
            del backend["projects"][project_id]  # a grant to upload a project's files does not outlive its listing
            grants.append(ident)
    if programs or grants:
        services._save(state_dir, data)

    kit_install.release(state_dir, project_id)  # a skill or a server shared with other projects is no longer held by it

    with reentrant_lock(manager.db_path), manager.get_connection() as conn:
        conn.execute("DELETE FROM projects_index WHERE project_id = ?", (project_id,))
        conn.commit()

    if (companion / "events").is_dir() or (companion / ".buildbible").is_dir():
        try:  # the story stays in the companion: what was taken away and how to put it back
            ch._record(companion, "owner", "project_disconnected", None,
                       "Проект убран из списка BuildBible. Папка проекта и эта папка не изменены; "
                       "подключите папку проекта снова — проект вернётся с тем же журналом.",
                       programs_removed=removed or None, programs_kept=kept or None,
                       programs_unbound=unbound or None, model_grants_removed=grants or None)
        except (OSError, ValueError):
            pass
    return {**info, "programs": {"unbound": unbound, "kept": kept, "removed": sorted(removed)},
            "model_grants_removed": grants}


def describe(result: Dict[str, Any]) -> str:
    """The result in the owner's words (the CLI prints it; the Studio builds its own message)."""
    lines = [f"Проект «{result['name']}» убран из списка BuildBible.",
             f"Папка проекта не тронута: {result.get('product') or '—'}",
             f"Журнал и остальное остались в папке: {result['companion']}",
             "Вернуть: подключите папку проекта снова."]
    programs = result.get("programs") or {}
    if programs.get("kept"):
        lines.append("Остались общими для всех проектов: " + ", ".join(programs["kept"]))
    if programs.get("removed"):
        lines.append("Убраны вместе с проектом (были записаны только для него): " + ", ".join(programs["removed"]))
    if programs.get("unbound"):
        lines.append("Больше не записаны для этого проекта: " + ", ".join(programs["unbound"]))
    return "\n".join(lines)
