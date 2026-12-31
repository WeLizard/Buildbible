"""Escherization: a hand-drawn closed outline -> the nearest shape that tiles the plane (Kaplan & Salesin, 2000,
simplified to the seven Heesch types of geom.escher).

The outline is split into 4 or 6 edges at chosen vertices. The vertices are moved to the nearest admissible
polygon of the type (a rectangle, a square, a stretched or a regular hexagon). Each drawn edge is carried onto its
edge of that polygon, and edges tied by the symmetry (a translate, a turn about a vertex, a glide, a half-turn about
the edge middle) are averaged: what is cut from one side appears on its partner, as Escher did by hand. Vertices are
searched over the outline; the type with the least deviation from the drawing wins unless one is asked for."""
from functools import lru_cache
import numpy as np

from . import geom

S3 = np.sqrt(3.0)
HEX = np.array([[np.cos(np.radians(90 + 60 * k)), np.sin(np.radians(90 + 60 * k))] for k in range(6)])
SQ = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]) - 0.5
TYPES = ("p1", "p1h", "pm", "pg", "p2", "p4", "p3")
K = {"p1": 4, "p1h": 6, "pm": 4, "pg": 4, "p2": 4, "p4": 4, "p3": 6}
M = 180                 # outline samples
E = 36                  # samples per edge


def _area(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum())


def _resample_closed(P, n):
    Q = np.vstack([P, P[:1]])
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
    t = np.linspace(0, d[-1], n, endpoint=False)
    return np.c_[np.interp(t, d, Q[:, 0]), np.interp(t, d, Q[:, 1])]


def _resample_open(P, n):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    if d[-1] < 1e-12:
        return np.repeat(P[:1], n + 1, 0)
    t = np.linspace(0, d[-1], n + 1)
    return np.c_[np.interp(t, d, P[:, 0]), np.interp(t, d, P[:, 1])]


def _arc(C, i, j):
    if j <= i:
        j += len(C)
    return C[np.arange(i, j + 1) % len(C)]


def _sim(P, a0, a1, b0, b1):
    """The similarity taking a0 -> b0 and a1 -> b1, applied to P."""
    za = complex(*(a1 - a0)); zb = complex(*(b1 - b0))
    r = zb / za if abs(za) > 1e-12 else 1.0
    w = ((P[:, 0] - a0[0]) + 1j * (P[:, 1] - a0[1])) * r
    return np.c_[w.real + b0[0], w.imag + b0[1]]


def _rot(P, c, deg):
    a = np.radians(deg); R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return (P - c) @ R.T + c


def _verts(kind, Vd):
    """Nearest admissible vertices of the type (least squares), keeping the lattice axis-aligned."""
    c = Vd.mean(0); D = Vd - c
    T = SQ if K[kind] == 4 else HEX
    sx = float((D[:, 0] * T[:, 0]).sum() / (T[:, 0] ** 2).sum())
    sy = float((D[:, 1] * T[:, 1]).sum() / (T[:, 1] ** 2).sum())
    if kind in ("p4", "p3"):
        sx = sy = (sx + sy) / 2
    if sx <= 1e-9 or sy <= 1e-9:
        return None
    return c + T * [sx, sy]


def _constrain(kind, V, Ed):
    """Edges that satisfy the type, as close as possible to the drawn edges Ed (already on the admissible
    polygon V). Edge i runs V[i] -> V[i+1]."""
    avg = lambda *xs: sum(xs) / len(xs)
    if kind == "p1h":
        F = list(Ed)
        for i in range(3):
            t = V[(i + 4) % 6] - V[i]
            F[i] = avg(Ed[i], Ed[i + 3][::-1] - t)
            F[i + 3] = (F[i] + t)[::-1]
        return F
    if kind == "p3":
        e0 = avg(Ed[0], _rot(Ed[5][::-1], V[0], -120))
        e2 = avg(Ed[2], _rot(Ed[1][::-1], V[2], -120))
        e4 = avg(Ed[4], _rot(Ed[3][::-1], V[4], -120))
        return [e0, _rot(e2, V[2], 120)[::-1], e2, _rot(e4, V[4], 120)[::-1], e4, _rot(e0, V[0], 120)[::-1]]
    A, B, C, D = V
    tDA = D - A; tAB = B - A
    if kind == "p1":
        ab = avg(Ed[0], Ed[2][::-1] - tDA)
        bc = avg(Ed[1], Ed[3][::-1] + tAB)
        return [ab, bc, (ab + tDA)[::-1], (bc - tAB)[::-1]]
    if kind == "pm":
        ab = avg(Ed[0], Ed[2][::-1] - tDA)
        return [ab, np.linspace(B, C, E + 1), (ab + tDA)[::-1], np.linspace(D, A, E + 1)]
    if kind == "pg":
        w = B[0] - A[0]; cy2 = A[1] + D[1]
        ab = avg(Ed[0], Ed[2][::-1] - tDA)
        bc = avg(Ed[1], np.c_[Ed[3][:, 0] + w, cy2 - Ed[3][:, 1]])
        return [ab, bc, (ab + tDA)[::-1], np.c_[bc[:, 0] - w, cy2 - bc[:, 1]]]
    if kind == "p2":
        F = []
        for i in range(4):
            mid = (V[i] + V[(i + 1) % 4]) / 2
            F.append(avg(Ed[i], (2 * mid - Ed[i])[::-1]))
        return F
    if kind == "p4":
        ab = avg(Ed[0], _rot(Ed[3][::-1], A, -90))
        bc = avg(Ed[1], _rot(Ed[2], C, 90)[::-1])
        return [ab, bc, _rot(bc[::-1], C, -90), _rot(ab, A, 90)[::-1]]
    raise ValueError(kind)


