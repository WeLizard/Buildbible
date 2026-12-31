"""Region math for the screenshot overlay. Pure functions; rectangles are (x, y, w, h) in physical pixels."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

Rect = Tuple[int, int, int, int]
MIN_SIDE = 4  # a drag smaller than this is a click, not a region


@dataclass(frozen=True)
class Monitor:
    index: int
    x: int
    y: int
    w: int
    h: int
    scale: float = 1.0  # 1.0 = 100 %, 1.5 = 150 %
    primary: bool = False

    @property
    def rect(self) -> Rect:
        return (self.x, self.y, self.w, self.h)


def normalize_drag(p0: Tuple[float, float], p1: Tuple[float, float]) -> Rect:
    """Any two corners (dragged in any direction) to (x, y, w, h)."""
    x0, x1 = sorted((int(round(p0[0])), int(round(p1[0]))))
    y0, y1 = sorted((int(round(p0[1])), int(round(p1[1]))))
    return (x0, y0, x1 - x0, y1 - y0)


def clamp_rect(rect: Rect, bounds: Rect) -> Rect:
    """Cut a rectangle to the bounds; may come out empty (w or h = 0)."""
    x, y, w, h = rect
    bx, by, bw, bh = bounds
    x0, y0 = max(x, bx), max(y, by)
    x1, y1 = min(x + w, bx + bw), min(y + h, by + bh)
    return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))


def is_region(rect: Rect) -> bool:
    return rect[2] >= MIN_SIDE and rect[3] >= MIN_SIDE


def union(rects: Iterable[Rect]) -> Rect:
    rects = list(rects)
    if not rects:
        return (0, 0, 0, 0)
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    return (x0, y0, x1 - x0, y1 - y0)


def to_image(rect: Rect, origin: Tuple[int, int]) -> Rect:
    """Virtual-desktop coordinates (may be negative on a monitor left of the primary) to coordinates
    in the picture of the whole desktop, whose top-left corner is ``origin``."""
    return (rect[0] - origin[0], rect[1] - origin[1], rect[2], rect[3])


def overlap_area(a: Rect, b: Rect) -> int:
    c = clamp_rect(a, b)
    return c[2] * c[3]


def monitor_for_rect(monitors: Sequence[Monitor], rect: Rect) -> Optional[Monitor]:
    """The monitor that holds most of the rectangle (the one under its centre on a tie)."""
    if not monitors:
        return None
    best = max(monitors, key=lambda m: overlap_area(rect, m.rect))
    if overlap_area(rect, best.rect) > 0:
        return best
    return monitor_at(monitors, (rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)) or monitors[0]


def monitor_at(monitors: Sequence[Monitor], point: Tuple[int, int]) -> Optional[Monitor]:
    for m in monitors:
        if m.x <= point[0] < m.x + m.w and m.y <= point[1] < m.y + m.h:
            return m
    return None


def window_at(windows: Sequence[dict], point: Tuple[int, int]) -> Optional[dict]:
    """First window (``windows`` is in z-order, top first) whose rectangle holds the point."""
    for win in windows:
        x, y, w, h = win["rect"]
        if x <= point[0] < x + w and y <= point[1] < y + h:
            return win
    return None


def fit_scale(size: Tuple[int, int], limit: Tuple[int, int]) -> float:
    """Scale (<= 1) that fits a picture into the limit; the editor shows the picture at this scale
    while the markup keeps coordinates in picture pixels."""
    if size[0] <= 0 or size[1] <= 0:
        return 1.0
    return min(1.0, limit[0] / size[0], limit[1] / size[1])


def display_to_image(point: Tuple[float, float], scale: float) -> Tuple[int, int]:
    return (int(round(point[0] / scale)), int(round(point[1] / scale)))


def clamp_point(point: Tuple[float, float], size: Tuple[int, int]) -> Tuple[int, int]:
    return (min(max(int(point[0]), 0), size[0]), min(max(int(point[1]), 0), size[1]))


def shape_from_drag(tool: str, p0: Tuple[int, int], p1: Tuple[int, int]) -> Optional[dict]:
    """A markup shape (picture pixels) from a drag; None for a click that is too small."""
    if tool == "arrow":
        if abs(p1[0] - p0[0]) + abs(p1[1] - p0[1]) < MIN_SIDE:
            return None
        return {"type": "arrow", "x1": p0[0], "y1": p0[1], "x2": p1[0], "y2": p1[1]}
    x, y, w, h = normalize_drag(p0, p1)
    if w < MIN_SIDE or h < MIN_SIDE:
        return None
    return {"type": tool, "x": x, "y": y, "w": w, "h": h}
