"""One base of the agents' skills (V-111, part 6): the copies of a skill in the agents' folders, the main copy,
bringing the others to it with the replaced ones kept, putting them back; the short catalog for agents.

Every test works in the fake home of conftest (``_fake_agent_home``); nothing touches the real skill folders.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from buildbible.onboarding import agent_setup, machine_tools, skill_base
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route, pc_owner_route
from conftest import owner_client
from test_mcp_server import _project, _session_run, _text

SRC = Path(__file__).resolve().parents[1] / "src"


def _skill(root: Path, name: str, text: str, extra: dict | None = None, age: float = 0) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {text}\n---\n\n{text}\n", encoding="utf-8")
    for rel, body in (extra or {}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(body, encoding="utf-8")
    if age:
        moment = time.time() - age
        for path in folder.rglob("*"):
            os.utime(path, (moment, moment))
    return folder


def _link(target: Path, link: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


@pytest.fixture
def home(_fake_agent_home):
    return Path(_fake_agent_home)


def _view(state: Path, name: str) -> dict:
    return skill_base.listing(state, name=name)["skills"][0]


def test_copies_differ_the_newest_is_main_and_one_copy_is_not_compared(home, tmp_path):
    claude, agents = home / ".claude" / "skills", home / ".agents" / "skills"
    _skill(claude, "alpha", "старая правка", {"notes/a.md": "старое"}, age=3600)
    _skill(agents, "alpha", "свежая правка")
    _skill(claude, "beta", "одна копия")
    _skill(claude, "gamma", "одинаковые")
    _skill(agents, "gamma", "одинаковые")
    found = skill_base.listing(tmp_path / "state")
    by = {s["name"]: s for s in found["skills"]}
    assert (found["total"], found["several"], found["diverged"]) == (3, 2, 1)
    alpha = by["alpha"]
    assert alpha["diverged"] and alpha["main"] == "~/.agents/skills/alpha" and not alpha["chosen"]
    assert alpha["description"] and {c["where"]: c["same"] for c in alpha["copies"]} == {
        "~/.claude/skills/alpha": False, "~/.agents/skills/alpha": True}
    assert not by["gamma"]["diverged"] and not by["beta"]["diverged"] and len(by["beta"]["copies"]) == 1


def test_owner_picks_the_main_copy_brings_the_others_to_it_and_can_put_them_back(home, tmp_path):
    state = tmp_path / "state"
    claude, agents, codex = home / ".claude" / "skills", home / ".agents" / "skills", home / ".codex" / "skills"
    _skill(claude, "alpha", "правка владельца", {"refs/guide.md": "главное"}, age=3600)
    _skill(agents, "alpha", "чужая правка", {"refs/guide.md": "иное", "junk.txt": "лишнее"})
    _link(agents / "alpha", codex / "alpha")  # the same folder seen twice: never written on its own
    view = _view(state, "alpha")
    assert [c.get("same_as") for c in view["copies"]] == [None, None, "~/.agents/skills/alpha"]

    with pytest.raises(ValueError):
        skill_base.choose(state, "alpha", "~/.codex/skills/alpha")  # a link is not a copy of its own
    view = skill_base.choose(state, "alpha", "~/.claude/skills/alpha")
    assert view["main"] == "~/.claude/skills/alpha" and view["chosen"] and view["diverged"]
    assert (agents / "alpha" / "junk.txt").is_file(), "choosing copies nothing"

    view = skill_base.unify(state, "alpha")
    assert not view["diverged"] and len(view["backups"]) == 1
    assert (agents / "alpha" / "refs" / "guide.md").read_text(encoding="utf-8") == "главное"
    assert not (agents / "alpha" / "junk.txt").exists()
    assert (codex / "alpha" / "refs" / "guide.md").read_text(encoding="utf-8") == "главное"
    assert (agents / "alpha").is_dir() and not skill_base._linked(agents / "alpha")
    kept = view["backups"][0]
    assert kept["copies"] == ["~/.agents/skills/alpha"]

    view = skill_base.restore(state, "alpha", kept["stamp"])
    assert view["diverged"]
    assert (agents / "alpha" / "junk.txt").read_text(encoding="utf-8") == "лишнее"
    assert (agents / "alpha" / "refs" / "guide.md").read_text(encoding="utf-8") == "иное"
    assert (claude / "alpha" / "refs" / "guide.md").read_text(encoding="utf-8") == "главное"

    for bad in ("../x", "2026", ""):
        with pytest.raises(ValueError):
            skill_base.restore(state, "alpha", bad)
    with pytest.raises(ValueError):
        skill_base.unify(state, "nope")


def test_only_the_last_three_bringings_are_kept(home, tmp_path):
    state = tmp_path / "state"
    claude, agents = home / ".claude" / "skills", home / ".agents" / "skills"
    _skill(claude, "alpha", "главная", age=3600)
    for n in range(5):
        _skill(agents, "alpha", f"разошлась {n}")
        skill_base.unify(state, "alpha", "~/.claude/skills/alpha")
    view = _view(state, "alpha")
    assert len(view["backups"]) == skill_base.KEEP
    assert len(list((state / "skill-backups" / "alpha").iterdir())) == skill_base.KEEP
    assert view["main"] == "~/.claude/skills/alpha", "bringing to a copy makes it the main one"


def test_buildbible_own_skill_comes_from_its_source(home, tmp_path):
    state = tmp_path / "state"
    source = agent_setup.SKILLS_DIR / "buildbible-task" / "SKILL.md"
    claude = home / ".claude" / "skills" / "buildbible-task"
    claude.mkdir(parents=True)
    (claude / "SKILL.md").write_text("---\nname: buildbible-task\ndescription: старая\n---\n", encoding="utf-8")
    view = _view(state, "buildbible-task")
    assert view["own"] and view["main"] == "buildbible" and view["diverged"]
    with pytest.raises(ValueError):
        skill_base.choose(state, "buildbible-task", "~/.claude/skills/buildbible-task")
    view = skill_base.unify(state, "buildbible-task")
    assert not view["diverged"]
    assert (claude / "SKILL.md").read_text(encoding="utf-8") == agent_setup._skill_copy(source)
    assert skill_base.read("buildbible-task").startswith(agent_setup._skill_copy(source)[:40])


def test_agents_get_a_short_catalog_and_read_one_skill(home, tmp_path):
    claude = home / ".claude" / "skills"
    _skill(claude, "alpha", "резать видео на кадры", {"refs/how.md": "подробно"})
    _skill(claude, "beta", "считать налоги")
    text = skill_base.catalog("видео", [{"name": "bb", "clients": ["claude"]}])
    assert "alpha — резать видео на кадры [claude]" in text and "beta" not in text
    assert "MCP 1" in text and "bb [claude]" in text
    full = skill_base.read("alpha")
    assert "резать видео" in full and "refs/how.md" in full
    assert skill_base.read("alpha", "refs/how.md") == "подробно"
    for bad in ("../beta/SKILL.md", "nope.md"):
        with pytest.raises(ValueError):
            skill_base.read("alpha", bad)
    with pytest.raises(ValueError):
        skill_base.read("../alpha")


def test_routes_are_owner_only_and_reach_the_pc_from_outside(home, tmp_path):
    claude, agents = home / ".claude" / "skills", home / ".agents" / "skills"
    _skill(claude, "alpha", "одна", age=3600)
    _skill(agents, "alpha", "другая")
    app = create_app(tmp_path / "state" / "bb.db")
    from fastapi.testclient import TestClient
    assert TestClient(app).get("/api/machine/skills").status_code in (401, 403)
    owner = owner_client(app)
    listed = owner.get("/api/machine/skills").json()
    assert listed["diverged"] == 1
    assert owner.get("/api/machine/skills/alpha").json()["main"] == "~/.agents/skills/alpha"
    assert owner.get("/api/machine/skills/nope").status_code == 404
    picked = owner.post("/api/machine/skills/alpha/main", json={"where": "~/.claude/skills/alpha"})
    assert picked.status_code == 200 and picked.json()["chosen"]
    assert owner.post("/api/machine/skills/alpha/main", json={"where": "~/nowhere"}).status_code == 422
    done = owner.post("/api/machine/skills/alpha/unify", json={}).json()
    assert not done["diverged"] and (agents / "alpha" / "SKILL.md").read_text(encoding="utf-8").count("одна")
    back = owner.post("/api/machine/skills/alpha/restore", json={"stamp": done["backups"][0]["stamp"]})
    assert back.status_code == 200 and back.json()["diverged"]
    assert owner.post("/api/machine/skills/alpha/restore", json={"stamp": "x"}).status_code == 422
    assert "/api/machine/skills" in owner.get("/static/machine-tools.js").text

    assert pc_owner_route("GET", "/api/machine/skills") and pc_owner_route("GET", "/api/machine/skills/alpha")
    for verb in ("main", "unify", "restore"):
        assert pc_owner_route("POST", f"/api/machine/skills/alpha/{verb}")
    assert not pc_owner_route("POST", "/api/machine/skills/../x/unify")
    assert not owner_route("GET", "/api/machine/skills")


def test_cli_lists_and_brings_copies(home, tmp_path):
    claude, agents = home / ".claude" / "skills", home / ".agents" / "skills"
    _skill(claude, "alpha", "одна", age=3600)
    _skill(agents, "alpha", "другая")
    env = dict(os.environ, BUILDBIBLE_STATE_DIR=str(tmp_path / "state"), PYTHONPATH=str(SRC), PYTHONIOENCODING="utf-8")

    def cli(*args):
        return subprocess.run([sys.executable, "-m", "buildbible.cli", "skills", *args],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    _skill(claude, "beta", "одна копия")
    out = cli("list", "--diverged")
    assert out.returncode == 0, out.stderr
    assert "beta" not in out.stdout
    assert [s["name"] for s in json.loads(cli("list", "--diverged", "--json").stdout)["skills"]] == ["alpha"]
    assert "alpha\t2\tрасходятся" in out.stdout and "~/.claude/skills/alpha" in out.stdout
    assert cli("main", "alpha", "~/.claude/skills/alpha").returncode == 0
    out = cli("unify", "alpha")
    assert out.returncode == 0 and "одинаковые" in out.stdout, out.stderr
    assert "одна" in (agents / "alpha" / "SKILL.md").read_text(encoding="utf-8")
    assert json.loads(cli("list", "--json").stdout)["skills"][0]["backups"]
    assert cli("restore", "alpha").returncode != 0


def test_agent_reads_the_catalog_and_one_skill_through_mcp(home, tmp_path):
    _skill(home / ".claude" / "skills", "alpha", "резать видео на кадры")
    companion = _project(tmp_path)

    async def steps(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        listed = _text(await session.call_tool("skill_catalog", {"query": "видео"}))
        full = _text(await session.call_tool("read_skill", {"name": "alpha"}))
        return tools, listed, full
    tools, listed, full = asyncio.run(_session_run(companion, steps))
    assert {"skill_catalog", "read_skill"} <= tools
    assert "alpha — резать видео на кадры" in listed
    assert "name: alpha" in full


def test_a_quoted_description_reads_as_written(home):
    folder = home / ".claude" / "skills" / "quoted"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text('---\nname: quoted\ndescription: "Use for \\"rig this\\" asks"\n---\n', encoding="utf-8")
    other = home / ".claude" / "skills" / "single"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("---\nname: single\ndescription: 'it''s fine'\n---\n", encoding="utf-8")
    text = skill_base.catalog()
    assert 'quoted — Use for "rig this" asks' in text and "single — it's fine" in text


def test_tool_folders_and_outside_links_are_never_written(home, tmp_path):
    state = tmp_path / "state"
    claude, agents, codex = home / ".claude" / "skills", home / ".agents" / "skills", home / ".codex" / "skills"
    _skill(claude, "alpha", "главная", {"refs/a.md": "новое"})
    _skill(agents, "alpha", "старая", {"refs/a.md": "старое", ".git/HEAD": "ref", "refs/.git/x": "вложенный",
                                       "node_modules/m.js": "1"}, age=3600)
    outside = _skill(tmp_path / "repo", "alpha", "рабочая копия владельца", age=7200)
    _link(outside, codex / "alpha")
    skill_base.choose(state, "alpha", "~/.claude/skills/alpha")
    view = skill_base.unify(state, "alpha", "~/.claude/skills/alpha")
    assert (agents / "alpha" / ".git" / "HEAD").read_text(encoding="utf-8") == "ref"
    assert (agents / "alpha" / "refs" / ".git" / "x").is_file() and (agents / "alpha" / "node_modules" / "m.js").is_file()
    assert (agents / "alpha" / "refs" / "a.md").read_text(encoding="utf-8") == "новое"
    assert "рабочая копия владельца" in (outside / "SKILL.md").read_text(encoding="utf-8"), "a link is never written"
    link = next(c for c in view["copies"] if c["where"] == "~/.codex/skills/alpha")
    assert link["link"] and not link["same"] and view["diverged"]
    assert view["backups"][0]["copies"] == ["~/.agents/skills/alpha"]


def test_a_failed_copy_puts_every_copy_back(home, tmp_path, monkeypatch):
    state = tmp_path / "state"
    claude, agents, codex = home / ".claude" / "skills", home / ".agents" / "skills", home / ".codex" / "skills"
    _skill(claude, "alpha", "главная")
    _skill(agents, "alpha", "вторая", age=3600)
    _skill(codex, "alpha", "третья", age=3600)
    real = skill_base._fill
    calls = []

    def flaky(target, source):
        calls.append(target)
        if len(calls) == 2:
            raise RuntimeError("диск занят")
        real(target, source)
    monkeypatch.setattr(skill_base, "_fill", flaky)
    with pytest.raises(ValueError, match="возвращены"):
        skill_base.unify(state, "alpha", "~/.claude/skills/alpha")
    assert "вторая" in (agents / "alpha" / "SKILL.md").read_text(encoding="utf-8")
    assert "третья" in (codex / "alpha" / "SKILL.md").read_text(encoding="utf-8")


def test_restore_keeps_what_it_replaces_and_makes_a_gone_folder_again(home, tmp_path):
    import shutil
    state = tmp_path / "state"
    claude, agents = home / ".claude" / "skills", home / ".agents" / "skills"
    _skill(claude, "alpha", "главная")
    _skill(agents, "alpha", "вторая", age=3600)
    first = skill_base.unify(state, "alpha", "~/.claude/skills/alpha")["backups"][0]["stamp"]
    (agents / "alpha" / "SKILL.md").write_text("---\nname: alpha\ndescription: правка после сведения\n---\n", encoding="utf-8")
    view = skill_base.restore(state, "alpha", first)
    assert "вторая" in (agents / "alpha" / "SKILL.md").read_text(encoding="utf-8")
    kept = [b for b in view["backups"] if b["why"] == "restore"]
    assert kept and kept[0]["copies"] == ["~/.agents/skills/alpha"]
    skill_base.restore(state, "alpha", kept[0]["stamp"])
    assert "правка после сведения" in (agents / "alpha" / "SKILL.md").read_text(encoding="utf-8")
    shutil.rmtree(agents / "alpha")
    view = skill_base.restore(state, "alpha", first)
    assert "вторая" in (agents / "alpha" / "SKILL.md").read_text(encoding="utf-8") and view["skipped"] == []
    broken = state / "skill-backups" / "alpha" / "20000101-000000"
    broken.mkdir()
    skill_base.unify(state, "alpha", "~/.claude/skills/alpha")
    assert not broken.exists(), "a time without its list is removed"


def test_catalog_describes_the_main_copy_and_read_errors_are_plain(home, tmp_path):
    state = tmp_path / "state"
    claude, agents = home / ".claude" / "skills", home / ".agents" / "skills"
    _skill(claude, "alpha", "описание главной", age=3600)
    _skill(agents, "alpha", "описание свежей")
    assert "alpha — описание свежей" in skill_base.catalog(state_dir=state)
    skill_base.choose(state, "alpha", "~/.claude/skills/alpha")
    assert "alpha — описание главной" in skill_base.catalog(state_dir=state)
    assert "описание главной" in skill_base.read("alpha", state_dir=state)
    for bad in ("a\0b", "C:/Windows/win.ini", "/etc/passwd"):
        with pytest.raises(ValueError):
            skill_base.read("alpha", bad, state_dir=state)


SHIPPED = "game-design-architect"


def test_a_skill_shipped_with_buildbible_is_read_without_being_installed(home, tmp_path):
    assert skill_base.library()[SHIPPED] == agent_setup.SKILLS_DIR / SHIPPED
    assert not [name for name in skill_base.library() if name.startswith("buildbible-")]
    listed = skill_base.catalog("механик")
    assert SHIPPED in listed and "[BuildBible]" in listed
    full = skill_base.read(SHIPPED)
    files = [line for line in full.split("FILES\n")[1].splitlines() if line]
    assert "references/gameplay-patterns.md" in files
    for rel in files:
        assert skill_base.read(SHIPPED, rel).strip()
    named = set(re.findall(r"references/[a-z-]+\.md", full.split("FILES\n")[0]))
    assert named == set(files), "what the skill sends to is there, and nothing lies there unnamed"
    row = next(r for r in machine_tools._skills(home) if r["title"] == SHIPPED)
    assert row["buildbible"] and not row.get("clients") and "механик" in row["detail"]
    assert not list(home.rglob(SHIPPED)), "nothing is put into the folders of the programs"
    assert SHIPPED not in [source.parent.name for source in agent_setup.skill_sources()]


def test_the_persons_own_copy_of_a_shipped_skill_comes_first(home, tmp_path):
    _skill(home / ".claude" / "skills", SHIPPED, "мой вариант про механики")
    assert f"{SHIPPED} — мой вариант про механики [claude]" in skill_base.catalog("механики")
    assert "мой вариант" in skill_base.read(SHIPPED)


def test_an_agent_hears_of_the_skill_on_the_stage_it_helps_with(home, tmp_path):
    from buildbible.onboarding.route import set_route
    companion = _project(tmp_path)
    set_route(companion, "owner", "Игра", ["game"])

    async def steps(session):
        route = _text(await session.call_tool("project_route", {}))
        taken = _text(await session.call_tool("take_task", {"task_id": "T1", "stage": "game:mechanic_prototype"}))
        skill = _text(await session.call_tool("read_skill", {"name": SHIPPED}))
        return route, taken, skill
    route, taken, skill = asyncio.run(_session_run(companion, steps))
    vision = next(line for line in route.splitlines() if " game:vision " in line)
    assert f"навык: read_skill({SHIPPED})" in vision
    assert f"Навык для этого этапа: read_skill({SHIPPED})" in taken
    assert "Game Design Architect" in skill


def test_every_skill_a_stage_names_comes_with_buildbible():
    from buildbible.tracks.service import ProductionTracks
    tracks = ProductionTracks()
    named = {name for track in tracks._tracks.values() for name in [*track.skills, *(s for stage in track.stages for s in stage.skills)]}
    assert named and named <= set(skill_base.library())
