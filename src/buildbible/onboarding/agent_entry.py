"""Versioned first contact for any agent; read-only view over existing project services.

The connection's existing scope is authoritative. Entry never starts jobs, takes a
task, acknowledges an event or grants access to the owner API.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from . import changes as ch
from .reporting import may_offer

SCHEMA = "buildbible.agent_entry/1"
PURPOSE = ("BuildBible is the owner's local production studio for any project. "
           "Agents are optional; people use the same tasks, tools, evidence and acceptance.")
RULES = [
    "Work only on the owner's authorized task and write scope; never assume write permission from this response.",
    "New requirements enter the existing queue; additions alone do not interrupt active work or change priority.",
    "Never take someone else's work unasked; read current state and reconcile handoffs before writing.",
    "Consult the tool guide before running a tool; use registered operations and exact inputs.",
    "Prefer the owner-connected kit. Its last check is historical, not permission to install or proof of a running service.",
    "Report evidence on the actual revision; only the owner accepts. Do not equate a preview or a passed check with acceptance.",
    "When using Review Board for movement work, first read tool_help('review-board'), list_movements for the code and check_movement_stage before producing the next attempt. Follow the owner-selected required stages, not whichever files exist. A missing, pending, returned or stale predecessor blocks later work; different inputs and capture methods do not waive approval.",
    "To bind an imported asset, job output or pipeline result to a movement, pass binding={code,stage,role,step?,output?,note?,title?} to import_asset, start_job, keep_output or pipeline start. Use the exact output name when a job makes several outputs; pipeline binding requires its step id. Role attempt registers a new take, view a secondary angle and evidence a reference. A successful bound keep needs no add_movement_step. Use list_movement_videos for unassigned items and conflicting copies. Binding never grants approval or changes the owner's route.",
    "Do not publish private sources, install tools, change permissions or commit/push unless the current assignment allows it.",
    "Read owner changes before resuming; acknowledge only after taking them into account.",
    "Keep the claim ID returned by take_task; pass it to checks and results. A stale refusal means stop and reload; never switch generations without authorization.",
    "A queued heavy job waits for its turn or RAM/VRAM/CPU and starts by itself. Read job_status; do not duplicate or force-start it. Only the owner may hurry it.",
]
DISCOVERY = ["search_capabilities", "describe_capability", "list_assets", "import_asset",
             "start_job", "job_status", "cancel_job", "skill_catalog", "read_skill"]
PROFILE = ["list_projects", "search_tools", "machine_tools", "search_operations", "list_assets",
           "import_asset", "tool_help", "use_tool", "keep_output", "start_job", "job_status",
           "read_job_output", "cancel_job"]
WORKFLOW = [
    ("orient", "project_brief", "brief", "Read the current rules and the canonical queue."),
    ("reconcile", "pending_changes", "changes", "Read changes before work; acknowledge them after accounting for them."),
    ("owner_stage_verification", "said_stages_to_verify", "call <companion> said_stages_to_verify", "When the owner requests verification of stages passed by their word, inspect the files read-only, then report_said_stage. This is separate from task claims, automated checks and owner acceptance. Do not interrupt an active assignment."),
    ("inspect", "task_status", "task-status", "Inspect ownership, evidence and the latest result before selecting work."),
    ("placement", "place_tasks", "call <companion> place_tasks", "Optional route placement, separate from claiming. Owner positions prevail; a take retry never creates a new placement."),
    ("claim", "take_task", "take", "Take only the authorized task, when it is free or explicitly handed off."),
    ("checkpoint", "task_checkpoint", "checkpoint", "Save next step and revision under your active claim."),
    ("release", "release_task", "release-task", "Release only your own saved checkpoint. Only the owner may hand off."),
    ("discover", "tool_help", "tool-help", "Read the guide or search_capabilities / describe_capability."),
    ("thing", "find_cards", "call <companion> find_cards", "When work involves a thing, search existing cards before creating it; read thing_card. Fill only authorized fields; owner-edited fields prevail."),
    ("job_wait", "job_status", "call <companion> job_status", "For a registered background job, keep its ID; queued for memory or a turn starts automatically. Do not duplicate or force it."),
    ("verify", "list_checks", "call <companion> list_checks", "Use owner-approved checks with your claim_id; run_check binds evidence to the code state and claim only if the state is known and unchanged; process exit alone is not proof."),
    ("submit", "report_result", "report", "Answer the owner with claim_id: «было → стало» in shows, what changed, what was checked, what is left. He accepts it or sends it back; owner acceptance is separate."),
    ("feedback", "feedback_report", "feedback add", "Optional: record a concrete obstacle or suggestion in the scoped inbox, continue current work. Never change task order or assignment from feedback. It stays on this computer. To tell the authors of BuildBible or send them a change, use the skill buildbible-contribute: nothing is published without the person's yes to the exact text."),
    ("share", "read_skill", "call <companion> read_skill name=buildbible-contribute", "Optional, after the result is handed in. If this work made something others could use (a fix of BuildBible itself, a tool, a skill, a recipe), you may ask the person once, in one sentence, whether to offer it to everybody: BuildBible is made by the people who use it. Never in the middle of work, never twice about one thing, never for private material; silence or no is a no. They ask to stop such questions: «buildbible sharing off»."),
]

def _tool_guide(scope: str) -> dict[str, Any]:
    """Read-only call templates. Owner notes and schemas stay behind their scoped handlers."""
    search = [
        {"tool": "search_capabilities", "arguments": {"query": "<intent>"}},
        {"tool": "describe_capability", "arguments": {"capability": "<result id>"}},
    ]
    if scope == "discovery":
        return {"mcp": search, "how": "Search by intent. Read the selected instruction and schema. "
                "Only approved capabilities are visible. No match means no grant."}
    profile = scope == "profile"
    project = {"project_id": "<authorized project id>"} if profile else {}
    steps = [{"tool": "list_projects", "arguments": {}}] if profile else []
    steps.extend([
        {"tool": "tool_help", "arguments": project},
        {"tool": "tool_help", "arguments": {**project, "tool": "<tool id>"}},
        {"tool": "tool_help", "arguments": {**project, "operation": "<operation id>"}},
    ])
    if profile:
        steps.append({"tool": "search_operations", "arguments": {**project, "query": "<intent>"}})
    else:
        steps.extend(search)
        steps.append({"tool": "where_to_look", "arguments": {"topic": "<direction or need, when nothing here fits>"}})
    cli = ["buildbible guide", "buildbible guide <tool-id>"]
    if not profile:
        cli.append("buildbible tool-help <authorized-companion> <tool-id> [--operation <operation-id>]")
        cli.append("buildbible call <authorized-companion> [<any tool named here>] [name=value …] --agent <name>")
    return {"mcp": steps, "cli": cli,
            "how": "Use the catalog or search by intent. Read the tool memo and owner notes first. "
                   "Check operation inputs, cost and availability before any authorized work. "
                   "Actions use use_tool. Operations use start_job then job_status. "
                   "For movement evidence, pass a binding object to import_asset, start_job, keep_output or pipeline start; pipeline bindings name a step, and multi-output jobs name an output. "
                   "Offline guides describe built-ins only. A guide grants no access. "
                   "Without MCP every tool here is «buildbible call»: the same list, rights and answers; --how tells what one takes."}


def _base(scope: str, agent: str) -> dict[str, Any]:
    ch.check_agent(agent)
    return {"schema": SCHEMA, "purpose": PURPOSE, "scope": scope, "agent": agent,
            "read_only_entry": True, "owner_acceptance": True, "tool_guide": _tool_guide(scope),
            "rules": list(RULES)}

def _manifest(companion: Path) -> dict[str, Any]:
    p = Path(companion) / ".buildbible" / "project.json"
    if not p.is_file():
        raise ValueError(f"{companion} is not a BuildBible companion (run adopt first)")
    return json.loads(p.read_text(encoding="utf-8"))


def _bounded_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Queue cards show a short pointer, not a second copy of every long checkpoint.
    The exact one being resumed remains in resume.exact_checkpoint / task_status.
    """
    work = entry.get("work")
    if not work:
        return entry
    claim = dict(work["claim"])
    for key in ("checkpoint", "resume_from"):
        checkpoint = claim.get(key)
        if checkpoint:
            claim[key] = {"id": checkpoint["id"], "at": checkpoint["at"],
                          "next_step": checkpoint["next_step"][:240],
                          "revision": checkpoint["revision"][:160],
                          "detail_with": "task_status"}
    if claim.get("recovery"):
        claim["recovery"] = {**claim["recovery"], "note": claim["recovery"]["note"][:240]}
    conflicts = claim.get("conflicting_actors", [])
    claim["conflicting_actor_count"] = len(conflicts)
    claim["conflicting_actors"] = conflicts[:12]
    return {**entry, "work": {**work, "claim": claim}}

