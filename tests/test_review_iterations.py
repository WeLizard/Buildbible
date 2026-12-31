"""The owner and agent use the same archived revisions and owner remarks."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from buildbible.onboarding import changes, tool_guides
from buildbible.server.app import create_app
from conftest import owner_client

ACTION = "/api/workbench/tools/review-board/action"


@pytest.fixture
def connected(tmp_path, monkeypatch):
    state, product, companion = [tmp_path / name for name in ("state", "product", "companion")]
    state.mkdir()
    product.mkdir()
    locks_home = tmp_path / "home"
    locks_home.mkdir()
    monkeypatch.setenv("USERPROFILE", str(locks_home))
    monkeypatch.setenv("HOME", str(locks_home))
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    app = create_app(db_path=state / "buildbible.db")
    owner = owner_client(app)
    added = owner.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    assert added.status_code in (200, 201), added.text
    pid = added.json()["project_id"]

    def act(action, status=200, **payload):
        response = owner.post(ACTION, json={"action": action, "payload": {"project_id": pid, **payload}})
        assert response.status_code == status, response.text
        return response.json()

    def stream(key):
        root, path = key.split(":", 1)
        response = owner.get(f"/api/connected/{pid}/file", params={"root": root, "path": path})
        assert response.status_code == 200, response.text
        return response.content

    def agent(action, **payload):
        return json.loads(tool_guides.use(companion, "tester", "review-board", action, payload, state))

    yield product, companion, app, act, agent, stream


def picture(colour):
    data = io.BytesIO()
    Image.new("RGB", (20, 10), colour).save(data, format="JPEG")
    raw = data.getvalue()
    return raw, "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


def glb(geometry, *, hand=1, bind=1):
    matrices = struct.pack("<32f", *([bind] * 16), *([1] * 16))
    binary = matrices + geometry
    binary += b"\0" * (-len(binary) % 4)
    gltf = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": "Root", "children": [1]}, {"name": "Hand", "translation": [0, hand, 0]},
                  {"name": "Body", "skin": 0, "mesh": 0}],
        "meshes": [{"primitives": [{}]}],
        "skins": [{"joints": [0, 1], "inverseBindMatrices": 0}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(matrices)}],
        "accessors": [{"bufferView": 0, "type": "MAT4", "count": 2, "componentType": 5126}],
    }
    doc = json.dumps(gltf).encode("utf-8")
    doc += b" " * (-len(doc) % 4)
    return (struct.pack("<4sIIII", b"glTF", 2, 28 + len(doc) + len(binary), len(doc), 0x4E4F534A)
            + doc + struct.pack("<II", len(binary), 0x004E4942) + binary)


def pose():
    return {"schema": "rig-bench/1", "rig": {"fingerprint": "portable-profile/1"},
            "pose": {"targets": {"hand": [1, 2, 3]}, "pins": ["left_foot"], "morphs": {"smile": 0.2}},
            "camera": {"eye": [0, 1, 5], "look": [0, 1, 0]}, "selected": "hand"}


def context(iteration):
    return {"iteration_id": iteration["id"], "expected_head": iteration["head"]}


def test_studio_serves_rig_bench_and_common_iteration_modules(connected):
    owner = owner_client(connected[2])
    base = "/api/workbench/ui/motion-studio/bench/"
    for module in ("bench", "rig-bench", "rig-review", "rig-pose", "rig-pose-arp",
                   "rig-pose-profile", "rig-view", "rig-diagnostics", "rig-diagnostics-intersections",
                   "rig-axis-inputs", "rig-chains", "rig-gizmos"):
        script = owner.get(f"{base}{module}.mjs")
        assert script.status_code == 200 and "javascript" in script.headers["content-type"]
    imports = owner.get(base + "bench.css").content
    for sheet, rule in (("rig-bench.css", b".rb-channel-block"), ("rig-gizmos.css", b".rb-handle"),
                        ("rig-review.css", b".rb-review-frames")):
        assert sheet.encode() in imports
        response = owner.get(base + sheet)
        assert response.status_code == 200 and "text/css" in response.headers["content-type"]
        assert rule in response.content
    assert b"export function iterations" in owner.get("/static/kit/iteration.mjs").content


def test_archived_rig_review_roundtrip_with_exact_pose_and_frame(connected):
    product, companion, _app, act, agent, stream = connected
    first, next_ = glb(b"old"), glb(b"new")
    (product / "rig.glb").write_bytes(first)
    raw, frame = picture("blue")
    inspected = act("inspect_iteration_source", item_key="product:rig.glb")
    assert inspected["binding_fingerprint"] and inspected["sha256"] == hashlib.sha256(first).hexdigest()
    act("freeze_iteration", status=409, tool_id="rig-bench", item_key="product:rig.glb",
        snapshot=pose(), picture=frame, expected_sha256="f" * 64)
    iteration = act("freeze_iteration", tool_id="rig-bench", item_key="product:rig.glb",
                    snapshot=pose(), picture=frame, expected_sha256=inspected["sha256"])["iteration"]
    baseline = iteration["revisions"][0]
    assert stream(baseline["artifact_key"]) == first
    assert stream(baseline["picture_key"]) == raw
    assert baseline["snapshot"] == pose()
    assert json.loads(stream(iteration["snapshot_key"])) == pose()
    first_context = context(iteration)
    remark = {"where": "model", "part": "hand", "text": "Исправить кисть",
              "spot": {"on": "figure", "shape": "arrow", "bone": "Hand", "line": [[0.2, 0.3], [0.5, 0.6]]}}
    annotated = act("mark_iteration", **first_context, remark=remark)["iteration"]["revisions"][0]["remarks"][0]
    edited = {**annotated, "text": "Исправить кисть и ось пальца"}
    act("mark_iteration", **first_context, remark=edited, expected_remark_revision=annotated["drawing_revision"])
    act("mark_iteration", status=409, **first_context, remark=edited,
        expected_remark_revision=annotated["drawing_revision"])
    with pytest.raises(ValueError, match="после возврата"):
        agent("publish_candidate", **first_context, item_key="product:rig.glb")
    with pytest.raises(ValueError, match="нет действия"):
        agent("verdict_iteration", **first_context, verdict="like")
    act("save_verdict", status=422, item_key=baseline["artifact_key"], verdict="like")
    act("verdict_iteration", **first_context, verdict="rework")
    (product / "rig.glb").write_bytes(next_)  # The underlying path was overwritten.
    requested = agent("iteration_history", iteration_id=iteration["id"])["iteration"]["current"]
    assert requested["remarks"][0]["spot"]["file"] == baseline["picture_key"]
    assert requested["remarks"][0]["spot"]["shape"] == "arrow"
    assert requested["verdict"] == "rework"
    submitted = agent("publish_candidate", **first_context, item_key="product:rig.glb", note="Поправлены веса")
    assert submitted["compatibility"]["status"] == "unverified"
    act("verdict_iteration", status=409, **first_context, verdict="like")
    current = act("iteration_history", iteration_id=iteration["id"])["iteration"]
    revision = current["revisions"][-1]
    candidate_context = context(current)
    assert revision["snapshot"] == baseline["snapshot"]
    assert stream(revision["artifact_key"]) == next_
    assert stream(baseline["artifact_key"]) == first
    act("verdict_iteration", status=422, **candidate_context, verdict="like")
    with pytest.raises(ValueError, match="проверяет владелец"):
        agent("close_remark", item_key=baseline["artifact_key"], remark_id=annotated["id"],
              fixed_in=revision["artifact_key"], text="Исправлено", agent="owner")
    raw_two, frame_two = picture("red")
    act("refreeze_iteration", status=422, **candidate_context, expected_sha256=revision["sha256"],
        rig_fingerprint="other-fingerprint", picture=frame_two)
    captured = act("refreeze_iteration", **candidate_context, expected_sha256=revision["sha256"],
                   rig_fingerprint=pose()["rig"]["fingerprint"], picture=frame_two)["iteration"]["revisions"][-1]
    assert stream(captured["picture_key"]) == raw_two
    accepted = act("verdict_iteration", **candidate_context, verdict="like")["iteration"]
    assert [r["verdict"] for r in accepted["revisions"]] == ["rework", "like"]
    assert accepted["revisions"][0]["remarks"][0]["text"] == "Исправить кисть и ось пальца"
    assert json.loads(stream(accepted["snapshot_key"])) == pose()
    records = [e for e in changes.read_events(companion) if e.get("iteration_id") == iteration["id"]]
    assert [e["kind"] for e in records] == [
        "review_iteration_frozen", "review_iteration_annotated", "review_iteration_annotated",
        "review_iteration_decided", "review_iteration_candidate", "review_iteration_recaptured",
        "review_iteration_decided",
    ]
    assert records[4]["by"] == "agent:tester"


@pytest.mark.parametrize("change", [{"hand": 2}, {"bind": 2}])
def test_incompatible_bind_cannot_pass_even_with_same_claimed_fingerprint(connected, change):
    product, _companion, _app, act, agent, _stream = connected
    file = product / "rig.glb"
    file.write_bytes(glb(b"mesh"))
    _raw, frame = picture("white")
    inspected = act("inspect_iteration_source", item_key="product:rig.glb")
    original = act("freeze_iteration", tool_id="rig-bench", item_key="product:rig.glb",
                   snapshot=pose(), picture=frame, expected_sha256=inspected["sha256"])["iteration"]
    act("verdict_iteration", **context(original), verdict="rework")
    file.write_bytes(glb(b"mesh", **change))
    published = agent("publish_candidate", **context(original), item_key="product:rig.glb",
                      rig_fingerprint=pose()["rig"]["fingerprint"])
    assert published["compatibility"]["status"] == "incompatible"
    current = {"iteration_id": published["id"], "expected_head": published["head"]}
    act("refreeze_iteration", status=422, **current, expected_sha256=published["sha256"],
        rig_fingerprint=pose()["rig"]["fingerprint"], picture=frame)
    act("verdict_iteration", status=422, **current, verdict="like")
    act("verdict_iteration", **current, verdict="rework")


def test_picture_uses_same_history_and_conflicting_publications_are_serialized(connected):
    product, _companion, app, act, agent, stream = connected
    original_bytes, original_picture = picture("blue")
    (product / "still.jpg").write_bytes(original_bytes)
    (product / "red.jpg").write_bytes(picture("red")[0])
    (product / "green.jpg").write_bytes(picture("green")[0])
    snapshot = {"schema": "image/1", "frame": {"crop": [0, 0, 1, 1]}}
    first = act("freeze_iteration", tool_id="images", item_key="product:still.jpg",
                snapshot=snapshot)["iteration"]
    remark = {"where": "picture", "text": "Уточнить цвет",
              "spot": {"on": "picture", "shape": "point", "line": [[0.2, 0.3]]}}
    act("mark_iteration", **context(first), remark=remark, picture=original_picture)
    act("verdict_iteration", **context(first), verdict="rework")

    def publish(key):
        try:
            return agent("publish_candidate", **context(first), item_key=key)
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, ["product:red.jpg", "product:green.jpg"]))
    accepted, = [r for r in results if isinstance(r, dict)]
    conflict, = [r for r in results if isinstance(r, str)]
    assert "другая ревизия" in conflict
    assert accepted["compatibility"]["status"] == "compatible"
    listing = agent("iteration_history", tool_id="images")
    assert [s["head"] for s in listing["iterations"]] == [accepted["head"]]
    history = act("iteration_history", iteration_id=first["id"])["iteration"]
    older, current = history["revisions"]
    old_remark = older["remarks"][0]
    act("mark_iteration", status=409, **context(history), remark={**remark, "id": old_remark["id"]},
        picture=picture("red")[1])
    assert stream(old_remark["spot"]["file"]) == original_bytes
    kept = next((product.parent / "state" / "workbench" / "review_shots").glob(f"*/{old_remark['shot']}"))
    assert kept.read_bytes() == original_bytes
    assert stream(older["remarks"][0]["spot"]["file"]) == original_bytes
    assert current["snapshot"] == snapshot
    act("verdict_iteration", **context(history), verdict="like")
    anon = TestClient(app)
    assert anon.post(ACTION, json={"action": "iteration_history", "payload": {}}).status_code in (401, 403)


def test_image_size_change_requires_a_new_mapping(connected):
    product, _companion, _app, act, agent, _stream = connected
    (product / "still.jpg").write_bytes(picture("blue")[0])
    Image.new("RGB", (10, 20), "red").save(product / "portrait.jpg")
    iteration = act("freeze_iteration", tool_id="images", item_key="product:still.jpg",
                    snapshot={"schema": "image/1"})["iteration"]
    act("verdict_iteration", **context(iteration), verdict="rework")
    published = agent("publish_candidate", **context(iteration), item_key="product:portrait.jpg")
    assert published["compatibility"]["status"] == "incompatible"
    act("verdict_iteration", status=422, **context(published), verdict="like")


def test_optional_task_link_records_the_revision_without_claiming_or_closing_a_task(connected):
    product, companion, _app, act, agent, _stream = connected
    (product / "still.jpg").write_bytes(picture("blue")[0])
    task = "new-12345678"
    changes._record(companion, "owner", "create", task, "Проверить кадр")
    data = dict(tool_id="images", item_key="product:still.jpg", snapshot={"schema": "image/1"})
    act("freeze_iteration", status=422, task_id="other-project", **data)
    first = act("freeze_iteration", task_id=task, **data)["iteration"]
    act("verdict_iteration", **context(first), verdict="rework", comment="Уточнить оттенок")
    assert agent("iteration_history", tool_id="images")["iterations"][0]["task_id"] == task
    assert act("iteration_history", tool_id="images", offset=1)["iterations"] == []
    compact = agent("iteration_history", tool_id="images", offset=1)
    assert not compact.get("iterations") and compact["truncated"] is False
    journal = changes.read_events(companion)
    assert [e["kind"] for e in journal if e.get("target") == task] == ["create"]
    events = [e for e in journal if e.get("task_id") == task]
    assert [e["kind"] for e in events] == ["review_iteration_frozen", "review_iteration_decided"]
    assert events[-1]["revision_id"] == first["head"]


def test_reject_unknown_and_noncanonical_sources(connected):
    product, _companion, _app, act, _agent, _stream = connected
    (product / "still.jpg").write_bytes(picture("blue")[0])
    for key in ["unknown:still.jpg", "product:../still.jpg", "product:./still.jpg", "product:/still.jpg"]:
        act("inspect_iteration_source", status=422, item_key=key)


def test_reject_verdict_for_changed_archived_bytes(connected):
    product, companion, _app, act, _agent, _stream = connected
    (product / "still.jpg").write_bytes(picture("blue")[0])
    iteration = act("freeze_iteration", tool_id="images", item_key="product:still.jpg",
                    snapshot={"schema": "image/1"})["iteration"]
    _, rel = iteration["revisions"][0]["artifact_key"].split(":", 1)
    (companion / rel).write_bytes(picture("red")[0])
    act("verdict_iteration", status=409, **context(iteration), verdict="like")


def test_owner_can_close_and_reopen_current_remark_without_rewriting_evidence(connected):
    product, companion, _app, act, agent, stream = connected
    (product / "still.jpg").write_bytes(picture("blue")[0])
    (product / "candidate.jpg").write_bytes(picture("red")[0])
    iteration = act("freeze_iteration", tool_id="images", item_key="product:still.jpg",
                    snapshot={"schema": "image/1"})["iteration"]
    jpeg, frame = picture("green")
    marked = act("mark_iteration", **context(iteration), picture=frame,
                 remark={"where": "picture", "text": "Исправить тон", "spot": {
                     "on": "picture", "shape": "point", "line": [[0.4, 0.6]],
                 }})["iteration"]["revisions"][0]["remarks"][0]
    request = {**context(iteration), "remark_id": marked["id"]}
    generation = marked["drawing_revision"]
    act("mark_iteration", status=422, **request, closed=True)
    act("mark_iteration", status=422, **context(iteration), closed=True, expected_remark_revision=generation)
    with pytest.raises(ValueError, match="нет действия"):
        agent("mark_iteration", **request, closed=True, expected_remark_revision=generation)

    def set_status(closed, seen, status=200):
        return act("mark_iteration", status=status, **request, closed=closed, expected_remark_revision=seen)

    assert set_status(False, generation)["iteration"]["revisions"][0]["remarks"][0] == marked
    closed = set_status(True, generation)["iteration"]["revisions"][0]["remarks"][0]
    assert closed["done"] is True
    assert closed["drawing_revision"] == generation + 1
    assert closed["closure_history"][0]["closed"] is True
    set_status(False, generation, status=409)
    opened = set_status(False, closed["drawing_revision"])["iteration"]["revisions"][0]["remarks"][0]
    assert opened["done"] is False
    assert [step["closed"] for step in opened["closure_history"]] == [True, False]
    assert [step["drawing_revision"] for step in opened["closure_history"]] == [generation + 1, generation + 2]
    for field in ("text", "shot", "created_at", "spot"):
        assert opened[field] == marked[field]
    assert stream(opened["spot"]["file"]) == jpeg
    old_shot = next((product.parent / "state" / "workbench" / "review_shots").glob(f"*/{opened['shot']}"))
    assert old_shot.read_bytes() == jpeg
    changes_ = [e for e in changes.read_events(companion) if e["kind"] == "review_iteration_remark_status"]
    assert [(e["by"], e["closed"]) for e in changes_] == [("owner", True), ("owner", False)]

    edited = act("mark_iteration", **context(iteration),
                 remark={**opened, "text": "Исправить яркость"}, expected_remark_revision=opened["drawing_revision"]
                 )["iteration"]["revisions"][0]["remarks"][0]
    assert edited["closure_history"] == opened["closure_history"]
    act("verdict_iteration", **context(iteration), verdict="rework")
    set_status(True, edited["drawing_revision"], status=409)
    candidate = agent("publish_candidate", **context(iteration), item_key="product:candidate.jpg")
    set_status(True, edited["drawing_revision"], status=409)
    act("mark_iteration", status=409, iteration_id=iteration["id"], expected_head=candidate["head"],
        remark_id=opened["id"], closed=True, expected_remark_revision=edited["drawing_revision"])
    history = act("iteration_history", iteration_id=iteration["id"])["iteration"]
    assert history["revisions"][0]["remarks"][0] == edited


def test_agent_can_reassemble_a_large_snapshot_without_file_access(connected):
    product, _companion, _app, act, agent, _stream = connected
    (product / "still.jpg").write_bytes(picture("blue")[0])
    (product / "new.jpg").write_bytes(picture("red")[0])
    snapshot = {"schema": "images/1", "caption": 'поза 🐾\n' * 13_068}
    original = act("freeze_iteration", tool_id="images", item_key="product:still.jpg",
                   snapshot=snapshot)["iteration"]
    found = agent("iteration_history", iteration_id=original["id"])["iteration"]
    assert "snapshot" not in found["current"]
    payload = {"iteration_id": original["id"], "revision_id": original["head"],
               "snapshot_sha256": found["snapshot_sha256"], "snapshot_offset": 0}
    first = agent("iteration_history", **payload)["snapshot_page"]
    assert first["offset"] == 0 and not first["complete"]
    assert first["total_bytes"] > 32_000
    assert first["revision_sha256"] == original["revisions"][0]["sha256"]
    act("verdict_iteration", **context(original), verdict="rework")
    new = agent("publish_candidate", **context(original), item_key="product:new.jpg")
    assert new["head"] != first["revision_id"]
    data = bytearray(base64.b64decode(first["base64"], validate=True))
    while not first["complete"]:
        first = agent("iteration_history", **{**payload, "snapshot_offset": first["next_offset"]})["snapshot_page"]
        assert first["revision_id"] == payload["revision_id"]
        assert first["snapshot_sha256"] == payload["snapshot_sha256"]
        assert first["offset"] == len(data)
        data.extend(base64.b64decode(first["base64"], validate=True))
    assert len(data) == first["total_bytes"]
    assert hashlib.sha256(data).hexdigest() == payload["snapshot_sha256"]
    assert json.loads(data) == snapshot
    with pytest.raises(ValueError, match="SHA исходного снимка"):
        agent("iteration_history", **{**payload, "snapshot_sha256": "f" * 64})
    with pytest.raises(ValueError, match="нет полей"):
        agent("iteration_history", **payload, path="another.json")
    with pytest.raises(FileNotFoundError, match="Ревизия"):
        agent("iteration_history", **{**payload, "revision_id": "f" * 32})


@pytest.mark.parametrize("factor,status", [(0.8, "unverified"), (0.25, "incompatible")])
def test_candidate_records_validated_sidecar_from_original_model(connected, factor, status):
    product, _companion, _app, act, agent, _stream = connected
    (product / "original.glb").write_bytes(glb(b"original"))
    (product / "candidate.glb").write_bytes(glb(b"candidate"))
    law = {"bone": "Hand", "src": "Root", "share": 0.8}
    # These are the parsed rules of the baseline actually used in the frozen viewport.
    snapshot = pose()
    snapshot["rig"]["rules"] = {"bones": {
        "segments": [], "twist": [], "inputs": [], "helpers": [], "toes": [], "follow": [law],
    }}
    (product / "rig_laws_candidate.json").write_text(json.dumps({"follow": [{**law, "share": factor}]}))
    _raw, frame = picture("white")
    inspected = act("inspect_iteration_source", item_key="product:original.glb")
    original = act("freeze_iteration", tool_id="rig-bench", item_key="product:original.glb",
                   snapshot=snapshot, picture=frame, expected_sha256=inspected["sha256"])["iteration"]
    act("verdict_iteration", **context(original), verdict="rework")
    submitted = agent("publish_candidate", **context(original), item_key="product:candidate.glb")
    assert submitted["compatibility"]["status"] == status
    (product / "rig_laws_candidate.json").write_text("{}")
    kept = act("iteration_history", iteration_id=original["id"])["iteration"]["revisions"][-1]
    assert kept["rig_rules"]["bones"]["follow"] == [{**law, "share": factor}]
