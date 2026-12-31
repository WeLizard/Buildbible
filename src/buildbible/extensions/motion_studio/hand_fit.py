"""The hands of a figure that a video shows twice, from the front and from the side.

A hand is small and mostly hidden in one of the views: the thigh covers it, the other hand does, or it is seen from its
edge. The points of a hidden hand are a guess, and put together point by point the guess spoils the view that is right.
So a whole hand is laid on both views at once: a palm that does not bend and five fingers that close only towards it,
of one shape through the clip and the same for the left and the right. A view counts as much as it is sure of the hand.
What neither view tells is a hand at ease.

One picture of a hand has two readings, bent to the viewer and from the viewer. The wrist, the fingers, the floor and
the frames around tell which is right, therefore the search starts from several turns of the wrist and the best way
through the clip is taken. Needs numpy and scipy, nothing of BuildBible.
"""
from __future__ import annotations

import numpy as np

FINGER = ("Thumb", "Index", "Middle", "Ring", "Pinky")
# A hand that lies along +x with its back up (+y) and its thumb ahead (+z); 1 is from the wrist to the middle knuckle.
ROOTS = np.array([[.30, -.08, .28], [.96, 0, .20], [1, 0, 0], [.95, 0, -.19], [.87, 0, -.36]])
LONG = np.array([[.42, .32, .26], [.45, .27, .22], [.50, .30, .23], [.46, .29, .22], [.36, .21, .19]])
WAY = np.array([[.75, -.2, .62], [1, 0, 0], [1, 0, 0], [1, 0, 0], [1, 0, 0]])
WAY = WAY / np.linalg.norm(WAY, axis=1, keepdims=True)
CLOSES = np.array([[0, -.6, -.8], [0, -1, 0], [0, -1, 0], [0, -1, 0], [0, -1, 0]])  # where a finger goes when it closes
LAST = np.array([1, .7, .7, .7, .7])  # the last joint follows the middle one
D = np.pi / 180
# the turn of the wrist from the forearm: round the forearm, aside, up and down; how free it is and where it ends
WRIST, WRIST_END = np.array([70, 20, 45]) * D, np.array([100, 35, 80]) * D
# by finger: aside (to the thumb is less than nothing), at the root, in the middle: at ease, how free, the least and the most.
# A hand at ease is a fan, not a paddle: so stand the fingers of the hands that videos show well, in the middle of 2500 frames
EASE = np.array([[-7, 10, 15], [-10, 17, 19], [-2, 17, 19], [6, 17, 19], [15, 17, 19]]) * D
FREE = np.array([[28, 20, 28]] + [[16, 35, 35]] * 4) * D
LEAST = np.array([[-45, -20, -5]] + [[-35, -15, 0]] * 4) * D
MOST = np.array([[30, 45, 70]] + [[35, 95, 105]] * 4) * D
STIFF = 6 * D
ALIKE = 28 * D   # how much neighbour fingers differ
# The tips of a closed hand are not seen, a model puts them on the edge of the fist: such a fist is only half closed. From
# the first closing (the root and the middle of the fingers together) to the second so much is added, up to a full fist.
FIST = (60 * D, 100 * D, .6)
OVER = np.array([40, 50]) * D  # the thumb lies over the fingers of a fist
NOISE = .09      # of a point, shares of the palm
LARGER = .2     # a hand stretched out to the camera is drawn larger than the body it belongs to: so much is usual
STRAY = .4       # a point this far from where the hand can have it is wrong
LEANS = (.4, 1.2)  # a wrist lower over the floor than the first (in palms) leans on it, higher than the second does not
SEEN = (.5, .78)  # a view whose points are sure less than the first tells nothing of the hand, more than the second all


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def exp(w):
    """Turns by rotation vectors."""
    a = np.linalg.norm(w, axis=-1)[..., None, None]
    k = np.zeros(w.shape[:-1] + (3, 3))
    k[..., 0, 1], k[..., 0, 2], k[..., 1, 2] = -w[..., 2], w[..., 1], -w[..., 0]
    k -= np.swapaxes(k, -1, -2)
    a = np.maximum(a, 1e-9)
    return np.eye(3) + np.sin(a) / a * k + (1 - np.cos(a)) / a ** 2 * k @ k


