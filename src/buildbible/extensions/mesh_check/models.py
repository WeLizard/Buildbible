"""The project's models for «Проверка модели»: where they are, which object card each belongs to, its texture set and
the last measurement, put together with the project's polygon budget.

The project is only read. The owner's choices (the rules file, the model folders, the name of a card file, which
budget tier each kind of object takes) and the measurements live in the companion under ``mesh-check/``.

A card is a JSON file named ``card.json`` (the name is a setting): the nearest one in the model's folder or above
it, so the check scenes kept deep in a character's folder belong to that character; its fields ``id``, ``name``, ``kind``, ``game_role`` (or ``role``) and ``size_m`` ([x, y, z], metres) are read.
Models without a card are grouped by their folder and get no budget tier until the owner chooses one for them
(kind ``-``).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote

from ...onboarding.viewer_files import entry_linked
from ...storage.safe_io import read_settled, update_json_file
from ..workbench.folders import inside, project_path, skipped
from . import budget, materials

SCHEMA = "bb.mesh-check/1"
SETTINGS = PurePosixPath("mesh-check/settings.json")
MEASURES = PurePosixPath("mesh-check/measures.json")
MODEL_EXT = (".glb", ".gltf", ".fbx", ".obj", ".blend")
TRIANGLE_FORMATS = {"glb", "gltf"}  # formats that keep no quads
IMAGE_EXT = materials.IMAGE_EXT
CARD_NAME = "card.json"
CARD_NAME_RE = re.compile(r"^[\w.-]{1,60}\.json$")
MAX_CARD_BYTES = 512 * 1024
MAX_MODELS = 3000
MAX_ROOTS = 24
MAX_DEPTH = 10
SEARCH_DEPTH = 6  # how deep cards and the rules file are looked for when the owner chose nothing
WORD = re.compile(r"^[\w.-]{1,40}$")
KIND_RE = re.compile(r"^[\w.-]{1,40}(:[\w.-]{1,40})?$")
SCALE_TOLERANCE = 1.25  # model and card sides differing more than this are pointed out
MAX_GLTF_JSON = 16 * 1024 * 1024


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _settings(raw: Optional[bytes]) -> Dict[str, Any]:
    """The owner's choices out of their file; a damaged file is refused, or the next change would drop all of them."""
    try:
        data = json.loads(raw) if raw is not None else {}
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        raise ValueError(f"Файл настроек {SETTINGS} в папке спутника повреждён: восстанови его из копии или удали") from None
    roots = data.get("roots") if isinstance(data.get("roots"), list) else None
    kinds = data.get("kinds") if isinstance(data.get("kinds"), dict) else {}
    card = data.get("card_name") if isinstance(data.get("card_name"), str) and CARD_NAME_RE.match(data["card_name"]) else None
    return {"rules": data.get("rules") if isinstance(data.get("rules"), str) else None, "roots": roots,
            "card_name": card, "kinds": {str(k): str(v) for k, v in kinds.items()}}


def load_settings(companion: Path) -> Dict[str, Any]:
    return _settings(read_settled(companion / Path(*SETTINGS.parts)))


