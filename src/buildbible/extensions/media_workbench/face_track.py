"""Raw face measurements -> a face track of the 52 ARKit channels, and a face profile from calibration takes.

Plain Python, no libraries: the measurements come from ``face_worker.py`` (run by the Python that has
the face library); everything here is arithmetic and is tested without it.

The track: ``{"source", "fps", "channels": [52 names], "n", "data": n*52 numbers frame by frame,
"head": n*3 (yaw, pitch, roll in degrees relative to the neutral start), "face_found": share of frames,
"moves": {"names": MOVES, "data": n*11, "rest": 11}, "unseen": [[from, to), …] stretches of frames where the face was
not seen and nobody knows what it did (none: left out)}``.

Steps:

1. frames without a face are filled from their neighbours, and where it is not seen for long the face goes calm;
   light smoothing (gaussian, one frame);
2. the first ``neutral_sec`` of a take is the face at rest (or the face at rest of this character, known from its
   other takes, ``calm``: a take may begin in the middle of a feeling): each score becomes how far it is above
   that rest, so a face that sits off zero at rest (a drawn character's small mouth, high brows) starts
   at zero; measurements of the face become relative to their rest too;
3. what the network misreads on a drawn face is taken from the measurements, relative to the rest (``by_shape``): a
   furious face with bared teeth is a smile to it and its lowered brows are nothing;
4. with a face profile (``calibrate`` over one to four range-of-motion takes) every channel the takes
   reached is stretched so that its p98 becomes 1, and what the network does not see on a drawn face is
   taken from the measurements: closed lids, puffed cheeks, a kiss, an open jaw, the corners of a sad
   mouth. The thresholds come from the extremes the takes showed; a correction whose extreme was not in
   the takes stays off (``profile["seen"]``). Without a profile this step is left out.
"""
from __future__ import annotations

import math
from operator import mul
from typing import Any, Dict, List, Optional, Sequence, Tuple

ARKIT = ["browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight", "cheekPuff",
         "cheekSquintLeft", "cheekSquintRight", "eyeBlinkLeft", "eyeBlinkRight", "eyeLookDownLeft",
         "eyeLookDownRight", "eyeLookInLeft", "eyeLookInRight", "eyeLookOutLeft", "eyeLookOutRight", "eyeLookUpLeft",
         "eyeLookUpRight", "eyeSquintLeft", "eyeSquintRight", "eyeWideLeft", "eyeWideRight", "jawForward", "jawLeft",
         "jawOpen", "jawRight", "mouthClose", "mouthDimpleLeft", "mouthDimpleRight", "mouthFrownLeft",
         "mouthFrownRight", "mouthFunnel", "mouthLeft", "mouthLowerDownLeft", "mouthLowerDownRight",
         "mouthPressLeft", "mouthPressRight", "mouthPucker", "mouthRight", "mouthRollLower", "mouthRollUpper",
         "mouthShrugLower", "mouthShrugUpper", "mouthSmileLeft", "mouthSmileRight", "mouthStretchLeft",
         "mouthStretchRight", "mouthUpperUpLeft", "mouthUpperUpRight", "noseSneerLeft", "noseSneerRight", "tongueOut"]
IX = {c: j for j, c in enumerate(ARKIT)}
GEO = ["lid_l", "lid_r", "mouth_w", "lip_gap", "cheek_w", "corner", "brow_in_l", "brow_in_r", "brow_out_l", "brow_out_r",
       "brow_gap", "lip_up", "lip_low", "corner_l", "corner_r", "chin", "look_x_l", "look_x_r", "look_y_l", "look_y_r", "curve"]
FIRST = 6  # so many of them are measured in the picture; the others come from the points in the space of the head
KEYS = ["brow_in_l", "brow_in_r", "brow_out_l", "brow_out_r", "eye_l", "eye_r", "nose", "lip_top", "lip_low", "corner_l", "corner_r",
        "chin"]
