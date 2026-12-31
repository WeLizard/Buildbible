"""A place on a picture that a person pointed at (``web/spots.js``): its words for an agent and its picture as a file.

Shared by everything that takes such marks: the answer to a task here, remarks of tools' boards.
"""
from __future__ import annotations

import base64
import binascii
from typing import Any, List, Sequence

PICTURE_BYTES = 900_000
HEAD = "data:image/jpeg;base64,"


def place(line: Sequence[Sequence[float]]) -> str:
    """Where on the picture the stroke lies, in shares of it."""
    xs, ys = [p[0] for p in line], [p[1] for p in line]

    def percent(a: float, b: float) -> str:
        return f"{a * 100:.0f}" if b - a < 0.01 else f"{a * 100:.0f}–{b * 100:.0f}"

    return f"{percent(min(xs), max(xs))} % слева, {percent(min(ys), max(ys))} % сверху"


def stroke(raw: Any, most: int = 64) -> List[List[float]]:
    """A stroke as the page sends it: points in shares of the picture."""
    if not isinstance(raw, list) or not 0 < len(raw) <= most:
        raise ValueError("Метка на картинке описана неверно")
    out = []
    for point in raw:
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in point)):
            raise ValueError("Метка на картинке описана неверно")
        out.append([float(point[0]), float(point[1])])
    return out


def jpeg(raw: Any, limit: int = PICTURE_BYTES) -> bytes:
    """A JPEG sent as a data URL."""
    if not isinstance(raw, str) or not raw.startswith(HEAD):
        raise ValueError("Картинка к замечанию должна быть в формате JPEG")
    if len(raw) > limit * 4 // 3 + len(HEAD) + 4:
        raise ValueError("Картинка к замечанию слишком большая")
    try:
        data = base64.b64decode(raw[len(HEAD):], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Картинка к замечанию повреждена") from None
    if data[:3] != b"\xff\xd8\xff":
        raise ValueError("Картинка к замечанию повреждена")
    return data
