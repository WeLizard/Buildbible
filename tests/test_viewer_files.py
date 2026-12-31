"""U1.4: the common viewer's server side. glTF numbers read without a 3D library, and the owner-only,
read-only routes that list, serve and inspect files of the product and of the companion."""
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import viewer_files as vf
from buildbible.onboarding.inspect_gltf import GltfError, image_size, inspect_gltf
from buildbible.server.app import create_app
from conftest import owner_client

sys.path.insert(0, str(Path(__file__).parent))
from synthetic_media import brick_png, build_glb, png_bytes, wav_bytes  # noqa: E402


# --------------------------------------------------------------------------- glTF numbers

def test_glb_numbers_match_what_was_built(tmp_path):
    glb, want = build_glb()
    path = tmp_path / "column.glb"
    path.write_bytes(glb)
    got = inspect_gltf(path)
    assert got["format"] == "glb" and got["version"] == "2.0"
    assert got["triangles"] == want["triangles"] == 76
    assert got["vertices"] == want["vertices"] == 40
    assert got["bones"] == 3 and got["skins"] == 1
    assert got["morph_targets"] == 2 and got["morph_target_names"] == want["morph_target_names"]
    assert {a["name"]: a["duration_s"] for a in got["animations"]} == want["clips"]
    assert got["bounds"]["unit"] == "m"
    assert got["bounds"]["min"] == pytest.approx(want["bounds_min"], abs=1e-4)
    assert got["bounds"]["max"] == pytest.approx(want["bounds_max"], abs=1e-4)
    assert got["bounds"]["size"] == pytest.approx([0.2, 1.0, 0.2], abs=1e-4)
    assert got["materials"] == ["Кирпич"] and got["textures"] == 1 and got["maps"] == ["basecolor"]
    assert got["images"] == [{"name": "кирпич", "mime": "image/png", "width": 32, "height": 32, "where": "внутри файла"}]


def test_instanced_mesh_counts_each_placement_and_rotation_moves_bounds(tmp_path):
    glb, _ = build_glb()
    doc, binary = _split(glb)
    # A second placement of the same mesh, turned 90° about Z and lifted 3 m: twice the triangles.
    doc["nodes"].append({"mesh": 0, "translation": [0, 3, 0], "rotation": [0, 0, 0.7071068, 0.7071068]})
    doc["scenes"][0]["nodes"].append(len(doc["nodes"]) - 1)
    path = tmp_path / "two.glb"
    path.write_bytes(_join(doc, binary))
    got = inspect_gltf(path)
    assert got["triangles"] == 152 and got["mesh_instances"] == 2
    # Turned column: its 2 m height lies along -X now, from x=-2 to 0, at y 2.8..3.2.
    assert got["bounds"]["min"][0] == pytest.approx(-2.0, abs=1e-4)
    assert got["bounds"]["max"][1] == pytest.approx(3.2, abs=1e-4)


def test_gltf_json_with_external_picture_uses_the_checked_resolver(tmp_path):
    glb, _ = build_glb()
    doc, binary = _split(glb)
    (tmp_path / "column.bin").write_bytes(binary)
    (tmp_path / "tex").mkdir()
    (tmp_path / "tex" / "wide.png").write_bytes(png_bytes(16, 8, lambda x, y: (x * 8, y * 16, 0)))
    doc["buffers"] = [{"byteLength": len(binary), "uri": "column.bin"}]
    doc["images"] = [{"uri": "tex/wide.png"}]
    path = tmp_path / "column.gltf"
    path.write_text(json.dumps(doc), encoding="utf-8")
    seen = []

    def resolver(uri):
        seen.append(uri)
        return tmp_path / uri

    got = inspect_gltf(path, resolver)
    assert got["format"] == "gltf" and got["triangles"] == 76
    assert got["images"][0]["width"] == 16 and got["images"][0]["height"] == 8
    assert seen == ["tex/wide.png"]
    # Without a resolver the picture is named but not read; nothing outside is touched.
    assert inspect_gltf(path)["images"][0]["width"] is None


def test_not_a_model_is_a_clear_error(tmp_path):
    bad = tmp_path / "bad.glb"
    bad.write_bytes(b"glTF" + struct.pack("<II", 1, 12))
    with pytest.raises(GltfError):
        inspect_gltf(bad)
    old = tmp_path / "old.gltf"
    old.write_text('{"asset": {"version": "1.0"}}', encoding="utf-8")
    with pytest.raises(GltfError):
        inspect_gltf(old)


