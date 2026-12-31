"""Plans of houses (``buildbible.plan/1``): levels, rooms, doors, stairs, ways and things, in metres of the scene.

A plan comes from the project's own measured documentation - ``layout.json`` (levels, rooms, portals, stairs…) beside
``items.json`` (the things of the scene with their engine ids) - or is made in BuildBible: drawn by the owner or put together
by the generator. The project's files are only read. What is changed here lies over them in the companion,
``world/<map>/plans.json``: for every house the lists of changed records by id, ``null`` - the record is taken away. So a new
measurement of the project shows at once, and nothing of the owner's is lost.

Things of the measured plan can be moved by the usual edits of the map (``edits.json``) though the dump of the scene does not
name them one by one: their ids go to ``world/<map>/things.json``, which ``world_map.save_edits`` reads.

Axes: x east, z north, y up; yaw clockwise from above. A door is told by its wall: ``axis`` - the wall's normal, ``at`` - where
the wall is on that axis, ``along`` - the middle of the opening on the other one.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ...onboarding import world_map as wm
from ...storage.safe_io import atomic_write_file_cas
from ..workbench.folders import inside, project_path, skipped

FORMAT, CHANGES_FORMAT = "buildbible.plan/1", "buildbible.plan-changes/1"
READER = 1   # what is derived from the project's files is read anew when this grows
PLANS, THINGS = "plans.json", "things.json"
LISTS = ("levels", "areas", "links", "windows", "stairs", "guards", "paths", "zones", "points", "bodies", "blocks")
RECORD_ID = re.compile(r"[A-Za-z0-9А-Яа-яЁё][\w.:-]{0,63}\Z")
MOST = 4000             # changed records of one house
OUTLINE = 4000          # points of one outline: a maze is one room with a thousand corners
SEARCH_SECONDS = 20     # a project is looked through once and remembered
AGAIN_AFTER = 24 * 3600
SAME_PLACE, SAME_SIZE = 0.3, 0.35
MAX_FILE = 64 * 1024 * 1024
BODIES = [{"id": "adult", "name": "Взрослый", "height": 1.8, "width": 0.6, "speed": 1.4},
          {"id": "child", "name": "Ребёнок", "height": 1.2, "width": 0.4, "speed": 1.2},
          {"id": "cat", "name": "Кошка", "height": 0.35, "width": 0.25, "speed": 2.0},
          {"id": "mouse", "name": "Мышь", "height": 0.1, "width": 0.1, "speed": 1.0}]


class PlanConflict(wm.EditsConflict):
    """The plan was saved by someone else after the writer read it."""


def _json(path: Path, most: int = MAX_FILE) -> Optional[Dict[str, Any]]:
    try:
        if path.stat().st_size > most:
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def sha_of(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest() if value else ""


# ---- the project's own measured plan ----------------------------------------------------------------------------

def _is_layout(data: Optional[Dict[str, Any]]) -> bool:
    return bool(data) and isinstance(data.get("levels"), dict) and isinstance(data.get("rooms"), list) and isinstance(data.get("portals"), list)


def look_for(product: Path) -> List[Dict[str, str]]:
    """Every measured plan of the project: ``layout.json`` with levels, rooms and portals; ``items.json`` beside it names the scene."""
    found, till = [], time.monotonic() + SEARCH_SECONDS
    for top, folders, files in os.walk(product):
        engine = "Assets" in folders and "ProjectSettings" in folders   # the engine's own folder of assets: tens of thousands of files, no documents
        folders[:] = sorted(f for f in folders if not skipped(f) and not (engine and f == "Assets") and not os.path.islink(os.path.join(top, f)))
        if "layout.json" in files:
            data = _json(Path(top) / "layout.json")
            if _is_layout(data):
                rel, items = Path(top).relative_to(product), _json(Path(top) / "items.json") if "items.json" in files else None
                found.append({"layout": (rel / "layout.json").as_posix(), "items": (rel / "items.json").as_posix() if items else "",
                              "scene": Path(str((items or {}).get("scene") or data.get("scene") or "")).stem})
        if time.monotonic() > till:
            break
    return found


def _n(value: Any, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else default


def _r(value: Any, digits: int = 3) -> float:
    return round(_n(value), digits)


def _flat(points: Any) -> List[List[float]]:
    return [[_r(p[0]), _r(p[1])] for p in points or [] if isinstance(p, (list, tuple)) and len(p) >= 2]


def _words(value: Any, most: int = 400) -> str:
    return value.strip()[:most] if isinstance(value, str) else ""


def _keep(record: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in record.items() if v not in (None, "", [], {})}


def turned(x: float, z: float, yaw: float) -> Tuple[float, float]:
    a = math.radians(yaw)
    return x * math.cos(a) + z * math.sin(a), -x * math.sin(a) + z * math.cos(a)


def read_measured(layout: Dict[str, Any], items: Optional[Dict[str, Any]], dump: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The project's measured documentation as a plan. Where a thing stands now is told by the dump when its name is there."""
    shells, params = layout.get("envelopes") or {}, layout.get("parameters") or {}
    rows = lambda name: [r for r in layout.get(name) or [] if isinstance(r, dict) and r.get("id")]
    ceilings = params.get("ceilings") or {}
    levels = [_keep({"id": str(k), "name": _words(v.get("name")) or str(k), "y": _r(v["y"]) if isinstance(v.get("y"), (int, float)) else None,
                     "height": _r(ceilings.get(k)) or None, "shell": [_flat(p) for p in shells.get(k) or []], "extent": v.get("extent")}) | {"walls": bool(shells.get(k))}
              for k, v in (layout.get("levels") or {}).items() if isinstance(v, dict)]
    levels.sort(key=lambda v: (v.get("y") is None, v.get("y") or 0, v["walls"]))
    plan: Dict[str, Any] = {
        "format": FORMAT, "units": "m", "title": _words((layout.get("meta") or {}).get("revision")).split("-")[0], "levels": levels,
        "wall": _r(params.get("wall")) or 0.2, "slab": _r(params.get("slab")) or 0.3,
        "door": {"width": _r(params.get("door_width")) or 0.9, "height": _r(params.get("door_height")) or 2.1},
        "areas": [_keep({"id": r["id"], "level": r.get("level"), "name": _words(r.get("name")) or r["id"], "about": _words(r.get("role")), "polygon": _flat(r.get("polygon")),
                         "height": _r(r.get("clear_height")) or None}) | ({"y": _r(r["y"])} if isinstance(r.get("y"), (int, float)) else {}) for r in rows("rooms")],
        "links": [_keep({"id": r["id"], "level": r.get("level"), "kind": r.get("type") or "door", "between": [str(r.get("from") or ""), str(r.get("to") or "")], "axis": r.get("axis"),
                         "hinge": r.get("hinge"), "note": _words(r.get("note"))})
                  | {"at": _r(r.get("coord")), "along": _r(r.get("along")), "width": _r(r.get("width")), "height": _r(r.get("height")) or 2.4, "sill": _r(r.get("sill")),
                     "swing": 1 if _n(r.get("swing_sign"), 1) >= 0 else -1} for r in rows("portals") if r.get("axis") in ("x", "z")],
        "windows": [{"id": r["id"], "level": r.get("level"), "area": r.get("room"), "axis": r.get("axis"), "at": _r(r.get("coord")), "along": _r(r.get("along")), "width": _r(r.get("width")),
                     "height": _r(r.get("height")), "sill": _r(r.get("sill")), "pass": bool(r.get("traversable"))} for r in rows("windows") if r.get("axis") in ("x", "z")],
        "stairs": [_keep({"id": r["id"], "name": _words(r.get("name")), "kind": r.get("kind"), "between": [str(r.get("from") or ""), str(r.get("to") or "")], "levels": r.get("levels"),
                          "polygon": _flat(r.get("footprint")), "width": _r(r.get("width")), "rise": _r(r.get("rise_total")), "riser": _r(r.get("riser")) or None, "tread": _r(r.get("tread")) or None,
                          "path": [[_r(v) for v in p] for p in r.get("path") or [] if isinstance(p, (list, tuple)) and len(p) == 3], "note": _words(r.get("note"))}) for r in rows("stairs")],
        "guards": [_keep({"id": r["id"], "level": r.get("level"), "kind": "rail", "height": _r(r.get("height")), "points": _flat(r.get("points"))}) for r in rows("guards")]
        + [{"id": f"{r['id']}-{n}", "level": r.get("level"), "kind": "fence", "height": _r(r.get("height")), "points": _flat(s)} for r in rows("fences") for n, s in enumerate(r.get("segments") or [], 1)],
        "paths": [_keep({"id": r["id"], "level": r.get("level"), "name": _words(r.get("name")), "kind": r.get("kind"), "width": _r(r.get("width")), "note": _words(r.get("note")),
                         "points": [[_r(p[0]), _r(p[-1])] for p in r.get("path") or [] if isinstance(p, (list, tuple)) and len(p) >= 2]}) for r in rows("routes")],
        "zones": [_keep({"id": r["id"], "level": r.get("level"), "name": _words(r.get("name")), "kind": r.get("kind"), "polygon": _flat(r.get("polygon")), "height": _r(r.get("height")) or None,
                         "note": _words(r.get("note"))}) for r in rows("zones")],
        "points": [_keep({"id": r["id"], "level": r.get("level"), "area": r.get("room"), "name": _words(r.get("name")), "kind": r.get("kind")}) | {"at": [_r(v) for v in r["position"]]}
                   for r in rows("activity_places") if isinstance(r.get("position"), list) and len(r["position"]) == 3],
        "bodies": [_keep({"id": r["id"], "name": _words(r.get("name")) or str(r["id"]).replace("_", " ").capitalize(), "height": _r(r.get("standing_height") or r.get("visual_height")),
                          "crawl": _r(r.get("crawl_height")) or None, "width": _r(r.get("diameter")), "speed": _r(r.get("speed")) or None}) for r in rows("actors")] or [dict(b) for b in BODIES],
        "blocks": [],
    }
    plan["objects"], plan["catalog"] = _things(layout, items or {}, dump)
    return plan


