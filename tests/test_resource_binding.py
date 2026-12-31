"""Resource links stay attached to one project's thing, package role and exact asset revision."""
import json
import time

import pytest
from pydantic import BaseModel

from buildbible.onboarding import conveyor, jobs, packages, pipelines, resource_binding, resources
from test_conveyor import game  # noqa: F401


class Empty(BaseModel):
    pass


def _rig(inputs, params, out):
    path = out / "rig.glb"
    path.write_bytes(b"glTF test payload")
    return {"rig": path}


def _multi(inputs, params, out):
    rig = out / "rig.glb"
    note = out / "note.txt"
    rig.write_bytes(b"glTF test payload")
    note.write_text("note", encoding="utf-8")
    return {"rig": rig, "note": note}


def _wrong_kind(inputs, params, out):
    path = out / "wrong.txt"
    path.write_text("still keep this output", encoding="utf-8")
    return {"wrong": path}


@pytest.fixture
def resource_project(game):  # noqa: F811
    companion, _ = game
    product = jobs.product_of(companion)
    (product / "models").mkdir(exist_ok=True)
    (product / "models" / "rig.glb").write_bytes(b"source rig")
    thing = conveyor.add_thing(companion, "owner", "character", "Test character")["target"]
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("resource-binding-test", "Rig result", [], Empty, _rig,
                                 outputs=["rig"], derives=True, roles={"rig": "rig"}))
    yield companion, thing
    jobs.OPERATIONS.clear()
    jobs.OPERATIONS.update(old)


def _binding(thing, **extra):
    return {"type": "resource", "thing": thing, "role": "rig", **extra}


def _accepted_pack(companion, thing, mark):
    from test_packages import _glb

    product = jobs.product_of(companion)
    filename = f"rig-{mark}.glb"
    source = product / "models" / filename
    _glb(source, mark=mark)
    packages.save(companion, "owner", thing, "rig", [{"from": f"product:models/{filename}", "role": "rig", "replace": True}],
                  origin="own", accept=True)
    current = packages.view(companion, thing)
    version = next(row for row in current["versions"] if row["version"] == current["current"])
    file = next(item for item in version["files"] if item["role"] == "rig")
    return file["ref"]


def test_resource_binding_pins_role_base_and_current_asset(resource_project):
    companion, thing = resource_project
    resource_id = conveyor.thing(companion, thing)["resource_id"]
    binding = resource_binding.validate_binding(companion, _binding(thing))
    assert binding == {"type": "resource", "thing": thing, "resource_id": resource_id, "role": "rig", "base": 0}

    job = jobs.start_job(companion, "owner", "resource-binding-test", {}, {}, binding={**binding, "output": "rig"})
    kept = jobs.keep_output(companion, "owner", job["id"], "rig", "resource-rig")
    origin = jobs.revision_meta(companion, "resource-rig", kept["sha"])["origin"]
    assert origin["binding"] == {**binding, "output": "rig"}
    assert origin["resource_id"] == resource_id
    assert resource_binding.candidates(companion) == [{
        "thing": thing, "resource_id": resource_id, "role": "rig", "sha": kept["sha"],
        "path": f"companion:{kept['file']}", "file": "rig.glb", "asset": "resource-rig",
        "base": 0, "kind": "model", "job": job["id"], "output": "rig",
    }]


def test_resource_binding_checks_real_role_file_kind_and_thing(resource_project):
    companion, thing = resource_project
    with pytest.raises(ValueError, match="не подходит роли"):
        jobs.import_asset(companion, "owner", "bad-resource", "product", "models/rig.glb",
                          binding=_binding(thing, role="sound"))
    with pytest.raises(ValueError, match="Нет роли ресурса"):
        resource_binding.validate_binding(companion, _binding(thing, role="missing"))
    with pytest.raises(ValueError):
        resource_binding.validate_binding(companion, _binding("t-deadbeef"))


