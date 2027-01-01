"""«Проверить аниматор»: what is given to the player of the animator, and one whole check on the figure of the workshop."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from buildbible.extensions.motion_studio import checks, poses
from buildbible.extensions.workbench import character, character_rules, folders, media, motion_animator, motion_carry, motion_piece, review_movements
from buildbible.onboarding import jobs, programs
from test_engine_graph import arrow, state
from test_motion_carry import write_walk

MAN = checks.SCRIPT.parent / "ui" / "figures" / "man.glb"
MARCH, STEP = "a" * 32, "b" * 32


def controller(*, arrows=(50,), leaves=0.5, enters=0, lasts=0.1):
    """Two states, a short arrow from the first to the second. Both are the same march: left at the half of its round and entered at
    the beginning it stands on both feet, so the passage is whole; left with one knee up and entered with
    the other, in no time at all, it is not."""
    machine = ("--- !u!1107 &100\nAnimatorStateMachine:\n  m_Name: Body\n  m_ChildStates:\n" + "".join(f"  - serializedVersion: 1\n    m_State: {{fileID: {n}}}\n" for n in (1, 2))
               + "  m_ChildStateMachines: []\n  m_AnyStateTransitions: []\n  m_EntryTransitions: []\n  m_DefaultState: {fileID: 1}\n")
    return "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n" + (
        "--- !u!91 &9100000\nAnimatorController:\n  m_Name: Hero\n  m_AnimatorParameters: []\n  m_AnimatorLayers:\n  - serializedVersion: 5\n    m_Name: Body\n"
        "    m_StateMachine: {fileID: 100}\n    m_Mask: {fileID: 0}\n    m_BlendingMode: 0\n    m_SyncedLayerIndex: -1\n    m_DefaultWeight: 0\n"
        + machine + state(1, "March", f"{{fileID: 7400000, guid: {MARCH}, type: 3}}", arrows) + state(2, "Step", f"{{fileID: 7400000, guid: {STEP}, type: 3}}")
        + arrow(50, 2, more=f"  serializedVersion: 3\n  m_TransitionDuration: {lasts}\n  m_TransitionOffset: {enters}\n  m_ExitTime: {leaves}\n  m_HasExitTime: 1\n  m_HasFixedDuration: 1\n"))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project whose game lies in a second folder, and its companion."""
    product, game, companion = tmp_path / "product", tmp_path / "game", tmp_path / "companion"
    for folder in (product, game / "Assets" / "Clips", game / "ProjectSettings", companion / ".buildbible"):
        folder.mkdir(parents=True)
    (game / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.3.0f1\n", encoding="utf-8")
    for name, guid in (("march.glb", MARCH), ("step.glb", STEP)):
        write_walk(game / "Assets" / "Clips" / name)
        (game / "Assets" / "Clips" / f"{name}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
    (tmp_path / "tries").mkdir()
    for at in (game / "Assets", tmp_path / "tries"):
        (at / "hero.controller").write_text(controller(), encoding="utf-8")
    # one state of its own: a door, not a character
    (game / "Assets" / "door.controller").write_text("%YAML 1.1\n" + state(1, "Open", "{fileID: 0}"), encoding="utf-8")
    told = {"sources": [{"source_id": "play", "uri_or_path": str(game)}, {"source_id": "product", "uri_or_path": str(product)},
                        {"source_id": "secret", "uri_or_path": str(tmp_path), "is_private": True}, {"source_id": "gone", "uri_or_path": str(tmp_path / "none")},
                        {"source_id": "tries", "uri_or_path": str(tmp_path / "tries"), "authority": "draft"}]}
    (companion / ".buildbible" / "project.json").write_text(json.dumps(told), encoding="utf-8")
    monkeypatch.setattr(jobs, "current_companion", lambda: companion)
    return companion


def test_the_folders_of_a_project_and_the_animators_in_them(project, tmp_path):
    assert list(folders.sources_of(project)) == ["product", "play", "tries"], "the main one first; a private one and one that is gone are not offered"
    known = folders.sources_of(project, temp=False)
    assert list(known) == ["product", "play"], "what lies among the working files is not offered, only taken when named"
    assert folders.sources_of(None) == {} and folders.sources_of(tmp_path / "product") == {}
    [one] = motion_animator.animators_of(known)
    assert (one["path"], one["name"], one["states"]) == ("play:Assets/hero.controller", "hero", 2)


def test_an_animator_is_named_by_its_folder_or_by_its_whole_path(project, tmp_path):
    for name in ("play:Assets/hero.controller", str(tmp_path / "game" / "Assets" / "hero.controller")):
        told = motion_animator._of_game(name)
        assert told["graph"]["name"] == "Hero" and Path(told["files"]["march"]).name == "march.glb"
    for name, says in (("hero.controller", "нет файла.*play:Assets/hero.controller"), ("play:../secret.controller", "внутри папки проекта"),
                       ("film:hero.controller", "папки: product, play, tries"), ("play:Assets/Clips/march.glb", "нужен файл контроллера")):
        with pytest.raises(ValueError, match=says):
            motion_animator._of_game(name)


def test_the_whole_way_from_the_animator_of_a_game_to_the_places_where_it_breaks(project, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    before = {p: p.stat().st_mtime_ns for p in (tmp_path / "game").rglob("*") if p.is_file()}
    made = motion_animator._run({"character": MAN}, motion_animator.AnimatorParams(animator="play:Assets/hero.controller"), out, tmp_path)
    report = json.loads(made["report"].read_text(encoding="utf-8"))
    assert report["animator"] == "Hero" and report["looked"]["cases"] >= 1 and report["looked"]["clips"] == 2
    assert report["places"] == [] and list(made) == ["report"], "a passage from both feet to both feet is whole: nothing to show"
    assert any("не сверено" in line for line in report["assumed"]), "nobody has compared this with the engine, and the report says so"
    assert not (out / "_work").exists()
    assert {p: p.stat().st_mtime_ns for p in (tmp_path / "game").rglob("*") if p.is_file()} == before, "the game is only read"


def test_a_passage_that_breaks_comes_with_its_clip_its_picture_and_its_film(project, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (tmp_path / "game" / "Assets" / "hero.controller").write_text(controller(leaves=0.125, enters=0.375, lasts=0.02), encoding="utf-8")
    made = motion_animator._run({"character": MAN}, motion_animator.AnimatorParams(animator="play:Assets/hero.controller"), out, tmp_path)
    report = json.loads(made["report"].read_text(encoding="utf-8"))
    [place] = report["places"]
    [worst, *_] = place["findings"]
    assert (place["title"], place["kind"], place["layer"]) == ("March → Step", "arrow", "Body") and place["times_over"] > 1
    assert worst["what"] and worst["from_frame"] <= worst["to_frame"]
    raw = made["clip_glb"].read_bytes()
    told = json.loads(raw[20:20 + int.from_bytes(raw[12:16], "little")])
    assert [a["name"] for a in told["animations"]] == [place["clip"]], "the clip of the place is found in the file by the name the report gives"
    first, last = place["in_film"]
    assert first == 0 and last > worst["to_frame"], "the film holds the whole place"
    assert Image.open(made["sheet"]).size[0] > 300
    films = ["clip.mp4"] if programs.find(media.DECODER) else []  # a machine without the program that writes video gets the rest
    assert [made[name].name for name in made if name == "film"] == films and all((out / name).stat().st_size > 1000 for name in films)
    assert sorted(p.name for p in out.iterdir()) == sorted(["clip.glb", "report.json", "sheet.png", *films])


def test_the_speeds_the_owner_set_by_eye_go_to_the_check_with_their_clips(project, tmp_path, monkeypatch):
    state, manifest = tmp_path / "state", project / ".buildbible" / "project.json"
    params, asked = motion_animator.AnimatorParams(animator="play:Assets/hero.controller"), []

    def take(work, request, **_):
        asked.append(request)
        raise ValueError("дальше не нужно")

    monkeypatch.setattr(motion_carry, "take", take)
    monkeypatch.setattr(motion_animator, "problem", lambda: None)

    def order(n):
        (tmp_path / f"out{n}").mkdir()
        with pytest.raises(ValueError, match="дальше не нужно"):
            motion_animator._run({"character": MAN}, params, tmp_path / f"out{n}", state)
        return asked[-1]["speeds"]

    assert order(0) == {}, "a companion without a name of its project has no speeds kept"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text(encoding="utf-8")), "id": "hero"}), encoding="utf-8")
    clip = tmp_path / "game" / "Assets" / "Clips" / "march.glb"
    store = review_movements._file(state, "hero")
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps({"steps": {}, "ways": {}, "speeds": {"play:Assets/Clips/march.glb": {"m_s": 1.4, "written": clip.stat().st_mtime},
                                                                       "play:Assets/Clips/march.glb#run": {"m_s": 3, "written": clip.stat().st_mtime, "clip": "run"},
                                                                       "gone:x.glb": {"m_s": 2, "written": 5}}}), encoding="utf-8")
    assert order(1) == {"march": {"": 1.4, "run": 3}}
    os.utime(clip, (5000, 5000))
    assert order(2) == {}, "the file is another one now"


