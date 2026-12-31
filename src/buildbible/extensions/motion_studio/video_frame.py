"""«Кадр для видеорецепта»: the source picture of a reference video, shot from the character's rig.

Blender renders each strict orthographic view at one scale (``video_frame_blender.py``); here the views are glued
into the recipe's grid with thin dividers, and for a guide taken from the real rig its bones and joints are drawn in
the recipe palette. The clean picture is kept beside the marked one. Nothing of the character file changes.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ...onboarding import jobs

HERE = Path(__file__).resolve().parent
VIEWS = ("side", "front", "back", "top", "three_quarter")
GUIDES = ("off", "joints", "bones_and_joints")
# the colours the recipes name for each limb; the same in every project's catalog of this schema
PALETTE = {"leftArm": "#FF3B30", "rightArm": "#00D7FF", "leftLeg": "#32D74B", "rightLeg": "#FF2DAD",
           "spine": "#FFD60A", "tail": "#FF9F0A"}
BACKGROUND = (128, 128, 128)
DIVIDER = (80, 80, 80)


def panels(views: List[str], columns: int, width: int, height: int) -> List[Dict[str, int | str]]:
    """The grid of the recipe: panels left to right, then top to bottom, all of one size."""
    if not views or any(v not in VIEWS for v in views):
        raise ValueError("Ракурсы: " + ", ".join(VIEWS))
    if columns < 1 or len(views) % columns:
        raise ValueError("Число ракурсов не делится на число столбцов")
    rows = len(views) // columns
    if not (256 <= width <= 8192 and 256 <= height <= 8192) or width % columns or height % rows:
        raise ValueError("Неверный размер или сетка исходного изображения")
    w, h = width // columns, height // rows
    return [dict(view=v, x=(i % columns) * w, y=(i // columns) * h, width=w, height=h) for i, v in enumerate(views)]


def compose(work: Path, report: Dict[str, Any], grid: List[Dict[str, Any]], width: int, height: int,
            guide: str, out: Path) -> Dict[str, Path]:
    from PIL import Image, ImageDraw

    canvas = Image.new("RGB", (width, height), BACKGROUND)
    for panel, rec in zip(grid, report["panels"]):
        with Image.open(work / rec["image"]) as img:
            canvas.paste(img.convert("RGB").resize((panel["width"], panel["height"])), (panel["x"], panel["y"]))
    draw = ImageDraw.Draw(canvas)
    line = max(2, round(height / 512))
    columns = len({p["x"] for p in grid})
    rows = len(grid) // columns
    for col in range(1, columns):
        x = col * width // columns
        draw.line([(x, 0), (x, height)], fill=DIVIDER, width=line)
    for row in range(1, rows):
        y = row * height // rows
        draw.line([(0, y), (width, y)], fill=DIVIDER, width=line)
    found: Dict[str, Path] = {}
    if guide == "off":
        found["frame"] = out / "frame.png"
        canvas.save(found["frame"])
        return found
    found["clean"] = out / "frame-clean.png"
    canvas.save(found["clean"])
    for panel, rec in zip(grid, report["panels"]):
        layer = Image.new("RGBA", (panel["width"], panel["height"]), (0, 0, 0, 0))
        pen = ImageDraw.Draw(layer)
        stroke = max(2, round(panel["height"] / 400))
        dot = max(3, round(panel["height"] / 230))
        if guide == "bones_and_joints":
            for seg in rec["segments"]:
                pen.line([(seg["a"]["x"], seg["a"]["y"]), (seg["b"]["x"], seg["b"]["y"])],
                         fill=PALETTE.get(seg["chain"], "#FFFFFF"), width=stroke)
        for joint in rec["joints"]:
            if joint["in_frame"]:
                x, y = joint["x"], joint["y"]
                pen.ellipse([x - dot, y - dot, x + dot, y + dot], fill=PALETTE.get(joint["chain"], "#FFFFFF"))
        canvas.paste(layer, (panel["x"], panel["y"]), layer)
    found["frame"] = out / "frame.png"
    canvas.save(found["frame"])
    return found


def shoot(character: Path, views: List[str], columns: int, width: int, height: int, guide: str, padding: float,
          out: Path, blender: str, run_program: Optional[Callable[..., Any]] = None) -> Dict[str, Path]:
    """Render the views in Blender, glue them, draw the guide; returns frame (and clean) PNG and the report."""
    if guide not in GUIDES:
        raise ValueError("Разметка: " + ", ".join(GUIDES))
    if not 1.05 <= padding <= 3:
        raise ValueError("Запас кадра: от 1.05 до 3")
    grid = panels(views, columns, width, height)
    run_program = run_program or jobs.run_program
    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        source = work / f"character{character.suffix.lower()}"
        shutil.copy2(character, source)  # Blender opens a copy: the asset stays as it is
        request = dict(source=str(source), output=str(work), report=str(work / "report.json"), guide=guide,
                       padding=padding, panels=[dict(view=p["view"], width=p["width"], height=p["height"]) for p in grid])
        (work / "request.json").write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        jobs.report_progress(.1, "Blender: виды персонажа")
        result = run_program([blender, "-b", "--factory-startup", "--python-exit-code", "1",
                              "--python", str(HERE / "video_frame_blender.py"), "--", "--request", str(work / "request.json")],
                             cwd=work, timeout=900)
        report_file = work / "report.json"
        report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.is_file() else {}
        if report.get("state") != "completed":
            tail = (getattr(result, "errors", "") or getattr(result, "output", "") or "").strip().splitlines()
            raise ValueError("Blender: " + (report.get("reason") or (tail[-1][:400] if tail else "кадр не снят")))
        jobs.report_progress(.85, "Склейка видов и разметка")
        found = compose(work, report, grid, width, height, guide, out)
        layout = dict(width=width, height=height, columns=columns, rows=len(grid) // columns,
                      panels=[dict(p, position_index=i) for i, p in enumerate(grid)])
        summary = dict(schema="buildbible-video-frame/1", layout=layout, guide=guide,
                       guide_origin="none" if guide == "off" else "actual_rig_projection",
                       front=report.get("front"), pose=report.get("pose"), bounds=report.get("bounds"),
                       warnings=report.get("warnings") or [],
                       panels=[dict(view=r["view"], ortho_scale=r["ortho_scale"], matrix_world=r["matrix_world"],
                                    joints=r["joints"]) for r in report["panels"]])
        found["report"] = out / "frame.json"
        found["report"].write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        return found
    finally:
        shutil.rmtree(work, ignore_errors=True)
