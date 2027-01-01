"""The library of effects of a project: its own files, what was made here, ready recipes and the pictures layers are made of.

Read from the project, never written there: ``*.vfx.json`` files, the folder of pictures beside them (``sprites``, ``assets``…), lists of
recipes (``*recipes*.json``) and bundles already packed for the engine — wherever they lie, or in the folders the owner has named. What is
made here is kept in the companion: ``effects/library.json`` (names, versions, who saved) and ``effects/<id>/v<N>.vfx.json``. Pictures added
by hand are assets of the companion; a layer names such a one ``bb/<asset>.png``. Recipes of any project are ``catalog/effects.json``.

The common set is the same for every project: shelves ``effects/recipes.json`` + ``effects/pictures`` in the catalog of BuildBible and in the folder this
computer shares between its projects (``<state>/shared``). A layer names a picture of a shelf ``set/<file>``, whatever the home of its effect is.

A thing of the library is told by its key: ``file:<path>``, ``recipe:<home>:<id>``, ``own:<id>``. A *home* is the folder an effect's pictures are
looked for from; '' — the effect has only pictures of BuildBible, or none.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import time
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from ...onboarding import jobs
from ...onboarding.documents import DEVICE_NAME
from ...onboarding.latin import latin
from ...storage.safe_io import read_settled, update_json_file
from ..workbench.folders import inside, project_path, skipped, sources_of
from . import check

BUILTIN = Path(__file__).resolve().parents[4] / "catalog" / "effects.json"
SCHEMA, FILE = "buildbible.effects/1", PurePosixPath("effects/library.json")
FOLDER = "effects"
RECIPES = re.compile(r"[a-z0-9_-]{1,40}\.vfx-recipes/1\.\d|buildbible\.effect-recipes/1")
SPRITES = ("sprites", "assets", "textures", "images")  # how a folder of pictures beside the effects is called
IDENT = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")  # how an engine calls an effect; the page has the same (ui/rules.mjs)
OWN = "bb/"            # a picture of BuildBible as a layer names it
SET = "set/"           # a picture of the common set
SHARED: Optional[Path] = None  # the folder all projects of this computer share, named by the Studio (workbench/effects.py)
KEEP = 3               # versions of one effect
GONE_DAYS = 30         # how long an effect taken out of the library can be brought back
MOST_ROOTS, MOST_PICTURES, MOST_BYTES = 12, 4000, 20 * 1024 * 1024
FRESH = 60.0           # seconds a walk over the whole project is trusted
OWNER = "owner"
_WALKS: Dict[Tuple[str, Tuple[str, ...]], Tuple[float, Dict[str, Any]]] = {}

# What a picture is good for, by the words of its name; a catalog beside the pictures knows better.
_GOOD_FOR = [
    (r"orbit|dizzy", ["orbit3d", "billboard"]), (r"star", ["orbit3d", "burst3d"]), (r"splat|puddle|scuff|stain", ["surface3d"]),
    (r"swoosh|streak|slash|arc|recoil|wisp|trail", ["trail3d", "billboard"]),
    (r"splinter|shard|fragment|chunk|seed|clod|scrap|tuft|crumb|chip|debris", ["mesh3d", "burst3d"]),
    (r"puff|dust|drop|foam|steam|smoke|spark|bubble", ["burst3d"]), (r"impact|flash|burst|ray|splash|vibration|ring", ["billboard", "burst3d"]),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stamp(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


# ---- the file of the companion ---------------------------------------------------------------------------------------------

def _library(raw: Optional[bytes]) -> Dict[str, Any]:
    if raw is None:
        return {"schema": SCHEMA, "roots": None, "own": {}, "pictures": {}, "updated_at": None}
    try:
        data = json.loads(raw)
        roots, own, pictures = data.get("roots"), data.get("own") or {}, data.get("pictures") or {}
        good = isinstance(own, dict) and isinstance(pictures, dict) and (roots is None or isinstance(roots, list)) \
            and all(isinstance(v, dict) and isinstance(v.get("versions"), list) and v["versions"] for v in own.values()) and all(isinstance(v, dict) for v in pictures.values())
    except (ValueError, AttributeError, TypeError):
        good = False
    if not good:
        raise ValueError(f"Файл {FILE} в папке спутника повреждён: восстанови его из копии или удали")
    return {"schema": SCHEMA, "roots": roots, "own": own, "pictures": pictures, "updated_at": data.get("updated_at")}


def load(companion: Path) -> Dict[str, Any]:
    return _library(read_settled(companion / Path(*FILE.parts)))


def change(companion: Path, how: Callable[[Dict[str, Any]], Any]) -> Any:
    def dated(data: Dict[str, Any]) -> Any:
        result = how(data)
        data["updated_at"] = _now()
        return result

    return update_json_file(companion / Path(*FILE.parts), _library, dated, indent=1)


# ---- what the project has ----------------------------------------------------------------------------------------------------

def _number(words: str) -> float:
    value = float(words)
    if not math.isfinite(value):  # NaN, Infinity and 1e999 are no numbers for the page
        raise ValueError(words)
    return value


def _said(raw: Any) -> Any:
    return json.loads(raw, parse_constant=_number, parse_float=_number)


def _json(path: Path) -> Any:
    try:
        return _said(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None


def _bundle(path: Path) -> bool:
    """An archive: engines have files of their own that end in the same letters."""
    try:
        with path.open("rb") as file:
            return file.read(2) == b"PK"
    except OSError:
        return False


def _walk(product: Path, roots: Optional[List[str]]) -> Dict[str, Any]:
    """Files of effects, lists of recipes and bundles of the engine, as paths of the project."""
    base, files, recipes, packs = product.resolve(), [], [], []
    for root in roots if roots is not None else ["."]:
        try:
            start = base if root == "." else inside(product, project_path(root))
        except ValueError:
            continue
        for folder, names, held in os.walk(start):
            names[:] = sorted(n for n in names if not skipped(n))
            for name in sorted(held):
                low, path = name.lower(), Path(folder) / name
                if low.endswith(".vfx.json"):
                    files.append(path)
                elif low.endswith(("vfx", ".vfx.zip")) and _bundle(path):
                    packs.append(path)
                elif low.endswith(".json") and "recipe" in low and RECIPES.fullmatch(str((_recipes(path) or {}).get("schema"))):
                    recipes.append(path)
    told = lambda paths: list(dict.fromkeys(p.resolve().relative_to(base).as_posix() for p in paths if base in p.resolve().parents))  # noqa: E731
    return {"files": told(files), "recipes": told(recipes), "packs": told(packs)}


def survey(product: Path, roots: Optional[List[str]], fresh: bool = False) -> Dict[str, Any]:
    key = (str(product), tuple(roots) if roots is not None else ("*",))
    held = _WALKS.get(key)
    if fresh or held is None or time.monotonic() - held[0] > FRESH:
        held = _WALKS[key] = (time.monotonic(), _walk(product, roots))
    return held[1]


def _home(product: Path, folder: PurePosixPath) -> Tuple[str, str]:
    """The home of an effect that lies in ``folder`` and the folder of its pictures: one beside it or one level up, else the folder itself."""
    for base in dict.fromkeys((folder, folder.parent)):
        try:
            held = {n.name for n in os.scandir(product / Path(*base.parts)) if n.is_dir()}
        except OSError:
            continue
        # in the root of the project such a common name is the whole of its files, not the pictures of its effects
        found = next((name for name in (SPRITES if base.parts else SPRITES[:1]) if name in held), None)
        if found:
            return base.as_posix(), (base / found).as_posix()
    return folder.as_posix(), folder.as_posix()


def homes(product: Path, found: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for key in ("files", "recipes"):
        for path in found[key]:
            home, sprites = _home(product, PurePosixPath(path).parent)
            out.setdefault(home, {"id": home, "sprites": sprites, "files": [], "recipes": []})[key].append(path)
    return out


def _named(product: Path, home: Dict[str, Any]) -> List[Path]:
    """The pictures of effects that lie in the root of the project itself: those beside them and those their layers name. Everything
    under the root is the whole project, not a library of pictures."""
    effects = [_json(product / path) for path in home["files"]] + [one["effect"] for path in home["recipes"] for one in recipes(product / path)["recipes"]]
    layers = [layer for effect in effects if isinstance(effect, dict) and isinstance(effect.get("layers"), list) for layer in effect["layers"] if isinstance(layer, dict)]
    called = {layer["asset"].replace("\\", "/") for layer in layers if check.picture_fits(layer.get("asset")) and not layer["asset"].startswith((OWN, SET))}
    beside = {entry.name for entry in os.scandir(product) if entry.is_file()}
    return [product / name for name in sorted(called | beside) if name.lower().endswith(check.PICTURES) and (product / name).is_file()]


def _files_of(product: Path, home: Dict[str, Any]) -> Iterator[Path]:
    if home["sprites"] == ".":
        yield from _named(product, home)
        return
    for at, names, files in os.walk(product / home["sprites"]):
        names[:] = sorted(n for n in names if not skipped(n))
        yield from (Path(at) / name for name in sorted(files) if name.lower().endswith(check.PICTURES))


def good_for(name: str) -> List[str]:
    stem = PurePosixPath(name).stem.lower()
    return next((list(modes) for words, modes in _GOOD_FOR if re.search(words, stem)), ["billboard"])


def _modes(value: Any) -> List[str]:
    return [m for m in value if m in check.FORMAT["choices"]["renderMode"]] if isinstance(value, list) else []


def _pictures(product: Path, home: Dict[str, Any]) -> List[Dict[str, Any]]:
    folder = product / home["sprites"]
    told = _json(product / home["id"] / "library.json")
    said = told.get("assets") if isinstance(told, dict) and isinstance(told.get("assets"), dict) else {}
    out: List[Dict[str, Any]] = []
    for file in _files_of(product, home):
        path = file.relative_to(folder).as_posix()
        one = said.get(path) if isinstance(said.get(path), dict) else {}
        try:
            at = int(file.stat().st_mtime * 1000)
        except OSError:  # it went while the list was being made
            continue
        out.append({"path": path, "home": home["id"], "root": "product", "file": path if home["sprites"] == "." else f"{home['sprites']}/{path}", "name": file.stem,
                    "modes": _modes(one.get("modes")) or good_for(file.name), "at": at})
        if len(out) >= MOST_PICTURES:
            break
    return out


def _asset(companion: Path, ident: Any) -> Optional[Path]:
    if not isinstance(ident, str) or not jobs.ASSET_ID.fullmatch(ident):
        return None
    try:
        state = jobs.asset_state(companion, ident)
    except (ValueError, OSError):
        return None
    folder = companion / "assets" / ident / "revs" / state["sha"]
    return next((p for p in folder.glob("*") if p.is_file() and p.name != "meta.json"), None) if folder.is_dir() else None


def _own_pictures(companion: Path, data: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for ident, said in data["pictures"].items():
        file = _asset(companion, ident)
        if file is None or file.suffix.lower() not in check.PICTURES:
            continue
        out.append({"path": f"{OWN}{ident}{file.suffix.lower()}", "home": "", "root": "companion", "file": file.relative_to(companion).as_posix(), "asset": ident,
                    "name": said.get("title") or ident, "modes": _modes(said.get("modes")) or good_for(str(said.get("title") or ident)), "at": int(file.stat().st_mtime * 1000),
                    **({"gone": True} if said.get("gone") else {})})
    return out


# ---- the common set ------------------------------------------------------------------------------------------------------------

def shelves() -> List[Tuple[str, Path]]:
    """The shelves of the common set and the roots the server gives their files under (``connected_routes``): what this computer keeps for
    all its projects goes before what comes with BuildBible."""
    return [(root, base / FOLDER) for root, base in (("bb-shared", SHARED), ("bb-catalog", BUILTIN.parent)) if base is not None and (base / FOLDER).is_dir()]


def _common_recipes() -> List[Path]:
    return [*(shelf / "recipes.json" for root, shelf in shelves() if root == "bb-shared"), BUILTIN, *(shelf / "recipes.json" for root, shelf in shelves() if root == "bb-catalog")]


def _common_pictures() -> List[Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for root, shelf in shelves():
        told = (_recipes(shelf / "recipes.json") or {}).get("pictures")
        for file in sorted((shelf / "pictures").glob("*")):
            if file.suffix.lower() not in check.PICTURES or file.name in out or not file.is_file():
                continue
            said = told.get(file.name) if isinstance(told, dict) and isinstance(told.get(file.name), dict) else {}
            out[file.name] = {"path": f"{SET}{file.name}", "home": "", "root": root, "file": f"{FOLDER}/pictures/{file.name}", "name": str(said.get("title") or file.stem),
                              "modes": _modes(said.get("modes")) or good_for(file.name), "at": int(file.stat().st_mtime * 1000)}
    return list(out.values())


# ---- recipes -------------------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=16)
def _read_recipes(path: str, _state: Tuple[int, int]) -> Any:
    return _json(Path(path))


def _recipes(path: Path) -> Optional[Dict[str, Any]]:
    """The words of a file of recipes; read once for a state of the file."""
    try:
        info = path.stat()
        data = _read_recipes(str(path), (info.st_mtime_ns, info.st_size)) if info.st_size <= MOST_BYTES else None
    except OSError:
        return None
    return data if isinstance(data, dict) else None


def recipes(path: Path) -> Dict[str, Any]:
    """A list of recipes in one shape: ``{actions, materials, recipes: [{id, title, about, action, materials, at, effect, surface}]}``."""
    data = _recipes(path) or {}
    words = lambda key: {k: v for k, v in data[key].items() if isinstance(v, str)} if isinstance(data.get(key), dict) else {}  # noqa: E731
    several = lambda value: value if isinstance(value, list) else []  # noqa: E731
    out, seen = [], set()
    for one in several(data.get("recipes")):
        effect = one.get("effect") or one.get("project") if isinstance(one, dict) else None
        ident = one.get("id") if isinstance(effect, dict) else None
        if not isinstance(ident, str) or not ident or ident in seen:
            continue
        seen.add(ident)
        preview = one.get("preview") if isinstance(one.get("preview"), dict) else {}
        at = one.get("at", one.get("previewTime", 0.25))
        out.append({"id": ident, "title": str(one.get("title") or ident), "about": str(one.get("about") or one.get("description") or ""), "action": str(one.get("action") or ""),
                    "materials": [str(m) for m in several(one.get("materials"))], "at": at if isinstance(at, (int, float)) and not isinstance(at, bool) else 0.25, "effect": effect,
                    "surface": [str(i) for i in several(one.get("surface")) or several(preview.get("surfaceLayers"))]})
    return {"actions": words("actions"), "materials": words("materials"), "recipes": out}


# ---- the whole library ----------------------------------------------------------------------------------------------------------

def _name(path: str) -> str:
    return PurePosixPath(path).name.split(".")[0]


def made_for(product: Path, found: Dict[str, Any]) -> Dict[str, str]:
    """How the project's own engine wants its effects: the family of the format and the ending of a bundle, seen on what it already has."""
    for path in found["packs"]:
        family = check.family_of(str((_packed(product / path) or {}).get("schema", "")))
        if family:
            return {"family": family, "suffix": ".vfx.zip" if path.lower().endswith(".vfx.zip") else PurePosixPath(path).suffix}
    for path in found["files"]:
        told = _json(product / path)
        family = check.family_of(told.get("schema")) if isinstance(told, dict) else ""
        if family:
            return {"family": family, "suffix": ".vfx.zip"}
    return {"family": check.OWN_FAMILY, "suffix": ".vfx.zip"}


