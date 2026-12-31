"""Places where the owner's projects lie: several of them, a folder of projects or one project.

The folders are made up in a temporary directory; nothing here knows the owner's projects.
"""
import hashlib
import json

import pytest

from buildbible.onboarding import depot
from buildbible.server.app import create_app
from conftest import owner_client


def _write(root, rel, text="x"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root):
    _write(root, ".git/config", "[core]\n\tbare = false\n")


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def world(tmp_path):
    """A folder of two repositories, a single project elsewhere, a plain folder of notes."""
    shelf = tmp_path / "Projects"
    _git(shelf / "app")
    _git(shelf / "tool")
    solo = tmp_path / "Elsewhere" / "solo"
    _write(solo, "TASKS.md", "- [ ] **T1 Сделать.**\n")
    _write(solo / "docs", "notes.md", "заметки\n")
    notes = tmp_path / "notes-outside"
    _write(notes, "plan.md", "приватный план\n")
    return {"state": tmp_path / "state", "shelf": shelf, "solo": solo, "notes": notes, "root": tmp_path}


def test_several_places_folder_and_single_project_in_one_list(world):
    state, shelf, solo = world["state"], world["shelf"], world["solo"]
    before = {p: _content(p) for p in (shelf, solo)}
    assert depot.add_place(state, str(shelf))["as"] == "projects"
    assert depot.add_place(state, str(solo))["as"] == "project", "a folder with project files is one project"

    data = depot.places_overview(state, {})
    kinds = {p["name"]: p["kind"] for p in data["places"]}
    assert kinds == {"Projects": "projects", "solo": "project"}
    found = {f["name"]: f for p in data["places"] for f in p["found"]}
    assert sorted(found) == ["app", "solo", "tool"], "a single project's subfolders are not projects of their own"
    assert found["solo"]["place"] == str(solo.resolve()) and found["app"]["place"] == str(shelf.resolve())
    assert data["depot"] == str(shelf.resolve()), "the first folder of projects"
    assert {p: _content(p) for p in (shelf, solo)} == before, "the overview only reads"

    with pytest.raises(ValueError, match="уже в списке"):
        depot.add_place(state, str(shelf))
    with pytest.raises(ValueError, match="полный путь"):
        depot.add_place(state, "Projects")
    _write(shelf / "_buildbible" / "app", "README.md")
    with pytest.raises(ValueError, match="служебная"):
        depot.add_place(state, str(shelf / "_buildbible" / "app"))


def test_a_project_reachable_from_two_places_is_shown_once(world):
    state, shelf = world["state"], world["shelf"]
    depot.add_place(state, str(shelf))
    depot.add_place(state, str(shelf / "app"))
    data = depot.places_overview(state, {})
    paths = [f["path"] for p in data["places"] for f in p["found"]]
    assert len(paths) == len(set(paths)) == 2
    assert data["places"][1]["kind"] == "project" and data["places"][1]["found"] == []


@pytest.mark.parametrize("layout, kind, both", [
    ("git", "project", False),
    ("readme-only", "project", False),
    ("repos", "projects", False),
    ("readme-and-repos", "projects", True),
    ("git-of-repos", "project", True),
    ("tasks-with-assets", "project", False),
])
def test_what_a_place_is_comes_from_its_files(tmp_path, layout, kind, both):
    place = tmp_path / "place"
    place.mkdir()
    if layout in ("git", "git-of-repos"):
        _git(place)
    if layout in ("readme-only", "readme-and-repos"):
        _write(place, "README.md", "# про папку\n")
    if layout == "tasks-with-assets":  # an asset folder inside a project is not a project of its own
        _write(place, "TASKS.md", "- [ ] **T1 Модель.**\n")
        _write(place / "art", "column.glb")
        _write(place / "art", "brick.png")
    if layout in ("repos", "readme-and-repos", "git-of-repos"):
        _git(place / "one")
        _git(place / "two")
    state = tmp_path / "state"
    depot.add_place(state, str(place))
    seen = depot.places_overview(state, {})["places"][0]
    assert (seen["kind"], seen["both"]) == (kind, both)


def test_owner_switches_a_place_that_fits_both_readings(tmp_path):
    place = tmp_path / "Mixed"
    _write(place, "README.md", "# темы\n")
    _git(place / "one")
    _git(place / "two")
    state = tmp_path / "state"
    depot.add_place(state, str(place))
    assert [f["name"] for f in depot.places_overview(state, {})["places"][0]["found"]] == ["one", "two"]
    depot.set_place_kind(state, str(place), "project")
    seen = depot.places_overview(state, {})["places"][0]
    assert seen["kind"] == "project" and [f["name"] for f in seen["found"]] == ["Mixed"] and seen["both"]
    with pytest.raises(ValueError):
        depot.set_place_kind(state, str(place), "folder")
    with pytest.raises(ValueError, match="нет в списке"):
        depot.set_place_kind(state, str(tmp_path / "other"), "project")


