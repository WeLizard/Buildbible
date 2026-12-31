"""Geometry of periodic tilings for TileForge mosaics.

* Archimedean (uniform) tilings by regular polygons. A tiling is given by its lattice and a few regular "seed"
  polygons; their vertices modulo the lattice are all tiling vertices. A Delaunay triangulation of the vertices is
  merged across every edge longer than the unit edge, which gives back the faces exactly.
* Laves tilings are their duals: the centres of the faces around every vertex.
* Hankin's "polygons in contact" turns any of them into an Islamic star pattern: two rays from every edge
  (contact angle theta, optional offset delta) meet the rays of the neighbouring edges.
* De Bruijn's multigrid (k families of parallel lines) gives rhombic quasicrystal-like tilings (k=5 Penrose
  rhombs, 8 Ammann-Beenker-like, 7, 9, 12 ...). The line normals are integer vectors, so the grid and its dual
  repeat exactly over the tile: a periodic approximant with a tiny affine distortion.

Every tiling is used through a rectangular supercell W x H (two axis-aligned lattice vectors); the tile holds
N x M supercells, chosen so the stretch to a square stays small.
"""
from functools import lru_cache
import numpy as np
from scipy.spatial import Delaunay

S3 = np.sqrt(3.0)


def circ(n):
    return 1.0 / (2.0 * np.sin(np.pi / n))


def reg(c, n, rot):
    a = np.radians(rot) + 2 * np.pi * np.arange(n) / n
    r = circ(n)
    return np.c_[c[0] + r * np.cos(a), c[1] + r * np.sin(a)]


def _hexlat(d):
    return (d, 0.0), (d / 2.0, d * S3 / 2.0)


_L = 2 * np.cos(np.radians(15))
TILINGS = {
    "4.4.4.4": {"title": "4.4.4.4 — квадраты", "lat": ((1, 0), (0, 1)), "seeds": [((0.5, 0.5), 4, 45)]},
    "3.3.3.3.3.3": {"title": "3⁶ — треугольники", "lat": ((1, 0), (0.5, S3 / 2)), "seeds": [((0.5, S3 / 6), 3, 90)]},
    "6.6.6": {"title": "6.6.6 — соты", "lat": ((S3, 0), (S3 / 2, 1.5)), "seeds": [((0, 0), 6, 90)]},
    "3.6.3.6": {"title": "3.6.3.6 — тригексагональная", "lat": _hexlat(2.0), "seeds": [((0, 0), 6, 0)]},
    "4.8.8": {"title": "4.8.8 — восьмиугольник и квадрат", "lat": ((1 + np.sqrt(2), 0), (0, 1 + np.sqrt(2))), "seeds": [((0, 0), 8, 22.5)]},
    "3.12.12": {"title": "3.12.12 — двенадцатиугольник и треугольник", "lat": _hexlat(2 + S3), "seeds": [((0, 0), 12, 15)]},
    "4.6.12": {"title": "4.6.12 — двенадцать, шесть, четыре", "lat": _hexlat(3 + S3), "seeds": [((0, 0), 12, 15)]},
    "3.4.6.4": {"title": "3.4.6.4 — ромботригексагональная", "lat": _hexlat(1 + S3), "seeds": [((0, 0), 6, 30)]},
    "3.3.3.4.4": {"title": "3.3.3.4.4 — квадраты и треугольники рядами", "lat": ((1, 0), (0.5, 1 + S3 / 2)), "seeds": [((0.5, 0.5), 4, 45)]},
    "3.3.4.3.4": {"title": "3.3.4.3.4 — плосконосая квадратная", "lat": ((_L, 0), (0, _L)), "seeds": [((0, 0), 4, 60), ((_L / 2, _L / 2), 4, 30)]},
    "3.3.3.3.6": {"title": "3⁴.6 — плосконосая шестиугольная", "lat": ((2.5, S3 / 2), (0.5, 1.5 * S3)), "seeds": [((0, 0), 6, 0)]},
}
DUAL_TITLES = {
    "4.4.4.4": "квадраты", "3.3.3.3.3.3": "соты", "6.6.6": "треугольники", "3.6.3.6": "ромбы «кубики»",
    "4.8.8": "тетракис-квадратная", "3.12.12": "триакис-треугольная", "4.6.12": "кисромбилле",
    "3.4.6.4": "дельтоиды", "3.3.3.4.4": "призматическая пятиугольная", "3.3.4.3.4": "каирская пятиугольная",
    "3.3.3.3.6": "цветочная пятиугольная",
}


