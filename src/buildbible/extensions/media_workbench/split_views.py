"""Three views of a character in one picture (a turnaround) → front, side and back on one 3:4 canvas.

A generator sometimes draws the three technical views of a character in one image. Two cuts are found in the
empty columns between the figures (the owner may move them), or each view is outlined by a polygon. Every figure
is put on a shared vertical 3:4 canvas without rescaling and on one floor line, so the profile of a 3D model made
from them does not «swell» against the front.

Background: with real transparency (channel A) the figures are found by it and the canvas is transparent.
Without it the background colour comes from the corners and fills the canvas; such views are not transparent
(``alpha`` is false in the report), which the owner sees.

Ported from the game project's studio on 2026-12-19 (V-116); there it cut a card's turnaround picture.
"""
from __future__ import annotations

import io
import math

from PIL import Image, ImageChops, ImageDraw

VIEWS = ("front", "side", "back")
MARGIN = 0.08  # free margin around the figures on the canvas


def _mask(image: Image.Image) -> tuple[Image.Image, bool, tuple]:
    """Foreground as a 1-bit image, plus whether the source had real transparency and the background colour."""
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    lo, _ = alpha.getextrema()
    if lo < 250:  # есть настоящая прозрачная область
        return alpha.point(lambda a: 255 if a > 24 else 0, "L"), True, (0, 0, 0, 0)
    rgb = rgba.convert("RGB")
    w, h = rgb.size
    corners = [rgb.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))  # устойчиво к одному «грязному» углу
    diff = Image.new("RGB", rgb.size, bg)
    delta = ImageChops.difference(rgb, diff).convert("L")
    return delta.point(lambda d: 255 if d > 28 else 0, "L"), False, bg + (255,)


def _columns(mask: Image.Image) -> list[int]:
    w = mask.size[0]
    # Сумма по колонке через уменьшение до одной строки: быстро и без numpy.
    row = mask.resize((w, 1), Image.Resampling.BOX)
    return [row.getpixel((x, 0)) for x in range(w)]


