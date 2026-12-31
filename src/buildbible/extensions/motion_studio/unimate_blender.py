"""Blender side of the UniMate engine (V-116, from the game Bible's UniMate-B3D bridge). Runs in Blender only.

``blender -b --factory-startup --python unimate_blender.py -- --request <file>``. The request names an action:

- ``check``: open the character (GLB, FBX or .blend) and export its deform skeleton and ground the way the
  UniMate-B3D add-on does (``export_skeleton``, ``export_ground``), with the checkpoint's joint limit;
- ``apply``: open the same character again, put the generated motion on its rig as one new Action
  (``apply_result``) and export the animated character as GLB (other formats come from the export step).

Only the job's own copy of the character is opened; nothing is saved over it. The add-on is imported from the
UniMate-B3D folder named in the request.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import traceback
from pathlib import Path


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temporary.replace(target)


def _open(path, normalize_axes):
    import bpy
    path = Path(path)
    kind = path.suffix.lower()
    if kind == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if kind in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=str(path))
        elif kind == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(path))
        else:
            raise ValueError("Персонаж для UniMate — GLB, FBX или .blend")
    rigs = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    if len(rigs) != 1:
        raise ValueError(f"Нужен один риг, а в файле арматур: {len(rigs)}")
    rig = rigs[0]
    # an action of the source does not belong to the new motion; imported NLA strips would make the add-on
    # refuse the rig
    if rig.animation_data:
        rig.animation_data_clear()
    if normalize_axes:
        bpy.ops.object.select_all(action="DESELECT")
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        bpy.context.view_layer.update()
    _fix_mesh_units(rig)
    return rig


def _fix_mesh_units(rig):
    """A skinned mesh tens of times larger than its armature is a centimetre/metre mix-up of an export:
    scale its vertices back in this copy so the add-on's collision capsules fit the body."""
    import bpy
    import numpy as np
    heads = np.asarray([tuple(bone.head_local) for bone in rig.data.bones], dtype=float)
    span = float(np.linalg.norm(np.ptp(heads, axis=0))) if len(heads) else 0.0
    if span < 1e-5:
        return
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or obj.find_armature() != rig or not obj.data.vertices:
            continue
        to_rig = rig.matrix_world.inverted() @ obj.matrix_world
        points = np.asarray([tuple(to_rig @ v.co) for v in obj.data.vertices], dtype=float)
        ratio = float(np.quantile(np.linalg.norm(points, axis=1), .98) / span)
        if ratio <= 10:
            continue
        factor = 10.0 ** -round(math.log10(ratio))
        if not 0.0001 <= factor < 1 or ratio * factor > 5:
            raise ValueError(f"{obj.name}: размер сетки не совпадает с ригом; подготовьте совместимую копию")
        blocks = obj.data.shape_keys.key_blocks if obj.data.shape_keys else None
        for point in ([p for block in blocks for p in block.data] if blocks else obj.data.vertices):
            point.co *= factor


def _addon(b3d):
    addon = Path(b3d) / "addon"
    if not (addon / "unimate_motion" / "rig.py").is_file():
        raise ValueError(f"Нет надстройки UniMate-B3D: {addon}")
    sys.dont_write_bytecode = True  # nothing is written into the installation
    sys.path.insert(0, str(addon))
    from unimate_motion import rig as module
    if not hasattr(module, "whole_export"):  # the add-on itself exports the rig once more before a motion is put on it
        module.whole_export = module.export_skeleton
        module.export_skeleton = lambda rig, *how: true_ends(module.whole_export(rig, *how), skin_of(rig), module.signature)
    return module


_SKIN = {}


def skin_of(rig):
    """The vertices every bone leads the most, in the frame of the export."""
    import bpy
    import numpy as np
    if rig.name in _SKIN:
        return _SKIN[rig.name]
    points = {}
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or obj.find_armature() != rig:
            continue
        groups, place = {g.index: g.name for g in obj.vertex_groups}, np.asarray(obj.matrix_world)
        for v in obj.data.vertices:
            led = max(((g.weight, g.group) for g in v.groups if g.group in groups), default=(0, None))
            if led[0] >= .3:
                points.setdefault(groups[led[1]], []).append(place[:3, :3] @ v.co + place[:3, 3])
    _SKIN[rig.name] = {name: np.asarray(at, dtype=float) for name, at in points.items()}
    return _SKIN[rig.name]


