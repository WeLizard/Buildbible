"""A plan as solid things: walls with their openings, floors with the holes of the stairs, steps, rails and what stands inside.

One source for everyone who needs the third dimension: the walk by the eyes of a character on the page and the blockout that
goes to the engine. A solid is a box: the middle, the size and the turn about the vertical.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .check import CLIMBS, House, floor_at, solid_from, standing
from .passage import CELL, Sheet
from .plan import contains, turned

if TYPE_CHECKING:
    from .outdoors import District

HEIGHT = 2.7         # of a room nobody has given one
SKIN = 0.02
Box = Dict[str, Any]


def _box(kind: str, x: float, y: float, z: float, w: float, h: float, d: float, yaw: float = 0, **more: Any) -> Box:
    return {"kind": kind, "at": [round(x, 3), round(y, 3), round(z, 3)], "size": [round(max(w, 0.01), 3), round(max(h, 0.01), 3), round(max(d, 0.01), 3)], "yaw": round(yaw, 2), **more}


def rects(sheet: Sheet, rows: List[int]) -> List[Tuple[float, float, float, float]]:
    """Squares put together into a few rectangles: runs that repeat from row to row are one."""
    out, open_ = [], {}
    for j in range(sheet.h + 1):
        row, runs = rows[j] if j < sheet.h else 0, set()
        while row:
            low = (row & -row).bit_length() - 1
            wide = ((~(row >> low)) & ((row >> low) + 1)).bit_length() - 1
            runs.add((low, low + wide))
            row &= ~(((1 << wide) - 1) << low)
        for run in [r for r in open_ if r not in runs]:
            out.append((sheet.x0 + run[0] * CELL, sheet.z0 + open_.pop(run) * CELL, sheet.x0 + run[1] * CELL, sheet.z0 + j * CELL))
        for run in runs:
            open_.setdefault(run, j)
    return out


def _walls(house: House, area: Dict[str, Any], y: float, tall: float) -> List[Box]:
    """The walls about a room: to the middle of the wall where another room is behind it, the whole of it where there is none."""
    plan, wall, polygon, out = house.plan, house.wall, area["polygon"], []
    others = [a for a in house.areas.values() if a["level"] == area["level"] and a["id"] != area["id"]]
    around = sum(polygon[k - 1][0] * polygon[k][1] - polygon[k][0] * polygon[k - 1][1] for k in range(len(polygon)))
    points = polygon if around > 0 else polygon[::-1]   # with the room on the left hand its outside is on the right
    holes = [o for o in [*plan["links"], *plan["windows"]] if o.get("level") == area["level"]]
    for k in range(len(points)):
        (ax, az), (bx, bz) = points[k - 1], points[k]
        run = math.hypot(bx - ax, bz - az)
        if run < 0.02:
            continue
        ex, ez = (bx - ax) / run, (bz - az) / run
        nx, nz = ez, -ex
        axis = "x" if abs(nx) > 0.999 else "z" if abs(nz) > 0.999 else ""
        cuts = {0.0, run}
        slots = []
        for o in holes:
            across, along = (ax, az) if o["axis"] == "x" else (az, ax)
            if o["axis"] != axis or abs((o["at"] - across) * (nx if axis == "x" else nz) - wall / 2) > wall * 0.75 + 0.06:
                continue
            middle = (o["along"] - along) * (ez if axis == "x" else ex)
            a, b = max(0.0, middle - o["width"] / 2), min(run, middle + o["width"] / 2)
            if b - a > 0.02:
                slots.append((a, b, o.get("sill") or 0, (o.get("sill") or 0) + (o.get("height") or 2.1)))
                cuts |= {a, b}
        for o in others:   # where the wall changes from a shared one to an outer one
            for px, pz in o["polygon"]:
                t = (px - ax) * ex + (pz - az) * ez
                if 0.02 < t < run - 0.02 and abs((px - ax) * nx + (pz - az) * nz) < wall * 2:
                    cuts.add(t)
        marks = sorted(cuts)
        yaw = -math.degrees(math.atan2(ez, ex))
        for a, b in zip(marks, marks[1:]):
            if b - a < 0.01:
                continue
            t = (a + b) / 2
            far = (ax + ex * t + nx * (wall + 0.05), az + ez * t + nz * (wall + 0.05))
            open_ = any(contains(o["polygon"], ax + ex * t + nx * 0.03, az + ez * t + nz * 0.03) for o in others)   # two rooms that touch have no wall between them
            if open_:
                continue
            thick = wall / 2 if any(contains(o["polygon"], *far) for o in others) else wall
            corner = [thick if m in (0.0, run) else 0 for m in (a, b)]   # an outer corner is closed by both walls
            low, high = a - corner[0], b + corner[1]
            here = [(s, e) for x, w, s, e in slots if x <= t <= w]
            spans = [(0.0, tall)]
            for s, e in here:
                spans = [(p, q) for lo, hi in spans for p, q in ((lo, min(hi, s)), (max(lo, e), hi)) if q - p > 0.01]
            if here:
                low, high = a, b
            for lo, hi in spans:
                m = (low + high) / 2
                out.append(_box("wall", ax + ex * m + nx * thick / 2, y + (lo + hi) / 2, az + ez * m + nz * thick / 2, high - low, hi - lo, thick, yaw, level=area["level"]))
    return out


def _steps(stair: Dict[str, Any]) -> List[Box]:
    out, width, levels = [], stair.get("width") or 0.9, stair.get("levels") or [None]
    if any(w in str(stair.get("kind") or "") for w in CLIMBS):
        width = min(width, 0.6)
    for a, b in zip(stair["path"], stair["path"][1:]):
        run, rise = math.hypot(b[0] - a[0], b[2] - a[2]), b[1] - a[1]
        if run < 0.05:
            continue
        if abs(rise) < 0.03:
            if min(abs(a[1] - stair["path"][k][1]) for k in (0, -1)) > 0.05:   # a landing half way
                out.append(_box("step", (a[0] + b[0]) / 2, a[1] - 0.06, (a[2] + b[2]) / 2, run + width, 0.12, width, -math.degrees(math.atan2(b[2] - a[2], b[0] - a[0])), level=levels[0]))
            continue
        n = max(1, round(abs(rise) / (stair.get("riser") or 0.17)))
        for k in range(n):
            t, top = (k + 0.5) / n, a[1] + rise * ((k + 1) / n if rise > 0 else k / n)
            out.append(_box("step", a[0] + (b[0] - a[0]) * t, top - 0.09, a[2] + (b[2] - a[2]) * t, run / n + 0.03, 0.18, width, -math.degrees(math.atan2(b[2] - a[2], b[0] - a[0])), level=levels[0]))
    return out


def _rail(points: Sequence[Sequence[float]], y: float, height: float, level: str) -> List[Box]:
    out = []
    for (ax, az), (bx, bz) in zip(points, points[1:]):
        run, yaw = math.hypot(bx - ax, bz - az), -math.degrees(math.atan2(bz - az, bx - ax))
        if run < 0.02:
            continue
        out.append(_box("rail", (ax + bx) / 2, y + height - 0.04, (az + bz) / 2, run, 0.08, 0.06, yaw, level=level))
        n = max(1, round(run / (0.14 if height < 1.3 else 0.3)))
        out += [_box("rail", ax + (bx - ax) * k / n, y + height / 2, az + (bz - az) * k / n, 0.03 if height < 1.3 else 0.2, height, 0.03, yaw, level=level) for k in range(n + 1)]
    return out


def _thing(t: Dict[str, Any]) -> List[Box]:
    """A thing by its size; what has air under it stands on four legs."""
    low, high = solid_from(t)
    bottom, (w, _h, d) = low - (t.get("under") or 0), t["size"]
    mx, mz = turned((t.get("middle") or (0, 0, 0))[0], (t.get("middle") or (0, 0, 0))[2], t["yaw"])
    x, z, more = t["x"] + mx, t["z"] + mz, {"id": t["id"], "level": t.get("level")}
    out = [_box("item" if t.get("item") else "thing", x, (low + high) / 2, z, w, high - low, d, t["yaw"], **more)]
    if low - bottom > 0.05:
        for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            px, pz = turned(sx * (w / 2 - 0.05), sz * (d / 2 - 0.05), t["yaw"])
            out.append(_box("thing", x + px, (bottom + low) / 2, z + pz, 0.06, low - bottom, 0.06, t["yaw"], **more))
    return out


def solids(plan: Dict[str, Any], edits: Iterable[Dict[str, Any]] = (), samples: Optional[Dict[str, Dict[str, Any]]] = None, things: bool = True) -> List[Box]:
    """Everything of a house as boxes, in metres of the scene."""
    house = House(plan, standing(plan, edits, samples))
    slab, out = plan.get("slab") or 0.3, []
    for ident, level in house.levels.items():
        sheet = house.sheets.get(ident)
        if not sheet:
            continue
        climbed = [(p[0], p[2]) for s in plan["stairs"] if ident in (s.get("levels") or []) for p in s.get("path") or []]
        for area in (a for a in house.areas.values() if a["level"] == ident):
            y, tall = house.y[area["id"]], area.get("height") or level.get("height") or HEIGHT
            thick = slab if level.get("walls") else 0.1
            floor = [f & r for f, r in zip(house.floor[ident], house.room[area["id"]])]
            pieces = rects(sheet, floor)
            out += [_box("floor", (x0 + x1) / 2, y - thick / 2, (z0 + z1) / 2, x1 - x0, thick, z1 - z0, level=ident, area=area["id"]) for x0, z0, x1, z1 in pieces]
            if not level.get("walls") and not area.get("height"):
                continue
            out += _walls(house, area, y, tall)
            if area.get("height") and not any(contains(area["polygon"], x, z) for x, z in climbed):
                out += [_box("ceiling", (x0 + x1) / 2, y + tall + SKIN, (z0 + z1) / 2, x1 - x0, SKIN, z1 - z0, level=ident) for x0, z0, x1, z1 in rects(sheet, house.room[area["id"]])]
        for link in plan["links"]:   # the floor in a doorway
            if link.get("level") == ident and level.get("walls"):
                x, z = (link["at"], link["along"]) if link["axis"] == "x" else (link["along"], link["at"])
                w, d = (house.wall, link["width"]) if link["axis"] == "x" else (link["width"], house.wall)
                out.append(_box("floor", x, (level.get("y") or 0) - slab / 2, z, w, slab, d, level=ident))
        for g in plan["guards"]:
            if g.get("level") == ident:
                out += _rail(g["points"], floor_at(plan, ident, *g["points"][0]), g.get("height") or 1, ident)
    for s in plan["stairs"]:
        if len(s.get("path") or []) > 1:
            out += _steps(s)
    if things:
        for t in house.things:
            if t.get("level") in house.sheets:
                out += _thing(t)
    return out


def outside(district: "District") -> List[Box]:
    """What stands in a district, as the check takes it: every part of a mesh by its own size, with the edits done."""
    out = []
    for s in district.solid:
        outline, low, high = s["outline"], s["low"], s["high"]
        if s["layer"] == "tree" or high < 0.05 or high - low < 0.02:
            continue
        x0, x1, z0, z1 = min(p[0] for p in outline), max(p[0] for p in outline), min(p[1] for p in outline), max(p[1] for p in outline)
        x, z, w, d, yaw = (x0 + x1) / 2, (z0 + z1) / 2, x1 - x0, z1 - z0, 0.0
        if len(outline) == 4:   # a thing that is turned keeps its own sides
            (ax, az), (bx, bz), (cx, cz), _last = outline
            w, d, yaw = math.hypot(bx - ax, bz - az), math.hypot(cx - bx, cz - bz), -math.degrees(math.atan2(bz - az, bx - ax))
        if max(w, d, high - low) < 0.12:
            continue
        out.append(_box({"building": "house"}.get(s["layer"], s["layer"]), x, district.at(x, z) + (low + high) / 2, z, w, high - low, d, yaw, **({"id": s["id"]} if s["state"] else {})))
    return out


__all__ = ["outside", "rects", "solids"]