def detect(image: Image.Image) -> dict:
    """Two cut positions between the three figures; falls back to thirds when gaps are not found."""
    mask, alpha, _ = _mask(image)
    w, h = mask.size
    cols = _columns(mask)
    busy = [c > 1 for c in cols]  # >~0,4% высоты занято — колонка с фигурой
    gaps, x = [], 0
    while x < w:
        if not busy[x]:
            start = x
            while x < w and not busy[x]:
                x += 1
            if start > 0 and x < w:  # только внутренние промежутки, не поля по краям
                gaps.append((x - start, start, x))
        else:
            x += 1
    gaps.sort(reverse=True)
    auto = len(gaps) >= 2 and gaps[1][0] >= max(4, w // 200)
    if auto:
        cuts = sorted((g[1] + g[2]) // 2 for g in gaps[:2])
    else:
        cuts = [w // 3, 2 * w // 3]
    return {"width": w, "height": h, "alpha": alpha, "cuts": cuts, "auto": auto}


VIEW_TITLES = {"front": "Фас", "side": "Профиль", "back": "Спина"}
MAX_POINTS = 4000


def _clean_regions(regions, w: int, h: int) -> dict:
    """Validated polygons per view, clamped into the image."""
    if not isinstance(regions, dict) or set(regions) != set(VIEWS):
        raise ValueError("Нужны три области: front, side, back")
    out = {}
    for name in VIEWS:
        points = regions[name]
        if not isinstance(points, (list, tuple)) or not 3 <= len(points) <= MAX_POINTS:
            raise ValueError(f"Область «{VIEW_TITLES[name]}»: нужно от 3 до {MAX_POINTS} точек")
        clean = []
        for pt in points:
            if (not isinstance(pt, (list, tuple)) or len(pt) != 2
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in pt)):
                raise ValueError(f"Область «{VIEW_TITLES[name]}»: точка должна быть парой чисел [x, y]")
            clean.append((min(max(float(pt[0]), 0.0), float(w)), min(max(float(pt[1]), 0.0), float(h))))
        out[name] = clean
    return out


def split(image: Image.Image, cuts=None, regions=None) -> tuple[dict[str, Image.Image], dict]:
    """Three images on one 3:4 canvas with a shared scale and floor line.

    Область каждого вида задаётся либо двумя вертикальными разрезами (cuts), либо тремя
    многоугольниками в пикселях исходника (regions: прямоугольник или лассо). Одно из двух."""
    w, h = image.size
    if (cuts is None) == (regions is None):
        raise ValueError("Укажите либо два разреза, либо три области — не оба сразу")
    masks = []  # маска области каждого вида на весь размер картинки
    if cuts is not None:
        if (not isinstance(cuts, (list, tuple)) or len(cuts) != 2
                or not all(isinstance(c, int) for c in cuts) or not 0 < cuts[0] < cuts[1] < w):
            raise ValueError("Нужны два разреза по ширине картинки: 0 < первый < второй < ширина")
        for left, right in ((0, cuts[0]), (cuts[0], cuts[1]), (cuts[1], w)):
            m = Image.new("L", (w, h), 0)
            m.paste(255, (left, 0, right, h))  # полуинтервал [left, right), как раньше
            masks.append(m)
    else:
        for points in _clean_regions(regions, w, h).values():
            m = Image.new("L", (w, h), 0)
            ImageDraw.Draw(m).polygon(points, fill=255)
            masks.append(m)
    mask, alpha, bg = _mask(image)
    rgba = image.convert("RGBA")
    own = [ImageChops.multiply(mask, m) for m in masks]  # фигура × область: соседи не попадают
    boxes = []
    for name, fig in zip(VIEWS, own):
        box = fig.getbbox()
        if not box:
            raise ValueError(f"В области «{VIEW_TITLES[name]}» нет фигуры — выделите её заново" if regions is not None
                             else "В одной из трёх частей нет фигуры — сдвиньте разрезы")
        boxes.append(box)
    # Разрезы: виды стоят в ряд, высоты берутся как в исходнике. Области могут лежать где угодно
    # (например, вид сзади под остальными) — каждую фигуру опускаем низом на общую линию стоп.
    lift = [0] * 3 if regions is None else [max(b[3] for b in boxes) - b[3] for b in boxes]
    top = min(b[1] + d for b, d in zip(boxes, lift))
    floor = max(b[3] + d for b, d in zip(boxes, lift))
    widest = max(b[2] - b[0] for b in boxes)
    content_h = floor - top
    canvas_h = round(content_h / (1 - 2 * MARGIN))
    canvas_w = max(round(widest / (1 - 2 * MARGIN)), round(canvas_h * 3 / 4))
    canvas_h = max(canvas_h, round(canvas_w * 4 / 3))
    pad_top = round((canvas_h - content_h) / 2)
    out = {}
    for name, box, fig, region, d in zip(VIEWS, boxes, own, masks, lift):
        canvas = Image.new("RGBA", (canvas_w, canvas_h), bg)
        if alpha:
            # Отрезаем соседей: остаётся только фигура этой области.
            rows = (box[0], top - d, box[2], floor - d)  # за краем исходника crop даёт прозрачность
            figure = rgba.crop(rows)
            figure.putalpha(Image.composite(figure.getchannel("A"), Image.new("L", figure.size, 0), fig.crop(rows)))
            canvas.alpha_composite(figure, (round((canvas_w - figure.width) / 2), pad_top))
        else:
            # Без прозрачности переносится вся область с её собственным фоном — без швов вокруг фигуры,
            # но через маску области: соседняя фигура внутрь лассо не попадает.
            rl, rt, rr, rb = region.getbbox()
            dx = round(canvas_w / 2 - ((box[0] + box[2]) / 2 - rl))
            # paste допускает отрицательный сдвиг
            canvas.paste(rgba.crop((rl, rt, rr, rb)), (dx, pad_top - top + rt + d), region.crop((rl, rt, rr, rb)))
        out[name] = canvas
    return out, {"canvas": [canvas_w, canvas_h], "alpha": alpha, "boxes": boxes, "floor": pad_top + content_h}


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()
