"""What a drawn skeleton gets before it can be used (V-143): the materials of the model back and the names of the bones; and a mesh looked over."""
import json
import struct

import numpy as np
import pytest

from buildbible.extensions.character import mesh
from buildbible.extensions.motion_studio import glb_utils, rig_finish
from buildbible.extensions.workbench import motion

H = 1.0   # the figure is one metre tall and looks along +Z: its left hand is at +X


def _body(arms=True, fingers=5, tail=True, ears=True, turned=False):
    """The joints of a standing figure as a network draws them: ``[(name, parent, place)]`` with numbers for names."""
    out, of = [], {}

    def add(key, parent, *at):
        of[key] = len(out)
        out.append((of[parent] if parent else -1, at))

    add("Hips", None, 0, .5, 0)
    add("Spine", "Hips", 0, .58, 0)
    add("Spine1", "Spine", 0, .68, 0)
    add("Neck", "Spine1", 0, .8, 0)
    add("Head", "Neck", 0, .86, 0)
    for side, x in (("Right", -1), ("Left", 1)):   # drawn in no order a name could be told by
        if ears:
            add(f"{side}Ear1", "Head", .06 * x, .95, 0)
            add(f"{side}Ear2", f"{side}Ear1", .08 * x, 1.0, 0)
        if arms:
            add(f"{side}Shoulder", "Spine1", .03 * x, .76, 0)
            add(f"{side}Arm", f"{side}Shoulder", .1 * x, .76, 0)
            add(f"{side}ForeArm", f"{side}Arm", .22 * x, .75, -.01)
            add(f"{side}Hand", f"{side}ForeArm", .34 * x, .76, 0)
            names = {0: [], 1: ["Middle"], 5: ["Thumb", "Index", "Middle", "Ring", "Pinky"]}[fingers]
            for k, f in enumerate(names):
                begin = .35 if f == "Thumb" else .4
                for n in range(1, 4):
                    add(f"{side}Hand{f}{n}", f"{side}Hand{f}{n - 1}" if n > 1 else f"{side}Hand", (begin + .02 * n) * x, .76, .04 - .02 * k if fingers == 5 else 0)
        add(f"{side}UpLeg", "Hips", .06 * x, .46, 0)
        add(f"{side}Leg", f"{side}UpLeg", .07 * x, .26, .01)
        add(f"{side}Foot", f"{side}Leg", .07 * x, .06, -.01)
        add(f"{side}ToeBase", f"{side}Foot", .07 * x, .01, .07)
    if tail:
        for n in range(1, 4):
            add(f"Tail{n}", f"Tail{n - 1}" if n > 1 else "Hips", 0, .48 - .03 * n, -.08 * n)
    at = np.array([p for _, p in out], float)
    if turned:   # the same figure that looks along −Z
        at = at * [-1, 1, -1]
    return list(of), [p for p, _ in out], at


def _named(names, parent, at, mass=None):
    points = np.concatenate([at, [[0, 0, 0], [0, H, 0]]])
    told = rig_finish.names_of(at, parent, np.ones(len(at)) if mass is None else mass, points)
    return [told.get(i, "?") for i in range(len(at))]


@pytest.mark.parametrize("body", [{}, {"fingers": 1}, {"fingers": 0}, {"arms": False}, {"tail": False, "ears": False}, {"turned": True}])
def test_the_bones_are_told_by_what_hangs_where(body):
    names, parent, at = _body(**body)
    assert _named(names, parent, at, np.array([5.0 if n == "Head" else 1.0 for n in names])) == names


def test_what_is_not_told_keeps_its_number():
    names, parent, at = _body()
    parent, at = [*parent, names.index("Spine")], np.vstack([at, [.05, .6, .1]])   # a button on the belly
    assert _named([*names, "?"], parent, at)[-1] == "?"
    # a snake: nothing stands on the floor in a pair, so nothing is guessed
    assert rig_finish.names_of(np.array([[0, .1, -.1 * i] for i in range(8)]), [-1, *range(7)], np.ones(8), np.array([[0, 0, 0], [0, .2, 0.]])) == {}
    assert rig_finish.nameless(["bone_0", "bone_1", "Root"]) and not rig_finish.nameless(["Hips", "Spine", "bone_1"]) and not rig_finish.nameless([])


