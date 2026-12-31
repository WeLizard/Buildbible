"""Convert a portable Ajian Motion v6.3.1 track to a BuildBible retarget source."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .glb_utils import write_skeleton_glb
from .skeleton import Skeleton


PROCEDURAL_GESTURE_WARNING = "В процедурном жесте пальцы сохраняют локальную позу первого кадра."


# Ajian's portable names, their anatomical parents, and exchange skeleton names.
_BONES = {
    "hips": (None, "Hips"),
    "spine": ("hips", "Spine"),
    "chest": ("spine", "Chest"),
    "neck": ("chest", "Neck"),
    "head": ("neck", "Head"),
}
_FINGER_BONES = set()
for _side in ("left", "right"):
    for _name, _parent, _output in (
        ("Shoulder", "chest", "Shoulder"),
        ("UpperArm", _side + "Shoulder", "Arm"),
        ("LowerArm", _side + "UpperArm", "ForeArm"),
        ("Hand", _side + "LowerArm", "Hand"),
        ("UpperLeg", "hips", "UpLeg"),
        ("LowerLeg", _side + "UpperLeg", "Leg"),
        ("Foot", _side + "LowerLeg", "Foot"),
        ("Toes", _side + "Foot", "ToeBase"),
    ):
        _BONES[_side + _name] = (_parent, _side.title() + _output)
    for _finger, _segments in (
        ("Thumb", ("Metacarpal", "Proximal", "Distal")),
        *((name, ("Proximal", "Intermediate", "Distal")) for name in ("Index", "Middle", "Ring", "Little")),
    ):
        _parent = _side + "Hand"
        _output = _side.title() + "Hand" + ("Pinky" if _finger == "Little" else _finger)
        for _number, _segment in enumerate(_segments, 1):
            _name = _side + _finger + _segment
            _BONES[_name] = (_parent, _output + str(_number))
            _FINGER_BONES.add(_name)
            _parent = _name

_POSITION_BASIS = np.array([-1.0, 1.0, 1.0])
_QUATERNION_BASIS = np.array([1.0, -1.0, -1.0, 1.0])
_CONJUGATE = np.array([-1.0, -1.0, -1.0, 1.0])
_FLOAT32_MAX = np.finfo(np.float32).max


def _numbers(value: object, field: str) -> np.ndarray:
    try:
        raw = np.asarray(value, dtype=object)
        if any(type(number) not in (int, float) for number in raw.flat):
            raise ValueError
        data = np.asarray(raw, dtype=float)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(f"Ajian: {field} — ожидаются числа") from error
    if not np.isfinite(data).all():
        raise ValueError(f"Ajian: {field} — есть NaN или бесконечность")
    return data


def _unit(values: np.ndarray, field: str) -> np.ndarray:
    # Scaling first prevents the norm from overflowing on invalidly large input.
    scale = np.abs(values).max(axis=-1, keepdims=True)
    if np.any(scale < 1e-12):
        raise ValueError(f"Ajian: {field} — нулевой кватернион")
    scaled = values / scale
    return scaled / np.linalg.norm(scaled, axis=-1, keepdims=True)


def _multiply(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    u, v = a[..., :3], b[..., :3]
    s, t = a[..., 3:], b[..., 3:]
    return np.concatenate((s * v + t * u + np.cross(u, v), s * t - np.sum(u * v, axis=-1, keepdims=True)), axis=-1)


def _names(rig: dict) -> list[str]:
    names = rig.get("names")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError("Ajian: в риге нет списка имён костей")
    missing = _BONES.keys() - set(names)
    if missing:
        raise ValueError("Ajian: в риге нет обязательных костей " + ", ".join(sorted(missing)))
    if len(names) != len(_BONES):
        raise ValueError("Ajian: в риге есть лишние или повторяющиеся имена костей")
    return names


def _rig(rig: dict) -> tuple[Skeleton, list[int], np.ndarray, np.ndarray]:
    names, ids = _names(rig), rig.get("ids")
    if (
        not isinstance(ids, list)
        or len(ids) != len(names)
        or not all(type(joint) is int and joint > 0 for joint in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("Ajian: неверные индексы костей")
    name_to_id = dict(zip(names, ids))
    order = [names.index("hips"), *(column for column, name in enumerate(names) if name != "hips")]
    bone_ids = [ids[column] for column in order]
    index = {joint: column for column, joint in enumerate(bone_ids)}
    parents, rest, bind = (rig.get(key) for key in ("parent", "rest", "bind"))
    if any(not isinstance(table, list) or len(table) <= max(ids) for table in (parents, rest, bind)):
        raise ValueError("Ajian: неполные разреженные таблицы parent, rest или bind")

    parent_ids = []
    bone_names = []
    for column, joint in zip(order, bone_ids):
        name = names[column]
        expected_parent, output = _BONES[name]
        parent = parents[joint]
        if type(parent) is not int or (
            parent not in (0, -1) if expected_parent is None else parent != name_to_id[expected_parent]
        ):
            raise ValueError(f"Ajian: неверный родитель кости {name}")
        parent_ids.append(parent)
        bone_names.append(output)

    rest_positions = _numbers([rest[joint] for joint in bone_ids], "rest")
    if rest_positions.shape != (len(names), 3) or np.any(np.abs(rest_positions) > _FLOAT32_MAX / 2):
        raise ValueError("Ajian: неверные координаты позы покоя")
    rest_positions *= _POSITION_BASIS
    offsets = rest_positions.copy()
    glb_parents = [index.get(parent, -1) for parent in parent_ids]
    offsets[1:] -= rest_positions[glb_parents[1:]]
    if np.any(np.linalg.norm(offsets[1:], axis=-1) < 1e-6):
        raise ValueError("Ajian: в позе покоя есть кость нулевой длины")

    local_binds = _numbers([bind[joint] for joint in bone_ids], "bind")
    above_binds = _numbers(
        [bind[parent] if parent >= 0 else [0, 0, 0, 1] for parent in parent_ids], "bind родителей"
    )
    if local_binds.shape != (len(names), 4) or above_binds.shape != local_binds.shape:
        raise ValueError("Ajian: неверные кватернионы bind")
    skeleton = Skeleton(
        key="ajian-6.3.1",
        names=bone_names,
        parents=glb_parents,
        offsets=offsets,
        hips=(0,),
        end_effectors=(bone_names.index("LeftFoot"), bone_names.index("RightFoot")),
    )
    return skeleton, order, _unit(above_binds, "bind родителей"), _unit(local_binds, "bind") * _CONJUGATE


def _pose_rows(track: dict, joints: int) -> list[list]:
    poses = track.get("poses")
    width = 3 + joints * 4
    if not isinstance(poses, list) or len(poses) < 2 or any(
        not isinstance(row, list) or len(row) != width for row in poses
    ):
        raise ValueError(f"Ajian: нужны минимум два кадра по {width} числа")
    return poses


def prepare_gesture(track: dict, rig: dict) -> dict:
    """Copy the portable poses and let the scene's fingers follow their wrists."""
    names = _names(rig)
    poses = _pose_rows(track, len(names))
    # Ajian's scene composer turns the wrist while holding the fingers' world
    # orientations. Keep the initial local grip so the fingers follow the hand.
    starts = [3 + 4 * column for column, name in enumerate(names) if name in _FINGER_BONES]
    grip = [(start, poses[0][start:start + 4]) for start in starts]
    prepared = [row.copy() for row in poses]
    for row in prepared[1:]:
        for start, quat in grip:
            row[start:start + 4] = quat
    return {**track, "poses": prepared}


