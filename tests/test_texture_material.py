"""«Комплект материала»: maps counted from the colour, the same in the page and in the files; own tiles and materials with versions (V-170)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from buildbible.extensions.texture_workbench import library, maps, names, own
from buildbible.extensions.texture_workbench import tile as kernel
from buildbible.extensions.workbench import textures
from buildbible.onboarding import file_names, jobs

ROOT = Path(__file__).resolve().parents[1]


def _bricks(w=96, h=64) -> np.ndarray:
    """Light bricks with dark joints, a grain and a slow shadow over them; it repeats without a seam."""
    rng = np.random.default_rng(5)
    y, x = np.mgrid[0:h, 0:w]
    row = y // 16
    joint = (y % 16 < 3) | ((x + 12 * (row % 2)) % 24 < 3)
    light = np.where(joint, 90.0, 190.0) + rng.normal(0, 6, (h, w)) + 20 * np.sin(2 * np.pi * x / w)
    rgb = np.clip(np.stack([light, light * 0.6, light * 0.5], -1), 0, 255).astype(np.uint8)
    return np.roll(rgb, (-8, -8), (0, 1))  # the borders go through the middle of a brick


def test_the_joints_are_hollows_and_the_maps_repeat_without_a_seam():
    rgb = _bricks()
    joint, brick = (slice(9, 10), slice(30, 40)), (slice(1, 3), slice(26, 30))
    made = maps.make(rgb, maps.MaterialSettings(), {})
    assert set(made) == set(maps.MAPS) - {"emissive"}
    assert made["height"][joint].mean() < 60 < 180 < made["height"][brick].mean()
    assert made["ao"][joint].mean() < made["ao"][brick].mean() - 20 and made["roughness"][joint].mean() > made["roughness"][brick].mean() + 20
    assert abs(made["normal"][..., 2].min() - 128) < 128 and made["normal"][brick][..., 2].mean() > 235
    for name in ("height", "normal", "ao", "roughness"):
        assert not kernel.seam_seen(Image.fromarray(made[name])), name
    turned = maps.make(rgb, maps.MaterialSettings(dark_is_high=True), {})
    assert turned["height"][joint].mean() > turned["height"][brick].mean() + 100
    flat = maps.make(np.full((32, 32, 3), 120, np.uint8), maps.MaterialSettings(), {})
    assert (flat["height"] == 128).all() and (flat["ao"] == 255).all() and (flat["normal"] == [128, 128, 255]).all()


def _wall(joint: float, brick: float) -> np.ndarray:
    """Bricks of 48×32 pixels with joints three pixels wide."""
    y, x = np.mgrid[0:128, 0:192]
    light = np.where((y % 32 < 3) | ((x + 24 * (y // 32 % 2)) % 48 < 3), joint, brick) + np.random.default_rng(5).normal(0, 6, (128, 192))
    return np.clip(np.stack([light, light * 0.6, light * 0.5], -1), 0, 255).astype(np.uint8)


def test_light_mortar_lies_lower_than_dark_bricks():
    assert maps.dark_is_high(_wall(joint=210, brick=95)) and not maps.dark_is_high(_wall(joint=80, brick=190))
    assert not maps.dark_is_high(np.full((32, 32, 3), 120, np.uint8))
    boards = np.full((64, 64, 3), 150, np.uint8)
    boards[:, ::16] = 60  # gaps between boards
    assert not maps.dark_is_high(boards)


@pytest.mark.parametrize("high, brick_is_up", [("auto", True), ("dark", True), ("light", False)])
def test_what_is_high_is_guessed_or_told(tmp_path, high, brick_is_up):
    out = tmp_path / "out"
    out.mkdir()
    made = textures._material(_files(tmp_path, basecolor=_wall(joint=210, brick=95)), textures.MaterialParams(high=high), out)
    height = np.asarray(Image.open(made["height"])).astype(int)
    assert bool(height[16, 26] > height[1, 26]) is brick_is_up
    assert json.loads(made["material"].read_text(encoding="utf-8"))["recipe"]["values"]["high"] == ("dark" if brick_is_up else "light")


def test_the_relief_looks_up_with_its_green():
    """A ledge lit from above: its upper slope has more green (OpenGL), the left slope less red."""
    y, x = np.mgrid[0:64, 0:64]
    bump = np.exp(-((x - 32) ** 2 + (y - 32) ** 2) / 60.0)
    normal = maps.normal_of(bump, maps.MaterialSettings())
    assert normal[26, 32, 1] > 140 > 116 > normal[38, 32, 1] and normal[32, 26, 0] < 116 < 140 < normal[32, 38, 0]
    assert (maps.flipped(maps.flipped(maps.byte(normal))) == maps.byte(normal)).all()


def test_a_given_map_is_not_counted_over():
    rgb, mine = _bricks(), np.full((64, 96), 77, np.uint8)
    made = maps.make(rgb, maps.MaterialSettings(metal=100), {"roughness": mine, "height": np.zeros((64, 96), np.uint8)}, glow=True)
    assert (made["roughness"] == 77).all() and (made["normal"][..., 2] == 255).all() and (made["metallic"] == 255).all()
    assert made["emissive"].shape == rgb.shape
    assert (maps.packed(made)[..., 1] == 77).all()


@pytest.mark.parametrize("settings", [{}, {"dark_is_high": True, "detail": 100, "relief": 240, "shading": 100, "roughness": 20, "spread": 90, "metal": 37, "glow": 40}])
def test_the_page_counts_the_same_maps(tmp_path, settings):
    node = shutil.which("node")
    assert node, "node is needed: the page and the files must agree"
    rgb = _bricks(97, 61)
    rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
    (tmp_path / "in.bin").write_bytes(rgba.tobytes())
    page = (ROOT / "src/buildbible/extensions/texture_workbench/ui/maps.mjs").as_uri()
    (tmp_path / "run.mjs").write_text(f"""import {{ readFileSync, writeFileSync }} from 'node:fs'; import {{ darkIsHigh, make, DEFAULTS }} from '{page}';
