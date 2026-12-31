"""DRAMA-3 speech through the owner's existing ComfyUI installation.

Use the same nodes as the installed voice-clone workflow, with Load Voice instead
of encoding a sample for every dub. PreviewAudio leaves ComfyUI's copies in its
temporary directory. BuildBible keeps the result only as a reviewable job output.
"""
from __future__ import annotations

import json
import time
import uuid
import wave
from array import array
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from sys import byteorder
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...onboarding import heavy, jobs
from .media import _decoder

OPERATION = "sound-fx-drama"
BASE = "http://127.0.0.1:8188"
MODEL = "drama3_w6a8experts_bf16.safetensors"
CODEC = "drama3_codec.safetensors"
ATTRIBUTION = "Built with Fish Audio"
NEEDS = heavy.Needs(ram_gb=33, vram_gb=8, model="drama-3")
STATUS_INTERVAL = 15
TIMEOUT = 1800.0
POLL = 0.6
JSON_LIMIT = 4 * 1024 * 1024
AUDIO_LIMIT = 32 * 1024 * 1024


class DramaParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=4000, title="Текст реплики")
    direction: str = Field(default="", max_length=500, title="Как произнести")
    voice: str = Field(default="", max_length=400, title="Сохранённый голос DRAMA-3")
    voice_description: str = Field(default="", max_length=500, title="Описание нового голоса")
    takes: int = Field(default=1, ge=1, le=3, title="Число дублей")
    seed: int = Field(default=0, ge=0, le=2**53 - 3, title="Зерно генерации")
    consent: bool = Field(default=False, title="Подтверждаю право использовать этот голос")

    @model_validator(mode="after")
    def check_line(self) -> DramaParams:
        if not self.text.strip():
            raise ValueError("Введите текст реплики")
        if any("<|" in value for value in (self.text, self.direction, self.voice_description)):
            raise ValueError("Эта операция читает реплику одним голосом. Служебные теги модели недоступны")
        if bool(self.voice) == bool(self.voice_description.strip()):
            raise ValueError("Выберите сохранённый голос или опишите новый")
        if not self.consent:
            raise ValueError("Подтвердите право использовать выбранный голос")
        return self


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Comfy:
    """The fixed loopback service, with no redirects or environment proxy."""

    def __init__(self) -> None:
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, route: str, payload: Optional[dict] = None, *, timeout: float = 3.0, limit: int = JSON_LIMIT) -> bytes:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        with self.opener.open(Request(BASE + route, data=body, headers=headers), timeout=timeout) as response:
            result = response.read(limit + 1)
        if len(result) > limit:
            raise ValueError("Ответ ComfyUI превышает допустимый размер")
        return result

    def json(self, route: str, payload: Optional[dict] = None, *, timeout: float = 3.0) -> dict:
        answer = self.request(route, payload, timeout=timeout)
        decoded = json.loads(answer) if answer else {}
        if not isinstance(decoded, dict):
            raise ValueError("ComfyUI вернул ответ неожиданного формата")
        return decoded


@dataclass(frozen=True)
class Runtime:
    model: str
    codec: str
    voices: tuple[str, ...]


def _portable_name(name: str) -> Optional[PurePosixPath]:
    fixed = name.replace("\\", "/")
    if len(fixed) > 400 or ":" in fixed or any(ord(char) < 32 for char in fixed):
        return None
    if any(part in {"", ".", ".."} for part in fixed.split("/")):
        return None
    return PurePosixPath(fixed)


def _choices(info: dict, node: str, field: str) -> list[str]:
    said = info.get(node, {}).get("input", {}).get("required", {}).get(field)
    if not isinstance(said, list) or not said:
        return []
    choices = said[0] if isinstance(said[0], list) else (
        said[1].get("options") if said[0] == "COMBO" and len(said) > 1 and isinstance(said[1], dict) else None)
    if not isinstance(choices, list):
        return []
    return [value for value in choices if isinstance(value, str) and _portable_name(value)]


