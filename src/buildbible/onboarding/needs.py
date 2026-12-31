"""What a project needs, and what on this computer (or in the catalogs) covers it.

``catalog/needs.json`` is one dictionary of needs. A need has a plain title, the other names the same
thing goes by in the data (``aliases``: the wizard, the detectors, the program and candidate catalogs
all name needs in words) and ``by`` — what covers it, best first. An entry of ``by`` is an id of the
machine's registry (``machine_tools``): ``program:…``, ``tool:…``, ``skill:…``, ``mcp:…``, ``command:…``
and so on, a ``*`` stands for any letters; ``candidate:…`` is a ready-made thing not installed yet. The
first one that is on this computer covers the need, so one need brings one tool, not five.

An empty ``by`` is an honest gap: nothing is known to do it. A tool on the computer must never be called
a gap, and a gap must never be hidden; both are checked by ``tests/test_needs.py``.

``shelves`` sorts the needs of a project onto four shelves: what is here already, what has to be
installed, what may come in handy, and what nothing covers. Nothing is installed or changed here.
The core names no product: the dictionary is data.
"""
from __future__ import annotations

import fnmatch
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SCHEMA = "bb.needs/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "needs.json"
NEED_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
REF = re.compile(r"^(program|page|service|runtime|operation|agent_client|command|skill|tool|mcp|candidate):[A-Za-z0-9_.*-]{1,80}$")
_FIELDS = {"id", "title", "aliases", "by", "why", "words"}


def _key(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def validate(data: Any) -> List[str]:
    """Problems of the dictionary itself; ids of ``by`` are checked against the catalogs by the tests."""
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA or not isinstance(data.get("needs"), list):
        return [f"not a {SCHEMA} document with a list of needs"]
    problems: List[str] = []
    ids, names = set(), {}
    for entry in data["needs"]:
        ident = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(ident, str) or not NEED_ID.match(ident):
            problems.append(f"bad need id: {ident!r}")
            continue
        if ident in ids:
            problems.append(f"{ident}: id repeated")
        ids.add(ident)
        if set(entry) - _FIELDS:
            problems.append(f"{ident}: unknown fields {sorted(set(entry) - _FIELDS)}")
        if not isinstance(entry.get("title"), str) or not entry["title"].strip():
            problems.append(f"{ident}: no title")
        aliases = entry.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(a, str) and a.strip() for a in aliases):
            problems.append(f"{ident}: aliases is a list of words")
            aliases = []
        for name in [entry.get("title"), *aliases]:
            other = names.setdefault(_key(name), ident)
            if other != ident:
                problems.append(f"{ident}: «{name}» already belongs to {other}")
        if "words" in entry and (not isinstance(entry["words"], str) or not entry["words"].strip()):
            problems.append(f"{ident}: words is what to type into a search")
        by = entry.get("by")
        if not isinstance(by, list) or not all(isinstance(r, str) and REF.match(r) for r in by):
            problems.append(f"{ident}: by is a list of registry ids like program:<id>")
    return problems


