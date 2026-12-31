"""A finished character as FBX: engines that do not read GLB of themselves take the model, its bones, its face and its movements from there.

The file is written straight from the GLB (binary FBX 7.4), number for number: metres, Y up, looking along Z, no turned or scaled node over the
bones. The pictures lie beside it under names an artist knows. What FBX has no place for — springs, the numbers of a modern material — is told
in ``lost``, not dropped in silence."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from ..motion_studio import glb_utils
from . import body as bodies

SECOND = 46186158000        # ticks of the clock of the format
RATE = 30                   # frames a second a turn is written with: the curves of the format are angles, and between far keys they go another way
HEADER = b"Kaydara FBX Binary  \x00\x1a\x00"
# Marks at the end and at the beginning every reader looks for; they belong to the time «1970-01-01 10:00:00:000».
FILE_ID = bytes.fromhex("28b32aebb624ccc2bfc8b02aa92bfcf1")
FOOT_ID = bytes.fromhex("fabcab09d0c8d466b176fb831cf7267e")
FOOT = bytes.fromhex("f85a8c6adef5d97eece90ce3758f290b")
BORN = "1970-01-01 10:00:00:000"
VERSION = 7400
LINEAR = 4
WIDE = 3.0              # degrees between two keys of a turn, no more
SLIP = 0.02             # degrees a turn half-way between two keys may be off the real one
JUMP = 1e-4             # seconds a jump takes


# ---------- the tree of the format ----------

class Long(int):
    """A number of eight bytes: names of objects and times."""


class Node(NamedTuple):
    name: str
    values: Tuple[Any, ...] = ()
    inner: Tuple["Node", ...] = ()
    block: bool = False     # ends as a list even when nothing is in it


def _value(v: Any) -> bytes:
    if isinstance(v, np.ndarray):
        kind = {"f8": b"d", "f4": b"f", "i4": b"i", "i8": b"l"}[v.dtype.str[1:]]
        data = np.ascontiguousarray(v).tobytes()
        tight = zlib.compress(data, 1)
        return kind + struct.pack("<III", v.size, 1, len(tight)) + tight
    if isinstance(v, bool):
        return b"C" + struct.pack("<?", v)
    if isinstance(v, Long):
        return b"L" + struct.pack("<q", v)
    if isinstance(v, int):
        return b"I" + struct.pack("<i", v)
    if isinstance(v, float):
        return b"D" + struct.pack("<d", v)
    if isinstance(v, bytes):
        return b"R" + struct.pack("<I", len(v)) + v
    data = str(v).encode("utf-8")
    return b"S" + struct.pack("<I", len(data)) + data


def _packed(node: Node, at: int) -> bytes:
    name, values = node.name.encode("ascii"), b"".join(_value(v) for v in node.values)
    head = 13 + len(name)
    inner, end = [], at + head + len(values)
    for one in node.inner:
        inner.append(_packed(one, end))
        end += len(inner[-1])
    if node.inner or node.block:
        inner.append(b"\0" * 13)
        end += 13
    return struct.pack("<IIIB", end, len(node.values), len(values), len(name)) + name + values + b"".join(inner)


def packed(nodes: Sequence[Node]) -> bytes:
    out = bytearray(HEADER + struct.pack("<I", VERSION))
    for node in nodes:
        out += _packed(node, len(out))
    out += b"\0" * 13 + FOOT_ID + b"\0" * 4
    out += b"\0" * ((-len(out) % 16) or 16)
    return bytes(out + struct.pack("<I", VERSION) + b"\0" * 120 + FOOT)


def _p(name: str, kind: str, label: str, flags: str, *values: Any) -> Node:
    return Node("P", (name, kind, label, flags, *values))


def _of(name: str, kind: str) -> str:
    return f"{name}\0\1{kind}"


# ---------- numbers ----------

def angles(turn: np.ndarray) -> np.ndarray:
    """3×3 turns as degrees about X, then Y, then Z."""
    y = np.arcsin(np.clip(-turn[..., 2, 0], -1, 1))
    flat = np.abs(turn[..., 2, 0]) > 1 - 1e-9          # looks straight up or down: X and Z are one turn there
    x = np.where(flat, np.arctan2(-turn[..., 1, 2], turn[..., 1, 1]), np.arctan2(turn[..., 2, 1], turn[..., 2, 2]))
    z = np.where(flat, 0.0, np.arctan2(turn[..., 1, 0], turn[..., 0, 0]))
    return np.degrees(np.stack([x, y, z], -1))


def _smooth(rows: np.ndarray) -> np.ndarray:
    """Angles that go on from one another: of the two ways to say a turn the nearer one is taken, and no full circle is jumped over."""
    out = rows.copy()
    for i in range(1, len(out)):
        x, y, z = rows[i]
        ways = [np.array(w) + 360 * np.round((out[i - 1] - w) / 360) for w in ((x, y, z), (x + 180, 180 - y, z + 180))]
        out[i] = min(ways, key=lambda w: float(np.abs(w - out[i - 1]).sum()))
    return out


def _apart(m: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A matrix as a place, angles and a scale."""
    size = np.linalg.norm(m[:3, :3], axis=0)
    if np.linalg.det(m[:3, :3]) < 0:
        size = size * [-1, 1, 1]
    return m[:3, 3], angles(m[:3, :3] / np.where(size == 0, 1, size)), size


