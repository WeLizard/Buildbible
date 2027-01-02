"""Open country: the lie of the land with its water, trails from place to place, woods and rocks.

The land is a net of heights: the layout gives its great shape (a valley, a ridge, an island), slow noise breaks it, a river or
a lake is cut in. Only what is dry and not steep is walked, and every place is chosen on one such piece of land, so a trail to it
is always found: it goes round what is steep, as people go. The woods keep off the water, the rock faces, the trails and the glades.

Heights are kept in centimetres, x and z from the corner of the map; ``build`` puts the middle of it at zero.
"""
from __future__ import annotations

import heapq
import math
import random
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import homes
from . import land as ld
from .land import r2
from .scene import LEVELS, Scene, shell

Cell = Tuple[int, int]
Field = Callable[[float, float], float]

TITLE, SIGN, EXAMPLE = "Местность", "terrain", "долина с рекой, хижина и стоянка, густой лес"
NUMBERS = [{"id": "size", "title": "Размер", "min": 100, "max": 500, "step": 20, "value": 240, "unit": "м", "words": {140: ["маленьк*", "small"], 400: ["больш*", "огромн*", "large"]}, "count": ["м(?!²)", "метр"]},
           {"id": "relief", "title": "Перепад высот", "min": 5, "max": 80, "step": 5, "value": 25, "unit": "м", "words": {10: ["ровн*", "полог*", "flat"], 60: ["гор", "горы", "горн*", "крут*", "скал*", "mountain*"]}, "count": []},
           {"id": "woods", "title": "Лес", "min": 0, "max": 100, "step": 10, "value": 45, "unit": "%", "words": {0: ["без леса", "пустын*", "степь", "степи", "desert*"], 80: ["густ*", "дремуч*", "чащ*", "dense"]}, "count": ["%"]}]
LAYOUTS = {"valley": "Долина", "ridge": "Хребет", "lake": "Озеро в чаше", "hills": "Холмы", "island": "Остров", "coast": "Берег", "canyon": "Каньон", "plateau": "Плато", "river": "Речная пойма"}
PARTS = {"land": "Рельеф и вода", "ways": "Тропы и места", "woods": "Лес и камни"}
WITH = {"ways": ["land"], "woods": ["land"]}
INSIDE, OPENS = "", "district"
NEEDS = {"water": "Вода", "hut": "Хижина", "camp": "Стоянка", "lookout": "Смотровая площадка", "ruins": "Руины", "cave": "Вход в пещеру"}
USUAL = ["water", "hut", "camp", "lookout"]
OF_WORDS = {"water": ["вод*", "озер*", "рек*", "реч*", "пруд*", "мор*", "ручей", "ручь*", "lake*", "river*", "water"], "hut": ["хижин*", "домик*", "изб*", "hut*", "cabin*"], "camp": ["стоянк*", "лагер*", "костёр*", "костер*", "привал*", "camp*"],
            "lookout": ["смотров*", "обзор*", "вышк*", "lookout*", "viewpoint*"], "ruins": ["руин*", "развалин*", "ruin*"], "cave": ["пещер*", "грот*", "cave*"]}

WET = {"valley", "lake", "island", "coast", "canyon", "river"}       # where there is water by itself
STREAM = {"valley", "canyon", "river"}
STEEP = math.tan(math.radians(31))      # nobody lays a trail up a slope like this
FACE = math.tan(math.radians(36))       # and no tree grows on this
WADE = 0.22                             # so deep one walks through water
MOST_TREES = 650
GLADE = {"start": 5, "exit": 5, "hut": 11, "camp": 8, "lookout": 5, "ruins": 9, "cave": 5}
TITLES = {"start": "Начало пути", "exit": "Дальний край", **{k: v for k, v in NEEDS.items() if k != "water"}}


def _step(a: float, b: float, v: float) -> float:
    t = min(1.0, max(0.0, (v - a) / (b - a)))
    return t * t * (3 - 2 * t)


def _noise(dice: random.Random, wave: float, times: int = 4) -> Field:
    """Slow waves with quicker and lower ones over them, about zero."""
    nets = [([[dice.uniform(-1, 1) for _ in range(64)] for _ in range(64)], 2 ** k / wave, 0.5 ** k) for k in range(times)]
    whole = sum(n[2] for n in nets)

    def at(x: float, z: float) -> float:
        out = 0.0
        for net, by, high in nets:
            u, v = x * by + 7.3, z * by + 3.1
            i, j = math.floor(u), math.floor(v)
            s, t = u - i, v - j
            s, t = s * s * (3 - 2 * s), t * t * (3 - 2 * t)
            row, up = net[j & 63], net[(j + 1) & 63]
            out += high * ((row[i & 63] * (1 - s) + row[(i + 1) & 63] * s) * (1 - t) + (up[i & 63] * (1 - s) + up[(i + 1) & 63] * s) * t)
        return out / whole
    return at