def load(path: Path = BUILTIN) -> List[Dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = validate(data)
    if problems:
        raise ValueError(f"{Path(path).name}: {'; '.join(problems[:5])}")
    return data["needs"]


@lru_cache(maxsize=4)
def _index(path: Path, mtime_ns: int) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    for need in load(path):
        for name in (need["id"], need["title"], *need.get("aliases", [])):
            found.setdefault(_key(name), need)
    return found


def find(name: str) -> Optional[Dict[str, Any]]:
    """The dictionary's need by its id, its title or another name of it."""
    return _index(BUILTIN, BUILTIN.stat().st_mtime_ns).get(_key(name))


def commands() -> List[str]:
    """Command-line programs the dictionary names: the machine's registry looks them up on PATH."""
    refs = {ref.split(":", 1)[1] for need in load() for ref in need["by"] if ref.startswith("command:")}
    return sorted(r for r in refs if "*" not in r)


# ---- the registry side ----------------------------------------------------------------------------

def _here(row: Dict[str, Any]) -> bool:
    from .machine_tools import PRESENT
    return row.get("status") in PRESENT


def _allowed(row: Dict[str, Any], project: Optional[str]) -> bool:
    """A tool made for certain projects is offered to those only."""
    return not row.get("limited") or (project is not None and project in row.get("projects", []))


def matching(ref: str, rows: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    if "*" not in ref:
        return [rows[ref]] if ref in rows else []
    return [rows[i] for i in sorted(rows) if fnmatch.fnmatchcase(i.casefold(), ref.casefold())]


def _unknown(name: str, rows: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """A need the dictionary does not know (an agent's question, somebody's own data): programs and
    candidates that name it word for word."""
    key = _key(name)
    by = [i for i, r in rows.items() if r["kind"] in ("program", "page") and key in map(_key, r.get("needs", []))]
    by += [i for i, r in rows.items() if r["kind"] == "candidate" and key in map(_key, r.get("needs", []))]
    return {"id": None, "title": name, "by": by}


def catalog_rows(decisions: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Only what the catalogs say, for a computer whose registry is not built: nothing is «here»."""
    from . import catalog, machine_tools
    return machine_tools.candidate_rows(catalog.load_catalog().get("candidates", []), decisions or {}, {}, {})


def _item(row: Dict[str, Any], how: str) -> Dict[str, Any]:
    from .machine_tools import KINDS, STATUSES
    item = {"ref": row["id"], "tool": row["title"], "kind": row["kind"], "kind_title": KINDS.get(row["kind"], ""),
            "status": row["status"], "status_title": STATUSES.get(row["status"], ""), "about": row.get("detail", ""),
            "how": how, "for": [], "from": []}
    for key in ("license", "data_leaves_machine", "install", "site", "clients", "unfit"):
        if row.get(key) is not None:
            item[key] = row[key]
    if row["kind"] == "candidate":
        item["site"] = row.get("where")
        item["kind_title"] = {"mcp": KINDS["mcp"], "skills": "навыки"}.get(row.get("install"), "")
    return item


def _ranked(offers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What this computer can run comes first; then what the Studio can install itself; then the dictionary's order."""
    return sorted(offers, key=lambda r: (bool(r.get("unfit")), not r.get("install")))


def _others(need: Dict[str, Any], rows: Dict[str, Dict[str, Any]], row: Dict[str, Any], project: Optional[str]) -> List[str]:
    """Names of what may be taken instead of this one, for the same need."""
    offers = [r for ref in need["by"] for r in matching(ref, rows) if _allowed(r, project)
              and (r["kind"] == "candidate" or r.get("site")) and r.get("decision") != "not_needed"
              and not r.get("unfit") and r["title"] != row["title"]]
    return list(dict.fromkeys(r["title"] for r in _ranked(offers)))[:3]


def cover(need: Dict[str, Any], rows: Dict[str, Dict[str, Any]], project: Optional[str] = None
          ) -> Tuple[str, Optional[Dict[str, Any]]]:
    """``("here", row)``, ``("get", row)``, ``("declined", row)`` or ``("gap", None)`` for one need."""
    declined = None
    offers: List[Dict[str, Any]] = []
    for ref in need["by"]:
        found = [r for r in matching(ref, rows) if _allowed(r, project)]
        here = next((r for r in found if _here(r)), None)
        if here is not None:
            return "here", here
        for row in found:
            if row["kind"] == "candidate" or row.get("site"):
                if row.get("decision") == "not_needed":
                    declined = declined or row
                else:
                    offers.append(row)
    if offers:
        return "get", _ranked(offers)[0]
    return ("declined", declined) if declined else ("gap", None)


def shelves(wanted: Sequence[Dict[str, str]], registry: Optional[Iterable[Dict[str, Any]]] = None, *,
            handy: Sequence[Dict[str, str]] = (), tools: Sequence[str] = (),
            project: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Four shelves for the needs of a project.

    ``wanted`` are ``{"need": <name>, "from": <what asked for it>}``; ``handy`` the same, for things such
    projects usually take but nobody asked for; ``tools`` are candidate ids an option names outright;
    ``registry`` the rows of the machine's registry (None: it is not built, only the catalogs are known).
    ``connect`` — here already, ``get`` — to be installed, ``handy`` — may be ticked, ``gaps`` — nothing.
    """
    from . import where_to_look
    rows = {r["id"]: r for r in (registry if registry is not None else catalog_rows())}
    connect: Dict[str, Dict[str, Any]] = {}
    get: Dict[str, Dict[str, Any]] = {}
    may: Dict[str, Dict[str, Any]] = {}
    gaps: List[Dict[str, Any]] = []
    asked = set()

    def put(shelf: Dict[str, Dict[str, Any]], row: Dict[str, Any], how: str, title: str, source: str,
            why: Optional[str] = None) -> None:
        item = shelf.setdefault(row["id"], _item(row, how))
        if title and title not in item["for"]:
            item["for"].append(title)
        if source and source not in item["from"]:
            item["from"].append(source)
        if why and "why" not in item:
            item["why"] = why

    for want in wanted:
        need = find(want["need"]) or _unknown(want["need"], rows)
        key = need["id"] or _key(need["title"])
        source = want.get("from") or ""
        state, row = cover(need, rows, project)
        if state == "here":
            put(connect, row, "connect", need["title"], source)
        elif state == "get":
            put(get, row, "install" if row.get("install") else "site", need["title"], source)
            others = _others(need, rows, row, project)
            if others:
                get[row["id"]].setdefault("others", others)
        elif key not in asked:
            gaps.append({"need": need["title"], "from": source, "look": where_to_look.nearest(need),
                         **({"declined": row["title"]} if state == "declined" else {})})
        asked.add(key)
    for cid in tools:
        row = rows.get(f"candidate:{cid}")
        if row is not None and row.get("decision") != "not_needed":
            here = _here(row)
            put(connect if here else get, row, "connect" if here else "install" if row.get("install") else "site", "", "")
    for want in handy:
        need = find(want["need"])
        if need is None or need["id"] in asked:
            continue
        state, row = cover(need, rows, project)
        if row is None or state == "declined" or row["id"] in connect or row["id"] in get:
            continue
        put(may, row, "connect" if state == "here" else "install" if row.get("install") else "site",
            need["title"], want.get("from") or "", need.get("why"))
    return {"connect": list(connect.values()), "get": list(get.values()), "handy": list(may.values()), "gaps": gaps}
