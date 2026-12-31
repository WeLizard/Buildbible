"""Blender side of «Замер моделей»: open each model and count what the game will get.

Run as ``blender -b --factory-startup --python-exit-code 1 --python measure_blender.py -- --request <json>``.
The request names the model files and a JSON-lines file; one line is appended per model as soon as it is measured,
so the BuildBible side keeps what was done if Blender falls on a broken file. A line ``MEASURE i/n`` before each
model lets it show progress and know which file was open. Files are only opened, never saved.

Counted on the evaluated meshes (modifiers applied, as an export does) of the model's own meshes: bone shapes that
an importer adds and objects hidden from the render are left out. Polygons as modelled, triangles, quads, n-gons,
vertices, the world-space size, materials and pictures, armatures and (in a .blend) objects whose scale or rotation
is not applied.
"""
import argparse
import json
import math
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector


def _open(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    suffix = path.suffix.lower()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path))
    elif suffix == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    else:
        raise ValueError("Формат не поддерживается: " + suffix)


def _measure(path):
    _open(path)
    scene = bpy.context.scene
    objects = list(scene.objects)
    shapes = {pb.custom_shape for o in objects if o.type == "ARMATURE" for pb in o.pose.bones if pb.custom_shape}
    meshes = [o for o in objects if o.type == "MESH" and o not in shapes and not o.hide_render]
    depsgraph = bpy.context.evaluated_depsgraph_get()
    faces = triangles = quads = ngons = vertices = 0
    lo, hi = Vector((math.inf,) * 3), Vector((-math.inf,) * 3)
    materials, images = set(), set()
    unapplied = []
    for obj in meshes:
        ev = obj.evaluated_get(depsgraph)
        mesh = ev.to_mesh()
        try:
            vertices += len(mesh.vertices)
            for poly in mesh.polygons:
                n = poly.loop_total
                faces += 1
                triangles += n - 2
                if n == 4:
                    quads += 1
                elif n > 4:
                    ngons += 1
            world = ev.matrix_world
            for corner in ev.bound_box:
                co = world @ Vector(corner)
                lo = Vector(map(min, lo, co))
                hi = Vector(map(max, hi, co))
        finally:
            ev.to_mesh_clear()
        for slot in obj.material_slots:
            if slot.material:
                materials.add(slot.material.name)
                if slot.material.node_tree:
                    for node in slot.material.node_tree.nodes:
                        if node.type == "TEX_IMAGE" and node.image:
                            images.add(node.image.name)
        # Only a .blend keeps the author's transforms: importers of other formats add their own axis turn and scale.
        if path.suffix.lower() == ".blend" and (any(abs(s - 1) > 1e-4 for s in obj.scale)
                                                or any(abs(r) > 1e-4 for r in obj.rotation_euler)):
            unapplied.append(obj.name)
    size = [round(hi[i] - lo[i], 4) for i in range(3)] if meshes and all(map(math.isfinite, (*lo, *hi))) else None
    packed = sum(1 for name in images if bpy.data.images[name].packed_file is not None)
    return {"state": "measured", "faces": faces, "triangles": triangles, "quads": quads, "ngons": ngons,
            "vertices": vertices, "meshes": len(meshes), "dimensions": size,
            "armatures": sum(1 for o in objects if o.type == "ARMATURE"),
            "materials": len(materials), "images": len(images), "images_inside": packed,
            "unapplied": unapplied[:20], "unapplied_count": len(unapplied)}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    args = parser.parse_args(argv)
    request = json.loads(Path(args.request).read_text(encoding="utf-8"))
    files = request["files"]
    out = Path(request["results"])
    for index, name in enumerate(files):
        print(f"MEASURE {index + 1}/{len(files)} {name}", flush=True)
        try:
            row = _measure(Path(request["root"]) / name)
        except Exception as exc:  # one broken file must not stop the others
            traceback.print_exc()
            row = {"state": "failed", "reason": f"{type(exc).__name__}: {exc}"[:400]}
        row["path"] = name
        with out.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