class Land:
    """The net of heights. ``rows[j][i]`` - centimetres at the corner of a square; ``level`` - of the water, or None.
    Where waters lie at heights of their own, ``top`` says for every corner how high its water stands, in centimetres, or None."""

    def __init__(self, size: float, rows: List[List[int]], level: Optional[float], top: Optional[List[List[Optional[int]]]] = None):
        self.size, self.rows, self.level, self.top = size, rows, level, top
        self.n = len(rows) - 1
        self.cell = size / self.n
        c = self.cell * 100
        self.slope = [[max(math.hypot(a[i + 1] - a[i], b[i] - a[i]), math.hypot(b[i + 1] - b[i], b[i + 1] - a[i + 1])) / c for i in range(self.n)] for a, b in zip(rows, rows[1:])]
        self.low = [[min(a[i], a[i + 1], b[i], b[i + 1]) / 100 for i in range(self.n)] for a, b in zip(rows, rows[1:])]
        under = lambda i, j: -99.0 if top[j][i] is None else (top[j][i] - rows[j][i]) / 100
        self.deep = [[max(under(i, j), under(i + 1, j), under(i, j + 1), under(i + 1, j + 1)) for i in range(self.n)] for j in range(self.n)] if top else None

    def at(self, x: float, z: float) -> float:
        """By the same two triangles the ground is built of."""
        u, v = min(self.n - 1e-6, max(0.0, x / self.cell)), min(self.n - 1e-6, max(0.0, z / self.cell))
        i, j = int(u), int(v)
        s, t = u - i, v - j
        a, b, c, d = self.rows[j][i], self.rows[j][i + 1], self.rows[j + 1][i], self.rows[j + 1][i + 1]
        return (a + (b - a) * s + (c - a) * t if s + t <= 1 else d + (c - d) * (1 - s) + (b - d) * (1 - t)) / 100

    def cell_of(self, x: float, z: float) -> Cell:
        return min(self.n - 1, max(0, int(x / self.cell))), min(self.n - 1, max(0, int(z / self.cell)))

    def middle(self, c: Cell) -> Tuple[float, float]:
        return (c[0] + 0.5) * self.cell, (c[1] + 0.5) * self.cell

    def wet(self, i: int, j: int, deep: float = 0.02) -> bool:
        return self.deep[j][i] > deep if self.deep else self.level is not None and self.low[j][i] < self.level - deep

    def pieces(self) -> List[List[Cell]]:
        """The parts of the land one can walk over, the largest first."""
        good = {(i, j) for j in range(self.n) for i in range(self.n) if self.slope[j][i] < STEEP and not self.wet(i, j, WADE)}
        out = []
        while good:
            row = [good.pop()]
            for i, j in row:
                for c in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    if c in good:
                        good.remove(c)
                        row.append(c)
            out.append(row)
        return sorted(out, key=lambda r: (-len(r), min(r)))


# ---- the lie of the land -----------------------------------------------------------------------------------------------

