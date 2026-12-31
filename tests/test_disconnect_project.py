"""A person can take a connected project off BuildBible's list — and bring it back.

Nothing on disk is deleted: the product and the companion stay as they are. Only BuildBible's own records
change: the index and the owner's registry of programs. A program recorded only for the project goes with
it unless the owner keeps it as a program shared by all projects.
"""
import hashlib
import json
import sys
from pathlib import Path

import pytest

from buildbible import cli
from buildbible.onboarding import disconnect, jobs, services
from buildbible.onboarding.changes import read_events
from buildbible.server.app import create_app
from conftest import owner_client

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _program(title, projects, argv=None):
    return {"kind": "program", "title": title, "projects": projects,
            "start": {"argv": argv or [sys.executable, "-c", "pass"], "cwd": str(Path(sys.executable).parent)}}


@pytest.fixture
def studio(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    app = create_app(state / "buildbible.db")
    owner = owner_client(app)
    ids = {}
    for name in ("game", "tool"):
        product = tmp_path / name
        product.mkdir()
        (product / "TASKS.md").write_text("- [ ] **T1 Сделать.**\n", encoding="utf-8")
        made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / f"{name}-comp")})
        assert made.status_code in (200, 201), made.text
        ids[name] = made.json()["project_id"]
    return owner, state, tmp_path, ids


def _listed(owner):
    return {row["id"] for row in owner.get("/api/connected").json()}


def test_a_project_leaves_the_list_and_nothing_on_disk_is_deleted(studio):
    owner, state, tmp, ids = studio
    tool = ids["tool"]
    before_product = _snapshot(tmp / "tool")
    before_companion = _snapshot(tmp / "tool-comp")

    planned = owner.get(f"/api/connected/{tool}/disconnect").json()
    assert planned["blocked"] == [] and planned["programs"] == []
    assert Path(planned["companion"]) == tmp / "tool-comp" and Path(planned["product"]) == tmp / "tool"
    assert _listed(owner) == set(ids.values()), "looking changes nothing"

    done = owner.post(f"/api/connected/{tool}/disconnect", json={})
    assert done.status_code == 200, done.text
    assert _listed(owner) == {ids["game"]}
    assert owner.get(f"/api/connected/{tool}/workbench").status_code == 404
    assert _snapshot(tmp / "tool") == before_product, "the product is not touched"
    after = _snapshot(tmp / "tool-comp")
    assert {k: v for k, v in after.items() if not k.startswith("events/")} == \
        {k: v for k, v in before_companion.items() if not k.startswith("events/")}, "the companion keeps everything"
    last = read_events(tmp / "tool-comp")[-1]
    assert last["kind"] == "project_disconnected" and last["by"] == "owner"

    again = owner.post("/api/connected", json={"product": str(tmp / "tool"), "companion": str(tmp / "tool-comp")})
    assert again.status_code in (200, 201), again.text
    assert again.json()["project_id"] == tool, "the same folders come back as the same project"
    assert _listed(owner) == set(ids.values())
    assert any(e["kind"] == "project_disconnected" for e in read_events(tmp / "tool-comp")), "with the same journal"


def test_programs_of_the_project_are_unbound_kept_or_removed_by_the_owners_choice(studio):
    owner, state, tmp, ids = studio
    game, tool = ids["game"], ids["tool"]
    services.add(state, "both", _program("Общий редактор", [game, tool]))
    services.add(state, "own-tool", _program("Сам инструмент", [tool]))
    services.add(state, "own-extra", _program("Его мелочь", [tool]))
    services.add(state, "from-folder", _program("Из папки проекта", [tool],
                                                 argv=[sys.executable, "{product}/run.py"]))
    services.add(state, "elsewhere", _program("Чужая", [game]))

    planned = {p["id"]: p for p in owner.get(f"/api/connected/{tool}/disconnect").json()["programs"]}
    assert set(planned) == {"both", "own-tool", "own-extra", "from-folder"}
    assert planned["both"]["only_here"] is False and planned["both"]["others"] == [game]
    assert planned["own-tool"]["only_here"] and planned["own-tool"]["can_keep"]
    assert planned["from-folder"]["only_here"] and planned["from-folder"]["from_product"]
    assert planned["from-folder"]["can_keep"], "the folder is known: the program can stay with it written out"
    assert not planned["own-tool"]["from_product"]

    assert owner.post(f"/api/connected/{tool}/disconnect", json={"keep_programs": ["both"]}).status_code == 422
    assert owner.post(f"/api/connected/{tool}/disconnect", json={"keep_programs": ["elsewhere"]}).status_code == 422
    assert set(services.registered(state)) == {"both", "own-tool", "own-extra", "from-folder", "elsewhere"}, \
        "a refused request changes nothing"

    done = owner.post(f"/api/connected/{tool}/disconnect",
                      json={"keep_programs": ["own-tool", "from-folder"]}).json()
    assert done["programs"] == {"unbound": ["both"], "kept": ["from-folder", "own-tool"], "removed": ["own-extra"]}
    left = services.registered(state)
    assert set(left) == {"both", "own-tool", "from-folder", "elsewhere"}
    assert left["both"]["projects"] == [game]
    assert not left["own-tool"].get("projects"), "kept: shared by all projects"
    kept = left["from-folder"]
    assert not kept.get("projects") and not services.uses_product(kept)
    assert Path(kept["start"]["argv"][1]) == tmp / "tool" / "run.py", "the product folder is written out in full"
    shown = {row["id"] for row in owner.get(f"/api/services?project={game}").json()["services"]}
    assert {"both", "own-tool", "from-folder", "elsewhere"} <= shown
    record = read_events(tmp / "tool-comp")[-1]
    assert set(record["programs_removed"]) == {"own-extra"}, "what was removed can be read back"
    assert record["programs_removed"]["own-extra"]["title"] == "Его мелочь"


