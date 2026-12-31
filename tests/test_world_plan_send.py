"""From the plan to the engine (V-146, К8): what differs is told one by one, a request holds the whole wish, what is not ticked stays as it stands
there, and one can always go back. The engine is played by ``world_project.Engine``: the adapter's manners in a few lines."""
from __future__ import annotations

import json
import math
import time

import pytest

import world_project as town
from buildbible.extensions.workbench import world as tool
from buildbible.extensions.world_plan import make, plan as pl, send
from buildbible.onboarding import jobs, world_map as wm

BENCH, SOFA = "Assets/Bench.prefab", "Assets/Props/Sofa.fbx"


@pytest.fixture
def place(tmp_path):
    product, companion = tmp_path / "game", tmp_path / "comp"
    for rel, data in town.files().items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    town.put_map(companion)
    return product, companion


@pytest.fixture
def shop(place, monkeypatch):
    """The same through the door of the page: its actions."""
    monkeypatch.setattr(tool, "project_folders", lambda payload, state_dir: place)
    return lambda name, map_id=town.MAP, **more: tool.action(name, {"map": map_id, **more}, place[0].parent / "state")


BENCH_NEW = {"id": "e-bench", "op": "place", "prefab": BENCH, "x": 4.0, "z": 2.0, "yaw": 90, "ground": True}
SOFA_NEW = {"id": "e-sofa", "op": "place", "prefab": SOFA, "x": -17.0, "z": 9.0, "yaw": 0, "ground": True, "size": [2, 0.8, 0.9], "centre": True}
TABLE = {"id": "e-table", "op": "move", "target": "obj-table", "x": -12.5, "z": 8.0, "yaw": 0, "ground": True}
CUP = {"id": "e-cup", "op": "remove", "target": "obj-cup"}
ALL = [BENCH_NEW, SOFA_NEW, TABLE, CUP]


def save(place, edits, name=town.MAP):
    pl.houses(*place, name)              # the things of the house are known once its plan has been read
    wm.save_edits(place[1], name, {"edits": edits}, wm.read_edits(place[1], name)[1], "owner")


def told(place, name=town.MAP):
    return send.state(*place, name)


def ask(place, ids, name=town.MAP, **more):
    return send.send(*place, name, ids, told(place, name)["seen"], "owner", **more)


def engine(place, name=town.MAP):
    return town.Engine(place[1] / "world" / name)


def request(place, name=town.MAP):
    return json.loads((place[1] / "world" / name / "send" / "request.json").read_text(encoding="utf-8"))


def answer(place, name=town.MAP, **more):
    """The engine does what it was asked, and what it was asked is looked at."""
    engine(place, name).take(**more)
    return request(place, name)


def ids(state):
    return {r["id"]: (r["group"], r["state"]) for r in state["rows"]}


# ---- what is not in the engine yet ----------------------------------------------------------------------------------

def test_every_change_is_told_with_its_name_its_place_and_what_will_happen(place):
    save(place, ALL)
    got = told(place)
    assert ids(got) == {"e-bench": ("added", "new"), "e-sofa": ("added", "new"), "e-table": ("moved", "new"), "e-cup": ("removed", "new")}
    rows = {r["id"]: r for r in got["rows"]}
    assert (rows["e-table"]["title"], rows["e-table"]["note"], rows["e-table"]["house"], rows["e-table"]["place"]) == ("Стол", "сдвинется на 1 м", town.HOUSE, "Кухня")
    assert (rows["e-sofa"]["title"], rows["e-sofa"]["place"], rows["e-sofa"]["level"]) == ("Диван", "Прихожая", "G") and rows["e-bench"]["house"] == ""
    assert rows["e-cup"]["title"] == "Чашка" and got["standing"] == 0 and not got["waiting"] and got["report"] is None and not got["back"]


def test_the_page_may_ask_about_what_is_not_saved_yet(shop, place):
    assert shop("send_state")["rows"] == []
    assert [r["id"] for r in shop("send_state", edits=[BENCH_NEW])["rows"]] == ["e-bench"] and wm.read_edits(place[1], town.MAP)[0].get("edits", []) == []


