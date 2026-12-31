"""A house from inside: floors, rooms with their doors and windows, a stair.

Everything stands on the middle lines of the walls. A layout gives the frame - the hall, the stair and the bands of floor
round them; a band is cut into rooms in many ways and the best cut is taken (as in Marson & Musse, 2010: rooms by their area,
a corridor that leads to each). The stair is the same on every floor, so the frame is held as one part and each floor as another.

Local axes: x from 0 to the width, z from 0 at the front to the depth. ``placed`` puts a house where it stands.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .. import check, things
from .. import plan as pl
from . import land as ld
from .land import r2
from .scene import LEVELS, Scene, fence, shell

Box = Tuple[float, float, float, float]

TITLE, SIGN, EXAMPLE = "Дом", "stairs", "двухэтажный дом, 3 спальни, кабинет, терраса"
NUMBERS = [{"id": "area", "title": "Площадь", "min": 40, "max": 300, "step": 10, "value": 120, "unit": "м²", "words": {60: ["маленьк*", "крошечн*", "small"], 220: ["больш*", "огромн*", "large"]}, "count": ["м²", "кв", "квадрат", "метр"]},
           {"id": "floors", "title": "Этажей", "min": 1, "max": 3, "step": 1, "value": 2, "unit": "", "words": {1: ["одноэтажн*"], 2: ["двухэтажн*", "двухуровнев*"], 3: ["трёхэтажн*", "трехэтажн*"]}, "count": ["этаж", "floor"]},
           {"id": "bedrooms", "title": "Спален", "min": 1, "max": 6, "step": 1, "value": 2, "unit": "", "count": ["спал", "bedroom"]}]
LAYOUTS = {"spine": "Коридор насквозь", "hall": "Вокруг холла", "across": "Коридор поперёк", "side": "Узкий дом", "open": "Открытый низ", "wing": "С крылом", "core": "Лестница в центре", "corner": "Угловой вход", "hub": "Через гостиную"}
PARTS = {"frame": "Коридор и лестница", "low": "Первый этаж", "high": "Верхние этажи"}
INSIDE, OPENS = "", "house"
WITH = {"low": ["frame"], "high": ["frame"]}     # rooms cannot be held without the walls they lean on
USUAL = ["living", "kitchen", "bathroom", "wc", "store"]
_ORDER = ["living", "kitchen", "bathroom", "wc", "child", "office", "store", "laundry", "dressing", "workshop", "garage", "terrace"]

_DROP = ["living", "kitchen", "bathroom", "bedroom", "wc", *_ORDER[4:]]        # what is given up when there is no room: from the end
_LOSE = {"living": 90, "kitchen": 90, "bedroom": 70, "bathroom": 60, "wc": 40}               # and how much worse the house is without it

WALL, STOREY, SLAB = 0.2, 3.0, 0.3
LEAST = {"spine": ((7.3, 6.6), (6.4, 6.6)), "hall": ((8.3, 6.2), (7.8, 6.2)), "side": ((5.0, 9.4), (5.0, 9.4)), "core": ((9.5, 6.9), (8.1, 6.9)), "corner": ((6.8, 7.4), (6.8, 7.4)),
         **dict.fromkeys(("across", "open", "hub"), ((6.8, 7.4), (4.4, 7.4))), "wing": ((8.6, 7.4), (6.4, 7.4)), "hut": ((5.0, 5.8), (2.8, 2.8))}      # the sides of a layout with a stair and without
CORRIDOR, SLOT, DEEP = 1.5, 2.4, 3.1             # between the middles of the walls: a corridor, a stair with two flights across and along
LEAST_FLOOR = 45.0                               # a floor with a stair is not smaller
CUTS, SMALL = 900, 7.0                           # ways to cut a floor that are compared; a small room need not take the whole depth of its band
_NTH = ("первый", "второй", "третий", "четвёртый", "пятый")
STREET = "street"
OWN = ("levels", "areas", "links", "windows", "stairs", "guards")
THROUGH = {"store": ["kitchen", "garage", "workshop", "laundry", "entry", "living"], "laundry": ["kitchen", "bathroom", "garage", "store"], "dressing": ["bedroom", "bathroom"], "bathroom": ["bedroom", "dressing"],
           "kitchen": ["living"], "living": ["kitchen"], "office": ["living", "bedroom"], "workshop": ["garage", "store"], "garage": ["workshop", "store", "laundry", "kitchen"], "wc": ["bathroom", "bedroom"]}
LIGHT = {"living": 25, "kitchen": 25, "bedroom": 30, "child": 30, "office": 12, "workshop": 8}     # how bad it is to have no window
WINDOW = {"living": (1.8, 1.5, 0.8), "kitchen": (1.4, 1.2, 1.0), "bedroom": (1.5, 1.4, 0.9), "child": (1.5, 1.4, 0.9), "office": (1.4, 1.4, 0.9), "workshop": (1.2, 1.0, 1.2), "hall": (0.9, 1.4, 0.9), "entry": (0.6, 1.2, 1.0),
          "bathroom": (0.6, 0.6, 1.6), "wc": (0.5, 0.5, 1.7), "laundry": (0.6, 0.6, 1.6), "garage": (1.0, 0.6, 1.8)}
FILL_LOW, FILL_HIGH = ["office", "laundry", "store", "wc", "workshop", "dressing"], ["office", "dressing", "store", "wc", "living", "laundry"]


@lru_cache(maxsize=1)
def _rooms() -> Dict[str, Dict[str, Any]]:
    return things.load()["rooms"]


NEEDS = {k: _rooms()[k]["title"] for k in _ORDER}
OF_WORDS = {k: _rooms()[k]["words"] for k in _ORDER}


# ---- boxes ------------------------------------------------------------------------------------------------------------

def _size(b: Box) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _touch(a: Sequence[Box], b: Sequence[Box]) -> List[Tuple[str, float, float, float, int]]:
    """The walls two shapes share: the normal, where it is, from, to, and on which side the first shape is."""
    out = []
    for p in a:
        for q in b:
            for k, axis in ((0, "x"), (1, "z")):
                low, high = max(p[1 - k], q[1 - k]), min(p[3 - k], q[3 - k])
                if high - low > 0.05:
                    if abs(p[k] - q[k + 2]) < 1e-6:
                        out.append((axis, p[k], low, high, 1))
                    elif abs(p[k + 2] - q[k]) < 1e-6:
                        out.append((axis, p[k + 2], low, high, -1))
    return out


def _longest(walls: Iterable[Tuple[str, float, float, float, int]]) -> float:
    return max((w[3] - w[2] for w in walls), default=0.0)


def _open(boxes: Sequence[Box], others: Sequence[Box]) -> List[Tuple[str, float, float, float, int]]:
    """The walls of a shape that nothing leans on: the outer ones."""
    out = []
    for p in boxes:
        for k, axis in ((0, "x"), (1, "z")):
            for side, at in ((1, p[k]), (-1, p[k + 2])):
                free = [(p[1 - k], p[3 - k])]
                for q in others:
                    if q is not p and abs((q[k + 2] if side > 0 else q[k]) - at) < 1e-6:
                        free = [part for a, b in free for part in ((a, min(b, q[1 - k])), (max(a, q[3 - k]), b)) if part[1] - part[0] > 0.05]
                out += [(axis, at, a, b, side) for a, b in free]
    return out


def outline(boxes: Sequence[Box], by: float = 0.0) -> List[List[float]]:
    """The outline of boxes that hang together, ``by`` inside of it."""
    xs, zs = sorted({r2(v) for b in boxes for v in (b[0], b[2])}), sorted({r2(v) for b in boxes for v in (b[1], b[3])})
    full = {(i, j) for i in range(len(xs) - 1) for j in range(len(zs) - 1) if any(b[0] < (xs[i] + xs[i + 1]) / 2 < b[2] and b[1] < (zs[j] + zs[j + 1]) / 2 < b[3] for b in boxes)}
    step = {}
    for i, j in full:      # every edge with the shape on its left hand
        for beside, a, b in (((i, j - 1), (i, j), (i + 1, j)), ((i + 1, j), (i + 1, j), (i + 1, j + 1)), ((i, j + 1), (i + 1, j + 1), (i, j + 1)), ((i - 1, j), (i, j + 1), (i, j))):
            if beside not in full:
                step.setdefault(a, []).append(b)
    first = at = min(step)
    ring, came = [], (0, 0)
    while True:
        ways = step[at]
        to = ways[0] if len(ways) == 1 else max(ways, key=lambda q: came[0] * (q[1] - at[1]) - came[1] * (q[0] - at[0]))
        ways.remove(to)
        ring.append(at)
        came, at = (to[0] - at[0], to[1] - at[1]), to
        if at == first:
            break
    points = [(xs[i], zs[j]) for i, j in ring]
    points = [p for a, p, b in zip([points[-1], *points[:-1]], points, [*points[1:], points[0]]) if abs((p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0])) > 1e-9]
    out = []
    for a, p, b in zip([points[-1], *points[:-1]], points, [*points[1:], points[0]]):
        u, v = ((p[0] - a[0]), (p[1] - a[1])), ((b[0] - p[0]), (b[1] - p[1]))
        sign = lambda t: (t > 0) - (t < 0)
        out.append([r2(p[0] - by * (sign(u[1]) + sign(v[1]))), r2(p[1] + by * (sign(u[0]) + sign(v[0])))])
    return out


# ---- the frame: the hall, the stair and the bands of floor round them ------------------------------------------------

def _band(box: Sequence[float], cut: str, near: str) -> Dict[str, Any]:
    """A strip of floor to be cut into rooms across ``cut``; ``near`` - on which side of it the hall is."""
    return {"box": [r2(v) for v in box], "cut": cut, "near": near}


def _floor(hall: Sequence[Sequence[float]], bands: Sequence[Dict[str, Any]], spare: Sequence[Sequence[float]] = (), **more: Any) -> Dict[str, Any]:
    good = [b for b in bands if min(b["box"][2] - b["box"][0], b["box"][3] - b["box"][1]) > 1.2]
    rest = [b["box"] for b in bands if b not in good and _size(b["box"]) > 0.01]
    return {"hall": [[r2(v) for v in b] for b in hall], "bands": good, "spare": [[r2(v) for v in b] for b in [*spare, *rest] if _size(b) > 0.01], **more}


def _carve(band: Dict[str, Any], where: float) -> Tuple[List[float], List[Dict[str, Any]], List[List[float]]]:
    """A place for the stair in a band: the place, what is left of the band, and the corner behind the stair."""
    x0, z0, x1, z1 = band["box"]
    if band["cut"] == "z":
        low, high, deep = z0, z1, x1 - x0
    else:
        low, high, deep = x0, x1, z1 - z0
    wide = SLOT if high - low - SLOT > 1.7 else high - low
    a = low if where < 0.34 else high - wide if where > 0.66 else (low + high - wide) / 2
    if 0 < a - low < 2.6 or 0 < high - wide - a < 2.6:
        a = low if where < 0.5 else high - wide
    d = deep if deep - DEEP < 1.4 else DEEP
    near = band["near"]
    span = {"x-": (x0, x0 + d), "x+": (x1 - d, x1), "z-": (z0, z0 + d), "z+": (z1 - d, z1)}[near]
    box = (lambda p, q, s: [s[0], p, s[1], q] if band["cut"] == "z" else [p, s[0], q, s[1]])
    behind = {"x-": (x0 + d, x1), "x+": (x0, x1 - d), "z-": (z0 + d, z1), "z+": (z0, z1 - d)}[near]
    full = (x0, x1) if band["cut"] == "z" else (z0, z1)
    left = [_band(box(p, q, full), band["cut"], near) for p, q in ((low, a), (a + wide, high)) if q - p > 0.01]
    return box(a, a + wide, span), left, [box(a, a + wide, behind)] if d < deep else []


def _fit(area: float, ratio: float, least: Tuple[float, float], wide: float = 99.0, deep: float = 99.0) -> Tuple[float, float]:
    """The sides of a floor of this area. Rooms get light from one side: ``wide`` or ``deep`` is what the bands of the layout allow, the rest goes to the length."""
    w = min(max(least[0], min(math.sqrt(area * ratio), area / least[1])), wide)
    d = max(least[1], area / w)
    if d > deep:
        w, d = max(w, area / deep), deep
    return round(w, 1), round(d, 1)


def _frame(layout: str, area: float, n: int, dice: random.Random, sides: Optional[Tuple[float, float]] = None, crowd: float = 0.0) -> Dict[str, Any]:
    """The frame of a layout. ``sides`` - the house stands already and is not made bigger or smaller; ``crowd`` - about how many rooms a floor will have."""
    up, u = n > 1, dice.uniform
    some = lambda low, high: round(u(low, max(low, high)), 1)
    ask = lambda ratio, **most: sides or _fit(area / n, ratio * u(0.9, 1.1), LEAST[layout][not up], **most)
    stair, blocks = None, None
    trim = lambda: some(1.8, 2.4) if dice.random() < 0.75 else 0.0       # the corridor does not run to the very wall: the last room takes its end

    def ends_of(left: float, right: float, w: float) -> Tuple[float, float]:
        """Where the corridor begins and ends: past the rooms before it by a door at least."""
        a = max(0.0, min(trim(), left - 1.4)) if left > 1.2 else 0.0
        return r2(a), r2(min(w, max(w - trim(), right + 1.4)) if w - right > 1.2 else w)

    def across(w: float, d: float, zc: float, ex: float) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """The corridor lies along the front, the entry and the stair stand before it."""
        nonlocal stair
        e1, top = r2(ex + 1.8), r2(zc + CORRIDOR)
        slot = [r2(ex - SLOT), r2(max(0.0, zc - DEEP) if zc - DEEP > 1.4 else 0.0), ex, zc] if up else None
        stair = {"box": slot, "to": "z+"} if up else None
        begin = slot[0] if slot else ex
        behind = [[slot[0], 0, ex, slot[1]]] if slot and slot[1] > 0 else []
        a, b = ends_of(begin, e1, w)
        ends = [[0, zc, a, top], [b, zc, w, top]]
        left, right, back = _band([0, 0, begin, zc], "x", "z+"), _band([e1, 0, w, zc], "x", "z+"), _band([0, top, w, d], "x", "z-")
        low = _floor([[ex, 0, e1, zc], [a, zc, b, top]], [left, right, back], [*behind, *ends])
        high = _floor([[a, zc, b, top]], [left, _band([ex, 0, w, zc], "x", "z+"), back], [*behind, *ends])
        return low, high

    if layout == "spine":
        w, d = ask(0.95, wide=12.2)
        deep = some(2.8, 0.36 * d)
        x, end = r2(w / 2 - CORRIDOR / 2 + u(-0.06, 0.06) * w), r2(d - min(deep, 4.6))
        x = r2(min(max(x, 2.7), w - CORRIDOR - (DEEP if up else 2.6)))
        left, right, back = _band([0, 0, x, end], "z", "x+"), _band([x + CORRIDOR, 0, w, end], "z", "x-"), _band([0, end, w, d], "x", "z-")
        spare: List[List[float]] = []
        bands = [left, back]
        if up:
            slot, rest, spare = _carve(right, dice.random())
            stair, bands = {"box": slot, "to": "x-"}, bands + rest
        else:
            bands.append(right)
        low = high = _floor([[x, 0, x + CORRIDOR, end]], bands, spare)
        door = x + CORRIDOR / 2
    elif layout == "hall":
        w, d = ask(1.25, deep=12.0)
        wide = some(2.6, min(3.2, w - (DEEP if up else 2.6) - 2.6))
        zh = r2(min(max(3.1, d * u(0.42, 0.5)), d - 2.9, 4.6))
        x = r2(min(max((w - wide) / 2 + u(-0.05, 0.05) * w, 2.6), w - wide - (DEEP if up else 2.6)))
        left, right, back = _band([0, 0, x, zh], "z", "x+"), _band([x + wide, 0, w, zh], "z", "x-"), _band([0, zh, w, d], "x", "z-")
        spare, bands = [], [left, back]
        if up:
            slot, rest, spare = _carve(right, 0.9)
            stair, bands = {"box": slot, "to": "x-"}, bands + rest
        else:
            bands.append(right)
        hall = [[x, 0, x + wide, zh]]
        if w > 11.5 or crowd > 3.4 and d > 7.5:        # rooms at the ends are too far from the hall, or do not all stand by it: it gets arms
            zh = r2(min(zh, d - CORRIDOR - 2.8))
            arms, before = r2(zh + CORRIDOR), r2(zh - DEEP) if zh - DEEP > 1.4 else 0.0
            if up and w - x - wide - SLOT < 2.6:        # what is left beside the stair is too thin for a room
                x = r2(w - wide - SLOT)
            hall[0] = [x, 0, r2(x + wide), zh]
            a, b = ends_of(x, r2(x + wide + SLOT) if up else x + wide, w)
            hall.append([a, zh, b, arms])
            bands = [_band([0, 0, x, zh], "x", "z+"), _band([0, arms, w, d], "x", "z-")]
            begin = r2(x + wide)
            if up:
                stair = {"box": [begin, before, r2(begin + SLOT), zh], "to": "z+"}
                begin, spare = r2(begin + SLOT), [[begin, 0, r2(begin + SLOT), before]]
            bands.append(_band([begin, 0, w, zh], "x", "z+"))
            spare = [[0, zh, a, arms], [b, zh, w, arms], *(spare if up else [])]
        low = high = _floor(hall, bands, spare)
        door = x + wide / 2
    elif layout == "side":
        w, d = ask(0.5, wide=8.2)
        end = r2(d - some(2.8, min(4.4, 0.36 * d)))
        main, back = _band([CORRIDOR, 0, w, end], "z", "x-"), _band([0, end, w, d], "x", "z-")
        spare, bands = [], [back]
        if up:
            slot, rest, spare = _carve(main, dice.random())
            stair, bands = {"box": slot, "to": "x-"}, bands + rest
        else:
            bands.append(main)
        low = high = _floor([[0, 0, CORRIDOR, end]], bands, spare)
        door = CORRIDOR / 2
    elif layout == "core":
        inside = r2(SLOT + 1.6 if up else 2.6)
        w, d = ask(1.35, wide=inside + 10.4)
        z0 = r2(DEEP if up else some(2.0, 3.0))
        x = r2((w - inside) / 2 + u(-0.04, 0.04) * w)
        z1 = r2(max(min(z0 + some(1.6, 2.4), d - 2.1), d - (4.6 if up else 3.4)))
        e0 = x + SLOT if up else x + 0.4
        stair = {"box": [x, 0, r2(x + SLOT), z0], "to": "z+"} if up else None
        left, right, back = _band([0, 0, x, d], "z", "x+"), _band([x + inside, 0, w, d], "z", "x-"), _band([x, z1, x + inside, d], "x", "z-")
        middle, entry = [x, z0, x + inside, z1], [e0, 0, x + inside if up else e0 + 1.8, z0]
        low = _floor([middle, entry], [left, right, back], [] if up else [[x, 0, e0, z0], [e0 + 1.8, 0, x + inside, z0]])
        high = low
        door = (entry[0] + entry[2]) / 2
    elif layout == "corner":
        w, d = ask(1.2, deep=12.2)
        zc, first = r2(min(max(DEEP, d * u(0.4, 0.46)), 5.0, d - CORRIDOR - 2.7)), 1.6
        top, b = r2(zc + CORRIDOR), r2(w - trim())
        slot = [first, r2(zc - DEEP if zc - DEEP > 1.4 else 0.0), r2(first + SLOT), zc] if up else None
        stair = {"box": slot, "to": "z+"} if up else None
        begin = slot[2] if slot else first
        behind = [[first, 0, slot[2], slot[1]]] if slot and slot[1] > 0 else []
        front, back = _band([begin, 0, w, zc], "x", "z+"), _band([0, top, w, d], "x", "z-")
        low = _floor([[0, 0, first, top], [first, zc, b, top]], [front, back], [*behind, [b, zc, w, top]])
        high = _floor([[0, zc, b, top]], [front, back, _band([0, 0, first, zc], "x", "z+")], [*behind, [b, zc, w, top]])
        door = first / 2
    elif layout == "hut":       # one room with a door to the street, small ones behind it; above there is a room under the roof
        w, d = ask(1.0)
        zm = r2(max(2.6, d - max(DEEP - 0.1, min(3.4, 0.45 * d)))) if up or w >= 3.9 and d >= 5 else d       # the smallest is one room
        back, spare = _band([0, zm, w, d], "x", "z-"), []
        bands = [back] if zm < d else []
        if up:
            slot, bands, spare = _carve(back, 0.0)
            stair = {"box": slot, "to": "z-"}
        low = _floor([], bands, spare, hub=[0, 0, w, zm])
        high = {**low, "as": "bedroom"}
        door = r2(w * u(0.3, 0.7))
    else:
        wing = layout == "wing"
        ww, wd = (some(3.6, 4.4), some(2.6, 3.6)) if wing else (0.0, 0.0)
        w, d = sides or _fit((area - ww * wd) / n, (1.3 if layout != "hub" else 1.15) * u(0.9, 1.1), LEAST[layout][not up], deep=12.4)
        zc = r2(min(max(DEEP, d * u(0.4, 0.47)), 5.2, d - CORRIDOR - 2.7))
        begin = SLOT if up else 0.0
        if wing:
            ww = r2(min(ww, w - begin - 1.8))
            ex = r2(w - ww - 1.8)
        else:
            free = w - begin - 1.8
            ex = r2(begin + (free if free < 5.2 else free * u(0.42, 0.58)) if dice.random() < 0.6 or free >= 5.2 else begin)
        if ex - begin < 2.4 or layout == "hub" and w - ex < 4.6:      # the living room leaves a side for the others
            ex = begin
        low, high = across(w, d, zc, ex)
        door, e1, top = ex + 0.9, r2(ex + 1.8), r2(zc + CORRIDOR)
        begin = r2(ex - begin)
        if wing:
            low = _floor(low["hall"], [low["bands"][0] if begin > 1.2 else _band([0, 0, 0, 0], "x", "z+"), _band([e1, -wd, w, zc], "z", "x-"), _band([0, top, w, d], "x", "z-")], low["spare"])
            blocks = [[[0, 0, w, d], n], [[e1, -wd, w, 0], 1]]
        elif layout == "open":      # below only the piece of the corridor that the stair opens to; the rest belongs to the rooms
            low["hall"][1] = [begin if up else ex, zc, e1, top]
            low["spare"] = [b for b in low["spare"] if b[1] < zc - 0.01] + [b for b in ([0, zc, low["hall"][1][0], top], [e1, zc, w, top]) if _size(b) > 0.01]
            low["open"] = True
        elif layout == "hub":       # below there is no corridor at all: the living room is the way to everything
            deep = r2(d - zc if d - zc < 6.6 else min(5.0, d - zc - 2.7))
            x = r2(max(e1, min(w - 2.7, 7.4)) if w - e1 > 2.6 else w)
            z1 = r2(zc + deep)
            front = [_band([0, 0, begin, zc], "x", "z+"), _band([e1, 0, w, zc], "x", "z+"), _band([0, z1, x, d], "x", "z-")]
            spare, hall = [[begin, 0, ex, r2(zc - DEEP)]] if up and zc - DEEP > 1.4 else [], []
            if w - x > 5.0:         # the rooms of a big house are not all by the living room: a corridor goes from it to the rest
                b = r2(w - trim())
                hall, spare = [[x, zc, b, top]], [*spare, [b, zc, w, top]]
                front.append(_band([x, top, w, d], "x", "z-"))
            else:
                front.append(_band([x, zc, w, d], "z", "x-"))
            low = _floor(hall, front, spare, hub=[0, zc, x, z1], entry=[ex, 0, e1, zc])
    blocks = blocks or [[[0, 0, w, d], n]]
    frame = {"layout": layout, "floors": n, "blocks": blocks, "door": r2(door), "stair": stair, "levels": [low, *[high] * (n - 1)]}
    return _mirrored(frame, w) if dice.random() < 0.5 else frame


def _mirrored(frame: Dict[str, Any], w: float) -> Dict[str, Any]:
    flip = lambda b: [r2(w - b[2]), b[1], r2(w - b[0]), b[3]]
    turn = {"x-": "x+", "x+": "x-"}
    floor = lambda v: {**v, "hall": [flip(b) for b in v["hall"]], "spare": [flip(b) for b in v["spare"]], "bands": [{"box": flip(b["box"]), "cut": b["cut"], "near": turn.get(b["near"], b["near"])} for b in v["bands"]], **{k: flip(v[k]) for k in ("entry", "hub") if v.get(k)}}
    return {**frame, "blocks": [[flip(b), n] for b, n in frame["blocks"]], "door": r2(w - frame["door"]), "stair": frame["stair"] and {"box": flip(frame["stair"]["box"]), "to": turn.get(frame["stair"]["to"], frame["stair"]["to"])},
            "levels": [floor(v) for v in frame["levels"]]}


# ---- the rooms of one floor ------------------------------------------------------------------------------------------

def _want(kind: str) -> Dict[str, Any]:
    usual, least, side = _rooms()[kind]["size"]
    return {"kind": kind, "area": usual, "usual": usual, "least": least, "side": side}


def _space(floor: Dict[str, Any]) -> float:
    """What there is for rooms: walls take about a tenth."""
    return 0.9 * (sum(_size(b["box"]) for b in floor["bands"]) + sum(_size(b) for b in floor["spare"]))


def _cut(floor: Dict[str, Any], wants: List[Dict[str, Any]], dice: random.Random) -> Optional[Tuple[List[Dict[str, Any]], List[Box]]]:
    """One way to give the bands to the rooms, and the corners that have gone to the hall."""
    bands = floor["bands"]
    thin = [min(b["box"][2] - b["box"][0], b["box"][3] - b["box"][1]) - WALL for b in bands]
    left = [_size(b["box"]) for b in bands]
    rows: List[List[Dict[str, Any]]] = [[] for _ in bands]
    for w in sorted(wants, key=lambda v: -v["area"] * dice.uniform(0.6, 1.4)):
        k = max(range(len(bands)), key=lambda i: (left[i] if left[i] > 0 else left[i] * 4 - 1) * dice.uniform(0.5, 1.5) - (0 if thin[i] >= w["side"] - 0.05 else 12))
        rows[k].append(w)
        left[k] -= w["area"] * 1.15
    if any(not r for r in rows):
        return None
    out: List[Dict[str, Any]] = []
    for place, (band, row) in enumerate(zip(bands, rows)):
        x0, z0, x1, z1 = band["box"]
        by_z = band["cut"] == "z"
        low, high, a, b = (z0, z1, x0, x1) if by_z else (x0, x1, z0, z1)
        deep, long = b - a, high - low
        dice.shuffle(row)
        small = [w for w in row if w["area"] < SMALL and deep > 3.4]
        if len(small) == len(row):
            small = []
        heads = [w for w in small if w["kind"] not in ("store", "laundry", "dressing")] or small[:1]      # these stand at the hall, those may be behind them
        tails = [w for w in small if w not in heads]
        pieces: List[List[Dict[str, Any]]] = []
        for w in row:
            if w in tails:
                continue
            pair = [w]
            if w in heads and tails and dice.random() < 0.7:
                pair.append(tails.pop(0))
            pieces.append(pair)
        for w in tails:
            pieces.insert(dice.randrange(len(pieces) + 1), [w])
        wide = []
        for p in pieces:
            if p[0] in small:
                side = max(w["side"] for w in p) + WALL
                wide.append(max(side, math.sqrt(1.1 * max(w["area"] for w in p)) * dice.uniform(0.75, 1.15)))
            else:
                wide.append(p[0]["area"] / deep)
        fixed = sum(v for v, p in zip(wide, pieces) if p[0] in small)
        loose = sum(v for v, p in zip(wide, pieces) if p[0] not in small)
        if long - fixed < 0.4 * loose:
            return None
        scale = (long - fixed) / loose
        wide = [v if p[0] in small else max(v * scale, p[0]["side"] + WALL) for v, p in zip(wide, pieces)]
        over = sum(wide) - long
        if over > 1e-9:
            room = [max(0.0, v - 0.8 * p[0]["side"] - WALL) if p[0] not in small else 0.0 for v, p in zip(wide, pieces)]     # a little narrower than it should be is told by the cost
            if sum(room) < over:
                return None
            wide = [v - over * r / sum(room) for v, r in zip(wide, room)]
        at, marks = low, [low]
        for v in wide[:-1]:
            at += v
            marks.append(round(at, 1))
        marks.append(high)
        far = band["near"] in ("x-", "z-")          # the hall is at the low side: what is behind is at the high one
        box = lambda p, q, c, e: (p, c, q, e) if not by_z else (c, p, e, q)
        made, rest = [], []
        for k, p in enumerate(pieces):
            s, t = marks[k], marks[k + 1]
            if t - s < 1.0:
                return None
            if p[0] not in small:
                made.append((k, dict(p[0], boxes=[box(s, t, a, b)])))
                continue
            need = max(p[0]["side"] + WALL, p[0]["area"] * 1.15 / (t - s))
            if len(p) > 1:
                need = min(need, deep - p[1]["side"] - WALL)
            elif deep - need < 1.3:
                need = deep
            if need < p[0]["side"] + 0.1:
                return None
            cut = round(a + need if far else b - need, 1) if need < deep else (b if far else a)
            made.append((k, dict(p[0], boxes=[box(s, t, a, cut) if far else box(s, t, cut, b)])))
            if need < deep:
                behind = box(s, t, cut, b) if far else box(s, t, a, cut)
                if len(p) > 1:
                    made.append((k + 0.5, dict(p[1], boxes=[behind])))
                else:
                    rest.append((k, behind))
        for k, behind in rest:      # the corner behind a small room goes to a room beside it
            beside = [r for i, r in made if abs(i - k) == 1 and r["area"] >= SMALL and _longest(_touch([behind], r["boxes"])) > 1.0]
            if not beside:
                return None
            max(beside, key=lambda r: r["area"] * dice.uniform(0.6, 1.4))["boxes"].append(behind)
        out += [dict(r, place=(place, len(made) > 1 and i > made[len(made) // 2][0])) for i, r in made]
    halls: List[Box] = []
    for spare in floor["spare"]:
        w, d = spare[2] - spare[0], spare[3] - spare[1]
        beside = []
        for r in out:
            run = max(((t[3] - t[2]) / (d if t[0] == "x" else w) for t in _touch([spare], r["boxes"])), default=0)
            if run > 0.85 and r["area"] >= SMALL:
                beside.append(r)
        if beside:
            max(beside, key=lambda r: (r["kind"] in ("living", "kitchen", "bedroom")) + dice.random())["boxes"].append(tuple(spare))
        elif _longest(_touch([spare], floor["hall"])) > 1.0:
            halls.append(tuple(spare))
        else:
            return None
    return out, halls


def _cost(floor: Dict[str, Any], rooms: List[Dict[str, Any]], halls: List[Box], slot: List[Box]) -> float:
    """How far a cut is from a good floor. Small numbers are taste, tens are faults."""
    hub = [{"kind": floor.get("as") or "living", "boxes": [floor["hub"]]}] if floor.get("hub") else []
    ways = [*floor["hall"], *halls, *([floor["hub"]] if hub else [])]
    everything = [b for r in rooms for b in r["boxes"]] + ways + slot + ([floor["entry"]] if floor.get("entry") else [])
    cost, kinds = 5.0 * len(halls), {}
    for r in rooms:
        kinds.setdefault(r["kind"], []).append(r)
        w, d = r["boxes"][0][2] - r["boxes"][0][0] - WALL, r["boxes"][0][3] - r["boxes"][0][1] - WALL
        side, area = min(w, d), sum(_size(b) for b in r["boxes"]) * 0.9
        if side < r["side"] - 0.01:
            cost += 30 * (r["side"] - side)
        if area < r["least"]:
            cost += 2 + 25 * (1 - area / r["least"])
        cost += 4 * abs(math.log(area / r["area"])) + 4 * max(0.0, max(w, d) / side - (2.4 if r["area"] < SMALL else 1.7)) + (2.5 if len(r["boxes"]) > 2 else 0)
        if r["usual"] < SMALL:
            cost += 9 * max(0.0, area / r["usual"] - 1.9)
        r["to_hall"] = _longest(_touch(r["boxes"], ways))
        if r["kind"] in LIGHT and _longest(_open(r["boxes"], everything)) < 1.6:
            cost += LIGHT[r["kind"]]
        if r["kind"] == "garage":
            outer = [w for w in _open(r["boxes"], everything) if w[3] - w[2] >= 3.0]
            cost += 60 if not outer else 0 if any(w[0] == "z" and w[4] > 0 for w in outer) else 8
    for r in rooms:
        if r["to_hall"] < 1.3:
            by = [q for q in [*rooms, *hub] if q is not r and q["kind"] in THROUGH.get(r["kind"], ()) and (q in hub or q["to_hall"] >= 1.3) and _longest(_touch(r["boxes"], q["boxes"])) >= 1.3]
            wash = r["kind"] == "wc" or r["kind"] == "bathroom" and sum(q["kind"] in ("wc", "bathroom") for q in rooms) == 1       # the only one of the floor is for everybody
            cost += (25.0 if wash else 1.0 if r["kind"] in ("store", "dressing", "laundry", "workshop", "bathroom") else 9.0) if by else 100.0
    eat, sit = kinds.get("kitchen", []), kinds.get("living", []) + [r for r in hub if r["kind"] == "living"]
    if eat and sit:
        near = max(_longest(_touch(a["boxes"], b["boxes"])) for a in eat for b in sit)
        cost += 0 if near >= (2.6 if floor.get("open") else 1.4) else 14
        cost += 5 if max(sum(map(_size, a["boxes"])) for a in eat) > max(sum(map(_size, b["boxes"])) for b in sit) else 0
    return cost


def _fill(floor: Dict[str, Any], wants: List[Dict[str, Any]], extra: List[str], slot: List[Box], dice: random.Random, cuts: int = CUTS) -> Tuple[List[Dict[str, Any]], List[Box], List[str], List[str]]:
    """The best cut of a floor; rooms are added when there is too much place, and the last ones left out when there is too little."""
    if not floor["bands"]:
        return [], [], [], []
    wants, added = [dict(w) for w in wants], []
    space = _space(floor)
    more = [k for k in extra if k not in {w["kind"] for w in wants}]
    thin = lambda b: min(b[2] - b[0], b[3] - b[1]) - WALL
    closets = sorted(thin(b["box"]) for b in floor["bands"] if _size(b["box"]) < 1.3 * SMALL or thin(b["box"]) < 2.2)       # places for small rooms only, the thinnest first
    while more:
        small = sorted(w["side"] for w in wants if w["area"] < SMALL)
        lack = next((c for i, c in enumerate(closets) if len(small) <= i or small[i] > c), None)
        if lack is None and sum(w["area"] for w in wants) * 1.5 >= space and len(wants) >= len(floor["bands"]):
            break
        kind = next((k for k in more if _want(k)["area"] < SMALL and _want(k)["side"] <= lack), more[0]) if lack else more[0]
        more.remove(kind)
        wants.append(_want(kind))
        added.append(kind)
    best, lost = None, []
    taste: Dict[Any, float] = {}        # another number likes other places for the same rooms, else the best cut would always be one and the same
    big = {id(w): dice.uniform(0.85, 1.2) for w in wants}
    while wants:
        gone_cost = sum(_LOSE.get(k, 30) for k in lost)
        rows = [dict(w, area=w["area"] * (big.get(id(w), 1.0) if w["area"] >= SMALL else 1.0)) for w in wants]
        by = space / sum(w["area"] for w in rows)
        for w in rows:      # a wc does not grow with the house, a living room does
            w["area"] *= by ** (0.3 if w["area"] < SMALL else 1.0) if by > 1 else by ** 0.8
        for n in range(3 * cuts):
            if best and (n > cuts and best[0] < 30 or n > cuts // 3 and best[0] < 8):
                break
            got = _cut(floor, rows, dice)
            if got:
                cost = _cost(floor, *got, slot) + gone_cost + sum(taste.setdefault((r["kind"], r["place"]), dice.uniform(0, 7)) for r in got[0] if r["area"] >= SMALL)
                if best is None or cost < best[0]:
                    best = (cost, *got, list(added), list(lost))
        if best and best[0] < gone_cost + 30 or len(wants) <= len(floor["bands"]):
            break
        gone = max(wants, key=lambda w: (w["kind"] in added, _DROP.index(w["kind"])))
        wants.remove(gone)
        added.remove(gone["kind"]) if gone["kind"] in added else lost.append(gone["kind"])
    return best[1:] if best else ([], [], [], [w["kind"] for w in wants] + lost)


# ---- the whole house -------------------------------------------------------------------------------------------------

class Home:
    def __init__(self, rules: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any], sides: Optional[Tuple[float, float]] = None):
        self.area, self.floors, self.beds = rules["area"], int(rules["floors"]), int(rules["bedrooms"])
        self.needs, self.layout, self.keep, self.sides = [k for k in _ORDER if k in rules["needs"]], layout, keep, sides
        self.dice = {part: random.Random(f"{seed}:{layout}:{part}") for part in (*PARTS, "doors")}
        self.said: List[str] = []
        self.taken: Dict[Tuple[str, str, float], List[Tuple[float, float]]] = {}
        self.names: Dict[str, int] = {}

    def make(self) -> Dict[str, Any]:
        kept = self.keep.get("frame")
        if kept:
            self.frame = kept
            self.floors = kept["floors"]
        else:
            n = self.floors
            while n > 1 and self.area / n < LEAST_FLOOR:
                n -= 1
            if n < self.floors:
                self.said.append(f"Этажей {n}, а не {self.floors}: на этаже с лестницей нужно хотя бы {LEAST_FLOOR:g} м². Прибавь площади.")
            self.floors = n
            self.frame = _frame(self.layout, self.area, n, self.dice["frame"], self.sides, (self.beds + len(self.needs)) / n)
        self.levels = [{"id": f"F{k + 1}", "name": f"{_NTH[k].capitalize()} этаж", "y": STOREY * k, "height": r2(STOREY - SLAB), "walls": True} for k in range(self.floors)]
        self.areas: List[Dict[str, Any]] = []
        self.links: List[Dict[str, Any]] = []
        self.windows: List[Dict[str, Any]] = []
        held = {0: self.keep.get("low"), **{k: self.keep.get("high") for k in range(1, self.floors)}}
        for part in ("low", "high"):
            for name in ("areas", "links", "windows") if self.keep.get(part) else ():
                getattr(self, name).extend(self.keep[part][name])
        wants = self.shared(held)
        out: List[str] = []
        more: List[str] = []
        for k in range(self.floors):
            if not held[k]:
                a, b = self.make_floor(k, wants[k])
                more += a
                out += b
        if any(a["level"] == "OUT" for a in self.areas):
            self.levels.insert(0, {"id": "OUT", "name": "Участок", "y": 0.0, "walls": False})
        title = lambda k: _rooms()[k]["title"].lower()
        if out:
            self.said.append(f"Не поместилось: {', '.join(map(title, out))}. Прибавь площади или убери лишнее.")
        tight = [a for a in self.areas if a.get("role") in _DROP and abs(ld.area_of(a["polygon"])) < 0.8 * _want(a["role"])["least"]]
        if tight:
            self.said.append("Тесно: " + ", ".join(f"{a['name'].lower()} {abs(ld.area_of(a['polygon'])):.1f} м²".replace(".", ",") for a in tight) + ".")
        if more:
            self.said.append(f"Добавлено, чтобы место не пустовало: {', '.join(map(title, more))}.")
        self.areas.sort(key=lambda a: a["id"])
        stairs, guards = self.stair()
        area = round(sum(_size(b) * n for b, n in self.frame["blocks"]))
        if area > 1.08 * self.area and not self.sides:
            self.said.append(f"Вышло {area} м²: меньше эта планировка не бывает.")
        return {"floors": self.floors, "area": area, "frame": self.frame, "levels": self.levels, "areas": self.areas, "links": self.links, "windows": self.windows, "stairs": stairs, "guards": guards, "said": self.said}

    # ---- what goes to which floor ----
    def shared(self, held: Dict[int, Any]) -> List[List[Dict[str, Any]]]:
        free = [k for k in range(self.floors) if not held[k]]
        have: Dict[str, int] = {}
        for a in self.areas:
            have[a.get("role") or ""] = have.get(a.get("role") or "", 0) + 1
        hub = 0 in free and self.frame["levels"][0].get("hub")
        kinds = [k for k in self.needs if k not in have and k != "terrace" and not (hub and k == "living")]
        beds = max(0, self.beds - have.get("bedroom", 0) - sum(self.frame["levels"][k].get("as") == "bedroom" for k in free))
        order = kinds[:3] + ["bedroom"] * beds + kinds[3:]
        rows: List[List[Dict[str, Any]]] = [[] for _ in range(self.floors)]
        if not free:
            return rows
        space, load = {k: max(0.1, _space(self.frame["levels"][k])) for k in free}, dict.fromkeys(free, 0.0)
        for kind in order:
            w, floor = _want(kind), _rooms()[kind]["floor"]
            wrong = lambda k: 0 if floor == "any" or (floor == "low") == (k == 0) else 9 if kind == "garage" else 0.6      # a car does not go upstairs
            k = min(free, key=lambda k: max(0.0, load[k] + w["area"] - space[k]) / w["area"] * 1.2 + wrong(k) + 0.2 * load[k] / space[k])
            rows[k].append(w)
            load[k] += w["area"]
        for k in free:       # where somebody sleeps there is somewhere to wash
            if k and not {"bathroom", "wc"} & {w["kind"] for w in rows[k]} and space[k] - load[k] > 2:
                rows[k].append(_want("bathroom" if space[k] - load[k] > 5 else "wc"))
        return rows

    def make_floor(self, k: int, wants: List[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
        level, floor, dice = self.levels[k]["id"], self.frame["levels"][k], self.dice["low" if not k else "high"]
        slot = [tuple(self.frame["stair"]["box"])] if self.frame["stair"] else []
        rooms, halls, added, out = _fill(floor, wants, FILL_HIGH if k else FILL_LOW, slot, dice, CUTS if not self.sides else CUTS // 5)
        ways = [{"kind": floor.get("as") or "living", "hub": True, "boxes": [tuple(floor["hub"])], "own": slot}] if floor.get("hub") else []
        if floor["hall"]:
            ways.append({"kind": "hall" if k or ways else "entry", "boxes": [*map(tuple, floor["hall"]), *halls], **({} if ways else {"own": slot})})
        if floor.get("entry"):
            ways.append({"kind": "entry", "boxes": [tuple(floor["entry"])]})
        every = [*ways, *rooms]
        for r in ways:
            r["way"] = True
        count: Dict[str, int] = {}
        for r in every:
            count[r["kind"]] = count.get(r["kind"], 0) + 1
        for n, r in enumerate(every, 1):
            r["id"] = f"{(k + 1) * 100 + n}"
            r["name"] = self.name(r["kind"], count[r["kind"]] > 1 or r["kind"] == "bedroom" and self.beds > 1, k)
            self.areas.append({"id": r["id"], "level": level, "name": r["name"], "role": r["kind"], "polygon": outline([*r["boxes"], *r.get("own", [])], WALL / 2)})
        self.doors(k, level, every, slot)
        self.panes(k, level, every, slot)
        return added, out

    def name(self, kind: str, many: bool, k: int) -> str:
        title = _rooms()[kind]["title"] if kind != "hall" else ("Холл" if k else "Коридор")
        if kind == "living" and k:
            title = "Малая гостиная"
        used = {a["name"] for a in self.areas}
        if not many and title not in used:
            return title
        n = 1 if many else 2
        while f"{title} {n}" in used:
            n += 1
        return f"{title} {n}"

    # ---- openings ----
    def spot(self, level: str, wall: Tuple[str, float, float, float, int], width: float, where: str = "end", edge: float = 0.2) -> Optional[float]:
        """Where the middle of an opening may be on a wall, clear of what is there already."""
        axis, at, low, high, _ = wall
        a, b = low + edge + width / 2, high - edge - width / 2
        if b < a - 1e-6:
            return None
        ends = [a, b] if self.dice["doors"].random() < 0.5 else [b, a]
        tries = [(a + b) / 2, *ends] if where == "mid" else [*ends, (a + b) / 2]
        taken = self.taken.setdefault((level, axis, r2(at)), [])
        for t in tries + [a + (b - a) * i / 10 for i in range(11)]:
            if all(t + width / 2 + 0.15 <= p or t - width / 2 - 0.15 >= q for p, q in taken):
                taken.append((t - width / 2, t + width / 2))
                return r2(t)
        return None

    def link(self, level: str, a: Dict[str, Any], b: Dict[str, Any], kind: str, width: float, walls: Sequence[Tuple[str, float, float, float, int]], where: str = "end", height: float = 2.1, first: Any = None) -> bool:
        """An opening between two rooms; ``walls`` - told from the side of the first one, the longest is tried first, or by the order of ``first``. The leaf opens into the first."""
        for wall in sorted(walls, key=first or (lambda w: w[2] - w[3])):
            along = self.spot(level, wall, width, where)
            if along is None:
                continue
            n = sum(q["level"] == level for q in self.links) + 1
            small = a.get("kind") in ("wc", "bathroom", "store", "laundry", "dressing") and min(a["boxes"][0][2] - a["boxes"][0][0], a["boxes"][0][3] - a["boxes"][0][1]) < 1.8     # there the leaf would take all the place
            self.links.append({"id": f"D{level[1:]}-{n}", "level": level, "kind": kind, "between": [b["id"], a["id"]], "axis": wall[0], "at": r2(wall[1]), "along": along, "width": width, "height": height, "sill": 0,
                               "hinge": "low" if along - wall[2] <= wall[3] - along else "high", "swing": -wall[4] if small else wall[4]})
            a.setdefault("by", []).append(b["id"])
            return True
        return False

    def doors(self, k: int, level: str, every: List[Dict[str, Any]], slot: List[Box]) -> None:
        ways, street = [r for r in every if r.get("way")], {"id": STREET}
        boxes = [b for r in every for b in r["boxes"]] + slot
        shut = lambda r: 0.8 if r["kind"] in ("wc", "bathroom", "store", "laundry", "dressing") else 0.9
        if not k:
            first = ways[-1]
            front = [w for w in _open(first["boxes"], boxes) if w[0] == "z" and w[4] > 0 and w[2] < self.frame["door"] < w[3]] or _open(first["boxes"], boxes)
            self.link(level, first, street, "door", 1.0, front, "mid")
        hub = next((r for r in ways if r.get("hub")), None)
        reached, rest = ways[:1], []
        for r in every[1:]:
            for way in sorted((w for w in reached if w.get("way") and w["kind"] != "entry" or w is ways[0]), key=lambda w: w is hub and r["kind"] != "kitchen"):
                walls = _touch(r["boxes"], way["boxes"])
                wide = _longest(walls)
                opened = wide >= 1.9 and (r["kind"] == "living" or way is hub and r["kind"] == "kitchen") or r.get("way") and wide >= 1.4
                if opened and self.link(level, r, way, "arch", r2(min(1.6, wide - 0.5)), walls, "mid") or self.link(level, r, way, "door", shut(r), walls):
                    reached.append(r)
                    break
            else:
                rest.append(r)
        while rest:
            ways = [(THROUGH.get(r["kind"], []).index(q["kind"]) if q["kind"] in THROUGH.get(r["kind"], []) else 20, i, r, q) for i, r in enumerate(rest) for q in reached if _longest(_touch(r["boxes"], q["boxes"])) >= shut(r) + 0.4]
            done = next((r for _, _, r, q in sorted(ways, key=lambda w: w[:2]) if self.link(level, r, q, "door", shut(r), _touch(r["boxes"], q["boxes"]))), None)
            if done is None:
                break
            rest.remove(done)
            reached.append(done)
        for eat in (r for r in every if r["kind"] == "kitchen"):
            for sit in (r for r in every if r["kind"] == "living"):
                walls = _touch(eat["boxes"], sit["boxes"])
                wide = _longest(walls)
                if wide >= 1.7 and sit["id"] not in eat.get("by", []) and eat["id"] not in sit.get("by", []):
                    self.link(level, eat, sit, "arch", r2(min(3.0 if self.frame["levels"][k].get("open") else 1.5, wide - 0.6)), walls, "mid")
        for r in every:
            if r["kind"] == "garage":
                self.link(level, r, street, "roller", 2.5, _open(r["boxes"], boxes), "mid", 2.2, lambda w: (w[0] != "z" or w[4] < 0, w[0] == "z", w[2] - w[3]))      # a car comes from the street, or round the corner
        if not k and "terrace" in self.needs:
            self.terrace(level, every, boxes)

    def terrace(self, level: str, every: List[Dict[str, Any]], boxes: List[Box]) -> None:
        """A floor outdoors by the living room, at the back or at a side."""
        for r in sorted((r for r in every if r["kind"] in ("living", "kitchen", "entry")), key=lambda r: ("living", "kitchen", "entry").index(r["kind"])):
            walls = [w for w in _open(r["boxes"], boxes) if w[3] - w[2] >= 2.4 and not (w[0] == "z" and w[4] > 0)]
            for wall in sorted(walls, key=lambda w: (w[0] != "z", w[2] - w[3])):
                axis, at, low, high, side = wall
                far, deep = -side, 2.8
                a, b = r2(low + WALL / 2), r2(min(high - WALL / 2, low + 5.5))
                c, e = r2(at + far * WALL / 2), r2(at + far * (WALL / 2 + deep))
                c, e = min(c, e), max(c, e)
                out = {"id": "901", "boxes": []}
                if self.link(level, r, out, "double", 1.5, [(axis, at, a, b, side)], "mid"):
                    self.links[-1]["between"] = [r["id"], out["id"]]
                    self.areas.append({"id": "901", "level": "OUT", "name": _rooms()["terrace"]["title"], "role": "terrace", "y": 0.0, "polygon": ld.rounded(ld.box(c, a, e, b) if axis == "x" else ld.box(a, c, b, e))})
                    return

    def panes(self, k: int, level: str, every: List[Dict[str, Any]], slot: List[Box]) -> None:
        boxes = [b for r in every for b in r["boxes"]] + slot
        for r in every:
            if r["kind"] not in WINDOW:
                continue
            width, height, sill = WINDOW[r["kind"]]
            walls = sorted(_open(r["boxes"], boxes), key=lambda w: w[2] - w[3])
            for wall in walls[:1] if r["kind"] in ("hall", "entry", "bathroom", "wc", "laundry") else walls[:3]:
                run = wall[3] - wall[2]
                n = max(1, min(4, int(run / (width + 1.6))))
                if run < width + 0.6:
                    continue
                for i in range(n):
                    a, b = wall[2] + run * i / n, wall[2] + run * (i + 1) / n
                    along = self.spot(level, (wall[0], wall[1], a, b, wall[4]), width, "mid", 0.3)
                    if along is not None:
                        m = sum(q["level"] == level for q in self.windows) + 1
                        self.windows.append({"id": f"W{level[1:]}-{m}", "level": level, "area": r["id"], "axis": wall[0], "at": r2(wall[1]), "along": along, "width": width, "height": height, "sill": sill, "pass": False})

    # ---- the stair ----
    def stair(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Two flights with a landing: up on one side, back on the other."""
        s = self.frame["stair"]
        if not s:
            return [], []
        x0, z0, x1, z1 = s["box"]
        along_x = s["to"][0] == "x"
        low, high, a, b = (z0, z1, x0, x1) if along_x else (x0, x1, z0, z1)
        width = r2(min(1.1, (high - low - WALL - 0.1) / 2))
        first, second = r2(low + WALL / 2 + width / 2), r2(high - WALL / 2 - width / 2)
        front, sign = (a, 1) if s["to"][1] == "-" else (b, -1)
        run = b - a - WALL / 2 - 0.05 - width        # to the very wall: a slit behind the landing would be a trap
        begin, end, far = r2(front + sign * 0.05), r2(front + sign * (0.05 + run)), r2(front + sign * (0.05 + run + width / 2))
        at = (lambda t, y, q: [q, y, t]) if along_x else (lambda t, y, q: [t, y, q])
        stairs, guards = [], []
        for k in range(self.floors - 1):
            y, up = STOREY * k, STOREY * (k + 1)
            mid = (y + up) / 2
            stairs.append({"id": f"ST{k + 1}", "name": f"Лестница на {_NTH[k + 1]} этаж", "kind": "u", "levels": [f"F{k + 1}", f"F{k + 2}"], "between": [f"{(k + 1) * 100 + 1}", f"{(k + 2) * 100 + 1}"], "width": width, "rise": STOREY,
                           "polygon": ld.rounded(ld.box(x0, z0, x1, z1)), "path": [at(first, y, begin), at(first, mid, end), at(first, mid, far), at(second, mid, far), at(second, mid, end), at(second, up, begin)]})
        rail = lambda t: [front, t] if along_x else [t, front]
        guards.append({"id": f"G{self.floors}", "level": f"F{self.floors}", "points": ld.rounded([rail(low + WALL / 2), rail((low + high) / 2)])})
        return stairs, guards