def _discover(comfy: Comfy) -> Runtime:
    nodes = {
        "Drama3Loader": "модель", "Drama3CodecLoader": "кодек", "Drama3LoadVoice": "голоса",
        "Drama3Generate": "синтез", "Drama3Decode": "декодер", "PreviewAudio": "прослушивание",
    }
    installed = {}
    for node, title in nodes.items():
        found = comfy.json(f"/object_info/{node}", timeout=1.0)
        if not isinstance(found.get(node), dict):
            raise ValueError(f"В локальном ComfyUI нет узла {node} ({title})")
        installed[node] = found[node]

    def named(node: str, field: str, filename: str) -> str:
        found = [name for name in _choices(installed, node, field) if PurePosixPath(name.replace("\\", "/")).name == filename]
        if not found:
            raise ValueError(f"В локальном ComfyUI не найден {filename}")
        return sorted(found, key=lambda value: (len(value), value))[0]

    model = named("Drama3Loader", "model_name", MODEL)
    codec = named("Drama3CodecLoader", "codec_name", CODEC)
    voices = sorted(set(v for v in _choices(installed, "Drama3LoadVoice", "voice") if v.lower().endswith(".safetensors")), key=str.casefold)
    return Runtime(model, codec, tuple(voices))


def _status(comfy: Comfy) -> dict:
    try:
        runtime = _discover(comfy)
        _decoder()
    except OSError:
        return {"ready": False, "reason": "Локальный ComfyUI не отвечает на 127.0.0.1:8188", "voices": [], "allow_description": False}
    except ValueError as exc:
        return {"ready": False, "reason": str(exc), "voices": [], "allow_description": False}
    voices = [{"id": name, "title": PurePosixPath(name.replace("\\", "/")).with_suffix("").as_posix()} for name in runtime.voices]
    return {"ready": True, "reason": "", "voices": voices, "allow_description": True}


@lru_cache(maxsize=1)
def _cached_status(_window: int) -> dict:
    return _status(Comfy())


def status() -> dict:
    return _cached_status(int(time.monotonic() / STATUS_INTERVAL))


def _graph(runtime: Runtime, params: DramaParams) -> tuple[dict, list[str]]:
    direction = " ".join(params.direction.split())
    description = " ".join(params.voice_description.split())
    if description:
        direction = f"Voice: {description}" + (f"; acting: {direction}" if direction else "")
    line = params.text.strip()
    prompt = "<|speaker:0|> " + (f"Direction: {direction}\nLine: {line}" if direction else line)
    graph: Dict[str, Any] = {}

    def add(ident: str, kind: str, **inputs: Any) -> list:
        graph[ident] = {"class_type": kind, "inputs": inputs}
        return [ident, 0]

    model = add("1", "Drama3Loader", model_name=runtime.model, experts="in RAM", expert_cache_gb=0.0, second_gpu="none", split_layer=0)
    codec = add("2", "Drama3CodecLoader", codec_name=runtime.codec)
    voices = {"voices.voice0": add("3", "Drama3LoadVoice", voice=params.voice)} if params.voice else {}
    results = []
    for take in range(params.takes):
        code, decode, preview = (str(4 + take * 3 + offset) for offset in range(3))
        codes = add(code, "Drama3Generate", model=model, text=prompt, seed=params.seed + take,
                    temperature=1.0, top_p=0.9, top_k=0, max_frames=600, split_long_text=True,
                    speakers="one take per line", **voices)
        audio = add(decode, "Drama3Decode", codec=codec, codes=codes, shorten_long_pauses=True)
        add(preview, "PreviewAudio", audio=audio)
        results.append(preview)
    return graph, results


def _uncertain(ident: str) -> jobs.RemoteUncertain:
    return jobs.RemoteUncertain("ComfyUI не подтвердил завершение DRAMA-3. Проверьте очередь перед повтором",
                                {"service": "comfyui", "prompt_id": ident})


