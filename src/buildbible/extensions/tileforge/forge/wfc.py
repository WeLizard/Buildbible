"""Wave Function Collapse, overlapping model (Gumin 2016), on a torus: the output wraps, so it tiles.

The sample is a small indexed image (from the recipe picture: shrunk and reduced to a few colours, or a built-in
sample). Every N x N window of the sample (wrapping, optionally rotated and mirrored) is a pattern; neighbouring
cells must agree on their overlap. Cells collapse lowest-entropy first; contradictions restart with a new seed.
"""
from functools import lru_cache
import numpy as np

SAMPLES = {
    "rooms": [
        "##########",
        "#....#...#",
        "#....#...#",
        "#........#",
        "######.###",
        "#....#...#",
        "#........#",
        "#....#...#",
        "##########",
    ],
    "flowers": [
        "..........",
        "...o......",
        "..ooo..o..",
        "...o..ooo.",
        "...|...o..",
        "...|...|..",
        "gggggggggg",
        "dddddddddd",
    ],
    "links": [
        "..xx..xx..",
        ".x..xx..x.",
        "x...xx...x",
        "x..x..x..x",
        ".xx....xx.",
        ".xx....xx.",
        "x..x..x..x",
        "x...xx...x",
        ".x..xx..x.",
        "..xx..xx..",
    ],
}
SAMPLE_COLOURS = {"#": "#5B4636", ".": "#E9DCC3", "o": "#D95D5D", "|": "#4F7A3A", "g": "#7DAA4F", "d": "#8C6A4F",
                  "x": "#2F5D7C"}
SAMPLE_TITLES = {"picture": "Из картинки", "rooms": "Комнаты", "flowers": "Цветы", "links": "Звенья"}


def builtin(name):
    rows = SAMPLES[name]
    chars = sorted(set("".join(rows)))
    idx = np.array([[chars.index(c) for c in r] for r in rows], np.int64)
    return idx, [SAMPLE_COLOURS[c] for c in chars]


def _variants(p, sym):
    out = [p]
    if sym >= 2:
        out.append(p[:, ::-1])
    if sym >= 8:
        out = []
        q = p
        for _ in range(4):
            out += [q, q[:, ::-1]]
            q = np.rot90(q)
    return out


@lru_cache(maxsize=8)
def run(sample_key, idx_bytes, shape, N, M, sym, seed, tries=12):
    """Returns the M x M grid of colour indices (top-left pixel of each collapsed pattern)."""
    idx = np.frombuffer(idx_bytes, np.int64).reshape(shape)
    h, w = idx.shape
    pats = {}
    for y in range(h):
        for x in range(w):
            p = idx[np.ix_((y + np.arange(N)) % h, (x + np.arange(N)) % w)]
            for q in _variants(p, sym):
                k = q.tobytes()
                pats[k] = pats.get(k, 0) + 1
    keys = list(pats)
    P = len(keys)
    arr = np.array([np.frombuffer(k, np.int64).reshape(N, N) for k in keys])
    wts = np.array([pats[k] for k in keys], np.float64)
    dirs = ((1, 0), (0, 1), (-1, 0), (0, -1))
    compat = []
    for dx, dy in dirs:
        a = arr[:, max(0, dy):N + min(0, dy), max(0, dx):N + min(0, dx)]
        b = arr[:, max(0, -dy):N + min(0, -dy), max(0, -dx):N + min(0, -dx)]
        c = (a.reshape(P, -1)[:, None, :] == b.reshape(P, -1)[None, :, :]).all(-1)
        compat.append(c.astype(np.float32))
    logw = np.log(wts)
    for t in range(tries):
        rng = np.random.default_rng(seed * 101 + t)
        wave = np.ones((M * M, P), bool)
        ok = True
        noise = rng.random(M * M) * 1e-3
        while True:
            cnt = wave.sum(1)
            if (cnt == 0).any():
                ok = False; break
            und = cnt > 1
            if not und.any():
                break
            ent = np.where(und, np.log(np.maximum((wave * wts).sum(1), 1e-12)) - (wave * wts * logw).sum(1) / np.maximum((wave * wts).sum(1), 1e-12) + noise, np.inf)
            c = int(np.argmin(ent))
            pw = wave[c] * wts
            choice = rng.choice(P, p=pw / pw.sum())
            wave[c] = False; wave[c, choice] = True
            stack = [c]
            while stack and ok:
                cc = stack.pop()
                cy, cx = divmod(cc, M)
                cur = wave[cc].astype(np.float32)
                for d, (dx, dy) in enumerate(dirs):
                    nb = ((cy + dy) % M) * M + (cx + dx) % M
                    allowed = (cur @ compat[d]) > 0
                    new = wave[nb] & allowed
                    if not new.all() or not wave[nb].all():
                        if (new != wave[nb]).any():
                            if not new.any():
                                ok = False; break
                            wave[nb] = new
                            stack.append(nb)
            if not ok:
                break
        if ok:
            sel = wave.argmax(1)
            return arr[sel, 0, 0].reshape(M, M), t
    sel = wave.argmax(1)
    return arr[sel, 0, 0].reshape(M, M), -1