def test_what_is_sent_waits_for_the_engine_and_its_answer_empties_the_list(place):
    save(place, ALL)
    ask(place, [e["id"] for e in ALL])
    got = told(place)
    assert got["waiting"] and len(got["rows"]) == 4, "until the engine has answered nothing of it is there"
    asked = answer(place)
    assert [(e["id"], e["op"]) for e in asked["edits"]] == [(e["id"], e["op"]) for e in ALL] and asked["map"] == town.MAP and not asked["made"]
    got = told(place)
    assert got["rows"] == [] and got["standing"] == 4 and not got["waiting"] and got["back"]
    assert (got["report"]["good"], got["report"]["bad"], got["report"]["mine"]) == (4, 0, True) and {r["title"] for r in got["report"]["results"]} == {"Bench", "Диван", "Стол", "Чашка"}


def test_what_is_not_ticked_stays_in_the_engine_as_it_was(place):
    save(place, [BENCH_NEW, TABLE])
    ask(place, ["e-bench"])
    answer(place)
    assert ids(told(place)) == {"e-table": ("moved", "new")}
    further = {**BENCH_NEW, "x": 7.0}
    save(place, [further, TABLE])
    got = told(place)
    assert ids(got) == {"e-bench": ("moved", "changed"), "e-table": ("moved", "new")} and next(r for r in got["rows"] if r["id"] == "e-bench")["note"] == "сдвинется на 3 м"
    ask(place, ["e-table"])
    sent = {e["id"]: e for e in request(place)["edits"]}
    assert set(sent) == {"e-bench", "e-table"} and sent["e-bench"]["x"] == 4.0, "the bench was not ticked: in the engine it stands where it stood"
    assert engine(place).take() == {"e-table": "applied"}, "and it is not touched there"
    assert ids(told(place)) == {"e-bench": ("moved", "changed")}


def test_what_the_plan_has_no_more_goes_away_only_when_it_is_ticked(place):
    save(place, ALL)
    ask(place, [e["id"] for e in ALL])
    answer(place)
    save(place, [])
    got = told(place)
    assert ids(got) == {"e-bench": ("removed", "back"), "e-sofa": ("removed", "back"), "e-table": ("moved", "back"), "e-cup": ("added", "back")}
    assert {r["id"]: r["note"] for r in got["rows"]}["e-table"] == "вернётся на прежнее место"
    ask(place, ["e-table", "e-cup"])
    assert {e["id"] for e in request(place)["edits"]} == {"e-bench", "e-sofa"} and engine(place).take() == {"e-table": "returned", "e-cup": "returned"}
    assert set(ids(told(place))) == {"e-bench", "e-sofa"}


def test_what_has_not_come_to_its_place_is_named_and_stays_in_the_list(place):
    save(place, [BENCH_NEW, SOFA_NEW])
    ask(place, ["e-bench", "e-sofa"])
    answer(place, wrong=["e-sofa"])
    got = told(place)
    assert ids(got) == {"e-sofa": ("added", "new")} and got["report"]["bad"] == 1
    assert next(r for r in got["report"]["results"] if not r["ok"]) == {"id": "e-sofa", "title": "Диван", "ok": False, "message": "нет такой модели"}


def test_a_changed_thing_that_failed_is_still_counted_where_it_stood(place):
    save(place, [BENCH_NEW])
    ask(place, ["e-bench"])
    answer(place)
    save(place, [{**BENCH_NEW, "x": 7.0}])
    ask(place, ["e-bench"])
    answer(place, wrong=["e-bench"])
    assert ids(told(place)) == {"e-bench": ("moved", "changed")} and send.game(place[1], town.MAP).edits[0]["x"] == 4.0
    ask(place, ["e-bench"])
    assert engine(place).take() == {"e-bench": "applied"} and told(place)["rows"] == []


# ---- the way back ---------------------------------------------------------------------------------------------------

def test_back_asks_for_what_was_there_before_and_the_plan_stays(place):
    save(place, [BENCH_NEW])
    ask(place, ["e-bench"])
    answer(place)
    save(place, ALL)
    ask(place, ["e-sofa", "e-table", "e-cup"])
    answer(place)
    assert told(place)["rows"] == []
    send.back(*place, town.MAP, "owner")
    assert [e["id"] for e in answer(place)["edits"]] == ["e-bench"]
    assert set(ids(told(place))) == {"e-sofa", "e-table", "e-cup"} and len(wm.read_edits(place[1], town.MAP)[0]["edits"]) == 4
    send.back(*place, town.MAP, "owner")
    assert {e["id"] for e in answer(place)["edits"]} == {e["id"] for e in ALL}, "the way back has its own way back"


