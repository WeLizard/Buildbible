"""Can everyone get everywhere: the check of a house's plan with the bodies that live in it.

A body is a circle that walks over the floors, through the doors it fits in and over the stairs; furniture, rails and fences
stop it (``passage.py`` does the walking). What stops it is told in plain words with the place and the culprit. The rule of
the check is no false alarms: a hatch for a cat is no fault of a door for a man, a roof reached only through a window is not
a lost room, and what stood where the project has put it is not blamed for standing there.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ...onboarding import world_map as wm
from .passage import CELL, REACH, Sheet, Wave, bits, length
from .plan import BODIES, box_of, contains, turned

SQUEEZE = ("crawl", "climb_window", "hatch")   # ways of those who can: too small for the others is no fault
OPEN = ("open_zone", "gate")                   # nothing above the head outdoors
CLIMBS = ("ladder", "climb")
HOLES = ("void", "shaft", "solid", "pit")
STEP = 0.3          # a sill or a kerb a body gets over
FLAT = 0.12         # a rug is walked over, a box is walked around
STEEP = 48          # degrees: a stair is not a ladder
HEAD = 2.0
POCKET = 0.35       # m² where the middle of a body could stand, shut off by things
TOUCH = 0.06
CROWN = 2.5         # a tree taller than this is walked under: its trunk is in the way, not its crown
Cell = Tuple[Any, int, int]


def _n(v: float, digits: int = 2) -> str:
    return f"{v:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")


def metres(v: float) -> str:
    return f"{_n(v)} м"


def rect_of(x: float, z: float, yaw: float, size: Sequence[float], middle: Sequence[float] = (0, 0, 0)) -> List[List[float]]:
    """The corners of a thing from above."""
    w, d = size[0] / 2, size[2] / 2
    return [[x + a, z + b] for a, b in (turned(middle[0] + sx * w, middle[2] + sz * d, yaw) for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)))]


def area_at(plan: Dict[str, Any], level: Optional[str], x: float, z: float) -> Optional[Dict[str, Any]]:
    return next((a for a in plan["areas"] if (level is None or a["level"] == level) and contains(a["polygon"], x, z)), None)


def floor_at(plan: Dict[str, Any], level: Optional[str], x: float, z: float) -> float:
    area = area_at(plan, level, x, z)
    own = next((v for v in plan["levels"] if v["id"] == level), {})
    return area["y"] if area and area.get("y") is not None else own.get("y") or 0.0


def level_at(plan: Dict[str, Any], x: float, y: float, z: float) -> Optional[str]:
    """The floor nearest below a point; in a wall it is still the floor of the rooms beside it."""
    heights = {v["id"]: v.get("y") or 0.0 for v in plan["levels"]}
    rows = [(a["y"] if a.get("y") is not None else heights.get(a["level"], 0.0), a) for a in plan["areas"]]
    for reach in (0, 0.4):
        under = [(h, -far, a["level"]) for h, a in rows if h <= y + STEP and (far := _far(a["polygon"], x, z)) <= reach]
        if under:
            return max(under)[2]
    return min(((h, a["level"]) for h, a in rows if contains(a["polygon"], x, z)), default=(0, None))[1]


def _tree() -> set:
    return {w.lower() for layer in wm.load_rules()["layers"] if layer["id"] == "tree" for w in layer["words"]}


def trunk(thing: Dict[str, Any], words: set) -> Dict[str, Any]:
    """A tall tree as what is left of it at the height of those who walk."""
    size = thing["size"]
    if size[1] < CROWN or not any(w in words or any(v.endswith("*") and w.startswith(v[:-1]) for v in words) for w in wm.words_of(f"{thing.get('name') or ''} {thing.get('scene_name') or ''}")):
        return thing
    thick = min(size[0], size[2], max(0.3, 0.1 * min(size[0], size[2])))
    return dict(thing, size=[thick, size[1], thick])


def standing(plan: Dict[str, Any], edits: Iterable[Dict[str, Any]] = (), samples: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The things of the house where they stand with the edits of the map over them."""
    edits, samples = list(edits or []), {**{c["id"]: c for c in plan.get("catalog") or []}, **(samples or {})}   # the scene itself knows best how big a thing is in it
    moves = {e["target"]: e for e in edits if e.get("op") == "move"}
    gone = {e["target"] for e in edits if e.get("op") == "remove"}
    out = []
    for o in plan["objects"]:
        if o["id"] in gone:
            continue
        row, e = dict(o, state=""), moves.get(o["id"])
        if e:
            level = level_at(plan, e["x"], e.get("y", o["y"]), e["z"]) if not e.get("ground") else o.get("level")
            row.update(x=e["x"], z=e["z"], yaw=e.get("yaw", 0), y=floor_at(plan, level, e["x"], e["z"]) if e.get("ground") else e.get("y", o["y"]), level=level, state="moved", on=None)
        elif not row.get("level"):
            row["level"] = level_at(plan, o["x"], o["y"], o["z"])
        out.append(row)
    for e in edits:
        if e.get("op") != "place":
            continue
        sample = samples.get(e.get("prefab")) or {}
        size = [v * e.get("scale", 1) for v in e.get("stub") or sample.get("size") or e.get("size") or [1, 1, 1]]
        ground = e.get("ground", True)
        level = level_at(plan, e["x"], 1e6 if ground and e.get("y") is None else e.get("y", 0), e["z"]) if not e.get("level") else e["level"]
        if level is None:
            continue
        out.append({"id": e["id"], "name": e.get("name") or sample.get("name") or "Вещь", "x": e["x"], "z": e["z"], "yaw": e.get("yaw", 0), "y": floor_at(plan, level, e["x"], e["z"]) if ground else e.get("y", 0),
                    "size": size, "middle": [0, size[1] / 2, 0], "level": level, "item": False, "state": "new", "kind": sample.get("kind")})
    words = _tree()
    return [trunk(t, words) for t in out]


