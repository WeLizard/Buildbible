"""Where the things a character puts on sit on its body: the fitting room of a dossier.

The places of a body are data (``catalog/fitting.json``). Where each thing of one card was put is written in the companion
(``conveyor/fitting.json``), never in the project: a place is numbers beside the files, not a change of them. A look nobody has fitted
yet wears its things the way its base does.

A thing is told by its name in the card's table; ``of`` — the card it was borrowed from, when it is not a row of this one. ``at`` is
where the zero of its own file stands in the model of the body, in the units and along the axes of that model (Y up; which way the body
looks is seen on the model itself, usually +Z); ``turn`` — degrees about X, Y and Z (R = Rx · Ry · Rz), ``size`` — how many times it is
larger than in its file; ``body`` — ``{tall, floor}`` of the model it was placed on: when another model comes, the place moves in
proportion. The page counts all of it (``ui/fit-math.mjs``).

What is written is one thing at a time: a change of the owner never writes over what somebody has done to another thing meanwhile.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Mapping, Optional

from ...onboarding import file_names
from ...storage.safe_io import read_settled, update_json_file

BUILTIN = Path(__file__).resolve().parents[4] / "catalog" / "fitting.json"
PLACES = "buildbible.fitting-places/1"
SCHEMA = "buildbible.fitting/1"
FILE = PurePosixPath("conveyor/fitting.json")
WAYS = ("wrap", "back", "side", "hold", "feet", "floor")
MOST = 60            # things of one card
FAR = 1e5            # units of a model: metres, and a model may well be in millimetres
OWNER = "owner"


# ---------- the places ----------

def _long(cm: Any) -> bool:
    return isinstance(cm, (int, float)) and not isinstance(cm, bool) and 0 < cm <= 1000


def problems(data: Any) -> List[str]:
    if not isinstance(data, dict) or data.get("schema") != PLACES or not isinstance(data.get("places"), list) or not isinstance(data.get("sizes"), list):
        return [f"нужен документ {PLACES} со списками places и sizes"]
    out, seen = [], set()
    listed = lambda value: isinstance(value, list) and all(isinstance(w, str) and w and w == w.lower() for w in value)  # noqa: E731
    for place in data["places"]:
        ident = place.get("id") if isinstance(place, dict) else None
        if not isinstance(ident, str) or not ident or ident in seen:
            out.append(f"id места пустой или повторён: {ident!r}")
            continue
        seen.add(ident)
        if set(place) - {"id", "title", "way", "words", "about", "bones", "side", "mind", "cm"}:
            out.append(f"{ident}: незнакомые поля")
        if not isinstance(place.get("title"), str) or not place["title"].strip() or place.get("way") not in WAYS:
            out.append(f"{ident}: нужны title и way из {', '.join(WAYS)}")
        if not all(listed(place.get(k)) for k in ("words", "about", "bones")) or place.get("side", "l") not in ("l", "r") or not isinstance(place.get("mind", False), bool):
            out.append(f"{ident}: words, about и bones — списки строк строчными буквами, side — l или r, mind — да или нет")
        if "cm" in place and not _long(place["cm"]):
            out.append(f"{ident}: cm — наибольшая сторона вещи в сантиметрах")
    if "aside" not in seen:
        out.append("нужно место aside: туда встаёт вещь, о которой ничего не известно")
    for row in data["sizes"]:
        if not isinstance(row, dict) or set(row) != {"words", "cm"} or not listed(row["words"]) or not _long(row["cm"]):
            out.append("sizes: words — начала слов, cm — наибольшая сторона вещи в сантиметрах")
    return out


@lru_cache(maxsize=1)
def places() -> Dict[str, Any]:
    data = json.loads(BUILTIN.read_text(encoding="utf-8"))
    bad = problems(data)
    if bad:
        raise ValueError(f"{BUILTIN.name}: {'; '.join(bad)}")
    return data


def for_page() -> List[Dict[str, Any]]:
    """The places the way the page needs them: their words are read here."""
    return [{k: p[k] for k in ("id", "title", "way", "bones", "side") if k in p} for p in places()["places"]]


def _starts(text: List[str], words: List[str]) -> bool:
    """A short English word is believed only whole: a cape is no cap."""
    return any(w.startswith(s) if len(s) > 4 or not s.isascii() else w in (s, f"{s}s") for s in words for w in text)


def _says(text: str, phrases: List[str]) -> bool:
    return any(text.startswith(p) or f" {p}" in text for p in phrases)


def guess(name: str, about: str = "", tall: Any = None) -> Dict[str, Any]:
    """Where a thing goes and how large it is, by its words: ``{place, share?}``. The first word of the name that tells is believed:
    «пояс с инструментами» is a belt. What is said of the way it is worn is believed before the name for the places that ``mind``.
    ``share`` — its largest side against the height ``tall`` (metres) of who wears it. A beast smaller than any child, or a giant, has
    things of its own size: they are to it what ours are to a man."""
    known, line, named = places(), " ".join(str(about or "").lower().split()), file_names.words(name)
    place = next((p["id"] for p in known["places"] if (p.get("mind") or not p["words"]) and _says(line, p["about"])), None)
    for word in named if place is None else ():
        place = next((p["id"] for p in known["places"] if _starts([word], p["words"])), None)
        if place:
            break
    if place is None:
        place = next((p["id"] for p in known["places"] if _says(line, p["about"])), "aside")
    usual = next((p.get("cm") for p in known["places"] if p["id"] == place), None)
    cm = next((row["cm"] for word in named for row in known["sizes"] if _starts([word], row["words"])), usual)
    real = tall if isinstance(tall, (int, float)) and .9 <= tall <= 2.5 else 1.7
    return {"place": place, **({"share": round(cm / 100 / real, 4)} if cm else {})}


# ---------- what was put where ----------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _document(raw: Optional[bytes]) -> Dict[str, Any]:
    """The places out of their file; a damaged file is refused, or the next change would write over all of them."""
    if raw is None:
        return {"schema": SCHEMA, "cards": {}}
    try:
        data = json.loads(raw)
        cards = data["cards"]
        if data.get("schema") != SCHEMA or not isinstance(cards, dict) or not all(isinstance(c, dict) and isinstance(c.get("items"), list) for c in cards.values()):
            raise ValueError
        for one in (one for card in cards.values() for one in card["items"]):
            item({**one, "place": "aside"})   # a place may have left the list since; everything else has to be whole
            if not isinstance(one.get("place"), str):
                raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(f"Файл примерочной {FILE} в папке спутника повреждён: восстанови его из копии или удали") from None
    return data


def key_of(card: Mapping[str, Any]) -> str:
    """The card as this file names it: a thing taken into work keeps the card it came from."""
    return str(card.get("source") or card.get("thing") or "")


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _numbers(value: Any, most: float, what: str) -> List[float]:
    if not isinstance(value, list) or len(value) != 3 or not all(_number(v) and abs(v) <= most for v in value):
        raise ValueError(f"{what} — три числа не больше {most:g}")
    return [round(float(v), 5) for v in value]


def _text(value: Any, most: int, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > most or "\0" in value:
        raise ValueError(f"{what} — строка до {most} букв")
    return " ".join(value.split())


def item(asked: Any) -> Dict[str, Any]:
    """One thing as it is written down; whatever is not a place is refused in words."""
    if not isinstance(asked, dict):
        raise ValueError("Вещь примерочной — это имя, место и положение")
    name = file_names.said(asked.get("name"))
    if not name:
        raise ValueError("У вещи примерочной нет имени")
    if asked.get("place") not in {p["id"] for p in places()["places"]}:
        raise ValueError(f"{name}: место — одно из {', '.join(p['id'] for p in places()['places'])}")
    size = asked.get("size")
    if not _number(size) or not 1e-5 <= size <= 1e5:
        raise ValueError(f"{name}: size — во сколько раз вещь больше, чем в своём файле")
    of = _text(asked.get("of"), 400, "of")
    bone = _text(asked.get("bone"), 120, "bone")
    return {"name": name, **({"of": of} if of else {}), "place": asked["place"], **({"bone": bone} if bone else {}), "at": _numbers(asked.get("at"), FAR, f"{name}: at"),
            "turn": _numbers(asked.get("turn"), 360, f"{name}: turn"), "size": float(f"{size:.6g}"), "on": asked.get("on") is not False, **_body(asked.get("body"), name)}


def _body(asked: Any, name: str) -> Dict[str, Any]:
    if asked is None:
        return {}
    if not isinstance(asked, dict) or not _number(asked.get("tall")) or not 0 < asked["tall"] <= FAR or not _number(asked.get("floor", 0)) or abs(asked.get("floor", 0)) > FAR:
        raise ValueError(f"{name}: body — рост tall и низ floor модели, на которой стоит вещь, в её единицах")
    return {"body": {"tall": round(float(asked["tall"]), 5), "floor": round(float(asked.get("floor", 0)), 5)}}


def _same(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    return one["name"] == other["name"] and one.get("of", "") == other.get("of", "")


def _stands(old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    """The thing is where it was. What nobody had told before — on which body it stands — is no change of the place."""
    was = {k: v for k, v in old.items() if k not in ("by", "time")}
    return was == (new if "body" in was else {k: v for k, v in new.items() if k != "body"})


def read(companion: Path, card: Mapping[str, Any]) -> Dict[str, Any]:
    """``{items, updated_at, by, from}``; ``from``: «own», «base» — as its base wears them, or '' — nobody has fitted anything."""
    kept = _document(read_settled(Path(companion) / Path(*FILE.parts)))["cards"]
    for whose, one in (("own", card), ("base", card.get("base") or {})):
        got = kept.get(key_of(one)) if key_of(one) else None
        if got:
            return {"updated_at": None, "by": "", **got, "from": whose}
    return {"items": [], "updated_at": None, "by": "", "from": ""}


def _change(companion: Path, card: Mapping[str, Any], by: str, how: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]) -> Dict[str, Any]:
    """The things of a card as ``how`` leaves them; a look without places of its own begins with those of its base."""
    key, base = key_of(card), key_of(card.get("base") or {})
    if not key:
        raise ValueError("У этой вещи нет карточки")

    def change(data: Dict[str, Any]) -> Dict[str, Any]:
        items = how((data["cards"].get(key) or data["cards"].get(base) or {"items": []})["items"])
        if len(items) > MOST:
            raise ValueError(f"В примерочной до {MOST} вещей")
        data["cards"][key] = {"items": items, "updated_at": _now(), "by": by}
        return {**data["cards"][key], "from": "own"}

    return update_json_file(Path(companion) / Path(*FILE.parts), _document, change, indent=1)


def save(companion: Path, card: Mapping[str, Any], items: Any, gone: Any = None, by: str = OWNER) -> Dict[str, Any]:
    """What the owner has changed: ``items`` — the things he has put on, moved or taken off, ``gone`` — ``[{name, of}]`` whose places are
    forgotten. Everything else stays as it is in the file, whoever has written it. What stands as it stood keeps whose it is."""
    if not isinstance(items, list) or not isinstance(gone or [], list) or not items and not gone:
        raise ValueError("Нечего сохранять: нужны items — изменённые вещи или gone — забытые")
    new = [item(i) for i in items]
    away = [{"name": file_names.said(g.get("name")), "of": _text(g.get("of"), 400, "of")} for g in gone or [] if isinstance(g, dict)]
    if any(_same(a, b) for i, a in enumerate(new) for b in new[:i]):
        raise ValueError("Одна вещь названа дважды")

    def how(was: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = [old for old in was if not any(_same(old, a) for a in (*away, *new))]
        for one in new:
            old = next((o for o in was if _same(o, one)), None)
            out.append({**old, **one} if old and _stands(old, one) else {**one, "by": by, "time": _now()})
        return out

    return _change(companion, card, by, how)


def propose(companion: Path, card: Mapping[str, Any], asked: Any, names: List[str], by: str) -> Dict[str, Any]:
    """One thing placed by an agent. What the owner has put himself stays: an agent says it to him in words."""
    one = item(asked)
    if one.get("of"):
        raise ValueError("Чужую вещь на этот облик надевает владелец")
    if one["name"] not in names:
        raise ValueError(f"Вещи «{one['name']}» с моделью в карточке нет. Есть: {', '.join(names) or 'ни одной'}")

    def how(was: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        old = next((o for o in was if _same(o, one)), None)
        if old and old.get("by") == OWNER:
            raise ValueError(f"«{one['name']}» поставил владелец. Не двигай её: скажи ему словами, что не так")
        return [*(o for o in was if o is not old), {**one, "by": by, "time": _now()}]

    return _change(companion, card, by, how)