def test_there_is_nothing_to_go_back_to_before_the_first_sending(place):
    with pytest.raises(ValueError, match="ничего не отправляли"):
        send.back(*place, town.MAP, "owner")


def test_a_request_nobody_has_taken_is_withdrawn(place):
    save(place, [BENCH_NEW])
    ask(place, ["e-bench"])
    answer(place)
    save(place, [BENCH_NEW, TABLE])
    ask(place, ["e-table"])
    asked = request(place)["id"]
    send.cancel(place[1], town.MAP)
    got = told(place)
    assert not got["waiting"] and ids(got) == {"e-table": ("moved", "new")} and got["standing"] == 1
    assert [e["id"] for e in request(place)["edits"]] == ["e-bench"], "an engine that opens later finds what it already has"
    with pytest.raises(FileExistsError):
        engine(place).claim(asked)                      # an engine that has read the request a moment ago does not begin
    with pytest.raises(ValueError, match="уже ответил"):
        send.cancel(place[1], town.MAP)
    assert got["back"], "what was sent before that may still be taken back"
    send.back(*place, town.MAP, "owner")
    assert engine(place).take() == {"e-bench": "returned"}


def test_what_the_engine_is_doing_is_not_withdrawn_and_not_sent_over(place):
    save(place, [BENCH_NEW, TABLE])
    ask(place, ["e-bench"])
    asked = request(place)
    engine(place).claim(asked["id"])
    assert told(place)["taken"] == "engine"
    for act in (lambda: send.cancel(place[1], town.MAP), lambda: ask(place, ["e-table"])):
        with pytest.raises(wm.EditsConflict, match="прямо сейчас"):
            act()
    assert request(place) == asked
    (place[1] / "world" / "engine.json").write_text(json.dumps({"format": "buildbible.world-engine", "at": time.time() + 30, "adapter": send.ADAPTER, "project": str(place[0])}), encoding="utf-8")
    assert told(place)["taken"] == "lost", "the engine tells of itself again and has not answered: it was closed over it"
    ask(place, ["e-table"])
    assert engine(place).take() == {"e-table": "applied"}


def test_a_second_request_before_the_answer_starts_from_what_really_stands(place):
    save(place, [BENCH_NEW, TABLE, CUP])
    ask(place, ["e-cup"])
    answer(place)
    ask(place, ["e-bench"])
    ask(place, ["e-table"])
    assert engine(place).take() == {"e-table": "applied"} and ids(told(place)) == {"e-bench": ("added", "new")}
    assert len(list((place[1] / "world" / town.MAP / "send").glob("*.taken"))) == 1, "marks of old requests do not pile up"
    send.back(*place, town.MAP, "owner")
    assert engine(place).take() == {"e-table": "returned"}, "to what stood before the last sending, not before the one that was withdrawn"


# ---- the scene has the last word --------------------------------------------------------------------------------------

def test_a_scene_closed_without_saving_brings_the_edits_back_to_the_list(place):
    save(place, [BENCH_NEW])
    ask(place, ["e-bench"])
    answer(place)
    assert told(place)["unsaved"]
    engine(place).save()
    assert not told(place)["unsaved"]
    save(place, [{**BENCH_NEW, "x": 7.0}, TABLE])
    ask(place, ["e-bench", "e-table"])
    answer(place)
    assert told(place)["rows"] == [] and told(place)["unsaved"]
    engine(place).close()
    got = told(place)
    assert ids(got) == {"e-bench": ("moved", "changed"), "e-table": ("moved", "new")} and got["game"]["edits"][0]["x"] == 4.0, "the bench is where it was saved, by the name alone one would not know"
    ask(place, ["e-bench", "e-table"])
    assert engine(place).take() == {"e-bench": "applied", "e-table": "applied"}


def test_what_was_moved_by_hand_in_the_engine_is_told_of_and_left_alone(place):
    save(place, [BENCH_NEW, TABLE])
    ask(place, ["e-bench", "e-table"])
    answer(place)
    engine(place).tell(engine(place).stands, hands=["e-table"])
    save(place, [BENCH_NEW, TABLE, CUP])
    got = told(place)
    assert ids(got) == {"e-table": ("moved", "hand"), "e-cup": ("removed", "new")} and "руками" in next(r for r in got["rows"] if r["id"] == "e-table")["note"]
    ask(place, ["e-cup"])
    assert engine(place).take() == {"e-cup": "applied"}
    engine(place).tell(engine(place).stands, hands=["e-table"])
    ask(place, ["e-table"])
    assert engine(place).take() == {"e-table": "applied"}, "ticked, it goes back to its place on the plan"
    assert told(place)["rows"] == []