def true_ends(skeleton, skin, sign):
    """The last bone of a chain has no joint to end at, and a GLB does not say how long it is: the import gives it a
    length of its own, a head of eight metres. The model takes such an end for a part of the body and sees a monster, so
    an end that lies far past the skin of its bone is put where the skin ends."""
    import numpy as np
    heads, parents = np.asarray(skeleton["heads"], dtype=float), skeleton["parents"]
    real = [j for j, name in enumerate(skeleton["bone_names"]) if name]
    longest = max((float(np.linalg.norm(heads[j] - heads[parents[j]])) for j in real if parents[j] >= 0), default=0.0)
    moved = False
    for j, name in enumerate(skeleton["bone_names"]):
        if name:
            continue
        bone = parents[j]
        head, on = heads[bone], skin.get(skeleton["bone_names"][bone])
        before = head - heads[parents[bone]] if parents[bone] >= 0 else np.zeros(3)
        away = on - head if on is not None and len(on) >= 4 else None
        far = 2 * float(np.linalg.norm(away, axis=1).max()) if away is not None else 1.5 * longest
        if np.linalg.norm(heads[j] - head) <= far or far <= 0:
            continue
        way = away.mean(0) if away is not None else before
        if np.linalg.norm(way) < 1e-3 * far:
            way = before
        size = float(np.linalg.norm(way))
        if size < 1e-6:
            continue
        way = way / size
        end = float(np.quantile(away @ way, .95)) if away is not None else size / 2
        skeleton["heads"][j] = (head + way * max(end, .02 * far)).tolist()
        moved = True
    if moved:
        skeleton["signature"] = sign(skeleton)
    return skeleton


AXES = {"-Y": (0, -1), "Y": (0, 1), "X": (1, 0), "-X": (-1, 0)}


def facing(skeleton):
    """Where the rig faces, from its feet: the toes lie ahead of the ankles. None without feet with toes."""
    heads, parents = skeleton["heads"], skeleton["parents"]
    sums = [0.0, 0.0]
    for foot in skeleton.get("foot_profiles") or []:
        joint = foot["joint"]
        for child, parent in enumerate(parents):
            if parent == joint:
                sums[0] += heads[child][0] - heads[joint][0]
                sums[1] += heads[child][1] - heads[joint][1]
    if abs(sums[0]) + abs(sums[1]) < 1e-6:
        return None
    return max(AXES, key=lambda axis: AXES[axis][0] * sums[0] + AXES[axis][1] * sums[1])


# What a rig bigger than the model may do without, the least of a body's movement first: a face plays its own track,
# ears and hair are moved by physics, fingers are posed apart.
SPARE = (
    ("вспомогательные кости", r"twist|roll|helper|corrective|muscle|grip|prop|socket|weapon|attach"),
    ("лицо", r"face|jaw|tongue|teeth|tooth|(?:eye)?brow|(?:eye)?lid|lash|eye|pupil|lip|mouth|cheek|nose|nostril|chin|whisker"),
    ("уши, волосы, одежда", r"ear|hair|bang|pony|braid|skirt|cloth|coat|cape|scarf|belt|strap|breast|jiggle|physics|spring"),
    ("пальцы", r"finger|thumb|index|middle|ring|pinky|little"),
)
# These name a finger only where nothing says another place: «Spine_Middle» carries the whole upper body.
PLACES = re.compile(r"spine|back|torso|chest|body|pelvis|hips?|waist|neck|head|shoulder|arm|leg|tail|wing")