def solid_from(thing: Dict[str, Any]) -> Tuple[float, float]:
    """Between which heights a thing is in the way: under a table there is air."""
    low = thing["y"] + (thing.get("middle") or [0, thing["size"][1] / 2, 0])[1] - thing["size"][1] / 2
    return low + (thing.get("under") or 0), low + thing["size"][1]


class House:
    """The floors of a plan as sheets, once for all bodies."""

    def __init__(self, plan: Dict[str, Any], things: List[Dict[str, Any]]):
        self.plan, self.things, self.wall = plan, things, plan.get("wall") or 0.2
        self.levels = {v["id"]: v for v in plan["levels"]}
        self.areas = {a["id"]: a for a in plan["areas"] if a.get("level") in self.levels and len(a.get("polygon") or []) >= 3}
        self.y = {a["id"]: a["y"] if a.get("y") is not None else self.levels[a["level"]].get("y") or 0.0 for a in self.areas.values()}
        self.sheets: Dict[str, Sheet] = {}
        self.floor: Dict[str, List[int]] = {}
        self.room: Dict[str, List[int]] = {}
        self.landing: Dict[str, List[int]] = {}  # the floor before a stair that is no room
        self.fixed: Dict[str, List[int]] = {}    # what no body goes through: rails, fences, flights of stairs, edges of drops
        for ident, level in self.levels.items():
            rooms = [a for a in self.areas.values() if a["level"] == ident]
            if not rooms:
                continue
            stairs = [s for s in plan["stairs"] if ident in (s.get("levels") or []) and len(s.get("path") or []) > 1]
            sheet = Sheet(box_of([p for a in rooms for p in a["polygon"]] + [[p[0], p[2]] for s in stairs for p in s["path"]]))
            floor, fixed = sheet.empty(), sheet.empty()
            for a in rooms:
                self.room[a["id"]] = sheet.polygon(a["polygon"])
                floor = [f | r for f, r in zip(floor, self.room[a["id"]])]
            rooms_only = list(floor)
            walls = [w & ~f for w, f in zip(sheet.grown(floor, self.wall), floor)] if level.get("walls") else sheet.empty()
            self.sheets[ident] = sheet
            for s in stairs:
                self._stair(s, ident, sheet, floor, fixed, walls)
            for zone in plan["zones"]:
                if zone.get("level") == ident and zone.get("kind") in HOLES:
                    hole = sheet.polygon(zone["polygon"])
                    floor = [f & ~h for f, h in zip(floor, hole)]
            for g in plan["guards"]:
                if g.get("level") == ident:
                    sheet.line(g["points"], fixed)
            for a in rooms:
                for b in rooms:
                    if self.y[a["id"]] - self.y[b["id"]] > STEP:   # a drop between two floors that touch
                        edge = sheet.grown(self.room[a["id"]], CELL)
                        fixed = [x | e & r for x, e, r in zip(fixed, edge, self.room[b["id"]])]
            self.floor[ident], self.fixed[ident], self.landing[ident] = floor, fixed, [f & ~r for f, r in zip(floor, rooms_only)]

    def level_y(self, ident: str) -> Optional[float]:
        return self.levels[ident].get("y")

    def side(self, link: Dict[str, Any], name: str) -> Optional[Tuple[str, List[int], float]]:
        """What is beyond a door: the sheet, the squares and the height. A cellar door that leads to the yard opens onto the landing of a stair."""
        area, level = self.areas.get(name), link.get("level")
        if not area:
            return None
        y = self.level_y(level) if level in self.sheets else None
        if y is not None and area["level"] != level and abs(self.y[name] - y) > STEP and any(self.landing[level]):
            return level, self.landing[level], y
        return area["level"], self.room[name], self.y[name]

    def _stair(self, s: Dict[str, Any], level: str, sheet: Sheet, floor: List[int], fixed: List[int], walls: List[int]) -> None:
        """A stair on one of its floors: where it begins there is a landing, where it climbs or goes down there is no floor."""
        y, half = self.level_y(level), (s.get("width") or 0.9) / 2
        if y is None:
            y = min((p[1] for p in s["path"]), key=lambda v: min(abs(v - self.y[a]) for a in self.areas if self.areas[a]["level"] == level))
        climbs, land, rise = any(w in str(s.get("kind") or "") for w in CLIMBS), sheet.empty(), []
        for a, b in zip(s["path"], s["path"][1:]):
            run = math.hypot(b[0] - a[0], b[2] - a[2])
            if run < 1e-6:
                continue
            nx, nz = -(b[2] - a[2]) / run * half, (b[0] - a[0]) / run * half
            band = lambda p, q: [[p[0] + nx, p[1] + nz], [q[0] + nx, q[1] + nz], [q[0] - nx, q[1] - nz], [p[0] - nx, p[1] - nz]]
            if abs(a[1] - y) <= 0.05 and abs(b[1] - y) <= 0.05:
                sheet.polygon(band((a[0], a[2]), (b[0], b[2])), land)
                continue
            cut = []   # the part of the flight between this floor and the height of a head, up and down
            for k in range(41):
                t = k / 40
                over = a[1] + (b[1] - a[1]) * t - y
                if 0.05 < over < HEAD or -HEAD - (self.plan.get("slab") or 0.3) < over < -0.05:   # deeper than that there is a floor over the stair again
                    cut.append((a[0] + (b[0] - a[0]) * t, a[2] + (b[2] - a[2]) * t))
            if len(cut) > 1:
                rise.append(band(cut[0], cut[-1]))
        for j, row in enumerate(land):
            floor[j] |= row & ~walls[j]
        if not climbs and rise:
            whole = sheet.empty()
            if s.get("polygon"):   # between two flights of one stair nobody walks
                x0, z0, x1, z1 = box_of([p for q in rise for p in q])
                own = sheet.polygon(s["polygon"])
                whole = [a & b for a, b in zip(sheet.polygon([[x0, z0], [x1, z0], [x1, z1], [x0, z1]]), own)]
            for q in rise:
                sheet.polygon(q, whole)
            for j, row in enumerate(whole):
                floor[j] &= ~(row & ~land[j])