def test_everything_is_sent_anew_when_one_asks_for_it(shop, place):
    with pytest.raises(ValueError, match="Отправлять нечего"):
        shop("send", ids=[], again=True, seen=None)
    save(place, [BENCH_NEW, TABLE])
    ask(place, ["e-bench", "e-table"])
    answer(place)
    shop("send", ids=[], again=True, seen=told(place)["seen"])
    assert engine(place).take() == {"e-bench": "applied", "e-table": "applied"} and told(place)["rows"] == []


def test_what_was_put_there_before_anything_was_remembered_is_not_thrown_away(place):
    """An older adapter has put a bench by the same plan: nobody knows how it stands, and it goes only when it is ticked."""
    save(place, [BENCH_NEW, TABLE])
    engine(place).tell({"e-bench": "", "e-lost": ""}, unsaved=False)
    got = told(place)
    assert ids(got) == {"e-bench": ("moved", "changed"), "e-table": ("moved", "new"), "e-lost": ("removed", "back")}
    assert "прежняя" in next(r for r in got["rows"] if r["id"] == "e-bench")["note"]
    ask(place, ["e-table"])
    assert engine(place).take() == {"e-table": "applied"} and set(engine(place).stands) == {"e-bench", "e-lost", "e-table"}
    ask(place, ["e-bench", "e-lost"])
    assert engine(place).take() == {"e-bench": "applied", "e-lost": "returned"} and told(place)["rows"] == []


def test_a_thing_is_as_high_over_the_ground_as_it_was(place):
    """Its own origin may be in its middle, and a lamp hangs on its wall."""
    dump = town.scene()
    spots = wm.GroundIndex(dump, wm.build(place[1], town.MAP))
    x, z = next((x, z) for x in range(-20, 20, 2) for z in range(-20, 20, 2) if spots.at(x, z) is not None)
    dump["instances"].append({"id": "x-lamp", "name": "Lamp", "path": "Lamp", "prefab": BENCH, "pos": [x, spots.at(x, z) + 2.5, z], "yaw": 0, "bounds": [x - 0.1, 2.4, z - 0.1, x + 0.1, 2.9, z + 0.1]})
    town.put_map(place[1], dump)
    save(place, [{"id": "e-lamp", "op": "move", "target": "x-lamp", "x": x + 0.5, "z": z, "yaw": 90, "ground": True}])
    ask(place, ["e-lamp"])
    assert request(place)["edits"][0]["over"] == pytest.approx(2.5, abs=0.002)


def test_what_has_gone_from_the_scene_is_still_called_by_its_name(place):
    save(place, [CUP])
    ask(place, ["e-cup"])
    answer(place)
    dump = town.scene()
    for part in ("objects", "instances"):
        dump[part] = [o for o in dump[part] if o["id"] != "obj-cup"]
    town.put_map(place[1], dump)
    (place[0] / "House" / "items.json").unlink(missing_ok=True)
    save(place, [])
    row, = told(place)["rows"]
    assert row["title"] == "Чашка" and row["note"] == "вернётся в сцену"
    ask(place, ["e-cup"])
    answer(place)
    assert [r["title"] for r in told(place)["report"]["results"]] == ["Чашка"]


# ---- refusals --------------------------------------------------------------------------------------------------------

def test_a_list_that_has_changed_since_it_was_shown_is_not_sent(shop, place):
    save(place, [BENCH_NEW])
    seen = told(place)["seen"]
    save(place, [BENCH_NEW, TABLE])
    with pytest.raises(jobs.Conflict, match="посмотри его ещё раз"):
        shop("send", ids=["e-bench"], seen=seen)
    with pytest.raises(jobs.Conflict, match="посмотри его ещё раз"):
        shop("send", ids=["e-other"], seen=told(place)["seen"])
    for wrong in ([], None, "e-bench", [1]):
        with pytest.raises(ValueError, match="хотя бы одну"):
            shop("send", ids=wrong, seen=None)
    assert not (place[1] / "world" / town.MAP / "send").exists()