def _submit(comfy: Comfy, graph: dict) -> str:
    ident = str(uuid.uuid4())
    try:
        reply = comfy.json("/prompt", {"prompt": graph, "prompt_id": ident}, timeout=15.0)
    except HTTPError as exc:
        if exc.code == 400:
            raise ValueError("ComfyUI отклонил схему DRAMA-3. Проверьте совместимость установленных узлов и моделей") from None
        raise _uncertain(ident) from None
    except (OSError, ValueError):
        raise _uncertain(ident) from None
    try:
        accepted = str(uuid.UUID(reply.get("prompt_id", "")))
    except (AttributeError, TypeError, ValueError):
        raise _uncertain(ident) from None
    return accepted


def _queue(comfy: Comfy) -> tuple[set[str], set[str]]:
    reply = comfy.json("/queue")
    keys = "queue_running", "queue_pending"
    lists = []
    for key in keys:
        entries = reply.get(key)
        if not isinstance(entries, list) or not all(isinstance(item, (list, tuple)) and len(item) > 1 and isinstance(item[1], str) for item in entries):
            raise ValueError("ComfyUI не подтвердил состояние очереди")
        lists.append({item[1] for item in entries})
    return lists[0], lists[1]


def _wait(comfy: Comfy, ident: str) -> dict:
    """On cancel, remove our queued item only. Hold the BB GPU place while it is running."""
    deadline = time.monotonic() + TIMEOUT
    cancelling = deleted = False
    while time.monotonic() < deadline:
        if not cancelling:
            try:
                jobs.check_cancelled()
            except jobs.JobCancelled:
                cancelling = True
                jobs.report_progress(0.35, "Останавливаю очередь; уже запущенный дубль должен закончиться")
        try:
            row = comfy.json(f"/history/{ident}").get(ident)
            if isinstance(row, dict):
                if cancelling:
                    raise jobs.JobCancelled()
                state = row.get("status", {})
                if not isinstance(state, dict) or state.get("status_str") != "success" or state.get("completed") is not True:
                    raise RuntimeError("DRAMA-3 завершилась ошибкой или прервалась. Подробности есть в очереди ComfyUI")
                if not isinstance(row.get("outputs"), dict):
                    raise RuntimeError("ComfyUI не вернул данные о дублях DRAMA-3")
                return row["outputs"]
            if cancelling:
                if not deleted:
                    comfy.json("/queue", {"delete": [ident]})
                    deleted = True
                running, pending = _queue(comfy)
                if ident not in running and ident not in pending:
                    raise jobs.JobCancelled()
        except (OSError, ValueError):
            # The known prompt may still complete. Do not retry its submission.
            pass
        time.sleep(POLL)
    raise _uncertain(ident)


def _audio(comfy: Comfy, outputs: dict, node: str) -> bytes:
    preview = outputs.get(node)
    audio = preview.get("audio") if isinstance(preview, dict) else None
    if not isinstance(audio, list) or len(audio) != 1 or not isinstance(audio[0], dict):
        raise ValueError("Для дубля DRAMA-3 не найден звуковой файл")
    item = audio[0]
    name, folder = item.get("filename"), item.get("subfolder", "")
    if (item.get("type") != "temp" or not isinstance(name, str) or not _portable_name(name)
            or "/" in name or "\\" in name or not name.lower().endswith(".flac")
            or not isinstance(folder, str) or (folder and _portable_name(folder) is None)):
        raise ValueError("ComfyUI вернул неожиданную ссылку на аудио")
    data = comfy.request("/view?" + urlencode({"filename": name, "subfolder": folder, "type": "temp"}), timeout=30.0, limit=AUDIO_LIMIT)
    if not data.startswith(b"fLaC"):
        raise ValueError("ComfyUI вернул файл, который не является аудио FLAC")
    return data


def _measure(file: Path) -> dict:
    with wave.open(str(file), "rb") as wav:
        count, rate, channels = wav.getnframes(), wav.getframerate(), wav.getnchannels()
        if not count or wav.getsampwidth() != 2:
            raise ValueError("Дубль DRAMA-3 пуст или не записан как PCM")
        samples_read, peak = 0, 0
        while raw := wav.readframes(8192):
            samples = array("h", raw)
            if byteorder == "big":
                samples.byteswap()
            samples_read += len(samples)
            peak = max(peak, abs(min(samples)), abs(max(samples)))
        if samples_read != count * channels:
            raise ValueError("Файл дубля DRAMA-3 оборван")
    return {"seconds": round(count / rate, 3), "rate": rate, "channels": channels, "silent": peak <= 1}