def _packed(path: Path) -> Optional[Dict[str, Any]]:
    """The effect inside a bundle of the engine."""
    try:
        with zipfile.ZipFile(path) as pack:
            name = _said(pack.read("bundle.json")).get("projectFile", "project.vfx.json")
            if pack.getinfo(name).file_size > MOST_BYTES:
                return None
            effect = _said(pack.read(name))
    except (OSError, ValueError, KeyError, AttributeError, TypeError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error):  # damaged, locked or no bundle at all
        return None
    return effect if isinstance(effect, dict) else None


def listing(product: Path, companion: Path, fresh: bool = False) -> Dict[str, Any]:
    data = load(companion)
    found = survey(product, data["roots"], fresh)
    places = homes(product, found)
    packs = {_name(path): path for path in found["packs"]}
    actions, materials, ready, taken = {}, {}, [], set()
    for home, path in [*((home["id"], product / path) for home in places.values() for path in home["recipes"]), *(("", path) for path in _common_recipes())]:
        told = recipes(path)
        actions.update({k: v for k, v in told["actions"].items() if k not in actions})
        materials.update({k: v for k, v in told["materials"].items() if k not in materials})
        for one in told["recipes"]:
            if one["id"] in taken:  # the project's own recipe of the same name goes before the general one
                continue
            taken.add(one["id"])
            ready.append({"key": f"recipe:{home}:{one['id']}", "home": home, **{k: one[k] for k in ("id", "title", "about", "action", "materials", "at")},
                          **({"packed": packs[one["id"]]} if one["id"] in packs else {})})
    # Templates share the versioned library, but opening one always starts a copy.
    sources = sources_of(companion, temp=False)
    templates = []
    for ident, kept in data["own"].items():
        meta = kept.get("recipe")
        if not meta or kept.get("gone") or meta["source_id"] not in sources:
            continue
        category = "source:" + meta["source_id"]
        actions[category] = "Рецепты · " + sources[meta["source_id"]].name
        templates.append({"key": f"template:{ident}", "id": "template:" + ident,
                          "title": kept["title"], "home": kept["home"], "action": category,
                          "materials": [], **meta})
    ready[:0] = templates
    own = [{"key": f"own:{ident}", "id": ident, "title": kept.get("title") or ident, "name": kept.get("name") or ident, "home": kept.get("home") or "", "at": kept["versions"][-1].get("at"), "by": kept["versions"][-1].get("by"),
            "version": kept["versions"][-1].get("v"), **({"from": kept["from"]} if kept.get("from") else {}), **({"packed": packs[kept["name"]]} if kept.get("name") in packs else {})}
           for ident, kept in data["own"].items() if not kept.get("gone") and not kept.get("recipe")]
    files = [{"key": f"file:{path}", "title": _name(path), "home": home["id"], "file": path, "at": _stamp(product / path), **({"packed": packs[_name(path)]} if _name(path) in packs else {})}
             for home in places.values() for path in home["files"] if (product / path).is_file()]
    if "pictures" not in found:  # as old as the walk itself: a big folder is not gone through at every opening
        found["pictures"] = [p for home in places.values() for p in _pictures(product, home)]
    return {"own": sorted(own, key=lambda e: str(e["at"]), reverse=True), "files": files, "recipes": ready, "actions": actions, "materials": materials,
            "pictures": [*_own_pictures(companion, data), *found["pictures"], *_common_pictures()],
            "homes": [{"id": home["id"], "sprites": home["sprites"]} for home in places.values()], "roots": data["roots"], "engine": made_for(product, found)}


