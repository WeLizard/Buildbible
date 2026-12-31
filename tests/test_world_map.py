"""«План мира»: a world dump -> layers, plots, driveways, houses, points; edits back to the engine.

A small made-up district (a street with a sidewalk, one plot with a house, a lawn, a driveway and a
footpath, a tree, a lamp inside the house) is enough to check the reading. Edits are checked against the
dump and guarded against a concurrent writer; the Studio routes and a GLB import run end to end.
"""
import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from buildbible.onboarding import world_map as wm
from buildbible.server.app import create_app
from conftest import owner_client
from world_project import box, district, put_map, slab


def test_words_and_classification_follow_the_first_known_word():
    rules = wm.load_rules()
    assert {"streets", "roadline", "road", "line"} <= set(wm.words_of("V03_STREETS__roadLine2"))
    assert wm.classify({"name": "Ограды участка", "path": "Ограды участка"}, rules) == "fence", "the first word wins"
    assert wm.classify({"name": "Mesh12", "path": "District/Trees/Mesh12"}, rules) == "tree", "then the parents"
    assert wm.classify({"name": "Mesh12", "path": "Mesh12", "material": ["Asphalt_01"]}, rules) == "road", "materials last"
    assert wm.classify({"name": "Thing", "path": "Thing"}, rules) == "prop"
    assert wm.classify({"name": "PlotA__house", "path": "PlotA__house"}, rules) == "building", "after the group first"
    assert wm.group_of({"name": "N01__lawn", "path": "X/N01__lawn"}, rules) == "N01"
    assert wm.group_of({"name": "lawn", "path": "X/Yard/lawn"}, rules) == "Yard"


def test_rocks_are_a_layer_of_their_own_and_a_stone_wall_is_a_wall():
    layer = lambda name: wm.classify({"name": name, "path": name}, wm.load_rules())
    assert {layer(n) for n in ("Скала северная", "Камень 3", "Валуны", "Утёс", "Boulder_02", "Shore__rocks")} == {"rock"}
    assert [layer(n) for n in ("StoneWall_01", "Каменный забор", "steppingstones", "RockingChair")] == ["building", "fence", "path", "prop"]
    others = {"CliffHouse_02": "building", "RockWall_01": "building", "Cliff_Road": "road", "Stones_Path": "path", "Камни дорожки": "path", "rock_fence": "fence", "RockPool_water": "water"}
    assert {n: layer(n) for n in others} == others, "what stands by a cliff or is made of stones is not a rock"
    assert wm.classify({"name": "Cube", "path": "Cube", "material": ["Rock_Ground"]}, wm.load_rules()) == "lot"


def test_the_faces_of_a_rock_are_one_thing_and_lamps_of_a_street_are_many():
    face = lambda x, z, y=0: [x, y, z, x + 1, y + 1, z + 1]
    square = [[0, 0], [12, 0], [12, 12], [0, 12]]
    thing = lambda boxes, ring=square: {"hull": ring, "bounds": [0, 0, 0, 12, 1, 12], "islands": boxes}
    whole = [face(x, z) for x in range(12) for z in range(12)]
    assert wm.one_body(thing(whole)) == "hull"
    assert wm.one_body(thing([*whole, face(3, 3, 9)])) == "hull", "one stray face does not make two things"
    assert wm.one_body(thing([b for b in whole if b[0] in (0, 11) or b[2] in (0, 11)])) == "parts", "a fence round a yard is not the yard"
    assert wm.one_body(thing([face(x, z) for x in range(0, 12, 3) for z in range(0, 12, 3)])) == ""
    assert wm.one_body(thing([])) == wm.one_body(thing([face(0, 0)])) == ""
    slab, part = [0, 0, 0, 12, .2, 12], lambda x, z, y0, y1: [x, y0, z, x + 1, y1, z + .4]
    benches = [b for x in range(1, 12, 3) for z in range(1, 12, 4) for b in (part(x, z, .2, .6), part(x, z, .6, .7))]
    assert wm.one_body(thing([slab, *benches])) == "", "benches on one slab are benches"
    cube = [[0, y, 0, 12, y, 12] for y in (0, 1)] + [[x, 0, 0, x, 1, 12] for x in (0, 12)] + [[0, 0, z, 12, 1, z] for z in (0, 12)]
    assert wm.one_body(thing(cube)) == "hull", "the top of a block covers it whole and is no slab under something"
    objects = [dict(box("Скала", 0, 0, 0, 12, 1, 12), islands=whole), dict(box("Земля", 0, 0, 0, 12, 1, 12), islands=[b for b in whole if b[0] < 4 or b[2] < 4]), dict(box("Лавки", 0, 0, 0, 12, 1, 12), islands=[face(0, 0), face(5, 5)])]
    dump = dict(district(), objects=objects, instances=[], lights=[])
    rock, land, benches = wm._view_of_dump(dump, wm.analyse(dump, wm.load_rules()))["shapes"]
    assert "islands" not in rock and rock["hull"] and land["one"] and land["islands"] and "one" not in benches and len(benches["islands"]) == 2


