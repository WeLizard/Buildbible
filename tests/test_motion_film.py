"""The film operation uses the usual routes, pinned inputs and cancellable local worker."""
import asyncio
import importlib.util
import json
import os
import re
import sys
import time

import pytest
from pydantic import ValidationError

from buildbible.extensions.workbench import motion_film
from buildbible.onboarding import jobs, mcp_server
from buildbible.server.app import create_app
from conftest import owner_client


SHOT = {"at": 0, "camera": "close", "yaw": 40, "elevation": 5, "framing": 1.2, "cut": True}


@pytest.mark.parametrize("given", [
    {"python": "other.exe"},
    {"fps": 23},
    {"fps": "24"},
    {"duration_s": 181},
    {"accents": [float("nan")]},
    {"accents": [0] * 65},
    {"shots": [{"at": 0}]},
    {"shots": [SHOT, SHOT]},
    {"shots": [{**SHOT, "cut": 1}]},
    {"sync": [{"at": 0, "source": 1}]},
    {"sync": [{"at": 1, "source": 1}, {"at": 2, "source": 1}]},
    {"sync": [{"at": 1, "source": 1}, {"at": 1, "source": 2}]},
    {"duration_s": 1, "sync": [{"at": 1, "source": 1}]},
    {"start_s": 2, "sync": [{"at": 1, "source": 2}]},
])
def test_bad_film_params_are_refused(given):
    with pytest.raises(ValidationError):
        motion_film.FilmParams(**given)


def test_the_worker_gives_the_page_every_module_the_scene_asks_for():
    spec = importlib.util.spec_from_file_location("film_worker", motion_film.WORKER)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    given = worker.assets()
    asked = {m for path in given.values() if "vendor" not in path.parts for m in re.findall(r"^import .* from '\.?(/[^']+)'", path.read_text(encoding="utf-8"), re.M)}
    assert "/film-camera.mjs" in asked and asked <= set(given)


def test_dependency_probe_uses_the_isolated_worker_and_checks_for_libx264(tmp_path, monkeypatch):
    worker = tmp_path / "worker.py"
    worker.touch()
    monkeypatch.setattr(motion_film, "WORKER", worker)
    monkeypatch.setattr(motion_film, "binaries", lambda: ("ffmpeg", "ffprobe"))
    monkeypatch.setattr(motion_film.providers, "python_cmd", lambda _: ["motion-python"])
    seen = []

    def probe(argv, *, timeout):
        seen.append(argv)
        assert timeout == 5
        return jobs.ProgramResult(0, " V....D libx264 libx264 H.264" if argv[0] == "ffmpeg" else "OK")

    monkeypatch.setattr(jobs, "run_program", probe)
    motion_film._probe.cache_clear()
    try:
        assert motion_film.problem(tmp_path) is None
        assert seen == [
            ["ffmpeg", "-hide_banner", "-encoders"], ["ffprobe", "-version"],
            ["motion-python", "-I", "-B", "-X", "utf8", str(worker), "--check"],
        ]
        assert motion_film.problem(tmp_path) is None
        assert len(seen) == 3

        motion_film._probe.cache_clear()
        monkeypatch.setattr(jobs, "run_program", lambda argv, timeout: jobs.ProgramResult(0, " V....D libx264rgb"))
        assert "libx264" in motion_film.problem(tmp_path)

        # what is missing is looked for again soon, what is there is not asked about at every reading of a board
        now = [1e6]
        monkeypatch.setattr(motion_film.time, "monotonic", lambda: now[0])
        assert "libx264" in motion_film.problem(tmp_path)
        monkeypatch.setattr(jobs, "run_program", probe)
        assert "libx264" in motion_film.problem(tmp_path)
        now[0] += motion_film.PROBE_TTL
        assert motion_film.problem(tmp_path) is None
    finally:
        motion_film._probe.cache_clear()


