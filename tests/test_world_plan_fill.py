"""The warehouse of a map and the filling of a room (V-146, К6): a thing is known by its name, a room gets what it lacks, nobody loses their way, and what
there is no model of stands as a plain box."""
from __future__ import annotations

import copy
import json

import pytest
import world_project as town

from buildbible.extensions.workbench import world as tool
from buildbible.extensions.world_plan import check, fill, plan as wp, things
from buildbible.onboarding import world_map as wm


def model(name, w, h, d, folder="Pack/Models", ext="fbx", in_scene=0):
    return {"id": f"Assets/{folder}/{name}.{ext}", "name": name, "size": [w, h, d], "in_scene": in_scene}


GOODS = [model("Fridge", 0.7, 1.9, 0.7), model("kitchen_table", 1.2, 0.75, 0.8), model("Chair_02", 0.45, 0.9, 0.5), model("Chair_doll", 0.05, 0.1, 0.05), model("Double Bed", 1.6, 0.6, 2.1), model("Wardrobe1", 1.2, 2.1, 0.6),
         model("Nightstand", 0.45, 0.5, 0.4), model("Armchair", 0.9, 0.9, 0.9), model("Tree_oak", 2.4, 4.5, 2.4), model("Bush_small", 0.9, 0.8, 0.9), model("Garden bench", 1.5, 0.8, 0.5)]


@pytest.fixture(scope="module")
def rules():
    return things.load()


@pytest.fixture(scope="module")
def house():
    return wp.read_measured(town.layout(), town.items(), town.scene())


def furnish(house, rules, room, goods=GOODS, edits=(), seed=1, changes=None):
    plan = wp.merged(copy.deepcopy(house), changes or {})
    return plan, fill.furnish(plan, list(edits), {}, things.stock(rules, goods), rules, room, seed)


# ---- names ----

@pytest.mark.parametrize("name, kind", [("Chair_02", "chair"), ("(Prb)Desk2", "desk"), ("KitchenSink", "sink"), ("Table Lamp", "lamp"), ("Flower Bed", "flowerbed"), ("dog bed", ""), ("Coffee_Table", "coffee_table"),
                                        ("Dining Table", "table"), ("Kitchen_Cabinet_3", "counter"), ("Tree_oak_Prefab", "tree"), ("Стул кухонный", "chair"), ("Детская кровать", "child_bed"), ("Zqx77", "")])
def test_a_thing_is_known_by_the_words_of_its_name(rules, name, kind):
    assert things.kind_of(name, rules) == kind


def test_every_title_is_known_as_its_own_kind(rules):
    """A stand-in is called by the title of its kind: the second filling must see it."""
    assert {k: things.kind_of(t["title"], rules) for k, t in rules["things"].items()} == {k: k for k in rules["things"]}
    assert {k: things.role_of({"name": r["title"]}, rules) for k, r in rules["rooms"].items()} == {k: k for k in rules["rooms"]}


def test_the_warehouse_holds_a_thing_once(rules):
    rows = things.stock(rules, [model("Chair_02", 0.5, 0.9, 0.5), model("Sofa", 2, 0.8, 0.9, in_scene=2)],
                        [model("Chair_02", 0.45, 0.9, 0.5, "Pack/Prefabs", "prefab"), model("Sofa", 4, 1.6, 1.8, "Pack/Prefabs", "prefab"), model("Chair_02", 0.5, 0.9, 0.5, "Other/Models"), {"id": "Assets/broken.fbx"}],
                        pictures={"Assets/Pack/Models/Chair_02.fbx": {"path": "Game/Assets/Pack/Models/Chair_02.fbx", "pic": "a.webp"}})
    by = {r["id"]: r for r in rows}
    assert set(by) == {"Assets/Pack/Prefabs/Chair_02.prefab", "Assets/Pack/Models/Sofa.fbx", "Assets/Other/Models/Chair_02.fbx"}, "the prefab stands for its model, unless the scene uses the model as it is"
    chair = by["Assets/Pack/Prefabs/Chair_02.prefab"]
    assert (chair["kind"], chair["title"], chair["family"], chair["size"]) == ("chair", "Стул", "furniture", [0.45, 0.9, 0.5]) and chair["pic"]["pic"] == "a.webp", "the picture is of the model"
    assert by["Assets/Pack/Models/Sofa.fbx"]["wall"] is True and by["Assets/Pack/Models/Sofa.fbx"]["size"] == [2, 0.8, 0.9]


def test_a_bed_stands_with_its_long_side_from_the_wall(rules):
    along = things.manners([2.1, 0.6, 1.6], rules["things"]["bed"])
    assert along["turn"] == -90 and "turn" not in things.manners([1.6, 0.6, 2.1], rules["things"]["bed"]) and things.manners([0.6, 2.1, 1.2], rules["things"]["wardrobe"])["turn"] == -90
    assert not things.manners([0.5, 0.3, 0.35], rules["things"]["microwave"]).get("floor"), "it stands on a table"


