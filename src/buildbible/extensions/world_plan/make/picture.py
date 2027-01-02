"""A picture read as layers of a drawing (V-209): a heat map becomes heights in metres, a drawn map or a view from above - water, woods, houses and roads.

Heights: every dot is looked for on a scale of colours, by its place on the scale and not by how light it is: a red top is high though red
is dark. Which scale it is, is seen from the picture itself. What lies on no scale - a name, a line of ink - is left unknown.
Layers: the picture is brought down to a few colours, each gets a meaning that the person may change; lines of a road are thinned to a line.
A photograph has its things in no colour of their own: there a model finds them (the slot ``picture-to-map``) and gives them back as a picture
painted in the colours of ``MARKS``; it is read here by the same way.
"""
from __future__ import annotations

import base64
import io
import math
from typing import Any, Dict, List, Optional, Tuple

from . import sketch as sk

MOST = 14_000_000
FINE = 512          # dots along a side where the layers are looked for
MEANS = {"land": "Земля", "water": "Вода", "woods": "Лес", "road": "Дорога", "homes": "Дома", "rock": "Горы, скалы", "bare": "Без леса", "skip": "Не учитывать"}
# the colours a model paints what it has found with (comfy_workflow/pack/graphs/map-parts.json); all else is land
MARKS = {"land": "#c8c896", "woods": "#326e3c", "rock": "#8c8c8c", "water": "#2a68be", "road": "#e6be78", "homes": "#be463c"}
# scales of colours from the lowest to the highest
SCALES: Dict[str, Tuple[str, List[str]]] = {
    "heat": ("Тепловая: синий — низ, красный — верх", sk.HEAT),
    "rainbow": ("Радуга", ["#00007f", "#0000ff", "#007fff", "#00ffff", "#7fff7f", "#ffff00", "#ff7f00", "#ff0000", "#7f0000"]),
    "atlas": ("Атлас: зелёный — низ, коричневый и белый — верх", ["#1f6b3a", "#5f9e4f", "#a8c66c", "#ece39a", "#d2a561", "#a8713f", "#7c4a2d", "#a39a94", "#ffffff"]),
    "violet": ("Фиолетовая — жёлтая", ["#440154", "#472d7b", "#3b528b", "#2c728e", "#21918c", "#28ae80", "#5ec962", "#addc30", "#fde725"]),
    "glow": ("Накал: чёрный — низ, жёлтый и белый — верх", ["#000004", "#280b53", "#65156e", "#9f2a63", "#d44842", "#f57d15", "#fac127", "#fcffa4"]),
    "grey": ("Чёрно-белая: белый — верх", ["#000000", "#ffffff"]),
}
FAR = 17.0          # a dot farther from the scale than this is not of it


def _libs():
    try:
        import numpy
        from PIL import Image, ImageOps
        import cv2
        from scipy import ndimage
    except ImportError as exc:
        raise ValueError(f"Для разбора картинок не хватает библиотеки {exc.name}: поставь BuildBible с набором workbench") from None
    return numpy, Image, ImageOps, cv2, ndimage


def _opened(picture: Any, side: int, shift: Any, exact: bool = False):
    """The square of the picture that becomes the map, in so many dots. ``shift`` - where the square stands along the longer side, 0..1;
    ``exact`` - its colours are signs: two of them side by side must not give a third."""
    np, Image, ImageOps, _, _ = _libs()
    if not isinstance(picture, str) or not picture:
        raise ValueError("Нужна картинка: picture — data:image/…;base64,…")
    try:
        data = base64.b64decode(picture.partition(",")[2] if picture.startswith("data:") else picture, validate=True)
        if len(data) > MOST:
            raise ValueError("Картинка больше 14 МБ")
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width * opened.height > 80_000_000:
                raise ValueError("Картинка слишком велика: больше 80 млн точек")
            opened.draft("RGB", (2048, 2048))
            image = ImageOps.exif_transpose(opened).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Картинка не читается: подойдут JPEG, PNG и WebP") from exc
    shift = sk._number(0.5 if shift is None else shift, 0, 1, "shift")
    w, h = image.size
    one = min(w, h)
    left, top = round((w - one) * shift), round((h - one) * shift)
    image = image.resize((side, side), Image.Resampling.NEAREST if exact else Image.Resampling.BOX if one >= side else Image.Resampling.BICUBIC, box=(left, top, left + one, top + one))
    rows = np.asarray(image)
    return rows[..., :3], rows[..., 3] > 127


