"""The edge of a thing cut out of a picture: a mask brought to the picture, and the colour of what shows through.

A mask is a plane of shares: 1 — the thing, 0 — what is behind it. A picture comes as bytes and is counted in numbers from 0 to 1, by rows.
"""
from __future__ import annotations

from typing import Any, Iterator, Tuple

COARSE = 1536            # the colour of an edge is smooth: it is looked for on a smaller copy
BAND = 512               # rows counted at once: a large picture does not take the memory of the computer


def bands(height: int, margin: int = 0) -> Iterator[Tuple[slice, slice, slice]]:
    """A picture by rows: the rows to make, the rows to look at (``margin`` more on both sides), and where the first lie in the second."""
    for y in range(0, height, BAND):
        end, top = min(height, y + BAND), max(0, y - margin)
        yield slice(y, end), slice(top, min(height, end + margin)), slice(y - top, end - top)


def shares(picture: Any) -> Any:
    import numpy as np

    return picture.astype(np.float32) / 255


def box(a: Any, r: int) -> Any:
    """The mean of the square of ``2r+1`` around every pixel; beyond the border the border goes on."""
    import numpy as np

    if r < 1:
        return a
    for axis in (0, 1):
        pad = [(0, 0)] * a.ndim
        pad[axis] = (r + 1, r)
        total = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
        n = a.shape[axis]
        high, low = np.take(total, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis), np.take(total, np.arange(n), axis=axis)
        a = ((high - low) / (2 * r + 1)).astype(np.float32)
    return a


def resized(a: Any, size: Tuple[int, int], rows: Any = None) -> Any:
    """Planes of bytes, or of numbers from 0 to 1, as numbers in another size (width, height); ``rows`` — only these rows of it."""
    import numpy as np
    from PIL import Image

    whole = 255 if a.dtype == np.uint8 else 1
    if (a.shape[1], a.shape[0]) == tuple(size):
        return (a if rows is None else a[rows]) if whole == 1 else shares(a if rows is None else a[rows])
    first, last = (0, size[1]) if rows is None else (rows.start, rows.stop)
    seen = (0, first * a.shape[0] / size[1], a.shape[1], last * a.shape[0] / size[1])
    planes = a[..., None] if a.ndim == 2 else a
    made = [np.asarray(Image.fromarray(planes[..., i].astype(np.float32)).resize((size[0], last - first), Image.Resampling.BICUBIC, box=seen), np.float32) for i in range(planes.shape[2])]
    return np.clip((made[0] if a.ndim == 2 else np.stack(made, axis=2)) / whole, 0, 1)


def brought(mask: Any, picture: Any, far: float) -> Any:
    """A mask enlarged to its picture follows the edges of the picture again (a guided filter). ``far`` — how many times it was enlarged."""
    import numpy as np

    if far <= 1.05:
        return mask
    r, out = max(2, round(far * 2)), np.empty(mask.shape, np.float32)
    for rows, seen, at in bands(mask.shape[0], 2 * r + 1):
        was = mask[seen]
        grey = (shares(picture[seen]) @ np.array([.299, .587, .114], np.float32)).astype(np.float32)
        mean, level = box(grey, r), box(was, r)
        slope = (box(grey * was, r) - mean * level) / (box(grey * grey, r) - mean * mean + 2e-4)
        found = box(slope, r) * grey + box(level - slope * mean, r)
        # only the edge is looked at anew: inside of the thing and far from it the mask was right
        edge = np.clip(box(((was > .02) & (was < .98)).astype(np.float32), r) * 4, 0, 1)
        out[rows] = np.clip(was + edge * (found - was), 0, 1)[at]
    return out


def _apart(picture: Any, mask: Any) -> Tuple[Any, Any]:
    """The colour of the thing and of what is behind it, each spread over the edge (a fusion of blurred planes, twice: far, then near)."""
    import numpy as np

    a = mask[..., None]
    far = max(4, round(max(mask.shape) / 17))
    fore = back = picture
    for r in (far, 6):
        share = box(mask, r)[..., None]
        near, behind = box(fore * a, r) / (share + 1e-5), box(picture * (1 - a), r) / (1 - share + 1e-5)
        fore, back = np.clip(near + a * (picture - a * near - (1 - a) * behind), 0, 1), behind
    return near, back


def cut(picture: Any, mask: Any) -> Any:
    """Colour and transparency (bytes, four planes): the old background is taken out of the colour of the edge, so there is
    no light or dark rim on a new one."""
    import numpy as np

    h, w = mask.shape
    scale = min(1.0, COARSE / max(w, h))
    small = (max(1, round(w * scale)), max(1, round(h * scale)))
    planes = [np.clip(p, 0, 1) for p in _apart(resized(picture, small), resized(mask, small))]
    out = np.empty((h, w, 4), np.uint8)
    for rows, _seen, _at in bands(h):
        a, seen = mask[rows][..., None], shares(picture[rows])
        near, behind = (resized(p, (w, h), rows) for p in planes)
        told = near + a * (seen - a * near - (1 - a) * behind)
        out[rows, :, :3] = _bytes(np.where(a > .995, seen, told))
        out[rows, :, 3] = _bytes(mask[rows])
    return out


def _bytes(planes: Any) -> Any:
    import numpy as np

    return (np.clip(planes, 0, 1) * 255 + .5).astype(np.uint8)


def written(plane: Any) -> Any:
    """Numbers from 0 to 1 as a picture."""
    from PIL import Image

    return Image.fromarray(_bytes(plane))