def _glb(path, doc, arrays):
    """A file of these accessors: ``arrays`` — ``[(values, type)]`` in the order the document names them."""
    pack = rig_finish._Pack()
    for values, kind in arrays:
        pack.put(np.asarray(values), kind)
    pack.doc.update(doc)
    pack.write(path)
    return path


def _boxes(spots):
    """A little box round every one of these places."""
    corners = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float) * .02
    sides = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return np.concatenate([corners + s for s in spots]), np.concatenate([sides + 8 * i for i in range(len(spots))])


@pytest.fixture
def drawn(tmp_path):
    """A model with a picture, moved and made larger by its node, with a shape of its face saved sparsely; and the skeleton drawn for its bare triangles."""
    names, parent, at = _body(fingers=0)
    points, faces = _boxes(at)
    uv = np.random.default_rng(1).random((len(points), 2)).astype("<f4")
    png = b"\x89PNG not really"
    shift = np.array([.5, .25, 0])
    pack = rig_finish._Pack()
    own = ((points - shift) / 2).astype("<f4")
    attributes = {"POSITION": pack.put(own, "VEC3", bounds=True), "NORMAL": pack.put(np.tile(np.array([[0, 0, 1]], "<f4"), (len(points), 1)), "VEC3"), "TEXCOORD_0": pack.put(uv, "VEC2")}
    index = pack.put(faces.reshape(-1).astype("<u2"), "SCALAR", target=34963)
    pack.doc["accessors"].append({"componentType": 5126, "count": len(points), "type": "VEC3", "sparse": {"count": 1, "indices": {"bufferView": pack._view(np.array([3], "<u2").tobytes()), "componentType": 5123},
                                                                                                                   "values": {"bufferView": pack._view(np.array([[0, .1, 0]], "<f4").tobytes())}}})
    pack.doc.update(images=[{"bufferView": pack._view(png), "mimeType": "image/png"}], textures=[{"source": 0}], materials=[{"name": "Fur", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
                    meshes=[{"name": "Cat", "extras": {"targetNames": ["smile"]}, "primitives": [{"attributes": attributes, "indices": index, "material": 0, "targets": [{"POSITION": len(pack.doc["accessors"]) - 1}]}]}],
                    nodes=[{"name": "Cat", "mesh": 0, "translation": shift.tolist(), "scale": [2, 2, 2]}], scenes=[{"nodes": [0]}], scene=0)
    source = tmp_path / "cat.glb"
    pack.write(source)
    static = tmp_path / "static.glb"
    glb_utils.prep_static(source, static)
    # what comes back: the same points in the same order, bones with numbers; two of them are twins of the hips and of the neck
    parent, at = [*parent, 0, names.index("Spine1")], np.vstack([at, at[0], at[names.index("Neck")]])
    n = len(at)
    order = np.repeat(np.arange(n - 2), 8)
    joints = np.zeros((len(points), 4), "<u2")
    joints[:, 0] = np.where(order == 0, n - 2, order)   # the skin of the hips went to their twin
    weights = np.zeros((len(points), 4), "<f4")
    weights[:, 0] = 1
    bones = rig_finish._Pack()
    bind = np.tile(np.eye(4), (n, 1, 1))
    bind[:, :3, 3] = -at
    nodes = [{"name": f"bone_{i}", "translation": (at[i] - (at[parent[i]] if parent[i] >= 0 else 0)).tolist(), **({"children": [k for k in range(n) if parent[k] == i]} if i in parent else {})} for i in range(n)]
    bones.doc.update(meshes=[{"primitives": [{"attributes": {"POSITION": bones.put(points.astype("<f4"), "VEC3"), "JOINTS_0": bones.put(joints, "VEC4"), "WEIGHTS_0": bones.put(weights, "VEC4")}}]}],
                     nodes=[*nodes, {"mesh": 0, "skin": 0}], scenes=[{"nodes": [0, n]}], scene=0,
                     skins=[{"joints": list(range(n)), "inverseBindMatrices": bones.put(bind.transpose(0, 2, 1).reshape(-1, 16).astype("<f4"), "MAT4", target=None)}])
    skeleton = tmp_path / "native.glb"
    bones.write(skeleton)
    return source, skeleton, names, points, uv, png


def test_the_skeleton_is_put_on_the_model_as_it_was_brought(drawn, tmp_path):
    source, skeleton, names, points, uv, png = drawn
    told = rig_finish.dress(source, skeleton, tmp_path / "out.glb")
    assert told == {"named": len(names), "unnamed": [], "twins_removed": 2, "materials": 1, "pictures": 1}
    doc, binary = glb_utils.split_glb((tmp_path / "out.glb").read_bytes())
    prim, read = doc["meshes"][0]["primitives"][0], lambda i: glb_utils.read_accessor(doc, binary, i)
    np.testing.assert_allclose(read(prim["attributes"]["POSITION"]), points, atol=1e-6)
    np.testing.assert_allclose(read(prim["attributes"]["TEXCOORD_0"]), uv)
    np.testing.assert_allclose(read(prim["targets"][0]["POSITION"])[3], [0, .2, 0], atol=1e-6), "the shape of the face grew with the model"
    view = doc["bufferViews"][doc["images"][0]["bufferView"]]
    assert bytes(binary[view["byteOffset"]:view["byteOffset"] + view["byteLength"]]) == png and doc["materials"][0]["name"] == "Fur"
    skin = doc["skins"][0]
    assert sorted(doc["nodes"][j]["name"] for j in skin["joints"]) == sorted(names)
    # the skin of the twin went to the hips; every box goes with its own bone, and at rest nothing moves
    joints = read(prim["attributes"]["JOINTS_0"])[:, 0]
    assert [doc["nodes"][skin["joints"][joints[8 * i]]]["name"] for i in range(len(names))] == names
    world, bind = glb_utils._compute_world_matrices(doc), read(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    for k, j in enumerate(skin["joints"]):
        np.testing.assert_allclose(world[j] @ bind[k], np.eye(4), atol=1e-5)


def _moved(path, target, way, size=1.0, move=(0, 0, 0)):
    """The same drawn skeleton as another program gives it back: turned, of another size, elsewhere."""
    doc, binary = glb_utils.split_glb(path.read_bytes())
    s = rig_finish._skeleton(doc, binary)
    whole = np.eye(4)
    whole[:3, :3], whole[:3, 3] = np.array(way, float) * size, move
    pack = rig_finish._Pack()
    points = s["points"] @ whole[:3, :3].T + whole[:3, 3]
    nodes, roots = rig_finish._nodes({**s, "world": whole @ s["world"]}, s["names"])
    pack.doc.update(meshes=[{"primitives": [{"attributes": {"POSITION": pack.put(points.astype("<f4"), "VEC3"), "JOINTS_0": pack.put(s["joints"].astype("<u2"), "VEC4"), "WEIGHTS_0": pack.put(s["weights"].astype("<f4"), "VEC4")}}]}],
                    nodes=[*nodes, {"mesh": 0, "skin": 0}], scenes=[{"nodes": [*roots, len(nodes)]}], scene=0,
                    skins=[{"joints": list(range(len(nodes))), "inverseBindMatrices": pack.put((s["bind"] @ np.linalg.inv(whole)).transpose(0, 2, 1).reshape(-1, 16).astype("<f4"), "MAT4", target=None)}])
    pack.write(target)
    return target


@pytest.mark.parametrize("way,size,move,angle", [([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], 1, (0, 0, 0), 90), ([[-1, 0, 0], [0, 1, 0], [0, 0, -1]], 1, (0, 0, 0), 180), ([[1, 0, 0], [0, 0, 1], [0, -1, 0]], .01, (3, 0, 1), 90)])
def test_a_skeleton_that_came_back_turned_is_turned_to_the_model(drawn, tmp_path, way, size, move, angle):
    source, skeleton, names, points, *_ = drawn
    told = rig_finish.dress(source, _moved(skeleton, tmp_path / "turned.glb", way, size, move), tmp_path / "out.glb")
    assert told["turned"] == angle and told["named"] == len(names) and not told["unnamed"]
    doc, binary = glb_utils.split_glb((tmp_path / "out.glb").read_bytes())
    prim, skin, read = doc["meshes"][0]["primitives"][0], doc["skins"][0], lambda i: glb_utils.read_accessor(doc, binary, i)
    np.testing.assert_allclose(read(prim["attributes"]["POSITION"]), points, atol=1e-6)
    joints = read(prim["attributes"]["JOINTS_0"])[:, 0]
    assert [doc["nodes"][skin["joints"][joints[8 * i]]]["name"] for i in range(len(names))] == names, "every box goes with its own bone"
    world, bind = glb_utils._compute_world_matrices(doc), read(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    for k, j in enumerate(skin["joints"]):
        np.testing.assert_allclose(world[j] @ bind[k], np.eye(4), atol=1e-4)
        assert "scale" not in doc["nodes"][j]


def test_a_skeleton_of_another_figure_is_refused(drawn, tmp_path):
    source, skeleton, *_ = drawn
    bent = _moved(skeleton, tmp_path / "bent.glb", [[1, .5, 0], [0, 1, 0], [0, .4, 1]])
    with pytest.raises(ValueError, match="не на том месте"):
        rig_finish.dress(source, bent, tmp_path / "out.glb")
    assert not (tmp_path / "out.glb").exists()


def test_a_part_left_out_goes_with_the_skin_beside_it(drawn, tmp_path):
    source, skeleton, names, points, *_ = drawn
    doc, binary = glb_utils.split_glb(source.read_bytes())
    doc["nodes"].append({"name": "Hat", "mesh": 1, "translation": [0, .9, 0], "scale": [.02, .02, .02]})
    doc["meshes"].append({"primitives": [{"attributes": {"POSITION": 0}}]})
    doc["scenes"][0]["nodes"].append(1)
    (tmp_path / "hat.glb").write_bytes(glb_utils.join_glb(doc, bytes(binary)))
    rig_finish.dress(tmp_path / "hat.glb", skeleton, tmp_path / "out.glb", skip=("hat",))
    doc, binary = glb_utils.split_glb((tmp_path / "out.glb").read_bytes())
    hat = doc["meshes"][1]["primitives"][0]["attributes"]
    held = {doc["nodes"][doc["skins"][0]["joints"][j]]["name"] for j in glb_utils.read_accessor(doc, binary, hat["JOINTS_0"])[:, 0]}
    assert held == {"Head"}


def test_the_rig_waits_only_for_the_memory_it_takes():
    needs = lambda **params: motion._rig_needs(motion.RigParams(**params))  # noqa: E731
    assert needs(provider="passthrough_rig") is None, "a ready skeleton is only checked"
    assert needs().vram_gb > 0 and needs(device="cpu").vram_gb == 0 and needs(device="cpu").ram_gb > 0


# ---------- a mesh looked over ----------

def _saved(tmp_path, points, faces, uv_seam=False):
    if uv_seam:   # every triangle has points of its own, as along the seams of a texture
        points, faces = points[faces.reshape(-1)], np.arange(faces.size).reshape(-1, 3)
    pack = rig_finish._Pack()
    pack.doc.update(meshes=[{"primitives": [{"attributes": {"POSITION": pack.put(points.astype("<f4"), "VEC3", bounds=True)}, "indices": pack.put(faces.reshape(-1).astype("<u4"), "SCALAR", target=34963)}]}],
                    nodes=[{"mesh": 0}], scenes=[{"nodes": [0]}], scene=0)
    pack.write(tmp_path / "m.glb")
    return mesh.look(tmp_path / "m.glb")


def _ball(rows=24, around=32):
    """A closed ball one metre high."""
    up, turn = np.linspace(0, np.pi, rows + 1)[1:-1], np.linspace(0, 2 * np.pi, around, endpoint=False)
    points = [[0, .5, 0], *([.5 * np.sin(u) * np.cos(t), .5 * np.cos(u), .5 * np.sin(u) * np.sin(t)] for u in up for t in turn), [0, -.5, 0]]
    at, faces = lambda r, k: 1 + r * around + k % around, []  # noqa: E731
    for k in range(around):
        faces += [[0, at(0, k + 1), at(0, k)], [len(points) - 1, at(rows - 2, k), at(rows - 2, k + 1)]]
        for r in range(rows - 2):
            faces += [[at(r, k), at(r, k + 1), at(r + 1, k)], [at(r, k + 1), at(r + 1, k + 1), at(r + 1, k)]]
    return np.array(points), np.array(faces)


@pytest.mark.parametrize("seam", [False, True])
def test_a_whole_mesh_has_nothing_wrong_even_along_the_seams(tmp_path, seam):
    points, faces = _ball()
    got = _saved(tmp_path, points, faces, seam)
    assert (got["state"], got["pieces"], got["crumbs"], got["holes"], got["wrong"]) == ("ok", 1, [], [], [])
    assert got["triangles"] == len(faces) and got["size"] == [1.0, 1.0, 1.0]


def test_a_crumb_and_a_hole_are_found_with_their_places(tmp_path):
    points, faces = _ball()
    top = np.abs(points[faces][:, :, 1] - .5).max(1) > .12   # the cap of the ball is gone
    crumb, sides = _boxes([[.9, .1, 0]])
    got = _saved(tmp_path, np.concatenate([points, crumb[:4]]), np.concatenate([faces[top], len(points) + np.array([[0, 1, 2], [1, 3, 2], [0, 2, 3], [0, 3, 1]])]))
    assert got["state"] == "warn" and got["pieces"] == 2 and len(got["crumbs"]) == 1 and len(got["holes"]) == 1
    assert got["crumbs"][0]["at"][0] == pytest.approx(.88, abs=.03) and got["holes"][0]["at"][1] == pytest.approx(.37, abs=.06)
    assert [w.split(":")[0] for w in got["wrong"]] == ["Лишние обломки", "Дыры в поверхности"]


def test_a_file_without_a_surface_says_so(tmp_path):
    body = json.dumps({"asset": {"version": "2.0"}, "nodes": []}).encode()
    body += b" " * (-len(body) % 4)
    (tmp_path / "e.glb").write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body)
    assert mesh.look(tmp_path / "e.glb")["state"] == "bad"


def _paw(fingers):
    """A left hand with these fingers, each a tube of three bones along X, and the four chains a drawn skeleton gives it: ``fingers`` — which
    chains lead each tube, half and half when there are two."""
    names, parent, at = ["LeftHand"], [-1], [[0.0, 0, 0]]
    for k, name in enumerate(rig_finish.FINGERS):
        for n in range(3):
            parent.append(0 if n == 0 else len(names) - 1)
            names.append(f"LeftHand{name}{n + 1}")
            at.append([.1 + .1 * n, 0, .1 * k])
    points, faces, joints = [], [], []
    for of in fingers:
        first, turn = len(points), np.linspace(0, 2 * np.pi, 13)[:-1]
        for i, x in enumerate(np.linspace(.1, .4, 13)):
            for a in turn:
                points.append([x, .03 * np.cos(a), .1 * np.mean(of) + .03 * np.sin(a)])
                joints.append(1 + 3 * of[-1 if np.sin(a) > 0 else 0] + min(2, i // 4))
                if i:
                    j = len(points) - 1
                    k = first + 12 * i + (j - first + 1) % 12
                    faces += [[j, k, j - 12], [k, k - 12, j - 12]]
    world = np.tile(np.eye(4), (len(names), 1, 1))
    world[:, :3, 3] = at
    bind = np.linalg.inv(world)
    n = len(points)
    return {"names": names, "parent": parent, "world": world, "bind": bind, "points": np.array(points), "faces": np.array(faces),
            "joints": np.stack([np.array(joints), np.zeros(n, int)], 1), "weights": np.stack([np.full(n, .9), np.full(n, .1)], 1)}


def test_a_finger_with_two_chains_is_left_with_one():
    whole = _paw([[0], [1], [2], [3]])
    same = rig_finish._one_chain_a_finger(whole, whole["names"])
    assert same["shared"] == 0 and same["names"] == whole["names"], "five fingers are five"
    paw = _paw([[0], [1, 2], [3]])
    made = rig_finish._one_chain_a_finger(paw, paw["names"])
    assert made["shared"] == 1 and len(made["names"]) == len(paw["names"]) - 3 and len({k[8:-1] for k in made["names"][1:]} & {"Middle", "Ring"}) == 1
    # the whole finger goes with one chain now, joint by joint, and nothing of the skin is left without a bone
    mine = np.abs(paw["points"][:, 2] - .15) < .04
    led = [made["names"][j] for j in made["joints"][mine, 0]]
    assert {k[8:-1] for k in led} == {"Middle"} and [k[-1] for k in led] == [paw["names"][j][-1] for j in paw["joints"][mine, 0]]
    np.testing.assert_allclose(made["weights"].sum(1), 1)
    # whichever chain is the stronger one, the finger has one name
    paw["weights"][np.isin(paw["joints"][:, 0], [4, 5, 6])] *= .5
    other = rig_finish._one_chain_a_finger(paw, paw["names"])
    assert other["names"] == made["names"] and other["world"][4][2, 3] == pytest.approx(.2) and made["world"][4][2, 3] == pytest.approx(.1)
    assert all(p < k for k, p in enumerate(made["parent"]))


def test_a_finger_does_not_hold_on_to_its_neighbour():
    """Two fingers of one skin with a palm under them; a drawn skeleton gave every point two fifths of the neighbour's bones."""
    s = _paw([[0]])
    x, z = np.meshgrid(np.arange(0, .4001, .01), np.arange(-.03, .1301, .01), indexing="ij")
    keep = (x < .125) | (z < .035) | (z > .065)
    number = np.full(x.shape, -1)
    number[keep] = np.arange(keep.sum())
    a, b, c, d = number[:-1, :-1], number[1:, :-1], number[:-1, 1:], number[1:, 1:]
    whole = (np.minimum(np.minimum(a, b), np.minimum(c, d)) >= 0)
    faces = np.concatenate([np.stack([a[whole], b[whole], d[whole]], 1), np.stack([a[whole], d[whole], c[whole]], 1)])
    x, z = x[keep], z[keep]
    joint, right = np.clip(((x - .1) / .1).astype(int), 0, 2), z > .05
    mine = 1 + 3 * right + joint
    s.update(points=np.stack([x, 0 * x, z], 1), faces=faces, joints=np.stack([mine, 1 + 3 * ~right + joint, 0 * mine], 1), weights=np.tile([.6, .4, 0], (len(x), 1)))
    tips = x > .3       # nothing of the neighbour is at the very tips: from there the way is told
    s["weights"][tips] = [1, 0, 0]
    made = rig_finish._fingers_apart(s, s["names"])

    def hold(first):
        return (made["weights"] * np.isin(made["joints"], [first, first + 1, first + 2])).sum(1)

    other = np.where(right, hold(1), hold(4))
    np.testing.assert_allclose(made["weights"].sum(1), 1)
    assert other[x > .19].max() < 1e-6 and made["freed"] > 0, "a finger above the web is on its own bones only"
    np.testing.assert_allclose(other[x < .1], .4), "the palm is as it was"
    middle = (np.abs(z - .1) < .001) & (x > .095) & (x < .2)
    assert (np.diff(other[middle][np.argsort(x[middle])]) <= 1e-9).all(), "and from the palm to the finger it goes over smoothly"
    # joint by joint: what the second joint of the neighbour held is held by the second joint of the own finger
    row = np.flatnonzero((np.abs(x - .25) < .001) & right)
    assert {s["names"][j] for j, w in zip(made["joints"][row].ravel(), made["weights"][row].ravel()) if w > 1e-6} == {"LeftHandMiddle2"}
    again = rig_finish._fingers_apart(made, made["names"])
    assert np.abs(np.sort(again["weights"], 1) - np.sort(made["weights"], 1))[x > .19].max() < 1e-9


def test_a_point_names_a_bone_once():
    s = _paw([[0], [1, 2], [3]])
    s["joints"][:, 1] = s["joints"][:, 0]
    s["joints"][5] = [4, 7]         # the first joint of the middle finger and of the ring one
    made = rig_finish._one_chain_a_finger(s, s["names"])
    assert not ((made["joints"][:, 0] == made["joints"][:, 1]) & (made["weights"][:, 1] > 0)).any()
    np.testing.assert_allclose(made["weights"], np.tile([1.0, 0], (len(made["weights"]), 1)))