def test_a_thing_of_many_faces_has_one_line_round_it():
    """A rock of the shape of the letter L: the map shows its edge, not eighty squares; what is inside of a ring has an edge too."""
    face = lambda x, z: [x, 0, z, x + 1, 1, z + 1]
    corner = [face(x, z) for x in range(12) for z in range(12) if x < 4 or z < 4]
    length = lambda rows: sum(abs(a - c) + abs(b - d) for a, b, c, d in rows)
    assert len(wm.edge_of(corner)) == 6 and length(wm.edge_of(corner)) == 48
    ring = wm.edge_of([face(x, z) for x in range(5) for z in range(5) if x in (0, 4) or z in (0, 4)])
    assert len(ring) == 8 and length(ring) == 32 and wm.edge_of([[0, 0, 0, 0, 1, 5]]) == []
    dump = dict(district(), objects=[dict(box("Скала", 0, 0, 0, 12, 1, 12), islands=corner)], instances=[], lights=[])
    analysis = wm.analyse(dump, wm.load_rules())
    (rock,) = wm._view_of_dump(dump, analysis)["shapes"]
    assert len(rock["edge"]) == 6 and "islands" not in rock
    from buildbible.onboarding import world_render
    picture = world_render.render(dump, analysis).convert("RGB")
    ink = sum(picture.getpixel((x, y)) == world_render._rgb(next(l["color"] for l in analysis["layers"] if l["id"] == "rock")) for x in range(picture.width) for y in range(picture.height))
    assert 0 < ink < picture.width * picture.height / 10, "its line and no squares inside"


def test_a_fence_of_thousands_of_boards_is_read_at_once():
    boards = [[x * .1, 0, 0, x * .1 + .08, 1.5, .05] for x in range(5000)] + [[0, .5, .05, 500, .6, .1]]
    ring = [[0, 0], [500, 0], [500, .1], [0, .1]]
    began = time.perf_counter()
    assert wm.one_body({"hull": ring, "bounds": [0, 0, 0, 500, 1.5, .1], "islands": boards})
    assert time.perf_counter() - began < 1.5


def saved(folder, *edits):
    return wm.save_edits(folder, "Town", {"edits": list(edits)}, wm.read_edits(folder, "Town")[1], "owner")


def without(dump, *ids):
    return dict(dump, instances=[i for i in dump["instances"] if i["id"] not in ids], objects=[o for o in dump["objects"] if o.get("instance") not in ids])


@pytest.fixture
def bench(tmp_path):
    """A bench of the street that hangs a metre and a half over the lawn, with the mesh it is seen by; it is taken away and the scene is exported without it."""
    dump = district()
    dump["instances"][0].update(pos=[-20, 1.55, 0], bounds=[-21, 1.55, -.3, -19, 2.35, .3])
    dump["objects"].append(dict(box("Seat", -21, 1.55, -.3, -19, 2.35, .3, "District/Bench/Seat"), id="seat", instance="inst-1"))
    put_map(tmp_path, dump)
    saved(tmp_path, {"id": "remove-1", "op": "remove", "target": "inst-1"})
    put_map(tmp_path, without(dump, "inst-1"))
    return tmp_path, dump


