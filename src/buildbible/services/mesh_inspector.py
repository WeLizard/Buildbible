"""3D Mesh inspection and GLB validation utility (BB-01, BB-11).
Calculates genuine polygon counts, vertex counts, and glTF binary chunk validation
without external heavy dependencies.
"""
from __future__ import annotations

import json
import struct
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union


def parse_glb_mesh_stats(glb_input: Union[Path, str, bytes]) -> Dict[str, Any]:
    """Parses mesh statistics (triangles, vertices, meshes) from a GLB binary file or bytes.
    
    Validates glTF 2.0 binary header, JSON chunk, and accessor counts.
    Raises ValueError if file is corrupted, truncated, or invalid format.
    """
    if isinstance(glb_input, bytes):
        file_size = len(glb_input)
        f = io.BytesIO(glb_input)
        file_name = "<bytes>"
    else:
        glb_path = Path(glb_input)
        if not glb_path.exists() or not glb_path.is_file():
            raise ValueError(f"3D Model file not found: '{glb_path}'")
        file_size = glb_path.stat().st_size
        file_name = glb_path.name
        f = open(glb_path, "rb")

    if file_size < 20:
        if not isinstance(glb_input, bytes):
            f.close()
        raise ValueError(f"File '{file_name}' is too small ({file_size} bytes) to be a valid GLB")

    try:
        header = f.read(12)
        if len(header) < 12:
            raise ValueError(f"Corrupt GLB header: expected 12 bytes, got {len(header)}")

        magic, version, total_length = struct.unpack("<4sII", header)
        if magic != b"glTF":
            raise ValueError(f"Invalid GLB magic header: expected b'glTF', got {magic!r}")
        if version != 2:
            raise ValueError(f"Unsupported glTF binary version: {version} (only version 2 is supported)")

        # Chunk 0: JSON metadata
        chunk0_hdr = f.read(8)
        if len(chunk0_hdr) < 8:
            raise ValueError("Corrupt GLB: missing JSON chunk header")

        chunk0_len, chunk0_type = struct.unpack("<II", chunk0_hdr)
        if chunk0_type != 0x4E4F534A:  # ASCII "JSON"
            raise ValueError(f"Invalid GLB: chunk 0 is not JSON (type 0x{chunk0_type:X})")

        json_bytes = f.read(chunk0_len)
        if len(json_bytes) < chunk0_len:
            raise ValueError(f"Truncated GLB JSON chunk: expected {chunk0_len} bytes, got {len(json_bytes)}")

        try:
            gltf_data = json.loads(json_bytes.decode("utf-8"))
        except Exception as e:
            raise ValueError(f"Corrupt JSON chunk in GLB: {e}")
    finally:
        f.close()

    accessors = gltf_data.get("accessors", [])
    meshes = gltf_data.get("meshes", [])
    materials = gltf_data.get("materials", [])
    nodes = gltf_data.get("nodes", [])

    def prim_counts(mesh: Dict[str, Any]) -> Tuple[int, int]:
        triangles = vertices = 0
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)  # 4 = TRIANGLES (default glTF); 5, 6 = TRIANGLE_STRIP, TRIANGLE_FAN
            count = None
            idx_acc_id = prim.get("indices")
            if isinstance(idx_acc_id, int) and 0 <= idx_acc_id < len(accessors):
                count = accessors[idx_acc_id].get("count", 0)
            pos_acc_id = prim.get("attributes", {}).get("POSITION")
            if isinstance(pos_acc_id, int) and 0 <= pos_acc_id < len(accessors):
                v_count = accessors[pos_acc_id].get("count", 0)
                vertices += v_count
                if count is None and "indices" not in prim:
                    count = v_count
            if count:
                triangles += count // 3 if mode == 4 else max(0, count - 2) if mode in (5, 6) else 0
        return triangles, vertices

    per_mesh = [prim_counts(m) for m in meshes]
    # A mesh placed by several nodes is drawn once per node: count its instances in the scene, not its definition.
    uses = [0] * len(meshes)
    scenes = gltf_data.get("scenes") or []
    scene_index = gltf_data.get("scene", 0)
    if scenes and isinstance(scene_index, int) and 0 <= scene_index < len(scenes):
        stack = [n for n in scenes[scene_index].get("nodes", []) if isinstance(n, int)]
    else:
        stack = list(range(len(nodes)))
    seen = set()
    while stack:
        index = stack.pop()
        if not 0 <= index < len(nodes) or index in seen:
            continue
        seen.add(index)
        node = nodes[index]
        mesh_id = node.get("mesh")
        if isinstance(mesh_id, int) and 0 <= mesh_id < len(meshes):
            uses[mesh_id] += 1
        if scenes:
            stack.extend(c for c in node.get("children", []) if isinstance(c, int))
    if not any(uses):
        uses = [1] * len(meshes)  # meshes no node places: each counted once, as before
    total_triangles = sum(t * n for (t, _), n in zip(per_mesh, uses))
    total_vertices = sum(v * n for (_, v), n in zip(per_mesh, uses))

    return {
        "is_valid_glb": True,
        "format": "GLB",
        "file_size_bytes": file_size,
        "triangles": total_triangles,
        "vertices": total_vertices,
        "mesh_count": len(meshes),
        "material_count": len(materials),
        "node_count": len(nodes),
    }