# ---- what a maker is ---------------------------------------------------------------------------------------------------

def as_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    """A made house as the check and the drawing take a plan."""
    return {**pl.empty(), **{name: plan[name] for name in OWN}}


def lost(plan: Dict[str, Any]) -> List[str]:
    """Where a grown person does not get."""
    whole = as_plan(plan)
    whole["bodies"] = [b for b in whole["bodies"] if b["id"] == "adult"]
    got = check.check_house(whole, masks=False)
    return [p["title"] for p in got["problems"] if p["sign"] == "bad"]


def held(plan: Dict[str, Any], parts: Sequence[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"frame": plan["frame"]}
    for part in parts:
        if part != "frame":
            mine = {v["id"] for v in plan["levels"] if (v["id"] in ("F1", "OUT")) == (part == "low")}
            out[part] = {name: [r for r in plan[name] if r["level"] in mine] for name in ("areas", "links", "windows")}
    return out


def frame(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {"area": plan["area"], "floors": plan["frame"]["floors"]}


def make(rules: Dict[str, Any], setting: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any]) -> Dict[str, Any]:
    return Home(rules, layout, seed, keep).make()


def facts(plan: Dict[str, Any]) -> List[List[str]]:
    inside = [a for a in plan["areas"] if a["level"] != "OUT"]
    size = {a["id"]: abs(ld.area_of(a["polygon"])) for a in inside}
    way = sum(v for a, v in size.items() if next(q for q in inside if q["id"] == a)["role"] in ("hall", "entry"))
    b = plan["frame"]["blocks"][0][0]
    return [["Комнаты", str(sum(a["role"] not in ("hall", "entry") for a in inside))], ["Площадь", f"{plan['area']} м²"], ["Этажи", str(plan["floors"])], ["Снаружи", f"{b[2] - b[0] + WALL:.1f} × {b[3] - b[1] + WALL:.1f} м".replace(".", ",")],
            ["Спальни", str(sum(a["role"] in ("bedroom", "child") for a in inside))], ["Коридоры и лестница", f"{round(100 * way / max(1, sum(size.values())))} %"]]


def size(plan: Dict[str, Any]) -> str:
    return f"{plan['area']} м²"


# ---- a house where it stands ---------------------------------------------------------------------------------------------

def placed(plan: Dict[str, Any], x: float, z: float, yaw: int, y: float = 0) -> Tuple[Dict[str, Dict[str, Any]], List[float]]:
    """The records of a plan in the metres of a map, and the point before its front door. The middle of the main block comes to the point, the front looks where ``yaw`` says, the lowest floor lies at ``y``."""
    b = plan["frame"]["blocks"][0][0]
    cx, cz = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    c, s = {0: (-1, 0), 90: (0, -1), 180: (1, 0), 270: (0, 1)}[yaw % 360]
    turn = lambda px, pz: (px * c + pz * s, -px * s + pz * c)

    def at(px: float, pz: float) -> List[float]:
        qx, qz = turn(px - cx, pz - cz)
        return [r2(x + qx), r2(z + qz)]

    def wall(o: Dict[str, Any]) -> Dict[str, Any]:
        by_x = o["axis"] == "x"
        px, pz = at(o["at"], o["along"]) if by_x else at(o["along"], o["at"])
        n, t = (turn(1, 0), turn(0, 1)) if by_x else (turn(0, 1), turn(1, 0))
        axis = "x" if abs(n[0]) > 0.5 else "z"
        k = 0 if axis == "x" else 1
        out = {**o, "axis": axis, "at": (px, pz)[k], "along": (px, pz)[1 - k]}
        if "swing" in o:
            out["swing"] = int(o["swing"] * n[k])
            out["hinge"] = o["hinge"] if t[1 - k] > 0 else {"low": "high", "high": "low"}[o["hinge"]]
        return out
    out: Dict[str, Dict[str, Any]] = {}
    for name in OWN:
        for r in plan[name]:
            r = wall(r) if "axis" in r else dict(r)
            for key in ("polygon", "points"):
                if key in r:
                    r[key] = [at(*p) for p in r[key]]
            if "path" in r:
                r["path"] = [[(q := at(p[0], p[2]))[0], r2(p[1] + y), q[1]] for p in r["path"]]
            if y and "y" in r:
                r["y"] = r2(r["y"] + y)
            out.setdefault(name, {})[r.pop("id")] = r
    return out, at(plan["frame"]["door"], -0.9)


def led(points: List[List[float]], door: Sequence[float], yaw: int) -> List[List[float]]:
    """A path that came to the middle of a front goes along it to the door."""
    fx, fz = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}[yaw % 360]
    first, *rest = points
    ahead = [r2(first[0] + fx * 0.9), r2(first[1] + fz * 0.9)]
    return points if math.dist(ahead, door) < 0.3 else [[r2(door[0] - fx * 0.9), r2(door[1] - fz * 0.9)], list(door), ahead, *rest]


