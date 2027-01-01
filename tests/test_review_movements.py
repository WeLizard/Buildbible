"""The way of a movement from a video to the game, and the owner's remarks about moments and parts of it."""
import base64
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from buildbible.onboarding import owner_bin

from buildbible.extensions.workbench import review_board as board, review_guide as guide, review_movements as moves


def _put(root: Path, rel: str, at: float, contents: bytes = b"x") -> str:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    os.utime(path, (at, at))
    return f"product:{rel}"


@pytest.fixture
def place(tmp_path):
    state, root, comp = tmp_path / "state", tmp_path / "product", tmp_path / "comp"
    state.mkdir()
    root.mkdir()
    (comp / ".buildbible").mkdir(parents=True)
    (comp / ".buildbible/project.json").write_text(json.dumps({
        "root_path": str(comp), "id": "test", "sources": [
            {"source_id": "product", "project_id": "test", "uri_or_path": str(root), "is_private": False}]}), encoding="utf-8")
    with sqlite3.connect(state / "buildbible.db") as db:
        db.execute("CREATE TABLE projects_index(project_id TEXT, root_path TEXT)")
        db.execute("INSERT INTO projects_index VALUES ('test', ?)", (str(comp),))
    (root / "docs").mkdir()
    (root / guide.GUIDE).write_text(json.dumps({"stages": ["Video", "Capture", "Rig", "Game"], "tracks": [
        {"prefix": "a", "title": "Actor", "folders": [["shots/actor"], ["mocap/previews"], ["rig"], ["play"]]}]}), encoding="utf-8")
    return state, root, comp


def _owner_choice(state, key):
    # These fixtures include deliberate historical decisions, e.g. before a calendar rule was introduced.
    view = board._run_action("list_verdicts", {"project_id": "test", "attention": True}, state)
    status = view["attention"].get(key, {})
    if not status.get("protected"):
        return {}
    return {"review_token": status["token"], "reconsider": True,
            "seen_updated_at": view["verdicts"].get(key, {}).get("updated_at", "")}


def _say(state, key, verdict):
    return board._run_action("save_verdict", {"project_id": "test", "item_key": key, "verdict": verdict,
                                               "comment": "", **_owner_choice(state, key)}, state)


def _one(state, code="a01"):
    return next(m for m in moves.movements(state, "test")["movements"] if m["code"] == code)


def test_a_movement_waits_at_the_stage_the_owner_has_not_passed(place):
    state, root, _ = place
    video = _put(root, "shots/actor/a01_wave.mp4", 1000)
    assert _one(state)["now"] == {"stage": 0, "need": "review"}
    _say(state, video, "like")
    assert _one(state)["now"] == {"stage": 1, "need": "make"}
    show = _put(root, "mocap/previews/a01_wave_cap.mp4", 2000)
    clip = _put(root, "mocap/a01_wave_cap.fbx", 1900)
    now = _one(state)
    # the clip and the video that shows it are one attempt, and the verdict on the show is the verdict on both
    assert [(s["key"], s["model"]) for s in now["steps"][1]] == [(show, clip)]
    assert now["now"] == {"stage": 1, "need": "review"}
    _say(state, show, "rework")
    assert _one(state)["now"] == {"stage": 1, "need": "redo"}
    assert now["group"] == "Actor" and now["title"] == "wave" and "actor" in now["names"]


def test_a_rejected_stage_holds_the_movement_whatever_was_made_after_it(place):
    """A video the owner had rejected became a capture and a clip all the same (23.12.2026)."""
    state, root, _ = place
    video, _capture = _put(root, "shots/actor/a01_wave.mp4", 1000), _put(root, "mocap/previews/a01_wave.mp4", 2000)
    clip, step = _put(root, "elsewhere/clip.glb", 3000), board.AGENT_ACTIONS["add_movement_step"]
    asked = {"project_id": "test", "code": "a01", "stage": 2, "item_key": clip}
    _say(state, video, "rework")
    assert _one(state)["now"] == {"stage": 0, "need": "redo"}
    with pytest.raises(ValueError, match="принят"):
        step.check(state, asked)
    _say(state, video, "dislike")
    assert _one(state)["now"] == {"stage": 0, "need": "redo"}
    with pytest.raises(ValueError, match="«Video» движения a01 владелец отклонил"):
        step.check(state, asked)
    step.check(state, {**asked, "stage": 0})  # a new attempt of the stage itself is what is wanted
    with pytest.raises(ValueError, match="принят"):
        step.check(state, {**asked, "code": "a02"})  # a new movement needs a declared route
    assert board._run_action("add_movement_step", asked, state)["ok"]  # the owner's own hand on the screen is his word
    step.check(state, asked)  # unchanged explicitly registered evidence is idempotent
    assert _one(state)["now"] == {"stage": 0, "need": "redo"}
    again = _put(root, "shots/actor/a01_wave_2.mp4", 4000)
    assert _one(state)["now"] == {"stage": 0, "need": "review"}
    _say(state, again, "dislike")
    _say(state, again, "like")
    assert _one(state)["now"] == {"stage": 1, "need": "redo"}  # the old capture predates the new video


def _historical_entry(state, key):
    """The stage must still honour V-175 removals made before the plan was mandatory."""
    roots = guide.roots(state, "test", private=True)
    with pytest.raises(ValueError):
        board._run_action("bin_file", {"project_id": "test", "item_key": key}, state)
    return owner_bin.put(roots["companion"], roots, tuple(key.split(":", 1)))


def test_a_rejected_attempt_he_took_away_holds_its_stage_all_the_same(place):
    """«Брак» and then the bin: the file is gone, his «no» is not. Otherwise what was made from it would go on by itself."""
    state, root, _ = place
    video, _capture = _put(root, "shots/actor/a01_wave.mp4", 1000), _put(root, "mocap/previews/a01_wave.mp4", 2000)
    clip, step = _put(root, "elsewhere/clip.glb", 3000), board.AGENT_ACTIONS["add_movement_step"]
    asked = {"project_id": "test", "code": "a01", "stage": 2, "item_key": clip}
    _say(state, video, "dislike")
    item = _historical_entry(state, video)
    now = _one(state)
    assert [len(s) for s in now["steps"]] == [0, 1, 0, 0] and now["now"] == {"stage": 0, "need": "make"}
    assert now["put_aside"]["0"]["verdict"] == "dislike" and "begun" not in now
    with pytest.raises(ValueError, match="«Video» движения a01 владелец отклонил"):
        step.check(state, asked)
    assert "Следующий материал для показа" in guide.review_help(place[2], state, "a01")
    owner_bin.burn(place[2], [item["id"]])  # simulate an already purged V-175 entry
    assert _one(state)["now"] == {"stage": 0, "need": "make"}, "for good changes nothing in it"
    again = _put(root, "shots/actor/a01_wave_2.mp4", time.time() + 5)
    assert _one(state)["now"] == {"stage": 0, "need": "review"}, "a new attempt waits for acceptance"
    with pytest.raises(ValueError, match="принят"):
        step.check(state, asked)
    assert again


def test_an_attempt_that_stayed_is_asked_of_when_the_rejected_one_is_taken_away(place):
    state, root, _ = place
    first, second = _put(root, "shots/actor/a01_wave.mp4", 1000), _put(root, "shots/actor/a01_wave_2.mp4", 1500)
    _put(root, "mocap/previews/a01_wave.mp4", 2000)
    _say(state, second, "dislike")
    _historical_entry(state, second)
    assert _one(state)["now"] == {"stage": 0, "need": "review"}, "he has not said of the older one"
    _say(state, first, "like")
    assert _one(state)["now"] == {"stage": 1, "need": "review"}