def test_stable_resource_id_is_resolved_once_and_mismatch_is_rejected(resource_project):
    companion, thing = resource_project
    resource_id = conveyor.thing(companion, thing)["resource_id"]
    binding = resource_binding.validate_binding(companion, _binding(resource_id))
    assert binding["thing"] == thing and binding["resource_id"] == resource_id
    other = conveyor.add_thing(companion, "owner", "character", "Other character")["target"]
    with pytest.raises(ValueError, match="разные ресурсы"):
        resource_binding.validate_binding(companion, {**_binding(thing), "resource_id": conveyor.thing(companion, other)["resource_id"]})
    with pytest.raises(ValueError, match="разные ресурсы"):
        resource_binding.validate_binding(companion, _binding(other),
                                          resolved_target=(thing, resource_id))


def test_r_target_survives_job_manifest_and_kept_origin(resource_project):
    companion, thing = resource_project
    resource_id = conveyor.thing(companion, thing)["resource_id"]
    job = jobs.start_job(companion, "owner", "resource-binding-test", {}, {},
                         origin={"thing": resource_id}, binding={**_binding(resource_id), "output": "rig"},
                         key="stable-resource-request")
    assert job["origin"]["thing"] == thing
    assert job["origin"]["resource_id"] == resource_id
    assert job["binding"]["resource_id"] == resource_id
    retry = jobs.start_job(companion, "owner", "resource-binding-test", {}, {},
                           origin={"thing": thing}, binding={**_binding(thing), "output": "rig"},
                           key="stable-resource-request")
    assert retry["id"] == job["id"]
    kept = jobs.keep_output(companion, "owner", job["id"], "rig", "resource-id-output")
    origin = jobs.revision_meta(companion, "resource-id-output", kept["sha"])["origin"]
    assert origin["resource_id"] == resource_id
    assert origin["binding"]["resource_id"] == resource_id


@pytest.mark.parametrize("auto", [False, True])
def test_candidate_read_follows_stable_id_after_dossier_card_is_taken(resource_project, auto):
    from buildbible.onboarding import cards, conveyor_sources as cs, dossier_resources as dr
    companion, _ = resource_project
    product = jobs.product_of(companion)
    for name in ("alpha", "other"):
        (product / "models" / (name + ".json")).write_text(json.dumps({"name": name}), encoding="utf-8")
    cs.save(companion, {"schema": cs.SCHEMA, "sources": [
        {"id": "actors", "kind": "character", "files": "models/*.json", "cards_only": True,
         "name": "{name}", "card": {"key": "actor:{stem}"}}]}, "agent:tester")
    alpha = cards.card(companion, "actor:alpha")
    card, rid = alpha["resource"], alpha["resource_id"]
    assert card.startswith("d-")
    job = jobs.start_job(companion, "owner", "resource-binding-test", {}, {},
                         origin={"thing": rid} if auto else None,
                         binding=None if auto else _binding(rid, output="rig"))
    if auto:
        assert job["origin"] == {"thing": card, "resource_id": rid}
        assert job["resource_bindings"]["rig"]["resource_id"] == rid
    kept = jobs.keep_output(companion, "owner", job["id"], "rig", "taken-dossier-output")
    meta_path = companion / "assets" / "taken-dossier-output" / "revs" / kept["sha"] / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["origin"]["binding"]["thing"] == card and meta["origin"]["resource_id"] == rid
    assert resource_binding.candidates(companion)[0]["resource_id"] == rid
    assert dr.detail(companion, rid)["derived"][0]["asset"] == "taken-dossier-output"
    tid = cards.take(companion, "owner", rid)
    with pytest.raises(ValueError, match="разные ресурсы"):
        resource_binding.validate_binding(companion, meta["origin"]["binding"])
    candidate, = resource_binding.candidates(companion)
    assert (candidate["thing"], candidate["resource_id"]) == (tid, rid)
    assert dr.detail(companion, rid)["candidates"][0]["asset"] == "taken-dossier-output"
    meta["origin"]["binding"]["thing"] = cards.card(companion, "actor:other")["resource"]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    assert resource_binding.candidates(companion) == []


