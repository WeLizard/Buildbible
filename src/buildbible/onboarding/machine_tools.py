"""The machine's tools in one living registry: everything BuildBible knows to exist on this computer.

The owner asked (05.12.2026) for one list of «all the tools we have on the PC» instead of a snapshot
that nobody rebuilds. The facts already live in several places; this module only brings them
together, it keeps no knowledge of its own and names no product (rule 1 — everything is data):

* ``catalog/programs.json`` through ``services.catalog_overview`` — programs, services and pages
  BuildBible can find; the owner's registration (``workbench/backends.json``) wins over the find
  rules, so a program installed where its user chose is found by the path the owner stated;
* ``services.list_services`` — the owner's own services and programs with their live state;
* ``services.runtimes`` — runtimes of models and workers;
* ``workbench/discovery-catalog.json`` — operations found by scanning local tool distributions;
* ``jobs.describe_tools`` — the tools of BuildBible itself, the ones its menu shows;
* ``catalog/agent_clients.json``, ``environment.DEV_TOOLS`` (what ``buildbible init`` reads) and the
  commands ``catalog/needs.json`` names — agent programs and command-line tools on PATH;
* the user-level skill folders of agent clients (the same folders ``toolbelt`` reads), the servers they
  have connected for every project and the skills and servers of their switched-on plugins;
* ``catalog/stubs.json`` — what BuildBible does not have yet, with a mock-up;
* ``catalog/starter.json`` with the owner's decisions (``registry.json``) — ready-made candidates;
* ``catalog/detectors.json`` through each project's components — which projects a tool fits;
* scripts in the tool folders of connected projects — a separate list (there are thousands).

Every record has a **kind** and a **status**. A status is a fact, not a guess: a program with no
find rules in the catalog and no stated path is «в каталоге нет поиска», never «не найдена».

Read-only towards everything it looks at: nothing is installed, started or changed; services are
only asked at their loopback health address. The registry is written to the owner's state folder
(``<state>/machine/tools.json`` and ``tool-scripts.json``) — it holds paths of his disk and never
goes into a repository.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from . import agent_clients, catalog, environment, programs, services, skill_base, stubs, toolbelt
from .changes import _read_json, _write_json

SCHEMA = "buildbible.machine-tools/1"
SCRIPTS_SCHEMA = "buildbible.machine-tool-scripts/1"

KINDS = {
    "program": "программа",
    "page": "страница BuildBible",
    "tool": "раздел BuildBible",
    "service": "сервис Студии",
    "runtime": "рантайм модели",
    "operation": "операция инструмента",
    "agent_client": "клиент агента",
    "command": "командная строка",
    "skill": "навык",
    "mcp": "сервер для агента",
    "stub": "заглушка",
    "candidate": "кандидат",
    "script": "скрипт проекта",
}
STATUSES = {
    "responds": "отвечает",
    "configured": "настроен",
    "on_pc": "на ПК",
    "not_running": "не запущен",
    "blocked": "есть, но сейчас не запустится",
    "missing": "путь из настройки не существует",
    "not_installed": "не установлено",
    "not_found": "не найдена по типовым путям",
    "no_search": "в каталоге нет поиска",
    "mockup": "не сделано, есть макет",
    "in_project": "в проекте",
}
# What counts as «is on this computer» for a summary line.
PRESENT = ("responds", "configured", "on_pc", "not_running")

_SECRET_FIELD = re.compile(r"secret|token|password|credential|api.?key|private", re.IGNORECASE)
_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "venv", ".venv", "env", "__pycache__", "site-packages",
              "dist", "build", "Library", "Temp", "Logs", "obj", ".buildbible", ".buildbible_state",
              ".cache", ".studio-cache", "vendor", "external", "Assets", "Packages", "Saved", "Intermediate",
              "Binaries", "DerivedDataCache"}
SCRIPT_DIRS = {"tools", "scripts", "script", "bin", "utils", "utilities", "automation"}
SCRIPT_SUFFIXES = {".py", ".ps1", ".bat", ".cmd", ".sh", ".js", ".mjs", ".ts"}
MAX_SCRIPTS_PER_PROJECT = 400
MAX_SCRIPT_DEPTH = 4
MAX_DIRS_PER_PROJECT = 3000  # folders looked into per project, scripts found or not
DESCRIPTION = 200
# Licence and encoding headers say nothing about what a script does.
_BOILERPLATE = re.compile(r"SPDX-License-Identifier|copyright|\(c\)\s*\d{4}|-\*-\s*coding|^#\s*!/|eslint-disable",
                          re.IGNORECASE)


def registry_path(state_dir: Path) -> Path:
    return Path(state_dir) / "machine" / "tools.json"


def scripts_path(state_dir: Path) -> Path:
    return Path(state_dir) / "machine" / "tool-scripts.json"


def _clip(value: Any, limit: int = DESCRIPTION) -> str:
    return toolbelt.shortened(value or "", limit)


def _row(ident: str, title: str, kind: str, status: str, *, where: str = "", detail: str = "",
         projects: Iterable[str] = (), source: str = "", **extra: Any) -> Dict[str, Any]:
    assert kind in KINDS and status in STATUSES, (kind, status)
    row = {"id": f"{kind}:{ident}", "title": _clip(title, 120) or ident, "kind": kind, "status": status,
           "where": str(where or ""), "detail": _clip(detail), "projects": sorted(set(projects)),
           "source": source}
    row.update({k: v for k, v in extra.items() if v not in (None, "", [], {})})
    return row


# ---- projects ---------------------------------------------------------------------------------------

def _product(companion: Path) -> Optional[Path]:
    project = _read_json(Path(companion) / ".buildbible" / "project.json", {})
    for source in project.get("sources", []) if isinstance(project, dict) else []:
        if isinstance(source, dict) and source.get("source_id") == "product" and source.get("uri_or_path"):
            path = Path(source["uri_or_path"])
            return path if path.is_dir() else None
    return None


def _components(companion: Path) -> List[str]:
    """Component ids already found for the project (the observe report or its cache); never walks
    the product here: a rebuild of the registry must stay cheap."""
    companion = Path(companion)
    for name in ("observe.json", "components.json"):
        data = _read_json(companion / "onboarding" / name, {})
        found = data.get("components") if isinstance(data, dict) else None
        if isinstance(found, list):
            return [c["id"] for c in found if isinstance(c, dict) and isinstance(c.get("id"), str)]
    return []


def _detector_needs() -> Dict[str, List[str]]:
    try:
        data = json.loads((programs.BUILTIN.parent / "detectors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found = data.get("detectors") if isinstance(data, dict) else None
    return {d["id"]: list(d.get("needs") or []) for d in found or []
            if isinstance(d, dict) and isinstance(d.get("id"), str)}


def _project_needs(projects: Sequence[Dict[str, Any]]) -> Dict[str, set]:
    by_detector = _detector_needs()
    needs: Dict[str, set] = {}
    for p in projects:
        for component in _components(Path(p["companion"])):
            for need in by_detector.get(component, []):
                needs.setdefault(need, set()).add(p["id"])
    return needs


def _fits(tool_needs: Optional[Iterable[str]], project_needs: Dict[str, set]) -> List[str]:
    found: set = set()
    for need in tool_needs or []:
        found |= project_needs.get(need, set())
    return sorted(found)


def connected_projects(db_path: Path) -> List[Dict[str, Any]]:
    """Connected projects of the local profile as ``{"id", "name", "companion"}`` — what the Studio
    passes in; for the CLI and the profile MCP, which have no Studio at hand."""
    from ..storage.db import DatabaseManager
    from ..storage.project_store import ProjectStore
    store = ProjectStore(DatabaseManager(Path(db_path)))
    return [{"id": p.id, "name": p.name, "companion": p.root_path} for p in store.list_projects()
            if getattr(p, "metadata", {}).get("layout") == "companion"]


JOB_WORDS = {"running": "идёт", "queued": "ждёт очереди"}


def running_jobs(db_path: Path) -> List[str]:
    """What the Studio is doing now, a line for each job whose worker is alive: stopping it would stop them."""
    from . import jobs
    found = []
    for project in connected_projects(db_path):
        companion = Path(project["companion"])
        if not companion.is_dir():
            continue
        try:
            open_jobs = jobs.open_jobs(companion)
        except (OSError, ValueError):
            continue
        found += [f"{project['name']}: задание {job} ({JOB_WORDS.get(status, status)})" for job, status in open_jobs.items() if jobs.worker_alive(companion, job)]
    return found


# ---- sources ----------------------------------------------------------------------------------------

def _catalog_programs(state_dir: Path, live: Dict[str, Dict[str, Any]], project_ids: List[str],
                      project_needs: Dict[str, set]) -> List[Dict[str, Any]]:
    rows = []
    entries = programs.load()
    for item in services.catalog_overview(state_dir):
        cid = item["id"]
        entry = entries.get(cid, {})
        mine = [live[i] for i in item.get("registered", []) if i in live]
        used: set = set()
        for s in mine:
            used |= set(s.get("projects") or project_ids)  # no list — shown for every project
        kind = "page" if item["kind"] == "page" else "program"
        found = item.get("found")
        open_url = None
        if item["kind"] == "page":
            status = "configured" if mine else ("on_pc" if found else "not_found")
            open_url = mine[0].get("open_url") if mine else None
        elif mine:
            states = {s.get("state") for s in mine}
            if any(s.get("missing") for s in mine) and "running" not in states:
                status = "missing"
            elif item["kind"] == "service":
                status = "responds" if "running" in states else "not_running"
                open_url = next((s.get("open_url") for s in mine if s.get("state") == "running"), None)
            else:
                status = "configured"
        elif found:
            status = "on_pc"
        elif item["kind"] == "service" and entry.get("health_url") and services.probe(entry["health_url"]):
            status, open_url = "responds", entry.get("open_url")
        else:
            status = "not_found" if item.get("searchable") else "no_search"
        rows.append(_row(cid, item["title"], kind, status, where=found or "",
                         detail=item.get("gives") or "", projects=used,
                         source="catalog/programs.json", catalog_id=cid,
                         service_ids=[s["id"] for s in mine], open_url=open_url,
                         can_start=any(s.get("can_start") and not s.get("per_project") for s in mine) or None,
                         fits=_fits(entry.get("needs"), project_needs), notes=_clip(item.get("notes")),
                         needs=list(entry.get("needs") or []), site=entry.get("site")))
    return rows


def _studio_tools(state_dir: Path, projects: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The tools of BuildBible itself. A tool made for certain product folders names their projects."""
    from . import jobs  # lazy: jobs loads the extensions
    jobs.load_operations(state_dir)
    owners = {os.path.normcase(os.path.abspath(product)): p["id"] for p in projects
              if (product := _product(Path(p["companion"]))) is not None}
    rows = []
    for tool in jobs.describe_tools(every=True):
        mine = [owners[key] for key in (os.path.normcase(os.path.abspath(x)) for x in tool["products"])
                if key in owners]
        rows.append(_row(tool["id"], tool["title"], "tool", "blocked" if tool["problem"] else "on_pc",
                         detail=tool["problem"] or tool["about"], projects=mine, source="разделы BuildBible",
                         limited=bool(tool["products"]) or None, open_url=tool["ui_url"]))
    return rows


