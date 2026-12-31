"""Places made by rules (V-146, К2): the same number gives the same place, what is locked stays while the rest is made anew three times over, one gets
to every house, and what the person has chosen becomes a map that every part of «План мира» opens."""
from __future__ import annotations

import json
import math
import re

import pytest

from buildbible.extensions.workbench import world as tool
from buildbible.extensions.world_plan import make, things
from buildbible.extensions.world_plan.make import land as ld, settle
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


# ---- words and refusals ----

def test_a_description_becomes_rules():
    got = make.words(None, "settlement", "Уютная деревушка, 12 домов с двориками, мощёная площадь")
    assert got["rules"] == {"setting": "village", "needs": ["plaza", "fence"], "houses": 12} and "деревня" in got["told"]
    assert make.words(None, "settlement", "большой плотный город у моря")["rules"] == {"setting": "town", "needs": ["water"], "size": 260, "density": 90}
    assert make.words(None, "settlement", "фыва олдж") == {"rules": {}, "told": []}


@pytest.mark.parametrize("change, said", [({"kind": "castle"}, "Вида места"), ({"layout": "zigzag"}, "Планировки"), ({"seed": "7"}, "seed"), ({"seed": -1}, "seed"), ({"rules": {"needs": ["volcano"]}}, "needs"), ({"rules": {"setting": "moon"}}, "Обстановки"),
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