# ---- one effect -------------------------------------------------------------------------------------------------------------------

def _version_file(companion: Path, ident: str, version: Any) -> Path:
    return companion / FOLDER / ident / f"v{version}.vfx.json"


def _kept(data: Dict[str, Any], ident: Any) -> Dict[str, Any]:
    if not isinstance(ident, str) or not IDENT.fullmatch(ident) or ident not in data["own"] or data["own"][ident].get("gone"):
        raise ValueError("Такого эффекта в библиотеке уже нет")
    return data["own"][ident]


def opened(product: Path, companion: Path, key: Any, version: Any = None) -> Dict[str, Any]:
    """One effect of the library, whole: what to play and where it comes from."""
    kind, _, rest = str(key or "").partition(":")
    data = load(companion)
    found = survey(product, data["roots"])
    told: Dict[str, Any]
    if kind in ("template", "own"):
        kept = _kept(data, rest)
        meta = kept.get("recipe")
        if kind == "template":
            if not meta or meta["source_id"] not in sources_of(companion, temp=False):
                raise ValueError("Нет такого рецепта в доступных источниках")
        elif meta:
            raise ValueError("Откройте шаблон через список рецептов")
        chosen = next((v for v in kept["versions"] if v.get("v") == version), None) if version is not None else kept["versions"][-1]
        effect = _json(_version_file(companion, rest, chosen["v"])) if chosen else None
        if effect is None:
            raise ValueError("Этой версии эффекта уже нет")
        told = {"title": kept.get("title") or rest, "home": kept.get("home") or "", "from": kept.get("from")}
        if meta:
            told.update(recipe=rest, recipe_version=chosen["v"], **meta)
        else:
            told.update(id=rest, version=chosen["v"], versions=kept["versions"][::-1])
    elif kind == "file":
        path = project_path(rest)
        file = inside(product, path)
        if not path.name.lower().endswith(".vfx.json") or not file.is_file():
            raise FileNotFoundError("Такого файла эффекта в проекте нет")
        effect = _json(file)
        told = {"title": _name(rest), "home": _home(product, path.parent)[0], "file": rest}
    elif kind == "recipe":
        home, _, ident = rest.rpartition(":")
        lists = [product / path for path in homes(product, found).get(home, {}).get("recipes", [])] if home else _common_recipes()
        one = next((r for path in lists for r in recipes(path)["recipes"] if r["id"] == ident), None)
        if one is None:
            raise FileNotFoundError("Такого рецепта уже нет")
        effect = one["effect"]
        told = {"title": one["title"], "home": home, "recipe": ident, "about": one["about"], "at": one["at"], "surface": one["surface"]}
    else:
        raise ValueError("Не сказано, какой эффект открыть")
    effect = check.read(effect)
    name = effect.get("name") if kind != "file" else told["title"]
    pack = next((path for path in found["packs"] if _name(path) == (told.get("recipe") or name)), None)
    if pack:
        inner = _packed(product / pack)
        try:
            told["packed"] = {"path": pack, "same": bool(inner) and check.same(inner, effect)}
        except ValueError:
            told["packed"] = {"path": pack, "same": False}
    return {"key": key, **told, "effect": effect}


