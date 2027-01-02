"""A thing cut out of its background: what goes to the model that finds it, and the picture with its mask made of the answer.

``prepare`` and ``finish`` serve an engine whose body has ``cutout`` (comfy_workflow/executor.py): ``side`` — the longest side it is given,
``exact`` — the side its model works with, so a larger picture gives the edge back. ``even_run`` is the engine without a model (even.py).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

MAX_SIDE = 8192
NOTHING = "Предмет на картинке не нашёлся: попробуйте другой способ."
NO_GROUND = "По краю картинка уже прозрачная: убирать нечего."


def opened(source: Path) -> Tuple[Any, Any, Any]:
    """A picture as people see it: its colours on white, its own transparency (or None) and its profile of colours."""
    from PIL import Image

    from .files import read

    with Image.open(source) as file:
        if max(file.size) > MAX_SIDE:
            raise ValueError(f"Картинка {file.width}×{file.height} слишком большая: можно до {MAX_SIDE} пикселей по длинной стороне")
    picture, own, icc = read(source)
    if own is not None:
        picture = Image.composite(picture, Image.new("RGB", picture.size, "white"), own)
    return picture, own, icc


def prepare(source: Path, rule: Dict[str, Any], params: Dict[str, Any], folder: Path) -> Tuple[List[Path], Dict[str, Any]]:
    from PIL import Image

    picture, _own, _icc = opened(source)
    sent = folder / ".sent.png"
    small = picture.copy()
    small.thumbnail((int(rule.get("side", 2048)),) * 2, Image.Resampling.LANCZOS)
    small.save(sent, compress_level=1)
    return [sent], {"source": source, "exact": int(rule.get("exact", 1024))}


def finish(made: List[Path], plan: Dict[str, Any], out: Path, output: str) -> Tuple[Dict[str, Path], Dict[str, Any]]:
    import numpy as np
    from PIL import Image

    from . import edges

    picture, own, icc = opened(plan["source"])
    with Image.open(made[0]) as file:
        mask = np.asarray(file.convert("L"), np.float32) / 255
    colours = np.asarray(picture)
    far = max(picture.size) / min(plan["exact"], max(mask.shape))
    return _put(colours, edges.brought(edges.resized(mask, picture.size), colours, far), own, icc, out, output)


def _put(colours: Any, mask: Any, own: Any, icc: Any, out: Path, output: str) -> Tuple[Dict[str, Path], Dict[str, Any]]:
    """The picture (bytes) without its background and the mask; what was see-through stays so."""
    import numpy as np
    from PIL import Image

    from . import edges

    if own is not None:
        mask = np.minimum(mask, np.asarray(own, np.float32) / 255)
    if float(mask.max()) < .5:
        raise ValueError(NOTHING)
    made = {output: out / f"{output}.png", "mask": out / "mask.png"}
    Image.fromarray(edges.cut(colours, mask)).save(made[output], icc_profile=icc)
    edges.written(mask).save(made["mask"])
    return made, {"width": mask.shape[1], "height": mask.shape[0], "thing": round(float(mask.mean()), 4)}


def even_run(engine: Any, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any], out: Path) -> Dict[str, Path]:
    import numpy as np

    from ...onboarding import jobs
    from . import even

    jobs.report_progress(0.1, "Смотрю, какой фон")
    picture, own, icc = opened(inputs["image"])
    if own is not None:
        seen = np.asarray(own)
        if np.concatenate([seen[0], seen[-1], seen[:, 0], seen[:, -1]]).mean() < 128:
            raise ValueError(NO_GROUND)   # the white it was laid on is not a background: a white rim of a sticker would go with it
    colours = np.asarray(picture)
    mask, uneven = even.mask_of(colours, int(params["spread"]), bool(params["holes"]))
    jobs.report_progress(0.5, "Вырезаю")
    made, told = _put(colours, mask, own, icc, out, "picture")
    jobs.report_progress(1.0, f"Готово: {told['width']}×{told['height']}" + (". Фон неровный: если вырезалось плохо, возьмите нейросеть" if uneven > .1 else ""))
    return made
