"""The plan of a house (V-22): it is found among the documents of the project, where a thing stands is told by the scene, what the owner changed lies
over the measured plan in the companion, and the things of the plan are moved by the edits of the map."""
import json
import os

import pytest

import world_project as town
from buildbible.extensions.workbench import world as tool
from buildbible.extensions.world_plan import materials, plan, things
from buildbible.onboarding import world_map as wm


@pytest.fixture
def place(tmp_path):
    product, companion = tmp_path / "game", tmp_path / "comp"
    for rel, data in town.files().items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    town.put_map(companion)
    return product, companion


def _open(place):
    return plan.opened(*place, town.MAP, town.HOUSE)


def test_the_plan_of_a_house_is_found_and_read(place):
    row, = plan.houses(*place, town.MAP)
    assert (row["house"], row["title"], row["measured"], row["areas"]) == (town.HOUSE, "TownHouse", True, 5), "the plan belongs to the house its walls stand upon"
    got = _open(place)["plan"]
    assert [v["id"] for v in got["levels"]] == ["SITE", "G", "U"] and [v["walls"] for v in got["levels"]] == [False, True, True]
    door = next(o for o in got["links"] if o["id"] == "D2")
    assert (door["between"], door["axis"], door["at"], door["along"], door["width"]) == (["G1", "G2"], "x", -15, 7, 0.9)
    assert got["stairs"][0]["levels"] == ["G", "U"] and got["bodies"][1]["crawl"] == 0.25


def test_the_scene_says_where_a_thing_stands_now(place):
    things = {o["name"]: o for o in _open(place)["plan"]["objects"]}
    assert things["Стол"]["seen"] == "same" and things["Чашка"]["on"] == "obj-table" and things["Стол"]["under"] == 0.65
    boiler = things["Котёл"]
    assert (boiler["seen"], boiler["x"], boiler["z"], boiler["area"]) == ("moved", -11.3, 12.3, "G3"), "it was moved in the scene after the plan was measured"
    assert boiler["locked"] == "Трубы вмурованы в стену"
    assert things["Полка в стене"]["id"] == "plan:O4" and things["Полка в стене"]["locked"], "a thing the scene does not know one by one cannot be moved"


def test_what_stands_in_the_rooms_besides_the_plan_is_shown_too(place, known):
    """The plan of the project names the table and the boiler: the basket, the crate and the vase were put into the scene without it."""
    dump = town.scene()
    kinds = {"Assets/Props/basket.fbx": [0.6, 0.4, 0.6], "Assets/Props/chest.fbx": [1.0, 0.5, 0.4], "Assets/Props/vase.fbx": [0.2, 0.3, 0.2], "Assets/Props/qwerty_7.fbx": [0.3, 0.3, 0.3], "Assets/Props/O1.fbx": [1.4, 0.75, 0.8],
             "Assets/Props/wall_2m.fbx": [2, 2.7, 0.2], "Assets/Houses/House.prefab": [10, 6, 8]}
    dump["catalog"] += [{"id": k, "name": k, "size": v, "in_scene": 1} for k, v in kinds.items()]
    put = lambda ident, path, name, pos, **more: town.stands(ident, path, f"Assets/{name}", pos, kinds[f"Assets/{name}"], **more)
    dump["instances"] += [put("basket", "House/Fill/G3/basket/Model", "Props/basket.fbx", [-14, 0, 12]), put("chest", "House/Fill/U1/chest/Model", "Props/chest.fbx", [-12, 3, 7], yaw=30, scale=2.0),
                          put("vase", "House/Furniture/O1_Table/OnTop/vase/Model", "Props/vase.fbx", [-12.8, 0.75, 7]), put("own", "House/Furniture/O1_Table/Model", "Props/O1.fbx", [-12.5, 0, 7]),
                          put("odd", "House/Fill/YARD/odd/Model", "Props/qwerty_7.fbx", [-20, 0, 1]), put("wall", "House/Walls/Wall_2", "Props/wall_2m.fbx", [-12, 0, 6]), put("whole", "House/All", "Houses/House.prefab", [-15, 0, 9]),
                          put("far", "Park/basket/Model", "Props/basket.fbx", [30, 0, 30])]
    town.put_map(place[1], dump)
    got = {o["id"]: o for o in _open(place)["plan"]["objects"] if o.get("scene")}
    assert set(got) == {"basket", "chest", "vase", "odd"}, "not the model of the table, not a wall, not the house in one piece and not what is outside"
    assert (got["basket"]["name"], got["basket"]["area"], got["basket"]["level"], got["basket"]["scene_name"]) == ("Корзина", "G3", "G", "basket")
    assert (got["chest"]["name"], got["chest"]["area"], got["chest"]["size"], got["chest"]["yaw"]) == ("Сундук", "U1", [2.0, 1.0, 0.8], 30), "the size is the one before the turn"
    assert (got["vase"]["on"], got["vase"]["stands"], got["vase"]["area"]) == ("obj-table", "surface", "G2") and got["odd"]["name"] == "qwerty 7"
    assert got["basket"]["middle"] == [0, 0.2, 0] and "locked" not in got["basket"]
    # it is moved like any other thing, and in the district it is there once
    _edits, sha = wm.read_edits(place[1], town.MAP)
    wm.save_edits(place[1], town.MAP, {"edits": [{"id": "m1", "op": "move", "target": "basket", "x": -13, "y": 0, "z": 12, "yaw": 0}]}, sha, "owner")
    inside = [r for r in act(known, "solids", house=town.HOUSE)["solids"] if r.get("id") == "basket"]
    assert len(inside) == 1 and not [r for r in act(known, "solids")["solids"] if r.get("id") == "basket"], "and in the district nobody meets it: it is under the roof"


