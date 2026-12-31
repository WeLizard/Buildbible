"""«Подключить»: the tools of a project are really connected, asked whether they work, and taken back (V-149 A3, BB-43.2-43.4)."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import agent_setup as setup
from buildbible.onboarding import kit_install as kit
from buildbible.onboarding import catalog, machine_tools, needs, services, wizard
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.brief import build_brief, render_compact
from buildbible.onboarding.disconnect import disconnect_project
from buildbible.server.app import create_app
from conftest import owner_client

# A small server that speaks the protocol by hand: the test depends on no package.
SERVER = '''import json, sys
for line in sys.stdin:
    ask = json.loads(line)
    if ask.get("method") == "initialize":
        out = {"protocolVersion": ask["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "t", "version": "1"}}
    elif ask.get("method") == "tools/list":
        out = {"tools": [{"name": "one", "inputSchema": {"type": "object"}}, {"name": "two", "inputSchema": {"type": "object"}}]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": ask["id"], "result": out}), flush=True)
'''

# Clients that keep their settings where the real ones do and answer the questions BuildBible asks them.
CLIENT = '''import json, os, pathlib, sys
name, argv = sys.argv[1], sys.argv[2:]
home = pathlib.Path(os.environ["USERPROFILE"])
if name == "claude" and argv[:1] == ["mcp"]:
    path = home / ".claude.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    local = data.setdefault("projects", {}).setdefault(os.getcwd().replace(os.sep, "/"), {}).setdefault("mcpServers", {})
    if argv[1] == "add-json":
        local[argv[-2]] = json.loads(argv[-1])
    elif argv[1] == "remove":
        assert argv[2:4] == ["--scope", "local"]
        del local[argv[-1]]
    elif argv[1] == "get":
        known = argv[2] in local or argv[2] in data.get("mcpServers", {})
        silent = os.environ.get("FAKE_SILENT") == argv[2]
        print(f"{argv[2]}:\\n  Scope: x\\n  Status: {'Failed to connect' if silent else 'Connected'}" if known else f"No MCP server named {argv[2]}")
        sys.exit(0 if known else 1)
    path.write_text(json.dumps(data), encoding="utf-8")
elif name == "codex" and argv[:2] == ["mcp", "get"]:
    text = (pathlib.Path(os.environ["CODEX_HOME"]) / "config.toml").read_text(encoding="utf-8")
    sys.exit(0 if f"[mcp_servers.{argv[2]}]" in text else 1)
elif name == "codex" and argv == ["app-server"]:
    for line in sys.stdin:
        ask = json.loads(line)
        if ask.get("id"):
            hidden = os.environ.get("FAKE_HIDDEN", "-")
            skills = [{"path": str(p.resolve()), "enabled": True} for p in (home / ".agents" / "skills").glob("*/SKILL.md") if p.parent.name != hidden]
            print(json.dumps({"id": ask["id"], "result": {"data": [{"cwd": "", "skills": skills}]}}), flush=True)
'''


def git(folder, *args):
    return subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True).stdout.decode("utf-8").strip()


@pytest.fixture
def world(tmp_path, monkeypatch, _fake_agent_home):
    """Two connected projects, both agents connected to each, a source of skills and a server."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "client.py").write_text(CLIENT, encoding="utf-8")
    for name in setup.CLIENTS:
        launcher = bin_dir / (f"{name}.cmd" if os.name == "nt" else name)
        launcher.write_text(f'@"{sys.executable}" "{bin_dir / "client.py"}" {name} %*\r\n' if os.name == "nt"
                            else f'#!/bin/sh\nexec "{sys.executable}" "{bin_dir / "client.py"}" {name} "$@"\n', encoding="utf-8", newline="")
        launcher.chmod(0o755)
    monkeypatch.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(bin_dir))
    repo = tmp_path / "source"
    for rel, text in {"skills/a/SKILL.md": "---\nname: a\n---\n", "skills/a/run.py": "print(1)\n", "skills/b/SKILL.md": "---\nname: b\n---\n",
                      "skills/other/SKILL.md": "не просили\n"}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8", newline="")
    git(repo, "init", "-q")
    for name in ("allowFilter", "allowAnySHA1InWant"):  # answer as the real sources do: files only when they are asked for
        git(repo, "config", f"uploadpack.{name}", "true")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "one")
    server = tmp_path / "server.py"
    server.write_text(SERVER, encoding="utf-8")
    pack = {"id": "pack", "name": "Набор", "group": "g", "source": repo.as_uri(), "commit": git(repo, "rev-parse", "HEAD"), "license": "MIT",
            "gives": "два навыка", "runs": "скрипт", "needs": ["раз"], "data_leaves_machine": False, "install": {"skills": ["skills/a", "skills/b"]}}
    plug = {"id": "plug", "name": "Сервер", "group": "g", "source": "https://example.invalid/x", "commit": "0" * 40, "license": "MIT",
            "gives": "сервер", "runs": "сервер", "needs": ["два"], "data_leaves_machine": True,
            "install": {"mcp": {"name": "plug", "command": sys.executable, "args": [str(server)]}}}
    monkeypatch.setattr(catalog, "load_catalog", lambda *a: {"candidates": [pack, plug]})

    class World:
        tmp, home, source = tmp_path, _fake_agent_home, repo
        state = tmp_path / "state"
        config = _fake_agent_home / ".codex" / "config.toml"
        candidates = {"pack": pack, "plug": plug}
        rows = machine_tools.candidate_rows([pack, plug], {}, {}, {})

        def project(self, name, connect=True):
            product = tmp_path / name
            product.mkdir()
            (product / "TASKS.md").write_text("- [ ] **T1 Раз.**\n", encoding="utf-8")
            adopt_project(product, tmp_path / f"{name}-bb", db_path=self.state / "bb.db")
            if connect:
                for client in setup.CLIENTS:
                    setup.apply(setup.plan(tmp_path / f"{name}-bb", client, client))
            return tmp_path / f"{name}-bb"

        def shelves(self, *refs, shelf="get"):
            by = {r["id"]: r for r in self.rows}
            return {"connect": [], "get": [], "handy": [], "gaps": [],
                    shelf: [needs._item(by[r], "install" if by[r]["kind"] == "candidate" else "connect") for r in refs]}

        def connect(self, companion, ref, **more):
            return kit.connect(self.state, companion, ref, self.shelves(ref, **more), self.rows)

        def disconnect(self, companion, ref):
            return kit.disconnect(self.state, companion, ref, self.shelves(ref), self.rows)

        def look(self, companion, *refs, **more):
            return kit.overview(self.state, companion, self.shelves(*refs, **more), self.rows)["items"]

    return World()