def _lab(rgb):
    np, _, _, cv2, _ = _libs()
    return cv2.cvtColor((np.asarray(rgb, np.float32) / 255).reshape(-1, 1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3)


def _scale(stops: List[str]):
    np = _libs()[0]
    ends = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in stops], float)
    at = np.linspace(0, len(stops) - 1, 400)
    return np.stack([np.interp(at, range(len(stops)), ends[:, k]) for k in range(3)], 1)


def heights(picture: Any, low: Any, high: Any, scale: Optional[str] = None, turned: bool = False, shift: Any = None) -> Dict[str, Any]:
    """The heights of a heat map in metres; the lowest colour of the scale is ``low``, the highest ``high``. ``turned`` - the scale goes the other way."""
    np, _, _, _, ndimage = _libs()
    from scipy.spatial import cKDTree
    low, high = sk._number(low, sk.LOWEST, sk.HIGHEST, "самое низкое"), sk._number(high, sk.LOWEST, sk.HIGHEST, "самое высокое")
    if low >= high:
        raise ValueError("Самое низкое должно быть ниже самого высокого")
    if scale and scale not in SCALES:
        raise ValueError(f"Шкалы «{scale}» нет: есть {', '.join(SCALES)}")
    times = 3
    rgb, solid = _opened(picture, sk.SIDE * times, shift)
    lab, solid = _lab(rgb), solid.ravel()
    pale = float(np.median(np.hypot(lab[solid, 1], lab[solid, 2]))) < 5 if solid.any() else True
    looks = lambda name: np.array([1.0, 1, 1]) if name == "grey" else np.array([0.45, 1, 1])        # a shade of the relief makes a colour darker, its height is the same
    tried = [scale] if scale else ["grey"] if pale else [k for k in SCALES if k != "grey"]
    found = {}
    for name in tried:
        away, near = cKDTree(_lab(_scale(SCALES[name][1])) * looks(name)).query(lab * looks(name))
        used = np.bincount((near[solid & (away < FAR)] // 50).astype(int), minlength=8) if solid.any() else np.zeros(8)
        found[name] = (float(np.minimum(away[solid], 40).mean()) if solid.any() else 99.0, -int((used > 0.01 * max(1, used.sum())).sum()), name, away, near)
    _, _, name, away, near = min(found.values(), key=lambda f: (round(f[0]), f[1], f[0]))
    part = np.where(solid & (away < (60 if name == "grey" else FAR)), near / 399, np.nan)
    part = 1 - part if turned else part
    side = sk.SIDE
    block = part.reshape(side, times, side, times).transpose(0, 2, 1, 3).reshape(side, side, -1)
    lost = np.isnan(block).sum(-1) > times * times * 0.6
    block = np.where(np.isnan(block).all(-1, keepdims=True), 0, block)
    rows = np.where(lost, np.nan, np.nanmedian(block, -1))
    holes, n = ndimage.label(np.isnan(rows), np.ones((3, 3)))
    if n:       # names and lines over the map: what is small is filled from about it
        size = ndimage.sum_labels(np.ones_like(rows), holes, range(1, n + 1))
        thin = ndimage.distance_transform_edt(np.isnan(rows))
        deep = ndimage.maximum(thin, holes, range(1, n + 1))
        small = np.isin(holes, [k + 1 for k in range(n) if size[k] < 60 or deep[k] < 3.2])
        known = ~np.isnan(rows)
        if known.any():
            weight = ndimage.gaussian_filter(known.astype(float), 2.5)
            full = ndimage.gaussian_filter(np.where(known, rows, 0), 2.5) / np.maximum(weight, 1e-9)
            rows = np.where(small & (weight > 1e-3), full, rows)
    known = ~np.isnan(rows)
    if known.any():
        calm = ndimage.median_filter(np.where(known, rows, np.nanmean(rows)), 3)
        rows = np.where(known, calm, np.nan)
    out = low + rows[::-1] * (high - low)
    return {"heights": [[None if math.isnan(v) else round(float(v), 1) for v in r] for r in out], "scale": name, "scales": [[k, v[0]] for k, v in SCALES.items()], "known": round(float(known.mean()), 3), "range": [low, high]}


# ---- layers ---------------------------------------------------------------------------------------------------------------

def _green(lab: Tuple[float, float, float]) -> bool:
    return math.hypot(*lab[1:]) > 5 and 98 < math.degrees(math.atan2(lab[2], lab[1])) % 360 < 185 or lab[0] < 20


def _dull(lab: Tuple[float, float, float]) -> bool:
    """Stone: neither bright nor green."""
    return math.hypot(*lab[1:]) < 17 and 30 < lab[0] < 78 and not _green(lab) and (math.hypot(*lab[1:]) < 6 or 30 < math.degrees(math.atan2(lab[2], lab[1])) % 360 < 98.1)


def _guess(lab: Tuple[float, float, float], share: float, thin: float, photo: bool, dark: float, faded: bool) -> str:
    """What a colour of a map most often is. ``dark`` - a green darker than this is a wood; ``faded`` - the colours of a camera and not of a painter."""
    light, a, b = lab
    strong, hue = math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360
    if strong > 9 and 195 < hue < 310:
        return "water"
    if thin > 0.62 and light < 30 and strong < 6 and not photo:
        return "skip"           # a line of ink
    if thin > 0.5 and light < 46 and 6 < strong < 22 and 40 < hue < 115 and not faded:
        return "skip"           # the brown edge a painter goes round things with
    if photo and light < 22 and dark:
        return "woods"          # the shade of trees
    if strong > 26 and (hue < 52 or hue > 340) and share < 0.25 and light < 72:
        return "homes"
    if thin > 0.6 and share < 0.2 and not (strong > 14 and 116 < hue < 178):
        return "road"
    if _green(lab) and light < min(56, dark):
        return "woods"
    return "land"


def layers(picture: Any, means: Any = None, shift: Any = None, marked: bool = False) -> Dict[str, Any]:
    """Water, woods, houses and roads of a map or of a view from above, and the colours they were found by. ``means`` - {the name of a colour: what it is}.
    ``marked`` - the picture is the answer of a model, painted in ``MARKS``."""
    np = _libs()[0]
    means = means or {}
    if not isinstance(means, dict) or any(v not in MEANS for v in means.values()):
        raise ValueError(f"means — что значит каждый цвет: {', '.join(MEANS)}")
    rgb, solid = _opened(picture, FINE, shift, marked)
    if marked:
        names = list(MARKS)
        main = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in MARKS.values()], float)
        of = np.argmin(((rgb.reshape(-1, 1, 3) - main[None]) ** 2).sum(-1), 1).reshape(FINE, FINE)
        groups = [(f"m{n}", main[n], of == n, name) for n, name in enumerate(names)]
        return {**_found(groups, solid, means, True), "photo": False}
    groups, spots, faded = _colours(rgb)
    return {**_found(groups, solid, means, spots), "photo": faded}