def test_stale_resource_base_keeps_preview_and_rejects_rebinding(resource_project, monkeypatch):
    companion, thing = resource_project
    job = jobs.start_job(companion, "owner", "resource-binding-test", {}, {},
                         binding={**_binding(thing), "output": "rig"})
    original = conveyor.thing
    monkeypatch.setattr(conveyor, "thing", lambda root, ident: {**original(root, ident),
                                                                  "package": {"version": 1}})
    with pytest.raises(jobs.Conflict, match="Пакет вещи изменился"):
        jobs.keep_output(companion, "owner", job["id"], "rig", "stale-resource")
    assert jobs.job_state(companion, job["id"])["status"] == "preview"
    assert not jobs.asset_exists(companion, "stale-resource")


def test_successful_keep_retry_stays_idempotent_after_package_advance(resource_project, monkeypatch):
    companion, thing = resource_project
    job = jobs.start_job(companion, "owner", "resource-binding-test", {}, {},
                         binding={**_binding(thing), "output": "rig"})
    first = jobs.keep_output(companion, "owner", job["id"], "rig", "stable-resource")
    original = conveyor.thing
    monkeypatch.setattr(conveyor, "thing", lambda root, ident: {**original(root, ident),
                                                                  "package": {"version": 1}})
    again = jobs.keep_output(companion, "owner", job["id"], "rig", "stable-resource")
    assert again["sha"] == first["sha"]


def test_import_binding_retry_is_idempotent_and_candidates_use_only_current_revision(resource_project):
    companion, thing = resource_project
    first = jobs.import_asset(companion, "owner", "imported-rig", "product", "models/rig.glb",
                              binding=_binding(thing))
    again = jobs.import_asset(companion, "owner", "imported-rig", "product", "models/rig.glb",
                              binding=_binding(thing))
    assert first["sha"] == again["sha"]
    assert resource_binding.candidates(companion)[0]["asset"] == "imported-rig"

    meta_path = companion / "assets" / "imported-rig" / "revs" / first["sha"] / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["origin"]["binding"]["thing"] = "t-deadbeef"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    assert resource_binding.candidates(companion) == []


def test_non_resource_binding_still_uses_movement_validator(monkeypatch, resource_project):
    from buildbible.extensions.workbench import movement_binding

    seen = []
    monkeypatch.setattr(movement_binding, "validate_binding",
                        lambda root, binding, *, output=None: (seen.append(binding) or binding))
    binding = {"code": "walk", "stage": 1, "role": "evidence"}
    assert jobs._validated_binding(resource_project[0], binding) is binding
    assert seen == [binding]


def test_pipeline_sends_resource_binding_only_to_its_selected_step(resource_project, monkeypatch):
    companion, thing = resource_project
    observed = []
    monkeypatch.setattr(jobs, "start_job", lambda *args, **kwargs:
                        (observed.append(kwargs.get("binding")) or {"id": "j-resource-test"}))
    data = {"id": "p-resource", "params": {}, "inputs": {},
            "binding": {**_binding(thing, base=0), "step": "rig"},
            "definition": {"steps": [
                {"id": "model", "operation": "fake", "inputs": {}, "params": {}, "edit": []},
                {"id": "rig", "operation": "fake", "inputs": {}, "params": {}, "edit": []}]},
            "steps": [{"id": "model", "takes": []}, {"id": "rig", "takes": []}]}
    monkeypatch.setattr(jobs, "find_operation", lambda *args, **kwargs:
                        jobs.Operation("fake", "Fake", [], Empty, _rig))
    pipelines._start_take(companion, data, 0, "owner", None)
    pipelines._start_take(companion, data, 1, "owner", None)
    assert observed == [None, data["binding"]]