def test_old_depot_key_is_read_as_the_first_folder_and_migrated_on_change(world):
    state, shelf, solo = world["state"], world["shelf"], world["solo"]
    state.mkdir()
    (state / "settings.json").write_text(json.dumps({"depot": str(shelf), "other": 1}), encoding="utf-8")
    assert depot.places(state) == [{"path": str(shelf), "as": "projects"}]
    assert depot.get_depot(state) == shelf
    old = depot.overview(state, {})
    assert old["depot"] == str(shelf) and sorted(f["name"] for f in old["found"]) == ["app", "tool"]

    depot.add_place(state, str(solo))
    settings = json.loads((state / "settings.json").read_text(encoding="utf-8"))
    assert "depot" not in settings and settings["other"] == 1
    assert settings["places"][0] == {"path": str(shelf), "as": "projects"}, "the old folder stays first"


def test_companion_paths_stay_where_they_were(world):
    """Under the old single depot a project inside it kept ``<depot>/_buildbible/<rel>`` and a
    project from elsewhere ``<depot>/_buildbible/<name>``. More places must not move them."""
    state, shelf, solo, root = world["state"], world["shelf"], world["solo"], world["root"]
    state.mkdir()
    (state / "settings.json").write_text(json.dumps({"depot": str(shelf)}), encoding="utf-8")
    inside = depot.companion_for(state, shelf / "app")
    outside = depot.companion_for(state, solo)
    assert inside == shelf / "_buildbible" / "app" and outside == shelf / "_buildbible" / "solo"

    second = root / "Games"
    _git(second / "game")
    depot.add_place(state, str(second))
    depot.add_place(state, str(solo))
    assert depot.companion_for(state, shelf / "app") == inside
    assert depot.companion_for(state, solo) == outside, "a single project keeps it in the first folder of projects"
    assert depot.companion_for(state, second / "game") == second / "_buildbible" / "game", \
        "a project in another folder of projects keeps its companion beside it"
    nested = depot.places_overview(state, {})
    assert {f["name"]: f["companion"] for p in nested["places"] for f in p["found"]}["solo"] == str(outside)

    lonely = root / "lonely-state"
    depot.add_place(lonely, str(solo))
    assert depot.companion_for(lonely, solo) == solo.parent / "solo-buildbible", "no folder of projects: beside it"
    assert depot.get_depot(lonely) is None


def test_set_depot_keeps_the_other_places(world):
    state, shelf, solo, root = world["state"], world["shelf"], world["solo"], world["root"]
    depot.add_place(state, str(solo))
    depot.set_depot(state, str(shelf))
    assert [p["path"] for p in depot.places(state)] == [str(shelf.resolve()), str(solo.resolve())]
    depot.set_depot(state, str(shelf))
    assert len(depot.places(state)) == 2, "setting the same folder again changes nothing"
    other = root / "Other"
    other.mkdir()
    depot.set_depot(state, str(other))
    assert [p["path"] for p in depot.places(state)] == [str(other.resolve()), str(solo.resolve())]
    depot.set_depot(state, None)
    assert [p["path"] for p in depot.places(state)] == [str(solo.resolve())]


def test_studio_places_connect_and_remove_without_touching_projects(world):
    shelf, solo, notes = world["shelf"], world["solo"], world["notes"]
    client = owner_client(create_app(db_path=world["state"] / "bb.db"))
    assert client.get("/api/places").json() == {"places": [], "depot": None}
    assert client.post("/api/places", json={"folder": str(world["root"] / "missing")}).status_code == 422
    assert client.post("/api/places", json={"folder": str(shelf), "extra": 1}).status_code == 422
    client.post("/api/places", json={"folder": str(shelf)})
    data = client.post("/api/places", json={"folder": str(solo)}).json()
    assert [p["kind"] for p in data["places"]] == ["projects", "project"]
    assert client.post("/api/places", json={"folder": str(solo)}).status_code == 422

    picked = client.get("/api/fs/browse").json()
    assert picked["places"] == [{"path": str(shelf.resolve()), "name": "Projects"}], "quick ways to folders of projects"

    found = {f["name"]: f for p in data["places"] for f in p["found"]}
    before = _content(solo)
    r = client.post("/api/connected", json={"product": found["solo"]["path"]}).json()
    assert r["companion"] == found["solo"]["companion"] == str(shelf.resolve() / "_buildbible" / "solo")
    assert _content(solo) == before

    left = client.post("/api/places/remove", json={"folder": str(solo)}).json()
    assert [p["path"] for p in left["places"]] == [str(shelf.resolve())]
    assert [row["id"] for row in client.get("/api/connected").json()] == [r["project_id"]], \
        "removing a place leaves the connected project alone"
    assert client.post("/api/places/remove", json={"folder": str(solo)}).status_code == 422
    assert client.post("/api/places/kind", json={"folder": str(shelf), "kind": "folder"}).status_code == 422
    assert client.post("/api/places/kind", json={"folder": str(shelf), "kind": "project"}).json()["places"][0]["kind"] == "project"
    assert client.get("/api/depot").json()["depot"] is None, "the old shape follows the places"