def _colours(rgb) -> Tuple[List[Tuple[str, Any, Any, str]], bool, bool]:
    """The few colours of a picture: (name, colour, where it is, what it most likely means); whether its things are seen one by one (a flat map has
    quarters and not roofs), and whether it is a photograph."""
    np, _, _, cv2, ndimage = _libs()
    calm = cv2.bilateralFilter(cv2.medianBlur(rgb.copy(), 3), 7, 26, 5)
    busy = float(np.abs(cv2.Laplacian(cv2.cvtColor(calm, cv2.COLOR_RGB2GRAY), cv2.CV_32F)).mean()) > 5.5        # a photograph is full of little spots
    if busy:
        calm = cv2.pyrMeanShiftFiltering(calm, 9, 22)
    lab = _lab(calm).reshape(FINE, FINE, 3)
    faded = float(np.hypot(lab[..., 1], lab[..., 2]).mean()) < 24 and float(lab[..., 0].mean()) < 60     # nobody draws in such dull colours
    photo = busy or faded
    cv2.setRNGSeed(7)
    # colours are looked for where it is flat: on the border of two there is a third one that nobody has painted
    steep = np.max([np.linalg.norm(lab - np.roll(lab, by, axis), axis=-1) for axis in (0, 1) for by in (-3, 3)], 0)
    steep[[0, 1, 2, -1, -2, -3]] = steep[:, [0, 1, 2, -1, -2, -3]] = 99
    flat_ = steep < max(6.0, float(np.percentile(steep, 35)))
    some = lab[flat_][::3].copy()
    _, _, mid = cv2.kmeans(some, 14, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.4), 3, cv2.KMEANS_PP_CENTERS)
    near = lambda: np.argmin(((lab.reshape(-1, 1, 3) - mid[None]) ** 2).sum(-1), 1)
    of = near()
    odd = lab.reshape(-1, 3)[np.sqrt(((lab.reshape(-1, 3) - mid[of]) ** 2).sum(-1)) > 17]
    if len(odd) > 0.004 * FINE * FINE:      # roofs are few and small, but of a colour that nothing else has
        _, own, more = cv2.kmeans(odd.copy(), 4, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 2, cv2.KMEANS_PP_CENTERS)
        many = np.bincount(own.ravel(), minlength=4) > 0.002 * FINE * FINE
        if many.any():
            mid = np.concatenate([mid, more[many]])
            of = near()
    away = np.sqrt(((lab.reshape(-1, 3) - mid[of]) ** 2).sum(-1)).reshape(FINE, FINE)
    if (mixed := (away > 9) & ~flat_).any() and not mixed.all():       # a dot of a border is what lies nearest to it
        j, i = ndimage.distance_transform_edt(mixed, return_distances=False, return_indices=True)
        of = of.reshape(FINE, FINE)[j, i].ravel()
    count = np.bincount(of, minlength=len(mid)).astype(float)
    groups: List[List[int]] = []
    for k in np.argsort(-count):        # shades of one colour are one
        if not count[k]:
            continue
        near = min(groups, key=lambda g: float(np.linalg.norm(mid[g[0]] - mid[k])), default=None)
        if near is not None and (np.linalg.norm(mid[near[0]] - mid[k]) < 11 or count[k] < 0.0015 * FINE * FINE):
            near.append(int(k))
        else:
            groups.append([int(k)])
    groups = groups[:12] if len(groups) <= 12 else [*groups[:11], sum(groups[11:], [])]
    to = np.zeros(len(mid), int)
    for n, g in enumerate(groups):
        to[g] = n
    of = to[of].reshape(FINE, FINE)
    _unmix(of, mid, groups)
    own = {}
    for name, mask in (("rock", _stone(rgb, 0.8 if faded else 0.42)), ("homes", None if faded else _roofs(rgb))):       # these are known by more than their colour
        if mask is not None:
            own[len(groups)] = name
            of[mask] = len(groups)
            groups.append([])
    flat = calm.reshape(-1, 3)
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    middle = [tuple(map(float, _lab(flat[of.ravel() == n].mean(0)[None])[0])) if (of == n).any() else (50.0, 0.0, 0.0) for n in range(len(groups))]
    greens = sorted((c[0], float((of == n).mean())) for n, c in enumerate(middle) if _green(c))
    greens = [g for g in greens if g[1] > 0.02]
    splits = [(b[0] - a[0], b[0]) for k, (a, b) in enumerate(zip(greens, greens[1:])) if sum(g[1] for g in greens[:k + 1]) > 0.07]
    if splits and max(splits)[0] > 6:       # the wood is darker than the meadow
        dark = next(q[1] for q in splits if q[0] > 0.7 * max(splits)[0])
    else:                                   # one green: where it is nearly everywhere, that is a meadow
        dark = 0.0 if sum(g[1] for g in greens) > 0.6 else 56.0
    out = []
    for n in range(len(groups)):
        mask = of == n
        share = float(mask.mean())
        if not share:
            continue
        thick = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, disc).sum() / max(1, mask.sum())
        edge = "rock" in own.values() and _dull(middle[n]) and thick < 0.5        # a grey line far from the mountains is the edge of something else
        out.append((f"c{n + 1}", flat[mask.ravel()].mean(0), mask, own.get(n) or ("skip" if edge else _guess(middle[n], share, 1 - thick, photo, dark, faded))))
    return out, photo, faded


