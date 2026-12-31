"""Durable task claim arbitration over the existing companion journal.

Agent names are connection labels, not authenticated identities. All participating
writers must use the same journal lock and this service. A claim is not a grant
of filesystem access or permission to work outside the assigned scope.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from . import changes as ch


def lifts_cancel(event: dict[str, Any]) -> bool:
    """The owner's own word that a cancelled task is back in work: «Вернуть задачу», or he took it himself."""
    return event["by"] == "owner" and event["kind"] in ("task_reopened", "take")


def claim_state(events: list[dict[str, Any]], task: str) -> dict[str, Any]:
    """Reduce ownership separately from the evidence verdict; never infer a lease
    expiry from age or disconnect. Legacy competing takes are explicitly ambiguous.
    """
    state: dict[str, Any] = {"status": "free", "holder": None, "claim_id": None,
                            "result_id": None, "conflicting_actors": [], "checkpoint": None,
                            "resume_from": None, "generation_required": False,
                            "last_claim_id": None, "ignored_events": [], "transitions": [],
                            "version": None, "recovery": None, "stage_binding": None}
    claim_event = None
    authors: dict[str, str] = {}  # who handed in each result
    for event in events:
        if event.get("target") != task:
            continue
        kind, actor = event["kind"], event["by"]
        previous_version = state["version"]
        state["version"] = event["id"]
        if kind == "task_reopened" and actor == "owner" or state["status"] == "cancelled" and lifts_cancel(event):
            # «Снять с агента», «Вернуть задачу»: it is back on the list and nobody holds it. The one who held it may
            # still be writing, so the next work needs a new claim: a late result of the old one is refused, not mixed
            # in. A mark made before claims existed carries no version, and the plain take after it still counts.
            fenced = event.get("claim_version") == 2 and (state["holder"] is not None or state["last_claim_id"] is not None)
            state.update(status="free", holder=None, claim_id=None, result_id=None, conflicting_actors=[],
                         resume_from=state["checkpoint"] or state["resume_from"], checkpoint=None, stage_binding=None,
                         generation_required=state["generation_required"] or fenced)
            state.pop("reopened_accepted", None)
            state["transitions"].append(event["id"])
            claim_event = None
            if kind == "task_reopened":
                continue
        if kind == "task_done" and actor == "owner" and state["holder"] == "owner" and state["status"] in ("active", "returned"):
            # He did it himself and ticked it: his hands are free. An agent at work keeps its claim and may still hand in.
            state.update(status="free", holder=None, claim_id=None, checkpoint=None, stage_binding=None)
            state["transitions"].append(event["id"])
            claim_event = None
            continue
        if kind in ("result", "evidence") and state["generation_required"]:
            manual_observation = kind == "evidence" and actor == "owner" and event.get("evidence_kind") == "manual"
            allowed = (state["status"] in ("active", "returned", "awaiting_review")
                       and (manual_observation or (actor == state["holder"] and state["claim_id"]
                                                   and event.get("claim_id") == state["claim_id"])))
            if not allowed:
                state["ignored_events"].append(event["id"])
                continue
        if kind in ("result", "evidence") and state["status"] == "cancelled":
            state["ignored_events"].append(event["id"])
            continue
        if kind == "cancel" and actor == "owner":
            state["status"] = "cancelled"
        elif kind == "take" and (actor == "owner" or actor.startswith("agent:")):
            if state["status"] == "cancelled":
                state["ignored_events"].append(event["id"])
                continue
            if state["generation_required"] and (
                    state["status"] != "free" or event.get("claim_version") != 2
                    or event.get("previous_claim_id") != state["last_claim_id"]):
                state["ignored_events"].append(event["id"])
                continue
            if state["status"] == "accepted":
                # Old journal writers could reopen an accepted task. Treat the
                # later take as historical work, not an implicit new grant today.
                state.update(status="free", holder=None, claim_id=None,
                             result_id=None, conflicting_actors=[], checkpoint=None)
                claim_event = None
            if state["holder"] not in (None, actor):
                state["status"] = "conflict"
                state["conflicting_actors"] = sorted(set(
                    [state["holder"], actor, *state["conflicting_actors"]]))
            elif state["status"] != "conflict":
                if claim_event is None:
                    claim_event = event
                    state.update(holder=actor, claim_id=event["id"], last_claim_id=event["id"])
                if state["status"] == "free":
                    state["status"] = "active"
                if isinstance(event.get("task_stage"), str):
                    state["stage_binding"] = {"stage": event["task_stage"], "plan": event.get("task_stage_plan")}
        elif kind == "claim_recover":
            successor = event.get("successor")
            valid_successor = successor is None or successor == "owner" or (
                isinstance(successor, str) and successor.startswith("agent:")
                and ch.SAFE_NAME.fullmatch(successor[6:]))
            if (actor != "owner" or event.get("confirm_stopped") is not True
                    or not valid_successor or event.get("expected_version") != previous_version
                    or not (state["status"] == "conflict" or (
                        state["status"] in ("active", "returned") and not state["checkpoint"]))):
                state["ignored_events"].append(event["id"])
                continue
            if state["status"] == "conflict":
                state["stage_binding"] = None  # disputed history is not a trusted association
            stage_fields = {key: claim_event[key] for key in ("task_stage", "task_stage_plan")
                            if claim_event and key in claim_event and state["stage_binding"]}
            state.update(status="active" if successor else "free", holder=successor,
                         claim_id=event["id"] if successor else None, last_claim_id=event["id"],
                         result_id=None, resume_from=None, checkpoint=None,
                         generation_required=True, conflicting_actors=[],
                         recovery={"id": event["id"], "at": event["at"], "note": event["text"],
                                   "checkpoint_unknown": True})
            state["transitions"].append(event["id"])
            claim_event = {**event, **stage_fields} if successor else None
        elif kind in ("claim_release", "claim_handoff"):
            successor = event.get("successor")
            authorized = (kind == "claim_release" and actor == state["holder"]) or (
                kind == "claim_handoff" and actor == "owner" and isinstance(successor, str)
                and successor != state["holder"] and (successor == "owner" or
                    (successor.startswith("agent:") and ch.SAFE_NAME.fullmatch(successor[6:]))))
            if (not authorized or state["status"] not in ("active", "returned")
                    or event.get("ref") != state["claim_id"] or not state["claim_id"]
                    or not state["checkpoint"] or event.get("checkpoint_ref") != state["checkpoint"]["id"]):
                state["ignored_events"].append(event["id"])
                continue
            prior_claim = state["claim_id"]
            stage_fields = {key: claim_event[key] for key in ("task_stage", "task_stage_plan")
                            if claim_event and key in claim_event}
            state.update(status="free" if kind == "claim_release" else "active",
                         holder=None if kind == "claim_release" else successor,
                         claim_id=None if kind == "claim_release" else event["id"],
                         last_claim_id=prior_claim if kind == "claim_release" else event["id"],
                         result_id=None, resume_from=state["checkpoint"], checkpoint=None,
                         generation_required=True, conflicting_actors=[])
            state["transitions"].append(event["id"])
            claim_event = None if kind == "claim_release" else {**event, **stage_fields}
        elif (kind == "checkpoint" and state["status"] in ("active", "returned")
              and actor == state["holder"] and state["claim_id"]
              and event.get("claim_id") == state["claim_id"]
              and event.get("ref") == (state["checkpoint"] or {}).get("id")
              and all(isinstance(event.get(name), str) and event[name]
                      for name in ("next_step", "revision"))):
            state["checkpoint"] = event
        elif kind == "result" and (actor == "owner" or actor.startswith("agent:")):
            if state["status"] == "cancelled":
                continue
            authors[event["id"]] = actor
            if state["holder"] not in (None, actor):
                state["status"] = "conflict"
                state["conflicting_actors"] = sorted(set(
                    [state["holder"], actor, *state["conflicting_actors"]]))
            elif state["status"] != "conflict":
                state.update(holder=actor, status="awaiting_review", result_id=event["id"])
                if isinstance(event.get("task_stage"), str):
                    state["stage_binding"] = {"stage": event["task_stage"], "plan": event.get("task_stage_plan")}
        elif (kind in ("accept", "return") and actor == "owner" and state["status"] == "conflict"
              and not state["generation_required"] and event.get("ref") in authors):
            # Before claims one could take a task and another hand it in. The owner named the very result he decided on:
            # that settled whose work it is. Today such a decision is refused until he says who goes on.
            state.update(status="accepted" if kind == "accept" else "returned", holder=authors[event["ref"]],
                         result_id=event["ref"], conflicting_actors=[])
        elif kind in ("accept", "return") and state["status"] in ("cancelled", "conflict"):
            state["ignored_events"].append(event["id"])
        elif (kind in ("accept", "return") and actor == "owner"
              and state["status"] not in ("cancelled", "conflict")
              and state["result_id"] and event.get("ref") == state["result_id"]):
            if kind == "return" and state["status"] == "accepted":
                state["reopened_accepted"] = True
            elif kind == "accept":
                state.pop("reopened_accepted", None)
            state["status"] = "accepted" if kind == "accept" else "returned"
    return {**state, "claim_event": claim_event}