def test_a_project_has_rules_of_its_own(tmp_path):
    own = tmp_path / "world" / things.OWN
    own.parent.mkdir(parents=True)
    own.write_text(json.dumps({"things": {"throne": {"title": "Трон", "family": "furniture", "words": ["chair of king"], "at": "wall", "size": [1, 2, 1]}}, "rooms": {"hall_of_king": {"title": "Тронный зал", "words": ["трон*"], "needs": [["throne", 1]]}}}), encoding="utf-8")
    rules = things.load(tmp_path)
    assert things.kind_of("Chair of King", rules) == "throne" and things.kind_of("Chair", rules) == "chair" and things.role_of({"name": "Тронный зал"}, rules) == "hall_of_king"
    own.write_text(json.dumps({"rooms": {"x": {"title": "X", "words": [], "needs": [["nothing", 1]]}}}), encoding="utf-8")
    with pytest.raises(wm.WorldError, match="nothing"):
        things.load(tmp_path)


# ---- a room ----

@pytest.mark.parametrize("room, wants, lacks", [("G2", {"Холодильник"}, {"Мойка", "Плита"}), ("U1", {"Кровать", "Тумбочка", "Шкаф", "Кресло"}, {"Лампа"}), ("YARD", {"Дерево", "Куст", "Скамья"}, {"Клумба"})])
def test_a_room_gets_what_it_lacks_and_everyone_still_walks_it(house, rules, room, wants, lacks):
    plan, got = furnish(house, rules, room)
    names = {e["name"] for e in got["edits"]}
    assert wants <= names, "what the warehouse has"
    assert lacks <= {m["name"] for m in got["missing"]} and all(e.get("stub") for e in got["edits"] if e["name"] in lacks), "and plain boxes for what it has not"
    area = next(a for a in plan["areas"] if a["id"] == room)
    assert all(wp.contains(area["polygon"], e["x"], e["z"]) for e in got["edits"])
    answer = check.check_house(plan, wm.check_edits({"edits": got["edits"]})["edits"], {})
    assert answer["problems"] == [] and answer["percent"] >= 99, "nothing stands in the way, nothing stands in another thing; a pocket behind a bush is no fault"
    kinds = things.stock(rules, GOODS)
    assert not any("doll" in (e.get("prefab") or "") for e in got["edits"]) and any(k["name"] == "Chair doll" for k in kinds), "a chair for a doll is no chair for this kitchen"


def test_what_stands_there_is_counted(house, rules):
    _plan, first = furnish(house, rules, "G2")
    assert "Стол" not in {e["name"] for e in first["edits"]}, "the kitchen has its table already"
    _plan, more = furnish(house, rules, "G2", edits=first["edits"])
    assert {e["name"] for e in more["edits"]} <= {s["name"] for s in first["skipped"]} and not {e["id"] for e in more["edits"]} & {e["id"] for e in first["edits"]}, "a room that was filled lacks nothing"


def test_the_same_number_gives_the_same_room(house, rules):
    one, same, other = (furnish(house, rules, "U1", seed=n)[1]["edits"] for n in (4, 4, 5))
    assert one == same and one != other


def test_a_door_and_a_stair_stay_free(house, rules):
    plan, got = furnish(house, rules, "G1", changes={"areas": {"G1": {"role": "entry"}}})
    for e in got["edits"]:
        w, _h, d = e.get("stub") or e["size"]
        corners = check.rect_of(e["x"], e["z"], e["yaw"], (w, 0, d))
        assert not any(-16.65 < x < -15.75 and z < 6 for x, z in corners), "before the street door"
        assert not any(-19.7 < x < -18.7 and 7.5 < z < 12 for x, z in corners), "on the stair"


def test_a_room_of_no_known_kind_is_asked_about(house, rules):
    with pytest.raises(ValueError, match="кухня"):
        furnish(house, rules, "G3", changes={"areas": {"G3": {"name": "Комната 7"}}})
    assert furnish(house, rules, "G3", changes={"areas": {"G3": {"name": "Комната 7", "role": "store"}}})[1]["role"] == "store"
    with pytest.raises(ValueError, match="Z9"):
        furnish(house, rules, "Z9")


# ---- the edits it makes ----

def test_a_stand_in_is_an_edit_with_a_size_and_a_name():
    dump = town.district()
    stub = {"id": "place-1", "op": "place", "name": "Мойка", "stub": [0.8, 0.9, 0.6], "x": 1, "z": 2, "yaw": 0, "ground": False, "y": 0}
    assert wm.check_edits({"edits": [stub]}, dump)["edits"][0]["stub"] == [0.8, 0.9, 0.6]
    for wrong in ({**stub, "name": " "}, {**stub, "prefab": "Assets/Bench.prefab"}, {**stub, "stub": [1, 2]}, {**stub, "stub": [0, 1, 1]}):
        with pytest.raises(wm.WorldError):
            wm.check_edits({"edits": [wrong]}, dump)


