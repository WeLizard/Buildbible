"""The owner's bin (V-175, 24.12.2026): a file he takes away with his own button goes here and comes back as it was.

It lies in the companion (``.bin/<entry>/``: ``files/`` with the files under numbers and ``item.json``, which says where they
were), so the project itself keeps no trace of it. Only the owner's screens call this module: agents and background work have no
way in. Everything of one entry moves or nothing does. The entry is written before the first file moves: whatever happens
afterwards, a power cut too, it says where every file belongs, and «Вернуть» puts it right. Two of his buttons never work at the
same time, from two windows either: the second waits, and then sees what the first has done.

A file sent to BuildBible (``assets/<name>/revs/<sha>/``) is a version of a thing in work: the version goes whole, and the thing
stands at the one before it, or goes too when there is no other.
"""
from __future__ import annotations

import errno
import hashlib
import logging
import os
import re
import shutil
import stat
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple

from ..storage.safe_io import calc_file_sha256, exclusive_lock
from . import changes as ch
from . import jobs
from . import viewer_files as vf

FOLDER = ".bin"
ITEM = "item.json"
FILES, BURNING = "files", "burning"
ENTRY = re.compile(r"b-[0-9a-f]{12}")
SIDECARS = (".meta", ".import")          # what a game engine keeps beside a file; without the file it is litter
THUMBS = {"thumb", "thumbs", "thumbnail", "thumbnails"}
SECONDS = 6.0                            # a player or a virus scanner lets a file go in this time; a program that works with it does not
TURN = 20.0                              # how long a button waits for the other one that is at work
MOST = 20_000                            # files of one entry
UNFINISHED = ".bb-part"                  # a copy on its way to another disk; it gets its own name when it is whole

log = logging.getLogger(__name__)
_READ: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}   # item.json -> its time and size, what it says


def _home(companion: Path) -> Path:
    return Path(companion) / FOLDER


@contextmanager
def _alone(companion: Path) -> Iterator[None]:
    """One button at a time in every window and process; what the disk refuses is said in words."""
    try:
        if os.path.lexists(_home(companion)) and vf._linked(_home(companion)):
            raise ValueError("Корзина не может быть ссылкой")
        with exclusive_lock(_home(companion), TURN):
            yield
    except TimeoutError:
        raise ValueError("Корзина занята: ещё переносятся другие файлы. Подождите и нажмите ещё раз") from None
    except OSError as exc:
        raise ValueError(f"Диск не дал этого сделать: {exc.strerror or exc}") from exc


def _folders(companion: Path) -> List[Path]:
    try:
        return [p for p in _home(companion).iterdir() if ENTRY.fullmatch(p.name)]
    except OSError:
        return []


def _item(folder: Path) -> Optional[Dict[str, Any]]:
    path = folder / ITEM
    try:
        info = path.stat()
    except OSError:
        return None
    mark, had = (info.st_mtime_ns, info.st_size), _READ.get(str(path))
    if had and had[0] == mark:
        return had[1]
    item = ch._read_json(path, None)
    if not isinstance(item, dict) or not isinstance(item.get("moved"), list):
        return None
    _READ[str(path)] = (mark, item)
    return item


def _entries(companion: Path) -> List[Dict[str, Any]]:
    return sorted((item for item in map(_item, _folders(companion)) if item), key=lambda item: item["at"])


def _shown(item: Mapping[str, Any]) -> Dict[str, Any]:
    """An entry as the screen has it. ``preview``: the main file as the companion has it now."""
    scope = (item.get("receipt") or {}).get("scope", "board")
    return {"guarded": bool(item.get("receipt")), "scope": scope, **{k: item.get(k) for k in ("id", "at", "source", "path", "title", "kind", "count", "size")}, "preview": f"{FOLDER}/{item['id']}/{item['preview']}"}


def items(companion: Path) -> List[Dict[str, Any]]:
    """What lies in the bin, the latest first."""
    return [_shown(item) for item in reversed(_entries(companion)) if not item.get("burned")]