writeFileSync('high.txt', String(darkIsHigh(new Uint8ClampedArray(readFileSync('in.bin')), 97, 61)));
const made = make(new Uint8ClampedArray(readFileSync('in.bin')), 97, 61, {{ ...DEFAULTS, ...{json.dumps(settings)} }}, {{}}, true);
for (const [name, bytes] of Object.entries(made)) writeFileSync(name + '.out', bytes); console.log(JSON.stringify(DEFAULTS));""", encoding="utf-8")
    ran = subprocess.run([node, "run.mjs"], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=50)
    assert ran.returncode == 0, ran.stderr
    s = maps.MaterialSettings(**settings)
    if not settings:
        assert json.loads(ran.stdout) == maps.MaterialSettings().__dict__
    made = maps.make(rgb, s, {}, glow=True)
    assert (tmp_path / "high.txt").read_text() == ("true" if maps.dark_is_high(rgb) else "false")
    for name in ("height", "normal", "ao", "roughness", "metallic", "emissive"):
        page_map = np.frombuffer((tmp_path / f"{name}.out").read_bytes(), np.uint8).reshape(61, 97, 4)
        mine = made[name] if made[name].ndim == 3 else made[name][..., None].repeat(3, 2)
        assert np.abs(page_map[..., :3].astype(int) - mine.astype(int)).max() <= 1, name


# ---- the operation ---------------------------------------------------------------------------------------------------------

def _files(tmp_path, **pictures) -> dict:
    out = {}
    for name, a in pictures.items():
        out[name] = tmp_path / f"{name}.png"
        Image.fromarray(a).save(out[name])
    return out


def test_the_operation_makes_a_whole_material(tmp_path):
    relief = np.dstack([np.full((32, 48), 128, np.uint8), np.full((32, 48), 200, np.uint8), np.full((32, 48), 230, np.uint8)])
    out = tmp_path / "out"
    out.mkdir()
    made = textures._material(_files(tmp_path, basecolor=_bricks(), normal=relief), textures.MaterialParams(normal_down=True, size_m=1.2), out)
    assert set(made) == {"basecolor", "normal", "roughness", "ao", "metallic", "height", "orm", "material"}
    assert all(Image.open(path).size == (96, 64) for name, path in made.items() if name != "material")
    assert (np.asarray(Image.open(made["normal"]))[..., 1] == 55).all()  # turned to look up
    told = json.loads(made["material"].read_text(encoding="utf-8"))
    assert told["schema"] == "buildbible.material/1" and told["size_m"] == [1.2, 0.8] and told["normal_y"] == "up"
    assert told["maps"]["emissive"] is None and told["recipe"]["given"] == ["normal"] and not told["seam"]["basecolor"]["seen"]


def test_three_maps_in_one_picture_come_apart(tmp_path):
    packed = np.dstack([np.full((64, 96), v, np.uint8) for v in (10, 20, 30)])
    out = tmp_path / "out"
    out.mkdir()
    made = textures._material(_files(tmp_path, basecolor=_bricks(), orm=packed, roughness=np.full((64, 96), 99, np.uint8)), textures.MaterialParams(), out)
    assert [int(np.asarray(Image.open(made[name])).mean()) for name in ("ao", "roughness", "metallic")] == [10, 99, 30]
    assert "orm" not in json.loads(made["material"].read_text(encoding="utf-8"))["recipe"]["given"]


def test_a_cut_out_picture_stays_cut_out(tmp_path):
    """The page sees nothing where a picture is clear, so the files must not show the colour hidden there."""
    picture = np.dstack([_bricks(), np.full((64, 96), 255, np.uint8)])
    picture[:, :48] = (255, 0, 255, 0)
    out = tmp_path / "out"
    out.mkdir()
    made = textures._material(_files(tmp_path, basecolor=picture), textures.MaterialParams(), out)
    colour = np.asarray(Image.open(made["basecolor"]))
    assert colour.shape[2] == 4 and (colour[:, :48] == 0).all() and (colour[:, 48:, 3] == 255).all() and (colour[:, 48:, :3] == picture[:, 48:, :3]).all()
    assert Image.open(made["normal"]).mode == "RGB"
    made = textures._material(_files(tmp_path, basecolor=_bricks()), textures.MaterialParams(), out)
    assert Image.open(made["basecolor"]).mode == "RGB"


# ---- names --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("stem, role, base", [
    ("Belt_BaseColor_sRGB", "basecolor", "belt"), ("Belt_Normal_OpenGL", "normal", "belt"), ("Head_v3_NormalGL", "normal", "head_v3"),
    ("wall_ambient_occlusion_2k", "ao", "wall_2k"), ("AO_Roughness_Height", "packed", ""), ("crate_AO_Roughness_Metallic", "orm", "crate"), ("rusty_metal", "metallic", "rusty"),
    ("wall_01_mask", "mask", "wall_01"), ("FiredClay", None, "fired_clay"), ("metal", None, "metal"),
])
def test_a_map_is_known_by_the_words_of_its_name(stem, role, base):
    said = file_names.map_named(stem)
    assert (said.role, said.base) == (role, base)


def test_kinds_come_from_the_signature_first():
    assert names.surfaces_said("", "roof_shingle_01") == ["roof"] and names.material_said("oak_planks") == "wood"
    assert names.surfaces_said("на полку", "x") == [] and names.surfaces_said("пол и стены кухни") == ["floor", "wall"]
    assert library.kinds({}, "FiredClay", "Brick") == {"surfaces": ["wall"], "material": "brick"}
    assert library.kinds({"applies_to": "дорожка"}, "red_brick") == {"surfaces": ["ground"], "material": "brick"}
    assert library.kinds({"surfaces": ["floor"], "material": "stone"}, "roof_brick") == {"surfaces": ["floor"], "material": "stone"}


# ---- what was made here --------------------------------------------------------------------------------------------------------

@pytest.fixture
def place(tmp_path):
    textures.configure(None)
    product, companion = tmp_path / "product", tmp_path / "companion"
    (product / "art/Tiles/Brick").mkdir(parents=True)
    companion.mkdir()
    Image.fromarray(_bricks()).save(product / "art/Tiles/Brick/red.png")
    Image.fromarray(np.full((8, 8, 3), 9, np.uint8)).save(product / "art/Tiles/Brick/red_normal.png")
    picture = tmp_path / "red.png"
    Image.fromarray(_bricks()).save(picture)
    kept = jobs.add_asset_file(companion, "owner", "red", "red.png", picture)
    return product, companion, f"red@{kept['sha']}"


def _entry(product, companion, key):
    return next((e for e in library.scan(product, companion)["entries"] if e["key"] == key), None)


def test_a_tile_stays_with_its_versions_and_their_settings(place):
    product, companion, ref = place
    first = jobs.start_job(companion, "owner", textures.TILE, {"image": ref}, {"width": 48, "height": 32})
    assert first["status"] == "preview", first["error"]
    kept = own.keep_tile(companion, {"job": first["id"], "name": "red-tile", "title": "Красный кирпич", "meta": {"surfaces": ["wall"], "seamless": True}}, [textures.TILE])
    assert kept == {"key": "asset:red-tile", "asset": "red-tile"}
    entry = _entry(product, companion, "asset:red-tile")
    assert entry["name"] == "Красный кирпич" and entry["own"] == "tile" and entry["width"] == 48 and entry["surfaces"] == ["wall"] and entry["material"] == "brick"

    second = jobs.start_job(companion, "owner", textures.TILE, {"image": ref}, {"columns": 2, "rows": 1, "blend": 5})
    with pytest.raises(jobs.Conflict):
        own.keep_tile(companion, {"job": second["id"], "into": "asset:red-tile", "expected": "0" * 64}, [textures.TILE])
    own.keep_tile(companion, {"job": second["id"], "into": "asset:red-tile", "expected": entry["versions"][0]["sha"]}, [textures.TILE])
    entry = _entry(product, companion, "asset:red-tile")
    assert [(v["v"], v["now"]) for v in entry["versions"]] == [(2, True), (1, False)] and entry["width"] == 192
    old = entry["versions"][1]
    assert old["params"]["width"] == 48 and old["inputs"]["image"]["ref"] == ref and (companion / old["inputs"]["image"]["path"]).is_file()
    assert entry["meta"]["seamless"] is True

    again = own.keep_tile(companion, {"job": first["id"], "name": "red-tile"}, [textures.TILE])
    assert again["asset"] == "red-tile-2"
    own.forget(companion, "asset:red-tile")
    assert _entry(product, companion, "asset:red-tile") is None and jobs.asset_exists(companion, "red-tile")
    with pytest.raises(ValueError, match="уже нет"):
        own.forget(companion, "asset:red-tile")
    with pytest.raises(ValueError, match="другим инструментом"):
        own.keep_tile(companion, {"job": first["id"], "name": "x"}, ["texture-fill"])


def test_a_new_version_leaves_his_signature_alone(place):
    product, companion, ref = place
    job = lambda: jobs.start_job(companion, "owner", textures.TILE, {"image": ref}, {})["id"]  # noqa: E731
    signed = lambda key: _entry(product, companion, key)["meta"]  # noqa: E731
    own.keep_tile(companion, {"job": job(), "name": "wall", "meta": {"surfaces": ["wall"]}}, [textures.TILE])
    his = {"surfaces": ["floor"], "material": "stone", "applies_to": "крыльцо", "note": "не темнить", "tile_size_m": 2.0, "seamless": True}
    own.sign(companion, "asset:wall", his)
    sha = lambda: _entry(product, companion, "asset:wall")["versions"][0]["sha"]  # noqa: E731
    say = lambda **meta: own.keep_tile(companion, {"job": job(), "into": "asset:wall", "expected": sha(), "meta": {"surfaces": ["wall"], "material": "brick", "note": "", **meta}}, [textures.TILE])  # noqa: E731
    say(seamless=True)
    assert signed("asset:wall") == his, "a size that is not named stays"
    say(seamless=None, tile_size_m=1.5)
    assert signed("asset:wall") == {**{k: v for k, v in his.items() if k != "seamless"}, "tile_size_m": 1.5}

    made = jobs.start_job(companion, "owner", textures.MATERIAL, {"basecolor": ref}, {})["id"]
    own.keep_material(companion, {"job": made, "name": "wall", "meta": {"tile_size_m": 1}}, textures.MATERIAL)
    own.sign(companion, "material:wall", his)
    own.keep_material(companion, {"job": made, "into": "material:wall", "meta": {"surfaces": ["wall"], "tile_size_m": 3}}, textures.MATERIAL)
    assert signed("material:wall") == {**his, "tile_size_m": 3.0}
    told = json.loads((companion / "textures/materials/wall/v2/material.json").read_text(encoding="utf-8"))
    assert told["used_for"] == ["floor"] and told["made_of"] == "stone" and told["size_m"] == [3.0, 2.0]


def test_what_is_refused_leaves_nothing_behind(place):
    _, companion, ref = place
    before = lambda: sorted(p.name for p in (companion / "assets").iterdir())  # noqa: E731
    tile = jobs.start_job(companion, "owner", textures.TILE, {"image": ref}, {})["id"]
    whole = jobs.start_job(companion, "owner", textures.MATERIAL, {"basecolor": ref}, {})["id"]
    was = before()
    for bad in ({"title": "я" * 81}, {"title": "Стена", "meta": {"tile_size_m": -1}}):
        with pytest.raises(ValueError):
            own.keep_tile(companion, {"job": tile, "name": "wall", **bad}, [textures.TILE])
        with pytest.raises(ValueError):
            own.keep_material(companion, {"job": whole, "name": "wall", **bad}, textures.MATERIAL)
    assert before() == was and not (companion / "textures/materials/wall").exists()


def test_a_version_remembers_a_picture_taken_from_a_card_of_a_thing(place):
    _, companion, ref = place
    job = jobs.start_job(companion, "owner", textures.TILE, {"image": ref}, {})["id"]
    manifest = companion / "jobs" / job / "manifest.json"
    told = json.loads(manifest.read_text(encoding="utf-8"))
    told["inputs"]["image"] = {"package": "t-0a1b2c3d@2", "file": "colour.png", "role": "maps.basecolor", "sha": "0" * 64}
    manifest.write_text(json.dumps(told), encoding="utf-8")
    image = own._made_by(companion, job)["inputs"]["image"]
    assert image == {"ref": "pack:t-0a1b2c3d@2/colour.png", "path": None}, "the file has gone: the page opens the tile itself"
    file = companion / "packages/t-0a1b2c3d/v2/colour.png"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x")
    assert own._made_by(companion, job)["inputs"]["image"]["path"] == "packages/t-0a1b2c3d/v2/colour.png"


def test_a_material_is_a_folder_of_maps_and_a_version_is_never_written_over(place):
    product, companion, ref = place
    job = jobs.start_job(companion, "owner", textures.MATERIAL, {"basecolor": ref}, {"make_glow": True})
    assert job["status"] == "preview" and "emissive" in job["outputs"], job["error"]
    kept = own.keep_material(companion, {"job": job["id"], "name": "red", "title": "Кирпич", "meta": {"tile_size_m": 1.5, "surfaces": ["wall", "facade"]}}, textures.MATERIAL)
    assert kept == {"key": "material:red", "version": 1}
    entry = _entry(product, companion, "material:red")
    assert entry["own"] == "material" and set(entry["maps"]) == {"normal", "roughness", "ao", "metallic", "height", "emissive", "orm"}
    folder = companion / "textures/materials/red"
    told = json.loads((folder / "v1/material.json").read_text(encoding="utf-8"))
    assert told["id"] == "red" and told["title"] == "Кирпич" and told["size_m"] == [1.5, 1.0] and told["used_for"] == ["wall", "facade"] and told["recipe"]["job"] == job["id"]
    assert sorted(p.name for p in (folder / "v1").iterdir()) == sorted([*(f"{n}.png" for n in (*maps.MAPS, "orm")), "material.json"])

    before = {p.name: p.read_bytes() for p in (folder / "v1").iterdir()}
    assert own.keep_material(companion, {"job": job["id"], "into": "material:red"}, textures.MATERIAL)["version"] == 2
    assert {p.name: p.read_bytes() for p in (folder / "v1").iterdir()} == before
    entry = _entry(product, companion, "material:red")
    assert [v["v"] for v in entry["versions"]] == [2, 1] and entry["path"].startswith("textures/materials/red/v2/") and entry["name"] == "Кирпич"
    own.forget(companion, "material:red")
    assert own.keep_material(companion, {"job": job["id"], "name": "red"}, textures.MATERIAL)["key"] == "material:red-2"
    assert not [p for p in (companion / "textures/materials").rglob(".draft-*")]
    for bad in ({"job": job["id"], "name": "../x"}, {"job": job["id"], "into": "material:none"}, {"job": job["id"]}):
        with pytest.raises(ValueError):
            own.keep_material(companion, bad, textures.MATERIAL)


def test_a_map_of_a_kept_material_can_be_taken_into_work(place):
    product, companion, ref = place
    job = jobs.start_job(companion, "owner", textures.MATERIAL, {"basecolor": ref}, {})
    own.keep_material(companion, {"job": job["id"], "name": "red"}, textures.MATERIAL)
    taken = jobs.import_asset(companion, "owner", "red-relief", "companion", "textures/materials/red/v1/normal.png")
    assert taken["sha"]
    for bad in ("textures/library.json", "textures/materials/red/v1/../../../library.json", "textures/materials/red/.draft-1/normal.png"):
        with pytest.raises(ValueError):
            jobs.import_asset(companion, "owner", "bad", "companion", bad)


def test_a_picture_from_outside_is_listed(place):
    product, companion, _ = place
    assert own.add(companion, {"asset": "red", "title": "Красный"}) == {"key": "asset:red", "asset": "red"}
    entry = _entry(product, companion, "asset:red")
    assert entry["name"] == "Красный" and len(entry["versions"]) == 1 and "job" not in entry["versions"][0]
    with pytest.raises(ValueError):
        own.add(companion, {"asset": "none"})


def test_sets_of_settings_and_signatures_of_own_things(place):
    product, companion, ref = place
    assert own.save_preset(companion, "Кирпич 512", {"width": 512, "seam_x": True})["presets"] == {"Кирпич 512": {"width": 512, "seam_x": True}}
    for name, settings in (("", {}), ("x", {"a": [1]}), ("x", "text")):
        with pytest.raises(ValueError):
            own.save_preset(companion, name, settings)
    assert own.remove_preset(companion, "Кирпич 512")["presets"] == {}
    with pytest.raises(ValueError, match="уже нет"):
        own.sign(companion, "asset:none", {})
    job = jobs.start_job(companion, "owner", textures.TILE, {"image": ref}, {})
    own.keep_tile(companion, {"job": job["id"], "name": "t"}, [textures.TILE])
    assert own.sign(companion, "asset:t", {"tile_size_m": 2})["signed"] and _entry(product, companion, "asset:t")["meta"] == {"tile_size_m": 2.0}


def test_maps_of_one_material_stand_together(place):
    product, companion, _ = place
    color, relief = _entry(product, companion, "art/Tiles/Brick/red.png"), _entry(product, companion, "art/Tiles/Brick/red_normal.png")
    assert color["maps"] == {"normal": relief["path"]} and color["role"] == "basecolor" and relief["of"] == color["path"] and relief["role"] == "normal"


def test_a_picture_that_names_no_map_is_a_texture_of_its_own(place):
    product, companion, _ = place
    folder = product / "art/Tiles/Brick"
    for name in ("oak.png", "oak_BaseColor.png", "oak_Normal.png"):
        shutil.copyfile(folder / "red.png", folder / name)
    plain, color, relief = (_entry(product, companion, f"art/Tiles/Brick/{name}") for name in ("oak.png", "oak_BaseColor.png", "oak_Normal.png"))
    assert "of" not in plain and "maps" not in plain
    assert color["maps"] == {"normal": relief["path"]} and relief["of"] == color["path"]
