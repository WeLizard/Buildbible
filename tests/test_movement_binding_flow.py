"""A real job/pipeline result publishes into the movement board through its revision metadata."""
import json
import time
from pathlib import Path

import pytest
from pydantic import BaseModel

from buildbible.extensions.workbench import review_board as board, review_guide as guide
from buildbible.onboarding import jobs, pipelines
from buildbible.onboarding.adopt import adopt_project


class Payload(BaseModel):
    token: str


def _make_video(inputs, params, out):
    path = out / f"a01_{params.token}.mp4"
    path.write_bytes(("small test video marker " + params.token).encode("ascii"))
    return {"video": path}


@pytest.fixture
def place(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    product, companion = tmp_path / "product", tmp_path / "companion"
    (product / "docs").mkdir(parents=True)
    (product / "shots").mkdir()
    (product / "shots" / "a01_original.mp4").write_bytes(b"original test marker")
    (product / guide.GUIDE).write_text(json.dumps({
        "stages": ["Проба", "Риг"],
        "tracks": [{"prefix": "a", "title": "Движение", "folders": [["shots"], ["rig"]]}],
    }, ensure_ascii=False), encoding="utf-8")
    connected = adopt_project(product, companion, project_id="movement-binding-test",
                              db_path=state / "buildbible.db")
    assert connected["product_unchanged"]
    assert guide.roots(state, connected["project_id"])["companion"] == companion.resolve()

    operation_id = "movement-binding-test-video"
    operation = jobs.Operation(operation_id, "Тестовый ролик", [], Payload, _make_video,
                               outputs=["video"], derives=True)
    jobs.register(operation)
    pipeline = pipelines.gated(operation_id, {"token": "pipeline"}, title="Проверка привязки")
    pipeline["id"] = "movement-binding-test-flow"
    pipelines.PIPELINES[pipeline["id"]] = pipeline
    yield {"state": state, "product": product, "companion": companion,
           "pid": connected["project_id"], "operation": operation_id, "pipeline": pipeline["id"]}
    pipelines.PIPELINES.pop(pipeline["id"], None)
    jobs.OPERATIONS.pop(operation_id, None)


def _wait_for_gate(place, run_id):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        state = pipelines.run_state(place["companion"], run_id, state_dir=place["state"])
        take = state["steps"][0]["takes"][0]
        if take["status"] == "review":
            return state
        if take["status"] == "failed":
            raise AssertionError(take.get("error"))
        time.sleep(0.02)
    raise AssertionError("pipeline did not reach its owner gate")


def _movement(place):
    return board._run_action("list_movements", {"project_id": place["pid"], "code": "a01"}, place["state"])["movements"][0]


def _key_for(place, asset, sha):
    meta = jobs.revision_meta(place["companion"], asset, sha)
    return f"companion:assets/{asset}/revs/{sha}/{meta['name']}"


def test_pipeline_keep_and_import_publish_exact_revisions_without_manual_step(place):
    binding = {"code": "a01", "stage": 0, "role": "attempt", "step": pipelines.GATED_STEP, "output": "video"}
    started = pipelines.start_run(place["companion"], "owner", place["pipeline"], {}, {},
                                  state_dir=place["state"])
    _wait_for_gate(place, started["id"])
    result = pipelines.verdict(place["companion"], started["id"], pipelines.GATED_STEP, 1, "approved",
                               state_dir=place["state"], binding=binding)
    take = result["steps"][0]["takes"][0]
    kept_asset, _, kept_sha = take["kept"]["video"].partition("@")
    kept_key = _key_for(place, kept_asset, kept_sha)
    assert jobs.revision_meta(place["companion"], kept_asset, kept_sha)["origin"]["binding"] == binding
    row = _movement(place)
    assert any(step["key"] == kept_key for step in row["steps"][0])
    assert kept_key not in board._run_action("list_verdicts", {"project_id": place["pid"]}, place["state"])["verdicts"]

    # A direct agent job gets the same automatic publication path when its selected output is kept.
    direct_binding = {"code": "a01", "stage": 0, "role": "attempt", "output": "video"}
    direct = jobs.start_job(place["companion"], "agent:tester", place["operation"], {},
                            {"token": "direct"}, binding=direct_binding)
    kept = jobs.keep_output(place["companion"], "owner", direct["id"], "video", "direct-video")
    assert jobs.keep_output(place["companion"], "owner", direct["id"], "video", "direct-video")["sha"] == kept["sha"]
    direct_key = _key_for(place, "direct-video", kept["sha"])
    assert any(step["key"] == direct_key for step in _movement(place)["steps"][0])

    # Import uses no output selector, preserves its origin binding, and publishes the copied revision itself.
    (place["product"] / "shots" / "import.mp4").write_bytes(b"import test marker")
    imported = jobs.import_asset(place["companion"], "owner", "imported-video", "product",
                                 "shots/import.mp4", binding={"code": "a01", "stage": 0, "role": "attempt"})
    repeated = jobs.import_asset(place["companion"], "owner", "imported-video", "product",
                                 "shots/import.mp4", binding={"code": "a01", "stage": 0, "role": "attempt"})
    assert repeated["sha"] == imported["sha"]
    imported_key = _key_for(place, "imported-video", imported["sha"])
    assert any(step["key"] == imported_key for step in _movement(place)["steps"][0])


def test_new_attempt_is_refused_when_the_previous_stage_gate_changes_before_keep(place):
    original = "product:shots/a01_original.mp4"
    board._run_action("save_verdict", {"project_id": place["pid"], "item_key": original,
                                        "verdict": "like", "comment": ""}, place["state"])
    binding = {"code": "a01", "stage": 1, "role": "attempt", "output": "video"}
    job = jobs.start_job(place["companion"], "agent:tester", place["operation"], {},
                         {"token": "stage-one"}, binding=binding)
    view = board._run_action("list_verdicts", {"project_id": place["pid"], "attention": True}, place["state"])
    decision = {"project_id": place["pid"], "item_key": original, "verdict": "rework", "comment": "изменился gate"}
    with pytest.raises(ValueError, match="Пересмотреть"):
        board._run_action("save_verdict", decision, place["state"])
    board._run_action("save_verdict", {**decision, "reconsider": True,
                                        "review_token": view["attention"][original]["token"],
                                        "seen_updated_at": view["verdicts"][original]["updated_at"]}, place["state"])
    with pytest.raises(ValueError, match="должна быть принята владельцем"):
        jobs.keep_output(place["companion"], "owner", job["id"], "video", "late-video")
    with pytest.raises(ValueError, match="должна быть принята владельцем"):
        jobs.start_job(place["companion"], "agent:tester", place["operation"], {},
                       {"token": "new-attempt"}, binding=binding)


def _videos(place):
    return board._run_action("list_movement_videos", {"project_id": place["pid"]}, place["state"])


def test_same_original_is_one_attempt_and_disagreeing_reviews_remain_visible(place):
    companion = place["companion"]
    ref = {"code": "a01", "stage": 0, "role": "attempt"}
    saved = jobs.import_asset(companion, "agent:tester", "copy", "product", "shots/a01_original.mp4", binding=ref)
    key = "companion:" + saved["file"]
    original = "product:shots/a01_original.mp4"
    for target, mark in ((original, "like"), (key, "dislike")):
        board._run_action("save_verdict", {"project_id": place["pid"], "item_key": target, "verdict": mark,
                                          "comment": mark}, place["state"])
    before = board._load_verdicts(place["state"], place["pid"])
    assert [it["key"] for it in _movement(place)["steps"][0]] == [original]
    row = next(v for v in _videos(place)["videos"] if v["key"] == key)
    assert row["role"] == "alias" and row["canonical"] == original and row["conflict"]
    assert row["canonical_verdict"] == "like" and row["verdict"] == "dislike"
    assert board._load_verdicts(place["state"], place["pid"]) == before


def test_unassigned_owner_video_can_be_linked_without_changing_the_gate(place):
    root, pid, state = place["companion"], place["pid"], place["state"]
    before = _movement(place)
    job = jobs.start_job(root, "owner", place["operation"], {}, {"token": "side"})
    asset = jobs.keep_output(root, "owner", job["id"], "video", "side")
    key = "companion:" + asset["file"]
    row = next(v for v in _videos(place)["videos"] if v["key"] == key)
    assert row["role"] == "unassigned"
    payload = {"project_id": pid, "item_key": key, "seen_modified": row["modified"],
               "binding": {"code": "a01", "stage": 0, "role": "view"}}
    assert "bind_movement_video" not in board.AGENT_ACTIONS
    with pytest.raises(ValueError):
        board._run_action("bind_movement_video", {**payload, "seen_modified": 0}, state)
    assert board._run_action("bind_movement_video", payload, state)["ok"]
    row = next(v for v in _videos(place)["videos"] if v["key"] == key)
    assert (row["code"], row["stage"], row["role"]) == ("a01", 0, "view")
    assert _movement(place) == before
    assert not board._load_verdicts(state, pid)


def test_invalid_role_or_unknown_pipeline_output_never_becomes_a_take(place):
    root = place["companion"]
    binding = {"code": "a01", "stage": 0, "role": "attempt", "step": pipelines.GATED_STEP, "output": "missing"}
    run = pipelines.start_run(root, "owner", place["pipeline"], {}, {}, state_dir=place["state"])
    _wait_for_gate(place, run["id"])
    with pytest.raises(ValueError):
        pipelines.verdict(root, run["id"], pipelines.GATED_STEP, 1, "approved", state_dir=place["state"], binding=binding)
    assert _wait_for_gate(place, run["id"])["steps"][0]["takes"][0]["status"] == "review"
    with pytest.raises(ValueError):
        jobs.import_asset(root, "owner", "bad", "product", "shots/a01_original.mp4", binding={**binding, "role":"accept"})
    assert not (root/"assets/bad").exists()


def test_pipeline_resolves_single_output_before_owner_approval(place):
    root, state = place["companion"], place["state"]
    binding = {"code": "a01", "stage": 0, "role": "view", "step": pipelines.GATED_STEP}
    run = pipelines.start_run(root, "agent:tester", place["pipeline"], {}, {}, state_dir=state, binding=binding)
    take = _wait_for_gate(place, run["id"])
    exact = {**binding, "output": "video"}
    assert take["binding"] == exact
    result = pipelines.verdict(root, run["id"], pipelines.GATED_STEP, 1, "approved", state_dir=state, binding=exact)
    ref = result["steps"][0]["takes"][0]["kept"]["video"]
    assert _videos(place)["videos"][0]["key"] == _key_for(place, *ref.split("@"))
    assert _videos(place)["videos"][0]["role"] == "view"
    assert len(_movement(place)["steps"][0]) == 1


def test_changed_bound_video_does_not_restore_an_earlier_approval(place):
    root = place["companion"]
    job = jobs.start_job(root, "agent:tester", place["operation"], {}, {"token": "new"},
                         binding={"code": "a01", "stage": 0, "role": "attempt"})
    stored = jobs.keep_output(root, "agent:tester", job["id"], "video", "changed")
    file = root / stored["file"]
    file.write_bytes(b"x" * file.stat().st_size)
    last = _movement(place)["steps"][0][-1]
    assert last["stale"] and last["key"] == "companion:" + stored["file"]


def test_private_import_origin_is_not_exposed_and_owner_can_detach(place, monkeypatch):
    root, state = place["companion"], place["state"]
    (place["product"] / "shots" / "new.mp4").write_bytes(b"new")
    saved = jobs.import_asset(root, "owner", "new", "product", "shots/new.mp4",
                              binding={"code": "a01", "stage": 0, "role": "attempt"})
    monkeypatch.setattr(jobs, "copied_from", lambda *args: "closed:private/path.mp4")
    key = "companion:" + saved["file"]
    row = _movement(place)
    assert any(step["key"] == key for step in row["steps"][0])
    assert "private/path" not in json.dumps(row)
    data = {"project_id": place["pid"], "code": "a01", "item_key": key}
    assert board._run_action("drop_movement_step", data, state)["ok"]
    assert not board._run_action("drop_movement_step", data, state)["ok"]
    assert all(step["key"] != key for step in _movement(place)["steps"][0])
    assert (root / saved["file"]).is_file()
    assert board._run_action("add_movement_step", {**data, "stage": 0}, state)["ok"]
    assert sum(step["key"] == key for step in _movement(place)["steps"][0]) == 1


def test_same_job_kept_under_another_name_does_not_replace_first_key(place):
    root = place["companion"]
    job = jobs.start_job(root, "agent:tester", place["operation"], {}, {"token": "shared"},
                         binding={"code": "a01", "stage": 0, "role": "attempt"})
    first = jobs.keep_output(root, "agent:tester", job["id"], "video", "z-first")
    key = "companion:" + first["file"]
    board._run_action("save_verdict", {"project_id": place["pid"], "item_key": key, "verdict": "like"},
                      place["state"])
    duplicate = jobs.keep_output(root, "agent:tester", job["id"], "video", "a-later")
    actual = [step for step in _movement(place)["steps"][0] if step.get("binding")]
    assert len(actual) == 1 and actual[0]["key"] == key and actual[0]["verdict"] == "like"
    copy = next(v for v in _videos(place)["videos"] if v["key"] == "companion:" + duplicate["file"])
    assert copy["canonical"] == key and copy["role"] == "alias"