def test_what_was_seen_before_saving_is_what_is_sent_after_it(shop, place):
    """The page saves on the way: the list it has shown is still that list."""
    road = {"id": "e-road", "op": "road", "points": [-5, -20, 5, -20], "width": 3, "kind": "path"}
    seen = shop("send_state", edits=[BENCH_NEW, TABLE, road])["seen"]
    save(place, [BENCH_NEW, TABLE, road])
    assert shop("send_state")["seen"] == seen and shop("send", ids=["e-bench"], seen=seen)["edits"] == 1


def test_the_project_stays_clean(place):
    product = place[0]
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}
    save(place, ALL)
    told(place), ask(place, ["e-bench"])
    assert {p: p.read_bytes() for p in product.rglob("*") if p.is_file()} == before


# ---- the open engine -------------------------------------------------------------------------------------------------

def test_only_the_engine_of_this_project_is_told_of(place):
    product, companion = place
    assert told(place)["engine"] == {} and json.loads((companion / "world" / "studio.json").read_text(encoding="utf-8"))["product"] == product.resolve().as_posix()

    def pulse(project, age=0.0, adapter=send.ADAPTER):
        (companion / "world" / "engine.json").write_text(json.dumps({"format": "buildbible.world-engine", "at": time.time() - age, "adapter": adapter, "project": str(project), "unity": "6000.1", "scene": town.MAP, "map": town.MAP, "why": ""}), encoding="utf-8")
        return send.look(product, companion, town.MAP)["engine"]

    (product / "Unity").mkdir()
    assert pulse(product / "Unity")["open"] and not pulse(product / "Unity", age=120)["open"] and pulse(product, adapter=1)["old"]
    assert pulse(product.parent / "other") == {}, "the engine of another project works for itself"
    (companion / "world" / "engine.json").write_text("{", encoding="utf-8")
    assert send.engine(product, companion) == {}


def test_an_agent_looks_and_the_person_sends(shop, place):
    save(place, [TABLE])
    assert [k for k in tool.AGENT_ACTIONS if k.startswith("send")] == ["send_state"]
    seen = tool.AGENT_ACTIONS["send_state"].view(shop("send_state"), {})
    assert seen["rows"] == [{"id": "e-table", "group": "moved", "title": "Стол", "note": "сдвинется на 1 м", "place": "Кухня", "house": town.HOUSE, "level": "G"}] and len(json.dumps(seen, ensure_ascii=False)) < 1500


def test_the_edits_of_a_map_are_saved_from_the_phone_too():
    """The plan opened from outside could be changed and not saved: its own address was not let through."""
    from buildbible.server.public_policy import owner_route, pc_owner_route
    for method, path in (("PUT", "/api/connected/p1/world/Town_1/edits"), ("POST", "/api/connected/p1/world/Town_1/rebuild")):
        assert pc_owner_route(method, path) and not owner_route(method, path), "only where the project is"
    assert not pc_owner_route("PUT", "/api/connected/p1/world/Town_1/source") and not pc_owner_route("PUT", "/api/connected/p1/world/../edits") and not pc_owner_route("DELETE", "/api/connected/p1/world/Town_1/edits")


def test_a_failure_of_the_engine_is_told_and_nothing_is_taken_for_done(place):
    save(place, [BENCH_NEW])
    ask(place, ["e-bench"])
    answer(place, wrong=["e-bench"], error="сцена не сохранилась", results=[])
    got = told(place)
    assert ids(got) == {"e-bench": ("added", "new")} and not got["waiting"] and got["report"]["error"] == "сцена не сохранилась"


def test_the_adapter_is_given_as_a_file(shop):
    got = shop("send_adapter")
    assert got["name"] == "BuildBibleWorld.cs" and f"Version = {send.ADAPTER}" in got["text"]


# ---- what the plan builds itself ---------------------------------------------------------------------------------------

@pytest.fixture
def made(place):
    """A made place with houses that have rooms."""
    variant = make.make(place[1], "settlement", {"size": 90, "density": 40, "houses": 2, "needs": [], "setting": "suburb"}, "line", 5)
    return make.apply(place[1], variant, "Хутор", "owner")["map"]


