"""The UniMate engine of «Анимация персонажа» (V-116 item 7): windows of the model, settings, the run of
Blender → model → Blender with fake programs, the damage gate around cleanup."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest

from buildbible.extensions.motion_studio import unimate_blender, unimate_exec, unimate_gate
from buildbible.extensions.workbench import motion  # noqa: F401  (registers the motion engines)
from buildbible.onboarding import engines, jobs


def test_long_descriptions_become_windows_at_the_models_speed():
    assert unimate_exec._chunks(60, True, 60) == [60]
    assert unimate_exec._chunks(120, True, 60) == [65, 55]  # 60 + 50 new frames, a little slower
    assert unimate_exec._chunks(150, False, 60) == [50, 50, 50]  # later windows give 50 new frames
    for frames in (2, 37, 61, 299, 600):
        for first in (True, False):
            lengths = unimate_exec._chunks(frames, first, 60)
            assert sum(lengths) == frames and min(lengths) >= 2


def test_plan_of_one_description_and_of_a_scene():
    upper = str.upper
    assert unimate_exec.plan_clips({"prompt": "walk", "seconds": 2}, 30, 60, upper) == \
        {"frames": 60, "prompt": "WALK"}
    long = unimate_exec.plan_clips({"prompt": "walk", "seconds": 4}, 30, 60, upper)
    assert long["frames"] == 60 and [(c["start"], c["end"]) for c in long["clips"]] == [(1, 65), (66, 120)]
    scene = unimate_exec.plan_clips(
        {"prompt": "ignored", "steps_json": json.dumps([{"prompt": "jump", "seconds": 1.5},
                                                       {"prompt": "wave", "seconds": 3}])}, 30, 60, upper)
    assert scene["prompt"] == "JUMP / WAVE"
    assert [(c["start"], c["end"], c["prompt"]) for c in scene["clips"]] == \
        [(1, 45, "JUMP"), (46, 90, "WAVE"), (91, 135, "WAVE")]
    with pytest.raises(ValueError, match="от 0.07 до 20 секунд"):
        unimate_exec.plan_clips({"prompt": "walk", "seconds": 30}, 30, 60, upper)
    with pytest.raises(ValueError, match="не JSON"):
        unimate_exec.plan_clips({"steps_json": "[{"}, 30, 60, upper)


def _install(tmp_path: Path) -> Dict[str, str]:
    """A fake UniMate installation and Blender: only the files the engine checks."""
    b3d = tmp_path / "b3d"
    (b3d / "backend").mkdir(parents=True)
    (b3d / "backend" / "worker.py").write_text("", encoding="utf-8")
    (b3d / "addon" / "unimate_motion").mkdir(parents=True)
    (b3d / "addon" / "unimate_motion" / "rig.py").write_text("", encoding="utf-8")
    experiment = tmp_path / "weights" / "release"
    (experiment / "checkpoints").mkdir(parents=True)
    (experiment / "config.json").write_text(json.dumps(
        {"dataset": {"min_joints": 5, "max_joints": 71, "max_motion_length": 60}}), encoding="utf-8")
    (experiment / "dataset_stats.npy").write_bytes(b"x")
    checkpoint = experiment / "checkpoints" / "checkpoint_step_1.pt"
    checkpoint.write_bytes(b"x")
    for name in ("python.exe", "blender.exe"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "hf").mkdir()
    return dict(python=str(tmp_path / "python.exe"), b3d=str(b3d), checkpoint=str(checkpoint),
                hf_home=str(tmp_path / "hf"), blender=str(tmp_path / "blender.exe"))


def test_settings_problems_name_what_is_missing(tmp_path):
    engine = engines.ENGINES["unimate"]
    assert unimate_exec.problem(engine, {}).startswith("не заданы python, b3d, checkpoint, hf_home")
    settings = _install(tmp_path)
    assert unimate_exec.problem(engine, settings) is None
    assert unimate_exec.problem(engine, {**settings, "family": "robot"}).startswith("family")
    assert unimate_exec.problem(engine, {**settings, "forward": "Z"}).startswith("forward")
    (Path(settings["checkpoint"]).parent.parent / "config.json").unlink()
    assert "config.json" in unimate_exec.problem(engine, settings)
    (Path(settings["b3d"]) / "backend" / "worker.py").unlink()
    assert "backend/worker.py" in unimate_exec.problem(engine, settings)


def test_engine_asks_for_the_rigged_character_on_the_screen():
    from buildbible.extensions.motion_studio import providers
    found = {p["engine"]: p for p in providers._engine_entries(providers._slots(None), "text-to-motion")}
    assert found["unimate"]["inputs"] == ["character"]
    assert found["kimodo"]["inputs"] == []
    assert "character" in engines.SLOTS["text-to-motion"].optional


class _Fake:
    """jobs.run_program for Blender and the UniMate worker: writes what each would write."""

    def __init__(self, joints: int = 52, feet: int = 2):
        self.calls: List[List[str]] = []
        self.feet = feet
        self.joints = joints
        self.worker_request: Dict[str, Any] = {}

    def __call__(self, argv, cwd=None, env=None, timeout=None, on_line=None, **_):
        self.calls.append([str(a) for a in argv])
        if "--python" in argv:
            request = json.loads(Path(argv[argv.index("--request") + 1]).read_text(encoding="utf-8"))
            assert Path(request["source"]).parent.name == "_work"  # Blender opens a copy
            if request["action"] == "check":
                assert request["forward"] == "auto"
                report = dict(state="completed", forward="Y", compatible=request["limit"]["min"] <= self.joints
                              <= request["limit"]["max"], joints=self.joints, root_bone="hips",
                              warnings=[] if self.joints <= 71 else ["Модель UniMate принимает 5–71 суставов"],
                              skeleton={"signature": "sig", "parents": [-1],
                                        "foot_profiles": [{"joint": i} for i in range(self.feet)]}, ground={"height": 0})
            else:
                assert request["signature"] == "sig" and request["forward"] == "Y"  # the facing found by the check
                Path(request["output"], "motion.glb").write_bytes(b"glb")
                report = dict(state="completed", action="Motion", frames=120, rotation_correction=0.001)
            Path(request["report"]).write_text(json.dumps(report), encoding="utf-8")
            return jobs.ProgramResult(0, "")
        if "-c" in argv:  # the cleanup report read from the motion file
            return jobs.ProgramResult(0, json.dumps({"cleanup_applied": False, "reason": "поворот", "x": 1}))
        assert env["HF_HUB_OFFLINE"] == "1" and env["HF_HOME"].endswith("hf")
        self.worker_request = json.loads(Path(argv[argv.index("--request") + 1]).read_text(encoding="utf-8"))
        for line in ("Loading text encoder on cuda", "Generating window 1/2 (prompt 1/1) on cuda", "Motion cleanup rejected"):
            on_line(line)
        Path(argv[argv.index("--output") + 1]).write_bytes(b"npz")
        Path(argv[argv.index("--status") + 1]).write_text(
            json.dumps({"state": "complete", "message": "Motion ready"}), encoding="utf-8")
        return jobs.ProgramResult(0, "")


def _finish(calls: List[Any]):
    def run_worker(sub, args, timeout=None):
        calls.append((sub, args))
        out = Path(args[args.index("--out-dir") + 1])
        (out / "sheet.png").write_bytes(b"png")
        (out / "checks.json").write_text(json.dumps({"frames": 120}), encoding="utf-8")
    return run_worker


def test_run_makes_the_motion_on_the_characters_rig(tmp_path, monkeypatch):
    settings = _install(tmp_path)
    fake = _Fake()
    monkeypatch.setattr(jobs, "run_program", fake)
    character = tmp_path / "hero.glb"
    character.write_bytes(b"rig")
    out = tmp_path / "out"
    out.mkdir()
    finished: List[Any] = []
    executor = unimate_exec.executor(_finish(finished), lambda: None)
    engine = engines.ENGINES["unimate"]
    params = {"prompt": "walk", "seconds": 4, "seed": 7, "transition_frames": 12, "auto_translate": False,
              "slot": "walk", "auto_loop": False}
    with pytest.raises(ValueError, match="сначала утвердите риг"):
        executor.run(engine, settings, {}, params, out)
    made = executor.run(engine, settings, {"character": character}, params, out)
    assert set(made) == {"motion_glb", "sheet_png", "checks_json"}
    assert (out / "motion.glb").read_bytes() == b"glb" and not (out / "_work").exists()
    request = fake.worker_request
    assert request["stats_family"] == "mixamo" and request["seed"] == 7 and request["frames"] == 60
    assert [c["end"] for c in request["clips"]] == [65, 120] and request["transition_frames"] == 12
    assert finished[0][0] == "finish" and "--fps=30" in finished[0][1]
    report = json.loads((out / "checks.json").read_text(encoding="utf-8"))["unimate"]
    assert report["family"] == "human" and report["weights"] == "release"
    assert report["joints"] == 52 and report["forward"] == "Y" and report["cleanup"] == {"cleanup_applied": False, "reason": "поворот"}
    assert character.read_bytes() == b"rig"


def test_a_second_release_is_an_engine_of_the_same_installation(tmp_path, monkeypatch):
    settings, engine = _install(tmp_path), engines.ENGINES["unimate-3"]
    assert engine.runtime == engines.ENGINES["unimate"].runtime
    assert "checkpoint_3" in unimate_exec.problem(engine, settings)
    second = tmp_path / "third" / "checkpoints" / "checkpoint_step_2.pt"
    second.parent.mkdir(parents=True)
    second.write_bytes(b"weights")
    settings["checkpoint_3"] = str(second)
    assert "third" in unimate_exec.problem(engine, settings)  # its config is missing
    assert unimate_exec.problem(engines.ENGINES["unimate"], settings) is None  # the other one does not care
    for part in ("config.json", "dataset_stats.npy"):
        (tmp_path / "third" / part).write_bytes((Path(settings["checkpoint"]).parent.parent / part).read_bytes())
    assert unimate_exec.problem(engine, settings) is None
    fake = _Fake(feet=4)
    monkeypatch.setattr(jobs, "run_program", fake)
    character = tmp_path / "cat.glb"
    character.write_bytes(b"rig")
    out = tmp_path / "out"
    out.mkdir()
    params = {"prompt": "The cat runs forward.", "seconds": 2, "auto_translate": False}
    unimate_exec.executor(_finish([]), lambda: None).run(engine, settings, {"character": character}, params, out)
    assert fake.worker_request["stats_family"] == "truebones"
    assert fake.worker_request["checkpoint"] == str(second)
    assert fake.worker_request["experiment"] == str(tmp_path / "third")
    assert fake.worker_request["prompt"] == "An object runs forward."
    assert unimate_exec.family_of({"foot_profiles": []}) == "other"


@pytest.mark.parametrize("said, asked", [
    ("The cat runs forward.", "An object runs forward."), ("A small grey cat jumps up", "An object jumps up"),
    ("The boss walks", "An object walks"), ("An object flaps its wings.", "An object flaps its wings."),
    ("Run forward and stop.", "Run forward and stop."),
    ("The dog is chasing its tail.", "An object is chasing its tail."), ("The old man quickly turns around", "An object quickly turns around"),
    ("The dog always runs.", "An object always runs."),
    # whose the last word on -s is cannot be told: the phrase keeps its verb and stays as it is
    ("A man with glasses walks forward.", "A man with glasses walks forward."), ("The man can lift weights", "The man can lift weights"),
    ("The tail wags", "The tail wags"), ("The man raises his arms", "An object raises his arms"),
])
def test_captions_of_the_release_name_no_character(said, asked):
    assert unimate_exec._anyone(said) == asked


def test_a_rig_outside_the_models_range_is_refused_before_the_model(tmp_path, monkeypatch):
    settings = _install(tmp_path)
    fake = _Fake(joints=90)
    monkeypatch.setattr(jobs, "run_program", fake)
    character = tmp_path / "hero.fbx"
    character.write_bytes(b"rig")
    out = tmp_path / "out"
    out.mkdir()
    executor = unimate_exec.executor(_finish([]), lambda: None)
    with pytest.raises(ValueError, match="5–71"):
        executor.run(engines.ENGINES["unimate"], settings, {"character": character},
                     {"prompt": "walk", "seconds": 2, "auto_translate": False}, out)
    assert len(fake.calls) == 1  # only the Blender check ran


def _skeleton():
    return {"heads": [[0, 0, 0], [0, 1, 0], [0, 2, 0]]}


def test_damage_gate_keeps_the_decoded_motion_after_an_extreme_correction():
    positions = np.zeros((4, 3, 3))
    rotations = np.tile(np.eye(3), (4, 3, 1, 1))

    def wild(p, r, s, g):
        moved = np.array(p)
        moved[:, 1] += 1.0  # a joint moves half of the rig
        return moved, r, {"max_penetration_before": 0.0, "max_penetration_after": 0.0}

    p, r, report = unimate_gate.guard_cleanup(positions, rotations, _skeleton(), None, wild)
    assert report["cleanup_applied"] is False and "четверти" in report["reason"]
    assert np.array_equal(p, positions)

    def gentle(p, r, s, g):
        moved = np.array(p)
        moved[:, 1] += 0.01
        return moved, r, {"max_penetration_before": 0.1, "max_penetration_after": 0.0}

    p, r, report = unimate_gate.guard_cleanup(positions, rotations, _skeleton(), None, gentle)
    assert report["cleanup_applied"] is True and p[0, 1, 0] == pytest.approx(0.01)


def test_damage_gate_passes_the_options_of_newer_upstream_versions(tmp_path):
    """The worker calls ``cleanup`` with whatever its own version knows; the gate must not cut that."""
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "collision.py").write_text(
        "import json\n"
        "def cleanup(p, r, s, ground=None, settle=True, self_collision='auto', plant_feet='auto'):\n"
        "    return p, r, dict(told=[ground, settle, self_collision, plant_feet])\n", encoding="utf-8")
    (tmp_path / "backend" / "worker.py").write_text(
        "import json, sys\n"
        "import numpy as np\n"
        "from collision import cleanup\n"
        "p, r = np.zeros((2, 2, 3)), np.tile(np.eye(3), (2, 2, 1, 1))\n"
        "_, _, report = cleanup(p, r, {'heads': [[0, 0, 0], [0, 0, 1]]}, None, False, 'off', plant_feet='on')\n"
        "open(sys.argv[sys.argv.index('--output') + 1], 'w').write(json.dumps(report['told']))\n", encoding="utf-8")
    out = tmp_path / "told.json"
    done = jobs.run_program([sys.executable, "-I", str(Path(unimate_gate.__file__)), "--b3d-root", str(tmp_path),
                             "--output", str(out)], cwd=tmp_path, timeout=60)
    assert done.code == 0, done.errors or done.output
    assert json.loads(out.read_text(encoding="utf-8")) == [None, False, "off", "on"]


class _Bone:
    def __init__(self, name):
        self.name, self.use_deform = name, True


def _rig(names):
    from types import SimpleNamespace

    class Bones(list):
        def __getitem__(self, key):
            return next(b for b in self if b.name == key) if isinstance(key, str) else list.__getitem__(self, key)
    return SimpleNamespace(data=SimpleNamespace(bones=Bones(_Bone(n) for n in names)))


def test_a_rig_bigger_than_the_model_gives_up_what_is_not_the_body():
    names = ["Hips", "Spine", "Head", "Face_Jaw", "eyebrow.L", "RightEyelid", "c_ear_01.R", "Tail_01", "LeftHand",
             "LeftHandIndex1", "LeftHandThumb1", "LeftFoot", "c_forearm_twist.L"]

    def left(high, tips=True):
        rig = _rig(names)

        def export(ends):
            kept = [b.name for b in rig.data.bones if b.use_deform]
            return {"parents": kept + (["end"] * 2 if ends else [])}
        skeleton, ends, out, what = unimate_blender.fit(rig, export, high, tips)
        assert [b.name for b in rig.data.bones if not b.use_deform] == [n for n in names if n in out]
        return len(skeleton["parents"]), ends, out, what

    assert left(15) == (15, True, [], [])  # it fits as it is
    assert left(14) == (14, True, ["c_forearm_twist.L"], ["вспомогательные кости"])
    size, ends, out, what = left(11)
    assert (size, ends, what) == (11, True, ["вспомогательные кости", "лицо"])
    assert set(out) == {"c_forearm_twist.L", "Face_Jaw", "eyebrow.L", "RightEyelid"}
    size, ends, out, what = left(6)
    assert (size, ends, what[-2:]) == (6, False, ["пальцы", "концевые точки"])
    assert not {"Hips", "Spine", "Head", "Tail_01", "LeftHand", "LeftFoot"} & set(out)  # the body always stays


@pytest.mark.parametrize("bone, finger", [("Spine_Middle", False), ("SpineMiddle", False), ("Tail_Ring_01", False), ("LeftHandMiddle1", True),
                                          ("finger_ring.L", True), ("c_thumb1.r", True), ("Left_Arm_Finger_Index", True)])
def test_a_bone_of_the_trunk_is_no_finger_by_its_name(bone, finger):
    assert unimate_blender.spare(bone, *unimate_blender.SPARE[-1]) is finger


def test_facing_comes_from_the_toes_ahead_of_the_ankles():
    # hips, knee, ankle, toe: the toe lies at -Y of the ankle
    skeleton = {"heads": [[0, 0, 1], [0, 0, .5], [0, 0, .1], [0, -.12, 0]], "parents": [-1, 0, 1, 2],
                "foot_profiles": [{"joint": 2}]}
    assert unimate_blender.facing(skeleton) == "-Y"
    skeleton["heads"][3] = [0.02, .1, 0]
    assert unimate_blender.facing(skeleton) == "Y"
    skeleton["heads"][3] = [-.1, .02, 0]
    assert unimate_blender.facing(skeleton) == "-X"
    assert unimate_blender.facing({**skeleton, "foot_profiles": []}) is None
