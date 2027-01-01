"""V-221: a mark stays with a file whose contents are the same, whatever became of its time."""
import json
import os
import time

import pytest

from buildbible.extensions.workbench import review_board as board, review_guide as guide, review_movements as movements, review_same as same, review_store
from buildbible.onboarding.adopt import adopt_project
from buildbible.storage.safe_io import exclusive_lock

KEY = "product:art/hero.png"


@pytest.fixture
def film(tmp_path, monkeypatch):
    monkeypatch.setattr(same, "EVERY", 0.0)
    product, companion, state = tmp_path / "film", tmp_path / "_buildbible" / "film", tmp_path / "state"
    (product / "art").mkdir(parents=True), state.mkdir()
    (product / "art" / "hero.png").write_bytes(b"first")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    adopt_project(product, companion, project_id="film", db_path=state / "buildbible.db")
    return product / "art" / "hero.png", companion, state


def _ask(state, action, **more):
    return board._run_action(action, {"project_id": "film", **more}, state)


def _say(state, **more):
    return _ask(state, "save_verdict", item_key=KEY, root="product", path="art/hero.png", kind="image", **more)


def _anew(file, contents, later=60.0):
    file.write_bytes(contents)
    os.utime(file, (time.time() + later,) * 2)


def _stale(state):
    return _ask(state, "list_verdicts", item_key=KEY)["verdicts"][KEY]["stale"]


@pytest.mark.parametrize("said", [{"verdict": "like", "comment": ""}, {"verdict": "rework", "comment": "Светлее"}, {"verdict": "", "comment": "Подумаю"}])
def test_the_same_file_of_another_time_keeps_the_mark(film, said):
    file, companion, state = film
    _say(state, **said)
    given = _ask(state, "list_verdicts")["verdicts"][KEY]
    _anew(file, b"first")
    assert not _stale(state)
    kept = json.loads((companion / "review" / "marks.json").read_text(encoding="utf-8"))[KEY]
    assert kept["same_at"] == pytest.approx(file.stat().st_mtime) and (kept["verdict"], kept["updated_at"]) == (given["verdict"], given["updated_at"])
    _anew(file, b"second", 120)
    assert _stale(state)
    _anew(file, b"first", 180)  # another branch and back
    assert not _stale(state)


def test_a_remark_alone_knows_its_version_too(film):
    file, _companion, state = film
    _ask(state, "save_remark", item_key=KEY, root="product", path="art/hero.png", kind="image", remark={"text": "Темно"})
    _anew(file, b"first")
    assert not _stale(state)
    _anew(file, b"second", 120)
    assert _stale(state)


def test_a_remark_does_not_vouch_for_a_version_its_mark_has_not_seen(film):
    """A mark of an earlier Studio does not know its contents: words added to it after the file was changed must not teach it the new ones."""
    file, companion, state = film
    _say(state, verdict="like", comment="")
    marks = companion / "review" / "marks.json"
    data = json.loads(marks.read_text(encoding="utf-8"))
    data[KEY].pop("sha256")
    marks.write_text(json.dumps(data), encoding="utf-8")
    _anew(file, b"second")
    _ask(state, "save_remark", item_key=KEY, root="product", path="art/hero.png", kind="image", remark={"text": "Темно"})
    assert "sha256" not in json.loads(marks.read_text(encoding="utf-8"))[KEY] and _stale(state)


def test_a_new_mark_forgets_what_was_found_of_the_former(film):
    file, companion, state = film
    _say(state, verdict="like", comment="")
    _anew(file, b"first", -5)
    _anew(file, b"first")
    assert not _stale(state)
    _say(state, verdict="rework", comment="Светлее")
    assert "same_at" not in json.loads((companion / "review" / "marks.json").read_text(encoding="utf-8"))[KEY]


def test_many_files_are_looked_through_in_turns(film, monkeypatch):
    """A whole project written anew: the board answers in time, and the rest is found out the next times."""
    file, _companion, state = film
    keys = []
    for n in range(4):
        one = file.with_name(f"n{n}.png")
        one.write_bytes(bytes([n]))
        keys.append(f"product:art/{one.name}")
        _ask(state, "save_verdict", item_key=keys[-1], verdict="like", comment="", root="product", path=f"art/{one.name}", kind="image")
    for n in range(4):
        _anew(file.with_name(f"n{n}.png"), bytes([n]))
    read = same._sha
    monkeypatch.setattr(same, "AT_ONCE", 0.05)
    monkeypatch.setattr(same, "_sha", lambda path: (time.sleep(0.06), read(path))[1])
    left = []
    for _ in keys:
        marks = board._load_verdicts(state, "film")
        left.append(sum(guide.outdated(marks[key], movements.written(state, "film", key)) for key in keys))
    assert left == [3, 2, 1, 0]


def test_the_bin_holding_the_marks_does_not_wait_for_itself(film):
    """It reads them under their own lock; what is found out about the files would be written into the same one."""
    file, companion, state = film
    _say(state, verdict="like", comment="")
    _anew(file, b"first")
    with review_store.as_they_lie(), exclusive_lock(companion / "review" / "marks.json", 1):
        assert "same_at" not in board._load_verdicts(state, "film")[KEY]
    assert not _stale(state)