def project_entry(companion: Path, agent: str, *, discovery_only: bool = False,
                  task_id: Optional[str] = None, project_id: Optional[str] = None) -> dict[str, Any]:
    """Project entry; restricted discovery deliberately does not read the task journal."""
    data = _base("discovery" if discovery_only else "project", agent)
    from .mcp_server import registered_tool_names
    names = list(registered_tool_names(discovery_only))
    data.update(available_tools=names, available_tool_count=len(names),
                tool_inventory_note="Compact names from actual registration. Fetch only schemas you need; a truncated client display is not a missing tool.")
    metadata = _manifest(companion)
    if project_id is not None and project_id != metadata["id"]:
        raise ValueError(f"Project {project_id!r} is not available to this connection.")
    data["project"] = {"id": metadata["id"], "name": metadata["name"]}
    if discovery_only:
        if task_id is not None:
            raise ValueError("This discovery connection has no task access; use the authorized project MCP.")
        data.update(task_access=False,
                    next_action={"tool": "search_capabilities", "reason": "Search by intent; describe the selected capability before use."},
                    task_workflow="Not exposed by this connection. Ask the owner for the project MCP if task work is required.")
        return data

    from .brief import build_brief
    from .work import cancelled_tasks, owner_tasks, work_state
    if task_id is not None:
        ch._check_name("task", task_id, ch.TASK_ID)

    def unavailable(reason: str, error_count: int | None = None) -> dict[str, Any]:
        return {**data, "task_access": True, "state": "unavailable",
                "pending": {"count": None, "journal_errors": error_count, "owner_count": None},
                "queue": {"readable": False, "open_candidates": [], "open_candidate_count": 0,
                          "active_for_agent": [], "note": "Unknown state; no new work is safe to claim."},
                "next_action": {"tool": "ask_owner", "reason": reason}}

    from .queue_identity import queue_identities, project_queue_view
    errors: list[int] = []
    try:
        # Optimistic read-only snapshot of the append-only journal. The brief
        # (including route), pending changes and claim reducer may read it at
        # different times. Never emit a mixed generation, and do not hold the
        # writer lock during file/tool inspection. Retry at most once.
        for attempt in range(2):
            before = ch.read_events(companion, errors)
            if errors:
                return unavailable("Journal damaged; do not claim tasks on incomplete evidence.", len(errors))
            brief = build_brief(companion, include_closed=True, raw_queue=True)
            # Definitions only: no card reads, file scans, tool probes or jobs.
            # This also participates in the journal snapshot retry below.
            from .conveyor import active_spec
            try:
                spec = active_spec(companion)
                kinds = (spec or {}).get("kinds", [])
                production = {"status": "configured" if spec else "not_configured",
                              "tracks": (spec or {}).get("track_ids", [])[:12],
                              "kind_count": len(kinds), "kinds": [
                                  {"id": k["id"], "title": str(k.get("title") or k["id"])[:160],
                                   "step_count": len(k.get("steps") or [])} for k in kinds[:12]],
                              "inspect_with": ["conveyor_state", "find_cards"],
                              "note": "Recorded kind definitions only; inspect the actual thing/card before work."}
            except (OSError, ValueError, KeyError, TypeError):
                production = {"status": "unavailable", "inspect_with": ["conveyor_state", "find_cards"],
                              "reason": "Production definitions cannot be read safely; no thing or work grant inferred."}
            queue = brief.get("queue")
            waiting = ch.pending(companion, agent, errors)
            events = [e for e in before if not e.get("private")]
            identities = queue_identities(companion, queue, events)
            queue_delta = ch.queue_delta_preview(companion, queue, before)
            after = ch.read_events(companion, errors)
            if errors:
                return unavailable("Journal damaged; do not claim tasks on incomplete evidence.", len(errors))
            if before == after:
                break
        else:
            return {**unavailable("Journal changed during both entry reads; retry before choosing work."),
                    "state": "stale", "next_action": {"tool": "agent_entry",
                      "arguments": {"task_id": task_id} if task_id else {},
                      "reason": "Concurrent journal changes; reload the first entry without taking work."}}
        states = work_state(events)
    except (OSError, ValueError, KeyError, TypeError):
        return unavailable("Unable to read project state reliably; reconcile it with the owner before claiming tasks.")
    queue = project_queue_view(queue, identities)
    requested_id = task_id
    selected_identity = next((i for i in identities if task_id in i["related_ids"]), None)
    if selected_identity and selected_identity["effective_id"]:
        task_id = selected_identity["effective_id"]
    noncanonical = {ident for i in identities for ident in i["related_ids"]
                    if ident != i["effective_id"]}
    ambiguous_ids = {ident for i in identities if i["requires_owner"] for ident in i["related_ids"]}

    def identity_summary(identity):
        if not identity:
            return None
        return {**identity, **{k: identity[k][:12] for k in ("queue_ids", "related_ids", "history_ids")},
                "related_id_count": len(identity["related_ids"])}

    work = {}
    for task, w in states.items():
        claim = w["claim"]
        if claim["status"] != "free" or claim["generation_required"] or w["agent"] or w.get("result"):
            work[task] = {"by": w["agent"],
                          "verdict": w["verdict"], "decision": (w.get("decision") or {}).get("kind"),
                          "claim": claim}
    cancelled = cancelled_tasks(events)
    entries = []
    for row in (queue or {}).get("items", []):
        if row["id"] in cancelled and row["id"] != task_id:
            continue
        entries.append({"id": row["id"], "title": row["title"], "status": row["status"],
                        "source": (queue or {}).get("display_path", queue["path"]),
                        "line": row["line"], "work": work.get(row["id"]),
                        **({"queue_row_id": row["queue_row_id"]} if "queue_row_id" in row else {})})
    ids = {e["id"] for e in entries}
    for item in owner_tasks(events):
        if item["id"] not in ids:
            entries.append({"id": item["id"], "title": item["text"], "status": "open",
                            "source": "owner_journal", "work": work.get(item["id"])})
    # A route stage or removed queue item can still have unfinished work in the journal.
    ids = {e["id"] for e in entries}
    for ident, w in work.items():
        if ident not in ids and ident not in cancelled and w["decision"] != "accept":
            entries.append({"id": ident, "title": ident, "status": "journal_only", "source": "work_journal", "work": w})
    # Keep the first response bounded even when the owner has a very long task description.
    for e in entries:
        e["title"] = e["title"][:300]
    by_id = {e["id"]: e for e in entries}
    unresolved = [e for e in entries if (e.get("work") or {}).get("by") == agent
                  and e["work"]["claim"]["status"] in ("active", "returned", "awaiting_review")]
    returned = [e for e in unresolved if e["work"]["claim"]["status"] == "returned"]
    awaiting = [e for e in unresolved if e["work"]["claim"]["status"] == "awaiting_review"]
    own = [e for e in unresolved if e["work"]["claim"]["status"] == "active"]
    conflicts = [e for e in entries if (e.get("work") or {}).get("claim", {}).get("status") == "conflict"]
    # Do not silently assume that a queue document's first item is approved for this agent.
    queue_unreadable = bool((queue or {}).get("unreadable"))
    source_status = ("unreadable" if queue_unreadable else "not_configured" if queue is None
                     else "confirmed" if brief["mapping_status"] == "confirmed" else "proposed")
    candidates = [e for e in entries if not queue_unreadable and e["id"] not in noncanonical and e["status"] == "open"
                  and (not e["work"] or e["work"]["claim"]["status"] == "free")]
    selected = by_id.get(task_id) if task_id else None
    route = brief.get("route") or {}
    from .brief import verify_requests, verification_reports
    route_readable = route.get("status") != "error"
    requested_ids = verify_requests(route) if route_readable else []
    report_rows = verification_reports(route) if route_readable else []
    stage_rows = {row["id"]: row for row in route.get("stages") or []}
    verification_requests = {"state": "available" if route_readable else "unavailable",
                             "count": len(requested_ids) if route_readable else None,
                             "items": [{"stage": ident, "title": str(stage_rows[ident].get("title") or ident)[:160],
                                        "request_id": (stage_rows[ident].get("verify") or {}).get("request_id"),
                                        "requested_at": (stage_rows[ident].get("verify") or {}).get("at")}
                                       for ident in requested_ids[:5]],
                             "inspect_with": "said_stages_to_verify",
                             "report_with": "report_said_stage",
                             "note": "Owner-requested read-only file verification, not a task claim or priority change. Use the authorized project MCP."}
    verification_results = {"state": "available" if route_readable else "unavailable",
                            "count": len(report_rows) if route_readable else None,
                            "items": report_rows[:5], "inspect_with": "project_route",
                            "note": "Latest recorded file reports, distinct from automated checks and owner acceptance; a report can be historical."}
    route_here = [{"track_id": r.get("track_id"), "stage": r.get("stage"), "basis": r.get("basis")}
                  for r in route.get("here", [])][:12]
    if selected and selected.get("source") != "owner_journal":
        # Detail is bounded in build_brief, but give the complete source location too.
        row = next((r for r in (queue or {}).get("items", []) if r["id"] == task_id), {})
        selection_detail = row.get("detail")
        selected = {**selected, "detail": selection_detail}
    if task_id and selected is None:
        selection = {"id": task_id, "status": "not_in_current_queue",
                     "reason": "Inspect task_status and project_route; do not invent or recreate a task."}
    elif selected:
        selection = selected
    else:
        selection = None
    if ((selected_identity and selected_identity["requires_owner"])
            or any(e["id"] in ambiguous_ids for e in unresolved)):
        next_action = {"tool": "ask_owner", "reason": "Ambiguous queue identity; reconcile existing task IDs before claiming."}
    elif errors or (queue or {}).get("unreadable"):
        next_action = {"tool": "project_brief", "reason": "State is incomplete; do not claim new work. Inspect the error and ask the owner if blocked."}
    elif any(e["id"] == task_id or f"agent:{agent}" in e["work"]["claim"]["conflicting_actors"]
             for e in conflicts):
        next_action = {"tool": "ask_owner", "reason": "Historical competing claims require explicit owner recovery or reconciliation."}
    elif waiting or queue_delta.get("unjournaled_count") or queue_delta.get("known_delta_lower_bound"):
        next_action = {"tool": "pending_changes", "reason": "Read journaled changes and import direct queue edits before continuing or taking work."}
    elif task_id or len(unresolved) == 1:
        next_action = {"tool": "task_status", "arguments": {"task_id": task_id or unresolved[0]["id"]},
                       "reason": "Inspect the existing task, ownership and evidence; do not create a replacement."}
    elif requested_ids and not unresolved:
        next_action = {"tool": "said_stages_to_verify",
                       "reason": "The owner asked for read-only file verification of stages. Use the authorized project MCP; do not claim ordinary candidates or accept a stage."}
    else:
        next_action = {"tool": "project_brief", "reason": "Read current rules and the canonical queue; do not infer authorization."}
    resumable = [e for e in own + returned if e["id"] not in ambiguous_ids
                 and (task_id is None or e["id"] == task_id)]
    resume_claim = resumable[0]["work"]["claim"] if len(resumable) == 1 else None
    exact_checkpoint = (resume_claim["checkpoint"] or resume_claim["resume_from"]) if resume_claim else None
    checkpoint_id = (resume_claim.get("checkpoint") or {}).get("id") if resume_claim else None
    # Since V-149 A3, the project brief also knows the owner-selected kit.
    # Expose only its already-recorded public project summary, never configs,
    # commands, credentials or a probe of the actual external service.
    kit = brief.get("tools") or []
    connected_tools = {"count": len(kit), "items": [
        {"tool": str(t.get("tool") or "")[:160], "kind": str(t.get("kind") or "")[:80],
         "for": [str(purpose)[:160] for purpose in (t.get("for") or [])[:8]],
         "last_check_ok": t.get("ok") if isinstance(t.get("ok"), bool) else None}
        for t in kit[:12]],
        "inspect_with": "project_brief",
        "note": "Recorded owner-connected kit, not a live check or permission to connect/install more tools."}
    scope = brief.get("evidence_scope") or {"status": "not_configured", "inputs": []}
    scope_view = {**scope, "inputs": scope.get("inputs", [])[:12], "input_count": len(scope.get("inputs", []))}
    approved = brief["checks"].get("approved", [])
    data.update(task_access=True, state="partial" if queue_unreadable else "available",
                mapping_status=brief["mapping_status"],
                access={"observation": "read_only", "external_edits": "explicit_owner_authorization_required",
                        "note": "Observation and mapping status do not grant or revoke separately authorized editor work. Confirm scope before edits; do not self-assign."},
                journal_revision=events[-1]["id"] if events else None,
                project_rules=[{"path": i["path"], "private": i["private"], "edit_via": i.get("edit_via")}
                               for i in brief["instructions"]][:12],
                route={"here": route_here, "inspect_with": "project_route", "status": route.get("status"),
                       "verification_requests": verification_requests, "verification_reports": verification_results},
                pending={"count": len(waiting), "journal_errors": len(errors),
                         "owner_count": sum(e.get("by") == "owner" for e in waiting),
                         "scope": "already_journaled", "queue_delta": queue_delta,
                         "refresh_required": True, "refresh_with": "pending_changes"},
                queue={"source": (queue or {}).get("display_path", (queue or {}).get("path")),
                       "readable": queue is not None and not queue_unreadable, "source_status": source_status,
                       "open_candidates": [_bounded_entry(e) for e in candidates[:5]],
                       "open_candidate_count": len(candidates), "active_for_agent": [_bounded_entry(e) for e in own[:5]],
                       "active_for_agent_count": len(own), "returned_for_agent": [_bounded_entry(e) for e in returned[:5]],
                       "awaiting_review_for_agent": [_bounded_entry(e) for e in awaiting[:5]], "unresolved_for_agent_count": len(unresolved),
                       "selected": _bounded_entry(selection) if selection else None, "conflicts": [_bounded_entry(e) for e in conflicts[:5]], "conflict_count": len(conflicts),
                       "identities": [identity_summary(i) for i in identities[:12]], "identity_count": len(identities),
                       "selected_identity": identity_summary(selected_identity), "requested_id": requested_id,
                       "note": "Candidates are in source order, not a grant or an automatic priority change."},
                connected_tools=connected_tools, evidence_scope=scope_view, production=production,
                approved_checks=[{"id": c["id"], "cwd": c.get("cwd") or "."} for c in approved[:12]],
                approved_check_count=len(approved), approved_checks_inspect_with="list_checks",
                workflow=[{"step": step, "tool": tool, "cli": cli, "why": why}
                          for step, tool, cli, why in WORKFLOW if step != "share" or may_offer()],
                next_action=next_action,
                required_before_work={"tool": "pending_changes", "reason": "Always refresh direct queue edits, even when the journal has no pending changes."},
                resume={"supported": "inspect existing task_status and owner changes",
                        "exact_checkpoint": exact_checkpoint,
                        "current_claim_id": resume_claim["claim_id"] if resume_claim else None,
                        "previous_checkpoint_id": checkpoint_id,
                        "checkpoint_inherited": bool(resume_claim and not resume_claim["checkpoint"] and exact_checkpoint),
                        "save_with": "task_checkpoint",
                        "note": "Checkpoint is author-reported; refresh changes before work. Use current_claim_id, not the inherited checkpoint claim. If no exact checkpoint exists, inspect files and journal; never invent one."})
    return data

def profile_entry(agent: str, projects: list[dict[str, Any]], *,
                  project_id: Optional[str] = None, task_id: Optional[str] = None) -> dict[str, Any]:
    """Only already-authorized project summaries, never a project MCP or task grant."""
    data = _base("profile", agent)
    if task_id is not None:
        raise ValueError("This profile connection has no task access; use the authorized project MCP.")
    selected = next((p for p in projects if p["project_id"] == project_id), None)
    if project_id is not None and selected is None:
        raise ValueError(f"Project {project_id!r} is not available to this connection.")
    data.update(task_access=False, projects=projects, selected_project=selected,
                available_tools=["agent_entry", *PROFILE], available_tool_count=1 + len(PROFILE),
                next_action={"tool": "search_operations" if selected else "list_projects",
                             "reason": "Choose an authorized project explicitly; search operations before execution."},
                task_workflow="To work a task, use the authorized project MCP. Profile tool operations do not claim, resume or accept tasks.")
    return data

def render(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