def _between(a: np.ndarray, b: np.ndarray, t: np.ndarray) -> np.ndarray:
    dot = (a * b).sum(-1, keepdims=True)
    b, dot = np.where(dot < 0, -b, b), np.minimum(np.abs(dot), 1.0)
    angle = np.arccos(dot)
    far = np.sin(angle) > 1e-6
    s = np.where(far, np.sin(angle), 1)
    out = np.where(far, np.sin((1 - t) * angle) / s * a + np.sin(t * angle) / s * b, a + (b - a) * t)
    return out / np.linalg.norm(out, axis=-1, keepdims=True)


def _keys(times: np.ndarray, rows: np.ndarray, way: str, turns: bool) -> Tuple[np.ndarray, np.ndarray]:
    """The keys of a channel as they are, with more of them where the line between two keys is not a straight one here."""
    if way == "CUBICSPLINE":
        rows = rows.reshape(len(times), 3, -1)
    if len(times) < 2:
        return times, rows[:, 1] if way == "CUBICSPLINE" else rows
    if way == "STEP":       # it stands until the next key: not every reader knows curves that jump
        held = np.maximum(times[1:] - JUMP, (times[1:] + times[:-1]) / 2)
        return np.insert(times, np.arange(1, len(times)), held), np.insert(rows, np.arange(1, len(times)), rows[:-1], axis=0)
    if way == "LINEAR" and not turns:
        return times, rows

    def at(more: np.ndarray) -> np.ndarray:
        k = np.clip(np.searchsorted(times, more, "right") - 1, 0, len(times) - 2)
        long = np.maximum(times[k + 1] - times[k], 1e-9)[:, None]
        t = (more - times[k])[:, None] / long
        if way == "LINEAR":
            return _between(rows[k], rows[k + 1], t)
        out = (2 * t ** 3 - 3 * t ** 2 + 1) * rows[k, 1] + long * (t ** 3 - 2 * t ** 2 + t) * rows[k, 2] + (3 * t ** 2 - 2 * t ** 3) * rows[k + 1, 1] + long * (t ** 3 - t ** 2) * rows[k + 1, 0]
        return out / np.linalg.norm(out, axis=1, keepdims=True) if turns else out

    more = np.unique(np.concatenate([times, *(np.linspace(a, b, max(2, int(np.ceil((b - a) * RATE - 1e-3)) + 1)) for a, b in zip(times[:-1], times[1:]))]))
    values = at(more)
    for _ in range(8 if turns else 0):       # a quick turn gets as many as it needs, and so does one that gathers speed
        half = (more[1:] + more[:-1]) / 2
        off = lambda a, b: np.degrees(2 * np.arccos(np.clip(np.abs((a * b).sum(1)), 0, 1)))  # noqa: E731
        far = np.flatnonzero((off(values[1:], values[:-1]) > WIDE) | (off(at(half), _between(values[:-1], values[1:], np.full((len(half), 1), 0.5))) > SLIP))
        if not len(far):
            break
        more = np.insert(more, far + 1, half[far])
        values = at(more)
    return more, values


# ---------- pictures ----------

