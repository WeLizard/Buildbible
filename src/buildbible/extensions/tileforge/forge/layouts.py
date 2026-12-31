"""Layouts: exact periodic partitions of the tile into pieces (tiles, boards, bricks, stones).

Every layout takes texture coordinates u, v in [0, 1) (float arrays, possibly domain-warped) and the parameter dict
p (with p["_n"] = texture size in px) and returns
    pid    int64 piece id, equal for all pixels of one piece, derived from the piece centre modulo the tile,
           so a piece cut by the tile edge has the same id on both sides;
    region int8 piece class (1 = main, 2 = insert / second board direction);
    along  distance along the piece from its start, px (wood grain runs along it); across likewise.
Ids come from centres modulo 1, so every layout tiles by construction as long as its period divides the tile;
parameters that could break that (odd row count with a half shift) are snapped.

PARAMS describes every control: (key, label, min, max, step, default[, {"show": {...}}]) is a slider,
(key, label, {value: title}, default[, {"show": ...}]) a list, (key, label, bool) a checkbox. "show" hides the
control unless other layout values match.

Mosaic layouts (voronoi, tiling, quasi, truchet) are in the second half of the file; their geometry lives in
geom.py and mosaic.py. They read the recipe picture through p["_pic"] and may leave a note in p["_info"].
"""
import numpy as np

from . import core, fields, geom, mosaic, periodic, wfc as wfc_mod

PARAMS = {
    "grid": [
        ("cols", "Плиток по ширине", 1, 48, 1, 8),
        ("rows", "Рядов по высоте", 1, 48, 1, 8),
        ("row_offset", "Сдвиг каждого второго ряда (перевязка)", 0, 0.9, 0.05, 0.0),
    ],
    "ashlar": [
        ("cols", "Клеток по ширине", 2, 32, 1, 8),
        ("rows", "Клеток по высоте", 2, 32, 1, 8),
        ("big", "Доля больших плит 2×2", 0, 1, 0.05, 0.25),
        ("long", "Доля длинных плит 2×1 / 1×2", 0, 1, 0.05, 0.6),
        ("seed", "Вариант раскладки", 0, 99, 1, 1),
    ],
    "planks": [
        ("boards", "Досок по ширине", 2, 24, 1, 8),
        ("joints_min", "Стыков на доску, от", 1, 6, 1, 1),
        ("joints_max", "Стыков на доску, до", 1, 6, 1, 2),
        ("min_len", "Самая короткая доска (доля тайла)", 0.05, 0.9, 0.01, 0.22),
        ("seed", "Вариант раскладки", 0, 99, 1, 3),
    ],
    "herringbone": [
        ("ratio", "Длина планки в ширинах", 2, 8, 1, 4),
        ("repeats", "Повторов ёлочки на тайл", 1, 8, 1, 2),
        ("angle", "Угол (0 или 45)", 0, 45, 45, 45),
    ],
    "octagon_dot": [
        ("cells", "Восьмиугольников по ширине", 2, 20, 1, 6),
        ("insert", "Размер вставки", 0.04, 0.45, 0.01, 0.19),
    ],
}

TITLES = {"grid": "Сетка / кирпичная перевязка / шахматка", "ashlar": "Плиты разного размера", "planks": "Доски вразбежку",
          "herringbone": "Ёлочка", "octagon_dot": "Восьмиугольник со вставкой"}


def _cid(cx, cy, kind=0):
    q = 1 << 14
    return ((np.round((cx % 1.0) * q).astype(np.int64) % q) * q + (np.round((cy % 1.0) * q).astype(np.int64) % q)) * 4 + kind


def grid(u, v, p):
    cols, rows = int(p["cols"]), int(p["rows"])
    off = float(p.get("row_offset", 0.0))
    if off > 0 and rows % 2:
        rows += 1                                   # a half shift on every second row needs an even row count
    row = np.floor(v * rows)
    sh = (row % 2) * off
    x = u * cols + sh
    col = np.floor(x)
    cx = (col + 0.5 - sh) / cols
    cy = (row + 0.5) / rows
    n = p["_n"]
    # checker: region alternates like a chessboard, so two colours can be assigned per region
    region = (1 + ((col + row) % 2)).astype(np.int8)
    return _cid(cx, cy), region, (v * rows - row) * n / rows, (x - col) * n / cols


def ashlar(u, v, p):
    cols, rows = int(p["cols"]), int(p["rows"])
    rng = np.random.default_rng(int(p.get("seed", 1)))
    big, long_ = float(p.get("big", 0.25)), float(p.get("long", 0.6))
    owner = -np.ones((rows, cols), np.int64)
    pieces = []
    for r in range(rows):
        for c in range(cols):
            if owner[r, c] >= 0:
                continue
            x = rng.random()
            if x < big:
                order = [(2, 2), (2, 1), (1, 2), (1, 1)]
            elif x < big + long_ * (1 - big):
                order = [(2, 1), (1, 2), (1, 1)] if rng.random() < 0.5 else [(1, 2), (2, 1), (1, 1)]
            else:
                order = [(1, 1)]
            for w, h in order:
                w = min(w, cols); h = min(h, rows)
                cells = [((r + dy) % rows, (c + dx) % cols) for dy in range(h) for dx in range(w)]
                if all(owner[y, x2] < 0 for y, x2 in cells):
                    for y, x2 in cells:
                        owner[y, x2] = len(pieces)
                    pieces.append((c + w / 2, r + h / 2))
                    break
    cx = np.array([q[0] / cols for q in pieces]); cy = np.array([q[1] / rows for q in pieces])
    ci = np.floor(u * cols).astype(np.int64) % cols; ri = np.floor(v * rows).astype(np.int64) % rows
    k = owner[ri, ci]
    n = p["_n"]
    return _cid(cx[k], cy[k]), np.ones(u.shape, np.int8), v * n, u * n


def planks(u, v, p):
    nb = int(p["boards"])
    # at least one end joint per board: an endless board would need grain periodic along the whole tile
    jmin = max(1, int(p.get("joints_min", 1))); jmax = max(jmin, int(p.get("joints_max", 2)))
    min_len = float(p.get("min_len", 0.22))
    rng = np.random.default_rng(int(p.get("seed", 3)))
    n = p["_n"]
    col = np.floor(u * nb).astype(np.int64) % nb
    along = np.zeros(u.shape); pid = np.zeros(u.shape, np.int64)
    for b in range(nb):
        k = int(rng.integers(jmin, jmax + 1))
        m = col == b
        vv = v[m]
        best = None
        for _ in range(60):
            j = np.sort(rng.random(k))
            gap = np.diff(np.r_[j, j[0] + 1]).min()
            if best is None or gap > best[0]:
                best = (gap, j)
            if gap >= min(min_len, 0.9 / k):
                break
        j = best[1]
        seg = np.searchsorted(j, vv) % k            # the piece after the last joint wraps to the first
        start = j[(seg - 1) % k]
        length = (j[seg] - start) % 1.0
        length[length == 0] = 1.0
        pid[m] = _cid((b + 0.5) / nb, (start + length / 2) % 1.0)
        along[m] = ((vv - start) % 1.0) * n
    across = (u * nb - np.floor(u * nb)) * n / nb
    return pid, np.ones(u.shape, np.int8), along, across


