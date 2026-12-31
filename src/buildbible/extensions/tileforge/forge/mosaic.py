"""Generalised periodic Voronoi mosaics: tesserae, pebbles, flagstones, cobbles, crazy paving, picture mosaics.

Every piece is the set of points closest to its seed under the seed's own metric:
    d_i(x) = || R(-theta_i) (x - s_i) * (1/sqrt(a_i), sqrt(a_i)) ||_p - w_i
p = 1 diamond, 2 circle (ordinary Voronoi), up to infinity square (Hausner's tesserae); a_i stretch, w_i size
(additively weighted, so every cell stays one connected piece).
Distances use the minimum image on the torus, so the mosaic tiles. Lloyd relaxation moves seeds to the centres
of their cells (centroidal Voronoi), weighted by a density, so pieces get even (or smaller where the picture has
contours). The direction field can follow picture contours (structure tensor + normalised convolution), a
periodic swirl, rays or rings, so tesserae line up along edges like opus vermiculatum.

Seeds do not depend on the render size: the 512 preview and the 2048 build have the same pieces.
"""
from functools import lru_cache
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from . import core, periodic

DISTS = {"blue": "Равномерно-случайно", "random": "Случайно", "square": "Квадратная сетка", "hex": "Шестиугольная сетка",
         "rows": "Ряды со сдвигом"}
ORIENTS = {"fixed": "Один угол", "random": "Случайно", "picture": "По контурам картинки", "flow": "Завихрения",
           "rays": "Лучи от центра", "rings": "Круги вокруг центра"}

_ONE = np.nextafter(1.0, 0.0)


def _metric(x, y, pe):
    ax, ay = np.abs(x), np.abs(y)
    if pe >= 9.5:
        return np.maximum(ax, ay)
    if abs(pe - 2) < 1e-6:
        return np.hypot(ax, ay)
    if abs(pe - 1) < 1e-6:
        return ax + ay
    return (ax ** pe + ay ** pe) ** (1.0 / pe)


def assign(px, seeds, cos_t, sin_t, stretch, weight, pe, k=12, chunk=200000):
    """Nearest seed under the generalised metric for points px (P,2) in [0,1). Returns index, local x, y."""
    seeds = np.mod(seeds, 1.0)
    seeds[seeds >= 1.0] = 0.0                       # -1e-17 % 1.0 is 1.0 in floats: the periodic tree rejects it
    tree = cKDTree(seeds, boxsize=1.0)
    kk = int(min(k, len(seeds)))
    P = len(px)
    idx_o = np.empty(P, np.int64); lx = np.empty(P); ly = np.empty(P)
    for s in range(0, P, chunk):
        q = np.minimum(px[s:s + chunk], _ONE)
        _, idx = tree.query(q, k=kk, workers=-1)
        if kk == 1:
            idx = idx[:, None]
        d = q[:, None, :] - seeds[idx]
        d -= np.round(d)
        c = cos_t[idx]; sn = sin_t[idx]
        x = d[..., 0] * c + d[..., 1] * sn
        y = -d[..., 0] * sn + d[..., 1] * c
        st = stretch[idx]
        m = _metric(x / st, y * st, pe) - weight[idx]      # additive weights: cells stay connected
        j = np.argmin(m, 1)
        r = np.arange(len(q))
        idx_o[s:s + len(q)] = idx[r, j]; lx[s:s + len(q)] = x[r, j]; ly[s:s + len(q)] = y[r, j]
    return idx_o, lx, ly


def _lum(img):
    return img @ np.array([0.299, 0.587, 0.114])


