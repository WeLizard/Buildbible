"""Key frames of a video: the moments where the picture really changes, and a contact sheet of them.

A frame is kept when it differs enough from the last KEPT frame (not from the previous one: a slow
change adds up) and enough time has passed, so runs of nearly identical frames give one picture.
The first and the last frame are always kept. When more frames qualify than asked for, the
threshold is raised step by step until they fit.

The comparison works on small grey copies of the frames (``SIDE`` × ``SIDE``, one byte a pixel), lightly
blurred so that noise and compression do not count. Decoding the video is the caller's business
(``extensions/workbench/media.py``). Needs Pillow only.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

SIDE = 96
FRAME = SIDE * SIDE
BLUR = 1.2
RAISE = 1.15        # how fast the threshold grows when too many frames qualify
TILE = 240          # width of one picture on the contact sheet
LABEL = 18          # height of the line under it
SHEET_LIMIT = 16000  # a contact sheet taller than this is cut: it is an overview, not an archive


class Frames:
    """Blurred grey copies of the scanned frames, kept in one block of memory."""

    def __init__(self) -> None:
        self._data = bytearray()

    def add(self, raw: bytes) -> None:
        """One scanned frame: ``FRAME`` bytes of grey."""
        from PIL import Image, ImageFilter
        if len(raw) != FRAME:
            raise ValueError("A scanned frame has the wrong size")
        image = Image.frombuffer("L", (SIDE, SIDE), bytes(raw), "raw", "L", 0, 1).filter(ImageFilter.GaussianBlur(BLUR))
        self._data += image.tobytes()

    def __len__(self) -> int:
        return len(self._data) // FRAME

    def __getitem__(self, index: int) -> bytes:
        if not 0 <= index < len(self):
            raise IndexError(index)
        return bytes(self._data[index * FRAME:(index + 1) * FRAME])


def difference(a: bytes, b: bytes) -> float:
    """Mean absolute difference of two grey copies, 0 (the same) to 1 (black against white)."""
    from PIL import Image, ImageChops
    one = Image.frombuffer("L", (SIDE, SIDE), a, "raw", "L", 0, 1)
    two = Image.frombuffer("L", (SIDE, SIDE), b, "raw", "L", 0, 1)
    histogram = ImageChops.difference(one, two).histogram()
    return sum(level * count for level, count in enumerate(histogram)) / (FRAME * 255.0)


def choose(frames: Sequence[bytes], times: Sequence[float], threshold: float, min_gap: float,
           tick: Optional[Callable[[], None]] = None) -> Tuple[List[int], Dict[int, float]]:
    """Indexes of the kept frames and, for each, how much it differs from the one kept before it."""
    count = len(frames)
    if not count:
        return [], {}
    keep, diffs = [0], {0: 0.0}
    last, last_time = frames[0], times[0]
    for index in range(1, count):
        if tick and index % 500 == 0:
            tick()
        value = difference(frames[index], last)
        if value >= threshold and times[index] - last_time >= min_gap:
            keep.append(index)
            diffs[index] = value
            last, last_time = frames[index], times[index]
    if keep[-1] != count - 1:
        keep.append(count - 1)
        diffs[count - 1] = difference(frames[count - 1], last)
    return keep, diffs


def fit(frames: Sequence[bytes], times: Sequence[float], threshold: float, min_gap: float, limit: int,
        tick: Optional[Callable[[], None]] = None) -> Tuple[List[int], Dict[int, float], float]:
    """``choose`` with the threshold raised until no more than ``limit`` frames are kept
    (never fewer than the first and the last). Returns the threshold that was used."""
    limit = max(2, int(limit))
    keep, diffs = choose(frames, times, threshold, min_gap, tick)
    while len(keep) > limit and threshold < 1.0:
        threshold *= RAISE
        keep, diffs = choose(frames, times, threshold, min_gap, tick)
    return keep, diffs, threshold


def frame_name(order: int, seconds: float) -> str:
    return f"kf_{order:03d}_{seconds:07.2f}s.jpg"


def contact_sheet(pictures: Sequence[Tuple[Path, str]], target: Path, columns: int = 6) -> Path:
    """One picture of all the kept frames in rows, each with its label underneath."""
    from PIL import Image, ImageDraw
    if not pictures:
        raise ValueError("No frames for the contact sheet")
    with Image.open(pictures[0][0]) as first:
        width, height = first.size
    tile_height = max(1, round(TILE * height / max(1, width)))
    columns = max(1, min(int(columns), len(pictures)))
    row_height = tile_height + LABEL
    shown = list(pictures)[:max(1, SHEET_LIMIT // row_height) * columns]
    rows = (len(shown) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * TILE, rows * row_height), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    for place, (file, label) in enumerate(shown):
        with Image.open(file) as picture:
            tile = picture.convert("RGB").resize((TILE, tile_height))
        x, y = (place % columns) * TILE, (place // columns) * row_height
        sheet.paste(tile, (x, y))
        draw.text((x + 4, y + tile_height + 3), label, fill=(230, 230, 230))
    sheet.save(target, quality=88)
    return target
