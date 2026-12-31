"""TileForge core: periodic noise, height -> normal/AO, seam check, image io. Everything here wraps around the
tile edges, so whatever is built from it tiles by construction."""
import json
import numpy as np
from PIL import Image
from scipy import ndimage


def hex_rgb(c):
    c = c.lstrip("#")
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], np.float64) / 255.0


def pnoise(n, sigma, seed, aniso=(1.0, 1.0)):
    """Periodic smooth noise, zero mean, unit std. sigma in pixels; aniso stretches (y, x)."""
    r = np.random.default_rng(seed).standard_normal((n, n))
    f = ndimage.gaussian_filter(r, (sigma * aniso[0], sigma * aniso[1]), mode="wrap")
    return (f - f.mean()) / (f.std() + 1e-9)


def fbm(n, sigma, seed, octaves=4, gain=0.5, aniso=(1.0, 1.0)):
    out = np.zeros((n, n)); amp = 1.0; tot = 0.0
    for o in range(octaves):
        s = max(sigma / (2 ** o), 0.6)
        out += amp * pnoise(n, s, seed + 101 * o, aniso); tot += amp; amp *= gain
    return out / tot


def sample_wrap(field, ys, xs):
    """Bilinear lookup of a periodic field at float pixel coordinates."""
    n0, n1 = field.shape
    y0 = np.floor(ys).astype(np.int64); x0 = np.floor(xs).astype(np.int64)
    fy = ys - y0; fx = xs - x0
    y0 %= n0; x0 %= n1; y1 = (y0 + 1) % n0; x1 = (x0 + 1) % n1
    return ((field[y0, x0] * (1 - fx) + field[y0, x1] * fx) * (1 - fy)
            + (field[y1, x0] * (1 - fx) + field[y1, x1] * fx) * fy)


def normal_gl(h, strength):
    """OpenGL normal (green up, as Unity) from a periodic height field in 0..1."""
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5 * strength
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5 * strength
    nz = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    return np.stack([-gx * nz, gy * nz, nz], -1) * 0.5 + 0.5


def ao_from_height(h, radius, power=1.0):
    """Cavity AO: how far a pixel sits below its blurred surroundings, at two radii."""
    c = np.zeros_like(h)
    for r, w in ((radius, 0.6), (radius * 3, 0.4)):
        c += w * np.clip(ndimage.gaussian_filter(h, r, mode="wrap") - h, 0, None)
    c /= max(np.percentile(c, 99.5), 1e-6)
    return np.clip(1 - 0.6 * c ** power, 0.3, 1)


def periodic_edt(inside, pad=96):
    """Distance (px) from every True pixel to the nearest False pixel, wrapping around the tile."""
    big = np.pad(inside, pad, mode="wrap")
    d = ndimage.distance_transform_edt(big)
    return d[pad:-pad, pad:-pad]


def seam_ratio(a):
    """Step across the wrap edge relative to typical steps inside (~1 = invisible). Max over both axes."""
    a = a.astype(np.float64)
    if a.ndim == 3:
        a = a[..., :3].mean(-1)
    def one(m):
        edge = np.abs(m[:, 0] - m[:, -1]).mean()
        inner = np.abs(np.diff(m, axis=1)).mean()
        return edge / (inner + 1e-6)
    return round(float(max(one(a), one(a.T))), 2)


def seam_rank(a, axes="xy"):
    """Where the wrap step ranks among the steps between all neighbouring columns/rows, 0..100 (max of both axes),
    each step measured against its own neighbourhood.
    A joint line on the tile edge is legitimate, so a big step is fine as long as steps like it occur inside too;
    above ~99.5 the wrap is an outlier = a visible seam."""
    a = a.astype(np.float64)
    if a.ndim == 3:
        a = a[..., :3].mean(-1)
    from scipy import ndimage

    def one(m):
        steps = np.abs(m - np.roll(m, 1, axis=1)).mean(axis=0)      # step into column i from column i-1, wrap at 0
        # each step against the median of its 12+12 neighbours: a seam stands out from its own surroundings, while
        # detail that merely happens to crowd near the edge (plants, pebbles) does not; joints on the edge rank as before
        fp = np.ones(25); fp[12] = 0
        med = ndimage.median_filter(steps, footprint=fp, mode="wrap")
        ratio = steps / (med + 1e-6 + 0.05 * steps.mean())
        return float((ratio < ratio[0]).mean() * 100)
    r = []
    if "x" in axes:
        r.append(one(a))                                            # left-right join
    if "y" in axes:
        r.append(one(a.T))                                          # top-bottom join
    return round(max(r), 1) if r else 0.0


def save8(a, path):
    Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)).save(path, optimize=True)


def save16(a, path):
    Image.fromarray(np.clip(a * 65535 + 0.5, 0, 65535).astype(np.uint16)).save(path)


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)