def _things(layout: Dict[str, Any], items: Dict[str, Any], dump: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    told = {r["id"]: r for r in layout.get("objects") or [] if isinstance(r, dict) and r.get("id")}
    rooms = [r for r in layout.get("rooms") or [] if isinstance(r, dict) and r.get("id") and isinstance(r.get("y"), (int, float))]
    parts: Dict[str, List[List[float]]] = {}
    for o in (dump or {}).get("objects", []) + (dump or {}).get("instances", []):
        for name in {p for p in str(o.get("path") or "").split("/") if p}:
            if isinstance(o.get("bounds"), list) and len(o["bounds"]) == 6:
                parts.setdefault(name, []).append(o["bounds"])
    out, named = [], set()
    for kind, rows in (("thing", items.get("furniture")), ("item", items.get("items"))):
        for f in rows or []:
            if not isinstance(f, dict) or not isinstance(f.get("id"), str):
                continue
            plan_id = str(f.get("plan_id") or "")
            own = told.get(plan_id) or {}
            named.add(plan_id)
            size, centre = f.get("bounds_size") or [1, 1, 1], f.get("bounds_center") or [0, 0, 0]
            row = _keep({"id": f["id"], "plan": plan_id, "name": _words(own.get("name")) or re.sub(r"^Item_", "", str(f.get("name") or "")), "scene_name": f.get("name"), "area": f.get("roomId"),
                         "level": f.get("level"), "kind": own.get("kind") or ("pickup" if kind == "item" else None), "on": f.get("anchorObjectId"), "note": _words(own.get("note")),
                         "locked": _words(f.get("locked_reason")) or ("" if f.get("editable", True) else "Эту вещь проект закрепил на месте"), "under": _r(own.get("under_clearance")) or None})
            row |= {"x": _r(f.get("x")), "y": _r(f.get("y")), "z": _r(f.get("z")), "yaw": _r(f.get("yaw"), 1), "size": [_r(v) for v in size], "middle": [_r(v) for v in centre],
                    "stands": "surface" if f.get("placementMode") == "surface" else "floor", "item": kind == "item"}
            if dump is not None:
                _seen(row, parts.get(str(f.get("name") or "")) or [])
                if row["seen"] == "moved":   # it is elsewhere now: the room and the shelf it was told to be at are no more its own
                    row.pop("on", None)
                    room = _room_at(rooms, row["x"], row["y"], row["z"])
                    row.update(level=room.get("level"), area=room["id"]) if room else row.pop("area", None)
            out.append(row)
    ids = {r["id"] for r in out}
    for row in out:
        if row.get("on") and row["on"] not in ids:
            row.pop("on")
    for ident, own in told.items():   # what the plan has and the scene does not tell of by itself
        if ident in named or not isinstance(own.get("position"), list) or not isinstance(own.get("size"), list) or len(own["size"]) != 3:
            continue
        (x, y, z), (w, d, h) = own["position"], own["size"]
        out.append(_keep({"id": f"plan:{ident}", "plan": ident, "name": _words(own.get("name")), "area": own.get("room"), "level": own.get("level"), "kind": own.get("kind"),
                          "note": _words(own.get("note")), "locked": "Отдельной вещью в сцене этого нет", "under": _r(own.get("under_clearance")) or None})
                   | {"x": _r(x), "y": _r(y), "z": _r(z), "yaw": _r(own.get("yaw_deg"), 1), "size": [_r(w), _r(h), _r(d)], "middle": [0, _r(h / 2), 0], "stands": "floor", "item": False})
    catalog = [{"id": c["asset_path"], "name": _words(c.get("name")), "kind": c.get("category") or "", "size": [_r(v) for v in c.get("bounds_size") or [1, 1, 1]], "centre": bool(c.get("normalize_origin"))}
               for c in items.get("catalog") or [] if isinstance(c, dict) and isinstance(c.get("asset_path"), str) and c["asset_path"]]
    return out, catalog


def contains(polygon: List[List[float]], x: float, z: float) -> bool:
    inside_, j = False, len(polygon) - 1
    for i, (ax, az) in enumerate(polygon):
        bx, bz = polygon[j]
        if (az > z) != (bz > z) and x < (bx - ax) * (z - az) / (bz - az) + ax:
            inside_ = not inside_
        j = i
    return inside_


def _room_at(rooms: List[Dict[str, Any]], x: float, y: float, z: float) -> Optional[Dict[str, Any]]:
    """The room a thing at this place is in: the floor nearest below it."""
    under = [r for r in rooms if r["y"] <= y + 0.3 and contains(r["polygon"], x, z)]
    return max(under, key=lambda r: r["y"], default=None)


def _seen(row: Dict[str, Any], boxes: List[List[float]]) -> None:
    """The later word about where a thing stands: the box of its parts in the dump, when it is surely the same thing."""
    if not boxes:
        row["seen"] = "absent"
        return
    box = [min(b[i] for b in boxes) for i in range(3)] + [max(b[i] for b in boxes) for i in range(3, 6)]
    w, h, d = row["size"]
    a = math.radians(row["yaw"])
    wide, deep = abs(w * math.cos(a)) + abs(d * math.sin(a)), abs(w * math.sin(a)) + abs(d * math.cos(a))
    mx, mz = turned(row["middle"][0], row["middle"][2], row["yaw"])
    dx, dy, dz = (box[0] + box[3]) / 2 - row["x"] - mx, (box[1] + box[4]) / 2 - row["y"] - row["middle"][1], (box[2] + box[5]) / 2 - row["z"] - mz
    if max(abs(dx), abs(dy), abs(dz)) <= SAME_PLACE:
        row["seen"] = "same"
    elif max(abs(box[3] - box[0] - wide), abs(box[5] - box[2] - deep), abs(box[4] - box[1] - h)) <= SAME_SIZE:
        row.update(x=_r(row["x"] + dx), y=_r(row["y"] + dy), z=_r(row["z"] + dz), seen="moved")
    else:
        row["seen"] = "unsure"


# ---- plans of a map ---------------------------------------------------------------------------------------------

def _stamp(path: Optional[Path]) -> str:
    try:
        stat = path.stat() if path else None
    except OSError:
        return ""
    return f"{stat.st_mtime_ns}:{stat.st_size}" if stat else ""


def _doc(folder: Path) -> Tuple[Dict[str, Any], str]:
    path = folder / PLANS
    raw = path.read_bytes() if path.is_file() else b""
    if not raw:
        return {"format": CHANGES_FORMAT, "sources": None, "houses": {}}, ""
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except ValueError as exc:
        raise wm.WorldError(f"{PLANS} не читается: {exc}") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("houses", {}), dict):
        raise wm.WorldError(f"{PLANS} не читается: это не план дома")
    doc.setdefault("houses", {})
    return doc, hashlib.sha256(raw).hexdigest()


