"""What a drawn skeleton lacks before anybody can use it (V-143): the look of the model and the names of the bones.

A skeleton is drawn for bare triangles, so what comes back has no texture, no unwrapping and no materials, and its bones are called
``bone_0 … bone_56``. Everything after it — the stand, the carrying of movements, the face, an engine — knows a leg by its name. Here the bones and
the weights go back onto the model as it was brought (``dress``), and the bones get the names of the usual exchange skeleton (``names_of``),
told by what hangs where: two legs down to the floor, the arms above them, a head over the shoulders, a tail behind. What is not told for sure keeps
its number.
"""
from __future__ import annotations

import re
from itertools import permutations, product
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import glb_utils

NUMBERED = re.compile(r"^(bone|joint|node)?[ _.-]?\d+$", re.I)
FLOOR = 0.25        # of the height: the end of a leg is not higher
MIRROR = 0.12       # of the height: so far a pair of limbs may be from a mirrored one
ARM = 0.12          # of the height: a shorter pair is a stub, not arms
MIDDLE = 0.06       # of the height: a bone so near to the middle belongs to the trunk
SAME = 2e-3         # of the height: two joints so near stand in one place
NEAR = 0.02         # of the size: nine points of ten of a returned skin lie so near to the model
FINGERS = ("Index", "Middle", "Ring", "Pinky")
WEB = 0.3           # of the length of a finger: so far above the skin between two fingers the hold of the neighbour is gone
_TURNS = [m for order in permutations(range(3)) for signs in product((1, -1), repeat=3) for m in [np.eye(3)[list(order)] * np.array(signs)[:, None]] if np.linalg.det(m) > 0]   # by quarters, no mirror


def nameless(names: List[str]) -> bool:
    """Most of the bones have a number for a name."""
    return bool(names) and sum(bool(NUMBERED.match(n or "")) for n in names) > 0.6 * len(names)


# ---------- the names ----------

class _Tree:
    """The joints of a skeleton: where they are, who holds whom, and how much of the skin goes with each."""

    def __init__(self, at: np.ndarray, parent: List[int], mass: np.ndarray, low: float, tall: float) -> None:
        self.at, self.parent, self.mass, self.low, self.tall = at, parent, mass, low, max(tall, 1e-9)
        self.kids: List[List[int]] = [[] for _ in parent]
        for i, p in enumerate(parent):
            if p >= 0:
                self.kids[p].append(i)

    def line(self, i: int) -> List[int]:
        """The bone and everything it hangs on, up to the root."""
        out = []
        while i >= 0:
            out.append(i)
            i = self.parent[i]
        return out

    def under(self, i: int) -> List[int]:
        out = [i]
        for k in out:
            out.extend(self.kids[k])
        return out

    def meet(self, a: int, b: int) -> int:
        """The lowest bone both hang on."""
        over = set(self.line(b))
        return next((k for k in self.line(a) if k in over), -1)

    def down(self, top: int, end: int) -> List[int]:
        """From under ``top`` to ``end``."""
        line = self.line(end)
        return line[:line.index(top)][::-1]

    def length(self, top: int, end: int) -> float:
        line = [top, *self.down(top, end)]
        return float(sum(np.linalg.norm(self.at[b] - self.at[a]) for a, b in zip(line, line[1:])))


def _pairs(tree: _Tree, ends: List[int], across: int, middle: float) -> List[Tuple[int, int, int]]:
    """Ends of bones that mirror each other: ``(one, other, the bone both hang on)``, ``one`` on the side the axis grows to."""
    out, depth = [], 2 if across == 0 else 0
    for a in ends:
        for b in ends:
            one, other = tree.at[a], tree.at[b]
            if one[across] - middle <= 0.01 * tree.tall or other[across] - middle >= -0.01 * tree.tall:
                continue
            off = abs(one[across] + other[across] - 2 * middle), abs(one[1] - other[1]), abs(one[depth] - other[depth])
            top = tree.meet(a, b)
            if max(off) < MIRROR * tree.tall and top >= 0:
                out.append((sum(off), a, b, top))
    out.sort()
    taken: set = set()
    good = []
    for _, a, b, top in out:
        if a not in taken and b not in taken:
            taken |= {a, b}
            good.append((a, b, top))
    return good


def _bend(tree: _Tree, line: List[int]) -> int:
    """Which bone of the inside of a limb it bends at: the farthest from the straight way between its ends, or the middle one of a straight limb."""
    first, last = tree.at[line[0]], tree.at[line[-1]]
    way = last - first
    long = max(float(np.linalg.norm(way)), 1e-9)
    off = [float(np.linalg.norm(np.cross(tree.at[i] - first, way / long))) for i in line[1:-1]]
    if max(off) > 0.08 * long:
        return 1 + int(np.argmax(off))
    share = [abs(float((tree.at[i] - first) @ way) / long ** 2 - 0.5) for i in line[1:-1]]
    return 1 + int(np.argmin(share))


