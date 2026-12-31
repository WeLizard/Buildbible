"""Durable, project-scoped identity. File slots, package IDs and work IDs remain separate."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

PATTERN = r"r-[a-f0-9]{32}"


def namespace(companion):
    # The registration survives moves and reconnects. A pathname or the project's display name does not.
    path = Path(companion) / ".buildbible" / "project.json"
    try:
        project = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        project = {}
    key = [project.get("id"), project.get("created_at")]
    if not any(key):  # older, unregistered local companions
        key = [str(Path(companion).resolve())]
    return "r-" + _digest(key)[:12]


def _digest(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def valid(scope, value):
    return isinstance(value, str) and value.startswith(scope) and bool(re.fullmatch(PATTERN, value))


def of_thing(scope, thing):
    # Legacy things have no ID recorded on their creation event. Do not edit the journal to backfill.
    return thing.get("resource_id") or scope + _digest(["thing", thing["id"]])[:20]


def of_source(scope, kind, source, key=None):
    return scope + _digest(["key" if key else "file", kind, key or source])[:20]


def describe(companion, rows, description, reader, problems):
    """Use one resolution rule in the read-only catalog and the synchronizer."""
    from . import conveyor_sources as cs
    scope = namespace(companion)
    rules = {s["id"]: s["card"] for s in description["sources"]}
    same_id = defaultdict(list)
    folder_keys = defaultdict(list)
    covered = set()
    for row in rows:
        rel, data = row["members"][0]
        rule = rules[row["from"]]
        key = row.get("folder_key") or cs._first(reader, rel, data, rule["key"])
        row["card_key"] = key
        if key and not rule["fallback"]:
            for pattern in rule["also"]:
                path = cs._render(reader, rel, data, pattern)
                if path:
                    covered.add((row["kind"], key, path.replace("\\", "/")))
    rows[:] = [row for row in rows if not (rules[row["from"]]["fallback"] and
              (row["kind"], row["card_key"], row["source"]) in covered)]
    for row in rows:
        rel, data = row["members"][0]
        rule = rules[row["from"]]
        key = row["card_key"]
        given = rule["bindings"].get(Path(rel).stem, {}).get("resource_id")
        explicit = cs._first(reader, rel, data, rule.get("resource_id") or ["{resource_id}"])
        if not explicit and isinstance(data, dict) and data.get("resource_id"):
            explicit = data["resource_id"]
        if given and explicit and given != explicit:
            row["identity_warning"] = "ID в файле и в настройках проекта не совпадают."
            problems.append(f'{row["source"]}: {row["identity_warning"]}')
            explicit = None
        else:
            explicit = given or explicit
        row["declared_id"] = explicit
        if explicit and not valid(scope, explicit):
            row["identity_warning"] = "ID ресурса неверен или принадлежит другому проекту."
            problems.append(f'{row["source"]}: {row["identity_warning"]}')
            explicit = None
        row["resource_id"] = explicit or of_source(scope, row["kind"], row["source"], row.get("folder_identity", key))
        same_id[row["resource_id"]].append(row)
        if row.get("folder_key"):
            folder_keys[row["folder_key"].casefold()].append(row)
    for group in folder_keys.values():
        if len(group) > 1:
            for row in group:
                row["card_key"] = None
                row["identity_warning"] = "Один ключ у нескольких папок. Для связи используй ID ресурса."
                problems.append(f'{row["source"]}: {row["identity_warning"]}')
    for group in same_id.values():
        if len(group) < 2:
            continue
        # A duplicate key in uncontrolled input is not evidence that two objects are identical.
        for row in group:
            row["identity_warning"] = "Один ID указан в нескольких источниках. Уточни связь в Досье."
            row["resource_id"] = of_source(scope, row["kind"], row["source"])
            problems.append(f'{row["source"]}: {row["identity_warning"]}')
