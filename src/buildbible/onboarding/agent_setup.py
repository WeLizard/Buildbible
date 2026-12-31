"""Connect an agent client to a project on BuildBible: skills, MCP server, hooks.

One action for the owner (a button in the Studio), nothing written into the
product repository:

* Claude Code: skills in ``~/.claude/skills/``; the MCP server added with
  ``claude mcp add-json`` in local scope (stored in ``~/.claude.json`` under the
  product's path, active only in that project); hooks merged into
  ``~/.claude/settings.json``.
* Codex: the MCP server in ``$CODEX_HOME/config.toml`` (``~/.codex`` when unset); skills in
  ``~/.agents/skills/``; hooks in ``$CODEX_HOME/hooks.json``. Checked against the Codex source
  (openai/codex ``ext/skills/src/host_roots.rs`` and ``hooks/src/engine/discovery.rs``, 15.10.2026):
  ``$CODEX_HOME/skills`` is still read but deprecated, so a copy already there is updated in place
  instead of making a duplicate; Codex runs a new hook only after the user trusts it in ``/hooks``.

Hooks are ONE command per client and agent, however many projects are connected: the command
reads the list of connected companions kept next to the client's settings
(``buildbible-hooks.json``) and reports only for the project whose folder holds the session's
working folder. Connecting a project adds it to that list. Hooks written before 14.11.2026 (one
command per project, also after every tool call) are replaced on the next connection and their
projects carried into the list.

Other agent programs (``catalog/agent_clients.json``, entries with ``mcp``) keep their MCP servers in
a settings file of their own. For them the connection is one thing: the project's MCP server written
into that file. No skills and no hooks are installed — the server's own instructions tell the agent
how to work. Such a file is the program's and is shared by all its windows, so the plan says so; a
connection made this way can also be taken back (``plan(..., remove=True)``).

``plan`` lists every change first; ``apply`` performs it and backs up any settings
file it modifies. Skill sources live in the BuildBible repository under ``skills/``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from . import agent_clients
from .proctree import Tree
from .changes import (HOOK_PROJECTS_SCHEMA, _check_name, _read_json, connected_companions, hook_config,
                      source_path)

CLIENTS = ("claude", "codex")
PROJECT_SCOPED = ("claude",)  # keeps a server for one project's folder; the others have it in every project
KEEP_BACKUPS = 2  # besides the first one, made before BuildBible touched the file
REPO = Path(__file__).resolve().parents[3]
SKILLS_DIR = REPO / "skills"
# Clients start servers and hooks without the launcher's PYTHONPATH: call the CLI through
# an entry script with an absolute path (falls back to the module when not in a checkout).
ENTRY = REPO / "tools" / "buildbible_entry.py"


def cli_argv(python: str) -> List[str]:
    return [python, str(ENTRY)] if ENTRY.is_file() else [python, "-m", "buildbible.cli"]
# The shared hook, and the per-project form written before 14.11.2026 (still answered by the CLI).
SHARED_HOOK = re.compile(r'^"([^"]+)" (?:"([^"]+)"|-m buildbible\.cli) hook --agent ([\w.-]+) --projects "([^"]+)"$')
LEGACY_HOOK = re.compile(r'^"([^"]+)" (?:"([^"]+)"|-m buildbible\.cli) hook "([^"]+)" --agent ([\w.-]+)$')
HOOKS_WHAT = "hooks SessionStart, UserPromptSubmit и Stop"
HOOK_LIST_WHAT = "hooks: список подключённых проектов"
GENERATED = "<!-- Установлено BuildBible из {source}. Правьте источник, а не эту копию. -->\n"


def agent_home_override() -> Optional[Path]:
    """Fake home for tests and sandboxes: ``BUILDBIBLE_AGENT_HOME`` (same variable as the tools inventory)."""
    value = os.environ.get("BUILDBIBLE_AGENT_HOME")
    return Path(value) if value else None


def find_client(name: str) -> Optional[str]:
    """Client executable; ``BUILDBIBLE_CLIENT_BIN_DIR`` (when set) is the only place searched."""
    bin_dir = os.environ.get("BUILDBIBLE_CLIENT_BIN_DIR")
    return shutil.which(name, path=bin_dir) if bin_dir else shutil.which(name)


def skill_sources(discovery_only: Optional[bool] = None) -> List[Path]:
    if discovery_only is None:
        discovery_only = os.environ.get("BUILDBIBLE_MCP_PROFILE") == "discovery"
    return sorted(p for p in SKILLS_DIR.glob("buildbible-*/SKILL.md")
                  if p.is_file() and (p.parent.name == "buildbible-discovery") == discovery_only)


def _skill_copy(source: Path) -> str:
    text = source.read_text(encoding="utf-8")
    marker = GENERATED.format(source=f"skills/{source.parent.name}/SKILL.md")
    if text.startswith("---"):
        end = text.index("\n---", 3) + len("\n---\n")  # keep the front matter first
        return text[:end] + marker + text[end:]
    return marker + text


def _server_name(project_id: str) -> str:
    return f"buildbible-{project_id}"


def _mcp_command(companion: Path, agent: str, python: str) -> Dict[str, Any]:
    argv = cli_argv(python)
    args = argv[1:] + ["mcp", str(companion), "--agent", agent]
    if os.environ.get("BUILDBIBLE_MCP_PROFILE") == "discovery":
        args.append("--discovery")
    return {"command": argv[0], "args": args}


def _same_path(left: str, right: str) -> bool:
    return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))


def projects_file(client: str, home: Optional[Path] = None) -> Path:
    """Where the shared hook of a client reads its list of connected companions."""
    home, codex_home, _ = client_homes(home)
    return (home / ".claude" if client == "claude" else codex_home) / "buildbible-hooks.json"


def hook_companions(command: str) -> Optional[List[str]]:
    """Companions a BuildBible hook command reports for: the listed ones for the shared hook, the one
    in the command for the older per-project form. None when the command is not BuildBible's hook."""
    text = command.strip()
    legacy = LEGACY_HOOK.match(text)
    if legacy:
        return [legacy.group(3)]
    shared = SHARED_HOOK.match(text)
    return connected_companions(Path(shared.group(4)), shared.group(3)) if shared else None


