"""Read-only project-stage and review-link facts for the owner bin preflight.

This provider is deliberately conservative. It only treats a file as part of a
closed review movement when the existing Review Board movement store says so.
Names and timestamps alone never establish a replacement.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from . import review_board, review_guide, review_movements

Role = Literal["input", "evidence", "version", "derived", "preview", "storyboard", "unknown"]


@dataclass(frozen=True)
class Fact:
    role: Role = "unknown"
    current: bool = True
    closed: bool = False
    replacement: str = ""
    lineage: str = ""
    blockers: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Result:
    facts: dict[str, Fact]
    errors: list[str]
    generation: str


def _stamp(root: Path, key: str) -> tuple[Any, ...]:
    source, _, relative = key.partition(":")
    try:
        candidate = root / relative
        if candidate.is_symlink() or ".." in Path(relative).parts:
            return (key, "unsafe")
        path = candidate.resolve(strict=True)
        if not path.is_relative_to(root.resolve()) or path.is_symlink():
            return (key, "unsafe")
        stat = path.stat()
        return (key, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    except (OSError, ValueError, RuntimeError):
        return (key, "missing")


def _movement_facts(movements: list[dict[str, Any]], facts: dict[str, Fact]) -> None:
    """Add exact route membership and same-stage accepted replacement relationships."""
    for movement in movements:
        code = str(movement.get("code") or "").strip()
        if not code:
            continue
        lineage = f"movement:{code.casefold()}"
        steps = movement.get("steps")
        now = movement.get("now") if isinstance(movement.get("now"), dict) else {}
        if not isinstance(steps, list):
            continue
        # The board can report "done" for the final tab even when an earlier
        # stage has no approved tip. That does not close the chain for disposal.
        done = now.get("need") == "done" and all(
            isinstance(step, list) and step and isinstance(step[-1], dict)
            and step[-1].get("verdict") == "like" and not step[-1].get("stale")
            for step in steps
        )
        for stage_i, items in enumerate(steps):
            if not isinstance(items, list):
                continue
            valid: list[dict[str, Any]] = []
            owners: dict[str, dict[str, Any]] = {}
            for item in items:
                if not isinstance(item, dict):
                    continue
                # `_movements` exposes a presentation key plus its video/model
                # peers. The Studio can also set `made` to the output key itself.
                linked = list(dict.fromkeys(value for value in (item.get("key"), item.get("video"),
                                                                  item.get("model"))
                                             if isinstance(value, str) and value))
                if not linked:
                    continue
                valid.append(item)
                for key in linked:
                    prior = facts.get(key, Fact())
                    lineage_for_stage = f"{lineage}:stage:{stage_i}"
                    if (key in owners and owners[key] is not item) or (prior.lineage and prior.lineage != lineage_for_stage):
                        facts[key] = Fact(role="unknown", blockers=["Ключ повторно привязан к разным этапам или линиям"])
                        continue
                    owners[key] = item
                    if prior.role == "input":
                        facts[key] = Fact(role="unknown", blockers=["Ключ одновременно используется как исходник и результат"])
                        continue
                    facts[key] = Fact(role="version", current=True, closed=done,
                                      lineage=lineage_for_stage,
                                      blockers=[b for b in prior.blockers if b != "Нет подтверждённого этапа или происхождения"]
                                      + ([] if done else ["Маршрут движения ещё не завершён"]))
                made = item.get("made")
                if isinstance(made, str) and made and made not in linked:
                    prior = facts.get(made, Fact())
                    if prior.role == "version":
                        facts[made] = Fact(role="unknown", blockers=["Ключ одновременно используется как результат и исходник другого этапа"])
                    elif prior.lineage and prior.lineage != f"{lineage}:stage:{stage_i}":
                        facts[made] = Fact(role="unknown", blockers=["Ключ повторно привязан к разным этапам или линиям"])
                    else:
                        facts[made] = Fact(role="input", current=True, closed=False,
                                           lineage=f"{lineage}:stage:{stage_i}",
                                           blockers=["Исходник этапа защищён"])
            accepted = [item for item in valid if item.get("verdict") == "like" and not item.get("stale")]
            if accepted:
                def order(item: dict[str, Any]) -> tuple[float, str]:
                    try:
                        written = float(item.get("written") or item.get("modified") or 0)
                    except (TypeError, ValueError, OverflowError):
                        written = 0.0
                    return written, str(item.get("key") or "")
                latest = max(accepted, key=order)
                for item in valid:
                    if item is latest:
                        continue
                    pairs = [(item.get(field_name), latest.get(field_name))
                             for field_name in ("key", "video", "model")]
                    pairs = [(old, new) for old, new in pairs if isinstance(old, str) and old]
                    for key, replacement in dict.fromkeys(pairs):
                        prior = facts.get(key, Fact())
                        if prior.role != "version" or not replacement or order(item)[0] >= order(latest)[0]:
                            continue
                        if item.get("verdict") not in ("like", "dislike", "rework"):
                            continue
                        facts[key] = Fact(role=prior.role, current=False, closed=done,
                                          replacement=str(replacement), lineage=prior.lineage,
                                          blockers=list(prior.blockers) + ([] if done else ["Маршрут движения ещё не завершён"]))


def collect(state: Path, pid: str, roots: dict[str, Path], keys: set[str], marks: dict,
            archived: dict[str, dict[str, Any]] | None = None) -> Result:
    """Collect stage, verdict-route and explicit media provenance facts without writing project data."""
    errors: list[str] = []
    archived = archived or {}
    marks = marks if isinstance(marks, dict) else {}
    facts = {key: Fact(blockers=["Нет подтверждённого этапа или происхождения"]) for key in keys}
    signature: dict[str, Any] = {"pid": pid, "roots": sorted((k, str(Path(v).resolve())) for k, v in roots.items()),
                                "files": [_stamp(roots[key.partition(":")[0]], key) for key in sorted(keys)
                                          if key.partition(":")[0] in roots]}

    try:
        info = review_board._load_media_info(Path(state), pid)
        signature["media_info"] = info
    except (OSError, ValueError, RuntimeError) as exc:
        info = {}
        errors.append(f"Не удалось проверить связи медиа: {exc}")

    # `made_from` is an explicit directed edge. Preserve unknown parents as blockers;
    # never manufacture an edge from a similar filename or `series` display label.
    reverse: dict[str, list[str]] = {}
    for child, entry in info.items():
        if not isinstance(entry, dict):
            continue
        parent = entry.get("made_from")
        if not isinstance(parent, str) or not parent or parent == "alone":
            continue
        reverse.setdefault(parent, []).append(child)
        facts[child] = Fact(role="derived", current=True, closed=False, lineage=f"made-from:{parent}",
                            blockers=["Производная связана с исходником; маршрут не подтверждён"])
        prior = facts.get(parent, Fact())
        facts[parent] = Fact(role=prior.role, current=True, closed=prior.closed,
                             replacement=prior.replacement, lineage=prior.lineage,
                             blockers=list(prior.blockers) + [f"Есть связанная производная: {child}"])

    try:
        route_data = review_movements._movements(Path(state), pid)
        signature["movements"] = route_data
        _movement_facts(route_data.get("movements", []), facts)
    except (OSError, sqlite3.Error, ValueError, RuntimeError, TypeError, KeyError) as exc:
        errors.append(f"Не удалось проверить маршрут и оценки: {exc}")
        for key in facts:
            prior = facts[key]
            facts[key] = Fact(role=prior.role, current=True, closed=False, replacement=prior.replacement,
                              lineage=prior.lineage, blockers=list(prior.blockers) + ["История маршрута не подтверждена"])

    # A trusted V-175 receipt may preserve the old identity after it has moved.
    # The caller must validate its SHA against that receipt; this module never
    # promotes caller-supplied archived metadata into a fresh source fact.
    for key in keys:
        entry = archived.get(key)
        if key not in facts or not isinstance(entry, dict):
            continue
        role = entry.get("role")
        lineage = entry.get("lineage")
        replacement = entry.get("replacement")
        if (role in ("version", "derived", "preview", "storyboard") and isinstance(lineage, str) and lineage
                and isinstance(entry.get("modified"), (int, float)) and isinstance(entry.get("sha256"), str)
                and len(entry["sha256"]) == 64):
            if lineage.startswith("asset:"):
                # The asset log is re-read by the asset provider. A receipt alone grants nothing.
                facts[key] = Fact()
                continue
            replacement = replacement if isinstance(replacement, str) else ""
            target = facts.get(replacement)
            accepted = marks.get(replacement, {})
            fresh = False
            if (target and target.role == role and target.current and target.closed
                    and target.lineage == lineage and _exists(roots, replacement)):
                source, _, relative = replacement.partition(":")
                try:
                    replacement_mtime = (Path(roots[source]) / relative).stat().st_mtime
                    when = review_guide._said_after(accepted, replacement_mtime)
                    fresh = (accepted.get("verdict") == "like" and when is not None
                             and replacement_mtime > float(entry["modified"])
                             and when.timestamp() > float(entry["modified"]))
                except (KeyError, OSError, TypeError, ValueError):
                    fresh = False
            blockers = [] if entry.get("closed") is True and fresh else ["Требуется заново подтвердить замену на месте"]
            facts[key] = Fact(role=role, current=False, closed=entry.get("closed") is True,
                              replacement=replacement, lineage=lineage, blockers=blockers)

    # Route facts only survive when the reviewed file still exists at the named source.
    for key, fact in list(facts.items()):
        if key in archived and not _exists(roots, key):
            continue
        source, sep, _ = key.partition(":")
        if not sep or source not in roots:
            facts[key] = Fact(role="unknown", blockers=["Источник файла не подтверждён"])
            continue
        source, _, relative = key.partition(":")
        try:
            target = (Path(roots[source]) / relative).resolve(strict=True)
            if not target.is_file() or not target.is_relative_to(Path(roots[source]).resolve()):
                raise ValueError("unsafe or missing")
        except (OSError, ValueError, RuntimeError):
            facts[key] = Fact(role="unknown", blockers=["Файл недоступен по этому ключу"])

    # Keep explicit incoming provenance blockers even where route data also names
    # the child. These edges can have consumers outside the movement itself.
    for parent, children in reverse.items():
        if parent in facts:
            current = facts[parent]
            extra = [f"Есть связанная производная: {child}" for child in sorted(children)]
            facts[parent] = Fact(role=current.role, current=current.current, closed=current.closed,
                                 replacement=current.replacement, lineage=current.lineage,
                                 blockers=list(dict.fromkeys([*current.blockers, *extra])))

    signature["archived"] = {key: archived[key] for key in sorted(archived) if key in keys}
    # Include every route/provenance peer, not just the requested rows. A mark or
    # file change on the proposed replacement must invalidate the dry-run token.
    related = sorted(facts)
    signature["related_files"] = [_stamp(roots[source], key) for key in related
                                  if (source := key.partition(":")[0]) in roots]
    signature["marks"] = {key: marks.get(key, {}) for key in related if key in marks}
    generation = hashlib.sha256(json.dumps(signature, sort_keys=True, ensure_ascii=False, default=str,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
    return Result(facts=facts, errors=errors, generation=generation)


def _exists(roots: dict[str, Path], key: str) -> bool:
    source, _, relative = key.partition(":")
    try:
        return (Path(roots[source]) / relative).is_file()
    except (KeyError, OSError, ValueError):
        return False
