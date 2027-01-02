"""BuildBible command line.

``init`` inspects this machine and the agent clients on it; ``observe`` is the
read-only inventory of an existing project; ``adopt`` connects that project
through a companion directory without writing into it.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .onboarding import observe_project, render_markdown
from .onboarding.environment import diff_environment, inspect_environment, render_environment


def _default_out(project: Path) -> Path:
    from .storage.db import get_default_db_path
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return get_default_db_path().parent / "onboarding" / f"{project.name}-{stamp}"


def _utf8_streams() -> None:
    """Reports are Russian and hooks are read as UTF-8; a Windows console defaults to a code page."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _duty_command(args) -> int:
    from datetime import datetime
    from .onboarding import duty
    companion = Path(args.companion)
    if not (companion / ".buildbible" / "project.json").is_file():
        raise ValueError(f"{companion} — не спутник проекта BuildBible")

    def at_time():
        if not args.at:
            return None
        value = datetime.fromisoformat(args.at)
        return value.astimezone() if value.tzinfo is None else value

    if args.action == "status":
        from .onboarding import window_wake
        out = {**duty.view(companion), "window_wake": window_wake.status(companion)}
        out.pop("runners", None)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.action == "tick":
        print(json.dumps(duty.tick(companion), ensure_ascii=False, indent=2))
    elif args.action == "wake-window":
        from .onboarding import window_wake
        print(json.dumps(window_wake.request(companion), ensure_ascii=False, indent=2))
    elif args.action == "post":
        print(json.dumps(duty.post(companion, "owner", args.text or ""), ensure_ascii=False, indent=2))
    elif args.action in ("schedule", "remind"):
        if args.action == "schedule" and not args.repeat:
            raise ValueError("schedule: нужен --repeat")
        timer = duty.add_timer(companion, "owner", args.text or "", at=at_time(),
                               repeat=args.repeat if args.action == "schedule" else None)
        print(json.dumps(timer, ensure_ascii=False, indent=2))
    elif args.action == "cancel":
        print(json.dumps(duty.cancel_timer(companion, args.text or "", "owner"), ensure_ascii=False, indent=2))
    elif args.action == "settings":
        changes = {}
        if args.enable or args.disable:
            changes["enabled"] = bool(args.enable)
        if args.worker:
            changes["worker"] = args.worker
        if args.runner:
            changes["runner"] = args.runner
        if args.allow_edits:
            changes["allow_edits"] = args.allow_edits == "yes"
        print(json.dumps(duty.set_settings(companion, changes) if changes else duty.settings(companion),
                         ensure_ascii=False, indent=2))
    elif args.action == "instructions":
        if args.file:
            print(duty.set_instructions(companion, Path(args.file).read_text(encoding="utf-8")) or "Указания убраны")
        else:
            print(duty.instructions(companion) or "Указаний нет")
    return 0


def _pairs(items, parser) -> dict:
    found = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            parser.error(f"expected KEY=VALUE, got {item!r}")
        try:
            found[key] = json.loads(value)  # numbers and true/false keep their type
        except ValueError:
            found[key] = value
    return found


def _pipeline_command(args, parser) -> int:
    """The owner's pipelines from the command line: the same service the Studio and agents use."""
    from .onboarding import jobs, pipelines
    from .onboarding.machine_lock import state_dir as owner_state

    companion = Path(args.companion)
    state = owner_state()
    jobs.load_operations(state)

    def binding_option():
        if not args.binding:
            return {}
        try:
            value = json.loads(args.binding)
        except json.JSONDecodeError as exc:
            parser.error(f"--binding must be a JSON object: {exc}")
        if not isinstance(value, dict):
            parser.error("--binding must be a JSON object")
        return {"binding": value}

    if args.action == "list":
        print(json.dumps({"pipelines": pipelines.listing(), "runs": pipelines.list_runs(companion)},
                         ensure_ascii=False, indent=2))
        return 0
    if not args.target:
        parser.error(f"pipeline {args.action} needs a pipeline or run id")
    if args.action == "start":
        inputs = {k: str(v) for k, v in _pairs(args.input, parser).items()}
        options = {"state_dir": state, **binding_option()}
        done = pipelines.start_run(companion, "owner", args.target, inputs, _pairs(args.set, parser), **options)
    elif args.action == "status":
        done = pipelines.run_state(companion, args.target, state_dir=state, start=False)
    elif args.action == "verdict":
        if args.approve == args.reject or not args.step or not args.take:
            parser.error("verdict needs --step, --take and one of --approve / --reject")
        done = pipelines.verdict(companion, args.target, args.step, args.take,
                                 "approved" if args.approve else "rejected", args.comment, again=args.again,
                                 edits=_pairs(args.edit, parser), state_dir=state, **binding_option())
    elif args.action == "again":
        if not args.step:
            parser.error("again needs --step")
        done = pipelines.again(companion, "owner", args.target, args.step, None, _pairs(args.edit, parser),
                               args.comment, state_dir=state)
    else:
        done = pipelines.stop(companion, "owner", args.target)
    if args.action in ("start", "verdict", "again") and done["status"] == "running":
        # the takes run in this process: it stays until they reach a gate (Ctrl+C stops them)
        import time
        print(f"{done['id']}: дубли работают, жду ворот…", file=sys.stderr)
        while done["status"] == "running":
            time.sleep(2.0)
            done = pipelines.run_state(companion, done["id"], state_dir=state)
    print(json.dumps(done, ensure_ascii=False, indent=2))
    return 0