def unread(companion: Path) -> List[str]:
    """Folders of the bin that hold files and no record that can be read: nothing deletes them, and he is told where they lie."""
    return [f"{FOLDER}/{folder.name}" for folder in _folders(companion) if _item(folder) is None and any(_inside(folder / FILES))]


def count(companion: Path) -> int:
    return sum(1 for item in _entries(companion) if not item.get("burned"))


def withdrawn(companion: Path, asset: str, sha: str, origin: Mapping[str, Any]) -> bool:
    """An agent cannot silently recreate a version removed by its owner, even after burn."""
    imported = origin.get("import") or {}
    source = f"{imported.get('source')}:{imported.get('path')}"
    prefix = f"companion:assets/{asset}/revs/{sha}/"
    for entry in _entries(companion):
        for file in entry["files"]:
            if file["key"].startswith(prefix) or (file["key"] == source and file.get("sha256") == sha):
                return True
    return False


def taken(companion: Path) -> Dict[str, Dict[str, Any]]:
    """The files he took away, in the bin or for good: «source:path» → ``{at, modified}``, when he did and of what time the file
    was. One made anew under the same name is there again: that is for the caller to look."""
    return {file["key"]: {"at": item["at"], "modified": file["modified"]} for item in _entries(companion) for file in item["files"]}


# ---- moving ----------------------------------------------------------------------------------------------------------------

def _patiently(work: Callable[[], Any], name: str) -> None:
    """``work`` on a file somebody may be holding for a moment."""
    deadline = time.monotonic() + SECONDS
    while True:
        try:
            work()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise ValueError(f"Файл занят другой программой: {name}. Закройте его там и нажмите ещё раз") from None
            time.sleep(0.1)


def _carry(source: Path, target: Path) -> None:
    """Move a file or a folder; what is there already is never written over."""
    if os.path.lexists(target):
        raise ValueError(f"На этом месте уже есть другой файл: {target.name}")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _patiently(lambda: os.rename(source, target), source.name)
    except FileNotFoundError:
        raise ValueError(f"Файла уже нет: {source.name}") from None
    except OSError as exc:
        if source.is_dir() or not _another_disk(source, target):
            raise ValueError(f"Не удалось перенести {source.name}: {exc.strerror or exc}") from None
        _copy_over(source, target)


def _copy_over(source: Path, target: Path) -> None:
    """To another disk. The file gets its name there only when all of it is on that disk, and leaves here only after that."""
    part = target.with_name(target.name + UNFINISHED)
    try:
        _unlink(part)                                         # of a copy that was cut short
        before, read = source.stat(), hashlib.sha256()
        with open(source, "rb") as old, open(part, "wb") as new:
            while chunk := old.read(1 << 20):
                read.update(chunk)
                new.write(chunk)
            new.flush()
            os.fsync(new.fileno())
        after = source.stat()
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size) or read.hexdigest() != calc_file_sha256(part):
            raise ValueError(f"Файл изменился, пока его переносили: {source.name}")
        shutil.copystat(source, part)
        os.rename(part, target)
    except BaseException as exc:
        _drop(part)
        if isinstance(exc, OSError):
            raise ValueError(f"Не удалось перенести {source.name}: {exc.strerror or exc}") from None
        raise
    try:
        _patiently(lambda: _unlink(source), source.name)
    except BaseException:
        if source.exists():
            _drop(target)
        raise


def _another_disk(source: Path, target: Path) -> bool:
    return source.stat().st_dev != target.parent.stat().st_dev


