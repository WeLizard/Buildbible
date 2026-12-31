"""A GLB changed in its place: new accessors are added to the file that was read, and what nobody uses any more is left out when it is written."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

from ..motion_studio import glb_utils

CODE = {"f4": 5126, "u1": 5121, "u2": 5123, "u4": 5125, "i1": 5120, "i2": 5122}


class Out:
    def __init__(self, doc: Dict[str, Any], binary: bytes) -> None:
        self.doc, self.binary = copy.deepcopy(doc), bytearray(binary)
        self.doc.setdefault("accessors", [])
        self.doc.setdefault("bufferViews", [])

    def view(self, data: bytes, target: Any = None) -> int:
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(data), **({"target": target} if target else {})})
        self.binary.extend(data)
        return len(self.doc["bufferViews"]) - 1

    def _add(self, accessor: Dict[str, Any]) -> int:
        self.doc["accessors"].append(accessor)
        return len(self.doc["accessors"]) - 1

    def put(self, values: np.ndarray, kind: str, bounds: bool = False, target: Any = 34962) -> int:
        values = np.ascontiguousarray(values)
        return self._add({"bufferView": self.view(values.tobytes(), target), "componentType": CODE[values.dtype.str[1:]], "count": int(len(values)), "type": kind,
                          **({"min": values.min(0).tolist(), "max": values.max(0).tolist()} if bounds else {})})

    def few(self, values: np.ndarray) -> int:
        """Rows of three numbers most of which are nothing: only the others are kept (``sparse``)."""
        values = np.asarray(values, "<f4")
        where = np.flatnonzero(np.abs(values).max(1) > 0)
        if len(where) > 0.7 * len(values):
            return self.put(values, "VEC3", bounds=True)
        where = where if len(where) else np.zeros(1, int)       # an empty list is not allowed there
        kind = "<u4" if len(values) > 65535 else "<u2"
        low, high = np.minimum(values.min(0), 0), np.maximum(values.max(0), 0)
        return self._add({"componentType": 5126, "count": int(len(values)), "type": "VEC3", "min": low.tolist(), "max": high.tolist(),
                          "sparse": {"count": int(len(where)), "indices": {"bufferView": self.view(where.astype(kind).tobytes()), "componentType": CODE[kind[1:]]}, "values": {"bufferView": self.view(values[where].tobytes())}}})

    def longer(self, mesh: int, had: int, more: int) -> None:
        """A clip that moves the shapes of a mesh tells the strength of every one of them: the new ones are nothing there."""
        nodes = {i for i, n in enumerate(self.doc.get("nodes") or []) if n.get("mesh") == mesh}
        for i in nodes:
            if "weights" in self.doc["nodes"][i]:
                self.doc["nodes"][i]["weights"] += [0.0] * more
        done: Dict[int, int] = {}
        for clip in self.doc.get("animations") or []:
            for channel in clip.get("channels") or []:
                if channel["target"].get("path") != "weights" or channel["target"].get("node") not in nodes or not had:
                    continue
                sampler = clip["samplers"][channel["sampler"]]
                old = sampler["output"]
                if old not in done:
                    rows = glb_utils.read_accessor(self.doc, self.binary, old).astype("<f4").reshape(-1, had)
                    done[old] = self.put(np.pad(rows, ((0, 0), (0, more))).ravel(), "SCALAR", target=None)
                sampler["output"] = done[old]

    def write(self, path: Path) -> None:
        Path(path).write_bytes(self.data())

    def data(self) -> bytes:
        """Only what is used, in the order it lies."""
        doc = self.doc
        spots: List[Any] = []       # (holder, key) of every number of an accessor

        def seen(holder: Any, key: Any) -> None:
            if isinstance(holder, dict) and key in holder or isinstance(holder, list):
                spots.append((holder, key))

        for mesh in doc.get("meshes") or []:
            for prim in mesh.get("primitives") or []:
                seen(prim, "indices")
                for group in [prim.get("attributes") or {}, *(prim.get("targets") or [])]:
                    for name in group:
                        seen(group, name)
        for skin in doc.get("skins") or []:
            seen(skin, "inverseBindMatrices")
        for clip in doc.get("animations") or []:
            for sampler in clip.get("samplers") or []:
                seen(sampler, "input"); seen(sampler, "output")
        for node in doc.get("nodes") or []:
            group = ((node.get("extensions") or {}).get("EXT_mesh_gpu_instancing") or {}).get("attributes") or {}
            for name in group:
                seen(group, name)
        used = sorted({holder[key] for holder, key in spots})
        place = {old: new for new, old in enumerate(used)}
        for holder, key in spots:
            holder[key] = place[holder[key]]
        doc["accessors"] = [doc["accessors"][i] for i in used]
        views: List[Any] = [a for a in doc["accessors"] if "bufferView" in a] + [part for a in doc["accessors"] if "sparse" in a for part in (a["sparse"]["indices"], a["sparse"]["values"])] + [i for i in doc.get("images") or [] if "bufferView" in i]
        views += [e for v in [*(p for m in doc.get("meshes") or [] for p in m.get("primitives") or [])] for e in (v.get("extensions") or {}).values() if isinstance(e, dict) and "bufferView" in e]
        used = sorted({v["bufferView"] for v in views})
        place, binary, kept = {old: new for new, old in enumerate(used)}, bytearray(), []
        for i in used:
            view = doc["bufferViews"][i]
            start = int(view.get("byteOffset", 0))
            binary.extend(b"\0" * (-len(binary) % 4))
            kept.append({**view, "byteOffset": len(binary)})
            binary.extend(self.binary[start:start + int(view["byteLength"])])
        for v in views:
            v["bufferView"] = place[v["bufferView"]]
        doc["bufferViews"], doc["buffers"] = kept, [{"byteLength": len(binary)}]
        return glb_utils.join_glb({k: v for k, v in doc.items() if v != []}, bytes(binary))


def looks(out: Out, doc: Dict[str, Any], binary: bytes, of: str = "") -> int:
    """The materials of another file with their pictures; returns the number the first of them got. ``of``: whose they are — two models of one
    program call theirs the same, and an engine that knows a material by its name would paint one with the picture of the other."""
    had = {k: len(out.doc.setdefault(k, [])) for k in ("images", "samplers", "textures", "materials")}
    for image in copy.deepcopy(doc.get("images") or []):
        if "bufferView" in image:
            view = doc["bufferViews"][image["bufferView"]]
            start = int(view.get("byteOffset", 0))
            image["bufferView"] = out.view(bytes(binary[start:start + int(view["byteLength"])]))
        if of and image.get("name"):
            image["name"] = f"{of}_{image['name']}"
        out.doc["images"].append(image)
    out.doc["samplers"] += copy.deepcopy(doc.get("samplers") or [])
    for texture in copy.deepcopy(doc.get("textures") or []):
        for holder in [texture, *(e for e in (texture.get("extensions") or {}).values() if isinstance(e, dict))]:
            if "source" in holder:
                holder["source"] += had["images"]
        if "sampler" in texture:
            texture["sampler"] += had["samplers"]
        out.doc["textures"].append(texture)

    def moved(value: Any) -> None:
        for name, inner in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
            if isinstance(name, str) and name.endswith("Texture") and isinstance(inner, dict) and "index" in inner:
                inner["index"] += had["textures"]
            moved(inner)

    for material in copy.deepcopy(doc.get("materials") or []):
        moved(material)
        if of:
            material["name"] = f"{of}_{material.get('name') or 'material'}"
        out.doc["materials"].append(material)
    for key in ("extensionsUsed", "extensionsRequired"):
        names = [n for n in doc.get(key) or [] if n not in out.doc.get(key, [])]
        if names:
            out.doc[key] = [*out.doc.get(key, []), *names]
    return had["materials"]
