"""Guard: the universal core does not know any specific project, product or owner (BB-19).

This is the central architectural rule of BuildBible (WeLizard/BuildBible#1).
Product-specific code lives in ``buildbible/extensions/`` and is loaded only
on explicit request. The repository is open source: it must not contain the
owner's private projects, names or disk paths.

* The core must not hard-code absolute disk paths or user home folders. Only
  neutral examples (``D:/projects/my-app``) and well-known tool locations
  (``C:\\Program Files``) are allowed.
* The core must not mention internal planning vocabulary (``ADR-0NN``).
* The list of private names is NOT stored in the repository. It lives in a
  file kept by the owner; its path is given by ``BUILDBIBLE_PRIVATE_TERMS``
  (one regular expression per line, ``src: `` prefix = only for ``src/``).
  Without the variable that part of the guard is skipped as
  ``requires_local_data``; with it the whole repository (code, tests, tools,
  catalog, skills, CI and all documents) is checked.
* The bare core must start without importing any extension module.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "buildbible"

# Generic vocabulary that never belongs to the core.
GENERIC_TERMS = re.compile(r"BIBLE_OPERATING_MODEL|ADR-0\d\d", re.IGNORECASE)

# Absolute Windows paths and user home folders.
DRIVE_PATH = re.compile(r"(?<![\w/])[A-Za-z]:[\\/]+[^\"'`)<>,;]*")
HOME_PATH = re.compile(r"(?:/Users/|/home/)[A-Za-z0-9_.-]+|[A-Za-z]:[\\/]+Users[\\/]", re.IGNORECASE)
# Allowed: neutral examples, placeholders and well-known tool install locations.
ALLOWED_DRIVE_PATH = re.compile(
    r"^[A-Za-z]:[\\/]+(?:$|\.\.\.|projects(?:[\\/]|$)|program files|ffmpeg|python)",
    re.IGNORECASE,
)

def _load_private_terms(path: Path):
    everywhere, src_only = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("src: "):
            src_only.append(re.compile(line[5:], re.IGNORECASE))
        else:
            everywhere.append(re.compile(line, re.IGNORECASE))
    return everywhere, src_only


def _product_terms():
    """Generic vocabulary plus, when the owner's list is available, the private names."""
    parts = [GENERIC_TERMS.pattern]
    terms_path = os.environ.get("BUILDBIBLE_PRIVATE_TERMS")
    if terms_path and Path(terms_path).is_file():
        everywhere, src_only = _load_private_terms(Path(terms_path))
        parts += [p.pattern for p in everywhere + src_only]
    return re.compile("|".join(f"(?:{p})" for p in parts), re.IGNORECASE)


PRODUCT_TERMS = _product_terms()

CORE_SUFFIXES = {".py", ".js", ".html", ".css"}
TEXT_SUFFIXES = {".py", ".js", ".html", ".css", ".md", ".json", ".yml", ".yaml", ".toml", ".txt", ".cfg",
                 ".ini", ".sh", ".ps1", ".bat", ".sha256", ".svg", ".csv", ".jsonl", ".cjs", ".mjs", ".ts"}
PRIVATE_SCAN_DIRS = ("src", "tests", "tools", "catalog", "skills", ".github", "docs", "references", "experiments",
                     "external", "packs", "extensions")


def _core_files():
    for path in sorted(SRC.rglob("*")):
        if path.suffix not in CORE_SUFFIXES:
            continue
        rel = path.relative_to(SRC)
        if rel.parts[0] == "extensions" or "vendor" in rel.parts or "__pycache__" in rel.parts:
            continue
        yield rel.as_posix(), path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def test_core_contains_no_generic_leaks():
    found = {}
    for rel, path in _core_files():
        text = _read(path)
        hits = GENERIC_TERMS.findall(text)
        hits += [m for m in HOME_PATH.findall(text)]
        hits += [m for m in DRIVE_PATH.findall(text) if not ALLOWED_DRIVE_PATH.match(m)]
        if hits:
            found[rel] = hits[:5]
    assert not found, (
        "The core hard-codes internal vocabulary, user home folders or disk paths "
        f"(use neutral examples like D:/projects/my-app): {found}"
    )


def test_guard_path_rules_distinguish_examples_from_real_paths():
    allowed = ["D:/projects/my-app", r"D:\projects\my-app", "D:/Projects", r"C:\Program Files\Git\cmd\git.exe",
               r"C:\ffmpeg\bin\ffmpeg.exe", "H:/..."]
    forbidden = ["H:/Games/tool", "J:/work/app", "C:/Work/x", "K:/data"]
    for sample in allowed:
        m = DRIVE_PATH.search(sample)
        assert m and ALLOWED_DRIVE_PATH.match(m.group(0)), sample
    for sample in forbidden:
        m = DRIVE_PATH.search(sample)
        assert m and not ALLOWED_DRIVE_PATH.match(m.group(0)), sample
    assert HOME_PATH.search("C:/" "Users/someone/file") and HOME_PATH.search("/home/someone/x")
    assert not HOME_PATH.search("D:/projects/my-app")


def _tracked_files():
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, timeout=60, check=True).stdout
        names = [n for n in out.decode("utf-8").split("\0") if n]
    except (OSError, subprocess.SubprocessError):
        names = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]
    for name in names:
        path = ROOT / name
        parts = Path(name).parts
        in_scope = (len(parts) == 1 and path.suffix == ".md") or parts[0] in PRIVATE_SCAN_DIRS
        if in_scope and path.suffix.lower() in TEXT_SUFFIXES and path.is_file():
            yield name, path


@pytest.mark.requires_local_data
def test_repository_contains_no_private_owner_data():
    terms_path = os.environ.get("BUILDBIBLE_PRIVATE_TERMS")
    if not terms_path:
        pytest.skip("BUILDBIBLE_PRIVATE_TERMS is not set: the owner's list of private names is not in the repository")
    everywhere, src_only = _load_private_terms(Path(terms_path))
    assert everywhere, f"No terms in {terms_path}"
    found = {}
    for name, path in _tracked_files():
        text = _read(path)
        patterns = list(everywhere) + (src_only if name.startswith("src/") else [])
        hits = sorted({m.group(0) for pattern in patterns for m in pattern.finditer(text)})
        if hits:
            found[name] = hits[:5]
    assert not found, f"Private owner data found in the repository (move it to the owner's private folder): {found}"


def test_bare_core_does_not_import_extensions(tmp_path):
    code = (
        "import sys; from pathlib import Path\n"
        f"sys.path.insert(0, {str(SRC.parent)!r})\n"
        "from buildbible.server.app import create_app\n"
        f"app = create_app(Path({str(tmp_path / 'core.db')!r}))\n"
        "loaded = [m for m in sys.modules if m.startswith('buildbible.extensions')]\n"
        "assert app.state.extensions == [], app.state.extensions\n"
        "assert not loaded, loaded\n"
        "print('ok')\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