G = {n: i for i, n in enumerate(GEO)}
NO_REST = {c for c in ARKIT if c.startswith("eyeLook")}       # where the eyes look has no "rest"
NO_GAIN = NO_REST | {"mouthPucker", "mouthClose"}             # pucker comes from the measurements; mouthClose corrects
DIFF = {"corner", *GEO[FIRST:]}                               # relative to rest by difference, the rest by ratio
# How far the parts of the face went from its rest, shares of the distance between the outer eye corners: the player of a
# character finds by it how strong the shapes of that very face have to be. `gap`: the lips apart, `wide`: the mouth.
MOVES = ["brow_in_l", "brow_in_r", "brow_out_l", "brow_out_r", "lip_up", "corner_l", "corner_r", "chin", "curve", "gap", "wide"]
UNSEEN = (0.4, 1.0)  # so many seconds away from a face that is seen the known expression starts to fade and is gone
GAP = 0.12           # so many seconds without a face are told: a frame or two are only drawn over by a line
DEAD = 0.03          # noise above rest: stretched three times it would twitch
FINE, SLOW = 1 / 24, 4.5 / 24  # seconds: what is shorter is no movement of a face; what is longer is no trembling of the reader
EYE_SEEN = 0.5       # an eye that shows less of its white and its iris than this is narrower than its lids were read
CLENCHED = (0.7, 0.9)  # so much of the middle of an open mouth is teeth when the jaw is shut
TREMBLE = 2          # what stands out of the slow course by less than so many errors of the reader is its error
MAX_GAIN = 3.0
TILT_FAR = 50.0      # degrees a head is bowed
PROFILE_KIND = "face-profile"
PROFILE_VERSION = 1

# What a correction needs to have been seen in the calibration takes (relative to the rest of each take).
SEEN = {"blink": ("lid_closed", lambda v: v < 0.75), "puff": ("cheek_wide", lambda v: v > 1.04),
        "pucker": ("mouth_narrow", lambda v: v < 0.75), "jaw": ("gap_open", lambda v: v > 0.15),
        "frown": ("corner_low", lambda v: v < -0.012)}
SEEN_WORDS = {"blink": "закрытые веки", "puff": "надутые щёки", "pucker": "губы трубочкой",
              "jaw": "широко открытый рот", "frown": "опущенные уголки рта"}


class Raw:
    """Measurements of one take, gaps filled and the trembling of the reader taken off; ``still``: they are left as they
    are (separate pictures, not a clip)."""

    def __init__(self, data: Dict[str, Any], still: bool = False):
        frames = data.get("frames") or []
        if not frames:
            raise ValueError("в разборе видео нет кадров")
        fps = float(data.get("fps") or 0)
        self.fps = fps if fps > 0 else 24.0
        names = list(data.get("channels") or [])
        where = [IX.get(c) for c in names]
        self.n = len(frames)
        self.ok = [bool(f.get("ok")) and f.get("s") is not None for f in frames]
        if not any(self.ok):
            raise ValueError("лицо не найдено ни на одном кадре")
        far = [0 if good else self.n for good in self.ok]  # frames to the nearest one with a face: there and back
        for order in (range(1, self.n), range(self.n - 2, -1, -1)):
            for i in order:
                far[i] = min(far[i], far[i - order.step] + 1)
        self.believed = [1.0 - ramp(gap / self.fps, *UNSEEN) for gap in far]
        width = len(KEYS) * 3 + 4
        self.shaped = data.get("keys") == KEYS and all(len(f.get("p") or ()) == width for f, good in zip(frames, self.ok) if good)
        scores, head, geo, points = [], [], [], []
        for f, good in zip(frames, self.ok):
            row = [0.0] * len(ARKIT)
            if good:
                for j, v in zip(where, f["s"]):
                    if j is not None:
                        row[j] = float(v)
            scores.append(row)
            head.append([float(v) for v in f["h"]] if good else [0.0] * 3)
            geo.append([float(v) for v in f["g"][:FIRST]] if good else [0.0] * FIRST)
            points.append([float(v) for v in f["p"]] if good and self.shaped else [0.0] * width)
        noise = data.get("noise") or {}
        told = [0.0] * len(ARKIT)
        for j, v in zip(where, noise.get("s") or []):
            if j is not None:
                told[j] = float(v)


        def calmed(rows: List[List[float]], error: Optional[Sequence[float]]) -> List[List[float]]:
            rows = fill(rows, self.ok)
            return rows if still else quiet(rows, self.fps, error, data.get("read"))
        self.scores = calmed(scores, told if noise.get("s") else None)
        self.head = calmed(head, noise.get("h"))
        self.first = calmed(geo, (noise.get("g") or [])[:FIRST] or None)
        self.points = calmed(points, noise.get("p")) if self.shaped else points
        # what the colours of the picture say: how much of each eye is seen, how much of the open mouth is teeth
        self.colour = fill([[float(v) for v in f.get("c") or (1.0, 1.0, 0.0)] for f in frames], self.ok)

    @property
    def face_found(self) -> float:
        return sum(self.ok) / self.n


