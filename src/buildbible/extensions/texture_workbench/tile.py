"""A seamless tile cut from a picture: crop, size, quarter turns and mirrors, colour, joined edges, a repeat preview.

The same steps and formulas as the canvas editor of the game project's studio (``texture-kernel.js``), so a tile
made here matches one made there: the crop is scaled to the tile size, mirrored, then turned by quarters; colour
is saturation around the luminance, then brightness and contrast around the middle grey; the edges are joined
symmetrically — each pair of pixels at the same distance from opposite borders meets at their average on the
border, fading out with smoothstep over ``blend`` per cent of the side, in premultiplied colour so alpha is kept.
Ported on 2026-12-19 (V-116).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

MAX_SIDE = 8192
PREVIEW_SIDE = 4096
MAX_PIXELS = 16_777_216


@dataclass(frozen=True)
class TileSettings:
    x: int = 0
    y: int = 0
    crop_width: int = 0    # 0 — to the right border of the picture
    crop_height: int = 0   # 0 — to the bottom border
    width: int = 0         # 0 — the crop's own size (turned when the turn is odd)
    height: int = 0
    rotation: int = 0      # quarter turns clockwise, 0..3
    flip_x: bool = False
    flip_y: bool = False
    brightness: int = 100  # per cent
    contrast: int = 100
    saturation: int = 100
    seam_x: bool = True    # join the left and right edges
    seam_y: bool = True    # join the top and bottom edges
    blend: int = 12        # per cent of the side over which the edges are joined
    nearest: bool = False  # pixel art: no smoothing when scaling


def _crop_box(source: Image.Image, s: TileSettings) -> tuple:
    cw = s.crop_width or source.width - s.x
    ch = s.crop_height or source.height - s.y
    if s.x < 0 or s.y < 0 or cw < 1 or ch < 1 or s.x + cw > source.width or s.y + ch > source.height:
        raise ValueError(f"Кадр выходит за границы картинки {source.width}×{source.height}")
    return s.x, s.y, s.x + cw, s.y + ch


def _size(box: tuple, s: TileSettings) -> tuple:
    cw, ch = box[2] - box[0], box[3] - box[1]
    if s.rotation % 2:
        cw, ch = ch, cw
    w, h = s.width or cw, s.height or ch
    if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
        raise ValueError("Плитка ограничена 16 Мп и 8192 пикселями по стороне")
    return w, h


def join_edges(rgba: np.ndarray, axis: str, percent: int) -> None:
    """Join opposite edges in place (``rgba`` float32 H×W×4, 0..255)."""
    horizontal = axis == "x"
    length = rgba.shape[1] if horizontal else rgba.shape[0]
    band = max(2, min(length // 2, round(length * percent / 100)))
    if length < 2:
        return
    for i in range(band):
        t = i / (band - 1)
        weight = (1 - t * t * (3 - 2 * t)) * 0.5
        a = rgba[:, i] if horizontal else rgba[i, :]
        b = rgba[:, length - 1 - i] if horizontal else rgba[length - 1 - i, :]
        aa, ab = a[:, 3:4] / 255.0, b[:, 3:4] / 255.0
        na, nb = aa * (1 - weight) + ab * weight, ab * (1 - weight) + aa * weight
        va, vb = a[:, :3] * aa, b[:, :3] * ab
        with np.errstate(divide="ignore", invalid="ignore"):
            new_a = np.where(na > 0, (va * (1 - weight) + vb * weight) / na, 0.0)
            new_b = np.where(nb > 0, (vb * (1 - weight) + va * weight) / nb, 0.0)
        a[:, :3], b[:, :3] = new_a, new_b
        a[:, 3:4], b[:, 3:4] = na * 255.0, nb * 255.0


def render_tile(source: Image.Image, s: TileSettings) -> Image.Image:
    box = _crop_box(source, s)
    w, h = _size(box, s)
    odd = s.rotation % 2
    resample = Image.Resampling.NEAREST if s.nearest else Image.Resampling.LANCZOS
    picture = source.convert("RGBA").crop(box).resize((h, w) if odd else (w, h), resample)
    if s.flip_x:
        picture = picture.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if s.flip_y:
        picture = picture.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    turns = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}
    if s.rotation % 4:
        picture = picture.transpose(turns[s.rotation % 4])  # ROTATE_270 is a quarter turn clockwise
    rgba = np.asarray(picture, dtype=np.float32).copy()
    rgb = rgba[..., :3]
    gray = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])[..., None]
    rgb[:] = ((gray + (rgb - gray) * (s.saturation / 100)) * (s.brightness / 100) - 127.5) * (s.contrast / 100) + 127.5
    np.clip(rgba, 0, 255, out=rgba)
    if s.seam_x:
        join_edges(rgba, "x", s.blend)
    if s.seam_y:
        join_edges(rgba, "y", s.blend)
    return Image.fromarray(np.rint(rgba).astype(np.uint8), "RGBA")


def repeat(tile: Image.Image, columns: int, rows: int, max_side: int = PREVIEW_SIDE, nearest: bool = False) -> Image.Image:
    """The tile laid ``columns`` × ``rows`` times: seams and repeating spots show at once. The picture is for the
    eyes, so a large tile is made smaller to keep the whole repeat within ``max_side`` pixels."""
    scale = min(1.0, max_side / (tile.width * columns), max_side / (tile.height * rows))
    if scale < 1.0:
        size = (max(1, int(tile.width * scale)), max(1, int(tile.height * scale)))
        tile = tile.resize(size, Image.Resampling.NEAREST if nearest else Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (tile.width * columns, tile.height * rows))
    for row in range(rows):
        for column in range(columns):
            out.paste(tile, (column * tile.width, row * tile.height))
    return out


def canvas(tile: Image.Image, columns: int, rows: int) -> Image.Image:
    """One picture of many tiles in their full size."""
    w, h = tile.width * columns, tile.height * rows
    if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
        raise ValueError("Полотно ограничено 16 Мп и 8192 пикселями по стороне")
    out = Image.new(tile.mode, (w, h))
    for y in range(rows):
        for x in range(columns):
            out.paste(tile, (x * tile.width, y * tile.height))
    return out


def seam_step(tile: Image.Image) -> dict:
    """How much the colour jumps across the borders when the tile repeats, against inside the tile (0 is ideal).

    ``inside`` is the mean jump between neighbouring pixels; ``usual`` is the jump of the sharpest lines the picture
    has of itself (99th percentile of the jump per line), so a plank joint or a groove on the border is not a seam."""
    a = np.asarray(tile.convert("RGB"), dtype=np.float32)
    out = {}
    for name, axis in (("x", 1), ("y", 0)):
        lines = np.abs(np.diff(a, axis=axis)).mean(axis=(0, 2) if axis == 1 else (1, 2)) if a.shape[axis] > 1 else np.zeros(1)
        border = a[:, 0] - a[:, -1] if axis == 1 else a[0, :] - a[-1, :]
        out[f"across_{name}"] = round(float(np.abs(border).mean()), 2)
        out[f"inside_{name}"] = round(float(lines.mean()), 2)
        out[f"usual_{name}"] = round(float(np.percentile(lines, 99)), 2)
    return out


SEAM_JUMP = 1.5  # a border jumping more than this many mean jumps, and more than the picture's own sharp lines, shows


def seam_visible(seams: dict) -> bool:
    return any(seams[f"across_{n}"] > max(SEAM_JUMP * seams[f"inside_{n}"], seams[f"usual_{n}"], 0.5) for n in "xy")


def seam_seen(tile: Image.Image) -> bool:
    """The seam of the tile laid in a row, judged at full size and on a small copy: a photo hides a seam of shapes
    in its fine detail, the small copy shows it."""
    small = tile.convert("RGB")
    small.thumbnail((256, 256), Image.Resampling.BOX)
    return seam_visible(seam_step(tile)) or seam_visible(seam_step(small))