def _found(groups: List[Tuple[str, Any, Any, str]], solid, means: Dict[str, str], spots: bool) -> Dict[str, Any]:
    """The layers of a drawing from the colours and what each of them means."""
    np, _, _, cv2, ndimage = _libs()
    names, colours = list(MEANS), []
    what = np.zeros(solid.shape, int)
    for name, colour, mask, likely in groups:
        share = float(mask.mean())
        if not share:
            continue
        colours.append({"id": name, "colour": "#" + "".join(f"{int(round(v)):02x}" for v in colour), "share": round(share, 4), "means": means.get(name) or likely})
        what[mask] = names.index(colours[-1]["means"])
    what[~solid] = names.index("land")
    skip = what == names.index("skip")
    if skip.any() and not skip.all():
        j, i = ndimage.distance_transform_edt(skip, return_distances=False, return_indices=True)
        what = what[j, i]
    road = what == names.index("road")
    roads = _lines(road)
    if road.any() and not road.all():       # what goes on under a road
        j, i = ndimage.distance_transform_edt(road, return_distances=False, return_indices=True)
        what = what[j, i]
    times = FINE // sk.SIDE

    def rows(name: str, least: float, smooth: int = 0):
        mask = (what == names.index(name)).astype(np.uint8)
        if smooth:
            mask = cv2.morphologyEx(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((smooth, smooth), np.uint8)), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        return mask.reshape(sk.SIDE, times, sk.SIDE, times).mean((1, 3))[::-1] > least
    text = lambda a, one="1": ["".join(one if v else "0" for v in r) for r in a]
    woods, rock = rows("woods", 0.5, 5), rows("rock", 0.5, 5)
    bare = rows("bare", 0.5, 5) | rock
    deep = ndimage.distance_transform_edt(np.pad(rock, 1, mode="edge"))[1:-1, 1:-1]
    high = np.where(rock, 0.55 + 0.45 * np.minimum(1, ndimage.gaussian_filter(deep, 1.2) / max(4.0, float(deep.max()))), np.nan)        # with no map of heights a mountain is at least known to be high
    homes = rows("homes", 0.34)
    if spots or homes.any() and ndimage.label(homes)[1] > 40:        # roofs one by one are a quarter
        homes = ndimage.binary_closing(homes, iterations=2) | homes
    return {"high": [[None if math.isnan(v) else round(float(v), 3) for v in r] for r in high] if rock.any() else None, "layers": {"water": text(rows("water", 0.42, 3)), "woods": ["".join("1" if a else "2" if b else "0" for a, b in zip(p, q)) for p, q in zip(woods, bare)], "homes": text(homes), "roads": roads},
            "colours": colours, "meanings": [[k, v] for k, v in MEANS.items()]}