def test_a_movement_of_nothing_but_what_he_took_away_is_not_shown(place):
    state, root, _ = place
    video = _put(root, "shots/actor/a01_wave.mp4", 1000)
    _say(state, video, "dislike")
    back = _historical_entry(state, video)["id"]
    assert moves.movements(state, "test")["movements"] == []
    clip = _put(root, "elsewhere/clip.glb", 3000)
    with pytest.raises(ValueError, match="владелец отклонил"):
        board.AGENT_ACTIONS["add_movement_step"].check(state, {"project_id": "test", "code": "a01", "stage": 1, "item_key": clip})
    board._run_action("return_file", {"project_id": "test", "id": back}, state)
    assert _one(state)["now"] == {"stage": 0, "need": "redo"} and _one(state)["put_aside"] == {}


def test_without_a_map_a_rejected_video_taken_away_holds_too(place):
    state, root, _ = place
    (root / guide.GUIDE).unlink()
    video, clip = _put(root, "x/one.mp4", 1000), _put(root, "x/two.mp4", 2000)
    for key, maker in ((video, "Wan"), (clip, "")):
        board._run_action("set_media_info", {"project_id": "test", "item_key": key, "title": "Прыжок", "generator": maker, "series": "Прыжок"}, state)
    _say(state, video, "dislike")
    _historical_entry(state, video)
    assert _one(state, "Прыжок")["now"] == {"stage": 0, "need": "make"}


def test_a_stage_that_was_sent_back_is_answered_from_an_earlier_one(place):
    """A clip in the game was to be redone; the new attempt lay a stage earlier, and the owner was not told of it (23.12.2026)."""
    state, root, _ = place
    late = 4_000_000_000  # written after any word said by this test
    for path in ("shots/actor/a01_wave.mp4", "mocap/previews/a01_wave.mp4"):
        _say(state, _put(root, path, 1000), "like")
    add = lambda stage, key: board._run_action("add_movement_step", {"project_id": "test", "code": "a01", "stage": stage, "item_key": key}, state)
    clip, shown = _put(root, "elsewhere/clip.glb", 2000), _put(root, "elsewhere/shown.glb", 2000)
    add(2, clip), add(3, shown)
    _say(state, clip, "like"), _say(state, shown, "rework")
    assert _one(state)["now"] == {"stage": 3, "need": "redo"}  # the liked clip was there before that word
    add(2, _put(root, "elsewhere/clip_2.glb", late))
    assert _one(state)["now"] == {"stage": 2, "need": "review"}


def test_a_new_clip_does_not_hide_the_one_he_has_judged(place):
    """What a tool makes is always called «clip.glb»: the attempts differ by their folders (23.12.2026)."""
    state, root, _ = place
    first, second = _put(root, "made/one/clip.glb", 2000), _put(root, "made/two/clip.glb", 3000)
    add = lambda key: board._run_action("add_movement_step", {"project_id": "test", "code": "a01", "stage": 2, "item_key": key}, state)
    board._run_action("set_movement_route", {"project_id":"test","code":"a01","required":[2,3],"reason":"Прямая работа на риге"}, state)
    add(first)
    board._run_action("save_verdict", {"project_id": "test", "item_key": first, "verdict": "rework", "comment": "рот открыт"}, state)
    add(second)
    assert [(t["model"], t["verdict"], t["comment"]) for t in _one(state)["steps"][2]] == [(first, "rework", "рот открыт"), (second, "", "")]
    assert _one(state)["now"] == {"stage": 2, "need": "review"}
    add(_put(root, "made/two/clip.mp4", 3000)), add(_put(root, "made/one/clip.fbx", 2000))  # the same attempts in one more form
    assert [(t["model"], t["video"]) for t in _one(state)["steps"][2]] == [("product:made/one/clip.fbx", ""), (second, "product:made/two/clip.mp4")]


