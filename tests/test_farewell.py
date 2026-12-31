"""Removing the program: agents stop calling it, everything else in their settings stays."""
from __future__ import annotations

import json

from buildbible.onboarding import agent_setup as setup
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.farewell import forget_agents

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


def _write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def _connected(tmp_path):
    product = tmp_path / "app"
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    adopt_project(product, tmp_path / "app-bb", db_path=tmp_path / "bb.db")
    home = tmp_path / "home"
    _write(home, ".claude/settings.json", {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "my-own-hook"}]}]}})
    _write(home, ".codex/config.toml", 'model = "gpt"\n\n[mcp_servers.other]\ncommand = "x"\n')
    _write(home, ".claude/skills/my-own/SKILL.md", "mine\n")
    for client in setup.known_clients():
        try:
            setup.apply(setup.plan(tmp_path / "app-bb", client, client, home=home))
        except ValueError:
            continue  # the catalog does not say where this program keeps its servers on this system
    return home


def test_every_agent_forgets_this_copy_and_keeps_its_own_settings(tmp_path):
    home = _connected(tmp_path)
    entry = json.dumps(str(setup.ENTRY))[1:-1]
    named = [p for p in home.rglob("*") if p.is_file() and "backup" not in p.name and entry in p.read_text(encoding="utf-8")]
    assert len(named) >= 4, "the agents were connected"

    result = forget_agents(home)
    assert result["failed"] == [] and len(result["done"]) >= 4

    for path in home.rglob("*"):
        if path.is_file() and "backup" not in path.name:
            assert entry not in path.read_text(encoding="utf-8"), path
    assert json.loads((home / ".claude/settings.json").read_text(encoding="utf-8")) == {
        "model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "my-own-hook"}]}]}}
    assert tomllib.loads((home / ".codex/config.toml").read_text(encoding="utf-8")) == {"model": "gpt", "mcp_servers": {"other": {"command": "x"}}}
    assert [p.parent.name for p in home.glob(".claude/skills/*/SKILL.md")] == ["my-own"] and not list(home.glob(".agents/skills/*"))
    assert forget_agents(home) == {"done": [], "failed": []}, "nothing is left to take out"


def test_another_buildbible_of_the_computer_stays_connected(tmp_path, monkeypatch):
    home = _connected(tmp_path)
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    monkeypatch.setattr(setup, "ENTRY", tmp_path / "another copy" / "tools" / "buildbible_entry.py")
    assert forget_agents(home) == {"done": [], "failed": []}
    assert {p: p.read_bytes() for p in home.rglob("*") if p.is_file()} == before


def test_a_server_known_only_to_the_client_itself_is_taken_out_by_its_command(tmp_path, monkeypatch):
    home, product = tmp_path / "home", tmp_path / "app"
    product.mkdir()
    ours = {"command": "python", "args": [str(setup.ENTRY), "mcp", "x"]}
    _write(home, ".claude.json", {"mcpServers": {"mine": {"command": "x", "args": []}}, "projects": {str(product): {"mcpServers": {"buildbible-app": ours}}}})
    asked = []
    monkeypatch.setattr(setup, "find_client", lambda name: name)
    monkeypatch.setattr(setup, "run_client", lambda argv, cwd, home=None, timeout=60: asked.append((argv, cwd)) or (0, ""))
    assert forget_agents(home)["done"] == ["claude: MCP-сервер buildbible-app"]
    assert asked == [(["claude", "mcp", "remove", "--scope", "local", "buildbible-app"], product)]
