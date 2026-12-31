"""The list of things of a project, kept in step with the project's own files (V-114).

A project describes once, in its companion (``conveyor/sources.json``), which of its files are things of the
conveyor and which files show that a step of such a thing is done. From then on BuildBible keeps the list by itself:

* a new file is a new thing (a thing of the same kind and name added by hand earlier is taken over, not doubled);
* a file that is gone marks its thing «в проекте больше нет» — removing it stays the owner's decision;
* a renamed thing in the file renames the thing, unless a person renamed it in the Studio;
* a step whose evidence is in the project is marked as done in the files, with that evidence, once. It waits for
  nobody; the owner may still accept or return it. A step somebody already worked on, or the owner returned or
  reopened, is never marked again.

Nobody ticks things by hand. Nothing here knows a product: kinds, folders and field names come from the file, and
the evidence is read from the project's own files, which BuildBible never writes.

The description::

    {"schema": "buildbible.conveyor-sources/1",
     "sources": [{"id": "characters", "kind": "character",
                  "files": ["docs/cards/characters/*.json"],          # the things: one file — one thing
                  "skip": ["docs/cards/characters/draft_*.json"],      # optional
                  "name": ["{card>name}", "{name}"],                   # the first template that fills wins
                  "idea": ["{summary}"],                               # optional
                  "names": {"hero_v2": "Герой"},                       # optional: a name for one file (by stem)
                  "steps": {"concept": [{"files": "art/{stem}/concept/*"}],
                            "in_engine": [{"field": "status", "in": ["in_game"]}]}}]}

A template takes ``{stem}``, ``{file}``, ``{dir}`` (of the thing's file), ``{a.b}`` (a field of a JSON file),
``{a>b.c}`` (a field of the JSON file the field ``a`` names, as a path in the project) and ``{a>..}`` (the folder of
that file). Patterns are paths inside the project with ``*``/``?``; ``**`` is refused so a round stays quick.

A project that keeps its things as rows of a status table in its documents describes the rows instead of files::

    {"id": "mechanics", "kind": "mechanic",
     "rows": {"under": "Механики", "key": "№",                            # the table under this heading
              "drop": [{"field": "Статус", "in": ["вырезано"]}]},          # rows that are not things (optional)
     "files": ["docs/systems/*.md#Б*"],                                    # file#key: the rows taken, by their key
     "skip": ["docs/systems/combat.md#Б1"],                                # optional
     "name": ["{Механика}"],                                               # a template reads the row's columns
     "groups": [{"name": "Удар и бросок", "rows": ["docs/systems/combat.md#Б2", "docs/systems/combat.md#Б3"]}],
     "steps": {"prototype": [{"field": "Статус", "in": ["в коде"]}],
               "tests": [{"field": "Чем подтверждено", "has": ["тест"]}]}}

A row is one thing; a group of rows is one thing, whose step is done only when it is done in every row of it (a
part not made yet holds the whole step). ``{stem}`` of a row is its key. A group is known by its name and the file
of its first row: renaming it in the description makes a new thing, as renaming a file does.

What a thing's card shows (V-140, ``cards.py``) is read from the same files. ``card`` of a source says which field of
the file is which field of the card; the fields themselves are in ``catalog/cards.json`` and in ``cards`` of this
description (``card_fields.py``)::

    {"id": "props", "kind": "prop", "files": ["docs/entities/prop/*.json"],
     "cards_only": true,                                  # cards to open and look through; not put on the conveyor
     "name": ["{card>name}", "{name}"],                   #   until somebody takes one into work
     "card": {"also": ["{card}"],                         # other files of the same card
              "key": "{id}",                              # how other cards name this one
              "variant_of": ["art/{card>base}/card.json"], # the card this one is a look of: a file or a key
              "same": {"item-7": "docs/entities/prop/bucket.json"},   # by stem: another card about the same thing
              "links": [{"items": "relations", "to": "target", "word": "type"}],
              "cover": ["{card>..}/{card>cover}", "{card>..}/concept/*.png"],
              "fields": {"look": "card>appearance",       # a field, a list of fields (the first filled wins), or
                         "summary": ["card>summary", "{description}"],     # a template
                         "stands": {"from": "card>rooms", "names": "room:{value}"},   # a value that names a card
                         "wear": "card>accessories",                                  # a table
                         "model": "{card>..}/models/*.glb"}},                          # files: a path
     "row_files": {"wear": ["{card>..}/accessories/{value>id}.*"]}}   # a table whose rows have files of their own:
                                                                      #   {value>column} tells one row from another
"""
from __future__ import annotations

import fnmatch
import glob
import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import card_fields, changes as ch
from .brief import split_row
from . import conveyor, viewer_files

log = logging.getLogger(__name__)

