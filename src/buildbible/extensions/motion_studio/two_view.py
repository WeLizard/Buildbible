"""A movement from a video that shows the figure twice, from the front and from the side.

    python two_view.py POINTS.json OUT.glb [--report REPORT.json]

The front view tells how far everything is to the left and right, the side view how far it is ahead and behind, and
both tell the height, so the place of every joint is measured and not guessed. A model trained on ordinary people
guesses the depth from one view, and the short legs of a drawn figure look to it like bent ones: it makes a standing
figure crouch. The skeleton made here has the proportions of the figure in the video, so landing it on the same
character changes almost nothing.

POINTS is what ``video_points.py`` writes with two views. OUT is a skeleton with one clip: a body in a T-pose looking
along +Z, metres, y up, bones named the way every retargeter knows. Needs numpy and scipy, nothing of BuildBible.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import struct
import sys
from pathlib import Path

import numpy as np

HIPS_M = 0.95  # height of the hips of the made skeleton; whoever lands it scales it to the character
NOSE, EYE_L, EYE_R, EAR_L, EAR_R, SHO_L, SHO_R, ELB_L, ELB_R, WRI_L, WRI_R, HIP_L, HIP_R, KNE_L, KNE_R, ANK_L, ANK_R, \
    BIG_L, SMALL_L, HEEL_L, BIG_R, SMALL_R, HEEL_R = range(23)
BODY = 23
FPS = 24.  # what a drawn video runs at when nobody says otherwise
STILL = .15  # heights a second: a foot that moves slower in both views stands
STEP = .875  # seconds: within so many a walking foot comes down
HANGS = .07  # heights: farther from the floor than that it is a leap or a seat, not a slope of the camera
THICK = {"Hips": .05, "Head": .04, "LeftArm": .03, "RightArm": .03, "LeftLeg": .025, "RightLeg": .025, "LeftFoot": .02, "RightFoot": .02}  # heights: the least flesh between a joint and the floor
SLANT = 5.  # the front view may be wrong about the slope of its perspective by a tenth, and about a point by a fiftieth of the height: one over the other
FLAT = .7  # how much a standing foot is trusted to be on the floor, against a point both views see
SOLES = [HEEL_L, HEEL_R, BIG_L, BIG_R, SMALL_L, SMALL_R]
HAND = {"L": 91, "R": 112}  # 21 points each: the wrist, then four of every finger from the thumb
CHAINS = [((HIP_L, KNE_L, ANK_L, HEEL_L, BIG_L, SMALL_L), (HIP_R, KNE_R, ANK_R, HEEL_R, BIG_R, SMALL_R)),
          ((SHO_L, ELB_L, WRI_L), (SHO_R, ELB_R, WRI_R))]
# bones that keep their length; the last number says how strictly (a torso bends, a shin does not)
RODS = [(SHO_L, ELB_L, 1), (SHO_R, ELB_R, 1), (ELB_L, WRI_L, 1), (ELB_R, WRI_R, 1), (HIP_L, KNE_L, 6), (HIP_R, KNE_R, 6),
        (KNE_L, ANK_L, 6), (KNE_R, ANK_R, 6), (ANK_L, HEEL_L, 1), (ANK_R, HEEL_R, 1), (ANK_L, BIG_L, 1), (ANK_R, BIG_R, 1),
        (HEEL_L, BIG_L, 1), (HEEL_R, BIG_R, 1), (BIG_L, SMALL_L, 1), (BIG_R, SMALL_R, 1), (HEEL_L, SMALL_L, 1),
        (HEEL_R, SMALL_R, 1), (HIP_L, HIP_R, 1), (SHO_L, SHO_R, .7), (SHO_L, HIP_L, 1), (SHO_R, HIP_R, 1), (SHO_L, HIP_R, 1), (SHO_R, HIP_L, 1),
        (EAR_L, EAR_R, 1), (EYE_L, EYE_R, 1), (NOSE, EAR_L, 1), (NOSE, EAR_R, 1), (NOSE, EYE_L, 1), (NOSE, EYE_R, 1),
        (EYE_L, EAR_L, 1), (EYE_R, EAR_R, 1)]
# A line across the body looks shorter when the body turns, but a few per cent of it are only the error of the picture,
# and they would make a turn by twenty degrees: so much of these lengths may be missing for nothing.
# A trunk that bends is a little shorter, never by a third: of a figure that sits a model puts the hips where the belt is,
# in front of and over the joint, and only the length of the trunk tells where they are.
SLACK = {(HIP_L, HIP_R): .1, (SHO_L, SHO_R): .1, **{(s, h): .08 for s in (SHO_L, SHO_R) for h in (HIP_L, HIP_R)}}
LONG = {(a, b) for a, b, _ in RODS[:8]} | {(SHO_L, HIP_L), (SHO_R, HIP_R)}  # arms, legs and the sides of the trunk
QUICK = .2  # how calm a heel and a toe go: a running foot turns by a hundred degrees in six frames, a hand does not
DOUBT = .05  # a model names a limb by its look too: the heights must speak against that name clearly, by a share of the figure
GUESS = .15  # how much is believed of a place the front view only carries on from other frames
HELD = .4  # and of a head both views carry on over the shoulders: nothing else tells where it is
SEAT = .13  # how high over the floor the hip joint of a figure that sits on it is, a share of its height when it stands
LEFT_SIDE = [SHO_L, ELB_L, WRI_L, HIP_L, KNE_L, ANK_L, BIG_L, SMALL_L, HEEL_L, *range(HAND["L"], HAND["L"] + 21)]
RIGHT_SIDE = [SHO_R, ELB_R, WRI_R, HIP_R, KNE_R, ANK_R, BIG_R, SMALL_R, HEEL_R, *range(HAND["R"], HAND["R"] + 21)]
MIRROR = {SHO_L: SHO_R, ELB_L: ELB_R, WRI_L: WRI_R, HIP_L: HIP_R, KNE_L: KNE_R, ANK_L: ANK_R, BIG_L: BIG_R, SMALL_L: SMALL_R,
          HEEL_L: HEEL_R, EYE_L: EYE_R, EAR_L: EAR_R, NOSE: NOSE}
MIRROR.update({v: k for k, v in list(MIRROR.items())})


def neighbour(name):
    """A script beside this one: this file is run by its path, so its folder is not where Python looks."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / f"{name}.py")
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


def unit(v, axis=-1):
    return v / np.maximum(np.linalg.norm(v, axis=axis, keepdims=True), 1e-9)


# ---- two pictures -> places ------------------------------------------------------------------------------------

def opening(a, b):
    """The first half a second in which both views see the figure well. It begins as the picture it was drawn from: one
    half looks into the camera, the other aside. Later it may turn, and nothing but this tells which view is which."""
    seen = np.minimum(*(v[:, [NOSE, SHO_L, SHO_R, HIP_L, HIP_R], 2].min(1) for v in (a, b))) > .3
    return np.flatnonzero(seen)[:12] if seen.sum() >= 12 else np.arange(len(a))


def sort_views(views):
    """(front, side): from the front the shoulders and hips are wide, from the side they cover each other."""
    def wide(v):
        v = v[first]
        across = np.abs(v[:, SHO_L, 0] - v[:, SHO_R, 0]) + np.abs(v[:, HIP_L, 0] - v[:, HIP_R, 0])
        long = np.linalg.norm(v[:, SHO_L, :2] - v[:, HIP_L, :2], axis=1) + 1e-6
        return float(np.median(across / long))
    if len(views) != 2:
        raise ValueError("В ролике не нашлось двух видов фигуры: нужен вид спереди и вид сбоку")
    a, b = views
    first = opening(a, b)
    return (a, b) if wide(a) >= wide(b) else (b, a)


def match_scale(front: np.ndarray, side: np.ndarray):
    """The side view drawn at the scale of the front one: ``y_front = k * y_side + d``, by the joints both see."""
    seen = [SHO_L, SHO_R, HIP_L, HIP_R, KNE_L, KNE_R, ANK_L, ANK_R]
    a, b = front[:, seen, 1].ravel(), side[:, seen, 1].ravel()
    w = np.sqrt(np.clip(front[:, seen, 2] * side[:, seen, 2], 0, None)).ravel()
    k, d, trust = 1.0, 0.0, w.copy()
    for _ in range(20):
        m = np.stack([b, np.ones_like(b)], 1) * trust[:, None]
        (k, d), *_ = np.linalg.lstsq(m, a * trust, rcond=None)
        off = np.abs(k * b + d - a)
        trust = w * np.minimum(1, 0.02 * np.ptp(a) / np.maximum(off, 1e-6))
    return float(k), float(d)


def untangle(front: np.ndarray, side: np.ndarray, way: float, fps=FPS):
    """From the side a model easily takes the left leg for the right one. The height of every joint is known from
    the front view, so of the two ways to name the limbs the one that agrees with it is kept, without flicker. The
    limb that is seen better is the near one: that decides where both are at one height.

    A drawn video may also contradict itself: the right arm swings ahead in one half and the left one in the other,
    through the whole clip. Then all the limbs of the side view are named the other way round, the arms together with
    the legs: a figure must not walk with the arm and the leg of one side.

    A front camera that looks from above draws a foot that is behind higher than it is: a knee on the floor and a foot
    behind it look like a leg in the air. So the names are found twice, the second time with what the cameras do taken
    away (``Lens``), measured by the names as they came and by those found first: the names that fit better are kept.

    Changes ``side`` in place; returns the number of the frames where names were exchanged, and which side of the
    figure is the near one there: 1 its left, -1 its right."""
    size, usual = float(np.ptp(front[:, :BODY, 1])), -way
    x = front[..., 0] - float(np.median(front[:, [HIP_L, HIP_R], 0]))

    def found(measured=None):
        told = []
        for near in (usual, -usual):
            lens = None
            if measured is not None:
                z = measured[..., 0] * way
                lens = Lens(front, measured, z - z[:, [HIP_L, HIP_R]].mean(1, keepdims=True), x * near, fps)
            pay, plans = 0. if near == usual else .02 * len(side), []
            for left, right in CHAINS:
                plan, cost = names_kept(front, side, list(left), list(right), near, size, lens, way)
                plans.append(plan)
                pay += cost
            told.append((pay, near, plans))
        return min(told, key=lambda v: v[0])

    def named(plans):
        out = side.copy()
        for (left, right), plan in zip(CHAINS, plans):
            l, r, rows = limb(left, "L", side), limb(right, "R", side), np.flatnonzero(plan)[:, None]
            out[rows, l + r] = out[rows, r + l]
        return out

    first = found()
    _, near, plans = min((found(v) for v in (side, named(first[2]))), key=lambda v: v[0])
    side[:] = named(plans)
    return int(np.max(np.sum(plans, axis=1))), near


def names_kept(front, side, l, r, near, size, lens=None, way=1.):
    """(frames where the two limbs of the side view change names, what it costs), when ``near`` is the near side."""
    z = side[..., 0] * way
    z = z - z[:, [HIP_L, HIP_R]].mean(1, keepdims=True)
    n = (front[..., 0] - float(np.median(front[:, [HIP_L, HIP_R], 0]))) * near

    def higher(mine, other):
        """How much higher a limb is by the side view than by the front one."""
        if lens is None:
            return front[:, mine, 1] - side[:, other, 1]
        _, by_front, by_side = lens.undo(front[:, mine], side[:, other], z[:, other], n[:, mine], 0)
        return by_front - by_side

    def cost(a, b):
        # a camera that looks a little from above draws the near limb lower than the far one: that much is no disagreement
        both = []
        for lower in (0, .02 * size, .04 * size):
            one = np.abs(higher(l, a) + lower * near) * np.minimum(front[:, l, 2], side[:, a, 2])
            two = np.abs(higher(r, b) - lower * near) * np.minimum(front[:, r, 2], side[:, b, 2])
            both.append((one.sum(1) + two.sum(1)) / size)
        return np.min(both, axis=0)
    clear = .5 * (side[:, l, 2].mean(1) - side[:, r, 2].mean(1)) * near  # above nothing: the near limb is named right
    plain, crossed = cost(l, r) + np.maximum(-clear, 0), cost(r, l) + np.maximum(clear, 0)
    if near * way < 0:  # the side view as a side view is: names are changed only where the heights speak clearly
        crossed = crossed + DOUBT
    else:  # its limbs are named the other way round all through the clip
        plain = plain + DOUBT
    return without_jumps(side, l, r, plain, crossed, size)


