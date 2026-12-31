"""Read-only inventory of an existing project (onboarding step ``observe``).

Guarantees and limits:

* The observed project is never written. Git is queried with
  ``--no-optional-locks`` so that even ``git status`` does not refresh the
  index. A before/after stat snapshot (path, size, mtime) of every visited
  file is part of the report; it detects writes during the scan, it is not a
  content hash.
* Detection is heuristic and conservative. Every finding carries the evidence
  it was based on and a confidence. Conflicts and gaps become explicit
  questions for the owner instead of silent guesses.
* Only generic vocabulary is used (English and Russian project-management
  words). No project, product or tool of a particular owner is hard-coded.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:
    import tomli as tomllib  # Python 3.10 compatibility
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlsplit

SCHEMA = "buildbible.onboarding.observe/1"

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".tox", ".next", ".nuxt", ".cache", ".gradle", ".idea", ".vs", "site-packages",
    "Library", "Temp", "Logs", "obj", ".pio", ".turbo", "coverage", ".parcel-cache",
    # Always-generated folders of other ecosystems, safe to skip anywhere.
    ".nuget", "DerivedData", "__MACOSX", ".godot", ".terraform", ".svelte-kit", ".angular",
    ".dart_tool", ".stack-work", ".hypothesis", "htmlcov", ".eggs", ".sass-cache", ".vercel",
    "_ReSharper.Caches",
}
# Folders skipped by the filesystem walk only when a sibling file proves the
# ecosystem: a bare ``build``/``packages``/``bin`` may hold real sources (JS
# monorepo, Makefile project, shell scripts). Value = marker files: a leading
# dot means "any file with this suffix", otherwise an exact file name; an empty
# tuple means "always skip". When git lists the files this table is not used:
# what git tracks is the owner's own declaration of sources.
_DOTNET = (".sln", ".csproj", ".vbproj", ".fsproj")
_MANIFESTS = _DOTNET + ("package.json", "pyproject.toml", "setup.py", "Cargo.toml", "build.gradle",
                        "build.gradle.kts", "pom.xml", "CMakeLists.txt", "pubspec.yaml", "go.mod")
CONTEXT_SKIP_DIRS: Dict[str, Tuple[str, ...]] = {
    "bin": _DOTNET, "packages": _DOTNET, "TestResults": (),
    "build": _MANIFESTS, "dist": _MANIFESTS, "out": _MANIFESTS,
    "target": ("Cargo.toml", "pom.xml", "build.sbt"),
    "Binaries": (".uproject",), "Intermediate": (".uproject",), "Saved": (".uproject",),
    "DerivedDataCache": (".uproject",),
}
MAX_FILES = 200_000
MAX_TEXT_BYTES = 2 * 1024 * 1024

ARCHIVE_SEGMENT = re.compile(r"^(_?archives?|old_?archive|archived|legacy([-_].*)?|deprecated|attic)$", re.I)
TEMPLATE_NAME = re.compile(r"template|шаблон", re.I)

# Generic vocabulary. Order matters: the first matching kind wins.
NAME_KINDS: List[Tuple[str, re.Pattern]] = [
    ("decisions", re.compile(r"(^|[^a-z])adr([^a-z]|$)|decision|решени", re.I)),
    ("questions", re.compile(r"question|вопрос|open[-_ ]?issues|clarification", re.I)),
    ("ideas", re.compile(r"(^|[^a-z])ideas?([^a-z]|$)|идея|идеи|brainstorm", re.I)),
    ("queue", re.compile(r"task|todo|backlog|handoff|roadmap|pending|задач|бэклог|очеред", re.I)),
]
QUEUE_DIR = re.compile(r"^(tasks?|issues|backlog|todo|задачи)$", re.I)
DECISION_DIR = re.compile(r"^(adrs?|decisions?|решения)$", re.I)
IDEA_DIR = re.compile(r"^(ideas?|идеи|brainstorm(ing)?)$", re.I)

CHECKBOX = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\[([ xX~!\-/?])\]\s+")
CHECKBOX_STATUS = {" ": "open", "x": "done", "X": "done", "~": "in_progress", "/": "in_progress",
                   "!": "blocked", "-": "cancelled", "?": "question"}
STATUS_LINE = re.compile(r"(?:статус|status|состояние|state)\W{0,6}[:：][\s*_`\[]*([\wа-яё][\wа-яё -]{1,39}?)[\s*_`\]]*$", re.I | re.M)
ADR_HEADING = re.compile(r"^#{1,4}\s*(?:ADR|D)[-_ ]?\d+", re.I | re.M)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.M)
GENERATED = re.compile(r"(сгенерирован|generated (?:by|from)|auto-?generated|do not edit|не редактир)", re.I)
SOURCE_HINT = re.compile(r"(?:источник|source)\s*[:：]\s*`?([^\s`]+)", re.I)

INSTRUCTION_NAMES = {"agents.md", "claude.md", "codex.md", "gemini.md", ".cursorrules", "copilot-instructions.md"}
DOC_INDEX_NAMES = {"readme.md", "index.md", "start_here.md", "00_start_here.md", "map.md"}
PRIVATE_DIR = re.compile(r"^(\.docs|\.private|private|secret|internal-docs)$", re.I)

SCRIPT_ROLES: List[Tuple[str, re.Pattern]] = [
    ("check", re.compile(r"(^|[-_.])(check|verify|validate|audit|lint|test|doctor|smoke|gate)", re.I)),
    ("build", re.compile(r"(^|[-_.])(build|package|pack|export|deliver|compile|bundle)", re.I)),
    ("release", re.compile(r"(^|[-_.])(deploy|release|publish|cutover)", re.I)),
    ("run", re.compile(r"(^|[-_.])(run|start|serve|launch|preview|stop)", re.I)),
    ("setup", re.compile(r"(^|[-_.])(install|setup|init|bootstrap|sync)", re.I)),
    ("maintenance", re.compile(r"(^|[-_.])(backup|restore|migrate|import|convert|fix|clean)", re.I)),
]
SCRIPT_EXT = {".py", ".sh", ".ps1", ".js", ".cjs", ".mjs", ".ts", ".cmd", ".bat"}
BUILD_FILES = {"dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
               "makefile", "platformio.ini", "pyproject.toml", "package.json", "setup.py", "cargo.toml",
               "go.mod", "pom.xml", "build.gradle", "cmakelists.txt", "pnpm-workspace.yaml"}
TEST_CONFIGS = {"pytest.ini", "tox.ini", "vitest.config.ts", "vitest.config.js", "jest.config.js",
                "jest.config.ts", "playwright.config.ts", "playwright.config.js", "karma.conf.js"}
# Package scripts that check the work (the same names the checks list proposes).
CHECK_SCRIPT = re.compile(r"^(test|lint|typecheck|check|verify|build)(:.+)?$", re.I)
# Signs that a sub-folder is a project of its own (a vendored copy, a snapshot of another repository).
LICENSE_NAME = re.compile(r"^(licen[cs]e|copying)([-_.].*)?$", re.I)
README_NAME = re.compile(r"^readme(\.\w+)?$", re.I)
MANIFEST_NAME = re.compile(r"(^|[-_.])manifest\.(toml|json|ya?ml)$", re.I)


@dataclass
class Walk:
    root: Path
    files: List[Path] = field(default_factory=list)
    dirs: List[Path] = field(default_factory=list)
    truncated: bool = False


def _inside_scan_root(root: Path, path: Path) -> bool:
    """Reject links/junctions and paths resolving outside the source checkout.

    The read-only inventory must not dereference an unrelated private checkout
    merely because a work-register directory contains a link to it.
    """
    try:
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            return False
        resolved = path.resolve(strict=True)
        return resolved == root or root in resolved.parents
    except (OSError, RuntimeError, ValueError):
        return False


def _file_inside(root: Path, path: Path) -> bool:
    """A plain file of a folder that has been checked is inside; only a link needs the whole check."""
    try:
        info = path.lstat()
    except (OSError, ValueError):
        return False
    linked = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(stat.S_ISREG(info.st_mode) and not linked) or _inside_scan_root(root, path)


def _virtual_env(d: Path) -> bool:
    """``env`` is a Python environment only when it says so itself: ``docs/env`` is a folder of documents (V-178)."""
    try:
        return d.name == "env" and any((d / mark).exists() for mark in ("pyvenv.cfg", "conda-meta", "Scripts/activate", "bin/activate"))
    except OSError:
        return False


def _skip_by_context(name: str, siblings: List[str]) -> bool:
    markers = CONTEXT_SKIP_DIRS.get(name)
    if markers is None:
        return False
    if not markers:
        return True
    return any(f.endswith(m) if m.startswith(".") else f == m for f in siblings for m in markers)


def _is_checkout(d: Path) -> bool:
    """A directory with its own ``.git`` (folder, or file for worktrees/submodules)."""
    try:
        return (d / ".git").exists()
    except OSError:
        return False


def _git_listed_files(root: Path) -> Optional[List[str]]:
    """Tracked + untracked-not-ignored paths, read-only; ``None`` when git cannot say."""
    if not (root / ".git").exists():
        return None
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        out = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "ls-files", "-z", "--cached", "--others",
             "--exclude-standard"],
            # Never inherit the MCP stdin pipe: Git for Windows can wait on it
            # even for this noninteractive command.
            stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return sorted({os.fsdecode(p) for p in out.stdout.split(b"\0") if p})


Wanted = Optional[Callable[[str], bool]]  # by file name: a caller that needs one kind of files does not pay for the rest


def _walk_git(root: Path, listed: List[str], wanted: Wanted = None) -> Walk:
    result = Walk(root)
    good_dirs: Dict[Path, bool] = {root: True}

    def dir_ok(d: Path) -> bool:
        if d not in good_dirs:
            # A nested checkout (agent worktree, submodule, foreign clone) is not this project.
            good_dirs[d] = dir_ok(d.parent) and not _is_checkout(d) and not _virtual_env(d) and _inside_scan_root(root, d)
        return good_dirs[d]

    for rel in listed:
        parts = rel.split("/")
        if any(part in SKIP_DIRS for part in parts[:-1]) or (wanted and not wanted(parts[-1])):
            continue
        path = root.joinpath(*parts)
        # Gitlinks/submodules and files deleted from disk are not files here.
        if not dir_ok(path.parent) or not path.is_file() or not _file_inside(root, path):
            continue
        result.files.append(path)
        if len(result.files) >= MAX_FILES:
            result.truncated = True
            break
    used = set()
    for f in result.files:
        d = f.parent
        while d != root and d not in used:
            used.add(d)
            d = d.parent
    result.dirs = sorted(used)
    return result


def _walk_disk(root: Path, start: Path, result: Walk, wanted: Wanted = None) -> None:
    """Add the files under ``start`` as they lie on disk, with the skip rules of the whole walk."""
    for current, dirnames, filenames in os.walk(start):
        cur = Path(current)
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in SKIP_DIRS and not _skip_by_context(name, filenames)
            and _inside_scan_root(root, cur / name) and not _is_checkout(cur / name) and not _virtual_env(cur / name)
        )
        if cur != root:
            result.dirs.append(cur)
        for name in sorted(filenames):
            path = cur / name
            if wanted and not wanted(name) or not _file_inside(root, path):
                continue
            result.files.append(path)
            if len(result.files) >= MAX_FILES:
                result.truncated = True
                return


def _walk(root: Path, wanted: Wanted = None) -> Walk:
    listed = _git_listed_files(root)
    if listed is None:
        result = Walk(root)
        _walk_disk(root, root, result, wanted)
        return result
    result = _walk_git(root, listed, wanted)
    # A private docs folder at the top is often kept out of git on purpose (.docs, private): it is still
    # where the project's plans and task lists live, so it is read from disk. Only reading happens;
    # a folder called "secret" holds secrets, not documents, and stays unread.
    seen = {f.relative_to(root).parts[0] for f in result.files}
    try:
        tops = sorted(d for d in root.iterdir()
                      if PRIVATE_DIR.match(d.name) and d.name.lower() != "secret" and d.name not in seen)
    except OSError:
        tops = []
    for top in tops:
        if result.truncated:
            break
        if top.is_dir() and _inside_scan_root(root, top) and not _is_checkout(top):
            _walk_disk(root, top, result, wanted)
    result.dirs = sorted(set(result.dirs))
    return result


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


ARCHIVE_STEM = re.compile(r"(^|[-_])(archive|archived|legacy|old)([-_]|$)", re.I)


def _archived(rel: str) -> bool:
    parts = rel.split("/")
    return any(ARCHIVE_SEGMENT.match(part) for part in parts[:-1]) or bool(ARCHIVE_STEM.search(Path(parts[-1]).stem))


def _is_template(rel: str) -> bool:
    return any(TEMPLATE_NAME.search(part) for part in rel.split("/"))


def _read_text(path: Path) -> Optional[str]:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _snapshot(walk: Walk) -> Dict[str, Tuple[int, int]]:
    snap: Dict[str, Tuple[int, int]] = {}
    for path in walk.files:
        try:
            st = path.stat()
        except OSError:
            continue
        snap[_rel(walk.root, path)] = (st.st_size, st.st_mtime_ns)
    git_index = walk.root / ".git" / "index"
    if git_index.is_file():
        st = git_index.stat()
        snap[".git/index"] = (st.st_size, st.st_mtime_ns)
    return snap


# --------------------------------------------------------------------------- git

def _git_bytes(root: Path, *args: str) -> Optional[bytes]:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="")
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args],
                             capture_output=True, timeout=30, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _git(root: Path, *args: str) -> Optional[str]:
    out = _git_bytes(root, *args)
    return None if out is None else out.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()


def _safe_git_remote(remote: str) -> str:
    """Keep useful upstream identity but never copy Git credentials or local paths.

    Git allows HTTP credentials in userinfo and bearer-like query strings.
    A raw "git remote -v" is not safe to serialize into onboarding reports.
    """
    if "://" in remote:
        try:
            parsed = urlsplit(remote)
            if parsed.scheme.lower() not in {"https", "http", "ssh", "git"}:
                return "[local or unsupported remote]"
            host = parsed.hostname
            if not host:
                return "[invalid remote]"
            host = f"[{host}]" if ":" in host else host
            port = f":{parsed.port}" if parsed.port is not None else ""
            return f"{parsed.scheme.lower()}://{host}{port}{parsed.path}"
        except ValueError:
            return "[invalid remote]"
    # SCP-style SSH: git@github.com:owner/repo.git. The user part is omitted.
    scp = re.fullmatch(r"(?:[^@\\/\s]+@)?([A-Za-z0-9._-]+):([^?#\s]+)(?:[?#].*)?", remote)
    if scp:
        return f"{scp.group(1)}:{scp.group(2)}"
    # Filesystem remotes and unfamiliar syntax can contain private information.
    return "[local or unsupported remote]"


def _git_facts(root: Path) -> Dict[str, Any]:
    if _git(root, "rev-parse", "--is-inside-work-tree") != "true":
        return {"is_repository": False}
    status = _git(root, "status", "--porcelain")
    remotes = _git(root, "remote", "-v") or ""
    return {
        "is_repository": True,
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "head": _git(root, "rev-parse", "HEAD"),
        "is_shallow": _git(root, "rev-parse", "--is-shallow-repository") == "true",
        "uncommitted_entries": len(status.splitlines()) if status else 0,
        "remotes": sorted({_safe_git_remote(line.split()[1]) for line in remotes.splitlines() if len(line.split()) >= 2}),
    }


# ------------------------------------------------------------------- work items

def _name_kind(name: str) -> Optional[str]:
    stem = Path(name).stem
    for kind, pattern in NAME_KINDS:
        if pattern.search(stem):
            return kind
    return None


def _checkbox_counts(text: str) -> Counter:
    counts: Counter = Counter()
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = CHECKBOX.match(line)
        if m:
            counts[CHECKBOX_STATUS.get(m.group(1), "other")] += 1
    return counts


FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}")


def _frontmatter(text: str) -> Dict[str, str]:
    m = FRONTMATTER.match(text)
    if not m:
        return {}
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() and not k.startswith((" ", "-")) and v.strip():
            meta[k.strip().lower()] = v.strip().strip("'\"")
    return meta


def _norm_status(value: str) -> str:
    """'done 2026-07-27' -> 'done'; '**частично** — текст' -> 'частично'."""
    clean = re.sub(r"[*`\[\]]", "", value).strip().lower()
    word = re.split(r"[\s—–:,;(/]+", clean, maxsplit=1)[0] if clean else ""
    return word[:32] or "unknown"


def _table_items(text: str) -> Optional[Tuple[int, Counter]]:
    """Rows of the largest Markdown table that has a status-like column.

    A table without such a column is ordinary document content, not a register.
    """
    best: Optional[Tuple[int, Counter]] = None
    lines = text.splitlines()
    i = 0
    while i < len(lines) - 1:
        if lines[i].strip().startswith("|") and TABLE_SEP.match(lines[i + 1]):
            header = [c.strip().lower() for c in lines[i].strip().strip("|").split("|")]
            col = next((n for n, h in enumerate(header) if re.search(r"статус|status|состояни|state", h)), None)
            rows: Counter = Counter()
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                if col is not None and col < len(cells):
                    rows[_norm_status(cells[col])] += 1
                j += 1
            total = sum(rows.values())
            if total and (best is None or total > best[0]):
                best = (total, rows)
            i = j
        else:
            i += 1
    return best


def _first_heading(text: str) -> Optional[str]:
    m = HEADING.search(text)
    return m.group(1)[:160] if m else None


def _status_of(text: str) -> Optional[str]:
    head = "\n".join(text.splitlines()[:40])
    m = STATUS_LINE.search(head)
    return _norm_status(m.group(1)) if m else None


def _structured_json_items(path: Path) -> Optional[Tuple[int, Counter]]:
    """A JSON file counts as a work register only if it holds records with a status."""
    text = _read_text(path)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except (ValueError, UnicodeError):
        return None
    candidates: List[Any] = []
    if isinstance(data, list):
        candidates = data
    elif isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                candidates = value
                break
    records = [r for r in candidates if isinstance(r, dict) and "status" in r]
    if not records or len(records) < max(1, len(candidates) // 2):
        return None
    return len(records), Counter(str(r.get("status")) for r in records)


def _register_items(text: str, rel: str, kind: str, entry: Dict[str, Any]) -> bool:
    """Count the items of a question/idea/decision file by the markup in catalog/registers.json."""
    from .registers import parse_markdown  # here, not at the top: registers imports this module
    items = parse_markdown(text, rel, kind)
    if not items:
        return False
    entry.update(items=len(items), by_status=dict(Counter(i["status"] for i in items)),
                 evidence="items by the register markup catalog")
    return True


def _nested_projects(walk: Walk) -> List[Dict[str, Any]]:
    """Sub-folders that are projects of their own: vendored copies, snapshots of other repositories.

    A folder counts when it has its own agent instructions and at least two more signs of a
    separate project: a licence, a readme, its own .gitignore, a build file or a manifest. Its
    queue, instructions and tests belong to that project, not to the one observed.
    """
    root = walk.root
    names: Dict[Path, set] = {}
    for f in walk.files:
        names.setdefault(f.parent, set()).add(f.name.lower())
    top = names.pop(root, set())
    if not (top & INSTRUCTION_NAMES or top & BUILD_FILES or any(README_NAME.match(n) for n in top)):
        return []  # a bare folder holding a project and its copies: which one is the project is the owner's call
    found: List[Dict[str, Any]] = []
    for d in sorted(names, key=lambda p: (len(p.parts), str(p))):
        rel = _rel(root, d)
        if any(part.startswith(".") for part in rel.split("/")) or _nested_of(rel, [n["path"] for n in found]):
            continue  # client folders (.github, .claude) are this project's; only the outermost copy counts
        low = names[d]
        instructions = sorted(low & INSTRUCTION_NAMES)
        if not instructions:
            continue
        signs = []
        signs += sorted(n for n in low if LICENSE_NAME.match(n))[:1]
        signs += sorted(n for n in low if README_NAME.match(n))[:1]
        signs += [".gitignore"] if ".gitignore" in low else []
        signs += sorted(n for n in low if n in BUILD_FILES or MANIFEST_NAME.search(n))[:1]
        if len(signs) >= 2:
            found.append({"path": rel, "evidence": instructions[:1] + signs})
    return found


def _nested_of(rel: str, nested: List[str]) -> Optional[str]:
    """The nested project a path belongs to, if any."""
    return next((n for n in nested if rel == n or rel.startswith(n + "/")), None)


def _work_registers(walk: Walk, nested: Optional[List[str]] = None) -> Dict[str, List[Dict[str, Any]]]:
    if nested is None:
        nested = [n["path"] for n in _nested_projects(walk)]
    found = _registers_found(walk)
    for entries in found.values():
        for entry in entries:
            if isinstance(entry, dict):
                inside = _nested_of(entry["path"], nested)
                if inside:
                    entry["nested_in"] = inside
    return found


def _registers_found(walk: Walk) -> Dict[str, List[Dict[str, Any]]]:
    root = walk.root
    found: Dict[str, List[Dict[str, Any]]] = {"queue": [], "questions": [], "decisions": [], "ideas": [], "briefs": []}
    templates: List[str] = []
    dir_owned: set = set()
    checked_files = set(walk.files)

    # Directory registers: one file per item.
    for d in walk.dirs:
        rel = _rel(root, d)
        is_queue_dir, is_decision_dir = bool(QUEUE_DIR.match(d.name)), bool(DECISION_DIR.match(d.name))
        is_idea_dir = bool(IDEA_DIR.match(d.name))
        if not (is_queue_dir or is_decision_dir or is_idea_dir):
            continue
        # Only read files that passed _walk's source-boundary checks. Re-globbing
        # and using is_file() directly would follow Markdown symlinks.
        items = sorted(f for f in checked_files if f.parent == d and f.suffix == ".md")
        live = [f for f in items if not TEMPLATE_NAME.search(f.name) and f.stem.lower() not in {"readme", "index"}]
        if len(live) < 2:
            continue
        # A directory of registers (e.g. CURRENT_TASKS.md, BACKLOG.md) is not a
        # one-item-per-file directory: its files are examined individually.
        if is_queue_dir and sum(1 for f in live if _name_kind(f.name)) * 2 >= len(live):
            continue
        statuses: Counter = Counter()
        sample = []
        for f in live:
            text = _read_text(f) or ""
            statuses[_status_of(text) or "unknown"] += 1
            if len(sample) < 5:
                sample.append({"path": _rel(root, f), "title": _first_heading(text)})
        dir_owned.update(_rel(root, f) for f in items)
        evidence = f"directory '{d.name}' holds {len(live)} item files"
        # Many projects keep statuses in an index table (README/INDEX) next to the item files.
        for index_name in ("README.md", "INDEX.md", "readme.md", "index.md"):
            index_file = d / index_name
            table = _table_items(_read_text(index_file) or "") if index_file in checked_files else None
            if table and table[0] * 2 >= len(live):
                statuses, evidence = table[1], evidence + f"; statuses from the index table in {index_name}"
                break
        found["decisions" if is_decision_dir else "ideas" if is_idea_dir else "queue"].append({
            "path": rel, "layout": "directory", "items": len(live), "by_status": dict(statuses),
            "archived": _archived(rel + "/x"), "sample": sample, "evidence": evidence,
        })

    # File registers.
    for f in walk.files:
        rel = _rel(root, f)
        if rel in dir_owned or f.suffix.lower() not in {".md", ".json"}:
            continue
        kind = _name_kind(f.name)
        if kind is None:
            continue
        if _is_template(rel):
            templates.append(rel)
            continue
        entry: Dict[str, Any] = {"path": rel, "layout": "file", "archived": _archived(rel)}
        if f.suffix.lower() == ".json":
            structured = _structured_json_items(f)
            if structured is None:
                continue  # data that merely shares a word with a register, e.g. content files
            entry.update(items=structured[0], by_status=dict(structured[1]), evidence="JSON records with a status field")
        else:
            text = _read_text(f)
            if text is None:
                continue
            meta = _frontmatter(text)
            boxes = _checkbox_counts(text)
            adrs = len(ADR_HEADING.findall(text))
            table = _table_items(text)
            headings = len(HEADING.findall(text))
            if kind == "decisions" and adrs:
                entry.update(items=adrs, evidence=f"{adrs} ADR headings")
            elif boxes and (not table or sum(boxes.values()) >= table[0]):
                entry.update(items=sum(boxes.values()), by_status=dict(boxes), evidence="checkbox items")
            elif table and table[0] >= 2:
                entry.update(items=table[0], by_status=dict(table[1]), evidence="table rows")
            elif kind in ("questions", "decisions", "ideas") and _register_items(text, rel, kind, entry):
                pass
            else:
                entry.update(items=None, headings=headings, evidence="name only; no item markup recognised")
                if kind == "queue":
                    kind = "briefs"  # a single task/handoff/plan document, not a register
            entry["title"] = _first_heading(text)
            status = meta.get("status") or _status_of(text)
            if status:
                entry["document_status"] = status
            if meta:
                entry["frontmatter"] = {k: meta[k] for k in ("id", "doc_type", "authority", "status", "owner") if k in meta}
        found[kind].append(entry)

    for kind in found:
        found[kind].sort(key=lambda e: (e["archived"], -(e.get("items") or 0), e["path"]))
    found["templates"] = sorted(templates)  # type: ignore[assignment]
    return found


# ------------------------------------------------------------------ agent setup

def _client_of(rel: str) -> str:
    top = rel.split("/")[0].lower()
    return {".claude": "claude", ".codex": "codex", ".agents": "codex", ".cursor": "cursor",
            ".gemini": "gemini", ".github": "copilot"}.get(top, "project")


def _skill_meta(path: Path) -> Dict[str, Optional[str]]:
    text = _read_text(path) or ""
    name = desc = None
    if text.startswith("---"):
        block = text.split("---", 2)[1] if text.count("---") >= 2 else ""
        for line in block.splitlines():
            if line.lower().startswith("name:"):
                name = line.split(":", 1)[1].strip().strip("'\"")
            elif line.lower().startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip("'\"")[:200]
    return {"name": name or path.parent.name, "description": desc}


def _agent_setup(walk: Walk) -> Dict[str, Any]:
    root = walk.root
    instructions, skills, agents, hooks, mcp = [], [], [], [], []
    for f in walk.files:
        rel = _rel(root, f)
        low = f.name.lower()
        if low in INSTRUCTION_NAMES and not _archived(rel):
            text = _read_text(f) or ""
            head = "\n".join(text.splitlines()[:12])
            generated = bool(GENERATED.search(head))
            src = SOURCE_HINT.search(head) if generated else None
            instructions.append({"path": rel, "lines": text.count("\n") + 1, "generated": generated,
                                 "source": src.group(1).rstrip(".,;:)") if src else None,
                                 "imports": re.findall(r"^@(\S+)", text, re.M)[:10]})
        elif low == "skill.md" and "/skills/" in f"/{rel}" and not _archived(rel):
            skills.append({"path": rel, "client": _client_of(rel), **_skill_meta(f)})
        elif ("/agents/" in f"/{rel}") and rel.split("/")[0] in {".claude", ".codex"} and f.suffix in {".md", ".toml"}:
            agents.append({"path": rel, "client": _client_of(rel), "name": f.stem})
        elif rel in {".codex/hooks.json", ".claude/settings.json", ".claude/settings.local.json"} or rel.startswith((".githooks/", ".husky/")):
            entry: Dict[str, Any] = {"path": rel, "client": _client_of(rel) if not rel.startswith((".githooks", ".husky")) else "git"}
            if f.suffix == ".json":
                try:
                    data = json.loads(_read_text(f) or "{}")
                    entry["events"] = sorted((data.get("hooks") or {}).keys())
                except ValueError:
                    entry["events"] = None
            hooks.append(entry)
        elif low in {".mcp.json", "mcp.json"}:
            try:
                data = json.loads(_read_text(f) or "{}")
                servers = sorted((data.get("mcpServers") or data.get("servers") or {}).keys())
            except ValueError:
                servers = None
            mcp.append({"path": rel, "servers": servers})
    return {"instructions": instructions, "skills": sorted(skills, key=lambda s: s["path"]),
            "agent_profiles": agents, "hooks": [h for h in hooks if h.get("events") != [] or h["client"] == "git"],
            "mcp": mcp}


# --------------------------------------------------------------------- pipeline

def _workflow_summary(path: Path) -> Dict[str, Any]:
    text = _read_text(path) or ""
    jobs, steps, in_jobs = [], [], False
    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^\S", line):
            in_jobs = False
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if in_jobs and m:
            jobs.append(m.group(1))
        s = re.match(r"^\s+-\s+name:\s*(.+?)\s*$", line)
        if s:
            steps.append(s.group(1).strip("'\""))
    return {"jobs": jobs, "steps": steps[:40]}


def _script_role(name: str) -> str:
    for role, pattern in SCRIPT_ROLES:
        if pattern.search(Path(name).stem):
            return role
    return "other"


def _pipeline(walk: Walk, nested: Optional[List[str]] = None) -> Dict[str, Any]:
    root = walk.root
    ci, scripts, build_files, test_configs, test_dirs = [], [], [], [], set()
    package_scripts: Dict[str, Dict[str, str]] = {}
    platform_envs: Dict[str, List[str]] = {}
    for f in walk.files:
        rel = _rel(root, f)
        low = f.name.lower()
        parts = rel.split("/")
        if _archived(rel) or _nested_of(rel, nested or []):
            continue  # a nested project's commands and tests check that project, not this one
        if rel.startswith(".github/workflows/") and f.suffix in {".yml", ".yaml"}:
            ci.append({"path": rel, **_workflow_summary(f)})
        elif low in {".gitlab-ci.yml", "azure-pipelines.yml", "jenkinsfile"}:
            ci.append({"path": rel, "jobs": [], "steps": []})
        if len(parts) <= 3 and parts[0].lower() in {"scripts", "tools", "bin"} and f.suffix.lower() in SCRIPT_EXT:
            scripts.append({"path": rel, "role": _script_role(f.name)})
        elif len(parts) == 1 and f.suffix.lower() in SCRIPT_EXT and f.suffix.lower() not in {".ts", ".js"}:
            scripts.append({"path": rel, "role": _script_role(f.name)})
        if low in BUILD_FILES and len(parts) <= 2:
            build_files.append(rel)
            if low == "package.json":
                try:
                    data = json.loads(_read_text(f) or "{}")
                    if data.get("scripts"):
                        package_scripts[rel] = {k: str(v)[:160] for k, v in data["scripts"].items()}
                except ValueError:
                    pass
            elif low == "platformio.ini":
                platform_envs[rel] = re.findall(r"^\[env:([^\]]+)\]", _read_text(f) or "", re.M)
            elif low == "pyproject.toml":
                try:
                    data = tomllib.loads(_read_text(f) or "")
                    entry = data.get("project", {}).get("scripts")
                    if entry:
                        package_scripts[rel] = {k: str(v) for k, v in entry.items()}
                except (tomllib.TOMLDecodeError, ValueError):
                    pass
        if low in TEST_CONFIGS:
            test_configs.append(rel)
        for depth, part in enumerate(parts[:-1]):
            if part.lower() in {"tests", "test", "__tests__", "spec"}:
                test_dirs.add("/".join(parts[: depth + 1]))
                break
    roles = Counter(s["role"] for s in scripts)
    return {"ci": ci, "scripts": scripts[:200], "script_roles": dict(roles), "package_scripts": package_scripts,
            "platform_envs": platform_envs, "build_files": sorted(build_files),
            "test_configs": sorted(test_configs), "test_dirs": sorted(test_dirs)[:30]}


# ----------------------------------------------------------------- docs & lang

def _docs(walk: Walk, nested: Optional[List[str]] = None) -> Dict[str, Any]:
    root = walk.root
    md = [f for f in walk.files if f.suffix.lower() == ".md"]
    live = [f for f in md if not _archived(_rel(root, f))]
    index = [_rel(root, f) for f in live if f.name.lower() in DOC_INDEX_NAMES and len(_rel(root, f).split("/")) <= 3]
    # A nested project's folders (e.g. a source layout with Public/Private) are not this project's private docs.
    private = sorted({_rel(root, d) for d in walk.dirs
                      if PRIVATE_DIR.match(d.name) and not _nested_of(_rel(root, d), nested or [])})
    archives = sorted({_rel(root, d) for d in walk.dirs if ARCHIVE_SEGMENT.match(d.name)})
    top = Counter(_rel(root, f).split("/")[0] for f in live if "/" in _rel(root, f))
    return {"markdown_files": len(md), "markdown_live": len(live), "index_files": sorted(index)[:30],
            "private_roots": private, "archive_roots": archives[:30],
            "top_doc_dirs": dict(top.most_common(10))}


def _languages(walk: Walk) -> Dict[str, int]:
    exts = Counter(f.suffix.lower() for f in walk.files if f.suffix)
    return dict(exts.most_common(15))


def _components(walk: Walk) -> List[Dict[str, Any]]:
    """What the project carries, by data-driven signals (P.1). Imported here: detect imports this module."""
    from .detect import detect
    return detect(walk)


def _catalog_digest() -> str:
    from .detect import catalog_digest
    return catalog_digest()


# ------------------------------------------------------------------ questions

NO_QUEUE_QUESTION = ("Где вы ведёте список задач? В файлах проекта он не нашёлся. Если его ещё нет, заводить файл не нужно: "
                     "задачи можно записывать прямо здесь, в Студии.")
NESTED_ONLY_QUESTION = ("Где вы ведёте список задач? Своего у проекта в файлах нет: нашлись только списки вложенных проектов — "
                        "копий других проектов внутри этого, они к нему не относятся.")


def _owner_questions(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    qs: List[Dict[str, Any]] = []
    live_queues = [q for q in report["registers"]["queue"] if not q["archived"] and not q.get("nested_in")]
    nested_queues = [q for q in report["registers"]["queue"] if not q["archived"] and q.get("nested_in")]
    declared = [q for q in live_queues if q["declared_in"]]
    if not live_queues and nested_queues:
        qs.append({"topic": "queue", "question": NESTED_ONLY_QUESTION,
                   "options": [f"{q['path']} ← вложенный проект {q['nested_in']}" for q in nested_queues[:10]]})
    elif not live_queues:
        qs.append({"topic": "queue", "question": NO_QUEUE_QUESTION, "options": []})
    elif len(live_queues) > 1:
        hint = (f" Инструкции агентов ссылаются на: {', '.join(q['path'] for q in declared)}." if declared else "")
        qs.append({"topic": "queue", "question": "Найдено несколько живых очередей. Какая из них каноническая, а какие — планы, дорожные карты или история?" + hint,
                   "options": [q["path"] + (" ← в инструкциях агентов" if q["declared_in"] else "") for q in live_queues[:10]]})
    archived = [q["path"] for kind in ("queue", "briefs") for q in report["registers"][kind] if q["archived"]]
    if archived:
        qs.append({"topic": "archive", "question": "Очереди в архивных каталогах считаются историей и не импортируются. Верно?",
                   "options": archived[:10]})
    generated = [i for i in report["agent_setup"]["instructions"] if i["generated"] and not i.get("nested_in")]
    if generated:
        qs.append({"topic": "agent_instructions",
                   "question": "Инструкции агентов генерируются. BuildBible будет дописывать свой блок в источник генератора, а не в копии. Подтвердите источник.",
                   "options": [f"{i['path']} ← {i['source'] or 'источник не указан'}" for i in generated]})
    copies: Dict[str, List[str]] = {}
    for skill in report["agent_setup"]["skills"]:
        if not skill.get("nested_in"):
            copies.setdefault(skill["name"], []).append(skill["path"])
    duplicated = {name: paths for name, paths in copies.items() if len(paths) > 1}
    if duplicated:
        sample = sorted(duplicated)[:8]
        qs.append({"topic": "skill_copies",
                   "question": f"{len(duplicated)} skills существуют в нескольких копиях для разных клиентов. "
                               "Какая копия — источник, а какие генерируются из неё?",
                   "options": [f"{name}: {', '.join(duplicated[name])}" for name in sample]})
    if report["docs"]["private_roots"]:
        qs.append({"topic": "privacy", "question": "Найдены приватные корни. Подключать их отдельным источником с ограниченным доступом?",
                   "options": report["docs"]["private_roots"]})
    unparsed = [q["path"] for q in report["registers"]["questions"]
                if not q["archived"] and not q.get("nested_in") and q.get("items") is None]
    if unparsed:
        qs.append({"topic": "format", "question": "Документы похожи на реестры вопросов, но разметка пунктов не распознана. Как в них отмечается открытый и закрытый вопрос?",
                   "options": unparsed[:10]})
    pipe = report["pipeline"]
    if not pipe["ci"]:
        commands = [f"{rel}: {name}" for rel, scripts in sorted(pipe.get("package_scripts", {}).items())
                    for name in sorted(scripts) if CHECK_SCRIPT.match(name)]
        suggested = [f"{c['title']}: {' '.join(c['argv'])}" for comp in report.get("components", [])
                     for c in comp.get("checks", [])]
        found = commands + suggested + pipe["test_configs"] + pipe.get("test_dirs", [])
        if found:
            qs.append({"topic": "pipeline",
                       "question": "CI нет, но в проекте есть команды и тесты для проверки. Какие из них считать "
                                   "проверками BuildBible (одобряются на вкладке «Инструменты», раздел «Проверки проекта»)?",
                       "options": found[:12]})
        else:
            qs.append({"topic": "pipeline", "question": "Как вы проверяете, что всё получилось? Автоматических проверок в проекте не нашлось.",
                       "options": ["Смотрю или пробую сам", "Показываю другим людям", "Проверяет агент", "Проверки есть, но в другом месте"]})
    return qs


def _mark_declared(root: Path, report: Dict[str, Any]) -> None:
    """A register named in the agents' instructions is the strongest canon signal.

    Only this project's instructions count: a nested project's own AGENTS.md declares its own
    queue. A register inside a nested project is this project's only when named by full path.
    """
    texts = {}
    for inst in report["agent_setup"]["instructions"]:
        if not inst.get("nested_in"):
            texts[inst["path"]] = _read_text(root / inst["path"]) or ""
    for kind in ("queue", "questions", "decisions", "ideas", "briefs"):
        for entry in report["registers"][kind]:
            name = entry["path"].rsplit("/", 1)[-1]
            by_name = len(name) > 6 and not entry.get("nested_in")
            entry["declared_in"] = sorted(p for p, t in texts.items() if entry["path"] in t or (by_name and name in t))
        report["registers"][kind].sort(key=lambda e: (e["archived"], bool(e.get("nested_in")), not e["declared_in"],
                                                      -(e.get("items") or 0), e["path"]))


# --------------------------------------------------------------------- public

def observe_project(project_path: str | Path) -> Dict[str, Any]:
    """Build a read-only onboarding report for the project at ``project_path``."""
    root = Path(project_path).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Project directory not found: {root}")
    started = datetime.now(timezone.utc)
    walk = _walk(root)
    before = _snapshot(walk)
    nested_projects = _nested_projects(walk)
    nested = [n["path"] for n in nested_projects]
    agent_setup = _agent_setup(walk)
    for group in ("instructions", "skills", "agents", "hooks", "mcp"):
        for item in agent_setup.get(group, []):
            inside = isinstance(item, dict) and item.get("path") and _nested_of(item["path"], nested)
            if inside:
                item["nested_in"] = inside

    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "observed_at": started.isoformat(),
        "project": {"path": str(root), "name": root.name, "git": _git_facts(root)},
        "nested_projects": nested_projects,
        "registers": _work_registers(walk, nested),
        "agent_setup": agent_setup,
        "pipeline": _pipeline(walk, nested),
        "docs": _docs(walk, nested),
        "languages": _languages(walk),
        "components": _components(walk),
        "components_catalog": _catalog_digest(),
        "scan": {"files": len(walk.files), "dirs": len(walk.dirs), "truncated": walk.truncated,
                 "skipped_dir_names": sorted(SKIP_DIRS), "context_skip_dir_names": sorted(CONTEXT_SKIP_DIRS)},
    }
    _mark_declared(root, report)
    report["owner_questions"] = _owner_questions(report)

    after = _snapshot(_walk(root))
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    report["read_only"] = {
        "method": "stat snapshot (path, size, mtime) of visited files and .git/index, before and after",
        "unchanged": not changed,
        "changed_paths": changed[:50],
    }
    return report


def _fmt_status(by_status: Optional[Dict[str, int]]) -> str:
    if not by_status:
        return ""
    return ", ".join(f"{k}: {v}" for k, v in sorted(by_status.items(), key=lambda kv: -kv[1]))


def render_markdown(report: Dict[str, Any]) -> str:
    p, reg, agents, pipe, docs = report["project"], report["registers"], report["agent_setup"], report["pipeline"], report["docs"]
    git = p["git"]
    lines = [f"# Онбординг: наблюдение `{p['name']}`", "",
             f"Снято {report['observed_at']}. Только чтение: "
             + ("проект не изменился." if report["read_only"]["unchanged"] else
                f"**во время сканирования изменились файлы**: {', '.join(report['read_only']['changed_paths'][:5])}."), ""]
    if git.get("is_repository"):
        lines.append(f"Git: ветка `{git['branch']}`, коммит `{(git['head'] or '')[:12]}`, незакоммиченных записей {git['uncommitted_entries']}.")
    else:
        lines.append("Git: не репозиторий.")
    lines += ["", "## Что везёт проект", ""]
    comps = report.get("components") or []
    lines += [f"- {c['title']} (`{c['id']}`{', уверенно' if c['strong'] else ''}): "
              + ", ".join(f"`{e['path']}`" + (f":{e['line']}" if e.get("line") else "") for e in c["evidence"])
              + (f" → направления: {', '.join(c['suggests_tracks'])}" if c["suggests_tracks"] else "")
              for c in comps] or ["- признаков не найдено"]
    lines += ["", "## Очереди задач", ""]
    if not reg["queue"]:
        lines.append("- в файлах не найдено")
    for q in reg["queue"]:
        tag = " (архив)" if q.get("archived") else f" (вложенный проект `{q['nested_in']}`)" if q.get("nested_in") else ""
        count = f"{q['items']} пунктов" if q.get("items") is not None else "пункты не распознаны"
        decl = " ← в инструкциях агентов" if q.get("declared_in") else ""
        lines.append(f"- `{q['path']}`{tag}{decl} — {q.get('layout','')}, {count}. {_fmt_status(q.get('by_status'))}")
    nested = report.get("nested_projects") or []
    if nested:
        lines += ["", "## Вложенные проекты", "",
                  "Копии других проектов внутри этого: их очереди, инструкции и тесты к этому проекту не относятся.", ""]
        lines += [f"- `{n['path']}` — признаки: {', '.join(n['evidence'])}" for n in nested]
    live_briefs = [b for b in reg["briefs"] if not b["archived"]]
    if live_briefs:
        lines += ["", "## Брифы задач и передачи (по одному заданию на документ)", ""]
        lines += [f"- `{b['path']}`" + (" ← в инструкциях агентов" if b["declared_in"] else "") for b in live_briefs[:20]]
        if len(live_briefs) > 20:
            lines.append(f"- … ещё {len(live_briefs) - 20}")
    lines += ["", "## Вопросы и проблемы", ""]
    lines += [f"- `{q['path']}`{' (архив)' if q['archived'] else ''} — {q['evidence']}. {_fmt_status(q.get('by_status'))}" for q in reg["questions"]] or ["- не найдено"]
    lines += ["", "## Решения", ""]
    lines += [f"- `{q['path']}`{' (архив)' if q['archived'] else ''} — {q.get('items') or '?'} записей ({q['evidence']})" for q in reg["decisions"]] or ["- не найдено"]
    lines += ["", "## Идеи", ""]
    lines += [f"- `{q['path']}`{' (архив)' if q['archived'] else ''} — {q.get('items') or '?'} записей ({q['evidence']})"
              for q in reg.get("ideas", [])] or ["- не найдено"]
    lines += ["", "## Пайплайн", ""]
    for c in pipe["ci"]:
        lines.append(f"- CI `{c['path']}`: задачи {', '.join(c['jobs']) or '—'}; шагов {len(c['steps'])}")
    if pipe["script_roles"]:
        lines.append(f"- Скрипты по ролям: {_fmt_status(pipe['script_roles'])}")
    for path, scripts in pipe["package_scripts"].items():
        lines.append(f"- Команды `{path}`: {', '.join(list(scripts)[:12])}")
    for path, envs in pipe["platform_envs"].items():
        lines.append(f"- Окружения `{path}`: {', '.join(envs)}")
    if pipe["build_files"]:
        lines.append(f"- Сборка: {', '.join(pipe['build_files'])}")
    if pipe["test_configs"] or pipe["test_dirs"]:
        lines.append(f"- Тесты: {', '.join(pipe['test_configs'] + pipe['test_dirs'][:5])}")
    lines += ["", "## Настройка агентов", ""]
    for i in agents["instructions"]:
        gen = f", сгенерирован из `{i['source']}`" if i["generated"] else ""
        own = f", вложенного проекта `{i['nested_in']}`" if i.get("nested_in") else ""
        lines.append(f"- `{i['path']}` — {i['lines']} строк{gen}{own}")
    if agents["skills"]:
        by_client = Counter(s["client"] for s in agents["skills"])
        lines.append(f"- Skills: {_fmt_status(dict(by_client))} — " + ", ".join(sorted({s['name'] for s in agents['skills']}))[:400])
    for h in agents["hooks"]:
        lines.append(f"- Hooks `{h['path']}`: {', '.join(h.get('events') or []) or h['client']}")
    for m in agents["mcp"]:
        lines.append(f"- MCP `{m['path']}`: {', '.join(m['servers'] or []) or 'пусто'}")
    if not any(agents.values()):
        lines.append("- не найдено")
    lines += ["", "## Документация", "",
              f"- Markdown: {docs['markdown_live']} живых из {docs['markdown_files']}.",
              f"- Входные точки: {', '.join(docs['index_files'][:8]) or '—'}.",
              f"- Приватные корни: {', '.join(docs['private_roots']) or 'нет'}. Архивы: {', '.join(docs['archive_roots'][:6]) or 'нет'}.",
              "", "## Вопросы владельцу", ""]
    for q in report["owner_questions"]:
        opts = "".join(f"\n  - `{o}`" for o in q["options"])
        lines.append(f"- **{q['topic']}**: {q['question']}{opts}")
    if not report["owner_questions"]:
        lines.append("- нет")
    return "\n".join(lines) + "\n"
