"""Краска по рельефу: где рисунок съехал с детали или на неё попала краска соседа.

Кадр — квадрат N×N одной камеры: цвет, нормаль, глубина, маска; строка 0 — верх. От каждой ступени рельефа (край детали,
складка, перепад глубины) взгляд идёт вглубь поверхности. Если сразу за ступенью лежит полоса цвета соседа, а дальше — свой
цвет, то граница краски стоит не на месте: до неё d пикселей. По многим таким замерам строится плавное поле сдвига, которое
не переходит через ступени, поэтому детали не тянут друг друга.
"""
import json

import cv2
import numpy as np
from scipy import ndimage, sparse
from scipy.sparse.linalg import cg
from scipy.spatial import cKDTree

REACH = 0.014        # дальше этой доли кадра краска не ищется: там уже не ошибка, а рисунок
CREASE = 32          # угол складки, градусы
SAME, OTHER = 13, 22      # полоса похожа на соседа ближе, чем SAME; своё отличается от соседа дальше, чем OTHER (ΔE)
SHARP = 5                 # граница краски не шире стольких пикселей


def lab(rgb):
    return cv2.cvtColor(rgb[..., :3].astype(np.float32) / 255, cv2.COLOR_RGB2LAB)


def steps(normal, depth, mask, pixel):
    """Ступени рельефа: где поверхность ломается или уходит вглубь, и отдельно — где именно уходит вглубь.

    pixel — размер пикселя в мерах глубины.
    """
    n = normal / np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1e-6)
    out, deep = np.zeros(mask.shape, bool), np.zeros(mask.shape, bool)
    for axis in (0, 1):
        a = [slice(None)] * 2; b = [slice(None)] * 2
        a[axis], b[axis] = slice(0, -1), slice(1, None)
        a, b = tuple(a), tuple(b)
        slope = np.minimum(np.abs(n[a][..., 1 - axis]) / np.maximum(np.abs(n[a][..., 2]), 0.08), np.abs(n[b][..., 1 - axis]) / np.maximum(np.abs(n[b][..., 2]), 0.08))
        jump = np.abs(depth[a] - depth[b]) > pixel * (2.5 + 2 * slope)
        bend = (n[a] * n[b]).sum(-1) < np.cos(np.radians(CREASE))
        edge = (jump | bend) & (mask[a] | mask[b]) | (mask[a] != mask[b])
        cliff = jump & (mask[a] | mask[b])
        out[a] |= edge; out[b] |= edge & jump
        deep[a] |= cliff; deep[b] |= cliff
    return out, deep


def pinholes(normal, depth, mask, pixel):
    """Щели сетки тоньше пикселя: сквозь них видны отдельные точки того, что внутри. Это не ступень — поверхность с обеих сторон одна.

    Такая точка дальше обоих соседей, а соседи на одном уровне. Сплошная линия из таких точек — настоящий паз, он остаётся.
    Возвращает нормаль, глубину и маску без дырок и сами дырки.
    """
    tilt = np.hypot(normal[..., 0], normal[..., 1]) / np.maximum(np.abs(normal[..., 2]), 0.08)
    hole, from_ = np.zeros(mask.shape, bool), np.zeros((*mask.shape, 2), int)
    mid = (slice(1, -1), slice(1, -1))
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a, b = ((slice(1 + s * dy, mask.shape[0] - 1 + s * dy), slice(1 + s * dx, mask.shape[1] - 1 + s * dx)) for s in (-1, 1))
        level = np.abs(depth[a] - depth[b]) < pixel * (5 + 4 * np.minimum(tilt[a], tilt[b]))
        alike = (normal[a] * normal[b]).sum(-1) > np.cos(np.radians(CREASE))
        here = mask[a] & mask[b] & level & alike & (depth[mid] - np.maximum(depth[a], depth[b]) > pixel * 2.5) & ~hole[mid]
        hole[mid] |= here; from_[mid][here] = (-dy, -dx)
    of, count = ndimage.label(hole, np.ones((3, 3)))
    if not count:
        return normal, depth, mask, hole
    hole &= np.bincount(of.ravel())[of] <= 6
    y, x = np.nonzero(hole)
    normal, depth, mask = normal.copy(), depth.copy(), mask.copy()
    source = y + from_[y, x, 0], x + from_[y, x, 1]
    normal[y, x], depth[y, x], mask[y, x] = normal[source], depth[source], True
    return normal, depth, mask, hole


