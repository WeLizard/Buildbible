"""Shared test policy for BuildBible.

Baseline-truth rules (package 0A):

* A test may only be skipped when it is explicitly marked as depending on the
  environment (``requires_local_data``), a decoder (``requires_ffmpeg``), symlink support/permission
  (``requires_symlinks``), or Windows behavior (``requires_windows``).
  Any other skip is reported as a failure, so a missing dependency can never
  look like a pass.
* ``known_defect`` documents a confirmed, still-open defect. It is an
  ``xfail`` with a reason that must reference the tracking issue or package.
* Tests that call protected API routes use ``owner_client``; tests of the
  authorization boundary itself use a plain ``TestClient``.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# The owner's real client config, resolved before any test can move HOME. Only stat() is ever called on it.
REAL_CLAUDE_JSON = Path(os.path.expanduser("~")) / ".claude.json"

OWNER_HEADER = "X-BuildBible-Owner-Token"

# After a commit git may tidy the repository in the background; its lock file would come and go in the snapshots the tests compare.
for _name, _value in (("maintenance.auto", "false"), ("gc.auto", "0")):
    _slot = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    os.environ.update({f"GIT_CONFIG_KEY_{_slot}": _name, f"GIT_CONFIG_VALUE_{_slot}": _value, "GIT_CONFIG_COUNT": str(_slot + 1)})


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "requires_local_data: needs files that exist only on the owner's machine; "
        "skipped elsewhere and listed in the summary",
    )
    config.addinivalue_line(
        "markers",
        "requires_ffmpeg: needs an installed FFmpeg/ffprobe with the test's required decoder or encoder",
    )
    config.addinivalue_line(
        "markers",
        "requires_symlinks: needs OS support and permission to create a disposable symbolic link",
    )
    config.addinivalue_line(
        "markers",
        "requires_windows: Windows-only behavior; skipped on other systems and listed in the summary",
    )
    config.addinivalue_line(
        "markers",
        "known_defect(reason): confirmed open defect, kept visible as xfail until fixed",
    )


def pytest_collection_modifyitems(config, items):
    for item in items:
        if os.name != "nt" and item.get_closest_marker("requires_windows"):
            item.add_marker(pytest.mark.skip(reason="Windows-only behavior"))
        marker = item.get_closest_marker("known_defect")
        if marker:
            reason = marker.kwargs.get("reason") or (marker.args[0] if marker.args else "")
            if not reason:
                raise pytest.UsageError(f"{item.nodeid}: known_defect needs a reason")
            item.add_marker(pytest.mark.xfail(reason=f"known defect: {reason}", strict=False))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if not report.skipped or hasattr(report, "wasxfail"):
        return
    if any(item.get_closest_marker(name) for name in ("requires_local_data", "requires_ffmpeg", "requires_symlinks", "requires_windows")):
        return
    # Unexpected skip of a required test: turn it into a failure.
    report.outcome = "failed"
    report.longrepr = (
        f"Required test was skipped ({report.longrepr}). "
        "Mark it with the specific environment requirement if truly necessary."
    )


def owner_client(app, **kwargs) -> TestClient:
    """TestClient that authenticates as the owner via the per-process owner token."""
    client = TestClient(app, **kwargs)
    client.headers[OWNER_HEADER] = app.state.session_mgr.owner_token
    return client


def routes_of(app) -> set:
    """Every address the app answers: ``(path, methods)``. FastAPI 0.13x keeps included routers whole, so their
    addresses are not in ``app.routes``: a plain walk over it would pass without having looked at anything."""
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:
        found = app.routes
    else:
        found = iter_route_contexts(app.routes)
    out = {(getattr(r, "path", "") or "", tuple(sorted(getattr(r, "methods", None) or ()))) for r in found}
    assert len([p for p, _ in out if p]) > 5, "no addresses were found: the walk is out of date"
    return out


# ---- Sandbox for agent clients: tests never see the real home, `claude` or `codex` -------------------

_FAKE_CLIENT = r'''import json, os, sys
argv = sys.argv[1:]
log = os.environ.get("BUILDBIBLE_FAKE_CLIENT_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"client": os.path.basename(sys.argv[0]), "argv": argv, "cwd": os.getcwd()}) + chr(10))
home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or ""
if argv[:2] == ["mcp", "add-json"] and home:
    path = os.path.join(home, ".claude.json")
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    name = argv[argv.index("add-json") + 1:][-2]
    data.setdefault("mcpServers", {})[name] = {"fake": True}
    json.dump(data, open(path, "w", encoding="utf-8"))
'''


def _buildbible_entries(path: Path):
    """Count of BuildBible MCP entries (one per project path, names repeat) in the real client config, counted from raw bytes.

    A running Claude Code rewrites ``~/.claude.json`` all the time, so mtime/size would be noise; our own
    entries are what a leaking test adds. Nothing from the file is kept or printed except the count.
    """
    import re
    try:
        raw = path.read_bytes()
    except OSError:
        return 0
    return len(re.findall(rb'"(buildbible-[A-Za-z0-9_.-]+)"\s*:', raw))


def install_fake_clients(bin_dir: Path) -> None:
    """Fake ``claude`` and ``codex`` in ``bin_dir``: log argv, edit only the fake home's ``.claude.json``."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "fake_client.py"
    script.write_text(_FAKE_CLIENT, encoding="utf-8")
    for name in ("claude", "codex"):
        if os.name == "nt":
            body = f'@"{sys.executable}" "{script}" %*' + "\r\n"
            (bin_dir / f"{name}.cmd").write_text(body, encoding="utf-8", newline="")
        else:
            launcher = bin_dir / name
            launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            launcher.chmod(0o755)