def stretches(ok: Sequence[bool], fps: float) -> List[List[int]]:
    """Where the face is not seen for longer than ``GAP``: [from, to) frames."""
    out, start = [], None
    for i, good in enumerate([*ok, True]):
        if not good and start is None:
            start = i
        elif good and start is not None:
            if i - start > GAP * fps:
                out.append([start, i])
            start = None
    return out


def fill(rows: List[List[float]], ok: Sequence[bool]) -> List[List[float]]:
    """Frames without a face get the straight line between the nearest frames with one (the ends: the nearest)."""
    known = [i for i, good in enumerate(ok) if good]
    if len(known) == len(rows) or not known:
        return [list(r) for r in rows]
    out = [list(r) for r in rows]
    k = 0
    for i in range(len(rows)):
        if ok[i]:
            continue
        while k + 1 < len(known) and known[k + 1] < i:
            k += 1
        before = known[k] if known[k] < i else None
        after = next((j for j in known[k:] if j > i), None)
        if before is None:
            out[i] = list(rows[after])
        elif after is None:
            out[i] = list(rows[before])
        else:
            t = (i - before) / (after - before)
            out[i] = [a + (b - a) * t for a, b in zip(rows[before], rows[after])]
    return out


def smooth(rows: List[List[float]], sigma: float) -> List[List[float]]:
    """A blur by a bell of ``sigma`` frames."""
    if sigma <= 0 or len(rows) < 2:
        return [list(r) for r in rows]
    r = max(1, int(3 * sigma))
    kernel = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-r, r + 1)]
    total = sum(kernel)
    kernel = [k / total for k in kernel]
    out = []
    for values in zip(*rows):  # the ends stand as long as the bell needs them
        wide = (values[0],) * r + values + (values[-1],) * r
        out.append([sum(map(mul, kernel, wide[i:i + 2 * r + 1])) for i in range(len(rows))])
    return [list(row) for row in zip(*out)]


def places(frames: Sequence[Dict[str, Any]], fps: float) -> List[float]:
    """Where the face is in the picture, moment after moment: the middle and the side of a square, shares of the width of
    the picture; a side of 0: it is not seen. The side goes evenly: a head does not grow from frame to frame."""
    seen = [f.get("at") if f.get("ok") else None for f in frames]
    sides = smooth(fill([[at[2] if at else 0.0] for at in seen], [bool(at) for at in seen]), fps / 4)
    return [round(v, 5) for at, (side,) in zip(seen, sides) for v in ((*at[:2], side) if at else (0, 0, 0))]


def error_of(values: Sequence[float]) -> float:
    """How much a row of numbers trembles, when who read it does not say: from how far a moment lies aside of its two
    neighbours, the middle one of all, so that quick movements here and there do not count."""
    aside = [abs(a - 2 * b + c) for a, b, c in zip(values, values[1:], values[2:])]
    return median(aside) / (0.6745 * math.sqrt(6)) if aside else 0.0


def quiet(rows: List[List[float]], fps: float, noise: Optional[Sequence[float]] = None,
          read: Optional[Sequence[int]] = None) -> List[List[float]]:
    """The trembling of the reader off, the movements kept as they are.

    A brow that is held low is read a little higher and lower three times a second, and ``by_shape`` makes ten times as
    much of it. A stronger blur takes it off together with blinks and starts. So the course is parted in two, the slow one
    and what stands out of it: what stands out by no more than the error of the reader (``noise``, a number for every
    column) goes, what stands out by much stays whole, and between the two it goes over smoothly. ``read``: the moments
    that were read, when a slow camera gave fewer than there are and the others are drawn between them by a line."""
    if len(rows) < 3:
        return [list(r) for r in rows]
    fine, slow = smooth(rows, FINE * fps), smooth(rows, SLOW * fps)
    edge = [TREMBLE * v for v in (noise or [error_of(column([rows[i] for i in read] if read else rows, j)) for j in range(len(rows[0]))])]
    kept = [[max(0.0, 1.0 - (e / (a - b)) ** 2) if a != b else 0.0 for a, b, e in zip(one, base, edge)] for one, base in zip(fine, slow)]
    # what is kept of a moment is kept of the ones beside it too, else the course breaks where a movement begins
    wide = max(1, round(FINE * fps))
    kept = smooth([[max(v) for v in zip(*kept[max(0, i - wide):i + wide + 1])] for i in range(len(kept))], FINE * fps)
    return [[b + (a - b) * k for a, b, k in zip(one, base, share)] for one, base, share in zip(fine, slow, kept)]


