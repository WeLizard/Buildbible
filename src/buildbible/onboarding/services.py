"""Services and programs under BuildBible's care: what the owner starts from the Studio instead of
hunting for a launcher on disk.

* A **service** stays up between jobs and answers a loopback health URL (an image generator, a
  language model server, a project's own web tool).
* A **program** is a desktop application or a script without such an address (an editor, a slicer,
  a bot): it is "running" while the process BuildBible started lives.

One registry, not a second one: the owner's ``<state dir>/workbench/backends.json`` (the same file
as the model backends) gets an optional ``services`` object. The core knows no product: an entry is
only data the OWNER wrote — a title, optionally the projects it belongs to, a command that starts
it, a loopback address to check and to open, a request that frees its video memory (``when_empty`` names its list of
work: while it is empty BuildBible may send that request by itself to make room), how much it takes (``heavy``):

    "services": {"<id>": {"kind": "service", "title": "...", "projects": ["<project id>"],
        "health_url": "http://127.0.0.1:8188/system_stats", "open_url": "http://127.0.0.1:8188/",
        "start": {"argv": ["<launcher>", "..."], "cwd": "<folder>"},
        "free": {"url": "http://127.0.0.1:8188/free", "body": {...},
                 "when_empty": {"url": "http://127.0.0.1:8188/queue", "keys": ["queue_running", "queue_pending"]}},
        "heavy": {"ram_gb": 8}},
     "<id>": {"kind": "program", "title": "...", "start": {"argv": ["<editor>", "{product}"]}}}

``projects`` lists the projects whose page shows the entry; without it the entry is shown for every
project. ``{product}`` in ``start`` is replaced with the product folder of the project it is started
for; such an entry runs once per project.

Rules:

* **Attach if running.** ``start`` on a service that already answers its health URL starts nothing:
  the owner's own instance is used as it is.
* **Start only by the owner's command.** The argv is run without a shell, in the stated folder, with
  TEMP/TMP in the state directory (never the system drive). Agents have no way to register, start,
  stop or free anything here: these functions are reached from the owner-only HTTP routes and the
  CLI. Registration is the CLI's alone: a start command never arrives over HTTP.
* **Detached, and without a window.** What BuildBible started opens no console window (its output
  goes to ``<state dir>/logs/service-<id>.log``) and keeps running when the Studio stops (nothing here is
  killed on shutdown; an unrelated process tree would otherwise die with its Studio). It is the
  owner who stops it, with ``stop`` — which ends only a process this module itself recorded.
* **Never kill a foreign process.** A service that was already running (attached), a program the
  owner opened himself, or anything whose record is gone is refused by ``stop``. The known limit: a
  recorded pid that the system gave to an unrelated program after ours died would be mistaken for
  ours; the record is dropped as soon as the pid is seen dead, which keeps that window short.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

from . import heavy, programs
from .proctree import birth_mark, pid_alive
from ..storage.safe_io import read_settled

REGISTRY_SCHEMA = "buildbible.texture_backends/1"  # the registry's existing format name
SERVICE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PROJECT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
KINDS = ("service", "program", "page")
PRODUCT = "{product}"  # in start.argv / start.cwd: the product folder of the project it is started for
PROBE_TIMEOUT = 2.0
LOG_LIMIT = 5 * 1024 * 1024  # bytes of a program's output kept before a new start begins a fresh log
LISTEN_TIMEOUT = 0.5  # the system itself takes a connection to an open local port, however busy the program is
FREE_TIMEOUT = 30.0
# ``tool``: the owner's mark that an entry (or one of its pages) is a TOOL of his that still runs as a program
# of its own and waits to be built into BuildBible. A program without the mark is just a program: it opens
# separately. An entry of one project is neither: it belongs to that project's page.
# Where a tool stands in the menu of a project is data too: ``group`` (what it is for: ``sound``, ``textures`` …, the
# Studio knows their names), ``icon`` (a name of the Studio's set of icons), ``about`` (one line for its card) and
# ``instead`` (the tools of BuildBible whose work it does better here: they leave the menu of this project while it is there).
_PLACE = {"group", "icon", "about", "instead"}
_ALLOWED = {"kind", "title", "health_url", "open_url", "start", "free", "projects", "pages", "tool", "heavy"} | _PLACE
PAGE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _place(what: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """The part of an entry or of its page that says where the tool stands in the menu."""
    group, icon, about, instead = raw.get("group"), raw.get("icon"), raw.get("about"), raw.get("instead")
    for name, value in (("group", group), ("icon", icon)):
        if value is not None and (not isinstance(value, str) or not PAGE_ID.match(value)):
            raise ValueError(f"{what}: {name} is a short id, like sound")
    if about is not None and (not isinstance(about, str) or not 1 <= len(about) <= 200):
        raise ValueError(f"{what}: about is one line of up to 200 characters")
    if instead is not None and (not isinstance(instead, list) or len(instead) > 10
                                or not all(isinstance(i, str) and PAGE_ID.match(i) for i in instead)):
        raise ValueError(f"{what}: instead is a list of ids of BuildBible's tools")
    return {k: v for k, v in (("group", group), ("icon", icon), ("about", about), ("instead", instead)) if v}


def _pages(ident: str, raw: Any) -> List[Dict[str, str]]:
    """Named pages of a service: one program often holds several tools (a workshop per section).
    ``path`` is a path on the service's own address — never another address."""
    if not isinstance(raw, list) or len(raw) > 60:
        raise ValueError(f"Service {ident}: pages is a list of up to 60 pages")
    pages, seen = [], set()
    for item in raw:
        if not isinstance(item, dict) or set(item) - {"id", "title", "path", "tool"} - _PLACE:
            raise ValueError(f"Service {ident}: a page has id, title, path and optionally tool, {', '.join(sorted(_PLACE))}")
        if not (item.get("tool") is None or isinstance(item.get("tool"), bool)):
            raise ValueError(f"Service {ident}: tool is true or false")
        page, title, path = item.get("id"), item.get("title"), item.get("path")
        if not isinstance(page, str) or not PAGE_ID.match(page) or page in seen:
            raise ValueError(f"Service {ident}: bad or repeated page id {page!r}")
        if not isinstance(title, str) or not 1 <= len(title) <= 120:
            raise ValueError(f"Service {ident}: page {page} needs a title")
        if (not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or len(path) > 300
                or "\\" in path or any(ord(c) < 33 for c in path)):
            raise ValueError(f"Service {ident}: page {page} needs a path on the service's own address, like /textures/")
        seen.add(page)
        pages.append({"id": page, "title": title, "path": path, **({"tool": True} if item.get("tool") else {}),
                      **_place(f"Service {ident}, page {page}", item)})
    return pages


