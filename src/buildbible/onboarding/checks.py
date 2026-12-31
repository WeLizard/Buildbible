"""The project's checks that an agent may run (S.2).

``run_check`` used to execute any command an agent passed. Now an agent runs only a check
that the OWNER approved once. Candidates come from the onboarding scan (test configs,
package scripts, check scripts); the owner approves or revokes them through the Studio API
or ``buildbible checks``. Approved checks live in ``onboarding/checks.json`` of the companion.
Nothing in the agent interfaces (MCP) writes this file.

Limit: an agent with plain file access to the companion can still edit ``checks.json``; BuildBible
protects against forged use, not against a process with the owner's file rights (see the security
threat model).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ..storage.safe_io import is_inside, plain_path
from .changes import _write_json, source_path
from .relink import _linked

FILE = Path("onboarding") / "checks.json"
SCHEMA = "buildbible.checks/1"
MAX_ARGV = 40
MAX_ARG_LEN = 1000
_SCRIPT_NAME = re.compile(r"^(test|lint|typecheck|check|verify|build)(:.+)?$", re.I)


def check_id(argv: List[str], cwd: str = "") -> str:
    raw = json.dumps([argv, cwd], ensure_ascii=False)
    return "chk-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def _clean_argv(argv: Any) -> List[str]:
    if not isinstance(argv, list) or not argv or len(argv) > MAX_ARGV:
        raise ValueError("Команда проверки — непустой список из программы и аргументов")
    for part in argv:
        if not isinstance(part, str) or not part.strip() or len(part) > MAX_ARG_LEN or "\0" in part:
            raise ValueError("В команде проверки пустой или слишком длинный аргумент")
    return list(argv)


def _clean_cwd(cwd: Any) -> str:
    text = str(cwd or "").replace("\\", "/").strip("/")
    if text.startswith("..") or "/../" in "/" + text + "/" or re.match(r"^[A-Za-z]:", text):
        raise ValueError("Папка проверки задаётся внутри проекта, относительным путём")
    return "" if text in ("", ".") else text


def _entry(argv: List[str], title: str, cwd: str, source: str) -> Dict[str, Any]:
    return {"id": check_id(argv, cwd), "title": title, "argv": argv, "cwd": cwd, "source": source}


def propose(companion: Path) -> List[Dict[str, Any]]:
    """Candidates found by the onboarding scan of the product. Nothing here is approved."""
    path = Path(companion) / "onboarding" / "observe.json"
    try:
        pipe = json.loads(path.read_text(encoding="utf-8")).get("pipeline", {})
    except (OSError, ValueError):
        return []
    found: List[Dict[str, Any]] = []
    builds = {Path(b).name.lower() for b in pipe.get("build_files", [])}
    # pytest runs from the folder its configuration lives in: a pyproject.toml of a sub-folder
    # with tests of its own does not make the whole project a pytest project.
    test_dirs = pipe.get("test_dirs", [])
    pytest_roots: Dict[str, str] = {}
    for rel in pipe.get("test_configs", []):
        if Path(rel).name.lower() in {"pytest.ini", "tox.ini"}:
            pytest_roots.setdefault(Path(rel).parent.as_posix(), rel)
    for rel in pipe.get("build_files", []):
        folder = Path(rel).parent.as_posix()
        prefix = "" if folder == "." else folder + "/"
        if Path(rel).name.lower() == "pyproject.toml" and any(t.startswith(prefix) for t in test_dirs):
            pytest_roots.setdefault(folder, rel)
    for folder, rel in sorted(pytest_roots.items()):
        cwd = _clean_cwd(folder)
        found.append(_entry(["python", "-m", "pytest", "-q"], "Тесты pytest" + (f" в {cwd}" if cwd else ""), cwd, rel))
    for rel, scripts in sorted(pipe.get("package_scripts", {}).items()):
        if Path(rel).name.lower() != "package.json":
            continue
        folder = _clean_cwd(Path(rel).parent.as_posix())
        for name in sorted(scripts):
            if _SCRIPT_NAME.match(name):
                found.append(_entry(["npm", "run", name], f"npm run {name}", folder, rel))
    if "cargo.toml" in builds:
        found.append(_entry(["cargo", "test"], "Тесты cargo", "", "Cargo.toml"))
    if "go.mod" in builds:
        found.append(_entry(["go", "test", "./..."], "Тесты go", "", "go.mod"))
    for script in pipe.get("scripts", []):
        rel = script.get("path", "")
        if script.get("role") != "check":
            continue
        runner = {".py": "python", ".sh": "bash"}.get(Path(rel).suffix.lower())
        if runner:
            found.append(_entry([runner, rel], f"Скрипт {rel}", "", rel))
    from .wizard import components  # found components follow the detector data, also for old reports
    for comp in components(companion):
        for check in comp.get("checks", []):
            if isinstance(check, dict) and isinstance(check.get("argv"), list) and check["argv"]:
                found.append(_entry(list(check["argv"]), str(check.get("title") or comp.get("title")), "",
                                    str(check.get("file") or comp.get("title") or "")))
    return list({c["id"]: c for c in found}.values())


def _read(companion: Path) -> List[Dict[str, Any]]:
    try:
        data = json.loads((Path(companion) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [c for c in data.get("approved", []) if isinstance(c, dict) and isinstance(c.get("argv"), list)]


def approved(companion: Path) -> List[Dict[str, Any]]:
    return _read(companion)


def _save(companion: Path, items: List[Dict[str, Any]]) -> None:
    _write_json(Path(companion) / FILE, {"schema": SCHEMA, "approved": items})


def listing(companion: Path) -> Dict[str, Any]:
    ok = {c["id"] for c in _read(companion)}
    proposed = [{**c, "approved": c["id"] in ok} for c in propose(companion)]
    from .evidence_scope import describe
    return {"proposed": proposed, "approved": _read(companion), "evidence_scope": describe(companion)}


def approve(companion: Path, ref: Optional[str] = None, argv: Optional[List[str]] = None,
            title: str = "", cwd: str = "") -> Dict[str, Any]:
    """Owner action: approve a proposed check by id, or a command the owner typed."""
    companion = Path(companion)
    if ref:
        match = next((c for c in propose(companion) if c["id"] == ref), None)
        if match is None:
            raise ValueError(f"Нет предложенной проверки {ref}")
        entry = dict(match)
    elif argv is not None:
        clean, folder = _clean_argv(argv), _clean_cwd(cwd)
        entry = _entry(clean, (title or " ".join(clean))[:200], folder, "владелец")
    else:
        raise ValueError("Укажите check_id или команду")
    entry["approved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry["approved_by"] = "owner"
    _save(companion, [c for c in _read(companion) if c.get("id") != entry["id"]] + [entry])
    return entry


def revoke(companion: Path, ref: str) -> None:
    items = _read(companion)
    rest = [c for c in items if c.get("id") != ref]
    if len(rest) == len(items):
        raise ValueError(f"Проверка {ref} не одобрена")
    _save(companion, rest)


def resolve(companion: Path, ref: Union[str, List[str]]) -> Dict[str, Any]:
    """The approved check an agent asks for: by id, or by the exact argv of an approved check."""
    items = _read(companion)
    if isinstance(ref, str):
        found = next((c for c in items if c.get("id") == ref), None)
    else:
        matches = [c for c in items if c["argv"] == list(ref)]
        if len(matches) > 1:
            raise ValueError("Одинаковая команда одобрена для нескольких папок. Укажите точный check_id из list_checks.")
        found = matches[0] if matches else None
    if found is None:
        what = ref if isinstance(ref, str) else " ".join(map(str, ref))
        raise ValueError(
            f"Проверка не одобрена владельцем: {what}. Агент запускает только одобренные проверки "
            "(их список — в project_brief и list_checks). Попроси владельца одобрить её в Студии "
            "или командой `buildbible checks`; сам одобрить её нельзя.")
    return found


def checked_cwd(companion: Path, cwd: Optional[Union[str, Path]], default_rel: str = "") -> Path:
    """A working folder strictly inside the product: no escape, no links or junctions."""
    product = plain_path(Path(source_path(Path(companion), "product")).resolve())
    if cwd in (None, ""):
        cwd = default_rel or "."
    raw = Path(cwd)
    lexical = Path(os.path.normpath(raw if raw.is_absolute() else product / raw))

    def norm(p: Path) -> str:
        return os.path.normcase(str(p))

    if not (norm(lexical) == norm(product) or norm(lexical).startswith(norm(product).rstrip("\\/") + os.sep)):
        raise ValueError("Папка запуска должна быть внутри проекта")
    part = lexical
    while norm(part) != norm(product):
        try:
            if _linked(part):
                raise ValueError("Папка запуска не должна быть ссылкой или junction")
        except FileNotFoundError:
            raise ValueError(f"Папка запуска не найдена: {lexical}") from None
        part = part.parent
    resolved = plain_path(lexical.resolve())
    if not is_inside(resolved, product) or not resolved.is_dir():
        raise ValueError("Папка запуска должна быть папкой внутри проекта")
    return resolved