def test_the_set_of_the_screen_is_checked_too(project, tmp_path, monkeypatch):
    clip = lambda name: {"accepted": {"root": "play", "path": f"Assets/Clips/{name}.glb", "clipName": "march"}}
    pack = {"setOf": "лиса", "play": {"fade": 0.2}, "slots": [{"id": "idle", "title": "Покой", **clip("march")}, {"id": "walk", "title": "Шаг", "loop": True, **clip("step")}, {"id": "run", "title": "Бег"}],
            "sets": {"сова": {"slots": [{"id": "idle", **clip("march")}]}, "чужой": {"slots": [{"id": "a", "accepted": {"root": "play", "path": "../../x.glb"}}]}}}
    (project / "pack.json").write_text(json.dumps(pack), encoding="utf-8")
    monkeypatch.setattr(jobs, "asset_state", lambda companion, asset: {"file": "pack.json"})
    told = motion_animator._of_set("")
    assert [s["id"] for s in told["set"]["slots"]] == ["idle", "walk"] and told["set"]["play"] == {"fade": 0.2}, "a state without a clip has nothing to play"
    assert Path(told["files"]["walk"]) == (tmp_path / "game" / "Assets" / "Clips" / "step.glb").resolve()
    for name, says in (("сова", "меньше двух состояний"), ("волк", "набора «волк» нет; есть: лиса, сова, чужой"), ("чужой", "за пределами проекта")):
        with pytest.raises(ValueError, match=says):
            motion_animator._of_set(name)


