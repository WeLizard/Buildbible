"""tools/studio_busy.py: the restart script's check that no job runs in the owner's Studio."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from buildbible.onboarding import jobs, machine_tools

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("studio_busy", ROOT / "tools" / "studio_busy.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_programs_opened_from_the_studio_are_named_apart_from_its_work(tmp_path):
    folder = tmp_path / "workbench" / "services"
    folder.mkdir(parents=True)
    (folder / "live@game.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    (folder / "gone.json").write_text(json.dumps({"pid": 2 ** 22 + 1}), encoding="utf-8")
    (folder / "broken.json").write_text("{", encoding="utf-8")
    said = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "studio_busy.py"), "--services"], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "BUILDBIBLE_STATE_DIR": str(tmp_path)})
    assert said.returncode == 0 and said.stdout.split() == [str(os.getpid())], said.stderr
    assert (folder / "gone.json").exists(), "the check only reads"


def test_only_jobs_with_a_live_worker_hold_the_studio(tmp_path, monkeypatch):
    live, gone = tmp_path / "live", tmp_path / "gone"
    live.mkdir()
    gone.mkdir()
    projects = [{"id": "a", "name": "Живой", "companion": str(live)},
                {"id": "b", "name": "Брошенный", "companion": str(gone)},
                {"id": "c", "name": "Без папки", "companion": str(tmp_path / "missing")}]
    monkeypatch.setattr(machine_tools, "connected_projects", lambda db: projects)
    monkeypatch.setattr(jobs, "open_jobs", lambda companion: {"j-1": "running"})
    monkeypatch.setattr(jobs, "worker_alive", lambda companion, job: Path(companion) == live)
    assert machine_tools.running_jobs(tmp_path / "x.db") == ["Живой: задание j-1 (running)"]

    monkeypatch.setattr(jobs, "worker_alive", lambda companion, job: False)
    assert machine_tools.running_jobs(tmp_path / "x.db") == []
