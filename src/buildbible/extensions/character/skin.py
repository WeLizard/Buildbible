"""A model as one skin that can be cut (V-143): all its parts in one list of points, its level sections, the pieces it is of."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

import numpy as np

from . import body as bodies


def step(x: Any) -> Any:
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


@dataclass
class Skin:
    """All the parts of a model as one list of points. A point made by a cut lies between two points of the file: ``one``, ``two``, ``share``."""
    body: bodies.Body
    at: np.ndarray
    one: np.ndarray
    two: np.ndarray
    share: np.ndarray
    faces: np.ndarray
    part: np.ndarray            # whose the triangle is
    same: np.ndarray            # points in one place have one number
    first: List[int] = field(default_factory=list)      # where the points of each part begin

    @classmethod
    def of(cls, body: bodies.Body) -> "Skin":
        at = np.concatenate([p.at for p in body.parts])
        first = np.cumsum([0, *(len(p.at) for p in body.parts)]).tolist()
        faces = np.concatenate([p.faces + n for p, n in zip(body.parts, first)])
        part = np.repeat(np.arange(len(body.parts)), [len(p.faces) for p in body.parts])
        size = float(np.ptp(at, axis=0).max()) or 1.0
        same = np.unique(np.round((at - at.min(0)) / (size * 1e-5)).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)
        n = np.arange(len(at))
        return cls(body, at, n, n.copy(), np.zeros(len(at)), faces, part, same, first)


@dataclass
class Ring:
    """What a level plane cuts out of a skin, one closed line of it. ``edges``: pairs of points the line goes between."""
    height: float
    faces: np.ndarray           # the triangles it goes through
    at: np.ndarray              # x, z of its points
    centre: np.ndarray
    area: float
    hole: float                 # the widest angle without a point

    def radius(self, angle: np.ndarray, centre: Optional[np.ndarray] = None) -> np.ndarray:
        """How far its line is from the centre in these directions."""
        way = self.at - (self.centre if centre is None else centre)
        a, r = np.arctan2(way[:, 1], way[:, 0]), np.linalg.norm(way, axis=1)
        order = np.argsort(a)
        return np.interp(angle, a[order], r[order], period=2 * np.pi)


def rings(s: Skin, height: float) -> List[Ring]:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    y = s.at[s.faces, 1] - height
    above = y > 0
    through = np.flatnonzero(above.any(1) & ~above.all(1))
    if not len(through):
        return []
    f, a = s.faces[through], above[through]
    ends, spots = [], []
    for i in range(3):
        j = (i + 1) % 3
        cut = a[:, i] != a[:, j]
        one, two = f[:, i], f[:, j]
        t = np.where(cut, (height - s.at[one, 1]) / np.where(cut, s.at[two, 1] - s.at[one, 1], 1), 0)[:, None]
        low, high = np.minimum(s.same[one], s.same[two]), np.maximum(s.same[one], s.same[two])
        ends.append(np.where(cut, low.astype(np.int64) * (int(s.same.max()) + 1) + high, -1))
        spots.append(s.at[one] * (1 - t) + s.at[two] * t)
    keys, place = np.stack(ends, 1), np.stack(spots, 1)
    known, number = np.unique(keys, return_inverse=True)
    number = number.reshape(keys.shape)
    pair = np.array([[c for c in range(3) if row[c] >= 0] for row in keys])
    rows = np.arange(len(keys))
    p, q = number[rows, pair[:, 0]], number[rows, pair[:, 1]]
    spot = np.zeros((len(known), 3))
    spot[number.ravel()] = place.reshape(-1, 3)
    label = connected_components(coo_matrix((np.ones(len(p)), (p, q)), shape=(len(known),) * 2), directed=False)[1]
    out = []
    for k in np.unique(label[p]):
        mine = np.unique(np.concatenate([p[label[p] == k], q[label[p] == k]]))
        at = spot[mine][:, [0, 2]]
        if len(at) < 6:
            continue
        centre = (at.min(0) + at.max(0)) / 2
        way = at - centre
        angle = np.sort(np.arctan2(way[:, 1], way[:, 0]))
        hole = float(np.diff(np.append(angle, angle[0] + 2 * np.pi)).max())
        ring = Ring(height, through[label[p] == k], at, centre, 0.0, hole)
        turn = np.linspace(-np.pi, np.pi, 73)[:-1]
        ring.area = float((ring.radius(turn) ** 2).mean() * np.pi)
        out.append(ring)
    return out


def outer(s: Skin, ring: Ring) -> bool:
    """Whether the skin round the ring looks away from its middle. Inside a mouth or an eye socket it looks in."""
    v = s.at[s.faces[ring.faces]]
    way = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])[:, [0, 2]]
    return float((way * (v.mean(1)[:, [0, 2]] - ring.centre)).sum()) > 0


def parts(s: Skin, ring: Ring, down: float) -> bool:
    """Whether a cut along the ring takes a head off: a good part of what is higher goes with it (hair may be a piece of its own), and most of what
    is lower than ``down`` does not. The bottom of a mouth takes the whole body off, a tongue nothing."""
    cut, mark, _, _ = sever(s, ring)
    whose, v = pieces(cut), cut.at[cut.faces]
    middle, size = v[..., 1].mean(1), np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1)
    up, down_there = set(whose[mark > 0]), set(whose[mark < 0])
    go, low, high = np.isin(whose, list(up - down_there)), middle < down, middle > ring.height
    if up & down_there:         # held together somewhere else, by hair or by the clothes
        go |= np.isin(whose, list(up & down_there)) & high
    return bool(size[go & low].sum() <= 0.5 * size[low].sum() and size[go & high].sum() > 0.1 * size[high].sum())


def sever(s: Skin, ring: Ring) -> Tuple[Skin, np.ndarray, np.ndarray, np.ndarray]:
    """The triangles of the ring are cut in two along it. Returns the skin, which triangles are over the cut and which are under it (for every
    triangle: +1, −1, or 0 when it was not touched), and the new points of the upper and of the lower edge."""
    f = s.faces[ring.faces]
    over = s.at[f, 1] > ring.height
    lone = np.where(over.sum(1) == 1, over.argmax(1), (~over).argmax(1))        # the corner that is alone on its side
    rows = np.arange(len(f))
    a, b, c = f[rows, lone], f[rows, (lone + 1) % 3], f[rows, (lone + 2) % 3]
    alone = over[rows, lone]
    n, m = len(s.at), len(f)
    tb, tc = ((ring.height - s.at[a, 1]) / (s.at[x, 1] - s.at[a, 1]) for x in (b, c))
    one, two, share = np.concatenate([a, a]), np.concatenate([b, c]), np.concatenate([tb, tc])
    at = s.at[one] * (1 - share[:, None]) + s.at[two] * share[:, None]
    # the same places twice: for the piece of the lone corner and for the rest, so that nothing holds them together any more
    top = int(s.same.max()) + 1
    key = np.unique(np.sort(np.stack([s.same[one], s.same[two]], 1), 1), axis=0, return_inverse=True)[1].reshape(-1)
    up = np.concatenate([alone, alone])
    same = [top + key + np.where(side, 0, key.max() + 1) for side in (up, ~up)]
    lone_b, lone_c, rest_b, rest_c = (n + k * m + rows for k in range(4))
    faces = np.concatenate([np.delete(s.faces, ring.faces, 0), np.stack([a, lone_b, lone_c], 1), np.stack([rest_b, b, c], 1), np.stack([rest_b, c, rest_c], 1)])
    part = np.concatenate([np.delete(s.part, ring.faces), *[s.part[ring.faces]] * 3])
    side = np.where(alone, 1, -1)
    mark = np.concatenate([np.zeros(len(s.faces) - m, int), side, -side, -side])
    new = Skin(s.body, np.concatenate([s.at, at, at]), np.concatenate([s.one, one, one]), np.concatenate([s.two, two, two]),
               np.concatenate([s.share, share, share]), faces, part, np.concatenate([s.same, *same]), s.first)
    ids = np.arange(n, n + 4 * m)
    upper = np.concatenate([up, ~up])
    return new, mark, ids[upper], ids[~upper]


def pieces(s: Skin) -> np.ndarray:
    """Which connected piece every triangle is of."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    f = s.same[s.faces]
    size = int(s.same.max()) + 1
    label = connected_components(coo_matrix((np.ones(2 * len(f)), (np.concatenate([f[:, 0], f[:, 1]]), np.concatenate([f[:, 1], f[:, 2]]))), shape=(size, size)), directed=False)[1]
    return label[f[:, 0]]