def _limb(tree: _Tree, line: List[int], side: str, upper: str, lower: str) -> Dict[int, str]:
    """``line`` from the joint a limb begins with to its wrist or ankle; what stands between the joints only takes the twist."""
    if len(line) < 3:
        return {i: f"{side}{n}" for i, n in zip(line, (upper, lower))}
    knee, out = _bend(tree, line), {}
    for n, i in enumerate(line[:-1]):
        out[i] = f"{side}{upper if n < knee else lower}" + ("" if n in (0, knee) else f"Twist{n if n < knee else n - knee}")
    return out


def _hand(tree: _Tree, hand: int, along: np.ndarray, side: str) -> Dict[int, str]:
    """The fingers: the thumb begins nearest to the wrist, the others follow it by their distance."""
    chains = []
    for first in tree.kids[hand]:
        chain = [first]
        while tree.kids[chain[-1]]:
            chain.append(tree.kids[chain[-1]][0])
        chains.append(chain)
    if not chains:
        return {}
    if len(chains) == 1:
        order = [("Middle", chains[0])]     # a mitten
    else:
        chains.sort(key=lambda c: float((tree.at[c[0]] - tree.at[hand]) @ along))
        thumb, rest = chains[0], chains[1:]
        rest.sort(key=lambda c: float(np.linalg.norm(tree.at[c[0]] - tree.at[thumb[-1]])))
        order = [("Thumb", thumb), *zip(FINGERS, rest)]
    return {i: f"{side}Hand{name}{n}" for name, chain in order for n, i in enumerate(chain, 1)}


