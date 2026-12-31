"""Раскладка кусков сетки на плоскость: numpy и scipy, без видеокарты и Blender.

Вход — точки, уже разделённые швами, и треугольники; каждый кусок должен быть диском (web/seams.js, cutToDisk).
Порядок: круговая раскладка Татта (без выворотов по построению) → «как можно жёстче» (ARAP, Liu и др. 2008) → куски, где
появились вывороты, идут от круга методом SLIM (Rabinovich и др. 2017): он не выворачивает треугольники ни на одном шаге.
Размер на выходе — тот же, что в пространстве, поэтому плотность краски у всех кусков одинаковая.
"""
import json
import struct

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu

THIN = 0.02      # высота вырожденного треугольника: доля его длинной стороны
SLIM_STEPS = 60


def cross2(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def own_mean(values, chart, charts):
    """Среднее по куску, разложенное обратно по точкам: добавка в решателе у каждого куска своя, соседи её не задают."""
    return (np.bincount(chart, values, charts) / np.bincount(chart, minlength=charts).clip(1))[chart]


def rest_shapes(points, faces):
    """Треугольники, положенные на плоскость: стороны (x1, 0) и (x2, y2)."""
    a, b, c = (points[faces[:, k]] for k in range(3))
    e1, e2 = b - a, c - a
    size = np.maximum(np.linalg.norm(e1, axis=1), np.linalg.norm(e2, axis=1)).clip(1e-12)
    x1 = np.maximum(np.linalg.norm(e1, axis=1), size * THIN)
    x2 = np.einsum("ij,ij->i", e1, e2) / x1
    y2 = np.maximum(np.linalg.norm(np.cross(e1, e2), axis=1) / x1, size * THIN)
    return x1, x2, y2


def gradients(rest, faces, count):
    """Разреженные Dx, Dy: производные по плоскости треугольника от значений в точках."""
    x1, x2, y2 = rest
    rows = np.repeat(np.arange(len(faces)), 3)
    dx = np.stack([-1 / x1, 1 / x1, np.zeros_like(x1)], 1)
    dy = np.stack([(x2 - x1) / (x1 * y2), -x2 / (x1 * y2), 1 / y2], 1)
    make = lambda d: sparse.csr_matrix((d.ravel(), (rows, faces.ravel())), shape=(len(faces), count))
    return make(dx), make(dy)


def jacobians(Dx, Dy, uv):
    return np.stack([np.stack([Dx @ uv[:, 0], Dy @ uv[:, 0]], 1), np.stack([Dx @ uv[:, 1], Dy @ uv[:, 1]], 1)], 1)


def solver(A):
    return splu(A.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True})


def rims(faces, count):
    """Краевые рёбра в порядке обхода граней: next[v] — следующая точка края."""
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    key, back = edges[:, 0] * count + edges[:, 1], edges[:, 1] * count + edges[:, 0]
    return edges[~np.isin(key, back)]


def circle(points, faces, chart, charts):
    """Татт: край на окружность по длине, внутренние точки — среднее соседей. Вывороты невозможны."""
    n = len(points)
    border = rims(faces, n)
    follow = np.full(n, -1, np.int64)
    follow[border[:, 0]] = border[:, 1]
    uv, on = np.zeros((n, 2)), np.zeros(n, bool)
    length = np.linalg.norm(points[border[:, 0]] - points[border[:, 1]], axis=1).clip(1e-12)
    step = np.zeros(n)
    step[border[:, 0]] = length
    done = np.zeros(charts, bool)
    for start in border[:, 0]:
        c = chart[start]
        if done[c]:
            continue
        done[c] = True
        loop, v = [], start
        while v >= 0 and not on[v]:
            loop.append(v)
            on[v] = True
            v = follow[v]
        loop = np.array(loop)
        way = np.concatenate([[0], np.cumsum(step[loop] + step[loop].mean() * 0.05)])
        angle = 2 * np.pi * way[:-1] / way[-1]
        uv[loop] = np.stack([np.cos(angle), np.sin(angle)], 1)
    i, j = np.concatenate([faces, np.roll(faces, 1, 1)]).ravel(), np.concatenate([np.roll(faces, 1, 1), faces]).ravel()
    W = sparse.csr_matrix((np.ones(len(i)), (i, j)), shape=(n, n))
    W.data[:] = 1
    inner = np.nonzero(~on)[0]
    if len(inner):
        L = sparse.diags(np.asarray(W.sum(1)).ravel()) - W
        uv[inner] = solver(L[inner][:, inner] + 1e-12 * sparse.eye(len(inner))).solve(-(L[inner][:, on] @ uv[on]))
    return uv


