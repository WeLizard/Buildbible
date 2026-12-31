"""The check of a plan: who gets where, what stops them, and no alarm where nothing is wrong (V-146, К3)."""
from __future__ import annotations

import copy

import pytest
import world_project as made

from buildbible.extensions.world_plan import check, outdoors, passage, plan as wp
from buildbible.onboarding import world_map as wm


@pytest.fixture(scope="module")
def house():
    return wp.read_measured(made.layout(), made.items(), made.scene())


def look(house, changes=None, edits=(), **more):
    return check.check_house(wp.merged(copy.deepcopy(house), changes or {}), list(edits), **more)


def told(answer):
    return [(p["kind"], p["ref"]["id"], p.get("bodies")) for p in answer["problems"]]


def put(ident, prefab, x, z, yaw=0):
    return {"id": ident, "op": "place", "prefab": f"Assets/Props/{prefab}.fbx", "x": x, "z": z, "yaw": yaw, "ground": False, "y": 0}


def test_the_house_as_it_stands_is_passable_for_everyone(house):
    answer = look(house)
    assert answer["problems"] == [] and answer["percent"] == 100
    adult, cat = answer["bodies"]
    assert (adult["rooms"], adult["of"], adult["lost"]) == (5, 5, [])
    way = adult["route"]
    assert way["to"] == "U1" and [p["over"] for p in way["parts"]] == [None, "D1", "ST1"], "from the yard through the door and up the stair"
    assert way["seconds"] == pytest.approx(way["length"] / 1.4, abs=1) and cat["route"]["seconds"] < way["seconds"]


def test_a_narrow_door_stops_the_one_it_is_too_narrow_for(house):
    answer = look(house, {"links": {"D3": {"width": 0.45}}})
    (door,) = answer["problems"]
    assert (door["kind"], door["sign"], door["ref"]["id"], door["bodies"]) == ("narrow", "bad", "D3", ["adult"])
    assert door["title"] == "Дверь узкая: 0,45 м" and "нужно 0,5 м" in door["text"] and "«Кладовая»" in door["text"]
    adult, cat = answer["bodies"]
    assert adult["lost"] == ["G3"] and adult["percent"] < 100 and cat["percent"] == 100 and answer["narrow"] == 1


def test_a_door_that_is_too_low_or_has_a_high_sill(house):
    assert told(look(house, {"links": {"D3": {"height": 1.6}}})) == [("low", "D3", ["adult"])]
    assert told(look(house, {"links": {"D3": {"sill": 0.5}}})) == [("step", "D3", ["adult", "cat"])]


def test_a_hatch_for_a_cat_is_no_fault_of_the_others(house):
    assert look(house, {"links": {"H1": {"level": "G", "kind": "crawl", "between": ["G2", "G3"], "axis": "z", "at": 9.0, "along": -12, "width": 0.3, "height": 0.3}}})["problems"] == []
    answer = look(house, {"links": {"D3": {"kind": "crawl", "width": 0.3, "height": 0.3}}})
    assert answer["problems"] == [] and answer["bodies"][0]["beyond"] == ["G3"], "a room entered by a hatch alone is not meant for a man"


def test_a_room_without_a_way_in(house):
    answer = look(house, {"links": {"D3": None}})
    (room,) = answer["problems"]
    assert (room["kind"], room["sign"], room["ref"], room["bodies"]) == ("noway", "bad", {"list": "areas", "id": "G3"}, ["adult", "cat"])
    assert "Ни двери" in room["text"]


def test_a_door_shut_by_furniture_names_the_culprit(house):
    answer = look(house, edits=[put("e1", "Sofa", -14.4, 11, 90)])
    (door,) = answer["problems"]
    assert (door["kind"], door["ref"]["id"], door["things"]) == ("blocked", "D3", ["e1"]) and "Диван" in door["text"]
    assert look(house, edits=[put("e1", "Sofa", -12.8, 12.3)])["problems"] == [], "the same sofa by the far wall is in nobody's way"


def test_a_dead_end_behind_furniture(house):
    answer = look(house, edits=[{"id": "m1", "op": "remove", "target": "obj-table"}, put("e1", "Sofa", -12, 6.2, 90), put("e2", "Sofa", -12, 8.0, 90)])
    kinds = {p["kind"] for p in answer["problems"]}
    assert "pocket" in kinds and answer["dead_ends"] == 1 and answer["percent"] < 100
    pocket = next(p for p in answer["problems"] if p["kind"] == "pocket")
    assert -11.6 < pocket["at"][0] < -10.2 and set(pocket["things"]) == {"e1", "e2"}


