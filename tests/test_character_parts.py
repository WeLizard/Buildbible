"""The parts of a character's build that change the model itself (V-143): a head put on a body, a face, the file for a game.
Every one is judged on what it has written, opened anew."""
import dataclasses
import io
import json
import subprocess
import types
import zipfile

import numpy as np
import pytest
from PIL import Image

import character_model as figure
from buildbible.extensions.character import body as bodies, face, fbx, heads, join, marks, pack
from buildbible.extensions.motion_studio import glb_utils, poses

QUARTER = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)       # it looks along +X


def turn_of(quarters):
    return np.linalg.matrix_power(QUARTER, quarters)


def places(body):
    return np.concatenate([p.at for p in body.parts])


# ---------- the head on the body ----------

@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    return bodies.read(figure.write(tmp_path_factory.mktemp("body") / "body.glb", figure.parts(tail=False)))


def fine_head(tmp_path, quarters=0, size=6.0, shift=(1, 2, 3), neck=.045):
    """The head alone and finer, as another file has it: of any size, anywhere and maybe turned."""
    at, faces = figure.trunk(2.0, low=.735, neck=neck)
    return bodies.read(figure.write(tmp_path / f"head-{quarters}.glb", [(at, faces, None)], way=turn_of(quarters) * size, shift=shift)), at


@pytest.mark.parametrize("quarters", [0, 1, 2, 3])
def test_a_head_finds_its_size_its_place_and_which_way_it_looks(whole, tmp_path, quarters):
    head, true = fine_head(tmp_path, quarters)
    made = join.make(whole, head)
    m, r = np.array(made.report["found"]), made.report
    off = np.linalg.norm(places(head)[:len(true)] @ m[:3, :3].T + m[:3, 3] - true, axis=1)
    assert off.max() < 0.03 * r["head_height"] and r["turned"] == (-90 * quarters) % 360 and r["welded"]
    assert figure.NECK - .03 < r["seam"]["height"] < figure.CHIN + .01 and .95 < r["seam"]["ratio"] < 1.05 and r["seam"]["colour"] < .03


@pytest.mark.parametrize("low", [.735, .70])
def test_a_longer_neck_does_not_spoil_the_size(whole, tmp_path, low):
    at, faces = figure.trunk(2.0, low=low)
    head = bodies.read(figure.write(tmp_path / "head.glb", [(at, faces, None)], way=6 * np.eye(3), shift=(1, 2, 3)))
    m = np.array(join.make(whole, head).report["found"])
    assert abs(np.linalg.norm(m[:3, 0]) * 6 - 1) < .004
    assert np.linalg.norm(places(head)[:len(at)] @ m[:3, :3].T + m[:3, 3] - at, axis=1).max() < .003


def test_the_neck_has_no_slit_and_one_head_is_left(whole, tmp_path):
    head, _ = fine_head(tmp_path)
    made = join.make(whole, head)
    join.save(made, tmp_path / "joined.glb")
    now = bodies.read(tmp_path / "joined.glb")
    at, first = places(now), np.cumsum([0, *(len(p.at) for p in now.parts)])
    faces = np.concatenate([p.faces + n for p, n in zip(now.parts, first)])
    assert figure.open_edges(places(whole), whole.parts[0].faces) == 0 and figure.open_edges(at, faces) == 0
    assert [n["name"] for n in now.doc["nodes"]] == ["body", "head", "neck"]
    # what is over the cut is of the new head alone
    old = next(p for p in now.parts if now.doc["nodes"][p.node]["name"] == "body")
    assert old.at[np.unique(old.faces), 1].max() < figure.CHIN + .01 and abs(at[:, 1].max() - 1) < .005
    # it is looked at from outside: nothing of it is turned inside out
    v = at[faces]
    assert np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2])).sum() > 0
    for p in now.parts:
        t = p.at[p.faces]
        way, said = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), p.rows["NORMAL"][p.faces].mean(1)
        assert ((way * said).sum(1) >= -1e-9).mean() > .97
    assert join.proof(tmp_path / "joined.glb", made.report, 96).shape == (192, 288, 3)


def test_what_the_person_moved_is_on_top_of_what_was_found(whole, tmp_path):
    head, _ = fine_head(tmp_path)
    top = lambda **by: join.make(whole, head, **by).head.at[:len(places(head))]  # noqa: E731      # without the points of the cut: it goes elsewhere every time
    plain, tall = top(), join.make(whole, head).report["head_height"]
    assert top(size=1.2)[:, 1].max() - plain[:, 1].max() == pytest.approx(.2 * tall, abs=.2 * .03 * tall)
    assert (top(shift=(.1, .05, -.1)) - plain)[plain[:, 1] > .85].mean(0) == pytest.approx(np.array([.1, .05, -.1]) * tall, abs=.004 * tall)
    nose = lambda at: at[np.argmax(at[:, 2])]  # noqa: E731
    assert nose(top(nod=15))[1] < nose(plain)[1] - .01 and nose(top(turn=20))[0] > nose(plain)[0] + .02
    assert not join.make(whole, head, weld=False).report["welded"]


def test_a_thicker_neck_is_brought_to_the_one_of_the_body(whole, tmp_path):
    head, _ = fine_head(tmp_path, neck=.055)
    made = join.make(whole, head)
    join.save(made, tmp_path / "joined.glb")
    now = bodies.read(tmp_path / "joined.glb")
    first = np.cumsum([0, *(len(p.at) for p in now.parts)])
    assert made.report["welded"] and 1.1 < made.report["seam"]["ratio"] < 1.35
    assert figure.open_edges(places(now), np.concatenate([p.faces + n for p, n in zip(now.parts, first)])) == 0


def test_a_neck_hidden_by_a_collar_is_not_sewn_and_the_collar_stays(tmp_path):
    body = bodies.read(figure.write(tmp_path / "collar.glb", [(*figure.trunk(collar=.83), None)]))
    head, _ = fine_head(tmp_path)
    made = join.make(body, head)
    wide = made.body.at[np.unique(made.body.faces)]
    assert np.linalg.norm(wide[:, [0, 2]], axis=1).max() == pytest.approx(.125, abs=.002) and wide[:, 1].max() > .829
    assert made.report["welded"] or "без сшивания" in made.report["notes"][-1]


