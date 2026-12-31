"""Can everyone get from the street to every house: the check of a whole district (К3, К7).

The ground is walked as one sheet. What stands on it at the height of the body is in the way: walls, fences, bushes, cars,
the things placed by the edits of the map; a gate opens, a tall tree is walked under. A house is reached when the body can
come up to it. Inside a house the walk goes on by its own plan (``check.py``). The marked places of a map (a camp, a lookout)
are looked for as the houses are. A slope too steep to stand on and deep water are in the way too; a ford and a road over water are not.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ...onboarding import world_map as wm
from .check import CROWN, STEEP, STEP, _apart, _far, metres, pace, rect_of, summary
from .passage import Sheet, Wave, length
from .plan import box_of, turned

CELL = 0.12          # a gap is told to within ten centimetres: enough for a gate, and a district is walked in seconds
GATES = {"gate", "gates", "wicket", "калитка", "ворота"}
SURFACES = ("road", "sidewalk", "path", "green", "sand", "lot", "marking")
WORDS = {"platform": "площадка", "fence": "забор", "building": "стена", "tree": "кусты", "vehicle": "машина", "water": "вода", "pole": "столб", "light": "фонарь", "rock": "камень", "prop": "вещь"}
NEAR = 1.2          # so near to its walls a house is reached
SLOPE = 0.27        # steeper is no ramp
FORD = 0.35          # so deep one wades
MOST = 1600          # squares along a side: a big map is walked by bigger ones
Outline = List[List[float]]


def _box(b: Sequence[float]) -> Outline:
    return [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]


def strip(points: Sequence[float], width: float) -> List[Outline]:
    """A road as quads, one for a stretch."""
    out, half = [], width / 2
    for k in range(0, len(points) - 3, 2):
        ax, az, bx, bz = points[k:k + 4]
        run = math.hypot(bx - ax, bz - az) or 1
        nx, nz = -(bz - az) / run * half, (bx - ax) / run * half
        out.append([[ax + nx, az + nz], [bx + nx, bz + nz], [bx - nx, bz - nz], [ax - nx, az - nz]])
    return out


def _shut(tris: Sequence[float], bed: Optional[wm.GroundIndex] = None) -> List[Outline]:
    """The triangles nobody walks over: too steep ones, and with ``bed`` those over deep water."""
    rows = [tris[k:k + 9] for k in range(0, len(tris) - 8, 9)]
    if bed:
        lows = [bed.at((t[0] + t[3] + t[6]) / 3, (t[2] + t[5] + t[8]) / 3) for t in rows]
        deep = [99.0 if low is None else (t[1] + t[4] + t[7]) / 3 - low for t, low in zip(rows, lows)]
        if max(deep, default=0) < 0.06:       # drawn right on the ground, it says nothing of its depth
            deep = [99.0] * len(rows)
        rows = [t for t, d in zip(rows, deep) if d > FORD]
    else:
        most = math.tan(math.radians(STEEP))
        rows = [t for t in rows if max(t[1::3]) - min(t[1::3]) > STEP and _steep(t) > most]
    return [[[t[0], t[2]], [t[3], t[5]], [t[6], t[8]]] for t in rows]


def _steep(t: Sequence[float]) -> float:
    """The rise of a triangle over its run."""
    ux, uy, uz, vx, vy, vz = t[3] - t[0], t[4] - t[1], t[5] - t[2], t[6] - t[0], t[7] - t[1], t[8] - t[2]
    up = abs(uz * vx - ux * vz)
    return math.hypot(uy * vz - uz * vy, ux * vy - uy * vx) / up if up > 1e-9 else math.inf


class District:
    """What stands on the ground and what lies on it, with the edits over the scene."""

    def __init__(self, dump: Dict[str, Any], analysis: Dict[str, Any], edits: Iterable[Dict[str, Any]] = (), things: Iterable[Dict[str, Any]] = (), samples: Optional[Dict[str, Dict[str, Any]]] = None):
        self.edits, self.houses, self.bounds = list(edits), analysis.get("houses") or [], analysis.get("bounds")
        self.ground = wm.GroundIndex(dump, analysis)
        samples = {**(samples or {}), **{str(c.get("id")): c for c in dump.get("catalog") or []}}
        moves = {e["target"]: e for e in self.edits if e["op"] == "move"}
        gone = {e["target"] for e in self.edits if e["op"] == "remove"}
        poses = {str(i.get("id")): i for i in dump.get("instances") or []}
        self.marks = [{"id": str(p["id"]), "name": str(p.get("name") or p["id"]), "at": p["at"]} for p in dump.get("points") or []]
        self.shut: List[Outline] = []       # steep ground and deep water
        self.solid: List[Dict[str, Any]] = []
        self.stairs: Set[str] = set()      # platforms one can go up to
        self.roads: List[Outline] = []
        self.walks: List[Outline] = []
        rows = analysis.get("objects") or []
        bed = wm.GroundIndex(dump, {**analysis, "objects": [v for v in rows if v["layer"] != "water"]}) if any(v["layer"] == "water" for v in rows) else self.ground
        for v in rows:
            obj = dump["objects"][v["i"]]
            ident = next((str(k) for k in (obj.get("id"), obj.get("instance")) if k and (str(k) in moves or str(k) in gone)), None)
            if v["layer"] in (*SURFACES, "water") and ident not in gone and obj.get("tris"):
                self.shut += _shut(obj["tris"], bed if v["layer"] == "water" and ident not in moves else None)
            if ident in gone or v["layer"] in SURFACES or v["layer"] == "water" and obj.get("tris") and ident not in moves:
                if v["layer"] in ("road", "sidewalk", "path") and ident not in gone and obj.get("tris"):
                    t = obj["tris"]
                    (self.roads if v["layer"] == "road" else self.walks).extend([[t[k], t[k + 2]], [t[k + 3], t[k + 5]], [t[k + 6], t[k + 8]]] for k in range(0, len(t) - 8, 9))
                continue
            shapes = [(b[:3] + b[3:], _box([b[0], b[2], b[3], b[5]])) for b in obj.get("islands") or []] or [(obj["bounds"], obj.get("hull") or _box([obj["bounds"][0], obj["bounds"][2], obj["bounds"][3], obj["bounds"][5]]))]
            for b, outline in shapes:
                lift = 0.0
                if ident in moves:
                    e, was = moves[ident], poses.get(ident) or {"pos": [(b[0] + b[3]) / 2, b[1], (b[2] + b[5]) / 2], "yaw": 0}
                    by = e.get("yaw", 0) - (was.get("yaw") or 0)
                    outline = [[e["x"] + p[0], e["z"] + p[1]] for p in (turned(x - was["pos"][0], z - was["pos"][2], by) for x, z in outline)]
                    lift = (self.at(e["x"], e["z"]) - self.at(was["pos"][0], was["pos"][2])) if e.get("ground", True) else e.get("y", was["pos"][1]) - was["pos"][1]
                self._add(v["layer"], f"{obj.get('name') or ''}", outline, b[1] + lift, b[4] + lift, str(obj.get("path") or ""), ident or str(obj.get("id")), "moved" if ident else "")
        for t in things:   # the things of houses are not told by the dump one by one: what the edits moved out into the yard
            self._add("prop", t["name"], rect_of(t["x"], t["z"], t["yaw"], t["size"], t.get("middle") or (0, 0, 0)), t["y"], t["y"] + t["size"][1], "", t["id"], "moved")
        for e in self.edits:
            if e["op"] == "place":
                sample = samples.get(e.get("prefab") or "") or {}
                w, h, d = [v * e.get("scale", 1) for v in e.get("stub") or sample.get("size") or [1, 1, 1]]
                y = self.at(e["x"], e["z"]) if e.get("ground", True) else e.get("y", 0)
                self._add("prop", e.get("name") or sample.get("name") or "Вещь", rect_of(e["x"], e["z"], e.get("yaw", 0), [w, h, d]), y, y + h, "", e["id"], "new")
            elif e["op"] == "road":
                (self.roads if e.get("kind", "road") == "road" else self.walks).extend(strip(e["points"], e.get("width", 6)))
            elif e["op"] == "platform":
                points = [[e["points"][k], e["points"][k + 1]] for k in range(0, len(e["points"]) - 1, 2)]
                y = self.at(sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
                self._add("platform", e.get("name") or "Площадка", points, min(y, e["top"] - e.get("height", 0.4)), e["top"], "", e["id"], "new")
                if self.ramps(e):
                    self.stairs.add(e["id"])

    def ramps(self, platform: Dict[str, Any]) -> List[Dict[str, Any]]:
        points = [[platform["points"][k], platform["points"][k + 1]] for k in range(0, len(platform["points"]) - 1, 2)]
        return [r for r in self.edits if r["op"] == "ramp" and min(_far(points, r["points"][k], r["points"][k + 1]) for k in (0, 2)) < 0.6]

    def at(self, x: float, z: float) -> float:
        return self.ground.at(x, z) or 0.0

    def _add(self, layer: str, name: str, outline: Outline, low: float, high: float, path: str, ident: str, state: str) -> None:
        words = {w.lower() for w in wm.words_of(f"{name} {path.rsplit('/', 2)[-2] if path.count('/') > 1 else ''}")}
        if layer == "fence" and words & GATES or len(outline) < 3:
            return
        box = box_of(outline)
        if (box[2] - box[0]) * (box[3] - box[1]) > wm.MAX_HOUSE_PART:   # one mesh of the kerbs of the whole district: its outline tells of nothing
            return
        x, z = sum(p[0] for p in outline) / len(outline), sum(p[1] for p in outline) / len(outline)
        y = self.at(x, z)
        if layer == "tree" and high - y > CROWN:
            wide = max(0.3, 0.1 * min(max(p[0] for p in outline) - min(p[0] for p in outline), max(p[1] for p in outline) - min(p[1] for p in outline)))
            box = [x - wide / 2, z - wide / 2, x + wide / 2, z + wide / 2]
            outline = _box(box)
        self.solid.append({"layer": layer, "name": name, "outline": outline, "box": box, "low": low - y, "high": high - y, "id": ident, "state": state})


def check_district(district: District, bodies: Sequence[Dict[str, Any]], bounds: Sequence[float], titles: Optional[Dict[str, str]] = None, route: Optional[Dict[str, str]] = None, masks: bool = True, doors: Optional[Dict[str, List[float]]] = None) -> Dict[str, Any]:
    """``route`` - {from, to}: groups of houses and marked places; without them - from the street (from the first mark, where there are marks) to the farthest. ``doors`` - where one enters a house: the way leads there and not to its nearest wall."""
    titles, route = titles or {}, route or {}
    marks = {m["id"]: {"group": m["id"], "box": [m["at"][0], m["at"][2], m["at"][0], m["at"][2]], "mark": True} for m in district.marks}
    titles = {**titles, **{m["id"]: m["name"] for m in district.marks}}
    ahead = {h["group"]: (doors or {}).get(h["group"]) or [(h["box"][0] + h["box"][2]) / 2, (h["box"][1] + h["box"][3]) / 2] for h in (*district.houses, *marks.values())}
    name = lambda h: titles.get(h["group"]) or h["group"]
    sheet = Sheet(bounds, max(CELL, max(bounds[2] - bounds[0], bounds[3] - bounds[1]) / MOST))
    ground = sheet.polygon(_box(bounds))
    streets = sheet.empty()
    for q in district.roads or district.walks:
        sheet.polygon(q, streets)
    over, shut = sheet.empty(), sheet.empty()
    for q in (*district.roads, *district.walks):
        sheet.polygon(q, over)
    for q in district.shut:
        sheet.polygon(q, shut)
    shut = [s & ~o for s, o in zip(shut, over)]
    houses = {h["group"]: h for h in district.houses if h.get("base", 0) - district.at((h["box"][0] + h["box"][2]) / 2, (h["box"][1] + h["box"][3]) / 2) < 1.0} | marks
    usual = next(iter(marks), "")       # everyone is let out here; the way that is asked for may begin elsewhere
    begin = route.get("from") or usual
    around = {g: [n & ~i for n, i in zip(sheet.polygon(_box([h["box"][0] - NEAR, h["box"][1] - NEAR, h["box"][2] + NEAR, h["box"][3] + NEAR])), sheet.polygon(_box(h["box"])))] for g, h in houses.items()}
    for end in ("from", "to"):
        if route.get(end) and route[end] not in houses:
            raise ValueError(f"Места «{route[end]}» на карте нет")
    answer, found = [], {}
    for body in bodies:
        solid, radius = list(shut), body["width"] / 2
        for s in district.solid:
            if s["high"] > STEP and s["low"] < body["height"] and s["id"] not in district.stairs:
                sheet.polygon(s["outline"], solid)
                sheet.line([*s["outline"], s["outline"][0]], solid)
        free = [g & ~o for g, o in zip(sheet.inner(ground, radius), sheet.grown(solid, radius))]
        starts = _starts(sheet, free, streets, around.get(usual))
        wave = Wave({"": (sheet, free)})
        wave.run([("", i, j) for i, j in starts], [])
        lost = [g for g in houses if not any(a & s for a, s in zip(around[g], wave.seen[""]))]
        for g in lost:
            h = houses[g]
            key = ("house-noway", g)
            if key in found:
                found[key]["bodies"].append(body["id"])
                continue
            x, z = (h["box"][0] + h["box"][2]) / 2, (h["box"][1] + h["box"][3]) / 2
            at = sheet.near(wave.seen[""], x, z, 200)
            guilty = _between(district, body, sheet.point(*at), (x, z), h["box"]) if at else []
            origin = "От начала пути" if marks else "От улицы"
            found[key] = {"kind": "house-noway", "sign": "bad", "level": "", "at": [round(x, 2), round(z, 2)], "ref": {"list": "points" if h.get("mark") else "houses", "id": g}, "title": f"{'Сюда не дойти' if h.get('mark') else 'К дому не подойти'}: {name(h)}", "bodies": [body["id"]],
                          "text": "Идти не от чего: начало пути закрыто." if not starts and marks else "Улицы рядом нет: идти не от чего." if not starts else f"{origin} дорогу закрывает {', '.join(guilty)}." if guilty else f"{origin} сюда нет прохода."}
        out = wave
        if begin != usual:
            out = Wave({"": (sheet, free)})
            out.run([("", i, j) for i, j in _starts(sheet, free, streets, around.get(begin))], [])
        reach = {g: at for g, h in houses.items() if (at := sheet.near([a & s for a, s in zip(around[g], out.seen[""])], *ahead[g], 200))}
        goal = route.get("to") or max((g for g in reach if g != begin), key=lambda g: out.step_of("", *reach[g]) or 0, default=None)
        way = out.way("", *reach[goal]) if goal in reach else []
        total = sum(length(p["points"]) for p in way)
        answer.append({"id": body["id"], "name": body["name"], "height": body["height"], "width": body["width"], "speed": pace(body), "percent": int(100 * (len(houses) - len(lost)) / len(houses)) if houses else 100,
                       "rooms": len(houses) - len(lost), "of": len(houses), "lost": lost, "beyond": [],
                       "route": {"to": goal, "length": round(total, 1), "seconds": round(total / pace(body)), "parts": [{"level": "", "points": [[round(x, 2), round(z, 2)] for x, z in p["points"]], "over": None} for p in way]} if way else None,
                       **({"floors": {"": {"seen": sheet.coarse(wave.seen[""]), "lost": sheet.coarse([f & ~s for f, s in zip(free, wave.seen[""])])["rows"]}}} if masks else {})})
    if not houses:
        found["empty"] = {"kind": "empty", "sign": "warn", "level": "", "at": None, "ref": None, "title": "Идти некуда", "text": "На карте нет ни домов, ни отмеченных мест: проверять нечего."}
    rows = sorted([*found.values(), *_edits(district, name)], key=lambda p: (p["sign"] != "bad", p["kind"]))
    return summary(answer, rows)


def _starts(sheet: Sheet, free: List[int], streets: List[int], around: Optional[List[int]]) -> List[Tuple[int, int]]:
    """From the end of the street nearest to the edge of the map; from a house, when a way from it is asked for."""
    rows = [a & f for a, f in zip(around or streets, free)]
    if not any(rows):
        return []
    if around:
        j = next(k for k, r in enumerate(rows) if r)
        return [((rows[j] & -rows[j]).bit_length() - 1, j)]
    ends = []
    for j, row in enumerate(rows):
        if row:
            for i in ((row & -row).bit_length() - 1, row.bit_length() - 1):
                ends.append((min(i, sheet.w - i, j, sheet.h - j), i, j))
    first = min(ends)
    # every street that hangs together with nothing else is a street all the same: one square of each road
    return [(first[1], first[2])] + [(i, j) for _far_, i, j in ends[:: max(1, len(ends) // 200)]]


def _between(district: District, body: Dict[str, Any], a: Tuple[float, float], b: Tuple[float, float], box: Sequence[float]) -> List[str]:
    """What the straight way from the street to a house runs into, by kinds."""
    out: List[str] = []
    low = [min(a[k], b[k]) - 0.3 for k in (0, 1)] + [max(a[k], b[k]) + 0.3 for k in (0, 1)]
    beside = [s for s in district.solid if s["high"] > STEP and s["low"] < body["height"] and s["box"][0] < low[2] and s["box"][2] > low[0] and s["box"][1] < low[3] and s["box"][3] > low[1]]
    for k in range(1, 80):
        x, z = a[0] + (b[0] - a[0]) * k / 80, a[1] + (b[1] - a[1]) * k / 80
        if box[0] <= x <= box[2] and box[1] <= z <= box[3]:
            break
        for s in beside:
            q = s["box"]
            if q[0] - 0.3 < x < q[2] + 0.3 and q[1] - 0.3 < z < q[3] + 0.3 and _far(s["outline"], x, z) < 0.3:
                word = f"«{s['name']}»" if s["state"] and s["layer"] == "prop" else WORDS.get(s["layer"], "вещь")
                if word not in out:
                    out.append(word)
    return out[:3]


def _edits(district: District, name) -> List[Dict[str, Any]]:
    """What the edits of the map themselves have put wrong."""
    out = []
    place = lambda e, x, z: {"level": "", "at": [round(x, 2), round(z, 2)], "ref": {"list": "edits", "id": e}, "sign": "warn"}
    built = [(h, _box([h["box"][0] + 0.6, h["box"][1] + 0.6, h["box"][2] - 0.6, h["box"][3] - 0.6])) for h in district.houses if min(h["box"][2] - h["box"][0], h["box"][3] - h["box"][1]) > 1.5]
    walls = [s for s in district.solid if s["layer"] in ("building", "prop") and not s["state"] and s["high"] > STEP and s["low"] < 1.5 and (s["layer"] == "building" or (s["box"][2] - s["box"][0]) * (s["box"][3] - s["box"][1]) > 12)]
    for e in district.edits:
        if e["op"] == "road":
            for quad in strip(e["points"], e.get("width", 6)):
                hit = next((h for h, box in built if _apart(quad, box) > 0.3 and any(_apart(quad, w["outline"]) > 0.3 for w in walls)), None)
                if hit:
                    out.append({**place(e["id"], (quad[0][0] + quad[2][0]) / 2, (quad[0][1] + quad[2][1]) / 2), "kind": "road-house", "sign": "bad", "title": "Дорога идёт через дом", "text": f"Полотно задевает «{name(hit)}»."})
                    break
        elif e["op"] == "ramp":
            run = math.hypot(e["points"][2] - e["points"][0], e["points"][3] - e["points"][1])
            if run and abs(e["y_to"] - e["y_from"]) / run > SLOPE:
                out.append({**place(e["id"], e["points"][0], e["points"][1]), "kind": "ramp", "title": "Пандус слишком крутой", "text": f"На {metres(run)} он поднимается на {metres(abs(e['y_to'] - e['y_from']))}: нужно не короче {metres(abs(e['y_to'] - e['y_from']) / SLOPE)}."})
        elif e["op"] == "platform":
            pts = [(e["points"][k], e["points"][k + 1]) for k in range(0, len(e["points"]), 2)]
            x, z = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
            rise = e["top"] - min(district.at(*p) for p in pts)
            if rise > STEP and e["id"] not in district.stairs:
                out.append({**place(e["id"], x, z), "kind": "platform", "title": "Площадка без подъёма", "text": f"Она выше земли на {metres(rise)}, а пандуса или ступеней к ней нет."})
    mine = [s for s in district.solid if s["state"]]
    for s in mine:
        for o in district.solid:
            if o is s or "platform" in (s["layer"], o["layer"]) or o["layer"] in ("tree", "light") or o["state"] and o["id"] <= s["id"] or o["id"] == s["id"]:
                continue
            if min(s["high"], o["high"]) - max(s["low"], o["low"]) > 0.1 and s["box"][0] < o["box"][2] and o["box"][0] < s["box"][2] and s["box"][1] < o["box"][3] and o["box"][1] < s["box"][3] and _apart(s["outline"], o["outline"]) > 0.1:
                x, z = s["outline"][0]
                out.append({**place(s["id"], x, z), "kind": "overlap", "title": f"Стоят друг в друге: {s['name']}", "text": f"«{s['name']}» задевает {'дом' if o['layer'] == 'building' else WORDS.get(o['layer'], 'вещь') if not o['state'] else '«' + o['name'] + '»'}.", "things": [s["id"]]})
                break
    return out


__all__ = ["District", "check_district", "strip"]