def way_of(link: Dict[str, Any]) -> str:
    return {"gate": "Калитка", "double": "Двойная дверь", "arch": "Проём", "open_zone": "Проход", "roller": "Ворота", "sliding": "Раздвижная дверь"}.get(str(link.get("kind")), "Дверь")


class Walk:
    """One body in the house."""

    def __init__(self, house: House, body: Dict[str, Any]):
        self.house, self.body = house, body
        self.r, self.tall = body["width"] / 2, body.get("crawl") or body["height"]
        self.core: Dict[str, List[int]] = {}
        self.stops: Dict[str, List[int]] = {}
        self.strips: Dict[str, List[int]] = {}
        self.slots: Dict[str, Dict[str, Any]] = {}      # a passable door: its middle on every sheet, and the squares of its middle line
        self.unfit: Dict[str, Tuple[str, str]] = {}     # a door this body does not get through, and why
        self.hops: List[Dict[str, Any]] = []
        self.starts: List[Cell] = []
        self.stairs: List[Tuple[str, str, str]] = []
        for ident, sheet in house.sheets.items():
            self.core[ident] = sheet.inner(house.floor[ident], self.r)
            solid = list(house.fixed[ident])
            for t in house.things:
                if t.get("level") == ident and self.stopped_by(t):
                    sheet.polygon(rect_of(t["x"], t["z"], t["yaw"], t["size"], t.get("middle") or (0, 0, 0)), solid)
            self.stops[ident], self.strips[ident] = sheet.grown(solid, self.r), sheet.empty()
        for link in house.plan["links"]:
            self._link(link)
        self.free = {k: [(c | s) & ~b for c, s, b in zip(self.core[k], self.strips[k], self.stops[k])] for k in house.sheets}
        for s in house.plan["stairs"]:
            self._stair(s)
        self.wave: Optional[Wave] = None

    def stopped_by(self, thing: Dict[str, Any]) -> bool:
        if thing.get("item") or thing.get("on") or thing["size"][0] * thing["size"][2] < 0.01:
            return False
        level = self.house.levels.get(thing.get("level") or "") or {}
        floor = floor_at(self.house.plan, level.get("id"), thing["x"], thing["z"])
        low, high = solid_from(thing)
        return high - floor > min(FLAT, self.body["height"]) and low - floor < self.tall

    # ---- doors ----
    def fits(self, link: Dict[str, Any]) -> Optional[Tuple[str, str]]:
        """Why the body does not get through an opening, or None."""
        sides = [self.house.areas.get(b) for b in link["between"]]
        roofed = any(a and a.get("height") for a in sides) or link.get("kind") not in OPEN
        if link["width"] < self.body["width"] - 1e-6:
            return "narrow", f"ширина {metres(link['width'])}, а нужно {metres(self.body['width'])}"
        if roofed and link.get("height") and link["height"] < self.tall - 1e-6:
            return "low", f"высота {metres(link['height'])}, а рост {metres(self.tall)}"
        ys = [side[2] for b in link["between"] if (side := self.house.side(link, b))]
        step = max(link.get("sill") or 0, abs(ys[0] - ys[1]) if len(ys) == 2 else 0)
        if step > STEP and link.get("kind") not in SQUEEZE:
            return "step", f"порог {metres(step)} без ступеней"
        return None

    def _link(self, link: Dict[str, Any]) -> None:
        why = self.fits(link)
        if why:
            self.unfit[link["id"]] = why
            return
        house, half = self.house, max(CELL, link["width"] / 2 - self.r)
        dx, dz = (1, 0) if link["axis"] == "x" else (0, 1)
        x, z = (link["at"], link["along"]) if link["axis"] == "x" else (link["along"], link["at"])
        ends: Dict[str, Cell] = {}
        n = max(0, int(half / CELL) - 1)
        for name in link["between"]:
            side = house.side(link, name)
            if not side:
                continue
            key, rows, _y = side
            sheet, core, best = house.sheets[key], self.core[key], None
            for sign in (-1, 1):
                for k in range(int((REACH + self.r) / CELL)):
                    i, j = sheet.cell_of(x + sign * dx * k * CELL, z + sign * dz * k * CELL)
                    if any(sheet.has(core, i + m * dz, j + m * dx) and sheet.has(rows, i + m * dz, j + m * dx) for m in range(-n, n + 1)):
                        if best is None or k < best[1]:
                            best = (sign, k)
                        break
            if best is None:
                continue
            a, b = (0, best[0] * (best[1] + 2) * CELL)
            lo, hi = min(a, b) - CELL, max(a, b) + CELL
            sheet.polygon([[x + dx * lo - dz * half, z + dz * lo - dx * half], [x + dx * hi - dz * half, z + dz * hi - dx * half],
                           [x + dx * hi + dz * half, z + dz * hi + dx * half], [x + dx * lo + dz * half, z + dz * lo + dx * half]], self.strips[key])
            ends[name] = (key, *sheet.cell_of(x, z))
        self.slots[link["id"]] = {"link": link, "ends": ends, "line": {key: [(i + k * dz, j + k * dx) for k in range(-n, n + 1)] for key, i, j in ends.values()}}

    def _stair(self, s: Dict[str, Any]) -> None:
        if len(s.get("path") or []) < 2 or any(v not in self.house.sheets for v in s.get("levels") or [None]):
            return
        levels = list(s["levels"])
        near = lambda v, p: abs((self.house.level_y(v) if self.house.level_y(v) is not None else 1e3) - p[1])
        if near(levels[0], s["path"][0]) > near(levels[0], s["path"][-1]):
            levels.reverse()
        climbs = any(w in str(s.get("kind") or "") for w in CLIMBS)
        if not climbs and s.get("width") and s["width"] < self.body["width"] - 1e-6:
            self.stairs.append((s["id"], "narrow", f"ширина {metres(s['width'])}, а нужно {metres(self.body['width'])}"))
            return
        ends = []
        for level, p in zip(levels, (s["path"][0], s["path"][-1])):
            at = self.house.sheets[level].near(self.free[level], p[0], p[2], REACH)
            if at is None:
                self.stairs.append((s["id"], "blocked", f"на этаже «{self.house.levels[level].get('name') or level}» к ней не подойти"))
                return
            ends.append((level, *at))
        flat = sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(s["path"], s["path"][1:]) if abs(b[1] - a[1]) > 0.05)
        rise = sum(abs(b[1] - a[1]) for a, b in zip(s["path"], s["path"][1:]))
        if not climbs and rise > 0.5 and flat and math.degrees(math.atan2(rise, flat)) > STEEP and self.body["height"] > 1:
            self.stairs.append((s["id"], "steep", f"наклон {round(math.degrees(math.atan2(rise, flat)))}°: по такой только лезть"))
        self.hops.append({"a": ends[0], "b": ends[1], "steps": int(length(s["path"]) / CELL), "id": s["id"]})

    # ---- the walk ----
    def go(self, start: Optional[str] = None) -> Wave:
        """From the entry of the house, or from a room."""
        house = self.house
        hops = list(self.hops)
        for ident, slot in self.slots.items():   # a door between two sheets: from the house to the yard
            ends = list(slot["ends"].values())
            if len(ends) == 2 and ends[0][0] != ends[1][0]:
                lines = [slot["line"][e[0]] for e in ends]
                for (i, j), (p, q) in zip(*lines):
                    hops.append({"a": (ends[0][0], i, j), "b": (ends[1][0], p, q), "steps": 1, "id": ident})
        starts = []
        if start is None:
            for slot in self.slots.values():
                if any(name not in house.areas for name in slot["link"]["between"]):   # the street, a neighbour, simply outside
                    starts += [(key, i, j) for key, line in slot["line"].items() for i, j in line]
            starts = [s for s in starts if self.free[s[0]][s[2]] >> s[1] & 1]
        if not starts:
            starts = self._inside(start or entry_room(house.plan))
        wave = Wave({k: (house.sheets[k], self.free[k]) for k in house.sheets})
        wave.run(starts, hops)
        return wave

    def _inside(self, room: Optional[str]) -> List[Cell]:
        area = self.house.areas.get(room or "")
        at = self.middle(area) if area else None
        return [(area["level"], *at)] if at else []

    def middle(self, area: Dict[str, Any], seen: Optional[List[int]] = None) -> Optional[Tuple[int, int]]:
        """The square of a room nearest to its middle where the body can be."""
        sheet, rows = self.house.sheets[area["level"]], self.house.room[area["id"]]
        have = [a & b for a, b in zip(seen if seen is not None else self.free[area["level"]], rows)]
        x0, z0, x1, z1 = box_of(area["polygon"])
        return sheet.near(have, (x0 + x1) / 2, (z0 + z1) / 2, max(x1 - x0, z1 - z0))