def everything(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()
            and "buildbible-backup" not in p.name}


def journal(companion):
    path = companion / "events" / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def test_skills_of_the_pinned_commit_reach_both_agents_and_are_taken_back(world):
    companion = world.project("app")
    before = everything(world.home)
    # the source has moved on since: only the pinned version may come
    (world.source / "skills/a/SKILL.md").write_text("новее\n", encoding="utf-8")
    git(world.source, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "two")

    item, = world.look(companion, "candidate:pack")
    assert not item["on"] and item["problem"] is None and item["does"][:3] == ["скопирует навыков: 2", "кому: Claude Code, Codex во всех проектах", "навыки: a, b"]
    assert item["runs"] == "скрипт" and item["leaves"] is False
    assert everything(world.home) == before and not (companion / kit.KIT).exists(), "looking changes nothing"

    item = world.connect(companion, "candidate:pack")
    assert item["on"] and item["check"]["ok"] is True, item
    assert item["check"]["said"] == "Claude Code: навыки на месте: 2. Codex: видит навыки: 2"
    assert item["scripts"] == ["a/run.py"], "the owner sees what can be run"
    for folder in (".claude/skills", ".agents/skills"):
        assert (world.home / folder / "a/SKILL.md").read_text(encoding="utf-8") == "---\nname: a\n---\n"
        mark = json.loads((world.home / folder / "a" / kit.MARKER).read_text(encoding="utf-8"))
        assert (mark["candidate"], mark["commit"], mark["path"]) == ("pack", world.candidates["pack"]["commit"], "skills/a")
        assert not (world.home / folder / "other").exists()
    assert "TOOL Набор" in render_compact(build_brief(companion)), "the agent learns of it"
    assert journal(companion)[-1]["kind"] == "kit_connected"
    from buildbible.onboarding.agent_entry import project_entry
    seen = project_entry(companion, "claude")["connected_tools"]
    assert seen["count"] == 1 and seen["items"][0]["last_check_ok"] is True
    assert "connected_tools" not in project_entry(companion, "claude", discovery_only=True)

    installed = everything(world.home)
    events = len(journal(companion))
    assert world.connect(companion, "candidate:pack")["check"]["ok"] is True
    assert everything(world.home) == installed and len(journal(companion)) == events, "a second press only asks again"

    cache = world.home / ".claude/skills/a/__pycache__"  # an agent ran the skill's script
    cache.mkdir()
    (cache / "run.pyc").write_bytes(b"x")
    done = world.disconnect(companion, "candidate:pack")
    assert done["left"] == [] and done["item"]["on"] is False
    assert everything(world.home) == before, "exactly as it was"
    assert journal(companion)[-1]["kind"] == "kit_disconnected" and "TOOL" not in render_compact(build_brief(companion))