def seen(folder):
    view = wm.view_data(folder, "Town")
    return {i["id"] for i in view["instances"]}, {s["id"] for s in view["shapes"]}


def test_a_thing_that_is_put_back_is_moved_and_taken_away_like_any_other(bench):
    folder, _dump = bench
    assert "inst-1" in seen(folder)[0] and "seat" in seen(folder)[1], "it is crossed out on the map: the map still knows how it looks"
    saved(folder)
    assert "inst-1" in seen(folder)[0] and "seat" in seen(folder)[1]
    saved(folder, {"id": "move-1", "op": "move", "target": "inst-1", "x": -18, "z": 1, "yaw": 0})
    assert wm.read_edits(folder, "Town")[0]["edits"][0]["over"] == 1.5, "and stands as high over the lawn as it hung"
    saved(folder, {"id": "remove-2", "op": "remove", "target": "inst-1"})
    assert "inst-1" in seen(folder)[0]


def test_what_is_put_back_waits_for_the_engine_however_often_the_scene_is_exported(bench):
    """The engine says what of the edits stands in the scene: as long as the removal does, the export is without the thing, and it is not lost."""
    folder, dump = bench
    stands = lambda *ids: ((folder / "world" / "Town" / "send").mkdir(exist_ok=True), (folder / "world" / "Town" / "send" / "standing.json").write_text(json.dumps({"applied": [{"id": i, "sha": "x"} for i in ids]}), encoding="utf-8"))
    stands("remove-1")
    saved(folder)
    for n in range(2):
        put_map(folder, dict(without(dump, "inst-1"), source={"kind": "test", "name": f"town {n}"}))
        assert "inst-1" in seen(folder)[0]
        saved(folder)
        assert "inst-1" in seen(folder)[0]
    stands()
    assert "inst-1" not in seen(folder)[0], "nothing of ours keeps it out of the scene: somebody has deleted it there"
    put_map(folder, dump)
    assert [i["id"] for i in wm.view_data(folder, "Town")["instances"]] == ["inst-1"], "it is there once"


def test_edits_that_were_refused_change_nothing(bench):
    folder, _dump = bench
    before = (folder / "world" / "Town" / wm.TAKEN).read_bytes()
    with pytest.raises(wm.EditsConflict):
        wm.save_edits(folder, "Town", {"edits": []}, "0" * 64, "owner")
    assert (folder / "world" / "Town" / wm.TAKEN).read_bytes() == before


def test_what_the_edits_have_made_is_known_by_the_word_of_the_engine(tmp_path):
    """The export marks what is ours. Without the marks, from an older adapter, it is what lies in our own corner of the scene under our own names."""
    put = lambda name, path, **more: dict(box(name, 0, 0, 0, 1, 1, 1, path), **more)
    dump = dict(district(), instances=[], objects=[put("a", "BuildBible World/N01/BB place-1/a", edit="place-1"), put("b", "House/BB place-2/b", edit="place-2"), put("bed", "House/BB King-size/bed"), put("cup", "BuildBible World/BB place-1/cup")],
                lights=[{"id": "l1", "name": "Bulb", "path": "BuildBible World/BB place-1/Bulb", "pos": [0, 0, 0], "edit": "place-1"}, {"id": "l2", "name": "Bulb", "path": "House/Bulb", "pos": [0, 0, 0]}])
    names = lambda doc: [o["name"] for o in wm.read_dump(put_map(tmp_path, doc) / wm.DUMP)["objects"]]
    assert names(dict(dump, tells_edits=True)) == ["bed", "cup"], "a bed that is called so and a cup a person has put on our table are of the scene"
    assert [l["id"] for l in wm.read_dump(tmp_path / "world" / "Town" / wm.DUMP)["lights"]] == ["l2"]
    assert names(dict(dump, objects=[*dump["objects"], put("mine", "BuildBible World/mine")])) == ["b", "bed", "mine"]