def untangle(uv, faces, bad, on):
    """Смятые места: точки вокруг вывернутых треугольников садятся в середину соседей, остальная раскладка не трогается."""
    n = len(uv)
    ends = np.concatenate([faces, np.roll(faces, 1, 1)]).ravel(), np.concatenate([np.roll(faces, 1, 1), faces]).ravel()
    W = sparse.csr_matrix((np.ones(len(ends[0])), ends), shape=(n, n))
    W.data[:] = 1
    near = np.zeros(n)
    near[faces[bad]] = 1
    for ring in range(6):
        free = np.nonzero((near > 0) & ~on)[0]
        if not len(free):
            break
        new = uv.copy()
        fixed = np.setdiff1d(np.arange(n), free, assume_unique=True)
        rows = W[free]
        new[free] = solver(sparse.diags(np.asarray(rows.sum(1)).ravel() + 1e-9) - rows[:, free]).solve(rows[:, fixed] @ uv[fixed])
        p = new[faces]
        left = cross2(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) <= 0
        if left.sum() < bad.sum():
            uv, bad = new, left
            near[:] = 0
            near[faces[bad]] = 1
        if not bad.any():
            break
        near = near + W @ near
    return uv


def per_chart(values, face_chart, charts):
    return np.bincount(face_chart, values, charts)


def fit_scale(points, faces, uv, face_chart, charts, area):
    """Кусок в плоскости той же площади, что в пространстве."""
    p = uv[faces]
    flat = np.abs(cross2(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])) / 2
    return np.sqrt(per_chart(area, face_chart, charts) / per_chart(flat, face_chart, charts).clip(1e-300))


def turn_only(J):
    """Ближайший поворот к каждой матрице 2×2 (без отражения)."""
    a, b = J[:, 0, 0] + J[:, 1, 1], J[:, 1, 0] - J[:, 0, 1]
    r = np.hypot(a, b).clip(1e-300)
    return np.stack([np.stack([a / r, -b / r], 1), np.stack([b / r, a / r], 1)], 1)


def arap(uv, Dx, Dy, area, chart, charts, steps=40):
    M = sparse.diags(area)
    L = Dx.T @ M @ Dx + Dy.T @ M @ Dy
    soft = 1e-9 * own_mean(L.diagonal(), chart, charts)
    lu = solver(L + sparse.diags(soft))
    for _ in range(steps):
        R = turn_only(jacobians(Dx, Dy, uv))
        uv = np.stack([lu.solve(Dx.T @ (area * R[:, k, 0]) + Dy.T @ (area * R[:, k, 1]) + soft * uv[:, k]) for k in range(2)], 1)
    return uv


def energy(J, area, face_chart, charts, dead=None):
    det = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0]
    size = (J ** 2).sum((1, 2))
    with np.errstate(over="ignore"):
        each = np.where(det > 1e-150, size * (1 + 1 / np.maximum(det, 1e-150) ** 2), np.inf)
    if dead is not None:      # был смят ещё на круге: такой судит только о себе
        each = np.where(dead, 0, each)
    return per_chart(area * each, face_chart, charts)


