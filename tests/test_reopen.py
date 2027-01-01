"""V-192: a project BuildBible already keeps, opened at another place with its history. Every folder is made up; git is real."""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import changes as ch, work
from buildbible.onboarding.adopt import adopt_project, choose_queue
from buildbible.onboarding.brief import build_brief
from buildbible.onboarding.disconnect import disconnect_project
from buildbible.onboarding.reopen import NeedsWord, _lies, look, open_ready
from buildbible.server.app import create_app
from conftest import owner_client
from test_relink import _git, _hashes, _product, _product_path


def _rows(folder, db):
    said = look(folder, db_path=db)
    assert not said["cut"]
    return said["projects"]


def _plain(folder):
    folder.mkdir(parents=True)
    (folder / "TASKS.md").write_text("- [ ] **T1 Написать главу.**\n", encoding="utf-8")
    return folder


@pytest.fixture
def old(tmp_path):
    """Another computer: two projects side by side, their histories in ``_buildbible``."""
    shelf, db = tmp_path / "old", tmp_path / "old_state" / "buildbible.db"
    _product(shelf / "part")
    _plain(shelf / "book")
    for name in ("part", "book"):
        adopt_project(shelf / name, shelf / "_buildbible" / name, name={"part": "Деталь", "book": "Книга"}[name], project_id=name, db_path=db)
    work.take(shelf / "_buildbible" / "book", "сценарист", "T1", "начал")
    return shelf


@pytest.fixture
def new(tmp_path, old):
    """The new computer: everything was carried over, the old place is gone, nothing is in the list yet."""
    shelf = tmp_path / "new" / "projects"
    shelf.parent.mkdir()
    shutil.move(str(old), str(shelf))
    return shelf, tmp_path / "new_state" / "buildbible.db"


def test_the_product_is_found_as_it_lay_from_its_history(new):
    shelf, db = new
    rows = _rows(shelf / "_buildbible", db)
    assert [(r["name"], r["state"], r["product"]) for r in rows] == [("Книга", "ready", str(shelf / "book")), ("Деталь", "ready", str(shelf / "part"))]
    assert all("/old/" in r["was"] for r in rows)
    assert [r["id"] for r in _rows(shelf, db)] == ["book", "part"]  # he may show the folder above it too


def test_it_opens_with_its_history_and_every_path_is_of_the_new_place(new):
    shelf, db = new
    before, journal = _hashes(shelf / "part"), (shelf / "_buildbible" / "part" / "events" / "events.jsonl")
    was = journal.read_bytes() if journal.exists() else b""
    made = open_ready(shelf / "_buildbible" / "part", db_path=db)
    assert made["project_id"] == "part" and made["product"] == str(shelf / "part") and not made["already"]
    assert Path(_product_path(db).uri_or_path) == shelf / "part" and _hashes(shelf / "part") == before
    assert journal.read_bytes().startswith(was)
    event = ch.read_events(shelf / "_buildbible" / "part")[-1]
    assert event["kind"] == "product_moved" and event["identity_basis"] == "git_common_commit"
    left = [p.name for p in (shelf / "_buildbible" / "part").rglob("*") if p.is_file() and p.name != "events.jsonl" and b"/old/" in p.read_bytes().replace(b"\\", b"/")]
    assert left == []
    assert build_brief(shelf / "_buildbible" / "part")["queue"]["display_path"] == "TASKS.md"
    assert open_ready(shelf / "_buildbible" / "part", db_path=db)["already"]  # a second time changes nothing
    assert len(ch.read_events(shelf / "_buildbible" / "part")) == len([e for e in was.splitlines() if e.strip()]) + 1


def test_without_git_his_word_is_needed(new):
    shelf, db = new
    with pytest.raises(ValueError, match="в папке его нет"):
        open_ready(shelf / "_buildbible" / "book", db_path=db)
    assert _rows(shelf / "_buildbible", db)[0]["state"] == "ready"  # a refusal leaves nothing half done
    open_ready(shelf / "_buildbible" / "book", same=True, db_path=db)
    kinds = [(e["by"], e["kind"]) for e in ch.read_events(shelf / "_buildbible" / "book")]
    assert kinds[0] == ("agent:сценарист", "take") and kinds[-1] == ("owner", "product_moved")


def test_a_product_that_lies_elsewhere_is_shown_by_him(new, tmp_path):
    shelf, db = new
    far = tmp_path / "far" / "the part"
    far.parent.mkdir()
    shutil.move(str(shelf / "part"), str(far))
    assert [r["state"] for r in _rows(shelf / "_buildbible" / "part", db)] == ["lost"]
    with pytest.raises(ValueError, match="не нашлась"):
        open_ready(shelf / "_buildbible" / "part", db_path=db)
    other = _product(tmp_path / "other", origin="https://example.invalid/team/other.git", text="чужое\n")
    with pytest.raises(ValueError, match="другой проект"):
        open_ready(shelf / "_buildbible" / "part", other, same=True, db_path=db)  # his word does not outweigh what git says
    assert open_ready(shelf / "_buildbible" / "part", far, db_path=db)["product"] == str(far)