def words(name):
    return re.sub(r"[^a-z]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower()).split()


def spare(name, title, pattern):
    """Whether a bone is of the kind the model may do without."""
    own = words(name)
    if title == "пальцы" and any(PLACES.fullmatch(w) for w in own) and not {"finger", "fingers", "thumb"} & set(own):
        return False
    return any(re.fullmatch(f"(?:{pattern})s?", w) for w in own)


def fit(rig, export, high, tips):
    """The skeleton for the model, without the parts it has no room for. Those bones stay in the character and keep
    their rest under the bone that carries them. → (skeleton, tips, names of the bones left out, what they are)."""
    skeleton, out, what = export(tips), [], []
    for title, pattern in SPARE:
        if len(skeleton["parents"]) <= high:
            break
        own = [b.name for b in rig.data.bones if b.use_deform and spare(b.name, title, pattern)]
        if own:
            leave_out(rig, own)
            out += own
            what.append(title)
            skeleton = export(tips)
    if len(skeleton["parents"]) > high and tips:
        tips = False
        what.append("концевые точки")
        skeleton = export(tips)
    return skeleton, tips, out, what


def leave_out(rig, names):
    for name in names:
        rig.data.bones[name].use_deform = False


def check(request):
    rig_module = _addon(request["b3d"])
    rig = _open(request["source"], request.get("normalize_axes", True))
    forward, low, high = request["forward"], request["limit"]["min"], request["limit"]["max"]
    skeleton, tips, out, what = fit(rig, lambda ends: rig_module.export_skeleton(rig, "-Y" if forward == "auto" else forward, ends),
                                    high, request["tips"])
    if forward == "auto":  # each character file may face its own way; the model needs to know which
        forward = facing(skeleton) or "-Y"
        if forward != "-Y":
            skeleton = rig_module.export_skeleton(rig, forward, tips)
    ground = rig_module.export_ground(rig, skeleton) if request.get("cleanup") else None
    count = len(skeleton["parents"])
    warnings = []
    if not low <= count <= high:
        warnings.append(f"Модель UniMate принимает {low}–{high} суставов, а этот риг даёт {count}")
    elif what:
        warnings.append(f"Риг больше, чем берёт модель, поэтому без движения остались: {', '.join(what)}")
    if not skeleton["collision_capsules"]:
        warnings.append("Капсулы тела по весам не построились: проверка самопересечений будет неполной")
    if request.get("cleanup") and not skeleton["foot_profiles"]:
        warnings.append("Не найдены кости стоп или лап: опора будет проверена не полностью")
    return dict(compatible=low <= count <= high, joints=count, root_bone=skeleton["bone_names"][0], forward=forward,
                tips=tips, left_out=out, deform_bones=sum(b.use_deform for b in rig.data.bones), warnings=warnings,
                skeleton=skeleton, ground=ground)


def apply(request):
    import bpy
    import numpy as np
    rig_module = _addon(request["b3d"])
    rig = _open(request["source"], request.get("normalize_axes", True))
    leave_out(rig, request.get("left_out") or [])
    skeleton = rig_module.export_skeleton(rig, request["forward"], request["tips"])
    if skeleton["signature"] != request["signature"]:
        raise ValueError("Риг открылся не таким, каким его проверяли: запустите заново")
    source = Path(request["motion"])
    fixed_motion = source.with_name("motion-applied.npz")
    with np.load(source, allow_pickle=False) as data:
        rotations = np.asarray(data["rotations"], dtype=np.float64)
        positions = np.asarray(data["positions"], dtype=np.float64)
        if not np.isfinite(rotations).all() or not np.isfinite(positions).all():
            raise ValueError("В движении нечисловые повороты или позиции")
        # the nearest proper rotations: cleanup may leave matrices a little off; too far off is refused
        u, _, vt = np.linalg.svd(rotations)
        projected = u @ vt
        flipped = np.linalg.det(projected) < 0
        if flipped.any():
            u[flipped, :, -1] *= -1
            projected = u @ vt
        correction = float(np.max(np.abs(projected - rotations)))
        if correction > .25:
            raise ValueError(f"Матрицы движения слишком искажены, чтобы наложить их на риг ({correction:.3f})")
        # the generated root path stays; the other joints follow from fixed rest offsets, so bones keep length
        rest = np.asarray(skeleton["heads"], dtype=np.float64)
        parents = skeleton["parents"]
        fixed = np.empty_like(positions)
        fixed[:, 0] = positions[:, 0]
        for joint, parent in enumerate(parents[1:], 1):
            fixed[:, joint] = fixed[:, parent] + np.einsum("tij,j->ti", projected[:, parent], rest[joint] - rest[parent])
        values = {name: data[name] for name in data.files}
        values.update(positions=fixed, rotations=projected)
        fps = float(data["fps"])
    with fixed_motion.open("wb") as handle:
        np.savez_compressed(handle, **values)
    scene = bpy.context.scene
    # one key per generated frame: at the factory 24 fps a 30 fps motion lands on fractional frames
    # and the GLB is resampled; its time stays right, but frame counts no longer match the take
    scene.render.fps, scene.render.fps_base = max(1, round(fps)), round(fps) / fps if fps > 0 else 1.0
    scene.frame_start, scene.frame_end = 1, len(fixed)
    action = rig_module.apply_result(rig, skeleton, fixed_motion, 1, scene)
    for name in request.get("left_out") or []:
        rig.data.bones[name].use_deform = True
    for other in list(bpy.data.actions):
        if other != action:
            bpy.data.actions.remove(other, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in [rig] + [o for o in scene.objects if o.type == "MESH" and o.find_armature() == rig]:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = rig
    output = Path(request["output"])
    output.mkdir(parents=True, exist_ok=True)
    glb = output / "motion.glb"
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", use_selection=True, export_animations=True)
    if not glb.is_file():
        raise RuntimeError("Экспорт не создал GLB")
    return dict(action=action.name, frames=int(len(fixed)), rotation_correction=correction)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    request = _read(args.request)
    try:
        result = {"check": check, "apply": apply}[request["action"]](request)
        _write(request["report"], dict(state="completed", **result))
        return 0
    except Exception as exc:  # the report carries the reason to the Studio; the log keeps the trace
        traceback.print_exc()
        _write(request["report"], dict(state="failed", reason=str(exc)[:1600]))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