@pytest.mark.parametrize("taken", [True, False])
def test_unassigned_output_of_mixed_job_keeps_card_but_not_candidate_role(resource_project, taken):
    from buildbible.onboarding import cards, conveyor_sources as cs, dossier_resources as dr
    companion, tid = resource_project
    if not taken:
        (jobs.product_of(companion) / "models" / "hero.json").write_text('{"name":"Hero"}', encoding="utf-8")
        cs.save(companion, {"schema": cs.SCHEMA, "sources": [
            {"id":"art","kind":"character","files":"models/*.json","cards_only":True,"name":"{name}"}]}, "agent:test")
        tid = cards.card(companion, "models/hero.json")["resource"]
    rid = cards.card(companion, tid)["resource_id"]
    jobs.register(jobs.Operation("mixed-card-output", "Model and note", [], Empty, _multi,
                                 outputs=["rig", "note"], derives=True, roles={"rig": "rig"}))
    job = jobs.start_job(companion, "owner", "mixed-card-output", {}, {}, origin={"thing": rid})
    assert set(job["resource_bindings"]) == {"rig"}
    kept = jobs.keep_output(companion, "owner", job["id"], "note", "model-note")
    origin = jobs.revision_meta(companion, "model-note", kept["sha"])["origin"]
    assert origin["resource_id"] == rid and "binding" not in origin
    detail = dr.detail(companion, rid)
    assert not detail["candidates"] and detail["derived"][0]["asset"] == "model-note"


def test_card_origin_auto_binds_each_declared_output_role_separately(resource_project):
    companion, thing = resource_project
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("auto-resource-test", "Multi result", [], Empty, _multi,
                                 outputs=["rig", "note"], derives=True,
                                 roles={"rig": "rig", "note": "physics"}))
    try:
        job = jobs.start_job(companion, "owner", "auto-resource-test", {}, {}, origin={"thing": thing})
        assert job["resource_bindings"] == {
            "rig": {"type": "resource", "thing": thing, "resource_id": conveyor.thing(companion, thing)["resource_id"],
                    "role": "rig", "base": 0, "output": "rig"},
            "note": {"type": "resource", "thing": thing, "resource_id": conveyor.thing(companion, thing)["resource_id"],
                     "role": "physics", "base": 0, "output": "note"},
        }
        rig = jobs.keep_output(companion, "owner", job["id"], "rig", "auto-rig")
        note = jobs.keep_output(companion, "owner", job["id"], "note", "auto-note")
        assert jobs.revision_meta(companion, "auto-rig", rig["sha"])["origin"]["binding"]["role"] == "rig"
        assert jobs.revision_meta(companion, "auto-note", note["sha"])["origin"]["binding"]["role"] == "physics"
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old)


def test_current_exact_package_inputs_infer_one_resource_target(resource_project):
    companion, thing = resource_project
    ref = _accepted_pack(companion, thing, "accepted")
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("package-input-bind-test", "Rig result", ["model"], Empty, _rig,
                                 outputs=["rig"], derives=True, roles={"rig": "rig"}))
    try:
        job = jobs.start_job(companion, "owner", "package-input-bind-test", {"model": ref}, {}, key="stable-pack-request")
        expected = {"type": "resource", "thing": thing, "resource_id": conveyor.thing(companion, thing)["resource_id"],
                    "role": "rig", "base": 1, "output": "rig"}
        assert job["resource_bindings"] == {"rig": expected}
        assert job.get("origin") is None
        kept = jobs.keep_output(companion, "owner", job["id"], "rig", "package-input-result")
        assert jobs.revision_meta(companion, "package-input-result", kept["sha"])["origin"]["binding"] == expected
        assert resource_binding.candidates(companion)[0]["thing"] == thing
        _accepted_pack(companion, thing, "replacement")
        retry = jobs.start_job(companion, "owner", "package-input-bind-test", {"model": ref}, {}, key="stable-pack-request")
        assert retry["id"] == job["id"]
        assert retry["resource_bindings"] == job["resource_bindings"]
        stale = jobs.start_job(companion, "owner", "package-input-bind-test", {"model": ref}, {}, key="new-stale-request")
        assert "resource_bindings" not in stale and "origin" not in stale
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old)