def _picture(doc: Dict[str, Any], binary: bytes, info: Optional[Dict[str, Any]]) -> Tuple[Optional[bytes], str]:
    """The bytes of the picture a material names, and how its file ends."""
    if not info:
        return None, ""
    texture = doc["textures"][info["index"]]
    source = texture.get("source", next((e["source"] for e in (texture.get("extensions") or {}).values() if isinstance(e, dict) and "source" in e), None))
    image = doc["images"][source] if source is not None else {}
    if "bufferView" not in image:
        return None, ""
    view = doc["bufferViews"][image["bufferView"]]
    start = int(view.get("byteOffset", 0))
    data = bytes(binary[start:start + int(view["byteLength"])])
    return data, ".jpg" if data[:2] == b"\xff\xd8" else ".png" if data[:4] == b"\x89PNG" else ".webp" if data[8:12] == b"WEBP" else ".img"


def _grey(data: bytes, channel: int, factor: float) -> bytes:
    """One channel of a picture (blue, green, red) by itself."""
    import cv2

    seen = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)[..., channel]
    return cv2.imencode(".png", np.clip(seen * factor, 0, 255).astype("u1"))[1].tobytes()


# ---------- the file ----------

class _File:
    def __init__(self) -> None:
        self.objects: List[Node] = []
        self.links: List[Node] = []
        self.last = 1000

    def add(self, sort: str, name: str, kind: str, sub: str, *inner: Node) -> Long:
        self.last += 1
        self.objects.append(Node(sort, (Long(self.last), _of(name, kind), sub), tuple(inner), sort in ("AnimationStack", "AnimationLayer")))
        return Long(self.last)

    def link(self, child: int, parent: int, slot: str = "") -> None:
        self.links.append(Node("C", ("OP" if slot else "OO", Long(child), Long(parent), *([slot] if slot else []))))


def _layer(sort: str, name: str, over: str, by: str, *data: Node) -> Node:
    return Node(sort, (0,), (Node("Version", (101,)), Node("Name", (name,)), Node("MappingInformationType", (over,)), Node("ReferenceInformationType", (by,)), *data))


class _Points:
    """The points of a mesh as this format has them. GLB tears a point wherever the picture on the skin has a seam; here a corner of a face has
    its own place in the picture and its own way to look, so the torn ones are one point again: an editor of meshes opens a whole skin.
    ``of``: which point a row of GLB is, ``row``: a row of every point. Points that move apart — two lips on one line — stay two, and so do the
    two sides of a sheet, which look opposite ways."""

    def __init__(self, prims: List[Dict[str, Any]]) -> None:
        self.starts = np.cumsum([0, *(len(p["at"]) for p in prims)])
        at = np.concatenate([p["at"] for p in prims])
        self.size = max(float(np.ptp(at, axis=0).max(initial=0)), 1e-9)
        same = self._same([self._whole(at)])
        if all(p.get("normal") is not None for p in prims):
            normal = np.concatenate([p["normal"] for p in prims])
            first = np.unique(same, return_index=True)[1]
            same = self._same([same[:, None], ((normal * normal[first][same]).sum(1) < 0)[:, None]])
        for k in range(max(len(p["targets"]) for p in prims)):
            move = np.concatenate([p["targets"][k].get("POSITION", np.zeros_like(p["at"])) if k < len(p["targets"]) else np.zeros_like(p["at"]) for p in prims])
            if move.any():
                same = self._same([same[:, None], self._whole(move)])
        if "joints" in prims[0]:
            joints, weights = (np.concatenate([p[k] for p in prims]) for k in ("joints", "weights"))
            joints = np.where(weights > 0, joints, -1)
            order = np.argsort(joints, axis=1, kind="stable")
            same = self._same([same[:, None], np.take_along_axis(joints, order, 1), np.round(np.take_along_axis(weights, order, 1) * 1000)])
        self.row, self.of = np.unique(same, return_index=True)[1], same

    def _whole(self, rows: np.ndarray) -> np.ndarray:
        return np.round(rows / (self.size * 1e-6))

    @staticmethod
    def _same(columns: List[np.ndarray]) -> np.ndarray:
        return np.unique(np.concatenate([c.astype(np.int64) for c in columns], 1), axis=0, return_inverse=True)[1].ravel()