def test_picture_headers():
    assert image_size(png_bytes(5, 3, lambda x, y: (0, 0, 0))) == ("image/png", 5, 3)
    jpeg = b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9 + \
        b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 48, 64) + b"\x03" + b"\x00" * 9
    assert image_size(jpeg) == ("image/jpeg", 64, 48)
    assert image_size(b"nothing") == (None, None, None)


def test_obj_and_wav_numbers(tmp_path):
    (tmp_path / "quad.obj").write_text("o Q\nv 0 0 0\nv 2 0 0\nv 2 1 0\nv 0 1 0\nv 0 0 3\nf 1 2 3 4\nf 1 2 5\n",
                                       encoding="utf-8")
    got = vf.inspect_obj(tmp_path / "quad.obj")
    assert (got["vertices"], got["faces"], got["triangles"]) == (5, 2, 3)
    assert got["bounds"]["size"] == [2.0, 1.0, 3.0] and got["bounds"]["unit"] == "units"
    (tmp_path / "tone.wav").write_bytes(wav_bytes(seconds=1.0, rate=8000))
    assert vf.inspect_wav(tmp_path / "tone.wav") == {"format": "wav", "channels": 1, "sample_rate": 8000,
                                                     "bits": 16, "duration_s": 1.0}


# --------------------------------------------------------------------------- routes

