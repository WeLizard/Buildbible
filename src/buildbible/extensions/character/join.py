"""A head made apart is put on a body (V-143).

The body was drawn whole, so it has a head of its own: a rough one, but of the right size and in the right place. The fine head is laid over it —
that tells its size, its place and even whether it came turned. Then both are cut across the neck at one height, where their necks are alike, the
old head goes, the edge of the new neck is brought to the edge of the old one, and a band closes the slit between them.

A collar, hair that hangs down and anything else that is not the neck itself stays: the cut follows the ring of the neck, not a plane. Where a
collar, a scarf or fur hides the neck of the body, the old head is cut out along their edge (``oldhead``), and the neck of the new one goes in."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from . import body as bodies
from .oldhead import border, held, split, stem, under
from .out import Out, looks
from .skin import Ring, Skin, colour, outer, parts, pieces, rings, rows_of, sever, step, without

SLIT = 0.006        # of the height of the head: how high the band between the two edges is
BAND = 0.16         # of the height of the head: how far up the new neck is drawn to the old one
OPEN = np.radians(50)       # a ring with a wider hole in it is not a neck
THICK = 0.42        # of the lesser of the height and the width of the head: a wider ring is a collar or the shoulders
JAW = 0.6           # of the section of the head: a ring larger than that is its jaw
ALIKE = 0.12        # of the height of the head: heads farther apart than that are not of one character
KEPT = ("NORMAL", "TEXCOORD_0", "TEXCOORD_1", "COLOR_0")


# ---------- where the head goes ----------

def _near(tree: Any, at: np.ndarray, share: float) -> Tuple[np.ndarray, np.ndarray, float]:
    """The points that lie nearest to the others, theirs, and how far they are on the average."""
    far, which = tree.query(at)
    keep = far <= np.quantile(far, share)
    return keep, which, float(np.sqrt((far[keep] ** 2).mean()))


def laid(new: np.ndarray, old: np.ndarray, colours: Optional[Callable[[], Tuple[np.ndarray, np.ndarray]]] = None) -> Tuple[np.ndarray, float, int]:
    """The matrix that lays a head over the rough one, how far they are apart (in heights of the head) and by how many degrees it had to be turned
    about the vertical. The rough one may come with a collar and shoulders: only what lies beside the upper part of the new one has to be on it.
    ``colours`` of both are asked for when the shape alone does not tell where the face is."""
    from scipy.spatial import cKDTree

    some = lambda p, n: p[np.linspace(0, len(p) - 1, min(len(p), n)).astype(int)]
    tall, top = float(np.ptp(old[:, 1])), float(old[:, 1].max())
    middle = np.median(old[old[:, 1] > top - 0.5 * tall], axis=0)

    def go(turn: np.ndarray, size: float, points: int, times: int, start: Optional[np.ndarray] = None) -> Tuple[float, float, np.ndarray]:
        p, whole = some(new, points) @ turn.T, some(old, 2 * points)
        tree = cKDTree(whole)
        move = start
        if move is None:
            q = p * size
            move = np.array([middle[0] - (q[:, 0].min() + q[:, 0].max()) / 2, top - q[:, 1].max(), middle[2] - (q[:, 2].min() + q[:, 2].max()) / 2])
        for k in range(times + 1):
            q = p * size + move
            low, high, left, right = q[:, 1].min(), float(np.ptp(q[:, 1])), q[:, [0, 2]].min(0), q[:, [0, 2]].max(0)
            near = (whole[:, 1] > low + 0.4 * high) & (whole[:, [0, 2]] > left - 0.25 * high).all(1) & (whole[:, [0, 2]] < right + 0.25 * high).all(1)
            if near.sum() < 30:
                return np.inf, size, move
            o = whole[near]
            keep, which, one = _near(tree, q, 0.85)
            back, whose, two = _near(cKDTree(q), o, 0.85)
            if k == times:
                break
            a, b = np.concatenate([p[keep], p[whose[back]]]), np.concatenate([whole[which[keep]], o[back]])
            ca, cb = a.mean(0), b.mean(0)
            was = size
            size = float(np.linalg.norm(b - cb) / max(np.linalg.norm(a - ca), 1e-12))
            move = cb - size * ca
            if abs(size / was - 1) < 1e-5 and k > 3:
                times = k + 1
        # a small head hidden somewhere in the big one fits as well: the tops have to meet
        return (one + two) / 2 / high + 0.5 * abs(q[:, 1].max() - top) / high, size, move

    tried = []
    for quarter in range(4):
        c, k = [(1, 0), (0, 1), (-1, 0), (0, -1)][quarter]
        turn = np.array([[c, 0, k], [0, 1, 0], [-k, 0, c]], float)
        fit = tall / max(float(np.ptp(new[:, 1])), 1e-9)
        off, size, move = min((go(turn, fit * part, 500, 12) for part in (1.0, 0.85, 0.72, 0.6)), key=lambda r: r[0])
        if np.isfinite(off):
            off, size, move = go(turn, size, 3000, 24, move)
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = turn * size, move
        tried.append((off, quarter, m))
    best = min(tried, key=lambda r: r[0])
    alike = [t for t in tried if t[0] < 1.25 * best[0] + 0.003]
    if len(alike) > 1:      # a round head is alike from every side: what is drawn on it tells, and without that it is not turned for nothing
        best = alike[0] if alike[0][1] == 0 else best
        if colours:
            thin = lambda p, c, n: tuple(x[np.linspace(0, len(p) - 1, min(len(p), n)).astype(int)] for x in (p, c))  # noqa: E731
            (p, mine), (q, theirs) = (thin(at, c, n) for at, c, n in zip((new, old), colours(), (20000, 6000)))
            there = cKDTree(q)

            def around(tree: Any, colour: np.ndarray, spots: Any) -> Tuple[np.ndarray, np.ndarray]:
                """The colour of a patch round every spot: the two are never of the same points, and an edge of an eye would weigh more than the eye."""
                near = spots.sparse_distance_matrix(tree, 0.07 * tall, output_type="coo_matrix")
                many = np.bincount(near.row, minlength=spots.n)
                return np.stack([np.bincount(near.row, colour[near.col, c], spots.n) for c in range(3)], 1) / np.maximum(many, 1)[:, None], many > 0

            ours = around(there, theirs, there)[0]

            def differ(m: np.ndarray) -> float:
                seen, on = around(cKDTree(p @ m[:3, :3].T + m[:3, 3]), mine, there)
                return float(np.abs(seen - ours)[on].mean()) if on.any() else np.inf

            apart = [differ(t[2]) for t in alike]
            least = int(np.argmin(apart))
            if apart[least] < 0.8 * differ(best[2]) - 0.002:
                best = alike[least]
    return best[2], best[0], best[1] * 90


def _pair(b: Skin, h: Skin, line: float, tall: float, thick: float, middle: np.ndarray, neck: Optional[Tuple[float, float]] = None) -> Optional[Tuple[Ring, Ring]]:
    """The height at which the two necks are the most alike, and their rings there. A steep place is better: under the jaw, where the skin runs
    almost level, the slightest difference of height is a step. ``line``: where the body looks the narrowest; of a man with a heavy jaw it is his mouth,
    so where the ``neck`` of the new head is, from and to, is asked as well."""
    low, up = (min(line, neck[0]), min(line, neck[1])) if neck else (line, line)
    good = lambda s, height: [r for r in rings(s, height) if r.hole < OPEN and r.area < np.pi * thick ** 2 and np.linalg.norm(r.centre - middle) < 0.45 * tall and outer(s, r)]  # noqa: E731
    heights = np.linspace(low - 0.13 * tall, up + 0.05 * tall, 28 + int((up - low) / tall * 150))      # never up to the mouth: the face is the new one whole
    ours, theirs = [good(b, y) for y in heights], [good(h, y) for y in heights]

    def change(k: int, one: Ring) -> float:
        side = [abs(np.log(o.area / one.area)) + np.linalg.norm(o.centre - one.centre) / np.sqrt(one.area / np.pi) for n in (k - 1, k + 1) if 0 <= n < len(heights) for o in [min(ours[n], key=lambda o: abs(np.log(o.area / one.area)), default=None)] if o]
        return min(max(side, default=1.0), 1.0)

    # the neck is the narrowest there; a strand of hair or a strap in the middle is no neck
    slim = min((o.area for row in ours for o in row if o.area > np.pi * (0.3 * thick) ** 2), default=np.pi * thick ** 2)
    # and it is a neck only when the head over it is much broader: a heavy jaw is not
    whose, broad = pieces(b), {}
    for height in line + tall * np.linspace(0.15, 0.7, 12):
        for r in rings(b, height):
            if r.hole < OPEN:
                broad[int(whose[r.faces[0]])] = max(broad.get(int(whose[r.faces[0]]), 0.0), r.area)
    found = []
    for k, height in enumerate(heights):
        for one in ours[k]:
            if one.area > JAW * broad.get(int(whose[one.faces[0]]), np.inf):
                continue
            level = 0.8 * change(k, one)
            for two in theirs[k]:
                apart = np.linalg.norm(one.centre - two.centre) / np.sqrt(one.area / np.pi)
                if not 0.6 < np.sqrt(two.area / one.area) < 1.6 or apart > 0.6:     # a neck and a scarf round it: there is nothing to sew
                    continue
                worth = abs(np.log(one.area / two.area)) + 0.8 * apart + level + 1.5 * max(low - height, height - up, 0) / tall + 1.2 * abs(np.log(one.area / slim))
                found.append((worth, len(found), one, two))
    known: Dict[int, bool] = {}
    for _, _, one, two in sorted(found, key=lambda f: f[:2]):
        for s, ring in ((b, one), (h, two)):
            if id(ring) not in known:
                known[id(ring)] = parts(s, ring, ring.height - tall)
        if known[id(one)] and known[id(two)]:
            return one, two
    return None


# ---------- the whole ----------

@dataclass
class Made:
    body: Skin
    head: Skin
    bands: List[Dict[str, Any]]
    report: Dict[str, Any]


def _edge(s: Skin, points: np.ndarray, centre: np.ndarray) -> np.ndarray:
    """The points of an edge one after another round the centre, one of each place."""
    points = points[np.unique(s.same[points], return_index=True)[1]]
    way = s.at[points][:, [0, 2]] - centre
    return points[np.argsort(np.arctan2(way[:, 1], way[:, 0]))]


def _zip(low: np.ndarray, high: np.ndarray) -> np.ndarray:
    """Triangles between two closed rows given by their angles: ``(a, b, c)``, the points of the upper row are numbered after the lower one."""
    n, m, out, i, j = len(low), len(high), [], 0, 0
    a, b = np.append(low, low[0] + 2 * np.pi), np.append(high, high[0] + 2 * np.pi)
    while i < n or j < m:
        if j >= m or (i < n and a[i + 1] <= b[j + 1]):
            out.append((i, (i + 1) % n, n + j % m)); i += 1
        else:
            out.append((n + j, i % n, n + (j + 1) % m)); j += 1
    return np.array(out)


def _alone(h: Skin) -> Optional[Tuple[Skin, np.ndarray, bool, bool]]:
    """The head of a model that came with shoulders under it, which of its triangles are over its neck, whether it is a whole
    person, and whether what is under it is wider than the head at all: if not, the narrow place may be the mouth, over a jaw and a neck. None when
    it is a head alone: nothing under it is wider than itself."""
    line, tall = bodies.neck(h.at, h.faces), float(h.at[np.unique(h.faces), 1].max())
    high, centre = h.at[h.faces, 1].max(1), h.at[h.faces, 1].mean(1)
    over, under = centre > line, centre < line
    below = line - float(h.at[h.faces[under], 1].min()) if over.any() and under.any() else 0.0
    if below < 0.4 * (tall - line):
        return None
    wide = lambda mine: max(float(np.ptp(h.at[np.unique(h.faces[mine])][:, k])) for k in (0, 2))  # noqa: E731
    broad = wide(under) > 1.2 * wide(over)
    if not broad and below < 0.8 * (tall - line):
        return None
    return without(h, high > line - 0.25 * (tall - line)), over, below > 1.5 * (tall - line), broad


def _lies(b: Skin, h: Skin, points: np.ndarray, to: np.ndarray, high: float) -> bool:
    """Whether these points of the head, put ``to`` their place, lie on the skin of the body."""
    from scipy.spatial import cKDTree

    skin = np.concatenate([b.at[np.unique(b.faces)], b.at[b.faces].mean(1)])
    return bool((cKDTree(skin).query(h.at[points] @ to[:3, :3].T + to[:3, 3])[0] < 0.08 * high).mean() > 0.8)


def _headless(b: Skin, ring: Ring, high: float, h: Optional[Skin] = None) -> Tuple[Skin, np.ndarray]:
    """The body without what stands on its neck over this ring, and the edge of the cut. Eyes, hair and hats of the old head hang on nothing: they are
    known by the new head ``h`` that lies over them, or, when it stands elsewhere, by the old one itself."""
    b, mark, _, edge = sever(b, ring)
    whose = pieces(b)
    up, down = set(whose[mark > 0]), set(whose[mark < 0])
    both, over_it = up & down, b.at[b.faces, 1].mean(1) > ring.height
    go = np.isin(whose, list(up - down)) | (mark > 0)
    near = under(b, h if h is not None else without(b, go), high)
    for k in np.unique(whose[~np.isin(whose, list(up | down))]):
        mine = whose == k
        if near[mine].mean() > 0.5 and over_it[mine].mean() > 0.5:
            go |= mine
    if both:
        go |= np.isin(whose, list(both)) & near & over_it & (mark >= 0)
    return without(b, ~go), edge


def _over(h: Skin, ring: Ring) -> Tuple[Skin, np.ndarray]:
    """The head without what is under this ring of its neck, and the points of the edge."""
    h, mark, rim, _ = sever(h, ring)
    whose = pieces(h)
    up, down = set(whose[mark > 0]), set(whose[mark < 0])
    centre = h.at[h.faces].mean(1)
    out = np.linalg.norm(centre[:, [0, 2]] - ring.centre, axis=1) / np.sqrt(ring.area / np.pi)
    go = np.isin(whose, list(down - up)) | (mark < 0)
    go |= np.isin(whose, list(down & up)) & (centre[:, 1] < ring.height) & (out < 1.4) & (mark <= 0)
    for k in np.unique(whose[~np.isin(whose, list(up | down))]):        # a scrap of shoulders or a stand under the head
        mine = whose == k
        if h.at[h.faces[mine], 1].max() < ring.height and np.median(out[mine]) < 1.6:
            go |= mine
    return without(h, ~go), rim


def _into(h: Skin, rim: np.ndarray, b: Skin, edge: np.ndarray, high: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The neck goes on down into the clothes, under their edge all the way round, and is nowhere wider than their opening. Returns the rows of
    points it goes from and to, one after another round it, its middle and the point of the head that lends it the colour.

    A coarse mesh cut across is a jagged ring, and every tooth of it would make a groove all the way down: the ring is evened out first."""
    spots = h.at[rim]
    middle = (spots.min(0) + spots.max(0))[[0, 2]] / 2
    ring = Ring(float(spots[:, 1].mean()), rim, spots[:, [0, 2]], middle, 0.0, 0.0)
    turn = np.linspace(-np.pi, np.pi, 73)[:-1]
    sides = np.stack([np.cos(turn), np.sin(turn)], 1)
    far = np.mean([np.roll(ring.radius(turn), k) for k in range(-4, 5)], axis=0)
    _drawn(h, ring, replace(ring, at=middle + sides * far[:, None]), high)
    way = b.at[edge][:, [0, 2]] - middle
    angle = np.arctan2(way[:, 1], way[:, 0])
    order = np.argsort(angle)

    def least(values: np.ndarray) -> np.ndarray:
        """Never more than the edge of the clothes has here, and even: the edge is ragged too."""
        at = np.interp(turn, angle[order], values[order], period=2 * np.pi)
        return np.mean([np.roll(np.min([np.roll(at, k) for k in range(-4, 5)], axis=0), k) for k in range(-4, 5)], axis=0)

    deep = np.minimum(ring.height, least(b.at[edge, 1])) - 0.04 * high
    low = np.insert(middle + sides * np.minimum(far, 0.97 * least(np.linalg.norm(way, axis=1)))[:, None], 1, deep, axis=1)
    # in front there is the shade of the chin or a beard, behind there is hair: what the skin is like is seen at the sides
    near = np.unique(h.faces)
    near = near[(h.at[near, 1] < ring.height + 0.15 * high) & (np.linalg.norm(h.at[near][:, [0, 2]] - middle, axis=1) < 1.05 * ring.radius(np.arctan2(h.at[near, 2] - middle[1], h.at[near, 0] - middle[0])))]
    near = near if len(near) > 20 else rim
    paint, way = colour(h, near), np.abs(h.at[near][:, [0, 2]] - middle)
    side = way[:, 1] < 0.6 * way[:, 0]
    odd = np.abs(paint - np.median(paint[side] if side.sum() > 5 else paint, axis=0)).max(1)
    return low, h.at[_edge(h, rim, middle)], middle, near[[odd.argmin()]]       # one point: of several the neck would be striped


