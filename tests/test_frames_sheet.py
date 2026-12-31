"""The review sheet «до | после | эталон» of BuildBible and the comparison of two takes in a gate (V-89)."""
from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pydantic import BaseModel

from buildbible.extensions.media_workbench import frames_sheet as fs
from buildbible.extensions.workbench import frames
from buildbible.onboarding import jobs, pipelines
from buildbible.onboarding.adopt import adopt_project


def _frame(path: Path, square=None, shift=0, size=(160, 120)) -> Path:
    image = Image.new("RGB", size, (90, 90, 96))
    draw = ImageDraw.Draw(image)
    rng = random.Random(7)  # an irregular texture: a periodic one gives the phase correlation several equal peaks
    for _ in range(40):
        x, y, r = rng.randrange(size[0]), rng.randrange(size[1]), rng.randrange(3, 14)
        draw.ellipse([x + shift - r, y - r, x + shift + r, y + r], fill=(rng.randrange(120, 200),) * 3)
    if square:
        draw.rectangle(square, fill=(220, 40, 40))
    image.save(path)
    return path


def _wait(predicate, timeout=30.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timeout: {what}")


class Paint(BaseModel):
    seed: int = 1


def _paint(inputs, params, out):
    """A take that makes a picture: seed 1 a plain frame, any other seed adds a red square. Every take names its
    file after its seed, as generators do; its «look» is a picture in one take and a video in another."""
    look = out / ("look.png" if params.seed == 1 else "look.mp4")
    look.write_bytes(b"not compared: a picture against a video")
    return {"picture": _frame(out / f"frame_{params.seed}.png", None if params.seed == 1 else (40, 30, 70, 60)),
            "look": look, "note": _note(out)}


def _note(out: Path) -> Path:
    (out / "note.txt").write_text("не картинка", encoding="utf-8")
    return out / "note.txt"


@pytest.fixture
def ops():
    had = frames.SHEET in jobs.OPERATIONS
    frames.configure(None)
    jobs.register(jobs.Operation("tp-paint", "Нарисовать", [], Paint, _paint, ["picture", "look", "note"], derives=True,
                                 labels={"picture": "кадр"}))
    yield
    jobs.OPERATIONS.pop("tp-paint", None)
    if not had:
        jobs.OPERATIONS.pop(frames.SHEET, None)


@pytest.fixture
def companion(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Кадр.**\n", encoding="utf-8")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return companion


# ---- the sheet itself ------------------------------------------------------------------------------------------

def test_the_sheet_shows_where_a_frame_changed(tmp_path):
    before = fs.FrameSet("до", {"front": _frame(tmp_path / "a.png")}, "a")
    after = fs.FrameSet("после", {"front": _frame(tmp_path / "b.png", (40, 30, 70, 60))}, "b")
    report = fs.build([before, after], out=tmp_path / "sheet.jpg", title="проба")
    view = report["views"][0]
    assert view["change"] > 0.02 and report["comparable"] and not report["warnings"]
    x0, y0, x1, y1 = view["pairs"][0]["box"]
    assert 38 <= x0 <= 42 and 28 <= y0 <= 32 and 69 <= x1 <= 73 and 59 <= y1 <= 63
    assert report["columns"] == ["до", "после", "разница: после − до"]
    with Image.open(tmp_path / "sheet.jpg") as sheet:
        assert sheet.width > 3 * 400  # three columns of 600 px frames at most, never shrunk to a thumbnail


def test_a_moved_camera_or_another_size_is_said_not_hidden(tmp_path):
    a = _frame(tmp_path / "a.png")
    moved = fs.compare(Image.open(a), Image.open(_frame(tmp_path / "b.png", shift=9)))
    assert not moved.same_camera and any("камера сдвинута" in w for w in moved.warnings)
    resized = fs.compare(Image.open(a), Image.open(_frame(tmp_path / "c.png", size=(200, 150))))
    assert any("разный размер" in w for w in resized.warnings)


def test_video_frames_are_taken_through_the_given_programs(tmp_path):
    calls = []

    def run(argv):
        calls.append(Path(argv[0]).name)
        if argv[0] == "probe":
            return "2.0\n"
        _frame(Path(argv[-1]))
        return ""

    tools = fs.Programs(ffmpeg="decode", ffprobe="probe", run=run)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"not decoded here")
    found = fs.read_set("клип", video, tmp_path, 3, None, tools)
    assert sorted(found.frames) == ["t0000.33s", "t0001.00s", "t0001.67s"] and calls == ["probe"] + ["decode"] * 3
    with pytest.raises(ValueError, match="ffprobe"):
        fs.read_set("клип", video, tmp_path, 3, None, fs.Programs(ffmpeg="decode", ffprobe=None, run=run))
    exact = fs.read_set("клип", video, tmp_path, 3, [0.5, 1.5], fs.Programs(ffmpeg="decode", ffprobe=None, run=run))
    assert sorted(exact.frames) == ["t0000.50s", "t0001.50s"], "exact seconds need no length of the video"
    unknown = fs.Programs(ffmpeg="decode", ffprobe="probe", run=lambda argv: "N/A\n")
    with pytest.raises(ValueError, match="Не узнать длину"):
        fs.read_set("клип", video, tmp_path, 3, None, unknown)


# ---- an output of a job as an input ----------------------------------------------------------------------------

def test_an_output_of_a_finished_job_is_an_input_pinned_by_its_content(ops, companion):
    painted = jobs.start_job(companion, "owner", "tp-paint", {}, {"seed": 2})
    made = painted["outputs"]["picture"]
    ref = f"job:{painted['id']}/picture@{made['sha']}"
    sheet = jobs.start_job(companion, "owner", frames.SHEET, {"after": ref}, {"title": "один кадр"})
    assert sheet["status"] == "preview" and set(sheet["outputs"]) == {"sheet", "report"}
    assert sheet["inputs"]["after"] == {"job": painted["id"], "output": "picture", "sha": made["sha"]}
    assert not (companion / "jobs" / sheet["id"] / "scratch").exists()

    with pytest.raises(ValueError, match="не тот"):
        jobs.start_job(companion, "owner", frames.SHEET, {"after": ref.replace(made["sha"][:4], "0000")}, {})
    with pytest.raises(ValueError, match="нет готового выхода"):
        jobs.start_job(companion, "owner", frames.SHEET, {"after": f"job:{painted['id']}/other@{made['sha']}"}, {})
    (companion / "jobs" / painted["id"] / made["file"]).write_bytes(b"changed afterwards")
    with pytest.raises(ValueError, match="не тот"):
        jobs.start_job(companion, "owner", frames.SHEET, {"after": ref}, {})


def test_a_gate_finds_a_workshop_operation_nobody_loaded_yet(ops, companion, tmp_path, monkeypatch):
    """An agent's next take and the run state right after a restart come through paths that never loaded the
    workbench modules: the gate loads them itself instead of failing with «Unknown operation»."""
    import sys

    (tmp_path / "product" / "art").mkdir()
    _frame(tmp_path / "product" / "art" / "frame.png")
    sha = jobs.import_asset(companion, "owner", "frame", "product", "art/frame.png")["sha"]
    run = pipelines.start_gated(companion, "owner", frames.SHEET, {"after": f"frame@{sha}"}, {"title": "лист"},
                                edit=["title"])
    _settled(companion, run["id"], 1)

    monkeypatch.delitem(sys.modules, frames.__name__)  # as in a fresh process: the module is not imported
    monkeypatch.delitem(jobs.OPERATIONS, frames.SHEET)
    monkeypatch.setattr(jobs, "_SCANNED", set(), raising=False)
    state = pipelines.run_state(companion, run["id"])
    assert "title" in state["steps"][0]["edit"], f"the owner sees the fields he may change; {jobs.LOAD_ERRORS}"
    jobs.OPERATIONS.pop(frames.SHEET)
    sys.modules.pop(frames.__name__)
    getattr(jobs, "_SCANNED", set()).clear()
    pipelines.again(companion, "agent:test", run["id"], pipelines.GATED_STEP, edits={"title": "ещё раз"})
    takes = _settled(companion, run["id"], 2)["steps"][0]["takes"]
    assert takes[1]["status"] == "review" and not takes[1]["error"]


# ---- two takes of a gate ---------------------------------------------------------------------------------------

def _settled(companion, run, count):
    def check():
        state = pipelines.run_state(companion, run)
        takes = state["steps"][0]["takes"]
        return state if len(takes) >= count and takes[count - 1]["status"] not in pipelines.LIVE else None
    return _wait(check, what=f"take {count}")


def _two_takes(companion):
    run = pipelines.start_gated(companion, "owner", "tp-paint", {}, {"seed": 1}, title="Кадр героя", edit=["seed"])
    _settled(companion, run["id"], 1)
    pipelines.verdict(companion, run["id"], pipelines.GATED_STEP, 1, "rejected", "добавь знак", again=True,
                      edits={"seed": 2})
    _settled(companion, run["id"], 2)
    return run["id"]


def _sheet_done(companion, job):
    return _wait(lambda: (lambda s: s if s["finished"] else None)(jobs.job_state(companion, job)), what="sheet")


def test_a_take_is_compared_with_the_take_before_it_on_one_sheet(ops, companion):
    run = _two_takes(companion)
    with pytest.raises(ValueError, match="разных"):
        pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 2, 2)
    with pytest.raises(ValueError, match="нет дубля 7"):
        pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 1, 7)
    found = pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 1, 2)
    assert [s["output"] for s in found["sheets"]] == ["picture"], "a text, and a picture against a video, are not compared"
    sheet = _sheet_done(companion, found["sheets"][0]["job"])
    assert sheet["status"] == "preview" and sheet["origin"] == {"compared_in": run, "step": pipelines.GATED_STEP}
    assert sheet["params"]["title"].endswith("· кадр: дубль 1 → дубль 2")
    report = json.loads((companion / "jobs" / sheet["id"] / sheet["outputs"]["report"]["file"]).read_text("utf-8"))
    assert len(report["views"]) == 1, "frame_1.png and frame_2.png are one view: the files of two takes pair up"
    assert report["views"][0]["change"] > 0.02 and report["comparable"]
    assert "изменилось" in sheet["progress"]["text"]
    again = pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 1, 2)
    assert again["sheets"][0]["job"] == sheet["id"], "the same pair shows the sheet already made"
    state = pipelines.run_state(companion, run)
    assert [t["status"] for t in state["steps"][0]["takes"]] == ["rejected", "review"], "comparing judges nothing"


