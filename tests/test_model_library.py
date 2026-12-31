"""«Модели» (V-170): the files of a project fold into one card per model — forms, versions, old copies, trials, the copy in the game engine — and
each card says whose it is and whether the engine lags behind."""
import base64
import json
import os
import struct
import threading
import time

import pytest

from buildbible.extensions.model_library import facts, shelf
from buildbible.extensions.workbench import models as tool
from buildbible.extensions.workbench.folders import stale
from buildbible.onboarding import conveyor, jobs
from buildbible.server.app import create_app
from conftest import owner_client
from dossier_project import bare_model, describe, project_files
from face_model import SHAPES, figure
from synthetic_media import build_glb

DAY = 86400
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 8
UNITY = {"Game/ProjectSettings/ProjectVersion.txt": b"m_EditorVersion: 6000.3"}


def _write(root, files, ages=None):
    """``ages``: how many days ago a file was written; the others — a month ago."""
    now = time.time()
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        when = now - (ages or {}).get(rel, 30) * DAY
        os.utime(path, (when, when))


@pytest.fixture
def places(tmp_path):
    product, companion = tmp_path / "game", tmp_path / "bb"
    product.mkdir(), companion.mkdir()
    return product, companion


def connect(companion, product, tmp_path):
    owner = owner_client(create_app(db_path=tmp_path / "buildbible.db"))
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    assert made.status_code in (200, 201), made.text
    return owner, made.json()["project_id"]


def _shelf(product, companion):
    got = shelf.shelf(product, companion, wait=30)
    assert not got["later"] and not got["problem"], got["problem"]
    return shelf.shelf(product, companion)   # what the background has read stands on the shelf now


def _card(got, name):
    found = [c for c in got["cards"] if c["name"] == name]
    assert len(found) == 1, [c["name"] for c in got["cards"]]
    return found[0]


def _places(card):
    return [(v["place"], v["number"], sorted(f["path"].rsplit(".", 1)[1] for f in v["files"])) for v in card["versions"]]


@pytest.mark.parametrize("name, base, number, old", [
    ("chair.glb", "chair", None, False), ("Chair_v2.fbx", "chair", (2,), False), ("chair_v1.10.glb", "chair", (1, 10), False),
    ("SM_Chair.fbx", "chair", None, False), ("chair_old.glb", "chair", None, True), ("chair_v3_backup2.fbx", "chair", (3,), True),
    ("chair (1).glb", "chair", None, True), ("chair.0a1b2c3d.glb", "chair", None, False), ("chair_rig.blend", "chair", None, False),
    ("chair_rig.fbx", "chair_rig", None, False), ("hero_rig_v2.blend", "hero", (2,), False), ("hero_v2_rigged.blend", "hero", (2,), False),
    ("candlestick_atlas.blend", "candlestick", None, False), ("candlestick_atlas.glb", "candlestick_atlas", None, False),
    ("hero_mocap.blend", "hero", None, False), ("chair_baked.blend", "chair", None, False), ("SM_.glb", "sm_", None, False), ("v2.glb", "v2", None, False), ("old.glb", "old", None, False)])
def test_the_name_tells_the_model_its_version_and_an_old_copy(name, base, number, old):
    assert shelf.base_of(name) == (base, number, old)


def test_working_blend_scenes_fold_into_their_model_card(places):
    product, companion = places
    _write(product, {
        "art/candlestick/models/candlestick.glb": bare_model(),
        "art/candlestick/models/candlestick.fbx": b"fbx",
        "art/candlestick/models/candlestick.blend": b"blend",
        "art/candlestick/models/candlestick_atlas.blend": b"atlas",
        "art/hero/models/hero.glb": bare_model(),
        "art/hero/models/hero_mocap.blend": b"mocap",
    })
    got = _shelf(product, companion)
    cards = {c["key"]: c for c in got["cards"]}
    assert set(cards) == {"art/candlestick/candlestick", "art/hero/hero"}
    candle_files = [f["path"].rsplit("/", 1)[1] for f in cards["art/candlestick/candlestick"]["versions"][0]["files"]]
    assert candle_files == ["candlestick.glb", "candlestick.fbx", "candlestick.blend", "candlestick_atlas.blend"]