def log(r):
    """Rotation vectors of turns, no longer than half a circle."""
    c = np.clip((np.trace(r, axis1=-2, axis2=-1) - 1) / 2, -1, 1)
    v = np.stack([r[..., 2, 1] - r[..., 1, 2], r[..., 0, 2] - r[..., 2, 0], r[..., 1, 0] - r[..., 0, 1]], -1)
    a, long = np.arccos(c)[..., None], np.linalg.norm(v, axis=-1, keepdims=True)
    small = v / 2
    big = v / np.maximum(long, 1e-9) * a
    # near half a circle the difference vanishes, the axis is read from the diagonal
    axis = np.sqrt(np.maximum((np.diagonal(r, axis1=-2, axis2=-1) + 1) / 2, 0))
    k = np.argmax(axis, -1)[..., None]
    sign = np.sign(np.take_along_axis(r, np.broadcast_to(k[..., None], r.shape[:-1] + (1,)), -1)[..., 0])
    np.put_along_axis(sign, k, 1, -1)
    return np.where(long < 1e-3, np.where(c[..., None] > 0, small, unit(axis * np.where(sign == 0, 1, sign)) * a), big)


class Shape:
    """Roots and lengths of the fingers in palms, a palm (``size``) in the units of the clip. ``s`` mirrors a hand: 1 for
    the left, -1 for the right."""
    FINGER, WAY = FINGER, WAY

    def __init__(self, size, roots=ROOTS, long=LONG):
        self.size, self.roots, self.long = size, roots, long

    def pose(self, s, palm, joints):
        """(points (n, 21, 3) from the wrist, turns of the three bones of each finger (n, 5, 3, 3, 3), axes (n, 5, 3, 3))."""
        n = len(palm)
        flip = np.stack([s, np.ones(n), np.ones(n)], -1)  # x of the left hand goes to the left, of the right to the right
        points, turns, axes = np.zeros((n, 21, 3)), np.zeros((n, 5, 3, 3, 3)), np.zeros((n, 5, 3, 3))
        for f in range(5):
            way, up = WAY[f] * flip, np.array([0., 1, 0])
            to = unit(CLOSES[f] - np.sum(CLOSES[f] * WAY[f]) * WAY[f]) * flip
            axis = unit(np.cross(way, to))
            now, at = palm, np.einsum("nij,nj->ni", palm, self.roots[f] * flip * self.size)
            points[:, 1 + f * 4] = at
            aside, first, mid = np.moveaxis(joints[:, f], -1, 0)
            axes[:, f, 0] = np.einsum("nij,j->ni", now, up) * s[:, None]
            now = now @ exp(up * (aside * s)[:, None])
            for i, bend in enumerate((first, mid, mid * LAST[f])):
                if i < 2:
                    axes[:, f, 1 + i] = np.einsum("nij,nj->ni", now, axis)
                now = now @ exp(axis * bend[:, None])
                turns[:, f, i] = now
                at = at + np.einsum("nij,nj->ni", now, way) * self.long[f, i] * self.size
                points[:, 2 + f * 4 + i] = at
        return points, turns, axes

    def fitted(self, s, palm, turns, goal, weight, lies):
        """The shape the pictures show best for these turns, not far from the usual one. ``goal`` (n, 21, 4)."""
        n = len(palm)
        flip = np.stack([s, np.ones(n), np.ones(n)], -1)
        by, shift = lies
        told = np.stack([weight[:, :, 0].mean(1), weight[:, :, 3].mean(1)], -1).ravel() > .2
        # nobody is larger than himself through a whole clip: that only says the palm was measured too small
        usual = float(np.clip(np.median(by[:, [0, 3]].ravel()[told]), .8, 1.3)) if told.sum() > 5 else 1.
        by = by / usual
        out = Shape(self.size * usual, self.roots.copy(), self.long.copy())
        for f in range(5):
            build = np.zeros((n, 5, 3, 6))  # points of the finger by (root x y z, three lengths); the wrist is 0
            build[:, 1:, :, :3] = (palm * flip[:, None])[:, None]
            for i in range(3):
                build[:, 2 + i:, :, 3 + i] = np.einsum("nij,nj->ni", turns[:, f, i], WAY[f] * flip)[:, None]
            k = [1 + f * 4 + i for i in range(4)]
            rows, right, w = [], [], []
            for c, axis in enumerate((0, 1, 1, 2)):
                rows.append(build[:, 1:, axis]), right.append((goal[:, k, c] - shift[:, None, c]) / by[:, c, None] / out.size), w.append(weight[:, k, c])
            a, b, w = np.concatenate(rows).reshape(-1, 6), np.concatenate(right).ravel(), np.concatenate(w).ravel()
            usual = np.concatenate([ROOTS[f], LONG[f]])
            hold = np.concatenate([[.08, .03, .06], [.12, .08, .08]]) ** -2. * NOISE ** 2 * max(n * .15, 1)
            got = np.linalg.solve((a * w[:, None]).T @ a + np.diag(hold), (a * w[:, None]).T @ b + hold * usual)
            out.roots[f], out.long[f] = got[:3], np.clip(got[3:], LONG[f] * .55, LONG[f] * 1.6)
        return out


