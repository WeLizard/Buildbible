"""TileForge material: turns a layout into colour, height, normal, AO and roughness. Every knob is in SCHEMA (the
editor builds its sliders from it). Pixel sizes are given for a 2048 texture and scale with the render size, so
a 512 preview looks like the 2048 build."""
from functools import lru_cache
import numpy as np
from scipy import ndimage

from . import core
from . import periodic
from .layouts import LAYOUTS, PARAMS as LAYOUT_PARAMS, TITLES as LAYOUT_TITLES, HASH_RANDOM, WALLPAPER_TITLES, stroke_lines


def R(key, label, lo, hi, step, default, show=None):
    d = {"key": key, "label": label, "type": "range", "min": lo, "max": hi, "step": step, "default": default}
    if show:
        d["show"] = show
    return d


def C(key, label, default):
    return {"key": key, "label": label, "type": "color", "default": default}


def S(key, label, options, default, show=None):
    d = {"key": key, "label": label, "type": "select", "options": options, "default": default}
    if show:
        d["show"] = show
    return d


def B(key, label, default):
    return {"key": key, "label": label, "type": "bool", "default": default}


def T(key, label, default, show=None):
    d = {"key": key, "label": label, "type": "text", "default": default}
    if show:
        d["show"] = show
    return d


KINDS = {"ceramic": "Керамика / глазурь", "wood": "Дерево", "stone": "Камень", "brick": "Кирпич", "concrete": "Бетон / цемент"}