def entry_room(plan: Dict[str, Any]) -> Optional[str]:
    """Where a walk begins when nobody has drawn a door to the outside: the yard, else the room with the most doors."""
    open_ = {v["id"] for v in plan["levels"] if not v.get("walls")}
    size = lambda a: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(box_of(a["polygon"]))
    yards = [a for a in plan["areas"] if a.get("level") in open_ and a.get("y") is not None]
    if yards:
        return max(yards, key=size)["id"]
    doors = Counter(name for link in plan["links"] for name in link["between"])
    return max(plan["areas"], key=lambda a: (doors[a["id"]], size(a)))["id"] if plan["areas"] else None


def front_door(plan: Dict[str, Any]) -> Optional[List[float]]:
    """Where one enters the house: a door from the outside, best into the entry and straight from the street."""
    rooms, open_ = {a["id"]: a for a in plan["areas"]}, {v["id"] for v in plan["levels"] if not v.get("walls")}
    outside = lambda name: name not in rooms or rooms[name].get("level") in open_
    rows = []
    for link in plan["links"]:
        inner = [n for n in link["between"] if not outside(n)]
        if len(inner) == 1 and "axis" in link and link.get("kind") != "roller":
            rows.append((rooms[inner[0]].get("role") != "entry", all(n in rooms for n in link["between"]), -link.get("width", 0), link["id"], link))
    if not rows:
        return None
    link = min(rows, key=lambda r: r[:4])[4]
    return [link["at"], link["along"]] if link["axis"] == "x" else [link["along"], link["at"]]


