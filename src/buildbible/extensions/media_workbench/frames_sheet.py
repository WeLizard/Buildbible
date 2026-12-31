"""A review sheet of frames «до | после | эталон»: the difference map, the coordinate grid and the camera check.

A row of the sheet is a view (a frame with one name in every set); the columns are the sets in the given order and,
with two sets or more, the difference map of the second against the first. Views can be ordered by the strength of the
change; the place of the strongest change is added as a close-up. Every pair of frames is checked to come from the
same camera: the size, the shift of the picture (phase correlation) and the share of changed pixels. Pairs that cannot
be compared are marked on the sheet and in the report.

A set is a folder of pictures, a zip of pictures, a video (frames are taken by ffmpeg) or one picture. The code knows
nothing of a project: pictures, videos and numbers. Used by the operation ``frames-sheet``
(``extensions/workbench/frames.py``) — the gates of every workplace compare two takes with it — and as a command:

    python -m buildbible.extensions.media_workbench.frames_sheet --out sheet.jpg до=run1 после=run2
    python -m buildbible.extensions.media_workbench.frames_sheet --out sheet.jpg --split before,after place
    python -m buildbible.extensions.media_workbench.frames_sheet --out sheet.jpg --video-frames 12 бег=run.mp4

Output: <out> (the first page), <out>_02.jpg … when there are many views, <out>.json — the report: views, numbers,
warnings.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import shutil
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tga", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
FONT_FILES = ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
BG, INK, MUTED, WARN, GRID = (24, 24, 28), (236, 236, 240), (150, 150, 160), (255, 120, 90), (255, 255, 255)
CHANGE_LEVEL = 12  # 0..255: a pixel differs if its largest channel difference is above this
PAGE_HEIGHT = 4200  # px: a longer sheet is split into pages so that viewers do not shrink it


def font(size: int) -> "ImageFont.FreeTypeFont | ImageFont.ImageFont":
    for name in FONT_FILES:
        if Path(name).is_file():
            return ImageFont.truetype(name, size)
    return ImageFont.load_default()


# ---- reading sets ------------------------------------------------------------------------------------------------


@dataclass
class FrameSet:
    label: str
    frames: Dict[str, Path]  # view name -> image file
    source: str
    notes: List[str] = field(default_factory=list)


def natural_key(text: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def _images_in(folder: Path) -> Dict[str, Path]:
    files = sorted((p for p in folder.rglob("*") if p.suffix.lower() in IMAGE_EXT and p.is_file()),
                   key=lambda p: natural_key(p.relative_to(folder).as_posix()))
    found: Dict[str, Path] = {}
    for p in files:
        rel = p.relative_to(folder).with_suffix("").as_posix()
        found[rel] = p
    return found


@dataclass
class Programs:
    """How video frames are taken: the decoder (``ffmpeg``), its neighbour that tells the length (``ffprobe``) and the
    way to run them — a job runs them through ``jobs.run_program`` (windowless, stopped with the job)."""
    ffmpeg: str = "ffmpeg"
    ffprobe: Optional[str] = "ffprobe"
    run: Optional[Callable[[List[str]], str]] = None  # argv -> standard output; raises when the program fails

    def call(self, argv: List[str]) -> str:
        if self.run is not None:
            return self.run(argv)
        from ...onboarding import proctree  # the command line: windowless, the whole tree stopped on a timeout

        out = proctree.run_output(argv, timeout=600)
        if out is None:
            raise ValueError(f"{Path(argv[0]).stem} не отработал: {Path(argv[-1]).name}")
        return out


def _video_frames(video: Path, work: Path, count: int, times: Optional[Sequence[float]],
                  programs: Programs) -> Dict[str, Path]:
    duration = float("inf")  # exact seconds need no length: the decoder stops at the last frame
    if not times:
        if not programs.ffprobe:
            raise ValueError("Чтобы взять кадры из видео, нужна программа ffprobe рядом с ffmpeg")
        probe = programs.call([programs.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                               str(video)])
        try:
            duration = float(probe.strip())
        except ValueError:
            raise ValueError(f"Не узнать длину видео {video.name}: укажите секунды кадров вручную") from None
        count = max(1, count)
        times = [duration * (i + 0.5) / count for i in range(count)]
    out = work / ("v_" + re.sub(r"[^A-Za-z0-9]+", "_", video.stem)[:40] + f"_{len(list(work.iterdir()))}")
    out.mkdir(parents=True, exist_ok=True)
    frames: Dict[str, Path] = {}
    for t in times:
        t = min(max(0.0, float(t)), max(0.0, duration - 0.04))
        name = f"t{t:07.2f}s"
        target = out / f"{name}.png"
        programs.call([programs.ffmpeg, "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                       str(target)])
        if target.is_file():
            frames[name] = target
    return frames


def keep_views(frames: Dict[str, Path], patterns: Sequence[str]) -> Dict[str, Path]:
    """Only the views whose name (path inside the set, without extension) matches one of the shell patterns."""
    if not patterns:
        return frames
    return {k: v for k, v in frames.items() if any(fnmatch.fnmatchcase(k, p) for p in patterns)}


def read_set(label: str, path: Path, work: Path, video_frames: int, times: Optional[Sequence[float]],
             programs: Optional[Programs] = None) -> FrameSet:
    path = Path(path)
    if path.is_dir():
        return FrameSet(label, _images_in(path), str(path))
    suffix = path.suffix.lower()
    if suffix == ".zip":
        target = work / ("z_" + re.sub(r"[^A-Za-z0-9]+", "_", label)[:20] + f"_{len(list(work.iterdir()))}")
        with zipfile.ZipFile(path) as z:
            for member in z.infolist():
                name = Path(member.filename)
                if member.is_dir() or name.is_absolute() or ".." in name.parts:
                    continue
                if name.suffix.lower() in IMAGE_EXT:
                    z.extract(member, target)
        return FrameSet(label, _images_in(target), str(path))
    if suffix in VIDEO_EXT:
        return FrameSet(label, _video_frames(path, work, video_frames, times, programs or Programs()), str(path))
    if suffix in IMAGE_EXT:
        return FrameSet(label, {path.stem: path}, str(path))
    raise ValueError(f"Не понимаю набор «{label}»: {path} — нужна папка, zip, видео или картинка")


def split_by_suffix(base: FrameSet, suffixes: Sequence[str]) -> List[FrameSet]:
    """<view>_before / <view>_after in one folder -> sets 'before' and 'after' with the view names without the tail."""
    sets = []
    for s in suffixes:
        tail = "_" + s
        frames = {k[: -len(tail)]: v for k, v in base.frames.items() if k.endswith(tail)}
        sets.append(FrameSet(s, frames, base.source))
    return sets


def match_views(sets: List[FrameSet], by_order: bool, keep_order: bool = False) -> Tuple[List[str], List[FrameSet],
                                                                                         List[str]]:
    """The common list of views. By name: the union in natural order, missing cells stay empty.
    By order: the i-th frame of every set is view i (for runs whose file names carry a time stamp)."""
    notes: List[str] = []
    if by_order:
        n = max(len(s.frames) for s in sets)
        renamed = []
        for s in sets:
            items = list(s.frames.items())
            renamed.append(FrameSet(s.label, {f"{i + 1:03d}": p for i, (_, p) in enumerate(items)}, s.source))
            if len(items) != n:
                notes.append(f"в наборе «{s.label}» {len(items)} кадров из {n}")
        return [f"{i + 1:03d}" for i in range(n)], renamed, notes
    names: List[str] = []
    for s in sets:
        for k in s.frames:
            if k not in names:
                names.append(k)
    if not keep_order:  # keep_order: the views as the sets list them (the poses of a Blender run in the asked order)
        names.sort(key=natural_key)
    for s in sets:
        missing = [k for k in names if k not in s.frames]
        if missing and len(sets) > 1:
            notes.append(f"в наборе «{s.label}» нет видов: " + ", ".join(missing[:8]) + (" …" if len(missing) > 8 else ""))
    return names, sets, notes


# ---- comparing two frames ----------------------------------------------------------------------------------------


def _gray(img: Image.Image, side: int = 512) -> np.ndarray:
    small = img.convert("L")
    scale = side / max(small.size)
    if scale < 1:
        small = small.resize((max(1, round(small.width * scale)), max(1, round(small.height * scale))),
                             Image.Resampling.BILINEAR)
    return np.asarray(small, dtype=np.float32)


def phase_shift(a: Image.Image, b: Image.Image) -> Tuple[float, float, float]:
    """Shift of b against a in pixels of a (phase correlation on a downscaled grey copy) and the peak strength 0..1.
    A strong peak away from zero means the camera (or the whole picture) moved."""
    ga, gb = _gray(a), _gray(b.resize(a.size, Image.Resampling.BILINEAR) if b.size != a.size else b)
    h, w = ga.shape
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    fa, fb = np.fft.fft2((ga - ga.mean()) * win), np.fft.fft2((gb - gb.mean()) * win)
    cross = fa * np.conj(fb)
    cross /= np.abs(cross) + 1e-9
    corr = np.abs(np.fft.ifft2(cross))
    y, x = np.unravel_index(int(np.argmax(corr)), corr.shape)
    dy = y - h if y > h // 2 else y
    dx = x - w if x > w // 2 else x
    scale = a.width / w
    peak = float(corr.max() / (corr.sum() + 1e-9) * corr.size) / corr.size
    return float(-dx * scale), float(-dy * scale), min(1.0, peak * 50)


def hot_regions(mask: np.ndarray, block: int = 24, limit: int = 3) -> List[Tuple[int, int, int, int]]:
    """Places of change: the mask is cut into blocks, a block is hot when a sixth of it changed, neighbouring hot
    blocks make one place. Strongest (most changed pixels) first. Scattered specks (a clock in the HUD, noise) do not
    stretch one box over the whole frame."""
    h, w = mask.shape
    gh, gw = (h + block - 1) // block, (w + block - 1) // block
    padded = np.zeros((gh * block, gw * block), dtype=bool)
    padded[:h, :w] = mask
    counts = padded.reshape(gh, block, gw, block).sum(axis=(1, 3))
    hot = counts > block * block / 6
    seen = np.zeros_like(hot)
    found = []
    for gy, gx in zip(*np.nonzero(hot)):
        if seen[gy, gx]:
            continue
        stack, cells = [(gy, gx)], []
        seen[gy, gx] = True
        while stack:
            cy, cx = stack.pop()
            cells.append((cy, cx))
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < gh and 0 <= nx < gw and hot[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        ys = [c[0] for c in cells]
        xs = [c[1] for c in cells]
        weight = int(sum(counts[c] for c in cells))
        # the blocks only find the place; the box is the changed pixels themselves around it (one block of margin), so
        # a thin edge of the change in a cold neighbour block is not cut off
        x0, y0 = max(0, (min(xs) - 1) * block), max(0, (min(ys) - 1) * block)
        x1, y1 = min(w, (max(xs) + 2) * block), min(h, (max(ys) + 2) * block)
        py, px = np.nonzero(mask[y0:y1, x0:x1])
        found.append((weight, (int(x0 + px.min()), int(y0 + py.min()), int(x0 + px.max() + 1), int(y0 + py.max() + 1))))
    found.sort(key=lambda t: -t[0])
    return [b for _, b in found[:limit]]


@dataclass
class Diff:
    mean: float           # mean absolute difference, 0..255
    changed: float        # share of pixels that changed, 0..1
    box: Optional[Tuple[int, int, int, int]]  # the strongest connected place of change (x0, y0, x1, y1)
    regions: List[Tuple[int, int, int, int]]  # up to three places of change, strongest first
    shift: Tuple[float, float]
    same_camera: bool
    warnings: List[str]
    heat: Image.Image     # the second frame darkened, changed pixels in red by strength


def compare(a: Image.Image, b: Image.Image, ignore: Sequence[Tuple[int, int, int, int]] = (),
            fixed_camera: bool = False) -> Diff:
    """``fixed_camera``: the frames come from the same scripted camera (Blender shots), so a shift of the picture is the
    subject moving, not the camera — no camera warning (a whole changed outfit fools the phase correlation)."""
    warnings: List[str] = []
    if a.size != b.size:
        warnings.append(f"разный размер кадров: {a.width}×{a.height} и {b.width}×{b.height}")
        b = b.resize(a.size, Image.Resampling.BILINEAR)
    xa = np.asarray(a.convert("RGB"), dtype=np.int16)
    xb = np.asarray(b.convert("RGB"), dtype=np.int16)
    d = np.abs(xa - xb).max(axis=2).astype(np.float32)
    mask = d > CHANGE_LEVEL
    if ignore:
        for x0, y0, x1, y1 in ignore:
            mask[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = False
            d[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 0
    changed = float(mask.mean())
    regions = hot_regions(mask)
    box = regions[0] if regions else None
    dx, dy = (0.0, 0.0) if fixed_camera else phase_shift(a, b)[:2]
    moved = math.hypot(dx, dy) > max(2.0, 0.004 * a.width)
    if moved:
        warnings.append(f"камера сдвинута: кадр смещён на {dx:+.0f}, {dy:+.0f} px")
    if changed > 0.6 and not moved and not fixed_camera:
        warnings.append(f"изменилось {changed:.0%} кадра — проверь, та ли это точка съёмки и то же ли время суток")
    base = (np.asarray(b.convert("L"), dtype=np.float32) * 0.45)
    heat = np.stack([base, base, base], axis=2)
    strength = np.clip(d / 64.0, 0, 1)
    heat[..., 0] = np.where(mask, 90 + 165 * strength, heat[..., 0])
    heat[..., 1] = np.where(mask, heat[..., 1] * (1 - strength), heat[..., 1])
    heat[..., 2] = np.where(mask, heat[..., 2] * (1 - strength), heat[..., 2])
    return Diff(float(d.mean()), changed, box, regions, (dx, dy), not moved and a.size == b.size and changed <= 0.6,
                warnings, Image.fromarray(heat.astype(np.uint8)))


# ---- drawing -----------------------------------------------------------------------------------------------------


def fit(img: Image.Image, cell: Tuple[int, int]) -> Tuple[Image.Image, float]:
    scale = min(cell[0] / img.width, cell[1] / img.height)
    size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    return img.resize(size, Image.Resampling.LANCZOS), scale


def draw_grid(tile: Image.Image, scale: float, source_size: Tuple[int, int],
              f: "ImageFont.FreeTypeFont | ImageFont.ImageFont") -> None:
    """Lines every tenth of the frame with the coordinates of the source frame: a place named on the sheet is found
    in the full-size frame without recounting from the shrunk picture."""
    d = ImageDraw.Draw(tile, "RGBA")
    w, h = source_size
    for i in range(1, 10):
        x = round(w * i / 10 * scale)
        y = round(h * i / 10 * scale)
        d.line([(x, 0), (x, tile.height)], fill=(*GRID, 46), width=1)
        d.line([(0, y), (tile.width, y)], fill=(*GRID, 46), width=1)
        if i % 2 == 0:
            d.text((x + 2, 1), str(round(w * i / 10)), fill=(*GRID, 150), font=f)
            d.text((2, y + 1), str(round(h * i / 10)), fill=(*GRID, 150), font=f)


def outline(tile: Image.Image, box: Tuple[int, int, int, int], scale: float, colour=(255, 214, 0)) -> None:
    d = ImageDraw.Draw(tile)
    x0, y0, x1, y1 = (round(v * scale) for v in box)
    d.rectangle([x0, y0, max(x0 + 2, x1), max(y0 + 2, y1)], outline=colour, width=2)


def crop_box(box: Tuple[int, int, int, int], size: Tuple[int, int], min_side: int = 96) -> Tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    side = max(min_side, (x1 - x0) * 1.3, (y1 - y0) * 1.3)
    side = min(side, max(size))
    half = side / 2
    x0, y0 = max(0, cx - half), max(0, cy - half)
    x1, y1 = min(size[0], x0 + side), min(size[1], y0 + side)
    x0, y0 = max(0, x1 - side), max(0, y1 - side)
    return int(x0), int(y0), int(x1), int(y1)


@dataclass
class Row:
    view: str
    cells: List[Optional[Image.Image]]  # one per column (sets, then the difference)
    sources: List[Optional[Tuple[int, int]]]
    caption: List[str]
    warnings: List[str]
    box: Optional[Tuple[int, int, int, int]] = None
    zoom: bool = False


def build(sets: List[FrameSet], *, out: Path, title: str = "", cell: int = 600, grid: bool = True,
          by_order: bool = False, sort: bool = False, zoom: bool = True, only_changed: bool = False,
          pairs: Optional[Sequence[Tuple[int, int]]] = None,
          ignore: Sequence[Tuple[int, int, int, int]] = (), fixed_camera: bool = False,
          keep_order: bool = False) -> Dict:
    """Make the sheet pages and the report. ``pairs`` — which sets are compared (indexes); by default the second
    against the first. Returns the report (also written next to the sheet as <out>.json)."""
    if not sets or not any(s.frames for s in sets):
        raise ValueError("В наборах нет ни одного кадра")
    set_notes = [f"{s.label}: {n}" for s in sets for n in s.notes]
    views, sets, notes = match_views(sets, by_order, keep_order)
    notes = set_notes + notes
    compare_pair = list(pairs) if pairs is not None else ([(0, 1)] if len(sets) >= 2 else [])  # [] — no comparison
    columns = [s.label for s in sets] + [f"разница: {sets[b].label} − {sets[a].label}" for a, b in compare_pair]

    report_views = []
    rows: List[Row] = []
    for view in views:
        imgs = [Image.open(s.frames[view]).convert("RGB") if view in s.frames else None for s in sets]
        row = Row(view, list(imgs), [im.size if im else None for im in imgs], [], [])
        entry: Dict = {"view": view, "files": {s.label: str(s.frames[view]) for s in sets if view in s.frames}}
        for a, b in compare_pair:
            if imgs[a] is None or imgs[b] is None:
                row.cells.append(None)
                row.sources.append(None)
                continue
            diff = compare(imgs[a], imgs[b], ignore, fixed_camera)
            row.cells.append(diff.heat)
            row.sources.append(diff.heat.size)
            row.box = row.box or diff.box
            row.warnings += diff.warnings
            row.caption.append(f"изменилось {diff.changed:.1%}, ср. {diff.mean:.1f}")
            entry.setdefault("pairs", []).append({
                "before": sets[a].label, "after": sets[b].label, "changed": round(diff.changed, 5),
                "mean_abs": round(diff.mean, 3), "box": diff.box, "regions": diff.regions, "shift_px": [round(v, 1) for v in diff.shift],
                "same_camera": diff.same_camera, "warnings": diff.warnings})
        entry["change"] = max((p["changed"] for p in entry.get("pairs", [])), default=None)
        report_views.append(entry)
        rows.append(row)

    if only_changed:
        keep = {e["view"] for e in report_views if (e["change"] or 0) > 0.0005}
        rows = [r for r in rows if r.view in keep]
    if sort:
        order = {e["view"]: -(e["change"] or 0) for e in report_views}
        rows.sort(key=lambda r: order[r.view])
        report_views.sort(key=lambda e: order[e["view"]])  # the report reads in the same order as the sheet
    if zoom and compare_pair:
        zoomed: List[Row] = []
        for r in rows:
            zoomed.append(r)
            if r.box and any(r.cells[:len(sets)]):
                ref = next(s for s in r.sources if s)
                bx = crop_box(r.box, ref)
                if (bx[2] - bx[0]) * (bx[3] - bx[1]) < 0.5 * ref[0] * ref[1]:
                    crops = [c.crop(bx) if c is not None else None for c in r.cells]
                    zoomed.append(Row(r.view + " · крупно", crops, [c.size if c else None for c in crops],
                                      [f"рамка {bx[0]},{bx[1]}–{bx[2]},{bx[3]}"], [], zoom=True))
        rows = zoomed

    pages = draw_pages(rows, columns, title=title, cell=cell, grid=grid, out=out, notes=notes)
    report = {"title": title, "sets": [{"label": s.label, "source": s.source, "frames": len(s.frames)} for s in sets],
              "columns": columns, "views": report_views, "notes": notes,
              "warnings": sorted({w for e in report_views for p in e.get("pairs", []) for w in p["warnings"]}),
              "comparable": all(p["same_camera"] for e in report_views for p in e.get("pairs", [])),
              "pages": [str(p) for p in pages]}
    Path(str(out) + ".json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return report


def draw_pages(rows: List[Row], columns: List[str], *, title: str, cell: int, grid: bool, out: Path,
               notes: List[str]) -> List[Path]:
    ratios = [c.width / c.height for r in rows for c in r.cells if c is not None and not r.zoom] or [1.0]
    ratio = sorted(ratios)[len(ratios) // 2]
    cw, ch = (cell, round(cell / ratio)) if ratio >= 1 else (round(cell * ratio), cell)
    pad, label_h, head_h = 8, 30, 84 if title else 40  # the column names stand clear of the first row
    f_title, f_head, f_cap, f_grid = font(30), font(20), font(17), font(12)
    width = pad + len(columns) * (cw + pad)
    row_h = [label_h + (min(cw, ch) if r.zoom else ch) + pad for r in rows]

    pages: List[List[int]] = [[]]
    used = head_h
    for i, h in enumerate(row_h):
        if pages[-1] and used + h > PAGE_HEIGHT:
            pages.append([])
            used = head_h
        pages[-1].append(i)
        used += h

    written: List[Path] = []
    out = Path(out)
    for n, idx in enumerate(pages, 1):
        foot = notes if n == len(pages) else []
        height = head_h + sum(row_h[i] for i in idx) + (24 * len(foot) + pad if foot else 0) + pad
        sheet = Image.new("RGB", (width, height), BG)
        d = ImageDraw.Draw(sheet)
        y = pad
        if title:
            d.text((pad, y), title + (f"  ·  лист {n} из {len(pages)}" if len(pages) > 1 else ""), fill=INK,
                   font=f_title)
            y += 38
        for c, name in enumerate(columns):
            d.text((pad + c * (cw + pad), y), name, fill=MUTED, font=f_head)
        y = head_h
        for i in idx:
            r = rows[i]
            box_h = min(cw, ch) if r.zoom else ch
            text = r.view + ("   " + " | ".join(r.caption) if r.caption else "")
            d.text((pad, y + 4), text, fill=INK, font=f_head)
            if r.warnings:
                w = "⚠ " + "; ".join(dict.fromkeys(r.warnings))
                tw = d.textlength(text, font=f_head)
                d.text((pad + tw + 16, y + 6), w, fill=WARN, font=f_cap)
            y += label_h
            for c, img in enumerate(r.cells):
                x = pad + c * (cw + pad)
                if img is None:
                    d.rectangle([x, y, x + cw, y + box_h], outline=(70, 70, 76))
                    d.text((x + 10, y + 10), "нет кадра", fill=MUTED, font=f_cap)
                    continue
                tile, scale = fit(img, (cw, box_h))
                if grid and not r.zoom:
                    draw_grid(tile, scale, img.size, f_grid)
                if r.box and not r.zoom:
                    outline(tile, r.box, scale)
                sheet.paste(tile, (x + (cw - tile.width) // 2, y + (box_h - tile.height) // 2))
            y += box_h + pad
        for line in foot:
            d.text((pad, y), line, fill=WARN, font=f_cap)
            y += 24
        target = out if n == 1 else out.with_name(f"{out.stem}_{n:02d}{out.suffix}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix.lower() in (".jpg", ".jpeg"):
            sheet.save(target, quality=90, subsampling=0)
        else:
            sheet.save(target, compress_level=3)
        written.append(target)
    return written


# ---- command line -------------------------------------------------------------------------------------------------


def parse_set(spec: str) -> Tuple[str, Path]:
    label, sep, path = spec.partition("=")
    if not sep or not label or re.match(r"^[A-Za-z]$", label):  # "C:/x" has no label
        return Path(spec).name or spec, Path(spec)
    return label, Path(path)


def pair(text: str) -> Tuple[int, int]:
    """«1-2» -> (0, 1): the sets to compare, counted from one."""
    a, _, b = text.partition("-")
    return int(a) - 1, int(b) - 1


def rectangle(text: str) -> Tuple[int, int, int, int]:
    """«x0,y0,x1,y1» in pixels of the frame."""
    x0, y0, x1, y1 = (int(v) for v in text.split(","))
    return x0, y0, x1, y1


def run(args: argparse.Namespace) -> Dict:
    if args.manifest:
        data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        for key, value in data.items():
            if key == "sets":
                args.sets = [f"{s['label']}={s['path']}" for s in value]
            elif hasattr(args, key.replace("-", "_")):
                setattr(args, key.replace("-", "_"), value)
    if not args.out:
        raise SystemExit("нужен --out (файл листа .jpg или .png)")
    if not args.sets:
        raise SystemExit("нужен хотя бы один набор кадров")
    times = [float(t) for t in str(args.times).split(",")] if args.times else None
    work = Path(tempfile.mkdtemp(prefix="sheet_", dir=os.environ.get("TEMP") or None))
    try:
        sets = [read_set(label, path, work, args.video_frames, times) for label, path in map(parse_set, args.sets)]
        for s in sets:
            s.frames = keep_views(s.frames, args.include or [])
        if args.split:
            if len(sets) != 1:
                raise SystemExit("--split делит один набор")
            sets = split_by_suffix(sets[0], [s.strip() for s in args.split.split(",") if s.strip()])
        pairs = [pair(p) for p in args.pairs.split(",")] if args.pairs else None
        return build(sets, out=Path(args.out), title=args.title or "", cell=args.cell, grid=not args.no_grid,
                     by_order=args.by_order, sort=args.sort, zoom=not args.no_zoom, only_changed=args.only_changed,
                     pairs=pairs, ignore=[rectangle(r) for r in args.ignore])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sheet", description=__doc__.split("\n\n")[0])
    p.add_argument("sets", nargs="*", help="label=path: папка, zip, видео или картинка; порядок = столбцы")
    p.add_argument("--out", help="файл листа .png; рядом <out>.json — отчёт")
    p.add_argument("--manifest", help="JSON с теми же ключами (sets: [{label, path}])")
    p.add_argument("--title", default="")
    p.add_argument("--cell", type=int, default=600, help="длинная сторона кадра на листе, px (по умолчанию 600)")
    p.add_argument("--split", help="одна папка → наборы по хвосту имени, напр. before,after")
    p.add_argument("--pairs", help="что с чем сравнивать, номера наборов: 1-2,1-3 (по умолчанию 1-2)")
    p.add_argument("--by-order", action="store_true", help="сопоставлять кадры по порядку, а не по имени")
    p.add_argument("--sort", action="store_true", help="виды по силе изменения, сильнее — выше")
    p.add_argument("--only-changed", action="store_true", help="только виды, где что-то изменилось")
    p.add_argument("--ignore", action="append", default=[],
                   help="не сравнивать прямоугольник x0,y0,x1,y1 в пикселях кадра (часы интерфейса); можно несколько")
    p.add_argument("--include", action="append", default=[],
                   help="только виды с таким именем (шаблон, путь в наборе без расширения: walk/still_*); можно несколько")
    p.add_argument("--no-grid", action="store_true", help="без сетки координат")
    p.add_argument("--no-zoom", action="store_true", help="без крупного плана места изменения")
    p.add_argument("--video-frames", type=int, default=8, help="сколько кадров брать из видео (равномерно)")
    p.add_argument("--times", help="или точные секунды видео через запятую")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    report = run(parser().parse_args(argv))
    changed = [e for e in report["views"] if e["change"]]
    print("SHEET " + " ".join(report["pages"]))
    print(f"SHEET views {len(report['views'])}, compared {len(changed)}, comparable {report['comparable']}")
    for w in report["warnings"]:
        print("SHEET warning " + w)
    for e in sorted(changed, key=lambda e: -e["change"])[:5]:
        print(f"SHEET change {e['view']}: {e['change']:.2%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