def test_a_shared_skill_goes_with_the_last_project_that_needs_it(world):
    one, two = world.project("one"), world.project("two")
    world.connect(one, "candidate:pack")
    # the other project sees it as a skill of this computer
    world.rows = [*world.rows, machine_tools._row("a", "a", "skill", "on_pc", clients=["claude", "codex"])]
    ready = world.connect(two, "skill:a", shelf="connect")
    assert ready["check"] == {**ready["check"], "ok": True, "said": "есть у: Claude Code, Codex"}
    left = world.disconnect(one, "candidate:pack")["left"]
    assert left == ["Codex: навык «a» нужен и другим проектам, он оставлен", "Claude Code: навык «a» нужен и другим проектам, он оставлен"]
    skills = world.home / ".claude" / "skills"
    assert (skills / "a").is_dir() and not (skills / "b").exists()
    kit.disconnect(world.state, two, "skill:a", world.shelves("skill:a", shelf="connect"), world.rows)
    assert not (skills / "a").exists() and json.loads((world.state / kit.SHARED).read_text(encoding="utf-8")) == {}


def test_somebody_elses_skill_and_a_changed_one_are_not_touched(world):
    companion = world.project("app")
    own = world.home / ".claude" / "skills" / "a" / "SKILL.md"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text("мой навык", encoding="utf-8")
    item = world.connect(companion, "candidate:pack")
    assert item["notes"] == ["Claude Code: навык «a» у вас уже свой, он не тронут"] and own.read_text(encoding="utf-8") == "мой навык"
    changed = world.home / ".agents" / "skills" / "b" / "SKILL.md"
    changed.write_text("поправил под себя", encoding="utf-8")
    left = world.disconnect(companion, "candidate:pack")["left"]
    assert left == ["Codex: навык «b» изменён после установки, папка оставлена"]
    assert changed.is_file() and own.is_file() and not (world.home / ".agents/skills/a").exists()


@pytest.mark.parametrize("linked", [".agents", ".agents/skills"])
def test_the_folder_of_skills_may_be_a_link(world, linked):
    companion = world.project("app")
    agents, elsewhere = world.home / linked, world.tmp / "elsewhere" / "deep"
    elsewhere.parent.mkdir()
    agents.rename(elsewhere)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(elsewhere), str(agents))
    else:
        agents.symlink_to(elsewhere, target_is_directory=True)
    item = world.connect(companion, "candidate:pack")
    there = elsewhere / "skills" if linked == ".agents" else elsewhere
    assert item["check"]["ok"] is True and (there / "a/SKILL.md").is_file(), item["check"]
    assert world.disconnect(companion, "candidate:pack")["left"] == [] and not (there / "a").exists()
    assert not list(world.tmp.rglob(".bb-skill-*")), "nothing temporary is left beside it"


