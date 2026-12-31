"""Where to look for something new, by direction: what already does the work, what to take instead, and which
outside places to open with which words.

``catalog/where_to_look.json`` holds the directions and the places. A direction names needs of ``needs.json``;
the tools for them, best first, are its proven part and each other's replacements. A place is an outside site
with the address of its own search, ``{q}`` stands for the words. The Studio fetches nothing from there: a
person or an agent opens the link. The core names no product and no site: they are data.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote_plus

from . import catalog, needs, programs
from .changes import _read_json
from .environment import beyond, inspect_environment

SCHEMA = "bb.where/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "where_to_look.json"
_TOPIC = {"id", "title", "needs", "places", "words"}
_PLACE = {"id", "title", "url", "about", "search", "lang", "login"}
NEAREST = 4  # places named beside a need nothing covers


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate(data: Any) -> List[str]:
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA:
        return [f"not a {SCHEMA} document"]
    problems: List[str] = []
    places = {p.get("id"): p for p in data.get("places") or [] if isinstance(p, dict)}
    if len(places) != len(data.get("places") or []):
        problems.append("a place is repeated or has no id")
    for ident, place in places.items():
        if set(place) - _PLACE:
            problems.append(f"{ident}: unknown fields {sorted(set(place) - _PLACE)}")
        if not all(_text(place.get(k)) for k in ("id", "title", "url", "about")):
            problems.append(f"{ident}: id, title, url and about are texts")
        for key in ("url", "search"):
            if key in place and not str(place[key]).startswith("https://"):
                problems.append(f"{ident}: {key} must be an https address")
        if "search" in place and str(place["search"]).count("{q}") != 1:
            problems.append(f"{ident}: search has one {{q}} for the words")
    seen, used = set(), set()
    for topic in data.get("topics") or []:
        ident = topic.get("id")
        if ident in seen or not _text(ident):
            problems.append(f"direction {ident!r} is repeated or has no id")
        seen.add(ident)
        if set(topic) - _TOPIC or not all(_text(topic.get(k)) for k in ("title", "words")):
            problems.append(f"{ident}: a direction has id, title, needs, places and words")
        problems += [f"{ident}: no need {n}" for n in topic.get("needs") or [] if (needs.find(n) or {}).get("id") != n]
        problems += [f"{ident}: no place {p}" for p in topic.get("places") or [] if p not in places]
        if not topic.get("places"):
            problems.append(f"{ident}: no places to look in")
        used |= set(topic.get("places") or [])
    problems += [f"{p}: no direction leads here" for p in places if p not in used]
    return problems


def load(path: Path = BUILTIN) -> Dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = validate(data)
    if problems:
        raise ValueError(f"{Path(path).name}: {'; '.join(problems[:5])}")
    return data


def address(place: Dict[str, Any], words: str) -> str:
    """The place opened on these words; one without a search of its own is opened as it is."""
    words = " ".join(str(words or "").split())
    return place["search"].replace("{q}", quote_plus(words)) if words and place.get("search") else place["url"]


def _state(row: Dict[str, Any], unfit: Dict[str, str]) -> Dict[str, Any]:
    from .machine_tools import PRESENT
    if row.get("status") in PRESENT:
        return {"state": "here"}
    if row.get("decision") == "not_needed":
        return {"state": "declined", "why": row.get("decision_reason") or ""}
    why = unfit.get(row["id"])
    return {"state": "unfit", "why": why} if why else {"state": "offer"}


_ORDER = {"here": 0, "offer": 1, "unfit": 2, "declined": 3}


def options(need: Dict[str, Any], rows: Dict[str, Dict[str, Any]], unfit: Dict[str, str]) -> List[Dict[str, Any]]:
    """Everything known to do the work: what is on this computer, then what fits it, then what does not and why.
    A program that is neither here nor has a page to take it from is not named."""
    found, taken = [], set()
    for ref in need["by"]:
        for row in needs.matching(ref, rows):
            if row["id"] in taken or row.get("installed_as") in taken or row.get("limited"):
                continue
            told = _state(row, unfit)
            site = row.get("site") or (row.get("where") if row["kind"] == "candidate" else None)
            if told["state"] != "here" and not site:
                continue
            taken.add(row["id"])
            found.append({"ref": row["id"], "title": row["title"], **told,
                          **{k: v for k, v in (("license", row.get("license")), ("about", row.get("detail")), ("site", site)) if v}})
    return sorted(found, key=lambda o: _ORDER[o["state"]])


def rows_of(state_dir: Path, decisions: Dict[str, Any], kept: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    """The registry of the computer (``kept``, or the one it keeps), with the catalog's own word on candidates. Where
    none is built yet, the programs are named from their catalog and the tools of BuildBible from its sections."""
    from . import machine_tools
    if kept is None:
        kept = (machine_tools.load(state_dir) or {}).get("tools")
    if kept is None:
        kept = machine_tools._studio_tools(state_dir, []) + [
            {"id": f"{'page' if e['kind'] == 'page' else 'program'}:{cid}", "title": e["title"], "kind": e["kind"], "status": "not_found",
             "detail": e.get("gives"), "site": e.get("site")} for cid, e in programs.load().items()]
    rows = {r["id"]: r for r in needs.catalog_rows(decisions)}
    for row in kept:
        if row["kind"] != "candidate":
            rows[row["id"]] = row
        elif row["id"] in rows:  # the registry only adds that it is installed; the rest is newer in the catalog
            rows[row["id"]].update({k: row[k] for k in ("status", "installed_as") if k in row})
    return rows


def guide(state_dir: Path, env: Optional[Dict[str, Any]] = None, kept: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The whole map for the screen: directions with their needs and tools, and the places by id."""
    from .reporting import community
    data, candidates = load(), catalog.load_catalog()["candidates"]
    env = env or inspect_environment(Path(state_dir))
    rows = rows_of(Path(state_dir), _read_json(catalog._registry_path(state_dir), {}).get("decisions", {}), kept)
    silent = {f"candidate:{c['id']}" for c in candidates if catalog.vram_unknown(c)}
    unfit = {f"candidate:{c['id']}": "; ".join(beyond(c.get("requirements") or {}, env)) for c in candidates}
    topics = []
    for topic in data["topics"]:
        listed = []
        for ident in topic["needs"]:
            need = needs.find(ident)
            listed.append({"id": ident, "title": need["title"], "why": need.get("why", ""),
                           "words": need.get("words") or topic["words"], "options": [{**o, "vram_unknown": True} if o["ref"] in silent and o["state"] == "offer" else o
                                       for o in options(need, rows, unfit)]})
        topics.append({**topic, "needs": listed})
    return {"checked_at": data.get("checked_at"), "discuss": community()["ideas"], "topics": topics, "places": {p["id"]: p for p in data["places"]}}


