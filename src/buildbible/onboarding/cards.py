"""The card of a thing (V-140, О1): everything known about it on one screen, read where the project keeps it.

A project with cards of its own describes them once (``conveyor_sources.py``, ``card`` of a source) and they are
read in place: BuildBible never copies them and never writes them. A project without cards fills the same fields
here. The fields are data (``card_fields.py``).

A value comes, in this order, from an edit made in BuildBible, from the project's file, or from the card this one is
a look of (a look keeps only what differs). An edit is an event of the project's journal, ``card_changed``, with the
value of the file at that moment beside it: it can be seen as an edit, taken back, and told apart when the file
changes later. The journal is the only place an edit lives, as with everything else about a thing.

A card is named by its thing (``t-…``) when the thing is on the conveyor, and by its source file otherwise.
"""
from __future__ import annotations

import copy
import json
import logging
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import card_fields as cf
from . import changes as ch
from . import conveyor, conveyor_sources as cs, packages, prop_facts, viewer_files
from .latin import latin

log = logging.getLogger(__name__)

EVENT = "card_changed"
LOOK_OF = "variant_of"      # the field of an edit that makes a card a look of another
STALE = 20.0                # seconds an index of the cards is used as it is; then it is read again
COVERS_WAIT = 4.0           # seconds the list of things waits for their pictures right after a start
LOOK_WAIT = 1.0             # seconds the main page waits to know which of the stamped cards are still there
FILES_MAX = 80              # files one field shows
ROW_FILES = 40              # files one row of a table shows
LINKS_MAX = 60              # cards one kind of link shows
FAMILY_MAX = 400            # looks of one thing read together
DEPTH = 6                   # looks of looks
SERVICE = {"schema", "$schema", "schema_version", "id", "type", "kind"}

_indexes: Dict[str, "_Index"] = {}
_stores: Dict[str, Dict[str, Tuple[int, int, Any]]] = {}
_guard = threading.Lock()
_building: Dict[str, threading.Lock] = {}


# ---------- the cards of the project's files ----------

class _Reader(cs._Reader):
    """The reader of a round, which remembers what a JSON file held while the file stays the same."""

    def __init__(self, product: Path, store: Dict[str, Tuple[int, int, Any]]):
        super().__init__(product)
        self.store = store

    def json(self, rel: str) -> Any:
        if rel in self.cache:
            return self.cache[rel]
        path = self.inside(rel)
        try:
            stat = path.stat() if path is not None else None
        except OSError:
            stat = None
        known = self.store.get(rel)
        if stat is not None and known and known[:2] == (stat.st_mtime_ns, stat.st_size):
            self.cache[rel] = known[2]
            return known[2]
        value = super().json(rel)
        if stat is not None and rel not in self.unreadable:
            self.store[rel] = (stat.st_mtime_ns, stat.st_size, value)
        return value


class _Index:
    """Every card the description finds: its name, its files, what it points to and what points to it."""

    def __init__(self, description: Optional[Dict[str, Any]], stamp: Any = None):
        self.at, self.stamp = time.monotonic(), stamp
        self.sources = {s["id"]: s for s in (description or {}).get("sources", [])}
        self.cards: Dict[str, Dict[str, Any]] = {}
        self.names: Dict[str, str] = {}         # a key or a file of a card → its source
        self.into: Dict[str, List[Tuple[str, str]]] = {}
        self.looks: Dict[str, List[str]] = {}
        self.problems: List[str] = []

    def find(self, name: Any) -> Optional[str]:
        """The source of the card that a key, a file or a source names; two cards about one thing are one."""
        name = str(name or "").strip().replace("\\", "/")
        source = name if name in self.cards else self.names.get(name.casefold())
        return self.cards[source]["same_as"] or source if source else None

    def parts(self, source: str) -> List[Dict[str, Any]]:
        """The card and the other card about the same thing: a value missing in the first is taken from the second."""
        card = self.cards[source]
        return [card, *(self.cards[other] for other in card["same"])]


def _build(companion: Path, description: Dict[str, Any], stamp: Any) -> _Index:
    from .resource_folders import extend
    description = extend(companion, description)
    if not cs.keeps(description):
        return _Index(None, stamp)
    product = cs.product_of(companion)
    reader = _Reader(product, _stores.setdefault(str(product).lower(), {}))
    rows, problems, _, _ = cs.wanted(companion, description, reader=reader, steps_for=lambda *_: False)
    index = _source_index(description, rows, reader, problems, stamp, full=True)
    return _link(index)


def _source_index(description, rows, reader, problems, stamp=None, *, full=False):
    """Use exactly the same primary source for the synchronizer and the catalog."""
    index = _Index(description, stamp)
    index.problems = problems
    for row in rows:
        src = index.sources[row["from"]]
        rel, data = row["members"][0]
        rules = src["card"]
        also = [a.replace("\\", "/") for a in (cs._render(reader, rel, data, t) for t in rules["also"]) if a]
        key = row["card_key"]
        stem = PurePosixPath(rel).stem
        binding = rules["bindings"].get(stem, {})
        index.cards[row["source"]] = {
            "source": row["source"], "kind": row["kind"], "name": row["name"], "idea": row["idea"], "from": row["from"],
            "cards_only": row["cards_only"], "members": row["members"], "docs": [rel, *also], "key": key, "cover": None,
            "resource_id": row["resource_id"], "declared_id": row["declared_id"], "identity_warning": row.get("identity_warning"),
            "same": [], "same_as": None, "base": None, "links": [], "sure": row["sure"],
            "_same": rules["same"].get(stem), "words": ""}
        if not full:
            continue
        aliases = _file_value(reader, row["members"], rules["fields"].get("aliases"), {"type": "list"}) or []
        cover = next((f for r, d in row["members"] for f in cs.files_of(reader, r, d, rules["cover"])
                      if viewer_files.kind_of(f) == "image"), None)
        index.cards[row["source"]].update({
            "cover": cover, "_base": cs._first(reader, rel, data, rules["variant_of"]),
            "file_fields": row.get("folder_fields", binding.get("fields", {})), "folder_roles": row.get("folder_roles", {}),
            "_links": [x for r, d in row["members"] for x in _links(reader, r, d, rules["links"])] +
                      [(word, target) for word, group in binding.get("links", {}).items() for target in group],
            "words": " ".join([row["name"], key or "", stem, *aliases]).casefold()})
    for source, card in index.cards.items():
        for name in [card["key"], *card["docs"]]:
            if name:
                index.names.setdefault(str(name).casefold(), source)
    for source, card in index.cards.items():
        target = card.pop("_same")
        if not target:
            continue
        me, other = index.find(source), index.find(target)
        if not other:
            index.problems.append(f"{source}: не найдена связанная карточка {target}")
            continue
        if me == other:
            continue
        first, second = index.cards[me], index.cards[other]
        if first["kind"] != second["kind"] or (not first["cards_only"] and not second["cards_only"]):
            index.problems.append(f"{source}: несовместимые карточки для объединения с {target}")
            continue
        if not second["cards_only"]:
            me, other, first, second = other, me, second, first
        for part in index.parts(other):
            part["same_as"] = me
            first["same"].append(part["source"])
        first["cover"] = first["cover"] or second["cover"]
        first["words"] += " " + second["words"]
    return index