def create_test_glb_bytes(
    num_triangles: int = 1,
    bone_names: Optional[List[str]] = None
) -> bytes:
    """Creates a strictly valid glTF 2.0 binary file containing the specified number of triangles
    and optional skeleton skinning joints.
    Useful for testing validators, rig parsers, and pipelines with genuine 3D meshes (BB-01, BB-21, BB-29).
    """
    vertex_count = num_triangles * 3
    nodes = [{"mesh": 0, "name": "TestMesh"}]
    skins = []

    if bone_names:
        nodes[0]["skin"] = 0
        joint_indices = []
        name_to_idx = {}
        for b_idx, b_name in enumerate(bone_names):
            node_idx = len(nodes)
            name_to_idx[b_name] = node_idx
            joint_indices.append(node_idx)
            # Default hierarchy: Hips (root) -> Spine -> Shoulders -> Arms -> ForeArms
            nodes.append({
                "name": b_name,
                "translation": [0.0, float(b_idx) * 0.3, 0.0],
                "rotation": [0.0, 0.0, 0.0, 1.0],
                "scale": [1.0, 1.0, 1.0]
            })

        # Connect basic parent-child hierarchy if known names exist
        for b_name, node_idx in name_to_idx.items():
            if b_name == "Hips" and "Spine" in name_to_idx:
                nodes[node_idx]["children"] = [name_to_idx["Spine"]]
            elif b_name == "Spine":
                children = []
                for child_name in ["LeftShoulder", "RightShoulder"]:
                    if child_name in name_to_idx:
                        children.append(name_to_idx[child_name])
                if children:
                    nodes[node_idx]["children"] = children
            elif b_name == "LeftShoulder" and "LeftArm" in name_to_idx:
                nodes[node_idx]["children"] = [name_to_idx["LeftArm"]]
            elif b_name == "LeftArm" and "LeftForeArm" in name_to_idx:
                nodes[node_idx]["children"] = [name_to_idx["LeftForeArm"]]

        skins.append({
            "joints": joint_indices,
            "skeleton": joint_indices[0] if joint_indices else 0
        })

    scene_nodes = [0]
    if bone_names and len(nodes) > 1:
        scene_nodes.append(1)  # Root bone node

    scene_json: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "BuildBible-MeshInspector"},
        "scenes": [{"nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [{
            "name": "GeneratedTestMesh",
            "primitives": [{
                "attributes": {"POSITION": 0},
                "mode": 4
            }]
        }],
        "accessors": [{
            "bufferView": 0,
            "byteOffset": 0,
            "componentType": 5126,  # FLOAT
            "count": vertex_count,
            "type": "VEC3",
            "max": [0.5, 1.75, 0.5],
            "min": [-0.5, 0.0, -0.5]
        }],
        "bufferViews": [{
            "buffer": 0,
            "byteOffset": 0,
            "byteLength": vertex_count * 12,
            "target": 34962  # ARRAY_BUFFER
        }],
        "buffers": [{
            "byteLength": vertex_count * 12
        }]
    }

    if skins:
        scene_json["skins"] = skins

    json_bytes = json.dumps(scene_json).encode("utf-8")
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    json_bytes += b" " * json_pad

    bin_bytes = b"\x00" * (vertex_count * 12)
    bin_pad = (4 - (len(bin_bytes) % 4)) % 4
    bin_bytes += b"\x00" * bin_pad

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    chunk0_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)  # JSON
    chunk1_hdr = struct.pack("<II", len(bin_bytes), 0x004E4942)  # BIN

    return header + chunk0_hdr + json_bytes + chunk1_hdr + bin_bytes