def make(body: bodies.Body, head: bodies.Body, size: float = 1.0, shift: Tuple[float, float, float] = (0, 0, 0), nod: float = 0.0, turn: float = 0.0, weld: bool = True) -> Made:
    """``size`` times what was found; ``shift``: to its left, up and forward in heights of the head; ``nod`` and ``turn`` in degrees."""
    b, h, notes, done = Skin.of(body), Skin.of(head), [], []
    here, there = np.unique(b.faces), np.unique(h.faces)        # a file may hold points no triangle stands on
    low, top = float(b.at[here, 1].min()), float(b.at[here, 1].max())
    tall = (top - low) or 1.0
    line = bodies.neck(b.at, b.faces)
    those = here[b.at[here, 1] > line]
    rough, high = b.at[those], top - line
    off, quarter, foot, jaw = 1.0, 0, None, False
    if line > low + 0.2 * tall and high > 0.04 * tall and len(rough) > 30:
        # arms that are held up do not belong to the head
        spread = np.abs(rough[:, 0] - np.median(rough[:, 0]))
        beside = spread < max(1.2 * high, float(np.quantile(spread, 0.5)) * 2)
        rough, those = rough[beside], those[beside]
        whole, off, quarter = laid(h.at[there], rough, lambda: (colour(h, there), colour(b, those)))
        aloft = held(b, line, high)
        if aloft.any():      # a staff close to the head: with it nothing is like the new head, unless it is a long tail of hair and the new one has it too
            bare = those[~np.isin(those, np.unique(b.faces[aloft]))]
            again = laid(h.at[there], b.at[bare], lambda: (colour(h, there), colour(b, bare)))
            if again[1] < off:
                those, rough, high, (whole, off, quarter) = bare, b.at[bare], float(b.at[bare, 1].max()) - line, again
        less = _alone(h)
        if less:
            tried = []
            for mine in (np.unique(h.faces[less[1]]), np.unique(h.faces[~less[1]])):
                tried.append((laid(h.at[mine], rough, lambda: (colour(h, mine), colour(b, those))), float(h.at[mine, 1].min())))      # noqa: B023 (called at once)
            (other, down), (under, _) = tried
            if under[1] < min(off, other[1]):       # what is under the narrow place is the head, over it is a knot of hair
                whole, off, quarter = under
            elif other[1] < 0.7 * off and not (less[2] or less[3]) and _lies(b, h, np.unique(h.faces[~less[1]]), other[0], high):        # it is the jaw and the neck: the body has them there too
                (whole, off, quarter), jaw = other, True
            elif other[1] < 0.7 * off:      # not for a little: the hair over the ears fits a little better than the face with it
                if less[2]:         # cut out of a figure it would do, but it is a few points of a small picture: there is no face on it
                    raise ValueError("Вместо головы вылеплен человек целиком. Переделайте рисунок головы: на нём должны быть только голова и шея, потом слепите её заново")
                (whole, off, quarter), foot = other, down
                h, there = less[0], np.unique(less[0].faces)
                done.append("В модели головы были и плечи: взята только голова")
        # the neck of the new head may be longer than what is over the line in the body: that much of it has nothing to lie on and spoils the size
        at = h.at[there]
        over_line = at @ whole[1, :3] + whole[1, 3] > line
        if 0.6 * len(at) < over_line.sum() < len(at):
            again = laid(at[over_line], rough, lambda: (colour(h, there[over_line]), colour(b, those)))
            if again[1] < off:
                whole, off, quarter = again
    if off > ALIKE:
        raise ValueError("У тела не нашлось своей головы, похожей на эту: размер и место взять неоткуда. Тело рисуется и моделируется целиком, вместе с головой")
    pivot = np.array([float(np.median(rough[:, 0])), line, float(np.median(rough[:, 2]))])
    middle, thick = pivot[[0, 2]], THICK * min(high, float(np.ptp(rough[:, 0])))
    stood = replace(h, at=h.at @ whole[:3, :3].T + whole[:3, 3])
    neck = stem(stood, high, middle, 0.6 * float(np.ptp(rough[:, 0])), line if jaw else None)
    span = (neck[0].height, neck[1]) if neck else None
    if jaw and neck:        # the height of the head was counted from its mouth
        high, line = high + line - neck[1], neck[1]
        pivot[1], thick = line, THICK * min(high, float(np.ptp(rough[:, 0])))
    own, rim, gone = _pair(b, b, line, high, thick, middle, span), None, None
    if own is None:
        # no neck to cut: the old head comes out along the edge of the clothes. It is known whole then, down to the chin, and the new one is laid over it once more
        back = np.linalg.inv(whole)
        if foot is not None and not neck:        # nothing of the shoulders is needed then
            h = without(h, h.at[h.faces, 1].mean(1) > foot)
            stood = replace(h, at=h.at @ whole[:3, :3].T + whole[:3, 3])
        if neck:
            stood, rim = _over(stood, neck[0])
            h = replace(stood, at=stood.at @ back[:3, :3].T + back[:3, 3])
        there = np.unique(h.faces)
        gone = split(b, stood, line, high, middle)
        old = np.unique(b.faces[gone])
        again = laid(h.at[there], b.at[old], lambda: (colour(h, there), colour(b, old)))
        if again[2] == quarter and abs(np.log(np.linalg.norm(again[0][0, :3]) / np.linalg.norm(whole[0, :3]))) < 0.3:
            whole, off, _ = again
            gone |= split(b, replace(h, at=h.at @ whole[:3, :3].T + whole[:3, 3]), line, high, middle)
    n, t = np.radians(nod), np.radians(turn)
    over = np.array([[np.cos(t), 0, np.sin(t)], [0, 1, 0], [-np.sin(t), 0, np.cos(t)]]) @ np.array([[1, 0, 0], [0, np.cos(n), -np.sin(n)], [0, np.sin(n), np.cos(n)]])
    hand = np.eye(4)
    hand[:3, :3] = over * size
    hand[:3, 3] = pivot - hand[:3, :3] @ pivot + np.array(shift, float) * high
    matrix = hand @ whole
    h.at = h.at @ matrix[:3, :3].T + matrix[:3, 3]
    if quarter:
        done.append(f"Голова была повёрнута на {quarter}° и развёрнута лицом вперёд")

    pair = _pair(b, h, line, high, thick, middle, span) if own else None
    bands: List[Dict[str, Any]] = []
    welded, seam = weld and gone is not None and rim is not None, None
    if own and pair is None:        # the neck of the body is there, but not under the new one
        notes.append("Голова стоит мимо шеи, поэтому шов не сделан. Подвиньте голову ближе к шее или закройте стык одеждой")
        b, _ = _headless(b, own[0], high)
    elif pair is None:
        edge, b = border(b, gone), without(b, ~gone)
        if rim is None or len(edge) < 6:
            notes.append("Шеи не видно: её закрывает воротник, шарф или шерсть. Голова вставлена в тело без сшивания, стык проверьте глазами")
        else:
            below, over_it, centre, skin = _into(h, rim, b, edge, high)
            done.append("Шею закрывает одежда: старая голова снята по краю воротника, шея новой опущена внутрь")
            bands.append(_band(below, over_it, centre, h, skin))
            if weld:
                bands.append(_band(b.at[_edge(b, edge, centre)], below, centre, b, edge, True))
    else:
        one, two = pair
        cut = one.height
        like = lambda s, at, ring: min((r for r in rings(s, at) if np.linalg.norm(r.centre - ring.centre) < 0.5 * np.sqrt(ring.area)), key=lambda r: abs(np.log(r.area / ring.area)), default=ring)
        lower, upper = like(b, cut - SLIT * high / 2, one), like(h, cut + SLIT * high / 2, two)
        was = like(b, upper.height, one)        # how the neck of the body went on: the new one is brought to it
        b, edge = _headless(b, lower, high, h)
        h, rim = _over(h, upper)
        ratio = np.sqrt(was.area / upper.area)
        seam = {"height": round(float(cut), 5), "wide": round(float(2 * np.sqrt(lower.area / np.pi)), 5), "ratio": round(float(1 / ratio), 3), "aside": round(float(np.linalg.norm(was.centre - upper.centre) / high), 4)}
        if not 0.8 < ratio < 1.25:
            notes.append(f"Шея головы {'толще' if ratio < 1 else 'тоньше'} шеи тела в {max(ratio, 1 / ratio):.1f} раза: на стыке будет заметный переход")
        if weld:
            _drawn(h, upper, was, high)
            low, top = _edge(b, edge, lower.centre), _edge(h, rim, lower.centre)
            bands.append(_band(b.at[low], h.at[top], lower.centre, b, low))
            welded = True
            seam["points"] = [len(low), len(top)]
        differ = float(np.abs(colour(b, edge).mean(0) - colour(h, rim).mean(0)).max())
        seam["colour"] = round(differ, 3)
        if differ > 0.14:
            notes.append("Цвет шеи у головы и у тела разный: на стыке видна граница. Поправить её можно в покраске")
    report = {"matrix": matrix.round(6).tolist(), "found": whole.round(6).tolist(), "pivot": pivot.round(5).tolist(), "head_height": round(high * size, 5), "height": round(tall, 5), "apart": round(float(off), 4), "turned": quarter,
              "welded": welded, "seam": seam, "triangles": {"body": len(b.faces), "head": len(h.faces), "band": sum(len(g["faces"]) for g in bands)}, "notes": notes, "done": done, "state": "warn" if notes else "ok"}
    return Made(b, h, bands, report)


