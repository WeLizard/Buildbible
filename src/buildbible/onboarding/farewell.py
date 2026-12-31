"""This copy of BuildBible leaves the computer: the agents it was connected to stop calling it.

An agent keeps the way to BuildBible in its own settings: a server, the hooks and copies of the skills. When the program
is removed those would fail at every start of the agent. ``forget_agents`` takes out what names THIS copy (another one, for
example a source checkout, keeps its own) and leaves the rest of the settings as it was; each file is copied before it is
rewritten. The projects and the data of BuildBible are not touched.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import agent_clients
from . import agent_setup as setup
from .changes import _read_json


def _ours(server: Any) -> bool:
    if not isinstance(server, dict):
        return False
    words = [word for key in ("command", "args") for word in (server.get(key) if isinstance(server.get(key), list) else [])]
    return any(isinstance(word, str) and word and setup._same_path(word, str(setup.ENTRY)) for word in words)


def _names(servers: Any) -> List[str]:
    return [name for name, server in servers.items() if _ours(server)] if isinstance(servers, dict) else []


def _claude_servers(home: Path) -> List[Dict[str, Any]]:
    """The client's own command takes them out: it may be running and holds this file."""
    state = _read_json(home / ".claude.json", {})
    state = state if isinstance(state, dict) else {}
    folders = state.get("projects") if isinstance(state.get("projects"), dict) else {}
    found = [("user", name, home) for name in _names(state.get("mcpServers"))]
    found += [("local", name, Path(folder)) for folder, entry in folders.items() if isinstance(entry, dict) for name in _names(entry.get("mcpServers"))]
    return [{"kind": "command", "what": f"MCP-сервер {name}", "argv": ["claude", "mcp", "remove", "--scope", scope, name],
             "cwd": str(folder if folder.is_dir() else home), "available": setup.find_client("claude") is not None} for scope, name, folder in found]


def _without_our_hooks(settings: Dict[str, Any]) -> Dict[str, Any]:
    def gone(hook: Any) -> bool:
        command = hook.get("command") if isinstance(hook, dict) else None
        match = (setup.SHARED_HOOK.match(command.strip()) or setup.LEGACY_HOOK.match(command.strip())) if isinstance(command, str) else None
        return bool(match and match.group(2) and setup._same_path(match.group(2), str(setup.ENTRY)))

    left = json.loads(json.dumps(settings))
    hooks = left.get("hooks")
    for event in list(hooks) if isinstance(hooks, dict) else []:
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept = []
        for group in groups:
            rows = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(rows, list) or not any(gone(h) for h in rows):
                kept.append(group)
            elif any(not gone(h) for h in rows):
                kept.append({**group, "hooks": [h for h in rows if not gone(h)]})
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if hooks == {}:
        del left["hooks"]
    return left


def _forget_hooks(client: str, home: Optional[Path], stamp: str) -> List[str]:
    done = []
    for path in setup.hook_files(client, home):
        settings = _read_json(path, {})
        if not isinstance(settings, dict):
            continue
        left = _without_our_hooks(settings)
        if left != settings:
            setup._back_up(path, stamp)
            path.write_text(json.dumps(left, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            done.append(f"{client}: hooks")
        if any(True for _ in setup.our_hooks(left)):
            return done  # another BuildBible of this computer still uses the list and the skills
    listed = setup.projects_file(client, home)
    if listed.is_file():
        listed.unlink()
    for row in setup.skill_targets(client, home):
        copy = Path(row["path"])
        if row["state"] != "missing" and setup.GENERATED.split("{")[0] in copy.read_text(encoding="utf-8", errors="replace"):
            copy.unlink()
            if not any(copy.parent.iterdir()):
                copy.parent.rmdir()
            done.append(f"{client}: skill {row['skill']}")
    return done


def forget_agents(home: Optional[Path] = None) -> Dict[str, List[str]]:
    """``{"done": [...], "failed": [...]}`` in words. One client that cannot be changed does not stop the others."""
    given = home or setup.agent_home_override()
    folder, codex_home, explicit = setup.client_homes(home)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    done: List[str] = []
    failed: List[str] = []

    def attempt(what: str, step: Callable[[], List[str]]) -> None:
        try:
            done.extend(step())
        except (OSError, ValueError, KeyError) as error:
            failed.append(f"{what}: {error}")

    def perform(action: Dict[str, Any], who: str) -> List[str]:
        rows = setup.apply({"actions": [action], "home": str(folder) if explicit else None})
        if rows[0]["status"] == "ошибка" or rows[0]["status"].startswith("нужно"):
            raise ValueError(rows[0].get("output") or rows[0]["status"])
        return [f"{who}: {action['what']}"]

    for action in _claude_servers(folder):
        attempt("claude", lambda action=action: perform(action, "claude"))
    config = codex_home / "config.toml"
    attempt("codex", lambda: [row for name in _names((setup.tomllib.loads(setup._read_exact(config)) if config.is_file() else {}).get("mcp_servers"))
                              for row in perform(setup._codex_action(config, name, None, f"MCP-сервер {name}"), "codex")])
    for entry in setup.mcp_clients():
        def step(entry=entry) -> List[str]:
            path = agent_clients.mcp_file(entry, given)
            if path is None or not path.is_file():
                return []
            servers = agent_clients.mcp_servers(entry, agent_clients.read_mcp(path))
            return [row for name in _names(servers) for row in perform(setup._mcp_file_action(entry, name, None, given), entry["id"])]
        attempt(entry["id"], step)
    for client in setup.CLIENTS:
        attempt(client, lambda client=client: _forget_hooks(client, home, stamp))
    return {"done": done, "failed": failed}