# Windows: CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW — a hidden console of its own. Not
# DETACHED_PROCESS: a detached launcher (a virtual environment's python.exe, a .cmd file) starts
# its real program with no console at all, and Windows then opens a visible terminal window for it.
# With a hidden console the whole tree shares it and nothing appears on the owner's screen; the
# program still outlives the Studio, because that console is not the Studio's.
HIDDEN_CONSOLE = 0x00000200 | 0x08000000
_launch_guard = threading.Lock()


def registry_path(state_dir: Path) -> Path:
    return Path(state_dir) / "workbench" / "backends.json"


def _load(state_dir: Path) -> Dict[str, Any]:
    path = registry_path(state_dir)
    if not path.is_file():
        return {"schema": REGISTRY_SCHEMA, "backends": {}, "services": {}}
    try:
        data = json.loads((read_settled(path) or b"").decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("The backend registry cannot be read") from exc
    if not isinstance(data, dict):
        raise ValueError("The backend registry is not an object")
    return data


def _save(state_dir: Path, data: Dict[str, Any]) -> None:
    path = registry_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _loopback_url(value: Any, what: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError(f"{what}: bad URL")
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError(f"{what}: bad URL") from None
    host = (url.hostname or "").lower()
    if host == "localhost":
        host = "127.0.0.1"
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if url.scheme != "http" or not local or url.username is not None or url.password is not None or port == 0:
        raise ValueError(f"{what}: only an http URL on this computer (127.0.0.1, localhost, ::1) is allowed")
    return value


# ---- runtimes: what an operation needs installed on this computer -----------------------------------
#
# Some workbench operations need a thing of this computer that BuildBible does not ship: a model folder,
# a Python with a heavy library. The owner names them once, in the same registry, under ``runtimes``:
# ``{"<name>": {"<key>": <text or number>}}``. The core does not know what the keys mean — the operation
# that asks for the runtime checks them when it runs. They are set from the command line only
# (``buildbible runtime set``): a path to a program never comes in over HTTP.

RUNTIME_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
RUNTIME_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def runtimes(state_dir: Path) -> Dict[str, Dict[str, Any]]:
    found = _load(state_dir).get("runtimes") or {}
    return {name: dict(value) for name, value in found.items() if isinstance(value, dict)} if isinstance(found, dict) else {}


def missing_paths(state_dir: Path) -> List[Dict[str, str]]:
    """Runtimes whose files are gone from the disk: a program that was moved or replaced says so by itself, not only
    when an operation that needs it is opened."""
    gone = []
    for name, entry in runtimes(state_dir).items():
        for value in entry.values():
            if isinstance(value, str) and not value.startswith(("\\\\", "//")) and Path(value).is_absolute() and not Path(value).exists():
                gone.append({"runtime": name, "title": str(entry.get("title") or name), "path": value})
                break  # one line per program: the rest of its paths usually went with it
    return gone


def set_runtime(state_dir: Path, name: str, values: Dict[str, Any]) -> Dict[str, Any]:
    """Add or change keys of a runtime; a value of ``None`` removes its key."""
    if not isinstance(name, str) or not RUNTIME_NAME.match(name):
        raise ValueError(f"Bad runtime name: {name!r}")
    data = _load(state_dir)
    data.setdefault("schema", REGISTRY_SCHEMA)
    data.setdefault("backends", {})
    table = data.setdefault("runtimes", {})
    if not isinstance(table, dict):
        raise ValueError("The registry's runtimes are not an object")
    entry = dict(table.get(name) or {})
    for key, value in values.items():
        if not isinstance(key, str) or not RUNTIME_KEY.match(key):
            raise ValueError(f"Bad runtime key: {key!r}")
        if value is None:
            entry.pop(key, None)
        elif isinstance(value, bool) or not isinstance(value, (str, int, float)) or (isinstance(value, str) and not 0 < len(value) <= 1000):
            raise ValueError(f"Runtime value {key} must be a text up to 1000 characters or a number")
        else:
            entry[key] = value
    table[name] = entry
    _save(state_dir, data)
    return entry


def remove_runtime(state_dir: Path, name: str) -> bool:
    data = _load(state_dir)
    table = data.get("runtimes")
    if not isinstance(table, dict) or name not in table:
        return False
    del table[name]
    _save(state_dir, data)
    return True


def uses_product(spec: Dict[str, Any]) -> bool:
    """True when the start command names the product folder: the entry is started per project."""
    start = spec.get("start") or {}
    return any(PRODUCT in part for part in [*start.get("argv", []), start.get("cwd") or ""])


def missing_path(spec: Dict[str, Any]) -> Optional[str]:
    """The program or start folder named by an absolute path that is not on this computer, else None.
    An honest "cannot be started here" instead of a button that fails; paths with ``{product}`` and
    launchers found through PATH are not judged."""
    start = spec.get("start") or {}
    for part in [spec.get("path") or ""] + ([start["argv"][0]] if start.get("argv") else []) + [start.get("cwd") or ""]:
        if part and PRODUCT not in part and Path(part).is_absolute() and not Path(part).exists():
            return part
    return None


def check_spec(ident: str, raw: Any) -> Dict[str, Any]:
    """Validate one registry entry; returns it normalised. Nothing is contacted or started."""
    if not isinstance(ident, str) or not SERVICE_ID.match(ident):
        raise ValueError(f"Bad service id: {ident!r}")
    if not isinstance(raw, dict) or set(raw) - _ALLOWED:
        raise ValueError(f"Service {ident}: unknown or missing fields")
    kind = raw.get("kind", "service")
    if kind not in KINDS:
        raise ValueError(f"Service {ident}: kind must be 'service', 'program' or 'page'")
    title = raw.get("title") or ident
    if not isinstance(title, str) or not 1 <= len(title) <= 120:
        raise ValueError(f"Service {ident}: bad title")
    spec: Dict[str, Any] = {"kind": kind, "title": title}
    if not (raw.get("tool") is None or isinstance(raw.get("tool"), bool)):
        raise ValueError(f"Service {ident}: tool is true or false")
    if raw.get("tool"):
        spec["tool"] = True
    spec.update(_place(f"Service {ident}", raw))
    if kind == "page":  # a page of BuildBible itself: an address inside the Studio, nothing to start
        url = raw.get("open_url")
        if set(raw) - {"kind", "title", "open_url", "projects", "tool"} - _PLACE or not isinstance(url, str) or not _PAGE_URL.match(url):
            raise ValueError(f"Page {ident}: only a page of the Studio's own tools can be an entry of kind page")
        spec["open_url"] = url
    elif kind == "service":
        spec["health_url"] = _loopback_url(raw.get("health_url"), f"Service {ident} health_url")
        if raw.get("open_url") is not None:
            spec["open_url"] = _loopback_url(raw["open_url"], f"Service {ident} open_url")
        if raw.get("pages") is not None:
            if "open_url" not in spec:
                raise ValueError(f"Service {ident}: pages need open_url — the address they are pages of")
            spec["pages"] = _pages(ident, raw["pages"])
    elif {"health_url", "open_url", "free", "pages"} & set(raw):
        raise ValueError(f"Program {ident}: an entry with an address is a service, not a program")
    projects = raw.get("projects")
    if projects is not None:
        if (not isinstance(projects, list) or len(projects) > 64
                or not all(isinstance(p, str) and PROJECT_ID.match(p) for p in projects)):
            raise ValueError(f"Service {ident}: projects must be a list of project ids")
        if projects:
            spec["projects"] = list(dict.fromkeys(projects))
    start = raw.get("start")
    if start is not None:
        argv = start.get("argv") if isinstance(start, dict) else None
        if (not isinstance(start, dict) or set(start) - {"argv", "cwd"} or not isinstance(argv, list) or not argv
                or len(argv) > 64 or not all(isinstance(a, str) and a and "\0" not in a for a in argv)):
            raise ValueError(f"Service {ident}: start needs argv (a list of strings) and optionally cwd")
        cwd = start.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or "\0" in cwd
                                or not (cwd.startswith(PRODUCT) or Path(cwd).is_absolute())):
            raise ValueError(f"Service {ident}: start.cwd must be an absolute folder (or start with {PRODUCT})")
        spec["start"] = {"argv": list(argv), **({"cwd": cwd} if cwd else {})}
    elif kind == "program":
        raise ValueError(f"Program {ident}: needs a start command")
    if kind == "page":
        return spec
    free = raw.get("free")
    if free is not None:
        if not isinstance(free, dict) or set(free) - {"url", "body", "when_empty"}:
            raise ValueError(f"Service {ident}: free needs url and optionally body and when_empty")
        health = urlsplit(spec["health_url"])
        url = urlsplit(_loopback_url(free.get("url"), f"Service {ident} free.url"))
        if (url.hostname, url.port) != (health.hostname, health.port):
            raise ValueError(f"Service {ident}: free.url must be on the same address as health_url")
        body = free.get("body", {})
        if not isinstance(body, dict) or len(json.dumps(body)) > 4096:
            raise ValueError(f"Service {ident}: free.body must be a small object")
        spec["free"] = {"url": free["url"], "body": body}
        idle = free.get("when_empty")
        if idle is not None:
            keys = idle.get("keys") if isinstance(idle, dict) else None
            if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
                raise ValueError(f"Service {ident}: free.when_empty needs url and keys (the lists that are empty when idle)")
            url = urlsplit(_loopback_url(idle.get("url"), f"Service {ident} free.when_empty.url"))
            if (url.hostname, url.port) != (health.hostname, health.port):
                raise ValueError(f"Service {ident}: free.when_empty.url must be on the same address as health_url")
            spec["free"]["when_empty"] = {"url": idle["url"], "keys": list(keys)}
    if raw.get("heavy") is not None:
        heavy.Needs.read(raw["heavy"], f"Service {ident} heavy")
        spec["heavy"] = dict(raw["heavy"])
    return spec


_REFERENCE = {"catalog", "path", "projects", "args", "title", "pages", "tool"} | _PLACE
_PAGE_URL = re.compile(r"^/static/tools/[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9._-]*\.html$")


def resolve(ident: str, raw: Any) -> Dict[str, Any]:
    """A registry entry as a full, validated spec. An entry that only refers to a catalog program
    (``catalog`` + the path on this computer) gets everything else from ``catalog/programs.json``."""
    if not isinstance(raw, dict) or "catalog" not in raw:
        return check_spec(ident, raw)
    if set(raw) - _REFERENCE:
        raise ValueError(f"Service {ident}: a catalog entry holds only {', '.join(sorted(_REFERENCE))}")
    entry = programs.load().get(raw["catalog"]) if isinstance(raw["catalog"], str) else None
    if entry is None:
        raise ValueError(f"Service {ident}: в каталоге программ нет «{raw['catalog']}»")
    path, args = raw.get("path"), raw.get("args", [])
    if entry["kind"] == "page":
        if path or args:
            raise ValueError(f"Service {ident}: страница BuildBible не принимает ни пути, ни аргументов")
        spec = check_spec(ident, {**programs.spec(entry, "", (), raw.get("projects") or (), raw.get("title")), **_place(ident, raw)})
        spec["catalog"] = raw["catalog"]
        return spec
    if not isinstance(path, str) or "\0" in path or not Path(path).is_absolute():
        raise ValueError(f"Service {ident}: path must be the absolute path of the program on this computer")
    if not isinstance(args, list) or len(args) > 32 or not all(isinstance(a, str) and a and "\0" not in a for a in args):
        raise ValueError(f"Service {ident}: args is a short list of strings")
    full = programs.spec(entry, path, args, raw.get("projects") or (), raw.get("title"))
    if raw.get("pages") is not None:  # the owner's own pages of a catalog program (an editor added to it)
        full["pages"] = raw["pages"]
    if raw.get("tool") is not None:
        full["tool"] = raw["tool"]
    full.update(_place(ident, raw))
    spec = check_spec(ident, full)
    spec["catalog"], spec["path"] = raw["catalog"], path
    return spec


def page_urls(spec: Dict[str, Any]) -> List[Dict[str, str]]:
    """The named pages of an entry with their full addresses on the entry's own address."""
    if not spec.get("pages") or not spec.get("open_url"):
        return []
    parts = urlsplit(spec["open_url"])
    return [{"id": page["id"], "title": page["title"], "url": f"{parts.scheme}://{parts.netloc}{page['path']}",
             "tool": bool(page.get("tool")), **_place(page["id"], page)} for page in spec["pages"]]


def registered(state_dir: Path) -> Dict[str, Dict[str, Any]]:
    """The owner's valid entries by id. An entry that does not validate is left out (it is shown
    by the CLI listing with its reason, but never started)."""
    result = {}
    for ident, raw in (_load(state_dir).get("services") or {}).items():
        try:
            result[ident] = resolve(ident, raw)
        except ValueError:
            continue
    return result


def add(state_dir: Path, ident: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """The owner registers (or replaces) an entry. A full entry (a start command) comes from the CLI
    only: see the module rules. A catalog entry is stored as it is — a reference and the private
    path — so a correction of the catalog reaches it by itself."""
    spec = resolve(ident, raw)
    reference = isinstance(raw, dict) and "catalog" in raw
    data = _load(state_dir)
    data.setdefault("schema", REGISTRY_SCHEMA)
    data.setdefault("backends", {})
    data.setdefault("services", {})[ident] = {k: v for k, v in raw.items() if v not in (None, [], "")} if reference else spec
    _save(state_dir, data)
    return spec


def catalog_overview(state_dir: Path, project: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every catalog program with what is known about it here: found on this computer or not, already
    registered or not, shown on the project's page or not. Only looks."""
    if project is not None and not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    raw = _load(state_dir).get("services") or {}
    rows = []
    for cid, entry in sorted(programs.load().items(), key=lambda item: item[1]["title"].casefold()):
        mine = {ident: r for ident, r in raw.items() if isinstance(r, dict) and r.get("catalog") == cid}
        stated = next((r.get("path") for r in mine.values() if r.get("path")), None)
        rules = entry.get("find") or {}
        rows.append({"id": cid, "title": entry["title"], "kind": entry["kind"], "gives": entry["gives"],
                     "notes": entry.get("notes", ""), "found": stated or programs.find(entry),
                     "builtin": entry["kind"] == "page",
                     "searchable": bool(rules.get("commands") or rules.get("paths")),
                     "registered": sorted(mine),
                     "on_project": any(not r.get("projects") or project in r["projects"] for r in mine.values())
                     if project else None})
    return rows


def add_from_catalog(state_dir: Path, ident: str, catalog_id: str, project: Optional[str] = None,
                     path: Optional[str] = None, args: Optional[List[str]] = None,
                     title: Optional[str] = None) -> Dict[str, Any]:
    """Register a catalog program, or add one more project to it. Without ``path`` the program is
    looked for by the catalog's rules — so this is safe to offer in the Studio: no command and no
    path arrive from outside."""
    entry = programs.load().get(catalog_id)
    if entry is None:
        raise ValueError(f"В каталоге программ нет «{catalog_id}»")
    if project is not None and not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    existing = (_load(state_dir).get("services") or {}).get(ident)
    if existing is not None and (not isinstance(existing, dict) or existing.get("catalog") != catalog_id):
        raise ValueError(f"Запись «{ident}» уже есть, и она не из каталога «{catalog_id}»: выберите другой id")
    existing = existing or {}
    if entry["kind"] == "page":
        if path or args:
            raise ValueError(f"«{entry['title']}» — страница BuildBible: ей не нужен ни путь, ни аргументы")
        shown = list(existing.get("projects") or [])
        if project and project not in shown and not (existing and not existing.get("projects")):
            shown.append(project)
        return add(state_dir, ident, {**existing, "catalog": catalog_id, "projects": shown, "title": title or existing.get("title")})
    path = path or existing.get("path") or programs.find(entry)
    if not path:
        raise ValueError(f"«{entry['title']}» не найдена на этом компьютере: укажите путь к ней "
                         f"(buildbible service add {ident} --from-catalog {catalog_id} --path …)")
    if not Path(path).is_file():
        raise ValueError(f"Нет такого файла: {path}")
    projects = list(existing.get("projects") or [])
    if project and project not in projects and not (existing and not existing.get("projects")):
        projects.append(project)  # an entry without a list is already shown for every project
    # what the owner added to the entry himself (its pages, its place in the menu) stays when a project joins it
    return add(state_dir, ident, {**existing, "catalog": catalog_id, "path": str(path), "projects": projects,
                                  "args": list(args) if args is not None else existing.get("args") or [],
                                  "title": title or existing.get("title")})


def bindable(spec: Dict[str, Any]) -> bool:
    """An entry the owner may put on one more project's page with a click: it is already his (the
    command came from his CLI or the catalog). A service that is started FOR a project has a single
    address, so two projects would silently share one running copy — that one is not offered."""
    return bool(spec.get("projects")) and not (spec["kind"] == "service" and uses_product(spec))


def own_overview(state_dir: Path, project: str) -> List[Dict[str, Any]]:
    """The owner's registered entries that are NOT on this project's page and can be put there."""
    if not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    return [{"id": ident, "title": spec["title"], "kind": spec["kind"], "projects": list(spec["projects"]),
             "catalog": spec.get("catalog"), "missing": missing_path(spec)}
            for ident, spec in sorted(registered(state_dir).items(), key=lambda item: item[1]["title"].casefold())
            if bindable(spec) and project not in spec["projects"]]


def bind(state_dir: Path, ident: str, project: str) -> Dict[str, Any]:
    """Put a registered entry on one more project's page. No command and no path are involved: the
    entry is the owner's already."""
    state_dir = Path(state_dir)
    if not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    data = _load(state_dir)
    raw = (data.get("services") or {}).get(ident)
    spec = registered(state_dir).get(ident)
    if raw is None or spec is None:
        raise ValueError(f"No service {ident}")
    if not spec.get("projects"):
        raise ValueError(f"«{spec['title']}» и так показана у всех проектов")
    if project in spec["projects"]:
        return {"id": ident, "title": spec["title"], "projects": list(spec["projects"])}
    if not bindable(spec):
        raise ValueError(f"«{spec['title']}» — служба, которая запускается для одного проекта (у неё один адрес): "
                         "для другого проекта запишите отдельную запись")
    raw["projects"] = [*spec["projects"], project]
    _save(state_dir, data)
    return {"id": ident, "title": spec["title"], "projects": raw["projects"]}


def place(state_dir: Path, ident: str, page: Optional[str] = None, **values: Any) -> Dict[str, Any]:
    """Where an entry (or one of its pages) stands in the menu: ``group``, ``icon``, ``about``, ``instead``, ``tool``.
    A value that is not given stays as it was; an empty one is taken away."""
    if set(values) - _PLACE - {"tool"}:
        raise ValueError(f"Service {ident}: a place is tool, {', '.join(sorted(_PLACE))}")
    state_dir = Path(state_dir)
    data = _load(state_dir)
    raw = (data.get("services") or {}).get(ident)
    if raw is None:
        raise ValueError(f"No service {ident}")
    target = raw if page is None else next((p for p in raw.get("pages") or [] if isinstance(p, dict) and p.get("id") == page), None)
    if target is None:
        raise ValueError(f"Service {ident} has no page {page}")
    for key, value in values.items():
        if value is None:
            continue
        if value in ("", [], False):
            target.pop(key, None)
        else:
            target[key] = value
    resolve(ident, raw)
    _save(state_dir, data)
    return {"id": ident, "title": target.get("title") or ident, **{k: target[k] for k in (*sorted(_PLACE), "tool") if k in target}}


def unbind(state_dir: Path, ident: str, project: str) -> Dict[str, Any]:
    """Take an entry off one project's page. The entry goes away with its last project."""
    state_dir = Path(state_dir)
    if not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    data = _load(state_dir)
    raw = (data.get("services") or {}).get(ident)
    spec = registered(state_dir).get(ident)
    if raw is None or spec is None:
        raise ValueError(f"No service {ident}")
    projects = list(raw.get("projects") or [])
    if project not in projects:
        raise ValueError(f"«{spec['title']}» показана у всех проектов: убрать её можно командой "
                         f"buildbible service remove {ident}")
    if _owned_pid(state_dir, ident, _record_key(spec, project)):
        raise ValueError(f"«{spec['title']}» сейчас запущена из BuildBible: сначала остановите её")
    projects.remove(project)
    if projects:
        raw["projects"] = projects
    else:
        del data["services"][ident]
    _save(state_dir, data)
    return {"id": ident, "title": spec["title"], "projects": projects, "removed": not projects}


def remove(state_dir: Path, ident: str) -> bool:
    data = _load(state_dir)
    if ident not in (data.get("services") or {}):
        return False
    del data["services"][ident]
    _save(state_dir, data)
    for record in _records(state_dir, ident):
        record.unlink(missing_ok=True)
    return True


# ---- health ----------------------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _opener():
    # No proxy from the environment, no redirects: the owner's loopback address and nothing else.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _listens(url: str) -> bool:
    """Whether anything stands at the address. Windows keeps knocking at a closed port for two seconds, and a screen
    asks for every stopped service, so the door is tried first and briefly."""
    parts = urlsplit(url)
    try:
        socket.create_connection((parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80)),
                                 timeout=LISTEN_TIMEOUT).close()
        return True
    except OSError:
        return False


def probe(url: str, timeout: float = PROBE_TIMEOUT) -> bool:
    """True when the service answers its health URL with a success status."""
    try:
        if not _listens(url):
            return False
        with _opener().open(urllib.request.Request(url, method="GET"), timeout=timeout) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


# ---- showing a program inside the Studio ---------------------------------------------------------

_FRAME_CACHE: Dict[str, Any] = {}


def frame_origins(state_dir: Path) -> List[str]:
    """The addresses of the owner's registered programs, as origins the Studio's pages may show inside
    themselves (``frame-src``). Only what he registered and only this computer; read again when the
    registry changes."""
    path = registry_path(state_dir)
    try:
        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return []
    cached = _FRAME_CACHE.get(str(path))
    if cached and cached[0] == stamp:
        return list(cached[1])
    origins = set()
    try:
        specs = registered(state_dir)
    except ValueError:
        specs = {}
    for spec in specs.values():
        url = spec.get("open_url") or ""
        if spec.get("kind") == "page" or not url:
            continue
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname in ("127.0.0.1", "localhost", "::1"):
            origins.add(f"{parts.scheme}://{parts.netloc}")
    _FRAME_CACHE[str(path)] = (stamp, sorted(origins))
    return sorted(origins)


def _ancestors(headers: Iterable[str]) -> List[List[str]]:
    """Who may show the page inside his own, by each of its Content-Security-Policy headers (one may carry several policies,
    separated by a comma) that speaks of it."""
    said = []
    for policy in ",".join(headers).lower().split(","):
        words = [directive.split() for directive in policy.split(";")]
        said.extend([w[1:] for w in words if w and w[0] == "frame-ancestors"][:1])  # a second one in a policy does not count
    return said


def _admits(ancestors: List[List[str]], studio: Optional[str]) -> bool:
    """Does a page let itself be shown inside the Studio at the address ``studio``? Every policy has to allow it."""
    here = urlsplit(studio or "")
    ours = {"*"}
    if here.netloc:
        ours |= {f"{here.scheme}://{here.netloc}", f"{here.scheme}://{here.hostname}:*", here.netloc, f"{here.scheme}:"}
    return all(ours & {a.rstrip("/") for a in allowed} for allowed in ancestors)


def embed_check(state_dir: Path, ident: str, studio: Optional[str] = None) -> Dict[str, Any]:
    """Can the entry's page be shown inside the Studio (open at the address ``studio``)? A program may forbid being shown
    inside another page (its own answer says so); then the honest way is a separate window. Asks only its own address."""
    spec = _spec(state_dir, ident)
    url = spec.get("open_url")
    if spec["kind"] == "page":
        return {"embeddable": True, "reason": None}
    if not url:
        return {"embeddable": False, "reason": "у программы нет адреса страницы: это отдельное приложение"}
    try:
        with _opener().open(urllib.request.Request(url, method="GET"), timeout=3.0) as response:
            headers = response.headers
    except urllib.error.HTTPError as exc:
        headers = exc.headers
    except (urllib.error.URLError, OSError, ValueError):
        return {"embeddable": True, "reason": None, "known": False}  # not answering yet: nothing known against it
    said = _ancestors(headers.get_all("Content-Security-Policy") or [])
    # frame-ancestors, when it is there, is what a browser obeys; X-Frame-Options only counts without it
    if not _admits(said, studio) or (not said and headers.get("X-Frame-Options")):
        return {"embeddable": False, "reason": "программа запрещает показывать свою страницу внутри другой"}
    return {"embeddable": True, "reason": None}


# ---- ownership record: what THIS module started --------------------------------------------------

def _record_file(state_dir: Path, ident: str, project: Optional[str] = None) -> Path:
    """One record per entry; an entry started per project (``{product}``) has one per project."""
    name = f"{ident}@{project}.json" if project else f"{ident}.json"
    return Path(state_dir) / "workbench" / "services" / name


def _records(state_dir: Path, ident: str) -> List[Path]:
    folder = Path(state_dir) / "workbench" / "services"
    return [folder / f"{ident}.json", *sorted(folder.glob(f"{ident}@*.json"))] if folder.is_dir() else []


def _record_key(spec: Dict[str, Any], project: Optional[str]) -> Optional[str]:
    return project if project and uses_product(spec) else None


def _named_in(path: Path) -> Tuple[int, bool]:
    """The pid in a record, and whether it is still the process the record is about. After a restart of the computer the number
    goes to any program: one with another birth mark is not ours, and is never stopped as ours. A record without a mark (an older
    one, or a system that tells none) is judged by the time: what began later than it was written is not ours."""
    record = json.loads(path.read_text(encoding="utf-8"))
    pid, at, mark = int(record["pid"]), record.get("started_at"), record.get("born")
    now = birth_mark(pid) if mark else None
    if now:
        return pid, now == mark and pid_alive(pid)
    return pid, pid_alive(pid, started_by=at + 1 if isinstance(at, (int, float)) else None)


def _pid_in(path: Path) -> Optional[int]:
    """The pid in a record while its process lives, else None (a record of a gone process is dropped)."""
    try:
        pid, lives = _named_in(path)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if lives:
        return pid
    try:  # the process ended by itself: remember it, so the owner is told instead of seeing a silent "stopped"
        record = json.loads(path.read_text(encoding="utf-8"))
        _exit_note(path).write_text(json.dumps({"at": time.time(), "started_at": record.get("started_at"),
                                                "log_from": record.get("log_from")}), encoding="utf-8")
    except (OSError, ValueError):
        pass
    path.unlink(missing_ok=True)
    return None


def _exit_note(record: Path) -> Path:
    """Beside a start record: what is left when the started process ended without the owner stopping it."""
    return record.with_name(record.name + ".exit")


def _read_exit(state_dir: Path, ident: str, key: Optional[str]) -> Optional[Dict[str, Any]]:
    try:
        note = json.loads(_exit_note(_record_file(state_dir, ident, key)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return note if isinstance(note, dict) else None


def log_tail(state_dir: Path, ident: str, project: Optional[str] = None, lines: int = 40) -> List[str]:
    """The last lines the entry wrote since BuildBible last started it (its output goes to
    ``logs/service-<id>.log``). For the owner's eyes: why a program did not come up."""
    spec = _spec(state_dir, ident)
    key = _record_key(spec, project)
    start = 0
    for source in (_record_file(state_dir, ident, key), _exit_note(_record_file(state_dir, ident, key))):
        try:
            start = int(json.loads(source.read_text(encoding="utf-8")).get("log_from") or 0)
            break
        except (OSError, ValueError, TypeError):
            continue
    path = Path(state_dir) / "logs" / f"service-{ident}.log"
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(start if start <= size else 0, size - 64 * 1024))
            data = stream.read()
    except OSError:
        return []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:  # a console program of an older kind writes in the system's code page
        text = data.decode("cp1251", "replace")
    rows = [line.rstrip()[:500] for line in text.splitlines() if line.strip()]
    return rows[-max(1, min(int(lines), 200)):]


def _owned_pid(state_dir: Path, ident: str, project: Optional[str] = None) -> Optional[int]:
    """The pid of the process this module started for the entry (for this project, when the entry
    runs per project) and that still lives, else None."""
    return _pid_in(_record_file(state_dir, ident, project))


def _owned_anywhere(state_dir: Path, ident: str) -> Dict[Optional[str], int]:
    """Every live process of the entry: project (None for the shared record) -> pid."""
    alive: Dict[Optional[str], int] = {}
    for path in _records(state_dir, ident):
        pid = _pid_in(path)
        if pid is not None:
            alive[path.stem.split("@", 1)[1] if "@" in path.stem else None] = pid
    return alive


def started_pids(state_dir: Path) -> List[int]:
    """Programs BuildBible has opened and that still live: they outlive the Studio, which finds them again by these
    records. Read only."""
    alive = []
    for path in sorted((Path(state_dir) / "workbench" / "services").glob("*.json")):
        try:
            pid, lives = _named_in(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if lives:
            alive.append(pid)
    return alive


def owned_since(state_dir: Path, ident: str) -> Optional[float]:
    """When BuildBible started the service (epoch seconds), while that process lives; else None."""
    if _owned_pid(state_dir, ident) is None:
        return None
    try:
        return float(json.loads(_record_file(state_dir, ident).read_text(encoding="utf-8"))["started_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _spec(state_dir: Path, ident: str) -> Dict[str, Any]:
    spec = registered(state_dir).get(ident)
    if spec is None:
        raise ValueError(f"No service {ident}")
    return spec


def _for_project(spec: Dict[str, Any], project: Optional[str]) -> bool:
    return project is None or not spec.get("projects") or project in spec["projects"]


def status(state_dir: Path, ident: str, project: Optional[str] = None) -> Dict[str, Any]:
    return _status(state_dir, ident, _spec(state_dir, ident), project)


def _status(state_dir: Path, ident: str, spec: Dict[str, Any], project: Optional[str] = None) -> Dict[str, Any]:
    """Live state. With a project: the picture for that project's page. Without: for the whole
    machine, where an entry that runs per project is "running" while any of its processes lives."""
    if spec["kind"] == "page":  # always there: it is a page of the Studio
        return {"id": ident, "title": spec["title"], "kind": "page", "state": "ready", "started_by_us": False,
                "attached": False, "can_start": False, "can_free": False, "projects": list(spec.get("projects", [])),
                "open_url": spec["open_url"], "per_project": False, "running_for": [], "missing": None,
                "catalog": spec.get("catalog"), "pages": [], "exited": None, "tool": bool(spec.get("tool")), **_place(ident, spec)}
    per_project = uses_product(spec)
    if per_project and project is None:
        pids = _owned_anywhere(state_dir, ident)
        pid, running_for = (next(iter(pids.values()), None), sorted(p for p in pids if p))
    else:
        pid, running_for = _owned_pid(state_dir, ident, _record_key(spec, project)), []
    exited = None
    if spec["kind"] == "service":
        up = probe(spec["health_url"])
        state = "running" if up else ("starting" if pid else "stopped")
        attached = up and pid is None
        if state == "stopped":  # a service does not end by itself: if it did after our start, something is wrong
            exited = _read_exit(state_dir, ident, _record_key(spec, project))
    else:  # a program has no address to ask: it runs while the process BuildBible started lives
        state, attached = ("running" if pid else "stopped"), False
    return {"id": ident, "title": spec["title"], "kind": spec["kind"], "state": state,
            "exited": {"at": exited.get("at")} if exited else None,
            "started_by_us": pid is not None, "attached": attached,
            "can_start": "start" in spec, "can_free": "free" in spec,
            "projects": list(spec.get("projects", [])), "open_url": spec.get("open_url"),
            "per_project": per_project, "running_for": running_for, "missing": missing_path(spec),
            "catalog": spec.get("catalog"), "pages": page_urls(spec), "tool": bool(spec.get("tool")), **_place(ident, spec)}


def list_services(state_dir: Path, project: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every registered entry with its live state; with ``project`` — those shown on its page."""
    if project is not None and not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    chosen = [(ident, spec) for ident, spec in sorted(registered(state_dir).items()) if _for_project(spec, project)]
    if len(chosen) < 2:
        return [_status(state_dir, ident, spec, project) for ident, spec in chosen]
    # A stopped service is known only after a wait: ask them all at once, so a page with several
    # stopped services opens in the time of one probe, not of all of them.
    with ThreadPoolExecutor(max_workers=min(32, len(chosen))) as pool:
        return list(pool.map(lambda item: _status(state_dir, item[0], item[1], project), chosen))


# ---- start / stop / free -----------------------------------------------------------------------------

class ComputerBusy(ValueError):
    """A heavy program was not started: the computer has no room for it now. The owner may start it anyway."""


def start(state_dir: Path, ident: str, project: Optional[str] = None,
          product: Optional[Path] = None, anyway: bool = False) -> Dict[str, Any]:
    """Make the entry available: attach to a running service, or start it with the owner's command.
    Returns at once with ``result`` ``attached`` | ``already_starting`` | ``already_running`` |
    ``started``; for a service the health URL is what tells later that it is up (``state``).

    ``project`` is the project page it was asked from, ``product`` that project's product folder
    (the caller resolves it): both are needed only by an entry whose command names ``{product}``.

    A program, and a service that says it is ``heavy``, is refused with ``ComputerBusy`` while the computer is over
    the owner's limit (``heavy.LIMIT``), unless he has seen why and said ``anyway``."""
    state_dir = Path(state_dir)
    spec = _spec(state_dir, ident)
    if project is not None and not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    if not _for_project(spec, project):
        raise ValueError(f"«{spec['title']}» не записана для проекта {project}")
    if spec["kind"] == "page":
        raise ValueError(f"«{spec['title']}» — страница BuildBible: её открывают, а не запускают")
    key = _record_key(spec, project)
    with _launch_guard:
        if spec["kind"] == "service" and probe(spec["health_url"]):
            return {**_status(state_dir, ident, spec, project), "result": "attached"}
        if _owned_pid(state_dir, ident, key):
            result = "already_starting" if spec["kind"] == "service" else "already_running"
            return {**_status(state_dir, ident, spec, project), "result": result}
        command = spec.get("start")
        if command is None:
            raise ValueError(f"{spec['title']} is not running and has no start command: the owner registers one "
                             "(buildbible service add --help)")
        argv, cwd = list(command["argv"]), command.get("cwd")
        if uses_product(spec):
            if not project or product is None:
                raise ValueError(f"«{spec['title']}» запускается для проекта: откройте её со страницы проекта")
            if not Path(product).is_dir():
                raise ValueError(f"Папки проекта нет на диске: {product}")
            argv = [part.replace(PRODUCT, str(product)) for part in argv]
            cwd = cwd.replace(PRODUCT, str(product)) if cwd else cwd
        if cwd and not Path(cwd).is_dir():
            raise ValueError(f"The start folder of {spec['title']} does not exist: {cwd}")
        # an application takes what it likes; a small server of a project does not, unless its entry says ``heavy``
        if (spec["kind"] == "program" or "heavy" in spec) and not anyway:
            why = heavy.shortage_now(heavy.Needs.read(spec.get("heavy") or {}, ident))
            if why:
                raise ComputerBusy(why)
        temp = state_dir / "tmp" / "services" / ident
        temp.mkdir(parents=True, exist_ok=True)
        logs = state_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)}
        # PORT in the Studio's own environment names the Studio's address (whoever started the Studio set it).
        # A program that reads PORT would try to listen there and die. A service is told the port of the
        # address the owner recorded for it; a program without an address gets none.
        env.pop("PORT", None)
        if spec["kind"] == "service":
            port = urlsplit(spec["health_url"]).port
            if port:
                env["PORT"] = str(port)
        _exit_note(_record_file(state_dir, ident, key)).unlink(missing_ok=True)  # a new start: the old ending is history
        _set_aside(logs / f"service-{ident}.log")
        with open(logs / f"service-{ident}.log", "ab") as log:
            log_from = log.tell()
            try:
                pid = spawn(argv, cwd or None, env, log, behind=spec["kind"] == "service")
            except OSError as exc:
                raise ValueError(f"{spec['title']} did not start: {exc.strerror or exc}") from exc
        record = _record_file(state_dir, ident, key)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"pid": pid, "born": birth_mark(pid), "started_at": time.time(), "argv": argv, "log_from": log_from,
                                      **({"project": key} if key else {})}), encoding="utf-8")
        return {**_status(state_dir, ident, spec, project), "result": "started"}


def spawn(command: Any, cwd: Any, env: Dict[str, str], out: Any = subprocess.DEVNULL, *, behind: bool = False) -> int:
    """Start a program that goes on without the Studio: no console window of its own, none of the Studio's open files.
    ``behind``: it works out of sight and gives way to what a person does; a program he opens gets the usual turn."""
    flags: Dict[str, Any] = {"creationflags": HIDDEN_CONSOLE | (subprocess.BELOW_NORMAL_PRIORITY_CLASS if behind else 0)} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, close_fds=True, **flags).pid


def _set_aside(log: Path) -> None:
    """A long log of earlier starts makes room for a new one; one such log is kept."""
    try:
        if log.stat().st_size > LOG_LIMIT:
            log.replace(log.with_suffix(".old.log"))
    except OSError:  # no log yet, or a program opened past BuildBible still writes into it
        pass


def _kill_tree(pid: int) -> bool:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
    else:
        import signal
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.monotonic() + 10
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    return not pid_alive(pid)


def stop(state_dir: Path, ident: str, project: Optional[str] = None) -> Dict[str, Any]:
    """End what THIS module started. A running instance BuildBible only attached to, a program the
    owner opened himself, or one whose record is gone is never touched: the owner stops his own
    programs himself. For an entry that runs per project: with ``project`` only that project's
    process, without it every process of the entry (the machine-wide «Остановить всё»)."""
    state_dir = Path(state_dir)
    spec = _spec(state_dir, ident)
    if project is not None and not PROJECT_ID.match(project):
        raise ValueError(f"Bad project id: {project!r}")
    if uses_product(spec) and project is None:
        owned = _owned_anywhere(state_dir, ident)
    else:
        key = _record_key(spec, project)
        pid = _owned_pid(state_dir, ident, key)
        owned = {key: pid} if pid is not None else {}
    if not owned:
        raise ValueError(f"{spec['title']} was not started by BuildBible, so BuildBible does not stop it")
    ended = True
    for key, pid in owned.items():
        if _kill_tree(pid):
            _record_file(state_dir, ident, key).unlink(missing_ok=True)
            _exit_note(_record_file(state_dir, ident, key)).unlink(missing_ok=True)  # the owner stopped it: not a failure
        else:
            ended = False
    return {**_status(state_dir, ident, spec, project), "result": "stopped" if ended else "not_stopped"}


def free_idle(state_dir: Path) -> List[str]:
    """Ask every running service that has nothing to do to unload its models: BuildBible does it by itself when a job
    waits for memory. Only a service whose description says how to see that it is idle (``free.when_empty``)."""
    asked = []
    for ident, spec in registered(Path(state_dir)).items():
        idle = (spec.get("free") or {}).get("when_empty")
        if not idle:
            continue
        try:
            with _opener().open(idle["url"], timeout=PROBE_TIMEOUT) as response:
                queue = json.loads(response.read(8 * 1024 * 1024))
            # an answer without these lists is not an answer about work: nothing is unloaded then
            if isinstance(queue, dict) and all(queue.get(key) == [] for key in idle["keys"]) and free(state_dir, ident)["freed"]:
                asked.append(ident)
        except (ValueError, OSError):  # it is off, or it does not say: leave it alone
            continue
    return asked


def free(state_dir: Path, ident: str) -> Dict[str, Any]:
    """Ask a running service to release its video memory by the request the owner registered.
    Works on an attached instance too: it only asks, it ends nothing."""
    spec = _spec(Path(state_dir), ident)
    request = spec.get("free")
    if request is None:
        raise ValueError(f"{spec['title']} has no registered memory-release request")
    if not probe(spec["health_url"]):
        raise ValueError(f"{spec['title']} is not running")
    data = json.dumps(request["body"]).encode("utf-8")
    call = urllib.request.Request(request["url"], data=data, method="POST",
                                  headers={"Content-Type": "application/json"})
    try:
        with _opener().open(call, timeout=FREE_TIMEOUT) as response:
            ok = 200 <= response.status < 300
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError(f"{spec['title']} did not release memory: {exc}") from exc
    return {"id": ident, "freed": ok}
