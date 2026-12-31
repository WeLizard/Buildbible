"""The head a body was made with is told from its clothes and from what it holds, and taken off (V-143).

Where the neck is seen it is enough to cut across it. A collar, a scarf or fur hides it, and the new head is never quite of the shape of the old
one: its chin or nose would stick out of the new face. So the body is cut there as a person would do it, along the fold and the change of colour
between the head and the clothes, with the new head telling only about where to look."""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

from .skin import Ring, Skin, colour, pieces, rings, without


def held(b: Skin, level: float, high: float) -> np.ndarray:
    """The triangles over this height that are not of the head: a staff or a hand held up stands beside it and comes from far below, without a
    break and well up (the tip of a lock or of a whisker does not). The head is the largest of what is there. Hair made apart may be larger than the face under it, and that one is to the front of it and as broad on both sides."""
    v = b.at[b.faces]
    centre, area = v.mean(1), np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1)
    out, there = np.zeros(len(b.faces), bool), np.flatnonzero(centre[:, 1] > level)
    if not len(there):
        return out
    part, whose = pieces(without(b, there)), pieces(b)
    head = there[part == np.bincount(part, area[there]).argmax()]
    middle, wide = np.median(centre[head][:, [0, 2]], axis=0), float(np.ptp(v[head][..., 0]))
    for k in np.unique(part):
        mine = there[part == k]
        left, right = v[mine][..., 0].min() - middle[0], v[mine][..., 0].max() - middle[0]
        face = left < -0.2 * wide and right > 0.2 * wide and np.median(centre[mine, 2]) > middle[1]
        beside = not face and np.linalg.norm(np.median(centre[mine][:, [0, 2]], axis=0) - middle) > 0.4 * wide
        rises = v[mine][..., 1].min() < level + 0.05 * high and v[mine][..., 1].max() > level + 0.15 * high
        out[mine] = beside and rises and centre[np.isin(whose, whose[mine]), 1].min() < level - high
    return out


