"""The animator of an engine read as text: motion_studio/engine_graph.py. The controller here is made up."""
import json
from pathlib import Path

import pytest

from buildbible.extensions.motion_studio import engine_graph

WALK, RUN, MODEL, MASK_FILE, LOST, CURVES = ("a" * 32, "b" * 32, "c" * 32, "d" * 32, "e" * 32, "f" * 32)
JUMP = engine_graph.number_of("Rig|Jump")


def motion(guid, number="7400000"):
    return f"{{fileID: {number}, guid: {guid}, type: 3}}"


def state(number, name, moves, to=(), more=""):
    arrows = "  m_Transitions:\n" + "".join(f"  - {{fileID: {t}}}\n" for t in to) if to else "  m_Transitions: []\n"
    return f"--- !u!1102 &{number}\nAnimatorState:\n  serializedVersion: 6\n  m_Name: {name}\n  m_Speed: 1\n  m_CycleOffset: 0\n{arrows}  m_WriteDefaultValues: 1\n{more}  m_Motion: {moves}\n"


def arrow(number, to, when="", more=""):
    conditions = f"  m_Conditions:\n{when}" if when else "  m_Conditions: []\n"
    return f"--- !u!1101 &{number}\nAnimatorStateTransition:\n  m_Name: \n{conditions}  m_DstStateMachine: {{fileID: 0}}\n  m_DstState: {{fileID: {to}}}\n  m_Solo: 0\n  m_Mute: 0\n  m_IsExit: 0\n{more}"


CONTROLLER = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n" + "".join([
    """--- !u!91 &9100000
AnimatorController:
  m_Name: Fox
  m_AnimatorParameters:
  - m_Name: Speed
    m_Type: 1
    m_DefaultFloat: 0.5
    m_DefaultInt: 0
    m_DefaultBool: 0
    m_Controller: {fileID: 9100000}
  - m_Name: Hop
    m_Type: 9
    m_DefaultFloat: 0
    m_DefaultInt: 0
    m_DefaultBool: 0
    m_Controller: {fileID: 9100000}
  m_AnimatorLayers:
  - serializedVersion: 5
    m_Name: Body
    m_StateMachine: {fileID: 100}
    m_Mask: {fileID: 0}
    m_BlendingMode: 0
    m_SyncedLayerIndex: -1
    m_DefaultWeight: 0
  - serializedVersion: 5
    m_Name: "\\u041B\\u0430\\u043F\\u044B"
    m_StateMachine: {fileID: 200}
    m_Mask: {fileID: 31900000, guid: """ + MASK_FILE + """, type: 2}
    m_BlendingMode: 0
    m_SyncedLayerIndex: -1
    m_DefaultWeight: 0.25
""",
    "--- !u!1107 &100\nAnimatorStateMachine:\n  m_Name: Body\n  m_ChildStates:\n  - serializedVersion: 1\n    m_State: {fileID: 1}\n    m_Position: {x: 1, y: 2, z: 0}\n"
    "  m_ChildStateMachines:\n  - serializedVersion: 1\n    m_StateMachine: {fileID: 101}\n    m_Position: {x: 1, y: 2, z: 0}\n  m_AnyStateTransitions:\n  - {fileID: 52}\n  m_EntryTransitions: []\n  m_DefaultState: {fileID: 1}\n",
    "--- !u!1107 &101\nAnimatorStateMachine:\n  m_Name: Air\n  m_ChildStates:\n  - serializedVersion: 1\n    m_State: {fileID: 2}\n  m_ChildStateMachines: []\n  m_AnyStateTransitions: []\n  m_EntryTransitions: []\n  m_DefaultState: {fileID: 2}\n",
    "--- !u!1107 &200\nAnimatorStateMachine:\n  m_Name: Paws\n  m_ChildStates:\n  - serializedVersion: 1\n    m_State: {fileID: 3}\n  m_ChildStateMachines: []\n  m_AnyStateTransitions: []\n  m_EntryTransitions: []\n  m_DefaultState: {fileID: 3}\n",
    state(1, "Go", "{fileID: 20600000}", (50, 51)),
    # the engine breaks a long line in two
    state(2, "Jump", f"{{fileID: {JUMP},\n    guid: {MODEL}, type: 3}}", more="  m_SpeedParameterActive: 1\n  m_SpeedParameter: Speed\n"),
    state(3, "Wave", motion(CURVES)),
    arrow(50, 2, "  - m_ConditionMode: 3\n    m_ConditionEvent: Speed\n    m_EventTreshold: 0.1\n", "  serializedVersion: 3\n  m_TransitionDuration: 0.2\n  m_TransitionOffset: 0.1\n  m_ExitTime: 0.9\n  m_HasExitTime: 1\n  m_HasFixedDuration: 0\n  m_InterruptionSource: 3\n  m_OrderedInterruption: 1\n  m_CanTransitionToSelf: 1\n"),
    arrow(51, 2).replace("m_Mute: 0", "m_Mute: 1"),
    arrow(52, 1, "  - m_ConditionMode: 1\n    m_ConditionEvent: Hop\n    m_EventTreshold: 0\n", "  m_TransitionDuration: 0.15\n  m_HasExitTime: 0\n  m_HasFixedDuration: 1\n"),
    "--- !u!206 &20600000\nBlendTree:\n  m_Name: Going\n  m_Childs:\n"
    + "".join(f"  - serializedVersion: 2\n    m_Motion: {m}\n    m_Threshold: {at}\n    m_Position: {{x: 0, y: 0}}\n    m_TimeScale: {rate}\n    m_CycleOffset: 0\n    m_DirectBlendParameter: Blend\n    m_Mirror: 0\n" for m, at, rate in [(motion(RUN), 4, 1), (motion(WALK), 1.5, 0.5), (motion(LOST), 9, 1)])
    + "  m_BlendParameter: Speed\n  m_BlendParameterY: Blend\n  m_BlendType: 0\n",
])