def rows_of(*widths, ears=0):
    """A figure of rows so wide, from the top down, each of ten lines; the first ``ears`` of them have a gap in the middle."""
    there = np.zeros((len(widths) * 10, 200), bool)
    for i, w in enumerate(widths):
        there[i * 10:i * 10 + 10, 100 - w // 2:100 + w // 2] = True
        if i < ears:
            there[i * 10:i * 10 + 10, 80:120] = False
    return there


LEGS = [70] * 10


@pytest.mark.parametrize("name,figure_of,row", [
    ("a plain neck", rows_of(50, 60, 60, 50, 26, 120, 120, 110, 100, 90, *LEGS), 4),
    ("the hem of a jacket is narrower than the hips, but it is no neck", rows_of(50, 60, 60, 50, 40, 120, 120, 110, 80, 100, 110, *LEGS), 4),
    ("between the ears and the head there is no neck", rows_of(80, 80, 60, 64, 64, 60, 40, 120, 120, 110, 100, *LEGS, ears=2), 6),
    ("a neck under a scarf: where the arms begin", rows_of(50, 60, 60, 60, 60, 60, 130, 130, 120, 100, 100, *LEGS), 6),
])
def test_a_neck_is_told_from_other_narrow_places(name, figure_of, row):
    assert bodies.throat(figure_of) // 10 == row, name


def test_hands_held_up_beside_the_head_do_not_hide_the_neck():
    there = rows_of(50, 60, 60, 50, 26, 120, 120, 110, 100, 90, *LEGS)
    waves = there.copy()
    waves[22:70, 160:175] = waves[60:70, 100:175] = True
    assert bodies.throat(there) // 10 == bodies.throat(waves) // 10 == 4
    waves[22:70, 25:40] = waves[60:70, 25:100] = True
    assert bodies.throat(waves) // 10 == 4
    tail = there.copy()     # it is as high as the chest: nothing is taken off
    tail[80:130, 170:195] = tail[120:130, 100:195] = True
    assert bodies.throat(tail) // 10 == 4 and bodies._hands_off(tail, bodies._narrow(tail)) is None


def test_a_post_has_no_neck():
    assert bodies.throat(rows_of(*[60] * 20)) is None


def test_of_a_head_that_came_with_shoulders_the_head_alone_is_taken(whole, tmp_path):
    head = join.make(whole, fine_head(tmp_path)[0])
    at, faces = figure.trunk(2.0, low=.60)
    at[:, 0] *= 1 + .7 * np.clip((.75 - at[:, 1]) / .04, 0, 1)      # shoulders
    bust = bodies.read(figure.write(tmp_path / "bust.glb", [(at, faces, None)], way=6.0 * np.eye(3), shift=(1, 2, 3)))
    made = join.make(whole, bust)
    assert made.report["head_height"] == pytest.approx(head.report["head_height"], rel=.02) and any("плечи" in n for n in made.report["done"])
    m = np.array(made.report["found"])
    assert np.linalg.norm(places(bust)[:len(at)] @ m[:3, :3].T + m[:3, 3] - at, axis=1).max() < .03 * made.report["head_height"], "it stands where the head of the body was, of the same size"
    new = made.head.at[np.unique(made.head.faces)]
    assert new[:, 1].min() > figure.NECK - .03 and np.ptp(new[:, 0]) < .24, "nothing of its shoulders is left"


def test_a_whole_person_in_place_of_a_head_is_refused(whole, tmp_path):
    with pytest.raises(ValueError, match="вылеплен человек целиком"):
        join.make(whole, bodies.read(figure.write(tmp_path / "person.glb", figure.parts(tail=False), way=3.0 * np.eye(3))))


def made_file(made, tmp_path):
    join.save(made, tmp_path / "made.glb")
    return bodies.read(tmp_path / "made.glb")


def test_a_head_with_a_bun_of_hair_is_no_person(whole, tmp_path):
    """The bun and what is under it look like a small head over a big body."""
    y = np.linspace(.985, 1.08, 24)
    bun = figure.turned(np.stack([0 * y, y, 0 * y], 1), np.where(y < 1.0, .012, .04 * np.sqrt(np.clip(1 - ((y - 1.04) / .04) ** 2, 0, None))), 24)
    pieces = [(*figure.trunk(2.0, low=.735), None), (*bun, None)]
    made = join.make(whole, bodies.read(figure.write(tmp_path / "bun.glb", pieces, way=6.0 * np.eye(3))))
    assert not made.report["done"] and made.report["apart"] < .03
    assert 1.07 < places(made_file(made, tmp_path))[:, 1].max() < 1.09, "the bun is there and the head has kept its size"


def drawn(path, size, *shapes, ground=(225, 225, 225)):
    from PIL import ImageDraw

    made = Image.new("RGB", size, ground)
    for kind, spot, colour in shapes:
        getattr(ImageDraw.Draw(made), kind)(spot, fill=colour)
    made.save(path)
    return path


def test_the_head_is_found_on_a_drawing(tmp_path):
    skin, coat = (200, 130, 100), (60, 60, 140)
    head, neck, trunk = ("ellipse", (160, 60, 240, 160), skin), ("rectangle", (186, 150, 214, 185), skin), ("rectangle", (130, 180, 270, 560), coat)
    waves = [("rectangle", (300, 90, 330, 230), coat), ("rectangle", (200, 200, 330, 230), coat)]
    for name, more in (("plain", []), ("waves", waves)):
        left, top, right, bottom = heads.box(drawn(tmp_path / f"{name}.png", (400, 600), head, neck, trunk, *more))
        assert 60 < left * 400 < 160 and 240 < right * 400 < 340 and top * 600 < 60 and 165 < bottom * 600 < 260, name
        assert (right - left) * 400 == pytest.approx((bottom - top) * 600, abs=2), "a square"
    # a head alone, an empty sheet and a picture full of things: there is nothing to cut out
    assert heads.box(drawn(tmp_path / "head.png", (400, 400), ("ellipse", (60, 40, 340, 330), skin), ("rectangle", (150, 300, 250, 399), skin))) is None
    assert heads.box(drawn(tmp_path / "none.png", (400, 400))) is None


@pytest.mark.parametrize("ground", ["taken away", "round corners"])
def test_a_ground_that_was_taken_away_is_told_from_a_card_with_round_corners(tmp_path, ground):
    """The hair is black, and so are the points that are not there: the colours alone would lose it."""
    from PIL import ImageDraw

    card = Image.new("L", (400, 600), 0)
    if ground == "taken away":
        made, see = Image.new("RGB", (400, 600), (0, 0, 0)), ImageDraw.Draw(card)
        see.ellipse((150, 40, 250, 160), fill=255), see.rectangle((186, 150, 214, 185), fill=255), see.rectangle((60, 180, 399, 599), fill=255)      # down to the very corner
    else:
        made = Image.new("RGB", (400, 600), (225, 225, 225))
        ImageDraw.Draw(card).rounded_rectangle((0, 0, 399, 599), 40, fill=255)
    draw = ImageDraw.Draw(made)
    draw.rectangle((60, 180, 399, 599), fill=(60, 60, 140)), draw.rectangle((186, 150, 214, 185), fill=(200, 130, 100))
    draw.ellipse((150, 40, 250, 160), fill=(0, 0, 0) if ground == "taken away" else (200, 130, 100))
    made.putalpha(card)
    made.save(tmp_path / "a.png")
    left, top, right, bottom = heads.box(tmp_path / "a.png")
    assert left * 400 < 150 and right * 400 > 250 and top * 600 < 40 and 165 < bottom * 600 < 260


def test_a_picture_that_cannot_be_read_says_so(tmp_path):
    (tmp_path / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n and nothing more")
    with pytest.raises(ValueError, match="не читается"):
        heads.box(tmp_path / "a.png")


def test_a_staff_beside_a_head_without_a_neck_is_not_cut(tmp_path):
    y = np.linspace(.30, 1.15, 90)
    staff = figure.turned(np.stack([0 * y + .14, y, 0 * y], 1), np.where((y > .30) & (y < 1.15), .008, 0), 12)
    body = bodies.read(figure.write(tmp_path / "staff.glb", [(*figure.trunk(collar=.83), None), (*staff, None)]))
    head, _ = fine_head(tmp_path)
    made = join.make(body, head)
    left = made.body.at[np.unique(made.body.faces)]
    held = left[np.linalg.norm(left[:, [0, 2]] - [.14, 0], axis=1) < .0085]
    assert held[:, 1].max() > 1.14 and np.diff(np.sort(np.unique(held[:, 1].round(4)))).max() < .012, "the staff is whole"
    rest = left[np.linalg.norm(left[:, [0, 2]] - [.14, 0], axis=1) > .02]
    assert rest[:, 1].max() < .9, "and of the old head nothing is left"


def test_a_model_of_points_alone_has_no_surface(tmp_path):
    from buildbible.extensions.motion_studio import glb_utils

    doc, binary = glb_utils.split_glb(figure.write(tmp_path / "a.glb", [(*figure.trunk(), None)]).read_bytes())
    doc["accessors"][doc["meshes"][0]["primitives"][0]["indices"]]["count"] = 0
    (tmp_path / "b.glb").write_bytes(glb_utils.join_glb(doc, binary))
    with pytest.raises(ValueError, match="нет поверхности"):
        bodies.read(tmp_path / "b.glb")


def test_of_the_old_head_nothing_is_left_when_the_new_one_stands_aside(whole, tmp_path):
    head, _ = fine_head(tmp_path)
    made = join.make(whole, head, shift=(.38, .15, 0))
    left = made.body.at[np.unique(made.body.faces)]
    assert left[:, 1].max() < figure.CHIN, "no chin of it sticks out of the neck"
    assert not made.report["welded"] and "мимо шеи" in made.report["notes"][0] and len(made.report["notes"]) == 1


def test_a_head_of_somebody_else_is_refused(whole, tmp_path):
    at, faces = figure.turned(np.stack([np.linspace(0, 1, 30), np.zeros(30), np.zeros(30)], 1), np.array([0, *np.full(28, .03), 0]), 12, (1, 0, 0))
    stick = bodies.read(figure.write(tmp_path / "stick.glb", [(at, faces, None)]))
    with pytest.raises(ValueError, match="не нашлось своей головы"):
        join.make(whole, stick)


# ---------- the file for a game ----------

def packed(source, target, **ask):
    def run(argv):
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
    return pack.pack(source, target, "node", run, **ask)


def rows(report):
    return {r["id"]: r for r in report["rows"]}


def test_a_character_that_lies_wrong_comes_out_right(tmp_path):
    """Three metres tall, looks aside, under the floor, its bones counted in centimetres, five bones to a point."""
    source = figure.write(tmp_path / "wrong.glb", figure.parts(), bones=True, way=QUARTER * 3, shift=(5, -1, 2), over=.01, more=1)
    assert bodies.read(source).front == pytest.approx([1, 0, 0], abs=1e-6)
    report = packed(source, tmp_path / "game.glb", height=1.5)
    told, now = rows(report), bodies.read(tmp_path / "game.glb")
    at = places(now)
    assert {k: r["state"] for k, r in told.items() if r["state"] != "ok"} == {"face": "warn"}, told      # it has no face yet
    assert np.ptp(at[:, 1]) == pytest.approx(1.5, abs=.001) and at[:, 1].min() == pytest.approx(0, abs=.001) and now.front == pytest.approx([0, 0, 1], abs=1e-6)
    straight = bodies.read(figure.write(tmp_path / "right.glb", figure.parts(), bones=True))
    assert np.abs(at - places(straight) * 1.5 - (at - places(straight) * 1.5).mean(0)).max() < 1e-3
    joints = now.doc["skins"][0]["joints"]
    assert all(np.allclose(np.linalg.norm(m[:3, :3], axis=0), 1, atol=1e-4) for m in np.array(glb_utils._compute_world_matrices(now.doc))[joints])
    assert not any("JOINTS_1" in p.rows for p in now.parts) and len(report["done"]) == 6
    assert "хвост" in told["springs"]["value"] and now.doc["extensions"]["VRMC_springBone"]["springs"]


def test_the_same_character_is_given_as_fbx_with_its_pictures(living, tmp_path):
    """Read by its own loader the second file has every bone, shape and movement of the first, in the same places."""
    report = packed(living[0] / "face.glb", tmp_path / "game.glb", height=1.7, other=tmp_path / "fbx.zip")
    row = rows(report)["fbx"]
    assert row["state"] == "ok" and "качание" in row["note"] and "Нормали форм лица" in row["note"], row
    with zipfile.ZipFile(tmp_path / "fbx.zip") as z:
        assert z.namelist()[0] == "character.fbx" and {n.partition("_")[0] for n in z.namelist()[1:]} == {"character"} and len(z.namelist()) == 1 + 2
        data = z.read("character.fbx")
    assert data.startswith(b"Kaydara FBX Binary") and b"jawOpen" in data and b"character_1_basecolor.png" in data


def laid_twice(source, target, moved=False):
    """The same character whose picture lies by the second set of places, the first being of something else; ``moved``: named in the extension that moves a picture."""
    out = pack.Out(*glb_utils.split_glb(source.read_bytes()))
    for prim in out.doc["meshes"][0]["primitives"]:
        attrs = prim["attributes"]
        right = glb_utils.read_accessor(out.doc, out.binary, attrs["TEXCOORD_0"])
        attrs["TEXCOORD_1"], attrs["TEXCOORD_0"] = attrs["TEXCOORD_0"], out.put((right[::-1] * .31).astype("<f4"), "VEC2")
    for material in out.doc["materials"]:
        skin = material["pbrMetallicRoughness"]["baseColorTexture"]
        skin.update({"extensions": {"KHR_texture_transform": {"texCoord": 1}}} if moved else {"texCoord": 1})
        material["occlusionTexture"] = {"index": skin["index"]}
    out.write(target)
    return target


@pytest.mark.parametrize("moved", [False, True])
def test_the_picture_of_the_skin_lies_by_the_first_places(tmp_path, moved):
    """An engine reads the first set alone: a skin that lies by the second would come out in tatters there."""
    source = figure.write(tmp_path / "rig.glb", figure.parts(), bones=True)
    twice = laid_twice(source, tmp_path / "twice.glb", moved)
    report = packed(twice, tmp_path / "game.glb", other=tmp_path / "fbx.zip")
    uv = lambda path, n="TEXCOORD_0": [p.rows[n] for p in bodies.read(path).parts]  # noqa: E731
    assert all(np.array_equal(a, b) for a, b in zip(uv(tmp_path / "game.glb"), uv(source))), "the places of the skin are the first ones"
    assert all(np.array_equal(a, b) for a, b in zip(uv(tmp_path / "game.glb", "TEXCOORD_1"), uv(twice))), "the others are kept"
    for material in bodies.read(tmp_path / "game.glb").doc["materials"]:
        assert [pack._maps({k: material[k]})[0].get("texCoord", 0) for k in ("pbrMetallicRoughness", "occlusionTexture")] == [0, 1], "every picture still lies by its own"
    assert "развёртке" in " ".join(report["done"]) and rows(report)["fbx"]["state"] == "ok"
    assert not [d for d in packed(source, tmp_path / "plain.glb")["done"] if "развёртке" in d]


def test_a_sheet_puts_the_skin_where_the_file_says(tmp_path):
    source = figure.write(tmp_path / "rig.glb", figure.parts(), bones=True)
    for name, model in (("one", source), ("two", laid_twice(source, tmp_path / "twice.glb"))):
        poses.prove(model, tmp_path / name, "node", node)
    one, two = (np.asarray(Image.open(tmp_path / n / "sheet.png")) for n in ("one", "two"))
    assert np.array_equal(one, two) and len(np.unique(one.reshape(-1, 3), axis=0)) > 50


def test_two_materials_of_one_name_keep_their_own_pictures_on_a_sheet(tmp_path):
    """A head and a body made by one program call their materials the same."""
    source = figure.write(tmp_path / "rig.glb", figure.parts(), bones=True)
    doc, data = glb_utils.split_glb(source.read_bytes())
    out = pack.Out(doc, data)
    blue = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 30, 240)).save(blue, "PNG")
    out.doc["images"].append({"bufferView": out.view(blue.getvalue()), "mimeType": "image/png"})
    out.doc["textures"].append({"source": len(out.doc["images"]) - 1})
    first = out.doc["materials"][0]
    out.doc["materials"].append({"name": first.get("name", ""), "pbrMetallicRoughness": {"baseColorTexture": {"index": len(out.doc["textures"]) - 1}}})
    lone = {**out.doc["meshes"][0]["primitives"][0]}
    index = glb_utils.read_accessor(out.doc, out.binary, lone["indices"]).reshape(-1)
    half = len(index) // 6 * 3
    for part, material in ((index[:half], 0), (index[half:], len(out.doc["materials"]) - 1)):
        out.doc["meshes"][0]["primitives"].append({**lone, "attributes": dict(lone["attributes"]), "indices": out.put(part.astype("<u4"), "SCALAR", target=34963), "material": material})
    del out.doc["meshes"][0]["primitives"][0]
    out.write(tmp_path / "two.glb")
    for name in ("rig", "two"):
        poses.prove(tmp_path / f"{name}.glb", tmp_path / name, "node", node)
    blue_in = lambda n: (lambda a: float(((a[..., 2] > a[..., 0] + 60) & (a[..., 2] > 60)).mean()))(np.asarray(Image.open(tmp_path / n / "sheet.png")).astype(int))  # noqa: E731
    skin_in = lambda n: (lambda a: float((a[..., 0] > a[..., 2] + 40).mean()))(np.asarray(Image.open(tmp_path / n / "sheet.png")).astype(int))  # noqa: E731
    assert blue_in("rig") == 0 and blue_in("two") > .01 and skin_in("two") > .01


