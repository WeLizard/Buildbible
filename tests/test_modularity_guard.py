"""Guard: the modularity rules of CONTRIBUTING.md, section 2 ("one core per task").

Fast, offline, static checks. Every failure message says what to do instead.
Allowlists are deliberately small; an entry marked ``TODO card`` is a known
violation that is waiting for a cleanup card, not a precedent.

Rule 5 (the core does not import extensions) lives in
``test_core_has_no_product_knowledge.py::test_bare_core_does_not_import_extensions``.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "buildbible"
WEB = PKG / "web"
VENDOR = WEB / "vendor"
THREE_CORE = VENDOR / "three" / "three.module.js"


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _py_files(*subdirs: str):
    for sub in subdirs:
        for path in sorted((PKG / sub).rglob("*.py")):
            if "__pycache__" not in path.parts:
                yield path


def _web_files(*suffixes: str):
    for path in sorted(WEB.rglob("*")):
        if path.is_file() and path.suffix in suffixes and VENDOR not in path.parents:
            yield path


# 1. One three.js ---------------------------------------------------------

def test_exactly_one_threejs_core():
    skip = {"node_modules", ".git", "venv", ".venv", "__pycache__"}
    found = sorted(
        _rel(p) for p in ROOT.rglob("*")
        if p.name in ("three.module.js", "three.min.js", "three.module.min.js", "three.cjs")
        and not skip & set(p.parts)
    )
    assert found == [_rel(THREE_CORE)], (
        f"Expected exactly one three.js core at {_rel(THREE_CORE)}, found: {found}. "
        "Do not add a second copy: use the 3D viewer from web/viewer3d.js instead "
        "(CONTRIBUTING.md, 'Одно ядро на каждую задачу'). A new three.js version "
        "replaces the file in place."
    )


def test_no_cdn_imports_of_threejs():
    cdn = re.compile(r"(unpkg\.com|cdn\.jsdelivr|jsdelivr\.net|esm\.sh|skypack\.dev)", re.I)
    bad = [_rel(p) for p in _web_files(".js", ".html", ".css") if cdn.search(_read(p))]
    assert not bad, (
        f"CDN references in web files: {bad}. The Studio works offline and under CSP: "
        "use the bundled copy in web/vendor/ (three.js only through web/viewer3d.js)."
    )


# 2. 3D through the core --------------------------------------------------

# Files allowed to import vendor/three/ directly.
THREE_IMPORT_ALLOWLIST = {
    "viewer3d.js",     # the one core
    "inspector3d.js",  # legacy inspector; TODO card: fold into viewer3d.js and delete
}


def test_only_viewer3d_imports_threejs_directly():
    pattern = re.compile(r"""(?:from\s+|import\s*\(?\s*)['"][^'"]*vendor/three/""")
    bad = [
        _rel(p) for p in _web_files(".js", ".html")
        if p.name not in THREE_IMPORT_ALLOWLIST and pattern.search(_read(p))
    ]
    assert not bad, (
        f"These files import three.js directly: {bad}. Import what you need from "
        "'./viewer3d.js' (extend its exports if something is missing) instead of "
        "building another 3D viewer or loader."
    )


# 3. One entry point ------------------------------------------------------

LISTEN_PATTERNS = [
    re.compile(r"\buvicorn\.run\("),
    re.compile(r"\b(?:Threading)?HTTPServer\("),
    re.compile(r"\.serve_forever\("),
    re.compile(r"\bapp\.run\("),
    re.compile(r"\.bind\(\s*\("),  # socket.bind((host, port)); Tk's bind("<Key>") takes a string
    re.compile(r"\.listen\(\s*\d*\s*\)"),
]


def test_no_second_server_outside_server_and_snip():
    bad = []
    files = list(_py_files("core", "storage", "onboarding", "extensions", "services", "tracks"))
    files += sorted(PKG.glob("*.py"))
    for path in files:
        text = _read(path)
        bad += [f"{_rel(path)} ({pat.pattern})" for pat in LISTEN_PATTERNS if pat.search(text)]
    assert not bad, (
        f"Listening sockets / HTTP servers outside server/ and snip/: {bad}. BuildBible has "
        "one entry point (the Studio and its API): add a route in server/ or a service in "
        "onboarding/ instead of a server on your own port. The owner's local services are "
        "attached through onboarding/services.py."
    )


# 4. Long work through jobs / proctree -------------------------------------

# Files in onboarding/ and extensions/ that may call subprocess directly.
SUBPROCESS_ALLOWLIST = {
    "onboarding/proctree.py": "the runner itself (process tree, timeout, cancel)",
    "onboarding/services.py": "attaches/starts the owner's local services; taskkill of its own tree",
    "onboarding/work.py": "short read-only `git` calls",
    "onboarding/observe.py": "short read-only `git` calls; TODO card: move onto proctree",
    "onboarding/relink.py": "short `git` call; TODO card: move onto proctree",
    "onboarding/environment.py": "short tool-version probes; TODO card: move onto proctree",
    "onboarding/updates.py": "the installer of the next version closes the Studio and opens it again; in its process tree it would end with it",
    "onboarding/agent_call.py": "the keeper of a background job outlives the command that started it; the job itself goes through proctree",
    "extensions/media_workbench/face_worker.py": "a standalone program run in another Python by a job through "
                                                 "proctree; it reads frames from the decoder through a pipe, and "
                                                 "the job's tree kill stops both",
    # Motion Studio: heavy work runs in worker.py, a program a job starts through jobs.run_program;
    # the job's tree kill stops it and everything it starts.
    "extensions/motion_studio/worker.py": "the job program itself; its external CLIs die with the job's tree",
    "extensions/motion_studio/film_worker.py": "launched by workbench/motion_film.py through jobs.run_program; its encoder and probes stay in the job tree",
    "extensions/motion_studio/contact_tools.py": "intent_demo_bytes and hold_bytes are called by motion_lab.py inside the guarded worker tree; the standalone Intent CLI uses jobs.run_program",
    "extensions/motion_studio/gemx_adapter.py": "called only inside worker.py (the job's tree)",
    "extensions/motion_studio/providers.py": "5-second probe of the worker Python's packages; TODO: proctree.run_output",
    "extensions/lmstudio_host.py": "LM Studio's `lms` command with a timeout; not proctree on purpose: the first "
                                   "call may start the LM Studio service, and a job object would kill it after the call",
    "extensions/motion_studio/translator.py": "short Argos probe and one-prompt translation with a timeout; "
                                              "TODO: move onto proctree",
}
SUBPROCESS_CALL = re.compile(
    r"\bsubprocess\.(?:run|Popen|call|check_call|check_output)\(|(?<![\w.])Popen\("
)


def test_subprocess_only_in_allowlisted_runners():
    bad = []
    for path in _py_files("onboarding", "extensions"):
        rel = path.relative_to(PKG).as_posix()
        if rel not in SUBPROCESS_ALLOWLIST and SUBPROCESS_CALL.search(_read(path)):
            bad.append(rel)
    assert not bad, (
        f"Direct subprocess calls in {bad}. Run external programs through "
        "onboarding/proctree.py (timeout and cancel of the whole tree) and long work as a job "
        "in onboarding/jobs.py. If this is a short read-only probe, add the file to "
        "SUBPROCESS_ALLOWLIST with a reason (and a TODO card if it should move later)."
    )


def test_subprocess_allowlist_has_no_stale_entries():
    stale = [
        rel for rel in SUBPROCESS_ALLOWLIST
        if not (PKG / rel).is_file() or not SUBPROCESS_CALL.search(_read(PKG / rel))
    ]
    assert not stale, (
        f"SUBPROCESS_ALLOWLIST lists files that no longer call subprocess: {stale}. Remove them."
    )


# 5. Core does not import extensions: see test_core_has_no_product_knowledge.py

def test_extension_guard_is_not_removed():
    text = _read(ROOT / "tests" / "test_core_has_no_product_knowledge.py")
    assert "def test_bare_core_does_not_import_extensions" in text, (
        "The rule 'the core does not import extensions' is enforced by "
        "test_bare_core_does_not_import_extensions in test_core_has_no_product_knowledge.py; "
        "restore it rather than weakening the rule."
    )


# 6. Top-level layout -----------------------------------------------------

TOP_LEVEL_ALLOWLIST = {
    ".agents", ".gitattributes", ".github", ".gitignore",
    "AGENTS.md", "CLA.md", "CLAUDE.md", "COMMERCIAL-LICENSE.md",
    "CONTRIBUTING.md", "LICENSE", "README.md", "TASKS.md", "THIRD_PARTY_NOTICES.md",
    "pyproject.toml",
    "catalog", "docs", "examples", "installer", "skills", "src", "tests", "tools",
    # TODO card: legacy entries below; fold into docs/ or remove.
    "PLAN.md", "PLAN_V2.md", "experiments", "external", "references",
}


def _top_level_entries() -> set[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z"],
            capture_output=True, timeout=30, check=True,
        ).stdout.decode("utf-8", errors="replace")
        names = {item.split("/", 1)[0] for item in out.split("\0") if item}
        if names:
            return names
    except (OSError, subprocess.SubprocessError):
        pass
    # Not a git checkout: ignore untracked/ignored working folders.
    ignore = {".git", "__pycache__", ".pytest_cache", "venv", ".venv", "node_modules",
              "inbox", "artifacts"}
    return {p.name for p in ROOT.iterdir() if p.name not in ignore}


def test_top_level_layout_is_within_allowlist():
    extra = sorted(_top_level_entries() - TOP_LEVEL_ALLOWLIST)
    assert not extra, (
        f"New top-level entries: {extra}. A new top-level folder or file needs an ADR in "
        "docs/adr/ (CONTRIBUTING.md, 'Где что лежит'); otherwise put the work into an "
        "existing folder. With an ADR, extend TOP_LEVEL_ALLOWLIST in the same change."
    )


# 7. Vendor notices -------------------------------------------------------

def test_every_vendor_entry_is_in_third_party_notices():
    notices = _read(ROOT / "THIRD_PARTY_NOTICES.md").lower()
    missing = []
    for entry in sorted(VENDOR.iterdir()):
        name = entry.name.lower()
        stem = name.split(".", 1)[0]
        if name not in notices and stem not in notices:
            missing.append(entry.name)
    assert not missing, (
        f"web/vendor/ entries without a line in THIRD_PARTY_NOTICES.md: {missing}. Add the "
        "name, version, license and source there (CONTRIBUTING.md, 'Чужой код'), or do not "
        "vendor it."
    )