@pytest.fixture(scope="session", autouse=True)
def _real_client_config_untouched(tmp_path_factory):
    """Fails the session if any test run changed the owner's real ``~/.claude.json`` (only BuildBible entry names are counted)."""
    before = _buildbible_entries(REAL_CLAUDE_JSON)
    bin_dir = tmp_path_factory.mktemp("fake-clients")
    install_fake_clients(bin_dir)
    mp = pytest.MonkeyPatch()
    mp.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    mp.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(bin_dir))
    mp.setenv("BUILDBIBLE_FAKE_CLIENT_LOG", str(bin_dir / "calls.jsonl"))
    yield bin_dir
    mp.undo()
    added = _buildbible_entries(REAL_CLAUDE_JSON) - before
    assert added <= 0, f"the test run added {added} BuildBible entries to the real ~/.claude.json"


@pytest.fixture(autouse=True)
def _fake_agent_home(tmp_path_factory, monkeypatch):
    """Every test starts with an empty fake home; a test may override these variables itself."""
    home = tmp_path_factory.mktemp("agent-home")
    for key in ("HOME", "USERPROFILE", "BUILDBIBLE_AGENT_HOME"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    return home


# ---- «Перечитать» inside a test: the next tests get back the modules they imported ---------------------

EXTENSIONS = "buildbible.extensions."


@pytest.fixture(scope="session")
def _shipped_registers():
    """What the program itself registers. The registers are one for the whole process, and the files of tests come in any
    order (CI hands them out to several processes)."""
    from buildbible.onboarding import jobs

    jobs.load_operations()
    return [(t, dict(t)) for t in (jobs.OPERATIONS, jobs.TOOLS)]


@pytest.fixture(autouse=True)
def _same_extensions_after_a_reload(_shipped_registers):
    """A test that reloads the workbench leaves new module objects behind, while the test files imported the old ones:
    a later test would patch a module nobody uses any more. After such a test everything is put back as it was."""
    from buildbible.onboarding import jobs

    for table, shipped in _shipped_registers:
        for name, value in shipped.items():
            table.setdefault(name, value)
    modules = {n: (m, dict(vars(m))) for n, m in list(sys.modules.items()) if n.startswith(EXTENSIONS)}
    tables = [(t, dict(t)) for t in (jobs.OPERATIONS, jobs.TOOLS, jobs.LOAD_ERRORS, jobs._OWNER)]
    yield
    if all(sys.modules.get(n) is m for n, (m, _) in modules.items()):
        return
    for name in [n for n in sys.modules if n.startswith(EXTENSIONS)]:
        del sys.modules[name]
    for name, (module, content) in modules.items():
        sys.modules[name] = module
        vars(module).clear()
        vars(module).update(content)
    for name, (module, _) in modules.items():
        parent, _, child = name.rpartition(".")
        if parent in sys.modules:
            setattr(sys.modules[parent], child, module)
    for table, content in tables:
        table.clear()
        table.update(content)
    jobs._SCANNED.clear()


@pytest.fixture(autouse=True)
def _a_computer_with_room(monkeypatch):
    """Heavy jobs wait while the computer is busy (``onboarding/heavy.py``). A test does not depend on what else runs
    on the machine it is run on: it gets a computer with room, or sets the readings it is about."""
    from buildbible.onboarding import heavy
    monkeypatch.setattr(heavy, "measure", lambda: heavy.Reading())
    monkeypatch.setattr(heavy, "_reading", None)
    monkeypatch.setattr(heavy, "_who", None)
    monkeypatch.setattr(heavy, "LINE", heavy._Line())