KINDS = {"basket": [0.6, 0.4, 0.6], "vase": [0.2, 0.3, 0.2], "table": [1.4, 0.75, 0.8], "hammer": [0.3, 0.06, 0.15], "book": [0.2, 0.05, 0.3], "tomato": [0.1, 0.08, 0.1], "chair": [0.5, 0.9, 0.5]}


def fill(place, *rows, dump=None):
    """The scene with these prefabs in it besides the furniture of the plan: ``(id, path, kind, pos)``; the rows of the house that came of it, by id."""
    dump = dump or town.scene()
    dump["catalog"] += [{"id": f"Assets/{k}.fbx", "name": k, "size": v, "in_scene": 1} for k, v in KINDS.items()]
    dump["instances"] += [town.stands(ident, path, f"Assets/{kind}.fbx", pos, KINDS[kind], **more) for ident, path, kind, pos, *rest in rows for more in [rest[0] if rest else {}]]
    town.put_map(place[1], dump)
    return {o["id"]: o for o in _open(place)["plan"]["objects"]}


def test_what_lies_inside_a_thing_of_the_plan_is_a_thing_too(place):
    """The table is built of plain meshes: a hammer three folders deep in its wrapper is no part of it, and neither is what lies on its shelf."""
    got = fill(place, ("hammer", "House/Furniture/O1_Table/OnTop/Bench/hammer/Model", "hammer", [-12.5, 0.75, 7]), ("low", "House/Furniture/O1_Table/OnTop/Low/book/Model", "book", [-12.6, 0.3, 7]),
               ("tomato", "House/Items/Item_Cup/Tomato/Model", "tomato", [-12.3, 0.76, 7]))
    assert (got["hammer"]["name"], got["hammer"]["on"]) == ("Молоток", "obj-table") and (got["low"]["on"], got["low"]["stands"]) == ("obj-table", "surface")
    assert got["tomato"]["on"] == "obj-table", "the cup has a mesh of its own: what is in it is not the cup"


def test_the_model_of_a_thing_is_not_shown_beside_it(place):
    """Its own model right under the wrapper, or the models it is put together of, are the thing itself."""
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    one = fill(place, ("model", "House/Furniture/O1_Table/Model", "table", [-12.5, 0, 7]), ("vase", "House/Furniture/O1_Table/Model/vase", "vase", [-12.8, 0.75, 7]),
               ("m2", "House/Fill/G3/basket/Model", "basket", [-14, 0, 12]), ("m3", "House/Fill/G3/chair/Model", "chair", [-13, 0, 12]), dump=dump)
    assert "model" not in one and one["obj-table"]["seen"] == "same" and one["vase"]["on"] == "obj-table"
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    made = fill(place, ("left", "House/Furniture/O1_Table/Left/x", "basket", [-12.9, 0, 7]), ("right", "House/Furniture/O1_Table/Right/y", "basket", [-12.1, 0, 7]), dump=dump)
    assert not {"left", "right"} & set(made) and made["obj-table"]["seen"] != "absent"


def test_what_stands_on_a_thing_is_not_the_thing(place):
    """The table is one prefab known by its number, or lies in its wrapper side by side with the vase: the vase is on it either way."""
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    got = fill(place, ("obj-table", "House/Furniture/Any", "table", [-12.5, 0, 7]), ("vase", "House/Furniture/O1_Table/vase", "vase", [-12.8, 0.75, 7]), ("hammer", "House/Furniture/O1_Table/OnTop/hammer", "hammer", [-12.2, 0.75, 7]), dump=dump)
    assert (got["vase"]["on"], got["hammer"]["on"]) == ("obj-table", "obj-table") and not got["obj-table"].get("scene")
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    got = fill(place, ("model", "House/Furniture/O1_Table/table", "table", [-12.5, 0, 7]), ("vase", "House/Furniture/O1_Table/vase", "vase", [-12.8, 0.75, 7]), dump=dump)
    assert "model" not in got and got["vase"]["on"] == "obj-table"


def test_of_several_called_the_same_the_nearest_is_the_thing_of_the_plan(place):
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    got = fill(place, ("near", "House/Furniture/O1_Table", "table", [-12.5, 0, 7]), ("other", "Yard/O1_Table", "table", [-20, 0, 1]), ("shelf", "House/1 этаж/G3/basket", "basket", [-14, 0, 12]), dump=dump)
    assert "near" not in got and got["obj-table"]["seen"] == "same" and (got["obj-table"]["x"], got["other"]["area"]) == (-12.5, "YARD")
    assert got["shelf"]["name"] == "Корзина", "a floor called «1 этаж» is no wrapper of the thing 1"


def test_a_thing_is_known_by_its_id_whatever_it_is_called_now(place):
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    got = fill(place, ("obj-table", "House/New/Kitchen table", "table", [-13, 0, 7]), dump=dump)
    assert (got["obj-table"]["seen"], got["obj-table"]["x"], got["obj-table"]["name"]) == ("moved", -13, "Стол") and not got["obj-table"].get("scene")


