"""Places made by rules (V-146, К2): the same number gives the same place, what is locked stays while the rest is made anew three times over, one gets
to every house, and what the person has chosen becomes a map that every part of «План мира» opens."""
from __future__ import annotations

import base64
import io
import json
import random
import math
import re

import pytest

from buildbible.extensions.workbench import world as tool
from buildbible.extensions.world_plan import check, make, plan as wp, things
from buildbible.extensions.world_plan.make import depths, drawn, homes, land as ld, picture, settle, sketch, wilds
from buildbible.onboarding import jobs, world_map as wm

RULES = {"size": 110, "density": 60, "houses": 6, "needs": ["plaza", "water"], "setting": "suburb"}


def made(layout="square", seed=3, rules=None, plan=None, hold=None, kind="settlement"):
    return make.make(None, kind, {**RULES, **(rules or {})} if kind == "settlement" else rules, layout, seed, plan, hold)


def boxes(plan):
    return [settle.box_of_house(h) for h in plan["houses"]]


def crossed(a, b):
    return min(a[2], b[2]) - max(a[0], b[0]) > 1e-6 and min(a[3], b[3]) - max(a[1], b[1]) > 1e-6


# ---- one place ----

@pytest.mark.parametrize("layout", settle.LAYOUTS)
def test_every_layout_is_a_place_one_can_live_in(layout):
    v = made(layout)
    p, half = v["plan"], RULES["size"] / 2
    assert v["lost"] == [] and len(p["houses"]) >= RULES["houses"] and p["plaza"] and p["water"] and p["roads"]
    assert all(max(map(abs, h["lot"])) <= half for h in p["houses"]), "no yard sticks out of the map"
    assert not [(a["id"], b["id"]) for i, a in enumerate(p["houses"]) for b in p["houses"][i + 1:] if crossed(a["lot"], b["lot"])], "no two yards share ground"
    assert all(h["lot"][0] <= b[0] and h["lot"][1] <= b[1] and b[2] <= h["lot"][2] and b[3] <= h["lot"][3] for h, b in zip(p["houses"], boxes(p)))
    land = ld.Land(p["size"])
    streets = land.empty()
    for r in p["roads"]:
        streets = [a | b for a, b in zip(streets, land.band(r["points"], r["width"]))]
    wet = [land.shape(w["points"]) for w in p["water"]]
    for b in boxes(p):
        ground = land.sheet.polygon(ld.box(*b))
        assert not land.meets(ground, streets) and not any(land.meets(ground, w) for w in wet), "a house stands neither on a street nor in the water"
    assert {q["id"] for q in p["links"]} == {h["id"] for h in p["houses"]}, "every house has its path"


def test_the_same_number_gives_the_same_place():
    assert made("mixed", 7) == made("mixed", 7)
    assert made("mixed", 7)["plan"] != made("mixed", 8)["plan"]
    assert made("mixed", 7, {"density": 20})["plan"] != made("mixed", 7)["plan"]


def test_what_is_asked_for_is_there_and_more_houses_come_with_density():
    p = made("line", 5, {"needs": ["ring", "park", "fence"]})["plan"]
    assert p["parks"] and all(h["fence"] for h in p["houses"]) and not p["water"]
    assert any(math.dist(r["points"][0], r["points"][-1]) < 0.1 for r in p["roads"]), "the ring road is a ring"
    few, many = (len(made("blocks", 5, {"density": d, "houses": 0})["plan"]["houses"]) for d in (10, 100))
    assert few < many


def test_what_does_not_fit_is_told():
    v = made("square", 3, {"size": 60, "houses": 50})
    assert any("из 50" in s for s in v["said"])


# ---- what is locked ----

@pytest.mark.parametrize("hold", [["plaza", "roads"], ["houses"], ["water", "houses", "green"], ["roads"], list(settle.PARTS)])
def test_what_is_locked_stays_while_the_rest_is_made_anew(hold):
    first = now = made("square", 3)
    for n in range(3):
        now = made("square", 40 + n, {"size": 200}, now["plan"], hold)
        kept, was = settle.held(now["plan"], hold), settle.held(first["plan"], hold)
        if "green" in hold:      # a tree goes only from under a new house or path
            for name in ("trees", "bushes"):
                gone = [t for t in was["green"][name] if t not in kept["green"][name]]
                assert len(gone) < len(was["green"][name]) / 2 and all(t in was["green"][name] for t in kept["green"][name]), "nothing new grows in the locked green"
            kept, was = {**kept, "green": 0}, {**was, "green": 0}
        assert kept == was and now["plan"]["size"] == RULES["size"], "the size of the place stays with what is locked in it"
        assert now["lost"] == []
    if len(hold) < 5:
        assert now["plan"] != first["plan"]