def median(values: Sequence[float]) -> float:
    s = sorted(values)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def percentile(values: Sequence[float], q: float) -> float:
    """Linear between the closest ranks (the usual definition)."""
    s = sorted(values)
    if not s:
        return 0.0
    pos = (len(s) - 1) * q / 100.0
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def column(rows: Sequence[Sequence[float]], j: int) -> List[float]:
    return [r[j] for r in rows]


def clip01(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def ramp(v: float, a: float, b: float) -> float:
    return clip01((v - a) / (b - a)) if b != a else (1.0 if v >= b else 0.0)


def shape(p: Sequence[float], bow: float) -> List[float]:
    """``GEO`` after the first six, from the points in the space of the head: how high the inner and the outer end of
    each brow is over its eye, the gap between the brows, the upper lip under the nose, the lower lip over the chin,
    how low the corners of the mouth and the chin are, where the eyes look, the corners of the mouth over its middle.

    ``bow``: the pitch (degrees) the network gives to the calm face that looks straight ahead. It was taught on
    people: to it many drawn faces throw the head back when they do not. Counted from its own zero, the brows of such
    a face that bows go up and its mouth smiles."""
    c, s = math.cos(math.radians(bow)), math.sin(math.radians(bow))
    x = {k: p[i * 3] for i, k in enumerate(KEYS)}
    y = {k: c * p[i * 3 + 1] - s * p[i * 3 + 2] for i, k in enumerate(KEYS)}
    return [y["brow_in_l"] - y["eye_l"], y["brow_in_r"] - y["eye_r"], y["brow_out_l"] - y["eye_l"], y["brow_out_r"] - y["eye_r"],
            x["brow_in_l"] - x["brow_in_r"], y["nose"] - y["lip_top"], y["lip_low"] - y["chin"], y["corner_l"], y["corner_r"], y["chin"],
            *p[len(KEYS) * 3:], (y["corner_l"] + y["corner_r"] - y["lip_top"] - y["lip_low"]) / 2]


def rows_of(raw: Raw) -> Dict[str, List[List[float]]]:
    """What a calm face is remembered by, frame by frame."""
    return {"scores": raw.scores, "first": raw.first, "points": raw.points, "head": raw.head}


def start_of(raw: Raw, neutral_sec: float = 0.4) -> Optional[Dict[str, List[float]]]:
    """The face in the first moments of a take; None when it is not seen there."""
    k = min(raw.n, max(1, int(round(neutral_sec * raw.fps))))
    if not any(raw.ok[:k]) or not raw.shaped:
        return None
    return {name: [round(median(column(rows[:k], i)), 5) for i in range(len(rows[0]))] for name, rows in rows_of(raw).items()}


def calm(starts: Sequence[Dict[str, List[float]]]) -> Optional[Dict[str, List[float]]]:
    """The face at rest of one character: the middle one of how its takes begin. Most of them begin with a calm face,
    and the few that begin with a furious one do not move the middle. Two takes tell nothing about which is calm."""
    if len(starts) < 3:
        return None
    return {k: [median([s[k][i] for s in starts]) for i in range(len(rows))] for k, rows in starts[0].items()}


class Rested:
    """A take relative to its neutral start, or to the face at rest that is given: scores above rest, head and
    measurements relative to rest."""

    def __init__(self, raw: Raw, neutral_sec: float = 0.4, known: Optional[Dict[str, List[float]]] = None, ahead: bool = False):
        k = min(raw.n, max(1, int(round(neutral_sec * raw.fps))))
        rest = known["scores"] if known else [median(column(raw.scores[:k], j)) for j in range(len(ARKIT))]
        # `ahead`: the known face looked straight ahead before this very camera, so the head is counted from there too
        hrest = list(known["head"]) if known and ahead else [median(column(raw.head[:k], i)) for i in range(3)]
        bow = known["head"][1] if known else hrest[1]
        geo = [[*g, *(shape(p, bow) if raw.shaped else [0.0] * (len(GEO) - FIRST))] for g, p in zip(raw.first, raw.points)]
        grest = [*known["first"], *shape(known["points"], bow)] if known else [median(column(geo[:k], i)) for i in range(len(GEO))]
        self.rest = rest
        self.scores = []
        for row in raw.scores:
            out = list(row)
            for j, c in enumerate(ARKIT):
                if c not in NO_REST:
                    out[j] = clip01((row[j] - rest[j] - DEAD) / max(1.0 / 3.0, 1.0 - rest[j] - DEAD))
            self.scores.append(out)
        self.geo = [[(g[i] - grest[i]) if GEO[i] in DIFF else g[i] / max(grest[i], 1e-6) for i in range(len(GEO))]
                    for g in geo]
        for g, h, seen in zip(self.geo, raw.head, raw.colour):
            for eye, share in zip((G["lid_l"], G["lid_r"]), seen):
                g[eye] /= tilted(h[1] - bow)
                g[eye] += min(0.0, ramp(share, 0.0, EYE_SEEN) - min(1.0, g[eye]))
        self.teeth = [seen[2] for seen in raw.colour]
        self.gabs, self.shaped, self.yaw = geo, raw.shaped, [h[0] for h in raw.head]
        if raw.shaped:
            self.geo = [whole(g, yaw) for g, yaw in zip(self.geo, self.yaw)]
        even = [together(row, g, yaw) for row, g, yaw in zip(self.scores, self.geo, self.yaw)]
        self.scores, self.geo = [row for row, _ in even], [g for _, g in even]
        self.wide, self.calm = grest[G["mouth_w"]], grest
        self.apart = [g[G["lip_gap"]] - grest[G["lip_gap"]] for g in geo]
        self.head = [[h[i] - hrest[i] for i in range(3)] for h in raw.head]


def tilted(pitch: float) -> float:
    """How much lower an open eye is in the picture of a head that is bowed or thrown back by ``pitch`` degrees: the gap
    between the lids is measured in the picture, and without this a man who looks at the floor was read as shutting his
    eyes. Past ``TILT_FAR`` the lids hide one another and the picture tells no more."""
    return math.cos(math.radians(min(TILT_FAR, abs(pitch))))


def whole(g: List[float], yaw: float) -> List[float]:
    """A head turned aside hides one half of the face: that half does what the one that is seen does."""
    k = ramp(abs(yaw), 20.0, 38.0)
    if not k:
        return g
    hidden, seen = ("r", "l") if yaw < 0 else ("l", "r")
    g = list(g)
    for name in ("brow_in_", "brow_out_", "corner_"):
        g[G[name + hidden]] += (g[G[name + seen]] - g[G[name + hidden]]) * k
    return g


def together(row: List[float], g: List[float], yaw: float) -> Tuple[List[float], List[float]]:
    """The lids of a head turned aside go together, as the more open eye says: from aside the reader takes an open eye
    of a drawn face for a shut one, either of the two, and never a shut one for an open one. A face that looks at the
    camera may wink."""
    k = ramp(abs(yaw), 12.0, 26.0)
    if not k:
        return row, g
    row, g = list(row), list(g)
    for name in ("eyeBlink", "eyeSquint"):
        left, right = IX[name + "Left"], IX[name + "Right"]
        least = min(row[left], row[right])
        for j in (left, right):
            row[j] += (least - row[j]) * k
    left, right = G["lid_l"], G["lid_r"]
    most = max(g[left], g[right])
    for i in (left, right):
        g[i] += (most - g[i]) * k
    return row, g


def placed(g: Sequence[float]) -> List[float]:
    """``MOVES`` of a face as they are, from its measurements."""
    return [*(g[G[name]] for name in MOVES[:-2]), g[G["lip_gap"]], g[G["mouth_w"]]]


def moves(rested: "Rested") -> Optional[Dict[str, Any]]:
    """``MOVES`` frame by frame, from the calm face, and that calm face; None for measurements that do not have them."""
    if not rested.shaped:
        return None
    data = []
    for g, apart in zip(rested.geo, rested.apart):
        data += [round(v, 4) for v in [*(g[G[name]] for name in MOVES[:-2]), apart, (g[G["mouth_w"]] - 1.0) * rested.wide]]
    return {"names": list(MOVES), "data": data, "rest": [round(v, 4) for v in placed(rested.calm)]}


def cards(data: Dict[str, Any], names: Sequence[str]) -> Dict[str, Any]:
    """What the reader sees when one shape of a character is on: ``data`` are the measurements of its pictures, the
    first one with the calm face, the others with the shapes ``names``.

    The reader sees less than there is, and not evenly: on a drawn face the outer end of a brow goes four times farther
    than it says. Measured by the same reader, a shape and the face of a video speak one language."""
    raw = Raw(data, still=True)
    if not raw.shaped or not raw.ok[0]:
        raise ValueError("на снимке спокойного лица персонажа лицо не найдено")
    if raw.n != len(names) + 1:
        raise ValueError("снимков лица не столько, сколько форм")
    bow = raw.head[0][1]
    seen = [placed([*g, *shape(p, bow)]) for g, p in zip(raw.first, raw.points)]
    return {"names": list(MOVES), "rest": [round(v, 4) for v in seen[0]],
            "change": {name: [round(a - b, 4) for a, b in zip(row, seen[0])] for name, row, ok in zip(names, seen[1:], raw.ok[1:]) if ok}}


def calibrate(takes: Sequence[Raw], names: Sequence[str] = (), neutral_sec: float = 0.4) -> Dict[str, Any]:
    """A face profile from range-of-motion takes: each starts on a relaxed face, then the face goes
    through its extremes (brows, eyes shut, wide eyes; mouth wide open, kiss, smile, sad, puffed cheeks)."""
    if not takes:
        raise ValueError("для калибровки нужен хотя бы один дубль")
    scores, geo, gabs = [], [], []
    for raw in takes:
        r = Rested(raw, neutral_sec)
        scores += r.scores
        geo += r.geo
        gabs += r.gabs
    gain = {}
    for j, c in enumerate(ARKIT):
        if c in NO_GAIN:
            continue
        peak = percentile(column(scores, j), 98)
        if 0.12 <= peak < 0.98:
            gain[c] = round(min(MAX_GAIN, 1.0 / peak), 3)
    extremes = {
        "lid_closed": percentile([min(g[G["lid_l"]], g[G["lid_r"]]) for g in geo], 2),
        "mouth_narrow": percentile(column(geo, G["mouth_w"]), 2),
        "cheek_wide": percentile(column(geo, G["cheek_w"]), 98),
        "gap_open": percentile(column(gabs, G["lip_gap"]), 98),
        "corner_low": percentile(column(geo, G["corner"]), 2),
    }
    extremes = {k: round(v, 4) for k, v in extremes.items()}
    seen = {name: test(extremes[key]) for name, (key, test) in SEEN.items()}
    return {"kind": PROFILE_KIND, "version": PROFILE_VERSION, "takes": list(names), "neutral_sec": neutral_sec,
            "gain": gain, **extremes, "seen": seen,
            "note": "усиление канала = 1 / p98 по дублям (1..3); крайности лица относительно его покоя в начале дубля"}


def check_profile(profile: Any) -> Dict[str, Any]:
    if not isinstance(profile, dict) or profile.get("kind") != PROFILE_KIND:
        raise ValueError("это не профиль лица (нет «kind»: «face-profile»)")
    gain = profile.get("gain")
    if not isinstance(gain, dict) or any(c not in IX or not isinstance(k, (int, float)) or not 0 < k <= MAX_GAIN
                                         for c, k in gain.items()):
        raise ValueError("в профиле лица неверные усиления каналов")
    for key, _test in SEEN.values():
        if not isinstance(profile.get(key), (int, float)):
            raise ValueError(f"в профиле лица нет величины {key}")
    seen = profile.get("seen") or {}
    return {**profile, "seen": {name: bool(seen.get(name)) for name in SEEN}}


def thresholds(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Where each correction starts and is full, from the extremes of this face."""
    lid = profile["lid_closed"]
    cheek = profile["cheek_wide"]
    gap = profile["gap_open"]
    low = profile["corner_low"]
    return {
        "lid_open": 0.9, "lid_shut": min(0.85, lid + (1.0 - lid) * 0.35),
        "puff_from": 1.0 + (cheek - 1.0) * 0.25, "puff_full": 1.0 + (cheek - 1.0) * 0.85,
        "mouth_narrow": profile["mouth_narrow"],
        "jaw": (0.05, max(0.12, gap)), "kiss": 0.5 * gap, "o": 0.75 * gap,
        # the p2 of the corners in the takes is reached by puffed cheeks and a pout as well, not only by a sad
        # mouth: a frown starts half-way there and is full a third beyond it
        "frown": (abs(low) * 0.5, max(0.012, abs(low) * 1.35)),
    }


def apply_profile(rested: Rested, profile: Dict[str, Any]) -> List[List[float]]:
    p = check_profile(profile)
    t = thresholds(p)
    seen = p["seen"]
    out = []
    for row, g, ga in zip(rested.scores, rested.geo, rested.gabs):
        y = list(row)
        for c, k in p["gain"].items():
            y[IX[c]] = clip01(y[IX[c]] * k)
        gap = ga[G["lip_gap"]]
        if seen["blink"]:
            for side, e in (("Left", "lid_l"), ("Right", "lid_r")):
                blink = ramp(t["lid_open"] - g[G[e]], 0.0, t["lid_open"] - t["lid_shut"])
                j = IX["eyeBlink" + side]
                y[j] = max(y[j], blink)
                for d in ("Down", "Up", "In", "Out"):  # the network reads closing lids as looking down
                    y[IX[f"eyeLook{d}{side}"]] *= 1.0 - blink
        closed = 1.0 - ramp(gap, 0.03, 0.08)
        if seen["puff"]:
            puff = ramp(g[G["cheek_w"]], t["puff_from"], t["puff_full"]) * ramp(-g[G["mouth_w"]], -1.2, -1.0) * closed
            y[IX["cheekPuff"]] = max(y[IX["cheekPuff"]], puff)
        pucker = 0.0
        if seen["pucker"]:
            narrow = ramp(1.0 - g[G["mouth_w"]], 0.15, 0.95 - max(0.1, t["mouth_narrow"]))
            o = ramp(gap, t["kiss"], t["o"]) if seen["jaw"] else 0.0
            pucker = narrow * (1.0 - o)
            y[IX["mouthPucker"]] = pucker
            y[IX["mouthFunnel"]] = max(y[IX["mouthFunnel"]] * (1.0 - pucker), narrow * o)
        if seen["jaw"]:
            j = IX["jawOpen"]
            y[j] = max(y[j], ramp(gap, *t["jaw"]) * (1.0 - pucker))
        if seen["frown"]:
            frown = ramp(-g[G["corner"]], *t["frown"])
            for side in ("Left", "Right"):
                j = IX["mouthFrown" + side]
                y[j] = max(y[j], frown)
        out.append(y)
    return out


def by_shape(rows: List[List[float]], rested: Rested) -> List[List[float]]:
    """The brows, the lips and the lids by where they are, not by what the network calls it.

    The network was taught on photographs. On a drawn face its smile and its raised brows are full at rest already, so
    nothing can be added to them, and lowered brows are not reported at all. The points themselves lie well, and how far
    each went from the calm start is a plain number (shares of the distance between the outer eye corners)."""
    if not rested.shaped:
        return rows
    out = []
    for row, g, apart, teeth in zip(rows, rested.geo, rested.apart, rested.teeth):
        y = list(row)
        bites = ramp(teeth, *CLENCHED)
        # both eyes look at one thing; the network takes the eyes of many drawn faces for lowered ones, and the calm
        # start looks straight ahead
        aside, high = (g[G["look_x_l"]] + g[G["look_x_r"]]) / 2, (g[G["look_y_l"]] + g[G["look_y_r"]]) / 2

        def put(name, value, least=0.0):
            """The larger of the two readings; ``least``: how much of the network's own one is believed."""
            y[IX[name]] = max(y[IX[name]] * least, clip01(value))
        up = g[G["curve"]]
        smiles = ramp(up, -0.015, 0.015)
        for side, e in (("Left", "l"), ("Right", "r")):
            inner, outer, lid = g[G["brow_in_" + e]], g[G["brow_out_" + e]], g[G["lid_" + e]]
            down = ramp(-(0.75 * inner + 0.25 * outer), 0.015, 0.105)
            put("browDown" + side, down, 1.0)
            put("browOuterUp" + side, ramp(outer, 0.015, 0.09))
            put("eyeBlink" + side, ramp(1.0 - lid, 0.45, 0.8), 1.0)
            put("eyeSquint" + side, ramp(1.0 - lid, 0.1, 0.45) * (1.0 - y[IX["eyeBlink" + side]]), 1.0)
            put("eyeWide" + side, ramp(lid, 1.06, 1.4), 1.0 - down)
            put("mouthSmile" + side, ramp(up, 0.015, 0.1), smiles)
            put("mouthFrown" + side, ramp(-up, 0.015, 0.1), 1.0 - smiles)
            put("mouthUpperUp" + side, ramp(-g[G["lip_up"]], 0.02, 0.1), 1.0)
            put("mouthLowerDown" + side, ramp(-g[G["lip_low"]], 0.02, 0.1), 1.0)
            put("mouthStretch" + side, ramp(g[G["mouth_w"]], 1.05, 1.3) * (1.0 - smiles), 1.0)
            put("noseSneer" + side, 0.6 * y[IX["mouthUpperUp" + side]] * down, 1.0)
            out_way = aside if side == "Left" else -aside
            for way, v in (("Out", out_way / 0.28), ("In", -out_way / 0.28), ("Up", high / 0.22), ("Down", -high / 0.22)):
                put("eyeLook" + way + side, v * (1.0 - y[IX["eyeBlink" + side]]))
        put("browInnerUp", ramp((g[G["brow_in_l"]] + g[G["brow_in_r"]]) / 2, 0.015, 0.1))
        put("mouthPucker", ramp(1.0 - g[G["mouth_w"]], 0.15, 0.55), 1.0)
        # a scream or a laugh wider than people laugh is a shut jaw to the network; bared teeth part the lips and leave the chin where it
        # is, but lips farther apart than two rows of teeth part them too
        put("jawOpen", max(min(ramp(apart, 0.05, 0.5), ramp(-g[G["chin"]], 0.02, 0.22)), ramp(apart, 0.24, 0.5)), 1.0)
        y[IX["jawOpen"]] *= 1.0 - bites
        out.append(y)
    return out


def make_track(raw: Raw, source: str, profile: Optional[Dict[str, Any]] = None,
               neutral_sec: float = 0.4, rest: Optional[Dict[str, List[float]]] = None, ahead: bool = False) -> Dict[str, Any]:
    rested = Rested(raw, neutral_sec, rest, ahead)
    rows = by_shape(apply_profile(rested, profile) if profile is not None else rested.scores, rested)
    went = moves(rested)
    # nobody knows what a face does that is not seen for a second: it is calm, not frozen in what it did last
    rows = [[v * k for v in row] for row, k in zip(rows, raw.believed)]
    if went:
        went["data"] = [round(v * raw.believed[i // len(MOVES)], 4) for i, v in enumerate(went["data"])]
    blind = stretches(raw.ok, raw.fps)
    return {"source": source, "fps": round(raw.fps, 3), "channels": list(ARKIT), "n": raw.n,
            "data": [round(v, 4) for row in rows for v in row],
            "head": [round(v, 2) for h in rested.head for v in h], "face_found": round(raw.face_found, 3),
            **({"moves": went} if went else {}), **({"unseen": blind} if blind else {})}


def mirrored(track: Dict[str, Any]) -> Dict[str, Any]:
    """The same face as a mirror shows it: what the left side did the right one does, the head turns the other way."""
    def swap(names: Sequence[str], data: Sequence[float]) -> List[float]:
        other = {"Left": "Right", "Right": "Left", "_l": "_r", "_r": "_l"}
        ends = [next((end for end in other if name.endswith(end)), "") for name in names]
        twin = [names.index(name[:-len(end)] + other[end]) if end and name[:-len(end)] + other[end] in names else i
                for i, (name, end) in enumerate(zip(names, ends))]
        return [data[i + j] for i in range(0, len(data), len(names)) for j in twin]
    out = {**track, "data": swap(track["channels"], track["data"]),
           "head": [v if i % 3 == 1 else -v for i, v in enumerate(track["head"])]}
    if track.get("moves"):
        went = track["moves"]
        out["moves"] = {**went, "data": swap(went["names"], went["data"]), "rest": swap(went["names"], went["rest"])}
    return out


def check_track(track: Any) -> Dict[str, Any]:
    """A track read back from a file: the shape is right, else a plain reason."""
    if not isinstance(track, dict):
        raise ValueError("это не дорожка лица")
    channels, n, data = track.get("channels"), track.get("n"), track.get("data")
    if not isinstance(channels, list) or not channels or not isinstance(n, int) or n < 1:
        raise ValueError("в дорожке нет каналов или кадров")
    if not isinstance(data, list) or len(data) != n * len(channels):
        raise ValueError("в дорожке число значений не равно кадрам × каналам")
    fps = track.get("fps")
    if not isinstance(fps, (int, float)) or not 0 < fps <= 240:
        raise ValueError("в дорожке неверная частота кадров")
    if not all(isinstance(s, list) and len(s) == 2 and all(isinstance(v, int) for v in s) and 0 <= s[0] < s[1] <= n for s in track.get("unseen") or []):
        raise ValueError("в дорожке неверно записаны места, где лица не видно")
    return track


def peaks(track: Dict[str, Any], top: int = 14) -> List[Dict[str, Any]]:
    """The channels that moved most: name, peak value and its time."""
    channels, n, data, fps = track["channels"], track["n"], track["data"], track["fps"]
    width = len(channels)
    found = []
    for j, c in enumerate(channels):
        best, at = 0.0, 0
        for i in range(n):
            v = data[i * width + j]
            if v > best:
                best, at = v, i
        found.append({"channel": c, "peak": round(best, 3), "at": round(at / fps, 2)})
    found.sort(key=lambda p: -p["peak"])
    return found[:top]