@pytest.mark.parametrize("path, home", [
    ("art/chair/models/chair.glb", "art/chair"), ("art/chair/chair.glb", "art/chair"), ("art/chair/export/fbx/v2/chair.fbx", "art/chair"),
    ("old_archive/art/chair/models/chair.glb", "art/chair"), ("chair.glb", ""), ("art/chair/checks/chair.glb", "art/chair/checks")])
def test_a_model_lives_in_the_folder_over_its_forms(path, home):
    assert shelf.home_of(path) == home


def test_a_folder_named_after_a_thing_is_no_old_copy():
    assert [n for n in ("old", "chair_old", "old_models", "_trash", "backup", "models_old_2", "old_v2") if not stale(n)] == []
    assert [n for n in ("old_radio", "car_old_sedan", "gold", "trash", "trash_can") if stale(n)] == [], "these are things, and their models are live"


def test_forms_versions_trials_and_old_copies_are_one_card(places):
    product, companion = places
    mesh, other = bare_model(), bare_model(height=1.2)
    _write(product, {
        "art/chair/models/chair_v2.glb": mesh, "art/chair/models/chair_v2.fbx": b"fbx", "art/chair/chair_v2.blend": b"blend",
        "art/chair/models/chair_v1.glb": other, "art/chair/models/chair_v10.glb": other, "art/chair/checks/chair.glb": other,
        "art/chair/models/chair_old.glb": other, "archive/art/chair/models/chair.glb": other,
        "art/table/models/chair.glb": mesh,          # the same name in another thing's folder is another model
    }, {"art/chair/models/chair_v1.glb": 1})
    got = _shelf(product, companion)
    cards = {c["key"]: c for c in got["cards"]}
    assert set(cards) == {"art/chair/chair", "art/table/chair"}
    chair = cards["art/chair/chair"]
    assert _places(chair) == [("work", "10", ["glb"]), ("work", "2", ["blend", "fbx", "glb"]), ("work", "1", ["glb"]),
                              ("aside", "", ["glb"]), ("old", "", ["glb"]), ("old", "", ["glb"])], "the number goes before the day a file was written"
    assert chair["name"] == "chair_v10.glb" and chair["states"] == ["fresh"] and got["files"] == 9


def test_the_engine_holds_the_same_an_older_or_another_model(places):
    product, companion = places
    new, was = bare_model(), bare_model(height=1.4)
    _write(product, {**UNITY,
                     "art/cup/models/cup.fbx": b"cup new", "Game/Assets/_Game/Props/cup.fbx": b"cup was",
                     "art/jug/models/jug.glb": new, "Game/Assets/_Game/Props/SM_Jug.glb": new,
                     "art/pot/models/pot.glb": was, "Game/Assets/_Game/Props/pot.glb": new,
                     "Game/Assets/_Game/Props/spoon.glb": new,                                  # the project's own folder, no source beside
                     "Game/Assets/BoughtPack/Meshes/cup.fbx": b"another cup"},                 # a pack: nothing in it repeats the project
           {"art/cup/models/cup.fbx": 2, "Game/Assets/_Game/Props/cup.fbx": 9, "art/pot/models/pot.glb": 9, "Game/Assets/_Game/Props/pot.glb": 2})
    got = _shelf(product, companion)
    assert got["engine"] == "Unity"
    cards = {c["key"]: c for c in got["cards"]}
    cup, jug, pot = (cards[f"art/{n}/{n}"] for n in ("cup", "jug", "pot"))
    assert {"game", "behind"} <= set(cup["states"]) and cup["versions"][1]["same"] is False
    assert "game" in jug["states"] and "behind" not in jug["states"] and jug["versions"][1]["same"] is True, "the prefix the engine asks for is not a part of the name"
    assert "behind" not in pot["states"] and pot["versions"][1]["same"] is False, "the engine's file is newer: nothing lags"
    assert cards["engine:Game/Assets/_Game/Props/spoon"]["group"] == "engine"
    pack = cards["engine:Game/Assets/BoughtPack/cup"]
    assert pack["group"] == "packs" and "pack" in pack["states"] and "game" not in pack["states"]