def picture_fields(path, prep, spacing, spread, sym):
    """Direction field (angle per pixel, 512^2) along picture contours and a contour density in 0..1.
    prep = (fit, axes, seam, band) of the input picture (made seamless the same way everywhere)."""
    m = 512
    img = periodic.load_rgb(path, m, *prep)
    L = _lum(img)
    sd = max(0.8, spacing * m * 0.35)
    gx = ndimage.gaussian_filter(L, sd, order=(0, 1), mode="wrap")
    gy = ndimage.gaussian_filter(L, sd, order=(1, 0), mode="wrap")
    si = max(1.0, spacing * m * 0.8)
    jxx = ndimage.gaussian_filter(gx * gx, si, mode="wrap")
    jyy = ndimage.gaussian_filter(gy * gy, si, mode="wrap")
    jxy = ndimage.gaussian_filter(gx * gy, si, mode="wrap")
    lam = np.sqrt((jxx - jyy) ** 2 + 4 * jxy ** 2)
    strength = lam / (np.percentile(lam, 98) + 1e-12)
    phi = 0.5 * np.arctan2(2 * jxy, jxx - jyy) + np.pi / 2      # along the contour
    # spread the contour direction into flat areas (normalised convolution in the sym-fold angle space)
    w = np.clip(strength, 0, 1) ** 2
    vx = w * np.cos(sym * phi); vy = w * np.sin(sym * phi)
    ss = max(1.0, spacing * m * (0.6 + 6.0 * spread))
    bx = ndimage.gaussian_filter(vx, ss, mode="wrap"); by = ndimage.gaussian_filter(vy, ss, mode="wrap")
    bw = ndimage.gaussian_filter(w, ss, mode="wrap") + 1e-6
    keep = np.clip(w * 3, 0, 1)
    fx = keep * vx + (1 - keep) * bx / bw; fy = keep * vy + (1 - keep) * by / bw
    ang = np.arctan2(fy, fx) / sym
    dens = np.clip(ndimage.gaussian_filter(np.hypot(gx, gy), sd, mode="wrap"), 0, None)
    dens = np.clip(dens / (np.percentile(dens, 97) + 1e-12), 0, 1)
    return ang, dens


def _sample(field, pts):
    m = field.shape[0]
    return core.sample_wrap(field, pts[:, 1] * m - 0.5, pts[:, 0] * m - 0.5)


def _angles(pts, orient, base, flow_scale, seed, pic_ang, sym):
    if orient == "picture" and pic_ang is not None:
        m = pic_ang.shape[0]
        # sample the angle in the sym-fold space so wrap-around of angles does not average to nonsense
        cx = core.sample_wrap(np.cos(sym * pic_ang), pts[:, 1] * m - 0.5, pts[:, 0] * m - 0.5)
        cy = core.sample_wrap(np.sin(sym * pic_ang), pts[:, 1] * m - 0.5, pts[:, 0] * m - 0.5)
        return np.arctan2(cy, cx) / sym + base
    if orient == "flow":
        f = _flow_field(int(seed), float(flow_scale))
        return _sample(f, pts) + base
    if orient in ("rays", "rings"):
        # periodic stand-in for the polar angle: gradient of cos(2 pi x) + cos(2 pi y), radial around the centre
        a = np.arctan2(np.sin(2 * np.pi * pts[:, 1]), np.sin(2 * np.pi * pts[:, 0])) + np.pi
        return a + base + (np.pi / 2 if orient == "rings" else 0)
    return np.full(len(pts), base)


@lru_cache(maxsize=8)
def _flow_field(seed, scale):
    m = 256
    return np.pi * core.pnoise(m, max(2.0, scale * m * 0.4), seed + 77)


def _initial(dist, count, jitter, rng, dens):
    c = int(count)
    if dist in ("random", "blue"):
        M = c * c
        if dens is not None:
            cand = rng.random((M * 6, 2))
            w = 0.25 + _sample(dens, cand)
            keep = rng.random(len(cand)) * w.max() < w
            pts = cand[keep][:M]
            if len(pts) < M:
                pts = np.r_[pts, rng.random((M - len(pts), 2))]
            return pts
        return rng.random((M, 2))
    if dist == "hex":
        rows = max(2, int(round(c * 2 / np.sqrt(3) / 2)) * 2)
        j, i = np.mgrid[0:rows, 0:c].astype(np.float64)
        x = (i + 0.5 + 0.5 * (j % 2)) / c; y = (j + 0.5) / rows
        pts = np.c_[x.ravel(), y.ravel()]
        cell = np.array([1.0 / c, 1.0 / rows])
    elif dist == "rows":
        j, i = np.mgrid[0:c, 0:c].astype(np.float64)
        sh = rng.random(c)[j.astype(int)]
        pts = np.c_[((i + 0.5 + sh) / c).ravel(), ((j + 0.5) / c).ravel()]
        cell = np.array([1.0 / c, 1.0 / c])
    else:
        j, i = np.mgrid[0:c, 0:c].astype(np.float64)
        pts = np.c_[((i + 0.5) / c).ravel(), ((j + 0.5) / c).ravel()]
        cell = np.array([1.0 / c, 1.0 / c])
    pts = pts + (rng.random(pts.shape) - 0.5) * jitter * cell
    return pts % 1.0