def _raise(layout: str, size: float, relief: float, water: bool, dice: random.Random, n: int = 0) -> Tuple[List[List[int]], Optional[float]]:
    n = n or int(min(84, max(44, round(size / 4))))
    turn, bend, shift = dice.uniform(0, math.tau), dice.uniform(0.12, 0.28), dice.uniform(0, math.tau)
    c, s = math.cos(turn), math.sin(turn)
    slow, quick = _noise(dice, size * 0.42), _noise(dice, size * 0.16, 3)
    aside, squeeze = dice.uniform(-0.16, 0.16), dice.uniform(0.75, 1.2)
    knolls = [(dice.uniform(-0.8, 0.8), dice.uniform(-0.8, 0.8), dice.uniform(0.28, 0.55), dice.uniform(0.4, 1.0)) for _ in range(dice.randint(4, 7))]
    passes = [dice.uniform(-0.62, -0.18), dice.uniform(0.18, 0.62)]
    line = lambda u: aside + bend * math.sin(2.6 * u + shift) + 0.4 * bend * math.sin(5.3 * u + 2 * shift)
    level: Optional[float] = None
    wide = min(14.0, max(4.0, size * 0.032))        # of the river
    if water and layout in WET or layout in ("island", "coast"):
        level = r2(0.16 * relief) if layout in ("island", "coast", "lake") else 1.6

    def shape(u: float, v: float) -> float:
        """The great shape, 0..1; u runs along the valley, v across it."""
        off = v - line(u)
        far = math.hypot(u, (v - aside) * squeeze)
        if layout == "valley":
            return _step(0.08, 0.95, abs(off))
        if layout == "ridge":
            gap = min(abs(u - p) for p in passes)
            return (1 - _step(0.02, 0.85, abs(off))) * (0.55 + 0.45 * _step(0.05, 0.3, gap))
        if layout == "lake":
            return _step(0.16, 0.95, far * (1 + 0.25 * math.sin(3 * math.atan2(v, u) + shift)))
        if layout == "island":
            return 1 - _step(0.12, 0.88, far * (1 + 0.18 * math.sin(3 * math.atan2(v, u) + shift)))
        if layout == "coast":
            return _step(-0.6, 0.9, off)
        if layout == "canyon":
            gap = min(abs(u - p) for p in passes)
            soft = 1 - _step(0.06, 0.26, gap)       # here one can go down
            return 0.92 * _step(0.05 + 0.02 * soft, 0.17 + 0.62 * soft, abs(off)) + 0.08 * _step(0.2, 1, abs(off))
        if layout == "plateau":
            gap = min(abs(math.remainder(math.atan2(v - aside, u) - p * 5, math.tau)) for p in passes)
            soft = 1 - _step(0.12, 0.5, gap)
            return 1 - _step(0.42 - 0.24 * soft, 0.56 + 0.34 * soft, far * (1 + 0.14 * math.sin(3 * math.atan2(v, u) + shift)))
        if layout == "river":
            return 0.3 * _step(0.1, 1.0, abs(off)) + 0.12
        return min(1.0, sum(h * math.exp(-((u - a) ** 2 + (v - b) ** 2) / r ** 2) for a, b, r, h in knolls))
    rough = {"river": 0.16, "hills": 0.16, "canyon": 0.07, "plateau": 0.08}.get(layout, 0.14)
    rows = []
    for j in range(n + 1):
        row = []
        for i in range(n + 1):
            x, z = i * size / n, j * size / n
            p, q = 2 * x / size - 1, 2 * z / size - 1
            u, v = p * c + q * s, q * c - p * s
            h = relief * (shape(u, v) * (1 - rough) + rough * (0.5 + 0.8 * slow(x, z) + 0.35 * quick(x, z)))
            if layout in STREAM:
                off = abs(v - line(u)) * size / 2 / math.sqrt(1 + (bend * 2.6) ** 2 / 2)
                bank = max(8.0, size * 0.05)
                ford = min(abs(u - p) for p in passes) * size / 2
                floor = 2.0 if level is None else level + 0.5
                h = floor + (max(h, 0) + 0.4) * _step(wide * 0.6, wide * 0.6 + bank * 2, off)
                if level is not None:
                    bed = level - 0.14 - 1.5 * _step(4, 12, ford)
                    h = bed + (h - bed) * _step(wide * 0.38, wide * 0.6 + 1.5, off)
            row.append(int(round(100 * h)))
        rows.append(row)
    if water and level is None:       # a pond in the lowest place that is not at the edge
        far = min(16.0, max(7.0, size * 0.06))
        away = int(math.ceil((far + 4) * n / size))
        i0, j0 = min(((i, j) for j in range(away, n - away) for i in range(away, n - away)), key=lambda q: rows[q[1]][q[0]])
        level = r2(rows[j0][i0] / 100)
        wob = [(k, dice.uniform(-0.12, 0.12), dice.uniform(0, math.tau)) for k in (2, 3)]
        for j in range(n + 1):
            for i in range(n + 1):
                off = math.dist((i, j), (i0, j0)) * size / n
                off /= 1 + sum(h * math.sin(k * math.atan2(j - j0, i - i0) + a) for k, h, a in wob)
                if off < far * 2.4:
                    flat = 100 * (level + 0.3 - 1.7 * (1 - _step(far * 0.35, far, off)))
                    rows[j][i] = int(round(flat + (max(rows[j][i], 100 * level + 30) - flat) * _step(far * 0.95, far * 2.4, off)))
    return rows, level


def _soften(rows: List[List[int]], level: Optional[float]) -> List[List[int]]:
    """Every height nearer to those about it; the beds and the shores stay."""
    n = len(rows)
    keep = -10 ** 9 if level is None else 100 * level + 60
    return [[rows[j][i] if rows[j][i] < keep else int(round(sum(rows[q][p] for p in range(max(0, i - 1), min(n, i + 2)) for q in range(max(0, j - 1), min(n, j + 2))) / ((min(n, i + 2) - max(0, i - 1)) * (min(n, j + 2) - max(0, j - 1))))) for i in range(n)] for j in range(n)]


