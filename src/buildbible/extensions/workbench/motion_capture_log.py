"""Read small Unity pose logs from a connected project's approved pose folder."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional

from ...onboarding import viewer_files

POSE_DIR = PurePosixPath("docs/media/poses")
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_LISTED_FILES = 200
_DATE_DIR = re.compile(r"^\d{8}-\d{6}$")


def _pose_relative(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 400 or "\x00" in value:
        raise ValueError("Укажите путь к записи относительно проекта")
    path = PurePosixPath(value.strip().replace("\\", "/"))
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("Путь записи должен быть относительным и оставаться в проекте")
    if path.parts[:len(POSE_DIR.parts)] != POSE_DIR.parts:
        raise ValueError("Записи доступны только внутри docs/media/poses")
    tail = path.parts[len(POSE_DIR.parts):]
    if len(tail) == 2:
        if not _DATE_DIR.fullmatch(tail[0]):
            raise ValueError("Подпапка записи должна иметь имя yyyyMMdd-HHmmss")
    elif len(tail) != 1:
        raise ValueError("Разрешён только каталог записи и одна подпапка с датой")
    if path.suffix.casefold() != ".json" or not path.name.casefold().startswith("pose_"):
        raise ValueError("Файл записи должен называться pose_*.json")
    return path.as_posix()


def _channels(data: Dict[str, Any]) -> List[str]:
    names = set()
    rest = data.get("rest")
    if isinstance(rest, dict):
        names.update(name for name in rest if isinstance(name, str))
    parents = data.get("parents")
    if isinstance(parents, dict):
        names.update(name for name in parents if isinstance(name, str))
    elif isinstance(parents, list):
        for item in parents:
            if isinstance(item, str):
                names.add(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                names.add(item["name"])
    frames = data.get("frames")
    first = next(iter(frames.values()), None) if isinstance(frames, dict) else (frames[0] if isinstance(frames, list) and frames else None)
    if isinstance(first, dict):
        names.update(name for name in first if isinstance(name, str))
    return sorted(names)


def _frame_count(data: Dict[str, Any]) -> int:
    frames = data.get("frames")
    if isinstance(frames, (dict, list)):
        return len(frames)
    samples = data.get("samples")
    return len(samples) if isinstance(samples, (list, dict)) else 0


def _selected(data: Dict[str, Any], index: int) -> Dict[str, Any]:
    frames = data.get("frames")
    samples = data.get("samples")
    key = str(index)
    pose = None
    if isinstance(frames, dict):
        pose = frames.get(key)
    elif isinstance(frames, list) and index < len(frames):
        pose = frames[index]
    if isinstance(samples, dict):
        sample = samples.get(key)
    else:
        sample = samples[index] if isinstance(samples, list) and index < len(samples) else None
    if pose is None and sample is None:
        raise ValueError(f"В записи нет кадра {index}")
    result: Dict[str, Any] = {"index": index}
    if pose is not None:
        result["frames"] = {key: pose}
    if sample is not None:
        result["samples"] = {key: sample} if isinstance(samples, dict) else [sample]
    return result


def list_logs(product: Path) -> Dict[str, Any]:
    """List direct pose logs and logs in one timestamp-named capture folder."""
    product = Path(product)
    candidate = product / Path(*POSE_DIR.parts)
    if not candidate.exists() and not candidate.is_symlink():
        return {"logs": []}
    folder = viewer_files.resolve(product, POSE_DIR.as_posix(), "dir")
    rows = []
    truncated = False

    def add_files(directory: Path, relative_dir: PurePosixPath) -> bool:
        nonlocal truncated
        with os.scandir(directory) as entries:
            for entry in entries:
                name = entry.name
                if not name.casefold().startswith("pose_") or not name.casefold().endswith(".json"):
                    continue
                path = viewer_files.file_in(directory, name)
                if path is None:
                    continue
                rows.append({"path": (relative_dir / name).as_posix(), "size": path.stat().st_size})
                if len(rows) > MAX_LISTED_FILES:
                    truncated = True
                    return False
        return True

    if not add_files(folder, POSE_DIR):
        return {"logs": rows[:MAX_LISTED_FILES], "truncated": True}
    date_dirs = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if _DATE_DIR.fullmatch(entry.name) and entry.is_dir(follow_symlinks=False):
                date_dirs.append(entry.name)
                if len(date_dirs) > MAX_LISTED_FILES:
                    truncated = True
                    break
    for name in sorted(date_dirs[:MAX_LISTED_FILES]):
        relative_dir = POSE_DIR / name
        try:
            directory = viewer_files.resolve(product, relative_dir.as_posix(), "dir")
        except ValueError:
            continue
        if not add_files(directory, relative_dir):
            break
    rows.sort(key=lambda row: row["path"].casefold())
    result: Dict[str, Any] = {"logs": rows[:MAX_LISTED_FILES]}
    if truncated or len(rows) > MAX_LISTED_FILES:
        result["truncated"] = True
    return result


def read_log(product: Path, path: str, frame: Optional[int] = None) -> Dict[str, Any]:
    """Read bounded metadata and, when asked, one pose sample from an approved log."""
    relative = _pose_relative(path)
    target = viewer_files.resolve(Path(product), relative, "file")
    size = target.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ValueError(f"Файл записи больше лимита {MAX_FILE_BYTES} байт")
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Не удалось прочитать запись поз: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("Запись поз должна содержать JSON-объект")

    result: Dict[str, Any] = {
        "path": relative,
        "size": size,
        "schema": data.get("schema", "legacy-unity" if data.get("unity") is True else "unknown"),
        "channels": _channels(data),
        "frame_count": _frame_count(data),
    }
    for key in ("unity", "fps", "actor", "parents", "rest"):
        if key in data:
            result[key] = data[key]
    if frame is not None:
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
            raise ValueError("frame должен быть целым неотрицательным номером")
        result.update(_selected(data, frame))
    return result


def pose_logs(product: Path, path: Optional[str] = None, frame: Optional[int] = None) -> Dict[str, Any]:
    """The ``motion-studio/pose_logs`` read-only API action."""
    if path is None:
        if frame is not None:
            raise ValueError("frame можно указать только вместе с path")
        return list_logs(product)
    return read_log(product, path, frame)
