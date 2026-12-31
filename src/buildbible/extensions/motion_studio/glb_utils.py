"""GLB inspection, static prep, sampling of a skeleton and pack export."""
from __future__ import annotations

import copy
import json
import math
import re
import shutil
import struct
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ...onboarding.inspect_gltf import PACKED, packed_by
from .skeleton import Skeleton

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

SMOOTH = 5
CT = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

_PREFIX_RE = re.compile(
    r"^(?:mixamorig[:_]?|rigify[:_]?|rig[-_]|def[-_]|org[-_]|mch[-_]|bip01[\s_]?)",
    re.IGNORECASE,
)

# Bidirectional cross-rig aliases (UE5 / UAL2 / Mixamo / Rigify / Auto-Rig Pro <-> SOMA30) mapped to canonical keys.
_BONE_ALIAS_GROUPS: Dict[str, Tuple[str, ...]] = {
    "hips": ("hips", "pelvis", "rootx"),
    "spine1": ("spine1", "spine01", "spine", "spine01x"),
    "spine2": ("spine2", "spine02", "spine02x"),
    "chest": ("chest", "spine03", "upperchest", "spine03x"),
    "neck1": ("neck1", "neck01", "neck", "neckx"),
    "neck2": ("neck2", "neck02"),
    "head": ("head", "headx"),
    "leftshoulder": ("leftshoulder", "claviclel", "leftclavicle", "shoulderl"),
    "leftarm": ("leftarm", "upperarml", "leftupperarm", "arml", "armstretchl", "carmtwistoffsetl"),
    "leftforearm": ("leftforearm", "lowerarml", "leftlowerarm", "forearml", "forearmstretchl"),
    "lefthand": ("lefthand", "handl"),
    "rightshoulder": ("rightshoulder", "clavicler", "rightclavicle", "shoulderr"),
    "rightarm": ("rightarm", "upperarmr", "rightupperarm", "armr", "armstretchr", "carmtwistoffsetr"),
    "rightforearm": ("rightforearm", "lowerarmr", "rightlowerarm", "forearmr", "forearmstretchr"),
    "righthand": ("righthand", "handr"),
    "leftleg": ("leftleg", "thighl", "leftthigh", "leftupleg", "uplegl", "thightwistl", "thighstretchl"),
    "leftshin": ("leftshin", "calfl", "leftcalf", "shinl", "leftlowerleg", "legstretchl"),
    "leftfoot": ("leftfoot", "footl"),
    "lefttoebase": ("lefttoebase", "balll", "leftball", "toel", "lefttoe", "lefttoes", "toes01l"),
    "rightleg": ("rightleg", "thighr", "rightthigh", "rightupleg", "uplegr", "thightwistr", "thighstretchr"),
    "rightshin": ("rightshin", "calfr", "rightcalf", "shinr", "rightlowerleg", "legstretchr"),
    "rightfoot": ("rightfoot", "footr"),
    "righttoebase": ("righttoebase", "ballr", "rightball", "toer", "righttoe", "righttoes", "toes01r"),
}
BONE_ALIASES: Dict[str, str] = {
    alias: canon for canon, aliases in _BONE_ALIAS_GROUPS.items() for alias in aliases
}