SCHEMA = {
    "shape": {"title": "Форма", "params": [
        R("joint_px", "Ширина шва, px", 0, 48, 0.5, 8),
        R("joint_depth", "Глубина шва", 0, 1, 0.01, 0.6),
        R("joint_grain", "Зерно шва (песок)", 0, 1, 0.01, 0.3),
        R("bevel_px", "Фаска края, px", 0, 80, 0.5, 10),
        R("round", "Округлость фаски", 0, 1, 0.01, 0.6),
        R("warp_amp", "Кривизна линий «от руки», px", 0, 24, 0.1, 1.5),
        R("warp_scale", "Размер волн кривизны, px", 8, 500, 1, 80),
        R("chip", "Сколы по краям", 0, 1, 0.01, 0.15),
        R("corner_round", "Скругление углов деталей, px (галька, «пенни»)", 0, 160, 0.5, 0),
        R("height_var", "Разброс высоты плиток", 0, 1, 0.01, 0.1),
        R("tilt", "Наклон плиток", 0, 1, 0.01, 0.1),
        B("transpose", "Повернуть на 90°", False),
        R("seed", "Случайность цвета и шума", 0, 999, 1, 7),
    ]},
    "colors": {"title": "Цвета", "params": [
        C("c1", "Цвет 1", "#F2E0C2"), R("w1", "Доля цвета 1", 0, 1, 0.01, 1),
        C("c2", "Цвет 2", "#E6CFAE"), R("w2", "Доля цвета 2", 0, 1, 0.01, 0),
        C("c3", "Цвет 3", "#D9B98F"), R("w3", "Доля цвета 3", 0, 1, 0.01, 0),
        C("c4", "Цвет 4", "#5E8F8C"), R("w4", "Доля цвета 4", 0, 1, 0.01, 0),
        B("alt_use", "Вставки / вторые клетки — свой цвет", False),
        C("ca", "Цвет вставок / вторых клеток", "#B7724F"),
        C("joint_color", "Цвет шва", "#C9A383"),
        B("by_class", "Цвет по типу детали (тип 1–4 → цвет 1–4)", False),
        B("pic_use", "Цвета из картинки (поле «картинка» вверху)", False),
        R("pic_mix", "Доля цвета картинки", 0, 1, 0.01, 1, {"pic_use": True}),
        R("pic_levels", "Цветов смальты (0 — без ограничения)", 0, 48, 1, 0, {"pic_use": True}),
    ]},
    "pic_prep": {"title": "Входная картинка (окно справа)", "params": [
        S("fit", "Как вписать в квадрат", {"cover": "Обрезать по центру", "top": "Обрезать, верх картинки", "stretch": "Растянуть"}, "cover"),
        S("axes", "Сделать бесшовной", {"xy": "По обеим осям", "x": "Только по горизонтали (лево ↔ право)",
                                         "y": "Только по вертикали (верх ↔ низ)", "none": "Не трогать (уже бесшовная)"}, "xy"),
        S("seam", "Способ", {"poisson": "Убрать скачок на краю (Пуассон, Моизан)", "heal": "Сдвиг на полтайла + лечение шва",
                             "mirror": "Зеркало"}, "poisson", {"axes": ["xy", "x", "y"]}),
        R("band", "Ширина лечения шва, px", 0, 24, 1, 2, {"seam": "heal"}),
    ]},
    "surface": {"title": "Поверхность", "params": [
        S("kind", "Материал", KINDS, "ceramic"),
        R("tone_var", "Разброс тона плиток", 0, 0.4, 0.005, 0.05),
        R("hue_var", "Разброс оттенка", 0, 0.2, 0.005, 0.02),
        R("mottle", "Разводы", 0, 0.3, 0.005, 0.03),
        R("mottle_scale", "Размер разводов, px", 4, 400, 1, 60),
        R("speckle", "Крапинки", 0, 1, 0.01, 0.1),
        R("grain", "Зернистость рельефа", 0, 1, 0.01, 0.2),
        R("gradient", "Градиент внутри плитки", 0, 0.3, 0.005, 0.04),
        R("edge_dirt", "Грязь у швов", 0, 0.6, 0.01, 0.12),
        R("edge_wear", "Светлые стёртые кромки", 0, 0.6, 0.01, 0.05),
    ]},
    "wood": {"title": "Волокно дерева", "show": {"kind": "wood"}, "params": [
        R("grain_freq", "Частота волокон", 0.5, 40, 0.1, 6),
        R("grain_line", "Толщина линий", 0.01, 0.45, 0.005, 0.07),
        R("grain_dark", "Темнота линий", 0, 0.7, 0.01, 0.22),
        R("grain_wave", "Волнистость", 0, 4, 0.05, 1.0),
        R("grain_stretch", "Вытянутость волокон", 1, 30, 0.5, 10),
        R("knots", "Сучков на доску", 0, 3, 0.05, 0.6),
        R("knot_size", "Размер сучка, px", 3, 90, 1, 16),
    ]},
    "field": {"title": "Поле поверх (шум, ячейки, спектр, Гаусс, реакция, прожилки)", "params": [
        S("type", "Поле", {"off": "Нет", "perlin": "Перлин (fBm)", "worley": "Ворли (ячейки)", "fourier": "Фурье-спектр (гауссово поле)",
                           "gauss": "Гауссова текстура по картинке (ADSN)", "rd": "Реакция-диффузия", "veins": "Прожилки (L-система)"}, "off"),
        S("noise_mode", "Октавы", {"fbm": "fBm", "ridged": "Хребты", "turbulence": "Турбулентность"}, "fbm", {"type": "perlin"}),
        R("cells", "Крупность: ячеек на тайл", 1, 64, 1, 6, {"type": ["perlin", "worley"]}),
        R("octaves", "Октав", 1, 8, 1, 4, {"type": "perlin"}),
        R("gain", "Затухание октав", 0.2, 0.8, 0.01, 0.5, {"type": "perlin"}),
        S("worley_mode", "Ворли", {"f1": "F1 — поры, чешуя", "f2f1": "F2−F1 — стенки, трещины", "f2": "F2", "f1f2": "F1·F2"}, "f2f1", {"type": "worley"}),
        R("jitter", "Беспорядок ячеек", 0, 1, 0.01, 0.9, {"type": "worley"}),
        R("beta", "Наклон спектра β (0 — шум, 2 — облака, 4 — гладко)", 0, 5, 0.05, 2.2, {"type": "fourier"}),
        R("f_lo", "Нижняя частота, волн на тайл", 0, 64, 0.5, 1, {"type": "fourier"}),
        R("f_hi", "Верхняя частота, волн на тайл", 2, 512, 1, 200, {"type": "fourier"}),
        R("aniso", "Вытянутость", 0.2, 5, 0.05, 1, {"type": "fourier"}),
        R("angle", "Угол вытянутости, °", 0, 180, 1, 0, {"type": "fourier"}),
        R("gscale", "Масштаб образца (доля тайла)", 0.05, 1, 0.01, 0.3, {"type": "gauss"}),
        S("rd_preset", "Узор реакции", {"spots": "Пятна", "stripes": "Полосы", "labyrinth": "Лабиринт", "coral": "Коралл",
                                        "worms": "Червячки", "holes": "Дырочки", "mitosis": "Деление клеток"}, "labyrinth", {"type": "rd"}),
        R("rd_scale", "Размер узора", 0.02, 0.15, 0.005, 0.04, {"type": "rd"}),
        S("lsys", "L-система", {"veins": "Прожилки", "plant": "Растение", "bush": "Куст", "dragon": "Дракон", "hilbert": "Гильберт",
                                "koch": "Кох", "sierpinski": "Серпинский"}, "veins", {"type": "veins"}),
        R("l_iters", "Поколений", 1, 8, 1, 5, {"type": "veins"}),
        R("l_copies", "Растений на тайл", 1, 40, 1, 8, {"type": "veins"}),
        R("l_size", "Размер растения", 0.1, 1.5, 0.01, 0.6, {"type": "veins"}),
        R("l_width", "Ширина прожилки, px", 0.5, 30, 0.5, 4, {"type": "veins"}),
        R("fseed", "Вариант поля", 0, 999, 1, 3, {"type": ["perlin", "worley", "fourier", "gauss", "rd", "veins"]}),
        B("per_piece", "Каждой детали свой кусок поля", True),
        R("col_amt", "Сила в цвете", -1, 1, 0.01, 0.25),
        S("col_mode", "Как красит", {"mul": "Светлее / темнее", "ramp": "Градиент цвет 1 → цвет 2", "replace": "Цвета образца (для Гаусса)"}, "mul"),
        R("rel_amt", "Сила в рельефе", -1, 1, 0.01, 0.2),
        S("rel_mode", "Рельеф", {"raw": "Как есть", "raised": "SDF: выпуклые фигуры", "engraved": "SDF: канавки"}, "raw"),
        R("sdf_thr", "SDF: порог фигуры", -0.6, 0.6, 0.01, 0.0, {"rel_mode": ["raised", "engraved"]}),
        R("sdf_px", "SDF: ширина ската, px", 1, 80, 0.5, 10, {"rel_mode": ["raised", "engraved"]}),
    ]},
    "maps": {"title": "Карты", "params": [
        R("normal_strength", "Сила нормали", 0, 30, 0.1, 5),
        R("rough_piece", "Шероховатость плиток", 0, 1, 0.01, 0.4),
        R("rough_joint", "Шероховатость шва", 0, 1, 0.01, 0.85),
        R("rough_var", "Разброс шероховатости", 0, 0.4, 0.01, 0.06),
        R("ao_strength", "Сила AO", 0, 1, 0.01, 0.6),
        S("aa", "Сглаживание краёв (геометрия считается гуще пикселя)", {"1": "Нет (1×)", "2": "2× (4 отсчёта на пиксель)",
                                                                         "3": "3× (9 отсчётов)", "4": "4× (16 отсчётов)"}, "2"),
    ]},
    # Physical dimensions for the local relief preview.
    "orca": {"title": "Рельеф печати в 3D", "closed": True, "params": [
        R("tile_mm", "Тайл на модели, мм (то же число — в Orca)", 2, 100, 0.5, 20),
        R("depth_mm", "Глубина рельефа, мм (то же число — в Orca)", 0.1, 3, 0.05, 0.6),
        S("nozzle", "Сопло", {"0.2": "0,2 мм", "0.4": "0,4 мм", "0.6": "0,6 мм", "0.8": "0,8 мм"}, "0.4"),
        R("filter", "Убрать детали мельче сопла (0 — оставить всё)", 0, 2, 0.05, 1),
        R("object_mm", "Модель в 3D-просмотре «как печать», мм", 10, 200, 1, 40),
    ]},
}