def test_a_made_map_goes_as_the_ground_the_houses_and_the_things(place, made):
    got = told(place, made)
    whole = next(r for r in got["rows"] if r["id"] == "map")
    homes = [r for r in got["rows"] if r["id"].startswith("in:")]
    assert got["made"] and whole["title"] == "Карта «Хутор» целиком" and homes and all("стены" in r["title"] for r in homes)
    ask(place, [r["id"] for r in got["rows"]], made)
    asked = answer(place, made, saved=True)
    ops = {e["op"] for e in asked["edits"]}
    assert asked["made"] and ops <= {"mesh", "place"} and all(e["ground"] is False and wm.EDIT_ID.match(e["id"]) for e in asked["edits"])
    assert len({e["id"] for e in asked["edits"]}) == len(asked["edits"])
    names = {e["name"] for e in asked["edits"]}
    assert any("Стены" in n for n in names) and any(e.get("tris") for e in asked["edits"]) and any(e.get("boxes") for e in asked["edits"])
    end = told(place, made)
    assert end["rows"] == [] and {r["id"] for r in end["report"]["results"]} == {"map", *(r["id"] for r in homes)}, "a map is told of as one, not by each tree"


def test_flat_ground_looks_up_and_roofs_look_out(place, made):
    """The engine draws a side seen clockwise: the normal is (b - a) x (c - a)."""
    ask(place, ["map"], made)

    def normals(tris):
        for k in range(0, len(tris), 9):
            a, b, c = tris[k:k + 3], tris[k + 3:k + 6], tris[k + 6:k + 9]
            u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
            yield (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]), [(a[i] + b[i] + c[i]) / 3 for i in range(3)]

    rows = [e for e in request(place, made)["edits"] if e.get("tris")]
    ground, roofs = [e for e in rows if max(e["tris"][1::3]) - min(e["tris"][1::3]) < 0.5], [e for e in rows if max(e["tris"][1::3]) - min(e["tris"][1::3]) > 0.5]
    assert ground and all(n[1] >= -1e-6 for e in ground for n, _ in normals(e["tris"]))
    for e in roofs:
        middle = [(max(e["tris"][k::3]) + min(e["tris"][k::3])) / 2 for k in range(3)]
        low = [middle[0], min(e["tris"][1::3]) + 0.3 * (max(e["tris"][1::3]) - min(e["tris"][1::3])), middle[2]]
        assert all(sum(i * (p - q) for i, p, q in zip(n, at, low)) > 0 for n, at in normals(e["tris"])), e["id"]


def test_edits_of_a_made_map_are_done_to_what_is_built(place, made):
    dump = wm.read_dump(place[1] / "world" / made / wm.DUMP)
    trees = [o for o in dump["objects"] if (o.get("make") or {}).get("what") == "tree"][:2]
    assert len(trees) == 2
    move, gone = {"id": "e-1", "op": "move", "target": trees[0]["id"], "x": 1.5, "z": 2.5, "yaw": 30, "ground": True}, {"id": "e-2", "op": "remove", "target": trees[1]["id"]}
    new = {"id": "e-3", "op": "place", "stub": [1, 1, 1], "name": "Ящик", "x": 3, "z": 3, "yaw": 0, "ground": True}
    wm.save_edits(place[1], made, {"edits": [move, gone, new]}, wm.read_edits(place[1], made)[1], "owner")
    with pytest.raises(ValueError, match="саму карту"):
        ask(place, ["e-1"], made)
    ask(place, ["map", "e-1", "e-3"], made)
    sent = {e["id"]: e for e in answer(place, made)["edits"]}
    name = lambda t: t["id"].replace("made:", "made.")
    assert (sent[name(trees[0])]["x"], sent[name(trees[0])]["z"], sent[name(trees[0])]["yaw"]) == (1.5, 2.5, 30) and name(trees[1]) in sent and "e-1" not in sent
    assert sent["e-3"]["ground"] is False and isinstance(sent["e-3"]["y"], (int, float)), "the height is counted here: a made map is not looked for in the scene"
    left = ids(told(place, made))
    assert left.pop("e-2") == ("removed", "new") and all(k.startswith("in:") for k in left)
    ask(place, ["e-2"], made)
    assert engine(place, made).take() == {name(trees[1]): "returned"}, "one tree goes, the others are not built again"
    assert "e-2" not in ids(told(place, made))
    wm.save_edits(place[1], made, {"edits": [new]}, wm.read_edits(place[1], made)[1], "owner")
    ask(place, ["e-1", "e-2"], made)
    sent = {e["id"]: e for e in answer(place, made)["edits"]}
    assert name(trees[1]) in sent and sent[name(trees[0])]["x"] == pytest.approx(trees[0]["pos"][0], abs=0.01), "what was taken back stands as the map was made"


