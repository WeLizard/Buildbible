"""Make a picture for a card of future tools: a WebP the repository can carry, and its small copy for the list.

    python tools/stub_picture.py drawing.png video-frames            # -> web/stubs/video-frames.webp and small/
    python tools/stub_picture.py drawing.png video-frames --crop 0.15 0 1 0.95   # a part of it, in shares of the original
    python tools/stub_picture.py --check                             # is everything the cards name in its place

The original may be of any size. The picture is made at most 1600 px wide and is squeezed until it fits the limit
of ``onboarding/stubs.py``. Then name it in ``catalog/stubs.json``, field ``pictures`` of the card. Keep names of
people, paths of a disk and other products out of the picture: the repository is public.
"""
from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path
from typing import Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from buildbible.onboarding import stubs  # noqa: E402

QUALITY = range(80, 47, -4)  # below that letters of an interface start to smear


def squeeze(image, width: int, limit: int) -> bytes:
    """The picture as WebP no wider than ``width`` and no heavier than ``limit`` bytes, as good as that allows."""
    from PIL import Image

    while True:
        side = min(width, image.width)
        fitted = image if side == image.width else image.resize((side, round(image.height * side / image.width)), Image.LANCZOS)
        for quality in QUALITY:
            out = io.BytesIO()
            fitted.save(out, "WEBP", quality=quality, method=6)
            if out.tell() <= limit:
                return out.getvalue()
        width = side * 9 // 10


def make(original: Path, name: str, crop: Optional[Sequence[float]] = None, folder: Path = stubs.PICTURES, small: Optional[Path] = None) -> Tuple[Path, Path]:
    """``small`` — another original for the copy in the list, where a whole window would be too fine to see."""
    from PIL import Image

    file = f"{name}.webp"
    if not stubs.PICTURE.match(file):
        raise ValueError(f"a picture is named with small Latin letters, digits and dashes, not {name!r}")
    image = Image.open(original).convert("RGB")
    if crop:
        left, top, right, bottom = crop
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError("--crop is four shares from 0 to 1: left top right bottom")
        image = image.crop((round(left * image.width), round(top * image.height), round(right * image.width), round(bottom * image.height)))
    made = []
    less = Image.open(small).convert("RGB") if small else image
    for path, shown, width, limit in ((folder / file, image, stubs.PICTURE_WIDTH, stubs.PICTURE_BYTES), (folder / "small" / file, less, stubs.SMALL_WIDTH, stubs.SMALL_BYTES)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(squeeze(shown, width, limit))
        made.append(path)
    return made[0], made[1]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("original", nargs="?", type=Path)
    parser.add_argument("name", nargs="?", help="as in the catalog: the id of the card, or id-2 for its second picture")
    parser.add_argument("--crop", nargs=4, type=float, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"), help="shares of the original, 0 to 1")
    parser.add_argument("--check", action="store_true", help="check the files of all the cards and exit")
    args = parser.parse_args(argv)
    if args.check:
        found = stubs.picture_problems(stubs.load())
        print("\n".join(found) or "pictures of the cards are in order")
        return 1 if found else 0
    if not args.original or not args.name:
        parser.error("name the original and the picture, or ask for --check")
    try:
        made = make(args.original, args.name, args.crop)
    except (OSError, ValueError) as err:
        print(err, file=sys.stderr)
        return 1
    for path in made:
        width, height = stubs.webp_size(path.read_bytes()) or (0, 0)
        print(f"{path}  {width}x{height}  {path.stat().st_size // 1000} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
