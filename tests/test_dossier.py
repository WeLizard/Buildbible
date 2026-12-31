"""«Досье» (V-170): the shelf, the kit counted from the files, and one page of a thing. The page itself: tests/test_dossier_page.mjs."""
import json
import os
import struct
import time

import pytest

from buildbible.extensions.dossier import fitting, kit
from buildbible.extensions.workbench import dossier
from buildbible.onboarding import cards, changes, conveyor, jobs, packages, tool_guides
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.inspect_gltf import GltfError, inspect_gltf
from buildbible.server.app import create_app
from buildbible.tracks.service import ProductionTracks
from conftest import owner_client
from dossier_project import bare_model, describe, project_files
from synthetic_media import build_glb, png_bytes
from test_conveyor import _product
from test_packages import _glb

@pytest.fixture
def shelves(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    companion, product = tmp_path / "companion", _product(tmp_path)
    pid = adopt_project(product, companion, db_path=tmp_path / "buildbible.db")["project_id"]
    for rel, data in project_files().items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    describe(companion)
    jobs.load_operations(tmp_path)
    yield companion, pid, tmp_path
    jobs.load_operations(None)


def _act(state, pid, action, **payload):
    return jobs.tool_action(dossier.TOOL, action, {"project": pid, **payload}, state)


def _id(state, pid, kind, name):
    card = next(c for c in _act(state, pid, "shelf", kind=kind)["cards"] if c["name"] == name)
    return card["thing"] or card["source"]


def _model(doc):
    """A GLB with this document and no geometry."""
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    return b"glTF" + struct.pack("<II", 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body


def _states(got):
    return {p["id"]: p["state"] for p in got["kit"]["parts"]}


# ---------- the lists ----------

def test_the_kits_of_buildbible_name_real_kinds_steps_and_roles(tmp_path):
    data = json.loads(kit.BUILTIN.read_text(encoding="utf-8"))
    assert kit.problems(data) == []
    tracks, steps, table = ProductionTracks(), {}, packages.roles(tmp_path)
    for track in ("game", "film", "software", "plugin", "firmware", "cad", "print"):
        for k in tracks.conveyor_spec(track)["kinds"]:
            steps.setdefault(k["id"], set()).update(s["id"] for s in k["steps"])
    for one in data["kits"]:
        known = {k: steps[k] for k in one["for"] if k in steps}   # a thing that is put on is a row of a table, not a kind: it has no steps
        drawn = [k.removeprefix(kit.SHEET) for k in one["for"] if k.startswith(kit.SHEET)]   # a sheet is of a kind of things and has no steps either
        assert known or one["for"] == [kit.WEARABLE] or drawn and set(drawn) <= set(steps), f"{one['for']}: no project of ours has such a thing"
        assert not drawn or all(part.get("say") for part in one["parts"]), "what is to be drawn is said of every picture"
        for part in one["parts"]:
            assert not part.get("step") or any(part["step"] in s for s in known.values()), part["id"]
            for role in part.get("roles", []):   # «shapes» is told by the inside of a model, the others are roles of files
                assert role == "shapes" or packages.role_of(table, role.replace("*", "1")), f"{part['id']}: {role}"


def test_a_list_of_the_project_stands_instead_of_ours_and_a_wrong_one_says_what_is_wrong(shelves):
    companion, pid, state = shelves
    own = companion / kit.OWN
    own.parent.mkdir(exist_ok=True)
    own.write_text(json.dumps({"schema": kit.SCHEMA, "names": {"prop": "Утварь"},
                               "kits": [{"for": ["prop"], "parts": [{"id": "mass", "group": "Глина", "title": "Обжиг", "step": "mesh", "must": True}]}]}), encoding="utf-8")
    got = _act(state, pid, "open", name=_id(state, pid, "prop", "Чашка"))
    assert got["shelf"] == "Утварь" and got["kit"]["missing"] == ["Обжиг"], "the owner's own list of parts"
    assert _act(state, pid, "open", name=_id(state, pid, "character", "Кот"))["kit"]["total"] == 8, "the kinds it does not name keep ours"
    own.write_text(json.dumps({"schema": kit.SCHEMA, "kits": [{"for": ["prop"], "parts": [{"id": "a", "group": "Г", "title": "Т"}]}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="kits.json: prop.a: нечем проверить"):
        _act(state, pid, "shelf")


def test_the_files_of_a_card_are_told_apart_by_their_names():
    told = lambda *a: kit.roles_of(*a)  # noqa: E731
    assert told("model", "a/barrel_LOD1.glb", "model", "mesh.lod1") == ["mesh.lod1"], "a simple model beside the model is not the model"
    assert told("model", "a/hero.glb", "model", None) == ["mesh"] == told("model", "a/hero_rig.glb", "model", "rig"), "the bones are looked for inside"
    assert told("model", "a/hero_rig.fbx", "model", "rig") == ["mesh", "rig"], "and are taken at their word where nobody looks"
    assert told("views", "a/turnaround.png", "image", "concept") == ["view.front", "view.side", "view.back"]
    assert told("textures", "a/hero_normal.png", "image", "maps.normal") == ["maps.normal"] and told("textures", "a/front.png", "image", "view.front") == []
    assert told("take", "a/front.png", "image", "view.front") == ["view.front"] and told("concept", "a/b.json", "text", None) == []


# ---------- the kit ----------

def test_a_kit_is_counted_from_the_files_the_model_and_the_steps(shelves):
    _, pid, state = shelves
    cat, girl = (_act(state, pid, "open", name=_id(state, pid, "character", n)) for n in ("Кот", "Аня"))
    got = _states(cat)
    assert {k for k, v in got.items() if v == "file"} >= {"concept", "front", "side", "back", "mesh", "basecolor", "rig", "face", "clip", "voice"}
    rig = next(p for p in cat["kit"]["parts"] if p["id"] == "rig")["files"]
    assert [(f["path"], f["inside"]) for f in rig] == [("art/cat/models/cat.glb", True)], "the skeleton lies inside the model, and it is said so"
    mesh = next(p for p in cat["kit"]["parts"] if p["id"] == "mesh")["files"]
    assert mesh[0]["inside"] is False
    assert cat["kit"]["missing"] == ["Собрано в движке"] and (cat["kit"]["done"], cat["kit"]["total"]) == (7, 8)

    assert girl["kit"]["missing"] == ["Скелет", "Собрано в движке"], "a model without bones gives no skeleton"
    colour = next(p for p in girl["kit"]["parts"] if p["id"] == "basecolor")["files"]
    assert [(f["path"], f["inside"]) for f in colour] == [("art/girl/textures/girl_basecolor.png", False), ("art/girl/models/girl.glb", True)], \
        "a map is told by its name, its neighbour is another map; the one inside the model comes after"


def test_a_step_that_is_passed_or_not_needed_answers_for_a_part_without_files(shelves):
    companion, pid, state = shelves
    girl = _id(state, pid, "character", "Аня")
    conveyor.step_action(companion, "owner", girl, "rig", "skip")
    assert _states(_act(state, pid, "open", name=girl))["rig"] == "skip"
    conveyor.step_action(companion, "agent:claude", girl, "in_engine", "submit", text="собрано")
    take = next(s for s in conveyor.thing(companion, girl)["steps"] if s["id"] == "in_engine")["takes"][-1]["id"]
    assert _states(_act(state, pid, "open", name=girl))["in_engine"] == "none", "what waits for the owner is not there yet"
    conveyor.step_action(companion, "owner", girl, "in_engine", "accept", ref=take)
    got = _act(state, pid, "open", name=girl)
    assert _states(got)["in_engine"] == "step" and got["kit"]["missing"] == []


def test_the_files_of_the_package_in_use_are_parts_with_the_roles_they_were_given(shelves):
    companion, pid, state = shelves
    product = changes.source_path(companion, "product")
    made = conveyor.add_thing(companion, "owner", "prop", "Ведро")["target"]
    _glb(product / "art/bucket.glb")
    done = packages.save(companion, "owner", made, "mesh", [{"from": "product:art/bucket.glb", "role": "mesh"}], origin="own")
    conveyor.step_action(companion, "owner", made, "mesh", "accept", ref=done["take"])
    got = _act(state, pid, "open", name=made)
    files = next(p for p in got["kit"]["parts"] if p["id"] == "mesh")["files"]
    assert len(files) == 1 and files[0]["path"].startswith(f"companion:packages/{made}/v1/"), "one file is counted once, though the take names it too"
    # The next version waits with a skeleton of its own and the same model: what is new is counted, what is carried on is not twice.
    _glb(product / "art/bucket_rig.glb", bones=3)
    packages.save(companion, "agent:claude", made, "joints", [{"from": "product:art/bucket_rig.glb", "role": "rig"}], origin="own")
    parts = {p["id"]: p for p in _act(state, pid, "open", name=made)["kit"]["parts"]}
    assert [f["path"].split("/")[2] for f in parts["joints"]["files"]] == ["v2"]
    assert sorted(f["path"].split("/")[2] for f in parts["mesh"]["files"]) == ["v1", "v2"], "the model, and the one with bones is a model too"


def test_a_version_sent_back_is_not_a_part(shelves):
    companion, pid, state = shelves
    made = conveyor.add_thing(companion, "owner", "prop", "Ведро")["target"]
    _glb(changes.source_path(companion, "product") / "art/bucket.glb")
    done = packages.save(companion, "agent:claude", made, "mesh", [{"from": "product:art/bucket.glb", "role": "mesh"}], origin="own")
    assert _states(_act(state, pid, "open", name=made))["mesh"] == "file", "it is there and waits for him"
    conveyor.step_action(companion, "owner", made, "mesh", "redo", ref=done["take"], text="дно криво")
    assert _states(_act(state, pid, "open", name=made))["mesh"] == "none"


def test_a_model_handed_in_without_a_word_is_read_for_what_it_carries(shelves):
    companion, pid, state = shelves
    product = changes.source_path(companion, "product")
    hero = conveyor.add_thing(companion, "owner", "character", "Мышь")["target"]
    hand = lambda step, rel: conveyor.step_action(companion, "agent:claude", hero, step, "submit", files=[rel])  # noqa: E731
    (product / "art/mouse.glb").write_bytes(bare_model())
    hand("rig", "art/mouse.glb")
    got = _states(_act(state, pid, "open", name=hero))
    assert (got["mesh"], got["rig"]) == ("file", "none"), "the step of the skeleton was handed in with a model that has no bones"
    # One file with everything in it, handed in on two steps, answers for both.
    (product / "art/mouse_all.glb").write_bytes(build_glb()[0])
    hand("mesh", "art/mouse_all.glb")
    hand("rig", "art/mouse_all.glb")
    parts = {p["id"]: p for p in _act(state, pid, "open", name=hero)["kit"]["parts"]}
    assert {i: parts[i]["state"] for i in ("mesh", "rig", "clip", "basecolor")} == dict.fromkeys(("mesh", "rig", "clip", "basecolor"), "file")
    assert [(f["path"], f["inside"]) for f in parts["mesh"]["files"]][0] == ("art/mouse_all.glb", False)
    assert ("art/mouse_all.glb", False) in [(f["path"], f["inside"]) for f in parts["rig"]["files"]]


def test_the_maps_of_an_open_thing_come_with_their_size_and_their_kind(shelves):
    companion, pid, state = shelves
    folder = changes.source_path(companion, "product") / "art/girl/textures"
    (folder / "girl_normal.png").rename(folder / "girl_normal_DirectX.png")
    (folder / "girl_roughness.png").write_bytes(png_bytes(16, 4, lambda x, y: (9, 9, 9)))
    parts = {p["id"]: p for p in _act(state, pid, "open", name=_id(state, pid, "character", "Аня"))["kit"]["parts"]}
    assert parts["basecolor"]["files"][0]["px"] == [8, 8] and parts["roughness"]["files"][0]["px"] == [16, 4]
    assert parts["normal"]["files"][0]["down"] is True and "down" not in parts["basecolor"]["files"][0]
    assert "px" not in parts["basecolor"]["files"][1], "the map inside the model is measured where the model is shown"


def test_what_a_character_puts_on_has_a_kit_of_its_own(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    table = _act(state, pid, "open", name=cat)["worn"]
    assert [(t["field"], [(r["name"], r["about"]) for r in t["rows"]]) for t in table] == [("wear", [("Кепка", "красная, с козырьком"), ("Рюкзак", "")])]
    cap, bag = table[0]["rows"]
    assert _states(cap) == {**dict.fromkeys(_states(cap), "none"), "mesh": "file", "basecolor": "file", "normal": "file"} and cap["kit"]["missing"] == ["Шероховатость"]
    assert set(_states(bag).values()) == {"none"}
    # A map handed in for the cap by its name is the cap's: not the cat's, not the bag's.
    product = changes.source_path(companion, "product")
    (product / "art/new.png").write_bytes(png_bytes(4, 4, lambda x, y: (90, 90, 90)))
    packages.save(companion, "agent:claude", cat, "textures", [{"from": "product:art/new.png", "role": "worn.roughness", "label": "Кепка"}], origin="own")
    got = _act(state, pid, "open", name=cat)
    cap, bag = got["worn"][0]["rows"]
    rough = next(p for p in cap["kit"]["parts"] if p["id"] == "roughness")["files"]
    assert [(f["path"].startswith("companion:packages/"), f["px"]) for f in rough] == [(True, [4, 4])] and cap["kit"]["missing"] == []
    assert _states(bag)["roughness"] == "none" and _states(got)["roughness"] == "none"
    assert _act(state, pid, "open", name=_id(state, pid, "character", "Аня"))["worn"] == []


def test_a_cap_is_neither_the_model_nor_a_view_of_its_owner(shelves):
    companion, pid, state = shelves
    product = changes.source_path(companion, "product")
    hero = conveyor.add_thing(companion, "owner", "character", "Мышь")["target"]
    (product / "art/cap.glb").write_bytes(build_glb()[0])
    (product / "art/paint.png").write_bytes(png_bytes(4, 4, lambda x, y: (90, 90, 90)))
    bring = lambda role, label, rel: packages.save(companion, "owner", hero, "mesh", [{"from": f"product:{rel}", "role": role, "label": label}], origin="own", accept=True)  # noqa: E731
    bring("worn.mesh", "Кепка", "art/cap.glb")
    bring("worn.basecolor", "Front", "art/paint.png")
    bring("worn.basecolor", "Топ", "art/paint.png")
    got = _act(state, pid, "open", name=hero)
    assert {s for i, s in _states(got).items()} == {"none"}, "nothing of its own is there"
    assert [m["kept"] for m in got["card"]["media"] if m["kind"] == "model"] == [{"role": "worn.mesh", "label": "Кепка"}]
    # The card has no table of what it puts on: the files are shown all the same.
    [apart] = got["worn"]
    assert (apart["title"], [r["name"] for r in apart["rows"]]) == (kit.UNLISTED, ["Front", "Кепка", "Топ"]) and _states(apart["rows"][1])["mesh"] == "file"


def test_the_only_model_of_a_thing_is_its_model_whatever_its_name(shelves):
    companion, pid, state = shelves
    product, cup = changes.source_path(companion, "product"), None
    for name in ("cup_high", "cup_collision"):
        (product / f"art/cup/models/{name}.glb").parent.mkdir(exist_ok=True)
        (product / f"art/cup/models/{name}.glb").write_bytes(build_glb()[0])
        cup = _states(_act(state, pid, "open", name=_id(state, pid, "prop", "Чашка")))
        assert cup["mesh"] == ("file" if name == "cup_high" else "none"), name
        if name == "cup_high":
            assert cup["basecolor"] == "file", "and it is read inside"
            (product / "art/cup/models/cup_high.glb").unlink()
    (product / "art/cup/models/cup_high.glb").write_bytes(build_glb()[0])
    (product / "art/cup/models/cup.glb").write_bytes(bare_model())
    mesh = next(p for p in _act(state, pid, "open", name=_id(state, pid, "prop", "Чашка"))["kit"]["parts"] if p["id"] == "mesh")
    assert [f["path"] for f in mesh["files"]] == ["art/cup/models/cup.glb"], "beside the model a dense one is a dense one"


def test_a_file_that_is_not_a_model_carries_nothing_and_breaks_nothing(shelves):
    companion, pid, state = shelves
    bad = changes.source_path(companion, "product") / "art/girl/models/girl.glb"
    bad.write_bytes(b"not a model at all")
    got = _act(state, pid, "open", name=_id(state, pid, "character", "Аня"))
    assert _states(got)["mesh"] == "file" and _states(got)["rig"] == "none"
    for wrong in ({"nodes": [{"mesh": 0, "scale": "big", "children": 5}]}, {"accessors": [{"count": "many", "min": [0, 0, 0], "max": [1, "a", 1]}]},
                  {"skins": [{"joints": 7}]}, {"animations": [{"samplers": [{"input": 0}]}], "accessors": [{"max": [{}]}]}):
        bad.write_bytes(_model({"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
                                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}], "accessors": [{"count": 3}], **wrong}))
        with pytest.raises(GltfError):
            inspect_gltf(bad)
        assert _states(_act(state, pid, "open", name=_id(state, pid, "character", "Аня")))["rig"] == "none", wrong
    bad.write_bytes(build_glb()[0])
    assert _states(_act(state, pid, "open", name=_id(state, pid, "character", "Аня")))["rig"] == "file", "a new file is read anew"


# ---------- the shelf ----------

def test_a_shelf_shows_a_kind_with_the_steps_and_the_pictures(shelves):
    _, pid, state = shelves
    first = _act(state, pid, "shelf")
    assert first["enabled"] and first["kind"] == "character" and [s["title"] for s in first["shelves"]][:2] == ["Персонажи", "Предметы"]
    assert {s["id"]: s["count"] for s in first["shelves"]}["prop"] == 2
    empty = [not s["count"] for s in first["shelves"]]
    assert empty == sorted(empty) and set(empty) == {True, False}, "what there is comes before what there is nothing of"
    assert {s["id"] for s in first["shelves"]} == {k["id"] for k in conveyor.active_spec(shelves[0])["kinds"]}, "no kind of the project is left without a shelf"
    cat = next(c for c in first["cards"] if c["name"] == "Кот")
    assert cat["cover"] == "art/cat/views/front.png" and cat["work"]["steps"][0]["title"] == "Концепт"
    props = _act(state, pid, "shelf", kind="prop")
    assert {c["name"] for c in props["cards"]} == {"Чашка", "Кувшин"} and all("work" not in c for c in props["cards"])
    assert [c["name"] for c in _act(state, pid, "shelf", kind="prop", q="кув")["cards"]] == ["Кувшин"]
    assert _act(state, pid, "shelf", kind="prop", work="in")["cards"] == [] and _act(state, pid, "shelf", kind="prop", work="out")["found"] == 2
    for asked in ({"q": "кув"}, {"q": "нет такого"}, {"work": "in"}, {"kind": "prop"}):
        assert _act(state, pid, "shelf", **asked)["shelves"] == first["shelves"], "the shelves stand still whatever is looked for"
    assert _act(state, pid, "shelf", kind="prop", q="нет такого")["kind"] == "prop"
    assert _act(state, pid, "shelf", kind="a kind that was taken off the way")["kind"] == "character"
    page = _act(state, pid, "shelf", kind="prop", limit=1, offset=1)
    assert page["found"] == 2 and len(page["cards"]) == 1


def test_what_a_shelf_lacks_is_counted_for_all_its_cards_at_once(shelves):
    _, pid, state = shelves
    names = [_id(state, pid, "character", "Аня"), _id(state, pid, "prop", "Кувшин"), _id(state, pid, "level", "Кухня")]
    got = _act(state, pid, "kits", names=names)["kits"]
    assert got[names[0]]["missing"] == ["Скелет", "Собрано в движке"]
    assert got[names[1]] == {"done": 0, "total": 4, "missing": ["Концепт", "Модель", "Цвет", "Собрано в движке"]}
    assert got[names[2]] is None, "a level has no list of parts"
    for wrong in ([], "cat", [1], ["x"] * 61):
        with pytest.raises(ValueError, match="names"):
            _act(state, pid, "kits", names=wrong)


def test_a_card_that_is_gone_and_an_action_that_is_not_there_are_told_in_words(shelves):
    _, pid, state = shelves
    with pytest.raises((ValueError, FileNotFoundError)):
        _act(state, pid, "open", name="art/nobody.json")
    with pytest.raises(ValueError, match="Неизвестное действие"):
        _act(state, pid, "burn")


def test_a_project_without_a_way_has_no_shelves(tmp_path):
    product, state = tmp_path / "product", tmp_path / "state"
    product.mkdir()
    pid = adopt_project(product, tmp_path / "companion", db_path=state / "buildbible.db")["project_id"]
    jobs.load_operations(state)
    try:
        assert _act(state, pid, "shelf") == {"enabled": False, "shelves": [], "cards": []}
    finally:
        jobs.load_operations(None)


# ---------- who asks ----------

def test_an_agent_reads_a_dossier_in_lines_and_changes_nothing(shelves):
    companion, pid, state = shelves
    listed = json.loads(tool_guides.use(companion, "scout", dossier.TOOL, "shelf", {"kind": "character"}, state))
    cat = next(t for t in listed["things"] if t["title"] == "Кот")
    assert cat["step"] and listed["found"] == 2
    told = json.loads(tool_guides.use(companion, "scout", dossier.TOOL, "open", {"name": cat["name"]}, state))
    assert "ленивый" in told["card"] and told["missing"] == ["Собрано в движке"]
    assert next(p for p in told["kit"] if p["part"] == "rig")["files"] == ["art/cat/models/cat.glb"]
    assert [(w["name"], w["missing"][:1]) for w in told["worn"]] == [("Кепка", ["Шероховатость"]), ("Рюкзак", ["Модель"])]
    with pytest.raises(ValueError):
        tool_guides.use(companion, "scout", dossier.TOOL, "kits", {"names": [cat["name"]]}, state)


def test_the_page_asks_through_the_studio(shelves):
    _, pid, state = shelves
    client = owner_client(create_app(state / "buildbible.db"))
    ask = lambda action, **payload: client.post(f"/api/workbench/tools/{dossier.TOOL}/action", json={"action": action, "payload": {"project": pid, **payload}})  # noqa: E731
    assert ask("shelf", kind="prop").json()["found"] == 2
    assert ask("open", name="art/nobody.json").status_code in (404, 422)
    page = client.get(f"/api/workbench/ui/{dossier.TOOL}/index.html")
    assert page.status_code == 200 and "dossier.mjs" in page.text


# ---------- the looks ----------

def _hand_in(companion, thing, step, files, **more):
    """Files of the project as a version of the thing's package; ``files``: [(path, role)] or [(path, role, label)]."""
    return packages.save(companion, "owner", thing, step, [{"from": f"product:{path}", "role": role, "label": (rest or [""])[0]} for path, role, *rest in files],
                         origin="own", **more)


def test_a_look_is_ready_by_its_own_files_alone(shelves):
    companion, pid, state = shelves
    rain = cards.make_look(companion, "owner", _id(state, pid, "character", "Кот"), "Кот в плаще")["thing"]
    got = _act(state, pid, "open", name=rain)
    assert got["card"]["media"] == [] and got["kit"]["done"] == 0, "the cat's model and pictures are the cat's"
    assert {f["id"]: f["from"] for g in got["card"]["groups"] for f in g["fields"]}["height"] == "base", "his height is told once"
    _hand_in(companion, rain, "concept", [("art/girl/views/front.png", "view.front")], accept=True)
    assert _states(_act(state, pid, "open", name=rain))["front"] == "file"


def test_the_wardrobe_is_the_same_whichever_look_is_open(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    rain = cards.make_look(companion, "owner", cat, "Кот в плаще")["thing"]
    wet = cards.make_look(companion, "owner", rain, "Кот в мокром плаще")["thing"]
    girl = _id(state, pid, "character", "Аня")
    _hand_in(companion, rain, "concept", [("art/girl/views/front.png", "view.front")])
    seen = _act(state, pid, "looks", name=cat)["looks"]
    assert [(one["title"], one["stands"]) for one in seen] == [("Кот", "work"), ("Кот в плаще", "wait"), ("Кот в мокром плаще", "draft")]
    assert [one["name"] for one in seen] == [cat, rain, wet]
    assert _act(state, pid, "looks", name=wet)["looks"] == _act(state, pid, "looks", name=rain)["looks"] == seen
    assert [one["title"] for one in _act(state, pid, "looks", name=girl)["looks"]] == ["Аня"]
    # a look is known by its own picture; one without any has none, it does not wear the face of another
    assert seen[1]["cover"].startswith("companion:") and seen[2]["cover"] is None
    assert seen[0]["kit"]["done"] > seen[1]["kit"]["done"] > seen[2]["kit"]["done"]


def test_a_sheet_says_what_to_draw_and_carries_the_marks_of_the_review_board(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    (state / "product/art/cat/concept/detail_button.png").write_bytes(png_bytes(8, 8, lambda x, y: (90, 60, 30)))
    parts = {p["id"]: p for p in _act(state, pid, "open", name=cat)["sheet"]["parts"]}
    assert [f["path"] for f in parts["detail"]["files"]] == ["art/cat/concept/detail_button.png"] and parts["fabric"]["state"] == "none"
    assert "крупно" in parts["fabric"]["say"] and [f["path"] for f in parts["concept"]["files"]] == ["art/cat/concept/one.png"]
    front = parts["front"]["files"][0]
    assert "mark" not in front
    jobs.tool_action("review-board", "save_verdict", {"project_id": pid, "item_key": "product:art/cat/views/front.png", "verdict": "rework", "comment": "Усилить блик",
                                                      "root": "product", "path": front["path"], "kind": "image", "seen_modified": front["time"] / 1000}, state)
    said = {p["id"]: p for p in _act(state, pid, "open", name=cat)["sheet"]["parts"]}["front"]["files"][0]["mark"]
    assert (said["verdict"], said["comment"], said["stale"]) == ("rework", "Усилить блик", False)
    told = json.loads(tool_guides.use(companion, "scout", dossier.TOOL, "open", {"name": cat}, state))
    front = next(p for p in told["sheet"] if p["part"] == "front")
    assert front["files"][0]["mark"] == {"verdict": "rework", "comment": "Усилить блик", "stale": False} and front["draw"]
    # a picture drawn anew after his word is another picture
    file = state / "product/art/cat/views/front.png"
    file.write_bytes(png_bytes(9, 9, lambda x, y: (90, 60, 30)))
    os.utime(file, (time.time() + 60, time.time() + 60))
    assert {p["id"]: p for p in _act(state, pid, "open", name=cat)["sheet"]["parts"]}["front"]["files"][0]["mark"]["stale"] is True


def test_a_drawing_handed_in_is_there_once_and_his_word_goes_with_it(shelves):
    companion, pid, state = shelves
    product, hero = changes.source_path(companion, "product"), conveyor.add_thing(companion, "owner", "character", "Мышь")["target"]
    paint = lambda name, tone: (product / f"art/{name}.png").write_bytes(png_bytes(8, 8, lambda x, y: (tone, 60, 30)))  # noqa: E731
    paint("front", 90), paint("button", 40), paint("front_new", 200)
    bring = lambda role, name, accept=True: packages.save(companion, "owner", hero, "concept", [{"from": f"product:art/{name}.png", "role": role}], origin="own", accept=accept)  # noqa: E731
    sheet = lambda: {p["id"]: p["files"] for p in _act(state, pid, "open", name=hero)["sheet"]["parts"]}  # noqa: E731
    say = lambda f, verdict, comment="": jobs.tool_action("review-board", "save_verdict", {"project_id": pid, "item_key": (f.get("mark") or {}).get("key") or f["path"], "verdict": verdict,  # noqa: E731
        "comment": comment, "root": "companion", "path": f["path"].removeprefix("companion:"), "kind": "image", "seen_modified": f["time"] / 1000}, state)
    bring("sheet.detail", "button")
    bring("view.front", "front")
    [front], [button] = sheet()["front"], sheet()["detail"]
    say(front, "rework", "Усилить блик")
    # The next version of the package carries the front view on: it is the same drawing with the same word.
    paint("button", 50)
    packages.save(companion, "owner", hero, "concept", [{"from": "product:art/button.png", "role": "sheet.detail", "replace": True}], origin="own", accept=True)
    [front], [button] = sheet()["front"], sheet()["detail"]
    assert (front["mark"]["comment"], front["mark"]["stale"]) == ("Усилить блик", False) and "mark" not in button
    # …in every version, though the one it was said in is long gone from the disk
    said_of = front["path"]
    for tone in (51, 52, 53):
        paint("button", tone)
        packages.save(companion, "owner", hero, "concept", [{"from": "product:art/button.png", "role": "sheet.detail", "replace": True}], origin="own", accept=True)
    [front], [button] = sheet()["front"], sheet()["detail"]
    assert front["path"] != said_of and front["mark"]["key"] == said_of and front["mark"]["comment"] == "Усилить блик" and not front["mark"]["stale"]
    say(front, "")
    assert "mark" not in sheet()["front"][0], "taken off where it was put"
    say(sheet()["front"][0], "rework", "Усилить блик")
    # Drawn anew it stands instead of the old one while it waits for him, and says that his word was of the old one.
    bring("view.front", "front_new", accept=False)
    [front] = sheet()["front"]
    assert front["mark"]["stale"] is True and front["mark"]["comment"] == "Усилить блик"
    assert len(next(p for p in _act(state, pid, "open", name=hero)["kit"]["parts"] if p["id"] == "front")["files"]) == 2, "in the kit the accepted one is still there"
    jobs.tool_action("review-board", "save_verdict", {"project_id": pid, "item_key": front["path"], "verdict": "like", "comment": "", "root": "companion", "kind": "image", "new_version": True}, state)
    conveyor.step_action(companion, "owner", hero, "concept", "accept", ref=next(s for s in conveyor.thing(companion, hero)["steps"] if s["id"] == "concept")["takes"][-1]["id"])
    [front] = sheet()["front"]
    assert (front["mark"]["verdict"], front["mark"]["stale"]) == ("like", False)


def test_a_piece_of_a_sheet_is_told_by_its_name_only_where_an_artist_draws_a_sheet(shelves):
    assert kit.roles_of("concept", "art/fabric/fabric_red.png", "image", "sheet.fabric", drawn=False) == ["concept"]
    assert kit.roles_of("concept", "art/cat/fabric_red.png", "image", "sheet.fabric") == ["sheet.fabric"]
    companion, pid, state = shelves
    (state / "product/art/cat/concept/cat_detail.png").write_bytes(png_bytes(8, 8, lambda x, y: (90, 60, 30)))
    parts = {p["id"]: p for p in _act(state, pid, "open", name=_id(state, pid, "character", "Кот"))["sheet"]["parts"]}
    assert parts["detail"]["files"], "a detail of the cat"


def test_two_looks_are_compared_by_what_their_cards_say(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    rain = cards.make_look(companion, "owner", cat, "Кот в плаще")["thing"]
    assert _act(state, pid, "compare", names=[cat, rain])["fields"] == []   # a look keeps only what differs, and nothing does yet
    cards.set_field(companion, "owner", rain, "origin", [{"ref": "письмо"}])   # where it was written down tells nothing of the look
    long = "Плащ до пят. " * 40
    cards.set_field(companion, "owner", rain, "look", long)
    cards.set_field(companion, "owner", rain, "height", 0.8)
    cards.set_field(companion, "owner", rain, "wear", [{"name": "Плащ"}])
    rows = {row["title"]: row["said"] for row in _act(state, pid, "compare", names=[cat, rain])["fields"]}
    assert rows.pop("Как выглядит") == ["", long.strip()], "a long text is not cut: it is what is compared"
    assert rows == {"Рост": ["0.7 м", "0.8 м"], "Снимаемые вещи": ["Кепка, Рюкзак", "Плащ"]}
    for wrong in ([cat], [cat, cat], "x", None):
        with pytest.raises(ValueError, match="две разные"):
            _act(state, pid, "compare", names=wrong)


# ---------- the fitting room ----------

BODY = {"tall": 1.7, "floor": 0}


def _put(name="Кепка", **more):
    return {"name": name, "place": "head", "at": [0, 1.5, 0.02], "turn": [0, 0, 0], "size": 0.3, "on": True, "body": BODY, **more}


def test_the_places_of_a_body_are_a_list_that_can_be_used():
    data = json.loads(fitting.BUILTIN.read_text(encoding="utf-8"))
    assert fitting.problems(data) == []
    assert fitting.problems({"schema": fitting.PLACES, "places": [{"id": "head", "title": "Голова", "way": "glue", "words": ["Кепка"], "about": [], "bones": []}], "sizes": [{"words": ["меч"], "cm": 0}]}) == [
        "head: нужны title и way из wrap, back, side, hold, feet, floor", "head: words, about и bones — списки строк строчными буквами, side — l или r, mind — да или нет",
        "нужно место aside: туда встаёт вещь, о которой ничего не известно", "sizes: words — начала слов, cm — наибольшая сторона вещи в сантиметрах"]
    assert fitting.problems([]) and fitting.problems({**data, "places": [data["places"][0], data["places"][0]]}) == [
        "id места пустой или повторён: 'head'", "нужно место aside: туда встаёт вещь, о которой ничего не известно"]


@pytest.mark.parametrize("name, about, place", [
    ("Кепка", "", "head"), ("Старая кепка", "за спиной мастера", "head"), ("Рюкзак", "", "back"), ("Пояс с инструментами", "отвёртка и ключ отдельно", "waist"),
    ("Очки", "тёмные стёкла", "face"), ("Очки", "ремешок, сдвинуты на лоб", "head"), ("Наушники", "чёрные, висят на шее", "neck"), ("Наушники", "", "head"),
    ("Сумка через плечо", "чёрная, на длинном ремне", "side"), ("Сумка", "холщовая", "hand_l"), ("Отвёртка", "", "hand_r"), ("tool_belt", "", "waist"), ("cape", "", "body"), ("Caps", "", "head"), ("Штука", "", "aside"), ("Штука", "висит на поясе", "waist")])
def test_where_a_thing_goes_is_told_by_its_words(name, about, place):
    assert fitting.guess(name, about)["place"] == place


def test_a_thing_is_as_large_as_it_is_in_life_beside_who_wears_it():
    of = lambda name, tall: fitting.guess(name, "", tall).get("share")  # noqa: E731
    assert of("Рулетка", 1.8) == pytest.approx(.08 / 1.8, abs=1e-4) and of("Трость", 1.6) == pytest.approx(.92 / 1.6, abs=1e-4)
    assert of("Плюшевый мишка", 1.0) > 1.5 * of("Плюшевый мишка", 1.75)   # the same bear is larger beside a child
    assert of("Штуковина", 1.7) and fitting.guess("Штука", "в руке", 1.7)["share"] == pytest.approx(.22 / 1.7, abs=1e-4)   # words say nothing: as large as what a hand holds
    assert of("Мешок", .44) == of("Мешок", None) == of("Мешок", 12) < .3   # a hamster's sack is a hamster's, a giant's is a giant's
    assert of("Мешок", "1.8") == of("Мешок", None)
    assert "share" not in fitting.guess("Кепка", "", 1.8)   # what is worn is as large as the body it goes round


def test_a_thing_stays_where_the_owner_has_put_it(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    opened = _act(state, pid, "open", name=cat)
    assert opened["fitting"]["items"] == [] and opened["fitting"]["from"] == "" and {p["id"] for p in opened["fitting"]["places"]} >= {"head", "back", "aside"}
    assert {row["name"]: row["sits"]["place"] for table in opened["worn"] for row in table["rows"]} == {"Кепка": "head", "Рюкзак": "back"}
    kept = _act(state, pid, "save_fitting", name=cat, items=[_put(), _put("Рюкзак", place="back", on=False, bone=" spine_03 ")])["fitting"]
    got = _act(state, pid, "open", name=cat)["fitting"]
    assert [(i["name"], i["place"], i["on"], i["by"]) for i in got["items"]] == [("Кепка", "head", True, "owner"), ("Рюкзак", "back", False, "owner")] and got["items"][1]["bone"] == "spine_03"
    assert got["from"] == "own" and got["items"][0]["body"] == BODY and got["updated_at"] == kept["updated_at"]
    # one thing is changed, the others stay as they are, whoever has written them meanwhile; what stands as it stood keeps its time
    second = _act(state, pid, "save_fitting", name=cat, items=[_put("Рюкзак", place="back", size=0.5)])["fitting"]
    assert second["items"][0] == kept["items"][0] and second["items"][1]["time"] > kept["items"][1]["time"]
    assert _act(state, pid, "save_fitting", name=cat, items=[_put()])["fitting"]["items"] == second["items"][::-1]
    # a place is forgotten only when he says so
    with pytest.raises(ValueError, match="Нечего сохранять"):
        _act(state, pid, "save_fitting", name=cat, items=[])
    assert [i["name"] for i in _act(state, pid, "save_fitting", name=cat, items=[], gone=[{"name": "Рюкзак"}, {"name": "Плащ"}])["fitting"]["items"]] == ["Кепка"]
    assert not list((companion / "conveyor").glob("*.tmp"))


@pytest.mark.parametrize("wrong, says", [
    ({"name": " "}, "нет имени"), ({"place": "ear"}, "место — одно из"), ({"at": [0, 1]}, "три числа"), ({"at": [0, float("nan"), 0]}, "три числа"), ({"at": [0, 1e9, 0]}, "не больше 100000"),
    ({"turn": [0, True, 0]}, "три числа"), ({"size": 0}, "во сколько раз"), ({"size": "1"}, "во сколько раз"), ({"bone": 7}, "bone"), ({"body": 1.7}, "рост tall"), ({"body": {"tall": 0}}, "рост tall"), ({"body": {"tall": 1, "floor": "0"}}, "рост tall")])
def test_a_place_that_cannot_be_is_refused_in_words(shelves, wrong, says):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    with pytest.raises(ValueError, match=says):
        _act(state, pid, "save_fitting", name=cat, items=[_put(**wrong)])
    assert not (companion / "conveyor" / "fitting.json").exists()


def test_a_look_wears_its_things_as_its_base_does_until_it_is_fitted_itself(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    first = _act(state, pid, "save_fitting", name=cat, items=[_put()])["fitting"]
    look = cards.make_look(companion, "owner", cat, "Зимний")["thing"]
    got = _act(state, pid, "open", name=look)["fitting"]
    assert got["from"] == "base" and got["items"] == first["items"]
    _act(state, pid, "save_fitting", name=look, items=[_put(size=0.4), _put("Шарф", of="data/hero/girl.json", place="neck")])
    assert [i["size"] for i in _act(state, pid, "open", name=look)["fitting"]["items"]] == [0.4, 0.3]
    assert _act(state, pid, "open", name=cat)["fitting"]["items"] == first["items"]
    with pytest.raises(ValueError, match="названа дважды"):
        _act(state, pid, "save_fitting", name=cat, items=[_put(), _put()])


def test_a_change_of_a_look_does_not_undo_what_was_changed_in_its_base_meanwhile(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    save = lambda name, *items: _act(state, pid, "save_fitting", name=name, items=list(items))["fitting"]  # noqa: E731
    save(cat, _put())
    look = cards.make_look(companion, "owner", cat, "Зимний")["thing"]
    _act(state, pid, "open", name=look)   # the look is open; then the hat is moved on its base, and an apron comes there too
    save(cat, _put(size=0.5), _put("Фартук", place="body"))
    assert {i["name"]: i["size"] for i in save(look, _put("Рюкзак", place="back"))["items"]} == {"Кепка": 0.5, "Фартук": 0.3, "Рюкзак": 0.3}


def test_a_model_in_centimetres_keeps_its_places(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    kept = _act(state, pid, "save_fitting", name=cat, items=[_put(at=[0, 165, 2], size=30, body={"tall": 180, "floor": -0.5})])["fitting"]["items"][0]
    assert (kept["at"], kept["body"]) == ([0, 165, 2], {"tall": 180, "floor": -0.5})


def test_an_agent_puts_a_thing_on_but_does_not_move_what_the_owner_has_put(shelves):
    companion, pid, state = shelves
    cat = _id(state, pid, "character", "Кот")
    use = lambda **asked: json.loads(tool_guides.use(companion, "scout", dossier.TOOL, "fit", {"name": cat, **asked}, state))  # noqa: E731
    asked = {"thing": "Кепка", "place": "head", "at": [0, 1.5, 0], "turn": [0, 0, 0], "size": 0.3}
    assert use(**asked)["fitting"]["items"][0]["by"] == "agent:scout"
    assert use(**{**asked, "size": 0.35})["fitting"]["items"][0]["size"] == 0.35
    seen = json.loads(tool_guides.use(companion, "scout", dossier.TOOL, "open", {"name": cat}, state))
    assert seen["fitting"]["items"][0]["size"] == 0.35 and {w["name"]: (w["place"], w.get("model")) for w in seen["worn"]} == {"Кепка": ("head", "art/cat/accessories/cap.glb"), "Рюкзак": ("back", None)}
    for wrong, says in (({"thing": "Рюкзак"}, "Есть: Кепка"), ({"thing": "Плащ"}, "Есть: Кепка"), ({"by": "owner"}, "нет полей"), ({"place": "nose"}, "место — одно из")):
        with pytest.raises(ValueError, match=says):
            use(**{**asked, **wrong})
    # the owner's page tells on which body it stands, and that alone does not make the thing his
    same = {**_put(at=[0, 1.5, 0], size=0.35)}
    kept = _act(state, pid, "save_fitting", name=cat, items=[same])["fitting"]["items"][0]
    assert kept["by"] == "agent:scout" and kept["body"] == {"tall": 1.7, "floor": 0}
    assert use(**{**asked, "size": 0.36, "body": {"tall": 1.8}})["fitting"]["items"][0]["body"] == {"tall": 1.8, "floor": 0}
    _act(state, pid, "save_fitting", name=cat, items=[_put(size=0.31)])
    with pytest.raises(ValueError, match="поставил владелец"):
        use(**asked)
    with pytest.raises(ValueError, match="save_fitting"):
        tool_guides.use(companion, "scout", dossier.TOOL, "save_fitting", {"name": cat, "items": []}, state)


def test_a_damaged_file_of_places_keeps_the_dossier_open_and_is_not_written_over(shelves):
    companion, pid, state = shelves
    cat, place = _id(state, pid, "character", "Кот"), companion / "conveyor" / "fitting.json"
    for bad in ('{"schema": "buildbible.fitting/1", "cards": [', '{"schema": "buildbible.fitting/1", "cards": {"a": {"items": [{}]}}}', '{"schema": "buildbible.fitting/1", "cards": {"a": {"items": [7]}}}',
                json.dumps({"schema": "buildbible.fitting/1", "cards": {"a": {"items": [{**_put(), "at": [0, 1]}]}}})):
        place.write_text(bad, encoding="utf-8")
        got = _act(state, pid, "open", name=cat)
        assert "повреждён" in got["fitting"]["problem"] and got["fitting"]["items"] == [] and got["worn"], bad
        with pytest.raises(ValueError, match="повреждён"):
            _act(state, pid, "save_fitting", name=cat, items=[_put()])
        assert place.read_text(encoding="utf-8") == bad
    # a place that has left the list since is no damage: the page puts such a thing beside
    place.write_text(json.dumps({"schema": "buildbible.fitting/1", "cards": {cat: {"items": [{**_put(), "place": "ear", "by": "owner"}]}}}), encoding="utf-8")
    assert "problem" not in _act(state, pid, "open", name=cat)["fitting"]
