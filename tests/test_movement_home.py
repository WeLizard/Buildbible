"""Every recording lives on one screen (V-203): what belongs to a movement is judged in «Анимация персонажа», the rest on the board."""
from __future__ import annotations

import json

import pytest

from buildbible.extensions.workbench import review_board, review_guide
from buildbible.onboarding import jobs
from buildbible.server.app import create_app
from conftest import owner_client

MAP = {"stages": ["Проба", "Риг"], "tracks": [{"prefix": "a", "title": "Герой", "folders": [["shots"], ["rig"]]}]}


@pytest.fixture
def project(tmp_path):
    state, product = tmp_path / "state", tmp_path / "prod"
    state.mkdir()
    for name in ("shots/a01_walk_v01.mp4", "shots/a01_walk_v02.mp4", "rig/a01_walk_v01.mp4", "shots/a02_run.mp4", "faces/a01_smile.mp4", "props/lamp.mp4", "voice/hello.mp4"):
        (product / name).parent.mkdir(parents=True, exist_ok=True)
        (product / name).write_bytes(name.encode())
    owner = owner_client(create_app(db_path=state / "buildbible.db"))
    pid = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()["project_id"]

    def act(action, **payload):
        said = owner.post("/api/workbench/tools/review-board/action", json={"action": action, "payload": {"project_id": pid, **payload}})
        assert said.status_code == 200, said.text
        return said.json()
    act.product, act.pid = product, pid
    yield act
    jobs.OPERATIONS.pop("review-export-verdicts", None)
    jobs.TOOLS.pop("review-board", None)


def draw_map(project, *more):
    (project.product / "docs").mkdir(exist_ok=True)
    (project.product / review_guide.GUIDE).write_text(json.dumps({**MAP, "tracks": [*MAP["tracks"], *more]}, ensure_ascii=False), encoding="utf-8")


def side_view(project):
    """A recording of a01 that lies in the folder of another character: it is a material of a01, not an attempt."""
    draw_map(project, {"prefix": "b", "title": "Другой", "folders": [["other"], ["other/rig"]]})
    (project.product / "other").mkdir()
    (project.product / "other/a01_side.mp4").write_bytes(b"side")


def test_the_board_is_told_which_files_are_judged_on_the_screen_of_movements(project):
    draw_map(project)
    told = project("list_verdicts", attention=True, movements=True)["movements"]
    assert {k: v["code"] for k, v in told.items() if k.startswith("product:shots/") or k.startswith("product:rig/")} == {
        "product:shots/a01_walk_v01.mp4": "a01", "product:shots/a01_walk_v02.mp4": "a01", "product:rig/a01_walk_v01.mp4": "a01", "product:shots/a02_run.mp4": "a02"}
    assert "product:props/lamp.mp4" not in told and "product:voice/hello.mp4" not in told, "a thing and a voice stay on the board"
    assert project("open_board")["marks"]["movements"] == told, "it is known before the folders are walked"


def test_what_the_screen_of_movements_shows_is_exactly_what_leaves_the_board(project):
    """No file may vanish from both screens: everything told to the board is an attempt there or stands in «Видео движений»."""
    draw_map(project)
    told = project("list_verdicts", attention=True, movements=True)["movements"]
    shown = {key for m in project("list_movements")["movements"] for step in m["steps"] for a in step for key in (a["key"], a["video"], a["model"]) if key}
    assert all(v.get("open", key) in shown for key, v in told.items()), "the board leads to an attempt, never to a file that opens as a stranger"
    videos = {v["key"]: v for v in project("list_movement_videos", limit=200)["videos"]}
    assert told and all(key in shown or videos[key]["role"] != "unassigned" for key in told)
    assert not {k for k, v in videos.items() if v["role"] == "unassigned"} & set(told), "a video nobody has bound stays where he finds it"


def test_a_project_without_a_map_keeps_everything_on_the_board(project):
    assert project("list_verdicts", attention=True, movements=True)["movements"] == {}
    assert project("open_board")["marks"]["movements"] == {}


def test_the_map_drawn_later_is_noticed_by_the_next_question(project):
    assert project("open_board")["marks"]["movements"] == {}
    draw_map(project)
    assert "product:shots/a02_run.mp4" in project("list_verdicts", attention=True, movements=True)["movements"]
    assert "product:shots/a02_run.mp4" in project("open_board")["marks"]["movements"]


def test_a_mark_given_on_either_screen_is_the_same_mark(project):
    draw_map(project)
    key = "product:shots/a02_run.mp4"
    project("save_verdict", item_key=key, root="product", path="shots/a02_run.mp4", kind="video", verdict="rework", comment="быстрее",
            seen_modified=(project.product / "shots/a02_run.mp4").stat().st_mtime)
    assert project("list_verdicts", attention=True)["movements"][key] == {"code": "a02"}
    [move] = [m for m in project("list_movements")["movements"] if m["code"] == "a02"]
    assert (move["steps"][0][0]["verdict"], move["steps"][0][0]["comment"]) == ("rework", "быстрее")


def test_a_view_leads_to_its_attempt_and_one_of_a_movement_without_attempts_stays_on_the_board(project, monkeypatch):
    side_view(project)
    told = project("list_verdicts", attention=True, movements=True)["movements"]
    assert told["product:other/a01_side.mp4"] == {"code": "a01", "open": "product:rig/a01_walk_v01.mp4"}
    from buildbible.extensions.workbench import movement_binding
    monkeypatch.setattr(movement_binding, "indexed_videos", lambda *a: {"videos": [{"key": "product:x.mp4", "code": "a77", "role": "view"}, {"key": "product:y.mp4", "code": "A02", "role": "evidence"}]})
    told = project("list_verdicts", attention=True, movements=True)["movements"]
    assert "product:x.mp4" not in told, "there is nothing to open of a77"
    assert told["product:y.mp4"] == {"code": "a02", "open": "product:shots/a02_run.mp4"}


