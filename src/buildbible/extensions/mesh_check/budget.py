"""Polygon budget by kind of object, from the project's own rules file.

The rules file is a file of the project (read in place, never copied, so its numbers have one source)::

    {"unit": "квадов", "status": "approved", "note": "...",
     "tiers": {"hero": {"label": "герой", "min": 8000, "max": 35000},
               "prop_large": {"label": "крупный предмет", "min": 3000, "max": 15000, "min_size_m": 1.2}, ...}}

A tier with ``min_size_m`` is chosen by the object's size: the largest side, from its card or else from the model;
the largest ``min_size_m`` not above it wins. Which tier an object of a kind gets is the owner's choice kept in the
companion (``kinds``: ``"character": "hero"``, ``"character:npc": "npc"``, ``"prop": "size"``); a kind with no
choice takes the tier of the same name, else the size tiers. A model with no card (kind ``-``) gets no tier unless the
owner chose one for such models. Ported from the game project's ``poly_budget.py``.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

BY_SIZE = "size"
NO_CARD = "-"  # the kind of a model with no object card: no tier unless the owner picks one
MAX_RULES_BYTES = 256 * 1024
# The unit says what is counted: triangles, or polygons as modelled (quads and n-gons count once).
TRIANGLE_WORDS = ("треуг", "tri")


def _whole(value: Any) -> Optional[int]:
    """A whole number, also written as 8000.0 by a JSON export; None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (not math.isfinite(value) or not value.is_integer()):
        return None
    return int(value)


def load(path: Path) -> Dict[str, Any]:
    """The rules file, checked: every tier has a label and whole numbers 0 <= min <= max."""
    if path.stat().st_size > MAX_RULES_BYTES:
        raise ValueError("Файл правил больше 256 КБ — это не файл бюджетов")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"Файл правил не читается как JSON: {exc}") from None
    tiers = data.get("tiers") if isinstance(data, dict) else None
    if not isinstance(tiers, dict) or not tiers:
        raise ValueError("В файле правил нет раздела tiers с уровнями бюджета")
    out: Dict[str, Dict[str, Any]] = {}
    for key, tier in tiers.items():
        if not isinstance(tier, dict):
            raise ValueError(f"Уровень {key}: ожидается объект")
        low, high = _whole(tier.get("min")), _whole(tier.get("max"))
        if low is None or high is None or not 0 <= low <= high:
            raise ValueError(f"Уровень {key}: min и max — целые числа, min не больше max")
        size = tier.get("min_size_m")
        if size is not None and (not isinstance(size, (int, float)) or isinstance(size, bool)
                                 or not math.isfinite(size) or size < 0):
            raise ValueError(f"Уровень {key}: min_size_m — число метров не меньше нуля")
        out[str(key)] = {"tier": str(key), "label": str(tier.get("label") or key), "min": low, "max": high,
                         **({"min_size_m": float(size)} if size is not None else {})}
    unit = str(data.get("unit") or "полигонов")
    return {"unit": unit, "counts": "triangles" if any(w in unit.lower() for w in TRIANGLE_WORDS) else "faces",
            "status": str(data.get("status") or ""), "note": str(data.get("note") or ""), "tiers": out}


def size_tiers(rules: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Tiers chosen by size, largest threshold first."""
    found = [t for t in rules["tiers"].values() if "min_size_m" in t]
    return sorted(found, key=lambda t: -t["min_size_m"])


def largest(size: Any) -> Optional[float]:
    """The largest positive side of ``[x, y, z]`` in metres, or None."""
    if not isinstance(size, (list, tuple)):
        return None
    values = []
    for v in size:
        if isinstance(v, bool):
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if math.isfinite(f) and f > 0:
            values.append(f)
    return max(values) if values else None


def kind_key(kind: str, role: str = "") -> str:
    return f"{kind}:{role}" if role else kind


def choose(rules: Dict[str, Any], kinds: Dict[str, str], kind: str = "", role: str = "",
           card_size: Any = None, model_size: Any = None) -> Dict[str, Any]:
    """The tier of one object: {tier, label, min, max, by, size_m} or tier None with ``why``.

    ``by`` says how it was chosen: ``kind`` (the owner's choice or a tier of the same name) or ``size`` (from the card's
    size, or the model's when the card has none)."""
    tiers = rules["tiers"]
    choice = None
    for key in (kind_key(kind, role), kind):
        if key and key in kinds:
            choice = kinds[key]
            break
    if choice is None and kind == NO_CARD:
        return {"tier": None, "why": "у модели нет карточки объекта: уровень не выбран (его можно выбрать для моделей "
                                     "без карточки в «Правила и папки»)"}
    if choice is None and kind in tiers:
        choice = kind
    if choice and choice != BY_SIZE:
        if choice not in tiers:
            return {"tier": None, "why": f"в правилах нет уровня «{choice}», выбранного для вида «{kind}»"}
        return {**tiers[choice], "by": "kind"}
    by_size = size_tiers(rules)
    if not by_size:
        what = f"вида «{kind}»" if kind else "объекта без карточки"
        return {"tier": None, "why": f"для {what} уровень не выбран, а уровней по габариту в правилах нет"}
    size, source = largest(card_size), "card"
    if size is None:
        size, source = largest(model_size), "model"
    if size is None:
        return {"tier": None, "why": "габарит не задан в карточке и модель ещё не замерена",
                "options": [t["tier"] for t in by_size]}
    for tier in by_size:
        if size >= tier["min_size_m"]:
            return {**tier, "by": "size", "size_m": round(size, 3), "size_from": source}
    return {**by_size[-1], "by": "size", "size_m": round(size, 3), "size_from": source}


def verdict(tier: Dict[str, Any], counts: str, measure: Dict[str, Any], triangles_only: bool = False) -> Dict[str, Any]:
    """The model's count in the rules' unit against its tier: state over / under / ok, with the number used.

    Polygons as modelled are what a quad budget counts. A format that keeps only triangles (glTF, ``triangles_only``)
    has lost the quads of the source, so its count is estimated as triangles / 2 and marked ``estimate``; a .blend or
    .fbx keeps its polygons as modelled, all triangles or not."""
    if not tier.get("tier"):
        return {"state": "none", "text": tier.get("why") or "уровень не выбран"}
    faces, triangles = measure.get("faces"), measure.get("triangles")
    if not isinstance(faces, int) or not isinstance(triangles, int):
        return {"state": "none", "text": "модель не замерена"}
    if measure.get("meshes") == 0:
        return {"state": "none", "text": "в файле нет сеток (только скелет или анимация)"}
    estimate = False
    if counts == "triangles":
        value = triangles
    elif triangles_only and faces and faces == triangles:
        value, estimate = math.ceil(triangles / 2), True
    else:
        value = faces
    state = "over" if value > tier["max"] else "under" if value < tier["min"] else "ok"
    return {"state": state, "value": value, "estimate": estimate, "min": tier["min"], "max": tier["max"]}