@pytest.mark.parametrize("change, words", [
    ({"commit": "1" * 40}, "закреплённую версию 111111111111"),
    ({"install": {"skills": ["skills/a", "skills/no-such"]}}, "нет нужных папок"),
])
def test_a_source_without_the_pinned_version_installs_nothing(world, change, words):
    companion = world.project("app")
    before = everything(world.home)
    world.candidates["pack"].update(change)
    with pytest.raises(ValueError, match=words):
        world.connect(companion, "candidate:pack")
    assert everything(world.home) == before and not (companion / kit.KIT).exists()


def test_a_server_is_asked_first_then_given_to_both_agents_and_taken_back(world):
    world.config.parent.mkdir(parents=True, exist_ok=True)
    world.config.write_bytes('# мои настройки\r\nmodel = "x"\r\n\r\n[mcp_servers.other]\r\ncommand = "y"\r\n'.encode("utf-8"))
    companion = world.project("app")
    config, state = world.config.read_bytes(), json.loads((world.home / ".claude.json").read_text(encoding="utf-8"))
    item, = world.look(companion, "candidate:plug")
    assert item["leaves"] is True and item["does"][1] == "кому: Claude Code только в этом проекте, Codex во всех проектах"

    item = world.connect(companion, "candidate:plug")
    assert item["check"]["ok"] is True and item["check"]["said"] == "Claude Code: отвечает. Codex: отвечает, инструментов: 2"
    now = kit.tomllib.loads(world.config.read_text(encoding="utf-8"))["mcp_servers"]
    assert set(now) == {"other", "buildbible-app", "plug"} and now["plug"]["args"][-1].endswith("server.py")
    local = json.loads((world.home / ".claude.json").read_text(encoding="utf-8"))
    assert "plug" not in local.get("mcpServers", {}) and [n for p in local["projects"].values() for n in p["mcpServers"]] == ["buildbible-app", "plug"]

    assert world.disconnect(companion, "candidate:plug")["left"] == []
    assert world.config.read_bytes() == config, "byte for byte, line ends included"
    assert json.loads((world.home / ".claude.json").read_text(encoding="utf-8")) == state


def _dies_saying(words):
    """A server that writes its complaint in UTF-8 and ends: the code page of a system may lack these letters."""
    return f"import sys; sys.stderr.buffer.write({words!r}.encode()); sys.exit(1)"


@pytest.mark.parametrize("script, words", [(_dies_saying("нет ключа доступа"), "не ответил: нет ключа доступа"),
                                            (_dies_saying(ascii("нет ключа")[1:-1]), "не ответил: нет ключа"),
                                            ("import time; time.sleep(60)", "не ответил за 3 с")])
def test_a_silent_server_changes_no_settings(world, monkeypatch, script, words):
    companion = world.project("app")
    before = everything(world.home)
    monkeypatch.setattr(kit, "START_TIMEOUT", 3.0)
    world.candidates["plug"]["install"]["mcp"]["args"] = ["-c", script]
    with pytest.raises(ValueError, match=words):
        world.connect(companion, "candidate:plug")
    assert everything(world.home) == before and not (companion / kit.KIT).exists()


def test_half_a_connection_is_rolled_back(world):
    """The second agent's settings cannot be read: the first one does not keep the server either."""
    companion = world.project("app")
    state = (world.home / ".claude.json").read_text(encoding="utf-8")
    real = setup.server_action

    def broken(client, *args):
        if client == "codex":
            raise ValueError("настройки не читаются")
        return real(client, *args)

    setup.server_action = broken
    try:
        with pytest.raises(ValueError, match="настройки не читаются"):
            world.connect(companion, "candidate:plug")
    finally:
        setup.server_action = real
    assert json.loads((world.home / ".claude.json").read_text(encoding="utf-8")) == json.loads(state)
    assert not (companion / kit.KIT).exists()


def servers_of(world):
    """Who has the server «plug» now: the projects of the first client and the common settings of the second."""
    local = json.loads((world.home / ".claude.json").read_text(encoding="utf-8")).get("projects", {})
    common = kit.tomllib.loads(world.config.read_text(encoding="utf-8")).get("mcp_servers", {})
    return sorted([*(k.rsplit("/", 1)[-1] for k, v in local.items() if "plug" in v.get("mcpServers", {})), *(["codex"] if "plug" in common else [])])