def test_a_map_is_called_as_the_person_says_and_stays_where_it_is(tmp_path):
    put_map(tmp_path)
    assert wm.list_maps(tmp_path)[0]["title"] == ""
    assert wm.name_map(tmp_path, "Town", "  Город   у моря ") == {"map": "Town", "title": "Город у моря"}
    assert [(m["map"], m["title"]) for m in wm.list_maps(tmp_path)] == [("Town", "Город у моря")]
    wm.name_map(tmp_path, "Town", "")
    assert wm.list_maps(tmp_path)[0]["title"] == ""
    for bad, title in (("Nowhere", "Имя"), ("../Town", "Имя"), ("Town", "я" * 81), ("Town", 7)):
        with pytest.raises(wm.WorldError):
            wm.name_map(tmp_path, bad, title)
    assert not (tmp_path / "world" / "Nowhere").exists()


def test_project_rules_override_the_catalog(tmp_path):
    (tmp_path / "world").mkdir()
    rules = wm.load_rules()
    rules_doc = {"layers": [dict(l, words=l.get("words", []) + (["moss"] if l["id"] == "green" else []))
                            for l in json.loads(wm.CATALOG.read_text(encoding="utf-8"))["layers"]]}
    (tmp_path / "world" / "layers.json").write_text(json.dumps(rules_doc), encoding="utf-8")
    assert wm.classify({"name": "Moss", "path": "Moss"}, rules) == "prop"
    assert wm.classify({"name": "Moss", "path": "Moss"}, wm.load_rules(tmp_path)) == "green"


def test_surfaces_footprints_and_islands():
    flat = slab("Road", 0, 0, 10, 6)
    assert flat["tris"] and len(flat["tris"]) == 18, "a road keeps its up-facing triangles"
    house = box("House", 0, 0, 0, 8, 6, 8)
    assert "tris" not in house and len(house["hull"]) == 4, "a house is a footprint, not a surface"
    verts = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)] + \
            [(x, y, z) for x in (20, 21) for y in (0, 1) for z in (0, 1)]
    faces = [f for k in (0, 8) for f in ((k, k + 1, k + 2), (k + 1, k + 3, k + 2), (k + 4, k + 5, k + 6),
                                         (k + 5, k + 7, k + 6), (k, k + 4, k + 1), (k + 1, k + 4, k + 5))]
    merged = wm.describe_mesh("Wires", "District/Wires", verts, faces)
    assert len(merged["islands"]) == 2, "a merged mesh across 10 m keeps its parts apart"


def test_district_reads_into_plots_driveways_houses_and_points():
    a = wm.analyse(district(), wm.load_rules())
    assert [h["group"] for h in a["houses"]] == ["N01"]
    assert a["houses"][0]["box"] == [-20, 5, -10, 13]
    lot, = a["lots"]
    assert lot["group"] == "N01" and lot["house_id"] == "house-1"
    kinds = sorted((d["kind"], round(min(d["size"]))) for d in lot["drives"])
    assert ("drive", 4) in kinds or ("drive", 3) in kinds, kinds
    assert any(k == "path" for k, _ in kinds), "a 1.5 m paving to the street is a footpath"
    drive = next(d for d in lot["drives"] if d["kind"] == "drive")
    assert -9.5 <= drive["touch"][0] <= -5 and -4.5 <= drive["touch"][1] <= -1.5, "where it meets the street"
    road, = a["roads"]
    assert road["box"] == [-40, -10, 40, -4]
    assert [w["box"] for w in a["walks"]] == [[-40, -4, 40, -2]]
    tree, = a["points"]["tree"]
    assert (tree["x"], tree["z"]) == (10, 10) and not tree.get("inside")
    inside = [p for p in a["points"]["light"] if p.get("inside")]
    outside = [p for p in a["points"]["light"] if not p.get("inside")]
    assert [p["inside"] for p in inside] == ["house-1"], "a room lamp is listed as inside the house"
    assert [(p["x"], p["z"]) for p in outside] == [(30, -3)], "a light of the dump without a mesh is a point too"


