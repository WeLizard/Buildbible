"""Executor ``tripo-api``: a 3D model (GLB) from a picture by the Tripo API (V-116, from the game Bible).

Keys come from the environment (``TRIPO_API_KEY``, ``TRIPO_API_KEY_2``…) and from a file the owner names in the
engine's settings (lines ``NAME=value``); a key is called only by its number and lives in the Authorization header
alone: never in a file of the job, a log or an error. A key Tripo refuses before the task exists (not accepted, no
credits, the account's queue is full) is put aside and the next one is tried: nothing was paid. A failure after the
task was created is never retried on another key: the task may exist and be paid. Its number is written to the
job's folder at once, so a broken download does not cost a second run. The engine is paid: the engines module
lets only the owner start it, and the Studio shows the price before the run.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ...onboarding import engines, jobs

KIND = "tripo-api"
KEY = re.compile(r"^tsk_[A-Za-z0-9_-]{8,}$")
NAME = re.compile(r"^TRIPO_API_KEY(?:_(\d{1,2}))?$")
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
FINAL_BAD = {"failed", "cancelled", "banned", "expired", "unknown"}
MAX_MODEL = 300 * 1024 * 1024
# Refusals after which the task was not created and nothing was paid (Tripo's error codes, as in the Bible).
REFUSED = {1002: "ключ не принят", 1005: "ключ не принят", 2010: "нет кредитов", 2000: "очередь аккаунта полна",
           1007: "слишком частые запросы"}


class Refused(ValueError):
    """Tripo refused a key before the task existed: the next key may be tried."""


class Transient(ValueError):
    """No connection, 5xx or a rate limit while polling a task that already exists: the step may be repeated."""


HTTP = Callable[[str, str, Dict[str, str], Optional[bytes], float], Tuple[int, bytes]]


def _urllib(method: str, url: str, headers: Dict[str, str], data: Optional[bytes], timeout: float) -> Tuple[int, bytes]:
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


_http: HTTP = _urllib  # replaced in tests
_sleep = time.sleep


def keys(runtime: Dict[str, Any]) -> List[str]:
    """The keys in their order: the environment first (by number), then the owner's file; repeats are dropped."""
    found: List[Tuple[int, str]] = []
    for name, value in os.environ.items():
        match = NAME.match(name)
        if match and KEY.match(value.strip()):
            found.append((int(match.group(1) or 1), value.strip()))
    ordered = [v for _, v in sorted(found)]
    path = str(runtime.get("keys_file") or "").strip()
    if path and Path(path).is_file():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            name, _, value = line.strip().partition("=")
            if NAME.match(name.strip()) and KEY.match(value.strip().strip('"')):
                ordered.append(value.strip().strip('"'))
    return list(dict.fromkeys(ordered))


class Session:
    """Calls with one key; ``scrub`` hides every key in a text that may reach the owner."""

    def __init__(self, base: str, all_keys: List[str], number: int):
        self.base, self.all_keys, self.number = base.rstrip("/"), all_keys, number
        self.key = all_keys[number - 1]

    def scrub(self, text: Any) -> str:
        text = str(text)
        for key in self.all_keys:
            text = text.replace(key, "***")
        return text

    def call(self, method: str, path: str, *, body: Optional[Dict[str, Any]] = None, raw: Optional[bytes] = None,
             content_type: str = "", timeout: float = 60.0, create: bool = False) -> Dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.key}"}
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif raw is not None:
            data, headers["Content-Type"] = raw, content_type
        try:
            status, payload = _http(method, self.base + path, headers, data, timeout)
        except (OSError, urllib.error.URLError) as exc:
            raise Transient("Нет связи с Tripo: " + self.scrub(exc)[:160]) from None
        try:
            parsed = json.loads(payload.decode("utf-8") or "{}")
        except (ValueError, UnicodeError):
            parsed = {}
        parsed = parsed if isinstance(parsed, dict) else {}
        code = parsed.get("code")
        why = REFUSED.get(code) if isinstance(code, int) else None
        if why is None and status in (401, 402, 403, 429):
            why = {401: "ключ не принят", 402: "нет кредитов", 403: "ключ не принят", 429: "слишком частые запросы"}[status]
        if why:
            if create:
                raise Refused(f"ключ {self.number}: {why}")
            if status == 429:
                raise Transient("Tripo ограничил частоту запросов")
            raise ValueError(f"Tripo: ключ {self.number} — {why}")
        if status >= 500:
            raise Transient(f"Tripo ответил {status}")
        if status >= 400:
            raise ValueError(f"Tripo ответил {status}: " + self.scrub(parsed.get("message") or "без пояснения")[:200])
        return parsed


def _retry(action: Callable[[], Any], attempts: int, pause: float) -> Any:
    for attempt in range(attempts):
        try:
            return action()
        except Transient:
            if attempt == attempts - 1:
                raise
            jobs.check_cancelled()
            _sleep(pause * (attempt + 1))


def _upload(session: Session, image: Path) -> str:
    boundary = "----bb" + secrets.token_hex(8)
    kind = MIME.get(image.suffix.lower(), "application/octet-stream")
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="reference{image.suffix.lower()}"\r\n'
            f"Content-Type: {kind}\r\n\r\n").encode()
    reply = session.call("POST", "/files", raw=head + image.read_bytes() + f"\r\n--{boundary}--\r\n".encode(),
                         content_type="multipart/form-data; boundary=" + boundary, timeout=120.0, create=True)
    data = reply.get("data") or reply
    token = data.get("file_token") or data.get("image_token") or data.get("file_id")
    if not token:
        raise ValueError("Tripo не принял опорную картинку (нет file_token)")
    return str(token)