@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("viewer-studio")
    product = tmp / "app"
    (product / "art").mkdir(parents=True)
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    glb, want = build_glb()
    (product / "art" / "column.glb").write_bytes(glb)
    (product / "art" / "brick.png").write_bytes(brick_png(64))
    (product / "art" / "tone.wav").write_bytes(wav_bytes())
    (product / "art" / "page.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                                               encoding="utf-8")
    (product / ".git").mkdir()
    (product / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (tmp / "outside.txt").write_text("secret\n", encoding="utf-8")
    app = create_app(db_path=tmp / "state" / "bb.db")
    owner = owner_client(app)
    row = owner.post("/api/connected", json={"product": str(product)}).json()
    companion = Path(row["companion"])
    (companion / "jobs" / "j-0" / "out").mkdir(parents=True)
    (companion / "jobs" / "j-0" / "out" / "result.png").write_bytes(brick_png(32, tint=(60, 90, 160)))
    before = {p.relative_to(product).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in product.rglob("*") if p.is_file()}
    return type("S", (), {"app": app, "owner": owner, "id": row["project_id"], "product": product, "companion": companion,
                          "tmp": tmp, "want": want, "before": before})


def url(s, what, path, root="product"):
    return f"/api/connected/{s.id}/{what}", {"root": root, "path": path}


def test_list_shows_kinds_and_hides_service_folders(studio):
    path, q = url(studio, "files", "")
    top = studio.owner.get(path, params=q).json()
    names = [e["name"] for e in top["entries"]]
    assert "art" in names and ".git" not in names and top["parent"] is None
    art = studio.owner.get(path, params={**q, "path": "art"}).json()
    kinds = {e["name"]: e["kind"] for e in art["entries"]}
    assert kinds == {"brick.png": "image", "column.glb": "model", "page.svg": "other", "tone.wav": "audio"}
    assert art["parent"] == ""
    jobs = studio.owner.get(path, params={"root": "companion", "path": "jobs/j-0/out"}).json()
    assert [e["path"] for e in jobs["entries"]] == ["jobs/j-0/out/result.png"]


def test_inspect_route_gives_the_server_numbers(studio):
    path, q = url(studio, "inspect", "art/column.glb")
    got = studio.owner.get(path, params=q).json()
    assert got["kind"] == "model" and got["root"] == "product"
    assert got["model"]["triangles"] == studio.want["triangles"] and got["model"]["bones"] == 3
    assert got["sha256"] == hashlib.sha256((studio.product / "art" / "column.glb").read_bytes()).hexdigest()
    image = studio.owner.get(path, params={**q, "path": "art/brick.png"}).json()
    assert image["image"] == {"mime": "image/png", "width": 64, "height": 64}
    audio = studio.owner.get(path, params={**q, "path": "art/tone.wav"}).json()
    assert audio["audio"]["duration_s"] == pytest.approx(1.2, abs=1e-3)
    job = studio.owner.get(path, params={"root": "companion", "path": "jobs/j-0/out/result.png"}).json()
    assert job["image"]["width"] == 32


def test_file_route_serves_typed_bytes_and_ranges(studio):
    path, q = url(studio, "file", "art/column.glb")
    res = studio.owner.get(path, params=q)
    assert res.status_code == 200 and res.content == (studio.product / "art" / "column.glb").read_bytes()
    assert res.headers["content-type"] == "model/gltf-binary"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["cache-control"] == "private, no-store"
    part = studio.owner.get(path, params={**q, "path": "art/tone.wav"}, headers={"Range": "bytes=0-11"})
    assert part.status_code == 206 and part.content[:4] == b"RIFF" and len(part.content) == 12
    assert res.headers["content-disposition"].startswith("inline")
    # taken away under the name a person knows it by; another kind of file is not passed off as this one, nor is a folder named
    kept = lambda name: studio.owner.get(path, params={**q, "save": name}).headers["content-disposition"]  # noqa: E731
    assert kept("Кот.glb") == "attachment; filename*=utf-8''%D0%9A%D0%BE%D1%82.glb"
    assert all(kept(name) == res.headers["content-disposition"] for name in ("cat.exe", "../cat.glb", 'a".glb', ""))
    # SVG can carry script: never served as something a browser would run.
    svg = studio.owner.get(path, params={**q, "path": "art/page.svg"})
    assert svg.headers["content-type"] == "application/octet-stream"


@pytest.mark.parametrize("bad", ["../outside.txt", "art/../../outside.txt", "/etc/hosts", "C:/Windows/win.ini",
                                 "C:outside.txt", "..\\outside.txt", ".git/config", ".git./config", ".git::$INDEX_ALLOCATION/config", "art/missing.png", "art"])
def test_escapes_links_service_folders_and_folders_are_refused(studio, bad):
    for what in ("file", "inspect"):
        path, q = url(studio, what, bad)
        res = studio.owner.get(path, params=q)
        assert res.status_code in (404, 422), (what, bad, res.status_code)
        assert b"secret" not in res.content


@pytest.fixture
def renamed(tmp_path):
    """A model whose pictures got their own names after it was written."""
    home = tmp_path / "art" / "hero"
    (home / "textures").mkdir(parents=True)
    for name in ("hero.fbx", "hero_basecolor.png", "hero_normal.png", "jacket_normal.png", "textures/hero_roughness.png",
                 "lamp.fbx", "lamp_albedo.png", "lamp_basecolor.png"):
        (home / name).write_bytes(b"x")
    return tmp_path


@pytest.mark.parametrize("model, asked, found", [
    ("hero", "painted.png", "hero_basecolor.png"), ("hero", "normal.png", "hero_normal.png"),
    ("hero", "old/hero_normal.tga.png", None), ("hero", "Hero_Roughness.jpg", "textures/hero_roughness.png"),
    ("hero", "jacket.png", None), ("hero", "jacket_basecolor.png", None),       # of another material: no wrong picture in its place
    ("hero", "hero_ao.png", None), ("lamp", "painted.png", None),               # nothing of the kind; two of the kind
    ("hero", "scene.bin", None)])
def test_a_renamed_picture_is_found_beside_its_model(renamed, model, asked, found):
    got = vf.picture_beside(renamed, f"art/hero/{model}.fbx", f"art/hero/{asked}")
    assert got == (found and f"art/hero/{found}")


def test_file_route_gives_the_renamed_picture_only_to_a_model(studio):
    art = studio.companion / "jobs" / "j-1"
    art.mkdir()
    for name, data in (("column.glb", b"glTF"), ("column_basecolor.png", brick_png(16)), ("brick.png", brick_png(8))):
        (art / name).write_bytes(data)
    path, q = url(studio, "file", "jobs/j-1/painted.png", root="companion")
    assert studio.owner.get(path, params=q).status_code == 404
    got = studio.owner.get(path, params={**q, "model": "jobs/j-1/column.glb"})
    assert got.status_code == 200 and got.content == (art / "column_basecolor.png").read_bytes()
    assert studio.owner.get(path, params={**q, "path": "jobs/j-1/brick.png", "model": "jobs/j-1/column.glb"}).content == (art / "brick.png").read_bytes()
    for bad in ("../outside.txt", "../jobs/j-1/column.glb", "jobs/none.glb", ".git/config"):
        assert studio.owner.get(path, params={**q, "model": bad}).status_code in (404, 422), bad


def test_unknown_root_and_unknown_project_are_refused(studio):
    path, q = url(studio, "file", "art/brick.png", root="state")
    assert studio.owner.get(path, params=q).status_code == 422
    assert studio.owner.get("/api/connected/nope/file", params={"path": "art/brick.png"}).status_code == 404


def test_link_inside_the_project_is_not_followed(studio):
    link = studio.product / "art" / "linked.txt"
    try:
        os.symlink(studio.tmp / "outside.txt", link)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            raise
        # Without the symlink right on Windows, a junction to a folder outside stands in.
        link = studio.product / "art" / "linked"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(studio.tmp)], check=True, capture_output=True)
    try:
        rel = "art/" + link.name + ("" if link.name.endswith(".txt") else "/outside.txt")
        for what in ("file", "inspect"):
            path, q = url(studio, what, rel)
            res = studio.owner.get(path, params=q)
            assert res.status_code == 404 and b"secret" not in res.content
        path, q = url(studio, "files", "art")
        listed = studio.owner.get(path, params=q).json()
        assert link.name not in [e["name"] for e in listed["entries"]]
    finally:
        if link.is_dir() and not link.is_symlink():
            os.rmdir(link)
        else:
            link.unlink()


