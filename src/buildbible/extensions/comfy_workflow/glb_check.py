"""Checks of a model before a ComfyUI scheme gets it (V-116, from the game Bible's 3D Lab).

``single_uv`` is the gate of UltraTex's ``keep_existing`` path: a static GLB with one mesh, one material and one
UV0 without overlapping or mirrored triangles. Anything else UltraTex would silently unwrap anew, and the
textures it bakes would no longer fit the owner's model, so such a model is refused with the reason instead.
Dependency-free: it reads the GLB itself.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple

UV = Tuple[float, float]
IDENTITY = {"matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            "translation": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1]}


def single_uv(path: Path) -> Dict[str, Any]:
    """What the model is, or ValueError saying why UltraTex cannot keep its UV."""
    try:
        return _single_uv(Path(path))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, OSError, OverflowError) as exc:
        raise ValueError("Модель не подходит для текстур по картинке: нужна статичная модель GLB — одна сетка, "
                         f"один материал, одна развёртка UV0 без наложений и зеркальных треугольников. {exc}") from None


def _require(ok: bool, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _single_uv(path: Path) -> Dict[str, Any]:
    _require(path.suffix.lower() == ".glb", "Принимается только GLB, не OBJ, FBX или .blend")
    with path.open("rb") as stream:
        magic, version, total, size, kind = struct.unpack("<4sIIII", stream.read(20))
        _require(magic == b"glTF" and version == 2 and total == path.stat().st_size
                 and kind == 0x4E4F534A and 0 < size <= 16 * 1024 * 1024, "Неверный заголовок GLB")
        doc = json.loads(stream.read(size))
        size, kind = struct.unpack("<II", stream.read(8))
        _require(kind == 0x004E4942 and size <= 128 * 1024 * 1024, "Нужен внутренний буфер не больше 128 МБ")
        binary = stream.read(size)
        _require(len(binary) == size and stream.tell() == total, "Буфер GLB обрезан")
    _require(not doc.get("extensionsUsed") and not doc.get("extensionsRequired"), "Расширения GLB пока не поддержаны")
    _require(not doc.get("skins") and not doc.get("animations"), "Модели с ригом или анимацией пока не поддержаны")
    buffers = doc.get("buffers", [])
    _require(len(buffers) == 1 and not buffers[0].get("uri") and buffers[0]["byteLength"] <= len(binary),
             "Нужен один внутренний буфер")
    _require(all(not image.get("uri") for image in doc.get("images", [])), "Внешние картинки не поддержаны")
    _require(len(doc.get("meshes", [])) == 1 and len(doc.get("materials", [])) == 1,
             "Несколько сеток или материалов пока не поддержаны")
    nodes = doc.get("nodes", [])
    _require(len(nodes) == 1 and nodes[0].get("mesh") == 0 and not nodes[0].get("children") and "skin" not in nodes[0],
             "Нужен один экземпляр сетки без иерархии")
    _require(all(nodes[0].get(k, v) == v for k, v in IDENTITY.items()), "Сначала примените трансформации к копии модели")
    _require(len(doc.get("scenes", [])) == 1 and doc["scenes"][0].get("nodes") == [0], "Нужна одна сцена с одной сеткой")
    primitives = doc["meshes"][0].get("primitives", [])
    _require(len(primitives) == 1, "Нужен один слот материала")
    primitive = primitives[0]
    _require(primitive.get("mode", 4) == 4 and primitive.get("material") == 0 and not primitive.get("targets")
             and not doc["meshes"][0].get("weights"), "Нужны треугольники без shape keys")
    attrs = primitive["attributes"]
    _require("TEXCOORD_0" in attrs and not any(k.startswith("TEXCOORD_") and k != "TEXCOORD_0" for k in attrs),
             "Нужна ровно одна развёртка UV0")
    _require(not any(k.startswith(("JOINTS_", "WEIGHTS_")) for k in attrs), "Модели с ригом пока не поддержаны")
    read = _accessors(doc, binary)
    positions = read(attrs["POSITION"], "VEC3", {5126})
    uv = read(attrs["TEXCOORD_0"], "VEC2", {5126})
    _require(len(uv) == len(positions), "UV0 должна покрывать все вершины")
    _require(all(math.isfinite(v) for p in positions for v in p), "Нефинитные координаты вершин")
    _require(all(math.isfinite(v) and 0 <= v <= 1 for p in uv for v in p), "UV0 должна лежать внутри [0, 1]")
    indices = ([x[0] for x in read(primitive["indices"], "SCALAR", {5121, 5123, 5125})]
               if "indices" in primitive else list(range(len(positions))))
    _require(len(indices) % 3 == 0 and len(indices) <= 30000 and all(0 <= i < len(uv) for i in indices),
             "Нужно не больше 10 000 корректных треугольников")
    triangles = _check_layout([[uv[j] for j in indices[i:i + 3]] for i in range(0, len(indices), 3)])
    return {"contract": "ultratex_static_glb_uv0_v1", "triangles": triangles, "vertices": len(uv), "materials": 1}


def _accessors(doc: Dict[str, Any], binary: bytes) -> Callable[[Any, str, set], List[Tuple[Any, ...]]]:
    def read(index: Any, vector: str, component_types: set) -> List[Tuple[Any, ...]]:
        _require(type(index) is int and index >= 0, "Неверный accessor")
        a = doc["accessors"][index]
        _require(not a.get("sparse") and not a.get("normalized") and a["type"] == vector
                 and a["componentType"] in component_types, "Неподдержанный формат accessor")
        count = a["count"]
        _require(type(count) is int and 0 < count <= 30000, "Не больше 30 000 элементов на accessor")
        view = doc["bufferViews"][a["bufferView"]]
        _require(view.get("buffer", 0) == 0, "Внешний буфер")
        fmt = {5126: "f", 5121: "B", 5123: "H", 5125: "I"}[a["componentType"]]
        width = {"VEC2": 2, "VEC3": 3, "SCALAR": 1}[vector]
        item = struct.calcsize("<" + fmt * width)
        stride = view.get("byteStride", item)
        start, offset, length = view.get("byteOffset", 0), a.get("byteOffset", 0), view["byteLength"]
        _require(all(type(v) is int and v >= 0 for v in (start, offset, length, stride)) and stride >= item
                 and start + length <= len(binary) and offset + (count - 1) * stride + item <= length,
                 "Accessor за пределами буфера")
        return [struct.unpack_from("<" + fmt * width, binary, start + offset + i * stride) for i in range(count)]
    return read


def _check_layout(faces: List[List[UV]]) -> int:
    """No degenerate, mirrored or overlapping UV triangles; one winding for all (either exporter's convention)."""
    placed: List[List[UV]] = []
    grid: Dict[Tuple[int, int], List[int]] = {}
    comparisons = 0
    winding = None
    for tri in faces:
        area = _cross(tri[0], tri[1], tri[2])
        _require(abs(area) > 1e-12, "Вырожденный UV-треугольник")
        if winding is None:
            winding = area > 0
        _require((area > 0) == winding, "Зеркальные или разнонаправленные UV-треугольники не поддержаны")
        low = [int(min(p[d] for p in tri) * 32) for d in (0, 1)]
        high = [int(max(p[d] for p in tri) * 32) for d in (0, 1)]
        cells = [(x, y) for x in range(low[0], high[0] + 1) for y in range(low[1], high[1] + 1)]
        near = {j for cell in cells for j in grid.get(cell, [])}
        comparisons += len(near)
        _require(comparisons <= 2_000_000, "Развёртка слишком сложна для проверки: упростите копию модели")
        _require(not any(_overlap(tri, placed[j]) for j in near), "Перекрывающиеся UV-треугольники")
        placed.append(tri)
        for cell in cells:
            grid.setdefault(cell, []).append(len(placed) - 1)
    return len(placed)


def _cross(a: Sequence[float], b: Sequence[float], c: Sequence[float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _overlap(a: Sequence[UV], b: Sequence[UV]) -> bool:
    """Strict interior intersection by separating axes; a shared edge is not an overlap."""
    for tri in (a, b):
        for i in range(3):
            p, q = tri[i], tri[(i + 1) % 3]
            axis = (p[1] - q[1], q[0] - p[0])
            first = [axis[0] * x + axis[1] * y for x, y in a]
            second = [axis[0] * x + axis[1] * y for x, y in b]
            if min(max(first), max(second)) - max(min(first), min(second)) <= 1e-12:
                return False
    return True


CHECKS: Dict[str, Callable[[Path], Dict[str, Any]]] = {"single-uv": single_uv}
