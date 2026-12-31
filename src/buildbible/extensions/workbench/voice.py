"""Lips by a voice: a recording (or a text read by a voice of the computer) -> a face track, and the sound that goes with it.

What it needs is named by the owner once (``<state dir>/workbench/backends.json``, ``runtimes.voice``): the folder of the
network Audio2Face-3D v3 and the Python with ONNX Runtime. The network hears sounds and no words, so it does for any language
and for one that does not exist: «тарабарщина» makes the speech impossible to understand (``media_workbench/babble.py``)
before the lips are taken off it.

The track is an ordinary face track (52 ARKit channels, 60 frames a second) with the recording inside, so the bench plays
them together; it also carries how far the lips and brows went, and each character gets the strengths its own face needs.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs, services
from ..media_workbench import babble
from ..media_workbench import face_track as ft
from . import media

HERE = Path(__file__).resolve().parents[1] / "media_workbench"
VOICE = "face-voice"
LIBRARY = "onnxruntime"
TIMEOUT = 2 * 3600
LONGEST = 600  # seconds of speech at once
HEARS = 16000  # numbers of the sound a second: what the network was taught on
SETUP_HINT = "«Анимация персонажа» → «Инструменты» → «Губы по голосу» → «Подключить»: папка сети и Python с onnxruntime"
# whose way of speaking the network takes: the three people it learned from open their mouths differently
SPEAKERS = {"clear": "James", "even": "Mark", "quiet": "Claire"}
FEELS = {"joy": "joy", "sadness": "sadness", "anger": "anger", "fear": "fear", "surprise": "amazement", "disgust": "disgust", "pain": "pain",
         "grief": "grief", "sly": "cheekiness", "breathless": "outofbreath"}

_STATE: Optional[Path] = None


class VoiceParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    text: str = Field(default="", max_length=4000, title="Текст, если записи нет", description="его прочтёт голос этого компьютера")
    babble: bool = Field(default=False, title="Тарабарщина", description="слов не разобрать, голос, чувство и ритм остаются")
    language: int = Field(default=1, ge=1, le=999, title="Какая тарабарщина", description="другое число — другой выдуманный язык; у одного народа держите одно")
    pitch: float = Field(default=0.0, ge=-8, le=8, title="Голос выше или ниже, полутонов")
    speech: Literal["clear", "even", "quiet"] = Field(default="clear", title="Как говорит", description="чётко, ровно или почти не раскрывая рта")
    mood: Literal["", "joy", "sadness", "anger", "fear", "surprise", "disgust", "pain", "grief", "sly", "breathless"] = Field(default="", title="Настроение", description="пусто — спокойно")
    mood_strength: float = Field(default=0.6, ge=0, le=1, title="Сила настроения")


def _runtime(state_dir: Optional[Path]) -> Dict[str, str]:
    raw = services.runtimes(state_dir).get("voice") if state_dir is not None else None
    if not isinstance(raw, dict) or not raw.get("model"):
        raise ValueError("Губы по голосу не настроены — " + SETUP_HINT)
    model = Path(str(raw["model"]))
    if not model.is_absolute() or not (model / "network.onnx").is_file() or not (model / "network_info.json").is_file():
        raise ValueError(f"В папке нет сети Audio2Face-3D (network.onnx, network_info.json): {model}")
    python = raw.get("python")
    if python:
        if not Path(str(python)).is_absolute() or not Path(str(python)).is_file():
            raise ValueError(f"Python для губ по голосу не найден: {python}")
    elif importlib.util.find_spec(LIBRARY) is not None:
        python = sys.executable
    else:
        raise ValueError("В Python самой BuildBible нет onnxruntime — укажите Python, где она установлена: " + SETUP_HINT)
    device = raw.get("device") if raw.get("device") in ("cpu", "cuda", "auto") else "cpu"
    return {"python": str(python), "model": str(model), "device": device}


def _run(argv: List[str], out: Path, what: str, low: float = 0.0, high: float = 0.0, says: str = "") -> str:
    def step(line: str) -> None:
        if high and line.startswith("PROGRESS "):
            _word, done, of = line.split()
            jobs.report_progress(low + (high - low) * int(done) / max(1, int(of)), says)
    result = jobs.run_program(argv, timeout=TIMEOUT, on_line=step)
    if result.code != 0 or not out.is_file():
        said = [line[7:] for line in result.output.splitlines() if line.startswith("ERROR: ")]
        raise ValueError(f"{what}: " + (said[-1][:400] if said else media._why(result)))
    return result.output


def _numbers(source: Path, rate: int, out: Path) -> Path:
    """The sound as the two programs read it: one channel, ``rate`` numbers a second. They start no programs of their own."""
    _run([media._decoder()[0], "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", str(out)], out, "Звук не прочитан")
    return out


def _spoken(text: str, work: Path) -> Path:
    """The text read aloud by a voice of the computer."""
    pwsh = shutil.which("pwsh") if sys.platform == "win32" else None
    if not pwsh:
        raise ValueError("Голос, который читает текст, есть только в Windows: запишите речь или дайте файл со звуком")
    note, out = work / "text.txt", work / "spoken.wav"
    note.write_text(text, encoding="utf-8")
    russian = sum("а" <= c <= "я" or c == "ё" for c in text.lower()) * 2 >= sum(c.isalpha() for c in text)
    _run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(HERE / "speak.ps1"), "-TextFile", str(note), "-Out", str(out), "-Language", "419" if russian else "409"],
         out, "Текст не прочитан")
    return out


def _voice(inputs: Dict[str, Path], params: VoiceParams, out: Path) -> Dict[str, Path]:
    recording, text = inputs.get("sound"), params.text.strip()
    if recording is None and not text:
        raise ValueError("Нужна запись голоса или текст")
    runtime, decoder = _runtime(_STATE), media._decoder()[0]
    work = out / "_work"
    work.mkdir()
    try:
        stem = Path(recording).stem if recording is not None else "speech"
        source, read = (Path(recording), "") if recording is not None else (None, text)
        if source is None:
            jobs.report_progress(0.02, "Голос компьютера читает текст")
            read = babble.nonsense(text, params.language) if params.babble else text  # a text is turned before it is read: a language with words of its own
            source = _spoken(read, work)
        length = media._duration(source)
        if length and length > LONGEST:
            raise ValueError(f"Запись длиннее {LONGEST // 60} минут: разрежьте её по репликам")
        mixed = params.babble and recording is not None
        if mixed or params.pitch:
            jobs.report_progress(0.05, "Делаю речь непонятной" if mixed else "Меняю высоту голоса")
            made = work / "babble.wav"
            _run([runtime["python"], "-I", "-X", "utf8", str(HERE / "babble.py"), "--audio", str(_numbers(source, babble.RATE, work / f"{stem}.24k.f32")), "--out", str(made),
                  "--seed", str(params.language), "--pitch", str(params.pitch), "--mix", str(int(mixed))], made, "Речь не переделана")
            source = made
        jobs.check_cancelled()
        found = work / "face.json"
        feel = {FEELS[params.mood]: params.mood_strength} if params.mood else {}
        _run([runtime["python"], "-I", "-X", "utf8", str(HERE / "voice_worker.py"), "--audio", str(_numbers(source, HEARS, work / f"{stem}.16k.f32")), "--model", runtime["model"], "--out", str(found),
              "--actor", SPEAKERS[params.speech], "--feel", json.dumps(feel), "--device", runtime["device"]], found, "Губы по голосу не посчитаны", 0.1, 0.9, "Слушаю голос")
        jobs.report_progress(0.92, "Собираю дорожку")
        track: Dict[str, Any] = json.loads(found.read_text(encoding="utf-8"))
        sound = out / f"{stem}.voice.ogg"
        _run([decoder, "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "libvorbis", "-q:a", "6", str(sound)], sound, "Звук не записан")
        track.update(source=f"audio2face:{stem}", face_found=1.0, head=[0.0] * (3 * track["n"]),
                     sound=media.sound_inside(source, work))
        file = out / f"{stem}.voice.face.json"
        file.write_text(json.dumps(track, separators=(",", ":")), encoding="utf-8")
        report = {"from": "текст" if recording is None else Path(recording).name, "seconds": round(track["n"] / track["fps"], 2), "babble": params.babble, "language": params.language if params.babble else None,
                  "read": read or None, "speech": params.speech, "mood": params.mood or None, "device": track.pop("device", ""), "peaks": ft.peaks(track)}
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        jobs.report_progress(1.0, f"Готово: {report['seconds']} с речи" + (", слов не разобрать" if params.babble else ""))
        return {"track": file, "sound": sound, "report": out / "report.json"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _problem() -> Optional[str]:
    try:
        media._decoder()
        _runtime(_STATE)
    except ValueError as exc:
        return str(exc)
    return None


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None
    jobs.register(jobs.Operation(
        VOICE, "Губы по голосу", [], VoiceParams, _voice, ["track", "sound", "report"],
        about="По записи голоса (звук или видео со звуком) или по тексту пишет дорожку лица: губы, челюсть, язык, щёки и "
              "брови по кадрам. Язык любой. «Тарабарщина» делает речь непонятной, сохраняя голос и чувство: для героев, "
              "которых игрок понимать не должен.",
        labels={"sound": "запись голоса", "track": "дорожка лица", "report": "отчёт"},
        roles={"track": "face", "sound": "sound"}, ai=True, derives=True, problem=_problem, optional=["sound"]))
    return [VOICE]


configure(None)
