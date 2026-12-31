"""«Просмотр и оценка» opens with what was found last time, and only then the folders are walked (V-189)."""
from __future__ import annotations

import json
import os

import pytest

from buildbible.extensions.workbench import review_attention, review_board, review_files, review_opening
from buildbible.onboarding import jobs, last_answers, owner_bin
from buildbible.server.app import create_app
from conftest import owner_client


@pytest.fixture
def opened(tmp_path):
    state, product = tmp_path / "state", tmp_path / "prod"
    (product / "v").mkdir(parents=True)
    state.mkdir()
    for name in ("walk.mp4", "run.mp4"):
        (product / "v" / name).write_bytes(b"x")
    owner = owner_client(create_app(db_path=state / "buildbible.db"))
    pid = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()["project_id"]

    def act(action, **payload):
        said = owner.post("/api/workbench/tools/review-board/action", json={"action": action, "payload": {"project_id": pid, **payload}})
        assert said.status_code == 200, said.text
        return said.json()
    act.state, act.product, act.companion, act.pid = state, product, tmp_path / "comp", pid
    yield act
    jobs.OPERATIONS.pop("review-export-verdicts", None)
    jobs.TOOLS.pop("review-board", None)


def names(told):
    return sorted(c["name"] for folders in told["files"].values() for cells in folders.values() for c in cells)


def test_the_first_opening_says_that_nothing_is_known_yet_and_the_next_one_shows_the_files_without_a_walk(opened, monkeypatch):
    first = opened("open_board")
    assert first["files"] == {} and first["marks"]["verdicts"] == {}
    assert [(s["id"], s["available"], s["temp"]) for s in first["sources"]][0] == ("product", True, False)
    walked = opened("list_files", roots=["product"], seen={})["roots"]["product"]
    monkeypatch.setattr(review_files.vf, "find_files", lambda *_a, **_k: pytest.fail("the folders are not walked to open the board"))
    known = opened("open_board")["files"]["product"]
    assert names(known) == ["run.mp4", "walk.mp4"] and known == walked


def test_a_mark_given_since_is_there_at_once_though_the_files_are_those_of_the_last_time(opened):
    opened("list_files", roots=["product"], seen={})
    opened("list_verdicts", attention=True)
    key = "product:v/walk.mp4"
    opened("save_verdict", item_key=key, root="product", path="v/walk.mp4", kind="video", verdict="like", comment="",
           seen_modified=(opened.product / "v/walk.mp4").stat().st_mtime)
    assert opened("open_board")["marks"]["verdicts"][key]["verdict"] == "like"


def test_the_last_look_at_the_takes_is_told_first_and_a_new_one_replaces_it(opened, monkeypatch):
    looks = []
    monkeypatch.setattr(review_attention, "snapshot", lambda *_a, **_k: looks.append(1) or {"product:v/walk.mp4": {"bucket": "waits", "look": len(looks)}})
    of = lambda said: said["attention"]["product:v/walk.mp4"]["look"]  # noqa: E731
    assert of(opened("open_board")["marks"]) == 1, "nothing is known: it is looked at"
    assert of(opened("open_board")["marks"]) == 1 and len(looks) == 1
    assert of(opened("list_verdicts", attention=True)) == 2, "the page asks for the truth right after"
    assert of(opened("open_board")["marks"]) == 2


def test_what_the_page_has_is_not_told_again(opened):
    whole = opened("list_verdicts", attention=True, seen="")
    assert "same" not in whole and whole["verdicts"] == {}
    assert opened("list_verdicts", attention=True, seen=whole["sign"]) == {"project_id": opened.pid, "same": True, "sign": whole["sign"]}
    opened("save_verdict", item_key="product:v/run.mp4", root="product", path="v/run.mp4", kind="video", verdict="rework", comment="",
           seen_modified=(opened.product / "v/run.mp4").stat().st_mtime)
    assert opened("list_verdicts", attention=True, seen=whole["sign"])["verdicts"]
    assert "sign" not in opened("list_verdicts"), "an agent that does not ask for it gets the answer it knows"


def test_a_list_made_by_other_settings_or_of_another_folder_is_not_shown(opened, monkeypatch):
    opened("list_files", roots=["product"], seen={})
    opened("set_board_settings", roots={"product": {"under": [], "skip": ["v"]}})
    assert "product" not in opened("open_board")["files"], "he has just hidden these"
    assert names(opened("list_files", roots=["product"], seen={})["roots"]["product"]) == []
    assert names(opened("open_board")["files"]["product"]) == []


def test_what_went_to_the_bin_does_not_come_back_for_a_moment(opened, monkeypatch):
    opened("list_files", roots=["product"], seen={})
    (opened.product / "v/walk.mp4").unlink()
    monkeypatch.setattr(owner_bin, "taken", lambda _c: {"product:v/walk.mp4": {"at": "2026-12-31T00:00:00Z", "modified": 1}})
    known = opened("open_board")["files"]["product"]
    assert names(known) == ["run.mp4"] and known["sign"] == "", "so the walk tells its list whole"


def test_a_broken_or_missing_cache_costs_only_time(opened):
    opened("list_files", roots=["product"], seen={})
    kept = list((opened.state / "cache" / "review_board").glob("*.json"))
    assert kept
    for file in kept:
        file.write_text("{", encoding="utf-8")
    assert opened("open_board")["files"] == {}
    for file in kept:
        file.unlink()
    opened("list_files", roots=["product"], seen={})
    assert names(opened("open_board")["files"]["product"]) == ["run.mp4", "walk.mp4"], "it is written again though the list is the same"
    assert not list((opened.state / "cache" / "review_board").glob("*.part"))


def test_the_same_list_is_not_written_twice(opened):
    opened("list_files", roots=["product"], seen={})
    file = last_answers.file_of(opened.state, "review_board", f"{opened.pid}|files:product")
    os.utime(file, (1, 1))
    opened("list_files", roots=["product"], seen={})
    assert file.stat().st_mtime == 1
    (opened.product / "v/new.mp4").write_bytes(b"x")
    opened("list_files", roots=["product"], seen={})
    assert file.stat().st_mtime > 1 and "new.mp4" in json.dumps(json.loads(file.read_text(encoding="utf-8")))


def test_a_project_that_is_not_connected_is_refused(tmp_path):
    with pytest.raises(ValueError, match="не подключён"):
        review_board._run_action("open_board", {"project_id": "nobody"}, tmp_path)
