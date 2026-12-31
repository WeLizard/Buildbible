"""A settlement: water, a square, streets, houses with their yards, green.

The parts are made one after another, and every one takes the others as they are: streets go round the water and round the
houses that are kept, houses stand where the streets leave room. So any part can be held while the rest is made anew.
Houses stand along the axes: a plan inside a house knows only such walls.
"""
from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..passage import flood
from . import land as ld
from .land import Land, Line, Rows, along, r2, rounded
from .scene import LEVELS, Scene

TITLE, SIGN, EXAMPLE = "Посёлок", "home", "уютная деревушка, дома с двориками, мощёная площадь"
NUMBERS = [{"id": "size", "title": "Размер", "min": 60, "max": 400, "step": 10, "value": 150, "unit": "м", "words": {90: ["маленьк*", "крошечн*", "small"], 260: ["больш*", "огромн*", "large"]}},
           {"id": "density", "title": "Плотность застройки", "min": 10, "max": 100, "step": 5, "value": 60, "unit": "%", "words": {90: ["плотн*", "тесн*", "dense"], 30: ["просторн*", "редк*", "sparse"]}},
           {"id": "houses", "title": "Домов не меньше", "min": 0, "max": 60, "step": 1, "value": 8, "unit": "", "count": ["дом", "house", "двор"]}]
USUAL = ["plaza", "water"]
LAYOUTS = {"ring": "Кольцевой", "blocks": "Квартальный", "square": "Центральная площадь", "coast": "Прибрежный", "park": "Парковый узел", "line": "Линейный", "dense": "Компактный", "mixed": "Смешанный", "star": "Радиальный"}
PARTS = {"plaza": "Площадь", "roads": "Дороги", "houses": "Дома", "green": "Зелень", "water": "Вода"}
NEEDS = {"plaza": "Центральная площадь", "ring": "Кольцевая дорога", "park": "Парковая зона", "water": "Водоём", "fence": "Дворы за забором"}
OF_WORDS = {"plaza": ["площад*", "рынок", "рыночн*"], "ring": ["кольц*", "круглая"], "park": ["парк*", "сквер*", "роща", "зелен*"], "water": ["пруд*", "озер*", "водоём*", "водоем*", "река", "речк*", "мор*", "берег*"], "fence": ["двор*", "забор*", "огра*", "палисадник*"]}
PASS = 0.35          # half of a grown person and a little
FAR = 16.0           # so far from its street a house may stand


