"""Read existing media trees without changing project files or saved source rules."""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path, PurePosixPath

from . import conveyor_sources as cs, file_names, packages, viewer_files


@lru_cache(maxsize=1)
def layout():
    return json.loads(packages.BUILTIN.with_name("resource_folders.json").read_text(encoding="utf-8"))


def starts(reader):
    try:
        return list(_starts(reader))
    except OSError:
        reader.cut = True
        return []


def _starts(reader):
    """Probe only named containers, plus one possible enclosing project directory."""
    product = reader.product
    config = layout()
    known = set(config["containers"]) | {n for _, _, names in config["groups"] for n in names}
    with os.scandir(product) as items:
        for i, item in enumerate(items):
            if i >= cs.GLOB_LIMIT:
                reader.cut = True
                break
            key = item.name.casefold()
            if key.startswith(".") or key in config["ignore"] or item.is_symlink() or (
                    getattr(item, "is_junction", lambda: False)()) or not item.is_dir(follow_symlinks=False):
                continue
            if key in known:
                yield item.name
            elif key != "resources":
                if any((product / item.name / spelling).is_dir()
                       for child in config["nested"] for spelling in (child, child.title())):
                    with os.scandir(item.path) as children:
                        for j, sub in enumerate(children):
                            if j >= cs.GLOB_LIMIT:
                                reader.cut = True
                                break
                            if sub.name.casefold() in config["nested"] and sub.is_dir(follow_symlinks=False):
                                yield item.name + "/" + sub.name


def inventory(reader, roots, plans, entries, managed):
    config = layout()
    names = {}
    for kinds, role, aliases in config["groups"]:
        target = next(((k, role) for k in kinds if role in plans.get(k, ())), None)
        names.update(dict.fromkeys(aliases, target))
    pending = deque((root, None) for root in sorted(roots, key=lambda x: (x.count("/"), x)))
    found = defaultdict(list)
    budget = 8 * cs.GLOB_LIMIT
    for _ in range(1500):
        if not pending:
            break
        folder, parent = pending.popleft()
        key = folder.split("/")[-1].casefold().lstrip("_")
        target = names.get(key, parent)
        # A managed model can have many runtime pieces. Still visit distinct media subtrees.
        managed_mesh = target and target[1] == "mesh" and target[0] in managed
        if key in names and not target:
            continue
        children = entries(reader, folder)
        budget -= len(children)
        if budget < 0:
            reader.cut = True
            break
        if any(n.casefold() == "card.json" for n, _ in children):
            continue  # explicit card folders are handled by the normal reader
        for name, directory in children:
            path = folder + "/" + name
            if directory:
                part = name.casefold().lstrip("_")
                if managed_mesh and part not in names:
                    continue
                if target and (part in config["nested"] or part.split("_")[-1] in config["ignore"]):
                    continue
                if part in config["ignore"] or (not target and part not in names and part not in config["containers"]):
                    continue
                if folder.count("/") < 8:
                    pending.append((path, target))
                else:
                    reader.cut = True
            elif target and not managed_mesh:
                kind, role = target
                media = viewer_files.kind_of(name)
                if media not in ("audio", "video", "image", "model", "text"):
                    continue
                if media == "text" and (role != "script" or PurePosixPath(name).suffix.lower() not in (".md", ".txt")):
                    continue
                if role == "maps.*" and not file_names.map_named(PurePosixPath(name).stem).sure:
                    continue
                found[kind].append((path, role))
    if pending:
        reader.cut = True
    return found


def unique(reader, files):
    """Suppress only byte-identical runtime copies. Never compare unrelated same-name siblings."""
    index = defaultdict(dict)
    budget = 32 * 1024 * 1024
    def runtime(item):
        parts = item[0].split("/")
        return len(parts) > 2 and parts[1].casefold() in layout()["nested"]

    for path, role in sorted(files, key=runtime):
        file = PurePosixPath(path)
        key = (role, file.name)
        mirror = runtime((path, role))
        try:
            local = reader.inside(path)
            if not local:
                reader.cut = True
                continue
            size = local.stat().st_size
            if mirror and size and size in index[key] and 2 * size <= budget:
                budget -= 2 * size
                origin = index[key][size]
                if digest(local) == digest(origin):
                    continue
            if not mirror:
                index[key].setdefault(size, local)
        except OSError:
            reader.cut = True
            continue
        yield path, role


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            value.update(chunk)
    return value.digest()


def group(path, role):
    """Only sets with structural evidence share a card. Standalone names include the extension."""
    file = PurePosixPath(path)
    if role == "mesh" and file.parent.name.casefold() in ("models", "meshes") and len(file.parts) >= 4:
        return "model/" + str(file.parent.parent), file.parent.parent.name
    if role == "sound" and re.fullmatch(re.escape(file.parent.name) + r"[_-]\d{1,3}", file.stem, re.I):
        return "set/" + str(file.parent), file.parent.name
    if role == "maps.*":
        named = file_names.map_named(file.stem)
        if named.sure and named.base:
            return f"maps/{file.parent}/{named.base}", named.base
    return "file/" + path, file.stem
