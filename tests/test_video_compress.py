"""Exercise the same operation and asset handling used by the Studio."""
import hashlib
import shutil
import subprocess
import time

import pytest

from buildbible.extensions.workbench import video_compress as video
from buildbible.server.app import create_app
from conftest import owner_client


@pytest.mark.requires_ffmpeg
@pytest.mark.parametrize("limit", [0, 1])
def test_video_compression_in_studio(tmp_path, monkeypatch, limit):
    encoder = shutil.which("ffmpeg")
    tools = video.binaries()
    if not encoder or not tools:
        pytest.skip("local FFmpeg and ffprobe needed")

    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Test.**\n", encoding="utf-8")
    source = product / "source.avi"
    subprocess.run([
        encoder, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=24",
        "-f", "lavfi", "-i", "sine=frequency=500:sample_rate=48000", "-t", "2",
        "-c:v", "rawvideo", "-c:a", "pcm_s16le", str(source),
    ], check=True, timeout=30)
    before = hashlib.sha256(source.read_bytes()).digest()

    companion = tmp_path / "companion"
    with owner_client(create_app(state / "bb.db")) as owner:
        tools_response = owner.get("/api/workbench/tools")
        assert tools_response.status_code == 200
        assert any(t["id"] == "video-gif" and video.OP in t["operations"] for t in tools_response.json()["tools"])
        response = owner.post("/api/connected", json={"product": str(product), "companion": str(companion)})
        assert response.status_code < 300, response.text
        base = f"/api/connected/{response.json()['project_id']}"
        asset = owner.post(base + "/assets", json={"asset": "clip", "path": source.name})
        assert asset.status_code == 201, asset.text
        request = {"operation": video.OP, "inputs": {"video": "clip@" + asset.json()["sha"]},
                   "params": {"max_mib": limit}}
        result = owner.post(base + "/jobs", json=request)
        assert result.status_code == 202, result.text
        jid = result.json()["id"]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            job = owner.get(f"{base}/jobs/{jid}").json()
            if job["finished"]:
                break
            time.sleep(0.1)
        assert job["status"] == "preview", job
        assert set(job["outputs"]) == {"mp4"}
        output = companion / "jobs" / jid / job["outputs"]["mp4"]["file"]
        assert 0 < output.stat().st_size < source.stat().st_size
        if limit:
            assert output.stat().st_size <= limit * 1024**2
        codecs = subprocess.check_output([tools[1], "-v", "error", "-show_entries", "stream=codec_name",
                                          "-of", "csv=p=0", str(output)], text=True, timeout=10)
        assert set(codecs.splitlines()) == {"h264", "aac"}
        assert hashlib.sha256(source.read_bytes()).digest() == before