def _link(index):
    for source, card in index.cards.items():
        base = index.find(card.pop("_base"))
        me = card["same_as"] or source
        if base and base != me:
            index.cards[me]["base"] = base
        for word, target in card.pop("_links"):
            found = index.find(target)
            if found == me:
                continue
            link = (word, found or target, bool(found))
            if link not in index.cards[me]["links"]:
                index.cards[me]["links"].append(link)
                if found:
                    index.into.setdefault(found, []).append((word, me))
    for source, card in index.cards.items():
        if card["base"]:
            index.looks.setdefault(card["base"], []).append(source)
    return index


def _links(reader: cs._Reader, rel: str, data: Any, rules: List[Dict[str, str]]) -> List[Tuple[str, str]]:
    out = []
    for rule in rules:
        items = cs.raw_value(reader, rel, data, rule["items"])
        for item in items if isinstance(items, list) else [items]:
            target = cs._field(item, rule["to"]) if rule["to"] else item
            word = (cs._field(item, rule["word"]) if isinstance(item, dict) else None) or rule["word"]
            if isinstance(target, str) and target.strip() and isinstance(word, str):
                out.append((word.strip(), target.strip()))
    return out


def _file_value(reader: cs._Reader, members: List[Tuple[str, Any]], rule: Optional[Dict[str, Any]],
                field: Dict[str, Any]) -> Any:
    """The value of a card's field in the project's files. A thing made of several rows gives all their lines."""
    if rule is None:
        return None
    found = []
    for rel, data in members:
        for way in rule["from"]:
            value = cf.read(field, cs.raw_value(reader, rel, data, way))
            if value is not None:
                found.append(value)
                break
    if len(found) < 2:
        return found[0] if found else None
    if field["type"] in ("list", "relation", "table"):
        return [x for value in found for x in value]
    if field["type"] in ("long", "text"):
        return ("\n" if field["type"] == "long" else "; ").join(dict.fromkeys(found))
    return found[0]


def _index(companion: Path, description: Optional[Dict[str, Any]], *, wait: Optional[float] = None, fresh: bool = False) -> Optional[_Index]:
    """The index of the cards, at most ``STALE`` seconds behind the files: an older one is given at once and read
    again beside. ``wait`` — seconds to wait for the very first one; None is given when it is not ready by then."""
    from .resource_folders import roots
    if not cs.keeps(description) and (cs.path(companion).is_file() and description is None or not roots(companion)):
        return _Index(None)
    key = str(Path(companion).resolve()).lower()
    try:
        stat = cs.path(companion).stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    index = _indexes.get(key)
    if not fresh and index is not None and index.stamp == stamp:
        if time.monotonic() - index.at > STALE:
            _again(key, companion, description, stamp)
        return index
    if wait is not None:
        _again(key, companion, description, stamp)
        if not _lock(key).acquire(timeout=wait):
            return None
        _lock(key).release()
        index = _indexes.get(key)
        return index if index is not None and index.stamp == stamp else None
    with _lock(key):
        index = _indexes.get(key)
        if fresh or index is None or index.stamp != stamp:
            index = _indexes[key] = _build(companion, description, stamp)
    return index


def _lock(key: str) -> threading.Lock:
    with _guard:
        return _building.setdefault(key, threading.Lock())


def _again(key: str, companion: Path, description: Dict[str, Any], stamp: Any) -> None:
    lock = _lock(key)
    if not lock.acquire(blocking=False):
        return      # it is being read already

    def work():
        try:
            _indexes[key] = _build(companion, description, stamp)
        except (OSError, ValueError, KeyError) as exc:   # the drive went away: the previous index stays
            log.warning("Карточки проекта не перечитаны: %s", exc)
            if key in _indexes:
                _indexes[key].at = time.monotonic()
        finally:
            lock.release()
    threading.Thread(target=work, name="cards-index", daemon=True).start()


# ---------- one project ----------

class _Bindings:
    def __init__(self, companion, index, things):
        """Resolve sources onto work IDs without editing the product, its journal or the cached index."""
        from .dossier_resources import identity
        self.companion, self.index, self.things = companion, index, things
        self.by_source = {t["source"]: t["id"] for t in self.things.values() if t.get("source")}
        self.by_id = {t["resource_id"]: (tid, None) for tid, t in self.things.items()}
        self.primary = {}
        self.warnings = {}
        self.old_keys = {}
        self.source_ids = {}
        self.aliases = {}
        self.conflicts = set()
        for source, card in self.index.cards.items():
            if card["same_as"]:
                continue
            parts = self.index.parts(source)
            owners = {self.by_source[p["source"]] for p in parts if p["source"] in self.by_source}
            declared = {p["declared_id"] for p in parts if p.get("declared_id") and not p.get("identity_warning")}
            bound = {self.by_id[r][0] for r in declared if r in self.by_id}
            rid = next(iter(declared)) if len(declared) == 1 else card["resource_id"]
            bound.update(self.by_id[p["resource_id"]][0] for p in parts if p["resource_id"] in self.by_id)
            bound.discard(None)
            warning = next((p["identity_warning"] for p in parts if p.get("identity_warning")), "")
            tid = next(iter(owners or bound), None)
            if len(declared) > 1:
                warning = "У связанных карточек разные ID. Уточни связь в Досье."
            if tid:
                thing = self.things[tid]
                old = thing.get("source")
                if (warning or len(owners | bound) != 1 or len(declared) > 1 or
                        (declared and thing["resource_id"] not in declared) or
                        thing["kind"] != card["kind"] or tid in self.primary or
                        (old and old in self.index.cards and self.index.find(old) != source)):
                    warning = "Конфликт ID с другой карточкой. Автоматическая привязка остановлена."
                    tid = None
                else:
                    self.primary[tid] = source
                    rid = thing["resource_id"]
            if not tid and rid in self.by_id:
                from . import resource_ids
                rid = resource_ids.of_source(resource_ids.namespace(self.companion), "conflict:" + card["kind"], source)
            node = (tid, source)
            self.by_id[rid] = node
            self.source_ids[source] = rid
            if warning:
                self.conflicts.add(source)
                self.warnings[node] = warning
            keys = set()
            for part in parts:
                old_key = identity((None, part["source"]))
                self.old_keys[old_key] = node
                keys.add(old_key)
                self.by_id.setdefault(part["resource_id"], node)
            self.aliases[source] = keys
        for tid, thing in self.things.items():
            old = thing.get("source")
            node = (tid, self.primary.get(tid) or (old if old not in self.index.cards else None))
            self.by_id[thing["resource_id"]] = node
        # A newly seen path may be the previous file under a different name. Require a key
        # or explicit mapping rather than adding a second work history for an unresolved move.
        missing = [t for t in self.things.values() if t.get("source") and t["id"] not in self.primary
                   and t["source"] not in index.cards and not cs.ROW_SOURCE.match(t["source"])]
        if missing:
            for source, rid in self.source_ids.items():
                card = index.cards[source]
                if (card["key"] or card["declared_id"] or self.by_id[rid][0] or source in self.conflicts
                        or cs.ROW_SOURCE.match(source)):
                    continue
                if any(t["kind"] == card["kind"] and (
                        cs._norm(t["name"]) == cs._norm(card["name"]) or
                        PurePosixPath(t["source"]).name.casefold() == PurePosixPath(source).name.casefold())
                       for t in missing):
                    self.conflicts.add(source)
                    self.warnings[(None, source)] = "Возможно, исходник перенесён. Укажи ID ресурса для этой карточки."