def _layout_param(t):
    """Layout PARAMS tuple -> control dict (slider, list or checkbox, optional "show")."""
    extra = t[-1] if isinstance(t[-1], dict) and "show" in t[-1] else None
    body = t[:-1] if extra else t
    if isinstance(body[2], dict):
        d = S(body[0], body[1], body[2], body[3])
    elif isinstance(body[2], bool):
        d = B(body[0], body[1], body[2])
    else:
        d = R(*body[:6])
    if extra:
        d["show"] = extra["show"]
    return d


def schema():
    layouts = {k: {"title": LAYOUT_TITLES[k], "params": [_layout_param(t) for t in v]} for k, v in LAYOUT_PARAMS.items()}
    draw = {"groups": WALLPAPER_TITLES,
            "styles": {"joint": "Шов — режет детали", "groove": "Канавка", "ridge": "Валик", "paint": "Только цвет"}}
    sections = dict(SCHEMA)
    return {"layouts": layouts, "sections": sections, "draw": draw}


def defaults(layout="grid"):
    rec = {"name": "new_material", "size": 2048, "metres": 2.0, "layout": {"type": layout}}
    for t in LAYOUT_PARAMS[layout]:
        rec["layout"][t[0]] = _layout_param(t)["default"]
    for key, sec in SCHEMA.items():
        for p in sec["params"]:
            rec.setdefault(key, {})[p["key"]] = p["default"]
    return rec


def picture_prep(rec):
    """(fit, axes, seam, band) of the input picture; older recipes kept the fit in colors.pic_fit."""
    pr = rec.get("pic_prep") or {}
    fit = pr.get("fit") or rec.get("colors", {}).get("pic_fit") or "cover"
    return (fit, pr.get("axes", "xy"), pr.get("seam", "poisson"), int(pr.get("band", 2)))