def slim(uv, faces, rest, face_chart, vert_chart, charts):
    """Куски считаются пачкой; сошедшиеся из неё выходят, и дальше работа идёт только над трудными."""
    uv, live, alive = uv.copy(), np.arange(charts), np.ones(charts, bool)
    steps, state = 0, None
    while len(live) and steps < SLIM_STEPS:
        if state is None:
            pick = np.nonzero(alive[face_chart])[0]
            used, local = np.unique(faces[pick], return_inverse=True)
            local, number = local.reshape(-1, 3), np.cumsum(alive) - 1
            Dx, Dy = gradients(tuple(r[pick] for r in rest), local, len(used))
            area, fc, vc = (rest[0] * rest[2] / 2)[pick], number[face_chart[pick]], number[vert_chart[used]]
            J = jacobians(Dx, Dy, uv[used])
            dead = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0] <= 1e-14
            state = energy(J, area, fc, len(live), dead)
        uv[used], then = slim_step(uv[used], local, Dx, Dy, area, fc, vc, len(live), state, dead)
        with np.errstate(invalid="ignore"):
            gain = np.where(np.isfinite(state), (state - then) / state, np.where(np.isfinite(then), 1.0, 0.0))
        state, steps = then, steps + 1
        done = gain < 2e-3
        if done.sum() * 3 > len(live):
            alive[live[done]] = False
            live, state = live[~done], None
    return uv


def slim_step(uv, faces, Dx, Dy, area, face_chart, vert_chart, charts, now, dead):
    n = len(uv)
    J = jacobians(Dx, Dy, uv)
    U, s, Vt = np.linalg.svd(J)
    s = s.clip(1e-4, 1e4)
    near = np.abs(s - 1) < 1e-4
    w = np.sqrt(np.where(near, 4.0, (s - s ** -3) / np.where(near, 1, s - 1)))
    W, R = np.einsum("nij,nj,nkj->nik", U, w, U), U @ Vt
    root = np.sqrt(np.where(dead, area * 1e-6, area))
    d = lambda v, D: sparse.diags(root * v) @ D
    A = sparse.bmat([[d(W[:, i, 0], D), d(W[:, i, 1], D)] for i in range(2) for D in (Dx, Dy)]).tocsr()
    WR = W @ R
    rhs = np.concatenate([root * WR[:, i, k] for i in range(2) for k in range(2)])
    N = A.T @ A
    soft = np.concatenate([1e-7 * own_mean(N.diagonal()[k * n:(k + 1) * n], vert_chart, charts) for k in range(2)])
    way = solver(N + sparse.diags(soft)).solve(A.T @ rhs + soft * uv.T.ravel()).reshape(2, n).T - uv
    # насколько можно сдвинуться, пока ни один треугольник куска не схлопнулся
    p, q = uv[faces], way[faces]
    e, f, de, df = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0], q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    a, b, c = cross2(de, df), cross2(e, df) + cross2(de, f), cross2(e, f)
    disc = b * b - 4 * a * c
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.sqrt(np.maximum(disc, 0))
        k = -0.5 * (b + np.where(b >= 0, r, -r))
        roots = np.stack([k / a, c / k], 1)
    roots = np.where(np.isfinite(roots) & (roots > 0) & ((disc >= 0) & ~dead)[:, None], roots, np.inf).min(1)
    top = np.full(charts, np.inf)
    np.minimum.at(top, face_chart, roots)
    t = np.minimum(1.0, 0.9 * top)
    for _ in range(12):
        then = energy(jacobians(Dx, Dy, uv + way * t[vert_chart][:, None]), area, face_chart, charts, dead)
        worse = ~(then <= now)
        if not worse.any():
            break
        t = np.where(worse, t / 2, t)
    t = np.where(worse, 0, t)
    return uv + way * t[vert_chart][:, None], np.where(worse, now, then)


def scatter(uv, used, part):
    out = uv.copy()
    out[used] = part
    return out


def crumple(J):
    """Насколько треугольник далёк от своей формы: 1 — лёг без искажений, вывернутый — бесконечность."""
    s = np.linalg.svd(J, compute_uv=False)
    return np.where(np.linalg.det(J) > 0, np.maximum(s[:, 0], 1 / s[:, 1].clip(1e-9)), np.inf)


