"""The folders of a project connected through a companion, from the Studio's list of projects.

Workbench pages that read the project itself (the texture library, the video recipes of «Анимация персонажа»)
get its own folder, read only, and the companion where BuildBible keeps its notes; the helpers below keep such a
reader inside the project and write the companion's files safely.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Optional, Tuple

GUIDES = Path(__file__).resolve().parent / "guides"  # what each tool tells an agent: <tool id>.md (jobs.Tool.guide)
# Folders a scan of a project never enters: tools' caches, engine work folders, hidden folders and old copies.
SKIP_DIRS = {".git", "node_modules", "Library", "Temp", "obj", "bin", ".venv", "venv", "__pycache__"}
# Old copies and backups repeat the live files; the owner can still name such a folder by hand.
_COPIES = {"archive", "archives", "archived", "backup", "backups", "bak"}
_OLD = {"old", "trash"}
# Words that name no thing: a folder of these and «old» holds old copies, while «old_radio» and «car_old_sedan» are things themselves.
_GENERAL = {"anim", "animation", "animations", "art", "asset", "assets", "audio", "blend", "build", "builds", "character", "characters", "clips",
            "copies", "copy", "data", "docs", "export", "exports", "fbx", "file", "files", "glb", "images", "maps", "mesh", "meshes", "model", "models",
            "pictures", "png", "prop", "props", "renders", "rig", "rigs", "scene", "scenes", "sound", "sounds", "source", "sources", "src", "texture",
            "textures", "ui", "version", "versions"}


def stale(name: str) -> bool:
    """A folder of old copies, by its name: «archive», «_backup_2026-11-20», «old», «chair_old», «old_models», «_trash», but not «old_radio»."""
    words = [w for w in re.split(r"[ _.()-]+", name.lower()) if w]
    if _COPIES & set(words):
        return True
    if not _OLD & set(words):
        return False
    return name.startswith("_") or words[-1] == "old" or all(w in _OLD or w in _GENERAL or re.fullmatch(r"v?\d+", w) for w in words) and words != ["trash"]


def skipped(name: str) -> bool:
    """A folder a scan of the project passes by."""
    return name in SKIP_DIRS or name.startswith(".") or stale(name)


def project_path(value: Any) -> PurePosixPath:
    """A path written relative to the project, with /, that cannot step out of it."""
    if not isinstance(value, str) or not value.strip() or len(value) > 400 or "\x00" in value or "\\" in value:
        raise ValueError("Путь пишется относительно папки проекта, через /")
    path = PurePosixPath(value.strip().strip("/"))
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts) or ":" in path.parts[0]:
        raise ValueError(f"Путь должен быть внутри проекта: {value}")
    return path


def sent_jpeg(raw: Any, most: int, what: str) -> bytes:
    """A JPEG the page has sent as a data URL, not larger than ``most`` bytes; ``what`` names it in a refusal: «Картинка к замечанию»."""
    head = "data:image/jpeg;base64,"
    if not isinstance(raw, str) or not raw.startswith(head):
        raise ValueError(f"{what}: нужна картинка JPEG")
    if len(raw) > most * 4 // 3 + len(head) + 4:
        raise ValueError(f"{what}: картинка больше {most / 1024 / 1024:g} МБ")
    try:
        data = base64.b64decode(raw[len(head):], validate=True)
    except (binascii.Error, ValueError):
        data = b""
    if data[:3] != b"\xff\xd8\xff":
        raise ValueError(f"{what}: картинка повреждена")
    return data


def inside(product: Path, rel: PurePosixPath) -> Path:
    """The file or folder of the project at ``rel``; a link that leads out of the project is refused."""
    base = product.resolve()
    target = (base / Path(*rel.parts)).resolve()
    if target != base and base not in target.parents:
        raise ValueError(f"Путь ведёт за пределы проекта: {rel}")
    return target


def sources_of(companion: Optional[Path], temp: bool = True) -> Dict[str, Path]:
    """Every folder a project keeps its files in, by its name there: ``product`` first, then the others the owner has connected.
    ``temp=False`` leaves out the folders of working files: what lies there is a trial, not a part of the project."""
    from ...onboarding.workspace import is_temp_source

    try:
        data = json.loads((Path(companion) / ".buildbible" / "project.json").read_text(encoding="utf-8-sig")) if companion else {}
    except (OSError, ValueError):
        return {}
    found = {s["source_id"]: Path(s["uri_or_path"]) for s in data.get("sources", []) if s.get("uri_or_path") and not s.get("is_private")
             and (temp or not is_temp_source(str(s.get("source_id")), str(s.get("authority") or "")))}
    return {name: found[name] for name in sorted(found, key=lambda n: n != "product") if found[name].is_dir()}


def project_folders(state_dir: Optional[Path], project_id: Any) -> Tuple[Path, Path]:
    """The project's own folder (read only) and its companion, from the Studio's list of projects."""
    from ...services.project_service import ProjectService
    from ...storage.db import DatabaseManager
    from ...storage.project_store import ProjectStore
    from ...storage.safe_io import validate_safe_id

    if state_dir is None:
        raise ValueError("Папка состояния Студии не задана")
    if not isinstance(project_id, str):
        raise ValueError("Не указан проект")
    validate_safe_id(project_id)
    try:
        project = ProjectService(ProjectStore(DatabaseManager(Path(state_dir) / "buildbible.db"))).get_project(project_id)
    except Exception:
        raise FileNotFoundError(f"Нет такого проекта: {project_id}") from None
    if project.metadata.get("layout") != "companion":
        raise ValueError("Проект подключён не через проект-спутник")
    source = next((s for s in project.sources if s.source_id == "product"), None)
    if not source or not source.uri_or_path or not Path(source.uri_or_path).is_dir():
        raise FileNotFoundError("У проекта нет доступной папки")
    return Path(source.uri_or_path), Path(project.root_path)
