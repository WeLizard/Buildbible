"""What a thing is by its name, and the warehouse of a map: everything that can be put on it, once each, with its picture.

The rules are data: ``catalog/world_things.json`` - kinds of things with their words, sizes and places, kinds of rooms with what
belongs in them. A project adds its own in ``world/thing_rules.json`` of its companion. The things themselves come from the engine: the
catalog of the scene's dump and the one of a house's plan. A pack usually keeps every thing twice, the model and the prefab made
of it: here they are one thing, the prefab goes to the scene and the picture is taken of the model.
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ...onboarding import world_map as wm

CATALOG = Path(__file__).resolve().parents[4] / "catalog" / "world_things.json"
OWN = "thing_rules.json"
PLACES = ("wall", "corner", "middle", "around", "beside", "before", "on", "border", "free")
OTHER = "other"
_TAG = re.compile(r"^\(\w+\)|[_ .-]?prefab$", re.IGNORECASE)   # «(Prb)Desk2», «Grass_02_Prefab»: how packs mark the same thing in two forms
Rules = Dict[str, Any]


def load(companion: Optional[Path] = None) -> Rules:
    rules = json.loads(CATALOG.read_text(encoding="utf-8"))
    path = wm.world_root(companion) / OWN if companion is not None else None
    if path is not None and path.is_file():
        try:
            own = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise wm.WorldError(f"Правила вещей проекта не читаются: {path.name}") from None
        for part in ("families", "things", "rooms"):
            if isinstance(own.get(part), dict):   # the project's own words come before the common ones
                rules[part] = {**own[part], **{k: v for k, v in rules[part].items() if k not in own[part]}}
    for name, t in rules["things"].items():
        if t.get("at") and (t["at"] not in PLACES or len(t.get("size") or []) != 3):
            raise wm.WorldError(f"Правила вещей: у «{name}» место — одно из {', '.join(PLACES)}, и нужен size из трёх чисел")
    for room in rules["rooms"].values():
        for need in room.get("needs") or []:
            if need[0] not in rules["things"]:
                raise wm.WorldError(f"Правила комнат: вида вещей «{need[0]}» нет")
    return rules


def _has(words: Sequence[str], rule: str) -> bool:
    return all(any(w == part or part.endswith("*") and w.startswith(part[:-1]) for w in words) for part in rule.lower().split())


def matches(name: str, rules: Iterable[str]) -> bool:
    words = wm.words_of(name)
    return any(_has(words, r) for r in rules)


def kind_of(name: str, rules: Rules) -> str:
    """The kind of a thing by the words of its name, or ""."""
    words = wm.words_of(_TAG.sub("", name))
    named = next((k for k, t in rules["things"].items() if wm.words_of(t["title"]) == words), "")   # a stand-in is called by the title of its kind
    return named or next((k for k, t in rules["things"].items() if any(_has(words, r) for r in t.get("words") or []) and not any(_has(words, r) for r in t.get("not") or [])), "")


def role_of(area: Dict[str, Any], rules: Rules) -> str:
    """What kind of room it is: told by the plan itself or by the words of its name."""
    if area.get("role") in rules["rooms"]:
        return area["role"]
    return next((k for k, r in rules["rooms"].items() if matches(str(area.get("name") or ""), r.get("words") or [])), "")


def said(name: str) -> str:
    """«(Prb)BookPile1» → «Book Pile 1»: the name of a file as words."""
    return re.sub(r"(?<=[a-zа-яё])(?=[A-ZА-ЯЁ0-9])", " ", re.sub(r"[_\s]+", " ", _TAG.sub("", name))).strip() or name


def _key(ident: str) -> tuple:
    parts = ident.split("/")
    pack = parts[1] if parts[0] == "Assets" and len(parts) > 2 else parts[0]
    return re.sub(r"[\W_]", "", pack.lower()), re.sub(r"[\W_]", "", _TAG.sub("", PurePosixPath(ident).stem).lower())


def stand(size: Sequence[float], rule: Dict[str, Any]) -> Tuple[float, float, float]:
    """Across, along and the turn between the front of the thing and the one of its model: a bed stands with its long side from the wall, a wardrobe along it."""
    w, d = size[0], size[2]
    if rule.get("at") in ("wall", "corner", "border", "beside", "before", "on") and max(w, d) > 1.12 * min(w, d) and (w > d) == (rule.get("long") == "out"):
        return d, w, -90
    return w, d, 0


def manners(size: Sequence[float], rule: Dict[str, Any]) -> Dict[str, Any]:
    """How a thing of this size and kind stands: ``wall`` - with its back to one, ``turn`` - from the front of the model to that of the thing, ``floor`` - never on another thing."""
    told = {"turn": stand(size, rule)[2], "wall": rule.get("at") in ("wall", "corner"), "floor": rule.get("at") not in (None, "on", "free")}
    return {k: v for k, v in told.items() if v}


def stock(rules: Rules, *catalogs: Iterable[Dict[str, Any]], pictures: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Every thing of the catalogs once. ``pictures`` - files of the project by path: {path, pic, has, size}, see ``shots``."""
    found: Dict[tuple, Dict[str, Any]] = {}
    pictures = pictures or {}
    for c in (c for rows in catalogs for c in rows or []):
        ident = str(c.get("id") or "")
        size = c.get("size")
        if not ident or not isinstance(size, list) or len(size) != 3:
            continue
        row = found.get(_key(ident))
        shot = pictures.get(ident)
        if row is None:
            kind = kind_of(str(c.get("name") or PurePosixPath(ident).stem), rules)
            row = found[_key(ident)] = {"id": ident, "name": said(str(c.get("name") or PurePosixPath(ident).stem)), "size": size, "kind": kind,
                                        "title": rules["things"][kind]["title"] if kind else "", "family": rules["things"][kind].get("family", OTHER) if kind else OTHER, "in_scene": 0}
        elif ident.endswith(".prefab") and not row["id"].endswith(".prefab") and not row["in_scene"]:   # what the scene uses as it is, stays so: its prefab may be of another size
            row.update(id=ident, size=size)
            row.pop("centre", None)
        if row["id"] == ident and c.get("centre"):
            row["centre"] = True
        row["in_scene"] += int(c.get("in_scene") or 0)
        if shot and "pic" not in row:
            row["pic"] = shot
    for row in found.values():
        row.update(manners(row["size"], rules["things"].get(row["kind"]) or {}))
    return sorted(found.values(), key=lambda r: (r["family"] == OTHER, not r["kind"], r["title"] or r["name"], r["name"]))


def shots(cards: Iterable[Dict[str, Any]], idents: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """Files of the model shelf by the ids of the engine: «Assets/Props/Chair.fbx» lies in the project under «Game/Assets/Props/Chair.fbx»."""
    files = {}
    for card in cards:
        for version in card["versions"]:
            for f in version["files"]:
                at = f["path"].find("Assets/")
                if at >= 0:
                    files[f["path"][at:]] = {k: f[k] for k in ("path", "pic", "has", "size") if k in f}
    return {i: files[i] for i in idents if i in files}


__all__ = ["Rules", "kind_of", "load", "manners", "matches", "role_of", "said", "shots", "stand", "stock"]
