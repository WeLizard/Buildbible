"""A skeleton without the controls it was posed with (V-143).

An editor of rigs keeps three skeletons in one: the bones that hold the skin (``DEF-…``), their copies the constraints work on (``ORG-…``) and
the handles with their gear (``MCH-…`` and the rest). In the editor the constraints hold them together. In a file for a game there are none, and
the bones of the skin hang where the gear has left them: a thigh on a handle, the back on the root. The hips go down then and the back stays.
Here only the bones of the skin are left, each on the one it goes with, in the very place it stood; the movements of the file are read from
where the bones really were.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..motion_studio import glb_utils
from ..motion_studio.rig_finish import _turn
from .out import Out

SKIN, COPY, GEAR = re.compile(r"^DEF[-_]"), re.compile(r"^ORG[-_]"), re.compile(r"^(ORG|MCH)[-_]")
HOLDS = 1e-3        # weight a bone must have somewhere to count as one that holds the skin


def has_controls(doc: Dict[str, Any]) -> bool:
    """Is it a skeleton with its controls: bones of the skin named so and the gear beside them."""
    names = [str(n.get("name") or "") for n in doc.get("nodes") or []]
    return sum(bool(SKIN.match(n)) for n in names) >= 3 and sum(bool(GEAR.match(n)) for n in names) >= 3


def plain(data: bytes) -> Optional[Tuple[bytes, Dict[str, int]]]:
    """The same model on the bones of its skin alone, and how many bones there were and are. None — there is nothing to take away."""
    doc, binary = glb_utils.split_glb(data)
    if not has_controls(doc) or not doc.get("skins"):
        return None
    out = Out(doc, bytes(binary))
    doc, nodes, up = out.doc, out.doc["nodes"], _up(doc)
    joints = {j for s in doc["skins"] for j in s["joints"]}
    prims = [(node, p) for node in nodes if "mesh" in node and "skin" in node for p in doc["meshes"][node["mesh"]]["primitives"]]
    weights = _Weights(out, prims)
    holds = {n for n, w in weights.mass.items() if w > HOLDS}
    if not holds:
        return None
    parent = _tree(nodes, up, holds, {j for j in joints if SKIN.match(str(nodes[j].get("name") or ""))} | holds, weights)
    kept = sorted(parent)
    world = glb_utils._compute_world_matrices(doc)
    moves = [_sampled(out, a, kept, up, joints) for a in doc.get("animations") or []]
    top = _holder(up, joints, next(k for k in kept if parent[k] < 0))
    for k in kept:
        _stand(nodes[k], np.linalg.inv(world[parent[k]] if parent[k] >= 0 else world[top] if top >= 0 else np.eye(4)) @ world[k])
    doc["animations"] = [a for a in (_written(out, m, parent, world[top] if top >= 0 else np.eye(4)) for m in moves) if a["channels"]]
    weights.put(kept)
    _rehang(doc, up, joints, parent, top, world)
    return out.data(), {"bones_were": len(joints), "bones_left": len(kept)}


def _up(doc: Dict[str, Any]) -> Dict[int, int]:
    return {c: i for i, n in enumerate(doc["nodes"]) for c in n.get("children", [])}


class _Weights:
    """How the skin is held: how much of it by each bone, and what two bones hold together."""

    def __init__(self, out: Out, prims: List[Tuple[Dict[str, Any], Dict[str, Any]]]) -> None:
        self.out, self.parts, self.mass, self.shared = out, [], {}, {}
        doc, binary = out.doc, out.binary
        for node, prim in prims:
            at, of = prim["attributes"], np.array(doc["skins"][node["skin"]]["joints"])
            sets = sorted(int(k[7:]) for k in at if k.startswith("JOINTS_"))
            held = np.concatenate([of[glb_utils.read_accessor(doc, binary, at[f"JOINTS_{s}"]).astype(np.int64)] for s in sets], 1)
            w = np.concatenate([glb_utils.read_accessor(doc, binary, at[f"WEIGHTS_{s}"]).astype(float) for s in sets], 1)
            self.parts.append((node, at, sets, held, w))
            for n in np.unique(held[w > 0]):
                mine = np.where(held == n, w, 0).sum(1)
                self.mass[int(n)] = self.mass.get(int(n), 0.0) + float(mine.sum())
                for k in range(held.shape[1]):
                    for m, share in zip(*_summed(held[:, k], np.minimum(mine, w[:, k]))):
                        if m != n and share > 0:
                            self.shared[(int(n), int(m))] = self.shared.get((int(n), int(m)), 0.0) + float(share)

    def put(self, kept: List[int]) -> None:
        """The points told by the bones that are left, in one skin."""
        doc, table = self.out.doc, np.zeros(len(self.out.doc["nodes"]), np.int64)
        table[kept] = np.arange(len(kept))
        binds: Dict[int, np.ndarray] = {}
        for skin in doc["skins"]:
            own = glb_utils.read_accessor(doc, self.out.binary, skin["inverseBindMatrices"]).astype("<f4") if "inverseBindMatrices" in skin else np.tile(np.eye(4, dtype="<f4").ravel(), (len(skin["joints"]), 1))
            for j, bind in zip(skin["joints"], own):
                binds.setdefault(j, bind)
        for node, at, sets, held, w in self.parts:
            told = np.where(w > 0, table[held], 0)
            for s in sets:
                at[f"JOINTS_{s}"] = self.out.put(told[:, 4 * s:4 * s + 4].astype("<u2" if len(kept) > 255 else "u1"), "VEC4")
            node["skin"] = 0
        doc["skins"] = [{"joints": list(kept), "inverseBindMatrices": self.out.put(np.stack([binds[k] for k in kept]), "MAT4", target=None)}]


def _summed(keys: np.ndarray, values: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    own, where = np.unique(keys, return_inverse=True)
    return own, np.bincount(where.ravel(), values, len(own))


def _tree(nodes: List[Dict[str, Any]], up: Dict[int, int], holds: set, known: set, weights: _Weights) -> Dict[int, int]:
    """Which bone of the skin each of them hangs on. The way up is read through the gear: a copy stands for the bone it was made of. What
    comes to no bone of the skin goes with the one it holds the most skin together with."""
    named = {str(nodes[i].get("name") or ""): i for i in known}

    def over(i: int) -> int:
        at = up.get(i, -1)
        while at >= 0:
            name = str(nodes[at].get("name") or "")
            told = at if at in known else named.get("DEF-" + COPY.sub("", name), -1) if COPY.match(name) else -1
            if told >= 0 and told != i:
                return told
            at = up.get(at, -1)
        return -1

    parent = {i: over(i) for i in known}
    for i in list(parent):      # a circle of names would never come to an end
        seen, at = {i}, parent[i]
        while at >= 0 and at not in seen:
            seen.add(at)
            at = parent[at]
        if at >= 0:
            parent[i] = -1
    # a bone that holds nothing stays only when one that does hangs on it
    needed = set()
    for i in holds:
        while i >= 0 and i not in needed:
            needed.add(i)
            i = parent[i]
    parent = {i: parent[i] for i in needed}

    def under(root: int) -> set:
        out = {root}
        while True:
            more = {i for i, p in parent.items() if p in out} - out
            if not more:
                return out
            out |= more

    roots = [i for i, p in parent.items() if p < 0]
    trees = {r: under(r) for r in roots}
    main = max(roots, key=lambda r: (len(trees[r]), -r))
    grown, rest = set(trees[main]), [r for r in roots if r != main]
    while rest:     # the one held together best goes first: the next may hang on it
        score = lambda r: max(((weights.shared.get((a, b), 0.0), b) for a in trees[r] for b in grown), default=(0.0, main))  # noqa: E731
        best = max(rest, key=lambda r: score(r)[0])
        share, to = score(best)
        parent[best] = to if share > 0 else main
        grown |= trees[best]
        rest.remove(best)
    return parent


def _holder(up: Dict[int, int], joints: set, root: int) -> int:
    """What the whole skeleton stands in: the first node over it that is no bone."""
    at = up.get(root, -1)
    while at in joints:
        at = up.get(at, -1)
    return at


def _stand(node: Dict[str, Any], local: np.ndarray) -> None:
    move, turn, size = _parts(local)
    for key in ("matrix", "translation", "rotation", "scale"):
        node.pop(key, None)
    node.update(translation=[float(v) for v in move], rotation=turn)
    if np.abs(size - 1).max() > 1e-5:
        node["scale"] = [float(v) for v in size]


def _parts(local: np.ndarray) -> Tuple[np.ndarray, List[float], np.ndarray]:
    size = np.linalg.norm(local[:3, :3], axis=0)
    return local[:3, 3], _turn(local[:3, :3] / np.maximum(size, 1e-12)), size


def _rehang(doc: Dict[str, Any], up: Dict[int, int], joints: set, parent: Dict[int, int], top: int, world: List[np.ndarray]) -> None:
    """The bones on their new places, the gear out of the file. A thing that was held by a handle goes to the bone over it."""
    nodes = doc["nodes"]
    gone = joints - set(parent)
    kids: Dict[int, List[int]] = {i: [c for c in n.get("children", []) if c not in joints] for i, n in enumerate(nodes)}

    def shown(i: int) -> bool:
        return "mesh" in nodes[i] or any(shown(c) for c in kids[i])

    lost = [(c, g) for g in sorted(gone) for c in kids[g] if shown(c)]
    empty = [c for g in gone for c in kids[g] if not shown(c)]
    for c in empty:
        gone.add(c)
        empty.extend(kids[c])
    for i, p in parent.items():
        kids.setdefault(p if p >= 0 else top, []).append(i)
    for c, g in lost:
        at = g
        while at in gone:
            at = up.get(at, -1)
        if "skin" not in nodes[c]:
            _stand(nodes[c], np.linalg.inv(world[at] if at >= 0 else np.eye(4)) @ world[c])
        kids.setdefault(at, []).append(c)
    loose = [c for c in kids.pop(-1, [])]
    stay = [i for i in range(len(nodes)) if i not in gone]
    new = {i: k for k, i in enumerate(stay)}
    out = []
    for i in stay:
        node = {k: v for k, v in nodes[i].items() if k != "children"}
        if kids.get(i):
            node["children"] = [new[c] for c in sorted(kids[i])]
        out.append(node)
    for scene in doc.get("scenes") or []:
        scene["nodes"] = [new[i] for i in dict.fromkeys([*(i for i in scene.get("nodes", []) if i in new and i not in parent), *loose])]
    doc["nodes"] = out
    doc["skins"][0]["joints"] = [new[j] for j in doc["skins"][0]["joints"]]
    for a in doc["animations"]:
        for ch in a["channels"]:
            ch["target"]["node"] = new[ch["target"]["node"]]


def _sampled(out: Out, clip: Dict[str, Any], kept: List[int], up: Dict[int, int], joints: set) -> Dict[str, Any]:
    """Where the bones of the skin are in the world at every key of a movement, and what else moves in it."""
    tracks: Dict[Tuple[int, str], Tuple[np.ndarray, np.ndarray, str]] = {}
    other, over, doc, binary = [], set(), out.doc, out.binary
    for k in kept:
        while k >= 0 and k not in over:
            over.add(k)
            k = up.get(k, -1)
    for ch in clip.get("channels", []):
        node, path, s = (ch.get("target") or {}).get("node"), ch["target"].get("path"), clip["samplers"][ch["sampler"]]
        if node in over and path in ("translation", "rotation", "scale"):
            tracks[(node, path)] = (glb_utils.read_accessor(doc, binary, s["input"])[:, 0].astype(float), glb_utils.read_accessor(doc, binary, s["output"]).astype(float), s.get("interpolation", "LINEAR"))
        elif node is not None and (path == "weights" or node not in joints and up.get(node, -1) not in joints):
            other.append((ch, s))
    times = np.unique(np.concatenate([t for t, _, _ in tracks.values()]).round(5)) if tracks else np.zeros(0)
    world: Dict[int, np.ndarray] = {}

    def solve(i: int) -> np.ndarray:
        if i not in world:
            node, n = doc["nodes"][i], len(times)
            local = np.tile(glb_utils._node_local_matrix(node), (n, 1, 1))
            if any((i, p) in tracks for p in ("translation", "rotation", "scale")):
                own = {"translation": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1]}
                move, turn, size = (_at(*tracks[(i, p)], times, p == "rotation") if (i, p) in tracks else np.tile(np.asarray(node.get(p, own[p]), float), (n, 1)) for p in own)
                local = np.tile(np.eye(4), (n, 1, 1))
                local[:, :3, :3], local[:, :3, 3] = glb_utils._quat_matrix(turn) * size[:, None, :], move
            world[i] = local if i not in up else solve(up[i]) @ local
        return world[i]

    return {"clip": clip, "times": times, "world": {k: solve(k) for k in kept} if len(times) else {}, "other": other}


def _at(times: np.ndarray, values: np.ndarray, mode: str, when: np.ndarray, turns: bool) -> np.ndarray:
    """A track read at these moments."""
    k = np.clip(np.searchsorted(times, when, side="right") - 1, 0, max(len(times) - 2, 0))
    n = np.minimum(k + 1, len(times) - 1)
    gap = np.maximum(times[n] - times[k], 1e-9)
    u = np.clip((when - times[k]) / gap, 0, 1)[:, None]
    if mode == "CUBICSPLINE":
        into, mid, out = values[0::3], values[1::3], values[2::3]
        g = gap[:, None]
        got = (2 * u**3 - 3 * u**2 + 1) * mid[k] + g * (u**3 - 2 * u**2 + u) * out[k] + (3 * u**2 - 2 * u**3) * mid[n] + g * (u**3 - u**2) * into[n]
    elif mode == "STEP":
        got = np.where(u >= 1, values[n], values[k])
    elif turns:
        a, b = values[k], values[n]
        d = (a * b).sum(1, keepdims=True)
        b, d = np.where(d < 0, -b, b), np.minimum(np.abs(d), 1.0)
        wide = np.arccos(d)
        s = np.where(wide < 1e-4, 1.0, np.sin(wide))
        got = np.where(wide < 1e-4, a + u * (b - a), (np.sin((1 - u) * wide) * a + np.sin(u * wide) * b) / s)
    else:
        got = values[k] + (values[n] - values[k]) * u
    return got / np.maximum(np.linalg.norm(got, axis=1, keepdims=True), 1e-12) if turns else got


def _written(out: Out, moved: Dict[str, Any], parent: Dict[int, int], top: np.ndarray) -> Dict[str, Any]:
    """A movement as turns of the bones on their new places; what never leaves its place gets no track of places."""
    made: Dict[str, Any] = {**{k: v for k, v in moved["clip"].items() if k in ("name", "extras")}, "samplers": [], "channels": []}

    def add(node: int, path: str, sampler: Dict[str, Any]) -> None:
        made["samplers"].append(sampler)
        made["channels"].append({"sampler": len(made["samplers"]) - 1, "target": {"node": node, "path": path}})

    times = moved["times"]
    if len(times):
        clock = out.put(times.astype("<f4")[:, None], "SCALAR", bounds=True, target=None)
        for k, world in moved["world"].items():
            local = np.linalg.inv(moved["world"][parent[k]] if parent[k] >= 0 else top) @ world
            parts = [_parts(m) for m in local]
            turns = np.array([p[1] for p in parts])
            for f in range(1, len(turns)):
                if turns[f] @ turns[f - 1] < 0:
                    turns[f] = -turns[f]
            for path, rows, kind in (("rotation", turns, "VEC4"), ("translation", np.array([p[0] for p in parts]), "VEC3"), ("scale", np.array([p[2] for p in parts]), "VEC3")):
                if path != "rotation" and np.abs(rows - np.asarray(out.doc["nodes"][k].get(path, [1, 1, 1]))).max() < 1e-5:
                    continue
                add(k, path, {"input": clock, "output": out.put(rows.astype("<f4"), kind, target=None), "interpolation": "LINEAR"})
    for ch, s in moved["other"]:
        add(ch["target"]["node"], ch["target"]["path"], dict(s))
    return made
