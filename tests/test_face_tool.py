"""«Лицо из видео» as a tool: what the project has, which track belongs to which video, saving with the changes and going on from them.
The reader of faces is a stand-in (``test_face_video``)."""
from __future__ import annotations

import json

import pytest
from conftest import owner_client
from test_face_video import _frames, _raw, _rom, _value, _video, face  # noqa: F401 — the fixture

from buildbible.extensions.media_workbench import face_track as ft
from buildbible.extensions.workbench import face_tool
from buildbible.onboarding import jobs, tool_guides
from buildbible.server.app import create_app

LIVELY = _frames(12) + [{"s": {"jawOpen": .6}, "g": [.3, .3, .95, .3, 1.0, 0.0]}] * 12


@pytest.fixture
def companion(tmp_path):
    home = tmp_path / "comp"
    home.mkdir()
    return home


def _read(companion, video):
    done = jobs.start_job(companion, "owner", "face-track", {"video": video}, {})
    assert done["status"] == "preview", done["error"]
    return done


def _file(companion, saved):
    return json.loads((companion / saved["file"]).read_text(encoding="utf-8"))


def _only(shelf):
    video, = shelf["videos"]
    return video


def test_a_video_its_reading_and_its_track_stand_together(face, companion):  # noqa: F811
    video = _video(companion, "smile", LIVELY)
    bare = _only(face_tool.shelf(companion))
    assert bare["name"] == "smile.mp4" and bare["read"] is None and bare["kept"] is None
    first, last = _read(companion, video), _read(companion, video)
    told = _only(face_tool.shelf(companion))["read"]
    assert told["job"] == last["id"] != first["id"] and told["same"] and not told["profile"]
    points = json.loads((companion / told["points"]).read_text())
    assert points["parts"] == [["lips", 2, True]] and len(points["frames"]) == 24 and points["frames"][0] == [100, 200, 300, 400]
    saved = face_tool.save(companion, "owner", f"job:{last['id']}", {}, "")
    assert saved["asset"] == "smile-face" and saved["name"] == "smile.face.json" and "edit" not in saved
    shelf = face_tool.shelf(companion)
    assert _only(shelf)["kept"]["sha"] == saved["sha"] and shelf["tracks"] == []


def test_a_track_kept_before_tracks_told_their_video_is_known_by_its_name(face, companion):  # noqa: F811
    _video(companion, "smile", LIVELY)
    old = ft.make_track(ft.Raw(_raw(LIVELY)), "face_landmarker:smile.mp4 +profile")
    camera = {**old, "source": "camera"}
    for name, track in (("smile-face", old), ("camera-face", camera)):
        jobs.add_asset_bytes(companion, "owner", name, f"{name}.face.json", json.dumps(track).encode())
    shelf = face_tool.shelf(companion)
    assert _only(shelf)["kept"]["asset"] == "smile-face" and [t["asset"] for t in shelf["tracks"]] == ["camera-face"]


def test_changes_are_saved_over_what_was_read_and_go_on_from_it(face, companion):  # noqa: F811
    video = _video(companion, "smile", LIVELY)
    job = _read(companion, video)["id"]
    first = face_tool.save(companion, "owner", f"job:{job}", {"gain": 1.5, "keys": [{"c": "browInnerUp", "t": .25, "v": 1}]}, "")
    stronger = _file(companion, first)
    origin = first["edit"]["of"]
    read = face_tool._track_of(companion, origin)
    assert "edit" not in read and _value(stronger, 20, "jawOpen") == pytest.approx(1.5 * _value(read, 20, "jawOpen"), abs=1e-3) and _value(stronger, 6, "browInnerUp") == 1
    # the next change is counted from the reading, not from what was saved
    key = f"asset:{first['asset']}@{first['sha']}"
    second = face_tool.save(companion, "owner", key, {"gain": .5}, first["sha"])
    assert second["asset"] == first["asset"] and second["edit"]["of"] == origin and second["edit"]["keys"] == []
    assert _value(_file(companion, second), 20, "jawOpen") == pytest.approx(.5 * _value(read, 20, "jawOpen"), abs=1e-3)
    # the same once more is not one more version; the sliders at zero give the reading back
    again = face_tool.save(companion, "owner", f"asset:{second['asset']}@{second['sha']}", {"gain": .5}, second["sha"])
    assert again["sha"] == second["sha"]
    back = face_tool.save(companion, "owner", f"asset:{second['asset']}@{second['sha']}", {}, second["sha"])
    assert back["sha"] == origin.split("@")[1] and _file(companion, back) == read


