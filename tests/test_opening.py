"""A file of a project opened in a program of the computer or shown in its folder. No program is started here: what would be started is written down."""
import json
import os

import pytest

from buildbible.onboarding import heavy, opening, programs, services
from buildbible.server.app import create_app
from conftest import owner_client

HEAD = {"id": "editor", "title": "Редактор", "kind": "program", "gives": "Правит модели", "find": {"commands": ["no-such-editor"]}}


@pytest.fixture
def started(tmp_path, monkeypatch):
    """The program stands on this computer, its catalog is made up, the computer is free."""
    exe = tmp_path / "Редактор 5" / "editor.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    known = {"editor": {**HEAD, "opens": {".blend": ["{file}"], ".glb": ["--load", "{file}", "--"]}}, "mute": {**HEAD, "id": "mute", "title": "Немой"}, "gone": {**HEAD, "id": "gone", "title": "Ушедший", "opens": {".glb": ["{file}"]}}}
    calls = []
    monkeypatch.setattr(programs, "load", lambda *a: known)
    monkeypatch.setattr(programs, "find", lambda entry, *a: str(exe) if entry["id"] != "gone" else None)
    monkeypatch.setattr(services, "registered", lambda state: {})
    monkeypatch.setattr(heavy, "shortage_now", lambda needs: None)
    monkeypatch.setattr(opening, "_launch", lambda command, folder: calls.append((command, folder)) or os.getpid())
    return exe, calls


def test_only_programs_that_stand_here_and_open_files_are_offered(started, tmp_path):
    assert opening.openers(tmp_path) == [{"id": "editor", "title": "Редактор", "opens": [".blend", ".glb"]}]


def test_the_file_goes_to_the_program_as_one_argument_and_a_restart_passes_the_program_by(started, tmp_path):
    exe, calls = started
    file = tmp_path / "мой кот & --python.glb"
    file.write_bytes(b"glb")
    state = tmp_path / "state"
    assert opening.open_in(state, "editor", file) == {"opened": "Редактор"}
    assert calls == [([str(exe), "--load", str(file), "--"], exe.parent)]
    assert services.started_pids(state) == [os.getpid()], "the Studio does not take it for its own work"
    # a program that is closed is forgotten at the next opening
    dead = state / "workbench/services/opened-999999999.json"
    dead.write_text(json.dumps({"pid": 999999999}), encoding="utf-8")
    opening.open_in(state, "editor", file)
    assert not dead.exists()


@pytest.mark.parametrize("ident, name, said", [("editor", "a.fbx", "Редактор не открывает .fbx"), ("mute", "a.glb", "каталог программ не знает"), ("nobody", "a.glb", "каталог программ не знает"), ("gone", "a.glb", "Ушедший на этом компьютере не нашлась")])
def test_what_cannot_be_opened_is_said_in_words(started, tmp_path, ident, name, said):
    with pytest.raises(ValueError, match=said):
        opening.open_in(tmp_path, ident, tmp_path / name)
    assert not started[1]


def test_a_busy_computer_is_asked_about_first(started, tmp_path, monkeypatch):
    monkeypatch.setattr(heavy, "shortage_now", lambda needs: "Компьютер занят: память 95 %")
    file = tmp_path / "a.glb"
    with pytest.raises(services.ComputerBusy, match="95 %"):
        opening.open_in(tmp_path, "editor", file)
    assert not started[1]
    assert opening.open_in(tmp_path, "editor", file, anyway=True)["opened"] == "Редактор" and len(started[1]) == 1