def names_of(at: np.ndarray, parent: List[int], mass: np.ndarray, points: np.ndarray, feet: Optional[Any] = None) -> Dict[int, str]:
    """The names of the bones a body is told by; a bone that is not told is not there. ``at`` — the joints, Y up; ``mass`` — how much of the skin
    goes with each; ``points`` — the skin; ``feet(bones)`` — the points of the skin that go with these bones, to tell which way they look."""
    tall, low = float(np.ptp(points[:, 1])), float(points[:, 1].min())
    tree = _Tree(np.asarray(at, float), list(parent), np.asarray(mass, float), low, tall)
    ends = [i for i, k in enumerate(tree.kids) if not k]
    legs, across, middle = None, 0, 0.0
    for across in (0, 2):
        middle = float((points[:, across].min() + points[:, across].max()) / 2) if not len(ends) else float(np.median([tree.at[r][across] for r, p in enumerate(parent) if p < 0]))
        near = [e for e in ends if tree.at[e][1] < low + FLOOR * tall]
        standing = _pairs(tree, near, across, middle)
        if standing:
            # of a body on four the hind legs hang nearer to the root
            legs = min(standing, key=lambda p: (len(tree.line(p[2])), tree.at[p[0]][1] + tree.at[p[1]][1]))
            break
    if legs is None:
        return {}
    a, b, hips = legs
    out: Dict[int, str] = {hips: "Hips"}
    lines = [tree.down(hips, a), tree.down(hips, b)]

    def ankle(line: List[int]) -> int:
        return len(line) - 2 if len(line) >= 4 else len(line) - 1

    front = np.zeros(3)
    for line in lines:
        k = ankle(line)
        if k < len(line) - 1:
            front += tree.at[line[-1]] - tree.at[line[k]]
        elif feet is not None:
            skin = feet(line[k:])
            if len(skin):
                front += skin.mean(0) - tree.at[line[k]]
    depth = 2 - across
    ahead = float(np.sign(front[depth])) if abs(front[depth]) > 0.01 * tall else 1.0
    # the left hand of who looks along +Z is at +X; of who looks along +X, at −Z
    left = ahead if across == 0 else -ahead
    sides = ("Left", "Right") if left > 0 else ("Right", "Left")
    busy = {hips}
    for line, side in zip(lines, sides):
        k = ankle(line)
        out.update(_limb(tree, line[:k + 1], side, "UpLeg", "Leg"))
        out[line[k]] = f"{side}Foot" if len(line) >= 3 else out[line[k]]
        for n, i in enumerate(line[k + 1:]):
            out[i] = f"{side}ToeBase" + (str(n) if n else "")
        busy |= set(tree.under(line[0]))
    # ---------- the arms: of the pairs above the hips the one that hangs lowest and is long enough
    free = [e for e in ends if e not in busy]
    pairs = [p for p in _pairs(tree, free, across, middle) if p[2] in tree.under(hips)]
    crown = max((tree.at[i][1] for i in tree.under(hips) if i not in busy and abs(tree.at[i][across] - middle) < MIDDLE * tall), default=0.0)

    def spreads(end: int, top: int) -> bool:   # ears are a pair too: they hang on the highest bone of the middle and go up more than aside
        way = tree.at[end] - tree.at[top]
        return tree.at[top][1] < crown - 0.01 * tall and way[1] < abs(way[across]) and tree.length(top, end) > ARM * tall

    arms = [p for p in pairs if spreads(p[0], p[2]) and spreads(p[1], p[2])]
    chest = min(arms, key=lambda p: (round(tree.at[p[2]][1] / tall, 2), -tree.length(p[2], p[0])))[2] if arms else -1
    if chest >= 0:
        both = [p for p in arms if p[2] == chest]
        one = max(both, key=lambda p: tree.length(chest, p[0]))
        for end, side in zip(one[:2], sides):
            line = tree.down(chest, end)
            fork = next((n for n, i in enumerate(line) if len(tree.kids[i]) > 1 and n >= 2), None)
            wrist = fork if fork is not None else min(3, len(line) - 1)
            arm = line[:wrist + 1]
            if len(arm) >= 4:
                out[arm[0]] = f"{side}Shoulder"
                arm = arm[1:]
            out.update(_limb(tree, arm, side, "Arm", "ForeArm"))
            if len(arm) >= 3:
                hand = arm[-1]
                out[hand] = f"{side}Hand"
                way = tree.at[hand] - tree.at[arm[-2]]
                out.update(_hand(tree, hand, way / max(float(np.linalg.norm(way)), 1e-9), side))
            busy |= set(tree.under(line[0]))
    # ---------- the trunk and the head: up along the middle
    trunk = [i for i in tree.under(chest if chest >= 0 else hips) if i not in busy and i != chest and abs(tree.at[i][across] - middle) < MIDDLE * tall and tree.at[i][1] > tree.at[hips][1]]
    if trunk:
        top = max(trunk, key=lambda i: (round(tree.at[i][1] / tall, 3), len(tree.line(i))))
        line = tree.down(hips, top)
        if chest in line:
            over = line[line.index(chest) + 1:]
        elif chest == hips:
            over = line
        else:   # no arms tell where the shoulders are: of a long trunk the bone under the head is the neck
            over = line[-2:] if len(line) >= 4 else line[-1:]
        eared = [n for n, i in enumerate(over) if any(p[2] == i for p in pairs)]
        n = eared[-1] if eared else 0 if len(over) == 1 else 1 + int(np.argmax([tree.mass[i] for i in over[1:]]))
        for k, i in enumerate(over):
            out[i] = "Head" if k == n else ("Neck" + (str(k) if k else "")) if k < n else "HeadEnd" + (str(k - n - 1) if k > n + 1 else "")
        back = [i for i in line if i not in over]
        for k, i in enumerate(back):
            out[i] = "Spine" + (str(k) if k else "")
        head = over[n]
        for one, other, held in pairs:
            if held == head and tree.at[one][1] > tree.at[head][1]:
                for end, side in zip((one, other), sides):
                    for k, i in enumerate(tree.down(held, end), 1):
                        out[i] = f"{side}Ear{k}"
        busy |= set(line) | set(tree.under(head))
    elif chest >= 0 and chest != hips:
        for k, i in enumerate(tree.down(hips, chest)):
            out[i] = "Spine" + (str(k) if k else "")
        busy |= set(tree.line(chest))
    # ---------- the tail: a chain that goes back from the hips or from the bone over them
    tails = []
    for end in ends:
        if end in busy:
            continue
        line = [i for i in tree.line(end) if i not in busy and i not in out][::-1]
        if len(line) >= 2 and (tree.at[end][depth] - tree.at[hips][depth]) * ahead < -0.05 * tall:
            tails.append(line)
    if tails:
        for k, i in enumerate(max(tails, key=len), 1):
            out[i] = f"Tail{k}"
    return out


# ---------- the file ----------

