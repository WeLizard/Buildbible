"""Who gets where on a plan: a floor as rows of bits, a body as a circle, a way as a wave that spreads from the entry.

Every floor is cut into squares of five centimetres and kept as whole numbers, a row in each: spreading a wall by half the
body's width is a few shifts, so a house of five floors is walked by four bodies in about a second without any library. The
wave gives everything at once - which squares are reached, in how many steps, and the way back to the entry.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

CELL = 0.05
PAD = 1.0          # empty squares around a floor: what is beyond the walls is a wall
REACH = 1.6        # how far from the middle of a doorway its rooms may begin
Point = Tuple[float, float]


def spread(row: int, by: int) -> int:
    """Every bit widened by ``by`` to both sides."""
    have = 0
    while have < by:
        step = min(by - have, 2 * have + 1)
        row |= row << step | row >> step
        have += step
    return row


def bits(row: int) -> int:
    return bin(row).count("1")


def flood(free: List[int], seeds: List[int]) -> List[int]:
    """All squares joined to the seeds: along a row by doubling steps, from row to row until nothing is added."""
    seen, wide = [s & f for s, f in zip(seeds, free)], max((f.bit_length() for f in free), default=0)

    def along(j: int) -> None:
        up = down = seen[j]
        p = q = free[j]
        step = 1
        while step < wide:
            up |= p & (up << step)
            down |= q & (down >> step)
            p &= p << step
            q &= q >> step
            step *= 2
        seen[j] = up | down

    for j in range(len(seen)):
        if seen[j]:
            along(j)
    while True:
        more = False
        for order, back in ((range(1, len(seen)), -1), (range(len(seen) - 2, -1, -1), 1)):
            for j in order:
                new = seen[j + back] & free[j] & ~seen[j]
                if new:
                    seen[j] |= new
                    along(j)
                    more = True
        if not more:
            return seen


class Sheet:
    """The squares of one box of the plan. Rows go north, bits go east."""

    def __init__(self, box: Sequence[float], cell: float = CELL):
        self.cell, self.x0, self.z0 = cell, box[0] - PAD, box[1] - PAD
        self.w, self.h = int(math.ceil((box[2] - box[0] + 2 * PAD) / cell)), int(math.ceil((box[3] - box[1] + 2 * PAD) / cell))
        self.full = (1 << self.w) - 1

    def empty(self) -> List[int]:
        return [0] * self.h

    def cell_of(self, x: float, z: float) -> Tuple[int, int]:
        return int((x - self.x0) // self.cell), int((z - self.z0) // self.cell)

    def point(self, i: int, j: int) -> Point:
        return round(self.x0 + (i + 0.5) * self.cell, 3), round(self.z0 + (j + 0.5) * self.cell, 3)

    def has(self, rows: List[int], i: int, j: int) -> bool:
        return 0 <= j < self.h and 0 <= i < self.w and bool(rows[j] >> i & 1)

    def polygon(self, points: Sequence[Sequence[float]], onto: Optional[List[int]] = None) -> List[int]:
        """Squares whose middles are inside."""
        rows = onto if onto is not None else self.empty()
        zs = [p[1] for p in points]
        low, high = max(0, int((min(zs) - self.z0) / self.cell) - 1), min(self.h - 1, int((max(zs) - self.z0) / self.cell) + 1)
        edges = [(points[k - 1], points[k]) for k in range(len(points))]
        for j in range(low, high + 1):
            z = self.z0 + (j + 0.5) * self.cell
            cuts = sorted(a[0] + (z - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) for a, b in edges if (a[1] > z) != (b[1] > z))
            for a, b in zip(cuts[::2], cuts[1::2]):
                i, k = max(0, math.ceil((a - self.x0) / self.cell - 0.5)), min(self.w - 1, math.floor((b - self.x0) / self.cell - 0.5))
                if k >= i:
                    rows[j] |= (1 << k + 1) - (1 << i)
        return rows

    def line(self, points: Sequence[Sequence[float]], onto: List[int]) -> None:
        """A thin fence: every square it goes through."""
        for (ax, az), (bx, bz) in zip(points, points[1:]):
            n = max(1, int(math.hypot(bx - ax, bz - az) / self.cell * 1.5))
            for k in range(n + 1):
                i, j = self.cell_of(ax + (bx - ax) * k / n, az + (bz - az) * k / n)
                if 0 <= i < self.w and 0 <= j < self.h:
                    onto[j] |= 1 << i

    def grown(self, rows: List[int], radius: float) -> List[int]:
        """Everything nearer to the squares than ``radius``."""
        r = max(0, int(radius / self.cell - 1e-6))
        half = [int(math.sqrt(r * r - k * k) + 1e-6) for k in range(r + 1)]
        out = self.empty()
        for j, row in enumerate(rows):
            if not row:
                continue
            wide: Dict[int, int] = {}
            for k in range(r + 1):
                if half[k] not in wide:
                    wide[half[k]] = spread(row, half[k]) & self.full
                for t in (j - k, j + k) if k else (j,):
                    if 0 <= t < self.h:
                        out[t] |= wide[half[k]]
        return out

    def inner(self, rows: List[int], radius: float) -> List[int]:
        """Where the middle of a body may be."""
        off = self.grown([self.full ^ row for row in rows], radius)
        return [row & ~o for row, o in zip(rows, off)]

    def near(self, rows: List[int], x: float, z: float, reach: float) -> Optional[Tuple[int, int]]:
        """The square of ``rows`` nearest to a point."""
        ci, cj, best, far = *self.cell_of(x, z), None, (reach / self.cell) ** 2
        n = int(reach / self.cell) + 1
        for d in range(n):
            if best is not None and d * d > far:
                break
            for j in {cj - d, cj + d}:
                if not 0 <= j < self.h or not rows[j]:
                    continue
                low = max(0, ci - n)
                part = rows[j] >> low & ((1 << ci - low + n + 1) - 1 if ci - low + n + 1 > 0 else 0)
                while part:   # the nearest bit of the row on each side of the point
                    left = part & ((1 << max(0, ci - low) + 1) - 1)
                    for i in ([left.bit_length() - 1 + low] if left else []) + ([((part ^ left) & -(part ^ left)).bit_length() - 1 + low] if part ^ left else []):
                        far_ = (i - ci) ** 2 + d * d
                        if far_ <= far:
                            best, far = (i, j), far_ - 1e-9
                    break
        return best

    def coarse(self, rows: List[int], by: int = 2) -> Dict[str, Any]:
        """The squares for the page: ``by`` times bigger, a row as a hexadecimal number, an empty word - the row is as the one before."""
        out, w = [], (self.w + by - 1) // by
        for j in range(0, self.h, by):
            row = rows[min(self.h - 1, j + by // 2)]
            out.append(f"{sum(1 << k for k in range(w) if row >> min(self.w - 1, k * by + by // 2) & 1):x}")
        out = [row if not n or row != out[n - 1] else "" for n, row in enumerate(out)]
        return {"x": self.x0, "z": self.z0, "cell": self.cell * by, "w": w, "rows": out}


class Wave:
    """Steps from the entry over several sheets at once. A stair or a door between two sheets hands the wave over later."""

    def __init__(self, free: Dict[Any, Tuple[Sheet, List[int]]]):
        self.free = {k: list(rows) for k, (_, rows) in free.items()}
        self.sheets = {k: sheet for k, (sheet, _) in free.items()}
        self.seen = {k: sheet.empty() for k, sheet in self.sheets.items()}
        self.fronts: List[Dict[Any, Dict[int, int]]] = []
        self.came: Dict[Tuple[Any, int, int], Tuple[Any, int, int, Any]] = {}   # a square begun from another sheet: where the wave came from and over what

    def run(self, starts: Iterable[Tuple[Any, int, int]], hops: Sequence[Dict[str, Any]]) -> None:
        """``hops``: {a: (sheet, i, j), b: (sheet, i, j), steps, id} go both ways."""
        due: Dict[int, List[Tuple[Tuple[Any, int, int], Optional[Tuple[Any, int, int, Any]]]]] = {0: [(s, None) for s in starts]}
        wait: Dict[Any, List[Tuple[int, int, Dict[str, Any], str]]] = {}
        for hop in hops:
            for one, two in (("a", "b"), ("b", "a")):
                wait.setdefault(hop[one][0], []).append((hop[one][1], hop[one][2], hop, two))
        now: Dict[Any, Dict[int, int]] = {}
        step = 0
        while now or due:
            for (key, i, j), origin in due.pop(step, []):
                if self.free[key][j] >> i & 1 and not self.seen[key][j] >> i & 1:
                    now.setdefault(key, {})
                    now[key][j] = now[key].get(j, 0) | 1 << i
                    self.seen[key][j] |= 1 << i
                    if origin:
                        self.came[(key, i, j)] = origin
            self.fronts.append(now)
            for key, front in now.items():
                left = []
                for i, j, hop, two in wait.get(key, []):
                    if front.get(j, 0) >> i & 1:
                        due.setdefault(step + max(1, hop["steps"]), []).append((hop[two], (key, i, j, hop["id"])))
                    else:
                        left.append((i, j, hop, two))
                wait[key] = left
            step += 1
            now = self._next(now, step)
            if not now and due:
                while step not in due:   # the wave is on a stair
                    self.fronts.append({})
                    step += 1

    def _next(self, now: Dict[Any, Dict[int, int]], step: int) -> Dict[Any, Dict[int, int]]:
        out: Dict[Any, Dict[int, int]] = {}
        for key, front in now.items():
            free, seen, grown = self.free[key], self.seen[key], {}
            for j, row in front.items():
                side = row | row << 1 | row >> 1
                up = side if step % 2 else row   # straight and slanting steps by turns: an octagon, near enough to a circle
                grown[j] = grown.get(j, 0) | side
                grown[j - 1] = grown.get(j - 1, 0) | up
                grown[j + 1] = grown.get(j + 1, 0) | up
            new = {}
            for j, row in grown.items():
                if 0 <= j < len(free):
                    row &= free[j] & ~seen[j]
                    if row:
                        new[j] = row
                        seen[j] |= row
            if new:
                out[key] = new
        return out

    def step_of(self, key: Any, i: int, j: int) -> Optional[int]:
        return next((n for n, front in enumerate(self.fronts) if front.get(key, {}).get(j, 0) >> i & 1), None)

    def first(self, key: Any, rows: List[int]) -> Optional[int]:
        """When the wave first came to any of these squares."""
        if not any(a & b for a, b in zip(self.seen[key], rows)):
            return None
        return next(n for n, front in enumerate(self.fronts) if any(row & rows[j] for j, row in front.get(key, {}).items()))

    def way(self, key: Any, i: int, j: int) -> List[Dict[str, Any]]:
        """The way from the entry to a square: parts by sheets, each a list of points; ``over`` - what it came to this sheet by."""
        n = self.step_of(key, i, j)
        if n is None:
            return []
        parts, cells = [], [(i, j)]
        while True:
            origin = self.came.get((key, i, j))
            if origin or not n:
                parts.append({"on": key, "cells": cells[::-1], "over": origin[3] if origin else None})
                if not origin:
                    return [dict(p, points=self._pulled(p["on"], p.pop("cells"))) for p in parts[::-1]]
                key, i, j, _over = origin
                cells = [(i, j)]
                n = self.step_of(key, i, j)
                continue
            front = self.fronts[n - 1].get(key, {})
            near = [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)]
            i, j = next((i + a, j + b) for a, b in near if i + a >= 0 and front.get(j + b, 0) >> i + a & 1)
            cells.append((i, j))
            n -= 1

    def _pulled(self, key: Any, cells: List[Tuple[int, int]]) -> List[Point]:
        """The squares as a line pulled tight: straight wherever the body can go straight."""
        free, sheet, out, at = self.free[key], self.sheets[key], [cells[0]], 0
        while at < len(cells) - 1:
            low, high = at + 1, len(cells) - 1
            jump = min(high, at + 16)
            while jump < high and self._sees(free, cells[at], cells[jump]):
                low, jump = jump, min(high, at + 2 * (jump - at))
            if self._sees(free, cells[at], cells[jump]):
                low = jump
            else:
                top = jump
                while top - low > 1:
                    mid = (low + top) // 2
                    low, top = (mid, top) if self._sees(free, cells[at], cells[mid]) else (low, mid)
            at = low
            out.append(cells[at])
        return [sheet.point(i, j) for i, j in out]

    @staticmethod
    def _sees(free: List[int], a: Tuple[int, int], b: Tuple[int, int]) -> bool:
        n = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
        return all(free[round(a[1] + (b[1] - a[1]) * k / n)] >> round(a[0] + (b[0] - a[0]) * k / n) & 1 for k in range(n + 1)) if n else True


def length(points: Sequence[Sequence[float]]) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))