def test_job_contract_from_studio_and_mcp(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    monkeypatch.delenv("BUILDBIBLE_MCP_PROFILE", raising=False)
    app = create_app(state / "bb.db")
    owner = owner_client(app)
    product, companion = tmp_path / "product", tmp_path / "companion"
    product.mkdir()
    (product / "motion.glb").write_bytes(b"animated GLB")
    (product / "audio.wav").write_bytes(b"authorized audio file")
    project = owner.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    assert project.status_code in (200, 201), project.text
    project_url = f"/api/connected/{project.json()['project_id']}"
    monkeypatch.setattr(motion_film, "problem", lambda _: None)
    monkeypatch.setattr(motion_film, "binaries", lambda: (sys.executable, sys.executable))
    monkeypatch.setattr(motion_film.providers, "python_cmd", lambda _: [sys.executable])
    worker = tmp_path / "worker.py"
    worker.write_text("""\
import hashlib, json, sys, time
from pathlib import Path

assert sys.flags.isolated
assert len(sys.argv) == 2
request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
motion = Path(request["motion"])
assert motion.is_absolute() and motion.parent.name == "motion"
assert Path(request["ffmpeg"]).is_absolute() and Path(request["ffprobe"]).is_absolute()
assert motion.read_bytes() == b"animated GLB"
audio = request["audio"]
if audio:
    assert Path(audio).is_absolute() and Path(audio).read_bytes() == b"authorized audio file"
out = Path(request["out"])
assert out.is_absolute()
print("[progress] 0.5 Shooting", flush=True)
if request["params"]["clip"] == "Wait for cancel":
    time.sleep(20)
data = b"mp4"
(out / f"film-{hashlib.sha256(data).hexdigest()[:12]}.mp4").write_bytes(data)
(out / "sheet.jpg").write_bytes(b"jpg")
(out / "recipe.json").write_text(json.dumps(request["params"]), encoding="utf-8")
(out / "report.json").write_text(json.dumps({"has_audio": audio is not None}), encoding="utf-8")
""", encoding="utf-8")
    monkeypatch.setattr(motion_film, "WORKER", worker)
    tool = next(t for t in owner.get("/api/workbench/tools").json()["tools"] if t["id"] == "motion-studio")
    assert motion_film.FILM in tool["operations"]
    operation = jobs.OPERATIONS[motion_film.FILM]
    assert operation.gpu
    needs = jobs._needs
    # This stand-in only writes four small files, even when the routes reload the operation.
    monkeypatch.setattr(jobs, "_needs", lambda op, params: None if op.id == motion_film.FILM else needs(op, params))

    inputs = {}
    for key, name in (("motion", "motion.glb"), ("audio", "audio.wav")):
        pinned = jobs.import_asset(companion, "owner", key, "product", name)
        inputs[key] = f"{key}@{pinned['sha']}"

    server = mcp_server.build_server(companion, "tester", discovery_only=False)
    def call(name, kwargs):
        answer = asyncio.run(server.call_tool(name, kwargs))
        blocks = answer[0] if isinstance(answer, tuple) else getattr(answer, "content", answer)
        return "".join(block.text for block in blocks)

    assert motion_film.FILM in call("list_operations", {})
    help_text = call("tool_help", {"tool": "motion-studio", "operation": motion_film.FILM})
    assert "recipe" in help_text and "audio_start_s" in help_text

    params = {"duration_s": 2.0, "shots": [SHOT], "sync": [{"at": 0.5, "source": 1.5}]}
    launched = owner.post(f"{project_url}/jobs", json={"operation": motion_film.FILM, "inputs": inputs, "params": params})
    assert launched.status_code in (200, 201, 202), launched.text
    from_agent = call("start_job", {"operation": motion_film.FILM, "inputs": {"motion": inputs["motion"]}, "params": params})
    agent_job, operation, *_ = from_agent.split()
    assert operation == motion_film.FILM, from_agent

    for job, has_audio in [(launched.json()["id"], True), (agent_job, False)]:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = owner.get(f"{project_url}/jobs/{job}").json()
            if status["finished"]:
                break
            time.sleep(.05)
        assert status["status"] == "preview", status
        assert sorted(status["outputs"]) == ["film", "recipe", "report", "sheet"]
        job_folder = companion / "jobs" / job
        files = {key: job_folder / output["file"] for key, output in status["outputs"].items()}
        assert sorted((job_folder / "out").iterdir()) == sorted(files.values())
        assert json.loads(files["recipe"].read_text(encoding="utf-8")) == motion_film.FilmParams(**params).model_dump()
        assert json.loads(files["report"].read_text(encoding="utf-8")) == {"has_audio": has_audio}

    launched = owner.post(f"{project_url}/jobs", json={
        "operation": motion_film.FILM, "inputs": inputs, "params": {"clip": "Wait for cancel"},
    })
    assert launched.status_code in (200, 201, 202), launched.text
    job = launched.json()["id"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status = owner.get(f"{project_url}/jobs/{job}").json()
        if (status["progress"] or {}).get("fraction") == .5 or status["finished"]:
            break
        time.sleep(.05)
    assert status["progress"]["fraction"] == .5, status
    stopped = owner.post(f"{project_url}/jobs/{job}/cancel")
    assert stopped.status_code == 200 and stopped.json()["status"] == "cancelled", stopped.text
    out = companion / "jobs" / job / "out"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and list(out.iterdir()):
        time.sleep(.05)
    assert list(out.iterdir()) == []


@pytest.mark.parametrize("bad_output", ["extra_mp4", "wrong_hash", "linked_sheet", "missing_report"])
def test_worker_results_must_be_complete_plain_files(bad_output, tmp_path):
    render = tmp_path / "render"
    render.mkdir()
    film = render / "temporary.mp4"
    film.write_bytes(b"mp4")
    film = film.rename(render / f"film-{jobs.sha_file(film)[:12]}.mp4")
    recipe = render / "recipe.json"
    recipe.write_bytes(b"{}")
    sheet = render / "sheet.jpg"
    sheet.write_bytes(b"jpg")
    report = render / "report.json"
    report.write_bytes(b"{}")
    if bad_output == "extra_mp4":
        (render / "extra.mp4").write_bytes(b"other")
    elif bad_output == "wrong_hash":
        film.rename(render / "film-0123456789ab.mp4")
    elif bad_output == "linked_sheet":
        sheet.unlink()
        os.link(recipe, sheet)
    else:
        report.unlink()
    with pytest.raises(ValueError):
        motion_film._results(render, tmp_path)