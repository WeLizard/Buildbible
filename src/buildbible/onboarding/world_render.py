"""What a world plan gives to read: the map image with a metre grid and the list with coordinates.

``out/map.png`` — the whole map; ``out/world.md`` — the list for agents (plots, houses, driveways, roads,
sidewalks, lights, trees…); ``out/world.json`` — the same list as data. A crop of any region is drawn on
request (``render``). The colours are those of a technical plan, so nobody takes it for the game's art:
a pale grey sheet, a blue-grey grid, signed every 10 m on all four edges.

Pillow draws; it is an optional dependency (``workbench``). Without it the list is still written.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ..storage.safe_io import atomic_write_file_cas
from .world_map import edge_of

SHEET = (233, 235, 239)
GRID_FINE = (214, 219, 228)
GRID_MAJOR = (160, 172, 192)
LABEL = (40, 52, 76)
MAX_SIDE = 4096


def _rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _font(size: int):
    from PIL import ImageFont
    for name in ("DejaVuSans.ttf", "arial.ttf", "segoeui.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _fmt(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") if abs(v - round(v)) > 0.05 else str(int(round(v)))


def box_text(b: Sequence[float]) -> str:
    return f"x {_fmt(b[0])}…{_fmt(b[2])}, z {_fmt(b[1])}…{_fmt(b[3])} ({_fmt(b[2] - b[0])}×{_fmt(b[3] - b[1])} м)"


def render(dump: Dict[str, Any], analysis: Dict[str, Any], region: Optional[Sequence[float]] = None,
           scale: Optional[float] = None, hide: Sequence[str] = (), labels: bool = True):
    """The plan as a PIL image. ``region`` = x0, z0, x1, z1 in metres; ``scale`` = pixels per metre."""
    from PIL import Image, ImageDraw
    b = analysis["bounds"]
    x0, z0, x1, z1 = region if region else (math.floor(b[0] / 10) * 10 - 5, math.floor(b[1] / 10) * 10 - 5,
                                            math.ceil(b[2] / 10) * 10 + 5, math.ceil(b[3] / 10) * 10 + 5)
    if x1 <= x0 or z1 <= z0:
        raise ValueError("Пустая область карты")
    if scale is None:
        scale = max(2.0, min(12.0, 2400 / max(x1 - x0, z1 - z0)))
    scale = min(scale, MAX_SIDE / max(x1 - x0, z1 - z0))
    margin = 34
    width, height = int((x1 - x0) * scale) + 2 * margin, int((z1 - z0) * scale) + 2 * margin
    im = Image.new("RGB", (width, height), SHEET)
    d = ImageDraw.Draw(im)

    def P(x, z):
        return (margin + (x - x0) * scale, margin + (z1 - z) * scale)

    # grid: 1 m when it is wide enough to see, 5 m, 10 m signed
    for step, color in ((1, GRID_FINE), (5, GRID_FINE), (10, GRID_MAJOR)):
        if step * scale < 6:
            continue
        for gx in range(int(math.ceil(x0 / step)) * step, int(x1) + 1, step):
            d.line([P(gx, z0), P(gx, z1)], fill=color, width=1)
        for gz in range(int(math.ceil(z0 / step)) * step, int(z1) + 1, step):
            d.line([P(x0, gz), P(x1, gz)], fill=color, width=1)
    layers = {l["id"]: l for l in analysis["layers"]}
    objects = dump.get("objects") or []
    order = analysis.get("draw_order") or [l["id"] for l in analysis["layers"]]
    rank = {k: n for n, k in enumerate(order)}
    rows = sorted(analysis["objects"], key=lambda v: (not v.get("under"), rank.get(v["layer"], 7)))
    for v in rows:
        layer = layers.get(v["layer"])
        if layer is None or v["layer"] in hide or layer["shape"] == "point":
            continue
        obj = objects[v["i"]]
        ob = obj.get("bounds") or [0] * 6
        if ob[3] < x0 or ob[0] > x1 or ob[5] < z0 or ob[2] > z1:
            continue
        color = _rgb(layer["color"])
        if layer["shape"] == "area" and obj.get("tris"):
            t = obj["tris"]
            for k in range(0, len(t) - 8, 9):
                d.polygon([P(t[k], t[k + 2]), P(t[k + 3], t[k + 5]), P(t[k + 6], t[k + 8])], fill=color)
        elif obj.get("islands") and v.get("body") == "parts" and layer["shape"] != "area" and (edge := edge_of(obj["islands"])):
            for ax, az, bx, bz in edge:
                d.line([P(ax, az), P(bx, bz)], fill=color)
        elif obj.get("islands") and v.get("body") != "hull":
            for ib in obj["islands"]:
                d.rectangle([P(ib[0], ib[5]), P(ib[3], ib[2])], outline=color, fill=color if v.get("body") else None)
        elif obj.get("hull") and len(obj["hull"]) >= 3:
            pts = [P(x, z) for x, z in obj["hull"]]
            if layer["shape"] == "area":
                d.polygon(pts, fill=color)
            else:
                d.polygon(pts, outline=color)
    over = Image.new("RGBA", im.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    for kind, pts in (analysis.get("points") or {}).items():
        layer = layers.get(kind)
        if layer is None or kind in hide:
            continue
        color = _rgb(layer["color"]) + (150 if kind == "tree" else 255,)
        for p in pts:
            if not (x0 <= p["x"] <= x1 and z0 <= p["z"] <= z1):
                continue
            cx, cy = P(p["x"], p["z"])
            r = max(3.0, min(p.get("r", 0.4), 3.0) * scale) if kind == "tree" else 4.0
            if p.get("inside"):
                od.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=color)
            elif kind == "light":
                od.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=color, outline=(60, 45, 0, 255), width=2)
            elif kind == "tree":
                od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color, outline=(20, 70, 40, 200))
            else:
                od.rectangle([cx - 3, cy - 3, cx + 3, cy + 3], fill=color, outline=(20, 20, 20, 255))
    im = Image.alpha_composite(im.convert("RGBA"), over).convert("RGB")
    d = ImageDraw.Draw(im)
    font, small = _font(13), _font(11)
    taken: List[tuple] = []
    if labels:
        for house in analysis.get("houses") or []:
            hb = house["box"]
            d.rectangle([P(hb[0], hb[3]), P(hb[2], hb[1])], outline=(110, 40, 36), width=1)
            hx, hz = (hb[0] + hb[2]) / 2, (hb[1] + hb[3]) / 2
            if x0 <= hx <= x1 and z0 <= hz <= z1:
                _halo(d, P(hx, hz), f"{house['id']} {house['group']}", font, taken)
        for lot in analysis.get("lots") or []:
            for drive in lot["drives"]:
                r = drive["rect"]
                wide = drive.get("kind") == "drive"
                d.rectangle([P(r[0], r[3]), P(r[2], r[1])], outline=(200, 60, 20) if wide else (120, 90, 200), width=2)
        for row in (analysis.get("roads") or [])[:12]:
            bx = row["rects"][0] if row.get("rects") else row["box"]
            cx, cz = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
            if x0 <= cx <= x1 and z0 <= cz <= z1:
                _halo(d, P(cx, cz), row["id"], small, taken)
    # coordinates on all four edges, every 10 m
    for gx in range(int(math.ceil(x0 / 10)) * 10, int(x1) + 1, 10):
        px, _ = P(gx, z0)
        for y in (4, height - margin + 6):
            d.text((px - 10, y), str(gx), fill=LABEL, font=small)
    for gz in range(int(math.ceil(z0 / 10)) * 10, int(z1) + 1, 10):
        _, py = P(x0, gz)
        d.text((3, py - 7), str(gz), fill=LABEL, font=small)
        d.text((width - margin + 3, py - 7), str(gz), fill=LABEL, font=small)
    d.text((margin, height - 16), "X → восток   Z ↑ север   метры   " + str(analysis.get("map") or ""), fill=LABEL, font=small)
    _legend(d, analysis, hide, width, margin, small)
    return im


def _halo(d, xy, text, font, taken=None):
    x, y = xy
    w = d.textlength(text, font=font)
    box = (x - w / 2 - 3, y - 9, x + w / 2 + 3, y + 8)
    if taken is not None:
        if any(box[0] < t[2] and t[0] < box[2] and box[1] < t[3] and t[1] < box[3] for t in taken):
            return
        taken.append(box)
    d.rectangle([x - w / 2 - 3, y - 9, x + w / 2 + 3, y + 8], fill=(255, 255, 255))
    d.text((x - w / 2, y - 8), text, fill=LABEL, font=font)


def _legend(d, analysis, hide, width, margin, font):
    y = margin + 6
    x = width - margin - 170
    shown = [l for l in analysis["layers"] if l["count"] and l["id"] not in hide]
    d.rectangle([x - 8, y - 6, x + 162, y + 18 * len(shown) + 40], fill=(255, 255, 255), outline=GRID_MAJOR)
    for l in shown:
        d.rectangle([x, y + 2, x + 14, y + 14], fill=_rgb(l["color"]), outline=(90, 90, 90))
        d.text((x + 20, y), l["title"], fill=LABEL, font=font)
        y += 18
    d.rectangle([x, y + 2, x + 14, y + 14], outline=(200, 60, 20), width=2)
    d.text((x + 20, y), "Подъезд к улице", fill=LABEL, font=font)
    y += 18
    d.rectangle([x, y + 2, x + 14, y + 14], outline=(120, 90, 200), width=2)
    d.text((x + 20, y), "Дорожка к улице", fill=LABEL, font=font)


def summary_lines(analysis: Dict[str, Any], region: Optional[Sequence[float]] = None) -> List[str]:
    """The list for an agent: one fact per line, coordinates in metres."""
    def inside(b):
        return region is None or not (b[2] < region[0] or b[0] > region[2] or b[3] < region[1] or b[1] > region[3])
    src = analysis.get("source") or {}
    b = analysis["bounds"]
    out = [f"# План мира: {analysis.get('map') or src.get('name') or ''}",
           f"Источник: {src.get('kind', '?')} {src.get('name') or src.get('scene') or ''}, выгружено {src.get('exported_at', '?')}.",
           "Оси: X вправо (восток), Z вверх по карте (север), Y — высота. Всё в метрах, мировые координаты сцены.",
           f"Границы: {box_text(b)}."]
    if region:
        out.append(f"Показана область: {box_text(region)}.")
    out.append("")
    out.append("## Слои")
    out += [f"- {l['title']} ({l['id']}): объектов {l['count']}" for l in analysis["layers"] if l["count"]]
    lots = [l for l in analysis.get("lots") or [] if inside(l["box"])]
    if lots:
        out += ["", "## Участки с домами", "Участок — группа объектов с одним именем до «__». Подъезд (шире 2,5 м) и дорожка — прямоугольники мощения участка, которые касаются уличного асфальта или тротуара; «к улице у» — где касаются."]
        for lot in lots:
            ground = f", мощение на y {_fmt(lot['ground'])}" if lot.get("ground") is not None else ""
            out.append(f"- **{lot['group']}**: участок {box_text(lot['box'])}; дом {lot.get('house_id', '')} {box_text(lot['house'])}, верх дома y {_fmt(lot['house_top'])}{ground}")
            for dr in lot["drives"]:
                what = "подъезд" if dr.get("kind") == "drive" else "дорожка"
                out.append(f"  - {what} {box_text(dr['rect'])} → к улице у ({_fmt(dr['touch'][0])}, {_fmt(dr['touch'][1])})")
    houses = [h for h in analysis.get("houses") or [] if inside(h["box"])]
    if houses:
        out += ["", "## Дома", "Дом — соприкасающиеся части слоя «Дома»; имя — группа, у которой в нём больше всего площади."]
        for h in houses:
            out.append(f"- **{h['id']}** {h['group']}: {box_text(h['box'])}, низ y {_fmt(h['base'])}, верх y {_fmt(h['top'])}, частей {h['parts']}")
    for key, title in (("roads", "Дороги (уличный асфальт)"), ("walks", "Тротуары и уличное мощение"), ("paths", "Дорожки")):
        rows = [r for r in analysis.get(key) or [] if inside(r["box"])]
        if not rows:
            continue
        out += ["", f"## {title}", "Кусок — связная поверхность; прямоугольники — из чего он состоит, крупные первыми."]
        for r in rows:
            out.append(f"- **{r['id']}**: {box_text(r['box'])}, площадь {_fmt(r['area'])} м²")
            for rect in r["rects"][:8]:
                out.append(f"  - {box_text(rect)}")
    layers = {l["id"]: l for l in analysis["layers"]}
    for kind, pts in (analysis.get("points") or {}).items():
        pts = [p for p in pts if region is None or (region[0] <= p["x"] <= region[2] and region[1] <= p["z"] <= region[3])]
        if not pts:
            continue
        title = layers.get(kind, {}).get("title", kind)
        outside = [p for p in pts if not p.get("inside")]
        inside_n = len(pts) - len(outside)
        out += ["", f"## {title}: {len(outside)} снаружи" + (f", ещё {inside_n} в домах" if inside_n else "")]
        for p in sorted(outside, key=lambda p: (-p["z"], p["x"]))[:300]:
            out.append(f"- ({_fmt(p['x'])}, {_fmt(p['z'])}) y {_fmt(p['y'])}…{_fmt(p['top'])} — {p.get('name') or ''}")
        if inside_n:
            by_house: Dict[str, int] = {}
            for p in pts:
                if p.get("inside"):
                    by_house[p["inside"]] = by_house.get(p["inside"], 0) + 1
            out.append("- внутри: " + ", ".join(f"{k} — {v}" for k, v in by_house.items()))
    return out


def write_outputs(folder: Path, dump: Dict[str, Any], analysis: Dict[str, Any]) -> Dict[str, str]:
    out = Path(folder) / "out"
    out.mkdir(parents=True, exist_ok=True)
    lists = {k: analysis.get(k) for k in ("map", "source", "bounds", "layers", "lots", "houses", "roads", "walks", "paths", "points", "dump_sha256")}
    atomic_write_file_cas(out / "world.json", json.dumps(lists, ensure_ascii=False, indent=1) + "\n")
    atomic_write_file_cas(out / "world.md", "\n".join(summary_lines(analysis)) + "\n")
    written = {"list": str(out / "world.md"), "data": str(out / "world.json")}
    try:
        im = render(dump, analysis)
    except ImportError:
        return written
    im.save(out / "map.png")
    written["map"] = str(out / "map.png")
    return written
