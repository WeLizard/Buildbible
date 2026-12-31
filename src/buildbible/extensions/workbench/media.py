"""Media operations of the workbench: key frames of a video, speech to text.

Both turn one file into new files (pictures, a text) and never change the input: their results are
opened and saved, not applied to an asset (``derives``). The owner starts them in the Studio's
workbench panel; an agent — through the same job contract (``onboarding/jobs.py``).

Programs they need are found on this computer, never taken from a request:

* a decoder of video and sound (``ffmpeg``; its ``ffprobe`` neighbour tells the length) — by PATH and the
  usual install folders;
* for speech: a Python that has the speech library and a folder with a model. The owner names them in his
  registry (``<state dir>/workbench/backends.json``, key ``runtimes.speech``; the command
  ``buildbible runtime set speech model=<folder> [python=<file>] [features=<n>]``). Without ``python``
  BuildBible's own Python is used when the library is installed in it.

The speech library is used by a separate small program (``media_workbench/speech_worker.py``), so
BuildBible itself imports neither the library nor the model.
"""
from __future__ import annotations

import base64
import importlib.util
import json

import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs, programs, services
from ..media_workbench import keyframes as kf
from ..media_workbench import transition_frame as still

DECODER = {"id": "ffmpeg", "kind": "program", "find": {"commands": ["ffmpeg"], "paths": {
    "windows": ["%ProgramFiles%/ffmpeg/bin/ffmpeg.exe", "?:/ffmpeg/bin/ffmpeg.exe"],
    "linux": ["/usr/bin/ffmpeg", "/usr/local/bin/ffmpeg"],
    "darwin": ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"]}}}
WORKER = Path(__file__).resolve().parents[1] / "media_workbench" / "speech_worker.py"
SPEECH_LIBRARY = "sherpa_onnx"
MAX_SCAN = 12000          # scanned frames: a longer video is looked at less often, not for longer
DECODE_TIMEOUT = 2 * 3600
SPEECH_TIMEOUT = 6 * 3600
RATE = 16000
KEYFRAMES, SPEECH = "video-keyframes", "speech-to-text"
SETUP_HINT = ("укажите папку модели командой: buildbible runtime set speech model=<папка модели> "
              "[python=<Python с библиотекой распознавания>] [features=<число признаков модели>]")

_STATE: Optional[Path] = None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class KeyframeParams(_Strict):
    threshold: float = Field(default=0.06, ge=0.005, le=0.5, title="Насколько кадр должен отличаться",
                             description="меньше — кадров больше; 0.06 подходит для обычного видео")
    min_gap: float = Field(default=0.25, ge=0, le=60, title="Пауза между кадрами, секунд")
    max_frames: int = Field(default=60, ge=2, le=200, title="Не больше кадров",
                            description="если подходит больше, берутся самые заметные перемены")
    fps: float = Field(default=10, ge=0.2, le=30, title="Сколько раз в секунду смотреть")
    max_side: int = Field(default=0, ge=0, le=8192, title="Длинная сторона кадра, пикселей",
                          description="0 — как в видео")
    columns: int = Field(default=6, ge=1, le=12, title="Кадров в ряду на листе")


class SpeechParams(_Strict):
    words_per_line: int = Field(default=7, ge=1, le=20, title="Слов в строке субтитров")


def _decoder() -> List[str]:
    """The start of the command line of the program that reads video and sound."""
    found = programs.find(DECODER)
    if not found:
        raise ValueError("На компьютере не найдена программа ffmpeg — она читает видео и звук. "
                         "Установите её и добавьте в PATH")
    return [found]


def _prober() -> Optional[List[str]]:
    """Its neighbour that tells how long a recording is, when it is there."""
    try:
        decoder = Path(_decoder()[0])
    except ValueError:
        return None
    probe = decoder.with_name(decoder.name.lower().replace("ffmpeg", "ffprobe"))
    return [str(probe)] if probe.is_file() else None


def _why(result: jobs.ProgramResult) -> str:
    lines = [line.strip() for line in (result.errors or result.output or "").splitlines() if line.strip()]
    return lines[-1][:300] if lines else f"код завершения {result.code}"


def _duration(source: Path) -> Optional[float]:
    prober = _prober()
    if not prober:
        return None
    try:
        result = jobs.run_program([*prober, "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", str(source)], timeout=120)
        value = float(result.output.strip().splitlines()[-1]) if result.code == 0 and result.output.strip() else 0.0
    except (ValueError, TimeoutError, OSError):
        return None
    return value if value > 0 else None


def sound_inside(source: Path, work: Path) -> str:
    """The sound of a recording as a face track carries it (`sound`), small; an empty string for one without a sound."""
    out = work / "inside.webm"
    result = jobs.run_program([*_decoder(), "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "48000",
                               "-c:a", "libopus", "-b:a", "40k", str(out)], timeout=600)
    try:
        return "data:audio/webm;base64," + base64.b64encode(out.read_bytes()).decode() if result.code == 0 and out.stat().st_size > 200 else ""
    except OSError:
        return ""
    finally:
        out.unlink(missing_ok=True)


def _decoded(duration: Optional[float], low: float, high: float, text: str) -> Callable[[str], None]:
    """Turns the decoder's progress lines into the job's progress between ``low`` and ``high``."""
    def seen(line: str) -> None:
        if not duration or not line.startswith("out_time_us="):
            return
        try:
            done = int(line.split("=", 1)[1]) / 1_000_000 / duration
        except ValueError:
            return
        jobs.report_progress(low + (high - low) * min(1.0, max(0.0, done)), text)
    return seen


def _scale(max_side: int) -> str:
    return (f"scale=w='if(gt(iw,ih),min(iw,{max_side}),-2)':h='if(gt(iw,ih),-2,min(ih,{max_side}))'")


def _keyframes(inputs: Dict[str, Path], params: KeyframeParams, out: Path) -> Dict[str, Path]:
    video = Path(inputs["video"])
    decoder = _decoder()
    work = out / "_work"
    work.mkdir()
    try:
        duration = _duration(video)
        fps = params.fps
        if duration and duration * fps > MAX_SCAN:
            fps = MAX_SCAN / duration
        rate = f"fps={fps:.6g}"
        scan = work / "scan.gray"
        jobs.report_progress(0.02, "Просматриваю видео")
        result = jobs.run_program(
            [*decoder, "-v", "error", "-nostdin", "-y", "-i", str(video), "-an",
             "-vf", f"{rate},scale={kf.SIDE}:{kf.SIDE}:flags=area,format=gray", "-frames:v", str(MAX_SCAN),
             "-f", "rawvideo", "-progress", "pipe:1", "-nostats", str(scan)],
            timeout=DECODE_TIMEOUT, on_line=_decoded(duration, 0.02, 0.5, "Просматриваю видео"))
        if result.code != 0 or not scan.is_file() or scan.stat().st_size < kf.FRAME:
            raise ValueError("Не удалось прочитать видео: " + _why(result))
        frames = kf.Frames()
        with scan.open("rb") as stream:
            while True:
                raw = stream.read(kf.FRAME)
                if len(raw) < kf.FRAME:
                    break
                frames.add(raw)
                if len(frames) % 200 == 0:
                    jobs.check_cancelled()
        scan.unlink()
        times = [index / fps for index in range(len(frames))]
        jobs.report_progress(0.55, f"Просмотрено кадров: {len(frames)}. Выбираю ключевые")
        keep, diffs, used = kf.fit(frames, times, params.threshold, params.min_gap, params.max_frames,
                                   tick=jobs.check_cancelled)

        folder = out / "frames"
        folder.mkdir()
        chosen = "+".join(f"eq(n,{index})" for index in keep)
        filters = [rate, f"select='{chosen}'"] + ([_scale(params.max_side)] if params.max_side else [])
        jobs.report_progress(0.62, f"Сохраняю кадры: {len(keep)}")

        def save(mode: List[str]) -> jobs.ProgramResult:
            return jobs.run_program(
                [*decoder, "-v", "error", "-nostdin", "-y", "-i", str(video), "-an", "-vf", ",".join(filters),
                 *mode, "-q:v", "2", "-start_number", "0", "-progress", "pipe:1", "-nostats",
                 str(folder / "raw_%04d.jpg")],
                timeout=DECODE_TIMEOUT, on_line=_decoded(duration, 0.62, 0.92, f"Сохраняю кадры: {len(keep)}"))

        result = save(["-fps_mode", "vfr"])
        if result.code != 0 and "fps_mode" in result.errors:  # a decoder older than this option
            result = save(["-vsync", "vfr"])
        saved = sorted(folder.glob("raw_*.jpg"))
        if result.code != 0 or not saved:
            raise ValueError("Не удалось сохранить кадры: " + _why(result))
        rows, pictures = [], []
        for order, (file, index) in enumerate(zip(saved, keep)):
            name = kf.frame_name(order, times[index])
            file = file.rename(folder / name)
            rows.append({"file": f"frames/{name}", "t": round(times[index], 2), "diff": round(diffs.get(index, 0.0), 4)})
            pictures.append((file, f"{order}  {times[index]:.2f}s"))
        for extra in saved[len(keep):]:
            extra.unlink()

        jobs.report_progress(0.94, "Собираю лист с кадрами")
        sheet = kf.contact_sheet(pictures, out / "sheet.jpg", params.columns)
        archive = out / "frames.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as bundle:  # pictures are compressed already
            for file, _label in pictures:
                bundle.write(file, file.name)
        report = out / "keyframes.json"
        report.write_text(json.dumps({
            "video": video.name, "duration": round(duration, 2) if duration else round(times[-1], 2),
            "scanned_per_second": round(fps, 4), "scanned_frames": len(frames),
            "threshold": round(used, 4), "threshold_asked": params.threshold, "frames": rows,
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        jobs.report_progress(1.0, f"Готово: кадров {len(rows)} из {len(frames)} просмотренных", artifact=sheet)
        return {"sheet": sheet, "frames": archive, "report": report}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _speech_runtime(state_dir: Optional[Path]) -> Dict[str, Any]:
    """Where the model and the Python with the speech library are; says what is missing in plain words."""
    raw = services.runtimes(state_dir).get("speech") if state_dir is not None else None
    if not isinstance(raw, dict) or not raw.get("model"):
        raise ValueError("Распознавание речи не настроено — " + SETUP_HINT)
    model = Path(str(raw["model"]))
    if not model.is_absolute() or not model.is_dir():
        raise ValueError(f"Папка модели распознавания не найдена: {model}")
    if not (model / "tokens.txt").is_file() or not any(p.suffix.lower() == ".onnx" for p in model.iterdir()):
        raise ValueError(f"В папке модели нет файла модели (.onnx) или tokens.txt: {model}")
    python = raw.get("python")
    if python:
        if not Path(str(python)).is_absolute() or not Path(str(python)).is_file():
            raise ValueError(f"Python для распознавания речи не найден: {python}")
    elif importlib.util.find_spec(SPEECH_LIBRARY) is not None:
        python = sys.executable
    else:
        raise ValueError("В Python самой BuildBible нет библиотеки распознавания речи — "
                         "добавьте python=<Python, где она установлена>: " + SETUP_HINT)

    def number(key: str, default: int, low: int, high: int) -> int:
        value = raw.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"Настройка распознавания «{key}» должна быть целым числом от {low} до {high}")
        return value

    return {"python": str(python), "model": str(model), "features": number("features", 80, 8, 512),
            "threads": number("threads", 4, 1, 64), "title": str(raw.get("title") or "")[:120]}


def _speech(inputs: Dict[str, Path], params: SpeechParams, out: Path) -> Dict[str, Path]:
    source = Path(inputs["media"])
    runtime = _speech_runtime(_STATE)
    decoder = _decoder()
    work = out / "_work"
    work.mkdir()
    try:
        duration = _duration(source)
        sound = work / "sound.s16le"
        jobs.report_progress(0.02, "Достаю звук из записи")
        result = jobs.run_program(
            [*decoder, "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", str(RATE),
             "-f", "s16le", "-progress", "pipe:1", "-nostats", str(sound)],
            timeout=DECODE_TIMEOUT, on_line=_decoded(duration, 0.02, 0.15, "Достаю звук из записи"))
        if result.code != 0 or not sound.is_file():
            raise ValueError("Не удалось прочитать звук из записи: " + _why(result))
        if sound.stat().st_size < RATE // 5:  # less than a tenth of a second
            raise ValueError("В записи нет звука")

        def heard(line: str) -> None:
            if line.startswith("PROGRESS "):
                _word, done, total = line.split()
                share = int(done) / max(1, int(total))
                jobs.report_progress(0.15 + 0.83 * share, f"Распознаю речь: {int(done) // RATE} с из {int(total) // RATE} с")

        jobs.report_progress(0.15, "Загружаю модель распознавания")
        # -I: the program sees neither this folder nor the user's Python settings; -X utf8: its words
        # come back readable whatever the system's code page is (environment settings are ignored under -I).
        result = jobs.run_program(
            [runtime["python"], "-I", "-X", "utf8", str(WORKER), "--audio", str(sound), "--model", runtime["model"],
             "--out", str(work / "text"), "--features", str(runtime["features"]), "--threads", str(runtime["threads"]),
             "--words-per-line", str(params.words_per_line), "--title", runtime["title"]],
            timeout=SPEECH_TIMEOUT, on_line=heard)
        if result.code != 0:
            said = [line[7:] for line in result.output.splitlines() if line.startswith("ERROR: ")]
            raise ValueError("Распознавание не удалось: " + (said[-1][:300] if said else _why(result)))
        produced = {}
        for name, file in (("text", "transcript.txt"), ("subtitles", "subtitles.srt"), ("report", "transcript.json")):
            made = work / "text" / file
            if not made.is_file():
                raise ValueError(f"Распознавание не оставило файл {file}")
            produced[name] = Path(shutil.move(str(made), str(out / file)))
        words = len(json.loads(produced["report"].read_text(encoding="utf-8")).get("words", []))
        jobs.report_progress(1.0, f"Готово: слов {words}")
        return produced
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _keyframes_problem() -> Optional[str]:
    try:
        _decoder()
    except ValueError as exc:
        return str(exc)
    return None


def _speech_problem() -> Optional[str]:
    try:
        _decoder()
        _speech_runtime(_STATE)
    except ValueError as exc:
        return str(exc)
    return None


def _transition_frame_problem() -> Optional[str]:
    try:
        _decoder()
    except ValueError as exc:
        return str(exc)
    if not _prober():
        return "Не найден ffprobe рядом с ffmpeg; он нужен для точного времени кадра."
    return None


def _transition_frame(inputs: Dict[str, Path], params: still.TransitionFrameParams, out: Path) -> Dict[str, Path]:
    decoder, prober = _decoder(), _prober()
    if not prober:
        raise ValueError("Не найден ffprobe рядом с ffmpeg.")
    return still.extract(inputs, params, out, decoder, prober)


def configure(state_dir: Optional[Path]) -> List[str]:
    """Called by the trusted host with its owner-state directory, never a request. The owner's
    registry is read again at every run, so a changed setting takes effect without a restart."""
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None
    jobs.register(jobs.Operation(
        KEYFRAMES, "Ключевые кадры видео", ["video"], KeyframeParams, _keyframes, ["sheet", "frames", "report"],
        about="Оставляет из видео только те кадры, где картинка заметно меняется, и собирает их на один лист "
              "с отметками времени. Само видео не изменяется.",
        labels={"video": "видео", "sheet": "лист с кадрами", "frames": "все кадры архивом",
                "report": "отчёт: время каждого кадра"},
        derives=True, problem=_keyframes_problem))
    jobs.register(jobs.Operation(
        SPEECH, "Распознавание речи", ["media"], SpeechParams, _speech, ["text", "subtitles", "report"],
        about="Превращает речь из звукозаписи или видео в текст и субтитры, со временем каждого слова. "
              "Работает на этом компьютере, без интернета; язык зависит от выбранной модели.",
        labels={"media": "запись: звук или видео", "text": "текст", "subtitles": "субтитры",
                "report": "отчёт: каждое слово со временем"},
        derives=True, problem=_speech_problem))
    jobs.register(jobs.Operation(
        still.OP, "Точный кадр видео", ["video"], still.TransitionFrameParams, _transition_frame,
        ["image", "report"], about="Сохраняет показанный кадр в PNG без уменьшения, с точной привязкой к версии видео.",
        labels={"video": "Видео", "image": "Кадр PNG", "report": "Происхождение кадра"},
        derives=True, problem=_transition_frame_problem))
    return [KEYFRAMES, SPEECH, still.OP]


configure(None)
