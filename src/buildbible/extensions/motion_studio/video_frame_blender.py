"""Blender side of «Кадр для видеорецепта»: strict orthographic views of a rigged character, one picture per panel.

Run as ``blender -b --factory-startup --python-exit-code 1 --python video_frame_blender.py -- --request <json>``.
The request names the character file, the panels (view, width, height), the frame margin and the output folder.
Every panel gets the same scale; the background is neutral grey (#808080). The report lists the character's facing,
its bounds, each panel's camera and, for a guide, where the rig's joints land on each panel (x-ray: a joint behind
the body is still drawn). The BuildBible side glues the panels and draws the guide (``video_frame.py``).

Ported from the game project's studio browser capture (V-116, item 8, 2026-12-19).
"""
import argparse
import json
import math
import re
import sys
import traceback
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

CHAINS = {"leftArm": ["LeftArm", "LeftForeArm", "LeftHand"], "rightArm": ["RightArm", "RightForeArm", "RightHand"],
          "leftLeg": ["LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToeBase"],
          "rightLeg": ["RightUpLeg", "RightLeg", "RightFoot", "RightToeBase"],
          "spine": ["Hips", "Spine", "Spine1", "Spine2", "Neck", "Head"]}
GREY = 0.21586  # linear value of sRGB 0.5, so the background is #808080 under the Standard view


def _norm(name):
    return re.sub(r"[.\s_-]", "", re.sub(r"^.*[|:]", "", name)).lower()


