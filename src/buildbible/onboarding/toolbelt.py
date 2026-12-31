"""Read-only inventory of what an agent client has connected for one project.

Answers the owner's question "where are the tools, hooks and skills, and how are they connected":
per client (the same ones ``agent_setup`` knows) the skills, MCP servers and hooks that apply to the
product, with their scope (project / local / user) and a flag for BuildBible's own entries.

Nothing is written. Secrets never leave this module: only names, scopes and the program name of a
command are returned -- no arguments, environment values, headers or URLs (all of them can carry tokens).
Missing or corrupt files are reported per file, never raised.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from ..storage.safe_io import plain_path
from . import agent_clients
from . import agent_setup as setup
from . import catalog
from .changes import _read_json, source_path

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_USER_JSON_BYTES = 40 * 1024 * 1024  # the client's global state file can be large
MAX_ITEMS = 200
MAX_NAME = 80
MAX_DESCRIPTION = 200
FRONT_MATTER_BYTES = 8192


# --- helpers ---------------------------------------------------------------------------------

def _norm(path: Any) -> str:
    text = str(plain_path(str(path))).replace("\\", "/").rstrip("/")
    return text.casefold() if os.name == "nt" else text


def _shown(path: Path, home: Path) -> str:
    """Paths inside the user's home are shown as ``~/...``."""
    try:
        return "~/" + Path(path).relative_to(home).as_posix()
    except ValueError:
        return str(path)


def _clip(value: Any, limit: int) -> str:
    return str(value if value is not None else "")[:limit]


def shortened(value: Any, limit: int) -> str:
    """The beginning of a text for a person to read: whole words, and a sign that there is more."""
    text = " ".join(str(value if value is not None else "").split())
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    if not text[limit - 1].isspace() and " " in head[limit // 2:]:
        head = head[: head.rindex(" ")]
    return head.rstrip(" ,;:.—-") + "…"


def program_name(command: Any) -> str:
    """Basename of the executable in a command string or argv list; never arguments."""
    if isinstance(command, (list, tuple)):
        command = command[0] if command else ""
    text = str(command or "").strip()
    if not text:
        return ""
    if text[0] in "\"'":
        end = text.find(text[0], 1)
        first = text[1:end if end > 0 else len(text)]
    else:
        first = text.split(None, 1)[0]
    base = re.split(r"[\\/]", first)[-1]
    if base.lower().endswith((".exe", ".cmd", ".bat")):
        base = base.rsplit(".", 1)[0]
    return _clip(base, MAX_NAME)


def _load(path: Path, kind: str, limit: int = MAX_FILE_BYTES) -> Tuple[Any, Dict[str, Any], str]:
    """(data, file record, display) -- data is None when missing or unreadable."""
    record: Dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    if not record["exists"]:
        return None, record, ""
    try:
        if path.stat().st_size > limit:
            record["error"] = "file too large to inspect"
            return None, record, ""
        raw = path.read_bytes()
        if kind == "toml":
            return tomllib.loads(raw.decode("utf-8")), record, ""
        return json.loads(raw.decode("utf-8-sig")), record, ""
    except (OSError, ValueError, UnicodeDecodeError) as exc:  # tomllib errors are ValueError
        record["error"] = _clip(f"cannot parse: {type(exc).__name__}", 120)
        return None, record, ""


def _front_matter_description(text: str) -> str:
    if not text.startswith("---"):
        return ""
    block = text[3:].split("\n---", 1)[0].splitlines()
    for i, line in enumerate(block):
        m = re.match(r"description:\s*(.*)$", line)
        if not m:
            continue
        value = m.group(1).strip()
        if value in (">", "|", ">-", "|-", ">+", "|+"):
            parts = []
            for nxt in block[i + 1:]:
                if nxt[:1] in (" ", "\t"):
                    parts.append(nxt.strip())
                else:
                    break
            value = " ".join(parts)
        return shortened(_unquote(value), MAX_DESCRIPTION)
    return ""


def _unquote(value: str) -> str:
    """A YAML scalar as written: "double" keeps escapes (\\" and \\n), 'single' doubles its quote."""
    if len(value) > 1 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1].replace('\\"', '"')
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value.strip("\"'")