SCHEMA = "buildbible.conveyor-sources/1"
FOLDER = "conveyor"
FILE = "sources.json"
LAST = "sync.json"
AUTHOR = conveyor.FILES_AUTHOR
SOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
STEP_ID = re.compile(r"^[a-z0-9_]{1,40}$")
PLACEHOLDER = re.compile(r"\{([^{}]{1,200})\}")
LIMIT_SOURCES = 50
LIMIT_PATTERNS = 20
LIMIT_EVIDENCE = 10
LIMIT_GROUPS = 100
LIMIT_TEXT = 1024 * 1024    # a document a table is read from
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:\s+(.*?))?(?:\s+#+)?\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
ROW_SOURCE = re.compile(r"^([^#]*\.[A-Za-z0-9]{1,8})#([^/]+)$")  # «file.md#key» — a row (or a group) of a document
LIMIT_FILES = 2000          # things one source may give
LIMIT_JSON = 2 * 1024 * 1024
EVIDENCE_FILES = 8          # files a take shows
GLOB_LIMIT = 5000           # matches one pattern may give in a round
WILD_PARTS = 3              # folders with * or ? in one pattern
SUBMIT_LIMIT = 40           # takes one round hands in; the rest come in the next rounds
FIRST_DELAY = 20.0
EVERY = 300.0

_locks: Dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class SourcesError(ValueError):
    """The description is wrong; the text says what and where, for the person or agent who wrote it."""


# ---------- the description ----------

def path(companion: Path) -> Path:
    return Path(companion) / FOLDER / FILE


def _pattern(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise SourcesError(f"{where}: нужен путь внутри проекта")
    value = value.strip().replace("\\", "/")
    parts = PurePosixPath(value).parts
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value) or ".." in parts:
        raise SourcesError(f"{where}: путь должен быть внутри проекта: {value}")
    if "**" in value or sum(1 for p in parts if "*" in p or "?" in p) > WILD_PARTS:
        raise SourcesError(f"{where}: «**» и больше {WILD_PARTS} частей пути с «*» не годятся — "
                           f"сверка идёт в фоне и должна быть быстрой: {value}")
    try:
        viewer_files.clean_relative(value)
    except ValueError as exc:
        raise SourcesError(f"{where}: {exc}: {value}")
    return value


def _patterns(value: Any, where: str, limit: int = LIMIT_PATTERNS) -> List[str]:
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not items or len(items) > limit:
        raise SourcesError(f"{where}: нужен путь или список до {limit} путей")
    return [_pattern(v, where) for v in items]


def _templates(value: Any, where: str, required: bool = False) -> List[str]:
    if value is None and not required:
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or (required and not items) or len(items) > 10 \
            or any(not isinstance(v, str) or not v.strip() or len(v) > 300 for v in items):
        raise SourcesError(f"{where}: нужен шаблон или список шаблонов, например \"{{name}}\"")
    return [v.strip() for v in items]


def validate(data: Any, kinds: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The description, checked; ``kinds`` (of the project's conveyor) also checks kinds and step ids."""
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if k != "described_by"}
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise SourcesError(f"Описание источников начинается с \"schema\": \"{SCHEMA}\"")
    sources = data.get("sources")
    if not isinstance(sources, list) or len(sources) > LIMIT_SOURCES:
        raise SourcesError(f"\"sources\" — список до {LIMIT_SOURCES} источников")
    try:
        cards = card_fields.clean_project(data.get("cards"), kinds)
    except card_fields.CardError as exc:
        raise SourcesError(str(exc))
    seen, clean, group_keys = set(), [], set()
    for n, src in enumerate(sources, 1):
        where = f"источник {n}"
        if not isinstance(src, dict):
            raise SourcesError(f"{where}: нужен объект")
        sid = src.get("id")
        if not isinstance(sid, str) or not SOURCE_ID.match(sid) or sid in seen:
            raise SourcesError(f"{where}: \"id\" — латиница, цифры, «-», «_», без повторов")
        seen.add(sid)
        where = f"источник {sid}"
        kind = src.get("kind")
        if not isinstance(kind, str) or (kinds is not None and kind not in kinds):
            have = f" Есть: {', '.join(kinds)}" if kinds else ""
            raise SourcesError(f"{where}: нет такого вида вещей: {kind}.{have}")
        names = src.get("names") or {}
        if not isinstance(names, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v.strip()
                                              or len(v) > conveyor.NAME_LIMIT for k, v in names.items()):
            raise SourcesError(f"{where}: \"names\" — имена вещей по имени файла без расширения")
        steps = src.get("steps") or {}
        if not isinstance(steps, dict):
            raise SourcesError(f"{where}: \"steps\" — доказательства по шагам")
        step_ids = [s["id"] for s in kinds[kind]["steps"]] if kinds is not None else None
        clean_steps: Dict[str, List[Dict[str, Any]]] = {}
        for step, evidence in steps.items():
            if not isinstance(step, str) or not STEP_ID.match(step) or (step_ids is not None and step not in step_ids):
                have = f" Есть: {', '.join(step_ids)}" if step_ids else ""
                raise SourcesError(f"{where}: нет такого шага: {step}.{have}")
            if not isinstance(evidence, list) or not evidence or len(evidence) > LIMIT_EVIDENCE:
                raise SourcesError(f"{where}, шаг {step}: список доказательств (до {LIMIT_EVIDENCE})")
            items = []
            for ev in evidence:
                if isinstance(ev, dict) and set(ev) == {"files"}:
                    items.append({"files": _pattern(ev["files"], f"{where}, шаг {step}")})
                elif isinstance(ev, dict) and "field" in ev:
                    items.append(_field_evidence(ev, f"{where}, шаг {step}"))
                else:
                    raise SourcesError(f"{where}, шаг {step}: доказательство — {{\"files\": путь}} "
                                       "или {\"field\": поле, \"in\": [значения]} / {\"has\": [слова]}")
            clean_steps[step] = items
        rows = _rows_spec(src.get("rows"), where)
        files = src.get("files")
        if rows is not None:
            entries = [files] if isinstance(files, str) else files
            if not isinstance(entries, list) or not entries or len(entries) > LIMIT_PATTERNS \
                    or any(not isinstance(e, str) or "#" not in e for e in entries):
                raise SourcesError(f"{where}: строки таблиц берутся как \"файл#ключ\", например "
                                   f"\"docs/systems/*.md#К*\" — до {LIMIT_PATTERNS} таких путей")
            files = [dict(zip(("glob", "key"), _split(e, where))) for e in entries]
        else:
            files = _patterns(files, where)
            if src.get("groups"):
                raise SourcesError(f"{where}: группы бывают только у строк таблиц (\"rows\")")
        skip = [_row_mask(v, where) for v in _list(src.get("skip"), where, "skip")] if rows is not None \
            else _patterns(src["skip"], where) if src.get("skip") else []
        groups = _groups(src.get("groups"), where) if rows is not None else []
        for g in groups:
            for rid in g["rows"]:
                if not _row_matches(rid, [f"{f['glob']}#{f['key']}" for f in files]):
                    raise SourcesError(f"{where}, группа «{g['name']}»: строка {rid} не входит в \"files\" источника")
                if _row_matches(rid, skip):
                    raise SourcesError(f"{where}, группа «{g['name']}»: строка {rid} пропущена в \"skip\"")
            key = f"{g['rows'][0].partition('#')[0]}#{g['name']}".casefold()
            if key in group_keys:
                raise SourcesError(f"{where}: группа «{g['name']}» с тем же первым документом уже есть")
            group_keys.add(key)
        card = _card(src.get("card"), where, cards, kind)
        if card["fallback"] and (not src.get("cards_only") or not card["key"]):
            raise SourcesError(f"{where}: запасной источник требует ключ и cards_only")
        clean.append({"id": sid, "kind": kind, "files": files, "rows": rows, "groups": groups, "skip": skip,
                      "name": _templates(src.get("name") or "{stem}", where, required=True),
                      "idea": _templates(src.get("idea"), where), "names": {k: v.strip() for k, v in names.items()},
                      "steps": clean_steps, "cards_only": _flag(src.get("cards_only"), where, "cards_only"),
                      "card": card, "row_files": _row_files(src.get("row_files"), where, cards, kind, card["fields"])})
    return {"schema": SCHEMA, "sources": clean, "cards": cards}


def _flag(value: Any, where: str, what: str) -> bool:
    if value not in (None, True, False):
        raise SourcesError(f"{where}: \"{what}\" — true или false")
    return bool(value)


CARD_KEYS = ("also", "key", "resource_id", "variant_of", "same", "links", "cover", "fields", "bindings", "fallback")
VALUE_NAMES = "{value}"
ROW = "value>"              # ``{value>id}``: the column «id» of the row of a table whose files are looked for


def _card(value: Any, where: str, cards: Dict[str, Any], kind: str) -> Dict[str, Any]:
    """Which fields of a source's files are which fields of the card."""
    where = f"{where}, card"
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - set(CARD_KEYS):
        raise SourcesError(f"{where}: разделы {', '.join(CARD_KEYS)}")
    same = value.get("same") or {}
    if not isinstance(same, dict) or len(same) > LIMIT_FILES or any(
            not isinstance(k, str) or not isinstance(v, str) or not v.strip() for k, v in same.items()):
        raise SourcesError(f"{where}: \"same\" — имя файла без расширения → файл или ключ другой карточки той же вещи")
    links = value.get("links") or []
    links = [links] if isinstance(links, dict) else links
    if not isinstance(links, list) or len(links) > 10 or any(
            not isinstance(link, dict) or set(link) - {"items", "to", "word"}
            or any(not isinstance(v, str) or not v.strip() for v in link.values())
            or "items" not in link or "word" not in link for link in links):
        raise SourcesError(f"{where}: \"links\" — {{\"items\": поле со списком, \"to\": поле ключа, \"word\": поле или название связи}}")
    known = {f["id"]: f for g in card_fields.groups(cards, kind) for f in g["fields"]}
    # Optional per-record exceptions for older projects that cannot store an ID in their files.
    bindings = value.get("bindings", {})
    if not isinstance(bindings, dict) or len(bindings) > LIMIT_FILES:
        raise SourcesError(f"{where}: bindings должен сопоставлять файлы и связи")
    clean = {}
    for stem, entry in bindings.items():
        if not isinstance(stem, str) or not stem or not isinstance(entry, dict) or set(entry) - {"resource_id", "links", "fields"}:
            raise SourcesError(f"{where}: неверная связь карточки {stem}")
        rid, targets, files = entry.get("resource_id"), entry.get("links", {}), entry.get("fields", {})
        if rid is not None and (not isinstance(rid, str) or not re.fullmatch(r"r-[a-f0-9]{32}", rid)):
            raise SourcesError(f"{where}: неверный ID ресурса {stem}")
        if (not isinstance(targets, dict) or not isinstance(files, dict) or
                any(not isinstance(word, str) or not word.strip() or not isinstance(group, list) or not group or
                    len(group) > 100 or any(not isinstance(v, str) or not v.strip() for v in group)
                    for word, group in targets.items()) or
                any(known.get(k, {}).get("type") != "files" for k in files)):
            raise SourcesError(f"{where}: неверные связи или поля файлов для {stem}")
        clean[stem] = {"resource_id": rid, "links": targets,
                       "fields": {k: _patterns(patterns, where) for k, patterns in files.items()}}
    rules = value.get("fields") or {}
    if not isinstance(rules, dict):
        raise SourcesError(f"{where}: \"fields\" — поле карточки → поле файла")
    fields = {}
    for name, rule in rules.items():
        if name not in known:
            raise SourcesError(f"{where}: у вида {kind} нет поля карточки {name}. Есть: {', '.join(known)}")
        names: Dict[str, List[str]] = {}
        if isinstance(rule, dict):
            if set(rule) - {"from", "names"} or "from" not in rule:
                raise SourcesError(f"{where}, поле {name}: {{\"from\": поле файла, \"names\": \"вид:{{value}}\"}}")
            given = rule.get("names") or {}
            given = given if isinstance(given, dict) else {"": given}
            names = {str(k): _templates(v, f"{where}, поле {name}, names", required=True) for k, v in given.items()}
            if any(VALUE_NAMES not in t for v in names.values() for t in v):
                raise SourcesError(f"{where}, поле {name}: в names нужен {{value}} — значение, по которому ищется карточка")
            rule = rule["from"]
        paths = _patterns(rule, f"{where}, поле {name}") if known[name]["type"] == "files" \
            else _templates(rule, f"{where}, поле {name}", required=True)
        fields[name] = {"from": paths, "names": names}
    cover = _patterns(value["cover"], f"{where}, cover") if value.get("cover") else []
    return {"also": _templates(value.get("also"), f"{where}, also"), "key": _templates(value.get("key"), f"{where}, key"),
            "resource_id": _templates(value.get("resource_id"), f"{where}, resource_id"),
            "bindings": clean, "fallback": _flag(value.get("fallback"), where, "fallback"),
            "variant_of": _templates(value.get("variant_of"), f"{where}, variant_of"),
            "same": {k: v.strip().replace("\\", "/") for k, v in same.items()},
            "links": [{"to": "", **{k: v.strip() for k, v in link.items()}} for link in links],
            "cover": cover, "fields": fields}


def _row_files(value: Any, where: str, cards: Dict[str, Any], kind: str, fields: Dict[str, Any]) -> Dict[str, List[str]]:
    """Where the rows of a table keep files of their own. It stands beside the card and not in the rule of the field: a
    BuildBible that does not know it yet passes it by instead of refusing the whole description."""
    where = f"{where}, row_files"
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SourcesError(f"{where}: таблица карточки → пути файлов её строк")
    tables = {f["id"] for g in card_fields.groups(cards, kind) for f in g["fields"] if f["type"] == "table"} & set(fields)
    out = {}
    for name, paths in value.items():
        if name not in tables:
            raise SourcesError(f"{where}: {name} — не таблица из \"fields\" этой карточки")
        out[name] = _patterns(paths, f"{where}, {name}")
        if any(f"{{{ROW}" not in path for path in out[name]):
            raise SourcesError(f"{where}, {name}: в каждом пути есть {{value>столбец}} — чем строка отличается от других")
    return out


def _list(value: Any, where: str, what: str) -> List[Any]:
    if value is None:
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or len(items) > LIMIT_FILES:
        raise SourcesError(f"{where}: \"{what}\" — список")
    return items


def _field_evidence(ev: Dict[str, Any], where: str) -> Dict[str, Any]:
    """``{"field": f}`` — filled; with ``"in"`` — one of the values; with ``"has"`` — has one of the words."""
    if set(ev) - {"field", "in", "has"} or not isinstance(ev["field"], str) or not ev["field"].strip() \
            or ("in" in ev and "has" in ev):
        raise SourcesError(f"{where}: {{\"field\": поле}} и одно из \"in\" (значения) или \"has\" (слова)")
    out: Dict[str, Any] = {"field": ev["field"].strip()}
    if "in" in ev:
        wanted = ev["in"]
        if not isinstance(wanted, list) or not wanted or any(not isinstance(w, (str, int, float, bool)) for w in wanted):
            raise SourcesError(f"{where}: \"in\" — список значений")
        out["in"] = wanted
    if "has" in ev:
        words = ev["has"]
        if not isinstance(words, list) or not words or any(not isinstance(w, str) or not w.strip() for w in words):
            raise SourcesError(f"{where}: \"has\" — список слов")
        out["has"] = [w.strip() for w in words]
    return out


def _title(text: str) -> str:
    """A heading as a person reads it: no emphasis, no numbering («2. Механики»), no case."""
    text = re.sub(r"[*_`]+", "", text or "").strip()
    text = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", text)
    return " ".join(text.split()).casefold()


def _key(value: str, where: str) -> str:
    value = value.strip()
    if not value or len(value) > 40 or "/" in value:
        raise SourcesError(f"{where}: после «#» — ключ строки или маска ключа, например «К*»")
    return value


def _split(value: Any, where: str) -> Tuple[str, str]:
    """``file#key``: the file has an extension and no «#»; the key (or its mask) is what follows the first «#»."""
    if not isinstance(value, str) or "#" not in value:
        raise SourcesError(f"{where}: строка таблицы пишется как \"файл#ключ\": {value}")
    file, _, key = value.partition("#")
    file = _pattern(file, where)
    if not re.search(r"\.[A-Za-z0-9]{1,8}$", file):
        raise SourcesError(f"{where}: перед «#» — документ с расширением, например docs/a.md: {value}")
    return file, _key(key, where)


def _masked(text: str) -> bool:
    return any(c in text for c in "*?[")


def _row_id(value: Any, where: str) -> str:
    """``file#key`` of one row: no masks."""
    file, key = _split(value, where)
    if _masked(file) or _masked(key):
        raise SourcesError(f"{where}: строка группы называется точно, без масок: {value}")
    return f"{file}#{key}"


def _row_mask(value: Any, where: str) -> str:
    file, key = _split(value, where)
    return f"{file}#{key}"


def _row_matches(rid: str, masks: Iterable[str]) -> bool:
    file, _, key = rid.partition("#")
    for mask in masks:
        mfile, _, mkey = mask.partition("#")
        if fnmatch.fnmatchcase(file.casefold(), mfile.casefold()) and fnmatch.fnmatchcase(key, mkey):
            return True
    return False


def _rows_spec(value: Any, where: str) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"under", "key", "drop"} \
            or any(not isinstance(value.get(k), str) or not value[k].strip() or len(value[k]) > 200
                   for k in ("under", "key")):
        raise SourcesError(f"{where}: \"rows\" — {{\"under\": заголовок, \"key\": столбец ключа, "
                           "\"drop\": [строки, которые не вещи]}")
    drop = value.get("drop") or []
    if not isinstance(drop, list) or len(drop) > LIMIT_EVIDENCE or any(not isinstance(d, dict) for d in drop):
        raise SourcesError(f"{where}: \"drop\" — список условий на столбцы")
    under = HEADING.match(value["under"].strip())
    return {"under": _title(under.group(2) if under else value["under"]), "key": value["key"].strip(),
            "drop": [_field_evidence(d, f"{where}, drop") for d in drop]}


def _groups(value: Any, where: str) -> List[Dict[str, Any]]:
    items = value or []
    if not isinstance(items, list) or len(items) > LIMIT_GROUPS:
        raise SourcesError(f"{where}: \"groups\" — список до {LIMIT_GROUPS} групп")
    out, names, members = [], set(), set()
    for g in items:
        if not isinstance(g, dict) or set(g) - {"name", "rows", "idea"} or not isinstance(g.get("name"), str) \
                or not g["name"].strip() or len(g["name"]) > conveyor.NAME_LIMIT:
            raise SourcesError(f"{where}: группа — {{\"name\": имя вещи, \"rows\": [\"файл#ключ\", …]}}")
        name = " ".join(g["name"].split())
        if "/" in name:
            raise SourcesError(f"{where}: в имени группы «{name}» не бывает «/»")
        if name.casefold() in names:
            raise SourcesError(f"{where}: группа «{name}» дважды")
        names.add(name.casefold())
        rows = g.get("rows")
        if not isinstance(rows, list) or not rows or len(rows) > 100:
            raise SourcesError(f"{where}, группа «{name}»: \"rows\" — строки таблиц \"файл#ключ\"")
        rows = [_row_id(r, f"{where}, группа «{name}»") for r in rows]
        again = members.intersection(rows)
        if again:
            raise SourcesError(f"{where}: строка {sorted(again)[0]} в двух группах")
        members.update(rows)
        idea = g.get("idea")
        if idea is not None and (not isinstance(idea, str) or len(idea) > conveyor.TEXT_LIMIT - 200):
            raise SourcesError(f"{where}, группа «{name}»: \"idea\" — текст")
        out.append({"name": name, "rows": list(dict.fromkeys(rows)), "idea": (idea or "").strip()})
    return out


def _kinds(companion: Path) -> Dict[str, Dict[str, Any]]:
    spec = conveyor.active_spec(companion)
    if spec is None:
        raise SourcesError("У проекта нет конвейера: в его маршруте нет направления, которое описывает, "
                           "из чего состоит проект.")
    return {k["id"]: k for k in spec["kinds"]}


def load(companion: Path, *, kinds=None) -> Optional[Dict[str, Any]]:
    """The description of a project, checked against its conveyor; None when the project has none."""
    p = path(companion)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SourcesError(f"Описание источников не читается: {exc}")
    return validate(data, _kinds(Path(companion)) if kinds is None else kinds)


def save(companion: Path, data: Any, by: str, *, described: Optional[str] = None) -> Dict[str, Any]:
    """Check and keep a description (an agent describes the project once; the owner may edit the file too).
    Who described it is kept with it: every take handed in by it says so. ``described`` keeps the former author when
    only a part of it is changed. An agent does not change or drop the fields of cards the owner added."""
    companion = Path(companion)
    clean = validate(data, _kinds(companion))
    if by != "owner":
        now = clean["cards"]["fields"]
        try:
            before = json.loads(path(companion).read_text(encoding="utf-8-sig")).get("cards") or {}
        except (OSError, ValueError, AttributeError):
            before = {}
        owners = [f for f in before.get("fields") or [] if f.get("by") == "owner"]
        lost = [f["title"] for f in owners if f not in now]
        if lost:
            raise SourcesError(f"Поля карточки {', '.join(lost)} добавил владелец — оставь их в cards.fields как есть")
        if any(f.get("by") == "owner" and f not in owners for f in now):
            raise SourcesError("cards.fields: \"by\": \"owner\" ставит только владелец")
    ch._write_json(path(companion), {**data, "described_by": described or by})
    return clean


def effective(companion: Path):
    """Include detected folders only in the working view. Never serialize them through save()."""
    from .resource_folders import extend
    return extend(companion, load(companion))


def keeps(description: Optional[Dict[str, Any]]) -> bool:
    """Is the list of things kept by files: a description may also hold only the project's own fields of cards."""
    return bool(description and description["sources"])


def described_by(companion: Path) -> Optional[str]:
    try:
        by = json.loads(path(companion).read_text(encoding="utf-8-sig")).get("described_by")
        return by if isinstance(by, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def last(companion: Path) -> Optional[Dict[str, Any]]:
    try:
        return json.loads((Path(companion) / FOLDER / LAST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- reading the project ----------

class _Reader:
    """Files of the project as the description sees them, by the rules of the Studio's file viewer: a path stays
    inside the project, passes no link and no service folder (``.git``). One reader lives for one round."""

    def __init__(self, product: Path):
        self.product = product.resolve()
        self.cache: Dict[str, Any] = {}
        self.globs: Dict[str, List[str]] = {}
        self.folders: Dict[str, Optional[Path]] = {}
        self.paths: Dict[str, Optional[Path]] = {}
        self.unreadable: set = set()   # JSON files that are there but do not read (being saved, broken, too big)
        self.cut = False               # a pattern gave more than GLOB_LIMIT matches

    def inside(self, rel: str) -> Optional[Path]:
        if rel not in self.paths:
            self.paths[rel] = self._inside(rel)
        return self.paths[rel]

    def _inside(self, rel: str) -> Optional[Path]:
        try:
            *folders, name = viewer_files.clean_relative(rel)
        except ValueError:      # climbs out, is absolute, or names nothing at all
            return None
        folder = "/".join(folders)
        if folder not in self.folders:
            try:
                self.folders[folder] = viewer_files.resolve(self.product, folder, "dir")
            except ValueError:
                self.folders[folder] = None
        home = self.folders[folder]
        return viewer_files.file_in(home, name) if home is not None else None

    def json(self, rel: str) -> Any:
        if rel not in self.cache:
            p, value = self.inside(rel), None
            if p is not None:
                try:
                    if p.stat().st_size > LIMIT_JSON:
                        raise ValueError("too big")
                    value = json.loads(p.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    self.unreadable.add(rel)
            self.cache[rel] = value
        return self.cache[rel]

    def table(self, rel: str, under: str, key: str) -> Optional["_Table"]:
        """The rows of the table(s) under the heading ``under``, by the column ``key``; None when the document does
        not read now. A document without that heading has no rows."""
        cached = self.cache.get(("table", rel, under, key))
        if cached is not None or ("table", rel, under, key) in self.cache:
            return cached
        p, rows = self.inside(rel), None
        if p is not None:
            try:
                if p.stat().st_size > LIMIT_TEXT:
                    raise ValueError("too big")
                rows = _tables(p.read_text(encoding="utf-8-sig"), under, key, rel)
            except (OSError, ValueError):
                self.unreadable.add(rel)
        self.cache[("table", rel, under, key)] = rows
        return rows

    def glob(self, pattern: str) -> List[str]:
        if pattern not in self.globs:
            found = []
            for n, rel in enumerate(glob.iglob(pattern, root_dir=self.product)):
                if n >= GLOB_LIMIT:
                    self.cut = True
                    break
                rel = rel.replace("\\", "/")
                if self.inside(rel) is not None:
                    found.append(rel)
            self.globs[pattern] = sorted(found)
        return self.globs[pattern]


class _Row(dict):
    """One row of a table: column name → text. ``rel`` is the document, ``key`` the row's key, ``line`` its line."""

    def __init__(self, cells: Dict[str, str], rel: str, key: str, line: int):
        super().__init__(cells)
        self.rel, self.key, self.line = rel, key, line


_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _cells(line: str) -> List[str]:
    return [" ".join(_LINK.sub(r"\1", c).replace("`", "").replace("**", "").split()) for c in split_row(line)]


class _Table(dict):
    """Rows by key. ``found``: the document has the section with a table that has the key column — a document
    without it (renamed heading or column) must not make its things gone. ``doubles``: (key, line) of the rows whose key
    was already taken by a row above."""

    def __init__(self):
        super().__init__()
        self.found, self.doubles = False, []


def _tables(text: str, under: str, key: str, rel: str) -> _Table:
    rows = _Table()
    level, header, fence = 0, None, None
    lines = text.split("\n")
    for n, line in enumerate(lines):
        line = line.rstrip("\r")
        m = FENCE.match(line)
        if fence is not None:  # inside a fenced block: closed by the same mark, at least as long
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip()[len(m.group(1)):].strip():
                fence = None
            continue
        if m:
            fence, header = m.group(1), None
            continue
        m = HEADING.match(line)
        if m:
            depth, title = len(m.group(1)), _title(m.group(2) or "")
            if level and depth <= level:
                level = 0
            if not level and title == under:
                level = depth
            header = None
            continue
        if not level:
            continue
        if not line.strip().startswith("|"):
            header = None
            continue
        cells = _cells(line)
        if header is None:
            following = lines[n + 1].rstrip("\r") if n + 1 < len(lines) else ""
            if re.fullmatch(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*", following):
                header = cells
                rows.found = rows.found or key in header
            continue
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
            continue
        row = {}
        for i, h in enumerate(header):
            if h and h not in row:
                row[h] = cells[i] if i < len(cells) else ""
        k = row.get(key, "").strip()
        if not k:
            continue
        if k in rows:
            rows.doubles.append((k, n + 1))
        else:
            rows[k] = _Row(row, rel, k, n + 1)
    return rows


def _field(data: Any, dotted: str) -> Any:
    if isinstance(data, _Row):
        return data.get(dotted)
    for key in dotted.split("."):
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def _value(reader: _Reader, rel: str, data: Any, name: str) -> Optional[str]:
    p = PurePosixPath(rel)
    builtin = {"stem": data.key if isinstance(data, _Row) else p.stem, "file": rel, "dir": str(p.parent)}
    if name in builtin:
        return builtin[name]
    if ">" in name:
        ref_field, _, inner = name.partition(">")
        ref = _field(data, ref_field.strip())
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip().replace("\\", "/")
        if reader.inside(ref) is None:
            return None
        if inner.strip() == "..":
            return str(PurePosixPath(ref).parent)
        value = _field(reader.json(ref), inner.strip())
    else:
        value = _field(data, name.strip())
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    value = str(value).strip()
    return value or None


def raw_value(reader: _Reader, rel: str, data: Any, rule: str) -> Any:
    """What a rule of a card's field gives, as it is in the file: a field, a field of the file another field names
    (``a>b.c``), or a template."""
    if "{" in rule:
        return _render(reader, rel, data, rule)
    if ">" not in rule:
        return _field(data, rule.strip())
    ref_field, _, inner = rule.partition(">")
    ref = _field(data, ref_field.strip())
    if not isinstance(ref, str) or not ref.strip():
        return None
    return _field(reader.json(ref.strip().replace("\\", "/")), inner.strip())


def files_of(reader: _Reader, rel: str, data: Any, patterns: List[str], row: Optional[Dict[str, str]] = None) -> List[str]:
    """Files of the project the patterns of a card's field name, each once, in the order of the patterns; ``row`` — of one row of a table."""
    out: List[str] = []
    for template in patterns:
        pattern = _render(reader, rel, data, template, pattern=True, row=row)
        if not pattern:
            continue
        try:
            pattern = _pattern(pattern, "файлы карточки")
        except SourcesError:
            continue
        out += [f for f in reader.glob(pattern) if f not in out]
    return out


def _render(reader: _Reader, rel: str, data: Any, template: str, pattern: bool = False, row: Optional[Dict[str, str]] = None) -> Optional[str]:
    """``pattern``: the template is a path pattern — a value put into it is a literal name, not a mask."""
    missing = False

    def one(m: "re.Match[str]") -> str:
        nonlocal missing
        name = m.group(1)
        value = (row or {}).get(name[len(ROW):]) if name.startswith(ROW) else _value(reader, rel, data, name)
        if value is None:
            missing = True
            return ""
        return glob.escape(value) if pattern else value
    out = PLACEHOLDER.sub(one, template)
    return None if missing else out.strip()


def _first(reader: _Reader, rel: str, data: Any, templates: List[str]) -> Optional[str]:
    for template in templates:
        value = _render(reader, rel, data, template)
        if value:
            return value
    return None


def _evidence(reader: _Reader, rel: str, data: Any, items: List[Dict[str, Any]]) -> Optional[Tuple[str, List[str]]]:
    """The first evidence that holds: the note of the take and its files."""
    for ev in items:
        if "files" in ev:
            pattern = _render(reader, rel, data, ev["files"], pattern=True)
            if not pattern:
                continue
            try:
                pattern = _pattern(pattern, "доказательство")
            except SourcesError:
                continue
            found = reader.glob(pattern)
            if found:
                more = f" и ещё {len(found) - EVIDENCE_FILES}" if len(found) > EVIDENCE_FILES else ""
                return f"В проекте есть: {', '.join(found[:3])}{more}", found[:EVIDENCE_FILES]
        else:
            value = _field(data, ev["field"])
            wanted = ev.get("in")
            if value in (None, "", [], {}) or (wanted is not None and value not in wanted):
                continue
            if "has" in ev and not (isinstance(value, str)
                                    and any(w.casefold() in value.casefold() for w in ev["has"])):
                continue
            if isinstance(data, _Row):
                return f"{rel}, {data.key}: {ev['field']} — {str(value)[:200]}", [rel]
            if isinstance(value, (str, int, float, bool)):
                shown = value
            elif isinstance(value, list) and all(isinstance(v, (str, int, float)) for v in value):
                shown = ", ".join(str(v) for v in value[:5]) + (f" и ещё {len(value) - 5}" if len(value) > 5 else "")
            else:
                shown = "заполнено"
            return f"В файле {rel}: {ev['field']} — {str(shown)[:200]}", [rel]
    return None


def product_of(companion: Path) -> Path:
    product = Path(ch.source_path(Path(companion), "product"))
    if not product.is_dir():  # a drive not plugged in must not mark every thing gone
        raise ValueError("папки проекта нет на этом компьютере")
    return product


def wanted(companion: Path, description: Dict[str, Any], *, reader: Optional[_Reader] = None,
           steps_for: Optional[Callable[[Dict[str, Any], str], bool]] = None
           ) -> Tuple[List[Dict[str, Any]], List[str], bool, set]:
    """What the project's files say the list of things is: one row per file, the problems met, and whether the list
    is whole (a list cut by a limit must not mark the things past the cut gone). A row read from a file that does
    not read now (being saved, broken) is ``sure`` False: its thing is kept as it is until the file reads again.
    ``from`` is the source's id and ``members`` the files (or rows) of the thing. ``steps_for(source, file)`` False
    skips looking for evidence of steps, which nobody will hand in."""
    reader = reader or _Reader(product_of(companion))
    rows, problems, seen, whole, held = [], [], set(), True, set()
    reader.cut |= description.get("limited", False)
    claimed = None
    for src in description["sources"]:
        if "folders" in src:
            from .resource_folders import claimed_files, collect
            if claimed is None:
                claimed = claimed_files(reader, description, rows, seen)
            rows.extend(collect(reader, src, claimed, problems))
            continue
        if src["rows"] is not None:
            got, cut = _table_things(reader, src, seen, problems, held, steps_for)
            rows += got
            whole = whole and not cut
            continue
        files: List[str] = []
        for pattern in src["files"]:
            files += [f for f in reader.glob(pattern) if f not in files]
        files = [f for f in files if not any(fnmatch.fnmatch(f, s) for s in src["skip"])]
        if len(files) > LIMIT_FILES:
            problems.append(f"Источник {src['id']}: файлов {len(files)}, беру первые {LIMIT_FILES}")
            files, whole = files[:LIMIT_FILES], False
        for rel in files:
            if rel in seen:
                problems.append(f"Файл {rel} попал в два источника — беру первый")
                continue
            seen.add(rel)
            before = len(reader.unreadable)
            data = reader.json(rel) if rel.lower().endswith(".json") else None
            stem = PurePosixPath(rel).stem
            given = src["names"].get(stem) or _first(reader, rel, data, src["name"])
            name = given or stem
            idea = _first(reader, rel, data, src["idea"]) or ""
            steps = {}
            for step, items in (src["steps"] if steps_for is None or steps_for(src, rel) else {}).items():
                found = _evidence(reader, rel, data, items)
                if found:
                    steps[step] = found
            sure = len(reader.unreadable) == before
            if not sure:
                problems.append(f"{rel}: файл или карточка, на которую он ссылается, сейчас не читается — "
                                "вещь оставлена как есть до следующей сверки")
            rows.append({"source": rel, "kind": src["kind"], "name": name[:conveyor.NAME_LIMIT].strip(),
                         "named": bool(given), "sure": sure, "idea": idea[:conveyor.TEXT_LIMIT - 200], "steps": steps,
                         "from": src["id"], "cards_only": src["cards_only"], "members": [(rel, data)]})
    if reader.cut:
        problems.append(f"Какой-то путь даёт больше {GLOB_LIMIT} файлов — сузьте его в описании")
        whole = False
    from . import resource_ids
    resource_ids.describe(companion, rows, description, reader, problems)
    return rows, list(dict.fromkeys(problems)), whole, held  # one document read by several sources says it once


def _group_note(members: List[_Row], found: List[Tuple[str, List[str]]]) -> str:
    """«По строкам таблицы docs/a.md: Б2 — в коде, Б3 — владелец играл»: each document once, each row short."""
    by_doc: Dict[str, List[str]] = {}
    for r, (note, _) in zip(members, found):
        short = note.removeprefix(f"{r.rel}, ")
        short = re.sub(r"^(.+?): [^—]+ — ", r"\1 — ", short) if short.startswith(f"{r.key}: ") else short
        by_doc.setdefault(r.rel, []).append(short)
    return "По строкам таблицы " + "; ".join(f"{doc}: {', '.join(rows)}" for doc, rows in by_doc.items())


def _table_things(reader: _Reader, src: Dict[str, Any], seen: set, problems: List[str], held: set,
                  steps_for: Optional[Callable[[Dict[str, Any], str], bool]] = None) -> Tuple[List[Dict[str, Any]], bool]:
    """The things of a table source: a row of its own, or a group of rows. A document that does not read now, or
    has no such section any more, goes to ``held``: its things are kept as they are. ``cut``: the list is cut."""
    spec, taken, dropped, cut = src["rows"], {}, set(), False
    for entry in src["files"]:
        for rel in reader.glob(entry["glob"]):
            table = reader.table(rel, spec["under"], spec["key"])
            if table is None or not table.found:
                if table is None:
                    problems.append(f"{rel}: документ сейчас не читается — его вещи оставлены как есть")
                held.add(rel.casefold())
                continue
            for key, line in table.doubles[:5]:
                problems.append(f"{rel}, строка {line}: номер {key} уже занят строкой {table[key].line}, поэтому этой строки в списке вещей нет. Дайте ей свой номер")
            for key, row in table.items():
                rid = f"{rel}#{key}"
                if not fnmatch.fnmatchcase(key, entry["key"]) or rid in taken or _row_matches(rid, src["skip"]):
                    continue
                if any(_evidence(reader, rel, row, [d]) for d in spec["drop"]):
                    dropped.add(rid)
                    continue
                if rid in seen:
                    problems.append(f"Строка {rid} попала в два источника — беру первый")
                    continue
                seen.add(rid)
                taken[rid] = row
    if len(taken) > LIMIT_FILES:
        problems.append(f"Источник {src['id']}: строк {len(taken)}, беру первые {LIMIT_FILES}")
        taken, cut = dict(list(taken.items())[:LIMIT_FILES]), True
    out: List[Dict[str, Any]] = []

    def thing(source: str, name: str, named: bool, idea: str, members: List[Optional[_Row]]) -> Dict[str, Any]:
        steps = {}
        for step, items in (src["steps"] if steps_for is None or steps_for(src, source) else {}).items():
            found = [_evidence(reader, r.rel, r, items) if r is not None else None for r in members]
            if found and all(found):
                note = found[0][0] if len(found) == 1 else _group_note(members, found)
                files = list(dict.fromkeys(x for f in found for x in f[1]))
                steps[step] = note[:1500], files[:EVIDENCE_FILES]
        return {"source": source, "kind": src["kind"], "name": name[:conveyor.NAME_LIMIT].strip(), "named": named,
                "sure": True, "idea": idea[:conveyor.TEXT_LIMIT - 200], "steps": steps,
                "from": src["id"], "cards_only": src["cards_only"], "members": [(r.rel, r) for r in members if r is not None]}

    by_id = {rid.casefold(): rid for rid in taken}  # the description may write a path in another case (Windows)
    lost = {rid.casefold() for rid in dropped}
    grouped = set()
    for g in src["groups"]:
        members: List[Optional[_Row]] = []
        for rid in g["rows"]:
            found = by_id.get(rid.casefold())
            if found is not None:
                members.append(taken[found])
                grouped.add(found)
            elif rid.casefold() not in lost:  # a cut row has left the group; a missing one holds every step
                members.append(None)
                problems.append(f"Группа «{g['name']}»: строки {rid} нет в документе или её взял другой источник — "
                                "шаги группы ждут её")
        if not any(members):
            continue  # every row of the group is gone or cut: the thing is gone (or held with its document)
        source = f"{g['rows'][0].partition('#')[0]}#{g['name']}"
        if source in seen:
            problems.append(f"Группа «{g['name']}»: такая вещь уже есть у другого источника — беру первую")
            continue
        seen.add(source)
        idea = g["idea"] or "; ".join(_first(reader, r.rel, r, src["name"]) or r.key for r in members if r)
        out.append(thing(source, g["name"], True, idea, members))
    for rid, row in taken.items():
        if rid in grouped:
            continue
        given = src["names"].get(rid) or src["names"].get(row.key) or _first(reader, row.rel, row, src["name"])
        out.append(thing(rid, given or row.key, bool(given), _first(reader, row.rel, row, src["idea"]) or "", [row]))
    return out, cut


# ---------- keeping the list in step ----------

def _lock(companion: Path) -> threading.Lock:
    key = str(Path(companion).resolve()).lower()
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _norm(name: str) -> str:
    return " ".join(str(name).split()).casefold()


def sync(companion: Path) -> Dict[str, Any]:
    """One round: bring the list of things in step with the project's files. Returns what it did; a project
    without a description is left alone (``described`` False)."""
    companion = Path(companion)
    report: Dict[str, Any] = {"described": False, "added": 0, "taken_over": 0, "renamed": 0, "gone": 0,
                              "back": 0, "submitted": 0, "later": 0, "problems": []}
    with _lock(companion):
        try:
            description = effective(companion)
        except SourcesError as exc:
            report["problems"].append(str(exc))
            return _remember(companion, report)
        if not keeps(description):
            return report
        report["described"] = True
        view = conveyor.state(companion, milestone=False)
        live = {t["id"]: t for t in view.get("things", [])}
        by_source = {t["source"]: t for t in live.values() if t.get("source")}
        try:
            from . import cards
            reader = _Reader(product_of(companion))
            rows, report["problems"], whole, held = wanted(
                companion, description, reader=reader, steps_for=lambda src, source: not src["cards_only"] or source in by_source)
            index = cards._source_index(description, rows, reader, report["problems"])
            bindings = cards._Bindings(companion, index, live)
        except ValueError as exc:
            report["problems"].append(f"Проект не читается: {exc}")
            return _remember(companion, report)
        except (OSError, KeyError) as exc:
            log.exception("Сверка конвейера: проект не читается")
            report["problems"].append(f"Проект не читается ({type(exc).__name__})")
            return _remember(companion, report)
        who = described_by(companion)
        by_note = f" Что считать доказательством, описал {who.removeprefix('agent:')}." if who else ""
        from collections import Counter
        by_resource = {t["resource_id"]: t for t in live.values()}
        present_paths = {row["source"] for row in rows}
        free = {}
        for t in live.values():
            if not t.get("source"):
                free.setdefault((t["kind"], _norm(t["name"])), []).append(t)
        counts = Counter((row["kind"], _norm(row["name"])) for row in rows)
        reserved = set(bindings.source_ids.values())
        raw = _source_names(companion)
        # A thing the owner removed stays removed while its file is still there: not added again every round.
        spec = conveyor.active_spec(companion)
        every, _ = conveyor._replay(ch.read_events(companion), spec) if spec else ({}, [])
        removed = {t["source"] for t in every.values() if t["removed"] and t.get("source")}

        def attempt(what: str, fn: Callable[[], Any]) -> Any:
            try:
                return fn()
            except (conveyor.ConveyorError, PermissionError, TimeoutError, ValueError) as exc:
                report["problems"].append(f"{what}: {exc}")
                return None

        present = set()
        for row in rows:
            present.add(row["source"])
            source = row["source"]
            if index.cards[source]["same_as"] or not row["sure"]:
                continue
            if source in bindings.conflicts:
                problem = f"{source}: {bindings.warnings[(None, source)]}"
                if problem not in report["problems"]:
                    report["problems"].append(problem)
                continue
            parts = index.parts(source)
            if any(not p["sure"] or p["source"] in removed for p in parts):
                continue
            rid = bindings.source_ids[source]
            match = by_resource.get(rid)
            t = match if match and bindings.primary.get(match["id"]) == source and match.get("source") in present_paths else None
            if not t and match and row["source"] not in removed:
                old = match.get("source")
                if old and (not whole or old in present_paths):
                    report["problems"].append(f'{row["source"]}: у ресурса уже есть источник {old}')
                    continue
                def attach():
                    return conveyor.change_thing(companion, AUTHOR, match["id"], source=row["source"],
                                                 source_name=row["name"], source_gone=False)
                if not attempt(row["name"], attach):
                    continue
                if old:
                    present.add(old)
                t = match
                report["taken_over"] += 1
            if (t is None and (row["cards_only"] or row["source"] in removed)) or not row["sure"]:
                continue  # a card that nobody took into work is not a thing of the conveyor
            if t is None:
                # Only the original keyless imports support adoption by a unique name.
                key = (row["kind"], _norm(row["name"]))
                choices = [f for f in free.get(key, ()) if f["resource_id"] not in reserved]
                if len(parts) == 1 and not row["declared_id"] and not row["card_key"] and choices:
                    if len(choices) != 1 or counts[key] != 1:
                        report["problems"].append(f'{row["name"]}: неоднозначное имя, нужен ID ресурса')
                        continue
                    t = choices[0]
                if t is not None:
                    if attempt(row["name"], lambda t=t, row=row: conveyor.change_thing(
                            companion, AUTHOR, t["id"], source=row["source"], source_name=row["name"])):
                        report["taken_over"] += 1
                    else:
                        continue
                else:
                    event = attempt(row["name"], lambda row=row: conveyor.add_thing(
                        companion, AUTHOR, row["kind"], row["name"], idea=row["idea"], source=row["source"],
                        resource_id=rid))
                    if event:
                        report["added"] += 1
                        t = {"id": event["target"], "kind": row["kind"], "name": row["name"], "steps": [],
                             "source_gone": False}
                if t is None:
                    continue
            else:
                if t["kind"] != row["kind"]:
                    report["problems"].append(f"{row['source']}: вещь «{t['name']}» другого вида — оставляю как есть")
                    continue
                if t.get("source_gone"):
                    if attempt(t["name"], lambda t=t: conveyor.change_thing(companion, AUTHOR, t["id"], source_gone=False)):
                        report["back"] += 1
                before = raw.get(t["id"])
                if row["named"] and before is not None and before != row["name"]:
                    # Renamed in the file: follow it, unless a person renamed the thing in the Studio.
                    if t["name"] == before:
                        if attempt(t["name"], lambda t=t, row=row: conveyor.change_thing(
                                companion, AUTHOR, t["id"], name=row["name"], source_name=row["name"])):
                            report["renamed"] += 1
                    else:
                        attempt(t["name"], lambda t=t, row=row: conveyor.change_thing(
                            companion, AUTHOR, t["id"], source_name=row["name"]))
            steps = {s["id"]: s for s in t.get("steps") or []}
            for step, (note, files) in row["steps"].items():
                s = steps.get(step)
                if s is not None and not conveyor.not_begun(s):
                    continue  # worked on, decided, returned or reopened: the owner's and people's, not ours
                if report["submitted"] >= SUBMIT_LIMIT:
                    report["later"] += 1
                    continue
                if attempt(f"{t['name']} · {step}", lambda t=t, step=step, note=note, files=files: conveyor.step_action(
                        companion, AUTHOR, t["id"], step, "submit", f"По файлам проекта. {note}.{by_note}",
                        files=files, ai=False, untouched=True)):
                    report["submitted"] += 1
        for source, t in by_source.items():
            if not path(companion).is_file() and not source.startswith("resources/"):
                continue  # automatic discovery cannot retire a previously configured source
            if whole and source not in present and not t.get("source_gone"):
                document = ROW_SOURCE.match(source)
                if document and document.group(1).casefold() in held:
                    report["problems"].append(f"«{t['name']}»: в документе {document.group(1)} не нашлось раздела "
                                              "с таблицей — вещь оставлена как есть")
                    continue
                if attempt(t["name"], lambda t=t: conveyor.change_thing(companion, AUTHOR, t["id"], source_gone=True)):
                    report["gone"] += 1
        return _remember(companion, report)


def _source_names(companion: Path) -> Dict[str, Optional[str]]:
    """The name each thing had in its file at the last round (the journal keeps it with the thing)."""
    names: Dict[str, Optional[str]] = {}
    for e in ch.read_events(companion):
        if e.get("kind") in ("thing_added", "thing_changed") and "source_name" in e:
            names[str(e.get("target"))] = e["source_name"]
    return names


def _remember(companion: Path, report: Dict[str, Any]) -> Dict[str, Any]:
    report = {**report, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        ch._write_json(Path(companion) / FOLDER / LAST, report)
    except OSError:
        log.exception("Итог сверки конвейера не записан")
    return report


def described(companions: Iterable[Path]) -> List[Path]:
    from .resource_folders import roots
    return [Path(c) for c in companions if path(c).is_file() or "resources" in roots(c)]


class Keeper:
    """The background round: shortly after the start and then every few minutes, for every project that has a
    description. A project without one costs a single file check."""

    def __init__(self, companions: Callable[[], Iterable[Path]], first_delay: float = FIRST_DELAY, every: float = EVERY):
        self.companions, self.first_delay, self.every = companions, first_delay, every
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="conveyor-sources", daemon=True)
            self.thread.start()

    def _loop(self) -> None:
        delay = self.first_delay
        while not self.stop_event.wait(delay):
            try:
                companions = described(self.companions())
            except Exception:  # noqa: BLE001 - the list of projects failed: try again next round
                log.exception("Список проектов для сверки конвейера не получен")
                companions = []
            for companion in companions:
                if self.stop_event.is_set():
                    return
                try:
                    sync(companion)
                except Exception:  # noqa: BLE001 - one project must not stop the others
                    log.exception("Сверка конвейера с файлами проекта не удалась: %s", companion)
            delay = self.every

    def stop(self) -> None:
        self.stop_event.set()
