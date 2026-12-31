"""Where the head is on a drawing of a whole figure (V-143).

A head is drawn anew, large, from the drawing of the figure. An engine that is shown the whole figure draws the whole figure again; shown the head
alone, it draws the head."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from . import body as bodies

SIDE = 640          # of the picture the head is looked for in
ODD = 0.07          # how far from the colour of the ground a point of the figure is
CLEAR = 0.08        # of the picture that is see-through: this much is a ground that was taken away, not the round corners of a card
UNDER = 0.22        # of the height of the head: how much is shown under it, so that the neck is seen
AIR = 0.14          # and round it

Box = Tuple[float, float, float, float]


def figure(path: Path) -> np.ndarray:
    """Which points of the picture are of the figure: what is not see-through, or is not like the ground at the edges."""
    import cv2
    from PIL import Image, ImageOps

    try:
        with Image.open(path) as opened:
            picture = ImageOps.exif_transpose(opened).convert("RGBA")
    except Exception as exc:        # a file that is cut short, too large or no picture at all: each has an error of its own
        raise ValueError("картинка не читается, дайте её другим файлом") from exc
    picture.thumbnail((SIDE, SIDE))
    pixels = np.asarray(picture, np.float32) / 255
    clear = pixels[..., 3] < 0.5
    if clear.mean() > CLEAR:
        there = ~clear
    else:
        colour = pixels[..., :3]
        edge = np.concatenate([colour[:3].reshape(-1, 3), colour[:, :3].reshape(-1, 3), colour[:, -3:].reshape(-1, 3)])      # not the floor: a shadow lies there
        there = np.abs(cv2.GaussianBlur(colour, (0, 0), 1.0) - np.median(edge, axis=0)).max(2) > ODD
    many, label, stat, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(there.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), connectivity=8)
    if many < 2:
        return np.zeros(there.shape, bool)
    return label == 1 + int(np.argmax(stat[1:, cv2.CC_STAT_AREA]))


def box(path: Path) -> Optional[Box]:
    """The square round the head, in shares of the picture: left, top, right, bottom. None when no figure with a head is seen: the picture is
    of a head already, or there is too much else on it."""
    import cv2

    there = figure(path)
    high, wide = there.shape
    row, column = np.nonzero(there)
    if len(row) < 0.01 * there.size or len(row) > 0.8 * there.size:
        return None
    top, low = int(row.min()), int(row.max())
    line = bodies.throat(there[top:low])
    if line is None:
        return None
    line += top
    # hands that are held up are beside the head and not of it
    many, label, stat, middle = cv2.connectedComponentsWithStats((there & (np.arange(high)[:, None] < line)).astype(np.uint8), connectivity=8)
    whole = np.median(column)
    one = min((k for k in range(1, many) if stat[k, cv2.CC_STAT_AREA] > 0.2 * stat[1:, cv2.CC_STAT_AREA].max()), key=lambda k: abs(middle[k][0] - whole))
    x, y, w, h = (int(stat[one, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
    half = (0.5 + AIR) * max(w, h * (1 + UNDER))
    across, down = x + w / 2, y + h * (1 + UNDER) / 2
    if half * 2 > 0.95 * min(high, wide):
        return None
    return tuple(round(float(np.clip(v, 0, 1)), 4) for v in ((across - half) / wide, (down - half) / high, (across + half) / wide, (down + half) / high))       # type: ignore[return-value]
