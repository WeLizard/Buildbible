"""Правки картинки слоя, которым нужна модель: подгонка рисунка к соседним слоям и к рельефу, снятие света.

Кадр слоя — квадрат, который видит камера слоя. Все карты (эталон, вес, нормали) приходят в этом кадре, строка 0 —
верх. Картинка слоя может лежать в нём со сдвигом, поворотом и масштабом (`align`), как в шейдере bake.js.
"""
import base64
import io
import math

import cv2
import numpy as np
from PIL import Image

from . import relief_fit

WORK = 1024            # сетка, в которой ищется сдвиг
MAX_SHIFT = 0.025      # рисунок не двигается дальше этой доли кадра: дальше — уже другой рисунок, а не неточность
SMOOTH = 1 / 28        # гладкость поля сдвига, доля кадра


# ---------------------------------------------------------------- картинки и кадр
def decode(data, mode):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(data))).convert(mode))


def encode(pixels):
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, "PNG", compress_level=3)
    return base64.b64encode(out.getvalue()).decode("ascii")


def to_linear(c):
    c = np.asarray(c, np.float32) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055) * 255


def frame_to_picture(x, y, align, size):
    """Точка кадра (доли, y вниз) → пиксель картинки. Повторяет alignUv из web/bake.js."""
    sx, sy, rot, zoom = align
    a = math.radians(rot)
    u, v = x - 0.5, 0.5 - y
    qu = (math.cos(a) * u + math.sin(a) * v) / zoom + 0.5 - sx
    qv = (-math.sin(a) * u + math.cos(a) * v) / zoom + 0.5 - sy
    h, w = size
    return (qu * w - 0.5).astype(np.float32), ((1 - qv) * h - 0.5).astype(np.float32)


def picture_to_frame(px, py, align, size):
    """Обратное к frame_to_picture: пиксель картинки → точка кадра (доли, y вниз)."""
    sx, sy, rot, zoom = align
    h, w = size
    a = math.radians(rot)
    qu, qv = (px + 0.5) / w - 0.5 + sx, 0.5 - (py + 0.5) / h + sy
    u = (math.cos(a) * qu - math.sin(a) * qv) * zoom
    v = (math.sin(a) * qu + math.cos(a) * qv) * zoom
    return u + 0.5, 0.5 - v


def grid(h, w):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return x, y