def test_private_folders_are_set_after_connecting(world):
    solo, notes = world["solo"], world["notes"]
    client = owner_client(create_app(db_path=world["state"] / "bb.db"))
    pid = client.post("/api/connected", json={"product": str(solo)}).json()["project_id"]
    before = {p: _content(p) for p in (solo, notes)}
    row = lambda: next(r for r in client.get("/api/connected").json() if r["id"] == pid)  # noqa: E731
    assert row()["private_extra"] == []

    sources = client.put(f"/api/connected/{pid}/private", json={"folders": [str(notes), str(notes)]}).json()["sources"]
    assert [s["source_id"] for s in sources if s["source_id"].startswith("private_extra_")] == ["private_extra_1"]
    assert row()["private_extra"] == [notes.as_posix()] or row()["private_extra"] == [str(notes)]
    assert client.post(f"/api/connected/{pid}/rescan").status_code == 200
    assert len(row()["private_extra"]) == 1, "looking again keeps the owner's folders"

    client.put(f"/api/connected/{pid}/private", json={"folders": []})
    assert row()["private_extra"] == [], "a removed folder is forgotten"
    assert client.put(f"/api/connected/{pid}/private", json={"folders": ["relative/docs"]}).status_code == 422
    assert client.put(f"/api/connected/{pid}/private", json={"folders": [str(world["root"] / "missing")]}).status_code == 422
    assert {p: _content(p) for p in (solo, notes)} == before, "the product and the private folder are only read"


@pytest.mark.parametrize("files, kind, found, plain, both", [
    (["Глава 1.md", "Глава 2.docx"], "project", ["place"], [], False),  # a book: files BuildBible knows nothing about
    (["Письмо.docx", "Картинки/1.png"], "project", ["place"], [], True),
    (["Книга/Глава 1.md", "Фото/1.txt", "Пустая/"], "projects", [], ["Книга", "Фото"], True),
    (["Игра/README.md", "Книга/Глава 1.md"], "projects", ["Игра"], ["Книга"], False),
    (["Список.txt", "Игра/README.md"], "projects", ["Игра"], [], False),
    (["$RECYCLE.BIN/1.txt", ".кэш/1.txt", "System Volume Information/1.txt", "Книга/Глава 1.md"], "projects", [], ["Книга"], True),  # a drive
    ([], "projects", [], [], False),
])
def test_a_folder_of_unknown_files_is_not_a_dead_end(tmp_path, files, kind, found, plain, both):
    """A person names the folder of his book and hears that there are no projects in it (31.12.2026)."""
    place = tmp_path / "place"
    place.mkdir()
    for name in files:
        if name.endswith("/"):
            (place / name).mkdir()
        else:
            _write(place, name)
    state = tmp_path / "state"
    assert depot.add_place(state, str(place))["as"] == kind
    seen = depot.places_overview(state, {})["places"][0]
    assert ([f["name"] for f in seen["found"]], [f["name"] for f in seen["plain"]], seen["both"]) == (found, plain, both)


def test_a_project_begun_a_minute_ago_is_in_its_folder(tmp_path):
    """The wizard makes an empty folder: it holds no file yet, and still it is one of the projects of the place."""
    home, begun = tmp_path / "Projects", tmp_path / "Projects" / "Новая игра"
    begun.mkdir(parents=True)
    (home / "Пустая").mkdir()
    depot.add_place(tmp_path / "state", str(home))
    seen = depot.places_overview(tmp_path / "state", {str(begun.resolve()): "game"})["places"][0]
    assert [(f["name"], f["connected"]) for f in seen["found"]] == [("Новая игра", "game")] and seen["plain"] == []
