"""Dossier source refs are pinned file inputs, not conveyor packages."""
import hashlib
from pathlib import Path

import pytest
from pydantic import BaseModel

from buildbible.onboarding import conveyor, jobs, packages
from test_conveyor import game  # noqa: F401


class Empty(BaseModel):
    pass


def _copy_source(inputs, _params, out):
    target = out / "copy.bin"
    target.write_bytes(inputs["source"].read_bytes())
    return {"copy": target}


@pytest.fixture
def card_job(game, monkeypatch):  # noqa: F811
    from buildbible.onboarding import dossier_resources

    companion, _ = game
    product = jobs.product_of(companion)
    source_path = product / "source.wav"
    source_path.write_bytes(b"project source bytes")
    sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    card = "d-" + "a" * 24
    ref = f"card:{card}/{sha}/0123456789abcdef"
    resource_id = "r-" + "a" * 32
    source = {"card": card, "resource_id": resource_id, "file": source_path.name, "role": "sound", "sha": sha,
              "ref": ref, "path": source_path.name}
    monkeypatch.setattr(dossier_resources, "input_file", lambda _companion, asked: (source_path, source)
                        if asked == ref else (_ for _ in ()).throw(ValueError("bad card ref")))
    old = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("card-source-test", "Card source", ["source"], Empty, _copy_source,
                                 outputs=["copy"], derives=True, input_roles={"source": ("sound",)},
                                 input_formats={"source": ("wav",)}))
    yield companion, ref, source
    jobs.OPERATIONS.clear()
    jobs.OPERATIONS.update(old)


def test_dossier_card_ref_runs_from_hash_checked_copy_and_is_not_a_package(card_job):
    companion, ref, source = card_job
    result = jobs.start_job(companion, "owner", "card-source-test", {"source": ref}, {})
    state = jobs.job_state(companion, result["id"])
    assert state["status"] == "preview"
    assert state["inputs"]["source"] == source
    assert state["source_card"] == {"id": source["card"], "resource_id": source["resource_id"], "roles": {}}
    assert "resource_bindings" not in state
    assert conveyor.state(companion)["things"] == []
    output = Path(companion) / "jobs" / result["id"] / state["outputs"]["copy"]["file"]
    assert output.read_bytes() == b"project source bytes"
    assert packages._Finder(companion).job_line(result["id"]).roots == {source["sha"]: source["path"]}


def test_changed_bytes_during_job_input_copy_fail_closed(card_job, monkeypatch):
    companion, ref, _source = card_job
    ran = []
    old = jobs.OPERATIONS["card-source-test"]
    jobs.OPERATIONS["card-source-test"] = jobs.Operation(
        old.id, old.title, old.inputs, old.params,
        lambda inputs, params, out: (ran.append(True), _copy_source(inputs, params, out))[1],
        outputs=old.outputs, derives=True, input_roles=old.input_roles, input_formats=old.input_formats)
    monkeypatch.setattr(jobs.shutil, "copy2", lambda _src, dst: (Path(dst).write_bytes(b"tampered"), Path(dst))[1])
    result = jobs.start_job(companion, "owner", "card-source-test", {"source": ref}, {})
    assert jobs.job_state(companion, result["id"])["status"] == "failed"
    assert not ran


def test_card_source_is_rejected_by_a_tool_that_does_not_declare_its_role(card_job, monkeypatch):
    from buildbible.onboarding import dossier_resources

    companion, ref, source = card_job
    monkeypatch.setattr(dossier_resources, "input_file", lambda *_: (Path(companion) / "ignored", {**source, "role": "model"}))
    with pytest.raises(ValueError, match="does not accept project role"):
        jobs.start_job(companion, "owner", "card-source-test", {"source": ref}, {})


def test_card_source_lineage_is_retained_when_a_job_output_is_packaged(card_job, monkeypatch):
    from buildbible.onboarding import dossier_resources

    companion, ref, source = card_job
    source_path = jobs.product_of(companion) / source["path"]
    monkeypatch.setattr(dossier_resources, "input_file", lambda _companion, _ref: (source_path, source))
    finder = packages._Finder(companion)
    line = finder._named(ref).line
    assert line.roots == {source["sha"]: source["path"]}
    assert finder.input_line(source, ()).roots == line.roots


def test_sound_and_gif_operations_advertise_supported_card_source_formats():
    from buildbible.extensions.workbench import sound, sound_edit, video_gif

    assert sound_edit.operation().input_formats["sound"] == sound_edit.SOUND_FORMATS
    old_operations, old_tools = dict(jobs.OPERATIONS), dict(jobs.TOOLS)
    old_state = sound._STATE
    try:
        sound.configure(None)
        assert jobs.OPERATIONS[sound.GENERATE].input_roles["sound"] == ("sound",)
        assert jobs.OPERATIONS[sound.GENERATE].input_formats["sound"] == sound_edit.SOUND_FORMATS
        video_gif.configure(None)
        for operation in (video_gif.FRAMES, video_gif.GIF):
            assert jobs.OPERATIONS[operation].input_formats["video"] == video_gif.TAKES
            assert jobs.OPERATIONS[operation].input_roles["video"] == ("video", "preview", "effect")
    finally:
        jobs.OPERATIONS.clear()
        jobs.OPERATIONS.update(old_operations)
        jobs.TOOLS.clear()
        jobs.TOOLS.update(old_tools)
        sound._STATE = old_state
    assert "wav" in sound_edit.SOUND_FORMATS and "mp4" in video_gif.TAKES
