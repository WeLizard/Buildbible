"""Connecting an agent client: skills, MCP, hooks in the user's settings, nothing in the product repository."""
import hashlib
import json
import sys

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from buildbible.onboarding import agent_setup as setup
from buildbible.onboarding.adopt import adopt_project


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _adopted(tmp_path):
    product = tmp_path / "app"
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    companion = tmp_path / "app-bb"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def test_claude_setup_keeps_user_settings_and_is_idempotent(tmp_path):
    product, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    _write(home, ".claude/settings.json", json.dumps({"model": "x", "hooks": {"PostToolUse": [
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-own-hook"}]}]}}))
    before = _content(product)

    planned = setup.plan(companion, "claude", "claude", home=home)
    kinds = [a["kind"] for a in planned["actions"]]
    assert kinds.count("file") >= 7 and "command" in kinds  # five skills, settings and hook list
    mcp = next(a for a in planned["actions"] if a["kind"] == "command")
    assert mcp["argv"][:5] == ["claude", "mcp", "add-json", "--scope", "local"] and mcp["cwd"] == str(product.resolve())
    spec = json.loads(mcp["argv"][-1])
    assert spec["type"] == "stdio" and spec["args"][-2:] == ["--agent", "claude"]

    results = setup.apply(planned)
    skills = sorted(p.parent.name for p in (home / ".claude/skills").glob("*/SKILL.md"))
    assert skills == ["buildbible-adopt", "buildbible-contribute", "buildbible-design", "buildbible-session", "buildbible-task"]
    copy = (home / ".claude/skills/buildbible-task/SKILL.md").read_text(encoding="utf-8")
    assert copy.startswith("---") and "Правьте источник" in copy, "front matter first, then the generated marker"
    settings = json.loads((home / ".claude/settings.json").read_text(encoding="utf-8"))
    assert settings["model"] == "x"
    assert [h["command"] for g in settings["hooks"]["PostToolUse"] for h in g["hooks"]] == ["my-own-hook"], \
        "the user's hook stays, and BuildBible runs nothing after every tool call"
    assert set(settings["hooks"]) == {"PostToolUse", "SessionStart", "UserPromptSubmit", "Stop"}
    ours = {h["command"] for event in ("SessionStart", "UserPromptSubmit", "Stop")
            for g in settings["hooks"][event] for h in g["hooks"]}
    assert len(ours) == 1 and "buildbible_entry.py\" hook --agent claude --projects" in next(iter(ours))
    listed = json.loads((home / ".claude/buildbible-hooks.json").read_text(encoding="utf-8"))
    assert listed["agents"] == {"claude": [str(companion.resolve())]}
    assert list((home / ".claude").glob("settings.json.buildbible-backup-*")), "the user's settings are backed up"
    if mcp["available"] is False:
        assert any(r["status"].startswith("нужно выполнить вручную") for r in results)

    again = setup.plan(companion, "claude", "claude", home=home)
    assert next(a for a in again["actions"] if a.get("what", "").startswith("hooks"))["unchanged"] is True
    assert _content(product) == before, "nothing is written into the product"


def test_codex_setup_writes_valid_toml_without_losing_the_user_config(tmp_path):
    _, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    _write(home, ".codex/config.toml", 'model = "gpt"\n\n[mcp_servers.other]\ncommand = "x"\n')
    _write(home, ".codex/hooks.json", json.dumps({"hooks": {"Stop": [
        {"hooks": [{"type": "command", "command": "my-own-hook"}]}]}}))
    planned = setup.plan(companion, "codex", "codex", home=home, python=r"C:\Python\python.exe")
    setup.apply(planned)
    config = tomllib.loads((home / ".codex/config.toml").read_text(encoding="utf-8"))
    assert config["model"] == "gpt" and config["mcp_servers"]["other"]["command"] == "x"
    ours = config["mcp_servers"]["buildbible-app"]
    assert ours["command"] == r"C:\Python\python.exe" and ours["args"][-1] == "codex"
    assert (home / ".agents/skills/buildbible-session/SKILL.md").exists(), "Codex reads user skills here"
    design = home / ".agents/skills/buildbible-design/SKILL.md"
    assert design.read_text(encoding="utf-8") == setup._skill_copy(setup.SKILLS_DIR / "buildbible-design/SKILL.md")
    hooks = json.loads((home / ".codex/hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert hooks["Stop"][0]["hooks"][0]["command"] == "my-own-hook", "the user's own hooks stay"
    assert any("--agent codex" in h["command"] for g in hooks["SessionStart"] for h in g["hooks"])
    assert any("/hooks" in n for n in planned["notes"]), "the owner learns that Codex asks to trust the hook"
    again = setup.plan(companion, "codex", "codex", home=home, python=r"C:\Python\python.exe")
    assert all(a.get("unchanged") for a in again["actions"]), "a second run changes nothing"


def test_codex_skill_in_the_deprecated_folder_is_updated_not_duplicated(tmp_path):
    _, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    _write(home, ".codex/skills/buildbible-task/SKILL.md", "old copy\n")
    setup.apply(setup.plan(companion, "codex", "codex", home=home))
    assert "Правьте источник" in (home / ".codex/skills/buildbible-task/SKILL.md").read_text(encoding="utf-8")
    assert not (home / ".agents/skills/buildbible-task").exists(), "Codex would list the skill twice"
    assert (home / ".agents/skills/buildbible-session/SKILL.md").exists()


def test_codex_home_moves_codex_settings(tmp_path, monkeypatch):
    _, companion = _adopted(tmp_path)
    home, codex_home = tmp_path / "home", tmp_path / "elsewhere"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.delenv("BUILDBIBLE_AGENT_HOME")  # the override would take precedence over CODEX_HOME
    paths = {a["path"] for a in setup.plan(companion, "codex", "codex")["actions"]}
    assert {str(codex_home / "config.toml"), str(codex_home / "hooks.json")} <= paths
    assert str(home / ".agents" / "skills" / "buildbible-task" / "SKILL.md") in paths


def test_setup_refuses_bad_names_and_unknown_clients(tmp_path):
    import pytest
    _, companion = _adopted(tmp_path)
    with pytest.raises(ValueError):
        setup.plan(companion, "x; rm -rf ~", "claude", home=tmp_path)
    with pytest.raises(ValueError):
        setup.plan(companion, "claude", "no-such-client", home=tmp_path)


def test_studio_shows_the_changes_before_connecting(tmp_path, monkeypatch):
    from buildbible.server.app import create_app
    from conftest import owner_client
    product, _ = _adopted(tmp_path)
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("BUILDBIBLE_AGENT_HOME", str(home))
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    plan = client.get("/api/connected/app/agent-setup?client=claude&agent=claude").json()
    assert {c["what"] for c in plan["changes"]} >= {"skill buildbible-task", setup.HOOKS_WHAT, setup.HOOK_LIST_WHAT}
    assert not (home / ".claude").exists(), "showing the plan changes nothing"
    done = client.post("/api/connected/app/agent-setup", json={"client": "claude", "agent": "claude"}).json()
    assert any(r["status"] == "записано" for r in done["results"])
    assert (home / ".claude/skills/buildbible-session/SKILL.md").exists()


def test_agent_settings_work_without_the_launchers_pythonpath(tmp_path):
    """Clients start servers and hooks in their own environment: the entry script finds the package."""
    import os
    import subprocess
    _, companion = _adopted(tmp_path)
    planned = setup.plan(companion, "claude", "claude", home=tmp_path / "home")
    spec = json.loads(next(a for a in planned["actions"] if a["kind"] == "command")["argv"][-1])
    assert spec["args"][0].endswith("buildbible_entry.py")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    hooks = json.loads(next(a for a in planned["actions"] if a["what"].startswith("hooks"))["content"])
    command = hooks["hooks"]["SessionStart"][-1]["hooks"][0]["command"]
    run = subprocess.run(command, shell=True, input='{"hook_event_name": "SessionStart"}', capture_output=True,
                         text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=60)
    assert run.returncode == 0 and "Traceback" not in run.stderr


def _per_project_hooks(client, *companions):
    """Settings as BuildBible wrote them before 14.11.2026: one command per project on four events."""
    hooks = {}
    for companion in companions:
        command = f'"{sys.executable}" "{setup.ENTRY}" hook "{companion}" --agent {client}'
        entry = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
        hooks.setdefault("SessionStart", []).append({"matcher": "startup|resume|compact", **entry})
        hooks.setdefault("UserPromptSubmit", []).append(dict(entry))
        hooks.setdefault("PostToolUse", []).append({"matcher": ".*", **entry})
        hooks.setdefault("Stop", []).append(dict(entry))
    return {"hooks": hooks}


def test_reconnecting_replaces_per_project_hooks_with_one_shared_hook(tmp_path):
    _, companion = _adopted(tmp_path)
    second = tmp_path / "second-bb"
    adopt_project(tmp_path / "app", second, project_id="second", db_path=tmp_path / "bb2.db")
    gone = tmp_path / "moved-away"
    for client, rel in (("claude", ".claude/settings.json"), ("codex", ".codex/hooks.json")):
        home = tmp_path / ("home-" + client)
        old = _per_project_hooks(client, second.resolve(), gone, companion.resolve())
        old["hooks"]["PostToolUse"].insert(0, {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]})
        _write(home, rel, json.dumps(old))  # three projects connected the old way, plus the user's own hook
        planned = setup.plan(companion, client, client, home=home)
        setup.apply(planned)
        merged = json.loads((home / rel).read_text(encoding="utf-8"))["hooks"]
        assert merged["PostToolUse"] == [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]
        ours = [h["command"] for event in ("SessionStart", "UserPromptSubmit", "Stop")
                for g in merged[event] for h in g["hooks"]]
        assert len(ours) == 3 and len(set(ours)) == 1, "one command per event however many projects"
        assert all(len(merged[event]) == 1 for event in ("SessionStart", "UserPromptSubmit", "Stop"))
        listed = json.loads((home / rel).with_name("buildbible-hooks.json").read_text(encoding="utf-8"))
        assert listed["agents"][client] == [str(second.resolve()), str(companion.resolve())], \
            "connected projects are carried over; a companion that no longer exists is not"
        assert setup.hook_companions(ours[0]) == listed["agents"][client]
        assert any("старой схеме" in n for n in planned["notes"]) and any("moved-away" in n for n in planned["notes"])
        assert list((home / rel).parent.glob(f"{(home / rel).name}.buildbible-backup-*")), "backup as before"
        again = setup.plan(companion, client, client, home=home)
        assert all(a["unchanged"] for a in again["actions"] if a.get("what", "").startswith("hooks"))
        assert not again["notes"] or client == "codex"
    assert any("UserPromptSubmit" in n and "Stop" in n for n in planned["notes"] if client == "codex")


def test_a_second_project_joins_the_same_hook_and_other_agents_keep_theirs(tmp_path):
    _, companion = _adopted(tmp_path)
    second = tmp_path / "second-bb"
    adopt_project(tmp_path / "app", second, project_id="second", db_path=tmp_path / "bb2.db")
    home = tmp_path / "home"
    setup.apply(setup.plan(companion, "claude", "claude", home=home))
    settings = (home / ".claude/settings.json").read_text(encoding="utf-8")
    setup.apply(setup.plan(second, "claude", "claude", home=home))
    assert (home / ".claude/settings.json").read_text(encoding="utf-8") == settings, "settings do not grow"
    setup.apply(setup.plan(second, "reviewer", "claude", home=home))
    listed = json.loads((home / ".claude/buildbible-hooks.json").read_text(encoding="utf-8"))["agents"]
    assert listed == {"claude": [str(companion.resolve()), str(second.resolve())], "reviewer": [str(second.resolve())]}
    hooks = json.loads((home / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]
    assert all(len(hooks[event]) == 2 for event in ("SessionStart", "UserPromptSubmit", "Stop")), "one per agent"


def test_the_look_over_names_old_hooks_and_listed_companions_that_are_gone(tmp_path):
    from buildbible.onboarding import machine
    _, companion = _adopted(tmp_path)
    home = tmp_path / "home"
    setup.apply(setup.plan(companion, "claude", "claude", home=home))
    assert machine._hook_findings(home, {}) == []
    list_path = home / ".claude/buildbible-hooks.json"
    listed = json.loads(list_path.read_text(encoding="utf-8"))
    listed["agents"]["claude"].append(str(tmp_path / "vanished"))
    list_path.write_text(json.dumps(listed), encoding="utf-8")
    found = machine._hook_findings(home, {})
    assert len(found) == 1 and "vanished" in found[0]["text"] and found[0]["client"] == "claude"
    _write(home, ".codex/hooks.json", json.dumps(_per_project_hooks("codex", companion.resolve())))
    found = machine._hook_findings(home, {})
    assert any(f["client"] == "codex" and "по-старому" in f["text"] for f in found) and len(found) == 2