def test_a_seam_of_the_picture_does_not_tear_the_skin_in_fbx(living, tmp_path):
    """GLB has two points on a seam, FBX one: an editor of meshes would open a skin cut to pieces. The lips are apart and stay so."""
    def points(source):
        return fbx.write(source, tmp_path)["points"]

    out = pack.Out(*glb_utils.split_glb((living[0] / "rigged.glb").read_bytes()))
    prim, read = out.doc["meshes"][0]["primitives"][0], lambda i: glb_utils.read_accessor(out.doc, out.binary, i)
    whole = points(living[0] / "rigged.glb")
    torn = read(prim["indices"]).reshape(-1)              # every corner of every face is a point of its own
    prim["attributes"] = {n: out.put(read(a)[torn], out.doc["accessors"][a]["type"], bounds=n == "POSITION") for n, a in prim["attributes"].items()}
    prim["indices"] = out.put(np.arange(len(torn), dtype="<u4"), "SCALAR", target=34963)
    out.write(tmp_path / "torn.glb")
    assert points(tmp_path / "torn.glb") == whole < len(torn) / 4

    doc, data = glb_utils.split_glb((living[0] / "face.glb").read_bytes())
    prim = doc["meshes"][0]["primitives"][0]
    joined = fbx._Points([{"at": glb_utils.read_accessor(doc, data, prim["attributes"]["POSITION"]).astype(float), "normal": None,
                           "targets": [{n: glb_utils.read_accessor(doc, data, a).astype(float) for n, a in t.items()} for t in prim["targets"]]}])
    at, jaw = (glb_utils.read_accessor(doc, data, a).astype(float) for a in (prim["attributes"]["POSITION"], prim["targets"][doc["meshes"][0]["extras"]["targetNames"].index("jawOpen")]["POSITION"]))
    place = np.unique(np.round(at / 1e-6), axis=0, return_inverse=True)[1].ravel()
    far = [np.ptp(jaw[place == k], axis=0).max() for k in np.unique(place[np.abs(jaw).max(1) > 0])]
    assert max(far) > .001, "the lips part"
    assert all(np.ptp(jaw[joined.of == k], axis=0).max() < 1e-6 for k in np.unique(joined.of[np.abs(jaw).max(1) > 0]))


