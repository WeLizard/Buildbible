"""«Речь в текст»: a recording → its text by time, words to listen to and mend, the text and subtitles kept (V-02).

The operation ``speech-to-text`` is a slot of the media pack (``media_workbench/pack``) with two engines, each an
executor here:

* ``speech-sherpa-ctc`` — the owner's own sherpa-onnx CTC model (a folder with one ``.onnx`` and ``tokens.txt``) in a
  Python that has the library: ``buildbible runtime set speech model=<folder> [python=<file>] [features=<n>]``;
* ``speech-tinyasr`` — TinyASR (Apache-2.0), about 37 MB, on the processor only: its WebAssembly build run by the
  ``wasmtime`` package. The files are pinned in the engine's data (commit, git blob of each); the owner downloads them
  once with the tool's button (``model_get``), into ``<state>/cache/speech/tinyasr`` or the folder he names:
  ``buildbible runtime set speech-tiny [folder=<folder>] [python=<Python with wasmtime>]``.

Both are started as the separate program ``media_workbench/speech_worker.py``, so BuildBible imports neither the
library nor the model. A mended text is kept by the action ``save_text``: the words with their times become a text, a
SubRip file and the list of words, three files in work (a new version of each when they are there already).
"""
from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
import math
import re
import shutil
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ...onboarding import engines, jobs, pipelines
from ...onboarding.documents import DEVICE_NAME
from ..media_workbench import speech_worker as sw
from . import media
from .folders import GUIDES
from .review_bin import companion_of

SLOT = "speech-to-text"
TOOL = "speech-text"
PACK = Path(__file__).resolve().parents[1] / "media_workbench" / "pack"
UI_DIR = Path(__file__).resolve().parents[1] / "speech_studio" / "ui"
WORKER = Path(__file__).resolve().parents[1] / "media_workbench" / "speech_worker.py"
SPEECH_LIBRARY, WASM_LIBRARY = "sherpa_onnx", "wasmtime"
SPEECH_TIMEOUT = 6 * 3600
PINNED = "pinned.json"   # the model folder names what it was downloaded from; written last
MOST_WORDS = 200_000     # about twenty hours of speech
SETUP_HINT = ("укажите папку модели командой: buildbible runtime set speech model=<папка модели> "
              "[python=<Python с библиотекой распознавания>] [features=<число признаков модели>]")

_STATE: Optional[Path] = None
_LOCK = threading.Lock()
_DOWNLOADS: Dict[str, Dict[str, Any]] = {}   # model folder → {running, loaded, total, error}


class Refused(ValueError):
    pass


# ---- the program and the sound -----------------------------------------------------------------------------------

def _python_with(library: str, settings: Dict[str, Any], hint: str) -> str:
    """The Python the owner named, or BuildBible's own when the library is installed in it."""
    python = settings.get("python")
    if python:
        if not Path(str(python)).is_absolute() or not Path(str(python)).is_file():
            raise ValueError(f"Python для распознавания речи не найден: {python}")
        return str(python)
    if importlib.util.find_spec(library) is not None:
        return sys.executable
    raise ValueError(hint)


def _recognize(inputs: Dict[str, Path], out: Path, python: str, arguments: List[str]) -> Dict[str, Path]:
    """The sound of the recording → the program → text, subtitles and the report among the job's outputs."""
    source = Path(inputs["media"])
    decoder = media._decoder()
    work = out / "_work"
    work.mkdir()
    try:
        duration = media._duration(source)
        sound = work / "sound.s16le"
        jobs.report_progress(0.02, "Достаю звук из записи")
        result = jobs.run_program(
            [*decoder, "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", str(media.RATE),
             "-f", "s16le", "-progress", "pipe:1", "-nostats", str(sound)],
            timeout=media.DECODE_TIMEOUT, on_line=media._decoded(duration, 0.02, 0.15, "Достаю звук из записи"))
        if result.code != 0 or not sound.is_file():
            raise ValueError("Не удалось прочитать звук из записи: " + media._why(result))
        if sound.stat().st_size < media.RATE // 5:  # less than a tenth of a second
            raise ValueError("В записи нет звука")

        def heard(line: str) -> None:
            if line.startswith("PROGRESS "):
                _word, done, total = line.split()
                share = int(done) / max(1, int(total))
                jobs.report_progress(0.15 + 0.83 * share, f"Распознаю речь: {int(done) // media.RATE} с из {int(total) // media.RATE} с")

        jobs.report_progress(0.15, "Загружаю модель распознавания")
        # -I: the program sees neither this folder nor the user's Python settings; -X utf8: its words
        # come back readable whatever the system's code page is (environment settings are ignored under -I).
        result = jobs.run_program([python, "-I", "-X", "utf8", str(WORKER), "--audio", str(sound), "--out", str(work / "text"), *arguments],
                                  timeout=SPEECH_TIMEOUT, on_line=heard)
        if result.code != 0:
            said = [line[7:] for line in result.output.splitlines() if line.startswith("ERROR: ")]
            raise ValueError("Распознавание не удалось: " + (said[-1][:300] if said else media._why(result)))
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