def without_jumps(view, l, r, plain, crossed, size, trust=None):
    """The cheapest way to name two limbs through a clip: (frames where they change names, what it costs). ``plain`` and
    ``crossed`` are what a frame costs with the names as they are and changed; a joint that jumps when the way of naming
    changes between two frames costs as much as it jumps, by ``trust`` when some of the joints are guesses."""
    def jump(a, b):
        far = np.linalg.norm(view[1:, a, :2] - view[:-1, b, :2], axis=2)
        return (far if trust is None else far * np.minimum(trust[1:, a], trust[:-1, b])).sum(1) / size
    stay, flip = jump(l, l) + jump(r, r), jump(l, r) + jump(r, l)
    best, back = np.stack([plain, crossed], 1), np.zeros((len(view), 2), int)
    for t in range(1, len(view)):
        for now in (0, 1):
            ways = [best[t - 1][was] + (stay[t - 1] if was == now else flip[t - 1]) for was in (0, 1)]
            back[t][now] = int(np.argmin(ways))
            best[t][now] += min(ways)
    now, plan = int(np.argmin(best[-1])), np.zeros(len(view), bool)
    for t in range(len(view) - 1, -1, -1):
        plan[t] = now
        now = back[t][now]
    return plan, float(best[-1].min())


def limb(j, letter, view):
    """The points of a limb with its hand, as many as the view has."""
    return [v for v in (*j, *(HAND[letter] + i for i in range(21 if ELB_L in j or ELB_R in j else 0))) if v < view.shape[1]]


def front_names(front):
    """From the front a model names the limbs right as long as it sees whose they are. Of a figure that lies with its feet
    to the camera it sees soles, and from one frame to the next it takes the left leg for the right one. Nothing moves
    so: a limb keeps the name it had while it was seen well. Gives the view with its limbs named right."""
    out, size = front.copy(), float(np.ptp(front[:, :BODY, 1]))
    sure = np.clip(front[..., 2], 0, 1)
    for left, right in CHAINS:
        l, r = list(left), list(right)
        seen = np.clip((np.minimum(sure[:, l], sure[:, r]).mean(1) - .45) / .25, 0, 1)  # of a limb it hardly sees a model only guesses the name
        plan, _ = without_jumps(front, l, r, np.zeros(len(front)), 2 * DOUBT * seen, size, sure)
        l, r, rows = limb(left, "L", front), limb(right, "R", front), np.flatnonzero(plan)[:, None]
        out[rows, l + r] = front[rows, r + l]
    return out


def on_floor(front, side, size, fps=FPS):
    """Which feet stand still in both views, (frames, 6) in the order of ``SOLES``: a foot that rests anywhere but on the
    floor is rare, and the few such frames do not outweigh the others."""
    out = np.zeros((len(front), len(SOLES)), bool)
    if len(front) < 5:
        return out
    for feet in ((HEEL_L, BIG_L, SMALL_L), (HEEL_R, BIG_R, SMALL_R)):
        still = np.ones(len(front), bool)
        for view in (front, side):
            at = soften(view[:, feet, :2].mean(1), max(1., fps / FPS))
            still &= np.linalg.norm(np.gradient(at, axis=0), axis=1) < STILL / fps * size
            still &= view[:, feet, 2].min(1) > .3
        for a, b in runs(still):
            if b - a >= max(3, round(fps / 6)):
                out[a:b, [SOLES.index(j) for j in feet]] = True
    return out


class Lens:
    """What the two cameras do to one body: ``y_front = (s + a z) (y - c n) + d + b z``, all but ``a`` by frame, where
    ``y = y_side - e n (y_side - level)``: what is nearer to the side camera is larger there too, about the height it looks from.
    The floor is flat: feet that stand are at one height however near they are, and that tells ``c`` and ``e`` better than
    the front view does.

    ``z`` is how far a point is ahead, ``n`` how much nearer it is to the side camera. A nearer point is larger in the
    front picture (``a``) and, when a camera looks a little from above, lower in both (``b``, ``c``). A figure that
    comes to the camera grows (``s``, ``d``). Everything is found from all the joints both views see, smooth in time:
    a drawn video keeps no real camera, its two halves are only alike."""

    def __init__(self, front, side, z, n, fps=FPS):
        from scipy import sparse
        from scipy.sparse.linalg import spsolve

        count, use = len(front), list(range(5, 17)) + [BIG_L, BIG_R]
        size = float(np.ptp(side[:, use, 1]))
        self.level = float(np.median(side[:, [HIP_L, HIP_R], 1]))
        self.feet = feet = on_floor(front, side, size, fps)
        when, which = np.nonzero(feet)
        low, by = side[when, np.array(SOLES)[which], 1] / size, n[when, np.array(SOLES)[which]] / size
        toe = (which >= 2).astype(float)
        goal, y, z, n = (v[:, use].ravel() / size for v in (front[..., 1], side[..., 1], z, n))
        w = np.sqrt(np.clip(front[:, use, 2] * side[:, use, 2], 0, None)).ravel()
        row, frame = np.arange(goal.size), np.repeat(np.arange(count), len(use))
        parts = [y, np.ones_like(y), z, -n]  # s, d, b, c
        last = 4 * count  # a, e, how low the heels stand, how much lower the toes
        see = sparse.csr_matrix((np.concatenate(parts + [z * y, -n * (y - self.level / size)]),
                                 (np.tile(row, 6), np.concatenate([i * count + frame for i in range(4)] + [np.full(row.size, last + i) for i in range(2)]))),
                                shape=(row.size, last + 4))
        # y - c n - e n (y - level) is the floor
        flat = sparse.csr_matrix((np.concatenate([by, by * (low - self.level / size), np.ones_like(low), toe]),
                                  (np.tile(np.arange(low.size), 4), np.concatenate([3 * count + when] + [np.full(low.size, last + i) for i in (1, 2, 3)]))),
                                 shape=(low.size, last + 4))
        see, goal, w = sparse.vstack([see, flat]).tocsr(), np.concatenate([goal, low]), np.concatenate([w, np.full(low.size, FLAT)])
        eye = sparse.identity(count, format="csr")
        step, bend = (eye[1:] - eye[:-1], eye[2:] - 2 * eye[1:-1] + eye[:-2]) if count > 2 else (eye[:0], eye[:0])
        none = sparse.csr_matrix
        # (step, bend, pull to nothing): a flat figure shows no height to measure the scale by, it stays as it was
        calm = [sparse.vstack([step * i, bend * j, eye * k]) for i, j, k in ((8, 60, 0), (0, 60, 0), (.5, 5, .06), (.5, 5, .06))]
        # how much nearer is larger the points tell well: it is held back only as far as a clip with nothing far or near needs it.
        # Held tighter, a foot that goes back in a run on the spot rises as it goes
        calm = sparse.block_diag(calm + [none(np.diag([.1, .1, 0., 0.]))]).tocsr()
        trust = w.copy()
        for _ in range(15):
            m = sparse.vstack([see.multiply(trust[:, None]), calm]).tocsr()
            got = spsolve((m.T @ m + sparse.identity(m.shape[1]) * 1e-9).tocsc(), m.T @ np.concatenate([goal * trust, np.zeros(calm.shape[0])]))
            trust = w * np.minimum(1, .02 / np.maximum(np.abs(see @ got - goal), 1e-6))
        self.grow, self.shift, self.front_down, self.side_down = (got[i * count:(i + 1) * count, None] for i in range(4))
        self.shift, self.near = self.shift * size, float(np.clip(got[last], 0, .6)) / size
        self.side_near = float(np.clip(got[last + 1], 0, 1.)) / size
        self.told = {"near": round(self.near * size, 3), "side_near": round(self.side_near * size, 3), "stands": round(float(feet.any(1).mean()), 2), "grows": round(float(self.grow.max() / self.grow.min()), 3),
                     "front_from_above": round(float(np.abs(self.front_down).max()), 3), "side_from_above": round(float(np.abs(self.side_down).max()), 3)}

    def undo(self, front, side, z, n, middle):
        """(x, y by the front view, y by the side view) at the scale of the side view."""
        larger = self.grow + self.near * z
        return (front[..., 0] - middle) / larger, (front[..., 1] - self.shift - self.front_down * z) / larger, self.level + (side[..., 1] - self.level) * (1 - self.side_near * n) - self.side_down * n


def broad(front, side):
    """The shoulders, the hips and the head of a figure that lies with its feet to the front camera are behind its legs and
    its belly: the front view puts the left and the right one at one place, and the body would lie on its side. How broad
    they are is known from the frames that show them, and what of that the side view does not see goes from it to the other
    camera. Gives the front view with such pairs put apart."""
    out = front.copy()
    for left, right in ((SHO_L, SHO_R), (HIP_L, HIP_R), (EAR_L, EAR_R), (EYE_L, EYE_R)):
        pair = [left, right]
        seen = np.clip((front[:, pair, 2].min(1) - .35) / .15, 0, 1)
        if seen.max() < 1 or seen.min() == 1:
            continue
        apart = front[:, left, 0] - front[:, right, 0]
        aside = side[:, left, :2] - side[:, right, :2]
        wide = float(np.quantile(np.hypot(apart, aside[:, 0])[seen == 1], WIDE))
        # to which side the left one was when both were seen: from the frame before, for the first ones from the frame after
        at = np.where(seen == 1, np.arange(len(front)), -1)
        last, first = np.maximum.accumulate(at), int(np.argmax(seen == 1))
        to = np.sign(apart)[np.where(last < 0, first, last)]
        hidden = np.sqrt(np.clip(wide ** 2 - (aside ** 2).sum(1), 0, None)) * to
        middle, half = front[:, pair, 0].mean(1), (apart * seen + hidden * (1 - seen)) / 2
        # both at one place are one of them seen twice: the middle is where it was over the hips while they were two
        one, hips = (np.abs(apart) < .25 * np.abs(hidden)) & (seen < 1), front[:, [HIP_L, HIP_R], 0].mean(1)
        if left != HIP_L and one.any() and not one.all():
            at = np.arange(len(front))
            middle = np.where(one, hips + np.interp(at, at[~one], (middle - hips)[~one]), middle)
        out[:, left, 0], out[:, right, 0] = middle + half, middle - half
        out[:, pair, 2] = np.maximum(out[:, pair, 2], .5 * (1 - seen)[:, None])
    return out


def in_reach(front, side):
    """A hand the front view does not see it puts anywhere, mostly onto the other hand. A joint farther from the one before
    it than the bone between them is long is not that joint, and of two hands at one place that are hardly seen one is the
    other: the farther from its elbow. Such a place is not believed: the joint is held where it was by the one before it."""
    out, size = front.copy(), float(np.ptp(front[:, :BODY, 1]))
    far = lambda i, j: np.hypot(front[:, i, 0] - front[:, j, 0], front[:, i, 1] - front[:, j, 1])

    def bone(i, j):
        seen = front[:, [i, j], 2].min(1)
        return float(np.median(np.hypot(far(i, j), side[:, i, 0] - side[:, j, 0])[seen >= np.quantile(seen, .7)]))

    def held(lost, before, joints):
        for j in joints:
            if lost.any() and not lost.all():
                by, at = out[:, j, 0] - out[:, before, 0], np.arange(len(front))
                out[lost, j, 0] = out[lost, before, 0] + np.interp(at[lost], at[~lost], by[~lost])
            out[lost, j, 2] = np.minimum(out[lost, j, 2], GUESS)

    for left, right in (((SHO_L, ELB_L, WRI_L), (SHO_R, ELB_R, WRI_R)), ((HIP_L, KNE_L, ANK_L), (HIP_R, KNE_R, ANK_R))):
        def one(l, r):
            return (far(l, r) < .05 * size) & (front[:, [l, r], 2].max(1) < .5)
        nearer = far(*left[1:]) < far(*right[1:])
        ends, middles = one(left[2], right[2]), one(left[1], right[1])
        # a knee both legs share belongs to the leg it lies between, as a toe to the foot it is near
        way = far(left[0], left[1]) + far(left[1], left[2]) - far(right[0], right[1]) - far(right[1], right[2])
        for (a, b, c), other, taken in ((left, ends & ~nearer, middles & (way > 0)), (right, ends & nearer, middles & (way <= 0))):
            first, second = bone(a, b), bone(b, c)
            # a tail looks like a leg: the knee goes to its tip, and the shin from there is long. Where the foot is within the
            # reach of the leg and the shin is not, it is the knee that is somewhere else
            lost = (far(a, b) > 1.5 * first) | taken | ((far(b, c) > 1.5 * second) & (far(a, c) < 1.15 * (first + second)))
            gone = other | np.where(lost, far(a, c) > 1.5 * (first + second), far(b, c) > 1.5 * second)
            held(lost, a, [b])
            held(gone, b, [c])
            chain = next(v for v in (*CHAINS[0], *CHAINS[1]) if c in v)
            held(gone, c, [j for j in limb(chain, "L" if c == left[2] else "R", front) if j not in (a, b, c)])
    for l, r in ((BIG_L, BIG_R), (SMALL_L, SMALL_R)):
        both, mine = one(l, r), far(ANK_L, l) < far(ANK_R, r)
        held(both & ~mine | (far(ANK_L, l) > 1.5 * bone(ANK_L, l)), ANK_L, [l])
        held(both & mine | (far(ANK_R, r) > 1.5 * bone(ANK_R, r)), ANK_R, [r])
    return out