def _middle(v, w):
    return np.sum(v * w, 1) / np.maximum(np.sum(w, 1), 1e-9)


def _laid(points, goal, weight, size):
    """The hand lies in each picture where and as large as it lies best: a wrong wrist must not turn the palm, and a palm
    near the camera must not stretch it. (how large by view (n, 2), where (n, 4), weights of the points, how far they are)"""
    now, w = points[:, :, [0, 1, 1, 2]], weight
    large, shift, far = np.ones((len(points), 2)), np.zeros((len(points), 4)), np.zeros(points.shape[:2] + (2,))
    for _ in range(4):
        centre, there = _middle(now, w), _middle(goal, w)
        m, g = now - centre[:, None], goal - there[:, None]
        for view, pair in enumerate(((0, 1), (3, 2))):
            up = sum(np.sum(w[:, :, c] * m[:, :, c] * g[:, :, c], 1) for c in pair) / (size * NOISE) ** 2
            low = sum(np.sum(w[:, :, c] * m[:, :, c] ** 2, 1) for c in pair) / (size * NOISE) ** 2
            large[:, view] = np.clip((up + LARGER ** -2) / (low + LARGER ** -2), .7, 2.5)
        by = large[:, [0, 0, 1, 1]]
        shift = there - centre * by
        left = goal - now * by[:, None] - shift[:, None]
        far = np.stack([np.hypot(left[:, :, a], left[:, :, b]) for a, b in ((0, 1), (3, 2))], -1) / size / large[:, None]
        w = weight * (1 / (1 + (far / STRAY) ** 2) ** 2)[:, :, [0, 0, 1, 1]]
    return large, shift, w, far


