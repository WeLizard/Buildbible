"""«Наполнить комнату»: what a room of its kind should have is put where it belongs, and nobody loses their way because of it.

What belongs in a room and where each thing likes to stand is told by the rules (``things.py``). A place is taken only when the
thing is inside the walls, clear of what stands there, of the swing of the doors, of the ends of the stairs and of the ground the
plan keeps free, and when everyone who walked the room before still walks all of it. At the end the whole house is checked anew
(``check.py``): what has made a fault is taken away. What is not in the warehouse stands as a plain box of the usual size, and the
answer says which models are missing. The same seed gives the same room.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from typing import Any, Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Tuple

from . import check, things as kinds
from .passage import CELL, Sheet, bits
from .plan import box_of, contains, turned

OFF = 0.02           # a thing by the wall does not touch it
TRIES = 24           # places of one thing that are walked through before it is given up
SAME = (0.5, 1.9)    # how far from the usual size a model may be: a doll's wardrobe is no wardrobe
NEAR = (0.7, 1.45)
WIDE_ROOM = 160      # m²: a yard; things there stand so far apart that everybody gets between them
AISLE = 0.9
SWING = 0.9          # before a door
Spot = Tuple[float, float, float]     # x, z and the turn
Rows = List[int]


class Thing(NamedTuple):
    """What stands in the room as the others see it."""
    kind: str
    x: float
    z: float
    yaw: float       # where its front looks
    w: float         # across the front
    d: float         # along it
    low: float
    top: float


def _way(yaw: float) -> Tuple[float, float]:
    """Where the front of a thing looks."""
    return turned(0, 1, yaw)


def _rect(x: float, z: float, yaw: float, w: float, d: float) -> List[List[float]]:
    return check.rect_of(x, z, yaw, (w, 0, d))


def _before(t: Thing, deep: float) -> List[List[float]]:
    """The ground before a thing."""
    dx, dz = _way(t.yaw)
    return _rect(t.x + dx * (t.d + deep) / 2, t.z + dz * (t.d + deep) / 2, t.yaw, t.w, deep)


def _flood(free: Rows, seeds: Rows) -> Rows:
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


class Room:
    """One room with what stands in it, as squares."""

    def __init__(self, plan: Dict[str, Any], area: Dict[str, Any], stood: List[Dict[str, Any]], rules: kinds.Rules):
        self.plan, self.area, self.rules = plan, area, rules
        self.polygon, self.level = area["polygon"], area["level"]
        self.y = check.floor_at(plan, self.level, *self._heart())
        self.walls = bool(next((v.get("walls") for v in plan["levels"] if v["id"] == self.level), False))
        doors = [o for o in plan["links"] if area["id"] in o["between"]]
        stairs = [s for s in plan["stairs"] if self.level in (s.get("levels") or [])]
        # the room alone: its doors lead outside, so whoever is in it is walked from door to door
        alone = {**plan, "levels": [v for v in plan["levels"] if v["id"] == self.level], "areas": [area], "links": [dict(o, level=self.level) for o in doors], "stairs": stairs}
        self.house = check.House(alone, stood)
        self.sheet: Sheet = self.house.sheets[self.level]
        self.floor = [f & r for f, r in zip(self.house.floor[self.level], self.house.room[area["id"]])]
        self.size = sum(bits(r) for r in self.floor) * CELL ** 2
        self.busy, self.keep, self.glass, self.trod = self.sheet.empty(), self.sheet.empty(), [], self.sheet.empty()
        self.fronts: List[Tuple[str, Rows]] = []
        self.has: List[Thing] = []
        for t in stood:
            if t.get("level") == self.level:
                self._stands(t)
        for o in doors:
            self._zone(o, o["width"] / 2 + 0.05, SWING if o.get("kind") in ("door", "double", "gate", "roller") else 0.7)
        for s in stairs:
            for p in (s["path"][0], s["path"][-1]) if s.get("path") else ():
                self.sheet.polygon(_rect(p[0], p[2], 0, 1.4, 1.4), self.keep)
        for z in plan["zones"]:
            if z.get("level") == self.level and z.get("kind") in ("keepclear", "path", "landing", "steps", "ramp", "home"):
                self.sheet.polygon(z["polygon"], self.keep)
        for w in plan["windows"]:
            if w.get("level") == self.level:
                rows = self.sheet.empty()
                x, z = (w["at"], w["along"]) if w["axis"] == "x" else (w["along"], w["at"])
                self.sheet.polygon(_rect(x, z, 90 if w["axis"] == "x" else 0, w["width"], 1.0), rows)
                self.glass.append((self.y + (w.get("sill") or 0), rows))
        for p in plan["paths"]:
            if p.get("level") == self.level:
                self.sheet.line(p["points"], self.trod)
        self.trod = self.sheet.grown(self.trod, 0.3)
        self.walkers = []
        for body in plan["bodies"]:
            if body.get("height") and body.get("width"):
                walk = check.Walk(self.house, body)
                free, seeds = walk.free[self.level], self._seeds(walk)
                seen = _flood(free, seeds)
                if any(seen):
                    self.walkers.append({"r": walk.r, "tall": walk.tall, "free": free, "seeds": seeds, "seen": seen})

    def _heart(self) -> Tuple[float, float]:
        x0, z0, x1, z1 = box_of(self.polygon)
        x, z = (x0 + x1) / 2, (z0 + z1) / 2
        if contains(self.polygon, x, z):
            return x, z
        return max(((x0 + (x1 - x0) * i / 16, z0 + (z1 - z0) * j / 16) for i in range(1, 16) for j in range(1, 16)), key=lambda p: self._edge(*p) if contains(self.polygon, *p) else -1)

    def _edge(self, x: float, z: float) -> float:
        """How far the nearest wall is."""
        best = 1e9
        for (ax, az), (bx, bz) in zip(self.polygon[-1:] + self.polygon, self.polygon):
            t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / ((bx - ax) ** 2 + (bz - az) ** 2 or 1)))
            best = min(best, math.hypot(x - ax - (bx - ax) * t, z - az - (bz - az) * t))
        return best

    def _zone(self, o: Dict[str, Any], half: float, deep: float) -> None:
        x, z = (o["at"], o["along"]) if o["axis"] == "x" else (o["along"], o["at"])
        self.sheet.polygon(_rect(x, z, 90 if o["axis"] == "x" else 0, half * 2, (deep + self.house.wall / 2) * 2), self.keep)

    def _seeds(self, walk: check.Walk) -> Rows:
        """Where one comes into the room: a door, a stair, else the middle of it."""
        rows = self.sheet.empty()
        for slot in walk.slots.values():
            for i, j in slot["line"].get(self.level, []):
                if self.sheet.has(walk.free[self.level], i, j):
                    rows[j] |= 1 << i
                    return rows
        at = walk.middle(self.area)
        if at:
            rows[at[1]] |= 1 << at[0]
        return rows

    def _stands(self, t: Dict[str, Any]) -> None:
        low, top = check.solid_from(t)
        kind = kinds.kind_of(f"{t.get('name') or ''}", self.rules) or kinds.kind_of(str(t.get("scene_name") or ""), self.rules)
        middle = turned(*(lambda m: (m[0], m[2]))(t.get("middle") or (0, 0, 0)), t["yaw"])
        x, z = t["x"] + middle[0], t["z"] + middle[1]
        if contains(self.polygon, x, z):
            self.has.append(Thing(kind, x, z, t["yaw"], t["size"][0], t["size"][2], t["y"], top))
        if t.get("item") or t.get("on") or t["size"][1] <= check.FLAT:
            return
        self.sheet.polygon(_rect(x, z, t["yaw"], t["size"][0], t["size"][2]), self.busy)
        front = (self.rules["things"].get(kind) or {}).get("front")
        if front and contains(self.polygon, x, z):
            rows = self.sheet.polygon(_before(self.has[-1], front))
            self.fronts.append((kind, rows))

    # ---- may a thing stand here ----
    def stands(self, t: Thing, rule: Dict[str, Any], gap: float) -> bool:
        """Whether the place is free; ``walked`` asks then whether everyone still gets about."""
        own = self.sheet.polygon(_rect(t.x, t.z, t.yaw, t.w, t.d))
        if not any(own) or any(r & ~f for r, f in zip(own, self.floor)):
            return False
        if t.low - self.y > 0.3:    # on something: only its own kind is asked for room
            return not any(o.low >= t.low - 0.02 and abs(o.x - t.x) < (o.w + t.w) / 2 and abs(o.z - t.z) < (o.d + t.d) / 2 for o in self.has if o.low - self.y > 0.3)
        wide = own if gap <= 0 else self.sheet.polygon(_rect(t.x, t.z, t.yaw, t.w + 2 * gap, t.d + 2 * gap))
        if any(r & b for r, b in zip(wide, self.busy)) or any(r & k for r, k in zip(own, self.keep)):
            return False
        near = rule.get("near") or () if rule.get("at") in ("around", "before") else ()
        if any(kind not in near and any(r & f for r, f in zip(own, rows)) for kind, rows in self.fronts):
            return False
        if any(t.top > sill + 0.15 and any(r & g for r, g in zip(own, rows)) for sill, rows in self.glass):
            return False
        if rule.get("front"):
            free = self.sheet.polygon(_before(t, rule["front"]))
            if sum(bits(f & ~(g & ~b)) for f, g, b in zip(free, self.floor, self.busy)) > 0.06 * sum(bits(f) for f in free):
                return False
        return True

    def walked(self, t: Thing, rule: Dict[str, Any]) -> bool:
        """Nobody who walked the room loses a part of it, and somebody comes up to the thing."""
        if self.size > WIDE_ROOM or t.low - self.y > 0.3:
            return True
        own, front = self.sheet.polygon(_rect(t.x, t.z, t.yaw, t.w, t.d)), self.sheet.polygon(_before(t, rule["front"])) if rule.get("front") else None
        fronts = [rows for _kind, rows in self.fronts] + ([front] if front else [])
        for who in self.walkers:
            off = self.sheet.grown(own, who["r"])
            free = [f & ~o for f, o in zip(who["free"], off)]
            seen = _flood(free, who["seeds"])
            if any(a and not b for a, b in zip((any(s & ~o for s, o in zip(who["seen"], off)),), (any(seen),))):
                return False
            if sum(bits(s & ~o & ~n) for s, o, n in zip(who["seen"], off, seen)) * CELL ** 2 > check.POCKET / 2:
                return False
            if who["tall"] >= 1.2 and any(any(r & s for r, s in zip(rows, who["seen"])) and not any(r & s for r, s in zip(rows, seen)) for rows in fronts):
                return False
        return True

    def put(self, t: Thing, rule: Dict[str, Any]) -> None:
        self.has.append(t)
        if t.low - self.y > 0.3:
            return
        own = self.sheet.polygon(_rect(t.x, t.z, t.yaw, t.w, t.d))
        self.busy = [b | r for b, r in zip(self.busy, own)]
        if rule.get("front"):
            self.fronts.append((t.kind, self.sheet.polygon(_before(t, rule["front"]))))
        for who in self.walkers:
            off = self.sheet.grown(own, who["r"])
            who["free"] = [f & ~o for f, o in zip(who["free"], off)]
            who["seen"] = _flood(who["free"], who["seeds"])

    # ---- where a thing likes to stand ----
    def edges(self) -> Iterator[Tuple[Tuple[float, float], Tuple[float, float], float, Tuple[float, float]]]:
        """The walls: the beginning, the way along, the length and the way into the room."""
        p = self.polygon
        around = sum(p[k - 1][0] * p[k][1] - p[k][0] * p[k - 1][1] for k in range(len(p)))
        for (ax, az), (bx, bz) in zip(p[-1:] + p, p):
            run = math.hypot(bx - ax, bz - az)
            if run > 0.1:
                ex, ez = (bx - ax) / run, (bz - az) / run
                yield (ax, az), (ex, ez), run, (-ez, ex) if around > 0 else (ez, -ex)

    def spots(self, rule: Dict[str, Any], w: float, d: float, dice: random.Random) -> List[Tuple[float, Spot, float]]:
        """(how good, where, on what height) - the best first."""
        at, near = rule.get("at"), set(rule.get("near") or ())
        anchors = [t for t in self.has if t.kind in near]
        out: List[Tuple[float, Spot, float]] = []
        gap = rule.get("gap", 0)
        if at in ("wall", "corner", "border"):
            for (ax, az), (ex, ez), run, (nx, nz) in self.edges():
                if run < w + 2 * OFF:
                    continue
                yaw = math.degrees(math.atan2(nx, nz)) % 360
                n = max(1, int((run - w - 2 * OFF) / 0.1))
                for k in range(n + 1):
                    t = OFF + w / 2 + (run - w - 2 * OFF) * k / n
                    off = d / 2 + OFF + gap + (dice.uniform(0, 0.8) if at == "border" else 0)
                    side = min(t, run - t) - w / 2    # how far the corner is
                    good = -max(0.0, rule["side"] - side) * 3 if rule.get("side") else -side * (2 if at == "corner" else 0.12)
                    out.append((good, (ax + ex * t + nx * off, az + ez * t + nz * off, yaw), self.y))
        elif at == "middle":
            x0, z0, x1, z1 = box_of(self.polygon)
            heart, long = self._heart(), 0 if x1 - x0 >= z1 - z0 else 90
            for i in range(1, int((x1 - x0) / 0.2)):
                for j in range(1, int((z1 - z0) / 0.2)):
                    x, z = x0 + i * 0.2, z0 + j * 0.2
                    for yaw in (long, 90 - long):
                        out.append((-math.hypot(x - heart[0], z - heart[1]) - (0 if yaw == long else 0.3), (x, z, yaw), self.y))
        elif at == "free":
            x0, z0, x1, z1 = box_of(self.polygon)
            out = [(dice.random(), (dice.uniform(x0, x1), dice.uniform(z0, z1), dice.randrange(24) * 15.0), self.y) for _ in range(500)]
        for a in anchors if at in ("around", "beside", "before", "on") else ():
            fx, fz = _way(a.yaw)
            sx, sz = fz, -fx         # to the right hand of the one who looks from it
            if at == "around":
                only = (self.rules["things"].get(a.kind) or {}).get("front")    # one sits at a desk only from its front
                for ox, oz, wide, deep in ((fx, fz, a.w, a.d), (-fx, -fz, a.w, a.d), (sx, sz, a.d, a.w), (-sx, -sz, a.d, a.w)):
                    n = max(1, int(wide / (w + 0.12)))
                    for k in range(n):
                        t = (k + 0.5) / n * wide - wide / 2
                        x, z = a.x + ox * ((deep + d) / 2 + 0.04) + oz * t, a.z + oz * ((deep + d) / 2 + 0.04) - ox * t
                        out.append((-abs(t) * 0.1 - (0 if wide == max(a.w, a.d) else 0.5), (x, z, math.degrees(math.atan2(-ox, -oz)) % 360), self.y))
                    if only:
                        break
            elif at == "beside":
                for hand in (1, -1):
                    far, back = (a.w + w) / 2 + 0.04, (d - a.d) / 2
                    out.append((0.1 * hand, (a.x + sx * far * hand + fx * back, a.z + sz * far * hand + fz * back, a.yaw), self.y))
            elif at == "before":
                far = (a.d + d) / 2 + max(gap, 0.3)
                out += [(-abs(s) - by, (a.x + fx * (far + by) + sx * s, a.z + fz * (far + by) + sz * s, a.yaw), self.y) for s in (0, 0.2, -0.2, 0.4, -0.4) for by in (0, 0.2, 0.4)]
            elif at == "on" and a.top - self.y < 1.3 and w <= a.w + 0.05 and d <= a.d + 0.05:
                for s in (0, (a.w - w) / 2 - 0.03, (w - a.w) / 2 + 0.03):
                    back = max(0.0, (a.d - d) / 2 - 0.04)
                    out.append((-abs(s) * 0.1, (a.x + sx * s - fx * back, a.z + sz * s - fz * back, a.yaw), a.top))
        if at in ("around", "beside", "before", "on"):
            gap = 0
        looks = [t for t in self.has if t.kind in (rule.get("face") or ())]
        good = []
        for value, (x, z, yaw), y in out:
            if at in ("wall", "corner") and anchors:
                value -= 0.8 * min(max(0.0, math.hypot(a.x - x, a.z - z) - (a.w + w) / 2) for a in anchors)
            if looks:
                dx, dz = _way(yaw)
                value += 2 * max((((dx - _way(t.yaw)[0]) * (t.x - x) + (dz - _way(t.yaw)[1]) * (t.z - z)) / (math.hypot(t.x - x, t.z - z) or 1)) for t in looks)   # each looks at the other
            i, j = self.sheet.cell_of(x, z)
            if self.sheet.has(self.trod, i, j):
                value -= 1.5
            good.append((value + dice.random() * 0.25, (x, z, yaw), y))
        return sorted(good, key=lambda s: -s[0])


def _pick(kind: str, rule: Dict[str, Any], stock: Iterable[Dict[str, Any]], like: Sequence[str], dice: random.Random) -> Optional[Dict[str, Any]]:
    """A model of the kind and of a sensible size; what fits this room, is near to the usual size and is in the scene already goes first."""
    usual = rule["size"]
    fits = lambda s, low, high: all(low <= a / b <= high for a, b in ((s[1], usual[1]), (max(s[0], s[2]), max(usual[0], usual[2])), (min(s[0], s[2]), min(usual[0], usual[2]))))
    rows = [s for s in stock if s["kind"] == kind and fits(s["size"], *SAME)]
    if not rows:
        return None
    worth = lambda s: (kinds.matches(s["name"], like), fits(s["size"], *NEAR), s["in_scene"] > 0)
    best = max(map(worth, rows))
    return dice.choice([s for s in rows if worth(s) == best])


def furnish(plan: Dict[str, Any], edits: List[Dict[str, Any]], samples: Dict[str, Dict[str, Any]], stock: List[Dict[str, Any]], rules: kinds.Rules, room: str, seed: int = 1) -> Dict[str, Any]:
    """The things a room lacks, as edits. Nothing is saved: ``edits`` of the answer are to be added to those of the map."""
    area = next((a for a in plan["areas"] if a["id"] == room), None)
    if not area:
        raise ValueError(f"Комнаты «{room}» в плане нет")
    role = kinds.role_of(area, rules)
    if not role:
        raise ValueError(f"Непонятно, что за комната «{area['name']}»: по названию её вид не узнать. Есть: {', '.join(r['title'].lower() for r in rules['rooms'].values())}")
    stood = check.standing(plan, edits, samples)
    here, dice, rule_of = Room(plan, area, stood, rules), random.Random(f"{seed}:{room}"), rules["things"]
    have: Counter = Counter()
    for t in here.has:
        rule = rule_of.get(t.kind) or {}
        have[rule.get("as", t.kind)] += rule.get("worth", 1)
    used = {e["id"] for e in edits}
    made: List[Dict[str, Any]] = []
    skipped: Counter = Counter()
    for kind, count, *least in rules["rooms"][role].get("needs") or []:
        if least and here.size < least[0]:
            continue
        rule = rule_of[kind]
        sample = _pick(kind, rule, stock, rules["rooms"][role].get("like") or (), dice)
        size = sample["size"] if sample else rule["size"]
        w, d, turn = kinds.stand(size, rule)
        for _ in range(count - have[rule.get("as", kind)]):
            t = _place(here, kind, rule, (w, size[1], d), dice)
            if not t:
                skipped[kind] += 1
                continue
            n = 1
            while f"place-{n}" in used:
                n += 1
            used.add(f"place-{n}")
            made.append({"id": f"place-{n}", "op": "place", "name": rule["title"], "x": round(t.x, 2), "z": round(t.z, 2), "y": round(t.low, 3), "yaw": round((t.yaw + turn) % 360, 1), "ground": False,
                         **({"prefab": sample["id"], "centre": True, "size": sample["size"]} if sample else {"stub": rule["size"]})})
    made, out = _proved(plan, edits, samples, made, room)
    for e in out:
        skipped[next(k for k, r in rule_of.items() if r["title"] == e["name"])] += 1
    missing = Counter(e["name"] for e in made if e.get("stub"))
    return {"room": room, "name": area["name"], "role": role, "role_title": rules["rooms"][role]["title"], "seed": seed, "edits": made,
            "missing": [{"name": n, "count": c, "size": next(e["stub"] for e in made if e.get("stub") and e["name"] == n)} for n, c in missing.items()],
            "skipped": [{"name": rule_of[k]["title"], "count": c} for k, c in skipped.items() if c]}


def _place(here: Room, kind: str, rule: Dict[str, Any], size: Tuple[float, float, float], dice: random.Random) -> Optional[Thing]:
    gap, tried = rule.get("gap", 0) if rule.get("at") in ("free", "wall") else 0.55 if rule.get("at") == "middle" else 0, 0
    if here.size > WIDE_ROOM and rule.get("at") in ("free", "middle", "border"):
        gap = max(gap, AISLE)
    for _value, (x, z, yaw), y in here.spots(rule, size[0], size[2], dice):
        t = Thing(kind, x, z, yaw, size[0], size[2], y, y + size[1])
        if not here.stands(t, rule, gap):
            continue
        if here.walked(t, rule):
            here.put(t, rule)
            return t
        tried += 1
        if tried >= TRIES:
            break
    return None


def _proved(plan: Dict[str, Any], edits: List[Dict[str, Any]], samples: Dict[str, Dict[str, Any]], made: List[Dict[str, Any]], room: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The floor is walked with the new things by everyone: those a new fault names are taken away again."""
    level = next(a["level"] for a in plan["areas"] if a["id"] == room)
    plan = {**plan, "levels": [v for v in plan["levels"] if v["id"] == level], "areas": [a for a in plan["areas"] if a["level"] == level]}
    told = lambda answer: {(p["kind"], str(p["ref"]), p["sign"]) for p in answer["problems"]}
    if not made:
        return made, []
    before, out = check.check_house(plan, edits, samples, masks=False), []
    for _ in range(4):
        now = check.check_house(plan, [*edits, *made], samples, masks=False)
        new = [p for p in now["problems"] if (p["kind"], str(p["ref"]), p["sign"]) not in told(before)]
        if not new and all(a["percent"] >= b["percent"] - 1 for a, b in zip(now["bodies"], before["bodies"])):
            return made, out
        guilty = {i for p in new for i in p.get("things") or []} & {e["id"] for e in made} or {made[-1]["id"]}
        out += [e for e in made if e["id"] in guilty]
        made = [e for e in made if e["id"] not in guilty]
        if not made:
            break
    return [], out + made


__all__ = ["furnish"]
