"""BuildBible as an installed program: it starts with no console, a second start opens the same Studio, and it is closed by name."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from buildbible import desktop
from buildbible.server.reach import studio_is_running

ROOT = Path(__file__).resolve().parents[1]
windows = pytest.mark.skipif(os.name != "nt", reason="[needs: windows] the installed program is for Windows")


@pytest.fixture
def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_strange_python_does_not_get_into_the_studio(monkeypatch):
    for name in ("PYTHONPATH", "PYTHONHOME", "PythonStartup"):
        monkeypatch.setenv(name, "elsewhere")
    child = desktop.environment()
    assert not {"PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"} & {k.upper() for k in child}
    assert child["PYTHONNOUSERSITE"] == "1" and os.environ["PYTHONPATH"] == "elsewhere"


def test_a_long_log_makes_room_and_one_earlier_log_is_kept(tmp_path):
    log = desktop.log_file(tmp_path)
    log.write_bytes(b"x" * (desktop.LOG_LIMIT + 1))
    assert desktop.log_file(tmp_path) == log and not log.exists()
    assert log.with_name("studio.previous.log").stat().st_size == desktop.LOG_LIMIT + 1


def test_a_port_of_another_program_is_said_in_words(monkeypatch, tmp_path, port):
    said = []
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "tell", said.append)
    with socket.socket() as other:
        other.bind(("127.0.0.1", port))
        other.listen()
        assert desktop.start(port, []) == 1
    assert "занят другой программой" in said[0] and not (tmp_path / "logs").exists()


@windows
def test_it_starts_hidden_opens_once_and_closes_by_name(monkeypatch, tmp_path, port):
    from buildbible.server.tray import ask_to_stop
    said = []
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "tell", said.append)
    monkeypatch.setattr(desktop, "environment", lambda: {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"})
    monkeypatch.setattr(sys, "executable", str(Path(sys.executable).with_name("python.exe")))
    assert not ask_to_stop(port), "nothing listens yet"
    try:
        assert desktop.start(port, ["--no-browser"]) == 0, said
        assert studio_is_running(f"http://127.0.0.1:{port}")
        assert desktop.start(port, ["--no-browser"]) == 0, "a second start signs in to the same Studio"
        log = (tmp_path / "logs" / "studio.log").read_text(encoding="utf-8")
        assert "GET /" not in log, "one-time links of the access log are not kept"
    finally:
        assert desktop.stop(port) == 0
    assert not studio_is_running(f"http://127.0.0.1:{port}") and desktop.stop(port) == 0 and not said