def test_a_thing_the_scene_calls_otherwise_is_shown_once(place):
    """The plan has a table the scene does not tell of, and the scene has a table right there: it is that one, with what the plan knows of it."""
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    got = fill(place, ("t1", "House/New/dining_table/Model", "table", [-12.2, 0, 7.2]), ("c1", "House/New/chair/Model", "chair", [-12.5, 0, 6.4]), dump=dump)
    assert "obj-table" not in got and (got["t1"]["name"], got["t1"]["plan"], got["t1"]["under"], got["t1"]["scene"]) == ("Стол", "O1", 0.65, True)
    assert got["c1"]["name"] == "Стул" and "plan" not in got["c1"]
    assert got["obj-cup"]["on"] == "t1", "what stood on it stands on it, whatever its number is now"
    dump = town.scene()
    dump["objects"] = [o for o in dump["objects"] if "O1_Table" not in o["path"]]
    assert fill(place, ("far", "House/New/dining_table/Model", "table", [-14.2, 0, 7.2]), dump=dump)["obj-table"]["seen"] == "absent", "two metres away it may be another one"


def test_a_thing_keeps_its_sides_when_it_is_turned_and_its_table_is_under_it(place):
    got = fill(place, ("book", "House/New/book/Model", "book", [-12.9, 0.75, 7.2], {"yaw": 90}), ("off", "House/New/book/Model", "book", [-11.5, 0.75, 7.8]))
    assert got["book"]["size"] == [0.2, 0.05, 0.3] and got["book"]["on"] == "obj-table", "at 90 degrees its box has the sides changed"
    assert "on" not in got["off"], "beside the table and at its height it is not on it"


def test_a_room_that_tells_no_height_lies_on_its_floor_of_the_house(place):
    path = place[0] / "docs/house/layout.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    for room in doc["rooms"]:
        room.pop("y")
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    got = fill(place, ("basket", "House/Fill/basket/Model", "basket", [-14, 0, 12]), ("up", "House/Fill/up/Model", "basket", [-14, 3, 12]), ("sunk", "House/Fill/sunk/Model", "basket", [-13, 2.85, 12]),
               ("lamp", "House/Fill/lamp/Model", "hammer", [-14, 2.72, 11]))
    assert {k: got[k]["area"] for k in ("basket", "up", "sunk", "lamp")} == {"basket": "G3", "up": "U1", "sunk": "U1", "lamp": "G3"}, "under the ceiling of the store it is in the store, not in the bedroom over it"


def test_pieces_of_the_building_and_things_named_by_them(place):
    dump = town.scene()
    names = {"wall_clock": True, "dog_house": True, "water_cooler": True, "roof_rack": True, "window_plant": True, "wall_2m": False, "stone_wall": False, "Wall_Stone": False, "fence_3": False, "road_tile": False}
    dump["instances"] += [town.stands(n, f"House/New/{n}/Model", f"Assets/{n}.fbx", [-24 + k, 0, 1], [0.4, 0.4, 0.4]) for k, n in enumerate(names)]
    town.put_map(place[1], dump)
    got = {o["id"]: o["name"] for o in _open(place)["plan"]["objects"] if o.get("scene")}
    assert set(got) == {n for n, shown in names.items() if shown} and got["dog_house"] == "Собачья будка" and got["wall_clock"] == "Часы"


def test_a_scene_that_was_exported_after_sending_shows_everything_once(place):
    """What the edits have put there and what they have taken away are both known by the edits: the first is not doubled, the second can be put back."""
    fill(place, ("basket", "House/Fill/G3/basket/Model", "basket", [-14, 0, 12]), ("chair", "House/Fill/G3/chair/Model", "chair", [-13, 0, 12]))
    edits = [{"id": "place-1", "op": "place", "prefab": "Assets/chair.fbx", "x": -12, "z": 10, "y": 0, "yaw": 0}, {"id": "remove-1", "op": "remove", "target": "basket"}, {"id": "remove-2", "op": "remove", "target": "inst-1"}]
    sha = wm.save_edits(place[1], town.MAP, {"edits": edits}, "", "owner")["sha256"]
    got = fill(place, ("chair", "House/Fill/G3/chair/Model", "chair", [-13, 0, 12]), ("new", "BuildBible World/N01/BB place-1/Model", "chair", [-12, 0, 10]),
               dump={**town.scene(), "instances": [], "objects": [*town.scene()["objects"], town.box("Body", -12.2, 0, 9.8, -11.8, 0.9, 10.2, "BuildBible World/N01/BB place-1/Body")]})
    assert "new" not in got and got["chair"]["name"] == "Стул"
    assert (got["basket"]["name"], got["basket"]["area"], got["basket"]["x"]) == ("Корзина", "G3", -14), "it is gone from the export and still has a name and a place"
    view = wm.view_data(place[1], town.MAP)
    assert {i["id"] for i in view["instances"]} == {"chair", "basket", "inst-1"} and not [s for s in view["shapes"] if "place-1" in s["path"]]
    # it is put back: until the scene is exported anew it is still known here, then the export has the word
    sha = wm.save_edits(place[1], town.MAP, {"edits": edits[:1]}, sha, "owner")["sha256"]
    assert "basket" in {o["id"] for o in _open(place)["plan"]["objects"]}
    got = fill(place, ("chair", "House/Fill/G3/chair/Model", "chair", [-13.2, 0, 12]))
    assert "basket" not in got, "exported again without it: somebody has deleted it in the engine"


