"""A film of an effect (V-236). The page of the workshop draws the pictures, each in its full size, and hands them over one by one; here
they wait for each other in a folder of their own and become one file: a film with transparency, a usual film or an archive of PNG.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import struct
import zipfile
from pathlib import Path
from typing import Any, Dict

from ...onboarding import jobs
from ..workbench import video_compress as coder
from ..workbench.media import _decoded

KINDS = {"alpha": ".mov", "plain": ".mp4", "pictures": ".zip"}
RATES = (24, 25, 30, 50, 60)
SIDES = (64, 4096)
MOST = 120 * 60          # pictures in one film
PICTURE = 96 * 1024**2   # no picture is larger than that
SPARE = 2 * 1024**3      # so much of the disk stays free
ABOUT = "film.json"
# the film says outright what its colours mean: without it every second program shows them paler or darker
COLOURS = "scale=out_color_matrix=bt709:out_range=tv,format={},setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
SAVED = {
    "alpha": ["-vf", COLOURS.format("yuva444p10le"), "-c:v", "prores_ks", "-profile:v", "4444", "-alpha_bits", "16", "-vendor", "apl0"],
    "plain": ["-vf", COLOURS.format("yuv420p"), "-c:v", "libx264", "-preset", "medium", "-crf", "14", "-movflags", "+faststart"],
}


def _whole(value: Any, low: int, high: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{what}: нужно целое число от {low} до {high}")
    return value


def _folder(companion: Path, film: Any) -> Path:
    if not isinstance(film, str) or not re.fullmatch(r"[0-9a-f]{32}", film):
        raise ValueError("Нет такой съёмки")
    folder = Path(companion) / "jobs" / f".upload-{film}"
    if not (folder / ABOUT).is_file():
        raise ValueError("Этой съёмки уже нет: начни заново")
    return folder


def _about(folder: Path) -> Dict[str, Any]:
    return json.loads((folder / ABOUT).read_text(encoding="utf-8"))


def _picture(folder: Path, i: int) -> Path:
    return folder / f"{i:05d}.png"


def begin(companion: Path, asked: Dict[str, Any]) -> Dict[str, Any]:
    """A place for the pictures of one film → its id."""
    kind = asked.get("kind")
    if kind not in KINDS:
        raise ValueError("Неизвестный вид ролика")
    if kind != "pictures" and coder.problem():
        raise ValueError("Ролик собирает программа FFmpeg, а её на компьютере нет. Кадры PNG можно забрать и без неё.")
    about = {"kind": kind, "width": _whole(asked.get("width"), *SIDES, "Ширина"), "height": _whole(asked.get("height"), *SIDES, "Высота"),
             "count": _whole(asked.get("count"), 1, MOST, "Число кадров"), "fps": asked.get("fps"),
             "name": re.sub(r"[^\w.-]+", "-", str(asked.get("name") or ""))[:80].strip("-.") or "effect"}
    if about["fps"] not in RATES:
        raise ValueError("Частота кадров: " + ", ".join(map(str, RATES)))
    if about["width"] % 2 or about["height"] % 2:
        raise ValueError("Ширина и высота ролика должны быть чётными")
    folder = jobs.new_staging(companion)
    (folder / ABOUT).write_text(json.dumps(about, ensure_ascii=False), encoding="utf-8")
    return {"film": folder.name.removeprefix(".upload-")}


def take(companion: Path, asked: Dict[str, Any]) -> Dict[str, Any]:
    """One picture of the film: PNG, in the size that was named at the beginning."""
    folder = _folder(companion, asked.get("film"))
    about = _about(folder)
    i = _whole(asked.get("i"), 0, about["count"] - 1, "Номер кадра")
    sent = asked.get("data")
    if not isinstance(sent, str) or len(sent) > PICTURE * 4 // 3 + 8:
        raise ValueError("Кадр не пришёл или слишком велик")
    try:
        data = base64.b64decode(sent, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Кадр пришёл повреждённым") from exc
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or struct.unpack(">II", data[16:24]) != (about["width"], about["height"]):
        raise ValueError("Кадр — не PNG нужного размера")
    if shutil.disk_usage(folder).free < SPARE + len(data):
        raise ValueError("На диске не хватает места для кадров. Освободи место или возьми размер поменьше.")
    _picture(folder, i).write_bytes(data)
    return {"got": i}


def drop(companion: Path, asked: Dict[str, Any]) -> Dict[str, Any]:
    """The person has stopped the film or it did not come out: its pictures go."""
    try:
        shutil.rmtree(_folder(companion, asked.get("film")), ignore_errors=True)
    except ValueError:
        pass
    return {}


def build(companion: Path, film: str, out: Path) -> Path:
    """All the pictures are here → the file. The pictures are removed when it is ready."""
    folder = _folder(companion, film)
    about = _about(folder)
    count, kind = about["count"], about["kind"]
    lost = [i for i in range(count) if not _picture(folder, i).is_file()]
    if lost:
        raise ValueError(f"Не хватает кадров: {len(lost)} из {count}")
    target = out / f"{about['name']}-{about['width']}x{about['height']}-{about['fps']}{KINDS[kind]}"
    if kind == "pictures":
        with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as box:
            for i in range(count):
                jobs.check_cancelled()
                box.write(_picture(folder, i), f"{about['name']}_{i + 1:05d}.png")
                if i % 20 == 0:
                    jobs.report_progress(i / count, "Складываю кадры")
    else:
        tools = coder.binaries()
        if not tools:
            raise ValueError(coder.problem())
        text = "Собираю ролик"
        jobs.report_progress(0.02, text)
        coder.checked([tools[0], "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-framerate", str(about["fps"]), "-i", str(folder / "%05d.png"),
                       *SAVED[kind], "-r", str(about["fps"]), "-an", "-threads", "6", "-progress", "pipe:1", "-nostats", str(target)],
                      cwd=out, timeout=7200, on_line=_decoded(count / about["fps"], 0.02, 0.98, text))
        if not target.is_file() or not target.stat().st_size:
            raise ValueError("FFmpeg не записал ролик")
    shutil.rmtree(folder, ignore_errors=True)
    jobs.report_progress(1.0, f"Готово: {target.name}")
    return target