def _title(value: Any) -> str:
    title = " ".join(str(value or "").split())
    if not title or len(title) > 80:
        raise ValueError("Назови эффект: до 80 знаков")
    return title


def engine_name(said: Any, title: str) -> str:
    """How the engine calls an effect: as it was said when that can be a name of a file, else by the title."""
    return said if isinstance(said, str) and NAME.fullmatch(said) else latin(title, "_")[:60] or "effect"


def free_of_devices(name: str) -> str:
    """Windows keeps some names for devices: a file cannot be called so, whatever its ending."""
    device = DEVICE_NAME.match(name)
    return f"{device[1]}_{name[len(device[1]):]}" if device else name


def save(product: Path, companion: Path, payload: Dict[str, Any], by: str = OWNER) -> Dict[str, Any]:
    """The next version of an effect made here, or (without ``id``) a new one. ``base`` is the version that was open: what somebody has saved
    meanwhile is not written over in silence. An agent never saves over a version of the owner. ``recipe`` makes a template of it; with the
    ``id`` of a template that is the template's next version."""
    title, ident = _title(payload.get("title")), payload.get("id") or None
    effect = check.read(payload.get("effect"))
    recipe = payload.get("recipe")
    if recipe is not None:
        if not isinstance(recipe, dict):
            raise ValueError("Создайте отдельный рецепт")
        source, about, at = recipe.get("source_id"), recipe.get("about"), recipe.get("at")
        if not isinstance(source, str) or source not in sources_of(companion, temp=False):
            raise ValueError("Неизвестный источник рецепта")
        if not isinstance(about, str) or not about.strip() or len(about) > 250:
            raise ValueError("Опишите рецепт в пределах 250 знаков")
        if type(at) not in (int, float) or not 0 <= at <= effect["duration"]:
            raise ValueError("Кадр рецепта за пределами эффекта")
        recipe = {"source_id": source, "about": about.strip(), "at": at}
    name = str(payload.get("name") or "") or engine_name(None, title)
    if not NAME.fullmatch(name):
        raise ValueError("Имя для движка — латинские буквы, цифры, точка, дефис и подчёркивание")
    home = payload.get("home") or ""
    lib = load(companion)
    found = survey(product, lib["roots"])
    if home and home not in homes(product, found):
        raise ValueError("Папки, откуда эффект берёт картинки, в проекте уже нет")
    effect.update(name=name, schema=check.schema_of(made_for(product, found)["family"], effect))
    missing = sorted({one["asset"] for one in effect["layers"] if one["asset"] and picture_file(product, companion, home, one["asset"]) is None})
    if missing:
        raise ValueError("Нет картинок: " + ", ".join(missing[:5]))

    def put(data: Dict[str, Any]) -> Dict[str, Any]:
        if ident:
            if data["own"].get(str(ident), {}).get("gone"):
                raise jobs.Conflict("Пока эффект был открыт, его убрали из библиотеки. Сохрани свой как новый")
            kept = _kept(data, ident)
            if kept.get("recipe") and recipe is None:  # a template gets its next version only when that is asked for in so many words
                raise ValueError("Сохраните рецепт отдельным эффектом")
            if recipe and not kept.get("recipe"):
                raise ValueError("Создайте отдельный рецепт")
            last, into = kept["versions"][-1], ident
            if by != OWNER and last.get("by") == OWNER:
                raise ValueError("Последнюю версию сохранил владелец. Сохрани свою отдельно, без id")
            if last["v"] != payload.get("base"):
                raise jobs.Conflict(f"Пока эффект был открыт, появилась версия {last['v']}. Открой её или сохрани свою как новый эффект")
        else:
            want = free_of_devices(re.sub(r"[^a-z0-9_-]+", "-", name.lower())[:56].strip("-_") or "effect")
            into, n = want, 2
            while into in data["own"] or (companion / FOLDER / into).exists():
                into, n = f"{want}-{n}", n + 1
            kept = data["own"][into] = {"versions": [], **({"from": payload["from"]} if isinstance(payload.get("from"), str) and len(payload["from"]) <= 400 else {})}
        number = kept["versions"][-1]["v"] + 1 if kept["versions"] else 1
        file = _version_file(companion, into, number)
        file.parent.mkdir(parents=True, exist_ok=True)
        draft = file.with_suffix(".draft")
        draft.write_text(json.dumps(effect, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(draft, file)
        if recipe:
            kept["recipe"] = recipe
        kept.update(title=title, name=name, home=home)
        kept["versions"].append({"v": number, "by": by, "at": _now()})
        for old in kept["versions"][:-KEEP]:
            _version_file(companion, into, old["v"]).unlink(missing_ok=True)
        kept["versions"] = kept["versions"][-KEEP:]
        key = f"template:{into}" if recipe else f"own:{into}"
        return {"id": into, "key": key, "title": title, "name": name, "version": number, "versions": kept["versions"][::-1]}

    return change(companion, put)


def remove(companion: Path, ident: Any) -> Dict[str, Any]:
    """The effect leaves the library; for thirty days it can be brought back."""
    def drop(data: Dict[str, Any]) -> Dict[str, Any]:
        _kept(data, ident)["gone"] = _now()
        long_ago = (datetime.now(timezone.utc) - timedelta(days=GONE_DAYS)).isoformat(timespec="seconds")
        for one in [i for i, kept in data["own"].items() if kept.get("gone") and kept["gone"] < long_ago and IDENT.fullmatch(i)]:
            shutil.rmtree(companion / FOLDER / one, ignore_errors=True)
            del data["own"][one]
        return {"id": ident}

    return change(companion, drop)


def restore(companion: Path, ident: Any) -> Dict[str, Any]:
    def back(data: Dict[str, Any]) -> Dict[str, Any]:
        if data["own"].get(str(ident), {}).pop("gone", None) is None:
            raise ValueError("Возвращать нечего")
        return {"id": ident}

    return change(companion, back)


def set_roots(product: Path, companion: Path, roots: Any) -> Dict[str, Any]:
    """Folders of the project to look for effects in; null — the whole of it."""
    if roots is not None:
        if not isinstance(roots, list) or not roots or len(roots) > MOST_ROOTS:
            raise ValueError(f"Папок — от одной до {MOST_ROOTS}")
        roots = list(dict.fromkeys(project_path(r).as_posix() for r in roots))
        for root in roots:
            if not inside(product, project_path(root)).is_dir():
                raise ValueError(f"Нет такой папки в проекте: {root}")
    change(companion, lambda data: data.update(roots=roots))
    return listing(product, companion, fresh=True)


# ---- pictures ------------------------------------------------------------------------------------------------------------------------

def picture_file(product: Path, companion: Path, home: str, asset: str) -> Optional[Path]:
    """The file of a picture a layer names; None when there is none."""
    if not check.picture_fits(asset):
        return None
    path = PurePosixPath(asset.replace("\\", "/"))
    if path.parts[0] == OWN[:-1]:
        file = _asset(companion, path.stem) if len(path.parts) == 2 else None
        return file if file and file.suffix.lower() == path.suffix.lower() else None
    if path.parts[0] == SET[:-1]:
        return next((file for _, shelf in shelves() for file in [shelf / "pictures" / path.name] if file.is_file()), None) if len(path.parts) == 2 else None
    if not home:
        return None
    try:
        place = project_path(home) if home != "." else PurePosixPath(".")
        file = inside(product, PurePosixPath(_sprites(product, place)) / path)
    except ValueError:
        return None
    return file if file.is_file() else None


def _sprites(product: Path, home: PurePosixPath) -> str:
    return _home(product, home)[1]


def add_picture(companion: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """A picture brought by hand (it lies among the files in work already) joins the pictures of effects."""
    ident = payload.get("asset")
    file = _asset(companion, ident)
    if file is None or file.suffix.lower() not in check.PICTURES:
        raise ValueError("Для слоя нужна картинка PNG или WebP, лучше с прозрачностью")
    title = " ".join(str(payload.get("title") or ident).split())[:80]
    modes = _modes(payload.get("modes"))

    def put(data: Dict[str, Any]) -> Dict[str, Any]:
        data["pictures"][ident] = {"title": title, **({"modes": modes} if modes else {})}
        return next(p for p in _own_pictures(companion, {"pictures": {ident: data["pictures"][ident]}}))

    return change(companion, put)


def remove_picture(companion: Path, ident: Any) -> Dict[str, Any]:
    """The picture leaves the list; an effect that is made of it still plays."""
    def drop(data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(ident, str) or ident not in data["pictures"]:
            raise ValueError("Этой картинки в списке уже нет")
        data["pictures"][ident]["gone"] = True
        return {"asset": ident}

    return change(companion, drop)