def _own_services(live: Dict[str, Dict[str, Any]], project_ids: List[str]) -> List[Dict[str, Any]]:
    rows = []
    for ident, s in sorted(live.items()):
        if s.get("catalog"):
            continue  # shown with its catalog program (services.resolve refuses an unknown catalog id)
        if s.get("missing") and s.get("state") != "running":
            status = "missing"
        elif s["kind"] == "service":
            status = "responds" if s.get("state") == "running" else "not_running"
        else:
            status = "configured"
        rows.append(_row(ident, s.get("title") or ident, "service", status,
                         where=s.get("open_url") or s.get("missing") or "",
                         detail="служба с адресом" if s["kind"] == "service" else "программа без адреса",
                         projects=s.get("projects") or project_ids, source="workbench/backends.json",
                         limited=bool(s.get("projects")) or None, service_ids=[ident], open_url=s.get("open_url") if status == "responds" else None,
                         can_start=bool(s.get("can_start")) and not s.get("per_project")))
    return rows


def _runtimes(state_dir: Path) -> List[Dict[str, Any]]:
    rows = []
    for ident, values in sorted(services.runtimes(state_dir).items()):
        paths = {k: v for k, v in values.items() if isinstance(k, str) and not _SECRET_FIELD.search(k)
                 and isinstance(v, str) and v and Path(v).is_absolute()}
        absent = [k for k, v in paths.items() if not Path(v).exists()]
        status = "missing" if absent else "configured"
        first = next(iter(paths.values()), "")
        named = values.get("title")
        rows.append(_row(ident, named if isinstance(named, str) and named.strip() else ident, "runtime", status, where=first,
                         detail=f"нет на диске: {', '.join(absent)}" if absent else "подключено к BuildBible, адрес записан",
                         source="workbench/backends.json"))
    return rows


