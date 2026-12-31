"""Agent programs of the catalog: which exist, how each is found, and what the machine bar says of it.

``catalog/agent_clients.json`` is data: the core names no agent program. BuildBible connects to some
of them itself (``connect``), some work with another one's settings (``shares``), the rest are only
shown as found on this computer or not.
"""
import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import agent_clients, agent_setup, machine, runs
from buildbible.onboarding import agent_setup as setup
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import install_fake_clients, owner_client


def _entry(**over):
    return {"id": "tool", "title": "Tool", "gives": "does things", "find": {"commands": ["tool"]}, **over}


def _doc(*entries):
    return {"schema": agent_clients.SCHEMA, "clients": list(entries)}


def _command(bin_dir: Path, name: str) -> None:
    """A do-nothing program ``name`` in ``bin_dir``."""
    if os.name == "nt":
        (bin_dir / f"{name}.cmd").write_text("@exit /b 0\r\n", encoding="utf-8", newline="")
    else:
        launcher = bin_dir / name
        launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        launcher.chmod(0o755)


def test_the_builtin_catalog_is_valid_and_covers_every_connector():
    data = json.loads(agent_clients.BUILTIN.read_text(encoding="utf-8"))
    assert agent_clients.validate(data, agent_setup.CLIENTS) == []
    entries = agent_clients.load(agent_setup.CLIENTS)
    assert {e["connect"] for e in entries if "connect" in e} == set(agent_setup.CLIENTS)
    assert len(entries) > len(agent_setup.CLIENTS), "more programs are shown than BuildBible connects to"
    # The bar marks a working agent by the title of its runner: the two catalogs agree on the names.
    runner_titles = {r["program"]: r["title"] for r in runs.load_catalog()["runners"].values()}
    for entry in entries:
        if entry.get("connect") in runner_titles:
            assert entry["title"] == runner_titles[entry["connect"]]


@pytest.mark.parametrize("entries, said", [
    ([_entry(connect="nobody")], "connect is one of"),
    ([_entry(shares="other"), _entry(id="other")], "shares names an entry"),
    ([_entry(connect="claude", shares="tool")], "either connect or shares"),
    ([_entry(find={})], "can never be found"),
    ([_entry(find={"paths": {"windows": ["D:/apps/tool.exe"]}})], "%VARIABLE%"),
    ([_entry(find={"commands": ["bin/tool"]})], "bare executable names"),
    ([_entry(colour="red")], "unknown fields"),
    ([_entry(), _entry()], "id repeated"),
    ([_entry(connect="claude"), _entry(id="twin", connect="claude")], "two entries"),
    ([_entry(title=" ")], "no title"),
])
def test_a_wrong_catalog_is_refused_whole(entries, said, tmp_path):
    problems = agent_clients.validate(_doc(*entries), agent_setup.CLIENTS)
    assert any(said in problem for problem in problems), problems
    path = tmp_path / "clients.json"
    path.write_text(json.dumps(_doc(*entries)), encoding="utf-8")
    assert agent_clients.load(agent_setup.CLIENTS, path) == []
    assert agent_clients.load(agent_setup.CLIENTS, tmp_path / "missing.json") == []


def test_a_program_is_found_by_its_usual_place_and_a_sandbox_sees_only_its_own_folder(tmp_path):
    exe = tmp_path / "apps" / "Thing" / "Thing.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    entry = _entry(find={"commands": ["no-such-command-anywhere"], "paths": {"windows": ["%APPS%/Thing/Thing.exe"]}})
    env = {"APPS": str(tmp_path / "apps"), "PATH": ""}
    assert agent_clients.find(entry, env=env, system="windows") == str(exe)
    assert agent_clients.find(entry, env={"PATH": ""}, system="windows") is None, "the variable is not set here"
    assert agent_clients.find(entry, env=env, system="linux") is None, "no rule for this system"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    sandbox = {**env, "BUILDBIBLE_CLIENT_BIN_DIR": str(bin_dir)}
    assert agent_clients.find(entry, env=sandbox, system="windows") is None, "usual places are not searched"
    _command(bin_dir, "no-such-command-anywhere")
    assert Path(agent_clients.find(entry, env=sandbox, system="windows")).parent == bin_dir


