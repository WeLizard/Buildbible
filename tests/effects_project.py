"""A small project with effects of its own: a folder of pictures, an effect in a file, a list of recipes and a bundle of its engine."""
from __future__ import annotations

import io
import json
import zipfile

HOME = "fx/workshop"
DUST = {"schema": "sample.vfx/1.2", "name": "StepDust", "duration": 0.6, "stage": {"background": "light"}, "layers": [
    {"id": "puff", "name": "Облачко", "asset": "dust/puff_01.png", "start": 0.05, "end": 0.6, "xStart": -0.5, "xEnd": 0.8, "yStart": 0, "yEnd": 0.4, "scaleStart": 0.4, "scaleEnd": 1.4, "fadeOut": 0.3, "z": 0},
    {"id": "crumbs", "name": "Крошки", "asset": "", "renderMode": "burst3d", "start": 0, "end": 0.5, "particleCount": 12, "z": 1, "phase": "contact"}]}
KNOCK = {"schema": "sample.vfx/1.4", "name": "Knock", "duration": 0.8, "layers": [
    {"id": "flash", "name": "Вспышка", "asset": "flash.webp", "start": 0.1, "end": 0.3, "blend": "additive", "phase": "contact"},
    {"id": "stain", "name": "Пятно", "asset": "", "renderMode": "surface3d", "start": 0.1, "end": 0.8, "phase": "residue"}]}


def picture(size, colour, kind="PNG") -> bytes:
    """A soft round spot of one colour on a clear ground."""
    from PIL import Image, ImageDraw, ImageFilter

    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse([size[0] // 6, size[1] // 6, size[0] * 5 // 6, size[1] * 5 // 6], fill=255)
    spot, out = Image.new("RGBA", size, (*colour, 0)), io.BytesIO()
    spot.putalpha(mask.filter(ImageFilter.GaussianBlur(min(size) / 12)))
    spot.save(out, format=kind, **({"lossless": True} if kind == "WEBP" else {}))
    return out.getvalue()


def bundle_bytes(effect=None) -> bytes:
    """A bundle as the engine of such a project has them."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as pack:
        pack.writestr("bundle.json", json.dumps({"schema": "sample.vfx.unity-bundle/1.0", "projectFile": "project.vfx.json"}))
        pack.writestr("project.vfx.json", json.dumps(effect or DUST))
    return out.getvalue()


def project_files() -> dict:
    recipes = {"schema": "sample.vfx-recipes/1.0", "actions": {"knock": "Стук"}, "materials": {"oak": "Дуб"},
               "recipes": [{"id": "Knock", "title": "Стук в дверь", "description": "Вспышка и след на двери.", "action": "knock", "materials": ["oak"], "previewTime": 0.2,
                            "preview": {"surfaceLayers": ["stain"]}, "project": KNOCK}]}
    return {"AGENTS.md": b"Rules.\n", f"{HOME}/projects/StepDust.vfx.json": json.dumps(DUST, ensure_ascii=False).encode(), f"{HOME}/recipes.json": json.dumps(recipes, ensure_ascii=False).encode(),
            f"{HOME}/assets/dust/puff_01.png": picture((64, 64), (200, 190, 170)), f"{HOME}/assets/flash.webp": picture((96, 64), (255, 220, 90), "WEBP"), f"{HOME}/assets/star_gold.png": picture((32, 32), (255, 210, 60)),
            "engine/Imported/StepDust.samplevfx": bundle_bytes()}
