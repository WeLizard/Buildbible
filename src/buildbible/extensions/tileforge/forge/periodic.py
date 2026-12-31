"""Shared helpers for mosaics: pictures, stable per-piece randoms, connected regions on the torus, polygon rasters.

Everything respects the wrap of the tile, so layouts built on it tile by construction."""
import io, os, zipfile
from pathlib import Path, PurePosixPath
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

PROJECT = None          # base dir for relative picture paths (set by the server / CLI from --project)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # the TileForge folder: forge/samples/...


def resolve(path):
    """Resolve only uploaded project images or the three bundled TileForge samples.

    The standalone app allowed absolute paths and the process working folder.
    BuildBible deliberately keeps the embedded editor inside its own inputs.
    """
    if not isinstance(path, str) or not path or "\\" in path or "\x00" in path:
        return None
    rel = PurePosixPath(path)
    if not rel.parts or rel.is_absolute() or any(part in ("", ".", "..") for part in rel.parts) or ":" in rel.parts[0]:
        return None
    samples = {
        ("forge", "samples", "grass.jpg"),
        ("forge", "samples", "gravel.jpg"),
        ("forge", "samples", "landscape.jpg"),
    }
    parts = rel.parts
    if parts in samples:
        base = Path(ROOT).resolve()
    elif len(parts) == 3 and parts[:2] == ("tileforge", "inputs") and parts[2].endswith(".png") and PROJECT:
        base = Path(PROJECT).resolve()
    else:
        return None
    cursor = base
    for part in parts:
        cursor = cursor / part
        if cursor.is_symlink():
            return None
    target = cursor.resolve()
    if target == base or base not in target.parents or not target.is_file():
        return None
    return str(target)


_RGB_CACHE = {}


def _open_rgb(path):
    if path.lower().endswith(".zip"):
        z = zipfile.ZipFile(path)
        k = next(n for n in z.namelist() if "_COL_" in n)
        im = Image.open(io.BytesIO(z.read(k)))
    else:
        im = Image.open(path)
    return im.convert("RGB")


def _crop(im, aspect, fit):
    """Crop to width/height = aspect (cover: centre, top: upper part); stretch keeps the whole picture."""
    if fit == "stretch":
        return im
    w, h = im.size
    if abs(w / h - aspect) < 1e-3:
        return im
    if w / h > aspect:
        cw = int(round(h * aspect)); l = (w - cw) // 2
        return im.crop((l, 0, l + cw, h))
    ch = int(round(w / aspect)); t = 0 if fit == "top" else (h - ch) // 2
    return im.crop((0, t, w, t + ch))


def load_rgb(path, size, fit="cover", axes="none", seam="poisson", band=2):
    """Picture as float RGB size*size in 0..1, made seamless along `axes` ("xy", "x" = left-right, "y" = top-bottom,
    "none" = as is). A PBRgen zip gives its colour map. fit: cover (crop the centre), top (crop, keep the top),
    stretch. seam: poisson (Moisan periodic component: the border jump is removed by a smooth correction),
    heal (offset by half, the moved seam re-integrated by Poisson), mirror (the picture and its mirror image).
    Cached by path, mtime, size and all options."""
    size = int(size)
    key = (path, os.path.getmtime(path), size, fit, axes, seam, int(band))
    if key in _RGB_CACHE:
        return _RGB_CACHE[key]
    im = _open_rgb(path)
    if axes in ("x", "y", "xy") and seam == "mirror":
        hw = size // 2 if "x" in axes else size; hh = size // 2 if "y" in axes else size
        a = np.asarray(_crop(im, hw / hh, fit).resize((hw, hh), Image.LANCZOS), np.float64) / 255.0
        if "x" in axes:
            a = np.concatenate([a, a[:, ::-1]], 1)
        if "y" in axes:
            a = np.concatenate([a, a[::-1]], 0)
        a = np.asarray(Image.fromarray((a * 255 + 0.5).astype(np.uint8)).resize((size, size), Image.LANCZOS), np.float64) / 255.0
    else:
        a = np.asarray(_crop(im, 1.0, fit).resize((size, size), Image.LANCZOS), np.float64) / 255.0
        if axes in ("x", "y", "xy"):
            from . import seamless
            a = seamless.make_tileable(a, axes, seam, band)
    if len(_RGB_CACHE) > 12:
        _RGB_CACHE.clear()
    _RGB_CACHE[key] = a
    return a