def test_one_project_is_not_kept_twice(old, tmp_path):
    """A copy was made and the old one still works: it is not taken away from where it is connected."""
    db = tmp_path / "old_state" / "buildbible.db"
    shutil.copytree(old, tmp_path / "copy")
    row = next(r for r in _rows(tmp_path / "copy" / "_buildbible", db) if r["id"] == "part")
    assert row["state"] == "taken" and Path(row["from"]) == old / "_buildbible" / "part"
    with pytest.raises(ValueError, match="уже подключён"):
        open_ready(tmp_path / "copy" / "_buildbible" / "part", db_path=db)
    assert _rows(old / "_buildbible", db)[0]["state"] == "connected"


@pytest.mark.parametrize("step", ["ProjectStore.save_project", "adopt_project", "adopt.render_mapping", "_readme", "ch._append_locked"])
def test_a_failure_leaves_it_as_it_was(new, monkeypatch, step):
    """At whatever step the disk gives up, the history and the list are what they were before it."""
    shelf, db = new
    companion, where = shelf / "_buildbible" / "part", "buildbible.onboarding.reopen." + step
    (companion / "onboarding" / "his own.txt").write_text("заметка", encoding="utf-8")
    if step.startswith("adopt."):
        where = "buildbible.onboarding." + step
    elif step.startswith("ch."):
        where = "buildbible.onboarding.relink." + step
    before = {k: v for k, v in _hashes(companion).items() if not k.endswith(".lock")}

    def full(*args, **kwargs):
        raise OSError("диск полон")

    monkeypatch.setattr(where, full)
    with pytest.raises(ValueError, match="история осталась как была.*диск полон"):
        open_ready(companion, db_path=db)
    assert {k: v for k, v in _hashes(companion).items() if not k.endswith(".lock")} == before and _rows(companion, db)[0]["state"] == "ready"
    monkeypatch.undo()
    assert open_ready(companion, db_path=db)["project_id"] == "part"


def test_it_is_moved_to_another_disk_of_the_same_computer(old, tmp_path):
    """The list still names the old folder, which is gone: he is asked, for the disk may only be unplugged, and his yes is enough."""
    db, shelf = tmp_path / "old_state" / "buildbible.db", tmp_path / "disk G" / "projects"
    notes = _plain(tmp_path / "notes")
    adopt_project(old / "part", old / "_buildbible" / "part", project_id="part", private_paths=[notes], db_path=db)
    shelf.parent.mkdir()
    shutil.move(str(old), str(shelf))
    companion = shelf / "_buildbible" / "part"
    assert [r["state"] for r in _rows(shelf, db)] == ["ready", "ready"]
    before = _hashes(companion)
    with pytest.raises(NeedsWord, match="Если это отключённый диск"):
        open_ready(companion, db_path=db)
    assert _hashes(companion) == before
    made = open_ready(companion, same=True, db_path=db)
    assert made["lost"] == []  # a private folder that has stayed where it was is the same one on this computer
    assert Path(_product_path(db).uri_or_path) == shelf / "part" and _rows(companion, db)[0]["state"] == "connected"


@pytest.mark.parametrize("kind", ["git", "plain"])
def test_another_project_at_the_very_same_path_is_not_taken_for_it(old, tmp_path, kind):
    """The new computer has something else at the path the history names."""
    name = {"git": "part", "plain": "book"}[kind]
    shutil.move(str(old / "_buildbible" / name), str(tmp_path / "carried"))
    shutil.move(str(old / name), str(tmp_path / "away"))
    (_product(old / name, origin="https://example.invalid/team/other.git", text="чужое\n") if kind == "git" else _plain(old / name))
    db = tmp_path / "new_state" / "buildbible.db"
    with pytest.raises(NeedsWord if kind == "plain" else ValueError, match="без git|папке его нет|другой проект"):
        open_ready(tmp_path / "carried", db_path=db)
    if kind == "git":
        with pytest.raises(ValueError, match="другой проект"):
            open_ready(tmp_path / "carried", same=True, db_path=db)


@pytest.mark.parametrize("change, asks", [
    ("no address from the start", None), ("address is gone", "адрес репозитория другой"), ("git is gone", "git нет"),
    ("a fresh copy without the last commit", "Адрес репозитория тот же")])
