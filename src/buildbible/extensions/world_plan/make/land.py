"""What every maker of places stands on: the ground as squares, lines and outlines, and the ways between them.

A maker is one agreement: rules, a number and what is kept in, a plan out. The same three give the same plan.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_right
from itertools import accumulate
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from ..passage import Sheet, Wave, bits, flood
from ..plan import contains

Point = List[float]
Line = List[Point]
Rows = List[int]


def r2(v: float) -> float:
    return round(v + 0.0, 2)


def rounded(points: Iterable[Sequence[float]]) -> Line:
    return [[r2(p[0]), r2(p[1])] for p in points]


def box(x0: float, z0: float, x1: float, z1: float) -> Line:
    return [[x0, z0], [x1, z0], [x1, z1], [x0, z1]]


def circle(cx: float, cz: float, r: float, n: int = 24, wobble: float = 0.0, dice: Optional[random.Random] = None, squeeze: float = 1.0) -> Line:
    """A ring of points; ``wobble`` - how far it is from a true circle, by slow waves."""
    waves = [(k, dice.uniform(-1, 1) * wobble / k, dice.uniform(0, math.tau)) for k in (2, 3, 4)] if dice and wobble else []
    out = []
    for i in range(n):
        a = math.tau * i / n
        far = r * (1 + sum(h * math.sin(k * a + s) for k, h, s in waves))
        out.append([cx + math.cos(a) * far, cz + math.sin(a) * far * squeeze])
    return out


def rounded_square(cx: float, cz: float, r: float, corner: float = 0.35) -> Line:
    out = []
    for sx, sz, a0 in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for k in range(5):
            a = math.radians(a0 + 22.5 * k)
            out.append([cx + sx * r * (1 - corner) + math.cos(a) * r * corner, cz + sz * r * (1 - corner) + math.sin(a) * r * corner])
    return out


def smooth(points: Line, times: int = 2) -> Line:
    """Corners cut round; the ends stay."""
    for _ in range(times):
        if len(points) < 3:
            return points
        out = [points[0]]
        for a, b in zip(points, points[1:]):
            out += [[a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25], [a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75]]
        points = out[:1] + out[2:-2] + [points[-1]]
    return points


def bent(a: Sequence[float], b: Sequence[float], by: float) -> Line:
    """From one point to another by a soft arc; ``by`` - how far it goes aside, in parts of the length."""
    run = math.dist(a, b)
    nx, nz = -(b[1] - a[1]) * by, (b[0] - a[0]) * by
    n = max(2, int(run / 12))
    return [[a[0] + (b[0] - a[0]) * t + nx * math.sin(math.pi * t), a[1] + (b[1] - a[1]) * t + nz * math.sin(math.pi * t)] for t in (k / n for k in range(n + 1))]


def along(points: Sequence[Sequence[float]], step: float, start: float = 0.0) -> Iterator[Tuple[float, float, float, float]]:
    """Points of a line at equal steps, with the way it goes there."""
    left = start
    for a, b in zip(points, points[1:]):
        run = math.dist(a, b)
        if not run:
            continue
        ux, uz = (b[0] - a[0]) / run, (b[1] - a[1]) / run
        while left <= run:
            yield a[0] + ux * left, a[1] + uz * left, ux, uz
            left += step
        left -= run


def area_of(polygon: Sequence[Sequence[float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(polygon, [*polygon[1:], polygon[0]])) / 2


def ears(polygon: Sequence[Sequence[float]]) -> List[Tuple[int, int, int]]:
    """An outline as triangles, all turned one way (their tops look up)."""
    left = list(range(len(polygon)))
    if area_of(polygon) < 0:
        left.reverse()
    out: List[Tuple[int, int, int]] = []

    def turn(i: int, j: int, k: int) -> float:
        a, b, c = polygon[i], polygon[j], polygon[k]
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    guard = 0
    while len(left) > 3 and guard < 4 * len(polygon) + 50:
        for n in range(len(left)):
            i, j, k = left[n - 1], left[n], left[(n + 1) % len(left)]
            if turn(i, j, k) <= 1e-9:
                if abs(turn(i, j, k)) <= 1e-9:
                    left.pop(n)      # three in a line
                    break
                continue
            if not any(turn(i, j, m) >= 0 and turn(j, k, m) >= 0 and turn(k, i, m) >= 0 for m in left if m not in (i, j, k)):
                out.append((i, k, j))
                left.pop(n)
                break
        else:
            left.pop(0)
        guard += 1
    if len(left) == 3:
        i, j, k = left
        out.append((i, k, j))
    return out


def outside(points: Sequence[Sequence[float]], polygon: Sequence[Sequence[float]]) -> List[Tuple[Line, bool, bool]]:
    """The parts of a line that are not in a polygon, and whether each of them begins and ends at its edge."""
    out: List[Tuple[Line, bool, bool]] = []
    part: Line = []
    cut = False
    for n, (a, b) in enumerate(zip(points, points[1:])):
        dx, dz = b[0] - a[0], b[1] - a[1]
        marks = [0.0, 1.0]
        for p, q in zip(polygon, [*polygon[1:], polygon[0]]):
            ex, ez = q[0] - p[0], q[1] - p[1]
            d = dx * ez - dz * ex
            if abs(d) > 1e-9:
                t, u = ((p[0] - a[0]) * ez - (p[1] - a[1]) * ex) / d, ((p[0] - a[0]) * dz - (p[1] - a[1]) * dx) / d
                if 0 < t < 1 and 0 <= u <= 1:
                    marks.append(t)
        marks.sort()
        for s, e in zip(marks, marks[1:]):
            if e - s < 1e-9:
                continue
            at = lambda t: [a[0] + dx * t, a[1] + dz * t]
            if contains(polygon, *at((s + e) / 2)):
                if part:
                    out.append((part, cut, True))
                part, cut = [], True
                continue
            part = part or [at(s)]
            part.append(at(e))
    if part:
        out.append((part, cut, False))
    return [p for p in out if sum(math.dist(a, b) for a, b in zip(p[0], p[0][1:])) > 0.3]


def strip_of(points: Sequence[Sequence[float]], width: float, closed: bool = False) -> Tuple[Line, Line]:
    """The two sides of a road: its corners are joined, not left open."""
    pts = [p for n, p in enumerate(points) if not n or math.dist(p, points[n - 1]) > 0.05]
    if closed and math.dist(pts[0], pts[-1]) < 0.1:
        pts = pts[:-1]
    left, right, n = [], [], len(pts)
    for i, p in enumerate(pts):
        a = pts[i - 1] if i or closed else None
        b = pts[(i + 1) % n] if i < n - 1 or closed else None
        ways = [((q[0] - o[0]) / math.dist(o, q), (q[1] - o[1]) / math.dist(o, q)) for o, q in ((a, p), (p, b)) if o and q]
        ux, uz = sum(w[0] for w in ways), sum(w[1] for w in ways)
        size = math.hypot(ux, uz) or 1
        ux, uz = ux / size, uz / size
        by = width / 2 / max(0.5, ux * ways[0][0] + uz * ways[0][1])
        left.append([p[0] - uz * by, p[1] + ux * by])
        right.append([p[0] + uz * by, p[1] - ux * by])
    if closed:
        left.append(left[0])
        right.append(right[0])
    return left, right


class Land:
    """A square piece of ground, north up, its middle at zero."""

    def __init__(self, size: float, deep: Optional[float] = None):
        self.size, self.half = size, size / 2
        cell = 0.5 if size <= 210 else 1.0
        self.sheet = Sheet([-size / 2, -(deep or size) / 2, size / 2, (deep or size) / 2], cell)
        self.cell = cell
        self.ground = self.sheet.polygon(box(-size / 2, -(deep or size) / 2, size / 2, (deep or size) / 2))

    def empty(self) -> Rows:
        return self.sheet.empty()

    def shape(self, polygon: Sequence[Sequence[float]]) -> Rows:
        rows = self.sheet.polygon(polygon)
        self.sheet.line([*polygon, polygon[0]], rows)
        return rows

    def band(self, points: Sequence[Sequence[float]], width: float) -> Rows:
        rows = self.sheet.empty()
        self.sheet.line(points, rows)
        return self.sheet.grown(rows, width / 2)

    def grown(self, rows: Rows, by: float) -> Rows:
        return self.sheet.grown(rows, by)

    def clear(self, *busy: Rows) -> Rows:
        out = list(self.ground)
        for rows in busy:
            out = [a & ~b for a, b in zip(out, rows)]
        return out

    def has(self, rows: Rows, x: float, z: float) -> bool:
        return self.sheet.has(rows, *self.sheet.cell_of(x, z))

    def meets(self, a: Rows, b: Rows) -> bool:
        return any(p & q for p, q in zip(a, b))

    def fits(self, x0: float, z0: float, x1: float, z1: float, rows: Rows) -> bool:
        """All squares of a box are among these."""
        s = self.sheet
        i, k = max(0, math.ceil((x0 - s.x0) / s.cell - 0.5)), min(s.w - 1, math.floor((x1 - s.x0) / s.cell - 0.5))
        j, m = max(0, math.ceil((z0 - s.z0) / s.cell - 0.5)), min(s.h - 1, math.floor((z1 - s.z0) / s.cell - 0.5))
        if k < i or m < j:
            return False
        mask = (1 << k + 1) - (1 << i)
        return all(row & mask == mask for row in rows[j:m + 1])

    def square(self, rows: Rows) -> float:
        return sum(bits(r) for r in rows) * self.cell ** 2

    def spots(self, free: Rows, radius: float) -> Rows:
        """Where the middle of a round thing of this size may be."""
        return self.sheet.inner(free, radius)

    def nearest(self, rows: Rows, x: float, z: float) -> Optional[Tuple[float, float]]:
        at = self.sheet.near(rows, x, z, self.size * 1.5)
        return self.sheet.point(*at) if at else None

    def bag(self, rows: Rows):
        """Draws one of the squares, each as likely as another: ``draw(dice)`` -> a point, or None of nothing."""
        ends = list(accumulate(bits(r) for r in rows))

        def draw(dice: random.Random) -> Optional[Tuple[float, float]]:
            if not ends or not ends[-1]:
                return None
            n = dice.randrange(ends[-1])
            j = bisect_right(ends, n)
            row = rows[j]
            for _ in range(n - (ends[j - 1] if j else 0)):
                row &= row - 1
            return self.sheet.point((row & -row).bit_length() - 1, j)
        return draw

    def way(self, start: Tuple[float, float], goal: Rows, free: Rows, reach: Optional[float] = None) -> Line:
        """The shortest way from a point to any of the squares, straight where it can be."""
        at = self.sheet.near(free, *start, 6.0)
        if not at:
            return []
        wave = Wave({"": (self.sheet, free)})
        wave.run([("", *at)], [])
        when = wave.first("", goal)
        if when is None:
            return []
        j, row = next((j, r & goal[j]) for j, r in wave.fronts[when].get("", {}).items() if r & goal[j])
        parts = wave.way("", (row & -row).bit_length() - 1, j)
        return [list(p) for p in parts[0]["points"]] if parts else []

    def parts(self, rows: Rows) -> List[Rows]:
        """The pieces that do not hang together, the biggest first."""
        left, out = list(rows), []
        for j in range(len(left)):
            while left[j]:
                seed = self.sheet.empty()
                seed[j] = left[j] & -left[j]
                piece = flood(left, seed)
                left = [a & ~b for a, b in zip(left, piece)]
                out.append(piece)
        return sorted(out, key=lambda p: -sum(bits(r) for r in p))


def scatter(land: Land, free: Rows, count: int, apart: float, dice: random.Random, taken: Sequence[Sequence[float]] = (), tries: int = 8) -> List[Tuple[float, float]]:
    """Points no nearer to each other than ``apart``: as many as asked, or as many as there is room for."""
    side, seen, out = apart, {}, []
    put = lambda x, z: seen.setdefault((int(x // side), int(z // side)), []).append((x, z))
    for t in taken:
        put(t[0], t[1])
    draw = land.bag(free)
    for _ in range(count * tries):
        if len(out) >= count:
            break
        at = draw(dice)
        if not at:
            break
        x, z = at
        i, j = int(x // side), int(z // side)
        if any(math.dist((x, z), q) < apart for a in (i - 1, i, i + 1) for b in (j - 1, j, j + 1) for q in seen.get((a, b), ())):
            continue
        put(x, z)
        out.append((r2(x), r2(z)))
    return out


def number(rules: Dict[str, Any], name: str, low: float, high: float, usual: float) -> float:
    v = rules.get(name, usual)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"Правило «{name}» — число от {low:g} до {high:g}")
    return min(high, max(low, float(v)))
