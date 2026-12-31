"""Periodic scalar fields for TileForge: they tile by construction and can drive colour, relief or regions.

perlin     classic gradient noise on a periodic lattice, fBm / ridged / turbulence octaves
worley     cellular noise: F1 (pores, scales), F2 - F1 (cell walls, cracks), F1 * F2
fourier    spectral synthesis: white noise shaped by a power law 1/f^beta, band and anisotropy (a Gaussian field)
gray_scott reaction-diffusion (spots, stripes, labyrinths, coral) on the torus
lsystem    turtle lines of an L-system (plants, veins, Hilbert, Koch, dragon), wrapped around the tile
All return arrays n*n roughly in -1..1 (lsystem: distance to the nearest line, px).
"""
from functools import lru_cache
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree


@lru_cache(maxsize=12)
def perlin(n, cells, octaves, gain, seed, mode="fbm"):
    """Periodic Perlin noise: `cells` lattice cells across the tile, doubling per octave."""
    out = np.zeros((n, n)); amp = 1.0; tot = 0.0
    yy, xx = np.mgrid[0:n, 0:n] / n
    for o in range(int(octaves)):
        g = int(cells) * (2 ** o)
        rng = np.random.default_rng(seed * 131 + o)
        ang = rng.random((g, g)) * 2 * np.pi
        gx, gy = np.cos(ang), np.sin(ang)
        X = xx * g; Y = yy * g
        i0 = np.floor(X).astype(np.int64); j0 = np.floor(Y).astype(np.int64)
        fx = X - i0; fy = Y - j0
        i0 %= g; j0 %= g; i1 = (i0 + 1) % g; j1 = (j0 + 1) % g
        def dot(i, j, dx, dy):
            return gx[j, i] * dx + gy[j, i] * dy
        n00 = dot(i0, j0, fx, fy); n10 = dot(i1, j0, fx - 1, fy)
        n01 = dot(i0, j1, fx, fy - 1); n11 = dot(i1, j1, fx - 1, fy - 1)
        sx = fx * fx * fx * (fx * (fx * 6 - 15) + 10); sy = fy * fy * fy * (fy * (fy * 6 - 15) + 10)
        v = (n00 * (1 - sx) + n10 * sx) * (1 - sy) + (n01 * (1 - sx) + n11 * sx) * sy
        v = v * 1.6
        if mode == "ridged":
            v = 1 - 2 * np.abs(v)
        elif mode == "turbulence":
            v = 2 * np.abs(v) - 1
        out += amp * v; tot += amp; amp *= gain
    out /= tot
    return (out - out.mean()) / (out.std() + 1e-9) * 0.45


@lru_cache(maxsize=12)
def worley(n, count, jitter, seed, mode="f1"):
    """Periodic cellular noise from count^2 jittered seeds; distances in seed spacings."""
    rng = np.random.default_rng(seed)
    c = int(count)
    j, i = np.mgrid[0:c, 0:c]
    pts = (np.c_[(i.ravel() + 0.5), (j.ravel() + 0.5)] + (rng.random((c * c, 2)) - 0.5) * jitter) / c % 1.0
    tree = cKDTree(pts, boxsize=1.0)
    yy, xx = np.mgrid[0:n, 0:n]
    q = np.minimum(np.c_[(xx.ravel() + 0.5) / n, (yy.ravel() + 0.5) / n], np.nextafter(1, 0))
    d, _ = tree.query(q, k=2, workers=-1)
    d = d * c
    f1 = d[:, 0].reshape(n, n); f2 = d[:, 1].reshape(n, n)
    v = {"f1": f1, "f2": f2, "f2f1": f2 - f1, "f1f2": f1 * f2}[mode]
    return (v - v.mean()) / (v.std() + 1e-9) * 0.45


