"""Actions of a project: one-off commands with a visible result, started by the OWNER from BuildBible.

Sending to the repository, a deploy, a build. Not a program that stays up (``services.py``) and not
a check an agent runs as evidence (``checks.py``): a step of the owner's own routine that used to
live in a console window and a ``.cmd`` file.

Rules:

* **No command over HTTP.** The owner pins an action either from the proposals BuildBible derives
  from the project's own files (sending when the repository has a remote, scripts whose names say
  release, deploy, publish or build), or by typing the command in the CLI. The Studio only pins,
  hides or runs once a proposed action by its id, starts a pinned one and shows the result.
* **A proposal says what it does and runs as its author wrote.** Its title is the first line of the
  script's own description; a usage line there (``Run: …``) gives the command. Tests, scripts that
  need arguments and scripts that live inside another program without saying how to start it are
  not offered: a button would start them wrong. A program named by a usage line is found through
  PATH or the program catalog (``catalog/programs.json``).
* **Inside the project, without a shell and without a window.** The command runs in the product
  folder (or a folder inside it) as a process tree; its output goes to a log in the companion.
* **Outward actions ask first.** An action that reaches outside the computer (``outward``) starts
  only with an explicit confirmation of this very run.
* **One run of an action at a time.** A run that the Studio lost (it was closed) is shown as
  interrupted, never as finished.
* **The result is in the project's journal.** Agents working on the project learn what the owner did
  and how it ended; they have no way to allow or start an action.

Allowed actions: ``<companion>/onboarding/actions.json``; runs: ``<companion>/actions/<run>.json``
and ``<run>.log``. Nothing is written into the product by BuildBible itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import changes as ch
from . import checks, programs
from ..storage.safe_io import is_inside, plain_path, read_settled
from .proctree import Tree, pid_alive

FILE = Path("onboarding") / "actions.json"
RUNS = Path("actions")
SCHEMA = "buildbible.actions/1"
ACTION_ID = re.compile(r"^act-[0-9a-f]{8}$")
RUN_ID = re.compile(r"^run-[0-9a-f]{12}$")
TAIL = 12000
DEFAULT_TIMEOUT = 3600
FINISHED = ("done", "failed", "cancelled", "interrupted")
# How a script file is started without a shell: the interpreter by extension, then the path.
RUNNERS = {".py": ["python"], ".sh": ["bash"], ".ps1": ["pwsh", "-NoProfile", "-File"], ".cmd": ["cmd", "/c"],
           ".bat": ["cmd", "/c"], ".js": ["node"], ".mjs": ["node"], ".cjs": ["node"]}
_PACKAGE_SCRIPT = re.compile(r"^(deploy|release|publish|ship)(:.+)?$", re.I)

_running: Dict[str, Tree] = {}
_store = threading.Lock()  # actions.json is read and written whole: one decision at a time
_cancelled: set = set()
_guard = threading.Lock()


def action_id(argv: List[str], cwd: str = "") -> str:
    raw = json.dumps([argv, cwd], ensure_ascii=False)
    return "act-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def _entry(argv: List[str], title: str, cwd: str, source: str, outward: bool, about: str = "") -> Dict[str, Any]:
    return {"id": action_id(argv, cwd), "title": title, "argv": argv, "cwd": cwd, "source": source, "outward": outward,
            **({"about": about} if about else {})}


_SCRIPT_WORDS = (("release", re.compile(r"^(deploy|release|publish|cutover)s?$", re.I)),
                 ("build", re.compile(r"^(build|builder|package|pack|export|deliver|compile|bundle)s?$", re.I)))
# A test or a check proves work (``checks.py``); it is not a step of the owner's routine.
_TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs"}
_TEST_FIRST = {"test", "tests", "smoke", "check", "checks", "verify", "lint"}
_TEST_LAST = {"test", "tests"}
# Interpreters a script of this kind is normally started with: a usage line naming one of them is the
# usual start, and the action uses RUNNERS for it.
_PLAIN_RUNNERS = {".py": {"python", "python3", "py"}, ".sh": {"bash", "sh"}, ".ps1": {"pwsh", "powershell"},
                  ".cmd": {"cmd", "call"}, ".bat": {"cmd", "call"}, ".js": {"node"}, ".mjs": {"node"}, ".cjs": {"node"}}
READ_LIMIT = 256 * 1024
_LABEL = re.compile(r"^(?:run|usage|usage example|example|запуск|использование|пример|вызов)\s*:\s*", re.I)
_PROMPT = re.compile(r"^(?:\$|>|PS>|PS [^>]*>)\s+")
_OPTIONAL = re.compile(r"\[[^\]]*\]")
_PLACEHOLDER = re.compile(r"<[^>]*>|\{[^}]*\}|\.\.\.|…|\$|%\w+%")
_SHELL = re.compile(r"\|\||&&|[|;`<>]")
_PREAMBLE = re.compile(r"^(?:#!|#\s*-\*-|#\s*requires\b|@echo\s+off$|setlocal\b|['\"]use strict['\"];?$)", re.I)
_COMMENT = re.compile(r"^(?:#|//|::|rem\b)\s?", re.I)
_DOC_OPEN = re.compile(r"^[rRuUbB]?(\"\"\"|''')")
# Lines of a header that say nothing about what the script does.
_NOT_ABOUT = re.compile(r"^(?:[^\w]*|[A-Z][A-Z0-9_]*=\S*|spdx-license-identifier:.*|copyright\b.*|\(c\).*|©.*)$", re.I)
_IMPORT = re.compile(r"^(?:import|from)\s+([A-Za-z_][\w]*)", re.M)  # top level: an import inside try may be optional


def _script_kind(rel: str) -> Optional[str]:
    """``release`` or ``build`` when the file name SAYS so as a word of its own: ``deploy-server``
    and ``build_pages`` do, a name that merely starts with those letters does not."""
    words = re.split(r"[-_.\s]+", Path(rel).stem)
    return next((kind for kind, pattern in _SCRIPT_WORDS if any(pattern.match(word) for word in words)), None)


def _is_test(rel: str) -> bool:
    parts = [p.lower() for p in rel.split("/")]
    words = [w.lower() for w in re.split(r"[-_.\s]+", Path(rel).stem) if w]
    return (any(p in _TEST_DIRS for p in parts[:-1]) or bool(re.search(r"\.(?:spec|test)$", Path(rel).stem, re.I))
            or bool(words) and (words[0] in _TEST_FIRST or words[-1] in _TEST_LAST))


def _header(text: str) -> List[str]:
    """The description at the top of a script: a docstring, a comment block or ``<# … #>`` / ``/* … */``."""
    lines = text.splitlines()[:300]
    i = 0
    while i < len(lines) and (not lines[i].strip() or _PREAMBLE.match(lines[i].strip())):
        i += 1
    if i >= len(lines):
        return []
    first = lines[i].strip()
    doc = _DOC_OPEN.match(first)
    if doc or first.startswith("<#") or first.startswith("/*"):
        close = doc.group(1) if doc else "#>" if first.startswith("<#") else "*/"
        body = first[doc.end():] if doc else first[2:].lstrip("*")
        out: List[str] = []
        while True:
            if close in body:
                out.append(body.split(close, 1)[0])
                break
            out.append(body)
            i += 1
            if i >= len(lines) or len(out) > 80:
                break
            body = lines[i]
        return [re.sub(r"^\s*\*\s?", "", line) if not doc else line for line in out]
    out = []
    while i < len(lines) and len(out) < 80:
        line = lines[i].strip()
        mark = _COMMENT.match(line)
        if not mark:
            break
        out.append(line[mark.end():])
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and _DOC_OPEN.match(lines[i].strip()):  # a licence comment, then the docstring
        out += _header("\n".join(lines[i:]))
    return out


