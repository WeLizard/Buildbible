"""Offline RU->EN prompt translation: LM Studio's translation model first, Argos Translate as the fallback.

LM Studio (``extensions/lmstudio_host.py``) gives a newer, better translation when it is installed with a
translation model; Argos runs in its own isolated Python (runtime ``translator``) and stays the fallback.
Either one is enough for the workshop to translate; status shows which one answers."""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ...onboarding import services
from .. import lmstudio_host

_CYRILLIC_RE = re.compile(r"[а-яА-ЯёЁ]")
_PROBE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_PROBE_TTL_S = 30.0
# What the prompts describe, so the model writes a subject the motion generators understand.
_ABOUT = ('The text describes what a character does in an animation; '
          'if the subject is not stated, write "A person" (or the animal named).')
_LM_RETRY_S = 30.0       # after LM Studio fails, Argos answers alone for this long
_lm_skip_until = 0.0
_cache: "Dict[str, str]" = {}  # (about + newline + text) -> English
_CACHE_SIZE = 128


def has_cyrillic(text: str) -> bool:
    """Return True if ``text`` contains Cyrillic characters."""
    return bool(isinstance(text, str) and _CYRILLIC_RE.search(text))


def _translator_python(state_dir: Optional[Path]) -> Optional[str]:
    env_py = os.environ.get("BB_TRANSLATOR_PYTHON", "").strip()
    if env_py:
        return env_py
    if state_dir is not None:
        try:
            rt = services.runtimes(Path(state_dir)).get("translator") or {}
        except ValueError:
            rt = {}
        val = rt.get("python")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _translator_packages_dir(py_path: Path, state_dir: Optional[Path]) -> Optional[Path]:
    env_dir = os.environ.get("BB_TRANSLATOR_PACKAGES_DIR", "").strip()
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir)
    if state_dir is not None:
        try:
            rt = services.runtimes(Path(state_dir)).get("translator") or {}
        except ValueError:
            rt = {}
        cfg_dir = rt.get("packages_dir")
        if isinstance(cfg_dir, str) and cfg_dir.strip() and Path(cfg_dir.strip()).is_dir():
            return Path(cfg_dir.strip())
    for base in (py_path.parent.parent.parent, py_path.parent.parent, py_path.parent):
        cand = base / "argos-translate" / "packages"
        if cand.is_dir():
            return cand
    return None


def _translator_env(py_path: Path, state_dir: Optional[Path]) -> Dict[str, str]:
    env = dict(os.environ)
    pkg_dir = _translator_packages_dir(py_path, state_dir)
    if pkg_dir is not None and not env.get("ARGOS_PACKAGES_DIR"):
        env["ARGOS_PACKAGES_DIR"] = str(pkg_dir)
    return env


_FIELDS = [{"key": "python", "label": "Python с argostranslate", "placeholder": "python.exe"}]
_HINT = "buildbible runtime set translator python=<путь к Python с argostranslate>"
_FOUND = "import importlib.util as u, sys; sys.exit(0 if u.find_spec('argostranslate') and u.find_spec('argostranslate.translate') else 3)"
_loading: "set[str]" = set()  # full checks that are running now


def _told(status: str, python: Optional[Path], detail: str) -> Dict[str, Any]:
    return {"status": status, "state": status, "ready": status == "ready", "python": str(python) if python else None,
            "runtime_key": "translator", "runtime_fields": [dict(f) for f in _FIELDS], "detail": detail, "hint": _HINT}


def _ask(py_path: Path, state_dir: Optional[Path], code: str) -> Optional[str]:
    """Run one line in the translator's Python; the reason it failed, or None."""
    kwargs: Dict[str, Any] = {"capture_output": True, "text": True, "timeout": 25.0, "encoding": "utf-8", "errors": "replace",
                              "env": _translator_env(py_path, state_dir)}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run([str(py_path), "-I", "-X", "utf8", "-c", code], **kwargs)
    except Exception as exc:
        return f"Ошибка проверки переводчика: {exc}"
    if proc.returncode == 0:
        return None
    return f"Нет модуля argostranslate.translate: {(proc.stderr or proc.stdout or f'exit {proc.returncode}').strip()[:200]}"