def claim_task(companion: Path, actor: str, task: str, text: str,
               **fields: Any) -> dict[str, Any]:
    """Check and append under one lock; same actor retry returns original event.

    Owner manual start and MCP/CLI agent start share this path. A cancelled,
    accepted, submitted or historically conflicting task is not silently reopened.
    """
    task = ch._check_name("task", task, ch.TASK_ID)
    if actor != "owner":
        if not actor.startswith("agent:"):
            raise ValueError("Invalid task actor")
        ch._check_name("agent", actor.removeprefix("agent:"))
    companion = Path(companion)
    with ch._journal_lock(companion):
        errors: list[int] = []
        events = ch.read_events(companion, errors)
        if errors:
            raise ValueError("Cannot claim a task with a damaged event journal.")
        from .queue_identity import assert_identity
        queue_label = assert_identity(companion, task, events)
        state = claim_state(events, task)
        status = state["status"]
        if status == "cancelled" and actor == "owner":
            # His own take brings the task back (see ``lifts_cancel``): a new claim, so whoever held it cannot write late.
            fenced = state["generation_required"] or state["holder"] is not None or state["last_claim_id"] is not None
            state.update(status="free", holder=None, claim_event=None, stage_binding=None, generation_required=fenced)
            status = "free"
        if status in ("cancelled", "accepted", "conflict"):
            raise ValueError(f"{task}: claim refused; task is {status}. Ask the owner.")
        if state["holder"] not in (None, actor):
            raise ValueError(f"{task}: already held by {state['holder']}; explicit handoff is required.")
        if status == "awaiting_review":
            raise ValueError(f"{task}: result awaits owner review; do not start a new attempt.")
        old = state["claim_event"]
        if old is not None:
            binding = state["stage_binding"] or {}
            for name, binding_key in (("task_stage", "stage"), ("task_stage_plan", "plan")):
                if name in fields and fields[name] != binding.get(binding_key):
                    raise ValueError(f"{task}: active claim has a different stage; reconcile it first.")
            return old
        # A returned legacy result can have no preceding take. The original
        # author can now establish an explicit claim without discarding history.
        event = {"id": "e-" + uuid.uuid4().hex, "at": ch._now(), "by": actor,
                 "kind": "take", "target": task, "text": text.strip(),
                 "claim_version": 2 if state["generation_required"] else 1,
                 **({"previous_claim_id": state["last_claim_id"]} if state["generation_required"] else {}),
                 **{k: v for k, v in fields.items() if v is not None and k != "queue_label"}}
        if queue_label:
            event["queue_label"] = queue_label
        return ch._append_locked(companion, event)


