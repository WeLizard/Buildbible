"""Seamless toolkit: make any picture tile, or synthesise a new tile from a sample.

periodic_component  Moisan's periodic + smooth decomposition (exact, FFT Poisson): removes the border jump
heal                offset by half, then Poisson seam healing: gradients across the moved seam are dropped and
                    the image is re-integrated on the torus (FFT), so the seam disappears with minimal change
adsn                Gaussian texture from a sample (asymptotic discrete spot noise, Galerne-Gousseau-Morel):
                    same spectrum and colours, new arrangement, periodic by construction
quilt               image quilting (Efros-Freeman) on the torus: blocks with minimum-error boundary cuts,
                    the last row/column also cut against the first, so the result wraps
graphcut            GraphCut synthesis (Kwatra et al.): patches placed on the torus, the seam is a true minimum
                    cut (max-flow) through the whole overlap, then random refinement patches
All take and return float RGB arrays in 0..1.
"""
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_flow, breadth_first_order


def _poisson_periodic(div):
    """Solve lap(f) = div on the torus (FFT, discrete 5-point Laplacian)."""
    n0, n1 = div.shape[:2]
    ky = 2 * np.cos(2 * np.pi * np.fft.fftfreq(n0))[:, None] - 2
    kx = 2 * np.cos(2 * np.pi * np.fft.fftfreq(n1))[None, :] - 2
    den = ky + kx
    den[0, 0] = 1
    out = np.empty_like(div)
    for c in range(div.shape[2]):
        F = np.fft.fft2(div[..., c]) / den
        F[0, 0] = 0
        out[..., c] = np.real(np.fft.ifft2(F))
    return out


def _mirror_ext(u, axes):
    """Even (mirror) extension along the axes that must NOT become periodic: on the doubled torus the picture is
    continuous across them, so a torus solver works there as a Neumann solver and leaves that border alone."""
    if "y" not in axes:
        u = np.concatenate([u, u[::-1]], 0)
    if "x" not in axes:
        u = np.concatenate([u, u[:, ::-1]], 1)
    return u


def periodic_component(img, axes="xy"):
    """Moisan 2011: u = p + s, p periodic, s smooth; returns p (the tileable image). axes: which borders to join
    ("xy", "x" = left-right only, "y" = top-bottom only)."""
    u = img.astype(np.float64)
    if u.ndim == 2:
        u = u[..., None]
    n0, n1 = u.shape[:2]
    e = _mirror_ext(u, axes)
    v = np.zeros_like(e)
    v[0] += e[-1] - e[0]; v[-1] += e[0] - e[-1]
    v[:, 0] += e[:, -1] - e[:, 0]; v[:, -1] += e[:, 0] - e[:, -1]
    s = _poisson_periodic(v)                                # periodic lap(s) = v, so lap_per(p) = lap_inner(u)
    s -= s.mean((0, 1))
    p = (e - s)[:n0, :n1]
    return np.clip(p if img.ndim == 3 else p[..., 0], 0, 1)


