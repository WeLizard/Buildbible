"""Programs live in BuildBible's catalog; the owner keeps only their place on his computer and his projects.

Every program, folder and project here is made up in the test's temp directory.
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import programs, services
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client


def test_the_shipped_catalog_is_valid_and_names_no_ones_own_disk():
    data = json.loads(programs.BUILTIN.read_text(encoding="utf-8"))
    assert programs.validate(data) == []
    loaded = programs.load()
    assert set(loaded) == {entry["id"] for entry in data["programs"]} and len(loaded) >= 4
    for entry in loaded.values():
        for pattern in (entry.get("find") or {}).get("paths", {}).get("windows", []):
            assert pattern.startswith("%") or pattern.startswith("?:/"), "no drive letter of a particular computer"
    assert all(entry["kind"] == "service" or "health_url" not in entry for entry in loaded.values())


@pytest.mark.parametrize("change, said", [
    ({"kind": "plugin"}, "kind"),
    ({"title": ""}, "title"),
    ({"find": {"commands": ["tool/with/path"]}}, "bare executable"),
    ({"find": {"paths": {"windows": ["C:/Tools/tool.exe"]}}}, "%VARIABLE%"),
    ({"find": {"paths": {"windows": ["%ProgramFiles%/../tool.exe"]}}}, "forward slashes"),
    ({"find": {"paths": {"linux": ["opt/tool"]}}}, "absolute"),
    ({"find": {"paths": {"solaris": ["/opt/tool"]}}}, "keyed by"),
    ({"argv": ["--no-program-here"]}, "{exe}"),
    ({"health_url": "http://127.0.0.1:1/"}, "is a service"),
    ({"secret": 1}, "unknown fields"),
])
def test_a_catalog_entry_that_cannot_be_trusted_is_named(change, said):
    entry = {"id": "tool", "title": "Tool", "kind": "program", "gives": "Does a thing", "find": {}, **change}
    problems = programs.validate({"schema": programs.SCHEMA, "programs": [entry]})
    assert any(said in problem for problem in problems), problems


def test_the_program_that_came_with_the_installer_is_taken_before_another(tmp_path, monkeypatch):
    """Another copy on PATH may be old or come without its neighbour; the one of the installer was checked with the tools."""
    theirs, ours = tmp_path / "somewhere", tmp_path / "programs/reader/bin"
    for folder in (theirs, ours):
        folder.mkdir(parents=True)
        for name in ("reader.exe", "reader"):
            (folder / name).write_text("", encoding="utf-8")
            (folder / name).chmod(0o755)
    entry, env = {"find": {"commands": ["reader"]}}, {"PATH": str(theirs), "PATHEXT": ".EXE"}
    assert Path(programs.find(entry, env)).parent == theirs, "a copy from git brings none"
    monkeypatch.setattr(programs, "OURS", tmp_path / "programs")
    programs._FOUND.clear()
    assert programs.find(entry, env, "windows") == str(ours / "reader.exe") and programs.find(entry, env, "linux") == str(ours / "reader")
    assert programs.find({"find": {"commands": ["other"]}}, env) is None


def test_a_program_is_found_by_command_by_pattern_and_on_any_drive(tmp_path):
    install = tmp_path / "Program Files" / "Tool 2.1" / "bin"
    newer = tmp_path / "Program Files" / "Tool 3.0" / "bin"
    for folder in (install, newer):
        folder.mkdir(parents=True)
        (folder / "tool.exe").write_text("", encoding="utf-8")
    env = {"PROGRAMFILES": str(tmp_path / "Program Files"), "PATH": ""}
    entry = {"find": {"paths": {"windows": ["%ProgramFiles%/Tool */bin/tool.exe"]}}}
    assert programs.find(entry, env, "windows") == str(newer / "tool.exe"), "the highest folder name wins"
    assert programs.find(entry, {"PATH": ""}, "windows") is None, "an unset variable matches nothing"
    assert programs.find(entry, env, "linux") is None
    drive = tmp_path / "disk"
    (drive / "Library" / "Tool").mkdir(parents=True)
    (drive / "Library" / "Tool" / "tool.exe").write_text("", encoding="utf-8")
    anywhere = {"find": {"paths": {"windows": ["?:/Library/Tool/tool.exe"]}}}
    assert programs.find(anywhere, env, "windows", drives=[str(tmp_path / "nothing"), str(drive)]) == \
        str(drive / "Library" / "Tool" / "tool.exe")
    scripts = tmp_path / "bin"
    scripts.mkdir()
    name = "bb-made-up-tool"
    (scripts / (name + (".exe" if os.name == "nt" else ""))).write_text("", encoding="utf-8")
    if os.name != "nt":
        (scripts / name).chmod(0o755)
    by_command = programs.find({"find": {"commands": [name]}}, {"PATH": str(scripts), "PATHEXT": ".EXE"})
    assert by_command and by_command.lower().startswith(str(scripts).lower())
    assert programs.find({"find": {}}, env, "windows") is None, "a program installed anywhere is not looked for"


def test_a_look_through_the_computer_is_kept_and_seen_anew_when_the_file_is_gone(tmp_path, monkeypatch):
    clock = [1000.0]
    looks = []
    look = programs._look
    monkeypatch.setattr(programs, "_FOUND", {})
    monkeypatch.setattr(programs, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(programs, "_look", lambda *a: looks.append(1) or look(*a))
    entry, env = {"find": {"paths": {"windows": ["%HOME_OF_TOOL%/tool.exe"]}}}, {"HOME_OF_TOOL": str(tmp_path)}
    assert programs.find(entry, env, "windows") is None and programs.find(entry, env, "windows") is None
    assert len(looks) == 1, "a screen that asks again does not go through the disks again"
    (tmp_path / "tool.exe").write_bytes(b"")
    clock[0] += 11
    assert programs.find(entry, env, "windows") == str(tmp_path / "tool.exe"), "a program put in just now is seen soon"
    assert programs.find(entry, {"HOME_OF_TOOL": str(tmp_path / "other")}, "windows") is None, "another place is another question"
    (tmp_path / "tool.exe").unlink()
    assert programs.find(entry, env, "windows") is None, "a file that is gone is not given out"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A catalog of two made-up programs, one of them installed, and two connected projects."""
    state = tmp_path / "state"
    tool = tmp_path / "apps" / "viewer" / ("viewer.exe" if os.name == "nt" else "viewer")
    tool.parent.mkdir(parents=True)
    tool.write_text("", encoding="utf-8")
    catalog = tmp_path / "programs.json"
    catalog.write_text(json.dumps({"schema": programs.SCHEMA, "programs": [
        {"id": "viewer", "title": "Просмотрщик", "kind": "program", "gives": "Показывает модели",
         "find": {"paths": {programs.system_name(): [tool.as_posix()]}}, "argv": ["{exe}", "--quiet"]}
        if os.name != "nt" else
        {"id": "viewer", "title": "Просмотрщик", "kind": "program", "gives": "Показывает модели",
         "find": {"paths": {"windows": ["%BB_TEST_APPS%/viewer/viewer.exe"]}}, "argv": ["{exe}", "--quiet"]},
        {"id": "renderer", "title": "Рендер", "kind": "service", "gives": "Рисует кадры",
         "health_url": "http://127.0.0.1:9/health", "open_url": "http://127.0.0.1:9/", "find": {},
         "notes": "Ставится куда угодно."},
    ]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(programs, "BUILTIN", catalog)
    monkeypatch.setattr(programs.load, "__defaults__", (catalog,))
    monkeypatch.setenv("BB_TEST_APPS", str(tmp_path / "apps"))
    for pid in ("alpha", "beta"):
        product = tmp_path / pid
        product.mkdir()
        (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
        adopt_project(product, tmp_path / f"{pid}-bb", project_id=pid, db_path=state / "buildbible.db")
    return state, tool, tmp_path


def test_the_registry_keeps_only_the_private_half(world):
    state, tool, tmp_path = world
    rows = {r["id"]: r for r in services.catalog_overview(state, "alpha")}
    assert rows["viewer"]["found"] == str(tool) and rows["viewer"]["searchable"] and rows["viewer"]["on_project"] is False
    assert rows["renderer"]["found"] is None and rows["renderer"]["searchable"] is False

    services.add_from_catalog(state, "viewer", "viewer", "alpha")
    stored = json.loads(services.registry_path(state).read_text(encoding="utf-8"))["services"]["viewer"]
    assert stored == {"catalog": "viewer", "path": str(tool), "projects": ["alpha"]}, \
        "no title, no command: those are the catalog's"
    row = next(r for r in services.list_services(state, "alpha") if r["id"] == "viewer")
    assert (row["title"], row["kind"], row["catalog"], row["missing"]) == ("Просмотрщик", "program", "viewer", None)
    assert services.registered(state)["viewer"]["start"]["argv"] == [str(tool), "--quiet"]
    assert services.list_services(state, "beta") == []

    services.add_from_catalog(state, "viewer", "viewer", "beta")
    assert json.loads(services.registry_path(state).read_text(encoding="utf-8"))["services"]["viewer"]["projects"] == ["alpha", "beta"]
    assert {r["id"]: r["on_project"] for r in services.catalog_overview(state, "beta")}["viewer"] is True

    # The catalog changes for everyone: the owner's entry follows without being rewritten.
    catalog = json.loads(programs.BUILTIN.read_text(encoding="utf-8"))
    catalog["programs"][0]["title"], catalog["programs"][0]["argv"] = "Просмотрщик 2", ["{exe}", "--fast"]
    programs.BUILTIN.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    spec = services.registered(state)["viewer"]
    assert spec["title"] == "Просмотрщик 2" and spec["start"]["argv"] == [str(tool), "--fast"]

    # A program BuildBible cannot find needs the owner's path; with it, and with his own arguments, it works.
    with pytest.raises(ValueError, match="не найдена на этом компьютере"):
        services.add_from_catalog(state, "renderer", "renderer", "alpha")
    launcher = tmp_path / "my" / "render.cmd"
    launcher.parent.mkdir()
    launcher.write_text("", encoding="utf-8")
    services.add_from_catalog(state, "render-remote", "renderer", "alpha", path=str(launcher), args=["--remote"], title="Рендер с управлением")
    spec = services.registered(state)["render-remote"]
    assert spec["title"] == "Рендер с управлением" and spec["health_url"] == "http://127.0.0.1:9/health"
    assert spec["start"]["argv"][-1] == "--remote" and spec["start"]["cwd"] == str(launcher.parent)
    if os.name == "nt":
        assert spec["start"]["argv"][:3] == ["cmd", "/c", "render.cmd"], "a batch file runs through the command interpreter"

    services.add(state, "own", {"kind": "program", "title": "Своя", "start": {"argv": [sys.executable]}})
    with pytest.raises(ValueError, match="не из каталога"):
        services.add_from_catalog(state, "own", "viewer", "alpha")
    with pytest.raises(ValueError, match="каталоге программ нет"):
        services.add_from_catalog(state, "ghost", "no-such-program", "alpha")

    # A program that was uninstalled is named, not offered.
    tool.unlink()
    assert next(r for r in services.list_services(state, "alpha") if r["id"] == "viewer")["missing"] == str(tool)

    assert services.unbind(state, "viewer", "beta") == {"id": "viewer", "title": "Просмотрщик 2", "projects": ["alpha"], "removed": False}
    assert services.unbind(state, "viewer", "alpha")["removed"] is True and "viewer" not in services.registered(state)
    with pytest.raises(ValueError, match="No service"):
        services.unbind(state, "viewer", "alpha")


def test_the_studio_adds_a_catalog_program_without_any_command_or_path_over_http(world):
    state, tool, tmp_path = world
    app = create_app(state / "buildbible.db")
    assert TestClient(app).get("/api/programs/catalog?project=alpha").status_code == 401
    assert TestClient(app).post("/api/services/from-catalog", json={"catalog": "viewer", "project": "alpha"}).status_code == 401
    owner = owner_client(app)
    listed = {r["id"]: r for r in owner.get("/api/programs/catalog?project=alpha").json()["programs"]}
    assert listed["viewer"]["found"] == str(tool) and listed["viewer"]["on_project"] is False
    assert owner.get("/api/programs/catalog?project=nobody").status_code == 404
    added = owner.post("/api/services/from-catalog", json={"catalog": "viewer", "project": "alpha"})
    assert added.status_code == 201 and added.json()["catalog"] == "viewer" and added.json()["state"] == "stopped"
    assert [r["id"] for r in owner.get("/api/services?project=alpha").json()["services"]] == ["viewer"]
    extra = owner.post("/api/services/from-catalog", json={"catalog": "viewer", "project": "alpha", "path": "/somewhere/else",
                                                           "args": ["--evil"]})
    assert extra.status_code == 201, "unknown fields are ignored, never used"
    assert services.registered(state)["viewer"]["start"]["argv"] == [str(tool), "--quiet"]
    assert owner.post("/api/services/from-catalog", json={"catalog": "renderer", "project": "alpha"}).status_code == 422, \
        "a program BuildBible cannot find is not added from the Studio"
    assert owner.post("/api/services/from-catalog", json={"catalog": "viewer", "project": "nobody"}).status_code == 404
    assert owner.post("/api/services/viewer/unbind?project=beta").status_code == 422
    assert owner.post("/api/services/viewer/unbind?project=alpha").json()["removed"] is True
    assert owner.get("/api/services?project=alpha").json()["services"] == []


def test_the_owner_uses_the_catalog_from_the_command_line(world, monkeypatch, capsys):
    state, tool, tmp_path = world
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    assert cli.main(["service", "catalog"]) == 0
    out = capsys.readouterr().out
    assert "Просмотрщик" in out and str(tool) in out and "путь указывает владелец" in out
    assert cli.main(["service", "add", "viewer", "--from-catalog", "viewer", "--project", "alpha", "--project", "beta",
                     "--arg=--big"]) == 0
    assert "из каталога" in capsys.readouterr().out
    spec = services.registered(state)["viewer"]
    assert spec["projects"] == ["alpha", "beta"] and spec["start"]["argv"] == [str(tool), "--quiet", "--big"]
    assert cli.main(["service", "list", "--project", "beta"]) == 0
    assert "из каталога: viewer" in capsys.readouterr().out
    assert cli.main(["service", "unbind", "viewer", "--project", "beta"]) == 0
    assert "убрана из проекта beta" in capsys.readouterr().out
    assert services.registered(state)["viewer"]["projects"] == ["alpha"]


def test_the_owner_puts_his_own_program_on_another_project_with_a_click(world, monkeypatch, capsys):
    state, tool, tmp_path = world
    own_command = [sys.executable, "-c", "pass", "{product}"]
    services.add(state, "editor", {"kind": "program", "title": "Свой редактор", "projects": ["alpha"],
                                   "start": {"argv": own_command}})
    services.add(state, "site", {"title": "Сайт проекта", "projects": ["alpha"], "health_url": "http://127.0.0.1:9/",
                                 "start": {"argv": [sys.executable], "cwd": "{product}"}})
    services.add(state, "everywhere", {"kind": "program", "title": "Везде", "start": {"argv": [sys.executable]}})
    assert [o["id"] for o in services.own_overview(state, "beta")] == ["editor"], \
        "a service started for one project and an entry shown everywhere are not offered"
    assert services.own_overview(state, "alpha") == []
    assert services.bind(state, "editor", "beta")["projects"] == ["alpha", "beta"]
    assert services.bind(state, "editor", "beta")["projects"] == ["alpha", "beta"], "twice is the same"
    stored = json.loads(services.registry_path(state).read_text(encoding="utf-8"))["services"]["editor"]
    assert stored["start"]["argv"] == own_command, "the command is the owner's, untouched"
    with pytest.raises(ValueError, match="для одного проекта"):
        services.bind(state, "site", "beta")
    with pytest.raises(ValueError, match="у всех проектов"):
        services.bind(state, "everywhere", "beta")
    with pytest.raises(ValueError, match="No service"):
        services.bind(state, "ghost", "beta")

    app = create_app(state / "buildbible.db")
    assert TestClient(app).post("/api/services/editor/bind?project=beta").status_code == 401
    owner = owner_client(app)
    assert owner.get("/api/programs/catalog?project=beta").json()["own"] == []
    assert owner.post("/api/services/editor/unbind?project=beta").json()["removed"] is False
    listed = owner.get("/api/programs/catalog?project=beta").json()["own"]
    assert [(o["id"], o["projects"]) for o in listed] == [("editor", ["alpha"])]
    assert owner.post("/api/services/editor/bind?project=beta").json()["projects"] == ["alpha", "beta"]
    assert [r["id"] for r in owner.get("/api/services?project=beta").json()["services"]] == ["editor", "everywhere"]
    assert owner.post("/api/services/site/bind?project=beta").status_code == 422
    assert owner.post("/api/services/editor/bind?project=nobody").status_code == 404
    assert owner.post("/api/services/ghost/bind?project=beta").status_code == 404

    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    owner.post("/api/services/editor/unbind?project=beta")
    assert cli.main(["service", "bind", "editor", "--project", "beta"]) == 0
    assert "alpha, beta" in capsys.readouterr().out