def _rect_cell(a, b):
    """Smallest axis-aligned lattice vectors (W, 0) and (0, H)."""
    best_w = best_h = None
    for i in range(-12, 13):
        for j in range(-12, 13):
            v = i * a + j * b
            if abs(v[1]) < 1e-7 and v[0] > 1e-7 and (best_w is None or v[0] < best_w - 1e-9):
                best_w = v[0]
            if abs(v[0]) < 1e-7 and v[1] > 1e-7 and (best_h is None or v[1] < best_h - 1e-9):
                best_h = v[1]
    return float(best_w), float(best_h)


def _loop(edges):
    nxt = {u: v for u, v in edges}
    start = edges[0][0]
    out = [start]
    cur = nxt[start]
    for _ in range(len(edges) + 1):
        if cur == start:
            return out
        out.append(cur)
        cur = nxt.get(cur)
        if cur is None:
            return None
    return None


@lru_cache(maxsize=32)
def archimedean(name):
    """Faces of one lattice cell (each face once) and the lattice. Face = (k,2) CCW vertex array."""
    t = TILINGS[name]
    a = np.array(t["lat"][0], float); b = np.array(t["lat"][1], float)
    B = np.c_[a, b]; Binv = np.linalg.inv(B)
    verts = np.vstack([reg(c, n, rot) for c, n, rot in t["seeds"]])
    f = (Binv @ verts.T).T
    f = np.round(f - np.floor(f + 1e-9), 9) % 1.0
    uniq = []
    for q in f:
        if not any(np.allclose((q - u + 0.5) % 1.0 - 0.5, 0, atol=1e-6) for u in uniq):
            uniq.append(q)
    base = (B @ np.array(uniq).T).T
    R = 3
    pts = np.vstack([base + i * a + j * b for i in range(-R, R + 1) for j in range(-R, R + 1)])
    tri = Delaunay(pts)
    simp = tri.simplices.copy()
    # orient triangles CCW
    p0, p1, p2 = pts[simp[:, 0]], pts[simp[:, 1]], pts[simp[:, 2]]
    cw = ((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1]) - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0])) < 0
    simp[cw] = simp[cw][:, [0, 2, 1]]
    parent = list(range(len(simp)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    emap = {}
    for ti, s in enumerate(simp):
        for e in ((s[0], s[1]), (s[1], s[2]), (s[2], s[0])):
            emap.setdefault((min(e), max(e)), []).append(ti)
    for (p, q), ts in emap.items():
        if len(ts) == 2 and abs(np.linalg.norm(pts[p] - pts[q]) - 1.0) > 1e-4:
            ra, rb = find(ts[0]), find(ts[1])
            if ra != rb:
                parent[ra] = rb
    groups = {}
    for ti in range(len(simp)):
        groups.setdefault(find(ti), []).append(ti)
    faces = []
    for ts in groups.values():
        de = set()
        for ti in ts:
            s = simp[ti]
            de |= {(s[0], s[1]), (s[1], s[2]), (s[2], s[0])}
        bnd = [(u, v) for u, v in de if (v, u) not in de]
        if not bnd or any(abs(np.linalg.norm(pts[u] - pts[v]) - 1.0) > 1e-4 for u, v in bnd):
            continue
        lp = _loop(bnd)
        if lp is None:
            continue
        P = pts[lp]
        c = P.mean(0)
        fc = Binv @ c
        if np.all(np.floor(fc + 1e-9) == 0):
            faces.append(P)
    area = abs(np.linalg.det(B))
    got = sum(_area(P) for P in faces)
    if abs(got - area) > 1e-6 * max(area, 1):
        raise ValueError(f"{name}: faces cover {got:.4f} of {area:.4f}")
    return {"a": a, "b": b, "faces": faces, "verts": base}


def _area(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _around(faces, a, b, R=2):
    return [P + i * a + j * b for P in faces for i in range(-R, R + 1) for j in range(-R, R + 1)]


@lru_cache(maxsize=32)
def laves(name):
    """Dual of an Archimedean tiling: one face per vertex, through the centres of the faces around it."""
    t = archimedean(name)
    a, b = t["a"], t["b"]
    ext = _around(t["faces"], a, b)
    cents = np.array([P.mean(0) for P in ext])
    faces = []
    for v in t["verts"]:
        ring = [cents[i] for i, P in enumerate(ext) if np.min(np.linalg.norm(P - v, axis=1)) < 1e-6]
        ring = np.array(ring)
        ang = np.arctan2(ring[:, 1] - v[1], ring[:, 0] - v[0])
        faces.append(ring[np.argsort(ang)])
    return {"a": a, "b": b, "faces": faces, "verts": None}


def hankin(faces, theta_deg, delta):
    """Star-pattern segments from polygons in contact (Hankin / Kaplan 2005)."""
    th = np.radians(theta_deg)
    segs = []
    for P in faces:
        k = len(P)
        V = P; Vn = np.roll(P, -1, 0)
        t = Vn - V
        L = np.linalg.norm(t, axis=1)[:, None]
        t = t / L
        nrm = np.c_[-t[:, 1], t[:, 0]]                       # inward for CCW
        mid = (V + Vn) / 2
        dl = delta * L[:, 0] / 2
        for i in range(k):
            j = (i + 1) % k
            A = mid[i] + dl[i] * t[i]                         # contact point of edge i near the corner V[j]
            d1 = np.cos(th) * t[i] + np.sin(th) * nrm[i]
            Bp = mid[j] - dl[j] * t[j]                        # contact point of edge j near the same corner
            d2 = -np.cos(th) * t[j] + np.sin(th) * nrm[j]
            M = np.c_[d1, -d2]
            if abs(np.linalg.det(M)) < 1e-9:
                continue
            s, r = np.linalg.solve(M, Bp - A)
            if s <= 1e-9 or r <= 1e-9:
                continue
            X = A + s * d1
            segs.append((tuple(A), tuple(X)))
            segs.append((tuple(Bp), tuple(X)))
    return segs


def fit_cells(W, H, target):
    """N supercells across and M down for a square tile, near `target` across, with the least stretch."""
    best = None
    lo = max(1, int(np.floor(target * 0.7))); hi = max(lo, int(np.ceil(target * 1.35)))
    for N in range(lo, hi + 1):
        M = max(1, int(round(N * W / H)))
        dist = abs(N * W / (M * H) - 1)
        score = dist + 0.004 * abs(N - target)
        if best is None or score < best[0]:
            best = (score, N, M, dist)
    return best[1], best[2], best[3]


def _classes(faces, mode):
    """Piece class 1..4 per face: by shape (sides and area) or by shape and orientation."""
    keys = []
    for P in faces:
        k = len(P)
        key = (k, round(_area(P), 3))
        if mode == "orient":
            e = np.roll(P, -1, 0) - P
            ang = tuple(sorted(int(round(np.degrees(np.arctan2(y, x)))) % 360 for x, y in e))
            key = key + (ang,)
        keys.append(key)
    total = {}
    for key, P in zip(keys, faces):
        total[key] = total.get(key, 0) + _area(P)
    order = sorted(total, key=lambda q: -total[q])
    idx = {q: min(i + 1, 4) for i, q in enumerate(order)}
    return np.array([idx[q] for q in keys], np.int8)


def build_cell(a, b, base_faces, base_cls, res, kind="faces", theta=67.5, delta=0.0, cls_mode=None):
    """Rectangular supercell from base faces of one lattice cell: every translate touching the cell, its centre,
    class, axis, extent, and the label raster (or star lines). base_cls: per base face, or None to classify by
    shape (cls_mode)."""
    a = np.asarray(a, float); b = np.asarray(b, float)
    W, H = _rect_cell(a, b)
    Binv = np.linalg.inv(np.c_[a, b])
    corners = np.array([[0, 0], [W, 0], [0, H], [W, H]])
    fc = (Binv @ corners.T).T
    lo = np.floor(fc.min(0)) - 2; hi = np.ceil(fc.max(0)) + 2
    faces, src = [], []
    for fi, P in enumerate(base_faces):
        for i in range(int(lo[0]), int(hi[0]) + 1):
            for j in range(int(lo[1]), int(hi[1]) + 1):
                Q = P + i * a + j * b
                mn, mx = Q.min(0), Q.max(0)
                if mx[0] < -1e-9 or mn[0] > W + 1e-9 or mx[1] < -1e-9 or mn[1] > H + 1e-9:
                    continue
                faces.append(Q); src.append(fi)
    if base_cls is None:
        cls = _classes(faces, cls_mode or "shape")
    else:
        cls = np.asarray(base_cls, np.int8)[np.array(src)]
    cent = np.array([P.mean(0) for P in faces])
    axis = []
    ext = []
    for P in faces:
        e = np.roll(P, -1, 0) - P
        L = np.linalg.norm(e, axis=1)
        i = int(np.argmax(L + 1e-6 * np.arange(len(L))))
        axis.append(np.arctan2(e[i, 1], e[i, 0]))
        ext.append(np.max(np.linalg.norm(P - P.mean(0), axis=1)))
    out = {"W": W, "H": H, "cent": cent, "cls": cls, "axis": np.array(axis), "ext": np.array(ext), "faces": faces}
    if kind.startswith("stars"):
        segs = hankin(faces, theta, delta)
        lab, mask, RW, RH = _raster(faces, W, H, res, segs)
        out["lines"] = mask
    else:
        lab, _, RW, RH = _raster(faces, W, H, res, None)
    out["labels"] = lab
    return out


@lru_cache(maxsize=24)
def supercell(name, kind, theta, delta, cls_mode, res):
    """Archimedean / Laves tiling or Hankin stars on it, as a rectangular supercell (see build_cell).
    kind: faces | dual | stars | stars_dual."""
    t = laves(name) if kind in ("dual", "stars_dual") else archimedean(name)
    return build_cell(t["a"], t["b"], t["faces"], None, res, kind, theta, delta, cls_mode)


# ---- Escher: isohedral tilings with curved edges (Heesch types) -------------------------------------------------

ESCHER = {
    "p1": "Сдвиги, квадрат (TTTT, p1)",
    "p1h": "Сдвиги, шестиугольник (TTTTTT, p1)",
    "pm": "Зеркала (TDTD, pm)",
    "pg": "Скользящее отражение (TGTG, pg) — «всадники»",
    "p2": "Полуоборот вокруг середин кромок (CCCC, p2)",
    "p4": "Повороты на 90° (C4C4C4C4, p4)",
    "p3": "Повороты на 120° (C3C3C3C3C3C3, p3) — «ящерицы»",
}
ESCHER_FREE = {"p1": 2, "p1h": 3, "pm": 1, "pg": 2, "p2": 4, "p4": 2, "p3": 3}


def _curve(P, Q, c, central=False, m=48):
    """Edge P->Q bent by three harmonics (fractions of the edge length). central: S-shaped, point symmetric about
    the midpoint (needed for half-turn edges)."""
    t = np.linspace(0.0, 1.0, m + 1)
    d = np.asarray(Q, float) - np.asarray(P, float)
    L = np.linalg.norm(d); tt = d / L; nn = np.array([-tt[1], tt[0]])
    k = (2, 4, 6) if central else (1, 2, 3)
    f = sum(ci * np.sin(ki * np.pi * t) for ci, ki in zip(c, k))
    return np.asarray(P, float) + t[:, None] * d + (f * L)[:, None] * nn


def _rot(pts, c, deg):
    a = np.radians(deg); R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return (pts - c) @ R.T + c


def _join(*edges):
    return np.vstack([e[:-1] for e in edges])


@lru_cache(maxsize=24)
def escher(kind, coef):
    """Base faces (one lattice cell) of an Escher-type tiling. coef: flat tuple, 3 per free edge."""
    C = [coef[i:i + 3] for i in range(0, len(coef), 3)]
    A, B, Cc, D = np.array([0.0, 0]), np.array([1.0, 0]), np.array([1.0, 1]), np.array([0.0, 1])
    hexv = np.array([[np.cos(np.radians(90 + 60 * k)), np.sin(np.radians(90 + 60 * k))] for k in range(6)])
    if kind == "p1":
        ab = _curve(A, B, C[0]); bc = _curve(B, Cc, C[1])
        tile = _join(ab, bc, (ab + [0, 1])[::-1], (bc - [1, 0])[::-1])
        return (1, 0), (0, 1), [tile], [1]
    if kind == "p1h":
        V = hexv
        e = [_curve(V[i], V[i + 1], C[i]) for i in range(3)]
        e += [(e[i] + (V[(i + 4) % 6] - V[i]))[::-1] for i in range(3)]
        return (S3, 0), (S3 / 2, 1.5), [_join(*e)], [1]
    if kind == "pm":
        ab = _curve(A, B, C[0])
        tile = _join(ab, np.array([B, Cc]), (ab + [0, 1])[::-1], np.array([D, A]))
        mirror = tile * [-1, 1] + [2, 0]
        return (2, 0), (0, 1), [tile, mirror], [1, 2]
    if kind == "pg":
        ab = _curve(A, B, C[0]); bc = _curve(B, Cc, C[1])
        da = bc * [1, -1] + [-1, 1]                     # g^-1(x, y) = (x - 1, 1 - y): runs D -> A
        tile = _join(ab, bc, (ab + [0, 1])[::-1], da)
        glide = tile * [1, -1] + [1, 1]                 # g(x, y) = (x + 1, 1 - y)
        return (2, 0), (0, 1), [tile, glide], [1, 2]
    if kind == "p2":
        e = [_curve(A, B, C[0], True), _curve(B, Cc, C[1], True), _curve(Cc, D, C[2], True), _curve(D, A, C[3], True)]
        tile = _join(*e)
        return (1, 1), (1, -1), [tile, _rot(tile, np.array([0.5, 0.0]), 180)], [1, 2]
    if kind == "p4":
        ab = _curve(A, B, C[0]); bc = _curve(B, Cc, C[1])
        da = _rot(ab, A, 90)[::-1]                      # AD = rot90 about A of AB
        cd = _rot(bc[::-1], Cc, -90)                    # CD = rot-90 about C of CB
        tile = _join(ab, bc, cd, da)
        return (2, 0), (0, 2), [_rot(tile, A, 90 * k) for k in range(4)], [1, 2, 3, 4]
    if kind == "p3":
        V = hexv
        e0 = _curve(V[0], V[1], C[0]); e2 = _curve(V[2], V[3], C[1]); e4 = _curve(V[4], V[5], C[2])
        e5 = _rot(e0, V[0], 120)[::-1]; e1 = _rot(e2, V[2], 120)[::-1]; e3 = _rot(e4, V[4], 120)[::-1]
        tile = _join(e0, e1, e2, e3, e4, e5)
        return (1.5 * S3, 1.5), (0, 3), [_rot(tile, V[0], 120 * k) for k in range(3)], [1, 2, 3]
    raise ValueError(kind)


@lru_cache(maxsize=16)
def escher_cell(kind, coef, res):
    a, b, faces, cls = escher(kind, coef)
    return build_cell(a, b, faces, cls, res)


def _raster(faces, W, H, res, segs):
    from .periodic import raster_polys
    line_px = max(2.0, res / 600.0)
    # the face list already holds every translate touching the cell, so polygons are not wrapped: a wrapped copy
    # would carry the centre of the wrong translate and cut pieces along the cell border
    return raster_polys(faces, W, H, res, segs, line_px, wrap=False)


# ---- de Bruijn multigrid ----------------------------------------------------------------------------------------

@lru_cache(maxsize=16)
def multigrid(k, R, seed, penrose, res):
    """Rhombs of the dual of a k-grid with integer normals ~R*(cos, sin)(pi*l/k); one period = the tile.
    Returns label raster of the tile, rhomb centres (tile units), classes, axis, info."""
    th = np.pi * np.arange(k) / k
    e = np.c_[np.cos(th), np.sin(th)]
    best = None
    # integer normals near R*(cos, sin): pick the scale with the least distortion of the period to a square
    for Rr in np.arange(max(1.0, R * 0.8), R * 1.25 + 0.01, 0.125):
        nv_ = np.round(Rr * e).astype(np.int64)
        dets = [nv_[i, 0] * nv_[j, 1] - nv_[i, 1] * nv_[j, 0] for i in range(k) for j in range(i + 1, k)]
        if not all(d > 0 for d in dets):
            continue
        p1 = (nv_[:, 0:1] * e).sum(0); p2 = (nv_[:, 1:2] * e).sum(0)
        sx, sy = np.linalg.norm(p1), np.linalg.norm(p2)
        dist = abs(sx / sy - 1) + abs(p1 @ p2) / (sx * sy) + 0.002 * abs(Rr - R)
        if best is None or dist < best[0]:
            best = (dist, Rr, nv_)
    if best is None:
        raise ValueError("слишком редкая сетка для такой симметрии — увеличь плотность")
    _, Rr, nv = best
    rng = np.random.default_rng(int(seed))
    gam = rng.random(k) * 0.98 + 0.01
    if penrose:
        gam = gam - gam.mean()                              # sum of offsets = 0: the Penrose condition (k = 5)
        gam += 1e-4 * (np.arange(k) - (k - 1) / 2) ** 2     # break the exact singular grid, keep the sum ~0
    P1 = (nv[:, 0:1] * e).sum(0); P2 = (nv[:, 1:2] * e).sum(0)
    Mt = np.c_[P1, P2]; Minv = np.linalg.inv(Mt)
    polys, cls, axis = [], [], []
    for j in range(k):
        for l in range(j + 1, k):
            A = np.array([nv[j], nv[l]], np.float64)
            def rng_m(nn, g):
                lo = min(0, nn[0]) + min(0, nn[1]) + g; hi = max(0, nn[0]) + max(0, nn[1]) + g
                return np.arange(int(np.floor(lo)) - 1, int(np.ceil(hi)) + 2)
            mj, ml = np.meshgrid(rng_m(nv[j], gam[j]), rng_m(nv[l], gam[l]), indexing="ij")
            rhs = np.stack([mj.ravel() - gam[j], ml.ravel() - gam[l]], 0)
            x = np.linalg.solve(A, rhs).T
            ok = (x[:, 0] >= 0) & (x[:, 0] < 1) & (x[:, 1] >= 0) & (x[:, 1] < 1)
            x = x[ok]; mjv = mj.ravel()[ok]; mlv = ml.ravel()[ok]
            K = np.ceil(x @ nv.T + gam[None, :])
            K[:, j] = mjv; K[:, l] = mlv
            y0 = K @ e
            quad = np.stack([y0, y0 + e[j], y0 + e[j] + e[l], y0 + e[l]], 1)       # (m, 4, 2) in tiling space
            q = quad @ Minv.T                                                       # tile units
            c = q.mean(1)
            q = q - np.floor(c)[:, None, :]
            polys.extend(list(q))
            d = np.degrees(th[l] - th[j]); acute = min(d, 180 - d)
            cls.extend([round(acute, 3)] * len(q))
            ang = np.arctan2(*(np.array([e[j] + e[l]]) @ Minv.T)[0][::-1])
            axis.extend([ang] * len(q))
    uniq = sorted(set(cls), reverse=True)
    cmap = {a_: min(i + 1, 4) for i, a_ in enumerate(uniq)}
    cls = np.array([cmap[a_] for a_ in cls], np.int8)
    from .periodic import raster_polys
    lab, _, _, _ = raster_polys(polys, 1.0, 1.0, res)
    # affine distortion of the period to the square tile
    sx, sy = np.linalg.norm(P1), np.linalg.norm(P2)
    skew = abs(np.degrees(np.arccos(np.clip(P1 @ P2 / (sx * sy), -1, 1))) - 90)
    info = f"{len(polys)} ромбов, искажение {abs(sx / sy - 1) * 100:.1f} % и {skew:.1f}°"
    cent = np.array([p.mean(0) for p in polys])
    return {"labels": lab, "cent": cent, "cls": cls, "axis": np.array(axis), "info": info, "unit": 1.0 / (Rr * k / 2)}
