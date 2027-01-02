"""A picture enlarged by a model of ComfyUI: what goes in is prepared, what comes out is cut back (V-170).

An engine whose body has ``enlarge`` takes a picture and gives the same picture with more pixels: ``by`` — how many
times its model enlarges, ``pixels`` — the largest input, ``wrap`` — how many pixels of the opposite side are laid
around a picture that repeats, so the model sees what lies across the border and the seam stays closed. A larger picture
goes in parts: each sees a strip of its neighbours, and the strip is cut off, so no border shows. A see-through
picture is enlarged without its holes; they come back from the picture itself.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Tuple

MAX_SIDE = 8192
STRIP = 48   # pixels of the neighbours a part sees: farther than that a model of enlarging hardly looks


def _spans(length: int, step: int) -> List[Tuple[int, int]]:
    """A side cut into equal spans no longer than ``step``."""
    count = math.ceil(length / step)
    return [(length * i // count, length * (i + 1) // count) for i in range(count)]


def prepare(source: Path, rule: Dict[str, Any], params: Dict[str, Any], folder: Path) -> Tuple[List[Path], Dict[str, Any]]:
    """The files for the model and what is needed to put its answers together."""
    import numpy as np
    from PIL import Image

    from ..picture_cutout.files import read

    picture, alpha, icc = read(source)
    w, h = picture.size
    by, asked = int(rule.get("by", 4)), str(params.get("times") or "").split()[:1]
    times = int(asked[0]) if asked and asked[0].isdigit() else by if max(w, h) * by <= MAX_SIDE else 2   # not a number: as many as fit
    most = int(rule.get("pixels", 4_194_304))
    if max(w, h) * times > MAX_SIDE:
        raise ValueError(f"Картинка {w}×{h} уже большая: в {times} раза — до {MAX_SIDE // times} пикселей по длинной стороне")
    pad = min(int(rule.get("wrap", 32)), w, h) if params.get("seamless") else 0
    if pad:
        picture = Image.fromarray(np.pad(np.asarray(picture), ((pad, pad), (pad, pad), (0, 0)), mode="wrap"))
    wide, high = picture.size
    step = max(64, math.isqrt(most) - 2 * STRIP)
    parts = [(0, 0, wide, high)] if wide * high <= most else [(left, top, right, bottom) for top, bottom in _spans(high, step) for left, right in _spans(wide, step)]
    sent = []
    for i, (left, top, right, bottom) in enumerate(parts):
        sent.append(folder / f".sent-{i}.png")
        picture.crop(_seen(left, top, right, bottom, wide, high)).save(sent[-1], compress_level=1)
    return sent, {"width": w, "height": h, "by": by, "times": times, "pad": pad, "alpha": alpha, "icc": icc, "parts": parts}


def _seen(left: int, top: int, right: int, bottom: int, wide: int, high: int) -> Tuple[int, int, int, int]:
    return max(0, left - STRIP), max(0, top - STRIP), min(wide, right + STRIP), min(high, bottom + STRIP)


def finish(made: List[Path], plan: Dict[str, Any], out: Path, output: str) -> Tuple[Dict[str, Path], Dict[str, Any]]:
    """The enlarged picture of what ComfyUI gave: without the strips and the borders laid around it, in the size asked for."""
    from PIL import Image

    by, times, pad = plan["by"], plan["times"], plan["pad"]
    wide, high = plan["width"] + 2 * pad, plan["height"] + 2 * pad
    whole = Image.new("RGB", (wide * times, high * times))
    for file, (left, top, right, bottom) in zip(made, plan["parts"]):
        x0, y0, x1, y1 = _seen(left, top, right, bottom, wide, high)
        with Image.open(file) as opened:
            part = opened.convert("RGB")
        if part.size != ((x1 - x0) * by, (y1 - y0) * by):
            raise ValueError(f"Модель увеличила картинку не в {by} раза: вышло {part.width}×{part.height}, ждали {(x1 - x0) * by}×{(y1 - y0) * by}. Выберите в настройках модель ×{by}.")
        box = ((left - x0) * by, (top - y0) * by, (right - x0) * by, (bottom - y0) * by)
        size = ((right - left) * times, (bottom - top) * times)
        whole.paste(part.crop(box) if times == by else part.resize(size, Image.Resampling.BOX, box=box), (left * times, top * times))
    size = (plan["width"] * times, plan["height"] * times)
    if pad:
        whole = whole.crop((pad * times, pad * times, pad * times + size[0], pad * times + size[1]))
    if plan["alpha"] is not None:
        whole.putalpha(plan["alpha"].resize(size, Image.Resampling.BICUBIC))
    target = out / f"{output}.png"
    whole.save(target, icc_profile=plan["icc"])
    return {output: target}, {"from": [plan["width"], plan["height"]], "width": size[0], "height": size[1], "seamless": bool(pad)}