def _script_index(tokens: List[str], rel: str) -> int:
    name = Path(rel).name.lower()
    for index, token in enumerate(tokens):
        clean = token.replace("\\", "/").lower()
        clean = clean[2:] if clean.startswith("./") else clean
        if clean == rel.lower() or clean == name or clean.endswith("/" + name):
            return index
    return -1


def _usage(line: str, rel: str) -> Optional[Dict[str, Any]]:
    """A header line that shows how the script is started: the program before it and what follows."""
    line = line.strip()
    labelled = bool(_LABEL.match(line) or _PROMPT.match(line))
    text = _PROMPT.sub("", _LABEL.sub("", line))
    text = re.sub(r"\s+#.*$", "", text).strip()
    if Path(rel).name.lower() not in text.lower():
        return None
    first = text.split()[0]
    if _script_index([first], rel) == 0:
        if not labelled and len(text.split()) > 1:
            return None  # «deploy.sh - push the site»: prose that starts with the script's name
    elif not _program_word(first, Path(rel).suffix.lower()):
        return None  # prose that names the script, not a command
    bare = _OPTIONAL.sub(" ", text)  # [--check]: optional, the script runs without it
    if _PLACEHOLDER.search(bare):
        return {"args": True}
    if _SHELL.search(bare):
        return {"shell": True}
    try:
        tokens = shlex.split(bare, posix=True)
    except ValueError:
        return {"shell": True}
    at = _script_index(tokens, rel)
    if at < 0:
        return None
    rest = [t for t in tokens[at + 1:] if t != "--"]
    return {"program": tokens[:at], "args": bool(rest)}