class Town:
    def __init__(self, rules: Dict[str, Any], setting: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any]):
        self.size, self.dense, self.least = rules["size"], rules["density"] / 100, int(rules["houses"])
        self.needs, self.set, self.layout, self.keep = set(rules["needs"]), setting, layout, keep
        self.land = Land(self.size)
        self.dice = {part: random.Random(f"{seed}:{layout}:{part}") for part in ("middle", *PARTS, "things")}
        self.wide, self.side = setting["road"]
        self.walk = setting["walk"]
        self.said: List[str] = []
        d = self.dice["middle"]
        s = self.size
        self.c = (d.uniform(-0.05, 0.05) * s, d.uniform(-0.05, 0.05) * s)
        if keep.get("plaza"):
            p = keep["plaza"]["points"]
            self.c = (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))
        self.water: List[Dict[str, Any]] = []
        self.plaza: Optional[Dict[str, Any]] = None
        self.park: List[Dict[str, Any]] = []
        self.roads: List[Dict[str, Any]] = []
        self.houses: List[Dict[str, Any]] = []
        self.wet = self.paved = self.grove = self.street = self.kept = self.land.empty()

    # ---- what the parts are made of ----
    def add(self, rows: Rows, more: Rows) -> Rows:
        return [a | b for a, b in zip(rows, more)]

    def make(self) -> Dict[str, Any]:
        for h in self.keep.get("houses") or []:
            self.kept = self.add(self.kept, self.land.shape(ld.box(*h["lot"])))
        for part in ("water", "plaza", "park", "roads"):
            getattr(self, f"make_{part}")()
        if not self.plaza and "plaza" in self.needs:
            self.make_plaza(late=True)
        self.make_houses()
        if not self.park and "park" in self.needs:
            self.make_park(late=True)
        links = self.make_links()
        green = self.make_green(links)
        return {"kind": "settlement", "size": self.size, "water": self.water, "plaza": self.plaza, "roads": self.roads, "houses": self.houses, "links": links, **green, "said": self.said}

    def make_water(self) -> None:
        d, s = self.dice["water"], self.size
        if "water" in self.keep:
            self.water = self.keep["water"]
        elif self.layout == "coast":
            side, h = d.randrange(4), s / 2 + 2
            deep = d.uniform(0.2, 0.28) * s
            waves = [(d.uniform(0.6, 1.2) * k, d.uniform(0.02, 0.05) * s / k, d.uniform(0, 6)) for k in (1, 2.3)]
            shore = [[t, h - deep + sum(a * math.sin(math.tau * f * t / s + p) for f, a, p in waves)] for t in (-h + 2 * h * k / 24 for k in range(25))]
            line = [*shore, [h, h], [-h, h]]
            turned = [[(x, z), (z, -x), (-x, -z), (-z, x)][side] for x, z in line]
            wet = rounded(turned)
            inland = [(0, -1), (-1, 0), (0, 1), (1, 0)][side]
            dry = d.uniform(0.03, 0.05) * s
            self.water = [{"id": "sea", "kind": "sea", "points": wet, "shore": len(shore), "beach": rounded([*wet[: len(shore)], *([x + inland[0] * dry, z + inland[1] * dry] for x, z in wet[: len(shore)][::-1])])}]
        elif "water" in self.needs or self.layout == "mixed":
            held = self.kept
            for r in self.keep.get("roads") or []:
                held = self.add(held, self.land.band(r["points"], r["width"] + 2 * r["walk"]))
            for p in [*filter(None, [self.keep.get("plaza")]), *(self.keep.get("green") or {}).get("parks", [])]:
                held = self.add(held, self.land.shape(p["points"]))
            free = self.land.clear(self.land.grown(held, 3))
            for n in range(2 if self.layout == "mixed" else 1):
                r = d.uniform(0.06, 0.095) * s
                room = self.land.spots(free, r * 1.25 + 2)
                at = self.land.bag([a & ~b for a, b in zip(room, self.land.shape(ld.circle(*self.c, s * 0.2)))])(d) or self.land.bag(room)(d)
                if at:
                    lake = ld.circle(*at, r, 44, 0.35, d, d.uniform(0.7, 1))
                    self.water.append({"id": f"lake-{n + 1}", "kind": "lake", "points": rounded(lake)})
                    free = [a & ~b for a, b in zip(free, self.land.grown(self.land.shape(lake), s * 0.15))]
        for w in self.water:
            self.wet = self.add(self.wet, self.land.shape(w["points"]))

    def make_plaza(self, late: bool = False) -> None:
        d, s = self.dice["plaza"], self.size
        if "plaza" in self.keep:
            self.plaza = self.keep["plaza"]
        elif late or self.layout in ("square", "dense", "star", "blocks") or self.layout == "ring" and "park" not in self.needs:
            r = d.uniform(0.055, 0.085) * s * (0.8 if late else 1)
            x, z = self.c
            if late:     # by a street, where there is room
                room = self.land.spots(self.land.clear(self.wet, self.kept, self.street, self.grove), r)
                near = [a & b for a, b in zip(room, self.land.grown(self.street, r + 3))]
                at = self.land.nearest(near if any(near) else room, x, z)
                if not at:
                    self.said.append("Для площади не нашлось места")
                    return
                x, z = at
            elif self.land.meets(self.land.shape(ld.circle(x, z, r + 2)), self.add(self.wet, self.kept)):
                at = self.land.nearest(self.land.spots(self.land.clear(self.wet, self.kept), r + 2), x, z)
                if not at:
                    self.said.append("Для площади не нашлось места")
                    return
                self.c = x, z = at
            round_ = self.layout in ("ring", "star")
            self.plaza = {"points": rounded(ld.circle(x, z, r, 24) if round_ else ld.box(x - r, z - r * d.uniform(0.8, 1), x + r, z + r * d.uniform(0.8, 1))), "round": round_}
        if self.plaza:
            self.paved = self.land.shape(self.plaza["points"])

    def make_park(self, late: bool = False) -> None:
        d, s = self.dice["green"], self.size
        if "green" in self.keep:
            self.park = self.keep["green"]["parks"]
        elif late or self.layout == "park" or self.layout == "ring" and "park" in self.needs:
            if late:
                free = self.land.clear(self.land.grown(self.wet, 2), self.land.grown(self.street, self.walk + 1), self.paved, self.lots())
                r = next((r for r in (0.13 * s, 0.1 * s, 0.075 * s, 0.055 * s) if any(self.land.spots(free, r))), None)
                at = r and self.land.nearest(self.land.spots(free, r), *self.c)
                if not at:
                    self.said.append("Для парка не нашлось места")
                    return
            else:
                r = d.uniform(0.12, 0.16) * s
                at = self.land.nearest(self.land.spots(self.land.clear(self.wet, self.kept), r + 2), *self.c)
                if not at:
                    self.said.append("Для парка не нашлось места")
                    return
                self.c = at
            self.park = [{"id": "park-1", "points": rounded(ld.circle(*at, r * 0.97, 28, 0.08, d))}]
        for p in self.park:
            self.grove = self.add(self.grove, self.land.shape(p["points"]))

    # ---- the streets ----
    def edge(self, angle: float, start: Tuple[float, float]) -> List[float]:
        """Where a way from a point leaves the map."""
        ux, uz, h = math.cos(angle), math.sin(angle), self.size / 2
        far = min((h - start[0]) / ux if ux > 1e-6 else (-h - start[0]) / ux if ux < -1e-6 else 1e9, (h - start[1]) / uz if uz > 1e-6 else (-h - start[1]) / uz if uz < -1e-6 else 1e9)
        return [start[0] + ux * far, start[1] + uz * far]

    def lines(self) -> List[Tuple[str, Line]]:
        d, s, (cx, cz) = self.dice["roads"], self.size, self.c
        h, out = s / 2, []
        spokes = lambda n, at=0.0, by=0.12: [math.tau * (k + at) / n + d.uniform(-by, by) for k in range(n)]
        loop = lambda line: [*line, line[0]]
        two = 0.18 * s > sum(map(max, (self.set["front"], self.set["house"]["d"], self.set["back"]))) + 2      # between two rings there is room for houses
        if self.layout == "ring":
            r = d.uniform(0.25, 0.3) * s
            ring = ld.circle(cx, cz, r, 28, 0.06, d)
            out.append(("main", loop(ring)))
            for a in spokes(d.choice((3, 4, 5)), d.random()):
                out.append(("main", ld.bent([cx + math.cos(a) * r, cz + math.sin(a) * r], self.edge(a, (cx, cz)), d.uniform(-0.1, 0.1))))
            if self.plaza:
                for a in spokes(d.choice((2, 3)), d.random()):
                    out.append(("side", [[cx, cz], [cx + math.cos(a) * r, cz + math.sin(a) * r]]))
        elif self.layout == "blocks":
            n = 2 if s < 200 else 3
            for axis in (0, 1):
                own = [(k - (n - 1) / 2) * s / (n + 0.4) + d.uniform(-0.04, 0.04) * s + (cx, cz)[axis] for k in range(n)]
                for k, at in enumerate(own):
                    line = [[at, -h], [at + d.uniform(-2, 2), 0], [at, h]] if not axis else [[-h, at], [0, at + d.uniform(-2, 2)], [h, at]]
                    out.append(("main" if k == n // 2 else "side", line))
            if self.plaza:
                out.append(("side", [[cx, cz], [out[0][1][0][0], cz]]))
                out.append(("side", [[cx, cz], [cx, out[n][1][0][1]]]))
        elif self.layout == "square":
            for a in spokes(4, d.uniform(-0.12, 0.12), 0.1):
                out.append(("main", ld.bent([cx, cz], self.edge(a, (cx, cz)), d.uniform(-0.09, 0.09))))
            r = d.uniform(0.27, 0.33) * s
            ring = ld.circle(cx, cz, r, 32, 0.1, d)
            cut = d.randrange(32)
            out.append(("side", (ring[cut:] + ring[:cut])[: d.choice((18, 22, 26, 32))]))
        elif self.layout == "coast":
            shore = self.water[0] if self.water and self.water[0].get("shore") else None
            if shore:
                line = shore["points"][: shore["shore"]]
                mid = line[len(line) // 2]
                size = math.hypot(*mid) or 1
                inland = (-mid[0] / size, -mid[1] / size)
                inland = (round(inland[0]), 0) if abs(inland[0]) > abs(inland[1]) else (0, round(inland[1]))
            else:
                inland, line = (0, -1), [[-h, 0.2 * s], [h, 0.2 * s]]
            by = lambda far: ld.smooth([[x + inland[0] * far, z + inland[1] * far] for x, z in line[::3]], 2)
            first, second = d.uniform(0.09, 0.12) * s, d.uniform(0.36, 0.42) * s
            out += [("main", by(first)), ("side", by(second))]
            for k in range(d.choice((3, 4))):
                at = line[int((k + d.uniform(0.35, 0.65)) * len(line) / 4)]
                out.append(("side", ld.bent([at[0] + inland[0] * first, at[1] + inland[1] * first], [at[0] + inland[0] * s, at[1] + inland[1] * s], d.uniform(-0.05, 0.05))))
        elif self.layout == "park":
            r = max((math.dist(p, (cx, cz)) for q in self.park for p in q["points"]), default=0.14 * s) + self.wide / 2 + self.walk + 1
            out.append(("main", loop(ld.circle(cx, cz, r, 28))))
            for a in spokes(d.choice((4, 5, 6)), d.random()):
                out.append(("side", ld.bent([cx + math.cos(a) * r, cz + math.sin(a) * r], self.edge(a, (cx, cz)), d.uniform(-0.16, 0.16))))
        elif self.layout == "line":
            along_x = d.random() < 0.5
            put = lambda t, off: [t, cz + off] if along_x else [cx + off, t]
            wave = d.uniform(-0.05, 0.05) * s
            main = [put(-h + s * k / 12, wave * math.sin(math.tau * k / 12)) for k in range(13)]
            back = d.choice((-1, 1)) * d.uniform(0.24, 0.3) * s
            out += [("main", main), ("side", [put(-h + s * k / 6, back + wave * math.sin(math.tau * k / 6)) for k in range(7)])]
            for k in range(d.choice((2, 3))):
                t = -h + s * (k + d.uniform(0.6, 1)) / 3.4
                out.append(("side", [put(t, 0), put(t + d.uniform(-4, 4), back)]))
        elif self.layout == "dense":
            r = d.uniform(0.17, 0.2) * s if two else d.uniform(0.27, 0.31) * s
            for q, kind in ((r, "main"), (r + d.uniform(0.17, 0.2) * s, "side"))[: 1 + two]:
                out.append((kind, loop(ld.rounded_square(cx, cz, q))))
            for k, a in enumerate(spokes(4, 0, 0.05)):
                out.append(("main" if k % 2 else "side", [[cx, cz], self.edge(a, (cx, cz))]))
        elif self.layout == "star":
            n = d.choice((6, 7, 8) if two else (5, 6))
            for a in spokes(n, d.random(), 0.06):
                out.append(("main", [[cx, cz], self.edge(a, (cx, cz))]))
            for q in (d.uniform(0.19, 0.22), d.uniform(0.36, 0.41)) if two else (d.uniform(0.27, 0.32),):
                out.append(("side", loop(ld.circle(cx, cz, q * s, 32))))
        else:
            nodes = [(cx, cz)]
            for _ in range(200):
                p = (d.uniform(-0.4, 0.4) * s, d.uniform(-0.4, 0.4) * s)
                if all(math.dist(p, q) > 0.24 * s for q in nodes) and not self.land.has(self.wet, *p):
                    nodes.append(p)
            have, rest, pairs = [nodes[0]], nodes[1:], []
            while rest:
                a, b = min(((a, b) for a in have for b in rest), key=lambda e: math.dist(*e))
                pairs.append((a, b))
                have.append(b)
                rest.remove(b)
            more = sorted(((a, b) for i, a in enumerate(nodes) for b in nodes[i + 1:] if (a, b) not in pairs and (b, a) not in pairs), key=lambda e: math.dist(*e))
            pairs += [e for e in more if not any(_cross(*e, *q) for q in pairs)][: d.choice((2, 3))]
            out = [("main" if k < 3 else "side", ld.bent(a, b, d.uniform(-0.12, 0.12))) for k, (a, b) in enumerate(pairs)]
            for p in sorted(nodes, key=lambda q: -max(abs(q[0]), abs(q[1])))[: d.choice((2, 3))]:
                out.append(("main", ld.bent(p, self.edge(math.atan2(p[1] - cz, p[0] - cx) if p != (cx, cz) else 0, p), 0)))
        if "ring" in self.needs and self.layout not in ("ring", "park", "dense", "star"):
            out.append(("side", loop(ld.rounded_square(cx * 0.4, cz * 0.4, d.uniform(0.37, 0.41) * s, 0.5))))
        return [(kind, ld.smooth(line, 1)) for kind, line in out]

    def width(self, kind: str) -> float:
        return self.wide if kind == "main" else self.side

    def make_roads(self) -> None:
        if "roads" in self.keep:
            self.roads = self.keep["roads"]
            for r in self.roads:
                self.street = self.add(self.street, self.land.band(r["points"], r["width"] + 2 * r["walk"]))
            return
        solid = self.add(self.wet, self.add(self.kept, self.grove))
        for kind, line in self.lines():
            wide = self.width(kind)
            for piece in self.led(line, solid, wide / 2 + self.walk + 0.7):
                self.lay(kind, piece, wide)
        self.join(solid)

    def lay(self, kind: str, line: Line, wide: float) -> None:
        line = self.cut(line)
        for piece in line:
            if sum(math.dist(a, b) for a, b in zip(piece, piece[1:])) > 5:
                self.roads.append({"id": f"road-{len(self.roads) + 1}", "kind": kind, "width": wide, "walk": self.walk, "points": rounded(piece)})
                self.street = self.add(self.street, self.land.band(piece, wide + 2 * self.walk))

    def cut(self, line: Line) -> List[Line]:
        """The square is paved already: a street ends at its edge."""
        if not self.plaza:
            return [line]
        inner = self.land.sheet.inner(self.paved, 1.5)
        out, now = [], []
        for a, b in zip(line, line[1:]):
            n = max(1, int(math.dist(a, b)))
            for k in range(n + 1):
                p = [a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]
                if self.land.has(inner, *p):
                    if len(now) > 1:
                        out.append(now)
                    now = []
                elif not now or k in (0, n) or len(now) == 1:
                    if not now or math.dist(now[-1], p) > 0.05:
                        now.append(p)
        return [*out, now] if len(now) > 1 else out

    def led(self, line: Line, solid: Rows, by: float) -> List[Line]:
        """A street led round what stands in its way; where there is no way round, it ends."""
        off = self.land.grown(solid, by)
        if not self.land.meets(self.land.band(line, 0.1), off):
            return [line]
        free, points = self.land.clear(off), []
        for a, b in zip(line, line[1:]):
            n = max(1, int(math.dist(a, b) / 2))
            points += [[a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n] for k in range(n)]
        points.append(line[-1])
        h = self.size / 2 - 0.3
        points = [[min(h, max(-h, x)), min(h, max(-h, z))] for x, z in points]
        out, now, lost = [], [], False
        for p in points:
            if not self.land.has(free, *p):
                lost = True
                continue
            if lost and now:
                goal = self.land.empty()
                i, j = self.land.sheet.cell_of(*p)
                goal[j] |= 1 << i
                way = self.land.way(tuple(now[-1]), goal, free)
                if way and sum(math.dist(a, b) for a, b in zip(way, way[1:])) < 3.2 * math.dist(now[-1], p) + 40:
                    now += ld.smooth([now[-1], *way[1:-1], p], 1)[1:-1]
                else:
                    out.append(now)
                    now = []
            lost = False
            now.append(p)
        return [ld.smooth(_thin(q), 1) for q in [*out, now] if len(q) > 1]

    def join(self, solid: Rows) -> None:
        """All streets hang together, and one of them leads out."""
        for _ in range(12):
            parts = self.land.parts(self.add(self.street, self.paved))
            if len(parts) < 2:
                break
            small = parts[-1]
            others = self.land.empty()
            for p in parts[:-1]:
                others = self.add(others, p)
            free = self.land.clear(self.land.grown(solid, self.side / 2 + self.walk + 0.5))
            start = self.land.nearest([a & b for a, b in zip(small, free)], *self.c)
            way = self.land.way(start, others, free) if start else []
            if len(way) > 1 and math.dist(way[0], way[-1]) > 0.5:
                a, b = way[-2:]
                run = math.dist(a, b) or 1
                self.lay("side", [*way[:-1], [b[0] + (b[0] - a[0]) / run * 3, b[1] + (b[1] - a[1]) / run * 3]], self.side)
            else:       # an island: what is not reached is no street
                gone = [r["id"] for r in self.roads if not self.land.meets(self.land.band(r["points"], 0.1), self.land.clear(self.land.grown(small, 1)))]
                self.roads = [r for r in self.roads if r["id"] not in gone]
                self.street = self.land.empty()
                for r in self.roads:
                    self.street = self.add(self.street, self.land.band(r["points"], r["width"] + 2 * r["walk"]))
                if not gone:
                    break

    # ---- the houses ----
    def lots(self) -> Rows:
        rows = self.land.empty()
        for h in self.houses:
            rows = self.add(rows, self.land.shape(ld.box(*h["lot"])))
        return rows

    def make_houses(self) -> None:
        d, rule = self.dice["houses"], self.set
        if "houses" in self.keep:
            self.houses = self.keep["houses"]
            return
        busy = self.add(self.add(self.land.grown(self.wet, 2.5), self.add(self.paved, self.grove)), self.street)
        free = self.land.sheet.inner(self.land.clear(busy), 0.3)
        found: List[Dict[str, Any]] = []
        room = 1.35 - 0.6 * self.dense       # sparse places have wider yards
        order = [(r, side) for r in self.roads for side in (1, -1)]
        d.shuffle(order)
        for small in (1.0, 0.8, 0.66):
            for road, side in order:
                spots, skip = list(along(road["points"], 1.5, 3)), 0.0
                for x, z, ux, uz in spots:
                    skip -= 1.5
                    if skip > 0:
                        continue
                    nx, nz = -uz * side, ux * side
                    w, deep = d.uniform(*rule["house"]["w"]) * small, d.uniform(*rule["house"]["d"]) * small
                    front, gap, back = d.uniform(*rule["front"]), d.uniform(*rule["gap"]) * room, d.uniform(*rule["back"]) * room * small
                    lot = self.lot(x, z, nx, nz, road["width"] / 2 + road["walk"] + 0.4, w, deep, front, gap, back, free)
                    if not lot:
                        continue
                    floors = d.randint(*rule["house"]["floors"])
                    found.append({**lot, "floors": floors, "h": r2(3 * floors), "fence": "fence" in self.needs or d.random() < rule["fence"]})
                    free = [a & ~b for a, b in zip(free, self.land.shape(ld.box(*found[-1]["lot"])))]
                    skip = (w + gap) / max(0.72, abs(ux) if found[-1]["yaw"] % 180 == 0 else abs(uz))
            if len(found) >= self.least and small < 1.05 - self.dense * 0.45:
                break
        count = min(len(found), max(self.least, round(len(found) * (0.35 + 0.65 * self.dense))))
        while len(found) > count:
            found.pop(d.randrange(len(found)))
        if len(found) < self.least:
            self.said.append(f"Домов поместилось {len(found)} из {self.least}: увеличь размер или убери лишнее")
        self.houses = [{"id": f"house-{n}", **h} for n, h in enumerate(sorted(found, key=lambda h: (-round(h["z"] / 12), h["x"])), 1)]

    def lot(self, x: float, z: float, nx: float, nz: float, off: float, w: float, d: float, front: float, gap: float, back: float, free: Rows) -> Optional[Dict[str, Any]]:
        """A yard beside the street with a house in it, its door to the street. On a slanting street it is moved away until it is off it."""
        x_wise = abs(nx) > abs(nz)
        sx, sz = (math.copysign(1, nx), 0) if x_wise else (0, math.copysign(1, nz))
        for more in range(0, 9, 2):
            ax, az = x + nx * (off + more), z + nz * (off + more)
            near, far, half = 0.0, front + d + back, (w + gap) / 2
            corners = [(ax + sx * t + sz * s, az + sz * t + sx * s) for t in (near, far) for s in (-half, half)]
            lot = [min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)]
            if max(map(abs, lot)) > self.size / 2 - 1:
                return None
            if self.land.fits(*lot, free):
                mid = front + d / 2
                return {"x": r2(ax + sx * mid), "z": r2(az + sz * mid), "yaw": {(1, 0): 270, (-1, 0): 90, (0, 1): 180, (0, -1): 0}[(int(sx), int(sz))], "w": r2(w), "d": r2(d), "lot": [r2(v) for v in lot]}
        return None

    # ---- ways to the doors, and the green ----
    def make_links(self) -> List[Dict[str, Any]]:
        """A path from every door to the street."""
        out, walls, yards = [], self.land.empty(), self.land.empty()
        for h in self.houses:
            walls = self.add(walls, self.land.shape(ld.box(*box_of_house(h))))
            if h["fence"]:
                yards = self.add(yards, self.land.shape(ld.box(*h["lot"])))
        goal = self.add(self.street, self.paved)
        shut = self.add(walls, self.wet)
        for h in self.houses:
            fx, fz = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}[h["yaw"] % 360]
            door = (h["x"] + fx * h["d"] / 2, h["z"] + fz * h["d"] / 2)
            ahead = next((k / 2 for k in range(1, int(FAR * 2)) if self.land.has(goal, door[0] + fx * k / 2, door[1] + fz * k / 2)), None)
            if ahead and not any(self.land.has(shut, door[0] + fx * k / 2, door[1] + fz * k / 2) for k in range(3, int(ahead * 2))):
                line = [[*door], [door[0] + fx * (ahead + 0.6), door[1] + fz * (ahead + 0.6)]]
            else:
                own = self.land.shape(ld.box(*h["lot"]))
                free = self.land.clear(self.land.grown(shut, 0.8), self.land.grown([a & ~b for a, b in zip(yards, own)], 0.5) if h["fence"] else self.land.empty())
                way = self.land.way((door[0] + fx * 1.4, door[1] + fz * 1.4), goal, free)
                if not way:
                    self.said.append(f"К дому {h['id'].rsplit('-', 1)[-1]} дорожка не прошла")
                    continue
                a, b = ([*door], way[0]) if len(way) < 2 else way[-2:]
                run = math.dist(a, b) or 1
                line = [[*door], *way[:-1], [b[0] + (b[0] - a[0]) / run * 0.8, b[1] + (b[1] - a[1]) / run * 0.8]]
            out.append({"id": h["id"], "width": 1.4, "points": rounded(line)})
        return out

    def make_green(self, links: List[Dict[str, Any]]) -> Dict[str, Any]:
        d, s, rule = self.dice["green"], self.size, self.set
        paths = self.land.empty()
        for q in links:
            paths = self.add(paths, self.land.band(q["points"], q["width"] + 0.8))
        walls, lots = self.land.empty(), self.lots()
        for h in self.houses:
            walls = self.add(walls, self.land.shape(ld.box(*box_of_house(h))))
        off = self.add(self.add(self.land.grown(self.street, 0.6), self.land.grown(self.wet, 0.8)), self.add(self.land.grown(self.paved, 0.5), self.add(paths, self.land.grown(walls, 1.6))))
        free = self.land.clear(off)
        if "green" in self.keep:       # what now stands in the way of the rest goes, the rest of it stays
            kept = self.keep["green"]
            stays = lambda rows: [t for t in rows if self.land.has(free, t[0], t[1])]
            return {"parks": self.park, "trees": stays(kept["trees"]), "bushes": stays(kept["bushes"]), "things": self.make_things(paths), "park_ways": kept.get("park_ways") or []}
        ways = self.park_ways()
        for q in ways:
            free = [a & ~b for a, b in zip(free, self.land.band(q["points"], q["width"] + 1))]
        tall = lambda at, low, high: [*at, r2(d.uniform(low, high)), r2(d.uniform(4.5, 9))]
        trees: List[List[float]] = []
        per = lambda rows, each: int(self.land.square(rows) / each)
        grove = [a & b for a, b in zip(free, self.grove)]
        trees += [tall(p, 1.6, 2.8) for p in ld.scatter(self.land, grove, per(grove, 34), 4.2, d)]
        if self.walk:
            beside = [a & b & ~c for a, b, c in zip(free, self.land.grown(self.street, 2.2), lots)]
            trees += [tall(p, 1.4, 2.1) for p in ld.scatter(self.land, beside, per(beside, 60), 9, d, trees)]
        yards = [a & b for a, b in zip(self.land.sheet.inner(free, 1.2), lots)]
        trees += [tall(p, 1.2, 2.4) for p in ld.scatter(self.land, yards, int(len(self.houses) * (1.2 + 1.6 * rule["wild"])), 5.5, d, trees)]
        for w in self.water:
            if w.get("beach"):
                lots = self.add(lots, self.land.shape(w["beach"]))
        wild = [a & ~b & ~c for a, b, c in zip(free, lots, self.grove)]
        woods, seeds = self.land.empty(), self.land.bag(wild)
        for _ in range(int(per(wild, 900) * rule["wild"]) + 1):       # trees grow in groups, a few stand alone
            at = seeds(d)
            if at:
                woods = self.add(woods, self.land.shape(ld.circle(*at, d.uniform(5, 13), 12)))
        woods = [a & b for a, b in zip(wild, woods)]
        trees += [tall(p, 1.5, 3.1) for p in ld.scatter(self.land, woods, per(woods, 26), 3.9, d, trees)]
        trees += [tall(p, 1.5, 3.1) for p in ld.scatter(self.land, wild, int(per(wild, 420) * rule["wild"]), 7, d, trees)]
        low = [a & b for a, b in zip(free, self.add(lots, self.grove))]
        bushes = [[*p, r2(d.uniform(0.45, 0.9))] for p in ld.scatter(self.land, low, int(len(self.houses) * 2.2 + per(grove, 90)), 2.4, d, trees)]
        return {"parks": self.park, "trees": trees, "bushes": bushes, "things": self.make_things(paths), "park_ways": ways}

    def park_ways(self) -> List[Dict[str, Any]]:
        """Paths through a park, from one side to another by its middle."""
        out, d = [], self.dice["green"]
        for p in self.park:
            pts = p["points"]
            mid = [sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)]
            n, start = d.choice((2, 3)), d.randrange(len(pts))
            for k in range(n):
                a, b = (pts[(start + int(len(pts) * (k / n / 2 + t))) % len(pts)] for t in (0, 0.5))
                far = lambda q: [q[0] + (q[0] - mid[0]) * 0.12, q[1] + (q[1] - mid[1]) * 0.12]
                line = ld.smooth([far(a), [mid[0] + d.uniform(-2, 2), mid[1] + d.uniform(-2, 2)], far(b)], 2)
                if not self.land.meets(self.land.band(line, 1.6), self.add(self.wet, self.kept)):
                    out.append({"id": f"{p['id']}-way-{k + 1}", "width": 1.6, "points": rounded(line)})
        return out

    def make_things(self, paths: Rows) -> List[Dict[str, Any]]:
        """A well, benches and lamps."""
        d, out = self.dice["things"], []
        if self.plaza:
            x, z = (sum(p[k] for p in self.plaza["points"]) / len(self.plaza["points"]) for k in (0, 1))
            r = min(math.dist((x, z), p) for p in self.plaza["points"])
            r = min(r, math.sqrt(abs(ld.area_of(self.plaza["points"]))) / 2)
            out.append({"kind": "fountain", "x": r2(x), "z": r2(z), "yaw": 0})
            start = d.uniform(0, 90)
            for k in range(4):
                a = math.radians(start + 90 * k)
                bx, bz = x + math.sin(a) * r * 0.62, z + math.cos(a) * r * 0.62
                out.append({"kind": "bench", "x": r2(bx), "z": r2(bz), "yaw": r2((math.degrees(a) + 180) % 360)})
        step = self.set["lamps"]
        if step:
            off, lamps = self.add(self.add(self.wet, paths), self.lots()), []
            roads = self.land.empty()
            for r in self.roads:
                roads = self.add(roads, self.land.band(r["points"], r["width"] + 0.3))
            for r in self.roads:
                if r["kind"] != "main":
                    continue
                for n, (x, z, ux, uz) in enumerate(along(r["points"], step, step / 2)):
                    side = 1 if n % 2 else -1
                    by = r["width"] / 2 + max(0.5, r["walk"] - 0.35)
                    p = (x - uz * by * side, z + ux * by * side)
                    if self.land.has(self.land.ground, *p) and not self.land.has(off, *p) and not self.land.has(roads, *p) and all(math.dist(p, q) > step * 0.6 for q in lamps):
                        lamps.append(p)
                        out.append({"kind": "lamp", "x": r2(p[0]), "z": r2(p[1]), "yaw": r2(math.degrees(math.atan2(uz * side, -ux * side)) % 360)})
        return out