def test_the_folders_are_walked_when_the_page_asks_and_not_at_every_look(project, monkeypatch):
    from buildbible.extensions.workbench import movement_binding
    draw_map(project)
    first = project("list_verdicts", attention=True, movements=True, seen="")
    walked = []
    real = movement_binding.indexed_videos
    monkeypatch.setattr(movement_binding, "indexed_videos", lambda *a: walked.append(1) or real(*a))
    assert project("list_verdicts", attention=True, seen=first["sign"]) == {"project_id": project.pid, "same": True, "sign": first["sign"]}, "nothing has changed: the page is not painted anew"
    assert not walked
    project("list_verdicts", attention=True, movements=True)
    assert walked


def test_a_damaged_list_of_names_takes_neither_screen_away(project, tmp_path):
    draw_map(project)
    project("set_media_info", item_key="product:props/lamp.mp4", title="Лампа")
    review_board._media_info_file(tmp_path / "state", project.pid).write_text("{", encoding="utf-8")
    said = project("list_verdicts", attention=True, movements=True)
    assert said["media_info_error"], "the board says what is wrong"
    assert said["movements"]["product:shots/a02_run.mp4"] == {"code": "a02"}, "the attempts are known without the names"


def test_an_answer_after_his_decision_is_new_until_he_has_read_it(project):
    draw_map(project)
    key = "product:shots/a02_run.mp4"
    mark = {"item_key": key, "root": "product", "path": "shots/a02_run.mp4", "kind": "video", "seen_modified": (project.product / "shots/a02_run.mp4").stat().st_mtime}
    project("add_agent_comment", item_key=key, agent="a", observation="снято", issues="")
    answers = lambda: next(m for m in project("list_movements")["movements"] if m["code"] == "a02")["steps"][0][0]["answers"]  # noqa: E731
    assert [a.get("unread") for a in answers()] == [None], "before his decision there is nothing it answers"
    project("save_verdict", **mark, verdict="rework", comment="быстрее")
    project("add_agent_comment", item_key=key, agent="a", observation="ускорено", issues="")
    assert [(a["text"], a.get("unread")) for a in answers()] == [("снято", None), ("ускорено", True)]
    project("read_replies", ids=[answers()[1]["id"]])
    assert [a.get("unread") for a in answers()] == [None, None]


def _side(project):
    return next(v for v in project("list_movement_videos", limit=200)["videos"] if v["key"] == "product:other/a01_side.mp4")


def test_a_material_is_told_with_all_that_is_needed_to_judge_it(project):
    side_view(project)
    was = _side(project)
    assert (was["role"], was["code"], was["stage"], was["verdict"], was["updated_at"]) == ("evidence", "a01", 0, "", "")
    said = {"item_key": was["key"], "root": "product", "path": "other/a01_side.mp4", "kind": "video", "seen_modified": was["modified"]}
    project("save_verdict", **said, verdict="dislike", comment="не тот", seen_updated_at="")
    project("save_remark", **said, remark={"at": 1.0, "what": "fix", "where": "video", "text": "тень"})
    now = _side(project)
    assert (now["verdict"], now["comment"], [r["text"] for r in now["remarks"]]) == ("dislike", "не тот", ["тень"])


def test_an_answer_about_a_material_is_seen_in_the_list_of_movements(project):
    side_view(project)
    beside = lambda: {m["code"]: m["answered_beside"] for m in project("list_movements")["movements"] if m.get("answered_beside")}  # noqa: E731
    side = _side(project)
    project("save_verdict", item_key=side["key"], root="product", path="other/a01_side.mp4", kind="video", verdict="rework", comment="светлее", seen_modified=side["modified"], seen_updated_at="")
    assert beside() == {}
    project("add_agent_comment", item_key=side["key"], agent="a", observation="светлее", issues="")
    assert beside() == {"a01": [side["key"]]}
    [answer] = _side(project)["answers"]
    assert answer["unread"]
    project("read_replies", ids=[answer["id"]])
    assert beside() == {}


def test_a_copy_belongs_where_its_original_does():
    from buildbible.extensions.workbench import review_attention
    view = {"mapped": True, "movements": [{"code": "a01", "steps": [[{"key": "product:v1.mp4", "video": "product:v1.mp4", "model": ""}, {"key": "product:v2.mp4", "video": "product:v2.mp4", "model": ""}]]}]}
    told = review_attention._of_movements(view, [{"key": "product:side.mp4", "role": "evidence", "code": "a01"}, {"key": "companion:old.mp4", "role": "alias", "code": "a01", "canonical": "product:v1.mp4"},
                                                 {"key": "companion:side.mp4", "role": "alias", "code": "a01", "canonical": "product:side.mp4"}, {"key": "companion:changed.mp4", "role": "unassigned"}])
    assert told == {"product:v1.mp4": {"code": "a01"}, "product:v2.mp4": {"code": "a01"}, "product:side.mp4": {"code": "a01", "open": "product:v2.mp4"},
                    "companion:old.mp4": {"code": "a01", "open": "product:v1.mp4"}, "companion:side.mp4": {"code": "a01", "open": "product:v2.mp4"}}