HEAD = [NOSE, EYE_L, EYE_R, EAR_L, EAR_R]
BESIDE = 12  # frames that see the head, to each side: how it was held beside a gap is the middle of them
FACE_SEEN = .45  # how sure a view is of the points of a head it sees: of one behind an arm or a prop it is less sure and puts them anywhere
PLAIN = .6  # and of one it sees plainly: the crown of one who lies on his face tells the front view little, the side one sees his head


def head_held(front, side, way):
    """A head behind a raised arm, or behind what the hand holds, a model still finds: the nose at the back of it, the ears on
    the prop, and the head of the movement would hang upside down. Where one of the views hardly sees it and the other not
    plainly, or the nose is behind the ears while the front view looks into the face, its points are not believed: the head
    stays over the shoulders as it was in the nearest frames that do see it. Gives both views and the frames where it was held so;
    of a head that no frame sees the points are left as they are, and ``body`` does without them."""
    size, middle = float(np.ptp(side[:, :BODY, 1])), lambda v, a, b: (v[:, a] + v[:, b]) / 2
    less, more = np.sort([v[:, HEAD, 2].mean(1) for v in (front, side)], axis=0)
    into = np.minimum(front[:, SHO_L, 0] - front[:, SHO_R, 0], front[:, EAR_L, 0] - front[:, EAR_R, 0]) > 0
    lost = ((less < FACE_SEEN) & (more < PLAIN)) | (into & (way * (side[:, NOSE, 0] - middle(side, EAR_L, EAR_R)[:, 0]) < -.02 * size))
    for a, b in runs(~lost):
        if b - a < 4 and b - a < len(lost):  # a guess that happens to look right for a moment
            lost[a:b] = True
    if not lost.any() or lost.all():
        return front, side, lost
    # not the one frame beside the gap tells how it was, there the model is only about to lose it, but some of them together
    out, at, good = [], np.arange(len(front)), np.flatnonzero(~lost)
    near = np.clip(np.arange(len(good))[:, None] + np.arange(-BESIDE, BESIDE + 1), 0, len(good) - 1)
    for view in (front, side):
        view = view.copy()
        over = middle(view, SHO_L, SHO_R)[:, None, :2]
        points = [*HEAD, *range(BODY, min(BODY + 68, view.shape[1]))]
        by = view[:, points, :2] - over
        for i in range(len(points)):
            for c in (0, 1):
                by[lost, i, c] = np.interp(at[lost], good, np.median(by[good, i, c][near], axis=1))
        view[np.ix_(lost, points, [0, 1])] = (over + by)[lost]
        view[np.ix_(lost, points, [2])] = np.minimum(view[np.ix_(lost, points, [2])], HELD)
        out.append(view)
    return out[0], out[1], lost


LEGS_SEEN = .4  # how sure the front view is of the points of a leg it sees, one of a lying figure too


def legless(front):
    """The frames where the front view does not find one of the legs: it takes a tail for it, and where the leg is then is a guess."""
    found = np.minimum(*(front[:, leg, 2].mean(1) for leg in ([KNE_L, ANK_L, BIG_L], [KNE_R, ANK_R, BIG_R])))
    at = np.clip(np.arange(len(found))[:, None] + np.arange(-3, 4), 0, len(found) - 1)
    return np.median(found[at], axis=1) < LEGS_SEEN


def argue(front: np.ndarray, side: np.ndarray):
    """The frames where the two pictures cannot be one figure: it is turned aside in both. A nose that stands aside from
    the ears in the front view must come nearer to them in the side one, and shoulders that are narrow in one view must be
    wide in the other. A drawn video forgets that: the front figure turns after the side one."""
    count = len(front)
    if count < 12:
        return np.zeros(count, bool)
    calm = lambda v: np.median(v[np.clip(np.arange(count)[:, None] + np.arange(-3, 4), 0, count - 1)], axis=1)
    noses = [calm(np.abs(v[:, NOSE, 0] - v[:, [EAR_L, EAR_R], 0].mean(1))) for v in (front, side)]
    wide = calm(np.hypot(*(v[:, SHO_L, 0] - v[:, SHO_R, 0] for v in (front, side))))
    long = np.hypot(*noses)
    usual = max(float(np.quantile(long, .3)), 1e-6)
    both = (np.minimum(*noses) > .5 * usual) & (long > 1.15 * usual) & (wide < .8 * np.quantile(wide, .8))
    # a breath between two such places belongs to them, a place of a few frames is nothing
    for value, least in ((False, 13), (True, 6)):
        for a, b in runs(both == value):
            if b - a < least and (value or (a > 0 and b < count)):
                both[a:b] = not value
    # it did not turn in one frame: the wrong turn begins where the nose leaves its place
    aside = noses[0] > .3 * usual
    for a, b in runs(both):
        while a > 0 and aside[a - 1]:
            a -= 1
        while b < count and aside[b]:
            b += 1
        both[a:b] = True
    return both


def runs(mask):
    """[from, to) of every row of true ones."""
    edge = np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(mask, int), [0]])))
    return [(int(a), int(b)) for a, b in zip(edge[::2], edge[1::2])]


def by_side_only(front, side, wrong):
    """The front view where it contradicts the side one: how far to the left everything is goes on from the last frame that
    can be believed to the next one, the hands and the face are not seen there. An arm that hangs, as the side view shows,
    hangs beside its shoulder, wherever the hand was before."""
    good = np.flatnonzero(~wrong)
    if not wrong.any() or not len(good):
        return front
    front, middle = front.copy(), front[:, [HIP_L, HIP_R], 0].mean(1)
    own = front[..., 0] - middle[:, None]
    for j in range(front.shape[1]):
        own[wrong, j] = np.interp(np.flatnonzero(wrong), good, own[good, j])
    for s, S, E, W, at in ((1, SHO_L, ELB_L, WRI_L, HAND["L"]), (-1, SHO_R, ELB_R, WRI_R, HAND["R"])):
        bone = lambda a, b: np.quantile(np.linalg.norm(side[:, a, :2] - side[:, b, :2], axis=1), .9)
        arm = max(bone(S, E) + bone(E, W), 1e-6)
        hangs = np.clip(((side[:, W, 1] - side[:, S, 1]) / arm - .6) / .25, 0, 1)[wrong, None]
        near = own[wrong, S][:, None] + s * arm * np.array([[.06, .1]])
        own[np.ix_(wrong, [E, W])] += hangs * (near - own[np.ix_(wrong, [E, W])])
        if front.shape[1] > at:
            own[wrong, at:at + 21] = own[wrong, W][:, None]
    middle = np.interp(np.arange(len(front)), good, middle[good])
    front[wrong, :, 0] = own[wrong] + middle[wrong, None]
    front[wrong, BODY:, 2] = 0
    return front


def looks_to(front, side):
    """1 when what is ahead of the figure is to the right in the side view, -1 when to the left. It is where the side camera
    stands and it is one for the whole clip, so the whole clip tells it: the nose and the eyes are ahead of the ears, the toes
    ahead of the heels, as long as the front view shows the figure from the front, and the other way round when it shows its
    back. A few frames are not enough: of a head behind a raised arm a model puts the nose anywhere."""
    across = front[:, [SHO_L, HIP_L], 0].sum(1) - front[:, [SHO_R, HIP_R], 0].sum(1)
    facing = np.clip(across / max(float(np.quantile(np.abs(across), .8)), 1e-6), -1, 1)
    size, told = float(np.ptp(side[:, :BODY, 1])), 0.
    for ahead_, behind in (([NOSE], [EAR_L, EAR_R]), ([EYE_L, EYE_R], [EAR_L, EAR_R]), ([BIG_L], [HEEL_L]), ([BIG_R], [HEEL_R])):
        sure = np.clip(side[:, ahead_ + behind, 2].min(1), 0, 1) ** 2
        told += float(np.sum(facing * sure * np.clip((side[:, ahead_, 0].mean(1) - side[:, behind, 0].mean(1)) / (.05 * size), -1, 1)))
    return 1. if told >= 0 else -1.


def one_scale(front: np.ndarray, side: np.ndarray, fps=FPS):
    """The side view at the scale of the front one with its limbs named right; which way the figure looks there;
    in how many frames names were exchanged; which side of the figure is the near one."""
    k, d = match_scale(front, side)
    side = side.copy()
    side[..., 1] = side[..., 1] * k + d
    side[..., 0] *= k
    way = looks_to(front, side)
    return side, way, *untangle(front, side, way, fps)


AWAY_FOR = .25  # seconds: a foot that is elsewhere for no longer than that and then back where it was
AWAY = .12  # how far elsewhere, and
AT_REST = .04  # how little it moves in the front view meanwhile, shares of the figure


def not_there(front, side, size, fps=FPS):
    """The side view with the feet that never left put back. The far foot of a figure that kneels is half hidden, and for a
    few frames a model puts it on the near one: the foot flies ahead by a third of the figure and back, its shin goes up.
    The front view sees that foot lie still all the while. The place is carried on from before to after, and hardly believed."""
    out, longest = side.copy(), max(2, round(fps * AWAY_FOR))
    for feet in ((ANK_L, HEEL_L, BIG_L, SMALL_L), (ANK_R, HEEL_R, BIG_R, SMALL_R)):
        feet = list(feet)
        away = np.zeros(len(side), bool)
        for j in feet:
            at, seen = side[:, j, :2], front[:, j]
            for a in range(1, len(side) - 1):
                if np.linalg.norm(at[a] - at[a - 1]) < AWAY * size:
                    continue
                from_here = np.linalg.norm(at[a:a + longest + 1] - at[a - 1], axis=1)
                back = np.flatnonzero(from_here < AWAY / 2 * size)
                if not len(back):
                    continue
                b = a + int(back[0])
                there = seen[a - 1:b + 1]
                if there[:, 2].min() > .5 and np.linalg.norm(there[:, :2] - there[0, :2], axis=1).max() < AT_REST * size:
                    away[a:b] = True
        for a, b in runs(away):
            k = ((np.arange(a, b) - a + 1) / (b - a + 1))[:, None, None]
            out[a:b, feet, :2] = side[a - 1, feet, :2] * (1 - k) + side[b, feet, :2] * k
            out[a:b, feet, 2] *= GUESS
    return out


def places(front: np.ndarray, side: np.ndarray, way: float, near: float, known=None, wrong=None, fps=FPS):
    """Where every point is, as the side view measures it: x to the figure's left, y, z ahead; and how sure. ``known``
    is the body already found once: it tells the depth of the points one of the views does not see. ``wrong``: the frames
    whose places from the front are only carried on (``by_side_only``)."""
    z = side[..., 0] * way
    middle = float(np.median(front[:, [HIP_L, HIP_R], 0]))
    if known is None:
        x = np.where(front[..., 2] > .2, front[..., 0] - middle, 0)
        deep = np.where(side[..., 2] > .2, z - z[:, [HIP_L, HIP_R]].mean(1, keepdims=True), 0)
    else:
        x, deep = known[..., 0], known[..., 2] - known[:, [HIP_L, HIP_R], 2].mean(1, keepdims=True)
        # the hands and the face lie by the body they belong to
        def whole(v):
            more = np.concatenate([v, np.repeat(v[:, [NOSE]], 68, 1), np.repeat(v[:, [WRI_L]], 21, 1), np.repeat(v[:, [WRI_R]], 21, 1)], 1)
            return more[:, :front.shape[1]]
        x, deep = whole(x), whole(deep)
        z = z - far_ahead(z, known)
    lens = Lens(front, side, deep, x * near, fps)
    x, by_front, by_side = lens.undo(front, side, deep, x * near, middle)
    f, g = np.clip(front[..., 2], 0, 1) ** 2, np.clip(side[..., 2], 0, 1) ** 2
    g[:, [j for j in (RIGHT_SIDE if near > 0 else LEFT_SIDE) if j < g.shape[1]]] *= .5  # the far side is mostly behind the body: a guess
    high = f * .8
    across_by_the_wide(x, by_front, by_side, z, high, g)
    if wrong is not None:
        f[wrong] *= GUESS
    high[:, [HEEL_L, HEEL_R]] = 0  # from the front a heel is behind its foot: how high it is only the side view knows
    # how high a foot far ahead or behind is the front view tells through its perspective, and that is known only so well
    feet = [ANK_L, ANK_R, BIG_L, BIG_R, SMALL_L, SMALL_R]
    high[:, feet] /= 1 + (deep[:, feet] / float(np.ptp(side[:, 5:17, 1])) * SLANT) ** 2
    return np.stack([x, by_front, by_side, z], -1), np.stack([f, high, g * .8, g], -1), lens


