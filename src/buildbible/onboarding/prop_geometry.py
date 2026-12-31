"""Conservative static geometry measurements for approved GLB props.

Bounds and volume are in metres in the active GLTF scene. A grip is a shape
hint only. Ambiguous/open geometry does not receive invented physical values.
"""
from __future__ import annotations

import math
import struct
from collections import Counter
from pathlib import Path
from typing import Any

from . import inspect_gltf as gltf

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_VERTICES = 500_000
MAX_TRIANGLES = 250_000
INDEX_FORMATS = {5121: "B", 5123: "H", 5125: "I"}


def _bad(reason: str) -> ValueError:
    return ValueError(f"Не удалось измерить модель: {reason}")


def _array(doc, binary, index, file_size, arity, allowed, limit):
    acc = gltf._at(gltf._list(doc, "accessors"), index)
    if acc is None or "sparse" in acc:
        raise _bad("позиции или индексы отсутствуют либо имеют sparse-кодирование")
    count, component = acc.get("count"), acc.get("componentType")
    if (not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= limit or
            component not in allowed):
        raise _bad("неподдерживаемое число элементов или формат массива")
    code = {5126: "f", 5121: "B", 5123: "H", 5125: "I"}[component]
    size = struct.calcsize("<" + code * arity)
    local = acc.get("byteOffset", 0)
    if not isinstance(local, int) or isinstance(local, bool) or local < 0:
        raise _bad("неверное смещение массива")
    view = gltf._at(gltf._list(doc, "bufferViews"), acc.get("bufferView"))
    if view is None or view.get("buffer") != 0 or binary is None:
        raise _bad("нужна геометрия во встроенном буфере GLB")
    off, length = view.get("byteOffset", 0), view.get("byteLength")
    stride = view.get("byteStride", size)
    if (not isinstance(off, int) or isinstance(off, bool) or off < 0 or
            not isinstance(length, int) or isinstance(length, bool) or length < 0 or
            not isinstance(stride, int) or stride < size or stride > 252 or
            stride % struct.calcsize("<" + code) or
            local + (count - 1) * stride + size > length or
            off + length > binary[1] or binary[0] + off + length > file_size):
        raise _bad("диапазон данных выходит за границы GLB")
    return acc, binary[0] + off + local, stride, size


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(a):
    length = math.sqrt(_dot(a, a))
    return None if length < 1e-12 or not math.isfinite(length) else tuple(x / length for x in a)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _grip(points, triangles):
    """Find an internal narrow, stable section along the principal shape axis."""
    if len(points) < 12:
        return None
    center = tuple(sum(p[k] for p in points) / len(points) for k in range(3))
    cov = [[sum((p[i] - center[i]) * (p[j] - center[j]) for p in points) / len(points)
            for j in range(3)] for i in range(3)]
    axis = (0.577350269, 0.577350269, 0.577350269)
    for _ in range(36):
        axis = _unit(tuple(sum(cov[i][j] * axis[j] for j in range(3)) for i in range(3)))
        if axis is None:
            return None
    pivot = max(range(3), key=lambda k: abs(axis[k]))
    if axis[pivot] < 0:
        axis = tuple(-x for x in axis)
    seed = min(((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)), key=lambda a: abs(_dot(a, axis)))
    flat = _unit(_cross(axis, seed))
    depth_axis = _unit(_cross(axis, flat)) if flat else None
    if flat is None or depth_axis is None:
        return None
    along = [_dot(p, axis) for p in points]
    lo, hi = min(along), max(along)
    if hi - lo <= 1e-9:
        return None
    count = 48
    bins = [[] for _ in range(count)]
    # Triangle-plane intersections work on sparse low-poly meshes too.
    for i in range(count):
        plane = lo + (hi - lo) * (i + .5) / count
        section = bins[i]
        for face in triangles:
            coords = [(_dot(p, axis), p) for p in face]
            if plane < min(x[0] for x in coords) or plane > max(x[0] for x in coords):
                continue
            for j in range(3):
                d0, p0 = coords[j]
                d1, p1 = coords[(j + 1) % 3]
                if (d0 <= plane < d1) or (d1 <= plane < d0):
                    t = (plane - d0) / (d1 - d0)
                    point = tuple(p0[k] + t * (p1[k] - p0[k]) for k in range(3))
                    section.append((_dot(point, flat), _dot(point, depth_axis)))
    profile = []
    for section in bins:
        if len(section) < 2:
            profile.append(None)
        else:
            a, b = [v[0] for v in section], [v[1] for v in section]
            profile.append((max(a) - min(a), max(b) - min(b)))
    known = [p for p in profile if p is not None]
    if len(known) < 28:
        return None
    # Use the broad body section, not the median. A long narrow shaft can own
    # most samples and otherwise hide the wider object it joins.
    body = max(max(p) for p in known)
    if body <= 1e-9:
        return None
    candidates = []
    for start in range(count):
        for span in range(6, 28):
            run = profile[start:start + span]
            if len(run) != span or any(p is None for p in run):
                continue
            widths = [max(p) for p in run]
            average = sum(widths) / span
            if average / body > .62 or max(widths) / body > .88:
                continue
            variation = math.sqrt(sum((w - average) ** 2 for w in widths) / span) / max(average, 1e-9)
            if variation <= .45:
                candidates.append((average / body + variation * .22 - span / count * .08, start, span, run))
    if not candidates:
        return None
    _, start, span, run = min(candidates, key=lambda x: x[0])
    d0, d1 = lo + (hi - lo) * start / count, lo + (hi - lo) * (start + span) / count
    centers = []
    for section in bins[start:start + span]:
        a, b = [p[0] for p in section], [p[1] for p in section]
        centers.append(((min(a) + max(a)) / 2, (min(b) + max(b)) / 2))
    mid = (d0 + d1) / 2
    u = sum(p[0] for p in centers) / len(centers)
    v = sum(p[1] for p in centers) / len(centers)
    point = [axis[k] * mid + flat[k] * u + depth_axis[k] * v for k in range(3)]
    return {"point": point,
            "axis": list(axis), "flat": list(flat),
            "width": sum(p[0] for p in run) / span, "depth": sum(p[1] for p in run) / span,
            "axis_length": d1 - d0}


