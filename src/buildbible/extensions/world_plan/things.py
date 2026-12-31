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
        for part in ("families", "names", "things", "rooms"):
            if isinstance(own.get(part), dict):   # the project's own words come before the common ones
                rules[part] = {**own[part], **{k: v for k, v in rules[part].items() if k not in own[part]}}
    _check(rules)
    for name, t in rules["things"].items():
        if t.get("at") and (t["at"] not in PLACES or len(t.get("size") or []) != 3):
            raise wm.WorldError(f"Правила вещей: у «{name}» место — одно из {', '.join(PLACES)}, и нужен size из трёх чисел")
    for room in rules["rooms"].values():
        for need in room.get("needs") or []:
            if need[0] not in rules["things"]:
                raise wm.WorldError(f"Правила комнат: вида вещей «{need[0]}» нет")
    return rules


def _check(rules: Rules) -> None:
    """Words written by hand: one word instead of a list is a list of one; a kind that is no kind is told by its name."""
    def words(value: Any, where: str) -> List[str]:
        rows = [value] if isinstance(value, str) else value if value is not None else []
        if not isinstance(rows, list) or not all(isinstance(w, str) for w in rows):
            raise wm.WorldError(f"Правила вещей: {where} — нужен список слов")
        return [w for w in rows if w.strip(" *")]

    rules["names"] = {title: words(any_of, f"имя «{title}»") for title, any_of in (rules.get("names") or {}).items()}
    rules["stuff"] = words(rules.get("stuff"), "stuff")
    for name, t in rules["things"].items():
        if not isinstance(t, dict) or not isinstance(t.get("title"), str):
            raise wm.WorldError(f"Правила вещей: у вида «{name}» нужно название title")
        t.update({k: words(t.get(k), f"вид «{name}», {k}") for k in ("words", "not") if k in t})
    for name, room in rules["rooms"].items():
        if not isinstance(room, dict) or not isinstance(room.get("title"), str):
            raise wm.WorldError(f"Правила вещей: у комнаты «{name}» нужно название title")
        room["words"] = words(room.get("words"), f"комната «{name}», words")
        if not all(isinstance(need, list) and len(need) > 1 and isinstance(need[0], str) for need in room.get("needs") or []):
            raise wm.WorldError(f"Правила вещей: у комнаты «{name}» needs — список пар «вид, сколько»")


def _rank(words: Sequence[str], rule: str) -> Tuple[int, int]:
    """How much a rule says of a name, (-1, 0) - nothing: in English the last word tells what the thing is («wall clock» is a clock), and of two
    rules that end at one word the longer knows more. Russian words have no such order."""
    last, parts = 0, rule.lower().split()
    for part in parts:
        at = [n for n, w in enumerate(words) if w == part or part.endswith("*") and w.startswith(part[:-1])]
        if not at:
            return -1, 0
        last = max(last, at[-1] if part[0].isascii() else 0)
    return last, len(parts)


def _best(words: Sequence[str], any_of: Iterable[str]) -> Tuple[int, int]:
    return max((_rank(words, r) for r in any_of), default=(-1, 0))


def _has(words: Sequence[str], rule: str) -> bool:
    return _rank(words, rule)[1] > 0


def matches(name: str, rules: Iterable[str]) -> bool:
    words = wm.words_of(name)
    return any(_has(words, r) for r in rules)


def kind_of(name: str, rules: Rules) -> str:
    """The kind of a thing by the words of its name, or ""."""
    words = wm.words_of(_TAG.sub("", name))
    named = next((k for k, t in rules["things"].items() if wm.words_of(t["title"]) == words), "")   # a stand-in is called by the title of its kind
    fits = [] if named else [k for k, t in rules["things"].items() if any(_has(words, r) for r in t.get("words") or []) and not any(_has(words, r) for r in t.get("not") or [])]
    if not fits or rules["things"][fits[0]].get("family") != "build":
        return named or next(iter(fits), "")
    # «wall_clock» is no piece of a wall, «wall_stone» is: what the thing is made of does not count
    words = [w for w in words if not any(_has([w], r) for r in rules.get("stuff") or [])]
    piece = _best(words, rules["things"][fits[0]]["words"])
    others = [(_best(words, rules["things"][k].get("words") or []), -n, k) for n, k in enumerate(fits) if rules["things"][k].get("family") != "build"]
    best = max(others, default=((-1, 0), 0, ""))
    return best[2] if best[0] > piece else "" if _own_name(words, rules)[1] >= piece else fits[0]


def role_of(area: Dict[str, Any], rules: Rules) -> str:
    """What kind of room it is: told by the plan itself or by the words of its name."""
    if area.get("role") in rules["rooms"]:
        return area["role"]
    return next((k for k, r in rules["rooms"].items() if matches(str(area.get("name") or ""), r.get("words") or [])), "")


def said(name: str) -> str:
    """«(Prb)BookPile1» → «Book Pile 1»: the name of a file as words."""
    return re.sub(r"(?<=[a-zа-яё])(?=[A-ZА-ЯЁ0-9])", " ", re.sub(r"[_\s]+", " ", _TAG.sub("", name))).strip() or name


def _own_name(words: Sequence[str], rules: Rules) -> Tuple[str, Tuple[int, int]]:
    """The word people have for the thing, and how sure it is (``_rank``)."""
    best = "", (-1, 0)
    for title, any_of in (rules.get("names") or {}).items():
        rank = _best(words, any_of)
        if rank > best[1]:
            best = title, rank
    return best


def known(name: str, rules: Rules) -> bool:
    return bool(_own_name(wm.words_of(_TAG.sub("", name)), rules)[0] or kind_of(name, rules))


def called(name: str, rules: Rules) -> str:
    """The name of one thing in words of people: its own («Ведро»), or of its kind («Стол»), or the name of the file as words."""
    words = wm.words_of(_TAG.sub("", name))
    kind, (own, sure) = rules["things"].get(kind_of(name, rules)) or {}, _own_name(words, rules)
    if kind.get("family") == "build":
        return said(name)
    fits = [t for t in rules["things"].values() if t.get("at") and t.get("family") != "build" and not any(_has(words, r) for r in t.get("not") or [])]
    last = max(fits, key=lambda t: _best(words, t.get("words") or []), default={})
    if last and _best(words, last.get("words") or []) > sure:   # «stone_bench» is a bench, not a stone, and «pie_table» is a table
        return last["title"]
    return own or kind.get("at") and kind["title"] or said(name)   # a kind without a place is many different things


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


__all__ = ["Rules", "called", "kind_of", "known", "load", "manners", "matches", "role_of", "said", "shots", "stand", "stock"]
