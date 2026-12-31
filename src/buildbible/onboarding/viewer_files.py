"""Files of a connected project for the Studio viewer (U1.4): find, list, describe. Read only.

Two roots: the product (the owner's project, never written) and the companion (job outputs,
snapshots, assets). A path is relative to its root; it may not climb out, may not pass through
a symbolic link or junction, and may not enter ``.git``. Numbers of a file come from here so
the viewer and a job receipt quote the same function.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import struct
import threading
from collections import OrderedDict
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from ..storage.safe_io import is_inside, plain_path
from .inspect_gltf import GltfError, image_size, inspect_gltf

ROOTS = ("product", "companion")
MAX_SERVE_BYTES = 2 * 1024 * 1024 * 1024   # the file route streams; this only refuses absurd files
MAX_TEXT_BYTES = 1024 * 1024               # text is shown whole only up to this size
MAX_OBJ_BYTES = 512 * 1024 * 1024
MAX_HASH_BYTES = 2 * 1024 * 1024 * 1024
MAX_ENTRIES = 1000
HIDDEN = (".git",)

KINDS = {
    "model": (".glb", ".gltf", ".fbx", ".obj"),
    "image": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico"),
    "audio": (".wav", ".mp3", ".ogg", ".oga", ".flac", ".m4a", ".opus"),
    "video": (".mp4", ".webm", ".m4v", ".mov"),
    "text": (".txt", ".md", ".json", ".jsonl", ".csv", ".log", ".yml", ".yaml", ".toml", ".ini", ".cfg",
             ".py", ".js", ".ts", ".cs", ".gd", ".lua", ".shader", ".glsl", ".hlsl", ".usda", ".mtl"),
}
# Types the browser may render. Anything else, including SVG and HTML (they can carry script),
# is served as opaque bytes.
MEDIA_TYPES = {
    ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".fbx": "application/octet-stream",
    ".obj": "text/plain; charset=utf-8", ".bin": "application/octet-stream",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".gif": "image/gif", ".bmp": "image/bmp", ".ico": "image/x-icon", ".ktx2": "image/ktx2",
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".oga": "audio/ogg", ".flac": "audio/flac",
    ".m4a": "audio/mp4", ".opus": "audio/ogg",
    ".mp4": "video/mp4", ".webm": "video/webm", ".m4v": "video/mp4", ".mov": "video/quicktime",
}


def kind_of(name: str) -> str:
    ext = PurePosixPath(name.lower()).suffix
    return next((k for k, exts in KINDS.items() if ext in exts), "other")


def media_type(name: str) -> str:
    ext = PurePosixPath(name.lower()).suffix
    if ext in MEDIA_TYPES:
        return MEDIA_TYPES[ext]
    return "text/plain; charset=utf-8" if kind_of(name) == "text" else "application/octet-stream"


# ---- paths ----------------------------------------------------------------------------------

_ANOTHER_NAME = 0x20000000   # this bit of a Windows reparse tag: the entry stands for another place


def _leads_away(info) -> bool:
    """A symbolic link or a junction, by the entry's own attributes. A file kept in a cloud or packed by the disk has a reparse tag too,
    but it is the file itself."""
    if stat.S_ISLNK(info.st_mode):
        return True
    if not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        return False
    tag = getattr(info, "st_reparse_tag", 0)
    return not tag or bool(tag & _ANOTHER_NAME)


def _linked(path: Path) -> bool:
    return _leads_away(path.lstat())


def file_in(folder: Path, name: str) -> Optional[Path]:
    """A plain file (no link) of a folder ``resolve`` has already checked: many files of one folder cost one check."""
    path = folder / name
    try:
        info = path.lstat()
    except (OSError, ValueError):
        return None
    linked = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return path if stat.S_ISREG(info.st_mode) and not linked else None


def clean_relative(rel: str) -> List[str]:
    """Parts of a relative path, or ValueError: no absolute path, drive, climbing or ``.git``."""
    rel = (rel or "").replace("\\", "/").strip()
    if rel in ("", ".", "/"):
        return []
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or "\0" in rel:
        raise ValueError("Путь должен быть относительным, внутри папки")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError("Путь не может выходить из папки")
    if any(p.lower() in HIDDEN for p in parts):
        raise ValueError("Служебная папка не показывается")
    return parts


def resolve(root: Path, rel: str, want: str = "file") -> Path:
    """The checked path of ``rel`` inside ``root``. ``want``: "file", "dir" or "any".
    ValueError when it escapes, passes a link, or is not there."""
    parts = clean_relative(rel)
    if os.name == "nt" and any(":" in p for p in parts):
        raise ValueError("В имени файла не бывает двоеточия")    # there «.git::$INDEX_ALLOCATION» is another name of the same folder
    try:
        base = Path(root).resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("Папка проекта недоступна") from None
    current = base
    try:
        for part in parts:
            current = current / part
            if _linked(current):
                raise ValueError("Путь проходит через ссылку: такие файлы не открываются")
        target = current.resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError):
        raise ValueError("Файла нет") from None
    except OSError as exc:
        raise ValueError(f"Файл недоступен: {exc.strerror or exc}") from None
    if not is_inside(target, base):
        raise ValueError("Путь выходит из папки")
    if any(p.lower() in HIDDEN for p in plain_path(target).relative_to(plain_path(base)).parts):   # opened by another name: «.git.», «GIT~1»
        raise ValueError("Служебная папка не показывается")
    if want == "file" and not target.is_file():
        raise ValueError("Это не файл")
    if want == "dir" and not target.is_dir():
        raise ValueError("Это не папка")
    return target


# A colour is often baked under a name that says nothing of the thing and gets its own name later, when the model is written already.
_NAMELESS = {"painted", "paint", "baked", "bake", "texture", "tex", "image", "img", "material", "untitled"}


def picture_beside(root: Path, model: str, asked: str) -> Optional[str]:
    """The picture ``model`` means by ``asked``, a file that is not there: the one map of that kind called after the model, in its
    folder or in a folder of textures inside it. None when the name speaks of another material: a wrong picture is worse than none."""
    from .file_names import map_named, words

    want = map_named(PurePosixPath(asked).stem)
    if kind_of(asked) != "image" or kind_of(model) != "model" or want.role in ("mask", "packed"):
        return None
    own = "_".join(words(PurePosixPath(model).stem))
    if want.base not in ("", own) and not set(want.base.split("_")) <= _NAMELESS:
        return None
    role, home = want.role or "basecolor", PurePosixPath(model).parent
    for inner in ("", "textures", "maps"):
        folder = str(home / inner) if inner else str(home)
        try:
            near = resolve(root, "" if folder == "." else folder, "any")
            names = sorted(e.name for e in os.scandir(near) if kind_of(e.name) == "image" and e.is_file()) if near.is_dir() else []
        except (OSError, ValueError):
            continue
        found = [name for name in names for named in [map_named(PurePosixPath(name).stem)] if named.base == own and named.role == role]
        if len(found) == 1:
            return found[0] if folder == "." else f"{folder}/{found[0]}"
    return None


# Folders that hold no work of the owner: caches and installed packages. A search for files of a kind skips them. A «library» or an «obj»
# is one of them only beside the marks of a program's project: elsewhere it holds the owner's own models and pictures.
SEARCH_SKIP = frozenset({"node_modules", "__pycache__", "venv", "temp", "logs", "site-packages"})
BUILT = {"library": ({"assets", "projectsettings"}, ()), "obj": ({"assets", "projectsettings", "bin"}, (".csproj", ".vcxproj", ".sln"))}
SEARCH_LIMIT = 2000      # files returned, the newest
SEARCH_SECONDS = 4.0     # a huge project answers with what was found in this time and says so


def entry_linked(entry) -> bool:
    """A directory entry that is a symbolic link or a junction. Uses what the directory listing already holds (on
    Windows the listing carries the attributes): a separate lstat per file made a search of a few thousand files take
    seconds, and under load the search stopped at its time limit with a part of the files."""
    return entry.is_symlink() or _leads_away(entry.stat(follow_symlinks=False))


def _clean_prefixes(prefixes) -> List[str]:
    """Folder paths relative to a root, cleaned like any path here (no climbing, no drive, no ``.git``)."""
    out: List[str] = []
    for raw in prefixes or ():
        parts = clean_relative(str(raw))
        if parts and "/".join(parts) not in out:
            out.append("/".join(parts))
    return out


def find_kind(root: Path, kind: str, limit: int = SEARCH_LIMIT, seconds: float = SEARCH_SECONDS,
              under=(), skip=()) -> Dict[str, Any]:
    """Every file of one kind (``model``, ``image`` …) under ``root``, newest first: the catalogue a tool shows."""
    found = find_files(root, (kind,), limit, seconds, under, skip)
    return {**found, "files": [{k: v for k, v in row.items() if k != "kind"} for row in found["files"]]}


def find_files(root: Path, kinds, limit: int, seconds: float, under=(), skip=(), more=()) -> Dict[str, Any]:
    """Every file of these kinds under ``root``, newest first, with its ``kind``; ``truncated``: there are more than ``limit``
    (these are the newest of them) or the walk stopped after ``seconds``, ``unread``: how many folders could not be read. ``under``: only these folders of the root are walked (empty: the whole root; a folder that is
    not there is passed over). ``skip``: folders of the root that are not entered. ``more``: other endings that are wanted too (the
    scenes of an editor among the models); their ``kind`` is "other". Paths stay relative to the root.
    Read only; links, hidden folders and caches are not entered."""
    import os
    import time
    for kind in kinds:
        if kind not in KINDS:
            raise ValueError(f"Unknown kind: {kind}")
    wanted = {**{ext: "other" for ext in more}, **{ext: kind for kind in kinds for ext in KINDS[kind]}}
    root = Path(root)
    fold = str.lower if os.name == "nt" else str   # names compare as the file system compares them
    skipped = {fold(p) for p in _clean_prefixes(skip)}
    found: List[Dict[str, Any]] = []
    seen = set()
    truncated, unread = False, 0
    deadline = time.monotonic() + seconds
    stack: List[Tuple[Path, str]] = []
    for rel in _clean_prefixes(under) or [""]:
        if not rel:
            stack.append((root, ""))
            continue
        low = fold(rel)
        if low in skipped or any(low.startswith(s + "/") for s in skipped):
            continue
        try:
            stack.append((resolve(root, rel, "dir"), rel))
        except ValueError:
            continue
    while stack and not truncated:
        folder, rel_folder = stack.pop()
        try:
            with os.scandir(folder) as listed:
                entries = list(listed)
                beside = {e.name.lower() for e in entries}
                built = {n for n, (marks, ends) in BUILT.items() if n in beside and (marks & beside or ends and any(b.endswith(ends) for b in beside))}
                for entry in entries:
                    name = entry.name
                    small = name.lower()
                    if name.startswith(".") or small in SEARCH_SKIP or small in HIDDEN or small in built:
                        continue
                    rel = f"{rel_folder}/{name}" if rel_folder else name
                    try:
                        if entry_linked(entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            low = fold(rel)
                            if low not in skipped and not any(low.startswith(s + "/") for s in skipped):
                                stack.append((Path(entry.path), rel))
                        elif (kind := wanted.get(os.path.splitext(small)[1])) and entry.is_file(follow_symlinks=False) and fold(rel) not in seen:
                            seen.add(fold(rel))
                            info = entry.stat(follow_symlinks=False)
                            found.append({"path": rel, "name": name, "size": info.st_size, "modified": info.st_mtime, "kind": kind})
                    except OSError:
                        continue
                    if time.monotonic() > deadline:
                        truncated = True
                        break
        except OSError:
            unread += 1
    found.sort(key=lambda item: item["modified"], reverse=True)
    return {"files": found[:limit], "truncated": truncated or len(found) > limit, "unread": unread}


def list_dir(root: Path, rel: str) -> Dict[str, Any]:
    folder = resolve(root, rel, "dir")
    parts = clean_relative(rel)
    entries: List[Dict[str, Any]] = []
    truncated = False
    try:
        children = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        raise ValueError(f"Папка не читается: {exc.strerror or exc}") from None
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if _linked(child):
                continue
            info = child.stat()
        except OSError:
            continue
        is_dir = stat.S_ISDIR(info.st_mode)
        if not is_dir and not stat.S_ISREG(info.st_mode):
            continue
        if len(entries) >= MAX_ENTRIES:
            truncated = True
            break
        entries.append({"name": child.name, "path": "/".join(parts + [child.name]),
                        "type": "dir" if is_dir else "file",
                        "kind": "dir" if is_dir else kind_of(child.name),
                        "size": None if is_dir else info.st_size})
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
    return {"path": "/".join(parts), "parent": "/".join(parts[:-1]) if parts else None,
            "entries": entries, "truncated": truncated}


# ---- numbers --------------------------------------------------------------------------------

def _sha256(path: Path) -> Optional[str]:
    if path.stat().st_size > MAX_HASH_BYTES:
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_obj(path: Path) -> Dict[str, Any]:
    """Vertices, faces and triangles (a polygon of n corners is n-2 triangles) and the box of an OBJ.
    OBJ carries no unit: the box is in the file's own units."""
    if path.stat().st_size > MAX_OBJ_BYTES:
        raise ValueError("Файл OBJ слишком большой для подсчёта")
    vertices = faces = triangles = normals = uvs = 0
    objects = set()
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    with open(path, "rb") as f:
        for raw in f:
            if raw.startswith(b"v "):
                bits = raw.split()
                try:
                    xyz = [float(bits[1]), float(bits[2]), float(bits[3])]
                except (IndexError, ValueError):
                    continue
                vertices += 1
                for k in range(3):
                    lo[k] = min(lo[k], xyz[k])
                    hi[k] = max(hi[k], xyz[k])
            elif raw.startswith(b"f "):
                corners = len(raw.split()) - 1
                if corners >= 3:
                    faces += 1
                    triangles += corners - 2
            elif raw.startswith(b"vn "):
                normals += 1
            elif raw.startswith(b"vt "):
                uvs += 1
            elif raw.startswith((b"o ", b"g ")):
                objects.add(raw[2:].strip())
    bounds = None
    if vertices:
        bounds = {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi],
                  "size": [round(hi[k] - lo[k], 4) for k in range(3)], "unit": "units"}
    return {"format": "obj", "vertices": vertices, "faces": faces, "triangles": triangles, "normals": normals,
            "uvs": uvs, "objects": len(objects), "bounds": bounds,
            "notes": ["в OBJ нет единиц измерения: габарит в единицах файла"]}