def test_what_git_shows_and_what_it_leaves_to_him(tmp_path, change, asks):
    shelf, db = tmp_path / "old", tmp_path / "new_state" / "buildbible.db"
    part = _product(shelf / "part", origin=None if change == "no address from the start" else "https://example.invalid/team/part.git")
    if change.startswith("a fresh"):
        shutil.copytree(part, tmp_path / "fresh")
        (part / "more.md").write_text("ещё\n", encoding="utf-8")
        _git(part, "add", "."), _git(part, "commit", "-m", "not sent anywhere")
    adopt_project(part, shelf / "_buildbible" / "part", project_id="part", db_path=tmp_path / "old_state" / "buildbible.db")
    shutil.move(str(shelf), str(tmp_path / "new"))
    now, companion = tmp_path / "new" / "part", tmp_path / "new" / "_buildbible" / "part"
    if change == "address is gone":
        _git(now, "remote", "remove", "origin")
    elif change == "git is gone":
        now = _plain(tmp_path / "unpacked")
    elif asks:
        now = tmp_path / "fresh"
    if asks:
        with pytest.raises(NeedsWord, match=asks):
            open_ready(companion, now, db_path=db)
    assert open_ready(companion, now, same=bool(asks), db_path=db)["product"] == str(now)
    assert ch.read_events(companion)[-1]["identity_basis"] == ("owner_confirmed" if asks else "git_common_commit")


def test_his_task_list_and_private_folders_go_with_it(tmp_path):
    shelf, far = tmp_path / "old", _plain(tmp_path / "another disk" / "docs")
    part = _product(shelf / "part")
    (part / "docs").mkdir()
    (part / "docs" / "NEXT.md").write_text("- [ ] **T7 Седьмая.**\n", encoding="utf-8")
    notes, companion = _plain(shelf / "notes"), shelf / "_buildbible" / "part"
    (notes / "PLAN.md").write_text("- [ ] **N1 Личная.**\n", encoding="utf-8")
    adopt_project(part, companion, name="Деталь", project_id="part", private_paths=[far, notes], db_path=tmp_path / "old_state" / "buildbible.db")
    choose_queue(companion, "private_extra_2", "PLAN.md")
    there = tmp_path / "computer" / "new"
    there.parent.mkdir()
    shutil.move(str(shelf), str(there))
    companion, db = there / "_buildbible" / "part", tmp_path / "new_state" / "buildbible.db"
    made = open_ready(companion, db_path=db)
    # a folder that happens to be at the same full path of another computer is not read: he shows it himself
    assert [Path(p) for p in made["lost"]] == [far]
    said = {s["source_id"]: Path(s["uri_or_path"]) for s in json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))["sources"]}
    assert said == {"product": there / "part", "private_extra_2": there / "notes"}
    assert [i["id"] for i in build_brief(companion)["queue"]["items"]] == ["N1"]

    choose_queue(companion, "product", "docs/NEXT.md")
    shutil.move(str(there), str(tmp_path / "newer"))
    open_ready(tmp_path / "newer" / "_buildbible" / "part", db_path=tmp_path / "newer_state" / "buildbible.db")
    assert [i["id"] for i in build_brief(tmp_path / "newer" / "_buildbible" / "part")["queue"]["items"]] == ["T7"]


def test_taken_off_the_list_and_put_back_it_keeps_its_name_and_folders(old, tmp_path):
    db, notes = tmp_path / "old_state" / "buildbible.db", _plain(tmp_path / "notes")
    for name in ("part", "book"):
        adopt_project(old / name, old / "_buildbible" / name, project_id=name, private_paths=[notes], db_path=db)
        disconnect_project(name, [], db_path=db, state_dir=db.parent)
    with owner_client(create_app(db_path=db)) as owner:
        for name, title in (("part", "Деталь"), ("book", "Книга")):  # nothing was carried anywhere: there is nothing to ask
            made = owner.post("/api/connected", json={"product": str(old / name), "companion": str(old / "_buildbible" / name), "private": []})
            assert made.status_code == 200, made.text
            row = next(r for r in owner.get("/api/connected").json() if r["id"] == name)
            assert row["name"] == title and [Path(p) for p in row["private_extra"]] == [notes]
    assert all(e["kind"] != "product_moved" for e in ch.read_events(old / "_buildbible" / "part"))


