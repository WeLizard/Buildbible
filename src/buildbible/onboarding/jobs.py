"""Workbench jobs on a connected project: assets with revisions, operations, preview, apply, undo.

One contract for every workbench (textures, music, VFX, characters and whatever users add):
the core knows no domain. An operation is registered by an extension with typed parameters
and a function that turns input files into output files. The Studio (owner) and agents (MCP)
call the same functions here and get the same ids.

Everything lives in the companion; the product is only read (an asset is imported from a
registered source as a copy):

* ``assets/<asset>/revs/<sha256>/<file>`` — content-addressed revisions, never rewritten;
  ``meta.json`` beside the file says where the revision came from.
* ``assets/<asset>/current.json`` — the applied revision, the undo stack and a log. It is
  changed only with an expected revision under a file lock: a stale apply is a conflict,
  not an overwrite of someone else's work.
* ``jobs/<job>/manifest.json`` — operation, inputs as ``asset@sha256`` (or ``job:<job>/<output>@sha256``,
  an output of a finished job: two takes of a gate are compared without keeping either), parameters, author;
  ``jobs/<job>/out/`` — preview outputs. A job never changes an asset by itself: applying
  a preview is a separate step.

What happened is told by the companion journal (``events/events.jsonl``), the same one that
carries owner changes to agents: there is no second event store and no stored job status.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple, Type

from pydantic import BaseModel, ValidationError

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from ..core.exceptions import InvalidPathOrIdentifierError
from ..storage.safe_io import reentrant_lock, atomic_update_file_cas, is_inside, read_after_writers, remove_file_checked, safe_resolve_path
from . import heavy
from .changes import TASK_ID, _now, _read_json, _record, _write_json, read_events, source_path
from .machine_lock import Cancelled as LockCancelled
from .proctree import Tree, pid_alive

ASSET_ID = re.compile(r"^(?!\.)[\w.-]{1,80}$")
ACTION_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
BY = re.compile(r"^(owner|agent:[\w.-]{1,40})$")
IMPORT_LIMIT = 1024 * 1024 * 1024  # a single source file copied into the companion

class Conflict(ValueError):
    """The asset is not at the revision the caller saw: nothing was changed."""


class RemoteUncertain(Exception):
    """An operation handed work to another program and lost track of it (a timeout, a lost
    reply): the work may still be running there. The job becomes ``uncertain`` with the
    ``ticket`` (whatever the adapter needs to find the work again), not ``failed``, so nobody
    starts a duplicate. Resolving it is the adapter's business (BB-48.2, 51.6)."""

    def __init__(self, message: str, ticket: Dict[str, Any]):
        super().__init__(message)
        self.ticket = ticket


@dataclass
class Operation:
    """What an extension registers. ``run`` gets copies of the input revisions, validated
    parameters and an empty output folder, and returns output files by name, all inside it."""
    id: str
    title: str
    inputs: List[str]
    params: Type[BaseModel]
    run: Callable[[Dict[str, Path], BaseModel, Path], Dict[str, Path]]
    outputs: List[str] = field(default_factory=list)
    # Works with the video card: heavy. It waits, queued, for its turn on this computer and for free memory.
    gpu: bool = False
    # How much it takes with these parameters (``heavy.Needs``), or None — then it is not heavy: an engine of the
    # processor, a program on another computer. Without it a ``gpu`` operation is heavy and nobody knows how much.
    needs: Optional[Callable[[BaseModel], Optional[heavy.Needs]]] = None
    remote: bool = False  # hands work to another program/service: a lost job is ``uncertain``, never retried
    about: str = ""       # one or two sentences for the owner: what the operation does and what it needs
    labels: Dict[str, str] = field(default_factory=dict)  # the owner's words for input and output names
    # The outputs are new files made from the input (frames of a video, the text of a recording), not its
    # next revision: they are opened and saved, and the Studio does not offer to apply them to an asset.
    derives: bool = False
    # Why the operation cannot run on this computer right now (a program or a model it needs is not set up),
    # in the owner's words, or None. Asked every time the operations are listed; it must be quick.
    problem: Optional[Callable[[], Optional[str]]] = None
    # Inputs that may be left out (a face profile for a track, a third calibration take); ``run`` gets only
    # those given.
    optional: List[str] = field(default_factory=list)
    # The folder of the one project this operation belongs to (a workbench that a project ships in its own
    # package), or None for operations of every project. Such an operation is listed and started only there.
    product: Optional[Path] = None
    # Optional list of project folders when one package serves several related projects.
    products: Tuple[Path, ...] = ()
    version: Optional[int] = None  # version-pinned operations require a host grant for this companion
    # Outputs only some ways of running it give (a slot whose one engine also returns a high poly): kept when made.
    extra_outputs: List[str] = field(default_factory=list)
    # What the results are for a thing: output name → the role of a file in its package (packages.py). An output it
    # does not name is a report and is not offered.
    roles: Dict[str, str] = field(default_factory=dict)
    ai: bool = False      # a neural network makes the result: the mark stays on everything made of it
    # Input suggestions for the card and the operations panel. Each entry is local to this operation.
    input_roles: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    input_formats: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    # A small work on one file needs no tool of its own: words of its button in the viewer, over a file of the kind its one input is named by (viewer.js).
    button: str = ""


@dataclass(frozen=True)
class AgentAction:
    """An action of a tool that an agent may do by itself: what it does and the ``fields`` it takes (name -> what it
    is); any other field is refused. ``project`` and ``author`` name the fields BuildBible fills with the agent's own
    project and name. ``check`` (state folder, payload) refuses what the screen could not send. ``view`` (answer,
    payload) makes of the screen's answer what an agent needs: a short list first, one thing in full when it is named.
    ``narrow`` says how to ask for less when the answer is still too long."""
    about: str
    fields: Mapping[str, str] = field(default_factory=dict)
    project: str = "project"
    author: str = ""
    narrow: str = ""
    check: Optional[Callable[[Optional[Path], Dict[str, Any]], None]] = None
    view: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None


@dataclass
class Tool:
    """A workbench as the owner finds it in the Studio's menu «Инструменты»: a title, a sentence about it and
    the operations it offers. A package registers one with ``register_tool``; ``product`` / ``products`` ties it
    to project folder(s) (shown for those projects only), empty/None — to every project.
    Optional ``ui_dir`` points to a directory of static files served at ``/api/workbench/ui/<id>/...``;
    ``ui_file_fn`` (relative path, state dir -> a file or None) serves files the tool keeps elsewhere (models
    downloaded into the state folder), asked before ``ui_dir``. ``listed=False``: the tool is a part of another
    tool's screen and is not shown in the menu «Инструменты» by itself. ``opens``: the page opens a file of these
    kinds by the address ``?open=<root>:<path>`` (toolview.js); ``opens_kept=False``: only files of the project itself,
    not those BuildBible keeps for it.
    ``guide`` is a markdown file that tells an agent how the tool works; ``agent_operations`` are operations of other
    places the memo names too, ``agent_actions`` — the actions open to agents (tool_guides.py)."""
    id: str
    title: str
    about: str
    operations: List[str]
    product: Optional[Path] = None
    products: Tuple[Path, ...] = ()
    ui_dir: Optional[Path] = None
    ui_entry: str = "index.html"
    ui_title: Optional[str] = None
    status_fn: Optional[Callable[[Optional[Path]], Dict[str, Any]]] = None
    action_fn: Optional[Callable[[str, Dict[str, Any], Optional[Path]], Dict[str, Any]]] = None
    ui_file_fn: Optional[Callable[[str, Optional[Path]], Optional[Path]]] = None
    listed: bool = True
    opens: Tuple[str, ...] = ()  # kinds of files its own page opens when it is asked to: model, image…
    opens_kept: bool = True
    guide: Optional[Path] = None
    agent_operations: Tuple[str, ...] = ()
    agent_actions: Dict[str, AgentAction] = field(default_factory=dict)
    # A built-in editor can replace a former service and supply binary operations on the same origin.
    replaces_services: Tuple[str, ...] = ()
    release_on_close: bool = False
    editor_router: Optional[Callable] = None
    # Card-specific file extensions, including editors without generic file menu entries.
    resource_formats: Tuple[str, ...] = ()
    # Where the tool stands in the menu and its line icon, by the names of web/tool-cards.js and web/icons.js.
    # Empty: the Studio finds a place by what the operations take and give.
    group: str = ""
    icon: str = ""
    # Actions that only read and take seconds: their last answer is kept, and a page begins with it (last_answers.py).
    kept_actions: Tuple[str, ...] = ()


OPERATIONS: Dict[str, Operation] = {}
TOOLS: Dict[str, Tool] = {}
SHARED_FILES = "studio-files"  # under this name a tool's page gets BuildBible's own files (server/tool_pages.py)
PAGE_FILES = frozenset({  # what the page of a tool may consist of
    ".html", ".js", ".mjs", ".css", ".json", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".woff2", ".woff",
    # runtimes and models that a tool's page runs in the browser itself
    ".wasm", ".task", ".tflite", ".glb",
})
RETIRED: Dict[str, str] = {}  # operations that are gone, by their titles: past jobs keep their names


_OWNER: Dict[Tuple[str, str], str] = {}  # ("operation" | "tool", id) -> the workbench module that registered it
_LOADING = threading.local()  # .module: the workbench module this thread is loading now


def _claim(kind: str, name: str) -> None:
    """A module that is being loaded takes an id; an id of another package is refused: a plugin with the id of a shipped
    tool would silently stand in its place. Modules of one package import each other, so between them there is no quarrel:
    what one registers on import may be put down to the other. Outside of loading nothing is checked."""
    module = getattr(_LOADING, "module", None)
    if module is None:
        return
    other = _OWNER.get((kind, name))
    if other is not None and other.split(".")[0] != module.split(".")[0]:
        what = "Инструмент" if kind == "tool" else "Операция"
        raise ValueError(f"{what} {name!r} уже есть (модуль {other}): выберите другой id")
    _OWNER[(kind, name)] = module


def _let_go(gone: Callable[[str], bool]) -> None:
    """Take away what modules that are no longer loaded have registered."""
    for key in [k for k, module in _OWNER.items() if gone(module)]:
        _OWNER.pop(key)
        (TOOLS if key[0] == "tool" else OPERATIONS).pop(key[1], None)


def register(operation: Operation) -> Operation:
    if not ASSET_ID.match(operation.id):
        raise ValueError(f"Bad operation id: {operation.id!r}")
    _claim("operation", operation.id)
    OPERATIONS[operation.id] = operation
    return operation


def register_tool(tool: Tool) -> Tool:
    if not ASSET_ID.match(tool.id) or tool.id.lower() == SHARED_FILES:
        raise ValueError(f"Bad tool id: {tool.id!r}")
    if not tool.title or (not tool.operations and _tool_ui_url(tool) is None):
        raise ValueError(f"Tool {tool.id} needs a title and either operations or a valid ui_dir")
    _claim("tool", tool.id)
    TOOLS[tool.id] = tool
    return tool


def _same_folder(a: Optional[Path], b: Optional[Path]) -> bool:
    if a is None or b is None:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def product_of(companion: Path) -> Optional[Path]:
    """The project folder of a companion (its ``product`` source), or None when it names none."""
    try:
        return source_path(Path(companion), "product")
    except (ValueError, OSError, KeyError):
        return None


def _owned_products(thing: Any) -> Tuple[Path, ...]:
    items: List[Path] = []
    own = getattr(thing, "product", None)
    if own is not None:
        items.append(Path(own))
    for extra in getattr(thing, "products", ()) or ():
        if extra is not None:
            p = Path(extra)
            if not any(_same_folder(p, existing) for existing in items):
                items.append(p)
    return tuple(items)


def belongs(thing: Any, product: Optional[Path]) -> bool:
    """An operation or a tool of every project, or of this one. Without a known project folder only those
    of every project."""
    owned = _owned_products(thing)
    return not owned or any(_same_folder(own, product) for own in owned)


def _tool_ui_url(tool: Tool) -> Optional[str]:
    if tool.ui_dir is None:
        return None
    entry = (tool.ui_entry or "index.html").lstrip("/")
    if not entry or ".." in Path(entry).parts:
        return None
    target = Path(tool.ui_dir).resolve() / entry
    if not target.is_file() or not is_inside(target, Path(tool.ui_dir).resolve()):
        return None
    return f"/api/workbench/ui/{tool.id}/{entry}"