def inspect_wav(path: Path) -> Dict[str, Any]:
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            raise ValueError("Это не WAV")
        fmt = None
        data_bytes = None
        while True:
            chunk = f.read(8)
            if len(chunk) < 8:
                break
            cid, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
            if cid == b"fmt ":
                body = f.read(size)
                if len(body) >= 16:
                    fmt = struct.unpack("<HHIIHH", body[:16])
                f.seek(size % 2, 1)
            elif cid == b"data":
                data_bytes = size
                break
            else:
                f.seek(size + size % 2, 1)
    if fmt is None:
        raise ValueError("В WAV нет описания формата")
    _, channels, rate, byte_rate, _, bits = fmt
    duration = round(data_bytes / byte_rate, 3) if data_bytes is not None and byte_rate else None
    return {"format": "wav", "channels": channels, "sample_rate": rate, "bits": bits, "duration_s": duration}


_cache: "OrderedDict[Tuple[str, int, int], Dict[str, Any]]" = OrderedDict()
_cache_lock = threading.Lock()
CACHE_SIZE = 64
SMALL_KEPT = 6000            # small copies of pictures kept on the disk, 10-40 KB each; the oldest go first
SMALL_AT_ONCE = 3            # a page of cards asks for fifty 4K textures: the rest of the Studio must still answer
_small_work = threading.BoundedSemaphore(SMALL_AT_ONCE)
_small_made = 0


