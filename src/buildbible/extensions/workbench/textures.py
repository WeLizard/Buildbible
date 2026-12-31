"""«Текстуры»: one texture workbench — the project's library of flat textures, a seamless tile, edits by a mask.

The owner asked for one texture tool instead of several (14–15.11.2026, stub «Текстуры»); the game project's
studio had a tile cutter and a library of flat textures (ported 2026-12-19, V-116). Here they sit together with the
mask operations of ``texture.py``:

* the page (``texture_workbench/ui``) shows the library: pictures of the project's texture folders, what surface
  each fits, the size of one repeat in metres, seamless or not; a picture repeated 3×3 shows its seams;
* «Бесшовная плитка» (``texture-tile``) cuts a tile from a picture and joins its edges; new files (``derives``);
* «Комплект материала» (``texture-material``) counts the other maps of a material from its colour, or takes the ones
  that are given (``texture_workbench/maps.py``);
* «Заливка / Размытие / Вставка по маске» and «Правка по маске моделью» come from ``texture.py``.

The library reads the project and writes its signatures into the companion only (``texture_workbench/library.py``);
finished tiles and materials stay there too, version after version (``texture_workbench/own.py``).
"""
from __future__ import annotations

import dataclasses
import importlib.util
import json
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs
from .folders import GUIDES, project_folders

TOOL = "textures"
TILE = "texture-tile"
MATERIAL = "texture-material"
UPSCALE = "picture-upscale"  # a slot of engines (comfy_workflow/pack)
GIVEN = ("normal", "roughness", "ao", "metallic", "height", "emissive", "orm")  # maps a person may bring instead of the counted ones
MASK_OPERATIONS = ["texture-fill", "texture-blur", "texture-patch", "texture-model-edit"]
UI_DIR = Path(__file__).resolve().parents[1] / "texture_workbench" / "ui"

_STATE: Optional[Path] = None


class TileParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    x: int = Field(default=0, ge=0, le=32768, title="Кадр: левый край, px")
    y: int = Field(default=0, ge=0, le=32768, title="Кадр: верхний край, px")
    crop_width: int = Field(default=0, ge=0, le=32768, title="Ширина кадра, px", description="0 — до правого края картинки")
    crop_height: int = Field(default=0, ge=0, le=32768, title="Высота кадра, px", description="0 — до нижнего края")
    width: int = Field(default=0, ge=0, le=4096, title="Ширина плитки, px", description="0 — как у кадра")
    height: int = Field(default=0, ge=0, le=4096, title="Высота плитки, px", description="0 — как у кадра")
    rotation: int = Field(default=0, ge=0, le=3, title="Поворот, четверти по часовой")
    flip_x: bool = Field(default=False, title="Отразить по горизонтали")
    flip_y: bool = Field(default=False, title="Отразить по вертикали")
    brightness: int = Field(default=100, ge=0, le=200, title="Яркость, %")
    contrast: int = Field(default=100, ge=0, le=200, title="Контраст, %")
    saturation: int = Field(default=100, ge=0, le=200, title="Насыщенность, %")
    seam_x: bool = Field(default=True, title="Свести левый и правый края")
    seam_y: bool = Field(default=True, title="Свести верхний и нижний края")
    blend: int = Field(default=12, ge=1, le=40, title="Полоса сведения, % стороны")
    nearest: bool = Field(default=False, title="Без сглаживания (пиксель-арт)")
    columns: int = Field(default=1, ge=1, le=16, title="Полотно: плиток в ряду", description="1 — одна плитка")
    rows: int = Field(default=1, ge=1, le=16, title="Полотно: рядов")
    repeat: int = Field(default=3, ge=1, le=8, title="Повтор для проверки швов", description="плиток в ряду и столбце")


class MaterialParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    high: Literal["auto", "light", "dark"] = Field(default="auto", title="Что выше", description="у кирпича со светлым швом выше тёмное",
                                                   json_schema_extra={"enum_titles": {"auto": "Понять по картинке", "light": "Светлое", "dark": "Тёмное"}})
    detail: int = Field(default=50, ge=0, le=100, title="Мелкие детали, %")
    relief: int = Field(default=100, ge=0, le=400, title="Сила рельефа, %")
    shading: int = Field(default=60, ge=0, le=100, title="Затенение впадин, %")
    roughness: int = Field(default=65, ge=0, le=100, title="Шероховатость, %")
    spread: int = Field(default=35, ge=0, le=100, title="Разброс шероховатости, %", description="насколько впадины шершавее выступов")
    metal: int = Field(default=0, ge=0, le=100, title="Металл, %")
    glow: int = Field(default=80, ge=0, le=100, title="Светится всё ярче, %")
    make_glow: bool = Field(default=False, title="Сделать свечение из цвета")
    normal_down: bool = Field(default=False, title="Свой рельеф с зелёным каналом вниз (DirectX)", description="перевернуть его: внутри комплекта зелёный смотрит вверх")
    size_m: float = Field(default=0, ge=0, le=100, title="Ширина повтора, м", description="0 — не измерена")


def _tile(inputs: Dict[str, Path], params: TileParams, out: Path) -> Dict[str, Path]:
    from PIL import Image, ImageOps

    from ..texture_workbench import tile as kernel

    settings = kernel.TileSettings(**params.model_dump(exclude={"repeat", "columns", "rows"}))
    jobs.report_progress(0.1, "Режу и свожу края")
    with Image.open(inputs["image"]) as opened:  # a phone keeps a photo lying down and says how to turn it; the frame is chosen on the turned one
        source = ImageOps.exif_transpose(opened)
        source.load()
        picture = kernel.render_tile(source, settings)
    if params.columns * params.rows > 1:
        picture = kernel.canvas(picture, params.columns, params.rows)
    picture.save(out / "tile.png", optimize=True)
    jobs.report_progress(0.7, "Кладу плитку повтором")
    kernel.repeat(picture, params.repeat, params.repeat, nearest=params.nearest).save(out / "repeat.png", optimize=True)
    seams = kernel.seam_step(picture)
    recipe = {"source": Path(inputs["image"]).name, "settings": params.model_dump(),
              "size": [picture.width, picture.height], "seams": seams}
    verdict = "шов заметен — увеличьте полосу сведения" if kernel.seam_seen(picture) else "шов не виден"
    if settings.seam_x or settings.seam_y:
        # Joining the edges cross-fades two different strips; a picture that already repeats cleanly only gets
        # doubled grain from it, so the owner is told to switch the joining off.
        plain = kernel.render_tile(source, dataclasses.replace(settings, seam_x=False, seam_y=False))
        recipe["seams_without_joining"] = before = kernel.seam_step(plain)
        if not kernel.seam_seen(plain):
            verdict = "картинка и без сведения кладётся без шва: сведение краёв можно выключить, оно даёт двоение"
    recipe["verdict"] = verdict
    (out / "recipe.json").write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    jobs.report_progress(1.0, f"Готово: плитка {picture.width}×{picture.height}, {verdict}")
    return {"tile": out / "tile.png", "repeat": out / "repeat.png", "recipe": out / "recipe.json"}


