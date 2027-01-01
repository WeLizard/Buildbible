"""«Посадить модель на эталон» as an operation of the Studio: two files in, one model and what is said of it out."""
import json
import shutil

import pytest

from buildbible.extensions.motion_studio import checks
from buildbible.extensions.workbench import character_rules, rig_seat
from buildbible.onboarding import jobs

FIGURES = checks.SCRIPT.parent / "ui" / "figures"


def seat(tmp_path, standard, model):
    out = tmp_path / "out"
    out.mkdir()
    made = rig_seat._run({"standard": standard, "model": model}, rig_seat.SeatParams(), out, tmp_path / "state")
    assert {p.name for p in out.iterdir()} == {"report.json", f"{model.stem}_on_{standard.stem}.glb"}, "nothing of the work is left"
    return made, json.loads(made["report"].read_text(encoding="utf-8"))


def test_a_model_is_given_on_the_skeleton_of_the_standard(tmp_path):
    made, report = seat(tmp_path, FIGURES / "fox.glb", FIGURES / "woman.glb")
    assert report["check"]["rest_mm"] < 0.05 and report["check"]["pose_deg"] < 0.5
    assert report["known"] == {"standard": "names", "model": "names", "guessed": False}
    assert b"spine_01" in made["rigged_glb"].read_bytes()
    assert rig_seat.said(report).startswith(f"Модель сидит на эталоне: общих костей {report['bones']}")


def test_what_is_told_of_the_joints_of_the_standard_goes_with_the_model(tmp_path):
    standard = tmp_path / "fox.glb"
    shutil.copyfile(FIGURES / "fox.glb", standard)
    (tmp_path / "joint_limits_fox.json").write_text(json.dumps({"joints": {"elbow": {"bend": 120}}}), encoding="utf-8")
    (tmp_path / "rig_reference_fox.json").write_text(json.dumps({"format": character_rules.REFERENCE, "title": "Fox", "hinges": {"leftLowerArm": [0, 0, -1]}}), encoding="utf-8")
    made, report = seat(tmp_path, standard, FIGURES / "man.glb")
    told = character_rules.joints_of(tmp_path / "other", made["rigged_glb"])
    assert report["joints"] and told["limits"] == {"elbow": {"bend": 120}}
    assert told["reference"]["title"] == "Fox" and told["reference"]["bones"]["leftHand"] == "hand.L" and list(told["reference"]["hinges"]) == ["leftLowerArm"]


def test_a_wrong_pair_is_refused_in_words_and_leaves_nothing(tmp_path):
    with pytest.raises(ValueError, match="на четырёх лапах"):
        seat(tmp_path, FIGURES / "cat.glb", FIGURES / "man.glb")
    assert not list((tmp_path / "out").iterdir())
    shutil.rmtree(tmp_path / "out")
    other = tmp_path / "hero.fbx"
    other.write_bytes(b"x")
    with pytest.raises(ValueError, match="эталон hero.fbx: нужен GLB"):
        seat(tmp_path, other, FIGURES / "man.glb")


def test_the_operation_is_offered_by_the_studio():
    operation = jobs.OPERATIONS[rig_seat.SEAT]
    assert (operation.inputs, operation.outputs) == (["model", "standard"], ["rigged_glb", "report"])
    assert rig_seat.SEAT in jobs.TOOLS["motion-studio"].operations