def furnish(w: float, d: float, floors: int, seed: str) -> Optional[Dict[str, Any]]:
    """The inside of a house that stands already: its sides over the walls and its floors. None - it is too small for a house."""
    dice = random.Random(f"{seed}:inside")
    sides = (r2(w - WALL), r2(d - WALL))
    for n in range(min(floors, len(_NTH)), 0, -1):
        fit = [k for k in LAYOUTS if k != "wing" and all(a >= b for a, b in zip(sides, LEAST[k][n == 1]))] or [k for k in ("hut",) if all(a >= b for a, b in zip(sides, LEAST[k][n == 1]))]
        if fit:
            area = sides[0] * sides[1] * n
            needs = USUAL + [k for k, room in (("child", 90), ("office", 110), ("laundry", 130), ("garage", 170)) if area > room and dice.random() < 0.6]
            return Home({"area": area, "floors": n, "bedrooms": min(6, max(1, round(area / 55))), "needs": needs}, dice.choice(fit), dice.randrange(2 ** 31), {}, sides).make()
    return None


def build(plan: Dict[str, Any], setting: Dict[str, Any], scene: Scene, inside: bool = True) -> Dict[str, Any]:
    """The house on its own ground by a street."""
    main = plan["frame"]["blocks"][0][0]
    cx, cz = (main[0] + main[2]) / 2, (main[1] + main[3]) / 2
    moved = lambda b: [r2(b[0] - cx), r2(b[1] - cz), r2(b[2] - cx), r2(b[3] - cz)]
    blocks = [(moved(b), n) for b, n in plan["frame"]["blocks"]]
    changes, door = placed(plan, 0, 0, 180)
    out = [p for a in changes["areas"].values() for p in a["polygon"]]
    x0, z0, x1, z1 = min(p[0] for p in out), min(p[1] for p in out), max(p[0] for p in out), max(p[1] for p in out)
    lot = [r2(x0 - 5), r2(z0 - 5), r2(x1 + 5), r2(z1 + 8)]
    wide, walk = setting["road"][1], setting["walk"]
    street = r2(lot[1] - walk - wide / 2 - 0.4)
    half = math.ceil(max(map(abs, [*lot, street - wide / 2 - walk])) + 4)
    scene.polygon("ground", "Ground", "Terrain", ld.box(-half, -half, half, half), LEVELS["ground"], "grass")
    line = [[-half, street], [half, street]]
    if walk:
        scene.road("walk-1", "Streets", "Sidewalk_1", line, wide + 2 * walk, LEVELS["walk"], "paving", half)
    scene.road("road-1", "Streets", "Road_1", line, wide, LEVELS["road"], "asphalt" if walk else "earth", half)
    group = "House_01"
    scene.polygon("house-1-yard", group, "Lawn", ld.box(*lot), LEVELS["yard"], "lawn")
    path = {"points": [[door[0], r2(street + wide / 2)], [door[0], r2(door[1] + 0.8)]], "width": 1.4}
    scene.road("house-1-path", group, "Path", path["points"], path["width"], LEVELS["path"], "path")
    edge = WALL / 2
    for n, ((bx0, bz0, bx1, bz1), floors) in enumerate(blocks):      # the wing comes up to the wall of the main block
        walls = [r2(v) for v in (bx0 - edge, bz0 - edge, bx1 + edge, bz1 - edge if n else bz1 + edge)]
        shell(scene, group, f"house-1-wing-{n}" if n else "house-1", f"Building_Wing_{n}" if n else "Building", walls, STOREY * floors, floors, setting["roof"], 180)
    for k, a in changes["areas"].items():
        if a["level"] == "OUT":
            scene.polygon(f"house-1-terrace-{k}", group, "Patio", a["polygon"], LEVELS["plaza"], "paving")
    if setting["fence"] >= 0.35:
        for k, side in enumerate(fence(lot, path), 1):
            scene.box(f"house-1-fence-{k}", group, f"Fence_{k}", side, 0, 1.1, "fence")
    for n, (x, z) in enumerate(((lot[0] + 2.2, lot[3] - 2.4), (lot[2] - 2.4, lot[3] - 2.8), (lot[0] + 2.4, lot[1] + 2.2)), 1):
        scene.thing(f"tree-{n}", "Trees", f"Tree_{n}", "tree", x, z, (n * 47) % 360, [3.6, 5.5, 3.6])
    return {group: {"title": TITLE, "changes": changes}}


__all__ = ["LAYOUTS", "NEEDS", "PARTS", "as_plan", "build", "facts", "frame", "furnish", "held", "lost", "make", "outline", "placed", "size"]