def _terms(shape, s, palm, joints, plain, goal, weight, over):
    """Normal equations of one step for every row: (A (n, 18, 18), b (n, 18), cost (n,), points, turns, weights used,
    how large and where each picture has the hand)."""
    n = len(palm)
    points, turns, axes = shape.pose(s, palm, joints)
    size = shape.size
    # how every point moves: with the wrist (3), then aside, root and middle of each finger
    move = np.zeros((n, 21, 3, 18))
    for c in range(3):
        move[:, :, :, c] = np.cross(np.eye(3)[c], points)
    for f in range(5):
        k = 1 + f * 4
        for i in (1, 2, 3):
            for part, at in ((0, 0), (1, 0), (2, 1)):
                if i > at:
                    v = np.cross(axes[:, f, part], points[:, k + i] - points[:, k + at])
                    if part == 2 and i == 3:
                        v = v + LAST[f] * np.cross(axes[:, f, 2], points[:, k + 3] - points[:, k + 2])
                    move[:, k + i, :, 3 + f * 3 + part] = v
    axis = [0, 1, 1, 2]
    large, shift, w, far = _laid(points, goal, weight, size)
    by = large[:, [0, 0, 1, 1]]
    left = (goal - points[:, :, axis] * by[:, None] - shift[:, None]) / (size * NOISE)
    rows, values = [], []  # every row is one equation: row · step = value
    for c in range(4):
        j = move[:, :, axis[c]] * by[:, c, None, None] / (size * NOISE)
        j = j - _middle(j, w[:, :, c, None])[:, None]
        k = np.sqrt(w[:, :, c]) / by[:, c, None]
        rows.append(j * k[..., None]), values.append(left[:, :, c] * k)
    lost = (far / (NOISE * (1 + (far / STRAY) ** 2) ** .5)) ** 2
    cost = np.sum(lost * weight[:, :, [0, 3]], (1, 2)) + np.sum(((large - 1) / LARGER) ** 2, 1)

    # what a wrist and fingers can do, and how they are at ease
    own, told = np.zeros((n, 42, 18)), np.zeros((n, 42))
    bent = log(np.swapaxes(plain, -1, -2) @ palm)
    end = np.clip(bent, -WRIST_END, WRIST_END)
    own[:, 0:3, :3] = np.swapaxes(plain, -1, -2) / WRIST[:, None]
    told[:, 0:3] = -bent / WRIST
    own[:, 3:6, :3] = np.swapaxes(plain, -1, -2) * (end != bent)[..., None] / STIFF
    told[:, 3:6] = (end - bent) / STIFF
    v, k = joints.reshape(n, 15), np.arange(15)
    end = np.clip(v, LEAST.ravel(), MOST.ravel())
    own[:, 6 + k, 3 + k] = 1 / FREE.ravel()
    told[:, 6:21] = (EASE.ravel() - v) / FREE.ravel()
    own[:, 21 + k, 3 + k] = (end != v) / STIFF
    told[:, 21:36] = (end - v) / STIFF
    for i, (f, part) in enumerate((f, part) for f in (1, 2, 3) for part in (1, 2)):
        own[:, 36 + i, 3 + f * 3 + part], own[:, 36 + i, 6 + f * 3 + part] = 1 / ALIKE, -1 / ALIKE
        told[:, 36 + i] = (joints[:, f + 1, part] - joints[:, f, part]) / ALIKE
    rows.append(own), values.append(told)
    cost = cost + np.sum(told ** 2, 1)
    # nothing of a hand sinks into the floor
    sunk = np.minimum(over[:, None] + points[:, 1:, 1], 0) / (size * NOISE) * .7
    rows.append(move[:, 1:, 1] / (size * NOISE) * .7 * (sunk < 0)[..., None]), values.append(-sunk)
    cost = cost + np.sum(sunk ** 2, 1)
    # and it leans on the floor with the palm, not with the back
    back = palm[:, :, 1]
    lean = np.clip((LEANS[1] - over / size) / (LEANS[1] - LEANS[0]), 0, 1) * 3
    short = np.minimum(back[:, 1] - .5, 0) * lean
    row = np.zeros((n, 1, 18))
    row[:, 0, :3] = np.cross(back, [0., 1, 0]) * (lean * (short < 0))[:, None]
    rows.append(row), values.append(-short[:, None])
    cost = cost + short ** 2
    rows, values = np.concatenate(rows, 1), np.concatenate(values, 1)
    a, b = np.swapaxes(rows, 1, 2) @ rows, (np.swapaxes(rows, 1, 2) @ values[..., None])[..., 0]
    return a, b, cost, points, turns, w, (by, shift)


def _step(palm, joints, move, most=.6):
    k = np.minimum(1, most / np.maximum(np.abs(move).max(-1, keepdims=True), 1e-9))
    move = move * k
    return exp(move[:, :3]) @ palm, joints + move[:, 3:].reshape(-1, 5, 3)


