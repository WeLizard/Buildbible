"""I.5/I.6: screenshots with markup and context, kept in the companion.

A snapshot is a folder ``<companion>/inbox/snapshots/<id>/``:

* ``original.png`` - the picture as taken (without markup);
* ``preview.png`` - the picture with the markup burned in (what a person or an agent looks at first);
* ``snapshot.json`` - the markup as data (``shapes``, pixel coordinates of the original), the note,
  the target task or stage, ``private`` and the context of the moment of the shot.

The product is never written to. A snapshot becomes a journal event ``snapshot_added`` written
by the owner, so the agent hook and ``pending_changes`` announce it; a ``private`` ("only for me")
snapshot is journalled for the owner but is never offered to an agent (see ``changes.pending``).
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import struct
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .changes import TASK_ID, _record, _write_json

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 64_000_000
MAX_SIDE = 16_384
MAX_NOTE = 500
MAX_SHAPES = 200
MAX_CONTEXT_BYTES = 20_000
SNAPSHOT_ID = re.compile(r"^s-[0-9a-z]{8,40}$")
FILES = ("original.png", "preview.png", "snapshot.json")

# Pixel coordinates in the original. ``label`` is an optional caption of a shape.
SHAPE_FIELDS = {
    "rect": ("x", "y", "w", "h"),
    "marker": ("x", "y", "w", "h"),   # translucent highlight
    "blur": ("x", "y", "w", "h"),     # reserved for the Studio editor (I.6)
    "arrow": ("x1", "y1", "x2", "y2"),
    "text": ("x", "y"),
}


def snapshots_dir(companion: Path) -> Path:
    return Path(companion) / "inbox" / "snapshots"


def png_size(data: bytes) -> tuple:
    """(width, height) of a PNG, read from the header; anything else is refused."""
    if len(data) < 33 or not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        raise ValueError("Снимок должен быть картинкой PNG")
    width, height = struct.unpack(">II", data[16:24])
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise ValueError("Снимок слишком большой по размеру в пикселях")
    return width, height


def decode_png(text: Any, what: str) -> bytes:
    if not isinstance(text, str) or not text:
        raise ValueError(f"Нет картинки: {what}")
    if len(text) > MAX_IMAGE_BYTES * 4 // 3 + 16:
        raise ValueError(f"Картинка больше {MAX_IMAGE_BYTES // 1024 // 1024} МБ: {what}")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"Картинка закодирована неверно: {what}")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"Картинка больше {MAX_IMAGE_BYTES // 1024 // 1024} МБ: {what}")
    png_size(data)
    return data


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1_000_000


def clean_shapes(shapes: Any) -> List[Dict[str, Any]]:
    if not isinstance(shapes, list) or len(shapes) > MAX_SHAPES:
        raise ValueError(f"Разметка: список не длиннее {MAX_SHAPES} фигур")
    out = []
    for shape in shapes:
        if not isinstance(shape, dict) or shape.get("type") not in SHAPE_FIELDS:
            raise ValueError("Разметка: неизвестный вид фигуры")
        kind = shape["type"]
        fields = SHAPE_FIELDS[kind]
        if not all(_number(shape.get(f)) for f in fields):
            raise ValueError(f"Разметка: у фигуры «{kind}» нужны числа {', '.join(fields)}")
        item: Dict[str, Any] = {"type": kind, **{f: shape[f] for f in fields}}
        if kind == "text":
            text = shape.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 300:
                raise ValueError("Разметка: подпись — непустая строка до 300 знаков")
            item["text"] = text
        label = shape.get("label")
        if label is not None:
            if not isinstance(label, str) or len(label) > 300:
                raise ValueError("Разметка: подпись фигуры — строка до 300 знаков")
            item["label"] = label
        out.append(item)
    return out


def clean_context(context: Any) -> Dict[str, Any]:
    if context is None:
        return {}
    if not isinstance(context, dict):
        raise ValueError("Контекст — объект")
    try:
        encoded = json.dumps(context, ensure_ascii=False)
    except (TypeError, ValueError):
        raise ValueError("Контекст не записывается как данные")
    if len(encoded.encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise ValueError(f"Контекст больше {MAX_CONTEXT_BYTES // 1000} КБ")
    return json.loads(encoded)


def add_snapshot(companion: Path, *, note: str, original: bytes, preview: Optional[bytes] = None,
                 shapes: Any = None, context: Any = None, target: Optional[str] = None,
                 private: bool = False, at: Optional[str] = None) -> Dict[str, Any]:
    """Store a snapshot and journal it. Raises ValueError (nothing is written) on bad input."""
    note = (note or "").strip()
    if not note:
        raise ValueError("Напиши, что это (одна строка)")
    if len(note) > MAX_NOTE or "\n" in note:
        raise ValueError(f"«Что это» — одна строка не длиннее {MAX_NOTE} знаков")
    if target is not None and not TASK_ID.match(target):
        raise ValueError(f"Недопустимая задача или этап: {target!r}")
    size = png_size(original)
    if len(original) > MAX_IMAGE_BYTES:
        raise ValueError(f"Картинка больше {MAX_IMAGE_BYTES // 1024 // 1024} МБ")
    if preview is not None:
        png_size(preview)
    clean = {"shapes": clean_shapes(shapes if shapes is not None else []), "context": clean_context(context)}
    companion = Path(companion)
    snap_id = "s-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + uuid.uuid4().hex[:4]
    final = snapshots_dir(companion) / snap_id
    staging = snapshots_dir(companion) / f".{snap_id}.tmp"
    staging.mkdir(parents=True, exist_ok=False)
    try:
        (staging / "original.png").write_bytes(original)
        (staging / "preview.png").write_bytes(preview if preview is not None else original)
        meta = {"id": snap_id, "note": note, "target": target, "private": bool(private),
                "at": at or datetime.now(timezone.utc).isoformat(), "size": {"w": size[0], "h": size[1]},
                **clean}
        _write_json(staging / "snapshot.json", meta)
        staging.rename(final)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    try:
        event = _record(companion, "owner", "snapshot_added", target, note, snapshot=snap_id, path=str(final),
                        private=True if private else None)
    except BaseException:   # nobody would ever hear of it, and the one who sent it sends it again
        shutil.rmtree(final, ignore_errors=True)
        raise
    return {**meta, "path": str(final), "event": event["id"]}


def list_snapshots(companion: Path) -> List[Dict[str, Any]]:
    out = []
    base = snapshots_dir(companion)
    if not base.is_dir():
        return out
    for folder in sorted(base.iterdir(), reverse=True):
        if not SNAPSHOT_ID.match(folder.name) or not (folder / "snapshot.json").is_file():
            continue
        try:
            meta = json.loads((folder / "snapshot.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({**meta, "path": str(folder)})
    return out


def snapshot_file(companion: Path, snap_id: str, name: str) -> Path:
    if not SNAPSHOT_ID.match(snap_id or "") or name not in FILES:
        raise ValueError("Нет такого файла снимка")
    path = snapshots_dir(companion) / snap_id / name
    if not path.is_file():
        raise ValueError("Нет такого файла снимка")
    return path