def test_the_bar_says_what_is_here_and_what_buildbible_did_with_it(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    install_fake_clients(bin_dir)
    _command(bin_dir, "claude-desktop")
    _command(bin_dir, "copilot")
    monkeypatch.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(bin_dir))
    rows = {a["client"]: a for a in machine.agent_clients(projects=[])}
    assert set(agent_setup.CLIENTS) < set(rows)
    assert rows["claude"]["state"] == "not_connected" and rows["claude"]["connector"] == "claude"
    desktop = rows["claude-desktop"]
    assert desktop["found"] and desktop["state"] == "not_connected", "it works with the first one's settings"
    assert desktop["connector"] is None and desktop["shares"] == "claude" and desktop["note"]
    assert rows["copilot-cli"]["state"] == "found" and rows["copilot-cli"]["skills"] is None, \
        "here, but BuildBible has no connection for it"
    assert rows["cursor"]["state"] == "absent" and not rows["cursor"]["found"]

    companion = tmp_path / "comp"
    for row in agent_setup.skill_targets("claude"):
        row["path"].parent.mkdir(parents=True, exist_ok=True)
        row["path"].write_text(row["content"], encoding="utf-8")
    agent_setup.projects_file("claude").write_text(json.dumps(
        {"agents": {"claude": [str(companion)], "helper": [str(companion), str(tmp_path / "elsewhere")]}}),
        encoding="utf-8")
    projects = [{"id": "demo", "name": "Демо", "companion": str(companion)}]
    rows = {a["client"]: a for a in machine.agent_clients(projects=projects)}
    assert rows["claude"]["state"] == "connected" and rows["claude"]["projects"] == ["Демо", "elsewhere"]
    assert rows["claude"]["project_ids"] == ["demo"], "a folder the Studio does not list has no id"
    assert rows["claude"]["setup"] == "claude" and not rows["claude"]["can_remove"]
    assert rows["claude"]["mark"]["paths"] and rows["claude"]["actors"] == ["claude"]
    assert rows["claude-desktop"]["setup"] == "claude-desktop" and rows["claude-desktop"]["can_remove"]
    assert rows["copilot-cli"]["setup"] is None and rows["copilot-cli"]["looks_for"] == ["copilot"]
    assert rows["claude-desktop"]["state"] == "connected" and rows["claude-desktop"]["projects"] == ["Демо", "elsewhere"]
    assert rows["codex"]["state"] == "not_connected" and rows["codex"]["projects"] == []
    assert rows["copilot-cli"]["projects"] == []

    # An outdated skill copy is one finding, although two programs read the same copies.
    stale = agent_setup.skill_targets("claude")[0]["path"]
    stale.write_text("old copy\n", encoding="utf-8")
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    findings = [f for f in machine.run_checks(state, [])["findings"] if f["kind"] == "skill"]
    assert [f["client"] for f in findings] == ["claude"], findings


def test_without_a_readable_catalog_the_bar_still_shows_what_buildbible_connects_to(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_clients, "BUILTIN", tmp_path / "missing.json")
    rows = machine.agent_clients(projects=[])
    assert [a["client"] for a in rows] == list(agent_setup.CLIENTS)
    assert all(a["connector"] == a["client"] and a["found"] for a in rows), "the fake clients are on PATH"
    assert rows[0]["title"] == "Claude Code", "the title comes from the runners"


# ---- programs that keep MCP servers in a settings file of their own ------------------------------------