def test_a_thing_goes_to_the_engine_with_the_size_the_plan_shows(tmp_path):
    town.put_map(tmp_path, town.district())
    bench = {"id": "place-1", "op": "place", "prefab": "Assets/Bench.prefab", "x": 1, "z": 2, "size": [9, 9, 9]}
    wm.save_edits(tmp_path, town.MAP, {"edits": [bench]}, "", "owner")
    assert wm.read_edits(tmp_path, town.MAP)[0]["edits"][0]["size"] == [2, 0.8, 0.6], "told by the engine, not by the one who asks"


def test_a_size_told_by_a_turned_copy_is_set_upright(tmp_path):
    """An older export told the box of the first copy as it stands in the scene."""
    dump = town.district()
    copy_ = lambda n, yaw, w, d: {"id": f"i{n}", "name": "Shelf", "path": "A/Shelf", "prefab": "Assets/Shelf.prefab", "pos": [0, 0, 0], "yaw": yaw, "bounds": [-w / 2, 0, -d / 2, w / 2, 2, d / 2]}
    dump["instances"] += [copy_(1, 90, 0.4, 1.2), copy_(2, 45, 1.13, 1.13)]
    dump["catalog"] += [{"id": "Assets/Shelf.prefab", "name": "Shelf", "size": [0.4, 2, 1.2], "in_scene": 2}, {"id": "Assets/Told.prefab", "name": "Told", "size": [1, 1, 2], "in_scene": 1, "scale": 1}]
    folder = town.put_map(tmp_path, dump)
    sizes = {c["name"]: c["size"] for c in wm.read_dump(folder / wm.DUMP)["catalog"]}
    assert sizes["Shelf"] == [1.2, 2, 0.4] and sizes["Told"] == [1, 1, 2] and sizes["Bench"] == [2, 0.8, 0.6]


# ---- the actions of the tool ----

@pytest.fixture
def known(tmp_path, monkeypatch):
    product, companion = tmp_path / "game", tmp_path / "comp"
    for rel, data in {**town.files(), "Game/Assets/Props/Sofa.fbx": b"model"}.items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    town.put_map(companion)
    monkeypatch.setattr(tool, "project_folders", lambda payload, state_dir: (product, companion))
    return product, companion


def act(action, **payload):
    return tool.action(action, {"project": "p", "map": town.MAP, **payload}, None)


def test_the_warehouse_of_a_house_with_its_pictures(known):
    got = act("stock", house=town.HOUSE)
    by = {r["name"]: r for r in got["things"]}
    assert {"Стул", "Диван", "Bench"} <= set(by) and by["Диван"]["pic"]["path"] == "Game/Assets/Props/Sofa.fbx" and "pic" not in by["Стул"], "a model that lies in the project has a picture to be taken"
    assert got["rooms"]["G2"] == "kitchen" and got["rooms"]["G3"] == "store" and ["kitchen", "Кухня"] in got["roles"] and got["kinds"]["sink"]["title"] == "Мойка"
    assert act("stock")["rooms"] == {}
    told = tool._stock_view(got, {"q": "диван"})
    assert told["found"] == 1 and "pic" not in told["things"][0]


def test_a_room_is_filled_and_nothing_is_written(known):
    _product, companion = known
    before = {p: p.read_bytes() for p in companion.rglob("*.json") if p.name != "things.json"}
    got = act("fill", house=town.HOUSE, room="G2", seed=2)
    assert got["role"] == "kitchen" and got["edits"] and got["missing"]
    saved = wm.save_edits(companion, town.MAP, {"edits": got["edits"]}, "", "owner")
    assert saved["sha256"] and act("check", house=town.HOUSE)["problems"] == []
    assert {p: p.read_bytes() for p in before} == before
    for wrong in ({"room": "G2"}, {"house": town.HOUSE, "room": "G2", "seed": "x"}):
        with pytest.raises(ValueError):
            act("fill", **wrong)


def test_a_missing_model_is_asked_for_once(known, monkeypatch):
    with pytest.raises(ValueError, match="списка вещей"):
        act("request", name="Мойка")
    kept = []

    def add(companion, by, kind, name, idea=""):
        kept.append({"id": f"t-{len(kept)}", "name": name, "kind": kind, "by": by, "idea": idea})
        return {"target": kept[-1]["id"]}
    monkeypatch.setattr(tool.conveyor, "active_spec", lambda companion: {"kinds": [{"id": "rule", "part": "rules"}, {"id": "prop", "part": "content"}]})
    monkeypatch.setattr(tool.conveyor, "state", lambda companion, milestone=True: {"things": kept})
    monkeypatch.setattr(tool.conveyor, "add_thing", add)
    first, again = (act("request", name=name, size=[0.8, 0.9, 0.6], where="Town, Кухня") for name in ("Мойка", "мойка "))
    assert (first["was"], again["was"], again["thing"]) == (False, True, first["thing"]) and len(kept) == 1
    assert kept[0]["kind"] == "prop" and "0,8 × 0,9 × 0,6 м" in kept[0]["idea"] and "Кухня" in kept[0]["idea"]