def test_the_new_goes_round_the_locked():
    first = made("ring", 3)["plan"]
    for seed in range(20, 24):
        p = made("ring", seed, plan=first, hold=["houses"])["plan"]
        land = ld.Land(p["size"])
        lots = land.empty()
        for h in first["houses"]:
            lots = [a | b for a, b in zip(lots, land.sheet.polygon(ld.box(*h["lot"])))]
        assert not any(land.meets(lots, land.sheet.polygon(w["points"])) for w in p["water"])
        walls = [land.sheet.polygon(ld.box(*b)) for b in boxes(p)]
        assert not any(land.meets(w, land.band(r["points"], r["width"])) for w in walls for r in p["roads"]), "a street does not go through a locked house"
        q = made("ring", seed, plan=first, hold=["roads", "plaza"])["plan"]
        wet = [land.sheet.polygon(w["points"]) for w in q["water"]]
        assert not any(land.meets(w, land.band(r["points"], r["width"])) for w in wet for r in q["roads"]), "a new pond does not flood a locked street"


# ---- one house ----

HOUSE = {"area": 140, "floors": 2, "bedrooms": 3, "needs": ["living", "kitchen", "bathroom", "wc", "office"], "setting": "suburb"}


def house(layout="spine", seed=3, rules=None, plan=None, hold=None):
    return make.make(None, "house", {**HOUSE, **(rules or {})}, layout, seed, plan, hold)


def overlaps(p):
    """Rooms that lie on one another: the walk does not notice them."""
    sheets, out = {}, []
    size = max(abs(v) for a in p["areas"] for q in a["polygon"] for v in q) * 2 + 2
    for a in p["areas"]:
        land = ld.Land(size)
        for name, was in sheets.get(a["level"], []):
            if sum(bin(x & y).count("1") for x, y in zip(was, land.sheet.polygon(a["polygon"]))) > 2:
                out.append((name, a["name"]))
        sheets.setdefault(a["level"], []).append((a["name"], land.sheet.polygon(a["polygon"])))
    return out


@pytest.mark.parametrize("layout", homes.LAYOUTS)
@pytest.mark.parametrize("rules", [{}, {"area": 90, "floors": 1, "bedrooms": 2}, {"area": 240, "floors": 3, "bedrooms": 5, "needs": [*HOUSE["needs"], "garage", "terrace", "laundry"]}])
def test_every_layout_is_a_house_one_can_walk_through(layout, rules):
    v = house(layout, 5, rules)
    p, asked = v["plan"], {**HOUSE, **rules}
    assert v["lost"] == [] and p["floors"] == asked["floors"] and overlaps(p) == []
    roles = [a["role"] for a in p["areas"]]
    assert roles.count("bedroom") >= asked["bedrooms"] - 1 and {"living", "kitchen"} <= set(roles)
    levels = [v["id"] for v in p["levels"] if v.get("walls")]
    assert len(levels) == asked["floors"] and all(sum(a["level"] == q for a in p["areas"]) >= 3 for q in levels), "no floor stands empty"
    assert len(p["stairs"]) == asked["floors"] - 1
    for name in homes.OWN:
        ids = [r["id"] for r in p[name]]
        assert len(ids) == len(set(ids)), name
    street = [q for q in p["links"] if homes.STREET in q["between"]]
    assert street and all(q["level"] == levels[0] for q in street), "one comes in from the street"
    if "terrace" in asked["needs"]:
        assert [a["role"] for a in p["areas"] if a["level"] == "OUT"] == ["terrace"]


def test_the_same_number_gives_the_same_house():
    assert house("wing", 7) == house("wing", 7) and house("wing", 7)["plan"] != house("wing", 8)["plan"]


@pytest.mark.parametrize("layout", homes.LAYOUTS)
def test_the_liked_floor_stays_while_the_other_is_made_anew(layout):
    part = lambda p, low: [[a for a in p[name] if (a["level"] in ("F1", "OUT")) == low] for name in ("areas", "links", "windows")]
    first, upper = house(layout, 1)["plan"], []
    for seed in (11, 12, 13):
        got = house(layout, seed, {"area": 60, "floors": 1}, first, ["low"])
        assert got["plan"]["frame"] == first["frame"] and got["plan"]["stairs"] == first["stairs"], "the rooms do not stay without the walls they lean on"
        assert part(got["plan"], True) == part(first, True) and got["lost"] == [] and overlaps(got["plan"]) == []
        upper.append(part(got["plan"], False))
    assert any(u != part(first, False) for u in upper), "the open floor is another one"


def test_what_a_house_has_no_room_for_is_told():
    v = house("spine", 2, {"area": 60, "floors": 2, "bedrooms": 5, "needs": [*homes.NEEDS]})
    assert v["plan"]["floors"] == 1 and any("Этажей 1, а не 2" in s for s in v["said"]) and any(s.startswith("Не поместилось") for s in v["said"])
    assert dict(map(tuple, v["facts"]))["Этажи"] == "1"


def test_a_house_by_words():
    got = make.words(None, "house", "двухэтажный дом 140 м², 3 спальни, гараж и терраса, у моря")
    assert {k: got["rules"][k] for k in ("area", "floors", "bedrooms")} == {"area": 140, "floors": 2, "bedrooms": 3} and got["rules"]["needs"] == ["garage", "terrace"]
    assert make.words(None, "house", "маленький домик в деревне")["rules"] == {"setting": "village", "area": 60}


