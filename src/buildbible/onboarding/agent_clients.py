"""Agent programs BuildBible can find on a computer: ``catalog/agent_clients.json``.

The core names no agent program: which ones exist, how to find each and what BuildBible can do with
it is data. An entry:

    {"id": "...", "title": "...", "gives": "...", "find": {...},   # find rules of catalog/programs.json
     "connect": "<connector>",   # BuildBible connects to it itself (``agent_setup.CLIENTS``)
     "mcp": {"file": {"windows": "%APPDATA%/…", "darwin": "~/…", "linux": "~/…"},
             "key": "mcpServers", "form": "command_args"},   # it keeps MCP servers in its own settings file
     "shares": "<entry id>",     # it works with the settings of that entry: no connection of its own
     "note": "...",              # what the owner should know about this one
     "actors": ["name", ...],    # names its agents write in a project journal: agent:<name>[-anything]
     "mark": {"file": "x.svg", "color": "#RRGGBB"}}  # its logo in catalog/agent_marks; colour optional

An entry with none of ``connect``, ``mcp`` and ``shares`` is only shown: found on this computer or not.
Looking is all that happens here: nothing is started, no sign-in is probed, nothing is sent out. The
MCP settings file is written by ``agent_setup`` only, after the owner saw the plan.
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import programs

SCHEMA = "buildbible.agent_clients/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "agent_clients.json"
_FIELDS = {"id", "title", "gives", "find", "connect", "shares", "note", "mcp", "actors", "mark"}
MARKS = BUILTIN.parent / "agent_marks"
_ACTOR = re.compile(r"^[a-z][a-z0-9]*$")
_MARK_FILE = re.compile(r"^[a-z0-9][a-z0-9-]*\.svg$")
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_VIEWBOX = re.compile(r'\bviewBox="(-?[0-9.]+(?:[ ,]+-?[0-9.]+){3})"')
_PATH = re.compile(r'<path\b[^>]*?\sd="([-0-9.,a-zA-Z ]+)"')
MCP_FORMS = ("command_args", "command_list")
OWN_SERVER = "buildbible-"  # the name of a project's server: ``agent_setup._server_name``
_TEMPLATE = re.compile(r"^(~|%[A-Za-z0-9_()]+%)/[^/].*$")
# Inside a made-up home (a sandbox, tests) the usual per-user folders are taken there too.
_HOME_FOLDERS = {"APPDATA": ("AppData", "Roaming"), "LOCALAPPDATA": ("AppData", "Local"), "USERPROFILE": ()}


def _mcp_problems(ident: str, mcp: Any) -> List[str]:
    if not isinstance(mcp, dict) or set(mcp) - {"file", "key", "form"}:
        return [f"{ident}: mcp holds file, key and form"]
    problems: List[str] = []
    files = mcp.get("file")
    if not isinstance(files, dict) or not files or set(files) - set(programs.SYSTEMS):
        problems.append(f"{ident}: mcp.file is keyed by {', '.join(programs.SYSTEMS)}")
    else:
        for system, template in files.items():
            if (not isinstance(template, str) or "\\" in template or ".." in template.split("/")
                    or not _TEMPLATE.match(template)):
                problems.append(f"{ident}: mcp.file.{system} starts with ~/ or %VARIABLE%/ and uses forward slashes")
    if not isinstance(mcp.get("key"), str) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", mcp["key"]):
        problems.append(f"{ident}: mcp.key names the list of servers in the file")
    if mcp.get("form", MCP_FORMS[0]) not in MCP_FORMS:
        problems.append(f"{ident}: mcp.form is one of {', '.join(MCP_FORMS)}")
    return problems


def validate(data: Any, connectors: Sequence[str]) -> List[str]:
    """Problems that make the catalog untrustworthy; empty when it is fine. Nothing is looked up."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("clients"), list):
        return [f"not a {SCHEMA} document with a list of clients"]
    problems: List[str] = []
    entries: Dict[str, Dict[str, Any]] = {}
    for entry in data["clients"]:
        ident = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(ident, str) or not programs.PROGRAM_ID.match(ident):
            problems.append(f"bad client id: {ident!r}")
            continue
        if ident in entries:
            problems.append(f"{ident}: id repeated")
        entries[ident] = entry
        if set(entry) - _FIELDS:
            problems.append(f"{ident}: unknown fields {sorted(set(entry) - _FIELDS)}")
        for field in ("title", "gives"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                problems.append(f"{ident}: no {field}")
        if "note" in entry and (not isinstance(entry["note"], str) or not entry["note"].strip()):
            problems.append(f"{ident}: note is text")
        if "connect" in entry and entry["connect"] not in connectors:
            problems.append(f"{ident}: connect is one of {', '.join(connectors)}")
        if "connect" in entry and "shares" in entry:
            problems.append(f"{ident}: either connect or shares")
        actors = entry.get("actors", [])
        if not isinstance(actors, list) or not all(isinstance(a, str) and _ACTOR.match(a) for a in actors):
            problems.append(f"{ident}: actors are lower-case names of letters and digits")
        mark = entry.get("mark")
        if mark is not None and (not isinstance(mark, dict) or set(mark) - {"file", "color"}
                                 or not _MARK_FILE.match(str(mark.get("file")))
                                 or ("color" in mark and not _COLOR.match(str(mark["color"])))):
            problems.append(f"{ident}: mark is {{file: name.svg in agent_marks, color: #RRGGBB}}")
        if "mcp" in entry:
            problems += _mcp_problems(ident, entry["mcp"])
            if "connect" in entry:
                problems.append(f"{ident}: connect already brings the MCP server; mcp is for the other programs")
        found = programs.find_problems(ident, entry.get("find"))
        problems += found
        if not found and not (entry["find"].get("commands") or entry["find"].get("paths")):
            problems.append(f"{ident}: no find rules, so it can never be found")
    for ident, entry in entries.items():
        if "shares" in entry and "connect" not in entries.get(entry["shares"], {}):
            problems.append(f"{ident}: shares names an entry BuildBible connects to")
    names = [name for entry in entries.values() for name in entry.get("actors", []) if isinstance(name, str)]
    if len(set(names)) != len(names):
        problems.append("one actor name is given to two entries")
    taken = [entry["connect"] for entry in entries.values() if "connect" in entry]
    if len(set(taken)) != len(taken):
        problems.append("one connector is given to two entries")
    return problems


def load(connectors: Sequence[str], path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Catalog entries in their order. A catalog that does not validate gives nothing rather than half
    of itself; the caller then falls back to the connectors alone."""
    try:
        data = json.loads(Path(path or BUILTIN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [] if validate(data, connectors) else list(data["clients"])


# ---- who wrote a journal entry ------------------------------------------------------------------------

def _mark(file_name: str, color: Optional[str]) -> Optional[Dict[str, Any]]:
    """Only the outline of a logo: its view box and path data. Nothing else of the SVG reaches a page."""
    try:
        text = (MARKS / file_name).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    box, paths = _VIEWBOX.search(text), _PATH.findall(text)
    if not box or not paths:
        return None
    return {"viewBox": " ".join(box.group(1).replace(",", " ").split()), "paths": paths, "color": color}


def mark_of(file_name: Optional[str], color: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The logo of a catalog entry (``mark``) for a page, or None when it has none."""
    return _mark(file_name, color) if file_name else None


@functools.lru_cache(maxsize=4)
def _actors(path: str, stamp: float) -> Tuple[Tuple[str, str, Optional[Dict[str, Any]]], ...]:
    from .agent_setup import CLIENTS
    rows = []
    for entry in load(CLIENTS, Path(path)):
        mark = entry.get("mark")
        drawn = _mark(mark["file"], mark.get("color")) if mark else None
        rows += [(name, entry["title"], drawn) for name in entry.get("actors", [])]
    # The longest name first: an agent called "codex-review" is not another program "codex".
    return tuple(sorted(rows, key=lambda row: -len(row[0])))


def actor(by: str, path: Optional[Path] = None) -> Dict[str, Any]:
    """How the Studio signs a journal entry by ``by``: a name, the program behind an agent and its logo.

    ``owner`` is the owner, ``queue:<file>`` the sync of a task file, ``agent:<name>`` an agent; an agent
    of a program the catalog does not know keeps its own name and gets no logo of anyone else."""
    if by == "owner":
        return {"kind": "owner", "name": "Вы"}
    if by.startswith("queue:"):
        return {"kind": "queue", "name": f"Файл задач {by[6:]}"}
    if not by.startswith("agent:"):
        return {"kind": "other", "name": by}
    name = by[6:]
    path = Path(path or BUILTIN)
    try:
        stamp = path.stat().st_mtime
    except OSError:
        stamp = 0.0
    lowered = name.lower()
    for prefix, title, mark in _actors(str(path), stamp):
        if lowered == prefix or (lowered.startswith(prefix) and not lowered[len(prefix)].isalpha()):
            return {"kind": "agent", "name": name, "program": title, "mark": mark}
    return {"kind": "agent", "name": name, "program": None, "mark": None}


def find(entry: Dict[str, Any], env: Optional[Dict[str, str]] = None, system: Optional[str] = None) -> Optional[str]:
    """Where the program is on this computer, or None. ``BUILDBIBLE_CLIENT_BIN_DIR`` (when set) is the
    only place searched, as for ``agent_setup.find_client``: a sandbox sees the clients put there."""
    env = dict(os.environ) if env is None else env
    bin_dir = env.get("BUILDBIBLE_CLIENT_BIN_DIR")
    if bin_dir:
        for command in (entry.get("find") or {}).get("commands", []):
            found = shutil.which(command, path=bin_dir)
            if found:
                return str(Path(found))
        return None
    return programs.find(entry, env=env, system=system)


# ---- programs that keep their MCP servers in a settings file of their own -----------------------------

def mcp_file(entry: Dict[str, Any], home: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
             system: Optional[str] = None) -> Optional[Path]:
    """The file where this program keeps its MCP servers on this system, or None when the catalog
    does not say. With an explicit ``home`` (a sandbox, tests) nothing outside it is ever named:
    ``%APPDATA%`` and the like are taken inside that home, an unknown variable gives None."""
    template = ((entry.get("mcp") or {}).get("file") or {}).get(system or programs.system_name())
    if not template:
        return None
    head, _, rest = template.partition("/")
    if head == "~":
        base = Path(home) if home is not None else Path.home()
    else:
        name = head.strip("%").upper()
        if home is not None:
            if name not in _HOME_FOLDERS:
                return None
            base = Path(home).joinpath(*_HOME_FOLDERS[name])
        else:
            value = {k.upper(): v for k, v in (dict(os.environ) if env is None else env).items()}.get(name)
            if not value:
                return None
            base = Path(value)
    return base.joinpath(*rest.split("/"))


def read_mcp(path: Path) -> Dict[str, Any]:
    """The settings object of a program's MCP file; ``{}`` when the file is missing or empty.
    ValueError when it is not a JSON object (comments, a list): BuildBible does not rewrite a file
    it cannot read back whole — everything else in it is the owner's."""
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Файл {path} не читается: {type(exc).__name__}")
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise ValueError(f"Файл {path} не разбирается как JSON (возможно, в нём комментарии). BuildBible его не "
                         "правит, чтобы ничего не потерять: добавьте сервер в самой программе.")
    if not isinstance(data, dict):
        raise ValueError(f"В файле {path} не объект настроек: BuildBible его не правит.")
    return data


def mcp_servers(entry: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    """The servers object inside a program's settings; ValueError when something else sits under the key."""
    servers = data.get(entry["mcp"]["key"], {})
    if not isinstance(servers, dict):
        raise ValueError(f"В настройках {entry['title']} под ключом {entry['mcp']['key']} не список серверов.")
    return servers


def mcp_server(entry: Dict[str, Any], command: str, args: Sequence[str]) -> Dict[str, Any]:
    """One stdio server the way this program writes it."""
    if entry["mcp"].get("form", MCP_FORMS[0]) == "command_list":
        return {"type": "local", "command": [command, *args], "enabled": True}
    return {"command": command, "args": list(args)}


def own_servers(entry: Dict[str, Any], home: Optional[Path] = None) -> List[str]:
    """Project ids whose BuildBible server is written in this program's settings. An unreadable file
    is an empty list: this only reports."""
    path = mcp_file(entry, home)
    if path is None:
        return []
    try:
        servers = mcp_servers(entry, read_mcp(path))
    except ValueError:
        return []
    return [name[len(OWN_SERVER):] for name in servers if isinstance(name, str) and name.startswith(OWN_SERVER)]
