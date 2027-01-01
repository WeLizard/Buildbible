"""The cells of «Просмотр и оценка» (V-174): files that are one work in several forms stand in one cell.

A video, the sheet of its frames, its comparison with the source and the frames themselves are one attempt: the owner marks it
once. A new attempt is another work and is not folded here (the board keeps those as versions, by ``series``). What belongs to
what is read from the names and folders, as people and programs habitually give them: ``walk.mp4`` with ``walk_sheet.png``, a
folder of a take with ``cuts.jpg`` and ``f_0000.png`` …, the maps of one material. When a name says nothing the file stays by
itself, and a word said outright (``made_from`` in the signature of a file) wins over any name.

Only names, sizes and times are read; there are tens of thousands of frames in a project, so frames in a row are kept as
numbers, not as names.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Container, Dict, Iterable, List, Mapping, Optional, Tuple

from ...onboarding import file_names, jobs
from ...onboarding import viewer_files as vf
from ...onboarding.result_files import MARKS
from .folders import stale

ALONE = "alone"      # ``made_from``: a cell of its own, whatever the name says
KINDS = ("video", "image", "audio")

# What a word at either end of a name says of the file: another form of the work named by the rest.
_WORDS = {
    "frames": "Кадры", "кадры": "Кадры",
    "sheet": "Лист", "sheets": "Лист", "лист": "Лист", "листы": "Лист", "storyboard": "Лист", "раскадровка": "Лист", "phases": "Лист", "cuts": "Лист", "grid": "Лист",
    "compare": "Сравнение", "comparison": "Сравнение", "comparisons": "Сравнение", "cmp": "Сравнение", "ab": "Сравнение", "сравнение": "Сравнение",
    "review": "Обзор", "обзор": "Обзор",
    "preview": "Превью", "thumb": "Превью", "thumbnail": "Превью", "poster": "Превью", "превью": "Превью",
    "crop": "Крупно", "zoom": "Крупно", "closeup": "Крупно", "крупно": "Крупно",
    "mask": "Маска", "маска": "Маска", "depth": "Глубина", "wire": "Сетка", "wireframe": "Сетка", "overlay": "Наложение",
}
_MANY = {"Лист": "Листы", "Маска": "Маски"}
_SOUND = {"sound", "звук"}                      # «sound.mp4» beside the take: the same with its sound
_MAPS = {"basecolor": "Цвет", "normal": "Рельеф", "roughness": "Шероховатость", "ao": "Затенение", "metallic": "Металл", "height": "Высота",
         "emissive": "Свечение", "orm": "ORM", "packed": "Склейка карт", "mask": "Маска"}
# A folder with such a name holds other forms of what lies in the folder around it.
_FRAME_FOLDERS = {"frames", "кадры", "turntable", "seq"}
_THUMB_FOLDERS = {"thumb", "thumbs", "thumbnail", "thumbnails"}
_SHEET_FOLDERS = {"sheet", "sheets", "листы", "compare", "comparisons", "crops", "storyboard"}
_FRAME_WORDS = {"f", "fr", "frame", "frames", "кадр", "кадры"}
_CAMERA = {"img", "dsc", "dscn", "dscf", "pxl", "photo", "фото", "screenshot"}   # numbered by a camera: photographs, not frames
_SAYS_NOTHING = {"front", "back", "side", "left", "right", "top", "bottom", "view", "image", "picture", "video", "final", "result", "test", "new", "old", "copy", "render", "out", "a", "b"}
_FORMATS = (".mp4", ".webm", ".mov", ".m4v", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".wav", ".flac", ".ogg", ".oga", ".m4a", ".mp3", ".opus")

_NUMBERED = re.compile(r"^(|.*\D)(\d{1,7})(\.\w+)$")
_VERSION = re.compile(r"^(?:v?\d+[a-zа-я]?|new|old|final|copy)$")
_ATTEMPT = re.compile(r"(?:^|[\W_])(v|ver|version|take|try|iter|rev|attempt|дубль|попытка|версия)[\W_]?(\d{1,3}[a-zа-я]?)(?=[\W_]|$)")
FEW_FRAMES, MANY_FRAMES = 3, 24
MANY_PICTURES = 4    # more kinds of pictures than this in one cell stand behind one tab


class _File:
    """One file, or a row of frames that stands for them all."""
    __slots__ = ("key", "root", "folder", "stem", "ext", "kind", "row", "words", "forms", "core", "frames", "says", "attempt")

    def __init__(self, root: str, row: Mapping[str, Any], frames: Optional[Dict[str, Any]] = None):
        self.root, self.row, self.kind, self.frames = root, row, row["kind"], frames
        self.key = f"{root}:{row['path']}"
        self.folder, _, name = row["path"].rpartition("/")
        dot = name.rfind(".")
        self.stem, self.ext = (name[:dot], name[dot:].lower()) if dot > 0 else (name, "")
        self.words = tuple(w for w in re.split(r"[\W_]+", (frames["prefix"].rpartition("/")[2] if frames else self.stem).lower()) if w)
        first, last = 0, len(self.words)
        while last > first and self.words[last - 1] in _WORDS:
            last -= 1
        while first < last and self.words[first] in _WORDS:
            first += 1
        self.core = self.words[first:last]                                            # the work it is named by
        self.forms = [_WORDS[w] for w in self.words[:first] + self.words[last:]]      # what its name says it is
        self.says = ""                                                                # the words of its tab, once it has a home
        named = (frames["prefix"].rpartition("/")[2] if frames else self.stem).lower()
        self.attempt = {word[0] + n.lstrip("0") for word, n in _ATTEMPT.findall(named)}   # «v2», «take 3»: which attempt it says it is


def _spans(numbers: List[int]) -> List[List[int]]:
    """Numbers in order as [from, to, step]: 0, 6, 12, 18 → [[0, 18, 6]]."""
    out: List[List[int]] = []
    for n in numbers:
        if out:
            last = out[-1]
            if last[0] == last[1]:
                last[1], last[2] = n, n - last[0]
                continue
            if n - last[1] == last[2]:
                last[1] = n
                continue
        out.append([n, n, 1])
    return out


def _rows_of_frames(files: List[Tuple[str, Mapping[str, Any]]], apart: Mapping[str, Any]) -> Tuple[List[_File], List[Tuple[str, Mapping[str, Any]]]]:
    """Numbered pictures of one folder that are the frames of something: as rows, and the files that are not frames."""
    rows: Dict[Tuple[str, str], List[Tuple[str, Tuple[str, Mapping[str, Any]]]]] = defaultdict(list)
    rest = []
    for root, row in files:
        name = row["path"].rpartition("/")[2]
        found = _NUMBERED.match(name) if row["kind"] == "image" else None
        if found:
            rows[found[1], found[3]].append((found[2], (root, row)))
        else:
            rest.append((root, row))
    out = []
    for (prefix, ext), numbered in rows.items():
        root, folder = numbered[0][1][0], numbered[0][1][1]["path"].rpartition("/")[0]
        word = (re.split(r"[\W_]+", re.sub(r"[\W_]+$", "", prefix).lower()) or [""])[-1]
        named = word in _FRAME_WORDS or folder.rpartition("/")[2].lower().strip("_- ") in _FRAME_FOLDERS
        padded = [len(n) for n, _ in numbered if n[0] == "0" and len(n) > 1]
        digits = min(padded) if padded else 1
        whole = sorted((int(n), one) for n, one in numbered if str(int(n)).zfill(digits) == n)
        enough = len(whole) >= FEW_FRAMES if named else (
            len(whole) >= MANY_FRAMES and digits >= 4 and word not in _CAMERA and len(_spans([n for n, _ in whole])) <= 1 + len(whole) // 12)
        first = whole[0][1][1]["path"] if whole else ""
        # what was said of one frame by itself (its first one speaks for the row) keeps that frame out of the row
        frames = [(n, one) for n, one in whole if one[1]["path"] == first or f"{root}:{one[1]['path']}" not in apart]
        spans = _spans([n for n, _ in frames])
        if not enough:
            rest.extend(one for _, one in numbered)
            continue
        taken = {one[1]["path"] for _, one in frames}
        rest.extend(one for _, one in numbered if one[1]["path"] not in taken)
        out.append(_File(root, frames[0][1][1], {
            "prefix": f"{folder}/{prefix}" if folder else prefix, "digits": digits, "ext": ext, "spans": spans, "count": len(frames),
            "size": sum(one[1]["size"] for _, one in frames), "modified": max(one[1]["modified"] for _, one in frames)}))
    return out, rest


def _best(files: Iterable[_File]) -> _File:
    """Of the same work in several formats: the one a browser plays best."""
    return min(files, key=lambda f: (_FORMATS.index(f.ext) if f.ext in _FORMATS else 99, f.key))


class _Folding:
    """``loose``: files whose place is said outright; their names put them nowhere, but others may still belong to them."""

    def __init__(self, loose: Iterable[str] = ()) -> None:
        self.home: Dict[str, str] = {}
        self.unseen: set = set()
        self.loose = set(loose)

    def put(self, file: _File, main: _File, says: str = "") -> None:
        if file.attempt - main.attempt:
            return      # it says it is another attempt: that one has a mark of its own
        if file is not main and file.key not in self.home and file.key not in self.loose:
            self.home[file.key] = main.key
            file.says = says or (file.forms[-1] if file.forms else "") or file.ext.lstrip(".").upper()

    def free(self, files: Iterable[_File], kind: str = "") -> List[_File]:
        return [f for f in files if f.key not in self.home and (not kind or f.kind == kind)]

    def same_name(self, files: List[_File]) -> None:
        """One name in several formats, and one name of a video, of its picture and of its sound."""
        by: Dict[str, List[_File]] = defaultdict(list)
        for f in files:
            if not f.frames and f.key not in self.loose:
                by[f.stem.lower()].append(f)
        for group in by.values():
            if len(group) < 2:
                continue
            mains = {}
            for kind in KINDS:
                alike = [f for f in group if f.kind == kind]
                if alike:
                    mains[kind] = _best(alike)
                    for f in alike:
                        self.put(f, mains[kind], f.ext.lstrip(".").upper())
            if "video" in mains:
                for kind, says in (("image", "Кадр"), ("audio", "Звук")):
                    if kind in mains:
                        self.put(mains[kind], mains["video"], says)

    def videos(self, files: List[_File]) -> None:
        """«walk_compare.mp4» beside «walk.mp4»; «sound.mp4» beside the only take of the folder."""
        free = self.free(files, "video")
        plain = {f.core: f for f in reversed(free) if f.core and not f.forms and f.words[-1] not in _SOUND}
        for f in free:
            core, sound = (f.core[:-1], True) if f.core and f.core[-1] in _SOUND else (f.core, False)
            main = plain.get(core)
            if (f.forms or sound) and main is None and not core and len(plain) == 1:
                main = next(iter(plain.values()))
            if main is not None and (f.forms or sound):
                self.put(f, main, "Со звуком" if sound else "")

    def pictures(self, files: List[_File]) -> None:
        """A picture named by a video and something more is made from it, whatever it shows. Of a picture only those are made whose
        name says in what form: «hero_front.png» is not another form of «hero.png»."""
        videos = self.free(files, "video")
        by_words = {f.words: f for f in reversed(videos)}
        by_core = {f.core: f for f in reversed(videos) if f.core}
        free = self.free(files, "image")
        plain = {f.core: f for f in reversed(free) if f.core and not f.forms and not f.frames}
        for f in free:
            if f.frames:
                continue
            main, more = None, ""
            for n in range(len(f.words) - 1, 0, -1):
                extra = f.words[n:]
                lead = extra[:next((i for i, w in enumerate(extra) if w in _WORDS), len(extra))]   # «walk_02_sheet»: a sheet of another «walk»
                if f.words[:n] in by_words and not (lead and all(_VERSION.match(w) for w in lead)):
                    main, more = by_words[f.words[:n]], "" if extra[-1] in _WORDS else " ".join(extra)
                    break
            if main is None and f.forms:
                main = by_core.get(f.core) or plain.get(f.core) or (videos[0] if not f.core and len(videos) == 1 else None)
            if main is not None:
                self.put(f, main, more)

    def rows(self, rows: List[_File], around: List[_File]) -> None:
        """Frames belong to the video they are named by, or to the only one beside them."""
        videos = self.free(around, "video")
        for f in self.free(rows):
            named = [v for v in videos if v.words == f.words or (f.core and v.core == f.core)]
            if named or len(videos) == 1:
                self.put(f, (named or videos)[0], "Кадры")

    def maps(self, files: List[_File]) -> None:
        free = {f.key: f for f in self.free(files, "image") if not f.frames}
        for main, near in file_names.materials({key: f.stem for key, f in free.items()}).items():
            free[main].says = _MAPS["basecolor"]
            for role, key in near.items():
                self.put(free[key], free[main], _MAPS[role])

    def small(self, file: _File, main: _File) -> None:
        """A thumbnail: out of sight when it is a small copy of a picture that is shown, a tab of a video or a recording."""
        if main.kind == "image" and file.row["size"] < main.row["size"] and file.key not in self.loose:
            self.unseen.add(file.key)
        else:
            self.put(file, main, "Превью")

    def annex(self, files: List[_File], around: List[_File], beside: List[_File]) -> None:
        """Pictures of a folder «sheets» or «thumbs» belong to the files of the folder around it."""
        name = files[0].folder.rpartition("/")[2].lower().strip("_- ")
        mains = self.free(around)
        stems = {f.stem.lower(): f for f in sorted(around, key=lambda f: f.kind == "image")}
        cores = {f.core: f for f in reversed(mains) if f.core}
        only = mains[0] if len(mains) == 1 and mains[0].kind == "video" else beside[0] if not around and len(beside) == 1 else None
        for f in self.free(files):
            if name in _THUMB_FOLDERS:
                if f.stem.lower() in stems:
                    self.small(f, stems[f.stem.lower()])
            elif not f.frames:
                main = cores.get(f.core) or only
                if main is not None:
                    self.put(f, main, "" if f.forms else _WORDS.get(name, "Лист"))


def cells(sources: Mapping[str, List[Mapping[str, Any]]], info: Mapping[str, Mapping[str, Any]] = {}, verdicts: Mapping[str, Mapping[str, Any]] = {}) -> Dict[str, List[Dict[str, Any]]]:
    """The files of every source (``{path, kind, size, modified}``) as cells, the newest first: the row of the main file with its
    other ``forms``. A file with words of the owner on it is never put away, unless its main file has the same mark."""
    said = {k: v for k, v in verdicts.items() if v.get("verdict") or str(v.get("comment") or "").strip() or v.get("remarks")}
    there = {f"{root}:{row['path']}" for root, rows in sources.items() for row in rows}
    told = {k: str(v["made_from"]) for k, v in info.items() if v.get("made_from") and (v["made_from"] == ALONE or v["made_from"] in there)}
    folding, every = _Folding(told), {}
    for root, rows in sources.items():
        folders: Dict[str, List[Tuple[str, Mapping[str, Any]]]] = defaultdict(list)
        for row in rows:
            folders[row["path"].rpartition("/")[0]].append((root, row))
        single: Dict[str, List[_File]] = {}
        frames: Dict[str, List[_File]] = {}
        apart = {**said, **told}
        for folder, inside in folders.items():
            frames[folder], rest = _rows_of_frames(inside, apart)
            single[folder] = [_File(root, row) for _, row in rest]
            for f in (*frames[folder], *single[folder]):
                every[f.key] = f
        annexes: Dict[str, List[str]] = defaultdict(list)
        for folder in folders:
            around, _, name = folder.rpartition("/")
            if name.lower().strip("_- ") in _FRAME_FOLDERS | _THUMB_FOLDERS | _SHEET_FOLDERS:
                annexes[around].append(folder)
        for folder, files in single.items():
            folding.same_name(files)
            folding.videos(files)
            folding.pictures(files)
            folding.rows(frames[folder], files)
        for around, inside in annexes.items():
            files = single.get(around, [])
            for folder in inside:
                folding.rows(frames[folder], files)
            beside = folding.free(f for folder in inside for f in frames[folder])
            for folder in inside:
                if single[folder] and folder.rpartition("/")[2].lower().strip("_- ") not in _FRAME_FOLDERS:
                    folding.annex(single[folder], files, beside)
        for folder, files in single.items():
            folding.maps([f for f in files if f.key not in folding.unseen])
    home = folding.home
    for key, main in told.items():
        if key in every and main != ALONE and main in every and main != key and main not in folding.unseen:
            home[key] = main
            f = every[key]
            f.says = f.says or (f.forms[-1] if f.forms else "") or {"video": "Ролик", "image": "Картинка", "audio": "Звук"}[f.kind]
    def stays(key: str) -> bool:
        mine, main = said.get(key), _last(home, key)
        series = str((info.get(key) or {}).get("series") or "")      # an attempt of its own by his or an agent's word
        if main is None or key not in told and series and series != (info.get(main) or {}).get("series"):
            return True
        return bool(mine) and bool(mine.get("comment") or mine.get("remarks") or mine.get("verdict") != (said.get(main) or {}).get("verdict"))
    while apart := [k for k in home if stays(k)]:      # what was made from one of them goes with it: looked at anew
        for key in apart:
            del home[key]
    forms: Dict[str, List[_File]] = defaultdict(list)
    for key in home:
        forms[_last(home, key) or key].append(every[key])
    out: Dict[str, List[Dict[str, Any]]] = {root: [] for root in sources}
    for key, f in every.items():
        if key in home or key in folding.unseen and key not in said:
            continue
        cell = dict(f.row)
        if f.frames:
            cell["frames"], cell["modified"] = f.frames, f.frames["modified"]      # a row is as new as its newest frame
        if forms.get(key):
            cell["says"] = f.says or ("Кадры" if f.frames else {"video": "Ролик", "image": "Картинка", "audio": "Запись"}[f.kind])
            cell["forms"] = _tabs(forms[key], f.root)
        out[f.root].append(cell)
    for rows in out.values():
        rows.sort(key=lambda c: (-c["modified"], c["path"]))
    return out


def _last(home: Mapping[str, str], key: str) -> Optional[str]:
    """Where a chain of «made from» ends; None when it comes round to itself."""
    seen = {key}
    while key in home:
        key = home[key]
        if key in seen:
            return None
        seen.add(key)
    return key


def _tabs(files: List[_File], root: str) -> List[Dict[str, Any]]:
    """The other forms of a cell as its tabs: videos, frames, pictures, recordings. Pictures of one kind share a tab, and so do
    all of them when there are too many kinds: then every one keeps its own words."""
    kinds, roles = {"video": 0, "image": 2, "audio": 3}, list(_MAPS.values())
    files = sorted(files, key=lambda f: (1 if f.frames else kinds[f.kind], roles.index(f.says) if f.says in roles else -1, f.stem.lower(), f.key))
    pictures = {f.says for f in files if f.kind == "image" and not f.frames}
    together = "" if len(pictures) <= MANY_PICTURES else "Карты" if len(pictures & set(roles)) == len(pictures) else "Картинки"
    out: List[Dict[str, Any]] = []
    shared: Dict[str, Dict[str, Any]] = {}
    for f in files:
        one = {"path": f.row["path"], "size": f.row["size"], "modified": round(f.row["modified"], 3), **({"root": f.root} if f.root != root else {})}
        if f.frames:
            out.append({"title": "Кадры", "kind": "image", "frames": f.frames, "files": [one]})
            continue
        title = together if together and f.kind == "image" else f.says
        if f.kind == "image" and title in shared:
            shared[title]["files"].append({**one, "says": f.says} if together else one)
            continue
        out.append({"title": title, "kind": f.kind, "files": [{**one, "says": f.says} if together and f.kind == "image" else one]})
        if f.kind == "image":
            shared[title] = out[-1]
    times: Dict[str, int] = defaultdict(int)
    for tab in out:
        if len(tab["files"]) > 1:
            tab["title"] = _MANY.get(tab["title"], tab["title"])
        times[tab["title"]] += 1
        if times[tab["title"]] > 1:
            tab["title"] += f" {times[tab['title']]}"
    return out


# ---- the versions laid aside ------------------------------------------------------------------------------------------------

_BEFORE = re.compile(r"[ _-]+(?:before|до)[ _-].+$", re.IGNORECASE)      # «BaseColor_before_seams.png»: the map as it was before that step


def laid_aside(paths: Iterable[str]) -> Dict[str, str]:
    """The files in folders of old copies (``folders.stale``: «_backup_2026-12-31», «old») → the file in work each of them is an
    earlier version of. It is looked for in the place the copy was taken from, by the same name or by the name before «_before_…»;
    then anywhere under the folder the copies lie in, when only one file there bears the name. A name that says nothing of the
    work («front», «mask», «01») is not looked for that far. What has no such file is a work by itself."""
    old, live, named = [], {}, defaultdict(list)
    for path in paths:
        folders = path.split("/")[:-1]
        first = next((n for n, name in enumerate(folders) if stale(name)), None)
        if first is None:
            live[path.lower()] = path
            named[path.rpartition("/")[2].lower()].append(path)
        else:
            old.append((path, folders, first))
    out = {}
    for path, folders, first in old:
        name = path.rpartition("/")[2]
        stem, dot, ext = name.rpartition(".")
        names = [name.lower(), *([(_BEFORE.sub("", stem) + dot + ext).lower()] if _BEFORE.search(stem) else [])]
        above, places = folders[:first], [folders[:first] + [f for f in folders[first + 1:] if not stale(f)], folders[:first]]
        found = next((live[there] for one in names for place in places if (there := "/".join([*place, one]).lower()) in live), None)
        if found is None:
            words = [w for w in re.split(r"[\W_]+", names[-1].rpartition(".")[0]) if w and not w.isdigit()]
            under = "/".join([*above, ""]).lower() if above else ""
            if any(w not in _WORDS and w not in _MAPS and w not in _SAYS_NOTHING for w in words):
                near = [p for one in names for p in named.get(one, ()) if p.lower().startswith(under)]
                found = near[0] if len(near) == 1 else None
        if found:
            out[path] = found
    return out


def takes_beside(path: str, kind: str, cells: Mapping[str, List[Mapping[str, Any]]]) -> List[str]:
    """Other files of the same folder that are takes of the same work by their names: «walk.mp4» and «walk_v2.mp4», «walk_new.mp4».
    A bare number says nothing of the kind: «sticker_01», «sticker_02» are two stickers, and on one card the first would be hidden."""
    def work(name: str) -> str:
        stem = name.rpartition(".")[0].lower()
        words = [w for w in re.split(r"[\W_]+", _ATTEMPT.sub(" ", stem)) if w]
        while len(words) > 1 and words[-1] in ("new", "old", "final", "copy"):
            words.pop()
        return " ".join(words)
    folder, _, name = path.rpartition("/")
    mine = work(name)
    return [f"{folder}/{f['name']}" if folder else f["name"] for f in cells.get(folder, ())
            if f["name"] != name and not f.get("frames") and not f.get("earlier_of") and mine and work(f["name"]) == mine]


# ---- what the board asks for ------------------------------------------------------------------------------------------------

CELLS = 15_000       # cells of one kind and one source; more is said to be a part
FILES = 200_000      # files a source is walked for
SECONDS = 15.0


def folders_of(root: str, settings: Mapping[str, Mapping[str, Any]]) -> Tuple[List[str], List[str]]:
    """Which folders of a source are shown and which are not. Of the companion, only what was sent to be looked at, unless
    he chose otherwise: the rest (runs, journals) is the kitchen. The pictures of his own remarks are never files to look at."""
    chosen, own = settings.get(root), [MARKS] if root == "companion" else []
    return (list(chosen.get("under") or ()), [*(chosen.get("skip") or ()), *own]) if chosen else (["assets"] if own else [], own)


def listing(roots: Mapping[str, Path], settings: Mapping[str, Mapping[str, Any]], seen: Mapping[str, str], info: Mapping[str, Any], verdicts: Mapping[str, Any], gone: Container[str] = (),
            keep: Callable[[str, Dict[str, Any], str], None] = lambda root, whole, sign: None) -> Dict[str, Any]:
    """The cells of every source: ``{files: {kind: {folder: [cell]}}, part, sign}``; a source whose list the page has already
    (``seen``: its ``sign``) answers ``{same: True}``, one that cannot be read ``{error}``. ``gone``: files he took away
    himself; a copy of such a file in work does not come forward in its place. ``earlier_of``: the file is an old copy of that one
    (``laid_aside``) and stands in its card as a version before it. ``keep(root, whole, sign)`` is given every list."""
    walked, out, part = {}, {}, {}
    for root, folder in roots.items():
        if not folder.is_dir():
            out[root] = {"error": "Папка источника недоступна"}
            continue
        found = vf.find_files(folder, KINDS, FILES, SECONDS, *folders_of(root, settings))
        walked[root], part[root] = found["files"], found["truncated"]
    for root, rows in cells(walked, info, verdicts).items():
        files: Dict[str, Dict[str, List[Dict[str, Any]]]] = {kind: {} for kind in KINDS}
        count = dict.fromkeys(KINDS, 0)
        before = laid_aside(row["path"] for row in walked[root])
        card = {one["path"]: cell["path"] for cell in rows for one in (cell, *(f for form in cell.get("forms", ()) for f in form["files"] if f.get("root", root) == root))}
        for cell in rows:
            kind, path = cell.pop("kind"), cell.pop("path")
            folder, _, name = path.rpartition("/")
            was = jobs.copied_from(roots[root], path) if root == "companion" and count[kind] <= CELLS else None
            if was in gone and not (info.get(f"{root}:{path}") or verdicts.get(f"{root}:{path}")):
                continue
            count[kind] += 1
            if count[kind] <= CELLS:
                files[kind].setdefault(folder, []).append({**cell, "name": name, "modified": round(cell["modified"], 3), **({"copy_of": was} if was else {}),
                                                         **({"earlier_of": card[before[path]]} if before.get(path) in card else {})})
        whole = {"files": files, "part": part[root] or max(count.values()) > CELLS}
        sign = hashlib.sha256(json.dumps(whole, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        keep(root, whole, sign)
        out[root] = {"same": True} if seen.get(root) == sign else {**whole, "sign": sign}
    return out
