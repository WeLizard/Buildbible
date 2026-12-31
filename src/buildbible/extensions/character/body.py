"""A character of a GLB as its surface stands at rest: the places of its points in the scene, whose skin they are, which way it looks — and
its head seen straight from the front, as a picture with the depth and the place of the surface under every pixel.

The picture is drawn here with numpy: where the parts of a face are is read off it, and what is found in the picture is a place of the model."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..motion_studio import glb_utils

HEAD = re.compile(r"(^|[\s_.:|-])head([\s_.:|-]|\d|$)", re.I)
TOE, FOOT = re.compile(r"toe|(^|[_.:-])ball", re.I), re.compile(r"foot|ankle", re.I)
MINE = 0.5      # a point that is led by the head at least so much is of the head


@dataclass
class Part:
    """One primitive of a mesh. ``at`` are the places in the scene at rest, ``turn`` takes a way in the scene back into the space of the file."""
    node: int
    mesh: int
    prim: int
    at: np.ndarray
    faces: np.ndarray
    turn: np.ndarray
    head: np.ndarray
    rows: Dict[str, np.ndarray] = field(default_factory=dict)     # attributes of the file by their names, as numbers
    targets: List[Dict[str, np.ndarray]] = field(default_factory=list)
    material: Optional[int] = None


@dataclass
class Body:
    doc: Dict[str, Any]
    binary: bytes
    parts: List[Part]
    front: np.ndarray           # which way it looks, in the scene
    head: Optional[int]         # the node of the bone of the head
    frame: np.ndarray           # 3×3: rows are «to its left», «up», «forward»
    pictures: Dict[Any, Any] = field(default_factory=dict)      # what colours a material, read once


def _tree(doc: Dict[str, Any]) -> Dict[int, int]:
    return {c: i for i, n in enumerate(doc.get("nodes") or []) for c in n.get("children", [])}


def head_bone(doc: Dict[str, Any], leads: Optional[Dict[int, float]] = None, world: Optional[List[np.ndarray]] = None) -> Optional[int]:
    """The bone of the head by its name; the one nearest to the root, or a bone at the top of the head would be taken for it. ``leads``: how much
    skin every joint leads. A generated rig calls its helpers a head too, and the skin follows a bone of another name in the same place."""
    joints = {j for s in doc.get("skins") or [] for j in s.get("joints") or []}
    up, found = _tree(doc), []
    held = set()
    for j in (leads or {}):
        while j not in held:
            held.add(j)
            j = up.get(j, j)
    for j in joints:
        name = str(doc["nodes"][j].get("name") or "")
        if HEAD.search(name) or re.search(r"[a-z]Head$|^head", name):
            deep, n = 0, j
            while n in up:
                n, deep = up[n], deep + 1
            found.append((leads is not None and j not in held, deep, j))
    if not found:
        return None
    idle, _, head = min(found)
    if idle and leads and world is not None:
        size = float(np.ptp([world[j][:3, 3] for j in joints], axis=0).max()) or 1.0
        off = {j: float(np.linalg.norm(world[j][:3, 3] - world[head][:3, 3])) for j in leads}
        near = [j for j in leads if off[j] < 0.01 * size]
        if near:
            return max(near, key=lambda j: leads[j])
    return head


def _leads(doc: Dict[str, Any], binary: bytes) -> Dict[int, float]:
    """How much skin every joint leads."""
    out: Dict[int, float] = {}
    for node in doc.get("nodes") or []:
        if "mesh" not in node or "skin" not in node:
            continue
        joints = doc["skins"][node["skin"]]["joints"]
        for prim in doc["meshes"][node["mesh"]].get("primitives", []):
            attrs = prim.get("attributes") or {}
            if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                continue
            j, w = _led({n: glb_utils.read_accessor(doc, binary, a).astype(float) for n, a in attrs.items() if n.startswith(("JOINTS_", "WEIGHTS_"))})
            for k, much in enumerate(np.bincount(j.reshape(-1), w.reshape(-1), len(joints))):
                if much > 0:
                    out[joints[k]] = out.get(joints[k], 0.0) + float(much)
    return out


def forward(doc: Dict[str, Any], world: List[np.ndarray]) -> np.ndarray:
    """Where the character looks: from its heels to its toes; a file without named feet looks the way glTF asks for."""
    nodes, up, way = doc.get("nodes") or [], _tree(doc), np.zeros(3)
    for i, n in enumerate(nodes):
        p = up.get(i)
        if p is not None and TOE.search(str(n.get("name") or "")) and FOOT.search(str(nodes[p].get("name") or "")):
            way += world[i][:3, 3] - world[p][:3, 3]
    way[1] = 0
    size = np.linalg.norm(way)
    return way / size if size > 1e-6 else np.array([0.0, 0.0, 1.0])


def read(path: Path) -> Body:
    doc, binary = glb_utils.split_glb(Path(path).read_bytes())
    world, up, parts = glb_utils._compute_world_matrices(doc), _tree(doc), []
    head = head_bone(doc, _leads(doc, binary), world)

    def under(n: int) -> bool:
        while n != head and n in up:
            n = up[n]
        return n == head

    for i, node in enumerate(doc.get("nodes") or []):
        if "mesh" not in node:
            continue
        skin = doc["skins"][node["skin"]] if "skin" in node else None
        stand, ours = np.zeros((0, 4, 4)), np.zeros(0)
        if skin:
            back = glb_utils.read_accessor(doc, binary, skin["inverseBindMatrices"]).astype(float).reshape(-1, 4, 4).transpose(0, 2, 1) if "inverseBindMatrices" in skin else np.tile(np.eye(4), (len(skin["joints"]), 1, 1))
            stand = np.stack([world[j] for j in skin["joints"]]) @ back
            ours = np.array([head is not None and under(j) for j in skin["joints"]])
        for k, prim in enumerate(doc["meshes"][node["mesh"]].get("primitives", [])):
            attrs = prim.get("attributes") or {}
            if prim.get("mode", 4) != 4 or "POSITION" not in attrs:
                continue
            rows = {name: glb_utils.read_accessor(doc, binary, a).astype(float) for name, a in attrs.items()}
            own = rows["POSITION"]
            corners = glb_utils.read_accessor(doc, binary, prim["indices"]).reshape(-1).astype(np.int64) if "indices" in prim else np.arange(len(own))
            if skin and "JOINTS_0" in rows:
                joints, weights = _led(rows)
                m = np.einsum("nk,nkij->nij", weights, stand[joints])
                mine = (weights * ours[joints]).sum(1)
            else:
                m, mine = np.tile(world[i], (len(own), 1, 1)), np.full(len(own), float(head is not None and under(i)))
            at = np.einsum("nij,nj->ni", m[:, :3, :3], own) + m[:, :3, 3]
            targets = [{name: glb_utils.read_accessor(doc, binary, a).astype(float) for name, a in t.items()} for t in prim.get("targets") or []]
            parts.append(Part(i, node["mesh"], k, at, corners[:len(corners) // 3 * 3].reshape(-1, 3), np.linalg.inv(m[:, :3, :3]), mine, rows, targets, prim.get("material")))
    if not any(len(p.faces) for p in parts):
        raise ValueError("В файле нет поверхности")
    way = forward(doc, world)
    return Body(doc, bytes(binary), parts, way, head, np.stack([np.cross([0.0, 1.0, 0.0], way), [0.0, 1.0, 0.0], way]))


def silhouette(at: np.ndarray, faces: np.ndarray, n: int = 400) -> Tuple[np.ndarray, float, float]:
    """The figure from the front as a picture of what is there: its rows from the top down, the height of the first one, and how much a row is."""
    import cv2

    used = at[np.unique(faces)]
    low, high = used[:, :2].min(0), used[:, :2].max(0)
    step = max(float((high - low).max()) / n, 1e-9)
    there = np.zeros((int((high[1] - low[1]) / step) + 1, int((high[0] - low[0]) / step) + 1), np.uint8)
    spots = np.stack([at[:, 0] - low[0], high[1] - at[:, 1]], 1) / step
    for corners in np.rint(spots[faces]).astype(np.int32):
        cv2.fillConvexPoly(there, corners, 1)
    return there > 0, float(high[1]), step


def throat(there: np.ndarray) -> Optional[int]:
    """Which row of the picture of a whole figure (``silhouette``) is its neck. None when nothing like a head stands over anything."""
    row = _narrow(there)
    less = None if row is None else _hands_off(there, row)
    if less is None:
        return row
    top = int(less.any(1).argmax())     # what was held up may have been higher than the head
    row = _narrow(less[top:])
    return None if row is None else top + row


def _hands_off(there: np.ndarray, row: int) -> Optional[np.ndarray]:
    """The figure without what it holds up beside its head: hands are pieces of their own down to where they come to the shoulders. ``row``: over it
    is the head at least in part, and a hand that has led the search astray begins no lower: a tail does. ``None`` when there is nothing to take off."""
    import cv2

    axis, less = float(np.median(np.nonzero(there)[1])), None
    for to in range(row, int(0.6 * len(there))):
        many, label, stat, middle = cv2.connectedComponentsWithStats(there[:to + 1].astype(np.uint8), connectivity=8)
        area, tall = stat[:, cv2.CC_STAT_AREA], stat[:, cv2.CC_STAT_HEIGHT]
        big = [k for k in range(1, many) if area[k] > 0.1 * area[1:].max() or tall[k] > 0.5 * tall[1:].max()]      # a staff is thin
        aside = [k for k in sorted(big, key=lambda k: abs(middle[k][0] - axis))[1:] if stat[k, cv2.CC_STAT_TOP] < row + 0.03 * len(there)]
        if aside:
            less = there.copy()
            less[:to + 1] &= ~np.isin(label, aside)
    return less


def _narrow(there: np.ndarray) -> Optional[int]:
    """The clearest narrowing over the place where the arms go apart. Hair or a collar may hide it: then it is that place itself."""
    high, on = len(there), there.any(1)
    wide = np.where(on, there.shape[1] - there[:, ::-1].argmax(1) - there.argmax(1), 0).astype(float)
    first, last = int(0.07 * high), int(0.6 * high)
    if last - first < 8:
        return None
    whole = np.zeros(high)      # the longest piece of a row: ears are wide together, but there is a gap between them
    for i, row in enumerate(there[:last]):
        ends = np.flatnonzero(np.diff(np.concatenate([[0], row.astype(np.int8), [0]])))
        whole[i] = (ends[1::2] - ends[::2]).max(initial=0)
    solid = np.cumsum(whole > 0.85 * np.maximum(wide, 1))           # rows without a gap over it: under the ears alone the head only begins
    over = lambda i: float(np.median(wide[first // 2:i]))  # noqa: E731
    arms = next((i for i in range(first, last) if wide[i] > 0.6 * wide[:last].max() and wide[i] > 1.4 * over(i) and solid[i] > 0.35 * over(i)), last)
    clear = [min(whole[:i].max(), wide[i:i + max(2, int(0.2 * high))].max()) / wide[i] if wide[i] and solid[i] > 0.35 * wide[i] else 0.0 for i in range(first, arms)]
    if max(clear, default=0) > 1.08:
        return first + int(np.argmax(clear))
    return arms if arms < last else None


def neck(at: np.ndarray, faces: np.ndarray) -> float:
    """How high the neck of a figure is whose skeleton is not there yet (``throat``). ``at`` are points in the frame of the body; the answer is a
    height, the lowest point when no neck is seen."""
    there, top, step = silhouette(at, faces)
    row = throat(there)
    return float(at[np.unique(faces), 1].min()) if row is None else top - (row + 0.5) * step


def _led(rows: Dict[str, np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    sets = sorted(int(n[7:]) for n in rows if n.startswith("JOINTS_"))
    joints, weights = np.concatenate([rows[f"JOINTS_{s}"] for s in sets], 1).astype(np.int64), np.concatenate([rows[f"WEIGHTS_{s}"] for s in sets], 1)
    total = weights.sum(1, keepdims=True)
    # a point nobody holds goes with the first bone it names, as the programs that show it do
    return joints, np.where(total > 1e-9, weights / np.maximum(total, 1e-9), np.eye(1, weights.shape[1]))


# ---------- pictures of materials ----------

def picture(body: Body, material: Optional[int]) -> Tuple[Optional[np.ndarray], np.ndarray, int]:
    if material not in body.pictures:
        body.pictures[material] = _picture(body.doc, body.binary, material)
    return body.pictures[material]


def _picture(doc: Dict[str, Any], binary: bytes, material: Optional[int]) -> Tuple[Optional[np.ndarray], np.ndarray, int]:
    """What colours a material: its picture as rows of RGB in 0…1 or ``None``, the colour it is multiplied by, the set of UV it lies on."""
    import cv2

    m = (doc.get("materials") or [{}])[material] if material is not None else {}
    pbr = m.get("pbrMetallicRoughness") or {}
    tex, factor = pbr.get("baseColorTexture"), np.array(pbr.get("baseColorFactor", [1, 1, 1, 1])[:3], float)
    if tex is None:
        tex = ((m.get("extensions") or {}).get("KHR_materials_pbrSpecularGlossiness") or {}).get("diffuseTexture")
    if tex is None and m.get("emissiveTexture"):
        tex, factor = m["emissiveTexture"], np.array(m.get("emissiveFactor", [1, 1, 1]), float)
    if tex is None:
        return None, factor, 0
    t = doc["textures"][tex["index"]]
    source = t.get("source", next((e["source"] for e in (t.get("extensions") or {}).values() if "source" in e), None))
    image = doc["images"][source] if source is not None else {}
    if "bufferView" not in image:
        return None, factor, 0
    view = doc["bufferViews"][image["bufferView"]]
    start = int(view.get("byteOffset", 0))
    rgb = cv2.imdecode(np.frombuffer(binary, np.uint8, count=int(view["byteLength"]), offset=start), cv2.IMREAD_COLOR)
    return (rgb[..., ::-1].astype(np.float32) / 255 if rgb is not None else None), factor, int(tex.get("texCoord", 0))


def coloured(tex: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """The colours of a picture at places of UV, between its pixels."""
    h, w = tex.shape[:2]
    x, y = np.mod(uv[..., 0], 1.0) * w - 0.5, np.mod(uv[..., 1], 1.0) * h - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    at = lambda i, j: tex[np.mod(j, h), np.mod(i, w)]
    return (at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx) * (1 - fy) + (at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx) * fy


# ---------- the head from the front ----------

@dataclass
class View:
    """The head seen from the front without perspective. A pixel ``(row, column)`` looks at ``(x, y)`` of the frame of the body."""
    n: int
    x0: float
    y1: float
    step: float                 # units of the scene in a pixel
    depth: np.ndarray           # n×n: how far forward the surface is, NaN where there is none
    part: np.ndarray            # n×n: which part, -1 where there is none
    face: np.ndarray
    share: np.ndarray           # n×n×3: where in the triangle
    colour: np.ndarray          # n×n×3 RGB 0…1, unlit
    lit: np.ndarray             # n×n×3 uint8: the same in even light

    def pixel(self, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        return (self.y1 - np.asarray(y)) / self.step - 0.5, (np.asarray(x) - self.x0) / self.step - 0.5

    def place(self, row: np.ndarray, column: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        return self.x0 + (np.asarray(column) + 0.5) * self.step, self.y1 - (np.asarray(row) + 0.5) * self.step


def front(body: Body, n: int = 768, box: Optional[Tuple[float, float, float, float]] = None, air: float = 0.06) -> View:
    """``box``: (left, bottom, right, top) in the frame of the body; without it — the whole head."""
    placed = [p.at @ body.frame.T for p in body.parts]
    if box is None:
        mine = np.concatenate([f[p.head > MINE] for f, p in zip(placed, body.parts)])
        if not len(mine):
            whole, start = np.concatenate(placed), np.cumsum([0, *(len(f) for f in placed)])
            mine = whole[whole[:, 1] > neck(whole, np.concatenate([p.faces + k for p, k in zip(body.parts, start)]))]
        low, high = mine.min(0), mine.max(0)
        side = max(high[0] - low[0], high[1] - low[1]) * (1 + 2 * air)
        mid = (low + high) / 2
        box = (mid[0] - side / 2, mid[1] - side / 2, mid[0] + side / 2, mid[1] + side / 2)
    step = max(box[2] - box[0], box[3] - box[1]) / n
    x0, y1 = box[0], box[3]
    depth, part, face, share = np.full(n * n, -np.inf), np.full(n * n, -1), np.zeros(n * n, np.int64), np.zeros((n * n, 3))
    colour, flat = np.zeros((n * n, 3), np.float32), np.zeros((n * n, 3))
    for k, (p, f) in enumerate(zip(body.parts, placed)):
        px = np.stack([(f[:, 0] - x0) / step - 0.5, (y1 - f[:, 1]) / step - 0.5], 1)
        tri = px[p.faces]
        one, two = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        seen = np.flatnonzero((tri.max(1) > -1).all(1) & (tri.min(1) < n).all(1) & (np.abs(one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]) > 1e-4))     # a fold without a surface is not seen
        if not len(seen):
            continue
        edge = np.linalg.norm(tri[seen] - np.roll(tri[seen], 1, 1), axis=2).max(1)
        many = 2 ** np.ceil(np.log2(np.clip(edge * 1.5, 1, 4 * n))).astype(int)
        for m in np.unique(many):
            i, j = np.meshgrid(np.arange(m + 1), np.arange(m + 1), indexing="ij")
            keep = i + j <= m
            bary = np.stack([i[keep], j[keep], m - i[keep] - j[keep]], 1) / m
            group = seen[many == m]
            room = max(1, 3_000_000 // len(bary))
            for start in range(0, len(group), room):
                ids = group[start:start + room]
                spot = np.einsum("bk,tkc->tbc", bary, tri[ids])
                z = (f[p.faces[ids], 2] @ bary.T).ravel()
                c, r = np.rint(spot[..., 0]).astype(int).ravel(), np.rint(spot[..., 1]).astype(int).ravel()
                ok = np.flatnonzero((c >= 0) & (c < n) & (r >= 0) & (r < n))
                cell = r[ok] * n + c[ok]
                order = np.argsort(z[ok], kind="stable")       # the nearest is written last
                last = np.full(n * n, -1)
                last[cell[order]] = ok[order]
                got = np.flatnonzero(last >= 0)
                won = got[z[last[got]] > depth[got]]
                own = last[won]
                depth[won], part[won], face[won], share[won] = z[own], k, ids[own // len(bary)], bary[own % len(bary)]
    way = np.array([0.25, 0.45, 0.85]) / np.linalg.norm([0.25, 0.45, 0.85])
    for k, (p, f) in enumerate(zip(body.parts, placed)):
        mine = np.flatnonzero(part == k)
        if not len(mine):
            continue
        corners, w = p.faces[face[mine]], share[mine][..., None]
        tex, factor, which = picture(body, p.material)
        uv = p.rows.get(f"TEXCOORD_{which}")
        colour[mine] = (coloured(tex, (uv[corners] * w).sum(1)) if tex is not None and uv is not None else 1.0) * factor
        a, b, c = f[corners[:, 0]], f[corners[:, 1]], f[corners[:, 2]]
        normal = np.cross(b - a, c - a)
        flat[mine] = normal / np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    light = 0.62 + 0.38 * np.abs(flat @ way)[:, None]
    lit = np.where(part[:, None] >= 0, np.clip(colour * light, 0, 1), 0.88)
    grid = lambda a: a.reshape((n, n) + a.shape[1:])
    return View(n, x0, y1, step, grid(np.where(part >= 0, depth, np.nan)), grid(part), grid(face), grid(share), grid(colour), (grid(lit) * 255).astype(np.uint8))
