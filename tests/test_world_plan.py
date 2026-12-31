"""The plan of a house (V-22): it is found among the documents of the project, where a thing stands is told by the scene, what the owner changed lies
over the measured plan in the companion, and the things of the plan are moved by the edits of the map."""
import json

import pytest

import world_project as town
from buildbible.extensions.workbench import world as tool
from buildbible.extensions.world_plan import plan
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
