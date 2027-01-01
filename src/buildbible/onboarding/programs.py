"""Programs BuildBible can find on a computer and start: the public half of «программы проекта».

``catalog/programs.json`` describes a program once, for everyone: what it is, how to find it on a
computer and how to start it. The owner's registry keeps only the private half — where it is on
THIS computer and which of his projects use it (``onboarding/services.py``):

    "<id>": {"catalog": "<program id>", "path": "<found or stated file>", "projects": ["<project>"],
             "args": ["<extra argument>"]}

So a tool described here reaches everyone who installs BuildBible, and nothing about the owner's
disk or projects has to be cleaned out of the repository. The core names no program: all is data.

Find rules (the first existing file wins):

* ``find.commands`` — executable names looked up through PATH;
* ``find.paths.<system>`` (``windows`` | ``linux`` | ``darwin``) — path patterns: ``%NAME%`` is an
  environment variable, ``*`` matches inside one folder name (the highest name wins, so the newest
  version of a versioned folder), a leading ``?:/`` tries every drive of the computer.

A program without find rules is installed wherever its user chose: the owner states the path.

``script_modules`` names Python modules that exist only inside the program (its scripting API). A
project script importing one runs in that program, not in a plain Python: project actions use this to
start it the right way or not to offer it at all (``onboarding/actions.py``).

``heavy`` says how much a program takes (``{"ram_gb": …, "vram_gb": …}``) or, empty, that a service is heavy at all:
on a busy computer the owner is asked before it is started (``onboarding/services.py``, ``onboarding/heavy.py``).

``opens`` says which files the program opens and how: the ending of a file and the arguments that follow the program, where
``{file}`` stands for the file (``onboarding/opening.py``: «Открыть в …» beside a file of a project).

``site`` is the program's own download page: it lets the project wizard offer a program that is not on
this computer yet. It is stated only for programs that are free to install and use.

A **page** (``kind: page``) is a tool that ships inside BuildBible itself: a self-contained page of
the Studio (``web/tools/<tool>/index.html``) that works in the browser on files the owner picks.
There is nothing to find and nothing to start — ``page`` names the file under ``web/``, the Studio
opens it. Such an entry needs no path on the owner's side: only the list of his projects.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import string
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCHEMA = "buildbible.programs/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "programs.json"
PROGRAM_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SYSTEMS = ("windows", "linux", "darwin")
EXE = "{exe}"          # in argv: the found or stated file
EXE_DIR = "{exe_dir}"  # in argv / cwd: its folder
FILE = "{file}"        # in opens: the file that is opened
_VAR = re.compile(r"%([A-Za-z0-9_()]+)%")
_FIELDS = {"id", "title", "kind", "gives", "needs", "find", "argv", "cwd", "health_url", "open_url", "free",
           "candidate", "notes", "page", "script_modules", "site", "heavy", "opens"}
_MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")
KINDS = ("program", "service", "page")
WEB = Path(__file__).resolve().parents[1] / "web"
# programs that the installer brings along: programs/<command>/bin/<command>.exe beside src. A copy from git has none of them.
OURS = Path(__file__).resolve().parents[3] / "programs"
PAGE_URL = "/static/"  # where the Studio serves ``web/``
_PAGE = re.compile(r"^tools/[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9._-]*\.html$")


def system_name(platform: Optional[str] = None) -> str:
    platform = sys.platform if platform is None else platform
    return "windows" if platform.startswith("win") else "darwin" if platform == "darwin" else "linux"


def find_problems(ident: str, find_rules: Any) -> List[str]:
    """What is wrong with an entry's find rules (the catalog of agent programs has the same rules)."""
    if not isinstance(find_rules, dict) or set(find_rules) - {"commands", "paths"}:
        return [f"{ident}: find holds commands and paths only"]
    problems: List[str] = []
    commands = find_rules.get("commands", [])
    if not isinstance(commands, list) or not all(isinstance(c, str) and c and not re.search(r"[\\/:\s]", c)
                                                 for c in commands):
        problems.append(f"{ident}: find.commands are bare executable names")
    paths = find_rules.get("paths", {})
    if not isinstance(paths, dict) or set(paths) - set(SYSTEMS):
        return problems + [f"{ident}: find.paths are keyed by {', '.join(SYSTEMS)}"]
    for system, patterns in paths.items():
        for pattern in patterns if isinstance(patterns, list) else [None]:
            if not isinstance(pattern, str) or not pattern:
                problems.append(f"{ident}: find.paths.{system} is a list of patterns")
            elif "\\" in pattern or ".." in pattern.split("/"):
                problems.append(f"{ident}: pattern uses forward slashes and no '..': {pattern}")
            elif system == "windows" and not (pattern.startswith("%") or pattern.startswith("?:/")):
                # A drive letter of somebody's own disk does not belong in a catalog for everyone.
                problems.append(f"{ident}: a Windows pattern starts with %VARIABLE% or ?:/ : {pattern}")
            elif system != "windows" and not pattern.startswith("/"):
                problems.append(f"{ident}: a {system} pattern is an absolute path: {pattern}")
    return problems