def weights(front, side, near):
    """How much each view tells of each hand: by letter (n, 21, 2). ``front``/``side`` by letter (n, 21, x y score)."""
    out = {}
    for letter in front:
        views = []
        for v in (front[letter], side[letter]):
            hand = np.clip((np.mean(v[..., 2], 1) - SEEN[0]) / (SEEN[1] - SEEN[0]), 0, 1) ** 2
            views.append(hand[:, None] * np.clip(v[..., 2], 0, 1) ** 2)
        out[letter] = np.stack(views, -1)
    if len(out) == 2:
        # Two hands at one place of a picture are one hand read twice: it belongs to the one in front.
        for c, view in enumerate((front, side)):
            size = np.median([np.linalg.norm(v[:, 9, :2] - v[:, 0, :2], axis=1) for v in view.values()])
            same = np.median(np.linalg.norm(view["L"][..., :2] - view["R"][..., :2], axis=2), axis=1) < .45 * size
            same = np.convolve(same, np.ones(3))[1:-1] > 1  # "same" is never shorter than its three
            sure = {k: np.mean(v[..., 2], 1) for k, v in view.items()}
            for letter, other in (("L", "R"), ("R", "L")):
                behind = (letter == ("R" if near > 0 else "L")) if c else sure[letter] < sure[other]
                out[letter][same & behind, :, c] = 0
    return out