def take_out(world, client):
    if client == "codex":
        world.config.write_text(setup._without_table(world.config.read_text(encoding="utf-8"), "[mcp_servers.plug]"), encoding="utf-8")
        return
    state = json.loads((world.home / ".claude.json").read_text(encoding="utf-8"))
    for folder in state["projects"].values():
        folder["mcpServers"].pop("plug", None)
    (world.home / ".claude.json").write_text(json.dumps(state), encoding="utf-8")


@pytest.mark.parametrize("client", ["claude", "codex"])
def test_what_was_taken_out_by_hand_is_put_back_and_the_rest_is_remembered(world, monkeypatch, client):
    companion = world.project("app")
    world.connect(companion, "candidate:plug")
    take_out(world, client)
    assert len(servers_of(world)) == 1
    item, = world.look(companion, "candidate:plug")
    assert not item["on"] and item["lost"]

    # the server does not answer this time: what still works stays
    good = world.candidates["plug"]["install"]["mcp"]["args"]
    world.candidates["plug"]["install"]["mcp"]["args"] = ["-c", _dies_saying("сломан")]
    with pytest.raises(ValueError, match="сломан"):
        world.connect(companion, "candidate:plug")
    assert len(servers_of(world)) == 1
    world.candidates["plug"]["install"]["mcp"]["args"] = good

    item = world.connect(companion, "candidate:plug")
    assert item["on"] and item["check"]["ok"] is True and item["notes"] == [], item
    assert servers_of(world) == ["app", "codex"]
    assert world.disconnect(companion, "candidate:plug")["left"] == [] and servers_of(world) == []


def test_what_the_owner_added_to_a_server_is_not_thrown_away(world):
    one, two = world.project("one"), world.project("two")
    world.connect(one, "candidate:plug")
    text = world.config.read_text(encoding="utf-8")
    world.config.write_text(text + '\n[mcp_servers.plug.env]\nKEY = "secret-of-the-owner"\n', encoding="utf-8")
    world.connect(two, "candidate:plug")  # shares it as it is now
    assert "нужен и другим проектам" in world.disconnect(one, "candidate:plug")["left"][0]
    assert world.disconnect(two, "candidate:plug")["left"] == ["Codex: сервер «plug» изменён после подключения, он оставлен"]
    assert "secret-of-the-owner" in world.config.read_text(encoding="utf-8")
    for path in (one / kit.KIT, two / kit.KIT, world.state / kit.SHARED, *[c / "events/events.jsonl" for c in (one, two)]):
        assert "secret-of-the-owner" not in path.read_text(encoding="utf-8"), path


def test_the_next_project_gets_the_server_the_first_client_keeps_per_project(world):
    one, two = world.project("one"), world.project("two")
    world.connect(one, "candidate:plug")
    # by now the registry of the computer knows it as a server of the second client
    world.rows = [*world.rows, machine_tools._row("plug", "plug", "mcp", "configured", clients=["codex"])]
    item, = world.look(two, "mcp:plug", shelf="connect")
    assert item["does"][:2] == ["уже есть у: Codex", "добавит: Claude Code только в этом проекте"] and item["leaves"] is True
    item = kit.connect(world.state, two, "mcp:plug", world.shelves("mcp:plug", shelf="connect"), world.rows)
    assert item["check"]["ok"] is True and "Нет у" not in item["check"]["said"], item["check"]
    assert servers_of(world) == ["codex", "one", "two"]
    kit.disconnect(world.state, two, "mcp:plug", world.shelves("mcp:plug", shelf="connect"), world.rows)
    assert servers_of(world) == ["codex", "one"]
    # refused by the owner: it is not installed by a side door either
    world.rows = [{**r, "decision": "not_needed"} if r["id"] == "candidate:plug" else r for r in world.rows]
    assert world.look(two, "mcp:plug", shelf="connect")[0]["does"] == ["уже есть у: Codex. Нет у: Claude Code"]


def test_a_project_taken_off_the_list_holds_nothing(world):
    one, two = world.project("one"), world.project("two")
    world.connect(one, "candidate:pack")
    world.connect(two, "candidate:pack")
    disconnect_project("two", db_path=world.state / "bb.db")
    assert world.disconnect(one, "candidate:pack")["left"] == []
    assert not (world.home / ".claude/skills/a").exists()