IMPORT = f"""fileFormatVersion: 2
guid: {MODEL}
ModelImporter:
  internalIDToNameTable: []
  animations:
    legacyGenerateAnimations: 4
    clipAnimations:
    - serializedVersion: 16
      name: Hop
      takeName: Rig|Jump
      internalID: 0
      firstFrame: 5
      lastFrame: 24
      loopTime: 0
      curves: []
    - serializedVersion: 16
      name: Other
      takeName: Rig|Other
      internalID: 77
      firstFrame: 0
      lastFrame: 10
      loopTime: 1
"""


@pytest.fixture
def game(tmp_path):
    top = tmp_path / "Assets"
    (top / "Clips").mkdir(parents=True)
    (tmp_path / "ProjectSettings").mkdir()
    (top / "Fox").mkdir()
    for name, guid in (("walk.glb", WALK), ("run.glb", RUN), ("curves.anim", CURVES)):
        (top / "Clips" / name).write_bytes(b"x")
        (top / "Clips" / f"{name}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
    (top / "Clips" / "all.fbx").write_bytes(b"x")
    (top / "Clips" / "all.fbx.meta").write_text(IMPORT, encoding="utf-8")
    (top / "paws.mask").write_text("%YAML 1.1\n--- !u!319 &31900000\nAvatarMask:\n  m_Name: paws\n  m_Mask: 0100\n  m_Elements:\n  - m_Path: \n    m_Weight: 1\n  - m_Path: hips/spine/arm\n    m_Weight: 1\n  - m_Path: hips/leg\n    m_Weight: 0\n", encoding="utf-8")
    (top / "paws.mask.meta").write_text(f"fileFormatVersion: 2\nguid: {MASK_FILE}\n", encoding="utf-8")
    path = top / "Fox" / "fox.controller"
    path.write_text(CONTROLLER, encoding="utf-8")
    return path


def test_the_whole_animator_is_read(game):
    told = engine_graph.graph(game)
    assert told["name"] == "Fox" and told["parameters"] == {"Speed": {"type": "float", "value": 0.5}, "Hop": {"type": "trigger", "value": False}}
    body, paws = told["layers"]
    assert body["weight"] == 1.0, "the first layer always counts whole, whatever its file says"
    assert [(s["name"], s.get("in")) for s in body["states"]] == [("Go", None), ("Jump", "Air")] and body["first"] == "1"
    go, jump = body["states"]
    assert [(p["at"], p["rate"], p["motion"]) for p in go["motion"]["parts"]] == [(1.5, 0.5, {"clip": "walk"}), (4.0, 1.0, {"clip": "run"}), (9.0, 1.0, {"clip": "Go"})], "in the order of their places; the lost one keeps its own"
    assert go["motion"]["blend"] == "line" and go["motion"]["x"] == "Speed"
    assert go["to"] == [{"to": "2", "share": 0.2, "offset": 0.1, "exit": 0.9, "when": [{"param": "Speed", "is": "over", "value": 0.1}], "breaks": "from,to", "ordered": True, "itself": True}], "a muted arrow is no arrow"
    assert jump["speedBy"] == "Speed" and jump["motion"] == {"clip": "Hop"}
    assert body["any"][0]["to"] == "1" and body["any"][0]["seconds"] == 0.15 and body["any"][0]["exit"] is None
    assert paws["name"] == "Лапы" and paws["weight"] == 0.25 and paws["mask"] == ["arm"]


def test_clips_know_their_file_their_stretch_and_whether_they_go_round(game):
    clips = engine_graph.graph(game)["clips"]
    assert clips["Hop"] == {"path": str(game.parents[1] / "Clips" / "all.fbx"), "clip": "Rig|Jump", "frames": [5.0, 24.0], "loop": False}
    assert clips["walk"] == {"path": str(game.parents[1] / "Clips" / "walk.glb"), "loop": True}


def test_what_cannot_be_played_is_told(game):
    notes = " ".join(engine_graph.graph(game)["notes"])
    assert "файл клипа не нашёлся" in notes and "«curves.anim»" in notes
    told = engine_graph.graph(game)
    assert told["layers"][1]["states"][0]["motion"] == {"clip": "curves"}, "it plays something: nobody may take it for a state that plays nothing"
    assert "этот клип не проверен" in told["clips"]["curves"]["gone"] and "не нашёлся" in told["clips"]["Go"]["gone"] and not told["clips"]["walk"].get("gone")


def test_an_animator_whose_every_clip_is_out_of_reach_is_refused(game):
    text = game.read_text(encoding="utf-8")
    for guid in (WALK, RUN, MODEL):
        text = text.replace(guid, CURVES)
    game.write_text(text, encoding="utf-8")
    with pytest.raises(engine_graph.NotAController, match="ни одного клипа.*curves.anim"):
        engine_graph.graph(game)


def glb(*names):
    head = json.dumps({"asset": {"version": "2.0"}, "animations": [{"name": n} for n in names]}).encode()
    head += b" " * (-len(head) % 4)
    return b"glTF" + (2).to_bytes(4, "little") + (20 + len(head)).to_bytes(4, "little") + len(head).to_bytes(4, "little") + b"JSON" + head


def test_a_clip_among_several_of_one_glb_is_known_by_its_number(game):
    clips = game.parents[1] / "Clips"
    (clips / "walk.glb").write_bytes(glb("stroll", "march", "limp"))
    text = game.read_text(encoding="utf-8")
    game.write_text(text.replace(motion(WALK), motion(WALK, engine_graph.number_of("animations/march"))), encoding="utf-8")
    told = engine_graph.graph(game)
    assert told["clips"]["march"] == {"path": str(clips / "walk.glb"), "loop": True, "clip": "march"} and told["layers"][0]["states"][0]["motion"]["parts"][0]["motion"] == {"clip": "march"}
    game.write_text(text, encoding="utf-8")
    told = engine_graph.graph(game)
    [lost] = [c for c in told["clips"].values() if c["path"].endswith("walk.glb")]
    assert "клипов 3" in lost["gone"], "a number of nobody: the first one is not taken for it"


def passage(number, to="0", machine="0", when="", leaves=0):
    conditions = f"  m_Conditions:\n{when}" if when else "  m_Conditions: []\n"
    return f"--- !u!1109 &{number}\nAnimatorTransition:\n  m_Name: \n{conditions}  m_DstStateMachine: {{fileID: {machine}}}\n  m_DstState: {{fileID: {to}}}\n  m_Solo: 0\n  m_Mute: 0\n  m_IsExit: {leaves}\n"


def test_a_machine_inside_is_entered_and_left_by_its_own_passages(game):
    """Go passes into the machine Air: there a hop is taken when Hop is set, otherwise it begins with Jump. Out of Air one lands in Land when
    the speed is high, otherwise where the layer begins."""
    def cond(name, mode=1, value=0):
        return f"  - m_ConditionMode: {mode}\n    m_ConditionEvent: {name}\n    m_EventTreshold: {value}\n"

    text = game.read_text(encoding="utf-8")
    text = text.replace(arrow(50, 2, cond("Speed", 3, 0.1))[:-1].split("  m_DstState:")[0], arrow(50, 2, cond("Speed", 3, 0.1)).split("  m_DstState:")[0].replace("m_DstStateMachine: {fileID: 0}", "m_DstStateMachine: {fileID: 101}"), 1)
    head, tail = text.split("--- !u!1101 &50\n", 1)
    text = head + "--- !u!1101 &50\n" + tail.replace("m_DstState: {fileID: 2}", "m_DstState: {fileID: 0}", 1)
    text = text.replace("  m_Name: Air\n  m_ChildStates:\n  - serializedVersion: 1\n    m_State: {fileID: 2}\n  m_ChildStateMachines: []\n  m_AnyStateTransitions: []\n  m_EntryTransitions: []\n",
                        "  m_Name: Air\n  m_ChildStates:\n  - serializedVersion: 1\n    m_State: {fileID: 2}\n  - serializedVersion: 1\n    m_State: {fileID: 4}\n  m_ChildStateMachines: []\n  m_AnyStateTransitions: []\n  m_EntryTransitions:\n  - {fileID: 60}\n")
    text = text.replace("  m_AnyStateTransitions:\n  - {fileID: 52}\n  m_EntryTransitions: []\n", "  m_AnyStateTransitions:\n  - {fileID: 52}\n  m_EntryTransitions: []\n  m_StateMachineTransitions:\n  - first: {fileID: 101}\n    second:\n    - {fileID: 61}\n")
    text = text.replace("    m_State: {fileID: 1}\n    m_Position: {x: 1, y: 2, z: 0}\n", "    m_State: {fileID: 1}\n    m_Position: {x: 1, y: 2, z: 0}\n  - serializedVersion: 1\n    m_State: {fileID: 5}\n    m_Position: {x: 1, y: 2, z: 0}\n")
    text += state(4, "Hop", motion(RUN), (53,)) + state(5, "Land", motion(WALK)) + arrow(53, 0, more="  m_HasExitTime: 1\n  m_ExitTime: 0.8\n  m_TransitionDuration: 0.1\n  m_HasFixedDuration: 1\n").replace("m_IsExit: 0", "m_IsExit: 1")
    text += passage(60, to=4, when=cond("Hop")) + passage(61, to=5, when=cond("Speed", 3, 2))
    game.write_text(text, encoding="utf-8")
    body = engine_graph.graph(game)["layers"][0]
    ways = {s["name"]: [(t["to"], [(c["param"], c["is"], c["value"]) for c in t["when"]]) for t in s["to"]] for s in body["states"]}
    assert ways["Go"] == [("4", [("Speed", "over", 0.1), ("Hop", "yes", 0.0)]), ("2", [("Speed", "over", 0.1)])], "the passage of the entry first, then the state it begins with"
    assert ways["Hop"] == [("5", [("Speed", "over", 2.0)]), ("1", [])], "out by its own passage, else to where the machine around begins"
    assert body["first"] == "1" and {s["name"]: s.get("in") for s in body["states"]} == {"Go": None, "Land": None, "Jump": "Air", "Hop": "Air"}


def test_a_layer_begins_where_its_entry_leads_at_the_first_values(game):
    text = game.read_text(encoding="utf-8")
    whole = "  m_AnyStateTransitions:\n  - {fileID: 52}\n  m_EntryTransitions: []\n"
    for limit, first in ((0.4, "2"), (0.9, "1")):
        cond = f"  - m_ConditionMode: 3\n    m_ConditionEvent: Speed\n    m_EventTreshold: {limit}\n"
        game.write_text(text.replace(whole, whole.replace(" []", "\n  - {fileID: 60}")) + passage(60, machine="101", when=cond), encoding="utf-8")
        assert engine_graph.graph(game)["layers"][0]["first"] == first, f"Speed is 0.5, the passage asks for more than {limit}"


def test_machines_that_lead_into_one_another_do_not_hang_the_reading(game):
    text = game.read_text(encoding="utf-8").replace("  m_EntryTransitions: []\n", "  m_EntryTransitions:\n  - {fileID: 60}\n", 2)
    game.write_text(text + passage(60, machine="101"), encoding="utf-8")
    assert engine_graph.graph(game)["layers"][0]["states"]


def test_the_number_of_a_clip_is_the_one_of_the_engine():
    assert engine_graph.number_of("mixamo.com") == "-203655887218126122"  # the number every animator with a clip of that library holds


@pytest.mark.parametrize("name, text, says", [
    ("a.controller", "\x00\x01binary", "двоично"),
    ("a.controller", "%YAML 1.1\n--- !u!319 &1\nAvatarMask:\n  m_Name: x\n", "не аниматор"),
    ("a.overrideController", "%YAML 1.1\n", "подменяет клипы"),
    ("a.prefab", "%YAML 1.1\n", "нужен файл контроллера"),
])
def test_another_file_is_refused_in_words(tmp_path, name, text, says):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    with pytest.raises(engine_graph.NotAController, match=says):
        engine_graph.graph(path)
