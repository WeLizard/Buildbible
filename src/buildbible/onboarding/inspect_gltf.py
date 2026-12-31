"""Numbers of a glTF 2.0 model, read on the server without a 3D library (U1.4).

The Studio viewer shows these numbers, and a job receipt can quote the same function, so the
window and the receipt agree. Only the JSON part of the file is parsed; the binary buffer is
never loaded: counts come from accessor ``count``, bounds from the ``min``/``max`` the format
requires on positions, clip lengths from the ``max`` of animation inputs. Picture sizes are read
from the first bytes of each image.

glTF units are metres. Bounds are taken in the rest pose: each mesh's position box moved by
its node's world transform (a skinned mesh is placed by its node too, which matches the bind
pose of the usual exporters).
"""
from __future__ import annotations

import base64
import json
import math
import struct
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterable, List, Optional, Tuple

GLB_MAGIC = b"glTF"
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
MAX_JSON_BYTES = 64 * 1024 * 1024
IMAGE_HEAD_BYTES = 512 * 1024
MAX_LISTED = 200  # names, clips and pictures listed in full up to this many

# Maximum value of normalized integer component types (KHR_mesh_quantization positions).
_NORMALIZED = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}

ResolveUri = Callable[[str], Optional[Path]]


class GltfError(ValueError):
    """The file is not a readable glTF 2.0 model."""


# ---- picture headers ------------------------------------------------------------------------

# A mesh packed by one of these is nothing without a reader of its own: read as it stands it is zeros or noise.
PACKED = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")


def packed_by(doc: Dict[str, Any]) -> str:
    """The packing without which the meshes of this document cannot be read, '' when they lie as they are."""
    asked = doc.get("extensionsRequired")
    return next((name for name in PACKED if isinstance(asked, list) and name in asked), "")


def image_size(head: bytes) -> Tuple[Optional[str], Optional[int], Optional[int]]:
    """(mime, width, height) from the first bytes of a picture; unknown parts are None."""
    if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= 24 and head[12:16] == b"IHDR":
        w, h = struct.unpack(">II", head[16:24])
        return "image/png", w, h
    if head.startswith(b"\xff\xd8"):
        return ("image/jpeg",) + _jpeg_size(head)
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP" and len(head) >= 30:
        kind = head[12:16]
        if kind == b"VP8 ":
            w, h = struct.unpack("<HH", head[26:30])
            return "image/webp", w & 0x3FFF, h & 0x3FFF
        if kind == b"VP8L" and len(head) >= 25:
            bits = int.from_bytes(head[21:25], "little")
            return "image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if kind == b"VP8X":
            return "image/webp", int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
        return "image/webp", None, None
    if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
        w, h = struct.unpack("<HH", head[6:10])
        return "image/gif", w, h
    if head.startswith(b"BM") and len(head) >= 26:
        w, h = struct.unpack("<ii", head[18:26])
        return "image/bmp", abs(w), abs(h)
    if head.startswith(b"\xabKTX 20\xbb\r\n\x1a\n") and len(head) >= 28:
        w, h = struct.unpack("<II", head[20:28])
        return "image/ktx2", w, h
    return None, None, None