def _load_argos(py_path: Path, state_dir: Optional[Path]) -> Dict[str, Any]:
    """The whole check: the package is really loaded, with everything it needs. It takes seconds."""
    problem = _ask(py_path, state_dir, "import argostranslate.translate")
    info = _told("unavailable", py_path, problem) if problem else _told("ready", py_path, "Argos Translate (RU→EN) готов")
    _PROBE_CACHE[str(py_path)] = (time.monotonic(), info)
    return dict(info)


def _probe_argos(state_dir: Optional[Path] = None, *, force: bool = False) -> Dict[str, Any]:
    """Can the configured ``translator`` Python translate? The page waits for the answer, so the first one is quick:
    the package is there. Whether it loads is found out behind the page and is told from then on."""
    py_raw = _translator_python(state_dir)
    if not py_raw:
        return _told("not_configured", None, "Не настроен путь к Python переводчика")
    py_path = Path(py_raw)
    if not py_path.is_file():
        return _told("unavailable", py_path, f"Python переводчика не найден: {py_path}")
    if force:
        return _load_argos(py_path, state_dir)

    key = str(py_path)
    known = _PROBE_CACHE.get(key)
    if known and (known[1]["ready"] or time.monotonic() - known[0] < _PROBE_TTL_S):
        return dict(known[1])
    problem = _ask(py_path, state_dir, _FOUND)
    if problem:
        info = _told("unavailable", py_path, problem)
        _PROBE_CACHE[key] = (time.monotonic(), info)
        return dict(info)
    if key not in _loading:
        _loading.add(key)

        def check() -> None:
            try:
                _load_argos(py_path, state_dir)
            finally:
                _loading.discard(key)

        threading.Thread(target=check, name="argos-check", daemon=True).start()
    return _told("ready", py_path, "Argos Translate (RU→EN) установлен, проверяю запуск")


def probe_translator(state_dir: Optional[Path] = None, *, force: bool = False) -> Dict[str, Any]:
    """State of the RU→EN translator: ready when LM Studio or Argos can answer; ``engine`` names the first one."""
    argos = _probe_argos(state_dir, force=force)
    lm = lmstudio_host.probe(state_dir)
    info = dict(argos)
    info["lmstudio"] = lm
    info["argos_detail"] = argos.get("detail")
    if lm.get("ready"):
        backup = "Argos готов" if argos.get("ready") else "Argos не настроен"
        info.update(status="ready", state="ready", ready=True, engine="lmstudio",
                    detail=f"{lm['detail']} (запасной: {backup})")
    elif argos.get("ready"):
        info.update(engine="argos", detail=f"{argos['detail']}; LM Studio: {lm.get('detail')}")
    else:
        info.update(engine=None, detail=f"{argos.get('detail')}; LM Studio: {lm.get('detail')}")
    return info


def translate_ru_en(text: str, state_dir: Optional[Path] = None, timeout: float = 25.0, about: str = _ABOUT) -> str:
    """Translate Russian text (1..1000 chars) to English: LM Studio first, then the isolated Argos Python.
    ``about`` tells LM Studio what the text describes (an animation by default, a sound for «Звуки и музыка»)."""
    global _lm_skip_until
    if not isinstance(text, str):
        raise ValueError("Текст для перевода должен быть строкой")
    cleaned = text.strip()
    if not (1 <= len(cleaned) <= 1000):
        raise ValueError("Текст для перевода должен содержать от 1 до 1000 символов")
    if not has_cyrillic(cleaned):
        return cleaned
    key = about + "\n" + cleaned
    if key in _cache:
        return _cache[key]

    lm_reason = ""
    if time.monotonic() >= _lm_skip_until:
        try:
            english = lmstudio_host.translate_ru_en(state_dir, cleaned, about)
        except lmstudio_host.LMStudioError as error:
            lm_reason = str(error)
            _lm_skip_until = time.monotonic() + _LM_RETRY_S
        else:
            if english and not has_cyrillic(english):
                return _remember(key, english)
            lm_reason = "LM Studio вернул не английский текст"

    try:
        return _remember(key, _argos(state_dir, cleaned, "ru", "en", timeout))
    except ValueError as error:
        raise ValueError(f"{error} LM Studio: {lm_reason}." if lm_reason else str(error)) from None


