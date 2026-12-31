"""Burn the markup into a copy of the picture (the preview). Shapes stay data; the original is untouched."""
from __future__ import annotations

import io
import math
from typing import Any, Dict, List

COLOR = (229, 57, 53)          # red lines and text
MARKER = (255, 214, 0, 96)     # translucent highlight
TEXT_PX = 22
LINE_PX = 4
FONTS = ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")


def _font(size: int):
    from PIL import ImageFont
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow without a sized default font
        return ImageFont.load_default()


def arrow_head(x1: float, y1: float, x2: float, y2: float, size: float = 18.0) -> List[tuple]:
    """Triangle at (x2, y2) pointing away from (x1, y1)."""
    angle = math.atan2(y2 - y1, x2 - x1)
    spread = math.radians(26)
    return [(x2, y2),
            (x2 - size * math.cos(angle - spread), y2 - size * math.sin(angle - spread)),
            (x2 - size * math.cos(angle + spread), y2 - size * math.sin(angle + spread))]


def flatten(image, shapes: List[Dict[str, Any]]):
    """A new RGB picture with the shapes drawn on it."""
    from PIL import Image, ImageDraw, ImageFilter
    base = image.convert("RGBA")
    for shape in shapes:
        kind = shape["type"]
        if kind == "marker":
            layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).rectangle(
                [shape["x"], shape["y"], shape["x"] + shape["w"], shape["y"] + shape["h"]], fill=MARKER)
            base = Image.alpha_composite(base, layer)
            continue
        if kind == "blur":
            box = (max(0, int(shape["x"])), max(0, int(shape["y"])),
                   min(base.width, int(shape["x"] + shape["w"])), min(base.height, int(shape["y"] + shape["h"])))
            if box[2] > box[0] and box[3] > box[1]:
                base.paste(base.crop(box).filter(ImageFilter.GaussianBlur(12)), box[:2])
            continue
        draw = ImageDraw.Draw(base)
        if kind == "rect":
            draw.rectangle([shape["x"], shape["y"], shape["x"] + shape["w"], shape["y"] + shape["h"]],
                           outline=COLOR, width=LINE_PX)
        elif kind == "arrow":
            draw.line([shape["x1"], shape["y1"], shape["x2"], shape["y2"]], fill=COLOR, width=LINE_PX)
            draw.polygon(arrow_head(shape["x1"], shape["y1"], shape["x2"], shape["y2"]), fill=COLOR)
        elif kind == "text":
            font = _font(TEXT_PX)
            box = draw.textbbox((shape["x"], shape["y"]), shape["text"], font=font)
            pad = 4
            draw.rectangle([box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad], fill=(255, 255, 255, 235),
                           outline=COLOR, width=2)
            draw.text((shape["x"], shape["y"]), shape["text"], fill=COLOR, font=font)
        label = shape.get("label")
        if label and kind in ("rect", "arrow"):
            x = shape.get("x", shape.get("x1", 0))
            y = shape.get("y", shape.get("y1", 0)) - TEXT_PX - 8
            ImageDraw.Draw(base).text((x, max(0, y)), label, fill=COLOR, font=_font(TEXT_PX))
    return base.convert("RGB")


def png_bytes(image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()
