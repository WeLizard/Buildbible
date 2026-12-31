"""D.4: BuildBible finds projects in the depot folder and asks; each project has its own picture.

Nothing here knows the owner's projects: the folders are made up in a temporary depot.
"""
import hashlib
import os
import struct
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import depot
from buildbible.server.app import create_app
from buildbible.storage.safe_io import is_inside
from conftest import owner_client

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def _write(root, rel, text="x"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root, origin=None):
    config = '[core]\n\tbare = false\n'
    if origin:
        config += f'[remote "origin"]\n\turl = {origin}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
    _write(root, ".git/config", config)


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def shelf(tmp_path):
    """A depot: a git project, a plain project, a theme folder of two repositories, and noise."""
    root = tmp_path / "Projects"
    _git(root / "bot", "https://user:secret@example.com/owner/bot.git")
    _write(root / "notes-only", "TASKS.md", "- [ ] **T1 Сделать.**\n")
    _git(root / "Theme" / "engine", "git@example.com:owner/engine.git")
    _git(root / "Theme" / "character")
    _write(root / "Theme", "README.md", "# про тему\n")
    _write(root / "stand", "platformio.ini", "[env:x]\n")
    _write(root / "photos", "a.jpg")                      # not a project
    _git(root / "node_modules" / "pkg")                   # skipped folder
    _git(root / "_buildbible" / "old")                    # companions are not projects
    return root


def test_overview_finds_projects_groups_and_never_writes(tmp_path, shelf):
    state = tmp_path / "state"
    assert depot.overview(state, {}) == {"depot": None, "found": []}, "no depot — nothing is guessed"
    depot.set_depot(state, str(shelf))
    before = _content(shelf)
    found = {f["name"]: f for f in depot.overview(state, {str(shelf / "bot"): "bot"})["found"]}

    assert sorted(found) == ["bot", "character", "engine", "notes-only", "stand"]
    assert found["bot"]["connected"] == "bot" and found["bot"]["origin"] == "https://example.com/owner/bot.git", \
        "credentials never leave .git/config"
    assert found["engine"]["group"] == found["character"]["group"] == "Theme"
    assert found["notes-only"]["git"] is False and found["stand"]["group"] is None, "a project without git is still a project"
    assert found["engine"]["companion"] == str(shelf / "_buildbible" / "Theme" / "engine")
    assert _content(shelf) == before


def test_group_keeps_its_projects_without_git_and_loose_projects_come_first(tmp_path, shelf):
    _write(shelf / "Theme" / "sketches", "AGENTS.md", "# наброски\n")
    _write(shelf / "Theme" / "renders", "a.png")                         # not a project
    state = tmp_path / "state"
    depot.set_depot(state, str(shelf))
    found = depot.overview(state, {})["found"]
    by_name = {f["name"]: f for f in found}

    assert by_name["sketches"]["group"] == "Theme" and "renders" not in by_name, \
        "a group holds every project, not only git ones"
    groups = [f["group"] for f in found]
    assert groups == sorted(groups, key=lambda g: (g is not None, (g or "").lower())), \
        "loose projects come first, then each group in one run, so a header never covers a loose project"


def test_depot_setting_is_checked_and_can_be_forgotten(tmp_path):
    state, shelf = tmp_path / "state", tmp_path / "depot"
    shelf.mkdir()
    with pytest.raises(ValueError, match="не найдена"):
        depot.set_depot(state, str(tmp_path / "missing"))
    assert depot.set_depot(state, str(shelf)) == shelf.resolve()
    assert depot.default_companion(state, tmp_path / "elsewhere" / "app") == shelf.resolve() / "_buildbible" / "app", \
        "a project outside the depot keeps its companion there too"
    depot.set_depot(state, None)
    assert depot.get_depot(state) is None and depot.default_companion(state, tmp_path / "app") is None


@pytest.mark.parametrize("data, message", [
    (b"<svg onload=alert(1)>", "PNG"),
    (b"just text", "PNG"),
    (b"", "Пустой"),
    (PNG + b"\0" * depot.MAX_ICON_BYTES, "1 МБ"),
], ids=["svg", "text", "empty", "too-big"])  # the bytes as a test id overflow the Windows environment variable
def test_only_real_pictures_become_icons(tmp_path, data, message):
    with pytest.raises(ValueError, match=message):
        depot.save_icon(tmp_path, data)
    assert depot.icon(tmp_path) is None


