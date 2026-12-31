"""Exact frame extraction through the shared Jobs contract."""
import json
import shutil
import subprocess

import pytest
from PIL import Image, ImageDraw

from buildbible.extensions.workbench import media
from buildbible.onboarding import jobs
from buildbible.onboarding.adopt import adopt_project

COLORS = ((255, 0, 0), (0, 255, 0), (0, 0, 255))
OP = "video-transition-frame"

pytestmark = pytest.mark.requires_ffmpeg


@pytest.fixture
def setup_clip(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("fixture needs ffmpeg and ffprobe")
    product, companion = tmp_path / "product", tmp_path / "companion"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Demo.**\n", encoding="utf-8")
    adopt_project(product, companion, db_path=tmp_path / "state" / "buildbible.db")
    for number, color in enumerate(COLORS):
        frame = Image.new("RGB", (192, 106), color)
        ImageDraw.Draw(frame).text((12, 12), str(number), fill=(255, 255, 255))
        frame.save(product / f"number-{number}.png")
    media.configure(None)

    def register(rate=60, *, vfr=False, multiple=False, duplicate=False):
        mapping = ["-map", "0:v", "-map", "0:v"] if multiple else []
        timing = (["-vf", "setpts=if(eq(N\\,1)\\,3\\,N*4)", "-fps_mode", "vfr"] if vfr else
                  ["-vf", "setpts=0", "-fps_mode", "passthrough"] if duplicate else [])
        clip = product / "numbered.mkv"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-framerate", str(rate), "-i",
                        str(product / "number-%d.png"), *mapping, *timing, "-c:v", "ffv1", str(clip)],
                       check=True, capture_output=True, timeout=30)
        previous = jobs.asset_state(companion, "take")["sha"] if jobs.asset_exists(companion, "take") else None
        sha = jobs.add_asset_file(companion, "owner", "take", clip.name, clip, expected=previous)["sha"]
        return f"take@{sha}"
    return companion, register


@pytest.mark.parametrize(("rate", "vfr", "presented"), [(30, False, 0.033), (60, False, 0.017),
                                                         (60, True, 0.050)])
def test_presentation_frame_and_receipt(setup_clip, rate, vfr, presented):
    companion, register = setup_clip
    pin = register(rate, vfr=vfr)
    newer = register(24)  # advance the asset, then extract from the old pinned revision
    assert newer != pin
    state = jobs.start_job(companion, "owner", OP, {"video": pin}, {"timestamp_seconds": presented})
    assert state["status"] == "preview", state
    folder = companion / "jobs" / state["id"]
    png = folder / state["outputs"]["image"]["file"]
    receipt = json.loads((folder / state["outputs"]["report"]["file"]).read_text(encoding="utf-8"))
    revision = pin.split("@")[1]
    assert receipt["input"] == {"asset": "take", "sha": revision}
    assert receipt["frame"]["index"] == 1
    assert receipt["frame"]["timestamp_seconds"] == pytest.approx(presented)
    assert receipt["image"]["sha256"] == state["outputs"]["image"]["sha"]
    with Image.open(png) as picture, Image.open(companion.parent / "product" / "number-1.png") as original:
        assert picture.format == "PNG"
        assert picture.size == original.size
        assert picture.convert("RGB").tobytes() == original.tobytes()
    assert jobs.asset_state(companion, "take")["sha"] == newer.split("@")[1]


@pytest.mark.parametrize("timestamp", [0.010, 9.0])
def test_between_frames_or_outside_fails_without_still(setup_clip, timestamp):
    companion, register = setup_clip
    state = jobs.start_job(companion, "owner", OP, {"video": register()}, {"timestamp_seconds": timestamp})
    assert state["status"] == "failed"
    assert not list((companion / "jobs" / state["id"] / "out").iterdir())
    assert "timestamp" in str(state).lower()


def test_explicit_stream_and_pts_and_ambiguous_stream_rejection(setup_clip):
    companion, register = setup_clip
    pin = register(multiple=True)
    state = jobs.start_job(companion, "owner", OP, {"video": pin}, {"frame_pts": 17})
    assert state["status"] == "failed"
    assert "stream" in str(state).lower()
    state = jobs.start_job(companion, "owner", OP, {"video": pin}, {"frame_pts": 17, "stream_index": 1})
    assert state["status"] == "preview", state
    folder = companion / "jobs" / state["id"]
    receipt = json.loads((folder / state["outputs"]["report"]["file"]).read_text(encoding="utf-8"))
    assert receipt["frame"]["stream_index"] == 1
    assert receipt["frame"]["pts"] == "17"


def test_duplicate_pts_fails_without_still(setup_clip):
    companion, register = setup_clip
    state = jobs.start_job(companion, "owner", OP, {"video": register(duplicate=True)}, {"frame_pts": 0})
    assert state["status"] == "failed"
    assert not list((companion / "jobs" / state["id"] / "out").iterdir())
    assert "timestamp" in str(state).lower()


@pytest.mark.parametrize("params", [{}, {"frame_pts": 0, "timestamp_seconds": 0.0},
                                    {"timestamp_seconds": float("nan")}, {"frame_pts": True}])
def test_bad_request_fails_before_job(setup_clip, params):
    companion, register = setup_clip
    with pytest.raises(ValueError, match="Bad parameters"):
        jobs.start_job(companion, "owner", OP, {"video": register()}, params)