def _operations(state_dir: Path) -> List[Dict[str, Any]]:
    data = _read_json(Path(state_dir) / "workbench" / "discovery-catalog.json", {})
    entries = data.get("entries") if isinstance(data, dict) else None
    items = entries.values() if isinstance(entries, dict) else entries if isinstance(entries, list) else []
    rows = []
    for e in items:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        rows.append(_row(e["id"], e.get("title") or e["id"], "operation", "on_pc",
                         where=e.get("distribution") or "", detail=e.get("summary") or "",
                         source="workbench/discovery-catalog.json"))
    return rows


def _agent_clients() -> List[Dict[str, Any]]:
    rows = []
    for entry in agent_clients.load(connectors=("claude", "codex")):
        found = agent_clients.find(entry)
        settings = None
        if not found and entry.get("mcp"):
            try:
                path = agent_clients.mcp_file(entry)
            except (ValueError, OSError):
                path = None
            settings = str(path) if path is not None and Path(path).is_file() else None
        rules = entry.get("find") or {}
        searchable = bool(rules.get("commands") or rules.get("paths"))
        # Only a settings file left behind: the client was set up here, its program was not found.
        status = "on_pc" if found else "configured" if settings else ("not_found" if searchable else "no_search")
        rows.append(_row(entry["id"], entry.get("title") or entry["id"], "agent_client", status,
                         where=found or settings or "", detail=entry.get("gives") or "",
                         source="catalog/agent_clients.json"))
    return rows


