"""Read the project resource layout without persisting generated source rules or importing files."""
from __future__ import annotations

import fnmatch
import glob
import os
import re
from collections import defaultdict
from pathlib import PurePosixPath

from . import card_fields, conveyor, conveyor_sources as cs, legacy_folders, packages, resource_ids, resources, viewer_files


def roots(companion):
    try:
        product = cs.product_of(companion)
        # Fast presence check for cached indexes. extend() always enumerates both layouts.
        standard = _standard(product)
        return standard or tuple(legacy_folders.starts(cs._Reader(product)))
    except (OSError, ValueError):
        return ()


def _standard(product):
    return tuple(name for name in ("resources", "art") if (product / name).is_dir())


def extend(companion, description):
    """Only for readers. Explicit rules remain authoritative and are the only rules saved."""
    try:
        product = cs.product_of(companion)
        found = _standard(product)
    except (OSError, ValueError):
        return description
    probe = cs._Reader(product)
    starts = legacy_folders.starts(probe)
    if not found and not starts and not probe.cut:
        return description
    spec = conveyor.active_spec(companion)
    if not spec:
        return description
    base = description or cs.validate({"schema": cs.SCHEMA, "sources": []})
    sources = list(base["sources"])
    table = packages.roles(companion)
    plans = list(resources._templates(spec["kinds"], table))
    roles = {r["id"]: r for r in table}
    managed = {s["kind"] for s in sources if "model" in s["card"]["fields"]}
    inventory = legacy_folders.inventory(probe, starts,
                                         {p["kind"]: p["roles"] for p in plans}, _entries, managed)
    for plan in plans:
        kind = plan["kind"]
        if not re.fullmatch(r"[a-z0-9_-]+", kind):
            continue
        dirs = []
        if "resources" in found:
            dirs.append("resources/" + kind)
        if "art" in found:
            dirs.extend(["art/" + kind, "art/" + kind + "s"])
        dirs = [folder for folder in dirs if (product / folder).is_dir()]
        legacy = [(path, role) for path, role in inventory.get(kind, ())
                  if _role(roles, role, path)]
        if not dirs and not legacy:
            continue
        rules = cs._card({"fields": {"summary": ["summary", "description"]},
                          "links": [{"items": "relations", "to": "target", "word": "type"}]},
                         kind, base["cards"], kind)
        file_fields = {f["id"] for group in card_fields.groups(base["cards"], kind)
                       for f in group["fields"] if f["type"] == "files"}
        sources.append({"file_fields": file_fields, "files": [d + "/*" for d in dirs], "id": "@folder-" + kind, "kind": kind, "folders": dirs,
                        "legacy": legacy,
                        "excluded": [mask for s in base["sources"] if s["rows"] is None for mask in s["skip"]],
                        "roles": [r for r in table if r["id"] in plan["roles"]],
                        "card": rules, "cards_only": True, "steps": {}, "row_files": {},
                        "name": ["{name}"], "idea": ["{description}"]})
    return {**base, "sources": sources, "limited": probe.cut} if sources else description


def _entries(reader, rel):
    try:
        return _scan(reader, rel)
    except OSError:
        reader.cut = True
        return []


def _scan(reader, rel):
    try:
        path = viewer_files.resolve(reader.product, rel, "dir")
    except ValueError:
        return []
    entries = []
    with os.scandir(path) as scan:
        for i, item in enumerate(scan):
            if i >= cs.GLOB_LIMIT:
                reader.cut = True
                break
            if item.name.startswith(".") or item.is_symlink() or getattr(item, "is_junction", lambda: False)():
                continue
            entries.append((item.name, item.is_dir(follow_symlinks=False)))
    return sorted(entries)


# Media roles with an unambiguous default in a resource folder. Other roles require a subfolder.
_DEFAULTS = {"model": ("mesh", "clip"), "audio": ("sound",), "video": ("video",),
             "text": ("script", "effect", "plan"), "image": ("concept", "plan", "storyboard")}
_SUBDIR = {"models": "mesh", "textures": "maps.*", "maps": "maps.*", "views": "view.*",
           "audio": "sound", "clips": "clip", "shots": "preview", "videos": "video"}
_FIELDS = {"model": "model", "image": "concept", "video": "clips", "audio": "audio", "text": "papers"}


def _role(roles, folder, name):
    media = viewer_files.kind_of(name)
    if media not in _FIELDS:
        return None
    if folder:
        choices = [_SUBDIR.get(folder, folder)]
        if folder == "clips" and media == "video":
            choices = ["video"]
    elif media == "image" and "maps.*" in roles and "mesh" not in roles:
        choices = ["maps.*"]
    else:
        choices = _DEFAULTS[media]
    for key in choices:
        role = roles.get(key)
        if role and media in role.get("files", ()):
            fields = role.get("card_fields") or [_FIELDS[media]]
            return key, fields[0]
    return None