# ---- the places and the trails between them -------------------------------------------------------------------------------

def _places(land: Land, needs: Sequence[str], dice: random.Random, said: List[str], have: Sequence[Dict[str, Any]] = (), free: Optional[Callable[[Cell], bool]] = None) -> List[Dict[str, Any]]:
    """The places stand on one piece of the land, apart from one another, each where it belongs. ``have`` - those that are there already; ``free`` - where there may be new ones."""
    piece = [c for c in land.pieces()[0] if not free or free(c)] or land.pieces()[0]
    n, size = land.n, land.size
    border = max(1, int(8 / land.cell))
    slope = lambda c: max(land.slope[j][i] for i in range(max(0, c[0] - 1), min(n, c[0] + 2)) for j in range(max(0, c[1] - 1), min(n, c[1] + 2)))
    inner = [c for c in piece if border <= c[0] < n - border and border <= c[1] < n - border] or [c for c in piece if 0 < c[0] < n - 1 and 0 < c[1] < n - 1]
    shore = [(i, j) for j in range(n) for i in range(n) if land.wet(i, j)]
    shore = dice.sample(shore, min(len(shore), 220))
    wet = lambda c: min((math.dist(c, w) for w in shore), default=99) * land.cell
    high = lambda c: land.at(*land.middle(c))
    wall = lambda c: max((high(q) - high(c)) / land.cell for q in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)))      # how steeply it goes up beside
    out: List[Dict[str, Any]] = [*have]
    there = {p["kind"] for p in have}

    def put(kind: str, rows: List[Cell], worth: Callable[[Cell], float], apart: float = 0.17) -> bool:
        rows = dice.sample(rows, min(len(rows), 500))
        for by in (1.0, 0.7, 0.45):
            free = [c for c in rows if all(math.dist(land.middle(c), (p["x"], p["z"])) > apart * by * size for p in out)]
            if free:
                x, z = land.middle(max(free, key=worth))
                out.append({"id": kind, "kind": kind, "name": TITLES[kind], "x": r2(x), "z": r2(z)})
                return True
        return False
    edge = [c for c in piece if min(c[0], c[1], n - 1 - c[0], n - 1 - c[1]) <= 1] or [c for c in piece if wet(c) < 2.5 * land.cell]     # an island is come to by boat
    if "start" not in there:
        if put("start", edge or piece, lambda c: -4 * slope(c) + dice.uniform(0, 2)):
            out.insert(0, out.pop())
    first = out[0]
    if "exit" not in there:
        put("exit", edge or piece, lambda c: math.dist(land.middle(c), (first["x"], first["z"])) / size - slope(c), 0.4)
    wants: Dict[str, Tuple[List[Cell], Callable[[Cell], float]]] = {
        "hut": (inner, lambda c: -9 * slope(c) + dice.uniform(0, 0.8) - (2 if wet(c) < 12 else 0)),
        "camp": (inner, lambda c: -6 * slope(c) - abs(wet(c) - 16) / 30 + dice.uniform(0, 0.4)),
        "ruins": (inner, lambda c: -6 * slope(c) + dice.uniform(0, 1.6) - (2 if wet(c) < 9 else 0)),
        "lookout": (inner, lambda c: high(c) / max(1, land.size * 0.1) - slope(c)),
        "cave": ([c for c in inner if wall(c) > 0.24], lambda c: min(wall(c), 1.2) + dice.uniform(0, 0.3)),
    }
    for kind in ("hut", "lookout", "cave", "camp", "ruins"):
        if kind in needs and kind not in there and not put(kind, *wants[kind]):
            said.append("Для входа в пещеру нет крутого склона. Прибавь перепад высот." if kind == "cave" else f"{TITLES[kind]}: не нашлось свободного места. Прибавь размер.")
    if dice.random() < 0.5 and "lookout" in needs:
        out.sort(key=lambda p: p["kind"] == "lookout")
    return out