def validate(data: Any) -> List[str]:
    """Problems that make the catalog untrustworthy; empty when it is fine. Nothing is looked up."""
    problems: List[str] = []
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("programs"), list):
        return [f"not a {SCHEMA} document with a list of programs"]
    seen = set()
    for entry in data["programs"]:
        ident = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(ident, str) or not PROGRAM_ID.match(ident):
            problems.append(f"bad program id: {ident!r}")
            continue
        if ident in seen:
            problems.append(f"{ident}: id repeated")
        seen.add(ident)
        if set(entry) - _FIELDS:
            problems.append(f"{ident}: unknown fields {sorted(set(entry) - _FIELDS)}")
        for field in ("title", "gives"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                problems.append(f"{ident}: no {field}")
        if entry.get("kind") not in KINDS:
            problems.append(f"{ident}: kind must be one of {', '.join(KINDS)}")
        if "site" in entry and not (isinstance(entry["site"], str) and entry["site"].startswith("https://")):
            problems.append(f"{ident}: site is an https page")
        if entry.get("kind") == "page":
            if not isinstance(entry.get("page"), str) or not _PAGE.match(entry["page"]):
                problems.append(f"{ident}: page is a file under web/, like tools/<tool>/index.html")
            if {"find", "argv", "cwd", "health_url", "open_url", "free", "heavy", "opens"} & set(entry):
                problems.append(f"{ident}: a page is not found or started: it has only page")
            continue
        if "page" in entry:
            problems.append(f"{ident}: only an entry of kind page names a page")
        if entry.get("kind") == "service" and not entry.get("health_url"):
            problems.append(f"{ident}: a service needs health_url")
        if entry.get("kind") == "program" and {"health_url", "open_url", "free"} & set(entry):
            problems.append(f"{ident}: an entry with an address is a service")
        problems += find_problems(ident, entry.get("find", {}))
        modules = entry.get("script_modules", [])
        if not isinstance(modules, list) or not all(isinstance(m, str) and _MODULE.match(m) for m in modules):
            problems.append(f"{ident}: script_modules are Python module names")
        opens = entry.get("opens", {})
        if not isinstance(opens, dict) or not all(re.fullmatch(r"\.[a-z0-9]{1,10}", str(ext)) and isinstance(args, list) and args
                                                  and all(isinstance(a, str) and a for a in args) and FILE in args for ext, args in opens.items()):
            problems.append(f"{ident}: opens are endings of files, each with a list of arguments that has {FILE}")
        argv = entry.get("argv", [EXE])
        if (not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv)
                or not any(EXE in a for a in argv)):
            problems.append(f"{ident}: argv is a list that names {EXE}")
    return problems