def test_a_folder_whose_copies_are_all_out_of_date_is_still_the_projects_own(places):
    product, companion = places
    _write(product, {**UNITY, "art/cup/cup.fbx": b"cup new", "Game/Assets/_Game/cup.fbx": b"cup was", "art/jug/jug.glb": bare_model(), "Game/Assets/Common/jug.glb": bare_model(),
                     **{f"Game/Assets/Bought/{n}.fbx": b"bought" for n in ("cup", "tree", "stone", "house")}},
           {"art/cup/cup.fbx": 1})
    got = _shelf(product, companion)
    cards = {c["key"]: c for c in got["cards"]}
    assert {"game", "behind"} <= set(cards["art/cup/cup"]["states"]) and "game" in cards["art/jug/jug"]["states"]
    assert [v["place"] for v in cards["art/cup/cup"]["versions"]] == ["work", "engine"], "one word in common does not make a bought pack the project's own"
    assert len([c for c in got["cards"] if c["group"] == "packs"]) == 4
    assert shelf.find(product, companion, "cup")["models"][0]["engine"] == ["Game/Assets/_Game/cup.fbx"]


def test_without_a_single_copy_nothing_is_taken_for_one(places):
    product, companion = places
    _write(product, {**UNITY, "art/chair/chair.glb": bare_model(), **{f"Game/Assets/Bought/{n}.fbx": n.encode() for n in ("chair", "tree", "stone", "house")}})
    chair = _card(_shelf(product, companion), "chair.glb")
    assert len(chair["versions"]) == 1 and not chair["states"], "a chair of a bought pack is not the project's chair"


def test_the_engine_may_hold_an_older_version_beside_the_current_one(places):
    product, companion = places
    _write(product, {**UNITY, "art/cup/cup_v2.glb": bare_model(), "Game/Assets/Own/cup_v2.glb": bare_model(), "Game/Assets/Own/cup_v1.glb": bare_model(height=1)}, {"art/cup/cup_v2.glb": 1})
    assert "behind" not in _shelf(product, companion)["cards"][0]["states"]


@pytest.mark.parametrize("mark, at", [("project.godot", ""), ("ProjectSettings/ProjectVersion.txt", "Assets/")])
def test_a_project_that_lies_in_the_engine_as_a_whole_has_versions_and_old_copies(places, mark, at):
    product, companion = places
    _write(product, {mark: b"engine", f"{at}props/chair_v2.glb": bare_model(), f"{at}props/chair_v1.glb": bare_model(height=1), f"{at}archive/props/chair.glb": bare_model(height=2)}, {f"{at}archive/props/chair.glb": 1})
    chair, = _shelf(product, companion)["cards"]
    assert _places(chair) == [("work", "2", ["glb"]), ("work", "1", ["glb"]), ("old", "", ["glb"])] and not chair["states"]


def test_an_export_in_another_folder_is_a_form_of_its_version(places, tmp_path):
    product, companion = places
    said = json.dumps({"animations": [{}]}).encode()
    movement = b"glTF" + struct.pack("<II", 2, 20 + len(said)) + struct.pack("<I", len(said)) + b"JSON" + said
    _write(product, {**project_files(), "art/cat/cat.blend": b"blend", "export/cat/cat.fbx": b"fbx", "sent/cat/cat.glb": bare_model(height=3), "checks/cat/cat.glb": bare_model(),
                     "animation/cat/cat.glb": movement}, {"checks/cat/cat.glb": 0, "animation/cat/cat.glb": 0, "sent/cat/cat.glb": 40})
    connect(companion, product, tmp_path)
    describe(companion)
    got = _shelf(product, companion)
    cat, moves = (next(c for c in got["cards"] if c["path"] == p) for p in ("art/cat/models/cat.glb", "animation/cat/cat.glb"))
    assert [(v["place"], sorted(f["path"] for f in v["files"])) for v in cat["versions"]] == [
        ("work", ["art/cat/cat.blend", "art/cat/models/cat.glb", "export/cat/cat.fbx"]), ("work", ["sent/cat/cat.glb"]), ("aside", ["checks/cat/cat.glb"])]
    assert moves["group"] == "clips" and moves["thing"]["name"] == "Кот", "a movement called after the hero is not its newest model"


