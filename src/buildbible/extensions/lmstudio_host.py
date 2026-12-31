"""LM Studio on this computer as a language-model host for any workshop.

Talks to LM Studio only through its ``lms`` command line (stdlib only):
``lms ls --json`` lists the downloaded models and ``lms chat MODEL -p PROMPT --ttl N`` answers one prompt.
The command wakes the LM Studio service by itself and needs no API token, unlike its HTTP server when
«Require Authentication» is on. The model stays in memory for ``KEEP_LOADED`` seconds after the last answer
and then unloads, so a workshop that is not used holds no video memory.

``lms`` is called with plain ``subprocess`` and not through ``onboarding/proctree``: the first call may start
the LM Studio service as its child, and proctree's job object would kill that service when the call ends.

Settings live in the runtime ``lmstudio`` of the owner's registry: ``lms`` (path to the command; found in
LM Studio's default place when empty) and ``translate_model`` (a model key, when the automatic choice is wrong).
Ported from the game project's own studio on 2026-12-19 (V-116).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..onboarding import services

RUNTIME = "lmstudio"
# Substrings of model keys, best first: the first downloaded model that matches is the translator.
TRANSLATION_MODELS = ("translategemma", "hy-mt")
LIST_TTL = 300.0     # seconds a model list stays fresh; `lms ls` takes a second or two
LIST_TIMEOUT = 60.0
CHAT_TIMEOUT = 180.0  # the first answer loads the model into memory
KEEP_LOADED = 900     # seconds LM Studio keeps the model after the last answer
MAX_PROMPT = 8000     # one command-line argument; Windows allows 32k characters in total
_LINES = ("=====", "~~~~~", "+++++", "#####")
_ANSI = re.compile("\x1b\\[[0-9;?]*[A-Za-z]")

_lock = threading.Lock()
_models_cache: Dict[str, tuple] = {}


class LMStudioError(Exception):
    """Short reason in Russian, safe to show to the owner."""


def _runtime(state_dir: Optional[Path]) -> Dict[str, Any]:
    if state_dir is None:
        return {}
    try:
        return services.runtimes(Path(state_dir)).get(RUNTIME) or {}
    except ValueError:
        return {}


def lms_path(state_dir: Optional[Path]) -> Optional[Path]:
    """The ``lms`` command: from the runtime, else LM Studio's default place in the user's home."""
    configured = str(_runtime(state_dir).get("lms") or "").strip()
    if configured:
        path = Path(configured)
        return path if path.is_file() else None
    default = Path.home() / ".lmstudio" / "bin" / ("lms.exe" if os.name == "nt" else "lms")
    return default if default.is_file() else None


def _run(lms: Path, args: List[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [str(lms), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise LMStudioError(f"LM Studio не ответил за {int(timeout)} с") from None
    except OSError as error:
        raise LMStudioError(f"не удалось запустить lms: {error}") from None


def models(state_dir: Optional[Path], force: bool = False) -> List[str]:
    """Keys of the downloaded language models (loaded or not); embedding models are skipped."""
    lms = lms_path(state_dir)
    if lms is None:
        raise LMStudioError("LM Studio не найден на этом компьютере")
    key = str(lms)
    with _lock:
        cached = _models_cache.get(key)
        if cached and not force and time.monotonic() - cached[0] < LIST_TTL:
            return list(cached[1])
    done = _run(lms, ["ls", "--json"], LIST_TIMEOUT)
    try:
        rows = json.loads(done.stdout)
        keys = [row["modelKey"] for row in rows if row.get("type") in ("llm", "vlm") and row.get("modelKey")]
    except (ValueError, TypeError, KeyError, AttributeError):
        raise LMStudioError("lms ls не вернул список моделей") from None
    with _lock:
        _models_cache[key] = (time.monotonic(), keys)
    return list(keys)


def translation_model(state_dir: Optional[Path]) -> Optional[str]:
    """The model to translate with: the one named in the runtime, else the first known translation model."""
    keys = models(state_dir)
    named = str(_runtime(state_dir).get("translate_model") or "").strip()
    if named:
        return named if named in keys else None
    for wanted in TRANSLATION_MODELS:
        for key in keys:
            if wanted in key.lower():
                return key
    return None


def chat(state_dir: Optional[Path], model: str, prompt: str) -> str:
    """One prompt, one answer: the whole answer text with its blank lines, without the loading lines."""
    lms = lms_path(state_dir)
    if lms is None:
        raise LMStudioError("LM Studio не найден на этом компьютере")
    if not prompt or len(prompt) > MAX_PROMPT or "\x00" in prompt:
        raise LMStudioError(f"запрос к модели должен быть от 1 до {MAX_PROMPT} символов")
    # Without a system prompt of ours the command adds its own («You are an AI assistant running in the user's
    # terminal…»), and a translation model puts that into the answer.
    done = _run(lms, ["chat", model, "-p", prompt, "-s", " ", "--ttl", str(KEEP_LOADED), "--dont-fetch-catalog"], CHAT_TIMEOUT)
    text = _ANSI.sub("", done.stdout or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n") if not line.strip().startswith("Loading ")]
    answer = "\n".join(lines).strip()
    if done.returncode != 0 or not answer:
        raise LMStudioError("LM Studio не ответил (lms chat)")
    return answer


def _translate(state_dir: Optional[Path], text: str, task: str) -> str:
    """``task`` and the text with a line between them. A translation model likes to translate the task as well and to
    put it before the answer; it repeats the line too, so everything up to the line is dropped. The task is written
    in the language of the answer: in the other one the small models answer in the language they were asked in."""
    model = translation_model(state_dir)
    if model is None:
        raise LMStudioError("в LM Studio нет модели перевода (" + " или ".join(TRANSLATION_MODELS) + ")")
    # A heading underlined in the text must not be taken for the line: the words above it would be lost.
    line = next((c for c in _LINES if not re.search(rf"^\s*{re.escape(c[0])}{{3,}}\s*$", text, re.M)), _LINES[0])
    answer = chat(state_dir, model, f"{task}\n\n{line}\n\n{text}")
    return re.split(rf"^\s*{re.escape(line[0])}{{{len(line)},}}\s*$", answer, maxsplit=1, flags=re.M)[-1].strip()


def translate_ru_en(state_dir: Optional[Path], text: str, about: str = "") -> str:
    """Russian → English with the translation model. ``about`` says what the text describes, in English."""
    task = " ".join(filter(None, ("Translate the Russian text after the line into English.", about.strip(),
                                  "Keep line breaks. Output only the English translation, without comments or quotes.")))
    return _translate(state_dir, text, task).strip('"«»').strip()


def translate_en_ru(state_dir: Optional[Path], text: str) -> str:
    """English → Russian with the same model."""
    return _translate(state_dir, text, "Переведи с английского на русский текст после черты. "
                                       "Имена файлов и код оставь как есть.")


def probe(state_dir: Optional[Path]) -> Dict[str, Any]:
    """Cheap state for a status screen: the command and the translation model. Never loads a model."""
    lms = lms_path(state_dir)
    base: Dict[str, Any] = {
        "runtime_key": RUNTIME,
        "runtime_fields": [
            {"key": "lms", "label": "Команда lms LM Studio (пусто — найти самой)", "placeholder": "lms.exe"},
            {"key": "translate_model", "label": "Модель перевода (пусто — выбрать самой)", "placeholder": "translategemma-4b-it"},
        ],
        "lms": str(lms) if lms else None,
        "model": None,
    }
    if lms is None:
        return dict(base, state="not_configured", ready=False, detail="LM Studio не найден на этом компьютере")
    try:
        model = translation_model(state_dir)
    except LMStudioError as error:
        return dict(base, state="unavailable", ready=False, detail=str(error))
    if model is None:
        return dict(base, state="unavailable", ready=False,
                    detail="в LM Studio нет модели перевода (" + " или ".join(TRANSLATION_MODELS) + ")")
    return dict(base, state="ready", ready=True, model=model, detail=f"LM Studio: {model}")