@pytest.mark.parametrize("yaw", [0, 90, 180, 270])
def test_a_house_is_turned_with_everything_in_it(yaw):
    p = house("corner", 4, {"needs": [*HOUSE["needs"], "terrace"]})["plan"]
    changes, door = homes.placed(p, 30, -12, yaw)
    wp.check_changes(changes)
    now = {**wp.empty(), **{name: [{"id": k, **v} for k, v in rows.items()] for name, rows in changes.items()}}
    assert homes.lost(now) == [] and overlaps(now) == [], "one walks a turned house as well"
    box = [f(q[k] for a in now["areas"] if a["level"] == "F1" for q in a["polygon"]) for f in (min, max) for k in (0, 1)]
    assert abs((box[0] + box[2]) / 2 - 30) < 2.5 and abs((box[1] + box[3]) / 2 + 12) < 2.5
    ahead = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}[yaw]
    assert (door[0] - 30) * ahead[0] + (door[1] + 12) * ahead[1] > 2, "the front looks where it was turned"


@pytest.mark.parametrize("size, floors, rooms", [((3.1, 3.1), 1, 1), ((5.3, 6.1), 1, 2), ((8, 9), 2, 5), ((14, 11), 2, 8)])
def test_a_house_that_stands_gets_rooms_inside_its_walls(size, floors, rooms):
    p = homes.furnish(*size, floors, "a")
    points = [q for a in p["areas"] for q in a["polygon"]]
    assert len(p["areas"]) >= rooms and homes.lost(p) == [] and overlaps(p) == [] and p["floors"] == floors
    assert all(max(q[k] for q in points) - min(q[k] for q in points) <= size[k] - 0.3 for k in (0, 1))
    assert homes.furnish(2, 9, 1, "a") is None, "a shed stays a shed"


# ---- words and refusals ----

# ---- a dungeon ----

DEEP = {"size": 70, "rooms": 9, "loops": 30, "needs": ["lock", "treasure", "great", "columns"], "setting": "old"}


def reached(plan, shut=()):
    """Where one gets from the street by the doors themselves."""
    seen, more = {"street"}, True
    while more:
        more = False
        for q in plan["links"]:
            if q["id"] not in shut and len(seen & set(q["between"])) == 1:
                seen |= set(q["between"])
                more = True
    return seen


@pytest.mark.parametrize("layout", depths.LAYOUTS)
@pytest.mark.parametrize("rules", [{}, {"size": 50, "rooms": 5, "loops": 0, "needs": ["lock", "camp"]}, {"size": 130, "rooms": 20, "loops": 80, "needs": [*depths.NEEDS]}])
def test_every_layout_is_a_dungeon_whose_key_lies_before_its_lock(layout, rules):
    v = made(layout, 4, {**DEEP, **rules}, kind="dungeon")
    p, half = v["plan"], v["plan"]["size"]
    assert v["lost"] == [] and overlaps(p) == [] and all(0 <= x <= half and 0 <= z <= half for a in p["areas"] for x, z in a["polygon"])
    ids, key, goal = {a["id"] for a in p["areas"]}, p["order"]["key"], p["order"]["goal"]
    assert reached(p) == {"street", *ids}, "nobody is shut in"
    if key:
        before = reached(p, p["order"]["lock"])
        assert key in before and goal not in before, "the key is taken before the door it opens, and there is no way round that door"
        assert any(g["id"] == "key" for g in p["goods"])
    else:
        assert any("люч" in s for s in v["said"]), "what is left out is told"


@pytest.mark.parametrize("seed", range(6))
def test_the_smallest_ring_is_a_place_too(seed):
    v = made("ring", seed, {"size": 40, "rooms": 4, "loops": 0, "needs": [*depths.NEEDS]}, kind="dungeon")
    assert len(v["plan"]["rooms"]) >= 3 and v["lost"] == [] and overlaps(v["plan"]) == []


def test_a_single_hall_is_told_and_has_no_lock():
    said = []
    rooms = [{"id": "R1", "box": [10, 10, 20, 20]}]
    order = depths._order(depths.Rock(40, rooms), rooms, ["lock", "treasure"], random.Random(1), False, said)
    assert (order["start"], order["goal"], order["key"], order["lock"]) == ("R1", "R1", "", []) and "один зал" in said[0]


def test_a_dungeon_is_the_same_for_its_number_and_keeps_what_is_liked():
    first = made("tree", 6, DEEP, kind="dungeon")
    assert first == made("tree", 6, DEEP, kind="dungeon") and first["plan"] != made("tree", 7, DEEP, kind="dungeon")["plan"]
    p, others = first["plan"], []
    for seed in (21, 22, 23):
        q = made("tree", seed, {**DEEP, "size": 120, "rooms": 20}, p, ["rooms"], "dungeon")
        assert q["plan"]["rooms"] == p["rooms"] and q["plan"]["size"] == p["size"] and q["lost"] == []
        others.append(q["plan"]["ways"])
        q = made("tree", seed, DEEP, p, ["ways"], "dungeon")["plan"]
        assert q["rooms"] == p["rooms"] and q["ways"] == p["ways"], "the ways do not stay without their halls"
    assert any(w != p["ways"] for w in others)
    got = make.words(None, "dungeon", "запутанное подземелье, 12 залов, ключ и сокровищница")["rules"]
    assert (got["rooms"], got["loops"], got["needs"]) == (12, 80, ["lock", "treasure"])