def herringbone(u, v, p):
    r = int(p.get("ratio", 4)); b = int(p.get("repeats", 2))
    ang = 45 if float(p.get("angle", 45)) >= 22.5 else 0
    c = s = np.sqrt(0.5)
    if ang == 45:
        k = b * r * np.sqrt(2)                      # lattice (1,1),(r,-r) rotated 45 deg is axis aligned: periods sqrt2, r*sqrt2
        qx, qy = u * k, v * k
        px, py = qx * c + qy * s, -qx * s + qy * c
    else:
        k = b * 2 * r                               # (2r, 0) and (0, 2r) are lattice vectors
        px, py = u * k, v * k
    s0 = np.floor((px + py) / 2); t0 = np.floor((px - py) / (2 * r))
    pid = np.full(u.shape, -1, np.int64)
    region = np.ones(u.shape, np.int8)
    along = np.zeros(u.shape); across = np.zeros(u.shape)
    # one horizontal board [0,r)x[0,1) and one vertical [-1,0)x[0,r) per lattice point cover the plane exactly once
    for ds in range(-2, 3):
        for dt in range(-2, 3):
            ox = (s0 + ds) + (t0 + dt) * r
            oy = (s0 + ds) - (t0 + dt) * r
            for kind, (bx, by, w, h) in enumerate(((0, 0, r, 1), (-1, 0, 1, r))):
                x0 = ox + bx; y0 = oy + by
                inside = (px >= x0) & (px < x0 + w) & (py >= y0) & (py < y0 + h) & (pid < 0)
                if not inside.any():
                    continue
                cxp = x0[inside] + w / 2; cyp = y0[inside] + h / 2
                if ang == 45:
                    cu, cv = (cxp * c - cyp * s) / k, (cxp * s + cyp * c) / k
                else:
                    cu, cv = cxp / k, cyp / k
                pid[inside] = _cid(cu, cv, kind)
                region[inside] = 1 + kind
                if kind == 0:
                    along[inside] = px[inside] - x0[inside]; across[inside] = py[inside] - y0[inside]
                else:
                    along[inside] = py[inside] - y0[inside]; across[inside] = px[inside] - x0[inside]
    unit = p["_n"] / k
    return pid, region, along * unit, across * unit


def octagon_dot(u, v, p):
    n = int(p["cells"]); q = float(p.get("insert", 0.19))
    x = u * n; y = v * n
    fx = x - np.floor(x) - 0.5; fy = y - np.floor(y) - 0.5
    oct_ = (np.abs(fx) + np.abs(fy)) <= (1 - q)
    cx = (np.floor(x) + 0.5) / n; cy = (np.floor(y) + 0.5) / n
    ix = np.floor(x + 0.5) / n; iy = np.floor(y + 0.5) / n
    pid = np.where(oct_, _cid(cx, cy, 0), _cid(ix, iy, 1))
    region = np.where(oct_, 1, 2).astype(np.int8)
    unit = p["_n"] / n
    gy = y + 0.5 - np.floor(y + 0.5); gx = x + 0.5 - np.floor(x + 0.5)       # insert-local, centred on the corner
    along = np.where(oct_, fy + 0.5, gy); across = np.where(oct_, fx + 0.5, gx)
    return pid, region, along * unit, across * unit


# ---- mosaics --------------------------------------------------------------------------------------------------

def voronoi(u, v, p):
    """Tesserae / stones / pebbles: generalised Voronoi of seeds (see mosaic.py)."""
    keys = ("count", "dist", "jitter", "lloyd", "shape", "aspect", "aspect_var", "size_var", "orient", "angle",
            "angle_var", "flow_scale", "adapt", "spread", "seed")
    key = [(k, p.get(k)) for k in keys]
    pic = p.get("_pic")
    if pic and (p.get("orient") == "picture" or float(p.get("adapt", 0)) > 0):
        import os
        key += [("_pic", pic), ("_mtime", os.path.getmtime(pic)), ("_prep", tuple(p.get("_prep", ("cover",))))]
    pts, ct, st, stretch, weight, pe = mosaic.seeds(tuple(key))
    n = p["_n"]
    px = np.c_[u.ravel(), v.ravel()]
    k = 16 if (float(p.get("aspect", 1)) > 1.8 or float(p.get("size_var", 0)) > 0.35) else 12
    idx, lx, ly = mosaic.assign(px, pts, ct, st, stretch, weight, pe, k=k)
    idx = idx.reshape(u.shape)
    pid = _cid(pts[idx, 0], pts[idx, 1])
    span = 2.0 / max(int(p.get("count", 24)), 1)
    along = (lx.reshape(u.shape) + span) * n; across = (ly.reshape(u.shape) + span) * n
    p["_info"] = f"{len(pts)} деталей"
    return pid, np.ones(u.shape, np.int8), along, across


def _cell_xy(u, v, W, H, target):
    N, M, dist = geom.fit_cells(W, H, target)
    X = u * N * W; Y = v * M * H
    ci = np.floor(X / W); cj = np.floor(Y / H)
    return X - ci * W, Y - cj * H, ci, cj, N, M, dist


