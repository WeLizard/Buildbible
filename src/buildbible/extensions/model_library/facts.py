"""What a model file says of itself at its very beginning: whether there is a mesh in it or only a movement, and whether it has a face.

A shelf of a thousand models cannot open every one. A GLB begins with its description, a binary FBX counts its objects near the
start: a few kilobytes of each are read, once for a state of the file (``shelf.py`` keeps the answers in the companion). The shapes of an
FBX lie further on: they are stepped over node by node, and only their names are read.
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from ..media_workbench.face_track import ARKIT

FBX = b"Kaydara FBX Binary  \x00"
MAX_JSON = 24 * 1024 * 1024      # the description of a GLB larger than this is not read
MAX_COUNTS = 1024 * 1024         # the counts of an FBX lie within so much of it
MAX_OBJECTS = 50000              # objects of an FBX that are stepped over when it has no counts
_LETTERS = re.compile(r"[^a-z]")
_FACE = {_LETTERS.sub("", name.lower()) for name in ARKIT}
_COUNT = re.compile(rb'ObjectType:\s*"(\w+)"\s*\{\s*Count:\s*(\d+)')


def read(path: Path) -> Dict[str, Any]:
    """``{mesh, bones, clips, face}``: is there a mesh, is there a skeleton, how many movements, and how many of the 52 common shapes
    of a face. Empty when the file does not tell (a scene of an editor, a broken file): it is a model then, until it is opened."""
    ext = path.suffix.lower()
    try:
        if ext == ".glb":
            return _gltf(_glb_json(path))
        if ext == ".gltf":
            return _gltf(json.loads(path.read_text(encoding="utf-8-sig"))) if path.stat().st_size <= MAX_JSON else {}
        if ext == ".fbx":
            return _fbx(path)
        return {"mesh": True, "bones": False, "clips": 0, "face": 0} if ext == ".obj" else {}
    except (OSError, ValueError, struct.error, RecursionError, OverflowError, MemoryError):
        return {}


def face_of(names: Iterable[Any]) -> int:
    """How many of the 52 common shapes are among the names of a model: «mouthSmile_L», «Head.mouthSmileLeft» and «blendShape1.mouthSmileLeft»
    are one of them."""
    found = set()
    for name in names:
        own = re.sub(r"^.*[.:](?=[A-Za-z])", "", str(name))
        side = re.search(r"[_.\- ]([LR])$", own)
        if side:
            own = own[:side.start()] + ("left" if side.group(1) == "L" else "right")
        found.add(re.sub("^(?:arkit|bs|facs)", "", _LETTERS.sub("", own.lower())))
    return len(found & _FACE)


def document(path: Path) -> Optional[Dict[str, Any]]:
    """What a GLB says of itself, None when it does not tell."""
    try:
        data = _glb_json(path)
    except (OSError, ValueError, struct.error, RecursionError, MemoryError):
        return None
    return data if isinstance(data, dict) else None


def _glb_json(path: Path) -> Any:
    with open(path, "rb") as f:
        head = f.read(20)
        if len(head) < 20 or head[:4] != b"glTF" or head[16:20] != b"JSON":
            return None
        size = struct.unpack("<I", head[12:16])[0]
        return json.loads(f.read(size)) if size <= MAX_JSON else None


def _gltf(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    many = lambda key: len(data[key]) if isinstance(data.get(key), list) else 0  # noqa: E731
    return {"mesh": many("meshes") > 0, "bones": many("skins") > 0, "clips": many("animations"), "face": face_of(_targets(data))}


def _targets(data: Dict[str, Any]) -> Iterable[Any]:
    listed = lambda value: value if isinstance(value, list) else []  # noqa: E731
    for mesh in listed(data.get("meshes")):
        for one in [mesh, *listed(mesh.get("primitives"))] if isinstance(mesh, dict) else []:
            extras = one.get("extras") if isinstance(one, dict) else None
            names = extras.get("targetNames") if isinstance(extras, dict) else None
            yield from names if isinstance(names, list) else []


def _fbx(path: Path) -> Dict[str, Any]:
    face = 0
    with open(path, "rb") as f:
        head = f.read(27)
        if not head.startswith(FBX):
            counts = {name.decode("ascii"): int(n) for name, n in _COUNT.findall(head + f.read(MAX_COUNTS))}
        else:
            wide = struct.unpack("<I", head[23:27])[0] >= 7500
            counts = _counts(f, wide)
            if counts and counts.get("Deformer") and counts.get("Geometry"):
                try:
                    face = _shapes(f, wide)
                except (ValueError, struct.error):
                    pass    # what the counts have said still holds
    if not counts:
        return {}
    return {"mesh": counts.get("Geometry", 0) > 0, "bones": counts.get("Deformer", 0) > 0, "clips": counts.get("AnimationStack", 0), "face": face}


def _node(f, wide: bool):
    """The next node of a binary FBX: (where it ends, how many bytes its properties take, its name)."""
    form, size = ("<QQQB", 25) if wide else ("<IIIB", 13)
    end, _, properties, letters = struct.unpack(form, f.read(size))
    name = f.read(letters)
    if end and end < f.tell() + properties:     # every node ends after itself: a damaged file must not lead back
        raise ValueError("узел FBX кончается раньше, чем начался")
    return end, properties, name


def _shapes(f, wide: bool) -> int:
    """The common shapes of a face among the shape channels of a binary FBX: nodes «Deformer» of «Objects», whose names and kinds are strings."""
    f.seek(27)
    size = 25 if wide else 13
    end, properties, name = _node(f, wide)
    while end and name != b"Objects":
        f.seek(end)
        end, properties, name = _node(f, wide)
    if not end:
        return 0
    f.seek(properties, 1)
    names = []
    for _ in range(MAX_OBJECTS):
        if f.tell() >= end - size:
            break
        last, properties, name = _node(f, wide)
        if not last:
            break
        if name == b"Deformer":
            said = f.read(min(properties, 1024))
            if b"BlendShapeChannel" in said and said[9:10] == b"S":     # its number (L and eight bytes), then its name
                letters = struct.unpack("<I", said[10:14])[0]
                names.append(said[14:14 + letters].split(b"\0")[0].decode("utf-8", "replace"))
        f.seek(last)
    return face_of(names)


def _counts(f, wide: bool) -> Optional[Dict[str, int]]:
    """How many objects of every kind a binary FBX holds: its node «Definitions», found by stepping over the ones before it. Some programs
    leave it without the kinds: then the objects themselves are counted, by the names of the nodes in «Objects»."""
    size = 25 if wide else 13
    node = lambda: _node(f, wide)  # noqa: E731
    end, properties, name = node()
    while end and name != b"Definitions":
        f.seek(end)
        end, properties, name = node()
    if not end or end - f.tell() > MAX_COUNTS:
        return None
    f.seek(properties, 1)
    found: Dict[str, int] = {}
    while f.tell() < end - size:
        last, properties, name = node()
        if not last:
            break
        said = f.read(min(properties, MAX_COUNTS))
        if name == b"ObjectType" and said[:1] == b"S":
            kind = said[5:5 + struct.unpack("<I", said[1:5])[0]].decode("ascii", "replace")
            while f.tell() < last - size:
                below, inner, word = node()
                if not below:
                    break
                value = f.read(min(inner, MAX_COUNTS))
                if word == b"Count" and value[:1] == b"I":
                    found[kind] = struct.unpack("<i", value[1:5])[0]
                f.seek(below)
        f.seek(last)
    if found:
        return found
    f.seek(end)
    end, properties, name = node()
    if name != b"Objects":
        return None
    f.seek(properties, 1)
    for _ in range(MAX_OBJECTS):
        if f.tell() >= end - size:
            break
        last, _, name = node()
        if not last:
            break
        kind = name.decode("ascii", "replace")
        found[kind] = found.get(kind, 0) + 1
        f.seek(last)
    return found
