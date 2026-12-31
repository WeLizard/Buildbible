"""Small embedded GLBs exercise prop metrics without a renderer or 3D package."""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import pytest

from buildbible.onboarding.prop_geometry import measure
from tests.synthetic_media import build_glb, prop_glb


def _glb(path: Path, vertices, faces, *, translation=(0, 0, 0), material=None, images=()):
    raw = struct.pack("<" + "f" * (len(vertices) * 3), *(x for point in vertices for x in point))
    raw += b"\x00" * (-len(raw) % 4)
    pos_len = len(raw)
    raw += struct.pack("<" + "H" * (len(faces) * 3), *(i for face in faces for i in face))
    raw += b"\x00" * (-len(raw) % 4)
    doc = {
        "asset": {"version": "2.0"}, "scene": 0,
        "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "translation": list(translation)}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1,
                                     **({"material": 0} if material else {})}]}],
        "buffers": [{"byteLength": len(raw)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": pos_len},
                        {"buffer": 0, "byteOffset": pos_len, "byteLength": len(raw) - pos_len}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(vertices), "type": "VEC3"},
                      {"bufferView": 1, "componentType": 5123, "count": len(faces) * 3, "type": "SCALAR"}],
    }
    if material:
        doc["materials"] = [material]
    if images:
        doc["images"] = images
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    blob = b"glTF" + struct.pack("<II", 2, 12 + 8 + len(js) + 8 + len(raw))
    blob += struct.pack("<II", len(js), 0x4E4F534A) + js
    blob += struct.pack("<II", len(raw), 0x004E4942) + raw
    path.write_bytes(blob)
    return path


def _cube(origin=(0., 0., 0.), size=(1., 1., 1.)):
    x, y, z = origin
    a, b, c = size
    v = [(x, y, z), (x+a, y, z), (x+a, y, z+c), (x, y, z+c),
         (x, y+b, z), (x+a, y+b, z), (x+a, y+b, z+c), (x, y+b, z+c)]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
         (0, 1, 5), (0, 5, 4), (3, 7, 6), (3, 6, 2),
         (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5)]
    return v, f


def test_bounds_ignore_unreferenced_and_degenerate_vertices(tmp_path):
    vertices, faces = _cube()
    vertices.extend([(0, 1000, 0), (5000, 0, 0)])
    faces.append((0, 8, 8))
    result = measure(_glb(tmp_path / "stray.glb", vertices, faces))
    assert result["size"] == pytest.approx((1, 1, 1))
    assert result["volume_m3"] == pytest.approx(1)


def test_external_images_require_a_self_contained_model(tmp_path):
    path = tmp_path / "external.glb"
    _glb(path, *_cube(), images=[{"uri": "https://example.invalid/texture.png"}])
    with pytest.raises(ValueError, match="встроены"):
        measure(path)


def test_closed_box_uses_scene_transform_and_explicit_material_density(tmp_path):
    vertices, faces = _cube()
    model = _glb(tmp_path / "box.glb", vertices, faces, translation=(10, 2, -3),
                 material={"name": "Тестовый металл", "extras": {"density_kg_m3": 7800}})
    got = measure(model)
    assert got["size"] == pytest.approx([1, 1, 1])
    assert got["bounds"][0] == pytest.approx([10, 2, -3])
    assert got["bounds"][1] == pytest.approx([11, 3, -2])
    assert got["volume_m3"] == pytest.approx(1)
    assert got["material"] == "Тестовый металл"
    assert got["density_kg_m3"] == 7800


def test_offset_shaft_produces_a_world_space_grip_hint(tmp_path):
    vertices, faces = _cube((-.4, 0, -.4), (.8, .7, .8))
    base = len(vertices)
    rings, sides = 8, 12
    for y in (.65, 1.8):
        vertices.extend((.1 * math.cos(j * 2 * math.pi / sides), y,
                         .1 * math.sin(j * 2 * math.pi / sides)) for j in range(sides))
    for j in range(sides):
        nxt = (j + 1) % sides
        faces.extend(((base+j, base+nxt, base+sides+nxt), (base+j, base+sides+nxt, base+sides+j)))
    model = _glb(tmp_path / "offset-handle.glb", vertices, faces, translation=(4, 1, -2))
    got = measure(model)
    assert got["bounds"][0] == pytest.approx([3.6, 1, -2.4], abs=1e-6)
    assert got["grip"] is not None, got
    assert got["grip"]["point"][0] == pytest.approx(4, abs=.08)
    assert got["grip"]["point"][1] > 1.8
    assert got["grip"]["width"] < .3


def test_open_plane_does_not_invent_volume_or_grip(tmp_path):
    points = [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)]
    got = measure(_glb(tmp_path / "open.glb", points, [(0, 2, 1), (0, 3, 2)]))
    assert got["volume_m3"] is None
    assert got["grip"] is None
    assert got["warnings"]


def test_rigged_synthetic_fixture_remains_readable_without_changing_acceptance(tmp_path):
    blob, _ = build_glb()
    path = tmp_path / "rigged-test.glb"
    path.write_bytes(blob)
    got = measure(path)
    assert got["size"][1] > 0
    assert any("риг не менялся" in warning for warning in got["warnings"])


def test_existing_low_poly_prop_fixture_finds_its_neck_and_material(tmp_path):
    blob = prop_glb(height=.25, radius=.025, density=850)
    path = tmp_path / "fixture-prop.glb"
    path.write_bytes(blob)
    got = measure(path)
    assert got["grip"] is not None, got
    assert got["grip"]["point"][1] == pytest.approx(.20, abs=.035)
    assert got["material"] == "Керамика"
    assert got["density_kg_m3"] == 850


@pytest.mark.parametrize("contents", [b"", b"not a GLB"])
def test_rejects_non_glb_files(tmp_path, contents):
    path = tmp_path / "bad.glb"
    path.write_bytes(contents)
    with pytest.raises(ValueError):
        measure(path)