def _unlink(path: Any) -> None:
    """«Read only» does not keep the owner from his file."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except PermissionError:
        if os.access(path, os.W_OK):
            raise
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        os.unlink(path)


def _drop(path: Path) -> None:
    try:
        _unlink(path)
    except OSError:
        log.warning("%s is left behind", path, exc_info=True)


def _inside(folder: Path) -> Iterator[Path]:
    """The files of a folder with everything under it. What lies behind a link is not of this folder."""
    try:
        with os.scandir(folder) as found:
            entries = list(found)
    except OSError:
        return
    for e in entries:
        if vf.entry_linked(e):
            continue
        if e.is_dir(follow_symlinks=False):
            yield from _inside(Path(e.path))
        else:
            yield Path(e.path)


def _erase(folder: Path) -> None:
    """As far as it goes: what somebody holds is swept away another time (``_sweep``). A link goes, what is behind it stays."""
    try:
        with os.scandir(folder) as found:
            entries = list(found)
    except OSError:
        return
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False) and not vf.entry_linked(e):
                _erase(Path(e.path))
            else:
                _unlink(e.path)
        except OSError:
            pass
    try:
        os.rmdir(folder)
    except OSError:
        pass


def _sweep(companion: Path) -> None:
    """What is left of entries that are over: files that were held when they were to go, and folders with neither a record nor files."""
    for folder in _folders(companion):
        item = _item(folder)
        if item and item.get("burned"):
            for name in (BURNING, FILES):
                _erase(folder / name)
        elif not (folder / ITEM).exists() and not any(_inside(folder / FILES)):
            _erase(folder)


def _same(kept: Path, there: Path) -> bool:
    """A move to another disk that was cut short leaves both. Of a version of a thing in work its own words may differ, who sent it and when."""
    if kept.is_dir() != there.is_dir():
        return False
    if kept.is_dir():
        mine, other = ({p.name: p for p in _inside(one) if p.name != "meta.json"} for one in (kept, there))
        return bool(mine) and set(mine) == set(other) and all(_same(mine[name], other[name]) for name in mine)
    return kept.stat().st_size == there.stat().st_size and calc_file_sha256(kept) == calc_file_sha256(there)


# ---- what goes together ------------------------------------------------------------------------------------------------------

def _by_stem(folder: Path) -> Tuple[Dict[str, List[Path]], Dict[str, List[Path]]]:
    """The files of a folder and the thumbnails in a folder beside them, by the name without its ending. Links are not
    followed: what lies behind them is not of this folder."""
    own: Dict[str, List[Path]] = {}
    small: Dict[str, List[Path]] = {}

    def gather(where: str, into: Dict[str, List[Path]]) -> List[str]:
        folders = []
        with os.scandir(where) as inside:
            for e in inside:
                if vf.entry_linked(e):
                    continue
                if e.is_dir(follow_symlinks=False):
                    folders.append(e.path)
                elif e.is_file(follow_symlinks=False) and not e.name.lower().endswith(SIDECARS):
                    into.setdefault(PurePosixPath(e.name).stem.lower(), []).append(Path(e.path))
        return folders

    for path in gather(str(folder), own):
        if os.path.basename(path).lower().strip("_- ") in THUMBS:
            gather(path, small)
    return own, small


def _asked(roots: Mapping[str, Path], main: Tuple[str, str], more: Iterable[Tuple[str, str]]) -> List[Tuple[str, str, Path]]:
    """The files he named, each once: source, path as it was named, the file. One of ``more`` that is not there is passed over."""
    found: Dict[Path, Tuple[str, str, Path]] = {}
    for n, (source, rel) in enumerate([main, *more]):
        try:
            if source not in roots:
                raise ValueError("Источник этого файла не подключён к проекту")
            file = vf.resolve(roots[source], rel)
        except ValueError:
            if n:
                continue
            raise
        found.setdefault(file, (source, "/".join(vf.clean_relative(rel)), file))
    return list(found.values())


def _plan(companion: Path, roots: Mapping[str, Path], asked: List[Tuple[str, str, Path]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """What moves: ``{source, path, from, dir?}`` for every file with what belongs to it; and the things in work whose versions go."""
    moves: Dict[Path, Dict[str, Any]] = {}
    versions: Dict[str, List[str]] = {}
    files: List[Tuple[str, Path]] = []
    bases = {source: Path(roots[source]).resolve() for source, _, _ in asked}
    for source, _, file in asked:
        if source != "companion":
            files.append((source, file))
            moves[file] = {"source": source}
            continue
        parts = file.relative_to(bases[source]).parts
        if len(parts) != 5 or parts[0] != "assets" or parts[2] != "revs":
            raise ValueError("Это рабочий файл Студии. В корзину убираются файлы проекта и присланное в BuildBible")
        if parts[3] not in versions.setdefault(parts[1], []):
            versions[parts[1]].append(parts[3])
            moves[file.parent] = {"source": source, "path": "/".join(parts[:4]), "dir": True}
    # Thumbnails are shown nowhere while the file is there: with it they go too, unless another file of that name stays.
    near: Dict[Path, Tuple[Dict[str, List[Path]], Dict[str, List[Path]]]] = {}
    going = {file for _, file in files}
    for source, file in list(files):
        own, small = near.get(file.parent) or near.setdefault(file.parent, _by_stem(file.parent))
        if not set(own.get(file.stem.lower(), ())) - going:
            files += [(source, one) for one in small.get(file.stem.lower(), ()) if one not in going]
            going.update(small.get(file.stem.lower(), ()))
    for source, file in files:
        for one in (file, *(file.with_name(file.name + ext) for ext in SIDECARS)):
            if one is file or vf.file_in(one.parent, one.name):
                moves[one] = {"source": source, "path": one.relative_to(bases[source]).as_posix()}
    if len(moves) > MOST:
        raise ValueError("Файлов слишком много для одного раза")
    return [{**said, "from": path} for path, said in moves.items()], [jobs.leaving(companion, asset, shas) for asset, shas in versions.items()]


def _size(path: Path) -> int:
    return sum(p.stat().st_size for p in _inside(path)) if path.is_dir() else path.stat().st_size


def _words(item: Mapping[str, Any]) -> str:
    return f"{item['title']}: файлов {item['count']}" if item["count"] > 1 else str(item["title"])


def _journal(companion: Path, kind: str, item: Mapping[str, Any]) -> None:
    """A line of what is done already: when it cannot be written, the work itself does not turn into an error."""
    try:
        ch._record(companion, "owner", kind, item["path"], _words(item), source=item["source"])
    except (OSError, ValueError, RuntimeError):
        log.warning("The journal did not take %s of %s", kind, item["path"], exc_info=True)


# ---- his three buttons -------------------------------------------------------------------------------------------------------

def put(companion: Path, roots: Mapping[str, Path], main: Tuple[str, str], more: Iterable[Tuple[str, str]] = (), title: str = "") -> Dict[str, Any]:
    """Take a file away together with ``more``, what was made from it."""
    with _alone(companion):
        return _put(Path(companion), roots, main, more, title)


def temporary_parts(key: str) -> Tuple[str, str, str]:
    """The only job files that can ever enter the owner's bin are individual input copies."""
    source, _, rel = key.partition(":")
    parts = vf.clean_relative(rel)
    if (source != "companion" or len(parts) != 5 or parts[0] != "jobs" or parts[2] != "in"
            or not jobs.JOB_ID.fullmatch(parts[1]) or rel != "/".join(parts)
            or any(":" in p or p.endswith((" ", ".")) for p in parts)):
        raise ValueError("Выберите отдельную рабочую копию на входе задания")
    return parts[1], parts[3], parts[4]


