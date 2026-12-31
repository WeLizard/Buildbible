"""A rig that came with its controls is left with the bones of its skin (V-143): they hang on each other, stand and move where they did."""
import json

import numpy as np
import pytest

import character_model as figure
from buildbible.extensions.character import plain
from buildbible.extensions.character.out import Out
from buildbible.extensions.motion_studio import glb_utils, worker


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rig")
    own = figure.write(folder / "own.glb", figure.parts(.5), bones=True)
    return own, figure.with_controls(own, folder / "controls.glb")


def tree(doc):
    names = [n.get("name") for n in doc["nodes"]]
    return {names[c]: names[i] for i, n in enumerate(doc["nodes"]) for c in n.get("children", [])}


def skinned(doc, binary):
    """Every point of the skin where the bones of the file put it."""
    node = next(n for n in doc["nodes"] if "skin" in n)
    at, skin, world = doc["meshes"][node["mesh"]]["primitives"][0]["attributes"], doc["skins"][node["skin"]], glb_utils._compute_world_matrices(doc)
    read = lambda i: glb_utils.read_accessor(doc, binary, i)  # noqa: E731
    bones = np.stack([world[j] for j in skin["joints"]]) @ read(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    points = np.concatenate([read(at["POSITION"]), np.ones((doc["accessors"][at["POSITION"]]["count"], 1))], 1)
    return np.einsum("nk,nkij,nj->ni", read(at["WEIGHTS_0"]), bones[read(at["JOINTS_0"]).astype(int)], points)[:, :3]


def shaped(path):
    """The file with a shape of a face that moves three points, kept apart; and that shape in full."""
    out = Out(*glb_utils.split_glb(path.read_bytes()))
    prim = out.doc["meshes"][0]["primitives"][0]
    want = np.zeros((out.doc["accessors"][prim["attributes"]["POSITION"]]["count"], 3), "<f4")
    want[[3, 7, 40]] = [[0, .01, 0], [0, .02, 0], [.03, 0, 0]]
    prim["targets"] = [{"POSITION": out.few(want)}]
    assert "sparse" in out.doc["accessors"][prim["targets"][0]["POSITION"]]
    return out.data(), want


def shape_of(doc, binary):
    return glb_utils.read_accessor(doc, binary, doc["meshes"][0]["primitives"][0]["targets"][0]["POSITION"])


def test_the_bones_hang_on_each_other_and_the_skin_stands_where_it_stood(files):
    own, controls = files
    data, told = plain.plain(controls.read_bytes())
    doc, binary = glb_utils.split_glb(data)
    up = tree(doc)
    assert told == {"bones_were": len(figure.BONES) + len(figure.GEAR), "bones_left": len(figure.BONES)}
    assert {n: up[f"DEF-{n}"] for n in figure.BONES} == {n: f"DEF-{p}" if p else "Skeleton" for n, (p, _) in figure.BONES.items()}, "the legs on the hips, the arms on the back, the tip of the tail on the tail"
    assert not [n for n in doc["nodes"] if n.get("name") in figure.GEAR]
    assert np.abs(skinned(doc, binary) - skinned(*glb_utils.split_glb(own.read_bytes()))).max() < 1e-5


def test_a_movement_of_such_a_file_takes_every_bone_where_it_took_it(files, tmp_path):
    own, controls = files
    (tmp_path / "plain.glb").write_bytes(plain.plain(controls.read_bytes())[0])
    was, before, long = glb_utils.sample_glb_skeleton_positions(own)
    now, after, long_now = glb_utils.sample_glb_skeleton_positions(tmp_path / "plain.glb")
    assert long == long_now and np.ptp(was[:, 0], axis=0).max() > .05
    order = [after.names.index(f"DEF-{n}") for n in before.names]
    assert np.abs(now[:, order] - was).max() < 1e-5


def test_an_ordinary_skeleton_and_a_file_without_one_stay_as_they_are(files, tmp_path):
    assert plain.plain(files[0].read_bytes()) is None
    assert plain.plain(figure.write(tmp_path / "bare.glb", figure.parts(.4)).read_bytes()) is None
    assert plain.plain(plain.plain(files[1].read_bytes())[0]) is None, "a second time there is nothing to take away"


def test_the_shapes_of_a_face_kept_apart_come_through(files):
    """Most points of a face do not move in one shape, so a file often keeps only those that do."""
    data, want = shaped(files[1])
    made, blob = glb_utils.split_glb(plain.plain(data)[0])
    assert np.array_equal(shape_of(made, blob), want)


def test_a_shape_kept_apart_is_not_lost_when_a_file_is_packed_anew(files):
    """It has no view of its own, so it was once written out as nothing: the face of a character lost its shapes in silence."""
    data, want = shaped(files[0])
    assert np.array_equal(shape_of(*glb_utils.compact_glb_with_animations(*glb_utils.split_glb(data), [])), want)


def test_a_ready_rig_is_taken_without_its_controls(files, tmp_path):
    assert worker.main(["rig", "--mesh", str(files[1]), "--provider", "passthrough_rig", "--out-dir", str(tmp_path)]) == 0
    told = json.loads((tmp_path / "rig_report.json").read_text(encoding="utf-8"))
    assert told["bone_count"] == len(figure.BONES) == len(told["bones"]) and told["bones_were"] == len(figure.BONES) + len(figure.GEAR)
