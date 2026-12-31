"""A recording made by the browser: its frames come when the camera gives them and its length is not written down, while a
capture counts time by frames. Here it becomes a plain MP4 with even frames."""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs
from .video_compress import FORMATS, binaries, checked, problem

OP = "video-steady"


class SteadyParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fps: int = Field(default=30, ge=12, le=60, title="Кадров в секунду")


def steady(inputs: dict[str, Path], params: SteadyParams, out: Path) -> dict[str, Path]:
    tools = binaries()
    if not tools:
        raise ValueError(problem())
    target = out.resolve(strict=True) / "steady.mp4"
    jobs.report_progress(0.1, "Выравниваю кадры")
    checked([tools[0], "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-protocol_whitelist", "file", "-format_whitelist", FORMATS,
             "-i", str(inputs["video"].resolve(strict=True)), "-map", "0:V:0", "-map", "0:a:0?", "-vf", f"fps={params.fps},pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-threads", "4", "-preset", "fast",
             "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128000", "-movflags", "+faststart", str(target)], cwd=out, timeout=1800)
    if not target.is_file() or not target.stat().st_size:
        raise ValueError("FFmpeg не записал видео.")
    return {"mp4": target}


def configure(_state_dir: Path | None = None) -> list[str]:
    jobs.register(jobs.Operation(
        id=OP, title="Ровные кадры записи", inputs=["video"], params=SteadyParams, run=steady, outputs=["mp4"],
        labels={"video": "Запись с камеры", "mp4": "Ролик с ровными кадрами"},
        about="Запись из браузера становится обычным MP4 с постоянной частотой кадров: так с неё снимают движение. Оригинал не меняется.",
        derives=True, problem=problem))
    return [OP]