def test_files_the_system_has_numbered(places):
    product, companion = places
    _write(product, {"art/rock (1).glb": bare_model(), "art/rock (3).glb": bare_model(height=2), "art/tree.glb": bare_model(), "art/tree (1).glb": bare_model()})
    cards = {c["name"]: c for c in _shelf(product, companion)["cards"]}
    assert set(cards) == {"rock (1).glb", "rock (3).glb", "tree.glb"} and not cards["rock (3).glb"]["states"], "without «rock» they are models of their own"
    assert [v["place"] for v in cards["tree.glb"]["versions"]] == ["work", "old"]


def test_models_in_folders_called_as_caches_are_seen(places):
    product, companion = places
    _write(product, {**UNITY, "art/chair/obj/chair.obj": b"v 0 0 0\n", "art/library/shelf.glb": bare_model(), "Game/Library/cache.glb": bare_model(), "Game/Assets/x.txt": b"", "code/obj/built.glb": bare_model(), "code/tool.csproj": b""})
    assert {c["name"] for c in _shelf(product, companion)["cards"]} == {"chair.obj", "shelf.glb"}


def test_a_card_says_whose_the_model_is_and_what_waits(places, tmp_path):
    product, companion = places
    _write(product, {**project_files(), "art/cat/models/cat_v2.glb": build_glb()[0], "archive/art/girl/models/girl.glb": bare_model(), "animation/cat/walk.glb": build_glb()[0], "loose/thing.glb": bare_model()}, {"art/cat/models/cat_v2.glb": 3})
    connect(companion, product, tmp_path)
    describe(companion)
    got = _shelf(product, companion)
    cat = _card(got, "cat_v2.glb")
    assert cat["thing"]["name"] == "Кот" and cat["group"] == "kind:character" and cat["cover"] == "art/cat/views/front.png" and cat["bones"] and cat["clips"] == 2
    assert _card(got, "girl.glb")["versions"][-1]["place"] == "old", "an archived file is an old version of its thing"
    assert _card(got, "walk.glb")["thing"]["name"] == "Кот", "by the name of the folder"
    assert _card(got, "thing.glb")["group"] == "free"
    assert [(g["id"], g["count"]) for g in got["groups"]] == [("kind:character", 4), ("free", 1)]


def test_without_cards_the_groups_are_folders(places):
    product, companion = places
    _write(product, {f"art/{d}/{n}/{n}.glb": bare_model() for d, names in (("cars", "abc"), ("trees", "defg")) for n in names})
    got = _shelf(product, companion)
    assert not got["things"] and [(g["id"], g["title"], g["count"]) for g in got["groups"]] == [("in:art/trees", "art/trees", 4), ("in:art/cars", "art/cars", 3)]


def test_a_damaged_model_and_a_damaged_cache_do_not_hide_the_shelf(places):
    product, companion = places
    _write(product, {"art/a/a.glb": b"not a model", "art/b/b.glb": bare_model()})
    (companion / "models").mkdir()
    (companion / "models/facts.json").write_text("{broken", encoding="utf-8")
    assert _shelf(product, companion)["files"] == 2
    shelf._KNOWN.clear()
    (companion / "models/facts.json").write_text(json.dumps({"files": {"art/a/a.glb": 5, "art/b/b.glb": [1, 2]}}), encoding="utf-8")
    got = _shelf(product, companion)
    assert {c["name"] for c in got["cards"]} == {"a.glb", "b.glb"} and got["groups"][-1]["count"] == 2
    assert set(json.loads((companion / "models/facts.json").read_text(encoding="utf-8"))["files"]) == {"art/a/a.glb", "art/b/b.glb"}


