"""A drawing of a map (V-209): what the person wants to be where, in layers, each of its own.

Heights are drawn as a heat map - a colour is a height in metres. Water, woods and houses are painted squares, roads are lines,
places are points. What is not drawn is empty, and the maker (``drawn.py``) thinks it up. Everything lies in parts of the side of
the map, the first row in the south: the same drawing is good for a place of any size.

A drawing lives in ``world/sketches/<id>.json`` of the companion, the picture it was made from - beside it.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ....core.exceptions import OptimisticLockError
from ....onboarding import world_map as wm
from ....storage.safe_io import atomic_write_file_cas

FORMAT, VERSION = "buildbible.world-sketch", 1
FOLDER = "sketches"
SIDE = 128                          # squares along a side
MASKS = {"water": "01", "woods": "012", "homes": "01"}      # woods: 2 - here there must be none
ROADS = {"main": "Дорога", "side": "Улица", "trail": "Тропа"}
LOWEST, HIGHEST = -50, 400          # metres
SIZES = (100, 500)
HEAT = ["#27489a", "#2f8fc6", "#3fa97c", "#a9c957", "#f3d152", "#ec8b3b", "#cf3f34", "#8c1f2e"]      # the colours of the heights, from the lowest to the highest
MOST_ROADS, MOST_POINTS, MOST_PLACES = 60, 400, 40
MOST_PICTURE = 3_000_000
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def blank(title: str = "Рисунок", size: float = 240) -> Dict[str, Any]:
    return {"title": title, "size": size, "scale": [0, 40], "heights": [[None] * SIDE for _ in range(SIDE)], **{k: ["0" * SIDE] * SIDE for k in MASKS}, "roads": [], "places": []}


def _number(v: Any, low: float, high: float, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f"Рисунок: {what} — число от {low:g} до {high:g}")
    return v


def check(raw: Any, places: Dict[str, str]) -> Dict[str, Any]:
    """The drawing as it is understood. What is left out is empty; what is wrong is told."""
    if not isinstance(raw, dict):
        raise ValueError("Рисунок — объект со слоями")
    odd = set(raw) - {"id", "title", "size", "scale", "heights", *MASKS, "roads", "places"}
    if odd:
        raise ValueError(f"Рисунок: таких слоёв нет: {', '.join(sorted(map(str, odd)))}")
    out = blank(str(raw.get("title") or "Рисунок").strip()[:80] or "Рисунок", _number(raw.get("size", 240), *SIZES, "размер в метрах"))
    scale = raw.get("scale", out["scale"])
    if not isinstance(scale, list) or len(scale) != 2 or _number(scale[0], LOWEST, HIGHEST, "низ шкалы") >= _number(scale[1], LOWEST, HIGHEST, "верх шкалы"):
        raise ValueError("Рисунок: шкала высот — два числа, низ меньше верха")
    out["scale"] = [round(v, 1) for v in scale]
    rows = raw.get("heights")
    if rows is not None:
        if not isinstance(rows, list) or len(rows) != SIDE or any(not isinstance(r, list) or len(r) != SIDE for r in rows):
            raise ValueError(f"Рисунок: heights — {SIDE} строк по {SIDE} высот в метрах, null — не задано")
        out["heights"] = [[None if v is None else round(float(_number(v, LOWEST, HIGHEST, "высота")), 1) for v in r] for r in rows]
    for name, marks in MASKS.items():
        rows = raw.get(name)
        if rows is None:
            continue
        if not isinstance(rows, list) or len(rows) != SIDE or any(not isinstance(r, str) or len(r) != SIDE or set(r) - set(marks) for r in rows):
            raise ValueError(f"Рисунок: {name} — {SIDE} строк по {SIDE} знаков из «{marks}»")
        out[name] = list(rows)
    point = lambda p: [round(float(_number(v, 0, 1, "место на карте")), 4) for v in p] if isinstance(p, list) and len(p) == 2 else _number(None, 0, 1, "место на карте")
    roads, marks = raw.get("roads") or [], raw.get("places") or []
    if not isinstance(roads, list) or len(roads) > MOST_ROADS or not isinstance(marks, list) or len(marks) > MOST_PLACES:
        raise ValueError(f"Рисунок: дорог не больше {MOST_ROADS}, мест не больше {MOST_PLACES}")
    for r in roads:
        if not isinstance(r, dict) or r.get("kind") not in ROADS or not isinstance(r.get("points"), list) or not 2 <= len(r["points"]) <= MOST_POINTS:
            raise ValueError(f"Рисунок: дорога — kind из {', '.join(ROADS)} и от 2 до {MOST_POINTS} точек")
        out["roads"].append({"kind": r["kind"], "points": [point(p) for p in r["points"]]})
    for p in marks:
        if not isinstance(p, dict) or p.get("kind") not in places:
            raise ValueError(f"Рисунок: место — kind из {', '.join(places)}")
        out["places"].append({"kind": p["kind"], "at": point(p.get("at"))})
    return out


def empty(s: Dict[str, Any]) -> bool:
    return not s["roads"] and not s["places"] and all(v is None for r in s["heights"] for v in r) and all(not r.strip("0") for k in MASKS for r in s[k])


def sha(s: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({k: s[k] for k in ("size", "heights", *MASKS, "roads", "places")}, sort_keys=True).encode()).hexdigest()[:16]


# ---- where the drawings lie --------------------------------------------------------------------------------------------

def _file(companion: Path, ident: Any) -> Path:
    if not isinstance(ident, str) or not _NAME.fullmatch(ident):
        raise ValueError("Рисунок: имя — латинские буквы, цифры и дефис")
    return wm.world_root(companion) / FOLDER / f"{ident}.json"


def listed(companion: Path) -> List[Dict[str, Any]]:
    """The drawings of the project, the latest first."""
    rows = []
    for path in (wm.world_root(companion) / FOLDER).glob("*.json"):
        data = wm._read_json(path)
        if isinstance(data, dict) and data.get("format") == FORMAT:
            rows.append({"id": path.stem, "title": data["sketch"].get("title") or path.stem, "saved_at": data.get("saved_at") or "", "size": data["sketch"].get("size"), "drawn": sha(data["sketch"])})
    return sorted(rows, key=lambda r: r["saved_at"], reverse=True)


def opened(companion: Path, ident: Any, places: Dict[str, str], picture: bool = True) -> Dict[str, Any]:
    path = _file(companion, ident)
    data = wm._read_json(path)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"Рисунка «{ident}» нет")
    s, image = check(data.get("sketch"), places), path.with_suffix(".jpg")
    out = {"id": path.stem, "sketch": s, "sha256": _hash(path), "drawn": sha(s)}
    if picture:
        out["picture"] = "data:image/jpeg;base64," + base64.b64encode(image.read_bytes()).decode() if image.is_file() else ""
    return out


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def save(companion: Path, ident: Any, raw: Any, base: Any, who: str, places: Dict[str, str], picture: Optional[str] = None) -> Dict[str, Any]:
    """``base`` - the hash the drawing was read with. Without ``ident`` a new one is begun. ``picture`` - what lies under the layers; an empty one takes it away."""
    s = check(raw, places)
    image = None if picture is None else _image(picture)
    text, n = json.dumps({"format": FORMAT, "version": VERSION, "saved_at": wm.now(), "saved_by": who, "sketch": s}, ensure_ascii=False, separators=(",", ":")) + "\n", 1
    while True:
        path = _file(companion, ident or f"map-{n}")
        try:
            done = "" if not ident and path.exists() else atomic_write_file_cas(path, text, expected_sha256=base or "")
        except OptimisticLockError:
            if ident:
                raise wm.EditsConflict("Рисунок уже изменили в другом окне") from None
            done = ""
        if done:
            break
        n += 1      # the name is taken, perhaps this very moment
    if image:
        path.with_suffix(".jpg").write_bytes(image)
    elif image is not None:
        path.with_suffix(".jpg").unlink(missing_ok=True)
    return {"id": path.stem, "sha256": done, "drawn": sha(s)}


def _image(text: str) -> bytes:
    if not text:
        return b""
    head, _, body = text.partition(",")
    try:
        data = base64.b64decode(body if head.startswith("data:") else text, validate=True)
    except ValueError:
        raise ValueError("Картинка не читается") from None
    if len(data) > MOST_PICTURE or data[:2] != b"\xff\xd8":
        raise ValueError("Подложка — картинка JPEG до 3 МБ")
    return data


def drop(companion: Path, ident: Any) -> Dict[str, Any]:
    """A drawing goes away to ``world/_removed``, where it can be found."""
    path = _file(companion, ident)
    if not path.is_file():
        raise ValueError(f"Рисунка «{ident}» нет")
    away = wm.world_root(companion) / "_removed" / f"sketch-{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    away.mkdir(parents=True)
    for one in (path, path.with_suffix(".jpg")):
        if one.is_file():
            one.rename(away / one.name)
    return {"id": path.stem, "where": f"world/_removed/{away.name}"}


__all__ = ["FORMAT", "HEAT", "MASKS", "ROADS", "SIDE", "blank", "check", "drop", "empty", "listed", "opened", "save", "sha"]