def sample(picture, mx, my, interpolation=cv2.INTER_LINEAR):
    """Картинка с альфой в новых местах. Альфа домножается, поэтому цвет под прозрачным не вылезает на край."""
    p = picture.astype(np.float32)
    p[..., :3] *= p[..., 3:] / 255
    out = cv2.remap(p, mx, my, interpolation, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    alpha = np.clip(out[..., 3:], 0, 255)
    out[..., :3] = np.where(alpha > 0.5, out[..., :3] / np.maximum(alpha, 0.5) * 255, 0)
    out[..., 3:] = alpha
    return np.clip(out, 0, 255)


def resize(a, n):
    return a if a.shape[0] == n else cv2.resize(a, (n, n), interpolation=cv2.INTER_AREA if a.shape[0] > n else cv2.INTER_LINEAR)


def blur(a, sigma):
    return cv2.GaussianBlur(a, (0, 0), sigma, borderType=cv2.BORDER_REFLECT)


# ---------------------------------------------------------------- подгонка рисунка
def detail(rgb, mask):
    """Рисунок без общей яркости: местное среднее 0, местный разброс 1. Вне маски — ноль, край маски не считается рисунком."""
    luma = rgb[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    s = luma.shape[0] / 40
    weight = blur(mask, s) + 1e-3
    mean = blur(luma * mask, s) / weight
    spread = np.sqrt(np.maximum(blur(((luma - mean) * mask) ** 2, s) / weight, 0))
    return (luma - mean) / (spread + 4) * mask, spread


def likeness(a, b, weight):
    """Насколько два рисунка похожи в весе, −1…1: взвешенная корреляция."""
    s = weight.sum() + 1e-6
    a, b = a - (a * weight).sum() / s, b - (b * weight).sum() / s
    return float((a * b * weight).sum() / np.sqrt(((a * a * weight).sum() + 1e-6) * ((b * b * weight).sum() + 1e-6)))


def flow(a, b):
    """Куда в b ушёл рисунок из a, в пикселях."""
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    dis.setFinestScale(1)
    to8 = lambda v: np.clip(v * 42 + 128, 0, 255).astype(np.uint8)
    return dis.calc(to8(a), to8(b), None)


def warp(a, shift, x, y):
    return cv2.remap(a, x + shift[..., 0], y + shift[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def unfold(shift):
    """Сдвиг, при котором ткань рисунка не складывается: каждая клетка остаётся не меньше 40 % прежней."""
    for _ in range(12):
        gx, gy = np.gradient(shift[..., 0]), np.gradient(shift[..., 1])
        area = (1 + gx[1]) * (1 + gy[0]) - gx[0] * gy[1]
        if area.min() > 0.4:
            break
        shift = shift * 0.8
    return shift


def fit(picture, reference, weight, align):
    """Сдвинуть рисунок так, чтобы он продолжал соседей.

    reference — кадр слоя без него самого: то, что уже покрасили другие слои. weight — где этому кадру можно верить,
    0…1. Возвращает (новая картинка в кадре слоя или None, отчёт). Там, где соседей нет, рисунок остаётся на месте.
    """
    n = WORK
    x, y = grid(n, n)
    mx, my = frame_to_picture((x + 0.5) / n, (y + 0.5) / n, align, picture.shape[:2])
    framed = sample(picture, mx, my)
    weight = np.clip(resize(weight.astype(np.float32), n), 0, 1) * (framed[..., 3] / 255)
    share = float((weight > 0.2).mean())
    report = {"overlap": round(share, 4), "applied": False}
    if share < 0.004:
        return None, {**report, "why": "нет общей с соседями области"}
    mask = (weight > 0.05).astype(np.float32)
    ref, spread = detail(resize(reference, n), mask)
    own, own_spread = detail(framed, mask)
    before = likeness(ref, own, weight)
    shift, limit = np.zeros((n, n, 2), np.float32), n * MAX_SHIFT
    textured = np.clip((np.minimum(spread, own_spread) - 1.5) / 4, 0, 1)      # на ровном цвете сдвиг не виден — и не нужен
    for sigma in (n * SMOOTH * 1.6, n * SMOOTH):
        moved = warp(own, shift, x, y)
        there, back = flow(ref, moved), flow(moved, ref)
        round_trip = np.linalg.norm(there + np.dstack([warp(back[..., i], there, x, y) for i in (0, 1)]), axis=-1)
        s = n / 60
        a, b = blur(ref * ref, s), blur(warp(moved, there, x, y) ** 2, s)
        alike = blur(ref * warp(moved, there, x, y), s) / np.sqrt(a * b + 1e-3)
        trust = weight * textured * np.exp(-(round_trip / 1.5) ** 2) * np.clip((alike - 0.25) / 0.5, 0, 1)
        trust *= np.linalg.norm(there + shift, axis=-1) < limit * 1.5
        # поле сдвига: среднее по доверенным местам; чем их меньше вокруг, тем ближе к нулю
        total = blur(trust, sigma)[..., None] + 0.02
        shift = np.dstack([blur((shift[..., i] + there[..., i]) * trust, sigma) for i in (0, 1)]) / total
        length = np.linalg.norm(shift, axis=-1, keepdims=True)
        shift = unfold(shift * np.minimum(1, limit / np.maximum(length, 1e-6)))
    after = likeness(ref, warp(own, shift, x, y), weight)
    length = np.linalg.norm(shift, axis=-1)
    inside = weight > 0.2
    report.update(before=round(before, 3), after=round(after, 3), shift=round(float(length[inside].mean() / n), 5),
                  largest=round(float(length.max() / n), 5))
    if before < 0.05 and after < 0.2:
        return None, {**report, "why": "рисунок слоя и соседей не похож: подгонять нечего"}
    if length[inside].mean() < 0.35 or after - before < 0.01:
        return None, {**report, "why": "рисунок и так совпадает"}
    return redraw(picture, shift, align), {**report, "applied": True}


def redraw(picture, shift, align):
    """Картинка в кадре слоя, где каждая точка взята со сдвигом. Сдвиг — в пикселях своей сетки, край картинки тянется."""
    h, w = picture.shape[:2]
    size = max(h, w)
    X, Y = grid(size, size)
    big = cv2.resize(shift, (size, size), interpolation=cv2.INTER_LINEAR) / shift.shape[0]
    mx, my = frame_to_picture((X + 0.5) / size + big[..., 0], (Y + 0.5) / size + big[..., 1], align, (h, w))
    ox, oy = frame_to_picture((X + 0.5) / size, (Y + 0.5) / size, align, (h, w))
    was = (ox > -0.5) & (oy > -0.5) & (ox < w - 0.5) & (oy < h - 0.5)      # у края тянется крайний пиксель, а не пустота
    mx, my = np.where(was, np.clip(mx, 0, w - 1), mx), np.where(was, np.clip(my, 0, h - 1), my)
    return np.rint(sample(picture, mx, my, cv2.INTER_CUBIC)).astype(np.uint8)


def relief(picture, normals, depth, pixel, align, reach=None):
    """Краска по рельефу: где рисунок слоя съехал со своей детали на соседнюю, он возвращается к её кромке (relief_fit.py)."""
    n = depth.shape[0]
    x, y = grid(n, n)
    framed = sample(picture, *frame_to_picture((x + 0.5) / n, (y + 0.5) / n, align, picture.shape[:2]))
    mask = (depth > 0) & (framed[..., 3] > 127)
    around = bool((framed[..., 3] > 127)[depth <= 0].mean() > 0.5) if (depth <= 0).any() else False      # у картинки есть фон
    shift, info = relief_fit.measure(np.rint(framed[..., :3]).astype(np.uint8), normals.astype(np.float32) / 127.5 - 1, depth, mask,
                                     pixel, reach or relief_fit.REACH, around)
    report = {"applied": bool(info["places"]), "places": len(info["places"]), "largest": round(info["largest"] / n, 5),
              "moved": round(info["moved"], 4)}
    if not info["places"]:
        return None, {**report, "why": "краска лежит по рельефу"}
    return redraw(picture, shift, align), report


# ---------------------------------------------------------------- снятие света
TINT = 0.12            # насколько может отличаться оттенок одной и той же краски на свету и в тени
RIDGE = 0.0005
LIGHT_RANGE = math.log(0.25), math.log(2.6)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-4)


def shading_terms(n):
    x, y, z = n[..., 0], n[..., 1], n[..., 2]
    return np.stack([x, y, z, x * y, x * z, y * z, x * x - y * y, 3 * z * z - 1], -1)


def where_from(direction):
    """Направление света словами, глазами камеры слоя."""
    x, y, z = direction
    side = "справа" if x > 0.35 else "слева" if x < -0.35 else ""
    high = "сверху" if y > 0.35 else "снизу" if y < -0.35 else ""
    return " ".join(p for p in (high, side) if p) or ("спереди" if z >= 0 else "сзади")


def unlight(picture, normals, mask, align, strength=1.0):
    """Убрать с картинки свет, который зависит от наклона поверхности.

    Пары точек одного оттенка считаются одной краской: разница их яркости — это свет. По многим парам подбирается
    гладкий закон «яркость от нормали», и картинка делится на него. Падающие тени и блики от нормали не зависят и
    остаются. Возвращает (новая картинка или None, отчёт).
    """
    n = 512
    x, y = grid(n, n)
    size = picture.shape[:2]
    mx, my = frame_to_picture((x + 0.5) / n, (y + 0.5) / n, align, size)
    small = cv2.resize(picture, (n, n), interpolation=cv2.INTER_AREA) if size[0] > n else picture
    framed = sample(small, (mx + 0.5) * small.shape[1] / size[1] - 0.5, (my + 0.5) * small.shape[0] / size[0] - 0.5)
    direction = unit(resize(normals, n).astype(np.float32) / 127.5 - 1)
    solid = cv2.erode((resize(mask.astype(np.float32), n) > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    color = to_linear(framed[..., :3])
    luma = color @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    use = solid & (framed[..., 3] > 250) & (luma > 0.004) & (luma < 0.93)
    report = {"applied": False}
    if use.sum() < 2000:
        return None, {**report, "why": "в кадре слишком мало модели"}
    ys, xs = np.nonzero(use)
    log_luma = np.log(luma[use])
    tint = (np.log(color[use] + 0.01) - np.log(luma[use] + 0.01)[:, None])
    terms = shading_terms(direction[use])
    index = np.full((n, n), -1, np.int32)
    index[ys, xs] = np.arange(len(ys))
    rng = np.random.default_rng(7)
    first = rng.integers(0, len(ys), 260_000)
    # половина пар — соседи (одна вещь), половина — где угодно в кадре (одна краска, другой наклон)
    half = len(first) // 2
    angle, reach = rng.uniform(0, 2 * np.pi, half), rng.uniform(6, 60, half)
    ny = np.clip(ys[first[:half]] + reach * np.sin(angle), 0, n - 1).astype(int)
    nx = np.clip(xs[first[:half]] + reach * np.cos(angle), 0, n - 1).astype(int)
    second = np.concatenate([index[ny, nx], rng.integers(0, len(ys), len(first) - half)])
    apart = np.where(second >= 0, np.abs(tint[first] - tint[second]).max(axis=1), 9)
    same = apart < TINT * 2      # свет сам чуть меняет оттенок (холодная тень, блик), поэтому граница мягкая
    first, second, near_tint = first[same], second[same], np.exp(-(apart[same] / TINT) ** 2)
    if len(first) < 3000:
        return None, {**report, "why": "слишком пёстро: не нашлось мест одного цвета с разным наклоном"}
    D, d = terms[first] - terms[second], log_luma[first] - log_luma[second]
    c, w = np.zeros(D.shape[1]), near_tint
    for _ in range(12):      # разная краска в паре — выброс: её вес падает с каждым проходом
        A = (D * w[:, None]).T @ D + np.eye(D.shape[1]) * RIDGE * w.sum()
        c = np.linalg.solve(A, (D * w[:, None]).T @ d)
        rest = d - D @ c
        scale = max(1.5 * np.median(np.abs(rest)), 0.02)
        w = near_tint / (1 + (rest / scale) ** 2)
    explained = 1 - np.average((d - D @ c) ** 2, weights=w) / max(np.average(d ** 2, weights=w), 1e-9)
    values = terms @ c
    middle = float(np.median(values))
    low, high = np.percentile(values, [5, 95])
    facing = direction[use]
    pull = ((values - values.mean())[:, None] * (facing - facing.mean(0))).mean(0) / np.maximum(facing.var(0), 1e-3)
    pull /= max(np.linalg.norm(pull), 1e-6)
    report.update(contrast=round(float(np.exp(high - low)), 2), explained=round(float(explained), 3), light=where_from(pull),
                  direction=[round(float(v), 3) for v in pull])
    if high - low < math.log(1.12) or explained < 0.12:
        return None, {**report, "why": "свет и так ровный"}
    # закон подобран по уменьшенному кадру, а снимается свет по нормалям в полном размере: иначе остаются мелкие складки
    full = unit(normals.astype(np.float32) / 127.5 - 1)
    m = full.shape[0]
    field = np.clip(shading_terms(full) @ c - middle, *LIGHT_RANGE).astype(np.float32)
    model = resize(mask.astype(np.float32), m) > 0.5
    away, near = cv2.distanceTransformWithLabels((~model).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    known = np.zeros(near.max() + 1, np.float32)
    known[near[model]] = field[model]
    field = blur(np.where(model, field, known[near] * np.clip(2 - away, 0, 1)), 0.5)      # запас в пару точек на неточный силуэт, дальше фон не трогаем
    px, py = grid(*size)
    fx, fy = picture_to_frame(px, py, align, size)
    light = np.exp(cv2.remap(field, (fx * m - 0.5).astype(np.float32), (fy * m - 0.5).astype(np.float32), cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE) * float(np.clip(strength, 0, 1)))
    linear = to_linear(picture[..., :3]) / light[..., None]
    top = linear.max(axis=-1, keepdims=True)      # пересвет сжимается вместе, чтобы оттенок не ушёл
    linear /= np.where(top > 0.9, top / (0.9 + 0.1 * np.tanh((top - 0.9) / 0.1)), 1)
    out = picture.copy()
    out[..., :3] = np.rint(to_srgb(linear))
    return out, {**report, "applied": True}


# ---------------------------------------------------------------- вход для сервера
def run(job):
    """Одна правка картинки слоя. Картинки — PNG в base64, глубина — float32 построчно сверху вниз, тоже base64.

    job: {op, picture, align} и ещё: fit — reference, weight; unlight — normals, mask, strength; relief — normals, depth, pixel, reach.
    """
    picture = decode(job["picture"], "RGBA")
    align = [float(v) for v in job.get("align") or (0, 0, 0, 1)]
    if len(align) != 4 or not all(map(math.isfinite, align)) or align[3] <= 0:
        raise ValueError("неверное положение картинки в кадре")
    if job.get("op") == "fit":
        out, report = fit(picture, decode(job["reference"], "RGB"), decode(job["weight"], "L") / 255, align)
    elif job.get("op") == "unlight":
        out, report = unlight(picture, decode(job["normals"], "RGB"), decode(job["mask"], "L") / 255, align,
                              float(job.get("strength", 1)))
    elif job.get("op") == "relief":
        raw = base64.b64decode(job["depth"])
        n = math.isqrt(len(raw) // 4)
        if n < 64 or n * n * 4 != len(raw):
            raise ValueError("неполная глубина кадра")
        out, report = relief(picture, decode(job["normals"], "RGB"), np.frombuffer(raw, "<f4").reshape(n, n), float(job["pixel"]), align,
                             job.get("reach"))
    else:
        raise ValueError("неизвестная правка картинки")
    return {"image": None if out is None else encode(out), "report": report}
