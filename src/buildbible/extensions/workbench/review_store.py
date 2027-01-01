"""Where the review board keeps what is said about the files of a project: marks, remarks with their pictures, notes of agents, titles.

It lies beside the history of the project, in ``<companion>/review``, and goes wherever the project goes. A project without a
companion has it in the Studio's own folder, ``workbench/<store>/<project>.json``, where all of them had it before. What is still
there is taken over when the Studio starts or the board turns to it, all of a project at once. A server of an earlier version may
run on and write there: it finds nothing of what was taken over and begins anew, so what it has written is joined in, each store
by its own rule.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from ...onboarding.result_files import MARKS
from ...storage.safe_io import atomic_update_file_cas, exclusive_lock, plain_path, read_settled, remove_file
from . import review_guide

SHOTS, PICTURE = "review_shots", re.compile(r"[0-9a-f]{12}\.jpg")
_homes: Dict[Tuple[str, str], Tuple[Tuple, Path, Optional[Path]]] = {}
_turn = threading.local()


def _stamp(*files: Path) -> Tuple:
    out = []
    for file in files:
        try:
            stat = file.stat()
            out.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def home(state: Path, project_id: str) -> Optional[Path]:
    """The companion of a connected project. Asked several times for one answer of the board: read again only when the list of
    projects or the description of this one has been written."""
    db = Path(state) / "buildbible.db"
    key, listed = (str(db), project_id), _stamp(db, Path(f"{db}-wal"))
    seen = _homes.get(key)
    if seen and seen[0] == (listed, _stamp(seen[1] / ".buildbible/project.json")):
        return seen[2]
    found = review_guide._registered(state, project_id)
    if not found:
        return None
    companion = found[0] if (found[1].get("metadata") or {}).get("layout") == "companion" else None
    _homes[key] = ((listed, _stamp(found[0] / ".buildbible/project.json")), found[0], companion)
    return companion


def _plain(target: Path, what: str) -> Path:
    """A link that leads elsewhere is refused. While a file is being created Windows may give its path in the extended
    form: compared as it is, it would look like another place."""
    if plain_path(target.parent.resolve()) != target.parent or plain_path(target.resolve()) != target:
        raise ValueError(f"Путь к {what} выходит за пределы хранилища")
    return target


# ---- two sayings about one thing ---------------------------------------------------------------------------------------------
# ``now``: of the companion; ``was``: of the Studio's folder, written there by a server of the earlier version.

def _when(said: Any) -> Optional[float]:
    for name in ("updated_at", "at", "created_at", "modified"):
        value = said.get(name) if isinstance(said, dict) else None
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str) and value:
            return datetime.fromisoformat(value).timestamp()
    return None


def _two(now: Any, was: Any) -> Tuple[Any, Any]:
    """The earlier and the later. Without a time the later is ``was``: the other had been taken over by then."""
    a, b = _when(now), _when(was)
    return (was, now) if a is not None and b is not None and a > b else (now, was)


def _later(now: Any, was: Any) -> Any:
    """Whole, one of the two: fields of both together would be what nobody has said."""
    return _two(now, was)[1]


def _each(join: Callable[[Any, Any], Any], name: Callable[[str], str] = str) -> Callable[[dict, dict], dict]:
    def joined(now: dict, was: dict) -> dict:
        out, known = dict(now), {name(key): key for key in now}
        for key, said in was.items():
            mine = known.get(name(key), key)
            out[mine] = join(now[mine], said) if mine in now else said
        return out
    return joined


def _rows(one: Callable[[dict], Any], join: Callable[[dict, dict], dict] = _later) -> Callable[[list, list], list]:
    """The rows of both lists in the order they were written; ``one`` tells whether two of them are the same."""
    def joined(now: list, was: list) -> list:
        out = {one(row): row for row in now}
        for row in was:
            out[one(row)] = join(out[one(row)], row) if one(row) in out else row
        return sorted(out.values(), key=lambda row: _when(row) or 0.0)
    return joined


_whole = _rows(lambda row: json.dumps(row, sort_keys=True))


def _mark(now: dict, was: dict) -> dict:
    """A verdict goes with its comment, its time and the version of the file it was given to: none of them passes to another."""
    early, late = _two(now, was)
    said = early if (early.get("verdict") or early.get("comment")) and not (late.get("verdict") or late.get("comment")) else late

    def remark(mine: dict, other: dict) -> dict:
        """The words of the later entry; what only a server writes into a remark, that one did not know."""
        old, new = (mine, other) if late is was else (other, mine)
        return {**old, **new, **{name: old[name] for name in ("shot", "closure_history", *(("fixed",) if new.get("done") else ())) if old.get(name) and not new.get(name)}}

    entry = {**early, **{name: value for name, value in late.items() if value}}
    for name in ("verdict", "comment", "updated_at", "sha256", "same_at"):
        entry.pop(name, None)
        if name in said:
            entry[name] = said[name]
    entry["previous"] = _whole(now.get("previous") or [], was.get("previous") or [])[::-1]  # the latest first
    if remarks := _rows(lambda row: row["id"], remark)(now.get("remarks") or [], was.get("remarks") or []):
        entry["remarks"] = remarks
    return entry


def _movements(now: dict, was: dict) -> dict:
    """The codes of movements are one in any case of letters, and a file sent once more stays on its stage, as the board has it.
    Two characters begun under one letter: the one that has movements keeps it."""
    def again(mine: dict, other: dict) -> dict:
        return {**mine, **{name: other[name] for name in ("note", "written") if other.get(name)}}

    taken = {track for track, title in (now.get("groups") or {}).items() if (was.get("groups") or {}).get(track, title) != title}
    was = {**was, **{part: {track: said for track, said in was[part].items() if track not in taken} for part in ("groups", "ways") if was.get(part)}}
    rules = {"steps": _each(_rows(lambda row: row["key"], again), str.casefold), "routes": _each(_later, str.casefold), "route_history": _each(_whole, str.casefold)}
    return {**was, **now, **{part: rules.get(part, _each(_later))(now[part], was[part]) for part in now if part in was}}


STORES: Dict[str, Tuple[str, Callable[[dict, dict], dict]]] = {
    "review_verdicts": ("marks", _each(_mark)),
    "review_agent_comments": ("notes", _each(_rows(lambda row: row["id"]))),
    "review_media_info": ("titles", _each(lambda now, was: {name: value for said in _two(now, was) for name, value in said.items()})),
    "review_board_settings": ("settings", _later),
    "review_requests": ("requests", _each(_later)),
    "review_reply_reads": ("read", lambda now, was: {**was, **now}),
    "review_movements": ("movements", _movements)}


# ---- taking over -------------------------------------------------------------------------------------------------------------

def _document(raw: bytes) -> dict:
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Ожидался объект")
    return data


def _take_file(old: Path, new: Path, join: Callable[[dict, dict], dict]) -> None:
    def joined(now: Optional[bytes]) -> bytes:
        if now is None:
            return was  # as it is, a damaged one too: its reader says so
        try:
            return (json.dumps(join(_document(now), _document(was)), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Оценки и пометки не объединены, один из файлов не читается: {new} или {old}. Ничего не изменено") from exc

    with exclusive_lock(old):  # a server of the earlier version writes by this lock: what it has to say waits, or is read here
        was = read_settled(old)
        if was is not None:
            atomic_update_file_cas(new, joined)
            remove_file(old)


def _take_pictures(old: Path, new: Path) -> None:
    """A remark drawn anew keeps the name of its picture: of two different ones the later stays."""
    new.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(new):
        for picture in sorted(old.iterdir()) if old.is_dir() else ():
            if not PICTURE.fullmatch(picture.name) or picture.is_symlink():
                continue
            with exclusive_lock(picture):
                there = new / picture.name
                if not there.is_file() or there.read_bytes() != picture.read_bytes() and picture.stat().st_mtime >= there.stat().st_mtime:
                    part = new / f".{picture.name}.{os.getpid()}"
                    try:
                        shutil.copy2(picture, part)
                        os.replace(part, there)
                    finally:
                        part.unlink(missing_ok=True)
                remove_file(picture)
        try:
            old.rmdir()
        except OSError:
            pass  # not empty: a picture has just come in, or what is not a picture of ours lies there


def held() -> bool:
    """Does this very thread hold the files of the board? Then nothing is written into them beside what it does: it would wait for itself."""
    return getattr(_turn, "still", False)


@contextmanager
def as_they_lie() -> Iterator[None]:
    """For who holds the files of the board by their locks: what an earlier version writes meanwhile is taken over after that."""
    was, _turn.still = held(), True
    try:
        yield
    finally:
        _turn.still = was


def _place(state: Path, project_id: str) -> Tuple[Path, Optional[Path]]:
    """The Studio's own folder of the board and the one in the companion, with everything in the latter."""
    root = plain_path(Path(state).resolve())
    own, companion = root / "workbench", home(root, project_id)
    if companion is None:
        return own, None
    there = plain_path(companion) / MARKS
    if not held():
        pictures = _plain(own / SHOTS / project_id, "снимкам")
        left = [(_plain(own / store / f"{project_id}.json", "оценкам"), name, join) for store, (name, join) in STORES.items()]
        try:
            if pictures.is_dir():
                _take_pictures(pictures, _plain(there / "shots", "снимкам"))
            for old, name, join in left:
                if old.is_file():
                    _take_file(old, _plain(there / f"{name}.json", "оценкам"), join)
        except OSError as exc:
            raise ValueError(f"Оценки и пометки ещё не перенесены в папку проекта, файл занят или недоступен: {exc}. Ничего не потеряно, попробуйте ещё раз") from exc
    return own, there


def file_of(state: Path, store: str, project_id: str, what: str) -> Path:
    """The file of one store of the board; ``what`` names it in a refusal, in the dative."""
    own, there = _place(state, project_id)
    return _plain(own / store / f"{project_id}.json" if there is None else there / f"{STORES[store][0]}.json", what)


def pictures_of(state: Path, project_id: str) -> Path:
    """The folder with the pictures of the remarks, named by them."""
    own, there = _place(state, project_id)
    return _plain(own / SHOTS / project_id if there is None else there / "shots", "снимкам")


def configure(state_dir: Optional[Path] = None) -> List[Any]:
    """When the Studio or the server of an agent starts: a project taken to another computer before its board was opened takes
    its marks along. One whose history is not within reach waits for it."""
    own = Path(state_dir) / "workbench" if state_dir else None
    for project_id in sorted({file.stem for store in (*STORES, SHOTS) for file in (own / store).glob("*")} if own else ()):
        try:
            _place(Path(state_dir), project_id)
        except (ValueError, OSError):
            pass  # the board says it when it is opened
    return []