def _fit(kind, C, idx):
    k = len(idx); Vd = C[idx]
    V = _verts(kind, Vd)
    if V is None:
        return None
    arcs = [_resample_open(_arc(C, idx[i], idx[(i + 1) % k]), E) for i in range(k)]
    Ed = [_sim(arcs[i], Vd[i], Vd[(i + 1) % k], V[i], V[(i + 1) % k]) for i in range(k)]
    F = _constrain(kind, V, Ed)
    err = sum(float(((F[i] - arcs[i]) ** 2).sum(1).mean()) for i in range(k)) / k
    return err, V, F, arcs


def _ordered(idx, n, gap=4):
    k = len(idx)
    gaps = [(idx[(i + 1) % k] - idx[i]) % n for i in range(k)]
    return sum(gaps) == n and min(gaps) >= gap


def _search(kind, C):
    k = K[kind]
    cand = []
    for s in range(0, M, 3):
        idx = [(s + int(round(i * M / k))) % M for i in range(k)]
        r = _fit(kind, C, idx)
        if r:
            cand.append((r[0], idx))
    cand.sort(key=lambda z: z[0])
    best = None
    for e, idx in cand[:3]:
        idx = list(idx)
        for step in (12, 6, 3, 1):
            for _ in range(6):
                moved = False
                for v in range(k):
                    for d in (-step, step):
                        j = idx.copy(); j[v] = (j[v] + d) % M
                        if not _ordered(j, M):
                            continue
                        r = _fit(kind, C, j)
                        if r and r[0] < e - 1e-12:
                            e, idx, moved = r[0], j, True
                if not moved:
                    break
        if best is None or e < best[0]:
            best = (e, idx)
    return best


def _faces(kind, V, tile):
    """Base faces, classes and lattice vectors of one cell."""
    A, B = V[0], V[1]
    if kind == "p1":
        return [tile], [1], B - A, V[3] - A
    if kind == "p1h":
        return [tile], [1], V[5] - V[1], V[0] - V[2]
    if kind == "pm":
        w = B[0] - A[0]
        return [tile, tile * [-1, 1] + [2 * B[0], 0]], [1, 2], np.array([2 * w, 0.0]), V[3] - A
    if kind == "pg":
        w = B[0] - A[0]
        return [tile, np.c_[tile[:, 0] + w, A[1] + V[3][1] - tile[:, 1]]], [1, 2], np.array([2 * w, 0.0]), V[3] - A
    if kind == "p2":
        mid = (A + B) / 2
        return [tile, 2 * mid - tile], [1, 2], V[2] - A, B - V[3]
    if kind == "p4":
        s = B[0] - A[0]
        return [_rot(tile, A, 90 * k) for k in range(4)], [1, 2, 3, 4], np.array([2 * s, 0.0]), np.array([0.0, 2 * s])
    if kind == "p3":
        s = float(np.linalg.norm(V[1] - V[0]))
        return [_rot(tile, V[0], 120 * k) for k in range(3)], [1, 2, 3], np.array([1.5 * S3 * s, 1.5 * s]), np.array([0.0, 3 * s])
    raise ValueError(kind)


@lru_cache(maxsize=16)
def fit(outline, kind="auto"):
    """outline: tuple of (x, y). Returns a dict: kind, err (% of the outline size), per-type errors, the drawn and
    the fitted outline (same coordinates as the drawing, point to point), and the normalised lattice and faces."""
    P = np.asarray(outline, float)
    if len(P) > 3 and np.allclose(P[0], P[-1]):
        P = P[:-1]
    if len(P) < 8:
        return None
    C = _resample_closed(P, M)
    if _area(C) < 0:
        C = C[::-1]
    size2 = abs(_area(C))
    if size2 < 1e-9:
        return None
    kinds = TYPES if kind not in TYPES else (kind,)
    per, best = {}, None
    for kd in kinds:
        r = _search(kd, C)
        if r is None:
            continue
        per[kd] = round(100 * np.sqrt(r[0] / size2), 1)
        if best is None or r[0] < best[0]:
            best = (r[0], kd, r[1])
    if best is None:
        return None
    err, kd, idx = best
    _, V, F, arcs = _fit(kd, C, idx)
    tile = np.vstack([f[:-1] for f in F])
    drawn = np.vstack([a[:-1] for a in arcs])
    faces, cls, a, b = _faces(kd, V, tile)
    o = V[0]; unit = float(np.linalg.norm(a))                    # normalise: vertex 0 at the origin, |a| = 1
    norm = lambda Q: (np.asarray(Q, float) - o) / unit
    return {"kind": kd, "err": round(100 * np.sqrt(err / size2), 1), "per": per,
            "drawn": np.round(drawn, 4).tolist(), "fitted": np.round(tile, 4).tolist(),
            "a": tuple(norm(a + o)), "b": tuple(norm(b + o)), "faces": [norm(f) for f in faces], "cls": cls}


@lru_cache(maxsize=8)
def cell(outline, kind, res):
    f = fit(outline, kind)
    return geom.build_cell(np.asarray(f["a"]), np.asarray(f["b"]), f["faces"], f["cls"], res)
