"""Ready-made skills, MCP servers and programs as candidates, and the owner's decisions on them.

The starter pool is data (``catalog/starter.json`` in the BuildBible repository): the core
knows no tool by name. Each candidate states what it gives, what it runs, whether data
leaves the machine, its license and a pinned commit. The Studio checks the stated
requirements against this machine and keeps the owner's decision (wanted / not needed,
with a reason) in the user's registry, so the same candidate is not proposed again for
nothing. Nothing is installed here.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .changes import _read_json, _write_json
from .environment import fits, inspect_environment

STARTER = Path(__file__).resolve().parents[3] / "catalog" / "starter.json"
DECISIONS = ("wanted", "not_needed")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
MCP_NAME = re.compile(r"[a-z0-9-]{1,40}")
PINNED_PACKAGE = re.compile(
    r"(?:@[a-z0-9._-]+/)?[a-z0-9][a-z0-9._-]*@"
    r"[0-9]+\.[0-9]+\.[0-9]+"
    r"(?:-[a-z0-9-]+(?:\.[a-z0-9-]+)*)?"
    r"(?:\+[a-z0-9-]+(?:\.[a-z0-9-]+)*)?", re.IGNORECASE)


def _install_problems(install: Any) -> List[str]:
    """Check recipe metadata only, without resolving sources or running commands."""
    if not isinstance(install, dict) or set(install) not in ({"skills"}, {"mcp"}):
        return ["install must contain exactly one of skills or mcp"]
    problems = []
    if "skills" in install:
        paths = install["skills"]
        if not isinstance(paths, list) or not paths:
            return ["install.skills must be a non-empty list"]
        seen = set()
        for index, path in enumerate(paths):
            if (not isinstance(path, str) or not path.startswith("skills/")
                    or any(part in ("", ".", "..") for part in path.split("/"))
                    or any(char in "\\:" or ord(char) < 32 or ord(char) == 127 for char in path)):
                problems.append(f"install.skills[{index}] must be a relative folder under skills/")
            elif path in seen:
                problems.append(f"install.skills[{index}] is repeated")
            else:
                seen.add(path)
        return problems

    mcp = install["mcp"]
    if not isinstance(mcp, dict):
        return ["install.mcp must be an object"]
    if set(mcp) - {"name", "command", "args"}:
        problems.append("install.mcp has unknown fields; expected name, command, args")
    name = mcp.get("name")
    if not isinstance(name, str) or not MCP_NAME.fullmatch(name):
        problems.append("install.mcp.name must match [a-z0-9-]{1,40}")
    command = mcp.get("command")
    if command not in ("npx", "uvx", "docker"):
        problems.append("install.mcp.command must be npx, uvx or docker")
    args = mcp.get("args")
    if not isinstance(args, list) or not args:
        problems.append("install.mcp.args must be a non-empty list of strings")
        return problems
    if any(not isinstance(arg, str) or not arg.strip()
           or any(ord(char) < 32 or ord(char) == 127 for char in arg) for arg in args):
        problems.append("install.mcp.args must contain non-empty strings without control characters")
        return problems
    # Support direct package targets, not launcher flags that select another command.
    # Docker is an allowed command, but no container recipe is shipped in this wave.
    target_index = 0
    if command == "npx":
        while target_index < len(args) and args[target_index] in ("-y", "--yes"):
            target_index += 1
    target = args[target_index] if target_index < len(args) else None
    if command in ("npx", "uvx") and (target is None or not PINNED_PACKAGE.fullmatch(target)):
        problems.append("install.mcp.args must name a package pinned as package@1.2.3")
    for index, arg in enumerate(args):
        reference = arg.split("=", 1)[-1] if arg.startswith("-") else arg
        if "@" in reference and not PINNED_PACKAGE.fullmatch(reference):
            problems.append(f"install.mcp.args[{index}] must pin a package@1.2.3 version; latest and ranges are not allowed")
    return problems


def load_catalog(path: Path = STARTER) -> Dict[str, Any]:
    if not path.is_file():
        return {"schema": "buildbible.catalog/1", "candidates": []}
    return json.loads(path.read_text(encoding="utf-8"))


def validate(catalog: Dict[str, Any]) -> List[str]:
    """Problems that would make a candidate untrustworthy to propose; empty when fine."""
    problems, seen = [], set()
    for c in catalog.get("candidates", []):
        cid = c.get("id", "?")
        if cid in seen:
            problems.append(f"{cid}: id repeated")
        seen.add(cid)
        for field in ("name", "kind", "group", "source", "commit", "license", "gives", "runs", "needs"):
            if not c.get(field):
                problems.append(f"{cid}: no {field}")
        if c.get("commit") and (not isinstance(c["commit"], str) or not COMMIT.fullmatch(c["commit"])):
            problems.append(f"{cid}: commit is not a pinned 40-character sha")
        if not str(c.get("source", "")).startswith("https://"):
            problems.append(f"{cid}: source must be an https URL")
        if "data_leaves_machine" not in c:
            problems.append(f"{cid}: data_leaves_machine not stated")
        if "install" in c:
            problems.extend(f"{cid}: {problem}" for problem in _install_problems(c["install"]))
    return problems


def _registry_path(state_dir: Path) -> Path:
    return Path(state_dir) / "registry.json"


def decide(state_dir: Path, candidate_id: str, decision: str, reason: str = "") -> Dict[str, Any]:
    if decision not in DECISIONS:
        raise ValueError(f"Decision must be one of {DECISIONS}")
    if candidate_id not in {c["id"] for c in load_catalog()["candidates"]}:
        raise ValueError(f"Unknown candidate: {candidate_id}")
    if decision == "not_needed" and not reason.strip():
        raise ValueError("Say why it is not needed, so it is not proposed again for nothing")
    registry = _read_json(_registry_path(state_dir), {"decisions": {}})
    entry = {"decision": decision, "reason": reason.strip(), "at": datetime.now(timezone.utc).isoformat()}
    registry.setdefault("decisions", {})[candidate_id] = entry
    _write_json(_registry_path(state_dir), registry)
    return entry


def vram_unknown(candidate: Dict[str, Any]) -> bool:
    """A model whose author names no video memory: «fits this machine» would be a guess."""
    return candidate["kind"] == "model" and not (candidate.get("requirements") or {}).get("min_vram_gb")


def overview(state_dir: Path, env: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    catalog = load_catalog()
    env = env or inspect_environment(Path(state_dir))
    decisions = _read_json(_registry_path(state_dir), {"decisions": {}}).get("decisions", {})
    rows = []
    for c in catalog["candidates"]:
        ok, reasons = fits(c.get("requirements") or {}, env)
        rows.append({**c, "vram_unknown": vram_unknown(c), "fits": ok, "fit_reasons": reasons, "decision": decisions.get(c["id"])})
    return {"checked_at": catalog.get("checked_at"), "about": catalog.get("about"),
            "machine": {"tier": env["hardware"]["tier"], "tools": sorted(env["tools"])},
            "candidates": rows, "problems": validate(catalog)}