def tool_ui_file(tool_id: str, rel_path: str, state_dir: Optional[Path] = None) -> Path:
    """Resolve a static UI file belonging to a registered workbench tool."""
    if not ASSET_ID.match(tool_id):
        raise ValueError(f"Bad tool id: {tool_id!r}")
    tool = TOOLS.get(tool_id)
    if tool is None or tool.ui_dir is None:
        raise FileNotFoundError(f"Tool {tool_id!r} has no UI directory")
    root = Path(tool.ui_dir).resolve()
    rel = (rel_path or tool.ui_entry or "index.html").lstrip("/")
    ui_file_fn = getattr(tool, "ui_file_fn", None)  # tools registered as plain objects have none
    if ui_file_fn is not None and ".." not in Path(rel).parts:
        other = ui_file_fn(rel, state_dir)
        if other is not None:
            if not Path(other).is_file():
                raise FileNotFoundError(f"UI file not found: {rel}")
            return Path(other)
    target = safe_resolve_path(root, rel)
    from .result_files import is_secret_component  # lazy: result_files imports the workbench side

    if not target.is_file() or any(map(is_secret_component, target.relative_to(root).parts)):
        raise FileNotFoundError(f"UI file not found: {rel}")
    return target


def owns(tool: Dict[str, Any], product: Optional[Path]) -> bool:
    """A tool described with ``every`` is a tool of this project only."""
    return any(_same_folder(Path(p), product) for p in tool["products"])


def _input_hints(op: Operation) -> Dict[str, Any]:
    return {key: {name: list(options) for name, options in table.items() if name in op.inputs or name in op.optional}
            for key, table in (("input_roles", op.input_roles), ("input_formats", op.input_formats)) if table}