def face_of():
    """The figure with a shape of the face: only by its bones and shapes together is a figure told from another."""
    raw = MAN.read_bytes()
    size = int.from_bytes(raw[12:16], "little")
    told = json.loads(raw[20:20 + size])
    told["meshes"][0].setdefault("extras", {})["targetNames"] = ["Smile"]
    head = json.dumps(told).encode()
    head += b" " * (-len(head) % 4)
    return raw[:8] + (len(raw) - size + len(head)).to_bytes(4, "little") + len(head).to_bytes(4, "little") + raw[16:20] + head + raw[20 + size:]


def test_what_lies_beside_the_original_is_found_for_its_copy_in_work(project, tmp_path):
    models = tmp_path / "game" / "Assets"
    (models / "fox_red_v2.glb").write_bytes(face_of())
    (models / "rig_laws_fox.json").write_text(json.dumps({"twist": [{"bone": "arm_twist", "segment": "arm", "f": 0.5, "note": "x"}], "made": "by hand"}), encoding="utf-8")
    (models / "rootmotion_fox_red.json").write_text(json.dumps({"clips": {"run": {"fps": 30, "forward": [0, 1], "left": [0, 0], "yaw": [0, 0], "who": "x"}, "idle": {"fps": 30, "forward": []}}}), encoding="utf-8")
    copy = project / "assets" / "fox" / "fox_red_v2.glb"
    copy.parent.mkdir(parents=True)
    copy.write_bytes((models / "fox_red_v2.glb").read_bytes())
    assert character_rules.ways_of(copy) == {}, "nobody has said where the copy came from"
    (copy.parent / "meta.json").write_text(json.dumps({"origin": {"import": {"source": "play", "path": "Assets/fox_red_v2.glb"}}}), encoding="utf-8")
    assert character_rules.ways_of(copy) == {"run": {"fps": 30, "forward": [0, 1], "left": [0, 0], "yaw": [0, 0]}}
    rules = character_rules.rules_of(tmp_path / "state", copy)
    assert rules["bones"]["twist"] == [{"bone": "arm_twist", "segment": "arm", "f": 0.5}] and "rules" not in rules, "without a file for the shapes they are read by their names"
    lone = tmp_path / "elsewhere.glb"
    lone.write_bytes(copy.read_bytes())
    assert character_rules.rules_of(tmp_path / "state", lone) == rules, "the same figure without neighbours is remembered"
    shapes = {"rules": [{"name": "Smile", "kind": "lin2", "expr": "x", "note": "x"}], "params": {"k": 2}}
    (models / "correctives_fox_red_v2.json").write_text(json.dumps(shapes), encoding="utf-8")
    whole = character_rules.rules_of(tmp_path / "state", copy)
    assert whole["rules"] == [{"name": "Smile", "kind": "lin2", "expr": "x"}] and whole["bones"] == rules["bones"]
    (models / "correctives_fox_red_v2.json").unlink()
    assert character_rules.rules_of(tmp_path / "state", copy) == whole, "with the file of the bones alone beside it the rules of the shapes are still remembered"
    assert character_rules.rules_of(tmp_path / "state", lone) == whole
    with pytest.raises(ValueError, match="twist, строка 1: нет segment, f"):
        character_rules.check_laws({"twist": [{"bone": "a"}]})
    with pytest.raises(ValueError, match="ни одного закона"):
        character_rules.check_laws({"bones": []})