def save_settings(product: Path, companion: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Change the given settings; a key given as null goes back to «найти самой»."""
    data: Dict[str, Any] = {}
    if "rules" in payload:
        value = payload["rules"]
        if value is not None:
            path = inside(product, project_path(value))
            if not path.is_file():
                raise ValueError(f"В проекте нет файла {value}")
            budget.load(path)  # a file that is not a rules file is refused now, not on every reading
            value = project_path(value).as_posix()
        data["rules"] = value
    if "roots" in payload:
        value = payload["roots"]
        if value is not None:
            if not isinstance(value, list) or not 0 < len(value) <= MAX_ROOTS:
                raise ValueError(f"Папки моделей — список от 1 до {MAX_ROOTS} путей")
            roots = []
            for item in value:
                if isinstance(item, str) and item.strip() in (".", "/"):
                    roots.append(".")  # the whole project
                    continue
                rel = project_path(item)
                if not inside(product, rel).is_dir():
                    raise ValueError(f"В проекте нет папки {item}")
                roots.append(rel.as_posix())
            value = list(dict.fromkeys(roots))
        data["roots"] = value
    if "card_name" in payload:
        value = payload["card_name"]
        if value is not None and (not isinstance(value, str) or not CARD_NAME_RE.match(value)):
            raise ValueError("Имя файла карточки — например card.json")
        data["card_name"] = value
    if "kinds" in payload:
        value = payload["kinds"]
        if not isinstance(value, dict) or len(value) > 200:
            raise ValueError("Выбор уровней — словарь «вид объекта → уровень»")
        kinds = {}
        for key, tier in value.items():
            if not isinstance(key, str) or not KIND_RE.match(key) or not isinstance(tier, str) or not KIND_RE.match(tier):
                raise ValueError(f"Вид «{key}» → уровень «{tier}»: латиница, цифры, точка, дефис")
            kinds[key] = tier
        data["kinds"] = kinds
    update_json_file(companion / Path(*SETTINGS.parts), _settings,
                     lambda kept: kept.update(schema=SCHEMA, **data, updated_at=_now()), indent=1)
    return overview(product, companion)


def _walk(base: Path, depth: int):
    """(folder, file names) of the project down to ``depth``, passing by tool caches, hidden and old folders. A link or a
    junction may lead out of the project: it is not followed."""
    stack: List[Tuple[Path, int]] = [(base, 0)]
    while stack:
        folder, level = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        files = sorted(e.name for e in entries if e.is_file(follow_symlinks=False) and not entry_linked(e))
        yield folder, files
        if level < depth:
            dirs = sorted((e.name for e in entries
                           if e.is_dir(follow_symlinks=False) and not skipped(e.name) and not entry_linked(e)),
                          key=str.lower, reverse=True)
            stack.extend((folder / name, level + 1) for name in dirs)


def _is_rules(path: Path) -> bool:
    try:
        budget.load(path)
    except (OSError, ValueError):
        return False
    return True


def _places(product: Path, settings: Dict[str, Any], budgeted: bool = True) -> Tuple[Optional[str], List[str]]:
    """The rules file and the folders of the models: the owner's choice, else what one walk over the project finds. The rules —
    a JSON file with «budget» in its name and budget tiers inside (not looked for when they are not ``budgeted``); the folders —
    the top ones holding object cards, or the whole project."""
    rules, roots = settings["rules"], settings["roots"]
    if roots is not None and (rules is not None or not budgeted):
        return rules, roots
    base, card_name, tops = product.resolve(), settings["card_name"] or CARD_NAME, set()
    for folder, files in _walk(base, SEARCH_DEPTH):
        if card_name in files and folder != base:
            tops.add(folder.relative_to(base).parts[0])
        if rules is None:
            name = next((n for n in files if n.lower().endswith(".json") and "budget" in n.lower() and _is_rules(folder / n)), None)
            rules = (folder / name).relative_to(base).as_posix() if name else None
            if name and roots is not None:
                break
    return rules, roots if roots is not None else sorted(tops, key=str.lower)[:MAX_ROOTS] or ["."]


def _models(product: Path, roots: List[str]) -> List[Path]:
    base = product.resolve()
    out: List[Path] = []
    for root in roots:
        try:
            folder = base if root == "." else inside(product, project_path(root))
        except ValueError:
            continue
        if not folder.is_dir():
            continue
        for where, files in _walk(folder, MAX_DEPTH):
            for name in files:
                if name.lower().endswith(MODEL_EXT):
                    out.append(where / name)
                    if len(out) >= MAX_MODELS:
                        return out
    return sorted(set(out), key=lambda p: p.as_posix().lower())


def _card(base: Path, model: Path, card_name: str, cache: Dict[Path, Optional[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    folder = model.parent
    while True:  # the nearest card above the model, up to the project's folder
        if base not in (folder, *folder.parents):
            return None
        if folder not in cache:
            path = folder / card_name
            card = None
            try:
                if path.is_file() and path.stat().st_size <= MAX_CARD_BYTES:
                    data = json.loads(path.read_text(encoding="utf-8-sig"))
                    if isinstance(data, dict):
                        # A role is a short word (npc, playable); a sentence in that field describes, it does not sort.
                        role = next((v for v in (data.get("game_role"), data.get("role"))
                                     if isinstance(v, str) and WORD.match(v)), "")
                        kind = data.get("kind") if isinstance(data.get("kind"), str) and WORD.match(data["kind"]) else ""
                        card = {"path": path.relative_to(base).as_posix(), "folder": folder.relative_to(base).as_posix(),
                                "id": str(data.get("id") or folder.name), "name": str(data.get("name") or folder.name),
                                "kind": kind, "role": role,
                                "size_m": data.get("size_m") if budget.largest(data.get("size_m")) else None}
            except (OSError, ValueError):
                card = {"path": path.relative_to(base).as_posix(), "folder": folder.relative_to(base).as_posix(),
                        "id": folder.name, "name": folder.name, "kind": "", "role": "", "size_m": None,
                        "error": "карточка не читается как JSON"}
            cache[folder] = card
        if cache[folder] is not None:
            return cache[folder]
        if folder == base:
            return None
        folder = folder.parent
    return None


def _stem(name: str) -> str:
    return materials.normalize(materials.split_name(name)["stem"])


def texture_set(folder: Path, model_stem: str, model_stems: List[str], base: Path) -> Dict[str, Any]:
    """The pictures beside a model sorted into PBR slots by their names, and how many channels they close.

    With several models in a folder a picture belongs to the model whose name it starts with (the longest one)."""
    own: List[Dict[str, Any]] = []
    mine = _stem(model_stem + ".x")
    try:
        written = {e.name: e.stat().st_mtime_ns for e in os.scandir(folder) if e.is_file() and e.name.lower().endswith(IMAGE_EXT)}
    except OSError:
        written = {}
    for name in sorted(written):
        stem = _stem(name)
        if len(model_stems) > 1:
            owners = [s for s in model_stems if stem == s or stem.startswith(s + "_")]
            if max(owners, key=len, default=None) != mine:
                continue
        found = materials.classify(name, model_stem)
        found.update(path=(folder / name).relative_to(base).as_posix(), stamp=f"{written[name]:x}")
        own.append(found)
    slots: Dict[str, str] = {}
    for item in own:
        if item.get("target") == "map" and item.get("slot") and item.get("confidence") in ("exact", "short"):
            slots.setdefault(item["slot"], item["path"])
    cover = materials.coverage(slots)
    return {"files": own, "slots": slots, "coverage": cover}


def _measures(raw: Optional[bytes]) -> Dict[str, Any]:
    """Measurements are a cache: a damaged file is measured again."""
    try:
        entries = json.loads(raw).get("entries") if raw is not None else None
    except (ValueError, AttributeError):
        entries = None
    return {"schema": SCHEMA, "entries": entries if isinstance(entries, dict) else {}}


def load_measures(companion: Path) -> Dict[str, Any]:
    return _measures(read_settled(companion / Path(*MEASURES.parts)))["entries"]


def save_measures(companion: Path, found: Dict[str, Dict[str, Any]]) -> None:
    """Add measurements by the model's path; older ones of the same files are replaced."""
    def change(kept: Dict[str, Any]) -> None:
        kept["entries"].update(found)
        kept["updated_at"] = _now()

    update_json_file(companion / Path(*MEASURES.parts), _measures, change, indent=1)


def _gltf_parts(path: Path) -> str:
    """The size and change time of a .gltf's own geometry files (``buffers``), which hold its mesh."""
    try:
        if path.stat().st_size > MAX_GLTF_JSON:
            return ""
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    parts = []
    for buffer in data.get("buffers") or [] if isinstance(data, dict) else []:
        uri = buffer.get("uri") if isinstance(buffer, dict) else None
        if not isinstance(uri, str) or uri.startswith("data:") or "://" in uri:
            continue
        target = path.parent / unquote(uri)
        try:
            st = target.stat()
            parts.append(f"{uri}:{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            parts.append(f"{uri}:missing")
    return "|".join(parts)


def signature(path: Path) -> Dict[str, Any]:
    """What a measurement is valid for: the file's size and change time, and a .gltf's geometry files."""
    stat = path.stat()
    sig: Dict[str, Any] = {"bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    if path.suffix.lower() == ".gltf":
        sig["parts"] = _gltf_parts(path)
    return sig


def stamp(sig: Dict[str, Any]) -> str:
    """One word for this state of the file: the page opens the model anew when it is another."""
    return hashlib.blake2s(json.dumps(sig, sort_keys=True).encode("utf-8"), digest_size=6).hexdigest()


def fresh(measure: Any, sig: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The measurement, if the file has not changed since; else None."""
    if isinstance(measure, dict) and all(measure.get(k) == v for k, v in sig.items()):
        return measure
    return None


def _scale(card_size: Any, measure: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The model's largest side against the card's: pointed out when they differ by more than a quarter."""
    card = budget.largest(card_size)
    model = budget.largest((measure or {}).get("dimensions"))
    if not card or not model:
        return None
    ratio = model / card
    return {"model_m": round(model, 3), "card_m": round(card, 3), "ratio": round(ratio, 3),
            "off": not 1 / SCALE_TOLERANCE <= ratio <= SCALE_TOLERANCE}


def model_paths(product: Path, companion: Path) -> List[str]:
    """Every model of the chosen (or found) folders, relative to the project."""
    _, roots = _places(product, load_settings(companion), budgeted=False)
    base = product.resolve()
    return [p.relative_to(base).as_posix() for p in _models(product, roots)]


def overview(product: Path, companion: Path) -> Dict[str, Any]:
    """Objects with their models, cards, budget tiers, measurements, texture sets and what is wrong."""
    settings = load_settings(companion)
    base = product.resolve()
    card_name = settings["card_name"] or CARD_NAME
    rules_path, roots = _places(product, settings)
    rules: Optional[Dict[str, Any]] = None
    rules_error = None
    if rules_path:
        try:
            rules = budget.load(inside(product, project_path(rules_path)))
        except (OSError, ValueError) as exc:
            rules_error = str(exc)
    files = _models(product, roots)
    measures = load_measures(companion)
    cards: Dict[Path, Optional[Dict[str, Any]]] = {}
    stems_by_folder: Dict[Path, List[str]] = {}
    for path in files:
        stems_by_folder.setdefault(path.parent, [])
        stem = _stem(path.name)
        if stem not in stems_by_folder[path.parent]:
            stems_by_folder[path.parent].append(stem)

    objects: Dict[str, Dict[str, Any]] = {}
    for path in files:
        rel = path.relative_to(base).as_posix()
        card = _card(base, path, card_name, cards)
        key = card["folder"] if card else path.parent.relative_to(base).as_posix()
        obj = objects.get(key)
        if obj is None:
            obj = objects[key] = {
                "key": key, "name": card["name"] if card else (path.parent.name if path.parent != base else product.name),
                "card": card, "kind": card["kind"] if card else "", "role": card["role"] if card else "", "models": []}
        sig = signature(path)
        measure = fresh(measures.get(rel), sig)
        obj["models"].append({
            "path": rel, "name": PurePosixPath(rel).relative_to(key).as_posix() if rel.startswith(key + "/") else path.name,
            "format": path.suffix.lower()[1:], "bytes": sig["bytes"], "stamp": stamp(sig),
            "measure": measure, "stale": measure is None and rel in measures,
            "textures": texture_set(path.parent, path.stem, stems_by_folder[path.parent], base)})

    counts = {"objects": len(objects), "models": len(files), "measured": 0, "over": 0, "ok": 0, "under": 0, "none": 0,
              "scale_off": 0}
    kinds_seen: Dict[str, int] = {}
    for obj in objects.values():
        for key in ({budget.kind_key(obj["kind"], obj["role"]), obj["kind"]} if obj["card"] else {budget.NO_CARD}):
            if key:
                kinds_seen[key] = kinds_seen.get(key, 0) + 1
        card_size = obj["card"]["size_m"] if obj["card"] else None
        kind = obj["kind"] if obj["card"] else budget.NO_CARD
        if rules:
            tier = budget.choose(rules, settings["kinds"], kind, obj["role"], card_size)
            if tier.get("options"):
                # No size on the card: each model is placed by its own measured size (a big test scene in the
                # folder must not lend its tier to the object's model).
                tier = {**tier, "why": "в карточке нет габарита: уровень — по габариту каждой модели"}
        else:
            tier = {"tier": None, "why": rules_error or "в проекте не найден файл бюджетов"}
        obj["tier"] = tier
        for model in obj["models"]:
            measure = model["measure"]
            own = tier
            if rules and tier.get("options"):
                own = budget.choose(rules, settings["kinds"], kind, obj["role"], None, (measure or {}).get("dimensions"))
            model["tier"] = own
            model["verdict"] = budget.verdict(own, rules["counts"], measure or {},
                                              triangles_only=model["format"] in TRIANGLE_FORMATS) if rules else \
                {"state": "none", "text": tier["why"]}
            model["scale"] = _scale(card_size, measure)
            if measure:
                counts["measured"] += 1
            counts[model["verdict"]["state"]] += 1
            if model["scale"] and model["scale"]["off"]:
                counts["scale_off"] += 1
    return {
        "schema": SCHEMA,
        "rules": {"path": rules_path, "chosen": settings["rules"] is not None, "error": rules_error,
                  **({k: rules[k] for k in ("unit", "counts", "status", "note")} if rules else {}),
                  "tiers": list(rules["tiers"].values()) if rules else []},
        "roots": roots, "roots_chosen": settings["roots"] is not None,
        "card_name": card_name, "card_name_chosen": settings["card_name"] is not None,
        "kinds": settings["kinds"], "kinds_seen": [{"key": k, "count": n} for k, n in sorted(kinds_seen.items())],
        "objects": sorted(objects.values(), key=lambda o: o["key"].lower()),
        "counts": counts, "slots": materials.SLOTS, "limit": len(files) >= MAX_MODELS,
    }
