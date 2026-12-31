"""A place under the ground: halls, the ways between them and the order one goes through them.

Everything stands on a lattice of whole metres by the middle lines of the walls; between the halls is rock. A layout places the
halls and says which of them are joined; a way is looked for through the rock round everything that is there and may run into a
way that leads to the same hall. The order comes last: the entrance, the goal, and a locked door. The door is one without which
the goal cannot be reached, and its key lies on this side of it - so nobody is ever shut in or out.
"""
from __future__ import annotations

import heapq
import math
import random
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from .. import plan as pl
from .. import things
from . import land as ld
from .homes import WALL, outline
from .land import r2
from .scene import Scene

Cell = Tuple[int, int]
Room = Dict[str, Any]

TITLE, SIGN, EXAMPLE = "Подземелье", "dungeon", "запутанное подземелье, 12 залов, ключ и сокровищница"
NUMBERS = [{"id": "size", "title": "Размер", "min": 40, "max": 140, "step": 10, "value": 70, "unit": "м", "words": {50: ["маленьк*", "крошечн*", "small"], 110: ["больш*", "огромн*", "large"]}, "count": ["м(?!²)", "метр"]},
           {"id": "rooms", "title": "Залов", "min": 4, "max": 24, "step": 1, "value": 9, "unit": "", "count": ["зал", "комнат", "пещер", "грот", "отсек", "room"]},
           {"id": "loops", "title": "Обходных путей", "min": 0, "max": 100, "step": 10, "value": 30, "unit": "%", "words": {0: ["прям*", "линейн*", "linear"], 80: ["запутан*", "обходн*", "петл*", "tangled"]}, "count": ["%"]}]
LAYOUTS = {"chain": "Цепочка залов", "tree": "Ветвистое", "ring": "Кольцо", "spine": "Главный ход", "grid": "Сеть залов", "great": "Вокруг большого зала", "maze": "Лабиринт", "halves": "Две половины", "caves": "Пещеры"}
PARTS = {"rooms": "Залы", "ways": "Ходы", "doors": "Двери и ключи"}
WITH = {"ways": ["rooms"], "doors": ["rooms", "ways"]}
INSIDE, OPENS = "", "house"
NEEDS = {"lock": "Запертая дверь и ключ", "treasure": "Сокровищница", "great": "Большой зал", "camp": "Место отдыха", "secret": "Тайник", "columns": "Колонны"}
USUAL = ["lock", "treasure", "great", "columns"]
OF_WORDS = {"lock": ["ключ*", "заперт*", "замок", "замк*", "key*", "locked"], "treasure": ["сокровищ*", "клад*", "сундук*", "хранилищ*", "treasure*", "vault*"], "great": ["большой зал", "больш* зал*", "босс*", "арен*", "тронн*", "boss*", "arena*"],
            "camp": ["отдых*", "привал*", "стоянк*", "лагер*", "camp*", "rest*"], "secret": ["тайник*", "тайн*", "потайн*", "секретн*", "secret*"], "columns": ["колонн*", "column*", "pillar*"]}

LEVEL, HOUSE = "D1", "Dungeon_01"
STREET = "street"
GAP = 3                         # rock between two halls: there is always place for a way
WIDE = 2                        # of a way, between the middles of its walls
HIGH = {"room": 3.2, "great": 5.0, "way": 2.6}
OWN = ("levels", "areas", "links", "paths")
SIDES = ((1, 0), (-1, 0), (0, 1), (0, -1))
END = 9                         # not a side: a way that has come
PLAIN = ("guard", "crypt", "cell", "shrine", "store")      # what a hall is when it is nothing special


class Side(NamedTuple):
    """A place for an opening two metres wide: the wall and its middle."""
    axis: str
    at: int
    along: int


# ---- the halls ------------------------------------------------------------------------------------------------------

def _far(a: Sequence[float], b: Sequence[float]) -> float:
    """Rock between two boxes, by the longer way."""
    return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def _middle(r: Room) -> Tuple[float, float]:
    x0, z0, x1, z1 = r["box"]
    return (x0 + x1) / 2, (z0 + z1) / 2