def test_look_is_kept_in_the_companion(tmp_path):
    look = depot.save_icon(tmp_path, PNG)
    assert look["icon"]["type"] == "image/png" and depot.icon(tmp_path) == (PNG, "image/png")
    assert depot.set_look(tmp_path, "🐭", "#aa00cc")["icon"], "emoji and colour keep the picture"
    with pytest.raises(ValueError):
        depot.set_look(tmp_path, "Кот", None)
    with pytest.raises(ValueError):
        depot.set_look(tmp_path, None, "red")
    assert depot.remove_icon(tmp_path)["icon"] is None and depot.appearance(tmp_path)["emoji"] == "🐭"


def test_studio_boards_from_the_depot_and_shows_pictures(tmp_path, shelf):
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    before = _content(shelf / "bot")
    assert client.put("/api/depot", json={"folder": str(tmp_path / "missing")}).status_code == 422
    found = client.put("/api/depot", json={"folder": str(shelf)}).json()["found"]
    engine = next(f for f in found if f["name"] == "engine")

    r = client.post("/api/connected", json={"product": engine["path"]}).json()
    assert r["companion"] == engine["companion"], "the companion goes to the depot by default"
    client.post("/api/connected", json={"product": str(shelf / "bot")})
    rows = {row["name"]: row for row in client.get("/api/connected").json()}
    assert rows["engine"]["group"] == "Theme" and rows["bot"]["group"] is None
    assert next(f for f in client.get("/api/depot").json()["found"] if f["name"] == "bot")["connected"]

    pid = rows["bot"]["id"]
    assert client.get(f"/api/connected/{pid}/icon").status_code == 404
    assert client.put(f"/api/connected/{pid}/icon", content=b"<svg/>").status_code == 422
    look = client.put(f"/api/connected/{pid}/icon", content=PNG, headers={"Content-Type": "image/png"}).json()
    picture = client.get(f"/api/connected/{pid}/icon")
    assert picture.content == PNG and picture.headers["content-type"] == "image/png"
    listed = {row["id"]: row for row in client.get("/api/connected").json()}
    assert listed[pid]["appearance"]["icon"]["sha"] == look["icon"]["sha"], "the menu gets a cache-busting hash"
    assert client.put(f"/api/connected/{pid}/appearance", json={"emoji": "🤖", "color": "#112233"}).json()["emoji"] == "🤖"
    assert client.put(f"/api/connected/{pid}/appearance", json={"emoji": "x", "script": 1}).status_code == 422
    assert client.delete(f"/api/connected/{pid}/icon").json()["icon"] is None
    assert _content(shelf / "bot") == before, "the product stays clean"


# --------------------------------------------------------------------------- folder picker

def _lnk(target, unicode=False):
    """A minimal Windows shortcut: the 0x4C header, a small ID list and LinkInfo with the local path."""
    header = bytearray(0x4C)
    struct.pack_into("<I", header, 0, 0x4C)
    header[4:20] = depot.LNK_CLSID
    struct.pack_into("<I", header, 0x14, 0x1 | 0x2)          # HasLinkTargetIDList | HasLinkInfo
    idlist = struct.pack("<H", 4) + b"\x02\x00\x00\x00"       # skipped by the reader
    head = 0x24 if unicode else 0x1C
    volume = struct.pack("<4I", 0x10, 3, 0, 0x10)             # VolumeID: size, fixed drive, serial, empty label
    ansi = (b"" if unicode else str(target).encode("ascii")) + b"\0"  # the wide path must be the one read
    body = volume + ansi + b"\0"                              # the base path, then an empty common suffix
    base = head + len(volume)
    fields = [0, head, 0x1, head, base, 0, base + len(ansi)]
    if unicode:
        fields += [head + len(body), 0]
        body += str(target).encode("utf-16-le") + b"\0\0"
    fields[0] = head + len(body)
    return bytes(header) + idlist + struct.pack(f"<{len(fields)}I", *fields) + body


@pytest.mark.parametrize("unicode", [False, True])
def test_shortcut_reader_finds_the_local_path(tmp_path, unicode):
    assert depot.lnk_target(_lnk(tmp_path / "app", unicode)) == str(tmp_path / "app")