def box_of_house(h: Dict[str, Any]) -> List[float]:
    w, d = (h["w"], h["d"]) if h["yaw"] % 180 == 0 else (h["d"], h["w"])
    return [h["x"] - w / 2, h["z"] - d / 2, h["x"] + w / 2, h["z"] + d / 2]


def _cross(a, b, c, d) -> bool:
    if len({tuple(a), tuple(b), tuple(c), tuple(d)}) < 4:
        return False
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]) > 0
    return side(a, b, c) != side(a, b, d) and side(c, d, a) != side(c, d, b)


def _thin(points: Line, least: float = 0.6) -> Line:
    """Without the points that lie on the line of their neighbours."""
    out = [points[0]]
    for p, q in zip(points[1:], points[2:]):
        a = out[-1]
        run = math.dist(a, q) or 1
        if abs((q[0] - a[0]) * (p[1] - a[1]) - (q[1] - a[1]) * (p[0] - a[0])) / run > least or math.dist(a, p) > 12:
            out.append(p)
    return [*out, points[-1]]


def lost(plan: Dict[str, Any]) -> List[str]:
    """The houses one cannot walk to from the streets: by the ground of the plan, with a grown person's width."""
    land = Land(plan["size"])
    streets, solid = land.empty(), land.empty()
    join = lambda a, b: [p | q for p, q in zip(a, b)]
    for r in plan["roads"]:
        streets = join(streets, land.band(r["points"], r["width"]))
    if plan["plaza"]:
        streets = join(streets, land.shape(plan["plaza"]["points"]))
    for w in plan["water"]:
        solid = join(solid, land.shape(w["points"]))
    gates = land.empty()
    for q in plan["links"]:
        gates = join(gates, land.band(q["points"], q["width"]))
    for h in plan["houses"]:
        solid = join(solid, land.shape(ld.box(*box_of_house(h))))
        if h["fence"]:
            line = ld.box(*h["lot"])
            solid = join(solid, [a & ~b for a, b in zip(land.band([*line, line[0]], 0.1), gates)])
    for t in plan["trees"]:
        solid = join(solid, land.shape(ld.box(t[0] - 0.3, t[1] - 0.3, t[0] + 0.3, t[1] + 0.3)))
    free = land.clear(land.grown(solid, PASS))
    pieces = land.parts(streets)
    seen = flood(free, pieces[0]) if pieces else land.empty()
    return [h["id"] for h in plan["houses"] if not land.meets(seen, land.grown(land.shape(ld.box(*box_of_house(h))), 1.0))]