def without(s: Skin, keep: np.ndarray) -> Skin:
    return Skin(s.body, s.at, s.one, s.two, s.share, s.faces[keep], s.part[keep], s.same, s.first)


def colour(s: Skin, points: np.ndarray) -> np.ndarray:
    """The colour of the skin at these points."""
    whose, out = np.searchsorted(s.first, s.one[points], "right") - 1, np.ones((len(points), 3))
    for k in np.unique(whose):
        p, mine = s.body.parts[k], whose == k
        tex, factor, which = bodies.picture(s.body, p.material)
        uv = p.rows.get(f"TEXCOORD_{which}")
        if tex is not None and uv is not None:
            i, j, t = s.one[points[mine]] - s.first[k], s.two[points[mine]] - s.first[k], s.share[points[mine], None]
            out[mine] = bodies.coloured(tex, uv[i] * (1 - t) + uv[j] * t) * factor
        else:
            out[mine] = factor
    return out


def rows_of(s: Skin, part: int, points: np.ndarray, name: str) -> Optional[np.ndarray]:
    rows = s.body.parts[part].rows.get(name)
    if rows is None:
        return None
    i, j, t = s.one[points] - s.first[part], s.two[points] - s.first[part], s.share[points, None]
    return rows[i] * (1 - t) + rows[j] * t