def test_browse_lists_folders_with_marks_and_never_writes(tmp_path, shelf):
    before = _content(shelf)
    listed = depot.browse(str(shelf))
    by_name = {f["name"]: f for f in listed["folders"]}

    assert listed["path"] == str(shelf) and listed["parent"] == str(shelf.parent)
    assert sorted(by_name, key=str.lower) == ["bot", "node_modules", "notes-only", "photos", "stand", "Theme"], \
        "the companions folder is not offered"
    assert by_name["bot"]["git"] and by_name["bot"]["project"]
    assert by_name["notes-only"]["project"] and not by_name["notes-only"]["git"]
    assert not by_name["photos"]["project"] and not by_name["photos"]["shortcut"]
    assert by_name["bot"]["path"] == str(shelf / "bot")
    assert listed["roots"] and depot.browse(None)["folders"], "without a path the picker starts from the drives"
    assert _content(shelf) == before


def test_browse_hides_service_folders_and_explains_errors(tmp_path):
    for name in (".cache", "$Trash", "System Volume Information", "_buildbible", "work"):
        (tmp_path / name).mkdir()
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    assert [f["name"] for f in depot.browse(str(tmp_path))["folders"]] == ["work"]
    with pytest.raises(ValueError, match="не найдена"):
        depot.browse(str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="не найдена"):
        depot.browse(str(tmp_path / "notes.txt"))
    with pytest.raises(ValueError, match="полный путь"):
        depot.browse("relative/folder")


def test_shortcut_to_a_folder_is_a_folder_and_a_broken_one_is_skipped(tmp_path, shelf):
    place = tmp_path / "place"
    place.mkdir()
    (place / "bot.lnk").write_bytes(_lnk(shelf / "bot"))
    (place / "gone.lnk").write_bytes(_lnk(tmp_path / "missing"))
    (place / "junk.lnk").write_bytes(b"not a shortcut at all")
    (place / "half.lnk").write_bytes(_lnk(shelf / "bot")[:0x60])
    folders = depot.browse(str(place))["folders"]

    assert folders == [{"name": "bot", "path": str(shelf / "bot"), "git": True, "project": True, "shortcut": True}]


def test_shortcut_in_the_depot_root_brings_a_project_from_elsewhere(tmp_path, shelf):
    elsewhere = tmp_path / "other-disk" / "far-app"
    _git(elsewhere)
    (shelf / "Far app.lnk").write_bytes(_lnk(elsewhere))
    (shelf / "Photos.lnk").write_bytes(_lnk(shelf / "photos"))        # a folder, not a project
    (shelf / "Bot again.lnk").write_bytes(_lnk(shelf / "bot"))         # already found as a folder
    state = tmp_path / "state"
    depot.set_depot(state, str(shelf))
    found = depot.overview(state, {})["found"]
    names = [f["name"] for f in found]

    assert [(f["name"], f["path"]) for f in found if f["shortcut"]] == [("Far app", str(elsewhere))]
    assert names.count("bot") == 1 and "Photos" not in names and "Bot again" not in names


def test_folder_picker_is_for_the_owner_only(tmp_path, shelf):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    assert TestClient(app).get("/api/fs/browse", params={"path": str(shelf)}).status_code in (401, 403)
    client = owner_client(app)
    listed = client.get("/api/fs/browse", params={"path": str(shelf)}).json()
    assert {"bot", "Theme"} <= {f["name"] for f in listed["folders"]}
    missing = client.get("/api/fs/browse", params={"path": str(tmp_path / "missing")})
    assert missing.status_code == 422 and "не найдена" in missing.json()["detail"]
    assert client.get("/api/fs/browse").json()["path"] is None


# --------------------------------------------------------------------------- filesystem boundaries

def _directory_link(link, target):
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def _forbid_external_read(monkeypatch, outside):
    """Fail at the read itself, even when the returned overview would hide the content."""
    for method in ("read_text", "read_bytes", "iterdir"):
        original = getattr(Path, method)

        def checked(path, *args, _original=original, **kwargs):
            assert not is_inside(path.resolve(), outside.resolve()), "read outside the selected folder through a link"
            return _original(path, *args, **kwargs)

        monkeypatch.setattr(Path, method, checked)


@pytest.mark.parametrize("nested", [False, True])
def test_overview_does_not_follow_directory_links(tmp_path, monkeypatch, nested):
    selected, outside, state = tmp_path / "selected", tmp_path / "outside", tmp_path / "state"
    selected.mkdir()
    _git(outside / "project", "https://example.invalid/external-sentinel.git")
    parent = selected / "group" if nested else selected
    parent.mkdir(exist_ok=True)
    _directory_link(parent / "linked-project", outside / "project")
    depot.set_depot(state, str(selected))
    _forbid_external_read(monkeypatch, outside)

    assert depot.overview(state, {})["found"] == []