def across_by_the_wide(x, by_front, by_side, z, high, low):
    """How a line across the head or the shoulders is tilted tells the view that sees the line whole. In the other one it
    comes at the camera: its far end is behind the head, a model guesses how high it is, and by that guess a head leans to
    one side through the whole clip. The middle of the line stays as each view has it, only the tilt is made one. ``high``
    and ``low``: how sure each view is of heights. Changes ``by_front`` and ``by_side``."""
    for left, right in ((EAR_L, EAR_R), (EYE_L, EYE_R), (SHO_L, SHO_R)):
        wide, deep = (x[:, left] - x[:, right]) ** 2, (z[:, left] - z[:, right]) ** 2
        tells, other = wide * np.minimum(high[:, left], high[:, right]), deep * np.minimum(low[:, left], low[:, right])
        share = tells / np.maximum(tells + other, 1e-6)
        one, two = by_front[:, left] - by_front[:, right], by_side[:, left] - by_side[:, right]
        tilt = share * one + (1 - share) * two
        for view, own in ((by_front, one), (by_side, two)):
            view[:, left] += (tilt - own) / 2
            view[:, right] -= (tilt - own) / 2


def far_ahead(z, known):
    """The far shoulder is mostly behind the body, and a model puts it a little ahead of the near one all through the
    clip: a chest turned by fifteen degrees that nobody turned. Where the figure stands straight and looks at the front
    camera both are side by side; where it looks aside its chest may be turned too, and that is no error."""
    off, p = np.zeros((1, z.shape[1])), known * np.array([1, -1, 1.])
    look = p[:, NOSE] - p[:, [EAR_L, EAR_R]].mean(1)
    straight = np.abs(look[:, 0]) < .2 * np.hypot(look[:, 0], look[:, 2])
    stands = standing(unit((p[:, SHO_L] + p[:, SHO_R] - p[:, HIP_L] - p[:, HIP_R]) / 2), p) & straight
    if stands.sum() < 5:
        return off
    most = .06 * float(np.ptp(p[..., 1]))
    for left, right in ((SHO_L, SHO_R), (HIP_L, HIP_R), (EAR_L, EAR_R), (EYE_L, EYE_R)):
        half = float(np.clip(np.median((z[:, left] - z[:, right])[stands]), -most, most)) / 2
        off[0, left], off[0, right] = half, -half
    return off


APART = (.06, .12)  # how far the heights of one point in the two views may be from each other, shares of the figure: farther, and it is two places
SURER = (.3, .5)  # how much less sure a view is than the other one (their weights divided) to be the one that is wrong then


def one_place(seen, sure):
    """An elbow the body hides a model puts now here, now there, and each time surely enough to throw the arm about while
    it stands still in the other view. Both views measure how high a point is: where they do not agree and one of them
    is much less sure, it looks at another place, and how far ahead or aside that place is says nothing about the point."""
    out, size = sure.copy(), float(np.ptp(seen[..., 1]))
    joints = [ELB_L, ELB_R, WRI_L, WRI_R, KNE_L, KNE_R, ANK_L, ANK_R]
    by = sure[:, joints]
    apart = np.clip((np.abs(seen[:, joints, 1] - seen[:, joints, 2]) / size - APART[0]) / (APART[1] - APART[0]), 0, 1)
    # across and the height by the front view, the height and ahead by the side one
    for own, height in ((slice(0, 2), 2), (slice(2, 4), 1)):
        less = np.clip((SURER[1] - by[..., own].max(-1) / np.maximum(by[..., height], 1e-6)) / (SURER[1] - SURER[0]), 0, 1)
        kept = 1 - apart * less
        out[:, joints, own] *= kept[..., None]
        for foot, ankle in (([HEEL_L, BIG_L, SMALL_L], ANK_L), ([HEEL_R, BIG_R, SMALL_R], ANK_R)):  # a foot goes with its ankle
            out[:, foot, own] *= kept[:, joints.index(ankle)][:, None, None]
    return out


def middle_of(seen, sure):
    """Places of the points as the two views have them, the height by both."""
    y = (seen[..., 1] * sure[..., 1] + seen[..., 2] * sure[..., 2]) / np.maximum(sure[..., 1] + sure[..., 2], 1e-6)
    return np.stack([seen[..., 0], y, seen[..., 3]], -1)


def rod_lengths(seen, sure, rods, mirror=None):
    """Length of every bone: the middle one of the frames both views see well, the same for the left and the right. An arm,
    a leg and a trunk are measured where they stand upright: there each view shows them whole. Of a figure that lies with
    its feet to the camera the legs are drawn a third longer, and it could not stand on such legs but bent. Gives also how
    well each of them is seen in the frames it was taken from, 0..1."""
    p = middle_of(seen, sure)
    trust = np.minimum(sure[..., 0], sure[..., 3])
    out, well = [], []
    for a, b, _ in rods:
        sides = [(a, b)] + ([(mirror[a], mirror[b])] if mirror else [])
        found, weight = [], []
        for i, j in sides:
            found.append(np.linalg.norm(p[:, i] - p[:, j], axis=1))
            stands = np.abs(p[:, i, 1] - p[:, j, 1]) / np.maximum(found[-1], 1e-6) if (a, b) in LONG else 1
            weight.append(np.minimum(trust[:, i], trust[:, j]) * (.1 + stands ** 4))
        found, weight = np.concatenate(found), np.concatenate(weight)
        best = weight >= np.quantile(weight, .7 if (a, b) in LONG else .5)
        out.append(float(np.quantile(found[best], WIDE if (a, b) in SLACK else .5)))
        well.append(float(np.clip(np.mean(weight[best]) / (.75 if (a, b) in LONG else .7), 0, 1)))
    return np.array(out), np.array(well)


def stature(lengths):
    """The size of a figure by its bones: a leg and the side of the trunk, what a video tells best."""
    return sum(float(lengths[k]) for k, (a, b, _) in enumerate(RODS) if (a, b) in ((HIP_L, KNE_L), (KNE_L, ANK_L), (SHO_L, HIP_L)))


def build_of(views, fps=FPS):
    """How the figure of a video is built: the length of every bone of ``RODS`` in shares of its stature. A video shows an arm
    that is always held akimbo shorter than it is; several videos of one character know its build better than each of them."""
    return figure_of(views, fps)[0]


def figure_of(views, fps=FPS):
    """(``build_of``, ``stance_of``): what one video tells about the character itself."""
    front, side, way, _exchanged, near, wrong, headless = two_halves(views, fps)
    seen, sure, _lens = places(front, side, way, near, None, wrong, fps)
    lengths, _well = rod_lengths(seen[:, :BODY], sure[:, :BODY], RODS, MIRROR)
    return lengths / stature(lengths), stance_of(middle_of(seen, sure)[:, :BODY] * [1, -1, 1], headless)


def drawn_larger(seen, sure, rods, lengths):
    """How much larger than it is the figure is drawn, frame by frame: what comes nearer to a camera grows, and a drawn video
    lets it grow in both views. All the long bones tell it together."""
    p = middle_of(seen, sure)
    trust = np.minimum(sure[..., 0], sure[..., 3])
    use = [k for k, (a, b, _) in enumerate(rods) if (a, b) in LONG]
    ratio = np.stack([np.linalg.norm(p[:, rods[k][0]] - p[:, rods[k][1]], axis=1) / lengths[k] for k in use], 1)
    weight = np.stack([lengths[k] * np.minimum(trust[:, rods[k][0]], trust[:, rods[k][1]]) for k in use], 1) + 1e-6
    order = np.argsort(ratio, 1)
    ratio, weight = (np.take_along_axis(v, order, 1) for v in (ratio, weight))
    half = np.argmax(np.cumsum(weight, 1) >= weight.sum(1, keepdims=True) / 2, 1)
    larger = np.clip(np.take_along_axis(ratio, half[:, None], 1), .75, 1.4)
    larger = soften(larger, 4)[:, 0] - 1
    k = np.clip((np.abs(larger) - .05) / .05, 0, 1)  # five per cent are only the error of the picture
    return 1 + larger * k * k * (3 - 2 * k)


def at_its_size(seen, larger):
    """The points as they would be if the figure were drawn as large all through the clip: it shrinks to where it lies or stands."""
    pivot = np.stack([seen[:, [HIP_L, HIP_R], 0].mean(1), seen[:, :BODY, 1].max(1), seen[:, :BODY, 2].max(1), seen[:, [HIP_L, HIP_R], 3].mean(1)], -1)[:, None]
    return pivot + (seen - pivot) / larger[:, None, None]


# Found by measuring five videos of falls, a run and quiet work against their own points (`match.mjs`):
BELIEF = .03  # how much farther a point may be from the smooth way when it goes there steadily, shares of the figure
WIDE = .8     # a line across the body is seen whole only when the body does not turn: near the longest it was, not the middle


def kept_way(seen, size):
    """1 where a point goes the way its neighbours in time show, 0 where it jumps aside. A hand that is thrown out in three
    frames is far from where a calm movement would have it and yet it is no error of the picture."""
    n = len(seen)
    if n < 5:
        return np.zeros(seen.shape)
    at = np.clip(np.arange(n)[:, None] + [-2, -1, 1, 2], 0, n - 1)
    a, b, c, d = np.moveaxis(seen[at], 1, 0)
    off = np.minimum(np.abs(seen - (b + c) / 2), np.minimum(np.abs(seen - (2 * b - a)), np.abs(seen - (2 * c - d))))
    calm = np.exp(-(off / (.012 * size)) ** 2)
    return np.min(calm[np.clip(np.arange(n)[:, None] + [-1, 0, 1], 0, n - 1)], axis=1)