def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _content(root: Path):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _adopted(tmp_path: Path):
    product = tmp_path / "app"
    _write(product / "TASKS.md", "- [ ] **T1 Сцена.**\n")
    companion = tmp_path / "app-bb"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def test_the_project_server_goes_into_the_programs_own_file_and_everything_else_stays(tmp_path):
    product, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    settings = home / ".qoder" / "settings.json"
    _write(settings, json.dumps({"theme": "dark", "mcpServers": {
        "mine": {"command": "node", "args": ["x"], "env": {"KEY": "sk-SECRET"}}}}))
    before = _content(product)

    planned = setup.plan(companion, "qoder", "qoder", home=home)
    assert [a["kind"] for a in planned["actions"]] == ["file"] and planned["actions"][0]["path"] == str(settings)
    shown = json.dumps(setup.describe(planned), ensure_ascii=False)
    assert "sk-SECRET" not in shown and "будет записано" in shown, "the owner sees what and where, never the file"
    assert any("везде" in note for note in planned["notes"]), "the file is shared by all windows of the program"
    setup.apply(planned)
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data["theme"] == "dark" and data["mcpServers"]["mine"]["env"] == {"KEY": "sk-SECRET"}
    own = data["mcpServers"]["buildbible-app"]
    assert set(own) == {"command", "args"} and own["args"][-4:] == ["mcp", str(companion.resolve()), "--agent", "qoder"]
    assert len(list(settings.parent.glob("settings.json.buildbible-backup-*"))) == 1
    assert not (home / ".agents").exists() and not (home / ".claude").exists(), "no skills and no hooks for it"

    again = setup.plan(companion, "qoder", "qoder", home=home)
    assert again["actions"][0]["unchanged"] and setup.describe(again)[0]["state"] == "уже есть"
    assert setup.apply(again)[0]["status"] == "уже подключено"
    assert _content(product) == before, "nothing is written into the product"

    gone = setup.plan(companion, "qoder", "qoder", home=home, remove=True)
    assert setup.describe(gone)[0]["state"] == "будет убран"
    setup.apply(gone)
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert list(data["mcpServers"]) == ["mine"] and data["theme"] == "dark"
    assert setup.apply(setup.plan(companion, "qoder", "qoder", home=home, remove=True))[0]["status"] == "уже отключено"


def test_each_program_is_written_its_own_way_and_never_outside_the_given_home(tmp_path):
    _, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    entries = {entry["id"]: entry for entry in setup.mcp_clients()}
    assert {"claude-desktop", "qoder", "antigravity", "vscode", "opencode"} <= set(entries)
    assert setup.known_clients()[:2] == list(setup.CLIENTS)
    for entry in entries.values():
        path = agent_clients.mcp_file(entry, home)
        assert path is None or home in path.parents, f"{entry['id']}: {path}"
    assert agent_clients.mcp_file(entries["qoder"], home, system="windows") == home / ".qoder" / "settings.json"
    assert agent_clients.mcp_file(entries["claude-desktop"], home, system="windows") == \
        home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    real = agent_clients.mcp_file(entries["claude-desktop"], env={"APPDATA": str(tmp_path / "roaming")}, system="windows")
    assert real == tmp_path / "roaming" / "Claude" / "claude_desktop_config.json"
    assert agent_clients.mcp_file(entries["claude-desktop"], env={}, system="windows") is None

    _write(agent_clients.mcp_file(entries["antigravity"], home), "")  # the program leaves an empty file behind
    for client, key in (("antigravity", "mcpServers"), ("vscode", "servers"), ("opencode", "mcp")):
        setup.apply(setup.plan(companion, client, client, home=home))
        data = json.loads(agent_clients.mcp_file(entries[client], home).read_text(encoding="utf-8"))
        own = data[key]["buildbible-app"]
        if client == "opencode":
            assert own["type"] == "local" and own["enabled"] is True and own["command"][-2:] == ["--agent", "opencode"]
        else:
            assert own["args"][-2:] == ["--agent", client] and Path(own["command"]).name.lower().startswith("python")
        assert agent_clients.own_servers(entries[client], home) == ["app"]


def test_a_file_that_cannot_be_read_back_whole_is_not_rewritten(tmp_path):
    _, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    entries = {entry["id"]: entry for entry in setup.mcp_clients()}
    vscode = agent_clients.mcp_file(entries["vscode"], home)
    _write(vscode, '{\n  // my servers\n  "servers": {}\n}\n')
    with pytest.raises(ValueError, match="комментарии"):
        setup.plan(companion, "vscode", "vscode", home=home)
    assert "// my servers" in vscode.read_text(encoding="utf-8")
    _write(home / ".cursor" / "mcp.json", json.dumps({"mcpServers": ["not", "an", "object"]}))
    with pytest.raises(ValueError, match="не список серверов"):
        setup.plan(companion, "cursor", "cursor", home=home)
    with pytest.raises(ValueError, match="Unknown client"):
        setup.plan(companion, "nobody", "nobody", home=home)
    with pytest.raises(ValueError, match="Отключение"):
        setup.plan(companion, "claude", "claude", home=home, remove=True)


