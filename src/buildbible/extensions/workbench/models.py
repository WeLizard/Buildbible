"""«Модели»: every model of a project on one shelf with its versions, the copy in the game engine and whose it is.

The page (``model_library/ui``) shows them as cards with pictures, turns the chosen one and leads on: to a tool that takes it, into the card
of a thing, into the program that opens it. The project is only read. Pictures of the models are made by the page and kept in the companion.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...onboarding import conveyor, inspect_gltf, jobs, packages, resources, viewer_files
from .folders import GUIDES, project_folders

TOOL = "models"
UI_DIR = Path(__file__).resolve().parents[1] / "model_library" / "ui"
PACKAGE_MODEL = re.compile(r"^companion:packages/(t-[0-9a-f]{8})/v([1-9][0-9]*)/([^/\\:]+)$")
PACKAGE_MODEL_EXT = {".glb"}

_STATE: Optional[Path] = None


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    from ..model_library import shelf

    payload = payload if isinstance(payload, dict) else {}
    product, companion = project_folders(state_dir if state_dir is not None else _STATE, payload.get("project"))
    if name == "shelf":
        return shelf.kept(companion) if payload.get("root") == "companion" else shelf.shelf(product, companion)
    if name == "find":
        return shelf.find(product, companion, str(payload.get("q") or ""))
    if name == "open_package":
        exact = open_card_model(companion, payload, TOOL)
        if exact.get("root") == "product":
            return {**exact, "card": shelf.source_card(companion, exact)}
        return exact
    if name == "picture":
        try:
            data = base64.b64decode(str(payload.get("data") or ""), validate=True)
        except binascii.Error as exc:
            raise ValueError("Снимок модели — маленькая картинка WebP") from exc
        return shelf.keep_picture(companion if payload.get("root") == "companion" else product, companion, str(payload.get("path") or ""), str(payload.get("stamp") or ""), data)
    raise ValueError(f"Неизвестное действие: {name}")


def open_card_model(companion, payload, tool):
    """Check both the stable ID and the selected file on direct tool entry."""
    card, path, sha = payload.get("card"), payload.get("path"), payload.get("sha256")
    rid = payload.get("resource_id")
    if isinstance(path, str) and path.startswith("product:"):
        return resolve_source_model(companion, card, payload.get("role"), path[8:], sha, tool, resource_id=rid)
    return resolve_package_model(companion, card, path, sha, tool, resource_id=rid)


def resolve_source_model(companion: Path, thing: Any, role: Any, rel_path: Any, sha: Any, tool: str, *, resource_id=None) -> Dict[str, Any]:
    """Resolve one card-bound GLB from the read-only product tree; it is not an accepted package."""
    if not isinstance(thing, str) or not re.fullmatch(r"(?:t-[0-9a-f]{8}|d-[0-9a-f]{24})", thing):
        raise ValueError("Укажите карточку модели")
    if not isinstance(role, str) or not role or not isinstance(rel_path, str) or not rel_path or \
            not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("Укажите точную модель из карточки")
    if Path(rel_path).suffix.lower() != ".glb":
        raise ValueError("Из карточки вещи сейчас открывается GLB")
    # The dossier resolver validates card, role, tool, safe relative path and current digest.
    from ...onboarding import dossier_resources
    source = dossier_resources.resolve_file(companion, thing, role, rel_path, sha, tool, resource_id=resource_id)
    if not isinstance(source, Path):
        source = Path(source)
    try:
        resolved = source.resolve(strict=True)
        if not resolved.is_file():
            raise ValueError("Файл модели недоступен")
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != sha:
            raise ValueError("Содержимое файла изменилось после проверки карточки")
        geometry = inspect_gltf.inspect_gltf(resolved)
        if geometry.get("outside"):
            raise ValueError("GLB зависит от соседних файлов и не является цельной моделью")
        geometry = {key: geometry.get(key) for key in ("format", "meshes", "mesh_instances", "primitives", "vertices", "triangles",
                                                        "bones", "morph_targets", "animation_count", "bounds", "notes")}
        name = resolved.name
        size = resolved.stat().st_size
    except OSError as exc:
        raise ValueError(f"Модель недоступна: {exc}") from None
    return {"thing": thing, "role": role, "kind": "source", "root": "product", "accepted": False,
            "path": rel_path, "name": name, "size": size, "modified": resolved.stat().st_mtime, "sha256": sha, "geometry": geometry}


def resolve_package_model(companion: Path, thing: Any, raw_path: Any, sha: Any, tool: str, *, resource_id=None) -> Dict[str, Any]:
    """Resolve one exact model from the current accepted package, without accepting or copying it."""
    match = PACKAGE_MODEL.fullmatch(raw_path) if isinstance(raw_path, str) else None
    if not match or match.group(1) != thing or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("Укажите модель из принятой версии этой вещи")
    thing_id, number, filename = match.group(1), int(match.group(2)), match.group(3)
    if Path(filename).suffix.lower() not in PACKAGE_MODEL_EXT:
        raise ValueError("Из карточки вещи сейчас открывается GLB")
    state = conveyor.state(companion, milestone=False)
    row = next((item for item in state.get("things", []) if item.get("id") == thing_id), None)
    current = (row or {}).get("package") or {}
    if not row or current.get("version") != number:
        raise ValueError("Эта версия уже не является принятой. Откройте актуальный файл из карточки вещи")
    if resource_id is not None and row.get("resource_id") != resource_id:
        raise ValueError("ID ресурса не соответствует карточке модели")
    if row.get("temp") or row.get("source_gone"):
        raise ValueError("Вещь временная или её исходник больше не найден")
    manifest = packages.manifest(companion, thing_id, number)
    entry = next((item for item in manifest["files"] if item.get("file") == filename), None)
    if manifest.get("temporary") or (entry and entry.get("temporary")):
        raise ValueError("Временные файлы нельзя открыть как принятую модель")
    if not entry or entry.get("sha256") != sha or viewer_files.kind_of(filename) != "model":
        raise ValueError("Файл или его контрольная сумма не совпали с принятой версией")
    template = resources.template_for(row, packages.roles(companion))
    if not resources.role_matches(entry.get("role"), template.get("inputs", {}).get(tool, [])):
        raise ValueError(f"Роль этого файла не разрешена мастерской «{tool}» для карточки")
    source = companion / "packages" / thing_id / f"v{number}" / filename
    root = companion.resolve()
    try:
        resolved = source.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("Файл модели вышел за пределы хранилища BuildBible")
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != sha:
            raise ValueError("Содержимое файла изменилось после приёмки")
        size = resolved.stat().st_size
        geometry = inspect_gltf.inspect_gltf(resolved)
        if geometry.get("outside"):
            raise ValueError("GLB зависит от соседних файлов и не является цельной принятой моделью")
        geometry = {key: geometry.get(key) for key in ("format", "meshes", "mesh_instances", "primitives", "vertices", "triangles",
                                                        "bones", "morph_targets", "animation_count", "bounds", "notes")}
    except OSError as exc:
        raise ValueError(f"Принятая модель недоступна: {exc}") from None
    return {"thing": thing_id, "version": number, "role": entry["role"], "kind": row.get("kind"),
            "path": f"packages/{thing_id}/v{number}/{filename}",
            "name": filename, "size": size, "sha256": sha, "title": row.get("name", thing_id), "geometry": geometry,
            "package_roles": [item.get("role") for item in manifest["files"] if isinstance(item.get("role"), str)]}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Модели",
        about="Все модели проекта на одной полке: чья модель, какая версия свежая, что лежит в движке игры и что осталось от старых.",
        operations=[], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Модели", action_fn=action, kept_actions=("shelf",), guide=GUIDES / "models.md",
        opens=("model",), opens_kept=True,
        resource_formats=("glb",),
        agent_actions={"find": jobs.AgentAction(
            "где лежит свежая модель вещи, что от неё есть в движке и какие файлы старые",
            {"q": "имя вещи, слово из имени файла или папки"}, narrow="Назови вещь точнее.")}))
    return []
