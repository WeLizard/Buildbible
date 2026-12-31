"""A recording of the browser camera: uneven frames and no length written down become a plain MP4 with even frames."""
import json
import shutil
import subprocess

import pytest

from buildbible.extensions.workbench import video_steady as steady
from buildbible.extensions.workbench.video_compress import binaries


@pytest.mark.requires_ffmpeg
def test_a_camera_recording_gets_even_frames(tmp_path):
    encoder, tools = shutil.which("ffmpeg"), binaries()
    if not encoder or not tools:
        pytest.skip("local FFmpeg and ffprobe needed")
    source, out = tmp_path / "camera.webm", tmp_path / "out"
    out.mkdir()
    # an odd height and frames dropped here and there, the way a browser writes them; a live WebM has no length in its header
    subprocess.run([encoder, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=322x240:r=30", "-t", "2", "-vf",
                    "select='mod(n,7)',crop=321:239", "-fps_mode", "vfr", "-c:v", "libvpx", "-pix_fmt", "yuv420p", "-live", "1", str(source)], check=True, timeout=60)
    made = steady.steady({"video": source}, steady.SteadyParams(), out)["mp4"]
    told = json.loads(subprocess.run([tools[1], "-v", "error", "-show_streams", "-show_format", "-of", "json", str(made)], check=True, capture_output=True, timeout=30).stdout)
    stream = next(s for s in told["streams"] if s["codec_type"] == "video")
    assert stream["codec_name"] == "h264" and stream["r_frame_rate"] == stream["avg_frame_rate"] == "30/1"
    assert stream["width"] % 2 == stream["height"] % 2 == 0
    assert abs(float(told["format"]["duration"]) - 2) < 0.2 and abs(int(stream["nb_frames"]) - 60) <= 4