def test_package_input_inference_refuses_different_things_and_mixed_versions(resource_project):
    companion, thing = resource_project
    first = _accepted_pack(companion, thing, "first")
    other_thing = conveyor.add_thing(companion, "owner", "character", "Other character")["target"]
    other = _accepted_pack(companion, other_thing, "other")
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("package-input-ambiguity-test", "Rig result", ["left", "right"], Empty, _rig,
                                 outputs=["rig"], derives=True, roles={"rig": "rig"}))
    try:
        different = jobs.start_job(companion, "owner", "package-input-ambiguity-test",
                                   {"left": first, "right": other}, {})
        assert "resource_bindings" not in different
        loose = jobs.import_asset(companion, "owner", "loose-source", "product", "models/rig.glb")
        mixed_origins = jobs.start_job(companion, "owner", "package-input-ambiguity-test",
                                       {"left": first, "right": f"loose-source@{loose['sha']}"}, {})
        assert "resource_bindings" not in mixed_origins
        latest = _accepted_pack(companion, thing, "second")
        mixed = jobs.start_job(companion, "owner", "package-input-ambiguity-test",
                               {"left": first, "right": latest}, {})
        assert "resource_bindings" not in mixed
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old)


def test_package_input_inference_refuses_unaccepted_version(resource_project):
    companion, thing = resource_project
    accepted = _accepted_pack(companion, thing, "accepted")
    from test_packages import _glb
    source = jobs.product_of(companion) / "models" / "rig-pending.glb"
    _glb(source, mark="pending")
    packages.save(companion, "owner", thing, "rig", [{"from": "product:models/rig-pending.glb", "role": "rig", "replace": True}],
                  origin="own", accept=False)
    view = packages.view(companion, thing)
    pending = next(row for row in view["versions"] if row["state"] == "cur")
    pending_ref = pending["files"][0]["ref"]
    assert accepted != pending_ref
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("package-input-pending-test", "Rig result", ["model"], Empty, _rig,
                                 outputs=["rig"], derives=True, roles={"rig": "rig"}))
    try:
        job = jobs.start_job(companion, "owner", "package-input-pending-test", {"model": pending_ref}, {})
        assert "resource_bindings" not in job
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old)


def test_pipeline_thing_is_project_scoped_and_reaches_each_step_job(resource_project, monkeypatch):
    companion, thing = resource_project
    old_operations, old_pipelines = dict(jobs.OPERATIONS), dict(pipelines.PIPELINES)
    jobs.register(jobs.Operation("pipeline-resource-test", "Rig result", [], Empty, _rig,
                                 outputs=["rig"], derives=True, roles={"rig": "rig"}))
    pipeline = {"id": "resource-flow", "title": "Resource flow", "about": "test", "inputs": {},
                "params": {}, "steps": [
                    {"id": "first", "title": "First", "operation": "pipeline-resource-test",
                     "inputs": {}, "params": {}, "edit": [], "gate": False},
                    {"id": "second", "title": "Second", "operation": "pipeline-resource-test",
                     "inputs": {}, "params": {}, "edit": [], "gate": False},
                ]}
    pipelines.PIPELINES["resource-flow"] = pipeline
    try:
        with pytest.raises(ValueError):
            pipelines.start_run(companion, "owner", "resource-flow", {}, {}, thing="t-deadbeef")
        resource_id = conveyor.thing(companion, thing)["resource_id"]
        run = pipelines.start_run(companion, "owner", "resource-flow", {}, {}, thing=resource_id)
        end = time.monotonic() + 30
        while (state := pipelines.run_state(companion, run["id"]))["status"] == "running" and time.monotonic() < end:
            time.sleep(0.05)    # the steps are made in the background
        assert state["status"] == "done"
        assert state["thing"] == thing and state["resource_id"] == resource_id
        for step in state["steps"]:
            job_id = step["takes"][0]["job"]
            job_state = jobs.job_state(companion, job_id)
            assert job_state["origin"]["thing"] == thing
            assert job_state["origin"]["resource_id"] == resource_id
            assert job_state["resource_bindings"]["rig"]["thing"] == thing
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old_operations)
        pipelines.PIPELINES.clear()
        pipelines.PIPELINES.update(old_pipelines)