def test_a_lock_alone_is_kept_with_the_track(face, companion):  # noqa: F811
    job = _read(companion, _video(companion, "smile", LIVELY))["id"]
    saved = face_tool.save(companion, "owner", f"job:{job}", {"held": ["mouth"]}, "")
    now = _file(companion, saved)
    assert now["edit"]["held"] == ["mouth"] and now["data"] == face_tool._track_of(companion, now["edit"]["of"])["data"]


def test_somebody_elses_save_is_not_overwritten(face, companion):  # noqa: F811
    video = _video(companion, "smile", LIVELY)
    job = _read(companion, video)["id"]
    mine = face_tool.save(companion, "owner", f"job:{job}", {}, "")
    theirs = face_tool.save(companion, "agent:x", f"asset:{mine['asset']}@{mine['sha']}", {"calm": .3}, mine["sha"])
    for start in (f"asset:{mine['asset']}@{mine['sha']}", f"job:{_read(companion, video)['id']}"):
        with pytest.raises(jobs.Conflict):
            face_tool.save(companion, "owner", start, {"gain": 1.2}, mine["sha"])
    assert _only(face_tool.shelf(companion))["kept"]["sha"] == theirs["sha"]


def test_a_track_saved_while_he_saw_none_is_not_overwritten(face, companion):  # noqa: F811
    job = _read(companion, _video(companion, "smile", LIVELY))["id"]
    theirs = face_tool.save(companion, "agent:x", f"job:{job}", {"calm": .3})
    with pytest.raises(jobs.Conflict):
        face_tool.save(companion, "owner", f"job:{job}", {"gain": 1.2}, "")
    # an agent says nothing of what it has seen: its save goes over
    assert face_tool.save(companion, "agent:x", f"job:{job}", {"gain": 1.2})["asset"] == theirs["asset"]


def test_of_two_tracks_of_a_video_the_one_on_the_screen_is_saved_over(face, companion):  # noqa: F811
    video = _video(companion, "smile", LIVELY)
    job = _read(companion, video)["id"]
    first = face_tool.save(companion, "owner", f"job:{job}", {})
    # "a-…" stands before "smile-face" in the list of assets and was made later
    jobs.add_asset_bytes(companion, "agent:x", "a-second", "a.face.json", (companion / first["file"]).read_bytes() + b" ")
    shown = _only(face_tool.shelf(companion))["kept"]
    assert shown["asset"] == "a-second"
    saved = face_tool.save(companion, "owner", f"job:{job}", {"gain": 1.2}, shown["sha"])
    assert saved["asset"] == "a-second" and [t["asset"] for t in face_tool.shelf(companion)["tracks"]] == ["smile-face"]