def test_a_verdict_on_a_replaced_file_no_longer_counts(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a02_run.mp4", 1000)
    _say(state, key, "like")
    _put(root, "shots/actor/a02_run.mp4", 4_000_000_000, b"another take")
    now = _one(state, "a02")
    assert now["now"] == {"stage": 0, "need": "review"} and now["steps"][0][0]["stale"]


def test_what_an_agent_answered_stands_by_the_attempt_it_answers_for(place):
    """The answers were kept and shown nowhere on the screen of movements (23.12.2026)."""
    state, root, _ = place
    _put(root, "rig/a01_wave.fbx", 1000)
    clip = _put(root, "rig/a01_wave_2.fbx", 2000)
    assert [s["answers"] for s in _one(state)["steps"][2]] == [[], []]
    for words, left in (("The hand is on the hip.", ""), ("The step is slower.", "No broom in the clip.")):
        board._run_action("add_agent_comment", {"project_id": "test", "item_key": clip, "agent": "maker", "observation": words, "issues": left}, state)
    first, second = _one(state)["steps"][2]
    assert first["answers"] == []
    assert [(a["agent"], a["text"], a["left"]) for a in second["answers"]] == [("maker", "The hand is on the hip.", ""), ("maker", "The step is slower.", "No broom in the clip.")]
    # notes that cannot be read do not take the movements away
    board._agent_comments_file(state, "test").write_text("[]", encoding="utf-8")
    assert [s["answers"] for s in _one(state)["steps"][2]] == [[], []]


def test_a_result_made_in_the_studio_joins_the_movement_and_can_be_taken_off(place):
    state, root, comp = place
    _put(root, "shots/actor/a01_wave.mp4", 1000)
    made = comp / "assets/clip.glb"
    made.parent.mkdir()
    made.write_bytes(b"glb")
    done = board._run_action("add_movement_step", {"project_id": "test", "code": "a01", "stage": 2, "item_key": "companion:assets/clip.glb",
                                                  "note": "перенос"}, state)
    assert done["ok"]
    now = _one(state)
    assert now["steps"][2][0]["model"] == "companion:assets/clip.glb" and now["steps"][2][0]["note"] == "перенос"
    assert now["now"] == {"stage": 0, "need": "review"}  # owner may attach blocked evidence
    off = {"project_id": "test", "code": "a01", "item_key": "companion:assets/clip.glb"}
    assert board._run_action("drop_movement_step", off, state)["ok"] is True
    assert board._run_action("drop_movement_step", off, state)["ok"] is False
    assert made.is_file() and _one(state)["now"]["stage"] == 0


def test_a_movement_begun_in_the_studio_gets_its_name_and_its_group_by_the_code(place):
    state, root, comp = place
    _put(root, "shots/actor/a01_wave.mp4", 1000)
    for name in ("one", "two"):
        file = comp / f"assets/{name}.glb"
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(b"glb")
    step = {"project_id": "test", "stage": 1, "note": "по описанию"}
    for code in ("a02", "проба", "a02b"):
        board._run_action("set_movement_route", {"project_id":"test","code":code,"required":[1,2,3],"reason":"По описанию"}, state)
    board._run_action("add_movement_step", {**step, "code": "a02", "item_key": "companion:assets/one.glb", "title": "Кувырок"}, state)
    board._run_action("add_movement_step", {**step, "code": "проба", "item_key": "companion:assets/two.glb"}, state)
    board._run_action("add_movement_step", {**step, "code": "a02b", "item_key": "companion:assets/two.glb"}, state)
    known, new, loose, half = _one(state), _one(state, "a02"), _one(state, "проба"), _one(state, "a02b")
    assert new["title"] == "Кувырок" and new["now"] == {"stage": 1, "need": "review"}
    assert (new["track"], new["group"], new["names"]) == (known["track"], known["group"], known["names"]) and new["track"] == "a"
    assert (loose["track"], loose["title"]) == ("", "проба")
    assert (half["track"], half["group"]) == ("a", known["group"])  # one movement shot as two: the number keeps its letter
    video = _put(root, "shots/actor/a03_new_take.mp4", 2000)  # found by the project's map, but called in words when it was put here
    board._run_action("add_movement_step", {**step, "code": "a03", "stage": 0, "item_key": video, "title": "Новый дубль"}, state)
    assert _one(state, "a03")["title"] == "Новый дубль"


def test_a_code_in_capitals_is_the_same_movement(place):
    state, root, _ = place
    _put(root, "shots/actor/a01_wave.mp4", 1000)
    rig = _put(root, "elsewhere/a01_rig.mp4", 2000)
    step = {"project_id": "test", "code": "A01", "stage": 1, "item_key": rig, "note": "проба"}
    board._run_action("add_movement_step", step, state)
    seen = moves.movements(state, "test")["movements"]
    assert [m["code"] for m in seen] == ["a01"] and [len(s) for s in seen[0]["steps"][:2]] == [1, 1]
    assert board._run_action("list_movements", {"project_id": "test", "code": "A01"}, state)["movements"][0]["code"] == "a01"
    board._run_action("add_movement_step", {**step, "code": "a01"}, state)  # the same file once more, not a second attempt
    assert len(_one(state)["steps"][1]) == 1
    assert board._run_action("drop_movement_step", {"project_id": "test", "code": "a01", "item_key": rig}, state)["ok"]
    assert not _one(state)["steps"][1]


def test_the_way_of_a_group_is_kept_and_checked(place):
    state, root, _ = place
    _put(root, "shots/actor/a01_wave.mp4", 1000)
    way = {"project_id": "test", "track": "a", "character": "product:rig/actor.fbx", "kind": "human", "auto": False}
    assert board._run_action("set_movement_way", way, state)["way"]["kind"] == "human"
    assert moves.movements(state, "test")["ways"]["a"]["character"] == "product:rig/actor.fbx"
    with pytest.raises((ValueError, ValidationError)):
        board._run_action("set_movement_way", {**way, "kind": "robot"}, state)


def test_a_character_begun_in_the_studio_gets_codes_of_his_own(place):
    state, _, comp = place
    begin = {"project_id": "test", "title": "Арчи", "kind": "quad", "character": "figures:dog.glb", "auto": True}
    made = board._run_action("add_movement_group", begin, state)["group"]
    assert made["track"] == "ar"  # «a» is the code of the project's own map
    seen = moves.movements(state, "test")
    assert seen["groups"] == [{"track": "a", "title": "Actor"}, {"track": "ar", "title": "Арчи"}] and seen["ways"]["ar"]["kind"] == "quad"
    (comp / "assets").mkdir()
    (comp / "assets/run.glb").write_bytes(b"glb")
    board._run_action("add_movement_step", {"project_id": "test", "stage": 2, "note": "", "code": "ar01", "item_key": "companion:assets/run.glb"}, state)
    new = _one(state, "ar01")
    assert (new["track"], new["group"]) == ("ar", "Арчи") and _mapped_codes(state) == []
    for title in ("арчи", "ACTOR", "  "):  # one of his own, one of the map, no name at all
        with pytest.raises((ValueError, ValidationError)):
            board._run_action("add_movement_group", {**begin, "title": title}, state)
    with pytest.raises((ValueError, ValidationError)):
        board._run_action("add_movement_group", {**begin, "title": "Другой", "kind": "robot"}, state)


def _mapped_codes(state):
    return [m["code"] for m in moves.movements(state, "test")["movements"] if m["track"] == "a"]


def test_a_project_without_a_map_is_grouped_by_series(place):
    state, root, _ = place
    (root / guide.GUIDE).unlink()
    key = _put(root, "out/clip.mp4", 1000)
    board._run_action("set_media_info", {"project_id": "test", "item_key": key, "title": "Прыжок",
                                         "generator": "engine", "series": "Прыжок с забора"}, state)
    found = moves.movements(state, "test")
    assert found["mapped"] is False and found["stages"] == moves.STAGES
    assert [m["code"] for m in found["movements"]] == ["Прыжок с забора"]


def _remark(state, key, **about):
    return board._run_action("save_remark", {"project_id": "test", "item_key": key, "remark": about}, state)


def test_remarks_keep_the_moment_the_part_and_leave_the_verdict_alone(place):
    state, root, comp = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    _say(state, key, "rework")
    _remark(state, key, at=2.0, until=2.5, fps=30.0, part="armL", part_title="Левая рука", text="проходит сквозь живот")
    _remark(state, key, at=0.5, fps=30.0, what="keep", text="этот замах оставить")
    one = _one(state)["steps"][0][0]
    assert one["verdict"] == "rework" and [r["at"] for r in one["remarks"]] == [0.5, 2.0]
    line = board.remark_text(one["remarks"][1])
    assert "кадр 60" in line and "кадр 75" in line and "Левая рука" in line and "сквозь живот" in line
    help_text = guide.review_help(comp, state, "A01")
    assert "сквозь живот" in help_text
    # the same id replaces the remark; a closed one is no longer handed to the agent
    _remark(state, key, **{**one["remarks"][1], "done": True})
    one = _one(state)["steps"][0][0]
    assert len(one["remarks"]) == 2 and one["remarks"][1]["done"]
    assert "сквозь живот" not in guide.review_help(comp, state, "A01")
    gone = one["remarks"][0]["id"]
    board._run_action("drop_remark", {"project_id": "test", "item_key": key, "remark_id": gone}, state)
    assert [r["id"] for r in _one(state)["steps"][0][0]["remarks"]] == [one["remarks"][1]["id"]]


@pytest.mark.parametrize("bad", [{"at": None, "text": ""}, {"at": 2.0, "until": 1.0, "text": "x"}, {"at": None, "until": 1.0, "text": "x"},
                                 {"at": -1.0}, {"at": 1.0, "what": "burn"}, {"at": 1.0, "id": "zz"}, {"at": float("nan")}])
def test_a_broken_remark_is_refused(place, bad):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    with pytest.raises((ValueError, ValidationError)):
        _remark(state, key, **bad)
    assert not (state / "workbench/review_verdicts/test.json").exists()


def test_a_mark_is_not_kept_for_a_file_written_over_since_he_opened_it(place):
    """The mark would be later than the file and would read as his word on what he has not seen."""
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    old = _remark(state, key, at=1.0, text="старое")["entry"]
    seen = _one(state)["steps"][0][0]["written"]
    say = {"project_id": "test", "item_key": key, "seen_modified": seen}
    board._run_action("save_verdict", {**say, "verdict": "rework", "comment": ""}, state)
    _put(root, "shots/actor/a01_wave.mp4", 2000)
    with pytest.raises(ValueError, match="Файл изменился"):
        board._run_action("save_verdict", {**say, "verdict": "like", "comment": ""}, state)
    with pytest.raises(ValueError, match="Файл изменился"):
        board._run_action("save_remark", {**say, "remark": {"at": 2.0, "text": "новое"}}, state)
    # «исправлено» is said of the remark, whatever became of the file
    entry = board._run_action("save_remark", {**say, "remark": {**old["remarks"][0], "done": True}}, state)["entry"]
    assert (entry["verdict"], [(r["text"], r["done"]) for r in entry["remarks"]]) == ("rework", [("старое", True)])
    said = board._run_action("save_verdict", {**say, **_owner_choice(state, key), "seen_modified": _one(state)["steps"][0][0]["written"], "verdict": "like", "comment": ""}, state)
    assert said["entry"]["verdict"] == "like"


def test_a_file_with_two_names_changed_through_the_other_one_may_be_marked(place):
    """Windows keeps the time a folder shows for each name apart. The board is made from that list: a refusal could never be
    put right by reading it anew."""
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    file, other = root / "shots/actor/a01_wave.mp4", root / "copy.mp4"
    os.link(file, other)
    seen = moves.listed(state, "test", key)
    os.utime(other, (5000, 5000))
    assert moves.written(state, "test", key) == 5000
    say = {"project_id": "test", "item_key": key, "verdict": "like", "comment": "", "seen_modified": seen}
    if moves.listed(state, "test", key) == seen:
        assert board._run_action("save_verdict", say, state)["entry"]["verdict"] == "like"
    else:
        with pytest.raises(ValueError, match="Файл изменился"):
            board._run_action("save_verdict", say, state)


def test_remarks_of_a_replaced_file_go_to_its_history(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    _remark(state, key, at=1.0, text="старое")
    board._run_action("save_remark", {"project_id": "test", "item_key": key, "new_version": True, "remark": {"at": 2.0, "text": "новое"}}, state)
    entry = json.loads((state / "workbench/review_verdicts/test.json").read_text(encoding="utf-8"))[key]
    assert [r["text"] for r in entry["remarks"]] == ["новое"]
    assert [r["text"] for r in entry["previous"][0]["remarks"]] == ["старое"]


def test_remarks_without_a_verdict_are_of_an_earlier_file_too(place):
    state, root, comp = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    old = _remark(state, key, at=1.0, text="старое")["entry"]
    _remark(state, key, at=2.0, text="второе")
    now = lambda: _one(state)["steps"][0][0]
    assert not now()["stale"] and "прежней" not in guide.review_help(comp, state, "a01")
    _put(root, "shots/actor/a01_wave.mp4", time.time() + 60)
    assert now()["stale"] and now()["updated_at"] == old["updated_at"]
    assert "замечание к прежней версии: " in guide.review_help(comp, state, "a01")
    # «done» on a remark of the earlier version is said of that version: the others stay beside it
    entry = board._run_action("save_remark", {"project_id": "test", "item_key": key, "new_version": True, "seen_updated_at": old["updated_at"],
                                              "remark": {**old["remarks"][0], "done": True}}, state)["entry"]
    assert [(r["text"], r["done"]) for r in entry["remarks"]] == [("старое", True), ("второе", False)] and not entry["previous"]
    assert now()["stale"]


def test_an_agent_says_where_a_remark_is_put_right_and_the_owner_may_return_it(place):
    state, root, comp = place
    old = _put(root, "shots/actor/a01_wave.mp4", 1000)
    entry = _remark(state, old, at=1.0, fps=24.0, text="рука вывернута")["entry"]
    one = entry["remarks"][0]
    close = lambda **about: board._run_action("close_remark", {"project_id": "test", "item_key": old, "remark_id": one["id"], "agent": "scout",
                                                               "text": "локоть переставлен", **about}, state)["remark"]
    with pytest.raises(ValueError, match="старше пометки"):
        close(fixed_in=old)  # nobody touched the file since
    with pytest.raises(ValueError, match="нет"):
        close(fixed_in="product:shots/actor/none.mp4")
    new = _put(root, "shots/actor/a01_wave_2.mp4", time.time() + 5)
    with pytest.raises(ValueError, match="Пометки 000000000000 у этого файла нет"):
        close(fixed_in=new, remark_id="000000000000")
    with pytest.raises(ValidationError):
        close(fixed_in=new, text=" ")
    done = close(fixed_in=new)
    assert done["done"] and (done["fixed"]["agent"], done["fixed"]["item_key"], done["fixed"]["text"]) == ("scout", new, "локоть переставлен")
    assert done["says"].endswith(f"исправлено в {new}") and "рука вывернута" not in guide.review_help(comp, state, "A01")
    # the owner does not agree: the remark is open again, and what the agent said stays beside it; the page cannot say it for him
    back = _remark(state, old, **{**one, "done": False, "fixed": {"agent": "x", "item_key": new, "text": "чужое", "at": "x"}})["entry"]["remarks"][0]
    assert not back["done"] and back["fixed"] == done["fixed"] and "владелец вернул" in back["says"]
    assert "рука вывернута" in guide.review_help(comp, state, "A01")
    assert _remark(state, old, at=2.0, text="ещё", fixed=done["fixed"])["entry"]["remarks"][1]["fixed"] is None


JPEG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 40).decode()


def _pictures(state):
    return sorted(p.name for p in (state / "workbench/review_shots/test").glob("*"))


def test_a_pointed_place_reaches_the_agent_with_its_bone_and_picture(place):
    state, root, comp = place
    key = _put(root, "mocap/previews/a01_walk.mp4", 1000)
    spot = {"on": "figure", "line": [[0.4, 0.3], [0.5, 0.35]], "bone": "LeftHand", "mesh": "Glove", "at": [0.1, 1.234, 0.2], "local": [0.0, 0.05, 0.01]}
    entry = board._run_action("save_remark", {"project_id": "test", "item_key": key, "picture": JPEG,
                                              "remark": {"at": 1.0, "fps": 30.0, "text": "палец в ладони", "spot": spot}}, state)["entry"]
    one = entry["remarks"][0]
    shot = state / "workbench/review_shots/test" / f"{one['id']}.jpg"
    assert shot.read_bytes()[:3] == b"\xff\xd8\xff"
    for part in ("кадр 30", "палец в ладони", "кость LeftHand", "сетка Glove", "1.234", str(shot)):
        assert part in one["says"]
    said = guide.review_help(comp, state, "a01")
    assert "кость LeftHand" in said and str(shot) in said


def test_a_place_on_the_video_is_named_in_shares_of_the_frame(place):
    state, *_ = place
    one = _remark(state, "product:shots/actor/a01_walk.mp4", at=0.5, spot={
        "on": "video", "line": [[0.41, 0.3], [0.56, 0.52]], "file": "product:shots/actor/a01_walk.mp4", "moment": 0.52})["entry"]["remarks"][0]
    assert "a01_walk.mp4, 0.52 с, 41–56 % слева, 30–52 % сверху кадра" in one["says"]


def test_video_strokes_are_saved_as_one_remark_and_geometric_changes_remove_the_old_picture(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    spot = {"on": "video", "file": key, "moment": 1.0, "line": [[0.4, 0.3]],
            "extra_lines": [[[0.7, 0.6], [0.8, 0.9]], [[0.2, 0.25]]]}
    remark = {"id": "0123456789ab", "where": "video", "at": 1.0, "spot": spot}

    def save(remark, **more):
        return board._run_action("save_remark", {"project_id": "test", "item_key": key, "remark": remark, **more}, state)["entry"]["remarks"]

    [original] = save(remark, picture=JPEG)
    assert original["spot"]["line"] == spot["line"] and original["spot"]["extra_lines"] == spot["extra_lines"]
    assert "40 % слева, 30 % сверху кадра и 70–80 % слева, 60–90 % сверху кадра и 20 % слева, 25 % сверху кадра" in original["says"]
    assert _pictures(state) == [original["shot"]]
    [captioned] = save({**remark, "text": "исправить эти места"})
    assert captioned["shot"] == original["shot"]
    changed = {**spot, "extra_lines": [spot["extra_lines"][0], [[0.3, 0.25]]]}
    [updated] = save({**remark, "spot": changed})
    assert updated["id"] == original["id"] and updated["spot"]["extra_lines"] == changed["extra_lines"]
    assert not updated["shot"] and not _pictures(state)


def test_a_legacy_single_stroke_keeps_its_picture_when_the_words_change(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    spot = {"on": "video", "line": [[0.4, 0.3]]}
    remark = {"id": "0123456789ab", "where": "video", "at": 1.0, "spot": spot}
    payload = {"project_id": "test", "item_key": key, "remark": remark}
    [original] = board._run_action("save_remark", {**payload, "picture": JPEG}, state)["entry"]["remarks"]
    verdicts = state / "workbench/review_verdicts/test.json"
    raw = json.loads(verdicts.read_text(encoding="utf-8"))
    del raw[key]["remarks"][0]["spot"]["extra_lines"]
    verdicts.write_text(json.dumps(raw), encoding="utf-8")
    [updated] = board._run_action("save_remark", {**payload, "remark": {**remark, "text": "уточнение"}}, state)["entry"]["remarks"]
    assert updated["spot"]["extra_lines"] == [] and updated["spot"]["line"] == spot["line"]
    assert updated["shot"] == original["shot"] and _pictures(state) == [original["shot"]]


@pytest.mark.parametrize("extra", [[[[0.4, 0.3]]] * 32, [[]], [[[0.4, 0.3]] * 65], [[[0.4]]], [[[0.4, float("nan")]]]])
def test_extra_strokes_follow_the_first_strokes_limits(extra):
    with pytest.raises(ValidationError):
        board.Spot.model_validate({"on": "video", "line": [[0.4, 0.3]], "extra_lines": extra})


def test_a_drawing_requires_its_first_stroke_and_accepts_thirty_one_more():
    extra = [[[0.4, 0.3]]] * 31
    with pytest.raises(ValidationError):
        board.Spot.model_validate({"on": "video", "extra_lines": extra})
    drawing = board.Spot.model_validate({"on": "video", "line": [[0.5, 0.6]], "extra_lines": extra})
    assert drawing.extra_lines == extra


def test_a_late_video_drawing_update_does_not_replace_newer_strokes_or_words(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    spot = {"on": "video", "line": [[0.4, 0.3]], "extra_lines": [[[0.5, 0.6]]]}
    old = {"id": "0123456789ab", "where": "video", "at": 1.0, "drawing_revision": 2, "spot": spot}
    new = {**old, "drawing_revision": 3, "text": "все три места", "spot": {**spot, "extra_lines": [*spot["extra_lines"], [[0.8, 0.9]]]}}
    payload = {"project_id": "test", "item_key": key, "picture_mode": "stretch"}
    [current] = board._run_action("save_remark", {**payload, "remark": new, "picture": JPEG}, state)["entry"]["remarks"]
    edited = {k: v for k, v in new.items() if k != "drawing_revision"}
    [current] = board._run_action("save_remark", {**payload, "picture_mode": "", "remark": {**edited, "text": "уточнение из другого редактора"}}, state)["entry"]["remarks"]
    assert current["text"] == "уточнение из другого редактора"
    [late] = board._run_action("save_remark", {**payload, "remark": old}, state)["entry"]["remarks"]
    assert late == current and late["drawing_revision"] == 3 and _pictures(state) == [current["shot"]]


def test_a_picture_lives_as_long_as_its_remark(place):
    state, *_ = place
    key, spot = "product:rig/a01.fbx", {"on": "figure", "line": [[0.4, 0.3]]}
    save = lambda remark, **more: board._run_action("save_remark", {"project_id": "test", "item_key": key, "remark": remark, **more}, state)["entry"]["remarks"]
    one = save({"at": 1.0, "spot": spot}, picture=JPEG)[0]
    two = save({"at": 2.0, "spot": spot}, picture=JPEG)[1]
    # words are changed, the picture stays; a new version keeps the old remarks and their pictures in the history
    assert save({"id": one["id"], "at": 1.0, "text": "слово", "spot": spot})[0]["shot"] == one["shot"]
    assert len(_pictures(state)) == 2
    board._run_action("drop_remark", {"project_id": "test", "item_key": key, "remark_id": two["id"]}, state)
    assert _pictures(state) == [one["shot"]]
    save({"at": 3.0}, new_version=True)
    assert _pictures(state) == [one["shot"]]


def test_the_picture_of_a_moment_stays_with_other_words_and_goes_with_another_moment(place):
    state, *_ = place
    save = lambda remark, **more: board._run_action("save_remark", {"project_id": "test", "item_key": "product:rig/a01.fbx", "remark": remark, **more}, state)["entry"]["remarks"][0]  # noqa: E731
    one = save({"at": 1.0, "text": "нога"}, picture=JPEG)
    assert save({"id": one["id"], "at": 1.0, "text": "нога едет", "what": "drop"})["shot"] == one["shot"]
    assert save({"id": one["id"], "at": 1.5, "text": "нога едет"})["shot"] == "", "it showed another frame"
    assert _pictures(state) == []


def test_a_picture_with_a_place_on_it_stays_whatever_the_seconds_are(place):
    """In the animator's window the seconds of a remark are changed without a new picture (25.12.2026): the place is on it still."""
    state, *_ = place
    save = lambda remark, **more: board._run_action("save_remark", {"project_id": "test", "item_key": "product:rig/a01.fbx", "remark": remark, **more}, state)["entry"]["remarks"][0]  # noqa: E731
    spot = {"on": "figure", "line": [[0.4, 0.3]]}
    one = save({"at": 1.0, "text": "рука", "spot": spot}, picture=JPEG)
    assert save({"id": one["id"], "at": 1.0, "until": 2.5, "text": "рука", "spot": spot})["shot"] == one["shot"]
    assert save({"id": one["id"], "at": 1.0, "until": 2.5, "text": "рука", "spot": {"on": "figure", "line": [[0.6, 0.3]]}})["shot"] == ""


def test_video_stroke_does_not_keep_a_picture_of_a_different_stretch(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    remark = {"id": "0123456789ab", "where": "video", "at": 1.0,
              "spot": {"on": "video", "file": key, "moment": 1.0, "line": [[0.4, 0.3]]}}

    def save(until, **more):
        payload = {"project_id": "test", "item_key": key, "remark": {**remark, "until": until}, "picture_mode": "stretch", **more}
        return board._run_action("save_remark", payload, state)["entry"]["remarks"][0]["shot"]

    assert save(None, picture=JPEG)
    assert save(2.0, picture_mode="")   # a single frame from the animation tool stays with the same place
    for end in (2.5, 3.0, None):
        assert not save(end) and not _pictures(state)
        assert save(end, picture=JPEG) == save(end) != ""


def test_a_late_sheet_never_replaces_words_or_restores_an_undone_stroke(place):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    about = {"project_id": "test", "item_key": key}
    old = {"id": "0123456789ab", "where": "video", "at": 1.0, "until": 2.0,
           "spot": {"on": "video", "file": key, "moment": 1.0, "line": [[0.4, 0.3]]}}

    def save(remark, **more):
        payload = {**about, "remark": remark, "picture_mode": "stretch", **more}
        return board._run_action("save_remark", payload, state)["entry"].get("remarks", [])

    save({**old, "text": "уже уточнили", "done": True})
    [latest] = save(old, create_only=True)
    assert latest["text"] == "уже уточнили" and latest["done"]
    [latest] = save(old, picture=JPEG, picture_mode="attach")
    assert latest["text"] == "уже уточнили" and latest["done"] and latest["shot"]
    save({**old, "until": 3.0})
    [later] = save(old, picture=JPEG, picture_mode="attach", new_version=True)
    assert later["until"] == 3.0 and not later["shot"]
    board._run_action("drop_remark", {**about, "remark_id": old["id"]}, state)
    assert not save(old, picture=JPEG, picture_mode="attach") and not _pictures(state)


def test_a_remark_sent_twice_is_one_remark(place):
    """The page is closed right after Enter: it sends its words once more, not knowing whether they arrived."""
    state, root, _ = place
    key, one = _put(root, "shots/actor/a01_wave.mp4", 1000), {"id": "0123456789ab", "at": 1.0, "text": "нога"}
    save = lambda remark, **more: board._run_action("save_remark", {"project_id": "test", "item_key": key, "remark": remark, **more}, state)["entry"]  # noqa: E731
    first = save(one, seen_modified=1000)["remarks"]
    again = save(one, seen_modified=1000, picture=JPEG)["remarks"]
    assert [r["id"] for r in again] == ["0123456789ab"] and again[0]["created_at"] == first[0]["created_at"] and again[0]["shot"]
    # The file is another one by now: what is kept may be changed, a new word has to wait until he has seen it.
    _put(root, "shots/actor/a01_wave.mp4", time.time() + 60)
    assert save({**one, "text": "левая нога"}, seen_modified=1000)["remarks"][0]["text"] == "левая нога"
    with pytest.raises(ValueError, match="Файл изменился"):
        save({"id": "ba9876543210", "at": 2.0, "text": "рука"}, seen_modified=1000)
    # The first of a new version puts the earlier ones aside once, and the same name there does not take their picture away.
    old = save(one)["updated_at"]
    new = save({"id": "ba9876543210", "at": 2.0, "text": "рука"}, new_version=True, seen_updated_at=old)
    assert [r["id"] for r in new["remarks"]] == ["ba9876543210"] and [r["id"] for r in new["previous"][0]["remarks"]] == ["0123456789ab"]
    twice = save(one, new_version=True, seen_updated_at=old, picture=JPEG)
    assert len(twice["previous"]) == 1 and "0123456789ab" not in [r["id"] for r in twice["remarks"]] and len(_pictures(state)) == 2


def test_a_place_on_a_picture_and_a_whole_frame_are_told_in_words(place):
    state, *_ = place
    key, ring = "product:rig/a01.fbx", [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
    save = lambda remark: board._run_action("save_remark", {"project_id": "test", "item_key": key, "remark": remark}, state)  # noqa: E731
    save({"where": "picture", "text": "дупло", "spot": {"on": "picture", "line": [[0.5, 0.25]], "file": "product:tree.png"}})
    save({"where": "video", "spot": {"on": "video", "line": ring, "file": "product:sheet.mp4", "moment": 2.5}})   # a place without a word is a remark as well
    said = save({"at": 1.0, "until": 2.0, "where": "sound", "text": "щелчок"})["entry"]["remarks"]
    says = [r["says"] for r in said]
    assert "где: картинка" in says[0] and "место: картинка product:tree.png, 50 % слева, 25 % сверху картинки" in says[0]
    assert says[1].endswith("место: видео product:sheet.mp4, 2.50 с, целиком")
    assert says[2].startswith("1.00 с – 2.00 с") and "где: звук" in says[2]


@pytest.mark.parametrize("bad", ["data:image/png;base64,AAAA", "data:image/jpeg;base64,AAAA", "data:image/jpeg;base64,***", "data:image/jpeg;base64," + "A" * 1_300_000],
                         ids=["png", "not a picture", "not base64", "too big"])  # the last one is longer than Windows takes as a name
def test_only_a_small_jpeg_is_taken_as_the_picture(place, bad):
    state, *_ = place
    with pytest.raises(ValueError):
        board._run_action("save_remark", {"project_id": "test", "item_key": "product:rig/a01.fbx", "picture": bad, "remark": {"at": 1.0}}, state)
    assert board._load_verdicts(state, "test") == {}


def _speed(state, key, m_s, **more):
    return board._run_action("set_clip_speed", {"project_id": "test", "item_key": key, "m_s": m_s, **more}, state)


def test_the_speed_he_set_stays_with_the_clip_until_the_file_is_another(place):
    """He turns the floor under the figure until its feet hold it: the number is kept with that very clip (V-181)."""
    state, root, _ = place
    video, clip = _put(root, "shots/actor/a01_wave.mp4", 1000), _put(root, "mocap/a01_wave.fbx", 2000)
    loose = _put(root, "elsewhere/run.glb", 3000)  # a clip of no movement has a speed as well
    assert moves.movements(state, "test")["speeds"] == {}
    assert _speed(state, clip, 1.3204, seen_modified=2000.0)["speed"] == {"item_key": clip, "clip": "", "m_s": 1.32}
    _speed(state, loose, 3)
    assert moves.movements(state, "test")["speeds"] == {clip: 1.32, loose: 3.0}
    steps = _one(state)["steps"]
    assert steps[1][0]["speed_m_s"] == 1.32 and "speed_m_s" not in steps[0][0]
    # agents see it at the attempt; the list of every clip is for the screen, a movement asked by its code goes without it
    told = board.AGENT_ACTIONS["list_movements"].view(moves.movements(state, "test"), {"code": "a01"})
    assert "speeds" not in told and told["movements"][0]["steps"][1][0]["speed_m_s"] == 1.32
    # «as the feet tell» is a word of his too: a file that carries a number of its own is not asked for it
    _speed(state, clip, 0)
    assert moves.movements(state, "test")["speeds"] == {clip: 0, loose: 3.0} and "speed_m_s" not in _one(state)["steps"][1][0]
    _speed(state, clip, None)
    assert moves.movements(state, "test")["speeds"] == {loose: 3.0}
    os.utime(root / "elsewhere/run.glb", (5000, 5000))  # written over: the feet of another clip go otherwise
    assert moves.movements(state, "test")["speeds"] == {}
    with pytest.raises(Exception, match="изменил|заново|другой"):
        _speed(state, loose, 2, seen_modified=3000.0)
    with pytest.raises((ValueError, FileNotFoundError)):
        _speed(state, "product:elsewhere/none.glb", 2)
    for wrong in (-1, 40, float("nan")):
        with pytest.raises((ValueError, ValidationError)):
            _speed(state, clip, wrong)
    assert video and moves.movements(state, "test")["speeds"] == {}


def test_every_clip_of_a_file_has_its_own_speed(place):
    """A character lies in one file with his walk and his run."""
    state, root, comp = place
    many = _put(root, "mocap/a01_wave.fbx", 2000)
    _speed(state, many, 1.3, clip="walk")
    _speed(state, many, 3.2, clip="run#2")
    assert moves.movements(state, "test")["speeds"] == {f"{many}#walk": 1.3, f"{many}#run#2": 3.2}
    assert _one(state)["steps"][1][0]["clip_speeds_m_s"] == {"walk": 1.3, "run#2": 3.2} and "speed_m_s" not in _one(state)["steps"][1][0]
    _speed(state, many, None, clip="walk")
    assert moves.movements(state, "test")["speeds"] == {f"{many}#run#2": 3.2}


def test_a_list_written_before_the_speeds_is_read_as_it_is(place):
    state, root, _ = place
    clip = _put(root, "mocap/a01_wave.fbx", 2000)
    store = moves._file(state, "test")
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps({"steps": {}, "ways": {}}), encoding="utf-8")
    assert moves.movements(state, "test")["speeds"] == {}
    _speed(state, clip, 1.1)
    assert moves.movements(state, "test")["speeds"] == {clip: 1.1}
    store.write_text(json.dumps({"steps": {}, "ways": {}, "speeds": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="скоростей"):
        moves.movements(state, "test")

def test_required_predecessor_cannot_be_bypassed_by_agent_or_discovered_game(place):
    state, root, _ = place
    video = _put(root, "shots/actor/a01_wave.mp4", 1000)
    cap = _put(root, "mocap/previews/a01_wave.mp4", 2000)
    _say(state, video, "like")
    game = _put(root, "play/a01_wave.mp4", 3000)
    asked = {"project_id": "test", "code": "a01", "stage": 3, "item_key": game}
    assert _one(state)["now"] == {"stage": 1, "need": "review"}
    with pytest.raises(ValueError, match="принят"):
        board.AGENT_ACTIONS["add_movement_step"].check(state, asked)  # file scan must not be a bypass
    with pytest.raises(ValueError, match="принят"):
        board.AGENT_ACTIONS["add_movement_step"].check(state, {**asked, "item_key": "product:play/new.mp4"})
    _say(state, cap, "like")
    assert _one(state)["now"] == {"stage": 2, "need": "make"}


def test_explicit_owner_route_can_start_at_motion_or_character_but_not_agent(place):
    state, root, _ = place
    clip = _put(root, "elsewhere/direct.glb", 3000)
    asked = {"project_id": "test", "code": "a01", "stage": 2, "item_key": clip}
    with pytest.raises(ValueError, match="принят"):
        board.AGENT_ACTIONS["add_movement_step"].check(state, asked)
    assert "set_movement_route" not in board.AGENT_ACTIONS
    board._run_action("set_movement_route", {"project_id": "test", "code": "a01", "required": [2,3], "reason": "Готовый клип на персонаже"}, state)
    board.AGENT_ACTIONS["add_movement_step"].check(state, asked)
    board._run_action("add_movement_step", asked, state)
    row = _one(state)
    assert row["required"] == [2,3] and row["now"] == {"stage": 2, "need": "review"}
    _say(state, clip, "like")
    assert _one(state)["now"] == {"stage": 3, "need": "make"}


@pytest.mark.parametrize("route", [[0, 2, 3], [1, 2, 3], [2, 3], [3]])
def test_owner_routes_vary_without_changing_capture_or_facial_method(place, route):
    state, root, _ = place
    board._run_action("set_movement_route", {"project_id": "test", "code": "a01", "required": route, "reason": "Different sources and target binding"}, state)
    first = route[0]
    key = _put(root, "elsewhere/clip.glb", 1000)
    asked = {"project_id": "test", "code": "a01", "stage": first, "item_key": key, "note": "body from body, face from face, target-specific anchors", "agent": "maker"}
    board._run_action("add_movement_step", asked, state)
    assert _one(state)["required"] == route
    assert _one(state)["now"] == {"stage": first, "need": "review"}
    if len(route) > 1:
        nxt = {**asked, "stage": route[1], "item_key": _put(root, "elsewhere/next.glb", 2000)}
        with pytest.raises(ValueError, match="принят"):
            board._run_action("add_movement_step", nxt, state)
        _say(state, key, "like")
        board._run_action("add_movement_step", nxt, state)
        assert _one(state)["now"] == {"stage": route[1], "need": "review"}

def test_review_since_is_an_actual_gate_not_just_agent_advice(place):
    state, root, _ = place
    video = _put(root, "shots/actor/a01_wave.mp4", 1000)
    cap = _put(root, "mocap/previews/a01_wave.mp4", 2000)
    _say(state, video, "like")
    _say(state, cap, "like")
    cfg = root / guide.GUIDE
    data = json.loads(cfg.read_text(encoding="utf8"))
    data["tracks"][0]["review_since"] = {"Capture": "2099-01-01"}
    cfg.write_text(json.dumps(data), encoding="utf8")
    row = _one(state)
    assert row["now"] == {"stage": 1, "need": "review"}
    assert row["steps"][1][-1]["review_since"] == "2099-01-01"
    with pytest.raises(ValueError, match="принят"):
        moves.goes_on(state, {"project_id": "test", "code": "a01", "stage": 2})


def test_replaced_model_invalidates_accepted_paired_preview(place):
    state, root, _ = place
    video = _put(root, "shots/actor/a01_wave.mp4", 1000)
    cap = _put(root, "mocap/previews/a01_wave.mp4", 2000)
    _put(root, "mocap/a01_wave.fbx", 2000)
    _say(state, video, "like")
    _say(state, cap, "like")
    assert _one(state)["now"] == {"stage": 2, "need": "make"}
    _put(root, "mocap/a01_wave.fbx", 4_000_000_000)
    row = _one(state)
    assert row["now"] == {"stage": 1, "need": "review"}
    assert row["steps"][1][-1]["stale"]
    with pytest.raises(ValueError, match="принят"):
        moves.goes_on(state, {"project_id": "test", "code": "a01", "stage": 2})

def test_removing_a_rejection_never_restores_a_previous_yes(place):
    state, root, _ = place
    first = _put(root, "shots/actor/a01_wave.mp4", 1000)
    _say(state, first, "like")
    later = _put(root, "shots/actor/a01_wave_2.mp4", 2000)
    _say(state, later, "dislike")
    _historical_entry(state, later)
    gate = {"project_id": "test", "code": "a01", "stage": 1}
    row = _one(state)
    assert row["now"] == {"stage": 0, "need": "review"}
    assert row["steps"][0][-1]["was"] == "like"
    with pytest.raises(ValueError, match="отклонил"):
        board._run_action("check_movement_stage", gate, state)
    _say(state, first, "like")
    assert board._run_action("check_movement_stage", gate, state)["ok"]


def test_previously_approved_final_without_the_old_sources_stays_visible(place):
    state, root, _ = place
    key = _put(root, "play/a01_wave.mp4", 3000)
    _say(state, key, "like")
    row = _one(state)
    assert row["legacy_final"] and row["now"]["need"] == "done"
    with pytest.raises(ValueError, match="принят"):
        moves.goes_on(state, {"project_id": "test", "code": "a01", "stage": 3})
    _say(state, _put(root, "mocap/previews/a01_wave.mp4", 2000), "rework")
    assert not _one(state)["legacy_final"]
    assert _one(state)["steps"][-1][-1]["verdict"] == "like"


def test_changing_a_route_preserves_its_reason_and_scopes_by_code(place):
    state, _, _ = place
    first = moves.set_route(state, moves.SetRoute(project_id="test", code="a01", required=[2, 3], reason="Direct"), 4)
    moves.set_route(state, moves.SetRoute(project_id="test", code="A01", required=[1, 2, 3], reason="Capture"), 4)
    current = moves._read(state, "test")
    assert current["route_history"] == {"a01": [first]}
    assert current["routes"]["a01"]["required"] == [1, 2, 3]


def _calendar_series(place, monkeypatch, *, since="2026-12-20", verdict="like", capture="like"):
    from datetime import datetime
    state, root, _ = place
    cfg = root / guide.GUIDE
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["tracks"][0]["review_since"] = {"Capture": since}
    cfg.write_text(json.dumps(data), encoding="utf-8")

    def stamp(day):
        return f"2026-12-{day}T07:14:13.950646+01:00"

    def file(name, day):
        return _put(root, name, datetime.fromisoformat(stamp(day)).timestamp() - 300)

    monkeypatch.setattr(board, "_now_iso", lambda: stamp(16))
    _say(state, file("shots/actor/a01_wave.mp4", 16), "like")
    monkeypatch.setattr(board, "_now_iso", lambda: stamp(17))
    file("mocap/a01_wave.fbx", 17)
    key = file("mocap/previews/a01_wave.mp4", 17)
    if capture:
        _say(state, key, capture)
    for n in range(5):
        path = file(f"rig/a01_take_{n}.glb", 20 + n)
    monkeypatch.setattr(board, "_now_iso", lambda: stamp(29))
    if verdict:
        _say(state, path, verdict)
    return key, path


def test_later_approved_rig_covers_only_the_calendar_check(place, monkeypatch):
    state, root, comp = place
    cap, rig = _calendar_series(place, monkeypatch)
    before = board._load_verdicts(state, "test")
    ask = {"project_id": "test", "code": "a01", "stage": 3}
    row = board._run_action("list_movements", {"project_id": "test", "code": "a01"}, state)["movements"][0]
    assert row["now"] == {"stage": 3, "need": "make"}
    assert row["blocked"] == [] and not row["legacy_final"]
    item = row["steps"][1][-1]
    assert item["was"] == "like" and not item["stale"] and item["review_since"] == "2026-12-20"
    assert item["review_covered_by"] == 2 and row["steps"][2][-1]["verdict"] == "like"
    assert board._run_action("check_movement_stage", ask, state)["ok"]
    assert board._load_verdicts(state, "test") == before
    assert "Сверь с владельцем этап Capture" not in guide.review_help(comp, state, "a01")
    with pytest.raises(ValueError, match="2026-12-20"):
        board._run_action("check_movement_stage", {**ask, "stage": 2, "item_key": rig}, state)
    key = _put(root, "extra/result.mp4", row["steps"][2][-1]["modified"] + 30)
    board._run_action("add_movement_step", {**ask, "item_key": key, "enforce": True}, state)
    assert _one(state)["now"] == {"stage": 3, "need": "review"}
    _say(state, key, "rework")
    assert _one(state)["now"] == {"stage": 3, "need": "redo"}
    _say(state, key, "like")
    assert _one(state)["now"] == {"stage": 3, "need": "done"}
    assert not _one(state)["legacy_final"]
    assert board._load_verdicts(state, "test")[cap] == before[cap]


@pytest.mark.parametrize("reason", ["model", "preview", "input", "rig", "dislike", "rework", "undecided",
                                    "new_rule", "route", "missing", "no_capture", "new_take", "order"])
def test_calendar_exception_never_invents_approval(place, monkeypatch, reason):
    state, root, _ = place
    cap, rig = _calendar_series(place, monkeypatch, since="2026-12-30" if reason == "new_rule" else "2026-12-20",
                                verdict="" if reason == "undecided" else "like",
                                capture="" if reason == "no_capture" else "like")
    if reason in ("dislike", "rework"):
        _say(state, cap, reason)
    if reason == "route":
        board._run_action("set_movement_route", {"project_id":"test","code":"a01","required":[0,1,2,3],"reason":"Explicit"}, state)
    if reason in ("model", "preview", "input", "rig", "new_take"):
        path = {"model": "mocap/a01_wave.fbx", "preview": cap[8:], "input": "shots/actor/a01_wave.mp4",
                "rig": rig[8:], "new_take": "mocap/previews/a01_new.mp4"}[reason]
        _put(root, path, 4_000_000_000)
    if reason == "missing":
        (root / "shots/actor/a01_wave.mp4").unlink()
    if reason == "order":
        for path in (root / "rig").glob("*.glb"):
            os.utime(path, (2000, 2000))
    row = _one(state)
    assert row["now"]["stage"] < 3 and 3 in row["blocked"]
    if reason in ("model", "preview"):
        assert row["steps"][1][-1]["stale"] and not row["steps"][1][-1].get("review_since")
    ask = {"project_id":"test", "code":"a01", "stage":3}
    with pytest.raises(ValueError):
        board._run_action("check_movement_stage", ask, state)
    with pytest.raises(ValueError):
        board._run_action("add_movement_step", {**ask, "item_key": _put(root, "other/new.mp4", 200), "enforce": True}, state)


def _inbox(state):
    return board._run_action("list_verdicts", {"project_id": "test", "attention": True}, state)["attention"]


@pytest.mark.parametrize("decision,need", [("like", "make"), ("dislike", "redo"), ("rework", "redo")])
def test_reply_never_reopens_a_gate_or_authorizes_an_edit(place, decision, need):
    state, root, _ = place
    key = _put(root, "shots/actor/a01_wave.mp4", 1000)
    args = {"project_id": "test", "item_key": key}
    assert _inbox(state)[key]["bucket"] == "waits"
    before = _say(state, key, decision)["entry"]
    board._run_action("add_agent_comment", {**args, "agent": "helper", "observation": "Checked again"}, state)
    status = _inbox(state)[key]
    assert status["protected"] and status["bucket"] == "history"
    assert _one(state)["now"]["need"] == need
    for extra in ({}, {"new_version": True}, {"reconsider": True}, {"review_token": status["token"]}):
        with pytest.raises(ValueError):
            board._run_action("save_verdict", {**args, "verdict": "like", **extra}, state)
    with pytest.raises(ValueError):
        board._run_action("save_remark", {**args, "new_version": True, "remark": {"text": "old"}}, state)
    with pytest.raises(ValueError):
        board._run_action("request_review", args, state)
    assert board._load_verdicts(state, "test")[key]["updated_at"] == before["updated_at"]
    edit = {**args, "verdict": "rework", "review_token": status["token"], "reconsider": True,
            "seen_updated_at": before["updated_at"]}
    with pytest.raises(ValueError):
        board._run_action("save_verdict", {**edit, "seen_updated_at": ""}, state)
    result = board._run_action("save_verdict", edit, state)
    assert result["entry"]["previous"][0]["verdict"] == decision
    assert result["attention"]["protected"]
    with pytest.raises(ValueError):
        board._run_action("save_verdict", edit, state)


def test_current_request_not_earlier_take_or_unassigned_material(place, monkeypatch):
    state, root, _ = place
    old = _put(root, "shots/actor/a01_v1.mp4", 1000)
    first = _inbox(state)[old]
    key = _put(root, "shots/actor/a01_v2.mp4", 2000)
    diagnostic = _put(root, "archive/check.mp4", 500)
    status = _inbox(state)
    assert status[old]["protected"] and status[key]["bucket"] == "waits" and diagnostic not in status
    with pytest.raises(ValueError):
        board._run_action("save_verdict", {"project_id": "test", "item_key": old, "verdict": "like",
                                           "review_token": first["token"], "seen_updated_at": ""}, state)
    monkeypatch.setattr(board, "_now_iso", lambda: "2020-01-02T10:00:00+00:00")
    _say(state, key, "like")
    assert _inbox(state)[key]["protected"]
    _put(root, "shots/actor/a01_v2.mp4", 1660000000)
    status = _inbox(state)[key]
    assert status["bucket"] == "waits" and status["stale"] and not status["protected"]
    monkeypatch.setattr(board, "_now_iso", lambda: "2024-01-01T10:00:00+00:00")
    assert _say(state, key, "rework")["entry"]["previous"][0]["verdict"] == "like"


def test_covered_capture_and_approved_rig_have_no_inbox_write_path(place, monkeypatch):
    state, _, _ = place
    capture, rig = _calendar_series(place, monkeypatch)
    status = _inbox(state)
    assert not status[capture]["due"]
    for key in (capture, rig):
        assert status[key]["protected"]
        with pytest.raises(ValueError, match="Пересмотреть"):
            board._run_action("save_verdict", {"project_id": "test", "item_key": key, "verdict": "dislike"}, state)
    assert _one(state)["now"] == {"stage": 3, "need": "make"}


def test_a_request_tells_the_agent_when_a_version_would_stand_as_another_result(place):
    state, root, _ = place
    first, second = _put(root, "output/still.png", 1000), _put(root, "output/still_v2.png", 2000)
    copy = _put(root, "_backup_2026-12-31/still.png", 900)
    ask = lambda key: board._run_action("request_review", {"project_id": "test", "item_key": key}, state)  # noqa: E731
    told = ask(second)
    assert told["beside"] == [first] and "series" in told["warning"]
    for key in (first, second):
        board._run_action("set_media_info", {"project_id": "test", "item_key": key, "title": "Кадр", "series": "Кадр"}, state)
    assert "warning" not in ask(second)
    with pytest.raises(ValueError, match="прежняя версия"):
        ask(copy)


def test_request_for_a_standalone_result_tracks_only_the_requested_bytes(place):
    state, root, _ = place
    target = "output/still.png"
    key = _put(root, target, 1000)
    args = {"project_id": "test", "item_key": key}
    assert "request_review" in board.AGENT_ACTIONS and "save_verdict" not in board.AGENT_ACTIONS
    assert key not in _inbox(state)
    board._run_action("request_review", args, state)
    original = _inbox(state)[key]
    board._run_action("request_review", args, state)
    assert _inbox(state)[key] == original and original["bucket"] == "waits"
    (root / target).write_bytes(b"new")
    os.utime(root / target, (1000, 1000))
    assert key not in _inbox(state)
    with pytest.raises(ValueError):
        board._run_action("save_verdict", {**args, "verdict": "like", "review_token": original["token"],
                                           "seen_updated_at": ""}, state)
    board._run_action("request_review", args, state)
    current = _inbox(state)[key]
    assert current["token"] != original["token"]
    result = board._run_action("save_verdict", {**args, "verdict": "like", "review_token": current["token"],
                                                "seen_updated_at": ""}, state)
    assert result["entry"]["sha256"] == current["sha"] and result["attention"]["protected"]
    with pytest.raises(ValueError):
        board._run_action("request_review", args, state)
