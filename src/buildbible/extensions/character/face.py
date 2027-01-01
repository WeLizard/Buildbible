"""A face for a character that has a skeleton and a still face: the 52 common shapes (ARKit) made from the model itself.

A model drawn from a picture has no eyelids and its lips are one skin. So the mesh is made fine around the eyes and the mouth, the skin is cut
along the line of the mouth, and what was never there is built: eyelids of the colour of the skin over the eyes, and behind the lips a cavity
with teeth and a tongue. Every shape is then a move of the skin around the points of the face (``marks``), so it works for a cat as for a man.

Everything is reckoned in the frame of the body: x to the character's own left, y up, z forward. The order of the steps — points on the front
view, a cut, an inner mouth, shapes — is the one of OmniFaceRig (arXiv 2606.08043), whose code is closed; nothing of it is taken."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import numpy as np

from . import body as bodies, marks
from .body import Body, Part, View
from .out import Out

SIDES = ("Left", "Right")
_two = lambda *names: [n + s for n in names for s in SIDES]
SHAPES = [*_two("eyeBlink", "eyeLookDown", "eyeLookIn", "eyeLookOut", "eyeLookUp", "eyeSquint", "eyeWide"), "jawForward", "jawLeft", "jawRight", "jawOpen", "mouthClose", "mouthFunnel", "mouthPucker", "mouthLeft", "mouthRight",
          *_two("mouthSmile", "mouthFrown", "mouthDimple", "mouthStretch"), "mouthRollLower", "mouthRollUpper", "mouthShrugLower", "mouthShrugUpper", *_two("mouthPress", "mouthLowerDown", "mouthUpperUp", "browDown"),
          "browInnerUp", *_two("browOuterUp"), "cheekPuff", *_two("cheekSquint", "noseSneer"), "tongueOut"]
FINE, FINER = 0.055, 0.036      # the longest edge of the face and by its eyes and lips, in the distance between the eyes
MOST = 26000                    # triangles that may be added
LASH = 0.075                    # of a shut lid: the dark line on its edge when the eye has no lashes to speak of
STILL = 2e-4                    # of the same distance: a point that moves less stays where it is
# the sheet of the proof: a face in its extremes, by the shapes that are on
PROOF: List[Tuple[str, str, Dict[str, float]]] = [
    ("rest", "Покой", {}), ("blink", "Глаза закрыты", {"eyeBlinkLeft": 1, "eyeBlinkRight": 1}), ("half", "Веки наполовину", {"eyeBlinkLeft": .5, "eyeBlinkRight": .5}), ("wink", "Левый глаз", {"eyeBlinkLeft": 1}),
    ("open", "Рот открыт", {"jawOpen": 1}), ("smile", "Улыбка", {"mouthSmileLeft": 1, "mouthSmileRight": 1, "cheekSquintLeft": .6, "cheekSquintRight": .6}), ("frown", "Уголки вниз", {"mouthFrownLeft": 1, "mouthFrownRight": 1, "browInnerUp": .8}),
    ("pucker", "Трубочка", {"mouthPucker": 1}), ("funnel", "Раструб", {"mouthFunnel": 1, "jawOpen": .3}), ("angry", "Брови вниз", {"browDownLeft": 1, "browDownRight": 1, "noseSneerLeft": .7, "noseSneerRight": .7, "eyeSquintLeft": .6, "eyeSquintRight": .6}),
    ("wonder", "Брови вверх", {"browInnerUp": 1, "browOuterUpLeft": 1, "browOuterUpRight": 1, "eyeWideLeft": 1, "eyeWideRight": 1, "jawOpen": .5}), ("aside", "Взгляд влево", {"eyeLookOutLeft": 1, "eyeLookInRight": 1, "mouthLeft": 1}),
    ("joy", "Радость", {"mouthSmileLeft": .9, "mouthSmileRight": .9, "jawOpen": .5, "eyeSquintLeft": .5, "eyeSquintRight": .5, "browOuterUpLeft": .4, "browOuterUpRight": .4}), ("shut", "Губы сомкнуты, челюсть внизу", {"jawOpen": 1, "mouthClose": 1}),
    ("lick", "Язык", {"jawOpen": .5, "tongueOut": 1}), ("one", "Половина рта", {"mouthSmileLeft": 1, "mouthUpperUpLeft": .6, "browOuterUpLeft": 1})]


MEET = 0.1      # where the lids of a shut eye meet: a tenth of its height from below, the upper one goes the rest


def step(x: np.ndarray, a: float, b: float) -> np.ndarray:
    """0 at ``a`` and 1 at ``b``, smooth between."""
    wide = np.subtract(b, a)
    t = np.clip((x - a) / np.where(np.abs(wide) > 1e-12, wide, 1e-12), 0, 1)
    return t * t * (3 - 2 * t)


bell = lambda r: np.exp(-r * r)


# ---------- the geometry of a face ----------

class Face:
    """The points of a face with what is reckoned from them, and the front of its surface as a field of heights."""

    def __init__(self, view: View, points: Dict[str, Tuple[float, float]], power: float = 1.0, stands_open: Any = None) -> None:
        import cv2
        from scipy import ndimage
        from scipy.interpolate import PchipInterpolator

        points = marks.filled(points)
        self.p = {k: np.array(v, float) for k, v in points.items()}
        self.view, self.power = view, power
        p = self.p
        self.eye = {s: marks.middle(points, s) for s in "lr"}
        self.a = {s: max(abs(p[f"eye_{s}_out"][0] - p[f"eye_{s}_in"][0]) / 2, 1e-9) for s in "lr"}
        self.b = {s: max((p[f"eye_{s}_top"][1] - p[f"eye_{s}_low"][1]) / 2, 1e-9) for s in "lr"}
        self.e = float(np.linalg.norm(self.eye["l"] - self.eye["r"]))
        self.rim = {}                                                  # how far the rim of an eye is from its middle, by the angle
        for s in "lr":
            q = (np.array([p[f"eye_{s}_{k}"] for k, _ in marks.RING]) - self.eye[s]) / [self.a[s], self.b[s]]
            angle, far = np.arctan2(q[:, 1], q[:, 0]), np.maximum(np.hypot(q[:, 0], q[:, 1]), 0.2)
            angle, first = np.unique(angle, return_index=True)
            self.rim[s] = PchipInterpolator(np.concatenate([angle - 2 * np.pi, angle, angle + 2 * np.pi]), np.tile(far[first], 3))
        line = [p[k] for k in ("mouth_r", "mouth_r_half", "mouth_mid", "mouth_l_half", "mouth_l")]
        self.lips = _line(line)
        # the upper rim of an eye and the fold over it, the forehead: heights by x
        self.roof = {s: _line(p[f"eye_{s}_{k}"] for k in ("in", "top_in", "top", "top_out", "out")) for s in "lr"}
        self.fold = {s: _line(p[f"fold_{s}_{k}"] for k, _ in marks.FOLD) for s in "lr"}
        self.front = _line(p[k] for k in marks.NAMES if k.startswith("front"))
        self.xm = float(p["mouth_l"][0] + p["mouth_r"][0]) / 2
        self.w = float(p["mouth_l"][0] - p["mouth_r"][0])
        self.up = max(float(p["lip_top"][1] - p["mouth_mid"][1]), 0.08 * self.w)
        self.low = max(float(p["mouth_mid"][1] - p["lip_low"][1]), 0.09 * self.w)
        self.chin = max(float(p["mouth_mid"][1] - p["chin"][1]), 0.3 * self.e)
        # how far under the line of the mouth the lower lip goes on, where the jaw ends and where the neck begins
        self.under = float(np.clip(p["mouth_mid"][1] - p["chin_top"][1], 0.15 * self.w, 0.65 * self.w))
        self.neck = max(float(p["mouth_mid"][1] - p["neck"][1]), self.chin + 0.1 * self.e)
        self.wide = 0.27 * self.w + 0.17 * self.e                      # how far the mouth opens
        lost = ~np.isfinite(view.depth)
        rows, columns = ndimage.distance_transform_edt(lost, return_distances=False, return_indices=True)
        whole = view.depth[rows, columns].astype(np.float32)
        px = max(1.0, self.e / view.step)
        thin = max(3, int(0.055 * px)) | 1
        clean = ndimage.median_filter(whole, size=thin)                # whiskers and lashes are not the skin
        self.heights = {"skin": cv2.GaussianBlur(clean, (0, 0), 0.05 * px), "eye": cv2.GaussianBlur(cv2.dilate(clean, np.ones((3, 3), np.uint8)), (0, 0), max(0.8, 0.012 * px))}
        self.lost = lost
        zm = self.high(np.array([self.xm]), np.array([p["mouth_mid"][1]]))[0]
        self.zm = float(zm)
        self.scale = 0.5 * self.w + 0.3 * self.e                       # how far the corners go: a small mouth smiles more than its size
        self.heights["ground"] = self._ground(px)
        self.open = self._open() if stands_open is None else bool(stands_open)
        if self.open:                                                  # it has gone a part of the way already
            self.wide = max(0.45 * self.wide, self.wide - 0.6 * float(p["lip_top"][1] - p["lip_low"][1]))

    def _ground(self, px: float) -> np.ndarray:
        """The skin as if there were no mouth on it: over the lips and what is between them it goes straight from over the upper one to under the
        lower one. What moves follows this one, so the lips go with their form; along the skin itself they would leave their roundness behind."""
        import cv2

        skin, view = self.heights["skin"], self.view
        rows, columns = np.mgrid[:view.n, :view.n]
        x, y = view.place(rows, columns)
        line, beyond = self.line(x[0]), np.maximum(0, np.abs(self.across(x[0])) - 1) * self.w / 2
        top, low = (line + way * np.maximum(1.4 * self.lip(x[0], k) + 0.03 * self.e - 0.5 * beyond, 0) for k, way in (("top", 1), ("low", -1)))
        high = np.maximum(top - low, 1e-9)
        from_, to = self.high(x[0], low), self.high(x[0], top)
        t = np.clip((y - low) / high, 0, 1)
        over = (y > low) & (y < top) & (beyond < 0.5 * self.w)
        plain = np.where(over, from_ + (to - from_) * t, skin).astype(np.float32)
        # round the mouth, as far as its corners carry the skin, only the big form counts: a small bend under the lip would be left behind as well
        far = np.hypot(beyond / (0.55 * self.scale), np.maximum(np.maximum(y - top, low - y), 0) / (0.55 * self.scale))
        near = cv2.GaussianBlur((1 - step(far, 0.5, 1.2)).astype(np.float32), (0, 0), 0.04 * px)
        return skin + (cv2.GaussianBlur(plain, (0, 0), 0.12 * px) - skin) * near

    def _open(self) -> bool:
        """Whether the mouth of the model stands open with an inside of its own: between the lips most of the surface lies deep behind them."""
        p, u = self.p, np.linspace(-0.55, 0.55, 12)
        x = self.xm + u * self.w / 2
        bend = 1 - u * u
        top, low = (self.line(x) + (p[k][1] - p["mouth_mid"][1]) * bend for k in ("lip_top", "lip_low"))
        front, back = self.high(x, top + 0.35 * self.up, "eye"), self.high(x, low - 0.35 * self.low, "eye")
        t = np.linspace(0.2, 0.8, 7)[:, None]
        inner = self.high(np.broadcast_to(x, (7, 12)).ravel(), (top * (1 - t) + low * t).ravel(), "eye").reshape(7, 12)
        return bool((front * (1 - t) + back * t - inner > 0.07 * self.w).mean() > 0.4)

    def high(self, x: np.ndarray, y: np.ndarray, which: str = "skin") -> np.ndarray:
        """How far forward the surface is at ``(x, y)``."""
        from scipy import ndimage

        row, column = self.view.pixel(x, y)
        return ndimage.map_coordinates(self.heights[which], [np.clip(row, 0, self.view.n - 1), np.clip(column, 0, self.view.n - 1)], order=1)

    # the line of the mouth
    def across(self, x: np.ndarray) -> np.ndarray:
        return (x - self.xm) / (self.w / 2)

    def line(self, x: np.ndarray) -> np.ndarray:
        """The height of the line of the mouth at ``x``: it passes all of its points, and goes straight on past the corners."""
        return self.lips(x)

    def lip(self, x: np.ndarray, which: str) -> np.ndarray:
        """How thick the upper ("top") or the lower ("low") lip is at ``x``."""
        whole = self.up if which == "top" else self.low
        sides = [abs(self.p[f"lip_{which}_{s}"][1] - float(self.line(np.array(self.p[f"lip_{which}_{s}"][0])))) for s in "rl"]
        return np.maximum(0.3 * whole, np.interp(self.across(x), [-1, -0.5, 0, 0.5, 1], [0, sides[0], whole, sides[1], 0]))

    def within(self, at: np.ndarray, side: str) -> np.ndarray:
        """How far from the middle of an eye: 1 is its rim."""
        x, y = (at[:, 0] - self.eye[side][0]) / self.a[side], (at[:, 1] - self.eye[side][1]) / self.b[side]
        return np.hypot(x, y) / self.rim[side](np.arctan2(y, x))

    def above(self, at: np.ndarray, side: str) -> np.ndarray:
        """How far over an eye: 0 is its upper rim, 1 the fold over it."""
        roof = self.roof[side](at[:, 0])
        return (at[:, 1] - roof) / np.maximum(self.fold[side](at[:, 0]) - roof, 0.03 * self.e)

    def outline(self, side: str, share: float = 1.0, many: int = 180) -> np.ndarray:
        """The rim of an eye as a closed line, ``share`` of its size."""
        turn = np.linspace(-np.pi, np.pi, many, endpoint=False)
        far = share * self.rim[side](turn)
        return self.eye[side] + np.stack([self.a[side] * far * np.cos(turn), self.b[side] * far * np.sin(turn)], 1)


def _line(points: Any) -> Callable[[np.ndarray], np.ndarray]:
    """The height of a line through these points by x; beyond its ends it goes on level."""
    from scipy.interpolate import PchipInterpolator

    q = np.array(sorted((float(x), float(y)) for x, y in points))
    q = q[np.concatenate([[True], np.diff(q[:, 0]) > 1e-9])]
    curve = PchipInterpolator(q[:, 0], q[:, 1]) if len(q) > 1 else (lambda x: np.full(np.shape(x), q[0, 1]))
    return lambda x: curve(np.clip(x, q[0, 0], q[-1, 0]))


# ---------- the mesh: finer, and cut along the mouth ----------

def lerp(part: Part, pairs: np.ndarray, t: np.ndarray, extra: Dict[str, np.ndarray]) -> None:
    """New points on edges: every attribute between its two ends."""
    a, b = pairs[:, 0], pairs[:, 1]

    def between(v: np.ndarray) -> np.ndarray:
        k = t.reshape((-1,) + (1,) * (v.ndim - 1))
        return np.concatenate([v, v[a] * (1 - k) + v[b] * k])

    sets = sorted(int(n[7:]) for n in part.rows if n.startswith("JOINTS_"))
    if sets:
        joints = np.concatenate([part.rows[f"JOINTS_{s}"] for s in sets], 1)
        weights = np.concatenate([part.rows[f"WEIGHTS_{s}"] for s in sets], 1)
        many = int(joints.max()) + 1
        dense = np.zeros((len(pairs), many))
        rows = np.repeat(np.arange(len(pairs)), joints.shape[1])
        np.add.at(dense, (rows, joints[a].astype(int).ravel()), (weights[a] * (1 - t)[:, None]).ravel())
        np.add.at(dense, (rows, joints[b].astype(int).ravel()), (weights[b] * t[:, None]).ravel())
        wide = joints.shape[1]
        if many < wide:
            dense = np.pad(dense, ((0, 0), (0, wide - many)))
        most = np.argsort(-dense, axis=1)[:, :wide]
        got = np.take_along_axis(dense, most, 1)
        got = got / np.maximum(got.sum(1, keepdims=True), 1e-9)
        most = np.where(got > 0, most, 0)
        for i, s in enumerate(sets):
            part.rows[f"JOINTS_{s}"] = np.concatenate([part.rows[f"JOINTS_{s}"], most[:, i * 4:i * 4 + 4].astype(float)])
            part.rows[f"WEIGHTS_{s}"] = np.concatenate([part.rows[f"WEIGHTS_{s}"], got[:, i * 4:i * 4 + 4]])
    for name, v in list(part.rows.items()):
        if name.startswith(("JOINTS_", "WEIGHTS_")):
            continue
        new = between(v)
        if name in ("NORMAL", "TANGENT"):
            size = np.linalg.norm(new[len(v):, :3], axis=1, keepdims=True)
            new[len(v):, :3] /= np.maximum(size, 1e-9)
            if name == "TANGENT":
                new[len(v):, 3] = v[a, 3]
        part.rows[name] = new
    part.targets = [{n: between(v) for n, v in target.items()} for target in part.targets]
    part.at, part.head, part.turn = between(part.at), between(part.head), between(part.turn)
    for name in extra:
        extra[name] = between(extra[name])


def split(part: Part, pairs: np.ndarray, t: np.ndarray, extra: Dict[str, np.ndarray]) -> np.ndarray:
    """Puts a point on every edge of ``pairs`` and joins the triangles anew; the numbers of the new points come back. A triangle next to a
    split edge is split with it, so no crack appears."""
    n = len(part.at)
    lerp(part, pairs, t, extra)
    low, high = np.sort(pairs, 1).T
    keys = low * n + high
    order = np.argsort(keys)
    keys = keys[order]
    f = part.faces
    ends = np.sort(np.stack([f, np.roll(f, -1, 1)], 2), 2)              # the edges 0-1, 1-2, 2-0
    mine = ends[..., 0] * n + ends[..., 1]
    at = np.clip(np.searchsorted(keys, mine), 0, len(keys) - 1)
    mid = np.where(keys[at] == mine, n + order[at], -1)
    many = (mid >= 0).sum(1)
    out = [f[many == 0]]
    for k in range(3):                                                  # one edge: k – k+1
        pick = (many == 1) & (mid[:, k] >= 0)
        a, b, c, m = f[pick, k], f[pick, (k + 1) % 3], f[pick, (k + 2) % 3], mid[pick, k]
        out += [np.stack([a, m, c], 1), np.stack([m, b, c], 1)]
        pick = (many == 2) & (mid[:, k] < 0)                            # two edges, all but k – k+1: they meet at k+2
        a, b, c, m1, m2 = f[pick, k], f[pick, (k + 1) % 3], f[pick, (k + 2) % 3], mid[pick, (k + 1) % 3], mid[pick, (k + 2) % 3]
        out += [np.stack([m1, c, m2], 1), np.stack([a, b, m1], 1), np.stack([a, m1, m2], 1)]
    pick = many == 3
    a, b, c, m, o, q = *f[pick].T, *mid[pick].T
    out += [np.stack(t_, 1) for t_ in ((a, m, q), (m, b, o), (q, o, c), (m, o, q))]
    part.faces = np.concatenate(out)
    return np.arange(n, len(part.at))


def edges(faces: np.ndarray) -> np.ndarray:
    return np.unique(np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1), axis=0)


def finer(part: Part, frame: np.ndarray, face: Face, room: int) -> int:
    """Splits the long edges of the front of the face until it can bend; tells how many triangles it has added."""
    was, e = len(part.faces), face.e
    bottom, top = face.p["chin"][1] - 0.25 * e, max(face.p[f"brow_{s}_mid"][1] for s in "lr") + 0.35 * e
    reach = max(abs(face.p["eye_l_out"][0] - face.xm), abs(face.p["eye_r_out"][0] - face.xm)) + 0.35 * e
    for _ in range(6):
        f = part.at @ frame.T
        ours = (part.head > bodies.MINE) & (np.abs(f[:, 0] - face.xm) < reach) & (f[:, 1] > bottom) & (f[:, 1] < top)
        before = f[ours, 2] - face.high(f[ours, 0], f[ours, 1])
        ours[ours] = (before > -0.35 * e) & (before < 0.12 * e)          # whiskers stand before the skin and stay as they are
        list_ = edges(part.faces[ours[part.faces].any(1)])
        if not len(list_):
            break
        mid, long = (f[list_[:, 0]] + f[list_[:, 1]]) / 2, np.linalg.norm(f[list_[:, 0]] - f[list_[:, 1]], axis=1)
        lips = np.maximum(np.abs(mid[:, 0] - face.xm) / (0.62 * face.w), np.abs(mid[:, 1] - face.line(mid[:, 0])) / (0.4 * face.w)) < 1
        near = lips | (np.minimum(face.within(mid, "l"), face.within(mid, "r")) < 1.35)
        cut = list_[long > np.where(near, FINER, FINE) * e * 1.4]
        if not len(cut) or len(part.faces) - was + 2 * len(cut) > room:
            break
        split(part, cut, np.full(len(cut), 0.5), {})
    return len(part.faces) - was


def part_lips(part: Part, frame: np.ndarray, face: Face) -> Tuple[np.ndarray, np.ndarray]:
    """Cuts the skin along the line of the mouth. Every point gets its lip (1 the upper, -1 the lower, 0 not told); the pairs of points that lie on
    each other while the mouth is shut come back, ordered from the right corner to the left one."""
    f, tiny = part.at @ frame.T, 0.012 * face.e
    front = lambda q: (q[:, 2] > face.high(q[:, 0], q[:, 1]) - 0.3 * face.w) & (np.abs(face.across(q[:, 0])) < 1.12)
    ours = (part.head > bodies.MINE) & front(f)
    s = f[:, 1] - face.line(f[:, 0])
    close = np.flatnonzero(ours & (np.abs(s) < tiny) & (np.abs(face.across(f[:, 0])) < 1))
    if len(close):                                                      # points almost on the line are put on it, or slivers would come
        move = np.zeros((len(close), 3))
        move[:, 1] = -s[close]
        part.at[close] += move @ frame
        part.rows["POSITION"][close] += np.einsum("nij,nj->ni", part.turn[close], move @ frame)
        s[close] = 0
    list_ = edges(part.faces[ours[part.faces].any(1)])
    a, b = s[list_[:, 0]], s[list_[:, 1]]
    crossing = (a * b < 0) & ours[list_].all(1)
    list_, a, b = list_[crossing], a[crossing], b[crossing]
    t = a / (a - b)
    x = f[list_[:, 0], 0] * (1 - t) + f[list_[:, 1], 0] * t
    inside = np.abs(face.across(x)) < 1.0
    list_, t = list_[inside], t[inside]
    extra = {"s": s}
    if len(list_):
        new = split(part, list_, t, extra)
        extra["s"][new] = 0
    s, f = extra["s"], part.at @ frame.T
    on = np.flatnonzero((np.abs(s) < 1e-12) & (np.abs(face.across(f[:, 0])) < 0.985) & (part.head > bodies.MINE) & front(f))
    if len(on) < 6:
        return np.where(s > 0, 1.0, -1.0), np.zeros((0, 2), int)
    # the triangles under the line get points of their own
    under = np.flatnonzero(np.isin(part.faces, on).any(1) & (s[part.faces].sum(1) < 0))
    copy = np.full(len(part.at), -1)
    copy[on] = len(part.at) + np.arange(len(on))
    for name, v in list(part.rows.items()):
        part.rows[name] = np.concatenate([v, v[on]])
    part.targets = [{n: np.concatenate([v, v[on]]) for n, v in target.items()} for target in part.targets]
    part.at, part.head, part.turn = np.concatenate([part.at, part.at[on]]), np.concatenate([part.head, part.head[on]]), np.concatenate([part.turn, part.turn[on]])
    rows = part.faces[under]
    part.faces[under] = np.where(copy[rows] >= 0, copy[rows], rows)
    lip = np.concatenate([np.where(s >= 0, 1.0, -1.0), np.full(len(on), -1.0)])
    used = np.zeros(len(part.at), bool)
    used[part.faces.ravel()] = True
    pairs = np.stack([on, copy[on]], 1)
    pairs = pairs[used[pairs].all(1)]
    return lip, pairs[np.argsort(f[pairs[:, 0], 0])]


# ---------- the shapes ----------

def moves(face: Face, at: np.ndarray, lip: np.ndarray, head: np.ndarray) -> Dict[str, np.ndarray]:
    """How far every point goes in every shape at its full. ``lip`` — which side of the cut a point is on, ``head`` — how much it is of the head."""
    x, y, z = at.T
    e, w, xm = face.e, face.w, face.xm
    n = len(at)
    u, s = face.across(x), y - face.line(x)
    base, ground = face.high(x, y), face.high(x, y, "ground")
    skin = step(z - base, -0.55 * e, -0.25 * e) * step(head, 0.25, 0.75)       # the front of the head and nothing behind it
    eyes = np.minimum(face.within(at, "l"), face.within(at, "r"))
    off_eye = step(eyes, 1.0, 1.5)
    upper, lower = lip > 0, lip < 0
    # an open mouth has teeth of its own that hang under the line: there the jaw begins at the lower lip
    thick = np.where(upper, face.lip(x, "top"), face.lip(x, "low"))
    lowest = lower * (step(-s, 0.0, 0.9 * thick) if face.open else 1.0)
    # the tip of the nose stays while the upper lip goes
    tip, below = face.p["nose"], face.p["nose_low"]
    reach = np.where(upper, 0.34 * w, face.under)                       # the lower lip moves as far as the hollow over the chin
    calm = 1 - bell((x - tip[0]) / (0.25 * e)) * step(y, below[1], max(tip[1], below[1] + 0.02 * e))
    out: Dict[str, np.ndarray] = {}

    def slid(dx: np.ndarray, dy: np.ndarray, dz: Any = 0.0) -> np.ndarray:
        """Along the skin: what goes sideways follows the roundness of the face."""
        far = np.hypot(dx, dy)
        follow = np.clip(face.high(x + dx, y + dy, "ground") - ground, -1.2 * far, 1.2 * far)
        return np.stack([dx, dy, follow + dz], 1) * (skin * face.power)[:, None]

    def add(name: str, *d: Any) -> None:
        got = slid(*[np.broadcast_to(np.asarray(v, float), (n,)) for v in d])
        out[name] = out[name] + got if name in out else got

    # ---- the jaw ----
    down = np.maximum(0, -s - (0.9 * thick if face.open else 0))
    # how wide the jaw is under the corners of the mouth: by its points, each side for itself. At its middle it stays, the side of the chin goes
    half = np.ones(n)
    for k, there in (("l", x > xm), ("r", x <= xm)):
        ear, low = face.p[f"jaw_{k}"], face.p[f"jaw_{k}_low"]
        far = np.clip((face.p["mouth_mid"][1] - np.array([ear[1], low[1]])) / face.chin, [0.3, 0.5], [1.2, 1.6])
        out_ = np.array([max(1.2, abs(ear[0] - xm) / (w / 2)), max(1.2, 2.6 * abs(low[0] - xm) / (w / 2))])
        half = np.where(there, np.interp(down / face.chin, [0, far[0], max(far[1], far[0] + 0.1)], [1, out_[0], max(out_)]), half)
    round_ = np.maximum(0, 1 - (u / half) ** 2)
    jaw = round_ ** (0.6 + 0.9 * np.clip(down / (0.8 * face.chin), 0, 1)) * (1 - step(down, face.chin, face.neck)) * lowest
    # the axis it turns about is by the ears
    ears = [face.p[f"jaw_{k}_ear"] for k in "lr"]
    back = float(np.mean([face.high(np.array([q[0]]), np.array([q[1]]))[0] for q in ears]))
    hinge = np.array([xm, face.p["mouth_mid"][1] + np.clip(np.mean([q[1] for q in ears]) - face.p["mouth_mid"][1], 0, 0.8 * e), np.clip(back, face.zm - 1.8 * e, face.zm - e)])
    turn = face.wide / max(np.hypot(face.zm - hinge[2], 0.25 * e), 1e-9)
    cos, sin = np.cos(turn), np.sin(turn)
    ry, rz = y - hinge[1], z - hinge[2]
    dropped = np.stack([np.zeros(n), ry * cos - rz * sin - ry, ry * sin + rz * cos - rz], 1)
    behind = step(z, hinge[2] + 0.1 * e, hinge[2] + 0.6 * e) * step(head, 0.25, 0.75)
    out["jawOpen"] = dropped * (jaw * behind * face.power)[:, None]
    soft = jaw * behind
    zero = np.zeros(n)
    out["jawForward"] = np.stack([zero, zero, 0.12 * e * soft], 1) * face.power
    for name, way in (("jawLeft", 1), ("jawRight", -1)):
        out[name] = np.stack([way * 0.13 * e * soft, zero, zero], 1) * face.power

    # ---- the lips ----
    lens = np.maximum(0, 1 - u * u) ** 0.6
    band = lambda k: bell(s / (k * w))
    left, right = step(u, -0.3, 0.3), step(-u, -0.3, 0.3)
    both = bell(np.maximum(0, np.abs(u) - 0.8) / 0.45)
    out["mouthClose"] = -0.55 * out["jawOpen"] * bell(down / (0.45 * w))[:, None] * lower[:, None]
    # the upper lip comes the other half of the way: as far as the lower one has gone at its place on the line
    line_jaw = np.maximum(0, 1 - u * u) ** 0.6 * upper
    ly, lz = face.line(x) - hinge[1], base - hinge[2]
    met = np.stack([zero, ly * cos - lz * sin - ly, ly * sin + lz * cos - lz], 1)
    out["mouthClose"] += 0.45 * met * (line_jaw * bell(s / (0.3 * w)) * skin * face.power)[:, None]
    if face.open:                                                       # the lips stand apart at rest: they come to the line first
        add("mouthClose", 0, -s * bell(s / (1.4 * thick)) * both * 0.8)
    add("mouthPucker", -0.42 * u * w / 2 * band(0.38) * both, -0.12 * s * band(0.3) * both * calm, 0.13 * w * band(0.26) * bell(u / 0.75) * calm)
    add("mouthFunnel", -0.30 * u * w / 2 * band(0.38) * both, (np.where(upper, 0.13, -0.17) * w) * lens * band(0.3) * calm, 0.12 * w * band(0.3) * bell(u / 0.8) * calm)
    for name, way in (("mouthLeft", 1), ("mouthRight", -1)):
        add(name, way * 0.2 * w * bell(np.hypot(u / 1.5, s / (0.62 * w))), 0)
    k_ = face.scale
    for side, sign, k in (("Left", 1, "l"), ("Right", -1, "r")):
        corner, share = face.p[f"mouth_{k}"], left if sign > 0 else right
        low_cheek, top_cheek, bone = (face.p[f"cheek_{k}{j}"] for j in ("", "_top", "_out"))
        full = (low_cheek + top_cheek) / 2                             # the round of the cheek lies between its two points
        near = bell(np.hypot((x - corner[0]) / (0.52 * k_), (y - corner[1]) / (0.46 * k_))) * share * (0.35 + 0.65 * off_eye)
        cheek = bell(np.hypot((x - full[0]) / (0.34 * e), (y - full[1]) / (0.24 * e))) * share * off_eye
        add(f"mouthSmile{side}", sign * 0.17 * k_ * near, 0.24 * k_ * near + 0.05 * e * cheek, 0.035 * e * cheek - 0.02 * k_ * near)
        add(f"mouthFrown{side}", sign * 0.03 * k_ * near, -0.22 * k_ * near)
        add(f"mouthStretch{side}", sign * 0.2 * k_ * near, -0.05 * k_ * near)
        add(f"mouthDimple{side}", sign * 0.11 * k_ * near, 0.04 * k_ * near, -0.08 * k_ * near)
        add(f"mouthUpperUp{side}", 0, 0.16 * w * lens ** 0.8 * share * bell(s / (0.34 * w)) * upper * calm)
        add(f"mouthLowerDown{side}", 0, -0.17 * w * lens ** 0.8 * share * bell(s / reach) * lower)
        add(f"mouthPress{side}", 0, -0.42 * s * band(0.2) * share * both, -0.03 * w * band(0.12) * share * both)
        # the wing of the nose goes up, its side goes along, and at the bridge it is gathered
        wing_, side_, bridge = face.p[f"nose_{k}"], face.p[f"nose_{k}_side"], face.p["nose_top"]
        t = np.clip(((x - wing_[0]) * (side_[0] - wing_[0]) + (y - wing_[1]) * (side_[1] - wing_[1])) / max(float(((side_ - wing_) ** 2).sum()), 1e-12), 0, 1)
        flank = bell(np.hypot(x - wing_[0] - t * (side_[0] - wing_[0]), y - wing_[1] - t * (side_[1] - wing_[1])) / (0.12 * e)) * (1 - step(y, side_[1], max(bridge[1], side_[1] + 0.05 * e)))
        wing = np.maximum(bell(np.hypot((x - wing_[0]) / (0.17 * e), (y - wing_[1]) / (0.2 * e))), 0.75 * flank)
        add(f"noseSneer{side}", 0, 0.085 * e * wing * (0.4 + 0.6 * off_eye) * step(sign * (x - face.p["nose"][0]), -0.02 * e, 0.1 * e), 0.02 * e * wing)

        # ---- the eyes and the brows ----
        eye, a, b, q = face.eye[k], face.a[k], face.b[k], face.within(at, k)
        under = bell(np.hypot((x - eye[0]) / (1.05 * a), (y - eye[1] + 1.35 * b) / (0.75 * b)))
        lifted = np.maximum(under, 0.8 * bell(np.hypot((x - top_cheek[0]) / (0.36 * e), (y - top_cheek[1]) / (0.2 * e))))
        add(f"cheekSquint{side}", 0, 0.07 * e * lifted * (0.25 + 0.75 * step(q, 0.9, 1.25)), 0.03 * e * lifted)
        # between the rim and the brow the skin moves by the fold: what an eyelid draws is spread over all of it, and a brow does not reach the rim
        lift, beside_ = face.above(at, k), step(np.abs(x - eye[0]), a, 1.7 * a)
        over = step(lift, -0.1, 0.3) * (1 - step(lift, 0.6, 1.9)) * (1 - beside_) * (y > eye[1])
        clear = np.where(y > eye[1], np.maximum(step(lift, 0.05, 1.1), beside_), off_eye)
        add(f"eyeBlink{side}", 0, -0.05 * e * over + 0.02 * e * under * step(q, 0.95, 1.2))
        add(f"eyeSquint{side}", 0, -0.02 * e * over + 0.045 * e * under * step(q, 0.95, 1.2))
        ring = 1 - step(q, 1.0, 1.75)
        add(f"eyeWide{side}", (x - eye[0]) * 0.05 * ring, (y - eye[1]) * 0.17 * ring + 0.03 * e * over)
        look = np.maximum(0, 1 - q * q) ** 1.3
        for name, dx, dy in (("In", -sign * 0.42 * a, 0), ("Out", sign * 0.42 * a, 0), ("Up", 0, 0.38 * b), ("Down", 0, -0.38 * b)):
            add(f"eyeLook{name}{side}", dx * look, dy * look)
        inner, mid, outer = (face.p[f"brow_{k}_{j}"] for j in ("in", "mid", "out"))
        along = np.clip((x - inner[0]) / (outer[0] - inner[0] if abs(outer[0] - inner[0]) > 1e-9 else 1e-9), -1, 2)
        curve = np.interp(np.clip(along, 0, 1), [0, 0.5, 1], [inner[1], mid[1], outer[1]])
        # down it goes on to the eye, and at the nose to the bridge; up to the forehead; to the side to the temple
        tall = np.interp(along, [-0.3, 0.3], [max(0.12 * e, 0.8 * (inner[1] - bridge[1])), max(0.12 * e, 0.62 * abs(mid[1] - face.p[f"eye_{k}_top"][1]) + 0.05 * e)])
        temple = max(0.12, (face.p[f"temple_{k}"][0] - outer[0]) / (outer[0] - inner[0]) if abs(outer[0] - inner[0]) > 1e-9 else 0.4)
        beside = np.where(along < 0, bell(along / 0.45), 1 - step(along - 1, 0.1 * temple, 1.3 * temple))
        room = np.maximum(face.front(x) - curve, 0.2 * e)              # the brow itself goes whole, the forehead over it is gathered
        high = np.where(y > curve, 1 - step(y - curve, np.minimum(0.09 * e, 0.3 * room), 1.1 * room), bell(np.maximum(0, curve - y - 0.05 * e) / tall))
        rise = np.minimum(1.0, 0.55 * room / (0.15 * e))
        # up it draws the skin over the whole way from the rim, and the lashes on it stay on the lid
        roof = face.roof[k](x)
        way = np.where(y > eye[1], (y - roof) / np.maximum(curve - 0.05 * e - roof, 0.05 * e), 0)
        drawn = np.where(y > eye[1], np.maximum(step(way, 0.12, 1.0), beside_), off_eye)
        up = np.where(y > curve, high, high + (1 - high) * (1 - beside_) * step(way, 0, 0.3)) * beside * (0.02 + 0.98 * drawn)
        brow = high * beside * (0.04 + 0.96 * clear)
        gap = max(0.1 * e, abs(mid[1] - face.p[f"eye_{k}_top"][1]))
        add(f"browDown{side}", -sign * 0.055 * e * brow * (1 - 0.6 * np.clip(along, 0, 1)), -min(0.6 * gap + 0.03 * e, 0.17 * e) * brow * (1 - 0.45 * np.clip(along, 0, 1)), 0.02 * e * brow)
        add(f"browOuterUp{side}", 0, 0.15 * e * rise * up * step(along, 0.05, 0.75))
        add("browInnerUp", 0, 0.16 * e * rise * up * (1 - step(along, 0.05, 0.9)))
        ball = 0.7 * low_cheek + 0.3 * top_cheek
        puff = bell(np.hypot((x - ball[0]) / np.clip(0.6 * abs(bone[0] - ball[0]) + 0.15 * e, 0.2 * e, 0.5 * e), (y - ball[1]) / np.clip(0.6 * abs(top_cheek[1] - low_cheek[1]) + 0.14 * e, 0.2 * e, 0.5 * e)))
        add("cheekPuff", sign * 0.075 * e * puff, 0, 0.12 * e * puff)
    add("mouthRollUpper", 0, -np.minimum(s, thick) * bell(s / (1.5 * thick)) * upper * both * 0.55, -0.075 * w * bell(s / (1.3 * thick)) * upper * both)
    add("mouthRollLower", 0, np.minimum(-s, thick) * bell(s / (1.5 * thick)) * lower * both * 0.55, -0.075 * w * bell(s / (1.3 * thick)) * lower * both)
    knob = face.p["chin_front"]                                         # the chin pushes the lower lip up
    mound = np.maximum(band(0.35), bell(np.hypot((x - knob[0]) / (0.55 * w), (y - knob[1]) / (0.5 * face.chin))))
    add("mouthShrugLower", 0, 0.1 * w * np.where(upper, band(0.2), mound) * bell(u / 1.1), 0.03 * w * lower * mound * bell(u / 1.1))
    add("mouthShrugUpper", 0, 0.08 * w * np.where(upper, band(0.45), band(0.2)) * bell(u / 1.1) * calm, 0.02 * w * band(0.2) * bell(u / 1.1))
    out["tongueOut"] = np.zeros((n, 3))
    return out


# ---------- what is built: eyelids, the cavity of the mouth, teeth, the tongue ----------

@dataclass
class Extra:
    """What is added to a face as one more primitive: points at rest, triangles, places in its little picture, moves by the names of shapes."""
    at: List[np.ndarray] = field(default_factory=list)
    faces: List[np.ndarray] = field(default_factory=list)
    uv: List[np.ndarray] = field(default_factory=list)
    normal: List[np.ndarray] = field(default_factory=list)
    move: Dict[str, List[Tuple[int, np.ndarray]]] = field(default_factory=dict)
    many: int = 0

    def put(self, at: np.ndarray, faces: np.ndarray, uv: np.ndarray, normal: np.ndarray, move: Dict[str, np.ndarray]) -> None:
        for name, d in move.items():
            self.move.setdefault(name, []).append((self.many, d))
        self.at.append(at); self.uv.append(uv); self.normal.append(normal); self.faces.append(faces + self.many)
        self.many += len(at)

    def moved(self, name: str) -> np.ndarray:
        out = np.zeros((self.many, 3))
        for start, d in self.move.get(name, []):
            out[start:start + len(d)] += d
        return out


def sheet(rows: int, columns: int, flip: bool = False) -> np.ndarray:
    """The triangles of a net of points."""
    i, j = np.meshgrid(np.arange(rows - 1), np.arange(columns - 1), indexing="ij")
    a = (i * columns + j).ravel()
    out = np.concatenate([np.stack([a, a + columns, a + 1], 1), np.stack([a + 1, a + columns, a + columns + 1], 1)])
    return out[:, ::-1] if flip else out


TILE = 128
# the little picture: a row of tiles — the upper and the lower eyelids, the cavity, the teeth, the tongue
TILES = ("lid_l", "lid_r", "low_l", "low_r", "mouth", "teeth", "tongue")


def tile(name: str, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """The place in the picture: ``u``, ``v`` in 0…1 of a tile, a little inside of it."""
    k = TILES.index(name)
    inset = 1.5 / TILE
    return np.stack([(k + inset + u * (1 - 2 * inset)) / len(TILES), inset + v * (1 - 2 * inset)], 1)


def lids(face: Face, extra: Extra, columns: int = 17, rows: int = 9) -> Dict[str, np.ndarray]:
    """An upper and a lower eyelid for each eye. At rest an eyelid is folded into a line, so nobody sees it; shut, it lies on the eye. The colours
    of the eyelids come back: a tile of skin for each, and of the lashes on the edge of the upper one with the share of it they take."""
    skins = {}
    eps = 0.014 * face.e
    for k, side, sign in (("l", "Left", 1), ("r", "Right", -1)):
        b, top = face.b[k], face.p[f"eye_{k}_top"]
        rim = face.outline(k, 1.1)                       # a little beyond the opening, into the crease: a drawn rim and the corners are covered too
        first, last = (rim[int((rim[:, 0] * sign * j).argmin())] for j in (1, -1))
        middle, a = (first[0] + last[0]) / 2, abs(last[0] - first[0]) / 2
        t = (1 - np.cos(np.pi * np.linspace(0, 1, columns))) / 2 * 0.6 + np.linspace(0, 1, columns) * 0.4      # closer to each other at the corners, where the rim turns
        x = first[0] + (last[0] - first[0]) * t
        ends = np.array([marks.across(rim, v) or (first[1], first[1]) for v in x[1:-1]])
        floor, roof = (np.concatenate([[first[1]], ends[:, i], [last[1]]]) for i in (0, 1))
        # the shut lids meet in an even arc: an edge of a lid is drawn tight and does not follow a bump of the lower rim
        meet = -_tight(x, -(MEET * roof + (1 - MEET) * floor))
        down_to = np.divide(roof - meet, roof - floor, out=np.full(columns, 1.0 - MEET), where=roof - floor > 1e-9)
        for upper in (True, False):
            begin, end = (roof, floor) if upper else (floor, roof)
            part = down_to if upper else 0.46
            v = np.linspace(0, 1, rows)[:, None]
            ys = begin + (end - begin) * v * part
            xs = np.broadcast_to(x, ys.shape)
            zs = taut(xs, ys, face.high(xs.ravel(), ys.ravel(), "eye").reshape(ys.shape)) + (eps if upper else 0.55 * eps)
            shut = np.stack([xs, ys, zs], 2)
            # on its way down no row may go through a bulging eye: the fold stands so much before the skin
            half = np.array([(face.high(x, begin + (ys[i] - begin) * q, "eye") + 0.6 * eps - (zs[0] * (1 - q) + zs[i] * q)) / (1 - q) for q in (0.15, 0.3, 0.45, 0.6, 0.75) for i in range(1, rows)]).max(0)
            fold = np.stack([x, begin, zs[0] + np.maximum(0, half)], 1)
            rest = np.broadcast_to(fold, shut.shape)
            across, down = np.gradient(shut, axis=1), np.gradient(shut, axis=0)
            normal = np.cross(across, down).reshape(-1, 3)
            normal *= np.where(normal[:, 2:] < 0, -1, 1)
            normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
            normal = normal.reshape(rows, columns, 3)
            normal[:, 0], normal[:, -1] = normal[:, 1], normal[:, -2]          # a corner of an eye is one point: it has no way of its own
            normal = normal.reshape(-1, 3)
            whole = (shut - rest).reshape(-1, 3)
            uv = tile(f"{'lid' if upper else 'low'}_{k}", np.broadcast_to(t, ys.shape).ravel(), np.broadcast_to(v, ys.shape).ravel())
            goes = {f"eyeBlink{side}": whole, f"eyeSquint{side}": 0.22 * whole} if upper else {f"eyeSquint{side}": whole, f"cheekSquint{side}": 0.45 * whole, f"eyeBlink{side}": (np.maximum(0, 1 - down_to) + 0.04)[None, :, None].repeat(rows, 0).reshape(-1, 1) / part * whole}
            # an eye that opens wide takes its rim along, and the lid goes with the rim: left behind, it would lie across the white
            goes[f"eyeWide{side}"] = np.broadcast_to(moves(face, fold, np.ones(columns), np.ones(columns))[f"eyeWide{side}"], shut.shape).reshape(-1, 3).copy()
            # which way round the net lies depends on which way the columns go
            extra.put(rest.reshape(-1, 3).copy(), sheet(rows, columns, flip=(sign > 0) != upper), uv, normal, goes)
        # an eyelid is of the colour of the skin over the eye, up to the brow, or of the skin under it, column by column, and with the drawing of the skin
        over = max(0.35 * b, min(0.8 * abs(face.p[f"brow_{k}_mid"][1] - top[1]), 0.9 * b))
        skins[f"lid_{k}"] = _skin(face, middle, sign * a, x, roof, over) * _drawn(face, middle, sign * a, x, floor, 1.1 * b, roof - meet)
        skins[f"low_{k}"] = _skin(face, middle, sign * a, x, floor, -0.7 * b) * _drawn(face, middle, sign * a, x, floor, 1.1 * b, 0.46 * (roof - floor))
        skins[f"lash_{k}"] = _lash(face, x, roof, float(np.median((roof - meet)[2:-2])), skins[f"lid_{k}"])
    return skins


def _lash(face: Face, x: np.ndarray, rim: np.ndarray, down: float, skin: np.ndarray) -> np.ndarray:
    """The lashes an open eye wears on its upper rim: their colour and which share of a lid ``down`` long they take. They are drawn on the skin and
    stay there when the eye shuts, so the edge of the lid carries its own. A bare rim has the thin line of any eye."""
    rx, up = np.meshgrid(np.linspace(x.min(), x.max(), 33)[6:-6], np.linspace(-0.15, 0.6, 61) * down)
    order = np.argsort(x)
    row, column = (np.clip(np.rint(v).astype(int), 0, face.view.n - 1) for v in face.view.pixel(rx, np.interp(rx, x[order], rim[order]) + up))
    colour, usual, skin = face.view.colour[row, column], float(np.median(skin)), skin.reshape(-1, 3)
    dark = (face.view.part[row, column] >= 0) & (colour.mean(2) < 0.38 * usual)
    thick = float(np.median(dark.sum(0))) * 0.75 / 60
    if thick < 0.04:
        return np.array([*(0.28 * np.median(skin, 0)), LASH])
    return np.array([*np.median(colour[dark], 0), np.clip(thick + 0.06, LASH, 0.24)])         # some of it goes under the lower lid


def taut(xs: np.ndarray, ys: np.ndarray, zs: np.ndarray) -> np.ndarray:
    """A lid is drawn tight over the eye: it does not go down into the gap between the eye and the skin round it."""
    out = np.stack([_tight(x, z) for x, z in zip(xs, zs)])
    return np.maximum(out, np.stack([_tight(ys[:, i], out[:, i]) if np.ptp(ys[:, i]) > 1e-9 else out[:, i] for i in range(out.shape[1])], 1))


def _tight(q: np.ndarray, z: np.ndarray) -> np.ndarray:
    """A thread drawn over the tops of a line."""
    hull: List[int] = []
    for i in np.argsort(q):
        while len(hull) > 1 and (z[hull[-1]] - z[hull[-2]]) * (q[i] - q[hull[-2]]) <= (z[i] - z[hull[-2]]) * (q[hull[-1]] - q[hull[-2]]):
            hull.pop()
        hull.append(int(i))
    return np.interp(q, q[hull], z[hull])


def _skin(face: Face, middle: float, reach: float, x: np.ndarray, rim: np.ndarray, tall: float) -> np.ndarray:
    """The colours of the skin beside a rim of an eye, ``TILE`` columns of them; ``tall`` — how far from the rim it is looked at, down when negative."""
    seen, got = _beside(face, middle, reach, x, rim, np.linspace(0.12, 0.75, 12)[:, None] * tall)
    if not seen.any():
        return np.full((TILE, 3), 0.6)
    grey = got.mean(2)
    keep = seen & (grey >= np.quantile(grey[seen], 0.35) - 1e-6)        # lashes and the shade under a brow are not the skin
    whole = np.median(got[keep], 0)
    own = np.array([np.median(got[keep[:, i], i], 0) if keep[:, i].any() else whole for i in range(TILE)])
    edge = 3 * TILE // 16
    wide = np.concatenate([own[:1].repeat(edge, 0), own, own[-1:].repeat(edge, 0)])
    kernel = bell(np.arange(-edge, edge + 1) / (7 * TILE / 64))
    return 0.55 * np.stack([np.convolve(wide[:, i], kernel / kernel.sum(), "valid") for i in range(3)], 1) + 0.45 * whole


def _beside(face: Face, middle: float, reach: float, x: np.ndarray, rim: np.ndarray, away: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """``TILE`` columns of what is seen so far ``away`` from a rim of an eye: whether there is anything, and its colour."""
    order, across = np.argsort(x), middle + (2 * np.linspace(0, 1, TILE) - 1) * reach * 0.92
    away = np.broadcast_to(away, (len(away), TILE))
    row, column = face.view.pixel(np.broadcast_to(across, away.shape), np.interp(across, x[order], rim[order]) + away)
    row, column = (np.clip(np.rint(v).astype(int), 0, face.view.n - 1) for v in (row, column))
    return face.view.part[row, column] >= 0, face.view.colour[row, column].astype(float)


def _drawn(face: Face, middle: float, reach: float, x: np.ndarray, rim: np.ndarray, far: float, long: np.ndarray) -> np.ndarray:
    """What is drawn on the skin under an eye — the strokes of a fur, freckles — as a tile to multiply the colour of a lid by: a lid of one colour lies
    on a fur like a patch. The skin is turned over the rim, so the strokes go on from it. Over the eye there are lashes and folds, and those are no
    drawing of a skin. ``far`` — how far down it is looked at, ``long`` — how long the lid is over every ``x``."""
    import cv2

    order, first, room = np.argsort(x), 0.12 * far, 0.88 * far
    s = np.linspace(0, 1, TILE)[:, None] * np.interp(np.linspace(x.min(), x.max(), TILE), x[order], long[order])[:: 1 if x[-1] > x[0] else -1]
    seen, got = _beside(face, middle, reach, x, rim, np.abs((s % (2 * room)) - room) - room - first)
    if not seen.any():
        return np.ones((TILE, TILE, 3))
    soft = lambda q: cv2.GaussianBlur(q, (0, 0), 0.05 * TILE, borderType=cv2.BORDER_REPLICATE)
    usual = np.median(got[seen], 0)
    mine = (seen & (np.abs(np.log((got + 0.03) / (usual + 0.03))).max(2) < 0.5)).astype(float)                # not the rim, the nose or a lock of hair
    share = soft(mine)[..., None]
    calm = (soft(got * mine[..., None]) + 0.05 * usual) / (share + 0.05)
    lines = np.clip(np.where(mine[..., None] > 0, got / np.maximum(calm, 0.03) - 1, 0), -0.12, 0.12) * step(share, 0.5, 0.95)
    # what stands out of the rest is no drawing of the skin either: a plaster or a scar on the cheek does not go over to the lid
    busy = soft(np.abs(lines).mean(2))
    most = max(2.2 * float(np.median(busy)), 0.016)
    return 1 + lines * (1 - soft(cv2.dilate(step(busy, 0.8 * most, 1.2 * most), np.ones((TILE // 5,) * 2))))[..., None]


def mouth(face: Face, extra: Extra, rim: np.ndarray, up: Dict[str, np.ndarray], low: Dict[str, np.ndarray], deep: float, teeth: bool) -> None:
    """What is behind the lips. ``rim`` — the points of the cut from the right corner to the left, ``up`` and ``low`` — how its two lips move."""
    n, w = 21, face.w
    u = np.linspace(-1, 1, n)
    order = np.argsort(rim[:, 0])
    own = face.across(rim[order, 0])
    along = lambda v: np.stack([np.interp(u, own, v[order, i]) for i in range(3)], 1)
    line = along(rim)
    ends = np.maximum(0, 1 - u * u) ** 0.5
    names = [k for k in up if np.abs(up[k]).max() > 0 or np.abs(low[k]).max() > 0]
    ups, lows = {k: along(up[k]) for k in names}, {k: along(low[k]) for k in names}
    drop = {k: lows[k][n // 2] for k in ("jawOpen", "jawForward", "jawLeft", "jawRight")}

    def ring(narrow: float, lift: float, back: float) -> np.ndarray:
        at = line.copy()
        at[:, 0] = face.xm + (line[:, 0] - face.xm) * narrow
        at[:, 1] += lift * w * (0.25 + 0.75 * ends)
        at[:, 2] = line[:, 2] * (1 - min(1, back)) + (line[n // 2, 2] * 0.5 + line[:, 2] * 0.5) * min(1, back) - back * deep
        return at

    # the cavity: from the upper lip back, down and forward to the lower one
    rows = [ring(1.0, 0.02, 0.015), ring(0.98, 0.10, 0.25), ring(0.8, 0.13, 0.7), ring(0.55, 0.05, 1.0), ring(0.55, -0.05, 1.0), ring(0.8, -0.13, 0.7), ring(0.98, -0.10, 0.25), ring(1.0, -0.02, 0.015)]
    how = [(1, 0, 0), (0.7, 0, 0), (0.15, 0, 0), (0, 0, 0.1), (0, 0, 0.3), (0, 0.15, 0.6), (0, 0.6, 0.4), (0, 1, 0)]     # with the upper lip, the lower one, the jaw
    at = np.concatenate(rows)
    goes = {k: np.concatenate([a * ups[k] + b * lows[k] + (c * drop[k] * ends[:, None] if k in drop else 0) for a, b, c in how]) for k in names}
    middle = np.array([face.xm, line[n // 2, 1], line[n // 2, 2] - 0.4 * deep])
    normal = middle - at
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    v = np.repeat([0.05, 0.3, 0.65, 0.95, 0.95, 0.65, 0.3, 0.05], n)
    extra.put(at, sheet(len(rows), n), tile("mouth", np.tile((u + 1) / 2, len(rows)), v), normal, goes)
    if teeth:
        k = 15
        q = np.linspace(-0.74, 0.74, k)
        place = lambda i: np.interp(q, u, line[:, i])
        for upper in (True, False) if w > 0.55 * face.e else (True,):   # a small mouth has only the upper ones
            back = (0.085 if upper else 0.11) * w
            z = place(2) - back - 0.10 * w * q ** 2
            tops, bottoms = ((0.10, -0.075) if upper else (0.02, -0.12))
            row = [np.stack([place(0), place(1) + y * w * (1 - 0.35 * q ** 2), z - shift * w], 1) for y, shift in ((tops, 0.02), (bottoms if upper else (tops + bottoms) / 2, 0.0), (bottoms, 0.03))]
            points = np.concatenate(row)
            # the lower teeth go with the lip before them, or at the corners they would come out through the chin
            rigid = {} if upper else {name: np.tile(np.stack([np.interp(q, u, d[:, i]) for i in range(3)], 1), (3, 1)) * (0.6 if name == "mouthClose" else 1) for name, d in lows.items() if name in drop or name == "mouthClose"}
            # what is not of the jaw moves the teeth half as far as the lip before them: they do not come out through it
            rigid.update({name: np.broadcast_to(0.5 * d[n // 2], points.shape).copy() for name, d in (ups if upper else lows).items() if name.startswith(("mouthSmile", "mouthFrown", "mouthLeft", "mouthRight", "mouthStretch", "mouthDimple"))})
            extra.put(points, sheet(3, k), tile("teeth", np.tile((q / 0.74 + 1) / 2, 3), np.repeat([0.0, 0.8, 1.0] if upper else [0.9, 0.5, 0.0], k)), np.tile([[0.0, 0.0, 1.0]], (len(points), 1)), rigid)
    # the tongue: a flat drop that lies on the floor of the mouth
    r, c = 9, 11
    v, t = np.meshgrid(np.linspace(0, 1, r), np.linspace(0, np.pi, c), indexing="ij")
    wide = 0.3 * w * np.sin(np.clip(0.16 + 0.84 * (1 - v), 0, 1) * np.pi / 2) ** 0.7 * np.where(v > 0.85, np.sqrt(np.maximum(0, 1 - ((v - 0.85) / 0.15) ** 2)) * 0.999 + 0.001, 1)
    long = min(0.62 * w, 0.8 * deep)
    floor, front = line[n // 2, 1] - 0.075 * w, line[n // 2, 2] - 0.2 * w
    at = np.stack([face.xm + wide * np.cos(t), floor + 0.055 * w * np.sin(t) * (1 - 0.5 * v), front - long * (1 - v)], 2).reshape(-1, 3)
    normal = np.stack([np.cos(t) * 0.5, np.sin(t) + 0.2, np.full_like(t, 0.35) * v], 2).reshape(-1, 3)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    goes = {name: np.broadcast_to(d, at.shape) * (0.35 + 0.65 * v.reshape(-1, 1)) for name, d in drop.items()}
    out = v.ravel() ** 1.5
    goes["tongueOut"] = np.stack([np.zeros(len(at)), (0.05 * step(out, 0, 0.5) - 0.16 * step(out, 0.45, 1)) * w, 0.62 * w * out], 1)
    extra.put(at, sheet(r, c, flip=True), tile("tongue", np.tile(np.linspace(0, 1, c), r), v.ravel()), normal, goes)


def painted(skins: Dict[str, np.ndarray], dim: float = 1.0) -> bytes:
    """The little picture of what was built, as a PNG. ``skins`` — the colours as they are seen, ``dim`` — what the material multiplies them by."""
    import cv2

    skins = {k: v / dim if not k.startswith("lash") else np.append(v[:3] / dim, v[3]) for k, v in skins.items()}

    v, u = np.meshgrid(np.linspace(0, 1, TILE), np.linspace(0, 1, TILE), indexing="ij")
    tiles = []
    for name in TILES:
        if name.startswith("lid"):
            lash, u_edge = skins[f"lash_{name[-1]}"], 0.35 + 0.65 * np.sqrt(np.clip(1 - (2 * u - 1) ** 2, 0, 1))      # thinner to the corners
            there = step(v, 1 - lash[3] * u_edge - 0.03, 1 - lash[3] * u_edge + 0.02)[..., None]
            shade = 1 - 0.10 * v - 0.16 * bell((v - 0.07) / 0.06)          # the fold above, the lashes below
            picture = skins[name] * shade[..., None] * (1 - there) + lash[:3] * there
        elif name.startswith("low"):
            picture = skins[name] * (1 - 0.06 * v - 0.4 * step(v, 0.93, 0.98))[..., None]
        elif name == "mouth":
            deep = (1 - v)[..., None] ** 1.2
            picture = deep * np.array([0.50, 0.17, 0.17]) + (1 - deep) * np.array([0.10, 0.02, 0.03])
        elif name == "teeth":
            gap = np.abs((u * 8) % 1 - 0.5) * 2
            picture = np.array([0.95, 0.93, 0.88]) * (1 - 0.30 * step(gap, 0.86, 1.0) - 0.10 * (1 - v))[..., None]
            gum = (1 - step(v, 0.10, 0.2))[..., None]
            picture = picture * (1 - gum) + gum * np.array([0.80, 0.40, 0.42])
        else:
            crease = bell((u - 0.5) / 0.05) * step(v, 0.05, 0.3) * (1 - step(v, 0.8, 0.97))
            picture = np.array([0.86, 0.42, 0.45]) * (0.75 + 0.25 * v - 0.18 * crease)[..., None]
        tiles.append(np.clip(picture, 0, 1))
    return cv2.imencode(".png", (np.concatenate(tiles, 1)[..., ::-1] * 255).round().astype(np.uint8))[1].tobytes()


# ---------- the whole ----------

class Normals:
    """Smooth normals of a surface in any state of it: points that lie on one place at rest shade as one, the two lips apart."""

    def __init__(self, at: np.ndarray, faces: np.ndarray, lip: np.ndarray, size: float) -> None:
        from scipy import sparse

        keys = np.round(at / (size * 1e-5)).astype(np.int64)
        apart = np.column_stack([keys, lip.astype(np.int64)])
        self.place = np.unique(apart, axis=0, return_inverse=True)[1].ravel()
        self.shut = np.unique(keys, axis=0, return_inverse=True)[1].ravel()
        self.faces = faces
        rows, column = faces.ravel(), np.repeat(np.arange(len(faces)), 3)
        self.sum = sparse.csr_matrix((np.ones(len(rows)), (self.place[rows], column)), (int(self.place.max()) + 1, len(faces)))
        self.whole = sparse.csr_matrix((np.ones(len(rows)), (self.shut[rows], column)), (int(self.shut.max()) + 1, len(faces)))

    def at(self, points: np.ndarray, shut: bool = False) -> np.ndarray:
        a, b, c = (points[self.faces[:, i]] for i in range(3))
        n = (self.whole if shut else self.sum) @ np.cross(b - a, c - a)
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
        return n[self.shut if shut else self.place]


@dataclass
class Made:
    body: Body
    face: Face
    chosen: Dict[str, Any]
    lips: Dict[int, np.ndarray]                   # part → which lip its points are of
    shapes: Dict[int, Dict[str, np.ndarray]]      # part → name → moves in the frame
    extra: Extra
    skins: Dict[str, np.ndarray]
    added: int
    notes: List[str]

    @property
    def holder(self) -> int:
        """The part that moves most: what is built goes into its mesh and takes the light the way it does."""
        return max(self.shapes, key=lambda i: sum(float(np.linalg.norm(d, axis=1).sum()) for d in self.shapes[i].values()))

    @property
    def dim(self) -> float:
        """How much the material of the skin darkens its picture. What is built is darkened as much, so it is painted that much lighter."""
        own, factor, _ = bodies.picture(self.body, self.body.parts[self.holder].material)
        return float(np.clip(factor.max(), 1 / 255, 1)) if own is not None else 1.0


def close_view(body: Body, points: Dict[str, Tuple[float, float]], n: int = 640) -> View:
    """The face itself, large: its heights and colours are read off this picture."""
    l, r = marks.middle(points, "l"), marks.middle(points, "r")
    e = float(np.linalg.norm(l - r))
    x, y, half = (l[0] + r[0]) / 2, (l[1] + r[1]) / 2 - 0.35 * e, 1.75 * e
    return bodies.front(body, n, (x - half, y - half, x + half, y + half))


def make(body: Body, chosen: Dict[str, Any], power: float = 1.0, cut: bool = True, teeth: bool = True, stands_open: Any = None, told: Callable[[float, str], None] = lambda _part, _words: None) -> Made:
    if not any((p.head > bodies.MINE).any() for p in body.parts):
        raise ValueError("Не видно, где голова: лицо делается, когда у модели есть скелет с костью головы")
    points, frame, notes = chosen["points"], body.frame, []
    told(0.3, "Смотрю на лицо крупно")
    face = Face(close_view(body, points), points, power, stands_open)
    told(0.4, "Делаю сетку лица подробнее")
    lips, shapes, added, rims = {}, {}, 0, []
    for i, part in enumerate(body.parts):
        f = part.at @ frame.T
        near = (part.head > bodies.MINE) & (np.abs(f[:, 0] - face.xm) < 1.7 * face.e) & (f[:, 1] > face.p["chin"][1] - 0.6 * face.e)
        if not near.any():
            continue
        added += finer(part, frame, face, MOST - added)
        f = part.at @ frame.T
        lip, pairs = np.where(f[:, 1] - face.line(f[:, 0]) >= 0, 1.0, -1.0), np.zeros((0, 2), int)
        if cut and not face.open:
            lip, pairs = part_lips(part, frame, face)
        lips[i] = lip
        shapes[i] = moves(face, part.at @ frame.T, lip, part.head)
        if len(pairs):
            rims.append((i, pairs))
    if not shapes:
        raise ValueError("У головы нет поверхности спереди: проверьте, туда ли смотрит модель")
    told(0.6, "Строю веки, рот, зубы и язык")
    extra = Extra()
    skins = lids(face, extra)
    if rims:
        at = np.concatenate([(body.parts[i].at @ frame.T)[p[:, 0]] for i, p in rims])
        up, low = ({k: np.concatenate([shapes[i][k][p[:, side]] for i, p in rims]) for k in SHAPES} for side in (0, 1))
        whole = np.concatenate([(p.at @ frame.T)[p.head > bodies.MINE] for p in body.parts])
        beside = whole[(np.abs(whole[:, 0] - face.xm) < 0.4 * face.w) & (np.abs(whole[:, 1] - face.p["mouth_mid"][1]) < 0.4 * face.w)]
        thick = face.zm - float(beside[:, 2].min()) if len(beside) else face.w
        mouth(face, extra, at, up, low, float(np.clip(0.55 * thick, 0.25 * face.w, 0.9 * face.w)), teeth)
    elif face.open:
        notes.append("Рот у модели уже открыт: прорезь, зубы и язык не добавлены, язык сам не двигается")
    elif cut:
        notes.append("Прорезь рта не получилась: поставьте точки рта на его линию")
    return Made(body, face, chosen, lips, shapes, extra, skins, added, notes)


def mixed(made: Made, strengths: Dict[str, float]) -> Tuple[List[np.ndarray], np.ndarray]:
    """The places of all points with these shapes on: of every part, and of what was built."""
    frame = made.body.frame
    parts = []
    for i, p in enumerate(made.body.parts):
        d = sum((v * made.shapes[i][k] for k, v in strengths.items()), np.zeros((len(p.at), 3))) if i in made.shapes else 0
        parts.append(p.at + d @ frame if i in made.shapes else p.at)
    built = np.concatenate(made.extra.at) + sum((v * made.extra.moved(k) for k, v in strengths.items()), np.zeros((made.extra.many, 3)))
    return parts, built


def judged(made: Made) -> List[Dict[str, Any]]:
    """Every shape by itself: how far it goes, whether the skin turns inside out, whether the other half of the face stays."""
    face, out = made.face, []
    fronts = {}
    for i in made.shapes:
        p = made.body.parts[i]
        f = p.at @ made.body.frame.T
        normal = np.cross(f[p.faces[:, 1]] - f[p.faces[:, 0]], f[p.faces[:, 2]] - f[p.faces[:, 0]])
        fronts[i] = (f, normal, np.linalg.norm(normal, axis=1))
    for name in SHAPES:
        most, turned, moved, across, whole = 0.0, 0.0, 0.0, 0.0, 1e-12
        for i, by in made.shapes.items():
            d, p, (f, was, area) = by[name], made.body.parts[i], fronts[i]
            size = np.linalg.norm(d, axis=1)
            most = max(most, float(size.max()))
            hit = (size[p.faces] > 0.004 * face.e).any(1)
            if hit.any():
                q = f + d
                t = p.faces[hit]
                now = np.cross(q[t[:, 1]] - q[t[:, 0]], q[t[:, 2]] - q[t[:, 0]])
                bad = ((now * was[hit]).sum(1) < 0) & (area[hit] > 1e-6 * face.e ** 2)
                turned, moved = turned + float(area[hit][bad].sum()), moved + float(area[hit].sum())
            if name.endswith(SIDES) and name not in ("jawLeft", "jawRight", "mouthLeft", "mouthRight"):
                sign = 1 if name.endswith("Left") else -1
                there = sign * (f[:, 0] - face.xm) < -0.25 * face.w
                across, whole = across + float(size[there].sum()), whole + float(size.sum())
        built = np.linalg.norm(made.extra.moved(name), axis=1)
        most = max(most, float(built.max()) if len(built) else 0.0)
        share = turned / moved if moved else 0.0
        notes = [*(["не двигает ничего"] if most < STILL * face.e else []), *([f"кожа выворачивается: {share:.0%}"] if share > 0.03 else []), *([f"задевает другую половину: {across / whole:.0%}"] if across / whole > 0.06 else [])]
        out.append({"id": name, "far": round(most / face.e, 3), "turned": round(share, 4), "state": "warn" if notes else "ok", "note": ", ".join(notes)})
    return out


# ---------- the proof and the file ----------

def proof(made: Made, n: int = 320) -> np.ndarray:
    """The face in its extremes (``PROOF``), eight in a row: rows of RGB."""
    import cv2

    body, face, extra = made.body, made.face, made.extra
    own = cv2.imdecode(np.frombuffer(painted(made.skins, made.dim), np.uint8), cv2.IMREAD_COLOR)[..., ::-1].astype(np.float32) / 255
    # from the brows to the chin and a little more: on an animal with close eyes and a long body half of the picture would be the chest
    top, low = max(face.p[f"brow_{s}_{k}"][1] for s in "lr" for k in ("in", "mid", "out")), face.p["chin"][1]
    half = max((top - low) / 2, *(abs(face.p[f"eye_{s}_out"][0] - face.xm) for s in "lr")) + 0.3 * face.e
    x, y = face.xm, (top + low) / 2
    box = (x - half, y - half, x + half, y + half)
    near = []
    for p in body.parts:
        f = p.at @ body.frame.T
        close = (np.abs(f[:, 0] - x) < 1.3 * half) & (np.abs(f[:, 1] - y) < 1.3 * half) & (f[:, 2] > face.zm - 2.2 * face.e)
        near.append(p.faces[close[p.faces].any(1)])
    cells = []
    for _, _, strengths in PROOF:
        parts, built = mixed(made, strengths)
        bare = [Part(p.node, p.mesh, p.prim, at, faces, p.turn, p.head, p.rows, [], p.material) for p, at, faces in zip(body.parts, parts, near)]
        bare.append(Part(0, 0, 0, built @ body.frame, np.concatenate(extra.faces), extra_turn, np.ones(extra.many), {"TEXCOORD_0": np.concatenate(extra.uv)}, [], -1))
        cells.append(bodies.front(Body(body.doc, body.binary, bare, body.front, body.head, body.frame, {**body.pictures, -1: (own, np.full(3, made.dim), 0)}), n, box).lit)
    return np.concatenate([np.concatenate(cells[i:i + 8], 1) for i in range(0, len(cells), 8)], 0)


extra_turn = np.zeros((1, 3, 3))


def save(made: Made, path: Path) -> Dict[str, int]:
    """The model with its new face. Shapes it had before stay the way the master made them: a new one is not put in the place of its own."""
    body, frame = made.body, made.body.frame
    out = Out(body.doc, body.binary)
    doc, size = out.doc, max(float(np.ptp(np.concatenate([p.at for p in body.parts]), axis=0).max()), 1e-9)
    holder, kept = made.holder, 0
    for number in sorted({body.parts[i].mesh for i in made.shapes}):
        mesh = doc["meshes"][number]
        had = max((len(p.get("targets") or []) for p in mesh["primitives"]), default=0)
        names = list((mesh.get("extras") or {}).get("targetNames") or [])
        names = (names + [f"shape_{k}" for k in range(len(names), had)])[:had]
        new = [n for n in SHAPES if n not in names]
        kept = max(kept, len(SHAPES) - len(new))
        for i, part in enumerate(body.parts):
            if part.mesh != number:
                continue
            prim = mesh["primitives"][part.prim]
            if i not in made.shapes:
                zero = out.put(np.zeros((len(part.at), 3), "<f4"), "VEC3", bounds=True)
                prim["targets"] = [*(prim.get("targets") or []), *({"POSITION": zero} for _ in new)]
                continue
            attrs = {}
            for name, rows in part.rows.items():
                if name.startswith("JOINTS_"):
                    attrs[name] = out.put(rows.astype("<u2" if rows.max() > 255 else "u1"), "VEC4")
                else:
                    attrs[name] = out.put(rows.astype("<f4"), {1: "SCALAR", 2: "VEC2", 3: "VEC3", 4: "VEC4"}[rows.shape[1]], bounds=name == "POSITION")
            shade = Normals(part.at, part.faces, made.lips[i], size)
            calm = shade.at(part.at, shut=True)
            if "NORMAL" not in part.rows:
                attrs["NORMAL"] = out.put(_unit(np.einsum("nji,nj->ni", np.linalg.inv(part.turn), calm)).astype("<f4"), "VEC3")
            prim["attributes"] = attrs
            prim["indices"] = out.put(part.faces.ravel().astype("<u4" if len(part.at) > 65535 else "<u2"), "SCALAR", target=34963)
            targets = [{name: out.few(d) for name, d in t.items()} for t in part.targets] or [{"POSITION": out.few(np.zeros((len(part.at), 3)))} for _ in range(had)]
            back = np.linalg.inv(part.turn).transpose(0, 2, 1)              # a normal goes back with the inverse transpose of the way of a place
            for name in new:
                d = made.shapes[i][name]
                d = np.where(np.linalg.norm(d, axis=1, keepdims=True) > STILL * made.face.e, d, 0) @ frame
                one = {"POSITION": out.few(np.einsum("nij,nj->ni", part.turn, d))}
                if np.abs(d).max() > 0:
                    turn = shade.at(part.at + d) - shade.at(part.at)
                    one["NORMAL"] = out.few(np.einsum("nij,nj->ni", back, np.where(np.linalg.norm(turn, axis=1, keepdims=True) > 0.01, turn, 0)))
                else:
                    one["NORMAL"] = out.few(np.zeros((len(part.at), 3)))
                targets.append(one)
            prim["targets"] = targets
        if number == body.parts[holder].mesh:
            _build(made, out, body.parts[holder], had, new)
        mesh["extras"] = {**(mesh.get("extras") or {}), "targetNames": [*names, *new]}
        mesh["weights"] = [*(mesh.get("weights") or [0.0] * had), *([0.0] * len(new))]
        out.longer(number, had, len(new))
    out.write(path)
    return {"kept": kept, "triangles": int(sum(len(p.faces) for p in body.parts) + sum(len(f) for f in made.extra.faces))}


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


def _build(made: Made, out: Out, holder: Part, had: int, names: List[str]) -> None:
    """The eyelids and the mouth as one more primitive of the mesh of the face, led by the bone of the head."""
    from ..motion_studio import glb_utils

    body, extra, doc, frame = made.body, made.extra, out.doc, made.body.frame
    node, world = doc["nodes"][holder.node], glb_utils._compute_world_matrices(body.doc)
    attrs: Dict[str, int] = {}
    if "skin" in node:
        skin = doc["skins"][node["skin"]]
        k = skin["joints"].index(body.head)
        bind = glb_utils.read_accessor(body.doc, body.binary, skin["inverseBindMatrices"]).astype(float).reshape(-1, 4, 4).transpose(0, 2, 1)[k] if "inverseBindMatrices" in skin else np.eye(4)
        m = world[body.head] @ bind
        lead = np.zeros((extra.many, 4))
        lead[:, 0] = k
        attrs["JOINTS_0"] = out.put(lead.astype("<u2" if k > 255 else "u1"), "VEC4")
        lead[:, 0] = 1
        attrs["WEIGHTS_0"] = out.put(lead.astype("<f4"), "VEC4")
    else:
        m = world[holder.node]
    back = np.linalg.inv(m)
    at = np.concatenate(extra.at) @ frame
    attrs["POSITION"] = out.put((at @ back[:3, :3].T + back[:3, 3]).astype("<f4"), "VEC3", bounds=True)
    attrs["NORMAL"] = out.put(_unit(np.concatenate(extra.normal) @ frame @ m[:3, :3]).astype("<f4"), "VEC3")
    attrs["TEXCOORD_0"] = out.put(np.concatenate(extra.uv).astype("<f4"), "VEC2")
    zero = out.put(np.zeros((extra.many, 3), "<f4"), "VEC3", bounds=True)
    targets = [{"POSITION": zero} for _ in range(had)] + [{"POSITION": out.few(extra.moved(n) @ frame @ back[:3, :3].T), "NORMAL": zero} for n in names]
    if had:
        targets = [{"POSITION": t["POSITION"], "NORMAL": zero} for t in targets]
    faces = np.concatenate(extra.faces)
    doc["meshes"][holder.mesh]["primitives"].append({"attributes": attrs, "indices": out.put(faces.ravel().astype("<u2"), "SCALAR", target=34963), "targets": targets, "material": _paint(doc, out, holder.material, painted(made.skins, made.dim), made.dim)})


def _paint(doc: Dict[str, Any], out: Out, like: Any, png: bytes, dim: float) -> int:
    """The material of what was built: it takes the light the way the skin does."""
    own = (doc.get("materials") or [{}])[like] if like is not None else {}
    doc.setdefault("images", []).append({"name": "face_parts", "mimeType": "image/png", "bufferView": out.view(png)})
    doc.setdefault("samplers", []).append({"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071})
    doc.setdefault("textures", []).append({"source": len(doc["images"]) - 1, "sampler": len(doc["samplers"]) - 1})
    tex = {"index": len(doc["textures"]) - 1}
    pbr = own.get("pbrMetallicRoughness") or {}
    new: Dict[str, Any] = {"name": "face_parts", "doubleSided": True, "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 0.6}}
    if own.get("emissiveTexture") and "baseColorTexture" not in pbr:                                       # the skin shines by itself
        new.update({"emissiveTexture": tex, "emissiveFactor": [dim] * 3})
        new["pbrMetallicRoughness"]["baseColorFactor"] = pbr.get("baseColorFactor", [0, 0, 0, 1])
    else:
        new["pbrMetallicRoughness"].update({"baseColorTexture": tex, **({"baseColorFactor": [dim] * 3 + [1.0]} if dim < 1 else {})})
    light = {k: v for k, v in (own.get("extensions") or {}).items() if k in ("KHR_materials_unlit", "KHR_materials_emissive_strength")}
    if light:
        new["extensions"] = light
    doc.setdefault("materials", []).append(new)
    return len(doc["materials"]) - 1
