"""A thing on an even background cut out without a neural network: the colour of the border is the background, and what is joined to the border
by that colour goes. For drawings, icons and things photographed on white."""
from __future__ import annotations

import math
from typing import Any, Tuple

SIDE = 1400   # the background is followed on a copy no larger than this


def _joined(free: Any) -> Any:
    """Of the places that are ``free``, those one can walk to from the border."""
    import numpy as np

    seen = np.zeros_like(free)
    seen[0], seen[-1], seen[:, 0], seen[:, -1] = free[0], free[-1], free[:, 0], free[:, -1]
    count = -1
    while int(seen.sum()) != count:
        count = int(seen.sum())
        for axis in (0, 1):
            for back in (False, True):
                a, f = (np.flip(seen, axis), np.flip(free, axis)) if back else (seen, free)
                # along a line the walk goes on until the first place that is not free: the last seen place against the last wall
                n = np.arange(1, a.shape[axis] + 1).reshape((-1, 1) if axis == 0 else (1, -1))
                met, wall = np.maximum.accumulate(np.where(a, n, 0), axis=axis), np.maximum.accumulate(np.where(f, 0, n), axis=axis)
                a = f & (met > wall)
                seen = seen | (np.flip(a, axis) if back else a)
    return seen


def mask_of(picture: Any, spread: int, holes: bool) -> Tuple[Any, float]:
    """The mask of the thing on a picture (bytes) and how uneven the background is (0 — one colour; above 0.1 it is not even). ``spread`` — how much the
    colour of the background may differ, in per cent; ``holes`` — the same colour goes inside of the thing too."""
    import numpy as np

    from .edges import bands, box, resized, shares

    h, w = picture.shape[:2]
    scale = min(1.0, SIDE / max(w, h))
    small = resized(picture, (max(1, round(w * scale)), max(1, round(h * scale))))
    rim = np.concatenate([small[0], small[-1], small[:, 0], small[:, -1]])
    ground = np.median(rim, axis=0)
    uneven, limit = float(np.median(np.abs(rim - ground).max(axis=1))), spread / 100
    even = np.abs(small - ground).max(axis=2) < limit
    gone = resized((even if holes else _joined(even)).astype(np.float32), (w, h)) > .5
    # A pixel of the edge belongs to both: how much of it is the thing is told by where its colour stands between the background and the thing beside it
    r = 1 + math.ceil(1 / scale)
    mask = np.empty((h, w), np.float32)
    for rows, look, at in bands(h, 3 * r + 4):
        away, colours = gone[look], shares(picture[look])
        near = box(away.astype(np.float32), r)
        edge = (near > 1e-5) & (near < 1 - 1e-5)
        sure = (~away & ~edge).astype(np.float32)
        share = box(sure, 2 * r + 2)
        thing = box(colours * sure[..., None], 2 * r + 2) / np.maximum(share, 1e-4)[..., None] - ground
        seen, size = colours - ground, (thing * thing).sum(axis=2)
        told = np.where((share > .01) & (size > .006), (seen * thing).sum(axis=2) / np.maximum(size, 1e-4), (np.abs(seen).max(axis=2) - limit / 2) / max(.02, limit))
        mask[rows] = np.where(edge, np.clip(told, 0, 1), np.where(away, 0, 1))[at]
    return mask, uneven