def _surface(file: _File, name: str, prims: List[Dict[str, Any]], points: _Points) -> Long:
    """One mesh of all the primitives of a mesh of GLB."""
    at = np.concatenate([p["at"] for p in prims])[points.row]
    faces = np.concatenate([p["faces"] + s for p, s in zip(prims, points.starts)])
    ends = points.of[faces]
    ends[:, 2] = ~ends[:, 2]        # the last corner of a face is marked so
    corners, layers = faces.reshape(-1), []
    all_of = lambda key: all(p.get(key) is not None for p in prims)
    if all_of("normal"):
        layers.append(_layer("LayerElementNormal", "", "ByPolygonVertex", "Direct", Node("Normals", (np.concatenate([p["normal"] for p in prims])[corners].astype("<f8"),))))
    if any(p.get("uv") is not None for p in prims):
        uv = np.concatenate([p["uv"] if p.get("uv") is not None else np.zeros((len(p["at"]), 2)) for p in prims])
        layers.append(_layer("LayerElementUV", "UVMap", "ByPolygonVertex", "IndexToDirect", Node("UV", (np.stack([uv[:, 0], 1 - uv[:, 1]], 1).astype("<f8"),)), Node("UVIndex", (corners.astype("<i4"),))))
    if any(p.get("colour") is not None for p in prims):
        colour = np.concatenate([p["colour"] if p.get("colour") is not None else np.ones((len(p["at"]), 4)) for p in prims])
        layers.append(_layer("LayerElementColor", "Color", "ByPolygonVertex", "IndexToDirect", Node("Colors", (colour.astype("<f8"),)), Node("ColorIndex", (corners.astype("<i4"),))))
    slots = np.concatenate([np.full(len(p["faces"]), p["slot"]) for p in prims])
    layers.append(_layer("LayerElementMaterial", "", "ByPolygon", "IndexToDirect", Node("Materials", (slots.astype("<i4"),))))
    ident = file.add("Geometry", name, "Geometry", "Mesh", Node("Properties70", (), (), True), Node("GeometryVersion", (124,)), Node("Vertices", (at.astype("<f8"),)),
                     Node("PolygonVertexIndex", (ends.astype("<i4"),)), *layers,
                     Node("Layer", (0,), (Node("Version", (100,)), *(Node("LayerElement", (), (Node("Type", (one.name,)), Node("TypedIndex", (0,)))) for one in layers))))
    return ident


def _shapes(file: _File, surface: Long, name: str, prims: List[Dict[str, Any]], points: _Points, names: List[str]) -> List[Long]:
    """The shapes of a face: only the points that move are kept."""
    if not names:
        return []
    holder, out = file.add("Deformer", name, "Deformer", "BlendShape", Node("Version", (100,))), []
    file.link(holder, surface)
    for k, title in enumerate(names):
        where, off, turned = [], [], []
        for p, start in zip(prims, points.starts):
            if k >= len(p["targets"]) or "POSITION" not in p["targets"][k]:
                continue
            move = p["targets"][k]["POSITION"]
            bent = p["targets"][k].get("NORMAL", np.zeros_like(move))
            some = np.flatnonzero((np.abs(move).max(1) > 0) | (np.abs(bent).max(1) > 1e-6))
            where.append(some + start); off.append(move[some]); turned.append(bent[some])
        where, off, turned = (np.concatenate(v) if v else np.zeros(s) for v, s in ((where, 0), (off, (0, 3)), (turned, (0, 3))))
        where, one = np.unique(points.of[where.astype(int)], return_index=True)
        off, turned = off[one], turned[one]
        if not len(where):          # a shape that does nothing still has its name
            where, off, turned = np.zeros(1), np.zeros((1, 3)), np.zeros((1, 3))
        shape = file.add("Geometry", title, "Geometry", "Shape", Node("Version", (100,)), Node("Indexes", (where.astype("<i4"),)), Node("Vertices", (off.astype("<f8"),)), Node("Normals", (turned.astype("<f8"),)))
        channel = file.add("Deformer", title, "SubDeformer", "BlendShapeChannel", Node("Version", (100,)), Node("Properties70", (), (_p("DeformPercent", "Number", "", "A", 0.0),)),
                           Node("DeformPercent", (0.0,)), Node("FullWeights", (np.array([100.0]),)))
        file.link(channel, holder); file.link(shape, channel)
        out.append(channel)
    return out