def test_model_grants_of_the_project_do_not_outlive_its_listing(studio):
    owner, state, tmp, ids = studio
    tool, game = ids["tool"], ids["game"]
    path = services.registry_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": services.REGISTRY_SCHEMA, "services": {}, "backends": {
        "painter": {"binding": {"id": "painter"}, "projects": {
            tool: {"companion": str(tmp / "tool-comp")}, game: {"companion": str(tmp / "game-comp")}}}}}),
        encoding="utf-8")
    done = owner.post(f"/api/connected/{tool}/disconnect", json={}).json()
    assert done["model_grants_removed"] == ["painter"]
    grants = json.loads(path.read_text(encoding="utf-8"))["backends"]["painter"]["projects"]
    assert set(grants) == {game}


def test_a_busy_project_is_not_disconnected(studio, monkeypatch):
    owner, state, tmp, ids = studio
    tool = ids["tool"]
    monkeypatch.setattr(jobs, "open_jobs", lambda companion, events=None: {"j-" + "0" * 24: "running"})
    planned = owner.get(f"/api/connected/{tool}/disconnect").json()
    assert planned["blocked"] and "задания" in planned["blocked"][0]
    refused = owner.post(f"/api/connected/{tool}/disconnect", json={})
    assert refused.status_code == 409 and tool in _listed(owner)


def test_unknown_project_and_extra_fields_are_refused(studio):
    owner, state, tmp, ids = studio
    assert owner.get("/api/connected/no-such-project/disconnect").status_code == 404
    assert owner.post("/api/connected/no-such-project/disconnect", json={}).status_code == 404
    bad = owner.post(f"/api/connected/{ids['tool']}/disconnect", json={"folder": str(tmp)})
    assert bad.status_code == 422, "no path comes in: the folders are not touched"
    assert ids["tool"] in _listed(owner)


def test_the_command_line_shows_the_plan_and_applies_only_when_told(studio, capsys):
    owner, state, tmp, ids = studio
    tool = ids["tool"]
    services.add(state, "own-tool", _program("Сам инструмент", [tool]))
    assert cli.main(["disconnect", tool]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["id"] == tool and [p["id"] for p in shown["programs"]] == ["own-tool"]
    assert tool in _listed(owner), "without --apply nothing changes"
    assert cli.main(["disconnect", tool, "--keep-program", "own-tool", "--apply"]) == 0
    text = capsys.readouterr().out
    assert "убран из списка" in text and "own-tool" in text
    assert tool not in _listed(owner) and "own-tool" in services.registered(state)
    with pytest.raises(SystemExit):
        cli.main(["disconnect", tool, "--apply"])


def test_the_studio_offers_it_with_words_about_what_stays():
    page = (WEB / "connected.js").read_text(encoding="utf-8")
    assert "Убрать проект из BuildBible…" in page and "toggleDisconnect(head, row, p.product)" in page
    assert "На диске ничего не удаляется" in page and "подключить ту же папку снова" in page
    assert "/disconnect`" in page and "keep_programs" in page


def test_the_plan_function_matches_the_route(studio):
    owner, state, tmp, ids = studio
    assert disconnect.plan(ids["game"], db_path=state / "buildbible.db") == \
        owner.get(f"/api/connected/{ids['game']}/disconnect").json()