def test_overview_does_not_read_linked_git_metadata(tmp_path, monkeypatch):
    selected, outside, state = tmp_path / "selected", tmp_path / "outside", tmp_path / "state"
    local = selected / "local"
    _write(local, "README.md", "# Local fixture\n")
    _git(outside, "https://example.invalid/external-sentinel.git")
    _directory_link(local / ".git", outside / ".git")
    depot.set_depot(state, str(selected))
    _forbid_external_read(monkeypatch, outside)

    found = depot.overview(state, {})["found"]
    assert len(found) == 1 and found[0]["name"] == "local"
    assert found[0]["origin"] is None and found[0]["git"] is False


if os.name != "nt":  # File symlinks require a privilege on Windows; junctions above are checked there.
    def test_overview_does_not_read_linked_git_config(tmp_path, monkeypatch):
        selected, outside, state = tmp_path / "selected", tmp_path / "outside", tmp_path / "state"
        local = selected / "local"
        (local / ".git").mkdir(parents=True)
        _git(outside, "https://example.invalid/external-sentinel.git")
        (local / ".git/config").symlink_to(outside / ".git/config")
        depot.set_depot(state, str(selected))
        _forbid_external_read(monkeypatch, outside)

        found = depot.overview(state, {})["found"]
        assert len(found) == 1 and found[0]["origin"] is None


def test_folder_picker_does_not_offer_directory_links(tmp_path):
    selected, outside = tmp_path / "selected", tmp_path / "outside"
    selected.mkdir()
    _write(outside, "README.md")
    _directory_link(selected / "linked", outside)

    assert depot.browse(str(selected))["folders"] == []


@pytest.mark.parametrize("nested", [False, True])
def test_folder_picker_rejects_linked_path_components(tmp_path, nested):
    outside, link = tmp_path / "outside", tmp_path / "linked"
    (outside / "child").mkdir(parents=True)
    _directory_link(link, outside)

    with pytest.raises(ValueError, match="ссыл|junction"):
        depot.browse(str(link / "child" if nested else link))


def test_shortcut_preserves_explicit_external_folder_but_rejects_linked_target(tmp_path):
    selected, outside, link = tmp_path / "selected", tmp_path / "outside", tmp_path / "linked"
    selected.mkdir()
    _git(outside / "project", "https://example.invalid/plain-project.git")
    _directory_link(link, outside)
    (selected / "Explicit.lnk").write_bytes(_lnk(outside / "project", unicode=True))
    (selected / "Indirect.lnk").write_bytes(_lnk(link / "project", unicode=True))
    state = tmp_path / "state"
    depot.set_depot(state, str(selected))

    found = depot.overview(state, {})["found"]
    assert [(f["name"], f["path"], f["shortcut"]) for f in found] == [
        ("Explicit", str(outside / "project"), True)
    ]
    assert [f["name"] for f in depot.browse(str(selected))["folders"]] == ["Explicit"]


if os.name != "nt":
    def test_shortcut_file_cannot_itself_be_a_symlink(tmp_path, monkeypatch):
        selected, outside, state = tmp_path / "selected", tmp_path / "outside", tmp_path / "state"
        selected.mkdir()
        _git(outside / "project")
        (outside / "source.lnk").write_bytes(_lnk(outside / "project", unicode=True))
        (selected / "linked.lnk").symlink_to(outside / "source.lnk")
        depot.set_depot(state, str(selected))
        _forbid_external_read(monkeypatch, outside)

        assert depot.overview(state, {})["found"] == []
        assert depot.browse(str(selected))["folders"] == []


def test_overview_refuses_saved_folder_replaced_by_a_link(tmp_path, monkeypatch):
    selected, outside, state = tmp_path / "selected", tmp_path / "outside", tmp_path / "state"
    selected.mkdir()
    _git(outside / "project", "https://example.invalid/external-sentinel.git")
    depot.set_depot(state, str(selected))
    selected.rename(tmp_path / "original")
    _directory_link(selected, outside)
    _forbid_external_read(monkeypatch, outside)

    assert depot.overview(state, {}) == {"depot": str(selected), "missing": True, "found": []}


def test_depot_setting_rejects_linked_path_without_saving_it(tmp_path):
    outside, link, state = tmp_path / "outside", tmp_path / "linked", tmp_path / "state"
    (outside / "projects").mkdir(parents=True)
    _directory_link(link, outside)

    with pytest.raises(ValueError, match="ссыл|junction"):
        depot.set_depot(state, str(link / "projects"))
    assert depot.get_depot(state) is None