def _open(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    suffix = path.suffix.lower()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif suffix == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        raise ValueError("Нужен персонаж в GLB, GLTF, FBX или .blend")
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    if len(arms) > 1:
        raise ValueError("В файле несколько скелетов: нужен один персонаж")
    arm = arms[0] if arms else None
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if arm:  # the importer adds bone-shape objects; only meshes that follow the rig are the character
        bound = [o for o in meshes if o.find_armature() == arm or o.parent == arm]
        meshes = bound or meshes
        arm.data.pose_position = "REST"
    for obj in list(bpy.context.scene.objects):
        if obj not in meshes and obj != arm:
            bpy.data.objects.remove(obj, do_unlink=True)
    if not meshes:
        raise ValueError("В модели нет видимой геометрии")
    return arm, meshes


def _bounds(meshes):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    lo, hi = Vector((math.inf,) * 3), Vector((-math.inf,) * 3)
    for obj in meshes:
        ev = obj.evaluated_get(depsgraph)
        mesh = ev.to_mesh()
        try:
            for v in mesh.vertices:
                co = ev.matrix_world @ v.co
                lo = Vector(map(min, lo, co))
                hi = Vector(map(max, hi, co))
        finally:
            ev.to_mesh_clear()
    if not all(math.isfinite(c) for c in (*lo, *hi)):
        raise ValueError("В модели нет видимой геометрии")
    return lo, hi


def _bones(arm):
    found = {}
    if arm:
        for bone in arm.data.bones:
            found.setdefault(_norm(bone.name), []).append(bone)
    return found


def _facing(arm, bones):
    """Horizontal direction from the ankles to the toes; the glTF convention (-Y in Blender) when the rig has no feet."""
    total = Vector((0, 0, 0))
    for side in ("left", "right"):
        foot = (bones.get(side + "foot") or [None])[0]
        if foot is None:
            continue
        toe = (bones.get(side + "toebase") or [None])[0]
        tip = toe.head_local if toe else foot.tail_local
        total += arm.matrix_world.to_3x3() @ (tip - foot.head_local)
    total.z = 0
    if total.length < 1e-6:
        return Vector((0, -1, 0)), "-Y (по умолчанию: у рига не нашлось стоп)"
    axes = {"-Y": Vector((0, -1, 0)), "Y": Vector((0, 1, 0)), "X": Vector((1, 0, 0)), "-X": Vector((-1, 0, 0))}
    name = max(axes, key=lambda k: axes[k].dot(total.normalized()))
    return axes[name], name


def _camera(view, center, distance, front):
    up = Vector((0, 0, 1))
    left = up.cross(front)
    dirs = {"side": left, "front": front, "back": -front, "top": up, "three_quarter": (left + front).normalized()}
    if view not in dirs:
        raise ValueError(f"Неизвестный ракурс: {view}")
    position = center + dirs[view] * distance
    look = (center - position).normalized()
    screen_up = -front if view == "top" else up
    right = look.cross(screen_up).normalized()
    cam_up = right.cross(look)
    data = bpy.data.cameras.new(view)
    data.type = "ORTHO"
    data.clip_start, data.clip_end = distance * .01, distance * 5
    cam = bpy.data.objects.new(view, data)
    bpy.context.scene.collection.objects.link(cam)
    cam.matrix_world = Matrix((
        (right.x, cam_up.x, -look.x, position.x),
        (right.y, cam_up.y, -look.y, position.y),
        (right.z, cam_up.z, -look.z, position.z),
        (0, 0, 0, 1)))
    return cam


def _lights(front):
    left = Vector((0, 0, 1)).cross(front)
    for name, power, toward in (("key", 1.5, front + left + Vector((0, 0, 1))),
                                ("fill", .6, front * .3 - left + Vector((0, 0, .7))),
                                ("back", .6, -front + Vector((0, 0, .6)))):
        data = bpy.data.lights.new(name, "SUN")
        data.energy = power
        light = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(light)
        light.rotation_euler = (-toward.normalized()).to_track_quat("-Z", "Y").to_euler()


def _scene():
    scene = bpy.context.scene
    for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            continue
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.film_transparent = False
    world = bpy.data.worlds.new("grey")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (GREY, GREY, GREY, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 1.0
    scene.world = world
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    return scene


def _guide(arm, bones):
    points, segments, warnings = [], [], []
    if not arm:
        return points, segments, ["У персонажа нет скелета: разметку рисовать не по чему"]

    def find(name):
        hits = bones.get(_norm(name)) or []
        if len(hits) != 1:
            warnings.append(("Неоднозначная кость: " if hits else "Не найдена кость: ") + name)
            return None
        return hits[0]
    chains = {name: [find(n) for n in chain] for name, chain in CHAINS.items()}
    tail = sorted((b for group in bones.values() for b in group if re.fullmatch(r"tail\d+", _norm(b.name))),
                  key=lambda b: int(_norm(b.name)[4:]))
    if tail:
        chains["tail"] = tail
    seen = set()
    world = arm.matrix_world
    for chain, row in chains.items():
        for i, bone in enumerate(row):
            if bone is None:
                continue
            if bone.name not in seen:
                seen.add(bone.name)
                points.append(dict(bone=bone.name, chain=chain, world=list(world @ bone.head_local)))
            prev = row[i - 1] if i else None
            if prev is None:
                continue
            parent = bone.parent  # only known hierarchy paths are joined, never two unrelated bones
            while parent and parent != prev:
                parent = parent.parent
            if parent == prev:
                segments.append(dict(chain=chain, bones=[prev.name, bone.name],
                                     a=list(world @ prev.head_local), b=list(world @ bone.head_local)))
    return points, segments, warnings


def run(request):
    out = Path(request["output"])
    out.mkdir(parents=True, exist_ok=True)
    arm, meshes = _open(Path(request["source"]))
    bones = _bones(arm)
    front, front_name = _facing(arm, bones)
    lo, hi = _bounds(meshes)
    center = (lo + hi) / 2
    distance = max((hi - lo).length * 4, 1.0)
    padding = float(request.get("padding", 1.3))
    scene = _scene()
    _lights(front)
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    panels = request["panels"]
    cams = [_camera(p["view"], center, distance, front) for p in panels]
    half = .01
    for cam, panel in zip(cams, panels):  # one scale for every panel: the largest the body needs in any view
        aspect = panel["width"] / panel["height"]
        inverse = cam.matrix_world.inverted()
        for corner in corners:
            q = inverse @ corner
            half = max(half, abs(q.y), abs(q.x) / aspect)
    half *= padding
    guide = request.get("guide", "off")
    points, segments, warnings = _guide(arm, bones) if guide != "off" else ([], [], [])
    if guide != "off" and len(points) < 3:
        raise ValueError("Не найдено достаточно суставов рига (нужны имена вида Hips, Spine, LeftArm…); "
                         "снимите чистый кадр без разметки")
    records = []
    for i, (cam, panel) in enumerate(zip(cams, panels)):
        aspect = panel["width"] / panel["height"]
        cam.data.ortho_scale = 2 * half * max(aspect, 1)
        cam.data.sensor_fit = "AUTO"
        scene.camera = cam
        scene.render.resolution_x, scene.render.resolution_y = panel["width"], panel["height"]
        scene.render.resolution_percentage = 100
        image = out / f"panel-{i}.png"
        scene.render.filepath = str(image)
        bpy.ops.render.render(write_still=True)
        if not image.is_file():
            raise RuntimeError("Blender не сохранил кадр вида " + panel["view"])

        def project(world):
            p = world_to_camera_view(scene, cam, Vector(world))
            return dict(x=p.x * panel["width"], y=(1 - p.y) * panel["height"],
                        in_frame=0 <= p.x <= 1 and 0 <= p.y <= 1)
        records.append(dict(view=panel["view"], image=image.name, ortho_scale=cam.data.ortho_scale,
                            matrix_world=[list(r) for r in cam.matrix_world],
                            joints=[dict(bone=pt["bone"], chain=pt["chain"], **project(pt["world"])) for pt in points],
                            segments=[dict(chain=s["chain"], bones=s["bones"], a=project(s["a"]), b=project(s["b"]))
                                      for s in segments]))
    textured = any(node.type == "TEX_IMAGE" and node.image for obj in meshes for slot in obj.material_slots
                   if slot.material and slot.material.use_nodes for node in slot.material.node_tree.nodes)
    if not textured:
        warnings = [*warnings, "У модели нет текстур: генератор увидит однотонного персонажа"]
    return dict(state="completed", front=front_name, bounds=dict(min=list(lo), max=list(hi)), half_height=half,
                guide=guide, panels=records, warnings=warnings, pose="rest")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    request = json.loads(args.request.read_text(encoding="utf-8"))
    report = Path(request["report"])
    try:
        result = run(request)
        code = 0
    except Exception as exc:  # the report carries the reason to the Studio; the log keeps the trace
        traceback.print_exc()
        result, code = dict(state="failed", reason=str(exc)[:1600]), 1
    report.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