def test_the_owner_compares_in_the_studio_and_an_agent_through_mcp(ops, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from buildbible.onboarding.mcp_server import build_server
    from buildbible.server.app import create_app
    from conftest import owner_client

    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    product = tmp_path / "product2"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Кадр.**\n", encoding="utf-8")
    app = create_app(tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp2")}).json()
    companion = tmp_path / "comp2"
    run = _two_takes(companion)
    url = f"/api/connected/{made['project_id']}/pipeline-runs/{run}/steps/{pipelines.GATED_STEP}/compare"
    assert TestClient(app).post(url, json={"a": 1, "b": 2}).status_code == 401
    assert owner.post(url, json={"a": 1, "b": 99}).status_code == 422
    answer = owner.post(url, json={"a": 1, "b": 2})
    assert answer.status_code == 202
    job = answer.json()["sheets"][0]["job"]
    assert _sheet_done(companion, job)["by"] == "owner"

    server = build_server(companion, "tester")
    assert "compare_takes" in {t.name for t in asyncio.run(server.list_tools())}
    result = asyncio.run(server.call_tool("compare_takes", {"run": run, "step": pipelines.GATED_STEP, "a": 1, "b": 2}))
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    assert job in "".join(getattr(c, "text", str(c)) for c in content), "the same pair is the same sheet"


def test_a_sheet_that_failed_is_made_anew_on_the_next_click(ops, companion, monkeypatch):
    run = _two_takes(companion)
    real = fs.build

    def broken(*args, **kwargs):
        raise ValueError("нет библиотеки")

    monkeypatch.setattr(fs, "build", broken)
    first = pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 1, 2)["sheets"][0]
    assert _sheet_done(companion, first["job"])["status"] == "failed"
    monkeypatch.setattr(fs, "build", real)
    second = pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 1, 2)["sheets"][0]
    assert second["job"] != first["job"] and _sheet_done(companion, second["job"])["status"] == "preview"
    third = pipelines.compare_takes(companion, "owner", run, pipelines.GATED_STEP, 1, 2)["sheets"][0]
    assert third["job"] == second["job"], "a sheet that was made is shown again, not made once more"