def _seen(rgb):
    np = _libs()[0]
    lab = _lab(rgb).reshape(*rgb.shape)
    return lab[..., 0], np.hypot(lab[..., 1], lab[..., 2]), np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360


def _stone(rgb, thick: float):
    """Mountains: grey that lies as one piece, its ridges and their shadows together. None - there are none."""
    np, _, _, _, ndimage = _libs()
    light, strong, hue = _seen(rgb)
    grey = (strong < 14) & (light > 18) & (light < 90)
    whole = ndimage.gaussian_filter(grey.astype(np.float32), 9) > thick
    marks, n = ndimage.label(whole)
    size = ndimage.sum_labels(whole, marks, range(n + 1))
    whole &= (size[marks] > 0.008 * grey.size) & ~((strong > 12) & (hue > 195) & (hue < 310))
    return whole if whole.mean() > 0.03 else None


def _roofs(rgb):
    """Roofs of a drawn map: little solid spots of brown, red and straw, three at the least. None - there are none."""
    np, _, _, cv2, ndimage = _libs()
    light, strong, hue = _seen(rgb)
    warm = ((hue < 83) | (hue > 340)) & (((strong > 16) & (light < 58)) | ((strong > 31) & (light < 75)))
    warm = cv2.morphologyEx(warm.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    marks, n = ndimage.label(warm)
    good = []
    for k, (b, a) in enumerate(ndimage.find_objects(marks), 1):
        high, wide = b.stop - b.start, a.stop - a.start
        size = int((marks[b, a] == k).sum())
        if 24 < size < 2600 and max(high, wide) < 3.2 * min(high, wide) and size > 0.42 * high * wide:
            good.append(k)
    mask = cv2.dilate(np.isin(marks, good).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return mask if len(good) > 2 and mask.mean() < 0.12 else None


def _unmix(of, mid, groups) -> None:
    """A thin strip between two colours that is their mixture belongs to them: nobody has painted it."""
    np, _, _, cv2, _ = _libs()
    main = np.array([mid[g[0]] for g in groups])
    share = np.bincount(of.ravel(), minlength=len(groups)) / of.size
    for n in np.argsort(share):
        mask = (of == n).astype(np.uint8)
        if not 0 < share[n] < 0.08 or cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((13, 13), np.uint8)).sum() > 0.25 * mask.sum():
            continue
        near = np.bincount(of[(cv2.dilate(mask, np.ones((7, 7), np.uint8)) > 0) & (mask == 0)], minlength=len(groups)) / max(1, mask.sum())
        for a in range(len(groups)):
            for b in range(a):
                way = main[b] - main[a]
                part = float(np.dot(main[n] - main[a], way) / max(1e-6, np.dot(way, way)))
                if n in (a, b) or min(near[a], near[b]) < 0.15 or not 0.15 < part < 0.85 or np.linalg.norm(main[a] + part * way - main[n]) > 9:
                    continue
                of[mask > 0] = a if part < 0.5 else b
                break
            else:
                continue
            break


def _lines(mask) -> List[Dict[str, Any]]:
    """Roads as lines: the mask is thinned to one dot across, its branches are joined where one goes straight on."""
    np, _, _, cv2, ndimage = _libs()
    from skimage.morphology import skeletonize
    if not mask.any():
        return []
    full = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    marks, n = ndimage.label(full, np.ones((3, 3)))
    size = ndimage.sum_labels(full, marks, range(n + 1))
    full = full * (size[marks] > 90)
    wide = ndimage.distance_transform_edt(np.pad(full, 1, mode="edge"))[1:-1, 1:-1]
    left = {(int(x), int(y)) for y, x in zip(*skeletonize(np.pad(full, 6, mode="edge") > 0)[6:-6, 6:-6].nonzero())}
    if not left:
        return []
    around = lambda p: [q for q in ((p[0] + a, p[1] + b) for a, b in ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (-1, 1), (-1, -1), (1, -1))) if q in left]

    def ways(p):        # a step aside is no branch when one comes there straight
        near = around(p)
        return [q for q in near if p[0] == q[0] or p[1] == q[1] or not ({(p[0], q[1]), (q[0], p[1])} & left)]
    degree = {p: len(ways(p)) for p in left}
    knots = [p for p in left if degree[p] != 2] or [min(left)]
    seen, edges = set(), []
    for start in [*sorted(knots), *sorted(left)]:
        for step in ways(start) if start in knots or start not in seen else ():
            if (start, step) in seen:
                continue
            line = [start, step]
            seen.add((start, step))
            while degree[line[-1]] == 2 and line[-1] != start:
                on = [q for q in ways(line[-1]) if q != line[-2]]
                if not on:
                    break
                line.append(on[0])
            seen.add((line[-1], line[-2]))
            seen.update(line[1:-1])
            edges.append(line)
    long = lambda line: sum(math.dist(a, b) for a, b in zip(line, line[1:]))
    edge = lambda p: min(p[0], p[1], FINE - 1 - p[0], FINE - 1 - p[1]) < 5
    tips = {}
    for line in edges:
        for p in (line[0], line[-1]):
            tips[p] = tips.get(p, 0) + 1
    across = lambda e: float(np.median([wide[y, x] for x, y in e]))
    edges = [e for e in edges if long(e) > max(16, 5 * across(e)) or not any(tips[p] == 1 and not edge(p) for p in (e[0], e[-1]))]       # a little spur is a bump on the side of the road
    joined = True
    while joined:       # at a crossing each goes straight on
        joined, best = False, None
        by: Dict[Tuple[int, int], List[Tuple[int, bool]]] = {}
        for n, e in enumerate(edges):
            for p, first in ((e[0], True), (e[-1], False)):
                key = next((k for k in by if math.dist(k, p) < 7), p)
                by.setdefault(key, []).append((n, first))
        for rows in by.values():
            for a in range(len(rows)):
                for b in range(a + 1, len(rows)):
                    (n, f), (m, g) = rows[a], rows[b]
                    if n == m:
                        continue
                    way = lambda e, first: (lambda p, q: math.atan2(q[1] - p[1], q[0] - p[0]))(*((e[0], e[min(len(e) - 1, 14)]) if first else (e[-1], e[max(-len(e), -15)])))
                    bend = abs(math.remainder(way(edges[n], f) - way(edges[m], g) - math.pi, math.tau))
                    if bend < 0.75 and (best is None or bend < best[0]):
                        best = (bend, n, f, m, g)
        if best:
            _, n, f, m, g = best
            line = [*(edges[n][::-1] if f else edges[n]), *(edges[m] if g else edges[m][::-1])]
            edges = [e for k, e in enumerate(edges) if k not in (n, m)] + [line]
            joined = True
    loose = lambda e: sum(not edge(p) and not any(math.dist(p, q) < 12 for o in edges if o is not e for q in o[::4]) for p in (e[0], e[-1]))
    edges = sorted((e for e in edges if long(e) > (6, 22, 90)[loose(e)]), key=long, reverse=True)[:sk.MOST_ROADS]
    if not edges:
        return []
    for e in edges:     # a road that breaks off just before another one (under a bridge, under trees) goes on to it
        for turn in (0, 1):
            tip, back = (e[-1], e[max(-len(e), -18)]) if turn else (e[0], e[min(len(e) - 1, 17)])
            others = [q for o in edges for q in (o if o is not e else []) if math.dist(tip, q) < 76]
            if edge(tip) or any(math.dist(tip, q) < 9 for q in others):
                continue
            ahead = math.atan2(tip[1] - back[1], tip[0] - back[0])
            on = [q for q in others if abs(math.remainder(math.atan2(q[1] - tip[1], q[0] - tip[0]) - ahead, math.tau)) < (0.7 if math.dist(tip, q) < 46 else 0.3)]
            if on:
                e.insert(len(e) if turn else 0, min(on, key=lambda q: math.dist(tip, q)))
    broad = [across(e) for e in edges]
    most = max(broad)
    out = []
    for e, w in zip(edges, broad):
        soft = [(sum(p[0] for p in part) / len(part), sum(p[1] for p in part) / len(part)) for k in range(len(e)) for r in [min(k, len(e) - 1 - k, 4)] for part in [e[k - r:k + r + 1]]]
        thin = cv2.approxPolyDP(np.array(soft, np.float32).reshape(-1, 1, 2), 1.3, False).reshape(-1, 2)[:sk.MOST_POINTS]
        if len(thin) > 1:
            out.append({"kind": "main" if w > 0.62 * most and long(e) > 34 else "side", "points": [[round(min(1.0, max(0.0, (float(x) + 0.5) / FINE)), 4), round(min(1.0, max(0.0, 1 - (float(y) + 0.5) / FINE)), 4)] for x, y in thin]})
    return out


__all__ = ["MARKS", "MEANS", "SCALES", "heights", "layers"]
