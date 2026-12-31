"""V-116: the gate of UltraTex textures — a static GLB with one mesh, one material and one clean UV0.

The GLBs are written here by hand, a few triangles each, so every refusal is about the one thing it names.
"""
import json
import struct

import pytest

from buildbible.extensions.comfy_workflow import glb_check


def glb(path, uv, *, extra=None, positions=None, skin=False, uv1=False):
    """A GLB with one triangle mesh: ``uv`` per vertex, triangles over vertices in order."""
    positions = positions or [(float(i), float(i % 2), 0.0) for i in range(len(uv))]
    pos = b"".join(struct.pack("<3f", *p) for p in positions)
    tex = b"".join(struct.pack("<2f", *t) for t in uv)
    binary = pos + tex + (tex if uv1 else b"")
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos)},
             {"buffer": 0, "byteOffset": len(pos), "byteLength": len(tex)}]
    accessors = [{"bufferView": 0, "componentType": 5126, "count": len(positions), "type": "VEC3"},
                 {"bufferView": 1, "componentType": 5126, "count": len(uv), "type": "VEC2"}]
    attributes = {"POSITION": 0, "TEXCOORD_0": 1}
    if uv1:
        views.append({"buffer": 0, "byteOffset": len(pos) + len(tex), "byteLength": len(tex)})
        accessors.append({"bufferView": 2, "componentType": 5126, "count": len(uv), "type": "VEC2"})
        attributes["TEXCOORD_1"] = 2
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": attributes, "material": 0}]}], "materials": [{}],
           "buffers": [{"byteLength": len(binary)}], "bufferViews": views, "accessors": accessors}
    if skin:
        doc["skins"] = [{"joints": [0]}]
    doc.update(extra or {})
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    binary += b"\0" * (-len(binary) % 4)
    total = 12 + 8 + len(text) + 8 + len(binary)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


TWO = [(0, 0), (0.5, 0), (0, 0.5), (0.6, 0.6), (1, 0.6), (0.6, 1)]  # two triangles apart, one winding


def test_clean_model_passes(tmp_path):
    report = glb_check.single_uv(glb(tmp_path / "ok.glb", TWO))
    assert report == {"contract": "ultratex_static_glb_uv0_v1", "triangles": 2, "vertices": 6, "materials": 1}


@pytest.mark.parametrize("uv, why", [
    ([(0, 0), (0.5, 0), (0, 0.5), (0.1, 0.1), (0.6, 0.1), (0.1, 0.6)], "Перекрывающиеся"),
    ([(0, 0), (0.5, 0), (0, 0.5), (0.6, 0.6), (0.6, 1), (1, 0.6)], "Зеркальные"),
    ([(0, 0), (0.5, 0), (1.5, 0.5)], r"внутри \[0, 1\]"),
    ([(0, 0), (0.5, 0), (1.0, 0)], "Вырожденный"),
])
def test_bad_layout_is_refused_with_the_reason(tmp_path, uv, why):
    with pytest.raises(ValueError, match=why):
        glb_check.single_uv(glb(tmp_path / "bad.glb", uv))


def test_rig_second_uv_and_other_formats_are_refused(tmp_path):
    with pytest.raises(ValueError, match="ригом"):
        glb_check.single_uv(glb(tmp_path / "rig.glb", TWO, skin=True))
    with pytest.raises(ValueError, match="одна развёртка UV0"):
        glb_check.single_uv(glb(tmp_path / "uv1.glb", TWO, uv1=True))
    with pytest.raises(ValueError, match="трансформации"):
        glb_check.single_uv(glb(tmp_path / "moved.glb", TWO, extra={"nodes": [{"mesh": 0, "scale": [2, 2, 2]}]}))
    obj = tmp_path / "model.obj"
    obj.write_text("v 0 0 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="только GLB"):
        glb_check.single_uv(obj)
    broken = tmp_path / "broken.glb"
    broken.write_bytes(b"glTF\x02\0\0\0")
    with pytest.raises(ValueError, match="Модель не подходит"):
        glb_check.single_uv(broken)