def shade_of(a, b):
    """Правда там, где b — та же краска, что a, только светлее или темнее: такую границу рисует свет, а не краска."""
    if not len(a):
        return np.zeros(0, bool)
    to = lambda c: np.maximum(cv2.cvtColor(c[None].astype(np.float32), cv2.COLOR_LAB2RGB)[0], 0.02) ** 2.2
    one, two = to(a), to(b)
    ratio = (one * two).sum(-1) / np.maximum((one * one).sum(-1), 1e-9)
    same = np.clip(one * ratio[:, None], 0, 1) ** (1 / 2.2)
    return (ratio > 0.3) & (ratio < 3.3) & (np.linalg.norm(cv2.cvtColor(same[None].astype(np.float32), cv2.COLOR_RGB2LAB)[0] - b, axis=-1) < 12)


def fetch(image, x, y):
    """Билинейная выборка в любых местах; за краем — крайний пиксель. По частям: cv2 не берёт больше 32767 строк."""
    return np.concatenate([cv2.remap(image, x[k:k + 30000].astype(np.float32), y[k:k + 30000].astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                           for k in range(0, len(x), 30000)] or [np.zeros((*x.shape, *image.shape[2:]), image.dtype)])


def look(color, edge, deep, mask, normal, depth, gap, reach, around=False):
    """От каждой ступени — вглубь: где кончается цвет соседа. Возвращает замеры: место, направление, расстояние.

    around — картинка нарисована и вокруг модели, тогда соседом бывает и фон за краем.
    У плавной складки ищем вдвое ближе, чем у обрыва: краска рядом с ней чаще кончается по своей воле.
    Сосед не должен отстоять вглубь дальше gap: рядом только на экране — ещё не сосед. Если же краску накладывали
    ровно с этой камеры, она съезжает и на дальнюю деталь, и тогда gap не нужен.
    """
    n = color.shape[0]
    away, index = ndimage.distance_transform_edt(~edge, return_indices=True)
    soft = cv2.GaussianBlur(edge.astype(np.float32), (0, 0), 1.6)
    gy, gx = np.gradient(soft)
    ys, xs = np.nonzero((away >= 1.9) & (away < 3.0) & mask & edge.any())
    cy, cx = index[0][ys, xs], index[1][ys, xs]
    dx, dy = -gx[ys, xs], -gy[ys, xs]
    size = np.hypot(dx, dy)
    toward = (dx * (xs - cx) + dy * (ys - cy)) / np.maximum(size * np.hypot(xs - cx, ys - cy), 1e-6)
    good = (size > 1e-4) & (toward > 0.7)
    ys, xs, cy, cx, dx, dy = (v[good] for v in (ys, xs, cy, cx, dx / np.maximum(size, 1e-9), dy / np.maximum(size, 1e-9)))
    run, beyond = 6, 2 * reach
    t = np.arange(-6, reach + beyond + 1)
    px, py = cx[:, None] + dx[:, None] * t, cy[:, None] + dy[:, None] * t
    inside = (px >= 0) & (py >= 0) & (px <= n - 1) & (py <= n - 1)
    ix, iy = np.clip(np.rint(px), 0, n - 1).astype(int), np.clip(np.rint(py), 0, n - 1).astype(int)
    free = inside & mask[iy, ix] & ~edge[iy, ix]
    beside = inside & ~edge[iy, ix] if around else free
    paint = fetch(color, px, py)
    zero = 6
    # сосед: от второго до шестого пикселя по ту сторону, пока не встретилась следующая ступень
    back = np.cumprod(beside[:, zero - 2::-1], axis=1)[:, :5].astype(bool)
    count = back.sum(1)
    neighbour = (paint[:, zero - 2::-1][:, :5] * back[..., None]).sum(1) / np.maximum(count, 1)[:, None]
    far_side, near_side = depth[iy[:, zero - 3], ix[:, zero - 3]], depth[iy[:, zero + 3], ix[:, zero + 3]]
    touching = (np.abs(far_side - near_side) < gap) | (around & ~mask[iy[:, zero - 3], ix[:, zero - 3]])
    straight = normal[iy[:, zero + 4], ix[:, zero + 4], 2] > 0.45            # вскользь расстояния обманывают
    ahead, ok = paint[:, zero + 1:], np.cumprod(free[:, zero + 2:], axis=1).astype(bool)
    ok = np.concatenate([ok[:, :1], ok], 1)[:, :ahead.shape[1]]
    apart = np.where(ok, np.linalg.norm(ahead - neighbour[:, None], axis=-1), np.nan)
    whole, m, width = apart, len(apart), reach + run
    apart, ahead = apart[:, :width], ahead[:, :width]
    # первое место, где цвет отошёл от соседа и дальше держится
    lasting = np.stack([np.nan_to_num(apart[:, k:k + width - run], nan=-1) for k in range(run)], 0).min(0) > OTHER * 0.75
    found = lasting.any(1) & (count >= 2) & touching & straight
    first = np.where(found, lasting.argmax(1), 0)
    rows = np.arange(m)
    own = np.median(np.stack([ahead[rows, np.minimum(first + k, width - 1)] for k in range(1, run)], 0), 0)
    far = np.linalg.norm(own - neighbour, axis=-1)
    found &= far > OTHER
    half = np.nan_to_num(apart, nan=99) > far[:, None] / 2      # граница — там, где цвет на полпути
    cross = np.where(found, half.argmax(1), 0)
    before = apart[rows, np.maximum(cross - 1, 0)]; at = apart[rows, cross]
    exact = np.where(cross > 0, cross - np.clip((at - far / 2) / np.maximum(at - before, 1e-3), 0, 1), 0) + 1
    inner = np.arange(width)[None] < np.maximum(cross - 1, 1)[:, None]
    paler = (ahead * inner[..., None]).sum(1) / inner.sum(1)[:, None]           # цвет самой полосы
    strip = np.where(found, np.linalg.norm(paler - neighbour, axis=-1), 99)
    # граница краски резкая; свечение и тень расходятся плавно
    share = np.nan_to_num(apart, nan=99) / np.maximum(far, 1)[:, None]
    blur = np.argmax(share > 0.8, 1) - np.argmax(share > 0.25, 1)
    found &= blur <= SHARP * max(1, n / 1024)
    # за полосой должен идти свой цвет, а не узор, после которого снова цвет соседа
    after = np.arange(whole.shape[1])[None] > cross[:, None] + 2
    with np.errstate(invalid="ignore"):
        again = ((whole < far[:, None] / 2) & after).sum(1) > 0.2 * np.maximum((~np.isnan(whole) & after).sum(1), 1)
    found &= ~again & ~shade_of(neighbour, own)
    # exact — от середины крайней точки до границы краски; сама ступень на полточки ближе (d ниже)
    # у соседа своего цвета должно быть вдвое больше, чем протекло: иначе это рисунок, лежащий поперёк ступени, и он ничей
    deepest = 2 * reach
    bt = np.arange(2, deepest + 2)
    bx, by = cx[:, None] - dx[:, None] * bt, cy[:, None] - dy[:, None] * bt
    jx, jy = np.clip(np.rint(bx), 0, n - 1).astype(int), np.clip(np.rint(by), 0, n - 1).astype(int)
    alike = (np.linalg.norm(fetch(color, bx, by) - neighbour[:, None], axis=-1) < far[:, None] / 2) & (mask[jy, jx] | around) & ~edge[jy, jx]
    alike[:, 0] = True
    supply = np.where(alike.all(1), deepest, (~alike).argmax(1)) + 1
    across = found & (supply < 1.9 * exact)
    slid = found & ~across & (exact >= 2.6) & (exact <= np.where(deep[cy, cx], reach, reach / 2) + 1) & (strip < np.minimum(np.where(shade_of(paler, own), SAME, np.maximum(SAME, far * 0.3)), far * 0.45))
    still = found & ((exact < 2.6) | across)
    return {"x": cx, "y": cy, "dx": dx, "dy": dy, "d": exact + 0.5, "slid": slid, "still": still, "far": far, "blur": blur}


def wide(color, edge, deep, mask, normal, depth, gap, reach, radius):
    """Замеры кадра и вдобавок те, где краска съехала дальше reach (more). Сами по себе они ничего не значат: так далеко лежит и рисунок.

    Но если рядом вдоль той же кромки краска уверенно съехала, то это продолжение того же сдвига (см. agree).
    """
    near, far = (look(color, edge, deep, mask, normal, depth, gap, k * reach) for k in (1, 2))      # места в обоих списках одни и те же
    more = far["slid"] & ~near["slid"] & ~near["still"]
    more &= creases({**far, "slid": near["slid"] | more}, radius)["slid"]
    return {**creases(near, radius), "d": np.where(more, far["d"], near["d"]), "more": more}


def creases(s, radius):
    """Полоса с обеих сторон ступени — тень в складке, её нарисовали нарочно. Такие замеры говорят «краска на месте»."""
    at, slid = np.stack([s["x"], s["y"]], 1).astype(float), np.nonzero(s["slid"])[0]
    if not len(slid):
        return s
    a, b = (np.concatenate(v) for v in zip(*[(np.full(len(near), i), near) for i, near in enumerate(cKDTree(at[slid]).query_ball_point(at[slid], radius))]))
    turn = s["dx"][slid[a]] * s["dx"][slid[b]] + s["dy"][slid[a]] * s["dy"][slid[b]]
    mine, other = np.bincount(a, turn > 0.8, len(slid)), np.bincount(a, turn < -0.8, len(slid))
    both = slid[other > 0.35 * mine]
    slid, still = s["slid"].copy(), s["still"].copy()
    slid[both], still[both] = False, True
    return {**s, "slid": slid, "still": still}


def slope(at, along, d):
    """На сколько растёт отступ на единицу длины кромки."""
    q = at - at.mean(0)
    q = q - np.outer(q @ along, along)                          # только вдоль кромки
    line = np.linalg.svd(q, full_matrices=False)[2][0]
    t = q @ line
    return abs(float(t @ (d - d.mean()))) / max(float(t @ t), 1e-12)


def agree(at, along, d, slid, still, radius, more=None):
    """Отбор замеров на плоскости или в объёме: сдвиг должен быть виден на целом отрезке кромки, а не в одной точке.

    at — места, along — куда смотрели, единичные. Расстояние сглаживается вдоль кромки и достаётся всем её точкам на этом
    отрезке: между петлями узора полоса прерывается, а сдвиг — нет. Возвращает расстояния (0 — краска на месте) и вес.
    more — замеры дальше предела поиска: они идут в дело, только если продолжают уверенный сдвиг.
    """
    out, weight = np.zeros(len(at)), np.where(still, 1.0, 0.0)
    known, start = np.nonzero(slid | still)[0], np.nonzero(slid)[0]
    if len(start) < 6:
        return out, weight
    tree, good = cKDTree(at[known]), []
    for k in start:
        near = known[tree.query_ball_point(at[k], radius)]
        mine = near[along[near] @ along[k] > 0.8]
        yes = mine[slid[mine]]
        if len(yes) < 8 or len(yes) < 0.5 * len(mine):
            continue
        around = d[yes]; middle = np.median(around)
        if slope(at[yes], along[k], around) > 0.22:             # полоса идёт к ступени наискосок: это рисунок, а не сдвиг
            continue
        if np.median(np.abs(around - middle)) <= max(0.05 * radius, 0.25 * middle) and abs(d[k] - middle) <= max(0.075 * radius, 0.4 * middle):
            good.append(k)
    if len(good) < 6:
        return out, weight
    good = follow(at, along, d, good, slid | more, radius) if more is not None else np.array(good)
    tree = cKDTree(at[good])
    touched = np.nonzero(tree.query(at, distance_upper_bound=radius * 0.6)[0] < np.inf)[0]
    for k, near in zip(touched, tree.query_ball_point(at[touched], radius * 0.6)):
        near = good[near]
        near = near[along[near] @ along[k] > 0.8]
        if len(near) >= 6 and not (slid[k] and d[k] > 2 * np.median(d[near])):
            out[k], weight[k] = np.median(d[near]), 20
    # сдвиг не обрывается на полуслове: вдоль кромки он плавно сходит на нет, а короткий провал внутри заполняется
    near = np.nonzero(cKDTree(at[out > 0]).query(at, distance_upper_bound=2 * radius)[0] < np.inf)[0] if (out > 0).any() else np.zeros(0, int)
    near = near[weight[near] > 0]
    smooth = out.copy()
    if len(near):
        tree = cKDTree(at[near])
        for k, around in zip(near, tree.query_ball_point(at[near], 1.2 * radius)):
            around = near[around]
            around = around[along[around] @ along[k] > 0.7]
            some = np.bincount((out[around] > 0).astype(int), 1 - 0.7 * np.linalg.norm(at[around] - at[k], axis=1) / radius, 2)
            share = some[1] / max(some.sum(), 1e-9)
            full = np.median(out[around][out[around] > 0]) if share else 0
            smooth[k] = full * np.clip((share - 0.2) / 0.5, 0, 1)
            weight[k] = 20 if smooth[k] > 0 else weight[k]
    return smooth, weight


def follow(at, along, d, good, maybe, radius):
    """От уверенного места — дальше вдоль той же кромки, пока сдвиг меняется плавно. Иначе исправленный край обрывался бы ступенькой."""
    taken = np.zeros(len(at), bool); taken[good] = True
    pool = np.nonzero(maybe | taken)[0]
    near = [pool[n] for n in cKDTree(at[pool]).query_ball_point(at[pool], radius * 0.6)]
    wait = {int(k): n[(along[n] @ along[k] > 0.8)] for k, n in zip(pool, near) if not taken[k]}
    while wait:
        step = []
        for k, around in wait.items():
            sure = around[taken[around]]
            if len(sure) < 6:
                continue
            middle = np.median(d[sure])
            if abs(d[k] - middle) <= max(0.05 * radius, 0.3 * middle) and slope(at[around], along[k], d[around]) <= 0.22:
                step.append(k)
        if not step:
            break
        taken[step] = True
        for k in step:
            del wait[k]
    return np.nonzero(taken)[0]


def field(edge, mask, normal, depth, s, d, weight, cell=2):
    """Плавный сдвиг из замеров: у ступени — ровно на d поперёк неё, дальше затухает за несколько таких расстояний.

    Через ступени поле не переходит. Считается на сетке с клеткой cell пикселей и только там, где есть что двигать.
    """
    shape = mask.shape
    h, w = shape[0] // cell, shape[1] // cell
    pool = lambda a: a[:h * cell, :w * cell].reshape(h, cell, w, cell)
    wall = pool(edge).any((1, 3))
    land = pool(mask).all((1, 3)) & ~wall
    gx = ((s["x"] + s["dx"] * (1.2 + cell)) / cell - 0.5 + 0.5).astype(int).clip(0, w - 1)
    gy = ((s["y"] + s["dy"] * (1.2 + cell)) / cell - 0.5 + 0.5).astype(int).clip(0, h - 1)
    use = (weight > 0) & land[gy, gx]
    moved = np.zeros((h, w)); np.maximum.at(moved, (gy[use], gx[use]), d[use] / cell)
    out = np.zeros((*shape[:2], 2), np.float32)
    if not moved.any():
        return out
    far, at = ndimage.distance_transform_edt(moved == 0, return_indices=True)
    local = ndimage.gaussian_filter(moved[at[0], at[1]], 2)
    live = land & (far < 14 * local + 4)
    index = np.full((h, w), -1); index[live] = np.arange(live.sum()); n = int(live.sum())
    rows, cols, vals = [], [], []
    diag = np.zeros((n, 3))                     # xx, xy, yy
    pull = 1 / np.maximum(4 * local[live], 2) ** 2      # чем больше сдвиг, тем дальше он расходится: иначе рисунок сомнётся
    diag[:, 0] += pull; diag[:, 2] += pull
    for a, b in ((index[:, :-1], index[:, 1:]), (index[:-1], index[1:])):
        both = (a >= 0) & (b >= 0); i, j = a[both], b[both]
        np.add.at(diag, (i, 0), 1); np.add.at(diag, (i, 2), 1); np.add.at(diag, (j, 0), 1); np.add.at(diag, (j, 2), 1)
        for o in (0, n):
            rows += [i + o, j + o]; cols += [j + o, i + o]; vals += [-np.ones(len(i)), -np.ones(len(i))]
    right = np.zeros(2 * n)
    k = np.nonzero(use & live[gy, gx])[0]; c = index[gy[k], gx[k]]
    force, want, ux, uy = weight[k], d[k] / cell, s["dx"][k], s["dy"][k]
    np.add.at(diag, (c, 0), force * ux * ux); np.add.at(diag, (c, 1), force * ux * uy); np.add.at(diag, (c, 2), force * uy * uy)
    np.add.at(right, c, force * want * ux); np.add.at(right, c + n, force * want * uy)
    me = np.arange(n)
    rows += [me, me + n, me, me + n]; cols += [me, me + n, me + n, me]; vals += [diag[:, 0], diag[:, 2], diag[:, 1], diag[:, 1]]
    A = sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(2 * n, 2 * n))
    scale = sparse.diags(1 / A.diagonal())
    u, _ = cg(A, right, rtol=1e-3, maxiter=600, M=scale)
    coarse = np.zeros((h, w, 2), np.float32); coarse[live, 0], coarse[live, 1] = u[:n], u[n:]
    return within(*spread(coarse * cell, land, edge, mask, normal, depth, shape, cell))