class _Pack:
    """A new GLB filled with what is taken from others: only what is used gets in."""

    def __init__(self) -> None:
        self.doc: Dict[str, Any] = {"asset": {"version": "2.0", "generator": "BuildBible"}, "accessors": [], "bufferViews": []}
        self.binary = bytearray()
        self._known: Dict[int, int] = {}

    def _view(self, data: bytes, target: Optional[int] = None) -> int:
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(data), **({"target": target} if target else {})})
        self.binary.extend(data)
        return len(self.doc["bufferViews"]) - 1

    def put(self, values: np.ndarray, kind: str, bounds: bool = False, target: Optional[int] = 34962, normalized: bool = False) -> int:
        values = np.ascontiguousarray(values)
        code = {"f4": 5126, "u1": 5121, "u2": 5123, "u4": 5125, "i1": 5120, "i2": 5122}[values.dtype.str[1:]]
        self.doc["accessors"].append({"bufferView": self._view(values.tobytes(), target), "componentType": code, "count": int(len(values)), "type": kind,
                                      **({"normalized": True} if normalized else {}),
                                      **({"min": values.min(0).tolist(), "max": values.max(0).tolist()} if bounds else {})})
        return len(self.doc["accessors"]) - 1

    def same(self, doc: Dict[str, Any], binary: bytes, index: int, target: Optional[int] = 34962) -> int:
        """An accessor of the source as it is, once."""
        if index not in self._known:
            a = doc["accessors"][index]
            plain = glb_utils.read_accessor({**doc, "accessors": [{**a, "normalized": False}]}, binary, 0)
            if plain.dtype.itemsize * plain.shape[1] % 4 and target == 34962:   # a row of a vertex begins at a whole word
                plain, norm = glb_utils.read_accessor(doc, binary, index).astype("<f4"), False
            else:
                norm = bool(a.get("normalized"))
            self._known[index] = self.put(plain if plain.shape[1] > 1 else plain.reshape(-1), a["type"], target=target, normalized=norm)
        return self._known[index]

    def looks(self, doc: Dict[str, Any], binary: bytes) -> None:
        """Materials and their pictures."""
        for key in ("materials", "textures", "samplers", "extensionsUsed", "extensionsRequired"):
            if doc.get(key):
                self.doc[key] = doc[key]
        images = []
        for image in doc.get("images") or []:
            if "bufferView" in image:
                view = doc["bufferViews"][image["bufferView"]]
                start = int(view.get("byteOffset", 0))
                image = {**image, "bufferView": self._view(bytes(binary[start:start + int(view["byteLength"])]))}
            images.append(image)
        if images:
            self.doc["images"] = images

    def write(self, path: Path) -> None:
        self.doc["buffers"] = [{"byteLength": len(self.binary)}]
        path.write_bytes(glb_utils.join_glb({k: v for k, v in self.doc.items() if v != []}, bytes(self.binary)))


