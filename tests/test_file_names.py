"""What a file is by the words of its name (``onboarding/file_names.py``)."""
import pytest

from buildbible.onboarding import file_names


@pytest.mark.parametrize("stem, views", [
    ("back", ("back",)), ("hero_front_v2", ("front",)), ("спина", ("back",)), ("Профиль", ("side",)), ("turnaround", ("front", "side", "back")),
    ("front_34", ()), ("front_3-4", ()), ("hero 3 quarter front", ()), ("frontThreeQuarter", ()), ("front_back", ()), ("portrait", ()),
    ("front_3", ("front",)), ("hero_back_3", ("back",)), ("3_side", ("side",)),   # a number of a picture, not a turn of three quarters
])
def test_the_side_of_a_picture_is_told_by_its_name(stem, views):
    assert file_names.views_named(stem) == views


def _told(*names, textures=()):
    kinds = {"png": "image", "jpg": "image", "glb": "model", "fbx": "model", "wav": "audio"}
    return file_names.roles_named({n: (n, kinds[n.rsplit(".")[-1]]) for n in names}, textures)


def test_files_dropped_together_get_the_places_their_names_say():
    assert _told("cat_basecolor.png", "Cat_Normal_OpenGL.png", "cat_ORM.png", "cat_emissive.jpg", "cat_ao.png", "cat_height.png") == {
        "cat_basecolor.png": "maps.basecolor", "Cat_Normal_OpenGL.png": "maps.normal", "cat_ORM.png": "maps.orm", "cat_emissive.jpg": "maps.emission",
        "cat_ao.png": "maps.ao", "cat_height.png": "maps.height"}
    assert _told("cat_front.png", "сбоку.png", "cat_concept_2.png", "turnaround.png", "img_0412.png") == {
        "cat_front.png": "view.front", "сбоку.png": "view.side", "cat_concept_2.png": "concept", "turnaround.png": "concept", "img_0412.png": None}
    assert _told("cat.glb", "cat_LOD2.glb", "UCX_cat.fbx", "cat_highpoly.fbx", "cat_rig.fbx", "meow.wav") == {
        "cat.glb": None, "cat_LOD2.glb": "mesh.lod2", "UCX_cat.fbx": "collider", "cat_highpoly.fbx": "mesh.high", "cat_rig.fbx": "rig", "meow.wav": None}


@pytest.mark.parametrize("name, role", [
    ("high_chair.glb", None), ("collision_dummy.glb", None), ("Highland.glb", None),   # ordinary words of a name
    ("chair_high.glb", "mesh.high"), ("chair_high_v2.glb", "mesh.high"), ("chair_collision.glb", "collider"), ("highpoly_chair.glb", "mesh.high"),
])
def test_an_ordinary_word_tells_of_a_model_only_at_the_end_of_its_name(name, role):
    assert _told(name)[name] == role


def test_letters_alone_are_maps_when_a_colour_stands_beside_a_relief_or_where_only_textures_lie():
    assert _told("cap_C.png", "cap_N.png", "cap_R.png") == {"cap_C.png": "maps.basecolor", "cap_N.png": "maps.normal", "cap_R.png": "maps.roughness"}
    pair = ("cap_C.png", "cap_R.png")
    assert set(_told(*pair).values()) == {None}, "«C» and «R» may be the centre and the right"
    assert _told(*pair, textures=pair) == {"cap_C.png": "maps.basecolor", "cap_R.png": "maps.roughness"}
    assert set(_told("turn.png", "turn_r.png", "turn_e.png", textures=("turn.png", "turn_r.png", "turn_e.png")).values()) == {"concept", None}, "without a colour nothing is proven"


def test_a_letter_is_a_map_only_beside_a_word_that_is():
    assert _told("turn_r.png", "turn_e.png", "rusty_metal.png") == {"turn_r.png": None, "turn_e.png": None, "rusty_metal.png": None}
    assert _told("chest_c.png", "chest_normal.png", "chest_r.png") == {"chest_c.png": "maps.basecolor", "chest_normal.png": "maps.normal", "chest_r.png": "maps.roughness"}
    assert _told("chest_mask.png", "chest_basecolor.png", "ao_height_x.png")["ao_height_x.png"] is None, "several maps in an order of their own are nobody's place"


def test_the_pictures_of_an_artists_sheet_are_told_by_their_names():
    assert _told("mat_1.png", "coat_fabric.png", "det_2.png", "detail_buttons.png", "back_detail.png", "face_joy.png", "face_2.png", "лицо_злость.png") == {
        "mat_1.png": "sheet.fabric", "coat_fabric.png": "sheet.fabric", "det_2.png": "sheet.detail", "detail_buttons.png": "sheet.detail",
        "back_detail.png": "sheet.detail", "face_joy.png": "sheet.face", "face_2.png": "sheet.face", "лицо_злость.png": "sheet.face"}
    # a dial, a rug and a map of a skin are none of them
    assert _told("clock_face.png", "mat.png", "face.png", "face_basecolor.png", "mat_preview.png", "mat_wood_n.png", "face_atlas.png") == {
        "clock_face.png": None, "mat.png": None, "face.png": None, "face_basecolor.png": "maps.basecolor", "mat_preview.png": None, "mat_wood_n.png": None, "face_atlas.png": None}


def test_a_side_and_a_drawing_of_a_cloth_are_not_pieces_of_fabric():
    assert _told("cloth_front.png", "ткань_спереди.png", "cloth_concept.png", "fabric_shop_concept.png") == {
        "cloth_front.png": "view.front", "ткань_спереди.png": "view.front", "cloth_concept.png": "concept", "fabric_shop_concept.png": "concept"}
    assert file_names.sheet_named("cloth_hanger") == "sheet.fabric" and file_names.sheet_named("cloth_hanger", {"cloth", "hanger"}) is None, "the hanger is called so"