def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    common = engines.check_settings(engine, settings)
    if common:
        return common
    if not keys(engines.merged_settings(engine, settings)):
        return ("нет ключа: задайте переменную среды TRIPO_API_KEY (ключ вида tsk_… с platform.tripo3d.ai) или "
                "укажите в настройках движка файл с ключами (keys_file), и перезапустите Студию")
    return None


def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
        out: Path) -> Dict[str, Path]:
    runtime = engines.merged_settings(engine, settings)
    found = keys(runtime)
    if not found:
        raise ValueError(problem(engine, settings) or "нет ключа Tripo")
    image = inputs["image"]
    body = engine.body
    request: Dict[str, Any] = {"model": str(runtime.get("model") or "tripo-v3.1"),
                               "face_limit": int(params.get("faces") or body.get("faces", 5000)),
                               "texture": bool(params.get("texture", True)), "smart_low_poly": True}
    base = str(runtime.get("api") or "https://openapi.tripo3d.ai/v3")
    session, task_id, refusals = None, "", []
    for number in range(1, len(found) + 1):
        attempt = Session(base, found, number)
        try:
            jobs.report_progress(0.05, "Загружаю картинку в Tripo" + (f" (ключ {number})" if len(found) > 1 else ""))
            suffix = image.suffix.lower().lstrip(".").replace("jpeg", "jpg")
            token = _upload(attempt, image)
            jobs.check_cancelled()  # the last moment a cancel costs nothing
            created = attempt.call("POST", "/generation/image-to-model",
                                   body={"file": {"type": suffix, "file_token": token}, **request}, create=True)
        except Refused as exc:
            refusals.append(str(exc))
            continue
        task_id = str((created.get("data") or created).get("task_id") or "")
        if not task_id:
            raise ValueError("Tripo не вернул номер задания")
        session = attempt
        break
    if session is None:
        raise ValueError("Tripo отказал всем ключам, ничего не списано: " + "; ".join(refusals))
    # paid from here: the task's number lies next to the result at once
    (out / "tripo_task.json").write_text(json.dumps({"task_id": task_id, "key": session.number, "request": request}),
                                         encoding="utf-8")
    jobs.report_ticket({"service": "Tripo", "task_id": task_id, "key": session.number})  # survives a restart
    paid_note = (f"Задание Tripo {task_id} (ключ {session.number}) уже оплачено: модель можно забрать в кабинете Tripo "
                 "того же аккаунта — повторный запуск спишет кредиты ещё раз.")
    try:
        output = _wait(session, task_id, float(body.get("timeout", 900)))
        url = output.get("pbr_model") or output.get("model_url") or output.get("model")
        if isinstance(url, dict):
            url = url.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError("Tripo закончил задание без ссылки на модель")
        jobs.report_progress(0.92, "Скачиваю модель")
        target = out / "model.glb"
        _retry(lambda: _download(session, url, target), 3, 6.0)
    except jobs.JobCancelled:
        raise
    except ValueError as exc:
        raise ValueError(f"{exc}. {paid_note}") from None
    jobs.report_progress(1.0, f"Готово: модель {target.stat().st_size // 1024} КБ, {engines.paid(engine) or ''}".rstrip(", "))
    return {"model": target}


def _wait(session: Session, task_id: str, timeout: float) -> Dict[str, Any]:
    deadline, last = time.monotonic() + timeout, None
    while True:
        jobs.check_cancelled()
        reply = _retry(lambda: session.call("GET", f"/tasks/{task_id}", timeout=30.0), 5, 6.0)
        data = reply.get("data") or reply
        state = str(data.get("status") or "").lower()
        if state == "success":
            return data.get("output") or {}
        if state in FINAL_BAD:
            raise ValueError(f"Tripo не сделал модель: статус «{state}»")
        progress = data.get("progress")
        if progress != last:
            last = progress
            share = float(progress) / 100 if isinstance(progress, (int, float)) else 0.5
            jobs.report_progress(0.1 + 0.8 * min(1.0, max(0.0, share)), "Tripo делает модель"
                                 + (f": {progress}%" if isinstance(progress, (int, float)) else ""))
        if time.monotonic() > deadline:
            raise ValueError(f"Tripo не успел за {int(timeout // 60)} мин; задание может дойти позже")
        _sleep(6.0)


def _download(session: Session, url: str, target: Path) -> None:
    try:
        status, payload = _http("GET", url, {}, None, 300.0)  # a signed link: the key is not sent
    except (OSError, urllib.error.URLError) as exc:
        raise Transient("Модель не скачалась: " + session.scrub(exc)[:160]) from None
    if status >= 500:
        raise Transient(f"Модель не скачалась (ответ {status})")
    if status != 200 or not payload:
        raise ValueError(f"Модель не скачалась (ответ {status})")
    if len(payload) > MAX_MODEL:
        raise ValueError("Модель больше 300 МБ")
    if payload[:4] != b"glTF":
        raise ValueError("Скачанный файл не похож на GLB")
    target.write_bytes(payload)


EXECUTOR = engines.Executor(KIND, run, problem, elsewhere=lambda engine, settings: True)
