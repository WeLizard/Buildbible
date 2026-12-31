"""A figure with a face: the mannequin of the animator with eyes, brows and a mouth on its head, which fourteen of the common shapes move.
For checks of what plays a face track: the figure of a game cannot lie in the repository."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

MAN = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "extensions" / "motion_studio" / "ui" / "figures" / "man.glb"
SHAPES = ["eyeBlinkLeft", "eyeBlinkRight", "jawOpen", "mouthSmileLeft", "mouthSmileRight", "mouthFrownLeft", "mouthFrownRight", "mouthPucker", "mouthFunnel",
          "browInnerUp", "browDownLeft", "browDownRight", "browOuterUpLeft", "browOuterUpRight"]
MOUTH = .889  # how high it stands
WHITE, DARK, LIP = (.95, .95, .95), (.03, .04, .06), (.45, .06, .08)


def _ball(centre, half, rows=10, sides=16):
    """An ellipsoid: its places, its normals and its triangles. The figure looks along +x, its left is −z."""
    up, round_ = np.meshgrid(np.linspace(-np.pi / 2, np.pi / 2, rows), np.linspace(0, 2 * np.pi, sides + 1), indexing="ij")
    way = np.stack([np.cos(up) * np.cos(round_), np.sin(up), np.cos(up) * np.sin(round_)], -1).reshape(-1, 3)
    at = [(r * (sides + 1) + s, (r + 1) * (sides + 1) + s) for r in range(rows - 1) for s in range(sides)]
    return way * half + centre, way, np.array([t for a, b in at for t in ((a, b, a + 1), (a + 1, b, b + 1))])


def _face():
    """Every part of the face with what each shape does to it: (places, normals, triangles, colour, {shape: moved})."""
    for side, z in (("Left", -.018), ("Right", .018)):
        for centre, half, colour in (((.043, .945, z), (.008, .0085, .0095), WHITE), ((.0505, .945, z), (.002, .004, .004), DARK)):
            at, way, tris = _ball(np.array(centre), np.array(half))
            shut = np.zeros_like(at)
            shut[:, 1] = -(at[:, 1] - .945) * .92
            yield at, way, tris, colour, {f"eyeBlink{side}": shut}
        at, way, tris = _ball(np.array((.047, .9635, z)), np.array((.003, .002, .012)))
        inner = np.clip(1 - (np.abs(at[:, 2]) - .006) / .024, 0, 1)
        yield at, way, tris, DARK, {"browInnerUp": np.outer(inner, (0, .008, 0)), f"browDown{side}": np.outer(.3 + .7 * inner, (0, -.007, 0)),
                                    f"browOuterUp{side}": np.outer(1 - inner, (0, .009, 0))}
    at, way, tris = _ball(np.array((.05, MOUTH, 0)), np.array((.006, .0025, .017)), 12, 24)
    corner = {"Left": np.clip(-at[:, 2] / .017, 0, 1) ** 2, "Right": np.clip(at[:, 2] / .017, 0, 1) ** 2}
    low, height = at[:, 1] < MOUTH, at[:, 1] - MOUTH
    yield at, way, tris, LIP, {
        "jawOpen": np.outer(np.where(low, (1 - (at[:, 2] / .017) ** 2).clip(0), 0), (0, -.016, 0)),
        **{f"mouthSmile{s}": np.outer(c, (0, .008, -.004 if s == "Left" else .004)) for s, c in corner.items()},
        **{f"mouthFrown{s}": np.outer(c, (0, -.008, 0)) for s, c in corner.items()},
        "mouthPucker": np.stack([np.full(len(at), .003), height * .6, -at[:, 2] * .55], 1), "mouthFunnel": np.stack([np.full(len(at), .002), height * 1.6, -at[:, 2] * .4], 1)}


def figure(clips: bool = False) -> bytes:
    """The GLB. ``clips``: with the movements the mannequin has."""
    raw = MAN.read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    doc, body = json.loads(raw[20:20 + size]), bytearray(raw[28 + size:])
    if not clips:
        doc.pop("animations")
    skin = doc["skins"][0]
    head = next(i for i, joint in enumerate(skin["joints"]) if doc["nodes"][joint]["name"] == "mixamorig:Head")

    def put(values, kind, component, bounds=False):
        body.extend(b"\0" * (-len(body) % 4))
        data = values.tobytes()
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(body), "byteLength": len(data)})
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": component, "count": len(values), "type": kind,
                                 **({"min": values.min(0).tolist(), "max": values.max(0).tolist()} if bounds else {})})
        body.extend(data)
        return len(doc["accessors"]) - 1
    places, normals, triangles, colours, moved = [], [], [], [], {name: [] for name in SHAPES}
    count = 0
    for at, way, tris, colour, shapes in _face():
        places.append(at)
        normals.append(way)
        triangles.append(tris + count)
        colours.append(np.tile(colour, (len(at), 1)))
        for name in SHAPES:
            moved[name].append(shapes.get(name, np.zeros_like(at)))
        count += len(at)
    f4 = lambda parts: np.concatenate(parts).astype("<f4")  # noqa: E731
    joints, weights = np.zeros((count, 4), "<u2"), np.zeros((count, 4), "<f4")
    joints[:, 0], weights[:, 0] = head, 1
    doc["materials"].append({"name": "Лицо", "pbrMetallicRoughness": {"metallicFactor": 0, "roughnessFactor": .6}, "doubleSided": True})
    doc["meshes"].append({"name": "Лицо", "weights": [0.0] * len(SHAPES), "extras": {"targetNames": SHAPES}, "primitives": [{
        "attributes": {"POSITION": put(f4(places), "VEC3", 5126, True), "NORMAL": put(f4(normals), "VEC3", 5126), "COLOR_0": put(f4(colours), "VEC3", 5126),
                       "JOINTS_0": put(joints, "VEC4", 5123), "WEIGHTS_0": put(weights, "VEC4", 5126)},
        "indices": put(np.concatenate(triangles).astype("<u4").reshape(-1, 1), "SCALAR", 5125), "material": len(doc["materials"]) - 1,
        "targets": [{"POSITION": put(f4(moved[name]), "VEC3", 5126, True)} for name in SHAPES]}]})
    body_node = next(i for i, node in enumerate(doc["nodes"]) if node.get("mesh") == 0)
    doc["nodes"].append({"name": "Лицо", "mesh": len(doc["meshes"]) - 1, "skin": 0})
    next(node for node in doc["nodes"] if body_node in node.get("children", []))["children"].append(len(doc["nodes"]) - 1)
    body.extend(b"\0" * (-len(body) % 4))
    doc["buffers"][0]["byteLength"] = len(body)
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    return raw[:8] + struct.pack("<II", 28 + len(text) + len(body), len(text)) + b"JSON" + text + struct.pack("<I", len(body)) + b"BIN\0" + bytes(body)
