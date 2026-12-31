"""Live face capture: a part of the tool «Лицо из видео» (its tab «Живой захват»), not a menu item of its own.

The page (built from ``tools/face-capture`` into ``extensions/face_capture/ui``) runs the camera and the face
networks in the browser; BuildBible serves it and does what a page cannot:

* sends the frames to Faceit in Blender in the Face Cap format (OSC over UDP to 127.0.0.1:9001 only — the page
  cannot choose another address): ``/W <index> <weight>`` for the 52 ARKit channels, ``/HR <pitch> <yaw> <roll>``
  for the head and, when the owner chooses so, ``/XR/W <index> <weight>`` for the 68 OpenXR channels;
* downloads the open Google models GLR v4 small and the GNM Expression Mapper v4 (Apache-2.0) from Hugging Face
  into its own cache, checks them against their published SHA-256 and serves them to the page.

One page at a time owns the stream: ``start`` gives it a key, the other actions need the key, and the stream
closes by itself when the page stops sending a heartbeat. A take is kept by the page as a track of
«Лицо из видео» (the project's asset upload), so nothing of a take is held here.
"""
from __future__ import annotations

import hashlib
import math
import secrets
import shutil
import socket
import struct
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ...onboarding import jobs, services

TOOL = "face-capture"
UI_DIR = Path(__file__).resolve().parents[1] / "face_capture" / "ui"
FACEIT = ("127.0.0.1", 9001)
LEASE_SECONDS = 15.0

# Face Cap blendshape order (index = position), the table Faceit uses in core/arkit_shapes.py FACECAP.
FACECAP_ORDER = [
    "browInnerUp", "browDownLeft", "browDownRight", "browOuterUpLeft", "browOuterUpRight",
    "eyeLookUpLeft", "eyeLookUpRight", "eyeLookDownLeft", "eyeLookDownRight", "eyeLookInLeft", "eyeLookInRight",
    "eyeLookOutLeft", "eyeLookOutRight", "eyeBlinkLeft", "eyeBlinkRight", "eyeSquintLeft", "eyeSquintRight",
    "eyeWideLeft", "eyeWideRight", "cheekPuff", "cheekSquintLeft", "cheekSquintRight", "noseSneerLeft",
    "noseSneerRight", "jawOpen", "jawForward", "jawLeft", "jawRight", "mouthFunnel", "mouthPucker", "mouthLeft",
    "mouthRight", "mouthRollUpper", "mouthRollLower", "mouthShrugUpper", "mouthShrugLower", "mouthClose",
    "mouthSmileLeft", "mouthSmileRight", "mouthFrownLeft", "mouthFrownRight", "mouthDimpleLeft",
    "mouthDimpleRight", "mouthUpperUpLeft", "mouthUpperUpRight", "mouthLowerDownLeft", "mouthLowerDownRight",
    "mouthPressLeft", "mouthPressRight", "mouthStretchLeft", "mouthStretchRight", "tongueOut",
]

# The official files (google/glr-v4, google/gnm-expression-mapper-v4 on Hugging Face, Apache-2.0) and the
# SHA-256 their repositories publish in checksums.sha256.
MODELS: Dict[str, Dict[str, Any]] = {
    "glr_small": {
        "url": "https://huggingface.co/google/glr-v4/resolve/main/v4_0/tflite/glr_head_small/model.tflite",
        "sha256": "3bc19356b095dd4973e9781c771eb0838787f7dc5c3e1544b56c7670d01cb174",
        "size": 33_359_088,
    },
    "expression_mapper": {
        "url": "https://huggingface.co/google/gnm-expression-mapper-v4/resolve/main/v4_0/tflite/"
               "gnm_head_pca_to_openxr/model.tflite",
        "sha256": "3ad858ea7c74dc6f01af3a76f442717d99de555d19616254a2271d0b5df97ea1",
        "size": 2_710_000,
    },
}

_STATE: Optional[Path] = None
_LOCK = threading.RLock()


class Refused(ValueError):
    """A request the page may not make (the route answers 422 with this text)."""


# ---- OSC ------------------------------------------------------------------------------------------------

def _pad(raw: bytes) -> bytes:
    raw += b"\x00"
    return raw + b"\x00" * (-len(raw) % 4)


def osc(address: str, *args: Any) -> bytes:
    """One OSC 1.0 message: ints as ``i``, floats as ``f``."""
    tags, payload = ",", b""
    for value in args:
        if isinstance(value, bool):
            raise TypeError("bool is not an OSC argument here")
        if isinstance(value, int):
            tags += "i"
            payload += struct.pack(">i", value)
        else:
            tags += "f"
            payload += struct.pack(">f", float(value))
    return _pad(address.encode("ascii")) + _pad(tags.encode("ascii")) + payload


