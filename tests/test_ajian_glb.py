from math import sqrt

import numpy as np
import pytest

from buildbible.extensions.motion_studio import ajian_glb, glb_utils


@pytest.fixture
def portable_rig():
    # Build an original test rig. The sparse indices address the rig tables;
    # frame columns deliberately use neither index order nor ancestry order.
    joints = [
        (1, "hips", 0, (0, .95, 0)),
        (2, "spine", 1, (0, 1.07, 0)),
        (3, "chest", 2, (0, 1.27, 0)),
        (4, "neck", 3, (0, 1.43, 0)),
        (5, "head", 4, (0, 1.55, .02)),
    ]
    for side, sign, arm, leg in (("left", -1, 6, 69), ("right", 1, 32, 83)):
        joints.extend([
            (arm, side + "Shoulder", 3, (sign * .05, 1.4, 0)),
            (arm + 1, side + "UpperArm", arm, (sign * .17, 1.4, 0)),
            (arm + 2, side + "LowerArm", arm + 1, (sign * .43, 1.4, 0)),
            (arm + 3, side + "Hand", arm + 2, (sign * .68, 1.4, 0)),
            (leg, side + "UpperLeg", 1, (sign * .09, .92, 0)),
            (leg + 1, side + "LowerLeg", leg, (sign * .09, .5, .01)),
            (leg + 2, side + "Foot", leg + 1, (sign * .09, .09, 0)),
            (leg + 3, side + "Toes", leg + 2, (sign * .09, .02, .12)),
        ])
        for digit, finger in enumerate(("Index", "Middle", "Ring", "Little", "Thumb")):
            segments = ("Proximal", "Intermediate", "Distal") if finger != "Thumb" else (
                "Metacarpal", "Proximal", "Distal"
            )
            joint = arm + 4 + 3 * digit
            for i, segment in enumerate(segments):
                joints.append((
                    joint + i, side + finger + segment, arm + 3 if i == 0 else joint + i - 1,
                    (sign * (.71 + .02 * i), 1.39, .03 - .015 * digit),
                ))
    ids, names = [], []
    parents, rest, bind = [None] * 87, [None] * 87, [None] * 87
    bind[0] = [0, 0, 0, 1]
    for joint, name, parent, position in reversed(joints):
        ids.append(joint)
        names.append(name)
        parents[joint], rest[joint], bind[joint] = parent, list(position), [0, 0, 0, 1]
    return {"ids": ids, "names": names, "parent": parents, "rest": rest, "bind": bind}


def _pose(rig, root=(0, .95, 0), **turns):
    return [*root, *(value for name in rig["names"] for value in turns.get(name, (0, 0, 0, 1)))]


def _track(doc, binary, name, path):
    node = next(i for i, item in enumerate(doc["nodes"]) if item["name"] == name)
    anim = doc["animations"][0]
    channel = next(ch for ch in anim["channels"] if ch["target"] == {"node": node, "path": path})
    sampler = anim["samplers"][channel["sampler"]]
    return glb_utils.read_accessor(doc, binary, sampler["output"])


def test_asymmetric_motion_preserves_side_rest_units_and_endpoint(portable_rig, tmp_path):
    h = sqrt(.5)
    poses = [
        _pose(portable_rig),
        _pose(portable_rig, (.12, .97, .34), rightLowerArm=(0, 0, 2 * h, 2 * h),
              rightIndexProximal=(0, h, 0, h)),
        _pose(portable_rig, (.12, .97, .34), rightLowerArm=(0, 0, -h, -h),
              rightIndexProximal=(0, -h, 0, -h)),
    ]
    target = tmp_path / "source.glb"
    report = ajian_glb.convert(
        {"poses": poses, "duration": .41, "props": {"cup": {}}}, portable_rig, target, "Right wave"
    )
    assert report["frames"] == 3
    assert report["fps"] == pytest.approx(2 / .41)
    assert report["duration"] == .41
    assert report["bone_map"]["rightThumbMetacarpal"] == "RightHandThumb1"
    assert report["bone_map"]["leftLittleDistal"] == "LeftHandPinky3"
    assert len(report["bone_map"]) == 51
    assert "предметов" in report["warnings"][0]

    doc, binary = glb_utils.split_glb(target.read_bytes())
    assert doc["animations"][0]["name"] == "Right wave"
    assert doc["nodes"][0]["name"] == "Hips"
    assert doc["nodes"][0]["translation"] == pytest.approx([0, .95, 0])
    positions, skeleton, duration = glb_utils.sample_glb_skeleton_positions(target, fps=report["fps"])
    assert duration == pytest.approx(.41)
    assert positions[:, skeleton.names.index("RightHand"), :] == pytest.approx(np.array([
        [-.68, 1.4, 0], [-.55, 1.67, .34], [-.55, 1.67, .34],
    ]))
    assert positions[:, skeleton.names.index("LeftHand"), :] == pytest.approx(np.array([
        [.68, 1.4, 0], [.56, 1.42, .34], [.56, 1.42, .34],
    ]))
    right_index = _track(doc, binary, "RightHandIndex1", "rotation")
    assert right_index[1] == pytest.approx([0, -h, 0, h])
    assert right_index[2] == pytest.approx(right_index[1])
    assert np.linalg.norm(right_index, axis=1) == pytest.approx(np.ones(3))
    assert _track(doc, binary, "LeftHandIndex1", "rotation")[1] == pytest.approx([0, 0, 0, 1])