def flatten(points, faces, quick=False):
    """points (n, 3), faces (m, 3) → uv (n, 2), отчёт по кускам, растяжения каждого треугольника (наибольшее, наименьшее).

    quick — проба при поиске швов: понять, ляжет ли кусок, без доводки выворотов."""
    points, faces = np.asarray(points, np.float64), np.asarray(faces, np.int64)
    n = len(points)
    size = np.linalg.norm(points.max(0) - points.min(0)) or 1.0
    points = points / size
    links = sparse.csr_matrix((np.ones(len(faces) * 2), (np.concatenate([faces[:, 0], faces[:, 1]]), np.concatenate([faces[:, 1], faces[:, 2]]))), shape=(n, n))
    charts, vert_chart = connected_components(links, directed=False)
    face_chart = vert_chart[faces[:, 0]]
    rest = rest_shapes(points, faces)
    area = rest[0] * rest[2] / 2
    Dx, Dy = gradients(rest, faces, n)
    start = circle(points, faces, vert_chart, charts)
    start = start * fit_scale(points, faces, start, face_chart, charts, area)[vert_chart][:, None]
    uv = arap(start, Dx, Dy, area, vert_chart, charts, 14 if quick else 40)
    det = np.linalg.det(jacobians(Dx, Dy, uv))
    real = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])      # схлопнутый треугольник вывернуться не может
    if (det[real] <= 0).any() and not quick:
        on = np.zeros(n, bool)
        on[rims(faces[real], n).ravel()] = True
        uv = untangle(uv, faces[real], det[real] <= 0, on)
        det = np.linalg.det(jacobians(Dx, Dy, uv))
    lost = per_chart(area * ((det <= 0) & real), face_chart, charts) / per_chart(area, face_chart, charts).clip(1e-300)
    flipped = lost > 1e-3
    # куски, где смято больше тысячной доли, начинают заново от круга и дальше не выворачиваются
    if flipped.any() and not quick:
        pick = np.nonzero(flipped[face_chart])[0]
        used, local = np.unique(faces[pick], return_inverse=True)
        local = local.reshape(-1, 3)
        number = np.cumsum(flipped) - 1
        part = slim(start[used], local, tuple(r[pick] for r in rest), number[face_chart[pick]], number[vert_chart[used]], int(flipped.sum()))
        was, now = (per_chart(area * np.minimum(crumple(jacobians(Dx, Dy, v)), 50), face_chart, charts) for v in (uv, scatter(uv, used, part)))
        better = now < was
        keep = better[vert_chart[used]]
        uv[used[keep]] = part[keep]
    J = jacobians(Dx, Dy, uv)
    s = np.linalg.svd(J, compute_uv=False)
    det = np.linalg.det(J)
    report = {"charts": int(charts), "restarted": int(flipped.sum()), "flipped": int(((det <= 0) & real).sum())}
    return uv * size, report, s, face_chart


def serve(body):
    """Двоичный обмен: число точек, число граней, проба ли это, точки f32, грани u32 → длина отчёта, отчёт JSON, uv f32, растяжения f32, куски u32."""
    n, m, quick = struct.unpack_from("<III", body)
    if len(body) != 12 + n * 12 + m * 12 or not n or not m:
        raise ValueError("неверный размер сетки")
    points = np.frombuffer(body, "<f4", n * 3, 12).reshape(-1, 3)
    faces = np.frombuffer(body, "<u4", m * 3, 12 + n * 12).reshape(-1, 3)
    if faces.max() >= n or not np.isfinite(points).all():
        raise ValueError("сетка повреждена")
    uv, report, stretch, chart = flatten(points, faces, bool(quick))
    head = json.dumps(report).encode()
    head += b" " * (-len(head) % 4)
    return struct.pack("<I", len(head)) + head + uv.astype("<f4").tobytes() + stretch.astype("<f4").tobytes() + chart.astype("<u4").tobytes()


if __name__ == "__main__":      # python uv_flatten.py вход выход — тот же обмен файлами
    import sys
    from pathlib import Path
    Path(sys.argv[2]).write_bytes(serve(Path(sys.argv[1]).read_bytes()))