def test_a_model_tells_how_far_its_joints_go(project, tmp_path):
    state, models = tmp_path / "state", tmp_path / "game" / "Assets"
    fox, file = models / "fox_red_v2.glb", models / "joint_limits_fox.json"
    fox.write_bytes(face_of())
    assert character_rules.joints_of(state, fox)["limits"] is None and character_rules.rules_of(state, fox) is None
    told = {"elbow": {"bend": 150, "back": 0}, "wrist": {"max": 75}}
    file.write_text(json.dumps({"about": "x", "joints": told}), encoding="utf-8")
    assert character_rules.joints_of(None, fox)["limits"] == told
    rules = character_rules.rules_of(state, fox)
    assert rules["limits"] == told and rules["files"] == {"limits": "joint_limits_fox.json"} and "rules" not in rules and str(models) not in json.dumps(rules)
    lone = tmp_path / "clip_of_it.glb"
    lone.write_bytes(face_of())
    assert character_rules.rules_of(state, lone)["limits"] == told == character_rules.joints_of(state, lone)["limits"], "a clip of the same figure has them too, whoever asks"
    assert character_rules.rules_of(None, fox, exact=True) is None, "a saved revision attests to shapes and bones only"
    (models / "correctives_fox_red_v2.json").write_text("{", encoding="utf-8")
    assert character_rules.joints_of(state, fox)["limits"] == told, "the limits do not hang on the other files"
    with pytest.raises(ValueError, match="correctives_fox_red_v2.json"):
        character_rules.rules_of(state, fox)
    shown = character_rules.rules_of(state, fox, must=())
    assert shown["limits"] == told and len(shown["troubles"]) == 1 and "correctives_fox_red_v2.json" in shown["troubles"][0], "the screen takes what can be read and tells of the rest"
    (models / "correctives_fox_red_v2.json").unlink()
    file.write_text("{", encoding="utf-8")
    (models / "rig_laws_fox.json").write_text(json.dumps({"twist": [{"bone": "a", "segment": "s", "f": 0.5}]}), encoding="utf-8")
    assert "limits" not in (shown := character_rules.rules_of(state, fox, must=())) and shown["bones"]["twist"], "what was remembered does not hide a broken file"
    with pytest.raises(ValueError, match="joint_limits_fox.json"):
        character_rules.joints_of(state, fox)["limits"]
    file.unlink()
    assert character_rules.joints_of(state, fox)["limits"] is None and character_rules.joints_of(state, lone)["limits"] is None, "a file taken away is forgotten, also by the clips"
    assert character_rules.rules_of(state, lone)["files"] == {"bones": "rig_laws_fox.json"}
    shutil.rmtree(models)
    assert character_rules.rules_of(state, lone)["bones"]["twist"], "a model that has moved away with its folder has not taken its rules back"


