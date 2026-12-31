"""Render a motion clip through the same job queue for Studio and MCP."""
from __future__ import annotations

import json
import re
import stat
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...onboarding import jobs
from ...storage.safe_io import is_inside
from ..motion_studio import providers
from .motion_carry import complaint, progress_line
from .video_compress import binaries

FILM = "motion-film"
WORKER = Path(__file__).resolve().parents[1] / "motion_studio" / "film_worker.py"
TIMEOUT = 2 * 3600
PROBE_TTL, FINE_TTL = 30, 600     # seconds what is missing is remembered, and that all is there: a board asks at every reading
CAMERA = Literal["wide", "follow", "close", "face"]
Yaw = Annotated[float, Field(ge=-180, le=180)]
Elevation = Annotated[float, Field(ge=-30, le=90)]
Framing = Annotated[float, Field(ge=.5, le=1.6)]
FilmTime = Annotated[float, Field(ge=0, le=180)]
SourceTime = Annotated[float, Field(ge=0, le=3600)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Shot(_Strict):
    at: FilmTime = Field(title="Секунда в ролике")
    camera: CAMERA = Field(title="План")
    yaw: Yaw = Field(title="Поворот камеры, °")
    elevation: Elevation = Field(title="Высота камеры, °")
    framing: Framing = Field(title="Приближение")
    cut: bool = Field(title="Склейка", description="Если выключено, камера плавно едет от прошлого ключа.")


class SyncPoint(_Strict):
    at: FilmTime = Field(title="Секунда в ролике")
    source: SourceTime = Field(title="Секунда в клипе GLB")


class FilmParams(_Strict):
    clip: str = Field(default="", max_length=200, title="Клип в файле GLB", description="Пусто — первый клип.")
    fps: Literal[24, 25, 30, 50, 60] = Field(default=30, title="Кадров в секунду")
    start_s: SourceTime = Field(default=0.0, title="Начало в клипе GLB, с")
    duration_s: FilmTime = Field(default=0.0, title="Длительность ролика, с",
                                 description="0 — весь остаток движения, если выходит не больше 180 секунд.")
    speed: float = Field(default=1.0, ge=.1, le=4, title="Скорость движения")
    audio_start_s: float = Field(default=0.0, ge=0, le=86400, title="Начало в аудиофайле, с")
    audio_fade_s: float = Field(default=0.0, ge=0, le=10, title="Затухание звука, с")
    format: Literal["portrait", "landscape", "square"] = Field(
        default="portrait", title="Формат кадра",
        json_schema_extra={"enum_titles": {"portrait": "вертикальный", "landscape": "горизонтальный", "square": "квадратный"}})
    quality: Literal["draft", "hd", "master"] = Field(
        default="draft", title="Качество",
        json_schema_extra={"enum_titles": {"draft": "360 пкс", "hd": "720 пкс", "master": "1080 пкс, улучшенное сглаживание"}})
    camera: CAMERA = Field(
        default="follow", title="План",
        json_schema_extra={"enum_titles": {"wide": "общий", "follow": "слежение в полный рост", "close": "по грудь", "face": "лицо"}})
    yaw: Yaw = Field(default=0.0, title="Поворот камеры, °")
    elevation: Elevation = Field(default=5.0, title="Высота камеры, °")
    framing: Framing = Field(default=1.0, title="Приближение")
    stage: Literal["neon", "studio", "dark"] = Field(
        default="neon", title="Сцена",
        json_schema_extra={"enum_titles": {"neon": "неон", "studio": "студия", "dark": "тёмная"}})
    glow: float = Field(default=.7, ge=0, le=2, title="Сила свечения")
    beat: float = Field(default=1.0, ge=0, le=2, title="Сила световых акцентов")
    fade_s: float = Field(default=0.0, ge=0, le=10, title="Затемнение в конце, с")
    eyes: bool = Field(default=False, title="Оставить свечение красных глаз при затемнении",
                       description="Действует, если у модели есть материал FS_Demon_Red.")
    accents: list[FilmTime] = Field(default_factory=list, max_length=64, title="Время световых акцентов, с")
    shots: list[Shot] = Field(default_factory=list, max_length=32, title="Ключи камеры")
    sync: list[SyncPoint] = Field(default_factory=list, max_length=64, title="Точки синхронизации движения")

    @model_validator(mode="after")
    def check_order(self) -> FilmParams:
        if any(a.at >= b.at for a, b in zip(self.shots, self.shots[1:])):
            raise ValueError("Время ключей камеры должно строго возрастать.")
        last_at, last_source = 0.0, self.start_s
        for point in self.sync:
            if point.at <= last_at or point.source <= last_source:
                raise ValueError("Время синхронизации должно строго возрастать в ролике и в клипе после их начала.")
            if point.at >= (self.duration_s or 180.0):
                raise ValueError("Точки синхронизации должны быть внутри ролика, до его конца.")
            last_at, last_source = point.at, point.source
        return self


def _python(state: Optional[Path]) -> list[str]:
    return [*providers.python_cmd(state), "-I", "-B", "-X", "utf8", str(WORKER)]


def _check_notice(argv: list[str], title: str) -> Optional[str]:
    try:
        result = jobs.run_program(argv, timeout=5)
    except (OSError, TimeoutError) as exc:
        return f"{title}. {exc}"
    if result.code:
        return f"{title}. {complaint(result)}"
    if argv[-1] == "-encoders" and not re.search(r"^\s*V\S*\s+libx264\b", result.output, re.M):
        return "В FFmpeg нет кодировщика libx264."
    return None


@lru_cache(maxsize=32)
def _probe(worker: tuple[str, ...], ffmpeg: str, ffprobe: str, period: int) -> Optional[str]:
    return (
        _check_notice([ffmpeg, "-hide_banner", "-encoders"], "Не удалось проверить FFmpeg")
        or _check_notice([ffprobe, "-version"], "Не удалось запустить ffprobe")
        or _check_notice([*worker, "--check"], "Нужны Playwright в Python мастерской и локальный Chromium, Chrome или Edge")
    )


def problem(state: Optional[Path]) -> Optional[str]:
    if not WORKER.is_file():
        return "В этой сборке отсутствует программа съёмки ролика."
    tools = binaries()
    if not tools:
        return "Нужны FFmpeg и ffprobe в одной папке."
    asked, now = (tuple(_python(state)), *tools), time.monotonic()
    return _probe(*asked, int(now / FINE_TTL)) and _probe(*asked, -1 - int(now / PROBE_TTL))


def _results(render: Path, work: Path) -> dict[str, Path]:
    if render.is_symlink() or not is_inside(render.resolve(), work.resolve()):
        raise ValueError("Папка результата съёмки должна находиться внутри задания.")
    films = list(render.glob("*.mp4"))
    if len(films) != 1:
        raise ValueError("Съёмка должна оставить ровно один файл MP4.")
    files = {"film": films[0], "sheet": render / "sheet.jpg",
             "recipe": render / "recipe.json", "report": render / "report.json"}
    for path in files.values():
        try:
            info = path.lstat()
        except FileNotFoundError:
            raise ValueError(f"Съёмка не оставила файл {path.name}.") from None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size == 0:
            raise ValueError(f"Результат {path.name} должен быть обычным непустым файлом без ссылок.")
    if files["film"].name != f"film-{jobs.sha_file(files['film'])[:12]}.mp4":
        raise ValueError("Имя файла MP4 не совпадает с его контрольной суммой.")
    return files


def shoot(inputs: dict[str, Path], params: FilmParams, out: Path, state: Optional[Path]) -> dict[str, Path]:
    """The film itself, for an operation of its own or for a part of another one."""
    motion = inputs["motion"].resolve(strict=True)
    if motion.suffix.lower() != ".glb":
        raise ValueError("Для съёмки нужен анимированный файл .glb.")
    audio = inputs.get("audio")
    why = problem(state)
    if why:
        raise ValueError(why)
    tools = binaries()
    if tools is None:
        raise ValueError("Нужны FFmpeg и ffprobe в одной папке.")
    ffmpeg, ffprobe = (str(Path(tool).absolute()) for tool in tools)

    out = out.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="_film-", dir=out) as folder:
        work = Path(folder)
        render = work / "render"
        render.mkdir()
        request = work / "request.json"
        request.write_text(json.dumps({
            "motion": str(motion),
            "audio": str(audio.resolve(strict=True)) if audio else None,
            "ffmpeg": ffmpeg,
            "ffprobe": ffprobe,
            "out": str(render),
            "params": params.model_dump(mode="json"),
        }, ensure_ascii=False), encoding="utf-8")
        jobs.report_progress(0.0, "Подготовка съёмки")
        result = jobs.run_program([*_python(state), str(request)], cwd=work, timeout=TIMEOUT, on_line=progress_line)
        if result.code:
            raise ValueError(f"Ролик не снят. {complaint(result)}")
        staged = _results(render, work)
        jobs.check_cancelled()
        files = {name: path.replace(out / path.name) for name, path in staged.items()}
    jobs.report_progress(1.0, "Ролик снят")
    return files


def register(state: Callable[[], Optional[Path]]) -> str:
    jobs.register(jobs.Operation(
        FILM, "Снять ролик с персонажем", ["motion"], FilmParams,
        lambda inputs, params, out: shoot(inputs, params, out, state()),
        ["film", "sheet", "recipe", "report"],
        gpu=True, derives=True, optional=["audio"], problem=lambda: problem(state()),
        about="Снимает анимацию из GLB с выбранными планом, сценой и светом. Можно добавить аудиодорожку, "
              "ключи камеры, точки синхронизации и световые акценты. Ролик, лист кадров, рецепт и отчёт сохраняются вместе.",
        labels={"motion": "персонаж с движением (.glb)", "audio": "звуковая дорожка, необязательно",
                "film": "ролик (.mp4)", "sheet": "контактный лист (.jpg)", "recipe": "настройки съёмки (.json)",
                "report": "сведения о результате (.json)"},
        roles={"film": "video", "sheet": "preview"},
    ))
    return FILM