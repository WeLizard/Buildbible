"""Pictures that follow one another: read out of a film, a GIF or an archive, and put together into an animation.

A frame is ``Frame(file, start, ms)``: a PNG of the whole picture and how long it stands. The programs that read films and
make a GIF are started by the caller (``run``); here is what is asked of them and everything that needs no program.
"""
from __future__ import annotations

import json
import re
import warnings
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

MAX_FRAMES = 600
MAX_SIDE = 4096
MAX_ARCHIVE = 2 << 30         # an archive of pictures, unpacked
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
USUAL = 100                   # how long a picture stands when nobody says, milliseconds; a browser shows a GIF without delays so too
SHORT = 10                    # a delay no longer than this is shown by browsers as the usual one
LEAST = 20                    # so a picture of an animation made here stands at least so long
OFTEN = 1000 // LEAST         # … and there are at most so many in a second


@dataclass(frozen=True)
class Frame:
    file: Path
    start: float  # milliseconds from the beginning of the whole
    ms: int


def between(starts: Sequence[float], end: float, start: float = 0.0) -> List[Tuple[float, int]]:
    """Pictures shown from these moments on, the last of them till ``end``: [(start, how long)]. A GIF counts by hundredths of a
    second: 24 pictures in a second stand 40, 40, 50 … milliseconds, and the whole is as long as it was."""
    at = [round(moment / 10) * 10 for moment in (*starts, end)]
    return [(start + moment, max(10, at[i + 1] - at[i])) for i, moment in enumerate(starts)]


def even(count: int, step: float, start: float = 0.0) -> List[Tuple[float, int]]:
    """``count`` pictures at even moments, ``step`` milliseconds each."""
    return between([i * step for i in range(count)], count * step, start)


def steady(frames: Sequence[Frame]) -> List[Frame]:
    """The pictures an animation is made of: none stands shorter than ``LEAST``. One that would is left out, the one before it stands
    longer, and the whole goes as fast as it went."""
    at, edges = 0, [0]
    for frame in frames:
        at += frame.ms
        edges.append(round(at / 10) * 10)
    kept = [0]
    for i in range(1, len(frames)):
        if edges[i] - edges[kept[-1]] >= LEAST:
            kept.append(i)
    if len(kept) > 1 and edges[-1] - edges[kept[-1]] < LEAST:
        kept.pop()
    ends = [*(edges[i] for i in kept[1:]), edges[-1]]
    return [Frame(frames[i].file, frames[i].start, max(LEAST, end - edges[i])) for i, end in zip(kept, ends)]


def refuse_many(count: int) -> None:
    if count > MAX_FRAMES:
        raise ValueError(f"Получится {count} кадров, а можно до {MAX_FRAMES}: возьмите отрезок короче или кадры реже.")


def fitted(size: Tuple[int, int], height: int) -> Tuple[int, int]:
    """The size of a picture that must be no higher than ``height`` (0: as it is)."""
    w, h = size
    return size if not height or height >= h else (max(1, round(w * height / h)), height)


def _picture(source: Any, height: int) -> Any:
    from PIL import Image
    image = source.convert("RGBA")
    size = fitted(image.size, height)
    return image if size == image.size else image.resize(size, Image.Resampling.LANCZOS)


# ---- a GIF ----------------------------------------------------------------------------------------------------------------

def gif_facts(path: Path) -> Dict[str, Any]:
    """``width``, ``height``, ``count``, ``ms`` (how long each picture stands), ``loop`` (how many times more, 0: for ever, None: once).
    ``ms`` is empty when there are too many pictures or they are too large to be taken one by one: such a GIF goes the way of a film."""
    from PIL import Image
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(path, formats=["GIF", "PNG", "WEBP"]) as image:
                count = getattr(image, "n_frames", 1)
                delays: List[int] = []
                for i in range(count if count <= MAX_FRAMES and max(image.size) <= MAX_SIDE else 0):
                    image.seek(i)
                    delays.append(shown(image.info.get("duration")))
                return {"width": image.size[0], "height": image.size[1], "count": count, "ms": delays, "loop": image.info.get("loop")}
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
        raise ValueError("Файл не читается как GIF: он обрезан или другого формата.") from exc


def shown(delay: Any) -> int:
    """How long a picture really stands on the screen."""
    ms = round(delay) if isinstance(delay, (int, float)) else 0
    return ms if ms > SHORT else USUAL


def gif_pictures(path: Path, wanted: Sequence[int], height: int) -> Iterator[Any]:
    from PIL import Image
    try:
        with Image.open(path, formats=["GIF", "PNG", "WEBP"]) as image:
            for i in wanted:
                image.seek(i)
                yield _picture(image, height)
    except (OSError, SyntaxError, EOFError) as exc:
        raise ValueError("Файл не читается как GIF: он обрезан или другого формата.") from exc