def test_a_picture_is_of_one_state_of_the_file(places, monkeypatch):
    product, companion = places
    _write(product, {"art/a/a.glb": bare_model()})
    file = _shelf(product, companion)["cards"][0]["versions"][0]["files"][0]
    assert not file["has"]
    assert shelf.keep_picture(product, companion, file["path"], file["pic"], WEBP) == {"pic": file["pic"]}
    assert shelf.shelf(product, companion)["cards"][0]["versions"][0]["files"][0]["has"]
    for bad in (b"<svg/>", WEBP + b"\0" * shelf.MAX_PICTURE):
        with pytest.raises(ValueError):
            shelf.keep_picture(product, companion, file["path"], file["pic"], bad)
    with pytest.raises(ValueError):
        shelf.keep_picture(product, companion, "../bb/x.glb", file["pic"], WEBP)
    _write(product, {"art/a/a.glb": bare_model(height=3)}, {"art/a/a.glb": 0})
    with pytest.raises(jobs.Conflict):
        shelf.keep_picture(product, companion, file["path"], file["pic"], WEBP)   # it was taken of the former model
    now = shelf.shelf(product, companion)["cards"][0]["versions"][0]["files"][0]
    assert now["pic"] != file["pic"] and not now["has"]
    shelf.keep_picture(product, companion, now["path"], now["pic"], WEBP)
    assert [p.name for p in (companion / "models/pictures").iterdir()] == [now["pic"]], "the picture of the former state is not kept"
    _shelf(product, companion)      # nothing reads the file any more
    (product / "art/a/a.glb").unlink()
    _write(product, {"art/b/b.glb": bare_model()})
    shelf._KNOWN.clear()
    _shelf(product, companion)
    assert not list((companion / "models/pictures").iterdir()), "nor the picture of a file that is gone"
    # a file that has only gone, with nothing new beside it; and a list that is only a part of the project takes nothing away
    file = _shelf(product, companion)["cards"][0]["versions"][0]["files"][0]
    shelf.keep_picture(product, companion, file["path"], file["pic"], WEBP)
    (product / "art/b/b.glb").unlink()
    whole = shelf.viewer_files.find_files
    with monkeypatch.context() as part:
        part.setattr(shelf.viewer_files, "find_files", lambda *a, **k: {**whole(*a, **k), "truncated": True})
        _shelf(product, companion)
    assert list((companion / "models/pictures").iterdir())
    _shelf(product, companion)
    assert not list((companion / "models/pictures").iterdir()) and not json.loads((companion / "models/facts.json").read_text(encoding="utf-8"))["files"]


def test_what_buildbible_keeps_has_its_origin(places, tmp_path):
    product, companion = places
    _write(product, {"art/a/a.glb": bare_model()})
    connect(companion, product, tmp_path)
    first = jobs.import_asset(companion, "owner", "chair", "product", "art/a/a.glb")
    second = jobs.add_asset_bytes(companion, "owner", "chair", "chair.glb", bare_model(height=3), expected=first["sha"])
    job = companion / "jobs/j-0123456789abcdef01234567"
    _write(job, {"out/result.glb": build_glb()[0], "in/given.glb": bare_model()})
    (job / "manifest.json").write_text(json.dumps({"id": job.name, "operation": "none-such", "inputs": {"model": {"asset": "chair", "sha": second["sha"]}}}), encoding="utf-8")
    got = shelf.kept(companion)
    assert [(g["id"], g["count"]) for g in got["groups"]] == [("jobs", 1), ("assets", 1)], "a copy of what a tool was given is not one more model"
    asset, made = _card(got, "chair"), _card(got, "result.glb")
    assert len(asset["versions"]) == 2 and second["sha"] in asset["path"] and first["sha"] in asset["versions"][1]["files"][0]["path"]
    assert made["origin"] == "none-such: chair"
    file = made["versions"][0]["files"][0]
    shelf.keep_picture(companion, companion, file["path"], file["pic"], WEBP)
    assert _card(shelf.kept(companion), "result.glb")["versions"][0]["files"][0]["has"]


def test_an_agent_is_told_the_current_file_and_the_old_ones(places):
    product, companion = places
    _write(product, {**UNITY, "art/red_chair/models/red_chair_v2.glb": bare_model(), "art/red_chair/models/red_chair_v1.glb": bare_model(height=1),
                     "art/red_chair/models/red_chair_old.glb": bare_model(height=2), "art/red_chair/checks/red_chair.glb": bare_model(height=3), "Game/Assets/_Game/red_chair.glb": bare_model()})
    got = shelf.find(product, companion, "Chair red")
    assert got["found"] == 1 and got["models"][0] == {
        "thing": None, "current": ["art/red_chair/models/red_chair_v2.glb"], "states": ["game"], "engine": ["Game/Assets/_Game/red_chair.glb"],
        "older": ["art/red_chair/models/red_chair_v1.glb"], "trials": ["art/red_chair/checks/red_chair.glb"], "old": ["art/red_chair/models/red_chair_old.glb"]}
    assert shelf.find(product, companion, "sofa")["found"] == 0
    assert shelf.find(product, companion, "_Game red_chair")["found"] == 1, "by a word of any of its files"
    _write(product, {"archive/lamp/lamp.glb": bare_model()})
    lamp, = shelf.find(product, companion, "lamp")["models"]
    assert lamp["current"] == [] and lamp["old"] == ["archive/lamp/lamp.glb"], "an old copy is never told to be the current one"
    with pytest.raises(ValueError):
        shelf.find(product, companion, "  ")


