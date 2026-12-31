"""Save a decoded presentation frame, not a resampled thumbnail or generic seek preview."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...onboarding import jobs

OP = "video-transition-frame"
# Only self-contained video container demuxers; do not interpret a pinned file as a playlist,
# concat script, or image sequence. Do not fetch anything from the network.
_CONTAINER_OPTIONS = ["-protocol_whitelist", "file", "-format_whitelist",
                      "mov,matroska,avi,mpegts,ogg,flv,asf,mpeg"]
_TIMESTAMP_TOLERANCE = Fraction(1, 1_000_000)  # accommodates rounded browser mediaTime; not a seek step
_PROBE_TIMEOUT = 120
_DECODE_TIMEOUT = 120


class TransitionFrameParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    timestamp_seconds: Optional[float] = Field(default=None, ge=0, description="Presented frame mediaTime")
    frame_pts: Optional[int] = Field(default=None, ge=-(1 << 63), lt=1 << 63,
                                     description="Exact source presentation timestamp in stream ticks")
    stream_index: Optional[int] = Field(default=None, ge=0, le=65535,
                                         description="Absolute stream index; omit only for a single video stream")

    @model_validator(mode="after")
    def selector(self) -> TransitionFrameParams:
        if (self.timestamp_seconds is None) == (self.frame_pts is None):
            raise ValueError("Provide exactly one of timestamp_seconds or frame_pts")
        return self


def _digest(file: Path) -> str:
    digest = hashlib.sha256()  # hashlib.file_digest is Python 3.11+, the package supports 3.10
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _input_pin(out: Path, source: Path) -> dict:
    job = jobs.current_job()
    if not job or out.parent.name != job:
        raise ValueError("An exact frame requires an input pinned through the workbench Jobs contract")
    manifest = json.loads((out.parent / "manifest.json").read_text(encoding="utf-8"))
    pin = manifest["inputs"]["video"]
    if _digest(source) != pin["sha"]:
        raise ValueError("Video bytes do not match the pinned revision")
    return pin


def _stream(prober: list[str], source: Path, params: TransitionFrameParams) -> Tuple[int, Fraction]:
    result = jobs.run_program(
        [*prober, "-v", "error", *_CONTAINER_OPTIONS, "-select_streams", "V", "-show_entries",
         "format=start_time:stream=index,start_time,time_base", "-of", "json", str(source)],
        timeout=_PROBE_TIMEOUT)
    if result.code or result.errors.strip():
        raise ValueError("Cannot identify video streams: " + result.errors[-300:])
    try:
        info = json.loads(result.output)
        streams = info.get("streams", [])
        if params.stream_index is not None:
            streams = [s for s in streams if s["index"] == params.stream_index]
        if len(streams) != 1:
            raise ValueError("Choose exactly one actual video stream (not a cover image) with stream_index")
        stream = streams[0]
        if params.timestamp_seconds is not None:
            origins = (info.get("format", {}).get("start_time"), stream.get("start_time"))
            if any(origin is None or Fraction(origin) != 0 for origin in origins):
                raise ValueError("Timestamp origin is not zero or is unknown; select by exact frame_pts instead")
        time_base = Fraction(stream["time_base"])
        if time_base <= 0:
            raise ValueError("Invalid video stream timestamp time base")
        return stream["index"], time_base
    except (KeyError, TypeError, ArithmeticError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot establish video stream timestamp identity") from exc


def _find(prober: list[str], source: Path, params: TransitionFrameParams,
          stream: int, time_base: Fraction) -> Tuple[int, int]:
    requested = Fraction(str(params.timestamp_seconds)) if params.timestamp_seconds is not None else None
    count = 0
    last_pts = None
    found = None
    ambiguous = False

    def scan(line: str) -> None:
        nonlocal count, last_pts, found, ambiguous
        if not line.startswith("frame|"):
            return
        index = count
        count += 1
        columns = dict(field.split("=", 1) for field in line.split("|")[1:] if "=" in field)
        try:
            pts = int(columns["pts"])
            if int(columns["stream_index"]) != stream or int(columns["best_effort_timestamp"]) != pts:
                raise ValueError()
        except (KeyError, ValueError):
            ambiguous = True
            return
        if (last_pts is not None and pts <= last_pts) or (index == 0 and requested is not None and pts != 0):
            ambiguous = True
        last_pts = pts
        matches = pts == params.frame_pts if requested is None else abs(pts * time_base - requested) <= _TIMESTAMP_TOLERANCE
        if matches:
            if found is not None:
                ambiguous = True
            found = index, pts

    result = jobs.run_program(
        [*prober, "-v", "error", *_CONTAINER_OPTIONS, "-select_streams", str(stream), "-show_frames",
         "-show_entries", "frame=stream_index,pts,best_effort_timestamp", "-of", "compact=p=1:nk=0",
         str(source)], timeout=_PROBE_TIMEOUT, on_line=scan)
    if result.code or result.errors.strip():
        raise ValueError("Cannot read video frame timestamps: " + result.errors[-300:])
    if ambiguous:
        raise ValueError("Ambiguous frame timestamps: missing, repeated, inconsistent, or unsupported timestamp origin")
    if found is None:
        raise ValueError("No frame matches this timestamp; pass the presented frame mediaTime or exact frame_pts")
    return found


def _decode(decoder: list[str], source: Path, target: Path, stream: int,
            index: int, pts: int, time_base: Fraction) -> Tuple[int, int]:
    # Decoding from the beginning keeps the presentation index independent of seek behavior.
    # showinfo checks independently that FFmpeg picked the exact PTS proven by ffprobe.
    result = jobs.run_program(
        [*decoder, "-hide_banner", "-nostats", "-nostdin", "-v", "info", "-xerror", "-n", "-copyts",
         *_CONTAINER_OPTIONS, "-i", str(source), "-map", f"0:{stream}",
         "-vf", f"select=eq(n\\,{index}),showinfo=checksum=0", "-frames:v", "1",
         "-fps_mode", "passthrough", "-f", "image2", "-c:v", "png", "-update", "1", str(target)],
        timeout=_DECODE_TIMEOUT)
    evidence = [line for line in result.errors.splitlines() if "Parsed_showinfo_" in line]
    bases = [Fraction(m.group(1)) for line in evidence
             if (m := re.search(r"config in time_base:\s*(\d+/\d+)", line))]
    frames = [int(m.group(1)) for line in evidence if (m := re.search(r"\bn:\s*\d+\s+pts:\s*(-?\d+)\b", line))]
    if result.code or bases != [time_base] or frames != [pts] or not target.is_file():
        raise ValueError("Decoder could not prove the same exact frame and timestamp as the video probe")
    with Image.open(target) as png:
        if png.format != "PNG":
            raise ValueError("Decoder did not produce PNG")
        png.verify()
        return png.size


def extract(inputs: dict[str, Path], params: TransitionFrameParams, out: Path,
            decoder: list[str], prober: list[str]) -> dict[str, Path]:
    source = inputs["video"]
    pin = _input_pin(out, source)
    image = out / "transition-frame.png"
    report = out / "transition-frame.json"
    if image.exists() or report.exists():
        raise ValueError("Transition frame output already exists; it will not be overwritten")
    jobs.report_progress(0.1, "Checking the presented frame timestamp")
    stream, time_base = _stream(prober, source, params)
    index, pts = _find(prober, source, params, stream, time_base)
    jobs.report_progress(0.65, "Saving the exact frame at source resolution")
    work = out / "_frame-work"
    work.mkdir()
    created = []
    try:
        temp = work / image.name
        width, height = _decode(decoder, source, temp, stream, index, pts, time_base)
        receipt = {"schema": "bb.transition-frame/1", "job": jobs.current_job(), "input": pin,
                   "request": params.model_dump(exclude_none=True),
                   "frame": {"stream_index": stream, "index": index, "pts": str(pts),
                             "time_base": str(time_base), "timestamp_exact": str(pts * time_base),
                             "timestamp_seconds": float(pts * time_base)},
                   "image": {"file": image.name, "sha256": _digest(temp), "width": width, "height": height}}
        jobs.check_cancelled()
        with image.open("xb") as target, temp.open("rb") as data:
            created.append(image)
            shutil.copyfileobj(data, target)
        with report.open("x", encoding="utf-8") as target:
            created.append(report)
            json.dump(receipt, target, indent=2, ensure_ascii=False)
            target.write("\n")
        return {"image": image, "report": report}
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(work)