def settle(seen, sure, rods, lengths, smooth, rounds=14, floor=None, planted=None):
    """Places of the points for the whole clip at once: close to both pictures, bones of one length, no jerks.
    A point one view does not see is held by its bone and by the frames around. Gauss–Newton with weights that let
    a wrong point go. Nothing sinks into ``floor`` (y grows down here, as in the picture). ``planted``: which points stand on
    it by frame, and how high such a point is (``on_its_floor``)."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    n, m = seen.shape[:2]
    size = float(np.ptp(seen[..., 1]))
    y = (seen[..., 1] * sure[..., 1] + seen[..., 2] * sure[..., 2]) / np.maximum(sure[..., 1] + sure[..., 2], 1e-6)
    p = np.stack([seen[..., 0], y, seen[..., 3]], -1)
    at = lambda t, j, c: (t * m + j) * 3 + c
    t, j = np.meshgrid(np.arange(n), np.arange(m), indexing="ij")
    tile = np.stack([at(t, j, 0), at(t, j, 1), at(t, j, 1), at(t, j, 2)], -1).ravel()
    goal = seen.ravel()
    shake = None
    if n > 2:
        tt, jj, cc = (g.ravel() for g in np.meshgrid(np.arange(1, n - 1), np.arange(m), np.arange(3), indexing="ij"))
        r = np.arange(tt.size)
        shake = sparse.csr_matrix((np.concatenate([np.full(tt.size, v) for v in (1., -2., 1.)]),
                                   (np.concatenate([r] * 3), np.concatenate([at(tt - 1, jj, cc), at(tt, jj, cc), at(tt + 1, jj, cc)]))),
                                  shape=(tt.size, n * m * 3))
    sure = sure.copy()
    sure[:, [HIP_L, HIP_R], 1:3] *= HIP_SEEN
    steady = kept_way(seen, size).ravel()
    for _ in range(rounds):
        off = np.abs(p.reshape(-1)[tile] - goal)
        w = sure.ravel() * np.minimum(1, (.015 + BELIEF * steady) * size / np.maximum(off, 1e-6))
        pick = sparse.csr_matrix((np.sqrt(w), (np.arange(tile.size), tile)), shape=(tile.size, n * m * 3))
        parts, rhs = [pick], [np.sqrt(w) * goal]
        for (a, b, hard), length in zip(rods, lengths):
            v = p[:, a] - p[:, b]
            now = np.maximum(np.linalg.norm(v, axis=1), 1e-6)
            d = v / now[:, None] * np.sqrt(4 * hard)
            length = np.clip(now, length * (1 - SLACK.get((a, b), 0)), length)
            r = np.repeat(np.arange(n), 3)
            c = np.tile(np.arange(3), n)
            row = sparse.csr_matrix((np.concatenate([d.ravel(), -d.ravel()]),
                                     (np.concatenate([r, r]), np.concatenate([at(r, a, c), at(r, b, c)]))), shape=(n, n * m * 3))
            parts.append(row)
            rhs.append(length * np.sqrt(4 * hard))
        if floor is not None:
            sunk = np.argwhere(p[..., 1] > np.asarray(floor))
            parts.append(sparse.csr_matrix((np.full(len(sunk), 1.5), (np.arange(len(sunk)), at(sunk[:, 0], sunk[:, 1], 1))), shape=(len(sunk), n * m * 3)))
            rhs.append(1.5 * np.broadcast_to(floor, m)[sunk[:, 1]])
        if planted is not None:
            here = np.argwhere(planted[0] & (np.abs(p[..., 1] - planted[1]) < OFF_FLOOR * size))
            parts.append(sparse.csr_matrix((np.full(len(here), 2.), (np.arange(len(here)), at(here[:, 0], here[:, 1], 1))), shape=(len(here), n * m * 3)))
            rhs.append(2. * planted[1][here[:, 1]])
        if shake is not None:
            parts.append(shake.multiply(np.sqrt(np.broadcast_to(smooth, m)[jj])[:, None]).tocsr())
            rhs.append(np.zeros(shake.shape[0]))
        big = sparse.vstack(parts).tocsr()
        p = spsolve((big.T @ big + sparse.identity(n * m * 3) * 1e-6).tocsc(), big.T @ np.concatenate(rhs)).reshape(n, m, 3)
    return p


HIP_SEEN = .25  # nobody sees a hip joint: how much is believed of the height the picture gives it, the legs under it tell the rest
OFF_FLOOR = .03  # a foot that rests farther from the floor than this rests on something else, shares of the figure


def on_its_floor(p, stands):
    """The feet that stand are on one floor, however the pictures draw them: a foot a finger higher than the other one tilts
    the pelvis, for the legs keep their length, and nobody sees a hip joint. Gives which points stand, by frame, and how high
    a heel, a big and a small toe and the ankle over them are when they do: each by its own measure, the same for the left and the right foot."""
    mask, high = np.zeros(p.shape[:2], bool), np.zeros(p.shape[1])
    if stands.any(1).sum() < 5:
        return None
    mask[:, SOLES], floor = stands, floor_under(p, stands)
    near = mask & (np.abs(p[..., 1] - floor) < 2 * OFF_FLOOR * float(np.ptp(p[..., 1])))
    near[:, [ANK_L, ANK_R]] = np.stack([near[:, [HEEL_L, BIG_L]].all(1), near[:, [HEEL_R, BIG_R]].all(1)], 1)
    mask[:, [ANK_L, ANK_R]] = near[:, [ANK_L, ANK_R]]
    for left, right in ((HEEL_L, HEEL_R), (BIG_L, BIG_R), (SMALL_L, SMALL_R), (ANK_L, ANK_R)):
        both = np.concatenate([p[near[:, j], j, 1] for j in (left, right)])
        high[[left, right]] = np.median(both) if len(both) else floor
        mask[:, [left, right]] &= len(both) > 0
    return mask, high


AGAINST = {"arm": 130., "leg": 95.}  # degrees the plane of a bend may be away from the usual one: an arm turns in its shoulder


def with_the_joint(seen, sure, p):
    """Elbows and knees the side view puts where no joint bends. From the front a limb looks the same whether its middle goes
    ahead or back, and of an arm behind the body the side view tells that by chance. Such a joint goes to the other side
    of the line between the ends of its limb, as far; one the side view does see only comes to that line: a straight leg
    is drawn a little bent back. ``p``: the body as it was found. None when every joint bends its own way."""
    seen, sure, q, found = seen.copy(), sure.copy(), p * [1, -1, 1], False
    across, up = q[:, SHO_L] - q[:, SHO_R], (q[:, SHO_L] + q[:, SHO_R] - q[:, HIP_L] - q[:, HIP_R]) / 2
    chest, pelvis = frame_of(across, up), unit(q[:, HIP_L] - q[:, HIP_R])
    for kind, a, b, c in (("arm", SHO_L, ELB_L, WRI_L), ("arm", SHO_R, ELB_R, WRI_R), ("leg", HIP_L, KNE_L, ANK_L), ("leg", HIP_R, KNE_R, ANK_R)):
        first, second, line = q[:, b] - q[:, a], q[:, c] - q[:, b], q[:, c] - q[:, a]
        usual, clear = elbow_way(first, chest) if kind == "arm" else (pelvis, np.ones((len(q), 1)))
        axis = np.cross(unit(first), unit(second))
        bend = np.degrees(np.arctan2(np.linalg.norm(axis, axis=1), np.sum(unit(first) * unit(second), 1)))
        off = np.degrees(np.arccos(np.clip(np.sum(unit(axis) * usual, 1), -1, 1))) * (clear[:, 0] > .5)
        shown = np.abs(unit(line)[:, 2]) < .7  # one that points at the front camera is another matter: its bend is seen from the side
        against, near = shown & (off > AGAINST[kind]) & (bend > 8), shown & (off > 90) & (bend > 3)
        for i, j in runs(near):  # the whole swing goes over, not its worst frames alone
            if not against[i:j].any():
                continue
            at, found = slice(i, j), True
            share = np.sum(first[at] * line[at], 1) / np.maximum(np.sum(line[at] ** 2, 1), 1e-6)
            out = first[at, 2] - share * line[at, 2]
            hidden = np.clip((.7 - np.sqrt(sure[at, b, 3])) / .15, 0, 1)
            seen[at, b, 3] = q[at, b, 2] - out * (1 + hidden)
            sure[at, b, 3] = np.maximum(sure[at, b, 3], .2)
    return (seen, sure) if found else None


# ---- places -> turns of the bones ------------------------------------------------------------------------------

def frame_of(x, y_like):
    """Turn whose x axis is ``x`` and whose y axis is as close to ``y_like`` as it can be."""
    x = unit(x)
    z = unit(np.cross(x, y_like))
    return np.stack([x, np.cross(z, x), z], -1)


def quat_of(r):
    """Quaternions (x, y, z, w) of turns, one sign through the clip."""
    m = np.asarray(r)
    k = np.stack([m[..., 0, 0] - m[..., 1, 1] - m[..., 2, 2], m[..., 1, 1] - m[..., 0, 0] - m[..., 2, 2],
                  m[..., 2, 2] - m[..., 0, 0] - m[..., 1, 1], m[..., 0, 0] + m[..., 1, 1] + m[..., 2, 2]], -1)
    big = np.argmax(k, -1)
    q = np.empty(m.shape[:-2] + (4,))
    s = np.sqrt(np.maximum(np.take_along_axis(k, big[..., None], -1)[..., 0] + 1, 1e-12)) * 2
    a = {(0, 1): m[..., 0, 1] + m[..., 1, 0], (0, 2): m[..., 0, 2] + m[..., 2, 0], (1, 2): m[..., 1, 2] + m[..., 2, 1],
         (0, 3): m[..., 2, 1] - m[..., 1, 2], (1, 3): m[..., 0, 2] - m[..., 2, 0], (2, 3): m[..., 1, 0] - m[..., 0, 1]}
    for i in range(4):
        here = big == i
        q[here, i] = s[here] / 4
        for j in range(4):
            if j != i:
                q[here, j] = a[(min(i, j), max(i, j))][here] / s[here]
    q = unit(q)
    for t in range(1, len(q)):
        if np.dot(q[t], q[t - 1]) < 0:
            q[t] = -q[t]
    return q


def turn_of(q):
    x, y, z, w = np.moveaxis(unit(q), -1, 0)
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], -2)


def between(a, b, k):
    """Turn between two turns, the short way."""
    p, q = quat_of(a), quat_of(b)
    dot = np.sum(p * q, -1, keepdims=True)
    q = np.where(dot < 0, -q, q)
    angle = np.arccos(np.clip(np.abs(dot), -1, 1))
    near = angle < 1e-4
    s = np.where(near, 1, np.sin(angle))
    return turn_of(np.where(near, p * (1 - k) + q * k, (np.sin((1 - k) * angle) * p + np.sin(k * angle) * q) / s))


def soften(v, radius):
    """A short bell over time; the ends keep their value."""
    if radius < 1 or len(v) < 3:
        return v
    r = min(int(radius * 2), len(v) - 1)
    bell = np.exp(-.5 * (np.arange(-r, r + 1) / radius) ** 2)
    padded = np.concatenate([np.repeat(v[:1], r, 0), v, np.repeat(v[-1:], r, 0)])
    out = np.zeros_like(v, float)
    for i, b in enumerate(bell):
        out += b * padded[i:i + len(v)]
    return out / bell.sum()


def elbow_way(first, chest):
    """The axis an elbow usually bends round, to take the hand forward and up, and how clear that is, 0…1: an arm that
    points there itself has no usual side, what comes out for it is noise."""
    usual = np.cross(unit(first), unit(chest[..., 2] + chest[..., 1] * .3))
    return unit(usual), np.clip(np.linalg.norm(usual, axis=-1, keepdims=True) / .3 - 1, 0, 1)


def hinge(d1, d2, guess, plain=.17, within=-.35, clear=1., calm=4.):
    """Axis an elbow or a knee bends round. A limb that is almost straight shows none: its axis goes over from the frames
    before to the ones after, carried along by the bone, and is the ``guess`` when the limb never bends. ``plain``: a bend
    smaller than this, as a sine, is noise of the points; ``within``: the cosine of how far from ``guess`` the axis can
    be, where the guess is ``clear``; ``calm``: how much a turn of the axis from frame to frame costs."""
    along, axis = unit(d1), np.cross(unit(d1), unit(d2))
    bend = np.linalg.norm(axis, axis=-1, keepdims=True)
    good = np.clip((np.sum(axis * guess, -1, keepdims=True) / np.maximum(bend, 1e-9) - within) / .2, 0, 1)  # a knee does not bend forwards; noise does
    good = 1 - (1 - good) * clear
    told = axis * np.minimum(bend * 3, 1) * good * np.clip(bend / plain - 1, 0, 1) + guess * .04 * np.maximum(clear, .05)
    first = carried(along)
    second = np.cross(along, first)
    a, b = np.sum(told * first, -1), np.sum(told * second, -1)
    turned = steady_angle(np.arctan2(b, a), np.hypot(a, b), calm)[:, None]
    return first * np.cos(turned) + second * np.sin(turned)


def carried(along):
    """A direction across a bone that goes with it through the clip and never turns round it."""
    out = np.zeros_like(along)
    out[0] = unit(np.cross(along[0], np.eye(3)[np.argmin(np.abs(along[0]))]))
    for i in range(1, len(along)):
        way, cos = np.cross(along[i - 1], along[i]), float(along[i - 1] @ along[i])
        moved = out[i - 1] * cos + np.cross(way, out[i - 1]) + way * (way @ out[i - 1]) / max(1 + cos, 1e-6)
        out[i] = unit(moved - (moved @ along[i]) * along[i])
    return out


def steady_angle(angle, sure, calm):
    """An angle through the clip: as it was measured where that is ``sure``, going over smoothly in between. It turns the
    short way: an angle that was averaged as a direction jumps by a half of a turn where two of them cancel out."""
    n, heard = len(angle), sure > .2
    if n < 2:
        return angle
    if not heard.any():
        heard = np.ones(n, bool)
    at = np.arange(n)
    line = np.interp(at, at[heard], np.unwrap(angle[heard]))
    angle = line + (angle - line + np.pi) % (2 * np.pi) - np.pi
    pull = np.maximum(sure, 1e-6)
    near = np.concatenate([[calm], np.full(n - 2, 2. * calm), [calm]])
    from scipy.linalg import solveh_banded
    return solveh_banded(np.stack([np.concatenate([[0.], np.full(n - 1, -calm)]), pull + near]), pull * angle)


def over_the_feet(p, hips, long, feet):
    """How much higher the hips have to be for the legs under them to be bent as the points show it. A leg that is almost
    straight does not forgive: one hundredth of its length less from the hip to the foot, and the knee is out by a hand.
    ``hips``: where the hip joints of the skeleton are, {left, right}, ``long``: how long its leg is, ``feet``: which
    of ``SOLES`` stand, by frame."""
    total, all_ = np.zeros(len(p)), np.full(len(p), .05)
    for start, (H, K, A), stands in zip(hips, ((HIP_L, KNE_L, ANK_L), (HIP_R, KNE_R, ANK_R)), (feet[:, 0::2], feet[:, 1::2])):
        bones = np.linalg.norm(p[:, K] - p[:, H], axis=1) + np.linalg.norm(p[:, A] - p[:, K], axis=1)
        straight = np.clip(np.linalg.norm(p[:, A] - p[:, H], axis=1) / np.maximum(bones, 1e-9), 0, .9999)
        off = start - p[:, A]
        by = np.sqrt(np.maximum((straight * long) ** 2 - off[:, 0] ** 2 - off[:, 2] ** 2, 0)) - off[:, 1]
        w = stands.any(1) * (off[:, 1] > .6 * long) / (.02 + 1 - straight) * .02  # a straight leg tells it best
        total, all_ = total + w * by, all_ + w
    most = .03 * long
    return soften(np.clip(total / all_, -most, most)[:, None], 1.5)[:, 0]


def led(start, end, axis, upper, lower):
    """The two bones of a limb whose end is where the video shows it: (from the hip to the knee, on to the ankle), and so an
    arm. ``axis`` is what the joint between them bends round, their lengths are those of the skeleton."""
    line = end - start
    far = np.linalg.norm(line, axis=-1, keepdims=True)
    line, far = line / np.maximum(far, 1e-9), np.clip(far, abs(upper - lower) * 1.001 + 1e-9, (upper + lower) * .9999)
    along = (upper ** 2 - lower ** 2 + far ** 2) / (2 * far)
    first = line * along + unit(np.cross(line, axis)) * np.sqrt(np.maximum(upper ** 2 - along ** 2, 0))
    return first, line * far - first


def across_the_foot(sole, seen, sure, knee):
    """The line across a foot, to the figure's left, however badly its toes are seen: an ankle turns a foot round its own
    length only by ``ROLL`` from where the knee has it. ``sole``: along the foot, ``seen``: from the inner toe to the outer
    one of a left foot, ``sure``: how much the points of it tell, 0…1."""
    line = soften(unit(seen) * .5 * sure + knee * .5, 2)
    along = unit(sole)
    flat = lambda v: unit(v - np.sum(v * along, -1, keepdims=True) * along)
    home, now = flat(knee), flat(line)
    turned = np.arctan2(np.sum(np.cross(home, now) * along, -1), np.sum(home * now, -1))[:, None]
    turned = np.clip(turned, -ROLL, ROLL)
    return home * np.cos(turned) + np.cross(along, home) * np.sin(turned)


ROLL = np.radians(35)
HIP_TURN = .25  # the cosine of how far a hip turns the knee aside from the line across the hips
STRAIGHT = .12  # the sine of a bend of a knee the points of a straight leg show by themselves


def limb_turn(d, axis, rest_d, rest_axis):
    """Turn that takes the rest direction and axis of a bone to the measured ones."""
    axis = unit(axis - np.sum(axis * unit(d), -1, keepdims=True) * unit(d))
    now = np.stack([unit(d), axis, np.cross(unit(d), axis)], -1)
    rest = np.stack([rest_d, rest_axis, np.cross(rest_d, rest_axis)], -1)
    return now @ rest.T


NAMES = [("Hips", None), ("Spine", "Hips"), ("Spine1", "Spine"), ("Spine2", "Spine1"), ("Neck", "Spine2"), ("Head", "Neck")]
for _s in ("Left", "Right"):
    NAMES += [(f"{_s}Shoulder", "Spine2"), (f"{_s}Arm", f"{_s}Shoulder"), (f"{_s}ForeArm", f"{_s}Arm"), (f"{_s}Hand", f"{_s}ForeArm")]
    for _f in ("Thumb", "Index", "Middle", "Ring", "Pinky"):
        NAMES += [(f"{_s}Hand{_f}{i}", f"{_s}Hand" if i == 1 else f"{_s}Hand{_f}{i - 1}") for i in (1, 2, 3)]
for _s in ("Left", "Right"):
    NAMES += [(f"{_s}UpLeg", "Hips"), (f"{_s}Leg", f"{_s}UpLeg"), (f"{_s}Foot", f"{_s}Leg"), (f"{_s}ToeBase", f"{_s}Foot")]


def body(points: np.ndarray, sure: np.ndarray, hands=None, feet=None, stance=None, hidden=None):
    """(rest places of the bones, world turns of the bones, place of the hips), everything in the units of ``points``.
    ``hands`` gives the hands for the turns they would have if they only went on along the forearms. ``feet``: which of them stand, by frame (``on_floor``): a
    foot shown from below, on one who lies, tells its own height badly. ``stance``: how the character stands straight
    (``stance_of``), when it is known from its other videos. ``hidden``: the frames where nobody sees its head."""
    p = points
    hidden = np.zeros(len(p), bool) if hidden is None else hidden
    mid = lambda a, b: (p[:, a] + p[:, b]) / 2
    length = lambda a, b: float(np.median(np.linalg.norm(p[:, a] - p[:, b], axis=1)))
    pair = lambda a, b: (length(a, b) + length(MIRROR[a], MIRROR[b])) / 2
    hips, chest = mid(HIP_L, HIP_R), mid(SHO_L, SHO_R)
    torso = unit(chest - hips)

    # the rest pose: a T, looking along +Z, with the measured lengths
    x, up, z = np.eye(3)
    shin, thigh, arm, fore = pair(KNE_L, ANK_L), pair(HIP_L, KNE_L), pair(SHO_L, ELB_L), pair(ELB_L, WRI_L)
    trunk = float(np.median(np.linalg.norm(chest - hips, axis=1)))
    heel, toe = p[:, [HEEL_L, HEEL_R]], (p[:, [BIG_L, BIG_R]] + p[:, [SMALL_L, SMALL_R]]) / 2
    ankle = p[:, [ANK_L, ANK_R]]
    foot_dir = unit(toe - heel)
    well = np.ones(ankle.shape[:2], bool) if feet is None or feet.any(1).sum() < 12 else feet[:, :2]
    drop = float(np.median(np.linalg.norm(np.cross(ankle - heel, foot_dir), axis=-1)[well]))  # the ankle over the sole
    fwd = float(np.median(np.sum((toe - ankle) * foot_dir, -1)[well]))
    rest = {"Hips": up * (shin + thigh + drop)}
    for i, name in enumerate(("Spine", "Spine1", "Spine2")):
        rest[name] = rest["Hips"] + up * trunk * (.12 + .25 * i)
    rest["Neck"] = rest["Hips"] + up * trunk * 1.02
    stretch = soften(mid(EAR_L, EAR_R) - chest, 1)
    unseen = len(p) > 0 and hidden.all()
    if unseen:  # its points are nowhere at all: it stays where the head of one who stands straight is, and looks where the chest does
        nod, far = (stance[1], stance[2]) if stance is not None else (np.radians(10), EARS)
        stretch = frame_of(p[:, SHO_L] - p[:, SHO_R], torso) @ np.array([0, np.cos(nod), np.sin(nod)]) * far * trunk
    lean, nod, ears_up, level = the_stance(stance_of(p, hidden), stance, float(np.quantile(np.linalg.norm(stretch, axis=1), .8)) / trunk, eyes_up(p)[~hidden & (torso[:, 1] > .9)])
    head_up = ears_up * trunk
    rest["Head"] = rest["Neck"] + up * max(head_up * ON_NECK, trunk * .08)
    width, wide = length(HIP_L, HIP_R) / 2, length(SHO_L, SHO_R) / 2
    for side, s in (("Left", 1), ("Right", -1)):
        rest[f"{side}UpLeg"] = rest["Hips"] + x * s * width
        rest[f"{side}Leg"] = rest[f"{side}UpLeg"] - up * thigh
        rest[f"{side}Foot"] = rest[f"{side}Leg"] - up * shin
        rest[f"{side}ToeBase"] = rest[f"{side}Foot"] + z * fwd * .8 - up * drop * .8
        rest[f"{side}Shoulder"] = rest["Hips"] + up * trunk * .97 + x * s * wide * .2
        rest[f"{side}Arm"] = rest["Hips"] + up * trunk + x * s * wide
        rest[f"{side}ForeArm"] = rest[f"{side}Arm"] + x * s * arm
        rest[f"{side}Hand"] = rest[f"{side}ForeArm"] + x * s * fore

    # the trunk: the hips follow the line of the hips, the chest the line of the shoulders. How the figure is built is
    # seen where it stands straight, the lean counts from there. A body that leans bends in the back: the pelvis stays
    # nearer to the legs, the chest goes farther, the more so when the head is thrust forward (a hunch)
    turn = {}
    stands = standing(torso, p)
    pitch = lambda v, base: ahead(v, base)[:, None]
    line = p[:, SHO_L] - p[:, SHO_R]
    torso = tip(torso, line, -np.clip(lean, -np.radians(10), np.radians(10)))
    thrust = pitch(stretch, frame_of(line, torso))
    thrust = soften(np.clip((thrust - nod) * .35, -np.radians(8), np.radians(20)), 1.5)
    legs = soften(unit(unit(p[:, HIP_L] - p[:, KNE_L]) + unit(p[:, HIP_R] - p[:, KNE_R]) + torso * .2), 2)
    aside = np.cross(torso, legs)
    angle = np.arctan2(np.linalg.norm(aside, axis=1), np.sum(torso * legs, 1))[:, None]
    bend, toward = np.minimum(angle * .3, np.radians(15)), unit(np.cross(aside, torso))
    low, high = (np.cos(bend * k) * torso + np.sin(bend * k) * toward for k in (1, -.6))
    low, high = tip(low, line, -.5 * thrust), tip(high, line, thrust)
    across = p[:, HIP_L] - p[:, HIP_R]
    turn["Hips"] = frame_of(soften(across, 1.5), low)
    chest_turn = frame_of(soften(line, 1.5), high)
    for name, k in (("Spine", .33), ("Spine1", .67)):
        turn[name] = between(turn["Hips"], chest_turn, k)
    turn["Spine2"] = chest_turn
    # however the back is bent, the shoulders are where they were measured
    back = ("Hips", "Spine", "Spine1", "Spine2")
    ends = [rest[b] for b in back[1:]] + [(rest["LeftArm"] + rest["RightArm"]) / 2]
    came = sum(np.einsum("tij,j->ti", turn[b], end - rest[b]) for b, end in zip(back, ends))
    for b in back:
        turn[b] = swing(came, torso) @ turn[b]
    chest_turn = turn["Spine2"]
    # the head: ears and eyes for the line across, eyes for where it looks (they stand a little above the ears)
    look = soften(mid(EYE_L, EYE_R) - mid(EAR_L, EAR_R), 1)
    side_line = soften(p[:, EAR_L] - p[:, EAR_R] + p[:, EYE_L] - p[:, EYE_R], 1.5)
    head = frame_of(side_line, np.cross(look, side_line))
    head = head @ np.array([[1, 0, 0], [0, np.cos(level), -np.sin(level)], [0, np.sin(level), np.cos(level)]])
    if unseen:
        head = chest_turn
    turn["Head"] = head
    # the neck leads the head forward or back: how far the ears went from where they are when the figure stands
    neck = np.einsum("tji,tj->ti", chest_turn, stretch)
    sidelong = float(np.median(neck[stands, 0])) if stands.any() else 0.
    turn["Neck"] = between(chest_turn, chest_turn @ swing(np.array([sidelong, head_up * np.cos(nod), head_up * np.sin(nod)]), neck), .8)
    # one who is angry, cold or bitten draws the head in between the shoulders. A neck of bone does not get shorter: it is
    # the shoulders that go up to the head, by the collar bones
    on_neck = stretch - head @ (up * head_up * (1 - ON_NECK))
    drawn = soften(np.clip(head_up * ON_NECK - np.linalg.norm(on_neck, axis=1), -.03 * trunk, .17 * trunk)[:, None], 2)[:, 0]
    raised = np.arcsin(np.clip(drawn / (wide * .8), -.1, .5))

    # the hips are where the picture has them, and each leg goes from there to its own foot
    where = (p[:, HIP_L] + p[:, HIP_R]) / 2
    if feet is not None:
        where[:, 1] += over_the_feet(p, [where + turn["Hips"] @ (rest[f"{side}UpLeg"] - rest["Hips"]) for side in ("Left", "Right")], thigh + shin, feet)
    for side, s, S, E, W, H, K, A in (("Left", 1, SHO_L, ELB_L, WRI_L, HIP_L, KNE_L, ANK_L), ("Right", -1, SHO_R, ELB_R, WRI_R, HIP_R, KNE_R, ANK_R)):
        # the leg: the knee takes the shin back, so the axis is the line across the hips
        axis = hinge(p[:, K] - p[:, H], p[:, A] - p[:, K], turn["Hips"][..., 0], plain=STRAIGHT, within=HIP_TURN)
        d1, d2 = led(where + turn["Hips"] @ (rest[f"{side}UpLeg"] - rest["Hips"]), p[:, A], axis, thigh, shin)
        turn[f"{side}UpLeg"], turn[f"{side}Leg"] = limb_turn(d1, axis, -up, x), limb_turn(d2, axis, -up, x)
        big, small, heel_at = (BIG_L, SMALL_L, HEEL_L) if s > 0 else (BIG_R, SMALL_R, HEEL_R)
        sole = soften((p[:, big] + p[:, small]) / 2 - p[:, heel_at], .7)
        told = np.clip(np.min(sure[:, [big, small]][..., [0, 3]], axis=(1, 2)) / .3, 0, 1)[:, None]
        level = across_the_foot(sole, (p[:, small] - p[:, big]) * s, told, axis)
        turn[f"{side}Foot"] = limb_turn(sole, level, z, x)
        turn[f"{side}ToeBase"] = turn[f"{side}Foot"]
        # the shoulder goes up round the chest bone, and the arm with it; only a hand that rests on the hip stays there
        cos, sin, none, one = np.cos(raised), np.sin(raised) * s, np.zeros(len(p)), np.ones(len(p))
        lift = np.stack([np.stack([cos, -sin, none], -1), np.stack([sin, cos, none], -1), np.stack([none, none, one], -1)], -2)
        turn[f"{side}Shoulder"] = chest_turn @ lift
        shift = np.einsum("tij,j->ti", turn[f"{side}Shoulder"] - chest_turn, rest[f"{side}Arm"] - rest[f"{side}Shoulder"])
        # the arm: the elbow takes the hand forward and up
        d1, d2 = p[:, E] - p[:, S], p[:, W] - p[:, E]
        out, rest_axis = x * s, -up * s
        guess, clear = elbow_way(d1, chest_turn)
        axis = hinge(d1, d2, guess, clear=clear)
        low_hand = np.clip((.7 - np.sum((p[:, W] - hips) * torso, -1, keepdims=True) / trunk) / .4, 0, 1)
        bent = np.clip((np.degrees(np.arccos(np.clip(np.sum(unit(d1) * unit(d2), -1, keepdims=True), -1, 1))) - 25) / 35, 0, 1)
        rests = soften(low_hand * bent, 2)
        near = np.minimum(1, np.linalg.norm(shift, axis=1, keepdims=True) / (.03 * trunk)) * rests
        d1, d2 = (unit(a) * (1 - near) + unit(b) * near for a, b in zip((d1, d2), led(p[:, S] + shift, p[:, W] + shift * (1 - rests), axis, arm, fore)))
        turn[f"{side}Arm"], plain = limb_turn(d1, axis, out, rest_axis), limb_turn(d2, axis, out, rest_axis)
        turn[f"{side}ForeArm"] = plain
        turn[f"{side}Hand"] = plain
    if hands:
        plain = {side[0]: turn[f"{side}Hand"] for side in ("Left", "Right")}
        found, shape = hands(plain)
        for side, s in (("Left", 1), ("Right", -1)):
            got, flip = found[side[0]], np.array([s, 1, 1])
            turn[f"{side}Hand"] = got["palm"]
            for f, name in enumerate(shape.FINGER):
                at = rest[f"{side}Hand"] + shape.roots[f] * flip * shape.size
                for i in range(3):
                    rest[f"{side}Hand{name}{i + 1}"], turn[f"{side}Hand{name}{i + 1}"] = at, got["fingers"][:, f, i]
                    at = at + shape.WAY[f] * flip * shape.long[f, i] * shape.size
            # the forearm takes a half of the turn of the wrist, the way the two bones of a real one do
            q = quat_of(np.swapaxes(plain[side[0]], -1, -2) @ got["palm"])
            q = unit(np.stack([q[..., 0], 0 * q[..., 0], 0 * q[..., 0], q[..., 3]], -1))
            turn[f"{side}ForeArm"] = plain[side[0]] @ between(np.broadcast_to(np.eye(3), got["palm"].shape), turn_of(q), .5)
    return rest, turn, where


def swing(a, b):
    """Shortest turns from the direction ``a`` to the directions ``b``."""
    a, b = np.broadcast_to(unit(np.asarray(a, float)), b.shape), unit(b)
    return turn_of(np.concatenate([np.cross(a, b), 1 + np.sum(a * b, -1, keepdims=True)], -1))


def tip(v, across, angle):
    """Directions leaned forward by an angle round the line that goes across the body."""
    x = unit(across - np.sum(across * v, -1, keepdims=True) * v)
    return np.cos(angle) * v + np.sin(angle) * np.cross(x, v)


def standing(torso, p):
    """The frames where the figure stands straight: what its joints show there is its own build, not its movement. Of all
    that are upright those where it is the tallest: one who hunches stands on straight legs too."""
    upright = torso[:, 1] + unit(p[:, HIP_L] - p[:, ANK_L])[:, 1] + unit(p[:, HIP_R] - p[:, ANK_R])[:, 1] >= 2.85
    if not upright.any():
        return upright
    tall = p[:, [EAR_L, EAR_R], 1].mean(1) - p[:, [ANK_L, ANK_R], 1].mean(1)
    return upright & (tall >= np.quantile(tall[upright], 1 - min(1, .1 * len(p) / upright.sum())))


DRAWN = np.radians(15)  # so much higher or lower than those of a real head the eyes of a drawn one may be
EARS = .5  # how far over the shoulders the ears of an ordinary figure are, a share of the trunk: for a head no frame shows
ON_NECK = .45  # where the head sits on the neck, a share of the way from the shoulders to the ears
STANCE = np.array([np.radians(2), np.radians(3), .02, np.radians(4)])  # how far one take may be from what the others tell of the same character


def ahead(v, base):
    """How far directions lean ahead of the up of a frame, radians."""
    return np.arctan2(np.einsum("ti,ti->t", v, base[..., 2]), np.einsum("ti,ti->t", v, base[..., 1]))


def stance_of(p, hidden=None):
    """How the character of a video stands straight: how far its trunk and its neck lean ahead (radians), how far its ears
    are from the shoulders (shares of the trunk), and how much higher than the ears its eyes are drawn (radians). It is the
    build of a drawn figure and no movement: every lean counts from there. None when it never stands in this video, or its
    head is ``hidden`` where it does."""
    mid = lambda a, b: (p[:, a] + p[:, b]) / 2
    chest, ears = mid(SHO_L, SHO_R), mid(EAR_L, EAR_R)
    trunk = chest - mid(HIP_L, HIP_R)
    stands = standing(unit(trunk), p)
    if hidden is not None:
        stands &= ~hidden
    if stands.sum() < 5:
        return None
    base = frame_of(p[:, SHO_L] - p[:, SHO_R], np.broadcast_to([0., 1, 0], trunk.shape))
    own = (ahead(trunk, base), ahead(ears - chest, base), np.linalg.norm(ears - chest, axis=1) / np.maximum(np.linalg.norm(trunk, axis=1), 1e-6),
           eyes_up(p))
    return [float(np.median(v[stands])) for v in own]


def eyes_up(p):
    """How much higher than the ears the eyes are, radians, frame by frame."""
    look = (p[:, EYE_L] + p[:, EYE_R] - p[:, EAR_L] - p[:, EAR_R]) / 2
    across = unit(p[:, EAR_L] - p[:, EAR_R] + p[:, EYE_L] - p[:, EYE_R])
    look = look - np.sum(look * across, -1, keepdims=True) * across
    return np.arctan2(look[:, 1], np.hypot(look[:, 0], look[:, 2]))


def the_stance(own, known, far, eyes):
    """The stance to count from: that of this very video, but no farther than ``STANCE`` from what the other videos of the
    character tell. Somebody who is bent from the first frame to the last shows none; the usual one is taken then, with
    the ears as ``far`` from the shoulders as they ever are. ``eyes``: how much higher than the ears its eyes are in the
    frames that see its head over an upright trunk; it mostly looks straight ahead in them, unless that is more than ``DRAWN``
    away from the usual."""
    if own is None:
        usual = np.radians(8)
        own = known if known is not None else [0., np.radians(10), far, usual + np.clip(float(np.median(eyes)) - usual, -DRAWN, DRAWN) if len(eyes) >= 5 else usual]
    if known is not None:
        own = np.clip(own, np.asarray(known) - STANCE, np.asarray(known) + STANCE)
    return own[0], own[1], own[2], float(np.clip(own[3], 0, np.radians(40)))


def walk(rest, turn, where):
    """World places of the bones for the turns."""
    out = {}
    for name, parent in NAMES:
        if name not in rest:
            continue
        out[name] = where if parent is None else out[parent] + np.einsum("tij,j->ti", turn[parent], rest[name] - rest[parent])
    return out


# ---- the file --------------------------------------------------------------------------------------------------

FILMED = {"nose": NOSE, "ear_l": EAR_L, "ear_r": EAR_R, "shoulder_l": SHO_L, "shoulder_r": SHO_R, "elbow_l": ELB_L, "elbow_r": ELB_R,
          "wrist_l": WRI_L, "wrist_r": WRI_R, "hip_l": HIP_L, "hip_r": HIP_R, "knee_l": KNE_L, "knee_r": KNE_R, "ankle_l": ANK_L,
          "ankle_r": ANK_R, "toe_l": BIG_L, "toe_r": BIG_R, "heel_l": HEEL_L, "heel_r": HEEL_R}


def floor_under(p, stands):
    """How low the floor is (y grows down): where the feet that stand are, or, when hardly any do, the lowest feet of the clip."""
    rows = np.nonzero(stands.any(1))[0]
    if len(rows) < max(5, .15 * len(p)):
        return float(np.quantile(p[:, SOLES, 1].max(1), .9))
    return float(np.median(np.where(stands, p[:, SOLES, 1], -np.inf)[rows].max(1)))


def over_floor(rest, turn, where, fps=FPS):
    """How high the steps of the figure are over the floor, frame by frame. A camera that looks a little from above, or a
    figure that comes nearer, lifts it or lets it down slowly, and that is no movement of its own. The lowest it is within a
    step is its floor: a step, a hop and the rise of a walk stay. Who lies, sits or leaps high goes with the floor of his
    last step, but no part of him goes under it."""
    from scipy.ndimage import maximum_filter1d, minimum_filter1d

    got, tall = walk(rest, turn, where), rest["Head"][1] * 1.12
    low = np.full(len(where), np.inf)
    for side in ("Left", "Right"):
        ankle, ball = rest[f"{side}Foot"], rest[f"{side}ToeBase"]
        for z in (ankle[2], ball[2], ball[2] + .25 * (ball[2] - ankle[2])):
            low = np.minimum(low, (got[f"{side}Foot"] + np.einsum("tij,j->ti", turn[f"{side}Foot"], np.array([ankle[0], 0, z]) - ankle))[:, 1])
    stands = where[:, 1] > .7 * rest["Hips"][1]
    step = 2 * round(STEP * fps / 2 - .5) + 1
    least = minimum_filter1d(np.where(stands, low, np.inf), step, mode="nearest")
    level = maximum_filter1d(np.where(stands, least, -np.inf), step, mode="nearest")  # the feet of one who falls rise, and that is not his floor
    level = np.where(stands & (np.abs(level) < HANGS * tall), level, np.nan)
    if np.isnan(level).all():
        return np.zeros(len(where))
    # between the places where it stands the floor goes on from one to the other
    at = np.arange(len(level))
    known = ~np.isnan(level)
    level = np.interp(at, at[known], level[known])
    under = np.min([got[name][:, 1] - r * tall for name, r in THICK.items()], axis=0)
    level = np.where(stands, level, np.minimum(level, minimum_filter1d(under, 5, mode="nearest")))
    return soften(level[:, None], 3 * fps / FPS)[:, 0]


def filmed(seen, sure, rest, origin, k, hands):
    """The points as the video shows them, before anything is smoothed or held to a length: whoever plays the movement
    on a character compares the character with them (``match.mjs``). By frame and point: how far to the left and how
    high the front view has it, how high the side view, how far ahead; in the units of the clip. And how sure each view is.
    ``hands``: how well each hand is seen, where it is not its fingers are only guessed."""
    at = np.stack([seen[..., 0] - origin[..., 0], -seen[..., 1] - origin[..., 1], -seen[..., 2] - origin[..., 1], seen[..., 3] - origin[..., 2]], -1)[:, list(FILMED.values())] * k
    trust = np.stack([sure[..., 0], sure[..., 3]], -1)[:, list(FILMED.values())]
    long = lambda *chain: float(sum(np.linalg.norm(rest[b] - rest[a]) for a, b in zip(chain, chain[1:])))
    return {"names": list(FILMED), "n": len(at), "at": np.round(at, 3).ravel().tolist(), "sure": np.round(trust, 2).ravel().tolist(),
            "hands": {k: np.round(v, 2).tolist() for k, v in hands.items()},
            "reach": {"arm": long("LeftArm", "LeftForeArm", "LeftHand"), "leg": long("LeftUpLeg", "LeftLeg", "LeftFoot"),
                      "upper": long("LeftArm", "LeftForeArm"), "thigh": long("LeftUpLeg", "LeftLeg"),
                      "trunk": float(rest["LeftArm"][1] - rest["LeftUpLeg"][1]), "hips": float(rest["Hips"][1])}}


HEAD_SEEN = (.68, .78)  # how sure the points of a head are, from the view that sees each better: less than the first is a guess
AT_HEAD = (.17, .23)  # how far the middle of a palm is from the head or the face: nearer than the first it is at them, shares of the figure


def at_the_head(p, turn, k, seen):
    """Where the hands are from the head while they are at it, scratching or eating. Another body has its shoulders lower or
    its neck longer, and a hand put there by its arm alone comes to the collar and not to the mouth. For each such hand
    by frame ``from``: its wrist from the middle between the ears, units of the clip, and ``w``: how much it is at the head.
    ``seen``: how well each point is seen; where a head is behind the palms, nobody knows where it is."""
    size, ears = float(np.ptp(p[..., 1])), soften((p[:, EAR_L] + p[:, EAR_R]) / 2, 1)
    out, plain = {}, np.clip((soften(seen[:, [NOSE, EAR_L, EAR_R, EYE_L, EYE_R]].mean(1)[:, None], 2)[:, 0] - HEAD_SEEN[0]) / (HEAD_SEEN[1] - HEAD_SEEN[0]), 0, 1)
    for letter, name, wrist, way in (("L", "LeftHand", WRI_L, 1), ("R", "RightHand", WRI_R, -1)):
        off = p[:, wrist] - ears
        palm = off + turn[name][..., 0] * way * .05 * size
        far = np.minimum(*[np.linalg.norm(palm - (p[:, NOSE] - ears) * part, axis=1) for part in (0, .5)]) / size
        near = np.clip((AT_HEAD[1] - far) / (AT_HEAD[1] - AT_HEAD[0]), 0, 1)
        near = soften((near * near * (3 - 2 * near) * plain)[:, None], 1.5)[:, 0]
        if near.max() > .1:
            out[letter] = {"from": np.round(off * k, 3).ravel().tolist(), "w": np.round(near, 2).tolist()}
    return out


def write_glb(path: Path, rest, turn, where, fps, title, more=None):
    """``more``: what else the clip carries, a face for one; it lies in ``extras`` of the scene."""
    names = [n for n, _ in NAMES if n in rest]
    parent = dict(NAMES)
    n = len(where)
    blob, views, accessors = bytearray(), [], []

    def put(a, kind):
        a = np.asarray(a, np.float32)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": a.nbytes})
        accessors.append({"bufferView": len(views) - 1, "componentType": 5126, "count": len(a), "type": kind,
                          **({"min": [float(a.min())], "max": [float(a.max())]} if kind == "SCALAR" else {})})
        blob.extend(a.tobytes())
        return len(accessors) - 1

    time = put(np.arange(n) / fps, "SCALAR")
    nodes, samplers, channels = [], [], []
    for i, name in enumerate(names):
        up = parent[name]
        nodes.append({"name": f"mixamorig:{name}", "translation": [float(v) for v in rest[name] - (rest[up] if up else 0)],
                      "children": [k for k, o in enumerate(names) if parent[o] == name]})
        local = turn[name] if up is None else np.swapaxes(turn[up], -1, -2) @ turn[name]
        samplers.append({"input": time, "output": put(quat_of(local), "VEC4"), "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": i, "path": "rotation"}})
    samplers.append({"input": time, "output": put(where, "VEC3"), "interpolation": "LINEAR"})
    channels.append({"sampler": len(samplers) - 1, "target": {"node": 0, "path": "translation"}})
    for node in nodes:
        if not node["children"]:
            del node["children"]
    doc = {"asset": {"version": "2.0", "generator": "BuildBible two_view"}, "scene": 0, "scenes": [{"nodes": [0], "extras": {"measured": True, **(more or {})}}], "nodes": nodes,
           "animations": [{"name": title, "samplers": samplers, "channels": channels}], "accessors": accessors,
           "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    # `measured`: the joints were measured in two views, a crouch here is a crouch in the video and is not put upright
    head = json.dumps(doc, ensure_ascii=False).encode()
    head += b" " * (-len(head) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(head) + len(blob)) + struct.pack("<II", len(head), 0x4E4F534A) + head
                     + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


def two_halves(views, fps=FPS):
    """The two views at one scale and with their limbs named right: front, side, which way the figure looks in the side one,
    in how many frames names were exchanged, its near side, the frames where the front view is not to be believed, and those
    where the head is only held over the shoulders."""
    front, side = sort_views([np.asarray(v, float) for v in views])
    front = front_names(front)
    side, way, exchanged, near = one_scale(front, side, fps)
    side = not_there(front, side, float(np.ptp(front[:, :BODY, 1])), fps)
    front, side, headless = head_held(front, side, way)
    front = in_reach(broad(front, side), side)
    wrong = argue(front, side)
    return by_side_only(front, side, wrong), side, way, exchanged, near, wrong, headless


def solve(views, build=None, fps=FPS, stance=None):
    """The movement of two views (2, frames, 133, x y score): rest, turns, place, what was measured about it, and the
    points of the video in the space of the clip (``filmed``). ``build`` and ``stance``: how the character is
    built and how it stands straight (``figure_of``), when it is known from its other videos."""
    front, side, way, exchanged, near, wrong, headless = two_halves(views, fps)
    p, floor, low, planted = None, None, None, None
    for rounds in (6, 14):
        seen, sure, lens = places(front, side, way, near, p, wrong, fps)
        lengths, well = rod_lengths(seen[:, :BODY], sure[:, :BODY], RODS, MIRROR)
        if build is not None:  # what this take shows well it knows better: a drawn figure is not quite the same in two videos
            lengths += (np.asarray(build) * stature(lengths) - lengths) * (1 - well)
        larger = np.where(wrong, 1, drawn_larger(seen[:, :BODY], sure[:, :BODY], RODS, lengths))
        seen = at_its_size(seen, larger)
        sure = one_place(seen, sure)
        found = lambda seen, sure: settle(seen[:, :BODY], sure[:, :BODY], RODS, lengths, smooth=np.where(np.isin(np.arange(BODY), SOLES), QUICK, 1.5), rounds=rounds, floor=low, planted=planted)
        p = found(seen, sure)
        righted = with_the_joint(seen, sure, p)
        if righted:
            p = found(*righted)
            sure[..., 3][righted[0][..., 3] != seen[..., 3]] = 0  # what was not believed is no measure of the movement either
        floor, planted = floor_under(p, lens.feet), on_its_floor(p, lens.feet)
        stands = float(np.quantile(floor - p[:, [HIP_L, HIP_R], 1].mean(1), .9))
        low = np.where(np.isin(np.arange(BODY), (HIP_L, HIP_R)), floor - SEAT * stands, floor)
    # y up, the middle of the clip's start at the origin, the soles on the floor
    p = p * [1, -1, 1]
    start = p[0, [HIP_L, HIP_R]].mean(0)
    origin = np.array([start[0], -floor, start[2]])
    p = p - origin
    hands, told = None, {}
    if front.shape[1] >= 133:
        fit = neighbour("hand_fit")
        both = [{k: v[:, at:at + 21] for k, at in HAND.items()} for v in (front, side, seen)]
        trust = fit.weights(both[0], both[1], near)
        told = {letter: v.mean(1).max(1) for letter, v in trust.items()}  # by the view that sees the hand better
        hands = lambda plain: fit.fit({k: v * [1, -1, -1, 1] for k, v in both[2].items()}, trust, plain,
                                      {"L": p[:, WRI_L, 1], "R": p[:, WRI_R, 1]})
    rest, turn, where = body(p, sure[:, :BODY], hands, lens.feet, stance, headless)
    lift = np.zeros((len(p), 3))
    lift[:, 1] = over_floor(rest, turn, where, fps)
    p, where, origin = p - lift[:, None], where - lift, origin + lift[:, None]
    k = HIPS_M / rest["Hips"][1]
    rest = {name: v * k for name, v in rest.items()}
    size = float(np.ptp(p[..., 1]))
    got = walk(rest, turn, where * k)
    miss = {}
    for name, j in (("LeftFoot", ANK_L), ("RightFoot", ANK_R), ("LeftLeg", KNE_L), ("RightLeg", KNE_R), ("LeftHand", WRI_L), ("RightHand", WRI_R)):
        miss[name] = round(float(np.median(np.linalg.norm(got[name] / k - p[:, j], axis=1)) / size), 4)
    report = {"frames": len(p), "exchanged": exchanged, "opposite": near == way, "lens": {**lens.told, "larger": [round(float(v), 2) for v in (larger.min(), larger.max())]}, "miss": miss,
              # how much of the clip each hand is seen in one view at least
              "hands": {letter: round(float(np.mean(v > .3)), 2) for letter, v in told.items()},
              "views_differ": round(float(np.median(np.abs(seen[:, 5:17, 1] - seen[:, 5:17, 2]))) / size, 4)}
    seen[:, [HIP_L, HIP_R]] = (p[:, [HIP_L, HIP_R]] + origin)[..., [0, 1, 1, 2]] * [1, -1, -1, 1]  # nobody sees a hip joint
    sure[:, [HIP_L, HIP_R]] = 1
    sure[wrong, :, 0] = 0
    sure[np.ix_(headless, HEAD)] = 0  # what was only held is no measure of the movement
    shown = {**filmed(seen, sure, rest, origin, k, told), "at_head": at_the_head(p, turn, k, np.maximum(front[..., 2], side[..., 2]))}
    if wrong.any():
        report["argue"] = shown["argue"] = [[a, b - 1] for a, b in runs(wrong)]
    guessed = {part: [[a, b - 1] for a, b in runs(mask)] for part, mask in (("head", headless), ("legs", legless(front))) if mask.any()}
    if guessed:
        report["guessed"] = shown["guessed"] = guessed
    return rest, turn, where * k, report, shown


def main() -> int:
    ask = argparse.ArgumentParser()
    ask.add_argument("points", type=Path)
    ask.add_argument("out", type=Path)
    ask.add_argument("--report", type=Path)
    args = ask.parse_args()
    data = json.loads(args.points.read_text(encoding="utf-8"))
    views = [np.asarray(v, float).reshape(len(v), -1, 3) for v in data["views"]]
    try:
        rest, turn, where, report, shown = solve(views, fps=float(data["fps"]))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    write_glb(args.out, rest, turn, where, float(data["fps"]), args.points.stem, {"filmed": {**shown, "fps": float(data["fps"])}})
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
