"""The sheet of a movement: frames of the video and the figure at the same moments, from the front, from the side and
its face, at one scale; or its hands, feet or face alone from near. The figure comes as arrays from ``take_cli.mjs`` (material, light and the place in the picture of
the skin for every point), here they get their colours and stand beside the video. ``film`` does the same with every frame of
the clip, for a video that is played beside the one the movement was filmed from."""
from __future__ import annotations

import io
import json
import math
import struct
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOM = (228, 231, 234)
EDGE = (150, 162, 170)  # the floor
GAP = 8
TICK = 0.25  # metres between the marks on the floor of the film
Model = Tuple[Path, List[Path]]  # a file and the folders where the pictures of its skin may lie


def _beside(folders: List[Path], name: str) -> Optional[Path]:
    """A picture a model names: by the way it is written in the file or, when that is a folder of another computer, right beside the model."""
    parts = [p for p in name.replace("\\", "/").split("/") if p]
    if not parts or ".." in parts:
        return None
    return next((p for home in folders for p in (home.joinpath(*parts), home / parts[-1]) if p.is_file()), None)


def _skins(model: Optional[Path], materials: List[dict], homes: List[Path]) -> List[Optional[np.ndarray]]:
    """Pictures of the skin of these materials: they lie inside a GLB, an FBX has them in files beside it, in one of ``homes``. A material of a GLB is
    known by its ``number`` there: two of them may have one name."""
    found: Dict[Any, np.ndarray] = {}
    if model is not None and model.suffix.lower() == ".glb":
        data = model.read_bytes()
        length = struct.unpack_from("<I", data, 12)[0]
        doc, binary = json.loads(data[20:20 + length]), data[28 + length:]
        for number, material in enumerate(doc.get("materials") or []):
            try:
                skin = (material.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or material["emissiveTexture"]  # a figure that is lit by itself
                texture = doc["textures"][skin["index"]]
                source = texture.get("source", next((e.get("source") for e in (texture.get("extensions") or {}).values()), None))
                view = doc["bufferViews"][doc["images"][source]["bufferView"]]
                start = view.get("byteOffset", 0)
                image = Image.open(io.BytesIO(binary[start:start + view["byteLength"]])).convert("RGB")
            except (KeyError, IndexError, TypeError, OSError, ValueError):
                continue  # a surface of one colour, or a picture this reader does not know
            image.thumbnail((1024, 1024))
            found[number] = found[material.get("name", "")] = np.asarray(image, dtype=np.float32) / 255
    listed, known = _listed(model) if model is not None else {}, lambda m: m.get("number", m["name"])
    for material in materials:
        if not material.get("picture") and known(material) not in found and listed.get(material["name"]):
            material = {**material, "picture": listed[material["name"]], "from_below": model is not None and model.suffix.lower() == ".fbx"}
        path = _beside(homes, material["picture"]) if material.get("picture") and known(material) not in found else None
        if path is None:
            continue
        try:
            with Image.open(path) as image:
                image = image.convert("RGB")
        except (OSError, ValueError):
            continue
        image.thumbnail((1024, 1024))
        skin = np.asarray(image, dtype=np.float32) / 255
        found[known(material)] = skin[::-1] if material.get("from_below") else skin
    return [found.get(known(material)) for material in materials]


def _listed(model: Path) -> Dict[str, str]:
    """A model without its pictures may have a list of them beside it: ``<name>.materials.json``, { material: { texture } }."""
    try:
        told = json.loads(model.with_suffix(".materials.json").read_text(encoding="utf-8"))
        return {name: one["texture"] for name, one in told.items() if isinstance(one, dict) and isinstance(one.get("texture"), str)}
    except (OSError, ValueError, AttributeError):
        return {}


class Paint:
    """The pictures and the colours of everything drawn: of the figure and of the things with it (``of`` of a material: 0 — the figure)."""

    def __init__(self, materials: List[dict], models: List[Optional[Model]]) -> None:
        self.skins: List[Optional[np.ndarray]] = [None] * len(materials)
        for number, model in enumerate(models):
            own = [i for i, m in enumerate(materials) if m.get("of", 0) == number]
            if model is not None and own:
                for i, skin in zip(own, _skins(model[0], [materials[i] for i in own], model[1])):
                    self.skins[i] = skin
        self.colours = np.array([m["colour"] for m in materials] or [[0.8, 0.8, 0.8]], dtype=np.float32)


def _coloured(number: np.ndarray, light: np.ndarray, place: np.ndarray, paint: Paint, sharp: int) -> Image.Image:
    """``number``: which material is at every point (0: none), then the light and the place in the picture of the skin of only
    those points where something is. The picture is ``sharp`` times smaller."""
    high, across = number.shape
    here = np.flatnonzero(number)
    what, colour = number.ravel()[here] - 1, np.empty((len(here), 3), dtype=np.float32)
    for i, skin in enumerate(paint.skins):
        mine = what == i
        if not mine.any():
            continue
        if skin is None:
            # a plain white figure would melt into the light room: it is shown as clay
            colour[mine] = paint.colours[i] if paint.colours[i].min() < 0.94 else (0.80, 0.77, 0.73)
        else:
            h, w = skin.shape[:2]
            uv = place[mine]
            colour[mine] = skin[(np.floor(uv[:, 1] * h).astype(int)) % h, (np.floor(uv[:, 0] * w).astype(int)) % w]
    colour *= light[:, None]
    small, all_of = across // sharp, sharp * sharp
    cell, cells = here // across // sharp * small + here % across // sharp, high // sharp * small
    bare = 1 - np.bincount(cell, minlength=cells) / all_of
    out = np.stack([np.bincount(cell, weights=colour[:, k], minlength=cells) / all_of + bare * (ROOM[k] / 255) for k in range(3)], axis=-1)
    return Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8).reshape(high // sharp, small, 3))


def _floor(picture: Image.Image, at: float) -> ImageDraw.ImageDraw:
    """The line of the floor at this height, behind the feet."""
    ink, row = ImageDraw.Draw(picture), min(picture.height - 1, round(at))
    for x in np.flatnonzero(np.abs(np.asarray(picture)[row].astype(int) - np.array(ROOM)).max(-1) < 4):
        ink.point((int(x), row), fill=EDGE)
    return ink


def _bare(lines: List[List[float]], size: tuple) -> Image.Image:
    page = Image.new("RGB", size, ROOM)
    draw = ImageDraw.Draw(page)
    for x0, y0, x1, y1 in lines:
        draw.line([x0, y0, x1, y1], fill=(40, 96, 140), width=3)
        draw.ellipse([x1 - 3, y1 - 3, x1 + 3, y1 + 3], fill=(214, 120, 40))
    return page


def draw(work: Path, frames: List[Optional[Path]], paint: Paint, target: Path, columns: int = 2) -> List[str]:
    """``frames``: pictures of the video at the moments of the report (None: the video has none there), or nothing
    when there is no video. Returns what stands in the picture of a moment, from left to right."""
    told = json.loads((work / "report.json").read_text(encoding="utf-8"))["pictures"]
    row, sharp, wide, face = (int(told[k]) for k in ("row", "sharp", "wide", "face"))
    shots = told["shots"]
    films = [Image.open(f).convert("RGB") if f else None for f in frames] if len(frames) == len(shots) else []
    first = next((f for f in films if f), None)
    films = films if first else []
    film_wide = round(row * first.width / first.height) if first else 0
    film_face = bool(films) and any(s.get("face") for s in shots)
    face_wide = row // 2 if face or film_face else 0
    cell = film_wide + face_wide + wide * 2
    rows = -(-len(shots) // columns)
    page = Image.new("RGB", (cell * columns + GAP * (columns - 1), rows * (row + GAP) - GAP), (198, 206, 212))
    ink, font = ImageDraw.Draw(page), ImageFont.load_default(15)
    data = np.memmap(work / "pictures.bin", dtype=np.float32, mode="r") if not told["bare"] else None
    place = 0

    def next_picture(w: int, h: int) -> Image.Image:
        nonlocal place
        size = w * h * sharp * sharp * 4
        points = np.asarray(data[place:place + size]).reshape(h * sharp, w * sharp, 4)
        place += size
        number = points[..., 0].astype(np.uint8)
        there = points[number > 0]
        return _coloured(number, there[:, 1], there[:, 2:4], paint, sharp)

    for n, shot in enumerate(shots):
        x, y = (n % columns) * (cell + GAP), (n // columns) * (row + GAP)
        if films and films[n]:
            page.paste(films[n].resize((film_wide, row), Image.LANCZOS), (x, y))
        # from the front and from the side; from near — a column for the left one and a column for the right one
        places = [(k, j) for k in range(2) for j in range(2)] if told["close"] else [(0, 0), (1, 0)]
        tall = row // 2 if told["close"] else row
        for n_view, (k, j) in enumerate(places):
            picture = _bare(shot["lines"][n_view], (wide, tall)) if told["bare"] else next_picture(wide, tall)
            if told.get("floor"):
                _floor(picture, float(told["floor"]))
            left = x + film_wide + face_wide + wide * k
            page.paste(picture, (left, y + tall * j))
            if told["close"]:
                ink.rectangle([left, y + tall * j, left + wide - 1, y + tall * j + tall - 1], outline=(198, 206, 212), width=2)
                ink.text((left + 7, y + tall * j + 3), "LR"[k], fill=(18, 28, 34), font=font)
        # the face stands over the face: the one of the video above, the one of the character under it
        spot, small = shot.get("face"), row // 2
        if films and films[n] and spot and face_wide:
            w = films[n].width
            side = spot["side"] * w
            box = [spot["x"] * w - side / 2, spot["y"] * w - side / 2, spot["x"] * w + side / 2, spot["y"] * w + side / 2]
            piece = films[n].crop([round(v) for v in box]).resize((small, small), Image.LANCZOS)
            page.paste(piece if spot["seen"] else Image.blend(piece, Image.new("RGB", piece.size, ROOM), 0.65), (x + film_wide, y))
        if face:
            page.paste(next_picture(face, face).resize((small, small)), (x + film_wide, y + small))
        text = str(shot.get("label") or shot["frame"])
        ink.rectangle([x, y, x + ink.textlength(text, font=font) + 14, y + 22], fill=(18, 28, 34))
        ink.text((x + 7, y + 3), text, fill="white", font=font)
    page.save(target)
    faces = [name for name, there in (("лицо ролика", film_face), ("лицо персонажа", face)) if there]
    views = [f"{side} {told['close']}: спереди, под ней снаружи" for side in ("левая", "правая")] if told["close"] else told.get("views") or ["спереди", "сбоку"]
    return (["кадр ролика"] if films else []) + (["лицо ролика над лицом персонажа"] if len(faces) == 2 else faces) + views


def _shots(path: Path, wide: int, tall: int) -> Iterator[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """The pictures of ``packed`` (raster.mjs) one after another: which material is where, the light there and the place in its picture."""
    with path.open("rb") as file:
        while head := file.read(8):
            pressed, there = struct.unpack("<II", head)
            number = np.frombuffer(zlib.decompress(file.read(pressed), -15), dtype=np.uint8).reshape(tall, wide)
            light = np.frombuffer(file.read(there), dtype=np.uint8).astype(np.float32) / 255
            yield number, light, np.frombuffer(file.read(there * 4), dtype=np.uint16).reshape(-1, 2).astype(np.float32) / 65535


def film(work: Path, told: Dict[str, Any], paint: Paint, frame_of: Callable[[int, float], Optional[Path]], size: Tuple[int, int]) -> Iterator[bytes]:
    """The film frame by frame, as bytes of its points: the video (``size``: how wide and high it is, 0 wide — there is none;
    ``frame_of(number, second of the video)`` — its picture), the figure from the front and from the side. The floor has marks at even distances: a foot
    that slides goes over them."""
    wide, tall, sharp, half = int(told["wide"]), int(told["tall"]), int(told["sharp"]), float(told["half"])
    font, scale = ImageFont.load_default(17), tall / 2 / half
    pictures = _shots(work / "reel.bin", wide * sharp, tall * sharp)
    last = Image.new("RGB", (size[0], tall), (18, 28, 34)) if size[0] else None
    for n, shot in enumerate(told["shots"]):
        page = Image.new("RGB", (size[0] + wide * 2, tall), ROOM)
        ink = ImageDraw.Draw(page)
        if last is not None:
            path = frame_of(n, shot["film_s"])
            if path is not None:
                with Image.open(path) as one:
                    last = one.convert("RGB").resize((size[0], tall))
            page.paste(last, (0, 0))
        for k, across in enumerate(shot["across"]):
            left, picture, floor = size[0] + wide * k, _coloured(*next(pictures), paint, sharp), float(told["floor"])
            edge = _floor(picture, floor)
            for mark in range(math.ceil((across - wide / 2 / scale) / TICK), math.floor((across + wide / 2 / scale) / TICK) + 1):
                x = wide / 2 + (mark * TICK - across) * scale
                edge.line([x, floor + 2, x, floor + (12 if mark % 4 == 0 else 7)], fill=EDGE, width=2)
            page.paste(picture, (left, 0))
            ink.line([left, 0, left, tall], fill=(198, 206, 212), width=2)
        text = str(shot.get("label") or shot["frame"])
        ink.rectangle([0, 0, ink.textlength(text, font=font) + 16, 26], fill=(18, 28, 34))
        ink.text((8, 4), text, fill="white", font=font)
        yield page.tobytes()
