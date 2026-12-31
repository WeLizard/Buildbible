"""Movement bindings stay on one selected job output and its kept revision."""
import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from buildbible.onboarding import jobs, pipelines
from buildbible.onboarding.adopt import adopt_project


class Empty(BaseModel):
    pass


def _run(inputs, params, out):
    one = out / "one.txt"
    two = out / "two.txt"
    one.write_text("one", encoding="utf-8")
    two.write_text("two", encoding="utf-8")
    return {"one": one, "two": two}


@pytest.fixture
def companion(tmp_path, monkeypatch):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "art" / "source.bin").write_bytes(b"source")
    root = tmp_path / "companion"
    adopt_project(product, root, db_path=tmp_path / "bb.db")
    monkeypatch.setattr(jobs, "_validated_binding",
                        lambda _root, binding, *, output=None, resolved_target=None: ({**binding, **({"output": output} if output else {})}
                                                                  if binding is not None else None))
    monkeypatch.setattr(jobs, "_validate_bound_media", lambda _name, _binding: None)
    jobs.register(jobs.Operation("binding-test", "Binding test", [], Empty, _run,
                                 outputs=["one", "two"], derives=True))
    yield root
    jobs.OPERATIONS.pop("binding-test", None)


def _binding(output="one", step=None, stage=1):
    value = {"code": "a01", "stage": stage, "role": "evidence", "output": output}
    if step is not None:
        value["step"] = step
    return value


def test_job_request_replay_includes_binding_and_rejects_unknown_output(companion):
    binding = _binding()
    first = jobs.start_job(companion, "owner", "binding-test", {}, {}, key="same", binding=binding)
    repeat = jobs.start_job(companion, "owner", "binding-test", {}, {}, key="same", binding=binding)
    assert first["id"] == repeat["id"]
    manifest = json.loads((companion / "jobs" / first["id"] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["binding"] == binding
    with pytest.raises(ValueError, match="no output"):
        jobs.start_job(companion, "owner", "binding-test", {}, {}, binding=_binding("missing"))


def test_keep_is_idempotent_and_does_not_copy_binding_to_other_outputs(companion):
    binding = _binding()
    job = jobs.start_job(companion, "owner", "binding-test", {}, {}, binding=binding)
    kept = jobs.keep_output(companion, "owner", job["id"], "one", "bound-one")
    repeated = jobs.keep_output(companion, "owner", job["id"], "one", "bound-one")
    assert repeated["sha"] == kept["sha"]
    origin = jobs.revision_meta(companion, "bound-one", kept["sha"])["origin"]
    assert origin["binding"] == binding
    other = jobs.keep_output(companion, "owner", job["id"], "two", "plain-two")
    other_origin = jobs.revision_meta(companion, "plain-two", other["sha"])["origin"]
    assert "binding" not in other_origin
    with pytest.raises(jobs.Conflict, match="cannot replace"):
        jobs.keep_output(companion, "owner", job["id"], "one", "different", binding=_binding(stage=2))
    with pytest.raises(jobs.Conflict, match="cannot replace"):
        jobs.keep_output(companion, "owner", job["id"], "two", "other-stage", binding=_binding("two", stage=2))
    extra = jobs.keep_output(companion, "owner", job["id"], "two", "same-stage", binding=_binding("two"))
    assert jobs.revision_meta(companion, "same-stage", extra["sha"])["origin"]["binding"] == _binding("two")


def test_import_binding_is_saved_and_identical_retry_is_idempotent(companion):
    binding = {"code": "a01", "stage": 2, "role": "view"}
    first = jobs.import_asset(companion, "owner", "source-copy", "product", "art/source.bin", binding=binding)
    repeated = jobs.import_asset(companion, "owner", "source-copy", "product", "art/source.bin", binding=binding)
    assert repeated["sha"] == first["sha"]
    origin = jobs.revision_meta(companion, "source-copy", first["sha"])["origin"]
    assert origin["binding"] == binding
    assert "output" not in origin["binding"]


def test_pipeline_binding_only_reaches_its_selected_step(companion, monkeypatch):
    observed = []
    monkeypatch.setattr(jobs, "start_job", lambda *a, **kw: (observed.append(kw.get("binding")) or {"id": "j-test"}))
    monkeypatch.setattr(jobs, "find_operation", lambda *a, **kw: jobs.Operation("fake", "Fake", [], Empty, _run))
    data = {"id": "p-test", "params": {}, "inputs": {}, "binding": _binding(step="post"),
            "definition": {"steps": [{"id": "make", "operation": "fake", "inputs": {}, "params": {}, "edit": []},
                                        {"id": "post", "operation": "fake", "inputs": {}, "params": {}, "edit": []}]},
            "steps": [{"id": "make", "takes": []}, {"id": "post", "takes": []}]}
    pipelines._start_take(companion, data, 0, "owner", None)
    pipelines._start_take(companion, data, 1, "owner", None)
    assert observed == [None, data["binding"]]