def test_a_kept_file_is_not_written_over(started, tmp_path, monkeypatch):
    keeper = tmp_path / "bb"
    scene, model = keeper / "assets/cat/revs/ab/cat.blend", keeper / "assets/cat/revs/ab/cat.glb"
    scene.parent.mkdir(parents=True)
    scene.write_bytes(b"blend"), model.write_bytes(b"glb")
    given = lambda: opening.Path(started[1][-1][0][-1])  # noqa: E731
    got = opening.open_in(tmp_path, "editor", scene, keeper=keeper)
    first = given()
    assert first != scene and first.read_bytes() == b"blend" and first.name == "cat.blend" and got["copy"] == first.relative_to(keeper).as_posix()
    first.with_name("cat.blend1").write_bytes(b"blend"), os.utime(first.with_name("cat.blend1"), ns=(0, scene.stat().st_mtime_ns))
    first.write_bytes(b"his work")
    opening.open_in(tmp_path, "editor", scene, keeper=keeper)
    assert given() == first and first.read_bytes() == b"his work" and scene.read_bytes() == b"blend", "his copy is opened as he left it"
    assert opening.open_in(tmp_path, "editor", first, keeper=keeper) and given() == first, "a copy of a copy is not made"
    scene.write_bytes(b"another state")
    opening.open_in(tmp_path, "editor", scene, keeper=keeper)
    second = given()
    assert second != first and second.read_bytes() == b"another state"
    monkeypatch.setattr(opening, "UNTOUCHED", -1)      # the time has passed: what nobody changed goes, his work stays
    third = keeper / "packages/dog/v1/dog.blend"
    third.parent.mkdir(parents=True)
    third.write_bytes(b"dog")
    opening.open_in(tmp_path, "editor", third, keeper=keeper)
    assert first.read_bytes() == b"his work" and not second.exists() and given().read_bytes() == b"dog"
    # a program that only reads the file gets the file itself, and so does one that opens a file of the project
    assert "copy" not in opening.open_in(tmp_path, "editor", model, keeper=keeper) and started[1][-1][0][2] == str(model)
    assert "copy" not in opening.open_in(tmp_path, "editor", scene) and given() == scene


def test_the_place_the_owner_has_stated_is_taken_before_the_one_that_is_found(started, tmp_path, monkeypatch):
    own = tmp_path / "own.exe"
    monkeypatch.setattr(services, "registered", lambda state: {"x": {"catalog": "editor", "path": str(own)}})
    opening.open_in(tmp_path, "editor", tmp_path / "a.glb")
    own.write_bytes(b"")
    opening.open_in(tmp_path, "editor", tmp_path / "a.glb")
    assert [c[0][0] for c in started[1]] == [str(started[0]), str(own)], "a stated place that is not there any more is passed by"


def test_over_http_only_a_file_of_the_project_and_a_program_of_the_catalog(started, tmp_path):
    product = tmp_path / "game"
    (product / "art").mkdir(parents=True)
    (product / "art/cat.glb").write_bytes(b"glb")
    (tmp_path / "secret.glb").write_bytes(b"glb")
    owner = owner_client(create_app(db_path=tmp_path / "state" / "buildbible.db"))
    ident = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "bb")}).json()["project_id"]
    ask = lambda **body: owner.post(f"/api/connected/{ident}/open-outside", json={"root": "product", **body})  # noqa: E731
    assert [p["id"] for p in owner.get("/api/programs/openers").json()["programs"]] == ["editor"]
    assert ask(path="art/cat.glb", program="editor").json() == {"opened": "Редактор"}
    assert ask(path="art/cat.glb").json() == {"opened": "folder"} and started[1][-1][1] == product / "art"
    before = len(started[1])
    for path in ("../secret.glb", str(tmp_path / "secret.glb"), "art/none.glb"):
        assert ask(path=path, program="editor").status_code == 422, path
    assert ask(path="art/cat.glb", program="C:/Windows/system32/cmd.exe").status_code == 422
    assert owner.post("/api/connected/nobody/open-outside", json={"root": "product", "path": "art/cat.glb"}).status_code == 404
    assert len(started[1]) == before


@pytest.mark.parametrize("opens, right", [({".glb": ["{file}"]}, True), ({"glb": ["{file}"]}, False), ({".glb": []}, False), ({".glb": ["--open"]}, False), ({".glb": "{file}"}, False)])
def test_the_catalog_says_how_a_file_is_opened(opens, right):
    problems = programs.validate({"schema": programs.SCHEMA, "programs": [{**HEAD, "opens": opens}]})
    assert (not problems) is right, problems
