"""D.4: the places where the owner's projects lie, and how each project looks in the menu.

BuildBible does not know the owner's projects in advance. The owner lists places:
a folder that holds projects, or the folder of one project (seen from its files;
the owner may switch when both readings fit). The overview reads them, shows what
looks like a project and lets the owner pick; it never connects, moves, clones or
writes into a project. A folder that holds several repositories is shown as a
group (one theme, several projects).

The look of a project (picture, emoji, colour) is BuildBible's own data and
lives in the companion (``studio/``), so the product stays clean.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import struct
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from ..storage import studio_settings
from ..storage.safe_io import atomic_write_file_cas, is_inside, read_settled
from .detect import load_detectors
from .observe import SKIP_DIRS as _NEVER_READ, _safe_git_remote

COMPANIONS = "_buildbible"
SKIP_DIRS = _NEVER_READ | {"env"}  # among projects such a folder is a Python environment
# A place is a folder that holds projects, or the folder of one project.
PLACE_KINDS = ("projects", "project")
# Words that make a plain folder a project even without git; program-specific
# files come from the detector data (P.1).
ROOT_FILES = {"agents.md", "claude.md", "tasks.md", "readme.md", "readme.txt"}
STRONG_FILES = {"agents.md", "claude.md", "tasks.md"}
MAX_ICON_BYTES = 1_000_000
ICON_TYPES = (  # magic bytes -> media type; no SVG: it can carry script
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


# --------------------------------------------------------------------------- settings

def places(state_dir: Path) -> List[Dict[str, Any]]:
    """The owner's places in his order, each ``{"path", "as"}``.

    An earlier version kept one ``depot`` folder; it is read as the first folder of
    projects, so the companions under it stay where they are.
    """
    return _places_of(studio_settings.read(state_dir))


def _places_of(settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = settings.get("places")
    if isinstance(raw, list):
        out = []
        for item in raw:
            item = {"path": item} if isinstance(item, str) else item
            if isinstance(item, dict) and isinstance(item.get("path"), str) and item["path"]:
                kind = item.get("as")
                out.append({"path": item["path"], "as": kind if kind in PLACE_KINDS else None})
        return out
    old = settings.get("depot")
    return [{"path": old, "as": "projects"}] if isinstance(old, str) and old else []


def _change_places(state_dir: Path, edit: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]) -> None:
    """``edit`` gives the new list out of the one that is kept now."""
    def change(settings: Dict[str, Any]) -> None:
        entries = edit(_places_of(settings))
        settings.pop("depot", None)  # migrated into ``places``
        settings["places"] = [{"path": e["path"], "as": e["as"]} for e in entries]
    studio_settings.change(state_dir, change)


def _checked_folder(folder: str) -> Path:
    raw = (folder or "").strip()
    if re.fullmatch(r"[A-Za-z]:", raw):
        raw += "\\"
    path = Path(raw).expanduser()
    if not raw or not path.is_absolute():
        raise ValueError(f"Нужен полный путь к папке, например D:/projects, а не «{raw}»")
    path = path.absolute()
    if not path.is_dir():
        raise ValueError(f"Папка не найдена: {path}")
    if not _plain_directory(path):
        raise ValueError("Выберите папку без символических ссылок и junction в пути")
    path = path.resolve()
    if any(p.name == COMPANIONS for p in (path, *path.parents)):
        raise ValueError("Это служебная папка BuildBible, а не место с проектами")
    return path


def _strong(path: Path) -> bool:
    """Surely a project: git, or the owner's own queue or agent instructions.

    Program files (a model, a picture) mark a project too, but an asset folder
    inside a project has them as well, so they do not decide what a place is."""
    if _git_marker(path):
        return True
    try:
        return any(p.name.lower() in STRONG_FILES for p in path.iterdir() if _inside_entry(p, path) and p.is_file())
    except OSError:
        return False


def _kind_of(path: Path, globs: Iterable[Any]) -> str:
    """Git or the project's own queue makes one project; so do project files without projects inside, and so do files
    BuildBible knows nothing about — a book, a family film — when nothing inside of the folder is a project."""
    if _strong(path):
        return "project"
    globs = list(globs)
    if _is_root(path, globs) and not any(_strong(c) for c in _subdirs(path)):
        return "project"
    return "project" if path.name and _files(path, 1) and not _scan(path, globs) else "projects"


def _same(entry: Dict[str, Any], folder: str) -> bool:
    return entry["path"] == folder or _key(Path(entry["path"])) == _key(Path(folder))


def add_place(state_dir: Path, folder: str) -> Dict[str, Any]:
    """Remember one more place; what it is (a folder of projects or a project) is seen from its files."""
    path = _checked_folder(folder)
    entry = {"path": str(path), "as": _kind_of(path, _file_globs())}

    def add(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if any(_same(e, str(path)) for e in entries):
            raise ValueError(f"Это место уже в списке: {path}")
        return entries + [entry]
    _change_places(state_dir, add)
    return entry


def remove_place(state_dir: Path, folder: str) -> None:
    """Forget a place. Projects connected from it stay connected: they live in the database."""
    def leave(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        left = [e for e in entries if not _same(e, folder)]
        if len(left) == len(entries):
            raise ValueError("Такого места нет в списке")
        return left
    _change_places(state_dir, leave)


def set_place_kind(state_dir: Path, folder: str, kind: str) -> None:
    """The owner's word on what a place is, when its files allow both readings."""
    if kind not in PLACE_KINDS:
        raise ValueError("Место — это папка с проектами (projects) или один проект (project)")

    def call(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        entry = next((e for e in entries if _same(e, folder)), None)
        if entry is None:
            raise ValueError("Такого места нет в списке")
        entry["as"] = kind
        return entries
    _change_places(state_dir, call)


def _kinds(entries: List[Dict[str, Any]], globs: Optional[List[Any]] = None) -> List[str]:
    if globs is None and any(e["as"] is None for e in entries):
        globs = _file_globs()
    return [e["as"] or _kind_of(Path(e["path"]), globs or []) for e in entries]


def _folders(state_dir: Path) -> List[Path]:
    """Places that hold projects, in the owner's order."""
    entries = places(state_dir)
    return [Path(e["path"]) for e, kind in zip(entries, _kinds(entries)) if kind == "projects"]


def get_depot(state_dir: Path) -> Optional[Path]:
    """The first folder of projects: the wizard makes a new project there."""
    folders = _folders(state_dir)
    return folders[0] if folders else None


def set_depot(state_dir: Path, folder: Optional[str]) -> Optional[Path]:
    """The earlier one-folder API: set, or with ``None`` forget, the first folder of projects."""
    path = _checked_folder(folder) if folder else None
    first = lambda items: next((i for i, k in enumerate(_kinds(items)) if k == "projects"), None)  # noqa: E731

    def put(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        at = first(entries)
        if path is None:
            return [e for i, e in enumerate(entries) if i != at]
        if at is not None and _same(entries[at], str(path)):
            entries[at]["as"] = "projects"
            return entries
        rest = [e for e in entries if not _same(e, str(path))]
        at = first(rest)
        entry = {"path": str(path), "as": "projects"}
        if at is None:
            rest.insert(0, entry)
        else:
            rest[at] = entry
        return rest
    _change_places(state_dir, put)
    return path


# --------------------------------------------------------------------------- overview

def _linked(path: Path) -> bool:
    # Python 3.10 has no Path.is_junction; reparse attributes cover Windows junctions too.
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _plain_directory(path: Path) -> bool:
    """A real directory whose spelling contains no symlink or junction component."""
    path = Path(path).absolute()
    try:
        return not any(_linked(p) for p in (path, *path.parents)) and path.is_dir()
    except (OSError, RuntimeError, ValueError):
        return False


def _inside_entry(path: Path, root: Path) -> bool:
    """A direct scan entry may neither be a link nor resolve outside its scan root."""
    try:
        return not _linked(path) and is_inside(path.resolve(strict=True), root.resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return False


def _git_marker(path: Path) -> bool:
    return _inside_entry(path / ".git", path)


def _skipped(path: Path) -> bool:
    return path.name.startswith(".") or path.name == COMPANIONS or path.name in SKIP_DIRS


def _subdirs(path: Path) -> List[Path]:
    try:
        if not _plain_directory(path):
            return []
        return sorted((p for p in path.iterdir() if not _skipped(p) and _inside_entry(p, path)
                       and p.is_dir()), key=lambda p: p.name.lower())
    except OSError:
        return []


def _files(path: Path, enough: int) -> int:
    """How many files a person sees in the folder, counted up to ``enough``; a shortcut leads elsewhere and is not one."""
    count = 0
    try:
        with os.scandir(path) as it:
            for entry in it:
                if not _hidden(entry) and not entry.name.lower().endswith(".lnk") and entry.is_file(follow_symlinks=False):
                    count += 1
                    if count >= enough:
                        break
    except OSError:
        pass
    return count


def _filled(path: Path) -> bool:
    return bool(_files(path, 1) or _subdirs(path))


def _file_globs() -> List[Any]:
    return [s["glob"] for d in load_detectors() for s in d["signals"] if s["kind"] == "file"]


_ONE_PATTERN: Dict[Tuple[str, ...], Any] = {}


def _one_pattern(globs: Iterable[Any]) -> Any:
    """The file globs of the detectors as one expression (each is case-insensitive and anchored)."""
    key = tuple(g.pattern for g in globs)
    if key not in _ONE_PATTERN:
        _ONE_PATTERN[key] = re.compile("|".join(f"(?:{p})" for p in key) or r"(?!)", re.IGNORECASE)
    return _ONE_PATTERN[key]


def _is_root(path: Path, globs: Iterable[Any]) -> bool:
    if _git_marker(path):
        return True
    pattern = _one_pattern(globs)
    try:
        # The name first: the link and boundary check costs a resolve() per file, and a
        # folder of thousands of files made the picker wait seconds on a drive root.
        with os.scandir(path) as it:
            names = [e.name for e in it if e.name.lower() in ROOT_FILES or pattern.match(e.name)]
        return any(_inside_entry(path / n, path) and (path / n).is_file() for n in names)
    except OSError:
        return False


def _origin(path: Path) -> Optional[str]:
    """The ``origin`` remote read from ``.git/config`` (no git process, no credentials)."""
    config = path / ".git" / "config"
    try:
        if not _plain_directory(path) or not all(_inside_entry(p, path) for p in (config.parent, config)):
            return None
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    section = re.search(r'\[remote "origin"\](.*?)(?=^\[|\Z)', text, re.S | re.M)
    url = re.search(r"^\s*url\s*=\s*(\S+)", section.group(1), re.M) if section else None
    return _safe_git_remote(url.group(1)) if url else None


def _key(path: Path) -> str:
    return str(Path(path).resolve()).lower()


def default_companion(state_dir: Path, product: Path, folders: Optional[List[Path]] = None) -> Optional[Path]:
    """``<folder of projects>/_buildbible/[<group>/]<name>``; ``None`` without such a folder.

    The first folder of projects that holds the product keeps its companion, so a
    companion sits next to its project, on the same disk. A project from elsewhere
    keeps it in the first folder of projects, as with the single depot before.
    """
    folders = _folders(state_dir) if folders is None else folders
    product = Path(product).resolve()
    for home in folders:
        try:
            rel = product.relative_to(Path(home).resolve())
        except ValueError:
            continue
        if rel.parts:
            return Path(home) / COMPANIONS / rel
    return Path(folders[0]) / COMPANIONS / product.name if folders else None


def companion_for(state_dir: Path, product: Path, folders: Optional[List[Path]] = None) -> Path:
    """The default companion; beside the project when there is no folder of projects at all."""
    product = Path(product)
    return default_companion(state_dir, product, folders) or product.parent / f"{product.name}-buildbible"


def group_of(state_dir: Path, product: Optional[str], folders: Optional[List[Path]] = None) -> Optional[str]:
    """The folder inside a folder of projects that holds several projects, if the product sits in one."""
    if not product:
        return None
    folders = _folders(state_dir) if folders is None else folders
    for home in folders:
        try:
            rel = Path(product).resolve().relative_to(Path(home).resolve())
        except ValueError:
            continue
        return rel.parts[0] if len(rel.parts) > 1 else None
    return None


def _scan(folder: Path, globs: List[Any]) -> List[tuple]:
    """``(path, group, name, shortcut)`` for each project a folder of projects holds."""
    out: List[tuple] = []
    for child in _subdirs(folder):
        if _git_marker(child):
            out.append((child, None, None, False))
            continue
        inner = [p for p in _subdirs(child) if _is_root(p, globs)]
        if any(_git_marker(p) for p in inner) or (inner and not _is_root(child, globs)):
            # a folder of several projects: one theme; its projects need not all use git
            out.extend((p, child.name, None, False) for p in inner)
        elif _is_root(child, globs):
            out.append((child, None, None, False))
    # A Windows shortcut in the folder that leads to a project elsewhere counts as one.
    seen = {_key(p) for p, *_ in out}
    for link, target in _shortcuts(folder):
        if _key(target) not in seen and _is_root(target, globs):
            seen.add(_key(target))
            out.append((target, None, link.stem, True))
    return out


def places_overview(state_dir: Path, connected: Dict[str, str]) -> Dict[str, Any]:
    """What every place holds. ``connected`` maps product paths to project ids.

    Read-only: nothing is connected, moved or written here. A project reachable
    from two places is shown once, under the first of them. ``plain``: folders of a
    place where BuildBible knows no file; whether they are projects, the owner says.
    """
    entries = places(state_dir)
    known = {_key(p): pid for p, pid in connected.items() if p}
    globs = _file_globs()
    kinds = _kinds(entries, globs)
    folders = [Path(e["path"]) for e, k in zip(entries, kinds) if k == "projects"]
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for entry, kind in zip(entries, kinds):
        path = Path(entry["path"])
        place: Dict[str, Any] = {"path": entry["path"], "name": path.name or entry["path"], "kind": kind,
                                 "missing": False, "both": False, "found": [], "plain": []}
        out.append(place)
        if not _plain_directory(path):
            place["missing"] = True
            continue
        inner = _scan(path, globs)
        met = {_key(p) for p, *_ in inner}
        inside = {name for _, name, *_ in inner}
        other = [p for p in _subdirs(path) if p.name not in inside and _key(p) not in met]
        inner += [(p, None, None, False) for p in other if _key(p) in known]  # a project just begun has no files yet
        own_git = _git_marker(path)
        # Both readings fit (a repository of repositories, a readme beside projects):
        # the Studio lets the owner switch what this place is.
        rooted = own_git or _is_root(path, globs)
        other = [p for p in other if _key(p) not in known and not _hidden(p) and _filled(p)]
        place["both"] = any(_strong(p) for p, *_ in inner) if rooted else bool(other and not inner)
        listed = [(path, None, None, False)] if kind == "project" else inner
        for where, rows in (("found", listed), ("plain", [] if kind == "project" else [(p, None, None, False) for p in other])):
            for p, group, name, shortcut in rows:
                key = _key(p)
                if key in seen:
                    continue
                seen.add(key)
                place[where].append({
                    "name": name or p.name, "path": str(p), "group": group, "place": entry["path"],
                    "git": _git_marker(p), "origin": _origin(p), "connected": known.get(key),
                    "shortcut": shortcut, "companion": str(companion_for(state_dir, p, folders))})
        # Loose projects first, then each group in one run: the Studio draws a group
        # header where the group changes, so a loose project never lands under one.
        place["found"].sort(key=lambda f: (f["group"] is not None, (f["group"] or "").lower(), f["name"].lower()))
    return {"places": out, "depot": str(folders[0]) if folders else None}


def overview(state_dir: Path, connected: Dict[str, str]) -> Dict[str, Any]:
    """The earlier one-folder shape: the first folder of projects and all that was found."""
    data = places_overview(state_dir, connected)
    if not data["places"]:
        return {"depot": None, "found": []}
    result: Dict[str, Any] = {"depot": data["depot"], "found": [f for p in data["places"] for f in p["found"]]}
    first = next((p for p in data["places"] if p["path"] == data["depot"]), None)
    if first is not None and first["missing"]:
        result["missing"] = True
    return result


# --------------------------------------------------------------------------- shortcuts

LNK_CLSID = bytes.fromhex("0114020000000000c000000000000046")
MAX_LNK_BYTES = 1 << 20


def _cstr(data: bytes, start: int, wide: bool) -> str:
    """A NUL-terminated string at ``start``; an empty string when out of range."""
    if not 0 < start < len(data):
        return ""
    if wide:
        end = start
        while end + 1 < len(data) and data[end:end + 2] != b"\0\0":
            end += 2
        return data[start:end].decode("utf-16-le")
    end = data.find(b"\0", start)
    raw = data[start:end if end >= 0 else len(data)]
    for codec in (("mbcs", "cp1251") if sys.platform == "win32" else ("cp1251",)):
        try:
            return raw.decode(codec)
        except (LookupError, UnicodeDecodeError):
            continue
    return ""


def lnk_target(data: bytes) -> Optional[str]:
    """The local path a Windows ``.lnk`` file points to, or ``None``.

    A small reader of the Shell Link format (MS-SHLLINK): the 0x4C header, the
    flags, the skipped ID list and the LinkInfo local base path. No COM, no
    process; anything unexpected yields ``None``.
    """
    try:
        if len(data) < 0x4C or struct.unpack_from("<I", data, 0)[0] != 0x4C or data[4:20] != LNK_CLSID:
            return None
        flags = struct.unpack_from("<I", data, 0x14)[0]
        pos = 0x4C
        if flags & 0x1:  # HasLinkTargetIDList: skipped, the path comes from LinkInfo
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        if not flags & 0x2:  # HasLinkInfo
            return None
        size, header, info_flags, _volume, base, _network, suffix = struct.unpack_from("<7I", data, pos)
        info = data[pos:pos + size]
        if len(info) < size or header < 0x1C or not info_flags & 0x1:  # VolumeIDAndLocalBasePath
            return None
        path = ""
        if header >= 0x24:
            base_w, suffix_w = struct.unpack_from("<2I", info, 0x1C)
            if base_w:
                path = _cstr(info, base_w, True) + _cstr(info, suffix_w, True)
        if not path:
            path = _cstr(info, base, False) + _cstr(info, suffix, False)
        return path or None
    except (struct.error, UnicodeDecodeError, ValueError):
        return None


def _shortcut_dir(link: Path) -> Optional[Path]:
    """The folder a ``.lnk`` file leads to; ``None`` for files, broken or foreign links."""
    try:
        if not _inside_entry(link, link.parent) or link.stat().st_size > MAX_LNK_BYTES:
            return None
        target = lnk_target(link.read_bytes())
    except OSError:
        return None
    if not target:
        return None
    path = Path(target)
    try:
        # An explicit shortcut may name a folder outside the depot, but not a path
        # redirected again by filesystem links. Keep its real path for adoption.
        return path if path.is_absolute() and _plain_directory(path) else None
    except OSError:
        return None


def _shortcuts(folder: Path) -> List[Any]:
    """``(link, target folder)`` for every ``.lnk`` in ``folder`` that leads to a folder."""
    try:
        links = sorted((p for p in folder.iterdir() if p.suffix.lower() == ".lnk"
                        and _inside_entry(p, folder) and p.is_file()),
                       key=lambda p: p.name.lower())
    except OSError:
        return []
    return [(link, target) for link in links for target in [_shortcut_dir(link)] if target is not None]


# --------------------------------------------------------------------------- folder picker

MAX_ENTRIES = 1000
HIDDEN_NAMES = {"system volume information", COMPANIONS.lower()}
FILE_ATTRIBUTE_HIDDEN = 0x2


def roots() -> List[str]:
    """Drives on Windows; the filesystem root and the home folder elsewhere."""
    if sys.platform == "win32":
        try:
            import ctypes
            mask = ctypes.windll.kernel32.GetLogicalDrives()  # one bit per drive letter; no disk is touched
        except (AttributeError, OSError):
            mask = 0
        return [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]
    home = str(Path.home())
    return ["/"] + ([home] if home != "/" else [])


def _hidden(entry: "os.DirEntry[str] | Path") -> bool:
    name = entry.name
    if name.startswith((".", "$")) or name.lower() in HIDDEN_NAMES:
        return True
    try:
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attrs & FILE_ATTRIBUTE_HIDDEN)


def _folder_info(name: str, path: Path, globs: Iterable[Any], shortcut: bool = False) -> Dict[str, Any]:
    return {"name": name, "path": str(path), "git": _git_marker(path),
            "project": _is_root(path, globs), "shortcut": shortcut}


def browse(path: Optional[str] = None) -> Dict[str, Any]:
    """Read-only folder listing for the Studio's folder picker.

    Without a path: the drives. With a path: its subfolders, and shortcuts that
    lead to folders, marked git / project. Nothing is written, created or run.
    """
    drives = roots()
    raw = (path or "").strip()
    if not raw:
        return {"path": None, "parent": None, "roots": drives, "truncated": False,
                "folders": [{"name": d.rstrip("\\/") or d, "path": d, "git": False, "project": False,
                             "shortcut": False} for d in drives]}
    if re.fullmatch(r"[A-Za-z]:", raw):
        raw += "\\"  # "D:" alone would mean the current folder of drive D
    folder = Path(raw).expanduser()
    if not folder.is_absolute():
        raise ValueError(f"Нужен полный путь к папке, например D:/projects/my-app, а не «{raw}»")
    folder = folder.absolute()
    try:
        if not folder.is_dir():
            raise ValueError(f"Папка не найдена: {folder}")
        if not _plain_directory(folder):
            raise ValueError("Выберите папку без символических ссылок и junction в пути")
        folder = folder.resolve()
        with os.scandir(folder) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except PermissionError:
        raise ValueError(f"Нет доступа к папке: {folder}") from None
    except OSError as exc:
        raise ValueError(f"Папку не удалось прочитать: {folder}") from exc
    globs = _file_globs()
    folders: List[Dict[str, Any]] = []
    truncated = False
    for entry in entries:
        if _hidden(entry):
            continue
        try:
            if not _inside_entry(Path(entry.path), folder):
                continue
            if entry.is_dir(follow_symlinks=False):
                info = _folder_info(entry.name, Path(entry.path), globs)
            elif entry.name.lower().endswith(".lnk") and entry.is_file(follow_symlinks=False):
                target = _shortcut_dir(Path(entry.path))
                if target is None:
                    continue
                info = _folder_info(entry.name[:-4], target, globs, shortcut=True)
            else:
                continue
        except OSError:
            continue
        if len(folders) >= MAX_ENTRIES:
            truncated = True
            break
        folders.append(info)
    parent = folder.parent
    return {"path": str(folder), "parent": None if parent == folder else str(parent),
            "roots": drives, "folders": folders, "files": _files(folder, MAX_ENTRIES), "truncated": truncated}


# --------------------------------------------------------------------------- appearance

def _look_path(companion: Path) -> Path:
    return Path(companion) / "studio" / "appearance.json"


def appearance(companion: Path) -> Dict[str, Any]:
    try:
        data = json.loads((read_settled(_look_path(companion)) or b"{}").decode("utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {"emoji": data.get("emoji"), "color": data.get("color"), "icon": data.get("icon")}


def _save_look(companion: Path, look: Dict[str, Any]) -> Dict[str, Any]:
    atomic_write_file_cas(_look_path(companion), json.dumps(look, ensure_ascii=False, indent=2))
    return appearance(companion)


def set_look(companion: Path, emoji: Optional[str], color: Optional[str]) -> Dict[str, Any]:
    emoji = (emoji or "").strip() or None
    if emoji is not None and (len(emoji) > 8 or any(c.isalnum() for c in emoji)):
        raise ValueError("Значок — один-два эмодзи, не текст")
    if color is not None and color != "" and not COLOR.match(color):
        raise ValueError("Цвет — в виде #rrggbb")
    look = appearance(companion)
    look.update({"emoji": emoji, "color": color or None})
    return _save_look(companion, look)


def _media_type(data: bytes) -> Optional[str]:
    for magic, media in ICON_TYPES:
        if data.startswith(magic):
            return media
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def save_icon(companion: Path, data: bytes) -> Dict[str, Any]:
    if not data:
        raise ValueError("Пустой файл")
    if len(data) > MAX_ICON_BYTES:
        raise ValueError("Картинка больше 1 МБ")
    media = _media_type(data)
    if media is None:
        raise ValueError("Нужна картинка PNG, JPEG, WebP или GIF")
    atomic_write_file_cas(Path(companion) / "studio" / "icon", data)
    look = appearance(companion)
    look["icon"] = {"type": media, "sha": hashlib.sha256(data).hexdigest()[:16]}
    return _save_look(companion, look)


def remove_icon(companion: Path) -> Dict[str, Any]:
    (Path(companion) / "studio" / "icon").unlink(missing_ok=True)
    look = appearance(companion)
    look["icon"] = None
    return _save_look(companion, look)


def icon(companion: Path) -> Optional[tuple]:
    look = appearance(companion).get("icon")
    path = Path(companion) / "studio" / "icon"
    if not look or not path.is_file():
        return None
    return path.read_bytes(), look["type"]


# ---- Picture suggestions: icons and logos the project already has ------------------------------
ICON_WORDS = re.compile(r"(icon|logo|favicon|avatar|emblem|badge|splash|cover)", re.IGNORECASE)
ICON_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp")
ICON_MAX_DEPTH = 5
ICON_MAX_FILE = 20 * 1024 * 1024


def icon_candidates(product: Path, limit: int = 12) -> List[Dict[str, Any]]:
    """Pictures inside the product whose names say icon, logo and the like. Read-only walk.

    Shallow files come first: the project's own logo usually lies near the root, while deep
    folders hold the icons of libraries and assets.
    """
    product = Path(product)
    if not product.is_dir():
        return []
    found: List[tuple] = []
    for top, dirs, files in os.walk(product):
        rel_top = Path(top).relative_to(product)
        depth = len(rel_top.parts)
        dirs[:] = [] if depth >= ICON_MAX_DEPTH else sorted(
            d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and not os.path.islink(os.path.join(top, d)))
        for name in files:
            if not name.lower().endswith(ICON_EXTS):
                continue
            if not (ICON_WORDS.search(name) or ICON_WORDS.search(rel_top.name or "")):
                continue
            path = Path(top) / name
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if not size or size > ICON_MAX_FILE:
                continue
            rel = (rel_top / name).as_posix()
            found.append((depth, 0 if ICON_WORDS.search(name) else 1, len(rel), rel, size))
        if len(found) > limit * 20:
            break
    found.sort()
    return [{"path": rel, "size": size} for _, _, _, rel, size in found[:limit]]