# ---- what is wrong --------------------------------------------------------------------------------------------

def _names(rows: Sequence[str], most: int = 3) -> str:
    rows = [f"«{r}»" for r in dict.fromkeys(rows)]
    return ", ".join(rows[:most]) + (f" и ещё {len(rows) - most}" if len(rows) > most else "")


def _culprits(walk: Walk, level: str, points: Sequence[Tuple[float, float]], reach: float) -> List[Dict[str, Any]]:
    """The things in a body's way about these points, the nearest first."""
    out = []
    for t in walk.house.things:
        if t.get("level") == level and walk.stopped_by(t):
            outline = rect_of(t["x"], t["z"], t["yaw"], t["size"], t.get("middle") or (0, 0, 0))
            far = min(_far(outline, x, z) for x, z in points)
            if far <= reach:
                out.append((far, t))
    return [t for _far_, t in sorted(out, key=lambda v: v[0])]


def _far(polygon: List[List[float]], x: float, z: float) -> float:
    if contains(polygon, x, z):
        return 0.0
    best = 1e9
    for k in range(len(polygon)):
        (ax, az), (bx, bz) = polygon[k - 1], polygon[k]
        t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / ((bx - ax) ** 2 + (bz - az) ** 2 or 1)))
        best = min(best, math.hypot(x - ax - (bx - ax) * t, z - az - (bz - az) * t))
    return best


def _pieces(rows: List[int], least: int) -> List[Dict[int, int]]:
    """Parts of the squares that hang together, the small ones left out."""
    rest, out = list(rows), []
    for j in range(len(rest)):
        while rest[j]:
            piece = {j: rest[j] & -rest[j]}
            edge = dict(piece)
            while edge:
                grown: Dict[int, int] = {}
                for k, row in edge.items():
                    grown[k] = grown.get(k, 0) | row | row << 1 | row >> 1
                    for t in (k - 1, k + 1):
                        grown[t] = grown.get(t, 0) | row
                edge = {}
                for k, row in grown.items():
                    new = row & rest[k] & ~piece.get(k, 0) if 0 <= k < len(rest) else 0
                    if new:
                        edge[k] = new
                        piece[k] = piece.get(k, 0) | new
            for k, row in piece.items():
                rest[k] &= ~row
            if sum(bits(row) for row in piece.values()) >= least:
                out.append(piece)
    return out


