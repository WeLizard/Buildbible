"""Conservative symbolic queue identity reconciliation, without rewriting history.

The legacy Markdown parser hashes a title such as BB-AGENT-ENTRY-RESUME.
Recognize unambiguous multi-segment labels as references, not new task IDs.
Keep the existing effective ID and require the owner to resolve split history.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import changes as ch

# Three or more uppercase segments: do not reinterpret ordinary ES6, MCP-CLI,
# or mixed-case prose. Numeric keys already recognized by the parser stay intact.
_SYMBOLIC = re.compile(r"^`?([A-Z][A-Z0-9_]*(?:-[A-Z0-9_]+){2,})`?(?=\s|[:.,]|$)")
_HISTORY_KINDS = {"take", "result", "evidence", "checkpoint", "claim_release",
                  "claim_handoff", "claim_recover", "accept", "return", "cancel", "create"}
_QUEUE_KINDS = {"queue_added", "queue_removed", "title_changed"}


def _label(title: Any) -> str | None:
    match = _SYMBOLIC.match(title) if isinstance(title, str) else None
    if match and len(match[1]) <= 80:
        return match[1]
    return None


def queue_identities(companion: Path, queue: dict | None,
                     events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve references against current rows, prior snapshot and queue events.

    Never mutate snapshot/journal or guess between competing work identities.
    Only labels still present in the canonical queue participate. A historical
    claim under a changed hash remains the one writable identity; a no-history
    new row continues using its legacy parser ID until an explicit migration.
    """
    if not queue or queue.get("unreadable"):
        return []
    current: dict[str, list[str]] = defaultdict(list)
    for row in [*queue.get("items", []), *queue.get("closed", [])]:
        label = _label(row.get("title"))
        if label and label != row["id"]:
            current[label].append(row["id"])
    related = {label: {label, *ids} for label, ids in current.items()}
    snapshot = ch._read_json(Path(companion) / "events" / "queue_snapshot.json", {})
    if isinstance(snapshot, dict) and snapshot.get("queue") == queue.get("path"):
        for ident, row in (snapshot.get("items") or {}).items():
            label = _label(row.get("title")) if isinstance(row, dict) else None
            if label in related:
                related[label].add(ident)
    source = f"queue:{queue.get('path')}"
    for event in events:
        label = None
        if event.get("by") == source and event.get("kind") in _QUEUE_KINDS:
            label = _label(event.get("text"))
        elif event.get("kind") in _HISTORY_KINDS:
            label = event.get("queue_label")  # stamped by the checked writer for new work
        if isinstance(label, str) and label in related and isinstance(event.get("target"), str):
            related[label].add(event["target"])
    worked = {e.get("target") for e in events if e.get("kind") in _HISTORY_KINDS}
    counts = defaultdict(int)
    for group in related.values():
        for ident in group:
            counts[ident] += 1
    result = []
    for label, ids in current.items():
        history = sorted(related[label] & worked)
        ambiguous = len(ids) != 1 or len(history) > 1 or any(counts[i] > 1 for i in related[label])
        result.append({"label": label, "queue_ids": ids, "related_ids": sorted(related[label]),
                       "history_ids": history,
                       "effective_id": None if ambiguous else (history[0] if history else ids[0]),
                       "requires_owner": ambiguous})
    return result


def assert_identity(companion: Path, task: str, events: list[dict[str, Any]],
                    *, allow_existing_owner_decision: bool = False) -> str | None:
    """Called under the journal lock by claim/check/result writers."""
    queue = ch.canonical_queue(companion, include_closed=True)
    for identity in queue_identities(companion, queue, events):
        if task not in identity["related_ids"]:
            continue
        effective = identity["effective_id"]
        if effective is None:
            # The owner may explicitly stop/review a specific existing history;
            # this is not a grant to merge it or resume one of the disputed IDs.
            if allow_existing_owner_decision and task in identity["history_ids"]:
                return identity["label"]
            raise ValueError(f"{task}: ambiguous queue identity {identity['label']}; ask the owner to reconcile existing tasks.")
        if task != effective:
            raise ValueError(f"{task}: alternate queue identity for {identity['label']}; inspect task_status for {effective}, do not create a replacement.")
        return identity["label"]
    return None


def project_queue_view(queue: dict | None, identities: list[dict[str, Any]]) -> dict | None:
    """Present current source rows with their stable, writable identity.

    Only the read model changes. The raw Markdown IDs remain the basis of queue
    snapshots and queue-delta events, and the original journal is never edited.
    Split history stays separate and explicitly requires owner reconciliation.
    """
    if not queue or not identities:
        return queue
    by_row = {qid: identity for identity in identities for qid in identity["queue_ids"]}
    aliases = {alias: identity["effective_id"] for identity in identities if identity["effective_id"]
               for alias in identity["related_ids"] if alias != identity["effective_id"]}
    conflicts = sorted({alias for identity in identities if identity["requires_owner"]
                        for alias in identity["related_ids"]})
    def project(row: dict) -> dict:
        identity = by_row.get(row["id"])
        if not identity:
            return row
        if identity["requires_owner"]:
            return {**row, "identity_requires_owner": True, "identity_label": identity["label"]}
        return {**row, "id": identity["effective_id"], "queue_row_id": row["id"],
                "queue_aliases": [alias for alias in identity["related_ids"] if alias != identity["effective_id"]],
                "identity_label": identity["label"]}
    view = {**queue, "items": [project(row) for row in queue.get("items", [])],
            "identity_aliases": aliases, "identity_conflicts": conflicts}
    if "closed" in queue:
        view["closed"] = [project(row) for row in queue["closed"]]
    return view


def queue_view(companion: Path, queue: dict | None, events: list[dict[str, Any]]) -> dict | None:
    """The queue every screen, list and writer shows: its rows under the IDs the work is kept under."""
    return project_queue_view(queue, queue_identities(companion, queue, events))