def test_mp4_60fps_rounded_browser_pts_distinct_from_30fps(setup_clip):
    companion, _ = setup_clip
    product = companion.parent / "product"
    ffmpeg = shutil.which("ffmpeg")
    clip = product / "web-preview.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-framerate", "60", "-i", str(product / "number-%d.png"),
                    "-c:v", "mpeg4", "-bf", "2", "-q:v", "2", str(clip)],
                   check=True, capture_output=True, timeout=30)
    sha = jobs.add_asset_file(companion, "owner", "mp4", clip.name, clip)["sha"]
    inputs, params = {"video": f"mp4@{sha}"}, {"timestamp_seconds": 0.016667}
    state = jobs.start_job(companion, "owner", OP, inputs, params, key="frame-1")
    assert state["status"] == "preview", state
    folder = companion / "jobs" / state["id"]
    receipt = json.loads((folder / state["outputs"]["report"]["file"]).read_text(encoding="utf-8"))
    assert receipt["frame"]["index"] == 1
    assert receipt["frame"]["timestamp_exact"] == "1/60"
    with Image.open(folder / state["outputs"]["image"]["file"]) as image:
        assert image.size == (192, 106)
        red, green, blue = image.convert("RGB").getpixel((150, 70))
        assert red < 20 and green > 235 and blue < 20
    same = jobs.start_job(companion, "owner", OP, inputs, params, key="frame-1")
    different = jobs.start_job(companion, "owner", OP, inputs, {"timestamp_seconds": 0.033333}, key="frame-1")
    assert same["id"] == state["id"]
    assert different["status"] == "preview" and different["id"] != state["id"]
    assert different["outputs"]["image"]["sha"] != state["outputs"]["image"]["sha"]


def test_unknown_origin_requires_explicit_ticks(setup_clip):
    companion, _ = setup_clip
    product = companion.parent / "product"
    clip = product / "offset.mkv"
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-framerate", "60",
                    "-i", str(product / "number-%d.png"), "-output_ts_offset", "1",
                    "-c:v", "ffv1", str(clip)], check=True, capture_output=True, timeout=30)
    sha = jobs.add_asset_file(companion, "owner", "offset", clip.name, clip)["sha"]
    inputs = {"video": f"offset@{sha}"}
    failed = jobs.start_job(companion, "owner", OP, inputs, {"timestamp_seconds": 1.017})
    assert failed["status"] == "failed"
    assert "origin" in str(failed).lower()
    assert not list((companion / "jobs" / failed["id"] / "out").iterdir())
    state = jobs.start_job(companion, "owner", OP, inputs, {"frame_pts": 1017})
    assert state["status"] == "preview", state


def test_tampered_pinned_revision_is_rejected(setup_clip):
    companion, register = setup_clip
    pin = register()
    snapshot = companion / jobs.asset_state(companion, "take")["file"]
    snapshot.write_bytes((companion.parent / "product" / "number-0.png").read_bytes())
    state = jobs.start_job(companion, "owner", OP, {"video": pin}, {"frame_pts": 0})
    assert state["status"] == "failed"
    assert "changed after its revision was pinned" in str(state)
    assert not list((companion / "jobs" / state["id"] / "out").iterdir())


def test_owner_http_registry_and_workspace_artifacts(setup_clip, tmp_path, monkeypatch):
    from time import monotonic, sleep

    from buildbible.server.app import create_app
    from conftest import owner_client

    companion, register = setup_clip
    register()
    source = companion / jobs.asset_state(companion, "take")["file"]
    state_dir = tmp_path / "http-state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state_dir))
    product = tmp_path / "http-product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Demo.**\n", encoding="utf-8")
    owner = owner_client(create_app(state_dir / "buildbible.db"))
    target = tmp_path / "http-companion"
    setup = owner.post("/api/connected", json={"product": str(product), "companion": str(target)})
    base = f"/api/connected/{setup.json()['project_id']}"
    reloaded = owner.post("/api/workbench/reload")
    assert reloaded.status_code == 200 and not any("media" in name for name in reloaded.json()["load_errors"])
    operation = next(op for op in owner.get(f"{base}/workbench").json()["operations"] if op["id"] == OP)
    assert operation["derives"] is True and operation["problem"] is None
    asset = owner.put(f"{base}/assets/shot/content?name=numbered.mkv", content=source.read_bytes())
    assert asset.status_code == 201
    pin = f"shot@{asset.json()['sha']}"
    response = owner.post(f"{base}/jobs", json={"operation": OP, "inputs": {"video": pin},
                                                "params": {"timestamp_seconds": 0.017}})
    assert response.status_code == 202, response.text
    jid = response.json()["id"]
    deadline = monotonic() + 10
    while monotonic() < deadline:
        job = owner.get(f"{base}/jobs/{jid}").json()
        if job["finished"]:
            break
        sleep(0.03)
    assert job["status"] == "preview", job
    for name in ("image", "report"):
        file = job["outputs"][name]["file"]
        served = owner.get(f"{base}/file", params={"root": "companion", "path": f"jobs/{jid}/{file}"})
        assert served.status_code == 200
        assert served.content == (target / "jobs" / jid / file).read_bytes()
    assert jobs.asset_state(target, "shot")["sha"] == asset.json()["sha"]