def _update(folder: Path, how) -> Dict[str, Any]:
    """Change ``plans.json``: who comes second reads what the first has written and tries again."""
    from ...core.exceptions import OptimisticLockError
    for _ in range(8):
        doc, sha = _doc(folder)
        how(doc)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            atomic_write_file_cas(folder / PLANS, json.dumps(doc, ensure_ascii=False, indent=1) + "\n", expected_sha256=sha)
            return doc
        except OptimisticLockError:
            continue
    raise PlanConflict("План в этот миг сохраняет кто-то другой: повтори")


def _overlap(a: List[float], b: List[float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def box_of(points: Iterable[Iterable[float]]) -> List[float]:
    xs, zs = zip(*points)
    return [min(xs), min(zs), max(xs), max(zs)]


def _house_of(layout: Dict[str, Any], houses: List[Dict[str, Any]], map_id: str) -> str:
    """The house of the map a measured plan tells of: the one its walls stand upon."""
    points = [p for level in (layout.get("envelopes") or {}).values() for poly in level for p in poly] or [p for r in layout.get("rooms") or [] for p in r.get("polygon") or []]
    if points and houses:
        box = box_of(points)
        best = max(houses, key=lambda h: _overlap(h["box"], box))
        if _overlap(best["box"], box) > 0:
            return best["group"]
    return map_id


def sources(product: Optional[Path], companion: Path, map_id: str, fresh: bool = False) -> List[Dict[str, str]]:
    """The measured plans of this map: ``{house, layout, items}``. The project is looked through once, the answer is remembered."""
    folder = wm.map_dir(companion, map_id)
    doc, _sha = _doc(folder)
    kept = doc.get("sources")
    alive = kept and all(product and (product / s["layout"]).is_file() for s in kept.get("found") or [])
    if product is None or alive and not fresh and (kept["found"] or time.time() - kept.get("at", 0) < AGAIN_AFTER):
        return (kept or {}).get("found") or []
    houses = wm.build(companion, map_id).get("houses") or [] if (folder / wm.DUMP).is_file() else []
    found = []
    for s in look_for(product):
        if s["scene"] == map_id:
            layout = _json(product / s["layout"]) or {}
            found.append({"house": _house_of(layout, houses, map_id), "layout": s["layout"], "items": s["items"]})
    if (kept or {}).get("found") != found or not found:
        _update(folder, lambda d: d.update(sources={"found": found, "at": int(time.time())}))
    return found


def _measured(product: Path, companion: Path, map_id: str, source: Dict[str, str]) -> Dict[str, Any]:
    folder = wm.map_dir(companion, map_id)
    layout_path = inside(product, project_path(source["layout"]))
    items_path = inside(product, project_path(source["items"])) if source.get("items") else None
    dump_path = folder / wm.DUMP
    key = "|".join([str(READER), _stamp(layout_path), _stamp(items_path), _stamp(dump_path)])
    at = folder / "out" / f"plan-{hashlib.sha256(source['house'].encode()).hexdigest()[:10]}.json"
    cached = _json(at)
    if cached and cached.get("key") == key:
        return cached["plan"]
    layout = _json(layout_path)
    if not _is_layout(layout):
        raise wm.WorldError(f"План дома не читается: {source['layout']}")
    plan = read_measured(layout, _json(items_path) if items_path else None, wm.read_dump(dump_path) if dump_path.is_file() else None)
    plan["source"] = _keep({"layout": source["layout"], "items": source.get("items"), "exported_at": (_json(items_path) or {}).get("exported_at") if items_path else None})
    at.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_file_cas(at, json.dumps({"key": key, "plan": plan}, ensure_ascii=False, separators=(",", ":")))
    _tell_things(folder, source["house"], plan)
    return plan


def _tell_things(folder: Path, house: str, plan: Dict[str, Any]) -> None:
    """Ids the map's edits may point at besides those of the dump (``world_map.known_things``)."""
    held = _json(folder / THINGS) or {}
    houses = held.get("houses") if isinstance(held.get("houses"), dict) else {}
    houses[house] = {"targets": {o["id"]: o["name"] for o in plan["objects"] if not o["id"].startswith("plan:")}, "catalog": {c["id"]: c["size"] for c in plan["catalog"]}}
    atomic_write_file_cas(folder / THINGS, json.dumps({"format": "buildbible.world-things/1", "houses": houses}, ensure_ascii=False, separators=(",", ":")))


def empty(title: str = "") -> Dict[str, Any]:
    """A plan nobody has measured: it is drawn here."""
    return {"format": FORMAT, "units": "m", "title": title, "wall": 0.2, "slab": 0.3, "door": {"width": 0.9, "height": 2.1},
            **{name: [] for name in LISTS}, "bodies": [dict(b) for b in BODIES], "objects": [], "catalog": []}


# What a record cannot do without. A change of a measured record names only what is changed, so a record that lacks these is a change
# of something the project has measured away: it waits in the file and is not drawn.
NEEDS = {"levels": ("name",), "areas": ("level", "polygon"), "links": ("level", "between", "axis", "at", "along", "width"), "windows": ("level", "axis", "at", "along", "width"), "stairs": ("levels", "path"),
         "guards": ("level", "points"), "paths": ("level", "points"), "zones": ("level", "polygon"), "bodies": ("height", "width"), "points": ("level", "at"), "blocks": ("size",)}
_CALLED = ("areas", "bodies", "points")      # these are always spoken of by name


def _lacks(name: str, record: Dict[str, Any]) -> List[str]:
    return [k for k in NEEDS[name] if k not in record]


def aside(plan: Dict[str, Any], changes: Dict[str, Any]) -> List[Dict[str, str]]:
    """Changes of what is not in the measured plan any more."""
    return [{"list": name, "id": k, "name": str((v or {}).get("name") or "")} for name in LISTS if changes.get(name)
            for have in [{r["id"] for r in plan.get(name) or []}] for k, v in changes[name].items() if k not in have and (v is None or _lacks(name, v))]


def merged(plan: Dict[str, Any], changes: Dict[str, Any]) -> Dict[str, Any]:
    """The plan with the changes over it: a changed field wins, ``null`` takes the record away, a new id adds one."""
    out = dict(plan)
    for name in LISTS:
        over = changes.get(name) or {}
        if not over:
            continue
        rows = [{**r, **over[r["id"]]} if over.get(r["id"]) else r for r in plan.get(name) or [] if not (r["id"] in over and over[r["id"]] is None)]
        have = {r["id"] for r in plan.get(name) or []}
        called = lambda k: {"name": k} if name in _CALLED else {}
        out[name] = rows + [{"id": k, **called(k), **v} for k, v in over.items() if k not in have and v and not _lacks(name, v)]
    if "levels" in changes:
        out["levels"].sort(key=lambda v: (v.get("y") is None, v.get("y") or 0))
    return out


def houses(product: Optional[Path], companion: Path, map_id: str, fresh: bool = False) -> List[Dict[str, Any]]:
    """The houses that have a plan: measured by the project, or made here."""
    found = {s["house"]: s for s in sources(product, companion, map_id, fresh)}
    own = _doc(wm.map_dir(companion, map_id))[0]["houses"]
    out = []
    for house in [*found, *(h for h in own if h not in found)]:
        try:
            plan = full(product, companion, map_id, house)
        except (wm.WorldError, OSError, ValueError) as exc:
            out.append({"house": house, "title": house, "error": str(exc), "measured": house in found})
            continue
        out.append({"house": house, "title": plan["title"], "measured": house in found, "levels": len(plan["levels"]), "areas": len(plan["areas"]),
                    "objects": len(plan["objects"]), "changed": sum(len(v) for v in ((own.get(house) or {}).get("changes") or {}).values())})
    return out


def opened(product: Optional[Path], companion: Path, map_id: str, house: str) -> Dict[str, Any]:
    """One house: the plan as it is measured, the changes over it and the hash the next save must name."""
    if not isinstance(house, str) or not 0 < len(house) <= 200:
        raise wm.WorldError("Не указан дом")
    source = next((s for s in sources(product, companion, map_id) if s["house"] == house), None)
    own = _doc(wm.map_dir(companion, map_id))[0]["houses"].get(house)
    if source is None and own is None:
        raise wm.WorldError(f"У дома «{house}» пока нет плана")
    plan = _measured(product, companion, map_id, source) if source and product else empty()
    changes = (own or {}).get("changes") or {}
    return {"house": house, "title": (own or {}).get("title") or plan["title"] or house, "measured": source is not None, "plan": plan, "changes": changes,
            "aside": aside(plan, changes), "changes_sha256": sha_of(changes), "saved_at": (own or {}).get("saved_at"), "saved_by": (own or {}).get("saved_by")}


def full(product: Optional[Path], companion: Path, map_id: str, house: str) -> Dict[str, Any]:
    """The plan of a house as it stands now, with everything changed here."""
    got = opened(product, companion, map_id, house)
    return dict(merged(got["plan"], got["changes"]), house=house, title=got["title"])


# ---- saving -----------------------------------------------------------------------------------------------------

_NUMBERS = {"y": (-500, 2000), "height": (0.02, 200), "at": (-1e5, 1e5), "along": (-1e5, 1e5), "width": (0.02, 200), "sill": (-20, 100), "rise": (-200, 200), "speed": (0.01, 50),
            "crawl": (0.02, 100), "swing": (-1, 1), "riser": (0.01, 2), "tread": (0.01, 5), "x": (-1e5, 1e5), "z": (-1e5, 1e5), "yaw": (-3600, 3600), "seconds": (0, 1e5)}
_WORDS = {"name": 160, "kind": 60, "level": 64, "area": 64, "about": 600, "note": 1000, "hinge": 8, "from": 20, "role": 60, "setting": 60}
_FLAGS = ("walls", "pass", "locked", "generated")


def _check_record(where: str, name: str, value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise wm.WorldError(f"{where}: нужен объект или null")
    out: Dict[str, Any] = {}
    for key, v in value.items():
        said = f"{where}: {key}"
        if key == "id":
            continue
        if key == "at" and name == "points":
            out[key] = [wm._num(c, said) for c in v] if isinstance(v, list) and len(v) == 3 else _refuse(said, "нужны x, y, z")
        elif key in _NUMBERS:
            out[key] = round(wm._num(v, said, *_NUMBERS[key]), 4)
        elif key in _FLAGS:
            out[key] = bool(v)
        elif key == "axis":
            out[key] = v if v in ("x", "z") else _refuse(said, "x или z")
        elif key in _WORDS:
            out[key] = v[:_WORDS[key]] if isinstance(v, str) else _refuse(said, "нужна строка")
        elif key == "between":
            out[key] = [str(e)[:64] for e in v] if isinstance(v, list) and len(v) == 2 else _refuse(said, "нужны две комнаты")
        elif key == "levels":
            out[key] = [str(e)[:64] for e in v] if isinstance(v, list) and len(v) == 2 else _refuse(said, "нужны два этажа")
        elif key in ("polygon", "points"):
            least = 3 if key == "polygon" else 2
            if not isinstance(v, list) or not least <= len(v) <= OUTLINE or any(not isinstance(p, list) or len(p) != 2 for p in v):
                _refuse(said, f"нужен список точек [x, z], от {least} до {OUTLINE}")
            out[key] = [[round(wm._num(p[0], said), 4), round(wm._num(p[1], said), 4)] for p in v]
        elif key == "path":
            if not isinstance(v, list) or not 2 <= len(v) <= wm.MAX_POINTS or any(not isinstance(p, list) or len(p) != 3 for p in v):
                _refuse(said, "нужен список точек [x, y, z]")
            out[key] = [[round(wm._num(c, said), 4) for c in p] for p in v]
        elif key == "size":
            out[key] = [round(wm._num(c, said, 0.01, 1000), 4) for c in v] if isinstance(v, list) and len(v) == 3 else _refuse(said, "нужны ширина, высота, глубина")
        else:
            _refuse(said, "такого поля нет")
    return out


def _refuse(where: str, why: str):
    raise wm.WorldError(f"{where} — {why}")


def check_changes(changes: Any) -> Dict[str, Any]:
    """Clean changes of a house, or a WorldError that names the first wrong one."""
    if not isinstance(changes, dict):
        raise wm.WorldError("Изменения плана — не объект")
    out: Dict[str, Any] = {}
    if sum(len(v) for v in changes.values() if isinstance(v, dict)) > MOST:
        raise wm.WorldError(f"Изменений больше {MOST}")
    for name, rows in changes.items():
        if name not in LISTS or not isinstance(rows, dict):
            raise wm.WorldError(f"Изменения плана: {name} — такого списка нет; есть {', '.join(LISTS)}")
        for ident, value in rows.items():
            if not isinstance(ident, str) or not RECORD_ID.match(ident):
                raise wm.WorldError(f"{name}: id «{ident}» — буквы, цифры, «_.:-», до 64 знаков")
            out.setdefault(name, {})[ident] = None if value is None else _check_record(f"{name} {ident}", name, value)
    return out


def save(product: Optional[Path], companion: Path, map_id: str, house: str, changes: Any, base: Optional[str], who: str, title: str = "") -> Dict[str, Any]:
    """The changes of one house, whole. ``base`` - the hash they were read with; two houses do not get into each other's way."""
    folder = wm.map_dir(companion, map_id)
    if not isinstance(house, str) or not 0 < len(house.strip()) <= 200:
        raise wm.WorldError("Не указан дом")
    clean = check_changes(changes)
    source = next((s for s in sources(product, companion, map_id) if s["house"] == house), None)
    measured = _measured(product, companion, map_id, source) if source and product else empty()
    plan, had = merged(measured, clean), (_doc(folder)[0]["houses"].get(house) or {}).get("changes") or {}
    for lost in aside(measured, clean):
        name, ident = lost["list"], lost["id"]
        if clean[name][ident] is not None and ident not in (had.get(name) or {}):       # what has lain here since the measured plan had it stays
            raise wm.WorldError(f"{name} {ident}: не хватает {', '.join(_lacks(name, clean[name][ident]))}")
    known = {v["id"] for v in plan["levels"]}
    for name in ("areas", "links", "windows", "guards", "paths", "zones"):
        lost = next((r for r in plan[name] if r["id"] in (clean.get(name) or {}) and r.get("level") not in known), None)
        if lost:
            raise wm.WorldError(f"{name} {lost['id']}: этажа «{lost.get('level')}» в плане нет")

    def put(doc: Dict[str, Any]) -> None:
        was = doc["houses"].get(house) or {}
        if sha_of(was.get("changes") or {}) != (base or ""):
            raise PlanConflict("План дома уже изменил кто-то другой после того, как его прочитали: перечитай и повтори")
        doc["houses"][house] = _keep({"title": _words(title, 120) or was.get("title")}) | {"changes": clean, "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "saved_by": who}
        if not clean and source and not doc["houses"][house].get("title"):
            del doc["houses"][house]
    _update(folder, put)
    return {"house": house, "changes_sha256": sha_of(clean), "changed": sum(len(v) for v in clean.values())}


def drop(companion: Path, map_id: str, house: str) -> None:
    """A plan made here is not needed any more; what the project has measured stays."""
    _update(wm.map_dir(companion, map_id), lambda doc: doc["houses"].pop(house, None))


__all__ = ["BODIES", "FORMAT", "LISTS", "NEEDS", "aside", "box_of", "check_changes", "contains", "drop", "empty", "full", "houses", "look_for", "merged", "opened", "read_measured", "save", "sources", "turned"]
