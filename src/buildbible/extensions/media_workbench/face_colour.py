"""What the colours of a picture tell of a face where its reader goes wrong.

The reader of faces was taught on people. On a drawn face that bares its teeth in a fury or cries aloud it finds the mouth,
but draws it half as wide and with its corners up, and squeezed eyes it takes for narrowed ones. Both are plain to see in the
picture itself: teeth and the dark of a mouth are not skin, and a shut eye shows neither its white nor its iris.

Run beside ``face_worker.py`` in the Python that has the face library: OpenCV comes from there."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

EYES = (33, 263)  # the outer corners: the measure of everything here
UP, LOW = (78, 80, 81, 82, 13, 312, 311, 310, 308), (308, 318, 402, 317, 14, 87, 178, 88, 78)  # the edges of the lips, corner to corner
# The outer line of the lips goes with the inner one.
OUTER = {61: 78, 40: 81, 37: 82, 0: 13, 267: 312, 270: 311, 291: 308, 321: 402, 314: 317, 17: 14, 84: 87, 91: 178}
OVAL = (10, 297, 284, 389, 454, 361, 397, 379, 400, 152, 176, 150, 172, 132, 234, 162, 54, 67)
LIPS = tuple(OUTER)[:12]
PER = 160             # pixels of the piece that is looked at in the distance of the outer eye corners
BEYOND = (.12, .22)   # the share of the mouth that lies outside of the reader's line: up to .1 where it reads a mouth rightly, from .2 on a snarl
SHUT = .8             # so much of a bared mouth is teeth when they are shut (.94 and more on real takes; .66 at most with a jaw that is open)
SIDE, REACH = 40, .3  # an eye is looked at in a square of so many dots, so far to every side of its middle
PALE, DARK = 192, 255  # so many colours are told from one another; the last one is the dark of lashes and pupils


def ramp(v: float, a: float, b: float) -> float:
    return min(1.0, max(0.0, (v - a) / (b - a)))


def level(picture: Any, points: Sequence[Sequence[float]], centre: Sequence[float], wide: float, high: float, per: float, middle: float = .5) -> Tuple[Any, Any]:
    """A piece of the face with its eyes level: ``wide`` x ``high`` distances of the eyes round a point of the picture that comes to
    ``middle`` of its height; and how the places of the picture go there."""
    import cv2
    a, b = (np.array(points[i][:2], float) for i in EYES)
    far = max(1e-6, float(np.linalg.norm(b - a)))
    along = (b - a) / far
    turn = np.array([along, [-along[1], along[0]]]) * per / far
    way = np.column_stack([turn, np.array([wide / 2, high * middle]) * per - turn @ np.array(centre, float)])
    piece = cv2.warpAffine(picture, way, (int(wide * per), int(high * per)), flags=cv2.INTER_AREA if far > per else cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return piece, way


def colours(piece: Any) -> Tuple[Any, Any, Any]:
    """How light every dot is (0..1) and its two colours, green to red and blue to yellow."""
    import cv2
    lab = cv2.cvtColor(cv2.GaussianBlur(piece, (0, 0), 1), cv2.COLOR_RGB2LAB).astype(np.float32)
    return lab[..., 0] / 255, lab[..., 1] - 128, lab[..., 2] - 128


def bared(picture: Any, points: Sequence[Sequence[float]]) -> Optional[Dict[str, Any]]:
    """The opening of the mouth by its colours: ``top`` and ``low`` edges by the columns of the piece (from column ``left`` on),
    ``beyond``: how much of it the line of the reader leaves out, ``teeth``: how much of what is seen in its middle is teeth. None: the mouth is shut,
    or what is not like the skin there is no mouth."""
    import cv2
    ends = [np.array(points[i][:2], float) for i in (UP[0], UP[-1])]
    piece, way = level(picture, points, (ends[0] + ends[1]) / 2, 1.6, 1.4, PER, .45)

    def area(line: Sequence[int], grow: int = 0) -> Any:
        inside = np.zeros(piece.shape[:2], np.uint8)
        cv2.fillPoly(inside, [np.int32(np.array([points[i][:2] for i in line]) @ way[:, :2].T + way[:, 2])], 1)
        return (cv2.dilate(inside, np.ones((2 * grow + 1,) * 2, np.uint8)) if grow else inside) > 0
    face, inner = area(OVAL), area((*UP, *LOW[1:-1]), 2)
    skin = face & ~area(LIPS, 4)
    if skin.sum() < 200:
        return None
    light, red, yellow = colours(piece)
    strong = np.hypot(red, yellow)
    teeth, dark = (strong < np.median(strong[skin]) * .55) & (light > np.median(light[skin]) * .75), light < np.median(light[skin]) * .42
    mouth = cv2.morphologyEx((teeth | dark).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    count, parts, sizes, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(mouth, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))
    hits = np.bincount(parts[inner], minlength=count)
    hits[0] = 0
    if hits.max() < 20:
        return None
    x, y, w, h, size = sizes[hits.argmax()]
    seen, high, wide = parts == hits.argmax(), *piece.shape[:2]
    # hair, a collar or a glare on a cheek: it goes on beyond the piece or beyond the face, or lies on one side of it
    if not (x > 0 and y > 0 and x + w < wide and y + h < high) or (seen & face).sum() < size * .8 or abs(x + w / 2 - wide / 2) > PER * .25:
        return None

    def bites(of: Any) -> float:
        """How much of the middle of ``of`` is teeth."""
        there = np.flatnonzero(of.any(axis=0))
        middle = of & (np.abs(np.arange(wide) - (there[0] + there[-1]) / 2) < (there[-1] - there[0] + 1) * .3)
        return float((teeth & middle).sum() / max(1, middle.sum()))
    # a tongue that is out is no other colour than the lips: there the line of the reader holds. Between shut teeth there is no tongue,
    # and what the line has besides them is a piece of a lip
    whole = seen if bites(seen) > SHUT and (inner & ~seen).sum() < size * .3 else seen | inner
    columns = np.flatnonzero(whole.any(axis=0))
    top, low = whole[:, columns[0]:columns[-1] + 1].argmax(axis=0), high - 1 - whole[::-1, columns[0]:columns[-1] + 1].argmax(axis=0)
    return {"left": int(columns[0]), "top": top, "low": low, "way": way, "beyond": float((seen & ~inner).sum() / max(1, whole.sum())),
            "teeth": bites(whole)}


def outlined(points: Sequence[Sequence[float]], mouth: Dict[str, Any], share: float = 1.0) -> List[Sequence[float]]:
    """The points of a face with its lips on the edges of ``mouth`` (``share``: how far they go there)."""
    top, low, way = np.asarray(mouth["top"], float), np.asarray(mouth["low"], float), np.asarray(mouth["way"], float)
    last, edge = len(top) - 1, max(1, len(top) // 20)
    place = {i: way[:, :2] @ np.array(points[i][:2], float) + way[:, 2] for i in {*UP, *LOW}}
    from_, to = place[UP[0]][0], place[UP[-1]][0]
    go = {}
    for line, border in ((UP, top), (LOW, low)):
        for i in line:
            at = (place[i][0] - from_) / max(1e-6, to - from_) * last
            column = int(min(last, max(0, round(at))))
            # the corner is the middle of the very end: a snarl is as high there as in its middle
            y = (top[:edge + 1].mean() + low[:edge + 1].mean()) / 2 if i == UP[0] else (top[-edge - 1:].mean() + low[-edge - 1:].mean()) / 2 if i == UP[-1] else border[column]
            go[i] = np.linalg.solve(way[:, :2], np.array([mouth["left"] + (0 if i == UP[0] else last if i == UP[-1] else at), y]) - place[i]) * share
    out = list(points)
    for i, shift in [*go.items(), *((i, go[near]) for i, near in OUTER.items())]:
        out[i] = (points[i][0] + float(shift[0]), points[i][1] + float(shift[1]), *points[i][2:])
    return out


def around_eyes(picture: Any, points: Sequence[Sequence[float]], corners: Sequence[Sequence[int]]) -> List[Any]:
    """What colours are round every eye: a small square of their numbers."""
    out = []
    for pair in corners:
        piece, _way = level(picture, points, np.mean([points[i][:2] for i in pair], axis=0), 2 * REACH, 2 * REACH, SIDE / (2 * REACH) + 1e-6)
        light, red, yellow = colours(piece)
        tone = [np.clip((v + 48) // 12, 0, 7).astype(np.uint8) for v in (red, yellow)]
        out.append(np.where(light < .25, DARK, np.clip((light - .25) * 4, 0, 2).astype(np.uint8) * 64 + tone[0] * 8 + tone[1]).astype(np.uint8))
    return out


def opened(squares: Sequence[Optional[Any]], lids: Sequence[float]) -> List[float]:
    """How much of an eye is seen in every picture of a clip, 1: as much as in the pictures where the lids stand widest. Its colours are learnt there: what is in
    the middle of the eye and not round it. An eye no other than the skin and the hair round it tells nothing: it counts as open.
    ``squares``: of ``around_eyes``, None where no face was seen; ``lids``: how far the reader sees the lids apart."""
    known = [i for i, s in enumerate(squares) if s is not None]
    if not known:
        return [1.0] * len(squares)
    wide = np.quantile([lids[i] for i in known], .7)
    calm = [squares[i] for i in known if lids[i] >= wide]
    y, x = np.mgrid[:SIDE, :SIDE] / (SIDE - 1) * 2 - 1
    inside, aside = np.hypot(x, y * 1.4) < .35, np.maximum(abs(x), abs(y)) > .8

    def shares(where: Any) -> Any:
        counts = np.bincount(np.concatenate([s[where] for s in calm]), minlength=256)[:PALE].astype(float)
        return counts / max(1.0, where.sum() * len(calm))
    own = np.zeros(256, bool)
    own[:PALE] = shares(inside) > np.maximum(.01, 3 * shares(aside))
    areas = [None if s is None else int(own[s].sum()) for s in squares]
    full = float(np.median([a for a, s in zip(areas, lids) if a is not None and s >= wide]))
    if full < SIDE * SIDE * .03:
        return [1.0] * len(squares)
    return [1.0 if a is None else round(min(1.0, a / full), 3) for a in areas]