def test_the_whole_shelf_is_shown_and_what_cannot_be_read_hides_nothing(new, tmp_path, monkeypatch):
    shelf, db = new
    kept = shelf / "_buildbible"
    (kept / "kids").mkdir()
    shutil.move(str(kept / "book"), str(kept / "kids" / "book"))
    broken, closed = kept / "torn" / ".buildbible", kept / "closed"
    broken.mkdir(parents=True), closed.mkdir()
    (broken / "project.json").write_text("{", encoding="utf-8")
    is_file = Path.is_file

    def refused(path, *args, **kwargs):
        if closed in path.parents:
            raise PermissionError(13, "нет доступа", str(path))
        return is_file(path, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", refused)
    for top in (kept, shelf, shelf.parent):
        rows = {r["name"]: r["state"] for r in _rows(top, db)}
        assert rows == {"Деталь": "ready", "torn": "broken", "Книга": "lost"}, top  # the book no longer lies as it lay from its history
    assert "не читается" in next(r["why"] for r in _rows(kept, db) if r["state"] == "broken")
    monkeypatch.setattr("buildbible.onboarding.reopen.MANY", 2)
    assert look(shelf, db_path=db)["cut"]


def test_two_projects_with_one_id_are_told_apart(new, tmp_path):
    shelf, db = new
    adopt_project(_plain(tmp_path / "mine" / "book"), tmp_path / "mine" / "history", name="Моя", project_id="book", db_path=db)
    row = _rows(shelf / "_buildbible" / "book", db)[0]
    assert row["state"] == "namesake" and Path(row["from"]) == tmp_path / "mine" / "history"
    with pytest.raises(ValueError, match="другой проект с тем же"):
        open_ready(shelf / "_buildbible" / "book", same=True, db_path=db)


def test_a_torn_line_of_the_journal_and_a_strange_readme_do_not_keep_it_shut(new):
    shelf, db = new
    companion = shelf / "_buildbible" / "part"
    ch.record_owner_event(companion, "note", "T1", "важное")
    with (companion / "events" / "events.jsonl").open("ab") as journal:
        journal.write(b'{"id": "e-1", "ki')
    (companion / "README.md").write_bytes("Моё описание".encode("cp1251"))
    open_ready(companion, db_path=db)
    assert [e["kind"] for e in ch.read_events(companion)][-2:] == ["note", "product_moved"]
    assert (companion / "README.md").read_bytes().decode("cp1251") == "Моё описание"


def test_an_ordinary_folder_says_what_is_needed(tmp_path):
    (tmp_path / "photos").mkdir()
    assert look(tmp_path / "photos", db_path=tmp_path / "s" / "b.db") == {"projects": [], "cut": False}
    with pytest.raises(ValueError, match="_buildbible"):
        open_ready(tmp_path / "photos", db_path=tmp_path / "s" / "b.db")


@pytest.mark.parametrize("own, product, here, expected", [
    ("D:/Projects/_buildbible/Part", "D:/projects/Part", "/home/me/work/_buildbible/Part", "/home/me/work/Part"),
    ("D:\\Projects\\_buildbible\\kids\\Part", "D:\\Projects\\kids\\Part", "/srv/_buildbible/kids/Part", "/srv/kids/Part"),
    ("D:/Notes/Part", "C:/Part", "/home/me/Part", None)])
def test_the_way_between_the_two_is_read_from_paths_of_another_system(own, product, here, expected):
    found = _lies(product, own, Path(here))
    assert (found and found.as_posix().removeprefix(found.drive)) == expected


def test_the_studio_opens_it(new, tmp_path):
    shelf, db = new
    app = create_app(db_path=db)
    with TestClient(app) as guest:
        assert guest.post("/api/connected/open", json={"folder": str(shelf / "_buildbible" / "part")}).status_code in (401, 403)
        assert guest.post("/api/connected/ready", json={"folder": str(shelf)}).status_code in (401, 403)
    with owner_client(app) as owner:
        rows = owner.post("/api/connected/ready", json={"folder": str(shelf / "_buildbible")}).json()["projects"]
        assert [r["state"] for r in rows] == ["ready", "ready"]
        assert owner.post("/api/connected/open", json={"folder": rows[1]["folder"]}).json()["project_id"] == "part"
        # the usual way finds the history by itself too: the product is ticked in the list of found projects
        body = {"product": str(shelf / "book"), "companion": str(shelf / "_buildbible" / "book"), "private": []}
        refused = owner.post("/api/connected", json=body)
        assert refused.status_code == 409 and "это тот же проект?" in refused.json()["detail"]
        assert owner.post("/api/connected", json={**body, "same": True}).json()["project_id"] == "book"
        assert {p["id"] for p in owner.get("/api/connected").json()} == {"part", "book"}


def test_the_command_line_does_the_same(new, monkeypatch, capsys):
    shelf, db = new
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(db.parent))
    assert cli.main(["open", str(shelf / "_buildbible"), "--list"]) == 0
    assert [r["id"] for r in json.loads(capsys.readouterr().out)["projects"]] == ["book", "part"]
    assert cli.main(["open", str(shelf / "_buildbible" / "part")]) == 0
    assert json.loads(capsys.readouterr().out)["project_id"] == "part"
    with pytest.raises(SystemExit):
        cli.main(["open", str(shelf / "_buildbible" / "book")])
    assert "--same" in capsys.readouterr().err