@lru_cache(maxsize=12)
def fourier(n, beta, f_lo, f_hi, aniso, angle, seed):
    """Gaussian random field by spectral synthesis: |F(f)| ~ f^-beta/2 between f_lo and f_hi (cycles per tile)."""
    rng = np.random.default_rng(seed)
    w = rng.standard_normal((n, n))
    fy = np.fft.fftfreq(n)[:, None] * n; fx = np.fft.fftfreq(n)[None, :] * n
    a = np.radians(angle)
    u = fx * np.cos(a) + fy * np.sin(a); v = -fx * np.sin(a) + fy * np.cos(a)
    f = np.hypot(u * aniso, v / aniso)
    amp = (f ** 2 + 1e-6) ** (-beta / 4.0)
    amp *= 1 / (1 + np.exp(-(f - f_lo) * 2)) * 1 / (1 + np.exp((f - f_hi) * 0.5))
    amp[0, 0] = 0
    v = np.real(np.fft.ifft2(np.fft.fft2(w) * amp))
    return (v - v.mean()) / (v.std() + 1e-9) * 0.45


GS_PRESETS = {"spots": (0.035, 0.065), "stripes": (0.029, 0.057), "labyrinth": (0.037, 0.06), "coral": (0.0545, 0.062),
              "worms": (0.078, 0.061), "holes": (0.039, 0.058), "mitosis": (0.0367, 0.0649)}
GS_TITLES = {"spots": "Пятна", "stripes": "Полосы", "labyrinth": "Лабиринт", "coral": "Коралл", "worms": "Червячки",
             "holes": "Дырочки", "mitosis": "Деление клеток"}


