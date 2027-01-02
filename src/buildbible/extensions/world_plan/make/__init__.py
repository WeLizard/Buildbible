"""«Генератор карт»: places made by rules (V-146, К2, К7, К9) and by a drawing (V-209, К10). A maker is one agreement - rules, a number and what is kept, a plan out.

A variant is ``{kind, layout, seed, rules, plan}``. Any of its parts may be held: the maker takes it as it is and makes the rest
round it. What the person liked lies in ``world/variants.json`` of the companion. An applied variant becomes a map: its folder
gets the record of the scene (``scene.py``) and every mode opens it as any other map.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ....onboarding import world_map as wm
from ....storage.safe_io import atomic_write_file_cas
from .. import plan as pl
from .. import things
from . import depths, drawn, homes, scene, settle, sketch, wilds
from . import land as ld

OWN, VARIANTS, MADE, REMOVED = "settings.json", "variants.json", "made.json", "_removed"
CATALOG = Path(__file__).resolve().parents[5] / "catalog" / "world_settings.json"
TRIES = 3
MOST_CARDS = 60

_LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "h", "c", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"]))

# a maker: TITLE, SIGN, EXAMPLE, NUMBERS, LAYOUTS, PARTS, NEEDS, USUAL, OF_WORDS, WITH (what a held part does not live without), INSIDE (what is asked before a map is made), OPENS (the mode that shows it), make(), held(), frame(), lost(), facts(), size(), build() -> the plans inside its houses
KINDS: Dict[str, Any] = {"settlement": settle, "house": homes, "dungeon": depths, "terrain": wilds, "drawn": drawn}


def settings(companion: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))["settings"]
    own = wm.world_root(companion) / OWN if companion is not None else None
    if own is not None and own.is_file():
        mine = wm._read_json(own)
        if mine is None or not isinstance(mine.get("settings"), dict):
            raise wm.WorldError(f"{OWN}: не читается список settings")
        for key, row in mine["settings"].items():
            rows[key] = {**rows.get(key, rows["suburb"]), **row}
    return rows


def kinds(companion: Optional[Path]) -> Dict[str, Any]:
    pairs = lambda d: [[k, v] for k, v in d.items()]
    return {"kinds": [{"id": k, "title": m.TITLE, "sign": m.SIGN, "usual": m.USUAL, "numbers": m.NUMBERS, "layouts": pairs(m.LAYOUTS), "parts": pairs(m.PARTS), "with": m.WITH, "inside": m.INSIDE, "opens": m.OPENS, "needs": pairs(m.NEEDS), "example": m.EXAMPLE, "drawing": m is drawn} for k, m in KINDS.items()],
            "sketch": {"side": sketch.SIDE, "places": pairs(drawn.PLACES), "roads": pairs(sketch.ROADS), "sizes": list(sketch.SIZES), "heights": [sketch.LOWEST, sketch.HIGHEST], "heat": sketch.HEAT},
            "settings": [[k, v["title"]] for k, v in settings(companion).items()]}


def _kind(name: Any) -> Any:
    if not isinstance(name, str) or name not in KINDS:
        raise ValueError(f"Вида места «{name}» нет: есть {', '.join(KINDS)}")
    return KINDS[name]


def _rules(maker: Any, rules: Any, have: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """The rules as they are understood: every number in its limits, only the needs there are, a setting that exists."""
    if not isinstance(rules, dict):
        raise ValueError("rules — объект")
    odd = set(rules) - {n["id"] for n in maker.NUMBERS} - {"needs", "setting"}
    if odd:
        raise ValueError(f"Таких правил нет: {', '.join(sorted(odd))}. Есть {', '.join([n['id'] for n in maker.NUMBERS] + ['needs', 'setting'])}")
    needs = rules.get("needs", maker.USUAL)
    if not isinstance(needs, list) or set(map(str, needs)) - set(maker.NEEDS):
        raise ValueError(f"needs — список из: {', '.join(maker.NEEDS)}")
    name = rules.get("setting") or next(iter(have))
    if not isinstance(name, str) or name not in have:
        raise ValueError(f"Обстановки «{name}» нет: есть {', '.join(have)}")
    return {**{n["id"]: ld.number(rules, n["id"], n["min"], n["max"], n["value"]) for n in maker.NUMBERS}, "needs": [k for k in maker.NEEDS if k in needs], "setting": name}


def make(companion: Optional[Path], kind: str, rules: Any, layout: str, seed: Any, plan: Any = None, hold: Any = None, drawing: Any = None) -> Dict[str, Any]:
    """One variant. ``hold`` - the parts of ``plan`` that stay as they are. Where someone cannot get to a place, the next number is tried. ``drawing`` - by what a drawn place is made: the name of a saved one, or the drawing itself."""
    maker, have, hold = _kind(kind), settings(companion), hold or []
    rules = _rules(maker, rules or {}, have)
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 53:
        raise ValueError("seed — целое число от нуля")
    if not isinstance(layout, str) or layout not in maker.LAYOUTS:
        raise ValueError(f"Планировки «{layout}» нет: есть {', '.join(maker.LAYOUTS)}")
    if not isinstance(hold, list) or set(map(str, hold)) - set(maker.PARTS) or hold and not isinstance(plan, dict):
        raise ValueError(f"Закрепить можно части готового плана: hold — список из {', '.join(maker.PARTS)}, plan — сам план")
    keep: Dict[str, Any] = {}
    hold = [p for p in maker.PARTS if p in hold or any(p in maker.WITH.get(q, ()) for q in hold)]
    if hold:
        _sane(plan)
        try:
            keep = maker.held(plan, hold)
            rules.update(maker.frame(plan))
        except (KeyError, TypeError) as exc:
            raise ValueError(f"Закреплённое не читается: {exc!r}") from None
    more: Dict[str, Any] = {}
    if maker is drawn:
        keep["sketch"], more["drawing"] = _drawing(companion, drawing)
    best = None
    for n in range(TRIES):
        try:
            plan = maker.make(rules, have[rules["setting"]], layout, seed + n * 100003, keep)
        except (KeyError, TypeError, IndexError) as exc:
            if not hold:
                raise
            raise ValueError(f"Закреплённое не читается: {exc!r}") from None
        lost = maker.lost(plan)
        if best is None or len(lost) < len(best[1]):
            best = (plan, lost)
        if not lost:
            break
    plan, lost = best
    return {"kind": kind, "layout": layout, "title": maker.LAYOUTS[layout], "seed": seed, "rules": rules, "plan": plan, "lost": lost, "facts": maker.facts(plan), "size": maker.size(plan), "said": plan.get("said") or [], **more}


def _drawing(companion: Optional[Path], what: Any) -> Any:
    """The drawing itself, and what a variant says of it: its name and the mark by which one sees that it was changed since."""
    if isinstance(what, str) and what and companion is not None:
        got = sketch.opened(companion, what, drawn.PLACES, picture=False)
        ident, s = got["id"], got["sketch"]
    elif isinstance(what, dict):
        ident, s = "", sketch.check(what, drawn.PLACES)
    else:
        raise ValueError("Место «По рисунку» делается по рисунку: drawing — имя сохранённого рисунка или сам рисунок")
    if sketch.empty(s):
        raise ValueError("Рисунок пуст: нарисуй хотя бы высоты, воду, дорогу или место для домов")
    return s, {"id": ident, "sha": sketch.sha(s)}


def words(companion: Optional[Path], kind: str, text: Any) -> Dict[str, Any]:
    """A description by words as rules, and what of it was understood."""
    maker, have = _kind(kind), settings(companion)
    text = str(text or "")[:600]
    rules: Dict[str, Any] = {}
    told: List[str] = []
    place = next((k for k in reversed(have) if things.matches(text, have[k].get("words") or [])), None)     # the project's own settings come first
    if place:
        rules["setting"] = place
        told.append(have[place]["title"].lower())
    needs = [k for k, w in maker.OF_WORDS.items() if things.matches(text, w)]
    if needs:
        rules["needs"] = needs
        told += [maker.NEEDS[k].lower() for k in needs]
    for n in maker.NUMBERS:
        value = next((int(m.group(1)) for w in n.get("count", ()) if (m := re.search(rf"(\d+)\s*(?:{w})", text.lower()))), None)
        if value is None:
            value = next((v for v, w in n.get("words", {}).items() if things.matches(text, w)), None)
        if value is not None:
            rules[n["id"]] = min(n["max"], max(n["min"], float(value)))
            told.append(f"{n['title'].lower()} {rules[n['id']]:g} {n['unit']}".strip())
    return {"rules": rules, "told": told}


def _sane(value: Any, deep: int = 0) -> None:
    """What a page sends back is numbers, short words and lists of them: nothing else becomes a map."""
    if deep > 8:
        raise ValueError("План вложен слишком глубоко")
    if isinstance(value, dict):
        if len(value) > 4000:
            raise ValueError("План слишком велик")
        for k, v in value.items():
            if not isinstance(k, str) or len(k) > 80:
                raise ValueError("План: непонятное имя поля")
            _sane(v, deep + 1)
    elif isinstance(value, list):
        if len(value) > 20000:
            raise ValueError("План слишком велик")
        for v in value:
            _sane(v, deep + 1)
    elif isinstance(value, str):
        if len(value) > 400:
            raise ValueError("План: слишком длинная подпись")
    elif not isinstance(value, (int, float, bool, type(None))) or isinstance(value, (int, float)) and not (math.isfinite(value) and abs(value) < 2 ** 53):
        raise ValueError("План: не число")


# ---- what is liked ------------------------------------------------------------------------------------------------

def kept(companion: Path) -> Dict[str, Any]:
    """The cards of the last time, the liked ones and the rest."""
    data = wm._read_json(wm.world_root(companion) / VARIANTS) or {}
    cards = [c for c in data.get("cards") or [] if isinstance(c, dict) and c.get("kind") in KINDS]
    return {"cards": cards, "sha256": _sha(cards)}


def _sha(cards: List[Dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(cards, ensure_ascii=False, sort_keys=True).encode()).hexdigest() if cards else ""


def keep(companion: Path, cards: Any, base: Any) -> Dict[str, Any]:
    """``base`` - the hash the cards were read with: two windows do not lose what the other one has liked."""
    if not isinstance(cards, list) or len(cards) > MOST_CARDS:
        raise ValueError(f"cards — список, не больше {MOST_CARDS}")
    for c in cards:
        if not isinstance(c, dict) or c.get("kind") not in KINDS or not isinstance(c.get("plan"), dict):
            raise ValueError("Вариант: нужны kind и plan")
        _sane(c)
    if kept(companion)["sha256"] != (base or ""):
        raise wm.EditsConflict("Варианты уже изменили в другом окне")
    path = wm.world_root(companion) / VARIANTS
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_file_cas(path, json.dumps({"format": "buildbible.world-variants", "version": 1, "saved_at": wm.now(), "cards": cards}, ensure_ascii=False, separators=(",", ":")) + "\n")
    return {"kept": len(cards), "sha256": _sha(cards)}


# ---- a variant becomes a map ------------------------------------------------------------------------------------------

def map_name(title: str) -> str:
    name = "".join(_LATIN.get(c, c) for c in title.strip().lower())
    name = re.sub(r"[^a-z0-9]+", "_", name).strip("_")[:48]
    return (name[:1].upper() + name[1:]) if name else "Map"


def catalog(companion: Path) -> List[Dict[str, Any]]:
    """The models the maps of the project know: a new map has the same warehouse."""
    out: Dict[str, Dict[str, Any]] = {}
    for m in wm.list_maps(companion):
        try:
            rows = wm.read_dump(wm.map_dir(companion, m["map"]) / wm.DUMP)["catalog"]
        except (wm.WorldError, OSError):
            continue
        for c in rows:
            if isinstance(c, dict) and c.get("id") and str(c["id"]) not in out:
                out[str(c["id"])] = c
    return list(out.values())


def apply(companion: Path, variant: Any, title: Any, who: str, inside: Any = True) -> Dict[str, Any]:
    """The variant as a new map of the project. An existing map is never written over. ``inside`` - its houses get their floors and rooms."""
    if not isinstance(variant, dict) or not isinstance(variant.get("plan"), dict):
        raise ValueError("Нужен вариант: kind, rules и plan")
    maker = _kind(variant.get("kind"))
    _sane(variant)
    title = str(title or "").strip()[:80]
    if not title:
        raise ValueError("Назови карту")
    base, n = map_name(title), 1
    while (wm.map_dir(companion, base if n == 1 else f"{base}_{n}")).exists():
        n += 1
    name = base if n == 1 else f"{base}_{n}"
    have = settings(companion)
    setting = have.get((variant.get("rules") or {}).get("setting")) or next(iter(have.values()))
    place = scene.Scene(catalog(companion), things.load(companion), int(variant.get("seed") or 1))
    try:
        plans = maker.build(variant["plan"], setting, place, inside is not False)
        for one in plans.values():
            pl.check_changes(one["changes"])
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"План не читается: {exc}") from None
    dump = place.dump(title, variant)
    wm.analyse(dump, wm.load_rules(companion), 1.0)      # what cannot be read is not written
    folder = wm.map_dir(companion, name)
    folder.mkdir(parents=True)
    atomic_write_file_cas(folder / MADE, json.dumps({"format": "buildbible.world-made", "version": 1, "made_at": wm.now(), "made_by": who, "title": title, "variant": variant}, ensure_ascii=False, separators=(",", ":")) + "\n")
    atomic_write_file_cas(folder / wm.DUMP, json.dumps(dump, ensure_ascii=False, separators=(",", ":")))
    for house, one in plans.items():
        pl.save(None, companion, name, house, one["changes"], "", who, one["title"])
    if place.edits:
        wm.save_edits(companion, name, {"edits": place.edits}, "", who)
    return {"map": name, "title": title, "objects": len(dump["objects"]), "plans": len(plans)}


def drop(companion: Path, map_id: Any) -> Dict[str, Any]:
    """A map made here goes away to ``world/_removed``; the maps that came from the engine are not touched."""
    folder = wm.map_dir(companion, map_id)
    if not (folder / MADE).is_file():
        raise ValueError("Убрать отсюда можно только карту, сделанную генератором")
    away = wm.world_root(companion) / REMOVED / f"{folder.name}-{time.strftime('%Y%m%d-%H%M%S')}"
    away.parent.mkdir(exist_ok=True)
    folder.rename(away)
    return {"map": folder.name, "where": f"world/{REMOVED}/{away.name}"}


__all__ = ["KINDS", "apply", "drawn", "drop", "keep", "kept", "kinds", "make", "settings", "sketch", "words"]