def test_a_person_names_the_bones_of_a_model(tmp_path):
    state, fox, lone = tmp_path / "state", tmp_path / "game" / "fox.glb", tmp_path / "clip_of_it.glb"
    fox.parent.mkdir()
    for file in (fox, lone):
        file.write_bytes(face_of())
    before = fox.read_bytes()
    character_rules.name_bones(state, fox, {"leftHand": "bone_7"})
    rules = character_rules.rules_of(state, fox)
    assert rules["named"] == {"leftHand": "bone_7"} and rules["reference"]["bones"] == {"leftHand": "bone_7"}
    assert character_rules.joints_of(state, lone)["reference"]["bones"] == {"leftHand": "bone_7"}, "a clip made on the same skeleton knows them too"
    assert fox.read_bytes() == before and [p.name for p in fox.parent.iterdir()] == ["fox.glb"], "nothing is written beside the model"
    told = {"format": character_rules.REFERENCE, "title": "Fox", "bones": {"leftHand": "hand.l", "leftFoot": "foot.l", "leftToes": "bone_7"}, "zero": {"leftFoot": [34, 0, 0]}}
    (fox.parent / "rig_reference_fox.json").write_text(json.dumps(told), encoding="utf-8")
    both = character_rules.rules_of(state, fox)["reference"]
    assert both["title"] == "Fox" and both["zero"] and both["bones"] == {"leftHand": "bone_7", "leftFoot": "foot.l"}, "the word of a person goes before the file, the rest of the file stays"
    with pytest.raises(ValueError, match="bones, leftHand"):
        character_rules.name_bones(state, fox, {"leftHand": 7})
    character_rules.name_bones(state, fox, {})
    assert "named" not in character_rules.rules_of(state, fox) and character_rules.named_bones(state, lone) == {}, "taken back, it is forgotten"
    (tmp_path / "bare.glb").write_bytes(b"glTF")
    with pytest.raises(ValueError, match="со скелетом"):
        character_rules.name_bones(state, tmp_path / "bare.glb", {"leftHand": "a"})


