"""The first steps of a newcomer (onboarding/first_steps.py): what they say, the folder of projects, the move of the data."""
import json
from pathlib import Path

import pytest
from buildbible import desktop
from buildbible.onboarding import depot, first_steps
from buildbible.server.app import create_app
from buildbible.storage import db, studio_settings
from conftest import owner_client


@pytest.fixture
def studio(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    monkeypatch.setattr(first_steps, "suggested_folder", lambda: tmp_path / "BuildBible Projects")
    app = create_app(state / "buildbible.db")
    client = owner_client(app)
    client.app_ = app
    return client


def steps(answer):
    return {s["id"]: s["state"] for s in answer["steps"]}


def test_a_newcomer_sees_the_steps_and_an_old_owner_does_not(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    new = first_steps.overview(state, [], movable=False)
    assert new["show"] and new["left"] == 5 and not new["known"]
    assert not first_steps.overview(state, [{"id": "p", "name": "P", "root": str(tmp_path / "p")}], movable=False)["show"]


def test_the_steps_stay_until_closed_even_when_a_project_appears(tmp_path):
    state, project = tmp_path / "state", [{"id": "p", "name": "P", "root": str(tmp_path / "p")}]
    state.mkdir()
    first_steps.mark(state, "open")
    first_steps.mark(state, "pass", "phone")
    now = first_steps.overview(state, project, movable=False)
    assert now["show"] and steps(now)["phone"] == "passed" and steps(now)["project"] == "done"
    first_steps.mark(state, "return", "phone")
    first_steps.mark(state, "close")
    first_steps.mark(state, "pass", "computer")
    now = first_steps.overview(state, project, movable=False)
    assert not now["show"] and steps(now)["phone"] == "open" and steps(now)["computer"] == "passed"
    first_steps.mark(state, "open")
    assert first_steps.overview(state, project, movable=False)["show"]
    with pytest.raises(ValueError):
        first_steps.mark(state, "pass", "nothing")


def test_other_settings_are_not_lost(tmp_path):
    (tmp_path / studio_settings.NAME).write_text(json.dumps({"other": 1}), encoding="utf-8")
    first_steps.mark(tmp_path, "open")
    assert studio_settings.read(tmp_path)["other"] == 1


def test_the_folder_of_projects_is_made_and_remembered(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    made = first_steps.make_projects_folder(state, str(tmp_path / "My projects"))
    assert made["made"] and Path(made["folder"]).is_dir()
    assert depot.places(state) == [{"path": made["folder"], "as": "projects"}]
    assert not first_steps.make_projects_folder(state, made["folder"])["made"]
    assert len(depot.places(state)) == 1
    now = first_steps.overview(state, [], movable=False)
    assert steps(now)["storage"] == "done" and now["projects_folder"]["path"] == made["folder"]


@pytest.mark.parametrize("folder", ["relative", "", "{tmp}/no/such/parent"])
def test_a_wrong_folder_of_projects_is_refused_and_leaves_nothing(tmp_path, folder):
    with pytest.raises(ValueError):
        first_steps.make_projects_folder(tmp_path, folder.replace("{tmp}", str(tmp_path)))
    assert not depot.places(tmp_path)


def test_an_agent_counts_as_connected_only_when_a_project_of_this_studio_is_in_its_list(tmp_path, monkeypatch):
    lists = tmp_path / "hooks.json"
    monkeypatch.setattr(first_steps.agent_setup, "projects_file", lambda client, home=None: lists)
    project = [{"id": "p", "name": "P", "root": str(tmp_path / "p")}]
    assert not first_steps._agents(project)["connected"]
    lists.write_text(json.dumps({"agents": {"helper": [str(tmp_path / "other")]}}), encoding="utf-8")
    assert not first_steps._agents(project)["connected"]
    lists.write_text(json.dumps({"agents": {"helper": [str(tmp_path / "p")]}}), encoding="utf-8")
    assert first_steps._agents(project)["connected"]


@pytest.fixture
def data(tmp_path, monkeypatch):
    """The data folder of an installed program with something in it."""
    home = tmp_path / "home"
    (home / "logs").mkdir(parents=True)
    (home / "buildbible.db").write_bytes(b"db")
    (home / "logs" / "studio.log").write_text("log", encoding="utf-8")
    for name in ("BUILDBIBLE_STATE_DIR", "BUILDBIBLE_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(db, "user_data_dir", lambda: home)
    return home


def test_the_data_moves_and_every_start_finds_it(data, tmp_path):
    there = tmp_path / "big drive" / "data"
    there.parent.mkdir()
    assert first_steps.why_not_move(data, there) == ""
    first_steps.move_data(data, there)
    assert db.get_default_db_path() == there / "buildbible.db"
    assert (there / "logs" / "studio.log").read_text(encoding="utf-8") == "log" and (data / "buildbible.db").is_file()
    assert first_steps.overview(there, [], movable=True)["data_folder"]["moved_from"] == str(data)
    # once more, from the new place: the pointer in the first folder is not part of the data
    third = tmp_path / "third"
    first_steps.move_data(there, third)
    assert db.get_default_db_path().parent == third and not (third / db.POINTER).exists()


def test_a_failed_copy_leaves_the_old_place_and_says_why(data, tmp_path, monkeypatch):
    def broken(*args, **named):
        (tmp_path / "there").mkdir()
        raise OSError("no space")
    monkeypatch.setattr(first_steps.shutil, "copytree", broken)
    with pytest.raises(OSError):
        first_steps.move_data(data, tmp_path / "there")
    assert db.get_default_db_path().parent == data and not (tmp_path / "there").exists()
    assert "no space" in first_steps.overview(data, [], movable=True)["data_folder"]["failed"]


def test_places_the_data_cannot_go_to(data, tmp_path, monkeypatch):
    full = tmp_path / "full"
    full.mkdir()
    (full / "a").write_text("a", encoding="utf-8")
    inside = [{"id": "p", "name": "Сад", "root": str(data / "garden")}]
    assert "уже что-то лежит" in first_steps.why_not_move(data, full)
    assert "внутри" in first_steps.why_not_move(data, data / "deeper")
    assert "полный путь" in first_steps.why_not_move(data, Path("data"))
    assert "Нет папки" in first_steps.why_not_move(data, tmp_path / "no" / "data")
    assert "Сад" in first_steps.why_not_move(data, tmp_path / "new", inside)
    monkeypatch.setattr(first_steps, "free_space", lambda path: 1)
    assert "не хватит места" in first_steps.why_not_move(data, tmp_path / "new")
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(data))
    assert "при запуске" in first_steps.why_not_move(data, tmp_path / "new")


@pytest.mark.parametrize("fails", [False, True])
def test_the_studio_opens_again_whatever_happened(data, tmp_path, monkeypatch, fails):
    opened = []
    monkeypatch.setattr(desktop, "stop_all", lambda port: 0)
    monkeypatch.setattr(desktop, "start", lambda port, extra: opened.append((db.get_default_db_path().parent, extra)) or 0)
    there = tmp_path / "there"
    if fails:
        monkeypatch.setattr(first_steps.shutil, "copytree", lambda *a, **k: (_ for _ in ()).throw(OSError("no")))
    assert desktop.main(["--port", "9", "--move-data", str(there)]) == int(fails)
    assert opened == [(data if fails else there, ["--no-browser"])]


def test_the_page_reads_marks_and_makes_the_folder(studio, tmp_path):
    first = studio.get("/api/start").json()
    assert first["show"] and first["projects_folder"]["path"] is None and not first["data_folder"]["movable"]
    assert studio.post("/api/start", json={"action": "pass", "step": "phone"}).json()["left"] == 4
    assert studio.post("/api/start", json={"action": "pass", "step": "no"}).status_code == 422
    made = studio.post("/api/start/folder", json={"folder": first["projects_folder"]["suggested"]})
    assert made.status_code == 200 and made.json()["projects_folder"]["path"]
    assert studio.post("/api/start/folder", json={"folder": "x"}).status_code == 422
    refused = studio.post("/api/start/data", json={"folder": str(tmp_path / "new")})
    assert refused.status_code == 409 and "установленная" in refused.json()["detail"]


def test_the_data_of_an_installed_studio_moves_through_a_helper(studio, data, tmp_path, monkeypatch):
    started = []
    studio.app_.state.desktop = True
    monkeypatch.setattr("subprocess.Popen", lambda argv, **named: started.append(argv))
    assert studio.post("/api/start/data", json={"folder": str(tmp_path / "new")}).status_code == 202
    assert started[0][1:] == ["-m", "buildbible.desktop", "--port", started[0][4], "--move-data", str(tmp_path / "new")]
    monkeypatch.setattr("buildbible.onboarding.machine_tools.running_jobs", lambda path: ["a job"])
    assert studio.post("/api/start/data", json={"folder": str(tmp_path / "new")}).status_code == 409
