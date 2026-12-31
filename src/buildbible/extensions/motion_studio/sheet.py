"""Contact sheet of a motion clip: N frames, front and side stick figures."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

BG = (32, 35, 42)
BONE = (159, 224, 255)
MARK = (240, 160, 40)
TEXT = (200, 200, 200)
STEP = (120, 200, 120)


def render_sheet(
    positions: np.ndarray,
    skeleton,
    path: str | Path,
    markers: list[dict],
    frames: int = 8,
    cell: tuple[int, int] = (160, 200),
    step_starts: list[int] | None = None,
) -> None:
    """Render a 2-row contact sheet (front X and side Z) to ``path``."""
    positions = np.asarray(positions, dtype=float)
    total = positions.shape[0]
    if total < 1:
        raise ValueError("Нет кадров для отрисовки листа")

    w, h = cell
    picks = np.linspace(0, total - 1, frames).round().astype(int)
    marked_cols = {int(np.argmin(np.abs(picks - m["frame"]))) for m in markers if "frame" in m}

    rel = positions - positions[:, :1] * np.array([1.0, 0.0, 1.0])
    ys = positions[..., 1]
    lo, hi = float(ys.min()), float(ys.max())
    extent = float(np.abs(rel[..., [0, 2]]).max())
    scale = min((h - 40) / max(hi - lo, 1e-3), (w - 8) / (2.0 * max(extent, 1e-3)))

    starts: dict[int, int] = {}
    for n, f in enumerate(step_starts or [], 1):
        starts.setdefault(int(np.argmin(np.abs(picks - f))), n)

    img = Image.new("RGB", (w * frames, h * 2), BG)
    draw = ImageDraw.Draw(img)

    for col, f in enumerate(picks):
        p = rel[f]
        for row, axis in enumerate((0, 2)):
            ox, oy = col * w + w / 2.0, row * h + h - 20.0

            def pt(j: int) -> tuple[float, float]:
                return (ox + float(p[j, axis]) * scale, oy - (float(p[j, 1]) - lo) * scale)

            for j, parent in enumerate(skeleton.parents):
                if 0 <= parent < len(skeleton.parents):
                    draw.line([pt(parent), pt(j)], fill=BONE, width=2)
            if col in marked_cols:
                draw.rectangle([col * w + 1, row * h + 1, col * w + w - 2, row * h + h - 2], outline=MARK, width=2)
            draw.text((col * w + 4, row * h + 4), f"{int(f)}" + (" S" if row else ""), fill=TEXT)
            if col in starts:
                draw.text((col * w + 4, row * h + 16), f"step {starts[col]}", fill=STEP)
                draw.line([col * w, row * h, col * w, row * h + h], fill=STEP, width=1)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    img.save(target)