def seam_axes(rec):
    """Axes the result must tile along: those of the input picture when one is used, else both."""
    pic = rec.get("picture") or rec.get("source")
    if not isinstance(pic, str) or not pic:
        return "xy"
    ax = picture_prep(rec)[1]
    return ax if ax in ("x", "y") else "xy"


def _get(rec, sec, key):
    v = rec.get(sec, {}).get(key)
    if v is None:
        v = next(p["default"] for p in SCHEMA[sec]["params"] if p["key"] == key)
    return v


@lru_cache(maxsize=48)
def _noise(n, sigma, seed, ay=1.0, ax=1.0):
    return core.pnoise(n, max(sigma, 0.5), seed, (ay, ax))


def _edges(pid):
    """Pixels on either side of a piece boundary, wrapping around the tile."""
    edge = np.zeros(pid.shape, bool)
    d = pid[:, 1:] != pid[:, :-1]; edge[:, 1:] |= d; edge[:, :-1] |= d
    d = pid[:, 0] != pid[:, -1]; edge[:, 0] |= d; edge[:, -1] |= d
    d = pid[1:] != pid[:-1]; edge[1:] |= d; edge[:-1] |= d
    d = pid[0] != pid[-1]; edge[0] |= d; edge[-1] |= d
    return edge


def _smooth(e0, e1, x):
    d = e1 - e0
    t = np.clip((x - e0) / (d if abs(d) > 1e-6 else 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


def render(rec, n=None):
    """Recipe -> dict of float maps (COL n*n*3 in 0..1, NRM n*n*3, HEIGHT, AO, ROUGH in 0..1)."""
    n = int(n or rec.get("size", 2048))
    sc = n / 2048.0
    g = lambda sec, key: _get(rec, sec, key)
    seed = int(g("shape", "seed"))

    # The layout is a function of continuous (u, v): with supersampling ss it is evaluated ss*ss times per pixel and
    # the distance to the piece edge is averaged over the sub-pixels, so edges come out smooth, not stair-stepped.
    ss = max(1, min(4, int(g("maps", "aa"))))
    if rec["layout"]["type"] in ("image", "solid"):
        ss = 1                                             # no piece edges to smooth
    ss = max(1, min(ss, 4096 // n))                        # the dense grid stays <= 4096^2 (memory); 4K: pixels are fine already
    N = n * ss
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float64)
    u = (xx + 0.5) / N; v = (yy + 0.5) / N
    u0, v0 = u, v                                          # strokes lie where they were drawn: no warp, no transpose
    amp = g("shape", "warp_amp") * sc
    if amp > 0:
        ws = g("shape", "warp_scale") * sc
        up = (lambda a: a) if ss == 1 else (lambda a: ndimage.zoom(a, ss, order=1, mode="grid-wrap", grid_mode=True))
        u = u + amp / n * up(_noise(n, ws, seed + 11))
        v = v + amp / n * up(_noise(n, ws, seed + 12))
    del yy, xx
    if g("shape", "transpose"):
        u, v = v, u
    lay = dict(rec["layout"]); lay["_n"] = N; lay["_info"] = ""
    pic = periodic.resolve(rec.get("picture") or rec.get("source"))
    prep = picture_prep(rec)
    lay["_pic"] = pic; lay["_fit"] = prep[0]; lay["_prep"] = prep; lay["_strokes"] = rec.get("strokes") or []
    pid_h, region_h, along_h, across_h = LAYOUTS[lay["type"]](u % 1.0, v % 1.0, lay)

    # hand-drawn strokes over any layout (the kaleidoscope is built from them): lines of a wallpaper group.
    # style "joint" cuts the pieces it crosses; "groove", "ridge" and "paint" only mark the surface
    dcfg = rec.get("draw") or {}
    strokes = rec.get("strokes") or []
    dstyle = dcfg.get("style", "joint") if lay["type"] != "kaleido" else "joint"
    smask, split = None, False
    if lay["type"] == "kaleido":
        smask = lay.get("_lines") if strokes else None
    else:
        smask, gN, gM, _, _ = stroke_lines(u0, v0, strokes, dcfg.get("group", "p1"), dcfg.get("cells", 1), N)
        lay["_grid"] = [gN, gM]
        if not smask.any():
            smask = None
        elif dstyle == "joint":
            lab_s, _ = periodic.periodic_components(np.zeros((N, N), np.int8), _edges(pid_h) | smask)
            pid_h = lab_s.astype(np.int64)
            del lab_s
            prev = lay.get("_lines")
            lay["_lines"] = smask if prev is None else (prev | smask)
            split = True
            lay["_info"] = (lay.get("_info") or "") + f"{', ' if lay.get('_info') else ''}{len(strokes)} штрих(ов) режут детали"
    del u, v, u0, v0

    # distance to the piece edge, wrapping around the tile (sub-pixel units -> pixels, averaged per pixel)
    edge = _edges(pid_h)
    # distances matter up to joint + bevel + corner radius (+ chips); beyond that everything saturates
    reach = g("shape", "joint_px") * 0.5 + g("shape", "bevel_px") + g("shape", "corner_round") + 4 * g("shape", "chip") + 24
    pad = int(min(160.0, reach) * sc * ss) + 16
    if edge.any():
        dist = core.periodic_edt(~edge, pad=pad) - 0.5
    else:
        dist = np.full((N, N), 1e4)                        # one piece without joints
    del edge
    lines = lay.get("_lines")
    if lines is not None and lines.any():
        # drawn lines are joints even where they stay open and separate nothing (branches, curves, loose strokes)
        dist = np.minimum(dist, core.periodic_edt(~lines, pad=pad) - 0.5)
    sd = None
    if smask is not None:
        hw_max = max(g("shape", "joint_px") * 0.5, float(dcfg.get("width", 8)) * 0.5) * sc + 4
        sd = core.periodic_edt(~smask, pad=int(hw_max * ss) + 16) - 0.5
        if ss > 1:
            sd = sd.reshape(n, ss, n, ss).mean((1, 3)) / ss
    del smask
    centre_key = None
    if lay["type"] in HASH_RANDOM or split:
        # randoms keyed by the piece centre (measured on the dense grid, rounded to 1/256 of the tile): the same
        # piece keeps its colour in a 512 preview, a 4K build and at any edge smoothing
        uh, ih = np.unique(pid_h, return_inverse=True)
        cu, cv, _ = periodic.component_centres(ih.reshape(pid_h.shape), len(uh))
        centre_key = (uh, (np.round(cu * 256).astype(np.int64) % 256) * 256 + np.round(cv * 256).astype(np.int64) % 256)
        del ih
    o = ss // 2
    pid = pid_h[o::ss, o::ss]; region = region_h[o::ss, o::ss]
    along = along_h[o::ss, o::ss] / ss; across = across_h[o::ss, o::ss] / ss
    del pid_h, region_h, along_h, across_h
    if ss > 1:
        dist = dist.reshape(n, ss, n, ss).mean((1, 3)) / ss
        for key in ("_rgb", "_relief"):
            a = lay.get(key)
            if a is not None and a.shape[0] == N:
                lay[key] = a.reshape((n, ss, n, ss) + a.shape[2:]).mean((1, 3))
    dist = ndimage.gaussian_filter(dist, 0.6 if ss == 1 else 0.35, mode="wrap")
    chip = g("shape", "chip")
    if chip > 0:
        cn = np.clip(_noise(n, 2.5 * sc + 0.6, seed + 13), 0, None) * np.clip(_noise(n, 30 * sc, seed + 14) + 0.5, 0, None)
        dist = dist - chip * 4.0 * sc * cn
    cr = g("shape", "corner_round") * sc
    if cr > 0.5:
        # morphological opening of every piece: corners get the radius cr (never more than the piece allows)
        _, inv0 = np.unique(pid, return_inverse=True)
        inv0 = inv0.reshape(pid.shape)
        dmax = np.zeros(inv0.max() + 1); np.maximum.at(dmax, inv0.ravel(), dist.ravel())
        cre = np.minimum(cr, 0.8 * dmax[inv0])
        core_in = dist > cre
        d_core = core.periodic_edt(~core_in, pad=max(16, int(cr) + 8))
        dist = np.where(core_in, dist, cre - d_core)
    jw = g("shape", "joint_px") * sc * 0.5
    di = dist - jw                                         # >0 inside a piece
    bevel = max(g("shape", "bevel_px") * sc, 0.5)
    e = np.clip(di / bevel, 0, 1)
    rnd = g("shape", "round")
    prof = rnd * np.sqrt(1 - (1 - e) ** 2) + (1 - rnd) * e
    cover = _smooth(-0.7, 0.7, di)                         # antialiased piece/joint mix

    uniq, inv = np.unique(pid, return_inverse=True)
    inv = inv.reshape(pid.shape)
    if centre_key is not None:
        uh, kh = centre_key
        rr = periodic.hash_random(kh[np.searchsorted(uh, uniq)], seed + 1000)[inv]
    else:
        rr = np.random.default_rng(seed + 1000).random((len(uniq), 16))[inv]

    # piece extents (for grain and gradients)
    amax = np.zeros(len(uniq)); np.maximum.at(amax, inv.ravel(), along.ravel())
    cmax = np.zeros(len(uniq)); np.maximum.at(cmax, inv.ravel(), across.ravel())
    alen = np.maximum(amax[inv], 1.0); clen = np.maximum(cmax[inv], 1.0)
    an = np.clip(along / alen, 0, 1); cnorm = np.clip(across / clen, 0, 1)
    if len(uniq) == 1:
        an = np.full((n, n), 0.5); cnorm = an                # one piece over the whole tile: no tilt or gradient

    # height
    jl = 1 - g("shape", "joint_depth")
    top = 1 - 0.25 * g("shape", "height_var") * rr[..., 0]
    top = top + 0.12 * g("shape", "tilt") * ((rr[..., 1] - 0.5) * (an - 0.5) + (rr[..., 2] - 0.5) * (cnorm - 0.5)) * 2
    kind = g("surface", "kind")
    grain = g("surface", "grain")
    relief = {"ceramic": 0.15, "wood": 0.35, "stone": 1.0, "brick": 0.8, "concrete": 0.7}[kind]
    surf = grain * relief * (0.02 * _noise(n, 1.5 * sc + 0.5, seed + 21) + 0.02 * _noise(n, 6 * sc, seed + 22))
    jg = g("shape", "joint_grain")
    sand = 0.03 * jg * _noise(n, 1.2 * sc + 0.5, seed + 23)
    h_piece = jl + (top - jl) * prof + surf
    h = h_piece * cover + (jl * 0.95 + sand) * (1 - cover)

    # colour
    cols = [core.hex_rgb(g("colors", f"c{i}")) for i in range(1, 5)]
    w = np.array([g("colors", f"w{i}") for i in range(1, 5)], np.float64)
    if w.sum() <= 0:
        w[0] = 1
    cum = np.cumsum(w / w.sum())
    pick = np.searchsorted(cum, rr[..., 3] * 0.999999)
    base = np.stack(cols)[pick]
    if g("colors", "alt_use"):
        base = np.where((region == 2)[..., None], core.hex_rgb(g("colors", "ca")), base)
    if g("colors", "by_class"):
        base = np.stack(cols)[np.clip(region.astype(np.int64) - 1, 0, 3)]
    if lay.get("_rgb") is not None:
        base = lay["_rgb"]
    if g("colors", "pic_use") and pic:
        base = _picture_colours(base, pic, prep, inv, len(uniq), n,
                                g("colors", "pic_mix"), int(g("colors", "pic_levels")))
    tv = g("surface", "tone_var"); hv = g("surface", "hue_var")
    col = base * (1 + tv * (rr[..., 4:5] - 0.5) * 2) * (1 + hv * (rr[..., 5:8] - 0.5) * 2)
    mot = g("surface", "mottle")
    if mot > 0:
        ms = g("surface", "mottle_scale") * sc
        col = col * (1 + mot * (0.7 * _noise(n, ms, seed + 31) + 0.3 * _noise(n, ms / 4, seed + 32)))[..., None]
    grd = g("surface", "gradient")
    col = col * (1 + grd * (an - 0.5) * (rr[..., 8] - 0.5) * 4 + grd * (cnorm - 0.5) * (rr[..., 9] - 0.5) * 4)[..., None]
    sp = g("surface", "speckle")
    if sp > 0:
        dots = _noise(n, 1.1 * sc + 0.4, seed + 33)
        thr = 3.4 - 1.4 * sp
        col = col * (1 - 0.18 * _smooth(thr, thr + 0.3, dots))[..., None]
        col = col * (1 + 0.10 * _smooth(thr, thr + 0.3, -dots))[..., None]

    rough_extra = np.zeros((n, n))
    if kind == "wood":
        gf = g("wood", "grain_freq"); gl = g("wood", "grain_line"); gd = g("wood", "grain_dark")
        gw = g("wood", "grain_wave"); gs = g("wood", "grain_stretch")
        wav = core.sample_wrap(_noise(n, 22 * sc + 1, seed + 41), across + rr[..., 10] * n, along / gs + rr[..., 11] * n)
        phase = across / (100 * sc) * gf + gw * wav + rr[..., 12] * 10
        ks = g("wood", "knot_size") * sc
        kn = g("wood", "knots")
        for k in range(3):
            exists = rr[..., 13 + k] < kn / 3.0
            ka = (0.1 + 0.8 * rr[..., (k * 3 + 1) % 16]) * alen
            kc = (0.25 + 0.5 * rr[..., (k * 3 + 2) % 16]) * clen
            d = np.sqrt(((along - ka) / (ks * 2.2)) ** 2 + ((across - kc) / ks) ** 2)
            bump = np.where(exists, 1.6 / (1 + d * d), 0)
            phase = phase + bump * np.sign(across - kc + 1e-6)
            core_m = np.where(exists, _smooth(0.55, 0.35, d), 0)
            col = col * (1 - 0.35 * core_m)[..., None]
            h = h - 0.02 * core_m * cover
        fr = phase - np.floor(phase)
        dl = np.minimum(fr, 1 - fr)
        line = 1 - _smooth(gl * 0.5, gl, dl)
        col = col * (1 - gd * line)[..., None] * (1 + 0.05 * np.sin(2 * np.pi * phase * 0.37 + rr[..., 6] * 6))[..., None]
        h = h - 0.012 * line * cover
        rough_extra += 0.05 * line

    if lay.get("_relief") is not None:
        h = h + lay["_relief"] * 0.1 * cover
    h, col = _apply_field(rec, h, col, cover, rr, n, sc, pic, g)

    ed = g("surface", "edge_dirt")
    col = col * (1 - ed * np.exp(-np.clip(di, 0, None) / (3.5 * sc + 0.5)))[..., None]
    ew = g("surface", "edge_wear")
    if ew > 0:
        col = col + (1 - col) * (ew * (1 - e) * (di > 0))[..., None]
    jc = core.hex_rgb(g("colors", "joint_color")) * (1 + jg * (0.12 * _noise(n, 2 * sc + 0.5, seed + 51) + 0.06 * _noise(n, 12 * sc + 1, seed + 52)))[..., None]
    col = col * cover[..., None] + jc * (1 - cover[..., None])
    col = np.clip(col, 0, 1)

    lc = None
    if sd is not None:
        hw = jw if dstyle == "joint" else max(float(dcfg.get("width", 8)) * sc * 0.5, 0.6)
        lc = _smooth(hw + 0.7, hw - 0.7, sd)                # 1 on the drawn line, antialiased
        lp = np.sqrt(np.clip(1 - (np.clip(sd, 0, None) / max(hw, 0.6)) ** 2, 0, 1))
        if dstyle == "groove":
            h = h - max(0.12, 0.8 * g("shape", "joint_depth")) * lp
        elif dstyle == "ridge":
            h = h + 0.16 * lp
        dc = dcfg.get("color") or (g("colors", "joint_color") if dstyle in ("joint", "groove", "paint") else None)
        if dc:
            col = np.clip(col * (1 - lc[..., None]) + core.hex_rgb(dc) * lc[..., None], 0, 1)

    # maps
    h = np.clip(h, 0, None)
    h = h / max(h.max(), 1e-6)
    nrm = core.normal_gl(h, g("maps", "normal_strength") * sc * 3)
    ao_raw = core.ao_from_height(h, max(jw + bevel * 0.5, 1.0))
    ao = 1 - g("maps", "ao_strength") * (1 - ao_raw)
    rough = (g("maps", "rough_piece") + g("maps", "rough_var") * (0.6 * _noise(n, 20 * sc + 1, seed + 61) + 0.8 * (rr[..., 14] - 0.5))) * cover \
        + g("maps", "rough_joint") * (1 - cover) + rough_extra
    if lc is not None and dstyle == "groove":
        rough = rough * (1 - lc) + g("maps", "rough_joint") * lc
    return {"COL": col, "NRM": nrm, "HEIGHT": h, "AO": np.clip(ao, 0, 1), "ROUGH": np.clip(rough, 0, 1),
            "INFO": lay.get("_info", ""), "GRID": lay.get("_grid")}


def _kmeans(x, w, k, iters=20):
    """Weighted k-means (k-means++ start, fixed seed) -> centres."""
    rng = np.random.default_rng(0)
    c = [x[np.argmax(w)]]
    for _ in range(1, k):
        d = np.min(((x[:, None, :] - np.array(c)[None]) ** 2).sum(-1), 1) * w
        if d.sum() <= 0:
            break
        c.append(x[rng.choice(len(x), p=d / d.sum())])
    c = np.array(c)
    for _ in range(iters):
        lab = np.argmin(((x[:, None, :] - c[None]) ** 2).sum(-1), 1)
        for i in range(len(c)):
            m = lab == i
            if m.any():
                c[i] = (x[m] * w[m, None]).sum(0) / w[m].sum()
    return c, lab


def _picture_colours(base, pic, prep, inv, count, n, mix, levels):
    """Mean colour of the picture under every piece (optionally snapped to a palette of `levels` smalti)."""
    img = periodic.load_rgb(pic, n, *prep)
    flat = inv.ravel()
    cnt = np.maximum(np.bincount(flat, minlength=count), 1).astype(np.float64)
    pc = np.stack([np.bincount(flat, img[..., c].ravel(), minlength=count) / cnt for c in range(3)], -1)
    if levels >= 2 and count > levels:
        cent, lab = _kmeans(pc, cnt, levels)
        pc = cent[lab]
    return base * (1 - mix) + pc[inv] * mix


def _field_value(rec, n, sc, pic, g):
    """The selected field at n*n (scalar, ~-1..1) and, for the Gaussian sample texture, its colours."""
    from . import fields, seamless
    t = g("field", "type"); fs = int(g("field", "fseed"))
    if t == "perlin":
        return fields.perlin(n, int(g("field", "cells")), int(g("field", "octaves")), float(g("field", "gain")), fs, g("field", "noise_mode")), None
    if t == "worley":
        return fields.worley(n, int(g("field", "cells")), float(g("field", "jitter")), fs, g("field", "worley_mode")), None
    if t == "fourier":
        return fields.fourier(n, float(g("field", "beta")), float(g("field", "f_lo")), float(g("field", "f_hi")),
                              float(g("field", "aniso")), float(g("field", "angle")), fs), None
    if t == "gauss":
        if not pic:
            return None, None
        work = 1024
        rgb = _gauss_cached(pic, picture_prep(rec)[0], work, float(g("field", "gscale")), fs)
        from .layouts import _fourier_resize
        rgb = _fourier_resize(rgb, n)
        lum = rgb @ np.array([0.299, 0.587, 0.114])
        return (lum - lum.mean()) / (lum.std() + 1e-9) * 0.45, rgb
    if t == "rd":
        f = fields.gray_scott(256, g("field", "rd_preset"), float(g("field", "rd_scale")), 4000, fs)
        return ndimage.zoom(f, n / 256, order=3, mode="grid-wrap")[:n, :n], None
    if t == "veins":
        seg = fields.lsystem_segments(g("field", "lsys"), int(g("field", "l_iters")), 6.0, int(g("field", "l_copies")),
                                      float(g("field", "l_size")), fs)
        m = fields.lines_mask(seg, n, 1)
        d = fields.line_distance(m)
        w = float(g("field", "l_width")) * sc + 0.5
        return 0.9 * np.exp(-(d / w) ** 2) - 0.45, None
    return None, None


_GAUSS = {}


def _gauss_cached(pic, fit, work, scale, seed):
    import os
    from . import seamless
    key = (pic, os.path.getmtime(pic), fit, work, scale, seed)
    if key not in _GAUSS:
        if len(_GAUSS) > 4:
            _GAUSS.clear()
        sample = periodic.load_rgb(pic, max(32, int(work * scale)), fit)
        _GAUSS[key] = seamless.adsn(sample, work, scale, seed)
    return _GAUSS[key]


def _apply_field(rec, h, col, cover, rr, n, sc, pic, g):
    if g("field", "type") == "off":
        return h, col
    f, rgb = _field_value(rec, n, sc, pic, g)
    if f is None:
        return h, col
    if g("field", "per_piece"):
        oy = rr[..., 10] * n; ox = rr[..., 11] * n
        yy, xx = np.mgrid[0:n, 0:n].astype(np.float64)
        f = core.sample_wrap(f, yy + oy, xx + ox)
        if rgb is not None:
            rgb = np.stack([core.sample_wrap(rgb[..., c], yy + oy, xx + ox) for c in range(3)], -1)
    ca = g("field", "col_amt"); mode = g("field", "col_mode")
    if ca != 0:
        if mode == "replace" and rgb is not None:
            col = col * (1 - abs(ca)) + rgb * abs(ca)
        elif mode == "ramp":
            t = np.clip(f / 0.9 + 0.5, 0, 1)[..., None]
            ramp = core.hex_rgb(g("colors", "c1")) * (1 - t) + core.hex_rgb(g("colors", "c2")) * t
            col = col * (1 - abs(ca)) + ramp * abs(ca)
        else:
            # darken by multiplying, lighten towards white: the colour never collapses to black or burns out
            t = np.clip(ca * 1.2 * f, -0.95, 0.95)[..., None]
            col = np.where(t < 0, col * (1 + t), col + (1 - np.clip(col, 0, 1)) * t * 0.8)
    ra = g("field", "rel_amt")
    if ra != 0:
        rm = g("field", "rel_mode")
        if rm == "raw":
            prof = f
        else:
            inside = f > g("field", "sdf_thr")
            w = g("field", "sdf_px") * sc + 0.5
            sd = core.periodic_edt(inside, pad=max(16, int(w * 3))) - core.periodic_edt(~inside, pad=max(16, int(w * 3)))
            prof = np.clip(sd / w, -1, 1) * 0.5
            if rm == "engraved":
                prof = -prof                                   # the shapes go down instead of up
        h = h + ra * 0.12 * prof * cover
    return h, np.clip(col, 0, None)