class Halls:
    """Places the halls of a layout: ``rooms`` and ``pairs`` - which are joined first of all."""

    def __init__(self, size: int, count: int, great: bool, dice: random.Random):
        self.size, self.count, self.great, self.dice = size, count, great, dice
        self.rooms: List[Room] = []
        self.usual = min(13.0, max(5.0, math.sqrt(0.3 * size * size / count)))

    def side(self, by: float = 1.0, most: float = 99) -> int:
        return int(max(4, min(most, round(self.usual * by * self.dice.uniform(0.72, 1.32)))))

    def add(self, x0: float, z0: float, w: int, d: int, **more: Any) -> bool:
        box = [int(round(x0)), int(round(z0)), int(round(x0)) + int(w), int(round(z0)) + int(d)]
        if min(box) < 1 or max(box) > self.size - 1 or any(_far(box, r["box"]) < GAP for r in self.rooms):
            return False
        self.rooms.append({"box": box, **more})
        return True

    def strewn(self, count: int, box: Optional[Sequence[int]] = None, tries: int = 260) -> None:
        """Halls here and there: where they do not fit they become smaller."""
        x0, z0, x1, z1 = box or (1, 1, self.size - 1, self.size - 1)
        big = self.great and not any(r.get("great") for r in self.rooms)
        for k in range(count):
            for n in range(tries):
                by = (1.7 if big and k == 0 else 1.0) * (1 - 0.5 * n / tries)
                w, d = self.side(by, x1 - x0), self.side(by, z1 - z0)
                if self.add(self.dice.randint(x0, max(x0, x1 - w)), self.dice.randint(z0, max(z0, z1 - d)), w, d, **({"great": True} if big and k == 0 else {})):
                    break

    def celled(self) -> List[Optional[int]]:
        """A hall in every square of a net; the net is as near to a square as the number lets it be."""
        cols = math.ceil(math.sqrt(self.count))
        rows = math.ceil(self.count / cols)
        step, high = (self.size - 2) / cols, (self.size - 2) / rows
        out: List[Optional[int]] = []
        big = self.dice.randrange(self.count) if self.great else -1
        for k in range(cols * rows):
            j, i = divmod(k, cols)
            if j % 2:
                i = cols - 1 - i        # row after row as a snake goes
            if k >= self.count:
                break
            by = 1.5 if k == big else 1.0
            w, d = self.side(by, int(step) - GAP), self.side(by, int(high) - GAP)
            x, z = 1 + i * step + self.dice.uniform(1, max(1, step - w - 1.6)), 1 + j * high + self.dice.uniform(1, max(1, high - d - 1.6))
            out.append(len(self.rooms) - 1 if self.add(x, z, w, d, **({"great": True} if k == big else {})) else None)
        return out

    def lay(self, layout: str) -> List[Tuple[int, int]]:
        size, dice, count = self.size, self.dice, self.count
        if layout == "chain":
            row = [i for i in self.celled() if i is not None]
            return list(zip(row, row[1:]))
        if layout == "grid":
            self.celled()
            return []
        if layout == "ring":
            side = int(max(5, min(size * 0.3, self.usual * 1.4)))
            at = (size - side) // 2
            self.add(at, at, side, side, great=self.great)
            far, start, row = size / 2 - 1, dice.uniform(0, math.tau), []
            for k in range(count - 1):
                a = start + math.tau * k / (count - 1)
                most = max(4, math.tau * far * 0.8 / (count - 1) - GAP)
                c, s = math.cos(a), math.sin(a)
                by = 1 / max(abs(c), abs(s))        # along the sides of a square and not of a circle: the corners are not lost
                for less in (1, 0.8, 0.6, 0.4):     # between the middle and the edge there may be little room
                    w, d = self.side(less, most), self.side(less, most)
                    x, z = size / 2 + c * by * (far - w / 2) - w / 2, size / 2 + s * by * (far - d / 2) - d / 2
                    if self.add(min(size - 1 - w, max(1, x)), min(size - 1 - d, max(1, z)), w, d):
                        row.append(len(self.rooms) - 1)
                        break
            return [*zip(row, row[1:]), *([(row[-1], row[0])] if len(row) > 2 else []), *([(0, dice.choice(row))] if row and self.rooms[0]["box"][0] == at else [])]
        if layout == "spine":
            across, wide = dice.random() < 0.5, 4
            at = int(size * dice.uniform(0.42, 0.58)) - wide // 2
            flip = (lambda b: [b[1], b[0], b[3], b[2]]) if across else (lambda b: b)
            self.rooms.append({"box": flip([at, 2, at + wide, size - 2]), "spine": True})
            pairs, left = [], count - 1
            for side, n in ((0, left // 2), (1, left - left // 2)):
                t, step = 2.0, (size - 4) / max(1, n)
                for _ in range(n):
                    long, deep = self.side(1.1, int(step) - 2), self.side(1.8, (at if side == 0 else size - at - wide) - 1)
                    z = int(t + dice.uniform(0, max(0, step - long - 1)))
                    box = [at - deep, z, at, z + long] if side == 0 else [at + wide, z, at + wide + deep, z + long]
                    if long >= 4 and deep >= 4 and all(_far(flip(box), r["box"]) >= 1 for r in self.rooms[1:]):
                        self.rooms.append({"box": flip(box)})
                        pairs.append((0, len(self.rooms) - 1))
                    t += step
            if self.great and len(self.rooms) > 1:
                max(self.rooms[1:], key=lambda r: ld.area_of(ld.box(*r["box"])))["great"] = True
            return pairs
        if layout == "great":
            side = int(max(9, size * dice.uniform(0.32, 0.4)))
            deep = int(max(9, side * dice.uniform(0.75, 1.0)))
            self.add((size - side) // 2, (size - deep) // 2, side, deep, great=True)
            self.strewn(count - 1)
            return [(0, k) for k in range(1, len(self.rooms)) if dice.random() < 0.55]
        if layout == "maze":
            n = max(4, int(size * 0.55) // 3)
            side = 3 * n - 1
            x0, z0 = (int(v + dice.uniform(-0.12, 0.12) * size) for v in ((size - side) / 2, (size - side) / 2))
            self.rooms.append({"box": [x0, z0, x0 + side, z0 + side], "maze": True, "boxes": _maze(x0, z0, n, dice)})
            self.strewn(count - 1)
            return [(0, k) for k in range(1, len(self.rooms))]
        if layout == "halves":
            cut = int(size * dice.uniform(0.42, 0.58))
            turn = dice.random() < 0.5
            one, two = [1, 1, cut - 2, size - 1], [cut + 2, 1, size - 1, size - 1]
            if turn:
                one, two = ([b[1], b[0], b[3], b[2]] for b in (one, two))
            self.strewn(max(1, round(count * cut / size)), one)
            for r in self.rooms:
                r["half"] = 0
            here = len(self.rooms)
            self.strewn(count - here, two)
            for r in self.rooms[here:]:
                r["half"] = 1
            return []
        self.strewn(count)      # tree, caves
        return []


def _maze(x0: int, z0: int, n: int, dice: random.Random) -> List[List[int]]:
    """Lanes two metres wide with a metre of rock between them; there is one way between any two places, so it is one area."""
    seen, stack, boxes = {(0, 0)}, [(0, 0)], [[x0, z0, x0 + 2, z0 + 2]]
    while stack:
        i, j = stack[-1] if dice.random() < 0.8 else dice.choice(stack)
        ways = [(i + a, j + b) for a, b in SIDES if 0 <= i + a < n and 0 <= j + b < n and (i + a, j + b) not in seen]
        if not ways:
            stack.remove((i, j))
            continue
        p, q = dice.choice(ways)
        seen.add((p, q))
        stack.append((p, q))
        boxes.append([x0 + 3 * min(i, p), z0 + 3 * min(j, q), x0 + 3 * max(i, p) + 2, z0 + 3 * max(j, q) + 2])
    return boxes


def _pairs(rooms: List[Room], first: List[Tuple[int, int]], loops: float, dice: random.Random) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    """Which halls are joined: so that all hang together by the shortest, and some more ways round."""
    n = len(rooms)
    far = lambda a, b: math.dist(_middle(rooms[a]), _middle(rooms[b])) * (0.5 if rooms[a].get("great") or rooms[b].get("great") else 1.0) + (1000 if rooms[a].get("half") != rooms[b].get("half") else 0)
    every = sorted((far(a, b), a, b) for a in range(n) for b in range(a + 1, n))
    group = list(range(n))

    def root(k: int) -> int:
        while group[k] != k:
            k = group[k]
        return k
    out = []
    for a, b in [*first, *((a, b) for _, a, b in every)]:
        if root(a) != root(b):
            group[root(a)] = root(b)
            out.append((a, b))
    have = {frozenset(p) for p in out}
    out += [p for p in first if frozenset(p) not in have]
    have |= {frozenset(p) for p in first}
    near = lambda a, b: all(math.dist(_middle(rooms[a]), _middle(rooms[k])) ** 2 + math.dist(_middle(rooms[b]), _middle(rooms[k])) ** 2 > math.dist(_middle(rooms[a]), _middle(rooms[b])) ** 2 for k in range(n) if k not in (a, b))
    more = [(a, b) for f, a, b in every if frozenset((a, b)) not in have and f < 1000 and near(a, b)]
    dice.shuffle(more)
    return out, more[:round(len(more) * loops / 100)]


# ---- the ways ---------------------------------------------------------------------------------------------------------

def cells_of(boxes: Iterable[Sequence[float]]) -> Set[Cell]:
    return {(i, j) for b in boxes for i in range(int(b[0]), int(b[2])) for j in range(int(b[1]), int(b[3]))}


class Rock:
    """The ground with what is dug in it: whose every square metre is."""

    def __init__(self, size: int, rooms: List[Room]):
        self.size = size
        self.own: Dict[Cell, str] = {c: r["id"] for r in rooms for c in cells_of(r.get("boxes") or [r["box"]])}
        self.ways: List[Dict[str, Any]] = []
        self.joins: List[Dict[str, Any]] = []
        self.leads: Dict[str, Set[str]] = {}       # to which ways one can come to be in the hall

    def beside(self, i: int, j: int) -> List[Tuple[str, Side]]:
        """Whose walls a square of 2 × 2 metres stands against by the whole of its side."""
        out = []
        for (p, q), side in (((i + 2, j), Side("x", i + 2, j + 1)), ((i - 1, j), Side("x", i, j + 1)), ((i, j + 2), Side("z", j + 2, i + 1)), ((i, j - 1), Side("z", j, i + 1))):
            other = (p, q + 1) if side.axis == "x" else (p + 1, q)
            who = self.own.get((p, q))
            if who and self.own.get(other) == who:
                out.append((who, side))
        return out

    def free(self, i: int, j: int) -> bool:
        return 0 < i and 0 < j and i + 1 < self.size - 1 and j + 1 < self.size - 1 and not any((i + a, j + b) in self.own for a in (0, 1) for b in (0, 1))

    def crowded(self, i: int, j: int) -> int:
        return sum((i + a, j + b) in self.own for a, b in ((-1, 0), (-1, 1), (2, 0), (2, 1), (0, -1), (1, -1), (0, 2), (1, 2)))

    def direct(self, a: Room, b: Room) -> Optional[Side]:
        """Halls that stand wall to wall need no way."""
        (ax0, az0, ax1, az1), (bx0, bz0, bx1, bz1) = a["box"], b["box"]
        if ax1 == bx0 or bx1 == ax0:
            low, high = max(az0, bz0), min(az1, bz1)
            return Side("x", ax1 if ax1 == bx0 else ax0, (low + high) // 2) if high - low >= 2 else None
        if az1 == bz0 or bz1 == az0:
            low, high = max(ax0, bx0), min(ax1, bx1)
            return Side("z", az1 if az1 == bz0 else az0, (low + high) // 2) if high - low >= 2 else None
        return None

    def join(self, a: str, b: str, side: Side) -> None:
        self.joins.append({"id": f"L{len(self.joins) + 1}", "between": [a, b], "axis": side.axis, "at": side.at, "along": side.along})

    def aside(self, i: int, j: int, whose: Set[str], halls: Dict[str, Room]) -> Tuple[float, Optional[Tuple[str, Side]]]:
        """Where a way that stands here comes into one of these, and how far from the middle of the wall it is: a door in a corner looks poor."""
        best: Tuple[float, Optional[Tuple[str, Side]]] = (math.inf, None)
        for who, side in self.beside(i, j):
            if who in whose:
                box = halls[who]["box"] if who in halls else None
                off = 0.0 if box is None else abs(side.along - (box[1] + box[3] if side.axis == "x" else box[0] + box[2]) / 2)
                if off < best[0]:
                    best = (off, (who, side))
        return best

    def dig(self, a: Room, b: Room, most: float = math.inf) -> bool:
        """A way from one hall to another, straight where it can be, off the walls of the others; one longer than ``most`` is not worth it."""
        side = self.direct(a, b)
        if side:
            self.join(a["id"], b["id"], side)
            return True
        halls = {a["id"]: a, b["id"]: b}
        froms, goals = {a["id"], *self.leads.get(a["id"], ())}, {b["id"], *self.leads.get(b["id"], ())}
        if froms & goals:       # they are joined by a way that is there
            return True
        x, z = _middle(b)
        guess = lambda i, j: max(0.0, abs(i + 1 - x) - (b["box"][2] - b["box"][0]) / 2) + max(0.0, abs(j + 1 - z) - (b["box"][3] - b["box"][1]) / 2)
        heap: List[Tuple[float, float, int, int, int]] = []
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {}
        cost: Dict[Tuple[int, int, int], float] = {}
        x0, z0, x1, z1 = a["box"]
        around = {(i, j) for i in range(x0 - 2, x1 + 1) for j in range(z0 - 2, z1 + 1)} | {(i + p, j + q) for (i, j), who in self.own.items() if who in froms and who != a["id"] for p in (-2, -1, 0, 1) for q in (-2, -1, 0, 1)}
        for i, j in sorted(around):
            if self.free(i, j) and (off := self.aside(i, j, froms, halls)[0]) < math.inf:
                cost[i, j, -1], came[i, j, -1] = 0.4 * off, None
                heap.append((0.4 * off + guess(i, j), 0.4 * off, i, j, -1))
        heapq.heapify(heap)
        while heap:
            hope, gone, i, j, way = heapq.heappop(heap)
            if hope > most:
                return False
            if gone > cost[i, j, way] + 1e-9:
                continue
            if way == END:
                break
            off, _ = self.aside(i, j, goals, halls)
            if off < math.inf:
                n = (i, j, END)
                if gone + 0.4 * off < cost.get(n, math.inf):
                    cost[n], came[n] = gone + 0.4 * off, (i, j, way)
                    heapq.heappush(heap, (cost[n], cost[n], *n))
            for k, (p, q) in enumerate(SIDES):
                n = (i + p, j + q, k)
                if not self.free(n[0], n[1]):
                    continue
                now = gone + 1 + 0.35 * self.crowded(n[0], n[1]) + (2.5 if way not in (-1, k) else 0)
                if now < cost.get(n, math.inf):
                    cost[n], came[n] = now, (i, j, way)
                    heapq.heappush(heap, (now + guess(n[0], n[1]), now, *n))
        else:
            return False
        line, at = [], came[i, j, way]
        while at is not None:
            line.append((at[0], at[1]))
            at = came[at]
        line.reverse()
        ident = f"W{len(self.ways) + 1}"
        begin, end = self.aside(*line[0], froms, halls)[1], self.aside(*line[-1], goals, halls)[1]
        bends = [p for k, p in enumerate(line) if k in (0, len(line) - 1) or (p[0] - line[k - 1][0], p[1] - line[k - 1][1]) != (line[k + 1][0] - p[0], line[k + 1][1] - p[1])]
        boxes = [[min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]) + WIDE, max(p[1], q[1]) + WIDE] for p, q in zip(bends, bends[1:] or bends)]
        self.ways.append({"id": ident, "boxes": boxes})
        self.own.update(dict.fromkeys(cells_of(boxes), ident))
        for who, s in (begin, end):
            self.join(who, ident, s)
        for r in (a["id"], b["id"]):
            self.leads.setdefault(r, set()).add(ident)
        return True


def _hang(ids: Iterable[str], joins: Iterable[Dict[str, Any]], start: str, shut: Iterable[str] = ()) -> Dict[str, int]:
    """What can be come to from ``start``, and by how many doors."""
    shut, beside = set(shut), {i: [] for i in ids}
    for q in joins:
        if q["id"] not in shut:
            for a, b in (q["between"], q["between"][::-1]):
                beside[a].append(b)
    seen, row = {start: 0}, [start]
    for a in row:
        for b in beside[a]:
            if b not in seen:
                seen[b] = seen[a] + 1
                row.append(b)
    return seen


# ---- the order ----------------------------------------------------------------------------------------------------------

def _mouths(rock: Rock, room: Room) -> List[Side]:
    """Where a hall can have a door to the outside: nothing is dug behind this wall up to the edge."""
    x0, z0, x1, z1 = room["box"]
    out = []
    for axis, at, step, low, high in (("z", z0, -1, x0, x1), ("z", z1, 1, x0, x1), ("x", x0, -1, z0, z1), ("x", x1, 1, z0, z1)):
        mid = (low + high) // 2
        for along in sorted(range(low + 1, high), key=lambda v: abs(v - mid)):
            t, clear = at if step > 0 else at - 1, True
            while clear and 0 <= t < rock.size:
                clear = not any(((t, along + k) if axis == "x" else (along + k, t)) in rock.own for k in (-1, 0))
                t += step
            if clear:
                out.append(Side(axis, at, along))
                break
    return out


def _order(rock: Rock, rooms: List[Room], needs: Sequence[str], dice: random.Random, caves: bool, said: List[str]) -> Dict[str, Any]:
    """The entrance, the goal, the locked door and its key, and what each hall is for."""
    ids, by = [r["id"] for r in rooms] + [w["id"] for w in rock.ways], {r["id"]: r for r in rooms}
    halls = [r for r in rooms if not r.get("maze") and not r.get("spine")]
    doors = {r["id"]: [q for q in rock.joins if r["id"] in q["between"]] for r in rooms}
    mouths = {r["id"]: m for r in rooms if not r.get("maze") and (m := _mouths(rock, r))}
    if not mouths:
        raise ValueError("Залы не поместились: прибавь размер")
    deep = {k: max(_hang(ids, rock.joins, k).values()) for k in mouths}
    best = max(deep.values())
    start = dice.choice([k for k in mouths if deep[k] >= best - 2 and not (by[k].get("great") and len(mouths) > 1)] or list(mouths))
    steps = _hang(ids, rock.joins, start)
    rest = [r["id"] for r in halls if r["id"] != start]
    ends = [k for k in rest if len(doors[k]) == 1]
    role: Dict[str, str] = {start: "mouth", **{r["id"]: "maze" for r in rooms if r.get("maze")}, **{r["id"]: "way" for r in rooms if r.get("spine") and r["id"] != start}}
    goal = max(rest, key=lambda k: (steps[k] + 2 * (k in ends) + ((-4 if "treasure" in needs else 0.5) if by[k].get("great") else 0), dice.random()), default=start)
    if goal == start:
        said.append("Поместился один зал: идти дальше некуда. Прибавь размер.")
        needs = [k for k in needs if k not in ("treasure", "lock")]
    if "treasure" in needs:
        role[goal] = "treasury"
    great = [r["id"] for r in halls if r.get("great") and r["id"] not in role]
    if great:
        role[great[0]] = "great"
    lock: List[str] = []
    key = ""
    if "lock" in needs:
        cuts = [q["id"] for q in rock.joins if goal not in _hang(ids, rock.joins, start, [q["id"]])]      # without any of these there is no way to the goal
        near = lambda q: min(steps[k] for k in next(j for j in rock.joins if j["id"] == q)["between"])
        halves = [q for q in cuts if len({by[k].get("half") for k in _hang(ids, rock.joins, start, [q]) if k in by} - {None}) == 1 and any(r.get("half") for r in rooms)]
        choice = [halves[0]] if halves else [max(cuts, key=near)] if cuts else [q["id"] for q in doors[goal]]
        here = _hang(ids, rock.joins, start, choice)
        places = [k for k in rest if k in here and k != goal]
        if places:
            way = {k for k in ids if steps[k] < steps[goal]}
            worth = lambda k: here[k] + 3 * (k in ends) + 2 * (k not in way) - 4 * (k in role)
            key = max(places, key=lambda k: (worth(k) + dice.uniform(0, 2.5)))
            lock = choice
        else:
            said.append("Ключ положить некуда: до запертой двери нет ни одного зала. Прибавь залов.")
    free = [k for k in rest if k not in role and k != key and k != goal]
    if "secret" in needs:
        spare = [k for k in free if k in ends]
        if spare:
            pick = min(spare, key=lambda k: (ld.area_of(ld.box(*by[k]["box"])), k))
            role[pick] = "secret"
            free.remove(pick)
        else:
            said.append("Тайник сделать негде: нет свободного тупика. Прибавь залов или убавь обходных путей.")
    if "camp" in needs:
        if free:
            half = steps[goal] / 2
            pick = min(free, key=lambda k: (abs(steps[k] - half), k))
            role[pick] = "camp"
            free.remove(pick)
        else:
            said.append("Для места отдыха не осталось зала.")
    plain = list(PLAIN)
    dice.shuffle(plain)
    for n, k in enumerate(sorted((k for k in rest if k not in role), key=lambda k: steps[k])):
        role[k] = "cave" if caves else "guard" if k == key else plain[n % len(plain)]
    shut = {}
    for q in rock.joins:
        a, b = q["between"]
        hall = next((k for k in (a, b) if k in by), None)
        if hall is None:
            shut[q["id"]] = "open_zone"
        elif q["id"] in lock or role.get(hall) in ("secret", "treasury", "camp", "cell") or not caves and not by[hall].get("great") and dice.random() < 0.45:
            shut[q["id"]] = "door"
        else:
            shut[q["id"]] = "arch"
    return {"start": start, "goal": goal, "key": key, "lock": lock, "role": role, "doors": shut, "mouth": list(dice.choice(mouths[start]))}


# ---- the whole place ------------------------------------------------------------------------------------------------------

def _rough(polygon: List[List[float]], keep: List[Tuple[str, float, float, float]], most: float, dice: random.Random) -> List[List[float]]:
    """The walls of a cave: each goes in and out, never past the straight one, and is straight at the openings."""
    if sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(polygon, polygon[1:] + polygon[:1])) < 0:
        polygon = polygon[::-1]
    n, out = len(polygon), []
    edges = []
    for k in range(n):
        (ax, az), (bx, bz) = polygon[k], polygon[(k + 1) % n]
        run = math.dist((ax, az), (bx, bz))
        ex, ez = (bx - ax) / run, (bz - az) / run
        axis = "x" if abs(ez) > 0.5 else "z"
        holes = sorted((min(s, t), max(s, t)) for o_axis, at, along, wide in keep if o_axis == axis and abs(at - (ax if axis == "x" else az)) < 0.3
                       for s, t in [sorted((((along - v) - (az if axis == "x" else ax)) * (ez if axis == "x" else ex)) for v in (-wide / 2 - 0.2, wide / 2 + 0.2))] if t > 0 and s < run)
        edges.append((ax, az, ex, ez, run, holes))
    turn = lambda a, b: a[2] * b[3] - a[3] * b[2]
    for k, (ax, az, ex, ez, run, holes) in enumerate(edges):
        before, after = edges[k - 1], edges[(k + 1) % n]
        first, last = (holes[0][0] if holes else run / 2), (run - holes[-1][1] if holes else run / 2)
        a = max(0.0, min(first, most * dice.uniform(0.7, 1.5))) if turn(before, edges[k]) > 0 else 0.0      # a corner that stands out is cut off
        b = max(0.0, min(last, most * dice.uniform(0.7, 1.5))) if turn(edges[k], after) > 0 else 0.0
        clear = lambda t, by: not any(s - by < t < e + by for s, e in holes)
        deep = lambda t: max(0.0, most * (1.1 * abs(2 * t / run - 1) ** 2 + dice.uniform(-0.45, 0.55)))        # hollow in the middle of a wall, round at its ends
        marks = {t: deep(t) if cut and clear(t, 0.9) else 0.0 for t, cut in ((a, a), (run - b, b))}
        for s, t in holes:
            marks[max(a, s)] = marks[min(run - b, t)] = 0.0
        t = a + dice.uniform(1.2, 2.4)
        while t < run - b - 0.8:
            if clear(t, 0.7):
                marks[t] = deep(t)
            t += dice.uniform(1.2, 2.4)
        for t in sorted(marks):
            p = [r2(ax + ex * t - ez * marks[t]), r2(az + ez * t + ex * marks[t])]
            if not out or math.dist(p, out[-1]) > 0.05:
                out.append(p)
    return out if math.dist(out[0], out[-1]) > 0.05 else out[:-1]


def _titles(setting: Dict[str, Any]) -> Dict[str, str]:
    known = things.load()["rooms"]
    return {**{k: known[k]["title"] for k in ("mouth", "treasury", "great", "camp", "secret", "guard", "crypt", "cell", "shrine", "store", "cave", "maze", "way") if k in known}, **(setting.get("depths") or {})}


def _way(rock: Rock, joins: List[Dict[str, Any]], start: Tuple[float, float], goal: Tuple[float, float]) -> List[List[float]]:
    """A line one walks by, off the walls: from a point to a point through the openings."""
    own = rock.own
    gates = set()
    for q in joins:
        for k in (-1, 0):
            a, b = ((q["at"] - 1, q["along"] + k), (q["at"], q["along"] + k)) if q["axis"] == "x" else ((q["along"] + k, q["at"] - 1), (q["along"] + k, q["at"]))
            gates |= {(a, b), (b, a)}
    inside = lambda c: all(own.get((c[0] + a, c[1] + b)) == own[c] for a, b in SIDES)
    first, last = ((int(p[0]), int(p[1])) for p in (start, goal))
    heap, came, cost = [(0.0, first, -1)], {first: None}, {first: 0.0}
    while heap:
        gone, at, way = heapq.heappop(heap)
        if at == last:
            break
        if gone > cost[at] + 1e-9:
            continue
        for k, (p, q) in enumerate(SIDES):
            to = (at[0] + p, at[1] + q)
            if to not in own or own[to] != own[at] and (at, to) not in gates:
                continue
            now = gone + (1.0 if inside(to) else 1.5) + (0.6 if way not in (-1, k) else 0)
            if now < cost.get(to, math.inf):
                cost[to], came[to] = now, at
                heapq.heappush(heap, (now, to, k))
    if last not in came:
        return []
    line, at = [], last
    while at is not None:
        line.append([at[0] + 0.5, at[1] + 0.5])
        at = came[at]
    line = [list(start), *line[::-1][1:-1], list(goal)]
    return [p for k, p in enumerate(line) if k in (0, len(line) - 1) or abs((p[0] - line[k - 1][0]) * (line[k + 1][1] - p[1]) - (p[1] - line[k - 1][1]) * (line[k + 1][0] - p[0])) > 1e-6]


def make(rules: Dict[str, Any], setting: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any]) -> Dict[str, Any]:
    dice = {k: random.Random(f"{seed}:{layout}:{k}") for k in ("rooms", "ways", "doors", "look")}
    size, needs, said = int(rules["size"]), rules["needs"], []
    if keep.get("rooms"):
        rooms, first = [dict(r) for r in keep["rooms"]["rooms"]], [tuple(p) for p in keep["rooms"]["pairs"]]
    else:
        halls = Halls(size, int(rules["rooms"]), "great" in needs or layout == "great", dice["rooms"])
        first, rooms = halls.lay(layout), halls.rooms
        for n, r in enumerate(rooms, 1):
            r.update(id=f"R{n}", look=dice["rooms"].randrange(2 ** 31))
    rock = Rock(size, rooms)
    if keep.get("ways"):
        rock.ways, rock.joins = [dict(w) for w in keep["ways"]["ways"]], [dict(q) for q in keep["ways"]["joins"]]
        for w in rock.ways:
            rock.own.update(dict.fromkeys(cells_of(w["boxes"]), w["id"]))
    else:
        asked, more = _pairs(rooms, first, float(rules["loops"]), dice["ways"])
        for a, b in asked:
            rock.dig(rooms[a], rooms[b])
        for a, b in more:
            rock.dig(rooms[a], rooms[b], 2 * math.dist(_middle(rooms[a]), _middle(rooms[b])) + 8)
        ids = lambda: [r["id"] for r in rooms] + [w["id"] for w in rock.ways]
        for _ in range(len(rooms)):       # a way was in the way of another: the halls left aside are joined to the nearest they can be
            here = _hang(ids(), rock.joins, rooms[0]["id"])
            away = [r for r in rooms if r["id"] not in here]
            if not away or not any(rock.dig(a, b) for a, b in sorted(((a, b) for a in away for b in rooms if b["id"] in here), key=lambda p: _far(p[0]["box"], p[1]["box"]))):
                break
        here = _hang(ids(), rock.joins, rooms[0]["id"])
        if len(here) < len(ids()):
            rooms = [r for r in rooms if r["id"] in here]
            rock.ways, rock.joins = [w for w in rock.ways if w["id"] in here], [q for q in rock.joins if q["between"][0] in here]
            rock.own = {c: who for c, who in rock.own.items() if who in here}
            first = []
    count = sum(not r.get("maze") and not r.get("spine") for r in rooms)
    if count + (layout in ("maze", "spine")) < int(rules["rooms"]) and not keep.get("rooms"):
        said.append(f"Залов вышло {count}, а не {int(rules['rooms'])}: больше не помещается. Прибавь размер.")
    order = keep.get("doors") or _order(rock, rooms, needs, dice["doors"], layout == "caves", said)
    return {"size": size, "layout": layout, "rooms": rooms, "pairs": [list(p) for p in first], "ways": rock.ways, "joins": rock.joins, "order": order, "said": said, **_drawn(rock, rooms, order, layout == "caves", needs, _titles(setting))}


def _drawn(rock: Rock, rooms: List[Room], order: Dict[str, Any], caves: bool, needs: Sequence[str], titles: Dict[str, str]) -> Dict[str, Any]:
    """The place as every other plan: areas, doors, what stands there and the way through."""
    role, areas, links, goods, many = order["role"], [], [], [], {}
    mouth = Side(*order["mouth"])
    wide = {"door": 1.2, "arch": 1.4, "open_zone": r2(WIDE - WALL)}
    for q in rock.joins:
        kind = order["doors"][q["id"]]
        links.append({"id": q["id"], "level": LEVEL, "kind": kind, "between": q["between"], "axis": q["axis"], "at": q["at"], "along": q["along"], "width": wide[kind], "height": HIGH["way"] if kind == "open_zone" else 2.2, "sill": 0,
                      **({"hinge": "low", "swing": 1} if kind == "door" else {})})
    links.append({"id": "L0", "level": LEVEL, "kind": "double", "between": [STREET, order["start"]], "axis": mouth.axis, "at": mouth.at, "along": mouth.along, "width": 1.6, "height": 2.4, "sill": 0, "hinge": "low", "swing": 1, "name": titles["mouth"]})
    roles = [role.get(r["id"], "way") for r in [*rooms, *rock.ways]]
    for r, kind in zip([*rooms, *rock.ways], roles):
        polygon = outline(r.get("boxes") or [r["box"]], WALL / 2)
        way = r["id"][0] == "W"
        if caves and not r.get("maze"):
            polygon = _rough(polygon, [(q["axis"], q["at"], q["along"], q["width"]) for q in links if r["id"] in q["between"]], 0.28 if way else min(1.4, 0.13 * min(r["box"][2] - r["box"][0], r["box"][3] - r["box"][1])), random.Random(f"{r.get('look') or r['id']}:walls"))
        many[kind] = many.get(kind, 0) + 1
        name = titles[kind] if roles.count(kind) == 1 else f"{titles[kind]} {many[kind]}"
        areas.append({"id": r["id"], "level": LEVEL, "name": name, "role": kind, "polygon": polygon, "height": HIGH["way"] if kind in ("way", "maze") else HIGH["great"] if r.get("great") else HIGH["room"]})
    named = {a["id"]: a["name"] for a in areas}
    by = {r["id"]: r for r in rooms}
    for q in links:
        if q["id"] in order["lock"]:
            q.update(name="Запертая дверь", note=f"Заперта. Ключ: {named[order['key']]}.")
        elif q["kind"] == "door" and "secret" in (role.get(k) for k in q["between"]):
            q.update(name="Потайная дверь", note="Не видна, пока её не найдут.")
    middle = lambda k: [r2(v) for v in _middle(by[k])]
    put = lambda ident, what, title, size, x, z: goods.append({"id": ident, "what": what, "name": title, "size": size, "x": r2(x), "z": r2(z), "yaw": 0})
    if order["key"]:
        put("key", "", "Ключ на подставке", [0.5, 1.0, 0.5], *middle(order["key"]))
    for k, kind in role.items():
        if kind == "treasury" or kind == "secret":
            put(f"chest-{k}", "chest", "Сундук", [1.0, 0.7, 0.6], *middle(k))
        elif "columns" in needs and by[k].get("great"):
            x0, z0, x1, z1 = by[k]["box"]
            n, m = max(2, round((x1 - x0) / 4.5)), max(2, round((z1 - z0) / 4.5))
            for i in range(n):
                for j in range(m):
                    if i in (0, n - 1) or j in (0, m - 1):
                        put(f"column-{k}-{i}-{j}", "", "Колонна", [0.8, HIGH["great"], 0.8], x0 + (x1 - x0) * (i + 1) / (n + 1), z0 + (z1 - z0) * (j + 1) / (m + 1))
    begin = [mouth.at, mouth.along] if mouth.axis == "x" else [mouth.along, mouth.at]
    (x0, z0, x1, z1) = by[order["start"]]["box"]
    begin = [min(x1 - 0.5, max(x0 + 0.5, begin[0])), min(z1 - 0.5, max(z0 + 0.5, begin[1]))]
    rows = []
    legs = [("WAY1", "Путь к ключу", begin, middle(order["key"])), ("WAY2", "Путь с ключом", middle(order["key"]), middle(order["goal"]))] if order["key"] else [("WAY1", "Путь до цели", begin, middle(order["goal"]))]
    for ident, title, a, b in legs:
        points = _way(rock, [q for q in rock.joins if ident == "WAY2" or q["id"] not in order["lock"]], a, b)
        if len(points) > 1:
            rows.append({"id": ident, "level": LEVEL, "name": title, "kind": "ordinary", "width": 0.8, "points": points})
    return {"levels": [{"id": LEVEL, "name": TITLE, "y": 0.0, "height": HIGH["room"], "walls": True}], "areas": areas, "links": links, "paths": rows, "goods": goods}


# ---- what a maker is ---------------------------------------------------------------------------------------------------------

def held(plan: Dict[str, Any], parts: Sequence[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if "rooms" in parts:
        out["rooms"] = {"rooms": plan["rooms"], "pairs": plan["pairs"]}
    if "ways" in parts:
        out["ways"] = {"ways": plan["ways"], "joins": plan["joins"]}
    if "doors" in parts:
        out["doors"] = plan["order"]
    return out


def frame(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {"size": plan["size"]}


def lost(plan: Dict[str, Any]) -> List[str]:
    """Where one does not get: past the walls, or for want of a key that lies behind its own door."""
    ids, order = [a["id"] for a in plan["areas"]], plan["order"]
    joins = [q for q in plan["links"] if STREET not in q["between"]]
    seen, first = _hang(ids, joins, order["start"]), _hang(ids, joins, order["start"], order["lock"])
    name = {a["id"]: a["name"] for a in plan["areas"]}
    return [f"Не дойти: {name[k]}" for k in ids if k not in seen] + ([f"Ключ за своей дверью: {name[order['key']]}"] if order["key"] and order["key"] not in first else [])


def _long(points: Sequence[Sequence[float]]) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def facts(plan: Dict[str, Any]) -> List[List[str]]:
    order, halls = plan["order"], [r for r in plan["rooms"] if not r.get("maze") and not r.get("spine")]
    doors = {r["id"]: sum(r["id"] in q["between"] for q in plan["joins"]) for r in halls}
    way = sum(_long(p["points"]) for p in plan["paths"])
    return [["Залы", str(len(halls))], ["Ходы", str(len(plan["ways"]))], ["Размер", size(plan)], ["Путь до цели", f"{way:.0f} м"], ["Тупики", str(sum(n == 1 for k, n in doors.items() if k != order["start"]))], ["Под ключом", str(len(order["lock"]))]]


def size(plan: Dict[str, Any]) -> str:
    return f"{plan['size']} × {plan['size']} м"


def build(plan: Dict[str, Any], setting: Dict[str, Any], scene: Scene, inside: bool = True) -> Dict[str, Any]:
    """The place with its middle at the zero of the map. It has no outside: the map shows its floors in the rock."""
    half = plan["size"] / 2
    at = lambda p: [r2(p[0] - half), r2(p[1] - half)]
    changes: Dict[str, Dict[str, Any]] = {}
    for name in OWN:
        for r in plan[name]:
            r = dict(r)
            for key in ("polygon", "points"):
                if key in r:
                    r[key] = [at(p) for p in r[key]]
            if "axis" in r:
                r.update(at=r2(r["at"] - half), along=r2(r["along"] - half))
            changes.setdefault(name, {})[r.pop("id")] = r
    for k, a in changes["areas"].items():
        way = a["role"] in ("way", "maze")
        scene.polygon(f"floor-{k}", HOUSE, f"{'Path' if way else 'Paving'}_{k}", a["polygon"], 0.01, "earth" if way else "stone")
    for g in plan["goods"]:
        scene.put(f"made-{g['id']}", g["name"], g["what"], *at((g["x"], g["z"])), g["yaw"], g["size"])
    return {HOUSE: {"title": TITLE, "changes": changes}}


__all__ = ["LAYOUTS", "NEEDS", "PARTS", "build", "facts", "frame", "held", "lost", "make", "size"]