def test_a_model_tells_the_rig_it_follows(tmp_path):
    state, fox, file = tmp_path / "state", tmp_path / "game" / "fox_red_v2.glb", tmp_path / "game" / "rig_reference_fox.json"
    fox.parent.mkdir()
    fox.write_bytes(face_of())
    told = {"title": "Fox", "bones": {"leftFoot": "foot.l"}, "lengths": {"leftUpperArm": 0.3}, "hinges": {"leftLowerArm": [0, 0, 1]}, "zero": {"leftFoot": [34.4, 0, 0]},
            "rolls": {"leftUpperArm": {"round": [0.1, 0, 0], "to": [0, 0.1, -0.1]}, "leftUpperLeg": 0, "rightUpperLeg": {"rest": [0, 3, 0]}}}
    file.write_text(json.dumps({"format": character_rules.REFERENCE, "about": "x", **told}), encoding="utf-8")
    assert character_rules.joints_of(state, fox) == {"limits": None, "reference": told}
    lone = tmp_path / "clip_of_it.glb"
    lone.write_bytes(face_of())
    assert character_rules.joints_of(state, lone)["reference"] == told, "a clip of the same figure follows it too"
    (fox.parent / "joint_limits_fox.json").write_text(json.dumps({"joints": {"elbow": {"bend": 140}}}), encoding="utf-8")
    assert character_rules.rules_of(state, fox)["files"] == {"limits": "joint_limits_fox.json", "reference": "rig_reference_fox.json"}
    file.unlink()
    assert character_rules.joints_of(state, lone)["reference"] is None, "a file taken away is forgotten"
    for wrong, why in (({}, "нужно \"format\""), ({"bones": []}, "bones: нужен список"), ({"bones": {"head": 3}}, "bones, head"), ({"lengths": {"leftUpperArm": 0}}, "больше нуля"),
                       ({"hinges": {"leftLowerArm": [0, 0, 0]}}, "hinges, leftLowerArm"), ({"zero": {"leftFoot": [1, 2]}}, "zero, leftFoot"), ({"zero": {"leftFoot": [1, 2, float("nan")]}}, "zero, leftFoot"),
                       ({"rolls": {"leftUpperArm": 1}}, "rolls, leftUpperArm"), ({"rolls": {"leftUpperArm": {"round": [0, 0, 1]}}}, "rolls, leftUpperArm"),
                       ({"rolls": {"leftUpperArm": {"round": [0, 0, 1], "to": [0, 1, 0]}}}, "длину этой кости"), ({"rolls": {"leftUpperLeg": {"rest": [0, 1]}}}, "rolls, leftUpperLeg")):
        with pytest.raises(ValueError, match=why):
            character_rules.check_reference({"format": character_rules.REFERENCE, **wrong} if wrong else {"title": "x"})


def test_a_model_on_a_standard_carries_how_its_joints_bend(tmp_path):
    """Inside the file, so that it has it wherever it is taken; a file beside the model goes before."""
    state, model = tmp_path / "state", tmp_path / "fox.glb"
    told = {"title": "Standard", "hinges": {"leftLowerArm": [0, 0, 1]}}
    carried = {"reference": {"format": character_rules.REFERENCE, **told}, "limits": {"joints": {"elbow": {"bend": 120}}}}

    def put(what):
        data = face_of()
        size = int.from_bytes(data[12:16], "little")
        doc = json.loads(data[20:20 + size])
        doc["asset"] = {**doc.get("asset", {}), "extras": {character_rules.CARRIED: what}}
        text = json.dumps(doc).encode()
        text += b" " * (-len(text) % 4)
        rest = data[20 + size:]
        model.write_bytes(data[:8] + (20 + len(text) + len(rest)).to_bytes(4, "little") + len(text).to_bytes(4, "little") + data[16:20] + text + rest)

    put(carried)
    assert character_rules.joints_of(state, model) == {"limits": {"elbow": {"bend": 120}}, "reference": told}
    assert character_rules.rules_of(state, model)["files"] == {"limits": "fox.glb", "reference": "fox.glb"}
    (tmp_path / "joint_limits_fox.json").write_text(json.dumps({"joints": {"elbow": {"bend": 99}}}), encoding="utf-8")
    assert character_rules.joints_of(state, model) == {"limits": {"elbow": {"bend": 99}}, "reference": told}
    (tmp_path / "joint_limits_fox.json").unlink()
    for wrong in (["x"], {"reference": {"format": "other/9"}}):
        put(wrong)
        if isinstance(wrong, list):
            assert character_rules.joints_of(None, model) == {"limits": None, "reference": None}
        else:
            with pytest.raises(ValueError, match="Эталон рига fox.glb не прочитаны"):
                character_rules.joints_of(None, model)


