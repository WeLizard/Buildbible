"""World plan: a top view of a game world built from the real geometry of its scene.

The geometry comes as a *world dump* (format ``buildbible.world``, written by an engine adapter, see
``extensions/world_unity``) or as a glTF/GLB file. The dump is sorted into layers by rules that are data
(``catalog/world_layers.json``, or the project's own ``world/layers.json`` in its companion), then read:
flat surfaces are rasterised on a metre grid and split into connected pieces and rectangles — roads,
sidewalks, plots, driveways — and everything else gets its footprint (convex hull, or islands of a
merged mesh). The result is a list with coordinates for agents and the data for the map the owner
sees and edits in the Studio.

Edits go the other way: ``world/<map>/edits.json`` holds the owner's or an agent's changes (place a
prop, move or remove an object, draw a road, raise a platform or a ramp). The Studio asks the engine
adapter for them (``extensions/world_plan/send.py``); it does what was asked in its scene and writes
``apply_report.json``. Nothing here writes into the product.

Files of a map, all in the companion: ``world/<map>/scene.world.json`` (the dump), ``edits.json``,
``apply_report.json``, ``things.json`` (things of the scene the dump does not name one by one: the plan of a
house knows them); ``world/<map>/out/`` holds what is derived from the dump (analysis, map image,
list) and is rebuilt when the dump changes.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from bisect import bisect_left, bisect_right
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..storage.safe_io import atomic_write_file_cas, is_inside
from . import inspect_gltf as gl

FORMAT, EDITS_FORMAT, REPORT_FORMAT = "buildbible.world", "buildbible.world-edits", "buildbible.world-apply"
VERSION = 1
ANALYSIS_VERSION = 14
DUMP, EDITS, REPORT, LAYERS, THINGS, ABOUT, TAKEN = "scene.world.json", "edits.json", "apply_report.json", "layers.json", "things.json", "about.json", "taken.json"
SEND, STANDING = "send", "standing.json"      # what of the edits stands in the engine, by its own word
MAP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
EDIT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}\Z")
EDITS_ROOT = "BuildBible World"      # where the engine keeps what the edits have made; each is called "BB <edit id>"
EDIT_PREFIX = "BB "
MAX_DUMP_BYTES = 512 * 1024 * 1024
MAX_EDITS = 2000
MAX_TITLE = 80
MAX_POINTS = 400
MAX_CELLS = 6_000_000
CATALOG = Path(__file__).resolve().parents[3] / "catalog" / "world_layers.json"
AREA_LAYERS_FOR_LISTS = ("road", "sidewalk", "path")
LAND_LAYERS = ("lot", "green")
OPS = ("place", "move", "remove", "road", "platform", "ramp")
ROAD_KINDS = ("road", "sidewalk", "path")
MAX_HOUSE_PART = 1500.0  # m², a bigger single mesh is not one house
DRIVE_MIN_WIDTH = 2.5  # narrower paving that reaches the street is a footpath, not a driveway


class WorldError(ValueError):
    pass


class EditsConflict(WorldError):
    """The edits were saved by someone else after the writer read them."""


# ---- where the files are ------------------------------------------------------------------------------

def world_root(companion: Path) -> Path:
    return Path(companion) / "world"


def map_dir(companion: Path, map_id: str) -> Path:
    if not isinstance(map_id, str) or not MAP_ID.match(map_id):
        raise WorldError("Имя карты: латиница, цифры, «_.-», до 64 знаков")
    root = world_root(companion)
    path = root / map_id
    if not is_inside(path, root):
        raise WorldError("Имя карты выходит из папки карт")
    return path


def list_maps(companion: Path) -> List[Dict[str, Any]]:
    root = world_root(companion)
    out = []
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        dump = d / DUMP
        if not d.is_dir() or not MAP_ID.match(d.name) or not dump.is_file():
            continue
        head = _dump_head(dump)
        out.append({"map": d.name, "title": str((_read_json(d / ABOUT) or {}).get("title") or ""), "source": head.get("source") or {}, "bytes": dump.stat().st_size,
                    "edits": len((_read_json(d / EDITS) or {}).get("edits") or []),
                    "report": (_read_json(d / REPORT) or {}).get("applied_at")})
    return out


def name_map(companion: Path, map_id: str, title: Any) -> Dict[str, Any]:
    """What a person calls the map; an empty name gives back the one of its file. The folder of the map is not renamed: the engine knows it."""
    folder = map_dir(companion, map_id)
    if not (folder / DUMP).is_file():
        raise WorldError(f"Карты {map_id} нет")
    if title is not None and not isinstance(title, str):
        raise WorldError("Название карты — текст")
    said = " ".join((title or "").split())
    if len(said) > MAX_TITLE:
        raise WorldError(f"Название карты — до {MAX_TITLE} знаков")
    about = {**(_read_json(folder / ABOUT) or {}), "title": said}
    atomic_write_file_cas(folder / ABOUT, json.dumps(about, ensure_ascii=False, indent=1) + "\n")
    return {"map": map_id, "title": said}


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _dump_head(path: Path) -> Dict[str, Any]:
    """``source`` of a dump without reading the whole file (it is written first by the adapters)."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192).decode("utf-8", "ignore")
    except OSError:
        return {}
    m = re.search(r'"source"\s*:\s*(\{[^{}]*\})', head)
    try:
        return {"source": json.loads(m.group(1))} if m else {}
    except ValueError:
        return {}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- layer rules ----------------------------------------------------------------------------------------

def load_rules(companion: Optional[Path] = None) -> Dict[str, Any]:
    rules = json.loads(CATALOG.read_text(encoding="utf-8"))
    own = world_root(companion) / LAYERS if companion is not None else None
    mine = _read_json(own) if own is not None and own.is_file() else None
    if mine:
        rules.update({k: v for k, v in mine.items() if k != "about"})
    layers = rules.get("layers")
    if not isinstance(layers, list) or not layers:
        raise WorldError("В правилах слоёв нет списка layers")
    for layer in layers:
        words = [str(w).lower() for w in layer.get("words") or []]
        exact = {w for w in words if not w.endswith("*")}
        prefix = tuple(w[:-1] for w in words if w.endswith("*"))
        layer["_match"] = (exact, prefix)
    rules.setdefault("group_separator", "__")
    rules.setdefault("flat_max_height", 0.6)
    return rules


_CAMEL = re.compile(r"(?<=[a-zа-яё])(?=[A-ZА-ЯЁ])")
_SPLIT = re.compile(r"[^0-9A-Za-zА-Яа-яЁё]+|(?<=[A-Za-zА-Яа-яЁё])(?=[0-9])|(?<=[0-9])(?=[A-Za-zА-Яа-яЁё])")


def words_of(text: str) -> List[str]:
    """``V03_STREETS__roadLine2`` -> v, 03, streets, road, line, 2 — and the whole parts too (roadline)."""
    out: List[str] = []
    for part in re.split(r"[^0-9A-Za-zА-Яа-яЁё]+", text or ""):
        if not part:
            continue
        whole = re.sub(r"[0-9]+", "", part).lower()
        if whole:
            out.append(whole)
        for w in _SPLIT.split(_CAMEL.sub(" ", part)):
            for piece in w.split():
                if piece and not piece.isdigit():
                    out.append(piece.lower())
    return out


def _layer_of_words(words: Sequence[str], layers: List[Dict[str, Any]]) -> Optional[str]:
    """The layer of the first word that some layer knows ("Ограды участка" is a fence, not a plot). A word that may tell what a thing
    is made of or stands by (``last``: a stone, a cliff) counts when no other layer knows the name: «CliffHouse» is a house."""
    for late in (False, True):
        for w in words:
            for layer in layers:
                exact, prefix = layer["_match"]
                if bool(layer.get("last")) == late and (w in exact or (prefix and w.startswith(prefix))):
                    return layer["id"]
    return None