def tiling(u, v, p):
    """Archimedean tilings, their Laves duals and Hankin star patterns on either."""
    name = p.get("tiling", "4.8.8"); kind = p.get("kind", "faces")
    n = p["_n"]
    t0 = geom.supercell(name, "faces", 0, 0, "shape", 256)            # cell size only
    W, H = t0["W"], t0["H"]
    target = float(p.get("cells", 4))
    N, M, dist = geom.fit_cells(W, H, target)
    res = int(np.clip(3 * max(n / N, n / M), 256, 4096))
    res = int(2 ** np.ceil(np.log2(res)))                             # few distinct sizes -> cache hits
    T = geom.supercell(name, kind, float(p.get("theta", 67.5)), float(p.get("delta", 0.0)),
                       p.get("classes", "shape"), res)
    lx, ly, ci, cj, N, M, dist = _cell_xy(u, v, W, H, target)
    p["_info"] = f"{N}×{M} ячеек {W:.2f}×{H:.2f}, растяжение {dist * 100:.1f} %"
    if kind.startswith("stars"):
        half = 0.5 * W * N / n
        line = periodic.lookup_lines(T["lines"], lx, ly, W, H, half)
        lab, k = periodic.periodic_components(np.zeros(u.shape, np.int8), line)
        cu, cv, cnt = periodic.component_centres(lab, k)
        pid = _cid(cu[lab], cv[lab], 1)
        # classes by area: equal pieces of a star pattern share a colour
        la = np.log(cnt.astype(np.float64))
        order = np.argsort(-cnt)
        cls = np.zeros(k, np.int8); groups = []
        for i in order:
            for gi, g in enumerate(groups):
                if abs(la[i] - g) < 0.12:
                    cls[i] = gi; break
            else:
                groups.append(la[i]); cls[i] = len(groups) - 1
        # rank groups by total area
        tot = np.bincount(cls, cnt, minlength=len(groups))
        rank = np.empty(len(groups), np.int8); rank[np.argsort(-tot)] = np.arange(len(groups))
        region = (np.minimum(rank[cls], 3) + 1)[lab].astype(np.int8)
        p["_info"] += f", {k} деталей узора"
        return (pid, region) + _comp_coords(lab, k, u, v, n)
    f = periodic.lookup(T["labels"], lx, ly, W, H)
    cx = T["cent"][f, 0]; cy = T["cent"][f, 1]
    pid = _cid((ci * W + cx) / (N * W), (cj * H + cy) / (M * H))
    region = T["cls"][f]
    a = T["axis"][f]; ext = T["ext"][f]
    dx = lx - cx; dy = ly - cy
    unit = n / (N * W)
    along = (dx * np.cos(a) + dy * np.sin(a) + ext) * unit
    across = (-dx * np.sin(a) + dy * np.cos(a) + ext) * unit
    return pid, region, along, across


def quasi(u, v, p):
    """De Bruijn multigrid: rhombic quasicrystal tilings (Penrose for 5) made periodic over the tile."""
    k = int(p.get("sym", 5)); n = p["_n"]
    res = int(np.clip(2 * n, 512, 4096)); res = int(2 ** np.ceil(np.log2(res)))
    T = geom.multigrid(k, float(p.get("density", 6)), int(p.get("seed", 1)), bool(p.get("penrose", True)) and k == 5, res)
    p["_info"] = T["info"]
    f = periodic.lookup(T["labels"], u, v, 1.0, 1.0)
    cx = T["cent"][f, 0]; cy = T["cent"][f, 1]
    pid = _cid(cx, cy)
    a = T["axis"][f]
    dx = (u - cx + 0.5) % 1 - 0.5; dy = (v - cy + 0.5) % 1 - 0.5
    ext = T["unit"] * 1.5
    along = (dx * np.cos(a) + dy * np.sin(a) + ext) * n
    across = (-dx * np.sin(a) + dy * np.cos(a) + ext) * n
    return pid, T["cls"][f], along, across