def public_state(state: dict[str, Any]) -> dict[str, Any]:
    """The public reducer omits the original event envelope, not its identity."""
    result = {key: value for key, value in state.items()
              if key not in ("claim_event", "ignored_events", "transitions")}
    # Studio decorates the journal envelope with per-agent acknowledgements;
    # neither those nor arbitrary historical fields belong to the stable checkpoint.
    keys = ("id", "at", "by", "kind", "target", "text", "claim_id", "ref", "next_step", "revision")
    for field in ("checkpoint", "resume_from"):
        if result.get(field) is not None:
            result[field] = {key: result[field][key] for key in keys if key in result[field]}
    return result


def _bounded(value: str, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be a non-empty string of at most {limit} characters")
    return value.strip()


def save_checkpoint(companion: Path, actor: str, task: str, claim_id: str,
                    next_step: str, summary: str, revision: str,
                    previous_checkpoint_id: str | None = None) -> dict[str, Any]:
    """Save an explicit resume point under the current claim and journal lock.

    The caller provides the prior checkpoint ID (null on the first write).
    An exact retry is idempotent, but a stale divergent write is refused.
    A revision is the author's reference, not independent code-state evidence.
    """
    task = ch._check_name("task", task, ch.TASK_ID)
    if actor != "owner":
        if not actor.startswith("agent:"):
            raise ValueError("Invalid task actor")
        ch._check_name("agent", actor.removeprefix("agent:"))
    claim_id = _bounded(claim_id, "claim_id", 128)
    next_step = _bounded(next_step, "next_step", 4000)
    summary = _bounded(summary, "summary", 12000)
    revision = _bounded(revision, "revision", 2000)
    if previous_checkpoint_id is not None:
        previous_checkpoint_id = _bounded(previous_checkpoint_id, "previous_checkpoint_id", 128)
    companion = Path(companion)
    with ch._journal_lock(companion):
        errors: list[int] = []
        events = ch.read_events(companion, errors)
        if errors:
            raise ValueError("Cannot save a checkpoint with a damaged event journal.")
        state = claim_state(events, task)
        if (state["status"] not in ("active", "returned") or
                state["holder"] != actor or state["claim_id"] != claim_id):
            raise ValueError(f"{task}: checkpoint refused; current active claim and actor must match.")
        previous = state["checkpoint"]
        if previous is not None and (
                previous.get("ref") == previous_checkpoint_id
                and previous["next_step"] == next_step and previous["text"] == summary
                and previous["revision"] == revision):
            return previous
        if (previous or {}).get("id") != previous_checkpoint_id:
            raise ValueError(f"{task}: checkpoint changed; read task_status before retrying.")
        event = {"id": "e-" + uuid.uuid4().hex, "at": ch._now(), "by": actor,
                 "kind": "checkpoint", "target": task, "text": summary,
                 "claim_id": claim_id, "ref": previous_checkpoint_id,
                 "next_step": next_step, "revision": revision}
        return ch._append_locked(companion, event)


def _valid_actor(actor: str) -> str:
    if actor == "owner":
        return actor
    if not isinstance(actor, str) or not actor.startswith("agent:"):
        raise ValueError("Invalid task actor")
    ch._check_name("agent", actor.removeprefix("agent:"))
    return actor


def transition_claim(companion: Path, actor: str, task: str, claim_id: str,
                     checkpoint_id: str, *, successor: str | None = None,
                     reason: str) -> dict[str, Any]:
    """Release own work or perform an explicit owner-authorized named handoff.

    The caller must pass the claim and checkpoint they saw. Neither operation
    accepts the work, grants filesystem permissions, or stops another process.
    The owner adapter supplies actor=owner for handoff; no agent tool offers it.
    """
    actor = _valid_actor(actor)
    task = ch._check_name("task", task, ch.TASK_ID)
    claim_id = _bounded(claim_id, "claim_id", 128)
    checkpoint_id = _bounded(checkpoint_id, "checkpoint_id", 128)
    reason = _bounded(reason, "reason", 4000)
    if successor is not None:
        successor = _valid_actor(successor)
        if actor != "owner":
            raise ValueError("Only the owner can transfer a task to another actor.")
    kind = "claim_release" if successor is None else "claim_handoff"
    companion = Path(companion)
    with ch._journal_lock(companion):
        errors: list[int] = []
        events = ch.read_events(companion, errors)
        if errors:
            raise ValueError("Cannot change a claim with a damaged event journal.")
        state = claim_state(events, task)
        # Exact response retry before any later generation was established.
        for event in reversed(events):
            if (event.get("target") == task and event["kind"] == kind and event["by"] == actor
                    and event.get("ref") == claim_id and event.get("checkpoint_ref") == checkpoint_id
                    and event.get("successor") == successor and event["text"] == reason
                    and event["id"] in state["transitions"]):
                if ((kind == "claim_release" and state["status"] == "free"
                     and state["last_claim_id"] == claim_id) or
                    (kind == "claim_handoff" and state["claim_id"] == event["id"])):
                    return event
                break
        if (state["status"] not in ("active", "returned") or state["claim_id"] != claim_id
                or (state["checkpoint"] or {}).get("id") != checkpoint_id):
            raise ValueError(f"{task}: assignment or checkpoint changed; reload task_status.")
        if kind == "claim_release" and state["holder"] != actor:
            raise ValueError(f"{task}: only its current holder can release the task.")
        if successor == state["holder"]:
            raise ValueError("Handoff successor is already the holder.")
        event = {"id": "e-" + uuid.uuid4().hex, "at": ch._now(), "by": actor,
                 "kind": kind, "target": task, "text": reason, "ref": claim_id,
                 "checkpoint_ref": checkpoint_id}
        if successor is not None:
            event["successor"] = successor
        return ch._append_locked(companion, event)


def _check_write(state: dict[str, Any], actor: str, task: str,
                 claim_id: str | None, *, manual_observation: bool = False) -> str | None:
    """Compatibility: old untransferred tasks may omit a claim ID. Once a task
    is released or handed off, every agent result/check needs its explicit
    generation. Actor labels alone cannot distinguish A -> B -> A.
    """
    if state["status"] in ("cancelled", "conflict"):
        raise ValueError(f"{task}: {state['status']}; reload task_status.")
    if state["status"] == "accepted" and not manual_observation:
        raise ValueError(f"{task}: owner accepted this result; ask the owner to return it before continuing.")
    if state["generation_required"] and state["status"] not in ("active", "returned", "awaiting_review"):
        raise ValueError(f"{task}: no writable assignment; reload task_status.")
    if manual_observation:
        return state["claim_id"]  # association only; human evidence is not an automated check
    if state["holder"] not in (None, actor):
        raise ValueError(f"{task}: assignment changed; reload task_status.")
    if state["generation_required"] and claim_id is None:
        raise ValueError(f"{task}: claim_id required after handoff or release; reload task_status.")
    if claim_id is not None and claim_id != state["claim_id"]:
        raise ValueError(f"{task}: assignment changed; reload task_status.")
    return state["claim_id"]


def _read_claim(companion: Path, task: str) -> dict[str, Any]:
    errors: list[int] = []
    events = ch.read_events(companion, errors)
    if errors:
        raise ValueError("Cannot write work with a damaged event journal.")
    from .queue_identity import assert_identity
    queue_label = assert_identity(companion, task, events)
    return {**claim_state(events, task), "queue_label": queue_label}


def before_check(companion: Path, actor: str, task: str, claim_id: str | None) -> str | None:
    """Capture a generation before launching a check or report state scan; recheck at submission."""
    _valid_actor(actor)
    ch._check_name("task", task, ch.TASK_ID)
    with ch._journal_lock(Path(companion)):
        return _check_write(_read_claim(Path(companion), task), actor, task, claim_id)


def append_work_event(companion: Path, actor: str, kind: str, task: str,
                      text: str, claim_id: str | None = None, *, expected_unchanged: bool = False,
                      _stage_guard: dict | None = None, **fields: Any) -> dict[str, Any]:
    """The common checked write boundary for current task evidence and results."""
    _valid_actor(actor)
    ch._check_name("task", task, ch.TASK_ID)
    if kind not in ("evidence", "result"):
        raise ValueError("Invalid work event kind")
    companion = Path(companion)
    with ch._journal_lock(companion):
        state = _read_claim(companion, task)
        if expected_unchanged and state["claim_id"] != claim_id:
            raise ValueError(f"{task}: assignment changed while work was being prepared; reload task_status.")
        effective = _check_write(state, actor, task, claim_id,
                                 manual_observation=(kind == "evidence" and actor == "owner"
                                                     and fields.get("evidence_kind") == "manual"))
        if _stage_guard is not None:
            from .route import stage_of, validate_stage_submission
            if kind != "result" or stage_of(task) != _stage_guard["stage"]:
                raise ValueError("Stage result guard does not match the submission")
            errors: list[int] = []
            events = ch.read_events(companion, errors)
            if errors:
                raise ValueError("Cannot submit stage with a damaged event journal.")
            validate_stage_submission(companion, _stage_guard, events)
        event = {"id": "e-" + uuid.uuid4().hex, "at": ch._now(), "by": actor,
                 "kind": kind, "target": task, "text": text.strip(),
                 **{k: v for k, v in fields.items() if v is not None and k != "queue_label"}}
        if state["queue_label"]:
            event["queue_label"] = state["queue_label"]
        if effective:
            event["claim_id"] = effective
        if _stage_guard and _stage_guard.get("verification"):
            verification_id = "e-" + uuid.uuid4().hex
            event.update(verification_request_id=_stage_guard["request_id"],
                         verification_report_id=verification_id)
            ch._append_locked(companion, event)
            ch._append_locked(companion, {"id": verification_id, "at": ch._now(), "by": actor,
                              "kind": "stage_verify_report", "target": task, "text": event["text"],
                              "verdict": "confirmed", "evidence": event.get("files") or [],
                              "ref": event["id"], "request_id": _stage_guard["request_id"]})
            return event
        return ch._append_locked(companion, event)


def recover_claim(companion: Path, task: str, expected_version: str,
                  reason: str, *, successor: str | None = None,
                  confirm_stopped: bool = False) -> dict[str, Any]:
    """Owner-only recovery when a holder cannot supply a checkpoint or history conflicts.

    A deliberate operator statement that old writers stopped is required. The
    version includes the last observed task event, so stale forms cannot
    silently replace newer activity. No checkpoint is invented. Return/accept
    decisions must be made through their own paths, not this operation.
    """
    if confirm_stopped is not True:
        raise ValueError("Confirm that prior writers stopped before recovery.")
    task = ch._check_name("task", task, ch.TASK_ID)
    expected_version = _bounded(expected_version, "expected_version", 128)
    reason = _bounded(reason, "reason", 4000)
    if successor is not None:
        successor = _valid_actor(successor)
    companion = Path(companion)
    with ch._journal_lock(companion):
        errors: list[int] = []
        events = ch.read_events(companion, errors)
        if errors:
            raise ValueError("Cannot recover a claim with a damaged event journal.")
        state = claim_state(events, task)
        recent = next((e for e in reversed(events) if e.get("target") == task), None)
        if (recent and recent["id"] == state["version"] and recent["kind"] == "claim_recover"
                and recent["id"] in state["transitions"] and recent.get("expected_version") == expected_version
                and recent.get("successor") == successor and recent["text"] == reason):
            return recent
        if state["version"] != expected_version:
            raise ValueError(f"{task}: task changed since it was displayed; reload task_status.")
        if not (state["status"] == "conflict" or
                (state["status"] in ("active", "returned") and not state["checkpoint"])):
            raise ValueError(f"{task}: recovery is only for a conflict or missing checkpoint; use normal review or handoff.")
        event = {"id": "e-" + uuid.uuid4().hex, "at": ch._now(), "by": "owner",
                 "kind": "claim_recover", "target": task, "text": reason,
                 "expected_version": expected_version, "confirm_stopped": True}
        if successor is not None:
            event["successor"] = successor
        return ch._append_locked(companion, event)