def _put(companion: Path, roots: Mapping[str, Path], main: Tuple[str, str], more: Iterable[Tuple[str, str]], title: str,
         *, check: Optional[Callable[..., dict]] = None, journal=None, temporary=False) -> Dict[str, Any]:
    asked = _asked(roots, main, more)
    source, rel, first = asked[0]
    if temporary:
        if check is None or journal is None or len(asked) > 200:
            raise ValueError("Сначала проверьте рабочие копии")
        moves, versions = [], []
        for root, path, file in asked:
            temporary_parts(f"{root}:{path}")
            if file.relative_to(companion.resolve()).as_posix() != path:
                raise ValueError("Путь к рабочей копии изменился")
            moves.append({"source": root, "path": path, "from": file})
    else:
        moves, versions = _plan(companion, roots, asked)
    entry = "b-" + uuid.uuid4().hex[:12]
    home = _home(companion) / entry
    for n, one in enumerate(moves):
        one["as"] = f"{FILES}/{n:05d}{'' if one.get('dir') else one['from'].suffix.lower()}"
    # the main file goes first, so it is number 0; a version of a thing in work is a folder with it inside
    inner = f"/{first.name}" if moves[0].get("dir") else ""
    item = {"id": entry, "at": datetime.now(timezone.utc).isoformat(), "source": source, "path": rel, "title": title.strip()[:200] or PurePosixPath(rel).name,
            "kind": vf.kind_of(rel), "preview": moves[0]["as"] + inner, "count": len(asked), "size": sum(_size(one["from"]) for one in moves),
            "files": [{"key": f"{s}:{p}", "modified": file.stat().st_mtime} for s, p, file in asked],
            "moved": [{k: v for k, v in one.items() if k != "from"} for one in moves], "versions": versions}
    done: List[Dict[str, Any]] = []
    left: List[Dict[str, Any]] = []
    if check is not None:
        item["receipt"] = check(asked, moves, versions)
        if temporary and item["receipt"].get("scope") != "temporary":
            raise ValueError("Нет подтверждения сохранности оригиналов")
        for file in item["files"]:
            file["sha256"] = item["receipt"]["proof"][file["key"]]["sha256"]
    try:
        (home / FILES).mkdir(parents=True)
        ch._write_json(home / ITEM, item, lasting=True)
        for version in versions:
            jobs.leave_versions(companion, "owner", version)
            left.append(version)
        for one in moves:
            _carry(one["from"], home / one["as"])
            done.append(one)
        if check is not None:
            verify_receipt(home, item, roots)
        if any(jobs.has_no_file(companion, version) for version in versions):
            raise ValueError("Этот же файл только что прислали в BuildBible ещё раз. Обновите страницу и решите заново")
    except BaseException as exc:
        said = str(exc) if isinstance(exc, ValueError) else f"Не удалось убрать в корзину: {getattr(exc, 'strerror', None) or exc}"
        if stuck := _back([(home / one["as"], one["from"]) for one in reversed(done)]):
            raise ValueError(f"{said}. Обратно не вернулось: {', '.join(stuck[:3])}. Всё это записано в корзине: верните оттуда") from exc
        for version in left:
            jobs.return_versions(companion, "owner", version)
        _forget(home)
        if isinstance(exc, OSError):
            raise ValueError(said) from exc
        raise
    for version in versions:
        _tidy(companion / "assets" / version["asset"])
    if journal is None:
        _journal(companion, "file_binned", item)
    else:
        journal.append(("file_binned", item))
    return _shown(item)


