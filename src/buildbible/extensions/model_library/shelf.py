"""The shelf of «Модели»: every model of a project as one card with all its files — the forms (.glb, .fbx, .blend), the versions, the old
copies and the copy the game engine holds — and whose model it is by the cards of things.

Two places: the project itself (only read) and what BuildBible keeps in the companion (files taken into work, results of tools, packages of
things). Whose each file is and whether it holds a mesh or only a movement is found beside the answer: the list comes at once, ``later`` says
that more is coming. Pictures are made by the page and kept in the companion (``models/pictures``), one for a file.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ...onboarding import cards, conveyor, jobs, viewer_files
from ...storage.safe_io import atomic_write_file_cas, read_settled, update_json_file
from ..workbench.folders import stale
from . import facts

log = logging.getLogger(__name__)
SCENES = (".blend",)
LIMIT, SECONDS = 20000, 12.0
FACTS, PICTURES = PurePosixPath("models/facts.json"), PurePosixPath("models/pictures")
MAX_PICTURE = 200 * 1024
AGAIN = 30.0         # whose each file is, is read again after so many seconds when somebody asks
FRESH = 7 * 86400    # a model changed within so many seconds is new
DAY = 86400
FOLDERS = 9          # groups of a project without cards
KEPT_FACTS = 7       # what is kept of a file: its size, its time, mesh, bones, movements, print, shapes of a face
FACE = 10            # a model with so many of the 52 common shapes has a face that can play
PLACES = json.loads((Path(__file__).resolve().parents[4] / "catalog" / "model_places.json").read_text(encoding="utf-8"))
_TRIALS = frozenset(PLACES["trials"])
_PREFIX = re.compile("^(?:" + "|".join(map(re.escape, PLACES["prefixes"])) + ")(?=.)", re.IGNORECASE)
_TAIL = re.compile(r"(?:[ _.-]+(?:old|bak|backup|copy|копия)\d*|\s*\(\d+\)|\.[0-9a-f]{8})$", re.IGNORECASE)
_SECOND = re.compile(r"\s*\(\d+\)$")   # «chair (1)»: what a system calls a second file of the same name
_SCENE_TAIL = re.compile(r"[ _.-]+(?:" + "|".join(map(re.escape, PLACES.get("scene_tails", ("rig", "rigged")))) + r")$", re.IGNORECASE)   # working scenes (rig, atlas, bake, mocap…) belong to the same model
_VERSION = re.compile(r"[ _.-]+v(\d+(?:[._]\d+)*)$", re.IGNORECASE)
# Folders that say what lies in them, not whose it is: the files of one model lie in several of them side by side.
_FORMS = {"blend", "export", "exports", "fbx", "glb", "gltf", "mesh", "meshes", "model", "models", "obj", "source", "sources", "src"}
BEST = (".glb", ".gltf", ".fbx", ".obj", ".blend")   # which form of a version the window shows


def base_of(name: str, folder: bool = False) -> Tuple[str, Optional[Tuple[int, ...]], bool]:
    """«SM_Chair_v2_old.fbx» → («chair», (2,), True): the name of the model, the number of the version, and is it an old copy by its name."""
    stem, old, number = _PREFIX.sub("", name if folder else PurePosixPath(name).stem), False, None
    scene = name.lower().endswith(SCENES)
    while True:
        cut = _TAIL.search(stem)
        if cut and cut.start():
            old = old or not re.fullmatch(r"\.[0-9a-f]{8}", cut.group(0))
        else:
            cut = _VERSION.search(stem) if number is None else None
            if cut and cut.start():
                number = tuple(int(n) for n in re.split(r"[._]", cut.group(1)))
            else:
                cut = _SCENE_TAIL.search(stem) if scene else None
                if not cut or not cut.start():
                    return stem.lower(), number, old
        stem = stem[:cut.start()]


def _live(path: str) -> str:
    """Where a file of an archive was when it was in use: «old_archive/art/chair/chair.glb» is an old «art/chair/chair.glb»."""
    *folders, name = path.split("/")
    return "/".join([*(p for p in folders if not stale(p)), name])


def home_of(path: str) -> str:
    """The folder of the model itself: without the folders of forms, versions and old copies on its end and inside."""
    parts = _live(path).split("/")[:-1]
    while parts and (parts[-1].lower() in _FORMS or re.fullmatch(r"v\d+([._]\d+)*", parts[-1], re.IGNORECASE)):
        parts.pop()
    return "/".join(parts)


def _whole(path: str, base: str) -> str:
    """The folder all files of a model lie under when no card names them: one called after the model holds its trials and exports as well,
    whatever they are sorted into."""
    parts = _live(path).split("/")[:-1]
    return next(("/".join(parts[:n + 1]) for n, p in enumerate(parts) if base_of(p, folder=True)[0] == base), None) or home_of(path)


class _Engine:
    """Which files lie in the game engine's part of the project, by the file that marks such a project. Beside the project's own models
    there lie bought and free packs, told apart by the first folder inside (``settle``)."""

    def __init__(self, product: Path):
        self.product, self.known = product, {}
        self.title = ""
        self.own: set = set()       # the folders of the engine's part that hold the project's own models
        self.whole = False          # all models of the project lie there: nothing is a copy of anything

    def settle(self, files: List[Dict[str, Any]], named: Iterable[str]) -> None:
        """A folder is the project's own when it holds an exact copy of its model or a file that a card names; and when most of what is in it is
        called after models whose copy was not found so far: the copies there may all be out of date. Any other folder is a pack."""
        outside = [f for f in files if not f["inside"]]
        self.whole = not outside
        made, here = {f["print"] for f in outside if f["print"]}, {}
        for f in files:
            if f["inside"]:
                here.setdefault(f["inside"], []).append(f)
        self.own = {folder for folder, mine in here.items() if any(f["print"] in made or f["path"] in named for f in mine)}
        names = {f["base"] for f in outside} - {f["base"] for folder in self.own for f in here[folder]}
        for folder in here.keys() - self.own:
            called = {f["base"] for f in here[folder]}
            if 2 * len(called & names) >= len(called):
                self.own.add(folder)

    def holds(self, path: str) -> str:
        """The first folder inside the engine's part the file lies in, or ""."""
        parts = path.split("/")[:-1]
        at = next((n for n in range(len(parts) + 1) if self._is("/".join(parts[:n]), parts[n] if n < len(parts) else ".")), None)
        return "" if at is None else "/".join(parts[:at + 2]) or "."

    def _is(self, project: str, inner: str) -> bool:
        key = (project, inner)
        if key not in self.known:
            self.known[key] = False
            for one in PLACES["engines"]:
                if inner in one["holds"] or ("." in one["holds"] and inner != "."):
                    folder = self.product / Path(*project.split("/")) if project else self.product
                    if any(folder.glob(one["mark"])) if "*" in one["mark"] else (folder / one["mark"]).is_file():
                        self.known[key], self.title = True, one["title"]
        return self.known[key]


