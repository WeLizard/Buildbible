"""Owner-approved bounded file evidence for projects without a Git state.

This scope is a declaration of exactly which product files are observed. It is
not a whole-project proof, a permission grant, or an instruction to scan a tree.
Agents can read the description, never set it through the agent interfaces.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import time
import uuid
from pathlib import Path
from typing import Any

from ..storage.safe_io import is_inside, plain_path
from . import changes as ch
from .relink import _checked_path, _linked

FILE = Path("onboarding") / "evidence_scope.json"
SCHEMA = "buildbible.evidence_scope/1"
MAX_FILES = 64
MAX_TOTAL_BYTES = 512 * 1024 * 1024
DEFAULT_TOTAL_BYTES = 128 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
MAX_CAPTURE_SECONDS = 30
_UNSET = object()


def _paths(inputs: Any) -> list[str]:
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= MAX_FILES:
        raise ValueError(f"Select one to {MAX_FILES} explicit files inside the product.")
    paths, seen = [], set()
    for value in inputs:
        if not isinstance(value, str) or not value or len(value) > 500:
            raise ValueError("Every evidence input must be an explicit relative file path.")
        value = value.replace("\\", "/")
        parts = value.split("/")
        if (any(part in ("", ".", "..") or part.lower() == ".git" or part.rstrip(" .") != part for part in parts)
                or any(c in value for c in ":*?[]<>|\"")
                or any(ord(c) < 32 or ord(c) == 127 for c in value)):
            raise ValueError("Evidence inputs must be literal product-relative files, without traversal, glob or alternate streams.")
        normalized = os.path.normcase(value)
        if normalized in seen:
            raise ValueError("Duplicate evidence input; list each file once.")
        seen.add(normalized)
        paths.append(value)
    return sorted(paths, key=os.path.normcase)


def _budget(value: Any = None) -> int:
    if value is None:
        return min(DEFAULT_TOTAL_BYTES, MAX_TOTAL_BYTES)
    if type(value) is not int or not 1 <= value <= MAX_TOTAL_BYTES:
        raise ValueError(f"Evidence budget must be 1..{MAX_TOTAL_BYTES} bytes.")
    return value


def _config_path(companion: Path, *, must_exist: bool = False) -> Path:
    return _checked_path(Path(companion) / FILE, must_exist=must_exist)


def _manifest(companion: Path) -> dict:
    path = _checked_path(Path(companion) / ".buildbible" / "project.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _root_and_private(companion: Path) -> tuple[Path, list[Path]]:
    sources = _manifest(companion).get("sources", [])
    root = next((s.get("uri_or_path") for s in sources if s.get("source_id") == "product"), None)
    if not root:
        raise ValueError("No registered product for evidence scope.")
    root = plain_path(_checked_path(root))
    if not root.is_dir():
        raise ValueError("Registered product is not a directory.")
    private = [plain_path(Path(s["uri_or_path"]).resolve()) for s in sources if s.get("is_private")]
    return root, private


def _probe(root: Path, private: list[Path], rel: str) -> tuple[Path, os.stat_result]:
    path = root
    for part in rel.split("/"):
        path = path / part
        if _linked(path):
            raise ValueError(f"Linked or reparse evidence input refused: {rel}")
    resolved = plain_path(path.resolve(strict=True))
    if resolved == root or not is_inside(resolved, root) or any(is_inside(resolved, p) for p in private):
        raise ValueError(f"Evidence input lies outside the allowed non-private product: {rel}")
    st = resolved.lstat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Evidence input is not a regular file: {rel}")
    return resolved, st


def _signature(st: os.stat_result, *, cross_handle: bool = False) -> tuple:
    core = (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns)
    # Windows path-stat and handle-stat can report different ctime values
    # (creation vs change time). Compare their common identity fields first;
    # compare ctime within the same kind of observation before and after.
    return core if cross_handle else (*core, st.st_ctime_ns)


def _read(companion: Path) -> dict | None:
    path = _config_path(companion)
    if not path.exists():
        return None
    if _linked(path) or not path.is_file():
        raise ValueError("Evidence-scope configuration is not a regular file.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("Invalid evidence-scope configuration.")
    config = data.get("scope")
    if config is None:
        return None
    if not isinstance(config, dict) or config.get("approved_by") != "owner" or not isinstance(config.get("id"), str):
        raise ValueError("Evidence scope has no valid owner approval.")
    _paths(config.get("inputs")); _budget(config.get("max_total_bytes"))
    return config


def describe(companion: Path) -> dict:
    """Owner-facing metadata only, no file reads or new grants. ``git``: the product has a history of its own, so its
    checks are tied to the files without this list."""
    git = False
    try:
        config = _read(companion)
        root, _ = _root_and_private(companion)
        git = (root / ".git").exists()
        if config is None:
            return {"status": "not_configured", "inputs": [], "git": git}
        if plain_path(config["product"]) != root:
            return {"status": "needs_reapproval", "id": config["id"], "inputs": [], "git": git,
                    "reason": "Registered product moved; approve the new scope explicitly."}
        return {"status": "configured", "id": config["id"], "inputs": config["inputs"], "git": git,
                "max_total_bytes": config["max_total_bytes"], "approved_at": config["approved_at"],
                "note": "Owner-approved exact files only; not a whole-project proof."}
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "unavailable", "inputs": [], "git": git, "reason": "Evidence scope cannot be read safely."}


def configure(companion: Path, inputs: list[str], max_total_bytes: int | None = None,
              *, expected_id: Any = _UNSET) -> dict:
    """Owner action; validate path/size only. Does not read file contents or run checks."""
    companion = Path(companion)
    normalized = _paths(inputs); limit = _budget(max_total_bytes)
    with ch._journal_lock(companion):
        root, private = _root_and_private(companion)
        try:
            total = sum(_probe(root, private, rel)[1].st_size for rel in normalized)
        except OSError as exc:
            raise ValueError("Evidence input missing or unreadable; choose existing regular files.") from exc
        if total > limit:
            raise ValueError(f"Evidence inputs exceed the approved byte budget ({limit}).")
        current = _read(companion)
        if expected_id is not _UNSET and (current or {}).get("id") != expected_id:
            raise ValueError("Evidence scope changed since it was displayed; reload before approving.")
        if current and current.get("inputs") == normalized and current.get("max_total_bytes") == limit and plain_path(current["product"]) == root:
            return current
        config = {"id": "scope-" + uuid.uuid4().hex, "product": str(root), "inputs": normalized,
                  "max_total_bytes": limit, "approved_by": "owner", "approved_at": ch._now()}
        ch._write_json(_config_path(companion), {"schema": SCHEMA, "scope": config})
        return config


def clear(companion: Path, *, expected_id: Any = _UNSET) -> None:
    """Owner action. The prior scope ID is never reused when reapproved."""
    with ch._journal_lock(Path(companion)):
        if expected_id is not _UNSET:
            current = _read(companion)
            if (current or {}).get("id") != expected_id:
                raise ValueError("Evidence scope changed since it was displayed; reload before clearing.")
        ch._write_json(_config_path(Path(companion)), {"schema": SCHEMA, "scope": None, "cleared_at": ch._now()})


def capture(companion: Path) -> dict:
    """Hash only approved paths, bounded and stable before/after the complete read."""
    config = None
    try:
        config = _read(companion)
        if not config:
            return {"head": None, "known": False, "reason": "No Git state or owner-approved file evidence scope."}
        root, private = _root_and_private(companion)
        if plain_path(config["product"]) != root:
            raise ValueError("Evidence scope needs reapproval after a product move.")
        inputs = _paths(config["inputs"]); limit = _budget(config["max_total_bytes"])
        observed = [(rel, *_probe(root, private, rel)) for rel in inputs]
        if sum(st.st_size for _, _, st in observed) > limit:
            raise ValueError("Evidence inputs exceed the approved byte budget.")
        digest = hashlib.sha256(config["id"].encode("utf-8"))
        remaining = limit
        deadline = time.monotonic() + MAX_CAPTURE_SECONDS
        for rel, path, st in observed:
            with path.open("rb") as stream:
                handle_before = os.fstat(stream.fileno())
                if _signature(handle_before, cross_handle=True) != _signature(st, cross_handle=True):
                    raise ValueError("Evidence input changed before read.")
                h = hashlib.sha256(); read = 0
                while chunk := stream.read(min(CHUNK_BYTES, remaining + 1)):
                    if time.monotonic() > deadline:
                        raise ValueError("Evidence capture exceeded the time budget.")
                    remaining -= len(chunk); read += len(chunk)
                    if remaining < 0 or read > st.st_size:
                        raise ValueError("Evidence input changed or exceeded the byte budget.")
                    h.update(chunk)
                if read != st.st_size or _signature(os.fstat(stream.fileno())) != _signature(handle_before):
                    raise ValueError("Evidence input changed during read.")
            digest.update(json.dumps([rel, st.st_size, h.hexdigest()], ensure_ascii=False).encode("utf-8") + b"\0")
        for rel, path, st in observed:
            again, again_st = _probe(root, private, rel)
            if again != path or _signature(again_st) != _signature(st):
                raise ValueError("Evidence input changed during scope capture.")
        if _read(companion) != config:
            raise ValueError("Owner approved evidence scope changed during capture.")
        return {"head": None, "known": True, "kind": "file_scope", "scope_id": config["id"],
                "input_count": len(inputs), "changes": digest.hexdigest(), "dirty": None}
    except OSError:
        return {"head": None, "known": False, "kind": "file_scope", "reason": "Approved evidence input is missing or unreadable."}
    except (ValueError, KeyError, TypeError):
        return {"head": None, "known": False, "kind": "file_scope", "reason": "Owner-approved evidence scope is invalid, changed or over budget; inspect the scope."}


def check_coverage(companion: Path, cwd: Path, argv: list[str], state: dict) -> dict:
    """Refuse bound evidence for explicit local file arguments outside observed state.

    Only literal argv paths inside the product are inspected; no contents of
    ignored/private/out-of-scope files are read, no dependency tree is scanned.
    External interpreters, implicit imports and dynamically resolved inputs
    are not covered. The same check is repeated against a submitted state.
    """
    if not state.get("known"):
        return state
    kind = state.get("kind", "git")
    def unknown(reason: str) -> dict:
        return {"head": state.get("head"), "known": False, "kind": kind, "reason": reason}
    try:
        root, private = _root_and_private(companion)
        if kind == "file_scope":
            config = _read(companion)
            if not config or config["id"] != state.get("scope_id"):
                return unknown("Owner-approved scope changed before check coverage could be established.")
            approved = {os.path.normcase(x) for x in config["inputs"]}
            repo = None
        elif kind == "git":
            from .work import _git
            if not isinstance(state.get("repo_root"), str):
                return unknown("Git evidence root is missing; rerun the check.")
            repo = plain_path(_checked_path(root / state["repo_root"]))
            if not is_inside(repo, root):
                return unknown("Git evidence root is outside the product.")
            approved = set()
        else:
            return unknown("Unknown evidence state kind.")
        interpreter = Path(argv[0]).stem.lower() if argv else ""
        python = interpreter.startswith("python") or interpreter == "py"
        inline_next = False
        for arg in argv:
            if inline_next:
                inline_next = False
                continue
            if (python and arg in ("-c", "-m")) or (
                    interpreter in ("bash", "sh", "zsh", "pwsh", "powershell") and arg.lower() in ("-c", "-command")):
                inline_next = True  # program text or Python module name, not a literal file
                continue
            if arg.startswith("-"):
                if "=" not in arg:
                    continue
                arg = arg.split("=", 1)[1]
            if not arg or any(c in arg for c in ('\0\n\r*?<>|"' if os.name == "nt" else '\0\n\r*?<>|')):
                continue
            raw = Path(arg)
            lexical = Path(os.path.normpath(raw if raw.is_absolute() else cwd / raw))
            if lexical == root or not is_inside(lexical, root):
                continue  # e.g. the external Python interpreter
            if any(is_inside(lexical, p) for p in private):
                return unknown("Explicit check input is in a private product location.")
            rel = lexical.relative_to(root).as_posix()
            part = root
            try:
                for component in lexical.relative_to(root).parts:
                    part = part / component
                    if _linked(part):
                        return unknown("Explicit check input is linked or reparse-point; coverage cannot be established.")
                st = lexical.lstat()
            except (FileNotFoundError, NotADirectoryError):
                continue  # not an existing literal file argument; recheck on submission
            if not stat.S_ISREG(st.st_mode):
                continue
            if kind == "file_scope":
                if os.path.normcase(rel) not in approved:
                    return unknown(f"Explicit local check input is not in the owner-approved scope: {rel}")
            else:
                if not is_inside(lexical, repo):
                    return unknown(f"Explicit local check input is outside the observed Git root: {rel}")
                git_rel = lexical.relative_to(repo).as_posix()
                names = _git(repo, "--literal-pathspecs", "ls-files", "--cached", "--others",
                             "--exclude-standard", "-v", "-z", "--", git_rel)
                if names is None:
                    return unknown(f"Git coverage of explicit local check input cannot be established: {rel}")
                entries = [x.decode("utf-8", "surrogateescape") for x in names.split(b"\0") if x]
                flags = [x[0] for x in entries if len(x) > 2 and x[1] == " "
                         and os.path.normcase(x[2:]) == os.path.normcase(git_rel)]
                if not flags:
                    return unknown(f"Explicit local check input is ignored by or absent from observed Git state: {rel}")
                if any(flag not in ("H", "?") for flag in flags):
                    return unknown(f"Explicit local check input has an unobserved Git index flag: {rel}")
        return state
    except (OSError, ValueError, KeyError, TypeError):
        return unknown("Explicit check coverage cannot be established safely.")