def _commands(path_env: Optional[str] = None) -> List[Dict[str, Any]]:
    from . import needs  # lazy: needs reads the statuses of this module
    rows = []
    for command in [*environment.DEV_TOOLS, *(c for c in needs.commands() if c not in environment.DEV_TOOLS)]:
        found = shutil.which(command, path=path_env)
        rows.append(_row(command, command, "command", "on_pc" if found else "not_found",
                         where=found or "", source="buildbible init"))
    return rows


def _mcp_servers(home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Servers the agent clients have connected for every project. Names and the program only: arguments,
    addresses and environment values can carry secrets and are not read into the registry."""
    by_name: Dict[str, Dict[str, Any]] = {}
    for server in toolbelt.user_mcp(home):
        row = by_name.setdefault(server["name"], {"clients": set(), "command": "", "remote": False, "plugin": ""})
        row["clients"].add(server["client"])
        row["command"] = row["command"] or server["command"]
        row["remote"] = row["remote"] or server["transport"] == "remote"
        row["plugin"] = row["plugin"] or server.get("plugin", "")
    return [_row(name, name, "mcp", "configured",
                 detail=("из плагина " + info["plugin"] if info["plugin"] else
                         "удалённый сервер" if info["remote"] else info["command"]),
                 source="настройки клиентов агентов", clients=sorted(info["clients"]))
            for name, info in sorted(by_name.items(), key=lambda item: item[0].casefold())]


def _skills(home: Optional[Path] = None) -> List[Dict[str, Any]]:
    by_name: Dict[str, Dict[str, Any]] = {}
    for client, root, shown in toolbelt.user_skill_roots(home):
        for skill in toolbelt.skills_in(root, shown):
            row = by_name.setdefault(skill["name"], {"places": [], "clients": set(), "description": "",
                                                     "buildbible": False})
            row["places"].append(skill["path"])
            row["clients"].add(client)
            row["description"] = row["description"] or skill["description"]
            row["buildbible"] = row["buildbible"] or skill["buildbible"]
    for skill in toolbelt.plugin_skills(home):
        row = by_name.setdefault(skill["name"], {"places": [], "clients": set(), "description": "",
                                                 "buildbible": False})
        row["places"].append(skill["path"])
        row["clients"].add(skill["client"])
        row["description"] = row["description"] or skill["description"]
    shipped = skill_base.library()
    for name, folder in shipped.items():
        if name not in by_name:
            by_name[name] = {"places": [str(folder)], "clients": set(), "description": skill_base.about(folder),
                             "buildbible": True}
    rows = []
    for name, info in sorted(by_name.items(), key=lambda item: item[0].casefold()):
        rows.append(_row(name, name, "skill", "on_pc", where="; ".join(info["places"]),
                         detail=info["description"],
                         source="папки навыков клиентов агентов" if info["clients"] else "навыки BuildBible",
                         clients=sorted(info["clients"]), buildbible=info["buildbible"] or None))
    return rows


def _stubs() -> List[Dict[str, Any]]:
    try:
        data = stubs.listing()
    except ValueError:
        return []
    return [_row(s["id"], s["title"], "stub", "mockup", where=", ".join(s.get("places", [])),
                 detail=s.get("about") or "", source="catalog/stubs.json", cards=list(s.get("cards", [])))
            for s in data["stubs"]]


def _candidates(state_dir: Path, program_rows: List[Dict[str, Any]],
                project_needs: Dict[str, set]) -> List[Dict[str, Any]]:
    data = catalog.load_catalog()
    registry = _read_json(Path(state_dir) / "registry.json", {})
    decisions = registry.get("decisions") if isinstance(registry, dict) else None
    present_programs = {}
    entries = programs.load()
    for row in program_rows:
        cand = entries.get(row.get("catalog_id") or "", {}).get("candidate")
        if cand and (row["status"] in PRESENT or row["status"] == "missing"):
            present_programs[cand] = row
    return candidate_rows(data.get("candidates", []), decisions if isinstance(decisions, dict) else {},
                          present_programs, project_needs, environment.inspect_environment(Path(state_dir)))


def candidate_rows(candidates: Iterable[Dict[str, Any]], decisions: Dict[str, Any],
                   present_programs: Dict[str, Dict[str, Any]],
                   project_needs: Dict[str, set], env: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Ready-made things of the catalog as rows of the registry, with the owner's decisions on them; with
    ``env`` also why this computer cannot run one (``unfit``)."""
    rows = []
    for c in candidates:
        program = present_programs.get(c["id"])
        decision = decisions.get(c["id"])
        rows.append(_row(c["id"], c.get("name") or c["id"], "candidate",
                         program["status"] if program else "not_installed",
                         where=c.get("source") or "", detail=c.get("gives") or "",
                         source="catalog/starter.json", group=c.get("group"),
                         installed_as=program["id"] if program else None,
                         decision=decision.get("decision") if isinstance(decision, dict) else None,
                         decision_reason=decision.get("reason") if isinstance(decision, dict) else None,
                         fits=_fits(c.get("needs"), project_needs), needs=list(c.get("needs") or []),
                         license=c.get("license"), data_leaves_machine=c.get("data_leaves_machine"),
                         unfit="; ".join(environment.beyond(c.get("requirements") or {}, env)) if env else None,
                         install=next(iter(c.get("install") or {}), None)))
    return rows


# ---- project scripts --------------------------------------------------------------------------------

def _script_description(path: Path) -> str:
    try:
        with path.open("rb") as fh:
            head = fh.read(2048).decode("utf-8", "replace")
    except OSError:
        return ""
    lines = [line.strip() for line in head.lstrip("﻿").splitlines()]
    for i, line in enumerate(lines):
        if (not line or line.startswith("#!") or line.lower().startswith(("@echo", "param(", "set "))
                or _BOILERPLATE.search(line)):
            continue
        for mark in ('"""', "'''"):
            if line.startswith(mark):
                body = line[3:].split(mark)[0].strip() or (lines[i + 1] if i + 1 < len(lines) else "")
                return _clip(body.strip(mark))
        for mark in ("#", "//", "::", "rem ", "REM ", "<#", "/*", "*"):
            if line.startswith(mark):
                text = line[len(mark):].strip(" -*#")
                if text:
                    return _clip(text)
                break
        else:
            return ""
    return ""


def project_scripts(projects: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Scripts in the tool folders of each connected project (``tools/``, ``scripts/`` …), read-only.
    Bounded per project; dependency and build folders are skipped."""
    rows: List[Dict[str, Any]] = []
    for p in projects:
        product = _product(Path(p["companion"]))
        if product is None:
            continue
        found = 0
        visited = 0
        for root, dirs, files in os.walk(product):
            visited += 1
            if visited > MAX_DIRS_PER_PROJECT:
                break
            rel_root = Path(root).relative_to(product)
            depth = len(rel_root.parts)
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")) \
                if depth < MAX_SCRIPT_DEPTH else []
            if not any(part.casefold() in SCRIPT_DIRS for part in rel_root.parts):
                continue
            for name in sorted(files):
                path = Path(root) / name
                if path.suffix.casefold() not in SCRIPT_SUFFIXES or path.stem == "__init__":
                    continue
                rel = (rel_root / name).as_posix()
                rows.append(_row(f"{p['id']}/{rel}", path.stem, "script", "in_project", where=rel,
                                 detail=_script_description(path), projects=[p["id"]],
                                 source="папка проекта"))
                found += 1
                if found >= MAX_SCRIPTS_PER_PROJECT:
                    break
            if found >= MAX_SCRIPTS_PER_PROJECT:
                break
    return rows


# ---- the registry -----------------------------------------------------------------------------------

def _summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    kinds: Dict[str, int] = {}
    statuses: Dict[str, int] = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    return {"total": len(rows), "present": sum(statuses.get(s, 0) for s in PRESENT),
            "kinds": kinds, "statuses": statuses}


def rebuild(state_dir: Path, projects: Sequence[Dict[str, Any]], *, home: Optional[Path] = None,
            path_env: Optional[str] = None, with_scripts: bool = True) -> Dict[str, Any]:
    """Build the registry anew from every source and keep it in the owner's state folder.

    ``projects`` are the connected projects as ``{"id", "name", "companion"}``. Returns the registry
    (without the script list, which is kept apart and summarised). ``with_scripts=False`` leaves the
    script list as it was: looking for scripts walks every project, the rest takes about a second."""
    state_dir = Path(state_dir)
    projects = list(projects)
    project_ids = [p["id"] for p in projects]
    live = {s["id"]: s for s in services.list_services(state_dir)}
    needs = _project_needs(projects)
    jobs: Dict[str, Callable[[], List[Dict[str, Any]]]] = {
        "agent_clients": _agent_clients,
        "commands": lambda: _commands(path_env),
        "skills": lambda: _skills(home),
        "runtimes": lambda: _runtimes(state_dir),
        "operations": lambda: _operations(state_dir),
        "stubs": _stubs,
        "tools": lambda: _studio_tools(state_dir, projects),
        "mcp": lambda: _mcp_servers(home),
        "scripts": (lambda: project_scripts(projects)) if with_scripts else (lambda: load_scripts(state_dir)),
    }
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        program_rows = _catalog_programs(state_dir, live, project_ids, needs)
        parts = {name: f.result() for name, f in futures.items()}
    rows = (parts["tools"] + program_rows + _own_services(live, project_ids) + parts["runtimes"]
            + parts["operations"] + parts["agent_clients"] + parts["mcp"] + parts["commands"] + parts["skills"]
            + parts["stubs"]
            + _candidates(state_dir, program_rows, needs))
    built_at = datetime.now(timezone.utc).isoformat()
    scripts = parts["scripts"]
    registry = {"schema": SCHEMA, "built_at": built_at, "kinds": KINDS, "statuses": STATUSES,
                "projects": [{"id": p["id"], "name": p.get("name") or p["id"]} for p in projects],
                "summary": _summary(rows), "tools": rows,
                "scripts": {"total": len(scripts), "projects": len({s["projects"][0] for s in scripts})}}
    _write_json(registry_path(state_dir), registry)
    if with_scripts:
        _write_json(scripts_path(state_dir), {"schema": SCRIPTS_SCHEMA, "built_at": built_at, "scripts": scripts})
    return registry


_FRESH = threading.Lock()


def fresh(state_dir: Path, projects: Callable[[], Sequence[Dict[str, Any]]], *, max_age: float = 60.0
          ) -> Dict[str, Any]:
    """The registry as of now: the kept one when it is younger than ``max_age`` seconds, otherwise built
    anew without the walk for scripts. Requests that come together share one rebuild."""
    def young() -> Optional[Dict[str, Any]]:
        kept = load(state_dir)
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(str((kept or {}).get("built_at")))
        except (TypeError, ValueError):
            return None
        return kept if 0 <= age.total_seconds() < max_age else None

    found = young()
    if found is None:
        with _FRESH:
            found = young() or rebuild(state_dir, projects(), with_scripts=False)
    return found


def load(state_dir: Path) -> Optional[Dict[str, Any]]:
    data = _read_json(registry_path(state_dir), None)
    return data if isinstance(data, dict) and data.get("schema") == SCHEMA else None


def load_scripts(state_dir: Path) -> List[Dict[str, Any]]:
    data = _read_json(scripts_path(state_dir), None)
    return data.get("scripts", []) if isinstance(data, dict) and data.get("schema") == SCRIPTS_SCHEMA else []


def _matches(row: Dict[str, Any], kind: str, status: str, project: str, words: List[str],
             fields: Sequence[str] = ("title", "detail", "where", "id")) -> bool:
    if kind and row["kind"] != kind:
        return False
    if status and row["status"] != status:
        return False
    if project and project not in row.get("projects", []) and project not in row.get("fits", []):
        return False
    if words:
        text = " ".join(str(row.get(k, "")) for k in fields).casefold()
        return all(w in text for w in words)
    return True


def query(state_dir: Path, *, kind: str = "", status: str = "", project: str = "", text: str = "",
          scripts: bool = False, limit: int = 0, search_paths: bool = True) -> Dict[str, Any]:
    """The kept registry, filtered. ``scripts`` asks for the separate list of project scripts;
    ``search_paths=False`` keeps the words off the disk paths (an agent's view)."""
    if kind and kind not in KINDS:
        raise ValueError(f"вид — один из: {', '.join(KINDS)}")
    if status and status not in STATUSES:
        raise ValueError(f"статус — один из: {', '.join(STATUSES)}")
    registry = load(state_dir)
    if registry is None:
        return {"schema": SCHEMA, "built_at": None, "kinds": KINDS, "statuses": STATUSES, "projects": [],
                "summary": _summary([]), "tools": [], "scripts": {"total": 0, "projects": 0}, "shown": 0}
    words = [w for w in text.casefold().split() if w]
    source = load_scripts(state_dir) if scripts else registry["tools"]
    fields = ("title", "detail", "where", "id") if search_paths else ("title", "detail", "id")
    rows = [r for r in source if _matches(r, kind, status, project, words, fields)]
    shown = rows[:limit] if limit else rows
    return {**{k: v for k, v in registry.items() if k != "tools"}, "tools": shown,
            "matched": len(rows), "shown": len(shown)}