def heal(img, band=0, axes="xy"):
    """Offset by half and heal the moved seam by Poisson re-integration (gradients across it are dropped).
    axes: which borders to join; along the other axis the picture is neither shifted nor joined."""
    u = img.astype(np.float64)
    n0, n1 = u.shape[:2]
    e = _mirror_ext(u, axes)
    N0, N1 = e.shape[:2]
    r = e
    if "y" in axes:
        r = np.roll(r, N0 // 2, 0)
    if "x" in axes:
        r = np.roll(r, N1 // 2, 1)
    gx = np.roll(r, -1, 1) - r; gy = np.roll(r, -1, 0) - r
    cx = N1 // 2 - 1; cy = N0 // 2 - 1                      # the old border now sits between cx | cx+1
    b = max(0, int(band))
    # gradients across the moved seam (and a band around it) are dropped: the band is filled by the smoothest
    # surface that matches both sides
    if "x" in axes:
        gx[:, cx - b:cx + b + 1] = 0
    if "y" in axes:
        gy[cy - b:cy + b + 1, :] = 0
    div = gx - np.roll(gx, 1, 1) + gy - np.roll(gy, 1, 0)
    f = _poisson_periodic(div)
    f += r.mean((0, 1)) - f.mean((0, 1))
    return np.clip(f[:n0, :n1], 0, 1)


def make_tileable(img, axes="xy", method="poisson", band=2):
    """Any picture -> seamless along `axes` ("xy", "x", "y"). method: poisson (Moisan) or heal (offset + Poisson)."""
    if method == "heal":
        return heal(img, band, axes)
    return periodic_component(img, axes)


def adsn(sample, n, scale, seed):
    """Gaussian texture (ADSN) n*n from a sample shown at `scale` of the tile (texton size)."""
    from PIL import Image
    s = int(np.clip(round(n * scale), 8, n))
    im = Image.fromarray((np.clip(sample, 0, 1) * 255).astype(np.uint8)).resize((s, s), Image.LANCZOS)
    ex = np.asarray(im, np.float64) / 255.0
    m = ex.mean((0, 1))
    t = ex - m
    # soft window against the hard texton border
    w1 = np.minimum(1, np.minimum(np.arange(s), np.arange(s)[::-1]) / max(1, s * 0.08))
    win = np.outer(w1, w1)
    t = t * win[..., None] / np.sqrt((win ** 2).sum())
    canvas = np.zeros((n, n, 3)); canvas[:s, :s] = t
    rng = np.random.default_rng(seed)
    W = np.fft.fft2(rng.standard_normal((n, n)))
    out = np.stack([np.real(np.fft.ifft2(np.fft.fft2(canvas[..., c]) * W)) for c in range(3)], -1) + m
    return np.clip(out, 0, 1)


def _best_patch(sample, B, old, mask, rng, tries=60, tol=0.1):
    S = sample.shape[0]
    ys = rng.integers(0, S - B + 1, tries); xs = rng.integers(0, S - B + 1, tries)
    errs = []
    for y, x in zip(ys, xs):
        p = sample[y:y + B, x:x + B]
        errs.append(((p - old) ** 2).sum(-1)[mask].mean() if mask.any() else 0.0)
    errs = np.array(errs)
    ok = np.flatnonzero(errs <= errs.min() * (1 + tol) + 1e-12)
    k = rng.choice(ok)
    return sample[ys[k]:ys[k] + B, xs[k]:xs[k] + B]


def _dp_cut(err):
    """Minimum vertical path through err (h, w); returns per-row column of the cut."""
    h, w = err.shape
    E = err.copy()
    for i in range(1, h):
        l = np.r_[np.inf, E[i - 1, :-1]]; r = np.r_[E[i - 1, 1:], np.inf]
        E[i] += np.minimum(np.minimum(l, E[i - 1]), r)
    path = np.zeros(h, np.int64)
    path[-1] = int(np.argmin(E[-1]))
    for i in range(h - 2, -1, -1):
        j = path[i + 1]
        lo, hi = max(0, j - 1), min(w, j + 2)
        path[i] = lo + int(np.argmin(E[i, lo:hi]))
    return path


def _ensure_size(sample, B):
    from PIL import Image
    if sample.shape[0] >= B + 4:
        return sample
    k = (B + 4) / sample.shape[0]
    im = Image.fromarray((sample * 255).astype(np.uint8)).resize((int(sample.shape[1] * k) + 1, int(sample.shape[0] * k) + 1), Image.LANCZOS)
    return np.asarray(im, np.float64) / 255.0


def quilt(sample, n, block, overlap, seed):
    """Image quilting on the torus with minimum-error cuts (left/top, and right/bottom where it wraps)."""
    rng = np.random.default_rng(seed)
    nb = max(2, int(round(n / max(block - overlap, 4))))
    step = n / nb
    B = int(np.ceil(step)) + overlap
    sample = _ensure_size(sample, B)
    out = np.zeros((n, n, 3)); filled = np.zeros((n, n), bool)
    for bj in range(nb):
        for bi in range(nb):
            y0 = int(round(bj * step)); x0 = int(round(bi * step))
            yi = (np.arange(B) + y0) % n; xi = (np.arange(B) + x0) % n
            old = out[np.ix_(yi, xi)]; fm = filled[np.ix_(yi, xi)]
            p = _best_patch(sample, B, old, fm, rng)
            take = np.ones((B, B), bool)
            err = ((p - old) ** 2).sum(-1)
            if fm[:, :overlap].all():                      # left overlap
                c = _dp_cut(err[:, :overlap]); take[:, :overlap] &= np.arange(overlap)[None, :] > c[:, None]
            if fm[:overlap, :].all():                      # top overlap
                c = _dp_cut(err[:overlap, :].T); take[:overlap, :] &= (np.arange(overlap)[:, None] > c[None, :])
            if fm[:, -overlap:].all() and bi == nb - 1:    # wraps onto the first column
                c = _dp_cut(err[:, -overlap:]); take[:, -overlap:] &= np.arange(overlap)[None, :] < c[:, None]
            if fm[-overlap:, :].all() and bj == nb - 1:    # wraps onto the first row
                c = _dp_cut(err[-overlap:, :].T); take[-overlap:, :] &= (np.arange(overlap)[:, None] < c[None, :])
            take |= ~fm
            blk = np.where(take[..., None], p, old)
            out[np.ix_(yi, xi)] = blk; filled[np.ix_(yi, xi)] = True
    return np.clip(out, 0, 1)


def _mincut(A, Bp, src, snk):
    """Graph cut between old A and new Bp on a window: src pixels must take Bp, snk pixels keep A.
    Returns bool mask of pixels that take Bp (Kwatra's matching cost on 4-neighbour edges)."""
    h, w = A.shape[:2]
    d = np.sqrt(((A - Bp) ** 2).sum(-1))
    idx = np.arange(h * w).reshape(h, w)
    S, T = h * w, h * w + 1
    rows, cols, caps = [], [], []
    for (a, b, ca) in ((idx[:, :-1], idx[:, 1:], d[:, :-1] + d[:, 1:]), (idx[:-1, :], idx[1:, :], d[:-1, :] + d[1:, :])):
        c = (ca.ravel() * 1000).astype(np.int64) + 1
        rows += [a.ravel(), b.ravel()]; cols += [b.ravel(), a.ravel()]; caps += [c, c]
    big = 10 ** 9
    s_idx = idx[src]; t_idx = idx[snk]
    rows += [np.full(len(s_idx), S), t_idx]; cols += [s_idx, np.full(len(t_idx), T)]
    caps += [np.full(len(s_idx), big), np.full(len(t_idx), big)]
    r = np.concatenate(rows); c = np.concatenate(cols); cap = np.concatenate(caps).astype(np.int32)
    g = csr_matrix((cap, (r, c)), shape=(h * w + 2, h * w + 2))
    g.sum_duplicates()
    f = maximum_flow(g, S, T, method="dinic").flow
    res = g - f
    res.data[res.data < 0] = 0
    res.eliminate_zeros()
    reach = breadth_first_order(res, S, directed=True, return_predecessors=False)
    m = np.zeros(h * w + 2, bool); m[reach] = True
    return m[:h * w].reshape(h, w)


def graphcut(sample, n, patch, seed, refine=40):
    """GraphCut texture synthesis on the torus: raster placement with min-cut seams, then refinement patches."""
    rng = np.random.default_rng(seed)
    P = int(patch)
    sample = _ensure_size(sample, P)
    S0, S1 = sample.shape[:2]
    ov = max(4, P // 4)
    nb = max(2, int(round(n / (P - ov))))
    step = n / nb
    out = np.zeros((n, n, 3)); filled = np.zeros((n, n), bool)
    Pw = int(np.ceil(step)) + ov
    def place(y0, x0, B, refine_mode=False):
        yi = (np.arange(B) + y0) % n; xi = (np.arange(B) + x0) % n
        old = out[np.ix_(yi, xi)]; fm = filled[np.ix_(yi, xi)]
        p = _best_patch(sample, B, old, fm, rng, tries=40 if not refine_mode else 20)
        if not fm.any():
            take = np.ones((B, B), bool)
        else:
            src = ~fm.copy()
            if refine_mode:
                c = B // 3; src[c:B - c, c:B - c] = True
            snk = fm.copy()
            snk[1:-1, 1:-1] = False if refine_mode else snk[1:-1, 1:-1]
            if not refine_mode:
                # pixels already filled and far from the unfilled part keep the old value
                from scipy import ndimage
                far = ndimage.distance_transform_edt(fm) > ov
                snk = fm & far
                src = ~fm
            snk &= ~src
            take = _mincut(old, p, src, snk) if (src.any() and snk.any()) else ~fm
        out[np.ix_(yi, xi)] = np.where(take[..., None], p, old)
        filled[np.ix_(yi, xi)] = True
    for bj in range(nb):
        for bi in range(nb):
            place(int(round(bj * step)), int(round(bi * step)), Pw)
    for _ in range(int(refine)):
        place(int(rng.integers(0, n)), int(rng.integers(0, n)), P, refine_mode=True)
    return np.clip(out, 0, 1)