def test_a_house_is_a_box_until_its_walls_go(place, made):
    home = next(r["house"] for r in told(place, made)["rows"] if r["id"].startswith("in:"))
    ask(place, ["map"], made)
    box = [e for e in answer(place, made)["edits"] if e.get("of") == home]
    assert box and all(e["boxes"] for e in box), "without its walls it would be a roof in the air"
    assert f"in:{home}" in ids(told(place, made)) and "map" not in ids(told(place, made))
    ask(place, [f"in:{home}"], made)
    done = engine(place, made).take()
    assert {k: v for k, v in done.items() if v == "returned"} == {e["id"]: "returned" for e in box} and all(k.startswith(f"in.{home}.") for k, v in done.items() if v == "applied")


def test_a_road_of_a_made_map_brings_its_colour(place, made):
    """There is no thing in the engine to take the material of: a surface without one is pink there."""
    wm.save_edits(place[1], made, {"edits": [{"id": "e-way", "op": "road", "points": [0, 0, 6, 0], "width": 2, "kind": "road"}, {"id": "e-deck", "op": "platform", "points": [0, 5, 4, 5, 4, 9, 0, 9], "top": 0.4}]}, "", "owner")
    ask(place, ["map", "e-way", "e-deck"], made)
    sent = {e["id"]: e for e in request(place, made)["edits"]}
    assert all(sent[k]["colour"].startswith("#") and "material_from" not in sent[k] for k in ("e-way", "e-deck"))


def test_a_scene_that_was_thrown_away_is_told_of(place, made):
    ask(place, [r["id"] for r in told(place, made)["rows"]], made)
    answer(place, made, saved=True)
    assert told(place, made)["rows"] == []
    engine(place, made).tell({}, unsaved=False)
    assert ids(told(place, made))["map"] == ("added", "new")


def test_a_house_drawn_here_goes_as_walls_and_floors(tmp_path):
    place = tmp_path / "game", tmp_path / "comp"
    place[0].mkdir()
    town.put_map(place[1], town.district())
    changes = {"levels": {"G": {"name": "Первый этаж", "y": 0, "height": 2.7, "walls": True}}, "areas": {"A1": {"level": "G", "name": "Мастерская", "polygon": town.rect(-19.8, 5.2, -10.2, 12.8), "y": 0}},
               "links": {"L1": {"level": "G", "kind": "door", "between": ["A1", ""], "axis": "z", "at": 5.1, "along": -16.2, "width": 0.9, "height": 2.1}}}
    pl.save(*place, town.MAP, town.HOUSE, changes, "", "owner", "Мастерская")
    got = told(place)
    row, = got["rows"]
    assert row["id"] == f"in:{town.HOUSE}" and row["group"] == "added"
    ask(place, [row["id"]])
    walls = next(e for e in answer(place)["edits"] if e["name"].endswith("Стены"))
    boxes = [walls["boxes"][k:k + 7] for k in range(0, len(walls["boxes"]), 7)]
    xs = [walls["x"] + b[0] + s * b[3] / 2 for b in boxes if abs(math.sin(math.radians(b[6]))) < 0.01 for s in (-1, 1)]
    assert min(xs) == pytest.approx(-20, abs=0.25) and max(xs) == pytest.approx(-10, abs=0.25), "the boxes stand about the middle of their mesh, where the house is"
    assert told(place)["rows"] == []
    changes["areas"]["A1"]["polygon"] = town.rect(-19.8, 5.2, -12.2, 12.8)
    assert ids(send.state(*place, town.MAP, None, (town.HOUSE, changes))) == {f"in:{town.HOUSE}": ("moved", "changed")}, "what is drawn and not saved yet is in the list too"
    pl.save(*place, town.MAP, town.HOUSE, changes, pl.opened(*place, town.MAP, town.HOUSE)["changes_sha256"], "owner")
    assert ids(told(place)) == {f"in:{town.HOUSE}": ("moved", "changed")}


def test_walls_of_a_house_the_project_builds_itself_are_told_of_and_do_not_go(place):
    pl.save(*place, town.MAP, town.HOUSE, {"areas": {"G2": {"name": "Столовая"}}}, pl.opened(*place, town.MAP, town.HOUSE)["changes_sha256"], "owner")
    got = told(place)
    assert got["rows"] == [] and got["alone"] == [{"house": town.HOUSE, "title": "TownHouse", "changed": 1}]