def split_glb(data: bytes) -> Tuple[Dict[str, Any], bytearray]:
    """Parse a GLB 2.0 byte payload into (json_doc, binary_buffer)."""
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError("Файл не является корректным GLB")
    magic, version, total_len = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2 or total_len > len(data):
        raise ValueError("Неподдерживаемая версия или повреждённый заголовок GLB")

    offset = 12
    doc: Optional[Dict[str, Any]] = None
    binary = bytearray()
    while offset + 8 <= total_len:
        chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        if offset + chunk_len > total_len:
            raise ValueError("Повреждённый чанк в GLB")
        payload = data[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == CHUNK_JSON and doc is None:
            doc = json.loads(payload.decode("utf-8"))
        elif chunk_type == CHUNK_BIN and not binary:
            binary = bytearray(payload)
    if doc is None:
        raise ValueError("В GLB отсутствует JSON-чанк")
    return doc, binary


def join_glb(doc: Dict[str, Any], binary: bytes | bytearray) -> bytes:
    """Serialize a GLB 2.0 document and binary chunk with 4-byte chunk padding."""
    out_doc = copy.deepcopy(doc)
    bin_bytes = bytes(binary)
    if bin_bytes:
        bin_bytes += b"\0" * (-len(bin_bytes) % 4)
        if out_doc.get("buffers"):
            out_doc["buffers"][0]["byteLength"] = len(bin_bytes)
        else:
            out_doc["buffers"] = [{"byteLength": len(bin_bytes)}]
    elif out_doc.get("buffers"):
        out_doc["buffers"][0]["byteLength"] = 0

    js = json.dumps(out_doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    js += b" " * (-len(js) % 4)

    if bin_bytes or out_doc.get("buffers"):
        total = 12 + 8 + len(js) + 8 + len(bin_bytes)
        return (
            struct.pack("<III", GLB_MAGIC, 2, total)
            + struct.pack("<II", len(js), CHUNK_JSON)
            + js
            + struct.pack("<II", len(bin_bytes), CHUNK_BIN)
            + bin_bytes
        )
    total = 12 + 8 + len(js)
    return struct.pack("<III", GLB_MAGIC, 2, total) + struct.pack("<II", len(js), CHUNK_JSON) + js


def read_accessor(doc: Dict[str, Any], binary: bytes | bytearray, index: int) -> np.ndarray:
    """Read a glTF accessor into a contiguous NumPy array of shape (count, components). One without a view is zeros, and the few
    values that differ may lie apart (``sparse``): the shapes of a face are often saved so."""
    a = doc["accessors"][index]
    dt = np.dtype(CT[a["componentType"]])
    nc = NC[a["type"]]
    count = int(a["count"])
    if "bufferView" not in a and (packed := packed_by(doc)):
        raise ValueError(f"Сетка в GLB сжата ({packed}): сохраните модель без сжатия")
    if count <= 0:
        return np.empty((0, nc), dtype=np.float64 if a.get("normalized") else dt)

    def rows_of(part: Dict[str, Any], kind: np.dtype, wide: int, many: int) -> np.ndarray:
        view = doc["bufferViews"][part["bufferView"]]
        if PACKED[1] in (view.get("extensions") or {}):
            raise ValueError(f"Сетка в GLB сжата ({PACKED[1]}): сохраните модель без сжатия")
        start = int(view.get("byteOffset", 0)) + int(part.get("byteOffset", 0))
        elem_bytes = kind.itemsize * wide
        stride = int(view.get("byteStride") or elem_bytes)
        needed = stride * (many - 1) + elem_bytes
        if start < 0 or start + needed > len(binary):
            raise ValueError(f"Аксессор {index} выходит за границы буфера GLB")
        raw = np.frombuffer(binary, np.uint8, count=needed, offset=start)
        rows = np.lib.stride_tricks.as_strided(raw, shape=(many, elem_bytes), strides=(stride, 1)).copy()
        return rows.view(kind).reshape(many, wide)

    out = rows_of(a, dt, nc, count) if "bufferView" in a else np.zeros((count, nc), dtype=dt)
    sparse = a.get("sparse")
    if sparse and int(sparse["count"]) > 0:
        many = int(sparse["count"])
        where = rows_of(sparse["indices"], np.dtype(CT[sparse["indices"]["componentType"]]), 1, many).ravel()
        if int(where.max()) >= count:
            raise ValueError(f"Аксессор {index}: разреженные значения указывают мимо него")
        out[where] = rows_of(sparse["values"], dt, nc, many)
    if a.get("normalized") and dt.kind in "iu":
        max_val = float(np.iinfo(dt).max)
        out = out.astype(np.float64) / max_val
        if dt.kind == "i":
            out = np.maximum(out, -1.0)
    return out


def read_streams(take_dir: Path | str, joints: int) -> Tuple[np.ndarray, np.ndarray]:
    """Read raw float32 motion streams produced by text-to-motion generators."""
    folder = Path(take_dir)
    roots = np.fromfile(folder / "root_positions.f32", dtype="<f4")
    rot = np.fromfile(folder / "local_rotations_xyzw.f32", dtype="<f4")
    if roots.size == 0 or roots.size % 3 or rot.size != (roots.size // 3) * joints * 4:
        raise ValueError("Размер потоков движения не совпадает со скелетом")
    if not (np.isfinite(roots).all() and np.isfinite(rot).all()):
        raise ValueError("Потоки движения содержат нечисловые значения (NaN или Inf)")
    frames = roots.size // 3
    return roots.reshape(frames, 3), rot.reshape(frames, joints, 4)


def write_skeleton_glb(
    path: Path | str,
    roots: np.ndarray,
    rotations: np.ndarray,
    skeleton: Skeleton,
    fps: float = 30,
    *,
    clip_name: str = "Motion",
    root_rest: bool = False,
) -> None:
    """Write a skeleton-only animated GLB 2.0 clip from root translations and local xyzw rotations."""
    roots = np.asarray(roots, dtype="<f4")
    rotations = np.asarray(rotations, dtype="<f4")
    frames, joints = roots.shape[0], len(skeleton.parents)
    if roots.shape != (frames, 3) or rotations.shape != (frames, joints, 4) or frames < 1:
        raise ValueError("Неверные размеры массивов движения для записи GLB")

    binary = bytearray()
    views: List[Dict[str, Any]] = []

    def add_view(arr: np.ndarray) -> int:
        while len(binary) % 4:
            binary.append(0)
        off = len(binary)
        binary.extend(np.ascontiguousarray(arr, "<f4").tobytes())
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(binary) - off})
        return len(views) - 1

    times = np.arange(frames, dtype="<f4") / float(fps)
    acc: List[Dict[str, Any]] = [
        {
            "bufferView": add_view(times),
            "componentType": 5126,
            "count": frames,
            "type": "SCALAR",
            "min": [float(times[0])],
            "max": [float(times[-1])],
        },
        {
            "bufferView": add_view(roots),
            "componentType": 5126,
            "count": frames,
            "type": "VEC3",
        },
    ]
    for j in range(joints):
        acc.append(
            {
                "bufferView": add_view(rotations[:, j]),
                "componentType": 5126,
                "count": frames,
                "type": "VEC4",
            }
        )

    nodes: List[Dict[str, Any]] = []
    for j, name in enumerate(skeleton.names):
        node: Dict[str, Any] = {"name": name}
        if j or root_rest:
            node["translation"] = [float(v) for v in skeleton.offsets[j]]
        kids = [c for c, p in enumerate(skeleton.parents) if p == j]
        if kids:
            node["children"] = kids
        nodes.append(node)

    samplers: List[Dict[str, Any]] = []
    channels: List[Dict[str, Any]] = []

    def add_chan(node_idx: int, output_acc: int, kind: str) -> None:
        samplers.append({"input": 0, "output": output_acc, "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node_idx, "path": kind}})

    add_chan(0, 1, "translation")
    for j in range(joints):
        add_chan(j, j + 2, "rotation")

    doc = {
        "asset": {"version": "2.0", "generator": "BuildBible Motion Studio"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": acc,
        "animations": [{"name": clip_name, "samplers": samplers, "channels": channels}],
        "extras": {"skeleton": skeleton.key, "fps": fps, "rotation_order": "xyzw"},
    }
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(join_glb(doc, binary))


def _quat_matrix(q: np.ndarray) -> np.ndarray:
    x, y, z, w = (q[..., i] for i in range(4))
    n = np.maximum(np.sqrt(x * x + y * y + z * z + w * w), 1e-12)
    x, y, z, w = x / n, y / n, z / n, w / n
    m = np.empty(q.shape[:-1] + (3, 3), dtype=np.float64)
    m[..., 0, 0] = 1.0 - 2.0 * (y * y + z * z)
    m[..., 0, 1] = 2.0 * (x * y - z * w)
    m[..., 0, 2] = 2.0 * (x * z + y * w)
    m[..., 1, 0] = 2.0 * (x * y + z * w)
    m[..., 1, 1] = 1.0 - 2.0 * (x * x + z * z)
    m[..., 1, 2] = 2.0 * (y * z - x * w)
    m[..., 2, 0] = 2.0 * (x * z - y * w)
    m[..., 2, 1] = 2.0 * (y * z + x * w)
    m[..., 2, 2] = 1.0 - 2.0 * (x * x + y * y)
    return m


def _node_local_matrix(node: Dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4, dtype=np.float64)
    rot = np.asarray(node.get("rotation", [0.0, 0.0, 0.0, 1.0]), dtype=np.float64)
    scale = np.asarray(node.get("scale", [1.0, 1.0, 1.0]), dtype=np.float64)
    m[:3, :3] = _quat_matrix(rot) * scale[None, :]
    m[:3, 3] = np.asarray(node.get("translation", [0.0, 0.0, 0.0]), dtype=np.float64)
    return m


def _compute_world_matrices(doc: Dict[str, Any]) -> List[np.ndarray]:
    nodes = doc.get("nodes") or []
    parent: Dict[int, int] = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    world: List[Optional[np.ndarray]] = [None] * len(nodes)

    def solve(idx: int) -> np.ndarray:
        if world[idx] is None:
            local = _node_local_matrix(nodes[idx])
            p = parent.get(idx)
            world[idx] = local if p is None else solve(p) @ local
        return world[idx]  # type: ignore[return-value]

    return [solve(i) for i in range(len(nodes))]


def prep_static(src_path: Path | str, dst_path: Path | str, skip: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """Bake a character GLB (skinned or unskinned) into one static, Y-up, metre-scale mesh GLB."""
    doc, binary = split_glb(Path(src_path).read_bytes())
    nodes = doc.get("nodes") or []
    meshes = doc.get("meshes") or []
    world = _compute_world_matrices(doc)

    positions: List[np.ndarray] = []
    faces: List[np.ndarray] = []
    vert_total = 0
    skipped_nodes: List[str] = []
    skip_lower = tuple(s.strip().lower() for s in skip if s and s.strip())

    for i, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        name = node.get("name", "")
        if skip_lower and any(token in name.lower() for token in skip_lower):
            skipped_nodes.append(name)
            continue
        # Skinned meshes in glTF bind space keep raw vertex positions (node transform is ignored).
        mat = np.eye(4, dtype=np.float64) if "skin" in node else world[i]
        mesh = meshes[node["mesh"]]
        for prim in mesh.get("primitives", []):
            if prim.get("mode", 4) != 4:
                continue
            attrs = prim.get("attributes") or {}
            if "POSITION" not in attrs:
                continue
            pos = read_accessor(doc, binary, attrs["POSITION"]).astype(np.float64)
            if len(pos) == 0:
                continue
            pos = pos @ mat[:3, :3].T + mat[:3, 3]
            if "indices" in prim:
                idx = read_accessor(doc, binary, prim["indices"]).reshape(-1).astype(np.uint32)
            else:
                idx = np.arange(len(pos), dtype=np.uint32)
            tri_count = len(idx) // 3
            if tri_count == 0:
                continue
            idx = idx[: tri_count * 3].reshape(-1, 3) + vert_total
            faces.append(idx)
            positions.append(pos)
            vert_total += len(pos)

    if not positions or not faces:
        raise ValueError("Во входном GLB нет треугольной 3D-сетки для подготовки")

    pos_all = np.concatenate(positions, axis=0).astype("<f4")
    idx_all = np.concatenate(faces, axis=0).astype("<u4")
    pos_bytes = pos_all.tobytes()
    idx_bytes = idx_all.tobytes()
    out_bin = pos_bytes + idx_bytes

    out_doc = {
        "asset": {"version": "2.0", "generator": "BuildBible Motion Studio"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Body", "mesh": 0}],
        "meshes": [{"name": "Body", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}],
        "buffers": [{"byteLength": len(out_bin)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_bytes), "byteLength": len(idx_bytes), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": int(len(pos_all)),
                "type": "VEC3",
                "min": pos_all.min(axis=0).tolist(),
                "max": pos_all.max(axis=0).tolist(),
            },
            {
                "bufferView": 1,
                "componentType": 5125,
                "count": int(idx_all.size),
                "type": "SCALAR",
            },
        ],
    }
    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(join_glb(out_doc, out_bin))
    return {
        "vertices": int(len(pos_all)),
        "triangles": int(len(idx_all)),
        "bbox_min": [round(float(v), 4) for v in pos_all.min(axis=0)],
        "bbox_max": [round(float(v), 4) for v in pos_all.max(axis=0)],
        "skipped_nodes": skipped_nodes,
    }


def _append_accessor(
    binary: bytearray,
    doc: Dict[str, Any],
    data: bytes,
    *,
    target: Optional[int] = None,
    component: int = 5126,
    kind: str = "VEC2",
    count: int = 0,
    min_vals: Optional[List[float]] = None,
    max_vals: Optional[List[float]] = None,
) -> int:
    while len(binary) % 4:
        binary.append(0)
    start = len(binary)
    binary.extend(data)
    view: Dict[str, Any] = {"buffer": 0, "byteOffset": start, "byteLength": len(data)}
    if target is not None:
        view["target"] = target
    doc.setdefault("bufferViews", []).append(view)
    acc: Dict[str, Any] = {
        "bufferView": len(doc["bufferViews"]) - 1,
        "componentType": component,
        "count": count,
        "type": kind,
    }
    if min_vals is not None:
        acc["min"] = min_vals
    if max_vals is not None:
        acc["max"] = max_vals
    doc.setdefault("accessors", []).append(acc)
    return len(doc["accessors"]) - 1


def inspect_glb_rig(path: Path | str) -> Dict[str, Any]:
    """Inspect a GLB file's rig, meshes, animations and approximate standing height."""
    doc, binary = split_glb(Path(path).read_bytes())
    nodes = doc.get("nodes") or []
    meshes = doc.get("meshes") or []
    skins = doc.get("skins") or []
    anims = doc.get("animations") or []

    bones: List[str] = []
    seen_joint_idx = set()
    for skin in skins:
        for j in skin.get("joints", []):
            if j not in seen_joint_idx and 0 <= j < len(nodes):
                seen_joint_idx.add(j)
                bones.append(str(nodes[j].get("name") or f"bone_{j}"))

    has_mesh = bool(meshes) and any("mesh" in n for n in nodes)
    has_skin = bool(skins) and len(bones) > 0

    height_m: Optional[float] = None
    try:
        world = _compute_world_matrices(doc)
        ys_min: List[float] = []
        ys_max: List[float] = []
        for idx, node in enumerate(nodes):
            if "mesh" not in node:
                continue
            mesh = meshes[node["mesh"]]
            skin_idx = node.get("skin")
            for prim in mesh.get("primitives", []):
                attrs = prim.get("attributes") or {}
                if "POSITION" not in attrs:
                    continue
                pos = read_accessor(doc, binary, attrs["POSITION"]).astype(np.float64)
                if len(pos) == 0:
                    continue
                if skin_idx is not None and 0 <= skin_idx < len(skins) and "JOINTS_0" in attrs and "WEIGHTS_0" in attrs and "inverseBindMatrices" in skins[skin_idx]:
                    skin = skins[skin_idx]
                    jidx = read_accessor(doc, binary, attrs["JOINTS_0"]).astype(np.int64)
                    weights = read_accessor(doc, binary, attrs["WEIGHTS_0"]).astype(np.float64)
                    ibm = read_accessor(doc, binary, skin["inverseBindMatrices"]).astype(np.float64).reshape(-1, 4, 4).transpose(0, 2, 1)
                    joint_world = np.stack([world[j] for j in skin["joints"]])
                    skin_mats = joint_world @ ibm
                    p1 = np.concatenate([pos, np.ones((len(pos), 1))], axis=1)
                    skinned = np.zeros((len(pos), 3), dtype=np.float64)
                    for k in range(min(4, jidx.shape[1])):
                        w = weights[:, k]
                        m = skin_mats[jidx[:, k]]
                        skinned += w[:, None] * np.einsum("nij,nj->ni", m[:, :3, :], p1)
                    ys_min.append(float(skinned[:, 1].min()))
                    ys_max.append(float(skinned[:, 1].max()))
                else:
                    mat = world[idx]
                    transformed = pos @ mat[:3, :3].T + mat[:3, 3]
                    ys_min.append(float(transformed[:, 1].min()))
                    ys_max.append(float(transformed[:, 1].max()))
        if ys_min and ys_max:
            height_m = round(max(ys_max) - min(ys_min), 4)
    except Exception:
        height_m = None

    return {
        "has_skin": has_skin,
        "has_mesh": has_mesh,
        "bone_count": len(bones),
        "bones": bones,
        "mesh_count": len(meshes),
        "animation_count": len(anims),
        "animations": [str(a.get("name") or f"Clip_{i}") for i, a in enumerate(anims)],
        "height_m": height_m,
    }


def _strip_bone_prefixes(name: str) -> str:
    text = name.strip()
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    if "/" in text:
        text = text.rsplit("/", 1)[-1]
    if ":" in text:
        head, tail = text.split(":", 1)
        if head.lower() in ("mixamorig", "rigify", "armature", "skeleton", "character", "bip01"):
            text = tail
        else:
            text = tail
    for _ in range(4):
        updated = _PREFIX_RE.sub("", text)
        if updated == text:
            break
        text = updated
    return text.strip()


def _bone_keys(name: str) -> List[Tuple[int, str]]:
    """Return prioritized lookup keys (tier, normalized_name) for matching bone names."""
    if not name:
        return []
    stripped = _strip_bone_prefixes(name)
    sanitized = re.sub(r"[^a-z0-9]+", "", stripped.casefold())
    keys: List[Tuple[int, str]] = [
        (0, name),
        (1, name.casefold()),
        (2, stripped.casefold()),
    ]
    if sanitized:
        keys.append((3, sanitized))

    lower_s = stripped.casefold()
    side_prefix = None
    core = None
    if lower_s.endswith((".l", "_l")):
        side_prefix, core = "left", lower_s[:-2]
    elif lower_s.endswith((".r", "_r")):
        side_prefix, core = "right", lower_s[:-2]
    if side_prefix and core:
        core_san = re.sub(r"[^a-z0-9]+", "", core)
        if core_san:
            keys.append((4, side_prefix + core_san))
            alias = BONE_ALIASES.get(side_prefix + core_san) or BONE_ALIASES.get(core_san + side_prefix[0])
            if alias:
                keys.append((5, alias))

    if sanitized:
        alias = BONE_ALIASES.get(sanitized)
        if alias:
            keys.append((5, alias))
    return keys


def build_bone_lookup(doc: Dict[str, Any]) -> Dict[Tuple[int, str], int]:
    """Build a prioritized node lookup table preferring skin joints over non-joint nodes."""
    nodes = doc.get("nodes") or []
    skins = doc.get("skins") or []
    joint_indices: List[int] = []
    seen = set()
    for skin in skins:
        skel = skin.get("skeleton")
        if isinstance(skel, int) and 0 <= skel < len(nodes) and skel not in seen:
            seen.add(skel)
            joint_indices.append(skel)
        for j in skin.get("joints", []):
            if 0 <= j < len(nodes) and j not in seen:
                seen.add(j)
                joint_indices.append(j)

    other_non_mesh = [i for i, n in enumerate(nodes) if i not in seen and "mesh" not in n]
    other_mesh = [i for i, n in enumerate(nodes) if i not in seen and "mesh" in n]
    ordered = joint_indices + other_non_mesh + other_mesh

    table: Dict[Tuple[int, str], int] = {}
    for idx in ordered:
        name = nodes[idx].get("name")
        if not name:
            continue
        for tier_key in _bone_keys(str(name)):
            table.setdefault(tier_key, idx)
    return table


def match_bone_node(name: str, lookup: Dict[Tuple[int, str], int]) -> Optional[int]:
    """Match a source bone name against a target node lookup table."""
    for tier_key in _bone_keys(name):
        if tier_key in lookup:
            return lookup[tier_key]
    return None


def _is_ignored_clip_node(name: str) -> bool:
    stripped = _strip_bone_prefixes(name).casefold()
    return not name or name.casefold() == "clip_fx" or stripped == "clip_fx"


def _copy_animation_into(
    dst_doc: Dict[str, Any],
    dst_bin: bytearray,
    char_lookup: Dict[Tuple[int, str], int],
    clip_doc: Dict[str, Any],
    clip_bin: bytes | bytearray,
    anim: Dict[str, Any],
    clip_name: str,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    clip_nodes = clip_doc.get("nodes") or []
    samplers_src = anim.get("samplers") or []
    channels_src = anim.get("channels") or []

    accessor_cache: Dict[Tuple[int, str], int] = {}
    new_samplers: List[Dict[str, Any]] = []
    new_channels: List[Dict[str, Any]] = []
    seen_targets = set()
    max_duration = 0.0

    def clone_acc(src_idx: int, role: str) -> Tuple[int, float]:
        nonlocal max_duration
        cache_key = (src_idx, role)
        if cache_key in accessor_cache:
            return accessor_cache[cache_key], 0.0

        src_acc = clip_doc["accessors"][src_idx]
        arr = read_accessor(clip_doc, clip_bin, src_idx)
        data = np.ascontiguousarray(arr, dtype="<f4")
        kind = src_acc["type"]
        min_v: Optional[List[float]] = None
        max_v: Optional[List[float]] = None
        dur = 0.0
        if role == "input":
            flat = data.reshape(-1)
            if len(flat):
                min_v = [float(flat.min())]
                max_v = [float(flat.max())]
                dur = float(flat[-1])
        new_idx = _append_accessor(
            dst_bin,
            dst_doc,
            data.tobytes(),
            component=5126,
            kind=kind,
            count=int(src_acc["count"]),
            min_vals=min_v,
            max_vals=max_v,
        )
        accessor_cache[cache_key] = new_idx
        return new_idx, dur

    for ch in channels_src:
        target = ch.get("target") or {}
        node_idx = target.get("node")
        path = target.get("path")
        if node_idx is None or path not in ("translation", "rotation", "scale"):
            continue
        if not 0 <= node_idx < len(clip_nodes):
            continue
        src_name = str(clip_nodes[node_idx].get("name") or "")
        if _is_ignored_clip_node(src_name):
            continue
        dst_node = match_bone_node(src_name, char_lookup)
        if dst_node is None:
            continue
        if (dst_node, path) in seen_targets:
            continue

        sampler_idx = ch.get("sampler")
        if sampler_idx is None or not 0 <= sampler_idx < len(samplers_src):
            continue
        src_sampler = samplers_src[sampler_idx]
        in_acc, dur = clone_acc(src_sampler["input"], "input")
        out_acc, _ = clone_acc(src_sampler["output"], "output")
        if dur > max_duration:
            max_duration = dur

        seen_targets.add((dst_node, path))
        new_samplers.append(
            {
                "input": in_acc,
                "output": out_acc,
                "interpolation": src_sampler.get("interpolation", "LINEAR"),
            }
        )
        new_channels.append(
            {
                "sampler": len(new_samplers) - 1,
                "target": {"node": dst_node, "path": path},
            }
        )

    matched_bones = len({ch["target"]["node"] for ch in new_channels})
    stats = {
        "matched_bones": matched_bones,
        "mapped_channels": len(new_channels),
        "total_channels": len(channels_src),
        "duration_s": round(float(max_duration), 4),
    }
    return {"name": clip_name, "samplers": new_samplers, "channels": new_channels}, stats


def _sanitize_accessor_bounds(
    acc: Dict[str, Any],
    arr: np.ndarray,
    *,
    force_minmax: bool = False,
) -> None:
    """Ensure GLTF accessor min/max bounds match component length and contain only finite numbers."""
    count = int(arr.shape[0]) if arr.ndim >= 1 else 0
    if count <= 0:
        acc.pop("min", None)
        acc.pop("max", None)
        return
    if not (force_minmax or "min" in acc or "max" in acc or acc.get("type") == "VEC3"):
        return
    arr2 = arr.reshape(count, -1)
    if not np.isfinite(arr2).all():
        acc.pop("min", None)
        acc.pop("max", None)
        return
    if acc.get("componentType") in (5120, 5121, 5122, 5123, 5125) and not acc.get("normalized"):
        acc["min"] = [int(v) for v in arr2.min(axis=0).tolist()]
        acc["max"] = [int(v) for v in arr2.max(axis=0).tolist()]
    else:
        acc["min"] = [float(v) for v in arr2.min(axis=0).tolist()]
        acc["max"] = [float(v) for v in arr2.max(axis=0).tolist()]


def compact_glb_with_animations(
    src_doc: Dict[str, Any],
    src_bin: bytes | bytearray,
    selected_animations: List[Dict[str, Any]],
) -> Tuple[Dict[str, Any], bytearray]:
    """Rebuild a GLB document keeping scene/meshes/skins/images and only ``selected_animations`` with 4-byte padding."""
    out_doc = copy.deepcopy(src_doc)
    old_accessors = out_doc.get("accessors") or []
    old_views = out_doc.get("bufferViews") or []

    new_bin = bytearray()
    new_views: List[Dict[str, Any]] = []
    new_accessors: List[Dict[str, Any]] = []
    acc_remap: Dict[Tuple[int, bool], int] = {}
    view_remap: Dict[int, int] = {}

    def copy_raw_view(old_view_idx: int, target: Optional[int] = None) -> int:
        if old_view_idx in view_remap:
            return view_remap[old_view_idx]
        ov = old_views[old_view_idx]
        start = int(ov.get("byteOffset", 0))
        length = int(ov["byteLength"])
        chunk = bytes(src_bin[start : start + length])
        while len(new_bin) % 4:
            new_bin.append(0)
        off = len(new_bin)
        new_bin.extend(chunk)
        nv: Dict[str, Any] = {"buffer": 0, "byteOffset": off, "byteLength": len(chunk)}
        t_val = ov.get("target", target)
        if t_val is not None:
            nv["target"] = t_val
        if "byteStride" in ov:
            nv["byteStride"] = ov["byteStride"]
        new_views.append(nv)
        idx = len(new_views) - 1
        view_remap[old_view_idx] = idx
        return idx

    def copy_accessor(old_acc_idx: int, *, as_anim_role: Optional[str] = None, target: Optional[int] = None) -> int:
        force_float = as_anim_role is not None
        key = (old_acc_idx, force_float)
        if key in acc_remap:
            return acc_remap[key]
        src_acc = old_accessors[old_acc_idx]
        if force_float or "bufferView" not in src_acc or src_acc.get("sparse"):
            # values kept apart (the shapes of a face are often saved so) are written out in full: their own views are not carried over
            whole = not (force_float or src_acc.get("normalized") or src_acc["componentType"] == 5126)
            data = np.ascontiguousarray(read_accessor(src_doc, src_bin, old_acc_idx), dtype=np.dtype(CT[src_acc["componentType"]]) if whole else "<f4")
            while len(new_bin) % 4:
                new_bin.append(0)
            off = len(new_bin)
            raw = data.tobytes()
            new_bin.extend(raw)
            new_views.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
            new_acc: Dict[str, Any] = {
                "bufferView": len(new_views) - 1,
                "componentType": src_acc["componentType"] if whole else 5126,
                "count": int(src_acc["count"]),
                "type": src_acc["type"],
            }
            _sanitize_accessor_bounds(new_acc, data, force_minmax=(as_anim_role == "input"))
        else:
            arr = read_accessor(src_doc, src_bin, old_acc_idx)
            old_bv_idx = src_acc["bufferView"]
            ov = old_views[old_bv_idx]
            if ov.get("byteStride"):
                # De-interleave into a clean tightly packed view so no byteStride padding issues remain.
                dt = np.dtype(CT[src_acc["componentType"]])
                raw_arr = np.ascontiguousarray(arr, dtype=dt)
                while len(new_bin) % 4:
                    new_bin.append(0)
                off = len(new_bin)
                raw = raw_arr.tobytes()
                new_bin.extend(raw)
                bv_dict: Dict[str, Any] = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
                if ov.get("target", target) is not None:
                    bv_dict["target"] = ov.get("target", target)
                new_views.append(bv_dict)
                bv_idx = len(new_views) - 1
                new_acc = copy.deepcopy(src_acc)
                new_acc["bufferView"] = bv_idx
                new_acc.pop("byteOffset", None)
            else:
                # Copy only this accessor's tight slice to drop unrelated sibling data and guarantee 4-byte offset.
                dt = np.dtype(CT[src_acc["componentType"]])
                nc = NC[src_acc["type"]]
                count = int(src_acc["count"])
                start = int(ov.get("byteOffset", 0)) + int(src_acc.get("byteOffset", 0))
                byte_len = count * dt.itemsize * nc
                chunk = bytes(src_bin[start : start + byte_len])
                while len(new_bin) % 4:
                    new_bin.append(0)
                off = len(new_bin)
                new_bin.extend(chunk)
                bv_dict = {"buffer": 0, "byteOffset": off, "byteLength": len(chunk)}
                if ov.get("target", target) is not None:
                    bv_dict["target"] = ov.get("target", target)
                new_views.append(bv_dict)
                new_acc = copy.deepcopy(src_acc)
                new_acc["bufferView"] = len(new_views) - 1
                new_acc.pop("byteOffset", None)
            _sanitize_accessor_bounds(new_acc, arr, force_minmax=False)

        new_accessors.append(new_acc)
        new_idx = len(new_accessors) - 1
        acc_remap[key] = new_idx
        return new_idx

    for image in out_doc.get("images") or []:
        if "bufferView" in image:
            image["bufferView"] = copy_raw_view(image["bufferView"])

    for mesh in out_doc.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            for k, v in list(attrs.items()):
                attrs[k] = copy_accessor(v, target=34962)
            if "indices" in prim:
                prim["indices"] = copy_accessor(prim["indices"], target=34963)
            for tgt in prim.get("targets") or []:
                for k, v in list(tgt.items()):
                    tgt[k] = copy_accessor(v)

    for skin in out_doc.get("skins") or []:
        if "inverseBindMatrices" in skin:
            skin["inverseBindMatrices"] = copy_accessor(skin["inverseBindMatrices"])

    new_anims: List[Dict[str, Any]] = []
    for anim in selected_animations:
        cloned = copy.deepcopy(anim)
        for sampler in cloned.get("samplers") or []:
            sampler["input"] = copy_accessor(sampler["input"], as_anim_role="input")
            sampler["output"] = copy_accessor(sampler["output"], as_anim_role="output")
        new_anims.append(cloned)

    out_doc["animations"] = new_anims
    out_doc["bufferViews"] = new_views
    out_doc["accessors"] = new_accessors
    out_doc["buffers"] = [{"byteLength": len(new_bin)}] if (new_bin or new_views) else []
    return out_doc, new_bin


def extract_single_animation_glb(
    src_glb: Path | str,
    dst_glb: Path | str,
    clip_selector: str | int | None = None,
) -> Dict[str, Any]:
    """Extract one animation clip from ``src_glb`` into a standalone valid GLB ``dst_glb``."""
    src_doc, src_bin = split_glb(Path(src_glb).read_bytes())
    anims = src_doc.get("animations") or []
    if not anims:
        raise ValueError(f"В файле {Path(src_glb).name} нет ни одной анимации")

    chosen_idx: Optional[int] = None
    if clip_selector is None or clip_selector == "":
        chosen_idx = 0
    elif isinstance(clip_selector, int) and not isinstance(clip_selector, bool):
        if not 0 <= clip_selector < len(anims):
            raise ValueError(f"Индекс клипа {clip_selector} вне диапазона (всего {len(anims)})")
        chosen_idx = clip_selector
    else:
        want = str(clip_selector).strip()
        names = [str(a.get("name") or f"Clip_{i}") for i, a in enumerate(anims)]
        for i, nm in enumerate(names):
            if nm == want:
                chosen_idx = i
                break
        if chosen_idx is None:
            want_cf = want.casefold()
            for i, nm in enumerate(names):
                if nm.casefold() == want_cf:
                    chosen_idx = i
                    break
        if chosen_idx is None and want.isdigit():
            idx = int(want)
            if 0 <= idx < len(anims):
                chosen_idx = idx
        if chosen_idx is None:
            raise ValueError(f"Клип {want!r} не найден в {Path(src_glb).name}")

    chosen_anim = anims[chosen_idx]
    chosen_name = str(chosen_anim.get("name") or f"Clip_{chosen_idx}")
    out_doc, out_bin = compact_glb_with_animations(src_doc, src_bin, [chosen_anim])

    duration_s = 0.0
    for sampler in out_doc["animations"][0].get("samplers") or []:
        acc = out_doc["accessors"][sampler["input"]]
        mx = acc.get("max")
        if isinstance(mx, list) and mx:
            duration_s = max(duration_s, float(mx[0]))

    dst_path = Path(dst_glb)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(join_glb(out_doc, out_bin))
    return {
        "clip_name": chosen_name,
        "clip_index": chosen_idx,
        "channel_count": len(out_doc["animations"][0].get("channels") or []),
        "duration_s": round(float(duration_s), 4),
        "byte_size": dst_path.stat().st_size,
    }


def merge_animation_pack_glb(
    char_glb: Path | str,
    slot_clips: List[Tuple[str, Path | str]],
    out_glb: Path | str,
) -> Dict[str, Any]:
    """Merge a rigged character GLB and multiple slot clips into one multi-animation GLB 2.0."""
    if not slot_clips:
        raise ValueError("Нет клипов для объединения в пакет GLB")

    char_doc, char_bin = split_glb(Path(char_glb).read_bytes())
    dst_doc = copy.deepcopy(char_doc)
    dst_bin = bytearray(char_bin)
    char_lookup = build_bone_lookup(dst_doc)
    dst_doc["animations"] = []

    clip_reports: List[Dict[str, Any]] = []
    for slot_name, clip_path in slot_clips:
        clip_doc, clip_bin = split_glb(Path(clip_path).read_bytes())
        anims = clip_doc.get("animations") or []
        if not anims:
            raise ValueError(f"В клипе для слота «{slot_name}» нет анимаций")
        new_anim, stats = _copy_animation_into(
            dst_doc, dst_bin, char_lookup, clip_doc, clip_bin, anims[0], str(slot_name)
        )
        if stats["matched_bones"] == 0 or not new_anim["channels"]:
            raise ValueError(f"Ни одна кость клипа для слота «{slot_name}» не совпала со скелетом персонажа")
        dst_doc["animations"].append(new_anim)
        clip_reports.append({"slot": str(slot_name), **stats})

    out_path = Path(out_glb)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(join_glb(dst_doc, dst_bin))
    return {
        "animations": [a["name"] for a in dst_doc["animations"]],
        "clip_count": len(dst_doc["animations"]),
        "clips": clip_reports,
        "byte_size": out_path.stat().st_size,
    }


def build_clip_folder_pack(
    char_glb: Path | str,
    slot_entries: List[Dict[str, Any]],
    out_zip: Path | str,
    out_manifest: Path | str,
) -> Dict[str, Any]:
    """Build a folder-structured animation pack (character.glb + clips/<slot>.glb + manifest.json) as a ZIP."""
    if not slot_entries:
        raise ValueError("Нет клипов для упаковки в архив")

    char_src = Path(char_glb)
    char_rig = inspect_glb_rig(char_src)

    with tempfile.TemporaryDirectory(prefix="bb-pack-") as tmp_dir:
        stage = Path(tmp_dir)
        clips_dir = stage / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(char_src, stage / "character.glb")

        manifest_clips: List[Dict[str, Any]] = []
        used_names = set()
        for entry in slot_entries:
            slot = str(entry["slot"]).strip()
            safe_slot = re.sub(r"[^A-Za-z0-9_.-]+", "_", slot).strip("._") or "clip"
            if safe_slot in used_names:
                raise ValueError(f"Повторяющееся имя слота в пакете: {slot!r}")
            used_names.add(safe_slot)

            clip_src = Path(entry["path"])
            if not clip_src.is_file():
                raise ValueError(f"Файл клипа для слота «{slot}» не найден: {clip_src.name}")
            dst_clip = clips_dir / f"{safe_slot}.glb"
            shutil.copy2(clip_src, dst_clip)

            clip_info = inspect_glb_rig(dst_clip)
            manifest_clips.append(
                {
                    "slot": slot,
                    "title": str(entry.get("title") or slot),
                    "file": f"clips/{safe_slot}.glb",
                    "animations": clip_info["animations"],
                    "byte_size": dst_clip.stat().st_size,
                }
            )

        manifest = {
            "schema": "buildbible.animation_pack/1",
            "character": "character.glb",
            "character_rig": char_rig,
            "clip_count": len(manifest_clips),
            "clips": manifest_clips,
        }
        manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        (stage / "manifest.json").write_text(manifest_text, encoding="utf-8")

        out_manifest_path = Path(out_manifest)
        out_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        out_manifest_path.write_text(manifest_text, encoding="utf-8")

        out_zip_path = Path(out_zip)
        out_zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(stage / "character.glb", "character.glb")
            zf.write(stage / "manifest.json", "manifest.json")
            for item in manifest_clips:
                zf.write(stage / item["file"], item["file"])

    return {
        "clip_count": len(manifest_clips),
        "zip_bytes": Path(out_zip).stat().st_size,
        "manifest": manifest,
    }


def sample_glb_skeleton_positions(
    clip_glb: Path | str,
    fps: int = 30,
    max_frames: Optional[int] = None,
    clip_name: Optional[str] = None,
) -> Tuple[np.ndarray, Skeleton, float]:
    """Sample world joint positions and a Skeleton from any animated GLB clip: the named one, else the first.

    Row ``f`` is the pose at ``f / fps``: checks report these rows as frame numbers. ``max_frames`` spreads fewer
    rows over a longer clip, so rows stop being frames; pass it only where frame numbers are not reported.
    """
    doc, binary = split_glb(Path(clip_glb).read_bytes())
    anims = doc.get("animations") or []
    if not anims:
        raise ValueError("В GLB-файле нет анимаций")
    anim = next((a for a in anims if a.get("name") == clip_name), None) if clip_name else anims[0]
    if anim is None:
        raise ValueError(f"В файле {Path(clip_glb).name} нет клипа «{clip_name}»")
    nodes = doc.get("nodes") or []
    if not nodes:
        raise ValueError("В GLB-файле нет узлов")

    parent_map = [-1] * len(nodes)
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            if 0 <= c < len(nodes):
                parent_map[c] = i

    tracks: Dict[Tuple[int, str], Tuple[np.ndarray, np.ndarray, str]] = {}
    duration = 0.0
    for ch in anim.get("channels", []):
        target = ch.get("target") or {}
        node_idx = target.get("node")
        path = target.get("path")
        if node_idx is None or path not in ("translation", "rotation", "scale"):
            continue
        sampler = anim["samplers"][ch["sampler"]]
        ts = read_accessor(doc, binary, sampler["input"])[:, 0].astype(np.float64)
        vals = read_accessor(doc, binary, sampler["output"]).astype(np.float64)
        if len(ts) == 0:
            continue
        duration = max(duration, float(ts[-1]))
        tracks[(node_idx, path)] = (ts, vals, sampler.get("interpolation", "LINEAR"))

    if not tracks:
        raise ValueError("В анимации GLB нет поддерживаемых каналов трансформации")

    # Determine skeleton nodes: skin joints first, else animated nodes + ancestors.
    skins = doc.get("skins") or []
    if skins and skins[0].get("joints"):
        bone_nodes = list(skins[0]["joints"])
    else:
        anim_nodes = sorted({n for n, _ in tracks})
        keep = set(anim_nodes)
        for n in list(anim_nodes):
            cur = parent_map[n]
            while cur >= 0:
                keep.add(cur)
                cur = parent_map[cur]
        bone_nodes = [i for i in sorted(keep) if "mesh" not in nodes[i]]
        if not bone_nodes:
            bone_nodes = sorted(keep)

    idx_to_bone = {node_i: bone_i for bone_i, node_i in enumerate(bone_nodes)}
    names = [str(nodes[i].get("name") or f"bone_{i}") for i in bone_nodes]
    parents = [idx_to_bone.get(parent_map[i], -1) for i in bone_nodes]
    offsets = np.array([nodes[i].get("translation", [0.0, 0.0, 0.0]) for i in bone_nodes], dtype=float)

    # Identify feet if present.
    foot_candidates = []
    for key in (
        "leftfoot",
        "rightfoot",
        "lefttoebase",
        "righttoebase",
        "footl",
        "footr",
        "balll",
        "ballr",
        "toes01l",
        "toes01r",
    ):
        for bi, nm in enumerate(names):
            if re.sub(r"[^a-z0-9]+", "", _strip_bone_prefixes(nm).casefold()) == key:
                foot_candidates.append(bi)
                break
    skeleton = Skeleton(
        key="glb_rig",
        names=names,
        parents=parents,
        offsets=offsets,
        hips=(),
        end_effectors=tuple(foot_candidates[:2]),
    )

    frame_count = max(1, int(round(duration * fps)) + 1)
    if max_frames is not None:
        frame_count = max(1, min(max_frames, frame_count))
    times = np.linspace(0.0, duration, frame_count) if duration > 0 else np.array([0.0])

    def eval_track(ts: np.ndarray, vals: np.ndarray, mode: str, t: float, is_rot: bool) -> np.ndarray:
        if mode == "CUBICSPLINE":
            vals = vals[1::3]
        i = int(np.searchsorted(ts, t, side="right") - 1)
        i = max(0, min(i, len(ts) - 1))
        j = min(i + 1, len(ts) - 1)
        if j == i or mode == "STEP" or ts[j] == ts[i]:
            v = vals[i]
        else:
            u = float((min(max(t, ts[0]), ts[-1]) - ts[i]) / (ts[j] - ts[i]))
            if is_rot:
                a, b = vals[i], vals[j]
                d = float(a @ b)
                if d < 0:
                    b, d = -b, -d
                if d > 0.9995:
                    v = a + u * (b - a)
                else:
                    th = math.acos(min(1.0, max(-1.0, d)))
                    v = (math.sin((1.0 - u) * th) * a + math.sin(u * th) * b) / math.sin(th)
            else:
                v = vals[i] + (vals[j] - vals[i]) * u
        if is_rot:
            norm = float(np.linalg.norm(v))
            return v / norm if norm > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0])
        return v

    all_positions = np.zeros((frame_count, len(bone_nodes), 3), dtype=float)
    for f, t in enumerate(times):
        world_mats: List[Optional[np.ndarray]] = [None] * len(nodes)

        def get_world(ni: int) -> np.ndarray:
            if world_mats[ni] is not None:
                return world_mats[ni]  # type: ignore[return-value]
            nd = nodes[ni]
            if (ni, "translation") not in tracks and (ni, "rotation") not in tracks and (ni, "scale") not in tracks and "matrix" in nd:
                local = np.array(nd["matrix"], dtype=float).reshape(4, 4).T
            else:
                tr = (
                    eval_track(*tracks[(ni, "translation")], t, False)
                    if (ni, "translation") in tracks
                    else np.asarray(nd.get("translation", [0.0, 0.0, 0.0]), float)
                )
                rt = (
                    eval_track(*tracks[(ni, "rotation")], t, True)
                    if (ni, "rotation") in tracks
                    else np.asarray(nd.get("rotation", [0.0, 0.0, 0.0, 1.0]), float)
                )
                sc = (
                    eval_track(*tracks[(ni, "scale")], t, False)
                    if (ni, "scale") in tracks
                    else np.asarray(nd.get("scale", [1.0, 1.0, 1.0]), float)
                )
                local = np.eye(4, dtype=float)
                local[:3, :3] = _quat_matrix(rt) * sc[None, :]
                local[:3, 3] = tr
            p = parent_map[ni]
            world_mats[ni] = local if p < 0 else get_world(p) @ local
            return world_mats[ni]  # type: ignore[return-value]

        for bi, ni in enumerate(bone_nodes):
            all_positions[f, bi] = get_world(ni)[:3, 3]

    return all_positions, skeleton, float(duration)


def scene_triangles(path: Path | str) -> Tuple[np.ndarray, np.ndarray]:
    """Every triangle of a GLB where the scene puts it: ``(points, faces)``. A skinned mesh stands as it was bound."""
    doc, binary = split_glb(Path(path).read_bytes())
    world, points, faces, start = _compute_world_matrices(doc), [], [], 0
    for i, node in enumerate(doc.get("nodes") or []):
        if "mesh" not in node:
            continue
        m = np.eye(4) if "skin" in node else world[i]
        for prim in doc["meshes"][node["mesh"]].get("primitives", []):
            attrs = prim.get("attributes") or {}
            if prim.get("mode", 4) != 4 or "POSITION" not in attrs:
                continue
            at = read_accessor(doc, binary, attrs["POSITION"]).astype(np.float64)
            corners = read_accessor(doc, binary, prim["indices"]).reshape(-1).astype(np.int64) if "indices" in prim else np.arange(len(at))
            corners = corners[:len(corners) // 3 * 3].reshape(-1, 3)
            if len(corners):
                points.append(at @ m[:3, :3].T + m[:3, 3])
                faces.append(corners + start)
                start += len(at)
    if not faces:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    return np.concatenate(points), np.concatenate(faces)