@pytest.mark.parametrize("spoil,said", [("bone", "Другая"), ("shape", "jawOpen"), ("clip", "Другое"), ("point", "сдвинулись"), ("turn", "сдвинулись")])
def test_an_fbx_that_went_wrong_is_not_given(living, tmp_path, monkeypatch, spoil, said):
    """It is spoilt while it is written: the comparison has to find it, or it proves nothing."""
    write = fbx.write

    def wrong(source, folder):
        out = pack.Out(*glb_utils.split_glb(source.read_bytes()))
        mesh, clip = out.doc["meshes"][0], out.doc["animations"][0]
        if spoil == "bone":
            next(n for n in out.doc["nodes"] if n["name"] == "Head")["name"] = "Другая"
        elif spoil == "shape":
            mesh["extras"]["targetNames"] = [n.replace("jawOpen", "jaw") for n in mesh["extras"]["targetNames"]]
        elif spoil == "clip":
            clip["name"] = "Чужое"
        elif spoil == "point":
            at = mesh["primitives"][0]["attributes"]["POSITION"]
            mesh["primitives"][0]["attributes"]["POSITION"] = out.put(glb_utils.read_accessor(out.doc, out.binary, at) + np.float32([.01, 0, 0]), "VEC3", bounds=True)
        else:
            sampler = clip["samplers"][0]
            sampler["output"] = out.put(np.roll(glb_utils.read_accessor(out.doc, out.binary, sampler["output"]), 1, 0), "VEC4", target=None)
        out.write(tmp_path / "spoilt.glb")
        return write(tmp_path / "spoilt.glb", folder)

    monkeypatch.setattr(fbx, "write", wrong)
    report = packed(living[0] / "face.glb", tmp_path / "game.glb", other=tmp_path / "fbx.zip")
    row = rows(report)["fbx"]
    assert row["state"] == "warn" == report["state"] and (said in row["note"] or spoil in ("bone", "clip") and "нет: " in row["note"]) and not (tmp_path / "fbx.zip").exists(), row


@pytest.mark.parametrize("way", ["LINEAR", "STEP", "CUBICSPLINE"])
def test_a_wide_turn_goes_the_same_way_in_fbx(tmp_path, way):
    """Its curves are angles: between two far keys they would go another way than the turn of the first file."""
    out = pack.Out(*glb_utils.split_glb(figure.write(tmp_path / "rig.glb", figure.parts(), bones=True).read_bytes()))
    turn = np.array([[0, 0, 0, 1], [.6, .5, .3, .55], [-.2, .9, -.35, -.1]], "<f4")
    turn /= np.linalg.norm(turn, axis=1, keepdims=True)
    if way == "CUBICSPLINE":
        turn = np.stack([np.full_like(turn, .1), turn, np.full_like(turn, -.2)], 1).reshape(-1, 4)
    sampler = out.doc["animations"][0]["samplers"][0]
    sampler.update(output=out.put(turn, "VEC4", target=None), interpolation=way)
    out.write(tmp_path / "wide.glb")
    assert rows(packed(tmp_path / "wide.glb", tmp_path / "game.glb", other=tmp_path / "fbx.zip"))["fbx"]["state"] == "ok"