def test_files_that_cannot_be_read_are_not_taken_for_empty_ones(world):
    companion = world.project("app")
    world.connect(companion, "candidate:plug")
    good = world.config.read_bytes()
    world.config.write_bytes(good + b"\n= broken")
    with pytest.raises(ValueError, match="config.toml не читается"):
        world.disconnect(companion, "candidate:plug")
    with pytest.raises(ValueError, match="config.toml не читается"):
        world.connect(companion, "candidate:plug")
    world.config.write_bytes(good)
    shared = world.state / kit.SHARED
    kept = shared.read_bytes()
    shared.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="installed.json не читается"):
        world.disconnect(companion, "candidate:plug")
    shared.write_bytes(kept)
    assert world.disconnect(companion, "candidate:plug")["left"] == [] and servers_of(world) == []


def test_a_kit_that_cannot_be_written_leaves_nothing_installed(world, monkeypatch):
    companion = world.project("app")
    before = everything(world.home)
    real = kit._write_json

    def busy(path, data):
        if path.name == "kit.json":
            raise PermissionError("занят")
        real(path, data)

    monkeypatch.setattr(kit, "_write_json", busy)
    with pytest.raises(ValueError, match="занят"):
        world.connect(companion, "candidate:pack")
    assert everything(world.home) == before


def test_a_busy_folder_of_a_skill_stays_whole(world, monkeypatch):
    companion = world.project("app")
    world.connect(companion, "candidate:pack")
    installed, real = everything(world.home), os.replace

    def busy(source, target):
        if kit.Path(source).name == "a" and ".bb-skill-" in str(target):
            raise PermissionError("занят")
        real(source, target)

    monkeypatch.setattr(os, "replace", busy)
    with pytest.raises(ValueError, match="папка навыка «a» занята"):
        world.disconnect(companion, "candidate:pack")
    assert {k: v for k, v in installed.items() if "/a/" in k}.items() <= everything(world.home).items()
    monkeypatch.setattr(os, "replace", real)
    assert world.disconnect(companion, "candidate:pack")["left"] == [] and not (world.home / ".claude/skills/a").exists()

    # a newer version that does not get into its place: the one that was there comes back
    world.connect(companion, "candidate:pack")
    (world.source / "skills/a/SKILL.md").write_text("новее\n", encoding="utf-8")
    git(world.source, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "two")
    world.candidates["pack"]["commit"] = git(world.source, "rev-parse", "HEAD")

    def stuck(source, target):
        if kit.Path(source).name == "a" and ".bb-skill-" in str(source):
            raise PermissionError("занят")
        real(source, target)

    monkeypatch.setattr(os, "replace", stuck)
    with pytest.raises(ValueError, match="занят"):
        world.connect(world.project("two"), "candidate:pack")
    assert (world.home / ".claude/skills/a/SKILL.md").read_text(encoding="utf-8") == "---\nname: a\n---\n"


def test_the_clients_own_word_decides_whether_it_works(world, monkeypatch):
    companion = world.project("app")
    monkeypatch.setenv("FAKE_HIDDEN", "b")
    item = world.connect(companion, "candidate:pack")
    assert item["on"] and item["check"]["ok"] is False and "Codex: не видит навыки: b" in item["check"]["said"]
    monkeypatch.setenv("FAKE_SILENT", "plug")
    item = world.connect(companion, "candidate:plug")
    assert item["check"]["ok"] is False and "Claude Code: Failed to connect" in item["check"]["said"]
    assert "[не отвечает]" in render_compact(build_brief(companion))
    assert kit.summary(companion, world.shelves("candidate:pack", "candidate:plug")) == {"chosen": 2, "connected": 2, "silent": 2}
    # taken out of the settings past BuildBible: it is offered again
    world.config.write_text("", encoding="utf-8")
    item = next(i for i in world.look(companion, "candidate:plug") if i["ref"] == "candidate:plug")
    assert not item["on"] and item["lost"]


