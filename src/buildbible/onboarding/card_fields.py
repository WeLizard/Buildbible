"""The fields of a thing's card (V-140, О1): which there are, how a value is read from a file and checked by hand.

Fields are data. ``catalog/cards.json`` keeps sets of them («Основа», «Живое существо», «Предмет»…), each for some
kinds of things. A project turns other sets on for its kinds, adds fields of its own and gives its words for
values in the ``cards`` section of its ``conveyor/sources.json``::

    "cards": {"sets": {"action": ["effect"]},                          # more sets for a kind of this project
              "hide": ["being.senses"],                                 # fields this project does not need
              "fields": [{"id": "gags", "title": "Гэги", "type": "list", "kinds": ["prop"], "group": "object"}],
              "words": {"carry": {"fixed": "Не переносится"}, "passport": {"cat": "кошка"}},   # value → its words
              "titles": {"passport.eyes": "Глаза"},                     # a row or a column of a table → its title
              "links": {"located_in": ["Находится в", "Здесь находится"]}}   # a relation: from here, to here

A type of a field: ``text`` one line, ``long`` many lines, ``number`` (``unit``), ``choice`` (``options`` or the
project's words, see below), ``list`` lines, ``size3`` three numbers, ``table`` rows with columns, ``relation`` other things,
``files`` files of the project. ``section``: a heading inside the set, fields with the same one stand together. Nothing here
knows a product.

An option of a choice: ``value`` and ``title``, and what a stamp is made of. ``look`` — how it is drawn (LOOKS), ``hint`` — what it
means, ``also`` — other words of the files for the same thing, ``by: "owner"`` — only the owner puts it, ``ask`` — what is asked
in words together with it, ``answer`` — the option an agent may put over this one after the owner has put it: his order is done.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA = "buildbible.card-fields/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "cards.json"
TYPES = ("text", "long", "number", "choice", "list", "size3", "table", "relation", "files")
OWN_TYPES = tuple(t for t in TYPES if t != "files")     # what a person adds on the screen
FIELD_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
FILLS = ("person", "program")
TEXT_MAX, LONG_MAX, LIST_MAX, ROWS_MAX, COLUMNS_MAX = 300, 6000, 60, 60, 12
OWN_FIELDS_MAX = 60
LOOKS = ("draft", "wait", "good", "redo", "hold", "gone")
_OPTION_KEYS = {"value", "title", "look", "hint", "also", "by", "ask", "answer"}
NOTE_MAX = 1000
_FIELD_KEYS = {"id", "title", "type", "unit", "hint", "options", "columns", "needed", "fills", "own", "section"}


class CardError(ValueError):
    """A value or a description of fields that is refused; the text is for the person who made it."""


def _is_text(value: Any, limit: int = TEXT_MAX) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def _field_problem(field: Any, extra: frozenset = frozenset()) -> Optional[str]:
    if not isinstance(field, dict):
        return "поле — объект с id, title и type"
    ident = field.get("id")
    if not isinstance(ident, str) or not FIELD_ID.match(ident):
        return f"id поля — латиница, цифры и «_», первая буква: {ident!r}"
    if set(field) - _FIELD_KEYS - extra:
        return f"поле {ident}: незнакомые ключи {', '.join(sorted(set(field) - _FIELD_KEYS - extra))}"
    if not _is_text(field.get("title"), 80):
        return f"поле {ident}: нужно название (title) до 80 знаков"
    if field.get("type") not in TYPES:
        return f"поле {ident}: тип — один из {', '.join(TYPES)}"
    if "unit" in field and not _is_text(field["unit"], 20):
        return f"поле {ident}: unit — короткая единица, например «м»"
    if "section" in field and not _is_text(field["section"], 80):
        return f"поле {ident}: section — заголовок раздела до 80 знаков"
    if "hint" in field and not _is_text(field["hint"]):
        return f"поле {ident}: hint — короткая подсказка"
    if field.get("fills", "person") not in FILLS:
        return f"поле {ident}: fills — person или program"
    if not isinstance(field.get("own", False), bool):
        return f"поле {ident}: own — да или нет"
    for key, what, more in (("options", "value", _OPTION_KEYS), ("columns", "id", set())):
        rows = field.get(key)
        if rows is not None and (not isinstance(rows, list) or len(rows) > (200 if key == "options" else COLUMNS_MAX) or any(
                not isinstance(r, dict) or not {what, "title"} <= set(r) or set(r) - {what, "title"} - more or not _is_text(r[what], 80)
                or not _is_text(r["title"], 120) for r in rows)):
            return f"поле {ident}: {key} — список {{\"{what}\", \"title\"}}"
    values = {o["value"] for o in field.get("options") or []}
    for o in field.get("options") or []:
        also = o.get("also", [])
        if o.get("look", LOOKS[0]) not in LOOKS or o.get("by", "owner") != "owner" or o.get("answer", o["value"]) not in values \
                or any(not _is_text(o[k]) for k in ("hint", "ask") if k in o) or not isinstance(also, list) or not all(_is_text(a, 80) for a in also):
            return f"поле {ident}: значение {o['value']} — look из {', '.join(LOOKS)}; by: owner; answer — другое значение; hint и ask — текст; also — слова"
    needed = field.get("needed")
    if needed is not None and (not isinstance(needed, dict) or any(
            not _is_text(k, 64) or not _is_text(v, 64) for k, v in needed.items())):
        return f"поле {ident}: needed — шаг для вида вещи: {{\"вид\": \"шаг\"}}"
    return None


def problems(data: Any) -> List[str]:
    """Problems of the catalog of sets."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("sets"), list):
        return [f"not a {SCHEMA} document with a list of sets"]
    out, seen = [], set()
    for group in data["sets"]:
        ident = group.get("id") if isinstance(group, dict) else None
        if not isinstance(ident, str) or not FIELD_ID.match(ident) or ident in seen:
            out.append(f"bad or repeated set id: {ident!r}")
            continue
        seen.add(ident)
        if set(group) - {"closed"} != {"id", "title", "for", "fields"} or not _is_text(group["title"], 80) \
                or not isinstance(group["for"], list) or not isinstance(group["fields"], list) \
                or not isinstance(group.get("closed", False), bool):
            out.append(f"{ident}: id, title, for and fields are needed")
            continue
        ids = [f.get("id") if isinstance(f, dict) else None for f in group["fields"]]
        out += [f"{ident}: field {i} repeated" for i in {i for i in ids if ids.count(i) > 1}]
        out += [f"{ident}: {p}" for p in map(_field_problem, group["fields"]) if p]
    return out