def _drawn(h: Skin, mine: Ring, to: Ring, high: float) -> None:
    """The neck of the head is drawn to the ring of the body, less and less up to the chin. Hair beside the neck stays where it is."""
    way = h.at[:, [0, 2]] - mine.centre
    far, angle = np.linalg.norm(way, axis=1), np.arctan2(way[:, 1], way[:, 0])
    turn = np.linspace(-np.pi, np.pi, 129)[:-1]
    smooth = np.exp(-0.5 * (np.arange(-6, 7) / 2.0) ** 2)
    ratio = to.radius(turn) / np.maximum(mine.radius(turn), 1e-9)
    ratio = np.convolve(np.pad(ratio, 6, mode="wrap"), smooth / smooth.sum(), "valid")
    own = np.interp(angle, turn, mine.radius(turn), period=2 * np.pi)
    share = (1 - step((h.at[:, 1] - mine.height) / (BAND * high))) * (1 - step((far / np.maximum(own, 1e-9) - 1.15) / 0.5)) * (h.at[:, 1] >= mine.height - 1e-6)
    aim = to.centre + way * np.interp(angle, turn, ratio, period=2 * np.pi)[:, None]
    # the very edge meets the other one exactly
    rim = np.abs(h.at[:, 1] - mine.height) < 1e-6 * high
    exact = to.centre + np.stack([np.cos(angle), np.sin(angle)], 1) * to.radius(angle)[:, None]
    aim[rim] = exact[rim]
    share[rim] = 1
    h.at[:, [0, 2]] += (aim - h.at[:, [0, 2]]) * share[:, None]