def our_hooks(settings: Any):
    """Every BuildBible hook command in a settings object: (match, is_shared)."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    for groups in hooks.values() if isinstance(hooks, dict) else []:
        for group in groups if isinstance(groups, list) else []:
            rows = group.get("hooks") if isinstance(group, dict) else None
            for hook in rows if isinstance(rows, list) else []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if not isinstance(command, str):
                    continue
                for pattern, shared in ((SHARED_HOOK, True), (LEGACY_HOOK, False)):
                    match = pattern.match(command.strip())
                    if match:
                        yield match, shared


def _merged_hooks(settings: Dict[str, Any], hooks: Dict[str, Any], agent: str) -> Dict[str, Any]:
    """Put our hook groups into the user's settings without touching anything else or duplicating.
    Our own earlier commands for the same agent (per-project ones, or the shared one from another
    BuildBible folder) are taken out: the shared hook replaces them."""
    merged = json.loads(json.dumps(settings))
    target = merged.setdefault("hooks", {})
    wanted = {h["command"] for groups in hooks["hooks"].values() for g in groups for h in g["hooks"]}

    def superseded(hook: Any) -> bool:
        command = hook.get("command") if isinstance(hook, dict) else None
        if not isinstance(command, str) or command in wanted:
            return False
        legacy, shared = LEGACY_HOOK.match(command.strip()), SHARED_HOOK.match(command.strip())
        return bool((legacy and legacy.group(4) == agent) or (shared and shared.group(3) == agent))

    for event in list(target):
        groups = target[event]
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept_groups.append(group)
                continue
            kept = [h for h in group["hooks"] if not superseded(h)]
            if len(kept) == len(group["hooks"]):
                kept_groups.append(group)
            elif kept:
                kept_groups.append({**group, "hooks": kept})
        if kept_groups != groups:
            if kept_groups:
                target[event] = kept_groups
            else:
                del target[event]
    for event, groups in hooks["hooks"].items():
        existing = target.setdefault(event, [])
        known = {h.get("command") for g in existing if isinstance(g, dict)
                 for h in g.get("hooks", []) if isinstance(h, dict)}
        for group in groups:
            if not any(h["command"] in known for h in group["hooks"]):
                existing.append(group)
    return merged


def _hook_actions(settings_path: Path, list_path: Path, companion: Path, agent: str,
                  python: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The two files behind hooks: the client's settings (one shared command per event) and the list
    of connected companions that command reads. Returns the actions and notes for the owner."""
    try:
        current = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    except ValueError:
        raise ValueError(f"{settings_path} is not valid JSON; fix it before connecting the agent")
    earlier = [m.group(3) for m, shared in our_hooks(current) if not shared and m.group(4) == agent]
    keep: List[str] = []
    gone: List[str] = []
    for row in [*connected_companions(list_path, agent), *earlier, str(companion)]:
        if any(_same_path(row, known) for known in keep + gone):
            continue
        (keep if Path(row).is_dir() else gone).append(row)
    stored = _read_json(list_path, {})
    stored = stored if isinstance(stored, dict) else {}
    agents = stored.get("agents") if isinstance(stored.get("agents"), dict) else {}
    listed = {**stored, "schema": HOOK_PROJECTS_SCHEMA, "agents": {**agents, agent: keep}}
    merged = _merged_hooks(current, hook_config(list_path, agent, python), agent)
    actions = [{"kind": "file", "what": HOOKS_WHAT, "path": str(settings_path),
                "content": json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
                "unchanged": merged == current, "backup": settings_path.exists()},
               {"kind": "file", "what": HOOK_LIST_WHAT, "path": str(list_path),
                "content": json.dumps(listed, ensure_ascii=False, indent=2) + "\n",
                "unchanged": listed == stored}]
    notes = []
    if earlier:
        notes.append("Hooks BuildBible были записаны по старой схеме — отдельная команда на каждый проект и "
                     "после каждого инструмента. Они заменяются одной общей командой; проекты перенесены в список.")
    if gone:
        notes.append("Из списка проектов для hooks убраны спутники, которых больше нет на диске: " + ", ".join(gone)
                     + ". Если проект переехал, подключите агента на его странице заново.")
    return actions, notes