def test_a_stair_too_narrow_takes_the_whole_floor_with_it(house):
    answer = look(house, {"stairs": {"ST1": {"width": 0.4}}})
    (stair,) = answer["problems"]
    assert (stair["kind"], stair["sign"], stair["bodies"]) == ("stair-narrow", "bad", ["adult"]) and "«Спальня»" in stair["text"]


def test_only_what_was_put_here_is_told_to_stand_wrong(house):
    crowded = copy.deepcopy(house)
    table = next(o for o in crowded["objects"] if o["id"] == "obj-table")
    boiler = next(o for o in crowded["objects"] if o["id"] == "obj-boiler")
    boiler.update(x=table["x"] + 0.3, z=table["z"], y=0, level="G", area="G2")
    assert not {"overlap", "wall"} & {p["kind"] for p in look(crowded)["problems"]}, "the project has put them so"
    answer = look(house, edits=[put("e1", "Chair", -12.5, 7.2), put("e2", "Chair", -14.95, 8.4)])
    assert {(p["kind"], p["things"][0]) for p in answer["problems"]} == {("overlap", "e1"), ("wall", "e2")}
    under = [{"id": "m1", "op": "move", "target": "obj-cup", "x": -12.4, "z": 7.1, "yaw": 0, "ground": False, "y": 0.75}]
    assert look(house, edits=under)["problems"] == [], "a cup on a table is in its place"


def test_a_place_kept_free(house):
    zone = {"zones": {"K": {"level": "G", "kind": "keepclear", "name": "У плиты", "polygon": made.rect(-11.4, 5.3, -10.3, 6.4)}}}
    assert look(house, zone)["problems"] == []
    assert told(look(house, zone, [put("e1", "Chair", -10.8, 5.8)])) == [("keepclear", "e1", None)]


def test_a_tree_is_walked_under(house):
    yard = lambda name, h: {"id": "obj-x", "name": name, "x": -16.2, "y": 0, "z": 3.8, "yaw": 0, "size": [4, h, 4], "middle": [0, h / 2, 0], "level": "SITE", "area": "YARD", "stands": "floor", "item": False}
    assert look({**house, "objects": [yard("Куст", 1.5)]})["problems"], "a bush before the door shuts it"
    assert not look({**house, "objects": [yard("Дерево", 6)]})["problems"]


def test_a_way_between_two_rooms(house):
    way = look(house, route={"from": "G3", "to": "G2"})["bodies"][0]["route"]
    assert [p["level"] for p in way["parts"]] == ["G"] and way["to"] == "G2"
    first, last = way["parts"][0]["points"][0], way["parts"][0]["points"][-1]
    assert wp.contains(made.rect(-14.9, 9.1, -10.2, 12.8), *first) and wp.contains(made.rect(-14.9, 5.2, -10.2, 8.9), *last)
    assert passage.length(way["parts"][0]["points"]) >= passage.length([first, last])
    with pytest.raises(ValueError):
        look(house, route={"to": "nowhere"})


def test_a_plan_nobody_has_measured_is_walked_from_its_street_door():
    drawn = {**wp.empty("Новый"), "levels": [{"id": "G", "name": "Этаж", "y": 0, "height": 2.7, "walls": True}],
             "areas": [{"id": "A", "level": "G", "name": "Комната", "polygon": made.rect(0, 0, 4, 4)}, {"id": "B", "level": "G", "name": "Чулан", "polygon": made.rect(4.2, 0, 6, 4)}],
             "links": [{"id": "D", "level": "G", "kind": "door", "between": ["", "A"], "axis": "z", "at": -0.1, "along": 2, "width": 0.9, "height": 2.1, "sill": 0},
                       {"id": "E", "level": "G", "kind": "door", "between": ["A", "B"], "axis": "x", "at": 4.1, "along": 2, "width": 0.9, "height": 2.1, "sill": 0}]}
    answer = check.check_house(drawn)
    assert answer["problems"] == [] and [b["id"] for b in answer["bodies"]] == ["adult", "child", "cat", "mouse"] and answer["bodies"][0]["route"]["to"] == "B"
    assert check.check_house({**wp.empty(), "levels": drawn["levels"]})["bodies"][0]["percent"] == 0, "an empty floor is no error"


def test_the_masks_tell_where_a_body_has_been(house):
    floors = look(house, {"links": {"D3": None}})["bodies"][0]["floors"]["G"]
    rows, was = [], ""
    for row in floors["seen"]["rows"]:
        was = row or was
        rows.append(int(was, 16))
    at = lambda x, z: rows[int((z - floors["seen"]["z"]) / floors["seen"]["cell"])] >> int((x - floors["seen"]["x"]) / floors["seen"]["cell"]) & 1
    assert at(-17, 6) and not at(-12, 11) and not at(-15, 9)