# ---- an archive of pictures -------------------------------------------------------------------------------------------------

def _natural(name: str) -> List[Any]:
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", name.lower()) if part]


BROKEN = (OSError, SyntaxError, EOFError, zipfile.BadZipFile, zlib.error)
ODD = "Архив сжат необычным способом: сохраните его обычным ZIP."


def archive_list(path: Path) -> Tuple[List[Tuple[str, int]], Optional[int]]:
    """The pictures of an archive in their order, with how long each stands, and how the whole repeats. ``manifest.json`` of an
    archive made here tells both, also when the whole was packed again with its folder; a picture put into the folder «edited»
    beside it stands for the one of the same name."""
    told: Any = {}
    try:
        with zipfile.ZipFile(path) as bundle:
            files = {i.filename: i for i in bundle.infolist() if not i.is_dir() and PurePosixPath(i.filename).suffix.lower() in PICTURES
                     and not PurePosixPath(i.filename).name.startswith(".") and "__MACOSX" not in i.filename}
            if any(i.flag_bits & 1 for i in files.values()):
                raise ValueError("Архив закрыт паролем: сохраните его без пароля.")
            papers = min((i for i in bundle.infolist() if PurePosixPath(i.filename).name == "manifest.json" and "__MACOSX" not in i.filename and not i.flag_bits & 1),
                         key=lambda i: i.filename.count("/"), default=None)
            if papers and papers.file_size < 4 << 20:
                try:
                    told = json.loads(bundle.read(papers).decode("utf-8"))
                except (ValueError, NotImplementedError, *BROKEN):
                    pass  # its pictures go in the order of their names
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError("Архив не читается: нужен обычный ZIP с картинками.") from exc
    told = told if isinstance(told, dict) else {}
    root, rows = papers.filename[:-len("manifest.json")] if papers else "", []
    for row in told.get("frames") if isinstance(told.get("frames"), list) else []:
        name = str(row.get("file") or "") if isinstance(row, dict) else ""
        own = f"{root}edited/{PurePosixPath(name).name}"
        name = own if own in files else root + name
        if name in files:
            ms = row.get("duration_ms")
            rows.append((name, round(ms) if isinstance(ms, (int, float)) and 10 <= ms <= 600_000 else USUAL))
    if not rows:
        rows = [(name, USUAL) for name in sorted(files, key=_natural)]
    if not rows:
        raise ValueError("В архиве нет картинок: нужны PNG, JPG или WebP.")
    refuse_many(len(rows))
    if sum(files[name].file_size for name, _ms in rows) > MAX_ARCHIVE:
        raise ValueError("Картинки в архиве занимают больше 2 ГБ.")
    loop = told.get("loop")
    return rows, loop if type(loop) is int and loop >= 0 else (0 if "loop" not in told else None)