def test_a_new_reading_of_a_video_goes_into_the_same_track(face, companion):  # noqa: F811
    video = _video(companion, "smile", LIVELY)
    first = face_tool.save(companion, "owner", f"job:{_read(companion, video)['id']}", {"gain": 1.2}, "")
    profile = jobs.start_job(companion, "owner", "face-calibrate", {"take1": _video(companion, "rom", _rom())}, {"neutral_sec": 1.0})
    kept = jobs.keep_output(companion, "owner", profile["id"], "profile", "face-profile")
    tuned = jobs.start_job(companion, "owner", "face-track", {"video": video, "profile": f"face-profile@{kept['sha']}"}, {})
    # it was seen before the first one was saved: the person is told
    with pytest.raises(jobs.Conflict):
        face_tool.save(companion, "owner", f"job:{tuned['id']}", {}, "0" * 64)
    second = face_tool.save(companion, "owner", f"job:{tuned['id']}", {}, first["sha"])
    assert second["asset"] == first["asset"] and second["sha"] != first["sha"] and "+profile" in _file(companion, second)["source"]
    shelf = face_tool.shelf(companion)
    assert shelf["profiles"][0]["asset"] == "face-profile" and shelf["profiles"][0]["takes"] == ["rom.mp4"] and shelf["profiles"][0]["gain"] > 0 and shelf["profiles"][0]["off"] == []
    # another video with a like name has a track of its own
    other = face_tool.save(companion, "owner", f"job:{_read(companion, _video(companion, 'smile-2', LIVELY[:20]))['id']}", {}, "")
    assert other["asset"] == "smile-2-face"


def test_a_damaged_track_does_not_hide_the_others(face, companion):  # noqa: F811
    _video(companion, "smile", LIVELY)
    jobs.add_asset_bytes(companion, "owner", "broken-face", "broken.face.json", b"{")
    jobs.add_asset_bytes(companion, "owner", "face-profile", "face-profile.json", b"[]")
    shelf = face_tool.shelf(companion)
    assert _only(shelf)["name"] == "smile.mp4" and [t["asset"] for t in shelf["tracks"]] == ["broken-face"] and len(shelf["profiles"]) == 1
    for start in ("asset:broken-face@" + shelf["tracks"][0]["sha"], "job:j-000000000000000000000000", "nothing"):
        with pytest.raises((ValueError, FileNotFoundError)):
            face_tool.save(companion, "owner", start, {}, "")


def test_an_agent_goes_the_same_way(face, companion, tmp_path):  # noqa: F811
    product, state = tmp_path / "game", face["state"]
    product.mkdir()
    made = owner_client(create_app(db_path=state / "buildbible.db")).post("/api/connected", json={"product": str(product), "companion": str(companion)})
    assert made.status_code in (200, 201), made.text
    tool = jobs.TOOLS["face"]
    video = _video(companion, "smile", LIVELY)
    _video(companion, "other", LIVELY)
    job = _read(companion, video)["id"]

    def use(name, **fields):
        return json.loads(tool_guides.use(companion, "test", "face", name, fields, state))

    told = use("shelf")
    assert told["videos"] == [{"video": video, "read": f"job:{job}"}] and len(told["without_track"]) == 1
    seen = use("look", track=f"job:{job}")
    assert seen["n"] == 24 and seen["course"][0] == "0.0: спокойно" and "jawOpen" in seen["course"][1] and "unseen" not in seen
    away = _read(companion, _video(companion, "away", _frames(12) + [{"s": {}, "face": False}] * 12))["id"]
    fps = use("look", track=f"job:{away}")["fps"]
    assert use("look", track=f"job:{away}")["unseen"] == [[round(12 / fps, 2), round(24 / fps, 2)]], "the agent is told where the face was not seen"
    use("save", track=f"job:{job}", edit={"calm": .2})
    mine = lambda: next(v for v in use("shelf")["videos"] if v["video"] == video)["saved"]  # noqa: E731  (the video read last stands first)
    saved = mine()
    seen = use("look", track=saved["key"])["edit"]
    assert saved["edit"]["calm"] == .2 and seen["calm"] == .2
    use("save", track=saved["key"], edit={**seen, "gain": 1.2})   # what it was told is what it may give back
    assert mine()["edit"] == {**seen, "gain": 1.2}
    assert jobs.asset_state(companion, "smile-face")["log"][-1]["by"] == "agent:test"
    assert tool.guide.is_file() and "save" in tool.guide.read_text(encoding="utf-8")