def test_bits():
    assert passage.spread(0b1000, 2) == 0b111110 and passage.bits(0b1011) == 3
    sheet = passage.Sheet([0, 0, 1, 1], 0.1)
    rows = sheet.polygon([[0, 0], [1, 0], [1, 1], [0, 1]])
    assert sum(passage.bits(r) for r in rows) == 100 and sheet.near(rows, -0.4, 0.55, 1) == sheet.cell_of(0.05, 0.55)
    assert sheet.near(rows, -2, 0, 0.5) is None
    assert sum(passage.bits(r) for r in sheet.inner(rows, 0.2)) == 64 or sum(passage.bits(r) for r in sheet.inner(rows, 0.2)) == 36


# ---- the district ----------------------------------------------------------------------------------------------

MAN = {"id": "man", "name": "Человек", "height": 1.8, "width": 0.6}
CAT = {"id": "cat", "name": "Кошка", "height": 0.35, "width": 0.25}


def street(edits=(), more=()):
    dump = made.district()
    dump["objects"] += list(more)
    analysis = wm.analyse(dump, wm.load_rules())
    return outdoors.check_district(outdoors.District(dump, analysis, edits), [MAN, CAT], analysis["bounds"], {"N01": "Дом у дороги"})


def fence(gap=None, name="Fence"):
    sides = [(-26, -3, -4, -2.9), (-26, 21, -4, 21.1), (-26, -3, -25.9, 21), (-4.1, -3, -4, 21)]
    out = [made.box(f"{name}{n}", x0, 0, z0, x1, 1.6, z1) for n, (x0, z0, x1, z1) in enumerate(sides[1:])]
    x0, z0, x1, z1 = sides[0]
    return out + ([made.box(f"{name}-a", x0, 0, z0, -15 - gap / 2, 1.6, z1), made.box(f"{name}-b", -15 + gap / 2, 0, z0, x1, 1.6, z1)] if gap else [made.box(f"{name}-a", x0, 0, z0, x1, 1.6, z1)])


def test_the_street_leads_to_the_house():
    answer = street()
    assert answer["problems"] == [] and [b["percent"] for b in answer["bodies"]] == [100, 100]
    assert answer["bodies"][0]["route"]["to"] == "N01" and answer["bodies"][0]["route"]["length"] > 10


def test_a_yard_behind_a_whole_fence():
    (shut,) = street(more=fence())["problems"]
    assert (shut["kind"], shut["sign"], shut["bodies"], shut["ref"]["id"]) == ("house-noway", "bad", ["man", "cat"], "N01")
    assert "Дом у дороги" in shut["title"] and "забор" in shut["text"]
    assert street(more=fence(gap=1.2))["problems"] == []
    assert [p["bodies"] for p in street(more=fence(gap=0.55))["problems"]] == [["man"]], "a gap for a cat"
    gate = made.box("Gate", -15.6, 0, -3, -14.4, 1.4, -2.9)
    assert street(more=[*fence(gap=1.2), gate])["problems"] == [], "a gate opens"


def test_a_way_from_another_place_does_not_hide_a_house_one_cannot_come_to():
    west, east, far = flat("Terrain_W", 0, 0, 18, 20, 0), flat("Terrain_E", 22, 0, 40, 20, 0), flat("Terrain_M", 18, 0, 22, 20, -2)
    lake = flat("Water_1", 18, 0, 22, 20, -0.1)
    usual, asked = land(west, east, far, lake), land(west, east, far, lake, route={"from": "camp"})
    assert usual["problems"] and [p["ref"] for p in asked["problems"]] == [p["ref"] for p in usual["problems"]] and asked["percent"] == usual["percent"]
    dry = land(west, east, flat("Terrain_M", 18, 0, 22, 20, 0), route={"from": "camp"})
    assert dry["bodies"][0]["route"]["to"] == "start" and dry["problems"] == []


def test_a_plan_with_nothing_in_it_is_not_called_passable():
    got = check.check_house(wp.empty("Сарай"))
    assert [(p["kind"], p["sign"], p["at"]) for p in got["problems"]] == [("empty", "bad", None)] and got["bodies"], "there is somebody to walk and nowhere to"
    dump = {"format": wm.FORMAT, "version": wm.VERSION, "objects": [flat("Path_1", 0, 9, 8, 11, 0.02)], "instances": [], "catalog": []}
    analysis = wm.analyse(dump, wm.load_rules())
    assert [p["kind"] for p in outdoors.check_district(outdoors.District(dump, analysis, []), [MAN], analysis["bounds"])["problems"]] == ["empty"]


def test_one_mesh_of_the_whole_district_is_no_wall():
    assert street(more=[made.box("Streets_foundation", -40, -0.1, -10, 40, 0.5, 40)])["problems"] == []