def test_owner_only(studio):
    stranger = TestClient(studio.app)
    for what in ("files", "file", "inspect"):
        path, q = url(studio, what, "art/brick.png")
        assert stranger.get(path, params=q).status_code == 401
    helper = TestClient(studio.app)
    helper.headers["X-BuildBible-Helper-Token"] = studio.app.state.helper_token
    path, q = url(studio, "file", "art/brick.png")
    assert helper.get(path, params=q).status_code == 403


def test_the_product_is_never_written(studio):
    for what, rel in (("files", "art"), ("inspect", "art/column.glb"), ("file", "art/brick.png")):
        path, q = url(studio, what, rel)
        assert studio.owner.get(path, params=q).status_code == 200
    after = {p.relative_to(studio.product).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in studio.product.rglob("*") if p.is_file()}
    assert after == studio.before


# --------------------------------------------------------------------------- helpers

def _split(glb: bytes):
    json_len = struct.unpack("<I", glb[12:16])[0]
    doc = json.loads(glb[20:20 + json_len])
    bin_start = 20 + json_len
    bin_len = struct.unpack("<I", glb[bin_start:bin_start + 4])[0]
    return doc, glb[bin_start + 8:bin_start + 8 + bin_len]


def _join(doc, binary: bytes) -> bytes:
    raw = json.dumps(doc).encode("utf-8")
    raw += b" " * (-len(raw) % 4)
    body = struct.pack("<II", len(raw), 0x4E4F534A) + raw + struct.pack("<II", len(binary), 0x004E4942) + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def test_small_picture_is_made_once_and_kept(tmp_path):
    """A list of cards shows small copies; one is made for a state of a file and lives in the Studio's folder."""
    import io

    from PIL import Image

    folder, picture = tmp_path / "small", tmp_path / "big.png"
    Image.new("RGBA", (1200, 600), (200, 30, 30, 128)).save(picture)
    first = vf.small_picture(picture, 200, folder)
    with Image.open(io.BytesIO(first)) as made:
        assert made.format == "WEBP" and made.size == (200, 100) and made.mode == "RGBA"
    kept = list(folder.iterdir())
    assert len(kept) == 1
    kept[0].write_bytes(b"kept copy")
    assert vf.small_picture(picture, 200, folder) == b"kept copy"       # read from the disk, not made again
    Image.new("RGB", (300, 900), (0, 0, 0)).save(picture)
    os.utime(picture, ns=(1, 1))
    with Image.open(io.BytesIO(vf.small_picture(picture, 200, folder))) as again:
        assert again.size == (67, 200)                                  # a changed file has a copy of its own
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a picture")
    assert vf.small_picture(broken, 200, folder) is None                # the file itself is sent
    assert vf.small_picture(tmp_path / "clip.gif", 200, folder) is None and vf.small_picture(tmp_path / "none.png", 200, folder) is None
