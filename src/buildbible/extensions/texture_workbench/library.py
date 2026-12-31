"""The project's library of flat textures: pictures from its texture folders with what they are for.

A flat texture is laid on a flat surface (a wall, a floor, a lawn, a road, a cloth). It has what a dossier of an
object has not: which surface it fits and the size of one repeat in metres — without that it cannot be laid in an
engine. The pictures stay where they are in the project and are only read; the signatures and the list of folders
live in the companion (``textures/library.json``), so BuildBible writes nothing into the project. What was made here —
tiles and whole materials with their versions — is told by own.py and stands in the same list.

Folders: the ones the owner chose, else the project's folders named like texture folders (``Tiles``, ``textures``,
``materials``…) up to three levels deep. Ported from the game project's studio on 2026-12-19 (V-116).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Tuple

from ...storage.safe_io import read_settled, update_json_file
from ..workbench.folders import inside, project_path, skipped
from ...onboarding import file_names
from . import names

SCHEMA = "bb.texture-library/1"
FILE = PurePosixPath("textures/library.json")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
FOLDER_NAME = re.compile(r"^(tiles?|textures?|materials?|material[ _-]?packs?)$", re.IGNORECASE)
MAX_DEPTH = 3
MAX_ROOTS = 12
MAX_ENTRIES = 5000
TEXT_LIMITS = {"title": 80, "applies_to": 300, "note": 600, "source": 200}
META_KEYS = {"title", "applies_to", "tile_size_m", "seamless", "note", "source", "surfaces", "material"}
KEPT = ("own", "presets")  # what own.py keeps in the same file
ORIENTATION = 0x0112  # the mark of a photo that lies on its side; from 5 on its width is its height
_SIZES: Dict[str, Tuple[Tuple[int, int], Tuple[Optional[int], Optional[int]]]] = {}  # picture -> its state, its size in pixels


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _library(raw: Optional[bytes]) -> Dict[str, Any]:
    """The library out of its file; a damaged file is refused, or the next signature would write over all of them."""
    if raw is None:
        return {"schema": SCHEMA, "roots": None, "entries": {}, "own": {}, "presets": {}, "updated_at": None}
    try:
        data = json.loads(raw)
        roots, entries = data.get("roots"), data.get("entries") or {}
        kept = {key: data.get(key) or {} for key in KEPT}
        if not all(isinstance(part, dict) for part in (entries, *kept.values())) or not (roots is None or isinstance(roots, list)):
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError(f"Файл подписей {FILE} в папке спутника повреждён: восстанови его из копии или удали") from None
    return {"schema": SCHEMA, "roots": roots, "entries": entries, **kept, "updated_at": data.get("updated_at")}


def load(companion: Path) -> Dict[str, Any]:
    return _library(read_settled(companion / Path(*FILE.parts)))


def change(companion: Path, how: Callable[[Dict[str, Any]], Any]) -> Any:
    """Change the library as one step: the Studio and an agent sign pictures at the same time."""
    def dated(data: Dict[str, Any]) -> Any:
        result = how(data)
        data["updated_at"] = _now()
        return result

    return update_json_file(companion / Path(*FILE.parts), _library, dated, indent=1)


def found_roots(product: Path) -> List[str]:
    """Folders of the project named like texture folders, shallowest first."""
    out: List[str] = []
    base = product.resolve()

    def walk(folder: Path, depth: int) -> None:
        try:
            children = sorted((p for p in folder.iterdir() if p.is_dir() and not p.is_symlink()), key=lambda p: p.name.lower())
        except OSError:
            return
        for child in children:
            if skipped(child.name):
                continue
            if FOLDER_NAME.match(child.name):
                out.append(child.relative_to(base).as_posix())
            elif depth < MAX_DEPTH:
                walk(child, depth + 1)

    walk(base, 1)
    return out[:MAX_ROOTS]


def size_of(path: Path) -> Tuple[Optional[int], Optional[int]]:
    """Width and height; read once for a state of the file, the list of hundreds is asked for again and again."""
    try:
        info = path.stat()
        state, known = (info.st_mtime_ns, info.st_size), _SIZES.get(str(path))
        if known and known[0] == state:
            return known[1]
        from PIL import Image
        with Image.open(path) as image:
            # the class's own getexif: that of a PNG unpacks the whole picture to look for a mark behind it, seconds for a catalogue of large ones
            size = image.size[::-1] if Image.Image.getexif(image).get(ORIENTATION, 1) >= 5 else image.size
        _SIZES[str(path)] = (state, size)
        return size
    except Exception:  # a broken picture is still listed, without a size
        return (None, None)


def known(meta: Any) -> Dict[str, Any]:
    return {k: v for k, v in (meta or {}).items() if k in META_KEYS and v not in (None, "", [])}


def sides(size_m: float, width: int, height: int) -> List[float]:
    """The repeat in metres: the signature gives its width, the height follows from the picture."""
    return [round(size_m, 3), round(size_m * height / width, 3)]


def kinds(meta: Dict[str, Any], name: str, folder: str = "") -> Dict[str, Any]:
    """Where a texture goes and what it is made of: his own choice, else what the words of the signature and of the name say."""
    said, note = str(meta.get("applies_to", "")), str(meta.get("note", ""))
    material = meta.get("material") or names.material_said(said, name, note, folder)
    usual = names.USUAL.get(material or "")
    return {"surfaces": meta.get("surfaces") or names.surfaces_said(said, name, folder, note) or ([usual] if usual else []), "material": material}


def _with_maps(entries: List[Dict[str, Any]]) -> None:
    """Pictures of one folder whose names differ only by the word of a map are one material: its colour carries the others."""
    folders: Dict[str, List[Dict[str, Any]]] = {}
    for e in entries:
        folders.setdefault(e["folder"], []).append(e)
    known: Dict[str, Any] = {}
    for inside in folders.values():
        known.update(file_names.together({e["path"]: PurePosixPath(e["name"]).stem for e in inside}))
    of_path = {e["path"]: e for e in entries}
    for e in entries:
        n, beside = known[e["path"]]
        together = file_names.proven(beside, known, textures=True)
        near = {role: of_path[path] for role, path in beside.items()}
        if n.down:
            e["down"] = True
        e["role"] = n.role if n.sure or together else None
        color = near.get("basecolor") or near.get(None)
        if color is None or not together:
            continue
        if e is color:
            e["maps"] = {role: one["path"] for role, one in near.items() if one is not color and role}
            if (near.get("normal") or {}).get("down"):
                e["down"] = True
            e["role"] = "basecolor"
        elif n.role and near.get(n.role) is e:  # a picture that names no map is a texture of its own, whatever lies beside it
            e["of"] = color["path"]


def scan(product: Path, companion: Path) -> Dict[str, Any]:
    """Every picture of the library folders with its size and signature."""
    data = load(companion)
    roots = data["roots"] if data["roots"] is not None else found_roots(product)
    base = product.resolve()
    entries: List[Dict[str, Any]] = []
    for root in roots:
        try:
            folder = inside(product, project_path(root))
        except ValueError:
            continue
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*")):
            if len(entries) >= MAX_ENTRIES:
                break
            if not path.is_file() or path.is_symlink() or path.suffix.lower() not in IMAGE_EXT:
                continue
            rel = path.relative_to(base).as_posix()
            parent = path.parent.relative_to(folder).as_posix()
            width, height = size_of(path)
            info = path.stat()
            meta = known(data["entries"].get(rel))
            entries.append({
                "key": rel, "path": rel, "name": path.name, "root": root,
                "folder": root if parent == "." else f"{root}/{parent}",
                "width": width, "height": height, "bytes": info.st_size,
                "at": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                "meta": meta, "signed": rel in data["entries"], **kinds(meta, path.stem, "" if parent == "." else parent),
            })
    _with_maps(entries)
    from . import own

    entries = own.entries(companion, data) + entries
    signed = [e for e in entries if e["signed"]]
    return {
        "roots": roots, "roots_chosen": data["roots"] is not None, "entries": entries,
        "folders": sorted({e["folder"] for e in entries if e["folder"]}), "updated_at": data["updated_at"], "kinds": names.titles(),
        "counts": {"all": len(entries), "signed": len(signed),
                   "seamless": sum(1 for e in signed if e["meta"].get("seamless")),
                   "with_size": sum(1 for e in signed if e["meta"].get("tile_size_m"))},
    }


def clean_meta(meta: Any) -> Dict[str, Any]:
    if not isinstance(meta, dict):
        raise ValueError("Подпись — это объект с полями " + ", ".join(sorted(META_KEYS)))
    unknown = set(meta) - META_KEYS
    if unknown:
        raise ValueError("Неизвестные поля подписи: " + ", ".join(sorted(unknown)))
    clean: Dict[str, Any] = {}
    for key, limit in TEXT_LIMITS.items():
        value = meta.get(key) or ""
        if not isinstance(value, str):
            raise ValueError(f"Поле {key} — текст")
        value = value.strip()
        if len(value) > limit:
            raise ValueError(f"Поле {key} длиннее {limit} знаков")
        if value:
            clean[key] = value
    size = meta.get("tile_size_m")
    if size not in (None, ""):
        if isinstance(size, bool) or not isinstance(size, (int, float)) or not 0.01 <= float(size) <= 100:
            raise ValueError("Размер повтора — число метров от 0,01 до 100")
        clean["tile_size_m"] = round(float(size), 3)
    seamless = meta.get("seamless")
    if seamless is not None:
        if not isinstance(seamless, bool):
            raise ValueError("Бесшовность — да или нет")
        clean["seamless"] = seamless
    surfaces, material = meta.get("surfaces") or [], meta.get("material") or ""
    if not isinstance(surfaces, list) or any(one not in names.SURFACE_IDS for one in surfaces):
        raise ValueError("Назначение — список из: " + ", ".join(names.SURFACE_IDS))
    if material and material not in names.MATERIAL_IDS:
        raise ValueError("Материал — одно из: " + ", ".join(names.MATERIAL_IDS))
    if surfaces:
        clean["surfaces"] = [one for one in names.SURFACE_IDS if one in surfaces]
    if material:
        clean["material"] = material
    return clean


def sign(product: Path, companion: Path, rel: Any, meta: Any) -> Dict[str, Any]:
    """Save the signature of one picture; an empty signature removes it."""
    path = project_path(rel)
    target = inside(product, path)
    if not target.is_file() or target.suffix.lower() not in IMAGE_EXT:
        raise FileNotFoundError(f"В проекте нет такой картинки: {path}")
    clean = clean_meta(meta)

    put_signature(companion, path.as_posix(), clean)
    return {"path": path.as_posix(), "meta": clean, "signed": bool(clean)}


def put_signature(companion: Path, key: str, clean: Dict[str, Any]) -> None:
    change(companion, lambda data: data["entries"].update({key: clean}) if clean else data["entries"].pop(key, None))


def set_roots(product: Path, companion: Path, roots: Any) -> Dict[str, Any]:
    """Choose the library folders; ``None`` returns to the folders found by name."""
    clean: Optional[List[str]] = None
    if roots is not None:
        if not isinstance(roots, list) or len(roots) > MAX_ROOTS:
            raise ValueError(f"Папок библиотеки — список до {MAX_ROOTS}")
        clean = []
        for root in roots:
            rel = project_path(root)
            if not inside(product, rel).is_dir():
                raise FileNotFoundError(f"В проекте нет папки {rel}")
            if rel.as_posix() not in clean:
                clean.append(rel.as_posix())
    change(companion, lambda data: data.update(roots=clean))
    return scan(product, companion)


def take_signatures(product: Path, companion: Path, rel: Any) -> Dict[str, Any]:
    """Copy signatures kept earlier in a file of the project (``{"entries": {path: meta}}``) into the library.
    Signatures already made here win; the project's file is only read."""
    path = inside(product, project_path(rel))
    try:
        given = json.loads(path.read_text(encoding="utf-8")).get("entries")
    except (OSError, ValueError, AttributeError):
        raise ValueError(f"Не прочитан файл подписей {rel}") from None
    if not isinstance(given, dict):
        raise ValueError("В файле нет объекта entries")
    fit, skipped = {}, []
    for key, meta in given.items():
        try:
            clean = clean_meta(meta)
            if not inside(product, project_path(key)).is_file():
                raise ValueError("нет файла")
        except (ValueError, TypeError) as exc:
            skipped.append(f"{key}: {exc}")
            continue
        if clean:
            fit[key] = clean

    def take(data: Dict[str, Any]) -> int:
        new = {key: meta for key, meta in fit.items() if key not in data["entries"]}
        data["entries"].update(new)
        return len(new)

    return {"taken": change(companion, take), "skipped": skipped[:20]}
