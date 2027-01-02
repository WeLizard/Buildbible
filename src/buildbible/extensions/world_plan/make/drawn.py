"""A place made by a drawing (V-209): what is drawn stays where it is, what is not drawn is thought up, in nine ways.

The drawing (``sketch.py``) says heights, water, roads, woods, houses and places. The heights nobody drew come from the maker of
open country and are bent to meet the drawn ones at their edge, so there is no step between the two. A river is led down from its
source: its water never goes up, its banks stand over it. Where no water is drawn it runs where the land itself sends it. A road
is laid level across, by a bridge over water. Houses stand in the painted quarter along its streets; a single dab is one house.

Heights are metres in the work and centimetres in the plan; x and z from the corner of the map, as in ``wilds.py``.
"""
from __future__ import annotations

import heapq
import math
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import homes, settle, wilds
from . import land as ld
from . import sketch as sk
from .land import r2
from .scene import LEVELS, Scene, fence, shell

Cell = Tuple[int, int]

TITLE, SIGN, EXAMPLE = "По рисунку", "pencil", "холмы вокруг, густой лес, смотровая площадка"
NUMBERS = [{"id": "relief", "title": "Перепад высот, где не нарисовано", "min": 0, "max": 80, "step": 5, "value": 20, "unit": "м", "words": {5: ["ровн*", "полог*", "flat"], 50: ["гор", "горы", "горн*", "крут*", "скал*", "mountain*"]}, "count": []},
           {"id": "woods", "title": "Лес, где не нарисован", "min": 0, "max": 100, "step": 10, "value": 30, "unit": "%", "words": {0: ["без леса", "пустын*", "степь", "степи", "desert*"], 80: ["густ*", "дремуч*", "чащ*", "dense"]}, "count": ["%"]},
           {"id": "density", "title": "Плотность домов", "min": 10, "max": 100, "step": 5, "value": 80, "unit": "%", "words": {95: ["тесн*", "плотн*"], 30: ["просторн*", "редк*", "sparse"]}, "count": []}]
# how the empty is filled: the lie of the land, its height, woods, houses
FILL = {"calm": ("Ровно вокруг", "hills", 0.25, 1.0, 1.0), "hills": ("Холмы вокруг", "hills", 1.0, 1.0, 1.0), "ridge": ("Хребет рядом", "ridge", 1.5, 1.1, 0.9), "bowl": ("В чаше гор", "lake", 1.5, 1.0, 1.0), "slope": ("На склоне", "coast", 1.2, 1.0, 0.9),
        "plateau": ("На плато", "plateau", 1.0, 0.8, 1.0), "wood": ("Глухой лес", "hills", 0.7, 2.2, 0.7), "open": ("Открытое место", "hills", 0.5, 0.35, 1.0), "dense": ("Тесный посёлок", "hills", 0.5, 0.8, 1.5)}
LAYOUTS = {k: v[0] for k, v in FILL.items()}
PARTS = {"land": "Рельеф и вода", "homes": "Дороги и дома", "ways": "Тропы и места", "woods": "Лес и камни"}
WITH = {"homes": ["land"], "ways": ["land", "homes"], "woods": ["land", "homes"]}
INSIDE, OPENS = "Сделать этажи и комнаты внутри домов", "district"
NEEDS = {**wilds.NEEDS, "water": "Река или озеро, если вода не нарисована"}
USUAL = ["water", "lookout"]
OF_WORDS = wilds.OF_WORDS
PLACES = wilds.TITLES

ONE = 260.0           # a painted spot smaller than this, in square metres, is one house
DEEPEST = 1.7
OVER = 0.25           # the banks stand over the water
DECK = 0.55           # and a bridge
NET = 5.0             # so near to a road a place is by it
STEEP_LOT = 0.6
YARD = 9.0


def _np():
    import numpy
    return numpy


def _blur(a, sigma: float):
    np = _np()
    r = max(1, int(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in (0, 1):
        a = np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), axis, a)
    return a


def _grid(rows: Sequence[str], marks: str = "1"):
    np = _np()
    return np.array([[c in marks for c in r] for r in rows])


def _far(mask):
    """How far every square is from the nearest marked one, in squares."""
    np = _np()
    n = len(mask)
    if not mask.any():
        return np.full(mask.shape, 1e6)
    d = (np.arange(n)[:, None] - np.arange(n)[None, :]) ** 2
    row = np.stack([np.where(line, d, 10 ** 9).min(1) for line in mask])
    return np.sqrt(np.stack([(row[:, i][None, :] + d).min(1) for i in range(n)], 1))


def _at_corners(a, n: int):
    """A layer of the drawing, a value in the middle of every square, at the corners of the net."""
    np = _np()
    at = np.clip(np.arange(n + 1) * len(a) / n - 0.5, 0, len(a) - 1)
    low = np.minimum(at.astype(int), len(a) - 2)
    part = at - low
    rows = a[low] * (1 - part)[:, None] + a[low + 1] * part[:, None]
    return rows[:, low] * (1 - part) + rows[:, low + 1] * part


def _parts(mask) -> List[List[Cell]]:
    """The spots of a layer, their squares as (i, j), the largest first."""
    left, out = {(int(i), int(j)) for j, i in zip(*mask.nonzero())}, []
    while left:
        row = [left.pop()]
        for i, j in row:
            for c in ((i + p, j + q) for p in (-1, 0, 1) for q in (-1, 0, 1)):
                if c in left:
                    left.remove(c)
                    row.append(c)
        out.append(row)
    return sorted(out, key=lambda r: (-len(r), min(r)))


# ---- the lie of the land -----------------------------------------------------------------------------------------------

