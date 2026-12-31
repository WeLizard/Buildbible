"""Validate and export a local Projection Studio paintover job."""
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from .compact_glb import compact
from .glb_color_patch import SLOT_COMPONENTS, glb_read, material_slot, patch, read_atlas


def verify_regions(folder, regions):
    checks = []
    for region in regions:
        view = region["view"]
        if not isinstance(view, str) or not view or not all(c.isascii() and (c.isalnum() or c in "_-") for c in view):
            raise ValueError("Invalid camera name for protected region.")
        x0, y0, x1, y1 = region["rect"]
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("Protected rectangles must be non-empty and normalized.")
        with Image.open(folder / f"{view}_01_albedo.png") as before, Image.open(folder / f"{view}_after.png") as after:
            if before.size != after.size:
                raise ValueError(f"Camera {view} changed resolution.")
            w, h = before.size
            box = (math.floor(x0*w), math.floor(y0*h), math.ceil(x1*w), math.ceil(y1*h))
            first = np.asarray(before.convert("RGB").crop(box), dtype=np.int16)
            last = np.asarray(after.convert("RGB").crop(box), dtype=np.int16)
            delta = np.abs(first-last)
        check = {
            "name": region.get("name", view),
            "rect": region["rect"],
            "view": view,
            "changedPixels": int(np.any(delta, axis=2).sum()),
            "maxChannelDifference": int(delta.max()),
        }
        checks.append(check)
        if check["maxChannelDifference"] > region.get("tolerance", 0):
            raise ValueError(f"Protected region has changed: {check}.")
    return checks


def verify_export(source, target, folder, slot='baseColorTexture', material_index=0):
    def payload(doc, binary, view):
        view = doc["bufferViews"][view]
        start = view.get("byteOffset", 0)
        return memoryview(binary)[start:start+view["byteLength"]]

    def signature(doc, binary):
        accessors = []
        for accessor in doc["accessors"]:
            if "sparse" in accessor or "bufferView" not in accessor:
                raise ValueError("Verification requires dense geometry accessors.")
            record = dict(accessor)
            index = record.pop("bufferView")
            view = dict(doc["bufferViews"][index])
            view.pop("byteOffset", None)
            accessors.append((record, view, hashlib.sha256(payload(doc, binary, index)).hexdigest()))

        def material_fields(node, edited):
            result = {}
            for key, value in node.items():
                if isinstance(value, dict) and key.endswith("Texture") and "index" in value:
                    ref = dict(value)
                    texture = dict(doc["textures"][ref.pop("index")])
                    img = dict(doc["images"][texture.pop("source")])
                    data = payload(doc, binary, img.pop("bufferView"))
                    result[key] = (ref, texture, hashlib.sha256(data).hexdigest() if not edited or key != slot else None)
                else:
                    result[key] = material_fields(value, edited) if isinstance(value, dict) else value
            return result

        materials = [material_fields(mat, i == material_index) for i,mat in enumerate(doc["materials"])]
        scene = {k: doc.get(k) for k in ("scene", "scenes", "nodes", "meshes", "skins", "animations", "samplers")}
        return scene, accessors, materials

    old, new = glb_read(source), glb_read(target)
    if signature(*old) != signature(*new):
        raise ValueError(f"GLB scene, accessors or material data outside {slot} changed.")

    original, result = [read_atlas(doc,binary,material_slot(doc["materials"][material_index],slot)) for doc,binary in (old,new)]
    with Image.open(folder / "atlas_before.png") as before, Image.open(folder / "atlas_after.png") as after:
        baseline, baked = [np.asarray(a.convert("RGB"))[::-1] for a in (before, after)]
    components=SLOT_COMPONENTS[slot]
    preserved=tuple(i for i in range(4) if i not in components)
    changed = np.any(baseline[:,:,components] != baked[:,:,components], axis=2)
    if not (np.array_equal(result[:,:,components][changed], baked[:,:,components][changed]) and
            np.array_equal(result[~changed], original[~changed]) and
            np.array_equal(result[:,:,preserved], original[:,:,preserved])):
        raise ValueError(f"Unexpected change outside baked pixels or components of {slot}.")