class _Book(_Bindings):
    """What is needed to answer about the cards of one project: its fields, things, edits and files."""

    def __init__(self, companion: Path, *, fresh: bool = False):
        self.companion = Path(companion)
        self.spec = conveyor._require_spec(self.companion)
        self.kinds = {k["id"]: k for k in self.spec["kinds"]}
        self.problem = None
        try:
            self.description = cs.load(self.companion)
        except cs.SourcesError as exc:
            self.description, self.problem = None, str(exc)
        self.project = (self.description or {}).get("cards") or dict(cf.EMPTY)
        try:
            self.index = _index(self.companion, self.description, fresh=fresh)
        except (OSError, ValueError, KeyError) as exc:
            self.index, self.problem = _Index(None), f"Файлы проекта сейчас не читаются: {exc}"
        view = conveyor.state(self.companion, milestone=False)
        super().__init__(self.companion, self.index, {t["id"]: t for t in view.get("things", [])})
        self.journal = ch.read_events(self.companion)
        self._previous_addresses()
        self.events = list(prop_facts.card_edits(self.journal, self.things))
        self.fitted = {item["thing"]: event["at"] for event, item in prop_facts._entries(self.journal)
                       if item["version"] is None}
        self._reader: Optional[_Reader] = None
        self._made: Optional[List[Tuple[Tuple[Optional[str], Optional[str]], Optional[Tuple[Optional[str], Optional[str]]]]]] = None

        names = {}
        for node in set(self.by_id.values()):
            names.setdefault((self.kind(node), cs._norm(self.name(node))), []).append(node)
        for group in names.values():
            if len(group) > 1 and any(not n[0] for n in group):
                for node in group:
                    self.warnings.setdefault(node, "Есть одноимённая карточка с другим ID. Проверь источник перед началом работы.")

    def _previous_addresses(self):
        """Keep old draft addresses on a move, unless another resource has occupied the address."""
        owners = {}
        for event in self.journal:
            if event["kind"] in ("thing_added", "thing_changed") and event.get("source"):
                owners.setdefault(event["source"], set()).add(event["target"])
        from .dossier_resources import identity
        for source, tids in owners.items():
            if len(tids) != 1 or source in self.index.cards:
                continue
            thing = self.things.get(next(iter(tids)))
            if not thing:
                continue
            node = self.by_id[thing["resource_id"]]
            if node[1] and node[1] != source:
                old_key = identity((None, source))
                self.old_keys[old_key] = node
                self.aliases.setdefault(node[1], set()).add(old_key)

    def resource_id(self, node):
        return self.things[node[0]]["resource_id"] if node[0] else self.source_ids[node[1]]

    @property
    def reader(self) -> Optional[_Reader]:
        if self._reader is None and self.index.cards:
            product = cs.product_of(self.companion)
            self._reader = _Reader(product, _stores.setdefault(str(product).lower(), {}))
        return self._reader

    # -- which card

    def find(self, name: Any) -> Optional[Tuple[Optional[str], Optional[str]]]:
        """(thing, source) of a card named by its thing, source, file or key; None when there is no such card."""
        name = str(name or "").strip()
        if name in self.things:
            return self.by_id[self.things[name]["resource_id"]]
        if name in self.by_id:
            return self.by_id[name]
        if name in self.old_keys:
            return self.old_keys[name]
        source = self.index.find(name)
        if source is None:
            return (self.by_source[name], name) if name in self.by_source else None
        return self._thing_of(source), source

    def _thing_of(self, source: str) -> Optional[str]:
        if source in self.source_ids:
            return self.by_id[self.source_ids[source]][0]
        return self.by_source.get(source)

    def require(self, name: Any) -> Tuple[Optional[str], Optional[str]]:
        node = self.find(name)
        if node is None:
            raise conveyor.NoThing(f"Нет карточки {name}")
        return node

    def kind(self, node: Tuple[Optional[str], Optional[str]]) -> str:
        return self.things[node[0]]["kind"] if node[0] else self.index.cards[node[1]]["kind"]

    def name(self, node: Tuple[Optional[str], Optional[str]]) -> str:
        return self.things[node[0]]["name"] if node[0] else self.index.cards[node[1]]["name"]

    def ref(self, node: Tuple[Optional[str], Optional[str]]) -> Dict[str, Any]:
        """The card as a link to it."""
        card = self.index.cards.get(node[1] or "")
        thing = self.things.get(node[0] or "")
        kind = self.kinds.get(self.kind(node), {})
        return {"thing": node[0], "source": node[1], "name": self.name(node), "kind": kind.get("id"),
                "resource_id": self.resource_id(node), "identity_warning": self.warnings.get(node, ""),
                "kind_title": kind.get("title", ""), "cover": (card or {}).get("cover") or (thing or {}).get("cover")}

    def parts(self, node: Tuple[Optional[str], Optional[str]]) -> List[Dict[str, Any]]:
        return self.index.parts(node[1]) if node[1] in self.index.cards else []

    # -- edits

    def edits(self, node: Tuple[Optional[str], Optional[str]]) -> List[Dict[str, Any]]:
        sources = {p["source"] for p in self.parts(node)} | {node[1]}
        def belongs(e):
            if e.get("resource_id"):
                return self.by_id.get(e["resource_id"]) == node
            if e.get("target") in self.things:
                return e["target"] == node[0]
            if not e.get("source"):
                return False
            if e["source"] in sources:
                return True
            from .dossier_resources import identity
            return self.old_keys.get(identity((None, e["source"]))) == node
        return [e for e in self.events if belongs(e)]

    @staticmethod
    def latest(edits: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """The edit in force for each field; an edit taken back leaves none."""
        out: Dict[str, Dict[str, Any]] = {}
        for e in edits:
            field = str(e.get("field"))
            if e.get("reset"):
                out.pop(field, None)
            else:
                out[field] = e
        return out

    def base(self, node: Tuple[Optional[str], Optional[str]],
             edits: Dict[str, Dict[str, Any]]) -> Optional[Tuple[Optional[str], Optional[str]]]:
        edit = edits.get(LOOK_OF)
        if edit is not None:
            return self.find(edit.get("value")) if edit.get("value") else None
        card = self.index.cards.get(node[1] or "")
        return self.find(card["base"]) if card and card["base"] else None

    def looks_of(self, node: Tuple[Optional[str], Optional[str]]) -> List[Tuple[Optional[str], Optional[str]]]:
        """Its looks: those the project's files name, then those made in the Studio."""
        if self._made is None:   # of hundreds of things only a few are looks: they are found once for all of them
            named = dict.fromkeys(self.find(e.get(k)) for e in self.events if e.get("field") == LOOK_OF for k in ("target", "source") if e.get(k))
            self._made = [(n, _made_look(self, n)) for n in named if n]
        in_files = [self.find(s) for s in self.index.looks.get(node[1] or "", [])]
        return [n for n in dict.fromkeys(in_files + [n for n, base in self._made if base == node]) if n and n != node]

    # -- values

    def groups(self, node: Tuple[Optional[str], Optional[str]]) -> List[Dict[str, Any]]:
        return cf.groups(self.project, self.kind(node))

    def members(self, part: Dict[str, Any]) -> List[Tuple[str, Any]]:
        """The files of a card as they are now: a card that is open is never behind its file."""
        return [(rel, data if isinstance(data, cs._Row) else self.reader.json(rel) if rel.lower().endswith(".json") else data)
                for rel, data in part["members"]]

    def in_files(self, node: Tuple[Optional[str], Optional[str]], field: Dict[str, Any]) -> Tuple[Any, Dict[str, Any]]:
        """The field's value in the project's files and, for values that name other cards, those cards."""
        for part in self.parts(node):
            rule = self.index.sources[part["from"]]["card"]["fields"].get(field["id"])
            if field["id"] in part["file_fields"]:
                rule = {"from": part["file_fields"][field["id"]], "names": {}}
            if rule is None:
                continue
            members = self.members(part)
            if field["type"] == "files":
                value = list(dict.fromkeys(f for rel, data in members
                                           for f in cs.files_of(self.reader, rel, data, rule["from"]))) or None
            else:
                value = cf.meant(field, _file_value(self.reader, members, rule, field))
            if value is not None:
                return value, rule["names"]
        return None, {}

    def values(self, node: Tuple[Optional[str], Optional[str]], way: Tuple = (), *, physics=True,
               type: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        """Every field of the card with where its value comes from; ``type``: only the fields of this type."""
        edits = self.latest(self.edits(node))
        base = self.base(node, edits)
        from_base = self.values(base, (*way, node), physics=physics, type=type) if base and base not in (*way, node) and len(way) < DEPTH else {}
        out: Dict[str, Dict[str, Any]] = {}
        for group in self.groups(node):
            for field in group["fields"]:
                if type and field["type"] != type:
                    continue
                value, names = self.in_files(node, field)
                row: Dict[str, Any] = {"field": field, "value": value, "from": "file" if value is not None else None,
                                       "names": names, "file": value}
                edit = edits.get(field["id"])
                mine = cf.meant(field, edit.get("value")) if edit is not None else None
                if edit is not None and edit.get("by") != "owner" and cf.option(field, mine).get("by") == "owner":
                    edit = None         # a word only the owner says, written by an agent when anything could be written here
                if edit is not None and (mine != value or edit.get("note") or edit.get("by") == "owner" and _decides(field, mine)):
                    row.update(value=mine, **{"from": "studio"}, by=edit.get("by"), at=edit.get("at"), note=edit.get("note"),
                               changed=value is not None and cf.meant(field, edit.get("was")) != value)
                if row["from"] is None and not field["own"]:
                    above = from_base.get(field["id"])
                    if above and above["value"] is not None:
                        row.update(value=above["value"], names=above["names"], **{"from": "base"})
                out[field["id"]] = row
        if physics and self.fitted and self.kind(node) == "prop":
            from .dossier_resources import Catalog, history_keys, identity
            key = identity(node)
            if any(k in self.fitted for k in history_keys(node, self)):
                sources = Catalog(self).sources(key, pin=True, role_filter="mesh")
                fit = prop_facts.source_fit(self, key, sources)
                if fit:
                    for field, value in fit["values"].items():
                        if field in out:
                            out[field].update(value=value, by="owner", at=fit["at"], changed=False,
                                              note="Параметры модели из проекта", **{"from": "studio"})
        return out

    def row_files(self, node: Tuple[Optional[str], Optional[str]], row: Dict[str, Any], way: Tuple = ()) -> Optional[List[List[str]]]:
        """For a table whose rows have files of their own («Снимаемые вещи»): the files of every row, in the order of the rows."""
        if row["field"]["type"] != "table" or not row["value"]:
            return None
        if row["from"] == "base":
            base = self.base(node, self.latest(self.edits(node)))
            return self.row_files(base, {**row, "from": None}, (*way, node)) if base and base not in (*way, node) else None
        for part in self.parts(node):
            paths = self.index.sources[part["from"]]["row_files"].get(row["field"]["id"])
            if paths:
                members = self.members(part)
                return [list(dict.fromkeys(f for rel, data in members for f in cs.files_of(self.reader, rel, data, paths, line)))[:ROW_FILES] for line in row["value"]]
        return None

    def named(self, row: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """The values of a field that name other cards: column (or "") → value → the card."""
        value, out = row["value"], {}
        if row["field"]["type"] == "relation":
            found = {v: self.ref(node) for v in value or [] for node in [self.find(v)] if node}
            out[""] = found
        for column, templates in row["names"].items():
            if row["field"]["type"] == "table":
                items = [r.get(column) for r in value or []]
            else:
                items = value if isinstance(value, list) else [value]
            for item in items:
                for template in templates if isinstance(item, str) else []:
                    node = self.find(template.replace(cs.VALUE_NAMES, item))
                    if node:
                        out.setdefault(column, {})[item] = self.ref(node)
                        break
        return {k: v for k, v in out.items() if v}


def numbers_of(companion: Path, name: str, fields: Iterable[str]) -> Dict[str, Any]:
    """The values of these fields as the card has them now: what a program compares files with."""
    book = _Book(companion)
    values = book.values(book.require(name))
    return {f: values[f]["value"] for f in fields if f in values and values[f]["value"] is not None}


def files_named(companion: Path) -> List[Dict[str, Any]]:
    """Every card with the files it names and the files of its takes, as written: a catalogue of files asks this to tell whose each is.
    Whether a file is there is not looked at. ``waits`` — those of a take the owner has not decided on, ``docs`` — the files of the card itself."""
    book = _Book(companion)
    nodes = [(book._thing_of(source), source) for source, entry in book.index.cards.items() if not entry["same_as"]]
    known = {thing for thing, _ in nodes}
    out = []
    for node in nodes + [book.require(t) for t in book.things if t not in known]:
        named = [f for row in book.values(node).values() if row["field"]["type"] == "files" for f in row["value"] or []]
        steps = (book.things.get(node[0] or "") or {"steps": []})["steps"]
        out.append({**book.ref(node), "docs": sorted({d for p in book.parts(node) for d in p["docs"]}),
                    "files": list(dict.fromkeys(str(f).replace("\\", "/") for f in named + [f for s in steps for t in s["takes"] for f in t["files"]])),
                    "waits": [f for s in steps if s["state"] == "wait" and s["takes"] for f in s["takes"][-1]["files"]]})
    return out


def _file(product: Optional[Path], companion: Path, rel: str, role: str, title: str) -> Optional[Dict[str, Any]]:
    """A file of the project, or one of a package (``companion:packages/…``)."""
    held = rel.startswith(conveyor.COMPANION + "packages/")
    root = companion if held else product
    try:
        if root is None:
            return None
        about = viewer_files.resolve(root, rel.removeprefix(conveyor.COMPANION) if held else rel, "file").stat()
    except (ValueError, OSError):
        return None
    return {"path": rel, "role": role, "title": title, "kind": viewer_files.kind_of(rel), "size": about.st_size, "time": about.st_mtime_ns // 1_000_000}


def _media(book: _Book, node: Tuple[Optional[str], Optional[str]], values: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Files of the thing: those its card names by role, then those of the attempts, the newest first."""
    try:
        product: Optional[Path] = cs.product_of(book.companion)
    except ValueError:
        product = None
    out, seen = [], {}

    def add(rel: str, role: str, title: str, step: str = "") -> None:
        rel = str(rel).replace("\\", "/")
        if rel not in seen:
            seen[rel] = _file(product, book.companion, rel, role, title)
            if seen[rel]:
                out.append(seen[rel])
        # one file may be named by the card and handed in on several steps: it answers for each of them
        if seen[rel] and step and step not in seen[rel].setdefault("steps", []):
            seen[rel]["steps"].append(step)
    for row in values.values():
        if row["field"]["type"] == "files":
            for rel in (row["value"] or [])[:FILES_MAX]:
                add(rel, row["field"]["id"], row["field"]["title"])
    thing = book.things.get(node[0] or "")
    for step in reversed((thing or {}).get("steps", [])):
        for take in reversed(step["takes"]):
            kept = packages.roles_kept(book.companion, thing["id"], take)
            for rel in take["files"] if take["state"] != "rej" else []:
                add(rel, "take", f"{step['title']}, дубль {take['n']}", step["id"])
                if seen[rel] and rel in kept:
                    seen[rel]["kept"] = kept[rel]   # what it is was said when it was handed in: its name is not asked
    cover = book.ref(node)["cover"]
    if cover:
        add(cover, "cover", "Обложка")
    return out


def _rest(book: _Book, node: Tuple[Optional[str], Optional[str]]) -> List[Dict[str, str]]:
    """What the files of the card also say and no field shows: nothing of the project's card is lost silently."""
    out = []
    for part in book.parts(node):
        src = book.index.sources[part["from"]]
        rules = [w for r in src["card"]["fields"].values() for w in r["from"]] + src["name"] + src["idea"] \
            + src["card"]["also"] + src["card"]["key"] + src["card"]["variant_of"] + src["card"]["cover"] \
            + [link["items"] for link in src["card"]["links"]] \
            + [e["field"] for items in src["steps"].values() for e in items if "field" in e]
        paths = [p for r in rules for p in (cs.PLACEHOLDER.findall(r) if "{" in r else [r])]
        mine = {p.partition(">")[0].strip().partition(".")[0] for p in paths}
        theirs = {p.partition(">")[2].strip().partition(".")[0] for p in paths if ">" in p}
        for rel, data in book.members(part):
            docs = [(rel, data, mine)] + [(a, book.reader.json(a), theirs) for a in part["docs"][1:]
                                          if a.lower().endswith(".json") and book.reader.inside(a)]
            for doc, body, used in docs:
                for key, value in (body.items() if isinstance(body, dict) else ()):
                    text = cf.flat(value)
                    # A column of a table row is named whole; a field of a JSON file by its first step.
                    if key in SERVICE or key in used or key in paths or not text:
                        continue
                    out.append({"file": doc, "name": str(key), "value": text[:600] + ("…" if len(text) > 600 else "")})
    return out


def card(companion: Path, name: str) -> Dict[str, Any]:
    """The card named by its thing, its file or its key."""
    return page(companion, name)["card"]


def pages(companion: Path, names: Iterable[str]) -> List[Dict[str, Any]]:
    """Cards and, for things in work, how each stands on the conveyor: everything is read once for all of them."""
    book = _Book(companion)
    return [{"card": _card(book, node), "thing": book.things.get(node[0] or "")} for node in map(book.require, names)]


def page(companion: Path, name: str) -> Dict[str, Any]:
    return pages(companion, [name])[0]


def family(companion: Path, name: str) -> List[Dict[str, Any]]:
    """The thing itself and all its looks, whichever of them is named: pages as ``pages`` gives them, the thing first."""
    book = _Book(companion)
    first, way = book.require(name), []
    while first not in way and len(way) < DEPTH:
        way.append(first)
        first = book.base(first, book.latest(book.edits(first))) or first
    out = [first]
    for one in out:   # it grows on the way: a look may have looks of its own
        out += [n for n in book.looks_of(one) if n not in out][:max(0, FAMILY_MAX - len(out))]
    return [{"card": _card(book, node), "thing": book.things.get(node[0] or "")} for node in out]


def _card(book: _Book, node: Tuple[Optional[str], Optional[str]]) -> Dict[str, Any]:
    thing = book.things.get(node[0] or "")
    entry = book.index.cards.get(node[1] or "")
    edits = book.edits(node)
    values = book.values(node)
    kind = book.kinds[book.kind(node)]
    steps = [s["id"] for s in kind["steps"]]
    groups = []
    titles = {}
    for group in book.groups(node):
        fields = []
        for field in group["fields"]:
            row = values[field["id"]]
            titles[field["id"]] = field["title"]
            step = field["needed"] if field["needed"] in steps else None
            now = bool(step and thing and thing["station"] != "new" and row["value"] is None
                       and steps.index(step) <= thing["current"])
            out = {**{k: v for k, v in field.items() if k not in ("needed", "own", "same")}, "value": row["value"],
                   "from": row["from"],
                   "step": next((s["title"] for s in kind["steps"] if s["id"] == step), None), "missing": now}
            if field["type"] == "table":
                prefix = f"{field['id']}."
                out["titles"] = {k[len(prefix):]: v for k, v in book.project["titles"].items() if k.startswith(prefix)}
            if row["from"] == "studio":
                out.update(by=row["by"], at=row["at"], file=row["file"], changed=row["changed"], **({"note": row["note"]} if row["note"] else {}))
                asked = _asked(field, [e for e in edits if e.get("field") == field["id"]])
                if asked:
                    out["asked"] = asked
            names = book.named(row)
            if names:
                out["cards"] = names
            files = book.row_files(node, row)
            if files is not None:
                out["row_files"] = files
            fields.append(out)
        groups.append({"id": group["id"], "title": group["title"], "closed": group["closed"], "fields": fields})
    base = book.base(node, book.latest(edits))
    from .dossier_resources import identity
    return {**book.ref(node), "resource": identity(node), "key": entry["key"] if entry else None, "in_work": bool(thing),
            "files": sorted({d for p in book.parts(node) for d in p["docs"]}) if entry else [],
            "groups": groups, "base": book.ref(base) if base and base != node else None,
            "looks": [book.ref(n) for n in book.looks_of(node)][:LINKS_MAX],
            "links": _link_groups(book, node), "uses": thing["uses"] if thing else [], "media": _media(book, node, values), "rest": _rest(book, node),
            "edits": [{"at": e.get("at"), "by": e.get("by"), "text": e.get("text"), "field": titles.get(str(e.get("field")))}
                      for e in reversed(edits[-30:])],
            "problem": book.problem}


def _decides(field: Dict[str, Any], value: Any) -> bool:
    """A stamp that says what is decided: the owner's own word even when the file or an agent says the same."""
    return cf.option(field, value).get("look") not in (None, "wait")


def _owner_word(edits: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The last word of the owner on a field, among its edits, that was not taken back."""
    word = None
    for e in edits:
        word = None if e.get("reset") else e if e.get("by") == "owner" else word
    return word


def _asked(field: Dict[str, Any], edits: List[Dict[str, Any]]) -> Optional[str]:
    """What the owner asked for with his word, when the last edit is an answer to it."""
    word = _owner_word(edits)
    if word is None or edits[-1] is word or cf.option(field, word.get("value")).get("answer") != edits[-1].get("value"):
        return None
    return word.get("note")


def waiting(companion: Path, events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cards stamped by agents as done: the owner is to decide. Told from the journal; the files are asked only whether such a card
    is still there."""
    fields = {f["id"]: f for g in cf.catalog() for f in g["fields"] if any(o.get("look") == "wait" for o in f.get("options") or [])}
    standing: Dict[Tuple[str, str], Dict[str, Any]] = {}
    called: Dict[str, str] = {}     # a card is told by its file, by its thing on the conveyor, or by both: the first of its names
    for e in events:
        if e.get("kind") == EVENT and e.get("field") in fields:
            names = [str(n) for n in (e.get("source"), e.get("target")) if n]
            first = next((called[n] for n in names if n in called), names[0])
            called.update({n: first for n in names})
            standing[(first, e["field"])] = e
    out = []
    for (_, ident), e in standing.items():
        field, name = fields[ident], str(e.get("source") or e.get("target"))
        if e.get("reset") or e.get("by") == "owner" or cf.option(field, e.get("value")).get("look") != "wait":
            continue
        out.append({"kind": "card_review", "target": f"{name}#{ident}", "card": name, "field": ident, "title": str(e["text"]).split(f" · {field['title']}: ")[0],
                    "text": e.get("note") or "", "agent": str(e.get("by")).removeprefix("agent:"), "at": e.get("at"),
                    "yes": next((o["value"] for o in field["options"] if o.get("by") == "owner"), None),
                    "no": next((o["value"] for o in field["options"] if o.get("ask") and o.get("answer") == e.get("value")), None)})
    gone = _gone(companion, {i["card"] for i in out}) if out else set()
    return [i for i in out if i["card"] not in gone]


def _gone(companion: Path, names: Iterable[str]) -> Set[str]:
    """Which of these cards the project has no more. While its files are not read yet, or cannot be, none is called gone."""
    try:
        description = cs.load(Path(companion))
        index = _index(Path(companion), description, wait=LOOK_WAIT)
        things = conveyor.state(Path(companion), milestone=False).get("things", []) if index is not None else []
    except (cs.SourcesError, OSError, ValueError, KeyError):
        return set()
    if index is None:
        return set()
    known = {t["id"] for t in things} | {t["source"] for t in things if t.get("source")}
    return {n for n in names if n not in known and index.find(n) is None}


def _made_look(book: _Book, node: Tuple[Optional[str], Optional[str]]) -> Optional[Tuple[Optional[str], Optional[str]]]:
    edit = book.latest(e for e in book.edits(node) if e.get("field") == LOOK_OF).get(LOOK_OF)
    return book.find(edit["value"]) if edit and edit.get("value") else None


def _link_groups(book: _Book, node: Tuple[Optional[str], Optional[str]]) -> List[Dict[str, Any]]:
    entry = book.index.cards.get(node[1] or "") or {"links": []}
    out: Dict[Tuple[str, bool], Dict[str, Any]] = {}

    def add(word: str, back: bool, item: Dict[str, Any]) -> None:
        pair = book.project["links"].get(word)
        title = pair[1 if back else 0] if pair else (f"{word} ←" if back else word)
        group = out.setdefault((title, False), {"title": title, "back": back, "items": [], "more": 0})
        if any(i.get("source") == item.get("source") and i["name"] == item["name"] for i in group["items"]):
            return
        if len(group["items"]) < LINKS_MAX:
            group["items"].append(item)
        else:
            group["more"] += 1
    for word, target, known in entry["links"]:
        found = book.find(target) if known else None
        add(word, False, book.ref(found) if found else {"thing": None, "source": None, "name": target, "kind_title": "", "cover": None})
    for word, source in book.index.into.get(node[1], []):
        found = book.find(source)
        if found:
            add(word, True, book.ref(found))
    for thing in book.things.values():  # what is made of it on the conveyor
        if node[0] and any(u["id"] == node[0] for u in thing["uses"]):
            add("Используется в", False, book.ref(book.find(thing["id"])))
    return list(out.values())


def _work(thing: Dict[str, Any]) -> Dict[str, Any]:
    """How far a thing is, for a list of cards."""
    return {"station": thing["station"], "current": thing["current"], "steps": [{"title": s["title"], "state": s["state"]} for s in thing["steps"]]}


def listing(companion: Path, q: str = "", kind: str = "", limit: int = 60, offset: int = 0, free: bool = True, work: str = "",
            fold_looks: bool = False) -> Dict[str, Any]:
    """The cards of the project. ``free``: only those nobody has taken into work — the things on the conveyor are
    in its own list. Otherwise every card and every thing. ``work`` «in» or «out»: only those in work or only the others.
    ``fold_looks``: hide looks whose base of the same kind is present, search them through the base and count them on it.
    ``kinds`` counts what was found of every kind, ``of_kind`` — all there is of it, whatever was asked."""
    book = _Book(companion)
    words = [w for w in q.casefold().split() if w]
    found_nodes: List[Tuple[Tuple[Optional[str], Optional[str]], str]] = []
    seen = set()
    for source, entry in book.index.cards.items():
        if entry["same_as"] or (free and not entry["cards_only"]):
            continue
        thing = book._thing_of(source)
        if free and thing:
            continue
        seen.add(thing)
        found_nodes.append(((thing, source), entry["words"]))
    for thing in book.things if not free else []:
        if thing not in seen:
            found_nodes.append((book.require(thing), ""))

    folded: Dict[Tuple[Optional[str], Optional[str]], List[Tuple[Optional[str], Optional[str]]]] = {}
    extra_words: Dict[Tuple[Optional[str], Optional[str]], List[str]] = {}
    in_work_any: Dict[Tuple[Optional[str], Optional[str]], bool] = {}
    hidden = set()
    if fold_looks and not free:
        present = {node for node, _ in found_nodes}
        for node, known in found_nodes:
            own = book.kind(node)
            cur, way = node, []
            while cur not in way and len(way) < DEPTH:
                way.append(cur)
                parent = book.base(cur, book.latest(book.edits(cur)))
                if not parent or parent == cur or parent not in present or book.kind(parent) != own:
                    break
                cur = parent
            if cur != node:
                hidden.add(node)
                folded.setdefault(cur, []).append(node)
                extra_words.setdefault(cur, []).append(f"{known} {book.name(node).casefold()} {book.resource_id(node)}")
                if node[0]:
                    in_work_any[cur] = True

    rows, kinds, whole, total = [], {}, {}, 0
    for node, known in found_nodes:
        if node in hidden:
            continue
        total += 1
        name, own = book.name(node), book.kind(node)
        whole[own] = whole.get(own, 0) + 1
        haystack = " ".join([known, name.casefold(), book.resource_id(node), *extra_words.get(node, [])])
        if not all(w in haystack for w in words):
            continue
        if work and (work == "in") != bool(node[0] or in_work_any.get(node)):
            continue
        kinds[own] = kinds.get(own, 0) + 1
        if not kind or own == kind:
            rows.append((name.casefold(), node))
    rows.sort(key=lambda r: r[0])
    cards_out = []
    for _, node in rows[offset:offset + limit]:
        item = {**book.ref(node), **({"work": _work(book.things[node[0]])} if node[0] else {})}
        if node in folded:
            item["looks_count"] = 1 + len(folded[node])
        cards_out.append(item)
    return {"total": total, "found": len(rows), "offset": offset,
            "kinds": [{"id": k["id"], "title": k["title"], "count": kinds[k["id"]]} for k in book.spec["kinds"] if k["id"] in kinds], "of_kind": whole,
            "cards": cards_out,
            "problem": book.problem, "problems": book.index.problems[:10]}


def add_covers(companion: Path, view: Dict[str, Any]) -> Dict[str, Any]:
    """The picture the project's card names, for the things that have one (an attempt may show a texture sheet).
    Waits for them a little: right after a start the list comes first with ``covers_later``, and the next reading has them."""
    if not view.get("enabled") or not any(t.get("source") for t in view["things"]):
        return view
    try:
        index = _index(Path(companion), cs.load(companion), wait=COVERS_WAIT)
    except (cs.SourcesError, OSError, ValueError):
        return view
    if index is None:
        for t in view["things"]:
            if t.get("source"):
                t["cover"] = None
        return {**view, "covers_later": True}
    for t in view["things"]:
        source = index.find(t["source"]) if t.get("source") else None
        if source and index.cards[source]["cover"]:
            t["cover"] = index.cards[source]["cover"]
    return view


# ---------- for agents ----------

def fields_text(companion: Path) -> str:
    """The fields a card of each kind of this project has, one line per kind."""
    try:
        project = (cs.load(Path(companion)) or {}).get("cards") or cf.EMPTY
    except cs.SourcesError:
        project = cf.EMPTY
    return "\n".join(f"{k['id']}: " + ", ".join(f"{f['id']}({f['type']})" for g in cf.groups(project, k["id"]) for f in g["fields"])
                     for k in conveyor._require_spec(Path(companion))["kinds"])


def as_text(view: Dict[str, Any], only: str = "") -> str:
    """A card in lines: ``field (type): value``; an edit made in BuildBible and a value of the base card are marked."""
    lines = [f"{view['thing'] or view['source']} [{view['kind']}] {view['name']} | {view['resource_id']}" + (f" key={view['key']}" if view["key"] else "")
             + ("" if view["in_work"] else " (not in work)")]
    empty = []
    for group in view["groups"]:
        for f in group["fields"]:
            if only and f["id"] != only:
                continue
            if f["value"] is None:
                empty.append(f"{f['id']}({f['type']})" + (" NEEDED NOW" if f["missing"] else ""))
                continue
            named = {v: c["name"] for column in (f.get("cards") or {}).values() for v, c in column.items()}
            value = f["value"]
            if isinstance(value, list) and f["type"] != "size3":
                text = " | ".join(cf.flat({k: named.get(v, v) for k, v in row.items()}) if isinstance(row, dict)
                                  else named.get(row, row) for row in value)
            else:
                text = cf.said({**f, "type": "text" if f["type"] == "long" else f["type"]}, value) \
                    if f["type"] in ("size3", "number", "choice") else named.get(value, value)
            mark = {"studio": f" [edited by {f.get('by')}; file: {cf.said(f, f.get('file'))}]", "base": " [from the base card]"}.get(f["from"], "")
            lines.append(f"{f['id']}: {text}{': ' + f['note'] if f.get('note') else ''}{mark}")
    if only:
        return "\n".join(lines + [f"empty: {e}" for e in empty])
    if view["base"]:
        lines.append(f"look of: {view['base']['name']} ({view['base']['thing'] or view['base']['source']})")
    if view["looks"]:
        lines.append("looks: " + ", ".join(f"{x['name']} ({x['thing'] or x['source']})" for x in view["looks"]))
    if view["uses"]:
        lines.append("made of: " + ", ".join(f"{u['name']} ({u['id']}){' NEWER VERSION IS OUT' if u['stale'] else ''}" for u in view["uses"]))
    for link in view["links"]:
        lines.append(f"{link['title']}: " + ", ".join(i["name"] for i in link["items"]) + (f" +{link['more']}" if link["more"] else ""))
    lines += [f"also in the file, {r['name']}: {r['value'][:200]}" for r in view["rest"]]
    lines += [f"card file: {f}" for f in view["files"]]
    lines += ["empty fields: " + ", ".join(empty)] if empty else []
    return "\n".join(lines + ([f"PROBLEM {view['problem']}"] if view["problem"] else []))


# ---------- changing ----------

def _record(book: _Book, by: str, node: Tuple[Optional[str], Optional[str]], field: str, text: str, check, **values: Any) -> Dict[str, Any]:
    return ch.record_checked(book.companion, by, EVENT, node[0] or node[1], text, check, field=field,
                             resource_id=book.resource_id(node) if node[0] in book.things or not node[0] else None,
                             source=node[1], **values)


def _owners(by: str, edits: List[Dict[str, Any]], field: Dict[str, Any], value: Any, reset: bool) -> None:
    """What the owner wrote is changed by nobody else. Some words of his wait for an answer: to «На доработку» an agent puts «Ждёт
    решения». Until the owner decides on it the agent may only say the same with other words: his word stands under the answer."""
    word = None if by == "owner" else _owner_word(edits)
    if word is not None and (reset or value is None or cf.option(field, word.get("value")).get("answer") != value):
        raise PermissionError(f"Поле «{field['title']}» заполнил владелец: предложи правку вопросом, а не поверх его слов")


def set_field(companion: Path, by: str, name: str, field_id: str, value: Any = None, *, reset: bool = False, note: str = "") -> Dict[str, Any]:
    """Fill or change a field of a card; ``reset`` takes the edit back, and the value of the file shows again. ``note`` — words that go
    with a choice: what to put right, what was done. An agent does not write over what the owner wrote."""
    book = _Book(companion)
    node = book.require(name)
    field = next((f for g in book.groups(node) for f in g["fields"] if f["id"] == field_id), None)
    if field is None:
        raise cf.CardError(f"У вида «{book.kinds[book.kind(node)]['title']}» нет поля {field_id}")
    title, in_file = field["title"], book.values(node)[field_id]
    # What is written in the project's file is not argued with, even when it is none of the known words of the field.
    said = value is not None and value in (in_file["value"], in_file["file"])
    value = None if reset else value if said else cf.check(field, cf.meant(field, value) if field["type"] == "choice" else value)
    note = " ".join(str(note or "").split())
    if note and (field["type"] != "choice" or value is None):
        raise cf.CardError(f"«{title}»: пояснение пишут только к выбранному значению")
    if len(note) > cf.NOTE_MAX:
        raise cf.CardError(f"«{title}»: пояснение до {cf.NOTE_MAX} знаков")
    if field["type"] == "relation" and value:
        unknown = [v for v in value if v not in (in_file["file"] or []) and book.find(v) is None]
        if unknown:
            raise cf.CardError(f"«{title}»: нет карточки {unknown[0]}")
    edited = book.latest(book.edits(node)).get(field_id)
    if value is None and in_file["file"] is None:
        reset = True        # nothing is in the file: an empty value is no edit
    confirms = by == "owner" and in_file.get("by") != "owner" and _decides(field, value)     # his word on what the file or an agent says
    if (reset and edited is None) or (not reset and value == in_file["value"] and in_file["from"] != "base" and not confirms
                                      and note == (in_file.get("note") or "")):
        return _card(book, node)
    if by != "owner" and not reset and cf.option(field, value).get("by") == "owner":
        raise PermissionError(f"«{cf.said(field, value)}» ставит только владелец")

    def check(events):
        fresh = copy.copy(book)
        fresh.events = list(prop_facts.card_edits(events, fresh.things))
        _owners(by, [e for e in fresh.edits(node) if e.get("field") == field_id], field, value, reset)
    if reset:
        _record(book, by, node, field_id, f"{book.name(node)} · {title}: правка убрана", check, reset=True)
    else:
        _record(book, by, node, field_id, f"{book.name(node)} · {title}: {cf.said(field, value)}{f'. {note}' if note else ''}", check,
                value=value, was=in_file["file"], empty=True if value is None else None, note=note or None)
    return card(companion, node[0] or node[1])


def take(companion: Path, by: str, name: str) -> str:
    """Put a card of the project's files on the conveyor; the id of its thing."""
    book = _Book(companion, fresh=True)
    thing, source = book.require(name)
    if thing:
        return thing
    entry = book.index.cards[source]
    if source in book.conflicts:
        raise ValueError(book.warnings[(None, source)])
    event = conveyor.add_thing(companion, by, entry["kind"], entry["name"], idea=entry["idea"], source=source,
                               resource_id=book.resource_id((None, source)))
    return event["target"]


def make_look(companion: Path, by: str, name: str, title: str) -> Dict[str, Any]:
    """A new thing that is a look of another: the same card, of which only the differences are kept."""
    book = _Book(companion)
    node = book.require(name)
    if any(_title(book.name(n)) == _title(title) for n in [node]):
        raise cf.CardError("Назовите облик иначе, чем саму вещь: например, «в плаще» или «сломанный»")
    base = book.name(node)
    event = conveyor.add_thing(companion, by, book.kind(node), title, idea=f"Облик вещи «{base}».")
    new = (event["target"], None)
    _record(book, by, new, LOOK_OF, f"{title}: облик вещи «{base}»", lambda events: None, value=node[0] or node[1])
    return card(companion, event["target"])


def _title(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def _field_id(title: str, taken: Iterable[str]) -> str:
    base = latin(title, "_")[:32].strip("_")
    base = base if base[:1].isalpha() else f"f_{base}".strip("_")
    taken, name, n = set(taken), base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    return name


def _own_fields(companion: Path, by: str, change) -> None:
    """Change the project's own fields in its description; who described the files stays as it was."""
    path = cs.path(companion)
    with cs._lock(companion):
        _change_own_fields(companion, path, by, change)


def _change_own_fields(companion: Path, path: Path, by: str, change) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {"schema": cs.SCHEMA, "sources": []}
    except (OSError, ValueError) as exc:
        raise cf.CardError(f"Описание источников не читается: {exc}")
    cards = data.setdefault("cards", {})
    fields = cards.setdefault("fields", [])
    change(fields)
    cs.save(companion, data, by, described=data.get("described_by"))


def add_field(companion: Path, by: str, kind: str, title: str, type_: str, unit: str = "", group: str = "") -> str:
    """A field of the project's own for things of a kind; its id."""
    companion = Path(companion)
    kinds = {k["id"]: k for k in conveyor._require_spec(companion)["kinds"]}
    title = " ".join(str(title or "").split())
    if kind not in kinds:
        raise cf.CardError(f"Нет такого вида вещей: {kind}")
    if not title or len(title) > 80:
        raise cf.CardError("Назовите поле: до 80 знаков")
    if type_ not in cf.OWN_TYPES:
        raise cf.CardError(f"Тип поля — один из: {', '.join(cf.OWN_TYPES)}")
    made: List[str] = []

    def change(fields: List[Dict[str, Any]]) -> None:
        have = cf.groups(cf.clean_project({"fields": fields}), kind)
        if any(_title(f["title"]) == _title(title) for g in have for f in g["fields"]):
            raise cf.CardError(f"Поле «{title}» у этого вида уже есть")
        ident = _field_id(title, [f.get("id") for f in fields] + [f["id"] for s in cf.catalog() for f in s["fields"]])
        fields.append({"id": ident, "title": title, "type": type_, "kinds": [kind], "by": by,
                       **({"unit": unit.strip()} if unit.strip() and type_ in ("number", "size3") else {}),
                       **({"group": group.strip()} if group.strip() else {})})
        made.append(ident)
    _own_fields(companion, by, change)
    return made[0]


def remove_field(companion: Path, by: str, field_id: str) -> None:
    """Take away a field the project added. What was written in it stays in the journal."""
    def change(fields: List[Dict[str, Any]]) -> None:
        left = [f for f in fields if f.get("id") != field_id]
        if len(left) == len(fields):
            raise cf.CardError("Такого своего поля нет")
        fields[:] = left
    _own_fields(Path(companion), by, change)
