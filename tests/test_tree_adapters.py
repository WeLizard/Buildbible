"""Lightweight adapters that keep API subprocesses under the process-tree runner."""
from __future__ import annotations

import base64
import os
import subprocess
import struct
import sys
from pathlib import Path

import pytest

from buildbible.onboarding import jobs


def test_editor_unwrapper_uses_bounded_tree_runner(tmp_path, monkeypatch):
    from buildbible.extensions.editor_studio import routes

    executable = tmp_path / "unwrapper" / ("xatlas_cli.exe" if os.name == "nt" else "xatlas_cli")
    executable.parent.mkdir()
    executable.touch()
    monkeypatch.setattr(routes, "__file__", str(tmp_path / "routes.py"))
    calls = []

    def run(argv, *, cwd, timeout):
        calls.append((argv, cwd, timeout, cwd.is_dir()))
        (cwd / "out.bin").write_bytes(b"XOU1result")
        return jobs.ProgramResult(0, "")

    monkeypatch.setattr(jobs, "run_program", run)
    body = struct.pack("<4s4If2I", b"XCL1", 0, 1, 1, 0, 1.0, 0, 0)
    body += struct.pack("<4I", 1, 3, 0, 0)
    body += struct.pack("<3f3I", 0, 0, 0, 0, 0, 0)
    assert routes._unwrap(body) == b"XOU1result"
    assert len(calls) == 1 and calls[0][2] == 180
    assert calls[0][0][0] == str(executable.resolve())
    assert calls[0][3]

    monkeypatch.setattr(jobs, "run_program", lambda *a, **k: jobs.ProgramResult(2, "", "bad mesh"))
    with pytest.raises(subprocess.CalledProcessError):
        routes._unwrap(body)

    def timeout(*args, **kwargs):
        raise TimeoutError("stopped")

    monkeypatch.setattr(jobs, "run_program", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        routes._unwrap(body)


def test_motion_lab_uses_tree_runner_and_keeps_timeout_message(tmp_path, monkeypatch):
    from buildbible.extensions.motion_studio import motion_lab

    monkeypatch.setattr(motion_lab, "_config", lambda: (tmp_path, tmp_path / "proctree.py"))
    monkeypatch.setattr(motion_lab, "_request", lambda kind, data, work: {})
    calls = []

    def run(argv, *, cwd, timeout, env):
        calls.append((argv, cwd, timeout, env, cwd.is_dir()))
        (cwd / "intent.zip").write_bytes(b"fixture")
        return jobs.ProgramResult(0, "")

    monkeypatch.setattr(jobs, "run_program", run)
    result = motion_lab.run({"kind": "intent-demo"})
    assert base64.b64decode(result["base64"]) == b"fixture"
    assert calls[0][2] == 600 and calls[0][4]

    monkeypatch.setattr(jobs, "run_program", lambda *a, **k: jobs.ProgramResult(1, "", "failed"))
    with pytest.raises(ValueError, match="Очередь занята или инструмент завершился"):
        motion_lab.run({"kind": "intent-demo"})

    def timeout(*args, **kwargs):
        raise TimeoutError("stopped")

    monkeypatch.setattr(jobs, "run_program", timeout)
    with pytest.raises(ValueError, match="За 10 минут расчёт не завершился"):
        motion_lab.run({"kind": "intent-demo"})


def test_standalone_intent_cli_uses_tree_runner(monkeypatch, tmp_path):
    from buildbible.extensions.motion_studio import contact_tools

    monkeypatch.setenv("BUILDBIBLE_MOTION_HOME", str(tmp_path))
    root = contact_tools.intent_root()
    (root / "intent_retarget").mkdir(parents=True)
    (root / "intent_retarget" / "__main__.py").touch()
    monkeypatch.setattr(contact_tools, "INTENT_COMMIT", "pinned")
    monkeypatch.setattr(contact_tools.shutil, "which", lambda name: name)
    monkeypatch.setattr(contact_tools, "_validate_local_npz", lambda path: None)
    monkeypatch.setattr(contact_tools, "_validate_local_json", lambda path, label: None)
    input_path, intent_path = tmp_path / "input.npz", tmp_path / "intent.json"
    input_path.write_bytes(b"input")
    intent_path.write_text("{}", encoding="utf-8")
    out = tmp_path / "result"
    calls = []

    def run(argv, *, cwd, env=None, timeout):
        calls.append((argv, cwd, timeout))
        if argv[0] == "git":
            return jobs.ProgramResult(0, "pinned")
        output = next(arg.partition("=")[2] for arg in argv if arg.startswith("--output="))
        Path(output).mkdir()
        (Path(output) / "solved_intent.npz").write_bytes(b"fixture")
        return jobs.ProgramResult(0, "")

    monkeypatch.setattr(jobs, "run_program", run)
    assert contact_tools.intent_local_cli([
        "--input", str(input_path), "--intent", str(intent_path), "--output", str(out),
    ]) == 0
    assert [call[2] for call in calls] == [10, contact_tools.RUN_TIMEOUT_SECONDS]