def classify(obj: Dict[str, Any], rules: Dict[str, Any]) -> str:
    layers = rules["layers"]
    if obj.get("light"):
        return "light" if any(l["id"] == "light" for l in layers) else layers[-1]["id"]
    name = str(obj.get("name") or "")
    sep = rules.get("group_separator") or ""
    if sep and sep in name:  # "Garden__bench": the part after the group says what the thing is
        head, tail = name.split(sep, 1)
        found = _layer_of_words(words_of(tail), layers) or _layer_of_words(words_of(head), layers)
    else:
        found = _layer_of_words(words_of(name), layers)
    if found:
        return found
    parts = [p for p in str(obj.get("path") or "").split("/") if p][:-1]
    for parent in reversed(parts):
        found = _layer_of_words(words_of(parent), layers)
        if found:
            return found
    # materials last: "LightWood" or "Oak" on a shelf says nothing about what the shelf is
    found = _layer_of_words([w for m in obj.get("material") or [] for w in words_of(str(m))], layers)
    return found or layers[-1]["id"]


def group_of(obj: Dict[str, Any], rules: Dict[str, Any]) -> str:
    name = str(obj.get("name") or "")
    sep = rules.get("group_separator") or ""
    if sep and sep in name:
        return name.split(sep)[0]
    parts = [p for p in str(obj.get("path") or "").split("/") if p]
    return parts[-2] if len(parts) >= 2 else name


# ---- geometry helpers -----------------------------------------------------------------------------------