# ---- whose each file is ----------------------------------------------------------------------------------------

def _home_of(parts: List[str], homes: Dict[str, int]) -> str:
    """The nearest folder above the file that is the home of a card; '' for none."""
    return next((folder for n in range(len(parts), 0, -1) if (folder := "/".join(parts[:n])) in homes), "")


def _homes(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """The folders where exactly one card lies and most of the named files are of that card. A lamp may name a picture out of
    the folder of the hero: the folder is the hero's all the same. A folder with files of many cards is nobody's home."""
    seats: Dict[str, set] = {}
    for i, row in enumerate(rows):
        for path in row["docs"]:
            if "/" in path and not path.startswith(conveyor.COMPANION) and row["docs"] != row["files"]:
                seats.setdefault(path.rpartition("/")[0], set()).add(i)
    homes = {folder: next(iter(who)) for folder, who in seats.items() if len(who) == 1}
    own, lent = dict.fromkeys(homes, 0), dict.fromkeys(homes, 0)
    for i, row in enumerate(rows):
        for path in {*row["files"], *row["docs"]}:
            home = "" if path.startswith(conveyor.COMPANION) else _home_of(path.split("/")[:-1], homes)
            if home:
                (own if homes[home] == i else lent)[home] += 1
    return {folder: i for folder, i in homes.items() if own[folder] > lent[folder]}


class _Owners:
    """The card each file belongs to: the one that names it, else the one whose folder it lies in."""

    def __init__(self, rows: List[Dict[str, Any]], spec: Optional[Dict[str, Any]] = None):
        self.rows = rows
        self.kinds = [(k["id"], k["title"]) for k in (spec or {}).get("kinds", [])]
        self.named: Dict[str, int] = {}
        self.waits = {f for row in rows for f in row["waits"]}
        # A card found for one lone file: the file is all there is of it, nobody has described or taken it.
        self.lone = {i for i, row in enumerate(rows) if not row["thing"] and len(row["files"]) == 1 and row["docs"] == row["files"]}
        inside: Dict[str, set] = {}
        near: Dict[str, set] = {}
        homes = _homes(rows)
        for i, row in enumerate(rows):
            for path in [*row["files"], *row["docs"]]:
                if path.startswith(conveyor.COMPANION):
                    continue
                self.named.setdefault(path, i)
                parts = path.split("/")[:-1]
                home = _home_of(parts, homes)
                if home and homes[home] != i:  # lent to another card: the home stays of its own one, the folders above are of both
                    parts = parts[:home.count("/")]
                for n in range(1, len(parts) + 1):
                    inside.setdefault("/".join(parts[:n]), set()).add(i)
                if parts:
                    near.setdefault("/".join(parts), set()).add(i)
        called: Dict[str, set] = {}
        # A folder is a card's own when nothing in it belongs to another one: as high as the folder that several cards share.
        self.folders: Dict[str, int] = {}
        for folder, mine in inside.items():
            above = folder.rpartition("/")[0]
            if folder and len(mine) == 1 and (folder in near or len(inside.get(above, ())) > 1):
                self.folders[folder] = next(iter(mine))
                name = folder.rpartition("/")[2].lower()
                if len(inside.get(above, ())) > 1 and name not in _FORMS and not stale(name):
                    called.setdefault(name, set()).update(mine)
        said = {name: mine - self.lone or mine for name, mine in called.items()}
        self.names = {name: next(iter(mine)) for name, mine in said.items() if len(mine) == 1}

    def of(self, path: str) -> Optional[int]:
        """By the file, by the folder; last by the name of a folder: what lies in «animation/anna» is of Anna, also when
        every movement there has got a card of its own."""
        near = self._near(path)
        if near is not None and near not in self.lone:
            return near
        return next((self.names[p.lower()] for p in reversed(path.split("/")[:-1]) if p.lower() in self.names), near)

    def _near(self, path: str) -> Optional[int]:
        for asked in dict.fromkeys((path, _live(path))):
            if asked in self.named:
                return self.named[asked]
            folder = asked.rpartition("/")[0]
            while folder and folder not in self.folders:
                folder = folder.rpartition("/")[0]
            if folder:
                return self.folders[folder]
        return None


class _Known:
    """What is known of a project beside the list of its files; it is read in the background."""

    def __init__(self) -> None:
        self.owners: Optional[_Owners] = None
        self.at = 0.0
        self.facts: Optional[Dict[str, List[Any]]] = None
        self.worker: Optional[threading.Thread] = None
        self.problem = ""


_KNOWN: Dict[str, _Known] = {}
_GUARD = threading.Lock()


def _facts(raw: Optional[bytes]) -> Dict[str, Any]:
    """What was read of the files is a cache: a damaged one is read again."""
    try:
        data = json.loads(raw) if raw is not None else {}
        files = data.get("files") if isinstance(data, dict) else None
    except ValueError:
        files = None
    right = lambda f: isinstance(f, list) and len(f) == KEPT_FACTS and all(isinstance(n, int) for n in (f[0], f[1], f[4], f[6])) and isinstance(f[5], str)  # noqa: E731
    return {"schema": "bb.model-facts/1", "files": {p: f for p, f in files.items() if right(f)} if isinstance(files, dict) else {}}


def _state(f: Dict[str, Any]) -> List[int]:
    return [f["size"], int(f["modified"] * 1000)]


def _known(companion: Path, found: Dict[str, Any], root: Path, own: bool) -> Tuple[_Known, bool]:
    """What is known now, and whether more is being read. ``own``: the files of the project itself, which have cards. ``found``: the list of
    the files; when it is only a part of them, nothing is taken for gone."""
    files = found["files"]
    with _GUARD:
        known = _KNOWN.setdefault(str(companion.resolve()).lower() + ("" if own else "|kept"), _Known())
        if known.facts is None:
            known.facts = _facts(read_settled(companion / Path(*FACTS.parts)))["files"]
        new = [f for f in files if (known.facts.get(_name(f["path"], own)) or [None, None])[:2] != _state(f)]
        there = {_name(f["path"], own) for f in files}
        busy = known.worker is not None and known.worker.is_alive()
        gone = [] if busy or found["truncated"] or found["unread"] else [p for p in known.facts if p.startswith(conveyor.COMPANION) != own and p not in there]
        if not busy and (new or gone or own and time.monotonic() - known.at > AGAIN):
            known.worker = threading.Thread(target=_learn, args=(known, companion, root, files, new, gone, own), name="models-shelf", daemon=True)
            known.worker.start()
            busy = True
    return known, busy


def _name(path: str, own: bool) -> str:
    return path if own else conveyor.COMPANION + path


def _learn(known: _Known, companion: Path, root: Path, files: List[Dict[str, Any]], new: List[Dict[str, Any]], gone: List[str], own: bool) -> None:
    try:
        if own:
            known.owners = _owners(companion)
            known.at = time.monotonic()
        read, engine, bases = {}, _Engine(root) if own else None, {}
        on_disk = lambda f: root / Path(*f["path"].split("/"))  # noqa: E731
        for f in new:
            about = facts.read(on_disk(f))
            read[_name(f["path"], own)] = known.facts[_name(f["path"], own)] = \
                [*_state(f), about.get("mesh"), about.get("bones", False), about.get("clips", 0), "", about.get("face", 0)]
        for f in files if own else []:
            bases.setdefault((base_of(f["name"])[0], PurePosixPath(f["name"].lower()).suffix), []).append(f)
        for same in bases.values():     # what the engine holds is compared with what it was made of: only these are read whole
            if len(same) > 1 and any(engine.holds(f["path"]) for f in same):
                for f in same:
                    said = known.facts[f["path"]]
                    if not said[5]:
                        said[5] = _print(on_disk(f))
                        read[f["path"]] = said
        for path in gone:
            known.facts.pop(path, None)
        if read or gone:
            def change(data: Dict[str, Any]) -> None:
                data["files"].update(read)
                for path in gone:
                    data["files"].pop(path, None)
            update_json_file(companion / Path(*FACTS.parts), _facts, change)
            _sweep(companion, gone, own)
        known.problem = ""
    except Exception as exc:   # the list stands without it; the page says why the rest has not come
        log.warning("Модели проекта разобраны не до конца: %s", exc)
        known.problem, known.at = str(exc), time.monotonic()


def _owners(companion: Path) -> _Owners:
    spec = conveyor.active_spec(companion)
    return _Owners(cards.files_named(companion) if spec else [], spec)


def _print(path: Path) -> str:
    """The content of a file in one word: the same content is the same model wherever it lies."""
    try:
        h = hashlib.blake2b(digest_size=8)
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


# ---- pictures --------------------------------------------------------------------------------------------------

def _pic(path: str, f: Dict[str, Any], own: bool = True) -> str:
    """The name of the picture of this state of the file; pictures of its other states begin the same, those of files BuildBible keeps — with «k»."""
    first = ("" if own else "k") + hashlib.blake2s(path.encode("utf-8"), digest_size=8).hexdigest()
    return f"{first}-{hashlib.blake2s(json.dumps(_state(f)).encode(), digest_size=5).hexdigest()}.webp"


def _pictures(companion: Path) -> set:
    try:
        return {e.name for e in os.scandir(companion / Path(*PICTURES.parts)) if e.name.endswith(".webp")}
    except OSError:
        return set()


def _sweep(companion: Path, gone: Iterable[str], own: bool) -> None:
    """Pictures of files that are gone are not kept."""
    firsts = {_pic(p.removeprefix(conveyor.COMPANION), {"size": 0, "modified": 0}, own).partition("-")[0] for p in gone}
    for name in _pictures(companion) if firsts else ():
        if name.partition("-")[0] in firsts:
            (companion / Path(*PICTURES.parts) / name).unlink(missing_ok=True)


def keep_picture(root: Path, companion: Path, path: str, stamp: str, data: bytes) -> Dict[str, Any]:
    """Keep the picture the page has made of a model, when the file is still the one it was made of. ``root``: the project, or the companion itself."""
    if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP") or len(data) > MAX_PICTURE:
        raise ValueError("Снимок модели — маленькая картинка WebP")
    file = viewer_files.resolve(root, path)
    if file.suffix.lower() not in viewer_files.KINDS["model"]:
        raise ValueError(f"Это не модель: {path}")
    info, rel = file.stat(), "/".join(viewer_files.clean_relative(path))
    name = _pic(rel, {"size": info.st_size, "modified": info.st_mtime}, root != companion)
    if stamp != name:
        raise jobs.Conflict("Файл модели изменился, пока его снимали")
    folder = companion / Path(*PICTURES.parts)
    folder.mkdir(parents=True, exist_ok=True)
    for older in folder.glob(name.partition("-")[0] + "-*.webp"):
        if older.name != name:
            older.unlink(missing_ok=True)
    atomic_write_file_cas(folder / name, data)
    return {"pic": name}


# ---- the shelf of the project ----------------------------------------------------------------------------------

def source_card(companion: Path, exact: Dict[str, Any]) -> Dict[str, Any]:
    """The inspected card file only. A directory group is not an identity or a version."""
    meta = {"name": exact["name"], "path": exact["path"], "size": exact["size"], "modified": exact["modified"]}
    file = _file(meta, {}, None)
    file.update(owner=None, bones=bool(exact["geometry"].get("bones")), clips=exact["geometry"].get("animation_count") or 0)
    card = _card([file], _Owners([]), _pictures(companion))
    card.update(key=exact["thing"], origin="Из проекта")
    return card


def shelf(product: Path, companion: Path, wait: float = 0) -> Dict[str, Any]:
    """The models of the project. ``wait``: seconds to wait for what is read in the background (an agent asks once, a page asks again)."""
    found = viewer_files.find_files(product, ("model",), LIMIT, SECONDS, more=SCENES)
    known, later = _known(companion, found, product, True)
    if wait and later:
        known.worker.join(wait)
        later = known.worker.is_alive()
    owners, engine, have = known.owners or _Owners([]), _Engine(product), _pictures(companion)
    plain = {(f["path"].rpartition("/")[0], base_of(f["name"])[0]) for f in found["files"] if not _SECOND.search(PurePosixPath(f["name"]).stem)}
    files = [_file(f, known.facts, engine, plain=plain) for f in found["files"]]
    engine.settle(files, owners.named)
    for f in files:
        f["pack"] = bool(f["inside"]) and not engine.whole and bool(engine.own) and f["inside"] not in engine.own
        f["ours"] = f["inside"] in engine.own
        f["inside"] = f["inside"] if not engine.whole else ""
        if f["inside"] and f["place"] == "work":
            f["place"] = "engine"
        f["owner"] = None if f["pack"] else owners.of(f["path"])
    cards_ = [_card(group, owners, have) for group in _grouped(files, owners)]
    met: Dict[str, int] = {}
    for c in sorted(cards_, key=lambda c: min(f["path"] for v in c["versions"] for f in v["files"])):   # two things may keep models of one name in one folder
        met[c["key"]] = met.get(c["key"], 0) + 1
        if met[c["key"]] > 1:
            c["key"] += f"#{met[c['key']]}"
    return {"root": "product", "cards": sorted(cards_, key=lambda c: -c["time"]), "groups": _groups(cards_, owners), "later": later,
            "truncated": found["truncated"], "files": len(files), "engine": engine.title, "problem": known.problem, "things": bool(owners.rows)}


def _file(f: Dict[str, Any], known: Dict[str, List[Any]], engine: Optional[_Engine], key: str = "", plain: Iterable[Tuple[str, str]] = ()) -> Dict[str, Any]:
    """``plain``: the models by folder and name without the copies a system numbers: «rock (2)» is a copy beside «rock», alone it is a model of its own."""
    base, number, old = base_of(f["name"])
    folder, stem = f["path"].rpartition("/")[0], PurePosixPath(f["name"]).stem
    if engine and _SECOND.search(stem) and (folder, base) not in plain:
        base, old = stem.lower(), False
    said = known.get(key or f["path"]) or []
    said = said if said[:2] == _state(f) else [None] * KEPT_FACTS
    place = "old" if old or any(map(stale, folder.split("/"))) else "work"
    return {"path": f["path"], "name": f["name"], "ext": PurePosixPath(f["name"].lower()).suffix, "size": f["size"], "time": f["modified"], "base": base,
            "number": number, "place": place, "inside": engine.holds(f["path"]) if engine else "", "mesh": said[2], "bones": bool(said[3]), "clips": said[4] or 0,
            "moves": said[2] is False and bool(said[4]), "print": said[5] or "", "face": said[6] or 0, "pic": _pic(f["path"], f, not key)}


_Key = Tuple[Any, str, bool]   # whose the model is (a card or a folder), its name; the last one: these are its movements from another folder


def _grouped(files: List[Dict[str, Any]], owners: _Owners) -> List[List[Dict[str, Any]]]:
    """The files of every model together. A copy in the engine joins the model it was made of, when it is clear which one it is. A movement that lies
    in another folder («animation/cat/cat.fbx») is no version of the model it is called after: it has a card of its own."""
    groups: Dict[_Key, List[Dict[str, Any]]] = {}
    lone = lambda f: (f["owner"] if f["owner"] is not None else _whole(f["path"], f["base"]), f["base"], False)  # noqa: E731
    for f in files:
        if not f["inside"]:
            groups.setdefault(lone(f), []).append(f)
    for key, mine in list(groups.items()):
        homes = {home_of(f["path"]) for f in mine if f["mesh"]}
        apart = [f for f in mine if f["moves"] and homes and not any((home_of(f["path"]) + "/").startswith(h + "/") for h in homes)]
        if apart:
            groups[(*key[:2], True)] = apart
            groups[key] = [f for f in mine if f not in apart]
    by_base: Dict[str, List[_Key]] = {}
    for key in groups:
        by_base.setdefault(key[1], []).append(key)
    for f in files:
        if f["inside"]:
            keys = by_base.get(f["base"], []) if f["ours"] else []
            key = _source_of(f, [k for k in keys if k[2] == f["moves"]] or keys, groups)
            groups.setdefault(key or lone(f), []).append(f)
    return list(groups.values())


def _source_of(f: Dict[str, Any], keys: List[_Key], groups: Dict[_Key, List[Dict[str, Any]]]) -> Optional[_Key]:
    same = [k for k in keys if f["print"] and any(g["print"] == f["print"] for g in groups[k])] or [k for k in keys if f["owner"] is not None and k[0] == f["owner"]] or keys
    if len(same) < 2:
        return same[0] if same else None
    # several models of one name: the one whose folder or thing is named on the way to the copy
    way = {w for part in f["path"].lower().split("/")[:-1] for w in (part, *re.split(r"[ _.-]+", part))}

    def met(key: _Key) -> int:
        home = home_of(groups[key][0]["path"]).lower().split("/")
        return sum(part in way for part in home)
    ranked = sorted(same, key=met, reverse=True)
    return ranked[0] if met(ranked[0]) > met(ranked[1]) else None


def _versions(files: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """The files by versions, the current one first: one name in one place is one version in several forms. Numbered versions go by their
    numbers, one without a number takes its place among them by its date. The model's own folder is the one nearest to the root. What lies deeper
    in it, or in a folder of trials and checks, is set aside (``aside``) and comes after them with the old copies; what lies in another place of the
    project, as exports often do, is a form of the version of its number that has none like it, else a version of its own."""
    live = [f for f in files if f["place"] == "work"]
    trial = lambda f: any(p.lower() in _TRIALS for p in f["path"].split("/")[:-1])  # noqa: E731
    sure = [f for f in live if not trial(f)] or live
    known = {f["path"] for f in sure}
    home = min((home_of(f["path"]) for f in sure), key=lambda h: (h.count("/"), -max(f["time"] for f in sure if home_of(f["path"]) == h)), default="")
    versions: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
    for f in files:
        mine = home_of(f["path"])
        if f["place"] == "work" and mine != home and (f["path"] not in known or home and mine.startswith(home + "/")):
            f["place"] = "aside"
        where = mine if f["place"] in ("work", "aside") else f["path"].rpartition("/")[0]
        versions.setdefault((f["place"], f["number"], PurePosixPath(f["name"].lower()).stem if f["place"] == "old" else "", where), []).append(f)
    for key in [k for k in versions if k[0] == "work" and k[3] != home]:
        at_home = versions.setdefault((*key[:3], home), [])
        if {f["ext"] for f in at_home}.isdisjoint(f["ext"] for f in versions[key]):
            at_home += versions.pop(key)
    rows = sorted(filter(None, versions.values()), key=lambda v: max(f["time"] for f in v), reverse=True)
    numbered = iter(sorted((v for v in rows if v[0]["number"]), key=lambda v: v[0]["number"], reverse=True))
    rows = [next(numbered) if v[0]["number"] else v for v in rows]
    rank = {"work": 0, "engine": 1, "aside": 2, "old": 3}
    for v in rows:
        v.sort(key=lambda f: (BEST.index(f["ext"]) if f["ext"] in BEST else len(BEST), f["path"]))
    return sorted(rows, key=lambda v: rank[v[0]["place"]])


def _card(files: List[Dict[str, Any]], owners: _Owners, have: set) -> Dict[str, Any]:
    versions = _versions(files)
    first = versions[0]
    shown = next((f for f in first if f["ext"] not in SCENES), None) or next((f for v in versions for f in v if f["ext"] not in SCENES and v[0]["place"] != "old"), None) or first[0]
    row = owners.rows[files[0]["owner"]] if files[0]["owner"] is not None else None
    states = []
    if any(f["path"] in owners.waits for f in files):
        states.append("review")
    in_game = [f for f in files if f["place"] == "engine"]
    if in_game:
        states.append("pack" if in_game[0]["pack"] else "game")
    prints = {f["print"] for f in first if f["print"]}
    held = {f["ext"] for f in in_game if f["print"] in prints}      # the engine has the current version in this form, whatever else lies there
    if first[0]["place"] == "work" and any(f["ext"] not in held and _behind(f, first) for f in in_game):
        states.append("behind")
    if first[0]["place"] == "old":
        states.append("old")
    if time.time() - max((f["time"] for f in files if f["place"] not in ("old", "aside")), default=0) < FRESH:   # put into an archive yesterday is not new
        states.append("fresh")
    read = [f for f in files if f["mesh"] is not None]
    bare = bool(read) and not any(f["mesh"] for f in read)
    clips_only = bare and any(f["clips"] for f in read)
    if bare and not clips_only:
        states.append("empty")
    group = "clips" if clips_only else f"kind:{row['kind']}" if row else "packs" if first[0].get("pack") else "engine" if first[0]["place"] == "engine" else "free"
    known = shown if shown["mesh"] is not None else next((f for f in first if f["mesh"] is not None), shown)
    return {"key": f"{first[0]['place'] == 'engine' and 'engine:' or ''}{home_of(first[0]['path'])}/{first[0]['base']}", "name": shown["name"], "path": shown["path"], "group": group,
            "thing": {"id": row["thing"], "source": row["source"], "name": row["name"], "kind": row["kind_title"]} if row else None, "cover": row["cover"] if row else None,
            "states": states, "time": max(f["time"] for f in first), "size": shown["size"], "bones": known["bones"], "clips": known["clips"],
            "versions": [{"place": v[0]["place"], "number": ".".join(map(str, v[0]["number"])) if v[0]["number"] else "", "time": max(f["time"] for f in v),
                          **({"same": v[0]["print"] in prints} if v[0]["place"] == "engine" and v[0]["print"] and prints and first[0]["place"] == "work" else {}),
                          "files": [_told(f, have) for f in v]} for v in versions]}


def _told(f: Dict[str, Any], have: set) -> Dict[str, Any]:
    return {"path": f["path"], "size": f["size"], "time": f["time"], "pic": f["pic"], "has": f["pic"] in have, **({"face": f["face"]} if f["face"] else {})}


def _behind(copy: Dict[str, Any], current: List[Dict[str, Any]]) -> bool:
    """The engine holds another content than the current version of the same form, and the current one was written later. Without the same
    form only the days tell: a scene is saved once more right after it was exported."""
    mine = [f for f in current if f["ext"] == copy["ext"]]
    if not mine:
        return any(f["time"] - copy["time"] > DAY for f in current if f["ext"] not in SCENES)
    return bool(copy["print"]) and all(f["print"] and f["print"] != copy["print"] for f in mine) and max(f["time"] for f in mine) > copy["time"]


def _groups(all_: List[Dict[str, Any]], owners: _Owners) -> List[Dict[str, Any]]:
    """The groups of the list with their counts: kinds of things, movements, what has no card. Without cards — by folders."""
    count = lambda ident: sum(c["group"] == ident for c in all_)  # noqa: E731
    if not owners.rows:
        loose = [c for c in all_ if c["group"] == "free"]
        _by_folders(loose or [c for c in all_ if c["group"] == "engine"])   # a project that lies in the engine as a whole
    names = sorted({c["group"] for c in all_}, key=lambda g: (-count(g), g))
    fixed = [*((f"kind:{k}", title) for k, title in owners.kinds), ("clips", "Движения"), *((g, g.partition(":")[2]) for g in names if g.startswith("in:")),
             ("free", "Без карточки" if owners.rows else "Остальное"), ("engine", "Только в движке"), ("packs", "Готовые наборы")]
    return [{"id": ident, "title": title, "count": count(ident)} for ident, title in fixed if ident in names]


def _by_folders(cards_: List[Dict[str, Any]]) -> None:
    """The folders that part the models best: the top ones, or those inside when nearly everything lies in one."""
    ways = [c["path"].split("/")[:-1] for c in cards_]
    depth = 1
    while depth < 5 and ways:
        heads: Dict[str, int] = {}
        for w in ways:
            heads["/".join(w[:depth])] = heads.get("/".join(w[:depth]), 0) + 1
        if len(heads) > 1 and max(heads.values()) < .8 * len(ways):
            break
        depth += 1
    tops: Dict[str, int] = {}
    for w in ways:
        tops["/".join(w[:depth])] = tops.get("/".join(w[:depth]), 0) + 1
    kept = {t for t, n in sorted(tops.items(), key=lambda x: -x[1])[:FOLDERS] if t and n > 1}
    for c, w in zip(cards_, ways):
        c["group"] = f"in:{'/'.join(w[:depth])}" if "/".join(w[:depth]) in kept else "free"


# ---- the shelf of what BuildBible keeps ------------------------------------------------------------------------

def kept(companion: Path, made: bool = True) -> Dict[str, Any]:
    """The models BuildBible keeps for the project: files taken into work with their versions, results of tools, packages of things.
    ``made`` False leaves the results of tools out: each of them is a job to be read, and there are hundreds."""
    found = viewer_files.find_files(companion, ("model",), LIMIT, SECONDS, more=SCENES)
    known, later = _known(companion, found, companion, False)
    have = _pictures(companion)
    groups: Dict[str, List[Dict[str, Any]]] = {}
    told: Dict[str, Dict[str, Any]] = {}
    for f in found["files"]:
        parts = f["path"].split("/")
        if parts[0] == "jobs" and len(parts) > 3 and parts[2] == "in":
            continue        # a copy of what a tool was given
        file = {**_file(f, known.facts, None, conveyor.COMPANION + f["path"]), "place": "kept", "pack": False}
        if parts[0] == "assets" and len(parts) == 5:
            key, one = "/".join(parts[:2]), {"group": "assets", "title": parts[1]}
            file["rev"] = parts[3]
        elif parts[0] == "jobs" and len(parts) > 3:
            if not made:
                continue
            key, one = f["path"], {"group": "jobs", "title": ""}
        elif parts[0] == "packages" and len(parts) > 3 and re.fullmatch(r"v\d+", parts[2]):
            key, one = f"{parts[0]}/{parts[1]}/{file['base']}", {"group": "packages", "title": ""}
            file["number"] = (int(parts[2][1:]),)
        else:
            key, one = f["path"], {"group": "rest", "title": ""}
        told.setdefault(key, one)
        groups.setdefault(key, []).append(file)
    things = _things(companion) if any(t["group"] == "packages" for t in told.values()) else {}
    out = [_kept_card(companion, key, files, told[key], things, have) for key, files in groups.items()]
    titles = [("packages", "Файлы вещей"), ("jobs", "Сделали инструменты"), ("assets", "Взято в работу"), ("rest", "Остальное")]
    return {"root": "companion", "cards": sorted(out, key=lambda c: -c["time"]), "later": later, "truncated": found["truncated"], "files": len(found["files"]),
            "groups": [{"id": i, "title": t, "count": sum(c["group"] == i for c in out)} for i, t in titles if any(c["group"] == i for c in out)],
            "engine": "", "problem": known.problem, "things": False}


def _things(companion: Path) -> Dict[str, Dict[str, Any]]:
    try:
        return {t["id"]: t for t in conveyor.state(companion, milestone=False).get("things", [])}
    except (OSError, ValueError):
        return {}


def _kept_card(companion: Path, key: str, files: List[Dict[str, Any]], one: Dict[str, Any], things: Dict[str, Dict[str, Any]], have: set) -> Dict[str, Any]:
    thing, origin, current = None, "", ""
    if one["group"] == "assets":
        try:
            current = jobs.asset_state(companion, one["title"])["sha"]
            made = jobs.revision_meta(companion, one["title"], current).get("origin") or {}
            origin = _made_by(companion, str(made["job"])) if made.get("job") else str(made.get("path") or "")
        except (OSError, ValueError, KeyError):
            pass    # a broken asset does not hide the others
    elif one["group"] == "jobs":
        origin = _made_by(companion, key.split("/")[1])
    elif one["group"] == "packages":
        row = things.get(key.split("/")[1])
        thing = {"id": row["id"], "source": row.get("source"), "name": row["name"], "kind": row["kind_title"]} if row else None
    files.sort(key=lambda f: (f.get("rev") == current, f["number"] or (), f["time"], -BEST.index(f["ext"]) if f["ext"] in BEST else -9), reverse=True)
    rows: Dict[Any, List[Dict[str, Any]]] = {}
    for f in files:
        rows.setdefault(f.get("rev") or f["number"] or "", []).append(f)
    shown, states = files[0], ["fresh"] if time.time() - max(f["time"] for f in files) < FRESH else []
    return {"key": key, "name": one["title"] or shown["name"], "path": shown["path"], "group": one["group"], "thing": thing, "cover": None, "origin": origin, "states": states,
            "time": max(f["time"] for f in files), "size": shown["size"], "bones": shown["bones"], "clips": shown["clips"],
            "versions": [{"place": "kept", "number": ".".join(map(str, v[0]["number"])) if one["group"] == "packages" else "", "time": max(f["time"] for f in v),
                          "files": [_told(f, have) for f in v]} for v in rows.values()]}


def _made_by(companion: Path, job: str) -> str:
    """What made a file and of what: «Движение на персонажа: kolya-k22»."""
    try:
        manifest = json.loads((companion / "jobs" / job / "manifest.json").read_text(encoding="utf-8"))
        given = [str(i["asset"]) for i in manifest.get("inputs", {}).values() if isinstance(i, dict) and i.get("asset")]
        operation = str(manifest.get("operation") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    known = jobs.OPERATIONS.get(operation)
    return ": ".join(filter(None, [known.title if known else operation, ", ".join(given)]))[:200]


# ---- who has a face -------------------------------------------------------------------------------------------------

def faces(product: Path, companion: Path) -> Dict[str, Any]:
    """The models whose face can play a track: ``[{root, path, name, thing, face, pic, has, time}]``, one file of the current version for each,
    the ones of things first, the richest and the newest before the others. ``later``: the files are still being read."""
    out, later = [], False
    for root, told in (("product", shelf(product, companion)), ("companion", kept(companion, made=False))):   # what a tool made last is a movement on a character, not a character
        later = later or told["later"]
        for card in told["cards"]:
            if not card["versions"] or card["versions"][0]["place"] == "old":
                continue
            able = [f for v in card["versions"] if v["place"] != "old" for f in v["files"] if f.get("face", 0) >= FACE]
            if able:
                shown = next((f for f in able if f["path"] == card["path"]), able[0])
                out.append({"root": root, "path": shown["path"], "name": (card["thing"] or {}).get("name") or card["name"], "thing": card["thing"], "face": shown["face"],
                            "pic": shown["pic"], "has": shown["has"], "time": shown["time"]})
    return {"faces": sorted(out, key=lambda f: (f["root"] != "product", f["thing"] is None, -min(f["face"], 50), -f["time"])), "later": later}


# ---- one question ----------------------------------------------------------------------------------------------

def find(product: Path, companion: Path, words: str) -> Dict[str, Any]:
    """Where the current model of a thing is, what the engine holds of it, and which files are old: an agent takes the right one. The words are
    looked for in the name of the thing and in the paths of all its files. ``current`` is empty when only old copies are left."""
    asked = [w for w in str(words or "").casefold().split() if w]
    if not asked:
        raise ValueError("Назови вещь, имя файла или папку (q)")
    got = shelf(product, companion, wait=60)
    of = lambda c, *places: [f["path"] for v in c["versions"] if not places or v["place"] in places for f in v["files"]]  # noqa: E731
    fits = lambda c: all(w in " ".join([(c["thing"] or {}).get("name", ""), *of(c)]).casefold() for w in asked)  # noqa: E731
    mine = [c for c in got["cards"] if c["group"] != "packs" and fits(c)]
    return {"found": len(mine), "models": [{
        "thing": (c["thing"] or {}).get("name"), "current": [f["path"] for f in c["versions"][0]["files"] if c["versions"][0]["place"] != "old"], "states": c["states"], "engine": of(c, "engine"),
        "older": [f["path"] for v in c["versions"][1:] if v["place"] == "work" for f in v["files"]], "trials": of(c, "aside")[:10], "old": of(c, "old")[:10]} for c in mine[:30]],
        "unfinished": got["later"]}