def test_the_project_page_and_the_bar_show_such_a_program(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    install_fake_clients(bin_dir)
    _command(bin_dir, "qodercli")
    monkeypatch.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(bin_dir))
    home = Path(os.environ["BUILDBIBLE_AGENT_HOME"])
    _write(home / ".qoder" / "settings.json", json.dumps({"mcpServers": {
        "mine": {"command": "/opt/tools/node", "args": ["--token", "tok-SECRET"], "env": {"KEY": "sk-SECRET"}}}}))
    app = create_app(tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    product = tmp_path / "app"
    _write(product / "TASKS.md", "- [ ] **T1 Сцена.**\n")
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "app-bb")}).json()
    pid = made["project_id"]
    projects = [{"id": pid, "name": "Демо", "companion": made["companion"]}]

    tools = owner.get(f"/api/connected/{pid}/tools")
    assert "SECRET" not in tools.text
    rows = {c["client"]: c for c in tools.json()["clients"]}
    assert list(rows) == ["claude", "codex", "qoder"], "of the other programs only the one that is here"
    assert rows["qoder"]["title"] == "Qoder" and rows["qoder"]["mcp_only"] and rows["qoder"]["present"]
    assert [(m["name"], m["command"], m["buildbible"]) for m in rows["qoder"]["mcp"]] == [("mine", "node", False)]
    assert tools.json()["buildbible"]["connected"]["qoder"] is False
    assert tools.json()["buildbible"]["missing"]["qoder"] == [f"MCP-сервер buildbible-{pid}"]
    bar = {a["client"]: a for a in machine.agent_clients(projects=projects)}
    assert bar["qoder"]["state"] == "not_connected" and bar["qoder"]["mcp"] and bar["qoder"]["mcp_projects"] == []
    assert bar["claude"]["mcp"] is False and bar["aider"]["state"] == "absent"

    base = f"/api/connected/{pid}/agent-setup"
    preview = owner.get(f"{base}?client=qoder&agent=qoder").json()
    assert [c["state"] for c in preview["changes"]] == ["будет записано"] and "SECRET" not in json.dumps(preview)
    assert owner.get(f"{base}?client=nobody&agent=x").status_code == 422
    done = owner.post(base, json={"client": "qoder", "agent": "qoder"}).json()
    assert [r["status"] for r in done["results"]] == ["записано"]
    assert owner.get(f"/api/connected/{pid}/tools").json()["buildbible"]["connected"]["qoder"] is True
    bar = {a["client"]: a for a in machine.agent_clients(projects=projects)}
    assert bar["qoder"]["state"] == "connected" and bar["qoder"]["mcp_projects"] == ["Демо"]
    assert bar["qoder"]["mcp_project_ids"] == [pid] and bar["qoder"]["setup"] == "qoder" and bar["qoder"]["can_remove"]

    assert owner.get(f"{base}?client=qoder&agent=qoder&remove=true").json()["changes"][0]["state"] == "будет убран"
    owner.post(base, json={"client": "qoder", "agent": "qoder", "remove": True})
    assert owner.get(f"/api/connected/{pid}/tools").json()["buildbible"]["connected"]["qoder"] is False
    assert owner.post(base, json={"client": "claude", "agent": "claude", "remove": True}).status_code == 422
    assert TestClient(app).get(f"{base}?client=qoder&agent=qoder").status_code == 401


# ---- who wrote a journal entry: name, program and logo -------------------------------------------------

def test_every_logo_of_the_catalog_is_an_outline_the_timeline_can_draw():
    entries = agent_clients.load(setup.CLIENTS)
    marked = [entry for entry in entries if "mark" in entry]
    assert marked, "the catalog gives no program a logo"
    for entry in marked:
        drawn = agent_clients._mark(entry["mark"]["file"], entry["mark"].get("color"))
        assert drawn and drawn["paths"], entry["id"]
        assert len(drawn["viewBox"].split()) == 4, entry["id"]


def test_an_agent_is_signed_by_its_program_and_an_unknown_one_by_its_own_name():
    assert agent_clients.actor("owner") == {"kind": "owner", "name": "Вы"}
    assert agent_clients.actor("queue:docs/TASKS.md")["name"] == "Файл задач docs/TASKS.md"
    for by in ("agent:codex", "agent:codex-panel-fix", "agent:Codex2"):
        signed = agent_clients.actor(by)
        assert signed["program"] == "Codex" and signed["mark"]["paths"], by
        assert signed["name"] == by[6:]
    # A longer name of another program is not that program; an unknown agent gets no foreign logo.
    for by in ("agent:codexy", "agent:reviewer"):
        assert agent_clients.actor(by) == {"kind": "agent", "name": by[6:], "program": None, "mark": None}


