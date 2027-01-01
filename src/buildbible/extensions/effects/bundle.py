"""An effect packed for the engine of the game: one zip with a description, the effect itself and its pictures.

``bundle.json`` tells an importer what is inside: the family and version of the format, the length, the point the effect is held by, how many
units of the engine one unit of the stage is, and every picture with its sum. The family and the ending of the file are those of the
project (``store.made_for``), so the importer that is already in its engine takes the bundle as its own.
"""
from __future__ import annotations

import hashlib
import io
import json
import statistics
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Tuple

from . import check, store

MOST_BYTES = 100 * 1024 * 1024


def pivot_of(effect: Dict[str, Any]) -> Dict[str, Any]:
    """The point an effect is held by: said by its author, else the middle of where its layers begin."""
    said = effect["unity"].get("pivot")
    if said:
        return {"x": float(said["x"]), "y": float(said["y"]), "mode": "authored"}
    seen = [one for one in effect["layers"] if one["visible"]]
    x, y = (float(statistics.median(one[key] for one in seen)) if seen else 0.0 for key in ("xStart", "yStart"))
    return {"x": x, "y": y, "mode": "median-visible-layers"}


def _png(file: Path) -> bytes:
    if file.suffix.lower() == ".png":
        return file.read_bytes()
    from PIL import Image  # engines take PNG; what is drawn in WebP goes over without a loss

    out = io.BytesIO()
    with Image.open(file) as picture:
        picture.convert("RGBA").save(out, "PNG")
    return out.getvalue()


def build(product: Path, companion: Path, opened: Dict[str, Any], engine: Dict[str, str]) -> Tuple[str, bytes, Dict[str, Any]]:
    """The name of the file, its bytes and what is said in it."""
    effect = check.read(opened["effect"])
    effect["schema"] = check.schema_of(engine["family"], effect)
    name = effect["name"] = store.engine_name(effect.get("name"), opened.get("title") or "")  # a file of the project may be called anything, even a path
    called: Dict[str, str] = {}
    pictures: Dict[str, bytes] = {}
    size = 0
    for layer in effect["layers"]:
        asset = layer["asset"]
        if not asset:
            continue
        if asset not in called:
            file = store.picture_file(product, companion, opened.get("home") or "", asset)
            if file is None:
                raise FileNotFoundError(f"Нет картинки слоя «{layer.get('name') or layer['id']}»: {asset}")
            plain, n = PurePosixPath(asset.replace("\\", "/")).with_suffix(".png").as_posix(), 2
            while plain in pictures:  # a PNG and a WebP of one name
                plain, n = PurePosixPath(asset).with_suffix("").as_posix() + f"_{n}.png", n + 1
            pictures[plain] = _png(file)
            size += len(pictures[plain])
            if size > MOST_BYTES:
                raise ValueError("Картинки эффекта больше 100 МБ")
            called[asset] = plain
        layer["asset"] = called[asset]
    told = {
        "schema": f"{engine['family']}.vfx.bundle/1.{check.FORMAT['version']}", "name": name, "projectSchema": effect["schema"], "projectFile": "project.vfx.json",
        "duration": float(effect["duration"]), "pivot": pivot_of(effect), "unitsPerStageUnit": float(effect["unity"].get("unitsPerStageUnit", 0.25)),
        "sprites": [{"asset": asset, "file": f"sprites/{asset}", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)} for asset, data in pictures.items()],
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as pack:
        for path, data in (("bundle.json", told), ("project.vfx.json", effect)):
            pack.writestr(path, json.dumps(data, ensure_ascii=False, indent=2))
        for asset, data in pictures.items():
            pack.writestr(f"sprites/{asset}", data)
    return f"{store.free_of_devices(name)}{engine['suffix']}", out.getvalue(), told