def describe_tools(product: Optional[Path] = None, every: bool = False,
                   operations: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Tools of this project (``every``: of all projects, with their folders) whose operations are loaded.
    ``operations``: what ``describe_operations`` has just said, so that their readiness is not looked into twice."""
    found = []
    known = {o["id"]: o["problem"] for o in operations or []}
    for tool in TOOLS.values():
        if (not every and not belongs(tool, product)) or not getattr(tool, "listed", True):
            continue
        ops = [name for name in tool.operations if name in OPERATIONS]
        ui_url = _tool_ui_url(tool)
        if ops or ui_url:
            owned = _owned_products(tool)
            # a tool that is only its operations and can run none of them now is not ready, and the menu says why
            blocked = [] if ui_url else [known[name] if name in known else _problem(OPERATIONS[name]) for name in ops]
            found.append({
                "id": tool.id, "title": tool.title, "about": tool.about, "operations": ops,
                "product": str(owned[0]) if owned else None,
                "products": [str(p) for p in owned],
                "ui_url": ui_url,
                "ui_title": tool.ui_title,
                **({"replaces_services": list(tool.replaces_services)} if tool.replaces_services else {}),
                **({"release_on_close": True} if tool.release_on_close else {}),
                "opens": list(tool.opens),
                "opens_kept": tool.opens_kept,
                "resource_formats": list(tool.resource_formats),
                **{key: value for key, value in (("group", tool.group), ("icon", tool.icon)) if value},
                # what each operation takes and what of its results a thing gets: the screens lead from a file and
                # from a step of a thing to the tool that works with it
                "offers": [{"id": o.id, "title": o.title, "inputs": list(o.inputs), "optional": list(o.optional), "roles": dict(o.roles), **_input_hints(o)}
                           for o in map(OPERATIONS.__getitem__, ops)],
                "has_status": tool.status_fn is not None,
                "has_action": tool.action_fn is not None,
                "problem": blocked[0] if blocked and all(blocked) else None,
            })
    return found


def tool_status(tool_id: str, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return dynamic status / available providers for a registered workbench tool."""
    if not ASSET_ID.match(tool_id):
        raise ValueError(f"Bad tool id: {tool_id!r}")
    tool = TOOLS.get(tool_id)
    if tool is None:
        raise FileNotFoundError(f"Tool {tool_id!r} not found")
    if tool.status_fn is None:
        return {"tool_id": tool.id, "title": tool.title}
    return dict(tool.status_fn(state_dir))


def tool_action(
    tool_id: str,
    action: str,
    payload: Optional[Dict[str, Any]] = None,
    state_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run an owner-only synchronous helper action exposed by a registered workbench tool."""
    if not ASSET_ID.match(tool_id):
        raise ValueError(f"Bad tool id: {tool_id!r}")
    if not ACTION_ID.match(action):
        raise ValueError(f"Bad action id: {action!r}")
    tool = TOOLS.get(tool_id)
    if tool is None:
        raise FileNotFoundError(f"Tool {tool_id!r} not found")
    if tool.action_fn is None:
        raise ValueError(f"Tool {tool_id!r} does not support actions")
    return dict(tool.action_fn(action, dict(payload or {}), state_dir))


def tool_answer(tool_id: str, action: str, payload: Optional[Dict[str, Any]], state_dir: Optional[Path],
                have: Optional[str] = None, where: str = "") -> Dict[str, Any]:
    """The same for a page of the Studio, which may begin with the last answer; ``have`` — the sign of the one it has (last_answers.py).
    ``where`` — the folder of the project asked about: another project may take the name of one that was put away."""
    from . import last_answers
    tool = TOOLS.get(tool_id)
    if tool is None or action not in tool.kept_actions:
        if have is not None and tool is not None:
            raise ValueError(f"Tool {tool_id!r} does not keep the answers of {action!r}")
        return tool_action(tool_id, action, payload, state_dir)
    name = f"{action}|{where}|{json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)}"
    return last_answers.ask(state_dir, f"tool-{tool_id}", name, have, lambda: tool_action(tool_id, action, payload, state_dir))


def _refresh_editable_paths() -> None:
    """Re-scan site-packages .pth files so editable packages installed while the Studio runs are discoverable
    without restarting Python (WB-PLUG-2)."""
    import importlib
    import site
    import sys

    dirs: List[str] = []
    try:
        dirs.extend(site.getsitepackages())
    except Exception:
        pass
    try:
        user_site = site.getusersitepackages()
        if user_site:
            dirs.append(user_site)
    except Exception:
        pass
    seen = {os.path.normcase(os.path.abspath(p)) for p in sys.path if p}
    for sdir in dirs:
        sp = Path(sdir)
        if not sp.is_dir():
            continue
        for pth in sp.glob("*.pth"):
            try:
                for raw in pth.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("import "):
                        # Editable setuptools finder hooks (e.g. __editable__.*.pth)
                        if "__editable__" in pth.name:
                            try:
                                exec(line, {})
                            except Exception:
                                pass
                        continue
                    cand = (sp / line).resolve() if not Path(line).is_absolute() else Path(line).resolve()
                    norm = os.path.normcase(str(cand))
                    if cand.is_dir() and norm not in seen:
                        sys.path.append(str(cand))
                        seen.add(norm)
            except OSError:
                continue
    importlib.invalidate_caches()


def _plugins_registry_path(state_dir: Path) -> Path:
    return Path(state_dir) / "workbench" / "plugins.json"


def _registered(state_dir: Optional[Path]) -> List[Dict[str, Any]]:
    """The folders of plugins the owner has added: [{path, module, enabled}]."""
    data = _read_json(_plugins_registry_path(state_dir), None) if state_dir is not None else None
    found = []
    for entry in data.get("plugins") or [] if isinstance(data, dict) else []:
        entry = {"path": entry} if isinstance(entry, str) else entry
        if isinstance(entry, dict) and entry.get("path"):
            found.append({"path": str(entry["path"]), "module": entry.get("module"), "enabled": entry.get("enabled") is not False})
    return found


def _modules_of(folder: Path, named: Optional[str] = None) -> List[str]:
    """What a plugin folder asks to import: the module named when it was added, ``plugin.json`` or the entry points of its
    ``pyproject.toml``. A name that belongs to Python or to BuildBible is left out."""
    names: List[str] = [str(named)] if named else []
    if not names:
        meta = _read_json(folder / "plugin.json", None)
        if isinstance(meta, dict) and meta.get("module"):
            names = [str(meta["module"])]
    if not names:
        try:
            parsed = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
            names = [str(target) for target in parsed["project"]["entry-points"]["buildbible.workbench"].values()]
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            names = []
    return [name for name in (n.split(":")[0] for n in names) if _plugin_module_allowed(name)]


def _discover_registered_plugins(state_dir: Optional[Path]) -> List[str]:
    """Load module names from ``<state_dir>/workbench/plugins.json`` (local plugin folders registered natively
    without pip or Studio restart)."""
    import sys

    modules: List[str] = []
    seen = {os.path.normcase(os.path.abspath(p)) for p in sys.path if p}
    for entry in _registered(state_dir):
        folder = Path(entry["path"])
        if not entry["enabled"] or not folder.is_dir():
            continue
        resolved = folder.resolve()
        src_dir = resolved / "src"
        for add_path in ([src_dir, resolved] if src_dir.is_dir() else [resolved]):
            norm = os.path.normcase(str(add_path))
            if norm not in seen:
                sys.path.append(str(add_path))  # at the end: a plugin folder never shadows Python or BuildBible
                _PLUGIN_PATHS.append(str(add_path))
                seen.add(norm)
        modules += _modules_of(resolved, entry["module"])
    return modules


_PLUGIN_PATHS: List[str] = []  # what the folders of plugins have added to sys.path


def _drop_plugin_paths(state_dir: Optional[Path]) -> List[Path]:
    """Folders that left the list no longer answer an import: the same tool may be added anew from another place."""
    import sys

    kept = {os.path.normcase(str(root)) for e in _registered(state_dir) if e["enabled"]
            for folder in [Path(e["path"]).resolve()] for root in (folder, folder / "src")}
    gone = [p for p in _PLUGIN_PATHS if os.path.normcase(p) not in kept]
    for path in gone:
        _PLUGIN_PATHS.remove(path)
        if path in sys.path:
            sys.path.remove(path)
    return [Path(p) for p in gone]


def _plugin_module_allowed(name: str) -> bool:
    """A registered folder names its own module, never a part of Python or of BuildBible (it would be re-imported
    or reloaded in place by ``load_operations``)."""
    import sys

    top = name.split(".")[0]
    if not name or top in sys.stdlib_module_names or top in sys.builtin_module_names:
        return False
    return top != "buildbible" or name.startswith("buildbible.extensions.workbench.")


NOT_A_PLUGIN = ("В этой папке нет инструмента BuildBible. В ней должен лежать pyproject.toml с разделом "
                '[project.entry-points."buildbible.workbench"]. Как это устроено — docs/MAKE_A_TOOL.md')


def register_plugin_path(state_dir: Path, folder: Path, module: Optional[str] = None) -> Dict[str, Any]:
    """Register a local plugin directory in ``<state_dir>/workbench/plugins.json`` and load it immediately."""
    target = Path(folder).resolve()
    if not target.is_dir():
        raise ValueError(f"Нет такой папки: {target}")
    if module and not _plugin_module_allowed(str(module).split(":")[0]):
        raise ValueError(f"Модуль плагина не может быть частью Python или BuildBible: {module}")
    names = {name.split(".")[0] for name in _modules_of(target, module)}
    if not names:
        raise ValueError(NOT_A_PLUGIN)
    kept = [e for e in _registered(state_dir) if not _same_folder(Path(e["path"]), target)]
    for other in kept:  # two packages of one name: Python would load the first of them for both
        same = names & {name.split(".")[0] for name in _modules_of(Path(other["path"]), other["module"])} if Path(other["path"]).is_dir() else set()
        if same - {"buildbible"}:
            raise ValueError(f"Пакет {min(same)} уже добавлен из папки {other['path']}. Уберите её из списка или дайте пакету другое имя.")
    _write_plugins(state_dir, [*kept, {"path": str(target), "module": module, "enabled": True}])
    load_operations(state_dir, reload_modules=True)
    return {"path": str(target), "load_errors": dict(LOAD_ERRORS), "tools": describe_tools(every=True)}


def forget_plugin_path(state_dir: Path, folder: Path) -> None:
    """The owner no longer wants the tools of this folder. The folder and its files stay as they are."""
    known = _registered(state_dir)
    kept = [e for e in known if not _same_folder(Path(e["path"]), folder)]
    if len(kept) == len(known):
        raise ValueError(f"Этой папки нет среди добавленных: {folder}")
    _write_plugins(state_dir, kept)
    load_operations(state_dir, reload_modules=True)


def _write_plugins(state_dir: Path, plugins: List[Dict[str, Any]]) -> None:
    reg = _plugins_registry_path(state_dir)
    reg.parent.mkdir(parents=True, exist_ok=True)
    _write_json(reg, {"plugins": [{k: v for k, v in e.items() if v is not None} for e in plugins]})


def list_plugins(state_dir: Path) -> List[Dict[str, Any]]:
    """The added folders as the owner sees them: what tools each gave and why it gave none."""
    found = []
    for entry in _registered(state_dir):
        folder = Path(entry["path"])
        modules = _modules_of(folder, entry["module"]) if folder.is_dir() else []
        errors = [LOAD_ERRORS[m] for m in modules if m in LOAD_ERRORS]
        problem = "Папки больше нет на этом месте" if not folder.is_dir() else errors[0] if errors else "" if modules else NOT_A_PLUGIN
        found.append({"path": entry["path"], "problem": problem,
                      "tools": [{"id": t.id, "title": t.title} for (kind, name), owner in _OWNER.items()
                                if kind == "tool" and owner in modules and (t := TOOLS.get(name))]})
    return found


def _forget_plugin_files(modules: List[str], folders: List[Path]) -> None:
    """A plugin is read anew whole: reloading its named module alone would leave the files beside it as they were."""
    import sys

    tops = {name.split(".")[0] for name in modules} - {"buildbible"}
    roots = [os.path.normcase(str(f.resolve())) + os.sep for f in folders]
    for name, module in list(sys.modules.items()):
        top = name.split(".")[0]
        if top == "buildbible" or top in sys.stdlib_module_names:
            continue
        file = os.path.normcase(str(getattr(module, "__file__", None) or ""))
        if top in tops or ("site-packages" not in file and any(file.startswith(root) for root in roots)):
            sys.modules.pop(name, None)


def _forget_helpers() -> None:
    """The workbench modules lean on packages beside them (``extensions/<name>``). Reloading a module alone would leave
    it with their old code, so they are forgotten and the module imports them anew."""
    import sys

    from .. import extensions

    root, kept = extensions.__name__ + ".", f"{extensions.__name__}.workbench"
    for name in [n for n in sys.modules if n.startswith(root) and n != kept and not n.startswith(kept + ".")]:
        del sys.modules[name]
        child = name[len(root):]
        if "." not in child and hasattr(extensions, child):
            delattr(extensions, child)


def load_operations(state_dir: Optional[Path] = None, *, reload_modules: bool = False) -> Dict[str, Operation]:
    """Import the workbench modules: those shipped in ``buildbible.extensions.workbench``, those installed under
    ``buildbible.workbench`` entry points, and local plugin folders from ``workbench/plugins.json``.
    Re-scans editable ``.pth`` hooks on demand so new packages work without restarting the Studio (WB-PLUG-2)."""
    import importlib
    import pkgutil
    import sys
    from importlib.metadata import entry_points

    from ..extensions import workbench

    gone: List[Path] = []
    if reload_modules:  # the owner's «перечитать»: packages installed since the start become visible
        gone = _drop_plugin_paths(state_dir)
        _refresh_editable_paths()
        _forget_helpers()

    names = [f"{workbench.__name__}.{m.name}" for m in pkgutil.iter_modules(workbench.__path__)]
    plugins = [ep.value.split(":")[0] for ep in entry_points(group="buildbible.workbench")]
    plugins += _discover_registered_plugins(state_dir)
    ordered = list(dict.fromkeys(names + plugins))
    if reload_modules:
        _forget_plugin_files(plugins, [*gone, *(Path(e["path"]) for e in _registered(state_dir))])
        _let_go(lambda module: module not in ordered)
        for name in [n for n in LOAD_ERRORS if n not in ordered]:
            del LOAD_ERRORS[name]
    for name in ordered:
        _LOADING.module = name
        try:
            if reload_modules and name in sys.modules:
                module = importlib.reload(sys.modules[name])
            else:
                module = importlib.import_module(name)
            LOAD_ERRORS.pop(name, None)
            configure = getattr(module, "configure", None)
            if state_dir is not None and callable(configure):
                configure(Path(state_dir))
        except Exception as exc:  # an optional dependency missing must not break the rest
            LOAD_ERRORS[name] = f"{type(exc).__name__}: {exc}"
        finally:
            _LOADING.module = None
    if reload_modules:
        from . import discovery

        discovery.invalidate_provider_cache()
    return OPERATIONS


LOAD_ERRORS: Dict[str, str] = {}
_SCANNED: set = set()  # state folders whose workbench modules find_operation has loaded in this process
_SCAN_LOCK = threading.RLock()  # a second thread waits for the loading one instead of seeing a half-loaded table


def find_operation(operation: str, state_dir: Optional[Path] = None) -> Optional[Operation]:
    """An operation by id; on the first miss the workbench modules are loaded. A gate read or retaken through a
    path that never loaded them (an agent's next take, the run state right after a restart) sees the same
    operations as the Studio's own requests."""
    found = OPERATIONS.get(operation)
    if found is not None:
        return found
    ensure_loaded(state_dir)
    return OPERATIONS.get(operation)


def ensure_loaded(state_dir: Optional[Path] = None) -> None:
    """Load operations and tools once per Studio profile, including direct links."""
    if state_dir is None:  # the modules register their operations in configure(state_dir), never without one
        from .machine_lock import state_dir as default_state_dir
        state_dir = default_state_dir()
    key = str(Path(state_dir).resolve())
    with _SCAN_LOCK:
        if key not in _SCANNED:
            load_operations(state_dir)
            _SCANNED.add(key)


SLOW_CHECK = 0.3  # a readiness check slower than this asks another program: one that is off keeps us waiting for it
KEEP_SLOW = 30.0  # for so long its last answer is told at once, while the next one is being looked for
_SLOW: Dict[str, Tuple[Callable[[], Optional[str]], float, Optional[str]]] = {}
_ASKING: set = set()
_SLOW_GUARD = threading.Lock()


def _same_check(one: Callable, other: Callable) -> bool:
    """Modules register their operations again at every request: the check is a new object of the same code then."""
    code = getattr(one, "__code__", None)
    return one is other or (code is not None and code == getattr(other, "__code__", None))


def _ask_problem(operation: Operation) -> Optional[str]:
    began = time.monotonic()
    try:
        found = operation.problem()
        found = str(found)[:500] if found else None
    except Exception as exc:  # a faulty check must not hide the other operations
        found = f"не удалось проверить готовность: {type(exc).__name__}"
    now = time.monotonic()
    with _SLOW_GUARD:
        _ASKING.discard(operation.id)
        if now - began < SLOW_CHECK:
            _SLOW.pop(operation.id, None)
        else:
            _SLOW[operation.id] = (operation.problem, now, found)
    return found


def _problem(operation: Operation, fresh: bool = False) -> Optional[str]:
    """Why the operation cannot run now. The panel asks every few seconds, so the answer of a slow check is kept for a
    moment and renewed behind the reply; ``fresh`` (work is about to begin) always looks."""
    if operation.problem is None:
        return None
    with _SLOW_GUARD:
        kept = None if fresh else _SLOW.get(operation.id)
        if kept and (not _same_check(kept[0], operation.problem) or time.monotonic() - kept[1] >= KEEP_SLOW):
            kept = None
        renew = kept is not None and operation.id not in _ASKING
        if renew:
            _ASKING.add(operation.id)
    if kept is None:
        return _ask_problem(operation)
    if renew:
        threading.Thread(target=_ask_problem, args=(operation,), name=f"ready-{operation.id}", daemon=True).start()
    return kept[2]


def problem_of(name: str) -> Optional[str]:
    """Why the operation ``name`` cannot run now, for a screen of a tool that offers it among other things."""
    known = OPERATIONS.get(name)
    return _problem(known) if known else "в этой сборке BuildBible такой операции нет"


def title_of(name: Any) -> str:
    """An operation in the owner's words; one that BuildBible no longer has keeps its name in the journal."""
    known = OPERATIONS.get(str(name))
    return known.title if known else RETIRED.get(str(name), str(name or "задание"))


def describe_operation(o: Operation) -> Dict[str, Any]:
    result = {"id": o.id, "title": o.title, "inputs": o.inputs, "outputs": o.outputs,
              "params": o.params.model_json_schema(), "about": o.about, "labels": dict(o.labels),
              "derives": o.derives, "problem": _problem(o), "optional": list(o.optional), **_input_hints(o)}
    if o.extra_outputs:
        result["extra_outputs"] = list(o.extra_outputs)
    if o.roles:
        result["roles"] = dict(o.roles)
    if o.button:
        result["button"] = o.button
    if o.version is not None:
        result["version"] = o.version
    return result


def describe_operations(product: Optional[Path] = None, scoped: bool = False, *,
                        companion: Optional[Path] = None, state_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    from . import discovery
    return [describe_operation(o) for o in tuple(OPERATIONS.values())
            if (not scoped or belongs(o, product))
            and (o.version is None or discovery.permitted(companion, state_dir, o.id, o.version))]


def _check(pattern: "re.Pattern[str]", what: str, value: Any) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError(f"Bad {what}: {value!r}")
    return value


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_dir(companion: Path, asset: str) -> Path:
    return Path(companion) / "assets" / _check(ASSET_ID, "asset id", asset)


def _revision_file(companion: Path, asset: str, sha: str) -> Path:
    folder = _asset_dir(companion, asset) / "revs" / _check(SHA, "revision", sha)
    files = [p for p in folder.glob("*") if p.is_file() and p.name != "meta.json"] if folder.is_dir() else []
    if len(files) != 1:
        raise ValueError(f"No revision {sha[:12]} of asset {asset}")
    return files[0]


def revision_meta(companion: Path, asset: str, sha: str) -> Dict[str, Any]:
    """Where a revision came from: ``origin`` says the file it was copied from or the job that made it."""
    return _read_json(_asset_dir(companion, asset) / "revs" / _check(SHA, "revision", sha) / "meta.json", None) or {}


def _store_revision(companion: Path, asset: str, source: Path, name: str, origin: Dict[str, Any],
                    by: str) -> str:
    """Copy a file in as a content-addressed revision; the same content is stored once."""
    sha = sha_file(source)
    if by != "owner":
        from .owner_bin import withdrawn
        if withdrawn(companion, asset, sha, origin):
            raise ValueError("Владелец убрал эту версию в корзину. Не создавайте её повторно")
    folder = _asset_dir(companion, asset) / "revs" / sha
    if not folder.is_dir():
        tmp = folder.with_name(f".{sha}.{uuid.uuid4().hex}")
        tmp.mkdir(parents=True)
        shutil.copyfile(source, tmp / Path(name).name)
        if sha_file(tmp / Path(name).name) != sha:  # the source changed while being copied
            shutil.rmtree(tmp)
            raise ValueError(f"{name} changed while it was being copied; try again")
        _write_json(tmp / "meta.json", {"sha256": sha, "name": Path(name).name, "size": source.stat().st_size,
                                        "at": _now(), "by": by, "origin": origin})
        try:
            tmp.rename(folder)
        except OSError:  # stored meanwhile by someone else: content-addressed, so it is the same
            shutil.rmtree(tmp, ignore_errors=True)
    return sha


def _must_stand(asset: str, state: Optional[Dict[str, Any]], expected: Optional[str]) -> None:
    actual = state["sha"] if state else None
    if actual != expected:
        raise Conflict(f"Asset {asset} is at {(actual or 'nothing')[:12]}, not at {(expected or 'nothing')[:12]}; "
                       "reload and decide again")


def _before_storing(companion: Path, asset: str, expected: Optional[str]) -> None:
    """A refused file must not stay among the versions of the asset: what can be refused at once is, before it is stored."""
    _must_stand(asset, _read_json(_asset_dir(companion, asset) / "current.json", None), expected)


def _move_current(companion: Path, asset: str, expected: Optional[str], change: Callable[[Dict[str, Any]], Dict[str, Any]],
                  generation: Optional[int] = None) -> Dict[str, Any]:
    """Change ``current.json`` only if the asset is at ``expected`` (None: it must not exist yet).

    ``expected`` compares content: after A → B → undo the asset is at A again, and a preview
    made on A applies, because its input is exactly the current content. A caller that must
    not act on anything decided since it looked (A → B → undo → A is history it has not seen)
    also passes ``generation`` — the number of changes it saw (``asset_state()["generation"]``).
    """
    path = _asset_dir(companion, asset) / "current.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    result: Dict[str, Any] = {}

    def update(previous: Optional[bytes]) -> bytes:
        state = json.loads(previous) if previous else None
        _must_stand(asset, state, expected)
        seen = len(state["log"]) if state else 0
        if generation is not None and generation != seen:
            raise Conflict(f"Asset {asset} changed {seen - generation} time(s) since you looked; reload and decide again")
        result.update(change(state or {"sha": None, "stack": [], "log": []}))
        if result["sha"] != expected and not (path.parent / "revs" / str(result["sha"])).is_dir():
            raise Conflict(f"Версию {str(result['sha'])[:12]} рабочего файла «{asset}» только что убрали. Повторите ещё раз")
        return (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    atomic_update_file_cas(path, update)
    return result


def _log(state: Dict[str, Any], action: str, sha: str, by: str, job: Optional[str] = None, **more: Any) -> None:
    state["log"].append({"at": _now(), "action": action, "sha": sha, "by": by, **({"job": job} if job else {}), **more})


def _already_in_work(companion: Path, rel_path: str) -> str:
    """Files of the companion are not copied in: what to give a job instead."""
    parts = rel_path.replace("\\", "/").split("/")
    if len(parts) > 4 and parts[0] == "assets" and parts[2] == "revs" and (companion / rel_path).is_file():
        return f"Этот файл уже в работе: передавай заданию ссылку {parts[1]}@{parts[3]}"
    if len(parts) > 2 and parts[0] == "jobs":
        return f"Это результат задания {parts[1]}: оставь его через keep_output, ссылка для следующего задания будет в ответе"
    return "import_asset берёт файлы проекта. Файлы, которые уже в работе, показывает list_assets"


def copied_from(companion: Path, rel_path: str) -> Optional[str]:
    """Of which file of the project this file of ``assets/`` is a copy, as «source:path»; None for anything else."""
    parts = rel_path.replace("\\", "/").split("/")
    if len(parts) != 5 or parts[0] != "assets" or parts[2] != "revs":
        return None
    held, meta = (_read_json(Path(companion, *parts[:n], name), {}) for n, name in ((2, "current.json"), (4, "meta.json")))
    log = held.get("log") if isinstance(held, dict) else None  # it knows where the file has moved to since, the version does not
    origin = next((e["origin"] for e in reversed(log or []) if e.get("action") == "import" and e.get("sha") == parts[3] and e.get("origin")), None)
    came = (origin or (meta.get("origin") if isinstance(meta, dict) else None) or {}).get("import")
    return f"{came['source']}:{came['path']}" if isinstance(came, dict) and came.get("source") and came.get("path") else None


# Files of the companion that never change once they are there: a screen that works with assets takes such a file as one, once.
WHOLE_VERSIONS = re.compile(r"(?:packages/t-[0-9a-f]{8}|textures/materials/[A-Za-z0-9][A-Za-z0-9_.-]{0,63})/v\d+/[^/\\:]+")


# A producer must register its references before a move can be authorized. Nested
# asset imports from the same package operation share its inter-process lock.
def input_lock(companion: Path):
    return reentrant_lock(Path(companion) / "jobs" / ".inputs")


def changing_inputs(operation):
    @wraps(operation)
    def guarded(companion, *args, **kwargs):
        with input_lock(companion):
            return operation(companion, *args, **kwargs)
    return guarded


def _validated_binding(companion: Path, binding: Optional[Dict[str, Any]], *,
                       output: Optional[str] = None,
                       resolved_target: Optional[Tuple[str, str]] = None) -> Optional[Dict[str, Any]]:
    """Normalize an explicit movement or project-resource binding."""
    if binding is None:
        return None
    if isinstance(binding, dict) and binding.get("type") == "resource":
        from .resource_binding import validate_binding
        return validate_binding(Path(companion), binding, output=output, resolved_target=resolved_target)
    from ..extensions.workbench.movement_binding import validate_binding
    return validate_binding(Path(companion), binding, output=output)


def _validate_bound_media(name: str, binding: Optional[Dict[str, Any]]) -> None:
    if binding is None:
        return
    from ..extensions.workbench.movement_binding import validate_media
    validate_media(name, binding)


def _validate_resource_media(companion: Path, name: str, binding: Dict[str, Any]) -> None:
    from .resource_binding import validate_media
    validate_media(Path(companion), name, binding)


def taken_from(companion: Path, row: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], bool]:
    """The entry of the log by which the current version of an asset was copied from a file (``origin`` says which), and
    whether that is the last thing decided about the asset. The bin decides nothing here: it takes away and brings back
    versions, the current one stays what it is. The log is asked first, not the stored version: the same content may have
    come first as an upload or a result."""
    log = [e for e in row["log"] if e["action"] not in ("binned", "returned")]
    entry = next((e for e in reversed(log) if e["action"] == "import" and e["sha"] == row["sha"]), None)
    if entry is None:
        return None, False
    origin = entry.get("origin") or revision_meta(companion, row["asset"], row["sha"]).get("origin") or {}
    return {**entry, "origin": origin}, log[-1] is entry


def _moved(companion: Path, old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """Whether a file taken from ``old`` lies at ``new`` now: another folder of the same source, the same file name, and
    nothing left in the old place."""
    was, now = old.get("import"), new["import"]
    if not isinstance(was, dict) or "binding" in old or was.get("source") != now["source"] or now["source"] == "companion":
        return False
    try:
        return Path(was["path"]).name == Path(now["path"]).name and not safe_resolve_path(source_path(companion, was["source"]), was["path"]).exists()
    except (KeyError, TypeError, ValueError, OSError, InvalidPathOrIdentifierError):
        return False


def _copy_of(companion: Path, origin: Dict[str, Any], by: str, asset: str, anywhere: bool) -> Optional[Dict[str, Any]]:
    """The copy of this very file that takes its new content: the one named ``asset``, or with ``anywhere`` the one taken
    last when the name is free. A copy that was worked on is a thing of its own. One the owner has put back to an earlier
    version moves on only when the owner calls it by its name. A copy called by its name also follows its file to another
    folder."""
    if "binding" in origin:
        return None
    named = asset_exists(companion, asset)
    found = []
    for row in [asset_state(companion, asset)] if named else list_assets(companion) if anywhere else []:
        entry, last = taken_from(companion, row)
        if entry and (entry["origin"] == origin or named and _moved(companion, entry["origin"], origin)) and (last or named and by == "owner"):
            found.append((entry["at"], row))
    return max(found, key=lambda one: one[0])[1] if found else None


@changing_inputs
def import_asset(companion: Path, by: str, asset: str, source_id: str, rel_path: str,
                 task: Optional[str] = None, reuse: bool = False, *,
                 binding: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Copy a file of a registered source (the product is only read) in as an asset. A file taken before that has changed
    since becomes the next version of its own copy: asked for by the name of the copy, or, with ``reuse``, by the file
    alone. With ``reuse`` a file whose exact content is in work already is not copied again: the asset that holds it is
    returned."""
    _check(BY, "author", by)
    companion = Path(companion)
    binding = _validated_binding(companion, binding)
    rel_path = rel_path.removeprefix(f"{source_id}:")  # a file is named «source:path» on the screens
    if source_id == "companion" and WHOLE_VERSIONS.fullmatch(rel_path):
        reuse = True
    elif source_id == "companion":
        raise ValueError(_already_in_work(companion, rel_path))
    root = companion if source_id == "companion" else source_path(companion, source_id)
    try:
        path = safe_resolve_path(root, rel_path)
    except InvalidPathOrIdentifierError as exc:
        raise ValueError(str(exc)) from exc
    if not path.is_file():
        raise ValueError(f"{rel_path} is not a file in source {source_id}")
    seen = path.stat()
    if seen.st_size > IMPORT_LIMIT:
        raise ValueError(f"{rel_path} is larger than {IMPORT_LIMIT // (1 << 20)} MB")
    if task is not None:
        _check(TASK_ID, "task id", task)
    rel = path.relative_to(root.resolve()).as_posix()
    origin = {"import": {"source": source_id, "path": rel}}
    if binding is not None:
        origin["binding"] = binding
    if reuse:
        content = sha_file(path)
        for held in list_assets(companion):
            if held["sha"] != content:
                continue
            if binding is None:
                return held  # preserve the established unbound reuse behavior
            old_origin = revision_meta(companion, held["asset"], held["sha"]).get("origin") or {}
            if old_origin.get("import") == origin["import"] and old_origin.get("binding") == binding:
                return held
    if binding is not None and asset_exists(companion, asset):
        current = asset_state(companion, asset)
        old_origin = revision_meta(companion, asset, current["sha"]).get("origin") or {}
        if current["sha"] == sha_file(path) and old_origin == origin:
            return current
        raise Conflict(f"Asset {asset} already exists with different content or origin")
    was = _copy_of(companion, origin, by, asset, reuse)
    if was:
        asset = was["asset"]
        if was["sha"] == sha_file(path) and (taken_from(companion, was)[0] or {}).get("origin") == origin:
            raise Conflict(f"Этот файл уже в работе под именем «{asset}» и с тех пор не менялся")
    elif asset_exists(companion, asset):
        raise Conflict(f"Имя «{asset}» занято: под ним другой файл или копия, над которой уже поработали. Возьмите файл под другим именем")
    if binding and binding.get("type") == "resource":
        _validate_resource_media(companion, path.name, binding)
    else:
        _validate_bound_media(path.name, binding)
    sha = _store_revision(companion, asset, path, path.name, origin, by)

    def put(state: Dict[str, Any]) -> Dict[str, Any]:
        if sha != state["sha"]:  # the same content from the new place of the file is no new version
            state.update(sha=sha, stack=[*state["stack"], sha])
        _log(state, "import", sha, by, origin=origin, file=[seen.st_size, seen.st_mtime_ns])
        return state

    _move_current(companion, asset, was and was["sha"], put, was and was["generation"])
    _record(companion, by, "asset_imported", task, f"{asset} ← {source_id}:{rel}", asset=asset, sha=sha)
    return asset_state(companion, asset)


UPLOAD_STALE = 6 * 3600  # an upload folder older than this was left by a Studio that died half-way


def upload_name(name: Any) -> str:
    """The file name of an upload, without any folder; refuses names that are not one."""
    name = Path(str(name)).name
    if not name or name in (".", "..") or any(ord(c) < 32 for c in name):
        raise ValueError(f"Bad file name: {name!r}")
    return name


def new_staging(companion: Path) -> Path:
    """An empty folder in the companion for what arrives in pieces; whoever asked for it removes it.
    Folders a stopped Studio left behind are removed on the way."""
    root = Path(companion) / "jobs"
    root.mkdir(parents=True, exist_ok=True)
    for old in root.glob(".upload-*"):
        try:
            if time.time() - old.stat().st_mtime > UPLOAD_STALE:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue
    folder = root / f".upload-{uuid.uuid4().hex}"
    folder.mkdir()
    return folder


@contextmanager
def upload_staging(companion: Path) -> Iterator[Path]:
    """The same folder for one file of an upload: it is gone afterwards."""
    folder = new_staging(companion)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def asset_exists(companion: Path, asset: str) -> bool:
    return (_asset_dir(companion, asset) / "current.json").is_file()


@changing_inputs
def add_asset_file(companion: Path, by: str, asset: str, name: str, source: Path,
                   expected: Optional[str] = None, task: Optional[str] = None,
                   generation: Optional[int] = None) -> Dict[str, Any]:
    """Store a file the trusted host already holds (an upload it received into ``upload_staging``)
    as a new asset, or as the next revision of an existing one when ``expected`` is given.
    ``source`` is never a path from a request."""
    _check(BY, "author", by)
    if task is not None:
        _check(TASK_ID, "task id", task)
    name = upload_name(name)
    source = Path(source)
    if not source.is_file() or source.stat().st_size > IMPORT_LIMIT:
        raise ValueError(f"{name} is not a file up to {IMPORT_LIMIT // (1 << 20)} MB")
    if expected is not None:
        _check(SHA, "expected revision", expected)
    companion = Path(companion)
    _before_storing(companion, asset, expected)
    sha = _store_revision(companion, asset, source, name, {"upload": {"name": name}}, by)

    def put(state: Dict[str, Any]) -> Dict[str, Any]:
        state["sha"] = sha
        state["stack"].append(sha)
        _log(state, "upload", sha, by)
        return state

    _move_current(companion, asset, expected, put, generation)
    _record(companion, by, "asset_imported", task, f"{asset} ← {name}", asset=asset, sha=sha)
    return asset_state(companion, asset)


@changing_inputs
def add_asset_bytes(companion: Path, by: str, asset: str, name: str, data: bytes,
                    expected: Optional[str] = None, task: Optional[str] = None,
                    generation: Optional[int] = None) -> Dict[str, Any]:
    """Store bytes made in a workbench (a mask painted in the Studio, a file an agent produced)
    as a new asset, or as the next revision of an existing one when ``expected`` is given."""
    _check(BY, "author", by)
    if task is not None:
        _check(TASK_ID, "task id", task)
    name = upload_name(name)
    if not isinstance(data, (bytes, bytearray)) or len(data) > IMPORT_LIMIT:
        raise ValueError("Data must be bytes up to the import limit")
    if expected is not None:
        _check(SHA, "expected revision", expected)
    companion = Path(companion)
    _before_storing(companion, asset, expected)
    staging = companion / "jobs" / f".upload-{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        (staging / name).write_bytes(bytes(data))
        sha = _store_revision(companion, asset, staging / name, name, {"upload": {"name": name}}, by)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    def put(state: Dict[str, Any]) -> Dict[str, Any]:
        state["sha"] = sha
        state["stack"].append(sha)
        _log(state, "upload", sha, by)
        return state

    _move_current(companion, asset, expected, put, generation)
    _record(companion, by, "asset_imported", task, f"{asset} ← {name}", asset=asset, sha=sha)
    return asset_state(companion, asset)


# ---- Running a job: validate and record, then work in the background ----------------------------------
#
# States, all read back from the journal (there is still no stored status): ``queued`` (recorded,
# waiting for a worker or the GPU) → ``running`` → ``preview`` (done: the outputs wait to be applied) |
# ``failed`` | ``cancelled`` | ``uncertain`` (remote work lost, never retried) | ``interrupted``
# (BuildBible stopped while it ran). The first final record wins: a worker that finishes after a
# cancel changes nothing. Progress lives in ``jobs/<job>/progress.json``, not in the journal.

TERMINAL = frozenset({"preview", "failed", "cancelled", "uncertain", "interrupted"})
FINAL_KINDS = ("job_preview", "job_failed", "job_uncertain", "job_cancelled", "job_interrupted")
JOB_ID = re.compile(r"^j-[0-9a-f]{24}$")
GPU_LOCK = heavy.LOCK
NO_WAIT = "nowait.json"  # the owner's «не ждать»: the job starts in its turn whatever the memory is
CANCEL_REQUEST = "cancel.json"  # a stop asked from another BuildBible process; the worker's process acts on it
CANCEL_POLL = 0.25
MAX_WORKERS = 8
ARTIFACT_LIMIT = 50


# Called with (companion, job) after a job reached its final record, in the worker's thread; a pipeline moves on
# from here (onboarding/pipelines.py). A listener that fails is ignored: the job's record is already written.
FINISH_LISTENERS: List[Callable[[Path, str], None]] = []


class JobCancelled(Exception):
    """Raised inside an operation that notices its job was cancelled; never an error of the operation."""


@dataclass
class _Ctx:
    companion: Path
    job: str
    by: str
    task: Optional[str]
    op: Operation
    folder: Path
    cancel: threading.Event = field(default_factory=threading.Event)
    trees: List[Tree] = field(default_factory=list)
    guard: threading.Lock = field(default_factory=threading.Lock)
    done: threading.Event = field(default_factory=threading.Event)


ACTIVE: Dict[Tuple[str, str], _Ctx] = {}
_ACTIVE_GUARD = threading.Lock()
_FINAL = threading.RLock()  # final records are checked and written together
_WORKERS = threading.BoundedSemaphore(MAX_WORKERS)
_here = threading.local()


def _key(companion: Path, job: str) -> Tuple[str, str]:
    return str(Path(companion).resolve()), job


def _ctx() -> Optional[_Ctx]:
    return getattr(_here, "ctx", None)


def current_job() -> Optional[str]:
    """The id of the job whose operation is running in this thread (None outside a job)."""
    ctx = _ctx()
    return ctx.job if ctx else None


def current_companion() -> Optional[Path]:
    """The companion of the project whose job runs in this thread (None outside a job). An operation that reads the
    project itself rather than input assets (a check of all its models) finds the project through it."""
    ctx = _ctx()
    return Path(ctx.companion) if ctx else None


def started_by() -> Optional[str]:
    """Who started the job whose operation runs in this thread: ``owner`` or ``agent:<name>`` (None outside a job).
    An operation that spends the owner's money or acts for him asks it; the job's author is never a parameter."""
    ctx = _ctx()
    return ctx.by if ctx else None


def check_cancelled() -> None:
    """Call now and then in a long operation: raises ``JobCancelled`` once the job was cancelled."""
    ctx = _ctx()
    if ctx and ctx.cancel.is_set():
        raise JobCancelled()


def _update_progress(folder: Path, _must: bool = False, **change: Any) -> None:
    """Progress is a courtesy to whoever watches: on Windows the file cannot be replaced in the instant
    someone reads it, so the write is tried again, and a line that still cannot be written is dropped
    rather than failing the job. ``_must``: the change is not a courtesy (a ticket of remote work)."""
    path = folder / "progress.json"
    data = _read_json(path, None) or {"fraction": None, "text": "", "artifacts": []}
    data.update(change, at=_now())
    for attempt in range(8):
        try:
            _write_json(path, data)
            return
        except PermissionError:
            time.sleep(0.02 * (attempt + 1))
    if _must:
        _write_json(path, data)


def report_progress(fraction: Optional[float] = None, text: str = "", artifact: Optional[Path] = None) -> bool:
    """An operation tells how far it is: ``fraction`` 0..1, a short text for the owner, and optionally
    an intermediate file (inside the job's out folder) to look at while it works. False outside a job."""
    ctx = _ctx()
    if ctx is None:
        return False
    with ctx.guard:
        data = _read_json(ctx.folder / "progress.json", None) or {"fraction": None, "text": "", "artifacts": []}
        change: Dict[str, Any] = {"text": str(text)[:300]}
        if fraction is not None:
            change["fraction"] = min(1.0, max(0.0, float(fraction)))
        if artifact is not None:
            file = Path(artifact).resolve()
            out = (ctx.folder / "out").resolve()
            if not is_inside(file, out) or not file.is_file():
                raise ValueError("an intermediate file must be a file in the job's out folder")
            item = {"file": file.relative_to(ctx.folder.resolve()).as_posix(), "size": file.stat().st_size,
                    "text": str(text)[:300], "at": _now()}
            change["artifacts"] = (data.get("artifacts", []) + [item])[-ARTIFACT_LIMIT:]
        _update_progress(ctx.folder, **change)
    return True


def report_ticket(ticket: Dict[str, Any]) -> None:
    """A remote operation notes where its work can be found again, as soon as it knows. If BuildBible
    dies afterwards the job becomes ``uncertain`` with this ticket instead of a plain interruption."""
    ctx = _ctx()
    if ctx is not None:
        with ctx.guard:
            _update_progress(ctx.folder, _must=True, ticket=ticket)


@dataclass
class ProgramResult:
    code: int
    output: str
    errors: str = ""  # the end of what the program wrote to its error stream: why it failed


def run_program(argv: List[str], cwd: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
                timeout: Optional[float] = None, on_line: Optional[Callable[[str], None]] = None,
                tail: int = 64 * 1024, interact: Optional[Callable] = None) -> ProgramResult:
    """Run an external program for the current job so that cancelling the job stops its whole tree
    (Job Object on Windows, process group elsewhere). ``on_line`` sees each output line (to turn
    them into ``report_progress``). Raises ``JobCancelled`` after a cancel and ``TimeoutError``
    after ``timeout`` seconds (the tree is stopped in both cases). ``argv`` is built by the
    operation from data, never taken from a request."""
    ctx = _ctx()
    if ctx and ctx.cancel.is_set():
        raise JobCancelled()
    tree = Tree([str(a) for a in argv], str(cwd or os.getcwd()), dict(env if env is not None else os.environ))
    if ctx:
        with ctx.guard:
            ctx.trees.append(tree)
    chunks: List[str] = []
    complaints: List[str] = []

    def drain(stream, lines: bool) -> None:
        _here.ctx = ctx  # on_line may call report_progress from this reader thread
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if lines:
                chunks.append(line)
                del chunks[:-2000]
                if on_line:
                    try:
                        on_line(line)
                    except Exception:  # a faulty progress parser must not kill the program
                        pass
            else:
                complaints.append(line)
                del complaints[:-200]

    interaction_errors = []

    def read_stdout():
        _here.ctx = ctx  # an exchange may call report_progress from this reader thread too
        if interact is None:
            drain(tree.proc.stdout, True)
            return
        try:
            interact(tree.proc.stdin, tree.proc.stdout)
        except Exception as exc:
            interaction_errors.append(exc)
        finally:
            tree.proc.stdin.close()

    readers = [threading.Thread(target=read_stdout, daemon=True),
               threading.Thread(target=drain, args=(tree.proc.stderr, False), daemon=True)]
    try:
        if interact is None:
            tree.proc.stdin.close()
        for reader in readers:
            reader.start()
        deadline = None if timeout is None else time.monotonic() + timeout
        while tree.proc.poll() is None:
            if ctx and ctx.cancel.is_set():
                tree.kill()
                raise JobCancelled()
            if deadline is not None and time.monotonic() > deadline:
                tree.kill()
                raise TimeoutError(f"{Path(str(argv[0])).name} did not finish in {timeout:g} s")
            time.sleep(0.05)
        for reader in readers:
            reader.join(timeout=2)
        if interaction_errors:
            raise ValueError(f"Adapter exchange failed: {interaction_errors[0]}") from interaction_errors[0]
        return ProgramResult(tree.proc.returncode, "\n".join(chunks)[-tail:], "\n".join(complaints)[-tail:])
    finally:
        if tree.proc.poll() is None:
            tree.kill()
        tree.close()  # anything a finished program left behind goes with the job object
        if ctx:
            with ctx.guard:
                if tree in ctx.trees:
                    ctx.trees.remove(tree)


def _finish(ctx: _Ctx, kind: str, text: str, force: bool = False, **fields: Any) -> bool:
    """Write the final record unless one exists. ``force`` (uncertain only) may follow a cancel:
    work handed to another program can still be running there."""
    with _FINAL:
        status = job_state(ctx.companion, ctx.job)["status"]
        if status in TERMINAL and not (force and status in ("cancelled", "interrupted")):
            return False
        _record(ctx.companion, ctx.by, kind, ctx.task, text[:2000], ref=ctx.job, **fields)
        return True


def _needs(op: Operation, params: BaseModel) -> Optional[heavy.Needs]:
    """What the job takes if it is heavy, else None."""
    found = op.needs(params) if op.needs else (heavy.Needs() if op.gpu else None)
    return replace(found, model=op.id) if found is not None and not found.model else found


def keep_model() -> bool:
    """An operation asks before it unloads the model of a program that stays running: True when the next heavy job
    works with the same model, so it is left loaded."""
    ctx = _ctx()
    return ctx is not None and heavy.keep_model(ctx.job)


def _execute(ctx: _Ctx, checked: BaseModel, files: Dict[str, Path], needs: Optional[heavy.Needs] = None) -> None:
    """The work of one job in the current thread. Never raises: every outcome is a journal record."""
    op, folder, companion, job = ctx.op, ctx.folder, ctx.companion, ctx.job
    turn: Optional[heavy.Pass] = None
    workers, slot, worked = _WORKERS, False, False  # a place is given back where it was taken
    _here.ctx = ctx
    threading.Thread(target=_watch_cancel_request, args=(ctx,), name=f"job-{job}-cancel", daemon=True).start()
    try:
        if needs is not None:  # before a worker's place: heavy jobs that wait do not hold up the light ones
            turn = heavy.enter(job, op.title, f"{op.id}/{needs.model}", needs, cancelled=ctx.cancel.is_set,
                               nowait=(folder / NO_WAIT).is_file,
                               say=lambda what, words: _update_progress(folder, text=words, waiting=what))
            _update_progress(folder, text="", waiting=None)
        while not slot:  # a bounded number of workers; the rest stay queued
            slot = workers.acquire(timeout=0.1)
            if not slot and ctx.cancel.is_set():
                raise JobCancelled()
        with _FINAL:
            if ctx.cancel.is_set() or job_state(companion, job)["status"] in TERMINAL:
                raise JobCancelled()
            _record(companion, ctx.by, "job_running", ctx.task, f"{op.title}: работает", ref=job,
                    operation=op.id, pid=os.getpid())
        out, given = folder / "out", folder / "in"
        copies = {}
        pinned = (_read_json(folder / "manifest.json", {}) or {}).get("inputs", {})
        for name, file in files.items():  # copies: a faulty operation cannot damage stored revisions
            (given / name).mkdir(parents=True, exist_ok=True)
            copies[name] = Path(shutil.copy2(file, given / name / file.name))
            expected = pinned.get(name, {}).get("sha") if isinstance(pinned.get(name), dict) else None
            if expected and sha_file(copies[name]) != expected:
                raise ValueError(f"Input {name} changed after its revision was pinned; choose it again")
        produced = op.run(copies, checked, out)
        outputs = {}
        for name, file in produced.items():
            file = Path(file).resolve()
            if not is_inside(file, out.resolve()) or not file.is_file():
                raise ValueError(f"output {name} is not a file in the job folder")
            outputs[name] = {"file": file.relative_to(folder.resolve()).as_posix(), "sha": sha_file(file),
                             "size": file.stat().st_size}
        if ctx.cancel.is_set():
            raise JobCancelled()
        worked = True
        _finish(ctx, "job_preview", f"{op.title}: " + ", ".join(outputs), outputs=outputs)
    except JobCancelled:
        _finish(ctx, "job_cancelled", f"{op.title}: остановлено")
    except LockCancelled:  # cancelled while it waited for its turn or for memory
        _finish(ctx, "job_cancelled", f"{op.title}: остановлено до начала работы")
    except RemoteUncertain as exc:
        _finish(ctx, "job_uncertain", f"{op.title}: {exc}", force=True, ticket=exc.ticket)
    except Exception as exc:  # any failure of an extension is reported on the job, never hidden
        if ctx.cancel.is_set():
            _finish(ctx, "job_cancelled", f"{op.title}: остановлено")
        else:
            _finish(ctx, "job_failed", f"{op.title}: {exc}")
    finally:
        ctx.done.set()
        _here.ctx = None
        with ctx.guard:
            trees, ctx.trees = list(ctx.trees), []
        for tree in trees:
            tree.kill()
            tree.close()
        try:
            if turn:
                turn.close(worked)
        finally:  # whatever happened to the turn, the job is over: its place is free and it is not among those at work
            if slot:
                workers.release()
            with _ACTIVE_GUARD:
                ACTIVE.pop(_key(companion, job), None)
        for listener in list(FINISH_LISTENERS):
            try:
                listener(companion, job)
            except Exception:  # noqa: BLE001 - the job is finished whatever a listener does
                pass


JOB_INPUT = "job:"
PACKAGE_INPUT = "pack:"
CARD_INPUT = "card:"


def job_output_file(companion: Path, ref: str) -> Tuple[Path, Dict[str, str]]:
    """``job:<job>/<output>@<sha256>`` — an output of a finished job as an input, pinned by its content: the file
    must still be what the job made. Nothing is copied or kept; the manifest says which job and output it was."""
    body, _, sha = ref[len(JOB_INPUT):].partition("@")
    job, _, output = body.partition("/")
    _check(JOB_ID, "job id", job)
    _check(SHA, "revision", sha)
    state = job_state(companion, job)
    made = (state.get("outputs") or {}).get(output)
    if state["status"] != "preview" or not made:
        raise ValueError(f"У задания {job} нет готового выхода {output}")
    file = Path(companion) / "jobs" / job / made["file"]
    if made.get("sha") != sha or not file.is_file() or sha_file(file) != sha:
        raise ValueError(f"Выход {output} задания {job} не тот, что был сделан")
    return file, {"job": job, "output": output, "sha": sha}


def start_job(companion: Path, by: str, operation: str, inputs: Dict[str, str], params: Dict[str, Any],
              key: Optional[str] = None, task: Optional[str] = None, background: bool = False, *,
              state_dir: Optional[Path] = None, version: Optional[int] = None,
              origin: Optional[Dict[str, str]] = None,
              binding: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Validate and record an operation on exact revisions; its outputs are kept as a preview.

    ``inputs`` maps the operation's input names to ``asset@sha256``, ``job:<job>/<output>@<sha256>``, a file of a
    thing's package, ``pack:<thing>@<version>/<file>``, or an exact project dossier source, ``card:<id>/<sha256>/<hex16>``. With a ``key`` the same
    request returns the same job instead of running again (a lost reply is safe to repeat).

    With ``background=True`` (the Studio and agents) the job is only recorded (``queued``) and a
    worker runs it: the call returns at once, progress is read with ``job_state``, ``cancel_job``
    stops it. The default runs it to the end in the calling thread (scripts, tests).
    ``origin`` names what started it (a pipeline run and its step, the thing it is made for), kept in the manifest.
    """
    _check(BY, "author", by)
    companion = Path(companion)
    from . import discovery
    entry = (discovery.registry(state_dir).get(operation) if operation.startswith("local.")
             else discovery.catalog().get(operation))
    if entry:
        if not discovery.permitted(companion, state_dir, operation, entry["version"]):
            raise ValueError("Capability unavailable for this project or host")
        if entry.get("distribution") and version is None:
            raise ValueError("Передайте version из описания операции.")
        if version is not None and version != entry["version"]:
            raise Conflict("Версия операции изменилась. Откройте актуальное описание.")
        op = discovery.selected_operation(entry)
    else:
        op = find_operation(operation, state_dir)
        if op and (op.version is not None or version is not None):
            raise ValueError("Capability unavailable for this project or host")
    if not op:
        raise ValueError(f"Unknown operation: {operation}")
    if origin is not None:
        if not isinstance(origin, dict):
            raise ValueError("Origin must be an object")
        origin = dict(origin)
    target = (origin or {}).get("thing")
    resolved_origin = None
    if isinstance(target, str):
        from . import dossier_resources
        technical, resource_id = dossier_resources.resolve_target(companion, target)
        if origin.get("resource_id") is not None and origin["resource_id"] != resource_id:
            raise ValueError("Origin points to a different project resource")
        origin["thing"] = target = technical
        origin["resource_id"] = resource_id
        resolved_origin = (technical, resource_id)
    elif target is not None:
        raise ValueError("Укажи ID ресурса проекта")
    binding = _validated_binding(companion, binding, resolved_target=resolved_origin)
    resource_bindings: Dict[str, Dict[str, Any]] = {}
    if binding is not None:
        outputs = set(op.outputs) | set(op.extra_outputs)
        if not binding.get("output"):
            if len(outputs) != 1:
                raise ValueError("Укажите один выход операции для привязки")
            binding = {**binding, "output": next(iter(outputs))}
        if binding["output"] not in outputs:
            raise ValueError(f"Operation {operation} has no output {binding['output']}")
    loose_card = isinstance(target, str) and target.startswith("d-")
    if loose_card:
        from .dossier_resources import require_unstarted
        require_unstarted(companion, target)
    if isinstance(target, str):
        # A job launched from a thing's card carries the operation's declared per-output roles.
        # Unknown/inapplicable roles simply remain ordinary outputs for compatibility.
        from .resource_binding import bindings_for_thing
        resource_bindings = bindings_for_thing(
            companion, origin["thing"], op.roles or {},
            resolved_target=(origin["thing"], origin["resource_id"]))
        if binding is not None:
            resource_bindings.pop(binding.get("output"), None)
    if _owned_products(op):
        here = product_of(companion)
        if (entry or here is not None) and not belongs(op, here):
            raise ValueError(f"Операция {operation} принадлежит другому проекту ({op.product})")
    if task is not None:
        _check(TASK_ID, "task id", task)
    if not set(op.inputs) <= set(inputs) <= set(op.inputs) | set(op.optional):
        extra = f" (may also take {op.optional})" if op.optional else ""
        raise ValueError(f"{operation} needs inputs {op.inputs}{extra}, got {sorted(inputs)}")
    try:
        checked = op.params(**params)
    except ValidationError as exc:
        raise ValueError(f"Bad parameters for {operation}: {exc.errors()[0]['msg']}") from exc
    # Pin every input and register the job in the same critical section as the owner's bin.
    # Do not keep the lock while the operation itself runs.
    with input_lock(companion):
        files, pinned = {}, {}
        for name, ref in inputs.items():
            if str(ref).startswith(JOB_INPUT):
                files[name], pinned[name] = job_output_file(companion, str(ref))
                continue
            if str(ref).startswith(PACKAGE_INPUT):
                from . import packages  # lazy: packages are built on jobs
                files[name], pinned[name] = packages.input_file(companion, str(ref))
                continue
            if str(ref).startswith(CARD_INPUT):
                from . import dossier_resources
                files[name], source = dossier_resources.input_file(companion, str(ref))
                if (not isinstance(source, dict) or source.get("ref") != str(ref) or
                        not all(isinstance(source.get(key), str) and source[key]
                                for key in ("card", "resource_id", "file", "role", "sha", "path")) or
                        not re.fullmatch(r"(?:t-[0-9a-f]{8}|d-[0-9a-f]{24})", source.get("card", "")) or
                        not re.fullmatch(r"r-[0-9a-f]{32}", source.get("resource_id", "")) or
                        not re.fullmatch(r"[0-9a-f]{64}", source.get("sha", "")) or
                        Path(source["path"]).is_absolute() or
                        any(part in ("", ".", "..") for part in source["path"].replace("\\", "/").split("/")) or
                        Path(source["path"]).name != source["file"]):
                    raise ValueError("Project source did not return a complete pinned identity")
                allowed_roles = op.input_roles.get(name, ())
                if source["role"] not in allowed_roles:
                    raise ValueError(f"Operation {operation} does not accept project role {source['role']} for {name}")
                allowed_formats = op.input_formats.get(name, ())
                if allowed_formats and Path(source["file"]).suffix.lower().removeprefix(".") not in allowed_formats:
                    raise ValueError(f"Operation {operation} does not accept this project file format for {name}")
                pinned[name] = {key: source[key] for key in ("card", "resource_id", "file", "role", "sha", "ref", "path")}
                continue
            asset, _, sha = str(ref).partition("@")
            files[name] = _revision_file(companion, asset, sha)
            pinned[name] = {"asset": asset, "sha": sha}
        # A caller may launch from the general workbench after selecting only
        # files of one accepted package. That exact, same-version provenance is
        # enough to link declared outputs; mixed or stale inputs are not.
        if not resource_bindings and binding is None and not (isinstance(origin, dict) and origin.get("thing")):
            from .resource_binding import thing_from_current_package_inputs, bindings_for_thing
            inferred = thing_from_current_package_inputs(companion, pinned)
            if inferred is not None:
                thing_id, base = inferred
                from . import dossier_resources
                resolved = dossier_resources.resolve_target(companion, thing_id)
                resource_bindings = bindings_for_thing(companion, thing_id, op.roles or {}, resolved_target=resolved)
                for link in resource_bindings.values():
                    link["base"] = base
        # The editor may still be open on an earlier package. Never attribute that
        # input to a newer acceptance just because the user launched the job later.
        if resource_bindings and isinstance(origin, dict) and isinstance(origin.get("thing"), str):
            versions = {int(source["package"].partition("@")[2]) for source in pinned.values()
                        if source.get("package", "").startswith(origin["thing"] + "@")}
            for link in resource_bindings.values():
                other = versions - {link["base"]}
                if other:
                    link["base"] = min(other)
        needs = _needs(op, checked)
        never = heavy.never_fits(needs) if needs is not None else None
        if never:
            raise ValueError(f"{op.title}: {never}. На этом компьютере задание не запустить.")
        request = {"operation": operation, "inputs": pinned, "params": checked.model_dump(mode="json")}
        if op.version is not None:
            request["version"] = op.version
        if binding is not None:
            request["binding"] = binding
        # A retry keeps the original package base, even after an owner decision.
        if origin and origin.get("thing"):
            request["thing"] = origin["thing"]
            request["resource_id"] = origin["resource_id"]
        if key is not None:
            digest = hashlib.sha256(json.dumps({**request, "key": key}, sort_keys=True).encode()).hexdigest()
            job = "j-" + digest[:24]
        else:
            job = "j-" + uuid.uuid4().hex[:24]
        folder = Path(companion) / "jobs" / job
        try:
            folder.mkdir(parents=True)
        except FileExistsError:
            recover_jobs(companion)
            return job_state(companion, job)  # the same request was already made; it is never run again
        if resource_bindings:
            request["resource_bindings"] = resource_bindings
        # A job can produce a role-bound candidate and ordinary supporting files together.
        # Keep their provenance independently. Only a declared role can create a candidate.
        if target and (binding is None or binding.get("type") == "resource"):
            request["source_card"] = {"id": target, "resource_id": origin["resource_id"],
                                      "roles": dict(op.roles or {})}
        elif binding is None and pinned and not target:
            source_cards = {v.get("card") for v in pinned.values()}
            if len(source_cards) == 1 and None not in source_cards:
                source_card_id = next(iter(source_cards))
                source_card = next(v for v in pinned.values() if v.get("card") == source_card_id)
                request["source_card"] = {"id": source_card_id, "resource_id": source_card["resource_id"],
                                          "roles": dict(op.roles or {})}
        _write_json(folder / "manifest.json", {"id": job, **request, "by": by, "task": task, "key": key, "at": _now(),
                                               "gpu": needs is not None, "remote": op.remote, "derives": op.derives,
                                               **({"origin": dict(origin)} if origin else {})})
        (folder / "out").mkdir()
        # who works on it, written before the job shows as queued: a restart finds a dead owner here
        _write_json(folder / "worker.json", {"pid": os.getpid(), "at": _now()})
        ctx = _Ctx(companion, job, by, task, op, folder)
        with _ACTIVE_GUARD:
            ACTIVE[_key(companion, job)] = ctx
        _record(companion, by, "job_started", task, f"{op.title}: " + ", ".join(f"{n}={r}" for n, r in inputs.items()),
                ref=job, operation=operation)
    if background:
        threading.Thread(target=_execute, args=(ctx, checked, files, needs), name=f"job-{job}", daemon=True).start()
    else:
        _execute(ctx, checked, files, needs)
    return job_state(companion, job)


def _kill_trees(ctx: _Ctx) -> bool:
    with ctx.guard:
        trees = list(ctx.trees)
    return all(tree.kill() for tree in trees)


def _cancel_here(ctx: _Ctx, by: str) -> None:
    """Stop a job of THIS process: its programs end with their whole trees and the receipt is written."""
    who = "владельцем" if by == "owner" else "агентом " + by.removeprefix("agent:")
    with _FINAL:  # the worker's own "stopped" record waits here, so this receipt is the one that stays
        ctx.cancel.set()
        stopped = _kill_trees(ctx)
        text = f"{ctx.op.title}: остановлено {who}" + (
            "" if stopped else "; программа не отозвалась, проверьте её вручную")
        if ctx.op.remote:
            text += "; внешняя работа могла уже уйти и продолжаться там"
        ctx.by = by
        _finish(ctx, "job_cancelled", text, stopped=stopped)


def _watch_cancel_request(ctx: _Ctx) -> None:
    """While the job lives, look for a stop asked by another BuildBible process (the Studio stopping an
    agent's job that runs in the agent's MCP process). The flag holds only who asked."""
    flag = ctx.folder / CANCEL_REQUEST
    while not ctx.done.wait(CANCEL_POLL):
        if flag.is_file():
            if ctx.cancel.is_set():
                return
            asked = (_read_json(flag, None) or {}).get("by")
            _cancel_here(ctx, asked if isinstance(asked, str) and BY.match(asked) else "owner")
            return


def cancel_job(companion: Path, by: str, job: str, wait: float = 3.0) -> Dict[str, Any]:
    """Stop a queued or running job: its programs end with their whole trees, the state becomes
    ``cancelled`` and the receipt says so. A finished job is a conflict, not a silent no-op.

    A job of another live BuildBible process (an agent's MCP server) gets a stop request in its folder;
    that process stops it within a fraction of a second. Up to ``wait`` seconds are given for the receipt;
    the answer carries ``cancel_requested`` when it has not come yet."""
    _check(BY, "author", by)
    companion = Path(companion)
    state = job_state(companion, job)
    if state["status"] not in ("queued", "running"):
        raise Conflict(f"Job {job} is already {state['status']}")
    with _ACTIVE_GUARD:
        ctx = ACTIVE.get(_key(companion, job))
    if ctx is not None:
        _cancel_here(ctx, by)
        return job_state(companion, job)
    recover_jobs(companion)
    state = job_state(companion, job)
    if state["status"] in TERMINAL:
        raise Conflict(f"Job {job} is {state['status']}: its worker is gone")
    _write_json(companion / "jobs" / job / CANCEL_REQUEST, {"by": by, "at": _now()})
    deadline = time.monotonic() + max(0.0, wait)
    while time.monotonic() < deadline:
        state = job_state(companion, job)
        if state["status"] in TERMINAL:
            return state
        time.sleep(0.1)
    return {**job_state(companion, job), "cancel_requested": True}


def hurry_job(companion: Path, by: str, job: str) -> Dict[str, Any]:
    """The owner's «не ждать»: a job that waits for free memory starts in its turn anyway. The rule about a busy
    computer is his, so nobody else can lift it."""
    if by != "owner":
        raise ValueError("Не ждать памяти решает только владелец")
    state = job_state(companion, job)
    if state["status"] != "queued":
        raise Conflict(f"Задание уже не ждёт: {state['status']}")
    _write_json(Path(companion) / "jobs" / job / NO_WAIT, {"by": by, "at": _now()})
    return job_state(companion, job)


def _lost(companion: Path, job: str, manifest: Dict[str, Any], status: str, reason: str) -> None:
    """A worker is gone: say so in the journal. Remote work that had started is ``uncertain``
    (it may still run there; nobody retries it), everything else is ``interrupted``."""
    progress = _read_json(Path(companion) / "jobs" / job / "progress.json", None) or {}
    by = manifest.get("by", "owner")
    name = manifest.get("operation", job)
    title = title_of(name)
    with _FINAL:
        if job_state(companion, job)["status"] in TERMINAL:
            return
        if manifest.get("remote") and status == "running":
            _record(companion, by, "job_uncertain", manifest.get("task"),
                    f"{title}: {reason}; работа могла уйти во внешнюю программу и идти там", ref=job,
                    ticket=progress.get("ticket") or {})
        else:
            _record(companion, by, "job_interrupted", manifest.get("task"), f"{title}: {reason}", ref=job,
                    was=status)


def recover_jobs(companion: Path, reason: str = "BuildBible остановился, пока задание шло") -> List[str]:
    """Jobs left ``queued``/``running`` by a process that is gone become ``interrupted`` (with the
    time) — never "running" forever. Nothing is started again. Safe to call at any time."""
    companion = Path(companion)
    root = companion / "jobs"
    if not root.is_dir():
        return []
    lost = []
    for job, status in open_jobs(companion).items():
        if worker_alive(companion, job):
            continue
        manifest = _read_json(root / job / "manifest.json", None)
        if manifest is None:
            continue
        _lost(companion, job, manifest, status, f"{reason} ({_now()})")
        lost.append(job)
    return lost


def open_jobs(companion: Path, events: Optional[List[Dict[str, Any]]] = None) -> Dict[str, str]:
    """Jobs the journal still shows as ``queued`` or ``running`` (job id -> status), oldest first."""
    found: Dict[str, str] = {}
    for e in read_events(Path(companion)) if events is None else events:
        job = e.get("ref")
        if not (isinstance(job, str) and JOB_ID.match(job)):
            continue
        kind = e["kind"]
        if kind == "job_started":
            found[job] = "queued"
        elif kind == "job_running" and job in found:
            found[job] = "running"
        elif kind in FINAL_KINDS:
            found.pop(job, None)
    return found


def worker_alive(companion: Path, job: str, *, started_by: Optional[float] = None) -> bool:
    """True while some BuildBible process works on the job: this one, or another live one."""
    with _ACTIVE_GUARD:
        if _key(Path(companion), job) in ACTIVE:
            return True
    worker = _read_json(Path(companion) / "jobs" / job / "worker.json", None) or {}
    pid = worker.get("pid")
    return isinstance(pid, int) and pid != os.getpid() and pid_alive(pid, started_by=started_by)


def shutdown_jobs(reason: str = "Студия остановлена") -> None:
    """Studio shutdown: stop the trees of running jobs and say so in the journal."""
    with _ACTIVE_GUARD:
        running = list(ACTIVE.values())
    for ctx in running:
        ctx.cancel.set()
        _kill_trees(ctx)
        manifest = _read_json(ctx.folder / "manifest.json", None)
        status = job_state(ctx.companion, ctx.job)["status"]
        if status in ("queued", "running") and manifest:
            _lost(ctx.companion, ctx.job, manifest, status, f"{reason} ({_now()})")


def job_state(companion: Path, job: str) -> Dict[str, Any]:
    """Manifest plus what the journal says about the job: queued, running, preview (done), failed,
    cancelled, uncertain, interrupted; applied where. ``progress`` is the last report of the operation."""
    return job_from(companion, job, read_events(Path(companion)))


def job_states(companion: Path, ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Several jobs from one reading of the journal (a screen that shows many takes polls this)."""
    events = read_events(Path(companion))
    found = {}
    for job in ids:
        try:
            found[job] = job_from(companion, job, events)
        except ValueError:
            pass
    return found


def job_from(companion: Path, job: str, events: List[Dict[str, Any]],
             manifest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``job_state`` from a journal (and a manifest) that is read already."""
    folder = Path(companion) / "jobs" / _check(JOB_ID, "job id", job)
    if manifest is None:
        manifest = _read_json(folder / "manifest.json", None)
    if manifest is None:
        raise ValueError(f"No job {job}")
    state: Dict[str, Any] = {**manifest, "status": "queued", "outputs": {}, "error": None, "applied": [],
                             "receipt": None}
    for e in events:
        if e.get("ref") != job:
            continue
        kind = e["kind"]
        if kind == "job_running":
            state.update(status="running", started_at=e["at"])
        elif kind == "job_preview":
            state.update(status="preview", outputs=e.get("outputs", {}))
        elif kind == "job_uncertain":
            state.update(status="uncertain", error=e["text"], ticket=e.get("ticket"))
        elif kind == "job_failed":
            state.update(status="failed", error=e["text"])
        elif kind == "job_cancelled":
            state.update(status="cancelled", error=None)
        elif kind == "job_interrupted":
            state.update(status="interrupted", error=e["text"])
        elif kind == "asset_applied":
            state["applied"].append({"asset": e.get("asset"), "sha": e.get("sha"), "by": e["by"], "at": e["at"]})
        if kind in FINAL_KINDS:
            state["receipt"] = {"status": state["status"], "at": e["at"], "by": e["by"], "text": e["text"]}
    state["finished"] = state["status"] in TERMINAL
    state["operation_title"] = title_of(state.get("operation"))
    state["progress"] = _read_json(folder / "progress.json", None)
    return state


@changing_inputs
def apply(companion: Path, by: str, job: str, output: str, asset: str, expected: str,
          task: Optional[str] = None, generation: Optional[int] = None) -> Dict[str, Any]:
    """Make a job output the asset's current revision, if the asset is still at ``expected``."""
    _check(BY, "author", by)
    _check(SHA, "expected revision", expected)
    companion = Path(companion)
    state = job_state(companion, job)
    if state["status"] != "preview" or output not in state["outputs"]:
        raise ValueError(f"Job {job} has no output {output} to apply")
    produced = state["outputs"][output]
    file = Path(companion) / "jobs" / job / produced["file"]
    if sha_file(file) != produced["sha"]:
        raise ValueError(f"Output {output} of job {job} changed after the preview; run the job again")
    sha = _store_revision(companion, asset, file, file.name, {"job": job, "output": output}, by)

    def move(current: Dict[str, Any]) -> Dict[str, Any]:
        current["sha"] = sha
        current["stack"].append(sha)
        _log(current, "apply", sha, by, job)
        return current

    _move_current(companion, asset, expected, move, generation)
    _record(companion, by, "asset_applied", task or state.get("task"), f"{asset}: {expected[:12]} → {sha[:12]}",
            ref=job, asset=asset, sha=sha, previous=expected)
    return asset_state(companion, asset)


@changing_inputs
def keep_output(companion: Path, by: str, job: str, output: str, asset: str,
                task: Optional[str] = None, *, any_operation: bool = False,
                binding: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Keep an output of a finished job that makes new files (``derives``) as a new asset of the project:
    a face profile becomes the input of the next job, a track stays with the project's work files.
    Nothing existing is replaced: the asset must not exist yet. ``any_operation`` keeps an output of an
    operation that changes an asset too: an approved take of a pipeline is a new asset whatever made it."""
    _check(BY, "author", by)
    if task is not None:
        _check(TASK_ID, "task id", task)
    companion = Path(companion)
    state = job_state(companion, job)
    op = OPERATIONS.get(state.get("operation"))
    if not any_operation and not state.get("derives", op.derives if op else True):
        raise ValueError(f"Job {job} changes an asset; its output is applied, not kept as a new one")
    if state["status"] != "preview" or output not in state["outputs"]:
        raise ValueError(f"Job {job} has no output {output} to keep")
    auto_binding = (state.get("resource_bindings") or {}).get(output)
    explicit_binding = state.get("binding")
    inherited = auto_binding or explicit_binding
    automatic = binding is None and auto_binding is not None
    if binding is None and isinstance(inherited, dict) and inherited.get("output") == output:
        binding = inherited
    inherited_used = binding is inherited and isinstance(inherited, dict)
    legacy_inherited = inherited_used and inherited.get("type") == "resource" and not inherited.get("resource_id")
    # A retry of a successful keep is idempotent even if the package base advanced afterwards.
    # This path only returns the already-published exact origin; it cannot rebind or write anything.
    if isinstance(binding, dict) and binding.get("type") == "resource" and asset_exists(companion, asset):
        produced = state["outputs"][output]
        expected_origin = {"job": job, "output": output, "binding": binding}
        if binding.get("resource_id"):
            expected_origin["resource_id"] = binding["resource_id"]
        current = asset_state(companion, asset)
        old_origin = revision_meta(companion, asset, current["sha"]).get("origin") or {}
        file = companion / "jobs" / job / produced["file"]
        if current["sha"] == produced["sha"] and old_origin == expected_origin and sha_file(file) == produced["sha"]:
            return current
    if automatic:
        from .resource_binding import validate_binding
        checked_binding = validate_binding(companion, binding, output=output, check_base=False)
        # A keep from a pre-resource-id job must retain its original published origin on retry.
        binding = ({key: value for key, value in checked_binding.items() if key != "resource_id"}
                   if legacy_inherited else checked_binding)
    else:
        checked_binding = _validated_binding(companion, binding, output=output) if binding is not None else None
        binding = ({key: value for key, value in checked_binding.items() if key != "resource_id"}
                   if legacy_inherited and checked_binding is not None else checked_binding)
    if isinstance(inherited, dict) and binding is not None and binding != inherited:
        extra_view = (inherited.get("type") != "resource" and binding.get("type") != "resource"
                      and inherited.get("output") != output and binding["role"] in ("view", "evidence")
                      and all(binding[k] == inherited[k] for k in ("code", "stage")))
        if not extra_view:
            raise Conflict("A kept output cannot replace the binding recorded on its job")
    produced = state["outputs"][output]
    file = companion / "jobs" / job / produced["file"]
    if sha_file(file) != produced["sha"]:
        raise ValueError(f"Output {output} of job {job} changed after it was made; run the job again")
    resource_warning = None
    if binding and binding.get("type") == "resource":
        try:
            _validate_resource_media(companion, file.name, binding)
        except ValueError as exc:
            if not automatic:
                raise
            resource_warning = {"type": "resource_role_mismatch", "thing": binding["thing"],
                                "resource_id": binding.get("resource_id"),
                                "role": binding["role"], "base": binding["base"],
                                "message": str(exc)[:500]}
            binding = None
    else:
        _validate_bound_media(file.name, binding)
    origin = {"job": job, "output": output}
    if not binding and state.get("source_card") and not resource_warning:
        card = state["source_card"]
        if card.get("resource_id"):
            origin["resource_id"] = card["resource_id"]
        origin["source_card"] = {"id": card["id"], "role": card["roles"].get(output),
                                 "refs": sorted({f["ref"] for f in state["inputs"].values()
                                                 if f.get("card") == card["id"]})}
    if binding is not None:
        origin["binding"] = binding
        if binding.get("resource_id"):
            origin["resource_id"] = binding["resource_id"]
    if resource_warning is not None:
        origin["resource_binding_warning"] = resource_warning
    if (binding is not None or resource_warning is not None or "source_card" in origin) and asset_exists(companion, asset):
        current = asset_state(companion, asset)
        old_origin = revision_meta(companion, asset, current["sha"]).get("origin") or {}
        if current["sha"] == produced["sha"] and old_origin == origin:
            return {**current, "resource_warning": resource_warning} if resource_warning is not None else current
        raise Conflict(f"Asset {asset} already exists with different content or origin")
    sha = _store_revision(companion, asset, file, file.name, origin, by)

    def create(current: Dict[str, Any]) -> Dict[str, Any]:
        current.update(sha=sha, stack=[sha])
        _log(current, "keep", sha, by, job)
        return current

    _move_current(companion, asset, None, create)
    _record(companion, by, "asset_imported", task or state.get("task"), f"{asset} ← {job}:{output}",
            ref=job, asset=asset, sha=sha)
    kept = asset_state(companion, asset)
    return {**kept, "resource_warning": resource_warning} if resource_warning is not None else kept


@changing_inputs
def undo(companion: Path, by: str, asset: str, expected: str, task: Optional[str] = None,
         generation: Optional[int] = None) -> Dict[str, Any]:
    """Return the asset to the revision before the last apply; the undone revision stays stored."""
    _check(BY, "author", by)
    _check(SHA, "expected revision", expected)
    companion = Path(companion)

    def back(current: Dict[str, Any]) -> Dict[str, Any]:
        if len(current["stack"]) < 2:
            raise Conflict(f"Asset {asset} has nothing to undo")
        current["stack"].pop()
        current["sha"] = current["stack"][-1]
        _log(current, "undo", current["sha"], by)
        return current

    after = _move_current(companion, asset, expected, back, generation)
    _record(companion, by, "asset_undone", task, f"{asset}: {expected[:12]} → {after['sha'][:12]}",
            asset=asset, sha=after["sha"], previous=expected)
    return asset_state(companion, asset)


def asset_state(companion: Path, asset: str) -> Dict[str, Any]:
    current = _read_json(_asset_dir(companion, asset) / "current.json", None)
    if current is None:
        raise ValueError(f"Нет такого рабочего файла: {asset}")
    file = _revision_file(companion, asset, current["sha"])
    return {"asset": asset, "sha": current["sha"], "file": file.relative_to(Path(companion)).as_posix(),
            "can_undo": len(current["stack"]) > 1, "generation": len(current["log"]), "log": current["log"]}


def _versions(companion: Path, asset: str) -> List[str]:
    """The stored versions of an asset, the oldest first."""
    folder = _asset_dir(companion, asset) / "revs"
    found = [p.name for p in folder.iterdir() if SHA.fullmatch(p.name)] if folder.is_dir() else []
    return sorted(found, key=lambda one: str(revision_meta(companion, asset, one).get("at") or ""))


def _decided(log: List[Dict[str, Any]]) -> List[str]:
    """The stack of versions as the log tells it, those the owner has taken away too. An undo went from the top one that was
    there at the time down to the one it names."""
    stack: List[str] = []
    away: set = set()
    for e in log:
        if e["action"] == "binned":
            away.add(e["sha"])
        elif e["action"] == "returned":
            away.discard(e["sha"])
        elif e["action"] == "undo":
            there = [n for n, one in enumerate(stack) if one not in away]
            down = max((n for n in there[:-1] if stack[n] == e["sha"]), default=None)
            for n in reversed(there if down is not None else there[-1:]):
                if down is None or n > down:
                    del stack[n]
        else:
            stack.append(e["sha"])
    return stack


def _standing(companion: Path, asset: str, log: List[Dict[str, Any]], without: Iterable[str] = ()) -> List[str]:
    """The stack of what is there. When everything in it is taken away, the newest of the versions that had been undone
    stands in; it steps aside by itself when one of the real ones is back."""
    there = [one for one in _versions(companion, asset) if one not in without]
    stack = [one for one in _decided(log) if one in there]
    return [one for n, one in enumerate(stack) if not n or one != stack[n - 1]] or there[-1:]   # a step back to the same file is no step


def leaving(companion: Path, asset: str, shas: List[str]) -> Dict[str, Any]:
    """How an asset stands before the owner takes some of its versions away (owner_bin.py), and on what it will stand without
    them. It is written down first: ``leave_versions`` and ``return_versions`` work by it, also after a power cut between
    the two. An asset with no other version is no asset any more: a list of assets must not meet one without a file."""
    before = _read_json(_asset_dir(companion, asset) / "current.json", None)
    if not before:
        raise ValueError(f"Запись о рабочем файле «{asset}» не читается")
    return {"asset": asset, "shas": list(shas), "log": before["log"], "after": _standing(companion, asset, before["log"], shas)}


def leave_versions(companion: Path, by: str, left: Mapping[str, Any]) -> None:
    """The asset stops standing at the versions that are being taken away: it stands at the one before them."""
    asset, seen = left["asset"], len(left["log"])
    changed = Conflict(f"Рабочий файл «{asset}» только что изменился. Обновите страницу и решите ещё раз")

    def as_seen(held: bytes) -> None:
        if len(json.loads(held)["log"]) != seen:
            raise changed

    def gone(current: Dict[str, Any]) -> Dict[str, Any]:
        current.update(sha=left["after"][-1], stack=list(left["after"]))
        for one in left["shas"]:
            _log(current, "binned", one, by)
        return current

    if not left["after"]:
        remove_file_checked(_asset_dir(companion, asset) / "current.json", as_seen)
        return
    state = _read_json(_asset_dir(companion, asset) / "current.json", None)
    if not state or len(state["log"]) != seen:
        raise changed
    _move_current(companion, asset, state["sha"], gone, seen)


def has_no_file(companion: Path, left: Mapping[str, Any]) -> bool:
    """Whether the asset names a version that has just been taken away: the same content was sent to it at that very moment."""
    held = read_after_writers(_asset_dir(companion, left["asset"]) / "current.json")
    named = json.loads(held)["stack"] if held else []
    return any(one in named and not (_asset_dir(companion, left["asset"]) / "revs" / one).is_dir() for one in left["shas"])


def return_versions(companion: Path, by: str, left: Mapping[str, Any]) -> None:
    """The versions are there again, and the asset stands as it would if they had never been away: what was decided meanwhile
    is not undone, a newer version stays the current one and those that came back lie under it."""
    asset = left["asset"]
    there = [one for one in left["shas"] if one in _versions(companion, asset)]
    if not there:
        return
    state = _read_json(_asset_dir(companion, asset) / "current.json", None)

    def back(current: Dict[str, Any]) -> Dict[str, Any]:
        # The log ends where the asset goes with its last version, and begins anew if it is sent again: the parts are put together.
        known = [e for e in left["log"] if e not in current["log"]]
        current["log"] = sorted(known + current["log"], key=lambda e: e["at"]) if known else current["log"]
        for one in there:
            _log(current, "returned", one, by)
        stack = _standing(companion, asset, current["log"])
        current.update(sha=stack[-1], stack=stack)
        return current

    _move_current(companion, asset, state["sha"] if state else None, back, len(state["log"]) if state else 0)


def list_assets(companion: Path) -> List[Dict[str, Any]]:
    root = Path(companion) / "assets"
    return [asset_state(companion, p.name) for p in sorted(root.iterdir())
            if (p / "current.json").is_file()] if root.is_dir() else []


def counts(companion: Path) -> Dict[str, int]:
    """How many assets and jobs the project has, by folder names only: cheap enough for every page load."""
    root = Path(companion)
    try:
        assets = sum(1 for p in (root / "assets").iterdir() if (p / "current.json").is_file())
    except OSError:
        assets = 0
    try:
        found = sum(1 for p in (root / "jobs").iterdir() if p.name.startswith("j-"))
    except OSError:
        found = 0
    return {"assets": assets, "jobs": found}


LONG_PARAM = 4096  # characters: a longer parameter (hand corrections of a movement) goes only with the job itself
_LISTED: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}  # manifest file -> its size and time, what a list needs of it


def _listed(path: Path) -> Optional[Dict[str, Any]]:
    """A job's manifest for a list. The screens ask for the list every few seconds, and a manifest is written once, so
    an unchanged one is not read again. Long parameters are left out and named in ``params_left_out``."""
    try:
        now = path.stat()
    except OSError:
        return None
    mark, kept = (now.st_mtime_ns, now.st_size), _LISTED.get(str(path))
    if kept is None or kept[0] != mark:
        manifest = _read_json(path, None)
        if manifest is None:
            return None
        params = manifest.get("params") or {}
        long = sorted(k for k, v in params.items() if len(json.dumps(v, ensure_ascii=False)) > LONG_PARAM)
        if long:
            manifest = {**manifest, "params": {k: v for k, v in params.items() if k not in long}, "params_left_out": long}
        kept = _LISTED[str(path)] = (mark, manifest)
    return kept[1]


def maker_of(folder: Path) -> Optional[str]:
    """The name of the tool whose job lies in this folder, for a list of its results."""
    manifest = _listed(Path(folder) / "manifest.json")
    return title_of(manifest["operation"]) if manifest and manifest.get("operation") else None


def list_jobs(companion: Path, limit: int = 50, *, operation: Optional[str] = None) -> List[Dict[str, Any]]:
    """Latest jobs first, with their state from the journal; ``job_state`` tells one job in full."""
    root = Path(companion) / "jobs"
    if not root.is_dir():
        return []
    manifests = [_listed(p / "manifest.json") for p in root.iterdir() if p.name.startswith("j-")]
    matches = (m for m in manifests if m and (operation is None or m["operation"] == operation))
    latest = sorted(matches, key=lambda m: m["at"], reverse=True)[:limit]
    events = read_events(Path(companion)) if latest else []
    return [job_from(companion, m["id"], events, m) for m in latest]