def sides(edge, mask, normal, depth):
    """Области, разделённые ступенями. Пиксель самой ступени достаётся той стороне, чью поверхность он продолжает."""
    side, _ = ndimage.label(mask & ~edge)
    for _ in range(4):
        lost = mask & (side == 0)
        if not lost.any():
            break
        ys, xs = np.nonzero(lost)
        best, owner = np.full(len(ys), np.inf), np.zeros(len(ys), side.dtype)
        for oy, ox in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            y, x = (ys + oy).clip(0, mask.shape[0] - 1), (xs + ox).clip(0, mask.shape[1] - 1)
            cost = np.abs(depth[y, x] - depth[ys, xs]) + 0.002 * (1 - (normal[y, x] * normal[ys, xs]).sum(-1))
            take = (side[y, x] > 0) & (cost < best)
            best[take], owner[take] = cost[take], side[y, x][take]
        side[ys, xs] = owner
    return side


def spread(coarse, land, edge, mask, normal, depth, shape, cell):
    """С сетки на пиксели, не смешивая стороны ступени: пиксель берёт сдвиг только у клеток своей стороны."""
    h, w = land.shape
    side = sides(edge, mask, normal, depth)
    of = side[cell // 2:h * cell:cell, cell // 2:w * cell:cell][:h, :w]
    out = np.zeros((*shape, 2), np.float32)
    near = cv2.dilate((np.abs(coarse).max(-1) > 0.05).astype(np.uint8), np.ones((5, 5), np.uint8))      # только там, где есть что двигать
    ys, xs = np.nonzero(cv2.resize(near, (w * cell, h * cell), interpolation=cv2.INTER_NEAREST))
    keep = mask[ys, xs]; ys, xs = ys[keep], xs[keep]
    fy, fx, mine = (ys + 0.5) / cell - 0.5, (xs + 0.5) / cell - 0.5, side[ys, xs]
    iy, ix = np.floor(fy).astype(int), np.floor(fx).astype(int)
    total, sums = np.zeros(len(ys), np.float32), np.zeros((len(ys), 2), np.float32)
    for oy in range(-1, 3):
        for ox in range(-1, 3):
            cy, cx = (iy + oy).clip(0, h - 1), (ix + ox).clip(0, w - 1)
            weight = (np.maximum(0, 1.6 - np.hypot(fy - cy, fx - cx)) * (land[cy, cx] & (of[cy, cx] == mine))).astype(np.float32)
            total += weight; sums += coarse[cy, cx] * weight[:, None]
    out[ys, xs] = np.where(total[:, None] > 0.05, sums / np.maximum(total, 0.05)[:, None], 0)
    return out, side


def within(shift, side):
    """Цвет берётся только со своей стороны ступени: у узкой детали сдвиг укорачивается, пока источник не окажется на ней."""
    ys, xs = np.nonzero(np.abs(shift).max(-1) > 0.05)
    own, left, h, w = side[ys, xs], np.ones(len(ys), bool), *side.shape
    move, best = shift[ys, xs], np.zeros((len(ys), 2), np.float32)
    for share in (1, 0.8, 0.6, 0.4, 0.2):
        y, x = np.rint(ys + move[:, 1] * share).astype(int).clip(0, h - 1), np.rint(xs + move[:, 0] * share).astype(int).clip(0, w - 1)
        fits = left & (side[y, x] == own)
        best[fits], left[fits] = move[fits] * share, False
    shift[ys, xs] = best
    return shift


def ready(normal, depth, mask, pixel):
    normal = normal / np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1e-6)
    normal, depth, mask, hole = pinholes(normal, np.where(mask, depth, 1e6).astype(np.float32), mask, pixel)
    return (normal, depth, mask, *steps(normal, depth, mask, pixel), hole)