def test_a_grey_box_stands_in_the_way_as_a_thing_does():
    stub = {"id": "s1", "op": "place", "name": "Сарай", "stub": [30, 2, 1], "x": -15, "z": -3, "yaw": 0, "ground": True}
    assert [p["ref"]["id"] for p in street([stub], fence()[:3])["problems"] if p["kind"] == "house-noway"] == ["N01"]


def flat(name, x0, z0, x1, z1, y0, y1=None):
    """A surface that goes from ``y0`` at its west side to ``y1`` at its east side."""
    y1 = y0 if y1 is None else y1
    return {"id": name, "name": name, "path": f"District/Land/{name}", "material": [], "pos": [x0, y0, z0], "yaw": 0, "bounds": [x0, min(y0, y1), z0, x1, max(y0, y1), z1], "hull": [[x0, z0], [x1, z0], [x1, z1], [x0, z1]],
            "tris": [x0, y0, z0, x0, y0, z1, x1, y1, z1, x0, y0, z0, x1, y1, z1, x1, y1, z0]}


def land(*pieces, edits=(), route=None):
    """Two places with something between them: the start in the west, the camp in the east."""
    dump = {"format": wm.FORMAT, "version": wm.VERSION, "objects": [flat("Path_1", 0, 9, 8, 11, 0.02), *pieces], "instances": [], "catalog": [],
            "points": [{"id": "start", "name": "Начало", "at": [2, 0, 10]}, {"id": "camp", "name": "Стоянка", "at": [38, 0, 10]}]}
    analysis = wm.analyse(dump, wm.load_rules())
    return outdoors.check_district(outdoors.District(dump, analysis, edits), [MAN, CAT], analysis["bounds"], route=route)


def test_a_steep_slope_and_deep_water_stop_everyone_and_a_ford_does_not():
    west, east = flat("Terrain_W", 0, 0, 18, 20, 0), flat("Terrain_E", 22, 0, 40, 20, 0)
    said = lambda *pieces, **more: [(p["kind"], p["ref"], p["title"]) for p in land(west, east, *pieces, **more)["problems"]]
    shut = [("house-noway", {"list": "points", "id": "camp"}, "Сюда не дойти: Стоянка")]
    assert said(flat("Terrain_M", 18, 0, 22, 20, 0)) == []
    assert said(flat("Terrain_M", 18, 0, 20, 20, 0, 1), flat("Terrain_N", 20, 0, 22, 20, 1, 0)) == [], "one goes over a low hill"
    assert said(flat("Terrain_M", 18, 0, 20, 20, 0, 4), flat("Terrain_N", 20, 0, 22, 20, 4, 0)) == shut
    assert said(flat("Terrain_M", 18, 0, 22, 20, -2), flat("Water_1", 18, 0, 22, 20, -0.1)) == shut
    assert said(flat("Terrain_M", 18, 0, 22, 20, -0.3), flat("Water_1", 18, 0, 22, 20, -0.1)) == [], "a ford"
    assert said(flat("Terrain_M", 18, 0, 22, 20, 0), flat("Water_1", 18, 0, 22, 20, 0.02)) == shut, "water drawn on the ground is water"
    bridge = {"id": "r1", "op": "road", "kind": "path", "width": 2, "points": [16, 5, 24, 5]}
    assert said(flat("Terrain_M", 18, 0, 22, 20, -2), flat("Water_1", 18, 0, 22, 20, -0.1), edits=[bridge]) == [], "a road over water"


def test_what_the_edits_have_put_wrong_outside():
    road = lambda *points: {"id": "r1", "op": "road", "kind": "road", "width": 4, "points": list(points)}
    kinds = lambda *edits: [(p["kind"], p["ref"]["id"]) for p in street(edits)["problems"]]
    assert kinds(road(-30, 9, 5, 9)) == [("road-house", "r1")] and kinds(road(20, -4, 20, 30)) == []
    assert kinds({"id": "k1", "op": "ramp", "points": [20, 5, 21, 5], "width": 2, "y_from": 0, "y_to": 1}) == [("ramp", "k1")]
    platform = {"id": "p1", "op": "platform", "points": [20, 5, 24, 5, 24, 9, 20, 9], "top": 1}
    assert kinds(platform) == [("platform", "p1")]
    assert kinds(platform, {"id": "k1", "op": "ramp", "points": [15, 7, 20, 7], "width": 2, "y_from": 0, "y_to": 1}) == []
    bench = {"id": "e1", "op": "place", "prefab": "Assets/Bench.prefab", "x": -15, "z": 5, "yaw": 0, "ground": True}
    assert kinds(bench) == [("overlap", "e1")] and kinds({**bench, "x": 25}) == []
    assert kinds({"id": "m1", "op": "move", "target": "inst-1", "x": 25, "z": 5, "yaw": 90, "ground": True}) == []