def _band(low: np.ndarray, high: np.ndarray, centre: np.ndarray, s: Skin, lends: np.ndarray, level: bool = False) -> Dict[str, Any]:
    """A band between two rows of points that go round ``centre``. Every triangle has one place of the picture, that of the nearest of the points of
    ``s`` that lend it the colour. A band inside of a collar lies ``level``: it is seen from above, not from the side."""
    angle = lambda at: np.arctan2(at[:, 2] - centre[1], at[:, 0] - centre[0])  # noqa: E731
    a, c, own = angle(low), angle(high), angle(s.at[lends])
    faces = _zip(a, c)
    at = np.concatenate([low, high])
    whose = np.searchsorted(s.first, s.one[lends], "right") - 1
    part = int(np.bincount(whose).argmax())
    good = np.flatnonzero(whose == part)
    under = lends[good[np.abs(np.angle(np.exp(1j * (np.concatenate([a, c])[faces[:, 0]][:, None] - own[good][None])))).argmin(1)]]
    corners = faces.reshape(-1)
    out = at[corners] - np.array([centre[0], 0, centre[1]])
    out[:, 1] = 0
    normal = out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
    # which side is outside
    v = at[faces]
    way = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    faces_out = (way[:, 1] if level else (way * normal.reshape(-1, 3, 3).mean(1)).sum(1)).sum() > 0
    if level:
        normal = np.repeat(way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-15), 3, 0) * (1 if faces_out else -1)
    rows = {name: np.repeat(r, 3, 0) for name in KEPT if name != "NORMAL" for r in [rows_of(s, part, under, name)] if r is not None}
    order = np.arange(len(corners)).reshape(-1, 3)
    return {"at": at[corners], "faces": order if faces_out else order[:, ::-1], "normal": normal, "rows": rows, "material": s.body.parts[part].material, "of": s}