def test_only_the_outline_of_a_logo_reaches_the_page(tmp_path, monkeypatch):
    marks = tmp_path / "agent_marks"
    marks.mkdir()
    (marks / "tool.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><script>alert(1)</script>'
        '<path onload="x()" d="M0 0h24v24H0z"/><path d="url(javascript:x)"/></svg>', encoding="utf-8")
    catalog = tmp_path / "clients.json"
    catalog.write_text(json.dumps(_doc(
        _entry(actors=["tool"], mark={"file": "tool.svg", "color": "#112233"}),
        _entry(id="claude", connect="claude"), _entry(id="codex", connect="codex"))), encoding="utf-8")
    monkeypatch.setattr(agent_clients, "MARKS", marks)
    signed = agent_clients.actor("agent:tool-1", catalog)
    assert signed["mark"] == {"viewBox": "0 0 24 24", "paths": ["M0 0h24v24H0z"], "color": "#112233"}


@pytest.mark.parametrize("over, problem", [
    ({"actors": ["Tool"]}, "actors are lower-case"),
    ({"actors": "tool"}, "actors are lower-case"),
    ({"mark": {"file": "../x.svg"}}, "mark is"),
    ({"mark": {"file": "x.svg", "color": "red"}}, "mark is"),
    ({"mark": {"file": "x.svg", "href": "http://x"}}, "mark is"),
])
def test_bad_actor_names_and_logos_are_refused(over, problem):
    assert any(problem in p for p in agent_clients.validate(_doc(_entry(**over)), ()))


def test_one_actor_name_belongs_to_one_program():
    doc = _doc(_entry(actors=["tool"]), _entry(id="other", actors=["tool"]))
    assert "one actor name is given to two entries" in agent_clients.validate(doc, ())


@pytest.mark.parametrize("discovery", [False, True])
def test_cold_claude_desktop_config_without_hooks_or_skills(tmp_path, monkeypatch, discovery):
    """Test the generated normal Chat MCP config with a generic client, not model behavior."""
    import asyncio
    import os
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    product, companion = _adopted(tmp_path)
    home = tmp_path / "cold-home"
    sandbox_cwd = tmp_path / "unrelated-cwd"
    sandbox_cwd.mkdir()
    if discovery:
        monkeypatch.setenv("BUILDBIBLE_MCP_PROFILE", "discovery")
    else:
        monkeypatch.delenv("BUILDBIBLE_MCP_PROFILE", raising=False)
    entry = next(e for e in setup.mcp_clients() if e["id"] == "claude-desktop")
    config = agent_clients.mcp_file(entry, home)
    setup.apply(setup.plan(companion, "claude-desktop", "claude-desktop", home=home))
    server = json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["buildbible-app"]
    assert ("--discovery" in server["args"]) == discovery
    assert not (home / ".claude").exists() and not (home / ".agents").exists()
    # Do not supply PYTHONPATH, hook payload or provider credentials to this cold client.
    env = {k: v for k, v in os.environ.items()
           if k != "PYTHONPATH" and not k.endswith("API_KEY") and not k.startswith("BUILDBIBLE_")}
    params = StdioServerParameters(command=server["command"], args=server["args"],
                                   env=env, cwd=str(sandbox_cwd))
    async def cold():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert "agent_entry" in (init.instructions or "")
                tools = {t.name: t for t in (await session.list_tools()).tools}
                assert "agent_entry" in tools
                result = await session.call_tool("agent_entry", {})
                data = json.loads(result.content[0].text)
                assert data["scope"] == ("discovery" if discovery else "project")
                assert data["next_action"]["tool"] in tools
                assert data["task_access"] is not discovery
                assert data["available_tools"] == list(tools)
                assert data["available_tool_count"] == len(tools)
                if discovery:
                    assert not {"take_task", "task_status", "task_checkpoint", "report_result", "find_cards", "thing_card", "fill_card"} & tools.keys()
                    denied = await session.call_tool("agent_entry", {"task_id": "T1"})
                    assert getattr(denied, "isError", getattr(denied, "is_error", None))
                else:
                    assert {"task_status", "take_task", "task_checkpoint", "release_task"} <= tools.keys()
                    assert data["required_before_work"]["tool"] in tools
                return data
    asyncio.run(cold())
