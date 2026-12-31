"""«Текстуры»: seamless tile, library of flat textures and the workbench that holds them (V-116, 2026-12-19)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from buildbible.extensions.texture_workbench import library
from buildbible.extensions.texture_workbench import tile as kernel
from buildbible.extensions.workbench import textures
from buildbible.onboarding import jobs


def _gradient(w=64, h=48) -> Image.Image:
    x = np.linspace(0, 255, w, dtype=np.float32)[None, :].repeat(h, 0)
    y = np.linspace(0, 255, h, dtype=np.float32)[:, None].repeat(w, 1)
    rgb = np.stack([x, y, np.full_like(x, 90)], -1).astype(np.uint8)
    return Image.fromarray(rgb, "RGB")


# ---- the tile -------------------------------------------------------------------------------------------------

def test_joined_edges_meet_on_the_border():
    picture = _gradient()
    raw = kernel.seam_step(kernel.render_tile(picture, kernel.TileSettings(seam_x=False, seam_y=False)))
    joined = kernel.seam_step(kernel.render_tile(picture, kernel.TileSettings(blend=20)))
    assert raw["across_x"] > 50 and raw["across_y"] > 50  # one channel of three jumps by ~255
    assert joined["across_x"] <= 1 and joined["across_y"] <= 1
    assert kernel.seam_visible(raw) and not kernel.seam_visible(joined)


def test_a_joint_of_planks_on_the_border_is_not_a_seam():
    planks = np.full((64, 64, 3), 200, np.uint8)
    planks[:, ::8] = 150                      # the gaps between planks, along the picture
    for row, (left, right) in ((0, (8, 16)), (21, (24, 40)), (45, (0, 8)), (52, (48, 64))):
        planks[row, left:right] = 150         # plank ends: one of them lies on the border
    seams = kernel.seam_step(Image.fromarray(planks))
    assert seams["across_y"] > 1.5 * seams["inside_y"] and not kernel.seam_visible(seams)


def test_crop_size_turn_and_mirror():
    picture = _gradient()
    s = kernel.TileSettings(x=8, y=4, crop_width=32, crop_height=16, seam_x=False, seam_y=False)
    assert kernel.render_tile(picture, s).size == (32, 16)
    turned = kernel.render_tile(picture, kernel.TileSettings(rotation=1, seam_x=False, seam_y=False))
    assert turned.size == (48, 64)
    # a quarter turn clockwise puts the left column (dark red) on top
    top = np.asarray(turned)[0, :, 0].mean()
    assert top < 20
    mirrored = np.asarray(kernel.render_tile(picture, kernel.TileSettings(flip_x=True, seam_x=False, seam_y=False)))
    assert mirrored[0, 0, 0] > 240
    assert kernel.render_tile(picture, kernel.TileSettings(width=128, height=96)).size == (128, 96)
    with pytest.raises(ValueError, match="границы"):
        kernel.render_tile(picture, kernel.TileSettings(x=60, crop_width=10))


def test_colour_follows_the_editor_formula():
    flat = Image.new("RGB", (8, 8), (200, 100, 50))
    gray = np.asarray(kernel.render_tile(flat, kernel.TileSettings(saturation=0, seam_x=False, seam_y=False)))[0, 0, :3]
    assert abs(int(gray[0]) - int(gray[1])) <= 1 and abs(int(gray[1]) - int(gray[2])) <= 1
    dark = np.asarray(kernel.render_tile(flat, kernel.TileSettings(brightness=50, seam_x=False, seam_y=False)))[0, 0, 0]
    assert dark == 100


def test_the_operation_writes_tile_repeat_and_recipe(tmp_path):
    source = tmp_path / "wall.png"
    _gradient().save(source)
    out = tmp_path / "out"
    out.mkdir()
    produced = textures._tile({"image": source}, textures.TileParams(repeat=2), out)
    assert set(produced) == {"tile", "repeat", "recipe"}
    assert Image.open(produced["repeat"]).size == (128, 96)
    from buildbible.extensions.texture_workbench import tile as kernel
    assert kernel.repeat(Image.new("RGBA", (3000, 1500)), 3, 3).size == (4095, 2046)  # a large tile is made smaller
    many = tmp_path / "many"
    many.mkdir()
    assert Image.open(textures._tile({"image": source}, textures.TileParams(columns=3, rows=2), many)["tile"]).size == (192, 96)
    with pytest.raises(ValueError, match="16 Мп"):
        textures._tile({"image": source}, textures.TileParams(width=2048, height=2048, columns=3, rows=2), many)
    recipe = json.loads(produced["recipe"].read_text(encoding="utf-8"))
    assert recipe["size"] == [64, 48] and recipe["seams"]["across_x"] <= 1
    assert "без сведения" not in recipe["verdict"]

    # A picture that already repeats cleanly: the owner is told that joining the edges only doubles it.
    rng = np.random.default_rng(3)
    cell = rng.integers(0, 255, (16, 16, 3), dtype=np.uint8)
    Image.fromarray(np.tile(cell, (4, 4, 1))).save(source)
    again = tmp_path / "again"
    again.mkdir()
    recipe = json.loads(textures._tile({"image": source}, textures.TileParams(), again)["recipe"].read_text(encoding="utf-8"))
    assert "без сведения" in recipe["verdict"] and "seams_without_joining" in recipe


# ---- the library ----------------------------------------------------------------------------------------------

def _product(tmp_path: Path) -> Path:
    product = tmp_path / "product"
    for rel in ("art/Tiles/Brick/red.png", "art/Tiles/Brick/red_normal.png", "art/textures/inbox.jpg",
                "art/props/cup.png", "old_archive/art/Tiles/red.png", "docs/note.txt"):
        path = product / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith(".txt"):
            path.write_text("x", encoding="utf-8")
        else:
            _gradient(16, 16).save(path)
    (product / "docs/old_signatures.json").write_text(json.dumps({"entries": {
        "art/Tiles/Brick/red.png": {"applies_to": "камин: кирпич", "seamless": True},
        "art/Tiles/Brick/gone.png": {"applies_to": "нет файла"}}}, ensure_ascii=False), encoding="utf-8")
    return product


def _digest(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(folder).as_posix().encode() + p.read_bytes())
    return h.hexdigest()


def test_a_photo_that_lies_on_its_side_is_cut_as_it_is_seen(tmp_path):
    """A phone keeps the photo lying and says how to turn it: the page shows it turned, and the frame is chosen there."""
    seen = Image.new("RGB", (40, 80), (20, 20, 200))
    seen.paste((220, 30, 30), (0, 0, 40, 20))  # red on top, as a person sees it
    turn = Image.Exif()
    turn[library.ORIENTATION] = 6  # «turn a quarter clockwise»
    photo = tmp_path / "photo.jpg"
    seen.transpose(Image.Transpose.ROTATE_90).save(photo, exif=turn, quality=95)
    assert library.size_of(photo) == (40, 80)
    out = tmp_path / "out"
    out.mkdir()
    textures._tile({"image": photo}, textures.TileParams(crop_width=40, crop_height=20, seam_x=False, seam_y=False), out)
    red, _, blue = Image.open(out / "tile.png").convert("RGB").resize((1, 1)).getpixel((0, 0))
    assert red > 180 and blue < 70


def test_the_library_finds_texture_folders_and_keeps_signatures_beside_the_project(tmp_path):
    product, companion = _product(tmp_path), tmp_path / "companion"
    before = _digest(product)
    data = library.scan(product, companion)
    assert data["roots"] == ["art/textures", "art/Tiles"] and not data["roots_chosen"]
    paths = {e["path"]: e for e in data["entries"]}
    assert set(paths) == {"art/Tiles/Brick/red.png", "art/Tiles/Brick/red_normal.png", "art/textures/inbox.jpg"}
    assert paths["art/Tiles/Brick/red.png"]["maps"] == {"normal": "art/Tiles/Brick/red_normal.png"}
    assert paths["art/Tiles/Brick/red.png"]["width"] == 16 and paths["art/Tiles/Brick/red.png"]["surfaces"] == ["wall"]

    library.sign(product, companion, "art/Tiles/Brick/red.png", {"applies_to": "стена", "tile_size_m": 1.2, "seamless": True})
    entry = next(e for e in library.scan(product, companion)["entries"] if e["path"] == "art/Tiles/Brick/red.png")
    assert entry["signed"] and entry["meta"] == {"applies_to": "стена", "tile_size_m": 1.2, "seamless": True}
    assert (companion / "textures" / "library.json").is_file()
    library.sign(product, companion, "art/Tiles/Brick/red.png", {})
    assert not library.scan(product, companion)["counts"]["signed"]

    taken = library.take_signatures(product, companion, "docs/old_signatures.json")
    assert taken["taken"] == 1 and "gone.png" in taken["skipped"][0]
    assert _digest(product) == before


def test_chosen_folders_and_bad_requests(tmp_path):
    product, companion = _product(tmp_path), tmp_path / "companion"
    data = library.set_roots(product, companion, ["art/props"])
    assert data["roots_chosen"] and [e["path"] for e in data["entries"]] == ["art/props/cup.png"]
    assert library.set_roots(product, companion, None)["roots"] == ["art/textures", "art/Tiles"]
    for bad in ("../outside.png", "C:/x.png", "art\\Tiles\\Brick\\red.png", ""):
        with pytest.raises(ValueError):
            library.sign(product, companion, bad, {"note": "x"})
    with pytest.raises(FileNotFoundError):
        library.sign(product, companion, "art/Tiles/none.png", {"note": "x"})
    for meta in ({"tile_size_m": 0}, {"seamless": "yes"}, {"note": "x" * 601}, {"colour": "red"}, {"surfaces": ["moon"]}, {"surfaces": "wall"}, {"material": "cheese"}):
        with pytest.raises(ValueError):
            library.sign(product, companion, "art/Tiles/Brick/red.png", meta)
    with pytest.raises(FileNotFoundError):
        library.set_roots(product, companion, ["art/nothing"])


def test_a_damaged_file_of_signatures_is_never_written_over(tmp_path):
    product, companion = _product(tmp_path), tmp_path / "companion"
    library.sign(product, companion, "art/Tiles/Brick/red.png", {"note": "кирпич"})
    kept = companion / "textures" / "library.json"
    for broken in (b'{"entries": {"a.png"', b"[]", b'{"entries": ["a.png"]}'):
        kept.write_bytes(broken)
        for act in (lambda: library.sign(product, companion, "art/textures/inbox.jpg", {"note": "x"}),
                    lambda: library.set_roots(product, companion, ["art/props"]), lambda: library.scan(product, companion)):
            with pytest.raises(ValueError, match="повреждён"):
                act()
        assert kept.read_bytes() == broken


def test_an_agent_gets_the_signed_pictures_and_asks_for_a_folder(tmp_path):
    product, companion = _product(tmp_path), tmp_path / "companion"
    library.sign(product, companion, "art/Tiles/Brick/red.png", {"applies_to": "стена"})
    whole = library.scan(product, companion)
    brief = textures.library_view(whole, {})
    assert [p["path"] for p in brief["pictures"]] == ["art/Tiles/Brick/red.png"] and brief["pictures"][0]["applies_to"] == "стена"
    assert brief["folders"] == {"art/Tiles/Brick": 2, "art/textures": 1} and brief["pictures"][0]["material"] == "brick"
    assert [p["path"] for p in textures.library_view(whole, {"folder": "art/textures"})["pictures"]] == ["art/textures/inbox.jpg"]
    assert [p["path"] for p in textures.library_view(whole, {"q": "СТЕНА"})["pictures"]] == ["art/Tiles/Brick/red.png"]


# ---- the workbench --------------------------------------------------------------------------------------------

def test_the_workbench_answers_for_a_connected_project(tmp_path, monkeypatch):
    from buildbible.onboarding.adopt import adopt_project

    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    product = _product(tmp_path)
    (product / "TASKS.md").write_text("- [ ] **T1 Текстуры.**\n", encoding="utf-8")
    result = adopt_project(product, tmp_path / "companion", db_path=state / "buildbible.db")
    project_id = result["project_id"] if isinstance(result, dict) else result.project_id
    data = textures.action("library", {"project": project_id}, state)
    assert data["counts"]["all"] == 3
    textures.action("sign", {"project": project_id, "path": "art/textures/inbox.jpg", "meta": {"note": "входящие"}}, state)
    assert (tmp_path / "companion" / "textures" / "library.json").is_file()
    with pytest.raises(FileNotFoundError):
        textures.action("library", {"project": "nobody"}, state)
    with pytest.raises(ValueError):
        textures.action("delete-everything", {"project": project_id}, state)


def test_the_workbench_holds_every_texture_operation():
    textures.configure(None)
    tool = jobs.TOOLS[textures.TOOL]
    assert tool.operations[:3] == [textures.TILE, textures.MATERIAL, textures.UPSCALE] and "texture-fill" in tool.operations
    assert tool.ui_dir is not None and (tool.ui_dir / "index.html").is_file()
    assert jobs.OPERATIONS[textures.TILE].derives is True


def test_a_texture_has_a_name_of_its_own(tmp_path):
    assert library.clean_meta({"title": "  Песок у воды "})["title"] == "Песок у воды"
    with pytest.raises(ValueError):
        library.clean_meta({"title": "я" * 81})