def verify_append_only_export(source, target, material_index):
    """Require a BaseColor-only append to the original GLB BIN and metadata."""
    before, before_bin = glb_read(source)
    after, after_bin = glb_read(target)
    if not after_bin.startswith(before_bin):
        raise ValueError("Material projection must append to the original GLB BIN.")
    for key in ("images", "textures", "bufferViews"):
        if after.get(key, [])[:len(before.get(key, []))] != before.get(key, []):
            raise ValueError(f"Material projection changed existing GLB {key} entries.")
    old_buffers = [{k:v for k,v in row.items() if k != "byteLength"} for row in before.get("buffers", [])]
    new_buffers = [{k:v for k,v in row.items() if k != "byteLength"} for row in after.get("buffers", [])]
    if old_buffers != new_buffers:
        raise ValueError("Material projection changed the GLB buffer configuration.")
    mutable = {"materials", "images", "textures", "bufferViews", "buffers"}
    if {k:v for k,v in before.items() if k not in mutable} != {k:v for k,v in after.items() if k not in mutable}:
        raise ValueError("Material projection changed GLB scene or geometry metadata.")
    old_materials, new_materials = before.get("materials", []), after.get("materials", [])
    if len(old_materials) != len(new_materials) or not 0 <= material_index < len(old_materials):
        raise ValueError("Material projection changed the material table.")
    if old_materials[:material_index] != new_materials[:material_index] or old_materials[material_index+1:] != new_materials[material_index+1:]:
        raise ValueError("Material projection changed another material.")
    old_target, new_target = json.loads(json.dumps(old_materials[material_index])), json.loads(json.dumps(new_materials[material_index]))
    try:
        old_ref = old_target["pbrMetallicRoughness"]["baseColorTexture"]
        new_ref = new_target["pbrMetallicRoughness"]["baseColorTexture"]
    except KeyError as error:
        raise ValueError("Material projection requires an existing BaseColor texture.") from error
    old_target["pbrMetallicRoughness"].pop("baseColorTexture")
    new_target["pbrMetallicRoughness"].pop("baseColorTexture")
    if old_target != new_target or old_ref.get("texCoord", 0) != new_ref.get("texCoord", 0) or old_ref.get("extensions") != new_ref.get("extensions"):
        raise ValueError("Material projection changed the target material outside its BaseColor image.")
    if not isinstance(new_ref.get("index"), int) or new_ref["index"] < len(before.get("textures", [])):
        raise ValueError("Material projection must append a new BaseColor texture.")
    texture = after["textures"][new_ref["index"]]
    image_index = texture.get("source")
    if type(image_index) is not int or image_index < len(before.get("images", [])):
        raise ValueError("Material projection must append its BaseColor image.")
    image = after.get("images", [])[image_index]
    view_index = image.get("bufferView")
    if (
        image.get("mimeType") != "image/png"
        or type(view_index) is not int
        or view_index < len(before.get("bufferViews", []))
    ):
        raise ValueError("Material projection must append an embedded BaseColor PNG.")


def compose_material(source, before, after, mask, material_index, source_sha256, mask_sha256, work_dir):
    """Apply one masked BaseColor bake and return an append-only GLB plus receipt."""
    source, before, after, mask = map(bytes, (source, before, after, mask))
    if hashlib.sha256(source).hexdigest() != source_sha256:
        raise ValueError("Active GLB differs from X-Projection-Source.")
    if hashlib.sha256(mask).hexdigest() != mask_sha256:
        raise ValueError("Inherited mask differs from X-Projection-Mask.")
    if type(material_index) is not int or material_index < 0:
        raise ValueError("Invalid Projection Studio material index.")
    work_dir = Path(work_dir)
    source_path, before_path, after_path = (work_dir / name for name in ("active.glb", "atlas_before.png", "atlas_after.png"))
    mask_path, candidate_path = work_dir / "inherited-mask.png", work_dir / "candidate.glb"
    source_path.write_bytes(source)
    before_path.write_bytes(before)
    after_path.write_bytes(after)
    mask_path.write_bytes(mask)
    for atlas_bytes, label in ((before, "baseline"), (after, "projection")):
        try:
            with Image.open(BytesIO(atlas_bytes)) as atlas:
                if atlas.format != "PNG":
                    raise ValueError(f"The {label} atlas must be a PNG.")
                atlas.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise ValueError(f"The {label} atlas PNG is damaged.") from error
    with Image.open(BytesIO(mask)) as image:
        if image.format != "PNG" or image.mode not in ("1", "L"):
            raise ValueError("Inherited UV mask must be a one-channel PNG.")
        if np.any((np.asarray(image.convert("L")) != 0) & (np.asarray(image.convert("L")) != 255)):
            raise ValueError("Inherited UV mask must contain only 0 and 255.")
    report = patch(source_path, before_path, after_path, candidate_path,
                   material_index=material_index, flip_y=True, limit=1.0,
                   slot="baseColorTexture", allowed_atlas_mask=mask_path)
    verify_export(source_path, candidate_path, work_dir, "baseColorTexture", material_index)
    verify_append_only_export(source_path, candidate_path, material_index)
    candidate = candidate_path.read_bytes()
    receipt = {
        "schemaVersion": 1,
        "operation": "materialProjection",
        "sourceSha256": source_sha256,
        "candidateSha256": hashlib.sha256(candidate).hexdigest(),
        "maskSha256": mask_sha256,
        "materialIndex": material_index,
        "targetTexels": report["texels"],
        "atlasChangedTexels": report["texels"],
        "baselineScope": "authorizedUVMask",
    }
    return candidate, receipt


