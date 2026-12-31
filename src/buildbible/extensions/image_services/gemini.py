"""Executor ``gemini-image``: a picture by description from Google's Gemini API (V-116, from the game Bible).

The engine file names the model, its price and the environment variable that holds the key; the key itself is
never written to a file, a job, a log or an error. A reference picture goes inside the request (``inline_data``);
the frame's shape becomes the nearest aspect ratio the API knows. The engine is paid: the engines module lets only
the owner start it, and the Studio shows the price before the run.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ...onboarding import engines, jobs

KIND = "gemini-image"
API = "https://generativelanguage.googleapis.com/v1beta/models/"
RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]
EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
MAX_REFERENCE = 20 * 1024 * 1024  # an inline picture of the request; a bigger one is refused before paying


def _key(runtime: Dict[str, Any]) -> str:
    return (os.environ.get(str(runtime.get("key_env") or "GEMINI_API_KEY")) or "").strip()


def nearest_ratio(width: int, height: int) -> str:
    target = width / max(height, 1)
    return min(RATIOS, key=lambda r: abs(int(r.split(":")[0]) / int(r.split(":")[1]) - target))


def _size(params: Dict[str, Any], runtime: Dict[str, Any]) -> Tuple[int, int]:
    from ..comfy_workflow.executor import parse_size

    return parse_size(params.get("size") or runtime.get("size"), "1024x1024", 1)


def _scrub(text: str, key: str) -> str:
    return text.replace(key, "***") if key else text


def _post(url: str, key: str, body: Dict[str, Any], timeout: float) -> Tuple[int, Dict[str, Any]]:
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")
        except ValueError:
            return exc.code, {}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise ValueError("Нет связи с Google (Gemini API): " + _scrub(str(exc), key)[:200]) from None


def request_body(prompt: str, reference: Optional[Path], ratio: str) -> Dict[str, Any]:
    parts = []
    if reference is not None:
        if reference.stat().st_size > MAX_REFERENCE:
            raise ValueError("Опорная картинка больше 20 МБ: уменьшите её")
        kind = mimetypes.guess_type(reference.name)[0] or "image/png"
        parts.append({"inline_data": {"mime_type": kind, "data": base64.b64encode(reference.read_bytes()).decode("ascii")}})
    parts.append({"text": prompt})
    return {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": ratio}}}


def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    common = engines.check_settings(engine, settings)
    if common:
        return common
    runtime = engines.merged_settings(engine, settings)
    if not _key(runtime):
        return (f"нет ключа: задайте переменную среды {runtime.get('key_env') or 'GEMINI_API_KEY'} "
                "(ключ — на aistudio.google.com/apikey) и перезапустите Студию")
    return None


def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
        out: Path) -> Dict[str, Path]:
    runtime = engines.merged_settings(engine, settings)
    key = _key(runtime)
    if not key:
        raise ValueError(problem(engine, settings) or "нет ключа Gemini")
    model = str(runtime.get("model") or "").strip().removeprefix("models/")
    if not model:
        raise ValueError("В описании движка не задана модель")
    view, unwanted = engines.view_words(engine, params)
    prompt = ", ".join(p for p in (view, str(params.get("prompt") or "").strip()) if p)
    if unwanted:
        prompt += f". Avoid: {unwanted}."
    width, height = _size(params, runtime)
    reference = inputs.get("image")
    jobs.report_progress(0.1, f"Отправляю в Gemini ({model}), {engines.paid(engine) or ''}".rstrip(", "))
    code, payload = _post(API + model + ":generateContent", key, request_body(prompt, reference, nearest_ratio(width, height)),
                          float(engine.body.get("timeout", 180)))
    if code != 200:
        error = payload.get("error") if isinstance(payload, dict) else None
        message = _scrub(str((error or {}).get("message") or ""), key)[:300] if isinstance(error, dict) else ""
        if code in (400, 401, 403) and "API_KEY_INVALID" in json.dumps(payload):
            raise ValueError("Ключ Gemini не принят Google — замените его")
        raise ValueError(f"Gemini API ответил {code}: {message or 'без пояснения'}")
    blocked = (payload.get("promptFeedback") or {}).get("blockReason")
    if blocked:
        raise ValueError(f"Gemini отклонил запрос: {blocked}")
    reason, note = "", ""
    for candidate in payload.get("candidates") or []:
        reason = reason or str(candidate.get("finishReason") or "")
        for part in (candidate.get("content") or {}).get("parts") or []:
            inline = part.get("inline_data") or part.get("inlineData")
            if inline and inline.get("data"):
                kind = inline.get("mime_type") or inline.get("mimeType") or "image/png"
                target = out / f"picture{EXT.get(kind, '.png')}"
                target.write_bytes(base64.b64decode(inline["data"]))
                (out / "request.json").write_text(json.dumps(
                    {"engine": engine.id, "model": model, "prompt": prompt, "ratio": nearest_ratio(width, height),
                     "reference": reference.name if reference is not None else None, "paid": engines.paid(engine)},
                    ensure_ascii=False, indent=1), encoding="utf-8")
                jobs.report_progress(1.0, f"Готово: Gemini, {nearest_ratio(width, height)}")
                return {"picture": target}
            if part.get("text"):
                note = str(part["text"])[:300]
    why = reason if reason and reason != "STOP" else ""
    raise ValueError("Gemini не вернул картинку" + (f" (причина: {why})" if why else "")
                     + (": " + _scrub(note, key) if note else ""))


EXECUTOR = engines.Executor(KIND, run, problem, elsewhere=lambda engine, settings: True)
PACK = Path(__file__).resolve().parent / "pack"