def _per_line(params: Dict[str, Any]) -> str:
    return str(int(params.get("words_per_line") or 7))


# ---- the owner's own model of sherpa-onnx ------------------------------------------------------------------------------

def sherpa_runtime(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Where the model and the Python with the speech library are; says what is missing in plain words."""
    if not settings.get("model"):
        raise ValueError("Распознавание речи не настроено — " + SETUP_HINT)
    model = Path(str(settings["model"]))
    if not model.is_absolute() or not model.is_dir():
        raise ValueError(f"Папка модели распознавания не найдена: {model}")
    if not (model / "tokens.txt").is_file() or not any(p.suffix.lower() == ".onnx" for p in model.iterdir()):
        raise ValueError(f"В папке модели нет файла модели (.onnx) или tokens.txt: {model}")
    python = _python_with(SPEECH_LIBRARY, settings, "В Python самой BuildBible нет библиотеки распознавания речи — "
                                                    "добавьте python=<Python, где она установлена>: " + SETUP_HINT)

    def number(key: str, default: int, low: int, high: int) -> int:
        value = settings.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"Настройка распознавания «{key}» должна быть целым числом от {low} до {high}")
        return value

    return {"python": python, "model": str(model), "features": number("features", 80, 8, 512),
            "threads": number("threads", 4, 1, 64), "title": str(settings.get("title") or "")[:120]}


def _sherpa_problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    try:
        media._decoder()
        sherpa_runtime(settings)
    except ValueError as exc:
        return str(exc)
    return None


def _sherpa_run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
                out: Path) -> Dict[str, Path]:
    runtime = sherpa_runtime(settings)
    return _recognize(inputs, out, runtime["python"], [
        "--model", runtime["model"], "--features", str(runtime["features"]), "--threads", str(runtime["threads"]),
        "--words-per-line", _per_line(params), "--title", runtime["title"]])


# ---- TinyASR -------------------------------------------------------------------------------------------------------------------

def _pins(engine: engines.Engine) -> Dict[str, Any]:
    found = engine.body.get("download")
    if not isinstance(found, dict) or not found.get("files"):
        raise ValueError(f"{engine.title}: в описании движка не названы файлы модели")
    return found


def tiny_folder(settings: Dict[str, Any], state: Optional[Path] = None) -> Path:
    """Where the model lies: the folder the owner named, else the cache of BuildBible's state folder."""
    named = settings.get("folder")
    if named:
        folder = Path(str(named))
        if not folder.is_absolute():
            raise ValueError(f"Папка модели TinyASR — полный путь: {named}")
        return folder
    state = state or _STATE
    if state is None:
        raise ValueError("Папка состояния Студии не задана")
    return Path(state) / "cache" / "speech" / "tinyasr"


def tiny_ready(engine: engines.Engine, folder: Path) -> bool:
    """The folder has what the engine's data names, from the same commit: an older download is not used."""
    try:
        pinned = json.loads((folder / PINNED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    pins = _pins(engine)
    return (isinstance(pinned, dict) and pinned.get("commit") == pins.get("commit")
            and all((folder / f["name"]).is_file() for f in pins["files"]))


def _tiny_python(settings: Dict[str, Any]) -> str:
    return _python_with(WASM_LIBRARY, settings, "в Python самой BuildBible нет пакета wasmtime, которым работает TinyASR: "
                                               "поставьте его (pip install wasmtime) или укажите другой Python командой "
                                               "buildbible runtime set speech-tiny python=<Python с пакетом wasmtime>")


def _tiny_needs(settings: Dict[str, Any]) -> Optional[str]:
    """What this computer lacks to run TinyASR besides its model: the button of the model does not help with that."""
    try:
        media._decoder()
        _tiny_python(settings)
    except ValueError as exc:
        return str(exc)
    return None


def _tiny_problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    needs = _tiny_needs(settings)
    if needs:
        return needs
    try:
        folder = tiny_folder(settings)
    except ValueError as exc:
        return str(exc)
    if not tiny_ready(engine, folder):
        size = sum(f["size"] for f in _pins(engine)["files"]) / 1e6
        return (f"модель не скачана (около {size:.0f} МБ): владелец скачивает её один раз кнопкой «Скачать модель» "
                "в инструменте «Речь в текст»")
    return None


def _tiny_run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
              out: Path) -> Dict[str, Path]:
    language = str(params.get("language") or "ru")
    if language not in (engine.body.get("languages") or []):
        raise ValueError(f"{engine.title} не знает язык {language}")
    return _recognize(inputs, out, _tiny_python(settings), [
        "--engine", "tinyasr", "--model", str(tiny_folder(settings)), "--lang", language,
        "--words-per-line", _per_line(params), "--title", "TinyASR"])


def blob_sha(path: Path) -> str:
    """The git name of a file's content (``blob <size>\\0`` + bytes): GitHub gives it for every file of a commit."""
    digest = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _fetch(engine: engines.Engine, folder: Path, state: Dict[str, Any],
           opener: Callable[..., Any] = urllib.request.urlopen) -> None:
    """Every pinned file: downloaded beside, checked by its git name, unpacked; ``pinned.json`` only when all are."""
    pins = _pins(engine)
    parts: List[Path] = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / PINNED).unlink(missing_ok=True)
        for spec in pins["files"]:
            part = folder / f"{spec['name']}.download"
            parts.append(part)
            request = urllib.request.Request(pins["base"] + spec["path"], headers={"User-Agent": "BuildBible"})
            with opener(request, timeout=60) as response, part.open("wb") as stream:
                for block in iter(lambda: response.read(1 << 20), b""):
                    stream.write(block)
                    state["loaded"] += len(block)
                    if part.stat().st_size > spec["size"]:
                        raise ValueError(f"{spec['path']} больше, чем записано в описании движка")
            if part.stat().st_size != spec["size"] or blob_sha(part) != spec["blob"]:
                raise ValueError(f"{spec['path']} не совпал с файлом того коммита: файл не принят")
            target = folder / spec["name"]
            unpacked = folder / f"{spec['name']}.unpack"
            parts.append(unpacked)
            if spec.get("gzip"):
                with gzip.open(part, "rb") as packed, unpacked.open("wb") as stream:
                    shutil.copyfileobj(packed, stream, 1 << 20)
                part.unlink()
            else:
                part.replace(unpacked)
            unpacked.replace(target)
        (folder / PINNED).write_text(json.dumps({
            "project": pins.get("project"), "commit": pins.get("commit"), "license": pins.get("license"),
            "files": {f["name"]: {"path": f["path"], "blob": f["blob"]} for f in pins["files"]}},
            ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    except Exception as exc:  # the page shows the reason; a broken part is not kept
        state["error"] = f"Модель не скачана: {exc}"
    finally:
        for part in parts:
            part.unlink(missing_ok=True)
        state["running"] = False


def _tiny_engine() -> engines.Engine:
    found = [e for e in engines.engines_of(SLOT) if e.executor == "speech-tinyasr"]
    if not found:
        raise Refused("Движок TinyASR не описан: пак медиа не загружен")
    return found[0]


def model_status(state_dir: Optional[Path]) -> Dict[str, Any]:
    engine = _tiny_engine()
    total = sum(f["size"] for f in _pins(engine)["files"])
    found: Dict[str, Any] = {"engine": engine.id, "ready": False, "folder": "", "totalBytes": total,
                             "license": _pins(engine).get("license"), "project": _pins(engine).get("project")}
    try:
        settings = engines.settings(engine, state_dir)
        folder = tiny_folder(settings, state_dir)
    except ValueError as exc:   # a wrong setting: said, and the other engine still answers
        return {**found, "error": str(exc), "broken": True}
    found.update(ready=tiny_ready(engine, folder), folder=str(folder), needs=_tiny_needs(settings))
    job = _DOWNLOADS.get(str(folder))
    if job and not found["ready"]:
        found.update(downloading=job["running"], loadedBytes=job["loaded"], error=job.get("error"))
    return found


def model_get(payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    """The owner's button «Скачать модель»: starts the download once; the page then follows ``model_status``."""
    engine = _tiny_engine()
    folder = tiny_folder(engines.settings(engine, state_dir), state_dir)
    with _LOCK:
        job = _DOWNLOADS.get(str(folder))
        if not tiny_ready(engine, folder) and (job is None or (not job["running"] and payload.get("retry") is True)):
            job = _DOWNLOADS[str(folder)] = {"running": True, "loaded": 0, "error": None}
            threading.Thread(target=_fetch, args=(engine, folder, job), daemon=True, name="speech-tinyasr-model").start()
    return model_status(state_dir)


# ---- the mended text ----------------------------------------------------------------------------------------------------

def _words(raw: Any) -> List[Dict[str, Any]]:
    """The words the screen sends: each a word and its times; the times go forward."""
    if not isinstance(raw, list) or not raw or len(raw) > MOST_WORDS:
        raise Refused(f"words — список слов, от одного до {MOST_WORDS}")
    words, last = [], 0.0
    for item in raw:
        if not isinstance(item, dict):
            raise Refused("слово — {word, start, end}")
        word, start, end, after = item.get("word"), item.get("start"), item.get("end"), item.get("after")
        if not isinstance(word, str) or not word.strip() or len(word) > 200 or any(c.isspace() for c in word.strip()):
            raise Refused("слово — непустая строка до 200 знаков без пробелов и переносов: каждое слово со своим временем")
        if not all(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) for t in (start, end)):
            raise Refused(f"у слова «{word}» время — числа секунд")
        if start < last - 0.001 or end < start or end > 48 * 3600:
            raise Refused(f"у слова «{word}» время идёт назад: {start}–{end}")
        one = {"word": word.strip(), "start": round(float(start), 3), "end": round(float(end), 3)}
        if after in ("\n", "\n\n"):
            one["after"] = after
        words.append(one)
        last = start
    return words


def _stem(raw: Any) -> str:
    stem = re.sub(r"[^\w.-]+", "-", str(raw or "")).strip("-.")[:56] or "speech"
    return f"{stem}_" if DEVICE_NAME.match(stem) else stem   # nul.txt, con.srt would go to a device of Windows


def _source_of(companion: Path, stem: str) -> Optional[str]:
    """Which recording the texts under this name were made of; None — there are none."""
    if not jobs.asset_exists(companion, f"{stem}-words"):
        return None if not any(jobs.asset_exists(companion, f"{stem}-{k}") for k in ("text", "subtitles")) else "?"
    try:
        kept = json.loads((companion / jobs.asset_state(companion, f"{stem}-words")["file"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "?"
    return str(kept.get("source") or "") if isinstance(kept, dict) and kept.get("edited") is True else "?"


def _free_stem(companion: Path, stem: str, source: str) -> str:
    """The name of this recording's texts: the one it has, else the first that no other recording has taken. The same
    name with another recording (take.wav and take.mp4, two folders) would quietly become a new version of the other's."""
    mine = source.split("@")[0]
    for n in range(1, 100):
        name = stem if n == 1 else f"{stem}-{n}"
        kept = _source_of(companion, name)
        if kept is None or (kept != "?" and (not mine or not kept or kept.split("@")[0] == mine)):
            return name
    raise Refused(f"У файлов «{stem}» уже сто разных записей: назовите текст иначе")


def _store(companion: Path, by: str, asset: str, name: str, body: str) -> Dict[str, Any]:
    with jobs.upload_staging(companion) as folder:
        file = folder / name
        file.write_text(body, encoding="utf-8", newline="\n")
        expected = jobs.asset_state(companion, asset)["sha"] if jobs.asset_exists(companion, asset) else None
        return jobs.add_asset_file(companion, by, asset, name, file, expected=expected)


def save_text(payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    """The text he mended → three files in work: ``<name>-text`` (.txt), ``<name>-subtitles`` (.srt), ``<name>-words``
    (.json, every word with its time). Saved again — a new version of each, the former stays in its history."""
    companion = companion_of(state_dir, str(payload.get("project") or ""))
    if companion is None:
        raise Refused("Проект не найден: откройте инструмент из проекта")
    words = _words(payload.get("words"))
    per_line = payload.get("words_per_line", 7)
    if isinstance(per_line, bool) or not isinstance(per_line, int) or not 1 <= per_line <= 20:
        raise Refused("words_per_line — от 1 до 20")
    by = f"agent:{payload['author']}" if payload.get("author") else "owner"
    source = str(payload.get("source") or "")[:300]
    stem, text = _free_stem(companion, _stem(payload.get("name")), source), sw.text_of(words)
    report = {"duration": words[-1]["end"], "model": str(payload.get("model") or "")[:120], "edited": True,
              "source": source, "title": str(payload.get("title") or "")[:200], "job": str(payload.get("job") or "")[:80],
              "engine": str(payload.get("engine") or "")[:80], "text": text, "words": words}
    saved = [
        _store(companion, by, f"{stem}-text", f"{stem}.txt", text + "\n"),
        _store(companion, by, f"{stem}-subtitles", f"{stem}.srt", sw.subtitles(words, per_line)),
        _store(companion, by, f"{stem}-words", f"{stem}.json", json.dumps(report, ensure_ascii=False, indent=1) + "\n"),
    ]
    return {"saved": [{"asset": s["asset"], "sha": s["sha"], "file": s["file"]} for s in saved], "words": len(words), "name": stem}


# ---- the tool -------------------------------------------------------------------------------------------------------------------

def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    state = state_dir if state_dir is not None else _STATE
    if name == "status":   # what the page shows beside the choice of an engine: why each cannot run here, and the model
        found = engines.engines_of(SLOT)
        return {"engines": {e.id: engines.engine_problem(e, state) for e in found}, "model": model_status(state),
                # the engines the owner sets up with a button here (their data names a download): offered when none is ready
                "button": [e.id for e in found if isinstance(e.body.get("download"), dict)]}
    if name == "model_status":
        return model_status(state)
    if name == "model_get":
        return model_get(payload, state)
    if name == "save_text":
        return save_text(payload, state)
    raise Refused(f"Неизвестное действие: {name}")


SHERPA = engines.Executor(kind="speech-sherpa-ctc", run=_sherpa_run, problem=_sherpa_problem)
TINY = engines.Executor(kind="speech-tinyasr", run=_tiny_run, problem=_tiny_problem)


def configure(state_dir: Optional[Path]) -> List[str]:
    """Called by the trusted host with its owner-state directory, never a request. The owner's registry is read again at
    every run, so a changed setting takes effect without a restart."""
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None
    engines.configure(state_dir)
    engines.register_executor(SHERPA)
    engines.register_executor(TINY)
    pipelines.register_pack(PACK)
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Речь в текст",
        about="Запись или видео → текст по времени: щелчок по слову проигрывает это место, текст правится прямо здесь, "
              "сохраняется текстом и субтитрами. Распознаёт на этом компьютере, без интернета.",
        operations=[SLOT], guide=GUIDES / f"{TOOL}.md", ui_dir=UI_DIR, ui_title="Речь в текст",
        resource_formats=(".wav", ".mp3", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac", ".mp4", ".mov", ".mkv", ".webm"),
        action_fn=action, agent_actions={
            "save_text": jobs.AgentAction(
                "сохранить исправленный текст: слова со временем → текст, субтитры и список слов в работе проекта",
                {"name": "основа имени файлов, например имя записи", "words": "[{word, start, end, after?}] — из отчёта задания speech-to-text, с твоими правками",
                 "words_per_line": "слов в строке субтитров, 1–20, необязательно", "source": "из чего распознано, необязательно",
                 "model": "чем распознано, необязательно"}, author="author"),
            "model_status": jobs.AgentAction("скачана ли модель TinyASR и где она лежит")}))
    return [SLOT]