def fit(goal, weight, plain, over, starts=(-90, 0, 90), flexes=(-50, 0, 50)):
    """``goal`` by letter (n, 21, 4): to the left, up by the front view, up by the side view, ahead; ``weight`` by letter
    (n, 21, 2); ``plain`` the turn a hand has when it only goes on along the forearm; ``over`` how high the wrist is over
    the floor. Returns by letter {"palm" (n,3,3), "fingers" (n,5,3,3,3), "joints" (n,5,3)} and the shape."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    letters = list(goal)
    n = len(goal[letters[0]])
    side = np.concatenate([np.full(n, 1. if k == "L" else -1.) for k in letters])
    g, base, high = (np.concatenate([v[k] for k in letters]) for v in (goal, plain, over))
    w = np.concatenate([weight[k] for k in letters])[..., [0, 0, 1, 1]] * [1, .8, .8, 1]
    rows = len(g)
    # the palm is seen whole where it does not turn away: near the longest it was in a view that is sure of it
    long, trust = [], []
    for a, b in ((0, 1), (3, 2)):
        long.append(np.hypot(g[:, 9, a] - g[:, 0, a], g[:, 9, b] - g[:, 0, b])), trust.append(np.minimum(w[:, 9, a], w[:, 0, a]))
    long, trust = np.concatenate(long), np.concatenate(trust)
    good = trust > max(.1, float(np.quantile(trust, .5)))
    shape = Shape(float(np.quantile(long[good] if good.sum() > 5 else long, .85)))

    tries = [exp(np.array([0, 0, f * D])) @ exp(np.array([t * D, 0, 0])) for t in starts for f in flexes]
    many = len(tries)
    again = lambda v: np.repeat(v[None], many, 0).reshape((many * rows,) + v.shape[1:])
    palm = np.concatenate([base @ t for t in tries])
    joints = np.tile(EASE, (many * rows, 1, 1))
    S, B, G, W, H = again(side), again(base), again(g), again(w), again(high)
    for _ in range(14):
        a, b, *_ = _terms(shape, S, palm, joints, B, G, W, H)
        palm, joints = _step(palm, joints, np.linalg.solve(a + np.eye(18) * 3, b[..., None])[..., 0])
    cost = _terms(shape, S, palm, joints, B, G, W, H)[2].reshape(many, rows)
    palm, joints = palm.reshape(many, rows, 3, 3), joints.reshape(many, rows, 5, 3)
    kept_palm, kept_joints = np.empty((rows, 3, 3)), np.empty((rows, 5, 3))
    for h in range(len(letters)):  # the best way through the clip: a palm does not turn over between two frames
        at = slice(h * n, h * n + n)
        c, p, j = cost[:, at], palm[:, at], joints[:, at]
        best, back = c[:, 0].copy(), np.zeros((n, many), int)
        for t in range(1, n):
            turned = np.arccos(np.clip((np.einsum("aij,bij->ab", p[:, t - 1], p[:, t]) - 1) / 2, -1, 1))
            pay = best[:, None] + 15 * (turned / (30 * D)) ** 2
            back[t] = np.argmin(pay, 0)
            best = pay[back[t], np.arange(many)] + c[:, t]
        k = int(np.argmin(best))
        for t in range(n - 1, -1, -1):
            kept_palm[h * n + t], kept_joints[h * n + t] = p[k, t], j[k, t]
            k = back[t][k]
    palm, joints = kept_palm, kept_joints

    eye = sparse.identity(n, format="csr")
    each = sparse.identity(len(letters), format="csr")
    step = sparse.kron(each, eye[1:] - eye[:-1]).tocsr() if n > 1 else sparse.csr_matrix((0, rows))
    bend = sparse.kron(each, eye[2:] - 2 * eye[1:-1] + eye[:-2]).tocsr() if n > 2 else sparse.csr_matrix((0, rows))
    speed, jerk = np.full(18, 1 / (30 * D)), np.full(18, 1 / (7 * D))
    speed[:3], jerk[:3] = 1 / (45 * D), 1 / (9 * D)
    r, c = np.meshgrid(np.arange(18), np.arange(18), indexing="ij")
    base_at = (np.arange(rows) * 18)[:, None, None]
    smooth = sparse.kron(step.T @ step, sparse.diags(speed ** 2)) + sparse.kron(bend.T @ bend, sparse.diags(jerk ** 2))
    firsts = np.delete(np.arange(rows), np.arange(n - 1, rows, n)) if n > 1 else np.zeros(0, int)
    for turnover in range(12):
        a, b, _, _, turns, used, lies = _terms(shape, side, palm, joints, base, g, w, high)
        if turnover in (2, 5):
            shape = shape.fitted(side, palm, turns, g, used, lies)
            continue
        # how the palm goes now, as steps between the frames: these are what must be calm
        flow = np.zeros((rows, 18))
        gone = np.zeros((len(firsts), 18))
        gone[:, :3] = log(palm[firsts + 1] @ np.swapaxes(palm[firsts], -1, -2)) if len(firsts) else 0
        gone[:, 3:] = (joints[firsts + 1] - joints[firsts]).reshape(-1, 15) if len(firsts) else 0
        flow -= step.T @ (gone * speed ** 2)
        if bend.shape[0]:
            pairs = gone.reshape(len(letters), n - 1, 18)
            flow -= bend.T @ ((pairs[:, 1:] - pairs[:, :-1]).reshape(-1, 18) * jerk ** 2)
        big = sparse.csr_matrix((a.ravel(), ((base_at + r).ravel(), (base_at + c).ravel())), shape=(rows * 18, rows * 18)) + smooth
        got = spsolve((big + sparse.identity(rows * 18) * .5).tocsc(), (b + flow).ravel()).reshape(rows, 18)
        palm, joints = _step(palm, joints, got, .4)
    points = shape.pose(side, palm, joints)[0]  # as seen
    closed = np.clip((joints[:, 1:, 1:].sum(-1).mean(1) - FIST[0]) / (FIST[1] - FIST[0]), 0, 1)
    closed = (closed ** 2 * (3 - 2 * closed))[:, None]
    joints[:, 1:, 1:] *= 1 + FIST[2] * closed[..., None]
    joints[:, 0, 1:] += closed * np.maximum(OVER - joints[:, 0, 1:], 0)
    joints = np.clip(joints, LEAST, MOST)
    turns = shape.pose(side, palm, joints)[1]
    out = {}
    for h, letter in enumerate(letters):
        at = slice(h * n, h * n + n)
        out[letter] = {"palm": palm[at], "fingers": turns[at], "joints": joints[at], "points": points[at]}
    return out, shape
