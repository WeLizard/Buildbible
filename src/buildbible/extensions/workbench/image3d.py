"""«Модель по картинке»: the workbench that turns a picture of a character into material for a 3D model (V-116).

The way follows the game Bible's: a picture by description (the slot ``text-to-image`` of the ComfyUI pack,
its engines in ``comfy_workflow/pack``), then three views drawn in one picture are cut into front, side and back
on a shared 3:4 canvas (``media_workbench/split_views.py``). Generators of the model itself join it as the next
steps of the transfer; the model by picture is the slot
``image-to-model`` of ``image_services/pack`` (Tripo, and the owner's ComfyUI schemes through
``comfy_workflow/ui_graph.py``), new textures for such a model by a picture the slot ``model-texture-from-image``. The operation makes new files and changes nothing (``derives``);
it runs in the Studio's own Python and needs Pillow only.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs
from .folders import GUIDES

TOOL = "image-3d"
UI_DIR = Path(__file__).resolve().parents[1] / "image3d_studio" / "ui"
SPLIT = "split-views"
PICTURE = "text-to-image"  # a slot: registered by the ComfyUI pack, engines chosen per job
MODEL = "image-to-model"  # a slot of the image services pack (Tripo) with the owner's ComfyUI schemes as engines
TEXTURES = "model-texture-from-image"  # a slot of the ComfyUI pack: UltraTex textures for a model with one UV


class SplitParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    cuts: str = Field(default="", pattern=r"^$|^[0-9]{1,5},[0-9]{1,5}$", title="Два разреза по ширине, px",
                      description="через запятую, например 512,1024; пусто — найти самой по пустым колонкам")
    regions: str = Field(default="", max_length=200_000, title="Или три области (JSON)",
                         description='{"front": [[x, y], …], "side": […], "back": […]} в пикселях картинки: '
                                     "прямоугольник или лассо, если виды стоят не в ряд")


def _split(inputs: Dict[str, Path], params: SplitParams, out: Path) -> Dict[str, Path]:
    from PIL import Image, ImageOps

    from ..media_workbench import split_views as sv

    if params.cuts and params.regions:
        raise ValueError("Укажите либо два разреза, либо три области — не оба сразу")
    regions = None
    if params.regions:
        try:
            regions = json.loads(params.regions)
        except ValueError:
            raise ValueError("Области — это JSON: {\"front\": [[x, y], …], \"side\": […], \"back\": […]}") from None
    jobs.report_progress(0.1, "Ищу три фигуры")
    with Image.open(inputs["image"]) as image:
        image = ImageOps.exif_transpose(image)  # a photo of a phone lies on its side: it is cut as the person sees it
        found = sv.detect(image)
        if regions is not None:
            cuts, auto = None, False
            views, report = sv.split(image, regions=regions)
        else:
            cuts = [int(v) for v in params.cuts.split(",")] if params.cuts else found["cuts"]
            auto = found["auto"] if not params.cuts else False
            views, report = sv.split(image, cuts)
    jobs.report_progress(0.7, "Сохраняю фас, профиль и спину")
    produced: Dict[str, Path] = {}
    for name, picture in views.items():
        target = out / f"{name}.png"
        target.write_bytes(sv.png_bytes(picture))
        produced[name] = target
    summary = {"cuts": cuts, "auto": auto, "width": found["width"], "height": found["height"],
               "canvas": report["canvas"], "alpha": report["alpha"], "boxes": [list(b) for b in report["boxes"]],
               "floor": report["floor"]}
    (out / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    produced["report"] = out / "report.json"
    how = ("по областям" if regions is not None else "разрезы найдены сами" if auto
           else "разрезы заданы" if params.cuts else "пустых промежутков нет — разрезано на трети, проверьте")
    note = "" if report["alpha"] else "; у картинки нет прозрачности — виды на её фоне"
    jobs.report_progress(1.0, f"Готово: холст {report['canvas'][0]}×{report['canvas'][1]}, {how}{note}")
    return produced


def _problem() -> Optional[str]:
    if importlib.util.find_spec("PIL") is None:
        return "Для разрезки нужна библиотека Python Pillow"
    return None


def configure(state_dir: Optional[Path]) -> List[str]:
    jobs.register(jobs.Operation(
        id=SPLIT, title="Три вида → фас, профиль, спина", inputs=["image"], params=SplitParams, run=_split,
        outputs=["front", "side", "back", "report"],
        about="Картинка, где персонаж нарисован в трёх видах в ряд, режется на фас, профиль и спину. Каждый вид "
              "ложится на общий вертикальный холст 3:4 без изменения масштаба и на одну линию стоп — по таким видам "
              "3D-модель не «раздувается» в профиль. Разрезы находятся сами по пустым колонкам; их можно задать "
              "числами или обвести каждый вид областью.",
        labels={"image": "три вида одной картинкой", "front": "фас", "side": "профиль", "back": "спина",
                "report": "отчёт: разрезы, холст, прозрачность"},
        roles={"front": "view.front", "side": "view.side", "back": "view.back"},
        derives=True, problem=_problem))
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Модель по картинке",
        about="Картинка персонажа → 3D-модель: картинка по описанию (лист трёх видов, фас, концепт), разрезка "
              "трёх видов одной картинкой на фас, профиль и спину на общем холсте, модель по картинке и новые "
              "текстуры для готовой модели по картинке-образцу.",
        operations=[PICTURE, SPLIT, MODEL, TEXTURES], guide=GUIDES / "image-3d.md",
        ui_dir=UI_DIR, ui_title="3D-модель", resource_formats=("png", "jpg", "jpeg", "webp", "glb")))
    return [SPLIT]