def measure(rgb, normal, depth, mask, pixel, reach=REACH, around=False):
    """Один кадр от начала до конца: поле «откуда взять цвет» в пикселях и места, где краска съехала."""
    n = rgb.shape[0]
    normal, depth, mask, edge, deep, _ = ready(normal, depth, mask, pixel)
    s = creases(look(lab(rgb), edge, deep, mask, normal, depth, np.inf, max(6, round(reach * n)), around), n / 50) if around else \
        wide(lab(rgb), edge, deep, mask, normal, depth, np.inf, max(6, round(reach * n)), n / 50)
    at, along = np.stack([s["x"], s["y"]], 1).astype(float), np.stack([s["dx"], s["dy"]], 1)
    d, weight = agree(at, along, s["d"], s["slid"], s["still"], n / 50, s.get("more"))
    shift = field(edge, mask, normal, depth, s, d, weight)
    return shift, {"edge": edge, "samples": s, "d": d, "weight": weight, "places": places(at + 3 * along, d, n / 100),
                   "moved": float((np.hypot(shift[..., 0], shift[..., 1]) > 0.5).sum() / max(mask.sum(), 1)),
                   "largest": float(np.hypot(shift[..., 0], shift[..., 1]).max())}


def places(at, d, gap):
    """Отрезки кромки, где краска съехала: середина, длина и на сколько, самые заметные первыми."""
    k = np.nonzero(d > 0)[0]
    if not len(k):
        return []
    cell = np.unique(np.floor(at[k] / gap * 2).astype(np.int64), axis=0, return_index=True)[1]      # частые точки ни к чему
    k = k[cell]
    pairs = cKDTree(at[k]).query_pairs(gap * 1.5, output_type="ndarray")
    links = sparse.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(k), len(k)))
    count, of = sparse.csgraph.connected_components(links, directed=False)
    out = []
    for i in range(count):
        mine = k[of == i]
        middle = mine[np.argmin(np.linalg.norm(at[mine] - at[mine].mean(0), axis=1))]
        some = mine[np.unique(np.linspace(0, len(mine) - 1, 24).astype(int))]       # по этим точкам видно, что относится к месту
        out.append({"at": at[middle].tolist(), "points": at[some].tolist(), "index": int(middle), "some": some, "length": float(np.linalg.norm(np.ptp(at[mine], axis=0)) + gap), "shift": float(np.median(d[mine]))})
    return sorted(out, key=lambda q: -q["length"] * q["shift"])


