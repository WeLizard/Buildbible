"""Read-only inventory of an agent client's skills, MCP servers and hooks for one project."""
import json
import os

from buildbible.onboarding import agent_setup as setup
from buildbible.onboarding import catalog, toolbelt
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client

SECRETS = ("sk-SECRET-ENV", "tok-SECRET-ARG", "hdr-SECRET", "query-SECRET")


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _world(tmp_path):
    product = tmp_path / "app"
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    _write(product, "AGENTS.md", "rules\n")
    companion = tmp_path / "app-bb"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    home = tmp_path / "home"
    # Claude stores the project key in upper case on Windows; Linux is case-sensitive.
    project_key = str(product).upper().replace("\\", "/") if os.name == "nt" else str(product)
    _write(product, ".mcp.json", json.dumps({"mcpServers": {"proj-srv": {
        "command": "C:\\tools\\node.exe", "args": ["--token", SECRETS[1]], "env": {"KEY": SECRETS[0]}}}}))
    _write(home, ".claude.json", json.dumps({
        "mcpServers": {"global-srv": {"type": "http", "url": "https://x.example/mcp?k=" + SECRETS[3],
                                      "headers": {"Authorization": SECRETS[2]}}},
        "projects": {project_key: {"mcpServers": {
            "buildbible-app": {"command": "/usr/bin/python3", "args": ["x", SECRETS[1]]}}},
            str(tmp_path / "other"): {"mcpServers": {"not-mine": {"command": "z"}}}}}))
    _write(home, ".claude/settings.json", json.dumps({"hooks": {"PostToolUse": [
        {"matcher": "Bash", "hooks": [{"type": "command", "command": f'"/opt/my hook.sh" --key {SECRETS[0]}'}]}]}}))
    _write(product, ".claude/settings.local.json", json.dumps({"hooks": {"SessionStart": [
        {"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}]}}))
    _write(product, ".claude/skills/local-skill/SKILL.md",
           "---\nname: local-skill\ndescription: >\n  Does a\n  thing.\n---\nbody\n")
    _write(home, ".claude/skills/buildbible-task/SKILL.md", "---\nname: x\ndescription: " + "d" * 400 + "\n---\n")
    _write(home, ".claude/skills/mine/SKILL.md", "no front matter")
    return product, companion, home


def _client(inv, name):
    return next(c for c in inv["clients"] if c["client"] == name)


def test_claude_scopes_hooks_skills_and_flags(tmp_path):
    product, companion, home = _world(tmp_path)
    claude = _client(toolbelt.inventory(companion, home=home), "claude")
    assert claude["present"]
    mcp = {(m["name"], m["scope"]): m for m in claude["mcp"]}
    assert set(mcp) == {("proj-srv", "project"), ("buildbible-app", "local"), ("global-srv", "user")}
    assert mcp[("proj-srv", "project")]["command"] == "node"
    assert mcp[("buildbible-app", "local")]["buildbible"] and not mcp[("proj-srv", "project")]["buildbible"]
    assert mcp[("global-srv", "user")]["transport"] == "remote" and mcp[("global-srv", "user")]["command"] == ""
    hooks = {(h["scope"], h["event"]): h for h in claude["hooks"]}
    assert hooks[("user", "PostToolUse")]["command_name"] == "my hook.sh"
    assert hooks[("local", "SessionStart")]["command_name"] == "echo"
    skills = {s["name"]: s for s in claude["skills"]}
    assert skills["local-skill"]["scope"] == "project" and skills["local-skill"]["description"] == "Does a thing."
    assert skills["buildbible-task"]["scope"] == "buildbible" and len(skills["buildbible-task"]["description"]) == 200
    assert skills["mine"]["scope"] == "user" and skills["mine"]["description"] == ""
    assert any(f["path"] == "~/.claude.json" and f["exists"] for f in claude["config_files"])


def test_no_secrets_in_serialized_response(tmp_path):
    _, companion, home = _world(tmp_path)
    text = json.dumps(toolbelt.inventory(companion, home=home), ensure_ascii=False)
    for secret in SECRETS:
        assert secret not in text
    assert "--token" not in text and "x.example" not in text


def test_buildbible_connection_matches_agent_setup(tmp_path):
    product, companion, home = _world(tmp_path)
    before = toolbelt.inventory(companion, home=home)["buildbible"]
    assert before["connected"] == {"claude": False, "codex": False}
    assert any("hooks" in m for m in before["missing"]["claude"])
    assert any("MCP" in m for m in before["missing"]["codex"])
    setup.apply(setup.plan(companion, "codex", "codex", home=home))  # files only, into the fake home
    inv = toolbelt.inventory(companion, home=home)
    assert inv["buildbible"]["connected"]["codex"], inv["buildbible"]["missing"]["codex"]
    codex = _client(inv, "codex")
    assert any(m["buildbible"] and m["scope"] == "user" for m in codex["mcp"])
    assert any(h["buildbible"] for h in codex["hooks"])
    assert any(s["scope"] == "buildbible" for s in codex["skills"])
    assert any(f["path"].startswith("AGENTS.md") and f["exists"] for f in codex["config_files"])


def test_corrupt_files_are_tolerated(tmp_path):
    product, companion, home = _world(tmp_path)
    _write(home, ".claude.json", "{not json")
    _write(home, ".claude/settings.json", "[1,2")
    _write(home, ".codex/config.toml", "[mcp_servers\nbroken")
    _write(home, ".codex/hooks.json", "null")
    inv = toolbelt.inventory(companion, home=home)
    claude = _client(inv, "claude")
    bad = {f["path"] for f in claude["config_files"] if "error" in f}
    assert bad == {"~/.claude.json", "~/.claude/settings.json"}
    assert any("error" in f for f in _client(inv, "codex")["config_files"])
    assert [m["name"] for m in claude["mcp"]] == ["proj-srv"]
    assert not inv["buildbible"]["connected"]["claude"]


def test_empty_home(tmp_path):
    product, companion, _ = _world(tmp_path)
    codex = _client(toolbelt.inventory(companion, home=tmp_path / "nowhere"), "codex")
    assert not codex["present"] and codex["mcp"] == [] and codex["skills"] == []


def test_wanted_catalog_entries_and_agents_seen(tmp_path):
    _, companion, home = _world(tmp_path)
    cid = catalog.load_catalog()["candidates"][0]["id"]
    state = tmp_path / "state"
    catalog.decide(state, cid, "wanted")
    _write(companion, "events/acks/codex.json", "{}")
    inv = toolbelt.inventory(companion, state_dir=state, home=home)
    assert [w["id"] for w in inv["catalog_wanted"]] == [cid] and inv["catalog_wanted"][0]["name"]
    assert inv["agents_seen"] == ["codex"]


def test_route_is_read_only_and_404_for_unknown(tmp_path, monkeypatch):
    product, companion, home = _world(tmp_path)
    monkeypatch.setenv("BUILDBIBLE_AGENT_HOME", str(home))
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    assert client.post("/api/connected", json={"product": str(product),
                                               "companion": str(tmp_path / "app-bb2")}).status_code == 200
    pid = client.get("/api/connected").json()[0]["id"]
    snapshot = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    body = client.get(f"/api/connected/{pid}/tools")
    assert body.status_code == 200
    assert [c["client"] for c in body.json()["clients"]] == list(setup.CLIENTS)
    assert not any(s in body.text for s in SECRETS)
    assert snapshot == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    assert client.get("/api/connected/nope/tools").status_code == 404


def test_studio_shows_tools_section_from_the_api_text_only():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"
    script = (web / "connected.js").read_text(encoding="utf-8")
    assert "/tools`" in script and "'Инструменты'" in script and "pj-tab-tools" in script
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert unsafe not in script, unsafe
    # the connect action is the existing agent setup, opened inside the section
    assert "showAgentSetup({ client: c.client })" in script and "#pj-panel-tools .tl-slot" in script
    assert ".tl-kinds" in (web / "studio.css").read_text(encoding="utf-8")
    assert "Загружаю каталог" in (web / "catalog.js").read_text(encoding="utf-8")
    # accepting a handed-in stage needs no comment: an empty one is sent as a plain default
    assert "fallback: 'Принято владельцем'" in (web / "route.js").read_text(encoding="utf-8")


def test_a_long_description_ends_with_a_whole_word():
    text = "Use for broad surveys, multi-angle investigations, or exhaustive comparisons"
    assert toolbelt.shortened(text, 200) == text
    assert toolbelt.shortened(text, 54) == "Use for broad surveys, multi-angle investigations, or…"
    assert toolbelt.shortened(text, 52) == "Use for broad surveys, multi-angle investigations…"
    assert all(len(toolbelt.shortened(text, n)) <= n for n in range(10, 80))
    assert toolbelt.shortened("x" * 300, 200) == "x" * 199 + "…"
    assert toolbelt.shortened(None, 200) == ""