def nearest(need: Dict[str, Any]) -> List[Dict[str, str]]:
    """A few places to look for what covers this need, already opened on its words. Nothing for a need no direction has."""
    data = load()
    topic = next((t for t in data["topics"] if need.get("id") in t["needs"]), None)
    if topic is None:
        return []
    places = {p["id"]: p for p in data["places"]}
    words = need.get("words") or topic["words"]
    return [{"title": places[p]["title"], "url": address(places[p], words)}
            for p in topic["places"] if places[p].get("search")][:NEAREST]


def _said(option: Dict[str, Any], mark: Dict[str, str]) -> str:
    """Одна строка про программу или модель: что с ней на этой машине и под какой она лицензией."""
    about = [mark.get(option["state"]), option.get("why"),
             "сколько видеопамяти, автор не назвал" if option.get("vram_unknown") else "", option.get("license")]
    told_about = ", ".join(x for x in about if x)
    return f"{option['title']} ({told_about})" if told_about else option["title"]


def told(state_dir: Path, topic: str = "", words: str = "") -> str:
    """The same for an agent, short: the directions, or one of them with its tools and ready links."""
    data = load()
    key = " ".join(topic.split()).casefold()
    if not key:
        return "\n".join(["Направления (where_to_look(topic=…)):", *(f"- {t['id']} — {t['title']}" for t in data["topics"])])
    need = needs.find(topic)
    one = next((t for t in data["topics"] if key in (t["id"], t["title"].casefold())), None) \
        or next((t for t in data["topics"] if need and need["id"] in t["needs"]), None)
    if one is None:
        raise ValueError(f"Нет направления «{topic}». Есть: {', '.join(t['id'] for t in data['topics'])}")
    seen = guide(Path(state_dir))
    full = next(t for t in seen["topics"] if t["id"] == one["id"])
    mark = {"here": "есть на компьютере", "unfit": "не подходит", "declined": "владелец отказался"}
    lines = [f"{one['title']}. Чем это делают, лучшее первым; остальные — замены:"]
    chosen = [n for n in full["needs"] if need and n["id"] == need["id"]] or full["needs"]
    for item in chosen:
        lines.append(f"- {item['title']}: " + ("; ".join(_said(o, mark) for o in item["options"]) or "готового не нашлось"))
    query = words or (need or {}).get("words") or one["words"]
    lines.append(f"Где искать новое, слова «{query}»:")
    lines += [f"- {p['title']}: {address(p, query)} — {p['about']}" for p in (seen["places"][i] for i in one["places"])]
    lines.append("Находку проверь: лицензия, дата последней правки, запуск на этой машине. Ставит её только владелец. "
                 "Полезную всем предложи владельцу вынести на обсуждение BuildBible.")
    return "\n".join(lines)