def client_homes(home: Optional[Path]):
    """(home, codex_home, explicit): CODEX_HOME moves Codex settings; an explicit home (tests, another
    user) ignores it."""
    home = home or agent_home_override()
    explicit_home = home is not None
    codex_home = Path(os.environ["CODEX_HOME"]) if home is None and os.environ.get("CODEX_HOME") else None
    home = Path(home) if home else Path.home()
    return home, codex_home or home / ".codex", explicit_home


def skill_targets(client: str, home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Where each BuildBible skill is (or would be) installed for a client, and whether the copy there
    matches the source in ``skills/``: ``state`` is ``same`` | ``differs`` | ``missing``."""
    home, codex_home, _ = client_homes(home)
    rows = []
    for source in skill_sources():
        name_dir = source.parent.name
        if client == "claude":
            target = home / ".claude" / "skills" / name_dir / "SKILL.md"
        else:
            legacy = codex_home / "skills" / name_dir / "SKILL.md"
            target = legacy if legacy.is_file() else home / ".agents" / "skills" / name_dir / "SKILL.md"
        content = _skill_copy(source)
        try:
            state = "same" if target.read_text(encoding="utf-8") == content else "differs"
        except FileNotFoundError:
            state = "missing"
        except (OSError, UnicodeDecodeError):
            state = "differs"
        rows.append({"skill": name_dir, "path": target, "content": content, "state": state})
    return rows


def hook_files(client: str, home: Optional[Path] = None) -> List[Path]:
    """The settings files where ``apply`` merges BuildBible's hooks for a client."""
    home, codex_home, _ = client_homes(home)
    return [home / ".claude" / "settings.json"] if client == "claude" else [codex_home / "hooks.json"]


def mcp_clients() -> List[Dict[str, Any]]:
    """Catalog entries of the programs BuildBible connects through their MCP settings file."""
    return [entry for entry in agent_clients.load(CLIENTS) if "mcp" in entry]


def known_clients() -> List[str]:
    """Every value ``plan`` takes as ``client``: the two full connections first."""
    return [*CLIENTS, *(entry["id"] for entry in mcp_clients())]


def _mcp_file_action(entry: Dict[str, Any], name: str, server: Optional[Dict[str, Any]],
                     home: Optional[Path]) -> Dict[str, Any]:
    """One file action: a server put into (``server`` None: taken out of) the program's MCP settings.
    Everything else in the file stays as it is; the file is backed up before it is rewritten."""
    title = entry["title"]
    path = agent_clients.mcp_file(entry, home)
    if path is None:
        raise ValueError(f"Для программы {title} на этой системе не записано, где она хранит MCP-серверы.")
    data = agent_clients.read_mcp(path)
    servers = agent_clients.mcp_servers(entry, data)
    if server is None:
        kept = {key: value for key, value in servers.items() if key != name}
        action = {"kind": "file", "what": f"убрать MCP-сервер {name} из настроек {title}", "unchanged": name not in servers,
                  "state_word": "будет убран", "done_word": "его там нет", "done_status": "уже отключено"}
    else:
        wanted = agent_clients.mcp_server(entry, server["command"], server["args"])
        kept = {**servers, name: wanted}
        action = {"kind": "file", "what": f"MCP-сервер {name} в настройках {title}", "unchanged": servers.get(name) == wanted}
    merged = {**data, entry["mcp"]["key"]: kept}
    action.update(path=str(path), content=json.dumps(merged, ensure_ascii=False, indent=2) + "\n", backup=path.exists())
    return action


def _claude_action(name: str, server: Optional[Dict[str, Any]], cwd: Path, what: str) -> Dict[str, Any]:
    """The client's own command: the server is kept for the project's folder only (scope local)."""
    argv = ["claude", "mcp", "remove", "--scope", "local", name] if server is None else [
        "claude", "mcp", "add-json", "--scope", "local", name, json.dumps({"type": "stdio", **server}, ensure_ascii=False)]
    return {"kind": "command", "what": what, "argv": argv, "cwd": str(cwd), "available": find_client("claude") is not None}


def _read_exact(path: Path) -> str:
    """The text with its own line ends: what BuildBible adds and later takes out must leave the rest as it was."""
    return path.read_bytes().decode("utf-8") if path.exists() else ""


def _codex_action(config: Path, name: str, server: Optional[Dict[str, Any]], what: str) -> Dict[str, Any]:
    text = _read_exact(config)
    eol = "\r\n" if "\r\n" in text else "\n"
    action = {"kind": "file", "what": what, "path": str(config), "backup": config.exists(), "exact": True}
    header = f"[mcp_servers.{name}]"
    if server is None:
        content = _without_table(text, header)
        return {**action, "content": content, "unchanged": content == text}
    if header in text:
        return {**action, "content": text, "unchanged": True}
    block = eol.join(["", header, f"command = {json.dumps(server['command'])}",
                      f"args = {json.dumps(server['args'], ensure_ascii=False)}", ""])
    return {**action, "content": text.rstrip("\r\n") + (eol if text else "") + block, "unchanged": False}


def _without_table(text: str, header: str) -> str:
    """The TOML text without one table (and the empty line before it). Refused when anything else would change."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.strip() == header), None)
    if start is None:
        return text
    nested = header[:-1] + "."
    end = start + 1
    while end < len(lines) and (not lines[end].lstrip().startswith("[") or lines[end].strip().startswith(nested)):
        end += 1
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
        end -= 1  # empty lines and comments before the next table are about that table
    if start and not lines[start - 1].strip():
        start -= 1
    left = "".join(lines[:start] + lines[end:])
    before = tomllib.loads(text)
    try:
        after = tomllib.loads(left)
    except tomllib.TOMLDecodeError:
        after = None
    group, _, name = header.strip("[]").partition(".")
    before[group].pop(name)
    if not before[group] and group not in (after or {}):
        del before[group]
    if before != after:
        raise ValueError(f"Таблицу {header} не вырезать, не задев соседние настройки: уберите её сами.")
    return left


def server_action(client: str, name: str, server: Optional[Dict[str, Any]], cwd: Path,
                  home: Optional[Path] = None) -> Dict[str, Any]:
    """The change that gives a client one stdio server (``{"command", "args"}``) or, with ``server`` None,
    takes it back. For ``apply``. ``PROJECT_SCOPED`` clients keep it for the folder ``cwd`` only, the others
    for every project: their settings have no place for one project outside the product."""
    given = home or agent_home_override()
    what = f"MCP-сервер {name}"
    if client == "claude":
        return _claude_action(name, server, cwd, what)
    if client == "codex":
        return _codex_action(client_homes(home)[1] / "config.toml", name, server, what)
    entry = next((e for e in mcp_clients() if e["id"] == client), None)
    if entry is None:
        raise ValueError(f"Unknown client: {client}; supported: {', '.join(known_clients())}")
    return _mcp_file_action(entry, name, server, given)


def _client_env(home: Optional[Path]) -> Dict[str, str]:
    home, codex_home, explicit = client_homes(home)
    return {**os.environ, **({"HOME": str(home), "USERPROFILE": str(home), "CODEX_HOME": str(codex_home)} if explicit else {})}


def run_client(argv: List[str], cwd: Path, home: Optional[Path] = None, timeout: float = 60) -> Tuple[int, str]:
    """Run a client's own command without a window; its exit code and what it said. An explicit home (tests,
    another user) is passed on: the client must not see the real one."""
    tree = Tree([find_client(argv[0]) or argv[0], *argv[1:]], str(cwd), _client_env(home))
    try:
        out, err = tree.proc.communicate(b"", timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, f"нет ответа за {int(timeout)} с"
    finally:
        tree.kill(grace=1.0)
        tree.close()
    return tree.proc.returncode, (out + err).decode("utf-8", "replace").strip()


def sees_server(client: str, name: str, cwd: Path, home: Optional[Path] = None) -> Tuple[Optional[bool], str]:
    """Ask the client itself about one server: ``(yes, no or None — cannot be asked, its words)``. The first
    client also starts the server and says whether it answers; the second only says that it knows it."""
    if client not in CLIENTS:
        return None, "программу спросить нельзя: сервер появится после её перезапуска"
    if find_client(client) is None:
        return None, "программа не найдена, спросить некого"
    code, said = run_client([client, "mcp", "get", name], cwd, home, timeout=90)
    if code != 0:
        return False, said.splitlines()[0][:200] if said else "клиент не знает такого сервера"
    status = re.search(r"^\s*Status:\s*(.+)$", said, re.MULTILINE)
    if status is None:
        return True, ""
    words = status.group(1).strip()
    return re.search(r"(?<!not )\bconnected\b", words.casefold()) is not None, words[:200]


def skill_folder(client: str, home: Optional[Path] = None) -> Optional[Path]:
    """Where a new user-level skill of the client goes; None for programs without such a folder."""
    home, _, _ = client_homes(home)
    return {"claude": home / ".claude" / "skills", "codex": home / ".agents" / "skills"}.get(client)


def listed_skills(cwd: Path, home: Optional[Path] = None, timeout: float = 30) -> Optional[List[str]]:
    """Files of the skills the second client itself lists for a folder (``skills/list`` of its app server), or None
    when it cannot be asked. The first client has no such question: its folder is all there is to look at."""
    exe = find_client("codex")
    if exe is None:
        return None
    asked = [{"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "buildbible", "title": "BuildBible", "version": "1"}}},
             {"method": "initialized"}, {"id": 2, "method": "skills/list", "params": {"cwds": [str(cwd)], "forceReload": True}}]
    tree = Tree([exe, "app-server"], str(cwd), _client_env(home))
    run = tree.proc
    guard = threading.Timer(timeout, tree.kill, kwargs={"grace": 1.0})
    guard.start()
    threading.Thread(target=run.stderr.read, daemon=True).start()  # its log must not fill the pipe
    try:
        run.stdin.write((json.dumps(asked[0]) + "\n").encode("utf-8"))
        run.stdin.flush()
        for line in run.stdout:
            answer = json.loads(line)
            if answer.get("id") == 1:
                run.stdin.write("".join(json.dumps(a) + "\n" for a in asked[1:]).encode("utf-8"))
                run.stdin.flush()
            elif answer.get("id") == 2:
                return [str(s.get("path")) for folder in answer["result"]["data"] for s in folder["skills"] if s.get("enabled", True)]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # another version of the client answers otherwise: then only the folder is looked at
    finally:
        guard.cancel()
        tree.kill(grace=1.0)
        tree.close()
    return None


def _plan_mcp_file(entry: Dict[str, Any], companion: Path, project: Dict[str, Any], agent: str,
                   home: Optional[Path], python: str, remove: bool) -> Dict[str, Any]:
    title = entry["title"]
    action = _mcp_file_action(entry, _server_name(project["id"]), None if remove else _mcp_command(companion, agent, python), home)
    notes = [f"{title} читает этот файл при запуске: закройте и откройте программу заново."]
    if not remove:
        notes.append(f"Файл общий для всех окон программы {title}: сервер проекта будет виден в ней везде, "
                     "а не только в папке этого проекта.")
        notes.append("Навыки и hooks BuildBible для этой программы не ставятся: порядок работы агент получает "
                     "от самого MCP-сервера, а изменения владельца — запросом к нему.")
    return {"client": entry["id"], "agent": agent, "project": project["id"], "actions": [action], "notes": notes,
            "home": None, "codex_home": ""}


def plan(companion: Path, agent: str, client: str, home: Optional[Path] = None,
         python: str = sys.executable, remove: bool = False) -> Dict[str, Any]:
    entry = next((e for e in mcp_clients() if e["id"] == client), None) if client not in CLIENTS else None
    if client not in CLIENTS and entry is None:
        raise ValueError(f"Unknown client: {client}; supported: {', '.join(known_clients())}")
    _check_name("agent", agent)
    companion = Path(companion).resolve()
    project = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))
    if entry is not None:
        return _plan_mcp_file(entry, companion, project, agent, home or agent_home_override(), python, remove)
    if remove:
        raise ValueError("Отключение кнопкой сделано для программ, которым BuildBible записывает только MCP-сервер. "
                         "Здесь подключение шире (навыки, hooks): его убирают в настройках самой программы.")
    product = source_path(companion, "product")
    given_home = home
    home, codex_home, explicit_home = client_homes(home)
    name = _server_name(project["id"])
    server = _mcp_command(companion, agent, python)
    actions: List[Dict[str, Any]] = []
    for row in skill_targets(client, given_home):
        actions.append({"kind": "file", "what": f"skill {row['skill']}", "path": str(row["path"]),
                        "content": row["content"], "unchanged": row["state"] == "same"})

    hook_notes: List[str] = []
    if client == "claude":
        actions.append(_claude_action(name, server, product, f"MCP-сервер {name} (только в папке проекта)"))
        hook_actions, hook_notes = _hook_actions(home / ".claude" / "settings.json",
                                                 projects_file(client, given_home), companion, agent, python)
        actions += hook_actions
    else:
        actions.append(_codex_action(codex_home / "config.toml", name, server, f"MCP-сервер {name}"))
        hook_actions, hook_notes = _hook_actions(codex_home / "hooks.json", projects_file(client, given_home),
                                                 companion, agent, python)
        actions += hook_actions
    notes = list(hook_notes)
    if client == "codex":
        notes.append("Codex (документация hooks, 29.10.2026) поддерживает события SessionStart, UserPromptSubmit "
                     "и Stop так же, как Claude Code (в Stop есть stop_hook_active).")
        notes.append("Codex запускает новый hook только после подтверждения: откройте в Codex /hooks и "
                     "доверьте hook BuildBible. До этого изменения владельца агент получает через MCP.")
    return {"client": client, "agent": agent, "project": project["id"], "actions": actions, "notes": notes,
            "home": str(home) if explicit_home else None, "codex_home": str(codex_home)}


def _back_up(path: Path, stamp: str) -> None:
    """A copy beside the file. The first one and the latest are kept: a copy per change would pile up."""
    name = f"{path.name}.buildbible-backup-{stamp}"
    same = sorted(p.name for p in path.parent.glob(f"{name}*"))
    if same:     # two changes within one tick of the clock: the second copy must not take the place of the first
        name += f"-{int(same[-1][len(name) + 1:] or 0) + 1:03d}"
    shutil.copy2(path, path.with_name(name))
    copies = sorted(path.parent.glob(f"{path.name}.buildbible-backup-*"))
    for old in copies[1:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)


def apply(planned: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Perform a plan. Settings files are backed up first; a missing client CLI is reported, not faked."""
    results = []
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    for action in planned["actions"]:
        if action.get("unchanged"):
            results.append({"what": action["what"], "status": action.get("done_status", "уже подключено")})
            continue
        if action["kind"] == "file":
            path = Path(action["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            if action.get("backup") and path.exists():
                _back_up(path, stamp)
            path.write_text(action["content"], encoding="utf-8", newline="" if action.get("exact") else None)
            results.append({"what": action["what"], "status": "записано", "path": str(path)})
        elif not action.get("available"):
            results.append({"what": action["what"], "status": "нужно выполнить вручную: клиент не найден",
                            "command": action["argv"], "cwd": action["cwd"]})
        else:
            code, said = run_client(action["argv"], Path(action["cwd"]), Path(planned["home"]) if planned.get("home") else None)
            ok = code == 0 or "already exists" in said
            results.append({"what": action["what"], "status": "подключено" if ok else "ошибка", "output": said[-1000:]})
    return results


def describe(planned: Dict[str, Any]) -> List[Dict[str, str]]:
    """What the owner sees before agreeing: each change in one line, no file contents."""
    rows = []
    for a in planned["actions"]:
        where = a["path"] if a["kind"] == "file" else " ".join(a["argv"][:5]) + f"…  (в {a['cwd']})"
        rows.append({"what": a["what"], "where": where,
                     "state": a.get("done_word", "уже есть") if a.get("unchanged") else (
                         "будет выполнено" if a["kind"] == "command" and a.get("available") else
                         "клиент не найден — команда для ручного запуска" if a["kind"] == "command" else
                         a.get("state_word", "будет записано"))})
    return rows