def claimed_files(reader, description, rows, seen):
    """Reservations include secondary documents, even if they live under another root."""
    claimed = set(seen)
    rules = {s["id"]: s["card"] for s in description["sources"]}
    candidates = {path.split("/")[0].casefold() for s in description["sources"] for path, _ in s.get("legacy", ())}
    file_fields = {s["kind"]: {f["id"] for g in card_fields.groups(description["cards"], s["kind"])
                               for f in g["fields"] if f["type"] == "files"} for s in description["sources"]}
    for row in rows:
        rel, data = row["members"][0]
        ruleset = rules[row["from"]]
        for member, values in row["members"]:
            binding = ruleset["bindings"].get(PurePosixPath(member).stem, {})
            patterns = list(ruleset["cover"])
            for field in file_fields[row["kind"]]:
                patterns.extend(binding.get("fields", {}).get(field, ruleset["fields"].get(field, {}).get("from", ())))
            for template in patterns:
                pattern = cs._render(reader, member, values, template, pattern=True)
                if pattern and pattern.split("/")[0].casefold() in candidates:
                    claimed.update(cs.files_of(reader, member, values, [template]))
        for rule in ruleset["also"]:
            other = cs._render(reader, rel, data, rule)
            if other:
                claimed.add(other.replace("\\", "/"))
    return {str(p).casefold() for path in claimed for p in (PurePosixPath(path), *PurePosixPath(path).parents)}


def _loose(reader, src, claimed, roles):
    grouped = defaultdict(dict)
    kind = src["kind"]
    from .cards import FILES_MAX
    eligible = ((path, role) for path, role in src["legacy"]
                if path.casefold() not in claimed and not any(fnmatch.fnmatch(path, m) for m in src["excluded"]))
    for path, role in legacy_folders.unique(reader, eligible):
        key = legacy_folders.group(path, role)
        if (key not in grouped and len(grouped) >= cs.LIMIT_FILES) or len(grouped[key]) >= FILES_MAX:
            reader.cut = True
            continue
        grouped[key][path] = role
    for (identity, name), hints in grouped.items():
        anchor = next(iter(hints))
        fields = defaultdict(list)
        for path, role in hints.items():
            field = _role(roles, role, path)[1]
            if field not in src["file_fields"]:
                field = _FIELDS[viewer_files.kind_of(path)]
            fields[field].append(glob.escape(path))
        key = f"{kind}:legacy/{identity}"
        yield {"source": anchor, "kind": kind, "name": name[:conveyor.NAME_LIMIT],
               "named": True, "sure": True, "idea": "", "steps": {}, "from": src["id"],
               "cards_only": True, "members": [(anchor, {})], "folder_key": key,
               "folder_identity": key, "folder_fields": dict(fields), "folder_roles": hints}


def collect(reader, src, claimed, problems):
    """Only two levels of media are read. Never follow a link or guess a match by display name."""
    roles = {r["id"]: r for r in src["roles"]}
    result = list(_loose(reader, src, claimed, roles))
    for root in src["folders"]:
        for slug, directory in _entries(reader, root):
            if not directory:
                continue
            folder = root + "/" + slug
            card = folder + "/card.json"
            if folder.casefold() in claimed or any(fnmatch.fnmatch(card, m) for m in src["excluded"]):
                continue
            has_card = reader.inside(card) is not None
            if not has_card and os.path.lexists(reader.product / card):
                reader.cut = True
                problems.append(f"{card}: недоступная карточка ресурса")
                continue
            if not has_card and root.startswith("art/"):
                continue
            data = reader.json(card) if has_card else {}
            if not isinstance(data, dict) or card in reader.unreadable:
                reader.cut = True
                problems.append(f"{card}: не удаётся прочитать карточку ресурса")
                continue
            fields, hints = defaultdict(list), {}
            for entry, sub in _entries(reader, folder):
                if entry == "card.json" or (sub and _SUBDIR.get(entry, entry) not in roles and entry != "clips"):
                    continue
                names = _entries(reader, folder + "/" + entry) if sub else [(entry, False)]
                for name, nested in names:
                    if nested:
                        continue
                    picked = _role(roles, entry if sub else "", name)
                    if not picked:
                        continue
                    path = folder + "/" + (entry + "/" if sub else "") + name
                    if len(hints) >= cs.GLOB_LIMIT:
                        reader.cut = True
                        break
                    if any(fnmatch.fnmatch(path, m) for m in src["excluded"]) or not reader.inside(path):
                        continue
                    role, field = picked
                    if field not in src["file_fields"]:
                        field = _FIELDS[viewer_files.kind_of(name)]
                    fields[field].append(glob.escape(path))
                    hints[path] = role
            if not hints and not has_card:
                continue
            if len(result) >= cs.LIMIT_FILES:
                reader.cut = True
                return result
            anchor = card if has_card else next(iter(hints))
            kind = src["kind"]
            rid = data.get("resource_id")
            if re.fullmatch(resource_ids.PATTERN, slug):
                if rid and rid != slug:
                    reader.cut = True
                    problems.append(f"{card}: ID папки и карточки не совпадают")
                    continue
                data = {**data, "resource_id": slug}
            key = (cs._first(reader, anchor, data, ["{id}"]) or slug).removeprefix(kind + ":") or slug
            name = cs._first(reader, anchor, data, src["name"]) or slug
            result.append({"source": anchor, "kind": kind, "name": name[:conveyor.NAME_LIMIT],
                           "named": bool(data.get("name")), "sure": True, "idea": "", "steps": {},
                           "from": src["id"], "cards_only": True, "members": [(anchor, data)],
                           "folder_identity": f"{kind}:{slug}" if root.startswith("resources/") else f"{kind}:{key}",
                           "folder_key": f"{kind}:{key}", "folder_fields": dict(fields), "folder_roles": hints})
    return result