def _back(pairs: Iterable[Tuple[Path, Path]]) -> List[str]:
    """Undo what was moved. One that does not go does not keep the others; their names are the answer."""
    stuck = []
    for now, was in pairs:
        try:
            _carry(now, was)
        except (OSError, ValueError):
            stuck.append(was.name)
    return stuck


def _tidy(folder: Path) -> None:
    """The empty folders of a thing that has gone with its last version."""
    for one in (folder / "revs", folder):
        try:
            one.rmdir()
        except OSError:
            return


def _forget(home: Path) -> None:
    """The entry is over: its record goes first, so that nobody is offered what is not there. What it still holds lies in its
    place too, and is called by another name before that: without a record files of the bin are never deleted."""
    try:
        os.rename(home / FILES, home / BURNING)
    except OSError:
        pass
    _drop(home / ITEM)
    _erase(home)


def verify_receipt(home, item, roots, *, restoring=False):
    """Match the exact set on disk to the receipt. No symlinks, extra descendants or path reuse."""
    proof = item["receipt"]["proof"]
    files = home / FILES
    if (not proof or home.name != item["id"] or vf._linked(home) or vf._linked(files)
            or {p.name for p in files.iterdir()} - {Path(m["as"]).name for m in item["moved"]}):
        raise ValueError("Состав корзины изменился")
    verified = {}
    for move in item["moved"]:
        source = move["source"]
        rel = move["path"]
        if source not in roots or not re.fullmatch(r"files/[0-9]{5}(?:\.[^/\\:]+)?", move["as"]):
            raise ValueError("Не удалось подтвердить путь в корзине")
        original = _place(roots[source], rel)
        kept = home / move["as"]
        if not kept.exists() and restoring:
            kept = original  # a transfer interrupted before this member left
        elif original.exists() and not restoring:
            raise ValueError("На исходном месте уже есть файл")
        if vf._linked(kept):
            raise ValueError("Нельзя перемещать ссылку")
        if move.get("dir"):
            children = [p for p in kept.iterdir() if p.name != "meta.json"]
            if len(children) != 1:
                raise ValueError("Состав ревизии изменился")
            kept = children[0]
            rel += "/" + kept.name
        key = f"{source}:{rel}"
        record = proof.get(key)
        if item["receipt"].get("scope") == "temporary":
            temporary_parts(key)
            if (not record or move.get("dir") or item["versions"] or record.get("role") != "temporary"
                    or not record.get("replacement") or record.get("replacement_sha") != record.get("sha256")):
                raise ValueError("Неполная квитанция рабочей копии")
        if (not record or key in verified or str(roots[source].resolve()) != record["root"]
                or vf._linked(kept) or not kept.is_file() or kept.stat().st_nlink != 1
                or kept.stat().st_mtime_ns != record["mtime_ns"] or calc_file_sha256(kept) != record["sha256"]):
            raise ValueError("Путь или содержимое не совпадает с квитанцией")
        replacement = record.get("replacement")
        if replacement and not restoring:
            root, _, path = replacement.partition(":")
            if root not in roots or calc_file_sha256(vf.resolve(roots[root], path)) != record["replacement_sha"]:
                if record.get("role") == "temporary":
                    raise ValueError("Оригинал рабочей копии изменился")
                raise ValueError("Принятая замена изменилась во время переноса")
        if move.get("dir"):
            meta = kept.parent / "meta.json"
            if (vf._linked(meta) or meta.stat().st_nlink != 1 or calc_file_sha256(meta) != record["meta"]
                    or meta.stat().st_mtime >= datetime.fromisoformat(item["receipt"]["before"]).timestamp()):
                raise ValueError("Описание ревизии изменилось")
        verified[key] = {**record, "file": kept}
    if set(verified) != set(proof):
        raise ValueError("В корзине не все файлы")
    return verified


