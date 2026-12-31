"""Local video compression: a film, or a stretch of it, becomes a smaller MP4. Its screen is «Видео и GIF» (``video_gif.py``)."""
from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from statistics import median
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs, programs
from .media import DECODER, _decoded


OP = "video-compress"
FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,flv,ogg,gif,apng"
LOOPED = (".gif", ".apng", ".png")
LOCAL = ["-protocol_whitelist", "file", "-format_whitelist", FORMATS]


class Stretch(BaseModel):
    """Which part of a film is taken, and how large and how often its pictures are."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    from_s: float = Field(default=0, ge=0, le=86400, title="Начало, секунд")
    to_s: float = Field(default=0, ge=0, le=86400, title="Конец, секунд (0 — до конца)")
    height: int = Field(default=0, ge=0, le=4320, title="Высота кадра, пикселей (0 — как есть)", description="Меньший кадр не увеличивается.")
    fps: float = Field(default=0, ge=0, le=120, title="Кадров в секунду (0 — как есть)")


class CompressParams(Stretch):
    crf: int = Field(default=23, ge=18, le=35, title="Качество (меньше число — выше качество)")
    max_mib: int = Field(default=0, ge=0, le=4096, title="Лимит, МиБ (0 — без лимита)",
                         description="При заданном лимите используется два прохода вместо настройки качества.")
    sound: bool = Field(default=True, title="Сохранить звук")


def binaries() -> tuple[str, str] | None:
    ffmpeg = programs.find(DECODER)
    if not ffmpeg:
        return None
    ffprobe = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
    return (ffmpeg, str(ffprobe)) if ffprobe.is_file() else None


def problem() -> str | None:
    if not binaries():
        return "Нужны FFmpeg и ffprobe в одной папке."


def checked(argv: list[str], *, cwd: Path, timeout: int, on_line: Optional[Callable[[str], None]] = None) -> str:
    result = jobs.run_program(argv, cwd=cwd, timeout=timeout, on_line=on_line)
    if result.code:
        raise ValueError(f"{Path(argv[0]).stem}: {(result.errors or result.output).strip()[-500:]}")
    return result.output


def _asked(source: Path, *words: str) -> str:
    """What the file says of itself."""
    tools = binaries()
    if not tools:
        raise ValueError(problem())
    try:
        return checked([tools[1], "-v", "error", *LOCAL, *words, str(source)], cwd=source.parent, timeout=60)
    except ValueError as exc:
        raise ValueError("Файл не читается как ролик: он повреждён или другого вида.") from exc


def moments(source: Path, begins: float, from_s: float = 0.0, to_s: float = 0.0) -> List[float]:
    """When its pictures are shown, seconds from the beginning. Of a stretch: from the picture shown at ``from_s`` on, or some before it
    (a film is read from its key pictures). ``begins`` is what ``facts`` says."""
    part = [f"{begins + from_s:.3f}" if from_s else "", f"{begins + to_s + 1:.3f}" if to_s else ""]
    told = _asked(source, "-select_streams", "V:0", *(["-read_intervals", "%".join(part)] if any(part) else []), "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0")
    out = set()
    for line in told.splitlines():
        at, _, flags = line.partition(",")
        try:
            out.add(round(float(at) - begins, 6)) if "D" not in flags else None
        except ValueError:
            pass
    return sorted(at for at in out if not to_s or at <= to_s)


PACE = 20.0  # so many seconds of a film tell how often its pictures come


def facts(source: Path) -> Dict[str, Any]:
    """What a film is like: ``seconds``, ``width``, ``height`` as it is shown, ``fps``, ``codec``, ``sound``; ``even`` — its pictures come at
    even moments, ``begins`` — the moment its own clock starts with. A film may say nothing of its length (one recorded by a browser) or
    be wrong about its pictures in a second: then the pictures themselves are looked at."""
    told = json.loads(_asked(source, "-show_entries", "format=duration,start_time:stream=codec_type,codec_name,width,height,nb_frames,"
                             "avg_frame_rate,r_frame_rate,duration:stream_disposition=attached_pic:stream_side_data=rotation", "-of", "json"))
    streams = told.get("streams") or []
    film = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    if film is None:
        raise ValueError("Во входном файле нет видеодорожки.")

    def number(value: Any) -> float:
        top, _, bottom = str(value or "").partition("/")
        try:
            found = float(top) / float(bottom or 1)
        except (ValueError, ZeroDivisionError):
            return 0.0
        return found if math.isfinite(found) and found > 0 else 0.0
    turned = any(int(number(abs(side.get("rotation") or 0))) % 180 == 90 for side in film.get("side_data_list") or [])
    size = [int(film.get("width") or 0), int(film.get("height") or 0)]
    whole = told.get("format") or {}
    begins, seconds = number(whole.get("start_time")), number(whole.get("duration")) or number(film.get("duration"))
    seen = moments(source, begins, 0, PACE if seconds else 0)
    steps = [b - a for a, b in zip(seen, seen[1:])]
    said = [v for v in (number(film.get("avg_frame_rate")), number(film.get("r_frame_rate"))) if 0 < v <= 1000]
    fps, even = next(iter(said), 0.0), True
    if len(steps) > 1:
        # clocks that count by milliseconds shake the steps a little; a missing picture makes one twice as long
        measured, even = len(steps) / (seen[-1] - seen[0]), max(steps) < 1.5 * min(steps) + 0.001
        fps = next((v for v in said if abs(v - measured) < 0.02 * measured), measured) if even else said[0] if said and number(film.get("nb_frames")) else measured
    if not seconds and seen:
        seconds = seen[-1] + (median(steps) if steps else 0.04)
    return {"seconds": round(seconds, 3), "width": size[turned], "height": size[not turned], "codec": film.get("codec_name") or "", "fps": round(fps, 3),
            "sound": any(s.get("codec_type") == "audio" for s in streams), "even": even, "begins": begins}


def stretch(params: Stretch, film: Dict[str, Any]) -> tuple[List[str], float]:
    """The words for the decoder that take the asked part, and how long it is (0: the film does not say how long it is)."""
    whole = film["seconds"]
    end = min(params.to_s or whole, whole) if whole else params.to_s
    if (params.to_s and params.to_s <= params.from_s) or (whole and params.from_s >= whole):
        raise ValueError("Конец отрезка должен быть позже начала и внутри ролика.")
    length = max(0.0, end - params.from_s) if end else 0.0
    return (["-ss", f"{params.from_s:.3f}"] if params.from_s else []) + (["-t", f"{length:.3f}"] if params.to_s and length else []), length


def pictures(params: Stretch, film: Dict[str, Any]) -> List[str]:
    """The filters that make its pictures as large and as frequent as asked; nothing is made larger or more frequent than it is."""
    out = [f"fps={params.fps:g}"] if params.fps and (not film["fps"] or params.fps < film["fps"] - 0.01) else []
    return out + ([f"scale=-2:{params.height // 2 * 2}:flags=lanczos"] if params.height and params.height < film["height"] else [])


def compress(inputs: dict[str, Path], params: CompressParams, out: Path) -> dict[str, Path]:
    tools = binaries()
    if not tools:
        raise ValueError(problem())
    ffmpeg = tools[0]
    source = inputs["video"].resolve(strict=True)
    out = out.resolve(strict=True)
    target = out / f"{source.stem}-compressed.mp4"
    film = facts(source)
    cut, duration = stretch(params, film)
    sound = film["sound"] and params.sound
    source_size = source.stat().st_size
    limit = params.max_mib * 1024**2
    # A file that opens everywhere as it is, with nothing taken off it: only a smaller one is worth making.
    same = film["codec"] == "h264" and source.suffix.lower() == ".mp4" and film["sound"] == sound and not (cut or pictures(params, film))
    if same and limit >= source_size > 0:
        raise ValueError(f"Ролик уже меньше {params.max_mib} МБ: сжимать нечего.")
    audio_rate = 96_000 if limit else 128_000
    base = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
            *LOCAL, *cut, "-i", str(source), "-map", "0:V:0", "-c:v",
            "libx264", "-threads", "4", "-preset", "medium", "-vf",
            ",".join([*pictures(params, film), "pad=ceil(iw/2)*2:ceil(ih/2)*2"]), "-pix_fmt", "yuv420p", "-progress", "pipe:1", "-nostats"]
    if sound:
        audio = ["-map", "0:a:0", "-c:a", "aac", "-b:a", str(audio_rate)]
    else:
        audio = ["-an"]
    with tempfile.TemporaryDirectory(prefix="encode-", dir=out) as scratch:
        tmp = Path(scratch)
        candidate = tmp / "candidate.mp4"
        mode = ["-crf", str(params.crf)]
        if limit:
            if duration <= 0:
                raise ValueError("Не удалось определить длительность для заданного лимита.")
            rate = int(limit * 8 * 0.94 / duration) - (audio_rate if sound else 0)
            if rate < 80_000:
                raise ValueError("Лимит слишком мал для длительности ролика. Увеличьте лимит.")
            if film["seconds"]:  # a file smaller than the limit is not blown up to it
                rate = max(80_000, min(rate, int(source_size * 8 / film["seconds"])))
            mode = ["-b:v", str(rate), "-passlogfile", str(tmp / "pass")]
            jobs.report_progress(0.10, "Анализ видео (1 из 2)")
            checked([*base, *mode, "-pass", "1", "-an", "-f", "null", "-"], cwd=tmp, timeout=7200,
                    on_line=_decoded(duration, 0.10, 0.45, "Анализ видео (1 из 2)"))
            mode += ["-pass", "2"]
        low = 0.45 if limit else 0.05
        jobs.report_progress(low, "Сжатие видео")
        checked([*base, *mode, *audio, "-movflags", "+faststart", str(candidate)], cwd=tmp, timeout=7200, on_line=_decoded(duration, low, 0.98, "Сжатие видео"))
        size = candidate.stat().st_size
        if not size:
            raise ValueError("FFmpeg не записал видео.")
        if limit and size > limit:
            raise ValueError("Видео не уложилось в лимит. Увеличьте лимит или выберите режим качества.")
        if size >= source_size and same:
            raise ValueError("Результат не меньше оригинала. Выберите более сильное сжатие.")
        candidate.rename(target)
    jobs.report_progress(1.0, f"Готово: {source_size / 1024**2:.2f} → {size / 1024**2:.2f} МиБ")
    return {"mp4": target}


def configure(state_dir: Path | None) -> list[str]:
    jobs.register(jobs.Operation(
        id=OP, title="Сжать видео", inputs=["video"], params=CompressParams, run=compress,
        outputs=["mp4"], labels={"video": "Исходное видео или GIF", "mp4": "Сжатый MP4"},
        about="Локальный MP4 (H.264/AAC) из всего ролика или его отрезка. Выберите качество или лимит размера. Оригинал не меняется.",
        roles={"mp4": "video"}, derives=True, problem=problem,
    ))
    return [OP]