def test_a_program_appears_on_the_projects_page_and_leaves_it(world, monkeypatch):
    companion = world.project("app", connect=False)
    program = world.tmp / "program.exe"
    program.write_text("", encoding="utf-8")
    entry = {"title": "Программа", "kind": "program", "gives": "считает", "find": {}, "start": {"argv": ["{path}"]}}
    monkeypatch.setattr(kit.services.programs, "load", lambda *a: {"prog": entry})
    monkeypatch.setattr(kit.services.programs, "find", lambda *a, **k: str(program))
    world.rows = [machine_tools._row("prog", "Программа", "program", "on_pc", catalog_id="prog")]
    before = services._load(world.state)
    item = world.connect(companion, "program:prog", shelf="connect")
    assert item["check"]["ok"] is True and "запускается со страницы проекта" in item["check"]["said"]
    assert services.registered(world.state)["prog"]["projects"] == ["app"]
    program.unlink()
    assert "нет на диске" in world.connect(companion, "program:prog", shelf="connect")["check"]["said"]
    kit.disconnect(world.state, companion, "program:prog", world.shelves("program:prog", shelf="connect"), world.rows)
    assert services._load(world.state).get("services", {}) == before.get("services", {})


def test_a_program_the_owner_registered_himself_is_not_deleted(world, monkeypatch):
    companion = world.project("app", connect=False)
    program = world.tmp / "program.exe"
    program.write_text("", encoding="utf-8")
    services.add(world.state, "mine", {"title": "Моя", "kind": "program", "projects": ["other"], "start": {"argv": [str(program)]}})
    row = machine_tools._row("mine", "Моя", "service", "on_pc")
    monkeypatch.setattr(kit, "_entries", lambda place, row: {"mine": services.registered(place.state_dir)["mine"]})
    world.rows = [row]
    assert world.connect(companion, "service:mine", shelf="connect")["on"]
    services.unbind(world.state, "mine", "other")
    left = kit.disconnect(world.state, companion, "service:mine", world.shelves("service:mine", shelf="connect"), world.rows)["left"]
    assert "её запись сделали вы" in left[0] and "mine" in services.registered(world.state)


def test_what_is_here_for_everybody_is_only_checked_and_written_down(world):
    companion = world.project("app")
    before, events = everything(world.home), len(journal(companion))
    world.rows = [machine_tools._row("git", "git", "command", "on_pc"), machine_tools._row("no-such-command", "нет", "command", "on_pc"),
                  machine_tools._row("lonely", "Одинокий", "mcp", "configured", clients=["vscode"])]
    assert world.connect(companion, "command:git", shelf="connect")["check"] == {**world.look(companion, "command:git", shelf="connect")[0]["check"],
                                                                                  "ok": True, "said": "установлена"}
    assert world.connect(companion, "command:no-such-command", shelf="connect")["check"]["ok"] is False
    with pytest.raises(ValueError, match="у агентов этого проекта его нет"):
        world.connect(companion, "mcp:lonely", shelf="connect")
    assert everything(world.home) == before and len(journal(companion)) == events


def test_only_what_the_project_needs_can_be_connected(world):
    companion = world.project("app")
    with pytest.raises(ValueError, match="нет среди нужных"):
        kit.connect(world.state, companion, "candidate:pack", world.shelves("candidate:plug"), world.rows)
    with pytest.raises(ValueError, match="не подключён"):
        world.disconnect(companion, "candidate:pack")
    world.rows = machine_tools.candidate_rows(world.candidates.values(), {"pack": {"decision": "not_needed", "reason": "нет"}}, {}, {})
    assert needs.shelves([{"need": "раз"}], world.rows)["get"] == [], "a refused candidate is on no shelf"