def test_what_a_file_holds_is_read_from_its_head(tmp_path):
    (tmp_path / "a.glb").write_bytes(build_glb()[0])
    (tmp_path / "b.glb").write_bytes(b"broken")
    (tmp_path / "c.obj").write_bytes(b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    (tmp_path / "d.blend").write_bytes(b"BLENDER")
    assert facts.read(tmp_path / "a.glb") == {"mesh": True, "bones": True, "clips": 2, "face": 0}
    assert facts.read(tmp_path / "b.glb").get("mesh") is None and facts.read(tmp_path / "d.blend").get("mesh") is None, "not known is not «empty»"
    assert facts.read(tmp_path / "c.obj")["mesh"] is True
    for meshes in (7, {"0": 1}, [{"primitives": 5}, 3, None]):   # written by a careless exporter: one such file must not stop the shelf
        text = json.dumps({"asset": {"version": "2.0"}, "meshes": meshes}).encode()
        text += b" " * (-len(text) % 4)
        (tmp_path / "odd.glb").write_bytes(struct.pack("<4sIIII", b"glTF", 2, 20 + len(text), len(text), 0x4E4F534A) + text)
        assert facts.read(tmp_path / "odd.glb").get("face", 0) == 0


def _fbx(*nodes, version=7400):
    """A binary FBX of these nodes: (name, where it says it ends — from its own beginning, or None for the truth)."""
    wide = version >= 7500
    data = facts.FBX + b"\x1a\x00" + struct.pack("<I", version)
    data = data[:23] + struct.pack("<I", version)
    for name, end in nodes:
        size = (25 if wide else 13) + len(name)
        data += struct.pack("<QQQB" if wide else "<IIIB", len(data) + size if end is None else end, 0, 0, len(name)) + name
    return data


@pytest.mark.parametrize("version, end", [(7400, 27), (7400, 1), (7500, 27), (7500, 2 ** 64 - 1)])
def test_a_damaged_fbx_does_not_hold_the_reader(tmp_path, version, end):
    path = tmp_path / "a.fbx"
    path.write_bytes(_fbx((b"Header", None), (b"Broken", end), version=version))
    got = []
    reader = threading.Thread(target=lambda: got.append(facts.read(path)), daemon=True)
    reader.start()
    reader.join(5)
    assert got == [{}]


def _node(name, said, inside, at, wide):
    """A node of a binary FBX that begins at ``at``: what it says (packed already) and the nodes in it, each written the same way."""
    size, props, body = (25 if wide else 13) + len(name), b"".join(said), b""
    for child in inside:
        body += _node(*child, at + size + len(props) + len(body), wide)
    body += bytes(25 if wide else 13) if inside else b""   # an empty node ends the list
    return struct.pack("<QQQB" if wide else "<IIIB", at + size + len(props) + len(body), len(said), len(props), len(name)) + name + props + body


def _speaking_fbx(shapes, version=7400):
    """A figure whose face has these shapes."""
    number, count, word = (lambda n: b"L" + struct.pack("<q", n)), (lambda n: b"I" + struct.pack("<i", n)), (lambda w: b"S" + struct.pack("<I", len(w)) + w)
    data = _fbx(version=version)
    data += _node(b"Definitions", [], [(b"ObjectType", [word(kind)], [(b"Count", [count(n)], [])]) for kind, n in ((b"Geometry", 1 + len(shapes)), (b"Deformer", 2 + len(shapes)))], len(data), version >= 7500)
    data += _node(b"Objects", [], [(b"Geometry", [number(1), word(b"Face\0\1Geometry"), word(b"Mesh")], []), (b"Deformer", [number(2), word(b"\0\1Deformer"), word(b"Skin")], []), *(
        (b"Deformer", [number(10 + i), word(name.encode() + b"\0\1SubDeformer"), word(b"BlendShapeChannel")], []) for i, name in enumerate(shapes))], len(data), version >= 7500)
    return data


SPOKEN = ["jawOpen", "mouthSmile_L", "Face.mouthSmileRight", "eyeBlinkLeft", "eyeBlinkRight", "browInnerUp", "browDownLeft", "browDownRight", "mouthPucker", "mouthFunnel", "cheekPuff"]


@pytest.mark.parametrize("version", [7400, 7500])
def test_the_shapes_of_a_face_are_counted_in_an_fbx(tmp_path, version):
    path = tmp_path / "a.fbx"
    path.write_bytes(_speaking_fbx(["jawOpen", "mouthSmileLeft", "Вширь", "jawOpen"], version))
    assert facts.read(path) == {"mesh": True, "bones": True, "clips": 0, "face": 2}
    path.write_bytes(_speaking_fbx([], version))
    assert facts.read(path)["face"] == 0


def test_who_has_a_face_is_told_one_file_for_a_character(places):
    product, companion = places
    names = [n for n in SPOKEN if n[-2] != "_" and "." not in n]
    speaker = _speaking_fbx([*names, "mouthSmileLeft", "mouthSmileRight"])
    _write(product, {"art/actor/models/actor.fbx": speaker, "art/actor/old/actor.fbx": speaker, "art/hero/models/hero.glb": figure(), "art/lamp/models/lamp.glb": bare_model(),
                     "art/blinker/models/blinker.fbx": _speaking_fbx(["eyeBlinkLeft", "eyeBlinkRight"])}, {"art/hero/models/hero.glb": 1})
    _shelf(product, companion)
    told = shelf.faces(product, companion)
    assert [(f["path"], f["face"]) for f in told["faces"]] == [("art/hero/models/hero.glb", len(SHAPES)), ("art/actor/models/actor.fbx", len(names) + 2)] and not told["later"]


def test_the_page_gets_the_shelf_over_http(tmp_path):
    product, companion = tmp_path / "game", tmp_path / "bb"
    _write(product, {"art/a/a.glb": bare_model()})
    owner, project = connect(companion, product, tmp_path)
    act = lambda action, **payload: owner.post(f"/api/workbench/tools/{tool.TOOL}/action", json={"action": action, "payload": {"project": project, **payload}})  # noqa: E731
    file = act("shelf").json()["cards"][0]["versions"][0]["files"][0]
    sent = {"path": file["path"], "stamp": file["pic"], "data": base64.b64encode(WEBP).decode()}
    assert act("picture", **sent).status_code == 200 and act("picture", **{**sent, "stamp": "other.webp"}).status_code == 409
    assert act("picture", **{**sent, "data": "не картинка"}).status_code == 422 and act("steal").status_code == 422
    assert act("shelf", root="companion").json()["cards"] == []
    shown = {t["id"]: t for t in owner.get("/api/workbench/tools").json()["tools"]}
    assert shown["models"]["ui_url"] and "model" in shown["mesh-check"]["opens"], "the tool is in the menu, and its neighbour takes a model from it"
    assert conveyor.COMPANION == "companion:", "the page asks for files by this name"


def _row(name, docs, files=()):
    return {"thing": name, "name": name, "docs": list(docs), "files": [*docs, *files], "waits": [], "resource_id": None}


def test_a_picture_lent_to_another_card_does_not_take_the_folder_away():
    hero = _row("Герой", ["art/hero/card.json"], ["art/hero/views/front.png", "art/hero/hero.glb"])
    lamp = _row("Фонарь", ["art/lamp/card.json"], ["art/lamp/lamp.glb", "art/hero/views/fog.jpg"])
    owners = shelf._Owners([hero, lamp])
    assert owners.of("art/hero/accessories/scarf.glb") == 0, "the scarf lies at the hero's"
    assert owners.of("art/lamp/glass.png") == 1 and owners.of("art/hero/views/fog.jpg") == 1, "what is named is of the one that named it"
    assert owners.of("art/other/thing.glb") is None


def test_a_folder_with_files_of_many_cards_is_nobodys_home():
    one = _row("Первый", ["art/first.json"], ["art/first.glb"])
    others = [_row(f"Вещь {n}", [f"cards/{n}.json"], [f"art/thing{n}.glb"]) for n in range(3)]
    assert shelf._Owners([one, *others]).of("art/unknown.glb") is None