# ---- open country ----

WILD = {"size": 160, "relief": 25, "woods": 40, "needs": ["water", "hut", "camp", "lookout"], "setting": "village"}


@pytest.mark.parametrize("layout", wilds.LAYOUTS)
@pytest.mark.parametrize("rules", [{}, {"size": 100, "relief": 70, "woods": 100}, {"size": 300, "relief": 40, "woods": 0, "needs": [*wilds.NEEDS]}])
def test_every_layout_is_a_land_with_a_trail_to_every_place(layout, rules):
    v = made(layout, 4, {**WILD, **rules}, kind="terrain")
    p, land = v["plan"], wilds.Land(v["plan"]["size"], v["plan"]["heights"], v["plan"]["level"])
    assert v["lost"] == [] and {"start", "exit", "hut", "camp"} <= {q["kind"] for q in p["places"]} and p["level"] is not None
    for t in p["trails"]:
        for a, b in zip(t["points"], t["points"][1:]):
            run = math.dist(a, b)
            assert run < land.cell or abs(land.at(*a) - land.at(*b)) / run < math.tan(math.radians(35)), "a trail does not climb a wall"
            assert p["level"] - land.at(*b) < 0.35, "and goes through a river only by a ford"
    assert all(land.at(x, z) >= p["level"] - 0.05 for x, z, *_ in p["trees"]) and bool(p["trees"]) == bool({**WILD, **rules}["woods"])
    line = [(a, b) for t in p["trails"] for a, b in zip(t["points"], t["points"][1:])]
    assert all(min(math.dist((x, z), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)) for a, b in line) > 0.7 for x, z, _ in p["trees"]), "no tree stands on a trail"


def test_a_land_is_the_same_for_its_number_and_keeps_what_is_liked():
    first = made("valley", 6, WILD, kind="terrain")
    assert first == made("valley", 6, WILD, kind="terrain") and first["plan"] != made("valley", 7, WILD, kind="terrain")["plan"]
    p, seen = first["plan"], []
    for seed in (31, 32, 33):
        q = made("valley", seed, {**WILD, "size": 300}, p, ["land"], "terrain")
        assert q["plan"]["heights"] == p["heights"] and q["plan"]["size"] == p["size"] and q["lost"] == []
        seen.append(q["plan"]["trails"])
        q = made("valley", seed, WILD, p, ["woods"], "terrain")["plan"]
        assert q["trees"] == p["trees"] and q["heights"] == p["heights"], "a wood does not hang in the air: the land stays with it"
    assert any(t != p["trails"] for t in seen)
    got = make.words(None, "terrain", "горы, 300 м, озеро, пещера и густой лес")["rules"]
    assert {k: got[k] for k in ("size", "relief", "woods")} == {"size": 300, "relief": 60, "woods": 80} and got["needs"] == ["water", "cave"]


def test_what_a_land_has_no_place_for_is_told():
    v = made("river", 3, {**WILD, "relief": 5, "needs": ["cave"]}, kind="terrain")
    assert not [q for q in v["plan"]["places"] if q["kind"] == "cave"] and any("пещер" in s for s in v["said"])


def test_a_description_becomes_rules():
    got = make.words(None, "settlement", "Уютная деревушка, 12 домов с двориками, мощёная площадь")
    assert got["rules"] == {"setting": "village", "needs": ["plaza", "fence"], "houses": 12} and "деревня" in got["told"]
    assert make.words(None, "settlement", "большой плотный город у моря")["rules"] == {"setting": "town", "needs": ["water"], "size": 260, "density": 90}
    assert make.words(None, "settlement", "фыва олдж") == {"rules": {}, "told": []}


@pytest.mark.parametrize("change, said", [({"kind": "castle"}, "Вида места"), ({"kind": ["dungeon"]}, "Вида места"), ({"layout": {}}, "Планировки"), ({"rules": {"setting": ["town"]}}, "Обстановки"), ({"layout": "zigzag"}, "Планировки"), ({"seed": "7"}, "seed"), ({"seed": -1}, "seed"), ({"rules": {"needs": ["volcano"]}}, "needs"), ({"rules": {"setting": "moon"}}, "Обстановки"),
                                          ({"rules": {"colour": 1}}, "Таких правил нет"), ({"hold": ["sky"], "plan": {}}, "Закреп"), ({"hold": ["roads"]}, "Закреп"), ({"hold": ["roads"], "plan": {"size": 100}}, "не читается"),
                                          ({"hold": ["roads"], "plan": {"size": 100, "roads": [{"id": "x"}]}}, "не читается"), ({"hold": ["roads"], "plan": {"size": 100, "roads": [[float("nan")]]}}, "не число")])