def _skin(file: _File, surface: Long, name: str, prims: List[Dict[str, Any]], points: _Points, back: np.ndarray, bones: List[Long], titles: List[str]) -> None:
    joints, weights = (np.concatenate([p[k] for p in prims])[points.row] for k in ("joints", "weights"))
    point = np.repeat(np.arange(len(joints)), joints.shape[1])
    skin = file.add("Deformer", name, "Deformer", "Skin", Node("Version", (101,)), Node("Link_DeformAcuracy", (50.0,)), Node("SkinningType", ("Linear",)))
    file.link(skin, surface)
    led, much = joints.reshape(-1), weights.reshape(-1)
    order = np.argsort(led, kind="stable")
    order = order[much[order] > 0]
    edge = np.searchsorted(led[order], np.arange(len(bones) + 1))
    for k, bone in enumerate(bones):
        mine = order[edge[k]:edge[k + 1]]
        cluster = file.add("Deformer", titles[k], "SubDeformer", "Cluster", Node("Version", (100,)), Node("UserData", ("", "")),
                           *([Node("Indexes", (point[mine].astype("<i4"),)), Node("Weights", (much[mine].astype("<f8"),))] if len(mine) else []),
                           Node("Transform", (back[k].T.reshape(-1).astype("<f8"),)), Node("TransformLink", (np.linalg.inv(back[k]).T.reshape(-1).astype("<f8"),)))
        file.link(cluster, skin); file.link(bone, cluster)


def _model(file: _File, name: str, kind: str, m: np.ndarray) -> Long:
    at, turn, size = _apart(m)
    return file.add("Model", name, "Model", kind, Node("Version", (232,)), Node("Properties70", (), (
        _p("InheritType", "enum", "", "", 1), _p("DefaultAttributeIndex", "int", "Integer", "", 0),
        *(_p(f"Lcl {n}", f"Lcl {n}", "", "A", *map(float, v)) for n, v in (("Translation", at), ("Rotation", turn), ("Scaling", size))))),
        Node("Shading", (True,)), Node("Culling", ("CullingOff",)))


def _materials(file: _File, doc: Dict[str, Any], binary: bytes, folder: Path, stem: str) -> Tuple[List[Long], List[str]]:
    """Every material with its colour and its relief; the pictures are laid beside the file, those the format has no slot for too."""
    out, laid, had = [], [], {}
    many = len(doc.get("materials") or []) > 1
    for i, m in enumerate(doc.get("materials") or [{}]):
        pbr, title = m.get("pbrMetallicRoughness") or {}, str(m.get("name") or f"material_{i + 1}")
        colour, glow = [float(v) for v in pbr.get("baseColorFactor", [1, 1, 1, 1])], [float(v) for v in m.get("emissiveFactor", [0, 0, 0])]
        skin = pbr.get("baseColorTexture")
        if not skin and m.get("emissiveTexture"):       # a figure that is lit by itself: its look is there
            skin, colour = m["emissiveTexture"], [1.0, 1.0, 1.0, colour[3]]
        ident = file.add("Material", title, "Material", "", Node("Version", (102,)), Node("ShadingModel", ("phong",)), Node("MultiLayer", (0,)), Node("Properties70", (), (
            _p("DiffuseColor", "Color", "", "A", *colour[:3]), _p("DiffuseFactor", "Number", "", "A", 1.0), _p("EmissiveColor", "Color", "", "A", *(glow if m.get("emissiveTexture") is None else [0.0] * 3)),
            _p("SpecularColor", "Color", "", "A", 0.2, 0.2, 0.2), _p("SpecularFactor", "Number", "", "A", 0.0), _p("Opacity", "double", "Number", "", colour[3] if m.get("alphaMode") == "BLEND" else 1.0))))
        base = f"{stem}_{i + 1}" if many else stem

        def lay(info: Optional[Dict[str, Any]], what: str) -> Optional[Tuple[str, bytes]]:
            data, end = _picture(doc, binary, info)
            if data is None:
                return None
            if (data, what) not in had:
                had[(data, what)] = (f"{base}_{what}{end}", data)
                (folder / had[(data, what)][0]).write_bytes(data)
                laid.append(had[(data, what)][0])
            return had[(data, what)]

        for info, what, slot in ((skin, "basecolor", "DiffuseColor"), (m.get("normalTexture"), "normal", "NormalMap")):
            got = lay(info, what)
            if not got:
                continue
            clip = file.add("Video", got[0], "Video", "Clip", Node("Type", ("Clip",)), Node("Properties70", (), (_p("Path", "KString", "XRefUrl", "", got[0]),)),
                            Node("UseMipMap", (0,)), Node("Filename", (got[0],)), Node("RelativeFilename", (got[0],)))
            texture = file.add("Texture", got[0], "Texture", "", Node("Type", ("TextureVideoClip",)), Node("Version", (202,)), Node("TextureName", (_of(got[0], "Texture"),)),
                               Node("Properties70", (), (_p("UVSet", "KString", "", "", "UVMap"), _p("UseMaterial", "bool", "", "", 1))), Node("Media", (_of(got[0], "Video"),)),
                               Node("FileName", (got[0],)), Node("RelativeFilename", (got[0],)), Node("Texture_Alpha_Source", ("None",)))
            file.link(texture, ident, slot); file.link(clip, texture)
        data, _ = _picture(doc, binary, pbr.get("metallicRoughnessTexture"))
        if data is not None and (data, "rough") not in had:
            had[(data, "rough")] = ("", b"")
            for what, channel, factor in (("roughness", 1, float(pbr.get("roughnessFactor", 1))), ("metallic", 0, float(pbr.get("metallicFactor", 1)))):
                (folder / f"{base}_{what}.png").write_bytes(_grey(data, channel, factor))
                laid.append(f"{base}_{what}.png")
        out.append(ident)
    return out, laid