def _tool_memo(args, parser) -> int:
    from .onboarding import changes, jobs, tool_guides
    from .onboarding.machine_lock import state_dir

    state, companion = state_dir(), Path(args.companion)
    jobs.load_operations(state)
    try:
        if args.command == "tool-help":
            print(tool_guides.help_text(companion, state, args.tool, args.operation))
        else:
            payload = json.loads(args.payload)
            if not isinstance(payload, dict):
                parser.error("--payload must be a JSON object")
            print(tool_guides.use(companion, changes.check_agent(args.agent), args.tool, args.action, payload, state))
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv=None) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(prog="buildbible")
    sub = parser.add_subparsers(dest="command", required=True)
    obs = sub.add_parser("observe", help="Read-only inventory of an existing project (onboarding step 1)")
    obs.add_argument("path", help="Project directory to observe; it is never modified")
    obs.add_argument("--out", help="Directory for report.json and report.md (outside the project)")
    obs.add_argument("--stdout", choices=["md", "json"], help="Print the report instead of writing files")
    init = sub.add_parser("init", help="Inspect this machine: OS, hardware, tools, agent clients")
    init.add_argument("--json", action="store_true", help="Print the environment profile as JSON")
    adopt = sub.add_parser("adopt", help="Connect an existing project through a companion directory")
    adopt.add_argument("path", help="Product directory; it is never modified")
    adopt.add_argument("--companion", required=True, help="Companion directory outside the product")
    adopt.add_argument("--id", help="Project id (default: from the directory name)")
    adopt.add_argument("--name", help="Project name")
    adopt.add_argument("--private", action="append", default=[], help="Extra private source directory")
    relink = sub.add_parser("relink", help="The owner moved the product folder: point the project at the new place")
    relink.add_argument("project", help="Project id")
    relink.add_argument("folder", help="New product directory; it is only read")
    relink.add_argument("--confirm-no-git", action="store_true",
                        help="Confirm it is the same project when git cannot show it")
    ready = sub.add_parser("open", help="Open projects BuildBible already keeps, carried over from another computer or disk")
    ready.add_argument("folder", help="The companion of a project, or the folder where the companions lie")
    ready.add_argument("--product", help="Where the product lies now, when it is not found by itself")
    ready.add_argument("--same", action="store_true", help="Confirm it is the same project when git cannot show it")
    ready.add_argument("--list", action="store_true", help="Only say what is kept in the folder")
    feedback = sub.add_parser("feedback", help="Project feedback inbox; does not change task order")
    feedback_actions = feedback.add_subparsers(dest="feedback_action", required=True)
    for action in ("add", "list", "recurrences", "show", "clarify", "propose", "take-batch", "batch-status", "release-batch"):
        f = feedback_actions.add_parser(action)
        f.add_argument("companion")
        f.add_argument("--agent", required=True)
        if action in ("add", "clarify", "propose", "take-batch", "release-batch"):
            f.add_argument("--key", required=True, help="Reuse this idempotency key only for the same payload")
        if action == "add":
            f.add_argument("--payload", help="JSON object")
            f.add_argument("--category", "--kind")
            f.add_argument("--title")
            f.add_argument("--actual")
            f.add_argument("--expected")
            f.add_argument("--component", dest="component_id")
        elif action == "list":
            f.add_argument("--status")
            f.add_argument("--category")
            f.add_argument("--query", default="")
            for field in ("version","actor","component","confidence","since","until"):
                f.add_argument("--"+field)
            f.add_argument("--limit", type=int, default=50)
            f.add_argument("--offset", type=int, default=0)
        elif action == "recurrences":
            f.add_argument("--min-observations",type=int,default=2)
            f.add_argument("--limit",type=int,default=20)
            f.add_argument("--offset",type=int,default=0)
        elif action == "show":
            f.add_argument("issue_id")
            f.add_argument("--observation-offset", type=int, default=0)
            f.add_argument("--history-offset", type=int, default=0)
            f.add_argument("--clarification-offset", type=int, default=0)
            f.add_argument("--proposal-offset", type=int, default=0)
            f.add_argument("--proposal-id")
        elif action == "propose":
            f.add_argument("issue_id")
            f.add_argument("--payload",required=True)
        elif action == "take-batch":
            f.add_argument("--limit",type=int,default=20)
            f.add_argument("--lease-seconds",type=int,default=900)
        elif action == "release-batch":
            f.add_argument("--token",required=True)
        elif action == "clarify":
            f.add_argument("observation_id")
            f.add_argument("--text", required=True)
    guide = sub.add_parser("guide", help="Agent quick start: list or read built-in tool guides offline, without a project")
    guide.add_argument("tool", nargs="?", default="", help="Tool ID from buildbible guide")
    issue = sub.add_parser("issue-draft", help="A report about BuildBible itself: a draft without anything personal and a link to the form. Sends nothing")
    issue.add_argument("--kind", default="bug", help="bug, improvement, tool, share or take (I am making this)")
    issue.add_argument("--file", required=True, help='Text of the report: JSON {"what": …, "steps": …} or plain text; "-" reads the standard input')
    issue.add_argument("--title", default="", help="Without it the first line of the report becomes the title")
    issue.add_argument("--body", default="", help="Also write the text alone to this file, to be read, corrected and sent")
    issue.add_argument("--json", action="store_true", help="The same as JSON")
    sharing = sub.add_parser("sharing", help="May agents ask the person, once about a thing, whether to offer it to everybody")
    sharing.add_argument("state", nargs="?", choices=["on", "off"], help="Without it the present state is shown")
    taken = sub.add_parser("in-work", help="Who already makes what of BuildBible itself: look before you begin a thing. Asks GitHub, sends nothing")
    taken.add_argument("--json", action="store_true", help="The same as JSON")
    checked = sub.add_parser("tool-check", help="Is a tool made for BuildBible whole: loads its folder aside from the Studio and says what is missing")
    checked.add_argument("folder", help="Folder of the tool, with its pyproject.toml")
    checked.add_argument("--memo", action="store_true", help="Also show what an agent reads before it works with the tool")
    checked.add_argument("--json", action="store_true", help="The same as JSON")
    entry = sub.add_parser("agent-entry", help="First contact: agent scope, tool_guide and next actions (JSON)")
    entry.add_argument("companion", nargs="?", help="Project companion; omit for the local profile")
    entry.add_argument("--agent", required=True, help="Name used for this agent")
    entry.add_argument("--discovery", action="store_true", help="Read only the discovery scope of a companion")
    entry.add_argument("--project", action="append", default=None, help="Profile project allowlist; may be repeated")
    entry.add_argument("--project-id", help="Select a project within the available scope")
    entry.add_argument("--task-id", help="Inspect a task in the project scope; no claims")
    brief = sub.add_parser("brief", help="Start-of-session brief for an agent joining an adopted project")
    brief.add_argument("companion", help="Companion directory created by adopt")
    brief.add_argument("--json", action="store_true", help="Print the brief as JSON")
    brief.add_argument("--compact", action="store_true", help="Fewest tokens for an agent: one fact per line")
    helped = sub.add_parser("tool-help", help="Agent: how a tool of BuildBible works, with the owner's words; without a tool — the list")
    helped.add_argument("companion")
    helped.add_argument("tool", nargs="?", default="")
    helped.add_argument("--operation", default="", help="Every parameter and engine of one operation")
    used = sub.add_parser("tool-use", help="Agent: an action a tool opened to agents (tool-help names them); answers with JSON")
    used.add_argument("companion")
    used.add_argument("tool")
    used.add_argument("action")
    used.add_argument("--agent", required=True)
    used.add_argument("--payload", default="{}", help="JSON object with the fields of the action")
    tidy = sub.add_parser("tidy", help="Propose a conventional shape for the canonical queue (written to the companion)")
    tidy.add_argument("companion", help="Companion directory created by adopt")
    note = sub.add_parser("note", help="Record an owner change for agents: answer, note, cancel, create, requirement")
    note.add_argument("companion")
    note.add_argument("kind", choices=["answer", "note", "cancel", "create", "requirement"])
    note.add_argument("text")
    note.add_argument("--target", help="Task or question id")
    changes = sub.add_parser("changes", help="Changes an agent has not taken into account yet")
    changes.add_argument("companion")
    changes.add_argument("--agent", required=True)
    changes.add_argument("--json", action="store_true")
    changes.add_argument("--all", action="store_true", help="Show a long list whole, not only the owner's and the newest changes")
    ack = sub.add_parser("ack", help="Mark changes as applied, acknowledged or deferred by an agent")
    ack.add_argument("companion")
    ack.add_argument("events", nargs="+")
    ack.add_argument("--agent", required=True)
    ack.add_argument("--status", required=True, choices=["applied", "acknowledged", "deferred"])
    hook = sub.add_parser("hook", help="Claude Code / Codex hook (SessionStart, UserPromptSubmit, Stop); payload on stdin")
    hook.add_argument("companion", nargs="?", help="One project (hooks installed before 14.11.2026)")
    hook.add_argument("--agent", required=True)
    hook.add_argument("--projects", help="List of connected companions: the shared hook picks the project by cwd")
    hook.add_argument("--print-config", action="store_true", help="Print the hooks block for the client settings")
    take = sub.add_parser("take", help="Agent: take a task (the owner sees who works on it)")
    take.add_argument("companion")
    take.add_argument("task")
    take.add_argument("--agent", required=True)
    take.add_argument("--stage", help="Stage ID of the current route for this task")
    checkpoint = sub.add_parser("checkpoint", help="Agent: save a versioned resume point")
    checkpoint.add_argument("companion")
    checkpoint.add_argument("task")
    checkpoint.add_argument("--agent", required=True)
    checkpoint.add_argument("--claim-id", required=True)
    checkpoint.add_argument("--next-step", required=True)
    checkpoint.add_argument("--summary", required=True)
    checkpoint.add_argument("--revision", required=True)
    checkpoint.add_argument("--previous-checkpoint-id")
    release = sub.add_parser("release-task", help="Agent: release your own saved checkpoint")
    release.add_argument("companion")
    release.add_argument("task")
    release.add_argument("--agent", required=True)
    release.add_argument("--claim-id", required=True)
    release.add_argument("--checkpoint-id", required=True)
    release.add_argument("--reason", required=True)
    task_status = sub.add_parser("task-status", help="Read task evidence, ownership and checkpoint")
    task_status.add_argument("companion")
    task_status.add_argument("task")
    task_status.add_argument("--agent", required=True)
    check = sub.add_parser("check", help="Agent: run an approved check; report evidence binding if the current code state is known")
    check.add_argument("companion")
    check.add_argument("--agent", required=True)
    check.add_argument("--task", required=True)
    check.add_argument("--claim-id")
    check.add_argument("--cwd", help="Optional assertion of the approved working folder (default: folder recorded in approved check)")
    check.add_argument("--id", dest="check_id", help="Id of an owner-approved check (or give its command after --)")
    chk = sub.add_parser("checks", help="Owner: list, approve or revoke the checks agents may run")
    chk.add_argument("companion")
    chk.add_argument("--approve", metavar="ID", help="Approve a proposed check by id")
    chk.add_argument("--approve-command", action="store_true",
                     help="Approve the command given after -- (program and arguments)")
    chk.add_argument("--folder", default="", help="Folder inside the product for --approve-command")
    chk.add_argument("--revoke", metavar="ID", help="Revoke an approved check")
    scope = sub.add_parser("evidence-scope", help="Owner: explicit file evidence scope for non-Git projects")
    scope.add_argument("companion")
    scope_mode = scope.add_mutually_exclusive_group()
    scope_mode.add_argument("--file", action="append", metavar="PRODUCT_FILE", help="Approve exact product-relative files, repeat for each")
    scope_mode.add_argument("--clear", action="store_true", help="Clear the approved scope")
    scope.add_argument("--max-bytes", type=int, help="Bound the total scope bytes (default 128 MiB)")
    act = sub.add_parser("action", help="Owner: one-off actions of a project (send to the repository, deploy, build)")
    act.add_argument("verb", choices=["list", "allow", "add", "remove", "run", "dismiss", "restore"])
    act.add_argument("companion")
    act.add_argument("action_id", nargs="?",
                     help="allow, dismiss: id of a proposed action; remove: of a pinned one; run: of either "
                          "(a proposed one runs once and needs --yes); restore: of a hidden proposal")
    act.add_argument("--title", default="", help="add: how the action is called on the project's page")
    act.add_argument("--folder", default="", help="add: folder inside the product to run in")
    act.add_argument("--local", action="store_true",
                     help="add: the action changes nothing outside this computer (no confirmation before a run)")
    act.add_argument("--yes", action="store_true",
                     help="run: confirm an action that reaches outside this computer, or a single run of a proposed one")
    rt = sub.add_parser("runtime", help="Owner: what workbench operations need on this computer (a model folder, a Python with a library)")
    rt.add_argument("action", choices=["list", "set", "remove"])
    rt.add_argument("name", nargs="?", help="runtime name, e.g. speech")
    rt.add_argument("values", nargs="*", metavar="KEY=VALUE", help="set: keys to add or change; KEY= removes a key")
    pl = sub.add_parser("pipeline", help="Pipelines with the owner's gates: list, start a run, its status, "
                                         "👍/👎 on a take, one more take, stop")
    pl.add_argument("companion")
    pl.add_argument("action", choices=["list", "start", "status", "verdict", "again", "stop"])
    pl.add_argument("target", nargs="?", help="start: pipeline id; other actions: run id (p-…)")
    pl.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="start: a field of the run")
    pl.add_argument("--input", action="append", default=[], metavar="NAME=ASSET@SHA", help="start: an input of the run")
    pl.add_argument("--binding", help="start/verdict: JSON movement binding {code,stage,role,step?,output?,note?,title?}")
    pl.add_argument("--step", help="verdict, again: step id")
    pl.add_argument("--take", type=int, help="verdict: take number")
    pl.add_argument("--approve", action="store_true", help="verdict: 👍 the take goes on")
    pl.add_argument("--reject", action="store_true", help="verdict: 👎 the take stays with the comment")
    pl.add_argument("--comment", default="", help="verdict: what is wrong (an agent reads it); again: what changed")
    pl.add_argument("--again", action="store_true", help="verdict --reject: make the step once more")
    pl.add_argument("--edit", action="append", default=[], metavar="KEY=VALUE",
                    help="verdict --again, again: a field of the step to change")
    future = sub.add_parser("stubs", help="Tools and features BuildBible does not have yet: what each will do and its cards")
    future.add_argument("--place", help="only those shown at one place of the Studio (tools, project-tab, project-tools, wizard, machine)")
    future.add_argument("--json", action="store_true", help="the whole catalog entries instead of one line each")
    mt = sub.add_parser("tools", help="Everything on this computer: programs, services, runtimes, skills, agents, "
                                      "candidates and stubs in one registry (kept in the state folder)")
    mt.add_argument("--rebuild", action="store_true", help="build the registry anew before showing it (reads only)")
    mt.add_argument("--kind", default="", help="only one kind: " + ", ".join(
        ["program", "page", "service", "runtime", "operation", "agent_client", "command", "skill", "stub",
         "candidate"]))
    mt.add_argument("--status", default="", help="only one status, e.g. on_pc, responds, not_found, no_search")
    mt.add_argument("--project", default="", help="only tools used by (or fitting) this project id")
    mt.add_argument("--text", default="", help="words that must all appear in the title, description or path")
    mt.add_argument("--scripts", action="store_true", help="the separate list of scripts found in project tool folders")
    mt.add_argument("--json", action="store_true", help="the registry as JSON instead of one line each")
    sk = sub.add_parser("skills", help="Owner: copies of the agents' skills on this computer — which differ, "
                                       "the main copy, bringing the copies to it, putting kept copies back")
    sk.add_argument("verb", nargs="?", default="list", choices=["list", "main", "unify", "restore"])
    sk.add_argument("name", nargs="?", help="the skill (main, unify, restore)")
    sk.add_argument("value", nargs="?", help="main: the copy's place as the list shows it; restore: when the copies were kept")
    sk.add_argument("--diverged", action="store_true", help="list: only skills whose copies differ")
    sk.add_argument("--json", action="store_true", help="list: as JSON")
    trust = sub.add_parser("local-signin", help="Owner: sign in to the Studio from this computer without the launcher (on, off, status)")
    trust.add_argument("action", choices=["on", "off", "status"])
    gone = sub.add_parser("disconnect", help="Owner: take a project off the list (its folders stay as they are)")
    gone.add_argument("project", help="project id")
    gone.add_argument("--keep-program", action="append", default=[], metavar="ID",
                      help="a program recorded only for this project stays, shared by all projects (repeatable)")
    gone.add_argument("--apply", action="store_true", help="do it; without this only shows what would change")
    dt = sub.add_parser("duty", help="Owner: the agent on duty — queue, schedules, reminders, instructions, settings")
    dt.add_argument("companion")
    dt.add_argument("action", choices=["status", "tick", "post", "schedule", "remind", "cancel", "settings", "instructions", "wake-window"])
    dt.add_argument("text", nargs="?", help="post/schedule/remind: the text; cancel: the timer id")
    dt.add_argument("--repeat", help="schedule: daily 09:00 | weekly mon 09:00 | every 3h | every 30m")
    dt.add_argument("--at", help="remind (or the first time of a schedule): 2026-11-16T09:00 in local time")
    dt.add_argument("--enable", action="store_true")
    dt.add_argument("--disable", action="store_true")
    dt.add_argument("--worker", choices=["studio", "window"])
    dt.add_argument("--runner", help="settings: the agent the Studio starts (an id of catalog/agent_runners.json)")
    dt.add_argument("--allow-edits", choices=["yes", "no"])
    dt.add_argument("--file", help="instructions: read the text from this file (empty file clears them)")
    svc = sub.add_parser("service", help="Owner: services and programs started from BuildBible (list, add, remove, start, stop, free)")
    svc.add_argument("action", choices=["list", "catalog", "add", "bind", "unbind", "place", "remove", "start", "stop", "free"])
    svc.add_argument("service_id", nargs="?")
    svc.add_argument("--title")
    svc.add_argument("--from-catalog", metavar="PROGRAM",
                     help="add: take the program from BuildBible's catalog (see `service catalog`); only its "
                          "place on this computer and the projects are stored here")
    svc.add_argument("--path", help="add --from-catalog: the program's file, when BuildBible cannot find it itself")
    svc.add_argument("--arg", action="append", help="add --from-catalog: one more argument for the program (repeatable)")
    svc.add_argument("--kind", choices=["service", "program"], default="service",
                     help="service: answers a loopback health URL; program: an application or script without one")
    svc.add_argument("--project", action="append",
                     help="add: project id whose page shows the entry (repeatable; none = every project). "
                          "list/start/stop: the project it is asked for")
    svc.add_argument("--health-url", help="Loopback URL that answers 2xx while the program is up")
    svc.add_argument("--open-url", help="Loopback URL the Studio opens for a running service")
    svc.add_argument("--cwd", help="Absolute folder to start the program in ({product} = the project's product folder)")
    svc.add_argument("--free-url", help="Loopback URL (POST) that makes the program release video memory")
    svc.add_argument("--free-body", default="{}", help="JSON body of that request")
    svc.add_argument("--heavy", action="store_true",
                     help="add --kind service: it takes a lot of the computer, so on a busy one its start is refused (programs always are)")
    svc.add_argument("--page", help="place: the page of the entry, when the tool is one of its pages")
    svc.add_argument("--group", help="place: what the tool is for in the menu of a project (characters, models, textures, effects, sound, media, world)")
    svc.add_argument("--icon", help="place: its icon, a name from the Studio's set (web/icons.js)")
    svc.add_argument("--about", help="place: one line for the card of the tool")
    svc.add_argument("--instead", action="append", help="place: a tool of BuildBible that leaves the menu while this one is there (repeatable; '' for none)")
    svc.add_argument("--tool", choices=["yes", "no"], help="place: whether it is a tool of the owner")
    svc.add_argument("--anyway", action="store_true", help="start: even though the computer is busy (only when the owner has said so)")
    rep = sub.add_parser("report", help="Agent: hand in a result; the verdict comes from the evidence")
    rep.add_argument("companion")
    rep.add_argument("--agent", required=True)
    rep.add_argument("--task", required=True)
    rep.add_argument("--claim-id")
    rep.add_argument("--summary", required=True, help="What the owner now has or can do, plain words")
    rep.add_argument("--show", action="append", nargs="+", default=[], metavar="FILE",
                     help="What the owner decides by: WAS NOW [NOTE], or just NOW for a new thing; pictures, films, sounds, models of the product; a file of the companion as companion:PATH; repeatable")
    rep.add_argument("--changed", help="What is different, a sentence or two")
    rep.add_argument("--checked", help="How you made sure")
    rep.add_argument("--left", help="What is not done")
    rep.add_argument("--link", help="Pull request or other link to the result")
    rep.add_argument("--file", action="append", default=[], help="Result file relative to the product; repeat for several")
    rep.add_argument("--companion-file", action="append", default=[], help="Result file relative to the companion")
    rep.add_argument("--cwd")
    rep.add_argument("--stage", help="Stage ID of the current route for this task")
    sub.add_parser("call", add_help=False, help="Agent: every action of the MCP server from the command line, with the same rights; "
                                                "without an action — the list (agent_call.py)")
    mcp = sub.add_parser("mcp", help="Serve this project to one agent over MCP (stdio): brief, changes, task flow")
    mcp.add_argument("companion")
    mcp.add_argument("--agent", required=True)
    mcp.add_argument("--discovery", action="store_true", help="Expose only capability discovery and Jobs tools")
    profile_mcp = sub.add_parser("mcp-profile", help="Serve registered projects in the local BuildBible profile over MCP (stdio)")
    profile_mcp.add_argument("--agent", required=True)
    profile_mcp.add_argument("--project", action="append", default=None,
                             help="Limit this connection to a registered companion project id; may be repeated")
    connect = sub.add_parser("connect-agent", help="Install skills, MCP server and hooks for an agent client")
    connect.add_argument("companion")
    connect.add_argument("--client", default="claude",
                         help="claude, codex, or a program of catalog/agent_clients.json that keeps MCP servers in its settings")
    connect.add_argument("--agent", default=None, help="Name the agent is known by (default: the client's)")
    connect.add_argument("--remove", action="store_true", help="Take the project's MCP server back out (MCP-only programs)")
    connect.add_argument("--apply", action="store_true", help="Make the changes (default: only show them)")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["call"]:  # it reads its own words: name=value in any order with the options
        from .onboarding.agent_call import main as call
        return call(argv[1:])
    command_after_dashes: list = []
    if (argv[:1] in (["check"], ["checks"]) or argv[:2] in (["service", "add"], ["action", "add"])) and "--" in argv:  # the checked command keeps its own flags
        split = argv.index("--")
        argv, command_after_dashes = argv[:split], argv[split + 1:]
    args = parser.parse_args(argv)
    args.cmd = command_after_dashes
    if args.command == "guide":
        from .onboarding.tool_guides import installed_guide
        try:
            print(installed_guide(args.tool))
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    if args.command == "tool-check":
        from .onboarding import tool_check
        told = tool_check.check(Path(args.folder))
        print(json.dumps(told, ensure_ascii=False, indent=2) if args.json else tool_check.text(told, args.memo))
        return 1 if told["problems"] else 0
    if args.command == "sharing":
        from .onboarding import reporting
        if args.state:
            reporting.set_offer(args.state == "on")
        print("Агент может один раз спросить, не поделиться ли удачной вещью." if reporting.may_offer() else "Агенты не спрашивают, не поделиться ли: человек это выключил.")
        return 0
    if args.command == "in-work":
        from .onboarding import in_work
        from .storage.db import get_default_db_path
        told = in_work.listing(get_default_db_path().parent, asked=True)
        print(json.dumps(told, ensure_ascii=False, indent=2) if args.json else in_work.text(told))
        return 0 if told["how"] == "ok" else 1
    if args.command == "issue-draft":
        from .onboarding import reporting
        from .storage.db import get_default_db_path
        try:
            return reporting.main(args.kind, args.file, args.title, get_default_db_path().parent, args.json, args.body)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.command == "agent-entry":
        import os
        from .onboarding.agent_entry import profile_entry, project_entry, render
        try:
            if args.companion:
                if args.project:
                    raise ValueError("--project is only for a profile without a companion")
                discovery = args.discovery or os.environ.get("BUILDBIBLE_MCP_PROFILE") == "discovery"
                data = project_entry(Path(args.companion), args.agent, discovery_only=discovery,
                                     project_id=args.project_id, task_id=args.task_id)
            else:
                if args.discovery:
                    raise ValueError("--discovery needs a companion")
                from .onboarding.profile_mcp import ProfileWorkbench
                projects = json.loads(ProfileWorkbench(args.agent, args.project).list_projects())["projects"]
                data = profile_entry(args.agent, projects, project_id=args.project_id, task_id=args.task_id)
            print(render(data))
        except (ValueError, FileNotFoundError) as exc:
            parser.error(str(exc))
        return 0
    if args.command == "connect-agent":
        from .onboarding import agent_setup as setup
        try:
            planned = setup.plan(Path(args.companion), args.agent or args.client, args.client, remove=args.remove)
        except ValueError as exc:
            parser.error(str(exc))
        rows = setup.apply(planned) if args.apply else setup.describe(planned)
        print(json.dumps({"rows": rows, "notes": planned["notes"]}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "mcp":
        from .onboarding.mcp_server import serve
        try:
            serve(Path(args.companion), args.agent, discovery_only=args.discovery)
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    if args.command == "mcp-profile":
        from .onboarding.profile_mcp import serve
        try:
            serve(args.agent, project_ids=args.project)
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    try:
        if args.command == "feedback":
            import os
            from .onboarding.feedback import FeedbackStore
            from .onboarding import changes
            if os.environ.get("BUILDBIBLE_MCP_PROFILE") == "discovery":
                raise ValueError("Discovery scope has no access to project feedback")
            changes.check_agent(args.agent)
            store=FeedbackStore.project(Path(args.companion),"agent:"+args.agent)
            if args.feedback_action=="add":
                params={k:getattr(args,k) for k in ("category","title","actual","expected","component_id") if getattr(args,k) is not None}
                if args.payload is not None and params:
                    raise ValueError("Use JSON payload or simple fields, not both")
                result=store.report(args.key,json.loads(args.payload) if args.payload is not None else params)
            elif args.feedback_action=="list":
                result=store.list(status=args.status,category=args.category,query=args.query,limit=args.limit,offset=args.offset,version=args.version,actor=args.actor,component=args.component,confidence=args.confidence,since=args.since,until=args.until)
            elif args.feedback_action=="recurrences":
                result=store.recurrences(min_observations=args.min_observations,limit=args.limit,offset=args.offset)
            elif args.feedback_action=="show":
                result=store.get(args.issue_id,observation_offset=args.observation_offset,history_offset=args.history_offset,clarification_offset=args.clarification_offset,proposal_offset=args.proposal_offset,proposal_id=args.proposal_id)
            elif args.feedback_action=="propose":
                result=store.propose(args.issue_id,args.key,json.loads(args.payload))
            elif args.feedback_action=="take-batch":
                result=store.take_batch(args.key,args.limit,args.lease_seconds)
            elif args.feedback_action=="batch-status":
                result=store.batch_status()
            elif args.feedback_action=="release-batch":
                result=store.release_batch(args.key,args.token)
            else:
                result=store.clarify(args.observation_id,args.key,args.text)
            print(json.dumps(result,ensure_ascii=False))
            return 0
        if args.command == "checks":
            return _checks_command(args)
        if args.command == "evidence-scope":
            from .onboarding import evidence_scope
            companion = Path(args.companion)
            if args.file:
                evidence_scope.configure(companion, args.file, args.max_bytes)
            elif args.clear:
                evidence_scope.clear(companion)
            print(json.dumps(evidence_scope.describe(companion), ensure_ascii=False))
            return 0
        if args.command == "service":
            return _service_command(args)
        if args.command == "action":
            return _action_command(args)
        if args.command in ("take", "check", "report", "checkpoint", "task-status", "release-task"):
            return _work_command(args, parser)
        if args.command == "hook":
            return _hook_command(args)
        if args.command in ("note", "changes", "ack"):
            return _changes_command(args)
        if args.command == "duty":
            return _duty_command(args)
        if args.command == "pipeline":
            return _pipeline_command(args, parser)
    except ValueError as exc:  # invalid ids, kinds or statuses: a usage error, not a traceback
        parser.error(str(exc))
    if args.command == "runtime":
        from .onboarding import services
        from .onboarding.machine_lock import state_dir as owner_state
        try:
            if args.action == "list":
                print(json.dumps(services.runtimes(owner_state()), ensure_ascii=False, indent=2))
                return 0
            if not args.name:
                parser.error("runtime set/remove needs a name")
            if args.action == "remove":
                print("removed" if services.remove_runtime(owner_state(), args.name) else "no such runtime")
                return 0
            values = {}
            for item in args.values:
                key, sep, value = item.partition("=")
                if not sep:
                    parser.error(f"expected KEY=VALUE, got {item!r}")
                values[key] = None if value == "" else int(value) if value.lstrip("-").isdigit() else value
            if not values:
                parser.error("runtime set needs at least one KEY=VALUE")
            print(json.dumps(services.set_runtime(owner_state(), args.name, values), ensure_ascii=False, indent=2))
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    if args.command == "stubs":
        from .onboarding import stubs
        try:
            found = stubs.listing(args.place)
        except ValueError as exc:
            parser.error(str(exc))
        if args.json:
            print(json.dumps(found, ensure_ascii=False, indent=2))
        else:
            for stub in found["stubs"]:
                print(f"{stub['id']}	{stub['group']}	{stub['title']}	{', '.join(stub['cards'])}")
        return 0
    if args.command == "tools":
        from .onboarding import machine_tools
        from .storage.db import get_default_db_path
        db_path = get_default_db_path()
        state = db_path.parent
        try:
            if args.rebuild or machine_tools.load(state) is None:
                machine_tools.rebuild(state, machine_tools.connected_projects(db_path) if db_path.is_file() else [])
            found = machine_tools.query(state, kind=args.kind, status=args.status, project=args.project,
                                        text=args.text, scripts=args.scripts)
        except ValueError as exc:
            parser.error(str(exc))
        if args.json:
            print(json.dumps(found, ensure_ascii=False, indent=2))
            return 0
        for row in found["tools"]:
            print(f"{found['kinds'][row['kind']]}\t{found['statuses'][row['status']]}\t{row['title']}"
                  f"\t{', '.join(row.get('projects', []))}\t{row.get('where', '')}")
        summary = found["summary"]
        print(f"\nПоказано {found['shown']} из {summary['total']} (на компьютере {summary['present']}); "
              f"скриптов в проектах: {found['scripts']['total']}. Собрано {found['built_at'][:16]}. "
              f"Реестр: {machine_tools.registry_path(state)}")
        return 0
    if args.command == "skills":
        from .onboarding import skill_base
        from .onboarding.machine_lock import state_dir as owner_state
        state = owner_state()
        try:
            if args.verb == "list":
                found = skill_base.listing(state, name=args.name)
                if args.diverged:
                    found["skills"] = [s for s in found["skills"] if s["diverged"]]
                if args.json:
                    print(json.dumps(found, ensure_ascii=False, indent=2))
                    return 0
                for s in found["skills"]:
                    mark = "расходятся" if s["diverged"] else ("одинаковые" if len(s["copies"]) > 1 else "одна копия")
                    print(f"{s['name']}\t{len(s['copies'])}\t{mark}\tглавная: {s['main']}")
                    if args.name or args.diverged:
                        for c in s["copies"]:
                            state_text = (f"ссылка на {c['same_as']}" if c.get("same_as") else
                                          "главная" if c.get("main") else "как главная" if c.get("same") else "отличается")
                            print(f"    {c['where']}\t{c.get('changed_at', '')}\t{state_text}")
                        for b in s["backups"]:
                            print(f"    сохранено {b['stamp']}: {', '.join(b['copies'])}")
                print(f"\nНавыков {found['total']}, в нескольких местах {found['several']}, копии расходятся у {found['diverged']}.")
                return 0
            if not args.name:
                parser.error("назовите навык")
            if args.verb == "main":
                if not args.value:
                    parser.error("назовите копию, как её показывает buildbible skills list <навык>")
                view = skill_base.choose(state, args.name, args.value)
            elif args.verb == "unify":
                view = skill_base.unify(state, args.name, args.value)
            else:
                if not args.value:
                    parser.error("назовите время сохранения, как его показывает buildbible skills list <навык>")
                view = skill_base.restore(state, args.name, args.value)
        except ValueError as exc:
            parser.error(str(exc))
        print(f"{view['name']}: главная {view['main']}; копии {'расходятся' if view['diverged'] else 'одинаковые'}")
        return 0
    if args.command == "local-signin":
        from .core.auth import LocalSessionManager
        from .onboarding.machine_lock import state_dir as owner_state
        manager = LocalSessionManager(state_dir=owner_state())
        try:
            if args.action != "status":
                manager.set_local_signin(args.action == "on")
        except ValueError as exc:
            parser.error(str(exc))
        print("Вход без ярлыка на этом компьютере: " + ("включён — любая программа на этом компьютере может войти как владелец"
                                                         if manager.local_signin_enabled() else "выключен — вход только ярлыком запуска"))
        return 0
    if args.command == "disconnect":
        from .onboarding import disconnect
        try:
            if args.apply:
                print(disconnect.describe(disconnect.disconnect_project(args.project, args.keep_program)))
            else:
                print(json.dumps(disconnect.plan(args.project), ensure_ascii=False, indent=2))
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    if args.command == "relink":
        from .onboarding.relink import relink
        try:
            result = relink(args.project, args.folder, confirm_no_git=args.confirm_no_git)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "open":
        from .onboarding import reopen
        try:
            result = reopen.look(args.folder) if args.list else reopen.open_ready(args.folder, args.product, same=args.same)
        except reopen.NeedsWord as exc:
            parser.error(f"{exc}\n\nДа — повторите с --same")
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "tidy":
        from .onboarding.tidy import tidy_companion
        print(json.dumps(tidy_companion(Path(args.companion)), ensure_ascii=False, indent=2))
        return 0
    if args.command == "brief":
        from .onboarding.brief import build_brief, render_brief, render_compact
        data = build_brief(args.companion)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(render_compact(data) if args.compact else render_brief(data))
        return 0
    if args.command in ("tool-help", "tool-use"):
        return _tool_memo(args, parser)
    if args.command == "init":
        return _init(args)
    if args.command == "adopt":
        return _adopt(args, parser)

    project = Path(args.path).resolve()
    report = observe_project(project)
    if args.stdout == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.stdout == "md":
        print(render_markdown(report))
    else:
        out = Path(args.out).resolve() if args.out else _default_out(project)
        if out == project or project in out.parents:
            parser.error("--out must be outside the observed project: the project stays clean")
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "report.md").write_text(render_markdown(report), encoding="utf-8")
        print(f"Report: {out / 'report.md'}")
    return 0 if report["read_only"]["unchanged"] else 2


def _work_command(args, parser) -> int:
    from .onboarding import work
    from .onboarding.changes import read_events
    companion = Path(args.companion)
    if args.command == "take":
        from .onboarding.answers import taken_words
        event = work.take(companion, args.agent, args.task, stage=args.stage)
        print(taken_words(companion, args.task, args.agent, event["id"]))
        return 0
    if args.command == "checkpoint":
        from .onboarding.claims import save_checkpoint
        event = save_checkpoint(companion, f"agent:{args.agent}", args.task, args.claim_id,
                                args.next_step, args.summary, args.revision, args.previous_checkpoint_id)
        print(json.dumps(event, ensure_ascii=False))
        return 0
    if args.command == "release-task":
        from .onboarding.claims import transition_claim
        event = transition_claim(companion, f"agent:{args.agent}", args.task, args.claim_id,
                                 args.checkpoint_id, reason=args.reason)
        print(json.dumps(event, ensure_ascii=False))
        return 0
    if args.command == "task-status":
        from .onboarding import changes
        changes.check_agent(args.agent)
        print(json.dumps(work.read_task_status(companion, args.task), ensure_ascii=False))
        return 0
    if args.command == "check":
        if not args.cmd and not args.check_id:
            parser.error("check needs --id or an approved command after --")
        record = work.run_check(companion, args.agent, args.task, args.check_id or args.cmd, args.cwd, claim_id=args.claim_id)
        print(record["stdout_tail"][-2000:], end="")
        print(f"\nBuildBible: {'пройдено' if record['exit'] == 0 else 'не пройдено'} (код {record['exit']}), "
              f"доказательство {record['id']}")
        print(work.describe_execution_binding(record))
        return 0 if record["exit"] == 0 else 1
    files = [{"path": path} for path in args.file]
    files.extend({"root": "companion", "path": path} for path in args.companion_file)
    if any(len(show) > 3 for show in args.show):
        parser.error("--show takes WAS NOW [NOTE], or just NOW")

    def shown(path):  # a copy of the last answer lies in the companion
        return {"root": "companion", "path": path.removeprefix("companion:")} if path.startswith("companion:") else path

    shows = [{"now": shown(show[0])} if len(show) == 1 else {"was": shown(show[0]), "now": shown(show[1]), **({"note": show[2]} if len(show) == 3 else {})}
             for show in args.show]
    work.report(companion, args.agent, args.task, args.summary, args.link, args.cwd, files=files, stage=args.stage, claim_id=args.claim_id,
                shows=shows or None, changed=args.changed, checked=args.checked, left=args.left)
    own = [e for e in read_events(companion) if e.get("target") == args.task]
    from .onboarding import answers
    print(f"{args.task}: {work.work_state(own)[args.task]['verdict_text']}{answers.advice(shows, files, args.link)}")
    return 0


def _service_command(args) -> int:
    """Owner: the registry of services (``<state dir>/workbench/backends.json``, key ``services``).
    ``service add ID --title T --health-url U [--cwd D] [--free-url U] -- <launcher> <args…>``."""
    from .onboarding import services
    from .onboarding.machine_lock import state_dir
    directory = state_dir()
    project = args.project[0] if args.project else None
    if args.action == "list":
        for row in services.list_services(directory, project):
            how = "запущена нами" if row["started_by_us"] else ("уже была запущена" if row["attached"] else "")
            where = "проекты: " + ", ".join(row["projects"]) if row["projects"] else "все проекты"
            absent = f"НЕТ НА ДИСКЕ: {row['missing']}" if row["missing"] else ""
            origin = f"из каталога: {row['catalog']}" if row["catalog"] else ""
            print("  ".join(part for part in (row["id"], row["title"], f"[{row['kind']}, {row['state']}]", how,
                                              f"({where})", origin, absent) if part))
        return 0
    if args.action == "catalog":
        for row in services.catalog_overview(directory, project):
            where = (f"есть: {row['found']}" if row["found"] else
                     "не найдена на этом компьютере" if row["searchable"] else "путь указывает владелец (--path)")
            mine = f"записана как {', '.join(row['registered'])}" if row["registered"] else "не записана"
            print(f"{row['id']}  {row['title']}  [{row['kind']}]  {where}  ({mine})\n    {row['gives']}")
        return 0
    if not args.service_id:
        raise ValueError("Укажите id службы")
    if args.action == "add" and args.from_catalog:
        for one in args.project or [None]:
            services.add_from_catalog(directory, args.service_id, args.from_catalog, one, args.path, args.arg, args.title)
        row = services.status(directory, args.service_id, project)
        print(f"{args.service_id}: «{row['title']}» из каталога записана в {services.registry_path(directory)}")
        return 0
    if args.action == "bind":
        if not project:
            raise ValueError("Укажите проект: --project <id>")
        for one in args.project:
            done = services.bind(directory, args.service_id, one)
        print(f"«{done['title']}» показана у проектов: {', '.join(done['projects'])}")
        return 0
    if args.action == "place":
        done = services.place(directory, args.service_id, args.page, group=args.group, icon=args.icon, about=args.about,
                              instead=None if args.instead is None else [i for i in args.instead if i],
                              tool=None if args.tool is None else args.tool == "yes")
        print(f"«{done.pop('title')}»: " + json.dumps(done, ensure_ascii=False))
        return 0
    if args.action == "unbind":
        if not project:
            raise ValueError("Укажите проект: --project <id>")
        done = services.unbind(directory, args.service_id, project)
        print(f"«{done['title']}» убрана из проекта {project}" + (" и из реестра: проектов у неё не осталось" if done["removed"] else ""))
        return 0
    if args.action == "add":
        raw = {"kind": args.kind, "title": args.title or args.service_id}
        if args.kind == "service":
            raw["health_url"] = args.health_url
        if args.open_url:
            raw["open_url"] = args.open_url
        if args.project:
            raw["projects"] = args.project
        if args.cmd:
            raw["start"] = {"argv": args.cmd, **({"cwd": args.cwd} if args.cwd else {})}
        if args.free_url:
            raw["free"] = {"url": args.free_url, "body": json.loads(args.free_body)}
        if args.heavy:
            raw["heavy"] = {}
        services.add(directory, args.service_id, raw)
        print(f"{args.service_id}: записана в {services.registry_path(directory)}")
        return 0
    if args.action == "remove":
        print("удалена" if services.remove(directory, args.service_id) else "такой службы нет")
        return 0
    if args.action == "free":
        done = services.free(directory, args.service_id)
    elif args.action == "stop":
        done = services.stop(directory, args.service_id, project)
    else:
        done = services.start(directory, args.service_id, project, _product_of(project) if project else None, anyway=args.anyway)
    print(json.dumps(done, ensure_ascii=False))
    return 0


def _product_of(project_id: str) -> Path:
    """The product folder of a connected project, from the owner's registry of projects."""
    from .onboarding.changes import source_path
    from .services.project_service import ProjectService
    from .storage.db import DatabaseManager
    from .storage.project_store import ProjectStore
    try:
        project = ProjectService(ProjectStore(DatabaseManager())).get_project(project_id)
    except Exception as exc:
        raise ValueError(f"Проект не найден: {project_id}") from exc
    return source_path(Path(project.root_path), "product")


def _action_command(args) -> int:
    """Owner: ``action list|allow|add|remove|run <companion> …``; ``add … -- <program> <arguments>``."""
    from .onboarding import actions
    companion = Path(args.companion)
    if args.verb == "add":
        if not args.cmd:
            raise ValueError("Команда действия пишется после -- : программа и её аргументы")
        made = actions.approve(companion, argv=args.cmd, title=args.title, cwd=args.folder, outward=not args.local)
        print(f"разрешено {made['id']}  {made['title']}")
        return 0
    if args.verb != "list" and not args.action_id:
        raise ValueError("Укажите id действия (см. action list)")
    if args.verb == "allow":
        made = actions.approve(companion, args.action_id)
        print(f"разрешено {made['id']}  {made['title']}")
        return 0
    if args.verb == "remove":
        actions.revoke(companion, args.action_id)
        print(f"убрано {args.action_id}")
        return 0
    if args.verb == "dismiss":
        actions.dismiss(companion, args.action_id)
        print(f"скрыто {args.action_id}")
        return 0
    if args.verb == "restore":
        actions.restore(companion, args.action_id)
        print(f"снова предлагается {args.action_id}")
        return 0
    if args.verb == "run":
        done = actions.start(companion, args.action_id, confirm=args.yes, wait=True)
        print(done["output"], end="" if done["output"].endswith("\n") else "\n")
        words = {"done": "выполнено", "failed": "не удалось", "cancelled": "остановлено", "interrupted": "прервано"}
        print(f"BuildBible: {done['title']} — {words.get(done['state'], done['state'])}"
              + (f" (код {done['exit']})" if done.get("exit") is not None else ""))
        return 0 if done["state"] == "done" else 1
    listing = actions.listing(companion)
    for a in listing["approved"]:
        last = a.get("last")
        seen = f"последний запуск: {last['state']} {last['started_at'][:16].replace('T', ' ')}" if last else "ещё не запускалось"
        print(f"разрешено  {a['id']}  {a['title']}  [{' '.join(a['argv'])}]" + ("  наружу" if a.get("outward") else "") + f"  ({seen})")
    for a in listing["proposed"]:
        print(f"предложено {a['id']}  {a['title']}  [{' '.join(a['argv'])}]  по: {a['source']}")
    for a in listing["dismissed"]:
        print(f"скрыто     {a['id']}  {a['title']}  [{' '.join(a['argv'])}]")
    for s in listing["skipped"]:
        print(f"не предложено  {s['path']}: {s['why']}")
    return 0


def _checks_command(args) -> int:
    from .onboarding import checks
    companion = Path(args.companion)
    if args.approve:
        checks.approve(companion, args.approve)
    elif args.approve_command:
        checks.approve(companion, argv=args.cmd, cwd=args.folder)
    elif args.revoke:
        checks.revoke(companion, args.revoke)
    listing = checks.listing(companion)
    for c in listing["approved"]:
        print(f"одобрено  {c['id']} {' '.join(c['argv'])}" + (f" (в {c['cwd']})" if c.get("cwd") else ""))
    approved_ids = {c["id"] for c in listing["approved"]}
    for c in listing["proposed"]:
        if c["id"] not in approved_ids:
            print(f"предложено {c['id']} {' '.join(c['argv'])}  [{c['source']}]")
    return 0


def _changes_command(args) -> int:
    from .onboarding import changes as ch
    companion = Path(args.companion)
    if args.command == "note":
        from .onboarding import duty
        event = ch.record_owner_event(companion, args.kind, args.target, args.text)
        woke = duty.wake_on_owner_event(companion, event)
        print(json.dumps({**event, "duty_event": woke["id"] if woke else None,
                          "duty_note": duty.wake_note(companion) if woke else None}, ensure_ascii=False))
    elif args.command == "changes":
        ch.detect_queue_changes(companion)
        events = ch.pending(companion, args.agent)
        notice = "\n".join(n for n in (ch.pending_source_notice(companion), ch.pending_identity_notice(companion, events)) if n)
        if notice and args.json:
            print(notice, file=sys.stderr)  # keep the existing JSON array contract
        print(json.dumps(events, ensure_ascii=False, indent=2) if args.json
              else (notice + "\n\n" if notice else "") + ch.render_changes(events, args.agent, ch.journal_errors(companion), args.all, companion))
    else:
        ch.ack(companion, args.agent, args.events, args.status)
        print(f"{len(args.events)}: {args.status}")
    return 0


def _hook_command(args) -> int:
    """``hook --agent A --projects FILE``: the shared hook, the project is found by the payload's cwd.
    ``hook COMPANION --agent A``: one project, the form installed before 14.11.2026."""
    from .onboarding import changes as ch
    if args.print_config:
        from .onboarding import agent_setup as setup
        projects = Path(args.projects) if args.projects else setup.projects_file("claude")
        print(json.dumps(ch.hook_config(projects, args.agent, sys.executable), ensure_ascii=False, indent=2))
        return 0
    if not args.projects and not args.companion:
        raise ValueError("hook: укажите --projects (общий hook) или папку спутника")
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    try:
        out = (ch.hook_dispatch(Path(args.projects), args.agent, payload) if args.projects
               else ch.hook(Path(args.companion), args.agent, payload))
    except Exception:  # a hook must never break the agent's session
        out = {}
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


def _init(args) -> int:
    from .storage.db import get_default_db_path
    state = get_default_db_path().parent
    state.mkdir(parents=True, exist_ok=True)
    env = inspect_environment(state)
    profile = state / "environment.json"
    old = json.loads(profile.read_text(encoding="utf-8")) if profile.exists() else None
    profile.write_text(json.dumps(env, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(env, ensure_ascii=False, indent=2))
        return 0
    print(render_environment(env, diff_environment(old, env) if old else None))
    print(f"\nПрофиль: {profile}")
    print("Дальше: подключить проект — buildbible adopt <путь> --companion <каталог рядом>;"
          " перед этим посмотреть его — buildbible observe <путь>.")
    if not env["agent_clients"]:
        print("Клиенты агентов не найдены: поручения агентам будут ждать в Библии.")
    return 0


def _adopt(args, parser) -> int:
    from .onboarding.adopt import AdoptError, adopt_project
    try:
        result = adopt_project(args.path, args.companion, project_id=args.id, name=args.name,
                               private_paths=args.private)
    except ValueError as exc:  # AdoptError is one; so is a Git that did not answer
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["product_unchanged"] else 2


if __name__ == "__main__":
    sys.exit(main())
