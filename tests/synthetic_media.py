"""Small media files built in code for viewer tests and the viewer browser check (U1.4).

``build_glb`` makes a real, renderable glTF 2.0 binary: a ringed column skinned to three bones,
two morph targets, two animation clips and an embedded PNG texture. The numbers it should
yield are returned next to the bytes, so a test compares the inspection with what was built.
"""
from __future__ import annotations

import json
import math
import struct
import zlib
from typing import Any, Dict, List, Tuple


def png_bytes(width: int, height: int, pixel) -> bytes:
    """RGB PNG; ``pixel(x, y)`` gives (r, g, b)."""
    raw = b"".join(b"\x00" + b"".join(bytes(pixel(x, y)) for x in range(width)) for y in range(height))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def brick_png(size: int = 64, tint=(178, 92, 62)) -> bytes:
    """A seamless brick pattern: tiles 3x3 without visible seams."""
    def pixel(x, y):
        row = y // (size // 4)
        shift = (size // 4) if row % 2 else 0
        mortar = y % (size // 4) < 2 or (x + shift) % (size // 2) < 2
        if mortar:
            return (206, 200, 188)
        n = ((x * 7 + y * 13) % 17) - 8
        return tuple(max(0, min(255, c + n)) for c in tint)
    return png_bytes(size, size, pixel)


def wav_bytes(seconds: float = 1.2, rate: int = 16000, freq: float = 330.0) -> bytes:
    """Mono 16-bit WAV: a tone with a decaying envelope, twice."""
    frames = int(seconds * rate)
    samples = bytearray()
    for i in range(frames):
        t = i / rate
        local = t % (seconds / 2)
        amp = math.exp(-local * 6.0) * 0.8
        value = int(amp * 32767 * math.sin(2 * math.pi * freq * t))
        samples += struct.pack("<h", value)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(samples)) + bytes(samples)
    return b"RIFF" + struct.pack("<I", len(body)) + body


class _Buffer:
    def __init__(self):
        self.data = bytearray()
        self.views: List[Dict[str, Any]] = []
        self.accessors: List[Dict[str, Any]] = []

    def view(self, blob: bytes, target=None) -> int:
        while len(self.data) % 4:
            self.data += b"\x00"
        view = {"buffer": 0, "byteOffset": len(self.data), "byteLength": len(blob)}
        if target:
            view["target"] = target
        self.data += blob
        self.views.append(view)
        return len(self.views) - 1

    def accessor(self, values: List[Tuple], kind: str, ctype: int = 5126, target=None, bounds=False) -> int:
        fmt = {5126: "f", 5123: "H"}[ctype]
        flat = [v for item in values for v in item]
        view = self.view(struct.pack("<" + fmt * len(flat), *flat), target)
        acc = {"bufferView": view, "componentType": ctype, "count": len(values), "type": kind}
        if bounds:
            width = len(values[0])
            acc["min"] = [min(v[k] for v in values) for k in range(width)]
            acc["max"] = [max(v[k] for v in values) for k in range(width)]
        self.accessors.append(acc)
        return len(self.accessors) - 1


def _pack_glb(doc, b):
    while len(b.data) % 4:
        b.data += b"\x00"
    doc["buffers"][0]["byteLength"] = len(b.data)
    raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    raw += b" " * (-len(raw) % 4)
    body = (struct.pack("<II", len(raw), 0x4E4F534A) + raw + struct.pack("<II", len(b.data), 0x004E4942) + bytes(b.data))
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def prop_glb(height=0.25, radius=0.025, material="Керамика", density=None, sealed=True):
    """Closed asymmetric lathe with a narrow neck, metres, no rig or clip."""
    b, sides = _Buffer(), 24
    rings = [(0, .74), (.055, .81), (.10, .79), (.125, .90), (.24, 1.05), (.43, 1.08),
             (.53, .92), (.61, .57), (.65, .42), (.91, .42), (.95, .53), (1, .53)]
    vertices, uv, indices = [], [], []
    for row, (y, r) in enumerate(rings):
        for i in range(sides):
            angle = 2 * math.pi * i / sides
            vertices.append((radius * r * math.cos(angle), height * y, radius * r * math.sin(angle)))
            uv.append((i / sides, y))
            if row:
                a = (row - 1) * sides + i
                c = (row - 1) * sides + (i + 1) % sides
                indices += [a, a + sides, c, c, a + sides, c + sides]
    if sealed:
        last = len(vertices) - sides
        for i in range(1, sides - 1):
            indices.extend([0, i, i + 1, last, last + i + 1, last + i])
    primitive = {"attributes": {"POSITION": b.accessor(vertices, "VEC3", target=34962, bounds=True),
                                "TEXCOORD_0": b.accessor(uv, "VEC2", target=34962)},
                 "indices": b.accessor([(i,) for i in indices], "SCALAR", 5123, target=34963), "material": 0}
    mat = {"name": material, "pbrMetallicRoughness": {"baseColorFactor": [0.12, 0.56, 0.55, 1],
                                                       "metallicFactor": .1, "roughnessFactor": .4}}
    if density is not None:
        mat["extras"] = {"density_kg_m3": density}
    return _pack_glb({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
                      "nodes": [{"mesh": 0}], "meshes": [{"primitives": [primitive]}],
                      "materials": [mat], "accessors": b.accessors, "bufferViews": b.views,
                      "buffers": [{"byteLength": 0}]}, b)


def build_glb(rings: int = 5, sides: int = 8, height: float = 2.0, radius: float = 0.2,
              root_translation=(1.0, 0.0, 0.0), root_scale: float = 0.5,
              clips=(("Наклон", 1.5), ("Вдох", 0.75)), texture: bytes = None,
              joint_names=("Кость.0", "Кость.1", "Кость.2")) -> Tuple[bytes, Dict[str, Any]]:
    """(GLB bytes, the numbers it must yield)."""
    texture = texture or brick_png(32)
    b = _Buffer()
    positions, normals, uvs, joints, weights = [], [], [], [], []
    for r in range(rings):
        y = height * r / (rings - 1)
        for s in range(sides):
            a = 2 * math.pi * s / sides
            positions.append((radius * math.cos(a), y, radius * math.sin(a)))
            normals.append((math.cos(a), 0.0, math.sin(a)))
            uvs.append((s / sides, 1 - r / (rings - 1)))
            u = y / height
            if u <= 0.5:
                w = (1 - u * 2, u * 2, 0.0)
            else:
                w = (0.0, 2 - u * 2, u * 2 - 1)
            joints.append((0, 1, 2, 0))
            weights.append((w[0], w[1], w[2], 0.0))
    tris = []
    for r in range(rings - 1):
        for s in range(sides):
            a, c = r * sides + s, r * sides + (s + 1) % sides
            tris += [(a, a + sides, c), (c, a + sides, c + sides)]
    for ring in (0, rings - 1):  # caps fan from the first corner
        base = ring * sides
        for s in range(1, sides - 1):
            tris.append((base, base + s + 1, base + s) if ring == 0 else (base, base + s, base + s + 1))
    indices = [(i,) for t in tris for i in t]

    pos = b.accessor(positions, "VEC3", target=34962, bounds=True)
    nrm = b.accessor(normals, "VEC3", target=34962)
    uv = b.accessor(uvs, "VEC2", target=34962)
    jnt = b.accessor(joints, "VEC4", 5123, target=34962)
    wgt = b.accessor(weights, "VEC4", target=34962)
    idx = b.accessor(indices, "SCALAR", 5123, target=34963)
    bulge = [(0.08 * n[0], 0.0, 0.08 * n[2]) if 0 < i // sides < rings - 1 else (0.0, 0.0, 0.0)
             for i, n in enumerate(normals)]
    lift = [(0.0, 0.25 * (p[1] / height), 0.0) for p in positions]
    t_bulge = b.accessor(bulge, "VEC3", bounds=True)
    t_lift = b.accessor(lift, "VEC3", bounds=True)
    half = height / 2
    ibm = b.accessor([(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -y, 0, 1) for y in (0.0, half, height)], "MAT4")

    animations = []
    for n, (name, length) in enumerate(clips):
        times = b.accessor([(0.0,), (length / 2,), (length,)], "SCALAR", bounds=True)
        if n % 2 == 0:
            angle = 0.5
            rot = [(0, 0, 0, 1), (0, 0, math.sin(angle / 2), math.cos(angle / 2)), (0, 0, 0, 1)]
            out = b.accessor(rot, "VEC4")
            animations.append({"name": name, "samplers": [{"input": times, "output": out}],
                               "channels": [{"sampler": 0, "target": {"node": 3, "path": "rotation"}}]})
        else:
            out = b.accessor([(0.0,), (0.0,), (1.0,), (0.6,), (0.0,), (0.0,)], "SCALAR")
            animations.append({"name": name, "samplers": [{"input": times, "output": out}],
                               "channels": [{"sampler": 0, "target": {"node": 1, "path": "weights"}}]})
    image_view = b.view(texture)

    doc = {
        "asset": {"version": "2.0", "generator": "BuildBible test builder"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [
            {"name": "Корень", "translation": list(root_translation), "scale": [root_scale] * 3, "children": [1, 2]},
            {"name": "Колонна", "mesh": 0, "skin": 0},
            {"name": joint_names[0], "children": [3]},
            {"name": joint_names[1], "translation": [0, half, 0], "children": [4]},
            {"name": joint_names[2], "translation": [0, half, 0]},
        ],
        "meshes": [{"name": "Колонна", "weights": [0.0, 0.0], "extras": {"targetNames": ["Вширь", "Вверх"]},
                    "primitives": [{"attributes": {"POSITION": pos, "NORMAL": nrm, "TEXCOORD_0": uv,
                                                   "JOINTS_0": jnt, "WEIGHTS_0": wgt},
                                    "indices": idx, "material": 0,
                                    "targets": [{"POSITION": t_bulge}, {"POSITION": t_lift}]}]}],
        "skins": [{"joints": [2, 3, 4], "inverseBindMatrices": ibm, "skeleton": 2}],
        "animations": animations,
        "materials": [{"name": "Кирпич", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                                   "metallicFactor": 0.0, "roughnessFactor": 0.8}}],
        "textures": [{"source": 0, "sampler": 0}],
        "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}],
        "images": [{"name": "кирпич", "bufferView": image_view, "mimeType": "image/png"}],
        "accessors": b.accessors,
        "bufferViews": b.views,
        "buffers": [{"byteLength": 0}],
    }
    glb = _pack_glb(doc, b)

    tx, ty, tz = root_translation
    expected = {
        "triangles": len(tris), "vertices": len(positions), "bones": 3, "skins": 1, "morph_targets": 2,
        "morph_target_names": ["Вширь", "Вверх"], "clips": {name: length for name, length in clips},
        "bounds_min": [tx - radius * root_scale, ty, tz - radius * root_scale],  # sides divisible by 4
        "bounds_max": [tx + radius * root_scale, ty + height * root_scale, tz + radius * root_scale],
        "texture": texture,
    }
    return glb, expected