def _argos(state_dir: Optional[Path], text: str, source: str, target: str, timeout: float) -> str:
    """One text through the isolated Argos Python; ``ValueError`` when it cannot answer."""
    info = _probe_argos(state_dir)
    if not info.get("ready") or not info.get("python"):
        raise ValueError(f"Переводчик {source.upper()}→{target.upper()} не готов: {info.get('detail')}. {info.get('hint', '')}".strip())
    kwargs: Dict[str, Any] = {"input": text, "capture_output": True, "text": True, "timeout": float(timeout),
                              "encoding": "utf-8", "errors": "replace", "env": _translator_env(Path(info["python"]), state_dir)}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    code = ("import sys, argostranslate.translate as t; "
            f"sys.stdout.write(t.translate(sys.stdin.read(), {source!r}, {target!r}))")
    try:
        proc = subprocess.run([info["python"], "-I", "-X", "utf8", "-c", code], **kwargs)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"Переводчик не ответил: {type(error).__name__}") from None
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"код {proc.returncode}").strip()[:300]
        raise ValueError(f"Переводчик завершился с ошибкой: {err}")
    translated = (proc.stdout or "").strip()
    if not translated:
        raise ValueError("Переводчик вернул пустой результат")
    return translated


_PIECE = 2400  # characters of a long text the model is given at once


def _short_bits(part: str) -> "list[str]":
    """A paragraph longer than one answer: by sentences, and a sentence that is still too long by words."""
    bits: "list[str]" = []
    for bit in [part] if len(part) <= _PIECE else re.split(r"(?<=[.!?]) ", part):
        while len(bit) > _PIECE:
            at = bit.rfind(" ", _PIECE // 2, _PIECE)
            at = _PIECE if at < 0 else at
            bits.append(bit[:at])
            bit = bit[at:].lstrip(" ")
        bits.append(bit)
    return bits


def _pieces(text: str) -> "list[str]":
    """A long text by its paragraphs (a very long paragraph by its sentences), each short enough for one answer."""
    out: "list[str]" = []
    for part in re.split(r"(?<=\n)", text):
        for bit in _short_bits(part):
            if out and len(out[-1]) + len(bit) < _PIECE:
                out[-1] += bit if out[-1].endswith("\n") else " " + bit
            else:
                out.append(bit)
    return [p for p in out if p.strip()]


def translate_en_ru(text: str, state_dir: Optional[Path] = None, timeout: float = 60.0) -> str:
    """An English report for a Russian reader: LM Studio first, then Argos (when it has this pair of languages)."""
    out = []
    for piece in _pieces(text.strip()):
        try:
            russian = lmstudio_host.translate_en_ru(state_dir, piece.strip())
            if not has_cyrillic(russian):
                raise lmstudio_host.LMStudioError("модель ответила не по-русски")
        except lmstudio_host.LMStudioError as error:
            try:
                russian = _argos(state_dir, piece.strip(), "en", "ru", timeout)
            except ValueError:
                raise ValueError(f"Перевести не вышло: {error}") from None
            if not has_cyrillic(russian):
                raise ValueError(f"Перевести не вышло: {error}") from None
        out.append(russian)
    return "\n".join(out)


def _remember(source: str, english: str) -> str:
    if len(_cache) >= _CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[source] = english
    return english