def _trail(land: Land, a: Dict[str, Any], b: Dict[str, Any], worn: Dict[Cell, int], block: set, whim: Field, build: bool = False) -> List[List[float]]:
    """The way from a place to a place: along the slope and not up it; where a trail is there already, by it. ``build`` - a bridge and a cutting are made where there is no other way."""
    n, first, last = land.n, land.cell_of(a["x"], a["z"]), land.cell_of(b["x"], b["z"])
    heap, cost, came = [(0.0, first)], {first: 0.0}, {first: None}
    while heap:
        _, at = heapq.heappop(heap)
        if at == last:
            break
        gone, high = cost[at], land.at(*land.middle(at))
        for p, q in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            i, j = at[0] + p, at[1] + q
            if not (0 <= i < n and 0 <= j < n):
                continue
            hard = land.slope[j][i] >= STEEP or land.wet(i, j, WADE) or p and q and any(land.slope[y][x] >= STEEP or land.wet(x, y, WADE) for x, y in ((i, at[1]), (at[0], j)))
            if hard and not build:
                continue
            run = land.cell * math.hypot(p, q)
            rise = abs(land.at(*land.middle((i, j))) - high) / run
            now = gone + run * (max(0.4, 2 + 3 * whim(*land.middle((i, j)))) + 14 * rise * rise + 2 * land.slope[j][i]) * (0.55 if (i, j) in worn else 1.0) * (6 if (i, j) in block else 1) * (1.5 if land.wet(i, j, -0.35) else 1) * (7 if hard else 1)
            if now < cost.get((i, j), math.inf):
                cost[i, j], came[i, j] = now, at
                heapq.heappush(heap, (now + 0.55 * land.cell * math.dist((i, j), last), (i, j)))
    if last not in came:
        return []
    row, at = [], last
    while at is not None:
        row.append(at)
        at = came[at]
    row.reverse()
    points = [[a["x"], a["z"]], *(list(land.middle(c)) for c in row[1:-1]), [b["x"], b["z"]]]
    good = lambda line: build or all(land.slope[(c := land.cell_of(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))[1]][c[0]] < STEEP and not land.wet(*c, WADE) for p, q in zip(line, line[1:]) for t in (0, 0.5))
    for c in row:
        worn[c] = worn.get(c, 0) + 1
    # the steps of the net are not to be seen in a trail: fewer of its points, rounded, as long as it stays where one can walk
    ways = (ld.smooth([points[0], *points[2:-2:k], points[-1]] if len(points) > 5 else points, 2) for k in (4, 3, 2, 1))
    return ld.rounded(next((w for w in ways if good(w)), points))


def _trails(land: Land, places: List[Dict[str, Any]], block: set, dice: random.Random) -> List[Dict[str, Any]]:
    """The places are joined by the shortest net; the two ends of the map are joined too."""
    left, done, pairs = places[1:], places[:1], []
    while left:
        a, b = min(((p, q) for p in done for q in left), key=lambda e: math.dist((e[0]["x"], e[0]["z"]), (e[1]["x"], e[1]["z"])))
        pairs.append((a, b))
        left.remove(b)
        done.append(b)
    worn: Dict[Cell, int] = {}
    out, whim = [], _noise(dice, 55, 2)
    for a, b in pairs:
        points = _trail(land, a, b, worn, block, whim)
        if len(points) > 1:
            out.append({"id": f"trail-{len(out) + 1}", "between": [a["id"], b["id"]], "width": 1.6, "points": points})
    return out


# ---- the woods ---------------------------------------------------------------------------------------------------------------