def truchet(u, v, p):
    """Truchet tiles: quarter arcs (Smith), diagonals (maze) or two-colour triangles; regions merge across cells."""
    N = max(2, int(p.get("cells", 8)) // 2 * 2)          # even: the two-colouring must survive the wrap
    style = p.get("style", "arcs"); n = p["_n"]
    rng = np.random.default_rng(int(p.get("seed", 1)))
    prob = float(p.get("prob", 0.5))
    X = u * N; Y = v * N
    i = np.floor(X).astype(np.int64) % N; j = np.floor(Y).astype(np.int64) % N
    x = X - np.floor(X); y = Y - np.floor(Y)
    half = 0.75 * N / n                                       # line half width in cell units (~0.75 px)
    par = (i + j) % 2
    if style == "triangles":
        o = rng.integers(0, 4, (N, N))[j, i]
        dark = np.select([o == 0, o == 1, o == 2], [y < x, y < 1 - x, y > x], y > 1 - x)
        cls = dark.astype(np.int8)
        line = None
        if p.get("cell_joints", False):
            line = (np.minimum(x, 1 - x) < half) | (np.minimum(y, 1 - y) < half)
    else:
        o = (rng.random((N, N)) < prob)[j, i]
        if style == "diagonal":
            line = np.where(o, np.abs(x - y), np.abs(x + y - 1)) / np.sqrt(2) < half
            cls = np.zeros(u.shape, np.int8)
        else:
            c1x = np.where(o, 1.0, 0.0); c2x = 1 - c1x
            d1 = np.hypot(x - c1x, y); d2 = np.hypot(x - c2x, y - 1)
            line = (np.abs(d1 - 0.5) < half) | (np.abs(d2 - 0.5) < half)
            corner = (d1 < 0.5) | (d2 < 0.5)
            cpar = np.where(o, 1 - par, par)
            cls = np.where(corner, cpar, 1 - cpar).astype(np.int8)
        if p.get("cell_joints", False):
            line = line | (np.minimum(x, 1 - x) < half) | (np.minimum(y, 1 - y) < half)
    lab, k = periodic.periodic_components(cls, line)
    cu, cv, cnt = periodic.component_centres(lab, k)
    first = np.zeros(k, np.int8)
    first[lab.ravel()] = cls.ravel()
    pid = _cid(cu[lab], cv[lab], 2) + first[lab]
    p["_info"] = f"{k} областей"
    return (pid, (1 + first[lab]).astype(np.int8)) + _comp_coords(lab, k, u, v, n)


# ---- Escher, Wang, WFC, reaction-diffusion, L-systems, kaleidoscope, picture --------------------------------

def _faces_lookup(T, u, v, target, n, tag=0):
    W, H = T["W"], T["H"]
    lx, ly, ci, cj, N, M, dist = _cell_xy(u, v, W, H, target)
    f = periodic.lookup(T["labels"], lx, ly, W, H)
    cx = T["cent"][f, 0]; cy = T["cent"][f, 1]
    pid = _cid((ci * W + cx) / (N * W), (cj * H + cy) / (M * H), tag)
    a = T["axis"][f]; ext = T["ext"][f]
    dx = lx - cx; dy = ly - cy
    unit = n / (N * W)
    along = (dx * np.cos(a) + dy * np.sin(a) + ext) * unit
    across = (-dx * np.sin(a) + dy * np.cos(a) + ext) * unit
    return pid, T["cls"][f], along, across, N, M, dist


def escher(u, v, p):
    """Escher-style isohedral tiling: Heesch types with bent edges (see geom.escher)."""
    kind = p.get("etype", "p3"); n = p["_n"]
    nf = geom.ESCHER_FREE[kind]
    coef = tuple(float(p.get(f"e{i}{c}", 0.0)) for i in range(1, nf + 1) for c in "abc")
    a, b, faces, cls = geom.escher(kind, coef)
    W, H = geom._rect_cell(np.asarray(a, float), np.asarray(b, float))
    N, M, _ = geom.fit_cells(W, H, float(p.get("cells", 4)))
    res = int(2 ** np.ceil(np.log2(np.clip(3 * max(n / N, n / M), 256, 4096))))
    T = geom.escher_cell(kind, coef, res)
    pid, region, along, across, N, M, dist = _faces_lookup(T, u, v, float(p.get("cells", 4)), n, 3)
    p["_info"] = f"{N}×{M} ячеек, растяжение {dist * 100:.1f} %, {len(faces)} фигур(ы) в ячейке"
    return pid, region, along, across


def _merge(cls, line, n, tag):
    lab, k = periodic.periodic_components(cls, line)
    cu, cv, cnt = periodic.component_centres(lab, k)
    first = np.zeros(k, np.int8)
    first[lab.ravel()] = cls.ravel()
    return lab, k, _cid(cu[lab], cv[lab], tag) * 8 + first[lab], first, cnt


def _comp_coords(lab, k, u, v, n):
    """Along/across of every pixel relative to its region, >= 0, continuous inside the region also where it crosses
    the tile edge (the region is unwrapped into the plane). Along an axis where the region closes on itself around
    the tile there is no continuous coordinate: it is 0 there, so tilt and gradients cannot cut the region."""
    sx, sy, wx, wy = periodic.unwrap_shifts(lab, k)
    # u, v arrive wrapped into [0, 1) after the hand-drawn warp: put each back next to its pixel's grid position,
    # so two neighbouring pixels never differ by a whole tile (else a hairline appears along the tile edge)
    N0, N1 = lab.shape
    gy = (np.arange(N0)[:, None] + 0.5) / N0; gx = (np.arange(N1)[None, :] + 0.5) / N1
    s = max(1, N0 // 64)
    near = lambda a, g: np.abs((a[::s, ::s] - g[::s, ::s] + 0.5) % 1.0 - 0.5).mean()
    if near(u, np.broadcast_to(gx, u.shape)) > near(u, np.broadcast_to(gy, u.shape)):   # "turn by 90°": u follows the rows
        gx, gy = gy, gx
    u = u + np.round(gx - u); v = v + np.round(gy - v)
    X = (u + sx) * n; Y = (v + sy) * n
    mx = np.full(k, np.inf); my = np.full(k, np.inf)
    np.minimum.at(mx, lab.ravel(), X.ravel()); np.minimum.at(my, lab.ravel(), Y.ravel())
    across = np.where(wx[lab], 0.0, X - mx[lab]); along = np.where(wy[lab], 0.0, Y - my[lab])
    return along, across


def _area_classes(lab, cnt):
    la = np.log(np.maximum(cnt, 1).astype(np.float64))
    order = np.argsort(-cnt)
    cls = np.zeros(len(cnt), np.int64); groups = []
    for i in order:
        for gi, g in enumerate(groups):
            if abs(la[i] - g) < 0.12:
                cls[i] = gi; break
        else:
            groups.append(la[i]); cls[i] = len(groups) - 1
    tot = np.bincount(cls, cnt, minlength=len(groups))
    rank = np.empty(len(groups), np.int64); rank[np.argsort(-tot)] = np.arange(len(groups))
    return (np.minimum(rank[cls], 3) + 1)[lab].astype(np.int8)


def wang(u, v, p):
    """Wang tiles with edge colours (paths meeting at matching edges) or corner colours (islands); any random
    colouring is a valid tiling, and colours are drawn per edge/corner of the torus, so it wraps."""
    N = max(2, int(p.get("cells", 10))); n = p["_n"]
    rng = np.random.default_rng(int(p.get("seed", 1)))
    X = u * N; Y = v * N
    i = np.floor(X).astype(np.int64) % N; j = np.floor(Y).astype(np.int64) % N
    x = X - np.floor(X); y = Y - np.floor(Y)
    half = 0.75 * N / n
    dens = float(p.get("prob", 0.5))
    if p.get("mode", "edges") == "corners":
        c = (rng.random((N, N)) < dens).astype(np.float64)
        c00 = c[j, i]; c10 = c[j, (i + 1) % N]; c01 = c[(j + 1) % N, i]; c11 = c[(j + 1) % N, (i + 1) % N]
        sx = x * x * (3 - 2 * x); sy = y * y * (3 - 2 * y)
        val = (c00 * (1 - sx) + c10 * sx) * (1 - sy) + (c01 * (1 - sx) + c11 * sx) * sy
        cls = (val > float(p.get("threshold", 0.5))).astype(np.int8)
    else:
        k = int(p.get("colors", 2))
        hcol = rng.choice(k, (N, N), p=None) * (rng.random((N, N)) < dens)
        vcol = rng.choice(k, (N, N), p=None) * (rng.random((N, N)) < dens)
        S = hcol[j, i]; Nn = hcol[(j + 1) % N, i]; Wc = vcol[j, i]; E = vcol[j, (i + 1) % N]
        wid = float(p.get("width", 0.18))
        def capsule(ex, ey, colour):
            # segment from the cell centre to an edge midpoint; width grows with the colour index
            px, py = x - 0.5, y - 0.5
            qx, qy = ex - 0.5, ey - 0.5
            t = np.clip((px * qx + py * qy) / (qx * qx + qy * qy), 0, 1)
            d = np.hypot(px - t * qx, py - t * qy)
            return (colour > 0) & (d < wid * (0.6 + 0.4 * colour))
        inside = capsule(0.5, 0.0, S) | capsule(0.5, 1.0, Nn) | capsule(0.0, 0.5, Wc) | capsule(1.0, 0.5, E)
        any_ = (S + Nn + Wc + E) > 0
        inside |= any_ & (np.hypot(x - 0.5, y - 0.5) < wid * 1.2)
        cls = inside.astype(np.int8)
    line = None
    if p.get("cell_joints", False):
        line = (np.minimum(x, 1 - x) < half) | (np.minimum(y, 1 - y) < half)
    lab, k, pid, first, cnt = _merge(cls, line, n, 2)
    p["_info"] = f"{k} областей"
    return (pid, (1 + first[lab]).astype(np.int8)) + _comp_coords(lab, k, u, v, n)


def _sample_indexed(p, size, colours):
    """Small indexed sample for WFC: the recipe picture shrunk and reduced to `colours`, or a built-in one."""
    _w = wfc_mod
    src = p.get("sample", "picture")
    if src != "picture" or not p.get("_pic"):
        idx, pal = _w.builtin(src if src != "picture" else "rooms")
        from . import core as _c
        return idx, np.array([_c.hex_rgb(h) for h in pal])
    img = periodic.load_rgb(p["_pic"], int(size), p.get("_fit", "cover"))
    x = img.reshape(-1, 3)
    from .shade import _kmeans
    cent, lab = _kmeans(x, np.ones(len(x)), int(colours))
    return lab.reshape(img.shape[:2]).astype(np.int64), cent


def wfc_layout(u, v, p):
    _w = wfc_mod
    n = p["_n"]
    idx, pal = _sample_indexed(p, int(p.get("sample_size", 16)), int(p.get("colors", 4)))
    M = int(p.get("cells", 32)); N = int(p.get("pattern", 3))
    grid_, tries = _w.run(p.get("sample", "picture") + str(p.get("_pic")), idx.astype(np.int64).tobytes(), idx.shape,
                          N, M, int(p.get("sym", 2)), int(p.get("seed", 1)))
    X = (u * M).astype(np.int64) % M; Y = (v * M).astype(np.int64) % M
    cidx = grid_[Y, X]
    p["_rgb"] = pal[cidx]
    p["_info"] = f"WFC {M}×{M}, образец {idx.shape[1]}×{idx.shape[0]}, {len(pal)} цв." + ("" if tries >= 0 else ", было противоречие")
    if p.get("merge", True):
        lab, k, pid, first, cnt = _merge(cidx.astype(np.int8), None, n, 4)
        return (pid, (1 + np.minimum(first[lab], 3)).astype(np.int8)) + _comp_coords(lab, k, u, v, n)
    pid = _cid((X + 0.5) / M, (Y + 0.5) / M, 1)
    return pid, (1 + np.minimum(cidx, 3)).astype(np.int8), (v * M - Y) * n / M, (u * M - X) * n / M


def rd_layout(u, v, p):
    """Reaction-diffusion (Gray-Scott) pattern split into regions: spots, stripes, labyrinths."""
    n = p["_n"]
    f = fields.gray_scott(256, p.get("preset", "spots"), float(p.get("scale", 0.05)), int(p.get("steps", 4000)), int(p.get("seed", 1)))
    val = core.sample_wrap(f, v * 256 - 0.5, u * 256 - 0.5)
    cls = (val > float(p.get("threshold", 0.0))).astype(np.int8)
    lab, k, pid, first, cnt = _merge(cls, None, n, 5)
    p["_info"] = f"{k} областей"
    return (pid, (1 + first[lab]).astype(np.int8)) + _comp_coords(lab, k, u, v, n)


def lsys_layout(u, v, p):
    """L-system lines (plants, veins, Hilbert, Koch, dragon) as joints; the areas between them are pieces."""
    n = p["_n"]
    seg = fields.lsystem_segments(p.get("preset", "veins"), int(p.get("iters", 5)), float(p.get("jitter", 4)),
                                  int(p.get("copies", 6)), float(p.get("size", 0.5)), int(p.get("seed", 1)))
    res = 2048
    mask = fields.lines_mask(seg, res, max(1.5, res / n * 1.2))
    line = periodic.lookup_lines(mask, u, v, 1.0, 1.0, 0.5 / n)
    lab, k, pid, first, cnt = _merge(np.zeros(u.shape, np.int8), line, n, 6)
    p["_lines"] = line
    p["_info"] = f"{len(seg)} отрезков, {k} областей"
    return (pid, _area_classes(lab, cnt)) + _comp_coords(lab, k, u, v, n)


# wallpaper groups: general positions in lattice (fractional) coordinates, International Tables
_SQ = ((1.0, 0.0), (0.0, 1.0))
_HX = ((1.0, 0.0), (-0.5, np.sqrt(3) / 2))
WALLPAPER = {
    "p1": (_SQ, ["x,y"]),
    "p2": (_SQ, ["x,y", "-x,-y"]),
    "pm": (_SQ, ["x,y", "-x,y"]),
    "pg": (_SQ, ["x,y", "-x,y+1/2"]),
    "cm": (_SQ, ["x,y", "-x,y", "x+1/2,y+1/2", "-x+1/2,y+1/2"]),
    "pmm": (_SQ, ["x,y", "-x,-y", "-x,y", "x,-y"]),
    "pmg": (_SQ, ["x,y", "-x,-y", "-x+1/2,y", "x+1/2,-y"]),
    "pgg": (_SQ, ["x,y", "-x,-y", "-x+1/2,y+1/2", "x+1/2,-y+1/2"]),
    "cmm": (_SQ, ["x,y", "-x,-y", "-x,y", "x,-y", "x+1/2,y+1/2", "-x+1/2,-y+1/2", "-x+1/2,y+1/2", "x+1/2,-y+1/2"]),
    "p4": (_SQ, ["x,y", "-x,-y", "-y,x", "y,-x"]),
    "p4m": (_SQ, ["x,y", "-x,-y", "-y,x", "y,-x", "-x,y", "x,-y", "y,x", "-y,-x"]),
    "p4g": (_SQ, ["x,y", "-x,-y", "-y,x", "y,-x", "-x+1/2,y+1/2", "x+1/2,-y+1/2", "y+1/2,x+1/2", "-y+1/2,-x+1/2"]),
    "p3": (_HX, ["x,y", "-y,x-y", "-x+y,-x"]),
    "p3m1": (_HX, ["x,y", "-y,x-y", "-x+y,-x", "-y,-x", "-x+y,y", "x,x-y"]),
    "p31m": (_HX, ["x,y", "-y,x-y", "-x+y,-x", "y,x", "x-y,-y", "-x,-x+y"]),
    "p6": (_HX, ["x,y", "-y,x-y", "-x+y,-x", "-x,-y", "y,-x+y", "x-y,x"]),
    "p6m": (_HX, ["x,y", "-y,x-y", "-x+y,-x", "-x,-y", "y,-x+y", "x-y,x", "-y,-x", "-x+y,y", "x,x-y", "y,x", "x-y,-y", "-x,-x+y"]),
}
WALLPAPER_TITLES = {
    "p1": "p1 — только сдвиги", "p2": "p2 — полуобороты", "pm": "pm — зеркала", "pg": "pg — скользящие отражения",
    "cm": "cm — зеркала, центрированная", "pmm": "pmm — зеркала крестом", "pmg": "pmg — зеркала и скольжения",
    "pgg": "pgg — скольжения крестом", "cmm": "cmm — зеркала крестом, центрированная", "p4": "p4 — повороты на 90°",
    "p4m": "p4m — квадратный калейдоскоп", "p4g": "p4g — вертушка с зеркалами", "p3": "p3 — повороты на 120°",
    "p3m1": "p3m1 — треугольный калейдоскоп", "p31m": "p31m — повороты 120° и зеркала", "p6": "p6 — повороты на 60°",
    "p6m": "p6m — шестиугольный калейдоскоп",
}


def _op(expr):
    """'-x+1/2,y' -> (2x2 matrix, translation) in fractional coordinates."""
    rows, t = [], []
    for part in expr.split(","):
        part = part.replace("-", "+-")
        cx = cy = 0.0; tr = 0.0
        for term in [q for q in part.split("+") if q]:
            sgn = -1.0 if term.startswith("-") else 1.0
            term = term.lstrip("-")
            if term == "x":
                cx += sgn
            elif term == "y":
                cy += sgn
            else:
                a_, b_ = term.split("/") if "/" in term else (term, "1")
                tr += sgn * float(a_) / float(b_)
        rows.append((cx, cy)); t.append(tr)
    return np.array(rows), np.array(t)


def _crc(p0, p1, p2, p3, k):
    """k samples of the centripetal Catmull-Rom segment p1 -> p2 (no loops or cusps at uneven node spacing)."""
    d01 = max(float(np.hypot(*(p1 - p0))) ** 0.5, 1e-6)
    d12 = max(float(np.hypot(*(p2 - p1))) ** 0.5, 1e-6)
    d23 = max(float(np.hypot(*(p3 - p2))) ** 0.5, 1e-6)
    t1 = d01; t2 = t1 + d12; t3 = t2 + d23
    t = np.linspace(t1, t2, k, endpoint=False)[:, None]
    A1 = ((t1 - t) * p0 + t * p1) / t1
    A2 = ((t2 - t) * p1 + (t - t1) * p2) / d12
    A3 = ((t3 - t) * p2 + (t - t2) * p3) / d23
    B1 = ((t2 - t) * A1 + t * A2) / t2
    B2 = ((t3 - t) * A2 + (t - t1) * A3) / (t3 - t1)
    return ((t2 - t) * B1 + (t - t1) * B2) / d12


def _catmull(pts, sub=6):
    """A drawn stroke -> dense polyline. Control points [x, y]; [x, y, 1] is a corner where the curve breaks.
    A stroke whose ends meet is closed: the curve runs smoothly through the join. Each segment gets samples for
    its length (about 300 per tile). Must match catmull() in TileForge.html, which draws the editing overlay."""
    xy = np.array([[float(q[0]), float(q[1])] for q in pts], np.float64)
    n = len(xy)
    if n < 2:
        return xy
    corner = [len(q) > 2 and bool(q[2]) for q in pts]
    closed = n > 3 and float(np.hypot(*(xy[0] - xy[-1]))) < 1e-6 and not corner[0]
    cuts = [0] + [i for i in range(1, n - 1) if corner[i]] + [n - 1]
    out = []
    for c in range(len(cuts) - 1):
        Q = xy[cuts[c]:cuts[c + 1] + 1]
        prev = xy[-2] if closed and c == 0 else 2 * Q[0] - Q[min(1, len(Q) - 1)]
        nxt = xy[1] if closed and c == len(cuts) - 2 else 2 * Q[-1] - Q[max(len(Q) - 2, 0)]
        P = np.vstack([prev, Q, nxt])
        for i in range(1, len(P) - 2):
            k = int(np.clip(np.ceil(float(np.hypot(*(P[i + 1] - P[i]))) * 300), sub, 64))
            out.append(_crc(P[i - 1], P[i], P[i + 1], P[i + 2], k))
    out.append(xy[-1:])
    return np.vstack(out)


def stroke_lines(u, v, strokes, group, cells, n, line=1.0):
    """Strokes (tile units, smoothed as Catmull-Rom splines) multiplied by a wallpaper group with about `cells` cells
    across the tile -> thin line mask on the (u, v) grid, the cell grid (N, M), the stretch and the copies per cell."""
    (a, b), ops = WALLPAPER[group if group in WALLPAPER else "p1"]
    a = np.array(a); b = np.array(b)
    Bm = np.c_[a, b]; Binv = np.linalg.inv(Bm)
    W, H = geom._rect_cell(a, b)
    target = float(cells)
    N, M, dist = geom.fit_cells(W, H, target)
    # lattice points inside the rectangular cell (a centred cell holds more than one)
    lat = [i * a + j * b for i in range(-3, 4) for j in range(-3, 4)]
    lat = [q for q in lat if -1e-9 <= q[0] < W - 1e-9 and -1e-9 <= q[1] < H - 1e-9]
    copies = len(ops) * len(lat)
    segs = []
    mats = [_op(e) for e in ops]
    for st in strokes or []:
        if len(st) < 2:
            continue
        P = _catmull(st)
        P = np.c_[P[:, 0] * N * W, P[:, 1] * M * H]               # plane coordinates
        F = (Binv @ P.T).T
        for Mx, tr in mats:
            G = (Mx @ F.T).T + tr
            Q = (Bm @ G.T).T
            for L in lat:
                R = Q + L
                segs += [((R[k, 0], R[k, 1]), (R[k + 1, 0], R[k + 1, 1])) for k in range(len(R) - 1)]
    if not segs:
        return np.zeros(u.shape, bool), int(N), int(M), dist, copies
    res = int(2 ** np.ceil(np.log2(np.clip(3 * max(n / N, n / M), 256, 4096))))
    segs = _wrap_segs(segs, W, H)
    from .periodic import raster_polys
    _, mask, _, _ = raster_polys([], W, H, res, segs, max(2.0, res / 500 * float(line)), wrap=True)
    lx, ly, ci, cj, N, M, dist = _cell_xy(u, v, W, H, target)
    return periodic.lookup_lines(mask, lx, ly, W, H, 0.5 * W * N / n), int(N), int(M), dist, copies


def kaleido(u, v, p):
    """Hand-drawn strokes (recipe "strokes", tile units) multiplied by a wallpaper group: a tiling kaleidoscope.
    The lines are joints, the areas between them are the pieces."""
    n = p["_n"]
    strokes = p.get("_strokes") or []
    line, N, M, dist, copies = stroke_lines(u, v, strokes, p.get("group", "p4m"), p.get("cells", 3), n, p.get("line", 1.0))
    lab, k, pid, first, cnt = _merge(np.zeros(u.shape, np.int8), line, n, 7)
    p["_lines"] = line
    p["_grid"] = [N, M]                                            # the editor draws these cells over the preview
    p["_info"] = f"{len(strokes)} штрих(ов) × {copies} копий, {N}×{M} ячеек, растяжение {dist * 100:.1f} %, {k} деталей"
    return (pid, _area_classes(lab, cnt)) + _comp_coords(lab, k, u, v, n)


def _wrap_segs(segs, W, H):
    out = []
    for (x0, y0), (x1, y1) in segs:
        bx = np.floor(min(x0, x1) / W) * W; by = np.floor(min(y0, y1) / H) * H
        out.append(((x0 - bx, y0 - by), (x1 - bx, y1 - by)))
    return out


def image_layout(u, v, p):
    """A picture or sample made seamless (or a new texture synthesised from it) as one piece without joints."""
    n = p["_n"]
    pic = p.get("_pic")
    if not pic:
        p["_info"] = "нет картинки: укажи её в поле «картинка» вверху"
        return np.zeros(u.shape, np.int64), np.ones(u.shape, np.int8), v * n, u * n
    img = _processed(pic, tuple(p.get("_prep", ("cover",))), p.get("method", "prep"), int(p.get("work", 1024)),
                     float(p.get("scale", 0.35)), int(p.get("block", 96)), int(p.get("seed", 1)))
    big = _fourier_resize(img, n)
    rgb = np.stack([core.sample_wrap(big[..., c], v * n - 0.5, u * n - 0.5) for c in range(3)], -1)
    p["_rgb"] = np.clip(rgb, 0, 1)
    lum = rgb @ np.array([0.299, 0.587, 0.114])
    from scipy import ndimage as _nd
    lum = _nd.gaussian_filter(lum, float(p.get("relief_blur", 1.0)) * n / 2048 + 0.3, mode="wrap")
    p["_relief"] = (lum - lum.mean()) * float(p.get("relief", 0.5))
    method = p.get("method", "prep")
    if method in ("quilt", "graphcut", "gauss"):
        p["_info"] = {"quilt": "квилтинг", "graphcut": "GraphCut", "gauss": "гауссова текстура (ADSN)"}[method] + ", бесшовная по обеим осям"
    else:
        fit, axes, seam, band = tuple(p.get("_prep", ("cover", "xy", "poisson", 2)))
        p["_info"] = "картинка " + {"xy": "бесшовная по обеим осям", "x": "бесшовная лево ↔ право", "y": "бесшовная верх ↔ низ",
                                    "none": "как есть"}.get(axes, axes) + \
            ("" if axes == "none" else ", " + {"poisson": "Пуассон (Моизан)", "heal": "сдвиг + лечение шва", "mirror": "зеркало"}.get(seam, seam))
    return np.zeros(u.shape, np.int64), np.ones(u.shape, np.int8), v * n, u * n


from functools import lru_cache as _lru


@_lru(maxsize=6)
def _processed(pic, prep, method, work, scale, block, seed):
    import os
    from . import seamless
    _ = os.path.getmtime(pic)
    if method in ("quilt", "graphcut", "gauss"):
        sample = periodic.load_rgb(pic, max(32, int(work * scale)), prep[0])       # synthesis wraps by itself
        if method == "quilt":
            B = max(16, block * work // 2048)
            return seamless.quilt(sample, work, B, max(4, B // 5), seed)
        if method == "graphcut":
            return seamless.graphcut(sample, work, max(24, block * work // 2048), seed, refine=20)
        return seamless.adsn(sample, work, scale, seed)
    return periodic.load_rgb(pic, work, *prep)              # made seamless as set in «Входная картинка»


def _fourier_resize(img, n):
    """Periodic band-limited resampling (spectrum crop / zero-pad): keeps the tile seamless at any size."""
    m = img.shape[0]
    if m == n:
        return img
    out = np.empty((n, n, img.shape[2]))
    for c in range(img.shape[2]):
        F = np.fft.fftshift(np.fft.fft2(img[..., c]))
        G = np.zeros((n, n), complex)
        k = min(m, n)
        s0 = (m - k) // 2; d0 = (n - k) // 2
        G[d0:d0 + k, d0:d0 + k] = F[s0:s0 + k, s0:s0 + k]
        out[..., c] = np.real(np.fft.ifft2(np.fft.ifftshift(G))) * (n * n) / (m * m)
    return np.clip(out, 0, 1)


def solid(u, v, p):
    """One piece without joints: a base for fields (Perlin, Worley, Fourier, Gauss, reaction-diffusion, veins)."""
    n = p["_n"]
    return np.zeros(u.shape, np.int64), np.ones(u.shape, np.int8), v * n, u * n


PARAMS.update({
    "voronoi": [
        ("count", "Деталей по ширине", 3, 220, 1, 24),
        ("dist", "Расстановка", mosaic.DISTS, "blue"),
        ("jitter", "Разброс положения", 0, 1, 0.01, 0.3),
        ("lloyd", "Выравнивание Ллойда, итераций", 0, 40, 1, 0),
        ("shape", "Форма: 1 ромб · 2 круг · 10 квадрат", 1, 10, 0.1, 2),
        ("aspect", "Вытянутость", 1, 4, 0.05, 1),
        ("aspect_var", "Разброс вытянутости", 0, 1, 0.01, 0),
        ("size_var", "Разброс размера", 0, 0.6, 0.01, 0.15),
        ("orient", "Направление деталей", mosaic.ORIENTS, "fixed"),
        ("angle", "Угол, °", 0, 180, 1, 0),
        ("angle_var", "Разброс угла, °", 0, 90, 1, 0, {"show": {"orient": ["fixed", "picture", "flow", "rays", "rings"]}}),
        ("flow_scale", "Размер завихрений", 0.05, 1, 0.01, 0.35, {"show": {"orient": "flow"}}),
        ("spread", "Растекание направления от контуров", 0, 1, 0.01, 0.5, {"show": {"orient": "picture"}}),
        ("adapt", "Мельче на контурах картинки", 0, 1, 0.01, 0),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
    "tiling": [
        ("tiling", "Разбиение", {k: v["title"] for k, v in geom.TILINGS.items()}, "4.8.8"),
        ("kind", "Вид", {"faces": "Плитки разбиения", "dual": "Двойственное (Лавес)", "stars": "Звёзды Ханкина",
                         "stars_dual": "Звёзды на двойственном"}, "faces"),
        ("cells", "Ячеек по ширине (примерно)", 1, 24, 1, 4),
        ("classes", "Типы деталей", {"shape": "По форме", "orient": "По форме и повороту"}, "shape"),
        ("theta", "Угол контакта звезды, °", 15, 89, 0.5, 67.5, {"show": {"kind": ["stars", "stars_dual"]}}),
        ("delta", "Разнос точек контакта", 0, 0.8, 0.01, 0, {"show": {"kind": ["stars", "stars_dual"]}}),
    ],
    "quasi": [
        ("sym", "Симметрия (5 — Пенроуз, 8 — восьмиугольная)", 3, 12, 1, 5),
        ("density", "Плотность", 2, 24, 0.5, 6),
        ("penrose", "Строгий Пенроуз (сумма сдвигов 0)", True),
        ("seed", "Вариант сдвигов", 0, 999, 1, 1),
    ],
    "truchet": [
        ("style", "Плитки", {"arcs": "Дуги (Смит)", "diagonal": "Диагонали (лабиринт)", "triangles": "Треугольники (Трюше)"}, "arcs"),
        ("cells", "Клеток по ширине", 2, 64, 2, 12),
        ("prob", "Доля поворотов", 0, 1, 0.01, 0.5, {"show": {"style": ["arcs", "diagonal"]}}),
        ("cell_joints", "Швы по клеткам", False),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
})
TITLES.update({"voronoi": "Мозаика: смальта, камни, галька (Вороной)", "tiling": "Паркетажи и звёзды (архимедовы, Лавес, Ханкин)",
               "quasi": "Квазикристалл (Пенроуз, де Брёйн)", "truchet": "Плитки Трюше"})
HASH_RANDOM = {"voronoi", "tiling", "quasi", "truchet"}     # per-piece randoms keyed by id, stable at any size


_ESC = []
for _i in range(1, 5):
    _types = [k for k, v in geom.ESCHER_FREE.items() if v >= _i]
    for _c, _lab in zip("abc", ("изгиб", "волна", "S-изгиб")):
        _ESC.append((f"e{_i}{_c}", f"Кромка {_i}: {_lab}", -0.45, 0.45, 0.01, {1: (0.18, -0.1, 0.06), 2: (-0.12, 0.08, 0.0), 3: (0.1, 0.0, -0.06), 4: (0.08, 0.06, 0.0)}[_i]["abc".index(_c)], {"show": {"etype": _types}}))
PARAMS.update({
    "escher": [("etype", "Тип Хееша (симметрия)", geom.ESCHER, "p3"), ("cells", "Ячеек по ширине (примерно)", 1, 16, 1, 3)] + _ESC,
    "wang": [
        ("mode", "Цвета", {"edges": "По кромкам (дорожки)", "corners": "По углам (острова)"}, "edges"),
        ("cells", "Клеток по ширине", 2, 48, 1, 10),
        ("prob", "Доля цветных кромок / углов", 0, 1, 0.01, 0.55),
        ("colors", "Цветов кромок (ширина дорожек)", 2, 4, 1, 3, {"show": {"mode": "edges"}}),
        ("width", "Ширина дорожки", 0.05, 0.45, 0.01, 0.16, {"show": {"mode": "edges"}}),
        ("threshold", "Порог острова", 0.1, 0.9, 0.01, 0.5, {"show": {"mode": "corners"}}),
        ("cell_joints", "Швы по клеткам", False),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
    "wfc": [
        ("sample", "Образец", wfc_mod.SAMPLE_TITLES, "rooms"),
        ("sample_size", "Размер образца из картинки, px", 6, 40, 1, 16, {"show": {"sample": "picture"}}),
        ("colors", "Цветов в образце", 2, 8, 1, 4, {"show": {"sample": "picture"}}),
        ("pattern", "Размер узора N", 2, 4, 1, 3),
        ("sym", "Повороты и зеркала узоров", {"1": "Нет", "2": "Зеркало", "8": "Все 8"}, "2"),
        ("cells", "Клеток по ширине", 8, 64, 1, 32),
        ("merge", "Сливать одинаковые клетки в детали", True),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
    "rd": [
        ("preset", "Узор", fields.GS_TITLES, "spots"),
        ("scale", "Размер узора", 0.02, 0.15, 0.005, 0.05),
        ("steps", "Шагов реакции", 500, 12000, 100, 4000),
        ("threshold", "Порог", -0.4, 0.4, 0.01, 0.0),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
    "lsys": [
        ("preset", "L-система", fields.LSYS_TITLES, "veins"),
        ("iters", "Поколений", 1, 8, 1, 5),
        ("jitter", "Разброс углов, °", 0, 20, 0.5, 4),
        ("copies", "Растений на тайл", 1, 40, 1, 6),
        ("size", "Размер растения", 0.1, 1.5, 0.01, 0.55),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
    "kaleido": [
        ("group", "Группа симметрии (17 обоев)", WALLPAPER_TITLES, "p4m"),
        ("cells", "Ячеек по ширине (примерно)", 1, 12, 1, 2),
        ("line", "Толщина линии рисунка", 0.5, 4, 0.1, 1),
    ],
    "image": [
        ("method", "Что сделать", {"prep": "Сама картинка, бесшовная по осям из «Входная картинка»",
                                    "quilt": "Квилтинг: новая раскладка из кусков", "graphcut": "GraphCut: новая раскладка из кусков",
                                    "gauss": "Гауссова текстура ADSN: новая раскладка"}, "prep"),
        ("work", "Рабочее разрешение", {"512": "512", "1024": "1024", "2048": "2048"}, "1024"),
        ("scale", "Масштаб образца (доля тайла)", 0.1, 1, 0.01, 0.35, {"show": {"method": ["quilt", "graphcut", "gauss"]}}),
        ("block", "Размер блока, px", 32, 512, 8, 160, {"show": {"method": ["quilt", "graphcut"]}}),
        ("relief", "Рельеф из яркости", 0, 2, 0.01, 0.5),
        ("relief_blur", "Сглаживание рельефа", 0, 8, 0.1, 1.0),
        ("seed", "Вариант", 0, 999, 1, 1),
    ],
    "solid": [],
})
TITLES.update({"escher": "Эшер: фигуры, заполняющие плоскость", "wang": "Плитки Ванга", "wfc": "WFC: сборка по образцу",
               "rd": "Реакция-диффузия (пятна, полосы)", "lsys": "L-системы (ветви, прожилки)",
               "kaleido": "Калейдоскоп: рисуй — узор по симметрии", "image": "Картинка / образец → бесшовная текстура",
               "solid": "Сплошная поверхность (для полей)"})
HASH_RANDOM.update({"escher", "wang", "wfc", "rd", "lsys", "kaleido", "image", "solid"})

LAYOUTS = {"grid": grid, "ashlar": ashlar, "planks": planks, "herringbone": herringbone, "octagon_dot": octagon_dot,
           "voronoi": voronoi, "tiling": tiling, "quasi": quasi, "truchet": truchet, "escher": escher, "wang": wang,
           "wfc": wfc_layout, "rd": rd_layout, "lsys": lsys_layout, "kaleido": kaleido, "image": image_layout, "solid": solid}