def _normal(m: np.ndarray, rows: np.ndarray) -> np.ndarray:
    way = rows @ np.linalg.inv(m)
    return way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-12)


def save(made: Made, path: Path) -> Dict[str, Any]:
    """One file: the body, the head and the band as parts of their own."""
    out = Out({"asset": {"version": "2.0", "generator": "BuildBible"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": []}, b"")
    first = {id(s): looks(out, s.body.doc, s.body.binary, of) for of, s in (("body", made.body), ("head", made.head))}

    def add(name: str, prims: List[Dict[str, Any]]) -> None:
        if prims:
            out.doc["meshes"].append({"name": name, "primitives": prims})
            out.doc["nodes"].append({"name": name, "mesh": len(out.doc["meshes"]) - 1})
            out.doc["scenes"][0]["nodes"].append(len(out.doc["nodes"]) - 1)

    def prim(at: np.ndarray, faces: np.ndarray, rows: Dict[str, np.ndarray], material: Optional[int]) -> Dict[str, Any]:
        attributes = {"POSITION": out.put(at.astype("<f4"), "VEC3", bounds=True)}
        for name, values in rows.items():
            attributes[name] = out.put(values.astype("<f4"), f"VEC{values.shape[1]}")
        index = out.put(faces.reshape(-1).astype("<u4" if len(at) > 65535 else "<u2"), "SCALAR", target=34963)
        return {"attributes": attributes, "indices": index, **({"material": material} if material is not None else {})}

    head = np.array(made.report["matrix"])[:3, :3]
    for name, s in (("body", made.body), ("head", made.head)):
        prims = []
        for k, p in enumerate(s.body.parts):
            faces = s.faces[s.part == k]
            if not len(faces):
                continue
            used, index = np.unique(faces, return_inverse=True)
            rows = {n: r for n in KEPT for r in [rows_of(s, k, used, n)] if r is not None}
            if "NORMAL" in rows:
                i = s.one[used] - s.first[k]
                rows["NORMAL"] = np.einsum("nj,nji->ni", rows["NORMAL"], p.turn[i])       # from the space of the file into the scene
                rows["NORMAL"] = _normal(head, rows["NORMAL"]) if name == "head" else _normal(np.eye(3), rows["NORMAL"])
            prims.append(prim(s.at[used], index.reshape(faces.shape), rows, None if p.material is None else p.material + first[id(s)]))
        add(name, prims)
    made_of = lambda g: None if g["material"] is None else g["material"] + first[id(made.head if g["of"].body is made.head.body else made.body)]  # noqa: E731
    add("neck", [prim(g["at"], g["faces"], {"NORMAL": g["normal"], **g["rows"]}, made_of(g)) for g in made.bands])
    out.write(path)
    return {"mb": round(Path(path).stat().st_size / 1e6, 1)}


def proof(path: Path, report: Dict[str, Any], n: int = 460) -> np.ndarray:
    """The joined character as a sheet: from the front and from its left, the head whole and the neck close, coloured and bare."""
    body = bodies.read(path)
    high, pivot = report["head_height"], np.array(report["pivot"])
    line = report["seam"]["height"] if report["seam"] else float(pivot[1])
    rows, colours = [], dict(body.pictures)
    for frame in (np.eye(3), np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]], float)):
        body.frame = frame
        x = float((pivot @ frame.T)[0])
        whole, near = (x - 0.8 * high, line - 0.5 * high, x + 0.8 * high, line + 1.1 * high), (x - 0.36 * high, line - 0.3 * high, x + 0.36 * high, line + 0.42 * high)
        body.pictures = colours
        row = [bodies.front(body, n, whole).lit, bodies.front(body, n, near).lit]
        body.pictures = {p.material: (None, np.array([0.8, 0.8, 0.8]), 0) for p in body.parts}
        rows.append(np.hstack([*row, bodies.front(body, n, near).lit]))
    return np.vstack(rows)