def archive_pictures(path: Path, names: Sequence[str], height: int) -> Iterator[Any]:
    """The pictures one after another, all of one size: a smaller one stands in the middle of the largest."""
    from PIL import Image

    def opened(bundle: zipfile.ZipFile, name: str) -> Any:
        try:
            image = Image.open(bundle.open(name), formats=["PNG", "JPEG", "WEBP", "BMP"])
        except NotImplementedError as exc:
            raise ValueError(ODD) from exc
        except (*BROKEN, Image.DecompressionBombError) as exc:
            raise ValueError(f"Картинка не читается: {PurePosixPath(name).name}") from exc
        if max(image.size) > MAX_SIDE:
            raise ValueError(f"Картинка больше {MAX_SIDE} пикселей по стороне: {PurePosixPath(name).name}")
        return image
    with zipfile.ZipFile(path) as bundle:
        sizes = [opened(bundle, name).size for name in dict.fromkeys(names)]
        whole = (max(w for w, _h in sizes), max(h for _w, h in sizes))
        for name in names:
            try:
                image = opened(bundle, name).convert("RGBA")
            except BROKEN as exc:
                raise ValueError(f"Картинка не читается: {PurePosixPath(name).name}") from exc
            if image.size != whole:
                board = Image.new("RGBA", whole, (0, 0, 0, 0))
                board.paste(image, ((whole[0] - image.size[0]) // 2, (whole[1] - image.size[1]) // 2))
                image = board
            yield _picture(image, height)


# ---- which of them are taken ------------------------------------------------------------------------------------------------

def taken(delays: Sequence[int], from_ms: float, to_ms: float, fps: float) -> List[Tuple[int, float, int]]:
    """Of pictures that stand so long each, the ones of a stretch: [(which, start, how long)]. ``fps``: as many in a second at even
    moments instead of every one of them."""
    at, starts = 0.0, []
    for ms in delays:
        starts.append(at)
        at += ms
    end = min(to_ms, at) if to_ms else at
    if from_ms >= end:
        raise ValueError("Конец отрезка должен быть позже начала и внутри анимации.")
    if not fps:
        out = [(i, max(start, from_ms), round(min(end, start + ms) - max(start, from_ms))) for i, (start, ms) in enumerate(zip(starts, delays)) if start + ms > from_ms + 0.5 and start < end - 0.5]
        return [(i, start, max(10, ms)) for i, start, ms in out]
    out, i = [], 0
    for start, ms in even(max(1, round((end - from_ms) * fps / 1000)), 1000 / fps, from_ms):
        while i + 1 < len(starts) and starts[i + 1] <= start + 0.5:
            i += 1
        out.append((i, start, ms))
    return out


def write(pictures: Iterable[Any], rows: Sequence[Tuple[float, int]], folder: Path, seen: Callable[[int], None] = lambda done: None) -> List[Frame]:
    """Every picture as a PNG of the folder: «0001.png», «0002.png» …"""
    out = []
    for i, (image, (start, ms)) in enumerate(zip(pictures, rows)):
        file = folder / f"{i + 1:04d}.png"
        image.save(file, compress_level=3)
        out.append(Frame(file, start, ms))
        seen(i + 1)
    return out


# ---- an animation -------------------------------------------------------------------------------------------------------------

DITHER = {"smooth": "sierra2_4a", "grain": "bayer:bayer_scale=3", "flat": "none"}


def _one_after_another(frames: Sequence[Frame], folder: Path) -> List[str]:
    """The words that read the pictures of ``folder`` one by one, each for as long as it stands."""
    listed = folder / "frames.txt"  # names given by ``write``; «safe 0» is for the option that counts by hundredths of a second
    lines = ["ffconcat version 1.0"]
    for frame in frames:
        lines += [f"file {frame.file.name}", "option framerate 100", f"duration {frame.ms / 1000:.3f}"]
    listed.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ["-f", "concat", "-safe", "0", "-i", str(listed)]


def gif_words(frames: Sequence[Frame], folder: Path, target: Path, colors: int, dither: str, loop: Optional[int]) -> List[List[str]]:
    """What the video program is asked, run after run, to make a GIF of these pictures. One palette for them all, so the colours do not
    flicker; it is made by a run of its own: in one run with the GIF all the pictures would wait for it in memory."""
    come, palette = _one_after_another(frames, folder), folder / "palette.png"
    return [[*come, "-vf", f"palettegen=max_colors={colors}:stats_mode=full", "-frames:v", "1", "-update", "1", str(palette)],
            [*come, "-i", str(palette), "-filter_complex", f"[0:v][1:v]paletteuse=dither={DITHER[dither]}:diff_mode=rectangle", "-fps_mode", "passthrough",
             "-loop", str(-1 if loop is None else loop), "-final_delay", str(max(2, round(frames[-1].ms / 10))), str(target)]]


def png_words(frames: Sequence[Frame], folder: Path, target: Path, loop: Optional[int]) -> List[List[str]]:
    """The same for an animated PNG: every colour and half-transparency stay."""
    return [[*_one_after_another(frames, folder), "-c:v", "apng", "-pix_fmt", "rgba", "-pred", "mixed", "-fps_mode", "passthrough",
             "-plays", str(1 if loop is None else loop and loop + 1), "-final_delay", f"{frames[-1].ms}/1000", "-f", "apng", str(target)]]


def sheet(frames: Sequence[Frame], target: Path, across: int = 6, cell: int = 220, most: int = 60) -> Path:
    """The pictures on one sheet with their numbers and delays, for whoever has to look at them all at once."""
    from PIL import Image, ImageDraw
    step = max(1, -(-len(frames) // most))
    shown_ = list(enumerate(frames))[::step]
    label, across = 22, min(across, len(shown_))
    with Image.open(frames[0].file) as first:
        tall = max(24, min(cell * 2, round(cell * first.size[1] / first.size[0])))
    board = Image.new("RGB", (across * cell, -(-len(shown_) // across) * (tall + label)), "#111a21")
    draw = ImageDraw.Draw(board)
    for n, (i, frame) in enumerate(shown_):
        x, y = n % across * cell, n // across * (tall + label)
        with Image.open(frame.file) as image:
            image.thumbnail((cell - 6, tall - 4))
            board.paste("#c9d1d6", (x + 3, y + 2, x + 3 + image.size[0], y + 2 + image.size[1]))
            board.paste(image, (x + 3, y + 2), image.convert("RGBA"))
        draw.text((x + 6, y + tall + 4), f"{i + 1}   {frame.ms} ms", fill="#dfe7ec")
    board.save(target, quality=88)
    return target