def test_edits_are_checked_against_the_dump():
    dump = district()
    good = {"edits": [
        {"id": "place-1", "op": "place", "prefab": "Assets/Bench.prefab", "x": 1, "z": 2, "yaw": 90},
        {"id": "move-1", "op": "move", "target": "inst-1", "x": 3, "z": 4, "ground": False, "y": 0.5},
        {"id": "road-1", "op": "road", "points": [0, 0, 10, 0, 10, 10], "width": 4},
        {"id": "platform-1", "op": "platform", "points": [0, 0, 4, 0, 4, 4], "top": 0.6},
        {"id": "ramp-1", "op": "ramp", "points": [0, 0, 0, 5], "y_from": 0, "y_to": 0.6, "note": "к крыльцу"},
    ]}
    clean = wm.check_edits(good, dump)
    assert [e["op"] for e in clean["edits"]] == ["place", "move", "road", "platform", "ramp"]
    assert clean["edits"][0]["ground"] is True and clean["edits"][1]["y"] == 0.5
    assert clean["edits"][2]["kind"] == "road" and clean["edits"][2]["lift"] == 0.03
    bad = [
        {"id": "x", "op": "explode"},
        {"id": "p", "op": "place", "prefab": "Assets/Missing.prefab", "x": 0, "z": 0},
        {"id": "m", "op": "move", "target": "nobody", "x": 0, "z": 0},
        {"id": "r", "op": "ramp", "points": [0, 0, 1, 1, 2, 2], "y_from": 0, "y_to": 1},
        {"id": "q", "op": "platform", "points": [0, 0, 1, 1], "top": 1},
        {"id": "n", "op": "place", "prefab": "Assets/Bench.prefab", "x": float("nan"), "z": 0},
        {"id": "../x", "op": "remove", "target": "inst-1"},
    ]
    for e in bad:
        with pytest.raises(wm.WorldError):
            wm.check_edits({"edits": [e]}, dump)
    with pytest.raises(wm.WorldError):
        wm.check_edits({"edits": [good["edits"][0], good["edits"][0]]}, dump)


def test_edits_save_guards_a_concurrent_writer(tmp_path):
    folder = wm.map_dir(tmp_path, "town")
    folder.mkdir(parents=True)
    (folder / wm.DUMP).write_text(json.dumps(district()), encoding="utf-8")
    doc = {"edits": [{"id": "remove-1", "op": "remove", "target": "inst-1"}]}
    first = wm.save_edits(tmp_path, "town", doc, "", "owner")
    with pytest.raises(wm.EditsConflict):
        wm.save_edits(tmp_path, "town", doc, "", "agent:x")
    second = wm.save_edits(tmp_path, "town", {"edits": []}, first["sha256"], "agent:x")
    saved, sha = wm.read_edits(tmp_path, "town")
    assert sha == second["sha256"] and saved["edits"] == [] and saved["saved_by"] == "agent:x"
    assert saved["based_on"]["dump_sha256"] == wm.sha256_file(folder / wm.DUMP)
    with pytest.raises(wm.WorldError):
        wm.map_dir(tmp_path, "../outside")


def test_build_writes_the_list_and_the_map_and_caches_by_the_dump(tmp_path):
    folder = wm.map_dir(tmp_path, "town")
    folder.mkdir(parents=True)
    (folder / wm.DUMP).write_text(json.dumps(district()), encoding="utf-8")
    first = wm.build(tmp_path, "town")
    assert wm.build(tmp_path, "town")["built_at"] == first["built_at"], "the same dump is not read again"
    text = (folder / "out" / "world.md").read_text(encoding="utf-8")
    assert "N01" in text and "подъезд" in text.lower()
    looked = wm.look(tmp_path, "town", region=[-30, -12, 0, 15])
    assert "N01" in looked["text"]
    if looked["image"]:  # Pillow is installed with the workbench
        assert looked["image"].endswith(".png")
    view = wm.view_data(tmp_path, "town")
    road = next(s for s in view["shapes"] if s["layer"] == "road")
    assert len(road["tris"]) == 12 and road["ty"] == [0.0] * 6, "x,z per vertex, heights apart"