def move(rgb, shift):
    h, w = shift.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(rgb, x + shift[..., 0], y + shift[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


UNIT = 64            # сдвиг уходит целыми числами, 1/64 пикселя
ROW = 11             # замер в объёме: место, направление вдоль поверхности, нормаль, расстояние, что видно (0 — неясно, 1 — на месте, 2 — съехала, 3 — съехала дальше предела)


class Frame:
    """Кадр из окна (web/relief.js): строка 0 приходит нижней, внутри — верхняя. Камера без перспективы."""

    def __init__(self, head, data, start):
        n = self.n = int(head["n"])
        if not 64 <= n <= 4096 or len(data) < start + n * n * 12:
            raise ValueError("кадр неполный")
        self.rgb, normal = (np.frombuffer(data, np.uint8, n * n * 4, start + k * n * n * 4).reshape(n, n, 4)[::-1, :, :3] for k in (0, 1))
        depth = np.frombuffer(data, "<f4", n * n, start + n * n * 8).reshape(n, n)[::-1]
        self.end, self.pixel = start + n * n * 12, float(head["span"]) / n
        self.back = np.array(head["back"], float).reshape(4, 4).T                              # камера → модель
        self.normal, self.depth, self.mask, self.edge, self.deep, self.hole = ready(normal.astype(np.float32) / 127.5 - 1, depth, depth > 0, self.pixel)

    def lift(self, x, y):
        """Точка кадра → точка модели."""
        i, j = np.clip(np.rint(x), 0, self.n - 1).astype(int), np.clip(np.rint(y), 0, self.n - 1).astype(int)
        half = self.n / 2
        return np.stack([(x + 0.5 - half) * self.pixel, (half - y - 0.5) * self.pixel, -self.depth[j, i].astype(float)], 1) @ self.back[:3, :3].T + self.back[:3, 3]

    def drop(self, points):
        """Точка модели → точка кадра и глубина."""
        q = (points - self.back[:3, 3]) @ self.back[:3, :3]
        half = self.n / 2
        return q[:, 0] / self.pixel + half - 0.5, half - 0.5 - q[:, 1] / self.pixel, -q[:, 2]


def looked(frame, reach, straight):
    """Замеры кадра, поднятые на поверхность модели. reach — в мерах модели.

    straight — вид прямо спереди, сзади, сбоку или сверху: генераторы красят отсюда, и краска съезжает на дальние детали тоже.
    """
    far = max(6, round(reach / frame.pixel))
    s = wide(lab(frame.rgb), frame.edge, frame.deep, frame.mask, frame.normal, frame.depth, (12 if straight else 7) * reach, far, 1.5 * reach / frame.pixel)
    x, y, dx, dy = (s[k].astype(float) for k in ("x", "y", "dx", "dy"))
    a, b = frame.lift(x + 3 * dx, y + 3 * dy), frame.lift(x + 7 * dx, y + 7 * dy)
    along = b - a; size = np.linalg.norm(along, axis=1)
    i, j = np.clip(np.rint(x + 3 * dx), 0, frame.n - 1).astype(int), np.clip(np.rint(y + 3 * dy), 0, frame.n - 1).astype(int)
    fine = frame.mask[j, i] & (size > 1e-9) & (size < 12 * frame.pixel) & (frame.normal[j, i, 2] > 0.45)
    along /= np.maximum(size, 1e-9)[:, None]
    return np.column_stack([a - along * 3 * frame.pixel * (size / (4 * frame.pixel))[:, None], along, frame.normal[j, i] @ frame.back[:3, :3].T,
                            s["d"] * frame.pixel * size / (4 * frame.pixel), s["still"] + 2 * s["slid"] + 3 * s["more"]])[fine].astype("<f4")


def thinned(rows, limit):
    """Не больше limit замеров, взятых ровно по всему списку. Выбор от запуска к запуску одинаковый."""
    return rows if len(rows) <= limit else rows[np.random.default_rng(0).choice(len(rows), limit, replace=False)]


def pooled(rows, reach):
    """Замеры всех сторон вместе: одно решение для каждой точки кромки. Возвращает точки, расстояния, вес и места."""
    radius = 1.5 * reach
    rows = rows[np.isfinite(rows).all(1)].astype(float)
    slid = rows[:, 10] == 2
    if slid.sum() < 6:
        return rows[:0], []
    rows = rows[cKDTree(rows[slid, :3]).query(rows[:, :3], distance_upper_bound=3 * radius)[0] < np.inf]
    rows = thinned(rows, 400_000)
    d, weight = agree(rows[:, :3], rows[:, 3:6], rows[:, 9], rows[:, 10] == 2, rows[:, 10] == 1, radius, rows[:, 10] == 3)
    found = places(rows[:, :3] + rows[:, 3:6] * reach * 0.3, d, reach)
    for q in found:
        q["normal"], q["normals"] = rows[q.pop("index"), 6:9].tolist(), rows[q.pop("some"), 6:9].tolist()
    keep = weight > 0
    return np.column_stack([rows[:, :6], d, weight])[keep].astype("<f4"), found


def drawn(frame, rows):
    """Поле сдвига кадра по общему решению. Нет видимых сдвигов — None."""
    x, y, z = frame.drop(rows[:, :3].astype(float))
    tx, ty, _ = frame.drop(rows[:, :3].astype(float) + rows[:, 3:6] * frame.pixel * 4)
    dx, dy = (tx - x) / 4, (ty - y) / 4                       # на сколько пикселей уходит шаг в один пиксель по поверхности
    size = np.hypot(dx, dy)
    i, j = np.rint(x + 3 * dx).astype(int), np.rint(y + 3 * dy).astype(int)
    seen = (i >= 0) & (j >= 0) & (i < frame.n) & (j < frame.n) & (size > 0.3)
    seen[seen] &= np.abs(frame.depth[j[seen], i[seen]] - z[seen]) < 8 * frame.pixel
    if not (rows[seen, 6] > 0).any():
        return None
    x, y, dx, dy, size, d, weight = (v[seen] for v in (x, y, dx, dy, size, rows[:, 6] / frame.pixel, rows[:, 7]))
    s = {"x": x, "y": y, "dx": dx / size, "dy": dy / size}
    return field(frame.edge, frame.mask, frame.normal, frame.depth, s, d * size, weight)


def trust(frame):
    """Насколько верить кадру в точке: у края кадра и у обрыва часть кромки уже не видна, соседний кадр знает больше."""
    wall = frame.deep.copy(); wall[[0, -1]] = wall[:, [0, -1]] = True
    away = cv2.distanceTransform((~wall).astype(np.uint8), cv2.DIST_L2, 3)
    return np.clip(away * (4080 / frame.n), 3, 255).astype(np.uint8)


def serve(data):
    """Двоичный обмен с окном. Туда: длина заголовка (4 байта), заголовок JSON, данные. Обратно — так же.

    look: кадр → замеры (ROW × float32), не больше limit: замеры всех кадров потом едут одним запросом. agree: замеры всех кадров → решение (8 × float32) и места.
    field: кадр и решение → сдвиг n×n×2 int16 в 1/UNIT пикселя и доверие n×n байт, строка 0 — низ; на ступенях −32768: чьи точки, не видно.
    Кадр: {n, span, back, straight} и подряд цвет n×n×4 байта, нормаль так же, глубина n×n float32, 0 — фон.
    """
    size = int.from_bytes(data[:4], "little")
    head, start = json.loads(data[4:4 + size]), 4 + size
    reach, answer, body = float(head["reach"]), {}, b""
    if not 0 < reach < 1e6:
        raise ValueError("неверная дальность поиска")
    if head["op"] == "look":
        rows = thinned(looked(Frame(head, data, start), reach, bool(head.get("straight"))), int(head.get("limit") or 1_400_000))
        answer, body = {"slid": int((rows[:, 10] == 2).sum())}, rows.tobytes()
    elif head["op"] == "agree":
        rows, found = pooled(np.frombuffer(data, "<f4", -1, start).reshape(-1, ROW), reach)
        answer, body = {"places": found}, rows.tobytes()
    elif head["op"] == "field":
        frame = Frame(head, data, start)
        shift = drawn(frame, np.frombuffer(data, "<f4", -1, frame.end).reshape(-1, 8))
        if shift is not None:
            out = np.clip(np.rint(shift[::-1] * (1, -1) * UNIT), -32767, 32767)
            body = np.where((frame.edge | frame.hole)[::-1, :, None], -32768, out).astype("<i2").tobytes() + trust(frame)[::-1].tobytes()
    else:
        raise ValueError("неизвестный запрос")
    text = json.dumps(answer).encode()
    text += b" " * (-len(text) % 4)
    return len(text).to_bytes(4, "little") + text + body
