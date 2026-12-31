"""«Проверка модели»: polygon budget, PBR set and measuring of the project's models (V-116, item 9, 2026-12-20)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from buildbible.extensions.mesh_check import budget, materials, measure, models
from buildbible.extensions.workbench import mesh_check
from buildbible.onboarding import jobs, viewer_files

RULES = {
    "unit": "квадов", "status": "approved", "note": "числа проекта",
    "tiers": {
        "hero": {"label": "герой", "min": 8000, "max": 35000},
        "npc": {"label": "NPC", "min": 6000, "max": 25000},
        "prop_large": {"label": "крупный предмет", "min": 3000, "max": 15000, "min_size_m": 1.2},
        "prop_medium": {"label": "средний предмет", "min": 1000, "max": 6000, "min_size_m": 0.3},
        "prop_small": {"label": "мелкий предмет", "min": 500, "max": 2000, "min_size_m": 0},
    },
}


def _write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


@pytest.fixture
def product(tmp_path):
    root = tmp_path / "product"
    _write(root / "config" / "poly_budget.json", RULES)
    _write(root / "art" / "props" / "chair" / "card.json",
           {"id": "chair", "name": "Кресло", "kind": "prop", "size_m": [0.9, 0.9, 0.9],
            "game_role": "Кресло крутится, пока герой уже стоит."})  # a sentence: it describes, it does not sort
    _write(root / "art" / "props" / "chair" / "models" / "chair.glb", b"glb")
    _write(root / "art" / "props" / "chair" / "models" / "chair.fbx", b"fbx")
    _write(root / "art" / "props" / "chair" / "models" / "chair_basecolor.png", b"png")
    _write(root / "art" / "props" / "chair" / "models" / "chair_orm.png", b"png")
    _write(root / "art" / "props" / "tools" / "card.json", {"id": "tools", "name": "Инструмент", "kind": "prop"})
    for name in ("hammer", "mallet"):
        _write(root / "art" / "props" / "tools" / "models" / f"{name}.glb", b"glb")
        _write(root / "art" / "props" / "tools" / "models" / f"{name}_basecolor.jpg", b"jpg")
    _write(root / "art" / "props" / "tools" / "models" / "hammer_normal_dx.png", b"png")
    _write(root / "art" / "characters" / "hero" / "card.json",
           {"id": "hero", "name": "Герой", "kind": "character", "game_role": "playable"})
    _write(root / "art" / "characters" / "hero" / "models" / "hero.blend", b"blend")
    _write(root / "art" / "characters" / "hero" / "checks" / "rig" / "pose" / "hero_check.blend", b"blend")  # deep
    _write(root / "art" / "loose" / "rock.obj", b"obj")
    _write(root / "Temp" / "cache.glb", b"glb")              # an engine's work folder is passed by
    _write(root / "art" / "old_models" / "chair.glb", b"glb")  # and so is an old copy
    return root


def _measure(faces, triangles=None, size=(0.9, 0.9, 0.9)):
    return {"state": "measured", "faces": faces, "triangles": triangles or faces * 2, "quads": faces, "ngons": 0,
            "vertices": faces, "meshes": 1, "dimensions": list(size), "armatures": 0, "materials": 1, "images": 1,
            "images_inside": 0, "unapplied": [], "unapplied_count": 0}


def _stamp(product: Path, rel: str, measure_: dict) -> dict:
    stat = (product / rel).stat()
    return {**measure_, "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns, "at": "2026-12-20T00:00:00+00:00"}


# ---- the budget -----------------------------------------------------------------------------------------------

def test_tiers_follow_the_kind_and_the_size_like_the_game_studio(tmp_path):
    rules = budget.load(_write(tmp_path / "rules.json", RULES))
    assert rules["counts"] == "faces" and [t["tier"] for t in budget.size_tiers(rules)] == ["prop_large", "prop_medium", "prop_small"]
    kinds = {"character": "hero", "character:npc": "npc"}
    assert budget.choose(rules, kinds, "character", "playable")["tier"] == "hero"
    assert budget.choose(rules, kinds, "character", "npc")["tier"] == "npc"
    assert budget.choose(rules, {}, "npc")["tier"] == "npc"  # a tier of the kind's own name
    assert budget.choose(rules, kinds, "prop", card_size=[1.5, 0.4, 0.4])["tier"] == "prop_large"
    assert budget.choose(rules, kinds, "prop", card_size=[1.2, 0.1, 0.1])["tier"] == "prop_large"  # the bound is inclusive
    assert budget.choose(rules, kinds, "prop", card_size=[0.29, 0.1, 0.1])["tier"] == "prop_small"
    none = budget.choose(rules, kinds, "prop")
    assert none["tier"] is None and none["options"] == ["prop_large", "prop_medium", "prop_small"]
    by_model = budget.choose(rules, kinds, "prop", model_size=[0.5])
    assert by_model["tier"] == "prop_medium" and by_model["size_from"] == "model"
    assert "нет уровня" in budget.choose(rules, {"prop": "giant"}, "prop")["why"]
    assert budget.choose(rules, {"character": "size"}, "character", card_size=[2, 1, 1])["tier"] == "prop_large"
    assert budget.choose(rules, {}, budget.NO_CARD, model_size=[0.5])["tier"] is None
    assert budget.choose(rules, {"-": "npc"}, budget.NO_CARD)["tier"] == "npc"


def test_a_count_is_judged_in_the_rules_unit(tmp_path):
    rules = budget.load(_write(tmp_path / "rules.json", RULES))
    tier = budget.choose(rules, {}, "prop", card_size=[0.5])
    assert budget.verdict(tier, "faces", _measure(5000))["state"] == "ok"
    assert budget.verdict(tier, "faces", _measure(7000))["state"] == "over"
    assert budget.verdict(tier, "faces", _measure(800))["state"] == "under"
    # all triangles: the quads were lost on export, so the count is estimated as triangles / 2
    glb = budget.verdict(tier, "faces", {"faces": 9001, "triangles": 9001}, triangles_only=True)
    # a .blend made of triangles keeps them as modelled: counted as they are
    assert budget.verdict(tier, "faces", {"faces": 9001, "triangles": 9001})["state"] == "over"
    assert glb == {"state": "ok", "value": 4501, "estimate": True, "min": 1000, "max": 6000}
    assert budget.verdict(tier, "triangles", _measure(4000, 8000))["state"] == "over"
    assert budget.verdict(tier, "faces", {})["text"] == "модель не замерена"
    assert budget.verdict(tier, "faces", {**_measure(0), "meshes": 0})["state"] == "none"  # an animation file


def test_a_file_that_is_not_a_budget_is_refused(tmp_path):
    for bad, reason in (({"tiers": {}}, "tiers"), ({"tiers": {"a": {"min": 5, "max": 1}}}, "min"),
                        ({"tiers": {"a": {"min": 1, "max": True}}}, "min"),
                        ({"tiers": {"a": {"min": 1, "max": 2, "min_size_m": -1}}}, "min_size_m")):
        with pytest.raises(ValueError, match=reason):
            budget.load(_write(tmp_path / "bad.json", bad))
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON"):
        budget.load(tmp_path / "broken.json")


# ---- the PBR set ----------------------------------------------------------------------------------------------

def test_map_names_are_sorted_into_slots():
    assert materials.classify("Chair_BaseColor_2048.png")["slot"] == "basecolor"
    assert materials.classify("chair_ORM.png")["slot"] == "orm"
    short = materials.classify("chair_N.png")
    assert short["slot"] == "normal" and short["confidence"] == "short"
    dx = materials.classify("hammer_normal_dx.png")
    assert dx["slot"] == "normal" and "DirectX" in dx["warnings"][0]
    assert materials.classify("chair_height.png")["target"] == "skip"
    packed = materials.classify("chair_rough_metal_ao.png")  # never guessed silently: the owner picks the slot
    assert packed["confidence"] == "ambiguous" and packed["candidates"][0] == "orm" and packed["slot"] is None
    assert materials.classify("chair.glb")["target"] == "model"
    # ORM closes three channels at once
    assert materials.coverage({"basecolor": "a", "orm": "b"})["covered"] == ["ao", "basecolor", "metallic", "roughness"]


# ---- the project's models -------------------------------------------------------------------------------------

def test_objects_cards_tiers_and_texture_sets(product, tmp_path):
    companion = tmp_path / "companion"
    data = models.overview(product, companion)
    assert data["rules"]["path"] == "config/poly_budget.json" and not data["rules"]["chosen"]
    assert data["roots"] == ["art"]  # the top folder holding cards
    keys = [o["key"] for o in data["objects"]]
    assert keys == ["art/characters/hero", "art/loose", "art/props/chair", "art/props/tools"]
    chair = data["objects"][2]
    assert chair["name"] == "Кресло" and chair["role"] == "" and chair["tier"]["tier"] == "prop_medium"
    assert [m["format"] for m in chair["models"]] == ["fbx", "glb"]
    tex = chair["models"][1]["textures"]
    assert tex["slots"] == {"basecolor": "art/props/chair/models/chair_basecolor.png", "orm": "art/props/chair/models/chair_orm.png"}
    assert len(tex["coverage"]["covered"]) == 4
    tools = data["objects"][3]
    hammer, mallet = tools["models"]
    assert [f["name"] for f in hammer["textures"]["files"]] == ["hammer_basecolor.jpg", "hammer_normal_dx.png"]
    assert [f["name"] for f in mallet["textures"]["files"]] == ["mallet_basecolor.jpg"]  # not the hammer's maps
    assert tools["tier"]["tier"] is None  # no size on the card and not measured yet
    hero = data["objects"][0]
    assert hero["tier"]["tier"] is None and hero["role"] == "playable"
    # a check scene deep in the character's folder belongs to the character, shown by its path inside it
    assert [m["name"] for m in hero["models"]] == ["checks/rig/pose/hero_check.blend", "models/hero.blend"]
    loose = data["objects"][1]
    assert loose["card"] is None and "нет карточки" in loose["tier"]["why"]
    assert {"key": "-", "count": 1} in data["kinds_seen"]
    assert {"key": "character:playable", "count": 1} in data["kinds_seen"]
    assert data["counts"]["models"] == 7 and data["counts"]["measured"] == 0
    assert not companion.exists()  # reading writes nothing


def test_measurements_choices_and_scale_show_on_the_overview(product, tmp_path):
    companion = tmp_path / "companion"
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}
    models.save_measures(companion, {
        "art/props/chair/models/chair.fbx": _stamp(product, "art/props/chair/models/chair.fbx", _measure(7000)),
        "art/props/chair/models/chair.glb": _stamp(product, "art/props/chair/models/chair.glb", _measure(4000, 4000, (0.3, 0.3, 0.3))),
        "art/props/tools/models/hammer.glb": _stamp(product, "art/props/tools/models/hammer.glb", _measure(900, 900, (0.35, 0.1, 0.03))),
        "art/characters/hero/models/hero.blend": _stamp(product, "art/characters/hero/models/hero.blend", _measure(20000)),
    })
    data = models.save_settings(product, companion, {"kinds": {"character": "hero"}})
    chair = next(o for o in data["objects"] if o["key"] == "art/props/chair")
    fbx, glb = chair["models"]
    assert fbx["verdict"]["state"] == "over" and fbx["scale"]["off"] is False
    assert glb["verdict"] == {"state": "ok", "value": 2000, "estimate": True, "min": 1000, "max": 6000}
    assert glb["scale"]["off"] is True and glb["scale"]["ratio"] == pytest.approx(0.333, abs=1e-3)
    tools = next(o for o in data["objects"] if o["key"] == "art/props/tools")
    hammer_tier = tools["models"][0]["tier"]
    assert tools["tier"]["tier"] is None and hammer_tier["tier"] == "prop_medium" and hammer_tier["size_from"] == "model"
    hero = next(o for o in data["objects"] if o["key"] == "art/characters/hero")
    assert hero["tier"]["tier"] == "hero" and hero["models"][1]["verdict"]["state"] == "ok"
    assert data["counts"]["measured"] == 4 and data["counts"]["over"] == 1 and data["counts"]["scale_off"] == 1
    # a changed file is not measured any more
    (product / "art" / "props" / "chair" / "models" / "chair.fbx").write_bytes(b"fbx, changed")
    before[product / "art" / "props" / "chair" / "models" / "chair.fbx"] = b"fbx, changed"
    again = next(o for o in models.overview(product, companion)["objects"] if o["key"] == "art/props/chair")
    assert again["models"][0]["measure"] is None and again["models"][0]["stale"] is True
    assert {p: p.read_bytes() for p in product.rglob("*") if p.is_file()} == before


def test_settings_are_checked_and_kept_beside_the_project(product, tmp_path):
    companion = tmp_path / "companion"
    for bad in ({"rules": "../outside.json"}, {"rules": "C:/x.json"}, {"rules": "art/props/chair/card.json"},
                {"roots": ["nowhere"]}, {"roots": []}, {"card_name": "../card.json"}, {"kinds": {"a b": "hero"}}):
        with pytest.raises(ValueError):
            models.save_settings(product, companion, bad)
    data = models.save_settings(product, companion, {"roots": ["art/props"], "card_name": "card.json"})
    assert data["roots"] == ["art/props"] and data["roots_chosen"] and data["counts"]["models"] == 4
    data = models.save_settings(product, companion, {"roots": None})
    assert data["roots"] == ["art"] and not data["roots_chosen"]
    assert (companion / "mesh-check" / "settings.json").is_file()


def test_a_damaged_settings_file_is_refused_and_damaged_measurements_are_made_again(product, tmp_path):
    companion = tmp_path / "companion"
    models.save_settings(product, companion, {"roots": ["art/props"]})
    kept = companion / "mesh-check" / "settings.json"
    kept.write_bytes(b'{"roots": [')
    for act in (lambda: models.overview(product, companion), lambda: models.save_settings(product, companion, {"card_name": "card.json"})):
        with pytest.raises(ValueError, match="повреждён"):
            act()
    assert kept.read_bytes() == b'{"roots": ['
    kept.unlink()
    measures = companion / "mesh-check" / "measures.json"
    measures.write_bytes(b"[1")
    models.save_measures(companion, {"a.glb": {"state": "measured"}})
    assert list(models.load_measures(companion)) == ["a.glb"]


def test_an_agent_gets_what_is_wrong_and_finds_the_models_of_an_object(product, tmp_path):
    companion = tmp_path / "companion"
    models.save_measures(companion, {"art/props/chair/models/chair.fbx": _stamp(product, "art/props/chair/models/chair.fbx", _measure(7000))})
    whole = models.overview(product, companion)
    brief = mesh_check.overview_view(whole, {})
    assert [(row["path"], row["over_budget"]) for row in brief["wrong"]] == [("art/props/chair", ["models/chair.fbx"])]
    assert brief["not_measured"] == whole["counts"]["models"] - 1
    assert mesh_check.overview_view(whole, {"q": "КРЕСЛО"})["found"][0]["models"] == [
        "art/props/chair/models/chair.fbx", "art/props/chair/models/chair.glb"]
    one = mesh_check.overview_view(whole, {"path": "art/props/chair/models/chair.glb"})["objects"]
    assert [m["path"] for m in one[0]["models"]] == ["art/props/chair/models/chair.glb"]
    with pytest.raises(ValueError, match="Моделей в «art/none» нет. .*: art"):
        mesh_check.overview_view(whole, {"path": "art/none"})


# ---- measuring ------------------------------------------------------------------------------------------------

def _fake_blender(fall_on: str = ""):
    """Writes a row per file like measure_blender.py; falls (no row, exit 1) on ``fall_on``."""
    calls = []

    def run(argv, cwd=None, timeout=None, on_line=None, **_):
        request = json.loads(Path(argv[argv.index("--request") + 1]).read_text(encoding="utf-8"))
        calls.append(list(request["files"]))
        for i, name in enumerate(request["files"]):
            if on_line:
                on_line(f"MEASURE {i + 1}/{len(request['files'])} {name}")
            if name == fall_on:
                return jobs.ProgramResult(1, "", "EXCEPTION_ACCESS_VIOLATION")
            with Path(request["results"]).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"path": name, **_measure(1500, size=(0.5, 0.2, 0.2))}) + "\n")
        return jobs.ProgramResult(0, "", "")

    return run, calls


def test_measuring_goes_on_after_blender_falls_on_a_file(product, tmp_path):
    companion = tmp_path / "companion"
    files = measure.wanted(product, companion, "", only_new=True)
    assert len(files) == 7 and "art/props/tools/models/hammer.glb" in files
    run, calls = _fake_blender(fall_on="art/props/chair/models/chair.glb")
    out = tmp_path / "out"
    out.mkdir()
    made = measure.run(product, companion, files, "blender", out, run_program=run)
    report = json.loads(made["report"].read_text(encoding="utf-8"))
    assert report["failed"] == ["art/props/chair/models/chair.glb"] and report["measured"] == 6
    assert calls[1][0] == "art/props/tools/models/hammer.glb"  # started again after the broken file
    assert not (out / "_work").exists()
    kept = models.load_measures(companion)
    assert kept["art/props/chair/models/chair.glb"]["state"] == "failed"
    assert "Blender закрылся" in kept["art/props/chair/models/chair.glb"]["reason"]
    # next time only the new and changed ones, and the file that did not open is tried again
    assert measure.wanted(product, companion, "", only_new=True) == ["art/props/chair/models/chair.glb"]
    with pytest.raises(ValueError, match="не модели"):
        measure.wanted(product, companion, "art/props/chair/card.json", only_new=False)
    assert measure.wanted(product, companion, "art/loose/rock.obj\n", only_new=False) == ["art/loose/rock.obj"]


def test_the_measure_job_reads_the_connected_project(product, tmp_path, monkeypatch):
    from buildbible.onboarding.adopt import adopt_project

    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    (product / "TASKS.md").write_text("- [ ] **T1 Модели.**\n", encoding="utf-8")
    result = adopt_project(product, tmp_path / "companion", db_path=state / "buildbible.db")
    project_id = result["project_id"] if isinstance(result, dict) else result.project_id
    companion = tmp_path / "companion"
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}
    mesh_check.configure(state)
    run, _ = _fake_blender()
    monkeypatch.setattr(jobs, "run_program", run)
    monkeypatch.setattr(mesh_check, "_blender", lambda: Path("blender.exe"))
    done = jobs.start_job(companion, "owner", mesh_check.MEASURE, {}, {"paths": "art/loose/rock.obj"}, state_dir=state)
    assert done["status"] == "preview", done.get("error")
    assert done["progress"]["text"].startswith("Готово: замерено 1 из 1")
    data = mesh_check.action("overview", {"project": project_id}, state)
    loose = next(o for o in data["objects"] if o["key"] == "art/loose")
    assert loose["models"][0]["measure"]["faces"] == 1500 and loose["tier"]["tier"] is None  # no card, no tier
    data = mesh_check.action("settings", {"project": project_id, "kinds": {"-": "size"}}, state)
    loose = next(o for o in data["objects"] if o["key"] == "art/loose")
    assert loose["models"][0]["tier"]["tier"] == "prop_medium" and loose["models"][0]["verdict"]["state"] == "ok"
    assert {p: p.read_bytes() for p in product.rglob("*") if p.is_file()} == before  # nothing written into the project
    with pytest.raises(ValueError):
        mesh_check.action("delete-everything", {"project": project_id}, state)


def test_the_workbench_is_registered_with_its_page():
    mesh_check.configure(None)
    tool = jobs.TOOLS[mesh_check.TOOL]
    assert tool.operations == [mesh_check.MEASURE] and (tool.ui_dir / "index.html").is_file()
    op = jobs.OPERATIONS[mesh_check.MEASURE]
    assert op.derives is True and op.inputs == []


def test_a_mesh_placed_twice_counts_twice_in_the_glb_counter():
    import struct

    from buildbible.services.mesh_inspector import create_test_glb_bytes, parse_glb_mesh_stats

    one = create_test_glb_bytes(num_triangles=4)
    json_len = struct.unpack("<I", one[12:16])[0]
    gltf = json.loads(one[20:20 + json_len])
    rest = one[20 + json_len:]
    gltf["nodes"].append({"mesh": 0, "name": "Copy", "translation": [2, 0, 0]})
    gltf["scenes"][0]["nodes"].append(len(gltf["nodes"]) - 1)
    body = json.dumps(gltf).encode("utf-8")
    body += b" " * (-len(body) % 4)
    twice = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(body) + len(rest)) + struct.pack("<II", len(body), 0x4E4F534A) + body + rest
    assert parse_glb_mesh_stats(one)["triangles"] == 4
    assert parse_glb_mesh_stats(twice)["triangles"] == 8 and parse_glb_mesh_stats(twice)["mesh_count"] == 1


# ---- what the review found (2026-12-20) -----------------------------------------------------------------------

def test_a_file_written_anew_is_another_one_even_of_the_same_size(product, tmp_path):
    """The page keeps a model in its window until this word changes."""
    companion = tmp_path / "bb"
    folder = product / "art/newthing"
    _write(folder / "part.gltf", {"buffers": [{"uri": "part.bin"}]})
    (folder / "part.bin").write_bytes(b"one")
    (folder / "part_NormalDX.png").write_bytes(b"png")

    def look():
        [model] = [m for o in models.overview(product, companion)["objects"] for m in o["models"] if m["name"].endswith("part.gltf")]
        return model["stamp"], [(f["name"], f["directx"], f["stamp"]) for f in model["textures"]["files"]]

    first = look()
    assert first == look() and first[1][0][:2] == ("part_NormalDX.png", True)
    (folder / "part.bin").write_bytes(b"two")
    os.utime(folder / "part.bin", ns=(1, 1))
    os.utime(folder / "part_NormalDX.png", ns=(1, 1))
    second = look()
    assert second[0] != first[0] and second[1][0][2] != first[1][0][2]


def test_the_project_is_walked_only_for_what_nobody_has_chosen(product, monkeypatch):
    for i in range(5):
        (product / f"zz_{i}").mkdir()
    seen = []
    real = models._walk
    monkeypatch.setattr(models, "_walk", lambda base, depth: (seen.append(folder) or (folder, files) for folder, files in real(base, depth)))
    settings = {"rules": None, "roots": ["art"], "card_name": None, "kinds": {}}
    rules, roots = models._places(product, settings)
    assert rules and roots == ["art"] and not any(p.name.startswith("zz_") for p in seen)  # the rules were found: no further
    seen.clear()
    assert models._places(product, settings, budgeted=False) == (None, ["art"]) and not seen


def test_a_file_kept_in_a_cloud_is_the_file_itself():
    class Entry:
        def __init__(self, tag):
            self.tag = tag

        def is_symlink(self):
            return False

        def stat(self, follow_symlinks=True):
            return SimpleNamespace(st_mode=0o100644, st_file_attributes=0x400 if self.tag is not None else 0, st_reparse_tag=self.tag or 0)

    assert [viewer_files.entry_linked(Entry(tag)) for tag in (None, 0x9000001A, 0x80000017, 0xA0000003, 0xA000000C, 0)] == [False, False, False, True, True, True]


def test_a_scan_does_not_follow_links_out_of_the_project(product, tmp_path):
    outside = tmp_path / "outside"
    _write(outside / "sub" / "far.glb", b"glb")
    _write(outside / "card.json", {"id": "far", "name": "Чужое", "kind": "prop"})
    link = product / "art" / "linked"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))  # what a Windows user makes; needs no rights
    else:
        link.symlink_to(outside, target_is_directory=True)
    paths = models.model_paths(product, tmp_path / "companion")
    assert not any("linked" in p for p in paths) and len(paths) == 7


def test_a_gltf_is_measured_again_when_its_geometry_file_changes(product, tmp_path):
    _write(product / "art" / "loose" / "pebble.gltf", {"asset": {"version": "2.0"}, "buffers": [{"uri": "pebble%20data.bin", "byteLength": 3}]})
    _write(product / "art" / "loose" / "pebble data.bin", b"abc")
    companion = tmp_path / "companion"
    rel = "art/loose/pebble.gltf"
    sig = models.signature(product / rel)
    assert "pebble%20data.bin:3:" in sig["parts"]
    models.save_measures(companion, {rel: {**_measure(100), **sig}})
    assert rel not in measure.wanted(product, companion, "", only_new=True)
    (product / "art" / "loose" / "pebble data.bin").write_bytes(b"abcdef")
    assert rel in measure.wanted(product, companion, "", only_new=True)


def test_a_model_that_did_not_open_is_tried_again(product, tmp_path):
    companion = tmp_path / "companion"
    rel = "art/loose/rock.obj"
    models.save_measures(companion, {rel: {"state": "failed", "reason": "x", **models.signature(product / rel)}})
    assert rel in measure.wanted(product, companion, "", only_new=True)


def test_a_batch_keeps_its_rows_when_blender_stops_midway(product, tmp_path, monkeypatch):
    companion = tmp_path / "companion"
    monkeypatch.setattr(measure, "BATCH", 3)
    files = measure.wanted(product, companion, "", only_new=False)  # 7 files: batches of 3, 3, 1
    good, _ = _fake_blender()
    calls = []

    def breaks(argv, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("сбой посреди задания")
        return good(argv, **kw)

    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(RuntimeError):
        measure.run(product, companion, files, "blender", out, run_program=breaks)
    kept = models.load_measures(companion)
    assert sorted(kept) == sorted(files[:3]) and not (out / "_work").exists()


def test_a_hung_file_is_skipped_and_a_quiet_end_does_not_loop(product, tmp_path, monkeypatch):
    companion = tmp_path / "companion"
    good, _ = _fake_blender()

    def hangs(argv, **kw):
        request = json.loads(Path(argv[argv.index("--request") + 1]).read_text(encoding="utf-8"))
        if request["files"][0] == "art/loose/rock.obj":
            raise TimeoutError()
        return good(argv, **kw)

    out = tmp_path / "out"
    out.mkdir()
    measure.run(product, companion, ["art/loose/rock.obj", "art/props/tools/models/hammer.glb"], "blender", out, run_program=hangs)
    kept = models.load_measures(companion)
    assert "не ответил" in kept["art/loose/rock.obj"]["reason"] and kept["art/props/tools/models/hammer.glb"]["state"] == "measured"

    def silent(argv, **kw):
        return jobs.ProgramResult(0, "", "")  # ends well but writes nothing

    report = json.loads(measure.run(product, companion, ["art/loose/rock.obj"], "blender", out, run_program=silent)["report"].read_text(encoding="utf-8"))
    assert report["failed"] == ["art/loose/rock.obj"]


def test_whole_project_root_and_per_model_size_tiers(product, tmp_path):
    companion = tmp_path / "companion"
    data = models.save_settings(product, companion, {"roots": ["."]})
    assert data["roots"] == ["."] and data["counts"]["models"] == 7  # the Temp cache and art/old_* are still passed by
    models.save_measures(companion, {
        "art/props/tools/models/hammer.glb": {**_measure(900, 900, (0.25, 0.1, 0.03)), **models.signature(product / "art/props/tools/models/hammer.glb")},
        "art/props/tools/models/mallet.glb": {**_measure(1500, 1500, (2.0, 0.5, 0.5)), **models.signature(product / "art/props/tools/models/mallet.glb")},
    })
    tools = next(o for o in models.overview(product, companion)["objects"] if o["key"] == "art/props/tools")
    assert tools["tier"]["tier"] is None and "каждой модели" in tools["tier"]["why"]
    assert [m["tier"]["tier"] for m in tools["models"]] == ["prop_small", "prop_large"]


def test_rules_numbers_written_by_an_export_and_bad_ones(tmp_path):
    rules = budget.load(_write(tmp_path / "r.json", {"tiers": {"a": {"min": 1000.0, "max": 6000.0, "min_size_m": 0.3}}}))
    assert rules["tiers"]["a"]["min"] == 1000 and isinstance(rules["tiers"]["a"]["max"], int)
    (tmp_path / "nan.json").write_text('{"tiers": {"a": {"min": 1, "max": 2, "min_size_m": NaN}}}', encoding="utf-8")
    with pytest.raises(ValueError, match="min_size_m"):
        budget.load(tmp_path / "nan.json")
    with pytest.raises(ValueError, match="целые"):
        budget.load(_write(tmp_path / "half.json", {"tiers": {"a": {"min": 1.5, "max": 2}}}))


def test_a_second_measure_of_the_same_project_is_refused(product, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "current_companion", lambda: tmp_path / "companion")
    monkeypatch.setattr(jobs, "product_of", lambda companion: product)
    monkeypatch.setattr(jobs, "current_job", lambda: "j-mine")
    monkeypatch.setattr(jobs, "list_jobs", lambda companion, limit, operation=None: [{"id": "j-other", "status": "running"}])
    monkeypatch.setattr(mesh_check, "_blender", lambda: Path("blender.exe"))
    with pytest.raises(ValueError, match="уже идёт"):
        mesh_check._measure({}, mesh_check.MeasureParams(), tmp_path)