def hash_random(keys, seed, count=16):
    """Deterministic uniform randoms per integer key (splitmix64). They do not depend on which other pieces exist,
    so a piece keeps its colour at any render size."""
    k = np.asarray(keys).astype(np.uint64)
    out = np.empty((len(k), count))
    with np.errstate(over="ignore"):
        for i in range(count):
            salt = np.uint64((int(seed) * 0x632BE59BD9B4E019 + (i + 1) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF)
            z = k * np.uint64(0x9E3779B97F4A7C15) + salt
            z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
            z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
            z = z ^ (z >> np.uint64(31))
            out[:, i] = (z >> np.uint64(11)).astype(np.float64) / float(1 << 53)
    return out


def periodic_components(classes, line=None):
    """Connected regions of equal class on the torus (4-connectivity) that do not cross `line` pixels.
    Line pixels join the nearest region. Returns (labels 0..k-1, k)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    lab = -np.ones(classes.shape, np.int64)
    total = 0
    free = np.ones(classes.shape, bool) if line is None else ~line
    for c in np.unique(classes[free]):
        m = free & (classes == c)
        l, k = ndimage.label(m)
        lab[m] = l[m] - 1 + total
        total += k
    if total == 0:
        return np.zeros(classes.shape, np.int64), 1
    # glue regions across the wrap edges
    a = np.r_[lab[:, 0], lab[0, :]]; b = np.r_[lab[:, -1], lab[-1, :]]
    ca = np.r_[classes[:, 0], classes[0, :]]; cb = np.r_[classes[:, -1], classes[-1, :]]
    ok = (a >= 0) & (b >= 0) & (ca == cb)                  # only regions of the same class meet across the edge
    a, b = a[ok], b[ok]
    g = coo_matrix((np.ones(len(a)), (a, b)), shape=(total, total))
    k, comp = connected_components(g, directed=False)
    out = np.where(lab >= 0, comp[np.maximum(lab, 0)], -1)
    if (out < 0).any():
        pad = 12
        big = np.pad(out, pad, mode="wrap")
        _, idx = ndimage.distance_transform_edt(big < 0, return_indices=True)
        filled = big[idx[0], idx[1]][pad:-pad, pad:-pad]
        out = np.where(out < 0, filled, out)
    return out, k


def component_centres(labels, k):
    """Circular-mean centre (u, v in 0..1) and pixel count of every region on the torus."""
    n0, n1 = labels.shape
    flat = labels.ravel()
    cnt = np.maximum(np.bincount(flat, minlength=k), 1)
    res = []
    for axis, size in ((1, n1), (0, n0)):
        ang = 2 * np.pi * (np.arange(size) + 0.5) / size
        shape = (1, size) if axis == 1 else (size, 1)
        w = np.broadcast_to(np.cos(ang).reshape(shape), labels.shape).ravel()
        c = np.bincount(flat, w, minlength=k) / cnt
        w = np.broadcast_to(np.sin(ang).reshape(shape), labels.shape).ravel()
        s = np.bincount(flat, w, minlength=k) / cnt
        res.append((np.arctan2(s, c) / (2 * np.pi)) % 1.0)
    return res[0], res[1], cnt


def unwrap_shifts(labels, k):
    """Unwrap every region of a torus label map into the plane.
    Returns per-pixel integer tile shifts (sx, sy) so that x + sx*W and y + sy*H are continuous inside a region,
    and per-region flags (wind_x, wind_y): the region closes on itself around the tile along that axis, so no
    continuous local coordinate exists there (a background joining all four edges, a stripe crossing the tile)."""
    from collections import deque
    from skimage.measure import label as sk_label
    sub = sk_label(labels, background=-1, connectivity=1) - 1          # plane regions, no wrap
    m = int(sub.max()) + 1
    comp_of = np.zeros(m, np.int64)
    comp_of[sub.ravel()] = labels.ravel()
    edges = []                                                          # (a, b, dx, dy): a sits at b + (dx, dy)
    same = labels[:, 0] == labels[:, -1]
    for a, b in set(zip(sub[same, 0].tolist(), sub[same, -1].tolist())):
        edges.append((a, b, 1, 0))
    same = labels[0, :] == labels[-1, :]
    for a, b in set(zip(sub[0, same].tolist(), sub[-1, same].tolist())):
        edges.append((a, b, 0, 1))
    adj = [[] for _ in range(m)]
    for a, b, dx, dy in edges:
        adj[b].append((a, dx, dy)); adj[a].append((b, -dx, -dy))
    sx = np.zeros(m, np.int64); sy = np.zeros(m, np.int64); seen = np.zeros(m, bool)
    wind_x = np.zeros(k, bool); wind_y = np.zeros(k, bool)
    for s0 in range(m):
        if seen[s0]:
            continue
        seen[s0] = True
        q = deque([s0])
        while q:
            s = q.popleft()
            for t, dx, dy in adj[s]:
                if not seen[t]:
                    seen[t] = True; sx[t] = sx[s] + dx; sy[t] = sy[s] + dy; q.append(t)
                else:
                    if sx[t] != sx[s] + dx:
                        wind_x[comp_of[s]] = True
                    if sy[t] != sy[s] + dy:
                        wind_y[comp_of[s]] = True
    return sx[sub], sy[sub], wind_x, wind_y


def raster_polys(polys, W, H, res, lines=None, line_px=2, wrap=True):
    """Label raster of a periodic W*H domain: pixel = index of the polygon covering it (copies across the wrap
    are drawn too unless wrap=False, for lists that already hold every copy touching the domain). Optional `lines` (list of segments ((x0,y0),(x1,y1))) go to a second boolean raster.
    Returns (labels RH*RW int64, line mask or None, RW, RH)."""
    RW = max(8, int(round(res * W / max(W, H)))); RH = max(8, int(round(res * H / max(W, H))))
    kx = RW / W; ky = RH / H
    img = Image.new("I", (RW, RH), 0)
    dr = ImageDraw.Draw(img)
    offs = (-W, 0.0, W) if wrap else (0.0,)
    offy = (-H, 0.0, H) if wrap else (0.0,)
    for i, P in enumerate(polys):
        P = np.asarray(P, np.float64)
        lo = P.min(0); hi = P.max(0)
        for ox in offs:
            for oy in offy:
                if hi[0] + ox < 0 or lo[0] + ox > W or hi[1] + oy < 0 or lo[1] + oy > H:
                    continue
                dr.polygon([((x + ox) * kx, (y + oy) * ky) for x, y in P], fill=i + 1)
    lab = np.asarray(img, np.int64) - 1
    if (lab < 0).any():
        pad = 6
        big = np.pad(lab, pad, mode="wrap")
        _, idx = ndimage.distance_transform_edt(big < 0, return_indices=True)
        lab = big[idx[0], idx[1]][pad:-pad, pad:-pad]
    mask = None
    if lines is not None:
        li = Image.new("L", (RW, RH), 0)
        dl = ImageDraw.Draw(li)
        w = max(1, int(round(line_px)))
        for (x0, y0), (x1, y1) in lines:
            for ox in (-W, 0.0, W):
                for oy in (-H, 0.0, H):
                    if max(x0, x1) + ox < -1 or min(x0, x1) + ox > W + 1 or max(y0, y1) + oy < -1 or min(y0, y1) + oy > H + 1:
                        continue
                    dl.line([((x0 + ox) * kx, (y0 + oy) * ky), ((x1 + ox) * kx, (y1 + oy) * ky)], fill=255, width=w)
        mask = np.asarray(li) > 0
    return lab, mask, RW, RH


def lookup(raster, X, Y, W, H):
    """Nearest sample of a periodic W*H raster at domain coordinates X, Y (arrays)."""
    RH, RW = raster.shape
    ix = np.floor((X % W) / W * RW).astype(np.int64) % RW
    iy = np.floor((Y % H) / H * RH).astype(np.int64) % RH
    return raster[iy, ix]


_DILATED = {}


def lookup_lines(mask, X, Y, W, H, half):
    """Line mask sampled as an OR over a +-half (domain units) square, so lines thinner than an output pixel still
    come out unbroken and separate the regions on both sides. The OR is done once on the raster (a wrapped
    dilation), then every pixel needs a single lookup."""
    RH, RW = mask.shape
    dx = int(np.ceil(half / W * RW - 1e-9)); dy = int(np.ceil(half / H * RH - 1e-9))
    key = (id(mask), mask.shape, dx, dy)
    m = _DILATED.get(key)
    if m is None or m[0] is not mask:
        d = mask.copy()
        for s in range(1, dx + 1):
            d |= np.roll(mask, s, 1) | np.roll(mask, -s, 1)
        e = d.copy()
        for s in range(1, dy + 1):
            e |= np.roll(d, s, 0) | np.roll(d, -s, 0)
        if len(_DILATED) > 8:
            _DILATED.clear()
        _DILATED[key] = m = (mask, e)
    return lookup(m[1], X, Y, W, H)