def _skills_in(root: Path, scope: str, own_names: set, shown_root: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    try:
        dirs = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return found
    for d in dirs[:MAX_ITEMS]:
        skill = d / "SKILL.md"
        if not skill.is_file():
            continue
        try:
            with skill.open("rb") as fh:
                head = fh.read(FRONT_MATTER_BYTES).decode("utf-8", "replace")
        except OSError:
            head = ""
        own = scope == "user" and d.name in own_names
        found.append({"name": _clip(d.name, MAX_NAME), "scope": "buildbible" if own else scope,
                      "path": f"{shown_root}/{d.name}/SKILL.md", "buildbible": own,
                      "description": _front_matter_description(head.lstrip("﻿"))})
    return found


def _codex_home(home: Optional[Path] = None) -> Path:
    """Codex keeps its home in CODEX_HOME; an explicit ``home`` (tests) ignores it, as agent_setup.plan does."""
    codex_env = os.environ.get("CODEX_HOME") if home is None else None
    return Path(codex_env) if codex_env else (Path(home) if home else Path.home()) / ".codex"


def user_skill_roots(home: Optional[Path] = None,
                     codex_home: Optional[Path] = None) -> List[Tuple[str, Path, str]]:
    """The user-level skill folders of the agent clients BuildBible connects: ``(client, folder, shown)``.
    The one list of them — the project inventory and the machine's tool registry both read it."""
    codex_home = Path(codex_home) if codex_home else _codex_home(home)
    home = Path(home) if home else Path.home()
    return [("claude", home / ".claude" / "skills", "~/.claude/skills"),
            ("codex", home / ".agents" / "skills", "~/.agents/skills"),
            ("codex", codex_home / "skills", _shown(codex_home, home) + "/skills")]


def skills_in(root: Path, shown_root: str) -> List[Dict[str, Any]]:
    """User-level skills in one folder; BuildBible's own ones are marked."""
    own_names = {p.parent.name for p in setup.skill_sources()}
    return _skills_in(Path(root), "user", own_names, shown_root)


def _plugins(home: Path) -> List[Tuple[str, Path]]:
    """Switched-on plugins of the client that has them, as ``(name, folder)``: read from its own lists.
    A plugin that is installed but switched off gives the agent nothing, so it is left out."""
    listed, _, _ = _load(home / ".claude" / "plugins" / "installed_plugins.json", "json")
    settings, _, _ = _load(home / ".claude" / "settings.json", "json")
    on = settings.get("enabledPlugins") if isinstance(settings, dict) else None
    entries = listed.get("plugins") if isinstance(listed, dict) else None
    found: List[Tuple[str, Path]] = []
    for key, installs in entries.items() if isinstance(entries, dict) else []:
        if not isinstance(on, dict) or on.get(key) is not True:
            continue
        for install in installs if isinstance(installs, list) else []:
            path = install.get("installPath") if isinstance(install, dict) else None
            if isinstance(path, str) and install.get("scope") == "user" and Path(path).is_dir():
                found.append((_clip(str(key).split("@", 1)[0], MAX_NAME), Path(path)))
    return found[:MAX_ITEMS]


def plugin_skills(home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Skills that came with switched-on plugins: ``{client, name, path, description}``."""
    root = Path(home) if home else Path.home()
    return [{"client": "claude", **skill} for name, folder in _plugins(root)
            for skill in _skills_in(folder / "skills", "user", set(), f"плагин {name}/skills")]


def user_mcp(home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Servers the agent clients start in every project: ``{client, name, transport, command, plugin?}``."""
    root = Path(home) if home else Path.home()
    rows: List[Dict[str, Any]] = []
    state, _, _ = _load(root / ".claude.json", "json", MAX_USER_JSON_BYTES)
    if isinstance(state, dict):
        rows += [{"client": "claude", **r} for r in _mcp_rows(state.get("mcpServers"), "user", "\0")]
    config, _, _ = _load(_codex_home(home) / "config.toml", "toml")
    if isinstance(config, dict):
        rows += [{"client": "codex", **r} for r in _mcp_rows(config.get("mcp_servers"), "user", "\0")]
    for name, folder in _plugins(root):
        own, _, _ = _load(folder / ".mcp.json", "json")
        if own is None:
            manifest, _, _ = _load(folder / ".claude-plugin" / "plugin.json", "json")
            own = manifest if isinstance(manifest, dict) else {}
        servers = own.get("mcpServers", own) if isinstance(own, dict) else {}
        servers = {k: v for k, v in servers.items() if isinstance(v, dict) and (v.get("command") or v.get("url"))} \
            if isinstance(servers, dict) else {}
        rows += [{"client": "claude", "plugin": name, **r} for r in _mcp_rows(servers, "user", "\0")]
    return rows


def _mcp_rows(servers: Any, scope: str, own_prefix: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not isinstance(servers, dict):
        return rows
    for name, spec in list(servers.items())[:MAX_ITEMS]:
        spec = spec if isinstance(spec, dict) else {}
        remote = bool(spec.get("url")) or spec.get("type") in ("http", "sse")
        rows.append({"name": _clip(name, MAX_NAME), "scope": scope,
                     "transport": "remote" if remote else "stdio",
                     "command": "" if remote else program_name(spec.get("command")),
                     "buildbible": str(name).startswith(own_prefix)})
    return rows


def _hook_rows(config: Any, scope: str, companion_key: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    hooks = config.get("hooks") if isinstance(config, dict) else None
    if not isinstance(hooks, dict):
        return rows
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            if not isinstance(group, dict):
                continue
            for hook in group.get("hooks", []) if isinstance(group.get("hooks"), list) else []:
                if not isinstance(hook, dict) or hook.get("type", "command") != "command":
                    continue
                full = str(hook.get("command") or "")
                own = bool(re.search(r"buildbible_entry\.py|buildbible\.cli", full)) and " hook " in full
                row = {"event": _clip(event, MAX_NAME), "matcher": _clip(group.get("matcher", ""), MAX_NAME),
                       "command_name": program_name(full), "buildbible": own, "scope": scope,
                       "_this_project": own and (companion_key in _norm_text(full) or any(
                           _norm_text(c) == companion_key for c in setup.hook_companions(full) or []))}
                rows.append(row)
                if len(rows) >= MAX_ITEMS:
                    return rows
    return rows


def _norm_text(text: str) -> str:
    text = text.replace("\\", "/")
    return text.casefold() if os.name == "nt" else text


# --- per client ------------------------------------------------------------------------------

def _claude(product: Path, home: Path, project_id: str, companion_key: str) -> Dict[str, Any]:
    own_prefix = setup._server_name(project_id)
    own_names = {p.parent.name for p in setup.skill_sources()}
    files: List[Dict[str, Any]] = []
    mcp: List[Dict[str, Any]] = []
    hooks: List[Dict[str, Any]] = []

    def track(path: Path, kind: str = "json", limit: int = MAX_FILE_BYTES):
        data, record, _ = _load(path, kind, limit)
        record["path"] = _shown(path, home)
        files.append(record)
        return data

    project_mcp = track(product / ".mcp.json")
    if isinstance(project_mcp, dict):
        mcp += _mcp_rows(project_mcp.get("mcpServers"), "project", own_prefix)
    state = track(home / ".claude.json", limit=MAX_USER_JSON_BYTES)
    if isinstance(state, dict):
        projects = state.get("projects")
        key = _norm(product)
        if isinstance(projects, dict):
            for path, entry in projects.items():
                if _norm(path) == key and isinstance(entry, dict):
                    mcp += _mcp_rows(entry.get("mcpServers"), "local", own_prefix)
        mcp += _mcp_rows(state.get("mcpServers"), "user", own_prefix)
    for scope, path in (("user", home / ".claude" / "settings.json"),
                        ("project", product / ".claude" / "settings.json"),
                        ("local", product / ".claude" / "settings.local.json")):
        hooks += _hook_rows(track(path), scope, companion_key)
    skills = _skills_in(product / ".claude" / "skills", "project", own_names, ".claude/skills")
    for client, root, shown in user_skill_roots(home, home / ".codex"):
        if client == "claude":
            skills += _skills_in(root, "user", own_names, shown)
    present = any(f["exists"] for f in files) or bool(skills)
    return {"client": "claude", "present": present, "config_files": files,
            "skills": skills[:MAX_ITEMS], "mcp": mcp[:MAX_ITEMS], "hooks": hooks[:MAX_ITEMS]}


def _codex(product: Path, home: Path, codex_home: Path, project_id: str, companion_key: str) -> Dict[str, Any]:
    own_prefix = setup._server_name(project_id)
    own_names = {p.parent.name for p in setup.skill_sources()}
    files: List[Dict[str, Any]] = []
    mcp: List[Dict[str, Any]] = []
    hooks: List[Dict[str, Any]] = []

    def track(path: Path, kind: str = "json"):
        data, record, _ = _load(path, kind)
        record["path"] = _shown(path, home)
        files.append(record)
        return data

    for scope, base in (("user", codex_home), ("project", product / ".codex")):
        config = track(base / "config.toml", "toml")
        if isinstance(config, dict):
            mcp += _mcp_rows(config.get("mcp_servers"), scope, own_prefix)
        hooks += _hook_rows(track(base / "hooks.json"), scope, companion_key)
    agents_md = product / "AGENTS.md"
    files.append({"path": "AGENTS.md (product)", "exists": agents_md.is_file()})
    skills = _skills_in(product / ".agents" / "skills", "project", own_names, ".agents/skills")
    for client, root, shown in user_skill_roots(home, codex_home):
        if client == "codex":
            skills += _skills_in(root, "user", own_names, shown)
    present = any(f["exists"] for f in files[:-1]) or bool(skills)
    return {"client": "codex", "present": present, "config_files": files,
            "skills": skills[:MAX_ITEMS], "mcp": mcp[:MAX_ITEMS], "hooks": hooks[:MAX_ITEMS]}


def _mcp_file_client(entry: Dict[str, Any], companion: Path, project_id: str,
                     home: Optional[Path]) -> Optional[Tuple[Dict[str, Any], bool, List[str]]]:
    """A program that keeps MCP servers in its own settings file: (row, connected, what is missing),
    or None when it is neither installed here nor has left that file. Only names are read."""
    path = agent_clients.mcp_file(entry, home)
    if path is None:
        return None
    record: Dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    if not record["exists"] and agent_clients.find(entry) is None:
        return None
    servers: Dict[str, Any] = {}
    try:
        if record["exists"] and path.stat().st_size > MAX_FILE_BYTES:
            record["error"] = "file too large to inspect"
        elif record["exists"]:
            servers = agent_clients.mcp_servers(entry, agent_clients.read_mcp(path))
    except (OSError, ValueError):
        record["error"] = "cannot parse: JSON"
    own = setup._server_name(project_id)
    row = {"client": entry["id"], "title": entry["title"], "present": True, "mcp_only": True,
           "config_files": [record], "skills": [], "hooks": [], "mcp": _mcp_rows(servers, "user", own)[:MAX_ITEMS]}
    if record.get("error"):
        return row, False, ["файл настроек программы не читается: добавьте сервер в самой программе"]
    return row, own in servers, ([] if own in servers else [f"MCP-сервер {own}"])


def _bb_status(companion: Path, client: str, row: Dict[str, Any], home: Path,
               project_id: str) -> Tuple[bool, List[str]]:
    """Is BuildBible connected for this client, and what would ``agent_setup.plan`` still add."""
    missing: List[str] = []
    try:
        planned = setup.plan(companion, client, client, home=home)
    except Exception as exc:  # a malformed config must not break the inventory
        return False, [f"cannot compute plan: {_clip(type(exc).__name__, 120)}"]
    for action in planned["actions"]:
        if action["kind"] == "file" and not action.get("unchanged"):
            missing.append(action["what"])
    server = setup._server_name(project_id)
    # a Claude server is recognised only in the product's own (local) or project scope, like the setup does
    wanted_scopes = ("local", "project", "user") if client == "claude" else ("user", "project")
    if not any(m["name"] == server and m["scope"] in wanted_scopes for m in row["mcp"]):
        if not any(m.startswith("MCP-") for m in missing):
            missing.append(f"MCP-сервер {server}")
    return not missing, missing


def inventory(companion: Path, state_dir: Optional[Path] = None, home: Optional[Path] = None) -> Dict[str, Any]:
    """The tools picture for one connected project. ``home`` replaces the user's home (tests)."""
    companion = Path(companion).resolve()
    project = _read_json(companion / ".buildbible" / "project.json", {})
    project_id = str(project.get("id", ""))
    given_home = Path(home) if home else None
    codex_home = _codex_home(given_home)
    home = Path(home) if home else Path.home()
    product = source_path(companion, "product")
    companion_key = _norm_text(str(companion))

    clients: List[Dict[str, Any]] = []
    connected: Dict[str, bool] = {}
    missing: Dict[str, List[str]] = {}
    for name in setup.CLIENTS:
        row = (_claude(product, home, project_id, companion_key) if name == "claude"
               else _codex(product, home, codex_home, project_id, companion_key))
        ok, gaps = _bb_status(companion, name, row, home, project_id)
        # hooks only count when they point at this companion
        if not any(h["_this_project"] for h in row["hooks"]):
            ok = False
            if not any(g.startswith("hooks") for g in gaps):
                gaps.append(setup.HOOKS_WHAT)
        for h in row["hooks"]:
            h.pop("_this_project", None)
        connected[name], missing[name] = ok, gaps
        clients.append(row)
    for entry in setup.mcp_clients():
        seen_here = _mcp_file_client(entry, companion, project_id, given_home)
        if seen_here:
            row, connected[entry["id"]], missing[entry["id"]] = seen_here
            clients.append(row)

    wanted: List[Dict[str, Any]] = []
    if state_dir is not None:
        decisions = _read_json(Path(state_dir) / "registry.json", {}).get("decisions", {})
        names = {c.get("id"): c for c in catalog.load_catalog().get("candidates", [])}
        for cid, d in decisions.items():
            if isinstance(d, dict) and d.get("decision") == "wanted":
                c = names.get(cid, {})
                wanted.append({"id": _clip(cid, MAX_NAME), "name": _clip(c.get("name", cid), 120),
                               "kind": _clip(c.get("kind", ""), 40)})
    acks_dir = companion / "events" / "acks"
    seen = sorted(p.stem for p in acks_dir.glob("*.json"))[:MAX_ITEMS] if acks_dir.is_dir() else []
    return {"clients": clients, "buildbible": {"connected": connected, "missing": missing},
            "catalog_wanted": wanted[:MAX_ITEMS], "agents_seen": seen}