def _woods(land: Land, share: float, wild: float, places: List[Dict[str, Any]], trails: List[Dict[str, Any]], dice: random.Random, want: Optional[Callable[[float, float], int]] = None, busy: Optional[Callable[[float, float], bool]] = None, most_of: float = 0.0) -> Dict[str, List[List[float]]]:
    """``want`` - what is drawn here: 1 a wood, 2 none, 0 as it comes; ``busy`` - where nothing grows; ``most_of`` - the part of the land that is drawn as a wood."""
    trees: List[List[float]] = []
    bushes: List[List[float]] = []
    rocks: List[List[float]] = []
    thick, size = _noise(dice, land.size * 0.2, 3), land.size
    step = max(4.2, math.sqrt(size * size * max(share, most_of, 0.02) / MOST_TREES) * 0.9)
    near: Dict[Cell, List[Tuple[Sequence[float], Sequence[float], float]]] = {}
    for t in trails:
        more = max(0.0, t["width"] / 2 - 0.8)
        for a, b in zip(t["points"], t["points"][1:]):
            for i in range(int((min(a[0], b[0]) - 3 - more) // 8), int((max(a[0], b[0]) + 3 + more) // 8) + 1):
                for j in range(int((min(a[1], b[1]) - 3 - more) // 8), int((max(a[1], b[1]) + 3 + more) // 8) + 1):
                    near.setdefault((i, j), []).append((a, b, more))

    def off(x: float, z: float) -> float:
        best = 9.0
        for (ax, az), (bx, bz), more in near.get((int(x // 8), int(z // 8)), ()):
            run = (bx - ax) ** 2 + (bz - az) ** 2
            t = min(1.0, max(0.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / run)) if run else 0.0
            best = min(best, math.hypot(x - ax - (bx - ax) * t, z - az - (bz - az) * t) - more)
        return best
    n = int(size / step)
    marks = sorted((thick((i + 0.5) * step, (j + 0.5) * step), i, j) for i in range(n) for j in range(n))
    line = marks[int((1 - share) * (len(marks) - 1))][0] if share > 0 else 9.0
    for v, i, j in sorted(marks, key=lambda m: (m[2], m[1])):
        x, z = (i + dice.uniform(0.1, 0.9)) * step, (j + dice.uniform(0.1, 0.9)) * step
        roll, tall = dice.random(), dice.uniform(0.8, 1.35)
        a, b = land.cell_of(x, z)
        if land.wet(a, b, -0.15) or min(x, z, size - x, size - z) < 2 or off(x, z) < 1.9 or any(math.dist((x, z), (p["x"], p["z"])) < GLADE[p["kind"]] for p in places) or busy and busy(x, z):
            continue
        drawn = want(x, z) if want else 0
        if drawn == 2:
            continue
        slope = land.slope[b][a]
        if slope > FACE * 0.8 or roll < 0.018 + 0.05 * min(1.0, slope / FACE):
            if roll < 0.35:
                rocks.append([r2(x), r2(z), r2(dice.uniform(0.6, 2.2)), dice.randrange(360)])
        elif (v >= line or drawn) and roll < 0.92:
            trees.append([r2(x), r2(z), r2(1.75 * tall)])
        elif share > 0 and (v > line - 0.12 and roll < 0.35 or roll < 0.1 * wild):
            bushes.append([r2(x), r2(z), r2(0.75 * tall)])
    for rows, most in ((trees, MOST_TREES), (bushes, 160), (rocks, 160)):
        while len(rows) > most:
            rows.pop(dice.randrange(len(rows)))
    return {"trees": trees, "bushes": bushes, "rocks": rocks}


# ---- what a maker is -----------------------------------------------------------------------------------------------------------

def _roomy(land: Land) -> bool:
    """One can walk over most of the dry land and there is room on it for the places."""
    dry, first = sum(not land.wet(i, j) for j in range(land.n) for i in range(land.n)), next(iter(land.pieces()), [])
    return len(first) > max(0.5 * dry, 0.14 * land.n ** 2)


def make(rules: Dict[str, Any], setting: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any]) -> Dict[str, Any]:
    dice = {k: random.Random(f"{seed}:{layout}:{k}") for k in ("ways", "woods")}
    size, needs, said = float(rules["size"]), rules["needs"], []
    if keep.get("land"):
        rows, level = keep["land"]["heights"], keep["land"]["level"]
        land = Land(size, rows, level)
    else:
        relief = float(rules["relief"])
        for n in range(7):      # a high mountain on a small place is a wall: it is made lower until there is where to walk
            rows, level = _raise(layout, size, relief, "water" in needs, random.Random(f"{seed}:{layout}:land"))
            for _ in range(3):
                land = Land(size, rows, level)
                if good := _roomy(land):
                    break
                rows = _soften(rows, level)
            if good:
                break
            relief *= 0.75
        if n:
            said.append(f"Перепад высот убавлен до {relief:.0f} м: на таком месте склоны вышли бы отвесными.")
    if keep.get("ways"):
        places, trails = keep["ways"]["places"], keep["ways"]["trails"]
    else:
        block = {land.cell_of(t[0], t[1]) for name in ("trees", "rocks") for t in keep.get("woods", {}).get(name, [])}
        places = _places(land, needs, dice["ways"], said)
        trails = _trails(land, places, block, dice["ways"])
    woods = keep.get("woods") or _woods(land, float(rules["woods"]) / 100, setting.get("wild", 0.5), places, trails, dice["woods"])
    return {"size": size, "layout": layout, "heights": rows, "level": level, "places": places, "trails": trails, **woods, "said": said}


def held(plan: Dict[str, Any], parts: Sequence[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if "land" in parts:
        out["land"] = {"heights": plan["heights"], "level": plan["level"]}
    if "ways" in parts:
        out["ways"] = {"places": plan["places"], "trails": plan["trails"]}
    if "woods" in parts:
        out["woods"] = {k: plan[k] for k in ("trees", "bushes", "rocks")}
    return out


def frame(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {"size": plan["size"]}


def lost(plan: Dict[str, Any]) -> List[str]:
    """The places no trail leads to from the beginning of the way."""
    seen, more = {plan["places"][0]["id"]}, True
    while more:
        more = False
        for t in plan["trails"]:
            if len(seen & set(t["between"])) == 1:
                seen |= set(t["between"])
                more = True
    return [f"Тропа не доходит: {p['name']}" for p in plan["places"] if p["id"] not in seen]


def facts(plan: Dict[str, Any]) -> List[List[str]]:
    land = Land(plan["size"], plan["heights"], plan["level"])
    every = [v for row in plan["heights"] for v in row]
    wet = sum(land.wet(i, j) for j in range(land.n) for i in range(land.n))
    far = sum(math.dist(a, b) for t in plan["trails"] for a, b in zip(t["points"], t["points"][1:]))
    return [["Места", str(len(plan["places"]))], ["Тропы", f"{far:.0f} м"], ["Размер", size(plan)], ["Перепад высот", f"{(max(every) - min(every)) / 100:.0f} м"], ["Вода", f"{round(100 * wet / land.n ** 2)} %"], ["Деревья", str(len(plan["trees"]))]]


def size(plan: Dict[str, Any]) -> str:
    return f"{plan['size']:.0f} × {plan['size']:.0f} м"


def _under(tri: Sequence[Sequence[float]], level: Sequence[float]) -> List[Tuple[List[float], List[float], List[float]]]:
    """The part of a triangle of the ground that is under water, as the surface of that water: the shore goes where the ground comes out. ``level`` - how high the water stands over every corner."""
    out: List[List[float]] = []
    for a, b, p, q in zip(tri, (*tri[1:], tri[0]), level, (*level[1:], level[0])):
        if a[1] < p:
            out.append([a[0], p, a[2]])
        if (a[1] < p) != (b[1] < q):
            t = (p - a[1]) / (b[1] - a[1] - q + p)
            out.append([a[0] + (b[0] - a[0]) * t, p + (q - p) * t, a[2] + (b[2] - a[2]) * t])
    return [(out[0], out[k], out[k + 1]) for k in range(1, len(out) - 1)]


def _draped(land: Land, points: Sequence[Sequence[float]], width: float, lift: float) -> List[Tuple[List[float], List[float], List[float]]]:
    """A trail as triangles that lie on the ground."""
    fine: List[List[float]] = [list(points[0])]
    for a, b in zip(points, points[1:]):
        n = max(1, math.ceil(math.dist(a, b) / (land.cell / 3)))
        fine += [[a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n] for k in range(1, n + 1)]
    left, right = ld.strip_of(fine, width)
    on = lambda p: [p[0], land.at(p[0], p[1]) + lift, p[1]]
    mid = [on(p) for p in fine]
    sides = [[on(p) for p in side] for side in (left, right)]
    out = []
    for k in range(len(fine) - 1):
        for side in sides:
            out += [(side[k], side[k + 1], mid[k]), (side[k + 1], mid[k + 1], mid[k])]
    return out


def build(plan: Dict[str, Any], setting: Dict[str, Any], scene: Scene, inside: bool = True) -> Dict[str, Any]:
    half, land = plan["size"] / 2, Land(plan["size"], plan["heights"], plan["level"], plan.get("top"))
    c, rows = land.cell, land.rows
    corner = lambda i, j: [i * c - half, rows[j][i] / 100, j * c - half]
    away = lambda p: [p[0] - half, p[1], p[2] - half]
    halves = lambda i, j: (((i, j), (i + 1, j), (i, j + 1)), ((i + 1, j + 1), (i, j + 1), (i + 1, j)))      # a square of the net is two triangles
    scene.surface("ground", "Ground", "Terrain", [[corner(*q) for q in t] for j in range(land.n) for i in range(land.n) for t in halves(i, j)], "grass")
    if land.level is not None or land.top:
        high = (lambda i, j: None if land.top[j][i] is None else land.top[j][i] / 100) if land.top else (lambda i, j: land.level)
        wet = [t for j in range(land.n) for i in range(land.n) if land.wet(i, j, 0) for tri in halves(i, j) if None not in (tops := [high(*q) for q in tri]) for t in _under([corner(*q) for q in tri], tops)]
        scene.surface("water", "Water", "Water_1", wet, "water")
    for t in plan["trails"]:
        scene.surface(t["id"], "Trails", f"Path_{t['id'].split('-')[1]}", [tuple(away(p) for p in tri) for tri in _draped(land, t["points"], t["width"], LEVELS["path"] + 0.03)], "path")
    leads = {p["id"]: next((q for t in plan["trails"] if p["id"] in t["between"] for q in [t["points"][1] if t["between"][0] == p["id"] else t["points"][-2]]), None) for p in plan["places"]}
    plans: Dict[str, Any] = {}
    on = lambda bx, bz: r2(land.at(bx + half, bz + half))
    for p in plan["places"]:
        x, z, y = r2(p["x"] - half), r2(p["z"] - half), land.at(p["x"], p["z"])
        if p["kind"] != "hut":       # a house is a place by itself
            scene.point(p["id"], p["kind"], p["name"], x, y, z)
        q = leads.get(p["id"]) or [half, half]
        look = math.atan2(q[0] - p["x"], q[1] - p["z"])      # to the trail
        fx, fz = math.sin(look), math.cos(look)
        yaw = round(math.degrees(look)) % 360
        if p["kind"] == "hut":
            plans.update(_hut(scene, land, p, half, yaw, setting, inside, 1 + len(plan.get("houses") or ())))
        elif p["kind"] == "camp":
            scene.thing("camp-fire", "Camp", "Campfire", "campfire", x, z, 0, [1.0, 0.4, 1.0], y)
            for k, (a, kind, name, box, far) in enumerate(((100, "bench", "Bench_1", [1.5, 0.45, 0.4], 2.2), (180, "bench", "Bench_2", [1.5, 0.45, 0.4], 2.2), (235, "tent", "Tent", [2.2, 1.7, 2.8], 4.8)), 1):
                t = look + math.radians(a)
                bx, bz = r2(x + math.sin(t) * far), r2(z + math.cos(t) * far)
                scene.thing(f"camp-{k}", "Camp", name, kind, bx, bz, round(math.degrees(t) + 180) % 360, box, on(bx, bz))
        elif p["kind"] == "lookout":
            scene.thing("lookout-bench", "Lookout", "Bench", "bench", bx := r2(x - fx * 2), bz := r2(z - fz * 2), yaw, [1.5, 0.8, 0.5], on(bx, bz))
        elif p["kind"] == "cave":
            scene.thing("cave-mouth", "Cave", "Cave_Entrance", "cave", bx := r2(x - fx * 2.5), bz := r2(z - fz * 2.5), yaw, [3.0, 2.6, 1.6], on(bx, bz))
        elif p["kind"] == "ruins":
            dice = random.Random(f"{scene.seed}:ruins")
            for k, (sx, sz, w, d) in enumerate(((-4, 0, 0.5, 6), (0, 3.4, 5, 0.5), (4, 1.2, 0.5, 3), (-1.8, -3.2, 2.4, 0.5), (1.0, 0.2, 0.7, 0.7)), 1):
                bx, bz, high = x + sx, z + sz, dice.uniform(0.7, 2.6)
                low = min(land.at(bx + half + i * w / 2, bz + half + j * d / 2) for i in (-1, 1) for j in (-1, 1))
                scene.box(f"ruins-{k}", "Ruins", f"Wall_{k}", [r2(bx - w / 2), r2(bz - d / 2), r2(bx + w / 2), r2(bz + d / 2)], r2(low - 0.2), r2(low + high), "stone")
    for name, group, title, kind, shape in (("trees", "Trees", "Tree", "tree", lambda r: [2 * r, 3 * r, 2 * r]), ("bushes", "Bushes", "Bush", "bush", lambda r: [2 * r, 1.6 * r, 2 * r]), ("rocks", "Rocks", "Rock", "rock", lambda r: [r, 0.7 * r, r])):
        for n, (x, z, r, *turn) in enumerate(plan[name], 1):
            scene.thing(f"{kind}-{n}", group, f"{title}_{n}", kind, r2(x - half), r2(z - half), turn[0] if turn else (n * 47) % 360, shape(r), r2(land.at(x, z) - 0.05))
    return plans


def _hut(scene: Scene, land: Land, p: Dict[str, Any], half: float, yaw: int, setting: Dict[str, Any], inside: bool, n: int = 1) -> Dict[str, Any]:
    """A house on a slope stands on a base: its floor is over the highest corner, a step from the ground at the most. ``n`` - its number among the houses of the map."""
    yaw = round(yaw / 90) % 4 * 90
    w, d = (7.0, 6.0) if yaw % 180 == 0 else (6.0, 7.0)
    x, z = r2(p["x"] - half), r2(p["z"] - half)
    b = [r2(x - w / 2), r2(z - d / 2), r2(x + w / 2), r2(z + d / 2)]
    every = [land.at(u + half, v + half) for u in (b[0], x, b[2]) for v in (b[1], z, b[3])]
    group, floor = f"House_{n:02d}", r2(max(every) + 0.05)
    shell(scene, group, f"house-{n}", "Building", b, r2(floor + homes.STOREY), 1, setting["roof"], yaw, r2(min(every) - 0.3))
    plan = homes.furnish(7.0, 6.0, 1, f"{scene.seed}:hut") if inside else None
    if not plan:
        return {}
    changes, _ = homes.placed(plan, x, z, yaw, floor)
    return {group: {"title": TITLES["hut"], "changes": changes}}


__all__ = ["LAYOUTS", "NEEDS", "PARTS", "Land", "build", "facts", "frame", "held", "lost", "make", "size"]