def _clips(file: _File, doc: Dict[str, Any], binary: bytes, models: Dict[int, Long], channels: Dict[int, List[List[Long]]]) -> List[str]:
    read, names = lambda i: glb_utils.read_accessor(doc, binary, i).astype(float), []
    for n, clip in enumerate(doc.get("animations") or []):
        name = str(clip.get("name") or f"clip_{n + 1}")
        curves, long = [], 0.0
        for ch in clip["channels"]:
            node, path, sampler = ch["target"].get("node"), ch["target"].get("path"), clip["samplers"][ch["sampler"]]
            way, times = sampler.get("interpolation", "LINEAR"), read(sampler["input"]).reshape(-1)
            rows = read(sampler["output"])
            long = max(long, float(times.max(initial=0)))
            if path == "weights":
                for own in channels.get(node, []):
                    keys, table = _keys(times, rows if way == "CUBICSPLINE" else rows.reshape(len(times), -1), way, False)
                    curves += [(own[k], "DeformPercent", ("DeformPercent",), keys, table[:, k:k + 1] * 100) for k in range(min(len(own), table.shape[1])) if np.ptp(table[:, k]) > 1e-6 or abs(table[0, k]) > 1e-6]
                continue
            if node not in models or path not in ("translation", "rotation", "scale"):
                continue
            times, rows = _keys(times, rows, way, path == "rotation")
            if path == "rotation":
                rows = _smooth(angles(glb_utils._quat_matrix(rows)))
            curves.append((models[node], {"translation": "Lcl Translation", "rotation": "Lcl Rotation", "scale": "Lcl Scaling"}[path], ("X", "Y", "Z"), times, rows))
        if not curves:
            continue
        end = Long(round(long * SECOND))
        stack = file.add("AnimationStack", name, "AnimStack", "", Node("Properties70", (), (*(_p(k, "KTime", "Time", "", v) for k, v in (("LocalStart", Long(0)), ("LocalStop", end), ("ReferenceStart", Long(0)), ("ReferenceStop", end))),)))
        layer = file.add("AnimationLayer", name, "AnimLayer", "")
        file.link(layer, stack)
        for owner, slot, axes, times, rows in curves:
            knot = file.add("AnimationCurveNode", slot.replace("Lcl ", "")[0] if len(axes) == 3 else slot, "AnimCurveNode", "", Node("Properties70", (), tuple(_p(f"d|{a}", "Number", "", "A", float(rows[0, k])) for k, a in enumerate(axes))))
            file.link(knot, layer); file.link(knot, owner, slot)
            ticks = np.round(times * SECOND).astype("<i8")
            for k, a in enumerate(axes):
                curve = file.add("AnimationCurve", "", "AnimCurve", "", Node("Default", (float(rows[0, k]),)), Node("KeyVer", (4008,)), Node("KeyTime", (ticks,)), Node("KeyValueFloat", (rows[:, k].astype("<f4"),)),
                                 Node("KeyAttrFlags", (np.array([LINEAR], "<i4"),)), Node("KeyAttrDataFloat", (np.zeros(4, "<f4"),)), Node("KeyAttrRefCount", (np.array([len(ticks)], "<i4"),)))
                file.link(curve, knot, f"d|{a}")
        names.append(name)
    return names