def _jpeg_size(head: bytes) -> Tuple[Optional[int], Optional[int]]:
    i = 2
    while i + 9 < len(head):
        if head[i] != 0xFF:
            i += 1
            continue
        marker = head[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        length = struct.unpack(">H", head[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", head[i + 5:i + 9])
            return w, h
        i += 2 + length
    return None, None


# ---- file reading ---------------------------------------------------------------------------

def _read_document(f: BinaryIO, size: int) -> Tuple[Dict[str, Any], str, Optional[Tuple[int, int]]]:
    """(json, format, (bin offset, bin length) or None)."""
    head = f.read(12)
    if head[:4] == GLB_MAGIC:
        if len(head) < 12:
            raise GltfError("Файл GLB обрезан")
        version, length = struct.unpack("<II", head[4:12])
        if version != 2:
            raise GltfError(f"GLB версии {version}: читается только glTF 2.0")
        doc, binary = None, None
        offset = 12
        while offset + 8 <= min(length, size):
            f.seek(offset)
            chunk_len, chunk_type = struct.unpack("<II", f.read(8))
            if chunk_type == CHUNK_JSON and doc is None:
                if chunk_len > MAX_JSON_BYTES:
                    raise GltfError("Часть JSON в GLB слишком большая")
                doc = _parse_json(f.read(chunk_len))
            elif chunk_type == CHUNK_BIN and binary is None:
                binary = (offset + 8, chunk_len)
            offset += 8 + chunk_len + (-chunk_len % 4)
        if doc is None:
            raise GltfError("В GLB нет части JSON")
        return doc, "glb", binary
    if size > MAX_JSON_BYTES:
        raise GltfError("Файл glTF слишком большой для разбора")
    f.seek(0)
    return _parse_json(f.read(size)), "gltf", None


def _parse_json(raw: bytes) -> Dict[str, Any]:
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise GltfError(f"JSON модели не читается: {exc}") from None
    if not isinstance(doc, dict):
        raise GltfError("JSON модели — не объект")
    version = str((doc.get("asset") or {}).get("version", ""))
    if not version.startswith("2."):
        raise GltfError(f"glTF версии {version or '?'}: читается только 2.0")
    return doc


def _list(doc: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    value = doc.get(key)
    return [v if isinstance(v, dict) else {} for v in value] if isinstance(value, list) else []


def _at(items: List[Dict[str, Any]], index: Any) -> Optional[Dict[str, Any]]:
    return items[index] if isinstance(index, int) and 0 <= index < len(items) else None


# ---- transforms -----------------------------------------------------------------------------

Matrix = List[float]  # 4x4, column-major as in glTF
IDENTITY: Matrix = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def _mul(a: Matrix, b: Matrix) -> Matrix:
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
    return out


def _local(node: Dict[str, Any]) -> Matrix:
    m = node.get("matrix")
    if isinstance(m, list) and len(m) == 16:
        return [float(v) for v in m]
    t = node.get("translation") or [0, 0, 0]
    x, y, z, w = (node.get("rotation") or [0, 0, 0, 1])
    s = node.get("scale") or [1, 1, 1]
    rot = [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w),
           2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w),
           2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]
    return [rot[0] * s[0], rot[1] * s[0], rot[2] * s[0], 0.0,
            rot[3] * s[1], rot[4] * s[1], rot[5] * s[1], 0.0,
            rot[6] * s[2], rot[7] * s[2], rot[8] * s[2], 0.0,
            float(t[0]), float(t[1]), float(t[2]), 1.0]


def _apply(m: Matrix, p: Iterable[float]) -> Tuple[float, float, float]:
    x, y, z = p
    return (m[0] * x + m[4] * y + m[8] * z + m[12],
            m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


def _instances(doc: Dict[str, Any], nodes: List[Dict[str, Any]]) -> List[Tuple[int, Matrix]]:
    """(node index, world matrix) of every node of the shown scene; each node once, cycles ignored."""
    scenes = _list(doc, "scenes")
    scene = _at(scenes, doc.get("scene", 0)) or (scenes[0] if scenes else None)
    if scene is not None:
        roots = [i for i in scene.get("nodes") or [] if isinstance(i, int)]
    else:  # no scene: every node that is nobody's child is a root
        children = {c for n in nodes for c in n.get("children") or [] if isinstance(c, int)}
        roots = [i for i in range(len(nodes)) if i not in children]
    out: List[Tuple[int, Matrix]] = []
    seen = set()
    stack = [(i, IDENTITY) for i in reversed(roots)]
    while stack:
        index, parent = stack.pop()
        node = _at(nodes, index)
        if node is None or index in seen:
            continue
        seen.add(index)
        world = _mul(parent, _local(node))
        out.append((index, world))
        stack.extend((c, world) for c in reversed(node.get("children") or []) if isinstance(c, int))
    return out


# ---- the inspection -------------------------------------------------------------------------

def _triangles(primitive: Dict[str, Any], accessors: List[Dict[str, Any]]) -> Tuple[int, int]:
    """(triangles, vertices) of one primitive."""
    position = _at(accessors, (primitive.get("attributes") or {}).get("POSITION"))
    vertices = int(position.get("count", 0)) if position else 0
    indices = _at(accessors, primitive.get("indices"))
    n = int(indices.get("count", 0)) if indices else vertices
    mode = primitive.get("mode", 4)
    if mode == 4:
        return n // 3, vertices
    if mode in (5, 6):
        return max(n - 2, 0), vertices
    return 0, vertices  # points and lines draw no triangles


def _box(primitive: Dict[str, Any], accessors: List[Dict[str, Any]]) -> Optional[Tuple[List[float], List[float]]]:
    position = _at(accessors, (primitive.get("attributes") or {}).get("POSITION"))
    if not position:
        return None
    lo, hi = position.get("min"), position.get("max")
    if not (isinstance(lo, list) and isinstance(hi, list) and len(lo) == 3 and len(hi) == 3):
        return None
    scale = _NORMALIZED.get(position.get("componentType")) if position.get("normalized") else None
    if scale:
        return [max(v / scale, -1.0) for v in lo], [max(v / scale, -1.0) for v in hi]
    return [float(v) for v in lo], [float(v) for v in hi]


def _round(value: float, digits: int = 4) -> float:
    return 0.0 if value == 0 else round(value, digits)


def _read_at(path: Path, offset: int, length: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(length)


def _image_head(image: Dict[str, Any], doc: Dict[str, Any], path: Path, binary: Optional[Tuple[int, int]],
                resolve_uri: Optional[ResolveUri]) -> Tuple[str, Optional[bytes]]:
    """(where the picture lives, its first bytes or None when it cannot be read)."""
    uri = image.get("uri")
    if isinstance(uri, str):
        if uri.startswith("data:"):
            try:
                payload = uri.split(",", 1)[1]
                return "внутри файла", base64.b64decode(payload[: (IMAGE_HEAD_BYTES // 3) * 4], validate=False)
            except (IndexError, ValueError):
                return "внутри файла", None
        target = resolve_uri(uri) if resolve_uri else None
        if target is None:
            return "рядом с файлом (не прочитан)", None
        return "рядом с файлом", _read_at(target, 0, IMAGE_HEAD_BYTES)
    view = _at(_list(doc, "bufferViews"), image.get("bufferView"))
    if view is None:
        return "нет данных", None
    buffer = _at(_list(doc, "buffers"), view.get("buffer"))
    start, length = int(view.get("byteOffset", 0)), int(view.get("byteLength", 0))
    want = min(length, IMAGE_HEAD_BYTES)
    if buffer is not None and "uri" not in buffer and binary is not None and view.get("buffer") == 0:
        return "внутри файла", _read_at(path, binary[0] + start, want)
    if buffer is not None and isinstance(buffer.get("uri"), str):
        uri = buffer["uri"]
        if uri.startswith("data:"):
            try:
                data = base64.b64decode(uri.split(",", 1)[1])
                return "внутри файла", data[start:start + want]
            except (IndexError, ValueError):
                return "внутри файла", None
        target = resolve_uri(uri) if resolve_uri else None
        if target is not None:
            return "рядом с файлом", _read_at(target, start, want)
    return "рядом с файлом (не прочитан)", None


def _maps(doc: Dict[str, Any]) -> List[str]:
    """Which maps the materials of the model really have: a map is a picture given to its place in a material."""
    pictures, found = _list(doc, "textures"), set()
    for material in _list(doc, "materials"):
        surface = material.get("pbrMetallicRoughness") if isinstance(material.get("pbrMetallicRoughness"), dict) else {}
        for place, names in ((surface.get("baseColorTexture"), ("basecolor",)), (surface.get("metallicRoughnessTexture"), ("roughness", "metallic")),
                             (material.get("normalTexture"), ("normal",)), (material.get("occlusionTexture"), ("ao",)),
                             (material.get("emissiveTexture"), ("emission",))):
            if isinstance(place, dict) and _at(pictures, place.get("index")) is not None:
                found.update(names)
    return sorted(found)


def inspect_gltf(path: Path, resolve_uri: Optional[ResolveUri] = None) -> Dict[str, Any]:
    """Numbers of a .glb or .gltf file. ``resolve_uri`` maps a relative uri of the model (an
    external picture or buffer) to a checked file, or None when it may not be read. Whatever is wrong
    with the file is a GltfError: the document may hold anything in the place of a number or a list."""
    try:
        return _inspect(Path(path), resolve_uri)
    except GltfError:
        raise
    except (ValueError, TypeError, AttributeError, LookupError, OverflowError, RecursionError, struct.error) as exc:
        raise GltfError(f"Модель повреждена: {exc}") from exc


def _inspect(path: Path, resolve_uri: Optional[ResolveUri]) -> Dict[str, Any]:
    size = path.stat().st_size
    with open(path, "rb") as f:
        doc, fmt, binary = _read_document(f, size)

    accessors = _list(doc, "accessors")
    meshes = _list(doc, "meshes")
    nodes = _list(doc, "nodes")
    notes: List[str] = []

    placed = _instances(doc, nodes)
    mesh_uses = [(nodes[i]["mesh"], world) for i, world in placed
                 if isinstance(nodes[i].get("mesh"), int) and _at(meshes, nodes[i]["mesh"]) is not None]
    if not placed and meshes:  # nodes missing: count each mesh once, unplaced
        mesh_uses = [(i, IDENTITY) for i in range(len(meshes))]
        notes.append("в файле нет сцены: каждый меш посчитан один раз без расположения")

    triangles = vertices = primitives = 0
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    unbounded = 0
    for mesh_index, world in mesh_uses:
        for primitive in _list(meshes[mesh_index], "primitives"):
            t, v = _triangles(primitive, accessors)
            triangles += t
            vertices += v
            primitives += 1
            box = _box(primitive, accessors)
            if box is None:
                unbounded += 1
                continue
            (x0, y0, z0), (x1, y1, z1) = box
            for corner in ((x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)):
                p = _apply(world, corner)
                for k in range(3):
                    lo[k] = min(lo[k], p[k])
                    hi[k] = max(hi[k], p[k])
    if unbounded:
        notes.append(f"у {unbounded} частей нет рамки позиций: габарит без них")
    bounds = None
    if lo[0] != math.inf:
        bounds = {"min": [_round(v) for v in lo], "max": [_round(v) for v in hi],
                  "size": [_round(hi[k] - lo[k]) for k in range(3)], "unit": "m"}

    # Morph targets: per mesh, the most any of its primitives has (they must agree by the format).
    morph_meshes = 0
    morph_targets = 0
    morph_names: List[str] = []
    for mesh in meshes:
        count = max((len(p.get("targets") or []) for p in _list(mesh, "primitives")), default=0)
        if count:
            morph_meshes += 1
            morph_targets += count
            names = (mesh.get("extras") or {}).get("targetNames") if isinstance(mesh.get("extras"), dict) else None
            if isinstance(names, list):
                morph_names.extend(str(n) for n in names[:count])

    skins = _list(doc, "skins")
    bones = sorted({j for s in skins for j in s.get("joints") or [] if isinstance(j, int)})

    animations = []
    for n, anim in enumerate(_list(doc, "animations")):
        samplers = _list(anim, "samplers")
        duration = 0.0
        for sampler in samplers:
            acc = _at(accessors, sampler.get("input"))
            top = acc.get("max") if acc else None
            if isinstance(top, list) and top:
                duration = max(duration, float(top[0]))
        animations.append({"name": str(anim.get("name") or f"клип {n + 1}"), "duration_s": round(duration, 3),
                           "channels": len(_list(anim, "channels"))})

    materials = [str(m.get("name") or f"материал {i + 1}") for i, m in enumerate(_list(doc, "materials"))]
    textures = _list(doc, "textures")
    images = []
    for i, image in enumerate(_list(doc, "images")):
        where, head = _image_head(image, doc, path, binary, resolve_uri)
        mime, w, h = image_size(head) if head else (None, None, None)
        images.append({"name": str(image.get("name") or image.get("uri") or f"картинка {i + 1}")[:200],
                       "mime": mime or image.get("mimeType"), "width": w, "height": h, "where": where})

    outside = [str(row["uri"])[:200] for row in _list(doc, "buffers") + _list(doc, "images")
               if isinstance(row.get("uri"), str) and not row["uri"].startswith("data:")]

    asset = doc.get("asset") or {}
    result = {
        "format": fmt,
        "version": str(asset.get("version", "")),
        "generator": str(asset.get("generator", ""))[:200] or None,
        "scenes": len(_list(doc, "scenes")),
        "nodes": len(nodes),
        "meshes": len(meshes),
        "mesh_instances": len(mesh_uses),
        "primitives": primitives,
        "triangles": triangles,
        "vertices": vertices,
        "skins": len(skins),
        "bones": len(bones),
        "morph_targets": morph_targets,
        "morph_meshes": morph_meshes,
        "morph_target_names": morph_names[:MAX_LISTED],
        "animations": animations[:MAX_LISTED],
        "animation_count": len(animations),
        "bounds": bounds,
        "materials": materials[:MAX_LISTED],
        "material_count": len(materials),
        "maps": _maps(doc),
        "textures": len(textures),
        "images": images[:MAX_LISTED],
        "image_count": len(images),
        "outside": outside[:MAX_LISTED],  # files the model keeps beside itself: it is not whole without them
        "extensions_used": [str(e) for e in doc.get("extensionsUsed") or []],
        "extensions_required": [str(e) for e in doc.get("extensionsRequired") or []],
        "notes": notes,
    }
    return result