@lru_cache(maxsize=8)
def gray_scott(n, preset, scale, steps, seed):
    """Reaction-diffusion (Gray-Scott) on the torus; `scale` = feature size in tile fractions (~0.02..0.15)."""
    F, k = GS_PRESETS[preset]
    m = int(np.clip(round(12 / max(scale, 1e-3)), 48, 384))
    rng = np.random.default_rng(seed)
    U = np.ones((m, m), np.float32); V = np.zeros((m, m), np.float32)
    for _ in range(max(6, m * m // 900)):
        y, x = rng.integers(0, m, 2); r = rng.integers(2, 5)
        yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
        idx = (np.arange(y - r, y + r + 1)[:, None] % m, np.arange(x - r, x + r + 1)[None, :] % m)
        U[idx] = 0.5; V[idx] = 0.25 + 0.05 * rng.random()
    U += 0.02 * rng.random((m, m)).astype(np.float32)
    Du, Dv = np.float32(0.2097), np.float32(0.105)
    F = np.float32(F); k = np.float32(k)
    def lap(Z):
        return (np.roll(Z, 1, 0) + np.roll(Z, -1, 0) + np.roll(Z, 1, 1) + np.roll(Z, -1, 1) - 4 * Z)
    for _ in range(int(steps)):
        uvv = U * V * V
        U += Du * lap(U) - uvv + F * (1 - U)
        V += Dv * lap(V) + uvv - (F + k) * V
    v = ndimage.zoom(V.astype(np.float64), n / m, order=3, mode="grid-wrap")
    v = v[:n, :n]
    return (v - v.mean()) / (v.std() + 1e-9) * 0.45


LSYS = {
    "plant": ("X", {"X": "F+[[X]-X]-F[-FX]+X", "F": "FF"}, 25.0, "scatter"),
    "bush": ("F", {"F": "FF+[+F-F-F]-[-F+F+F]"}, 22.5, "scatter"),
    "veins": ("X", {"X": "F[+X][-X]FX", "F": "FF"}, 28.0, "scatter"),
    "koch": ("F+F+F+F", {"F": "F+F-F-FF+F+F-F"}, 90.0, "fit"),
    "hilbert": ("A", {"A": "+BF-AFA-FB+", "B": "-AF+BFB+FA-"}, 90.0, "fit"),
    "dragon": ("FX", {"X": "X+YF+", "Y": "-FX-Y"}, 90.0, "scatter"),
    "sierpinski": ("F-G-G", {"F": "F-G+F+G-F", "G": "GG"}, 120.0, "fit"),
}
LSYS_TITLES = {"plant": "Растение", "bush": "Куст", "veins": "Прожилки", "koch": "Кох (квадратный)",
               "hilbert": "Гильберт", "dragon": "Дракон", "sierpinski": "Серпинский"}


def _expand(axiom, rules, it, cap=400000):
    s = axiom
    for _ in range(int(it)):
        s = "".join(rules.get(ch, ch) for ch in s)
        if len(s) > cap:
            break
    return s


@lru_cache(maxsize=12)
def lsystem_segments(preset, iters, jitter, copies, size, seed):
    """Segments (x0, y0, x1, y1) in tile units, wrapped by the caller. 'fit' presets fill the tile once,
    'scatter' presets are planted `copies` times at random places, turns and sizes."""
    axiom, rules, ang, kind = LSYS[preset]
    s = _expand(axiom, rules, iters)
    rng = np.random.default_rng(seed)
    tj = jitter if kind == "scatter" else 0.0      # exact curves (Hilbert, Koch) keep exact turns: jitter would accumulate
    jitter = jitter if kind == "scatter" else jitter * 0.25
    pts = []; st = []
    x = y = 0.0; h = 90.0
    for ch in s:
        if ch in "FG":
            a = np.radians(h + (rng.normal() * jitter if jitter else 0))
            nx, ny = x + np.cos(a), y + np.sin(a)
            pts.append((x, y, nx, ny)); x, y = nx, ny
        elif ch == "+":
            h += ang + (rng.normal() * tj if tj else 0)
        elif ch == "-":
            h -= ang + (rng.normal() * tj if tj else 0)
        elif ch == "[":
            st.append((x, y, h))
        elif ch == "]":
            x, y, h = st.pop()
    seg = np.array(pts, np.float64)
    if len(seg) == 0:
        return seg.reshape(0, 4)
    lo = np.minimum(seg[:, :2].min(0), seg[:, 2:].min(0)); hi = np.maximum(seg[:, :2].max(0), seg[:, 2:].max(0))
    span = max(hi - lo)
    seg = (seg - np.r_[lo, lo]) / span                          # 0..1 box
    if kind == "fit":
        return seg * 0.98 + 0.01
    out = []
    for _ in range(int(copies)):
        sc = size * (0.7 + 0.6 * rng.random())
        a = rng.random() * 2 * np.pi
        c, s_ = np.cos(a), np.sin(a)
        ox, oy = rng.random(2)
        q = (seg - 0.5) * sc
        x0 = q[:, 0] * c - q[:, 1] * s_ + ox; y0 = q[:, 0] * s_ + q[:, 1] * c + oy
        x1 = q[:, 2] * c - q[:, 3] * s_ + ox; y1 = q[:, 2] * s_ + q[:, 3] * c + oy
        out.append(np.c_[x0, y0, x1, y1])
    return np.vstack(out)


def lines_mask(seg, n, width_px):
    """Wrapped line raster n*n from segments in tile units."""
    from PIL import Image, ImageDraw
    im = Image.new("L", (n, n), 0)
    dr = ImageDraw.Draw(im)
    w = max(1, int(round(width_px)))
    for x0, y0, x1, y1 in seg:
        bx = np.floor(min(x0, x1)); by = np.floor(min(y0, y1))
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                X0, Y0, X1, Y1 = x0 - bx + ox, y0 - by + oy, x1 - bx + ox, y1 - by + oy
                if max(X0, X1) < -0.01 or min(X0, X1) > 1.01 or max(Y0, Y1) < -0.01 or min(Y0, Y1) > 1.01:
                    continue
                dr.line([(X0 * n, Y0 * n), (X1 * n, Y1 * n)], fill=255, width=w)
    return np.asarray(im) > 0


def line_distance(mask):
    from .core import periodic_edt
    return periodic_edt(~mask, pad=max(16, mask.shape[0] // 8))