def convert(track: dict, rig: dict, target: Path, label: str) -> dict:
    """Write all endpoint-inclusive pose samples and report names in the resulting GLB."""
    skeleton, order, parent_bind, inverse_bind = _rig(rig)
    duration = track.get("duration")
    if type(duration) not in (int, float) or not 0.1 <= duration <= 30:
        raise ValueError("Ajian: длительность должна быть от 0,1 до 30 секунд")
    joints = len(order)
    poses = _numbers(_pose_rows(track, joints), "poses")
    if np.any(np.abs(poses[:, :3]) > _FLOAT32_MAX):
        raise ValueError("Ajian: координаты таза выходят за диапазон GLB")

    roots = poses[:, :3] * _POSITION_BASIS
    source = _unit(poses[:, 3:].reshape(-1, joints, 4)[:, order], "poses")
    # Ajian FK uses D_parent * B_parent * Q * inverse(B_joint) with offsets
    # in the common rest basis. In GLB the local turn is the last three factors.
    rotations = _unit(_multiply(_multiply(parent_bind, source), inverse_bind), "poses")
    # glTF/BuildBible +X points to the actor's left. Reflect X in positions
    # and conjugate rotation matrices by the same reflection (quaternion is axial).
    rotations *= _QUATERNION_BASIS
    flips = np.sum(rotations[1:] * rotations[:-1], axis=-1) < 0
    rotations[1:] *= np.where(np.logical_xor.accumulate(flips, axis=0), -1.0, 1.0)[..., None]

    fps = (len(poses) - 1) / duration
    write_skeleton_glb(target, roots, rotations, skeleton, fps=fps, clip_name=label, root_rest=True)
    warnings = []
    if track.get("props") or track.get("kitchen"):
        warnings.append("Траектории предметов остались в исходном JSON Ajian.")
    return {
        "fps": fps,
        "frames": len(poses),
        "duration": float(duration),
        "bone_map": {rig["names"][column]: name for column, name in zip(order, skeleton.names)},
        "warnings": warnings,
    }
