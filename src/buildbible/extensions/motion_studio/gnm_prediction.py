"""Run Google's v4.0 HEAD Expression Mapper on local GNM PCA coefficients.

CLI: python -m buildbible.extensions.motion_studio.gnm_prediction TRACK.json
     --model model.tflite [--metadata metadata.json] [--map RIG.json] --output FACE.json

TRACK uses gnm-expression/1, basis gnm-v4.0-head, and frames with frame,
time (seconds), expression (383 coefficients), and optional confidence.
RIG is an explicit OpenXR channel -> exact Unity blendshape name JSON object.
The model and its companion metadata are the official Apache-2.0 files from
https://huggingface.co/google/gnm-expression-mapper-v4 .
This stage uses LiteRT locally and does not estimate PCA coefficients from pixels.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from threading import Lock


EXPRESSION_SCHEMA = "gnm-expression/1"
BASIS = "gnm-v4.0-head"
FACE_SCHEMA = "unity-face/1"
MODEL_SHA256 = "3ad858ea7c74dc6f01af3a76f442717d99de555d19616254a2271d0b5df97ea1"
METADATA_SHA256 = "d331bceff88edda9d328d1fc5cb475f98cbacd958048ee989dd0df0cfb95f367"
INPUTS, OUTPUTS = 383, 68


def _verified(path: Path, limit: int, checksum: str) -> bytes:
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit or hashlib.sha256(data).hexdigest() != checksum:
        raise ValueError(f"{path.name}: файл не соответствует опубликованной версии Google GNM v4.0")
    return data


class ExpressionMapper:
    """One local interpreter using the published model and its ordered channel names."""

    def __init__(self, model: Path, metadata: Path | None = None):
        model = Path(model)
        description = json.loads(_verified(
            Path(metadata) if metadata else model.with_name("metadata.json"), 40_000, METADATA_SHA256,
        ))
        self.channels = tuple(description["output_expression_names"])
        blob = _verified(model, 3_000_000, MODEL_SHA256)
        try:
            import numpy as np
            from ai_edge_litert.interpreter import Interpreter
        except ImportError as exc:
            raise RuntimeError("Нужны NumPy и ai-edge-litert с поддержкой твоей платформы") from exc
        self._np = np
        self._engine = Interpreter(model_content=blob, num_threads=1)
        self._engine.allocate_tensors()
        inputs, outputs = self._engine.get_input_details(), self._engine.get_output_details()
        for tensors, count in ((inputs, INPUTS), (outputs, OUTPUTS)):
            if len(tensors) != 1 or tuple(tensors[0]["shape"]) != (1, count) or tensors[0]["dtype"] != np.float32:
                raise RuntimeError(f"В локальной модели ожидался один тензор float32 [1, {count}]")
        self._input = inputs[0]["index"]
        self._output = outputs[0]["index"]
        self._lock = Lock()

    def weights(self, expression: list[float]) -> list[float]:
        if not isinstance(expression, list) or len(expression) != INPUTS:
            raise ValueError(f"Ожидаются {INPUTS} коэффициента GNM v4.0 HEAD")
        if any(not _finite(value) or abs(value) > self._np.finfo(self._np.float32).max for value in expression):
            raise ValueError("Коэффициенты GNM должны быть конечными числами float32")
        data = self._np.asarray([expression], dtype=self._np.float32)
        with self._lock:
            self._engine.set_tensor(self._input, data)
            self._engine.invoke()
            values = self._engine.get_tensor(self._output)[0]
        if not self._np.all(self._np.isfinite(values)) or self._np.any((values < 0) | (values > 1)):
            raise RuntimeError("GNM Mapper вернул веса вне [0, 1]")
        return values.tolist()


def _finite(value: object) -> bool:
    return type(value) in (float, int) and -math.inf < value < math.inf


def export_track(document: dict, mapper: ExpressionMapper, targets: dict[str, str] | None = None) -> dict:
    """Convert a timed GNM v4.0 HEAD track and export percent weights for Unity."""
    if not isinstance(document, dict) or document.get("schema") != EXPRESSION_SCHEMA or document.get("basis") != BASIS:
        raise ValueError(f"Ожидается {EXPRESSION_SCHEMA} с базисом {BASIS}")
    source_frames = document.get("frames")
    if not isinstance(source_frames, list) or not 1 <= len(source_frames) <= 36_000:
        raise ValueError("Запись должна содержать от 1 до 36 000 кадров")

    channels = mapper.channels
    masked = [name for name in channels if name.startswith("eyes_look_")]
    available = [name for name in channels if name not in masked]
    explicit_mapping = targets is not None
    if not explicit_mapping:
        targets = {name: name for name in available}
    if not isinstance(targets, dict) or not targets:
        raise ValueError("Карта рига должна сопоставлять каналы OpenXR именам Unity")
    if any(name not in available for name in targets):
        raise ValueError("Карта содержит неизвестный или отключённый канал OpenXR")
    if any(not isinstance(name, str) or not name.strip() for name in targets.values()):
        raise ValueError("Целевые имена Unity должны быть непустыми строками")
    if len(set(targets.values())) != len(targets):
        raise ValueError("Несколько каналов OpenXR назначены одному имени Unity")

    frames, previous_frame, previous_time = [], -1, -1.0
    for row in source_frames:
        if not isinstance(row, dict):
            raise ValueError("Кадр должен быть JSON-объектом")
        frame, time = row.get("frame"), row.get("time")
        if type(frame) is not int or frame <= previous_frame or frame > 2_147_483_647:
            raise ValueError("Номера кадров должны возрастать и помещаться в Unity Int32")
        if not _finite(time) or time < 0 or time <= previous_time:
            raise ValueError("Время кадров в секундах должно возрастать")
        confidence = row.get("confidence")
        if "confidence" in row and (not _finite(confidence) or not 0 <= confidence <= 1):
            raise ValueError(f"Кадр {frame}: confidence должен быть в диапазоне [0, 1]")
        try:
            weights = mapper.weights(row.get("expression"))
        except (RuntimeError, ValueError) as exc:
            raise ValueError(f"Кадр {frame}: {exc}") from exc
        native = {name: weight * 100 for name, weight in zip(channels, weights, strict=True)}
        entry = {"frame": frame, "time": time,
                 "blendshapes": {target: native[name] for name, target in targets.items()}, "openxr": native}
        if "confidence" in row:
            entry["confidence"] = confidence
        frames.append(entry)
        previous_frame, previous_time = frame, time

    return {
        "schema": FACE_SCHEMA, "source": "google-gnm-expression-mapper", "units": "percent",
        "modelVersion": "v4.0", "basis": BASIS, "maskedChannels": masked,
        "unmappedChannels": [name for name in available if name not in targets],
        "targetNames": "unity-rig" if explicit_mapping else "openxr",
        "frames": frames,
    }


def _read_json(path: Path, limit: int):
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Файл слишком большой: {path.name}")
    return json.loads(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("track", type=Path)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--metadata", type=Path)
    parser.add_argument("--map", type=Path, dest="rig")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        document = _read_json(args.track, 256 * 1024 * 1024)
        targets = _read_json(args.rig, 128 * 1024) if args.rig else None
        mapper = ExpressionMapper(args.model, args.metadata)
        bundle = export_track(document, mapper, targets)
        text = json.dumps(bundle, allow_nan=False, separators=(",", ":")) + "\n"
        with args.output.open("x", encoding="utf-8") as file:
            file.write(text)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