def _look(walk: Walk, wave: Wave) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """What stops this body, and how much of the house it gets to."""
    house, plan, body = walk.house, walk.house.plan, walk.body
    found: List[Dict[str, Any]] = []
    reached = {i for i, a in house.areas.items() if any(s & r for s, r in zip(wave.seen[a["level"]], house.room[i]))}
    ordinary = {l["id"]: l for l in plan["links"] if l.get("kind") not in SQUEEZE}
    ways: Dict[str, List[str]] = {i: [] for i in house.areas}      # rooms by what leads to them; a stair and a door are both ways
    for link in ordinary.values():
        for name in link["between"]:
            if name in ways:
                ways[name].append(link["id"])
    by_stair: Dict[str, List[str]] = {}
    for s in plan["stairs"]:
        for p in (s.get("path") or [None])[:1] + (s.get("path") or [None])[-1:]:
            for a in house.areas.values():
                if p and a["level"] in (s.get("levels") or []) and (abs(house.y[a["id"]] - p[1]) < 0.6 or a.get("y") is None and house.level_y(a["level"]) is None) and _far(a["polygon"], p[0], p[2]) < REACH:
                    by_stair.setdefault(a["id"], []).append(s["id"])
    squeezed = {name for l in plan["links"] if l["id"] not in ordinary for name in l["between"]}
    low = {i for i, a in house.areas.items() if a.get("height") and a["height"] < walk.tall}
    meant = {i for i in house.areas if i not in low and (ways[i] or by_stair.get(i) or i not in squeezed)}   # a place entered only by a hole is for those who can
    explained, shut_stairs = set(), {ident for ident, kind, _why in walk.stairs if kind != "steep"}

    def spread_from(room: str) -> List[str]:
        """The rooms lost together with this one."""
        lost, queue = [room], [room]
        while queue:
            at, beside = queue.pop(), []
            for link in ordinary.values():
                if at in link["between"] and link["id"] in walk.slots:
                    beside += link["between"]
            for s in by_stair.get(at, []):
                if s not in shut_stairs:
                    beside += [i for i, own in by_stair.items() if s in own]
            for other in beside:
                if other in house.areas and other not in reached and other not in lost:
                    lost.append(other)
                    queue.append(other)
        return lost

    for ident, link in ordinary.items():
        inside = [b for b in link["between"] if b in house.areas]
        if not inside or any(b in low for b in inside):
            continue
        x, z = (link["at"], link["along"]) if link["axis"] == "x" else (link["along"], link["at"])
        lost = [b for b in inside if b not in reached]
        names = " и ".join(f"«{house.areas[b]['name']}»" for b in inside)
        record = {"level": link["level"], "at": [round(x, 2), round(z, 2)], "ref": {"list": "links", "id": ident}}
        why = walk.unfit.get(ident)
        shut = why is None and ident in walk.slots and len(lost) < len(inside) and (bool(lost) or link.get("kind") != "open_zone" and not any(wave.seen[key][j] >> i & 1 for key, line in walk.slots[ident]["line"].items() for i, j in line if j < len(wave.seen[key])))
        if not why and not shut:
            continue
        gone = [r for b in lost for r in spread_from(b)] if len(lost) < len(inside) else []
        explained.update(gone)
        cut = f" Другого пути нет: {_names([house.areas[r]['name'] for r in gone])}." if gone else ""
        if why:
            said = {"narrow": "узкая", "low": "низкая", "step": "с высоким порогом"}[why[0]]
            word = way_of(link)
            if word in ("Проём", "Проход"):
                said = {"узкая": "узкий", "низкая": "низкий"}.get(said, said)
            elif word == "Ворота":
                said = {"узкая": "узкие", "низкая": "низкие"}.get(said, said)
            found.append({**record, "kind": why[0], "sign": "bad" if gone else "warn", "title": f"{word} {said}: {metres(link['width'] if why[0] == 'narrow' else link['height'] if why[0] == 'low' else 0) if why[0] != 'step' else why[1].split(' без')[0]}",
                          "text": f"Между {names}: {why[1]}.{cut}"})
        else:
            reach = house.wall / 2 + walk.r + 0.35
            way = [(x + t * reach / 6, z) if link["axis"] == "x" else (x, z + t * reach / 6) for t in range(-6, 7)]
            guilty = _culprits(walk, link["level"], way, walk.r + CELL) or _culprits(walk, link["level"], [(x, z)], body["width"] + 0.9)[:1]
            found.append({**record, "kind": "blocked", "sign": "bad" if gone else "warn", "title": f"{way_of(link)} заставлена" if way_of(link) not in ("Проём", "Проход", "Ворота") else f"{way_of(link)} заставлен" + ("ы" if way_of(link) == "Ворота" else ""),
                          "text": f"Между {names}: мешает {_names([t['name'] for t in guilty])}.{cut}" if guilty else f"Между {names}: пройти негде.{cut}", "things": [t["id"] for t in guilty[:3]]})

    for ident, kind, why in walk.stairs:
        s = next(v for v in plan["stairs"] if v["id"] == ident)
        lost = [i for i in meant - reached if ident in by_stair.get(i, [])]
        gone = [r for i in lost for r in spread_from(i)]
        explained.update(gone)
        found.append({"kind": f"stair-{kind}", "sign": "bad" if gone else "warn", "level": s["levels"][0], "at": [round(s["path"][0][0], 2), round(s["path"][0][2], 2)], "ref": {"list": "stairs", "id": ident},
                      "title": f"{s.get('name') or 'Лестница'}: {'узкая' if kind == 'narrow' else 'крутая' if kind == 'steep' else 'не подойти'}", "text": f"{why[0].upper()}{why[1:]}." + (f" Другого пути нет: {_names([house.areas[r]['name'] for r in gone])}." if gone else "")})

    for i in sorted(meant - reached - explained):
        a, sheet = house.areas[i], house.sheets[house.areas[i]["level"]]
        x0, z0, x1, z1 = box_of(a["polygon"])
        room = any(f & r for f, r in zip(walk.core[a["level"]], house.room[i]))
        none = not ways[i] and not by_stair.get(i)
        found.append({"kind": "noway", "sign": "bad", "level": a["level"], "at": [round((x0 + x1) / 2, 2), round((z0 + z1) / 2, 2)], "ref": {"list": "areas", "id": i}, "title": f"Не войти: {a['name']}",
                      "text": "Ни двери, ни проёма, ни лестницы сюда нет." if none else "Комната уже, чем нужно телу." if not room else "Вся комната заставлена." if not any(f & r for f, r in zip(walk.free[a["level"]], house.room[i])) else "Двери есть, но дойти до них нельзя."})
    for i in sorted(low):
        if ways[i] and house.areas[i]["height"] < body["height"]:
            x0, z0, x1, z1 = box_of(house.areas[i]["polygon"])
            found.append({"kind": "low-room", "sign": "warn", "level": house.areas[i]["level"], "at": [round((x0 + x1) / 2, 2), round((z0 + z1) / 2, 2)], "ref": {"list": "areas", "id": i},
                          "title": f"Низкий потолок: {house.areas[i]['name']}", "text": f"Высота {metres(house.areas[i]['height'])}, а рост {metres(body['height'])}."})

    shares = {i: 0.0 for i in meant}
    for level, sheet in house.sheets.items():
        seen, inside = wave.seen[level], sheet.empty()
        for i in meant & reached:
            if house.areas[i]["level"] == level:
                free = [f & r for f, r in zip(walk.free[level], house.room[i])]
                shares[i] = sum(bits(f & s) for f, s in zip(free, seen)) / max(1, sum(bits(f) for f in free))
                inside = [g | r for g, r in zip(inside, house.room[i])]
        for piece in _pieces([f & g & ~s for f, g, s in zip(walk.free[level], inside, seen)], int(POCKET / CELL ** 2)):
            j = sorted(piece)[len(piece) // 2]
            ones = [i for i in range(sheet.w) if piece[j] >> i & 1]
            x, z = sheet.point(ones[len(ones) // 2], j)
            guilty = _culprits(walk, level, [(x, z)], body["width"] + 1.2)
            area = area_at(plan, level, x, z)
            found.append({"kind": "pocket", "sign": "warn", "level": level, "at": [round(x, 2), round(z, 2)], "ref": {"list": "areas", "id": area["id"]} if area else None, "title": "Тупик за вещами" if guilty else "Отрезанный угол",
                          "text": f"{'В комнате «' + area['name'] + '» ' if area else ''}сюда не пройти" + (f": мешает {_names([t['name'] for t in guilty])}." if guilty else "."), "things": [t["id"] for t in guilty[:3]]})
    return found, {"percent": int(100 * sum(shares.values()) / len(shares) + 0.02) if shares else 0, "rooms": len(meant & reached), "of": len(meant), "lost": sorted(meant - reached), "beyond": sorted(set(house.areas) - meant - reached)}


# ---- things in each other --------------------------------------------------------------------------------------

def _apart(a: List[List[float]], b: List[List[float]]) -> float:
    """How deep two outlines are in each other; zero or less - they are apart."""
    deep = 1e9
    for one in (a, b):
        for k in range(len(one)):
            ex, ez = one[k][0] - one[k - 1][0], one[k][1] - one[k - 1][1]
            size = math.hypot(ex, ez)
            if size < 1e-9:
                continue
            nx, nz = -ez / size, ex / size
            pa, pb = [p[0] * nx + p[1] * nz for p in a], [p[0] * nx + p[1] * nz for p in b]
            deep = min(deep, min(max(pa), max(pb)) - max(min(pa), min(pb)))
    return deep


def _crowded(house: House) -> List[Dict[str, Any]]:
    """What was put here in the wrong place: into another thing, into a wall, onto a place kept free. What stands as the project has put it is not told."""
    out, plan = [], house.plan
    outline = {t["id"]: rect_of(t["x"], t["z"], t["yaw"], t["size"], t.get("middle") or (0, 0, 0)) for t in house.things}
    for t in house.things:
        if not t.get("state") or not t.get("level"):
            continue
        place = {"sign": "warn", "level": t["level"], "at": [round(t["x"], 2), round(t["z"], 2)], "ref": {"list": "things", "id": t["id"]}, "things": [t["id"]]}
        low, high = solid_from(t)
        for o in house.things:
            if o["id"] == t["id"] or o.get("level") != t["level"] or o.get("state") and o["id"] < t["id"] or o.get("on") == t["id"]:
                continue
            a, b = solid_from(o)
            if min(high, b) - max(low, a) > TOUCH and max(high, b) - floor_at(plan, t["level"], t["x"], t["z"]) > FLAT and _apart(outline[t["id"]], outline[o["id"]]) > TOUCH and min(t["size"][1], o["size"][1]) > FLAT:
                out.append({**place, "kind": "overlap", "title": f"Стоят друг в друге: {t['name']}", "text": f"«{t['name']}» и «{o['name']}» занимают одно место.", "things": [t["id"], o["id"]]})
        sheet = house.sheets.get(t["level"])
        if sheet and (house.levels[t["level"]].get("walls")):
            rows = sheet.polygon(outline[t["id"]])
            floor = sheet.empty()
            for i, a in house.areas.items():
                if a["level"] == t["level"]:
                    floor = [f | r for f, r in zip(floor, house.room[i])]
            out_of = sum(bits(r & ~f) for r, f in zip(rows, floor))
            if out_of * CELL ** 2 > 0.03 and out_of > 0.06 * sum(bits(r) for r in rows):
                out.append({**place, "kind": "wall", "title": f"В стене: {t['name']}", "text": f"«{t['name']}» заходит в стену."})
        for zone in plan["zones"]:
            if zone.get("kind") == "keepclear" and zone.get("level") == t["level"] and high - floor_at(plan, t["level"], t["x"], t["z"]) > FLAT and _apart(outline[t["id"]], zone["polygon"]) > TOUCH:
                out.append({**place, "kind": "keepclear", "title": f"Здесь держат свободно: {t['name']}", "text": f"«{t['name']}» стоит на месте «{zone.get('name') or 'свободная площадка'}»."})
    return out


# ---- the whole check ------------------------------------------------------------------------------------------

def pace(body: Dict[str, Any]) -> float:
    return body.get("speed") or (1.4 if body["height"] >= 1.5 else 1.2 if body["height"] >= 0.6 else 1.0)


def _route(walk: Walk, wave: Wave, goal: str) -> Optional[Dict[str, Any]]:
    house, area = walk.house, walk.house.areas[goal]
    at = walk.middle(area, wave.seen[area["level"]])
    if at is None:
        return None
    parts = wave.way(area["level"], *at)
    stairs = {s["id"]: s for s in house.plan["stairs"]}
    total = sum(length(p["points"]) for p in parts) + sum(length(stairs[p["over"]]["path"]) for p in parts if p["over"] in stairs)
    return {"to": goal, "length": round(total, 1), "seconds": round(total / pace(walk.body)), "parts": [{"level": p["on"], "points": [[round(x, 2), round(z, 2)] for x, z in p["points"]], "over": p["over"]} for p in parts]}


def check_house(plan: Dict[str, Any], edits: Iterable[Dict[str, Any]] = (), samples: Optional[Dict[str, Dict[str, Any]]] = None, route: Optional[Dict[str, str]] = None, masks: bool = True) -> Dict[str, Any]:
    """Everyone walks the house. ``route`` - {from, to}: rooms; without them - from the entry to the farthest room."""
    house = House(plan, standing(plan, edits, samples))
    route = route or {}
    for end in ("from", "to"):
        if route.get(end) and route[end] not in house.areas:
            raise ValueError(f"Комнаты «{route[end]}» в плане нет")
    bodies, found = [], {}
    if not house.areas:
        found["empty"] = {"kind": "empty", "sign": "bad", "level": "", "at": None, "ref": None, "title": "В плане нет комнат", "text": "Ходить негде: нарисуй комнаты в редакторе дома."}
    for body in [b for b in plan["bodies"] if b.get("height") and b.get("width")] or BODIES:
        walk = Walk(house, body)
        wave = walk.go()
        problems, about = _look(walk, wave)
        for p in problems:   # one door is one fault, whoever it stops
            key = (p["kind"], str(p["ref"]), "" if p["kind"] != "pocket" else f"{round(p['at'][0])}:{round(p['at'][1])}")
            if key in found:
                found[key]["bodies"].append(body["id"])
                if p["sign"] == "bad" and found[key]["sign"] != "bad":
                    found[key].update(sign="bad", text=p["text"])
            else:
                found[key] = dict(p, bodies=[body["id"]])
        way = wave if not route.get("from") else walk.go(route["from"])
        steps = {i: way.step_of(a["level"], *at) for i, a in house.areas.items() if (at := walk.middle(a, way.seen[a["level"]]))}
        goal = route.get("to") or max((i for i in steps if house.levels[house.areas[i]["level"]].get("walls") or not any(v.get("walls") for v in house.levels.values())), key=lambda i: steps[i] or 0, default=None)
        bodies.append({"id": body["id"], "name": body["name"], "height": body["height"], "width": body["width"], "speed": pace(body), **about, "route": _route(walk, way, goal) if goal in steps else None,
                       **({"floors": {k: {"seen": s.coarse(wave.seen[k]), "lost": s.coarse([f & ~v for f, v in zip(walk.free[k], wave.seen[k])])["rows"]} for k, s in house.sheets.items()}} if masks else {})})
    rows = sorted([*found.values(), *_crowded(house)], key=lambda p: (p["sign"] != "bad", p["kind"], -len(p.get("bodies") or [])))
    return summary(bodies, rows)


def summary(bodies: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    kinds = Counter(r["kind"] for r in rows)
    for n, r in enumerate(rows, 1):
        r["id"] = f"p{n}"
    return {"bodies": bodies, "problems": rows[:200], "count": len(rows), "bad": sum(r["sign"] == "bad" for r in rows), "dead_ends": kinds["pocket"], "narrow": kinds["narrow"],
            "percent": min((b["percent"] for b in bodies), default=0)}


__all__ = ["House", "Walk", "area_at", "check_house", "floor_at", "level_at", "metres", "pace", "rect_of", "solid_from", "standing", "summary"]
