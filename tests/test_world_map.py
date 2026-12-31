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