@lru_cache(maxsize=1)
def catalog() -> List[Dict[str, Any]]:
    data = json.loads(BUILTIN.read_text(encoding="utf-8"))
    bad = problems(data)
    if bad:
        raise CardError(f"Каталог полей карточки: {'; '.join(bad)}")
    return data["sets"]


# ---------- the project's own part ----------

EMPTY = {"sets": {}, "hide": [], "fields": [], "words": {}, "titles": {}, "links": {}}


def _words(value: Any, what: str, limit: int = 300) -> Dict[str, str]:
    if not isinstance(value, dict) or len(value) > limit or any(
            not _is_text(k, 200) or not _is_text(v, 200) for k, v in value.items()):
        raise CardError(f"cards.{what}: словарь «как в файле» → «как читать»")
    return {k.strip(): v.strip() for k, v in value.items()}


def clean_project(data: Any, kinds: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The ``cards`` section of a project's description, checked."""
    if data is None:
        return dict(EMPTY)
    if not isinstance(data, dict) or set(data) - set(EMPTY):
        raise CardError(f"cards: разделы {', '.join(EMPTY)}")
    set_ids = [s["id"] for s in catalog()]
    sets = data.get("sets") or {}
    if not isinstance(sets, dict) or any(not isinstance(v, list) or any(s not in set_ids for s in v) for v in sets.values()):
        raise CardError(f"cards.sets: наборы полей для вида. Есть: {', '.join(set_ids)}")
    hide = data.get("hide") or []
    if not isinstance(hide, list) or any(not _is_text(h, 90) for h in hide):
        raise CardError("cards.hide: список «набор.поле»")
    fields, seen = [], set()
    raw = data.get("fields") or []
    if not isinstance(raw, list) or len(raw) > OWN_FIELDS_MAX:
        raise CardError(f"cards.fields: до {OWN_FIELDS_MAX} своих полей")
    taken = {f["id"] for s in catalog() for f in s["fields"]}
    for field in raw:
        bad = _field_problem(field, frozenset({"kinds", "group", "by"}))
        if bad:
            raise CardError(f"cards.fields: {bad}")
        if field["id"] in seen or field["id"] in taken:
            raise CardError(f"cards.fields: поле {field['id']} уже есть")
        seen.add(field["id"])
        mine = field.get("kinds") or []
        if not isinstance(mine, list) or (kinds is not None and any(k not in kinds for k in mine)):
            raise CardError(f"cards.fields: поле {field['id']}: kinds — виды вещей проекта: {', '.join(kinds or [])}")
        if "group" in field and not _is_text(field["group"], 80):
            raise CardError(f"cards.fields: поле {field['id']}: group — набор или своё название группы")
        fields.append(dict(field))
    for what in (sets, *(({k: 1 for k in f.get("needed") or {} if k != "*"}) for f in fields)):
        if kinds is not None and any(k not in kinds for k in what):
            raise CardError(f"cards: нет такого вида вещей. Есть: {', '.join(kinds)}")
    words = data.get("words") or {}
    if not isinstance(words, dict):
        raise CardError("cards.words: слова по полям")
    links = data.get("links") or {}
    if not isinstance(links, dict) or any(
            not (_is_text(v, 120) or (isinstance(v, list) and len(v) == 2 and all(_is_text(x, 120) for x in v)))
            for v in links.values()):
        raise CardError("cards.links: связь → её название или пара «отсюда», «сюда»")
    return {"sets": {k: list(dict.fromkeys(v)) for k, v in sets.items()}, "hide": list(hide), "fields": fields,
            "words": {f: _words(w, f"words.{f}") for f, w in words.items()},
            "titles": _words(data.get("titles") or {}, "titles"),
            "links": {k: [v, v] if isinstance(v, str) else list(v) for k, v in links.items()}}


def groups(project: Dict[str, Any], kind: str) -> List[Dict[str, Any]]:
    """The groups of fields a card of this kind has, with the project's own fields in them."""
    extra, hidden = project["sets"].get(kind, []), set(project["hide"])
    out, seen = [], set()
    for group in catalog():
        if not ("*" in group["for"] or kind in group["for"] or group["id"] in extra):
            continue
        fields = [_ready(f, project, kind) for f in group["fields"]
                  if f["id"] not in seen and f"{group['id']}.{f['id']}" not in hidden]
        seen.update(f["id"] for f in fields)
        out.append({"id": group["id"], "title": group["title"], "closed": group.get("closed", False), "fields": fields})
    for field in project["fields"]:
        if field.get("kinds") and kind not in field["kinds"]:
            continue
        name = field.get("group") or "Своё"
        home = next((g for g in out if name in (g["id"], g["title"])), None)
        if home is None:
            home = {"id": f"own-{len(out)}", "title": name, "closed": False, "fields": []}
            out.insert(next((i for i, g in enumerate(out) if g["closed"]), len(out)), home)
        home["fields"].append({**_ready(field, project, kind), "added": True})
    for group in out:   # a field of the project's own stands with those of the same heading, the others after them
        order = list(dict.fromkeys(f.get("section") for f in group["fields"]))
        group["fields"].sort(key=lambda f: order.index(f.get("section")))
    return [g for g in out if g["fields"]]


def _ready(field: Dict[str, Any], project: Dict[str, Any], kind: str) -> Dict[str, Any]:
    words = dict(project["words"].get(field["id"], {}))
    # «origin.basis»: words of one column, told apart from the words of the whole field by «basis.».
    words.update({f"{name.partition('.')[2]}.{value}": word for name, column in project["words"].items()
                  if name.partition(".")[0] == field["id"] and "." in name for value, word in column.items()})
    out = {k: field[k] for k in ("id", "title", "type", "unit", "hint", "columns", "section") if k in field}
    out["words"] = words
    out["fills"], out["own"] = field.get("fills", "person"), field.get("own", False)
    out["needed"] = (field.get("needed") or {}).get(kind) or (field.get("needed") or {}).get("*")
    if field["type"] == "choice":
        named = {o["value"]: {k: v for k, v in o.items() if k != "also"} for o in field.get("options") or []}
        out["same"] = {a.casefold(): o["value"] for o in field.get("options") or [] for a in (*o.get("also", []), o["title"], o["value"])}
        called = {}
        for value, word in words.items():      # the project's own word for a value goes before the general one
            value = meant(out, value)
            named[value] = {**named.get(value, {"value": value}), "title": word}
            called[word.casefold()] = value
        # A file may hold the value itself or its title, in any case; a value is never taken for the title of another one.
        out["same"].update({**called, **{v.casefold(): v for v in named}})
        out["options"] = list(named.values())
    return out


# ---------- values ----------

def meant(field: Dict[str, Any], value: Any) -> Any:
    """The value a word of a file stands for: «canonical» is the general «approved»."""
    return field.get("same", {}).get(value.casefold(), value) if isinstance(value, str) else value


def option(field: Dict[str, Any], value: Any) -> Dict[str, Any]:
    """What is known of a value of a choice; a word that is none of the known ones is only itself."""
    return next((o for o in field.get("options") or [] if o["value"] == value), {"value": value, "title": value})


def scalar(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (str, int, float)):
        return str(value).strip() or None
    return None


def flat(value: Any) -> str:
    """Any value of a file in one line of text: what a table cell or the rest of a file shows."""
    if isinstance(value, dict):
        return "; ".join(f"{k}: {flat(v)}" for k, v in value.items() if v not in (None, "", [], {}))
    if isinstance(value, list):
        return ", ".join(x for x in map(flat, value) if x)
    return scalar(value) or ""


def _number(value: Any) -> Optional[float]:
    if isinstance(value, str):
        try:
            value = float(value.strip().replace(" ", "").replace(",", "."))
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 1e12:
        return None
    return int(value) if float(value).is_integer() else float(value)


def _size(value: Any) -> Optional[List[float]]:
    if isinstance(value, dict):
        value = [value.get(k) for k in "xyz"]
    if not isinstance(value, list) or len(value) != 3:
        return None
    numbers = [_number(v) for v in value]
    return None if any(n is None or n < 0 for n in numbers) else numbers


def read(field: Dict[str, Any], raw: Any) -> Any:
    """A value of a project's file as the card shows it; None when there is nothing of that type in it."""
    kind = field["type"]
    if raw in (None, "", [], {}):
        return None
    if kind == "number":
        return _number(raw)
    if kind == "size3":
        return _size(raw)
    if kind == "table":
        if isinstance(raw, dict):
            return [{"key": str(k), "value": flat(v)} for k, v in raw.items() if flat(v)] or None
        if isinstance(raw, list) and any(isinstance(r, dict) for r in raw):
            rows = [{str(k): flat(v) for k, v in r.items() if flat(v)} for r in raw if isinstance(r, dict)]
            return [r for r in rows if r] or None
        items = raw if isinstance(raw, list) else [raw]
        return [{"value": flat(v)} for v in items if flat(v)] or None
    if kind in ("list", "relation"):
        items = raw if isinstance(raw, list) else [raw]
        return [x for x in map(flat, items) if x] or None
    if kind == "long":
        return "\n".join(x for x in map(flat, raw) if x) or None if isinstance(raw, list) else flat(raw) or None
    return flat(raw) or None


def check(field: Dict[str, Any], value: Any) -> Any:
    """A value given by a person or an agent, checked and put in its one form. An empty one is None."""
    kind, title = field["type"], field["title"]
    if kind == "files":
        raise CardError(f"«{title}» собирается из файлов проекта: положите файл в папку вещи или сдайте его дублем шага")
    if value in (None, "", [], {}):
        return None
    if kind in ("text", "long", "choice"):
        limit = LONG_MAX if kind == "long" else TEXT_MAX
        if not isinstance(value, str) or len(value) > limit:
            raise CardError(f"«{title}»: текст до {limit} знаков")
        value = value.replace("\r\n", "\n").strip()
        value = value if kind == "long" else " ".join(value.split())
        known = [o["value"] for o in field.get("options") or []]
        if kind == "choice" and value and known and value not in known:
            raise CardError(f"«{title}»: выберите одно из: {', '.join(o['title'] for o in field['options'])}")
        return value or None
    if kind == "number":
        number = _number(value)
        if number is None:
            raise CardError(f"«{title}»: нужно число{', ' + field['unit'] if field.get('unit') else ''}")
        return number
    if kind == "size3":
        size = _size(value)
        if size is None:
            raise CardError(f"«{title}»: три числа — ширина, глубина, высота{', ' + field['unit'] if field.get('unit') else ''}")
        return size
    if kind in ("list", "relation"):
        if not isinstance(value, list) or len(value) > LIST_MAX or any(
                not isinstance(v, str) or len(v) > LONG_MAX // 6 for v in value):
            raise CardError(f"«{title}»: до {LIST_MAX} строк, каждая до {LONG_MAX // 6} знаков")
        return list(dict.fromkeys(v.strip() for v in value if v.strip())) or None
    if not isinstance(value, list) or len(value) > ROWS_MAX or any(
            not isinstance(r, dict) or len(r) > COLUMNS_MAX or any(
                not isinstance(k, str) or not k or len(k) > 80 or not isinstance(v, str) or len(v) > LONG_MAX // 6
                for k, v in r.items()) for r in value):
        raise CardError(f"«{title}»: до {ROWS_MAX} строк, в каждой до {COLUMNS_MAX} столбцов с текстом")
    rows = [{k: v.strip() for k, v in r.items() if v.strip()} for r in value]
    return [r for r in rows if r and set(r) != {"key"}] or None


def said(field: Dict[str, Any], value: Any, most: int = 160) -> str:
    """The value in one line, cut to ``most`` letters: the journal needs it short."""
    if value is None:
        return "пусто"
    if field["type"] == "size3":
        return " × ".join(flat(v) for v in value) + (f" {field['unit']}" if field.get("unit") else "")
    if field["type"] == "choice":
        value = option(field, value)["title"]
    text = "; ".join(flat(v) for v in value) if isinstance(value, list) else flat(value)
    if field["type"] == "number" and field.get("unit"):
        text = f"{text} {field['unit']}"
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most - 3] + "…"