def _skeleton(doc: Dict[str, Any], binary: bytes) -> Dict[str, Any]:
    """The skin of a drawn skeleton: its joints with their places, the weights of the points."""
    skin, nodes, world = doc["skins"][0], doc["nodes"], glb_utils._compute_world_matrices(doc)
    holder = next(n for n in nodes if "mesh" in n and "skin" in n)
    prims = doc["meshes"][holder["mesh"]]["primitives"]
    points, joints, weights, faces, start = [], [], [], [], 0
    for prim in prims:
        at = prim["attributes"]
        corners = glb_utils.read_accessor(doc, binary, prim["indices"]).ravel() if "indices" in prim else np.arange(doc["accessors"][at["POSITION"]]["count"])
        faces.append(corners[:len(corners) // 3 * 3].reshape(-1, 3).astype(np.int64) + start)
        points.append(glb_utils.read_accessor(doc, binary, at["POSITION"]).astype(float))
        joints.append(glb_utils.read_accessor(doc, binary, at["JOINTS_0"]).astype(np.int64))
        weights.append(glb_utils.read_accessor(doc, binary, at["WEIGHTS_0"]).astype(float))
        start += len(points[-1])
    of = {n: k for k, n in enumerate(skin["joints"])}
    up = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}

    def parent(n: int) -> int:
        n = up.get(n, -1)
        while n >= 0 and n not in of:
            n = up.get(n, -1)
        return of.get(n, -1)

    bind = glb_utils.read_accessor(doc, binary, skin["inverseBindMatrices"]).astype(float).reshape(-1, 4, 4).transpose(0, 2, 1)
    return {"names": [str(nodes[n].get("name") or f"bone_{k}") for k, n in enumerate(skin["joints"])], "parent": [parent(n) for n in skin["joints"]], "world": np.stack([world[n] for n in skin["joints"]]),
            "bind": bind, "points": np.concatenate(points), "joints": np.concatenate(joints), "weights": np.concatenate(weights), "faces": np.concatenate(faces)}


def _without_twins(s: Dict[str, Any], tall: float) -> Dict[str, Any]:
    """Without the end bones that stand in the very place of the bone they hang on or of a neighbour: nothing can tell them apart, their skin
    goes to that bone. A drawn skeleton has them where it began a limb and gave it up."""
    at, parent, n = s["world"][:, :3, 3], list(s["parent"]), len(s["parent"])
    into = list(range(n))
    for i in range(n - 1, -1, -1):
        if any(p == i for k, p in enumerate(parent) if into[k] == k):
            continue
        near = [k for k in [parent[i], *(k for k, p in enumerate(parent) if p == parent[i] and k != i and into[k] == k)] if k >= 0 and np.linalg.norm(at[k] - at[i]) < SAME * tall]
        if near:
            into[i] = near[0]
    out = _joined(s, into)
    return {**out, "gone": n - len(out["parent"])}


def _joined(s: Dict[str, Any], into: List[int]) -> Dict[str, Any]:
    """The skeleton without the bones that go ``into`` another one: their skin and what hangs on them goes to it."""
    n = len(into)
    keep = [i for i in range(n) if into[i] == i]
    new = {i: k for k, i in enumerate(keep)}

    def final(i: int) -> int:
        while into[i] != i:
            i = into[i]
        return new[i]

    joints, weights = np.array([final(i) for i in range(n)])[s["joints"]], s["weights"].copy()
    for c in range(1, joints.shape[1]):         # a point names a bone once
        for d in range(c):
            twice = (joints[:, c] == joints[:, d]) & (weights[:, c] > 0)
            weights[twice, d] += weights[twice, c]
            joints[twice, c], weights[twice, c] = 0, 0
    return {**s, "names": [s["names"][i] for i in keep], "parent": [final(s["parent"][i]) if s["parent"][i] >= 0 else -1 for i in keep], "world": s["world"][keep], "bind": s["bind"][keep], "joints": joints, "weights": weights}


def _one_chain_a_finger(s: Dict[str, Any], names: List[str]) -> Dict[str, Any]:
    """A drawn skeleton has five fingers whatever the hand has: of a paw with three and a thumb one finger holds two chains, and a movement that
    spreads them tears it. Fingers apart have no edge of the skin in common at their tips; where two chains have many, the weaker one goes into
    its neighbour."""
    into, out, called = list(range(len(names))), 0, list(s["names"])
    share = np.zeros(len(names))
    np.add.at(share, s["joints"].ravel(), s["weights"].ravel())
    lead = s["joints"][np.arange(len(s["joints"])), s["weights"].argmax(1)]
    ends = np.concatenate([s["faces"][:, [0, 1]], s["faces"][:, [1, 2]], s["faces"][:, [2, 0]]])
    long, place = np.linalg.norm(s["points"][ends[:, 0]] - s["points"][ends[:, 1]], axis=1) / 2, s["world"][:, :3, 3]     # an edge is there for each of its two triangles
    for side in ("Left", "Right"):
        chains = [c for name in FINGERS if len(c := [names.index(k) for n in range(1, 9) if (k := f"{side}Hand{name}{n}") in names]) > 1]
        for a, b in zip(chains, chains[1:]):
            tips = [np.isin(lead[ends], c[-1]) for c in (a, b)]
            shared = float(long[(tips[0][:, 0] & tips[1][:, 1]) | (tips[0][:, 1] & tips[1][:, 0])].sum())
            if shared < np.linalg.norm(place[a[-1]] - place[a[0]]) or into[a[0]] != a[0]:
                continue
            strong, weak = (a, b) if share[a].sum() >= share[b].sum() else (b, a)
            for k, i in enumerate(weak):
                into[i] = strong[min(k, len(strong) - 1)]
            if weak is a and not nameless(called):       # bones that have names already: the finger is called the same on both hands
                for i, j in zip(a, b):
                    called[j] = names[i]
            out += 1
    return {**_joined({**s, "names": called}, into), "shared": out} if out else {**s, "shared": 0}


def _fingers_apart(s: Dict[str, Any], names: List[str]) -> Dict[str, Any]:
    """Every finger on its own bones. A drawn skeleton shares the weights by nearness in the air, so the side of a finger holds on to the bones of
    the neighbour, and when they part the skin stretches between them like a web. How near a point is to a finger is told along the skin instead: from
    the tip of its own finger it is near, from another tip the way goes down to the web and up again. On the line between two fingers both hold."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra

    points, place, freed = s["points"], s["world"][:, :3, 3], 0
    joints, weights = s["joints"].copy(), s["weights"].copy()
    spot = np.unique(np.round(points / (1e-5 * (float(np.ptp(points[:, 1])) or 1.0))).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)      # both sides of a seam of the unwrapping are one place
    ends = np.concatenate([s["faces"][:, [0, 1]], s["faces"][:, [1, 2]], s["faces"][:, [2, 0]]])
    for side in ("Left", "Right"):
        chains = [c for name in ("Thumb", *FINGERS) if len(c := [names.index(k) for n in range(1, 9) if (k := f"{side}Hand{name}{n}") in names]) > 1]
        rows = np.flatnonzero((np.isin(joints, [*sum(chains, []), *(k for k, n in enumerate(names) if n == f"{side}Hand")]) & (weights > 0)).any(1))
        if len(chains) < 2 or not len(rows):
            continue
        here = np.full(spot.max() + 1, -1)
        here[spot[rows]] = 0
        here[here == 0] = np.arange((here == 0).sum())
        a, b = here[spot[ends[:, 0]]], here[spot[ends[:, 1]]]
        mine = (a >= 0) & (b >= 0) & (a != b)
        long = np.maximum(np.linalg.norm(points[ends[mine, 0]] - points[ends[mine, 1]], axis=1), 1e-12)
        a, b = np.minimum(a[mine], b[mine]), np.maximum(a[mine], b[mine])
        pair = np.unique(a * (here.max() + 1) + b, return_index=True)[1]            # an edge once: a sparse matrix adds up what is given twice
        skin = coo_matrix((long[pair], (a[pair], b[pair])), shape=(here.max() + 1,) * 2).tocsr()
        held = np.zeros((len(rows), len(names)))
        np.add.at(held, (np.arange(len(rows))[:, None], joints[rows]), weights[rows])
        total, away, along, size = held.sum(1), np.full((len(rows), len(chains)), np.inf), np.zeros((len(rows), len(chains))), []
        for i, c in enumerate(chains):
            way = place[c[-1]] - place[c[0]]
            size.append(max(float(np.linalg.norm(way)), 1e-9))
            along[:, i] = (points[rows] - place[c[0]]) @ way / size[i] ** 2
            tip = (held[:, c].sum(1) >= .8 * total) & (along[:, i] > 1)
            if tip.any():
                away[:, i] = dijkstra(skin, directed=False, indices=np.unique(here[spot[rows[tip]]]), min_only=True)[here[spot[rows]]]
        own, near, was = away.argmin(1), away.min(1), held.copy()
        for i, c in enumerate(chains):
            these = np.flatnonzero((own == i) & np.isfinite(near) & (along[:, i] > 0))
            for j, other in enumerate(chains):
                if i == j or not len(these):
                    continue
                part = np.clip(np.minimum((away[these, j] - near[these]) / (2 * WEB * size[i]), along[these, i] / WEB), 0, 1)
                for k, bone in enumerate(other):
                    goes = held[these, bone] * part
                    held[these, bone] -= goes
                    held[these, c[min(k, len(c) - 1)]] += goes
        new = np.flatnonzero(np.abs(held - was).max(1) > 1e-4)
        if not len(new):
            continue
        best = np.argsort(-held[new], axis=1, kind="stable")[:, :joints.shape[1]]
        kept = np.take_along_axis(held[new], best, 1)
        joints[rows[new]] = np.where(kept > 0, best, 0)
        weights[rows[new]] = kept * (total[new] / np.maximum(kept.sum(1), 1e-12))[:, None]
        freed += len(new)
    return {**s, "joints": joints, "weights": weights, "freed": freed}


def _nodes(s: Dict[str, Any], names: List[str]) -> Tuple[List[Dict[str, Any]], List[int]]:
    """The joints as nodes, each in the frame of the one it hangs on."""
    nodes: List[Dict[str, Any]] = []
    for k, p in enumerate(s["parent"]):
        local = np.linalg.inv(s["world"][p]) @ s["world"][k] if p >= 0 else s["world"][k]
        size = np.linalg.norm(local[:3, :3], axis=0)
        node: Dict[str, Any] = {"name": names[k], "translation": [float(v) for v in local[:3, 3]], "rotation": _turn(local[:3, :3] / np.maximum(size, 1e-12))}
        if np.abs(size - 1).max() > 1e-5:
            node["scale"] = [float(v) for v in size]
        kids = [i for i, q in enumerate(s["parent"]) if q == k]
        if kids:
            node["children"] = kids
        nodes.append(node)
    return nodes, [k for k, p in enumerate(s["parent"]) if p < 0]


def _turn(m: np.ndarray) -> List[float]:
    """A rotation as a quaternion x, y, z, w."""
    k = np.array([[m[0, 0] - m[1, 1] - m[2, 2], 0, 0, 0], [m[0, 1] + m[1, 0], m[1, 1] - m[0, 0] - m[2, 2], 0, 0], [m[0, 2] + m[2, 0], m[1, 2] + m[2, 1], m[2, 2] - m[0, 0] - m[1, 1], 0],
                  [m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1], m[0, 0] + m[1, 1] + m[2, 2]]]) / 3
    values, vectors = np.linalg.eigh(k)
    q = vectors[:, int(np.argmax(values))]
    q = q if q[3] >= 0 else -q
    return [float(v) for v in q]


def _named(s: Dict[str, Any]) -> List[str]:
    """The names of the bones; one that was not told keeps its own, and no two are the same."""
    if not nameless(s["names"]):
        return list(s["names"])
    share = np.zeros(len(s["names"]))
    np.add.at(share, s["joints"].ravel(), s["weights"].ravel())
    most = s["joints"][np.arange(len(s["joints"])), s["weights"].argmax(1)]
    told = names_of(s["world"][:, :3, 3], s["parent"], share, s["points"], lambda bones: s["points"][np.isin(most, bones)])
    out, seen = [], set()
    for k, own in enumerate(s["names"]):
        name = told.get(k, own)
        while name in seen:
            name += "_"
        seen.add(name)
        out.append(name)
    return out


def _bare(doc: Dict[str, Any], binary: bytes, words: Tuple[str, ...]) -> np.ndarray:
    """The points of the model as it stands, without the parts that were left out."""
    world, out = glb_utils._compute_world_matrices(doc), []
    for i, node in enumerate(doc.get("nodes") or []):
        if "mesh" not in node or any(w in str(node.get("name", "")).lower() for w in words):
            continue
        matrix = np.eye(4) if "skin" in node else world[i]
        for prim in doc["meshes"][node["mesh"]].get("primitives", []):
            if prim.get("mode", 4) == 4 and "POSITION" in (prim.get("attributes") or {}):
                out.append(glb_utils.read_accessor(doc, binary, prim["attributes"]["POSITION"]).astype(float) @ matrix[:3, :3].T + matrix[:3, 3])
    return np.concatenate(out) if out else np.zeros((0, 3))


def _placed(s: Dict[str, Any], model: np.ndarray) -> Tuple[Dict[str, Any], Optional[int]]:
    """The skeleton in the very place of the model. A program may give it back turned by a quarter, in another size or moved; laid on as it came,
    every point would take the bones of a stranger and nothing would tell of it. Returns the angle it was turned back by, none — it stood right."""
    points = s["points"]
    if not len(model) or (len(points) == len(model) and np.abs(points - model).max() < 1e-3 * (np.ptp(model[:, 1]) or 1.0)):
        return s, None
    from scipy.spatial import cKDTree

    tall, tree = float(np.ptp(model, axis=0).max()) or 1.0, cKDTree(model)
    some = points[np.linspace(0, len(points) - 1, min(len(points), 4000)).astype(int)]
    tries = [(np.eye(3), 1.0, np.zeros(3))]
    for way in _TURNS:
        low, high = (points @ way.T).min(0), (points @ way.T).max(0)
        size = float(np.linalg.norm(np.ptp(model, axis=0)) / max(np.linalg.norm(high - low), 1e-12))
        size = 1.0 if abs(size - 1) < 2e-3 else size
        tries.append((way, size, (model.min(0) + model.max(0)) / 2 - size * (low + high) / 2))
    far = [float(np.quantile(tree.query(some @ way.T * size + move)[0], 0.9)) / tall for way, size, move in tries]
    best = int(np.argmin(far))
    if far[0] < NEAR and far[0] < 2 * far[best] + 1e-3:
        return s, None
    others = [f for k, f in enumerate(far) if not np.allclose(tries[k][0], tries[best][0])]
    if far[best] > NEAR or min(others) < 2 * far[best]:
        raise ValueError("Скелет вернулся не на том месте: он не совпал с моделью ни в одном повороте. Веса легли бы на чужие кости, поэтому работа остановлена")
    way, size, move = tries[best]
    whole = np.eye(4)
    whole[:3, :3], whole[:3, 3] = way * size, move
    world = whole @ s["world"]
    back = np.tile(np.eye(4), (len(world), 1, 1))
    back[:, :3, :3] /= np.linalg.norm(world[:, :3, :3], axis=1).mean(1)[:, None, None]   # an engine wants no scale on the bones
    angle = int(round(np.degrees(np.arccos(np.clip((np.trace(way) - 1) / 2, -1, 1)))))
    return {**s, "points": points @ way.T * size + move, "world": world @ back, "bind": np.linalg.inv(back) @ s["bind"] @ np.linalg.inv(whole)}, angle


def dress(source: Path, drawn: Path, target: Path, skip: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """The model as it was brought, on the skeleton that was drawn for its bare triangles (``glb_utils.prep_static``). A part that was left out of
    those triangles goes with the skin next to it. A skeleton that came back turned is turned to the model first. Returns what the report tells: how many bones got their names, how many were twins, how many fingers had two chains and how many
    points of the fingers were let go by the neighbour."""
    doc, binary = glb_utils.split_glb(Path(source).read_bytes())
    bones_doc, bones_bin = glb_utils.split_glb(Path(drawn).read_bytes())
    words = tuple(w.strip().lower() for w in skip if w and w.strip())
    s, turned = _placed(_skeleton(bones_doc, bones_bin), _bare(doc, binary, words))
    tall = float(np.ptp(s["points"][:, 1])) or 1.0
    s = _without_twins(s, tall)
    s = _one_chain_a_finger(s, _named(s))
    was, names = s["names"], _named(s)
    s = _fingers_apart(s, names)
    pack = _Pack()
    pack.looks(doc, binary)
    nodes, roots = _nodes(s, names)
    world, start, tree = glb_utils._compute_world_matrices(doc), 0, None
    kind, wide = ("u1", "VEC4") if len(names) < 256 else ("u2", "VEC4")
    meshes: List[Dict[str, Any]] = []
    for i, node in enumerate(doc.get("nodes") or []):
        if "mesh" not in node:
            continue
        left_out = any(w in str(node.get("name", "")).lower() for w in words)
        matrix = np.eye(4) if "skin" in node else world[i]
        linear, plain = matrix[:3, :3], bool(np.allclose(matrix, np.eye(4), atol=1e-7))
        flat = np.linalg.inv(linear).T
        prims = []
        mesh = doc["meshes"][node["mesh"]]
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes") or {}
            if prim.get("mode", 4) != 4 or "POSITION" not in attrs:
                continue
            at = glb_utils.read_accessor(doc, binary, attrs["POSITION"]).astype(float) @ linear.T + matrix[:3, 3]
            corners = doc["accessors"][prim["indices"]]["count"] if "indices" in prim else len(at)
            if not len(at) or corners < 3:
                continue
            mine = slice(start, start + len(at))
            if not left_out:
                start += len(at)
            if not left_out and start <= len(s["points"]) and np.abs(s["points"][mine] - at).max() < 1e-3 * tall:
                joints, weights = s["joints"][mine], s["weights"][mine]
            else:
                if tree is None:
                    from scipy.spatial import cKDTree

                    tree = cKDTree(s["points"])
                near = tree.query(at)[1]
                joints, weights = s["joints"][near], s["weights"][near]
            weights = weights / np.maximum(weights.sum(1, keepdims=True), 1e-9)
            new: Dict[str, int] = {"POSITION": pack.put(at.astype("<f4"), "VEC3", bounds=True)}
            for name, index in attrs.items():
                if name in ("POSITION", "JOINTS_0", "WEIGHTS_0", "JOINTS_1", "WEIGHTS_1"):
                    continue
                if name in ("NORMAL", "TANGENT") and not plain:
                    rows = glb_utils.read_accessor(doc, binary, index).astype(float)
                    way = rows[:, :3] @ (flat if name == "NORMAL" else linear).T
                    rows[:, :3] = way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-12)
                    new[name] = pack.put(rows.astype("<f4"), "VEC3" if name == "NORMAL" else "VEC4")
                else:
                    new[name] = pack.same(doc, binary, index)
            new["JOINTS_0"] = pack.put(joints.astype(f"<{kind}"), wide)
            new["WEIGHTS_0"] = pack.put(weights.astype("<f4"), "VEC4")
            one = {**{k: v for k, v in prim.items() if k in ("material", "extras")}, "attributes": new}
            if "indices" in prim:
                one["indices"] = pack.same(doc, binary, prim["indices"], 34963)
            if prim.get("targets"):   # the shapes of a face that was there already
                one["targets"] = [{name: pack.put((glb_utils.read_accessor(doc, binary, index).astype(float) @ (linear if name != "NORMAL" else flat).T).astype("<f4"), "VEC3", bounds=name == "POSITION")
                                   for name, index in t.items()} for t in prim["targets"]]
            prims.append(one)
        if prims:
            meshes.append({**{k: v for k, v in mesh.items() if k in ("name", "extras", "weights")}, "primitives": prims})
            nodes.append({"name": str(node.get("name") or mesh.get("name") or "Body"), "mesh": len(meshes) - 1, "skin": 0})
            roots.append(len(nodes) - 1)
    if not meshes:
        raise ValueError("В модели не нашлось сетки, на которую можно положить скелет")
    pack.doc.update(meshes=meshes, nodes=nodes, scene=0, scenes=[{"nodes": roots}],
                    skins=[{"joints": list(range(len(names))), "skeleton": roots[0], "inverseBindMatrices": pack.put(s["bind"].transpose(0, 2, 1).reshape(-1, 16).astype("<f4"), "MAT4", target=None)}])
    pack.write(Path(target))
    changed = sum(a != b for a, b in zip(was, names))
    return {"named": changed if nameless(was) else None, "unnamed": [n for n in names if NUMBERED.match(n)], "twins_removed": s["gone"], "materials": len(doc.get("materials") or []), "pictures": len(doc.get("images") or []),
            **({} if turned is None else {"turned": turned}), **({"fingers_joined": s["shared"]} if s["shared"] else {}), **({"fingers_freed": s["freed"]} if s["freed"] else {})}