def _program_word(word: str, suffix: str) -> bool:
    """A word a command starts with. Any program found on the computer counts here — such a line is a
    command; whether BuildBible may start it is decided in ``_script``."""
    low = word.lower()
    return (low in _PLAIN_RUNNERS.get(suffix, set()) or _catalog_program(low) is not None
            or shutil.which(word) is not None)


def _call(text: str, start: int) -> str:
    """The arguments of a call whose ``(`` ends at ``start``, up to its own ``)``: brackets and quotes inside count."""
    depth, i, quote = 1, start, None
    while i < len(text) and depth:
        char = text[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        i += 1
    return text[start:i - 1]


def _shell_body(text: str) -> str:
    """A shell script without what never reads ITS arguments: single-quoted text (awk programs),
    comments and function bodies (``$1`` there is the function's own)."""
    out, depth = [], 0
    for line in text.splitlines():
        line = re.sub(r"'[^']*'", "''", line)
        line = re.sub(r"(^|\s)#.*$", "", line)
        if depth == 0 and re.match(r"^\s*(?:function\s+[\w-]+|[\w-]+\s*\(\s*\))", line):
            depth = max(1, line.count("{") - line.count("}")) if "{" in line else 1
            continue
        if depth:
            depth += line.count("{") - line.count("}")
            depth = max(depth, 0)
            continue
        out.append(line)
    return "\n".join(out)


def _needs_arguments(text: str, suffix: str) -> bool:
    """The script's own code stops without an argument from the command line."""
    if suffix == ".py":
        for match in re.finditer(r"\.add_argument\(", text):
            args = _call(text, match.end())
            first = re.match(r"\s*(['\"])([^'\"]*)\1", args)
            if re.search(r"required\s*=\s*True", args) or (
                    first and not first.group(2).startswith("-")
                    and not re.search(r"nargs\s*=\s*['\"]?[?*]|default\s*=", args)):
                return True
        for match in re.finditer(r"@click\.argument\(", text):
            if not re.search(r"required\s*=\s*False|default\s*=|nargs\s*=\s*-1", _call(text, match.end())):
                return True
        if re.search(r"sys\.argv\[\s*1\s*\]", text) and "len(sys.argv)" not in text:
            return True
        return bool(re.search(r"sys\.argv\[\s*sys\.argv\.index\(\s*['\"]--['\"]\s*\)\s*\+\s*1\s*\]", text)
                    and " in sys.argv" not in text)
    if suffix == ".ps1":
        return bool(re.search(r"Mandatory(?!\s*=\s*\$false)", text, re.I))
    if suffix == ".sh":
        body = _shell_body(text)
        return (bool(re.search(r"\$\{1:\?", body)) or bool(re.search(r"\$1(?!\d)|\$\{1\}", body))
                and not re.search(r"\$#|\$\{1:?-", body))
    if suffix in (".cmd", ".bat"):
        return bool(re.search(r"%~?1(?!\d)", text)) and '==""' not in text.replace(" ", "")
    if suffix in (".js", ".mjs", ".cjs"):
        uses = re.search(r"process\.argv\[\s*2\s*\]|\[\s*,\s*,[^\]]*\]\s*=\s*process\.argv\b", text)
        return bool(uses) and "process.argv.length" not in text
    return False


_CATALOG: Dict[str, Any] = {"key": None, "value": {}}


def _programs() -> Dict[str, Dict[str, Any]]:
    """The program catalog, read again only when its file changed."""
    try:
        key = programs.BUILTIN.stat().st_mtime_ns
    except OSError:
        key = None
    if _CATALOG["key"] != key or key is None:
        _CATALOG.update(key=key, value=programs.load())
    return _CATALOG["value"]


def _host_programs() -> Dict[str, Dict[str, Any]]:
    """Module name -> catalog program whose scripting API it is (``script_modules``)."""
    return {module: entry for entry in _programs().values() for module in entry.get("script_modules", [])}


def _catalog_program(command: str) -> Optional[Dict[str, Any]]:
    low = command.lower()
    return next((e for e in _programs().values()
                 if low in {c.lower() for c in (e.get("find") or {}).get("commands", [])}), None)


def program_path(command: str, env: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Where a program of an action is: through PATH, or by the program catalog's find rules."""
    found = shutil.which(command, path=(env or os.environ).get("PATH"))
    if found:
        return found
    entry = _catalog_program(command)
    return programs.find(entry, env=env) if entry else None


def _read_script(product: Path, rel: str) -> Optional[str]:
    path = product / rel
    try:
        if not is_inside(path.resolve(), product):
            return None
        with path.open("rb") as stream:
            data = stream.read(READ_LIMIT)
    except OSError:
        return None
    return data.decode("utf-8", "replace")


def _about(header: List[str], rel: str) -> str:
    """The first line of the description that says what the script does (not how it is started)."""
    for line in header:
        text = line.strip().strip("-—").strip()
        if (not text or _NOT_ABOUT.match(text) or re.match(r"^\.[A-Za-z]+$", text) or _LABEL.match(text) or text.rstrip(":").lower() in {"usage", "run", "запуск", "использование"}
                or _usage(text, rel) is not None):
            continue
        text = re.sub(r"\s+", " ", text).rstrip(".")
        return text if len(text) <= 160 else text[:157].rsplit(" ", 1)[0] + "…"
    return ""


def _script(product: Path, rel: str, role: str, hosts: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """An action for a script of the project, or why it is not offered: ``{"why": …}``."""
    suffix = Path(rel).suffix.lower()
    if _is_test(rel):
        return {"why": "тест или проверка: им место в проверках проекта"}
    text = _read_script(product, rel)
    if text is None:
        return {"why": "файл не прочитать"}
    header = _header(text)
    usages = [u for u in (_usage(line, rel) for line in header) if u]
    ready = [u for u in usages if "program" in u and not u["args"]]
    host = next((hosts[m] for m in _IMPORT.findall(text) if m in hosts), None) if suffix == ".py" else None
    runner = RUNNERS[suffix]
    if ready:
        program = ready[0]["program"]
        plain = not program or program[0].lower() in _PLAIN_RUNNERS.get(suffix, set())
        argv = [*runner, rel] if plain else [*program, rel]
        # A command a file asks for runs only through a program of the catalog: a line in a script
        # must not be able to bring in a package fetcher or any other program from PATH.
        if not plain and _catalog_program(argv[0]) is None:
            return {"why": f"запускается через {argv[0]}: такую команду владелец записывает сам"}
    elif usages:
        return {"why": "запускается с аргументами" if any(u.get("args") for u in usages)
                else "команду запуска из описания не разобрать"}
    elif _needs_arguments(text, suffix):
        return {"why": "запускается с аргументами"}
    else:
        plain, argv = True, [*runner, rel]
    if host is not None and (plain or argv[0].lower() not in
                             {c.lower() for c in (host.get("find") or {}).get("commands", [])}):
        return {"why": f"запускается внутри {host['title']}"}
    if not plain and program_path(argv[0]) is None:
        entry = _catalog_program(argv[0])
        return {"why": f"{entry['title'] if entry else argv[0]} не найдена на этом компьютере"}
    if argv[0] == "cmd":
        argv = [*argv[:-1], rel.replace("/", os.sep)]
    return {"argv": argv, "about": _about(header, rel)}


_SCRIPT_KEPT_FOR = 60.0  # seconds
_SCRIPTS: Dict[tuple, tuple] = {}  # (product, script, its mtime and size, catalog) -> (when, what _script said)


def _script_cached(product: Path, rel: str, role: str, hosts: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """``_script`` read again only when the file or the catalog changed, or a minute passed (a program
    may have been installed)."""
    try:
        stat = (product / rel).stat()
        key = (str(product), rel, stat.st_mtime_ns, stat.st_size, _CATALOG["key"])
    except OSError:
        return _script(product, rel, role, hosts)
    seen = _SCRIPTS.get(key)
    if seen is None or time.monotonic() - seen[0] > _SCRIPT_KEPT_FOR:
        if len(_SCRIPTS) > 2000:
            _SCRIPTS.clear()
        seen = (time.monotonic(), _script(product, rel, role, hosts))
        _SCRIPTS[key] = seen
    return dict(seen[1])


def _changed(product: Path, rel: str) -> float:
    try:
        return (product / rel).stat().st_mtime
    except OSError:
        return 0.0


def scan(companion: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Candidates from the scan of the product (``proposed``) and the scripts that were looked at and
    not offered, each with why (``skipped``). Nothing here is allowed, nothing is run.

    Order: sending to the repository, then releases, then builds; each group the most recently
    changed first. Each script is read from its first lines: what it does becomes the title, a usage
    line (``Run: …``) the command."""
    companion = Path(companion)
    try:
        seen = json.loads((companion / "onboarding" / "observe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"proposed": [], "skipped": []}
    try:
        product = plain_path(Path(ch.source_path(companion, "product")).resolve())
    except ValueError:
        product = None
    found: List[tuple] = []
    skipped: List[Dict[str, Any]] = []
    git = (seen.get("project") or {}).get("git") or {}
    if git.get("is_repository") and git.get("remotes"):
        found.append((0, 0.0, _entry(["git", "push"], "Отправить в репозиторий", "", "у проекта есть удалённый репозиторий", True)))
    pipe = seen.get("pipeline") or {}
    hosts = _host_programs()
    for script in pipe.get("scripts", []):
        rel = str(script.get("path", ""))
        role = _script_kind(rel)
        if Path(rel).suffix.lower() not in RUNNERS or not role:
            continue
        made = _script_cached(product, rel, role, hosts) if product is not None else {"why": "папка проекта не найдена"}
        if "why" in made:
            skipped.append({"path": rel, "why": made["why"]})
            continue
        what = "Выкладка" if role == "release" else "Сборка"
        found.append((1 if role == "release" else 2, -_changed(product, rel),
                      _entry(made["argv"], made["about"] or f"{what}: {Path(rel).name}", "", rel, role == "release",
                             about=made["about"])))
    for rel, scripts in sorted((pipe.get("package_scripts") or {}).items()):
        if Path(rel).name.lower() != "package.json":
            continue
        folder = checks._clean_cwd(Path(rel).parent.as_posix())
        for name in sorted(scripts):
            if _PACKAGE_SCRIPT.match(name):
                found.append((1, -_changed(product, rel) if product else 0.0,
                              _entry(["npm", "run", name], f"npm run {name}", folder, rel, True)))
    found.sort(key=lambda item: item[:2])
    return {"proposed": list({a["id"]: a for _, _, a in found}.values()), "skipped": skipped}


def propose(companion: Path) -> List[Dict[str, Any]]:
    """Candidates from the scan of the product, the most useful first. Nothing is allowed or run."""
    return scan(companion)["proposed"]


def _file(companion: Path) -> Dict[str, Any]:
    try:
        data = json.loads((Path(companion) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read(companion: Path) -> List[Dict[str, Any]]:
    return [a for a in _file(companion).get("approved", []) if isinstance(a, dict) and isinstance(a.get("argv"), list)
            and isinstance(a.get("id"), str)]


def _dismissed(companion: Path) -> Dict[str, Dict[str, Any]]:
    """Proposals the owner said he does not need, by id: they are not offered again."""
    return {d["id"]: d for d in _file(companion).get("dismissed", []) if isinstance(d, dict) and isinstance(d.get("id"), str)}


def _save(companion: Path, items: Optional[List[Dict[str, Any]]] = None,
          dismissed: Optional[List[Dict[str, Any]]] = None) -> None:
    items = _read(companion) if items is None else items
    dismissed = list(_dismissed(companion).values()) if dismissed is None else dismissed
    ch._write_json(Path(companion) / FILE, {"schema": SCHEMA, "approved": items,
                                            **({"dismissed": dismissed} if dismissed else {})})


def _offered(companion: Path, ref: str) -> Optional[Dict[str, Any]]:
    """A current proposal the owner has not hidden."""
    if ref in _dismissed(companion):
        return None
    return next((a for a in propose(companion) if a["id"] == ref), None)


def approve(companion: Path, ref: Optional[str] = None, argv: Optional[List[str]] = None, title: str = "",
            cwd: str = "", outward: bool = True) -> Dict[str, Any]:
    """Owner: pin a proposed action by its id, or (CLI only) a command the owner typed. A typed
    command is taken as reaching outside unless the owner says otherwise."""
    companion = Path(companion)
    if ref:
        match = _offered(companion, ref)
        if match is None:
            raise ValueError(f"Нет предложенного действия {ref}")
        entry = dict(match)
    elif argv is not None:
        clean, folder = checks._clean_argv(argv), checks._clean_cwd(cwd)
        entry = _entry(clean, (title or " ".join(clean))[:200], folder, "владелец", bool(outward))
    else:
        raise ValueError("Укажите id предложенного действия или команду")
    entry["approved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _store:
        _save(companion, [a for a in _read(companion) if a["id"] != entry["id"]] + [entry])
    return entry


def _idle(companion: Path, ref: str) -> None:
    if any(r["action"] == ref and r["state"] == "running" for r in runs(companion)):
        raise ValueError("Действие сейчас выполняется: дождитесь конца или остановите его")


def revoke(companion: Path, ref: str) -> None:
    """Owner: unpin an action; a proposed one is offered again."""
    with _store:
        items = _read(companion)
        rest = [a for a in items if a["id"] != ref]
        if len(rest) == len(items):
            raise ValueError(f"Действие {ref} не разрешено")
        _idle(companion, ref)
        _save(companion, rest)


def dismiss(companion: Path, ref: str) -> None:
    """Owner: «не нужно» — the proposal is not offered again until he brings it back."""
    match = _offered(companion, ref)
    with _store:
        if any(a["id"] == ref for a in _read(companion)):
            raise ValueError("Действие закреплено: сначала открепите его")
        if match is None:
            raise ValueError(f"Нет предложенного действия {ref}")
        _idle(companion, ref)
        hidden = [d for d in _dismissed(companion).values() if d["id"] != ref]
        _save(companion, dismissed=hidden + [{"id": ref, "title": match["title"], "argv": match["argv"],
                                              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}])


def restore(companion: Path, ref: str) -> None:
    """Owner: offer a hidden proposal again."""
    with _store:
        hidden = _dismissed(companion)
        if ref not in hidden:
            raise ValueError(f"Действие {ref} не скрыто")
        _save(companion, dismissed=[d for d in hidden.values() if d["id"] != ref])


# ---- runs ----------------------------------------------------------------------------------------------

def _run_file(companion: Path, run_id: str) -> Path:
    if not RUN_ID.match(run_id):
        raise ValueError(f"Нет такого запуска: {run_id}")
    return Path(companion) / RUNS / f"{run_id}.json"


def _load_run(path: Path) -> Optional[Dict[str, Any]]:
    # Asked before the file is read: a run leaves _running only after its result is in the file (_watch).
    with _guard:
        ours = path.stem in _running
    try:
        record = json.loads(read_settled(path) or b"null")
    except (OSError, ValueError):
        return None
    if record is None:
        return None
    if record.get("state") == "running" and not ours and not pid_alive(int(record.get("pid") or 0)):
        # Started by a Studio that is gone: nobody can say how it ended.
        record.update(state="interrupted", note="BuildBible была закрыта, пока действие выполнялось")
        ch._write_json(path, record)
    return record


def runs(companion: Path) -> List[Dict[str, Any]]:
    """Every run of the project's actions, the newest first."""
    folder = Path(companion) / RUNS
    records = [_load_run(p) for p in folder.glob("run-*.json")] if folder.is_dir() else []
    return sorted((r for r in records if r), key=lambda r: r.get("started_at", ""), reverse=True)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("oem" if os.name == "nt" else "utf-8", "replace")


def output_tail(companion: Path, run_id: str, limit: int = TAIL) -> str:
    log = _run_file(companion, run_id).with_suffix(".log")
    try:
        with log.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - limit))
            return _decode(stream.read())
    except OSError:
        return ""


def run_state(companion: Path, run_id: str) -> Dict[str, Any]:
    """A run with the end of its output: what the owner sees while it goes and after it."""
    record = _load_run(_run_file(companion, run_id))
    if record is None:
        raise ValueError(f"Нет такого запуска: {run_id}")
    return {**record, "output": output_tail(companion, run_id)}


def listing(companion: Path) -> Dict[str, Any]:
    """Pinned actions and what BuildBible proposes from the project's files, each with its last run
    (a proposal can be run once without pinning); the proposals the owner hid; the scripts looked at
    and not offered, with why."""
    approved = _read(companion)
    last: Dict[str, Dict[str, Any]] = {}
    for record in runs(companion):
        last.setdefault(record["action"], record)
    allowed = {a["id"] for a in approved}
    hidden = _dismissed(companion)
    found = scan(companion)
    offered = [a for a in found["proposed"] if a["id"] not in allowed]
    return {"approved": [{**a, "last": last.get(a["id"])} for a in approved],
            "proposed": [{**a, "last": last.get(a["id"])} for a in offered if a["id"] not in hidden],
            "dismissed": [a for a in offered if a["id"] in hidden],
            "skipped": found["skipped"]}


def _pump(stream, log, lock: threading.Lock) -> None:
    # read1: whatever has arrived, not a full block — the owner reads the output while the action goes.
    for chunk in iter(lambda: stream.read1(4096), b""):
        with lock:
            log.write(chunk)
            log.flush()


def _watch(companion: Path, record: Dict[str, Any], tree: Tree, log_path: Path, temp: Path, timeout: int) -> None:
    started = time.monotonic()
    lock, note = threading.Lock(), None
    with log_path.open("ab") as log:
        pumps = [threading.Thread(target=_pump, args=(stream, log, lock), daemon=True)
                 for stream in (tree.proc.stdout, tree.proc.stderr)]
        for pump in pumps:
            pump.start()
        try:
            tree.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:  # the action took longer than it may
            note = f"остановлено: не закончилось за {timeout} с"
            tree.kill()
        for pump in pumps:
            pump.join(timeout=5)
    exit_code = tree.proc.returncode
    tree.close()
    shutil.rmtree(temp, ignore_errors=True)
    with _guard:
        cancelled = record["id"] in _cancelled
    state = "cancelled" if cancelled else "done" if exit_code == 0 and note is None else "failed"
    record.update(state=state, exit=exit_code, seconds=round(time.monotonic() - started, 1),
                  finished_at=ch._now(), **({"note": note} if note else {}))
    try:
        ch._write_json(Path(companion) / RUNS / f"{record['id']}.json", record)
    finally:
        with _guard:
            _running.pop(record["id"], None)
            _cancelled.discard(record["id"])
    kind = {"done": "action_done", "failed": "action_failed", "cancelled": "action_cancelled"}[state]
    mark = {"done": "✓", "failed": "✗", "cancelled": "■"}[state]
    code = "" if exit_code is None else f"код {exit_code}, "
    try:
        ch._record(Path(companion), record["by"], kind, None,
                   f"{mark} {record['title']} ({code}{record['seconds']} с)" + (f" — {note}" if note else ""),
                   ref=record["id"], action=record["action"], exit=exit_code, outward=record["outward"] or None)
    except (OSError, ValueError):
        pass  # the run is recorded in its own file; a damaged journal must not hide the result


def start(companion: Path, ref: str, confirm: bool = False, by: str = "owner", wait: bool = False,
          timeout: int = DEFAULT_TIMEOUT) -> Dict[str, Any]:
    """Start a pinned action, or run a proposal once. Returns at once with the run (``state:
    running``); with ``wait`` — when it has ended. ``confirm`` is the owner's word for THIS run: an
    outward action and a proposal he has not pinned start only with it."""
    companion = Path(companion)
    action = next((a for a in _read(companion) if a["id"] == ref), None)
    once = action is None
    if once:
        action = _offered(companion, ref)
        if action is None:
            raise ValueError(f"Действие {ref} не разрешено владельцем")
        if not confirm:
            raise ValueError(f"«{action['title']}» не закреплено: подтвердите разовый запуск")
    if action.get("outward") and not confirm:
        raise ValueError(f"«{action['title']}» действует за пределами этого компьютера: подтвердите запуск")
    if any(r["action"] == ref and r["state"] == "running" for r in runs(companion)):
        raise ValueError(f"«{action['title']}» уже выполняется")
    cwd = checks.checked_cwd(companion, None, action.get("cwd", ""))
    run_id = "run-" + uuid.uuid4().hex[:12]
    folder = companion / RUNS
    folder.mkdir(parents=True, exist_ok=True)
    temp = companion / "tmp" / run_id
    temp.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)}
    argv = list(action["argv"])
    program = program_path(argv[0], env) or argv[0]
    record = {"id": run_id, "action": ref, "title": action["title"], "argv": argv, "cwd": str(cwd), "by": by,
              "outward": bool(action.get("outward")), "started_at": ch._now(), "state": "running",
              **({"once": True} if once else {})}
    log_path = folder / f"{run_id}.log"
    log_path.write_bytes(b"")
    try:
        tree = Tree([program, *argv[1:]], str(cwd), env)
    except OSError as exc:
        shutil.rmtree(temp, ignore_errors=True)
        log_path.unlink(missing_ok=True)
        raise ValueError(f"«{action['title']}» не запустилось: {exc.strerror or exc}") from exc
    if tree.proc.stdin is not None:  # nothing is typed into an action: it must not wait for input
        try:
            tree.proc.stdin.close()
        except OSError:
            pass
    record["pid"] = tree.pid
    with _guard:
        _running[run_id] = tree
    ch._write_json(folder / f"{run_id}.json", record)
    watcher = threading.Thread(target=_watch, args=(companion, record, tree, log_path, temp, timeout), daemon=not wait)
    watcher.start()
    if wait:
        watcher.join()
    return run_state(companion, run_id)


def cancel(companion: Path, run_id: str) -> Dict[str, Any]:
    """Stop a run this BuildBible started. A run of another process is not touched."""
    record = run_state(companion, run_id)
    if record["state"] != "running":
        return record
    with _guard:
        tree = _running.get(run_id)
        if tree is not None:
            _cancelled.add(run_id)
    if tree is None:
        raise ValueError("Это действие запущено не из этого окна BuildBible: остановить его отсюда нельзя")
    tree.kill()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        record = run_state(companion, run_id)
        if record["state"] != "running":
            break
        time.sleep(0.1)
    return record
