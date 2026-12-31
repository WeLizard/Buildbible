"""Local GLB clip library scanner and safe path resolver (stdlib only, no NumPy/SciPy/PIL)."""
from __future__ import annotations

import json
import os
import struct
from pathlib import Path
from typing import Any, Dict, List

from ...core.exceptions import InvalidPathOrIdentifierError
from ...storage.safe_io import is_inside, safe_resolve_path

GLB_MAGIC = b"glTF"
CHUNK_JSON = 0x4E4F534A
_MAX_JSON_BYTES = 32 * 1024 * 1024


def _read_glb_animations(path: Path) -> List[str]:
    """Read only the JSON chunk of a GLB 2.0 file and return animation names."""
    with path.open("rb") as stream:
        header = stream.read(20)
        if len(header) < 20 or header[:4] != GLB_MAGIC:
            raise ValueError(f"{path.name}: не является GLB")
        version, _total = struct.unpack_from("<II", header, 4)
        jlen, jtype = struct.unpack_from("<II", header, 12)
        if version != 2 or jtype != CHUNK_JSON or jlen <= 0 or jlen > _MAX_JSON_BYTES:
            raise ValueError(f"{path.name}: некорректный заголовок GLB")
        raw_json = stream.read(jlen)
        if len(raw_json) != jlen:
            raise ValueError(f"{path.name}: повреждённый JSON-чанк GLB")
    doc = json.loads(raw_json.decode("utf-8"))
    anims = doc.get("animations") or []
    return [str(a.get("name") or f"Clip_{i}") for i, a in enumerate(anims)]


def list_library_files(lib_dir: Path | str, max_files: int = 200) -> List[Dict[str, Any]]:
    """Recursively list GLB files in ``lib_dir`` (skipping hidden folders) with animation clip names."""
    root = Path(lib_dir)
    if not root.is_dir():
        return []
    resolved_root = root.resolve()
    entries: List[Dict[str, Any]] = []

    for current, dirs, files in os.walk(resolved_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fname in sorted(files):
            if fname.startswith(".") or not fname.lower().endswith(".glb"):
                continue
            fpath = Path(current) / fname
            try:
                if not is_inside(fpath.resolve(), resolved_root):
                    continue
                clips = _read_glb_animations(fpath)
                size = fpath.stat().st_size
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            rel_posix = fpath.relative_to(resolved_root).as_posix()
            entries.append(
                {
                    "file": rel_posix,
                    "name": fname,
                    "size": int(size),
                    "clip_count": len(clips),
                    "clips": clips,
                }
            )
            if len(entries) >= max_files:
                return entries

    entries.sort(key=lambda item: item["file"].casefold())
    return entries[:max_files]


def resolve_library_file(lib_dir: Path | str, rel_file: str) -> Path:
    """Safely resolve a relative ``.glb`` path inside ``lib_dir``."""
    if not isinstance(rel_file, str) or not rel_file.strip():
        raise ValueError("Не указан путь к файлу в библиотеке клипов")
    root = Path(lib_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"Папка библиотеки клипов не найдена: {root}")
    try:
        target = safe_resolve_path(root, rel_file.strip())
    except InvalidPathOrIdentifierError as exc:
        raise ValueError(f"Недопустимый путь в библиотеке клипов: {rel_file!r}") from exc
    if not is_inside(target, root):
        raise ValueError(f"Путь выходит за пределы библиотеки клипов: {rel_file!r}")
    if not target.is_file():
        raise ValueError(f"Файл не найден в библиотеке клипов: {rel_file}")
    if target.suffix.lower() != ".glb":
        raise ValueError(f"В библиотеке поддерживаются только .glb файлы: {target.name}")
    return target


def list_file_clips(lib_dir: Path | str, rel_file: str) -> List[str]:
    """Return animation clip names inside a specific library GLB file."""
    target = resolve_library_file(lib_dir, rel_file)
    return _read_glb_animations(target)