def test_nonidentity_bind_is_transferred_in_parent_and_joint_order(portable_rig, tmp_path):
    h = sqrt(.5)
    forearm = portable_rig["ids"][portable_rig["names"].index("rightLowerArm")]
    portable_rig["bind"][forearm] = [0, 0, h, h]
    pose = _pose(portable_rig, rightLowerArm=(h, 0, 0, h))
    target = tmp_path / "turn.glb"
    ajian_glb.convert({"poses": [pose, pose], "duration": 1}, portable_rig, target, "Turns")
    doc, binary = glb_utils.split_glb(target.read_bytes())
    assert _track(doc, binary, "RightForeArm", "rotation")[0] == pytest.approx([.5, -.5, .5, .5])
    assert _track(doc, binary, "RightHand", "rotation")[0] == pytest.approx([0, 0, -h, h])


def test_missing_wrist_is_refused_before_export(portable_rig, tmp_path):
    column = portable_rig["names"].index("rightHand")
    portable_rig["names"].pop(column)
    portable_rig["ids"].pop(column)
    target = tmp_path / "invalid.glb"
    pose = _pose(portable_rig)
    with pytest.raises(ValueError, match="обязательных костей rightHand"):
        ajian_glb.convert({"poses": [pose, pose], "duration": 1}, portable_rig, target, "Invalid")
    assert not target.exists()


def test_sparse_parent_gap_is_refused_before_export(portable_rig, tmp_path):
    joint = portable_rig["ids"][portable_rig["names"].index("rightHand")]
    portable_rig["parent"][joint] = 31
    target = tmp_path / "invalid.glb"
    pose = _pose(portable_rig)
    with pytest.raises(ValueError, match="родитель кости rightHand"):
        ajian_glb.convert({"poses": [pose, pose], "duration": 1}, portable_rig, target, "Invalid")
    assert not target.exists()


@pytest.mark.parametrize(("invalid", "error"), [
    (float("nan"), "NaN"),
    ("1", "числа"),
    (True, "числа"),
    (0, "нулевой кватернион"),
])
def test_bad_pose_sample_is_refused(portable_rig, tmp_path, invalid, error):
    target = tmp_path / "invalid.glb"
    pose = _pose(portable_rig)
    bad = pose.copy()
    bad[6] = invalid
    with pytest.raises(ValueError, match=error):
        ajian_glb.convert({"poses": [pose, bad], "duration": 1}, portable_rig, target, "Invalid")
    assert not target.exists()


def test_procedural_gesture_retains_initial_local_grip_only_for_fingers(portable_rig, tmp_path):
    h = sqrt(.5)
    first = _pose(portable_rig, leftLittleDistal=(0, h, 0, h), rightIndexProximal=(h, 0, 0, h))
    last = _pose(portable_rig, leftLittleDistal=(h, 0, 0, h), rightIndexProximal=(0, h, 0, h),
                 rightHand=(0, 0, h, h))
    track = {"poses": [first.copy(), last.copy()], "duration": .5}
    gesture_path = tmp_path / "gesture.glb"
    portable = ajian_glb.prepare_gesture(track, portable_rig)
    ajian_glb.convert(portable, portable_rig, gesture_path, "Gesture")
    assert track["poses"] == [first, last]
    assert portable["duration"] == track["duration"]
    assert portable["poses"][0] == first

    doc, binary = glb_utils.split_glb(gesture_path.read_bytes())
    for name in ("RightHandIndex1", "LeftHandPinky3"):
        samples = _track(doc, binary, name, "rotation")
        assert samples[1] == pytest.approx(samples[0])
    assert _track(doc, binary, "RightHand", "rotation")[1] == pytest.approx([0, 0, -h, h])

    original_path = tmp_path / "original.glb"
    report = ajian_glb.convert(track, portable_rig, original_path, "Original")
    doc, binary = glb_utils.split_glb(original_path.read_bytes())
    assert report["warnings"] == []
    assert _track(doc, binary, "RightHandIndex1", "rotation")[1] == pytest.approx([0, -h, 0, h])
    assert _track(doc, binary, "LeftHandPinky3", "rotation")[1] == pytest.approx([h, 0, 0, h])