def _lie(s: Dict[str, Any], layout: str, relief: float, n: int, seed: str):
    """The drawn heights, and round them invented ones that meet them at the edge."""
    np = _np()
    shape = FILL[layout]
    made, _ = wilds._raise(shape[1], s["size"], max(1.0, relief * shape[2]), False, random.Random(f"{seed}:land"), n)
    h = np.array(made, float) / 100
    told = np.array([[math.nan if v is None else v for v in r] for r in s["heights"]], float)
    known = ~np.isnan(told)
    if not known.any():
        return h - h.min(), np.zeros_like(h, bool)
    sigma = max(0.9, sk.SIDE / n * 0.6)
    weight = _blur(known.astype(float), sigma)
    full = _blur(np.where(known, told, 0), sigma) / np.maximum(weight, 1e-9)
    sampled = lambda a: _at_corners(a, n)
    # the nearest known height where a corner only touches what is drawn
    here = sampled(weight) > 0.5
    if not here.any():
        here = sampled(weight) >= sampled(weight).max() * 0.9
    want = sampled(np.where(weight > 1e-3, full, 0) * weight) / np.maximum(sampled(weight), 1e-9)
    grain, high = wilds._noise(random.Random(f"{seed}:grain"), s["size"] * 0.07, 2), 0.018 * max(4.0, float(want[here].max() - want[here].min()))
    rough = np.array([[high * grain(i * s["size"] / n, j * s["size"] / n) for i in range(n + 1)] for j in range(n + 1)])
    off = np.where(here, want - h, 0)
    off[~here] = off[here].mean()
    for _ in range(900):        # a skin stretched over the rim of what is drawn
        p = np.pad(off, 1, mode="edge")
        off = np.where(here, off, (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 4)
    whole = h + off
    if not here.all():          # the two meet without a crease
        rim = np.exp(-((_far(here) + _far(~here) - 1) / 4) ** 2)
        whole = whole * (1 - rim) + _blur(whole, 2.2) * rim
    return whole + rough, here


def _runs(h, dice: random.Random):
    """Where the land itself sends the water: the deepest hollow becomes a lake, the greatest stream a river. Corners as a mask."""
    np = _np()
    n = len(h)
    full, came, order, heap = h.copy(), {}, [], []
    done = np.zeros_like(h, bool)
    for k in range(n):
        for c in ((k, 0), (k, n - 1), (0, k), (n - 1, k)):
            if not done[c[1], c[0]]:
                done[c[1], c[0]] = True
                heapq.heappush(heap, (float(h[c[1], c[0]]), c))
    while heap:
        high, (i, j) = heapq.heappop(heap)
        order.append((i, j))
        for p, q in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            a, b = i + p, j + q
            if 0 <= a < n and 0 <= b < n and not done[b, a]:
                done[b, a] = True
                full[b, a] = max(h[b, a], high + 1e-4)
                came[a, b] = (i, j)
                heapq.heappush(heap, (float(full[b, a]), (a, b)))
    flow: Dict[Cell, int] = {c: 1 for c in order}
    for c in reversed(order):
        if c in came:
            flow[came[c]] += flow[c]
    lake = np.zeros_like(h, bool)
    hollow = _parts(full - h > 0.5)
    if hollow and len(hollow[0]) > 0.008 * n * n:
        spot = hollow[0]
        low, rim = min(h[j, i] for i, j in spot), max(full[j, i] for i, j in spot)
        level = low + min(4.0, 0.7 * (rim - low))
        for i, j in spot:
            lake[j, i] = h[j, i] < level
    mid = (np.arange(sk.SIDE) + 0.5) / sk.SIDE * (n - 1)
    near = np.rint(mid).astype(int)
    out = lake[near][:, near]
    mouth = max((c for c in order if c not in came), key=lambda c: (flow[c], c))
    if not lake.any() or flow[mouth] > 0.3 * n * n and dice.random() < 0.7:
        up: Dict[Cell, List[Cell]] = {}
        for c, to in came.items():
            up.setdefault(to, []).append(c)
        at, least, way = mouth, max(0.012 * n * n, 0.06 * flow[mouth]), []
        while at is not None and flow[at] > least:
            way.append(at)
            at = max(up.get(at, ()), key=lambda c: (flow[c], c), default=None)
        soft = [[sum(c[a] for c in row) / len(row) for a in (0, 1)] for k in range(len(way)) for row in [way[max(0, k - min(k, 4, len(way) - 1 - k)):k + min(k, 4, len(way) - 1 - k) + 1]]]
        v, u = mid[:, None], mid[None, :]
        for c, (i, j) in zip(way, soft):        # it grows as it goes
            out |= np.hypot(u - i, v - j) < 0.7 + 0.014 * n * math.sqrt(flow[c] / flow[mouth])
    return out


def _waters(h, mask, size: float):
    """The land with the waters let into it, and how high every water stands. A lake is level; a river goes down to where it leaves and never up.
    The shore is a line of its own and not the edge of the squares: the ground comes out of the water where the drawn water ends."""
    np = _np()
    n, top = len(h), np.full_like(h, math.nan)
    h, cell, dot = h.copy(), size / (len(h) - 1), size / sk.SIDE
    if not mask.any():
        return h, top
    wider = max(0.0, 0.75 * cell - dot / 2)         # a thin stream does not fall between the corners
    off = _at_corners(_blur((_far(mask) - _far(~mask)) * dot, 1.1), n - 1) - wider       # metres to the shore, less than nothing in the water
    wet = off < 0
    near = lambda i, j: [(i + p, j + q) for p, q in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)) if 0 <= i + p < n and 0 <= j + q < n]
    low, far = h, max(3, round(20 / cell))          # the lowest ground by every corner: water lies there and not half way up the slope
    for axis in (0, 1):
        row = np.pad(low, [(far, far) if k == axis else (0, 0) for k in (0, 1)], mode="edge")
        low = np.min([np.take(row, range(k, k + n), axis) for k in range(2 * far + 1)], 0)
    low = _blur(low, 1.5)
    for spot in _parts(wet):
        inside = set(spot)
        shore = {c for q in spot for c in near(*q) if c not in inside}
        if not shore:
            shore = inside
        bank, deep, ring = {}, {}, [c for c in spot if any(q not in inside for q in near(*c))] or spot
        for c in ring:
            bank[c] = float(low[c[1], c[0]])
            deep[c] = 1
        front = ring
        while front:
            fresh: Dict[Cell, List[float]] = {}
            for c in front:
                for q in near(*c):
                    if q in inside and q not in bank:
                        fresh.setdefault(q, []).append(bank[c])
            for q, v in fresh.items():
                bank[q], deep[q] = sum(v) / len(v), deep[front[0]] + 1
            front = list(fresh)
        wide = max(deep.values())
        if len(spot) / (2 * wide) < 5 * wide:        # as broad as it is long: a lake
            level = sorted(h[q[1], q[0]] for q in shore)[len(shore) // 20]
            stands = {c: level - OVER for c in spot}
        else:
            edge = [c for c in spot if min(c) == 0 or max(c) == n - 1]
            mouth = min(edge or spot, key=lambda c: (bank[c], c))
            order, came = [mouth], {mouth: None}
            for c in order:
                for q in near(*c):
                    if q in inside and q not in came:
                        came[q] = c
                        order.append(q)
            stands = {c: bank[c] for c in spot}
            for c in reversed(order):        # no water is higher than the banks above it
                if came[c] is not None:
                    stands[came[c]] = min(stands[came[c]], stands[c])
            for _ in range(12):
                stands = {c: (2 * stands[c] + sum(v := [stands[q] for q in near(*c) if q in inside])) / (2 + len(v)) for c in spot}
            stands = {c: min(stands[c], bank[c]) - OVER for c in spot}
        for (i, j), y in stands.items():
            h[j, i] = min(h[j, i], y - min(DEEPEST, 0.55 * -off[j, i]))
            top[j, i] = y
        seen, front = {**stands}, list(spot)
        for step in range(1, 15):       # the banks: over the water and not too steep to come down
            fresh = {}
            for c in front:
                for q in near(*c):
                    if q not in seen:
                        fresh.setdefault(q, []).append(seen[c])
            for (i, j), v in fresh.items():
                if wet[j, i]:
                    continue
                y = sum(v) / len(v)
                seen[i, j] = y
                h[j, i] = max(min(h[j, i], y + 0.5 * off[j, i] + 0.012 * off[j, i] ** 2), y + min(OVER, 0.4 * off[j, i]) if step < 4 else -math.inf)
                if step <= 2:
                    top[j, i] = y if math.isnan(top[j, i]) else min(top[j, i], y)
            front = [c for c in fresh if c in seen]
    return h, top


# ---- roads, streets and houses ------------------------------------------------------------------------------------------

def _fine(points: Sequence[Sequence[float]], step: float = 1.0) -> List[List[float]]:
    out = [[*points[0]]]
    for a, b in zip(points, points[1:]):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [[a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n] for k in range(1, n + 1)]
    return out


def _long(points: Sequence[Sequence[float]]) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def _lines(s: Dict[str, Any], setting: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The drawn lines as roads in metres: a hand trembles, a road does not; an end near the edge or near another road comes up to it."""
    size, out = s["size"], []
    for r in s["roads"]:
        line = [[u * size, v * size] for u, v in r["points"]]
        line = [p for k, p in enumerate(line) if not k or math.dist(p, line[k - 1]) > 0.3]
        if len(line) < 2 or _long(line) < 4:
            continue
        line = settle._thin(line, 1.1) if len(line) > 2 else line
        for end in (0, -1):
            x, z = line[end]
            side = min((x, 0, 0.0), (size - x, 0, size), (z, 1, 0.0), (size - z, 1, size))
            if side[0] < 0.035 * size:
                line[end] = [side[2], z] if side[1] == 0 else [x, side[2]]
                continue
            other = min((p for q in out for p in _fine(q["points"], 2)), key=lambda p: math.dist(p, (x, z)), default=None)
            if other and 0.1 < math.dist(other, (x, z)) < 9:
                line = [*line, other] if end else [other, *line]
        wide = {"main": setting["road"][0], "side": setting["road"][1], "trail": 1.6}[r["kind"]]
        out.append({"id": "", "kind": r["kind"], "width": wide, "points": ld.rounded(ld.smooth(line, 2) if len(line) > 2 else line)})
    return out


def _streets(spot: List[Cell], size: float, roads: List[Dict[str, Any]], shut, setting: Dict[str, Any], dice: random.Random) -> List[Dict[str, Any]]:
    """Streets for a painted quarter that has too few of its own: one along it, others across."""
    c, inside = size / sk.SIDE, set(spot)
    has = lambda x, z: (int(x / c), int(z / c)) in inside and not shut(x, z)
    there = [p for r in roads if r["kind"] != "trail" for p in _fine(r["points"], 2) if (int(p[0] / c), int(p[1] / c)) in inside]
    if there and sum(min(math.dist(p, ((i + 0.5) * c, (j + 0.5) * c)) for p in there[::3]) > 27 for i, j in spot[::7]) < 0.2 * len(spot[::7]):
        return []
    mx, mz = sum(p[0] for p in spot) / len(spot), sum(p[1] for p in spot) / len(spot)
    xx, zz, xz = (sum(f(p) for p in spot) for f in (lambda p: (p[0] - mx) ** 2, lambda p: (p[1] - mz) ** 2, lambda p: (p[0] - mx) * (p[1] - mz)))
    turn = 0.5 * math.atan2(2 * xz, xx - zz)
    straight = round(turn / (math.pi / 2)) * math.pi / 2
    turn = (turn if abs(turn - straight) < 0.3 else straight) + dice.uniform(-0.12, 0.12)      # the grounds of houses lie along the sides of the map: by a slanting street half of them do not fit
    if abs(xx - zz) + abs(xz) < 0.12 * (xx + zz):       # as broad as long: any way is good
        turn = dice.choice((0, math.pi / 2)) + dice.uniform(-0.2, 0.2)
    ux, uz = math.cos(turn), math.sin(turn)
    mid = min((p for p in spot if has((p[0] + 0.5) * c, (p[1] + 0.5) * c)), key=lambda p: math.dist(p, (mx, mz)), default=None)
    if mid is None:
        return []
    x0, z0 = (mid[0] + 0.5) * c, (mid[1] + 0.5) * c
    along = [((p[0] + 0.5) * c - x0) * ux + ((p[1] + 0.5) * c - z0) * uz for p in spot]
    across = [-((p[0] + 0.5) * c - x0) * uz + ((p[1] + 0.5) * c - z0) * ux for p in spot]

    def run(x: float, z: float, a: float, b: float, far: float, bend: float = 0.0) -> List[List[float]]:
        out = []
        for k in range(int(far / 2) + 1):
            t = 2 * k
            p = [x + a * t - b * bend * math.sin(t / max(far, 1) * math.pi), z + b * t + a * bend * math.sin(t / max(far, 1) * math.pi)]
            if k and not has(*p):
                break
            out.append(p)
        return out
    made: List[Dict[str, Any]] = []
    put = lambda kind, line: made.append({"id": "", "kind": kind, "width": setting["road"][0 if kind == "main" else 1], "points": ld.rounded(ld.smooth([line[0], *line[2:-2:4], line[-1]], 1) if len(line) > 6 else [line[0], line[-1]])}) if _long(line) > 12 else None
    if there:       # a road goes through it already: the others go off it
        base = min(there, key=lambda p: math.dist(p, (x0, z0)))
        k = there.index(base)
        q = there[min(len(there) - 1, k + 4)] if k + 4 < len(there) else there[max(0, k - 4)]
        d = math.dist(base, q) or 1
        ux, uz = (q[0] - base[0]) / d, (q[1] - base[1]) / d
        spine = there
    else:
        bend = dice.uniform(-0.08, 0.08) * (max(along) - min(along))
        back, ahead = run(x0, z0, -ux, -uz, -min(along), bend), run(x0, z0, ux, uz, max(along), bend)
        spine = [*back[::-1], *ahead[1:]]
        put("main", spine)
    if max(across) - min(across) > 46:
        gap = dice.uniform(38, 54)
        at, walked = dice.uniform(0.25, 0.6) * gap, 0.0
        for a, b in zip(spine, spine[1:]):
            step = math.dist(a, b)
            walked += step if step < 6 else 0
            if walked >= at:
                at += gap * dice.uniform(0.85, 1.2)
                wind = dice.uniform(-0.15, 0.15)
                ca, cb = math.cos(wind), math.sin(wind)
                nx, nz = (-uz, ux) if min(abs(ux), abs(uz)) < 0.35 else ((1.0, 0.0) if abs(uz) > abs(ux) else (0.0, 1.0))
                nx, nz = nx * ca - nz * cb, nz * ca + nx * cb
                for side in (1, -1):
                    put("side", run(*b, nx * side, nz * side, max(map(abs, across)), dice.uniform(-3, 3)))
    return made


def _grade(h, top, roads: List[Dict[str, Any]], cell: float):
    """Roads are level across: the land by them is filled up and cut. Returns the land and how much of every corner belongs to a road."""
    np = _np()
    n, part = len(h), np.zeros_like(h)
    if not roads:
        return h, part
    at = lambda x, z: _between(h, x / cell, z / cell)
    dots, deck = [], np.where(np.isnan(top) | (h > np.nan_to_num(top)), -1e3, np.nan_to_num(top) + DECK)
    for r in roads:
        line = _fine(r["points"])
        ys = [max(at(*p), _between(deck, p[0] / cell, p[1] / cell)) for p in line]       # over water it goes as its bridge
        flat = [sum(ys[max(0, k - 7):k + 8]) / len(ys[max(0, k - 7):k + 8]) for k in range(len(ys))]
        dots += [(x, z, y, r["width"] / 2) for (x, z), y in zip(line, flat)]
    dots = np.array(dots)
    zs, xs = np.mgrid[0:n, 0:n] * cell
    best, to = np.full_like(h, 1e9), np.zeros_like(h)
    for k in range(0, len(dots), 200):
        d = np.hypot(xs[..., None] - dots[k:k + 200, 0], zs[..., None] - dots[k:k + 200, 1]) - dots[k:k + 200, 3]
        i = d.argmin(-1)
        d = np.take_along_axis(d, i[..., None], -1)[..., 0]
        to = np.where(d < best, dots[k:k + 200, 2][i], to)
        best = np.minimum(best, d)
    t = np.clip((best - 0.5 * cell) / max(11.0, 3 * cell), 0, 1)
    part = 1 - t * t * (3 - 2 * t)
    part[~np.isnan(top) & (h < np.nan_to_num(top, nan=-1e9))] = 0         # the bed stays under the bridge
    dry = ~np.isnan(top) & (part > 0)
    made = h * (1 - part) + to * part
    return np.where(dry, np.maximum(made, np.minimum(h, np.nan_to_num(top) + OVER)), made), part       # and no bank is cut down to the water


def _between(h, u: float, v: float) -> float:
    n = len(h) - 1
    u, v = min(n - 1e-6, max(0.0, u)), min(n - 1e-6, max(0.0, v))
    i, j = int(u), int(v)
    s, t = u - i, v - j
    return float((h[j, i] * (1 - s) + h[j, i + 1] * s) * (1 - t) + (h[j + 1, i] * (1 - s) + h[j + 1, i + 1] * s) * t)


def _spread(mask, sheet, size: float) -> List[int]:
    """A square mask over the whole map as the squares of a sheet, whose middle is the middle of the map."""
    m = len(mask)
    rows, c = [], size / m
    for row in mask:
        bits, k = 0, 0
        while k < m:
            if row[k]:
                a = k
                while k < m and row[k]:
                    k += 1
                i0, i1 = max(0, math.ceil((a * c - size / 2 - sheet.x0) / sheet.cell - 0.5)), min(sheet.w - 1, math.floor((k * c - size / 2 - sheet.x0) / sheet.cell - 0.5))
                if i1 >= i0:
                    bits |= (1 << i1 + 1) - (1 << i0)
            k += 1
        rows.append(bits)
    return [rows[min(m - 1, max(0, int((sheet.z0 + (j + 0.5) * sheet.cell + size / 2) / c)))] for j in range(sheet.h)]


def _homes(s: Dict[str, Any], rules: Dict[str, Any], setting: Dict[str, Any], roads: List[Dict[str, Any]], land: wilds.Land, spots: List[List[Cell]], more: float, seed: str, said: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """Houses in the painted quarters and on the single dabs, and the paths from their doors."""
    size, c, half, d = s["size"], s["size"] / sk.SIDE, s["size"] / 2, random.Random(f"{seed}:homes")
    town = settle.Town({"size": size, "density": min(100.0, rules["density"] * more), "houses": 0, "needs": []}, setting, "mixed", 0, {})
    town.dice = {k: random.Random(f"{seed}:town:{k}") for k in town.dice}
    moved = lambda line, by: [[r2(p[0] + by), r2(p[1] + by)] for p in line]
    bad = [[land.wet(i, j) or land.slope[j][i] > STEEP_LOT for i in range(land.n)] for j in range(land.n)]
    town.wet = _spread([[land.wet(i, j) for i in range(land.n)] for j in range(land.n)], town.land.sheet, size)
    quarter = [[False] * sk.SIDE for _ in range(sk.SIDE)]
    fixed: List[Dict[str, Any]] = []
    drawn = [r for r in roads if r["kind"] != "trail"]
    for r in roads:
        town.street = town.add(town.street, town.land.band(moved(r["points"], -half), r["width"] + 2 * (setting["walk"] if r["kind"] != "trail" else 0)))
    for spot in spots:
        if len(spot) * c * c >= ONE:
            for i, j in spot:
                quarter[j][i] = True
            continue
        x0, x1, z0, z1 = min(p[0] for p in spot) * c, (max(p[0] for p in spot) + 1) * c, min(p[1] for p in spot) * c, (max(p[1] for p in spot) + 1) * c
        x, z = (x0 + x1) / 2, (z0 + z1) / 2
        w, deep = (min(16.0, max(7.0, v)) for v in (x1 - x0, z1 - z0))
        near = min((p for r in roads for p in _fine(r["points"], 2)), key=lambda p: math.dist(p, (x, z)), default=[x, z - 10])
        dx, dz = near[0] - x, near[1] - z
        yaw = (90 if dx > 0 else 270) if abs(dx) > abs(dz) else (0 if dz > 0 else 180)
        for r in roads:
            p = min(_fine(r["points"]), key=lambda p: math.dist(p, (x, z)))
            need, gap = r["width"] / 2 + setting["walk"] + 2.0 + (deep if yaw % 180 == 0 else w) / 2, math.dist(p, (x, z))
            if gap < need:
                by = (need - gap) / gap if gap > 0.1 else 0
                x, z = (x + (x - p[0]) * by, z + (z - p[1]) * by) if by else (x, z + need)
        x, z = (min(size - 2 - e / 2, max(2 + e / 2, v)) for v, e in ((x, w), (z, deep)))
        box = [x - w / 2, z - deep / 2, x + w / 2, z + deep / 2]
        if land.wet(*land.cell_of(x, z)):
            said.append("Один из нарисованных домов стоит в воде: его нет на карте")
            continue
        floors = d.randint(*setting["house"]["floors"])
        fixed.append({"x": r2(x - half), "z": r2(z - half), "yaw": yaw, "w": r2(w if yaw % 180 == 0 else deep), "d": r2(deep if yaw % 180 == 0 else w), "lot": [r2(max(-half + 1, min(half - 1, v - half + k))) for v, k in zip(box, (-3, -3, 3, 3))], "floors": floors, "h": r2(3 * floors), "fence": False})
    rows = town.land.sheet
    if any(map(any, quarter)):      # the spot says where the houses are: their yards may go a little past it
        quarter = (_far(_np().array(quarter)) * c < YARD).tolist()
    town.grove = [~a & rows.full | b for a, b in zip(_spread(quarter, rows, size), _spread(bad, rows, size))]
    for h in fixed:
        town.grove = town.add(town.grove, town.land.shape(ld.box(*h["lot"])))
    town.roads = [{**r, "walk": setting["walk"], "points": moved(r["points"], -half)} for r in drawn]
    if any(map(any, quarter)):
        town.make_houses()
        if not town.houses:
            said.append("В закрашенном месте дома не поместились: оно узкое, крутое или мокрое. Закрась шире или проведи там дорогу.")
    town.houses = [{**h, "id": f"house-{n}"} for n, h in enumerate([*fixed, *town.houses], 1)]
    town.said = []
    links = town.make_links() if drawn or roads else []
    cut = [f"Дом {h['id'].rsplit('-', 1)[-1]}" for h in town.houses if h["id"] not in {q["id"] for q in links}]
    return [{**h, "x": r2(h["x"] + half), "z": r2(h["z"] + half), "lot": [r2(v + half) for v in h["lot"]]} for h in town.houses], [{**q, "points": moved(q["points"], half)} for q in links], cut


def _pads(h, top, houses: List[Dict[str, Any]], roads, cell: float):
    """A house stands on level ground."""
    np = _np()
    n = len(h)
    zs, xs = np.mgrid[0:n, 0:n] * cell
    for one in houses:
        b = settle.box_of_house(one)
        off = np.hypot(np.maximum(0, np.maximum(b[0] - xs, xs - b[2])), np.maximum(0, np.maximum(b[1] - zs, zs - b[3])))
        y = np.mean([_between(h, u / cell, v / cell) for u in (b[0], one["x"], b[2]) for v in (b[1], one["z"], b[3])])
        t = np.clip((off - 0.5 * cell) / max(8.0, 2.4 * cell), 0, 1)
        part = (1 - t * t * (3 - 2 * t)) * (1 - roads)
        part[~np.isnan(top) & (h < np.nan_to_num(top, nan=-1e9))] = 0
        h = h * (1 - part) + y * part
    return h


# ---- what a maker is ------------------------------------------------------------------------------------------------------

def make(rules: Dict[str, Any], setting: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any]) -> Dict[str, Any]:
    np = _np()
    s, said, mark = keep["sketch"], [], f"{seed}:{layout}"
    size, fill = float(s["size"]), FILL[layout]
    n = int(min(96, max(64, round(size / 3))))
    cell = size / n
    spots = _parts(_grid(s["homes"]))
    held = keep.get("land")
    if held:
        size, h = float(held["size"]), np.array(held["heights"], float) / 100
        s, n = {**s, "size": size}, len(h) - 1
        cell = size / n
        top = np.array([[math.nan if v is None else v / 100 for v in r] for r in held["top"]]) if held["top"] else np.full_like(h, math.nan)
    else:
        h, _ = _lie(s, layout, float(rules["relief"]) * min(1.0, size / 240), n, mark)
        water = _grid(s["water"])
        if not water.any() and "water" in rules["needs"]:
            homes = _far(_grid(s["homes"])) * size / sk.SIDE      # a thought-up river goes round the houses
            water = _runs(_blur(h, 1.2) + _at_corners(np.clip(1.5 - homes / 16, 0, 1), n) * max(8.0, float(np.ptp(h))), random.Random(f"{mark}:water"))
        h, top = _waters(h, water, size)
    see = lambda: wilds.Land(size, np.rint(h * 100).astype(int).tolist(), None, None if np.isnan(top).all() else [[None if math.isnan(v) else int(round(v * 100)) for v in r] for r in top])
    land = see()

    # roads, streets, houses
    if keep.get("homes"):
        roads, houses, links, cut = (keep["homes"][k] for k in ("roads", "houses", "links", "cut"))
    else:
        dice, roads = random.Random(f"{mark}:streets"), _lines(s, setting)
        shut = lambda x, z: land.wet(*land.cell_of(x, z))
        c = size / sk.SIDE
        for spot in spots:
            if len(spot) * c * c < ONE:
                continue
            fresh = _streets(spot, size, roads, shut, setting, dice)
            if fresh and not any(r["kind"] != "trail" and min(math.dist(p, q) for p in _fine(r["points"], 3) for q in fresh[0]["points"]) < 6 for r in roads):
                _reach(land, fresh, roads, setting, dice)
            roads += fresh
        for k, r in enumerate(roads, 1):
            r["id"] = f"road-{k}"
        belong = np.zeros_like(h)
        if not held:
            h, belong = _grade(h, top, roads, cell)
            land = see()
        houses, links, cut = _homes(s, rules, setting, roads, land, spots, fill[4], mark, said)
        if not held:
            h = _pads(h, top, houses, belong, cell)
            over = ~np.isnan(top) & (h >= top)
            h = np.where(over, np.maximum(h, np.nan_to_num(top, nan=-1e9) + 0.15), h)
            land = see()

    # places and the trails to them
    if keep.get("ways"):
        places, trails, off = (keep["ways"][k] for k in ("places", "trails", "off"))
    else:
        places, trails, off = _ways(s, rules, land, roads, houses, f"{mark}:ways", said)
    woods = keep.get("woods")
    if not woods:
        grid, side = s["woods"], sk.SIDE
        want = lambda x, z: int(grid[min(side - 1, int(z / size * side))][min(side - 1, int(x / size * side))])
        lots = [(r2(a - 0.5), r2(b - 0.5), r2(c_ + 0.5), r2(d + 0.5)) for a, b, c_, d in (h_["lot"] for h_ in houses)]
        busy = lambda x, z: any(a < x < c_ and b < z < d for a, b, c_, d in lots)
        part = sum(r.count("1") for r in grid) / side ** 2
        share = min(1.0, float(rules["woods"]) / 100 * fill[3])
        lines = [*trails, *roads, *links]
        dice = random.Random(f"{mark}:woods")
        woods = wilds._woods(land, share, setting.get("wild", 0.5), places, lines, dice, want, busy, part + share * (1 - part))
        for one in houses:       # a tree or two in every yard
            a, b, c_, d = one["lot"]
            box = settle.box_of_house(one)
            for _ in range(dice.choice((0, 1, 1, 2))):
                x, z = dice.uniform(a + 1, c_ - 1), dice.uniform(b + 1, d - 1)
                clear = not (box[0] - 1.8 < x < box[2] + 1.8 and box[1] - 1.8 < z < box[3] + 1.8) and all(min(math.dist(p, (x, z)) for p in _fine(q["points"])) > 1.9 + q["width"] / 2 for q in links if q["id"] == one["id"])
                if clear and want(x, z) != 2 and 2 < x < size - 2 and 2 < z < size - 2:
                    woods["trees"].append([r2(x), r2(z), r2(dice.uniform(1.3, 2.1))])
    dry = sum(not land.wet(i, j) for j in range(land.n) for i in range(land.n))
    if sum(map(len, land.pieces())) < max(0.5 * dry, 0.1 * land.n ** 2):        # a river without a bridge is no trouble, walls are
        said.append("Почти негде ходить: нарисованные склоны круче 31° или много воды. Сделай переход между высотами мягче.")
    return {"size": size, "layout": layout, "heights": land.rows, "level": None, "top": land.top, "places": places, "trails": trails, "roads": roads, "houses": houses, "links": links, "cut": cut, "off": off, **woods, "said": said}


def _reach(land: wilds.Land, fresh: List[Dict[str, Any]], roads: List[Dict[str, Any]], setting: Dict[str, Any], dice: random.Random) -> None:
    """A quarter off the roads gets one: to the nearest road, or out of the map."""
    ends = [fresh[0]["points"][0], fresh[0]["points"][-1]]
    goals = [p for r in roads for p in _fine(r["points"], 4)]
    if not goals:
        n, m = land.n, land.size
        goals = [list(land.middle(q)) for k in range(n) for q in ((k, 0), (k, n - 1), (0, k), (n - 1, k)) if not land.wet(*q) and land.slope[q[1]][q[0]] < 0.4] or [[m / 2, 0.0]]
    a, b = min(((e, g) for e in ends for g in goals), key=lambda q: math.dist(*q) * (1 if roads else dice.uniform(1, 1.6)))
    line = wilds._trail(land, {"x": a[0], "z": a[1]}, {"x": b[0], "z": b[1]}, {}, set(), lambda x, z: 0.0, build=True)
    if len(line) > 1:
        if not roads:       # up to the very edge
            x, z = line[-1]
            side = min((x, [0.0, z]), (land.size - x, [land.size, z]), (z, [x, 0.0]), (land.size - z, [x, land.size]))
            line.append(side[1])
        fresh.append({"id": "", "kind": "main" if not roads else "side", "width": setting["road"][0 if not roads else 1], "points": ld.rounded(line)})


def _ways(s: Dict[str, Any], rules: Dict[str, Any], land: wilds.Land, roads: List[Dict[str, Any]], houses: List[Dict[str, Any]], seed: str, said: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    size, dice, names = s["size"], random.Random(seed), {}
    have: List[Dict[str, Any]] = []
    net = [p for r in roads for p in _fine(r["points"], 2)]
    dry = None

    def add(kind: str, x: float, z: float) -> None:
        names[kind] = names.get(kind, 0) + 1
        k = names[kind]
        have.append({"id": kind if k == 1 else f"{kind}-{k}", "kind": kind, "name": PLACES[kind] + (f" {k}" if k > 1 else ""), "x": r2(x), "z": r2(z)})
    for p in s["places"]:
        x, z = (min(size - 1, max(1.0, v * size)) for v in p["at"])
        c = land.cell_of(x, z)
        if land.wet(*c, wilds.WADE) or land.slope[c[1]][c[0]] >= wilds.STEEP:
            dry = dry or [q for piece in land.pieces()[:3] for q in piece]
            if dry:
                x, z = min((land.middle(q) for q in dry), key=lambda q: math.dist(q, (x, z)))
                said.append(f"{PLACES[p['kind']]}: там вода или круча, место сдвинуто на {math.dist((x, z), [v * size for v in p['at']]):.0f} м")
        add(p["kind"], x, z)
    ends = [p for r in roads for p in (r["points"][0], r["points"][-1]) if min(p[0], p[1], size - p[0], size - p[1]) < 1]
    dice.shuffle(ends)
    for kind in ("start", "exit"):
        if kind not in names and ends:
            p = ends.pop() if kind == "start" else max(ends, key=lambda q: math.dist(q, (have[-1]["x"], have[-1]["z"])))
            add(kind, min(size - 1, max(1.0, p[0])), min(size - 1, max(1.0, p[1])))
    have.sort(key=lambda p: p["kind"] != "start")
    lots, near = [h["lot"] for h in houses], [q for q in net[::3]]
    free = lambda c: not any(a - 6 < (m := land.middle(c))[0] < x + 6 and b - 6 < m[1] < z + 6 for a, b, x, z in lots) and all(math.dist(land.middle(c), q) > 9 for q in near)
    needs = [k for k in rules["needs"] if k != "water"]
    places = wilds._places(land, needs, dice, said, have, free) if land.pieces() else have
    if not places:
        raise ValueError("На рисунке негде ходить: везде вода или круча. Оставь сушу — берег, остров или дорогу через воду")
    whim, worn = wilds._noise(dice, 55, 2), {}
    block = {(i, j) for b in lots for i in range(land.cell_of(b[0], 0)[0], land.cell_of(b[2], 0)[0] + 1) for j in range(land.cell_of(0, b[1])[1], land.cell_of(0, b[3])[1] + 1)}
    for r in roads:
        for p in _fine(r["points"], 2):
            worn[land.cell_of(*p)] = 1
    trails: List[Dict[str, Any]] = []
    off: List[str] = []
    if not net:
        net = [[places[0]["x"], places[0]["z"]]]
    for p in sorted(places, key=lambda q: min(math.dist((q["x"], q["z"]), g) for g in net)):
        at = (p["x"], p["z"])
        goal = min(net, key=lambda g: math.dist(g, at))
        if math.dist(goal, at) < NET:
            continue
        a, b = {"x": goal[0], "z": goal[1]}, p
        line = wilds._trail(land, a, b, worn, block, whim) or wilds._trail(land, a, b, worn, block, whim, build=True)
        if len(line) < 2:
            off.append(p["name"])
            continue
        fine = _fine(line)
        k = max((k for k, q in enumerate(fine) for g in net if abs(q[0] - g[0]) < 3 and math.dist(q, g) < 3), default=0)        # it leaves the road at once
        line = ld.rounded([min(net, key=lambda g: math.dist(g, fine[k])), *fine[k + 1::3], fine[-1]]) if 0 < k < len(fine) - 4 else line
        trails.append({"id": f"trail-{len(trails) + 1}", "between": ["net", p["id"]], "width": 1.6, "points": line})
        net += _fine(line, 2)
    return places, trails, off


def held(plan: Dict[str, Any], parts: Sequence[str]) -> Dict[str, Any]:
    of = {"land": ("size", "heights", "top"), "homes": ("roads", "houses", "links", "cut"), "ways": ("places", "trails", "off"), "woods": ("trees", "bushes", "rocks")}
    return {p: {k: plan[k] for k in of[p]} for p in parts}


def frame(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {}


def lost(plan: Dict[str, Any]) -> List[str]:
    return [*(f"Тропа не доходит: {name}" for name in plan["off"]), *(f"Дорожка не доходит: {name}" for name in plan["cut"])]


def facts(plan: Dict[str, Any]) -> List[List[str]]:
    land = wilds.Land(plan["size"], plan["heights"], None, plan["top"])
    every = [v for row in plan["heights"] for v in row]
    wet = sum(land.wet(i, j) for j in range(land.n) for i in range(land.n))
    far = sum(_long(r["points"]) for r in plan["roads"])
    return [["Дома", str(len(plan["houses"]))], ["Дороги", f"{far:.0f} м"], ["Тропы", f"{sum(_long(t['points']) for t in plan['trails']):.0f} м"], ["Размер", size(plan)], ["Перепад высот", f"{(max(every) - min(every)) / 100:.0f} м"], ["Вода", f"{round(100 * wet / land.n ** 2)} %"], ["Деревья", str(len(plan["trees"]))]]


size = wilds.size


def _deck(land: wilds.Land, points: Sequence[Sequence[float]], width: float, lift: float) -> List[Sequence[Sequence[float]]]:
    """A road as triangles on the ground; over water it goes straight from bank to bank."""
    fine = _fine(points, land.cell / 3)
    fine = [fine[0], *(p for q, p in zip(fine, fine[1:]) if math.dist(p, q) > 0.01)]
    over, bridge, k = [_depth(land, *p) > 0.05 for p in fine], {}, 0
    while k < len(fine):
        if not over[k]:
            k += 1
            continue
        a = k
        while k < len(fine) and over[k]:
            k += 1
        high = max(land.at(*p) + _depth(land, *p) for p in fine[a:k]) + DECK
        before, after = (land.at(*fine[m]) + lift if 0 <= m < len(fine) else high for m in (a - 1, k))
        for m in range(a, k):
            bridge[m] = max(high, before + (after - before) * (m - a + 1) / (k - a + 1))
    left, right = ld.strip_of(fine, width)
    out = []
    at = lambda m, p: [p[0], bridge[m] if m in bridge else land.at(p[0], p[1]) + lift, p[1]]
    for m in range(len(fine) - 1):
        for side in (left, right):
            p, q, a, b = at(m, side[m]), at(m + 1, side[m + 1]), at(m, fine[m]), at(m + 1, fine[m + 1])
            out += [(p, q, a), (q, b, a)]
    return out


def _depth(land: wilds.Land, x: float, z: float) -> float:
    """How much water is over the ground here."""
    i, j = land.cell_of(x, z)
    tops = [land.top[b][a] for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1)) if land.top and land.top[b][a] is not None]
    return sum(tops) / len(tops) / 100 - land.at(x, z) if tops else -9.0


def build(plan: Dict[str, Any], setting: Dict[str, Any], scene: Scene, inside: bool = True) -> Dict[str, Any]:
    plans = wilds.build({**plan, "trails": []}, setting, scene, inside)
    half, land = plan["size"] / 2, wilds.Land(plan["size"], plan["heights"], None, plan["top"])
    away = lambda tris: [tuple([p[0] - half, p[1], p[2] - half] for p in t) for t in tris]
    for n, t in enumerate(plan["trails"], 1):
        scene.surface(t["id"], "Trails", f"Path_{n}", away(_deck(land, t["points"], t["width"], LEVELS["path"] + 0.03)), "path")
    for n, r in enumerate(plan["roads"], 1):
        if r["kind"] == "trail":
            scene.surface(r["id"], "Trails", f"Path_Drawn_{n}", away(_deck(land, r["points"], r["width"], LEVELS["path"] + 0.03)), "path")
            continue
        if setting["walk"]:
            scene.surface(f"walk-{n}", "Streets", f"Sidewalk_{n}", away(_deck(land, r["points"], r["width"] + 2 * setting["walk"], LEVELS["walk"] + 0.03)), "paving")
        scene.surface(r["id"], "Streets", f"Road_{n}", away(_deck(land, r["points"], r["width"], LEVELS["road"] + 0.05)), "asphalt" if setting["walk"] else "earth")
    links = {q["id"]: q for q in plan["links"]}
    for n, h in enumerate(plan["houses"], 1):
        group, b = f"House_{n:02d}", settle.box_of_house(h)
        every = [land.at(u, v) for u in (b[0], h["x"], b[2]) for v in (b[1], h["z"], b[3])]
        floor = r2(max(every) + 0.05)
        moved = [r2(v - half) for v in b]
        home = homes.furnish(h["w"], h["d"], h["floors"], f"{scene.seed}:{h['id']}") if inside else None
        link = links.get(h["id"])
        line = [[r2(p[0] - half), r2(p[1] - half)] for p in link["points"]] if link else []
        if home:
            changes, door = homes.placed(home, r2(h["x"] - half), r2(h["z"] - half), h["yaw"], floor)
            plans[group] = {"title": f"Дом {n}", "changes": changes}
            if line:
                line = homes.led(line, door, h["yaw"])
        if line:
            scene.surface(f"{h['id']}-path", group, "Path", away(_deck(land, [[x + half, z + half] for x, z in line], link["width"], LEVELS["path"] + 0.03)), "path")
        shell(scene, group, h["id"], "Building", moved, r2(floor + h["h"]), h["floors"], setting["roof"], h["yaw"], r2(min(every) - 0.3))
        if h["fence"]:
            for k, side in enumerate(fence([v - half for v in h["lot"]], {**link, "points": line} if link else None), 1):
                long = _fine([[side[0], (side[1] + side[3]) / 2], [side[2], (side[1] + side[3]) / 2]] if side[2] - side[0] > side[3] - side[1] else [[(side[0] + side[2]) / 2, side[1]], [(side[0] + side[2]) / 2, side[3]]], 3)
                for m, (p, q) in enumerate(zip(long, long[1:])):        # in pieces: a fence goes down the slope by steps
                    low, high = sorted((land.at(p[0] + half, p[1] + half), land.at(q[0] + half, q[1] + half)))
                    wide = 0.06
                    scene.box(f"{h['id']}-fence-{k}-{m}", group, f"Fence_{k}_{m}", [r2(min(p[0], q[0]) - wide), r2(min(p[1], q[1]) - wide), r2(max(p[0], q[0]) + wide), r2(max(p[1], q[1]) + wide)], r2(low - 0.1), r2(high + 1.1), "fence")
    return plans


__all__ = ["LAYOUTS", "NEEDS", "PARTS", "PLACES", "build", "facts", "frame", "held", "lost", "make", "size"]