def test_auto_stale_pipeline_output_is_kept_as_outdated_candidate(resource_project, monkeypatch):
    companion, thing = resource_project
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("stale-auto-test", "Rig result", [], Empty, _rig,
                                 outputs=["rig"], derives=True, roles={"rig": "rig"}))
    try:
        job = jobs.start_job(companion, "owner", "stale-auto-test", {}, {}, origin={"thing": thing}, key="trial")
        original = conveyor.thing
        monkeypatch.setattr(conveyor, "thing", lambda root, ident: {**original(root, ident),
                                                                      "package": {"version": 1}})
        retry = jobs.start_job(companion, "owner", "stale-auto-test", {}, {}, origin={"thing": thing}, key="trial")
        assert retry["id"] == job["id"]
        kept = jobs.keep_output(companion, "owner", job["id"], "rig", "stale-auto-rig")
        origin = jobs.revision_meta(companion, "stale-auto-rig", kept["sha"])["origin"]
        assert origin["binding"]["base"] == 0
        assert resource_binding.candidates(companion)[0]["base"] == 0
        monkeypatch.setattr(conveyor, "thing", original)
        assert list(resources.submissions(companion, {thing: 1}, [], things=conveyor.state(
            companion, milestone=False).get("things", [])))[0]["state"] == "outdated"
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old)


def test_auto_binding_with_wrong_output_kind_falls_back_to_unbound_keep(resource_project):
    companion, thing = resource_project
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("wrong-kind-test", "Text result", [], Empty, _wrong_kind,
                                 outputs=["wrong"], derives=True, roles={"wrong": "rig"}))
    try:
        job = jobs.start_job(companion, "owner", "wrong-kind-test", {}, {}, origin={"thing": thing})
        kept = jobs.keep_output(companion, "owner", job["id"], "wrong", "plain-output")
        assert jobs.revision_meta(companion, "plain-output", kept["sha"])["origin"] == {
            "job": job["id"], "output": "wrong", "resource_binding_warning": kept["resource_warning"]}
        assert kept["resource_warning"] == {
            "type": "resource_role_mismatch", "thing": thing,
            "resource_id": conveyor.thing(companion, thing)["resource_id"], "role": "rig", "base": 0,
            "message": "Файл wrong.txt не подходит роли ресурса rig"}
        again = jobs.keep_output(companion, "owner", job["id"], "wrong", "plain-output")
        assert again["resource_warning"] == kept["resource_warning"]
        import asyncio
        from buildbible.onboarding.mcp_server import build_server
        server = build_server(companion, "tester")
        result = asyncio.run(server.call_tool("keep_output", {
            "job_id": job["id"], "output": "wrong", "asset": "plain-output"}))
        content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
        assert kept["resource_warning"]["message"] in "".join(c.text for c in content)
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old)


def test_props_do_not_capture_clip_outputs_and_keep_the_actual_input_version(resource_project):
    from buildbible.onboarding import packages
    from test_packages import _glb

    companion, _ = resource_project
    thing = conveyor.add_thing(companion, "owner", "prop", "Handle")["target"]
    target = jobs.product_of(companion) / "models" / "handle.glb"
    for mark in ("first", "replacement"):
        _glb(target, mark=mark)
        packages.save(companion, "owner", thing, "mesh",
                      [{"role": "mesh", "from": "product:models/handle.glb", "replace": True}],
                      origin="own", accept=True)
    view = packages.view(companion, thing)
    assert view["current"] == 2
    source = next(v for v in view["versions"] if v["version"] == 1)["files"][0]["ref"]
    jobs.register(jobs.Operation("pinned-source-test", "Test", ["model"], Empty, _rig, ["rig"], derives=True,
                                 roles={"rig": "mesh", "clip": "clip", "other": "sound"}))
    result = jobs.start_job(companion, "owner", "pinned-source-test", {"model": source}, {}, origin={"thing": thing})
    assert result["resource_bindings"] == {"rig": {"type": "resource", "thing": thing,
                                                   "resource_id": conveyor.thing(companion, thing)["resource_id"], "role": "mesh",
                                                   "output": "rig", "base": 1}}
    jobs.keep_output(companion, "owner", result["id"], "rig", "handle-test")
    candidate, = packages.view(companion, thing)["candidates"]
    assert candidate["state"] == "outdated" and candidate["base"] == 1
