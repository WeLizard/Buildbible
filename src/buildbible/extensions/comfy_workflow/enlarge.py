"""A picture enlarged by a model of ComfyUI: what goes in is prepared, what comes out is cut back (V-170).

An engine whose body has ``enlarge`` takes a picture and gives the same picture with more pixels: ``by`` — how many
times its model enlarges, ``pixels`` — the largest input, ``wrap`` — how many pixels of the opposite side are laid
around a picture that repeats, so the model sees what lies across the border and the seam stays closed. A see-through
picture is enlarged without its holes; they come back from the picture itself.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Tuple

MAX_SIDE = 8192


def prepare(source: Path, rule: Dict[str, Any], params: Dict[str, Any], folder: Path) -> Tuple[Path, Dict[str, Any]]:
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(source) as opened:
        picture = ImageOps.exif_transpose(opened)
        alpha = picture.convert("RGBA").getchannel("A") if "A" in picture.getbands() or "transparency" in picture.info else None
        picture = picture.convert("RGB")
    w, h = picture.size
    by, times = int(rule.get("by", 4)), int(str(params.get("times") or rule.get("by", 4)).split()[0])
    most = int(rule.get("pixels", 4_194_304))
    if w * h > most or max(w, h) * times > MAX_SIDE:
        raise ValueError(f"Картинка {w}×{h} уже большая: увеличиваю до {most // 1_000_000} Мп на входе и {MAX_SIDE} пикселей по стороне на выходе")
    pad = min(int(rule.get("wrap", 32)), w, h) if params.get("seamless") else 0
    if pad:
        picture = Image.fromarray(np.pad(np.asarray(picture), ((pad, pad), (pad, pad), (0, 0)), mode="wrap"))
    sent = folder / ".sent.png"
    picture.save(sent)
    return sent, {"width": w, "height": h, "by": by, "times": times, "pad": pad, "alpha": alpha}


def finish(made: Path, plan: Dict[str, Any]) -> Tuple[int, int]:
    """The enlarged picture over the file ComfyUI gave: without the borders laid around it, in the size asked for."""
    from PIL import Image

    by, pad = plan["by"], plan["pad"]
    whole = ((plan["width"] + 2 * pad) * by, (plan["height"] + 2 * pad) * by)
    with Image.open(made) as opened:
        picture = opened.convert("RGB")
    if picture.size != whole:
        raise ValueError(f"Модель увеличила картинку не в {by} раза: вышло {picture.width}×{picture.height}, ждали {whole[0]}×{whole[1]}. Выберите в настройках модель ×{by}.")
    size = (plan["width"] * plan["times"], plan["height"] * plan["times"])
    box = (pad * by, pad * by, whole[0] - pad * by, whole[1] - pad * by)
    if (box[2] - box[0], box[3] - box[1]) == size:
        picture = picture.crop(box)
    else:
        picture = picture.resize(size, Image.Resampling.BOX, box=box)
    if plan["alpha"] is not None:
        picture.putalpha(plan["alpha"].resize(size, Image.Resampling.BICUBIC))
    picture.save(made)
    return size