def test_wrong_words_are_refused_in_plain_words(change, said):
    asked = {"kind": "settlement", "layout": "ring", "seed": 1, "rules": {}, **change}
    with pytest.raises(ValueError, match=said):
        make.make(None, asked["kind"], asked["rules"], asked["layout"], asked["seed"], asked.get("plan"), asked.get("hold"))


def test_a_number_out_of_its_limits_comes_to_the_nearest():
    assert made(rules={"size": 9})["rules"]["size"] == 60


def test_a_project_has_settings_of_its_own(tmp_path):
    (tmp_path / "world").mkdir()
    (tmp_path / "world" / "settings.json").write_text(json.dumps({"settings": {"farm": {"title": "Хутор", "words": ["хутор*"], "house": {"w": [5, 6], "d": [5, 6], "floors": [1, 1]}}}}), encoding="utf-8")
    assert make.settings(tmp_path)["farm"]["road"] == make.settings()["suburb"]["road"], "what it does not say is as in the suburb"
    p = make.make(tmp_path, "settlement", {**RULES, "setting": "farm"}, "ring", 2)["plan"]
    assert {h["floors"] for h in p["houses"]} == {1} and max(h["w"] for h in p["houses"]) <= 6
    assert make.words(tmp_path, "settlement", "хуторок в степи")["rules"]["setting"] == "farm"


# ---- a place by a drawing ----

def drawing(**over):
    """A river from the west to the east, a hill in the north-west, a road across it, houses in the south-east, a wood in the south-west."""
    n = sketch.SIDE
    rows = lambda test, yes="1": ["".join(yes if test((i + 0.5) / n, (j + 0.5) / n) else "0" for i in range(n)) for j in range(n)]
    high = [[34.0 if u < 0.3 and v > 0.7 else 12.0 if v < 0.4 else None for u in [(i + 0.5) / n for i in range(n)]] for v in [(j + 0.5) / n for j in range(n)]]
    return {**sketch.blank("Проба", 240), "heights": high, "water": rows(lambda u, v: abs(v - 0.5) < 0.03), "homes": rows(lambda u, v: 0.62 < u < 0.92 and 0.1 < v < 0.34),
            "woods": rows(lambda u, v: u < 0.35 and v < 0.35), "roads": [{"kind": "main", "points": [[0.5, 0], [0.5, 1]]}], "places": [{"kind": "lookout", "at": [0.15, 0.85]}], **over}


@pytest.mark.parametrize("layout", drawn.LAYOUTS)
def test_what_is_drawn_stays_where_it_was_drawn(layout):
    v = make.make(None, "drawn", {}, layout, 4, drawing=drawing())
    p = v["plan"]
    land = wilds.Land(p["size"], p["heights"], p["level"])
    at = lambda u, v_: land.at(u * 240, v_ * 240)
    assert v["lost"] == [] and len(p["houses"]) >= 4
    assert at(0.15, 0.85) > at(0.8, 0.2) + 12 and abs(at(0.8, 0.2) - 12) < 3, "the hill and the plain are as high as they were painted"
    wet = lambda u, v_: p["top"][round(v_ * (len(p["top"]) - 1))][round(u * (len(p["top"][0]) - 1))] is not None
    assert all(wet(u, 0.5) and at(u, 0.5) < min(at(u, 0.42), at(u, 0.58)) for u in (0.1, 0.3, 0.75, 0.9)), "the river lies in its bed"
    assert all(0.55 < h["x"] / 240 < 0.99 and 0.04 < h["z"] / 240 < 0.41 for h in p["houses"]), "houses stand where a quarter was painted"
    assert sum(t[0] < 84 and t[1] < 84 for t in p["trees"]) > 20
    assert any(all(abs(x - 120) < 3 for x, _ in r["points"]) and {round(r["points"][0][1]), round(r["points"][-1][1])} == {0, 240} for r in p["roads"]), "the road crosses the map"
    assert v == make.make(None, "drawn", {}, layout, 4, drawing=drawing())


def shown(image, kind="PNG"):
    data = io.BytesIO()
    image.save(data, kind)
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