def test_a_clip_goes_by_the_file_of_limits_that_is_left(tmp_path):
    """A model lies in the game and as a copy in work, each with its file: taken away from one place, it is still there in the other."""
    state, clip, files = tmp_path / "state", tmp_path / "clips" / "walk.glb", []
    for place, bend in (("game", 150), ("work", 140)):
        (tmp_path / place).mkdir()
        (tmp_path / place / "fox.glb").write_bytes(face_of())
        files.append(tmp_path / place / "joint_limits_fox.json")
        files[-1].write_text(json.dumps({"joints": {"elbow": {"bend": bend}}}), encoding="utf-8")
        character_rules.rules_of(state, tmp_path / place / "fox.glb")
    clip.parent.mkdir()
    clip.write_bytes(face_of())
    assert character_rules.joints_of(state, clip)["limits"] == {"elbow": {"bend": 140}}, "the one read last"
    files[1].write_text(json.dumps({"joints": {"elbow": {"bend": 130}}}), encoding="utf-8")
    assert character_rules.joints_of(state, clip)["limits"] == {"elbow": {"bend": 130}}, "what the file says now, not what it said"
    files[1].unlink()
    assert character_rules.joints_of(state, clip)["limits"] == {"elbow": {"bend": 150}}
    files[0].unlink()
    assert character_rules.joints_of(state, clip)["limits"] is None


def test_what_is_made_for_a_model_goes_by_its_limits(tmp_path, monkeypatch):
    """A piece of a movement, clothes and the walks a rig is tried on ask for the limits where the screen does."""
    told, asked = {"elbow": {"bend": 150}}, []
    (tmp_path / "fox.glb").write_bytes(face_of())
    (tmp_path / "joint_limits_fox.json").write_text(json.dumps({"joints": told}), encoding="utf-8")
    character_rules.rules_of(tmp_path / "state", tmp_path / "fox.glb")
    clip = tmp_path / "apart" / "clip.glb"
    clip.parent.mkdir()
    clip.write_bytes(face_of())

    class Enough(Exception):
        pass

    def take(work, request, *_args, **_more):
        asked.append({k: request[k] for k in ("limits", "reference")})
        raise Enough

    monkeypatch.setattr(motion_carry, "take", take)
    with pytest.raises(Enough):
        motion_piece.lay({"motion": clip}, {}, tmp_path / "out", {}, lambda *_: {}, "", tmp_path / "state")
    monkeypatch.setattr(character, "_STATE", tmp_path / "state")
    monkeypatch.setattr(poses, "tried", lambda *args: asked.append(args[-1]))
    (tmp_path / "moves").mkdir()
    character._moves({"rigged": clip}, character.MovesParams(), tmp_path / "moves")
    assert asked == [{"limits": told, "reference": None}] * 2


def test_a_wrong_file_of_limits_says_what_is_wrong():
    for wrong, says in (({}, "нет joints"), ({"joints": {"hoof": {"bend": 3}}}, "сустава hoof нет; есть: elbow"), ({"joints": {"knee": {"up": 3}}}, "knee: стороны up нет; есть: bend, back"),
                        ({"joints": {"wrist": {"turn": 85}}}, "wrist: стороны turn нет; есть: .*turn_in, turn_out"),
                        ({"joints": {"knee": {"bend": 200}}}, "knee.bend: нужны градусы от 0 до 180"), ({"joints": {"knee": {"bend": True}}}, "knee.bend"), ({"joints": {"knee": 150}}, "knee: нужны стороны и градусы")):
        with pytest.raises(ValueError, match=says):
            character_rules.check_limits(wrong)


def test_the_file_of_a_model_and_the_bench_name_the_joints_alike():
    node, limits = programs.find(checks.NODE), checks.SCRIPT.parent / "ui" / "bench" / "limits.mjs"
    told = subprocess.run([str(node), "--input-type=module", "-e", f"import {{ PEOPLE }} from {json.dumps(limits.as_uri())}; console.log(JSON.stringify(PEOPLE))"], capture_output=True, text=True, check=True).stdout
    assert {joint: set(ways) for joint, ways in json.loads(told).items()} == {joint: set(ways) - {"max"} for joint, ways in character_rules.JOINTS.items()}
