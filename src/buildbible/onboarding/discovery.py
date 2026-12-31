"""Search the shipped local catalog. Access grants live in trusted host state."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from . import jobs, capability_library as library

CATALOG = Path(__file__).with_name("capabilities.json")


@lru_cache(maxsize=1)
def catalog():
    try:
        records = json.loads(CATALOG.read_text(encoding="utf-8"))
        entries = {}
        for item in records:
            if not isinstance(item, dict):
                continue
            fields = ("id", "title", "summary", "tags", "index")
            if not all(isinstance(item.get(key), str) and item[key] for key in fields):
                continue
            if type(item.get("version")) is not int or not isinstance(item.get("requires"), list):
                continue
            if not all(isinstance(name, str) and name.isidentifier() for name in item["requires"]):
                continue
            entries[item["id"]] = item
        return entries
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def registry(state_dir):
    records = dict(catalog())
    records.update(library.local_records(state_dir))
    return records


def _host_problem(entry):
    if entry.get("distribution"):
        try:
            library.provider(entry)
        except ValueError as exc:
            return str(exc)
    missing = [module for module in entry["requires"] if find_spec(module) is None]
    return "На хосте отсутствует " + ", ".join(missing) if missing else None


def permitted(companion, state_dir, capability, version):
    if companion is None or state_dir is None:
        return False
    records = library.local_records(state_dir) if capability.startswith("local.") else catalog()
    entry = records.get(capability)
    if not entry or version != entry["version"]:
        return False
    versions = library.grants(state_dir, companion)
    return versions.get(capability) == version and not _host_problem(entry)


def _words(value):
    return set(re.findall(r"[^\W_]+", value.casefold(), flags=re.UNICODE))


def _score(entry, terms):
    return sum(weight * len(terms & _words(entry[field]))
               for field, weight in (("id", 8), ("tags", 4), ("title", 3), ("index", 2), ("summary", 1)))


def _card(entry):
    return {key: entry[key] for key in ("id", "version", "title", "summary")}


def search(companion, state_dir, query):
    if len(query) > 500:
        raise ValueError("Query exceeds 500 characters")
    terms = _words(query)
    if not terms:
        return []
    versions = library.grants(state_dir, companion)
    ranked = []
    for item in registry(state_dir).values():
        if versions.get(item["id"]) != item["version"]:
            continue
        score = _score(item, terms)
        if score and not _host_problem(item):
            ranked.append((-score, item["id"], item))
    return [_card(item) for _, _, item in sorted(ranked)[:3]]


def inventory(companion, state_dir):
    versions = library.grants(state_dir, companion)
    return [{**_card(item), "kind": item.get("kind", "operation"),
             "source": item.get("distribution") or ("local" if "guide_sha" in item else "buildbible"),
             "approved_version": versions.get(item["id"]), "problem": _host_problem(item)}
            for item in sorted(registry(state_dir).values(), key=lambda row: row["id"])]


def set_access(companion, state_dir, capability, version, enabled, expected):
    entry = registry(state_dir).get(capability)
    if not entry or entry["version"] != version:
        raise jobs.Conflict("Версия возможности изменилась. Обновите список.")
    if enabled and (reason := _host_problem(entry)):
        raise ValueError(reason)
    library.change_grant(state_dir, companion, capability, version if enabled else None, expected)


def _instruction(entry, state_dir):
    if "guide_sha" in entry:
        return library.guide(state_dir, entry)
    path = CATALOG.with_name("capability_guides") / (entry["id"] + ".md")
    return path.read_text(encoding="utf-8").strip()


def owner_guide(state_dir, capability):
    entry = registry(state_dir).get(capability)
    if entry is None:
        raise ValueError("Неизвестная возможность")
    return {**_card(entry), "instruction": _instruction(entry, state_dir)}


def describe(companion, state_dir, capability):
    entry = registry(state_dir).get(capability)
    if not entry or not permitted(companion, state_dir, capability, entry["version"]):
        raise ValueError("Capability unavailable for this project or host")
    instruction = _instruction(entry, state_dir)
    if entry.get("kind") == "skill":
        return {**_card(entry), "kind": "skill", "instruction": instruction}
    operation = selected_operation(entry)
    if not jobs.belongs(operation, jobs.product_of(companion)):
        raise ValueError("Capability unavailable for this project or host")
    return {**jobs.describe_operation(operation), "instruction": instruction}


@lru_cache(maxsize=256)
def _load_provider(point):
    return point.load()()


def invalidate_provider_cache():
    """Re-read installed capability entry points and rebuilt operation descriptors after reload."""
    library._providers.cache_clear()
    _load_provider.cache_clear()


def selected_operation(entry):
    if entry.get("kind") == "skill":
        raise ValueError("Этот навык содержит инструкцию и не запускает задание.")
    if entry.get("distribution"):
        point = library.provider(entry)
        try:
            operation = _load_provider(point)
        except Exception as exc:
            raise ValueError(f"Не удалось открыть операцию {entry['id']}: {type(exc).__name__}") from exc
    else:
        from ..extensions.workbench.discovery_pilot import PILOT_OPERATIONS
        operation = PILOT_OPERATIONS.get(entry["id"])
    if (not isinstance(operation, jobs.Operation) or operation.id != entry["id"]
            or operation.version != entry["version"]):
        raise ValueError("Capability ID or version mismatch")
    return operation
