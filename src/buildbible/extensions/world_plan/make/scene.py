"""A made place as a map: the same record the engine writes about its scene, so that every mode opens it.

What stands on the map has ``make`` - how to build it: ``flat`` (its triangles), ``box``, ``roof``, ``thing`` (a model of the
warehouse, or a plain stand-in where there is none). The engine adapter builds the scene from these.
"""
from __future__ import annotations

import math
import random
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ....onboarding import world_map as wm
from .. import things as kinds
from . import land as ld

ROOT = "Map"
LEVELS = {"ground": 0.0, "lawn": 0.01, "sand": 0.012, "water": 0.02, "yard": 0.015, "walk": 0.03, "path": 0.025, "road": 0.04, "plaza": 0.05}


class Scene:
    """Collects the objects of a map."""

    def __init__(self, catalog: Iterable[Dict[str, Any]] = (), rules: Optional[kinds.Rules] = None, seed: int = 1):
        self.objects: List[Dict[str, Any]] = []
        self.instances: List[Dict[str, Any]] = []
        self.points: List[Dict[str, Any]] = []      # the places people go to: the check of the map looks whether one gets there
        self.edits: List[Dict[str, Any]] = []       # what stands inside: the same edits a person makes
        self.catalog = [dict(c) for c in catalog]
        self.rules = rules or kinds.load()
        self.stock = kinds.stock(self.rules, self.catalog)
        self.seed = seed
        self.dice = random.Random(f"{seed}:models")

    def _add(self, ident: str, group: str, name: str, bounds: Sequence[float], hull: Sequence[Sequence[float]], make: Dict[str, Any], colour: str = "", **more: Any) -> Dict[str, Any]:
        b = [round(v, 3) for v in bounds]
        row = {"id": f"made:{ident}", "name": f"{group}__{name}", "path": f"{ROOT}/{group}/{group}__{name}", "material": [colour] if colour else [], "pos": [round((b[0] + b[3]) / 2, 3), b[1], round((b[2] + b[5]) / 2, 3)], "yaw": 0,
               "bounds": b, "hull": ld.rounded(hull), "make": make, **more}
        self.objects.append(row)
        return row

    def flat(self, ident: str, group: str, name: str, triangles: Iterable[Tuple[Sequence[float], Sequence[float], Sequence[float]]], y: float, colour: str = "") -> None:
        """A surface of flat triangles; each is turned face up."""
        self.surface(ident, group, name, (tuple((p[0], y, p[1]) for p in t) for t in triangles), colour)

    def surface(self, ident: str, group: str, name: str, triangles: Iterable[Sequence[Sequence[float]]], colour: str = "") -> None:
        """The same with a height of its own at every corner."""
        tris: List[float] = []
        for a, b, c in triangles:
            if (b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0]) > 0:
                b, c = c, b
            for p in (a, b, c):
                tris += [ld.r2(p[0]), round(p[1], 3), ld.r2(p[2])]
        if not tris:
            return
        xs, ys, zs = tris[::3], tris[1::3], tris[2::3]
        self._add(ident, group, name, [min(xs), min(ys) - 0.05, min(zs), max(xs), max(ys), max(zs)], wm.hull(zip(xs, zs)), {"kind": "flat"}, colour, tris=tris)

    def polygon(self, ident: str, group: str, name: str, points: Sequence[Sequence[float]], y: float, colour: str = "") -> None:
        self.flat(ident, group, name, [(points[i], points[j], points[k]) for i, j, k in ld.ears(points)], y, colour)

    def road(self, ident: str, group: str, name: str, points: Sequence[Sequence[float]], width: float, y: float, colour: str = "", box: Optional[float] = None, square: Sequence[bool] = (False, False)) -> None:
        """A strip along a line with round ends, save those that are ``square``; ``box`` - the half of the map it does not leave."""
        closed = len(points) > 3 and math.dist(points[0], points[-1]) < 0.1
        left, right = ld.strip_of(points, width, closed)
        tris = [t for k in range(len(left) - 1) for t in ((left[k], left[k + 1], right[k]), (left[k + 1], right[k + 1], right[k]))]
        if not closed:
            for p, q in (e for e, flat in zip(((points[0], points[1]), (points[-1], points[-2])), square) if not flat):
                a = math.atan2(p[1] - q[1], p[0] - q[0])
                fan = [[p[0] + math.cos(a + t) * width / 2, p[1] + math.sin(a + t) * width / 2] for t in (-math.pi / 2 + math.pi * k / 6 for k in range(7))]
                tris += [(p, fan[k], fan[k + 1]) for k in range(6)]
        if box:
            tris = [t for t in ([[min(box, max(-box, p[0])), min(box, max(-box, p[1]))] for p in t] for t in tris) if abs(ld.area_of(t)) > 1e-4]
        self.flat(ident, group, name, tris, y, colour)

    def box(self, ident: str, group: str, name: str, box: Sequence[float], low: float, high: float, colour: str = "", **make: Any) -> None:
        self._add(ident, group, name, [box[0], low, box[1], box[2], high, box[3]], ld.box(*box), {"kind": "box", **make}, colour)

    def thing(self, ident: str, group: str, name: str, kind: str, x: float, z: float, yaw: float, size: Sequence[float], y: float = 0.0, like: Sequence[str] = ()) -> None:
        """A model of this kind, as big as asked; the same model for the same number."""
        rows = [r for r in self.stock if r["kind"] == kind and min(r["size"]) > 0.02]
        model = None
        if rows:
            good = [r for r in rows if kinds.matches(r["name"], like)] or rows
            model = self.dice.choice(good)
        w, h, d = size
        if model:
            by = h / model["size"][1]
            w, d = model["size"][0] * by, model["size"][2] * by
        c, s = abs(math.cos(math.radians(yaw))), abs(math.sin(math.radians(yaw)))
        across, deep = w * c + d * s, w * s + d * c
        full = f"made:{ident}"
        self._add(ident, group, name, [x - across / 2, y, z - deep / 2, x + across / 2, y + h, z + deep / 2], ld.box(x - across / 2, z - deep / 2, x + across / 2, z + deep / 2),
                  {"kind": "thing", "what": kind, "size": [round(v, 3) for v in (w, h, d)], "yaw": yaw, **({"prefab": model["id"]} if model else {})}, instance=full)
        self.instances.append({"id": full, "name": f"{group}__{name}", "path": f"{ROOT}/{group}/{group}__{name}", "prefab": model["id"] if model else "", "pos": [round(x, 3), y, round(z, 3)], "yaw": yaw, "bounds": self.objects[-1]["bounds"]})

    def put(self, ident: str, name: str, kind: str, x: float, z: float, yaw: float, size: Sequence[float]) -> None:
        """A thing inside of a place, as an edit: it is moved and taken away as any other. A model of the warehouse where there is one, else its stand-in."""
        rows = [r for r in self.stock if kind and r["kind"] == kind and min(r["size"]) > 0.02]
        self.edits.append({"id": ident, "op": "place", "name": name, "x": x, "z": z, "yaw": yaw, "ground": True, **({"prefab": self.dice.choice(rows)["id"]} if rows else {"stub": [round(v, 3) for v in size]})})

    def point(self, ident: str, kind: str, name: str, x: float, y: float, z: float) -> None:
        self.points.append({"id": ident, "kind": kind, "name": name, "at": [ld.r2(x), ld.r2(y), ld.r2(z)]})

    def dump(self, title: str, made: Dict[str, Any]) -> Dict[str, Any]:
        for c in self.catalog:
            c["in_scene"] = sum(i["prefab"] == c.get("id") for i in self.instances)
        return {"format": wm.FORMAT, "version": wm.VERSION, "source": {"kind": "made", "name": title, "exported_at": wm.now(), "axes": "X восток, Z север, Y вверх", "what": made["kind"], "seed": made.get("seed", 0)},
                "units": "m", "up": "y", "objects": self.objects, "instances": self.instances, "points": self.points, "lights": [], "catalog": self.catalog}


