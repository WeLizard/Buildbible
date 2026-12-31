"""One ground under the whole window of the installer: the drafting sheet of the Studio, and the picture dissolved in it.

    python ground.py PAGES TARGET WIDTHxHEIGHT...

``welcome`` and ``finish`` hold the picture on the left, where the text does not reach; ``page`` holds the sign in its corner.
Each is made in the exact size of every screen scale: shrunk well here, it stays sharp there.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SCALE = 3  # drawn this many times larger than the window at 100 %
WIDTH, HEIGHT = 596, 432  # the window at 100 %, see WizardBackImageFile in the help of Inno Setup
INK, LIGHT, LINE = (17, 26, 33), (27, 47, 58), (52, 74, 86)  # --ink-bg of web/studio.css, a lamp behind the sheet, --grid
STEP, FIRST = 18.4, 11.4  # the squares of the pictures: their lines run on into the sheet


def smooth(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def across(size, start: float, end: float) -> Image.Image:
    """Solid up to ``start``, gone at ``end``: parts of the width."""
    w, h = size
    row = Image.new("L", (w, 1))
    row.putdata([round(255 * (1 - smooth((x / w - start) / (end - start)))) for x in range(w)])
    return row.resize((w, h))


def sheet(lamp) -> Image.Image:
    size = (WIDTH * SCALE, HEIGHT * SCALE)
    made = Image.new("RGB", size, INK)
    x, y, r = (int(v * SCALE) for v in lamp)
    glow = Image.new("L", (size[0] // 8, size[1] // 8), 0)
    ImageDraw.Draw(glow).ellipse([(x - r) // 8, (y - r) // 8, (x + r) // 8, (y + r) // 8], fill=170)
    made.paste(LIGHT, mask=glow.filter(ImageFilter.GaussianBlur(r / 8 / 2)).resize(size, Image.BICUBIC))
    lines = Image.new("L", size, 0)
    draw = ImageDraw.Draw(lines)
    for n in range(int(WIDTH / STEP) + 1):
        at = round((FIRST + n * STEP) * SCALE) - 1
        draw.rectangle([at, 0, at + SCALE - 1, size[1]], fill=62)
        draw.rectangle([0, at, size[0], at + SCALE - 1], fill=62)
    made.paste(LINE, mask=lines)
    return made


def with_picture(file: Path) -> Image.Image:
    made = sheet((110, 200, 190))
    art = Image.open(file).convert("RGB")
    art = art.resize((round(art.width * made.height / art.height), made.height), Image.LANCZOS)
    made.paste(art, (0, 0), across(art.size, 0.52, 1.0))
    return made


def with_sign(file: Path) -> Image.Image:
    made, side = sheet((WIDTH - 50, 40, 120)), 78 * SCALE
    sign = Image.open(file).convert("RGBA").resize((side, side), Image.LANCZOS)
    soft = Image.new("L", (side, side), 0)
    ImageDraw.Draw(soft).ellipse([side * 0.14] * 2 + [side * 0.86] * 2, fill=255)
    soft = soft.filter(ImageFilter.GaussianBlur(side * 0.07))
    made.paste(sign.convert("RGB"), (made.width - side - 10 * SCALE, 2 * SCALE), ImageChops.multiply(soft, sign.getchannel("A")))
    return made


def main() -> None:
    pages, target = Path(sys.argv[1]), Path(sys.argv[2])
    sizes = [tuple(int(v) for v in size.split("x")) for size in sys.argv[3:]]
    for name, made in (("welcome", with_picture(pages / "welcome.jpg")), ("page", with_sign(pages / "small.png")), ("finish", with_picture(pages / "finish.jpg"))):
        for size in sizes:
            made.resize(size, Image.LANCZOS).save(target / f"{name}-{size[0]}.png", optimize=True)


if __name__ == "__main__":
    main()