@lru_cache(maxsize=16)
def seeds(key):
    """key = tuple of sorted (name, value) layout items that shape the pieces (+ picture path, mtime)."""
    p = dict(key)
    rng = np.random.default_rng(int(p.get("seed", 1)))
    count = int(p.get("count", 24))
    pe = float(p.get("shape", 2.0))
    aspect = float(p.get("aspect", 1.0))
    sym = 4 if (aspect < 1.05 and (pe >= 9.5 or abs(pe - 1) < 1e-6)) else 2
    pic = p.get("_pic")
    pic_ang = dens = None
    if pic:
        need_ang = p.get("orient") == "picture"
        need_dens = float(p.get("adapt", 0)) > 0
        if need_ang or need_dens:
            pic_ang, d = picture_fields(pic, tuple(p.get("_prep", ("cover",))), 1.0 / count, float(p.get("spread", 0.5)), sym)
            if need_dens:
                dens = d
    pts = _initial(p.get("dist", "blue"), count, float(p.get("jitter", 0.3)), rng, dens if float(p.get("adapt", 0)) > 0 else None)
    M = len(pts)
    r = rng.random((M, 4))
    base = np.radians(float(p.get("angle", 0)))
    av = np.radians(float(p.get("angle_var", 0)))
    asp = np.clip(aspect * (1 + float(p.get("aspect_var", 0)) * (r[:, 0] - 0.5) * 2), 1.0, None)
    stretch = np.sqrt(asp)
    weight = float(p.get("size_var", 0)) * (r[:, 1] - 0.5) * 2 * (0.5 / count)
    orient = p.get("orient", "fixed")
    jit = (r[:, 2] - 0.5) * 2 * av if orient != "random" else (r[:, 2] - 0.5) * np.pi
    iters = int(p.get("lloyd", 0)) + (4 if p.get("dist", "blue") == "blue" else 0)
    if iters:
        m = int(np.clip(count * 7, 160, 640))
        yy, xx = np.mgrid[0:m, 0:m]
        grid = np.c_[(xx.ravel() + 0.5) / m, (yy.ravel() + 0.5) / m]
        wgt = np.ones(len(grid))
        if dens is not None:
            a_ = float(p.get("adapt", 0))
            wgt = 1 + 12 * a_ * _sample(dens, grid) ** 1.5
        for _ in range(iters):
            th = _angles(pts, orient, base, p.get("flow_scale", 0.35), p.get("seed", 1), pic_ang, sym) + jit
            lab, _, _ = assign(grid, pts, np.cos(th), np.sin(th), stretch, weight, pe, k=8)
            d = grid - pts[lab]
            d -= np.round(d)
            sw = np.bincount(lab, wgt, minlength=M)
            mx = np.bincount(lab, wgt * d[:, 0], minlength=M); my = np.bincount(lab, wgt * d[:, 1], minlength=M)
            ok = sw > 0
            pts[ok, 0] += mx[ok] / sw[ok]; pts[ok, 1] += my[ok] / sw[ok]
            pts %= 1.0
    th = _angles(pts, orient, base, p.get("flow_scale", 0.35), p.get("seed", 1), pic_ang, sym) + jit
    return pts, np.cos(th), np.sin(th), stretch, weight, pe