def _measure(path: Path) -> dict[str, Any]:
    """Measure static GLB geometry. Returns bounds, volume, grip, material and density.

    Volume and grip are None when surface topology or shape is inconclusive. This
    function never calculates a mass or accepts a card value.
    """
    path = Path(path)
    file_size = path.stat().st_size
    if not 20 <= file_size <= MAX_FILE_BYTES:
        raise _bad("GLB должен быть от 20 байт до 64 МиБ")
    with path.open("rb") as f:
        doc, kind, binary = gltf._read_document(f, file_size)
        buffers = gltf._list(doc, "buffers")
        if (kind != "glb" or binary is None or len(buffers) != 1 or buffers[0].get("uri") is not None or
                not isinstance(buffers[0].get("byteLength"), int) or buffers[0]["byteLength"] > binary[1]):
            raise _bad("нужен GLB с корректным встроенным буфером")
        for image in gltf._list(doc, "images"):
            if "uri" in image and not str(image["uri"]).startswith("data:"):
                raise _bad("текстуры должны быть встроены в модель GLB")
        nodes, meshes = gltf._list(doc, "nodes"), gltf._list(doc, "meshes")
        placed = gltf._instances(doc, nodes)
        instances = [(nodes[i], transform) for i, transform in placed
                     if isinstance(nodes[i].get("mesh"), int) and gltf._at(meshes, nodes[i]["mesh"]) is not None]
        if not instances:
            raise _bad("в активной сцене нет модели")
        points, triangles, used_materials = [], [], []
        vertices_left, indices_left = MAX_VERTICES, MAX_TRIANGLES * 3
        has_skin = False
        for node, transform in instances:
            has_skin |= isinstance(node.get("skin"), int)
            for primitive in gltf._list(meshes[node["mesh"]], "primitives"):
                attrs = primitive.get("attributes") if isinstance(primitive.get("attributes"), dict) else {}
                pos, off, stride, _ = _array(doc, binary, attrs.get("POSITION"), file_size, 3, (5126,), vertices_left)
                vertices_left -= pos["count"]
                if pos.get("type") != "VEC3":
                    raise _bad("позиции меша должны быть VEC3")
                verts = []
                for i in range(pos["count"]):
                    f.seek(off + i * stride)
                    raw = f.read(12)
                    if len(raw) != 12:
                        raise _bad("массив вершин обрезан")
                    value = struct.unpack("<3f", raw)
                    if not all(math.isfinite(x) for x in value):
                        raise _bad("модель содержит нечисловые координаты")
                    verts.append(gltf._apply(transform, value))
                index = primitive.get("indices")
                if index is None:
                    draw = list(range(len(verts)))
                else:
                    acc = gltf._at(gltf._list(doc, "accessors"), index)
                    if acc is None or acc.get("type") != "SCALAR":
                        raise _bad("неверный массив индексов")
                    acc, ioff, istep, isize = _array(doc, binary, index, file_size, 1, tuple(INDEX_FORMATS), indices_left)
                    code = "<" + INDEX_FORMATS[acc["componentType"]]
                    draw = []
                    for i in range(acc["count"]):
                        f.seek(ioff + i * istep)
                        raw = f.read(isize)
                        if len(raw) != isize:
                            raise _bad("массив индексов обрезан")
                        value = struct.unpack(code, raw)[0]
                        if value >= len(verts):
                            raise _bad("индекс выходит за число вершин")
                        draw.append(value)
                indices_left -= len(draw)
                if indices_left < 0:
                    raise _bad("слишком много индексов")
                mode = primitive.get("mode", 4)
                if mode == 4:
                    if len(draw) % 3:
                        raise _bad("число индексов треугольников не кратно трём")
                    faces = (draw[i:i + 3] for i in range(0, len(draw), 3))
                elif mode == 5:
                    faces = (((draw[i - 1], draw[i - 2], draw[i]) if i & 1 else (draw[i - 2], draw[i - 1], draw[i])) for i in range(2, len(draw)))
                elif mode == 6:
                    faces = ((draw[0], draw[i - 1], draw[i]) for i in range(2, len(draw))) if draw else ()
                else:
                    raise _bad("примитив не является поверхностью треугольников")
                used = set()
                for face in faces:
                    a, b, c = (verts[i] for i in face)
                    if _unit(_cross(tuple(b[k] - a[k] for k in range(3)), tuple(c[k] - a[k] for k in range(3)))):
                        used.update(face)
                        triangles.append((a, b, c))
                        if len(triangles) > MAX_TRIANGLES:
                            raise _bad("в модели больше 250 000 треугольников")
                if used:
                    points.extend(verts[i] for i in sorted(used))
                    used_materials.append(primitive.get("material"))
    if not points or not triangles:
        raise _bad("в активной сцене нет треугольной поверхности")
    low, high = tuple(min(p[k] for p in points) for k in range(3)), tuple(max(p[k] for p in points) for k in range(3))
    size = tuple(high[k] - low[k] for k in range(3))
    if not all(math.isfinite(x) for x in size) or max(size) <= 1e-9:
        raise _bad("размер модели равен нулю")

    tolerance = max(max(size) * 1e-8, 1e-10)
    def key(p):
        return tuple(round(x / tolerance) for x in p)
    edge_counts = Counter()
    edge_winding = Counter()
    volume_sum = 0.
    for a, b, c in triangles:
        ka, kb, kc = key(a), key(b), key(c)
        if len({ka, kb, kc}) != 3:
            continue
        for x, y in ((ka, kb), (kb, kc), (kc, ka)):
            edge = (x, y) if x < y else (y, x)
            edge_counts[edge] += 1
            edge_winding[edge] += 1 if x < y else -1
        volume_sum += _dot(a, _cross(b, c)) / 6
    closed = bool(edge_counts) and all(n == 2 and edge_winding[e] == 0 for e, n in edge_counts.items())
    volume = abs(volume_sum) if closed and math.isfinite(volume_sum) else None
    warnings = []
    if volume is None:
        warnings.append("Объём не рассчитан: поверхность открыта или не образует замкнутую сетку.")
    grip = _grip(points, triangles)
    if has_skin:
        warnings.append("Габариты сняты с позы хранения GLB; риг не менялся.")
    if grip is None:
        warnings.append("Узкий участок хвата не определён по форме. Укажите его вручную.")
    materials = gltf._list(doc, "materials")
    material = ""
    density = None
    unique = set(used_materials)
    if len(unique) == 1 and None not in unique:
        item = gltf._at(materials, next(iter(unique)))
        if item is not None:
            name = item.get("name")
            material = name.strip() if isinstance(name, str) else ""
            extras = item.get("extras")
            value = extras.get("density_kg_m3") if isinstance(extras, dict) else None
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
                density = float(value)
    return {"size": list(size), "bounds": [list(low), list(high)], "volume_m3": volume,
            "grip": grip, "material": material, "density_kg_m3": density, "warnings": warnings}


def measure(path: Path) -> dict[str, Any]:
    """Convert malformed GLB structures to a caller-safe ValueError."""
    try:
        return _measure(Path(path))
    except ValueError:
        raise
    except (OSError, KeyError, TypeError, AttributeError, IndexError, OverflowError, struct.error) as exc:
        raise _bad(f"повреждённая структура GLB ({type(exc).__name__})") from None