def small_picture(path: Path, side: int, folder: Path) -> Optional[bytes]:
    """The picture no larger than ``side`` pixels, as WebP: a list of a hundred cards must not read a hundred full
    pictures. Made once for a state of the file and kept in ``folder``. None when it is not a picture, does not
    read, or Pillow is not installed: the file itself is sent then."""
    if kind_of(path.name) != "image" or path.suffix.lower() == ".gif":
        return None
    try:
        info = path.stat()
        key = f"{path}|{info.st_mtime_ns}|{info.st_size}|{side}"
        kept = folder / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.webp"
        if kept.is_file():
            return kept.read_bytes()
        with _small_work:
            if kept.is_file():      # another request made it while this one waited
                return kept.read_bytes()
            from PIL import Image, ImageOps
            with Image.open(path) as image:
                image.draft("RGB", (side * 2, side * 2))
                image = ImageOps.exif_transpose(image)
                image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
                image.thumbnail((side, side))
                out = io.BytesIO()
                image.save(out, "WEBP", quality=82)
    except Exception:  # noqa: BLE001 - no Pillow, a broken or an absurdly large picture: show the file as it is
        return None
    _keep_small(kept, out.getvalue())
    return out.getvalue()


def _keep_small(kept: Path, data: bytes) -> None:
    """A full disk or a locked folder costs only the speed of the next reading."""
    global _small_made
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        part = kept.with_suffix(f".{threading.get_ident()}.part")
        part.write_bytes(data)
        part.replace(kept)
        _small_made += 1
        if _small_made % 200 == 1:
            files = sorted(kept.parent.glob("*.webp"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[SMALL_KEPT:]:
                old.unlink(missing_ok=True)
    except OSError:
        pass


def inspect_file(root: Path, rel: str) -> Dict[str, Any]:
    """Numbers of one file, the same for the viewer and for a receipt: name, size, sha256, kind,
    and per kind ``model`` (glTF: full numbers; OBJ: counts), ``image`` (size in pixels) or ``audio``
    (WAV). A kind the server cannot count gets a plain ``note``."""
    path = resolve(root, rel, "file")
    info = path.stat()
    key = (str(path), info.st_size, info.st_mtime_ns)
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    parts = clean_relative(rel)
    ext = path.suffix.lower()
    kind = kind_of(path.name)
    out: Dict[str, Any] = {"name": path.name, "path": "/".join(parts), "size": info.st_size, "kind": kind,
                           "ext": ext, "media_type": media_type(path.name), "sha256": _sha256(path)}
    folder = "/".join(parts[:-1])

    def sibling(uri: str) -> Optional[Path]:
        import posixpath
        from urllib.parse import unquote
        if ":" in uri.split("/", 1)[0] or uri.startswith("/"):  # a scheme or an absolute path
            return None
        joined = posixpath.normpath(posixpath.join(folder, unquote(uri).replace("\\", "/")))
        if joined == ".." or joined.startswith("../"):
            return None
        try:
            return resolve(root, joined, "file")
        except ValueError:
            return None

    try:
        if ext in (".glb", ".gltf"):
            out["model"] = inspect_gltf(path, sibling)
        elif ext == ".obj":
            out["model"] = inspect_obj(path)
        elif ext == ".fbx":
            out["note"] = "Числа FBX сервер не снимает: смотрите модель в окне или переведите её в glTF"
        elif kind == "image":
            with open(path, "rb") as f:
                mime, w, h = image_size(f.read(512 * 1024))
            out["image"] = {"mime": mime, "width": w, "height": h}
        elif ext == ".wav":
            out["audio"] = inspect_wav(path)
        elif kind == "audio" or kind == "video":
            out["note"] = "Длительность и формат показывает окно; сервер их для этого вида не снимает"
        elif kind == "text":
            out["text"] = {"shown_whole": info.st_size <= MAX_TEXT_BYTES}
    except (GltfError, ValueError, OSError, struct.error) as exc:
        out["error"] = str(exc) or type(exc).__name__
    with _cache_lock:
        _cache[key] = out
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return out
