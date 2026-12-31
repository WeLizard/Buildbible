"""Blender side of clip_convert.py: an animated FBX or BVH skeleton becomes a GLB clip, sampled on every frame.

Run as ``blender -b --factory-startup --python-exit-code 1 -P clip_convert_blender.py -- <in> <out.glb> <clip name>``.
"""
import sys
from pathlib import Path

import bpy

source, target, name = sys.argv[sys.argv.index("--") + 1:][:3]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
if Path(source).suffix.lower() == ".bvh":
    # BVH is Y-up; the scene takes the rate and the length written in the file.
    bpy.ops.import_anim.bvh(filepath=source, axis_forward="-Z", axis_up="Y", update_scene_fps=True,
                            update_scene_duration=True)
else:
    bpy.ops.import_scene.fbx(filepath=source, automatic_bone_orientation=False, use_anim=True)

moving = [o for o in scene.objects if o.type == "ARMATURE" and o.animation_data and o.animation_data.action]
if not moving:
    raise SystemExit("CLIP_CONVERT: в файле нет скелета с анимацией")
rig = max(moving, key=lambda o: len(o.data.bones))
for extra in [o for o in scene.objects if o.type == "ARMATURE" and o is not rig]:
    bpy.data.objects.remove(extra, do_unlink=True)

action = rig.animation_data.action
action.name = name
first, last = action.frame_range
scene.frame_start, scene.frame_end = int(first), max(int(first) + 1, int(round(last)))
for other in [a for a in bpy.data.actions if a is not action]:
    bpy.data.actions.remove(other)
bpy.ops.export_scene.gltf(filepath=target, export_format="GLB", export_yup=True, export_animations=True,
                          export_force_sampling=True, export_optimize_animation_size=False,
                          export_rest_position_armature=True, export_anim_slide_to_zero=True)
print(f"CLIP_CONVERT bones={len(rig.data.bones)} frames={scene.frame_end - scene.frame_start + 1} "
      f"fps={scene.render.fps / scene.render.fps_base:g}", flush=True)