def hull(points: Iterable[Tuple[float, float]]) -> List[List[float]]:
    pts = sorted(set((round(x, 2), round(z, 2)) for x, z in points))
    if len(pts) <= 2:
        return [list(p) for p in pts]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower: List[Tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: List[Tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [list(p) for p in lower[:-1] + upper[:-1]]


def describe_mesh(name: str, path: str, verts: List[Tuple[float, float, float]], tris: List[Tuple[int, int, int]],
                  material: Sequence[str] = (), flat_max: float = 0.6, ident: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The same record an engine adapter writes, from world-space vertices and triangles."""
    if not verts or not tris:
        return None
    xs, ys, zs = zip(*verts)
    b = [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]
    obj: Dict[str, Any] = {"id": ident or path, "name": name, "path": path, "material": list(material),
                           "pos": [round((b[0] + b[3]) / 2, 3), round(b[1], 3), round((b[2] + b[5]) / 2, 3)], "yaw": 0,
                           "bounds": [round(v, 3) for v in b], "hull": hull((v[0], v[2]) for v in verts)}
    up: List[float] = []
    up_area = all_area = 0.0
    for a, c, d in tris:
        p, q, r = verts[a], verts[c], verts[d]
        ux, uy, uz = q[0] - p[0], q[1] - p[1], q[2] - p[2]
        vx, vy, vz = r[0] - p[0], r[1] - p[1], r[2] - p[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        all_area += length / 2
        if length and ny / length >= 0.7:
            up_area += length / 2
            up.extend(round(v, 2) for v in (*p, *q, *r))
    # a surface: low, or mostly facing up (paving with curbs and steps, a slab) — not walls and roofs
    if up and up_area >= 1.0 and (b[4] - b[1] <= flat_max or up_area >= 0.45 * all_area):
        obj["tris"] = up
    if max(b[3] - b[0], b[5] - b[2]) > 10 and "tris" not in obj:
        islands = _islands(verts, tris)
        if 1 < len(islands) <= 5000:
            obj["islands"] = islands
    return obj


def _islands(verts, tris) -> List[List[float]]:
    parent = list(range(len(verts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a, b, c in tris:
        ra, rb, rc = find(a), find(b), find(c)
        parent[rb] = ra
        parent[find(rc)] = ra
    boxes: Dict[int, List[float]] = {}
    for i, (x, y, z) in enumerate(verts):
        r = find(i)
        bx = boxes.get(r)
        if bx is None:
            boxes[r] = [x, y, z, x, y, z]
        else:
            bx[0], bx[1], bx[2] = min(bx[0], x), min(bx[1], y), min(bx[2], z)
            bx[3], bx[4], bx[5] = max(bx[3], x), max(bx[4], y), max(bx[5], z)
    return [[round(v, 2) for v in bx] for bx in boxes.values()]


# ---- reading a dump or a glTF file ----------------------------------------------------------------------

def read_dump(path: Path) -> Dict[str, Any]:
    path = Path(path)
    if path.stat().st_size > MAX_DUMP_BYTES:
        raise WorldError("Выгрузка мира больше 512 МБ")
    data = _read_json(path)
    if data is None or data.get("format") != FORMAT:
        raise WorldError(f"{path.name}: это не выгрузка мира ({FORMAT})")
    if data.get("version") != VERSION:
        raise WorldError(f"Выгрузка мира версии {data.get('version')}: читается версия {VERSION}")
    for key in ("objects", "instances", "lights", "catalog"):
        if not isinstance(data.get(key, []), list):
            raise WorldError(f"В выгрузке поле {key} — не список")
        data[key] = [r for r in data.get(key) or [] if isinstance(r, dict)]
    told = bool(data.get("tells_edits"))
    data["objects"] = [o for o in data["objects"] if _numbers(o.get("bounds"), 6) and not _by_edits(o, told)]
    data["instances"] = [i for i in data["instances"] if i.get("id") and _numbers(i.get("bounds"), 6) and _numbers(i.get("pos"), 3) and not _by_edits(i, told)]
    data["lights"] = [l for l in data["lights"] if not _by_edits(l, told)]
    _upright(data)
    return data


def _numbers(value: Any, many: int) -> bool:
    return isinstance(value, list) and len(value) == many and all(type(v) in (int, float) and math.isfinite(v) for v in value)


def _standing(folder: Path) -> set:
    """The numbers of the edits that stand in the engine."""
    rows = (_read_json(folder / SEND / STANDING) or {}).get("applied")
    return {str(r["id"]) for r in rows if isinstance(r, dict) and r.get("id")} if isinstance(rows, list) else set()


def _by_edits(row: Dict[str, Any], told: bool) -> bool:
    """What the edits have put into the scene comes back with its next export: the plan knows it by the edits and does not show it twice.
    The engine marks it by the number of its edit (``told``); in an export of an older adapter it is known by where it lies."""
    if told:
        return bool(row.get("edit"))
    steps = str(row.get("path") or row.get("name") or "").split("/")
    return steps[0] == EDITS_ROOT and any(s.startswith(EDIT_PREFIX) for s in steps[1:])


def scene_of(folder: Path) -> Dict[str, Any]:
    """The dump of a map with what the edits have taken out of the scene: it is no more in the export, and here it can be put back."""
    dump = read_dump(folder / DUMP)
    kept = (_read_json(folder / TAKEN) or {}).get("things")
    if isinstance(kept, dict) and kept and (dump.get("source") or {}).get("kind") != "made":     # a map made here is never exported from the engine
        have, sha, stands = {str(r.get("id")) for part in ("objects", "instances") for r in dump[part]}, sha256_file(folder / DUMP), _standing(folder)
        for ident, one in kept.items():
            row = one.get("row") if isinstance(one, dict) else None
            if ident not in have and isinstance(row, dict) and one.get("of") in ("objects", "instances") and _still(one, sha, stands):
                dump[one["of"]].append({**row, "away": True})
                dump["objects"] += [{**p, "away": True} for p in one.get("parts") or [] if isinstance(p, dict) and str(p.get("id")) not in have]
    return dump


def _still(one: Dict[str, Any], sha: Any, stands: set) -> bool:
    """A thing that was put back is told of here until the engine has it again: till the next export made after its removal is off."""
    return one.get("till") in (None, sha) or one.get("by") in stands


def taken_key(folder: Path) -> str:
    """What ``scene_of`` adds to the dump depends on, for those who keep what they have made of it."""
    return "".join(sha256_file(p) for p in (folder / TAKEN, folder / SEND / STANDING) if p.is_file()) if (folder / TAKEN).is_file() else ""


def _remember_taken(folder: Path, dump: Dict[str, Any], analysis: Dict[str, Any], edits: List[Dict[str, Any]]) -> None:
    """Keeps what the edits take out of the scene. One that is put back is kept until the export tells of it again (``_still``)."""
    if (dump.get("source") or {}).get("kind") == "made":
        return
    was = (_read_json(folder / TAKEN) or {}).get("things")
    kept, sha = {k: dict(v) for k, v in was.items() if isinstance(v, dict)} if isinstance(was, dict) else {}, analysis.get("dump_sha256")
    gone, stands = {str(e["target"]): e["id"] for e in edits if e["op"] == "remove"}, _standing(folder)
    here = {str(r.get("id")): (part, n) for part in ("objects", "instances") for n, r in enumerate(dump[part]) if not r.get("away")}
    if not gone and not kept:
        return
    layers = {v["i"]: v for v in analysis.get("objects") or []}

    def plain(n: int) -> Dict[str, Any]:
        return {**{k: v for k, v in dump["objects"][n].items() if k not in ("tris", "islands", "make")}, **({"layer": layers[n]["layer"], "group": layers[n]["group"]} if n in layers else {})}
    whole = {i for i in gone if i in here and here[i][0] == "instances"}
    parts: Dict[str, List[Dict[str, Any]]] = {}
    for n, o in enumerate(dump["objects"] if whole else ()):       # a prefab is seen from above by its meshes
        if o.get("instance") in whole and not o.get("away"):
            parts.setdefault(o["instance"], []).append(plain(n))
    for ident, by in gone.items():
        if ident in here:
            part, n = here[ident]
            kept[ident] = {"of": part, "by": by, "row": plain(n) if part == "objects" else dump[part][n], **({"parts": parts[ident]} if ident in parts else {})}
        elif ident in kept:
            kept[ident].pop("till", None)
            kept[ident]["by"] = by
    for ident in [k for k in kept if k not in gone]:
        if ident in here or not _still(kept[ident], sha, stands):
            del kept[ident]
        else:
            kept[ident].setdefault("till", sha)
    if kept != was:
        atomic_write_file_cas(folder / TAKEN, json.dumps({"format": "buildbible.world-taken/1", "things": kept}, ensure_ascii=False, separators=(",", ":")))


def _upright(dump: Dict[str, Any]) -> None:
    """The size of a thing across and along its front. An export without ``scale`` told the box of the first copy of the thing in the
    scene, turned as it stands there: a wardrobe by the side wall came out as deep as it is wide."""
    copies: Dict[str, List[Dict[str, Any]]] = {}
    for i in dump["instances"]:
        if isinstance(i, dict) and i.get("prefab") and isinstance(i.get("bounds"), list) and len(i["bounds"]) == 6:
            copies.setdefault(str(i["prefab"]), []).append(i)
    for c in dump["catalog"]:
        if not isinstance(c, dict) or "scale" in c or not c.get("in_scene"):
            continue
        best = 0.3   # near 45 degrees the two sides cannot be told apart
        for i in copies.get(str(c.get("id")), []):
            a = math.radians(i.get("yaw") or 0)
            p, q, b = abs(math.cos(a)), abs(math.sin(a)), i["bounds"]
            wide, deep, by = b[3] - b[0], b[5] - b[2], p * p - q * q
            w, d = (wide * p - deep * q) / by if by else 0, (deep * p - wide * q) / by if by else 0
            if abs(by) > best and w > 0 and d > 0:
                best = abs(by)
                c["size"] = [round(w, 3), round(b[4] - b[1], 3), round(d, 3)]


_COMPONENTS = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
_SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def _accessor(doc, binary_data: bytes, index) -> List[Tuple]:
    acc = gl._at(gl._list(doc, "accessors"), index)
    if acc is None:
        return []
    view = gl._at(gl._list(doc, "bufferViews"), acc.get("bufferView"))
    if view is None or acc.get("componentType") not in _COMPONENTS:
        return []
    fmt, size = _COMPONENTS[acc["componentType"]]
    n = _SIZES.get(acc.get("type"), 1)
    count = int(acc.get("count", 0))
    stride = int(view.get("byteStride") or size * n)
    start = int(view.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    out = []
    for i in range(count):
        off = start + i * stride
        out.append(struct.unpack_from("<" + fmt * n, binary_data, off))
    return out


def read_gltf(path: Path, flat_max: float = 0.6) -> Dict[str, Any]:
    """A GLB (or a .gltf with an embedded or neighbouring buffer) as a world dump."""
    path = Path(path)
    size = path.stat().st_size
    with open(path, "rb") as f:
        doc, kind, binary = gl._read_document(f, size)
        if kind == "glb":
            if binary is None:
                raise WorldError("В GLB нет двоичной части с геометрией")
            f.seek(binary[0])
            data = f.read(binary[1])
        else:
            buffers = gl._list(doc, "buffers")
            uri = str((buffers[0] if buffers else {}).get("uri") or "")
            if uri.startswith("data:"):
                import base64
                data = base64.b64decode(uri.split(",", 1)[1])
            else:
                neighbour = path.parent / uri
                if not uri or not is_inside(neighbour, path.parent) or not neighbour.is_file():
                    raise WorldError("Буфер glTF не найден рядом с файлом")
                data = neighbour.read_bytes()
    nodes = gl._list(doc, "nodes")
    meshes = gl._list(doc, "meshes")
    materials = gl._list(doc, "materials")
    names = {i: str(n.get("name") or f"node{i}") for i, n in enumerate(nodes)}
    parents = {c: i for i, n in enumerate(nodes) for c in n.get("children") or [] if isinstance(c, int)}

    def path_of(i):
        parts = []
        while i is not None and len(parts) < 64:
            parts.append(names.get(i, "?"))
            i = parents.get(i)
        return "/".join(reversed(parts))
    objects, lights = [], []
    light_defs = ((doc.get("extensions") or {}).get("KHR_lights_punctual") or {}).get("lights") or []
    for index, world in gl._instances(doc, nodes):
        node = nodes[index]
        ext = (node.get("extensions") or {}).get("KHR_lights_punctual")
        if isinstance(ext, dict) and isinstance(ext.get("light"), int) and ext["light"] < len(light_defs):
            p = gl._apply(world, (0, 0, 0))
            d = light_defs[ext["light"]]
            lights.append({"id": path_of(index), "name": names[index], "path": path_of(index), "type": d.get("type", "point"),
                           "pos": [round(v, 3) for v in p], "range": d.get("range")})
        mesh = gl._at(meshes, node.get("mesh"))
        if mesh is None:
            continue
        verts: List[Tuple[float, float, float]] = []
        tris: List[Tuple[int, int, int]] = []
        mats = []
        for prim in mesh.get("primitives") or []:
            if not isinstance(prim, dict) or prim.get("mode", 4) != 4:
                continue
            pos = _accessor(doc, data, (prim.get("attributes") or {}).get("POSITION"))
            if not pos:
                continue
            base = len(verts)
            verts.extend(gl._apply(world, p) for p in pos)
            idx = [i[0] for i in _accessor(doc, data, prim["indices"])] if "indices" in prim else list(range(len(pos)))
            tris.extend((base + idx[k], base + idx[k + 1], base + idx[k + 2]) for k in range(0, len(idx) - 2, 3))
            mat = gl._at(materials, prim.get("material"))
            if mat and mat.get("name"):
                mats.append(str(mat["name"]))
        obj = describe_mesh(names[index], path_of(index), verts, tris, mats, flat_max)
        if obj:
            objects.append(obj)
    return {"format": FORMAT, "version": VERSION,
            "source": {"kind": "gltf", "name": path.name, "exported_at": now(), "axes": "glTF: X вправо, Z к зрителю, Y вверх"},
            "units": "m", "up": "y", "objects": objects, "instances": [], "lights": lights, "catalog": []}


def import_model(companion: Path, map_id: str, model: Path) -> Dict[str, Any]:
    """Make a map from a glTF/GLB model: its dump is written into the map's folder."""
    dump = read_gltf(model)
    target = map_dir(companion, map_id)
    target.mkdir(parents=True, exist_ok=True)
    atomic_write_file_cas(target / DUMP, json.dumps(dump, ensure_ascii=False, separators=(",", ":")))
    return {"map": map_id, "objects": len(dump["objects"])}


# ---- analysis: layers, rasterised surfaces, pieces, rectangles ------------------------------------------

class Grid:
    def __init__(self, x0: float, z0: float, x1: float, z1: float, cell: float):
        while ((x1 - x0) / cell) * ((z1 - z0) / cell) > MAX_CELLS:
            cell *= 2
        self.cell, self.x0, self.z0 = cell, x0, z0
        self.w = int(math.ceil((x1 - x0) / cell)) + 1
        self.h = int(math.ceil((z1 - z0) / cell)) + 1

    def fill_tri(self, out: set, a, b, c) -> None:
        cs = self.cell
        xs, zs = (a[0], b[0], c[0]), (a[1], b[1], c[1])
        i0 = max(0, int((min(xs) - self.x0) / cs))
        i1 = min(self.w - 1, int((max(xs) - self.x0) / cs))
        j0 = max(0, int((min(zs) - self.z0) / cs))
        j1 = min(self.h - 1, int((max(zs) - self.z0) / cs))
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            return
        for j in range(j0, j1 + 1):
            pz = self.z0 + (j + 0.5) * cs
            for i in range(i0, i1 + 1):
                px = self.x0 + (i + 0.5) * cs
                l1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (pz - c[1])) / d
                l2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (pz - c[1])) / d
                if l1 >= -1e-9 and l2 >= -1e-9 and l1 + l2 <= 1 + 1e-9:
                    out.add(j * self.w + i)

    def pieces(self, cells: set) -> List[set]:
        left, out, w = set(cells), [], self.w
        while left:
            start = left.pop()
            piece, queue = {start}, deque([start])
            while queue:
                c = queue.popleft()
                i = c % w
                for n in (c - w, c + w, c - 1 if i > 0 else -1, c + 1 if i < w - 1 else -1):
                    if n in left:
                        left.discard(n)
                        piece.add(n)
                        queue.append(n)
            out.append(piece)
        return out

    def box(self, cells: Iterable[int]) -> List[float]:
        cs, w = self.cell, self.w
        i = [c % w for c in cells]
        j = [c // w for c in cells]
        return [round(self.x0 + min(i) * cs, 2), round(self.z0 + min(j) * cs, 2),
                round(self.x0 + (max(i) + 1) * cs, 2), round(self.z0 + (max(j) + 1) * cs, 2)]

    def rects(self, piece: set, min_area: float, limit: int = 16) -> List[List[float]]:
        """Largest axis-aligned rectangles that cover the piece, biggest first."""
        cs, w = self.cell, self.w
        out: List[List[float]] = []
        total = left = len(piece)
        if not left:
            return out
        i_s, j_s = [c % w for c in piece], [c // w for c in piece]
        i0, j0 = min(i_s), min(j_s)
        width, height = max(i_s) - i0 + 1, max(j_s) - j0 + 1
        rows = [bytearray(width) for _ in range(height)]
        for i, j in zip(i_s, j_s):
            rows[j - j0][i - i0] = 1
        while left and len(out) < limit:
            heights = [0] * width
            best = (0, 0, 0, 0, 0)  # area, left, top, width, height
            bits = [int.from_bytes(row, "little") for row in rows] + [0]
            for j, row in enumerate(rows):
                heights = [h + 1 if v else 0 for h, v in zip(heights, row)]
                if not bits[j] & ~bits[j + 1]:   # every rectangle that ends here goes on in the next row
                    continue
                stack: List[Tuple[int, int]] = []   # where a rectangle of this height begins; columns of one height are one step
                was = -1
                for k, hk in enumerate(heights):
                    if hk == was:
                        continue
                    was, start = hk, k
                    while stack and stack[-1][1] >= hk:
                        start, hh = stack.pop()
                        if hh * (k - start) > best[0]:
                            best = (hh * (k - start), start, j - hh + 1, k - start, hh)
                    stack.append((start, hk))
                while stack:
                    start, hh = stack.pop()
                    if hh * (width - start) > best[0]:
                        best = (hh * (width - start), start, j - hh + 1, width - start, hh)
            area, bi, bj, bw, bh = best
            if not area or area * cs * cs < min_area:
                break
            for row in rows[bj:bj + bh]:
                row[bi:bi + bw] = bytes(bw)
            left -= area
            out.append([round(self.x0 + (i0 + bi) * cs, 2), round(self.z0 + (j0 + bj) * cs, 2),
                        round(self.x0 + (i0 + bi + bw) * cs, 2), round(self.z0 + (j0 + bj + bh) * cs, 2)])
            if left <= total * 0.03:
                break
        return out


def _r(v: float, d: int = 2) -> float:
    return round(v + 0.0, d)


def _tris2(tris: Sequence[float]):
    for k in range(0, len(tris) - 8, 9):
        yield (tris[k], tris[k + 2]), (tris[k + 3], tris[k + 5]), (tris[k + 6], tris[k + 8]), (tris[k + 1] + tris[k + 4] + tris[k + 7]) / 3


def one_body(obj: Dict[str, Any]) -> str:
    """A mesh with hard edges falls into its faces: each is told as a part of its own. ``hull`` - they are one thing as wide as its hull
    (a rock), ``parts`` - one thing of another shape (a coast, a fence round a yard), "" - truly many things in one mesh."""
    boxes = obj.get("islands") or []
    if len(boxes) < 2:
        return ""
    if max(_touching(boxes)) < 0.98 * len(boxes):     # a face or two may hang in the air
        return ""
    ring, (x0, _y0, z0, x1, _y1, z1) = obj.get("hull") or [], obj["bounds"]
    cell = max(x1 - x0, z1 - z0) / 48
    if len(ring) < 3 or cell <= 0:
        return "parts"
    on = [b for b in boxes if (b[3] - b[0]) * (b[5] - b[2]) < 0.9 * (x1 - x0) * (z1 - z0)]
    if len(on) < len(boxes) and sum(n > 1 for n in _touching(on)) > 1:     # benches on one slab: the slab joins them, it does not make them one
        return ""
    taken = {(i, k) for b in boxes for i in range(int((b[0] - x0) / cell), int((b[3] - x0) / cell) + 1) for k in range(int((b[2] - z0) / cell), int((b[5] - z0) / cell) + 1)}
    inside_ = [(i, k) for i in range(int((x1 - x0) / cell) + 1) for k in range(int((z1 - z0) / cell) + 1) if contains(ring, x0 + (i + 0.5) * cell, z0 + (k + 0.5) * cell)]
    return "hull" if sum(c in taken for c in inside_) >= 0.9 * len(inside_) else "parts"


def _touching(boxes: List[List[float]], near: float = 0.02, long: int = 24) -> List[int]:
    """How many boxes there are in every heap of those that touch, [0] - there are none. The few longest are looked at apart: a board as long
    as the whole fence would make every one of them a neighbour of every other."""
    if not boxes:
        return [0]
    by_width = sorted(range(len(boxes)), key=lambda i: boxes[i][3] - boxes[i][0])
    longest, order = by_width[-long:], sorted(by_width[:-long], key=lambda i: boxes[i][0])
    starts, wide = [boxes[i][0] for i in order], max((boxes[i][3] - boxes[i][0] for i in order), default=0) + near
    left, sizes = set(range(len(boxes))), []
    while left:
        todo, size = [left.pop()], 0
        while todo:
            at = todo.pop()
            a, size = boxes[at], size + 1
            for i in [*order[bisect_left(starts, a[0] - wide):bisect_right(starts, a[3] + near)], *longest]:
                b = boxes[i]
                if i in left and a[0] <= b[3] + near and b[0] <= a[3] + near and a[2] <= b[5] + near and b[2] <= a[5] + near and a[1] <= b[4] + near and b[1] <= a[4] + near:
                    left.discard(i)
                    todo.append(i)
        sizes.append(size)
    return sizes


def _bits(row: int) -> Iterable[int]:
    while row:
        low = row & -row
        yield low.bit_length() - 1
        row ^= low


def edge_of(boxes: List[List[float]]) -> List[List[float]]:
    """The line round everything the boxes cover together, seen from above, in pieces ``[x0, z0, x1, z1]``."""
    xs, zs = sorted({v for b in boxes for v in (b[0], b[3])}), sorted({v for b in boxes for v in (b[2], b[5])})
    at_x, at_z = {v: n for n, v in enumerate(xs)}, {v: n for n, v in enumerate(zs)}
    rows = [0] * len(zs)                       # what is covered between two lines, a bit for every square; over the last line there is nothing
    for b in boxes:
        across = (1 << at_x[b[3]]) - (1 << at_x[b[0]])
        for j in range(at_z[b[2]], at_z[b[5]]):
            rows[j] |= across
    out, begun, below = [], {}, 0
    for j, row in enumerate(rows):
        ends = list(_bits((row ^ below) ^ ((row ^ below) << 1)))
        out += [[xs[a], zs[j], xs[b], zs[j]] for a, b in zip(ends[::2], ends[1::2])]
        sides = set(_bits(row ^ (row << 1)))
        out += [[xs[i], zs[begun.pop(i)], xs[i], zs[j]] for i in [i for i in begun if i not in sides]]
        for i in sides:
            begun.setdefault(i, j)
        below = row
    return out


def contains(polygon: Sequence[Sequence[float]], x: float, z: float) -> bool:
    odd = False
    for (ax, az), (bx, bz) in zip(polygon, [*polygon[1:], *polygon[:1]]):
        if (az > z) != (bz > z) and x < (bx - ax) * (z - az) / (bz - az) + ax:
            odd = not odd
    return odd


def _cluster(boxes: List[List[float]], gap: float) -> List[List[float]]:
    """Merge island boxes that touch within ``gap`` in X/Z (one lamp = its pole, arm and shade)."""
    boxes = [list(b) for b in boxes]
    merged = True
    while merged:
        merged = False
        out: List[List[float]] = []
        for b in boxes:
            for o in out:
                if b[0] <= o[3] + gap and o[0] <= b[3] + gap and b[2] <= o[5] + gap and o[2] <= b[5] + gap:
                    o[0], o[1], o[2] = min(o[0], b[0]), min(o[1], b[1]), min(o[2], b[2])
                    o[3], o[4], o[5] = max(o[3], b[3]), max(o[4], b[4]), max(o[5], b[5])
                    merged = True
                    break
            else:
                out.append(b)
        boxes = out
    return boxes


def analyse(dump: Dict[str, Any], rules: Dict[str, Any], cell: float = 0.25) -> Dict[str, Any]:
    layers = rules["layers"]
    shape = {l["id"]: l.get("shape", "outline") for l in layers}
    objects = dump.get("objects") or []
    view, by_group = [], {}
    xs, zs = [], []
    for i, obj in enumerate(objects):
        b = obj.get("bounds")
        if not (isinstance(b, list) and len(b) == 6):
            continue
        layer = classify(obj, rules)
        group = group_of(obj, rules)
        xs += [b[0], b[3]]
        zs += [b[2], b[5]]
        view.append({"i": i, "layer": layer, "group": group, **({"body": one_body(obj)} if obj.get("islands") else {})})
        by_group.setdefault(group, set()).add(layer)
    if not xs:
        raise WorldError("В выгрузке нет объектов с размерами")
    x0, z0, x1, z1 = min(xs), min(zs), max(xs), max(zs)
    street_like = {g for g, ls in by_group.items() if "road" in ls}
    houses = _houses(objects, [v for v in view if v["group"] not in street_like])
    asked = {h["group"] for h in houses}      # the squares of open country are asked for by nobody, and there are many of them
    grid = Grid(x0, z0, x1, z1, cell)
    cells: Dict[Tuple[str, str], set] = {}
    heights: Dict[Tuple[str, str], List[float]] = {}
    for v in view:
        obj = objects[v["i"]]
        if shape.get(v["layer"]) != "area" or not obj.get("tris") or v["layer"] not in AREA_LAYERS_FOR_LISTS and v["group"] not in asked:
            continue
        key = (v["layer"], v["group"])
        bucket = cells.setdefault(key, set())
        hs = heights.setdefault(key, [])
        for a, b, c, y in _tris2(obj["tris"]):
            grid.fill_tri(bucket, a, b, c)
            hs.append(y)


    def paved(g: str) -> float:
        return sum(len(cells.get((layer, g), ())) for layer in ("sidewalk", "path", "lot", "green")) * grid.cell ** 2
    own_house: Dict[str, Dict[str, Any]] = {}
    for h in houses:
        g = h["group"]
        if "road" not in by_group.get(g, ()) and paved(g) >= 10 and (g not in own_house or h["area"] > own_house[g]["area"]):
            own_house[g] = h
    lots_groups = set(own_house)

    def pieces_of(layer: str, groups: Iterable[str]) -> Tuple[set, List[set]]:
        union: set = set()
        for g in groups:
            union |= cells.get((layer, g), set())
        return union, grid.pieces(union)

    def y_of(layer, groups):
        hs = [h for g in groups for h in heights.get((layer, g), [])]
        return _r(sorted(hs)[len(hs) // 2]) if hs else None

    street_groups = [g for g in by_group if g not in lots_groups]
    lists: Dict[str, List[Dict[str, Any]]] = {}
    street_cells: set = set()
    for layer in AREA_LAYERS_FOR_LISTS:
        union, pieces = pieces_of(layer, street_groups)
        street_cells |= union
        rows = []
        for n, piece in enumerate(sorted(pieces, key=len, reverse=True), 1):
            area = len(piece) * grid.cell ** 2
            if area < 2:
                continue
            rows.append({"id": f"{layer}-{n}", "layer": layer, "box": grid.box(piece), "area": _r(area, 1),
                         "rects": grid.rects(piece, 2.0)})
        lists[layer] = rows
    lots = []
    for g in sorted(lots_groups):
        boxes = [objects[v["i"]]["bounds"] for v in view if v["group"] == g]
        house = own_house[g]
        lot = {"group": g, "box": [_r(min(b[0] for b in boxes)), _r(min(b[2] for b in boxes)),
                                   _r(max(b[3] for b in boxes)), _r(max(b[5] for b in boxes))],
               "house": house["box"], "house_id": house["id"], "house_top": house["top"],
               "ground": y_of("sidewalk", [g]), "drives": []}
        for layer in ("sidewalk", "path", "road"):
            for piece in grid.pieces(cells.get((layer, g), set())):
                for rect in grid.rects(piece, 2.0, limit=24):
                    touch = _touch(grid, rect, street_cells, 1.0)
                    if touch is not None:
                        narrow = min(rect[2] - rect[0], rect[3] - rect[1])
                        lot["drives"].append({"rect": rect, "size": [_r(rect[2] - rect[0], 1), _r(rect[3] - rect[1], 1)],
                                              "touch": touch, "kind": "drive" if narrow >= DRIVE_MIN_WIDTH else "path"})
        lots.append(lot)
    points: Dict[str, List[Dict[str, Any]]] = {}
    for v in view:
        obj = objects[v["i"]]
        if shape.get(v["layer"]) != "point":
            continue
        boxes = _cluster(obj["islands"], 0.3) if obj.get("islands") else [obj["bounds"]]
        for b in boxes:
            points.setdefault(v["layer"], []).append(
                {"name": obj.get("name"), "group": v["group"], "x": _r((b[0] + b[3]) / 2), "z": _r((b[2] + b[5]) / 2),
                 "y": _r(b[1]), "top": _r(b[4]), "r": _r(max(b[3] - b[0], b[5] - b[2]) / 2)})
    for light in dump.get("lights") or []:
        p = light.get("pos") or [0, 0, 0]
        near = [q for q in points.get("light", []) if abs(q["x"] - p[0]) < 1.0 and abs(q["z"] - p[2]) < 1.0]
        if not near:
            points.setdefault("light", []).append({"name": light.get("name"), "group": "", "x": _r(p[0]), "z": _r(p[2]),
                                                   "y": _r(p[1]), "top": _r(p[1]), "r": 0.3, "source": light.get("type")})
    for kind, pts in points.items():  # inside a house: a lamp of a room, a pot plant — drawn small, listed apart
        for p in pts:
            for h in houses:
                b = h["box"]
                if b[0] <= p["x"] <= b[2] and b[1] <= p["z"] <= b[3]:
                    p["inside"] = h["id"]
                    break
    for v in _seas(objects, view):
        v["under"] = True
    counts: Dict[str, int] = {}
    for v in view:
        counts[v["layer"]] = counts.get(v["layer"], 0) + 1
    return {"version": ANALYSIS_VERSION, "source": dump.get("source") or {}, "cell": grid.cell,
            "bounds": [_r(x0), _r(z0), _r(x1), _r(z1)],
            "layers": [{"id": l["id"], "title": l.get("title", l["id"]), "color": l.get("color", "#888888"),
                        "shape": l.get("shape", "outline"), "count": counts.get(l["id"], 0)} for l in layers],
            "objects": view, "lots": lots, "houses": houses, "roads": lists.get("road", []), "walks": lists.get("sidewalk", []),
            "paths": lists.get("path", []), "draw_order": rules.get("draw_order") or [l["id"] for l in layers],
            "points": points}


def _spread(obj: Dict[str, Any]) -> float:
    """How many square metres the object covers from above: by its triangles, else by its outline."""
    if obj.get("tris"):
        return sum(abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2 for a, b, c, _y in _tris2(obj["tris"]))
    hull = obj.get("hull") or []
    return abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(hull, [*hull[1:], *hull[:1]]))) / 2


def _seas(objects: List[Dict[str, Any]], view: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The water the land stands in: as wide as the land itself and lower than its top. It is drawn before the land, or the
    island would be under it; a lake or a river is narrower than the land it lies on, so it stays over it."""
    land = [objects[v["i"]] for v in view if v["layer"] in LAND_LAYERS]
    wide, top = sum(_spread(o) for o in land), max((o["bounds"][4] for o in land), default=0.0)
    if not wide:
        return []
    return [v for v in view if v["layer"] == "water" and objects[v["i"]]["bounds"][4] < top and _spread(objects[v["i"]]) >= wide * 0.8]


def _houses(objects: List[Dict[str, Any]], view: List[Dict[str, Any]], gap: float = 0.3,
            min_area: float = 20.0) -> List[Dict[str, Any]]:
    """Buildings found by geometry: parts of the building layer that touch in X/Z make one house."""
    parts = [(objects[v["i"]]["bounds"], v["group"]) for v in view if v["layer"] == "building"]
    # one mesh across the whole district (gutters of all houses merged) would glue every house together
    parts = [p for p in parts if (p[0][3] - p[0][0]) * (p[0][5] - p[0][2]) <= MAX_HOUSE_PART]
    parts.sort(key=lambda p: p[0][0])
    parent = list(range(len(parts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    active: List[int] = []
    for i, (b, _g) in enumerate(parts):
        active = [k for k in active if parts[k][0][3] + gap >= b[0]]
        for k in active:
            o = parts[k][0]
            if b[2] <= o[5] + gap and o[2] <= b[5] + gap:
                parent[find(i)] = find(k)
        active.append(i)
    clusters: Dict[int, List[int]] = {}
    for i in range(len(parts)):
        clusters.setdefault(find(i), []).append(i)
    out = []
    for members in clusters.values():
        bs = [parts[i][0] for i in members]
        box = [_r(min(b[0] for b in bs)), _r(min(b[2] for b in bs)), _r(max(b[3] for b in bs)), _r(max(b[5] for b in bs))]
        area = (box[2] - box[0]) * (box[3] - box[1])
        if area < min_area:
            continue
        weight: Dict[str, float] = {}
        for i in members:
            b, g = parts[i]
            weight[g] = weight.get(g, 0.0) + (b[3] - b[0]) * (b[5] - b[2])
        group = max(weight, key=lambda k: weight[k])
        out.append({"group": group, "box": box, "area": _r(area, 1), "top": _r(max(b[4] for b in bs)),
                    "base": _r(min(b[1] for b in bs)), "parts": len(members)})
    out.sort(key=lambda h: (-h["box"][3], h["box"][0]))
    for n, h in enumerate(out, 1):
        h["id"] = f"house-{n}"
    return out


def _touch(grid: Grid, rect: List[float], other: set, reach: float) -> Optional[List[float]]:
    cs, w = grid.cell, grid.w
    i0 = int((rect[0] - reach - grid.x0) / cs)
    i1 = int((rect[2] + reach - grid.x0) / cs)
    j0 = int((rect[1] - reach - grid.z0) / cs)
    j1 = int((rect[3] + reach - grid.z0) / cs)
    hit = []
    for j in range(max(0, j0), min(grid.h, j1 + 1)):
        for i in range(max(0, i0), min(w, i1 + 1)):
            if (j * w + i) in other:
                hit.append((grid.x0 + (i + 0.5) * cs, grid.z0 + (j + 0.5) * cs))
    if not hit:
        return None
    return [_r(sum(h[0] for h in hit) / len(hit)), _r(sum(h[1] for h in hit) / len(hit))]


# ---- derived files, cached by the dump's content --------------------------------------------------------

def build(companion: Path, map_id: str, force: bool = False) -> Dict[str, Any]:
    """Analysis of the map's dump (``out/analysis.json``), rebuilt when the dump or the rules change."""
    folder = map_dir(companion, map_id)
    dump_path = folder / DUMP
    if not dump_path.is_file():
        raise WorldError(f"У карты {map_id} нет выгрузки {DUMP}")
    rules = load_rules(companion)
    said = [{k: v for k, v in layer.items() if not k.startswith("_")} for layer in rules.get("layers") or []]   # what is made of the words has another order in every process
    rules_sha = hashlib.sha256(json.dumps(said, default=str, sort_keys=True).encode()).hexdigest()[:16]
    sha = sha256_file(dump_path)
    out = folder / "out"
    cached = _read_json(out / "analysis.json")
    if (not force and cached and cached.get("dump_sha256") == sha and cached.get("rules") == rules_sha
            and cached.get("version") == ANALYSIS_VERSION):
        return cached
    dump = read_dump(dump_path)
    result = analyse(dump, rules)
    result.update({"map": map_id, "dump_sha256": sha, "rules": rules_sha, "built_at": now()})
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_file_cas(out / "analysis.json", json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    from . import world_render
    world_render.write_outputs(folder, dump, result)
    return result


def view_data(companion: Path, map_id: str) -> Dict[str, Any]:
    """Everything the Studio's map needs: analysis plus the shapes of objects, instances, catalog, edits.

    The part made from the dump is kept in ``out/view.json`` until the dump or the analysis changes."""
    analysis = build(companion, map_id)
    folder = map_dir(companion, map_id)
    key = f"{analysis.get('dump_sha256')}:{analysis.get('rules')}:{analysis.get('version')}:{taken_key(folder)}"
    cached = _read_json(folder / "out" / "view.json")
    if cached and cached.get("key") == key:
        view = cached["view"]
    else:
        view = _view_of_dump(scene_of(folder), analysis)
        atomic_write_file_cas(folder / "out" / "view.json",
                              json.dumps({"key": key, "view": view}, ensure_ascii=False, separators=(",", ":")))
    screen = {l["id"]: l.get("screen") for l in load_rules(companion)["layers"]}  # colours of the dark screen are not a part of the reading
    view["analysis"]["layers"] = [dict(l, screen=screen.get(l["id"])) for l in view["analysis"]["layers"]]
    edits, edits_sha = read_edits(companion, map_id)
    return dict(view, edits=edits, edits_sha256=edits_sha, report=_read_json(folder / REPORT))


def _view_of_dump(dump: Dict[str, Any], analysis: Dict[str, Any]) -> Dict[str, Any]:
    objects = dump["objects"]
    shapes = []
    shape_of = {l["id"]: l["shape"] for l in analysis["layers"]}
    for v in analysis["objects"]:
        obj = objects[v["i"]]
        row = {"id": obj.get("id"), "name": obj.get("name"), "path": obj.get("path"), "layer": v["layer"],
               "group": v["group"], "b": obj.get("bounds"), "inst": obj.get("instance")}
        if v.get("under"):
            row["under"] = True
        if shape_of.get(v["layer"]) == "area" and obj.get("tris"):
            row["tris"] = [t for k, t in enumerate(obj["tris"]) if k % 3 != 1]
            row["ty"] = [round(t, 2) for t in obj["tris"][1::3]]  # heights of the vertices: the ground under a point
        elif obj.get("islands") and v.get("body") == "parts" and shape_of.get(v["layer"]) != "area" and (edge := edge_of(obj["islands"])):
            row["edge"] = edge      # faces of one thing: no lines between them
        elif obj.get("islands") and v.get("body") != "hull":
            row["islands"] = [[b[0], b[2], b[3], b[5]] for b in obj["islands"]]
            if v.get("body"):
                row["one"] = True
        else:
            row["hull"] = obj.get("hull")
        shapes.append(row)
    shapes += [{"id": o.get("id"), "name": o.get("name"), "path": o.get("path"), "layer": o.get("layer") or "prop", "group": o.get("group") or "", "b": o["bounds"], "inst": o.get("instance"), "hull": o.get("hull")}
               for o in objects if o.get("away")]
    return {"analysis": {k: v for k, v in analysis.items() if k != "objects"}, "shapes": shapes,
            "points": dump.get("points") or [], "instances": dump.get("instances") or [], "lights": dump.get("lights") or [], "catalog": dump.get("catalog") or []}


# ---- edits: the way back --------------------------------------------------------------------------------

def read_edits(companion: Path, map_id: str) -> Tuple[Dict[str, Any], str]:
    path = map_dir(companion, map_id) / EDITS
    if not path.is_file():
        return {"format": EDITS_FORMAT, "version": VERSION, "edits": []}, ""
    raw = path.read_bytes()
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except ValueError as exc:
        raise WorldError(f"edits.json не читается: {exc}") from None
    return doc, hashlib.sha256(raw).hexdigest()


def _num(value, name, lo=-1e5, hi=1e5) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise WorldError(f"{name}: нужно число от {lo:g} до {hi:g}")
    return float(value)


def known_things(companion: Path, map_id: str) -> Tuple[List[str], Dict[str, Any]]:
    """Ids of things, and samples with their sizes, told besides the dump (``things.json``): the plan of a house names its furniture one by one."""
    houses = (_read_json(map_dir(companion, map_id) / THINGS) or {}).get("houses")
    rows = [h for h in houses.values() if isinstance(h, dict)] if isinstance(houses, dict) else []
    samples = [h.get("catalog") for h in rows]
    return [str(k) for h in rows for k in h.get("targets") or {}], {str(k): c[k] if isinstance(c, dict) else None for c in samples for k in c or []}


def check_edits(doc: Dict[str, Any], dump: Optional[Dict[str, Any]] = None, known: Iterable[str] = (), samples: Iterable[str] = ()) -> Dict[str, Any]:
    """A clean edits document or a WorldError naming the first wrong edit.

    ``known`` are targets besides those of the dump: of the edits saved before (an object removed by them is gone from a
    newer dump) and of the plans of houses; ``samples`` - prefabs besides the catalog of the dump."""
    if not isinstance(doc, dict):
        raise WorldError("Правки — не объект")
    edits = doc.get("edits")
    if not isinstance(edits, list) or len(edits) > MAX_EDITS:
        raise WorldError(f"Правки: нужен список edits, не длиннее {MAX_EDITS}")
    ids = {str(o.get("id")) for o in (dump or {}).get("objects", [])} | {str(o.get("id")) for o in (dump or {}).get("instances", [])}
    ids |= {str(k) for k in known}
    catalog = {str(c.get("id")) for c in (dump or {}).get("catalog", [])} | {str(k) for k in samples}
    seen, out = set(), []
    for n, e in enumerate(edits, 1):
        where = f"Правка {n}"
        if not isinstance(e, dict):
            raise WorldError(f"{where}: не объект")
        eid, op = e.get("id"), e.get("op")
        if not isinstance(eid, str) or not EDIT_ID.match(eid) or eid in seen:
            raise WorldError(f"{where}: id нужен уникальный, латиница и цифры")
        seen.add(eid)
        if op not in OPS:
            raise WorldError(f"{where}: op — одно из {', '.join(OPS)}")
        clean: Dict[str, Any] = {"id": eid, "op": op}
        note = e.get("note")
        if note is not None:
            if not isinstance(note, str) or len(note) > 500:
                raise WorldError(f"{where}: note — строка до 500 знаков")
            clean["note"] = note
        if op in ("place", "move"):
            clean["x"] = _num(e.get("x"), f"{where}: x")
            clean["z"] = _num(e.get("z"), f"{where}: z")
            clean["yaw"] = _num(e.get("yaw", 0), f"{where}: yaw", -3600, 3600)
            clean["ground"] = bool(e.get("ground", True))
            if not clean["ground"]:
                clean["y"] = _num(e.get("y"), f"{where}: y")
        if op == "place":
            prefab = e.get("prefab")
            for part, low, high in (("stub", 0.05, 50), ("size", 0.001, 500)):   # stub - a plain box until there is a model; size - as big as the plan shows it
                if e.get(part) is not None:
                    if not isinstance(e[part], list) or len(e[part]) != 3:
                        raise WorldError(f"{where}: {part} — ширина, высота и глубина в метрах")
                    clean[part] = [_num(v, f"{where}: {part}", low, high) for v in e[part]]
            if "stub" in clean:
                if prefab or not str(e.get("name") or "").strip():
                    raise WorldError(f"{where}: заглушке нужно название вещи (name), образца (prefab) у неё нет")
                clean.pop("size", None)
            elif not isinstance(prefab, str) or not prefab or len(prefab) > 400 or (dump is not None and prefab not in catalog):
                raise WorldError(f"{where}: prefab — образец из каталога выгрузки, а если модели нет — stub: [ширина, высота, глубина] и name")
            else:
                clean["prefab"] = prefab
            if e.get("name") is not None:
                clean["name"] = str(e["name"])[:120]
            if e.get("scale", 1) != 1:
                clean["scale"] = _num(e["scale"], f"{where}: scale", 0.05, 20)
            if e.get("centre"):  # the model's own origin is anywhere: it is stood by the middle of its bottom
                clean["centre"] = True
        if op in ("move", "remove"):
            target = e.get("target")
            if not isinstance(target, str) or not target or (dump is not None and target not in ids):
                raise WorldError(f"{where}: target — id объекта из выгрузки")
            clean["target"] = target
        if op in ("road", "platform", "ramp"):
            pts = e.get("points")
            if not isinstance(pts, list) or len(pts) % 2 or not 4 <= len(pts) <= MAX_POINTS * 2:
                raise WorldError(f"{where}: points — плоский список x,z не меньше двух точек")
            clean["points"] = [_num(v, f"{where}: точка") for v in pts]
            mat = e.get("material_from")
            if mat is not None:
                if not isinstance(mat, str) or (dump is not None and mat not in ids):
                    raise WorldError(f"{where}: material_from — id объекта из выгрузки")
                clean["material_from"] = mat
        if op == "road":
            if e.get("kind", "road") not in ROAD_KINDS:
                raise WorldError(f"{where}: kind — одно из {', '.join(ROAD_KINDS)}")
            clean["kind"] = e.get("kind", "road")
            clean["width"] = _num(e.get("width", 6), f"{where}: width", 0.2, 60)
            clean["lift"] = _num(e.get("lift", 0.03), f"{where}: lift", 0, 2)
        if op == "platform":
            if len(clean["points"]) < 6:
                raise WorldError(f"{where}: площадке нужно не меньше трёх точек")
            clean["top"] = _num(e.get("top"), f"{where}: top")
        if op == "ramp":
            if len(clean["points"]) != 4:
                raise WorldError(f"{where}: пандусу нужны две точки — начало и конец")
            clean["width"] = _num(e.get("width", 3), f"{where}: width", 0.2, 60)
            clean["y_from"] = _num(e.get("y_from"), f"{where}: y_from")
            clean["y_to"] = _num(e.get("y_to"), f"{where}: y_to")
        out.append(clean)
    return {"format": EDITS_FORMAT, "version": VERSION, "edits": out}


NOT_GROUND = ("building", "fence")


class GroundIndex:
    """Heights of the ground surfaces of a dump (area layers, not roofs or fences) in 4-metre buckets."""

    def __init__(self, dump: Dict[str, Any], analysis: Dict[str, Any], cell: float = 4.0):
        shape = {l["id"]: l.get("shape") for l in analysis.get("layers") or []}
        self.cell: float = cell
        self.map: Dict[Tuple[int, int], List[Tuple[float, ...]]] = {}
        objects = dump.get("objects") or []
        for v in analysis.get("objects") or []:
            obj = objects[v["i"]] if v["i"] < len(objects) else {}
            if shape.get(v["layer"]) != "area" or v["layer"] in NOT_GROUND or not obj.get("tris"):
                continue
            t = obj["tris"]
            for k in range(0, len(t) - 8, 9):
                tri = tuple(t[k:k + 9])
                xs, zs = (tri[0], tri[3], tri[6]), (tri[2], tri[5], tri[8])
                for i in range(math.floor(min(xs) / cell), math.floor(max(xs) / cell) + 1):
                    for j in range(math.floor(min(zs) / cell), math.floor(max(zs) / cell) + 1):
                        self.map.setdefault((i, j), []).append(tri)

    def at(self, x: float, z: float) -> Optional[float]:
        best = None
        for ax, ay, az, bx, by, bz, cx, cy, cz in self.map.get((math.floor(x / self.cell), math.floor(z / self.cell)), ()):
            d = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
            if not d:
                continue
            l1 = ((bz - cz) * (x - cx) + (cx - bx) * (z - cz)) / d
            l2 = ((cz - az) * (x - cx) + (ax - cx) * (z - cz)) / d
            if l1 < -1e-6 or l2 < -1e-6 or l1 + l2 > 1 + 1e-6:
                continue
            y = l1 * ay + l2 * by + (1 - l1 - l2) * cy
            if best is None or y > best:
                best = y
        return best


def _samples(dump: Dict[str, Any], analysis: Dict[str, Any]) -> Dict[str, str]:
    """The biggest surface of each area layer: whose material a new road, sidewalk or platform takes."""
    objects = dump.get("objects") or []
    best: Dict[str, Tuple[float, str]] = {}
    for v in analysis.get("objects") or []:
        obj = objects[v["i"]] if v["i"] < len(objects) else {}
        b = obj.get("bounds")
        if not obj.get("tris") or not b or str(obj.get("name") or "").startswith(EDIT_PREFIX):
            continue
        area = (b[3] - b[0]) * (b[5] - b[2])
        if area > best.get(v["layer"], (0.0, ""))[0]:
            best[v["layer"]] = (area, str(obj.get("id")))
    return {k: v[1] for k, v in best.items()}


def _ground_hints(clean: Dict[str, Any], ground: GroundIndex, samples: Optional[Dict[str, str]] = None, homes: Optional[Dict[str, Sequence[float]]] = None) -> None:
    """``ground_y`` of an edit: the map's ground under each of its points, for an engine without a collider there;
    ``over`` of a thing that is moved: how high over the ground it is where it stands now (``homes``), and will be.
    A surface without ``material_from`` gets the biggest surface of its layer as the sample."""
    for e in clean["edits"]:
        home = (homes or {}).get(str(e.get("target"))) if e["op"] == "move" and e.get("ground") else None
        under = ground.at(home[0], home[2]) if home else None
        if under is not None:
            e["over"] = round(home[1] - under, 3)
        if samples and e["op"] in ("road", "platform", "ramp") and not e.get("material_from"):
            layer = e.get("kind", "road") if e["op"] == "road" else "sidewalk"
            sample = samples.get(layer) or samples.get("sidewalk")
            if sample:
                e["material_from"] = sample
        if e["op"] in ("place", "move"):
            pts = [(e["x"], e["z"])] if e.get("ground") else []
        elif e["op"] in ("road", "platform", "ramp"):
            p = e["points"]
            pts = [(p[k], p[k + 1]) for k in range(0, len(p), 2)]
        else:
            pts = []
        ys = [ground.at(x, z) for x, z in pts]
        known = sorted(y for y in ys if y is not None)
        if known:
            mid = known[len(known) // 2]
            e["ground_y"] = [round(mid if y is None else y, 3) for y in ys]


def _sizes(clean: Dict[str, Any], dump: Optional[Dict[str, Any]], samples: Dict[str, Any]) -> None:
    """``size`` of a placed thing: as the plan shows it. The engine brings the model to it, whatever scale it was imported with."""
    known = {**samples, **{str(c.get("id")): c.get("size") for c in (dump or {}).get("catalog", [])}}
    for e in clean["edits"]:
        size = known.get(e.get("prefab") or "") if e["op"] == "place" else None
        if isinstance(size, list) and len(size) == 3 and all(isinstance(v, (int, float)) and v > 0 for v in size):
            e["size"] = [float(v) for v in size]


def save_edits(companion: Path, map_id: str, doc: Dict[str, Any], base_sha256: Optional[str], who: str) -> Dict[str, Any]:
    """Write the map's edits after checking them against its dump; ``base_sha256`` guards a concurrent writer.

    Each edit gets ``ground_y`` - the ground under its points by the map - so the engine can stand things on
    a lawn that has no collider; the engine prefers its own surface near that height."""
    folder = map_dir(companion, map_id)
    dump_path = folder / DUMP
    dump = scene_of(folder) if dump_path.is_file() else None
    before = (_read_json(folder / EDITS) or {}).get("edits") or []
    targets, samples = known_things(companion, map_id)
    was = [e for e in before if isinstance(e, dict)]
    clean = check_edits(doc, dump, [*targets, *(e["target"] for e in was if e.get("target"))], [*samples, *(e["prefab"] for e in was if e.get("prefab"))])
    if dump is not None:
        analysis = build(companion, map_id)
        _ground_hints(clean, GroundIndex(dump, analysis), _samples(dump, analysis), {str(o.get("id")): o["pos"] for part in ("objects", "instances") for o in dump.get(part) or [] if o.get("pos")})
    _sizes(clean, dump, samples)
    clean["based_on"] = {"dump_sha256": sha256_file(dump_path) if dump else None,
                         "exported_at": ((dump or {}).get("source") or {}).get("exported_at")}
    clean["saved_at"], clean["saved_by"] = now(), who
    from ..core.exceptions import OptimisticLockError
    try:
        sha = atomic_write_file_cas(folder / EDITS, json.dumps(clean, ensure_ascii=False, indent=1) + "\n",
                                    expected_sha256=base_sha256)
    except OptimisticLockError:
        raise EditsConflict("Правки уже изменил кто-то другой после того, как их прочитали: перечитайте и повторите") from None
    if dump is not None:
        _remember_taken(folder, dump, analysis, clean["edits"])
    return {"sha256": sha, "edits": len(clean["edits"])}


def look(companion: Path, map_id: str, region: Optional[Sequence[float]] = None, hide: Sequence[str] = ()) -> Dict[str, Any]:
    """For an agent: the list (of a region, if given) and the path of the map image of that region."""
    from . import world_render
    analysis = build(companion, map_id)
    folder = map_dir(companion, map_id)
    lines = world_render.summary_lines(analysis, region)
    image = folder / "out" / "map.png"
    if region or hide:
        if region and (len(region) != 4 or region[2] <= region[0] or region[3] <= region[1]):
            raise WorldError("Область: x0, z0, x1, z1 — левый нижний и правый верхний угол в метрах")
        dump = read_dump(folder / DUMP)
        name = "view-" + hashlib.sha256(json.dumps([region, sorted(hide)]).encode()).hexdigest()[:12] + ".png"
        try:
            world_render.render(dump, analysis, region, None, hide).save(folder / "out" / name)
            image = folder / "out" / name
        except ImportError:
            image = None
    edits, sha = read_edits(companion, map_id)
    report = _read_json(folder / REPORT) or {}
    return {"text": "\n".join(lines), "image": str(image) if image and image.is_file() else None,
            "edits": len(edits.get("edits") or []), "edits_sha256": sha,
            "applied": {k: report.get(k) for k in ("applied_at", "applied", "failed")} if report else None}