def _material(inputs: Dict[str, Path], params: MaterialParams, out: Path) -> Dict[str, Path]:
    import numpy as np
    from PIL import Image, ImageOps

    from ..texture_workbench import library, maps
    from ..texture_workbench import tile as kernel

    def opened(name: str, mode: str, size: Any = None) -> "np.ndarray":
        with Image.open(inputs[name]) as source:
            if source.width * source.height > kernel.MAX_PIXELS:
                raise ValueError("Карта больше 16 Мп: уменьшите её в редакторе")
            picture = ImageOps.exif_transpose(source)
            if mode == "L" and picture.mode.startswith("I"):  # sixteen bits of a height: the upper eight
                picture = Image.fromarray((np.asarray(picture, np.float64) / 257).clip(0, 255).astype(np.uint8))
            picture = picture.convert(mode)
        return np.asarray(picture if size in (None, picture.size) else picture.resize(size, Image.Resampling.LANCZOS))

    jobs.report_progress(0.05, "Читаю карты")
    whole = opened("basecolor", "RGBA")
    color, clear = whole[..., :3].copy(), whole[..., 3]
    color[clear == 0] = 0  # what cannot be seen has no colour: a picture may hide anything there, and the page sees nothing either
    size = (color.shape[1], color.shape[0])
    given = {name: opened(name, "RGB" if name in ("normal", "emissive", "orm") else "L", size) for name in GIVEN if name in inputs}
    if "orm" in given:  # three maps in one picture; a map that is given by itself is worth more
        for at, name in enumerate(("ao", "roughness", "metallic")):
            given.setdefault(name, given["orm"][..., at])
        del given["orm"]
    if "normal" in given and params.normal_down:
        given["normal"] = maps.flipped(given["normal"])
    jobs.report_progress(0.25, "Считаю недостающие карты из цвета")
    dark = maps.dark_is_high(color) if params.high == "auto" else params.high == "dark"
    settings = maps.MaterialSettings(dark_is_high=dark, **params.model_dump(exclude={"high", "make_glow", "normal_down", "size_m"}))
    made = maps.make(color, settings, given, params.make_glow)
    files, seams = {}, {}
    for at, name in enumerate(n for n in maps.MAPS if n in made):
        jobs.check_cancelled()
        jobs.report_progress(0.6 + 0.05 * at, "Сохраняю карты и меряю швы")
        picture = Image.fromarray(made[name])
        seams[name] = {**kernel.seam_step(picture), "seen": kernel.seam_seen(picture)}
        if name == "basecolor" and (clear < 255).any():
            picture.putalpha(Image.fromarray(clear))
        files[name] = out / f"{name}.png"
        picture.save(files[name])
    files["orm"] = out / "orm.png"
    Image.fromarray(maps.packed(made)).save(files["orm"])
    told = {"schema": "buildbible.material/1", "size_m": library.sides(params.size_m, *size) if params.size_m else None, "resolution": list(size),
            "maps": {name: files[name].name if name in files else None for name in (*maps.MAPS, "orm")},
            "normal_y": "up", "metal": round(float(made["metallic"].mean()) / 255, 3), "seam": seams,
            "recipe": {"how": "from-colour", "given": sorted(given), "values": {**params.model_dump(), "high": "dark" if dark else "light"}}}
    files["material"] = out / "material.json"
    files["material"].write_text(json.dumps(told, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    bad = [name for name, seam in seams.items() if seam["seen"]]
    jobs.report_progress(1.0, f"Готово: {len(seams)} карт {size[0]}×{size[1]}, " + ("шов заметен" if bad else "шов не виден"))
    return files


def _problem() -> Optional[str]:
    missing = [name for name, module in (("Pillow", "PIL"), ("numpy", "numpy")) if importlib.util.find_spec(module) is None]
    return "Для плитки нужны библиотеки Python: " + ", ".join(missing) if missing else None


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    from ..texture_workbench import library, own

    payload = payload if isinstance(payload, dict) else {}
    product, companion = project_folders(state_dir if state_dir is not None else _STATE, payload.get("project"))
    if name == "library":
        return library.scan(product, companion)
    if name == "sign":
        if payload.get("key"):  # a thing made here is known by its key, a picture of the project by its path
            return own.sign(companion, payload["key"], payload.get("meta"))
        return library.sign(product, companion, payload.get("path"), payload.get("meta"))
    if name == "add":
        return own.add(companion, payload)
    if name == "tile_keep":
        return own.keep_tile(companion, payload, (TILE, UPSCALE, *MASK_OPERATIONS))
    if name == "material_keep":
        return own.keep_material(companion, payload, MATERIAL)
    if name == "forget":
        return own.forget(companion, payload.get("key"))
    if name == "presets":
        return {"presets": own.presets(companion)}
    if name == "preset_save":
        return own.save_preset(companion, payload.get("name"), payload.get("settings"))
    if name == "preset_remove":
        return own.remove_preset(companion, payload.get("name"))
    if name == "roots":
        return library.set_roots(product, companion, payload.get("roots"))
    if name == "take_signatures":
        return library.take_signatures(product, companion, payload.get("file"))
    raise ValueError(f"Неизвестное действие: {name}")


def library_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """For an agent: the signed pictures and what each folder holds; the pictures of a folder when it is named."""
    folder, word = str(asked.get("folder") or "").strip("/"), str(asked.get("q") or "").lower()
    rows = [e for e in answer["entries"] if (not folder or e["folder"] == folder or e["folder"].startswith(folder + "/"))
            and (not word or word in e["path"].lower() or word in str(e["meta"].get("applies_to", "")).lower() + str(e["meta"].get("note", "")).lower())]
    chosen = bool(folder or word)
    held: Dict[str, int] = {}
    for one in answer["entries"]:
        if one["folder"]:
            held[one["folder"]] = held.get(one["folder"], 0) + 1
    return {"counts": answer["counts"], **({} if chosen else {"folders": held}),
            "pictures": [{"path": e["path"], **({"made_here": e["key"]} if e.get("own") else {}), "size": [e["width"], e["height"]],
                          "surfaces": e["surfaces"], "material": e["material"], **({"maps": e["maps"]} if e.get("maps") else {}), **e["meta"]}
                         for e in rows if (chosen or e["signed"] or e.get("own")) and (e["signed"] or not e.get("of"))]}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register(jobs.Operation(
        id=TILE, title="Бесшовная плитка", inputs=["image"], params=TileParams, run=_tile,
        outputs=["tile", "repeat", "recipe"],
        about="Кусок картинки → плитка, которая кладётся без шва: кадр, размер, поворот и отражение, яркость, "
              "контраст и насыщенность, сведение противоположных краёв. Рядом — та же плитка повтором, чтобы "
              "шов и повторяющиеся пятна были видны сразу. Исходная картинка не меняется.",
        labels={"image": "картинка", "tile": "плитка", "repeat": "плитка повтором",
                "recipe": "рецепт: кадр, настройки, оценка шва"},
        roles={"tile": "maps.basecolor", "repeat": "preview"}, derives=True, problem=_problem))
    jobs.register(jobs.Operation(
        id=MATERIAL, title="Комплект материала", inputs=["basecolor"], optional=list(GIVEN), params=MaterialParams, run=_material,
        input_roles={name: (f"maps.{name}",) for name in ("basecolor", *GIVEN)},
        input_formats={name: ("png", "jpg", "jpeg", "webp") for name in ("basecolor", *GIVEN)},
        outputs=["basecolor", "normal", "roughness", "ao", "metallic", "height", "orm", "material"],
        about="Цвет плитки → весь материал: рельеф, шероховатость, затенение, металл, высота и, если нужно, свечение. Карту, "
              "которая уже есть, можно дать свою: она войдёт без изменений (ORM разойдётся на три). Без нейросетей и видеокарты.",
        labels={"basecolor": "цвет", "normal": "рельеф", "roughness": "шероховатость", "ao": "затенение", "metallic": "металл",
                "height": "высота", "emissive": "свечение", "orm": "затенение, шероховатость и металл в одной картинке", "material": "описание материала"},
        roles={**{name: f"maps.{name}" for name in ("basecolor", "normal", "roughness", "ao", "metallic", "height", "emissive")}, "orm": "maps.orm"},
        derives=True, extra_outputs=["emissive"], problem=_problem))
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Текстуры",
        about="Библиотека плоских текстур проекта с подписями (к какой поверхности, повтор в метрах, бесшовная ли), "
              "бесшовная плитка из куска картинки, комплект карт материала, правки по маске.",
        replaces_services=("tile-review",),
        operations=[TILE, MATERIAL, UPSCALE, *MASK_OPERATIONS], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Текстуры", opens=("image",),
        resource_formats=("png", "jpg", "jpeg", "webp", "glb", "gltf", "obj"),
        action_fn=action, kept_actions=("library",), guide=GUIDES / "textures.md",
        agent_actions={
            "library": jobs.AgentAction(
                "подписанные картинки и папки с текстурами. С полем folder или q — все картинки оттуда",
                {"folder": "папка из ответа, необязательно", "q": "слово в пути или подписи, необязательно"},
                narrow="Укажи папку поуже или слово.", view=library_view),
            "sign": jobs.AgentAction(
                "подписать картинку; сама она не меняется",
                {"path": "путь в проекте", "meta": "title (название по-русски), applies_to (поверхность словами), surfaces (список id), material (id), tile_size_m (ширина повтора в метрах), "
                                                   "seamless (true или false), note, source; пустая meta убирает подпись"}),
        }))
    return [TILE, MATERIAL]