def under(b: Skin, h: Skin, high: float, on: float = 0.045) -> np.ndarray:
    """The triangles of the body that lie on the new head or inside of it. Inside is under its outermost skin, seen from the middle: ears and a
    hat are only where they are, and do not take the shoulders in."""
    from scipy.spatial import cKDTree

    centre = b.at[b.faces].mean(1)
    points = np.concatenate([h.at[np.unique(h.faces)], h.at[h.faces].mean(1)])
    middle = np.median(points, axis=0)

    def seen(at: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        way = at - middle
        far = np.linalg.norm(way, axis=1)
        return way / np.maximum(far, 1e-12)[:, None], far

    way, far = seen(points)
    mine, deep = seen(centre)
    apart, which = cKDTree(way).query(mine, k=12)
    # what lies in the same direction within some 8 degrees; where the head is open (under the neck) nothing does
    skin = np.where(apart < 0.14, far[which], 0).max(1)
    return (cKDTree(points).query(centre)[0] < on * high) | (deep < skin)


def _beside(s: Skin) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Triangles that share an edge, in pairs, and the two points of the edge as either of them has it."""
    n, ends = len(s.faces), np.concatenate([s.faces[:, [0, 1]], s.faces[:, [1, 2]], s.faces[:, [2, 0]]])
    key, whose = np.sort(s.same[ends], 1), np.tile(np.arange(n), 3)
    order = np.lexsort((key[:, 1], key[:, 0]))
    twin = (key[order][1:] == key[order][:-1]).all(1)
    i, j = order[:-1][twin], order[1:][twin]
    return whose[i], whose[j], ends[i], ends[j]


def split(b: Skin, h: Skin, line: float, high: float, middle: np.ndarray, kept: Optional[np.ndarray] = None) -> np.ndarray:
    """Which triangles of the body are its old head. ``h`` is the new one where it is going to stand, ``line`` and ``high`` what was taken for the
    neck and the height over it (it may be the jaw: beside a high collar the narrowest place is there), ``middle`` x, z of the head, ``kept`` what is held.

    Every triangle says what it looks like, the head or the body, the louder the bigger it is; to part two neighbours costs the length of their
    edge, and next to nothing in a fold or where the colour changes. The cheapest answer to all of it is the border."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order, maximum_flow
    from scipy.spatial import cKDTree

    v = b.at[b.faces]
    c, way = v.mean(1), np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    size = np.linalg.norm(way, axis=1)
    way /= np.maximum(size, 1e-15)[:, None]
    spots = np.concatenate([h.at[np.unique(h.faces)], h.at[h.faces].mean(1)])
    far, aside = cKDTree(spots).query(c)[0] / high, np.linalg.norm(c[:, [0, 2]] - middle, axis=1) / high
    kept = held(b, line + 0.4 * high, high) | held(b, line + 0.1 * high, high) if kept is None else kept
    over = np.clip((c[:, 1] - line) / (0.4 * high), 0, 1)       # well over the neck there is nothing but the head
    head = np.where(under(b, h, high, 0.02), 1.0, 0.8 * np.clip(1 - far / 0.2, 0, 1)) * np.clip((c[:, 1] - spots[:, 1].min()) / (0.15 * high), 0, 1)
    head = np.where(kept, 0, np.maximum(head, over * (aside < 1)))
    body = np.clip((far - 0.15) / 0.25, 0, 1) * (1 - over) + np.clip((line - 0.3 * high - c[:, 1]) / (0.4 * high), 0, 1)
    body = np.where(kept, 5, body)
    p, q, edge, _ = _beside(b)
    long = np.linalg.norm(b.at[edge[:, 0]] - b.at[edge[:, 1]], axis=1)
    paint = colour(b, b.faces.reshape(-1)).reshape(-1, 3, 3).mean(1)
    fold = np.einsum("ij,ij->i", c[q] - c[p], way[p]) / np.maximum(np.linalg.norm(c[q] - c[p], axis=1), 1e-12)
    price = (np.exp(-np.maximum(fold, 0) / 0.15) * np.exp(-np.abs(paint[p] - paint[q]).max(1) / 0.08) + 0.03) * long / high
    n, loud = len(c), 4 * size / high ** 2
    start, end, each = n, n + 1, np.arange(n)
    whole = lambda x: np.minimum(np.round(x * 1e6), 2e8).astype(np.int32)  # noqa: E731
    net = coo_matrix((np.concatenate([whole(price), whole(price), whole(loud * head), whole(loud * body)]),
                      (np.concatenate([p, q, np.full(n, start), each]), np.concatenate([q, p, each, np.full(n, end)]))), shape=(n + 2, n + 2)).tocsr()
    net.data = net.data.astype(np.int32)
    left = (net - maximum_flow(net, start, end).flow).tocsr()
    left.data[left.data < 0] = 0
    left.eliminate_zeros()
    go = np.zeros(n + 2, bool)
    go[breadth_first_order(left, start, return_predecessors=False)] = True
    go = go[:n]
    # the tip of an ear or a lock that stood too far from the new head hangs on nothing now
    rest = np.flatnonzero(~go & ~kept)
    part = pieces(without(b, rest))
    low = np.full(part.max(initial=0) + 1, np.inf)
    np.minimum.at(low, part, v[rest][..., 1].min(1))
    go[rest[(low[part] > line) & (aside[rest] < 2.5)]] = True
    return go


def border(b: Skin, go: np.ndarray) -> np.ndarray:
    """The points of the clothes the old head came out of: the longest line between what goes and what stays."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    p, q, mine, theirs = _beside(b)
    cut = go[p] != go[q]
    edge = np.where(go[p[cut]][:, None], theirs[cut], mine[cut])
    if not len(edge):
        return edge.reshape(-1)
    same, size = b.same[edge], int(b.same.max()) + 1
    label = connected_components(coo_matrix((np.ones(len(edge)), (same[:, 0], same[:, 1])), shape=(size, size)), directed=False)[1][same[:, 0]]
    long = np.bincount(label, np.linalg.norm(b.at[edge[:, 0]] - b.at[edge[:, 1]], axis=1))
    return np.unique(edge[label == long.argmax()])


def stem(h: Skin, high: float, middle: np.ndarray, wide: float, mouth: Optional[float] = None) -> Optional[Tuple[Ring, float]]:
    """Where the neck of the new head ends, right over the clothes it was drawn with or at its very bottom, and the height it begins at, under the chin.
    None when it has no neck, only fur.
    ``wide``: how thick a neck may be. ``mouth``: the narrow place at this height is known to be the mouth, so the neck is under the widest place of the jaw."""
    y = h.at[np.unique(h.faces), 1]
    low, found = float(y.min()), []
    heights = low + float(np.ptp(y)) * np.linspace(0.014, 0.7, 98)
    for y in heights:
        near = [r for r in rings(h, y) if r.hole < np.radians(50) and np.linalg.norm(r.centre - middle) < 0.45 * high and 0.3 * wide < np.sqrt(r.area / np.pi) < wide]
        found.append(max(near, key=lambda r: r.area, default=None))
    if mouth is not None:
        jaw = max((k for k, r in enumerate(found) if r is not None and heights[k] < mouth), key=lambda k: found[k].area, default=-1)
        found = found[:jaw + 1]
    there = [k for k, r in enumerate(found[:49]) if r is not None]
    if not there:
        return None
    slim = min(there, key=lambda k: found[k].area)
    if found[slim].area > 0.8 * max(r.area for r in found[slim:] if r is not None):         # it does not grow narrower anywhere: a chin, and nothing under it
        return None
    top = slim
    while top + 1 < len(found) and found[top + 1] is not None and found[top + 1].area < 1.25 * found[slim].area:
        top += 1

    def paint(r: Ring) -> np.ndarray:
        """The colour of the ring to every side of it. A shirt begins lower in front than at the sides, so the sides are asked one by one."""
        corners = h.faces[r.faces].reshape(-1)
        way = h.at[corners][:, [0, 2]] - r.centre
        side = ((np.arctan2(way[:, 1], way[:, 0]) / (2 * np.pi) + 0.5) * 24).astype(int) % 24
        many = np.bincount(side, minlength=24)
        said = np.stack([np.bincount(side, c, 24) for c in colour(h, corners).T], 1) / np.maximum(many, 1)[:, None]
        return np.where(many[:, None] > 0, said, np.nan)

    at, last = top, paint(found[top])
    while at > 0 and found[at - 1] is not None and (at > slim or found[at - 1].area < 1.12 * found[slim].area):
        now = paint(found[at - 1])
        if np.nansum(np.abs(now - last).max(1) > 0.2) > 1:       # another cloth or skin begins here
            break
        at, last = at - 1, now
    return found[at], found[top].height