def _found(companion: Path, entry: Any) -> Tuple[Path, Dict[str, Any]]:
    folder = _home(companion) / (entry if isinstance(entry, str) and ENTRY.fullmatch(entry) else "-")
    if any(vf._linked(p) for p in (_home(companion), folder, folder / ITEM, folder / FILES, folder / BURNING) if os.path.lexists(p)):
        raise ValueError("Ссылка в корзине")
    _READ.pop(str(folder / ITEM), None)
    item = _item(folder)
    if not item or item.get("burned"):
        raise ValueError("В корзине этого уже нет")
    if (folder / BURNING).is_dir() and not (folder / FILES).exists():
        os.rename(folder / BURNING, folder / FILES)            # «for good» was cut short before it was said
    return folder, item


def _place(root: Path, rel: str) -> Path:
    """Where a file goes back to: inside its source, never through a link that has appeared on the way."""
    current = Path(root).resolve(strict=True)
    for part in vf.clean_relative(rel):
        current = current / part
        if os.path.lexists(current) and vf._linked(current):
            raise ValueError("Путь проходит через ссылку: вернуть файл сюда нельзя")
    return current


def restore(companion: Path, roots: Mapping[str, Path], entry: str) -> Dict[str, Any]:
    """Everything of the entry back to its place; refused as a whole when a place is taken. ``missing``: files that are neither in
    the bin nor in their place (an antivirus took one): they do not keep the others here."""
    with _alone(companion):
        return _restore(Path(companion), roots, entry)