def test_a_character_that_is_right_is_not_touched(tmp_path):
    source = figure.write(tmp_path / "right.glb", figure.parts(tail=False), bones=True)
    report = packed(source, tmp_path / "game.glb")
    assert report["done"] == [] and rows(report)["height"]["state"] == "warn" and rows(report)["springs"]["value"] == "нет"
    old, new = (glb_utils.split_glb(p.read_bytes())[0] for p in (source, tmp_path / "game.glb"))
    assert [n.get("translation") for n in old["nodes"]] == [n.get("translation") for n in new["nodes"]]


@pytest.mark.parametrize("spoil,row", [("bone", "bones"), ("point", "shape"), ("weights", "weights"), ("picture", "look"), ("clip", "clips"), ("floor", "stand")])
def test_a_loss_on_the_way_is_seen(tmp_path, spoil, row):
    """The finished file is spoilt after it was written: the comparison has to find it, or it proves nothing."""
    source = figure.write(tmp_path / "right.glb", figure.parts(), bones=True)
    change = pack.fit(source, tmp_path / "fit.glb")
    out = pack.Out(*glb_utils.split_glb((tmp_path / "fit.glb").read_bytes()))
    prim = out.doc["meshes"][0]["primitives"][0]
    read = lambda i: glb_utils.read_accessor(out.doc, out.binary, i).copy()  # noqa: E731
    if spoil == "bone":
        out.doc["nodes"][5]["name"] = "Другая"
    elif spoil == "point":
        at = read(prim["attributes"]["POSITION"])
        at[100] += .01
        prim["attributes"]["POSITION"] = out.put(at, "VEC3", bounds=True)
    elif spoil == "weights":
        w = read(prim["attributes"]["WEIGHTS_0"])
        w[:40] = 0
        prim["attributes"]["WEIGHTS_0"] = out.put(w, "VEC4")
    elif spoil == "picture":
        out.doc["images"] = [{"uri": "skin.png"}]
    elif spoil == "clip":
        sampler = out.doc["animations"][0]["samplers"][1]
        sampler["output"] = out.put(read(sampler["output"]) * np.float32(1.2), "VEC3", target=None)
    else:
        out.doc["nodes"][2]["translation"][1] += .1
    out.write(tmp_path / "spoilt.glb")
    clean, spoilt = (rows(pack.told(source, tmp_path / f"{n}.glb", change, None)) for n in ("fit", "spoilt"))
    assert clean[row]["state"] == "ok" and spoilt[row]["state"] == "bad", spoilt[row]


def test_a_model_without_bones_goes_to_no_game(tmp_path):
    with pytest.raises(ValueError, match="нет скелета"):
        pack.fit(figure.write(tmp_path / "bare.glb", figure.parts()), tmp_path / "out.glb")


# ---------- the face ----------

@pytest.fixture(scope="module")
def living(tmp_path_factory):
    """The figure with its bones, its points found by the picture and its face made."""
    folder = tmp_path_factory.mktemp("face")
    body = bodies.read(figure.write(folder / "rigged.glb", figure.parts(1.4), bones=True))
    chosen = marks.propose(bodies.front(body), lambda box: bodies.front(body, 640, box), lambda pictures: [None] * len(pictures))
    made = face.make(body, chosen)
    face.save(made, folder / "face.glb")
    return folder, chosen, made


def test_the_face_is_found_by_its_look(living):
    _, chosen, _ = living
    p = {k: np.array(v) for k, v in chosen["points"].items()}
    assert chosen["by"] == "look" and chosen["sure"] > .5 and not marks.even(chosen["points"])
    assert marks.middle(chosen["points"], "l") == pytest.approx([.04, figure.EYES], abs=.006) and marks.middle(chosen["points"], "r") == pytest.approx([-.04, figure.EYES], abs=.006)
    assert p["mouth_mid"] == pytest.approx([0, figure.MOUTH], abs=.006) and p["mouth_l"][0] == pytest.approx(.028, abs=.012)
    assert "перепутаны" in " ".join(marks.even({**chosen["points"], "mouth_l": chosen["points"]["mouth_r"], "mouth_r": chosen["points"]["mouth_l"]}))


