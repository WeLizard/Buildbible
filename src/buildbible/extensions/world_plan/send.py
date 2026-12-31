"""From the plan to the engine (V-146, К8): what has not gone there yet, what the person sends and what the engine has answered.

A request holds everything the plan asks for - the edits of the person, and what is built from the plan itself: the ground and the
houses of a made map, the walls and floors of a house that was drawn here. What the person has not ticked goes in as it stands in the
engine now. Every edit has a print (``sha``) of what it asks for; the scene remembers the prints of what stands in it, and the adapter
touches only what has another one, and takes away only what ``gone`` names. So a thing moved by hand in the engine stays there.

``world/<map>/send/``: ``request.json`` - what was asked last, ``before.json`` - what stood in the engine before that, ``older.json`` -
before the sending that came earlier, ``standing.json`` - what stands in the scene, by the word of the engine: it alone tells what is
there, the other three only what its prints mean. ``<request>.taken`` - whoever makes it first has the request: the engine that does it
or the Studio that withdraws it. The engine answers with ``world/<map>/apply_report.json``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from ...onboarding import world_map as wm
from . import plan as pl
from .check import standing
from .solid import solids

FORMAT, ENGINE_FORMAT = "buildbible.world-send", "buildbible.world-engine"
FOLDER, REQUEST, BEFORE, OLDER, STANDING, STUDIO = "send", "request.json", "before.json", "older.json", "standing.json", "studio.json"
ADAPTER = 2                  # the version of the adapter this file speaks to (``Version`` in BuildBibleWorld.cs)
ALIVE = 25                   # seconds: an open engine tells of itself every few of them
GIVEN_UP = 600               # seconds: an engine that has taken a request and is silent so long has been closed over it
SAME = ("op", "target", "prefab", "stub", "x", "y", "z", "yaw", "ground", "scale", "centre", "points", "width", "lift", "kind", "top", "y_from", "y_to", "material_from")
PAINT = {"grass": "#5f8a4a", "lawn": "#6f9c55", "leaf": "#4b7a3f", "water": "#3f7fa6", "sand": "#d8c48e", "paving": "#a9a69d", "asphalt": "#54585c", "earth": "#8a7152", "path": "#b39b74", "stone": "#8d8b86",
         "wall": "#d9d2c3", "roof": "#9a5a47", "fence": "#8b6b4a", "floor": "#b59a78", "step": "#a58b6b", "rail": "#6f5a45", "ceiling": "#e6e2d9"}
KINDS = {"wall": "Стены", "floor": "Полы", "step": "Ступени", "rail": "Перила", "ceiling": "Потолки"}
Edit = Dict[str, Any]


class Part(NamedTuple):
    """What the plan builds itself: the made map as a whole, or the inside of one house."""
    title: str
    count: int
    edits: List[Edit]

    @property
    def sha(self) -> str:
        return pl.sha_of(self.edits)


class Now(NamedTuple):
    """The plan of a map as it is: its edits and what is built from it."""
    made: bool
    dump: Dict[str, Any]
    edits: List[Edit]
    parts: Dict[str, Part]
    houses: List[Dict[str, Any]]            # {house, title, plan, measured, changed}
    heights: Dict[str, float]               # of what stands on a floor the engine has no collider for
    boxes: Dict[str, List[Edit]]            # the outside of a made house that has an inside of its own: it stands in for the walls until they go


class Game(NamedTuple):
    """What the engine has of it: the list it was given, and the edits and the parts of the plan this list was made of."""
    flat: List[Edit]
    edits: List[Edit]
    parts: Dict[str, Dict[str, Any]]
    names: Dict[str, str] = {}
    hands: FrozenSet[str] = frozenset()     # what a person has moved there by hand since


# ---- files ------------------------------------------------------------------------------------------------------

def _file(companion: Path, map_id: str, name: str) -> Path:
    return wm.map_dir(companion, map_id) / FOLDER / name


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    wm.atomic_write_file_cas(path, json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")


def _read(companion: Path, map_id: str, name: str) -> Dict[str, Any]:
    return wm._read_json(_file(companion, map_id, name)) or {}


def _game(doc: Dict[str, Any]) -> Game:
    said = doc.get("plan") or {}
    return Game(doc.get("edits") or [], said.get("edits") or [], said.get("parts") or {}, doc.get("names") or {})


def _signed(e: Edit) -> Edit:
    return {**e, "sha": pl.sha_of({k: v for k, v in e.items() if k not in ("sha", "again")})[:12]}


def _own(e: Edit) -> str:
    """The number under which the engine has what an edit is about: a thing of a made map is built by the map itself."""
    target = str(e.get("target") or "")
    return target.replace("made:", "made.", 1) if target.startswith("made:") else str(e["id"])


# ---- what the plan builds itself --------------------------------------------------------------------------------

def _r(values: Iterable[float]) -> List[float]:
    return [round(v, 3) for v in values]


def _mesh(ident: str, name: str, group: str, at: Sequence[float], colour: str, part: str, tris: Sequence[float] = (), boxes: Sequence[float] = (), solid: bool = True) -> Edit:
    """A mesh about its own middle: triangles by three corners, or boxes by the middle, the size and the turn."""
    out: Edit = {"id": ident, "op": "mesh", "name": name, "group": group, "part": part, "colour": PAINT.get(colour, colour or "#b9b9b9"), "x": at[0], "y": at[1], "z": at[2], "yaw": 0, "ground": False}
    if tris:
        out["tris"] = _r(v - at[k % 3] for k, v in enumerate(tris))
    if boxes:
        out["boxes"] = _r(v - at[k % 7] if k % 7 < 3 else v for k, v in enumerate(boxes))
    if not solid:
        out["pass"] = True
    return out


def _gable(b: Sequence[float], ridge: str) -> List[float]:
    """A roof with two slopes over a box, every side looking out."""
    x0, y0, z0, x1, y1, z1 = b
    mx, mz = (x0 + x1) / 2, (z0 + z1) / 2
    p, q = ((x0, y1, mz), (x1, y1, mz)) if ridge == "x" else ((mx, y1, z0), (mx, y1, z1))
    a, c, d, e = (x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)
    faces = [(a, c, d), (a, d, e)] + ([(a, c, q), (a, q, p), (e, d, q), (e, q, p), (a, e, p), (c, d, q)] if ridge == "x" else [(a, e, q), (a, q, p), (c, d, q), (c, q, p), (a, c, p), (e, d, q)])
    middle, out = (mx, y0 + (y1 - y0) / 3, mz), []
    for f in faces:
        u, v = [f[1][k] - f[0][k] for k in range(3)], [f[2][k] - f[0][k] for k in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        away = [sum(p[k] for p in f) / 3 - middle[k] for k in range(3)]
        out += [v for p in (f if sum(i * j for i, j in zip(n, away)) > 0 else (f[0], f[2], f[1])) for v in p]
    return out


def _built(obj: Dict[str, Any], part: str) -> Optional[Edit]:
    """An object of a made map as the engine is told to build it."""
    make, b, ident = obj.get("make") or {}, obj["bounds"], str(obj["id"]).replace("made:", "made.", 1)
    group, colour, at = str(obj.get("path") or "").split("/")[1:2], (obj.get("material") or [""])[0], obj["pos"]
    name, where = str(obj.get("name") or ident).split("__")[-1], group[0] if group else ""
    if make.get("kind") == "flat":
        return _mesh(ident, name, where, at, colour, part, tris=obj.get("tris") or [], solid=colour != "water")
    if make.get("kind") == "roof":
        return _mesh(ident, name, where, at, colour, part, tris=_gable(b, make.get("ridge") or "x"))
    if make.get("kind") == "box":
        return _mesh(ident, name, where, at, colour, part, boxes=[(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2, b[3] - b[0], b[4] - b[1], b[5] - b[2], 0])
    if make.get("kind") != "thing":
        return None
    (w, h, d), yaw = make["size"], make.get("yaw") or 0
    if make.get("prefab"):
        return {"id": ident, "op": "place", "name": name, "group": where, "part": part, "prefab": make["prefab"], "size": [w, h, d], "centre": True, "x": at[0], "y": at[1], "z": at[2], "yaw": yaw, "ground": False}
    if make.get("what") in ("tree", "bush"):         # a crown on a stem says more than a box
        low = h * 0.35 if make["what"] == "tree" else 0
        crown = [at[0], at[1] + (low + h) / 2, at[2], w * 0.8, h - low, d * 0.8]
        rows = [*crown, 0, crown[0], crown[1] - (h - low) * 0.12, crown[2], w * 0.86, (h - low) * 0.6, d * 0.86, 45]
        rows += [at[0], at[1] + low / 2, at[2], 0.3, low, 0.3, 0] if low else []
        return dict(_mesh(ident, name, where, at, "leaf", part, boxes=rows), yaw=yaw)
    return {"id": ident, "op": "place", "name": name, "group": where, "part": part, "stub": [w, h, d], "x": at[0], "y": at[1], "z": at[2], "yaw": yaw, "ground": False}


def _inside(house: str, title: str, plan: Dict[str, Any]) -> Optional[Part]:
    """The walls, floors and stairs of a house: one mesh of a kind for each floor, things are not among them."""
    rows: Dict[Tuple[str, str], List[float]] = {}
    for s in solids(plan, things=False):
        rows.setdefault((s.get("level") or "", s["kind"]), []).extend([*s["at"], *s["size"], s["yaw"]])
    if not rows:
        return None
    xs, zs = [v for r in rows.values() for v in r[0::7]], [v for r in rows.values() for v in r[2::7]]
    at, levels, part = _r([(min(xs) + max(xs)) / 2, 0, (min(zs) + max(zs)) / 2]), {v["id"]: v.get("name") or v["id"] for v in plan["levels"]}, f"in:{house}"
    return Part(f"{title}: стены, полы и лестницы", len(rows), [_mesh(f"in.{house}.{level}.{kind}", f"{levels.get(level, level)} · {KINDS.get(kind, kind)}", house, at, kind, part, boxes=r) for (level, kind), r in rows.items()])


def now(product: Optional[Path], companion: Path, map_id: str, edits: Optional[List[Edit]] = None, drawn: Tuple[str, Any] = ("", None)) -> Now:
    """The plan as it stands: ``edits`` - of the page, when they are not saved yet, ``drawn`` - a house and the changes of its walls and rooms."""
    folder = wm.map_dir(companion, map_id)
    if not (folder / wm.DUMP).is_file():
        raise wm.WorldError("У карты нет выгрузки сцены: отправлять некуда")
    dump = wm.read_dump(folder / wm.DUMP)
    made, own = (dump.get("source") or {}).get("kind") == "made", wm.read_edits(companion, map_id)[0].get("edits") or []
    edits = own if edits is None else wm.check_edits({"edits": edits})["edits"]
    houses, parts, heights, boxes = [], {}, {}, {}
    samples = {str(c.get("id")): c for c in dump.get("catalog") or []}
    for h in pl.houses(product, companion, map_id):
        if h.get("error"):
            continue
        plan = pl.full(product, companion, map_id, h["house"])
        if drawn[0] == h["house"] and drawn[1] is not None:
            fresh = pl.check_changes(drawn[1])
            plan, h = {**pl.merged(pl.opened(product, companion, map_id, h["house"])["plan"], fresh), "house": plan["house"], "title": plan["title"]}, {**h, "changed": sum(len(v) for v in fresh.values())}
        houses.append({**{k: h[k] for k in ("house", "title", "measured", "changed")}, "plan": plan})
        if h["measured"]:            # the project builds this house itself
            continue
        part = _inside(h["house"], h["title"], plan)
        if part:
            parts[f"in:{h['house']}"] = part
        heights.update({t["id"]: round(t["y"], 3) for t in standing(plan, edits, samples) if t["state"] == "new"})
    if made:
        full, rows = {h["house"] for h in houses if f"in:{h['house']}" in parts}, []
        for o in dump["objects"]:
            row, make, home = _built(o, "map"), o.get("make") or {}, str(o.get("path") or "").split("/")[1:2]
            if row and make.get("kind") == "box" and "floors" in make and home and home[0] in full:
                boxes.setdefault(home[0], []).append({**row, "of": home[0]})
            elif row:
                rows.append(row)
        parts = {"map": Part(f"Карта «{(dump.get('source') or {}).get('name') or map_id}» целиком", len(rows), rows), **parts}
    return Now(made, dump, edits, parts, houses, heights, boxes)


def _flat(edits: Iterable[Edit], plan: Now, built: List[Edit]) -> List[Edit]:
    """The list for the engine: what is built with the edits of the person done to it, and the rest of these edits.
    A map that stays in the engine as it was has its edits in it already."""
    rows, out = {e["id"]: dict(e) for e in built}, []
    of = {str(o.get("id")): (o.get("material") or [""])[0] for o in plan.dump["objects"]} if plan.made else {}
    for e in edits:
        mine = _own(e) if e.get("target") else ""
        if mine in rows:
            if e["op"] == "remove":
                del rows[mine]
            else:
                ground = (e.get("ground_y") or [None])[0]
                rows[mine].update(x=e["x"], z=e["z"], yaw=e.get("yaw", 0), y=e["y"] if not e.get("ground", True) else rows[mine]["y"] if ground is None else ground)
            continue
        if mine.startswith("made.") and not any(r.get("part") == "map" for r in rows.values()):
            continue
        e = {k: v for k, v in e.items() if k != "note"}
        if e["op"] == "place" and (e["id"] in plan.heights or plan.made and e.get("ground", True)):
            e.update(ground=False, y=plan.heights.get(e["id"], (e.get("ground_y") or [0])[0]))
        if plan.made and e["op"] in ("road", "platform", "ramp"):       # there is no thing in the engine to take the material of
            usual = {"road": "asphalt", "path": "path"}.get(e.get("kind") or "road", "paving") if e["op"] == "road" else "paving"
            e["colour"] = PAINT.get(of.get(str(e.pop("material_from", "")), ""), PAINT[usual])
        out.append(e)
    return [*rows.values(), *out]


# ---- what the engine has ------------------------------------------------------------------------------------------

def game(companion: Path, map_id: str) -> Game:
    """What of the plan stands in the engine now, by the word of the scene itself."""
    stands = {str(r["id"]): r for r in _read(companion, map_id, STANDING).get("applied") or []}
    flat, edits, parts, torn, names = {}, {}, {}, {}, {}
    for name in (REQUEST, BEFORE, OLDER):
        doc = _game(_read(companion, map_id, name))
        had = {e["id"]: e for e in doc.flat}
        here = {i for i, e in had.items() if i in stands and stands[i].get("sha") == e.get("sha")}
        flat.update({i: had[i] for i in had if i in here and i not in flat})
        names.update({k: v for k, v in doc.names.items() if k not in names})
        for ident, part in doc.parts.items():
            own = [i for i, e in had.items() if e.get("part") == ident]
            if own and all(i in here for i in own):
                parts.setdefault(ident, part)
            elif any(i in stands for i in own):
                torn.setdefault(ident, {**part, "sha": ""})             # some of it has not come out, or has been deleted there
        for e in doc.edits:
            mine = _own(e)
            if mine in here or e["op"] == "remove" and mine.startswith("made.") and mine not in had and mine not in stands and any(i in here for i, x in had.items() if x.get("part") == "map"):
                edits.setdefault(e["id"], e)
    for ident, r in stands.items():
        if ident not in flat:                                           # it was put there and nobody remembers by what
            flat[ident] = {"id": ident, "op": "keep", "sha": r.get("sha") or ""}
            if not ident.startswith(("made.", "in.")):
                edits.setdefault(ident, {"id": ident, "op": "keep"})
    return Game(list(flat.values()), list(edits.values()), {**torn, **parts}, names, frozenset(i for i, r in stands.items() if r.get("hand")))


def engine(product: Optional[Path], companion: Path) -> Dict[str, Any]:
    """The open editor of the engine, by the word it leaves in the folder every few seconds; ``{}`` - there is none."""
    said = wm._read_json(wm.world_root(companion) / "engine.json") or {}
    if said.get("format") != ENGINE_FORMAT or not product:
        return {}
    try:
        age = time.time() - float(said.get("at") or 0)
        mine = Path(str(said.get("project") or "?")).resolve().is_relative_to(product.resolve())
    except (OSError, ValueError, TypeError):
        return {}
    if not mine:
        return {}
    return {"open": -5 < age < ALIVE, "old": int(said.get("adapter") or 1) < ADAPTER, **{k: said.get(k) for k in ("unity", "scene", "map", "why", "project")}}


# ---- what is to be sent -------------------------------------------------------------------------------------------

def _same(a: Edit, b: Edit) -> bool:
    usual = {"yaw": 0, "scale": 1, "ground": True, "kind": "road"}
    return all((a.get(k) if a.get(k) is not None else usual.get(k)) == (b.get(k) if b.get(k) is not None else usual.get(k)) for k in SAME)


def _metres(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " м"


class _Teller:
    """Says about an edit what it is and where: by the names of the scene and of the rooms."""

    def __init__(self, plan: Now, known: Dict[str, str]):
        self.plan, self.known = plan, known
        self.names = {str(o.get("id")): str(o.get("name") or "").split("__")[-1] for o in [*plan.dump["objects"], *(plan.dump.get("instances") or [])]}
        self.poses = {str(o.get("id")): o["pos"] for o in [*plan.dump["objects"], *(plan.dump.get("instances") or [])] if o.get("pos")}
        for h in plan.houses:
            for o in h["plan"]["objects"]:
                self.names[o["id"]], self.poses[o["id"]] = o["name"], [o["x"], o["y"], o["z"]]
        self.samples = {str(c.get("id")): c.get("name") for h in [plan.dump, *(h["plan"] for h in plan.houses)] for c in h.get("catalog") or []}
        self.boxes = [(h, pl.box_of(p for a in h["plan"]["areas"] for p in a["polygon"])) for h in plan.houses if h["plan"]["areas"]]

    def where(self, x: float, z: float, y: Optional[float]) -> Dict[str, str]:
        for h, b in self.boxes:
            if not (b[0] <= x <= b[2] and b[1] <= z <= b[3]):
                continue
            levels = {v["id"]: v for v in h["plan"]["levels"] if v.get("walls")}
            rooms = [a for a in h["plan"]["areas"] if a["level"] in levels and pl.contains(a["polygon"], x, z)]
            floor = lambda a: a["y"] if a.get("y") is not None else levels[a["level"]].get("y") or 0
            under = [a for a in rooms if y is None or floor(a) <= y + 0.3]
            if under:
                best = max(under, key=floor) if y is not None else min(under, key=floor)
                return {"house": h["house"], "level": best["level"], "place": best["name"]}
        return {"house": "", "level": "", "place": ""}

    def row(self, e: Edit, group: str, state: str, was: Optional[Edit] = None) -> Dict[str, Any]:
        op, home, ids = e["op"], self.poses.get(e.get("target") or ""), {"road": {"road": "Дорога", "sidewalk": "Тротуар", "path": "Дорожка"}.get(e.get("kind") or "road", "Дорога"), "platform": "Площадка", "ramp": "Пандус"}
        name = (e.get("name") or self.samples.get(e.get("prefab") or "") if op == "place" else self.names.get(e.get("target") or "") if op in ("move", "remove") else ids.get(op)) or self.known.get(e["id"])
        at = home if op in ("remove", "keep") else [e["points"][0], None, e["points"][1]] if e.get("points") else [e["x"], e.get("y") if not e.get("ground", True) else self.plan.heights.get(e["id"], home[1] if home else None), e["z"]]
        spot = self.where(at[0], at[2], at[1]) if at else {"house": "", "level": "", "place": ""}
        old = was is not None and was["op"] == "keep"
        was = None if old else was
        start = [was["x"], was["z"]] if was and was.get("x") is not None else [home[0], home[2]] if op == "move" and home else None
        far = math.dist(start, (e["x"], e["z"])) if start and e.get("x") is not None else None
        words = {"new": {"place": "встанет" if not e.get("stub") else "встанет заглушка: модели ещё нет", "move": f"сдвинется на {_metres(far or 0)}" if (far or 0) >= 0.01 else "повернётся", "remove": "уйдёт из сцены"}.get(op, "появится"),
                 "changed": "в игре стоит прежняя: встанет, как на плане" if old else f"сдвинется на {_metres(far)}" if far and far >= 0.01 else "изменится",
                 "hand": "в Unity передвинута руками: отметь, чтобы вернуть, как на плане", "back": {"place": "уйдёт: на плане её больше нет", "move": "вернётся на прежнее место", "remove": "вернётся в сцену"}.get(op, "уйдёт: на плане её больше нет")}[state]
        return {"id": e["id"], "group": group, "state": state, "title": str(name or e.get("target") or op), "note": words, **spot, "far": round(far, 2) if far is not None and state != "hand" else None, "edit": e if op != "keep" else None, "was": was}


def rows(plan: Now, have: Game) -> List[Dict[str, Any]]:
    """What differs between the plan and the engine, one by one."""
    out, teller, was = [], _Teller(plan, have.names), {e["id"]: e for e in have.edits}
    for ident, part in plan.parts.items():
        old = have.parts.get(ident)
        if old and old["sha"] == part.sha:
            continue
        house = ident[3:] if ident.startswith("in:") else ""
        title = part.title
        out.append({"id": ident, "group": "moved" if old else "added", "state": "changed" if old else "new", "title": title, "note": ("изменится" if old else "встанет") + (f": предметов {part.count}" if ident == "map" else ""),
                    "house": house, "level": "", "place": "", "far": None, "edit": None, "was": None, "sha": part.sha})
    for ident, old in have.parts.items():
        if ident not in plan.parts:
            out.append({"id": ident, "group": "removed", "state": "back", "title": old["title"], "note": "уйдёт: на плане этого больше нет", "house": "", "level": "", "place": "", "far": None, "edit": None, "was": None})
    for e in plan.edits:
        old = was.pop(e["id"], None)
        if old and old["op"] == e["op"] and _same(e, old):
            if _own(e) in have.hands:
                out.append(teller.row(e, "moved", "hand"))
            continue
        out.append(teller.row(e, "moved" if old else {"move": "moved", "remove": "removed"}.get(e["op"], "added"), "changed" if old else "new", old))
    for old in was.values():
        out.append(teller.row(old, {"move": "moved", "remove": "added"}.get(old["op"], "removed"), "back"))
    return out


def print_of(list_: List[Dict[str, Any]]) -> str:
    """The print of a list the person looks at: what is sent must be what was seen."""
    return pl.sha_of([[r["id"], r["state"], {k: r["edit"].get(k) for k in SAME if k != "material_from"} if r["edit"] else r.get("sha")] for r in list_])


def _report(asked: Dict[str, Any], before: Dict[str, Any], said: Dict[str, Any], plan: Now, have: Game) -> Optional[Dict[str, Any]]:
    """The answer of the engine in the words of the plan: the parts as one, the edits by their names."""
    if not said:
        return None
    docs, teller = [_game(asked), _game(before)], _Teller(plan, have.names)
    built, known, parts = {}, {e["id"]: e for e in plan.edits}, {}
    for doc in reversed(docs):
        built.update({e["id"]: e for e in doc.flat if e.get("part")})
        known.update({e["id"]: e for e in doc.edits})
        parts.update(doc.parts)
    out, sums = [], {}
    for r in said.get("results") or []:
        bad, e, words = r.get("status") == "failed", known.get(r["id"]), str(r.get("message") or "")
        own = built.get(r["id"])
        if own:
            row = sums.setdefault(own["part"], {"id": own["part"], "title": (parts.get(own["part"]) or {}).get("title") or own["part"], "good": 0, "bad": 0, "message": ""})
            row["bad" if bad else "good"] += 1
            if bad and not row["message"]:
                row["message"] = f"{own.get('name') or r['id']}: {words}"
            continue
        out.append({"id": r["id"], "title": (teller.row(e, "", "new")["title"] if e else have.names.get(r["id"])) or r["id"], "ok": not bad, "message": words})
    for s in sums.values():
        whole = s["good"] >= (parts.get(s["id"]) or {}).get("count", 0)
        out.insert(0, {"id": s["id"], "title": s["title"], "ok": not s["bad"], "message": s["message"] if s["bad"] else f"предметов {s['good']}" if whole and s["id"] == "map" else "" if whole else f"изменено предметов: {s['good']}"})
    return {"at": said.get("applied_at"), "scene": said.get("scene"), "saved": bool(said.get("saved")), "mine": said.get("request") == asked.get("id"), "dirty": bool(said.get("dirty_before")), "error": str(said.get("error") or ""),
            "good": sum(r["ok"] for r in out), "bad": sum(not r["ok"] for r in out), "results": out}


def _waits(companion: Path, map_id: str, asked: Dict[str, Any]) -> bool:
    return bool(asked) and not asked.get("done") and (wm._read_json(wm.map_dir(companion, map_id) / wm.REPORT) or {}).get("request") != asked["id"]


def _taken(companion: Path, map_id: str, ident: str) -> str:
    """Who has the request: ``engine`` - it is being done, ``lost`` - the engine took it and has given it up, ``studio`` - it was withdrawn."""
    path = _file(companion, map_id, f"{ident}.taken")
    if not path.is_file():
        return ""
    said = wm._read_json(path) or {}
    if said.get("by") == "studio":
        return "studio"
    at, alive = float(said.get("at") or path.stat().st_mtime), float((wm._read_json(wm.world_root(companion) / "engine.json") or {}).get("at") or 0)
    return "lost" if alive > at + 1 or time.time() - at > GIVEN_UP else "engine"        # it tells of itself again only after it has answered


def look(product: Optional[Path], companion: Path, map_id: str) -> Dict[str, Any]:
    """The short word for a page that waits: whether the engine is open, has answered and has its scene as it was."""
    asked, said, stands = _read(companion, map_id, REQUEST), wm._read_json(wm.map_dir(companion, map_id) / wm.REPORT) or {}, _file(companion, map_id, STANDING)
    waits = _waits(companion, map_id, asked)
    return {"engine": engine(product, companion), "request": asked.get("id") or "", "waiting": waits, "taken": _taken(companion, map_id, asked["id"]) if waits else "", "answer": f"{said.get('request') or ''} {said.get('applied_at') or ''}".strip(),
            "scene": str(stands.stat().st_mtime_ns) if stands.is_file() else ""}


def state(product: Optional[Path], companion: Path, map_id: str, edits: Optional[List[Edit]] = None, drawn: Tuple[str, Any] = ("", None)) -> Dict[str, Any]:
    """Everything «Отправка в игру» shows."""
    plan = now(product, companion, map_id, edits, drawn)
    have, asked, before = game(companion, map_id), _read(companion, map_id, REQUEST), _read(companion, map_id, BEFORE)
    if product:
        told = {"format": "buildbible.world-studio", "product": product.resolve().as_posix()}      # the engine of another project does not take what is not its own
        if wm._read_json(wm.world_root(companion) / STUDIO) != told:
            _write(wm.world_root(companion) / STUDIO, told)
    said = wm._read_json(wm.map_dir(companion, map_id) / wm.REPORT) or {}
    list_ = rows(plan, have)
    return {**look(product, companion, map_id), "made": plan.made, "rows": list_, "seen": print_of(list_), "standing": len(have.edits) + len(have.parts), "unsaved": bool(_read(companion, map_id, STANDING).get("unsaved")),
            "moved_there": sum(i.startswith("made.") for i in have.hands), "game": {"edits": [e for e in have.edits if e["op"] != "keep"], "parts": list(have.parts)},
            "report": _report(asked, before, said, plan, have), "back": bool(before and asked), "asked": {k: asked.get(k) for k in ("at", "who")} if asked else None,
            "alone": [{"house": h["house"], "title": h["title"], "changed": h["changed"]} for h in plan.houses if h["measured"] and h["changed"]], "exported_at": (plan.dump.get("source") or {}).get("exported_at"), "folder": str(wm.world_root(companion))}


# ---- sending ------------------------------------------------------------------------------------------------------

def _withdraw(companion: Path, map_id: str, asked: Dict[str, Any]) -> None:
    """The request is taken from under the engine, unless the engine has it already."""
    try:
        with open(_file(companion, map_id, f"{asked['id']}.taken"), "x", encoding="utf-8") as f:
            f.write(json.dumps({"by": "studio", "at": int(time.time())}))
    except FileExistsError:
        if _taken(companion, map_id, asked["id"]) == "engine":
            raise wm.EditsConflict("Unity прямо сейчас принимает прошлую отправку: дождись ответа") from None


def _ask(companion: Path, map_id: str, plan: Now, have: Game, want: Game, who: str, product: Optional[Path], **more: Any) -> Dict[str, Any]:
    """The request is written after what it may be taken back to."""
    ident, was, folder = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6], _read(companion, map_id, REQUEST), _file(companion, map_id, "")
    if _waits(companion, map_id, was):
        _withdraw(companion, map_id, was)           # and what it might have been taken back to is still true
    elif _file(companion, map_id, BEFORE).is_file():
        os.replace(_file(companion, map_id, BEFORE), _file(companion, map_id, OLDER))
    teller = _Teller(plan, have.names)
    names = {e["id"]: teller.row(e, "", "new")["title"] for e in [*want.edits, *have.edits]}
    _write(_file(companion, map_id, BEFORE), {"of": ident, "edits": have.flat, "plan": {"edits": have.edits, "parts": have.parts}, "names": names})
    left = {e["id"] for e in want.flat}
    _write(_file(companion, map_id, REQUEST), {"format": FORMAT, "version": 1, "id": ident, "at": wm.now(), "time": round(time.time()), "who": who, "map": map_id, "title": (plan.dump.get("source") or {}).get("name") or map_id, "made": plan.made,
                                               "product": product.resolve().as_posix() if product else "", "edits": want.flat, "gone": [e["id"] for e in have.flat if e["id"] not in left], "plan": {"edits": want.edits, "parts": want.parts}, "names": names, **more})
    for old in folder.glob("*.taken"):
        if old.stem != ident:
            old.unlink(missing_ok=True)
    return {"request": ident, "edits": len(want.edits), "parts": len(want.parts)}


def send(product: Optional[Path], companion: Path, map_id: str, ids: Any, seen: Any, who: str, again: bool = False) -> Dict[str, Any]:
    """What is ticked goes to the engine; the rest stays there as it is. ``seen`` - the print of the list the person has looked at,
    ``again`` - everything is put anew, even what stands there as it should."""
    if not isinstance(ids, list) or not (ids or again) or not all(isinstance(i, str) for i in ids):
        raise ValueError("Отметь хотя бы одну правку")
    plan, have = now(product, companion, map_id), game(companion, map_id)
    list_ = rows(plan, have)
    waiting, chosen = {r["id"]: r for r in list_}, {r["id"] for r in list_} if again else set(ids)
    if chosen - set(waiting) or seen is not None and seen != print_of(list_):
        raise wm.EditsConflict("Список правок изменился после того, как его показали: посмотри его ещё раз")
    if not (plan.edits or plan.parts or have.flat):
        raise ValueError("Отправлять нечего: на плане нет ни одной правки")
    was, there = {e["id"]: e for e in have.edits}, {e["id"]: e for e in have.flat}
    goes = [e for e in plan.edits if e["id"] not in waiting or e["id"] in chosen]
    stays = [was[e["id"]] for e in plan.edits if e["id"] in waiting and e["id"] not in chosen and e["id"] in was]
    stays += [e for e in have.edits if waiting.get(e["id"], {}).get("state") == "back" and e["id"] not in chosen]
    fresh = {k: p for k, p in plan.parts.items() if k not in waiting or k in chosen}
    stay = {k: v for k, v in have.parts.items() if k not in fresh and k not in chosen}
    if plan.made and "map" not in fresh and "map" not in stay:
        raise ValueError("Сначала отправь саму карту: без неё в игре нет земли, на которой всё это стоит")
    if "map" not in fresh and any(e["id"] in chosen and str(e.get("target") or "").startswith("made:") for e in [*plan.edits, *have.edits]):
        raise ValueError("Эти правки сделаны на новой карте: отметь и её")
    built = [e for p in fresh.values() for e in p.edits]
    if "map" in fresh:              # a house whose walls do not go yet stands as a plain box
        built += [e for house, box in plan.boxes.items() if f"in:{house}" not in fresh and f"in:{house}" not in stay for e in box]
    flat = [_signed(e) for e in _flat([*goes, *(e for e in stays if e["id"] not in there and e["op"] != "keep")], plan, built)]
    force = {_own(e) for e in goes if waiting.get(e["id"], {}).get("state") == "hand"}
    flat = [{**e, "again": True} if again or e["id"] in force else e for e in flat]
    flat += [there[e["id"]] for e in stays if e["id"] in there]
    flat += [e for e in have.flat if e.get("part") in stay and f"in:{e.get('of')}" not in fresh]
    return _ask(companion, map_id, plan, have, Game(flat, [*goes, *stays], {**{k: {"title": p.title, "count": p.count, "sha": p.sha} for k, p in fresh.items()}, **stay}), who, product)


def back(product: Optional[Path], companion: Path, map_id: str, who: str) -> Dict[str, Any]:
    """The engine is asked for what it had before the last sending. The plan here does not change."""
    before, plan = _read(companion, map_id, BEFORE), now(product, companion, map_id)
    if not before:
        raise ValueError("Возвращать нечего: из этой карты ещё ничего не отправляли")
    return _ask(companion, map_id, plan, game(companion, map_id), _game(before), who, product, back=True)


def cancel(companion: Path, map_id: str) -> Dict[str, Any]:
    """A request nobody has taken yet is not needed: the engine stays as it is, and one may still go back to what was before that."""
    asked = _read(companion, map_id, REQUEST)
    if not _waits(companion, map_id, asked):
        raise ValueError("Отзывать нечего: движок уже ответил")
    _withdraw(companion, map_id, asked)
    before = _read(companion, map_id, BEFORE)
    _write(_file(companion, map_id, REQUEST), {**asked, "id": f"{asked['id']}-off", "edits": before.get("edits") or [], "gone": [], "plan": before.get("plan") or {}, "done": True})
    if _file(companion, map_id, OLDER).is_file():
        os.replace(_file(companion, map_id, OLDER), _file(companion, map_id, BEFORE))
    else:
        _file(companion, map_id, BEFORE).unlink(missing_ok=True)
    return {"request": ""}


__all__ = ["ADAPTER", "back", "cancel", "engine", "game", "look", "now", "rows", "send", "state"]