def _restore(companion: Path, roots: Mapping[str, Path], entry: str, *, journal=None) -> Dict[str, Any]:
    home, item = _found(companion, entry)
    if item.get("receipt"):
        verify_receipt(home, item, roots, restoring=True)
    back, missing = [], []
    for one in item["moved"]:
        if one["source"] not in roots or not Path(roots[one["source"]]).is_dir():
            raise ValueError("Источник этого файла сейчас не подключён к проекту")
        target, kept = _place(roots[one["source"]], one["path"]), home / one["as"]
        if not os.path.lexists(kept):
            if not os.path.lexists(target):                      # otherwise it never left: the move was cut short
                missing.append(one["path"])
            continue
        if one.get("dir") and target.is_dir() and not any(_inside(target)):
            _erase(target)                                       # an empty folder is no version
        if not os.path.lexists(target):
            back.append((kept, target))
        elif not _same(kept, target):
            raise ValueError(f"То же содержимое уже прислали снова под другим именем: {one['path']}. Эта копия лишняя, её можно удалить навсегда" if one.get("dir") else
                             f"На этом месте уже лежит другой файл: {one['path']}. Уберите его и верните этот ещё раз")
    if missing and len(missing) == len(item["moved"]):
        raise ValueError("Самих файлов в корзине уже нет, осталась только запись. Её можно удалить навсегда")
    done = []
    try:
        for kept, target in back:
            _carry(kept, target)
            done.append((target, kept))
    except BaseException:
        _back(reversed(done))                                    # what stays there is found in its place by the next «Вернуть»
        raise
    for version in item["versions"]:
        jobs.return_versions(companion, "owner", version)
    _forget(home)
    if journal is None:
        _journal(companion, "file_returned", item)
    else:
        journal.append(("file_returned", item))
    return {**{k: item[k] for k in ("id", "source", "path", "title", "count")}, "missing": missing}


def burn(companion: Path, entries: Iterable[str]) -> Dict[str, int]:
    """For good. A line stays of what it was: agents still ask of the file, and a copy of it in work is not shown in its stead.
    While a file of the entry is held by some program nothing of it is deleted, and the entry can still be returned."""
    with _alone(companion):
        return _burn(Path(companion), entries)


def _burn(companion: Path, entries: Iterable[str], *, check=None, journal=None) -> Dict[str, int]:
    freed = burned = 0
    selected = [_found(companion, entry) for entry in dict.fromkeys(entries)]
    if check is not None:
        for home, item in selected:
            check(home, item)
    elif any(item.get("planned") or item.get("receipt") for _, item in selected):
        raise ValueError("Нужна повторная проверка зависимостей перед уничтожением")
    for home, item in selected:
        # A version that never left (the move was cut short) stays, and its thing stands at it again.
        stayed = {PurePosixPath(one["path"]).name for one in item["moved"] if one.get("dir") and not os.path.lexists(home / one["as"])}
        try:
            if (home / FILES).exists():
                _patiently(lambda: os.rename(home / FILES, home / BURNING), item["title"])
            for version in item["versions"]:
                if here := [sha for sha in version["shas"] if sha in stayed]:
                    jobs.return_versions(companion, "owner", {**version, "shas": here})
            said = {**{k: item[k] for k in ("id", "at", "source", "path", "title", "kind", "count", "size", "files")}, "moved": [], "burned": datetime.now(timezone.utc).isoformat()}
            try:
                ch._write_json(home / ITEM, said, lasting=True)
            except OSError as exc:
                if check is not None or exc.errno != errno.ENOSPC:
                    raise
                _erase(home / BURNING)                           # no room even for a line: what he deletes makes it
                ch._write_json(home / ITEM, said, lasting=True)
        except OSError as exc:
            raise ValueError(f"Не удалилось «{item['title']}»: {exc.strerror or exc}") from None
        _erase(home / BURNING)
        if check is not None and (home / BURNING).exists():
            raise ValueError("Часть файлов занята. Не все данные удалось удалить с диска")
        freed, burned = freed + int(item["size"]), burned + 1
        if journal is None:
            _journal(companion, "file_burned", item)
        else:
            journal.append(("file_burned", item))
    if check is None:
        _sweep(companion)
    return {"burned": burned, "freed": freed}