def write(source: Path, folder: Path, stem: str = "character") -> Dict[str, Any]:
    """``source`` as ``<stem>.fbx`` in ``folder`` with its pictures; tells what lies there and what the format had no place for."""
    doc, binary = glb_utils.split_glb(Path(source).read_bytes())
    nodes, up = doc.get("nodes") or [], bodies._tree(doc)
    joints = {j for s in doc.get("skins") or [] for j in s["joints"]}
    held = {p for j in joints for p in _above(j, up)}
    file, folder = _File(), Path(folder)
    looks, laid = _materials(file, doc, binary, folder, stem)
    title = lambda i: str(nodes[i].get("name") or f"node_{i}")
    models: Dict[int, Long] = {}
    for i, node in enumerate(nodes):        # a skinned mesh stands in the scene by itself, whatever node it hung on
        bone = i in joints or i in held and any(p in joints for p in _above(i, up))
        if bone or "mesh" not in node or node.get("children"):
            if not bone and "mesh" in node and "skin" in node and not node.get("children"):
                continue
            models[i] = _model(file, title(i) if bone or "mesh" not in node else f"{title(i)}_place", "LimbNode" if bone else "Null", glb_utils._node_local_matrix(node))
            sort = ("LimbNode", "Skeleton") if bone else ("Null", "Null")
            file.link(file.add("NodeAttribute", title(i), "NodeAttribute", sort[0], Node("TypeFlags", (sort[1],))), models[i])
    channels: Dict[int, List[List[Long]]] = {}
    count = {"meshes": 0, "points": 0, "triangles": 0, "shapes": 0}
    for i, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        mesh, prims, slots = doc["meshes"][node["mesh"]], [], []
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            if prim.get("mode", 4) != 4 or "POSITION" not in attrs:
                continue
            rows = {n: glb_utils.read_accessor(doc, binary, a).astype(float) for n, a in attrs.items()}
            faces = glb_utils.read_accessor(doc, binary, prim["indices"]).reshape(-1).astype(np.int64) if "indices" in prim else np.arange(len(rows["POSITION"]))
            look = prim.get("material", 0)
            if look not in slots:
                slots.append(look)
            tint = rows.get("COLOR_0")
            one = {"at": rows["POSITION"], "faces": faces[:len(faces) // 3 * 3].reshape(-1, 3), "normal": rows.get("NORMAL"), "uv": rows.get("TEXCOORD_0"), "slot": slots.index(look),
                   "colour": np.pad(tint, ((0, 0), (0, 4 - tint.shape[1])), constant_values=1.0) if tint is not None else None,
                   "targets": [{n: glb_utils.read_accessor(doc, binary, a).astype(float) for n, a in t.items()} for t in prim.get("targets") or []]}
            if "skin" in node:
                one["joints"], one["weights"] = bodies._led(rows) if "JOINTS_0" in rows else (np.zeros((len(one["at"]), 1), np.int64), np.zeros((len(one["at"]), 1)))
            prims.append(one)
        if not prims:
            continue
        if "skin" in node:
            wide = max(p["joints"].shape[1] for p in prims)
            for p in prims:
                p["joints"], p["weights"] = (np.pad(p[k], ((0, 0), (0, wide - p[k].shape[1]))) for k in ("joints", "weights"))
        own = models.get(i)
        model = _model(file, title(i), "Mesh", np.eye(4) if "skin" in node or own else glb_utils._node_local_matrix(node))
        points = _Points(prims)
        surface = _surface(file, title(i), prims, points)
        file.link(surface, model)
        for look in slots:
            file.link(looks[look], model)
        if "skin" in node:
            file.link(model, 0)
        elif own:
            file.link(model, own)
        else:
            models[i] = model
        names = [str(n) for n in (mesh.get("extras") or {}).get("targetNames") or []]
        many = max(len(p["targets"]) for p in prims)
        moves = _shapes(file, surface, title(i), prims, points, [names[k] if k < len(names) else f"shape_{k + 1}" for k in range(many)])
        channels.setdefault(i, []).append(moves)
        count["shapes"] += len(moves)
        if "skin" in node:
            skin = doc["skins"][node["skin"]]
            back = glb_utils.read_accessor(doc, binary, skin["inverseBindMatrices"]).astype(float).reshape(-1, 4, 4).transpose(0, 2, 1) if "inverseBindMatrices" in skin else np.tile(np.eye(4), (len(skin["joints"]), 1, 1))
            back[:, 3] = [0, 0, 0, 1]
            _skin(file, surface, title(i), prims, points, back, [models[j] for j in skin["joints"]], [title(j) for j in skin["joints"]])
            stand = [(model, np.eye(4)), *((models[j], np.linalg.inv(b)) for j, b in zip(skin["joints"], back))]
            file.add("Pose", title(i), "Pose", "BindPose", Node("Type", ("BindPose",)), Node("Version", (100,)), Node("NbPoseNodes", (len(stand),)),
                     *(Node("PoseNode", (), (Node("Node", (one,)), Node("Matrix", (m.T.reshape(-1).astype("<f8"),)))) for one, m in stand))
        count["meshes"], count["points"], count["triangles"] = count["meshes"] + 1, count["points"] + len(points.row), count["triangles"] + sum(len(p["faces"]) for p in prims)
    for i, model in models.items():
        over = up.get(i)
        while over is not None and over not in models:
            over = up.get(over)
        file.link(model, models[over] if over is not None else 0)
    clips = _clips(file, doc, binary, models, channels)
    (folder / f"{stem}.fbx").write_bytes(packed(_whole(file)))
    lost = [*(["качание (настройте его в движке)"] if any(n.startswith("VRMC_springBone") for n in doc.get("extensions") or {}) else []),
            *(["шероховатость и металл (картинки лежат рядом, назначьте их материалу)"] if any(n.endswith("_roughness.png") for n in laid) else [])]
    return {"file": f"{stem}.fbx", "pictures": laid, "clips": clips, "lost": lost, **count}


def _above(i: int, up: Dict[int, int]) -> List[int]:
    out = []
    while i in up:
        i = up[i]
        out.append(i)
    return out


def _whole(file: _File) -> List[Node]:
    kinds: Dict[str, int] = {}
    for one in file.objects:
        kinds[one.name] = kinds.get(one.name, 0) + 1
    axis = lambda name, way: (_p(f"{name}Axis", "int", "Integer", "", way), _p(f"{name}AxisSign", "int", "Integer", "", 1))
    told = Node("SceneInfo", (_of("GlobalInfo", "SceneInfo"), "UserData"), (Node("Type", ("UserData",)), Node("Version", (100,)), Node("MetaData", (), (Node("Version", (100,)), *(Node(k, ("",)) for k in ("Title", "Subject", "Author", "Keywords", "Revision", "Comment"))))))
    return [
        Node("FBXHeaderExtension", (), (Node("FBXHeaderVersion", (1003,)), Node("FBXVersion", (VERSION,)), Node("EncryptionType", (0,)),
             Node("CreationTimeStamp", (), tuple(Node(k, (v,)) for k, v in (("Version", 1000), ("Year", 1970), ("Month", 1), ("Day", 1), ("Hour", 10), ("Minute", 0), ("Second", 0), ("Millisecond", 0)))),
             Node("Creator", ("BuildBible",)), told)),
        Node("FileId", (FILE_ID,)), Node("CreationTime", (BORN,)), Node("Creator", ("BuildBible",)),
        Node("GlobalSettings", (), (Node("Version", (1000,)), Node("Properties70", (), (*axis("Up", 1), *axis("Front", 2), *axis("Coord", 0), *axis("OriginalUp", 1),
             _p("UnitScaleFactor", "double", "Number", "", 100.0), _p("OriginalUnitScaleFactor", "double", "Number", "", 100.0), _p("TimeMode", "enum", "", "", 6))))),
        Node("Documents", (), (Node("Count", (1,)), Node("Document", (Long(999), "Scene", "Scene"), (Node("Properties70", (), (_p("SourceObject", "object", "", ""), _p("ActiveAnimStackName", "KString", "", "", ""))), Node("RootNode", (Long(0),)))))),
        Node("References", (), (), True),
        Node("Definitions", (), (Node("Version", (100,)), Node("Count", (sum(kinds.values()) + 1,)), Node("ObjectType", ("GlobalSettings",), (Node("Count", (1,)),)),
             *(Node("ObjectType", (k,), (Node("Count", (n,)),)) for k, n in kinds.items()))),
        Node("Objects", (), tuple(file.objects)), Node("Connections", (), tuple(file.links)), Node("Takes", (), (Node("Current", ("",)),)),
    ]