def load(path: Path = BUILTIN) -> Dict[str, Dict[str, Any]]:
    """Catalog programs by id. A catalog that does not validate gives nothing rather than half of itself."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {} if validate(data) else {entry["id"]: entry for entry in data["programs"]}


def _expand(pattern: str, env: Dict[str, str]) -> Optional[str]:
    """``%NAME%`` replaced from the environment (names are case-insensitive, as on Windows);
    None when a variable is not set — such a pattern cannot match anything here."""
    lookup = {key.upper(): value for key, value in env.items()}
    missing = [m.group(1) for m in _VAR.finditer(pattern) if m.group(1).upper() not in lookup]
    return None if missing else _VAR.sub(lambda m: lookup[m.group(1).upper()].replace("\\", "/"), pattern)


def _drives() -> List[str]:
    return [f"{letter}:" for letter in string.ascii_uppercase if os.path.exists(f"{letter}:/")] if os.name == "nt" else []


_FOUND: Dict[str, Tuple[float, Optional[str]]] = {}  # what was looked for, and where -> (when, the file)
_FOUND_FOR, _MISSED_FOR = 60.0, 10.0  # seconds; a program put in just now is seen soon


def find(entry: Dict[str, Any], env: Optional[Dict[str, str]] = None, system: Optional[str] = None,
         drives: Optional[Sequence[str]] = None) -> Optional[str]:
    """The program's file on this computer by the catalog's rules, or None. Only looks, starts nothing.
    A page is part of BuildBible: its own file, when it is in place. The answer is kept for a while: a look goes
    through every folder of PATH and may go through every drive, and a screen asks for the same programs at every reading."""
    if entry.get("kind") == "page":
        page = WEB / entry["page"]
        return str(page) if page.is_file() else None
    env = dict(os.environ) if env is None else env
    rules = json.dumps(entry.get("find") or {}, sort_keys=True)
    names = {key.upper(): value for key, value in env.items()}
    key = json.dumps([rules, system or system_name(), None if drives is None else list(drives), names.get("PATH"),
                      [names.get(m.group(1).upper()) for m in _VAR.finditer(rules)]])
    when, found = _FOUND.get(key, (0.0, None))
    age = time.monotonic() - when
    if when and (age < _FOUND_FOR and os.path.isfile(found) if found else age < _MISSED_FOR):
        return found
    found = _look(entry.get("find") or {}, env, system, drives)
    _FOUND[key] = (time.monotonic(), found)
    return found


def _look(rules: Dict[str, Any], env: Dict[str, str], system: Optional[str], drives: Optional[Sequence[str]]) -> Optional[str]:
    for command in rules.get("commands", []):   # ours first: the tools were checked with it, and it has all its parts
        ours = OURS / command / "bin" / (command + (".exe" if (system or system_name()) == "windows" else ""))
        if ours.is_file():
            return str(ours)
    for command in rules.get("commands", []):
        found = shutil.which(command, path=env.get("PATH"))
        if found:
            return str(Path(found))
    for pattern in (rules.get("paths") or {}).get(system or system_name(), []):
        variants = [pattern]
        if pattern.startswith("?:/"):
            variants = [drive + pattern[2:] for drive in (_drives() if drives is None else drives)]
        for variant in variants:
            expanded = _expand(variant, env)
            if expanded is None:
                continue
            hits = sorted((hit for hit in glob.glob(expanded) if os.path.isfile(hit)), reverse=True)
            if hits:
                return str(Path(hits[0]))
    return None


def spec(entry: Dict[str, Any], path: str, args: Sequence[str] = (), projects: Sequence[str] = (),
         title: Optional[str] = None) -> Dict[str, Any]:
    """A registry entry of ``onboarding/services.py`` for a catalog program at ``path``."""
    if entry["kind"] == "page":
        return {"kind": "page", "title": title or entry["title"], "open_url": PAGE_URL + entry["page"],
                **({"projects": list(projects)} if projects else {})}
    exe = str(path)
    folder = str(Path(exe).parent)
    argv = [part.replace(EXE, exe).replace(EXE_DIR, folder) for part in entry.get("argv", [EXE])] + list(args)
    cwd = entry.get("cwd", EXE_DIR).replace(EXE_DIR, folder).replace(EXE, exe)
    if os.name == "nt" and exe.lower().endswith((".bat", ".cmd")) and argv[0] == exe:
        # A batch file is not a program: the system's command interpreter runs it (still no shell string).
        argv = ["cmd", "/c", Path(exe).name, *argv[1:]]
    result: Dict[str, Any] = {"kind": entry["kind"], "title": title or entry["title"], "start": {"argv": argv, "cwd": cwd}}
    for key in ("health_url", "open_url", "free", "heavy"):
        if key in entry:
            result[key] = entry[key]
    if projects:
        result["projects"] = list(projects)
    return result