def test_an_even_face_has_even_points_and_a_crooked_one_keeps_its_own(living):
    _, chosen, made = living
    line, p = chosen["mirror"], chosen["points"]
    assert set(p) == set(marks.NAMES) and all(marks.twin(k) in p for k in p)
    assert line.even and abs(line.x) < .002 and abs(line.slope) < .02
    for k, v in p.items():
        assert np.allclose(line.other(v), p[marks.twin(k)], atol=1e-6), k
    # the rim follows the drawn eye all the way round
    for k, _ in marks.RING:
        x, y = p[f"eye_l_{k}"]
        assert np.hypot((x - .04) / .021, (y - figure.EYES) / .016) == pytest.approx(1, abs=.16), k
    # half of the face is pushed back: it is no longer the same on both sides
    view = bodies.front(made.body)
    depth = view.depth.copy()
    depth[:, :view.n // 2 - 20] -= np.linspace(.03, .01, view.n // 2 - 20) * (1 + np.sin(np.arange(view.n) / 25))[:, None]
    crooked = marks.by_look(dataclasses.replace(view, depth=depth))
    assert not crooked[2].even


def _drawn_over(view, draw):
    """The same picture of a face with something drawn over it: ``draw(canvas, place, scale)``, where ``place`` turns metres into pixels."""
    import cv2

    scale = 1 / view.step
    place = lambda x, y: tuple(int(round(float(v))) for v in view.pixel(x, y))[::-1]  # noqa: E731
    colour = np.ascontiguousarray(view.colour, dtype=np.float32).copy()
    draw(cv2, colour, place, scale)
    return dataclasses.replace(view, colour=colour)


def test_a_pupil_that_touches_a_black_line_is_still_a_pupil(living):
    """The large eyes of a drawn cat: the pupil runs into the black line of the lid, and the two are one dark spot."""
    view = bodies.front(living[2].body)

    def lids(cv2, colour, place, scale):
        for way in (1, -1):
            cv2.line(colour, place(way * .04, figure.EYES), place(way * .085, figure.EYES + .012), (.02, .02, .02), max(1, int(.004 * scale)))

    points, sure, *_ = marks.by_look(_drawn_over(view, lids))
    assert sure > .5
    assert marks.middle(points, "l") == pytest.approx([.04, figure.EYES], abs=.01) and marks.middle(points, "r") == pytest.approx([-.04, figure.EYES], abs=.01)


def test_a_tuft_of_lashes_is_no_pupil(living):
    """A furry one with thick lashes: they end in a black tuft over the outer corner of the eye, as round and as even as the pupils."""
    view = bodies.front(living[2].body)

    def lashes(cv2, colour, place, scale):
        for way in (1, -1):
            cv2.ellipse(colour, place(way * .071, figure.EYES + .024), (int(.012 * scale), int(.0115 * scale)), 0, 0, 360, (.01, .01, .01), -1)

    points = marks.by_look(_drawn_over(view, lashes)).points
    for side, way in (("l", 1), ("r", -1)):
        assert marks.middle(points, side) == pytest.approx([way * .04, figure.EYES], abs=.01)


def test_the_shade_at_the_roots_of_a_fringe_is_no_brow(living):
    """It is long and level like a brow, and darker, but stands far over the eye."""
    view = bodies.front(living[2].body)
    before = marks.by_look(view).points

    def fringe(cv2, colour, place, scale):
        skin = colour[place(0, figure.EYES + .02)[::-1]]
        for way, side in ((1, "l"), (-1, "r")):
            cv2.ellipse(colour, place(*before[f"brow_{side}_mid"]), (int(.024 * scale), int(.007 * scale)), 0, 0, 360, tuple(float(v) for v in skin * .55), -1)
            cv2.ellipse(colour, place(way * .04, figure.EYES + .058), (int(.026 * scale), int(.012 * scale)), 0, 200, 340, (.02, .02, .02), int(.005 * scale))

    points = marks.by_look(_drawn_over(view, fringe)).points
    for side in "lr":
        assert points[f"brow_{side}_mid"] == pytest.approx(before[f"brow_{side}_mid"], abs=.006)


def test_the_lid_over_the_line_of_the_lashes_is_no_part_of_the_eye(living):
    """The lid of a drawn animal is of another colour than its fur: the eye ends at the black line and not where the lid does."""
    view = bodies.front(living[2].body)

    def lid(cv2, colour, place, scale):
        size = lambda x, y: (int(x * scale), int(y * scale))  # noqa: E731
        for way in (1, -1):
            cv2.ellipse(colour, place(way * .038, figure.EYES + .007), size(.028, .026), 0, 0, 360, (.95, .8, .55), -1)
            cv2.ellipse(colour, place(way * .04, figure.EYES), size(.021, .016), 0, 0, 360, (.98, .98, .98), -1)
            cv2.circle(colour, place(way * .04, figure.EYES), int(.011 * scale), (.07, .08, .1), -1)
            cv2.ellipse(colour, place(way * .04, figure.EYES), size(.022, .017), 0, 180, 360, (.02, .02, .02), max(2, int(.003 * scale)))

    points = marks.by_look(_drawn_over(view, lid)).points
    for side in "lr":
        assert points[f"eye_{side}_top"][1] == pytest.approx(figure.EYES + .017, abs=.004)


def test_a_nose_right_over_the_mouth_is_no_open_mouth(living):
    """The large pink nose of a drawn cat: one full spot down to the line of the mouth, but it begins up at the eyes."""
    view = bodies.front(living[2].body)

    def nose(cv2, colour, place, scale):
        cv2.ellipse(colour, place(0, figure.EYES - .031), (int(.02 * scale), int(.018 * scale)), 0, 0, 360, (.95, .3, .7), -1)

    points = marks.by_look(_drawn_over(view, nose))[0]
    assert points["mouth_mid"] == pytest.approx([0, figure.MOUTH], abs=.008)
    assert points["mouth_l"][1] == pytest.approx(points["mouth_r"][1], abs=.004) and points["mouth_l"][0] > .015


def test_whiskers_are_no_rim_of_an_eye():
    """An eye with a weak rim and a black whisker right under it: the whisker breaks the colour far more, but there is skin before it."""
    import cv2

    picture = np.full((240, 400, 3), .6, np.float32)
    eyes = {"r": (120.0, 120.0, 34.0, 26.0), "l": (120.0, 280.0, 34.0, 26.0)}
    for row, column, a, b in eyes.values():
        cv2.ellipse(picture, (int(column), int(row)), (int(a), int(b)), 0, 0, 360, (.68, .68, .68), -1)
        cv2.circle(picture, (int(column), int(row)), 11, (.05, .05, .05), -1)
        cv2.ellipse(picture, (int(column), int(row)), (45, 35), 0, 20, 160, (.03, .03, .03), 4)
    _clear, rims = marks._contours(types.SimpleNamespace(n=400), picture, eyes, True)
    for side, (row, column, a, b) in eyes.items():
        assert np.hypot((rims[side][:, 1] - column) / a, (rims[side][:, 0] - row) / b) == pytest.approx(1, abs=.15), side


def test_the_reader_leads_to_the_place_and_the_picture_gives_the_rim(living, monkeypatch):
    """Two dark buttons on the cheeks look more like pupils than the eyes do. The reader has seen the face, though it draws the eyes small and
    beside the real ones: the eyes are looked for near them."""
    view = bodies.front(living[2].body)
    monkeypatch.setattr(marks, "of_reader", lambda _view, answer: answer)

    def buttons(cv2, colour, place, scale):
        for way in (1, -1):
            cv2.circle(colour, place(way * .055, figure.EYES - .05), int(.023 * scale), (1, 1, 1), -1)
            cv2.circle(colour, place(way * .055, figure.EYES - .05), int(.013 * scale), (0, 0, 0), -1)

    drawn = _drawn_over(view, buttons)
    fooled = marks.propose(drawn, lambda box: drawn, lambda pictures: [None] * len(pictures))["points"]
    assert marks.middle(fooled, "l")[1] < figure.EYES - .03, "the buttons do not deceive the search, so this test proves nothing"
    middle = np.array([0, figure.EYES])
    said = {k: tuple(middle + (np.array(v) - middle) * ([.75, .5] if k.startswith("eye_") else 1)) for k, v in living[1]["points"].items()}
    found = marks.propose(drawn, lambda box: drawn, lambda pictures: [said] * len(pictures))
    for k, _ in marks.RING:
        x, y = found["points"][f"eye_l_{k}"]
        assert np.hypot((x - .04) / .021, (y - figure.EYES) / .016) == pytest.approx(1, abs=.2), k
    # a mouth or a braid taken for a face stands on its side
    stood = {k: (v[1] - figure.EYES, v[0] + figure.EYES) for k, v in said.items()}
    assert marks.propose(view, lambda box: view, lambda pictures: [stood] * len(pictures))["by"] == "look"


def test_a_point_set_by_a_person_sets_its_twin_and_what_hangs_on_it(living):
    _, chosen, made = living
    view, line, p = bodies.front(made.body), chosen["mirror"], chosen["points"]
    up = {"eye_l_top": (p["eye_l_top"][0], p["eye_l_top"][1] + .006), "chin": (.004, p["chin"][1])}
    both = marks.moved(view, p, up, line)
    assert both["eye_l_top"] == up["eye_l_top"] and np.allclose(both["eye_r_top"], line.other(up["eye_l_top"]))
    assert abs(both["chin"][0] - line.x) < 1e-6, "a point of the middle stays on the middle line"
    assert both["fold_l_top"][1] > p["fold_l_top"][1] + .003 and both["fold_r_top"][1] > p["fold_r_top"][1] + .003, "the fold goes along with the eye"
    alone = marks.moved(view, p, up, None)
    assert alone["eye_r_top"] == p["eye_r_top"] and alone["chin"][0] == .004


def test_no_point_is_there_for_nothing(living):
    """Each of the points changes how the face moves, or it would only be asked of a person in vain."""
    _, chosen, made = living
    view, e = made.face.view, made.face.e
    at = np.concatenate([p.at @ made.body.frame.T for p in made.body.parts])
    at = at[(at[:, 1] > .7) & (at[:, 2] > made.face.zm - .8 * e)]
    at = at[:: max(1, len(at) // 2500)]
    lip, head = np.where(at[:, 1] > figure.MOUTH, 1.0, -1.0), np.ones(len(at))
    calm = np.concatenate([d for d in face.moves(made.face, at, lip, head).values()])
    lids = np.concatenate(_lids(made.face))
    idle = []
    for name in marks.NAMES:
        far = 0.0
        for way in (1, -1):         # some have an end they do not go beyond
            x, y = chosen["points"][name]
            own = face.Face(view, {**chosen["points"], name: (x + way * .05 * e, y + way * .07 * e)}, stands_open=False)
            now = np.concatenate([d for d in face.moves(own, at, lip, head).values()])
            far = max(far, np.abs(now - calm).max() / e, np.abs(np.concatenate(_lids(own)) - lids).max() / e)
            if far > .002:
                break
        else:
            idle.append((name, round(float(far), 4)))
    assert not idle


def _lids(own):
    extra = face.Extra()
    face.lids(own, extra)
    return [*extra.at, *(d for rows_ in extra.move.values() for _, d in rows_)]


def test_mixed_up_points_are_told_in_words(living):
    p = living[1]["points"]
    swapped = {**p, "eye_l_top_in": p["eye_l_low_out"], "eye_l_low_out": p["eye_l_top_in"]}
    assert "Точки левого глаза перепутаны" in " ".join(marks.even(swapped))
    assert "линии рта перепутаны" in " ".join(marks.even({**p, "mouth_l_half": p["mouth_r_half"], "mouth_r_half": p["mouth_l_half"]}))


def test_every_shape_moves_its_own_half_and_nothing_else(living):
    folder, _, made = living
    judged = {s["id"]: s for s in face.judged(made)}
    assert list(judged) == face.SHAPES and not [s for s in judged.values() if "не двигает" in s["note"] or "другую" in s["note"]]
    now = bodies.read(folder / "face.glb")
    mesh = next(m for m in now.doc["meshes"] if (m.get("extras") or {}).get("targetNames"))
    assert set(face.SHAPES) <= set(mesh["extras"]["targetNames"])
    # what is not the face stands still in every shape
    names = mesh["extras"]["targetNames"]
    for p in now.parts:
        for name, target in zip(names, p.targets):
            assert np.abs(target["POSITION"][p.at[:, 1] < .7]).max(initial=0) < 1e-6, name


def test_the_eyes_close_and_the_mouth_opens_and_closes(living):
    _, _, made = living
    frame, e = made.body.frame, made.face.e

    def gap(**strengths):
        """How far the lips are apart in the middle of the mouth."""
        at, _ = face.mixed(made, strengths)
        out = []
        for i, lip in made.lips.items():
            q, rest = at[i] @ frame.T, made.body.parts[i].at @ frame.T
            near = (np.abs(rest[:, 0]) < .1 * e) & (np.abs(rest[:, 1] - made.face.line(rest[:, 0])) < 1e-6)
            out += [(q[near & (lip > 0), 1].mean(), q[near & (lip < 0), 1].mean())]
        up, low = out[0]
        return (up - low) / e
    assert abs(gap()) < 1e-6 and gap(jawOpen=1) > .2 and abs(gap(jawOpen=1, mouthClose=1)) < .05
    view = lambda **s: _seen(made, s)  # noqa: E731
    black = lambda seen: (seen.colour.max(2) < .25)[seen.part >= 0].mean()  # noqa: E731
    assert black(view()) > 4 * black(view(eyeBlinkLeft=1, eyeBlinkRight=1)), "the lids cover the pupils"


def test_a_shut_lid_carries_the_lashes_of_the_open_eye(living):
    """They are drawn on the rim and stay there: a lid with a thin line on its edge looked like a patch under them."""
    import copy

    made = living[2]
    skin = tuple(float(v) for v in face.lids(made.face, face.Extra())["lid_l"].mean(0))

    def with_rim(*lines):
        def draw(cv2, colour, place, scale):
            for side in "lr":
                rim = made.face.outline(side, 1.1)
                above = np.array([place(*v) for v in rim[rim[:, 1] > made.face.p[f"eye_{side}_in"][1]]])
                for paint, wide in lines:
                    cv2.polylines(colour, [above[np.argsort(above[:, 0])]], False, paint, int(wide * scale))
        one = copy.copy(made.face)
        one.view = _drawn_over(made.face.view, draw)
        return face.lids(one, face.Extra())
    bare, own = with_rim((skin, .03)), with_rim((skin, .03), ((.12, .02, .02), .007))
    for side in "lr":
        thin, thick = bare[f"lash_{side}"], own[f"lash_{side}"]
        assert thick[3] > max(1.5 * thin[3], .12) and thick[:3] == pytest.approx([.12, .02, .02], abs=.03), "of their colour and as thick as they are"
        assert np.median(own[f"lid_{side}"]) == pytest.approx(np.median(bare[f"lid_{side}"]), abs=.05), "and the lid is still of the colour of the skin"


def _at_once(f, x, y):
    """Points of the skin of a face with what every shape does to them."""
    x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
    at = np.stack([x, y, f.high(x, y)], 1)
    return face.moves(f, at, np.ones(len(at)), np.ones(len(at)))


def test_the_lips_take_their_roundness_with_them(living):
    """The corners go down: a full upper lip goes with them. Its points slid over the old roundness, and that stayed over the mouth as a dark roll."""
    import dataclasses

    f = living[2].face
    rows, columns = np.mgrid[:f.view.n, :f.view.n]
    x, y = f.view.place(rows, columns)
    full = .06 * f.e * np.exp(-((y - f.line(x[0]) - .5 * f.up) / (.5 * f.up)) ** 2) * np.exp(-(f.across(x) / 1.1) ** 6)
    round_ = face.Face(dataclasses.replace(f.view, depth=f.view.depth + full), f.p, stands_open=f.open)
    where = np.linspace(-.8, .8, 9) * f.w / 2 + f.xm
    for high in (.2, .5, .9):
        flat, own = (_at_once(k, where, f.line(where) + high * f.up) for k in (f, round_))
        for name in ("mouthFrownLeft", "mouthFrownRight", "mouthSmileLeft", "mouthSmileRight"):
            assert np.abs(own[name][:, 2] - flat[name][:, 2]).max() < .012 * f.e, name


def test_a_brow_that_rises_leaves_the_lashes_on_the_lid(living):
    f = living[2].face
    for side, k in (("Left", "l"), ("Right", "r")):
        for share in (-.6, 0, .6):
            x = f.eye[k][0] + share * f.a[k]
            rim, brow = float(f.roof[k](x)), np.interp(abs(x), *zip(*sorted((abs(f.p[f"brow_{k}_{j}"][0]), f.p[f"brow_{k}_{j}"][1]) for j in ("in", "mid", "out"))))
            y = np.concatenate([[f.eye[k][1] - 1.6 * f.b[k], f.eye[k][1], rim, rim + .15 * (brow - rim)], np.linspace(rim, brow, 12)])
            got = _at_once(f, x, y)
            up = (got["browInnerUp"] + got[f"browOuterUp{side}"])[:, 1]
            assert up[-1] > .08 * f.e and np.abs(up[:4]).max() < .06 * up[-1], "the eye, its rim, the lashes over it and the cheek stay"
            assert (np.diff(up[4:]) > -1e-9).all() and np.diff(up[4:]).max() < .22 * up[-1], "the skin is drawn over the whole way to the brow"


def _seen(made, strengths):
    """The two eyes with these shapes on."""
    import cv2
    parts, built = face.mixed(made, strengths)
    body = made.body
    own = cv2.imdecode(np.frombuffer(face.painted(made.skins), np.uint8), cv2.IMREAD_COLOR)[..., ::-1].astype(np.float32) / 255
    bare = [bodies.Part(p.node, p.mesh, p.prim, at, p.faces, p.turn, p.head, p.rows, [], p.material) for p, at in zip(body.parts, parts)]
    bare.append(bodies.Part(0, 0, 0, built @ body.frame, np.concatenate(made.extra.faces), face.extra_turn, np.ones(made.extra.many), {"TEXCOORD_0": np.concatenate(made.extra.uv)}, [], -1))
    return bodies.front(bodies.Body(body.doc, body.binary, bare, body.front, body.head, body.frame, {**body.pictures, -1: (own, np.ones(3), 0)}), 200, (-.065, .88, .065, .92))


def test_a_face_goes_into_the_file_for_a_game_whole(living, tmp_path):
    report = packed(living[0] / "face.glb", tmp_path / "game.glb", height=1.7)
    told = rows(report)
    assert report["state"] == "ok" and set(face.SHAPES) <= set(report["shapes"]) and "52" in told["face"]["note"], report["rows"]


@pytest.mark.parametrize("material", [{"emissiveTexture": {"index": 0}, "emissiveFactor": [.5, .5, .5], "pbrMetallicRoughness": {"baseColorFactor": [0, 0, 0, 1]}},
                                      {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "baseColorFactor": [.5, .5, .5, 1]}}])
def test_an_eyelid_is_of_the_colour_of_a_skin_its_material_darkens(living, tmp_path, material):
    """A skin that shines by itself at half of its picture: the eyelid was dimmed twice and came out nearly black."""
    _, chosen, plain = living
    body = dataclasses.replace(plain.body, doc={**plain.body.doc, "materials": [{"name": "Skin", **material}]}, pictures={})
    face.save(face.make(body, chosen), tmp_path / "face.glb")
    back = bodies.read(tmp_path / "face.glb")
    seen = []
    for one, half in ((bodies.read(living[0] / "face.glb"), 1), (back, .5)):
        own, factor, _ = bodies.picture(one, len(one.doc["materials"]) - 1)
        seen.append(own[20:50, 10:54].mean((0, 1)) * factor / half)
    assert np.abs(seen[0] - seen[1]).max() < .02, seen


def test_everything_built_in_a_face_has_a_way_to_look(living):
    """The corners of the eyelids had normals of no length: a game shades such a place black."""
    doc, data = glb_utils.split_glb((living[0] / "face.glb").read_bytes())
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            long = np.linalg.norm(glb_utils.read_accessor(doc, data, prim["attributes"]["NORMAL"]), axis=1)
            assert np.abs(long - 1).max() < 1e-3


def test_the_bone_of_the_head_is_the_one_that_leads_the_skin(tmp_path):
    """A generated rig calls its helpers a head too, and the skin follows a bone of another name in the same place."""
    path = figure.write(tmp_path / "rig.glb", figure.parts(), bones=True)
    out = pack.Out(*glb_utils.split_glb(path.read_bytes()))
    nodes, skin = out.doc["nodes"], out.doc["skins"][0]
    head = next(i for i, n in enumerate(nodes) if n["name"] == "Head")
    nodes[head]["name"] = "DEF-spine.006"
    nodes.append({"name": "MCH-ROT-head", "translation": nodes[head]["translation"]})
    next(n for n in nodes if head in n.get("children", []))["children"].append(len(nodes) - 1)
    back = glb_utils.read_accessor(out.doc, out.binary, skin["inverseBindMatrices"])
    skin["joints"].append(len(nodes) - 1)
    skin["inverseBindMatrices"] = out.put(np.concatenate([back, back[skin["joints"].index(head)][None]]).astype("<f4"), "MAT4", target=None)
    out.write(path)
    body = bodies.read(path)
    assert body.head == head and np.concatenate([p.head for p in body.parts])[places(body)[:, 1] > .83].min() > .99


def node(argv):
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=120)
    if done.returncode:
        raise ValueError(done.stderr[-2000:] or done.stdout[-2000:])


def test_the_poses_of_a_whole_rig_are_clean(tmp_path):
    source = figure.write(tmp_path / "rig.glb", figure.parts(), bones=True)
    report = poses.prove(source, tmp_path / "poses", "node", node)
    assert not report["skeleton"]["wrong"], "it has a head though it has no face yet"
    assert {"rest", "arms-up", "squat", "tail", "twist", "head"} <= {p["id"] for p in report["poses"]}
    page = Image.open(tmp_path / "poses" / "sheet.png")
    assert page.size == (poses.TILE[0] * len(report["poses"]), poses.TILE[1] * report["sheet"]["rows"]) and report["sheet"]["poses"] == [p["id"] for p in report["poses"]]
    assert set(json.loads((tmp_path / "poses" / "poses.json").read_text(encoding="utf-8"))) >= {"rest", "squat"}


def test_a_character_learns_to_walk_and_keeps_what_it_has(tmp_path):
    source, still = figure.write(tmp_path / "rig.glb", figure.parts(), bones=True), figure.write(tmp_path / "still.glb", figure.parts(), bones=True, clip=False)
    report = poses.tried(still, tmp_path / "first", "node", node)
    clips = {c["name"]: c for c in report["clips"]}
    assert (report["lent"], list(clips), report["on_four"]) == ("fox", ["Idle", "Walk", "Run"], False), "a beast on two legs with a tail"
    assert all(c["repeats"] and c["source"] == "lent" for c in clips.values()) and clips["Run"]["speed"] > clips["Walk"]["speed"] > 0
    assert not [m for c in clips.values() for m in c["marks"] if m["kind"] == "feet"], "its feet stand"
    assert [s["id"] for s in report["swings"]] == ["tail"] and {r["id"]: r["value"] for r in report["rows"]}["face"] == "без мимики"
    page = Image.open(tmp_path / "first" / "sheet.jpg")
    assert page.size == (poses.TILE[0] * report["sheet"]["columns"], poses.TILE[1] * 3) and report["sheet"]["clips"] == ["Idle", "Walk", "Run"]
    # the file: the same model, its movements beside, and none of them carries it away
    doc, binary = glb_utils.split_glb((tmp_path / "first" / "moves.glb").read_bytes())
    assert [a["name"] for a in doc["animations"]] == ["Idle", "Walk", "Run"] and len(doc["meshes"]) == 1
    hips = next(i for i, n in enumerate(doc["nodes"]) if n.get("name") == "Hips")
    walk = doc["animations"][1]
    way = next(glb_utils.read_accessor(doc, binary, walk["samplers"][c["sampler"]]["output"]) for c in walk["channels"] if c["target"] == {"node": hips, "path": "translation"})
    assert np.abs(way[-1] - way[0]).max() < .01 and np.ptp(way, axis=0).max() > .003, "it goes in its place, and its hips do go"
    # with a movement of its own nothing is borrowed unasked, and one that is brought comes beside it
    again = poses.tried(source, tmp_path / "second", "node", node, motions=[tmp_path / "first" / "moves.glb"])
    nod = poses.tried(still, tmp_path / "nod", "node", node, motions=[source])
    assert [(c["title"], c["source"]) for c in nod["clips"]][-1] == ("Кивок", "given"), "a movement of two bones is a movement too"
    assert again["lent"] == "" and [(c["name"], c["source"]) for c in again["clips"]] == [("Кивок", "own"), ("Idle", "given"), ("Walk", "given"), ("Run", "given")]
    assert poses.tried(still, tmp_path / "third", "node", node, lend="none")["clips"] == [] and (tmp_path / "third" / "moves.glb").read_bytes() == still.read_bytes()


def test_what_has_no_bones_does_not_walk(tmp_path):
    with pytest.raises(ValueError, match="скелет"):
        poses.tried(figure.write(tmp_path / "bare.glb", figure.parts()), tmp_path / "out", "node", node)