def _release(comfy: Comfy) -> None:
    try:
        if not jobs.keep_model() and not any(_queue(comfy)):
            comfy.json("/free", {"unload_models": True, "free_memory": True}, timeout=10.0)
    except (OSError, ValueError):
        pass


def run(_inputs: Dict[str, Path], params: DramaParams, out: Path) -> Dict[str, Path]:
    if jobs.started_by() != "owner":
        raise ValueError("Использование сохранённого голоса подтверждает владелец")
    comfy = Comfy()
    try:
        runtime = _discover(comfy)
    except URLError:
        raise ValueError("Локальный ComfyUI не отвечает на 127.0.0.1:8188") from None
    if params.voice and params.voice not in runtime.voices:
        raise ValueError("Этот голос DRAMA-3 больше не доступен. Выберите его заново")
    decoder = _decoder()
    graph, sinks = _graph(runtime, params)
    jobs.check_cancelled()
    jobs.report_progress(0.05, "Передаю реплику локальной DRAMA-3")
    ident = _submit(comfy, graph)
    jobs.report_progress(0.25, "DRAMA-3 готовит дубли")
    finished = False
    try:
        try:
            results = _wait(comfy, ident)
        except (jobs.JobCancelled, RuntimeError):
            finished = True
            raise
        finished = True
        outputs, measured = {}, []
        for i, node in enumerate(sinks, 1):
            jobs.check_cancelled()
            jobs.report_progress(0.75 + 0.2 * (i - 1) / len(sinks), f"Читаю звуковой дубль {i}")
            raw, wav = out / f"take_{i}.flac", out / f"take_{i}.wav"
            try:
                try:
                    raw.write_bytes(_audio(comfy, results, node))
                except URLError:
                    raise _uncertain(ident) from None
                written = jobs.run_program([*decoder, "-v", "error", "-nostdin", "-y", "-i", str(raw),
                                            "-vn", "-c:a", "pcm_s16le", str(wav)], timeout=90.0)
                if written.code or not wav.is_file():
                    raise ValueError("ffmpeg не смог записать дубль DRAMA-3 в WAV")
                detail = _measure(wav)
            finally:
                raw.unlink(missing_ok=True)
            take = f"take{i}"
            measured.append({"output": take, "seed": params.seed + i - 1, **detail})
            outputs[take] = wav
        remarks = [f"дубль {i} без слышимого звука" for i, take in enumerate(measured, 1) if take["silent"]]
        report = {"kind": "speech", "model": "fishaudio/drama-3", "model_file": runtime.model,
                  "codec": runtime.codec, "attribution": ATTRIBUTION, "text": params.text, "direction": params.direction,
                  "voice": params.voice or None, "voice_description": params.voice_description or None, "consent": {"confirmed": True, "by": "owner"},
                  "prompt_id": ident, "takes": measured, "remarks": remarks}
        path = out / "report.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        jobs.report_progress(1.0, f"Дубли DRAMA-3 готовы: {len(measured)}")
        return {**outputs, "report": path}
    finally:
        if finished:
            _release(comfy)


def operation() -> jobs.Operation:
    return jobs.Operation(
        id=OPERATION, title="Реплика DRAMA-3", inputs=[], params=DramaParams, run=run,
        outputs=["take1", "take2", "take3", "report"], gpu=True, needs=lambda _params: NEEDS,
        remote=True, ai=True, derives=True, problem=lambda: status()["reason"] or None,
        about="Реплика с сохранённым или описанным голосом → до трёх дублей WAV в штатной очереди. "
              "Подтвердите право на голос. Точное аудио выбранного дубля — вход «Губы по голосу».",
        roles={"take1": "sound", "take2": "sound", "take3": "sound"},
        labels={"take1": "дубль 1", "take2": "дубль 2", "take3": "дубль 3", "report": "отчёт DRAMA-3"},
    )
