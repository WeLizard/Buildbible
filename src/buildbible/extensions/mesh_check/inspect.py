"""What was said of a model right on it: remarks at a place of its surface and the seams the owner has drawn (V-182).

It lies in the companion, a file for a model (``mesh-check/looks/<key>.json``) with the pictures of the remarks beside it; the model's own
file is never changed. A place is kept twice: by its point in the space of the file (metres, Y up, as glTF writes it) and by the numbers of
its triangles. When the model comes anew, the point still tells where to look, while the numbers belong to the file they were taken from
(``stamp``).

A remark goes the way every work in BuildBible goes: the owner says what to put right (``fix``), an agent answers what it has done
(``check``), the owner closes it (``done``) or sends it back. An agent does not close a remark.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional

from ...onboarding import jobs
from ...storage.safe_io import read_settled, update_json_file
from ..workbench.folders import inside, project_path, sent_jpeg
from . import models

SCHEMA = "buildbible.model-look/1"
FOLDER = PurePosixPath("mesh-check/looks")
OWNER = "owner"
KINDS = {"point": "точка", "ring": "обведено", "faces": "грани"}
STATES = {"fix": "исправить", "check": "агент ответил, смотрит владелец", "done": "готово"}
MOST_MARKS, MOST_WORDS, MOST_RANGES = 200, 2000, 20_000
MOST_LINES, MOST_POINTS = 20_000, 200_000   # a model falling into thousands of islands has thousands of seams
# An answer to an agent is no longer than 60 000 letters (tool_guides): what does not fit lies in the file it names.
ROOM_MARKS, ROOM_FACES, ROOM_LINES = 34_000, 14_000, 16_000
PICTURE_BYTES = 2 * 1024 * 1024
FAR = 1e6   # metres: a model exported in millimetres still fits


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _place(product: Path, path: Any) -> str:
    """The model as the list names it; only a model of the project has remarks."""
    rel = project_path(path)
    if rel.suffix.lower() not in models.MODEL_EXT:
        raise ValueError(f"{rel.name} — не модель")
    inside(product, rel)
    return rel.as_posix()


def _key(path: str) -> str:
    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:20]


def _file(companion: Path, path: str) -> Path:
    return Path(companion) / Path(*FOLDER.parts) / f"{_key(path)}.json"


def _stamp(product: Path, path: str) -> str:
    """Which version of the file the numbers of the triangles belong to; empty — the file is gone."""
    file = Path(product) / Path(*PurePosixPath(path).parts)
    try:
        return models.stamp(models.signature(file))
    except OSError:
        return ""


def _seen(asked: Any, now: str) -> str:
    """The version of the file the screen has: the numbers of the faces are of it, though the file may have been written anew since."""
    if asked is None:
        return now
    if not isinstance(asked, str) or not re.fullmatch(r"[0-9a-f]{6,40}", asked):
        raise ValueError("Версия файла модели описана неверно")
    return asked


def _document(path: str) -> Callable[[Optional[bytes]], Dict[str, Any]]:
    def read(raw: Optional[bytes]) -> Dict[str, Any]:
        """A damaged file is refused, or the next remark would be written over all of them."""
        if raw is None:
            return {"schema": SCHEMA, "path": path, "marks": [], "seams": {"own": [], "gone": [], "version": 0}}
        try:
            data = json.loads(raw)
            if data["schema"] != SCHEMA or not all(isinstance(m, dict) and m["id"] and m["state"] in STATES and isinstance(m["n"], int) for m in data["marks"]):
                raise ValueError
            if not all(isinstance(data["seams"][k], list) for k in ("own", "gone")) or not isinstance(data["seams"]["version"], int):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"Файл пометок {FOLDER}/{_key(path)}.json в папке спутника повреждён: восстанови его из копии или удали") from None
        return data
    return read


# ---------- what may be written ----------

def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and abs(value) <= FAR


def _three(value: Any, what: str) -> List[float]:
    if not isinstance(value, list) or len(value) != 3 or not all(_number(v) for v in value):
        raise ValueError(f"{what} — три числа")
    return [float(f"{v:.6g}") for v in value]


def _words(value: Any, what: str, needed: bool = True) -> str:
    if not isinstance(value, str) or len(value) > MOST_WORDS or "\0" in value:
        raise ValueError(f"{what} — до {MOST_WORDS} букв")
    if needed and not value.strip():
        raise ValueError(f"{what}: напишите хоть слово")
    return value.strip()


def _faces(asked: Any) -> List[Dict[str, Any]]:
    """``[{part, name, ranges: [[first, last]]}]``: ``part`` — the number of the mesh in the file in the order of its nodes."""
    if not isinstance(asked, list) or len(asked) > 500:
        raise ValueError("Грани пометки — список по сеткам")
    out, room = [], MOST_RANGES
    for one in asked:
        ranges = one.get("ranges") if isinstance(one, dict) else None
        if not isinstance(ranges, list) or not isinstance(one.get("part"), int) or one["part"] < 0:
            raise ValueError("Грани пометки описаны неверно")
        room -= len(ranges)
        if room < 0:
            raise ValueError("Граней в пометке слишком много: обведите место поменьше")
        for pair in ranges:
            if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, int) and not isinstance(v, bool) for v in pair) or not 0 <= pair[0] <= pair[1] < 2 ** 31:
                raise ValueError("Грани пометки описаны неверно")
        out.append({"part": one["part"], "name": str(one.get("name") or "")[:200], "ranges": ranges})
    return out


def _new(asked: Dict[str, Any]) -> Dict[str, Any]:
    if asked.get("kind") not in KINDS:
        raise ValueError(f"Пометка — одно из: {', '.join(KINDS)}")
    eye = asked.get("eye") if isinstance(asked.get("eye"), dict) else {}
    faces = _faces(asked.get("faces") or [])
    return {"kind": asked["kind"], "at": _three(asked.get("at"), "Место пометки"), "normal": _three(asked.get("normal"), "Наклон поверхности"),
            "faces": faces, "count": sum(b - a + 1 for one in faces for a, b in one["ranges"]),
            "eye": {"position": _three(eye.get("position"), "Место камеры"), "target": _three(eye.get("target"), "Взгляд камеры")}}


# ---------- remarks ----------

def _told(product: Path, companion: Path, path: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """``changed`` of a remark: the file has been written since, so the numbers of the triangles are of the former one."""
    stamp = _stamp(product, path)
    return {"path": path, "stamp": stamp, "marks": [{**m, "changed": bool(stamp) and m.get("stamp") != stamp} for m in data["marks"]],
            "seams": {**data["seams"], "changed": bool(stamp) and bool(data["seams"].get("stamp")) and data["seams"]["stamp"] != stamp}}


def read(product: Path, companion: Path, asked: Any) -> Dict[str, Any]:
    path = _place(product, asked)
    return _told(product, companion, path, _document(path)(read_settled(_file(companion, path))))


def _change(product: Path, companion: Path, asked: Any, how: Callable[[Dict[str, Any]], Any]) -> Dict[str, Any]:
    path = _place(product, asked)
    kept: Dict[str, Any] = {}

    def change(data: Dict[str, Any]) -> None:
        how(data)
        data["updated_at"] = _now()
        kept.update(data)

    update_json_file(_file(companion, path), _document(path), change, indent=1)
    _sweep(companion, path, kept)
    return _told(product, companion, path, kept)


def picture_of(companion: Path, path: str, mark: Dict[str, Any]) -> Optional[Path]:
    file = _file(companion, path).with_suffix("") / f"{mark['id']}.jpg"
    return file if mark.get("picture") and file.is_file() else None


def _sweep(companion: Path, path: str, data: Dict[str, Any]) -> None:
    """Pictures of remarks that are no more."""
    folder = _file(companion, path).with_suffix("")
    if folder.is_dir():
        known = {f"{m['id']}.jpg" for m in data["marks"]}
        for file in folder.glob("m-*.jpg"):
            if file.name not in known:
                file.unlink(missing_ok=True)


def _found(data: Dict[str, Any], ident: Any) -> Dict[str, Any]:
    mark = next((m for m in data["marks"] if m["id"] == ident or m["n"] == ident), None)
    if mark is None:
        raise ValueError("Такой пометки уже нет" if data["marks"] else "Пометок на этой модели нет")
    return mark


def mark(product: Path, companion: Path, asked_path: Any, asked: Any, picture: Any = None) -> Dict[str, Any]:
    """The owner puts a remark, or changes the words or the state of one by its ``id``. A remark sent back keeps what the agent has answered."""
    if not isinstance(asked, dict):
        raise ValueError("Нужна пометка")
    ident = asked.get("id")
    if ident is None:
        path = _place(product, asked_path)
        stamp = _stamp(product, path)
        if not stamp:
            raise ValueError("Файла модели уже нет")
        new = {"id": f"m-{uuid.uuid4().hex[:12]}", **_new(asked), "words": _words(asked.get("words"), "Пометка"), "state": "fix", "by": OWNER, "created": _now(), "stamp": _seen(asked.get("stamp"), stamp)}
        if picture is not None:
            data = sent_jpeg(picture, PICTURE_BYTES, "Снимок пометки")
            file = _file(companion, path).with_suffix("") / f"{new['id']}.jpg"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
            new["picture"] = file.relative_to(Path(companion)).as_posix()

        def add(doc: Dict[str, Any]) -> None:
            if len(doc["marks"]) >= MOST_MARKS:
                raise ValueError(f"На модели уже {MOST_MARKS} пометок: уберите готовые")
            doc["marks"].append({"n": max((m["n"] for m in doc["marks"]), default=0) + 1, **new})

        return _change(product, companion, path, add)

    words = None if asked.get("words") is None else _words(asked["words"], "Пометка")
    state = asked.get("state")
    if state not in (None, "fix", "done"):
        raise ValueError("Пометку можно вернуть в работу или закрыть")

    def edit(doc: Dict[str, Any]) -> None:
        one = _found(doc, ident)
        if words is not None and words != one["words"]:
            one.update(words=words, changed_at=_now())
        if state is not None and state != one["state"]:
            one.update(state=state, decided_at=_now())

    return _change(product, companion, asked_path, edit)


def unmark(product: Path, companion: Path, asked_path: Any, ident: Any) -> Dict[str, Any]:
    def drop(doc: Dict[str, Any]) -> None:
        doc["marks"].remove(_found(doc, ident))
    return _change(product, companion, asked_path, drop)


def answer(product: Path, companion: Path, asked_path: Any, ident: Any, text: Any, by: str) -> Dict[str, Any]:
    """An agent tells what it has done about a remark; whether it is right the owner decides."""
    said = _words(text, "Ответ")

    def reply(doc: Dict[str, Any]) -> None:
        one = _found(doc, ident)
        if one["state"] == "done":
            raise ValueError("Владелец уже закрыл эту пометку")
        one.update(state="check", answer={"text": said, "by": by, "at": _now()})

    return _change(product, companion, asked_path, reply)


# ---------- seams ----------

def _lines(asked: Any, what: str) -> List[Dict[str, Any]]:
    """Lines as points of the surface, ``[{points: [[x, y, z]], loop?}]``: a seam goes from one to the next along the edges."""
    if not isinstance(asked, list) or len(asked) > MOST_LINES:
        raise ValueError(f"{what} — список до {MOST_LINES} линий")
    out, room = [], MOST_POINTS
    for one in asked:
        points = one.get("points") if isinstance(one, dict) else None
        if not isinstance(points, list) or len(points) < 2:
            raise ValueError(f"{what}: у линии нужны хотя бы две точки")
        room -= len(points)
        if room < 0:
            raise ValueError(f"{what}: точек слишком много")
        out.append({"points": [_three(p, "Точка шва") for p in points], **({"loop": True} if one.get("loop") is True else {})})
    return out


def seams(product: Path, companion: Path, asked_path: Any, own: Any, gone: Any, version: Any, bare: Any = False, seen: Any = None) -> Dict[str, Any]:
    """The seams as the owner has them on the screen: ``own`` — drawn by him, ``gone`` — seams of the file he has taken away; ``bare`` — he has
    taken away nearly all of them, and ``own`` is every seam there is to be; ``seen`` — the version of the file on the screen. ``version`` — the one the screen had: two windows do not write over each other."""
    new = {"own": _lines(own, "Швы"), "gone": _lines(gone, "Убранные швы"), **({"bare": True} if bare is True else {})}
    path = _place(product, asked_path)
    stamp = _seen(seen, _stamp(product, path))

    def put(doc: Dict[str, Any]) -> None:
        if doc["seams"]["version"] != version:
            raise jobs.Conflict("Швы этой модели сохранены в другом окне. Обновите страницу: здесь старые")
        doc["seams"] = {**new, "version": doc["seams"]["version"] + 1, "stamp": stamp, "by": OWNER, "at": _now()}

    return _change(product, companion, path, put)


# ---------- what the list and an agent see ----------

def counts(companion: Path) -> Dict[str, Dict[str, int]]:
    """By the path of a model: how many of its remarks are to be put right, how many wait for the owner, how many seams he has drawn."""
    out: Dict[str, Dict[str, int]] = {}
    folder = Path(companion) / Path(*FOLDER.parts)
    for file in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        try:
            raw = json.loads(read_settled(file) or b"{}")
            path = raw["path"]
            data = _document(path)(json.dumps(raw).encode("utf-8"))
        except (ValueError, KeyError, TypeError, OSError):
            continue   # its model tells of it when it is opened
        states = [m["state"] for m in data["marks"]]
        found = {"fix": states.count("fix"), "check": states.count("check"), "done": states.count("done"), "seams": len(data["seams"]["own"]) + len(data["seams"]["gone"]) + int(data["seams"].get("bare") is True)}
        if any(found.values()):
            out[path] = found
    return out


def _long(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def for_agent(companion: Path, answer_: Dict[str, Any]) -> Dict[str, Any]:
    """A model's remarks with the files of their pictures, those that are done in a line; the seams as points that a program can find on the
    mesh. What would make the answer too long is counted, and ``file`` tells where it lies in full."""
    marks, rest, room, faces_room, short = [], [], ROOM_MARKS, ROOM_FACES, False
    for m in sorted(answer_["marks"], key=lambda m: m["state"] == "done"):
        one = {"n": m["n"], "state": m["state"], "words": m["words"]}
        if m["state"] == "done":
            one["words"] = m["words"] if len(m["words"]) <= 80 else m["words"][:79] + "…"
        else:
            file, size = picture_of(companion, answer_["path"], m), _long(m["faces"])
            fits = size <= min(4000, faces_room)
            faces_room -= size if fits else 0
            short = short or not fits
            one.update({k: m[k] for k in ("kind", "at", "normal", "count") if k in m}, faces=m["faces"] if fits else "не поместились: они в файле file",
                       **({"picture": str(file)} if file else {}), **({"answer": m["answer"]} if m.get("answer") else {}), **({"changed": "файл с тех пор изменился: номера граней от прежнего"} if m["changed"] else {}))
        if _long(one) > room:
            rest.append(m["n"])
            continue
        room -= _long(one)
        marks.append(one)
    lines = answer_["seams"]
    told = {k: lines[k] for k in ("own", "gone") if lines[k]}
    if _long(told) > ROOM_LINES:
        short, told = True, {k: f"линий: {len(v)}, точек: {sum(len(one['points']) for one in v)}. Они в файле file, поле seams.{k}" for k, v in told.items()}
    if lines.get("bare"):
        told["all"] = "own — все швы, какие должны быть: прежние швы файла владелец зашил"
    elif told:
        told["all"] = "прежние швы файла остаются, кроме gone; к ним добавляются own"
    return {"path": answer_["path"], "marks": sorted(marks, key=lambda m: m["n"]), **({"rest": {"about": "номера пометок, которые не поместились в ответ: они в файле file", "n": sorted(rest)}} if rest else {}), "seams": told or None,
            **({"file": str(_file(companion, answer_["path"]))} if short or rest else {}),
            "axes": "точки — в метрах, ось Y вверх, как в glTF. В Blender после импорта это (x, −z, y)"}
