"""Where the parts of a face are, on the head seen from the front (``body.front``).

People are read by the reader of faces (``workbench/face.py``); an animal it does not see, or sees where there is nothing, so the eyes and
the mouth are also looked for by what they look like: two dark round spots of one height with a light ring, a dark line under them.
Both only propose: the person moves a point on the model and the face is made again by his points.

A point is ``(x, y)`` in the frame of the body: x to the character's own left, y up."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

import numpy as np

from .body import View

Point = Tuple[float, float]
RING = [("in", "у носа"), ("top_in", "верх у носа"), ("top", "верх"), ("top_out", "верх у виска"), ("out", "у виска"), ("low_out", "низ у виска"), ("low", "низ"), ("low_in", "низ у носа")]
_SIDES = (("l", "Левый", "Левая", "Левое"), ("r", "Правый", "Правая", "Правое"))
FOLD = [("in", "у носа"), ("top_in", "ближе к носу"), ("top", "середина"), ("top_out", "ближе к виску"), ("out", "у виска")]
# id, words, group: in this order they are listed on the screen. The roles are those a rig of a face is usually fitted by, and three of our own
# on the line of the mouth, which the lips are cut by
POINTS: List[Tuple[str, str, str]] = [
    *[(f"eye_{s}_{k}", f"{his} глаз, {words}", f"eye_{s}") for s, his, _, _ in _SIDES for k, words in RING],
    *[(f"fold_{s}_{k}", f"Складка над {'левым' if s == 'l' else 'правым'} глазом, {words}", f"fold_{s}") for s, *_ in _SIDES for k, words in FOLD],
    *[(f"brow_{s}_{k}", f"{her} бровь, {words}", f"brow_{s}") for s, _, her, _ in _SIDES for k, words in (("in", "у носа"), ("mid", "середина"), ("out", "у виска"))],
    ("nose_top", "Переносица", "nose"), ("nose", "Кончик носа", "nose"), ("nose_low", "Под носом", "nose"), *[(f"nose_{s}", f"{its} крыло носа", "nose") for s, _, _, its in _SIDES],
    *[(f"nose_{s}_side", f"Бок носа, {words}", "nose") for s, words in (("l", "слева"), ("r", "справа"))],
    ("mouth_l", "Левый угол рта", "mouth"), ("mouth_l_half", "Линия рта, слева", "mouth"), ("mouth_mid", "Середина рта", "mouth"), ("mouth_r_half", "Линия рта, справа", "mouth"), ("mouth_r", "Правый угол рта", "mouth"),
    ("lip_top", "Верх верхней губы", "mouth"), ("lip_top_l", "Верхняя губа, слева", "mouth"), ("lip_top_r", "Верхняя губа, справа", "mouth"),
    ("lip_low", "Низ нижней губы", "mouth"), ("lip_low_l", "Нижняя губа, слева", "mouth"), ("lip_low_r", "Нижняя губа, справа", "mouth"),
    ("chin_top", "Под нижней губой", "jaw"), ("chin_front", "Подбородок спереди", "jaw"), ("chin", "Низ подбородка", "jaw"), ("neck", "Докуда тянется кожа под подбородком", "jaw"),
    *[(f"jaw_{s}{k}", f"{words}, {where}", "jaw") for s, where in (("l", "слева"), ("r", "справа")) for k, words in (("_low", "Бок подбородка"), ("", "Челюсть, середина"), ("_ear", "Челюсть перед ухом"))],
    *[(f"cheek_{s}{k}", f"{her} {words}", f"cheek_{s}") for s, _, her, _ in _SIDES for k, words in (("", "щека, низ"), ("_top", "щека, верх"), ("_out", "скула снаружи"))],
    ("front", "Лоб, середина", "front"), *[(f"front_{s}_{k}", f"Лоб {where}, {words}", "front") for s, where in (("l", "слева"), ("r", "справа")) for k, words in (("in", "у середины"), ("mid", "над бровью"), ("out", "у виска"))],
    *[(f"temple_{s}", f"{his} висок", "front") for s, his, _, _ in _SIDES]]
NAMES = [p[0] for p in POINTS]
# these are never seen, only reckoned from the others: when a person moves an eye, the fold over it goes along
GUESSED = [n for n in NAMES if n.startswith(("fold_", "front", "temple_", "cheek_", "jaw_", "neck", "chin_", "nose_top")) or n.endswith("_side")]
# a face cannot be reckoned without these; the others stand where they are on most faces until they are found or set (``filled``)
MAIN = [*[f"eye_{s}_{k}" for s in "lr" for k in ("in", "top", "out", "low")], *[f"brow_{s}_{k}" for s in "lr" for k in ("in", "mid", "out")],
        "nose", "mouth_l", "mouth_mid", "mouth_r", "lip_top", "lip_low", "chin"]
EVEN = 0.02     # of the distance between the eyes: half of the places of a face and of its reflection differ by less — it is made even
CROSS = 6.0     # what it costs the rim to go out from the ellipse over the skin, for a half width of an eye: a whisker or a fold under an eye is not its rim
BREAK = 0.4     # how much a break of the colour weighs beside the likeness to the skin, when the rim of an eye is looked for
CLOSE = 0.54    # how near the middle of its ellipse the rim of an eye may pass
DRAWN = 0.62    # how clear the rims of eyes are on most faces (``_contours``): with less it was rather a brow or a shade, and the face is found with less certainty
LINE = 0.6      # what it costs the rim to go out over the black line of the upper lid
ALIKE = 0.2     # of the same distance: how far a raised brow stands from where the other one is; what is farther was not a brow
TUFT = 0.6      # how clear a pupil is beside a tuft of lashes that was taken for one
NEAR = 0.4      # of the same distance: how far from an eye the reader has seen its pupil is looked for
FAR = 0.17      # of the distance between the eyes: farther apart than that, the reader has not understood this face (it knows people, not animals)


def twin(name: str) -> str:
    """The point that stands on the other side of the face; a point of the middle is its own twin."""
    return "_".join({"l": "r", "r": "l"}.get(k, k) for k in name.split("_"))


@dataclass
class Mirror:
    """The line down the middle of a face: it goes through ``(x, y)`` and leans by ``slope`` (x over y)."""
    x: float
    y: float
    slope: float
    odd: float                  # how much the halves differ: a share of the distance between the eyes

    @property
    def even(self) -> bool:
        return self.odd < EVEN

    def onto(self, p: Any) -> np.ndarray:
        """The nearest place of the line."""
        way, at = np.array([self.slope, 1.0]) / np.hypot(self.slope, 1), np.array([self.x, self.y])
        return at + way * float((np.asarray(p, float) - at) @ way)

    def other(self, p: Any) -> np.ndarray:
        """The same place on the other half."""
        return 2 * self.onto(p) - np.asarray(p, float)


def mirror(view: View, line: float, mid: float, apart: float) -> Mirror:
    """Where the left half of a face turns into the right one, by its relief and its colours together. The eyes are near the row ``line``, the
    middle near the column ``mid``."""
    import cv2

    depth = cv2.GaussianBlur(np.where(np.isfinite(view.depth), view.depth, -1e6).astype(np.float32), (3, 3), 0)
    colour = cv2.GaussianBlur(view.colour.astype(np.float32), (0, 0), max(1.0, 0.03 * apart))
    down, side = np.meshgrid(np.linspace(-0.35, 1.05, 48) * apart, np.linspace(0.05, 0.95, 40) * apart, indexing="ij")

    def at(image: np.ndarray, row: np.ndarray, column: np.ndarray) -> np.ndarray:
        return cv2.remap(image, column.astype(np.float32), row.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def odd(shift: float, slope: float) -> Tuple[float, float]:
        n = float(np.hypot(1, slope))
        row, column = line + down / n, mid + shift * apart + down * slope / n
        one, two = (row - side * slope / n, column + side / n), (row + side * slope / n, column - side / n)
        relief = np.abs(at(depth, *one) - at(depth, *two)) / (apart * view.step)
        tone = np.minimum(np.abs(at(colour, *one) - at(colour, *two)).sum(2), 0.6)
        return float(np.minimum(relief, 0.3).mean() + 0.3 * tone.mean() + 0.02 * abs(slope) + 0.01 * abs(shift)), float(np.median(relief))

    best = (0.0, 0.0)
    for wide, lean, many in ((0.24, 0.12, 13), (0.03, 0.03, 7), (0.01, 0.01, 5)):
        best = min(((best[0] + i, best[1] + j) for i in np.linspace(-wide, wide, many) for j in np.linspace(-lean, lean, 7)), key=lambda q: odd(*q)[0])
    x, y = view.place(np.array(line), np.array(mid + best[0] * apart))
    return Mirror(float(x), float(y), -best[1], odd(*best)[1])


def paired(points: Dict[str, Point], line: Mirror) -> Dict[str, Point]:
    """The points of an even face: both sides alike, the middle ones on the line. What clearly differs, as one raised brow, stays."""
    apart, out = float(np.linalg.norm(middle(points, "l") - middle(points, "r"))), {}
    for k, v in points.items():
        other = line.onto(v) if twin(k) == k else line.other(points[twin(k)])
        near = k.startswith("eye_") or np.linalg.norm(other - v) < ALIKE * apart
        q = (np.array(v, float) + other) / 2 if twin(k) != k else other
        out[k] = (float(q[0]), float(q[1])) if near else v
    return out


def ring(line: np.ndarray, side: str) -> Dict[str, np.ndarray]:
    """The eight points of a rim of an eye by a closed line round it: its corners, the middle of the upper and of the lower lid, and between
    them the places where the line bulges most — so that a corner that is not round is not cut."""
    way, many = 1 if side == "l" else -1, len(line)
    first, last = int((line[:, 0] * way).argmin()), int((line[:, 0] * way).argmax())
    halves = [np.array([line[(first + i * step) % many] for i in range(1 + (last - first) * step % many)]) for step in (1, -1)]
    halves.sort(key=lambda q: -q[:, 1].mean())
    out = {"in": line[first], "out": line[last]}
    for lid, q in zip(("top", "low"), halves):
        half = int(np.abs(q[:, 0] - (line[first, 0] + line[last, 0]) / 2).argmin())
        out[lid] = q[half]
        for k, a, b in (("in", 0, half), ("out", half, len(q) - 1)):
            piece, along = q[a:b + 1], np.linspace(0, 1, b - a + 1)
            chord = piece[-1] - piece[0]
            off = np.abs(chord[0] * (piece[:, 1] - piece[0, 1]) - chord[1] * (piece[:, 0] - piece[0, 0])) / max(float(np.linalg.norm(chord)), 1e-12)
            off = np.where((along > 0.15) & (along < 0.85), off, -1)
            out[f"{lid}_{k}"] = piece[int(off.argmax())]
    return out


def filled(points: Dict[str, Point]) -> Dict[str, Point]:
    """All the points of a face by the main ones: what is not told stands where the shapes of a face have it by the proportions."""
    p = {k: np.array(v, float) for k, v in points.items()}
    if any(k not in p for k in MAIN):
        return dict(points)
    e, out = float(np.linalg.norm(middle(points, "l") - middle(points, "r"))), {}
    for s in "lr":
        c = middle(points, s)
        for k in ("top_in", "top_out", "low_out", "low_in"):         # the ellipse of the four of them
            v, h = k.split("_")
            out[f"eye_{s}_{k}"] = c + 0.7071 * np.array([p[f"eye_{s}_{h}"][0] - c[0], p[f"eye_{s}_{v}"][1] - c[1]])
    left, right, mid = p["mouth_l"], p["mouth_r"], p["mouth_mid"]
    wide, lift = left[0] - right[0], mid[1] - (left[1] + right[1]) / 2
    for s, corner, sign in (("l", left, 1), ("r", right, -1)):
        half = np.array([(mid[0] + corner[0]) / 2, (left[1] + right[1]) / 2 + sign * (left[1] - right[1]) / 4 + 0.75 * lift])
        out[f"mouth_{s}_half"] = half
        line = p.get(f"mouth_{s}_half", half)
        for lip in ("top", "low"):
            out[f"lip_{lip}_{s}"] = line + [0, 0.75 * (p[f"lip_{lip}"][1] - mid[1])]
        out[f"nose_{s}"] = p["nose"] + [sign * 0.2 * e, 0.06 * e]
    out["nose_low"] = p["nose"] + [0, min(0.0, max(-0.12 * e, 0.4 * (p["lip_top"][1] - p["nose"][1])))]
    p = {**out, **p}
    down, thin = max(mid[1] - p["chin"][1], 0.3 * e), max(p["lip_low"][1] - p["chin"][1], 0.06 * e)
    top = np.array([p["nose"][0], max((p["eye_l_in"][1] + p["eye_r_in"][1]) / 2, p["nose"][1] + 0.1 * e)])
    out.update({"nose_top": top, "chin_top": p["chin"] + [0, 0.75 * thin], "chin_front": p["chin"] + [0, 0.35 * thin], "neck": p["chin"] - [0, 0.6 * down + 0.35 * e]})
    for s, corner, sign in (("l", left, 1), ("r", right, -1)):
        rim, brow = {k: p[f"eye_{s}_{k}"] for k, _ in RING}, [p[f"brow_{s}_{k}"] for k in ("in", "mid", "out")]
        row = sorted((float(q[0]), float(q[1])) for q in brow)
        for (k, _), share, aside in zip(FOLD, (0.45, 0.9, 1.0, 0.9, 0.5), (-0.02, 0, 0, 0, 0.04)):      # a little under half of the way to the brow
            gap = float(np.interp(rim[k][0], [q[0] for q in row], [q[1] for q in row])) - rim[k][1]
            out[f"fold_{s}_{k}"] = rim[k] + [sign * aside * e, share * float(np.clip(0.45 * gap, 0.05 * e, 0.2 * e))]
        out[f"nose_{s}_side"] = (p[f"nose_{s}"] + top + [sign * 0.1 * e, 0]) / 2
        out[f"cheek_{s}"] = cheek = corner + [sign * 0.2 * e, 0.05 * e]
        out[f"cheek_{s}_top"] = np.array([(corner[0] + sign * 0.12 * e + middle(points, s)[0]) / 2, corner[1] + 0.6 * max(rim["low"][1] - corner[1], 0.2 * e)])
        out[f"cheek_{s}_out"] = np.array([max(sign * rim["out"][0] + 0.12 * e, sign * cheek[0] + 0.15 * e) * sign, rim["low"][1] - 0.08 * e])
        out[f"jaw_{s}"] = jaw = p.get(f"jaw_{s}", np.array([mid[0] + sign * (wide / 2 + max(0.625 * wide, 0.45 * e) * 0.7), mid[1] - 0.7 * down]))
        out[f"jaw_{s}_low"] = np.array([mid[0] + 0.55 * (jaw[0] - mid[0]), p["chin"][1] + 0.3 * (jaw[1] - p["chin"][1])])
        out[f"jaw_{s}_ear"] = np.array([mid[0] + 1.2 * (jaw[0] - mid[0]), mid[1] + 0.25 * e])
        for k, q in zip(("in", "mid", "out"), brow):
            out[f"front_{s}_{k}"] = q + [0, (0.42 if k != "out" else 0.36) * e]
        out[f"temple_{s}"] = brow[2] + [sign * 0.18 * e, -0.04 * e]
    out["front"] = np.array([top[0], (p["brow_l_in"][1] + p["brow_r_in"][1]) / 2 + 0.42 * e])
    return {k: (float(v[0]), float(v[1])) for k, v in {**out, **p}.items()}


def settled(view: View, points: Dict[str, Point]) -> Dict[str, Point]:
    """All the points of a face, and none of the reckoned ones off its front: a jaw, a temple or a forehead stands no farther than the surface goes."""
    out = filled(points)
    if any(k not in out for k in MAIN):
        return out
    e, own = float(np.linalg.norm(middle(out, "l") - middle(out, "r"))), set(points)
    deep = np.where(np.isfinite(view.depth), view.depth, -np.inf)

    def at(q: np.ndarray) -> float:
        row, column = (int(np.clip(np.rint(v), 0, view.n - 1)) for v in view.pixel(*q))
        return float(deep[row, column])

    heart = {k: np.array(out[k]) for k in ("nose_top", "mouth_mid")}
    for k in GUESSED:
        if k in own or k.startswith(("fold_", "chin", "neck", "nose_")):
            continue
        q, home = np.array(out[k]), heart["nose_top" if k.startswith(("front", "temple", "cheek")) else "mouth_mid"]
        if twin(k) == k:
            home = np.array([q[0], home[1]])
        elif not k.startswith("front"):
            home = np.array([home[0], q[1]])
        base = at(home)
        if not np.isfinite(base):
            continue
        for share in np.linspace(1, 0.4, 25):
            if at(home + share * 1.04 * (q - home)) > base - 0.75 * e:
                break
        out[k] = tuple(float(v) for v in home + share * (q - home))
    return out


def of_reader(view: View, answer: Dict[str, Any]) -> Optional[Dict[str, Point]]:
    """The points by the lines the reader of faces has drawn over the picture (``--dots``)."""
    frame = (answer.get("frames") or [{}])[0]
    if not frame.get("ok") or "d" not in frame:
        return None
    rows, lines, start = np.array(frame["d"], float).reshape(-1, 2) / 1e4 * view.n, {}, 0
    for name, many, _ in answer["dots"]:
        x, y = view.place(rows[start:start + many, 1] - 0.5, rows[start:start + many, 0] - 0.5)
        lines[name] = np.stack([x, y], 1)
        start += many
    out: Dict[str, Point] = {}
    for s, sign in (("l", 1), ("r", -1)):
        eye, brow = lines[f"eye_{s}"], lines[f"brow_{s}"]
        # its line of an eye goes from the outer corner over the upper lid
        out.update({f"eye_{s}_{k}": tuple(q) for k, q in zip(("out", "top_out", "top", "top_in", "in", "low_in", "low", "low_out"), eye)})
        brow = brow[np.argsort(brow[:, 0] * sign)]
        out.update({f"brow_{s}_in": tuple(brow[0]), f"brow_{s}_mid": tuple(brow[len(brow) // 2]), f"brow_{s}_out": tuple(brow[-1])})
    lips, mouth = lines["lips"], lines["mouth"]
    left, right = lips[lips[:, 0].argmax()], lips[lips[:, 0].argmin()]
    middle = np.abs(mouth[:, 0] - (left[0] + right[0]) / 2) < 0.25 * (left[0] - right[0])
    mid = mouth[middle] if middle.any() else mouth
    out.update({"nose": tuple(lines["nose"][-1]), "mouth_l": tuple(left), "mouth_r": tuple(right), "mouth_mid": (float((left[0] + right[0]) / 2), float(mid[:, 1].mean())),
                "lip_top": tuple(lips[lips[:, 1].argmax()]), "lip_low": tuple(lips[lips[:, 1].argmin()]), "chin": tuple(lines["oval"][lines["oval"][:, 1].argmin()])})
    for s, corner in (("l", left), ("r", right)):       # the contours half way to the corners
        x = (corner[0] + (left[0] + right[0]) / 2) / 2
        inner, outer = across(mouth, x), across(lips, x)
        if inner and outer:
            out.update({f"mouth_{s}_half": (x, sum(inner) / 2), f"lip_top_{s}": (x, outer[1]), f"lip_low_{s}": (x, outer[0])})
    return settled(view, {k: (float(v[0]), float(v[1])) for k, v in out.items()})


def across(line: np.ndarray, x: float) -> Optional[Tuple[float, float]]:
    """The lowest and the highest place of a closed line at ``x``."""
    a, b = line, np.roll(line, -1, 0)
    hit = (a[:, 0] - x) * (b[:, 0] - x) <= 0
    if not hit.any():
        return None
    a, b = a[hit], b[hit]
    wide = np.where(np.abs(b[:, 0] - a[:, 0]) < 1e-12, 1.0, b[:, 0] - a[:, 0])
    y = a[:, 1] + (b[:, 1] - a[:, 1]) * np.clip((x - a[:, 0]) / wide, 0, 1)
    return float(y.min()), float(y.max())


# ---------- by what a face looks like ----------

def _spots(grey: np.ndarray, inside: np.ndarray, wide: float) -> List[Tuple[float, float, float, float]]:
    """Dark round spots with something lighter around: ``(row, column, radius, how clear)``."""
    import cv2

    out = []
    levels = np.quantile(grey[inside], [0.04, 0.08, 0.13, 0.2, 0.3])
    # a large pupil touches the black line of the lid or the lashes: what is thinner than the pupil is wiped away
    for level, thin in ((q, k) for q in np.unique(levels) for k in (0.012, 0.035, 0.07)):
        dark = cv2.morphologyEx(((grey < level) & inside).astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(wide * thin)) | 1,) * 2))
        many, labels, stats, middle = cv2.connectedComponentsWithStats(dark, connectivity=4)
        for i in range(1, many):
            x, y, w, h, area = stats[i]
            r = float(np.sqrt(area / np.pi))
            if not 0.018 * wide < r < 0.13 * wide or not 0.42 < w / h < 2.2 or area < 0.5 * w * h:
                continue
            c, q = middle[i][0], middle[i][1]
            yy, xx = np.ogrid[:grey.shape[0], :grey.shape[1]]
            far = (xx - c) ** 2 + (yy - q) ** 2
            ring = (far > (1.25 * r) ** 2) & (far < (1.9 * r) ** 2) & inside
            if ring.sum() < 12:
                continue
            out.append((q, c, r, float(np.quantile(grey[ring], 0.7) - grey[labels == i].mean())))
    return out


def _pair(spots: List[Tuple[float, float, float, float]], axis: float, top: float, tall: float, wide: float, near: Optional[np.ndarray] = None) -> Optional[Tuple[Tuple[float, ...], Tuple[float, ...], float]]:
    """The two spots most like the pupils of one face. ``near``: where the reader has seen the eyes, ``[[row, column] of the right one, of the left
    one]``: it may be wrong by half an eye, but it does not take a braid for one."""
    found = []
    room = NEAR * float(np.linalg.norm(near[1] - near[0])) if near is not None else 1.0
    for a in spots:
        for b in spots:
            if a[1] >= b[1]:
                continue
            r, apart, mid = (a[2] + b[2]) / 2, b[1] - a[1], (a[1] + b[1]) / 2
            if not 3.0 * r < apart < 0.8 * wide or apart < 0.14 * wide:
                continue
            even = np.exp(-((a[0] - b[0]) / (0.5 * r)) ** 2) * np.exp(-(np.log(a[2] / b[2]) / 0.35) ** 2) * np.exp(-((mid - axis) / (0.07 * wide)) ** 2)
            high = np.exp(-(((a[0] + b[0]) / 2 - top - 0.55 * tall) / (0.24 * tall)) ** 2)
            if near is not None:
                off = max(float(np.hypot(*(np.array(p[:2]) - q))) for p, q in zip((a, b), near))
                if off > 1.6 * room:
                    continue
                even, high = np.exp(-((a[0] - b[0]) / (0.7 * r)) ** 2) * np.exp(-(np.log(a[2] / b[2]) / 0.5) ** 2), np.exp(-(off / room) ** 2)
            found.append((a, b, even * high * min(a[3], b[3]) * (r / wide) ** 0.5))
    best = max(found, key=lambda one: one[2], default=None)
    if best is None or best[2] <= 0:
        return None
    # thick lashes end in a black tuft over the outer corner of an eye, as round and as even as a pupil and nearly as clear. Where both are seen,
    # the pupil is the pair under it and nearer to the nose
    def under(one: Tuple[Tuple[float, ...], Tuple[float, ...], float]) -> bool:
        r = (best[0][2] + best[1][2]) / 2
        down, inward = [q[0] - p[0] for p, q in zip(best[:2], one[:2])], [(one[0][1] - best[0][1]), (best[1][1] - one[1][1])]
        return one[2] > TUFT * best[2] and min(down) > 0.8 * r and min(inward) > 0.8 * r and max(np.hypot(down, inward)) < 4.5 * r

    return max(filter(under, found), key=lambda one: one[2], default=best)


def _rim(view: View, colour: np.ndarray, spot: Tuple[float, ...], apart: float) -> Tuple[float, float, float, float]:
    """The ellipse of the opening of an eye around its pupil: where the colours change most all the way round. ``(row, column, half width, half height)``."""
    import cv2

    row, column, r = spot[:3]
    turn = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    best, found = -1.0, (row, column, 1.8 * r, 1.4 * r)
    soft = cv2.GaussianBlur(colour, (0, 0), max(1.0, r * 0.07))
    d = max(1.5, r * 0.12)

    def at(q: np.ndarray, c: np.ndarray) -> np.ndarray:
        return soft[np.clip(np.rint(q).astype(int), 0, view.n - 1), np.clip(np.rint(c).astype(int), 0, view.n - 1)]

    for a in np.linspace(1.15, 2.7, 14) * r:
        for b in np.linspace(1.0, 2.2, 11) * r:
            if not 0.45 < b / a < 1.5 or a > 0.45 * apart:
                continue
            for dx in np.array([-0.6, -0.3, 0, 0.3, 0.6]) * r:
                for dy in np.array([-0.45, -0.2, 0, 0.2, 0.45]) * r:
                    if abs(dx) + r * 0.8 > a or abs(dy) + r * 0.75 > b:
                        continue      # the pupil stays inside
                    c, q = column + dx + a * np.cos(turn), row + dy + b * np.sin(turn)
                    step = np.abs(at(q + d * np.sin(turn), c + d * np.cos(turn)) - at(q - d * np.sin(turn), c - d * np.cos(turn))).sum(1)
                    score = np.minimum(step, 0.7).mean() * (a * b / r ** 2) ** 0.5
                    if score > best:
                        best, found = score, (row + dy, column + dx, a, b)
    return found


def _contours(view: View, colour: np.ndarray, eyes: Dict[str, Tuple[float, float, float, float]], even: bool) -> Tuple[float, Dict[str, np.ndarray]]:
    """How clear the rims of the openings of both eyes are, and the rims, near their ellipses, as points ``(row, column)`` all the way round: where what is not like the skin
    beside it ends. An eye is seldom an ellipse, and a lid made by one leaves a gap at its corner. The two of a face are alike: they are looked
    at together first, then, if the face is not ``even``, each for itself near what they have in common. An ellipse may have taken in the lid at
    the nose with the eye: narrower ones are tried too, and the rim is the one that is drawn clearest."""
    found = []
    for narrow, aside in ((1.0, 0.0), (0.8, 0.0), (0.8, 0.15)):
        found.append(_contour(view, colour, eyes, {s: (row, column + aside * a * (1 if s == "l" else -1), a * narrow, b) for s, (row, column, a, b) in eyes.items()}, even))
    cost, rims = min(found, key=lambda one: one[0])
    return -cost, rims


def _contour(view: View, colour: np.ndarray, whole: Dict[str, Tuple[float, float, float, float]], eyes: Dict[str, Tuple[float, float, float, float]], even: bool) -> Tuple[float, Dict[str, np.ndarray]]:
    """The rims near these ellipses with what they cost: the less, the clearer (``_contours``). Never nearer to the pupil than ``CLOSE`` of the
    ``whole`` ellipse: there it is the rim of the pupil itself."""
    import cv2

    many, t = 72, np.arange(CLOSE, 1.601, 0.02)
    turn = np.linspace(0, 2 * np.pi, many, endpoint=False)      # from the temple over the cheek to the nose
    price = {}

    def place(side: str, far: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        row, column, a, b = eyes[side]
        return row + far * b * np.sin(turn)[:, None], column + far * (a if side == "l" else -a) * np.cos(turn)[:, None]

    def at(side: str, far: np.ndarray) -> np.ndarray:
        return soft[tuple(np.clip(np.rint(v).astype(int), 0, view.n - 1) for v in place(side, far))]

    soft = cv2.GaussianBlur(colour, (0, 0), max(0.8, 0.025 * eyes["l"][2]))
    for side in eyes:
        skin = np.median(at(side, np.linspace(1.62, 1.95, 8)), axis=1)
        skin = np.median(np.stack([np.roll(skin, k, 0) for k in range(-4, 5)]), axis=0)
        odd = np.minimum(np.abs(at(side, t) - skin[:, None]).sum(2), 0.8)
        sums, k, w = np.concatenate([np.zeros((many, 1)), np.cumsum(odd, 1)], 1), np.arange(len(t)), 4
        mean = lambda i, j: (sums[:, np.clip(j, 0, len(t))] - sums[:, np.clip(i, 0, len(t))]) / np.maximum(1, np.clip(j, 0, len(t)) - np.clip(i, 0, len(t)))  # noqa: E731,B023
        # and where the colour breaks off: beside a white muzzle the white of an eye is like the skin, but its rim is drawn there too
        seen = at(side, np.concatenate([t[:1] - 0.04, t[:1] - 0.02, t, t[-1:] + 0.02, t[-1:] + 0.04]))
        breaks = np.minimum(np.abs(seen[:, 3:-1] + seen[:, 4:] - seen[:, :-4] - seen[:, 1:-3]).sum(2) / 2, 0.6)
        plain = np.where(t >= 1, np.clip(1 - odd / 0.2, 0, 1), 0) * (t[1] - t[0])
        crossed = np.cumsum(plain, 1) - plain
        # over the black line of the lashes lies the lid, of whatever colour it is: often of another one than the fur
        out_ = np.arange(-7, len(t) + 7)
        tone = at(side, np.clip(t[0] + out_ * (t[1] - t[0]), 0.4, 1.75)).mean(2)
        below, over = (np.max([tone[:, 7 + d * way:7 + d * way + len(t)] for d in range(3, 8)], 0) for way in (-1, 1))
        line = np.clip((np.minimum(below, over) - tone[:, 7:-7] - 0.12) / 0.2, 0, 1) * np.clip(-3 * np.sin(turn), 0, 1)[:, None]
        passed = np.maximum.accumulate(np.concatenate([np.zeros((many, 2)), line[:, :-2]], 1), 1)
        price[side] = mean(k, k + w) - mean(k - w, k) - BREAK * breaks + CROSS * crossed + LINE * passed
        price[side][:, :2] = price[side][:, -2:] = 1.0
        (row, column, a, b), (q, c) = whole[side], place(side, t)
        price[side][np.hypot((q - row) / b, (c - column) / a) < CLOSE] = 1.0
    both = _round(price["l"] + price["r"] + 0.5 * np.abs(t - 1))
    out, cost = {}, 0.0
    for side in eyes:
        own = both if even else _round(price[side] + 0.8 * np.abs(t - t[both][:, None]))
        cost += float(price[side][np.arange(many), own].mean())
        kernel = np.exp(-(np.arange(-3, 4) / 1.5) ** 2 / 2)
        far = sum(np.roll(t[own], d) * v for d, v in zip(range(-3, 4), kernel / kernel.sum()))
        q, c = place(side, far[:, None])
        out[side] = np.concatenate([q, c], 1)
    return cost, out


def _round(price: np.ndarray) -> np.ndarray:
    """The cheapest closed way round a table ``(angle, distance)``: which distance at every angle. Gone round twice, so that its ends meet."""
    many, deep = price.shape
    cost, back = price[0].copy(), []
    for i in range(1, 2 * many):
        near = np.stack([np.concatenate([[np.inf] * max(0, d), cost[max(0, -d):deep - max(0, d)], [np.inf] * max(0, -d)]) + 0.02 * abs(d) for d in range(-3, 4)])
        back.append(near.argmin(0) - 3)
        cost = near.min(0) + price[i % many]
    at, path = int(cost.argmin()), np.zeros(2 * many, int)
    path[-1] = at
    for i in range(2 * many - 1, 0, -1):
        at = path[i - 1] = at - int(back[i - 1][at])
    return np.roll(path[many // 2:many // 2 + many], many // 2)


class Seen(NamedTuple):
    points: Dict[str, Point]
    sure: float                 # 0 — only the proportions of a face were used
    line: Mirror
    drawn: float                # how clear the rims of its eyes are: 1 and more on most faces


def by_look(view: View, pairs: bool = True, near: Optional[np.ndarray] = None) -> Seen:
    """The points by the picture alone, how sure they are, and the middle line of the face.
    ``near``: where the eyes are looked for (``_pair``)."""
    import cv2

    inside = view.part >= 0
    grey, rows = view.colour.mean(2), np.flatnonzero(inside.any(1))
    # the ears go up and to the sides: the middle of the face is where the left half is like the right one
    top, low = float(rows[0]), float(rows[-1])
    wide = float(np.quantile([np.ptp(np.flatnonzero(inside[r])) for r in rows], 0.6))
    level = np.where(inside, grey, 0.5)
    centre, tall = float(np.flatnonzero(inside.any(0)).mean()), low - top
    whole = mirror(view, top + 0.5 * tall, centre, 0.4 * wide)
    axis = float(view.pixel(whole.x, whole.y)[1])
    pair = _pair(_spots(cv2.GaussianBlur(level.astype(np.float32), (0, 0), max(1.0, view.n / 500)), inside, wide), axis, top, tall, wide, near)
    out: Dict[str, Point] = {}
    if pair:
        # in the picture the right eye of the character is to the left
        eyes = {"r": _rim(view, view.colour, pair[0], pair[1][1] - pair[0][1]), "l": _rim(view, view.colour, pair[1], pair[1][1] - pair[0][1])}
        a, b = float(np.mean([e[2] for e in eyes.values()])), float(np.mean([e[3] for e in eyes.values()]))      # both are of one size
        eyes = {s: (e[0], e[1], a, b) for s, e in eyes.items()}
    else:
        eyes = {"r": (top + 0.5 * tall, axis - 0.2 * wide, 0.09 * wide, 0.07 * wide), "l": (top + 0.5 * tall, axis + 0.2 * wide, 0.09 * wide, 0.07 * wide)}
    apart = eyes["l"][1] - eyes["r"][1]
    line = (eyes["l"][0] + eyes["r"][0]) / 2
    mid = (eyes["l"][1] + eyes["r"][1]) / 2
    half_way = mirror(view, line, mid, apart)
    alike = pairs and half_way.even
    if alike:
        if pair:              # the ellipses are reflections of each other
            at = {s: np.array(view.place(np.array(e[0]), np.array(e[1]))) for s, e in eyes.items()}
            for s, o in (("l", "r"), ("r", "l")):
                row, column = view.pixel(*((at[s] + half_way.other(at[o])) / 2))
                eyes[s] = (float(row), float(column), *eyes[s][2:])
        mid = float(view.pixel(*half_way.onto(view.place(np.array(line + 0.4 * apart), np.array(mid))))[1])

    def put(name: str, row: float, column: float) -> None:
        x, y = view.place(np.array(row), np.array(column))
        out[name] = (float(x), float(y))

    turn = np.arange(48) * np.pi / 24
    drawn, rims = _contours(view, view.colour, eyes, alike) if pair else (0.0, {s: np.stack([q + b * np.sin(turn), c + a * np.cos(turn)], 1) for s, (q, c, a, b) in eyes.items()})
    brows = {s: _brow(view, rims[s], (q, c), 1 if s == "l" else -1, apart, mid) for s, (q, c, _a, _b) in eyes.items()}
    if alike:                       # one is lost in the hair, or a lock was taken for it: it is where the other one is
        across_ = {s: [tuple(float(v) for v in view.pixel(*half_way.other(view.place(*np.array(at_, float))))) for at_ in b] for s, b in brows.items() if b is not None}
        far = {s: eyes[s][0] - b[1][0] for s, b in brows.items() if b is not None}
        if len(far) == 1 or len(far) == 2 and np.hypot(*np.subtract(brows["l"][1], across_["r"][1])) > ALIKE * apart:
            o = min(far, key=far.get)
            brows["r" if o == "l" else "l"] = across_[o]
    for s, (q, c, a, b) in eyes.items():
        way = 1 if s == "l" else -1
        rim = rims[s]
        out.update({f"eye_{s}_{k}": (float(v[0]), float(v[1])) for k, v in ring(np.stack(view.place(rim[:, 0], rim[:, 1]), 1), s).items()})
        if brows[s] is not None:
            for k, at_ in zip(("in", "mid", "out"), brows[s]):
                put(f"brow_{s}_{k}", *at_)
            continue
        lift = b + 0.13 * apart
        put(f"brow_{s}_in", q - lift, c - way * a * 0.9); put(f"brow_{s}_mid", q - lift - 0.05 * apart, c); put(f"brow_{s}_out", q - lift, c + way * a * 1.05)
    nose, mouth, half, clear = _mouth(view, grey, inside, line, mid, apart)
    chin = _chin(view, mouth, mid, apart)
    gape = _gape(view, mid, mouth, apart, line + 0.3 * apart, chin)
    if gape is not None:                      # the lips are the edges of the hole
        top_, low_ = (gape(mid)[i] for i in (0, 1))
        left, right = gape.ends
        put("mouth_l", *right); put("mouth_r", *left); put("mouth_mid", (top_ + low_) / 2, mid)
        put("lip_top", top_ - 0.03 * apart, mid); put("lip_low", low_ + 0.03 * apart, mid)
        for s, end in (("l", right), ("r", left)):
            c = (mid + end[1]) / 2
            a, b = gape(c)
            put(f"mouth_{s}_half", (a + b) / 2, c); put(f"lip_top_{s}", a - 0.03 * apart, c); put(f"lip_low_{s}", b + 0.03 * apart, c)
        mouth, chin = (top_ + low_) / 2, max(chin, _chin(view, low_, mid, apart))
    else:
        put("mouth_mid", mouth, mid); put("mouth_l", mouth - 0.02 * apart, mid + half); put("mouth_r", mouth - 0.02 * apart, mid - half)
        put("lip_top", mouth - 0.22 * half, mid); put("lip_low", mouth + 0.26 * half, mid)
    put("chin", chin, mid)
    nose, wing = _tip(view, line, (gape(mid)[0] if gape is not None else mouth), mid, apart) or (nose, 0.2 * apart)
    put("nose", nose, mid); put("nose_l", nose - 0.04 * apart, mid + wing); put("nose_r", nose - 0.04 * apart, mid - wing)
    points = settled(view, out)
    return Seen(paired(points, half_way) if alike else points, float(min(1.0, (pair[2] * 12 if pair else 0.0))) * (0.6 + 0.4 * clear), half_way, drawn / DRAWN)


def _brow(view: View, rim: np.ndarray, eye: Tuple[float, float], way: int, apart: float, mid: float) -> Optional[List[Tuple[float, float]]]:
    """The brow over an eye: a long spot, darker or lighter than the skin round it, over the rim and not touching it. ``(row, column)`` of its end
    at the nose, of its middle and of its outer end; None when there is none."""
    import cv2

    wide = float(np.ptp(rim[:, 1])) / 2
    a, b = int(max(rim[:, 0].min() - 0.75 * apart, 0)), int(eye[0])
    c, d = sorted((int(mid + way * 0.02 * apart), int(eye[1] + way * (wide + 0.4 * apart))))
    c, d = max(c, 0), min(d, view.n - 1)
    if b - a < 8 or d - c < 8:
        return None
    colour = cv2.GaussianBlur(view.colour, (0, 0), max(0.8, 0.012 * apart))[a:b, c:d]
    inside, rows, columns = view.part[a:b, c:d] >= 0, *np.mgrid[a:b, c:d]
    # the eye with its lashes is no brow
    ellipse = np.hypot((columns - (rim[:, 1].max() + rim[:, 1].min()) / 2) / (wide + 0.02 * apart), (rows - (rim[:, 0].max() + rim[:, 0].min()) / 2) / (np.ptp(rim[:, 0]) / 2 + 0.035 * apart))
    skin = inside & (ellipse > 1.05) & (ellipse < 1.5)                  # what is right round the eye
    if skin.sum() < 40:
        return None
    best = None
    grey, base = colour.mean(2), float(np.median(colour.mean(2)[skin]))
    for sign, least in ((1, 0.08), (1, 0.13), (1, 0.2), (1, 0.3), (-1, 0.2)):      # darker, then lighter ones
        mask = cv2.morphologyEx((inside & (ellipse > 1) & (sign * (base - grey) > least)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        many, label, stat, middle_ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for i in range(1, many):
            x, y, w, h, area = stat[i]
            if not (0.75 * wide < w < 2.0 * wide + 0.35 * apart and h < 0.45 * apart and area < 0.8 * w * h + 9 and area > 0.03 * apart * w):
                continue
            if y <= 1 or abs(x + w / 2 + c - eye[1]) > 0.75 * wide or area / w > 0.3 * apart:       # hair or a hat goes on beyond, a shade is thick
                continue
            if a + middle_[i][1] > rim[:, 0].min() - 0.07 * apart:      # the crease of the lid
                continue
            clear = float(abs(base - grey[label == i].mean())) * min(1.0, w / (1.4 * wide)) * (1.0 if sign > 0 else 0.6)
            over = (rim[:, 0].min() - a - middle_[i][1]) / apart        # the shade at the roots of a fringe is darker than the brow, but farther up
            clear *= float(np.clip(1 - (over - 0.3) / 0.6, 0.3, 1))
            if best is None or clear > 1.15 * best[0]:
                best = clear, label == i
    if best is None:
        return None
    seen = np.flatnonzero(best[1].any(0))
    row = np.array([np.flatnonzero(best[1][:, k]).mean() for k in seen])
    ends = [int(0.04 * len(seen)), len(seen) // 2, int(0.96 * (len(seen) - 1))]
    out = [(a + float(np.median(row[max(0, k - 2):k + 3])), float(c + seen[k])) for k in ends]
    return out if way > 0 else out[::-1]


def _mouth(view: View, grey: np.ndarray, inside: np.ndarray, line: float, mid: float, apart: float) -> Tuple[float, float, float, float]:
    """The row of the tip of the nose, the row of the mouth, its half width and how clear it is: a thin dark line across the middle, under the nose."""
    import cv2

    k = max(3, int(apart * 0.09)) | 1
    dark = cv2.morphologyEx(np.where(inside, grey, 0.6).astype(np.float32), cv2.MORPH_BLACKHAT, np.ones((k, 1), np.uint8))
    rows = np.arange(int(line + 0.3 * apart), int(min(line + 1.35 * apart, view.n - 2)))
    near = slice(int(max(0, mid - 0.2 * apart)), int(mid + 0.2 * apart))
    seen = np.array([inside[r, near].mean() for r in rows]) if len(rows) else np.zeros(0)
    if not len(rows) or not seen.any():
        return line + 0.45 * apart, line + 0.8 * apart, 0.3 * apart, 0.0
    # a line right across the middle is the mouth; nothing of a nose is so wide
    likely = np.exp(-((rows - (line + 0.82 * apart)) / (0.33 * apart)) ** 2) * seen * ~_edge(view, rows, mid, apart)
    across = np.array([np.quantile(dark[max(0, r - 1):r + 2, near].max(0), 0.25) for r in rows]) * likely
    slit = float(rows[int(np.argmax(across))]) if across.max() > 0.03 else None
    # the nose: what differs most from the skin around it in the middle of the face
    begin = line + 0.15 * apart

    def spot(end: float) -> Optional[float]:
        band = grey[int(begin):int(min(end, view.n - 1)), int(max(0, mid - 0.08 * apart)):int(mid + 0.08 * apart)]
        odd = np.abs(band.mean(1) - np.median(band)) if band.size else np.zeros(1)
        return begin + float(np.average(np.arange(len(odd)), weights=np.maximum(odd - 0.6 * odd.max(), 0))) if odd.max() > 0.06 else None

    strong = np.array([np.sort(dark[r, near])[-max(1, (near.stop - near.start) // 2):].mean() for r in rows]) * likely

    def under(nose: float) -> Tuple[Optional[int], float, float]:
        """The strongest line under the nose, half of its width, how strong it is."""
        score = strong * (rows > nose + 0.09 * apart)
        most = float(score.max())
        if most < 0.01:
            return None, 0.3 * apart, 0.0
        mouth, half = int(rows[int(np.argmax(score))]), 0.0
        for way in (-1, 1):       # to where the line is lost
            r, lost, x = mouth, 0, int(mid)
            while lost < 0.07 * apart and abs(x - mid) < 0.62 * apart:
                x += way
                if not 0 <= x < view.n:
                    break
                piece = dark[max(0, r - 3):r + 4, x]
                if len(piece) and piece.max() > 0.3 * most:
                    r, lost = max(0, r - 3) + int(piece.argmax()), 0
                else:
                    lost += 1
            half += max(0.0, abs(x - mid) - lost) / 2
        return mouth, half, most

    def beside(row: float) -> float:
        d = view.depth[max(0, int(row) - 2):int(row) + 3]
        d = np.concatenate([d[:, near.start:int(mid - 0.1 * apart) + 1], d[:, int(mid + 0.1 * apart):near.stop]], 1)
        return float(np.median(np.where(np.isfinite(d), d, -np.inf)))

    nose = spot(line + 0.75 * apart) or line + 0.42 * apart
    mouth, half, most = under(nose)
    if slit is not None and abs(nose - slit) < 0.09 * apart:       # was that the nose, or the mouth itself? The mouth is the wider of the two lines
        other = under(slit - 0.1 * apart)
        # the line between the chin and the neck is wide too, but the surface goes far back there; it is looked at beside the nose
        if mouth is None or half < 1.2 * other[1] or beside(mouth) < beside(slit) - 0.35 * apart * view.step:
            mouth, half, most = other
            nose = spot(slit - 0.1 * apart) or _bump(view, begin, slit - 0.1 * apart, mid, apart) or line + 0.55 * (slit - line)       # the nose is over it, and it may have no colour of its own
    if mouth is None:
        return nose, max(nose + 0.3 * apart, line + 0.75 * apart), 0.3 * apart, 0.0
    if mouth - nose < 0.17 * apart:       # that was the cleft between the nose and the mouth
        nose = spot(mouth - 0.2 * apart) or _bump(view, begin, mouth - 0.2 * apart, mid, apart) or nose
    return nose, float(mouth), float(np.clip(half, 0.2 * apart, 0.5 * apart)), float(min(1.0, most / 0.08))


class _Hole:
    """The opening of a mouth that stands open, as an outline in the picture."""

    def __init__(self, outline: np.ndarray) -> None:
        self.outline = outline                   # (row, column)
        self.ends = tuple(outline[int(np.argmin(outline[:, 1] * k))] for k in (1, -1))

    def __call__(self, column: float) -> Tuple[float, float]:
        """The rows of its upper and lower edge at a column."""
        return across(self.outline[:, ::-1], column) or (float(self.outline[:, 0].min()), float(self.outline[:, 0].max()))


def _gape(view: View, mid: float, mouth: float, apart: float, top: float, chin: float) -> Optional[_Hole]:
    """The hole of an open mouth: one full spot under the nose that is not like the skin beside it. A drawn line is no hole: it fills little of
    what it goes round."""
    import cv2

    a, b = int(max(top, 0)), int(min(chin + 0.1 * apart, view.n - 1))
    c, d = int(max(mid - 0.75 * apart, 0)), int(min(mid + 0.75 * apart, view.n - 1))
    if b - a < 8 or d - c < 8:
        return None
    colour = cv2.GaussianBlur(view.colour, (0, 0), max(0.8, 0.012 * apart))[a:b, c:d]
    inside = view.part[a:b, c:d] >= 0
    rows, columns = np.mgrid[a:b, c:d]
    beside = inside & (np.abs(rows - mouth) < 0.25 * apart) & (np.abs(columns - mid) > 0.5 * apart)
    if beside.sum() < 20:
        return None
    # the skin round a mouth may be of two colours, as a white muzzle on grey cheeks
    around_ = inside & (np.hypot((columns - mid) / 0.55, rows - mouth) > 0.45 * apart) & (np.hypot((columns - mid) / 0.9, rows - mouth) < 0.75 * apart)
    skins = [np.median(colour[m], 0) for m in (beside, around_) if m.sum() >= 20]
    odd = np.min([np.abs(colour - s).sum(2) for s in skins], axis=0)
    mask = cv2.morphologyEx((inside & (odd > 0.42)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    many, label, stat, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    best = None
    for i in range(1, many):
        x, y, w, h, area = stat[i]
        if not (0.2 * apart < w < 1.3 * apart and h > 0.13 * apart and x <= mid - c <= x + w and y - 0.1 * apart <= mouth - a <= y + h + 0.1 * apart):
            continue
        if x <= 1 or x + w >= d - c - 1 or y <= 1:         # it goes on beyond: a scarf or the neck, or the nose with the line under it
            continue
        hull = cv2.convexHull(np.argwhere(label == i)[:, ::-1].astype(np.int32))[:, 0]
        if area > 0.6 * cv2.contourArea(hull) and abs(x + w / 2 - (mid - c)) < 0.12 * apart and (best is None or area > best[0]):
            best = area, hull
    return None if best is None else _Hole(best[1][:, ::-1] + [a, c])


def _tip(view: View, line: float, mouth: float, mid: float, apart: float) -> Optional[Tuple[float, float]]:
    """The row of the tip of the nose, what stands out farthest between the eyes and the mouth, and half of its width; None on a flat face."""
    a, b, c = int(max(line + 0.1 * apart, 0)), int(min(mouth - 0.1 * apart, view.n)), max(1, int(0.04 * apart))
    if b - a < 4:
        return None
    depth = np.where(np.isfinite(view.depth), view.depth, float(np.min(view.depth[np.isfinite(view.depth)], initial=0.0)) - apart * view.step)
    strip = lambda x: (np.median(depth[a:b, int(np.clip(x - c, 0, view.n - 2)):int(np.clip(x + c + 1, 1, view.n - 1))], axis=1))  # noqa: E731
    unit, own = apart * view.step, strip(mid)
    out = own - (strip(mid - 0.3 * apart) + strip(mid + 0.3 * apart)) / 2
    top = own.max()
    if out[int(own.argmax())] < 0.05 * unit:
        return None
    row = a + float(np.flatnonzero(own > top - 0.015 * unit).mean())
    r = int(row)
    beside = [np.median(depth[max(0, r - 2):r + 3, np.clip([int(mid - q), int(mid + q)], 0, view.n - 1)]) for q in np.arange(0, 0.42 * apart)]
    fall = top - np.array(beside)
    far = np.flatnonzero(fall > 0.55 * min(fall[-1], 0.6 * unit))
    return row, float(np.clip(far[0] if len(far) else 0.2 * apart, 0.09 * apart, 0.34 * apart))


def _edge(view: View, rows: np.ndarray, mid: float, apart: float) -> np.ndarray:
    """Which rows are the edge of the jaw over the neck: a dark line too, but under a mouth, an open one as well, the jaw comes forward again,
    and here the surface goes back and stays there."""
    c, w = int(np.clip(mid, 1, view.n - 2)), max(1, int(0.04 * apart))
    strip = view.depth[:, max(0, c - w):c + w + 1]
    line = np.median(np.where(np.isfinite(strip), strip, -np.inf), axis=1)
    before = [line[max(0, r - int(0.15 * apart)):max(1, r - int(0.03 * apart))].max() for r in rows]
    after = [line[r + int(0.05 * apart):r + int(0.45 * apart)].max(initial=-np.inf) for r in rows]
    return np.array(after) < np.array(before) - 0.3 * apart * view.step


def _bump(view: View, begin: float, end: float, mid: float, apart: float) -> Optional[float]:
    """The row where the middle of the face stands out most over what is beside it."""
    a, b, c, d = int(begin), int(end), int(max(1, 0.05 * apart)), int(0.22 * apart)
    if b - a < 3 or mid - d - c < 0 or mid + d + c >= view.n:
        return None
    strip = lambda x: np.nanmean(np.where(np.isfinite(view.depth[a:b, int(x) - c:int(x) + c + 1]), view.depth[a:b, int(x) - c:int(x) + c + 1], 0), axis=1)  # noqa: E731
    out = strip(mid) - (strip(mid - d) + strip(mid + d)) / 2
    return a + float(np.argmax(out)) if out.max() > 0.05 * apart * view.step else None


def _chin(view: View, mouth: float, mid: float, apart: float) -> float:
    """The row under the mouth where the surface goes back to the neck."""
    c = int(np.clip(mid, 1, view.n - 2))
    line = np.nanmedian(np.where(np.isfinite(view.depth[:, c - 1:c + 2]), view.depth[:, c - 1:c + 2], -np.inf), axis=1)
    start, end = int(mouth + 0.16 * apart), int(min(mouth + 0.6 * apart, view.n - 1))
    if start >= end:
        return mouth + 0.3 * apart
    most = line[int(mouth):start + 1].max()
    gone = np.flatnonzero(line[start:end] < most - 0.22 * apart * view.step)
    return float(start + gone[0]) if len(gone) else mouth + 0.42 * apart


def middle(points: Dict[str, Point], side: str) -> np.ndarray:
    return np.mean([points[f"eye_{side}_{k}"] for k in ("in", "out", "top", "low")], 0)


def around(points: Dict[str, Point], share: float = 2.1) -> Tuple[float, float, float, float]:
    """The square of a face by its eyes: (left, bottom, right, top)."""
    left, right = middle(points, "l"), middle(points, "r")
    apart, mid = float(np.linalg.norm(left - right)), (left + right) / 2
    return float(mid[0] - share * apart), float(mid[1] - (share + 0.35) * apart), float(mid[0] + share * apart), float(mid[1] + (share - 0.35) * apart)


def propose(view: View, look: Callable[[Tuple[float, float, float, float]], View], reader: Callable[[List[np.ndarray]], List[Optional[Dict[str, Any]]]], pairs: bool = True) -> Dict[str, Any]:
    """``{points, by, sure, mirror}``: a reader of people and a search by the picture, each where it is good. The reader knows a face from a braid but
    draws the large eye of a drawn face too small, and on an animal its eyes stand beside the real ones; so the pupils are looked for near them, on a
    large picture of that place (``look`` takes it), and the rims of the eyes are of the picture. The rest of a face is the reader's when both see
    the same one. The reader is shown the whole head and the face alone: with tall ears on it, it often sees no face. ``pairs``: an even face has
    even points."""
    seen, sure, line, drawn = by_look(view, pairs)
    views = [look(around(seen)), view] if sure > 0.1 else [view]
    if sure >= 0.5:             # the same face once more, large: in the small picture a whisker under an eye runs into its rim
        large = by_look(views[0], pairs, _eyes(views[0], seen))
        if large.sure > sure - 0.2:
            seen, sure, line, drawn = large
    best, first = None, None
    for one, answer in zip(views, reader([v.lit for v in views])):
        read = of_reader(one, answer) if answer else None
        if not read or not _face(read):
            continue
        apart = float(np.linalg.norm(middle(read, "l") - middle(read, "r")))
        if first is not None and max(float(np.linalg.norm(middle(read, s) - middle(first, s))) for s in "lr") < 0.1 * apart:
            continue            # the same face seen twice
        first = first or read
        close = look(around(read))
        for found, how, its_line, clear in (by_look(close, pairs, _eyes(close, read)), (seen, sure, line, drawn)):
            off = max(float(np.linalg.norm(middle(found, s) - middle(read, s))) for s in "lr") / apart
            if how >= 0.5 and (found is not seen or off < FAR) and (best is None or how - off > best[0]):
                best = (how - off, found, read, off, its_line, clear)
    if best is not None and best[0] > (sure - 0.5 if sure >= 0.5 else 0):
        _, found, read, off, line, clear = best
        # an animal: the reader has only led to the place. But a rim that is not clear and stands near what the reader has seen is no eye: a brow, a shade
        if off >= FAR and (clear >= 1 or off >= 2 * FAR):
            return {"points": found, "by": "look", "sure": round(min(0.8, 1 - off, clear * (1 - off)), 2), "mirror": line}
        eyes = found if off < FAR and all(found[f"eye_{s}_top"][1] < read[f"brow_{s}_mid"][1] for s in "lr") else read      # a rim that takes in the brow is not of an eye
        points = settled(view, {**{k: v for k, v in read.items() if k not in GUESSED}, **{k: v for k, v in eyes.items() if k.startswith("eye_")}})
        return {"points": paired(points, line) if pairs and line.even else points, "by": "reader", "sure": round(1 - off, 2), "mirror": line}
    if sure < 0.5 and first is not None:
        line = by_points(view, first)
        return {"points": paired(first, line) if pairs and line.even else first, "by": "reader", "sure": 0.55, "mirror": line}
    return {"points": seen, "by": "look", "sure": round(min(0.8, sure * min(1.0, drawn)), 2), "mirror": line}


def _eyes(view: View, points: Dict[str, Point]) -> np.ndarray:
    """Where the eyes of these points are in a picture: ``[[row, column] of the right one, of the left one]``."""
    return np.array([np.array(view.pixel(*middle(points, s)), float).reshape(2) for s in "rl"])


def _face(read: Dict[str, Point]) -> bool:
    """Whether what the reader has drawn can be a face at all: its eyes are apart and nearly level."""
    left, right = middle(read, "l"), middle(read, "r")
    apart = float(np.linalg.norm(left - right))
    return apart > 1e-9 and abs(left[1] - right[1]) / apart < 0.3


def moved(view: View, points: Dict[str, Point], own: Dict[str, Point], line: Optional[Mirror]) -> Dict[str, Point]:
    """The points of a face after a person has set some of them: ``line`` — the middle line of an even face, where his point sets its twin too.
    What was only reckoned is reckoned anew: with an eye goes the fold over it."""
    if not own:
        return points
    if line is not None:
        own = {**{twin(k): tuple(float(q) for q in line.other(v)) for k, v in own.items() if twin(k) not in own},
               **{k: v if twin(k) != k else tuple(float(q) for q in line.onto(v)) for k, v in own.items()}}
    return settled(view, {**{k: v for k, v in points.items() if k not in GUESSED}, **own})


def by_points(view: View, points: Dict[str, Point]) -> Mirror:
    """The middle line of the face these points are of."""
    (left, right) = (np.array(view.pixel(*middle(points, s))) for s in "lr")
    return mirror(view, float(left[0] + right[0]) / 2, float(left[1] + right[1]) / 2, max(4.0, float(np.hypot(*(left - right)))))


def even(points: Dict[str, Point]) -> List[str]:
    """What is wrong with points a person or an agent has set: a face cannot be made by such ones."""
    lost = [words for name, words, _ in POINTS if name not in points]
    if lost:
        return ["Нет точек: " + ", ".join(lost).lower()]
    wrong = []
    if middle(points, "l")[0] <= middle(points, "r")[0]:
        wrong.append("Левый и правый глаз перепутаны: левый — с левой стороны самого персонажа")
    if points["mouth_l"][0] <= points["mouth_r"][0]:
        wrong.append("Левый и правый углы рта перепутаны")
    for s, his in (("l", "левого"), ("r", "правого")):
        if points[f"eye_{s}_top"][1] <= points[f"eye_{s}_low"][1]:
            wrong.append("Верх глаза стоит ниже его низа")
            continue
        ring = np.array([points[f"eye_{s}_{k}"] for k, _ in RING]) - middle(points, s)
        turn = np.arctan2(ring[:, 1], ring[:, 0])
        steps = (np.diff(np.append(turn, turn[0])) * (-1 if s == "r" else 1) + np.pi) % (2 * np.pi) - np.pi
        if (steps > 0).any() and (steps < 0).any():
            wrong.append(f"Точки {his} глаза перепутаны: они идут по краю века кругом, от носа через верх к виску")
    row = [points[k][0] for k in ("mouth_r", "mouth_r_half", "mouth_mid", "mouth_l_half", "mouth_l")]
    if points["mouth_l"][0] > points["mouth_r"][0] and any(b <= a for a, b in zip(row, row[1:])):
        wrong.append("Точки линии рта перепутаны: они идут от одного угла к другому")
    if points["chin"][1] >= points["mouth_mid"][1]:
        wrong.append("Подбородок стоит выше рта")
    return wrong