def export_job(source, folder, filename, settings):
    target = folder / filename
    receipt_path = folder / "receipt.json"
    for file in (target, receipt_path):
        if file.exists():
            raise FileExistsError(file)
    passes=settings.get("channelPasses")
    passes=passes if passes is not None else [{**settings,"slot":"baseColorTexture"}]
    slots=[entry["slot"] for entry in passes]
    if not slots or len(slots)!=len(set(slots)) or any(slot not in SLOT_COMPONENTS for slot in slots):
        raise ValueError("Expected unique supported texture slots.")
    material_index=settings.get("materialIndex",0)
    if type(material_index) is not int or material_index < 0:
        raise ValueError("materialIndex must be a non-negative integer.")
    mask_path=settings.get("allowedAtlasMask")
    mask_data=Path(mask_path).read_bytes() if mask_path is not None else None
    pass_reports={}
    with TemporaryDirectory(prefix=".projection-", dir=folder) as temp:
        previous=source
        for i,entry in enumerate(passes):
            slot=entry["slot"]
            artifacts=folder / slot if "channelPasses" in settings else folder
            limit=entry["maxChangedFraction"]
            if not 0 < limit <= 1:
                raise ValueError("maxChangedFraction must be in (0, 1].")
            checks=verify_regions(artifacts,entry["protectedRegions"])
            operations=json.loads((artifacts / "operations.json").read_text(encoding="utf-8"))
            intermediate=Path(temp) / f"patched-{i}.glb"
            verified=Path(temp) / f"verified-{i}.glb"
            stats=patch(previous,artifacts / "atlas_before.png",artifacts / "atlas_after.png",
                        intermediate,material_index=material_index,flip_y=True,limit=limit,slot=slot,
                        allowed_atlas_mask=BytesIO(mask_data) if mask_data is not None else None)
            compact(intermediate,verified)
            verify_export(previous,verified,artifacts,slot,material_index)
            previous=verified
            pass_reports[slot]={
                "atlasChangedTexels":stats["texels"],
                "atlasChangedFraction":stats["fraction"],
                "baselineMAE":stats["baseline_mae"],
                "layers":len(operations),
                "rejectedByDepth":sum(row["capture"]["rejectedDepth"] for row in operations),
                "rejectedByPalette":sum(row["capture"]["rejectedPalette"] for row in operations),
                "protectedRegions":checks,
            }
        report = {
            "output":filename,
            "sha256":hashlib.sha256(verified.read_bytes()).hexdigest(),
            "sceneGeometryUVAndOtherChannelsVerified":True,
        }
        if "materialIndex" in settings:
            report["materialIndex"]=material_index
        if mask_data is not None:
            report["sourceSha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
            report["allowedAtlasMaskSha256"] = hashlib.sha256(mask_data).hexdigest()
            report["baselineScope"] = "authorizedUVMask"
        if "channelPasses" in settings:
            report["channels"]=pass_reports
        else:
            report.update(pass_reports["baseColorTexture"])
        report_file = Path(temp) / "receipt.json"
        report_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        report_file.rename(receipt_path)
        try:
            verified.rename(target)
        except OSError:
            receipt_path.unlink()
            raise
    return report