def _glb(name="Road_main", offset=(5.0, 0.0, 0.0)):
    pos = struct.pack("<12f", 0, 0, 0, 0, 0, 6, 20, 0, 0, 20, 0, 6)
    idx = struct.pack("<6H", 0, 1, 2, 1, 3, 2)
    binary = pos + idx
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"name": name, "mesh": 0, "translation": list(offset)}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
           "buffers": [{"byteLength": len(binary)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos)},
                           {"buffer": 0, "byteOffset": len(pos), "byteLength": len(idx)}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3",
                          "min": [0, 0, 0], "max": [20, 0, 6]},
                         {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR"}]}
    js = json.dumps(doc).encode()
    js += b" " * (-len(js) % 4)
    binary += b"\0" * (-len(binary) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def test_glb_model_becomes_a_map(tmp_path):
    model = tmp_path / "town.glb"
    model.write_bytes(_glb())
    dump = wm.read_gltf(model)
    road, = dump["objects"]
    assert road["bounds"] == [5, 0, 0, 25, 0, 6] and road["tris"]
    assert wm.analyse(dump, wm.load_rules())["roads"][0]["box"] == [5, 0, 25, 6]


def test_studio_routes_read_a_map_and_save_edits(tmp_path):
    product = tmp_path / "app"
    product.mkdir()
    (product / "README.md").write_text("# app\n", encoding="utf-8")
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    companion = client.post("/api/connected", json={"product": str(product)}).json()["companion"]
    assert client.get("/api/connected/app/world").json() == {"maps": []}

    r = client.put("/api/connected/app/world/town/source?name=town.json", content=json.dumps(district()).encode())
    assert r.status_code == 201 and r.json()["objects"] == len(district()["objects"])
    assert [m["map"] for m in client.get("/api/connected/app/world").json()["maps"]] == ["town"]
    view = client.get("/api/connected/app/world/town").json()
    assert view["analysis"]["lots"][0]["group"] == "N01" and view["edits_sha256"] == ""

    doc = {"edits": [{"id": "place-1", "op": "place", "prefab": "Assets/Bench.prefab", "x": 1, "z": 1}]}
    saved = client.put("/api/connected/app/world/town/edits", json={"document": doc, "base_sha256": ""})
    assert saved.status_code == 200
    again = client.put("/api/connected/app/world/town/edits", json={"document": doc, "base_sha256": ""})
    assert again.status_code == 409, "a stale writer does not overwrite"
    wrong = client.put("/api/connected/app/world/town/edits",
                       json={"document": {"edits": [{"id": "x", "op": "explode"}]}, "base_sha256": saved.json()["sha256"]})
    assert wrong.status_code == 422
    assert client.get("/api/connected/app/world/..%2Fx").status_code in (404, 422)
    assert client.put("/api/connected/app/world/town/source?name=a.exe", content=b"x").status_code == 422
    assert client.put("/api/connected/app/world/city/source?name=city.glb", content=_glb()).status_code == 201
    assert client.put("/api/connected/app/world/bad/source?name=bad.glb", content=b"glTF broken").status_code == 422
    assert not list(product.rglob("world")), "nothing is written into the product"
    assert (tmp_path / "app-buildbible").as_posix() in companion.replace("\\", "/")


def test_an_agent_reads_the_map_and_saves_edits_through_mcp(tmp_path):
    import asyncio
    from test_mcp_server import _project, _session_run, _text
    companion = _project(tmp_path)
    folder = wm.map_dir(companion, "town")
    folder.mkdir(parents=True)
    (folder / wm.DUMP).write_text(json.dumps(district()), encoding="utf-8")

    async def steps(session):
        maps = _text(await session.call_tool("world_maps", {}))
        seen = _text(await session.call_tool("world_map", {"map": "town", "region": "-30,-12,0,15"}))
        edits = json.loads(_text(await session.call_tool("world_edits", {"map": "town"})))
        doc = {"edits": [{"id": "place-1", "op": "place", "prefab": "Assets/Bench.prefab", "x": 2, "z": 3}]}
        saved = _text(await session.call_tool("world_save_edits", {"map": "town", "document_json": json.dumps(doc),
                                                                   "base_sha256": edits["sha256"]}))
        stale = await session.call_tool("world_save_edits", {"map": "town", "document_json": json.dumps(doc),
                                                             "base_sha256": edits["sha256"]})
        return maps, seen, saved, stale

    maps, seen, saved, stale = asyncio.run(_session_run(companion, steps))
    assert maps.startswith("town:") and "N01" in seen and "Картинка" in seen
    assert saved.startswith("Сохранено правок: 1")
    assert getattr(stale, "is_error", getattr(stale, "isError", None)) is True, "the owner's newer save is kept"
    assert wm.read_edits(companion, "town")[0]["saved_by"] == "agent:claude"


def test_saved_edits_carry_the_ground_and_a_sample_material(tmp_path):
    folder = wm.map_dir(tmp_path, "town")
    folder.mkdir(parents=True)
    (folder / wm.DUMP).write_text(json.dumps(district()), encoding="utf-8")
    doc = {"edits": [{"id": "place-1", "op": "place", "prefab": "Assets/Bench.prefab", "x": -15, "z": 15},
                     {"id": "road-1", "op": "road", "points": [-30, -7, 30, -7]},
                     {"id": "remove-1", "op": "remove", "target": "inst-1"}]}
    sha = wm.save_edits(tmp_path, "town", doc, "", "owner")["sha256"]
    saved = {e["id"]: e for e in wm.read_edits(tmp_path, "town")[0]["edits"]}
    assert saved["place-1"]["ground_y"] == [0.05], "the lawn under the bench, for an engine without a collider"
    assert saved["road-1"]["ground_y"] == [0.0, 0.0]
    assert saved["road-1"]["material_from"] == "District/Street__road", "the biggest road gives its material"
    # the engine applied the removal and exported again: the object is gone, the saved edit stays valid
    dump = district()
    dump["instances"] = []
    (folder / wm.DUMP).write_text(json.dumps(dump), encoding="utf-8")
    wm.save_edits(tmp_path, "town", doc, sha, "owner")


def test_the_sea_is_under_the_land_and_a_lake_is_over_it():
    sea = slab("Sea__water", -100, -100, 100, 100, y=-1.0)
    island = slab("Island__ground", -30, -30, 30, 30, y=2.0)
    lake = slab("Lake__water", -5, -5, 5, 5, y=1.9)
    analysis = wm.analyse(dict(district(), objects=[island, sea, lake], instances=[], lights=[]), wm.load_rules())
    assert [bool(v.get("under")) for v in analysis["objects"]] == [False, True, False]
    shapes = wm._view_of_dump(dict(district(), objects=[island, sea, lake]), analysis)["shapes"]
    assert [bool(s.get("under")) for s in shapes] == [False, True, False], "the page draws by the same mark"
    flood = slab("Flood__water", -100, -100, 100, 100, y=5.0)
    assert not any(v.get("under") for v in wm.analyse(dict(district(), objects=[island, flood], instances=[], lights=[]), wm.load_rules())["objects"]), "water over everything stays on top"


def test_the_picture_of_the_map_shows_the_island_in_the_sea():
    pytest.importorskip("PIL")
    from buildbible.onboarding import world_render
    dump = dict(district(), objects=[slab("Island__ground", -30, -30, 30, 30, y=2.0), slab("Sea__water", -100, -100, 100, 100, y=-1.0)], instances=[], lights=[])
    analysis = wm.analyse(dump, wm.load_rules())
    im = world_render.render(dump, analysis, labels=False).convert("RGB")
    colors = {l["id"]: world_render._rgb(l["color"]) for l in analysis["layers"]}
    middle = im.getpixel((im.width // 2 + 7, im.height // 2 + 7))
    assert middle == colors["lot"] and middle != colors["water"]


def test_a_map_that_was_read_is_not_read_again_by_another_process(tmp_path):
    put_map(tmp_path)
    code = "import sys; from pathlib import Path; from buildbible.onboarding import world_map as wm; wm.now = lambda: sys.argv[2]; print(wm.build(Path(sys.argv[1]), 'Town')['built_at'])"
    src = str(Path(wm.__file__).resolve().parents[2])
    said = [subprocess.run([sys.executable, "-c", code, str(tmp_path), f"run {seed}"], env={**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONPATH": src}, capture_output=True, text=True, check=True).stdout.strip() for seed in (1, 2)]
    assert said == ["run 1", "run 1"], "the Studio that was started again takes what has been read"