def test_a_change_of_the_common_rules_is_seen_without_a_new_export(place, monkeypatch, tmp_path):
    fill(place, ("odd", "House/Fill/G3/odd/Model", "vase", [-14, 0, 12]))
    rules = json.loads(things.CATALOG.read_text(encoding="utf-8"))
    rules["names"] = {"Урна": ["vase"], **{k: v for k, v in rules["names"].items() if k != "Ваза"}}
    (tmp_path / "things.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(things, "CATALOG", tmp_path / "things.json")
    assert {o["id"]: o["name"] for o in _open(place)["plan"]["objects"]}["odd"] == "Урна"
    layers = json.loads(wm.CATALOG.read_text(encoding="utf-8"))
    next(l for l in layers["layers"] if l["id"] == "fence")["words"].append("zaborchik")
    (tmp_path / "layers.json").write_text(json.dumps(layers, ensure_ascii=False), encoding="utf-8")
    dump = town.scene()
    dump["instances"].append(town.stands("z", "House/New/zaborchik/Model", "Assets/zaborchik.fbx", [-14, 0, 12], [0.4, 0.4, 0.4]))
    town.put_map(place[1], dump)
    assert "z" in {o["id"] for o in _open(place)["plan"]["objects"]}
    monkeypatch.setattr(wm, "CATALOG", tmp_path / "layers.json")
    assert "z" not in {o["id"] for o in _open(place)["plan"]["objects"]}, "now it is a fence"


def test_a_plan_and_a_scene_with_gaps_still_open(place):
    layout = town.layout()
    layout["rooms"].append({"id": "X1", "level": "G", "name": "Без контура", "y": 0})
    layout["rooms"].append({"id": "X2", "level": "G", "name": "Две точки", "y": 0, "polygon": [[0, 0], [1, 1]]})
    (place[0] / "docs/house/layout.json").write_text(json.dumps(layout, ensure_ascii=False), encoding="utf-8")
    dump = town.scene()
    dump["instances"] += ["no thing", {"id": "a", "bounds": [0, 0, 0, 1, 1], "pos": [0, 0, 0]}, {"id": "b", "bounds": [0, 0, 0, 1, None, 1], "pos": [0, 0, 0]}, {"id": "c", "bounds": [0, 0, 0, 1, 1, 1], "pos": "here"}]
    dump["objects"] += [None, {"name": "Lost", "path": "Lost"}]
    town.put_map(place[1], dump)
    assert len(_open(place)["plan"]["areas"]) == 7 and [i["id"] for i in wm.view_data(place[1], town.MAP)["instances"]] == ["inst-1"]


def test_thousands_of_things_are_read_in_a_moment(place):
    """The boxes of the things under a thing are looked up by place: five thousand of them are no reason to wait."""
    import time
    fill(place, *((f"n{k}", f"House/Fill/G3/book_{k}/Model", "book", [-14.7 + k % 70 * 0.06, 0.05 * (k // 700), 9.3 + k // 70 % 10 * 0.33]) for k in range(5000)))
    dump, rules = wm.read_dump(wm.map_dir(place[1], town.MAP) / wm.DUMP), json.loads((place[0] / "docs/house/items.json").read_text(encoding="utf-8"))
    was = time.process_time()
    assert len(plan.read_measured(town.layout(), rules, dump, place[1])["objects"]) > 4900
    assert time.process_time() - was < 6, "it took 13 seconds before"


def test_the_pictures_and_drawings_of_the_house_are_found_by_themselves(place, known):
    product, _ = place
    for rel, data in {"docs/house/G_render.png": b"png", "docs/house/drawings/02_plan.svg": b'<svg data-level="U"></svg>', "docs/house/drawings/07_SECTION_S1.svg": b"<svg/>", "docs/house/drawings/08_PROFILE_ST1.svg": b"<svg/>",
                      "docs/house/ATLAS.pdf": b"%PDF", "docs/house/notes.txt": b"no", "docs/other.png": b"png", "art/floors/SITE_visual.png": b"png", "art/floors/G_visual.png": b"png", "art/floors/U_visual.png": b"png", "art/floors/cover.png": b"png",
                      "art/people/A.png": b"png", "art/people/B.png": b"png", "art/people/G.png": b"png"}.items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    rows = act(known, "house", house=town.HOUSE)["materials"]
    assert [(r["path"], r.get("level"), r["title"]) for r in rows] == [
        ("art/floors/SITE_visual.png", "SITE", "Картинка · Участок"), ("art/floors/G_visual.png", "G", "Картинка · Первый этаж"), ("docs/house/G_render.png", "G", "Рендер · Первый этаж"),
        ("art/floors/U_visual.png", "U", "Картинка · Второй этаж"), ("docs/house/drawings/02_plan.svg", "U", "Чертёж · Второй этаж"),
        ("docs/house/drawings/07_SECTION_S1.svg", None, "Разрез S1"), ("docs/house/drawings/08_PROFILE_ST1.svg", None, "Профиль · Лестница"), ("docs/house/ATLAS.pdf", None, "Атлас")], "not the pictures of the folder above and not those that only have a letter for a name"
    # a new picture is there at once, a project that was looked through by an older BuildBible is looked through anew
    (product / "docs/house/U_render.png").write_bytes(b"png")
    assert "docs/house/U_render.png" in [r["path"] for r in act(known, "house", house=town.HOUSE)["materials"]]
    path = place[1] / "world" / town.MAP / plan.PLANS
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["sources"].pop("looked")
    doc["sources"]["found"][0].pop("pictures")
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert "art/floors/U_visual.png" in [r["path"] for r in act(known, "house", house=town.HOUSE)["materials"]]


def pictures(product, *paths):
    for rel in paths:
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(b"png")


def test_numbered_floors_and_the_marks_of_sections(tmp_path):
    """«2» is a floor beside the word for it, and at the start of a name only in the folder of the house; «A-A» after a section is its mark."""
    levels = [{"id": "1", "name": "Первый"}, {"id": "2", "name": "Второй"}, {"id": "A", "name": "Чердак"}]
    pictures(tmp_path, "docs/house/floor_2.png", "docs/house/1_render.png", "docs/house/этаж 2.png", "docs/house/photo_1.png", "docs/house/07_SECTION_A-A.png", "docs/house/A_view.png", "docs/house/v2_old.png")
    rows = materials.of(tmp_path, {"layout": "docs/house/layout.json"}, {"levels": levels, "stairs": []})
    assert {r["path"].split("/")[-1]: r.get("level") for r in rows} == {"floor_2.png": "2", "1_render.png": "1", "этаж 2.png": "2", "photo_1.png": None, "07_SECTION_A-A.png": None, "A_view.png": "A", "v2_old.png": None}
    channels = [f"wall_{c}.png" for c in "RGBA"]
    assert materials.after_floors({"art/tex": channels, "art/floors": ["B_1.png", "G_1.png", "U_1.png", "R_1.png"]}, ["B", "SITE", "G", "U", "A", "R"]) == ["art/floors"], "the channels of a texture are no floors"
    assert materials.after_floors({"art/a": ["1_intro.png", "2_fight.png", "3_end.png"], "art/b": ["floor_1.png", "floor_2.png", "level 3.png"]}, [1, 2, 3]) == ["art/b"]


@pytest.mark.parametrize("home, mine", [("docs/data", {"docs/data/plan.png"}), ("docs", {"docs/G_plan.png"}), (".", {"cover.png"}), ("houses/one/data", {"houses/one/data/plan.png", "houses/one/G_plan.png", "houses/one/more/view.png"})])
def test_a_common_folder_of_the_project_is_not_the_folder_of_the_house(tmp_path, home, mine):
    pictures(tmp_path, "cover.png", "docs/G_plan.png", "docs/manual/shot.png", "docs/data/plan.png", "houses/one/G_plan.png", "houses/one/more/view.png", "houses/one/data/plan.png", "houses/two/G_plan.png")
    rows = materials.of(tmp_path, {"layout": f"{home}/layout.json" if home != "." else "layout.json"}, {"levels": [{"id": "G", "name": "Первый"}], "stairs": []})
    assert {r["path"] for r in rows} == mine


def test_many_pictures_of_one_floor_leave_room_for_the_rest(tmp_path):
    pictures(tmp_path, *(f"docs/house/G_{n:03}.png" for n in range(400)), "docs/house/U_1.png", "docs/house/SECTION_S1.png", "docs/house/ATLAS.pdf")
    rows = materials.of(tmp_path, {"layout": "docs/house/layout.json"}, {"levels": [{"id": "G", "name": "Первый"}, {"id": "U", "name": "Второй"}], "stairs": []})
    assert len(rows) == materials.MOST + 3 and {"docs/house/U_1.png", "docs/house/SECTION_S1.png", "docs/house/ATLAS.pdf"} <= {r["path"] for r in rows}


def test_materials_do_not_leave_the_project(tmp_path):
    pictures(tmp_path, "secret/G_plan.png", "game/docs/house/G_plan.png")
    source = {"layout": "docs/house/layout.json", "pictures": ["../secret", "C:/Windows", ""]}
    out = tmp_path / "game" / "docs" / "house" / "more"
    if os.name == "nt":       # a junction needs no rights and is no link by the word of Python
        import _winapi
        _winapi.CreateJunction(str(tmp_path / "secret"), str(out))
    else:
        out.symlink_to(tmp_path / "secret", target_is_directory=True)
    assert [r["path"] for r in materials.of(tmp_path / "game", source, {"levels": [{"id": "G", "name": "Первый"}], "stairs": []})] == ["docs/house/G_plan.png"]


@pytest.mark.parametrize("name, kind, called", [
    ("coat_rack", "rack", "Вешалка"), ("stone_bench", "bench", "Скамья"), ("stone_oven", "stove", "Плита"), ("flower_bed", "flowerbed", "Клумба"), ("bucket_chair", "chair", "Стул"), ("basketball", "small", "Мяч"), ("bowling_pin", "small", "Кегля"),
    ("pumpkin", "food", "Тыква"), ("cupboard_02", "wardrobe", "Шкаф"), ("basket", "small", "Корзина"), ("bowls", "dish", "Миска"), ("pump", "gadget", "Насос"), ("birdhouse", "", "Скворечник"), ("paper_towels", "soft", "Бумажные полотенца"),
    ("wall_shelf", "shelf", "Стеллаж"), ("wall_mirror", "picture", "Зеркало"), ("WallStone2", "part", "Wall Stone 2"), ("metal_door", "part", "metal door"), ("(Msh)CeilingLight1", "ceiling", "Потолочная лампа"), ("floor_lamp", "lamp", "Лампа"),
    ("pie_table", "food", "Стол"), ("gun_rack", "", "Стойка"), ("west_cabinets_wall", "drawer", "Навесной шкаф"), ("car_hood", "vehicle", "Капот"), ("pump_house", "gadget", "Насосная")])
def test_what_a_thing_is_by_its_name(name, kind, called):
    rules = things.load(None)
    assert (things.kind_of(name, rules), things.called(name, rules)) == (kind, called)


@pytest.mark.parametrize("own, words", [({"names": {"Клад": 5}}, "Клад"), ({"names": {"Клад": [1]}}, "Клад"), ({"things": {"loot": {"words": ["loot"]}}}, "loot"), ({"things": {"loot": 7}}, "loot"), ({"rooms": {"vault": {"title": "Хранилище", "needs": "all"}}}, "vault")])
def test_broken_words_of_a_project_are_told_by_name(place, own, words):
    (place[1] / "world" / "thing_rules.json").write_text(json.dumps(own, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(wm.WorldError, match=words):
        things.load(place[1])


def test_one_word_written_without_a_list_is_a_word(place):
    (place[1] / "world" / "thing_rules.json").write_text(json.dumps({"names": {"Клад": "loot*", "Пусто": ["", "*"]}, "things": {"trap": {"title": "Ловушка", "words": "trap"}}}, ensure_ascii=False), encoding="utf-8")
    rules = things.load(place[1])
    assert things.called("loot_pile", rules) == "Клад" and things.kind_of("trap_3", rules) == "trap" and things.called("Zx_Quux01", rules) == "Zx Quux 01"


def test_the_words_of_things_are_the_projects_first(place):
    (place[1] / "world").mkdir(exist_ok=True)
    (place[1] / "world" / "thing_rules.json").write_text(json.dumps({"names": {"Клад": ["chest"]}}, ensure_ascii=False), encoding="utf-8")
    rules = things.load(place[1])
    assert [things.called(n, rules) for n in ("chest", "bucket", "bath_mat", "dining_table", "rag_doll", "Zx_Quux01")] == ["Клад", "Ведро", "Коврик", "Стол", "Тряпичная кукла", "Zx Quux 01"]


def test_changes_lie_over_the_plan_and_the_project_stays_clean(place):
    product, companion = place
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}
    got = _open(place)
    changes = {"areas": {"G2": {"name": "Столовая"}, "G9": {"level": "U", "name": "Чулан", "polygon": town.rect(-12, 5.2, -10.2, 7)}}, "links": {"D3": None}}
    saved = plan.save(product, companion, town.MAP, town.HOUSE, changes, got["changes_sha256"], "owner")
    now = plan.full(product, companion, town.MAP, town.HOUSE)
    assert {r["id"]: r["name"] for r in now["areas"]}["G2"] == "Столовая" and "D3" not in {o["id"] for o in now["links"]} and now["areas"][-1]["id"] == "G9"
    assert next(r for r in now["areas"] if r["id"] == "G2")["polygon"] == town.rect(-14.9, 5.2, -10.2, 8.9), "what was not changed stays as measured"
    with pytest.raises(plan.PlanConflict):
        plan.save(product, companion, town.MAP, town.HOUSE, {}, got["changes_sha256"], "agent:other")
    plan.save(product, companion, town.MAP, town.HOUSE, {}, saved["changes_sha256"], "owner")
    assert _open(place)["changes"] == {}
    assert {p: p.read_bytes() for p in product.rglob("*") if p.is_file()} == before


def test_a_new_measurement_shows_at_once_under_the_changes(place):
    product, companion = place
    plan.save(product, companion, town.MAP, town.HOUSE, {"areas": {"G2": {"name": "Столовая"}}}, "", "owner")
    told = town.layout()
    told["rooms"][3]["name"] = "Мастерская"
    (product / "docs/house/layout.json").write_text(json.dumps(told, ensure_ascii=False), encoding="utf-8")
    names = {r["id"]: r["name"] for r in plan.full(product, companion, town.MAP, town.HOUSE)["areas"]}
    assert (names["G2"], names["G3"]) == ("Столовая", "Мастерская")


def test_a_change_of_what_has_been_measured_away_waits_and_breaks_nothing(place):
    product, companion = place
    was = plan.save(product, companion, town.MAP, town.HOUSE, {"areas": {"G2": {"name": "Столовая"}, "G3": {"name": "Мастерская"}}, "links": {"D3": None}}, "", "owner")
    told = town.layout()
    told["rooms"] = [r for r in told["rooms"] if r["id"] != "G2"]
    (product / "docs/house/layout.json").write_text(json.dumps(told, ensure_ascii=False), encoding="utf-8")
    now = _open(place)
    assert now["aside"] == [{"list": "areas", "id": "G2", "name": "Столовая"}] and "G2" not in {r["id"] for r in plan.full(product, companion, town.MAP, town.HOUSE)["areas"]}
    more = {**now["changes"], "bodies": {"dog": {"height": 0.6, "width": 0.4}}}
    assert plan.save(product, companion, town.MAP, town.HOUSE, more, was["changes_sha256"], "owner")["changed"] == 4, "it does not stand in the way of the next save"
    assert _open(place)["changes"]["areas"]["G2"] == {"name": "Столовая"}, "and is kept: the room may come back"
    assert next(b for b in plan.full(product, companion, town.MAP, town.HOUSE)["bodies"] if b["id"] == "dog")["name"] == "dog"


@pytest.mark.parametrize("changes, words", [
    ({"walls": {}}, "такого списка нет"), ({"areas": {"../x": {}}}, "id"), ({"areas": {"N": {"level": "G"}}}, "не хватает polygon"), ({"areas": {"N": {"level": "Z", "polygon": town.rect(0, 0, 1, 1)}}}, "этажа «Z»"),
    ({"links": {"D2": {"width": float("nan")}}}, "число"), ({"areas": {"G2": {"color": "red"}}}, "такого поля нет"), ({"areas": {"G2": {"polygon": [[0, 0], [1, 1]]}}}, "от 3 до"),
    ({"links": {"N": {"level": "G", "axis": "x", "at": 0, "along": 0, "width": 1}}}, "не хватает between"), ({"levels": {"N": {"y": 3}}}, "не хватает name")])
def test_a_wrong_change_is_refused_by_name(place, changes, words):
    with pytest.raises(wm.WorldError, match=words):
        plan.save(*place, town.MAP, town.HOUSE, changes, "", "owner")


def test_a_house_nobody_measured_is_drawn_here(tmp_path):
    companion = tmp_path / "comp"
    town.put_map(companion, town.district())
    (tmp_path / "game").mkdir()
    place = tmp_path / "game", companion
    assert plan.houses(*place, town.MAP) == []
    changes = {"levels": {"L1": {"name": "Первый этаж", "y": 0, "height": 2.7, "walls": True}}, "areas": {"L1-1": {"level": "L1", "name": "Комната 1", "polygon": town.rect(0, 0, 5, 4)}}}
    plan.save(*place, town.MAP, "Сарай", changes, "", "owner", "Сарай")
    row, = plan.houses(*place, town.MAP)
    assert (row["title"], row["measured"], row["areas"]) == ("Сарай", False, 1)
    plan.drop(companion, town.MAP, "Сарай")
    assert plan.houses(*place, town.MAP) == []


def test_things_of_the_plan_are_moved_by_the_edits_of_the_map(place):
    _product, companion = place
    move = {"id": "move-1", "op": "move", "target": "obj-table", "x": -13, "y": 0, "z": 7, "yaw": 90, "ground": False}
    chair = {"id": "place-1", "op": "place", "prefab": "Assets/Props/Chair.fbx", "name": "Стул", "x": -12, "y": 0, "z": 6, "yaw": 0, "ground": False, "centre": True, "scale": 1.5}
    with pytest.raises(wm.WorldError):
        wm.save_edits(companion, town.MAP, {"edits": [move]}, "", "owner")   # nobody has opened the plan yet: the thing is not known
    _open(place)
    saved = wm.save_edits(companion, town.MAP, {"edits": [move, chair]}, "", "owner")
    kept = json.loads((companion / "world" / town.MAP / wm.EDITS).read_text(encoding="utf-8"))["edits"]
    assert kept[0]["target"] == "obj-table" and (kept[1]["centre"], kept[1]["scale"]) == (True, 1.5)
    with pytest.raises(wm.WorldError):
        wm.save_edits(companion, town.MAP, {"edits": [dict(chair, prefab="Assets/Props/Nothing.fbx")]}, saved["sha256"], "owner")
    with pytest.raises(wm.WorldError):
        wm.save_edits(companion, town.MAP, {"edits": [dict(chair, scale=0)]}, saved["sha256"], "owner")


def test_an_agent_reads_one_floor_and_not_the_whole_house(place):
    answer = _open(place)
    whole, floor = tool._house_view(answer, {}), tool._house_view(answer, {"level": "G"})
    assert [v["rooms"] for v in whole["levels"]] == [["Двор"], ["Прихожая", "Кухня", "Кладовая"], ["Спальня"]] and "things" not in whole
    assert {t["name"] for t in floor["things"]} == {"Стол", "Чашка", "Котёл", "Полка в стене"} and [s["id"] for s in floor["stairs"]] == ["ST1"]
    with pytest.raises(ValueError, match="Этажа «X» нет"):
        tool._house_view(answer, {"level": "X"})


def test_the_screen_gets_its_own_colours_of_the_layers(place):
    layers = {l["id"]: l for l in wm.view_data(place[1], town.MAP)["analysis"]["layers"]}
    assert layers["building"]["screen"].startswith("#") and layers["building"]["screen"] != layers["building"]["color"]


def act(place, name, **payload):
    return tool._action(name, {"map": town.MAP, **payload}, place[0].parent / "state")


@pytest.fixture
def known(place, monkeypatch):
    monkeypatch.setattr(tool, "project_folders", lambda payload, state_dir: place)
    return place


def test_the_check_takes_what_is_not_saved_yet(known):
    assert act(known, "check", house=town.HOUSE)["count"] == 0
    narrow = {"links": {"D3": {"width": 0.45}}}
    now = act(known, "check", house=town.HOUSE, changes=narrow)
    assert [p["ref"]["id"] for p in now["problems"]] == ["D3"] and now["title"] == "TownHouse" and now["bodies"][0]["floors"]["G"]["seen"]["rows"]
    sofa = {"id": "e1", "op": "place", "prefab": "Assets/Props/Sofa.fbx", "x": -14.4, "y": 0, "z": 11, "yaw": 90, "ground": False}
    assert act(known, "check", house=town.HOUSE, edits=[sofa])["problems"][0]["things"] == ["e1"]
    assert act(known, "check", house=town.HOUSE)["count"] == 0, "a question writes nothing down"
    with pytest.raises(ValueError):
        act(known, "check", house=town.HOUSE, route="G1")
    with pytest.raises(ValueError):
        act(known, "check", house=town.HOUSE, changes={"links": {"D3": {"width": -1}}})


def test_the_check_of_the_district_goes_from_the_street_to_the_houses(known):
    got = act(known, "check")
    assert (got["title"], got["house"], got["count"]) == ("Район", "", 0) and {b["id"] for b in got["bodies"]} == {"adult", "cat"}, "the same who walk the house walk the street"
    ring = [{"id": f"f{k}", "op": "platform", "name": "Стена", "points": points, "top": 2.5, "height": 2.5} for k, points in enumerate(([-24, 2, -6, 2, -6, 3, -24, 3], [-24, 2, -23, 2, -23, 18, -24, 18], [-7, 2, -6, 2, -6, 18, -7, 18], [-24, 17, -6, 17, -6, 18, -24, 18]))]
    shut = act(known, "check", edits=ring)
    assert shut["bad"] >= 1 and any(p["ref"] and p["ref"]["id"] == town.HOUSE for p in shut["problems"])


def test_the_check_of_the_district_takes_the_house_that_is_not_saved_yet(known, monkeypatch):
    asked = []
    monkeypatch.setattr(tool.outdoors, "check_district", lambda *a, **k: asked.append(a) or {"bodies": [], "problems": []})
    act(known, "check")
    act(known, "check", drawn={"house": town.HOUSE, "changes": {"bodies": {"cat": None}}})
    assert [[b["id"] for b in a[1]] for a in asked] == [["adult", "cat"], ["adult"]]
    with pytest.raises(ValueError, match="drawn"):
        act(known, "check", drawn="N01")
    with pytest.raises(wm.WorldError):
        act(known, "check", drawn={"house": town.HOUSE, "changes": {"walls": {}}})


def test_an_agent_gets_the_answer_without_the_drawings(known):
    got = tool._check_view(act(known, "check", house=town.HOUSE), {})
    assert all("floors" not in b and set(b["route"]) == {"to", "length", "seconds"} for b in got["bodies"]) and len(json.dumps(got)) < 4000


def test_a_plan_as_solid_things(known):
    rows = act(known, "solids", house=town.HOUSE)["solids"]
    kinds = {kind: [r for r in rows if r["kind"] == kind] for kind in {r["kind"] for r in rows}}
    assert set(kinds) == {"wall", "floor", "ceiling", "step", "thing", "item"}

    def solid(x, y, z, but=()):
        """What stands at a point; the made-up house has only straight walls."""
        out = []
        for r in rows:
            w, h, d = r["size"]
            if abs(round(r["yaw"])) % 180 == 90:
                w, d = d, w
            if r["kind"] not in but and abs(r["at"][0] - x) < w / 2 and abs(r["at"][1] - y) < h / 2 and abs(r["at"][2] - z) < d / 2:
                out.append(r["kind"])
        return out
    assert solid(-14.95, 1, 7) == [] and solid(-14.95, 2.3, 7) and solid(-15.05, 2.3, 7) and solid(-14.95, 1, 8.5), "a door is a hole with a wall over it"
    assert solid(-10.1, 0.5, 7) and solid(-10.1, 1.5, 7) == [] and solid(-10.1, 2.4, 7), "a window has a wall under it and over it"
    assert solid(-20 + 0.05, 1, 5 + 0.05), "the outer corner is closed"
    assert solid(-12.5, 0.7, 7) == ["thing"] and solid(-12.5, 0.3, 7) == [], "there is air under the table"
    assert solid(-19.2, 2.95, 10) == [], "the floor above has a hole over the stair"
    assert solid(-12, 2.95, 7), "and is whole beside it"
    assert len(kinds["step"]) >= 15 and max(r["at"][1] for r in kinds["step"]) == pytest.approx(3 - 0.09, abs=0.01)
    turned = act(known, "solids", house=town.HOUSE, edits=[{"id": "move-1", "op": "move", "target": "obj-table", "x": -13, "y": 0, "z": 7, "yaw": 90, "ground": False}])["solids"]
    table = next(r for r in turned if r.get("id") == "obj-table")
    assert table["at"][::2] == [-13, 7] and table["yaw"] == 90


def test_what_stands_in_the_district_is_seen_as_it_is_checked(known):
    edits = [{"id": "p1", "op": "platform", "points": [12, 0, 16, 0, 16, 4, 12, 4], "top": 1.2, "height": 1.2}, {"id": "b1", "op": "place", "prefab": "Assets/Bench.prefab", "x": 20, "z": 10, "yaw": 30}]
    rows = act(known, "solids", edits=edits)["solids"]
    house = next(r for r in rows if r["kind"] == "house")
    assert (house["at"], house["size"]) == ([-15, 3, 9], [10, 6, 8])
    slab, bench = (next(r for r in rows if r.get("id") == ident) for ident in ("p1", "b1"))
    assert slab["size"] == [4, 1.2, 4] and slab["at"] == [14, 0.6, 2] and bench["size"] == [2, 0.8, 0.6] and bench["yaw"] == 30
    assert [p["kind"] for p in act(known, "check", edits=edits)["problems"]] == ["platform"]
    ramp = {"id": "r1", "op": "ramp", "points": [18, -4, 14, 0], "y_from": 0, "y_to": 1.2, "width": 1.5}
    assert act(known, "check", edits=[*edits, ramp])["problems"] == []