def painted(colours):
    """The same place as on ``drawing``, painted in these colours."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (800, 800), colours["land"])
    d = ImageDraw.Draw(image)
    d.ellipse((40, 500, 300, 760), fill=colours["woods"])
    d.rectangle((0, 370, 800, 430), fill=colours["water"])
    d.line((400, 0, 400, 800), fill=colours["road"], width=18)
    for x in range(520, 720, 50):
        for y in range(540, 700, 50):
            d.rectangle((x, y, x + 30, y + 30), fill=colours["homes"])
    return image


@pytest.mark.parametrize("marked", [False, True])
def test_a_picture_of_a_map_becomes_layers(marked):
    colours = picture.MARKS if marked else {"land": "#b9c98a", "woods": "#3c6b35", "water": "#4a86b8", "road": "#d9c9a0", "homes": "#a8452f"}
    got = picture.layers(shown(painted(colours)), marked=marked)
    layers, n = got["layers"], sketch.SIDE
    on = lambda name, u, v: layers[name][int(v * n)][int(u * n)] == "1"
    assert on("water", 0.1, 0.5) and on("water", 0.5, 0.5) and not on("water", 0.5, 0.7), "the river goes on under the bridge"
    assert on("woods", 0.2, 0.2) and not on("woods", 0.8, 0.8) and on("homes", 0.67, 0.3) and not on("homes", 0.2, 0.8)
    assert len(layers["roads"]) == 1 and sorted(round(p[1]) for p in (layers["roads"][0]["points"][0], layers["roads"][0]["points"][-1])) == [0, 1]
    ids = {c["means"]: c["id"] for c in got["colours"]}
    other = picture.layers(shown(painted(colours)), {ids["water"]: "land"}, marked=marked)
    assert not any("1" in row for row in other["layers"]["water"]), "a colour means what the person says"


def test_a_heat_map_becomes_heights():
    from PIL import Image

    line = picture._scale(picture.SCALES["heat"][1]).round().astype("uint8")
    image = Image.fromarray(line[None].repeat(64, 0)).resize((640, 640), Image.Resampling.BILINEAR)
    got = picture.heights(shown(image), 10, 50)
    row = got["heights"][60]
    assert got["scale"] == "heat" and got["known"] == 1 and abs(row[2] - 10) < 2 and abs(row[64] - 30) < 2 and abs(row[-3] - 50) < 2
    assert abs(picture.heights(shown(image), 10, 50, turned=True)["heights"][60][2] - 50) < 2


# ---- the tool ----

@pytest.fixture
def act(tmp_path, monkeypatch):
    companion = tmp_path / "comp"
    companion.mkdir()
    monkeypatch.setattr(tool, "project_folders", lambda state, project: (None, companion))
    run = lambda name, **payload: tool.action(name, {"project": "p", **payload}, tmp_path)
    run.companion = companion
    return run


GOODS = [{"id": "Assets/Oak.fbx", "name": "Tree_oak", "size": [2.0, 5.0, 2.0]}, {"id": "Assets/Lamp.fbx", "name": "Streetlight", "size": [0.4, 4.0, 0.4]}]


def test_the_chosen_one_becomes_a_map_that_opens_everywhere(act):
    old = act.companion / "world" / "Old"
    old.mkdir(parents=True)
    (old / wm.DUMP).write_text(json.dumps({"format": wm.FORMAT, "version": wm.VERSION, "source": {"kind": "unity", "name": "old"}, "units": "m", "up": "y", "objects": [], "catalog": GOODS}), encoding="utf-8")
    v = act("make", kind="settlement", layout="square", seed=3, rules=RULES)
    got = act("make_apply", variant={k: v[k] for k in ("kind", "layout", "seed", "rules", "plan")}, title="Посёлок у пруда")
    assert got["map"] == "Poselok_u_pruda" and act("make_apply", variant=v, title="Посёлок у пруда")["map"] == "Poselok_u_pruda_2", "a map that is there is never written over"
    data = wm.view_data(act.companion, got["map"])
    seen, plan = data["analysis"], v["plan"]
    assert seen["source"]["kind"] == "made" and len(seen["houses"]) == len(seen["lots"]) == len(plan["houses"])
    layers = {re.sub(r"_\d+$", "", o["name"].split("__")[0]): wm.classify(o, wm.load_rules()) for o in wm.read_dump(act.companion / "world" / got["map"] / wm.DUMP)["objects"]}
    assert {k: layers[k] for k in ("Streets", "Plaza", "Water", "Trees", "Ground")} == {"Streets": "road", "Plaza": "sidewalk", "Water": "water", "Trees": "tree", "Ground": "lot"}
    ids = [o["id"] for o in wm.read_dump(act.companion / "world" / got["map"] / wm.DUMP)["objects"]]
    assert len(ids) == len(set(ids)) and all(i.startswith("made:") for i in ids)
    walked = act("check", map=got["map"], masks=False)
    assert walked["problems"] == [], "a grown person gets from the street to every house"
    trees = [r for r in act("stock", map=got["map"])["things"] if r["id"] == "Assets/Oak.fbx"]
    assert trees and trees[0]["in_scene"] == len(plan["trees"]), "the trees are the models the project has"
    house = next(o for o in data["dump"]["objects"] if o["id"] == "made:house-1") if "dump" in data else None
    assert house is None or house["bounds"][4] > 2
    saved = wm.save_edits(act.companion, got["map"], {"edits": [{"id": "e1", "op": "move", "target": "made:tree-1", "x": 1, "z": 2}]}, "", "owner")
    assert saved["sha256"]


def test_the_houses_of_a_made_place_have_rooms_one_gets_to_from_the_street(act):
    v = act("make", kind="settlement", layout="ring", seed=5, rules={**RULES, "houses": 4, "density": 30})
    got = act("make_apply", variant=v, title="С домами")
    houses = act("houses", map=got["map"])["houses"]
    assert got["plans"] == len(houses) == len(v["plan"]["houses"]) and not any(h.get("error") for h in houses)
    boxes_ = {h["group"]: h["box"] for h in wm.view_data(act.companion, got["map"])["analysis"]["houses"]}
    for h in houses:
        plan = wp.full(None, act.companion, got["map"], h["house"])
        x0, z0, x1, z1 = boxes_[h["house"]]
        assert all(x0 - 0.01 <= x <= x1 + 0.01 and z0 - 0.01 <= z <= z1 + 0.01 for a in plan["areas"] for x, z in a["polygon"]), "the rooms are inside the shell"
        assert overlaps(plan) == []
    assert act("check", map=got["map"], house=houses[0]["house"], masks=False)["problems"] == []
    walked = act("check", map=got["map"], masks=False, route={"to": houses[0]["house"]})
    at, door = walked["bodies"][0]["route"]["parts"][-1]["points"][-1], check.front_door(wp.full(None, act.companion, got["map"], houses[0]["house"]))
    assert walked["problems"] == [] and math.dist(at, door) < 1, "the way leads to the door and not to the back wall"
    bare = act("make_apply", variant=v, title="Без комнат", inside=False)
    assert bare["plans"] == 0 and act("houses", map=bare["map"])["houses"] == []


def test_a_made_house_opens_in_the_editor_and_is_changed_there(act):
    v = act("make", kind="house", layout="across", seed=3, rules={**HOUSE, "needs": [*HOUSE["needs"], "terrace"]})
    got = act("make_apply", variant=v, title="Дом у дороги")
    (one,) = act("houses", map=got["map"])["houses"]
    plan = wp.full(None, act.companion, got["map"], one["house"])
    assert [a["name"] for a in plan["areas"]] == [a["name"] for a in v["plan"]["areas"]] and one["title"]
    assert act("check", map=got["map"], house=one["house"], masks=False)["problems"] == [] == act("check", map=got["map"], masks=False)["problems"]


def test_a_made_dungeon_opens_as_a_plan_with_its_things(act):
    v = act("make", kind="dungeon", layout="grid", seed=5, rules=DEEP)
    got = act("make_apply", variant=v, title="Старые катакомбы")
    (one,) = act("houses", map=got["map"])["houses"]
    plan = wp.full(None, act.companion, got["map"], one["house"])
    assert [a["name"] for a in plan["areas"]] == [a["name"] for a in v["plan"]["areas"]] and len(plan["paths"]) == 2
    edits, _ = wm.read_edits(act.companion, got["map"])
    assert len(edits["edits"]) == len(v["plan"]["goods"]) and {e["op"] for e in edits["edits"]} == {"place"}, "a chest is moved as any other thing"
    walked = act("check", map=got["map"], house=one["house"], masks=False)
    assert walked["problems"] == [] and walked["bodies"][0]["percent"] == 100


def test_the_largest_maze_becomes_a_map(act):
    v = act("make", kind="dungeon", layout="maze", seed=1, rules={"size": 140, "rooms": 24, "loops": 100})
    assert max(len(a["polygon"]) for a in v["plan"]["areas"]) > wm.MAX_POINTS, "a maze is one room with more corners than any line drawn by hand"
    got = act("make_apply", variant=v, title="Лабиринт")
    (one,) = act("houses", map=got["map"])["houses"]
    assert one["areas"] == len(v["plan"]["areas"])


def test_a_made_land_is_walked_by_its_heights(act):
    v = act("make", kind="terrain", layout="canyon", seed=5, rules={**WILD, "relief": 40})
    got = act("make_apply", variant=v, title="Каньон у брода")
    data = wm.view_data(act.companion, got["map"])
    ground = next(s for s in data["shapes"] if s["id"] == "made:ground")
    assert max(ground["ty"]) - min(ground["ty"]) > 20 and {p["id"] for p in data["points"]} == {q["id"] for q in v["plan"]["places"]} - {"hut"}
    walked = act("check", map=got["map"], masks=False)
    assert walked["problems"] == [] and walked["bodies"][0]["route"]["length"] > 50
    (hut,) = act("houses", map=got["map"])["houses"]
    plan = wp.full(None, act.companion, got["map"], hut["house"])
    floor, (x, z) = min(v_["y"] for v_ in plan["levels"]), check.front_door(plan)
    around = wm.GroundIndex(wm.read_dump(act.companion / "world" / got["map"] / wm.DUMP), wm.build(act.companion, got["map"])).at(x, z)
    assert -0.05 <= floor - around < 1.5, "the hut stands on its slope"
    assert act("check", map=got["map"], house=hut["house"], masks=False)["problems"] == []


def test_only_a_made_map_goes_away_and_it_can_be_found(act):
    v = act("make", kind="settlement", layout="line", seed=1, rules={**RULES, "size": 60, "houses": 0})
    got = act("make_apply", variant=v, title="Лишний")
    where = act("make_drop", map=got["map"])["where"]
    assert wm.list_maps(act.companion) == [] and (act.companion / where / make.MADE).is_file()
    (act.companion / "world" / "Real").mkdir()
    for name, said in (("Real", "только карту"), ("../x", "карт")):
        with pytest.raises((ValueError, wm.WorldError), match=said):
            act("make_drop", map=name)


def test_the_liked_cards_are_there_next_time_and_two_windows_do_not_lose_them(act):
    v = act("make", kind="settlement", layout="line", seed=2 ** 31, rules={**RULES, "size": 60, "houses": 0})
    card = {**v, "n": 6, "id": "settlement-6", "pinned": True, "locks": {"roads": True}}
    sha = act("make_keep", cards=[card], base="")["sha256"]
    assert act("make_kept") == {"cards": [card], "sha256": sha}
    with pytest.raises(jobs.Conflict):
        act("make_keep", cards=[], base="")
    assert act("make_keep", cards=[], base=sha)["kept"] == 0
    with pytest.raises(ValueError, match="kind и plan"):
        act("make_keep", cards=[{"kind": "settlement"}], base="")


def test_an_agent_makes_a_map_by_rules_and_number(act):
    view = tool.AGENT_ACTIONS["make"].view
    seen = view(act("make", kind="settlement", layout="ring", seed=4, rules={**RULES, "size": 80}), {})
    assert "plan" not in seen and seen["lost"] == [] and "make_apply" in seen["next"]
    got = act("make_apply", kind="settlement", layout="ring", seed=4, rules={**RULES, "size": 80}, title="От агента", author="codex")
    doc = json.loads((act.companion / "world" / got["map"] / make.MADE).read_text(encoding="utf-8"))
    assert doc["made_by"] == "agent:codex" and doc["variant"]["seed"] == 4


# ---- the ground it stands on ----

def test_an_agent_makes_a_drawing_of_pictures_and_a_place_by_it(act, tmp_path, monkeypatch):
    product = tmp_path / "game"
    product.mkdir()
    monkeypatch.setattr(tool, "project_folders", lambda state, project: (product, act.companion))
    painted({"land": "#b9c98a", "woods": "#3c6b35", "water": "#4a86b8", "road": "#d9c9a0", "homes": "#a8452f"}).save(product / "map.png")
    made_ = act("sketch_of", title="Долина", picture="map.png", size=240)
    assert [s["title"] for s in act("sketches")["sketches"]] == ["Долина"] and {c["means"] for c in made_["colours"]} >= {"water", "woods", "homes", "road"}
    seen = tool.AGENT_ACTIONS["sketch"].view(act("sketch", id=made_["id"]), {})
    assert seen["water"] > 0.05 and len(seen["roads"]) == 1 and seen["heights"]["drawn"] == 0
    assert act("make", kind="drawn", layout="calm", seed=2, drawing=made_["id"])["lost"] == []
    with pytest.raises(ValueError, match="в проекте нет"):
        act("sketch_of", picture="lost.png")
    (tmp_path / "secret.png").write_bytes((product / "map.png").read_bytes())
    with pytest.raises(ValueError):
        act("sketch_of", picture="../secret.png")


def test_a_drawing_is_written_over_only_by_who_has_seen_it(act):
    first, second = (act("sketch_save", sketch=drawing(title=t), base="") for t in ("Первый", "Второй"))
    assert first["id"] != second["id"]
    assert act("sketch_save", id=first["id"], sketch=drawing(title="Первый", size=300), base=first["sha256"])["sha256"] == act("sketch", id=first["id"])["sha256"] != first["sha256"]
    with pytest.raises(jobs.Conflict):
        act("sketch_save", id=first["id"], sketch=drawing(), base=first["sha256"])
    assert act("sketch", id=first["id"])["sketch"]["size"] == 300


@pytest.mark.parametrize("dry", [0, 1])
def test_a_drawing_with_nowhere_to_walk_is_refused_in_words(dry):
    sea = ["1" * sketch.SIDE] * (sketch.SIDE - dry) + ["0" * sketch.SIDE] * dry
    with pytest.raises(ValueError, match="негде ходить"):
        make.make(None, "drawn", {}, "calm", 1, drawing={**sketch.blank("Море", 240), "water": sea})


def test_a_line_is_cut_by_a_square():
    square = ld.box(-5, -5, 5, 5)
    assert ld.outside([[-10, 0], [10, 0]], square) == [([[-10, 0], [-5, 0]], False, True), ([[5, 0], [10, 0]], True, False)]
    assert ld.outside([[-10, 0], [0, 0]], square) == [([[-10, 0], [-5, 0]], False, True)]
    assert ld.outside([[-10, 9], [10, 9]], square) == [([[-10, 9], [10, 9]], False, False)] and ld.outside([[-1, 0], [1, 0]], square) == []


def test_a_polygon_is_cut_into_triangles_that_cover_it():
    star = [[math.cos(a) * r, math.sin(a) * r] for a, r in ((math.tau * k / 10, 2 if k % 2 else 5) for k in range(10))]
    parts = ld.ears(star)
    assert len(parts) == 8 and abs(sum(abs(ld.area_of([star[i] for i in t])) for t in parts) - abs(ld.area_of(star))) < 1e-9


def test_kinds_of_settings_and_layers_are_known():
    assert things.kind_of("Streetlight_01", things.load()) == "street_lamp" and things.kind_of("Table Lamp", things.load()) == "lamp"
    assert wm.classify({"name": "Shore__Beach"}, wm.load_rules()) == "sand"