def test_the_studio_shows_connects_and_takes_back(world, monkeypatch):
    companion = world.project("app")
    monkeypatch.setattr(needs, "find", lambda name: None)  # the needs of this test are not in the dictionary
    monkeypatch.setattr(machine_tools, "fresh", lambda *a, **k: {"tools": world.rows})
    app = create_app(db_path=world.state / "bb.db")
    client = owner_client(app)
    (companion / "studio").mkdir(exist_ok=True)
    real = wizard._existing_page

    def page(*args, **more):
        state, spec = real(*args, **more)
        state["assembled"]["shelves"] = world.shelves("candidate:pack", "candidate:plug")
        return state, spec

    monkeypatch.setattr(wizard, "_existing_page", page)
    base = "/api/connected/app/kit"
    assert TestClient(app).get(base).status_code == 401 and TestClient(app).post(f"{base}/connect", json={"ref": "candidate:pack"}).status_code in (401, 403)
    seen = client.get(base).json()
    assert seen["agents"] == "Claude Code, Codex" and [i["ref"] for i in seen["items"]] == ["candidate:pack", "candidate:plug"]
    assert client.post(f"{base}/connect", json={"ref": "candidate:other"}).status_code == 422
    assert client.post(f"{base}/connect", json={"ref": "candidate:pack", "command": "x"}).status_code == 422, "no command arrives from outside"
    item = client.post(f"{base}/connect", json={"ref": "candidate:pack"}).json()["item"]
    assert item["on"] and item["check"]["ok"]
    shelf = client.post("/api/connected/app/wizard/step", json={"keep_route": True}).json()["assembled"]["shelves"]["get"]
    assert [bool(i.get("connected")) for i in shelf] == [True, False], "the wizard's page knows it too"
    assert client.get("/api/connected/app").json()["tools_summary"] is None, "nothing is counted before the wizard was finished"
    client.post("/api/connected/app/wizard/apply", json={"keep_route": True, "configure_kit": True})
    assert client.get("/api/connected/app").json()["tools_summary"] == {"chosen": 2, "connected": 1, "silent": 0}
    assert client.post(f"{base}/disconnect", json={"ref": "candidate:pack"}).json()["left"] == []
    assert [i["on"] for i in client.get(base).json()["items"]] == [False, False]


@pytest.mark.parametrize("status, ok", [("✔ Connected", True), ("✘ Failed to connect", False), ("Disconnected", False),
                                        ("Not connected", False), ("! Needs authentication", False)])
def test_the_words_of_the_client_about_a_server(monkeypatch, tmp_path, status, ok):
    monkeypatch.setattr(setup, "run_client", lambda *a, **k: (0, f"x:\n  Scope: local\n  Status: {status}\n"))
    assert setup.sees_server("claude", "x", tmp_path) == (ok, status)


def test_a_table_is_cut_out_of_the_settings_without_touching_the_rest():
    text = 'a = 1\n\n[mcp_servers.x]\ncommand = "c"\n\n[mcp_servers.x.env]\nK = "v"\n\n[mcp_servers.y]\ncommand = "d"\n'
    assert setup._without_table(text, "[mcp_servers.x]") == 'a = 1\n\n[mcp_servers.y]\ncommand = "d"\n'
    assert setup._without_table(text, "[mcp_servers.z]") == text
    commented = '[mcp_servers.x]\ncommand = "c"\n\n# про y\n[mcp_servers.y]\ncommand = "d"\n'
    assert setup._without_table(commented, "[mcp_servers.x]") == '\n# про y\n[mcp_servers.y]\ncommand = "d"\n', "a comment stays with its table"
    with pytest.raises(ValueError, match="не вырезать"):  # the next line only looks like a table
        setup._without_table('[mcp_servers.x]\ncommand = "c"\nb = """\n[not a table]\n"""\n', "[mcp_servers.x]")


@pytest.mark.parametrize("one_moment", [False, True])
def test_copies_of_settings_do_not_pile_up(tmp_path, monkeypatch, one_moment):
    """Also when the clock did not move between the changes: a copy never takes the place of another."""
    if one_moment:
        now = datetime.now(timezone.utc)
        monkeypatch.setattr(setup, "datetime", type("Clock", (), {"now": staticmethod(lambda tz=None: now)}))
    path = tmp_path / "config.toml"
    for n in range(6):
        path.write_text(str(n), encoding="utf-8")
        setup.apply({"actions": [{"kind": "file", "what": "x", "path": str(path), "content": str(n + 1), "backup": True}]})
    kept = sorted(p.read_text(encoding="utf-8") for p in tmp_path.glob("config.toml.buildbible-backup-*"))
    assert kept == ["0", "4", "5"], "the first one and the two latest"
