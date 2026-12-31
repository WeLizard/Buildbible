"""Read the Dossier as a project-local resource catalog. No import or approval on read."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import cards, conveyor, file_names, jobs, packages, resources, viewer_files

HANDLE = r"(?:t-[0-9a-f]{8}|d-[0-9a-f]{24})"
ID = rf"(?:{HANDLE}|r-[a-f0-9]{{32}})"
REF = re.compile(rf"card:({HANDLE})/([0-9a-f]{{64}})/([0-9a-f]{{16}})")


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def identity(node):
    """IDs belong to a companion, just like thing IDs. Never derive them from display names."""
    return node[0] or "d-" + _digest(node[1])[:24]


def history_keys(node, book=None):
    """Taking a source card into work adds a thing ID. Its original evidence stays on that source."""
    thing, source = node
    keys = [identity(node)]
    if thing and source:
        keys.append(identity((None, source)))
    if book:
        keys.extend(sorted(book.aliases.get(source, ())))
    return tuple(dict.fromkeys(keys))


def resolve_target(companion, requested):
    """Resolve a public resource ID or legacy address strictly inside one project."""
    if not isinstance(requested, str) or not re.fullmatch(ID, requested):
        raise ValueError("Нужен ID карточки этого проекта")
    if requested.startswith("t-"):
        thing = conveyor.thing(companion, requested)
        return thing["id"], thing["resource_id"]
    book = cards._Book(companion, fresh=True)
    node = book.require(requested)
    if requested.startswith("d-") and requested != identity(node):
        raise ValueError("Карточка изменилась. Открой её заново из Досье.")
    return identity(node), book.resource_id(node)


def require_unstarted(companion, key):
    book = cards._Book(companion, fresh=True)
    node = book.require(key)
    if node[0] or identity(node) != key:
        raise ValueError("Карточка изменилась. Открой её заново из Досье.")


def linked_results(node, kept, book=None):
    return [result for key in history_keys(node, book) for result in kept.get(key, ())]


def history_refs(node, ref, book=None):
    """Only the card ID may change. The file hash and role/path slot must still match."""
    prefix = f"card:{identity(node)}/"
    if not ref.startswith(prefix):
        return {identity(node): ref}
    return {key: f"card:{key}/{ref[len(prefix):]}" for key in history_keys(node, book)}


def _slot(role, rel):
    return _digest(role + "\0" + rel)[:16]


class Catalog:
    def __init__(self, book):
        self.book = book
        self.companion = book.companion
        self.table = packages.roles(self.companion)
        self.plans = {p["kind"]: p for p in resources._templates(book.kinds.values(), self.table)}
        self.nodes = {tid: book.require(tid) for tid in book.things}
        for source, card in book.index.cards.items():
            if not card["same_as"] and not book._thing_of(source):
                node = (None, source)
                self.nodes[identity(node)] = node
        self.product = None
        self._reader = None
        self._named = {}
        self._submitted = {}

    def require(self, key):
        if key not in self.nodes:
            raise conveyor.NoThing("Карточка не найдена в этом проекте")
        return self.nodes[key]

    def plan(self, node):
        if node[0]:
            return resources.template_for(self.book.things[node[0]], self.table)
        return self.plans[self.book.kind(node)]

    def _blocked(self, node):
        # Never resurrect a submitted (including returned or superseded) role
        # through a loose project file. A package's own rules take precedence.
        tid = node[0]
        if tid and tid not in self._submitted:
            self._submitted[tid] = {f["role"] for n in packages.numbers(self.companion, tid)
                                    for f in packages.manifest(self.companion, tid, n)["files"]}
        return self._submitted.get(tid, set())

    def _files(self, node):
        if node not in self._named:
            self._named[node] = [(field, path.replace("\\", "/"))
                                 for field, row in self.book.values(node, physics=False, type="files").items()
                                 for path in row.get("value") or () if isinstance(path, str)]
        return self._named[node]

    def _links(self, node):
        yield node
        # Only a declared dossier relation to the same kind describes this
        # instance. Location, dependencies and similar names do not.
        for word, target, found in self.book.index.cards.get(node[1], {}).get("links", ()):
            if found and word == "dossier":
                other = self.book.require(target)
                if self.book.kind(other) == self.book.kind(node):
                    yield other

    def path(self, rel):
        if self.product is None:
            self.product = cards.cs.product_of(self.companion)
        return viewer_files.resolve(self.product, rel)

    def listed(self, rel):
        """The file to be named in a list, None when it is not there. Every folder is checked once for the whole list: a check of each step
        of the way for each of some thousand files held the Studio for seconds. A file that is opened goes by ``path``."""
        if self._reader is None:
            self._reader = self.book.reader or cards.cs._Reader(cards.cs.product_of(self.companion))
        return self._reader.inside(rel)

    def sources(self, key, *, pin=False, only=None, role_filter=None):
        node = self.require(key)
        info = self.book.ref(node)
        plan = self.plan(node)
        allowed = {r for roles in plan["inputs"].values() for r in roles}
        fields = {}
        for role in self.table:
            if role["id"] in allowed:
                for field in role.get("card_fields", (role["id"],)):
                    for kind in role.get("files", ()):
                        fields.setdefault((field, kind), role["id"].replace("*", "source"))
        seen = set()
        for other in self._links(node):
            thing = self.book.things.get(other[0], {})
            if thing.get("source_gone") or thing.get("temp") or (thing.get("package") or {}).get("temporary"):
                if other == node:
                    return
                continue
            files = self._files(other)
            hints = self.book.index.cards.get(other[1], {}).get("folder_roles", {})
            textures = {rel: (rel, "image") for field, rel in files if fields.get((field, "image")) == "maps.source"}
            maps = file_names.roles_named(textures, textures=textures)
            for field, rel in files:
                kind = viewer_files.kind_of(rel)
                hint = hints.get(rel)
                role = (hint.replace("*", "source") if hint in allowed else None) if hint else fields.get((field, kind))
                if role == "maps.source":
                    if (maps.get(rel) or "").startswith("maps."):
                        role = maps[rel]
                elif role == "view.source":
                    sides = file_names.views_named(Path(rel).stem)
                    if len(sides) == 1:
                        role = "view." + sides[0]
                if not role or (role_filter and role != role_filter) or (role, rel) in seen or ":" in rel:
                    continue
                slot = _slot(role, rel)
                if only and only != slot:
                    continue
                if role in self._blocked(node) or role in self._blocked(other):
                    continue
                try:
                    path = self.path(rel) if pin else self.listed(rel)
                    sha = jobs.sha_file(path) if pin else ""
                except (OSError, ValueError):
                    continue
                if path is None:
                    continue
                seen.add((role, rel))
                yield {"thing": key, "resource_id": info["resource_id"], "name": info["name"], "thing_kind": info["kind"], "state": "source",
                       "role": role, "kind": kind, "version": None, "file": path.name, "path": "product:" + rel,
                       "sha": sha, "sha256": sha, "ref": f"card:{key}/{sha}/{slot}" if sha else "",
                       "via": identity(other), "field": field, "source": info["source"] or key}

    def resolve(self, key, slot, sha):
        row = next(self.sources(key, pin=True, only=slot), None)
        if not row or not sha or row["sha"] != sha:
            raise ValueError("Файл карточки изменился или больше ей не принадлежит. Обнови Досье.")
        return row


def resolve_file(companion, thing, role, rel, sha, tool, *, resource_id=None):
    catalog = Catalog(cards._Book(companion, fresh=True))
    node = catalog.require(thing)
    if resource_id is not None and catalog.book.resource_id(node) != resource_id:
        raise ValueError("ID ресурса не соответствует карточке модели")
    plan = catalog.plan(node)
    if not resources.role_matches(role, plan["inputs"].get(tool)):
        raise ValueError("Этот инструмент не принимает файл такой роли")
    row = catalog.resolve(thing, _slot(role, rel), sha)
    if row["role"] != role or row["path"] != "product:" + rel:
        raise ValueError("Файл не соответствует роли карточки")
    return catalog.path(rel)


def input_file(companion, ref):
    """Check a job input against the current card, role, product root and bytes."""
    match = REF.fullmatch(ref)
    if not match:
        raise ValueError("Неверная ссылка на файл Досье")
    key, sha, slot = match.groups()
    catalog = Catalog(cards._Book(companion, fresh=True))
    row = catalog.resolve(key, slot, sha)
    rel = row["path"].removeprefix("product:")
    return catalog.path(rel), {"card": key, "resource_id": row["resource_id"], "file": row["file"], "role": row["role"],
                               "sha": sha, "ref": ref, "path": rel}


def detail(companion: Path, key: str):
    catalog = Catalog(cards._Book(companion, fresh=True))
    if re.fullmatch(r"r-[a-f0-9]{32}", key):
        key = identity(catalog.book.require(key))
    if key.startswith("d-") and key not in catalog.nodes:
        previous = catalog.book.require(key)
        if key in history_keys(previous, catalog.book):
            key = identity(previous)
    node = catalog.require(key)
    info = catalog.book.ref(node)
    data = packages.view(companion, key, card_node=node, book=catalog.book) if node[0] else {
        "thing": key, "name": info["name"], "current": None, "versions": [], "candidates": [],
        "missing": False, "temporary": False, "template": catalog.plan(node),
        "roles": packages.role_choices(catalog.table), "operations": {}}
    from . import prop_facts
    sources = list(catalog.sources(key, pin=True))
    fit = prop_facts.source_fit(catalog.book, key, sources)
    if fit:
        data["physics"] = {field: fit[field] for field in ("source", "ref", "version", "sha", "size", "mass_kg", "grip")}
    if not node[0]:
        from .resource_binding import candidates
        kept = {}
        candidates(companion, things=[], derivatives=kept)
        data["derived"] = linked_results(node, kept, catalog.book)
    refs = {ref for f in sources for ref in history_refs(node, f["ref"], catalog.book).values()}
    for item in data.get("derived", []):
        item["state"] = ("linked" if not item["inputs"] else
                         "derived" if refs.issuperset(item["inputs"]) else "outdated")
    return {**data, "resource_id": info["resource_id"], "identity_warning": info["identity_warning"],
            "source": info["source"], "sources": sources}
