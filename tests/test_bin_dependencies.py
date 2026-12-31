import json
from datetime import datetime, timezone

from buildbible.onboarding.bin_dependencies import collect


def put_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_collect_marks_work_evidence_and_asset_job_sha(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    (product / "clip.mp4").write_bytes(b"not read by collector")
    sha = "a" * 64
    put_json(companion / "assets/a/revs" / sha / "meta.json",
             {"sha256": sha, "name": "clip.mp4", "at": "2026-12-01T10:00:00Z", "size": 42,
              "origin": {"import": {"source": "product", "path": "clip.mp4"}}})
    put_json(companion / "jobs/j-123/manifest.json",
             {"id": "j-123", "inputs": {"clip": {"asset": "a", "sha": sha}}})
    events = companion / "events/events.jsonl"
    events.parent.mkdir(parents=True)
    events.write_text(json.dumps({"id": "e1", "kind": "result", "by": "agent:x", "at": "now",
                                  "text": "done", "target": "task-one",
                                  "files": [{"source": "product", "path": "clip.mp4"}]}) + "\n")

    snapshot = collect(companion, {"product": product}, {"product:clip.mp4"})

    assert snapshot.blockers["product:clip.mp4"] == sorted([
        "активная задача task-one", "работа task-one", "зависит задание j-123 (a@aaaaaaaaaaaa)"])
    assert snapshot.errors == []
    assert len(snapshot.generation) == 64
    assert snapshot.imports["product:clip.mp4"] == [{"asset": "a", "sha": sha, "path": "clip.mp4",
                                                       "name": "clip.mp4", "at": "2026-12-01T10:00:00Z",
                                                       "size": 42}]


def test_archived_sha_blocks_a_job_output_consumer_but_bin_receipt_does_not(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    sha = "c" * 64
    put_json(companion / "jobs/j-source/manifest.json", {"id": "j-source", "inputs": {}})
    put_json(companion / "jobs/j-consumer/manifest.json",
             {"id": "j-consumer", "inputs": {"render": {"job": "j-source", "output": "render", "sha": sha}}})
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text(
        json.dumps({"id": "e1", "kind": "file_binned", "by": "owner", "at": "now", "text": "moved",
                    "source": "companion", "path": "jobs/j-source/out/render.mp4"}) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"companion:jobs/j-source/out/render.mp4"},
                       archived={"companion:jobs/j-source/out/render.mp4": {"modified": 1, "sha256": sha}})

    assert snapshot.blockers["companion:jobs/j-source/out/render.mp4"] == [
        "зависит задание j-consumer (выход j-source/render)"]


def test_collect_reports_damaged_metadata_and_changes_generation(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    job = companion / "jobs/j-456/manifest.json"
    put_json(job, {"id": "j-456", "inputs": {"file": {"asset": "missing", "sha": "b" * 64}}})
    key = {"product:old.mp4"}

    before = collect(companion, {"product": product}, key)
    assert before.errors == []
    job.write_text("{broken", encoding="utf-8")
    after = collect(companion, {"product": product}, key)

    assert after.errors and "не читаются зависимости" in after.errors[0]
    assert before.generation != after.generation


def test_collect_rejects_traversal_and_does_not_read_media(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    media = product / "clip.mp4"
    media.write_bytes(b"" * 0)

    try:
        collect(companion, {"product": product}, {"product:../clip.mp4"})
    except ValueError as exc:
        assert "Некорректный путь" in str(exc)
    else:
        raise AssertionError("path traversal accepted")


def test_unscoped_active_claim_is_notice_not_project_blocker(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    event = {"id": "e-take", "kind": "take", "by": "agent:worker", "at": "now",
             "text": "working", "target": "task_one"}
    from buildbible.onboarding.work import work_state
    assert work_state([event])["task_one"]["claim"]["status"] == "active"
    (companion / "events").mkdir(parents=True)
    previous = {**event, "kind": "note", "id": "e-note", "ref": "product:other.mp4"}
    (companion / "events/events.jsonl").write_text(json.dumps(previous) + "\n" + json.dumps(event) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"product:old.mp4"})

    assert snapshot.errors == []
    assert any("Задача task_one" in notice for notice in snapshot.notices)
    assert snapshot.blockers["product:old.mp4"] == []


def test_current_active_claim_blocks_only_its_explicit_file_reference(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    events = [
        {"id": "e-take", "kind": "take", "by": "agent:worker", "at": "now",
         "text": "working", "target": "task_one"},
        {"id": "e-proof", "kind": "evidence", "by": "agent:worker", "at": "now",
         "text": "proof", "target": "task_one", "claim_id": "e-take",
         "files": [{"source": "product", "path": "videos/old.mp4"}]},
    ]
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"product:videos/old.mp4", "product:videos/other.mp4"})

    assert snapshot.errors == []
    assert snapshot.blockers["product:videos/old.mp4"]
    assert snapshot.blockers["product:videos/other.mp4"] == []
    assert snapshot.notices == []


def test_active_stage_binding_protects_only_bound_candidates(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    event = {"id": "e-take", "kind": "take", "by": "agent:worker", "at": "now",
             "text": "working", "target": "task_one", "task_stage": "game:intro"}
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
    selected = {"product:maps/intro.png", "product:maps/unrelated.png"}

    snapshot = collect(companion, {"product": product}, selected,
                       task_bindings={"stage:game:intro": ["product:maps/intro.png"]})

    assert snapshot.errors == []
    assert snapshot.blockers["product:maps/intro.png"]
    assert snapshot.blockers["product:maps/unrelated.png"] == []
    assert snapshot.notices == []


def test_running_stage_agent_uses_its_bound_scope(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    run_id = "r-20261220-123456-abc123"
    put_json(companion / "runs" / run_id / "run.json",
             {"id": run_id, "kind": "stage", "target": "game:intro", "status": "running"})

    snapshot = collect(companion, {"product": product},
                       {"product:maps/intro.png", "product:maps/unrelated.png"},
                       task_bindings={"stage:game:intro": ["product:maps/intro.png"]})

    assert snapshot.errors == []
    assert snapshot.blockers["product:maps/intro.png"]
    assert snapshot.blockers["product:maps/unrelated.png"] == []


def test_creation_events_with_sha_are_not_permanent_consumers(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    sha = "e" * 64
    events = [
        {"id": "e-import", "kind": "asset_imported", "by": "owner", "at": "now", "text": "import",
         "asset": "a", "sha": sha},
        {"id": "e-apply", "kind": "asset_applied", "by": "owner", "at": "now", "text": "apply",
         "asset": "a", "sha": sha},
        {"id": "e-preview", "kind": "job_preview", "by": "agent:worker", "at": "now", "text": "preview",
         "ref": "j-" + "3" * 24, "outputs": {"file": {"file": "out/old.mp4", "sha": sha}}},
    ]
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"product:old.mp4"},
                       archived={"product:old.mp4": {"modified": 1, "sha256": sha}})

    assert snapshot.errors == []
    assert snapshot.blockers["product:old.mp4"] == []


def test_queued_job_without_manifest_blocks_and_reports_write_race(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    event = {"id": "e-job", "kind": "job_started", "by": "agent:worker", "at": "now",
             "text": "start", "ref": "j-" + "1" * 24}
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"product:old.mp4"})

    assert any("манифест пока не записан" in error for error in snapshot.errors)


def test_queued_job_pin_blocks_only_matching_import(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    sha = "d" * 64
    put_json(companion / "assets/a/revs" / sha / "meta.json",
             {"sha256": sha, "name": "old.mp4", "size": 10,
              "origin": {"import": {"source": "product", "path": "videos/old.mp4"}}})
    job = "j-" + "2" * 24
    put_json(companion / "jobs" / job / "manifest.json",
             {"id": job, "inputs": {"video": {"asset": "a", "sha": sha}}})
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text(json.dumps({
        "id": "e-job", "kind": "job_started", "by": "agent:worker", "at": "now",
        "text": "start", "ref": job}) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"product:videos/old.mp4", "product:videos/new.mp4"})

    assert snapshot.errors == []
    assert snapshot.blockers["product:videos/old.mp4"]
    assert snapshot.blockers["product:videos/new.mp4"] == []


def test_live_duty_run_blocks_every_candidate(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    run_id = "r-20261220-123456-abc123"
    put_json(companion / "runs" / run_id / "run.json", {"status": "running"})
    put_json(companion / "duty/inbox.json", {"events": [{"id": "d-123456789abc", "status": "taken",
                                                            "taken_by": f"run:{run_id}",
                                                            "taken_at": datetime.now(timezone.utc).isoformat(),
                                                            "kind": "note"}]})

    snapshot = collect(companion, {"product": product}, {"product:old.mp4"})

    assert any("не имеет подтверждённой области" in error for error in snapshot.errors)


def test_conveyor_submission_files_are_dependencies_for_both_roots(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    file = "packages/t-12345678/v2/model.glb"
    event = {"id": "e-submit", "kind": "step_submitted", "by": "agent:worker", "at": "now",
             "text": "handed in", "target": "t-12345678/model",
             "files": ["VIDEOS\\OLD.MP4", "companion:" + file]}
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product},
                       {"product:videos/old.mp4", "companion:" + file})

    assert snapshot.blockers["product:videos/old.mp4"] == ["работа t-12345678/model"]
    assert snapshot.blockers["companion:" + file] == ["работа t-12345678/model"]


def test_nested_bare_target_and_evidence_refs_are_dependencies(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    events = [
        {"id": "e-target", "kind": "stage_started", "by": "owner", "at": "now", "text": "start",
         "target": "product:docs/guide.md"},
        {"id": "e-proof", "kind": "evidence", "by": "agent:worker", "at": "now", "text": "proof",
         "target": "task-one", "evidence": {"files": ["product:videos/clip.mp4", "other text"]}},
    ]
    (companion / "events").mkdir(parents=True)
    (companion / "events/events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    snapshot = collect(companion, {"product": product}, {"product:docs/guide.md", "product:videos/clip.mp4"})

    assert snapshot.blockers["product:docs/guide.md"] == ["работа product:docs/guide.md"]
    assert snapshot.blockers["product:videos/clip.mp4"] == ["работа task-one"]


def test_incomplete_manifests_and_custom_source_names(tmp_path):
    companion = tmp_path / "c"
    source = tmp_path / "p"
    source.mkdir()
    (companion / "packages/t-12345678/v2").mkdir(parents=True)
    (companion / "assets/design/revs" / ("a" * 64)).mkdir(parents=True)
    put_json(companion / "jobs/j-123/manifest.json", {"inputs": {"draft": {"job": "j-456", "sha": ""}}})
    put_json(companion / "packages/t-12345678/v1/package.json",
             {"files": [{"from": "look-dev.2:test.png", "sha256": "b" * 64}]})
    key = "look-dev.2:test.png"
    snapshot = collect(companion, {"look-dev.2": source}, {key})
    assert snapshot.blockers[key] == ["пакет packages/t-12345678/v1"]
    assert len(snapshot.errors) == 3, snapshot.errors


def test_metadata_index_skips_job_output_payload_json(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    put_json(companion / "jobs/j-123/out/payload.json", {"untrusted": "not a manifest"})
    put_json(companion / "jobs/j-123/manifest.json", {"id": "j-123", "inputs": {}})

    snapshot = collect(companion, {"product": product}, {"product:old.mp4"})

    assert snapshot.errors == []



def test_agent_started_outside_duty_is_also_a_writer(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    run = companion / "runs/r-20261220-123456-abc123/run.json"
    put_json(run, {"status": "running"})
    busy = collect(companion, {"product": product}, {"product:old.mp4"})
    assert any("работает агент" in reason for reason in busy.errors)
    put_json(run, {"status": "resuming"})
    unknown = collect(companion, {"product": product}, {"product:old.mp4"})
    assert any("неизвестный статус запуска" in reason for reason in unknown.errors)
    put_json(run, {"status": "finished"})
    quiet = collect(companion, {"product": product}, {"product:old.mp4"})
    assert not quiet.errors and quiet.generation != busy.generation


def test_task_with_explicit_stage_only_pins_that_stage_and_ignores_iso_timestamp(tmp_path):
    companion = tmp_path / "c"
    product = tmp_path / "p"
    product.mkdir()
    events = companion / "events/events.jsonl"
    events.parent.mkdir(parents=True)
    event = {"id": "e-take", "kind": "take", "target": "separate", "by": "agent:studio",
             "at": "2026-12-01T10:15:00Z", "movement": "C01", "stage_index": 1, "text": "review"}
    events.write_text(json.dumps(event) + "\n", encoding="utf-8")
    a, b = "product:first/a.mp4", "product:second/b.mp4"
    snapshot = collect(companion, {"product": product}, {a, b}, task_bindings={
        "movement:c01": [a, b], "c01": [a, b],
        "movement:c01:stage:0": [a], "movement:c01:stage:1": [b]})
    assert not snapshot.errors and not snapshot.notices
    assert snapshot.blockers[a] == []
    assert snapshot.blockers[b] == ["активная задача separate"]


def test_free_agent_cannot_infer_scope_from_notes_or_an_incidental_sha(tmp_path):
    companion, product = tmp_path / "c", tmp_path / "p"
    product.mkdir()
    run = companion / "runs/r-20261220-123456-abc123/run.json"
    put_json(run, {"kind": "free", "status": "running", "text": "product:a.mp4", "sha": "a" * 64})
    snapshot = collect(companion, {"product": product}, {"product:a.mp4", "product:b.mp4"})
    assert any("работает агент" in error for error in snapshot.errors)