def shell(scene: Scene, group: str, ident: str, name: str, b: Sequence[float], high: float, floors: int, roof: str, front: int, low: float = 0) -> None:
    """A house from outside: its walls and the roof over them."""
    scene.box(ident, group, name, b, low, high, "wall", floors=floors, front=front)
    top = name.replace("Building", "Roof")
    if roof == "gable":
        scene.box(f"{ident}-roof", group, top, [b[0] - 0.4, b[1] - 0.4, b[2] + 0.4, b[3] + 0.4], high, high + round(0.32 * min(b[2] - b[0], b[3] - b[1]), 2), "roof", kind="roof", ridge="x" if b[2] - b[0] >= b[3] - b[1] else "z")
    else:
        scene.box(f"{ident}-roof", group, top, b, high, high + 0.4, "roof")


def fence(lot: Sequence[float], link: Optional[Dict[str, Any]], thick: float = 0.12) -> List[List[float]]:
    """The four sides of a yard, open where the path goes through."""
    x0, z0, x1, z1 = lot
    half = (link["width"] / 2 + 0.25) if link else 0
    out = []
    for axis, at, low, high in ((1, z0, x0, x1), (1, z1, x0, x1), (0, x0, z0, z1), (0, x1, z0, z1)):
        gaps = []
        for a, b in zip(link["points"], link["points"][1:]) if link else ():
            p, q = (a[1], b[1]) if axis else (a[0], b[0])
            if min(p, q) - 1e-6 <= at <= max(p, q) + 1e-6:
                if abs(q - p) > 1e-6:
                    k = (at - p) / (q - p)
                    mid = (a[0] + (b[0] - a[0]) * k) if axis else (a[1] + (b[1] - a[1]) * k)
                    slant = math.dist(a, b) / abs(q - p)
                    gaps.append((mid - half * slant, mid + half * slant))
        t = low
        for g0, g1 in sorted(gaps):
            if g0 > t + 0.2:
                out.append((axis, at, t, min(g0, high)))
            t = max(t, g1)
        if high > t + 0.2:
            out.append((axis, at, t, high))
    return [[ld.r2(v) for v in ([a, at - thick / 2, b, at + thick / 2] if axis else [at - thick / 2, a, at + thick / 2, b])] for axis, at, a, b in out]


__all__ = ["LEVELS", "Scene", "fence", "shell"]