def packets(weights: Sequence[float], head: Sequence[float], openxr: Optional[Sequence[float]], fmt: str) -> List[bytes]:
    """What one frame sends. ``head`` comes as (yaw, pitch, roll) and goes out as Faceit's ``/HR pitch yaw roll``."""
    out: List[bytes] = []
    if fmt in ("arkit52", "both"):
        out += [osc("/W", i, min(1.0, max(0.0, float(w)))) for i, w in enumerate(weights)]
    if openxr is not None and fmt in ("openxr68", "both"):
        out += [osc("/XR/W", i, min(1.0, max(0.0, float(w)))) for i, w in enumerate(openxr)]
    yaw, pitch, roll = head
    out.append(osc("/HR", float(pitch), float(yaw), float(roll)))
    return out


# ---- the stream ------------------------------------------------------------------------------------------

class _Stream:
    def __init__(self) -> None:
        self.key: Optional[str] = None
        self.sock: Optional[socket.socket] = None
        self.transmit = False
        self.frames = 0
        self.last_t = -1.0
        self.last_seen = 0.0
        self.timer: Optional[threading.Timer] = None

    def status(self) -> Dict[str, Any]:
        return {"running": self.key is not None, "transmit": self.transmit, "frames": self.frames,
                "target": f"Faceit · Face Cap · {FACEIT[0]}:{FACEIT[1]}"}

    def check(self, payload: Dict[str, Any]) -> None:
        key = payload.get("session")
        if not isinstance(key, str) or self.key is None or not secrets.compare_digest(key, self.key):
            raise Refused("Эта вкладка не владеет передачей. Запустите стриминг заново.")
        self.last_seen = time.monotonic()

    def _arm(self) -> None:
        self.timer = threading.Timer(LEASE_SECONDS, self._expire)
        self.timer.daemon = True
        self.timer.start()

    def _expire(self) -> None:
        with _LOCK:
            if self.key is None:
                return
            if time.monotonic() - self.last_seen >= LEASE_SECONDS:
                self.close()
            else:
                self._arm()

    def start(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if set(payload) - {"transmit"} or type(payload.get("transmit", False)) is not bool:
            raise Refused("Нужен transmit: true/false")
        if self.key is not None:
            raise Refused("Передачу в Faceit уже ведёт другая вкладка. Остановите её стриминг.")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.key = secrets.token_urlsafe(24)
        self.transmit = payload.get("transmit", False)
        self.frames, self.last_t, self.last_seen = 0, -1.0, time.monotonic()
        self._arm()
        return dict(self.status(), session=self.key)

    def frame(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.check(payload)
        fmt = payload.get("format", "arkit52")
        if fmt not in ("arkit52", "openxr68", "both"):
            raise Refused("format: arkit52, openxr68 или both")
        frame = payload.get("frame")
        if not isinstance(frame, dict) or not {"timestamp", "weights", "rotation"} <= set(frame) \
                or set(frame) - {"timestamp", "weights", "rotation", "openxr"}:
            raise Refused("Кадр: timestamp, 52 weights, rotation [yaw, pitch, roll] и, по желанию, 68 openxr")
        t = _number(frame["timestamp"], 0, 1e15)
        weights = _numbers(frame["weights"], 52, 0, 1)
        head = _numbers(frame["rotation"], 3, -3600, 3600)
        openxr = _numbers(frame["openxr"], 68, 0, 1) if "openxr" in frame else None
        if t <= self.last_t:
            raise Refused("Время кадров должно возрастать")
        if self.transmit and self.sock is not None:
            for packet in packets(weights, head, openxr, fmt):
                self.sock.sendto(packet, FACEIT)
        self.last_t = t
        self.frames += 1
        return {"ok": True, "frames": self.frames}

    def output(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.check(payload)
        if type(payload.get("enabled")) is not bool:
            raise Refused("Нужен enabled: true/false")
        self.transmit = payload["enabled"]
        return self.status()

    def close(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        self.key = None
        self.transmit = False


def _number(value: Any, low: float, high: float) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise Refused("Некорректное число в кадре")
    return float(value)


def _numbers(values: Any, count: int, low: float, high: float) -> List[float]:
    if not isinstance(values, list) or len(values) != count:
        raise Refused(f"Ожидается {count} чисел")
    return [_number(v, low, high) for v in values]


STREAM = _Stream()


# ---- the models ------------------------------------------------------------------------------------------

_DOWNLOADS: Dict[str, Dict[str, Any]] = {}


def _model_dir(state_dir: Optional[Path]) -> Path:
    if state_dir is None:
        raise Refused("Папка состояния Студии не задана")
    return Path(state_dir) / "cache" / "face-capture" / "gnm"


def _model_file(state_dir: Optional[Path], key: str) -> Path:
    return _model_dir(state_dir) / f"{key}.tflite"


def models_status(state_dir: Optional[Path]) -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for key, spec in MODELS.items():
        path = _model_file(state_dir, key)
        info: Dict[str, Any] = {"cached": path.is_file(), "sizeBytes": path.stat().st_size if path.is_file() else 0,
                                "totalBytes": spec["size"]}
        job = _DOWNLOADS.get(key)
        if job and not info["cached"]:
            info.update(downloading=job["running"], loadedBytes=job["loaded"], totalBytes=job["total"] or spec["size"])
            if job.get("error"):
                info["error"] = job["error"]
        found[key] = info
    return {"models": found}


def _download(key: str, target: Path) -> None:
    spec, job = MODELS[key], _DOWNLOADS[key]
    part = target.with_suffix(".part")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        request = urllib.request.Request(spec["url"], headers={"User-Agent": "BuildBible"})
        with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:
            job["total"] = int(response.headers.get("Content-Length") or 0) or spec["size"]
            for block in iter(lambda: response.read(1 << 20), b""):
                out.write(block)
                digest.update(block)
                job["loaded"] += len(block)
        if digest.hexdigest() != spec["sha256"]:
            raise ValueError("контрольная сумма не совпала с опубликованной Google — файл не принят")
        part.replace(target)
    except Exception as exc:  # the page shows the reason; a broken part is not kept
        job["error"] = f"Модель не скачана: {exc}"
        part.unlink(missing_ok=True)
    finally:
        job["running"] = False


def models_download(payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    key = payload.get("model")
    if key not in MODELS:
        raise Refused("model: glr_small или expression_mapper")
    target = _model_file(state_dir, key)
    job = _DOWNLOADS.get(key)
    # the page asks with retry=true once, then follows the progress: a failed download is not restarted by polls
    if not target.is_file() and (job is None or (not job["running"] and payload.get("retry") is True)):
        _DOWNLOADS[key] = {"running": True, "loaded": 0, "total": 0, "error": None}
        threading.Thread(target=_download, args=(key, target), daemon=True, name=f"face-capture-{key}").start()
    return models_status(state_dir)


def models_clear(state_dir: Optional[Path]) -> Dict[str, Any]:
    if any(job["running"] for job in _DOWNLOADS.values()):
        raise Refused("Дождитесь конца загрузки модели")
    shutil.rmtree(_model_dir(state_dir), ignore_errors=True)
    _DOWNLOADS.clear()
    return models_status(state_dir)


# ---- the tool --------------------------------------------------------------------------------------------

def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    state = state_dir if state_dir is not None else _STATE
    with _LOCK:
        if name == "status":
            return dict(STREAM.status(), page_ready=page_ready(state), **models_status(state) if state is not None else {})
        if name == "start":
            return STREAM.start(payload)
        if name == "frame":
            return STREAM.frame(payload)
        if name == "output":
            return STREAM.output(payload)
        if name == "heartbeat":
            STREAM.check(payload)
            return STREAM.status()
        if name == "stop":
            STREAM.check(payload)
            STREAM.close()
            return STREAM.status()
        if name == "models":
            return models_status(state)
        if name == "models-download":
            return models_download(payload, state)
        if name == "models-clear":
            return models_clear(state)
    raise Refused(f"Нет такого действия: {name}")


def ui_file(rel: str, state_dir: Optional[Path]) -> Optional[Path]:
    """Files of the page that are not in ``ui/``: the downloaded models, and the face model the owner named for
    «Лицо из видео» (``buildbible runtime set face model=...``) when the build did not bring one. The body model of
    the same family (the draft of a movement, `motion_studio/ui/bench/draft.mjs`) is looked for beside it."""
    state = state_dir if state_dir is not None else _STATE
    parts = rel.split("/")
    if len(parts) == 3 and parts[:2] == ["models", "gnm"] and parts[2].endswith(".tflite") \
            and parts[2][:-len(".tflite")] in MODELS:
        return _model_file(state, parts[2][:-len(".tflite")]) if state is not None else None
    if rel in ("models/face_landmarker.task", "models/pose_landmarker.task") and not (UI_DIR / rel).is_file() and state is not None:
        runtime = services.runtimes(state).get("face")
        model = Path(str(runtime["model"])) if isinstance(runtime, dict) and runtime.get("model") else None
        if model is None or not model.is_absolute():
            return None
        if rel == "models/face_landmarker.task":
            return model
        # the reader of a body stands beside the reader of a face, under the name its maker gives it
        return next((f for f in (model.with_name(f"pose_landmarker_{size}.task") for size in ("full", "heavy", "lite"))
                     if f.is_file()), None)
    return None


def page_ready(state_dir: Optional[Path]) -> bool:
    """The page can run here: the build put its runtimes into ``ui/`` (they are not in git) and a face model is
    there or named for «Лицо из видео». A copy of the Studio without them shows a note instead of the page."""
    face = UI_DIR / "models" / "face_landmarker.task"
    return ((UI_DIR / "wasm" / "vision_wasm_internal.wasm").is_file()
            and (UI_DIR / "litert-wasm").is_dir()
            and (face.is_file() or ui_file("models/face_landmarker.task", state_dir) is not None))


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None
    if (UI_DIR / "index.html").is_file():
        jobs.register_tool(jobs.Tool(
            id=TOOL, title="Живой захват лица",
            about="Камера компьютера → 52 канала ARKit и поворот головы → Faceit в Blender; GLR v4, 68 OpenXR.",
            operations=[], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Живой захват лица",
            action_fn=action, ui_file_fn=ui_file, listed=False))
    return []


configure(None)