def held(plan: Dict[str, Any], parts: Sequence[str]) -> Dict[str, Any]:
    """The parts of a made place that are kept, as ``make`` takes them."""
    return {part: {k: plan[k] for k in ("parks", "trees", "bushes", "park_ways")} if part == "green" else plan[part] for part in parts}


def frame(plan: Dict[str, Any]) -> Dict[str, Any]:
    """The rules a kept part cannot live without."""
    return {"size": plan["size"]}


def make(rules: Dict[str, Any], setting: Dict[str, Any], layout: str, seed: int, keep: Dict[str, Any]) -> Dict[str, Any]:
    return Town(rules, setting, layout, seed, keep).make()


def facts(plan: Dict[str, Any]) -> List[List[str]]:
    run = sum(math.dist(a, b) for r in plan["roads"] for a, b in zip(r["points"], r["points"][1:]))
    return [["Дома", str(len(plan["houses"]))], ["Размер", f"{plan['size']:g} × {plan['size']:g} м"], ["Улицы", f"{round(run)} м"], ["Деревья", str(len(plan["trees"]))]]


def build(plan: Dict[str, Any], setting: Dict[str, Any], scene: Scene) -> None:
    """The settlement as the objects of a map."""
    half = plan["size"] / 2
    scene.polygon("ground", "Ground", "Terrain", ld.box(-half, -half, half, half), LEVELS["ground"], "grass")
    for w in plan["water"]:
        scene.polygon(w["id"], "Water", "Sea" if w["kind"] == "sea" else f"Lake_{w['id'].rsplit('-', 1)[-1]}_Water", w["points"], LEVELS["water"], "water")
        if w.get("beach"):
            scene.polygon("beach", "Shore", "Beach", w["beach"], LEVELS["sand"], "sand")
    n = 0
    for r in plan["roads"]:
        for points, *square in ld.outside(r["points"], plan["plaza"]["points"]) if plan["plaza"] else [(r["points"], False, False)]:
            n += 1
            if r["walk"]:
                scene.road(f"walk-{n}", "Streets", f"Sidewalk_{n}", points, r["width"] + 2 * r["walk"], LEVELS["walk"], "paving", half, square)
            scene.road(f"road-{n}", "Streets", f"Road_{n}", points, r["width"], LEVELS["road"], "asphalt" if setting["walk"] else "earth", half, square)
    if plan["plaza"]:
        scene.polygon("plaza", "Plaza", "Paving", plan["plaza"]["points"], LEVELS["plaza"], "paving")
    for p in plan["parks"]:
        scene.polygon(p["id"], "Park", f"Lawn_{p['id'].rsplit('-', 1)[-1]}", p["points"], LEVELS["lawn"], "lawn")
    for n, q in enumerate(plan["park_ways"], 1):
        scene.road(q["id"], "Park", f"Path_{n}", q["points"], q["width"], LEVELS["path"], "path")
    links = {q["id"]: q for q in plan["links"]}
    for n, h in enumerate(plan["houses"], 1):
        group, x = f"House_{n:02d}", h["lot"]
        scene.polygon(f"{h['id']}-yard", group, "Lawn", ld.box(*x), LEVELS["yard"], "lawn")
        link = links.get(h["id"])
        if link:
            scene.road(f"{h['id']}-path", group, "Path", link["points"], link["width"], LEVELS["path"], "path")
        b = box_of_house(h)
        scene.box(h["id"], group, "Building", b, 0, h["h"], "wall", floors=h["floors"], front=h["yaw"])
        if setting["roof"] == "gable":
            along_x = b[2] - b[0] >= b[3] - b[1]
            scene.box(f"{h['id']}-roof", group, "Roof", [b[0] - 0.4, b[1] - 0.4, b[2] + 0.4, b[3] + 0.4], h["h"], h["h"] + round(0.32 * min(b[2] - b[0], b[3] - b[1]), 2), "roof", kind="roof", ridge="x" if along_x else "z")
        else:
            scene.box(f"{h['id']}-roof", group, "Roof", b, h["h"], h["h"] + 0.4, "roof")
        if h["fence"]:
            for k, side in enumerate(_fence(x, link), 1):
                scene.box(f"{h['id']}-fence-{k}", group, f"Fence_{k}", side, 0, 1.1, "fence")
    for n, t in enumerate(plan["trees"], 1):
        scene.thing(f"tree-{n}", "Trees", f"Tree_{n}", "tree", t[0], t[1], (n * 47) % 360, [2 * t[2], t[3], 2 * t[2]])
    for n, t in enumerate(plan["bushes"], 1):
        scene.thing(f"bush-{n}", "Bushes", f"Bush_{n}", "bush", t[0], t[1], (n * 61) % 360, [2 * t[2], 1.4 * t[2], 2 * t[2]])
    names, count = {"fountain": ("Square", "Fountain", "fountain", [2.6, 1.5, 2.6]), "bench": ("Square", "Bench", "bench", [1.6, 0.85, 0.5]), "lamp": ("Streets_Lamps", "Streetlight", "street_lamp", [0.4, 4.5, 0.4])}, {}
    for t in plan["things"]:
        group, name, kind, size = names[t["kind"]]
        count[kind] = count.get(kind, 0) + 1
        scene.thing(f"{t['kind']}-{count[kind]}", group, f"{name}_{count[kind]}", kind, t["x"], t["z"], t["yaw"], size, LEVELS["plaza"] if group == "Square" else 0)


def _fence(lot: Sequence[float], link: Optional[Dict[str, Any]], thick: float = 0.12) -> List[List[float]]:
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


__all__ = ["LAYOUTS", "NEEDS", "PARTS", "box_of_house", "build", "facts", "frame", "held", "lost", "make"]
