"""Owner-only, same-origin editor endpoints and real calculations in the Studio process."""
from io import BytesIO
from pathlib import Path
import json
import struct
import zipfile

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from buildbible.server.app import create_app
from buildbible.server.public_policy import pc_owner_route
from conftest import owner_client


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path))
    return owner_client(create_app(tmp_path / "studio.db"))


def test_native_menu_and_routes(studio):
    tools = {w["id"]: w for w in studio.get("/api/workbench/tools").json()["tools"]}
    for name in ("font-viewer", "projection", "texturelab", "tilelab", "tileforge"):
        tool = tools[name]
        assert tool["release_on_close"] and tool["replaces_services"]
        assert tool["ui_url"] == f"/api/workbench/ui/{name}/index.html"
        assert studio.get(tool["ui_url"]).status_code == 200
    assert studio.get("/api/editor/tileforge/schema").json()["recipes"]
    assert studio.get("/api/editor/absent/schema").status_code == 404
    assert studio.post("/api/editor/projection/restart").status_code == 404
    with TestClient(studio.app) as anonymous:
        assert anonymous.get("/api/editor/tileforge/schema").status_code in (401, 403)
    assert not pc_owner_route("POST", "/api/editor/projection/restart")
    assert pc_owner_route("POST", "/api/editor/projection/export-glb")
    assert pc_owner_route("GET", "/api/editor/tileforge/schema")


def test_editor_image_and_mesh(studio):
    start = BytesIO()
    Image.new("RGB", (16, 16), "navy").save(start, "PNG")
    out = studio.post("/api/editor/projection/upscale?target=512", content=start.getvalue())
    assert out.status_code == 200, out.text[:200]
    assert Image.open(BytesIO(out.content)).size == (512, 512)
    points = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    faces = struct.pack("<3I", 0, 1, 2)
    flat = studio.post("/api/editor/projection/flatten", content=struct.pack("<3I", 3, 1, 1) + points + faces)
    assert flat.status_code == 200, flat.text[:160]
    n, = struct.unpack_from("<I", flat.content)
    assert json.loads(flat.content[4:4+n])["charts"] == 1
    assert studio.post("/api/editor/projection/uv", content=b"bad").status_code == 400
    from buildbible.extensions import editor_studio
    folder = Path(editor_studio.__file__).parent / "unwrapper"
    if any((folder / f).is_file() for f in ("xatlas_cli", "xatlas_cli.exe")):
        body = struct.pack("<4s4If6I", b"XCL1", 0, 1, 256, 2, 0, 0, 1, 3, 3, 0, 0) + points + faces
        packed = studio.post("/api/editor/projection/uv", content=body)
        assert packed.content.startswith(b"XOU1"), packed.text[:200]


def test_editor_tile_to_companion(studio, tmp_path):
    product = tmp_path / "product"
    product.mkdir()
    companion = tmp_path / "companion"
    project = studio.post("/api/connected", json={"product": str(product), "companion": str(companion)}).json()["project_id"]
    base = "/api/editor/tileforge/"
    params = {"project_id": project}
    recipe = studio.get(base+"recipe", params={"name": "brick_red_wall"}).json()
    data = {"recipe": recipe, "size": 512}
    out = studio.post(base+"render", params=params, json={**data, "size": 256})
    assert out.status_code == 200 and out.json()["maps"]["COL"], out.text[:200]
    assert studio.post(base+"save", params=params, json=data).is_success
    result = studio.post(base+"build", params=params, json=data)
    assert result.is_success, result.text[:300]
    zip_url = result.json()["zip"]
    response = studio.get(zip_url, params=params)
    other = tmp_path / "other"
    other.mkdir()
    second = studio.post("/api/connected", json={"product": str(other), "companion": str(tmp_path / "other-bb")})
    assert studio.get(zip_url, params={"project_id": second.json()["project_id"]}).status_code == 404
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert len(archive.namelist()) >= 5
    from buildbible.extensions.tileforge.forge import periodic, shade
    assert not shade._noise.cache_info().currsize and not periodic._RGB_CACHE
    assert periodic.PROJECT is None
    assert not list(product.iterdir())
    assert list((companion / "tileforge").rglob("*.zip"))


def test_projection_glb_roundtrip(studio, tmp_path):
    from buildbible.extensions.editor_studio.glb_color_patch import glb_read, read_atlas

    source = Path(__file__).resolve().parents[1] / "src/buildbible/extensions/motion_studio/ui/figures/fox.glb"
    doc, binary = glb_read(source)
    atlas = Image.fromarray(read_atlas(doc, binary, {"index": 0})).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    before, after = BytesIO(), BytesIO()
    atlas.save(before, "PNG")
    atlas.putpixel((12, 12), (0, 248, 255, 255))
    atlas.save(after, "PNG")
    parts = source.read_bytes(), before.getvalue(), after.getvalue()
    data = struct.pack("<3I", *map(len, parts)) + b"".join(parts)
    out = studio.post("/api/editor/projection/export-glb", content=data)
    assert out.status_code == 200, out.content[:160]
    assert out.headers["x-changed-texels"] == "1"
    result = tmp_path / "output.glb"
    result.write_bytes(out.content)
    changed, buf = glb_read(result)
    ref = changed["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]
    assert tuple(read_atlas(changed, buf, ref)[-13, 12, :3]) == (0, 248, 255)
    assert source.read_bytes() == parts[0]
